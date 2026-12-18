import assert from "node:assert/strict"
import { generateKeyPairSync, verify } from "node:crypto"
import { readFileSync } from "node:fs"
import { test } from "node:test"
import { Miniflare, convertV4MiniflareOptions } from "miniflare"

const config = JSON.parse(readFileSync(new URL("./wrangler.json", import.meta.url)))
const api = "https://api.github.com"
const workflow = api + "/repos/OmniNull/OmniWM-Community/actions/workflows/catalog.yml"
const installation = "1024"
const client = "fixture-client"
const token = "fixture-token"
const id = 50404896902
const slot = Date.parse("2026-12-18T23:07:00Z")
const next = Date.parse("2026-12-19T00:07:00Z")
const prev = { id, created_at: "2026-12-18T22:49:15Z", status: "completed", conclusion: "success" }
const current = { ...prev, created_at: "2026-12-18T23:00:00Z" }
const { privateKey, publicKey } = generateKeyPairSync("rsa", { modulusLength: 2048 })
const bindings = {
  APP_CLIENT_ID: client,
  APP_INSTALLATION_ID: installation,
  APP_KEY_PKCS8: privateKey.export({ format: "der", type: "pkcs8" }).toString("base64")
}
const decode = text => JSON.parse(Buffer.from(text, "base64url"))
const allowed = { status: 201, body: { token } }
const accepted = { status: 200, body: { workflow_run_id: id } }
const response = result => Response.json(result.body, { status: result.status, headers: result.headers })

test("scheduled Community workflow in workerd with intercepted GitHub calls", async t => {
  assert.equal(config.workers_dev, false)
  assert.equal(config.preview_urls, false)
  assert.deepEqual(config.triggers.crons, ["7 * * * *"])
  assert.deepEqual(config.secrets.required.sort(), Object.keys(bindings).sort())
  let requests, scenario
  const runtime = new Miniflare(convertV4MiniflareOptions({
    modules: true, scriptPath: process.argv[2] || config.main, bindings,
    compatibilityDate: config.compatibility_date,
    outboundService: async request => {
      const { url, method, headers } = request
      requests.push({ url, method, headers, body: method === "POST" ? await request.json() : null })
      if (url.endsWith("/access_tokens")) return response(scenario.auth || allowed)
      if (method === "GET") return response(scenario.list || { status: 200, body: { workflow_runs: scenario.runs } })
      if (scenario.disconnect) return Response.error()
      return response(scenario.dispatch || accepted)
    }
  }))
  t.after(() => runtime.dispose())
  const worker = await runtime.getWorker()
  for (const run of [
    { name: "prior-hour success still dispatches", runs: [prev], posts: 1 },
    { name: "replayed slot skips", runs: [current] },
    { name: "next UTC hour across midnight dispatches", time: next, runs: [current], posts: 1 },
    { name: "active run blocks overlaps", runs: [prev, { ...prev, status: "queued", conclusion: null }] },
    { name: "failed run is not a successful update", runs: [{ ...current, conclusion: "failure" }], posts: 1 },
    { name: "revoked installation fails closed", auth: { status: 403, body: {} }, fails: true },
    { name: "redirect does not forward authorization", auth: { status: 307, body: {}, headers: { Location: "https://invalid.example/" } }, fails: true },
    { name: "failed list blocks dispatch", list: { status: 503, body: {} }, fails: true },
    { name: "rejected dispatch surfaces failure", runs: [], dispatch: { status: 422, body: {} }, posts: 1, fails: true },
    { name: "missing ID never retries", runs: [], dispatch: { status: 200, body: {} }, posts: 1, fails: true },
    { name: "ambiguous network result never retries", runs: [], disconnect: true, posts: 1, fails: true }
  ]) await t.test(run.name, async () => {
    requests = []
    scenario = run
    const before = Date.now()
    const result = await worker.scheduled({ scheduledTime: new Date(run.time ?? slot), cron: config.triggers.crons[0] })
    assert.equal(result.noRetry, true)
    assert.equal(result.outcome, run.fails ? "exception" : "ok")
    const [auth, list, dispatch] = requests
    assert.equal(requests.length, (run.auth ? 1 : 2) + (run.posts ?? 0))
    assert.equal(auth.url, api + "/app/installations/" + installation + "/access_tokens")
    assert.equal(auth.method, "POST")
    assert.deepEqual(auth.body, { repository_ids: [1490628809], permissions: { actions: "write" } })
    const [header, claims, signature] = auth.headers.get("authorization").slice("Bearer ".length).split(".")
    assert.equal(decode(header).alg, "RS256")
    assert(verify("RSA-SHA256", Buffer.from(header + "." + claims), publicKey, Buffer.from(signature, "base64url")))
    const { iss, iat, exp } = decode(claims)
    assert.equal(iss, client)
    assert(iat <= before / 1000 && exp > Date.now() / 1000 && exp <= Date.now() / 1000 + 10 * 60)
    for (const req of requests) {
      assert.equal(req.headers.get("x-github-api-version"), "2026-03-10")
      assert(req.headers.get("user-agent"))
      if (req !== auth) assert.equal(req.headers.get("authorization"), "Bearer " + token)
    }
    if (list) {
      assert.equal(list.method, "GET")
      assert.equal(list.url, workflow + "/runs?branch=main&per_page=5&exclude_pull_requests=true")
    }
    if (dispatch) {
      assert.equal(dispatch.url, workflow + "/dispatches")
      assert.equal(dispatch.method, "POST")
      assert.deepEqual(dispatch.body, { ref: "main" })
    }
  })
})
