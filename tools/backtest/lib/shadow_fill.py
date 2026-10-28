"""Per-strategy shadow fill: the backtest's own fill program on one Paper day.

The shadow ledger records "what would this strategy have done" for every
roster strategy, selected or not.  It reuses the frozen fill programs that the
Development backtests ran (`strategy_api.day_flat_fixed_stop_fill` for the
government-bank and lending-fee candidates, the sector engine's
`_relative_minute_exit`) on the operational Session Evidence.  It has no
selection, Risk, Broker or order authority and never changes a Paper fill.
"""
from __future__ import annotations

from datetime import datetime, timedelta
import math
from typing import Any, Mapping, Sequence

from tools.backtest.lib import sector_leadership_intraday as sector
from tools.backtest.lib import strategy_api
from tools.backtest.lib import tmf_paper_candidates as paper

SECTOR_ENGINE = "tmf-twse-sector-relative-strength-sideway-reversal-intraday"
SECTOR_EXIT_AT = "13:43"
SECTOR_STOP_POINTS = 380.0
COST_POINTS_PER_SIDE = 6.0
POINT_VALUE_TWD = 10.0
# The backtest's Shioaji snapshots label a minute bar by its end minute
# (08:46..13:45); operational Session Evidence labels the same bar by its
# start minute (08:45..13:44).  Shadow fills shift evidence to the backtest
# convention so the frozen programs read the identical physical bar.
LABEL_CONVENTION = "source_minute_end_label"
SUPPORTED_ENGINES = (paper.BANK, paper.FEE, SECTOR_ENGINE)
STATUSES = ("filled", "blocked", "not_observed", "not_supported")


class ShadowFillError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def historical_bar_labels(bars: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Relabel start-minute Session Evidence bars with the backtest's end-minute labels."""
    shifted = []
    for bar in bars:
        try:
            at = datetime.fromisoformat(str(bar["timestamp"]))
        except (KeyError, TypeError, ValueError) as exc:
            raise ShadowFillError("minute_timestamp_invalid", "Session Evidence bar has no ISO timestamp") from exc
        if at.tzinfo is None:
            raise ShadowFillError("minute_timestamp_invalid", "Session Evidence bar has no explicit timezone")
        shifted.append({**bar, "timestamp": (at + timedelta(minutes=1)).isoformat()})
    return shifted


def base_record(engine_id: str) -> dict[str, Any]:
    """The authority-free envelope every shadow fill status shares."""
    return {
        "engine_id": engine_id, "label_convention": LABEL_CONVENTION, "cost_points_per_side": COST_POINTS_PER_SIDE,
        "point_value_twd": POINT_VALUE_TWD, "maximum_contracts": 1, "order_effect": "none", "paper_effect": "none",
        "risk_effect": "none", "broker_effect": "none", "live_effect": "none",
    }


def _filled(base: dict[str, Any], *, side: str, entry: float, exit_price: float, entry_label: str, exit_label: str, exit_reason: str) -> dict[str, Any]:
    sign = 1 if side == "long" else -1
    gross = sign * (exit_price - entry)
    cost = COST_POINTS_PER_SIDE * 2
    net = gross - cost
    return {
        **base, "status": "filled", "direction": side, "entry_price": entry, "exit_price": exit_price,
        "entry_source_bar_label": entry_label, "exit_source_bar_label": exit_label, "exit_reason": exit_reason,
        "gross_pnl_points": gross, "cost_points": cost, "net_pnl_points": net, "net_pnl_twd": net * POINT_VALUE_TWD,
        "end_of_day_position": 0,
    }


def shadow_fill(*, engine_id: str, day: str, side: str, bars: Sequence[Mapping[str, Any]], opening_gap_guard: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Simulate the frozen single-day fill for one entry side on one day's near-contract bars.

    Returns a status record: `filled` (prices and net PnL), `blocked` (the
    frozen opening-gap guard kept the day cash), `not_observed` (the bars do
    not satisfy the frozen program; reason names the gap) or `not_supported`.
    """
    if side not in ("long", "short"):
        raise ShadowFillError("side_invalid", "Shadow fill needs a long or short side")
    base = base_record(engine_id)
    if engine_id not in SUPPORTED_ENGINES:
        return {**base, "status": "not_supported", "reason": "engine_fill_unsupported"}
    labelled = historical_bar_labels(bars)
    if not labelled:
        return {**base, "status": "not_observed", "reason": "execution_minutes_missing"}
    if engine_id in (paper.BANK, paper.FEE):
        contract = strategy_api.ExecutionContract.from_mapping(paper.execution_contract(engine_id))
        base["fill_program"] = "day_flat_fixed_stop_fill"
        base["entry_assumption"] = "entry_bar_open"
        base["protective_stop_points"] = contract.protective_stop_points
        try:
            fill = strategy_api.day_flat_fixed_stop_fill(day, {"bars": labelled}, side, contract, COST_POINTS_PER_SIDE, point_value_twd=POINT_VALUE_TWD)
        except strategy_api.StrategyApiError as exc:
            return {**base, "status": "not_observed", "reason": exc.code}
        if fill is None:
            return {**base, "status": "not_observed", "reason": "execution_minutes_missing"}
        return _filled(base, side=side, entry=fill["entry_price"], exit_price=fill["exit_price"], entry_label=fill["entry_source_bar_label"], exit_label=fill["exit_source_bar_label"], exit_reason=fill["exit_reason"])
    base["fill_program"] = "sector_relative_minute_exit"
    base["entry_assumption"] = "frozen_daily_open_not_prospective_limit_fill"
    base["protective_stop_points"] = SECTOR_STOP_POINTS
    position = 1 if side == "long" else -1
    try:
        prices = {key: [float(bar[key]) for bar in labelled] for key in ("open", "high", "low", "close")}
    except (KeyError, TypeError, ValueError) as exc:
        raise ShadowFillError("minute_price_invalid", "Session Evidence bar OHLC is missing") from exc
    if any(not math.isfinite(value) or value <= 0 for values in prices.values() for value in values):
        return {**base, "status": "not_observed", "reason": "sector_exit_price_invalid"}
    opening = prices["open"][0]
    if opening_gap_guard is not None:
        try:
            prior_close = float(opening_gap_guard["prior_close"])
            maximum_gap = float(opening_gap_guard["maximum_directional_gap_return"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ShadowFillError("opening_gap_guard_invalid", "Opening gap guard is incomplete") from exc
        if not math.isfinite(prior_close) or prior_close <= 0 or not math.isfinite(maximum_gap):
            raise ShadowFillError("opening_gap_guard_invalid", "Opening gap guard values are invalid")
        base["opening_gap_guard"] = {"prior_close": prior_close, "opening": opening, "maximum_directional_gap_return": maximum_gap}
        if sector._opening_gap_blocked(position, prior_close, opening, maximum_gap):
            return {**base, "status": "blocked", "reason": "opening_gap_guard", "direction": side}
    execution = {"date": day, "open": opening, "high": max(prices["high"]), "low": min(prices["low"]), "close": prices["close"][-1]}
    try:
        exit_price, stop_triggered = sector._relative_minute_exit(execution, labelled, position, SECTOR_EXIT_AT)
    except sector.SectorLeadershipIntradayError as exc:
        return {**base, "status": "not_observed", "reason": exc.code}
    cutoff = day + "T" + SECTOR_EXIT_AT + ":00+08:00"
    eligible = [bar for bar in labelled if str(bar["timestamp"]) < cutoff]
    exit_label = _label(eligible[-1]["timestamp"])
    if stop_triggered:
        stop = opening - position * SECTOR_STOP_POINTS
        for bar in eligible:
            if position * (float(bar["open"]) - stop) <= 0 or (position > 0 and float(bar["low"]) <= stop) or (position < 0 and float(bar["high"]) >= stop):
                exit_label = _label(bar["timestamp"])
                break
    return _filled(base, side=side, entry=opening, exit_price=exit_price, entry_label=_label(labelled[0]["timestamp"]), exit_label=exit_label, exit_reason="protective_stop" if stop_triggered else "scheduled_flatten_price_proxy")


def _label(timestamp: Any) -> str:
    return datetime.fromisoformat(str(timestamp)).astimezone(strategy_api.TAIPEI).strftime("%H:%M")
