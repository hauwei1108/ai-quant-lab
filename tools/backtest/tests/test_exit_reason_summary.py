import importlib.util
import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path

from tools.backtest.lib import exit_reason_summary as summary


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "backtest.py"
SPEC = importlib.util.spec_from_file_location("backtest_exit_reasons_under_test", MODULE_PATH)
BACKTEST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BACKTEST)

RUN_ID = "bt-0123456789abcdefabcd"


def trade(reason, pnl):
    return {"direction": "long", "exit_reason": reason, "net_pnl_points": pnl}


def result(trades, **extra):
    return {
        "parameters": {"point_value_twd": 10},
        "metrics": {"round_trips": len(trades)},
        "round_trip_log": trades,
        **extra,
    }


class ExitReasonSummaryTests(unittest.TestCase):
    def test_groups_existing_net_pnl_by_exit_reason(self):
        value = summary.summarize(
            result(
                [
                    trade("stop_loss", -40.0),
                    trade("day_session_close", 25.0),
                    trade("stop_loss", -60.0),
                    trade("day_session_close", 0.0),
                    trade("take_profit", 80.0),
                ]
            )
        )

        self.assertEqual(value["source"], "round_trip_log")
        self.assertEqual(value["round_trips"], 5)
        self.assertTrue(value["round_trips_match_metrics"])
        self.assertTrue(value["exit_reason_complete"])
        self.assertEqual(value["total_net_pnl_points"], 5.0)
        rows = {row["exit_reason"]: row for row in value["by_exit_reason"]}
        self.assertEqual([row["exit_reason"] for row in value["by_exit_reason"]], ["day_session_close", "stop_loss", "take_profit"])
        stop = rows["stop_loss"]
        self.assertEqual((stop["trades"], stop["wins"], stop["draws"], stop["losses"]), (2, 0, 0, 2))
        self.assertEqual(stop["total_net_pnl_points"], -100.0)
        self.assertEqual(stop["average_net_pnl_points"], -50.0)
        self.assertEqual((stop["best_net_pnl_points"], stop["worst_net_pnl_points"]), (-40.0, -60.0))
        self.assertEqual(stop["total_net_pnl_twd_per_contract"], -1000.0)
        self.assertEqual(stop["trade_share"], 0.4)
        close = rows["day_session_close"]
        self.assertEqual((close["wins"], close["draws"], close["win_rate"]), (1, 1, 0.5))
        self.assertEqual(sum(row["total_net_pnl_points"] for row in value["by_exit_reason"]), value["total_net_pnl_points"])

    def test_missing_reason_stays_unknown_instead_of_guessed(self):
        value = summary.summarize(result([trade("stop_loss", -5.0), {"net_pnl_points": 3.0}]))

        self.assertFalse(value["exit_reason_complete"])
        self.assertEqual(value["unattributed_round_trips"], 1)
        self.assertIn("UNKNOWN", {row["exit_reason"] for row in value["by_exit_reason"]})

    def test_missing_or_non_finite_net_pnl_rejects_the_whole_run(self):
        for pnl in (None, float("nan"), True, "1"):
            with self.subTest(pnl=pnl):
                with self.assertRaises(summary.ExitReasonSummaryError) as error:
                    summary.summarize(result([trade("stop_loss", pnl)]))
                self.assertEqual(error.exception.code, "net_pnl_missing")

    def test_prefers_round_trips_over_side_event_trade_log(self):
        value = summary.summarize(
            result([trade("stop_loss", -1.0)], trade_log=[{"side": "entry"}, {"side": "exit"}])
        )
        self.assertEqual(value["source"], "round_trip_log")
        fallback = summary.summarize({"trade_log": [trade("initial_stop", -2.0)]})
        self.assertEqual(fallback["source"], "trade_log")
        self.assertIsNone(fallback["point_value_twd"])
        self.assertIsNone(fallback["round_trips_match_metrics"])

    def test_run_without_trade_log_is_not_measurable(self):
        with self.assertRaises(summary.ExitReasonSummaryError) as error:
            summary.summarize({"metrics": {}})
        self.assertEqual(error.exception.code, "round_trip_log_missing")

    def test_metrics_mismatch_is_disclosed(self):
        value = summary.summarize({**result([trade("stop_loss", 1.0)]), "metrics": {"round_trips": 2}})
        self.assertFalse(value["round_trips_match_metrics"])

    def test_empty_run_reports_no_buckets(self):
        value = summary.summarize(result([]))
        self.assertEqual(value["by_exit_reason"], [])
        self.assertEqual(value["total_net_pnl_points"], 0)


class ExitReasonsCommandTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.original_run_root = BACKTEST.RUN_ROOT
        BACKTEST.RUN_ROOT = Path(self.temporary.name) / "runs"
        BACKTEST.RUN_ROOT.mkdir(parents=True)

    def tearDown(self):
        BACKTEST.RUN_ROOT = self.original_run_root
        self.temporary.cleanup()

    def write_run(self, **fields):
        path = BACKTEST.RUN_ROOT / f"{RUN_ID}.json"
        path.write_text(json.dumps({"run_id": RUN_ID, "engine_id": "engine", **fields}), encoding="utf-8")
        return path

    def test_command_reads_completed_run_without_changing_it(self):
        path = self.write_run(
            execution_status="completed",
            result=result([trade("stop_loss", -4.0), trade("day_session_close", 9.0)]),
        )
        before = path.read_bytes()

        payload, code = BACKTEST.command_exit_reasons(Namespace(run=RUN_ID))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["run_id"], RUN_ID)
        self.assertEqual(payload["data"]["total_net_pnl_points"], 5.0)
        self.assertEqual(path.read_bytes(), before)

    def test_command_rejects_failed_run_and_bad_ids(self):
        self.write_run(execution_status="failed")
        for run_id, code in ((RUN_ID, "run_not_completed"), ("../../secret", "artifact_id_invalid")):
            with self.subTest(run_id=run_id):
                with self.assertRaises(BACKTEST.CliError) as error:
                    BACKTEST.command_exit_reasons(Namespace(run=run_id))
                self.assertEqual(error.exception.error_code, code)

    def test_command_maps_missing_pnl_to_cli_error(self):
        self.write_run(execution_status="completed", result=result([trade("stop_loss", None)]))
        with self.assertRaises(BACKTEST.CliError) as error:
            BACKTEST.command_exit_reasons(Namespace(run=RUN_ID))
        self.assertEqual(error.exception.error_code, "net_pnl_missing")

    def test_exit_reasons_is_a_registered_public_cli_command(self):
        args = BACKTEST.build_parser().parse_args(["exit-reasons", "--run", RUN_ID])
        self.assertIs(args.handler, BACKTEST.command_exit_reasons)


if __name__ == "__main__":
    unittest.main()
