from datetime import date, timedelta
from argparse import Namespace
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

from tools.backtest.lib.foreign_positioning_multiday import (
    ForeignPositioningMultidayCoverageError,
    evaluate_foreign_positioning_multiday_coverage,
)


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "backtest.py"
SPEC = importlib.util.spec_from_file_location("foreign_multiday_backtest_cli", MODULE_PATH)
BACKTEST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BACKTEST)


def decision(day: date, signal: str, *, contract: str = "202609", eligible: bool = True, known: bool = True):
    return {
        "date": day.isoformat(),
        "raw_signal": signal,
        "entry_eligible": eligible,
        "entry_block_reason": None if eligible else "opening_gap_blocked",
        "selected_contract": contract if signal != "flat" else None,
        "contract": contract,
        "regime_known": known,
        "regime_direction": "Bull" if known else "uncertain",
        "regime_volatility": "Normal" if known else "uncertain",
    }


class ForeignPositioningMultidayCoverageTests(unittest.TestCase):
    def test_frozen_candidate_profile_is_registered_but_run_remains_forbidden(self):
        root = Path(__file__).resolve().parents[3]
        candidate_path = root / "workspace/research/cycles/research-20260831-foreign-options-agreement-multiday/candidates/tx-foreign-options-agreement-multiday-persistence-0.1.0.yaml"
        candidate, _, _ = BACKTEST.load_yaml(str(candidate_path), "Research Candidate")
        profile = BACKTEST.research_coverage_profile(candidate)
        self.assertEqual(profile["engine_id"], "tx-foreign-positioning-agreement-multiday")
        self.assertEqual(profile["event_filter"]["maximum_holding_trading_days"], 5)

        with patch.object(
            BACKTEST,
            "load_run_subject",
            return_value=(
                candidate,
                candidate_path,
                "candidate-hash",
                candidate["strategy_id"],
                candidate["version"],
                "research_hypothesis",
            ),
        ):
            with self.assertRaises(BACKTEST.CliError) as error:
                BACKTEST.command_run(
                    Namespace(
                        strategy=None,
                        version=None,
                        hypothesis_file="candidate.yaml",
                        data="TX",
                        config="never-loaded.yaml",
                    )
                )
        self.assertEqual(error.exception.error_code, "strategy_unsupported")

    def test_counts_non_overlapping_five_day_round_trip_without_performance(self):
        start = date(2023, 1, 2)
        rows = [decision(start + timedelta(days=index), "long") for index in range(5)]
        result = evaluate_foreign_positioning_multiday_coverage(
            daily_decisions=rows,
            maximum_holding_trading_days=5,
            evaluation_start=start,
            evaluation_end=start + timedelta(days=10),
            windows=[{"name": "recent", "start": start.isoformat(), "end": (start + timedelta(days=10)).isoformat()}],
        )
        self.assertEqual(result["complete_round_trips"], 1)
        self.assertEqual(result["eligible_long_events"], 1)
        self.assertEqual(result["overlapping_entry_attempts"], 3)
        self.assertEqual(result["exit_reasons"], {"maximum_holding_days": 1})
        self.assertFalse(result["performance_metrics_calculated"])
        self.assertEqual(result["future_price_observations_used"], 0)

    def test_opposite_signal_exits_and_forbids_same_day_reversal(self):
        start = date(2023, 1, 2)
        rows = [
            decision(start, "long"),
            decision(start + timedelta(days=1), "short"),
            decision(start + timedelta(days=2), "short"),
            decision(start + timedelta(days=3), "short"),
            decision(start + timedelta(days=4), "short"),
            decision(start + timedelta(days=5), "short"),
            decision(start + timedelta(days=6), "short"),
        ]
        result = evaluate_foreign_positioning_multiday_coverage(
            daily_decisions=rows,
            maximum_holding_trading_days=5,
            evaluation_start=start,
            evaluation_end=start + timedelta(days=10),
            windows=[],
        )
        self.assertEqual(result["complete_round_trips"], 2)
        self.assertEqual(result["eligible_long_events"], 1)
        self.assertEqual(result["eligible_short_events"], 1)
        self.assertEqual(result["exit_reasons"]["opposite_complete_signal"], 1)

    def test_contract_change_exits_without_substitution(self):
        start = date(2023, 1, 2)
        result = evaluate_foreign_positioning_multiday_coverage(
            daily_decisions=[
                decision(start, "long", contract="202301"),
                decision(start + timedelta(days=1), "flat", contract="202302"),
            ],
            maximum_holding_trading_days=5,
            evaluation_start=start,
            evaluation_end=start + timedelta(days=3),
            windows=[],
        )
        self.assertEqual(result["complete_round_trips"], 1)
        self.assertEqual(result["exit_reasons"], {"contract_change": 1})
        self.assertEqual(result["held_contract_substitutions"], 0)

    def test_uncertain_regime_exits_and_blocks_new_entry(self):
        start = date(2023, 1, 2)
        result = evaluate_foreign_positioning_multiday_coverage(
            daily_decisions=[
                decision(start, "long"),
                decision(start + timedelta(days=1), "long", known=False),
            ],
            maximum_holding_trading_days=5,
            evaluation_start=start,
            evaluation_end=start + timedelta(days=3),
            windows=[],
        )
        self.assertEqual(result["complete_round_trips"], 1)
        self.assertEqual(result["exit_reasons"], {"regime_uncertain": 1})
        self.assertEqual(result["incomplete_open_positions"], 0)

    def test_weekend_or_holiday_crossing_is_counted(self):
        friday = date(2023, 1, 6)
        result = evaluate_foreign_positioning_multiday_coverage(
            daily_decisions=[decision(friday, "long"), decision(date(2023, 1, 9), "flat")],
            maximum_holding_trading_days=2,
            evaluation_start=friday,
            evaluation_end=date(2023, 1, 10),
            windows=[],
        )
        self.assertEqual(result["closed_session_crossings"], 1)
        self.assertEqual(result["complete_round_trips"], 1)

    def test_duplicate_dates_fail_closed(self):
        day = date(2023, 1, 2)
        with self.assertRaises(ForeignPositioningMultidayCoverageError):
            evaluate_foreign_positioning_multiday_coverage(
                daily_decisions=[decision(day, "long"), decision(day, "long")],
                maximum_holding_trading_days=5,
                evaluation_start=day,
                evaluation_end=day,
                windows=[],
            )


if __name__ == "__main__":
    unittest.main()
