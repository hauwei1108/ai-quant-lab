"""Shared deterministic Bull opening-VWAP observation seam."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
import math
from typing import Any
from zoneinfo import ZoneInfo


TAIPEI = ZoneInfo("Asia/Taipei")


@dataclass(frozen=True)
class BullOpeningVwapObservation:
    accepted: bool
    reason: str
    first_open: float | None
    opening_vwap: float | None
    signal_close: float | None


def evaluate_bull_opening_vwap_observation(
    trading_day: date,
    minute_day: dict[str, Any] | None,
) -> BullOpeningVwapObservation:
    """Validate one complete TXFR1 day and evaluate the frozen 09:15 rule.

    The Interface owns the full 08:46–13:45 minute-shape contract. Callers get
    only the completed 08:46 open and the frozen Bull VWAP acceptance result.
    """

    if (
        not isinstance(minute_day, dict)
        or minute_day.get("contract") != "TXFR1"
        or not isinstance(minute_day.get("bars"), list)
        or len(minute_day["bars"]) != 300
    ):
        return BullOpeningVwapObservation(
            False, "incomplete_minute_day", None, None, None
        )
    expected_start = datetime.combine(
        trading_day,
        datetime.min.time(),
        tzinfo=TAIPEI,
    ).replace(hour=8, minute=46)
    bars: list[dict[str, Any]] = []
    for index, raw in enumerate(minute_day["bars"]):
        if not isinstance(raw, dict):
            return BullOpeningVwapObservation(
                False, "incomplete_minute_day", None, None, None
            )
        try:
            timestamp = datetime.fromisoformat(str(raw.get("timestamp")))
            bar_open, high, low, close, volume = (
                float(raw[field])
                for field in ("open", "high", "low", "close", "volume")
            )
        except (KeyError, TypeError, ValueError, OverflowError):
            return BullOpeningVwapObservation(
                False, "incomplete_minute_day", None, None, None
            )
        prices = (bar_open, high, low, close)
        if (
            timestamp != expected_start + timedelta(minutes=index)
            or not all(math.isfinite(value) and value > 0 for value in prices)
            or not math.isfinite(volume)
            or volume < 0
            or high < max(bar_open, close)
            or low > min(bar_open, close)
            or low > high
        ):
            return BullOpeningVwapObservation(
                False, "incomplete_minute_day", None, None, None
            )
        bars.append(raw)

    first_open = float(bars[0]["open"])
    opening_bars = bars[:30]
    total_volume = sum(float(bar["volume"]) for bar in opening_bars)
    if not math.isfinite(total_volume) or total_volume <= 0:
        return BullOpeningVwapObservation(
            False,
            "zero_or_invalid_opening_volume",
            first_open,
            None,
            None,
        )
    weighted_sum = sum(
        (
            (float(bar["high"]) + float(bar["low"]) + float(bar["close"]))
            / 3.0
        )
        * float(bar["volume"])
        for bar in opening_bars
    )
    opening_vwap = weighted_sum / total_volume
    signal_close = float(opening_bars[-1]["close"])
    if not math.isfinite(opening_vwap) or not signal_close > opening_vwap:
        return BullOpeningVwapObservation(
            False,
            "close_not_strictly_above_opening_vwap",
            first_open,
            opening_vwap,
            signal_close,
        )
    return BullOpeningVwapObservation(
        True,
        "bull_opening_vwap_acceptance",
        first_open,
        opening_vwap,
        signal_close,
    )
