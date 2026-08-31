"""Shared deterministic selector for one monthly TXO ATM settlement pair."""

from __future__ import annotations

from collections import defaultdict
import math
from typing import Any


def select_atm_settlement_pair(
    rows: list[dict[str, Any]],
    *,
    futures_price: float,
    maximum_error: float,
    minimum_open_interest: float,
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Return the closest same-strike Call/Put pair satisfying the frozen seam."""

    by_strike: dict[float, dict[str, dict[str, Any]]] = defaultdict(dict)
    for row in rows:
        call_put = row.get("call_put")
        if call_put not in {"call", "put"}:
            continue
        try:
            strike = float(row["strike_price"])
            settlement = float(row["settlement_price"])
            open_interest = float(row["open_interest"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if (
            not all(math.isfinite(value) for value in (strike, settlement, open_interest))
            or strike <= 0
            or settlement <= 0
            or open_interest < minimum_open_interest
            or abs(strike / futures_price - 1.0) > maximum_error
        ):
            continue
        legs = by_strike[strike]
        if call_put in legs:
            raise ValueError("duplicate ATM option strike leg")
        legs[str(call_put)] = row
    pairs = [
        (abs(strike / futures_price - 1.0), strike, legs["call"], legs["put"])
        for strike, legs in by_strike.items()
        if set(legs) == {"call", "put"}
    ]
    if not pairs:
        return None
    _, _, call, put = min(pairs, key=lambda item: (item[0], item[1]))
    return call, put
