"""Coverage-only evaluator for a Bull opening-VWAP long with a prior-day OI veto."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
import math
from typing import Any
from zoneinfo import ZoneInfo

from tools.backtest.lib.txo_open_interest_chain import (
    TxoOpenInterestChainError,
    build_paired_open_interest_chain,
    select_monthly_option_contract,
)


TAIPEI = ZoneInfo("Asia/Taipei")


class VwapOiCenterVetoError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise VwapOiCenterVetoError(
            "vwap_oi_center_veto_date_invalid",
            "VWAP OI-center veto input contains an invalid date",
        ) from exc


def _complete_minute_bars(
    trading_day: date,
    minute_day: dict[str, Any] | None,
) -> list[dict[str, Any]] | None:
    if (
        not isinstance(minute_day, dict)
        or minute_day.get("contract") != "TXFR1"
        or not isinstance(minute_day.get("bars"), list)
        or len(minute_day["bars"]) != 300
    ):
        return None
    expected_start = datetime.combine(
        trading_day,
        datetime.min.time(),
        tzinfo=TAIPEI,
    ).replace(hour=8, minute=46)
    bars: list[dict[str, Any]] = []
    for index, raw in enumerate(minute_day["bars"]):
        if not isinstance(raw, dict):
            return None
        try:
            timestamp = datetime.fromisoformat(str(raw.get("timestamp")))
            bar_open, high, low, close, volume = (
                float(raw[field])
                for field in ("open", "high", "low", "close", "volume")
            )
        except (KeyError, TypeError, ValueError, OverflowError):
            return None
        prices = (bar_open, high, low, close)
        if (
            timestamp != expected_start + timedelta(minutes=index)
            or not all(math.isfinite(value) and value > 0 for value in prices)
            or not math.isfinite(volume)
            or volume < 0
            or high < max(bar_open, close)
            or low > min(bar_open, close)
            or low > high
        ):
            return None
        bars.append(raw)
    return bars


def _is_bull_opening_vwap_acceptance(
    trading_day: date,
    minute_day: dict[str, Any] | None,
) -> tuple[bool, str]:
    bars = _complete_minute_bars(trading_day, minute_day)
    if bars is None:
        return False, "incomplete_minute_day"
    opening_bars = bars[:30]
    total_volume = sum(float(bar["volume"]) for bar in opening_bars)
    if not math.isfinite(total_volume) or total_volume <= 0:
        return False, "zero_or_invalid_opening_volume"
    weighted_sum = sum(
        (
            (float(bar["high"]) + float(bar["low"]) + float(bar["close"]))
            / 3.0
        )
        * float(bar["volume"])
        for bar in opening_bars
    )
    opening_vwap = weighted_sum / total_volume
    signal_close = float(opening_bars[-1]["close"])
    if not math.isfinite(opening_vwap) or not signal_close > opening_vwap:
        return False, "close_not_strictly_above_opening_vwap"
    return True, "bull_opening_vwap_acceptance"


def _build_center_migrations(
    *,
    series: list[dict[str, Any]],
    futures_curve: list[dict[str, Any]],
    option_rows: list[dict[str, Any]],
    oi_parameters: dict[str, Any],
) -> tuple[dict[str, dict[str, Any]], dict[str, int]]:
    curve_by_date = {str(row.get("date")): row for row in futures_curve}
    if len(curve_by_date) != len(futures_curve):
        raise VwapOiCenterVetoError(
            "vwap_oi_center_veto_futures_duplicate",
            "VWAP OI-center veto futures curve contains duplicate dates",
        )
    option_by_day_contract: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    contracts_by_day: dict[str, set[str]] = defaultdict(set)
    for row in option_rows:
        day_text = str(row.get("date"))
        contract = str(row.get("contract_date"))
        option_by_day_contract[(day_text, contract)].append(row)
        contracts_by_day[day_text].add(contract)

    minimum_days = int(oi_parameters["expiry_calendar_days"]["minimum"])
    maximum_days = int(oi_parameters["expiry_calendar_days"]["maximum"])
    minimum_strikes = int(oi_parameters["minimum_distinct_paired_strikes"])
    maximum_center_gap = int(
        oi_parameters["maximum_center_observation_calendar_gap_days"]
    )
    if (
        minimum_days < 1
        or maximum_days < minimum_days
        or minimum_strikes < 1
        or maximum_center_gap < 1
    ):
        raise VwapOiCenterVetoError(
            "vwap_oi_center_veto_parameters_invalid",
            "VWAP OI-center veto parameters are invalid",
        )

    chain_by_date: dict[str, dict[str, Any]] = {}
    diagnostics = {
        "monthly_contract_observations": 0,
        "futures_reference_observations": 0,
        "chain_ready_observations": 0,
        "same_contract_migration_ready_observations": 0,
    }
    for observation in series:
        day_text = str(observation.get("date"))
        trading_day = _day(day_text)
        curve = curve_by_date.get(day_text)
        if curve is None:
            continue
        option_contract = select_monthly_option_contract(
            trading_day,
            contracts_by_day.get(day_text, set()),
            minimum_days,
            maximum_days,
        )
        if option_contract is None:
            continue
        diagnostics["monthly_contract_observations"] += 1
        settlements = curve.get("settlement_by_contract")
        closes = curve.get("close_by_contract")
        futures_value = (
            settlements.get(option_contract)
            if isinstance(settlements, dict)
            else None
        )
        if futures_value is None and isinstance(closes, dict):
            futures_value = closes.get(option_contract)
        try:
            futures_price = float(futures_value)
        except (TypeError, ValueError, OverflowError):
            continue
        if not math.isfinite(futures_price) or futures_price <= 0:
            continue
        diagnostics["futures_reference_observations"] += 1
        try:
            chain = build_paired_open_interest_chain(
                option_by_day_contract[(day_text, option_contract)],
                minimum_distinct_strikes=minimum_strikes,
            )
        except TxoOpenInterestChainError as exc:
            raise VwapOiCenterVetoError(
                "vwap_oi_center_veto_chain_invalid",
                str(exc),
            ) from exc
        if chain is None:
            continue
        diagnostics["chain_ready_observations"] += 1
        chain_by_date[day_text] = {
            "date": trading_day,
            "option_contract": option_contract,
            "tx_contract": str(observation.get("contract") or ""),
            "futures_price": futures_price,
            "weighted_center": chain.weighted_center,
        }

    migrations: dict[str, dict[str, Any]] = {}
    previous_chain: dict[str, Any] | None = None
    for observation in series:
        day_text = str(observation.get("date"))
        current_chain = chain_by_date.get(day_text)
        if current_chain is None:
            continue
        if previous_chain is not None:
            gap = (current_chain["date"] - previous_chain["date"]).days
            if (
                current_chain["option_contract"]
                == previous_chain["option_contract"]
                and 0 < gap <= maximum_center_gap
            ):
                diagnostics["same_contract_migration_ready_observations"] += 1
                migrations[day_text] = {
                    **current_chain,
                    "previous_date": previous_chain["date"],
                    "migration": (
                        current_chain["weighted_center"]
                        - previous_chain["weighted_center"]
                    )
                    / current_chain["futures_price"],
                }
        previous_chain = current_chain
    return migrations, diagnostics


def evaluate_vwap_oi_center_veto_coverage(
    *,
    series: list[dict[str, Any]],
    regime_tags: list[dict[str, Any]],
    minute_days: list[dict[str, Any]],
    futures_curve: list[dict[str, Any]],
    option_rows: list[dict[str, Any]],
    parameters: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    recent_windows: list[dict[str, Any]],
    minimum_recent_window_events: dict[str, int],
) -> dict[str, Any]:
    """Count retained Bull longs and downward OI conflicts without returns.

    ``regime_tags`` must already be aligned to each execution date using the
    prior-completed-day regime contract. The module owns every remaining
    source-day, execution-day, option-contract, and minute-bar join.
    """

    if len(series) != len(regime_tags):
        raise VwapOiCenterVetoError(
            "vwap_oi_center_veto_regime_alignment_invalid",
            "VWAP OI-center veto Regime tags do not align with TX observations",
        )
    dates = [_day(observation.get("date")) for observation in series]
    if any(current <= previous for previous, current in zip(dates, dates[1:])):
        raise VwapOiCenterVetoError(
            "vwap_oi_center_veto_series_order_invalid",
            "VWAP OI-center veto TX observations must be unique and increasing",
        )
    minute_by_date = {str(item.get("date")): item for item in minute_days}
    if len(minute_by_date) != len(minute_days):
        raise VwapOiCenterVetoError(
            "vwap_oi_center_veto_minute_duplicate",
            "VWAP OI-center veto minute input contains duplicate dates",
        )
    base_parameters = parameters.get("base_signal")
    oi_parameters = parameters.get("oi_veto")
    if not isinstance(base_parameters, dict) or not isinstance(oi_parameters, dict):
        raise VwapOiCenterVetoError(
            "vwap_oi_center_veto_parameters_invalid",
            "VWAP OI-center veto requires frozen base and veto parameters",
        )
    if base_parameters != {
        "specialist": "bull_long",
        "observation_start_timestamp": "08:46",
        "observation_end_timestamp": "09:15",
        "required_complete_bars": 30,
        "bar_price_formula": "typical_price_hlc3",
        "weighting_field": "volume",
        "comparison": "close_strictly_above_vwap",
        "entry_timestamp": "09:16",
        "exit_timestamp": "13:45",
    }:
        raise VwapOiCenterVetoError(
            "vwap_oi_center_veto_parameters_invalid",
            "VWAP OI-center veto base parameters do not match the frozen rule",
        )
    if oi_parameters != {
        "source_day": "prior_complete_day",
        "option_session": "position",
        "monthly_contract_only": True,
        "expiry_calendar_days": {"minimum": 5, "maximum": 20},
        "require_call_and_put_same_strike": True,
        "minimum_distinct_paired_strikes": 10,
        "combined_open_interest_formula": "call_open_interest_plus_put_open_interest",
        "weighted_center_formula": "sum_strike_times_combined_oi_divided_by_sum_combined_oi",
        "center_comparison": "consecutive_complete_same_option_contract",
        "maximum_center_observation_calendar_gap_days": 4,
        "minimum_trading_days_to_expiry": 3,
        "maximum_execution_calendar_gap_days": 4,
        "normalization": "current_center_minus_previous_center_divided_by_current_tx_settlement",
        "veto_when_migration_at_or_below": -0.0025,
        "valid_non_veto_migration_result": "retain_base_long",
        "missing_or_ambiguous_observation_result": "cash",
    }:
        raise VwapOiCenterVetoError(
            "vwap_oi_center_veto_parameters_invalid",
            "VWAP OI-center veto parameters do not match the frozen rule",
        )
    maximum_execution_gap = int(
        oi_parameters["maximum_execution_calendar_gap_days"]
    )
    minimum_expiry_days = int(oi_parameters["minimum_trading_days_to_expiry"])
    veto_threshold = float(oi_parameters["veto_when_migration_at_or_below"])
    if (
        maximum_execution_gap < 1
        or minimum_expiry_days < 1
        or not -1 < veto_threshold < 0
    ):
        raise VwapOiCenterVetoError(
            "vwap_oi_center_veto_parameters_invalid",
            "VWAP OI-center veto execution or threshold parameters are invalid",
        )
    windows = {
        str(item["name"]): (_day(item["start"]), _day(item["end"]))
        for item in recent_windows
    }
    retained_by_window = {name: 0 for name in windows}
    vetoed_by_window = {name: 0 for name in windows}
    migrations, chain_diagnostics = _build_center_migrations(
        series=series,
        futures_curve=futures_curve,
        option_rows=option_rows,
        oi_parameters=oi_parameters,
    )

    raw_base_opportunities = 0
    valid_filter_opportunities = 0
    retained_events = 0
    vetoed_events = 0
    missing_filter_cash = 0
    contract_mismatch_cash = 0
    calendar_gap_cash = 0
    expiry_cash = 0
    incomplete_minute_cash = 0
    zero_volume_cash = 0
    below_vwap_cash = 0
    forbidden_regime_cash = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)

    for index in range(1, len(series)):
        execution = series[index]
        execution_date = dates[index]
        if not evaluation_start <= execution_date <= evaluation_end:
            continue
        accepted, base_reason = _is_bull_opening_vwap_acceptance(
            execution_date,
            minute_by_date.get(execution_date.isoformat()),
        )
        if base_reason == "incomplete_minute_day":
            incomplete_minute_cash += 1
            continue
        if base_reason == "zero_or_invalid_opening_volume":
            zero_volume_cash += 1
            continue
        if not accepted:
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

        source = series[index - 1]
        source_date = dates[index - 1]
        migration = migrations.get(source_date.isoformat())
        if migration is None or source_date < evaluation_start:
            missing_filter_cash += 1
            continue
        execution_gap = (execution_date - source_date).days
        if execution_gap <= 0 or execution_gap > maximum_execution_gap:
            calendar_gap_cash += 1
            continue
        source_contract = str(source.get("contract") or "")
        execution_contract = str(execution.get("contract") or "")
        if (
            not source_contract
            or migration["option_contract"] != source_contract
            or migration["tx_contract"] != source_contract
            or execution_contract != source_contract
        ):
            contract_mismatch_cash += 1
            continue
        try:
            source_expiry = int(source["trading_days_to_last_trading_day"])
            execution_expiry = int(execution["trading_days_to_last_trading_day"])
        except (KeyError, TypeError, ValueError, OverflowError):
            expiry_cash += 1
            continue
        if min(source_expiry, execution_expiry) <= minimum_expiry_days:
            expiry_cash += 1
            continue

        valid_filter_opportunities += 1
        is_veto = float(migration["migration"]) <= veto_threshold
        if is_veto:
            vetoed_events += 1
        else:
            retained_events += 1
            applicable_by_regime[
                f"Bull|{regime['volatility']}"
            ] += 1
        for name, (window_start, window_end) in windows.items():
            if window_start <= source_date < execution_date <= window_end:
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
        "valid_oi_filter_opportunities": valid_filter_opportunities,
        "vetoed_conflict_events": vetoed_events,
        "missing_or_invalid_oi_filter_cash_observations": missing_filter_cash,
        "contract_mismatch_cash_observations": contract_mismatch_cash,
        "calendar_gap_cash_observations": calendar_gap_cash,
        "expiry_cash_observations": expiry_cash,
        "incomplete_minute_day_cash_observations": incomplete_minute_cash,
        "zero_or_invalid_opening_volume_cash_observations": zero_volume_cash,
        "close_not_above_vwap_cash_observations": below_vwap_cash,
        "forbidden_regime_cash_observations": forbidden_regime_cash,
        **chain_diagnostics,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
        "future_option_observations_used": 0,
        "performance_metrics_calculated": False,
        "signal_generated": False,
    }
