#!/usr/bin/env node
import { spawnSync } from "node:child_process";
import { readFileSync, readdirSync, mkdtempSync, rmSync, realpathSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join, resolve, sep } from "node:path";
import { tmpdir } from "node:os";
import { fileURLToPath } from "node:url";
import { createHash } from "node:crypto";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const frontend = join(root, "frontend");
const require = createRequire(join(frontend, "package.json"));

// Everything the Dashboard image is built from; dashboard-check runs on each.
export const dashboardInputs = ["frontend", "internal/dashboard", "cmd/aiql-dashboard", "internal", "tools/ops/migrations", "strategies", "rules/calendars", "scripts/dashboard.mjs", "scripts/dashboard.test.mjs", ".github/workflows", "deploy/container/Dockerfile", "deploy/host/aiql-dashboard-paper-run", "deploy/host/aiql-dashboard.service", "go.mod", "go.sum"];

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

export async function main(args) {
  const command = args[0];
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
  if (command !== "check" || args.length !== 1) throw new Error("Usage: node scripts/dashboard.mjs check|preview|build|probe");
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
