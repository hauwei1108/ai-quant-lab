from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from tools.backtest.lib.overnight_gap_opening import (
    OvernightGapOpeningError,
    evaluate_overnight_gap_opening,
)


TAIPEI = ZoneInfo("Asia/Taipei")
CONTINUATION = "tx-overnight-gap-opening-confirmation-continuation"
REVERSAL = "tx-overnight-gap-opening-rejection-reversal"


def trading_days(count: int, start: date = date(2025, 11, 3)) -> list[date]:
    values: list[date] = []
    current = start
    while len(values) < count:
        if current.weekday() < 5:
            values.append(current)
        current += timedelta(days=1)
    return values


def third_wednesday(value: date) -> date:
    first = value.replace(day=1)
    return first.replace(day=1 + (2 - first.weekday()) % 7 + 14)


def r1_month(value: date) -> str:
    expiry = third_wednesday(value)
    if value <= expiry:
        return f"{value.year:04d}{value.month:02d}"
    if value.month == 12:
        return f"{value.year + 1:04d}01"
    return f"{value.year:04d}{value.month + 1:02d}"


def bars_for(day: date, opening: float, opening_close: float, final_close: float) -> list[dict]:
    start = datetime.combine(day, datetime.min.time(), tzinfo=TAIPEI).replace(hour=8, minute=46)
    bars: list[dict] = []
    previous = opening
    for index in range(300):
        close = opening_close if index == 0 else final_close if index == 299 else previous
        bars.append(
            {
                "timestamp": (start + timedelta(minutes=index)).isoformat(),
                "open": previous,
                "high": max(previous, close),
                "low": min(previous, close),
                "close": close,
                "volume": 1.0,
            }
        )
        previous = close
    return bars


def hypothesis(hypothesis_id: str) -> dict:
    rejection = hypothesis_id == REVERSAL
    return {
        "hypothesis_id": hypothesis_id,
        "parameters": {
            "reference_observations": 252,
            "minimum_prior_observations": 126,
            "absolute_gap_percentile": 0.80,
            "opening_bar_time": "08:46",
            "entry_bar_time": "08:47",
            "opening_response": "half_gap_rejection" if rejection else "same_direction_confirmation",
            "rejection_fraction": 0.50 if rejection else None,
            "exit": "day_session_close",
            "maximum_round_trips_per_day": 1,
            "end_of_day_flat": True,
        },
    }


def fixture(*, response: str) -> tuple[list[dict], list[dict], dict]:
    days = trading_days(140)
    daily: list[dict] = []
    minute: list[dict] = []
    previous_close = 1000.0
    for index, day in enumerate(days):
        final = index == len(days) - 1
        gap = 100.0 if final else float(1 + index % 20)
        opening = previous_close + gap
        if final and response == "rejection":
            opening_close = previous_close + gap * 0.5
            close = opening_close - 20
        elif final:
            opening_close = opening + 1
            close = opening_close + 20
        else:
            opening_close = opening
            close = 1000.0
        daily.append(
            {
                "date": day.isoformat(),
                "contract": r1_month(day),
                "open": opening,
                "close": close,
                "volume": 1000.0,
            }
        )
        minute.append(
            {
                "date": day.isoformat(),
                "contract": "TXFR1",
                "bars": bars_for(day, opening, opening_close, close),
            }
        )
        previous_close = close
    config = {
        "evaluation_start_date": days[-1].isoformat(),
        "evaluation_end_date": days[-1].isoformat(),
        "cost_points_per_side": 6,
        "annualization_periods": 252,
        "point_value_twd": 200,
    }
    return daily, minute, config


class OvernightGapOpeningTests(unittest.TestCase):
    def test_confirmation_continuation_enters_at_0847_and_is_flat_by_close(self) -> None:
        daily, minute, config = fixture(response="confirmation")

        result = evaluate_overnight_gap_opening(daily, minute, config, hypothesis(CONTINUATION))

        trade = result["trade_log"][0]
        self.assertEqual(trade["direction"], "long")
        self.assertTrue(trade["entry_timestamp"].endswith("08:47:00+08:00"))
        self.assertEqual(trade["net_pnl_points"], 8.0)
        self.assertEqual(trade["end_of_day_position"], 0)
        self.assertEqual(result["metrics"]["round_trips"], 1)

    def test_half_gap_rejection_enters_reversal_at_0847(self) -> None:
        daily, minute, config = fixture(response="rejection")

        result = evaluate_overnight_gap_opening(daily, minute, config, hypothesis(REVERSAL))

        trade = result["trade_log"][0]
        self.assertEqual(trade["direction"], "short")
        self.assertEqual(trade["rejection_fraction_observed"], 0.5)
        self.assertEqual(trade["net_pnl_points"], 8.0)

    def test_future_intraday_bar_cannot_change_signal_or_entry(self) -> None:
        daily, minute, config = fixture(response="confirmation")
        baseline = evaluate_overnight_gap_opening(daily, minute, config, hypothesis(CONTINUATION))
        minute[-1]["bars"][20].update({"open": 1, "high": 2, "low": 1, "close": 2})
        changed = evaluate_overnight_gap_opening(daily, minute, config, hypothesis(CONTINUATION))

        keys = ("direction", "entry_timestamp", "entry_price", "gap_points", "gap_boundary")
        self.assertEqual(
            {key: baseline["trade_log"][0][key] for key in keys},
            {key: changed["trade_log"][0][key] for key in keys},
        )

    def test_contract_mismatch_stays_cash(self) -> None:
        daily, minute, config = fixture(response="confirmation")
        daily[-1]["contract"] = "209912"

        result = evaluate_overnight_gap_opening(daily, minute, config, hypothesis(CONTINUATION))

        self.assertEqual(result["metrics"]["round_trips"], 0)
        self.assertEqual(result["metrics"]["contract_mismatch_cash_observations"], 1)

    def test_untraded_zero_price_deferred_contract_does_not_block_near_contract(self) -> None:
        daily, minute, config = fixture(response="confirmation")
        daily.append(
            {
                "date": daily[-1]["date"],
                "contract": "209912",
                "open": 0.0,
                "close": 0.0,
                "volume": 0.0,
            }
        )

        result = evaluate_overnight_gap_opening(daily, minute, config, hypothesis(CONTINUATION))

        self.assertEqual(result["metrics"]["round_trips"], 1)

    def test_only_exact_frozen_ids_and_parameters_are_accepted(self) -> None:
        daily, minute, config = fixture(response="confirmation")
        changed = hypothesis(CONTINUATION)
        changed["parameters"]["absolute_gap_percentile"] = 0.75

        with self.assertRaises(OvernightGapOpeningError) as raised:
            evaluate_overnight_gap_opening(daily, minute, config, changed)

        self.assertEqual(raised.exception.code, "overnight_gap_opening_parameters_invalid")


if __name__ == "__main__":
    unittest.main()
