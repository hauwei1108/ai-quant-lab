import test from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { runSteps, dashboardInputs, artifactDrift, requireCurrentArtifact, checkSteps, probe, publicDashboardURL } from "./dashboard.mjs";

test("a failed check stops before a subsequent publish command", () => {
  const observed = [];
  const timings = [];
  assert.throws(() => runSteps([{ name: "check" }, { name: "publish" }], step => {
    observed.push(step.name);
    return { status: 1 };
  }, message => timings.push(message)), /check failed/);
  assert.deepEqual(observed, ["check"]);
  assert.match(timings[0], /^check: [0-9.]+s \(failed\)$/);
});

test("dashboard-check runs when the publisher or the strategy data change", () => {
  const workflow = readFileSync(new URL("../.github/workflows/dashboard-check.yml", import.meta.url), "utf8");
  for (const input of ["deploy/host/aiql-dashboard-paper-run", "strategies"]) {
    assert.ok(dashboardInputs.includes(input), input);
    assert.ok(workflow.includes("'" + input), input);
  }
});
test("a missing executable cannot be reported as passed", () => {
  assert.throws(() => runSteps([{ name: "browser" }], () => ({ status: null, error: new Error("ENOENT") }), () => {}), /ENOENT/);
});
function artifactDirectories(fresh, committed) {
  const base = mkdtempSync(join(tmpdir(), "aiql-artifact-test-"));
  const directories = [join(base, "fresh"), join(base, "committed")];
  directories.forEach((directory, index) => {
    mkdirSync(directory);
    for (const [name, body] of Object.entries(index === 0 ? fresh : committed)) writeFileSync(join(directory, name), body);
  });
  return { base, fresh: directories[0], committed: directories[1] };
}

test("a committed web artifact that differs from a fresh build fails the check", () => {
  const same = artifactDirectories({ "dashboard.js": "a", "index.html": "b" }, { "dashboard.js": "a", "index.html": "b" });
  const windows = artifactDirectories({ "dashboard.js": "a\nb\n" }, { "dashboard.js": "a\r\nb\r\n" });
  const drift = artifactDirectories({ "dashboard.js": "a", "dashboard.css": "c" }, { "dashboard.js": "A", "index.html": "b" });
  try {
    assert.deepEqual(artifactDrift(same.fresh, same.committed), []);
    // CRLF from a Windows checkout is not drift.
    assert.deepEqual(artifactDrift(windows.fresh, windows.committed), []);
    requireCurrentArtifact(same.fresh, same.committed);
    assert.equal(artifactDrift(drift.fresh, drift.committed).length, 3);
    assert.throws(() => requireCurrentArtifact(drift.fresh, drift.committed), error => {
      for (const part of ["dashboard.js differs", "dashboard.css is produced", "index.html is committed", "scripts/dashboard.mjs build"]) assert.ok(error.message.includes(part), part);
      return true;
    });
  } finally {
    rmSync(same.base, { recursive: true, force: true });
    rmSync(drift.base, { recursive: true, force: true });
    rmSync(windows.base, { recursive: true, force: true });
  }
});

test("the production build runs before the browser tests that serve it, then the committed artifact is compared", () => {
  const names = checkSteps(join(tmpdir(), "aiql-dashboard-check-order")).map(step => step.name);
  assert.ok(names.indexOf("production build") < names.indexOf("production artifact"));
  assert.ok(names.indexOf("production artifact") < names.indexOf("committed artifact"));
  assert.ok(names.indexOf("production build") < names.indexOf("browser"));
  assert.ok(names.includes("Dashboard API"));
});

test("an in-process step failure stops the run like a failed command", () => {
  assert.throws(() => runSteps([{ name: "committed artifact" }], () => ({ status: 1, error: new Error("drift") }), () => {}), /committed artifact failed.*drift/);
});

const accessLogin = "https://team.cloudflareaccess.com/cdn-cgi/access/login/paper.aiquantstack.com?kid=x";
function liveResponses(overrides = {}) {
  const wall = { status: 302, headers: { location: accessLogin } };
  const responses = { "/healthz": wall, "/dashboard.js": wall, "/dashboard.css": wall, "/": wall, "/api/history/day": wall, ...overrides };
  const requests = [];
  const request = async (url, init) => {
    requests.push({ url, init });
    const { status, body = null, headers = {} } = responses[new URL(url).pathname];
    return new Response(status === 302 ? null : body, { status, headers });
  };
  return { request, requests };
}

test("the probe passes when Cloudflare Access asks for sign-in on every path, with anonymous GET requests only", async () => {
  const { request, requests } = liveResponses();
  const report = await probe(request);
  assert.deepEqual(report.problems, []);
  assert.deepEqual(requests.map(item => new URL(item.url).pathname), ["/healthz", "/dashboard.js", "/dashboard.css", "/", "/api/history/day"]);
  for (const { url, init } of requests) {
    assert.ok(url.startsWith(publicDashboardURL + "/"));
    assert.equal(init.method, "GET");
    assert.equal(init.redirect, "manual");
    assert.equal(init.headers, undefined, "no cookie or credential");
  }
});

test("any path the origin answers without the Access sign-in is reported", async () => {
  const cases = [
    [{ "/healthz": { status: 200, body: "{}" } }, "/healthz answers an anonymous request with 200"],
    [{ "/": { status: 403, body: "{}" } }, "/ answers an anonymous request with 403"],
    [{ "/api/history/day": { status: 302, headers: { location: "https://evil.example.com/cdn-cgi/access/login" } } }, "/api/history/day answers an anonymous request with 302"],
    [{ "/dashboard.js": { status: 502, body: "bad gateway" } }, "/dashboard.js answers an anonymous request with 502"],
  ];
  for (const [overrides, expected] of cases) {
    const { request } = liveResponses(overrides);
    const { problems } = await probe(request);
    assert.ok(problems.some(problem => problem.startsWith(expected)), expected + " in " + JSON.stringify(problems));
  }
});
