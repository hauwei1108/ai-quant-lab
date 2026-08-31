"""Coverage-only state machine for a Bull slow trend with full-session stop."""

from __future__ import annotations

from datetime import date
import math
from typing import Any


class FullSessionTrendStopError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise FullSessionTrendStopError(
            "full_session_trend_stop_date_invalid",
            "Full-session trend-stop input contains an invalid date",
        ) from exc


def _validate_session(row: dict[str, Any] | None) -> dict[str, float] | None:
    if not isinstance(row, dict):
        return None
    try:
        values = {key: float(row[key]) for key in ("open", "high", "low", "close")}
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    if (
        not all(math.isfinite(value) and value > 0 for value in values.values())
        or values["high"] < max(values["open"], values["close"])
        or values["low"] > min(values["open"], values["close"])
        or values["low"] > values["high"]
    ):
        return None
    return values


def evaluate_full_session_trend_stop_coverage(
    *,
    day_series: list[dict[str, Any]],
    regime_tags: list[dict[str, Any]],
    day_contract_rows: list[dict[str, Any]],
    night_contract_rows: list[dict[str, Any]],
    parameters: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    coverage_windows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Count complete stop-evaluable episodes without return or PnL metrics."""

    expected = {
        "fast_window": 20,
        "slow_window": 120,
        "maximum_holding_trading_days": 20,
        "minimum_trading_days_to_expiry": 3,
        "fixed_stop_points": 1200,
        "entry_timing": "next_tradable_session_open_after_completed_day_signal",
        "stop_active_sessions": ["day", "night"],
        "closed_gap_fill": "next_tradable_session_open",
        "trailing_stop": "forbidden",
        "take_profit": "forbidden",
        "stop_rearm": "reset_required_before_new_entry",
        "reset_condition": "completed_Regime_not_Bull_or_fast_not_above_slow",
    }
    if parameters != expected:
        raise FullSessionTrendStopError(
            "full_session_trend_stop_parameters_invalid",
            "Full-session trend-stop parameters do not match the frozen rule",
        )
    if len(day_series) != len(regime_tags):
        raise FullSessionTrendStopError(
            "full_session_trend_stop_regime_alignment_invalid",
            "Regime tags do not align with daily observations",
        )
    dates = [_day(row.get("date")) for row in day_series]
    if any(current <= previous for previous, current in zip(dates, dates[1:])):
        raise FullSessionTrendStopError(
            "full_session_trend_stop_series_order_invalid",
            "Daily observations must be unique and increasing",
        )
    day_map = {
        (str(row.get("date")), str(row.get("contract"))): row
        for row in day_contract_rows
    }
    night_map = {
        (str(row.get("date")), str(row.get("contract"))): row
        for row in night_contract_rows
    }
    if len(day_map) != len(day_contract_rows) or len(night_map) != len(night_contract_rows):
        raise FullSessionTrendStopError(
            "full_session_trend_stop_session_duplicate",
            "Explicit session input contains duplicate date-contract rows",
        )
    closes = []
    for row in day_series:
        try:
            close = float(row["close"])
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise FullSessionTrendStopError(
                "full_session_trend_stop_close_invalid",
                "Daily close input is invalid",
            ) from exc
        if not math.isfinite(close) or close <= 0:
            raise FullSessionTrendStopError(
                "full_session_trend_stop_close_invalid",
                "Daily close input is invalid",
            )
        closes.append(close)

    windows = {
        str(item["name"]): (_day(item["start"]), _day(item["end"]))
        for item in coverage_windows
    }
    window_counts = {name: 0 for name in windows}
    fast = 20
    slow = 120
    maximum_holding = 20
    minimum_expiry = 3
    stop_points = 1200.0
    position_open = False
    held_contract: str | None = None
    entry_price: float | None = None
    stop_price: float | None = None
    entry_signal_date: date | None = None
    holding_days = 0
    pending_action: dict[str, Any] | None = None
    stop_latched = False
    reset_seen_after_stop = False
    complete_episodes = 0
    stop_exits = 0
    closed_gap_stop_exits = 0
    planned_loss_overrun_observations = 0
    reset_observations = 0
    blocked_immediate_reentries = 0
    missing_required_session_segments = 0
    contract_substitutions = 0
    expiry_unsafe_entries = 0
    signal_exit_episodes = 0
    maximum_holding_exit_episodes = 0
    rearmed_entries = 0

    def complete_episode(reason: str) -> None:
        nonlocal position_open, held_contract, entry_price, stop_price
        nonlocal entry_signal_date, holding_days, complete_episodes
        nonlocal stop_latched, reset_seen_after_stop, stop_exits
        nonlocal signal_exit_episodes, maximum_holding_exit_episodes
        if not position_open or entry_signal_date is None:
            raise FullSessionTrendStopError(
                "full_session_trend_stop_state_invalid",
                "Episode exit has no open position",
            )
        complete_episodes += 1
        for name, (window_start, window_end) in windows.items():
            if window_start <= entry_signal_date <= window_end:
                window_counts[name] += 1
        if reason == "stop":
            stop_exits += 1
            stop_latched = True
            reset_seen_after_stop = False
        else:
            signal_exit_episodes += 1
            maximum_holding_exit_episodes += int(reason == "maximum_holding")
        position_open = False
        held_contract = None
        entry_price = None
        stop_price = None
        entry_signal_date = None
        holding_days = 0

    def execute_pending(session: dict[str, float]) -> None:
        nonlocal pending_action, position_open, held_contract, entry_price
        nonlocal stop_price, entry_signal_date, holding_days, rearmed_entries
        if pending_action is None:
            return
        if pending_action["action"] == "exit":
            complete_episode(str(pending_action["reason"]))
        else:
            if position_open:
                raise FullSessionTrendStopError(
                    "full_session_trend_stop_state_invalid",
                    "Entry attempted while a position is already open",
                )
            position_open = True
            held_contract = str(pending_action["contract"])
            entry_price = float(session["open"])
            stop_price = entry_price - stop_points
            entry_signal_date = pending_action["signal_date"]
            holding_days = 0
            rearmed_entries += int(bool(pending_action.get("rearmed")))
        pending_action = None

    def evaluate_stop(session: dict[str, float]) -> None:
        nonlocal closed_gap_stop_exits, planned_loss_overrun_observations
        if not position_open:
            return
        assert stop_price is not None
        if session["open"] <= stop_price:
            closed_gap_stop_exits += 1
            planned_loss_overrun_observations += int(session["open"] < stop_price)
            complete_episode("stop")
        elif session["low"] <= stop_price:
            complete_episode("stop")

    for index in range(slow - 1, len(day_series)):
        trading_day = dates[index]
        day_text = trading_day.isoformat()
        selected_contract = str(day_series[index].get("contract") or "")
        day_session_processed = False

        if pending_action is not None:
            pending_contract = str(pending_action["contract"])
            day_session = _validate_session(day_map.get((day_text, pending_contract)))
            if day_session is not None:
                execute_pending(day_session)
                evaluate_stop(day_session)
                day_session_processed = True

        if position_open and not day_session_processed:
            assert held_contract is not None
            day_session = _validate_session(day_map.get((day_text, held_contract)))
            if day_session is None:
                missing_required_session_segments += 1
            else:
                evaluate_stop(day_session)
                if position_open:
                    holding_days += 1

        fast_ma = sum(closes[index - fast + 1 : index + 1]) / fast
        slow_ma = sum(closes[index - slow + 1 : index + 1]) / slow
        tag = regime_tags[index]
        signal_valid = (
            tag.get("direction") == "Bull"
            and tag.get("volatility") in {"Low", "Normal", "High"}
            and fast_ma > slow_ma
        )
        if stop_latched and not signal_valid:
            stop_latched = False
            reset_seen_after_stop = True
            reset_observations += 1

        if evaluation_start <= trading_day <= evaluation_end:
            expiry_safe = (
                day_series[index].get("trading_days_to_last_trading_day") is not None
                and int(day_series[index]["trading_days_to_last_trading_day"])
                > minimum_expiry
            )
            if position_open and pending_action is None:
                reason = None
                if selected_contract != held_contract:
                    reason = "contract_change"
                elif not expiry_safe:
                    reason = "expiry"
                elif not signal_valid:
                    reason = "signal"
                elif holding_days >= maximum_holding:
                    reason = "maximum_holding"
                if reason is not None:
                    pending_action = {
                        "action": "exit",
                        "reason": reason,
                        "contract": held_contract,
                    }
            elif (
                not position_open
                and pending_action is None
                and signal_valid
            ):
                if stop_latched:
                    blocked_immediate_reentries += 1
                elif not expiry_safe:
                    expiry_unsafe_entries += 1
                else:
                    pending_action = {
                        "action": "entry",
                        "contract": selected_contract,
                        "signal_date": trading_day,
                        "rearmed": reset_seen_after_stop,
                    }
                    reset_seen_after_stop = False

        if pending_action is not None:
            pending_contract = str(pending_action["contract"])
            night_session = _validate_session(night_map.get((day_text, pending_contract)))
            if night_session is not None:
                execute_pending(night_session)
                evaluate_stop(night_session)
        elif position_open:
            assert held_contract is not None
            night_session = _validate_session(night_map.get((day_text, held_contract)))
            if night_session is not None:
                evaluate_stop(night_session)

    incomplete_open_positions = int(position_open)
    incomplete_pending_actions = int(pending_action is not None)
    return {
        "complete_round_trips": complete_episodes,
        "window_round_trips": window_counts,
        "stop_exits": stop_exits,
        "normal_session_stop_exits": stop_exits - closed_gap_stop_exits,
        "closed_gap_stop_exits": closed_gap_stop_exits,
        "planned_loss_overrun_observations": planned_loss_overrun_observations,
        "signal_exit_episodes": signal_exit_episodes,
        "maximum_holding_exit_episodes": maximum_holding_exit_episodes,
        "reset_observations": reset_observations,
        "rearmed_entries": rearmed_entries,
        "blocked_immediate_reentries": blocked_immediate_reentries,
        "missing_required_session_segments": missing_required_session_segments,
        "contract_substitutions": contract_substitutions,
        "expiry_unsafe_entry_observations": expiry_unsafe_entries,
        "incomplete_open_positions": incomplete_open_positions,
        "incomplete_pending_actions": incomplete_pending_actions,
        "performance_metrics_calculated": False,
        "signal_generated": False,
        "future_session_observations_used": 0,
    }
