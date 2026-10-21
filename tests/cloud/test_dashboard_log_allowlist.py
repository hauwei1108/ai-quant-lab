"""The Dashboard's Operation Log details allowlist stays the Host uploader's.

internal/dashboard/log_allowlist.go ports sanitize_details from
deploy/host/agent_paper_log_uploader.py without the free-text rationale, then
drops writer-redacted values and forbidden keys. The shared case table
(internal/dashboard/testdata/log-allowlist-cases.json) is checked here against
the uploader itself and in Go against the port, so a change on either side
fails one of them.
"""

from __future__ import annotations

import json
import pathlib
import re
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CASES = ROOT / "internal/dashboard/testdata/log-allowlist-cases.json"
FORBIDDEN = re.compile(r"(secret|password|credential|access.?key|session.?token|claim.?token|account.?id|account.?number|email|envelope|raw.?prompt|raw.?response|broker.?external.?id)", re.IGNORECASE)


def load_uploader() -> types.ModuleType:
    module = types.ModuleType("uploader")
    source = (ROOT / "deploy/host/agent_paper_log_uploader.py").read_text(encoding="utf-8")
    exec(compile(source, "agent_paper_log_uploader", "exec"), module.__dict__)
    return module


class DashboardLogAllowlistTest(unittest.TestCase):
    def test_cases_match_the_uploader(self):
        uploader = load_uploader()
        cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
        self.assertTrue(cases)
        for case in cases:
            with self.subTest(case["name"]):
                safe = uploader.sanitize_details(case["details"])
                safe.pop("rationale", None)
                safe = {key: value for key, value in safe.items() if not FORBIDDEN.search(key) and value != "[REDACTED]"}
                self.assertEqual(safe, case["want"])
                self.assertEqual(len(case["details"]) - len(safe), case["dropped"])

    def test_rationale_is_the_only_uploader_key_left_out(self):
        uploader = load_uploader()
        safe = uploader.sanitize_details({"rationale": "a reason", "action": "enter"})
        self.assertEqual(safe, {"rationale": "a reason", "action": "enter"})


if __name__ == "__main__":
    unittest.main()
