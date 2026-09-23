from argparse import Namespace
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from tools.ops.tests.test_paper_trial_release_semantic import OPS, REPOSITORY_ROOT
from tools.ops.lib.daily_release import BINDINGS, prepare


class DailyReleaseTests(unittest.TestCase):
    def test_platform_release_builds_one_exact_day_night_portfolio_program(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            strategy_id, version = "tmf-foreign-options-agreement-only", "0.1.0"
            signal_path = "workspace/research/cycles/research-20260812-foreign-positioning-global/configs/qualification-cost10-20260815.yaml"
            extra = [
                f"strategies/library/{strategy_id}/{version}.yaml", f"strategies/state/{strategy_id}/{version}.json", signal_path,
                "strategies/library/tmf-day-price-shock-night-reversal/0.2.0.yaml",
                "strategies/state/tmf-day-price-shock-night-reversal/0.2.0.json",
                "workspace/research/cycles/research-20260815-tmf-night-price-shock-recovery/configs/baseline.yaml",
            ]
            for path in [*BINDINGS.values(), *extra, "rules/calendars/taifex-2026.json"]:
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(REPOSITORY_ROOT / path, target)
            at = datetime(2026, 9, 10, 14, tzinfo=timezone(timedelta(hours=8)))
            original = {"mode": "paper", "status": "active", "maximum_total_contracts": 1, "maximum_planned_loss_twd": 4000, "not_before": (at - timedelta(days=1)).isoformat(), "expires_at": (at + timedelta(days=90)).isoformat()}
            def reference(path):
                return {"path": path, "sha256": hashlib.sha256((root / path).read_bytes()).hexdigest()}
            roster = {"paper_roster_schema_version": 1, "strategies": [{
                "strategy": {"strategy_id": strategy_id, "strategy_version": version, "stage": "experimental_paper", "definition_sha256": reference(extra[0])["sha256"], "state_sha256": reference(extra[1])["sha256"]},
                "signal_config": reference(signal_path), "market_roots": ["workspace/data/market/finmind/TaiwanFuturesDaily/TMF"],
                "maximum_planned_loss_twd": 4000, "round_trip_costs_twd": 80,
                "paper_observation": {"release_id": "prior", "cycle_id": "agent-paper-20260909", "trading_date": "2026-09-09"},
            }]}
            artifacts, envelope = prepare(root, original, roster, "daily-test", "example/runtime@sha256:" + "a" * 64, "2026-09-11", at)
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
                self.assertEqual(entry["experimental_paper_entry_schema_version"], 4)
                self.assertEqual(entry["strategy"]["selection_mode"], "daily_roster_plus_night_signal")
                self.assertEqual(entry["authority"]["maximum_total_contracts"], 2)
                self.assertFalse(entry["performance_eligible"])
            self.assertEqual({binding["name"] for binding in envelope["manifest"]["bindings"]}, set(BINDINGS))
            self.assertEqual(envelope["manifest"]["control_plane"], {"kind": "portfolio_paper"})
            self.assertEqual(len(envelope["portfolio_program"]["strategy_contexts"]), 2)
            self.assertEqual(envelope["portfolio_program"]["exact_image_digest"], "example/runtime@sha256:" + "a" * 64)
            self.assertNotIn("trial_date", envelope["runtime_context"])
            self.assertNotIn("eligible_strategy_id", envelope["runtime_context"])

    def test_preparation_does_not_silently_expand_original_scope(self):
        original = {"mode": "paper", "status": "active", "maximum_total_contracts": 2, "maximum_planned_loss_twd": 4000}
        with self.assertRaises(ValueError):
            prepare(REPOSITORY_ROOT, original, {"strategies": [{}]}, "daily-test", "unused", "2026-09-11", datetime.now(timezone.utc))


if __name__ == "__main__":
    unittest.main()
