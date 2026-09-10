from argparse import Namespace
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from tools.ops.tests.test_paper_trial_release_semantic import OPS, REPOSITORY_ROOT
from tools.ops.lib.daily_release import BINDINGS, prepare


class DailyReleaseTests(unittest.TestCase):
    def test_platform_release_does_not_bind_daily_selection_or_selector(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for path in [*BINDINGS.values(), "rules/calendars/taifex-2026.json"]:
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(REPOSITORY_ROOT / path, target)
            at = datetime(2026, 9, 10, 14, tzinfo=timezone(timedelta(hours=8)))
            original = {"mode": "paper", "status": "active", "maximum_total_contracts": 1, "maximum_planned_loss_twd": 4000, "not_before": (at - timedelta(days=1)).isoformat(), "expires_at": (at + timedelta(days=90)).isoformat()}
            artifacts, envelope = prepare(root, original, {"paper_roster_schema_version": 1, "strategies": [{"fixture_only": True}]}, "daily-test", "example/runtime@sha256:" + "a" * 64, "2026-09-11", at)
            for path, raw in artifacts.items():
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(raw)
            with patch.object(OPS, "ROOT", root):
                args = Namespace(db=str(root / "test.sqlite3"))
                OPS.command_db_init(args)
                OPS.command_release_create(Namespace(db=args.db, manifest=envelope["manifest_path"]))
                verified = OPS.command_release_verify(Namespace(db=args.db, release_id="daily-test"))
                self.assertTrue(verified["semantic_cross_bindings"]["passed"])
                _, entry, _ = OPS.validate_experimental_paper_entry(envelope["entry_path"], expected_release_id="daily-test")
                self.assertEqual(entry["strategy"]["selection_mode"], "daily_roster")
                self.assertFalse(entry["performance_eligible"])
            self.assertEqual({binding["name"] for binding in envelope["manifest"]["bindings"]}, set(BINDINGS))
            self.assertNotIn("trial_date", envelope["runtime_context"])
            self.assertNotIn("eligible_strategy_id", envelope["runtime_context"])

    def test_preparation_does_not_silently_expand_original_scope(self):
        original = {"mode": "paper", "status": "active", "maximum_total_contracts": 2, "maximum_planned_loss_twd": 4000}
        with self.assertRaises(ValueError):
            prepare(REPOSITORY_ROOT, original, {"strategies": [{}]}, "daily-test", "unused", "2026-09-11", datetime.now(timezone.utc))


if __name__ == "__main__":
    unittest.main()
