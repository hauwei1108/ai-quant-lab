from __future__ import annotations

import unittest

from tools.backtest.lib.global_risk_intraday import (
    GlobalRiskIntradayError,
    evaluate_global_risk_intraday,
)


class GlobalRiskIntradayTests(unittest.TestCase):
    def test_nasdaq_leadership_uses_only_prior_spread_history_and_finishes_day_flat(self) -> None:
        us_rows = [
            {"date": "2026-07-27", "sp500_close": 100.0, "nasdaq_close": 200.0, "vix_close": 20.0},
            {"date": "2026-07-28", "sp500_close": 101.0, "nasdaq_close": 202.0, "vix_close": 19.0},
            {"date": "2026-07-29", "sp500_close": 102.01, "nasdaq_close": 204.02, "vix_close": 18.0},
            {"date": "2026-07-30", "sp500_close": 103.0301, "nasdaq_close": 210.1406, "vix_close": 17.0},
        ]
        hypothesis = {
            "parameters": {
                "mechanism": "nasdaq_leadership_transfer",
                "minimum_prior_us_observations": 2,
                "strong_move_lookback_observations": 3,
                "strong_move_percentile": 0.50,
                "leadership_lookback_observations": 3,
                "leadership_percentile": 0.50,
                "minimum_equity_composite_absolute_return": 0.005,
                "underreaction_maximum_ratio": 0.50,
                "overreaction_minimum_ratio": 1.50,
                "maximum_calendar_gap_days": 4,
                "require_equity_direction_agreement": True,
                "require_vix_confirmation": True,
                "end_of_day_flat": True,
            }
        }
        config = {
            "evaluation_start_date": "2026-07-31",
            "evaluation_end_date": "2026-07-31",
            "cost_points_per_side": 1,
            "annualization_periods": 252,
            "point_value_twd": 10,
        }

        result = evaluate_global_risk_intraday(
            [{"date": "2026-07-31", "contract": "202608", "open": 100.0, "close": 110.0}],
            [{"date": "2026-07-30", "contract": "202608", "open": 100.0, "close": 100.5}],
            us_rows,
            config,
            hypothesis,
        )

        self.assertEqual(result["metrics"]["round_trips"], 1)
        self.assertEqual(result["metrics"]["total_gross_pnl_points"], 10.0)
        self.assertEqual(result["metrics"]["total_pnl_points"], 8.0)
        self.assertEqual(result["metrics"]["overnight_exposure_observations"], 0)
        self.assertEqual(result["period_log"][0]["end_of_day_position"], 0)
        trade = result["trade_log"][0]
        self.assertEqual(trade["direction"], "long")
        self.assertGreater(trade["nasdaq_leadership_magnitude"], 0.0)
        self.assertEqual(trade["nasdaq_leadership_threshold"], 0.0)

    def test_nasdaq_leadership_rejects_when_nasdaq_lags_same_direction_move(self) -> None:
        us_rows = [
            {"date": "2026-07-27", "sp500_close": 100.0, "nasdaq_close": 200.0, "vix_close": 20.0},
            {"date": "2026-07-28", "sp500_close": 101.0, "nasdaq_close": 202.0, "vix_close": 19.0},
            {"date": "2026-07-29", "sp500_close": 102.01, "nasdaq_close": 204.02, "vix_close": 18.0},
            {"date": "2026-07-30", "sp500_close": 105.0703, "nasdaq_close": 206.0602, "vix_close": 17.0},
        ]
        hypothesis = {
            "parameters": {
                "mechanism": "nasdaq_leadership_transfer",
                "minimum_prior_us_observations": 2,
                "strong_move_lookback_observations": 3,
                "strong_move_percentile": 0.50,
                "leadership_lookback_observations": 3,
                "leadership_percentile": 0.50,
                "minimum_equity_composite_absolute_return": 0.005,
                "underreaction_maximum_ratio": 0.50,
                "overreaction_minimum_ratio": 1.50,
                "maximum_calendar_gap_days": 4,
                "require_equity_direction_agreement": True,
                "require_vix_confirmation": True,
                "end_of_day_flat": True,
            }
        }
        config = {
            "evaluation_start_date": "2026-07-31",
            "evaluation_end_date": "2026-07-31",
            "cost_points_per_side": 1,
            "annualization_periods": 252,
            "point_value_twd": 10,
        }

        result = evaluate_global_risk_intraday(
            [{"date": "2026-07-31", "contract": "202608", "open": 100.0, "close": 110.0}],
            [{"date": "2026-07-30", "contract": "202608", "open": 100.0, "close": 100.5}],
            us_rows,
            config,
            hypothesis,
        )

        self.assertEqual(result["metrics"]["round_trips"], 0)

    def test_underreaction_uses_only_prior_us_history_and_finishes_day_flat(self) -> None:
        us_rows = [
            {"date": "2026-07-27", "sp500_close": 100.0, "nasdaq_close": 200.0, "vix_close": 20.0},
            {"date": "2026-07-28", "sp500_close": 101.0, "nasdaq_close": 202.0, "vix_close": 19.0},
            {"date": "2026-07-29", "sp500_close": 101.5, "nasdaq_close": 203.0, "vix_close": 18.5},
            {"date": "2026-07-30", "sp500_close": 104.0, "nasdaq_close": 208.0, "vix_close": 16.0},
        ]
        night_rows = [
            {
                "date": "2026-07-30",
                "contract": "202608",
                "open": 100.0,
                "close": 100.5,
            }
        ]
        day_rows = [
            {
                "date": "2026-07-31",
                "contract": "202608",
                "open": 100.0,
                "close": 110.0,
            }
        ]
        hypothesis = {
            "parameters": {
                "mechanism": "night_underreaction_continuation",
                "minimum_prior_us_observations": 2,
                "strong_move_lookback_observations": 3,
                "strong_move_percentile": 0.50,
                "underreaction_maximum_ratio": 0.50,
                "overreaction_minimum_ratio": 1.50,
                "maximum_calendar_gap_days": 4,
                "require_equity_direction_agreement": True,
                "require_vix_confirmation": True,
                "end_of_day_flat": True,
            }
        }
        config = {
            "evaluation_start_date": "2026-07-31",
            "evaluation_end_date": "2026-07-31",
            "cost_points_per_side": 1,
            "annualization_periods": 252,
            "point_value_twd": 200,
        }

        result = evaluate_global_risk_intraday(
            day_rows,
            night_rows,
            us_rows,
            config,
            hypothesis,
        )

        self.assertEqual(result["metrics"]["round_trips"], 1)
        self.assertEqual(result["metrics"]["total_gross_pnl_points"], 10.0)
        self.assertEqual(result["metrics"]["total_pnl_points"], 8.0)
        self.assertEqual(result["metrics"]["overnight_exposure_observations"], 0)
        self.assertEqual(result["period_log"][0]["end_of_day_position"], 0)
        self.assertEqual(result["trade_log"][0]["us_date"], "2026-07-30")
        self.assertEqual(result["trade_log"][0]["direction"], "long")

    def test_missing_exact_night_context_stays_cash(self) -> None:
        us_rows = [
            {"date": "2026-07-27", "sp500_close": 100.0, "nasdaq_close": 200.0, "vix_close": 20.0},
            {"date": "2026-07-28", "sp500_close": 101.0, "nasdaq_close": 202.0, "vix_close": 19.0},
            {"date": "2026-07-29", "sp500_close": 101.5, "nasdaq_close": 203.0, "vix_close": 18.5},
            {"date": "2026-07-30", "sp500_close": 104.0, "nasdaq_close": 208.0, "vix_close": 16.0},
        ]
        hypothesis = {
            "parameters": {
                "mechanism": "night_underreaction_continuation",
                "minimum_prior_us_observations": 2,
                "strong_move_lookback_observations": 3,
                "strong_move_percentile": 0.50,
                "underreaction_maximum_ratio": 0.50,
                "overreaction_minimum_ratio": 1.50,
                "maximum_calendar_gap_days": 4,
                "require_equity_direction_agreement": True,
                "require_vix_confirmation": True,
                "end_of_day_flat": True,
            }
        }
        config = {
            "evaluation_start_date": "2026-07-31",
            "evaluation_end_date": "2026-07-31",
            "cost_points_per_side": 1,
            "annualization_periods": 252,
            "point_value_twd": 200,
        }

        result = evaluate_global_risk_intraday(
            [{"date": "2026-07-31", "contract": "202608", "open": 100.0, "close": 110.0}],
            [],
            us_rows,
            config,
            hypothesis,
        )

        self.assertEqual(result["metrics"]["round_trips"], 0)
        self.assertEqual(result["metrics"]["missing_context_cash_observations"], 1)

    def test_completed_night_contract_selects_execution_without_day_volume_lookahead(self) -> None:
        us_rows = [
            {"date": "2026-07-27", "sp500_close": 100.0, "nasdaq_close": 200.0, "vix_close": 20.0},
            {"date": "2026-07-28", "sp500_close": 101.0, "nasdaq_close": 202.0, "vix_close": 19.0},
            {"date": "2026-07-29", "sp500_close": 101.5, "nasdaq_close": 203.0, "vix_close": 18.5},
            {"date": "2026-07-30", "sp500_close": 104.0, "nasdaq_close": 208.0, "vix_close": 16.0},
        ]
        hypothesis = {
            "parameters": {
                "mechanism": "coherent_us_risk_transfer",
                "minimum_prior_us_observations": 2,
                "strong_move_lookback_observations": 3,
                "strong_move_percentile": 0.50,
                "underreaction_maximum_ratio": 0.50,
                "overreaction_minimum_ratio": 1.50,
                "maximum_calendar_gap_days": 4,
                "require_equity_direction_agreement": True,
                "require_vix_confirmation": True,
                "end_of_day_flat": True,
            }
        }
        config = {
            "evaluation_start_date": "2026-07-31",
            "evaluation_end_date": "2026-07-31",
            "cost_points_per_side": 1,
            "annualization_periods": 252,
            "point_value_twd": 200,
        }

        result = evaluate_global_risk_intraday(
            [
                {"date": "2026-07-31", "contract": "202608", "open": 100.0, "close": 110.0},
                {"date": "2026-07-31", "contract": "202609", "open": 100.0, "close": 200.0},
            ],
            [{"date": "2026-07-30", "contract": "202608", "open": 100.0, "close": 100.5}],
            us_rows,
            config,
            hypothesis,
        )

        self.assertEqual(result["sample"]["observations"], 1)
        self.assertEqual(result["metrics"]["total_gross_pnl_points"], 10.0)
        self.assertEqual(result["trade_log"][0]["contract"], "202608")

    def test_rejects_any_rule_that_can_leave_an_overnight_position(self) -> None:
        with self.assertRaises(GlobalRiskIntradayError):
            evaluate_global_risk_intraday(
                [],
                [],
                [],
                {
                    "evaluation_start_date": "2026-07-31",
                    "evaluation_end_date": "2026-07-31",
                    "cost_points_per_side": 1,
                    "annualization_periods": 252,
                    "point_value_twd": 200,
                },
                {
                    "parameters": {
                        "mechanism": "coherent_us_risk_transfer",
                        "minimum_prior_us_observations": 2,
                        "strong_move_lookback_observations": 3,
                        "strong_move_percentile": 0.50,
                        "underreaction_maximum_ratio": 0.50,
                        "overreaction_minimum_ratio": 1.50,
                        "maximum_calendar_gap_days": 4,
                        "require_equity_direction_agreement": True,
                        "require_vix_confirmation": True,
                        "end_of_day_flat": False,
                    }
                },
            )


if __name__ == "__main__":
    unittest.main()
