"""Shared deterministic seam for paired-strike monthly TXO open interest."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
import math
from typing import Any


class TxoOpenInterestChainError(ValueError):
    pass


@dataclass(frozen=True)
class PairedOpenInterestChain:
    combined_by_strike: dict[float, float]
    unique_maximum_strike: float | None
    weighted_center: float


def select_monthly_option_contract(
    trading_day: date,
    contracts: set[str],
    minimum_calendar_days: int,
    maximum_calendar_days: int,
) -> str | None:
    """Select the nearest valid YYYYMM contract inside one frozen expiry band."""

    eligible: list[tuple[int, str]] = []
    for contract in contracts:
        if len(contract) != 6 or not contract.isdigit():
            continue
        year, month = int(contract[:4]), int(contract[4:])
        if month < 1 or month > 12:
            continue
        first = date(year, month, 1)
        third_wednesday = first + timedelta(days=(2 - first.weekday()) % 7 + 14)
        days = (third_wednesday - trading_day).days
        if minimum_calendar_days <= days <= maximum_calendar_days:
            eligible.append((days, contract))
    return min(eligible)[1] if eligible else None


def build_paired_open_interest_chain(
    rows: list[dict[str, Any]], *, minimum_distinct_strikes: int
) -> PairedOpenInterestChain | None:
    """Return one complete Call+Put chain or None when coverage is insufficient."""

    if minimum_distinct_strikes < 1:
        raise TxoOpenInterestChainError("minimum distinct strikes must be positive")
    by_strike: dict[float, dict[str, float]] = {}
    for row in rows:
        call_put = row.get("call_put")
        if call_put not in {"call", "put"}:
            continue
        try:
            strike = float(row["strike_price"])
            open_interest = float(row["open_interest"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if (
            not math.isfinite(strike)
            or not math.isfinite(open_interest)
            or strike <= 0
            or open_interest < 0
        ):
            continue
        legs = by_strike.setdefault(strike, {})
        if call_put in legs:
            raise TxoOpenInterestChainError("duplicate strike leg")
        legs[str(call_put)] = open_interest
    combined = {
        strike: legs["call"] + legs["put"]
        for strike, legs in by_strike.items()
        if set(legs) == {"call", "put"}
    }
    if len(combined) < minimum_distinct_strikes:
        return None
    total = sum(combined.values())
    if not math.isfinite(total) or total <= 0:
        return None
    maximum = max(combined.values())
    leaders = [strike for strike, value in combined.items() if value == maximum]
    weighted_center = sum(strike * value for strike, value in combined.items()) / total
    return PairedOpenInterestChain(
        combined_by_strike=dict(sorted(combined.items())),
        unique_maximum_strike=leaders[0] if len(leaders) == 1 else None,
        weighted_center=weighted_center,
    )
