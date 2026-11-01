"""Research-only night-session continuation after the US cash open on TX/TMF.

For each TAIFEX night session (keyed by its opening calendar date D, 15:00 to
05:00 Taipei) on which the US cash market trades on D, the US open U is 09:30
New York converted to Taipei time (21:30 under US daylight saving time,
22:30 otherwise). Minute bars are stamped at their end, so the bar stamped U
closes at the US open and the bar stamped U + observation_minutes closes the
observation window. The move r = observation close / reference close - 1 is
compared, by absolute size, with the prior ``lookback_nights`` valid nights
(strictly-less share, current night excluded). A large enough move is
followed in its own direction from the open of the next bar to the close of
the last night bar (05:00), unless the protective stop fills first. The signal
always comes from TX bars; the executed product's bars price the trade.
Results grant no Strategy, Paper, Risk, Broker or Live authority.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
import math
from typing import Any

ENGINE_ID = "tx-night-us-open-continuation-intraday"
ENGINE_VERSION = "1.0.0"
TAIPEI = timezone(timedelta(hours=8))
PARAMETER_KEYS = {
    "us_open_clock",
    "observation_minutes",
    "lookback_nights",
    "magnitude_percentile",
    "directions",
    "exit",
    "protective_stop_points",
}
EXIT_SESSION_CLOSE = "night_session_close"
EXIT_STOP = "stop_loss"
NON_COUNTED_REASONS = {"us_market_closed", "move_not_large", "move_zero"}


class NightUsOpenError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise NightUsOpenError("night_us_open_date_invalid", "Night date is invalid") from exc


def _finite(value: Any, code: str, message: str) -> float:
    if isinstance(value, bool):
        raise NightUsOpenError(code, message)
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise NightUsOpenError(code, message) from exc
    if not math.isfinite(result):
        raise NightUsOpenError(code, message)
    return result


def _positive_int(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise NightUsOpenError("night_us_open_parameters_invalid", "Parameter must be a positive integer")
    return value


def validate_parameters(parameters: Any) -> dict[str, Any]:
    if not isinstance(parameters, dict) or set(parameters) != PARAMETER_KEYS:
        raise NightUsOpenError("night_us_open_parameters_invalid", "Hypothesis parameters must contain exactly the frozen keys")
    if parameters["us_open_clock"] != "new_york_0930":
        raise NightUsOpenError("night_us_open_parameters_invalid", "US open clock must be 09:30 New York")
    if parameters["directions"] != ["long", "short"]:
        raise NightUsOpenError("night_us_open_parameters_invalid", "Both directions are traded")
    if parameters["exit"] != EXIT_SESSION_CLOSE:
        raise NightUsOpenError("night_us_open_parameters_invalid", "Exit must be the night-session close")
    observation = _positive_int(parameters["observation_minutes"])
    if observation > 300:
        raise NightUsOpenError("night_us_open_parameters_invalid", "Observation window must end well before the night close")
    _positive_int(parameters["lookback_nights"])
    percentile = _finite(parameters["magnitude_percentile"], "night_us_open_parameters_invalid", "Percentile must be finite")
    if not 0.0 < percentile < 1.0:
        raise NightUsOpenError("night_us_open_parameters_invalid", "Magnitude percentile must satisfy 0 < p < 1")
    stop = _finite(parameters["protective_stop_points"], "night_us_open_parameters_invalid", "Stop must be finite")
    if stop <= 0:
        raise NightUsOpenError("night_us_open_parameters_invalid", "Stop must be positive")
    return parameters


def validate_hypothesis(hypothesis: dict[str, Any]) -> dict[str, Any]:
    if hypothesis.get("engine_id") != ENGINE_ID:
        raise NightUsOpenError("night_us_open_engine_invalid", "Hypothesis is not bound to this engine")
    if hypothesis.get("regime_spec") is not None or hypothesis.get("regime_eligibility") is not None:
        raise NightUsOpenError("night_us_open_regime_forbidden", "Night US-open engine has no Regime gate")
    return validate_parameters(hypothesis.get("parameters"))


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def us_daylight_saving(day: date) -> bool:
    """US DST rule since 2007: second Sunday of March to first Sunday of November.

    ``day`` is the New York calendar date of the 09:30 open; the switch happens
    at 02:00 local on the Sunday, so the whole Sunday-to-Saturday week after a
    switch uses the new offset at 09:30.
    """
    return _nth_sunday(day.year, 3, 2) <= day < _nth_sunday(day.year, 11, 1)


def us_open_taipei(day: date) -> datetime:
    """09:30 New York on ``day`` expressed in Taipei time (UTC+8, no DST)."""
    clock = time(21, 30) if us_daylight_saving(day) else time(22, 30)
    return datetime.combine(day, clock, tzinfo=TAIPEI)


def _night_bars(night_days: list[dict[str, Any]], code: str) -> dict[date, dict[str, dict[str, Any]]]:
    nights: dict[date, dict[str, dict[str, Any]]] = {}
    for night in night_days:
        key = _day(night.get("date"))
        if key in nights:
            raise NightUsOpenError(code, "Night sessions must be unique")
        bars: dict[str, dict[str, Any]] = {}
        for bar in night.get("bars") or []:
            prices = {field: _finite(bar.get(field), code, f"Night bar {field} is invalid") for field in ("open", "high", "low", "close")}
            if min(prices.values()) <= 0 or not prices["low"] <= min(prices["open"], prices["close"]) <= max(prices["open"], prices["close"]) <= prices["high"]:
                raise NightUsOpenError(code, "Night bar prices are inconsistent")
            contract = bar.get("contract_date")
            bars[str(bar.get("timestamp"))] = {**prices, "timestamp": str(bar.get("timestamp")), "contract": None if contract in (None, "") else str(contract)}
        if bars:
            nights[key] = bars
    return nights


def _percentile_rank(prior: list[float], current: float) -> float:
    return sum(value < current for value in prior) / len(prior)


def evaluate(
    *,
    signal_nights: list[dict[str, Any]],
    execution_nights: list[dict[str, Any]] | None,
    us_trading_dates: list[str],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> dict[str, Any]:
    parameters = validate_hypothesis(hypothesis)
    signal = _night_bars(signal_nights, "night_us_open_signal_bar_invalid")
    execution = signal if execution_nights is None else _night_bars(execution_nights, "night_us_open_execution_bar_invalid")
    if not signal:
        raise NightUsOpenError("night_us_open_signal_missing", "Signal night minute bars are required")
    us_days = {_day(value) for value in us_trading_dates}
    if not us_days:
        raise NightUsOpenError("night_us_open_calendar_missing", "US trading dates are required")
    evaluation_start = _day(config.get("evaluation_start_date"))
    evaluation_end = _day(config.get("evaluation_end_date"))
    if evaluation_end < evaluation_start:
        raise NightUsOpenError("night_us_open_config_invalid", "Evaluation window is reversed")
    cost = _finite(config.get("cost_points_per_side"), "night_us_open_config_invalid", "Cost must be finite")
    point_value = _finite(config.get("point_value_twd"), "night_us_open_config_invalid", "Point value must be finite")
    if cost < 0 or point_value <= 0:
        raise NightUsOpenError("night_us_open_config_invalid", "Cost and point value must be non-negative and positive")
    observation = int(parameters["observation_minutes"])
    lookback = int(parameters["lookback_nights"])
    threshold = float(parameters["magnitude_percentile"])
    stop_points = float(parameters["protective_stop_points"])

    history: list[float] = []
    trades: list[dict[str, Any]] = []
    periods: list[dict[str, Any]] = []
    skips: dict[str, int] = {}
    events_detected = 0
    us_closed = 0
    for night_day in sorted(signal):
        bars = signal[night_day]
        open_at = us_open_taipei(night_day)
        reference_stamp = open_at.isoformat()
        observation_stamp = (open_at + timedelta(minutes=observation)).isoformat()
        entry_stamp = (open_at + timedelta(minutes=observation + 1)).isoformat()
        session_close = datetime.combine(night_day + timedelta(days=1), time(5, 0), tzinfo=TAIPEI)
        in_window = evaluation_start <= night_day <= evaluation_end
        if night_day not in us_days:
            if in_window:
                us_closed += 1
                periods.append({"date": night_day.isoformat(), "position": "cash", "reason": "us_market_closed"})
            continue
        reference = bars.get(reference_stamp)
        observed = bars.get(observation_stamp)
        if reference is None or observed is None:
            if in_window:
                skips["signal_bar_missing"] = skips.get("signal_bar_missing", 0) + 1
                periods.append({"date": night_day.isoformat(), "position": "cash", "reason": "signal_bar_missing"})
            continue
        move = observed["close"] / reference["close"] - 1.0
        magnitude = abs(move)
        prior = history[-lookback:] if len(history) >= lookback else None
        history.append(magnitude)
        if not in_window:
            continue
        extra = {
            "signal_date": night_day.isoformat(),
            "us_open_taipei": reference_stamp,
            "reference_close": reference["close"],
            "observation_close": observed["close"],
            "move": move,
            "signal_contract": reference["contract"],
        }
        if prior is None:
            skips["lookback_history_insufficient"] = skips.get("lookback_history_insufficient", 0) + 1
            periods.append({"date": night_day.isoformat(), "position": "cash", "reason": "lookback_history_insufficient", **extra})
            continue
        rank = _percentile_rank(prior, magnitude)
        extra["percentile_rank"] = rank
        if rank < threshold:
            periods.append({"date": night_day.isoformat(), "position": "cash", "reason": "move_not_large", **extra})
            continue
        if move == 0:
            periods.append({"date": night_day.isoformat(), "position": "cash", "reason": "move_zero", **extra})
            continue
        events_detected += 1
        direction = "long" if move > 0 else "short"
        exec_bars = execution.get(night_day)
        if exec_bars is None:
            skips["execution_night_missing"] = skips.get("execution_night_missing", 0) + 1
            periods.append({"date": night_day.isoformat(), "position": "cash", "reason": "execution_night_missing", **extra})
            continue
        path = sorted((bar for stamp, bar in exec_bars.items() if entry_stamp <= stamp <= session_close.isoformat()), key=lambda bar: bar["timestamp"])
        if not path or path[0]["timestamp"] != entry_stamp or path[-1]["timestamp"] != session_close.isoformat():
            skips["execution_bar_missing"] = skips.get("execution_bar_missing", 0) + 1
            periods.append({"date": night_day.isoformat(), "position": "cash", "reason": "execution_bar_missing", **extra})
            continue
        contract = path[0]["contract"]
        if reference["contract"] != observed["contract"] or (contract is not None and reference["contract"] is not None and contract != reference["contract"]):
            skips["night_contract_mismatch"] = skips.get("night_contract_mismatch", 0) + 1
            periods.append({"date": night_day.isoformat(), "position": "cash", "reason": "night_contract_mismatch", **extra})
            continue
        if any(bar["contract"] != contract for bar in path):
            raise NightUsOpenError("night_us_open_roll_while_held", "Execution contract changed inside one night session")
        sign = 1 if direction == "long" else -1
        entry_price = path[0]["open"]
        stop_price = entry_price - sign * stop_points
        exit_price = path[-1]["close"]
        exit_reason = EXIT_SESSION_CLOSE
        exit_stamp = path[-1]["timestamp"]
        for position, bar in enumerate(path):
            touched = bar["low"] <= stop_price if sign == 1 else bar["high"] >= stop_price
            if touched:
                gap = position > 0 and (bar["open"] <= stop_price if sign == 1 else bar["open"] >= stop_price)
                exit_price = bar["open"] if gap else stop_price
                exit_reason = EXIT_STOP
                exit_stamp = bar["timestamp"]
                break
        gross = sign * (exit_price - entry_price)
        cost_points = 2.0 * cost
        net = gross - cost_points
        trades.append(
            {
                "direction": direction,
                "entry_date": night_day.isoformat(),
                "entry_timestamp": entry_stamp,
                "entry_price": entry_price,
                "exit_date": night_day.isoformat(),
                "exit_timestamp": exit_stamp,
                "exit_price": exit_price,
                "exit_reason": exit_reason,
                "stop_price": stop_price,
                "held_contract": contract,
                "gross_pnl_points": gross,
                "cost_points": cost_points,
                "net_pnl_points": net,
                "net_pnl_twd": net * point_value,
                "winning": net > 0,
                **extra,
            }
        )
        periods.append({"date": night_day.isoformat(), "position": direction, "reason": "entry", **extra})

    nets = [trade["net_pnl_points"] for trade in trades]
    total = sum(nets)
    best = max(nets) if nets else None
    exit_reasons: dict[str, int] = {}
    for trade in trades:
        exit_reasons[trade["exit_reason"]] = exit_reasons.get(trade["exit_reason"], 0) + 1
    metrics = {
        "round_trips": len(trades),
        "long_round_trips": sum(trade["direction"] == "long" for trade in trades),
        "short_round_trips": sum(trade["direction"] == "short" for trade in trades),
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
        "events_detected": events_detected,
        "events_skipped": skips,
        "us_market_closed_nights": us_closed,
        "signal_nights_available": len(signal),
        "cash_observations": sum(period["position"] == "cash" for period in periods),
        "end_of_session_open_positions": 0,
    }
    return {
        "metrics": metrics,
        "parameters": {**parameters, "cost_points_per_side": cost, "point_value_twd": point_value},
        "round_trip_log": trades,
        "period_log": periods,
        "sample": {
            "start": evaluation_start.isoformat(),
            "end": evaluation_end.isoformat(),
            "observations": sum(evaluation_start <= day <= evaluation_end for day in signal),
        },
        "integrity": {
            "regime_gate_configured": False,
            "signal_information_cutoff": "close_of_the_bar_ending_us_open_plus_observation_minutes_percentile_over_prior_nights_only",
            "entry": "open_of_the_next_minute_bar",
            "future_observations_used": 0,
            "stop_evaluated_on_minute_extremes": True,
            "closed_gap_fill": "bar_open_after_entry_bar",
            "overnight_exposure": False,
            "position_after_session": 0,
            "us_calendar": "dates_present_in_official_us_close_data",
            "us_open_clock": "09:30_new_york_us_dst_rule_since_2007",
        },
        "warnings": [
            "Research-only engine; it is unavailable to Agent Signal and Go Runtime trading paths",
            "Night minute bars are FinMind tick-derived (research evidence only); quiet minutes up to 60 are filled from the prior close",
            "The US trading calendar is taken from the dates present in the official US close data",
        ],
    }
