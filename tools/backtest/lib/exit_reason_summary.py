"""Read-only exit-reason breakdown of a completed Backtest Run's round trips.

It groups the run's existing round trips by their recorded `exit_reason` and
sums the already-computed net PnL. It never recomputes prices, filters trades
or changes the run; a trade without a recorded reason stays `UNKNOWN`.
"""
from __future__ import annotations

import math
from typing import Any

UNKNOWN_REASON = "UNKNOWN"


class ExitReasonSummaryError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def round_trips(result: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    # 部分 Engine 的 trade_log 是逐邊事件，所以優先使用 round_trip_log。
    for key in ("round_trip_log", "trade_log"):
        value = result.get(key)
        if isinstance(value, list):
            if not all(isinstance(item, dict) for item in value):
                raise ExitReasonSummaryError("round_trip_log_invalid", f"{key} 含有非物件紀錄")
            return key, value
    raise ExitReasonSummaryError("round_trip_log_missing", "Run 沒有 round_trip_log 或 trade_log，無法依出場原因統計")


def net_pnl(trade: dict[str, Any], index: int) -> float:
    value = trade.get("net_pnl_points")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ExitReasonSummaryError(
            "net_pnl_missing",
            f"第 {index} 筆往返交易缺少有限數值 net_pnl_points，不補值",
        )
    return float(value)


def summarize(result: dict[str, Any]) -> dict[str, Any]:
    source, trades = round_trips(result)
    buckets: dict[str, list[float]] = {}
    for index, trade in enumerate(trades):
        reason = trade.get("exit_reason")
        key = reason if isinstance(reason, str) and reason else UNKNOWN_REASON
        buckets.setdefault(key, []).append(net_pnl(trade, index))
    total_pnl = sum(sum(values) for values in buckets.values())
    parameters = result.get("parameters")
    point_value = parameters.get("point_value_twd") if isinstance(parameters, dict) else None
    if isinstance(point_value, bool) or not isinstance(point_value, (int, float)):
        point_value = None
    rows = []
    for reason, values in buckets.items():
        wins = sum(value > 0 for value in values)
        losses = sum(value < 0 for value in values)
        total = sum(values)
        rows.append(
            {
                "exit_reason": reason,
                "trades": len(values),
                "trade_share": len(values) / len(trades),
                "wins": wins,
                "draws": len(values) - wins - losses,
                "losses": losses,
                "win_rate": wins / len(values),
                "total_net_pnl_points": total,
                "average_net_pnl_points": total / len(values),
                "best_net_pnl_points": max(values),
                "worst_net_pnl_points": min(values),
                "total_net_pnl_twd_per_contract": total * point_value if point_value is not None else None,
            }
        )
    rows.sort(key=lambda row: (-row["trades"], row["exit_reason"]))
    unknown = len(buckets.get(UNKNOWN_REASON, []))
    metrics = result.get("metrics")
    reported_round_trips = metrics.get("round_trips") if isinstance(metrics, dict) else None
    return {
        "source": source,
        "round_trips": len(trades),
        "metrics_round_trips": reported_round_trips,
        "round_trips_match_metrics": (
            reported_round_trips == len(trades) if isinstance(reported_round_trips, int) else None
        ),
        "attributed_round_trips": len(trades) - unknown,
        "unattributed_round_trips": unknown,
        "exit_reason_complete": unknown == 0,
        "total_net_pnl_points": total_pnl,
        "point_value_twd": point_value,
        "by_exit_reason": rows,
    }
