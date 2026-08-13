from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

from tools.backtest.lib.market_open_interest_intraday import (
    evaluate_market_open_interest_intraday,
)


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "backtest.py"
SPEC = importlib.util.spec_from_file_location("market_open_interest_backtest_cli", MODULE_PATH)
BACKTEST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BACKTEST)


def hypothesis(mechanism: str) -> dict:
    return {
        "parameters": {
            "mechanism": mechanism,
            "minimum_prior_observations": 2,
            "lookback_observations": 3,
            "return_strength_percentile": 0.5,
            "open_interest_strength_percentile": 0.5,
            "minimum_prior_night_observations": 2,
            "night_lookback_observations": 3,
            "night_strength_percentile": 0.5,
            "stop_range_lookback_days": 2,
            "stop_range_multiple": 2.0,
            "maximum_calendar_gap_days": 4,
            "maximum_round_trips_per_day": 1,
            "end_of_day_flat": True,
        }
    }


def day_rows(execution_open_interest: float = 5000) -> list[dict]:
    values = [
        ("2021-12-31", 100.0, 102.0, 99.0, 100.2, 1000.0),
        ("2022-01-03", 100.0, 103.0, 99.0, 101.0, 1010.0),
        ("2022-01-04", 100.0, 104.0, 99.0, 102.0, 1030.0),
        ("2022-01-05", 100.0, 106.0, 99.0, 105.0, 1200.0),
        ("2022-01-06", 106.0, 112.0, 105.0, 110.0, execution_open_interest),
    ]
    return [
        {
            "date": day,
            "contract": "202201",
            "open": opening,
            "high": high,
            "low": low,
            "close": close,
            "volume": 1000.0,
            "open_interest": open_interest,
        }
        for day, opening, high, low, close, open_interest in values
    ]


class MarketOpenInterestIntradayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = {
            "evaluation_start_date": "2022-01-06",
            "evaluation_end_date": "2022-01-06",
            "cost_points_per_side": 1,
            "annualization_periods": 252,
            "point_value_twd": 200,
        }

    def test_execution_day_open_interest_cannot_change_prior_day_trade(self) -> None:
        high_current = evaluate_market_open_interest_intraday(
            day_rows(5000),
            [],
            self.config,
            hypothesis("build_continuation"),
        )
        low_current = evaluate_market_open_interest_intraday(
            day_rows(1),
            [],
            self.config,
            hypothesis("build_continuation"),
        )

        self.assertEqual(high_current["trade_log"][0]["direction"], "long")
        self.assertEqual(high_current["trade_log"][0]["signal_date"], "2022-01-05")
        self.assertEqual(high_current["trade_log"], low_current["trade_log"])
        self.assertEqual(high_current["metrics"]["total_gross_pnl_points"], 4.0)
        self.assertEqual(high_current["metrics"]["total_pnl_points"], 2.0)
        self.assertEqual(high_current["metrics"]["max_drawdown"], 0.0)
        self.assertIsNone(high_current["metrics"]["trade_pnl_t_statistic"])

    def test_large_open_interest_decline_after_price_move_reverses(self) -> None:
        rows = day_rows()
        rows[3]["open_interest"] = 800.0

        result = evaluate_market_open_interest_intraday(
            rows,
            [],
            self.config,
            hypothesis("liquidation_reversal"),
        )

        self.assertEqual(result["trade_log"][0]["direction"], "short")
        self.assertLess(result["trade_log"][0]["open_interest_change_ratio"], 0)

    def test_completed_night_confirmation_is_information_only(self) -> None:
        nights = [
            {"date": "2021-12-31", "contract": "202201", "open": 100.0, "close": 100.1},
            {"date": "2022-01-03", "contract": "202201", "open": 100.0, "close": 100.2},
            {"date": "2022-01-04", "contract": "202201", "open": 100.0, "close": 100.5},
            {"date": "2022-01-05", "contract": "202201", "open": 100.0, "close": 103.0},
        ]

        result = evaluate_market_open_interest_intraday(
            day_rows(),
            nights,
            self.config,
            hypothesis("build_night_agreement"),
        )

        self.assertEqual(result["trade_log"][0]["direction"], "long")
        self.assertEqual(result["trade_log"][0]["night_context_date"], "2022-01-05")
        self.assertEqual(result["metrics"]["overnight_exposure_observations"], 0)
        self.assertEqual(result["metrics"]["end_of_day_open_position_observations"], 0)

    def test_strong_night_rejection_follows_completed_night_direction(self) -> None:
        nights = [
            {"date": "2021-12-31", "contract": "202201", "open": 100.0, "close": 100.1},
            {"date": "2022-01-03", "contract": "202201", "open": 100.0, "close": 100.2},
            {"date": "2022-01-04", "contract": "202201", "open": 100.0, "close": 100.5},
            {"date": "2022-01-05", "contract": "202201", "open": 100.0, "close": 97.0},
        ]

        result = evaluate_market_open_interest_intraday(
            day_rows(),
            nights,
            self.config,
            hypothesis("build_night_rejection"),
        )

        self.assertEqual(result["trade_log"][0]["direction"], "short")
        self.assertLess(result["trade_log"][0]["night_return"], 0)

    def test_cli_exposes_engine_as_research_only(self) -> None:
        self.assertIn("tx-market-open-interest-intraday", BACKTEST.SUPPORTED_STRATEGIES)
        self.assertIn("tx-market-open-interest-intraday", BACKTEST.RESEARCH_ONLY_ENGINES)

    def test_cli_contract_rows_preserve_total_market_open_interest(self) -> None:
        rows = BACKTEST.contract_series(
            [
                {
                    "date": "2022-01-05",
                    "contract_date": "202201",
                    "trading_session": "position",
                    "open": 100,
                    "max": 105,
                    "min": 99,
                    "close": 104,
                    "volume": 1000,
                    "open_interest": 12345,
                }
            ],
            "day",
        )

        self.assertEqual(rows[0]["open_interest"], 12345.0)

    def test_missing_prior_open_interest_keeps_execution_day_in_cash(self) -> None:
        rows = day_rows()
        rows[3]["open_interest"] = None

        result = evaluate_market_open_interest_intraday(
            rows,
            [],
            self.config,
            hypothesis("build_continuation"),
        )

        self.assertEqual(result["metrics"]["round_trips"], 0)
        self.assertEqual(result["period_log"][0]["position"], 0)

    def test_stale_same_contract_open_interest_is_not_treated_as_previous_day(self) -> None:
        rows = day_rows()
        rows[0]["date"] = "2021-11-30"
        rows[1]["date"] = "2021-12-01"
        rows[2]["date"] = "2021-12-02"

        result = evaluate_market_open_interest_intraday(
            rows,
            [],
            self.config,
            hypothesis("build_continuation"),
        )

        self.assertEqual(result["metrics"]["round_trips"], 0)


if __name__ == "__main__":
    unittest.main()
