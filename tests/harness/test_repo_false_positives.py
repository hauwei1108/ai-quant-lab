"""G5 and G2 content rules over every repository file produce zero hits.

This proves that re-writing any existing file unchanged through the Write or
Edit tool is not blocked, and that the commit gate does not fire on existing
content. Files are listed with `git ls-files --cached --others --exclude-standard`,
so new files that are about to be committed are covered too.

Documented exemptions (encoded as path rules in guard.content_findings):
- broker order API calls: tools/broker/bin/broker.py only;
- Shioaji SDK imports: tools/broker/** and tools/market/** only;
- the production session flag: tools/broker/lib/session.py and
  tools/market/lib/sources.py only;
- the Live approval marker is checked only in .yaml, .yml and .json files.
Path rules are separate from content: workspace/broker/kill-switch.json sits
under the forgery-protected workspace/broker/ prefix by design; it is written
only by the broker CLI, never by the agent.
"""

from __future__ import annotations

import importlib.util
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
MAX_BYTES = 8_000_000
EXPECTED_FORGERY_PATH_FILES = {"workspace/broker/kill-switch.json"}


def load_guard():
    spec = importlib.util.spec_from_file_location("aiql_guard_fp", REPO / ".claude" / "hooks" / "guard.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def repository_files() -> list:
    result = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        capture_output=True,
        check=True,
    )
    names = []
    for raw in result.stdout.split(b"\0"):
        if raw:
            name = raw.decode("utf-8", "surrogateescape").replace("\\", "/")
            if (REPO / name).is_file():
                names.append(name)
    return sorted(names)


def read_text(name: str):
    path = REPO / name
    if path.stat().st_size > MAX_BYTES:
        return None
    return path.read_bytes().decode("utf-8", "surrogateescape")


class RepositoryFalsePositiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.guard = load_guard()
        try:
            cls.files = repository_files()
        except (OSError, subprocess.CalledProcessError) as exc:
            raise unittest.SkipTest("git is unavailable: %s" % exc)

    def test_lists_the_repository(self):
        self.assertGreater(len(self.files), 1000)
        self.assertIn("tools/broker/bin/broker.py", self.files)

    def test_content_rules_have_zero_hits(self):
        hits = []
        for name in self.files:
            text = read_text(name)
            if text is None:
                continue
            for group, rule in self.guard.content_findings(name, text, ()):
                if group in ("G2", "G5"):
                    hits.append("%s: %s %s" % (name, group, rule))
        self.assertEqual(hits, [], "existing content would be blocked:\n" + "\n".join(hits[:50]))

    def test_secret_path_rules_have_zero_hits(self):
        hits = [name for name in self.files if self.guard.is_secret_path("/repo/" + name.lower())]
        self.assertEqual(hits, [])

    def test_forgery_path_rule_matches_only_documented_files(self):
        hits = {name for name in self.files if self.guard.FORGERY_PATH_RE.search(name.lower())}
        self.assertEqual(hits, EXPECTED_FORGERY_PATH_FILES)

    def test_exemptions_are_real_not_vacuous(self):
        broker = read_text("tools/broker/bin/broker.py")
        self.assertIn(("G5", "broker order API call outside tools/broker/bin/broker.py"),
                      self.guard.content_findings("tools/other/broker_copy.py", broker, ()))
        session = read_text("tools/broker/lib/session.py")
        rules = {rule for _, rule in self.guard.content_findings("tools/other/session_copy.py", session, ())}
        self.assertIn("Shioaji SDK import outside tools/broker and tools/market", rules)
        self.assertIn("production session flag outside the broker and market session adapters", rules)

    def test_strategy_ids_are_not_api_keys(self):
        registry = read_text("tools/REGISTRY.yaml")
        self.assertIn("risk-appetite-bear-continuation-intraday", registry)
        self.assertIsNone(self.guard.SK_RE.search(registry))


if __name__ == "__main__":
    unittest.main()
