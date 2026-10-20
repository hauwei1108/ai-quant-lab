#!/usr/bin/env node
import { spawnSync } from "node:child_process";
import { readFileSync, readdirSync, mkdtempSync, rmSync, realpathSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join, resolve, sep } from "node:path";
import { tmpdir } from "node:os";
import { fileURLToPath } from "node:url";
import { createHash, randomUUID } from "node:crypto";
import { stripVTControlCharacters } from "node:util";
import { setTimeout as delay } from "node:timers/promises";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const frontend = join(root, "frontend");
const require = createRequire(join(frontend, "package.json"));

export const dashboardInputs = ["frontend", "internal/dashboard", "cmd/aiql-dashboard", "internal", "tools/ops/migrations", "strategies", "rules/calendars", "scripts/dashboard.mjs", "scripts/dashboard.test.mjs", ".github/workflows", "deploy/container/Dockerfile", "deploy/host/aiql-dashboard-paper-run", "deploy/host/aiql-dashboard.service", "go.mod", "go.sum"];
export function requireCommittedDashboard(captureCommand) {
  const pending = captureCommand("git", ["status", "--porcelain", "--untracked-files=all", "--", ...dashboardInputs]);
  if (pending) throw new Error("Commit and push Dashboard inputs before releasing; use --ref only to select an explicit committed version");
}

function bin(pkg, name) {
  const metadata = require.resolve(pkg + "/package.json");
  const declared = JSON.parse(readFileSync(metadata, "utf8")).bin;
  return resolve(dirname(metadata), typeof declared === "string" ? declared : declared[name]);
}

export function runSteps(steps, execute, report = console.log) {
  for (const step of steps) {
    const start = performance.now();
    const result = execute(step);
    const elapsed = ((performance.now() - start) / 1000).toFixed(2);
    report(step.name + ": " + elapsed + "s" + (result.error || result.status !== 0 ? " (failed)" : ""));
    if (result.error || result.status !== 0) throw new Error(step.name + " failed (exit " + result.status + "): " + (result.error?.message ?? ""));
  }
}

function execute(step) {
  // In-process steps report failure through the same shape as a spawned command.
  if (step.run) {
    try { step.run(); return { status: 0 }; } catch (error) { return { status: 1, error }; }
  }
  return spawnSync(step.command, step.args, { cwd: step.cwd ?? root, env: { ...process.env, ...step.env }, stdio: "inherit", windowsHide: true });
}
function capture(command, args) {
  const result = spawnSync(command, args, { cwd: root, encoding: "utf8", windowsHide: true });
  if (result.error || result.status !== 0) throw new Error(command + " failed: " + (result.error?.message ?? result.stderr));
  return result.stdout.trim();
}

const committedWeb = join(root, "internal", "dashboard", "web");

// internal/dashboard/web is embedded by Go and must be exactly what the current source builds.
// All three files are text; a Windows checkout with core.autocrlf may rewrite LF to CRLF,
// which is not drift, so line endings are normalised before comparing.
const lineFeedBytes = (path) => Buffer.from(readFileSync(path, "utf8").replaceAll("\r\n", "\n"), "utf8");
export function artifactDrift(freshDirectory, committedDirectory) {
  const fresh = readdirSync(freshDirectory).sort();
  const committed = readdirSync(committedDirectory).sort();
  const problems = [];
  for (const name of new Set([...fresh, ...committed])) {
    if (!fresh.includes(name)) problems.push(name + " is committed but a fresh build does not produce it");
    else if (!committed.includes(name)) problems.push(name + " is produced by a fresh build but not committed");
    else if (!lineFeedBytes(join(freshDirectory, name)).equals(lineFeedBytes(join(committedDirectory, name)))) problems.push(name + " differs from a fresh build");
  }
  return problems;
}

export function requireCurrentArtifact(freshDirectory, committedDirectory = committedWeb) {
  const problems = artifactDrift(freshDirectory, committedDirectory);
  if (problems.length) throw new Error("internal/dashboard/web is out of date (" + problems.join("; ") + "); run node scripts/dashboard.mjs build and commit the result");
}

// The browser tests serve the production build, so the build runs before them.
export function checkSteps(temporary) {
  const env = { AIQL_DASHBOARD_WEB_OUT_DIR: join(temporary, "web"), AIQL_UI_TEST_OUTPUT: join(temporary, "browser") };
  const node = (name, pkg, binary, params) => ({ name, command: process.execPath, args: [bin(pkg, binary), ...params], cwd: frontend, env });
  return [
    { name: "delivery runner", command: process.execPath, args: ["--test", "scripts/dashboard.test.mjs"] },
    node("types", "typescript", "tsc", ["--noEmit"]),
    node("contract", "tsx", "tsx", ["contract/verify-dashboard-contract.ts"]),
    node("production build", "vite", "vite", ["build"]),
    { name: "production artifact", command: process.execPath, args: ["frontend/scripts/verify-dashboard-artifact.mjs"], env },
    { name: "committed artifact", run: () => requireCurrentArtifact(env.AIQL_DASHBOARD_WEB_OUT_DIR) },
    node("browser", "@playwright/test", "playwright", ["test"]),
    { name: "Dashboard API", command: "go", args: ["test", "./internal/dashboard", "./cmd/aiql-dashboard"] },
    { name: "diff", command: "git", args: ["diff", "--check"] },
  ];
}

export function releaseArguments(ref, sha, id) {
  if (!/^[A-Za-z0-9][A-Za-z0-9._/-]*$/.test(ref) || !/^[a-f0-9]{40}$/.test(sha)) throw new Error("Invalid source reference");
  return ["workflow", "run", "dashboard-release.yml", "--ref", ref, "-f", "expected_sha=" + sha, "-f", "request_id=" + id];
}

export function parseDeploymentLog(logs) {
  const marker = stripVTControlCharacters(logs).split("\n").find(line => line.includes("DASHBOARD_DEPLOY_RESULT={"));
  if (!marker) throw new Error("Verified deployment receipt is missing");
  const result = JSON.parse(marker.slice(marker.indexOf("DASHBOARD_DEPLOY_RESULT=") + "DASHBOARD_DEPLOY_RESULT=".length));
  if (result.status !== "deployed" || result.target !== "dashboard" || result.protected_paper_state_unchanged !== true || !/@sha256:[a-f0-9]{64}$/.test(result.image)) throw new Error("Dashboard terminal result is inconsistent");
  return result;
}

// The runner passes the same origin as AIQL_DASHBOARD_PUBLIC_URL.
export const publicDashboardURL = "https://paper.aiquantstack.com";
const sha256 = (bytes) => createHash("sha256").update(bytes).digest("hex");
const servedAssets = ["dashboard.js", "dashboard.css"];

// What an anonymous visitor sees, compared with this checkout: health and data source,
// the exact served build, the contract CSP on every response, and the sign-in wall.
function probeProblems(observed, expected) {
  const problems = [];
  for (const [path, response] of Object.entries(observed)) {
    if (response.headers["content-security-policy"] !== expected.csp) problems.push(path + " does not carry the contract CSP");
  }
  const health = parseHealth(observed["/healthz"]);
  if (!health || health.status !== "ok" || health.mode !== "paper" || health.read_only !== true) problems.push("/healthz is not ok, paper and read-only");
  if (health?.data_source !== "available") problems.push("data_source is " + (health?.data_source ?? "missing"));
  if (health?.configuration !== "available") problems.push("configuration is " + (health?.configuration ?? "missing"));
  for (const name of servedAssets) {
    const response = observed["/" + name];
    if (response.status !== 200 || sha256(lineFeed(response.body)) !== expected.assets[name]) problems.push("/" + name + " differs from this checkout's internal/dashboard/web/" + name);
  }
  const page = observed["/"];
  if (page.status !== 302 || !/^(https:\/\/[^/]+)?\/auth\/google$/.test(page.headers.location ?? "")) problems.push("/ does not send an anonymous visitor to Google sign-in");
  if (observed["/api/history/day"].status !== 401) problems.push("/api/history/day answers an anonymous request with " + observed["/api/history/day"].status);
  return problems;
}

function parseHealth(response) {
  if (response.status !== 200) return null;
  try { return JSON.parse(response.body.toString("utf8")); } catch { return null; }
}
const lineFeed = (bytes) => Buffer.from(bytes.toString("utf8").replaceAll("\r\n", "\n"), "utf8");

// GET only, without a cookie or any credential; nothing here can sign in or change state.
export async function probe(request = fetch, origin = publicDashboardURL) {
  const observed = {};
  for (const path of ["/healthz", ...servedAssets.map(name => "/" + name), "/", "/api/history/day"]) {
    const response = await request(origin + path, { method: "GET", redirect: "manual", cache: "no-store", signal: AbortSignal.timeout(15_000) });
    observed[path] = { status: response.status, headers: Object.fromEntries(response.headers), body: Buffer.from(await response.arrayBuffer()) };
  }
  const expected = {
    csp: readFileSync(join(frontend, "contract", "content-security-policy.txt"), "utf8").trim(),
    assets: Object.fromEntries(servedAssets.map(name => [name, sha256(lineFeedBytes(join(committedWeb, name)))])),
  };
  return {
    origin,
    health: parseHealth(observed["/healthz"]),
    served_sha256: Object.fromEntries(servedAssets.map(name => [name, sha256(lineFeed(observed["/" + name].body))])),
    problems: probeProblems(observed, expected),
  };
}

async function release(ref, resume) {
  if (resume) {
    if (!/^[0-9]+$/.test(resume)) throw new Error("Invalid workflow run id");
    const run = JSON.parse(capture("gh", ["run", "view", resume, "--json", "databaseId,headSha,url,workflowName"]));
    if (run.workflowName !== "Dashboard Release") throw new Error("Only a Dashboard Release run can be resumed");
    await observeRelease(run, run.headSha);
    return;
  }
  const explicitRef = Boolean(ref);
  ref ??= capture("git", ["branch", "--show-current"]);
  if (!explicitRef) requireCommittedDashboard(capture);
  const sha = capture("git", ["rev-parse", "--verify", "--end-of-options", ref + "^{commit}"]);
  const id = randomUUID();
  console.log("Releasing Dashboard from " + ref + " / " + sha);
  capture("gh", releaseArguments(ref, sha, id));
  let run;
  const deadline = Date.now() + 25 * 60_000;
  while (!run && Date.now() < deadline) {
    const runs = JSON.parse(capture("gh", ["run", "list", "--workflow", "dashboard-release.yml", "--limit", "30", "--json", "databaseId,displayTitle,headSha,url"]));
    run = runs.find(item => item.displayTitle === "Dashboard " + id);
    if (!run) await delay(3000);
  }
  if (!run) throw new Error("Release was dispatched but not located; do not redispatch automatically. Request: " + id);
  await observeRelease(run, sha);
}

async function observeRelease(run, sha) {
  console.log(run.url);
  const deadline = Date.now() + 25 * 60_000;
  let last = "";
  while (Date.now() < deadline) {
    const state = JSON.parse(capture("gh", ["run", "view", String(run.databaseId), "--json", "status,conclusion,headSha,jobs"]));
    if (state.headSha !== sha) throw new Error("Workflow source differs from the requested commit: " + run.url);
    if (state.status !== last) { console.log("Dashboard release: " + state.status); last = state.status; }
    if (state.status === "completed") {
      if (state.conclusion !== "success") throw new Error("Dashboard release " + state.conclusion + ": " + run.url);
      const job = state.jobs.find(item => item.name.endsWith("deploy-component"));
      if (!job) throw new Error("Deployment result is missing: " + run.url);
      // Capture raw logs in memory, strip terminal controls, print only the typed receipt.
      const logs = capture("gh", ["api", "repos/{owner}/{repo}/actions/jobs/" + job.databaseId + "/logs", "--allow-escape-sequences"]);
      const result = parseDeploymentLog(logs);
      console.log(JSON.stringify({ ...result, source_sha: sha, workflow: run.url }));
      return;
    }
    await delay(5000);
  }
  throw new Error("Release is still running; use release --resume " + run.databaseId + " without a new dispatch: " + run.url);
}

export async function main(args) {
  const command = args[0];
  if (command === "release") {
    if (args.length !== 1 && !(args.length === 3 && ["--ref", "--resume"].includes(args[1]))) throw new Error("Usage: dashboard.mjs release [--ref branch | --resume run-id]");
    await release(args[1] === "--ref" ? args[2] : undefined, args[1] === "--resume" ? args[2] : undefined); return;
  }
  if (command === "preview" && args.length === 1) {
    const result = execute({ command: process.execPath, args: [bin("vite", "vite"), "--mode", "fixture", "--host", "127.0.0.1", "--port", "4173", "--strictPort"], cwd: frontend });
    if (result.status !== 0) throw new Error("Preview stopped with exit " + result.status);
    return;
  }
  if (command === "probe" && args.length === 1) {
    // Node's fetch honours HTTPS_PROXY only when NODE_USE_ENV_PROXY is set at start-up.
    if ((process.env.HTTPS_PROXY || process.env.https_proxy) && process.env.NODE_USE_ENV_PROXY !== "1") {
      const result = spawnSync(process.execPath, ["--disable-warning=UNDICI-EHPA", fileURLToPath(import.meta.url), ...args], { env: { ...process.env, NODE_USE_ENV_PROXY: "1" }, stdio: "inherit", windowsHide: true });
      if (result.error || result.status !== 0) throw new Error("Dashboard probe failed (exit " + result.status + ")");
      return;
    }
    const report = await probe();
    console.log(JSON.stringify(report));
    if (report.problems.length) throw new Error("Dashboard probe found " + report.problems.length + " problem(s): " + report.problems.join("; "));
    console.log("Dashboard probe passed: GET only, no credentials");
    return;
  }
  if (command === "build" && args.length === 1) {
    // Regenerates the web files Go embeds; commit the result with the source change.
    runSteps([
      { name: "web build", command: process.execPath, args: [bin("vite", "vite"), "build"], cwd: frontend },
      { name: "web artifact", command: process.execPath, args: ["frontend/scripts/verify-dashboard-artifact.mjs"] },
    ], execute);
    return;
  }
  if (command !== "check" || args.length !== 1) throw new Error("Usage: node scripts/dashboard.mjs check|preview|build|probe|release [--ref branch]");
  const start = performance.now();
  const temporary = mkdtempSync(join(tmpdir(), "aiql-dashboard-check-"));
  try {
    runSteps(checkSteps(temporary), execute);
    console.log("Dashboard check passed: " + ((performance.now() - start) / 1000).toFixed(2) + "s; no AWS or trading operation");
  } finally {
    // Delete only the temporary directory this invocation created.
    const actual = realpathSync(temporary);
    if (!actual.startsWith(realpathSync(tmpdir()) + sep) || !actual.includes("aiql-dashboard-check-")) throw new Error("Unexpected temporary output path");
    rmSync(actual, { recursive: true, force: true });
  }
}
if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main(process.argv.slice(2)).catch(error => { console.error(error.message); process.exitCode = 1; });
}
