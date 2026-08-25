"""Research-only Bull total-turnover continuation evaluator."""

from __future__ import annotations

import math
import statistics
from datetime import date
from typing import Any


class TotalTurnoverIntradayError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise TotalTurnoverIntradayError(
            "total_turnover_date_invalid",
            "Total-turnover input contains an invalid date",
        ) from exc


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def _max_drawdown(returns: list[float]) -> float:
    equity = peak = 1.0
    drawdown = 0.0
    for value in returns:
        equity *= 1 + value
        peak = max(peak, equity)
        drawdown = min(drawdown, equity / peak - 1)
    return drawdown


def _regime_evidence(
    period_log: list[dict[str, Any]],
    round_trips: list[dict[str, Any]],
) -> dict[str, Any]:
    buckets: dict[str, dict[str, Any]] = {}
    for period in period_log:
        key = f"{period['regime_direction']}|{period['regime_volatility']}"
        bucket = buckets.setdefault(
            key,
            {
                "observations": 0,
                "round_trips": 0,
                "long_round_trips": 0,
                "short_round_trips": 0,
                "net_pnl_points": 0.0,
                "win_rate": None,
                "best_trade_pnl_points": None,
                "pnl_without_best_trade_points": None,
            },
        )
        bucket["observations"] += 1
    for trade in round_trips:
        key = f"{trade['regime_direction']}|{trade['regime_volatility']}"
        bucket = buckets[key]
        bucket["round_trips"] += 1
        bucket["long_round_trips"] += 1
        bucket["net_pnl_points"] += float(trade["net_pnl_points"])
    for key, bucket in buckets.items():
        values = [
            float(trade["net_pnl_points"])
            for trade in round_trips
            if f"{trade['regime_direction']}|{trade['regime_volatility']}" == key
        ]
        if values:
            best = max(values)
            bucket["win_rate"] = sum(value > 0 for value in values) / len(values)
            bucket["best_trade_pnl_points"] = best
            bucket["pnl_without_best_trade_points"] = bucket["net_pnl_points"] - best
    return {"by_regime": dict(sorted(buckets.items()))}


def _validate_contract(config: dict[str, Any], hypothesis: dict[str, Any]) -> dict[str, Any]:
    if hypothesis.get("hypothesis_id") != "taiwan-total-turnover-bull-continuation":
        raise TotalTurnoverIntradayError(
            "total_turnover_hypothesis_unsupported",
            "Only the frozen Bull total-turnover hypothesis is supported",
        )
    frozen = hypothesis.get("parameters")
    expected = {
        "source_product": "TAIWAN-TOP10-TURNOVER-CONCENTRATION",
        "source_dataset": "TaiwanStockPriceTurnoverConcentration",
        "signal_field": "total_turnover_money_twd",
        "reference_observations": 252,
        "minimum_prior_observations": 126,
        "upper_percentile": 0.70,
        "require_positive_tx_signal_day_open_to_close": True,
        "minimum_trading_days_to_expiry": 3,
        "maximum_calendar_gap_days": 4,
        "maximum_round_trips_per_day": 1,
        "end_of_day_flat": True,
    }
    eligibility = hypothesis.get("regime_eligibility")
    applicable = eligibility.get("applicable") if isinstance(eligibility, dict) else None
    if (
        not isinstance(frozen, dict)
        or any(frozen.get(key) != value for key, value in expected.items())
        or hypothesis.get("regime_attribution_lag") != "prior_completed_day"
        or applicable
        != [
            {
                "direction": "Bull",
                "volatility": ["Low", "Normal", "High"],
                "allowed_positions": ["long"],
            }
        ]
    ):
        raise TotalTurnoverIntradayError(
            "total_turnover_parameters_invalid",
            "Bull total-turnover frozen parameters are invalid",
        )
    for field in (
        "source_product",
        "signal_field",
        "reference_observations",
        "minimum_prior_observations",
        "upper_percentile",
        "require_positive_tx_signal_day_open_to_close",
        "minimum_trading_days_to_expiry",
        "maximum_calendar_gap_days",
    ):
        if config.get(field) != expected[field]:
            raise TotalTurnoverIntradayError(
                "total_turnover_parameters_changed",
                "Bull total-turnover config changed a frozen parameter",
            )
    if config.get("session") != "day":
        raise TotalTurnoverIntradayError(
            "total_turnover_config_invalid",
            "Bull total-turnover execution must use the TX day session",
        )
    return expected


def evaluate_total_turnover_bull_intraday(
    series: list[dict[str, Any]],
    turnover_rows: list[dict[str, Any]],
    regime_tags: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> dict[str, Any]:
    """Trade only the next complete TX day after a prior-only Bull turnover signal."""

    parameters = _validate_contract(config, hypothesis)
    cost_per_side = float(config.get("cost_points_per_side", -1))
    annualization = int(config.get("annualization_periods", 0))
    point_value = float(config.get("point_value_twd", 0))
    if cost_per_side < 0 or annualization <= 0 or point_value <= 0:
        raise TotalTurnoverIntradayError(
            "total_turnover_config_invalid",
            "Bull total-turnover reporting or cost config is invalid",
        )
    totals: dict[str, float] = {}
    for row in turnover_rows:
        day_text = str(row.get("date"))
        try:
            total = float(row["total_turnover_money_twd"])
        except (KeyError, TypeError, ValueError) as exc:
            raise TotalTurnoverIntradayError(
                "total_turnover_row_invalid",
                "Total-turnover row is invalid",
            ) from exc
        if (
            day_text in totals
            or total <= 0
            or row.get("market") != "TAIWAN_MIXED"
            or row.get("scope") != "numeric_four_digit_turnover_concentration"
            or row.get("observation_status") != "complete"
            or row.get("decision_usable_from") != "next_trading_day_only"
        ):
            raise TotalTurnoverIntradayError(
                "total_turnover_row_invalid",
                "Total-turnover row violates its research data contract",
            )
        _day(day_text)
        totals[day_text] = total

    regime_by_date = {str(tag.get("date")): tag for tag in regime_tags}
    if len(regime_by_date) != len(regime_tags):
        raise TotalTurnoverIntradayError(
            "total_turnover_regime_duplicate",
            "Bull total-turnover input contains duplicate Regime dates",
        )
    evaluation_start = _day(config.get("evaluation_start_date", config.get("start_date")))
    evaluation_end = _day(config.get("evaluation_end_date", config.get("end_date")))
    recent_windows = config.get("recent_oos_windows")
    if (
        not isinstance(recent_windows, list)
        or len(recent_windows) != 2
        or not all(isinstance(item, dict) for item in recent_windows)
        or [item.get("name") for item in recent_windows]
        != ["recent_oos_1", "recent_oos_2"]
    ):
        raise TotalTurnoverIntradayError(
            "total_turnover_config_invalid",
            "Bull total-turnover config must freeze both recent OOS windows",
        )
    normalized_recent_windows = [
        {
            "name": str(item["name"]),
            "start": _day(item.get("start")),
            "end": _day(item.get("end")),
        }
        for item in recent_windows
    ]
    if (
        any(item["start"] > item["end"] for item in normalized_recent_windows)
        or normalized_recent_windows[0]["end"] >= normalized_recent_windows[1]["start"]
    ):
        raise TotalTurnoverIntradayError(
            "total_turnover_config_invalid",
            "Bull total-turnover recent OOS windows must be ordered and non-overlapping",
        )
    history: list[float] = []
    round_trips: list[dict[str, Any]] = []
    period_log: list[dict[str, Any]] = []
    daily_returns: list[float] = []
    reference_ready = 0
    missing_signal = 0
    contract_change_cash = 0
    calendar_gap_cash = 0
    expiry_cash = 0
    regime_gate_cash = 0

    for index, signal in enumerate(series[:-1]):
        signal_date = str(signal.get("date"))
        total = totals.get(signal_date)
        if total is None:
            missing_signal += 1
            continue
        prior = history[-int(parameters["reference_observations"]):]
        history.append(total)
        execution = series[index + 1]
        execution_date = str(execution.get("date"))
        if not (evaluation_start <= _day(signal_date) and _day(execution_date) <= evaluation_end):
            continue
        upper = None
        position = 0
        reason = "reference_not_ready"
        if len(prior) >= int(parameters["minimum_prior_observations"]):
            reference_ready += 1
            upper = _percentile(prior, float(parameters["upper_percentile"]))
            if total >= upper and float(signal["close"]) > float(signal["open"]):
                position = 1
                reason = "upper_total_turnover_positive_tx_bull_long"
            else:
                reason = "no_positive_high_turnover_signal"

        regime_information_date = str(series[index - 1].get("date")) if index > 0 else None
        regime = regime_by_date.get(regime_information_date or "", {})
        regime_direction = str(regime.get("direction", "uncertain"))
        regime_volatility = str(regime.get("volatility", "uncertain"))
        if position and not (
            regime_direction == "Bull"
            and regime_volatility in {"Low", "Normal", "High"}
        ):
            position = 0
            reason = "regime_gate_cash"
            regime_gate_cash += 1
        if position and (_day(execution_date) - _day(signal_date)).days > int(parameters["maximum_calendar_gap_days"]):
            position = 0
            reason = "calendar_gap_before_execution"
            calendar_gap_cash += 1
        contract = str(signal.get("contract") or "")
        if position and (not contract or contract != str(execution.get("contract") or "")):
            position = 0
            reason = "contract_changed_before_execution"
            contract_change_cash += 1
        if position and any(
            item.get("verified_last_trading_day") is None
            or item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"])
            <= int(parameters["minimum_trading_days_to_expiry"])
            for item in (signal, execution)
        ):
            position = 0
            reason = "expiry_not_safe"
            expiry_cash += 1

        gross = net = normalized_return = 0.0
        if position:
            if execution.get("open") is None or execution.get("close") is None:
                raise TotalTurnoverIntradayError(
                    "intraday_contract_price_missing",
                    "Execution-day open or close is missing",
                )
            gross = float(execution["close"]) - float(execution["open"])
            net = gross - 2 * cost_per_side
            normalized_return = net / float(execution["open"])
            round_trips.append(
                {
                    "signal_date": signal_date,
                    "entry_date": execution_date,
                    "exit_date": execution_date,
                    "contract": contract,
                    "direction": "long",
                    "entry_price": float(execution["open"]),
                    "exit_price": float(execution["close"]),
                    "gross_pnl_points": gross,
                    "total_cost_points": 2 * cost_per_side,
                    "net_pnl_points": net,
                    "entry_reason": reason,
                    "exit_reason": "end_of_day_flat",
                    "regime_direction": regime_direction,
                    "regime_volatility": regime_volatility,
                    "regime_information_date": regime_information_date,
                }
            )
        daily_returns.append(normalized_return)
        period_log.append(
            {
                "signal_date": signal_date,
                "execution_date": execution_date,
                "signal_value": total,
                "upper_threshold": upper,
                "position": position,
                "reason": reason,
                "regime_direction": regime_direction,
                "regime_volatility": regime_volatility,
                "regime_information_date": regime_information_date,
                "gross_pnl_points": gross,
                "net_pnl_points": net,
                "end_of_day_position": 0,
            }
        )

    net_values = [float(item["net_pnl_points"]) for item in round_trips]
    gross_values = [float(item["gross_pnl_points"]) for item in round_trips]
    largest_winner = max(net_values) if net_values else None
    recent_window_metrics = {
        item["name"]: {
            "start": item["start"].isoformat(),
            "end": item["end"].isoformat(),
            "round_trips": sum(
                item["start"] <= _day(trade["signal_date"]) <= item["end"]
                for trade in round_trips
            ),
            "net_pnl_points": sum(
                float(trade["net_pnl_points"])
                for trade in round_trips
                if item["start"] <= _day(trade["signal_date"]) <= item["end"]
            ),
        }
        for item in normalized_recent_windows
    }
    mean_return = statistics.mean(daily_returns) if daily_returns else 0.0
    stdev = statistics.stdev(daily_returns) if len(daily_returns) > 1 else 0.0
    return {
        "metrics": {
            "round_trips": len(round_trips),
            "long_round_trips": len(round_trips),
            "short_round_trips": 0,
            "gross_pnl_points": sum(gross_values),
            "net_pnl_points": sum(net_values),
            "largest_winner_pnl_points": largest_winner,
            "net_without_largest_winner_points": (
                sum(net_values) - largest_winner
                if largest_winner is not None
                else None
            ),
            "total_cost_points": len(round_trips) * 2 * cost_per_side,
            "win_rate": sum(value > 0 for value in net_values) / len(net_values) if net_values else None,
            "total_return_price_normalized": sum(daily_returns),
            "sharpe_zero_rate": mean_return / stdev * math.sqrt(annualization) if stdev > 0 else None,
            "max_drawdown": _max_drawdown(daily_returns),
            "reference_ready_observations": reference_ready,
            "contract_change_cash_observations": contract_change_cash,
            "calendar_gap_cash_observations": calendar_gap_cash,
            "expiry_cash_observations": expiry_cash,
            "regime_gate_cash_observations": regime_gate_cash,
            "missing_signal_observations": missing_signal,
            "end_of_day_open_positions": 0,
        },
        "round_trip_log": round_trips,
        "period_log": period_log,
        "recent_oos_window_metrics": recent_window_metrics,
        "regime_evidence": _regime_evidence(period_log, round_trips),
        "integrity": {
            "future_turnover_observations_used": 0,
            "duplicate_turnover_dates": 0,
            "held_contract_substitutions": 0,
            "overnight_exposure_observations": 0,
            "end_of_day_open_positions": 0,
            "forbidden_regime_exposures": 0,
        },
        "warnings": [
            "Research-only Bull total-turnover result; it cannot authorize Signal, Paper, Risk, Broker, or Live",
            "FinMind total cash-equity turnover is used only from the next trading day and has unknown exact daily finalization time",
        ],
    }
