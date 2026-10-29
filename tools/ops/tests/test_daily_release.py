from argparse import Namespace
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools.ops.lib.daily_release import BINDINGS, prepare

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
_ops_spec = importlib.util.spec_from_file_location("daily_release_ops", REPOSITORY_ROOT / "tools" / "ops" / "bin" / "ops.py")
OPS = importlib.util.module_from_spec(_ops_spec)
_ops_spec.loader.exec_module(OPS)


class DailyReleaseTests(unittest.TestCase):
    def test_candidate_native_gate_tracks_all_selected_tests_and_rejects_missing_results(self):
        # The candidate executes a name prefix, but admits an exact result set.
        # Exercise that public entry with the actual selected Go test inventory
        # so adding a passing test cannot silently break candidate preparation.
        names = set()
        for path in (REPOSITORY_ROOT / "internal/agentpaperexecution").glob("*_test.go"):
            names.update(re.findall(r"(?m)^func (Test[A-Za-z0-9_]+)\(", path.read_text(encoding="utf-8")))
        image = "sha256:" + "a" * 64
        for scenario in ("complete", "missing_late_close", "unexpected", "failed_exit"):
            with self.subTest(scenario=scenario), tempfile.TemporaryDirectory() as temporary:
                original = str(Path(temporary) / "original-context-not-read-by-native-gate.json")
                def native(command, **kwargs):
                    self.assertTrue(command[0].endswith("qa-agentpaperexecution.test"))
                    pattern = command[command.index("-test.run") + 1]
                    selected = {name for name in names if re.search(pattern, name)}
                    self.assertIn("TestPortfolioRuntimeLateDayCloseKeepsMarketBoundaryAndRealEventTime", selected)
                    if scenario == "missing_late_close":
                        selected.remove("TestPortfolioRuntimeLateDayCloseKeepsMarketBoundaryAndRealEventTime")
                    if scenario == "unexpected":
                        selected.add("TestUnexpectedNativeSafetyCase")
                    return subprocess.CompletedProcess(command, int(scenario == "failed_exit"), "\n".join(f"--- PASS: {name} (0.01s)" for name in sorted(selected)), "")
                with patch.dict(os.environ, {"AIQL_IMAGE_DIGEST": image}, clear=True), patch.object(OPS.subprocess, "run", side_effect=native) as run:
                    args = Namespace(release_id="native-gate-test", image_digest=image, original_context=original)
                    if scenario == "complete":
                        with self.assertRaises(FileNotFoundError) as caught:
                            OPS.command_paper_daily_prepare(args)
                        self.assertEqual(caught.exception.filename, original)
                    else:
                        with self.assertRaises(OPS.CliError) as caught:
                            OPS.command_paper_daily_prepare(args)
                        self.assertEqual(caught.exception.error_code, "daily_native_rehearsal_failed")
                    self.assertEqual(run.call_count, 1)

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
            artifacts, envelope = prepare(root, original, roster, "daily-test", "sha256:" + "a" * 64, "2026-09-11", at)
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
                self.assertEqual(entry["authority"]["maximum_total_contracts"], 5)
                self.assertEqual(entry["authority"]["day_lane_maximum_contracts"], 4)
                self.assertEqual(entry["authority"]["maximum_contracts_per_order"], 1)
                self.assertFalse(entry["performance_eligible"])
            self.assertEqual({binding["name"] for binding in envelope["manifest"]["bindings"]}, set(BINDINGS))
            self.assertEqual(envelope["manifest"]["control_plane"], {"kind": "portfolio_paper"})
            self.assertEqual(len(envelope["portfolio_program"]["strategy_contexts"]), 2)
            self.assertEqual(envelope["portfolio_program"]["exact_image_digest"], "sha256:" + "a" * 64)
            self.assertNotIn("trial_date", envelope["runtime_context"])
            self.assertNotIn("eligible_strategy_id", envelope["runtime_context"])

    def test_preparation_does_not_silently_expand_original_scope(self):
        original = {"mode": "paper", "status": "active", "maximum_total_contracts": 2, "maximum_planned_loss_twd": 4000}
        with self.assertRaises(ValueError):
            prepare(REPOSITORY_ROOT, original, {"strategies": [{}]}, "daily-test", "unused", "2026-09-11", datetime.now(timezone.utc))


if __name__ == "__main__":
    unittest.main()
