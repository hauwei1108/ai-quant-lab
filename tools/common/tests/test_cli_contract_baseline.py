"""既有 CLI 外部行為的 characterization baseline。"""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
TOOL_NAMES = (
    "market",
    "risk",
    "broker",
    "portfolio",
    "report",
    "strategy",
    "backtest",
    "memory",
    "ops",
)


class CliContractBaselineTests(unittest.TestCase):
    def run_without_command(self, tool_name: str) -> tuple[dict, int]:
        script = REPOSITORY_ROOT / tool_name / "bin" / f"{tool_name}.py"
        completed = subprocess.run(
            [sys.executable, "-B", str(script)],
            cwd=REPOSITORY_ROOT.parents[0],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(completed.stderr, "", tool_name)
        return json.loads(completed.stdout), completed.returncode

    def test_missing_command_preserves_json_error_envelope_and_exit_code(self):
        for tool_name in TOOL_NAMES:
            with self.subTest(tool=tool_name):
                payload, exit_code = self.run_without_command(tool_name)

                self.assertEqual(exit_code, 2)
                self.assertEqual(payload["schema_version"], "1")
                self.assertEqual(payload["tool"], tool_name)
                self.assertIsInstance(payload["command"], str)
                self.assertIsInstance(payload["run_id"], str)
                self.assertTrue(payload["run_id"])
                self.assertIsInstance(payload["timestamp"], str)
                self.assertEqual(payload["status"], "error")
                self.assertIn("data", payload)
                self.assertIn("evidence", payload)
                self.assertIn("warnings", payload)
                self.assertIsInstance(payload["error"], dict)
                self.assertIn("code", payload["error"])
                self.assertTrue(payload["error"]["code"])

    def test_missing_command_does_not_emit_non_json_stdout(self):
        for tool_name in TOOL_NAMES:
            with self.subTest(tool=tool_name):
                script = REPOSITORY_ROOT / tool_name / "bin" / f"{tool_name}.py"
                completed = subprocess.run(
                    [sys.executable, "-B", str(script)],
                    cwd=REPOSITORY_ROOT.parents[0],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    check=False,
                )

                parsed = json.loads(completed.stdout)
                self.assertIsInstance(parsed, dict)
                self.assertNotIn("Traceback", completed.stdout)


if __name__ == "__main__":
    unittest.main()
