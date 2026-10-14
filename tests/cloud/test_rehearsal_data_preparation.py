"""The Host rehearsal must test data production before its isolated worker."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
BASH = shutil.which("bash") if os.name != "nt" else r"C:\Program Files\Git\bin\bash.exe"


@unittest.skipUnless(shutil.which("jq"), "Host jq required")
class RehearsalDataPreparationTests(unittest.TestCase):
    def run_rehearsal(self, failure="", phase="premarket"):
        source = (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        helper = source[source.index("rehearse_agent_paper_decision() {"):source.index("rehearse_offsession_daily_selection() {")]
        archive = source[source.index("archive_agent_market_roots() {"):source.index("agent_market_root_available() {")]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "context.json").write_text('{"daily_context_schema_version":1}')
            previous = root / "paper/exports/agent-paper-inputs/qa/probe/premarket-output/paper-decision.json"
            previous.parent.mkdir(parents=True)
            previous.write_text('{"action":"cash"}')
            script = r'''set -euo pipefail
PAPER_CONTAINER=isolated
jq() { command jq "$@" | tr -d '\r'; }
read_agent_market_roots() { AGENT_MARKET_ROOTS=(workspace/data/market/fixture); AGENT_MARKET_AVAILABLE_ROOTS=("${AGENT_MARKET_ROOTS[@]}"); AGENT_MARKET_FAILED_ROOTS=(); }
install() { mkdir -p "${@: -1}"; }
chown() { :; }
chmod() { :; }
date() { if test "${1:-}" = -d; then printf '2026-10-05'; else printf '2026-10-06'; fi; }
sync_agent_market_roots() { printf 'sync:%s\n' "$*" >>"$TRACE"; test "$FAILURE" != sync; }
tar() { printf 'archive\n' >>"$TRACE"; test "$FAILURE" != archive || return 9; printf data >"$4"; }
docker() {
  printf 'capture\n' >>"$TRACE"
  local previous='' argument target=''
  for argument in "$@"; do
    if test "$previous" = --output; then target="$argument"; fi
    previous="$argument"
  done
  target="${target/\/opt\/aiql\/workspace\/exports/$TEST_ROOT/paper/exports}"
  printf '%s' "$SNAPSHOT" >"$target"
}
run_decision_container() { printf 'worker\n' >>"$TRACE"; return 23; }
''' + (archive + helper).replace("/srv/aiql/", root.as_posix() + "/")
            script += '\nrehearse_agent_paper_decision "$PHASE" context "$TEST_ROOT/context.json" probe\n'
            snapshot = {"market_roots": [{"path": "fixture"}]}
            if failure == "capture":
                snapshot = {"cash_only_reason": "market_data_unavailable", "market_roots": []}
            env = dict(os.environ, TEST_ROOT=root.as_posix(), TRACE=str(root / "trace"), FAILURE=failure,
                       PHASE=phase, SNAPSHOT=json.dumps(snapshot))
            scenario = root / "scenario.sh"
            scenario.write_text(script, encoding="utf-8", newline="\n")
            result = subprocess.run([BASH, scenario.as_posix()], env=env, capture_output=True, text=True, timeout=10)
            self.assertTrue((root / "trace").exists(), result.stderr)
            trace = (root / "trace").read_text().splitlines()
            return result, trace

    def test_daily_rehearsal_runs_producer_before_capture_and_worker(self):
        _, trace = self.run_rehearsal()
        self.assertEqual(trace[:4], ["sync:2026-10-05 candidate-isolated", "archive", "capture", "worker"])

    def test_data_failures_never_reach_worker_or_success_receipt(self):
        for failure in ("sync", "archive", "capture"):
            with self.subTest(failure=failure):
                result, trace = self.run_rehearsal(failure)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("worker", trace)
                self.assertNotIn("rehearsal passed", result.stdout)

    def test_intraday_keeps_the_existing_market_fingerprint(self):
        _, trace = self.run_rehearsal(phase="intraday")
        self.assertFalse(any(item.startswith("sync:") for item in trace))
        self.assertEqual(trace[:3], ["archive", "capture", "worker"])

    def test_conditional_caller_propagates_capture_and_acceptance_failures(self):
        for failure in ("capture", "acceptance"):
            with self.subTest(failure=failure):
                result = self.run_completed_rehearsal(failure)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("expected_failure", result.stdout)
                self.assertNotIn("rehearsal passed", result.stdout)

    def test_daily_premarket_is_retained_until_paired_intraday_cleanup(self):
        result = self.run_completed_rehearsal("")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("paired_outputs_cleaned", result.stdout)

    def test_paused_activation_never_reaches_timer_enable_even_on_guard_failure(self):
        source = (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        helper = source[source.index("activate_daily_release() {"):source.index("update_paper_selector() {")]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            candidate = root / "daily-candidates/probe"
            candidate.mkdir(parents=True)
            (root / "deployments").mkdir()
            (root / "deployments/paper.current").write_text("image")
            (root / "paper-selector").mkdir()
            selector = root / "paper-selector/current.json"
            selector.write_text("{}")
            import hashlib
            digest = hashlib.sha256(selector.read_bytes()).hexdigest()
            context = root / "paper/workspace/context.json"
            context.parent.mkdir(parents=True)
            context.write_text("{}")
            (candidate / "prepared.json").write_text(json.dumps({"image_digest":"image","artifacts":[],"context_reference":{"path":"workspace/context.json"},"manifest_path":"manifest","entry_path":"entry","selector":{"sha256":digest},"portfolio_program_reference":{"path":"workspace/program.json"}}))
            script = r'''set -euo pipefail
PAPER_CONTAINER=isolated
CONTROL_CONTEXT_HOST="$TEST_ROOT/paper/runtime/pending.json"
CONTROL_CONTEXT=/var/lib/aiql/pending.json
RUNTIME_CONTEXT=/var/lib/aiql/context.json
PORTFOLIO_PAPER_TIMER_UNITS=(pre.timer intra.timer tick.timer)
mkdir -p "$TEST_ROOT/paper/runtime"
require_agent_paper_runtime_safe_paused() { :; }
require_trial_paper_runtime_safe_paused() { :; }
require_portfolio_validation_paused() { printf 'paused_check\n' >>"$TRACE"; test "$FAIL" != guard; }
install() { if test "$1" = -d; then mkdir -p "${@: -1}"; else cp "${@: -2:1}" "${@: -1}"; fi; }
run_ops() { printf 'ops\n' >>"$TRACE"; }
install_portfolio_systemd_units() { :; }
rehearse_agent_paper_decision() { printf 'input_rehearsal\n' >>"$TRACE"; }
activate_daily_night_rehearsal() { test -z "$1"; }
portfolio_paper_runtime_fully_active() { :; }
docker() {
  case " $* " in
    *" sha256sum "*) printf '%s\n' "$DIGEST fixture" ;;
    *" paper-portfolio status "*) printf '{"status":"observed","pending_order":false,"day_lane_flat":true,"multi_day_held":false,"simulation":true,"live_effect":"none"}' ;;
    *) return 0;;
  esac
}
systemctl() { printf 'systemctl %s\n' "$*" >>"$TRACE"; }
''' + helper.replace("/srv/aiql/", root.as_posix() + "/")
            script += '\nactivate_daily_release probe "$MODE"\n'
            for failure in ("", "guard"):
                trace = root / "trace"
                trace.write_text("")
                result = subprocess.run([BASH,"-s"],input=script,text=True,capture_output=True,timeout=10,
                                        env=dict(os.environ,TEST_ROOT=str(root),TRACE=str(trace),DIGEST=digest,FAIL=failure,MODE="keep-paused"))
                self.assertEqual(result.returncode==0,not failure,result.stderr)
                calls = trace.read_text()
                self.assertIn("input_rehearsal",calls)
                self.assertIn("paused_check",calls)
                self.assertNotIn("systemctl enable",calls)

    def run_completed_rehearsal(self, failure):
        source = (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        helper = source[source.index("rehearse_agent_paper_decision() {"):source.index("rehearse_offsession_daily_selection() {")]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "context.json").write_text('{"daily_context_schema_version":1}')
            (root / "deployments").mkdir()
            (root / "deployments/paper.current").write_text("fixture@sha256:" + "a" * 64)
            script = r'''set -euo pipefail
PAPER_CONTAINER=isolated
read_agent_market_roots() { AGENT_MARKET_ROOTS=(workspace/data/fixture); AGENT_MARKET_FAILED_ROOTS=(); }
install() { mkdir -p "${@: -1}"; }
chown() { :; }
chmod() { :; }
sync_agent_market_roots() { :; }
archive_agent_market_roots() { printf fixture >"$1"; }
configuration_mounts() { :; }
agent_market_root_available() { return 1; }
add_daily_roster_mount() { :; }
prepare_rehearsal_readonly_database() { test -s "$1/accepted/premarket.json"; printf prepared >"$TEST_ROOT/readonly_prepared"; }
run_decision_container() { printf '{"action":"cash"}' >"$4/paper-decision.json"; }
docker() {
  case " $* " in
    *" capture-input "*)
      test "$FAILURE" != capture || return 19
      local previous='' argument target=''
      for argument in "$@"; do
        if test "$previous" = --output; then target="$argument"; fi
        previous="$argument"
      done
      target="${target/\/opt\/aiql\/workspace\/exports/$TEST_ROOT/paper/exports}"
      printf '{"market_roots":[{"path":"fixture"}]}' >"$target"
      ;;
    *" rehearse-active-selection "*)
      test "$FAILURE" != acceptance || return 17
      if [[ " $* " = *" --premarket-decision "* ]]; then
        test -s "$TEST_ROOT/readonly_prepared" || return 25
        [[ " $* " = *"target=/run/aiql-accepted,readonly"* ]] || return 26
        printf '{"status":"passed","execution_scope":"isolated_intraday_selection_and_acceptance","decision_action":"flatten","broker_access":false,"orders_submitted":0,"canonical_decision_changed":false,"simulation":true,"live_effect":"none"}'
        return
      fi
      mkdir -p "$TEST_ROOT/paper/exports/agent-paper-inputs/qa/pair/accepted"
      printf '{}' >"$TEST_ROOT/paper/exports/agent-paper-inputs/qa/pair/accepted/premarket.json"
      printf '{"status":"passed","execution_scope":"isolated_active_selection_and_acceptance","selector_version":"2.0.0","regime_spec_version":"2.1.0","proposal_action":"cash","active_regime_verified":false,"strategy_eligibility_verified":false,"cash_path_verified":true,"decision_action":"cash","broker_access":false,"orders_submitted":0,"canonical_decision_changed":false,"simulation":true,"live_effect":"none"}'
      ;;
    *" regime-shadow "*)
      printf '{"status":"not_observed","observation":{"selector_effect":"none","paper_effect":"none","live_effect":"none"},"transaction_authority":false,"live_effect":"none"}'
      ;;
    *) return 97;;
  esac
}
''' + helper.replace("/srv/aiql/", root.as_posix() + "/").replace("/usr/local/bin/aiql-host configuration-mounts", "configuration_mounts")
            script += r'''
if test -n "$FAILURE"; then
  if rehearse_agent_paper_decision premarket context "$TEST_ROOT/context.json" release true pair; then
    exit 99
  else
    printf 'expected_failure\n'
  fi
else
  if ! rehearse_agent_paper_decision premarket context "$TEST_ROOT/context.json" release true pair; then exit 98; fi
  test -s "$TEST_ROOT/paper/exports/agent-paper-inputs/qa/pair/premarket-output/paper-decision.json"
  if ! rehearse_agent_paper_decision intraday context "$TEST_ROOT/context.json" release true pair; then exit 97; fi
  test ! -e "$TEST_ROOT/paper/exports/agent-paper-inputs/qa/pair"
  printf 'paired_outputs_cleaned\n'
fi
'''
            scenario = root / "scenario.sh"
            scenario.write_text(script, encoding="utf-8", newline="\n")
            return subprocess.run([BASH, scenario.as_posix()], env=dict(os.environ, TEST_ROOT=root.as_posix(), FAILURE=failure),
                                  capture_output=True, text=True, timeout=10)


if __name__ == "__main__":
    unittest.main()
