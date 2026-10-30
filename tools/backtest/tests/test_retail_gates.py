import importlib.util
import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path

from tools.backtest.lib import retail_gates as gates


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "backtest.py"
SPEC = importlib.util.spec_from_file_location("backtest_retail_gates_under_test", MODULE_PATH)
BACKTEST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BACKTEST)

RUN_ID = "bt-0123456789abcdefabcd"
STRESS_ID = "bt-1123456789abcdefabcd"


def trade(index, pnl):
    return {"exit_date": f"2026-{index // 28 + 1:02d}-{index % 28 + 1:02d}", "net_pnl_points": pnl}


def result(values):
    return {
        "parameters": {"point_value_twd": 10},
        "metrics": {"round_trips": len(values)},
        "round_trip_log": [trade(index, value) for index, value in enumerate(values)],
    }


def by_gate(value):
    return {gate["gate"]: gate for gate in value["gates"]}


class RetailGatesTests(unittest.TestCase):
    def test_twelve_robust_trips_pass_every_blocking_gate(self):
        values = [50.0, -20.0, 40.0, -10.0, 30.0, 20.0, -15.0, 35.0, 25.0, -5.0, 45.0, 10.0]
        value = gates.evaluate(result(values), stress_result=result([v - 4 for v in values]))

        self.assertEqual(value["verdict"], "passed")
        rows = by_gate(value)
        self.assertEqual(rows["round_trips"]["status"], "passed")
        self.assertEqual(rows["net_without_largest_winner"]["actual"], sum(values) - 50.0)
        self.assertEqual(rows["profit_factor"]["actual"], 255.0 / 50.0)
        self.assertEqual(rows["max_drawdown"]["actual"]["points"], 20.0)
        self.assertEqual(rows["max_drawdown"]["actual"]["planned_losses"], 200.0 / 4000.0)
        self.assertEqual(rows["sharpe_ratio_to_in_sample"]["status"], "not_observed")
        self.assertEqual(value["period_unit"], "exit_day")

    def test_eight_to_eleven_trips_are_thin_evidence_not_failure(self):
        values = [30.0, -10.0, 20.0, 15.0, -5.0, 25.0, 10.0, 5.0]
        value = gates.evaluate(result(values), stress_result=result(values))
        self.assertEqual(by_gate(value)["round_trips"]["status"], "thin_evidence")
        self.assertEqual(value["verdict"], "passed_thin_evidence")

    def test_fewer_than_eight_trips_fail(self):
        value = gates.evaluate(result([10.0] * 7), stress_result=result([10.0] * 7))
        self.assertEqual(value["verdict"], "failed")

    def test_one_large_winner_fails_even_when_net_positive(self):
        values = [500.0] + [-10.0] * 11
        value = gates.evaluate(result(values), stress_result=result(values))
        rows = by_gate(value)
        self.assertEqual(rows["net_pnl"]["status"], "passed")
        self.assertEqual(rows["net_without_largest_winner"]["status"], "failed")
        self.assertEqual(value["verdict"], "failed")

    def test_disclosure_gates_never_block(self):
        values = [2.0] * 30 + [-55.0]
        value = gates.evaluate(result(values), stress_result=result(values))
        rows = by_gate(value)
        self.assertEqual(rows["profit_factor"]["status"], "failed")
        self.assertEqual(value["verdict"], "passed")

    def test_missing_stress_run_is_incomplete(self):
        value = gates.evaluate(result([10.0] * 12))
        self.assertEqual(by_gate(value)["stress_cost_net_pnl"]["status"], "not_observed")
        self.assertEqual(value["verdict"], "incomplete")

    def test_sharpe_ratio_compares_with_in_sample_run(self):
        oos = [10.0, -5.0] * 6
        in_sample = [20.0, -5.0] * 6
        value = gates.evaluate(result(oos), stress_result=result(oos), in_sample_result=result(in_sample))
        row = by_gate(value)["sharpe_ratio_to_in_sample"]
        self.assertAlmostEqual(row["actual"], gates.sharpe(oos) / gates.sharpe(in_sample))
        self.assertEqual(row["status"], "passed")

    def test_same_exit_day_is_summed_for_bootstrap(self):
        run = result([10.0, 20.0])
        run["round_trip_log"][1]["exit_date"] = run["round_trip_log"][0]["exit_date"]
        self.assertEqual(gates.period_pnl(run), ("exit_day", [30.0]))

    def test_bootstrap_is_deterministic(self):
        values = [10.0, -4.0, 6.0, 3.0, -2.0]
        self.assertEqual(gates.bootstrap_mean_ci_lower(values), gates.bootstrap_mean_ci_lower(values))

    def test_missing_net_pnl_rejects(self):
        run = result([10.0])
        del run["round_trip_log"][0]["net_pnl_points"]
        with self.assertRaises(gates.RetailGatesError) as error:
            gates.evaluate(run)
        self.assertEqual(error.exception.code, "net_pnl_missing")


class RetailGatesCliTests(unittest.TestCase):
    def test_command_reads_both_runs_and_binds_evidence(self):
        values = [10.0, 5.0, -3.0] * 4
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for run_id, run_values in ((RUN_ID, values), (STRESS_ID, [v - 1 for v in values])):
                (root / f"{run_id}.json").write_text(
                    json.dumps({"run_id": run_id, "engine_id": "e", "execution_status": "completed", "result": result(run_values)}),
                    encoding="utf-8",
                )
            original = BACKTEST.load_run
            BACKTEST.load_run = lambda run_id: (json.loads((root / f"{run_id}.json").read_text(encoding="utf-8")), root / f"{run_id}.json")
            try:
                envelope, code = BACKTEST.command_retail_gates(
                    Namespace(run=RUN_ID, stress_run=STRESS_ID, in_sample_run=None, planned_loss_twd=4000.0)
                )
            finally:
                BACKTEST.load_run = original
        self.assertEqual(code, 0)
        self.assertEqual(envelope["data"]["verdict"], "passed")
        self.assertEqual([item["role"] for item in envelope["evidence"]], ["out_of_sample", "stress"])

    def test_invalid_run_id_is_rejected(self):
        with self.assertRaises(BACKTEST.CliError) as error:
            BACKTEST.command_retail_gates(Namespace(run="bad", stress_run=None, in_sample_run=None, planned_loss_twd=4000.0))
        self.assertEqual(error.exception.error_code, "artifact_id_invalid")


if __name__ == "__main__":
    unittest.main()
