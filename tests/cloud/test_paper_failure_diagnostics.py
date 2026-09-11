"""The Host exposes bounded error categories, never raw journal text."""
from pathlib import Path
import os
import shutil
import subprocess
import unittest
import hashlib
import json
import tempfile

ROOT = Path(__file__).resolve().parents[2]
BASH = shutil.which("bash") if os.name != "nt" else r"C:\Program Files\Git\bin\bash.exe"


class PaperFailureDiagnosticsTests(unittest.TestCase):
    def test_known_tool_error_is_reported_without_echoing_other_lines(self):
        source = (ROOT / "deploy/host/aiql-host").read_text(encoding="utf-8")
        helper = source[source.index("report_agent_paper_errors() {"):source.index("report_dashboard_files() {")]
        script = helper + '\njournalctl() { printf "%s\\n" "private account and credential content" "broker simulation-snapshot failed: simulation_snapshot_failed"; }\nreport_agent_paper_errors aiql-agent-paper-session.service\n'
        result = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "agent-paper-errors unit=aiql-agent-paper-session.service reason=broker_snapshot_tool_failed detail_code=simulation_snapshot_failed")

    def test_path_error_is_not_reported_as_ai_failure(self):
        source = (ROOT / "deploy/host/aiql-host").read_text(encoding="utf-8")
        helper = source[source.index("report_agent_paper_errors() {"):source.index("report_dashboard_files() {")]
        script = helper + '\njournalctl() { printf "%s\\n" "config requires repository-relative path"; }\nreport_agent_paper_errors aiql-agent-paper-decision-premarket.service\n'
        result = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("reason=tool_path_contract", result.stdout)


class PaperDayRecoveryTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("jq"), "native Host jq required")
    def test_prepared_cache_must_prove_this_exact_requested_rehearsal(self):
        source = (ROOT / "deploy/host/aiql-host").read_text(encoding="utf-8")
        helper = source[source.index("verify_daily_rehearsal_cache() {"):source.index("prepare_daily_candidate() (")]
        proposal = {"action":"select","strategy_id":"A"}
        digest = hashlib.sha256((json.dumps(proposal,sort_keys=True,separators=(",",":"))+"\n").encode()).hexdigest()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"prepared.json"
            for existing, accepted in (({},False),({"status":"passed","proposal_sha256":"0"*64},False),({"status":"passed","proposal_sha256":digest},True)):
                path.write_text(json.dumps({"selection_rehearsal":existing}),encoding="utf-8")
                script = ('set -o pipefail\n' + ('jq() { command jq \"$@\" | tr -d \"\\r\"; }\n' if os.name == 'nt' else '') + helper) + '\nverify_daily_rehearsal_cache "$1" "$2"\n'
                result = subprocess.run([BASH,"-c",script,"test",str(path),json.dumps({"replay_proposal":proposal})],capture_output=True,text=True,timeout=5)
                self.assertEqual(result.returncode==0,accepted,result.stderr)

    def test_failure_safety_keeps_inputs_and_eod_removes_them(self):
        source = (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        cleanup = source[source.index("cleanup_agent_paper_day() {"):source.index("trading_day_state() {")]
        start = source.index('  eod-safety)\n', source.index('case "$action" in', source.index('CONTROL_OBJECT_KEY=""')))
        end = source.index('  trial-eod-safety)\n', start)
        action_cases = source[start:end]
        for action, removed in (("failure-safety", False), ("eod-safety", True)):
            with self.subTest(action=action):
                script = '''set -eu
INBOX_ROOT=/isolated/inbox
DECISION_ROOT=/isolated/decisions
systemctl() { printf 'failed'; }
rm() { printf 'remove:%s\\n' "$*"; }
date() { printf '2026-09-11'; }
trading_day_state() { printf 'open'; }
notify_agent_paper() { :; }
run_safety() { EXECUTION_CLEANUP_READY=true; EXECUTION_CLEANUP_TRADING_DATE=2026-09-11; }
''' + cleanup + '\naction=' + action + '\ncase "$action" in\n' + action_cases + '\nesac\n'
                result = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual("/isolated/inbox/2026-09-11" in result.stdout, removed)
                self.assertIn("agent-paper-broker-context.json", result.stdout)

    def test_intraday_restores_premarket_before_its_own_phase(self):
        source = (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        helper = source[source.index("create_agent_paper_decision() {"):source.index("# The Trial has a separate inbox")]
        script = '''set -eu
date() { printf '2026-09-11'; }
jq() { return 0; }
trading_day_state() { printf 'open'; }
restore_daily_selection() { printf 'restore:%s\\n' "$1"; }
''' + helper + '\ncreate_agent_paper_decision intraday /context /host-context /inbox /decisions\n'
        result = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["restore:premarket", "restore:intraday"])
