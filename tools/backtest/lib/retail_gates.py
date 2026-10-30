"""Read-only retail evaluation gates for a completed Backtest Run's round trips.

Owner 2026-10-30: adapted from crypto-quant-lab `research/validation_gates.json`
（七關）for a retail TAIFEX system. Four checks block, the other four are only
disclosed. The gates never recompute prices, filter trades or change the run,
and passing them grants no Strategy, Paper or Live status.
"""
from __future__ import annotations

import math
import random
import statistics
from typing import Any

from tools.backtest.lib.exit_reason_summary import ExitReasonSummaryError, net_pnl, round_trips

GATES_VERSION = "retail-gates-1.0.0"
MINIMUM_ROUND_TRIPS = 12
THIN_EVIDENCE_ROUND_TRIPS = 8
MINIMUM_PROFIT_FACTOR = 1.1
MINIMUM_SHARPE_RATIO_TO_IN_SAMPLE = 0.3
BOOTSTRAP_SAMPLES = 10_000
BOOTSTRAP_SEED = 42


class RetailGatesError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _net_values(result: dict[str, Any]) -> tuple[list[dict[str, Any]], list[float]]:
    try:
        _, trades = round_trips(result)
        return trades, [net_pnl(trade, index) for index, trade in enumerate(trades)]
    except ExitReasonSummaryError as exc:
        raise RetailGatesError(exc.code, exc.message) from exc


def _trade_day(trade: dict[str, Any]) -> str | None:
    for key in ("exit_date", "exit_timestamp", "exit_at"):
        value = trade.get(key)
        if isinstance(value, str) and len(value) >= 10:
            return value[:10]
    return None


def period_pnl(result: dict[str, Any]) -> tuple[str, list[float]]:
    """Net PnL per exit day when every trade has one, else per trade."""
    trades, values = _net_values(result)
    days = [_trade_day(trade) for trade in trades]
    if values and all(days):
        totals: dict[str, float] = {}
        for day, value in zip(days, values):
            totals[day] = totals.get(day, 0.0) + value
        return "exit_day", [totals[day] for day in sorted(totals)]
    return "round_trip", values


def max_drawdown_points(values: list[float]) -> float:
    peak = equity = drawdown = 0.0
    for value in values:
        equity += value
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
    return drawdown


def sharpe(values: list[float]) -> float | None:
    if len(values) < 2:
        return None
    deviation = statistics.stdev(values)
    return statistics.fmean(values) / deviation if deviation > 0 else None


def bootstrap_mean_ci_lower(values: list[float]) -> float | None:
    if len(values) < 2:
        return None
    generator = random.Random(BOOTSTRAP_SEED)
    size = len(values)
    means = sorted(
        sum(generator.choices(values, k=size)) / size for _ in range(BOOTSTRAP_SAMPLES)
    )
    return means[int(0.025 * BOOTSTRAP_SAMPLES)]


def _gate(gate_id: str, tier: str, actual: Any, limit: Any, status: str) -> dict[str, Any]:
    return {"gate": gate_id, "tier": tier, "actual": actual, "limit": limit, "status": status}


def _positive(gate_id: str, tier: str, value: float | None) -> dict[str, Any]:
    if value is None:
        return _gate(gate_id, tier, None, "> 0", "not_observed")
    return _gate(gate_id, tier, value, "> 0", "passed" if value > 0 else "failed")


def evaluate(
    result: dict[str, Any],
    *,
    stress_result: dict[str, Any] | None = None,
    in_sample_result: dict[str, Any] | None = None,
    planned_loss_twd: float = 4000.0,
) -> dict[str, Any]:
    _, values = _net_values(result)
    count = len(values)
    total = sum(values)
    wins = sum(value for value in values if value > 0)
    losses = -sum(value for value in values if value < 0)
    without_largest = total - max(values) if values and max(values) > 0 else (total if values else None)
    unit, periods = period_pnl(result)

    if count >= MINIMUM_ROUND_TRIPS:
        trips_status = "passed"
    elif count >= THIN_EVIDENCE_ROUND_TRIPS:
        trips_status = "thin_evidence"
    else:
        trips_status = "failed"

    stress_total = sum(_net_values(stress_result)[1]) if stress_result is not None else None

    profit_factor = wins / losses if losses > 0 else None
    if count == 0:
        pf_status = "not_observed"
    elif profit_factor is None:
        pf_status = "passed" if wins > 0 else "failed"
    else:
        pf_status = "passed" if profit_factor >= MINIMUM_PROFIT_FACTOR else "failed"

    parameters = result.get("parameters")
    point_value = parameters.get("point_value_twd") if isinstance(parameters, dict) else None
    if isinstance(point_value, bool) or not isinstance(point_value, (int, float)):
        point_value = None
    drawdown = max_drawdown_points(values)
    drawdown_twd = drawdown * point_value if point_value is not None else None

    ci_lower = bootstrap_mean_ci_lower(periods)

    oos_sharpe = sharpe(periods)
    in_sample_sharpe = sharpe(period_pnl(in_sample_result)[1]) if in_sample_result is not None else None
    if oos_sharpe is None or in_sample_sharpe is None or in_sample_sharpe <= 0:
        ratio, ratio_status = None, "not_observed"
    else:
        ratio = oos_sharpe / in_sample_sharpe
        ratio_status = "passed" if ratio >= MINIMUM_SHARPE_RATIO_TO_IN_SAMPLE else "failed"

    gates = [
        _gate("round_trips", "blocking", count, f">= {MINIMUM_ROUND_TRIPS} (8-11 thin_evidence)", trips_status),
        _positive("net_pnl", "blocking", total if count else None),
        _positive("stress_cost_net_pnl", "blocking", stress_total),
        _positive("net_without_largest_winner", "blocking", without_largest),
        _gate("profit_factor", "disclosure", profit_factor, f">= {MINIMUM_PROFIT_FACTOR}", pf_status),
        _gate(
            "max_drawdown",
            "disclosure",
            {
                "points": drawdown,
                "twd_per_contract": drawdown_twd,
                "planned_losses": drawdown_twd / planned_loss_twd if drawdown_twd is not None else None,
            },
            None,
            "disclosed",
        ),
        _positive("bootstrap_mean_ci_lower", "disclosure", ci_lower),
        _gate("sharpe_ratio_to_in_sample", "disclosure", ratio, f">= {MINIMUM_SHARPE_RATIO_TO_IN_SAMPLE}", ratio_status),
    ]
    blocking = [gate["status"] for gate in gates if gate["tier"] == "blocking"]
    if "failed" in blocking:
        verdict = "failed"
    elif "not_observed" in blocking:
        verdict = "incomplete"
    elif "thin_evidence" in blocking:
        verdict = "passed_thin_evidence"
    else:
        verdict = "passed"
    return {
        "gates_version": GATES_VERSION,
        "verdict": verdict,
        "round_trips": count,
        "period_unit": unit,
        "periods": len(periods),
        "in_sample_sharpe": in_sample_sharpe,
        "out_of_sample_sharpe": oos_sharpe,
        "point_value_twd": point_value,
        "planned_loss_twd": planned_loss_twd,
        "gates": gates,
    }
