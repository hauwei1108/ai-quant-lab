import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runSteps, releaseArguments, requireCommittedDashboard, parseDeploymentLog } from "./dashboard.mjs";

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
