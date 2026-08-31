"""No-PnL TXO implied/realized market-Regime research module."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
import math
import statistics
from typing import Any

from tools.backtest.lib.txo_atm_pair import select_atm_settlement_pair
from tools.backtest.lib.txo_open_interest_chain import select_monthly_option_contract


class ImpliedRealizedRegimeError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise ImpliedRealizedRegimeError(
            "implied_realized_regime_date_invalid",
            "Implied/realized Regime input contains an invalid date",
        ) from exc


def _third_wednesday(contract: str) -> date:
    if len(contract) != 6 or not contract.isdigit():
        raise ImpliedRealizedRegimeError(
            "implied_realized_regime_contract_invalid",
            "Option contract is not a valid YYYYMM monthly contract",
        )
    year, month = int(contract[:4]), int(contract[4:])
    if month < 1 or month > 12:
        raise ImpliedRealizedRegimeError(
            "implied_realized_regime_contract_invalid",
            "Option contract month is invalid",
        )
    first = date(year, month, 1)
    return first + timedelta(days=(2 - first.weekday()) % 7 + 14)


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def _validate_parameters(parameters: dict[str, Any]) -> dict[str, Any]:
    expected = {
        "option_expiry_calendar_days": {"minimum": 15, "maximum": 45},
        "maximum_absolute_atm_moneyness_error": 0.005,
        "minimum_option_open_interest_each_leg": 1,
        "realized_volatility_lookback_returns": 20,
        "realized_volatility_annualization_periods": 252,
        "tenor_scaling_calendar_basis_days": 365,
        "ratio_reference_observations": 252,
        "minimum_prior_ratio_observations": 126,
        "ratio_percentiles": {"low": 0.20, "high": 0.80},
        "percentile_method": "linear_interpolation",
        "maximum_outcome_calendar_gap_days": 4,
        "minimum_trading_days_to_expiry": 3,
    }
    if parameters != expected:
        raise ImpliedRealizedRegimeError(
            "implied_realized_regime_parameters_invalid",
            "Implied/realized Regime parameters do not match the frozen plan",
        )
    return expected


def _build_outcomes(
    *,
    series: list[dict[str, Any]],
    futures_curve: list[dict[str, Any]],
    option_rows: list[dict[str, Any]],
    parameters: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    recent_windows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    fixed = _validate_parameters(parameters)
    dates = [_day(row.get("date")) for row in series]
    if any(current <= previous for previous, current in zip(dates, dates[1:])):
        raise ImpliedRealizedRegimeError(
            "implied_realized_regime_series_order_invalid",
            "TX observations must be unique and increasing",
        )
    curve_by_date = {str(row.get("date")): row for row in futures_curve}
    if len(curve_by_date) != len(futures_curve):
        raise ImpliedRealizedRegimeError(
            "implied_realized_regime_futures_duplicate",
            "Futures curve contains duplicate dates",
        )
    option_by_day_contract: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    contracts_by_day: dict[str, set[str]] = defaultdict(set)
    for row in option_rows:
        day_text = str(row.get("date"))
        contract = str(row.get("contract_date"))
        option_by_day_contract[(day_text, contract)].append(row)
        contracts_by_day[day_text].add(contract)

    closes: list[float | None] = []
    for row in series:
        try:
            value = float(row["close"])
        except (KeyError, TypeError, ValueError, OverflowError):
            value = math.nan
        closes.append(value if math.isfinite(value) and value > 0 else None)
    daily_returns: list[float | None] = [None]
    for current, previous in zip(closes[1:], closes[:-1]):
        daily_returns.append(
            current / previous - 1.0
            if current is not None and previous is not None
            else None
        )
    realized_by_date: dict[str, float] = {}
    lookback = int(fixed["realized_volatility_lookback_returns"])
    annualization = int(fixed["realized_volatility_annualization_periods"])
    for index, trading_day in enumerate(dates):
        window = daily_returns[index - lookback + 1 : index + 1]
        if (
            index < lookback
            or len(window) != lookback
            or any(value is None for value in window)
        ):
            continue
        realized = statistics.stdev(float(value) for value in window) * math.sqrt(
            annualization
        )
        if math.isfinite(realized) and realized > 0:
            realized_by_date[trading_day.isoformat()] = realized

    minimum_days = int(fixed["option_expiry_calendar_days"]["minimum"])
    maximum_days = int(fixed["option_expiry_calendar_days"]["maximum"])
    maximum_error = float(fixed["maximum_absolute_atm_moneyness_error"])
    minimum_open_interest = float(fixed["minimum_option_open_interest_each_leg"])
    calendar_basis = int(fixed["tenor_scaling_calendar_basis_days"])
    ratio_history: list[float] = []
    states_by_date: dict[str, dict[str, Any]] = {}
    monthly_contract_observations = 0
    futures_reference_observations = 0
    paired_option_observations = 0
    realized_ready_observations = 0
    ratio_observations = 0
    ratio_reference_ready_observations = 0
    reference_count = int(fixed["ratio_reference_observations"])
    minimum_prior = int(fixed["minimum_prior_ratio_observations"])
    lower_fraction = float(fixed["ratio_percentiles"]["low"])
    upper_fraction = float(fixed["ratio_percentiles"]["high"])
    for observation in series:
        day_text = str(observation.get("date"))
        trading_day = _day(day_text)
        curve = curve_by_date.get(day_text)
        realized = realized_by_date.get(day_text)
        if curve is None or realized is None:
            continue
        realized_ready_observations += 1
        contract = select_monthly_option_contract(
            trading_day,
            contracts_by_day.get(day_text, set()),
            minimum_days,
            maximum_days,
        )
        if contract is None:
            continue
        monthly_contract_observations += 1
        settlements = curve.get("settlement_by_contract")
        curve_closes = curve.get("close_by_contract")
        futures_value = (
            settlements.get(contract) if isinstance(settlements, dict) else None
        )
        if futures_value is None and isinstance(curve_closes, dict):
            futures_value = curve_closes.get(contract)
        try:
            futures_price = float(futures_value)
        except (TypeError, ValueError, OverflowError):
            continue
        if not math.isfinite(futures_price) or futures_price <= 0:
            continue
        futures_reference_observations += 1
        try:
            pair = select_atm_settlement_pair(
                option_by_day_contract[(day_text, contract)],
                futures_price=futures_price,
                maximum_error=maximum_error,
                minimum_open_interest=minimum_open_interest,
            )
        except ValueError as exc:
            raise ImpliedRealizedRegimeError(
                "implied_realized_regime_pair_invalid",
                str(exc),
            ) from exc
        if pair is None:
            continue
        paired_option_observations += 1
        call, put = pair
        implied_move = (
            float(call["settlement_price"]) + float(put["settlement_price"])
        ) / futures_price
        days_to_expiry = (_third_wednesday(contract) - trading_day).days
        tenor_realized = realized * math.sqrt(days_to_expiry / calendar_basis)
        if (
            not math.isfinite(implied_move)
            or implied_move <= 0
            or not math.isfinite(tenor_realized)
            or tenor_realized <= 0
        ):
            continue
        ratio = implied_move / tenor_realized
        ratio_observations += 1
        prior = ratio_history[-reference_count:]
        if len(prior) >= minimum_prior:
            lower = _percentile(prior, lower_fraction)
            upper = _percentile(prior, upper_fraction)
            state = "high" if ratio >= upper else "low" if ratio <= lower else "middle"
            states_by_date[day_text] = {
                "state": state,
                "ratio": ratio,
                "option_contract": contract,
            }
            ratio_reference_ready_observations += 1
        ratio_history.append(ratio)

    windows = {
        str(item["name"]): (_day(item["start"]), _day(item["end"]))
        for item in recent_windows
    }
    outcomes: list[dict[str, Any]] = []
    contract_change_cash = 0
    calendar_gap_cash = 0
    expiry_cash = 0
    incomplete_outcome_cash = 0
    maximum_gap = int(fixed["maximum_outcome_calendar_gap_days"])
    minimum_expiry = int(fixed["minimum_trading_days_to_expiry"])
    for index, signal in enumerate(series[:-1]):
        signal_date = dates[index]
        state = states_by_date.get(signal_date.isoformat())
        if state is None or not evaluation_start <= signal_date <= evaluation_end:
            continue
        execution = series[index + 1]
        execution_date = dates[index + 1]
        if execution_date > evaluation_end or (execution_date - signal_date).days > maximum_gap:
            calendar_gap_cash += 1
            continue
        contract = str(signal.get("contract") or "")
        if not contract or contract != str(execution.get("contract") or ""):
            contract_change_cash += 1
            continue
        try:
            signal_expiry = int(signal["trading_days_to_last_trading_day"])
            execution_expiry = int(execution["trading_days_to_last_trading_day"])
            execution_open = float(execution["open"])
            execution_high = float(execution["high"])
            execution_low = float(execution["low"])
            execution_close = float(execution["close"])
        except (KeyError, TypeError, ValueError, OverflowError):
            incomplete_outcome_cash += 1
            continue
        if min(signal_expiry, execution_expiry) <= minimum_expiry:
            expiry_cash += 1
            continue
        if (
            not all(
                math.isfinite(value) and value > 0
                for value in (
                    execution_open,
                    execution_high,
                    execution_low,
                    execution_close,
                )
            )
            or execution_high <= execution_low
            or execution_high < max(execution_open, execution_close)
            or execution_low > min(execution_open, execution_close)
        ):
            incomplete_outcome_cash += 1
            continue
        outcome = {
            "signal_date": signal_date,
            "execution_date": execution_date,
            "state": state["state"],
            "directional_efficiency": abs(execution_close - execution_open)
            / (execution_high - execution_low),
            "normalized_range": (execution_high - execution_low) / execution_open,
            "windows": [
                name
                for name, (window_start, window_end) in windows.items()
                if window_start <= signal_date and execution_date <= window_end
            ],
        }
        outcomes.append(outcome)

    diagnostics = {
        "market_day_observations": len(series),
        "realized_ready_observations": realized_ready_observations,
        "monthly_contract_observations": monthly_contract_observations,
        "futures_reference_observations": futures_reference_observations,
        "paired_option_observations": paired_option_observations,
        "ratio_observations": ratio_observations,
        "ratio_reference_ready_observations": ratio_reference_ready_observations,
        "contract_change_cash_observations": contract_change_cash,
        "calendar_gap_cash_observations": calendar_gap_cash,
        "expiry_cash_observations": expiry_cash,
        "incomplete_outcome_cash_observations": incomplete_outcome_cash,
    }
    return outcomes, diagnostics


def evaluate_implied_realized_regime_coverage(
    *,
    series: list[dict[str, Any]],
    futures_curve: list[dict[str, Any]],
    option_rows: list[dict[str, Any]],
    parameters: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    recent_windows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Return only state and outcome counts; never expose outcome values."""

    outcomes, diagnostics = _build_outcomes(
        series=series,
        futures_curve=futures_curve,
        option_rows=option_rows,
        parameters=parameters,
        evaluation_start=evaluation_start,
        evaluation_end=evaluation_end,
        recent_windows=recent_windows,
    )
    state_counts = {
        state: sum(item["state"] == state for item in outcomes)
        for state in ("high", "middle", "low")
    }
    window_counts = {
        str(window["name"]): {
            state: sum(
                item["state"] == state and str(window["name"]) in item["windows"]
                for item in outcomes
            )
            for state in ("high", "middle", "low")
        }
        for window in recent_windows
    }
    return {
        **diagnostics,
        "ratio_ready_outcomes": len(outcomes),
        "state_outcome_counts": state_counts,
        "recent_window_state_outcome_counts": window_counts,
        "outcome_metrics_calculated": False,
        "strategy_performance_metrics_calculated": False,
        "strategy_signal_generated": False,
        "future_ratio_observations_used": 0,
        "post_outcome_observations_used": 0,
    }


def evaluate_implied_realized_regime_diagnostic(
    *,
    series: list[dict[str, Any]],
    futures_curve: list[dict[str, Any]],
    option_rows: list[dict[str, Any]],
    parameters: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    recent_windows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Return only frozen high-versus-low market-behavior diagnostics."""

    outcomes, _ = _build_outcomes(
        series=series,
        futures_curve=futures_curve,
        option_rows=option_rows,
        parameters=parameters,
        evaluation_start=evaluation_start,
        evaluation_end=evaluation_end,
        recent_windows=recent_windows,
    )

    def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
        by_state = {
            state: [item for item in rows if item["state"] == state]
            for state in ("high", "low")
        }
        high_eff = [float(item["directional_efficiency"]) for item in by_state["high"]]
        low_eff = [float(item["directional_efficiency"]) for item in by_state["low"]]
        high_range = [float(item["normalized_range"]) for item in by_state["high"]]
        low_range = [float(item["normalized_range"]) for item in by_state["low"]]
        if not high_eff or not low_eff or not high_range or not low_range:
            raise ImpliedRealizedRegimeError(
                "implied_realized_regime_diagnostic_sample_missing",
                "High and low states are both required for diagnostic",
            )
        high_efficiency = statistics.median(high_eff)
        low_efficiency = statistics.median(low_eff)
        high_normalized_range = statistics.median(high_range)
        low_normalized_range = statistics.median(low_range)
        return {
            "high_count": len(high_eff),
            "low_count": len(low_eff),
            "high_median_directional_efficiency": high_efficiency,
            "low_median_directional_efficiency": low_efficiency,
            "high_minus_low_directional_efficiency": high_efficiency - low_efficiency,
            "high_median_normalized_range": high_normalized_range,
            "low_median_normalized_range": low_normalized_range,
            "high_divided_by_low_normalized_range": (
                high_normalized_range / low_normalized_range
                if low_normalized_range > 0
                else None
            ),
        }

    overall = summarize(outcomes)
    windows = {
        str(window["name"]): summarize(
            [item for item in outcomes if str(window["name"]) in item["windows"]]
        )
        for window in recent_windows
    }
    failed_gates = []
    if overall["high_minus_low_directional_efficiency"] < 0.05:
        failed_gates.append("minimum_overall_directional_efficiency_difference")
    if any(
        item["high_minus_low_directional_efficiency"] <= 0
        for item in windows.values()
    ):
        failed_gates.append("positive_directional_efficiency_difference_each_window")
    if (
        overall["high_divided_by_low_normalized_range"] is None
        or overall["high_divided_by_low_normalized_range"] < 1.10
    ):
        failed_gates.append("minimum_overall_normalized_range_ratio")
    if any(
        item["high_median_normalized_range"]
        <= item["low_median_normalized_range"]
        for item in windows.values()
    ):
        failed_gates.append("positive_normalized_range_difference_each_window")
    return {
        "overall": overall,
        "recent_windows": windows,
        "decision": "diagnostic_supported" if not failed_gates else "diagnostic_rejected",
        "failed_gates": failed_gates,
        "strategy_performance_metrics_calculated": False,
        "strategy_signal_generated": False,
        "future_ratio_observations_used": 0,
        "post_outcome_observations_used": 0,
    }
