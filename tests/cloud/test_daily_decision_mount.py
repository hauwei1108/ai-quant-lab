"""Exercise the Host's actual generated-roster mount builder without Docker."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipIf(os.name == "nt", "the production Host uses Linux Bash and jq")
class DailyDecisionMountTests(unittest.TestCase):
    def test_exact_generated_roster_is_readonly_and_drift_is_rejected(self):
        source = (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        helper = source[source.index("add_daily_roster_mount() {"):source.index("run_decision_container() {")]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ref = "workspace/automation/runtime-control/rosters/generated.json"
            roster = root / ref
            roster.parent.mkdir(parents=True)
            roster.write_bytes(b'{"paper_roster_schema_version":1,"strategies":[]}')
            context = root / "context.json"
            context.write_text(json.dumps({"daily_context_schema_version": 1, "roster_reference": {"path": ref, "sha256": hashlib.sha256(roster.read_bytes()).hexdigest()}}))
            script = helper.replace('/srv/aiql/paper/', temporary + '/')
            script += '\nargs=(); add_daily_roster_mount "$1" args || exit $?; printf "%s\\n" "${args[@]}"\n'
            run = lambda: subprocess.run(["bash", "-c", script, "test", str(context)], capture_output=True, text=True, timeout=5)
            first = run()
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual(first.stdout.splitlines(), ["--mount", f"type=bind,source={roster},target=/opt/aiql/{ref},readonly"])
            roster.write_bytes(b'changed')
            self.assertNotEqual(run().returncode, 0)
            roster.unlink()
            self.assertNotEqual(run().returncode, 0)
