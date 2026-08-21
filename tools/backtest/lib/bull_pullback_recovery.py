"""Research-only Bull pullback recovery evaluator."""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from datetime import date
from typing import Any


class BullPullbackRecoveryError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _parse_day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise BullPullbackRecoveryError(
            "bull_pullback_date_invalid",
            "Bull pullback research input contains an invalid date",
        ) from exc


def _moving_average(values: list[float], end: int, window: int) -> float | None:
    if window <= 0 or end + 1 < window:
        return None
    return statistics.mean(values[end - window + 1 : end + 1])


def _true_range(series: list[dict[str, Any]], index: int) -> float | None:
    row = series[index]
    if any(row.get(field) is None for field in ("high", "low", "close")):
        return None
    high = float(row["high"])
    low = float(row["low"])
    if high < low:
        return None
    if index == 0:
        return high - low
    previous_close = series[index - 1].get("close")
    if previous_close is None:
        return None
    return max(high - low, abs(high - float(previous_close)), abs(low - float(previous_close)))


def _atr(series: list[dict[str, Any]], end: int, window: int) -> float | None:
    if window <= 0 or end + 1 < window:
        return None
    values = [_true_range(series, index) for index in range(end - window + 1, end + 1)]
    if any(value is None for value in values):
        return None
    return statistics.mean(float(value) for value in values if value is not None)


def _max_drawdown(returns: list[float]) -> float:
    equity = 1.0
    peak = 1.0
    drawdown = 0.0
    for value in returns:
        equity *= 1 + value
        peak = max(peak, equity)
        drawdown = min(drawdown, equity / peak - 1)
    return drawdown


def _parameters(config: dict[str, Any], hypothesis: dict[str, Any]) -> dict[str, int | float]:
    values: dict[str, int | float] = {
        "fast_window": int(config.get("fast_window", 0)),
        "slow_window": int(config.get("slow_window", 0)),
        "atr_lookback": int(config.get("atr_lookback", 0)),
        "arm_atr_multiple": float(config.get("arm_atr_multiple", 0)),
        "confirmation_atr_multiple": float(config.get("confirmation_atr_multiple", 0)),
        "arm_expiry_days": int(config.get("arm_expiry_days", 0)),
        "stop_atr_multiple": float(config.get("stop_atr_multiple", 0)),
        "max_holding_days": int(config.get("max_holding_days", 0)),
        "minimum_trading_days_to_expiry": int(
            config.get("minimum_trading_days_to_expiry", 0)
        ),
    }
    if (
        values["fast_window"] <= 1
        or values["slow_window"] <= values["fast_window"]
        or values["atr_lookback"] <= 1
        or values["arm_atr_multiple"] <= values["confirmation_atr_multiple"]
        or values["confirmation_atr_multiple"] <= 0
        or values["arm_expiry_days"] <= 0
        or values["stop_atr_multiple"] <= 0
        or values["max_holding_days"] <= 0
        or values["minimum_trading_days_to_expiry"] < 1
    ):
        raise BullPullbackRecoveryError(
            "bull_pullback_parameters_invalid",
            "Bull pullback recovery parameters violate the frozen contract",
        )
    parameter_space = hypothesis.get("parameter_space")
    if not isinstance(parameter_space, dict):
        raise BullPullbackRecoveryError(
            "bull_pullback_parameter_space_invalid",
            "Bull pullback recovery hypothesis is missing a frozen parameter space",
        )
    for name, value in values.items():
        if value not in parameter_space.get(name, []):
            raise BullPullbackRecoveryError(
                "bull_pullback_parameter_outside_space",
                f"Bull pullback recovery parameter is outside frozen space: {name}",
            )
    return values


def _is_applicable(tag: dict[str, Any], hypothesis: dict[str, Any]) -> bool:
    eligibility = hypothesis.get("regime_eligibility")
    if not isinstance(eligibility, dict):
        raise BullPullbackRecoveryError(
            "bull_pullback_regime_invalid",
            "Bull pullback recovery hypothesis is missing Regime eligibility",
        )
    declared = {
        (
            item.get("direction"),
            tuple(item.get("volatility", [])),
            tuple(item.get("allowed_positions", [])),
        )
        for item in eligibility.get("applicable", [])
        if isinstance(item, dict)
    }
    required = ("Bull", ("Low", "Normal", "High"), ("long",))
    if declared != {required}:
        raise BullPullbackRecoveryError(
            "bull_pullback_regime_invalid",
            "Bull pullback recovery must be Bull-only and long-only",
        )
    return tag.get("direction") == "Bull" and tag.get("volatility") in {
        "Low",
        "Normal",
        "High",
    }

def evaluate_bull_pullback_recovery(
    series: list[dict[str, Any]],
    regime_tags: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate one frozen Bull-only armed/confirmed recovery hypothesis."""

    if len(series) != len(regime_tags):
        raise BullPullbackRecoveryError(
            "bull_pullback_regime_alignment_invalid",
            "Bull pullback recovery Regime tags do not align with daily observations",
        )
    parameters = _parameters(config, hypothesis)
    fast = int(parameters["fast_window"])
    slow = int(parameters["slow_window"])
    atr_window = int(parameters["atr_lookback"])
    arm_multiple = float(parameters["arm_atr_multiple"])
    confirmation_multiple = float(parameters["confirmation_atr_multiple"])
    arm_expiry = int(parameters["arm_expiry_days"])
    stop_multiple = float(parameters["stop_atr_multiple"])
    max_holding = int(parameters["max_holding_days"])
    minimum_expiry = int(parameters["minimum_trading_days_to_expiry"])
    cost = float(config.get("cost_points_per_side", -1))
    annualization = int(config.get("annualization_periods", 0))
    point_value = float(config.get("point_value_twd", 0))
    if cost < 0 or annualization <= 0 or point_value <= 0:
        raise BullPullbackRecoveryError(
            "bull_pullback_config_invalid",
            "Bull pullback recovery cost or reporting configuration is invalid",
        )
    if len(series) <= max(slow, atr_window):
        raise BullPullbackRecoveryError(
            "bull_pullback_history_insufficient",
            "Bull pullback recovery history is insufficient",
        )
    evaluation_start = _parse_day(
        config.get("evaluation_start_date", series[max(slow, atr_window) - 1]["date"])
    )
    evaluation_end = _parse_day(config.get("evaluation_end_date", series[-1]["date"]))
    closes = [float(item["close"]) for item in series]
    eligible_indices = [
        index
        for index in range(max(slow, atr_window) - 1, len(series) - 1)
        if evaluation_start <= _parse_day(series[index]["date"])
        and _parse_day(series[index + 1]["date"]) <= evaluation_end
    ]
    if not eligible_indices:
        raise BullPullbackRecoveryError(
            "bull_pullback_evaluation_empty",
            "Bull pullback recovery evaluation period is empty",
        )

    position = 0
    held_contract: str | None = None
    holding_periods = 0
    armed = False
    armed_age = 0
    armed_contract: str | None = None
    entry_price: float | None = None
    entry_atr: float | None = None
    open_trade: dict[str, Any] | None = None
    round_trips: list[dict[str, Any]] = []
    state_log: list[dict[str, Any]] = []
    period_log: list[dict[str, Any]] = []
    returns: list[float] = []
    pnl_points: list[float] = []
    total_cost = 0.0
    applicable_observations = 0
    forbidden_exposure = 0
    uncertain_exposure = 0
    expiry_unsafe_exposure = 0
    held_contract_substitutions = 0
    arm_count = 0
    confirmation_count = 0
    cancellation_counts: dict[str, int] = defaultdict(int)

    def close_for(index: int, contract: str) -> float | None:
        values = series[index].get("close_by_contract")
        if isinstance(values, dict) and values.get(contract) is not None:
            return float(values[contract])
        if str(series[index].get("contract")) == contract:
            return float(series[index]["close"])
        return None

    for index in eligible_indices:
        current = series[index]
        next_observation = series[index + 1]
        fast_ma = _moving_average(closes, index, fast)
        slow_ma = _moving_average(closes, index, slow)
        atr_value = _atr(series, index, atr_window)
        tag = regime_tags[index]
        applicable = _is_applicable(tag, hypothesis)
        trend_valid = fast_ma is not None and slow_ma is not None and fast_ma > slow_ma
        selected_contract = str(current.get("contract"))
        trading_days_to_expiry = current.get("trading_days_to_last_trading_day")
        expiry_safe = (
            current.get("verified_last_trading_day") is not None
            and trading_days_to_expiry is not None
            and int(trading_days_to_expiry) > minimum_expiry
        )
        from_position = position
        decision_reason = "cash"
        event_cost = 0.0

        if position:
            if held_contract is None or open_trade is None or entry_price is None or entry_atr is None:
                raise BullPullbackRecoveryError(
                    "bull_pullback_trade_state_invalid",
                    "Bull pullback recovery open position state is incomplete",
                )
            current_held_close = close_for(index, held_contract)
            next_held_close = close_for(index + 1, held_contract)
            if current_held_close is None:
                raise BullPullbackRecoveryError(
                    "bull_pullback_held_price_missing",
                    "Bull pullback recovery held contract is missing current close",
                )
            exit_reason = None
            if selected_contract != held_contract:
                exit_reason = "contract_change_exit"
            elif not expiry_safe:
                exit_reason = "expiry_safety_exit"
            elif not applicable or not trend_valid:
                exit_reason = "regime_or_trend_exit"
            elif fast_ma is not None and float(current["close"]) >= fast_ma:
                exit_reason = "target_exit"
            elif float(current["close"]) <= entry_price - stop_multiple * entry_atr:
                exit_reason = "stop_exit"
            elif holding_periods >= max_holding:
                exit_reason = "max_holding_exit"
            if exit_reason is not None:
                position = 0
                decision_reason = exit_reason
                event_cost = cost
                total_cost += cost
                open_trade.update(
                    {
                        "exit_date": str(current["date"]),
                        "exit_price": current_held_close,
                        "exit_reason": exit_reason,
                        "holding_periods": holding_periods,
                        "exit_cost_points": cost,
                        "total_cost_points": float(open_trade["entry_cost_points"]) + cost,
                    }
                )
                open_trade["net_pnl_points"] = (
                    float(open_trade["gross_pnl_points"])
                    - float(open_trade["total_cost_points"])
                )
                open_trade["winning"] = open_trade["net_pnl_points"] > 0
                round_trips.append(open_trade)
                open_trade = None
                held_contract = None
                holding_periods = 0
                entry_price = None
                entry_atr = None
            elif next_held_close is None:
                raise BullPullbackRecoveryError(
                    "bull_pullback_held_price_missing",
                    "Bull pullback recovery held contract is missing next close",
                )
        elif armed:
            armed_age += 1
            cancel_reason = None
            if not applicable or not trend_valid:
                cancel_reason = "regime_or_trend_arm_cancel"
            elif selected_contract != armed_contract:
                cancel_reason = "contract_change_arm_cancel"
            elif not expiry_safe:
                cancel_reason = "expiry_safety_arm_cancel"
            elif atr_value is None or fast_ma is None:
                cancel_reason = "data_unavailable_arm_cancel"
            elif armed_age > arm_expiry:
                cancel_reason = "arm_expired"
            if cancel_reason is not None:
                armed = False
                armed_age = 0
                armed_contract = None
                decision_reason = cancel_reason
                cancellation_counts[cancel_reason] += 1
            elif (
                float(current["close"]) > float(series[index - 1]["close"])
                and float(current["close"])
                <= float(fast_ma) - confirmation_multiple * float(atr_value)
            ):
                armed = False
                armed_age = 0
                armed_contract = None
                position = 1
                held_contract = selected_contract
                entry_price = float(current["close"])
                entry_atr = float(atr_value)
                holding_periods = 1
                decision_reason = "recovery_confirmed_entry"
                event_cost = cost
                total_cost += cost
                confirmation_count += 1
                open_trade = {
                    "direction": "long",
                    "entry_date": str(current["date"]),
                    "entry_price": entry_price,
                    "entry_atr": entry_atr,
                    "entry_reason": decision_reason,
                    "entry_cost_points": cost,
                    "gross_pnl_points": 0.0,
                    "entry_regime_direction": tag.get("direction"),
                    "entry_regime_volatility": tag.get("volatility"),
                }
            else:
                decision_reason = "waiting_for_recovery_confirmation"
        elif (
            applicable
            and trend_valid
            and expiry_safe
            and atr_value is not None
            and fast_ma is not None
            and float(current["close"]) <= float(fast_ma) - arm_multiple * float(atr_value)
        ):
            armed = True
            armed_age = 0
            armed_contract = selected_contract
            decision_reason = "pullback_armed"
            arm_count += 1

        gross_points = 0.0
        if position:
            if held_contract is None:
                raise BullPullbackRecoveryError(
                    "bull_pullback_trade_state_invalid",
                    "Bull pullback recovery position is missing a held contract",
                )
            current_close = close_for(index, held_contract)
            next_close = close_for(index + 1, held_contract)
            if current_close is None or next_close is None:
                raise BullPullbackRecoveryError(
                    "bull_pullback_held_price_missing",
                    "Bull pullback recovery held contract price is missing",
                )
            gross_points = next_close - current_close
            if open_trade is None:
                raise BullPullbackRecoveryError(
                    "bull_pullback_trade_state_invalid",
                    "Bull pullback recovery position is missing an open trade",
                )
            open_trade["gross_pnl_points"] = float(open_trade["gross_pnl_points"]) + gross_points
            if from_position:
                holding_periods += 1
        net_points = gross_points - event_cost
        pnl_points.append(net_points)
        denominator = float(current["close"])
        returns.append(net_points / denominator if denominator else 0.0)
        applicable_observations += int(applicable)
        forbidden_exposure += int(position != 0 and not applicable)
        uncertain = tag.get("direction") == "uncertain" or tag.get("volatility") == "uncertain"
        uncertain_exposure += int(position != 0 and uncertain)
        expiry_unsafe_exposure += int(position != 0 and not expiry_safe)
        period_log.append(
            {
                "signal_date": str(current["date"]),
                "effective_to": str(next_observation["date"]),
                "from_position": from_position,
                "to_position": position,
                "decision_reason": decision_reason,
                "contract": held_contract or selected_contract,
                "close": float(current["close"]),
                "fast_sma": fast_ma,
                "slow_sma": slow_ma,
                "atr": atr_value,
                "regime_direction": tag.get("direction"),
                "regime_volatility": tag.get("volatility"),
                "expiry_safe": expiry_safe,
                "gross_pnl_points": gross_points,
                "cost_points": event_cost,
                "net_pnl_points": net_points,
            }
        )
        if decision_reason != "cash":
            state_log.append(period_log[-1].copy())

    if position or open_trade is not None:
        if held_contract is None or open_trade is None:
            raise BullPullbackRecoveryError(
                "bull_pullback_trade_state_invalid",
                "Bull pullback recovery endpoint state is incomplete",
            )
        endpoint = series[eligible_indices[-1] + 1]
        endpoint_close = close_for(eligible_indices[-1] + 1, held_contract)
        if endpoint_close is None:
            raise BullPullbackRecoveryError(
                "bull_pullback_held_price_missing",
                "Bull pullback recovery endpoint held price is missing",
            )
        total_cost += cost
        pnl_points.append(-cost)
        returns.append(-cost / endpoint_close if endpoint_close else 0.0)
        open_trade.update(
            {
                "exit_date": str(endpoint["date"]),
                "exit_price": endpoint_close,
                "exit_reason": "end_of_sample_exit",
                "holding_periods": holding_periods,
                "exit_cost_points": cost,
                "total_cost_points": float(open_trade["entry_cost_points"]) + cost,
            }
        )
        open_trade["net_pnl_points"] = (
            float(open_trade["gross_pnl_points"])
            - float(open_trade["total_cost_points"])
        )
        open_trade["winning"] = open_trade["net_pnl_points"] > 0
        round_trips.append(open_trade)
        position = 0
        open_trade = None

    total_pnl = sum(pnl_points)
    winning_trades = sum(bool(item["winning"]) for item in round_trips)
    return {
        "parameters": parameters,
        "metrics": {
            "observations": len(eligible_indices),
            "applicable_regime_observations": applicable_observations,
            "round_trips": len(round_trips),
            "long_round_trips": len(round_trips),
            "short_round_trips": 0,
            "total_pnl_points": total_pnl,
            "total_pnl_twd_per_contract": total_pnl * point_value,
            "total_cost_points": total_cost,
            "win_rate": winning_trades / len(round_trips) if round_trips else None,
            "average_holding_days": (
                statistics.mean(item["holding_periods"] for item in round_trips)
                if round_trips
                else None
            ),
            "annualized_return_price_normalized": (
                statistics.mean(returns) * annualization if returns else 0.0
            ),
            "sharpe_zero_rate": (
                statistics.mean(returns) / statistics.stdev(returns) * math.sqrt(annualization)
                if len(returns) > 1 and statistics.stdev(returns) > 0
                else None
            ),
            "max_drawdown_price_normalized": _max_drawdown(returns),
            "cash_ratio": (
                sum(item["to_position"] == 0 for item in period_log) / len(period_log)
                if period_log
                else 1.0
            ),
            "arm_events": arm_count,
            "confirmed_entries": confirmation_count,
        },
        "integrity": {
            "future_information_used": False,
            "forbidden_regime_exposure_observations": forbidden_exposure,
            "uncertain_regime_exposure_observations": uncertain_exposure,
            "expiry_unsafe_exposure_observations": expiry_unsafe_exposure,
            "held_contract_substitutions": held_contract_substitutions,
            "same_period_reversals": 0,
            "end_of_sample_open_positions": position,
        },
        "cancellation_counts": dict(sorted(cancellation_counts.items())),
        "period_log": period_log,
        "state_log": state_log,
        "round_trip_log": round_trips,
        "warnings": [
            "Research-only engine; no Signal, Paper, Risk, Broker, Automation, or Live authority",
            "Local historical output is exploratory and cannot grant qualification",
        ],
    }
