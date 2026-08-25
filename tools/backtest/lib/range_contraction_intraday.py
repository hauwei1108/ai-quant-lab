"""Research-only Sideway range-contraction reversal evaluator."""

from __future__ import annotations

import math
import statistics
from datetime import date
from typing import Any


class RangeContractionIntradayError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise RangeContractionIntradayError(
            "range_contraction_date_invalid",
            "Range-contraction input contains an invalid date",
        ) from exc


def _max_drawdown(returns: list[float]) -> float:
    equity = peak = 1.0
    drawdown = 0.0
    for value in returns:
        equity *= 1 + value
        peak = max(peak, equity)
        drawdown = min(drawdown, equity / peak - 1)
    return drawdown


def _validate_contract(config: dict[str, Any], hypothesis: dict[str, Any]) -> dict[str, Any]:
    if hypothesis.get("hypothesis_id") != "tx-sideway-range-contraction-reversal":
        raise RangeContractionIntradayError(
            "range_contraction_hypothesis_unsupported",
            "Only the frozen Sideway range-contraction hypothesis is supported",
        )
    expected = {
        "previous_reference_sessions": 1,
        "contraction_comparison": "signal_range_strictly_less_than_previous_range",
        "positive_body_direction": "short",
        "negative_body_direction": "long",
        "doji_result": "cash",
        "require_reference_signal_execution_same_contract": True,
        "minimum_trading_days_to_expiry": 3,
        "maximum_calendar_gap_days": 4,
        "maximum_round_trips_per_day": 1,
        "end_of_day_flat": True,
    }
    parameters = hypothesis.get("parameters")
    eligibility = hypothesis.get("regime_eligibility")
    applicable = eligibility.get("applicable") if isinstance(eligibility, dict) else None
    if (
        not isinstance(parameters, dict)
        or any(parameters.get(key) != value for key, value in expected.items())
        or hypothesis.get("regime_attribution_lag") != "prior_completed_day"
        or applicable
        != [
            {
                "direction": "Sideway",
                "volatility": ["Low", "Normal"],
                "allowed_positions": ["long", "short"],
            }
        ]
    ):
        raise RangeContractionIntradayError(
            "range_contraction_parameters_invalid",
            "Sideway range-contraction frozen parameters are invalid",
        )
    for field in (
        "previous_reference_sessions",
        "contraction_comparison",
        "positive_body_direction",
        "negative_body_direction",
        "doji_result",
        "require_reference_signal_execution_same_contract",
        "minimum_trading_days_to_expiry",
        "maximum_calendar_gap_days",
    ):
        if config.get(field) != expected[field]:
            raise RangeContractionIntradayError(
                "range_contraction_parameters_changed",
                "Sideway range-contraction config changed a frozen parameter",
            )
    if config.get("session") != "day":
        raise RangeContractionIntradayError(
            "range_contraction_config_invalid",
            "Sideway range-contraction execution must use the TX day session",
        )
    return expected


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
        bucket[f"{trade['direction']}_round_trips"] += 1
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


def evaluate_range_contraction_sideway_reversal(
    series: list[dict[str, Any]],
    regime_tags: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> dict[str, Any]:
    """Reverse a contracted signal-day body at the next complete TX day session."""

    parameters = _validate_contract(config, hypothesis)
    cost_per_side = float(config.get("cost_points_per_side", -1))
    annualization = int(config.get("annualization_periods", 0))
    point_value = float(config.get("point_value_twd", 0))
    if cost_per_side < 0 or annualization <= 0 or point_value <= 0:
        raise RangeContractionIntradayError(
            "range_contraction_config_invalid",
            "Sideway range-contraction reporting or cost config is invalid",
        )
    regime_by_date = {str(tag.get("date")): tag for tag in regime_tags}
    if len(regime_by_date) != len(regime_tags):
        raise RangeContractionIntradayError(
            "range_contraction_regime_duplicate",
            "Sideway range-contraction input contains duplicate Regime dates",
        )
    evaluation_start = _day(config.get("evaluation_start_date", config.get("start_date")))
    evaluation_end = _day(config.get("evaluation_end_date", config.get("end_date")))
    recent_windows = config.get("recent_oos_windows")
    if (
        not isinstance(recent_windows, list)
        or len(recent_windows) != 2
        or not all(isinstance(item, dict) for item in recent_windows)
        or [item.get("name") for item in recent_windows] != ["recent_oos_1", "recent_oos_2"]
    ):
        raise RangeContractionIntradayError(
            "range_contraction_config_invalid",
            "Sideway range-contraction config must freeze both recent OOS windows",
        )
    normalized_windows = [
        {"name": str(item["name"]), "start": _day(item["start"]), "end": _day(item["end"])}
        for item in recent_windows
    ]
    if (
        any(item["start"] > item["end"] for item in normalized_windows)
        or normalized_windows[0]["end"] >= normalized_windows[1]["start"]
    ):
        raise RangeContractionIntradayError(
            "range_contraction_config_invalid",
            "Sideway range-contraction recent OOS windows must be ordered and non-overlapping",
        )

    round_trips: list[dict[str, Any]] = []
    period_log: list[dict[str, Any]] = []
    daily_returns: list[float] = []
    contract_change_cash = 0
    calendar_gap_cash = 0
    expiry_cash = 0
    regime_gate_cash = 0
    equal_or_expanded_cash = 0
    doji_cash = 0

    for signal_index in range(1, len(series) - 1):
        reference = series[signal_index - 1]
        signal = series[signal_index]
        execution = series[signal_index + 1]
        reference_date = str(reference.get("date"))
        signal_date = str(signal.get("date"))
        execution_date = str(execution.get("date"))
        if not (
            evaluation_start <= _day(signal_date)
            and _day(execution_date) <= evaluation_end
        ):
            continue
        position = 0
        reason = "no_range_contraction_signal"
        regime = regime_by_date.get(reference_date, {})
        regime_direction = str(regime.get("direction", "uncertain"))
        regime_volatility = str(regime.get("volatility", "uncertain"))
        contract = str(signal.get("contract") or "")
        if (
            not contract
            or str(reference.get("contract") or "") != contract
            or str(execution.get("contract") or "") != contract
        ):
            reason = "contract_discontinuity_cash"
            contract_change_cash += 1
        elif (
            (_day(signal_date) - _day(reference_date)).days
            > int(parameters["maximum_calendar_gap_days"])
            or (_day(execution_date) - _day(signal_date)).days
            > int(parameters["maximum_calendar_gap_days"])
        ):
            reason = "calendar_gap_cash"
            calendar_gap_cash += 1
        elif any(
            item.get("verified_last_trading_day") is None
            or item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"])
            <= int(parameters["minimum_trading_days_to_expiry"])
            for item in (reference, signal, execution)
        ):
            reason = "expiry_not_safe"
            expiry_cash += 1
        elif not (
            regime_direction == "Sideway" and regime_volatility in {"Low", "Normal"}
        ):
            reason = "regime_gate_cash"
            regime_gate_cash += 1
        else:
            required = [
                reference.get(field) for field in ("open", "high", "low", "close")
            ] + [signal.get(field) for field in ("open", "high", "low", "close")]
            if any(value is None for value in required):
                raise RangeContractionIntradayError(
                    "intraday_contract_price_missing",
                    "Reference or signal-day OHLC is missing",
                )
            reference_range = float(reference["high"]) - float(reference["low"])
            signal_range = float(signal["high"]) - float(signal["low"])
            if not (reference_range > 0 and signal_range > 0):
                raise RangeContractionIntradayError(
                    "intraday_contract_price_invalid",
                    "Reference or signal-day OHLC range is invalid",
                )
            if signal_range >= reference_range:
                reason = "equal_or_expanded_range_cash"
                equal_or_expanded_cash += 1
            elif float(signal["close"]) == float(signal["open"]):
                reason = "doji_cash"
                doji_cash += 1
            elif float(signal["close"]) > float(signal["open"]):
                position = -1
                reason = "contracted_positive_body_short"
            else:
                position = 1
                reason = "contracted_negative_body_long"

        gross = net = normalized_return = 0.0
        if position:
            if execution.get("open") is None or execution.get("close") is None:
                raise RangeContractionIntradayError(
                    "intraday_contract_price_missing",
                    "Execution-day open or close is missing",
                )
            entry = float(execution["open"])
            exit_price = float(execution["close"])
            gross = position * (exit_price - entry)
            net = gross - 2 * cost_per_side
            normalized_return = net / entry
            direction = "long" if position > 0 else "short"
            round_trips.append(
                {
                    "signal_date": signal_date,
                    "entry_date": execution_date,
                    "exit_date": execution_date,
                    "contract": contract,
                    "direction": direction,
                    "entry_price": entry,
                    "exit_price": exit_price,
                    "gross_pnl_points": gross,
                    "total_cost_points": 2 * cost_per_side,
                    "net_pnl_points": net,
                    "entry_reason": reason,
                    "exit_reason": "end_of_day_flat",
                    "regime_direction": regime_direction,
                    "regime_volatility": regime_volatility,
                    "regime_information_date": reference_date,
                }
            )
        daily_returns.append(normalized_return)
        period_log.append(
            {
                "reference_date": reference_date,
                "signal_date": signal_date,
                "execution_date": execution_date,
                "position": position,
                "reason": reason,
                "regime_direction": regime_direction,
                "regime_volatility": regime_volatility,
                "regime_information_date": reference_date,
                "gross_pnl_points": gross,
                "net_pnl_points": net,
                "end_of_day_position": 0,
            }
        )

    net_values = [float(item["net_pnl_points"]) for item in round_trips]
    gross_values = [float(item["gross_pnl_points"]) for item in round_trips]
    largest_winner = max(net_values) if net_values else None
    recent_metrics = {
        item["name"]: {
            "start": item["start"].isoformat(),
            "end": item["end"].isoformat(),
            "round_trips": sum(
                item["start"] <= _day(trade["signal_date"])
                and _day(trade["entry_date"]) <= item["end"]
                for trade in round_trips
            ),
            "net_pnl_points": sum(
                float(trade["net_pnl_points"])
                for trade in round_trips
                if item["start"] <= _day(trade["signal_date"])
                and _day(trade["entry_date"]) <= item["end"]
            ),
        }
        for item in normalized_windows
    }
    mean_return = statistics.mean(daily_returns) if daily_returns else 0.0
    stdev = statistics.stdev(daily_returns) if len(daily_returns) > 1 else 0.0
    return {
        "metrics": {
            "round_trips": len(round_trips),
            "long_round_trips": sum(item["direction"] == "long" for item in round_trips),
            "short_round_trips": sum(item["direction"] == "short" for item in round_trips),
            "gross_pnl_points": sum(gross_values),
            "net_pnl_points": sum(net_values),
            "largest_winner_pnl_points": largest_winner,
            "net_without_largest_winner_points": (
                sum(net_values) - largest_winner if largest_winner is not None else None
            ),
            "total_cost_points": len(round_trips) * 2 * cost_per_side,
            "win_rate": sum(value > 0 for value in net_values) / len(net_values) if net_values else None,
            "total_return_price_normalized": sum(daily_returns),
            "sharpe_zero_rate": mean_return / stdev * math.sqrt(annualization) if stdev > 0 else None,
            "max_drawdown": _max_drawdown(daily_returns),
            "contract_change_cash_observations": contract_change_cash,
            "calendar_gap_cash_observations": calendar_gap_cash,
            "expiry_cash_observations": expiry_cash,
            "regime_gate_cash_observations": regime_gate_cash,
            "equal_or_expanded_range_cash_observations": equal_or_expanded_cash,
            "doji_cash_observations": doji_cash,
            "end_of_day_open_positions": 0,
        },
        "round_trip_log": round_trips,
        "period_log": period_log,
        "recent_oos_window_metrics": recent_metrics,
        "regime_evidence": _regime_evidence(period_log, round_trips),
        "integrity": {
            "future_observations_used": 0,
            "held_contract_substitutions": 0,
            "overnight_exposure_observations": 0,
            "end_of_day_open_positions": 0,
            "forbidden_regime_exposures": 0,
        },
        "warnings": [
            "Research-only Sideway range-contraction result; it cannot authorize Signal, Paper, Risk, Broker, or Live",
        ],
    }
