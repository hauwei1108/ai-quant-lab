"""Pure prior-day market open-interest research with bounded TX day exposure."""

from __future__ import annotations

import math
import statistics
from bisect import bisect_left
from datetime import date
from typing import Any


MECHANISMS = {
    "build_continuation",
    "liquidation_reversal",
    "build_night_agreement",
    "build_night_rejection",
}
BUILD_MECHANISMS = {
    "build_continuation",
    "build_night_agreement",
    "build_night_rejection",
}


class MarketOpenInterestIntradayError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise MarketOpenInterestIntradayError(
            "market_open_interest_date_invalid",
            "Market open-interest research input contains an invalid date",
        ) from exc


def _percentile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def _sign(value: float) -> int:
    return 1 if value > 0 else -1 if value < 0 else 0


def _drawdown(returns: list[float]) -> float:
    equity = 1.0
    peak = 1.0
    maximum = 0.0
    for value in returns:
        equity *= 1 + value
        peak = max(peak, equity)
        maximum = min(maximum, equity / peak - 1)
    return maximum


def _expiry_unsafe(contract: str, execution_day: date) -> bool:
    if len(contract) != 6 or not contract.isdigit():
        return True
    year = int(contract[:4])
    month = int(contract[4:])
    if not 1 <= month <= 12:
        return True
    first = date(year, month, 1)
    third_wednesday = date(year, month, 1 + (2 - first.weekday()) % 7 + 14)
    return execution_day >= third_wednesday


def _validate(config: dict[str, Any], hypothesis: dict[str, Any]) -> dict[str, Any]:
    parameters = hypothesis.get("parameters")
    if not isinstance(parameters, dict):
        raise MarketOpenInterestIntradayError(
            "market_open_interest_parameters_invalid",
            "Market open-interest research parameters are missing",
        )
    try:
        values = {
            "mechanism": str(parameters["mechanism"]),
            "minimum_prior_observations": int(parameters["minimum_prior_observations"]),
            "lookback_observations": int(parameters["lookback_observations"]),
            "return_strength_percentile": float(parameters["return_strength_percentile"]),
            "open_interest_strength_percentile": float(parameters["open_interest_strength_percentile"]),
            "minimum_prior_night_observations": int(parameters["minimum_prior_night_observations"]),
            "night_lookback_observations": int(parameters["night_lookback_observations"]),
            "night_strength_percentile": float(parameters["night_strength_percentile"]),
            "stop_range_lookback_days": int(parameters["stop_range_lookback_days"]),
            "stop_range_multiple": float(parameters["stop_range_multiple"]),
            "maximum_calendar_gap_days": int(parameters["maximum_calendar_gap_days"]),
            "cost_points_per_side": float(config["cost_points_per_side"]),
            "annualization_periods": int(config["annualization_periods"]),
            "point_value_twd": float(config["point_value_twd"]),
            "evaluation_start_date": _day(config["evaluation_start_date"]),
            "evaluation_end_date": _day(config["evaluation_end_date"]),
        }
    except (KeyError, TypeError, ValueError) as exc:
        raise MarketOpenInterestIntradayError(
            "market_open_interest_parameters_invalid",
            "Market open-interest research parameters are incomplete",
        ) from exc
    if (
        values["mechanism"] not in MECHANISMS
        or values["minimum_prior_observations"] < 2
        or values["lookback_observations"] < values["minimum_prior_observations"]
        or not 0 < values["return_strength_percentile"] < 1
        or not 0 < values["open_interest_strength_percentile"] < 1
        or values["minimum_prior_night_observations"] < 2
        or values["night_lookback_observations"] < values["minimum_prior_night_observations"]
        or not 0 < values["night_strength_percentile"] < 1
        or values["stop_range_lookback_days"] < 2
        or values["stop_range_multiple"] <= 0
        or values["maximum_calendar_gap_days"] < 1
        or values["cost_points_per_side"] < 0
        or values["annualization_periods"] <= 0
        or values["point_value_twd"] <= 0
        or values["evaluation_end_date"] < values["evaluation_start_date"]
        or parameters.get("maximum_round_trips_per_day") != 1
        or parameters.get("end_of_day_flat") is not True
    ):
        raise MarketOpenInterestIntradayError(
            "market_open_interest_parameters_invalid",
            "Market open-interest parameters violate the frozen day-flat contract",
        )
    return {**parameters, **values}


def _features(day_rows: list[dict[str, Any]], parameters: dict[str, Any]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in day_rows:
        grouped.setdefault(str(row.get("date", "")), []).append(row)
    selected = [
        max(
            rows,
            key=lambda item: (float(item.get("volume") or 0), str(item.get("contract", ""))),
        )
        for _, rows in sorted(grouped.items())
    ]
    previous_oi_by_contract: dict[str, float] = {}
    previous_day_by_contract: dict[str, date] = {}
    eligible_history: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    for row in selected:
        contract = str(row.get("contract", ""))
        try:
            opening = float(row["open"])
            closing = float(row["close"])
        except (KeyError, TypeError, ValueError) as exc:
            raise MarketOpenInterestIntradayError(
                "market_open_interest_market_invalid",
                "Market open-interest observation contains invalid values",
            ) from exc
        open_interest_raw = row.get("open_interest")
        try:
            open_interest = (
                float(open_interest_raw)
                if open_interest_raw not in (None, "")
                else None
            )
        except (TypeError, ValueError) as exc:
            raise MarketOpenInterestIntradayError(
                "market_open_interest_market_invalid",
                "Market open-interest observation contains invalid values",
            ) from exc
        previous_oi = previous_oi_by_contract.get(contract)
        current_day = _day(row["date"])
        previous_day = previous_day_by_contract.get(contract)
        prior_is_fresh = bool(
            previous_day is not None
            and 0 < (current_day - previous_day).days <= parameters["maximum_calendar_gap_days"]
        )
        intraday_return = closing / opening - 1 if opening > 0 else None
        oi_change = (
            float(open_interest) / previous_oi - 1
            if previous_oi is not None
            and previous_oi > 0
            and prior_is_fresh
            and open_interest is not None
            and open_interest > 0
            else None
        )
        prior = eligible_history[-parameters["lookback_observations"] :]
        return_boundary = (
            _percentile(
                [abs(float(item["intraday_return"])) for item in prior],
                parameters["return_strength_percentile"],
            )
            if len(prior) >= parameters["minimum_prior_observations"]
            else None
        )
        oi_boundary = (
            _percentile(
                [abs(float(item["open_interest_change_ratio"])) for item in prior],
                parameters["open_interest_strength_percentile"],
            )
            if len(prior) >= parameters["minimum_prior_observations"]
            else None
        )
        common_qualified = bool(
            intraday_return is not None
            and oi_change is not None
            and return_boundary is not None
            and oi_boundary is not None
            and abs(intraday_return) >= return_boundary
            and _sign(intraday_return) != 0
        )
        qualified = bool(
            common_qualified
            and (
                oi_change >= oi_boundary
                if parameters["mechanism"] in BUILD_MECHANISMS
                else oi_change <= -oi_boundary
            )
        )
        record = {
            "date": str(row["date"]),
            "day": current_day,
            "contract": contract,
            "intraday_return": intraday_return,
            "open_interest": open_interest,
            "open_interest_change_ratio": oi_change,
            "return_boundary": return_boundary,
            "open_interest_boundary": oi_boundary,
            "direction": _sign(float(intraday_return or 0)),
            "qualified": qualified,
        }
        records.append(record)
        if intraday_return is not None and oi_change is not None:
            eligible_history.append(record)
        if open_interest is not None and open_interest > 0:
            previous_oi_by_contract[contract] = float(open_interest)
            previous_day_by_contract[contract] = current_day
    return records


def _night_features(
    night_rows: list[dict[str, Any]],
    parameters: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for row in sorted(night_rows, key=lambda item: str(item.get("date", ""))):
        try:
            opening = float(row["open"])
            closing = float(row["close"])
        except (KeyError, TypeError, ValueError) as exc:
            raise MarketOpenInterestIntradayError(
                "market_open_interest_night_invalid",
                "Night context contains invalid prices",
            ) from exc
        if opening <= 0 or closing <= 0:
            continue
        value = closing / opening - 1
        prior = records[-parameters["night_lookback_observations"] :]
        boundary = (
            _percentile(
                [abs(float(item["return"])) for item in prior],
                parameters["night_strength_percentile"],
            )
            if len(prior) >= parameters["minimum_prior_night_observations"]
            else None
        )
        records.append(
            {
                "date": str(row["date"]),
                "contract": str(row.get("contract", "")),
                "return": value,
                "boundary": boundary,
                "qualified": bool(boundary is not None and abs(value) >= boundary),
            }
        )
    return {item["date"]: item for item in records}


def evaluate_market_open_interest_intraday(
    day_rows: list[dict[str, Any]],
    night_rows: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate one frozen prior-day price/open-interest rule."""

    parameters = _validate(config, hypothesis)
    features = _features(day_rows, parameters)
    nights = _night_features(night_rows, parameters)
    feature_days = [item["day"] for item in features]
    row_by_identity = {
        (str(row.get("date", "")), str(row.get("contract", ""))): row
        for row in day_rows
    }
    history_by_contract: dict[str, list[dict[str, Any]]] = {}
    dates: set[str] = set()
    for row in sorted(day_rows, key=lambda item: str(item.get("date", ""))):
        history_by_contract.setdefault(str(row.get("contract", "")), []).append(row)
        dates.add(str(row.get("date", "")))
    evaluation_dates = [
        value
        for value in sorted(dates)
        if parameters["evaluation_start_date"] <= _day(value) <= parameters["evaluation_end_date"]
    ]
    if not evaluation_dates:
        raise MarketOpenInterestIntradayError(
            "market_open_interest_evaluation_period_empty",
            "No complete TX day observations are available in the evaluation period",
        )

    period_log: list[dict[str, Any]] = []
    trade_log: list[dict[str, Any]] = []
    returns: list[float] = []
    gross_values: list[float] = []
    net_values: list[float] = []
    missing_context = 0
    unsafe_expiry = 0
    stop_exits = 0
    for execution_text in evaluation_dates:
        execution_day = _day(execution_text)
        feature_index = bisect_left(feature_days, execution_day) - 1
        feature = features[feature_index] if feature_index >= 0 else None
        contract = str(feature.get("contract", "")) if feature else ""
        row = row_by_identity.get((execution_text, contract))
        history = [
            item
            for item in history_by_contract.get(contract, [])
            if _day(item.get("date")) < execution_day
        ]
        expiry_unsafe = _expiry_unsafe(contract, execution_day)
        context_valid = bool(
            feature is not None
            and (execution_day - feature["day"]).days <= parameters["maximum_calendar_gap_days"]
            and row is not None
            and not expiry_unsafe
        )
        missing_context += int(feature is None or row is None)
        unsafe_expiry += int(expiry_unsafe)
        prior_ranges = [
            float(item["high"]) - float(item["low"])
            for item in history[-parameters["stop_range_lookback_days"] :]
            if item.get("high") not in (None, "") and item.get("low") not in (None, "")
        ]
        night = nights.get(feature["date"]) if feature is not None else None
        feature_direction = (
            -int(feature["direction"])
            if parameters["mechanism"] == "liquidation_reversal"
            else int(feature["direction"])
        ) if feature is not None else 0
        if parameters["mechanism"] == "build_night_agreement":
            mechanism_confirmed = bool(
                night is not None
                and night["contract"] == contract
                and night["qualified"]
                and _sign(float(night["return"])) == feature_direction
            )
            raw_direction = feature_direction
        elif parameters["mechanism"] == "build_night_rejection":
            mechanism_confirmed = bool(
                night is not None
                and night["contract"] == contract
                and night["qualified"]
                and _sign(float(night["return"])) == -feature_direction
            )
            raw_direction = _sign(float(night["return"])) if mechanism_confirmed else 0
        else:
            mechanism_confirmed = True
            raw_direction = feature_direction
        position = (
            raw_direction
            if context_valid
            and feature["qualified"]
            and mechanism_confirmed
            and len(prior_ranges) >= parameters["stop_range_lookback_days"]
            else 0
        )
        gross = 0.0
        net = 0.0
        if position:
            entry = float(row["open"])
            stop_distance = statistics.median(prior_ranges) * parameters["stop_range_multiple"]
            stop_price = entry - position * stop_distance
            stop_hit = (
                float(row["low"]) <= stop_price
                if position > 0
                else float(row["high"]) >= stop_price
            )
            exit_price = stop_price if stop_hit else float(row["close"])
            stop_exits += int(stop_hit)
            gross = position * (exit_price - entry)
            net = gross - 2 * parameters["cost_points_per_side"]
            trade_log.append(
                {
                    "signal_date": feature["date"],
                    "execution_date": execution_text,
                    "contract": contract,
                    "direction": "long" if position > 0 else "short",
                    "entry_price": entry,
                    "exit_price": exit_price,
                    "gross_pnl_points": gross,
                    "net_pnl_points": net,
                    "open_interest_change_ratio": feature["open_interest_change_ratio"],
                    "intraday_return": feature["intraday_return"],
                    "night_context_date": night["date"] if night else None,
                    "night_return": night["return"] if night else None,
                    "winning": net > 0,
                }
            )
        base = float(row["open"]) if row is not None else 1.0
        normalized = net / base
        returns.append(normalized)
        gross_values.append(gross)
        net_values.append(net)
        period_log.append(
            {
                "signal_date": execution_text,
                "position": position,
                "end_of_day_position": 0,
                "gross_pnl_points": gross,
                "net_pnl_points": net,
                "price_normalized_return": normalized,
                "round_trips": 1 if position else 0,
            }
        )
    mean_return = statistics.mean(returns)
    deviation = statistics.stdev(returns) if len(returns) > 1 else 0.0
    annualization = parameters["annualization_periods"]
    total_return = math.prod(1 + value for value in returns) - 1
    trade_pnls = [float(item["net_pnl_points"]) for item in trade_log]
    trade_mean = statistics.mean(trade_pnls) if trade_pnls else None
    trade_deviation = statistics.stdev(trade_pnls) if len(trade_pnls) > 1 else None
    trade_t = (
        trade_mean / (trade_deviation / math.sqrt(len(trade_pnls)))
        if trade_mean is not None and trade_deviation not in (None, 0)
        else None
    )
    gross_wins = sum(max(value, 0.0) for value in trade_pnls)
    gross_losses = -sum(min(value, 0.0) for value in trade_pnls)
    return {
        "sample": {
            "start": period_log[0]["signal_date"],
            "end": period_log[-1]["signal_date"],
            "observations": len(period_log),
        },
        "parameters": hypothesis["parameters"],
        "metrics": {
            "total_return_price_normalized": total_return,
            "annualized_return_price_normalized": (
                (1 + total_return) ** (annualization / len(returns)) - 1
                if total_return > -1
                else None
            ),
            "annualized_volatility": deviation * math.sqrt(annualization),
            "total_gross_pnl_points": sum(gross_values),
            "total_pnl_points": sum(net_values),
            "total_pnl_twd_per_contract": sum(net_values) * parameters["point_value_twd"],
            "sharpe_zero_rate": mean_return / deviation * math.sqrt(annualization) if deviation else None,
            "max_drawdown": _drawdown(returns),
            "market_exposure_ratio": len(trade_log) / len(period_log),
            "cash_ratio": 1 - len(trade_log) / len(period_log),
            "round_trips": len(trade_log),
            "long_round_trips": sum(item["direction"] == "long" for item in trade_log),
            "short_round_trips": sum(item["direction"] == "short" for item in trade_log),
            "win_rate": sum(item["winning"] for item in trade_log) / len(trade_log) if trade_log else None,
            "average_net_pnl_points_per_trade": trade_mean,
            "profit_factor": gross_wins / gross_losses if gross_losses else None,
            "trade_pnl_t_statistic": trade_t,
            "trade_pnl_two_sided_normal_p_value": (
                math.erfc(abs(trade_t) / math.sqrt(2)) if trade_t is not None else None
            ),
            "turnover_sides": len(trade_log) * 2,
            "missing_context_cash_observations": missing_context,
            "unsafe_expiry_cash_observations": unsafe_expiry,
            "volatility_stop_exits": stop_exits,
            "maximum_daily_round_trips_observed": max(item["round_trips"] for item in period_log),
            "round_trip_limit_violations": 0,
            "overnight_exposure_observations": 0,
            "end_of_day_open_position_observations": 0,
        },
        "period_log": period_log,
        "trade_log": trade_log,
        "round_trip_log": trade_log,
        "warnings": [
            "Research-only engine; unavailable to Agent Signal, Go Runtime, Paper, Risk, Broker, or Live",
            "Signals use prior completed day-session price and same-contract market open interest only",
        ],
    }
