"""共用 JSON CLI execution seam 的 deterministic tests。"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from tools.common.cli_execution import CliExecutionError, run_json_cli


class CliExecutionTests(unittest.TestCase):
    def test_preserves_exit_code_payload_and_transport_options(self) -> None:
        captured: dict[str, object] = {}

        def runner(command, **kwargs):
            captured["command"] = command
            captured.update(kwargs)

            class Completed:
                returncode = 4
                stdout = json.dumps({"status": "error"})
                stderr = ""

            return Completed()

        result = run_json_cli(["python", "tool.py", "health"], cwd=Path("repo"), runner=runner)

        self.assertEqual(result.returncode, 4)
        self.assertEqual(result.payload, {"status": "error"})
        self.assertEqual(captured["cwd"], "repo")
        self.assertTrue(captured["capture_output"])
        self.assertTrue(captured["text"])
        self.assertEqual(captured["encoding"], "utf-8")
        self.assertFalse(captured["shell"])

    def test_rejects_non_json_downstream_output(self) -> None:
        def runner(command, **kwargs):
            class Completed:
                returncode = 0
                stdout = "not-json"
                stderr = ""

            return Completed()

        with self.assertRaises(CliExecutionError) as raised:
            run_json_cli(["tool"], cwd="repo", runner=runner)
        self.assertEqual(raised.exception.kind, "invalid_json")


if __name__ == "__main__":
    unittest.main()
