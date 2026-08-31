"""Coverage-only evaluator for dynamic TXO open-interest center migration."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
import math
from typing import Any

from tools.backtest.lib.txo_open_interest_chain import (
    TxoOpenInterestChainError,
    build_paired_open_interest_chain,
    select_monthly_option_contract,
)


class TxoOiCenterMigrationError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise TxoOiCenterMigrationError(
            "txo_oi_center_migration_date_invalid", "OI-center input date is invalid"
        ) from exc


def evaluate_txo_oi_center_migration_coverage(
    *,
    series: list[dict[str, Any]],
    regime_tags: list[dict[str, Any]],
    futures_curve: list[dict[str, Any]],
    option_rows: list[dict[str, Any]],
    parameters: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    recent_windows: list[dict[str, Any]],
    minimum_recent_window_events: dict[str, int],
) -> dict[str, Any]:
    """Count executable Bull-up and Bear-down center migrations without returns."""

    if len(series) != len(regime_tags):
        raise TxoOiCenterMigrationError(
            "txo_oi_center_migration_regime_alignment_invalid",
            "OI-center Regime tags do not align with TX observations",
        )
    curve_by_date = {str(row.get("date")): row for row in futures_curve}
    if len(curve_by_date) != len(futures_curve):
        raise TxoOiCenterMigrationError(
            "txo_oi_center_migration_futures_duplicate",
            "OI-center futures curve contains duplicate dates",
        )
    option_by_day_contract: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    contracts_by_day: dict[str, set[str]] = defaultdict(set)
    for row in option_rows:
        day_text = str(row.get("date"))
        contract = str(row.get("contract_date"))
        option_by_day_contract[(day_text, contract)].append(row)
        contracts_by_day[day_text].add(contract)

    minimum_days = int(parameters["expiry_calendar_days"]["minimum"])
    maximum_days = int(parameters["expiry_calendar_days"]["maximum"])
    minimum_strikes = int(parameters["minimum_distinct_paired_strikes"])
    migration_threshold = float(parameters["minimum_absolute_migration_fraction"])
    maximum_center_gap = int(parameters["maximum_center_observation_calendar_gap_days"])
    minimum_tx_expiry = int(parameters["minimum_trading_days_to_expiry"])
    maximum_execution_gap = int(parameters["maximum_execution_calendar_gap_days"])
    if (
        minimum_days < 1
        or maximum_days < minimum_days
        or minimum_strikes < 1
        or not 0 < migration_threshold < 1
        or maximum_center_gap < 1
        or minimum_tx_expiry < 1
        or maximum_execution_gap < 1
    ):
        raise TxoOiCenterMigrationError(
            "txo_oi_center_migration_parameters_invalid", "OI-center parameters are invalid"
        )
    windows = {
        str(item["name"]): (_day(item["start"]), _day(item["end"]))
        for item in recent_windows
    }
    window_counts = {name: 0 for name in windows}

    chain_by_date: dict[str, dict[str, Any]] = {}
    monthly_contract_observations = 0
    futures_reference_observations = 0
    chain_ready_observations = 0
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
        monthly_contract_observations += 1
        settlements = curve.get("settlement_by_contract")
        closes = curve.get("close_by_contract")
        futures_value = settlements.get(option_contract) if isinstance(settlements, dict) else None
        if futures_value is None and isinstance(closes, dict):
            futures_value = closes.get(option_contract)
        try:
            futures_price = float(futures_value)
        except (TypeError, ValueError, OverflowError):
            continue
        if not math.isfinite(futures_price) or futures_price <= 0:
            continue
        futures_reference_observations += 1
        try:
            chain = build_paired_open_interest_chain(
                option_by_day_contract[(day_text, option_contract)],
                minimum_distinct_strikes=minimum_strikes,
            )
        except TxoOpenInterestChainError as exc:
            raise TxoOiCenterMigrationError(
                "txo_oi_center_migration_chain_invalid", str(exc)
            ) from exc
        if chain is None:
            continue
        chain_ready_observations += 1
        chain_by_date[day_text] = {
            "date": trading_day,
            "option_contract": option_contract,
            "tx_contract": str(observation.get("contract") or ""),
            "futures_price": futures_price,
            "weighted_center": chain.weighted_center,
        }

    long_events = 0
    short_events = 0
    same_contract_migration_ready = 0
    below_threshold = 0
    regime_mismatch_cash = 0
    option_tx_contract_mismatch_cash = 0
    contract_change_cash = 0
    calendar_gap_cash = 0
    expiry_cash = 0
    incomplete_execution_cash = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)
    previous_chain: dict[str, Any] | None = None
    for index, (signal, regime) in enumerate(zip(series[:-1], regime_tags[:-1])):
        signal_date = _day(signal.get("date"))
        day_text = signal_date.isoformat()
        current_chain = chain_by_date.get(day_text)
        if current_chain is None:
            continue
        migration_direction: str | None = None
        if previous_chain is not None:
            gap = (signal_date - previous_chain["date"]).days
            if (
                current_chain["option_contract"] == previous_chain["option_contract"]
                and 0 < gap <= maximum_center_gap
            ):
                same_contract_migration_ready += 1
                migration = (
                    current_chain["weighted_center"] - previous_chain["weighted_center"]
                ) / current_chain["futures_price"]
                if abs(migration) < migration_threshold:
                    below_threshold += 1
                elif migration > 0:
                    migration_direction = "up"
                else:
                    migration_direction = "down"
        previous_chain = current_chain
        if migration_direction is None or not evaluation_start <= signal_date <= evaluation_end:
            continue
        direction = None
        if regime.get("direction") == "Bull" and migration_direction == "up":
            direction = "long"
        elif regime.get("direction") == "Bear" and migration_direction == "down":
            direction = "short"
        else:
            regime_mismatch_cash += 1
            continue
        if current_chain["option_contract"] != current_chain["tx_contract"]:
            option_tx_contract_mismatch_cash += 1
            continue
        execution = series[index + 1]
        execution_date = _day(execution.get("date"))
        if execution_date > evaluation_end or (execution_date - signal_date).days > maximum_execution_gap:
            calendar_gap_cash += 1
            continue
        if current_chain["tx_contract"] != str(execution.get("contract") or ""):
            contract_change_cash += 1
            continue
        if any(
            item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"]) <= minimum_tx_expiry
            for item in (signal, execution)
        ):
            expiry_cash += 1
            continue
        try:
            execution_open = float(execution["open"])
            execution_close = float(execution["close"])
        except (KeyError, TypeError, ValueError, OverflowError):
            incomplete_execution_cash += 1
            continue
        if not all(
            math.isfinite(value) and value > 0
            for value in (execution_open, execution_close)
        ):
            incomplete_execution_cash += 1
            continue
        long_events += int(direction == "long")
        short_events += int(direction == "short")
        applicable_by_regime[f"{regime['direction']}|{regime['volatility']}"] += 1
        for name, (window_start, window_end) in windows.items():
            if window_start <= signal_date and execution_date <= window_end:
                window_counts[name] += 1

    return {
        "eligible_regime_observations": long_events + short_events,
        "eligible_long_events": long_events,
        "eligible_short_events": short_events,
        "recent_window_event_counts": window_counts,
        "minimum_recent_window_events": dict(minimum_recent_window_events),
        "monthly_contract_observations": monthly_contract_observations,
        "futures_reference_observations": futures_reference_observations,
        "chain_ready_observations": chain_ready_observations,
        "same_contract_migration_ready_observations": same_contract_migration_ready,
        "below_threshold_observations": below_threshold,
        "regime_mismatch_cash_observations": regime_mismatch_cash,
        "option_tx_contract_mismatch_cash_observations": option_tx_contract_mismatch_cash,
        "contract_change_cash_observations": contract_change_cash,
        "calendar_gap_cash_observations": calendar_gap_cash,
        "expiry_cash_observations": expiry_cash,
        "incomplete_execution_cash_observations": incomplete_execution_cash,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
        "future_option_observations_used": 0,
        "performance_metrics_calculated": False,
        "signal_generated": False,
    }
