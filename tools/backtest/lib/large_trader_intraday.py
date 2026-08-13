"""Pure TAIFEX large-trader open-interest TX day-session research engine."""

from __future__ import annotations

import math
import statistics
from bisect import bisect_left
from datetime import date
from typing import Any


MECHANISMS = {
    "futures_level_continuation",
    "futures_change_continuation",
    "options_level_continuation",
    "futures_options_level_agreement",
    "combined_change_night_agreement",
    "combined_level_night_rejection",
}
NIGHT_MECHANISMS = {
    "combined_change_night_agreement",
    "combined_level_night_rejection",
}
TRADER_SCOPES = {"all_large_traders", "specific_legal_entities"}


class LargeTraderIntradayError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise LargeTraderIntradayError(
            "large_trader_date_invalid",
            "Large-trader research input contains an invalid date",
        ) from exc


def _sign(value: float) -> int:
    return 1 if value > 0 else -1 if value < 0 else 0


def _percentile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def _drawdown(returns: list[float]) -> float:
    equity = 1.0
    peak = 1.0
    maximum = 0.0
    for value in returns:
        equity *= 1 + value
        peak = max(peak, equity)
        maximum = min(maximum, equity / peak - 1)
    return maximum


def _contract_is_expiry_unsafe(contract: str, execution_day: date) -> bool:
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
        raise LargeTraderIntradayError(
            "large_trader_parameters_invalid",
            "Large-trader research parameters are missing",
        )
    try:
        values = {
            "mechanism": str(parameters["mechanism"]),
            "trader_scope": str(parameters["trader_scope"]),
            "minimum_prior_signal_observations": int(parameters["minimum_prior_signal_observations"]),
            "signal_lookback_observations": int(parameters["signal_lookback_observations"]),
            "signal_strength_percentile": float(parameters["signal_strength_percentile"]),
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
        raise LargeTraderIntradayError(
            "large_trader_parameters_invalid",
            "Large-trader research parameters are incomplete",
        ) from exc
    if (
        values["mechanism"] not in MECHANISMS
        or values["trader_scope"] not in TRADER_SCOPES
        or values["minimum_prior_signal_observations"] < 2
        or values["signal_lookback_observations"] < values["minimum_prior_signal_observations"]
        or not 0 < values["signal_strength_percentile"] < 1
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
        raise LargeTraderIntradayError(
            "large_trader_parameters_invalid",
            "Large-trader parameters violate the frozen day-flat research contract",
        )
    return {**parameters, **values}


def _large_trader_features(
    rows: list[dict[str, Any]],
    parameters: dict[str, Any],
) -> list[dict[str, Any]]:
    scope = parameters["trader_scope"]
    grouped: dict[str, dict[tuple[str, Any], dict[str, Any]]] = {}
    for row in rows:
        if (
            row.get("trader_scope") != scope
            or row.get("contract_scope") != "all_contracts"
            or row.get("observation_status") != "complete"
        ):
            continue
        grouped.setdefault(str(row.get("date", "")), {})[
            (str(row.get("market", "")), row.get("option_type"))
        ] = row

    observations: list[dict[str, Any]] = []
    previous_futures: float | None = None
    previous_options: float | None = None
    previous_combined: float | None = None
    for day_text in sorted(grouped):
        identity = grouped[day_text]
        futures = identity.get(("futures", None))
        call = identity.get(("options", "call"))
        put = identity.get(("options", "put"))
        if futures is None or call is None or put is None:
            continue
        try:
            futures_oi = float(futures["market_open_interest"])
            call_oi = float(call["market_open_interest"])
            put_oi = float(put["market_open_interest"])
            futures_score = (
                float(futures["top10_long_open_interest"])
                - float(futures["top10_short_open_interest"])
            ) / futures_oi
            call_score = (
                float(call["top10_long_open_interest"])
                - float(call["top10_short_open_interest"])
            ) / call_oi
            put_bullish_score = (
                float(put["top10_short_open_interest"])
                - float(put["top10_long_open_interest"])
            ) / put_oi
        except (KeyError, TypeError, ValueError, ZeroDivisionError) as exc:
            raise LargeTraderIntradayError(
                "large_trader_market_invalid",
                "Large-trader observation contains invalid values",
            ) from exc
        options_score = (call_score + put_bullish_score) / 2
        combined_score = (futures_score + options_score) / 2
        futures_change = futures_score - previous_futures if previous_futures is not None else None
        options_change = options_score - previous_options if previous_options is not None else None
        combined_change = combined_score - previous_combined if previous_combined is not None else None

        mechanism = parameters["mechanism"]
        if mechanism.startswith("futures_level"):
            raw_signal = futures_score
            history_field = "futures_score"
        elif mechanism == "futures_change_continuation":
            raw_signal = futures_change
            history_field = "futures_change"
        elif mechanism == "options_level_continuation":
            raw_signal = options_score
            history_field = "options_score"
        elif mechanism == "combined_change_night_agreement":
            raw_signal = combined_change
            history_field = "combined_change"
        else:
            raw_signal = combined_score
            history_field = "combined_score"
        prior_values = [
            abs(float(item[history_field]))
            for item in observations[-parameters["signal_lookback_observations"] :]
            if item.get(history_field) is not None
        ]
        threshold = (
            _percentile(prior_values, parameters["signal_strength_percentile"])
            if len(prior_values) >= parameters["minimum_prior_signal_observations"]
            else None
        )
        direction = _sign(float(raw_signal or 0))
        qualified = bool(
            raw_signal is not None
            and threshold is not None
            and direction != 0
            and abs(float(raw_signal)) >= threshold
        )
        if mechanism == "futures_options_level_agreement":
            qualified = bool(
                qualified
                and _sign(futures_score) != 0
                and _sign(futures_score) == _sign(options_score)
            )
            direction = _sign(futures_score) if qualified else 0
        observations.append(
            {
                "date": day_text,
                "day": _day(day_text),
                "futures_score": futures_score,
                "options_score": options_score,
                "combined_score": combined_score,
                "futures_change": futures_change,
                "options_change": options_change,
                "combined_change": combined_change,
                "signal_value": raw_signal,
                "signal_threshold": threshold,
                "direction": direction,
                "qualified": qualified,
            }
        )
        previous_futures = futures_score
        previous_options = options_score
        previous_combined = combined_score
    return observations


def _night_features(
    rows: list[dict[str, Any]],
    parameters: dict[str, Any],
) -> list[dict[str, Any]]:
    observations: list[dict[str, Any]] = []
    for row in sorted(rows, key=lambda item: str(item.get("date", ""))):
        try:
            opening = float(row["open"])
            closing = float(row["close"])
        except (KeyError, TypeError, ValueError) as exc:
            raise LargeTraderIntradayError(
                "large_trader_night_invalid",
                "Night context contains invalid prices",
            ) from exc
        if opening <= 0 or closing <= 0:
            continue
        night_return = closing / opening - 1
        prior = [
            abs(float(item["return"]))
            for item in observations[-parameters["night_lookback_observations"] :]
        ]
        threshold = (
            _percentile(prior, parameters["night_strength_percentile"])
            if len(prior) >= parameters["minimum_prior_night_observations"]
            else None
        )
        observations.append(
            {
                "date": str(row["date"]),
                "day": _day(row["date"]),
                "contract": str(row.get("contract", "")),
                "return": night_return,
                "threshold": threshold,
                "qualified": bool(threshold is not None and abs(night_return) >= threshold),
            }
        )
    return observations


def _mechanism_position(
    mechanism: str,
    feature: dict[str, Any],
    night: dict[str, Any] | None,
) -> int:
    if not feature["qualified"]:
        return 0
    direction = int(feature["direction"])
    if mechanism == "combined_change_night_agreement":
        return (
            direction
            if night is not None
            and night["qualified"]
            and _sign(float(night["return"])) == direction
            else 0
        )
    if mechanism == "combined_level_night_rejection":
        return (
            -direction
            if night is not None
            and night["qualified"]
            and _sign(float(night["return"])) == -direction
            else 0
        )
    return direction


def evaluate_large_trader_intraday(
    day_rows: list[dict[str, Any]],
    night_rows: list[dict[str, Any]],
    large_trader_rows: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate one frozen prior-only large-trader rule with bounded day exposure."""

    parameters = _validate(config, hypothesis)
    features = _large_trader_features(large_trader_rows, parameters)
    feature_days = [item["day"] for item in features]
    nights = _night_features(night_rows, parameters)
    night_days = [item["day"] for item in nights]
    night_by_date = {item["date"]: item for item in nights}

    day_by_identity = {
        (str(row.get("date", "")), str(row.get("contract", ""))): row
        for row in day_rows
    }
    contract_history: dict[str, list[dict[str, Any]]] = {}
    day_contract_candidates: dict[str, list[dict[str, Any]]] = {}
    dates: set[str] = set()
    for row in sorted(day_rows, key=lambda item: str(item.get("date", ""))):
        contract_history.setdefault(str(row.get("contract", "")), []).append(row)
        day_text = str(row.get("date", ""))
        day_contract_candidates.setdefault(day_text, []).append(row)
        dates.add(day_text)
    prior_day_contracts = {
        day_text: str(
            max(
                candidates,
                key=lambda item: (
                    float(item.get("volume") or 0),
                    str(item.get("contract", "")),
                ),
            ).get("contract", "")
        )
        for day_text, candidates in day_contract_candidates.items()
    }
    prior_day_dates = [_day(day_text) for day_text in sorted(prior_day_contracts)]
    prior_day_texts = sorted(prior_day_contracts)
    evaluation_dates = [
        day_text
        for day_text in sorted(dates)
        if parameters["evaluation_start_date"] <= _day(day_text) <= parameters["evaluation_end_date"]
    ]
    if not evaluation_dates:
        raise LargeTraderIntradayError(
            "large_trader_evaluation_period_empty",
            "No complete TX day observations are available in the evaluation period",
        )

    returns: list[float] = []
    gross_points: list[float] = []
    net_points: list[float] = []
    period_log: list[dict[str, Any]] = []
    trade_log: list[dict[str, Any]] = []
    missing_context = 0
    unsafe_expiry = 0
    stop_exits = 0
    for day_text in evaluation_dates:
        execution_day = _day(day_text)
        feature_index = bisect_left(feature_days, execution_day) - 1
        night_index = bisect_left(night_days, execution_day) - 1
        prior_day_index = bisect_left(prior_day_dates, execution_day) - 1
        feature = features[feature_index] if feature_index >= 0 else None
        contract_night = nights[night_index] if night_index >= 0 else None
        reaction_night = (
            night_by_date.get(feature["date"])
            if feature is not None and parameters["mechanism"] in NIGHT_MECHANISMS
            else None
        )
        if parameters["mechanism"] in NIGHT_MECHANISMS:
            contract = str(reaction_night.get("contract", "")) if reaction_night else ""
        else:
            prior_day_text = prior_day_texts[prior_day_index] if prior_day_index >= 0 else None
            contract = prior_day_contracts.get(prior_day_text, "") if prior_day_text else ""
        row = day_by_identity.get((day_text, contract))
        histories = [
            item
            for item in contract_history.get(contract, [])
            if _day(item.get("date")) < execution_day
        ]
        context_valid = bool(
            feature is not None
            and (execution_day - feature["day"]).days <= parameters["maximum_calendar_gap_days"]
            and prior_day_index >= 0
            and (execution_day - prior_day_dates[prior_day_index]).days
            <= parameters["maximum_calendar_gap_days"]
            and row is not None
        )
        if parameters["mechanism"] in NIGHT_MECHANISMS:
            context_valid = bool(
                context_valid
                and reaction_night is not None
                and reaction_night["date"] == feature["date"]
                and (execution_day - reaction_night["day"]).days
                <= parameters["maximum_calendar_gap_days"]
            )
        expiry_unsafe = _contract_is_expiry_unsafe(contract, execution_day)
        if expiry_unsafe:
            unsafe_expiry += 1
        if not context_valid:
            missing_context += 1
        position = (
            _mechanism_position(parameters["mechanism"], feature, reaction_night)
            if context_valid and not expiry_unsafe
            else 0
        )
        prior_ranges = [
            float(item["high"]) - float(item["low"])
            for item in histories[-parameters["stop_range_lookback_days"] :]
            if item.get("high") not in (None, "") and item.get("low") not in (None, "")
        ]
        if len(prior_ranges) < parameters["stop_range_lookback_days"]:
            position = 0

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
            gross = position * (exit_price - entry)
            net = gross - 2 * parameters["cost_points_per_side"]
            stop_exits += int(stop_hit)
            trade_log.append(
                {
                    "signal_date": day_text,
                    "large_trader_date": feature["date"],
                    "night_context_date": reaction_night["date"] if reaction_night else None,
                    "contract": contract,
                    "direction": "long" if position > 0 else "short",
                    "entry_price": entry,
                    "exit_price": exit_price,
                    "exit_reason": "volatility_stop" if stop_hit else "day_close",
                    "gross_pnl_points": gross,
                    "net_pnl_points": net,
                    "winning": net > 0,
                    "futures_score": feature["futures_score"],
                    "options_score": feature["options_score"],
                    "signal_value": feature["signal_value"],
                    "signal_threshold": feature["signal_threshold"],
                    "night_return": reaction_night["return"] if reaction_night else None,
                    "night_threshold": reaction_night["threshold"] if reaction_night else None,
                    "stop_distance_points": stop_distance,
                }
            )
        base_price = float(row["open"]) if row is not None and float(row["open"]) > 0 else 1.0
        normalized = net / base_price
        returns.append(normalized)
        gross_points.append(gross)
        net_points.append(net)
        period_log.append(
            {
                "signal_date": day_text,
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
    annualization = parameters["annualization_periods"]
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
            "sharpe_zero_rate": mean_return / deviation * math.sqrt(annualization) if deviation else None,
            "max_drawdown": _drawdown(returns),
            "total_gross_pnl_points": sum(gross_points),
            "total_pnl_points": sum(net_points),
            "total_pnl_twd_per_contract": sum(net_points) * parameters["point_value_twd"],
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
            "unsafe_expiry_cash_observations": unsafe_expiry,
            "volatility_stop_exits": stop_exits,
            "missing_context_cash_observations": missing_context,
            "maximum_daily_round_trips_observed": max(item["round_trips"] for item in period_log),
            "round_trip_limit_violations": 0,
            "overnight_exposure_observations": 0,
            "end_of_day_open_position_observations": 0,
        },
        "period_log": period_log,
        "trade_log": trade_log,
        "round_trip_log": trade_log,
        "warnings": [
            "Historical research result grants no Signal, Paper, Risk, Broker, or Live authority",
            "Only a completed prior trading-day large-trader report may inform the next TX day session",
            "Night data is information only; every executed position is closed within the TX day session",
        ],
    }
