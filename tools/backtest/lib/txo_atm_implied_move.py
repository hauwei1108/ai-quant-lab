"""Coverage-only evaluator for monthly TXO ATM implied-move premium."""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, timedelta
from typing import Any


class TxoAtmImpliedMoveError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise TxoAtmImpliedMoveError(
            "txo_atm_implied_move_date_invalid",
            "TXO ATM implied-move input contains an invalid date",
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


def _select_atm_pair(
    rows: list[dict[str, Any]],
    *,
    futures_price: float,
    maximum_error: float,
    minimum_open_interest: float,
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    by_strike: dict[float, dict[str, dict[str, Any]]] = defaultdict(dict)
    for row in rows:
        call_put = row.get("call_put")
        if call_put not in {"call", "put"}:
            continue
        try:
            strike = float(row["strike_price"])
            settlement = float(row["settlement_price"])
            open_interest = float(row["open_interest"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if (
            not all(math.isfinite(value) for value in (strike, settlement, open_interest))
            or strike <= 0
            or settlement <= 0
            or open_interest < minimum_open_interest
            or abs(strike / futures_price - 1.0) > maximum_error
        ):
            continue
        by_strike[strike][str(call_put)] = row
    pairs = [
        (abs(strike / futures_price - 1.0), strike, legs["call"], legs["put"])
        for strike, legs in by_strike.items()
        if set(legs) == {"call", "put"}
    ]
    if not pairs:
        return None
    _, _, call, put = min(pairs, key=lambda item: (item[0], item[1]))
    return call, put


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def evaluate_txo_atm_implied_move_coverage(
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
    """Count exact next-day Bear shorts without calculating returns or signals."""

    if len(series) != len(regime_tags):
        raise TxoAtmImpliedMoveError(
            "txo_atm_implied_move_regime_alignment_invalid",
            "TXO ATM implied-move Regime tags do not align with TX observations",
        )
    curve_by_date = {str(row.get("date")): row for row in futures_curve}
    if len(curve_by_date) != len(futures_curve):
        raise TxoAtmImpliedMoveError(
            "txo_atm_implied_move_futures_duplicate",
            "TXO ATM implied-move futures curve contains duplicate dates",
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
    maximum_error = float(parameters["maximum_absolute_atm_moneyness_error"])
    minimum_open_interest = float(parameters["minimum_open_interest_each_leg"])
    lookback = int(parameters["premium_lookback_observations"])
    minimum_prior = int(parameters["minimum_prior_premium_observations"])
    percentile = float(parameters["premium_percentile"])
    minimum_tx_expiry = int(parameters["minimum_trading_days_to_expiry"])
    maximum_gap = int(parameters["maximum_calendar_gap_days"])
    windows = {
        str(item["name"]): (_day(item["start"]), _day(item["end"]))
        for item in recent_windows
    }
    window_counts = {name: 0 for name in windows}

    implied_move_history: list[float] = []
    high_premium_by_date: dict[str, bool] = {}
    monthly_contract_days = 0
    futures_reference_days = 0
    paired_option_days = 0
    premium_reference_ready_days = 0
    high_premium_days = 0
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
        pair = _select_atm_pair(
            option_by_day_contract[(day_text, contract)],
            futures_price=futures_price,
            maximum_error=maximum_error,
            minimum_open_interest=minimum_open_interest,
        )
        if pair is None:
            continue
        paired_option_days += 1
        call, put = pair
        ratio = (
            float(call["settlement_price"]) + float(put["settlement_price"])
        ) / futures_price
        prior = implied_move_history[-lookback:]
        if len(prior) >= minimum_prior:
            premium_reference_ready_days += 1
            high = ratio > _percentile(prior, percentile)
            high_premium_by_date[day_text] = high
            high_premium_days += int(high)
        implied_move_history.append(ratio)

    short_events = 0
    negative_tx_days = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)
    contract_change_cash = 0
    expiry_cash = 0
    calendar_gap_cash = 0
    incomplete_execution_cash = 0
    for index, (signal, regime) in enumerate(zip(series[:-1], regime_tags[:-1])):
        signal_date = _day(signal.get("date"))
        if not evaluation_start <= signal_date <= evaluation_end:
            continue
        if high_premium_by_date.get(signal_date.isoformat()) is not True:
            continue
        try:
            signal_open = float(signal["open"])
            signal_close = float(signal["close"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if (
            not all(math.isfinite(value) and value > 0 for value in (signal_open, signal_close))
            or signal_close >= signal_open
        ):
            continue
        negative_tx_days += 1
        if regime.get("direction") != "Bear" or regime.get("volatility") not in {"Low", "Normal", "High"}:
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
        short_events += 1
        applicable_by_regime[f"{regime['direction']}|{regime['volatility']}"] += 1
        for name, (window_start, window_end) in windows.items():
            if window_start <= signal_date and execution_date <= window_end:
                window_counts[name] += 1

    return {
        "eligible_regime_observations": short_events,
        "eligible_long_events": 0,
        "eligible_short_events": short_events,
        "recent_window_event_counts": window_counts,
        "minimum_recent_window_events": dict(minimum_recent_window_events),
        "monthly_contract_observations": monthly_contract_days,
        "futures_reference_observations": futures_reference_days,
        "paired_option_observations": paired_option_days,
        "premium_reference_ready_observations": premium_reference_ready_days,
        "high_premium_observations": high_premium_days,
        "negative_tx_signal_day_observations": negative_tx_days,
        "contract_change_cash_observations": contract_change_cash,
        "expiry_cash_observations": expiry_cash,
        "calendar_gap_cash_observations": calendar_gap_cash,
        "incomplete_execution_cash_observations": incomplete_execution_cash,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }
