from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from tools.backtest.lib.institutional_global_intraday import (
    evaluate_institutional_global_intraday,
)
from tools.backtest.tests.test_institutional_global_intraday import institutional_day


def completed_day_minutes(
    day: str,
    *,
    opening: float,
    entry_close: float,
    post_entry_high: float,
    post_entry_low: float,
    day_close: float,
    opening_high: float | None = None,
    opening_low: float | None = None,
) -> list[dict]:
    start = datetime.combine(
        date.fromisoformat(day),
        datetime.min.time(),
        tzinfo=ZoneInfo("Asia/Taipei"),
    ).replace(hour=8, minute=46)
    bars = []
    for index in range(300):
        bars.append(
            {
                "timestamp": (start + timedelta(minutes=index)).isoformat(),
                "open": opening if index == 0 else entry_close,
                "high": (
                    opening_high
                    if index == 0 and opening_high is not None
                    else post_entry_high
                ),
                "low": (
                    opening_low
                    if index == 0 and opening_low is not None
                    else post_entry_low
                ),
                "close": day_close if index == 299 else entry_close,
                "volume": 1,
            }
        )
    return bars


class ForeignPositioningRuntimeParityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.day_rows = [
            {"date": "2026-07-28", "contract": "202608", "open": 100.0, "high": 110.0, "low": 90.0, "close": 100.0},
            {"date": "2026-07-29", "contract": "202608", "open": 100.0, "high": 110.0, "low": 90.0, "close": 100.0},
            {"date": "2026-07-30", "contract": "202608", "open": 100.0, "high": 110.0, "low": 90.0, "close": 100.0},
            {"date": "2026-07-31", "contract": "202608", "open": 100.0, "high": 112.0, "low": 70.0, "close": 110.0},
        ]
        self.night_rows = [
            {"date": day, "contract": "202608", "open": 100.0, "close": 100.0}
            for day in ("2026-07-27", "2026-07-28", "2026-07-29", "2026-07-30")
        ]
        self.institutional_rows = [
            row
            for day, futures_net in (
                ("2026-07-27", 10),
                ("2026-07-28", 20),
                ("2026-07-29", 30),
                ("2026-07-30", 60),
            )
            for row in institutional_day(day, futures_net, 20)
        ]
        self.config = {
            "evaluation_start_date": "2026-07-31",
            "evaluation_end_date": "2026-07-31",
            "cost_points_per_side": 1,
            "annualization_periods": 252,
            "point_value_twd": 10,
        }
        self.hypothesis = {
            "parameters": {
                "mechanism": "foreign_options_agreement_only",
                "minimum_prior_position_observations": 2,
                "position_lookback_observations": 3,
                "position_strength_percentile": 0.50,
                "minimum_prior_us_observations": 2,
                "strong_move_lookback_observations": 3,
                "strong_move_percentile": 0.50,
                "minimum_prior_gap_observations": 2,
                "gap_lookback_observations": 3,
                "maximum_directional_gap_percentile": 0.70,
                "stop_range_lookback_days": 2,
                "stop_range_multiple": 1.0,
                "maximum_calendar_gap_days": 4,
                "require_futures_position_and_change_agreement": True,
                "end_of_day_flat": True,
                "maximum_round_trips_per_day": 1,
            }
        }

    def evaluate(self, bars: list[dict]) -> dict:
        minute_days = [
            {
                "date": day,
                "contract": "TMFR1",
                "bars": completed_day_minutes(
                    day,
                    opening=100.0,
                    entry_close=100.0,
                    post_entry_high=110.0,
                    post_entry_low=90.0,
                    day_close=100.0,
                ),
            }
            for day in ("2026-07-28", "2026-07-29", "2026-07-30")
        ]
        minute_days.append(
            {"date": "2026-07-31", "contract": "TMFR1", "bars": bars}
        )
        return evaluate_institutional_global_intraday(
            self.day_rows,
            self.night_rows,
            self.institutional_rows,
            [],
            self.config,
            self.hypothesis,
            minute_days=minute_days,
        )

    def test_completed_0846_open_checks_gap_and_close_sets_entry_price(self) -> None:
        result = self.evaluate(
            completed_day_minutes(
                "2026-07-31",
                opening=100.0,
                entry_close=103.0,
                post_entry_high=112.0,
                post_entry_low=99.0,
                day_close=110.0,
            )
        )

        trade = result["trade_log"][0]
        self.assertEqual(trade["opening_gap_observation_open"], 100.0)
        self.assertEqual(trade["entry_price"], 103.0)
        self.assertEqual(trade["entry_price_source"], "completed_08_46_close")
        self.assertEqual(trade["entry_observation_at"], "2026-07-31T08:46:00+08:00")
        self.assertEqual(trade["entry_market_delivery_month"], "202608")
        self.assertEqual(result["metrics"]["total_gross_pnl_points"], 7.0)

    def test_continuous_r1_cannot_fill_a_different_selected_month(self) -> None:
        selected_next_month_days = [
            {**row, "contract": "202609"}
            for row in self.day_rows
        ]
        selected_next_month_nights = [
            {**row, "contract": "202609"}
            for row in self.night_rows
        ]
        minute_days = [
            {
                "date": day,
                "contract": "TMFR1",
                "bars": completed_day_minutes(
                    day,
                    opening=100.0,
                    entry_close=103.0,
                    post_entry_high=112.0,
                    post_entry_low=99.0,
                    day_close=110.0,
                ),
            }
            for day in ("2026-07-28", "2026-07-29", "2026-07-30", "2026-07-31")
        ]

        result = evaluate_institutional_global_intraday(
            selected_next_month_days,
            selected_next_month_nights,
            self.institutional_rows,
            [],
            self.config,
            self.hypothesis,
            minute_days=minute_days,
        )

        self.assertEqual(result["metrics"]["round_trips"], 0)
        self.assertEqual(
            result["metrics"]["entry_contract_mismatch_cash_observations"],
            1,
        )

    def test_pre_entry_0846_excursion_cannot_trigger_post_entry_stop(self) -> None:
        result = self.evaluate(
            completed_day_minutes(
                "2026-07-31",
                opening=100.0,
                entry_close=100.0,
                opening_high=112.0,
                opening_low=70.0,
                post_entry_high=112.0,
                post_entry_low=99.0,
                day_close=110.0,
            )
        )

        self.assertEqual(result["trade_log"][0]["exit_reason"], "day_close")
        self.assertEqual(result["metrics"]["volatility_stop_exits"], 0)

    def test_missing_completed_0846_observation_stays_cash(self) -> None:
        warmup_minutes = [
            {
                "date": day,
                "contract": "TMFR1",
                "bars": completed_day_minutes(
                    day,
                    opening=100.0,
                    entry_close=100.0,
                    post_entry_high=110.0,
                    post_entry_low=90.0,
                    day_close=100.0,
                ),
            }
            for day in ("2026-07-28", "2026-07-29", "2026-07-30")
        ]
        result = evaluate_institutional_global_intraday(
            self.day_rows,
            self.night_rows,
            self.institutional_rows,
            [],
            self.config,
            self.hypothesis,
            minute_days=warmup_minutes,
        )

        self.assertEqual(result["metrics"]["round_trips"], 0)
        self.assertEqual(
            result["metrics"]["missing_entry_observation_cash_observations"],
            1,
        )


if __name__ == "__main__":
    unittest.main()
