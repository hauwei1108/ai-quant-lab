"""Coverage-only evaluator for monthly TXO open-interest strike magnetism."""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, timedelta
from typing import Any


class TxoOiStrikeMagnetError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise TxoOiStrikeMagnetError(
            "txo_oi_strike_magnet_date_invalid",
            "TXO OI strike-magnet input contains an invalid date",
        ) from exc


def _third_wednesday(year: int, month: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(2 - first.weekday()) % 7 + 14)


def _monthly_contract_for_day(
    trading_day: date,
    contracts: set[str],
    minimum_days: int,
    maximum_days: int,
) -> str | None:
    eligible: list[tuple[int, str]] = []
    for contract in contracts:
        if len(contract) != 6 or not contract.isdigit():
            continue
        year = int(contract[:4])
        month = int(contract[4:])
        if month < 1 or month > 12:
            continue
        days = (_third_wednesday(year, month) - trading_day).days
        if minimum_days <= days <= maximum_days:
            eligible.append((days, contract))
    return min(eligible)[1] if eligible else None


def _unique_magnet_strike(
    rows: list[dict[str, Any]],
    *,
    minimum_distinct_strikes: int,
) -> float | None:
    by_strike: dict[float, dict[str, float]] = defaultdict(dict)
    for row in rows:
        call_put = row.get("call_put")
        if call_put not in {"call", "put"}:
            continue
        try:
            strike = float(row["strike_price"])
            open_interest = float(row["open_interest"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if (
            not math.isfinite(strike)
            or not math.isfinite(open_interest)
            or strike <= 0
            or open_interest < 0
        ):
            continue
        by_strike[strike][str(call_put)] = open_interest
    combined = {
        strike: legs["call"] + legs["put"]
        for strike, legs in by_strike.items()
        if set(legs) == {"call", "put"}
    }
    if len(combined) < minimum_distinct_strikes:
        return None
    maximum = max(combined.values())
    leaders = [strike for strike, value in combined.items() if value == maximum]
    return leaders[0] if len(leaders) == 1 else None


def evaluate_txo_oi_strike_magnet_coverage(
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
    """Count executable Sideway moves toward one unique OI strike magnet."""

    if len(series) != len(regime_tags):
        raise TxoOiStrikeMagnetError(
            "txo_oi_strike_magnet_regime_alignment_invalid",
            "TXO OI strike-magnet Regime tags do not align with TX observations",
        )
    curve_by_date = {str(row.get("date")): row for row in futures_curve}
    if len(curve_by_date) != len(futures_curve):
        raise TxoOiStrikeMagnetError(
            "txo_oi_strike_magnet_futures_duplicate",
            "TXO OI strike-magnet futures curve contains duplicate dates",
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
    minimum_strikes = int(parameters["minimum_distinct_strikes"])
    minimum_distance = float(parameters["minimum_absolute_distance_fraction"])
    minimum_tx_expiry = int(parameters["minimum_trading_days_to_expiry"])
    maximum_gap = int(parameters["maximum_calendar_gap_days"])
    windows = {
        str(item["name"]): (_day(item["start"]), _day(item["end"]))
        for item in recent_windows
    }
    window_counts = {name: 0 for name in windows}

    direction_by_date: dict[str, str] = {}
    monthly_contract_days = 0
    futures_reference_days = 0
    chain_ready_days = 0
    unique_magnet_days = 0
    distance_ready_days = 0
    for observation in series:
        day_text = str(observation.get("date"))
        trading_day = _day(day_text)
        curve = curve_by_date.get(day_text)
        if curve is None:
            continue
        contract = _monthly_contract_for_day(
            trading_day,
            contracts_by_day.get(day_text, set()),
            minimum_days,
            maximum_days,
        )
        if contract is None:
            continue
        monthly_contract_days += 1
        settlements = curve.get("settlement_by_contract")
        closes = curve.get("close_by_contract")
        futures_value = settlements.get(contract) if isinstance(settlements, dict) else None
        if futures_value is None and isinstance(closes, dict):
            futures_value = closes.get(contract)
        try:
            futures_price = float(futures_value)
        except (TypeError, ValueError, OverflowError):
            continue
        if not math.isfinite(futures_price) or futures_price <= 0:
            continue
        futures_reference_days += 1
        rows = option_by_day_contract[(day_text, contract)]
        paired_strikes = {
            float(row["strike_price"])
            for row in rows
            if row.get("call_put") in {"call", "put"}
            and isinstance(row.get("strike_price"), (int, float))
        }
        if len(paired_strikes) >= minimum_strikes:
            chain_ready_days += 1
        magnet = _unique_magnet_strike(rows, minimum_distinct_strikes=minimum_strikes)
        if magnet is None:
            continue
        unique_magnet_days += 1
        distance = magnet / futures_price - 1.0
        if abs(distance) < minimum_distance:
            continue
        distance_ready_days += 1
        direction_by_date[day_text] = "long" if distance > 0 else "short"

    long_events = 0
    short_events = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)
    contract_change_cash = 0
    expiry_cash = 0
    calendar_gap_cash = 0
    incomplete_execution_cash = 0
    for index, (signal, regime) in enumerate(zip(series[:-1], regime_tags[:-1])):
        signal_date = _day(signal.get("date"))
        if not evaluation_start <= signal_date <= evaluation_end:
            continue
        direction = direction_by_date.get(signal_date.isoformat())
        if direction is None:
            continue
        if regime.get("direction") != "Sideway" or regime.get("volatility") not in {"Low", "Normal"}:
            continue
        execution = series[index + 1]
        execution_date = _day(execution.get("date"))
        if execution_date > evaluation_end or (execution_date - signal_date).days > maximum_gap:
            calendar_gap_cash += 1
            continue
        contract = str(signal.get("contract") or "")
        if not contract or contract != str(execution.get("contract") or ""):
            contract_change_cash += 1
            continue
        try:
            execution_open = float(execution["open"])
            execution_close = float(execution["close"])
        except (KeyError, TypeError, ValueError, OverflowError):
            incomplete_execution_cash += 1
            continue
        if not all(math.isfinite(value) and value > 0 for value in (execution_open, execution_close)):
            incomplete_execution_cash += 1
            continue
        if any(
            item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"]) <= minimum_tx_expiry
            for item in (signal, execution)
        ):
            expiry_cash += 1
            continue
        long_events += int(direction == "long")
        short_events += int(direction == "short")
        applicable_by_regime[f"{regime['direction']}|{regime['volatility']}"] += 1
        for name, (window_start, window_end) in windows.items():
            if window_start <= signal_date and execution_date <= window_end:
                window_counts[name] += 1

    total_events = long_events + short_events
    return {
        "eligible_regime_observations": total_events,
        "eligible_long_events": long_events,
        "eligible_short_events": short_events,
        "minimum_long_events": 30,
        "minimum_short_events": 30,
        "recent_window_event_counts": window_counts,
        "minimum_recent_window_events": dict(minimum_recent_window_events),
        "monthly_contract_observations": monthly_contract_days,
        "futures_reference_observations": futures_reference_days,
        "chain_ready_observations": chain_ready_days,
        "unique_magnet_observations": unique_magnet_days,
        "distance_ready_observations": distance_ready_days,
        "contract_change_cash_observations": contract_change_cash,
        "expiry_cash_observations": expiry_cash,
        "calendar_gap_cash_observations": calendar_gap_cash,
        "incomplete_execution_cash_observations": incomplete_execution_cash,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }
