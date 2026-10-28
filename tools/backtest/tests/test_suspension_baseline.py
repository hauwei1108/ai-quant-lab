import importlib.util
import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path

from tools.backtest.lib import suspension_baseline as baseline


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "backtest.py"
SPEC = importlib.util.spec_from_file_location("backtest_suspension_baseline_under_test", MODULE_PATH)
BACKTEST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BACKTEST)

RUN_ID = "bt-0123456789abcdefabcd"


def trade(exit_date, pnl, entry_date=None):
    return {"direction": "long", "entry_date": entry_date or exit_date, "exit_date": exit_date, "exit_reason": "day_session_close", "net_pnl_points": pnl}


def artifact(trades, **extra):
    return {
        "execution_status": "completed",
        "strategy_id": "tmf-bank",
        "strategy_version": "0.1.0",
        "engine_id": "tmf-engine",
        "data_product": "TMF",
        "config": {"point_value_twd": 10},
        "result": {"parameters": {"point_value_twd": 10}, "metrics": {"round_trips": len(trades)}, "round_trip_log": trades},
        **extra,
    }


class SuspensionBaselineTests(unittest.TestCase):
    def test_drawdown_and_streak_follow_exit_order_not_record_order(self):
        # Recorded out of order on purpose: the ledger must be rebuilt by exit date.
        value = baseline.summarize(artifact([trade("2026-01-05", -30.0), trade("2026-01-02", 50.0), trade("2026-01-06", -20.0), trade("2026-01-07", 10.0), trade("2026-01-03", -40.0)]))
        # Ordered: +500, -400, -300, -200, +100 → peak 500, trough -400, drawdown 900, streak 3.
        self.assertEqual(value["max_drawdown_twd"], 900.0)
        self.assertEqual(value["longest_losing_streak"], 3)
        self.assertEqual(value["net_pnl_twd"], -300.0)
        self.assertEqual(value["round_trips"], 5)
        self.assertEqual((value["first_exit_date"], value["last_exit_date"]), ("2026-01-02", "2026-01-07"))
        self.assertEqual(value["ledger_source"], "round_trip_log")

    def test_empty_and_all_winning_runs_have_zero_baselines(self):
        self.assertEqual(baseline.summarize(artifact([]))["max_drawdown_twd"], 0.0)
        value = baseline.summarize(artifact([trade("2026-01-02", 5.0), trade("2026-01-03", 7.0)]))
        self.assertEqual((value["max_drawdown_twd"], value["longest_losing_streak"]), (0.0, 0))

    def test_rejects_incomplete_runs_missing_values_and_count_mismatch(self):
        for name, broken in {
            "not completed": artifact([], execution_status="failed"),
            "net missing": artifact([{"exit_date": "2026-01-02"}]),
            "exit date missing": artifact([{"net_pnl_points": 1.0}]),
            "count mismatch": {**artifact([trade("2026-01-02", 1.0)]), "result": {"parameters": {"point_value_twd": 10}, "metrics": {"round_trips": 2}, "round_trip_log": [trade("2026-01-02", 1.0)]}},
            "point value missing": {**artifact([trade("2026-01-02", 1.0)]), "config": {}, "result": {"metrics": {"round_trips": 1}, "round_trip_log": [trade("2026-01-02", 1.0)]}},
        }.items():
            with self.subTest(name):
                with self.assertRaises(baseline.SuspensionBaselineError):
                    baseline.summarize(broken)

    def test_ledger_statistics_track_trailing_streak(self):
        value = baseline.ledger_statistics([-1.0, -1.0, 2.0, -1.0])
        self.assertEqual((value["longest_losing_streak"], value["trailing_losing_streak"], value["max_drawdown"]), (2, 1, 2.0))


class SuspensionBaselineCommandTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.original_run_root = BACKTEST.RUN_ROOT
        BACKTEST.RUN_ROOT = Path(self.temporary.name) / "runs"
        BACKTEST.RUN_ROOT.mkdir(parents=True)

    def tearDown(self):
        BACKTEST.RUN_ROOT = self.original_run_root
        self.temporary.cleanup()

    def test_command_reads_the_stored_run_without_authority(self):
        path = BACKTEST.RUN_ROOT / f"{RUN_ID}.json"
        path.write_text(json.dumps(artifact([trade("2026-01-02", -12.0), trade("2026-01-03", 30.0)])), encoding="utf-8")
        envelope, code = BACKTEST.command_suspension_baseline(Namespace(run=RUN_ID))
        self.assertEqual(code, 0)
        data = envelope["data"]
        self.assertEqual((data["strategy_id"], data["strategy_version"], data["run_id"]), ("tmf-bank", "0.1.0", RUN_ID))
        self.assertEqual(data["baseline"]["max_drawdown_twd"], 120.0)
        self.assertEqual(data["baseline"]["longest_losing_streak"], 1)
        self.assertEqual(data["artifact_sha256"], envelope["evidence"][0]["sha256"])
        self.assertTrue(all(data[key] == "none" for key in ("selector_effect", "paper_effect", "risk_effect", "broker_effect", "live_effect")))
        with self.assertRaises(BACKTEST.CliError):
            BACKTEST.command_suspension_baseline(Namespace(run="bt-bad"))
        with self.assertRaises(BACKTEST.CliError):
            BACKTEST.command_suspension_baseline(Namespace(run="bt-ffffffffffffffffffff"))


if __name__ == "__main__":
    unittest.main()
