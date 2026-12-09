#!/usr/bin/env python3
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPOSITORY = "OmniNull/OmniWM-Community"
TOKEN = "fixture-token"
LISTED = "studio/pkg"
REMOVAL = f'return {{ {{ id = "{LISTED}", scope = "package", reason = "Fixture removal", critical = false }} }}\n'
DRAFT_LISTING = f"repos/{REPOSITORY}/releases?per_page=100"
ISOLATED_GIT = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
EXPRESSION = re.compile(r"\$\{\{(.*?)\}\}")
CONDITION = re.compile(r"^(\S+) (==|!=) '([^']*)'$")


def fail(message, details=""):
    sys.exit(f"FAIL: {message}\n{details}".rstrip())


def git(*args, cwd=None, env=None):
    result = subprocess.run(
        ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", *args],
        cwd=cwd, env={**os.environ, **ISOLATED_GIT, **(env or {})}, text=True, capture_output=True,
    )
    if result.returncode != 0:
        fail(f"git {' '.join(args)}", result.stderr)
    return result.stdout.strip()


def publish_branch(remote, branch, files, root):
    tree = Path(tempfile.mkdtemp(dir=root))
    git("init", "--quiet", f"--initial-branch={branch}", str(tree))
    for name, data in files.items():
        (tree / name).write_bytes(data)
    git("add", ".", cwd=tree)
    git("commit", "--quiet", "-m", f"Seed {branch}", cwd=tree)
    git("push", "--quiet", remote.as_uri(), f"HEAD:refs/heads/{branch}", cwd=tree)
    return git("rev-parse", "HEAD", cwd=tree)


def listed_index(tool, root):
    package = root / "package"
    package.mkdir()
    (package / "package.luau").write_text(
        'return { format = 1, api = 1, name = "pkg", version = "1.0.0", title = "Fixture palette", '
        'license = "MIT", category = "Adaptive" }\n'
    )
    (package / "palette.luau").write_text('return { light = { accent = "#ffeedd" }, dark = { accent = "#001122" } }\n')
    sources = root / "sources.luau"
    sources.write_text(f'return {{ {{ dir = "{package}", id = "{LISTED}" }} }}\n')
    built = root / "listed"
    result = subprocess.run(
        [str(tool), "--sources", str(sources), "--out", str(built), "--generated-at", "2026-01-01T00:00:00Z"],
        text=True, capture_output=True,
    )
    if result.returncode != 0:
        fail("the catalog tool couldn't build the listed fixture", result.stderr)
    return (built / "index.json").read_bytes()


def unpublished_release(artifacts, binding):
    out = artifacts / "catalog-out"
    (out / "assets").mkdir(parents=True)
    digest = "f" * 64
    tag = f"package-{digest}-1.0.0"
    asset = f"{digest}-1.0.0.json"
    body = b"{}"
    (out / "assets" / asset).write_bytes(body)
    (out / "binding").write_text(binding + "\n")
    (out / "publish.json").write_text(json.dumps({"format": 1, "releases": [{
        "id": "studio/fresh", "version": "1.0.0", "commit": "a" * 40, "tag": tag, "file": asset,
        "size": len(body), "sha256": hashlib.sha256(body).hexdigest(),
        "url": f"https://github.com/{REPOSITORY}/releases/download/{tag}/{asset}",
    }]}))


def stubs(root):
    folder = root / "bin"
    folder.mkdir()
    log = root / "gh.log"
    (folder / "gh").write_text(
        f"#!{sys.executable}\nimport sys\n"
        f"open({str(log)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
        f"sys.exit('HTTP 502: Bad Gateway' if sys.argv[1:3] == ['api', {DRAFT_LISTING!r}] "
        f"else 'Unexpected gh call: ' + ' '.join(sys.argv[1:]))\n"
    )
    (folder / "curl").write_text(
        f"#!{sys.executable}\nimport sys\nsys.exit('Unexpected curl call: ' + ' '.join(sys.argv[1:]))\n"
    )
    for stub in folder.iterdir():
        stub.chmod(0o755)
    return folder, log


class Job:
    def __init__(self, workflow, name, root, remote, artifacts, stub_folder, needs, sha):
        self.spec = workflow["jobs"][name]
        self.root = root
        self.remote = remote
        self.artifacts = artifacts
        self.stubs = stub_folder
        self.needs = needs
        self.sha = sha
        self.workspace = root / "workspace"
        for folder in (self.workspace, root / "home", root / "tmp"):
            folder.mkdir()
        self.env = {}
        for key, value in {**workflow.get("env", {}), **self.spec.get("env", {})}.items():
            self.env[key] = self.expand(value)
        self.transcript = []

    def resolve(self, expression):
        expression = expression.strip()
        if expression == "github.token":
            return TOKEN
        if expression.startswith("env."):
            return self.env.get(expression[len("env."):], "")
        parts = expression.split(".")
        if len(parts) == 3 and parts[0] == "needs" and parts[2] == "result":
            return self.needs[parts[1]]
        fail(f"unsupported expression {expression}")

    def expand(self, value):
        return EXPRESSION.sub(lambda match: self.resolve(match.group(1)), str(value))

    def condition(self, text):
        match = CONDITION.match(text.strip())
        if not match:
            fail(f"unsupported condition {text}")
        left, operator, right = match.groups()
        return (self.resolve(left) == right) == (operator == "==")

    def process_env(self, env_file):
        uri = self.remote.as_uri()
        return {
            "PATH": f"{self.stubs}:{os.environ['PATH']}",
            "HOME": str(self.root / "home"),
            "TMPDIR": str(self.root / "tmp"),
            "GITHUB_REPOSITORY": REPOSITORY,
            "GITHUB_SHA": self.sha,
            "GITHUB_ENV": str(env_file),
            "GITHUB_STEP_SUMMARY": str(self.root / "summary.md"),
            **ISOLATED_GIT,
            "GIT_CONFIG_COUNT": "2",
            "GIT_CONFIG_KEY_0": f"url.{uri}.insteadOf",
            "GIT_CONFIG_VALUE_0": f"https://x-access-token:{TOKEN}@github.com/{REPOSITORY}.git",
            "GIT_CONFIG_KEY_1": f"url.{uri}.insteadOf",
            "GIT_CONFIG_VALUE_1": f"https://github.com/{REPOSITORY}.git",
            **self.env,
        }

    def action(self, step):
        uses = step["uses"].split("@")[0]
        inputs = {key: self.expand(value) for key, value in step.get("with", {}).items()}
        target = self.workspace / inputs["path"]
        if uses == "actions/checkout":
            git("clone", "--quiet", "--branch", inputs["ref"], self.remote.as_uri(), str(target))
        elif uses == "actions/download-artifact":
            shutil.copytree(self.artifacts / inputs["name"], target)
        else:
            fail(f"unsupported action {uses}")

    def run(self):
        for number, step in enumerate(self.spec["steps"]):
            name = step.get("name") or step["uses"]
            if "if" in step and not self.condition(step["if"]):
                self.transcript.append(f"skipped: {name}")
                continue
            if "uses" in step:
                self.action(step)
                self.transcript.append(f"ran: {name}")
                continue
            script = self.root / f"step-{number}.sh"
            env_file = self.root / f"env-{number}"
            script.write_text(step["run"])
            env_file.touch()
            result = subprocess.run(
                ["bash", "--noprofile", "--norc", "-eo", "pipefail", str(script)],
                cwd=self.workspace, env=self.process_env(env_file), text=True, capture_output=True,
            )
            for line in env_file.read_text().splitlines():
                key, _, value = line.partition("=")
                self.env[key] = value
            self.transcript.append(f"{'ran' if result.returncode == 0 else 'failed'}: {name}\n{result.stderr}".rstrip())
            if result.returncode != 0:
                return name
        return None


def draft_intake_failure(workflow, tool, root):
    remote = root / "remote.git"
    git("init", "--quiet", "--bare", "--initial-branch=main", str(remote))
    main = publish_branch(remote, "main", {"removed.luau": REMOVAL.encode()}, root)
    head = publish_branch(remote, "index", {"index.json": listed_index(tool, root)}, root)
    artifacts = root / "artifacts"
    (artifacts / "omniwm-catalog").mkdir(parents=True)
    shutil.copy2(tool, artifacts / "omniwm-catalog" / "omniwm-catalog")
    unpublished_release(artifacts, f"{head} {hashlib.sha256(REMOVAL.encode()).hexdigest()}")
    stub_folder, gh_log = stubs(root)

    job = Job(workflow, "publish", root, remote, artifacts, stub_folder, {"tool": "success", "discover": "success"}, main)
    failed = job.run()

    transcript = "\n".join(job.transcript)
    if failed != "Upload and check drafts":
        fail(f"expected draft intake to fail, but the failing step was {failed!r}", transcript)
    index = json.loads(git("show", "refs/heads/index:index.json", cwd=remote))
    if index["packages"] or [entry["id"] for entry in index["removed"]] != [LISTED]:
        fail("the removal didn't reach the index branch before draft intake", json.dumps(index, indent=2) + "\n" + transcript)
    if "pending.json" in git("ls-tree", "--name-only", "refs/heads/index", cwd=remote).split():
        fail("a failed draft intake recorded a pending journal", transcript)
    calls = gh_log.read_text().splitlines()
    if len(calls) != 1 or not calls[0].startswith(f"api {DRAFT_LISTING} --paginate"):
        fail(f"expected one paginated draft listing, got {calls}", transcript)


def main():
    parser = argparse.ArgumentParser(description="Run the catalog publish job against a local remote.")
    parser.add_argument("--tool", required=True, type=Path, help="omniwm-catalog built from the pinned OmniWM commit")
    parser.add_argument(
        "--workflow", type=Path, default=Path(__file__).resolve().parent.parent / ".github" / "workflows" / "catalog.yml"
    )
    arguments = parser.parse_args()
    workflow = json.loads(subprocess.run(
        ["yq", "-o=json", ".", str(arguments.workflow)], check=True, text=True, capture_output=True
    ).stdout)
    with tempfile.TemporaryDirectory() as folder:
        draft_intake_failure(workflow, arguments.tool.resolve(), Path(folder).resolve())
    print("PASS: removals reach the index branch when fresh draft intake fails")


if __name__ == "__main__":
    main()
