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


def _performance_direction_by_date(
    *,
    series: list[dict[str, Any]],
    futures_curve: list[dict[str, Any]],
    option_rows: list[dict[str, Any]],
    parameters: dict[str, Any],
) -> dict[str, str]:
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
    minimum_days = int(parameters["minimum_calendar_days_to_expiry"])
    maximum_days = int(parameters["maximum_calendar_days_to_expiry"])
    minimum_strikes = int(parameters["minimum_distinct_strikes"])
    minimum_distance = float(parameters["minimum_absolute_distance_fraction"])
    directions: dict[str, str] = {}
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
        magnet = _unique_magnet_strike(
            option_by_day_contract[(day_text, contract)],
            minimum_distinct_strikes=minimum_strikes,
        )
        if magnet is None:
            continue
        distance = magnet / futures_price - 1.0
        if abs(distance) >= minimum_distance:
            directions[day_text] = "long" if distance > 0 else "short"
    return directions


def _validate_performance_contract(
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> tuple[date, date, list[dict[str, str]]]:
    expected_parameters = {
        "option_session": "position",
        "monthly_contract_only": True,
        "minimum_calendar_days_to_expiry": 5,
        "maximum_calendar_days_to_expiry": 20,
        "require_call_and_put_same_strike": True,
        "minimum_distinct_strikes": 10,
        "strike_open_interest_formula": "call_plus_put",
        "dominant_strike_rule": "unique_maximum_combined_open_interest",
        "minimum_absolute_distance_fraction": 0.005,
        "minimum_trading_days_to_expiry": 3,
        "maximum_calendar_gap_days": 4,
        "entry": "next_complete_day_open",
        "protective_stop_points": 380,
        "exit": "stop_then_same_contract_day_close",
    }
    expected_regime = {
        "attribution_lag": "prior_complete_day",
        "applicable": [
            {
                "direction": "Sideway",
                "volatility": ["Low", "Normal"],
                "allowed_positions": ["long", "short"],
            }
        ],
        "all_other_regimes": "cash",
    }
    if (
        hypothesis.get("hypothesis_id") != "txo-oi-strike-magnet-sideway-reversion"
        or hypothesis.get("engine_id") != "txo-oi-strike-magnet-sideway-reversion-intraday"
        or hypothesis.get("parameters") != expected_parameters
        or hypothesis.get("regime_contract") != expected_regime
        or hypothesis.get("regime_attribution_lag") != "prior_complete_day"
        or hypothesis.get("coverage_gate")
        != {
            "minimum_total": 120,
            "minimum_long": 30,
            "minimum_short": 30,
            "recent_oos_1": 40,
            "recent_oos_2": 40,
        }
    ):
        raise TxoOiStrikeMagnetError(
            "txo_oi_strike_magnet_hypothesis_invalid",
            "Only the frozen OI strike-magnet performance contract is supported",
        )
    evaluation_start = _day(config.get("evaluation_start_date"))
    evaluation_end = _day(config.get("evaluation_end_date"))
    windows = config.get("recent_oos_windows")
    normalized_windows = (
        [
            {
                "name": str(item.get("name")),
                "start": _day(item.get("start")).isoformat(),
                "end": _day(item.get("end")).isoformat(),
            }
            for item in windows
        ]
        if isinstance(windows, list) and all(isinstance(item, dict) for item in windows)
        else None
    )
    expected_windows = [
        {"name": "recent_oos_1", "start": "2019-01-02", "end": "2022-12-30"},
        {"name": "recent_oos_2", "start": "2023-01-03", "end": "2025-08-19"},
    ]
    final_unseen = config.get("final_unseen_history")
    normalized_final_unseen = (
        {
            "start": _day(final_unseen.get("start")).isoformat(),
            "end": _day(final_unseen.get("end")).isoformat(),
            "access": final_unseen.get("access"),
        }
        if isinstance(final_unseen, dict)
        else None
    )
    expected_config = {
        "minimum_calendar_days_to_option_expiry": 5,
        "maximum_calendar_days_to_option_expiry": 20,
        "require_call_and_put_same_strike": True,
        "minimum_distinct_strikes": 10,
        "strike_open_interest_formula": "call_plus_put",
        "dominant_strike_rule": "unique_maximum_combined_open_interest",
        "minimum_absolute_distance_fraction": 0.005,
        "minimum_trading_days_to_expiry": 3,
        "maximum_calendar_gap_days": 4,
        "protective_stop_points": 380,
    }
    if (
        config.get("status") != "frozen"
        or config.get("mode") != "research"
        or config.get("product") != "TX"
        or config.get("session") != "day"
        or _day(config.get("start_date")) != date(2019, 1, 2)
        or _day(config.get("end_date")) != date(2025, 8, 19)
        or evaluation_start != date(2019, 1, 2)
        or evaluation_end != date(2025, 8, 19)
        or any(config.get(field) != value for field, value in expected_config.items())
        or normalized_windows != expected_windows
        or normalized_final_unseen
        != {"start": "2025-08-20", "end": "2026-08-19", "access": "sealed"}
        or config.get("parameter_search") != "forbidden"
        or float(config.get("cost_points_per_side", -1)) not in {6.0, 8.0}
    ):
        raise TxoOiStrikeMagnetError(
            "txo_oi_strike_magnet_config_invalid",
            "OI strike-magnet run must use the frozen pre-holdout Config",
        )
    return evaluation_start, evaluation_end, expected_windows


def evaluate_txo_oi_strike_magnet_intraday(
    series: list[dict[str, Any]],
    futures_curve: list[dict[str, Any]],
    option_rows: list[dict[str, Any]],
    regime_tags: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> dict[str, Any]:
    """Trade next-day TX toward the unique Sideway OI magnet with a fixed stop."""

    evaluation_start, evaluation_end, windows = _validate_performance_contract(
        config,
        hypothesis,
    )
    if len(series) != len(regime_tags):
        raise TxoOiStrikeMagnetError(
            "txo_oi_strike_magnet_regime_alignment_invalid",
            "OI strike-magnet Regime tags do not align with TX observations",
        )
    regime_by_date = {str(tag.get("date")): tag for tag in regime_tags}
    if len(regime_by_date) != len(regime_tags):
        raise TxoOiStrikeMagnetError(
            "txo_oi_strike_magnet_regime_duplicate",
            "OI strike-magnet Regime input contains duplicate dates",
        )
    parameters = hypothesis["parameters"]
    directions = _performance_direction_by_date(
        series=series,
        futures_curve=futures_curve,
        option_rows=option_rows,
        parameters=parameters,
    )
    cost_per_side = float(config["cost_points_per_side"])
    stop_points = float(parameters["protective_stop_points"])
    minimum_expiry = int(parameters["minimum_trading_days_to_expiry"])
    maximum_gap = int(parameters["maximum_calendar_gap_days"])
    round_trips: list[dict[str, Any]] = []
    period_log: list[dict[str, Any]] = []
    by_regime: dict[str, dict[str, Any]] = {}
    by_direction = {
        "long": {"round_trips": 0, "net_pnl_points": 0.0},
        "short": {"round_trips": 0, "net_pnl_points": 0.0},
    }
    for index, signal in enumerate(series[:-1]):
        signal_date = _day(signal.get("date"))
        if not evaluation_start <= signal_date <= evaluation_end:
            continue
        direction = directions.get(signal_date.isoformat())
        prior_date = str(series[index - 1].get("date")) if index > 0 else None
        regime = regime_by_date.get(prior_date or "", {})
        regime_direction = str(regime.get("direction", "uncertain"))
        regime_volatility = str(regime.get("volatility", "uncertain"))
        position = 0
        reason = "no_unique_distant_magnet"
        gross = net = 0.0
        stop_triggered = False
        if direction is not None:
            reason = "prior_regime_not_applicable"
            if regime_direction == "Sideway" and regime_volatility in {"Low", "Normal"}:
                execution = series[index + 1]
                execution_date = _day(execution.get("date"))
                contract = str(signal.get("contract") or "")
                if execution_date > evaluation_end or (execution_date - signal_date).days > maximum_gap:
                    reason = "execution_calendar_gap"
                elif not contract or contract != str(execution.get("contract") or ""):
                    reason = "execution_contract_change"
                elif any(
                    item.get("trading_days_to_last_trading_day") is None
                    or int(item["trading_days_to_last_trading_day"]) <= minimum_expiry
                    for item in (signal, execution)
                ):
                    reason = "unsafe_expiry"
                else:
                    try:
                        entry = float(execution["open"])
                        high = float(execution["high"])
                        low = float(execution["low"])
                        close = float(execution["close"])
                    except (KeyError, TypeError, ValueError, OverflowError):
                        reason = "incomplete_execution_ohlc"
                    else:
                        if not all(math.isfinite(value) and value > 0 for value in (entry, high, low, close)):
                            reason = "invalid_execution_ohlc"
                        else:
                            position = 1 if direction == "long" else -1
                            stop_price = entry - stop_points if position > 0 else entry + stop_points
                            stop_triggered = low <= stop_price if position > 0 else high >= stop_price
                            exit_price = stop_price if stop_triggered else close
                            gross = (
                                exit_price - entry
                                if position > 0
                                else entry - exit_price
                            )
                            net = gross - 2.0 * cost_per_side
                            reason = "protective_stop" if stop_triggered else "end_of_day_flat"
                            trade = {
                                "signal_date": signal_date.isoformat(),
                                "entry_date": execution_date.isoformat(),
                                "exit_date": execution_date.isoformat(),
                                "contract": contract,
                                "direction": direction,
                                "entry_price": entry,
                                "exit_price": exit_price,
                                "stop_price": stop_price,
                                "stop_triggered": stop_triggered,
                                "gross_pnl_points": gross,
                                "total_cost_points": 2.0 * cost_per_side,
                                "net_pnl_points": net,
                                "exit_reason": reason,
                                "end_of_day_position": 0,
                                "regime_information_date": prior_date,
                                "regime_direction": regime_direction,
                                "regime_volatility": regime_volatility,
                            }
                            round_trips.append(trade)
                            regime_key = f"Sideway|{regime_volatility}"
                            bucket = by_regime.setdefault(
                                regime_key,
                                {"round_trips": 0, "net_pnl_points": 0.0},
                            )
                            bucket["round_trips"] += 1
                            bucket["net_pnl_points"] += net
                            by_direction[direction]["round_trips"] += 1
                            by_direction[direction]["net_pnl_points"] += net
        period_log.append(
            {
                "signal_date": signal_date.isoformat(),
                "regime_information_date": prior_date,
                "regime_direction": regime_direction,
                "regime_volatility": regime_volatility,
                "direction": direction,
                "position": position,
                "reason": reason,
                "gross_pnl_points": gross,
                "net_pnl_points": net,
                "stop_triggered": stop_triggered,
                "end_of_day_position": 0,
            }
        )
    net_values = [float(trade["net_pnl_points"]) for trade in round_trips]
    gross_values = [float(trade["gross_pnl_points"]) for trade in round_trips]
    largest_winner = max(net_values) if net_values else None
    recent_metrics = {
        str(window["name"]): {
            "start": str(window["start"]),
            "end": str(window["end"]),
            "round_trips": sum(
                _day(window["start"]) <= _day(trade["signal_date"])
                and _day(trade["entry_date"]) <= _day(window["end"])
                for trade in round_trips
            ),
            "gross_pnl_points": sum(
                float(trade["gross_pnl_points"])
                for trade in round_trips
                if _day(window["start"]) <= _day(trade["signal_date"])
                and _day(trade["entry_date"]) <= _day(window["end"])
            ),
            "total_cost_points": sum(
                float(trade["total_cost_points"])
                for trade in round_trips
                if _day(window["start"]) <= _day(trade["signal_date"])
                and _day(trade["entry_date"]) <= _day(window["end"])
            ),
            "net_pnl_points": sum(
                float(trade["net_pnl_points"])
                for trade in round_trips
                if _day(window["start"]) <= _day(trade["signal_date"])
                and _day(trade["entry_date"]) <= _day(window["end"])
            ),
        }
        for window in windows
    }
    return {
        "metrics": {
            "round_trips": len(round_trips),
            "long_round_trips": by_direction["long"]["round_trips"],
            "short_round_trips": by_direction["short"]["round_trips"],
            "gross_pnl_points": sum(gross_values),
            "total_cost_points": len(round_trips) * 2.0 * cost_per_side,
            "net_pnl_points": sum(net_values),
            "largest_winner_pnl_points": largest_winner,
            "net_without_largest_winner_points": (
                sum(net_values) - largest_winner if largest_winner is not None else None
            ),
            "win_rate": (
                sum(value > 0 for value in net_values) / len(net_values)
                if net_values
                else None
            ),
            "protective_stop_exits": sum(
                bool(trade["stop_triggered"]) for trade in round_trips
            ),
            "end_of_day_open_positions": 0,
        },
        "round_trip_log": round_trips,
        "period_log": period_log,
        "recent_oos_window_metrics": recent_metrics,
        "direction_evidence": by_direction,
        "regime_evidence": {"by_regime": dict(sorted(by_regime.items()))},
        "integrity": {
            "future_regime_observations_used": 0,
            "post_sealed_history_observations_used": 0,
            "ambiguous_magnet_exposures": 0,
            "forbidden_regime_exposures": 0,
            "contract_substitutions": 0,
            "multiple_round_trips_same_day": 0,
            "overnight_exposure_observations": 0,
            "end_of_day_open_positions": 0,
        },
        "warnings": [
            "Research-only OI strike-magnet result; it cannot authorize Signal, Paper, Risk, Broker, or Live",
            "Only bounded snapshots ending no later than 2025-08-19 are permitted",
        ],
    }
