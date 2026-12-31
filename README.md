# OmniWM Community

This repository runs the catalog behind **Community** in [OmniWM](https://github.com/OmniNull/OmniWM): OmniShell styles, widgets, palettes and apps, and OmniFlex recipes made by OmniWM users. It holds no package code. It holds the workflow that finds packages, the blocklist, and the generated catalog. Each published version is a release asset here.

Nobody reviews packages before they're listed. Community labels every package **Not reviewed** and shows what it can do before you install it.

## Publishing a package

1. Put the package in a public GitHub repository. A repository can hold one package at its root, or several in kind folders: `styles/<name>/`, `widgets/<name>/`, `palettes/<name>/`, `apps/<id>/` and `flex/<name>/`.
2. Write its manifest in Luau, with a `version` and a `license` that allows redistribution, and include the licence file.
3. Add the repository topic `omniwm-package`.

Packages that pass the checks appear in Community within about an hour. To publish a new version, raise the manifest's `version`. A version is published from the first commit that passes the checks, and never changes after that.

When a package doesn't pass, the reason is listed in the catalog's `skipped` list and in the workflow's run summary.

The full guide is [Publish to Community](https://omniwm.app/omnishell/guides/publish/) on the OmniWM website.

## Reporting a package

Use **Report…** on the package in Community, or [open a report](../../issues/new?template=report.yml) here. Reports are read by the maintainer. A package that breaks the rules is added to `removed.luau`. Its listing is then removed, and Community warns everyone who installed it.

## How the catalog is built

The [Cloudflare Worker](scheduler/worker.mjs) requests a [Catalog run](../../actions/workflows/catalog.yml) at seven minutes past each UTC hour. Maintainers can also start a run by hand. The Worker skips a dispatch if a run is still active or a run started in the same hour and succeeded.

Blacksmith prepares the pinned catalog tool, then runs the discovery and publishing jobs.

1. **Discover**, with read-only access:
   - searches public repositories tagged `omniwm-package`;
   - checks new and changed packages at their exact commit;
   - prepares the next catalog.
2. **Publish**, with write access:
   - uploads each new version as an immutable release asset;
   - verifies each download;
   - only then updates the `index` branch.

The `index` branch holds:

| File | Contents |
| --- | --- |
| `index.json` | What OmniWM reads. |
| `ledger.json` | The permanent record of published versions. |
| `crawl.json` | Where a crawl that hit GitHub's limits resumes. |
| `pending.json` | A publish in progress. |
| `sponsors.json`, `sponsors.jpg` | The people who sponsor OmniWM, in the order they joined, and their pictures. |

Each run also reads OmniWM's [public Sponsors page](https://github.com/sponsors/BarutSRB) and adds new sponsors to that list. Somebody who makes their sponsorship private keeps the place, without name and picture. If the page can't be read, the list stays as it is and the run reports it. To correct a name or the order, edit `sponsors.json` and raise its `revision` by one: OmniWM and the website only take a higher revision, and the next run continues from there.

The workflow pins the OmniWM commit that builds the catalog tool, so packages are checked with the same manifest reader OmniWM uses. The tool is built once per pin and runner image and then cached; OmniWM itself is never built here.

`PROGRAMS_MIN_OMNIWM` in the workflow stays empty until an OmniWM release that runs package programs is public. Until it's set, packages with programs are skipped. Once set, it's the lowest OmniWM version those packages list.

## Maintaining the hourly schedule

The Worker has one [Cron Trigger](scheduler/wrangler.json) and no public endpoint. The private OmniWM Community Clock GitHub App is installed only on this repository with Actions read and write access. Store `APP_CLIENT_ID`, `APP_INSTALLATION_ID` and `APP_KEY_PKCS8` (base64 of the PKCS#8 DER private key) as Worker secrets. Keep credentials out of the repository.

From `scheduler/`, run the tests locally with intercepted GitHub requests and check the deployment bundle.

```sh
npm install --no-save --no-package-lock miniflare@5.20261216.0 wrangler@4.176.0
node --test worker.test.mjs
npx wrangler deploy --dry-run
```

After reviewing the changes, use `npx wrangler deploy` from the same directory to update the Worker. Pushing to GitHub alone does not deploy it. Match the Worker log’s `dispatched` ID to a run by `omniwm-community-clock[bot]` and check the published `index.json` timestamp. If a request times out, check the run list before starting another one.

## Checking the publish job

`tests/publish_fixture.py` runs the publish job's steps from `catalog.yml` against a local git remote, with GitHub's API stubbed. It checks that removals reach the `index` branch even when uploading a new release fails. Build `omniwm-catalog` from the pinned OmniWM commit, then run:

```sh
python3 tests/publish_fixture.py --tool <path to omniwm-catalog>
```

It needs `yq` and `jq`.

## Repository settings

The maintainer turns these on when creating the repository:

- **Immutable releases**, so a published package file can never change.
- **Branch protection** on `main`, requiring code-owner review, so `CODEOWNERS` applies to every change, including the blocklist and the workflow.
