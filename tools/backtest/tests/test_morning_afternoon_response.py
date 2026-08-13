from __future__ import annotations

import unittest
from datetime import date, datetime, time, timedelta

from tools.backtest.lib.morning_afternoon_response import (
    CONTINUATION_ID,
    REVERSAL_ID,
    MorningAfternoonResponseError,
    evaluate_morning_afternoon_response,
)


def hypothesis(hypothesis_id: str = CONTINUATION_ID) -> dict:
    return {
        "hypothesis_id": hypothesis_id,
        "parameters": {
            "observation_start": "08:46",
            "observation_end": "11:00",
            "minimum_prior_observations": 126,
            "reference_lookback_observations": 252,
            "absolute_morning_return_percentile": 0.70,
            "minimum_directional_efficiency": 0.35,
            "response": "reversal" if hypothesis_id == REVERSAL_ID else "continuation",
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


def minute_day(day: date, morning_move: float, afternoon_move: float) -> dict:
    start = datetime.combine(day, time(8, 46))
    bars = []
    morning_bars = 135
    for index in range(300):
        if index < morning_bars:
            opening = 100 + morning_move * index / morning_bars
            closing = 100 + morning_move * (index + 1) / morning_bars
        else:
            opening = 100 + morning_move + afternoon_move * (index - morning_bars) / (300 - morning_bars)
            closing = 100 + morning_move + afternoon_move * (index - morning_bars + 1) / (300 - morning_bars)
        bars.append(
            {
                "timestamp": (start + timedelta(minutes=index)).isoformat(),
                "open": opening,
                "high": max(opening, closing) + 0.01,
                "low": min(opening, closing) - 0.01,
                "close": closing,
                "volume": 10,
            }
        )
    return {"date": day.isoformat(), "bars": bars}


def sample_days() -> tuple[list[dict], list[str]]:
    start = date(2020, 1, 1)
    days = [minute_day(start + timedelta(days=index), 1.0, 0.0) for index in range(126)]
    days.append(minute_day(start + timedelta(days=126), 5.0, 25.0))
    return days, [item["date"] for item in days]


class MorningAfternoonResponseTests(unittest.TestCase):
    def test_continuation_uses_prior_only_boundary_and_enters_after_completed_1100(self) -> None:
        days, calendar = sample_days()

        result = evaluate_morning_afternoon_response(days, calendar, config(), hypothesis())

        trade = result["round_trip_log"][0]
        self.assertEqual(trade["information_cutoff"][11:16], "11:00")
        self.assertEqual(trade["entry_timestamp"][11:16], "11:01")
        self.assertEqual(trade["reference_count"], 126)
        self.assertFalse(trade["reference_includes_current"])
        self.assertEqual(trade["direction"], "long")
        self.assertGreater(trade["net_pnl_points"], 0)
        self.assertEqual(trade["end_of_day_position"], 0)

    def test_reversal_uses_opposite_direction_without_changing_signal_or_entry(self) -> None:
        days, calendar = sample_days()
        continuation = evaluate_morning_afternoon_response(days, calendar, config(), hypothesis())
        reversal = evaluate_morning_afternoon_response(days, calendar, config(), hypothesis(REVERSAL_ID))

        first = continuation["round_trip_log"][0]
        second = reversal["round_trip_log"][0]
        self.assertEqual(first["information_cutoff"], second["information_cutoff"])
        self.assertEqual(first["entry_timestamp"], second["entry_timestamp"])
        self.assertEqual(first["entry_price"], second["entry_price"])
        self.assertEqual(first["direction"], "long")
        self.assertEqual(second["direction"], "short")

    def test_future_afternoon_close_cannot_change_signal_or_entry(self) -> None:
        days, calendar = sample_days()
        baseline = evaluate_morning_afternoon_response(days, calendar, config(), hypothesis())
        changed_days, changed_calendar = sample_days()
        for bar in changed_days[-1]["bars"][135:]:
            bar["open"] -= 10
            bar["high"] -= 10
            bar["low"] -= 10
            bar["close"] -= 10
        changed = evaluate_morning_afternoon_response(changed_days, changed_calendar, config(), hypothesis())

        for key in ("information_cutoff", "entry_timestamp", "direction"):
            self.assertEqual(baseline["round_trip_log"][0][key], changed["round_trip_log"][0][key])

    def test_changed_frozen_parameter_is_rejected(self) -> None:
        changed = hypothesis()
        changed["parameters"]["observation_end"] = "10:30"

        with self.assertRaises(MorningAfternoonResponseError) as raised:
            evaluate_morning_afternoon_response([], [], config(), changed)

        self.assertEqual(raised.exception.code, "morning_afternoon_parameters_invalid")


if __name__ == "__main__":
    unittest.main()
