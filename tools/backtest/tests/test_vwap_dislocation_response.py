from __future__ import annotations

import unittest
from datetime import date, datetime, time, timedelta

from tools.backtest.lib.vwap_dislocation_response import (
    CONTINUATION_ID,
    REVERSION_ID,
    VwapDislocationResponseError,
    evaluate_vwap_dislocation_response,
)


def hypothesis(hypothesis_id: str = CONTINUATION_ID) -> dict:
    return {
        "hypothesis_id": hypothesis_id,
        "parameters": {
            "observation_start": "08:46",
            "observation_end": "10:30",
            "vwap_price": "typical_price",
            "normalization": "completed_morning_range",
            "minimum_prior_observations": 126,
            "reference_lookback_observations": 252,
            "absolute_dislocation_percentile": 0.70,
            "response": "reversion" if hypothesis_id == REVERSION_ID else "continuation",
            "entry": "next_minute_open",
            "initial_stop_morning_range_multiple": 1.0,
            "exit": "day_session_close",
            "maximum_round_trips_per_day": 1,
            "end_of_day_flat": True,
        },
    }


def config() -> dict:
    return {
        "evaluation_start_date": "2020-01-01",
        "evaluation_end_date": "2020-12-31",
        "cost_points_per_side": 6,
        "annualization_periods": 252,
        "point_value_twd": 200,
    }


def minute_day(day: date, morning_shape: str, afternoon_move: float) -> dict:
    start = datetime.combine(day, time(8, 46))
    bars = []
    observation_bars = 105
    for index in range(300):
        if index < observation_bars:
            if morning_shape == "balanced":
                opening = 100 + (0.4 if index % 2 else -0.4)
                closing = 100 + (-0.4 if index % 2 else 0.4)
            else:
                opening = 100 + 10 * index / observation_bars
                closing = 100 + 10 * (index + 1) / observation_bars
        else:
            base = 100 if morning_shape == "balanced" else 110
            progress = (index - observation_bars) / (300 - observation_bars)
            next_progress = (index - observation_bars + 1) / (300 - observation_bars)
            opening = base + afternoon_move * progress
            closing = base + afternoon_move * next_progress
        bars.append(
            {
                "timestamp": (start + timedelta(minutes=index)).isoformat(),
                "open": opening,
                "high": max(opening, closing) + 0.05,
                "low": min(opening, closing) - 0.05,
                "close": closing,
                "volume": 10,
            }
        )
    return {"date": day.isoformat(), "bars": bars}


def sample_days() -> tuple[list[dict], list[str]]:
    start = date(2020, 1, 1)
    days = [minute_day(start + timedelta(days=index), "balanced", 0) for index in range(126)]
    days.append(minute_day(start + timedelta(days=126), "trend", 25))
    return days, [item["date"] for item in days]


class VwapDislocationResponseTests(unittest.TestCase):
    def test_continuation_uses_prior_only_boundary_and_enters_after_completed_1030(self) -> None:
        days, calendar = sample_days()

        result = evaluate_vwap_dislocation_response(days, calendar, config(), hypothesis())

        trade = result["round_trip_log"][0]
        self.assertEqual(trade["information_cutoff"][11:16], "10:30")
        self.assertEqual(trade["entry_timestamp"][11:16], "10:31")
        self.assertEqual(trade["reference_count"], 126)
        self.assertFalse(trade["reference_includes_current"])
        self.assertEqual(trade["direction"], "long")
        self.assertGreater(trade["net_pnl_points"], 0)
        self.assertEqual(trade["end_of_day_position"], 0)

    def test_reversion_changes_only_direction(self) -> None:
        days, calendar = sample_days()
        continuation = evaluate_vwap_dislocation_response(
            days, calendar, config(), hypothesis()
        )
        reversion = evaluate_vwap_dislocation_response(
            days, calendar, config(), hypothesis(REVERSION_ID)
        )

        first = continuation["round_trip_log"][0]
        second = reversion["round_trip_log"][0]
        for key in (
            "information_cutoff",
            "entry_timestamp",
            "entry_price",
            "morning_vwap",
            "absolute_dislocation_boundary",
        ):
            self.assertEqual(first[key], second[key])
        self.assertEqual(first["direction"], "long")
        self.assertEqual(second["direction"], "short")

    def test_future_afternoon_prices_cannot_change_signal_or_entry(self) -> None:
        days, calendar = sample_days()
        baseline = evaluate_vwap_dislocation_response(days, calendar, config(), hypothesis())
        changed_days, changed_calendar = sample_days()
        for bar in changed_days[-1]["bars"][105:]:
            bar["open"] += 15
            bar["high"] += 15
            bar["low"] += 15
            bar["close"] += 15
        changed = evaluate_vwap_dislocation_response(
            changed_days, changed_calendar, config(), hypothesis()
        )

        for key in (
            "information_cutoff",
            "direction",
            "morning_vwap",
            "absolute_dislocation_ratio",
            "absolute_dislocation_boundary",
        ):
            self.assertEqual(baseline["round_trip_log"][0][key], changed["round_trip_log"][0][key])

    def test_changed_frozen_parameter_is_rejected(self) -> None:
        changed = hypothesis()
        changed["parameters"]["observation_end"] = "11:00"

        with self.assertRaises(VwapDislocationResponseError) as raised:
            evaluate_vwap_dislocation_response([], [], config(), changed)

        self.assertEqual(raised.exception.code, "vwap_dislocation_parameters_invalid")


if __name__ == "__main__":
    unittest.main()
