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
            e1 = "workspace/research/cycles/research-20261031-batch-4/"
            t1 = "workspace/research/cycles/research-20261101-batch-7/"
            b1 = "workspace/research/cycles/research-20261101-batch-6/"
            d1 = "workspace/research/cycles/research-20261104-batch-8/"
            s3 = "workspace/research/cycles/research-20261106-batch-12/s3/"
            extra = [
                f"strategies/library/{strategy_id}/{version}.yaml", f"strategies/state/{strategy_id}/{version}.json", signal_path,
                "strategies/library/tmf-day-price-shock-night-reversal/0.2.0.yaml",
                "strategies/state/tmf-day-price-shock-night-reversal/0.2.0.json",
                "workspace/research/cycles/research-20260815-tmf-night-price-shock-recovery/configs/baseline.yaml",
                "strategies/library/tmf-turn-of-month-long/0.1.0.yaml", "strategies/state/tmf-turn-of-month-long/0.1.0.json",
                "workspace/validation/provisional-paper/tmf-turn-of-month-long-0.1.0.json",
                e1 + "e1-paper-contract-0.1.0.yaml", e1 + "e1-paper-signal-0.1.0.yaml", e1 + "development-evidence-e1.yaml",
                "strategies/library/tmf-channel-breakout-long/0.1.0.yaml", "strategies/state/tmf-channel-breakout-long/0.1.0.json",
                "workspace/validation/provisional-paper/tmf-channel-breakout-long-0.1.0.json",
                t1 + "t1-paper-contract-0.1.0.yaml", t1 + "t1-paper-signal-0.1.0.yaml", t1 + "development-evidence-t1.yaml",
                "strategies/library/tmf-basis-deviation-long/0.1.0.yaml", "strategies/state/tmf-basis-deviation-long/0.1.0.json",
                "workspace/validation/provisional-paper/tmf-basis-deviation-long-0.1.0.json",
                b1 + "b1-paper-contract-0.1.0.yaml", b1 + "b1-paper-signal-0.1.0.yaml", b1 + "development-evidence-b1.yaml",
                "strategies/library/tmf-day-session-opening-weakness-short/0.1.0.yaml", "strategies/state/tmf-day-session-opening-weakness-short/0.1.0.json",
                "workspace/validation/provisional-paper/tmf-day-session-opening-weakness-short-0.1.0.json",
                d1 + "d1-paper-contract-0.1.0.yaml", d1 + "d1-paper-signal-0.1.0.yaml", d1 + "development-evidence-d1.yaml",
                "strategies/library/tmf-three-down-days-long/0.1.0.yaml", "strategies/state/tmf-three-down-days-long/0.1.0.json",
                "workspace/validation/provisional-paper/tmf-three-down-days-long-0.1.0.json",
                s3 + "paper-contract-0.1.0.yaml", s3 + "baseline-0.1.0.yaml", s3 + "hypothesis-0.1.0.yaml", s3 + "development-evidence-0.1.0.yaml",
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
            }, {
                # S3 three-down-days long: an Owner-exception provisional day
                # roster strategy bound to its frozen 08:47/13:43 hypothesis.
                "strategy": {"strategy_id": "tmf-three-down-days-long", "strategy_version": "0.1.0", "stage": "provisional_paper",
                             "definition_sha256": reference("strategies/library/tmf-three-down-days-long/0.1.0.yaml")["sha256"],
                             "state_sha256": reference("strategies/state/tmf-three-down-days-long/0.1.0.json")["sha256"]},
                "signal_config": reference(s3 + "baseline-0.1.0.yaml"),
                "market_roots": ["workspace/data/market/finmind/TaiwanFuturesDaily/TMF", "workspace/data/market/finmind/TaiwanFuturesDaily/TX"],
                "maximum_planned_loss_twd": 3960, "round_trip_costs_twd": 160,
                "paper_observation": {"release_id": "", "cycle_id": "", "trading_date": ""}, "opening_gap_filter": "none",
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
                self.assertEqual(entry["authority"]["maximum_total_contracts"], 7)
                self.assertEqual(entry["authority"]["multi_day_lane_maximum_contracts"], 3)
                self.assertEqual(entry["authority"]["day_lane_maximum_contracts"], 4)
                self.assertEqual(entry["authority"]["maximum_contracts_per_order"], 1)
                self.assertFalse(entry["performance_eligible"])
            self.assertEqual({binding["name"] for binding in envelope["manifest"]["bindings"]}, set(BINDINGS))
            self.assertEqual(envelope["manifest"]["control_plane"], {"kind": "portfolio_paper"})
            self.assertEqual(len(envelope["portfolio_program"]["strategy_contexts"]), 7)
            self.assertEqual(envelope["portfolio_program"]["maximum_multi_day_contracts"], 3)
            self.assertEqual(envelope["portfolio_program"]["maximum_account_contracts"], 7)
            self.assertEqual(envelope["portfolio_program"]["exact_image_digest"], "sha256:" + "a" * 64)
            self.assertEqual(envelope["portfolio_program"]["maximum_total_planned_loss_twd"], 28000)
            self.assertEqual(envelope["portfolio_program"]["limits_decision"]["path"], "workspace/decisions/2026-11-01-paper-caps-scale-with-strategy-count.md")
            # The multi-day lane Context repeats only the frozen admission's
            # numbers (E1 turn-of-month: 380-point stop, 3,960 planned, 4
            # trading days, 17,130 overnight and weekend stress).
            multi_day = json.loads(artifacts["workspace/automation/runtime-control/contexts/daily-test-tmf-turn-of-month-long-0.1.0.json"])
            self.assertEqual({key: multi_day[key] for key in ("lane", "execution_session", "planned_loss_twd", "round_trip_costs_twd", "stop_distance_points", "maximum_holding_trading_days", "regime_confidence_threshold", "overnight_stress_twd", "weekend_holding", "weekend_stress_loss_twd", "roll_allowed", "held_regimes", "strategy_stage")},
                             {"lane": "multi_day", "execution_session": "day", "planned_loss_twd": 3960, "round_trip_costs_twd": 160.0, "stop_distance_points": 380.0, "maximum_holding_trading_days": 4, "regime_confidence_threshold": 0.6, "overnight_stress_twd": 17130.0, "weekend_holding": True, "weekend_stress_loss_twd": 17130, "roll_allowed": False, "held_regimes": ["Bull", "Bear", "Sideway"], "strategy_stage": "provisional_paper"})
            self.assertTrue(multi_day["weekend_evidence_id"].startswith(e1 + "development-evidence-e1.yaml@"))
            self.assertEqual({ref["path"] for ref in multi_day["repository_evidence"]}, {"strategies/library/tmf-turn-of-month-long/0.1.0.yaml", "workspace/validation/provisional-paper/tmf-turn-of-month-long-0.1.0.json", e1 + "e1-paper-contract-0.1.0.yaml", e1 + "e1-paper-signal-0.1.0.yaml", e1 + "development-evidence-e1.yaml", "workspace/decisions/2026-11-01-paper-caps-scale-with-strategy-count.md", "workspace/decisions/2026-10-31-multi-day-lane-overnight-stress-cap-20000.md"})
            # T1's Context carries its own frozen numbers: the 20-session clock
            # the Runtime shortens to the expiry-safety day at entry.
            channel = json.loads(artifacts["workspace/automation/runtime-control/contexts/daily-test-tmf-channel-breakout-long-0.1.0.json"])
            self.assertEqual({key: channel[key] for key in ("lane", "planned_loss_twd", "stop_distance_points", "maximum_holding_trading_days", "overnight_stress_twd", "regime_confidence_threshold", "roll_allowed")},
                             {"lane": "multi_day", "planned_loss_twd": 3960, "stop_distance_points": 380.0, "maximum_holding_trading_days": 20, "overnight_stress_twd": 17130.0, "regime_confidence_threshold": 0.6, "roll_allowed": False})
            self.assertEqual(entry["authority"]["aggregate_planned_loss_policy"], "min(verified_equity_twd*0.1125,28000)")
            # B1's Context holds the fixed three-session clock; its basis
            # inputs, which no day strategy reads, join the daily roster so the
            # Host refreshes and fingerprints them with the daily input.
            basis = json.loads(artifacts["workspace/automation/runtime-control/contexts/daily-test-tmf-basis-deviation-long-0.1.0.json"])
            self.assertEqual({key: basis[key] for key in ("lane", "planned_loss_twd", "stop_distance_points", "maximum_holding_trading_days", "overnight_stress_twd", "roll_allowed")},
                             {"lane": "multi_day", "planned_loss_twd": 3960, "stop_distance_points": 380.0, "maximum_holding_trading_days": 3, "overnight_stress_twd": 17130.0, "roll_allowed": False})
            # D1 is the last Context, after the night strategy, so the earlier
            # program slots keep their order identities; it is a day lot with
            # no overnight exposure and the admission's own numbers.
            self.assertEqual(envelope["portfolio_program"]["strategy_contexts"][-1]["path"], "workspace/automation/runtime-control/contexts/daily-test-tmf-day-session-opening-weakness-short-0.1.0.json")
            opening = json.loads(artifacts["workspace/automation/runtime-control/contexts/daily-test-tmf-day-session-opening-weakness-short-0.1.0.json"])
            self.assertEqual({key: opening[key] for key in ("lane", "execution_session", "planned_loss_twd", "round_trip_costs_twd", "stop_distance_points", "maximum_holding_trading_days", "regime_confidence_threshold", "overnight_stress_twd", "weekend_holding", "roll_allowed", "held_regimes", "strategy_stage")},
                             {"lane": "day", "execution_session": "day", "planned_loss_twd": 3960, "round_trip_costs_twd": 160.0, "stop_distance_points": 380.0, "maximum_holding_trading_days": 1, "regime_confidence_threshold": 0.6, "overnight_stress_twd": 0, "weekend_holding": False, "roll_allowed": False, "held_regimes": ["Bull", "Bear", "Sideway"], "strategy_stage": "provisional_paper"})
            published_roster = json.loads(artifacts["workspace/automation/runtime-control/rosters/daily-test.json"])
            # S3 reads TX daily rows itself, so only the roots no day roster
            # strategy reads stay on the multi-day list.
            self.assertEqual(published_roster["multi_day_market_roots"], [
                "workspace/data/market/finmind/FuturesKbars1mFromTick/TX",
                "workspace/data/market/finmind/TaiwanStockPrice/TAIEX-PRICE-INDEX"])
            self.assertEqual([item["strategy"]["strategy_id"] for item in published_roster["strategies"]],
                             ["tmf-foreign-options-agreement-only", "tmf-three-down-days-long"])
            streak = json.loads(artifacts["workspace/automation/runtime-control/contexts/daily-test-tmf-three-down-days-long-0.1.0.json"])
            self.assertEqual({key: streak[key] for key in ("lane", "planned_loss_twd", "round_trip_costs_twd", "stop_distance_points", "maximum_holding_trading_days", "held_regimes", "strategy_stage")},
                             {"lane": "day", "planned_loss_twd": 3960, "round_trip_costs_twd": 160.0, "stop_distance_points": 380.0, "maximum_holding_trading_days": 1, "held_regimes": ["Bull", "Bear", "Sideway"], "strategy_stage": "provisional_paper"})
            self.assertEqual(envelope["roster"], published_roster)
            self.assertEqual(envelope["runtime_context"]["roster_reference"]["sha256"], hashlib.sha256(artifacts["workspace/automation/runtime-control/rosters/daily-test.json"]).hexdigest())
            # A drifted admission (here: a tampered contract byte) stops the release.
            tampered = root / e1 / "e1-paper-contract-0.1.0.yaml"
            tampered.write_text(tampered.read_text(encoding="utf-8").replace("protective_stop_points: 380", "protective_stop_points: 300"), encoding="utf-8")
            with self.assertRaises(ValueError):
                prepare(root, original, roster, "daily-test-2", "sha256:" + "a" * 64, "2026-09-11", at)
            self.assertNotIn("trial_date", envelope["runtime_context"])
            self.assertNotIn("eligible_strategy_id", envelope["runtime_context"])

    def test_preparation_does_not_silently_expand_original_scope(self):
        original = {"mode": "paper", "status": "active", "maximum_total_contracts": 2, "maximum_planned_loss_twd": 4000}
        with self.assertRaises(ValueError):
            prepare(REPOSITORY_ROOT, original, {"strategies": [{}]}, "daily-test", "unused", "2026-09-11", datetime.now(timezone.utc))


if __name__ == "__main__":
    unittest.main()
