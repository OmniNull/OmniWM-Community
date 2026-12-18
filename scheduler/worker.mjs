const workflow = "/repos/OmniNull/OmniWM-Community/actions/workflows/catalog.yml"
const repositoryID = 1490628809
const hour = 60 * 60 * 1000

function base64url(bytes) {
  return bytes.toBase64({ alphabet: "base64url", omitPadding: true })
}

function encoded(value) {
  return base64url(new TextEncoder().encode(JSON.stringify(value)))
}

async function github(path, token, body) {
  const response = await fetch("https://api.github.com" + path, {
    method: body ? "POST" : "GET",
    redirect: "manual",
    headers: {
      "User-Agent": "omniwm-community-clock",
      "X-GitHub-Api-Version": "2026-03-10",
      Accept: "application/vnd.github+json",
      Authorization: "Bearer " + token,
      "Content-Type": "application/json"
    },
    body: JSON.stringify(body)
  })
  if (!response.ok) throw new Error(`GitHub ${path.split("/").pop().split("?")[0]} returned ${response.status}`)
  return response.json()
}

async function installationToken(env) {
  if (!env.APP_CLIENT_ID || !/^[1-9]\d*$/.test(env.APP_INSTALLATION_ID)) throw new Error("Invalid GitHub App configuration")
  const key = await crypto.subtle.importKey("pkcs8", Uint8Array.fromBase64(env.APP_KEY_PKCS8),
    { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["sign"])
  const now = Math.floor(Date.now() / 1000)
  const claims = { iss: env.APP_CLIENT_ID, iat: now - 60, exp: now + 300 }
  const content = encoded({ alg: "RS256", typ: "JWT" }) + "." + encoded(claims)
  const signature = await crypto.subtle.sign(key.algorithm.name, key, new TextEncoder().encode(content))
  const jwt = content + "." + base64url(new Uint8Array(signature))
  const { token } = await github(`/app/installations/${env.APP_INSTALLATION_ID}/access_tokens`, jwt, {
    repository_ids: [repositoryID], permissions: { actions: "write" }
  })
  if (!token) throw new Error("Missing installation token")
  return token
}

export default {
  async scheduled(controller, env) {
    controller.noRetry()
    const scheduled = new Date(controller.scheduledTime)
    const start = Math.floor(controller.scheduledTime / hour) * hour
    const token = await installationToken(env)
    const { workflow_runs } = await github(workflow + "/runs?branch=main&per_page=5&exclude_pull_requests=true", token)
    const existing = workflow_runs.find(run => run.status !== "completed" ||
      (run.conclusion === "success" && Date.parse(run.created_at) >= start))
    if (existing) {
      console.log({ scheduled, existing: existing.id, status: existing.status })
      return
    }
    const { workflow_run_id } = await github(workflow + "/dispatches", token, { ref: "main" })
    if (!Number.isSafeInteger(workflow_run_id) || workflow_run_id <= 0) throw new Error("Missing dispatch run ID")
    console.log({ scheduled, dispatched: workflow_run_id })
  }
}
