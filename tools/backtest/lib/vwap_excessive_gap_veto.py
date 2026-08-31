"""Coverage-only Bull opening-VWAP evaluator with an excessive-gap veto."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
import math
from typing import Any

from tools.backtest.lib.opening_vwap_observation import (
    BullOpeningVwapObservation,
    evaluate_bull_opening_vwap_observation,
)


class VwapExcessiveGapVetoError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise VwapExcessiveGapVetoError(
            "vwap_excessive_gap_veto_date_invalid",
            "VWAP excessive-gap veto input contains an invalid date",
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


def _validate_parameters(parameters: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    expected_base = {
        "specialist": "bull_long",
        "observation_start_timestamp": "08:46",
        "observation_end_timestamp": "09:15",
        "required_complete_bars": 30,
        "bar_price_formula": "typical_price_hlc3",
        "weighting_field": "volume",
        "comparison": "close_strictly_above_vwap",
        "entry_timestamp": "09:16",
        "exit_timestamp": "13:45",
    }
    expected_gap = {
        "current_open_source": "completed_08_46_bar_open",
        "prior_close_source": "previous_complete_day_same_front_contract_close",
        "maximum_previous_to_execution_calendar_gap_days": 4,
        "require_same_daily_front_contract": True,
        "gap_formula": "current_0846_open_divided_by_prior_same_contract_close_minus_one",
        "history_value": "absolute_gap_return",
        "history_excludes_current_day": True,
        "reference_observations": 252,
        "minimum_prior_observations": 126,
        "upper_percentile": 0.80,
        "percentile_method": "linear_interpolation",
        "veto_comparison": "signed_gap_strictly_greater_than_prior_absolute_gap_threshold",
        "negative_zero_or_non_excessive_gap_result": "retain_base_long",
        "missing_ambiguous_or_contract_change_result": "cash",
    }
    base_parameters = parameters.get("base_signal")
    gap_parameters = parameters.get("gap_veto")
    if base_parameters != expected_base or gap_parameters != expected_gap:
        raise VwapExcessiveGapVetoError(
            "vwap_excessive_gap_veto_parameters_invalid",
            "VWAP excessive-gap veto parameters do not match the frozen rule",
        )
    return expected_base, expected_gap


def evaluate_vwap_excessive_gap_veto_coverage(
    *,
    series: list[dict[str, Any]],
    regime_tags: list[dict[str, Any]],
    minute_days: list[dict[str, Any]],
    parameters: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    recent_windows: list[dict[str, Any]],
    minimum_recent_window_events: dict[str, int],
) -> dict[str, Any]:
    """Count retained Bull longs and excessive positive gaps without returns.

    ``regime_tags`` must already be aligned to each execution date using the
    prior-completed-day Regime contract. Every gap threshold excludes its
    current observation.
    """

    _, gap_parameters = _validate_parameters(parameters)
    if len(series) != len(regime_tags):
        raise VwapExcessiveGapVetoError(
            "vwap_excessive_gap_veto_regime_alignment_invalid",
            "VWAP excessive-gap veto Regime tags do not align with TX observations",
        )
    dates = [_day(observation.get("date")) for observation in series]
    if any(current <= previous for previous, current in zip(dates, dates[1:])):
        raise VwapExcessiveGapVetoError(
            "vwap_excessive_gap_veto_series_order_invalid",
            "VWAP excessive-gap veto TX observations must be unique and increasing",
        )
    minute_by_date = {str(item.get("date")): item for item in minute_days}
    if len(minute_by_date) != len(minute_days):
        raise VwapExcessiveGapVetoError(
            "vwap_excessive_gap_veto_minute_duplicate",
            "VWAP excessive-gap veto minute input contains duplicate dates",
        )
    windows = {
        str(item["name"]): (_day(item["start"]), _day(item["end"]))
        for item in recent_windows
    }
    retained_by_window = {name: 0 for name in windows}
    vetoed_by_window = {name: 0 for name in windows}

    opening_by_date: dict[str, BullOpeningVwapObservation] = {}
    complete_minute_days = 0
    for trading_day in dates:
        observation = evaluate_bull_opening_vwap_observation(
            trading_day,
            minute_by_date.get(trading_day.isoformat()),
        )
        opening_by_date[trading_day.isoformat()] = observation
        complete_minute_days += int(observation.reason != "incomplete_minute_day")

    reference_count = int(gap_parameters["reference_observations"])
    minimum_prior = int(gap_parameters["minimum_prior_observations"])
    maximum_calendar_gap = int(
        gap_parameters["maximum_previous_to_execution_calendar_gap_days"]
    )
    upper_percentile = float(gap_parameters["upper_percentile"])
    prior_absolute_gaps: list[float] = []
    threshold_ready_by_date: dict[str, dict[str, float]] = {}
    gap_failure_by_date: dict[str, str] = {}
    valid_gap_observations = 0
    threshold_ready_observations = 0
    contract_change_observations = 0
    calendar_gap_observations = 0
    missing_price_observations = 0
    for index in range(1, len(series)):
        previous = series[index - 1]
        execution = series[index]
        execution_date = dates[index]
        previous_date = dates[index - 1]
        opening = opening_by_date[execution_date.isoformat()]
        if opening.first_open is None:
            gap_failure_by_date[execution_date.isoformat()] = "missing_opening_observation"
            missing_price_observations += 1
            continue
        previous_contract = str(previous.get("contract") or "")
        execution_contract = str(execution.get("contract") or "")
        if not previous_contract or previous_contract != execution_contract:
            gap_failure_by_date[execution_date.isoformat()] = "contract_change"
            contract_change_observations += 1
            continue
        calendar_gap = (execution_date - previous_date).days
        if calendar_gap <= 0 or calendar_gap > maximum_calendar_gap:
            gap_failure_by_date[execution_date.isoformat()] = "calendar_gap"
            calendar_gap_observations += 1
            continue
        try:
            prior_close = float(previous["close"])
            first_open = float(opening.first_open)
        except (KeyError, TypeError, ValueError, OverflowError):
            gap_failure_by_date[execution_date.isoformat()] = "missing_gap_price"
            missing_price_observations += 1
            continue
        if (
            not math.isfinite(prior_close)
            or not math.isfinite(first_open)
            or prior_close <= 0
            or first_open <= 0
        ):
            gap_failure_by_date[execution_date.isoformat()] = "missing_gap_price"
            missing_price_observations += 1
            continue
        signed_gap = first_open / prior_close - 1.0
        valid_gap_observations += 1
        prior_window = prior_absolute_gaps[-reference_count:]
        if len(prior_window) >= minimum_prior:
            threshold_ready_by_date[execution_date.isoformat()] = {
                "signed_gap": signed_gap,
                "threshold": _percentile(prior_window, upper_percentile),
            }
            threshold_ready_observations += 1
        else:
            gap_failure_by_date[execution_date.isoformat()] = "minimum_history_not_ready"
        prior_absolute_gaps.append(abs(signed_gap))

    raw_base_opportunities = 0
    threshold_ready_opportunities = 0
    retained_events = 0
    vetoed_events = 0
    minimum_history_cash = 0
    contract_or_calendar_cash = 0
    missing_gap_cash = 0
    incomplete_minute_cash = 0
    zero_volume_cash = 0
    below_vwap_cash = 0
    forbidden_regime_cash = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)
    for index in range(1, len(series)):
        execution_date = dates[index]
        if not evaluation_start <= execution_date <= evaluation_end:
            continue
        opening = opening_by_date[execution_date.isoformat()]
        if opening.reason == "incomplete_minute_day":
            incomplete_minute_cash += 1
            continue
        if opening.reason == "zero_or_invalid_opening_volume":
            zero_volume_cash += 1
            continue
        if not opening.accepted:
            below_vwap_cash += 1
            continue
        regime = regime_tags[index]
        if (
            regime.get("direction") != "Bull"
            or regime.get("volatility") not in {"Low", "Normal", "High"}
        ):
            forbidden_regime_cash += 1
            continue
        raw_base_opportunities += 1
        gap_evidence = threshold_ready_by_date.get(execution_date.isoformat())
        if gap_evidence is None:
            reason = gap_failure_by_date.get(execution_date.isoformat())
            if reason == "minimum_history_not_ready":
                minimum_history_cash += 1
            elif reason in {"contract_change", "calendar_gap"}:
                contract_or_calendar_cash += 1
            else:
                missing_gap_cash += 1
            continue
        threshold_ready_opportunities += 1
        is_veto = gap_evidence["signed_gap"] > gap_evidence["threshold"]
        if is_veto:
            vetoed_events += 1
        else:
            retained_events += 1
            applicable_by_regime[f"Bull|{regime['volatility']}"] += 1
        for name, (window_start, window_end) in windows.items():
            if window_start <= execution_date <= window_end:
                if is_veto:
                    vetoed_by_window[name] += 1
                else:
                    retained_by_window[name] += 1

    return {
        "eligible_regime_observations": retained_events,
        "eligible_long_events": retained_events,
        "eligible_short_events": 0,
        "recent_window_event_counts": retained_by_window,
        "recent_window_veto_counts": vetoed_by_window,
        "minimum_recent_window_events": dict(minimum_recent_window_events),
        "raw_bull_vwap_opportunities": raw_base_opportunities,
        "threshold_ready_opportunities": threshold_ready_opportunities,
        "vetoed_conflict_events": vetoed_events,
        "minimum_history_not_ready_cash_observations": minimum_history_cash,
        "contract_or_calendar_gap_cash_observations": contract_or_calendar_cash,
        "missing_gap_cash_observations": missing_gap_cash,
        "complete_txfr1_minute_days": complete_minute_days,
        "valid_gap_observations": valid_gap_observations,
        "threshold_ready_gap_observations": threshold_ready_observations,
        "contract_change_gap_observations": contract_change_observations,
        "calendar_gap_observations": calendar_gap_observations,
        "missing_gap_price_observations": missing_price_observations,
        "incomplete_minute_day_cash_observations": incomplete_minute_cash,
        "zero_or_invalid_opening_volume_cash_observations": zero_volume_cash,
        "close_not_above_vwap_cash_observations": below_vwap_cash,
        "forbidden_regime_cash_observations": forbidden_regime_cash,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
        "future_gap_observations_used": 0,
        "performance_metrics_calculated": False,
        "signal_generated": False,
    }
