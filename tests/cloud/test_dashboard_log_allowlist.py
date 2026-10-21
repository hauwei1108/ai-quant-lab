"""The Dashboard's Operation Log details allowlist stays the Host uploader's.

internal/dashboard/log_allowlist.go ports sanitize_details from
deploy/host/agent_paper_log_uploader.py without the free-text rationale, then
drops writer-redacted values, forbidden keys and any string value but a SHA-256
digest that names an AWS resource or account (an arn: prefix or twelve
consecutive digits). The shared case table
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
AWS_IDENTIFIER = re.compile(r"^arn:|[0-9]{12}", re.IGNORECASE)
FORBIDDEN = re.compile(r"(secret|password|credential|access.?key|session.?token|claim.?token|account.?id|account.?number|email|envelope|raw.?prompt|raw.?response|broker.?external.?id)", re.IGNORECASE)


def names_aws(key: str, value: object) -> bool:
    """The Dashboard's identifier rule: a SHA-256 digest is never an account."""
    return isinstance(value, str) and not key.endswith("_sha256") and AWS_IDENTIFIER.search(value) is not None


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
                safe = {key: value for key, value in safe.items() if not FORBIDDEN.search(key) and value != "[REDACTED]" and not names_aws(key, value)}
                self.assertEqual(safe, case["want"])
                self.assertEqual(len(case["details"]) - len(safe), case["dropped"])

    def test_rationale_is_the_only_uploader_key_left_out(self):
        uploader = load_uploader()
        safe = uploader.sanitize_details({"rationale": "a reason", "action": "enter"})
        self.assertEqual(safe, {"rationale": "a reason", "action": "enter"})


if __name__ == "__main__":
    unittest.main()
