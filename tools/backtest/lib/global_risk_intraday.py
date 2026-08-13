"""Pure research engine for completed US closes and bounded TX day exposure."""

from __future__ import annotations

import math
import statistics
from bisect import bisect_left
from datetime import date
from typing import Any


MECHANISMS = {
    "coherent_us_risk_transfer",
    "nasdaq_leadership_transfer",
    "night_underreaction_continuation",
    "night_overreaction_reversal",
    "night_disagreement_us_correction",
    "night_disagreement_local_persistence",
}


class GlobalRiskIntradayError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise GlobalRiskIntradayError(
            "global_risk_date_invalid",
            "Global-risk research input contains an invalid date",
        ) from exc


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


def _validate(config: dict[str, Any], hypothesis: dict[str, Any]) -> dict[str, Any]:
    parameters = hypothesis.get("parameters")
    if not isinstance(parameters, dict):
        raise GlobalRiskIntradayError(
            "global_risk_parameters_invalid",
            "Global-risk research parameters are missing",
        )
    try:
        mechanism = str(parameters["mechanism"])
        minimum_history = int(parameters["minimum_prior_us_observations"])
        lookback = int(parameters["strong_move_lookback_observations"])
        percentile = float(parameters["strong_move_percentile"])
        underreaction = float(parameters["underreaction_maximum_ratio"])
        overreaction = float(parameters["overreaction_minimum_ratio"])
        maximum_gap = int(parameters["maximum_calendar_gap_days"])
        leadership_lookback = int(
            parameters.get("leadership_lookback_observations", lookback)
        )
        leadership_percentile = float(
            parameters.get("leadership_percentile", percentile)
        )
        minimum_composite_return = float(
            parameters.get("minimum_equity_composite_absolute_return", 0)
        )
        cost = float(config["cost_points_per_side"])
        annualization = int(config["annualization_periods"])
        point_value = float(config["point_value_twd"])
        evaluation_start = _day(config["evaluation_start_date"])
        evaluation_end = _day(config["evaluation_end_date"])
    except (KeyError, TypeError, ValueError) as exc:
        raise GlobalRiskIntradayError(
            "global_risk_parameters_invalid",
            "Global-risk research parameters are incomplete",
        ) from exc
    if (
        mechanism not in MECHANISMS
        or minimum_history < 2
        or lookback < minimum_history
        or not 0 < percentile < 1
        or not 0 < underreaction < 1
        or overreaction <= 1
        or maximum_gap < 1
        or leadership_lookback < minimum_history
        or not 0 < leadership_percentile < 1
        or (
            mechanism == "nasdaq_leadership_transfer"
            and minimum_composite_return <= 0
        )
        or cost < 0
        or annualization <= 0
        or point_value <= 0
        or evaluation_end < evaluation_start
        or parameters.get("require_equity_direction_agreement") is not True
        or parameters.get("require_vix_confirmation") is not True
        or parameters.get("end_of_day_flat") is not True
    ):
        raise GlobalRiskIntradayError(
            "global_risk_parameters_invalid",
            "Global-risk research parameters violate the frozen safety contract",
        )
    return {
        **parameters,
        "mechanism": mechanism,
        "minimum_prior_us_observations": minimum_history,
        "strong_move_lookback_observations": lookback,
        "strong_move_percentile": percentile,
        "underreaction_maximum_ratio": underreaction,
        "overreaction_minimum_ratio": overreaction,
        "maximum_calendar_gap_days": maximum_gap,
        "leadership_lookback_observations": leadership_lookback,
        "leadership_percentile": leadership_percentile,
        "minimum_equity_composite_absolute_return": minimum_composite_return,
        "cost_points_per_side": cost,
        "annualization_periods": annualization,
        "point_value_twd": point_value,
        "evaluation_start_date": evaluation_start,
        "evaluation_end_date": evaluation_end,
    }


def build_us_risk_features(
    rows: list[dict[str, Any]],
    parameters: dict[str, Any],
) -> list[dict[str, Any]]:
    ordered = sorted(rows, key=lambda item: str(item.get("date", "")))
    returns: list[dict[str, Any]] = []
    leadership_lookback = int(
        parameters.get(
            "leadership_lookback_observations",
            parameters["strong_move_lookback_observations"],
        )
    )
    leadership_percentile = float(
        parameters.get(
            "leadership_percentile",
            parameters["strong_move_percentile"],
        )
    )
    for previous, current in zip(ordered, ordered[1:]):
        try:
            sp_return = float(current["sp500_close"]) / float(previous["sp500_close"]) - 1
            nasdaq_return = float(current["nasdaq_close"]) / float(previous["nasdaq_close"]) - 1
            vix_return = float(current["vix_close"]) / float(previous["vix_close"]) - 1
        except (KeyError, TypeError, ValueError, ZeroDivisionError) as exc:
            raise GlobalRiskIntradayError(
                "global_risk_market_invalid",
                "Global-risk market data contains invalid close values",
            ) from exc
        composite = (sp_return + nasdaq_return) / 2
        prior_magnitudes = [
            abs(item["equity_composite_return"])
            for item in returns[-parameters["strong_move_lookback_observations"] :]
        ]
        threshold = (
            _percentile(prior_magnitudes, parameters["strong_move_percentile"])
            if len(prior_magnitudes) >= parameters["minimum_prior_us_observations"]
            else None
        )
        prior_leadership_magnitudes = [
            abs(item["nasdaq_return"] - item["sp500_return"])
            for item in returns[-leadership_lookback:]
        ]
        leadership_threshold = (
            _percentile(
                prior_leadership_magnitudes,
                leadership_percentile,
            )
            if len(prior_leadership_magnitudes)
            >= parameters["minimum_prior_us_observations"]
            else None
        )
        direction = 1 if composite > 0 else -1 if composite < 0 else 0
        nasdaq_leadership = direction * (nasdaq_return - sp_return)
        equity_agreement = sp_return * nasdaq_return > 0
        vix_confirmation = direction != 0 and vix_return * direction < 0
        if parameters["mechanism"] == "nasdaq_leadership_transfer":
            qualified = bool(
                leadership_threshold is not None
                and nasdaq_leadership >= leadership_threshold
                and abs(composite)
                >= parameters["minimum_equity_composite_absolute_return"]
                and equity_agreement
                and vix_confirmation
            )
        else:
            qualified = bool(
                threshold is not None
                and abs(composite) >= threshold
                and equity_agreement
                and vix_confirmation
            )
        returns.append(
            {
                "date": str(current["date"]),
                "day": _day(current["date"]),
                "sp500_return": sp_return,
                "nasdaq_return": nasdaq_return,
                "vix_return": vix_return,
                "equity_composite_return": composite,
                "absolute_equity_composite_return": abs(composite),
                "strong_move_threshold": threshold,
                "nasdaq_leadership_magnitude": nasdaq_leadership,
                "nasdaq_leadership_threshold": leadership_threshold,
                "direction": direction,
                "qualified": qualified,
            }
        )
    return returns


def _position(
    mechanism: str,
    us_direction: int,
    us_magnitude: float,
    night_return: float | None,
    parameters: dict[str, Any],
) -> int:
    if mechanism in {
        "coherent_us_risk_transfer",
        "nasdaq_leadership_transfer",
    }:
        return us_direction
    if night_return is None or night_return == 0 or us_magnitude <= 0:
        return 0
    night_direction = 1 if night_return > 0 else -1
    ratio = abs(night_return) / us_magnitude
    if mechanism == "night_underreaction_continuation":
        return (
            us_direction
            if night_direction == us_direction
            and ratio <= parameters["underreaction_maximum_ratio"]
            else 0
        )
    if mechanism == "night_overreaction_reversal":
        return (
            -us_direction
            if night_direction == us_direction
            and ratio >= parameters["overreaction_minimum_ratio"]
            else 0
        )
    if night_direction == us_direction:
        return 0
    if mechanism == "night_disagreement_us_correction":
        return us_direction
    return night_direction


def evaluate_global_risk_intraday(
    day_rows: list[dict[str, Any]],
    night_rows: list[dict[str, Any]],
    us_rows: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate one frozen mechanism with open-to-close TX day exposure only."""

    parameters = _validate(config, hypothesis)
    features = build_us_risk_features(us_rows, parameters)
    feature_days = [item["day"] for item in features]
    night_by_date = {str(item.get("date")): item for item in night_rows}
    day_rows_by_date: dict[str, list[dict[str, Any]]] = {}
    for item in day_rows:
        day_rows_by_date.setdefault(str(item.get("date", "")), []).append(item)
    evaluation_dates = [
        day_text
        for day_text in sorted(day_rows_by_date)
        if parameters["evaluation_start_date"]
        <= _day(day_text)
        <= parameters["evaluation_end_date"]
    ]
    if not evaluation_dates:
        raise GlobalRiskIntradayError(
            "global_risk_evaluation_period_empty",
            "No complete TX day observations are available in the evaluation period",
        )

    returns: list[float] = []
    gross_points: list[float] = []
    net_points: list[float] = []
    period_log: list[dict[str, Any]] = []
    trade_log: list[dict[str, Any]] = []
    missing_context = 0
    unsafe_expiry = 0
    for day_text in evaluation_dates:
        execution_day = _day(day_text)
        feature_index = bisect_left(feature_days, execution_day) - 1
        feature = features[feature_index] if feature_index >= 0 else None
        night = night_by_date.get(str(feature["date"])) if feature is not None else None
        contract = str(night.get("contract", "")) if night is not None else ""
        row = next(
            (
                candidate
                for candidate in day_rows_by_date[day_text]
                if str(candidate.get("contract", "")) == contract
            ),
            None,
        )
        valid_prices = bool(
            row is not None
            and row.get("open") not in (None, "")
            and row.get("close") not in (None, "")
        )
        exact_context = bool(
            feature is not None
            and (execution_day - feature["day"]).days <= parameters["maximum_calendar_gap_days"]
            and night is not None
            and row is not None
        )
        expiry_unsafe = False
        if len(contract) == 6 and contract.isdigit():
            year = int(contract[:4])
            month = int(contract[4:])
            first = date(year, month, 1)
            third_wednesday = date(year, month, 1 + (2 - first.weekday()) % 7 + 14)
            expiry_unsafe = execution_day >= third_wednesday
        if expiry_unsafe:
            unsafe_expiry += 1
        if not exact_context or not valid_prices:
            missing_context += 1
        night_return = None
        if night is not None and night.get("open") not in (None, "") and night.get("close") not in (None, ""):
            try:
                night_return = float(night["close"]) / float(night["open"]) - 1
            except (TypeError, ValueError, ZeroDivisionError):
                night_return = None
        position = 0
        if exact_context and valid_prices and not expiry_unsafe and feature and feature["qualified"]:
            position = _position(
                parameters["mechanism"],
                int(feature["direction"]),
                float(feature["absolute_equity_composite_return"]),
                night_return,
                parameters,
            )
        gross = 0.0
        net = 0.0
        if position:
            entry = float(row["open"])
            exit_price = float(row["close"])
            gross = position * (exit_price - entry)
            net = gross - 2 * parameters["cost_points_per_side"]
            trade_log.append(
                {
                    "signal_date": day_text,
                    "us_date": str(feature["date"]),
                    "contract": contract,
                    "direction": "long" if position > 0 else "short",
                    "entry_price": entry,
                    "exit_price": exit_price,
                    "exit_reason": "day_close",
                    "gross_pnl_points": gross,
                    "net_pnl_points": net,
                    "winning": net > 0,
                    "equity_composite_return": feature["equity_composite_return"],
                    "sp500_return": feature["sp500_return"],
                    "nasdaq_return": feature["nasdaq_return"],
                    "nasdaq_leadership_magnitude": feature[
                        "nasdaq_leadership_magnitude"
                    ],
                    "nasdaq_leadership_threshold": feature[
                        "nasdaq_leadership_threshold"
                    ],
                    "vix_return": feature["vix_return"],
                    "night_return": night_return,
                }
            )
        base_price = float(row["open"]) if valid_prices and float(row["open"]) > 0 else 1.0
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
            "turnover_sides": len(trade_log) * 2,
            "missing_context_cash_observations": missing_context,
            "unsafe_expiry_cash_observations": unsafe_expiry,
            "overnight_exposure_observations": 0,
            "end_of_day_open_position_observations": 0,
        },
        "period_log": period_log,
        "trade_log": trade_log,
        "round_trip_log": trade_log,
        "warnings": [
            "Research-only engine; unavailable to Agent Signal and Go Runtime trading paths",
            "Only completed US cash closes and the matching completed target-product night session may inform the next target-product day session",
            "Missing context, contract mismatch, or expiry uncertainty results in cash",
        ],
    }
