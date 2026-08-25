"""Coverage-only evaluator for monthly TXO downside price skew."""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, timedelta
from typing import Any


class TxoDownsideSkewError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise TxoDownsideSkewError(
            "txo_downside_skew_date_invalid",
            "TXO downside-skew input contains an invalid date",
        ) from exc


def third_wednesday(year: int, month: int) -> date:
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
        days = (third_wednesday(year, month) - trading_day).days
        if minimum_days <= days <= maximum_days:
            eligible.append((days, contract))
    return min(eligible)[1] if eligible else None


def _select_option(
    rows: list[dict[str, Any]],
    *,
    call_put: str,
    futures_price: float,
    target_moneyness: float,
    maximum_error: float,
    minimum_open_interest: float,
) -> dict[str, Any] | None:
    eligible: list[tuple[float, float, dict[str, Any]]] = []
    for row in rows:
        if row.get("call_put") != call_put:
            continue
        try:
            strike = float(row["strike_price"])
            settlement = float(row["settlement_price"])
            open_interest = float(row["open_interest"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if not all(math.isfinite(value) for value in (strike, settlement, open_interest)):
            continue
        if strike <= 0 or settlement <= 0 or open_interest < minimum_open_interest:
            continue
        error = abs(strike / futures_price - target_moneyness)
        if error <= maximum_error:
            eligible.append((error, strike, row))
    return min(eligible, key=lambda item: (item[0], item[1]))[2] if eligible else None


def evaluate_txo_downside_skew_coverage(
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
    """Count executable next-day shorts without calculating any return or PnL."""

    if len(series) != len(regime_tags):
        raise TxoDownsideSkewError(
            "txo_downside_skew_regime_alignment_invalid",
            "TXO downside-skew Regime tags do not align with TX observations",
        )
    curve_by_date = {str(row.get("date")): row for row in futures_curve}
    if len(curve_by_date) != len(futures_curve):
        raise TxoDownsideSkewError(
            "txo_downside_skew_futures_duplicate",
            "TXO downside-skew futures curve contains duplicate dates",
        )
    option_by_day_contract: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in option_rows:
        option_by_day_contract[(str(row.get("date")), str(row.get("contract_date")))].append(row)

    minimum_days = int(parameters["expiry_calendar_days"]["minimum"])
    maximum_days = int(parameters["expiry_calendar_days"]["maximum"])
    put_target = float(parameters["put_target_moneyness"])
    call_target = float(parameters["call_target_moneyness"])
    maximum_error = float(parameters["maximum_absolute_target_moneyness_error"])
    minimum_open_interest = float(parameters["minimum_open_interest"])
    lookback = int(parameters["skew_change_lookback"])
    minimum_tx_expiry = int(parameters["minimum_trading_days_to_expiry"])
    windows = {
        str(item["name"]): (_day(item["start"]), _day(item["end"]))
        for item in recent_windows
    }
    window_counts = {name: 0 for name in windows}

    complete_skews: list[tuple[str, float]] = []
    skew_change_by_date: dict[str, float] = {}
    monthly_contract_days = 0
    futures_reference_days = 0
    paired_option_days = 0
    for observation in series:
        day_text = str(observation.get("date"))
        trading_day = _day(day_text)
        curve = curve_by_date.get(day_text)
        if curve is None:
            continue
        contracts = {
            contract
            for observed_day, contract in option_by_day_contract
            if observed_day == day_text
        }
        contract = _monthly_contract_for_day(
            trading_day,
            contracts,
            minimum_days,
            maximum_days,
        )
        if contract is None:
            continue
        monthly_contract_days += 1
        settlements = curve.get("settlement_by_contract")
        closes = curve.get("close_by_contract")
        futures_value = (
            settlements.get(contract)
            if isinstance(settlements, dict)
            else None
        )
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
        put = _select_option(
            rows,
            call_put="put",
            futures_price=futures_price,
            target_moneyness=put_target,
            maximum_error=maximum_error,
            minimum_open_interest=minimum_open_interest,
        )
        call = _select_option(
            rows,
            call_put="call",
            futures_price=futures_price,
            target_moneyness=call_target,
            maximum_error=maximum_error,
            minimum_open_interest=minimum_open_interest,
        )
        if put is None or call is None:
            continue
        paired_option_days += 1
        skew = math.log(float(put["settlement_price"]) / float(call["settlement_price"]))
        if len(complete_skews) >= lookback:
            skew_change_by_date[day_text] = skew - complete_skews[-lookback][1]
        complete_skews.append((day_text, skew))

    short_events = 0
    positive_skew_change_days = 0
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
        change = skew_change_by_date.get(signal_date.isoformat())
        if change is None or not change > 0:
            continue
        positive_skew_change_days += 1
        try:
            signal_open = float(signal["open"])
            signal_close = float(signal["close"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if not all(math.isfinite(value) and value > 0 for value in (signal_open, signal_close)):
            continue
        if signal_close >= signal_open:
            continue
        negative_tx_days += 1
        if regime.get("direction") != "Bear" or regime.get("volatility") not in {"Low", "Normal", "High"}:
            continue
        execution = series[index + 1]
        execution_date = _day(execution.get("date"))
        if execution_date > evaluation_end or (execution_date - signal_date).days > 4:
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
        "skew_change_ready_observations": len(skew_change_by_date),
        "positive_skew_change_observations": positive_skew_change_days,
        "negative_tx_signal_day_observations": negative_tx_days,
        "contract_change_cash_observations": contract_change_cash,
        "expiry_cash_observations": expiry_cash,
        "calendar_gap_cash_observations": calendar_gap_cash,
        "incomplete_execution_cash_observations": incomplete_execution_cash,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }
