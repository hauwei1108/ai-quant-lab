"""Read-only suspension baseline of a completed Backtest Run.

The per-strategy auto-disable rule compares the Paper ledger (actual or shadow
net PnL per day) with two numbers the frozen backtest already contains: its
maximum peak-to-trough drawdown and its longest run of losing round trips.
This module only reads the run's recorded round trips in exit order and sums
the already-computed net PnL; it never recomputes prices, filters trades or
changes the run, and it carries no selector, Paper, Risk, Broker or Live
authority.
"""
from __future__ import annotations

import math
from typing import Any

from tools.backtest.lib.exit_reason_summary import ExitReasonSummaryError, net_pnl, round_trips


class SuspensionBaselineError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _point_value(result: dict[str, Any], config: dict[str, Any] | None) -> float:
    for container in (result.get("parameters"), config):
        if isinstance(container, dict):
            value = container.get("point_value_twd")
            if not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value) and value > 0:
                return float(value)
    raise SuspensionBaselineError("point_value_missing", "Run 沒有正的 point_value_twd，無法換算新台幣")


def _exit_order(trade: dict[str, Any], index: int) -> tuple[str, str, int]:
    exit_date = trade.get("exit_date") or trade.get("entry_date")
    if not isinstance(exit_date, str) or not exit_date:
        raise SuspensionBaselineError("exit_date_missing", f"第 {index} 筆往返交易缺少 exit_date，無法排序")
    entry_date = trade.get("entry_date") if isinstance(trade.get("entry_date"), str) else exit_date
    return exit_date, entry_date, index


def ledger_statistics(values: list[float]) -> dict[str, Any]:
    """Peak-to-trough drawdown and losing streaks over an ordered PnL series."""
    cumulative = peak = drawdown = 0.0
    streak = longest = 0
    for value in values:
        cumulative += value
        peak = max(peak, cumulative)
        drawdown = max(drawdown, peak - cumulative)
        streak = streak + 1 if value < 0 else 0
        longest = max(longest, streak)
    return {"count": len(values), "net": cumulative, "max_drawdown": drawdown, "longest_losing_streak": longest, "trailing_losing_streak": streak}


def summarize(artifact: dict[str, Any]) -> dict[str, Any]:
    if artifact.get("execution_status") != "completed" or not isinstance(artifact.get("result"), dict):
        raise SuspensionBaselineError("run_not_completed", "只能從已完成的 Backtest Run 取基準")
    result = artifact["result"]
    try:
        source, trades = round_trips(result)
        ordered = sorted(((_exit_order(trade, index), net_pnl(trade, index)) for index, trade in enumerate(trades)), key=lambda item: item[0])
    except ExitReasonSummaryError as exc:
        raise SuspensionBaselineError(exc.code, exc.message) from exc
    point_value = _point_value(result, artifact.get("config") if isinstance(artifact.get("config"), dict) else None)
    points = [value for _, value in ordered]
    statistics = ledger_statistics([value * point_value for value in points])
    metrics = result.get("metrics") if isinstance(result.get("metrics"), dict) else {}
    expected = metrics.get("round_trips")
    if isinstance(expected, int) and not isinstance(expected, bool) and expected != len(points):
        raise SuspensionBaselineError("round_trip_count_mismatch", "往返交易筆數與 metrics.round_trips 不符")
    return {
        "ledger_source": source,
        "point_value_twd": point_value,
        "round_trips": statistics["count"],
        "net_pnl_points": sum(points),
        "net_pnl_twd": statistics["net"],
        "max_drawdown_twd": statistics["max_drawdown"],
        "longest_losing_streak": statistics["longest_losing_streak"],
        "first_exit_date": ordered[0][0][0] if ordered else None,
        "last_exit_date": ordered[-1][0][0] if ordered else None,
        "ordering": "exit_date_then_entry_date_then_record_order",
    }
