import test from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { runSteps, releaseArguments, requireCommittedDashboard, parseDeploymentLog, artifactDrift, requireCurrentArtifact, checkSteps } from "./dashboard.mjs";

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

test("uncommitted publisher and strategy data stop the default release", () => {
  for (const input of ["deploy/host/aiql-dashboard-paper-run", "strategies"]) {
    assert.throws(() => requireCommittedDashboard((command, args) => {
      assert.equal(command, "git");
      assert.ok(args.includes(input));
      return " M " + input;
    }), /Commit and push/);
    const workflow = readFileSync(new URL("../.github/workflows/dashboard-check.yml", import.meta.url), "utf8");
    assert.ok(workflow.includes(input));
  }
});
test("a missing executable cannot be reported as passed", () => {
  assert.throws(() => runSteps([{ name: "browser" }], () => ({ status: null, error: new Error("ENOENT") }), () => {}), /ENOENT/);
});
test("release always selects the Dashboard-only workflow and binds the source", () => {
  const args = releaseArguments("codex/ui", "a".repeat(40), "request-1");
  assert.equal(args[2], "dashboard-release.yml");
  assert.ok(args.includes("expected_sha=" + "a".repeat(40)));
  assert.ok(!args.includes("paper"));
  assert.throws(() => releaseArguments("--help", "a".repeat(40), "request-1"));
});

test("deployment receipts are read without emitting terminal controls or accepting another target", () => {
  const receipt = { status: "deployed", target: "dashboard", image: "example/image@sha256:" + "a".repeat(64), protected_paper_state_unchanged: true };
  assert.deepEqual(parseDeploymentLog("\x1b[36m2026-09-10T01:02:00Z DASHBOARD_DEPLOY_RESULT=" + JSON.stringify(receipt) + "\x1b[0m"), receipt);
  assert.throws(() => parseDeploymentLog("DASHBOARD_DEPLOY_RESULT=" + JSON.stringify({ ...receipt, target: "paper" })), /inconsistent/);
  assert.throws(() => parseDeploymentLog("workflow was green"), /missing/);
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
