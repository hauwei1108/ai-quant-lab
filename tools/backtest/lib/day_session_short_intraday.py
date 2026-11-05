"""Research-only day-session conditional shorts on TX/TMF (research batch 8 D1/D2).

Two frozen rules, each traded short with one contract and no overnight
position:

- ``opening_weakness_short`` (D1): the prior complete day-session close is
  below the mean of the last ``ma_sessions`` day-session closes (prior day
  included, current day excluded) and the TX price at the end of the first
  ``observation_minutes`` of the day session is below that day's session open.
  Entry at the open of the next minute bar; exit at the close of the bar
  stamped ``exit_time`` (``settlement_exit_time`` on the monthly settlement
  day).
- ``late_drop_short`` (D2): the TX close of the bar stamped ``signal_time`` is
  at or below the prior complete day-session close x (1 - ``drop_fraction``),
  the day is not a monthly settlement day and the D1 rule is not holding a
  position at that bar. Entry at the next bar open; exit at the close of the
  bar stamped ``exit_time``.

Minute bars are stamped at their end (08:46 is the first day bar), so the
session open is the open of the bar stamped 08:46 and "the price at 09:00" is
the close of the bar stamped 09:00. The protective stop is checked on minute
highs; the entry bar fills at the stop price, a later bar that opens beyond it
fills at its open. The signal always comes from TX bars and the TX daily
front series; the executed product's bars price the trade. Results grant no
Strategy, Paper, Risk, Broker or Live authority.
"""
from __future__ import annotations

import bisect
from datetime import date, timedelta
import math
from typing import Any

ENGINE_ID = "tx-day-session-short-intraday"
ENGINE_VERSION = "1.0.0"
OPENING_WEAKNESS = "opening_weakness_short"
LATE_DROP = "late_drop_short"
OPENING_KEYS = {
    "rule",
    "direction",
    "ma_sessions",
    "observation_minutes",
    "exit_time",
    "settlement_exit_time",
    "protective_stop_points",
}
LATE_DROP_KEYS = {
    "rule",
    "direction",
    "signal_time",
    "drop_fraction",
    "exit_time",
    "protective_stop_points",
    "exclude_opening_weakness",
}
EXCLUSION_KEYS = {"ma_sessions", "observation_minutes", "protective_stop_points"}
SESSION_OPEN_STAMP = "08:46"
LATEST_EXIT = "13:45"
EXIT_TIME = "fixed_time_close"
EXIT_STOP = "stop_loss"


class DaySessionShortError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise DaySessionShortError("day_short_date_invalid", "Date is invalid") from exc


def _finite(value: Any, code: str, message: str) -> float:
    if isinstance(value, bool):
        raise DaySessionShortError(code, message)
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise DaySessionShortError(code, message) from exc
    if not math.isfinite(result):
        raise DaySessionShortError(code, message)
    return result


def _positive_int(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise DaySessionShortError("day_short_parameters_invalid", "Parameter must be a positive integer")
    return value


def _positive(value: Any) -> float:
    result = _finite(value, "day_short_parameters_invalid", "Parameter must be finite")
    if result <= 0:
        raise DaySessionShortError("day_short_parameters_invalid", "Parameter must be positive")
    return result


def _clock(value: Any) -> str:
    text = str(value)
    if len(text) != 5 or text[2] != ":" or not (text[:2] + text[3:]).isdigit():
        raise DaySessionShortError("day_short_parameters_invalid", "Clock must be HH:MM")
    if not SESSION_OPEN_STAMP <= text <= LATEST_EXIT:
        raise DaySessionShortError("day_short_parameters_invalid", "Clock must fall inside the day session bars")
    return text


def _stamp_after(clock: str, minutes: int) -> str:
    hours, mins = int(clock[:2]), int(clock[3:])
    total = hours * 60 + mins + minutes
    return f"{total // 60:02d}:{total % 60:02d}"


def _observation_stamp(minutes: int) -> str:
    # First bar 08:46 closes at 08:46; the bar closing ``minutes`` after 08:45 is stamped 08:45 + minutes.
    return _stamp_after("08:45", minutes)


def validate_parameters(parameters: Any) -> dict[str, Any]:
    if not isinstance(parameters, dict):
        raise DaySessionShortError("day_short_parameters_invalid", "Parameters must be a mapping")
    rule = parameters.get("rule")
    if rule == OPENING_WEAKNESS:
        expected = OPENING_KEYS
    elif rule == LATE_DROP:
        expected = LATE_DROP_KEYS
    else:
        raise DaySessionShortError("day_short_parameters_invalid", "Unsupported rule")
    if set(parameters) != expected:
        raise DaySessionShortError("day_short_parameters_invalid", "Hypothesis parameters must contain exactly the frozen keys")
    if parameters["direction"] != "short":
        raise DaySessionShortError("day_short_parameters_invalid", "Both rules are short only")
    _positive(parameters["protective_stop_points"])
    exit_time = _clock(parameters["exit_time"])
    if rule == OPENING_WEAKNESS:
        _positive_int(parameters["ma_sessions"])
        observation = _positive_int(parameters["observation_minutes"])
        entry = _stamp_after(_observation_stamp(observation), 1)
        settlement_exit = _clock(parameters["settlement_exit_time"])
        if not entry <= settlement_exit <= exit_time or settlement_exit > "13:30":
            raise DaySessionShortError("day_short_parameters_invalid", "Exits must follow entry; settlement exit must not pass 13:30")
    else:
        signal_time = _clock(parameters["signal_time"])
        if not _stamp_after(signal_time, 1) <= exit_time:
            raise DaySessionShortError("day_short_parameters_invalid", "Exit must follow the entry bar")
        drop = _finite(parameters["drop_fraction"], "day_short_parameters_invalid", "Drop must be finite")
        if not 0.0 < drop < 1.0:
            raise DaySessionShortError("day_short_parameters_invalid", "Drop fraction must satisfy 0 < d < 1")
        exclusion = parameters["exclude_opening_weakness"]
        if not isinstance(exclusion, dict) or set(exclusion) != EXCLUSION_KEYS:
            raise DaySessionShortError("day_short_parameters_invalid", "Opening-weakness exclusion must contain exactly the frozen keys")
        _positive_int(exclusion["ma_sessions"])
        observation = _positive_int(exclusion["observation_minutes"])
        _positive(exclusion["protective_stop_points"])
        if _stamp_after(_observation_stamp(observation), 1) > signal_time:
            raise DaySessionShortError("day_short_parameters_invalid", "Opening-weakness entry must precede the late signal")
    return parameters


def validate_hypothesis(hypothesis: dict[str, Any]) -> dict[str, Any]:
    if hypothesis.get("engine_id") != ENGINE_ID:
        raise DaySessionShortError("day_short_engine_invalid", "Hypothesis is not bound to this engine")
    if hypothesis.get("regime_spec") is not None or hypothesis.get("regime_eligibility") is not None:
        raise DaySessionShortError("day_short_regime_forbidden", "Day-session short engine has no Regime gate")
    return validate_parameters(hypothesis.get("parameters"))


def third_wednesday(year: int, month: int) -> date:
    first = date(year, month, 1)
    offset = (2 - first.weekday()) % 7
    return first + timedelta(days=offset + 14)


def monthly_settlement_days(trading_calendar: list[str]) -> set[str]:
    """First trading day on or after each month's third Wednesday, inside the same month."""
    ordered = sorted(trading_calendar)
    if not ordered:
        return set()
    first, last = _day(ordered[0]), _day(ordered[-1])
    year, month = first.year, first.month
    result: set[str] = set()
    while (year, month) <= (last.year, last.month):
        nominal = third_wednesday(year, month).isoformat()
        index = bisect.bisect_left(ordered, nominal)
        if index < len(ordered) and ordered[index][:7] == nominal[:7]:
            result.add(ordered[index])
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return result


def _minute_days(days: list[dict[str, Any]], code: str) -> dict[str, dict[str, dict[str, Any]]]:
    result: dict[str, dict[str, dict[str, Any]]] = {}
    for item in days:
        key = _day(item.get("date")).isoformat()
        if key in result:
            raise DaySessionShortError(code, "Minute days must be unique")
        bars: dict[str, dict[str, Any]] = {}
        for bar in item.get("bars") or []:
            prices = {field: _finite(bar.get(field), code, f"Minute bar {field} is invalid") for field in ("open", "high", "low", "close")}
            if min(prices.values()) <= 0 or not prices["low"] <= min(prices["open"], prices["close"]) <= max(prices["open"], prices["close"]) <= prices["high"]:
                raise DaySessionShortError(code, "Minute bar prices are inconsistent")
            stamp = str(bar.get("timestamp"))
            contract = bar.get("contract_date")
            bars[stamp[11:16]] = {**prices, "timestamp": stamp, "contract": None if contract in (None, "") else str(contract)}
        if bars:
            result[key] = bars
    return result


def _daily(series: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for row in series:
        rows.append(
            {
                "date": _day(row.get("date")).isoformat(),
                "contract": str(row.get("contract")),
                "close": _finite(row.get("close"), "day_short_daily_invalid", "Daily close is invalid"),
            }
        )
    rows.sort(key=lambda row: row["date"])
    if len({row["date"] for row in rows}) != len(rows):
        raise DaySessionShortError("day_short_daily_invalid", "Daily dates must be unique")
    return rows


def _short_path(bars: dict[str, dict[str, Any]], entry_stamp: str, exit_stamp: str, stop_points: float) -> dict[str, Any] | None:
    path = [bars[stamp] for stamp in sorted(bars) if entry_stamp <= stamp <= exit_stamp]
    if not path or path[0]["timestamp"][11:16] != entry_stamp or path[-1]["timestamp"][11:16] != exit_stamp:
        return None
    entry_price = path[0]["open"]
    stop_price = entry_price + stop_points
    exit_price = path[-1]["close"]
    exit_reason = EXIT_TIME
    exit_bar = path[-1]
    for position, bar in enumerate(path):
        if bar["high"] >= stop_price:
            gap = position > 0 and bar["open"] >= stop_price
            exit_price = bar["open"] if gap else stop_price
            exit_reason = EXIT_STOP
            exit_bar = bar
            break
    return {
        "path": path,
        "entry_price": entry_price,
        "stop_price": stop_price,
        "exit_price": exit_price,
        "exit_reason": exit_reason,
        "exit_timestamp": exit_bar["timestamp"],
    }


def _opening_signal(
    *,
    day_text: str,
    tx_bars: dict[str, dict[str, Any]],
    prior_closes: list[float] | None,
    ma_sessions: int,
    observation_minutes: int,
) -> tuple[str, dict[str, Any]]:
    """Return (reason, evidence) of the D1 condition; reason ``signal_short`` means the condition holds."""
    if prior_closes is None or len(prior_closes) < ma_sessions:
        return "lookback_history_insufficient", {}
    window = prior_closes[-ma_sessions:]
    moving_average = sum(window) / ma_sessions
    prior_close = window[-1]
    session_open_bar = tx_bars.get(SESSION_OPEN_STAMP)
    observed = tx_bars.get(_observation_stamp(observation_minutes))
    if session_open_bar is None or observed is None:
        return "signal_bar_missing", {}
    evidence = {
        "prior_close": prior_close,
        "prior_close_ma": moving_average,
        "session_open": session_open_bar["open"],
        "observation_close": observed["close"],
        "signal_contract": observed["contract"],
    }
    if session_open_bar["contract"] != observed["contract"]:
        return "signal_contract_changed", evidence
    if not prior_close < moving_average:
        return "prior_close_not_below_ma", evidence
    if not observed["close"] < session_open_bar["open"]:
        return "opening_not_weak", evidence
    return "signal_short", evidence


def opening_weakness_signal(
    *,
    daily_series: list[dict[str, Any]],
    opening_bars: list[dict[str, Any]],
    parameters: dict[str, Any],
    as_of: date,
    previous_trading_date: date,
) -> dict[str, Any]:
    """Prospective D1 entry for ``as_of``: the same condition as the study.

    ``daily_series`` is the TX day-session front series; only rows before
    ``as_of`` are read, and the last of them must be the previous trading date.
    ``opening_bars`` are ``as_of``'s end-labelled TX bars 08:46 through the
    observation bar of one explicit contract. Contract, expiry, entry time and
    exit time are not decided here; the Paper Runtime derives them. No order,
    Risk or Paper authority.
    """
    validated = validate_parameters(parameters)
    if validated["rule"] != OPENING_WEAKNESS:
        raise DaySessionShortError("day_short_signal_unsupported", "Only the opening weakness rule has a prospective signal")
    result: dict[str, Any] = {
        "as_of": as_of.isoformat(),
        "raw_signal": "flat",
        "effective_session": "day",
        "decision_reason": "signal_not_triggered",
        "uses_execution_day_close": False,
        "end_of_day_flat": True,
    }
    daily = [row for row in _daily(daily_series) if _day(row["date"]) < as_of]
    if not daily or _day(daily[-1]["date"]) != previous_trading_date:
        return {**result, "decision_reason": "previous_completed_session_missing"}
    days = _minute_days([{"date": as_of.isoformat(), "bars": opening_bars}], "day_short_signal_bar_invalid")
    reason, evidence = _opening_signal(
        day_text=as_of.isoformat(),
        tx_bars=days.get(as_of.isoformat(), {}),
        prior_closes=[row["close"] for row in daily],
        ma_sessions=int(validated["ma_sessions"]),
        observation_minutes=int(validated["observation_minutes"]),
    )
    result.update(decision_reason=reason, previous_trading_date=previous_trading_date.isoformat(), **evidence)
    if reason == "signal_short":
        result["raw_signal"] = "short"
    return result


def evaluate(
    *,
    signal_days: list[dict[str, Any]],
    execution_days: list[dict[str, Any]] | None,
    daily_series: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> dict[str, Any]:
    parameters = validate_hypothesis(hypothesis)
    signal = _minute_days(signal_days, "day_short_signal_bar_invalid")
    execution = signal if execution_days is None else _minute_days(execution_days, "day_short_execution_bar_invalid")
    if not signal:
        raise DaySessionShortError("day_short_signal_missing", "Signal day minute bars are required")
    daily = _daily(daily_series)
    if not daily:
        raise DaySessionShortError("day_short_daily_missing", "TX daily front series is required")
    evaluation_start = _day(config.get("evaluation_start_date"))
    evaluation_end = _day(config.get("evaluation_end_date"))
    if evaluation_end < evaluation_start:
        raise DaySessionShortError("day_short_config_invalid", "Evaluation window is reversed")
    cost = _finite(config.get("cost_points_per_side"), "day_short_config_invalid", "Cost must be finite")
    point_value = _finite(config.get("point_value_twd"), "day_short_config_invalid", "Point value must be finite")
    if cost < 0 or point_value <= 0:
        raise DaySessionShortError("day_short_config_invalid", "Cost and point value must be non-negative and positive")

    rule = parameters["rule"]
    stop_points = float(parameters["protective_stop_points"])
    calendar = [row["date"] for row in daily]
    settlement_days = monthly_settlement_days(calendar)
    daily_index = {row["date"]: index for index, row in enumerate(daily)}

    trades: list[dict[str, Any]] = []
    periods: list[dict[str, Any]] = []
    skips: dict[str, int] = {}
    signals_detected = 0
    exclusion_days = 0

    def skip(day_text: str, reason: str, extra: dict[str, Any]) -> None:
        skips[reason] = skips.get(reason, 0) + 1
        periods.append({"date": day_text, "position": "cash", "reason": reason, **extra})

    for day_text in sorted(signal):
        day = _day(day_text)
        if not evaluation_start <= day <= evaluation_end:
            continue
        tx_bars = signal[day_text]
        index = daily_index.get(day_text)
        if index is None:
            skip(day_text, "daily_session_missing", {})
            continue
        prior_rows = daily[:index]
        settlement = day_text in settlement_days
        extra: dict[str, Any] = {"settlement_day": settlement}
        if rule == OPENING_WEAKNESS:
            ma_sessions = int(parameters["ma_sessions"])
            observation = int(parameters["observation_minutes"])
            reason, evidence = _opening_signal(
                day_text=day_text,
                tx_bars=tx_bars,
                prior_closes=[row["close"] for row in prior_rows],
                ma_sessions=ma_sessions,
                observation_minutes=observation,
            )
            extra.update(evidence)
            if reason in {"lookback_history_insufficient", "signal_bar_missing", "signal_contract_changed"}:
                skip(day_text, reason, extra)
                continue
            if reason != "signal_short":
                periods.append({"date": day_text, "position": "cash", "reason": reason, **extra})
                continue
            entry_stamp = _stamp_after(_observation_stamp(observation), 1)
            exit_stamp = parameters["settlement_exit_time"] if settlement else parameters["exit_time"]
        else:
            if settlement:
                periods.append({"date": day_text, "position": "cash", "reason": "settlement_day", **extra})
                continue
            if not prior_rows:
                skip(day_text, "lookback_history_insufficient", extra)
                continue
            prior = prior_rows[-1]
            signal_time = parameters["signal_time"]
            observed = tx_bars.get(signal_time)
            if observed is None:
                skip(day_text, "signal_bar_missing", extra)
                continue
            threshold = prior["close"] * (1.0 - float(parameters["drop_fraction"]))
            extra.update(
                {
                    "prior_close": prior["close"],
                    "prior_close_contract": prior["contract"],
                    "drop_threshold": threshold,
                    "signal_close": observed["close"],
                    "signal_contract": observed["contract"],
                }
            )
            if observed["contract"] is not None and prior["contract"] != observed["contract"]:
                skip(day_text, "prior_close_contract_mismatch", extra)
                continue
            if not observed["close"] <= threshold:
                periods.append({"date": day_text, "position": "cash", "reason": "drop_not_reached", **extra})
                continue
            exclusion = parameters["exclude_opening_weakness"]
            opening_reason, _ = _opening_signal(
                day_text=day_text,
                tx_bars=tx_bars,
                prior_closes=[row["close"] for row in prior_rows],
                ma_sessions=int(exclusion["ma_sessions"]),
                observation_minutes=int(exclusion["observation_minutes"]),
            )
            if opening_reason == "signal_short":
                held = _short_path(
                    execution.get(day_text) or {},
                    _stamp_after(_observation_stamp(int(exclusion["observation_minutes"])), 1),
                    signal_time,
                    float(exclusion["protective_stop_points"]),
                )
                if held is None or held["exit_reason"] != EXIT_STOP:
                    exclusion_days += 1
                    periods.append({"date": day_text, "position": "cash", "reason": "opening_weakness_position_open", **extra})
                    continue
            entry_stamp = _stamp_after(signal_time, 1)
            exit_stamp = parameters["exit_time"]

        signals_detected += 1
        exec_bars = execution.get(day_text)
        if exec_bars is None:
            skip(day_text, "execution_day_missing", extra)
            continue
        filled = _short_path(exec_bars, entry_stamp, exit_stamp, stop_points)
        if filled is None:
            skip(day_text, "execution_bar_missing", extra)
            continue
        contract = filled["path"][0]["contract"]
        signal_contract = extra.get("signal_contract")
        if contract is not None and signal_contract is not None and contract != signal_contract:
            skip(day_text, "execution_contract_mismatch", extra)
            continue
        if any(bar["contract"] != contract for bar in filled["path"]):
            raise DaySessionShortError("day_short_roll_while_held", "Execution contract changed inside one day session")
        gross = filled["entry_price"] - filled["exit_price"]
        cost_points = 2.0 * cost
        net = gross - cost_points
        trades.append(
            {
                "direction": "short",
                "entry_date": day_text,
                "entry_timestamp": filled["path"][0]["timestamp"],
                "entry_price": filled["entry_price"],
                "exit_date": day_text,
                "exit_timestamp": filled["exit_timestamp"],
                "exit_price": filled["exit_price"],
                "exit_reason": filled["exit_reason"],
                "stop_price": filled["stop_price"],
                "held_contract": contract,
                "gross_pnl_points": gross,
                "cost_points": cost_points,
                "net_pnl_points": net,
                "net_pnl_twd": net * point_value,
                "winning": net > 0,
                **extra,
            }
        )
        periods.append({"date": day_text, "position": "short", "reason": "entry", **extra})

    nets = [trade["net_pnl_points"] for trade in trades]
    total = sum(nets)
    best = max(nets) if nets else None
    exit_reasons: dict[str, int] = {}
    for trade in trades:
        exit_reasons[trade["exit_reason"]] = exit_reasons.get(trade["exit_reason"], 0) + 1
    by_year: dict[str, dict[str, float]] = {}
    for trade in trades:
        bucket = by_year.setdefault(trade["entry_date"][:4], {"round_trips": 0, "net_pnl_points": 0.0})
        bucket["round_trips"] += 1
        bucket["net_pnl_points"] += trade["net_pnl_points"]
    metrics = {
        "round_trips": len(trades),
        "long_round_trips": 0,
        "short_round_trips": len(trades),
        "gross_pnl_points": sum(trade["gross_pnl_points"] for trade in trades),
        "total_cost_points": sum(trade["cost_points"] for trade in trades),
        "net_pnl_points": total,
        "total_pnl_points": total,
        "total_pnl_twd_per_contract": total * point_value,
        "largest_winner_pnl_points": best,
        "net_without_largest_winner_points": total - best if best is not None else None,
        "winning_trades": sum(trade["winning"] for trade in trades),
        "win_rate": (sum(trade["winning"] for trade in trades) / len(trades)) if trades else None,
        "exit_reasons": exit_reasons,
        "net_pnl_points_by_year": by_year,
        "signals_detected": signals_detected,
        "events_skipped": skips,
        "opening_weakness_exclusion_days": exclusion_days,
        "settlement_days_in_calendar": len(settlement_days),
        "signal_days_available": len(signal),
        "cash_observations": sum(period["position"] == "cash" for period in periods),
        "end_of_day_position": 0,
    }
    return {
        "metrics": metrics,
        "parameters": {**parameters, "cost_points_per_side": cost, "point_value_twd": point_value},
        "round_trip_log": trades,
        "period_log": periods,
        "sample": {
            "start": evaluation_start.isoformat(),
            "end": evaluation_end.isoformat(),
            "observations": sum(evaluation_start <= _day(day) <= evaluation_end for day in signal),
        },
        "integrity": {
            "regime_gate_configured": False,
            "signal_information_cutoff": "close_of_the_signal_bar_and_prior_complete_day_closes_only",
            "entry": "open_of_the_next_minute_bar",
            "future_observations_used": 0,
            "stop_evaluated_on_minute_extremes": True,
            "closed_gap_fill": "bar_open_after_entry_bar",
            "overnight_exposure": False,
            "end_of_day_position": 0,
            "daily_series": "tx_day_session_front_series_highest_volume_contract",
            "settlement_calendar": "first_trading_day_on_or_after_third_wednesday",
        },
        "warnings": [
            "Research-only engine; it is unavailable to Agent Signal and Go Runtime trading paths",
            "The daily moving average uses the TX front series; contract rolls enter the average unadjusted",
        ],
    }
