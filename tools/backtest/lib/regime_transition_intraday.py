"""Pure research engine for confirmed daily-Regime transitions and day-flat TX exposure."""

from __future__ import annotations

import math
import statistics
from datetime import date
from typing import Any


class RegimeTransitionIntradayError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise RegimeTransitionIntradayError(
            "regime_transition_date_invalid",
            "Regime-transition research input contains an invalid date",
        ) from exc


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
    eligibility = hypothesis.get("regime_eligibility")
    applicable = eligibility.get("applicable") if isinstance(eligibility, dict) else None
    try:
        cost = float(config["cost_points_per_side"])
        annualization = int(config["annualization_periods"])
        point_value = float(config["point_value_twd"])
        evaluation_start = _day(config["evaluation_start_date"])
        evaluation_end = _day(config["evaluation_end_date"])
    except (KeyError, TypeError, ValueError) as exc:
        raise RegimeTransitionIntradayError(
            "regime_transition_parameters_invalid",
            "Regime-transition research parameters are incomplete",
        ) from exc
    expected_eligibility = [
        {"transition": "BullTransitionConfirmed", "allowed_position": "long"},
        {"transition": "BearTransitionConfirmed", "allowed_position": "short"},
    ]
    if (
        not isinstance(parameters, dict)
        or applicable != expected_eligibility
        or eligibility.get("all_other_or_uncertain") != "cash"
        or parameters.get("mechanism") != "confirmed_direction_transition_continuation"
        or parameters.get("confirmation_days") != 2
        or parameters.get("transition_prior_state") != "not_target_and_not_uncertain"
        or parameters.get("applicable_volatility") != ["Low", "Normal", "High"]
        or parameters.get("entry") != "next_complete_day_open"
        or parameters.get("exit") != "same_day_close"
        or parameters.get("maximum_round_trips_per_day") != 1
        or parameters.get("end_of_day_flat") is not True
        or cost < 0
        or annualization <= 0
        or point_value <= 0
        or evaluation_end < evaluation_start
    ):
        raise RegimeTransitionIntradayError(
            "regime_transition_parameters_invalid",
            "Regime-transition research parameters violate the frozen contract",
        )
    return {
        "cost_points_per_side": cost,
        "annualization_periods": annualization,
        "point_value_twd": point_value,
        "evaluation_start_date": evaluation_start,
        "evaluation_end_date": evaluation_end,
        "applicable_volatility": set(parameters["applicable_volatility"]),
    }


def _third_wednesday(contract: str) -> date | None:
    if len(contract) != 6 or not contract.isdigit():
        return None
    year = int(contract[:4])
    month = int(contract[4:])
    first = date(year, month, 1)
    return date(year, month, 1 + (2 - first.weekday()) % 7 + 14)


def evaluate_regime_transition_intraday(
    signal_series: list[dict[str, Any]],
    day_contract_rows: list[dict[str, Any]],
    regime_tags: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate one frozen two-day transition confirmation without future Regime use."""

    parameters = _validate(config, hypothesis)
    ordered_series = sorted(signal_series, key=lambda item: str(item.get("date", "")))
    series_by_date = {str(item["date"]): item for item in ordered_series}
    tags_by_date = {str(item["date"]): item for item in regime_tags}
    rows_by_date: dict[str, list[dict[str, Any]]] = {}
    for row in day_contract_rows:
        rows_by_date.setdefault(str(row.get("date", "")), []).append(row)
    evaluation_dates = [
        str(item["date"])
        for item in ordered_series
        if parameters["evaluation_start_date"]
        <= _day(item["date"])
        <= parameters["evaluation_end_date"]
    ]
    if not evaluation_dates:
        raise RegimeTransitionIntradayError(
            "regime_transition_evaluation_period_empty",
            "No complete TX day observations are available in the evaluation period",
        )

    series_dates = [str(item["date"]) for item in ordered_series]
    index_by_date = {day_text: index for index, day_text in enumerate(series_dates)}
    returns: list[float] = []
    period_log: list[dict[str, Any]] = []
    trade_log: list[dict[str, Any]] = []
    cash_reasons: dict[str, int] = {}

    for execution_date in evaluation_dates:
        execution_index = index_by_date[execution_date]
        sequence_dates = (
            series_dates[execution_index - 3 : execution_index]
            if execution_index >= 3
            else []
        )
        tags = [tags_by_date.get(day_text) for day_text in sequence_dates]
        position = 0
        transition = None
        reason = "transition_not_confirmed"
        if len(tags) != 3 or any(tag is None for tag in tags):
            reason = "regime_history_missing"
        elif any(
            tag.get("direction") == "uncertain"
            or tag.get("volatility") not in parameters["applicable_volatility"]
            for tag in tags
        ):
            reason = "uncertain_regime_cash"
        else:
            directions = [str(tag["direction"]) for tag in tags]
            if directions[0] != "Bull" and directions[1:] == ["Bull", "Bull"]:
                position = 1
                transition = "BullTransitionConfirmed"
            elif directions[0] != "Bear" and directions[1:] == ["Bear", "Bear"]:
                position = -1
                transition = "BearTransitionConfirmed"

        signal_date = sequence_dates[-1] if sequence_dates else None
        signal_row = series_by_date.get(signal_date) if signal_date else None
        execution_front = series_by_date[execution_date]
        contract = str(signal_row.get("contract", "")) if signal_row else ""
        execution_contract_unchanged = bool(
            contract and str(execution_front.get("contract", "")) == contract
        )
        expiry = _third_wednesday(contract)
        expiry_safe = bool(expiry is not None and _day(execution_date) < expiry)
        execution_row = next(
            (
                row
                for row in rows_by_date.get(execution_date, [])
                if str(row.get("contract", "")) == contract
            ),
            None,
        )
        if position and not execution_contract_unchanged:
            position = 0
            reason = "execution_contract_changed_cash"
        elif position and not expiry_safe:
            position = 0
            reason = "expiry_safety_cash"
        elif position and execution_row is None:
            raise RegimeTransitionIntradayError(
                "intraday_contract_price_missing",
                "Confirmed Regime-transition contract is missing execution-day open or close",
            )

        gross = 0.0
        net = 0.0
        entry_price = None
        exit_price = None
        if position:
            entry_price = float(execution_row["open"])
            exit_price = float(execution_row["close"])
            gross = position * (exit_price - entry_price)
            net = gross - 2 * parameters["cost_points_per_side"]
            reason = "entered"
            trade_log.append(
                {
                    "signal_date": signal_date,
                    "execution_date": execution_date,
                    "entry_date": execution_date,
                    "exit_date": execution_date,
                    "contract": contract,
                    "held_contract": contract,
                    "direction": "long" if position > 0 else "short",
                    "transition": transition,
                    "regime_sequence": [str(tag["direction"]) for tag in tags],
                    "regime_volatility_sequence": [str(tag["volatility"]) for tag in tags],
                    "entry_price": entry_price,
                    "exit_price": exit_price,
                    "gross_pnl_points": gross,
                    "cost_points": 2 * parameters["cost_points_per_side"],
                    "net_pnl_points": net,
                    "holding_periods": 1,
                    "exit_reason": "day_close",
                    "winning": net > 0,
                    "end_of_day_position": 0,
                }
            )
        else:
            cash_reasons[reason] = cash_reasons.get(reason, 0) + 1

        normalization_price = float(entry_price or execution_front.get("open") or 1.0)
        normalized = net / normalization_price if normalization_price > 0 else 0.0
        returns.append(normalized)
        period_log.append(
            {
                "signal_date": signal_date,
                "execution_date": execution_date,
                "position": position,
                "end_of_day_position": 0,
                "held_contract": contract if position else None,
                "gross_pnl_points": gross,
                "cost_points": 2 * parameters["cost_points_per_side"] if position else 0.0,
                "net_pnl_points": net,
                "price_normalized_return": normalized,
                "round_trips": 1 if position else 0,
                "decision_reason": reason,
            }
        )

    mean_return = statistics.mean(returns)
    deviation = statistics.stdev(returns) if len(returns) > 1 else 0.0
    total_return = math.prod(1 + value for value in returns) - 1
    annualization = parameters["annualization_periods"]
    total_pnl = sum(float(item["net_pnl_points"]) for item in trade_log)
    return {
        "sample": {
            "start": period_log[0]["execution_date"],
            "end": period_log[-1]["execution_date"],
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
            "total_gross_pnl_points": sum(float(item["gross_pnl_points"]) for item in trade_log),
            "total_pnl_points": total_pnl,
            "total_pnl_twd_per_contract": total_pnl * parameters["point_value_twd"],
            "market_exposure_ratio": len(trade_log) / len(period_log),
            "cash_ratio": 1 - len(trade_log) / len(period_log),
            "round_trips": len(trade_log),
            "long_round_trips": sum(item["direction"] == "long" for item in trade_log),
            "short_round_trips": sum(item["direction"] == "short" for item in trade_log),
            "win_rate": sum(bool(item["winning"]) for item in trade_log) / len(trade_log) if trade_log else None,
            "turnover_sides": len(trade_log) * 2,
            "overnight_exposure_observations": 0,
            "end_of_day_open_position_observations": 0,
            "forbidden_regime_exposure_observations": 0,
        },
        "cash_reason_counts": cash_reasons,
        "regime_evidence": {
            "uses_only_three_prior_completed_regime_tags": True,
            "uses_execution_day_regime": False,
            "uncertain_regime_exposure_observations": 0,
            "forbidden_regime_exposure_observations": 0,
        },
        "period_log": period_log,
        "trade_log": trade_log,
        "round_trip_log": trade_log,
        "warnings": [
            "Research-only engine; unavailable to Agent Signal and trading paths",
            "Only three completed daily Regime tags may form the transition signal",
            "Contract change, uncertain Regime, or unsafe expiry results in cash",
        ],
    }
