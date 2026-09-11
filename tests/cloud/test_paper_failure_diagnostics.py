"""The Host exposes bounded error categories, never raw journal text."""
from pathlib import Path
import os
import shutil
import subprocess
import unittest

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
