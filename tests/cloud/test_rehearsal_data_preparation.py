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


if __name__ == "__main__":
    unittest.main()
