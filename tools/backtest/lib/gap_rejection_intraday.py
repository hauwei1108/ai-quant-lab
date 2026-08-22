"""Research-only evaluator for frozen four-digit gap-rejection hypotheses."""

from __future__ import annotations

import math
import statistics
from datetime import date
from typing import Any


class GapRejectionIntradayError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise GapRejectionIntradayError(
            "gap_rejection_date_invalid",
            "Gap-rejection input contains an invalid date",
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
    worst = 0.0
    for value in returns:
        equity *= 1 + value
        peak = max(peak, equity)
        worst = min(worst, equity / peak - 1)
    return worst


def _contract(hypothesis: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    hypothesis_id = str(hypothesis.get("hypothesis_id", ""))
    contracts = {
        "taiwan-bull-down-gap-rejection-recovery": {
            "signal_field": "down_gap_rejection_share",
            "gap_count_field": "down_gap_security_count",
            "direction": "long",
            "regime_direction": "Bull",
            "position": 1,
        },
        "taiwan-bear-up-gap-rejection-fade": {
            "signal_field": "up_gap_rejection_share",
            "gap_count_field": "up_gap_security_count",
            "direction": "short",
            "regime_direction": "Bear",
            "position": -1,
        },
    }
    contract = contracts.get(hypothesis_id)
    frozen = hypothesis.get("parameters")
    eligibility = hypothesis.get("regime_eligibility", {}).get("applicable")
    if contract is None or not isinstance(frozen, dict):
        raise GapRejectionIntradayError(
            "gap_rejection_hypothesis_unsupported",
            "Only the two frozen gap-rejection hypotheses are supported",
        )
    fixed = {
        "source_product": "TAIWAN-FOUR-DIGIT-GAP-REJECTION-BREADTH",
        "signal_field": contract["signal_field"],
        "gap_count_field": contract["gap_count_field"],
        "significant_gap_fraction": 0.005,
        "minimum_gap_security_count": 50,
        "reference_observations": 252,
        "minimum_prior_observations": 126,
        "upper_percentile": 0.80,
        "direction": contract["direction"],
        "regime_gate_enabled": True,
        "regime_attribution_lag": "prior_completed_day",
        "minimum_trading_days_to_expiry": 3,
        "maximum_round_trips_per_day": 1,
        "end_of_day_flat": True,
    }
    config_names = {
        "significant_gap_fraction",
        "minimum_gap_security_count",
        "reference_observations",
        "minimum_prior_observations",
        "upper_percentile",
        "minimum_trading_days_to_expiry",
    }
    expected_eligibility = [
        {
            "direction": contract["regime_direction"],
            "volatility": ["Low", "Normal", "High"],
            "allowed_positions": [contract["direction"]],
        }
    ]
    if (
        any(frozen.get(name) != value for name, value in fixed.items())
        or any(config.get(name) != fixed[name] for name in config_names)
        or eligibility != expected_eligibility
    ):
        raise GapRejectionIntradayError(
            "gap_rejection_parameters_changed",
            "Gap-rejection config or Regime contract changed a frozen parameter",
        )
    return contract


def evaluate_gap_rejection_intraday(
    series: list[dict[str, Any]],
    gap_rows: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
    *,
    regime_tags: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Trade only the next TX day open-to-close after a completed broad rejection."""

    contract = _contract(hypothesis, config)
    cost_per_side = float(config.get("cost_points_per_side", -1))
    annualization = int(config.get("annualization_periods", 0))
    point_value = float(config.get("point_value_twd", 0))
    if cost_per_side < 0 or annualization <= 0 or point_value <= 0:
        raise GapRejectionIntradayError(
            "gap_rejection_config_invalid",
            "Gap-rejection reporting or cost config is invalid",
        )
    if not isinstance(regime_tags, list):
        raise GapRejectionIntradayError(
            "gap_rejection_regime_missing",
            "Gap-rejection research requires completed daily Regime tags",
        )

    value_field = str(contract["signal_field"])
    count_field = str(contract["gap_count_field"])
    gap_by_date: dict[str, tuple[float, int]] = {}
    for row in gap_rows:
        day_text = str(row.get("date"))
        try:
            value = float(row[value_field])
            count = int(row[count_field])
        except (KeyError, TypeError, ValueError) as exc:
            raise GapRejectionIntradayError(
                "gap_rejection_row_invalid",
                "Gap-rejection breadth row is invalid",
            ) from exc
        if (
            day_text in gap_by_date
            or count < 0
            or not math.isfinite(value)
            or not 0 <= value <= 1
        ):
            raise GapRejectionIntradayError(
                "gap_rejection_row_invalid",
                "Gap-rejection breadth row violates its research contract",
            )
        _day(day_text)
        gap_by_date[day_text] = (value, count)

    tags_by_date: dict[str, dict[str, Any]] = {}
    for tag in regime_tags:
        day_text = str(tag.get("date"))
        if day_text in tags_by_date:
            raise GapRejectionIntradayError(
                "gap_rejection_regime_duplicate",
                "Gap-rejection Regime tags contain a duplicate date",
            )
        tags_by_date[day_text] = tag

    evaluation_start = _day(config.get("evaluation_start_date", config.get("start_date")))
    evaluation_end = _day(config.get("evaluation_end_date", config.get("end_date")))
    if evaluation_end < evaluation_start:
        raise GapRejectionIntradayError(
            "gap_rejection_evaluation_invalid",
            "Gap-rejection evaluation range is invalid",
        )

    reference_count = int(config["reference_observations"])
    minimum_prior = int(config["minimum_prior_observations"])
    upper_fraction = float(config["upper_percentile"])
    minimum_gap_count = int(config["minimum_gap_security_count"])
    minimum_expiry = int(config["minimum_trading_days_to_expiry"])
    history: list[float] = []
    round_trips: list[dict[str, Any]] = []
    period_log: list[dict[str, Any]] = []
    daily_returns: list[float] = []
    reference_ready = 0
    missing_gap = 0
    gap_count_cash = 0
    regime_gate_cash = 0
    calendar_gap_cash = 0
    contract_change_cash = 0
    expiry_cash = 0

    for index, signal in enumerate(series[:-1]):
        signal_date = str(signal.get("date"))
        observation = gap_by_date.get(signal_date)
        if observation is None:
            missing_gap += 1
            continue
        value, gap_count = observation
        prior = history[-reference_count:]
        if gap_count >= minimum_gap_count:
            history.append(value)
        execution = series[index + 1]
        execution_date = str(execution.get("date"))
        if not (
            evaluation_start <= _day(signal_date)
            and _day(execution_date) <= evaluation_end
        ):
            continue

        position = 0
        reason = "minimum_gap_count_not_met"
        threshold = None
        if gap_count < minimum_gap_count:
            gap_count_cash += 1
        elif len(prior) < minimum_prior:
            reason = "reference_not_ready"
        else:
            reference_ready += 1
            threshold = _percentile(prior, upper_fraction)
            if value >= threshold:
                position = int(contract["position"])
                reason = "upper_gap_rejection_breadth"
            else:
                reason = "below_upper_threshold"

        regime_information_date = (
            str(series[index - 1].get("date")) if index > 0 else None
        )
        tag = tags_by_date.get(regime_information_date, {})
        regime_direction = str(tag.get("direction", "uncertain"))
        regime_volatility = str(tag.get("volatility", "uncertain"))
        if position and not (
            regime_direction == contract["regime_direction"]
            and regime_volatility in {"Low", "Normal", "High"}
        ):
            position = 0
            reason = "regime_gate_cash"
            regime_gate_cash += 1
        if position and (_day(execution_date) - _day(signal_date)).days > 4:
            position = 0
            reason = "calendar_gap_before_execution"
            calendar_gap_cash += 1
        if position and signal.get("contract") != execution.get("contract"):
            position = 0
            reason = "contract_changed_before_execution"
            contract_change_cash += 1
        if position and any(
            item.get("verified_last_trading_day") is None
            or item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"]) <= minimum_expiry
            for item in (signal, execution)
        ):
            position = 0
            reason = "expiry_not_safe"
            expiry_cash += 1

        gross = net = normalized_return = 0.0
        if position:
            if execution.get("open") is None or execution.get("close") is None:
                raise GapRejectionIntradayError(
                    "intraday_contract_price_missing",
                    "Execution-day open or close is missing",
                )
            entry = float(execution["open"])
            exit_price = float(execution["close"])
            gross = position * (exit_price - entry)
            net = gross - 2 * cost_per_side
            normalized_return = net / entry
            round_trips.append(
                {
                    "signal_date": signal_date,
                    "entry_date": execution_date,
                    "exit_date": execution_date,
                    "contract": str(signal.get("contract")),
                    "direction": str(contract["direction"]),
                    "entry_price": entry,
                    "exit_price": exit_price,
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
                "signal_value": value,
                "gap_security_count": gap_count,
                "upper_threshold": threshold,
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
    mean_return = statistics.mean(daily_returns) if daily_returns else 0.0
    stdev = statistics.stdev(daily_returns) if len(daily_returns) > 1 else 0.0
    best_trade = max(net_values) if net_values else None
    by_regime: dict[str, dict[str, Any]] = {}
    for period in period_log:
        key = f"{period['regime_direction']}|{period['regime_volatility']}"
        by_regime.setdefault(
            key,
            {"observations": 0, "round_trips": 0, "net_pnl_points": 0.0},
        )["observations"] += 1
    for trade in round_trips:
        key = f"{trade['regime_direction']}|{trade['regime_volatility']}"
        by_regime[key]["round_trips"] += 1
        by_regime[key]["net_pnl_points"] += float(trade["net_pnl_points"])

    return {
        "metrics": {
            "round_trips": len(round_trips),
            "long_round_trips": sum(item["direction"] == "long" for item in round_trips),
            "short_round_trips": sum(item["direction"] == "short" for item in round_trips),
            "gross_pnl_points": sum(gross_values),
            "net_pnl_points": sum(net_values),
            "total_cost_points": len(round_trips) * 2 * cost_per_side,
            "total_pnl_twd_per_contract": sum(net_values) * point_value,
            "win_rate": (sum(value > 0 for value in net_values) / len(net_values)) if net_values else None,
            "best_trade_pnl_points": best_trade,
            "pnl_without_best_trade_points": (sum(net_values) - best_trade) if best_trade is not None else None,
            "total_return_price_normalized": sum(daily_returns),
            "sharpe_zero_rate": (mean_return / stdev * math.sqrt(annualization)) if stdev > 0 else None,
            "max_drawdown": _max_drawdown(daily_returns),
            "reference_ready_observations": reference_ready,
            "minimum_gap_count_cash_observations": gap_count_cash,
            "regime_gate_cash_observations": regime_gate_cash,
            "calendar_gap_cash_observations": calendar_gap_cash,
            "contract_change_cash_observations": contract_change_cash,
            "expiry_cash_observations": expiry_cash,
            "missing_breadth_observations": missing_gap,
            "end_of_day_open_positions": 0,
        },
        "round_trip_log": round_trips,
        "period_log": period_log,
        "regime_evidence": {"by_regime": dict(sorted(by_regime.items()))},
        "integrity": {
            "future_breadth_observations_used": 0,
            "duplicate_breadth_dates": 0,
            "held_contract_substitutions": 0,
            "overnight_exposure_observations": 0,
            "end_of_day_open_positions": 0,
            "forbidden_regime_exposures": 0,
        },
        "warnings": [
            "Research-only gap-rejection result; it cannot authorize Signal, Paper, Risk, Broker, or Live",
            "FinMind completed daily stock prices are used only to form a next-day breadth signal; exact daily finalization time is unknown",
        ],
    }
