from argparse import Namespace
from datetime import date, timedelta
import importlib.util
from pathlib import Path
import unittest

from tools.backtest.lib.bear_friday_intraday import evaluate_bear_friday_intraday


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "backtest.py"
SPEC = importlib.util.spec_from_file_location("bear_friday_backtest_cli", MODULE_PATH)
BACKTEST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BACKTEST)


class BearFridayPerformanceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parents[3]
        self.cycle = (
            self.root
            / "workspace"
            / "research"
            / "cycles"
            / "research-20260831-rejected-strategy-reassessment"
        )
        self.hypothesis, self.hypothesis_path, self.hypothesis_hash = BACKTEST.load_yaml(
            str(self.cycle / "hypotheses" / "bear-friday-exploratory-reassessment-0.1.0.yaml"),
            "Research Hypothesis",
        )
        self.config, _, _ = BACKTEST.load_yaml(
            str(self.cycle / "configs" / "bear-friday-baseline.yaml"),
            "Backtest Config",
        )

    def test_reassessment_binding_accepts_only_original_112_event_coverage(self):
        binding, evidence = BACKTEST.load_bear_friday_coverage_binding(
            self.hypothesis,
            self.hypothesis_path,
            self.hypothesis_hash,
            self.config,
        )

        self.assertEqual(binding["decision"], "coverage_insufficient")
        self.assertEqual(binding["evidence_use"], "exploratory_performance_screen_only")
        self.assertEqual(binding["eligible_total_events"], 112)
        self.assertEqual(binding["eligible_short_events"], 112)
        self.assertEqual(
            binding["window_event_counts"],
            {"old_stress": 65, "recent_oos_1": 38, "recent_oos_2": 9},
        )
        self.assertEqual(len(evidence), 4)

    def test_original_hypothesis_cannot_bypass_reassessment_binding(self):
        original = (
            self.root
            / "workspace"
            / "research"
            / "cycles"
            / "research-20260825-tx-bear-friday-de-risking"
            / "hypotheses"
            / "tx-bear-friday-de-risking-0.1.0.yaml"
        )
        with self.assertRaises(BACKTEST.CliError) as context:
            BACKTEST.command_run(
                Namespace(
                    strategy=None,
                    version=None,
                    hypothesis_file=str(original),
                    data="TX",
                    config=str(self.cycle / "configs" / "bear-friday-baseline.yaml"),
                )
            )
        self.assertEqual(context.exception.error_code, "bear_friday_binding_invalid")

    def test_evaluator_reproduces_windows_and_scores_short_trades(self):
        selected_fridays = []
        for start, end, count in (
            (date(2010, 1, 8), date(2018, 12, 28), 450),
            (date(2019, 1, 4), date(2022, 12, 30), 200),
            (date(2023, 1, 6), date(2025, 8, 15), 100),
        ):
            cursor = start
            while cursor.isoweekday() != 5:
                cursor += timedelta(days=1)
            available = []
            while cursor <= end:
                available.append(cursor)
                cursor += timedelta(days=7)
            selected_fridays.extend(available[:count])
        self.assertEqual(len(selected_fridays), 750)

        event_limits = {"old_stress": 65, "recent_oos_1": 38, "recent_oos_2": 9}
        event_seen = {name: 0 for name in event_limits}
        series = []
        tags = []
        for friday in selected_fridays:
            if friday <= date(2018, 12, 28):
                window = "old_stress"
            elif friday <= date(2022, 12, 30):
                window = "recent_oos_1"
            else:
                window = "recent_oos_2"
            eligible = event_seen[window] < event_limits[window]
            if eligible:
                event_seen[window] += 1
            thursday = friday - timedelta(days=1)
            for trading_day, is_friday in ((thursday, False), (friday, True)):
                series.append(
                    {
                        "date": trading_day.isoformat(),
                        "contract": "202512",
                        "near_contract": "202512",
                        "open": 100.0,
                        "high": 105.0,
                        "low": 85.0,
                        "close": 90.0 if is_friday else 100.0,
                        "verified_last_trading_day": "2025-12-31",
                        "trading_days_to_last_trading_day": 10,
                    }
                )
                tags.append(
                    {
                        "direction": "Bear" if eligible and not is_friday else "Bull",
                        "volatility": (
                            "High"
                            if eligible and event_seen[window] <= (80 if window == "old_stress" else 0)
                            else "Normal"
                        ),
                    }
                )
        # Match the frozen regime breakdown without changing eligibility or P&L.
        eligible_indices = [
            index
            for index in range(1, len(series))
            if date.fromisoformat(series[index]["date"]).isoweekday() == 5
            and tags[index - 1]["direction"] == "Bear"
        ]
        for order, index in enumerate(eligible_indices):
            tags[index - 1]["volatility"] = "High" if order < 80 else "Low" if order < 82 else "Normal"

        result = evaluate_bear_friday_intraday(
            series,
            tags,
            self.config,
            self.hypothesis,
        )

        self.assertEqual(result["metrics"]["round_trips"], 112)
        self.assertEqual(result["metrics"]["short_round_trips"], 112)
        self.assertEqual(result["metrics"]["gross_pnl_points"], 1120.0)
        self.assertEqual(result["metrics"]["net_pnl_points"], -224.0)
        self.assertEqual(
            result["coverage_reproduction"]["window_event_counts"],
            {"old_stress": 65, "recent_oos_1": 38, "recent_oos_2": 9},
        )
        self.assertEqual(result["integrity"]["post_sealed_history_observations_used"], 0)


if __name__ == "__main__":
    unittest.main()
