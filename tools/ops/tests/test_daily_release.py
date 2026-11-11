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

from tools.ops.lib.daily_release import BINDINGS, ROSTER_PATH, load_roster, prepare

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
            # The fixture's 08:15 candidates are the foreign-options strategy and
            # S3, so its roster names those two in place of the repository's.
            write_fixture_roster(root, [
                {"strategy_id": strategy_id, "version": version, "lane": "day", "entry": "runtime_selection", "held_regimes": ["Bull", "Bear", "Sideway"]},
                {"strategy_id": "tmf-three-down-days-long", "version": "0.1.0", "lane": "day", "entry": "runtime_selection", "held_regimes": ["Bull", "Bear", "Sideway"]},
            ])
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
            # Every Context names its entry kind and frozen signal config, so
            # the Runtime and the Host find a strategy's rule there (plan B2).
            self.assertEqual(multi_day["entry"], "month_end_generator")
            self.assertEqual(multi_day["signal_config_reference"]["path"], e1 + "e1-paper-signal-0.1.0.yaml")
            self.assertNotIn("generator", multi_day)
            self.assertEqual({ref["path"] for ref in multi_day["repository_evidence"]}, {"strategies/library/tmf-turn-of-month-long/0.1.0.yaml", "workspace/validation/provisional-paper/tmf-turn-of-month-long-0.1.0.json", e1 + "e1-paper-contract-0.1.0.yaml", e1 + "e1-paper-signal-0.1.0.yaml", e1 + "development-evidence-e1.yaml", "workspace/decisions/2026-11-01-paper-caps-scale-with-strategy-count.md", "workspace/decisions/2026-10-31-multi-day-lane-overnight-stress-cap-20000.md"})
            # T1's Context carries its own frozen numbers: the 20-session clock
            # the Runtime shortens to the expiry-safety day at entry.
            channel = json.loads(artifacts["workspace/automation/runtime-control/contexts/daily-test-tmf-channel-breakout-long-0.1.0.json"])
            self.assertEqual({key: channel[key] for key in ("lane", "planned_loss_twd", "stop_distance_points", "maximum_holding_trading_days", "overnight_stress_twd", "regime_confidence_threshold", "roll_allowed")},
                             {"lane": "multi_day", "planned_loss_twd": 3960, "stop_distance_points": 380.0, "maximum_holding_trading_days": 20, "overnight_stress_twd": 17130.0, "regime_confidence_threshold": 0.6, "roll_allowed": False})
            self.assertEqual(entry["authority"]["aggregate_planned_loss_policy"], "min(verified_equity_twd*0.1125,28000)")
            self.assertEqual(channel["entry"], "signal_runtime")
            self.assertEqual(channel["signal_config_reference"], reference(t1 + "t1-paper-signal-0.1.0.yaml"))
            self.assertEqual(channel["generator"], {"expiry_rule": "clip_holding", "flat_reason": "no_breakout", "minimum_expiry_trading_days": 3})
            # B1's Context holds the fixed three-session clock; its basis
            # inputs, which no day strategy reads, join the daily roster so the
            # Host refreshes and fingerprints them with the daily input.
            basis = json.loads(artifacts["workspace/automation/runtime-control/contexts/daily-test-tmf-basis-deviation-long-0.1.0.json"])
            self.assertEqual({key: basis[key] for key in ("lane", "planned_loss_twd", "stop_distance_points", "maximum_holding_trading_days", "overnight_stress_twd", "roll_allowed")},
                             {"lane": "multi_day", "planned_loss_twd": 3960, "stop_distance_points": 380.0, "maximum_holding_trading_days": 3, "overnight_stress_twd": 17130.0, "roll_allowed": False})
            self.assertEqual(basis["generator"], {"expiry_rule": "window_after_holding", "flat_reason": "deviation_not_extreme", "minimum_expiry_trading_days": 3, "contract_check": "basis_front_month"})
            self.assertEqual(basis["signal_config_reference"], reference(b1 + "b1-paper-signal-0.1.0.yaml"))
            # D1 is the last Context, after the night strategy, so the earlier
            # program slots keep their order identities; it is a day lot with
            # no overnight exposure and the admission's own numbers.
            self.assertEqual(envelope["portfolio_program"]["strategy_contexts"][-1]["path"], "workspace/automation/runtime-control/contexts/daily-test-tmf-day-session-opening-weakness-short-0.1.0.json")
            opening = json.loads(artifacts["workspace/automation/runtime-control/contexts/daily-test-tmf-day-session-opening-weakness-short-0.1.0.json"])
            self.assertEqual({key: opening[key] for key in ("lane", "execution_session", "planned_loss_twd", "round_trip_costs_twd", "stop_distance_points", "maximum_holding_trading_days", "regime_confidence_threshold", "overnight_stress_twd", "weekend_holding", "roll_allowed", "held_regimes", "strategy_stage")},
                             {"lane": "day", "execution_session": "day", "planned_loss_twd": 3960, "round_trip_costs_twd": 160.0, "stop_distance_points": 380.0, "maximum_holding_trading_days": 1, "regime_confidence_threshold": 0.6, "overnight_stress_twd": 0, "weekend_holding": False, "roll_allowed": False, "held_regimes": ["Bull", "Bear", "Sideway"], "strategy_stage": "provisional_paper"})
            self.assertEqual((opening["entry"], opening["signal_config_reference"]["path"]), ("opening_weakness", d1 + "d1-paper-signal-0.1.0.yaml"))
            night = json.loads(artifacts["workspace/automation/runtime-control/contexts/daily-test-tmf-day-price-shock-night-reversal-0.2.0.json"])
            self.assertEqual((night["entry"], night["signal_config_reference"]["path"]), ("night_signal", "workspace/research/cycles/research-20260815-tmf-night-price-shock-recovery/configs/baseline.yaml"))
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
            self.assertEqual((streak["entry"], streak["signal_config_reference"]), ("runtime_selection", reference(s3 + "baseline-0.1.0.yaml")))
            self.assertEqual(envelope["roster"], published_roster)
            self.assertEqual(envelope["runtime_context"]["roster_reference"]["sha256"], hashlib.sha256(artifacts["workspace/automation/runtime-control/rosters/daily-test.json"]).hexdigest())
            # Every account limit is the roster's derivation: one lot per
            # strategy (2 selected + night + D1 = 4 day, 3 multi-day), 4,000
            # per account contract.
            self.assertEqual(load_roster(root)["limits"], {"maximum_day_contracts": 4, "maximum_multi_day_contracts": 3, "maximum_account_contracts": 7, "maximum_total_planned_loss_twd": 28000})
            self.assertEqual(entry["authority"]["day_lane_maximum_total_planned_loss_twd"], 16000)
            # A candidate the roster does not name, or a roster line the host
            # did not observe, stops the release: the roster is the one list.
            with self.assertRaisesRegex(ValueError, "differs from rules/paper-roster.yaml"):
                prepare(root, original, {"paper_roster_schema_version": 1, "strategies": roster["strategies"][:1]}, "daily-test-3", "sha256:" + "a" * 64, "2026-09-11", at)
            extra = json.loads(json.dumps(roster["strategies"][1]))
            extra["strategy"]["strategy_id"] = "tmf-not-on-the-roster"
            with self.assertRaisesRegex(ValueError, "differs from rules/paper-roster.yaml"):
                prepare(root, original, {"paper_roster_schema_version": 1, "strategies": [*roster["strategies"], extra]}, "daily-test-4", "sha256:" + "a" * 64, "2026-09-11", at)
            other_version = json.loads(json.dumps(roster["strategies"]))
            other_version[1]["strategy"]["strategy_version"] = "0.1.1"
            with self.assertRaisesRegex(ValueError, "differs from rules/paper-roster.yaml"):
                prepare(root, original, {"paper_roster_schema_version": 1, "strategies": other_version}, "daily-test-5", "sha256:" + "a" * 64, "2026-09-11", at)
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


def write_fixture_roster(root: Path, selected: list, ceilings: dict | None = None) -> None:
    """The repository roster with its runtime_selection lines replaced by
    `selected`; the night, multi-day and D1 lines stay the repository's."""
    import yaml
    raw = yaml.safe_load((REPOSITORY_ROOT / ROSTER_PATH).read_text(encoding="utf-8"))
    raw["strategies"] = [*selected, *[row for row in raw["strategies"] if row["entry"] != "runtime_selection"]]
    if ceilings:
        raw["ceilings"] = {**raw["ceilings"], **ceilings}
    target = root / ROSTER_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(yaml.safe_dump(raw, sort_keys=False, allow_unicode=True), encoding="utf-8")


class PaperRosterTest(unittest.TestCase):
    def test_repository_roster_derives_the_current_release_limits(self):
        declared = load_roster(REPOSITORY_ROOT)
        self.assertEqual(declared["limits"], {"maximum_day_contracts": 4, "maximum_multi_day_contracts": 3, "maximum_account_contracts": 7, "maximum_total_planned_loss_twd": 28000})
        self.assertEqual(declared["authority"]["aggregate_planned_loss_policy"], "min(verified_equity_twd*0.1125,28000)")
        self.assertEqual(declared["authority"]["maximum_total_contracts"], 7)
        self.assertEqual([item["strategy_id"] for item in declared["multi_day"]], ["tmf-turn-of-month-long", "tmf-channel-breakout-long", "tmf-basis-deviation-long"])
        self.assertEqual([item["strategy_id"] for item in declared["day_rules"]], ["tmf-day-session-opening-weakness-short"])
        self.assertEqual(declared["night"]["strategy_id"], "tmf-day-price-shock-night-reversal")
        # Every roster line names an admitted strategy version that exists.
        for item in declared["strategies"]:
            self.assertTrue((REPOSITORY_ROOT / "strategies/state" / item["strategy_id"] / (item["version"] + ".json")).is_file(), item)
            self.assertTrue((REPOSITORY_ROOT / "strategies/library" / item["strategy_id"] / (item["version"] + ".yaml")).is_file(), item)
        # held_regimes is the Go entry gate (LoadPortfolioSignal); widening a
        # line is a strategy change, so the current values are pinned here.
        self.assertEqual({item["strategy_id"]: item["held_regimes"] for item in declared["strategies"]}, {
            "tmf-sector-relative-sideway-reversal-provisional": ["Sideway"],
            "tmf-three-down-days-long": ["Bull", "Bear", "Sideway"],
            "tmf-day-price-shock-night-reversal": ["Bull"],
            "tmf-turn-of-month-long": ["Bull", "Bear", "Sideway"],
            "tmf-channel-breakout-long": ["Bull", "Bear", "Sideway"],
            "tmf-basis-deviation-long": ["Bull", "Bear", "Sideway"],
            "tmf-day-session-opening-weakness-short": ["Bull", "Bear", "Sideway"],
        })

    def test_night_and_opening_weakness_lines_match_the_go_host(self):
        # The Go Host still binds the night strategy and D1 to a strategy id,
        # version or config in source. A roster line of those kinds that Go
        # does not run would add a lot and 4,000 of aggregate headroom for a
        # strategy that never trades, so each such line must appear in the
        # Host's source, and the night line's version and config must be the
        # ones the Host runs. Multi-day lines (month_end_generator,
        # signal_runtime) are generic since plan B2: the Runtime and the Host
        # read them from the strategy Context, never from source.
        declared = load_roster(REPOSITORY_ROOT)
        host = "".join((REPOSITORY_ROOT / "internal/papercontrol" / name).read_text(encoding="utf-8") for name in ("work.go", "opening_weakness.go", "capability_night.go"))
        for item in declared["strategies"]:
            if item["entry"] in ("night_signal", "opening_weakness"):
                self.assertIn('"' + item["strategy_id"] + '"', host, item)
            if item["entry"] in ("month_end_generator", "signal_runtime"):
                self.assertNotIn('"' + item["strategy_id"] + '"', host, item)
        night = declared["night"]
        self.assertIn('nightStrategyVersion = "' + night["version"] + '"', host)
        self.assertIn('nightConfig          = containerWorkspace + "/' + night["signal_config"].removeprefix("workspace/") + '"', host)
        self.assertEqual(night["signal_config"], "workspace/research/cycles/research-20260815-tmf-night-price-shock-recovery/configs/baseline.yaml")
        # The signal_runtime lines carry their frozen entry rules.
        rules = {item["strategy_id"]: item["generator"] for item in declared["multi_day"] if item["entry"] == "signal_runtime"}
        self.assertEqual(rules, {
            "tmf-channel-breakout-long": {"expiry_rule": "clip_holding", "flat_reason": "no_breakout", "minimum_expiry_trading_days": 3},
            "tmf-basis-deviation-long": {"expiry_rule": "window_after_holding", "flat_reason": "deviation_not_extreme", "minimum_expiry_trading_days": 3, "contract_check": "basis_front_month"},
        })

    def test_roster_generator_rules_are_validated(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            import yaml
            raw = yaml.safe_load((REPOSITORY_ROOT / ROSTER_PATH).read_text(encoding="utf-8"))
            t1 = next(row for row in raw["strategies"] if row["strategy_id"] == "tmf-channel-breakout-long")
            for bad in (
                {k: v for k, v in t1.items() if k != "generator"},
                {**t1, "generator": {"expiry_rule": "clip_holding"}},
                {**t1, "generator": {"expiry_rule": "someday", "flat_reason": "no_breakout"}},
                {**t1, "generator": {"expiry_rule": "clip_holding", "flat_reason": "Bad Reason"}},
                {**t1, "generator": {"expiry_rule": "clip_holding", "flat_reason": "no_breakout", "contract_check": "any"}},
                {**t1, "generator": {"expiry_rule": "clip_holding", "flat_reason": "no_breakout", "minimum_expiry_trading_days": 1}},
            ):
                raw["strategies"] = [bad if row["strategy_id"] == t1["strategy_id"] else row for row in raw["strategies"]]
                target = root / ROSTER_PATH
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(yaml.safe_dump(raw, sort_keys=False, allow_unicode=True), encoding="utf-8")
                with self.assertRaises(ValueError, msg=str(bad)):
                    load_roster(root)
            # A month-end or runtime_selection line may not carry a generator.
            e1 = next(row for row in raw["strategies"] if row["strategy_id"] == "tmf-turn-of-month-long")
            raw["strategies"] = [{**e1, "generator": t1["generator"]} if row["strategy_id"] == e1["strategy_id"] else (t1 if row["strategy_id"] == t1["strategy_id"] else row) for row in raw["strategies"]]
            (root / ROSTER_PATH).write_text(yaml.safe_dump(raw, sort_keys=False, allow_unicode=True), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_roster(root)

    def test_roster_grows_the_limits_one_lot_per_strategy_within_the_ceilings(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            selected = [{"strategy_id": f"tmf-fixture-{index}", "version": "0.1.0", "lane": "day", "entry": "runtime_selection", "held_regimes": ["Sideway"]} for index in range(4)]
            write_fixture_roster(root, selected)
            self.assertEqual(load_roster(root)["limits"], {"maximum_day_contracts": 6, "maximum_multi_day_contracts": 3, "maximum_account_contracts": 9, "maximum_total_planned_loss_twd": 36000})
            self.assertEqual(load_roster(root)["authority"]["aggregate_planned_loss_policy"], "min(verified_equity_twd*0.1125,36000)")
            # One more day strategy than the Decision's day ceiling is refused.
            write_fixture_roster(root, selected + [{"strategy_id": "tmf-fixture-9", "version": "0.1.0", "lane": "day", "entry": "runtime_selection", "held_regimes": ["Bull"]}])
            with self.assertRaises(ValueError):
                load_roster(root)
            # Ceilings cannot be raised in the roster: they must restate the Decision.
            write_fixture_roster(root, selected, {"maximum_day_contracts": 7, "maximum_account_contracts": 10, "maximum_total_planned_loss_twd": 40000})
            with self.assertRaises(ValueError):
                load_roster(root)

    def test_roster_rejects_unknown_entry_kinds_duplicates_and_extra_keys(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            base = {"strategy_id": "tmf-fixture", "version": "0.1.0", "lane": "day", "entry": "runtime_selection", "held_regimes": ["Bull"]}
            for bad in (
                {**base, "entry": "new_generator"},
                {**base, "lane": "multi_day"},
                {**base, "held_regimes": []},
                {**base, "held_regimes": ["Bull", "Bull"]},
                {**base, "maximum_contracts": 2},
                {**base, "version": "latest"},
                {**base, "strategy_id": "tmf-turn-of-month-long"},
            ):
                write_fixture_roster(root, [bad])
                with self.assertRaises(ValueError, msg=str(bad)):
                    load_roster(root)
            write_fixture_roster(root, [base])
            self.assertEqual(load_roster(root)["limits"]["maximum_day_contracts"], 3)


if __name__ == "__main__":
    unittest.main()
