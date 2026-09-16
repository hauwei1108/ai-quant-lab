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


def _evaluate_full_session_trend_stop(
    *,
    day_series: list[dict[str, Any]],
    regime_tags: list[dict[str, Any]],
    day_contract_rows: list[dict[str, Any]],
    night_contract_rows: list[dict[str, Any]],
    parameters: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    coverage_windows: list[dict[str, Any]],
    fixed_stop_points: int = 1200,
    cost_points_per_side: float | None = None,
) -> dict[str, Any]:
    """Count complete stop-evaluable episodes without return or PnL metrics."""

    expected = {
        "fast_window": 20,
        "slow_window": 120,
        "maximum_holding_trading_days": 20,
        "minimum_trading_days_to_expiry": 3,
        "fixed_stop_points": fixed_stop_points,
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
    stop_points = float(fixed_stop_points)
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
    trades: list[dict[str, Any]] = []
    actual_entry_date: date | None = None
    actual_entry_session = ""

    def complete_episode(reason: str, exit_price: float, session_name: str) -> None:
        nonlocal position_open, held_contract, entry_price, stop_price
        nonlocal entry_signal_date, holding_days, complete_episodes
        nonlocal stop_latched, reset_seen_after_stop, stop_exits
        nonlocal signal_exit_episodes, maximum_holding_exit_episodes
        if not position_open or entry_signal_date is None:
            raise FullSessionTrendStopError(
                "full_session_trend_stop_state_invalid",
                "Episode exit has no open position",
            )
        if cost_points_per_side is not None:
            assert entry_price is not None and actual_entry_date is not None
            gross = exit_price - entry_price
            trades.append({"signal_date": entry_signal_date.isoformat(), "entry_date": actual_entry_date.isoformat(), "exit_date": trading_day.isoformat(), "entry_session": actual_entry_session, "exit_session": session_name, "date_basis": "exchange_trading_date", "contract": held_contract, "direction": "long", "entry_price": entry_price, "exit_price": exit_price, "gross_pnl_points": gross, "total_cost_points": 2 * cost_points_per_side, "net_pnl_points": gross - 2 * cost_points_per_side, "exit_reason": reason, "holding_trading_days": holding_days, "stop_points": stop_points, "gap_loss_overrun_points": max(0.0, -gross - stop_points) if reason == "stop" else 0.0})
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

    def execute_pending(session: dict[str, float], session_name: str) -> None:
        nonlocal pending_action, position_open, held_contract, entry_price
        nonlocal stop_price, entry_signal_date, holding_days, rearmed_entries
        nonlocal actual_entry_date, actual_entry_session
        if pending_action is None:
            return
        if pending_action["action"] == "exit":
            complete_episode(str(pending_action["reason"]), float(session["open"]), session_name)
        else:
            if position_open:
                raise FullSessionTrendStopError(
                    "full_session_trend_stop_state_invalid",
                    "Entry attempted while a position is already open",
                )
            position_open = True
            held_contract = str(pending_action["contract"])
            entry_price = float(session["open"])
            actual_entry_date, actual_entry_session = trading_day, session_name
            stop_price = entry_price - stop_points
            entry_signal_date = pending_action["signal_date"]
            holding_days = 0
            rearmed_entries += int(bool(pending_action.get("rearmed")))
        pending_action = None

    def evaluate_stop(session: dict[str, float], session_name: str) -> None:
        nonlocal closed_gap_stop_exits, planned_loss_overrun_observations
        if not position_open:
            return
        assert stop_price is not None
        if session["open"] <= stop_price:
            closed_gap_stop_exits += 1
            planned_loss_overrun_observations += int(session["open"] < stop_price)
            complete_episode("stop", float(session["open"]), session_name)
        elif session["low"] <= stop_price:
            complete_episode("stop", stop_price, session_name)

    for index in range(slow - 1, len(day_series)):
        trading_day = dates[index]
        if trading_day > evaluation_end:
            break
        day_text = trading_day.isoformat()
        selected_contract = str(day_series[index].get("contract") or "")
        day_session_processed = False

        # FinMind after_market date D is the night BEFORE day D, attributed
        # to the same exchange trading date. A day-D closing signal can first
        # act in night D+1; processing night D after day D leaks future data.
        if pending_action is not None:
            pending_contract = str(pending_action["contract"])
            night_session = _validate_session(night_map.get((day_text, pending_contract)))
            if night_session is not None:
                execute_pending(night_session, "night")
                evaluate_stop(night_session, "night")
        elif position_open:
            assert held_contract is not None
            night_session = _validate_session(night_map.get((day_text, held_contract)))
            if night_session is not None:
                evaluate_stop(night_session, "night")

        if pending_action is not None:
            pending_contract = str(pending_action["contract"])
            day_session = _validate_session(day_map.get((day_text, pending_contract)))
            if day_session is not None:
                execute_pending(day_session, "day")
                evaluate_stop(day_session, "day")
                day_session_processed = True

        if position_open and not day_session_processed:
            assert held_contract is not None
            day_session = _validate_session(day_map.get((day_text, held_contract)))
            if day_session is None:
                missing_required_session_segments += 1
            else:
                evaluate_stop(day_session, "day")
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
        # Unavailable classification is not evidence that the completed
        # trend reset. Otherwise a missing observation re-enables new risk.
        completed_regime_reset = (
            tag.get("direction") in {"Bear", "Sideway"}
            and tag.get("volatility") in {"Low", "Normal", "High"}
        )
        if stop_latched and (completed_regime_reset or fast_ma <= slow_ma):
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


    incomplete_open_positions = int(position_open)
    incomplete_pending_actions = int(pending_action is not None)
    result = {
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

    if cost_points_per_side is not None:
        values = [item["net_pnl_points"] for item in trades]
        total = sum(values)
        best = max(values) if values else None
        result["performance_metrics_calculated"] = True
        result["round_trip_log"] = trades
        result["metrics"] = {"round_trips": len(trades), "long_round_trips": len(trades), "short_round_trips": 0, "gross_pnl_points": sum(item["gross_pnl_points"] for item in trades), "total_cost_points": 2 * cost_points_per_side * len(trades), "net_pnl_points": total, "net_without_largest_winner_points": total - best if best is not None else None, "largest_winner_pnl_points": best, "planned_loss_overrun_observations": planned_loss_overrun_observations, "incomplete_open_positions": incomplete_open_positions}
        result["warnings"] = ["Exchange trading date: night precedes day. Historical session OHLC execution model; gaps fill at the next session open. Unfinished positions are disclosed and excluded from complete-trade metrics. No independent OOS, Paper or Live authority."]
    return result


def evaluate_full_session_trend_stop_coverage(**inputs: Any) -> dict[str, Any]:
    """Retain the original 1,200-point coverage-only contract."""
    return _evaluate_full_session_trend_stop(**inputs, fixed_stop_points=1200)


def validate_tmf_bull_paper_subject(hypothesis: dict[str, Any], config: dict[str, Any]) -> None:
    """Check the frozen study before the caller opens any market dataset."""
    market, risk, sample = hypothesis.get("market", {}), hypothesis.get("risk", {}), hypothesis.get("sample_plan", {})
    required = {"engine_id":"tmf-bull-slow-trend-paper-multiday", "product":"TMF", "session":"full_session_multi_day", "status":"frozen", "mode":"research", "point_value_twd":10, "fixed_stop_points":584, "planned_loss_twd_per_contract":6000}
    dates = {"start_date":"data_start", "evaluation_start_date":"evaluation_start", "evaluation_end_date":"evaluation_end", "end_date":"evaluation_end"}
    if (hypothesis.get("hypothesis_id") != "tmf-bull-slow-trend-paper-stop" or hypothesis.get("version") != "0.3.0"
            or market.get("product") != "TMF" or market.get("session") != "full_session_multi_day"
            or risk.get("planned_loss_twd") != 6000 or risk.get("stress_round_trip_cost_twd") != 160 or risk.get("maximum_contracts") != 1
            or any(config.get(key) != value for key, value in required.items())
            or any(str(config.get(key)) != str(sample.get(value)) for key, value in dates.items())
            or config.get("final_unseen_history") != sample.get("final_unseen_history")
            or _day(config.get("end_date")) >= _day(sample.get("final_unseen_history", {}).get("start"))):
        raise FullSessionTrendStopError("paper_trend_contract_invalid", "Paper trend requires the declared TMF exposure, 584-point stop, TWD 6,000 plan and pre-holdout window")


def evaluate_tmf_bull_trend_paper(**inputs: Any) -> dict[str, Any]:
    """Evaluate the predeclared 584-point / TWD 6,000 Paper experiment."""
    cost = inputs.get("cost_points_per_side")
    if isinstance(cost, bool) or cost not in (6, 8):
        raise FullSessionTrendStopError("paper_trend_cost_invalid", "Frozen Paper experiment costs must be 6 or 8 points per side")
    return _evaluate_full_session_trend_stop(**inputs, fixed_stop_points=584)
