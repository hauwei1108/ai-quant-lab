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
        source = (ROOT / "deploy/host/aiql-paper-tools").read_text(encoding="utf-8")
        helper = source[source.index("rehearse_agent_paper_decision() {"):source.index("rehearse_offsession_daily_selection() {")].replace("/usr/local/bin/aiql-agent-paper run-model", "run_decision_container")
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


    def run_completed_rehearsal(self, failure):
        source = (ROOT / "deploy/host/aiql-paper-tools").read_text(encoding="utf-8")
        helper = source[source.index("rehearse_agent_paper_decision() {"):source.index("rehearse_offsession_daily_selection() {")].replace("/usr/local/bin/aiql-agent-paper run-model", "run_decision_container")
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
