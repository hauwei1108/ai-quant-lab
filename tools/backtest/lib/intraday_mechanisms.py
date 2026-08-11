from __future__ import annotations

import math
import statistics
from datetime import time
from typing import Any


class IntradayMechanismError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _clock(value: str) -> time:
    try:
        hour, minute = (int(part) for part in value.split(":"))
        return time(hour, minute)
    except (TypeError, ValueError) as exc:
        raise IntradayMechanismError(
            "intraday_mechanism_invalid",
            "Intraday mechanism contains an invalid time",
        ) from exc


def _bar_clock(bar: dict[str, Any]) -> time:
    try:
        return time.fromisoformat(str(bar["timestamp"])[11:19])
    except (KeyError, ValueError) as exc:
        raise IntradayMechanismError(
            "intraday_market_data_invalid",
            "Intraday minute timestamp is invalid",
        ) from exc


def _directional_efficiency(bars: list[dict[str, Any]]) -> float:
    closes = [float(item["close"]) for item in bars]
    travelled = sum(abs(current - previous) for previous, current in zip(closes, closes[1:]))
    if travelled == 0:
        return 0.0
    return abs(closes[-1] - closes[0]) / travelled


def _drawdown(returns: list[float]) -> float:
    equity = 1.0
    peak = 1.0
    worst = 0.0
    for value in returns:
        equity *= 1 + value
        peak = max(peak, equity)
        worst = min(worst, equity / peak - 1)
    return worst


def _percentile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    if not ordered:
        raise IntradayMechanismError(
            "intraday_reference_missing",
            "Intraday percentile reference is empty",
        )
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def _atr_at(bars: list[dict[str, Any]], end_index: int, lookback: int) -> float:
    start = end_index - lookback + 1
    if start < 0:
        return 0.0
    ranges: list[float] = []
    for index in range(start, end_index + 1):
        bar = bars[index]
        previous_close = float(bars[index - 1]["close"]) if index > 0 else float(bar["open"])
        high = float(bar["high"])
        low = float(bar["low"])
        ranges.append(max(high - low, abs(high - previous_close), abs(low - previous_close)))
    return statistics.mean(ranges)


def _validate(hypothesis: dict[str, Any], config: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    parameters = hypothesis.get("parameters")
    if not isinstance(parameters, dict):
        raise IntradayMechanismError(
            "intraday_mechanism_invalid",
            "Intraday mechanism parameters are missing",
        )
    mechanism = parameters.get("mechanism")
    mechanism_parameters = parameters.get("mechanism_parameters")
    common = parameters.get("common")
    mechanism_declaration_valid = bool(
        isinstance(mechanism_parameters, dict)
        and (
            mechanism == "compression_breakout_continuation"
            or mechanism == "failed_breakout_reversal"
            and mechanism_parameters.get("reentry_inside_balance_required") is True
            or mechanism == "trend_pullback_continuation"
            and mechanism_parameters.get("resume_confirmation")
            == "close_beyond_preceding_bar_extreme"
            or mechanism == "overnight_aligned_day_breakout_continuation"
            and mechanism_parameters.get("require_opening_return_same_direction") is True
            and mechanism_parameters.get("trigger")
            == "first_close_beyond_opening_range_in_overnight_direction"
            or mechanism == "overnight_rejection_day_reversal"
            and mechanism_parameters.get("require_opening_return_opposite_direction") is True
            and mechanism_parameters.get("trigger")
            == "first_close_beyond_opening_range_in_day_direction"
            or mechanism == "high_volume_absorption_reversal"
            and mechanism_parameters.get("extension_beyond_reference_required") is True
            and mechanism_parameters.get("close_back_inside_reference_required") is True
            and mechanism_parameters.get("confirmation")
            == "close_beyond_event_open_in_reversal_direction"
        )
    )
    if (
        mechanism
        not in {
            "compression_breakout_continuation",
            "failed_breakout_reversal",
            "trend_pullback_continuation",
            "overnight_aligned_day_breakout_continuation",
            "overnight_rejection_day_reversal",
            "high_volume_absorption_reversal",
        }
        or not isinstance(mechanism_parameters, dict)
        or not isinstance(common, dict)
        or not mechanism_declaration_valid
        or common.get("entry_confirmation") != "completed_bar_close"
        or common.get("entry_execution") != "next_bar_open"
        or common.get("end_of_day_flat") is not True
    ):
        raise IntradayMechanismError(
            "intraday_mechanism_invalid",
            "Intraday mechanism declaration is unsupported or incomplete",
        )
    if mechanism == "compression_breakout_continuation":
        mechanism_numeric_positive = (
            mechanism_parameters.get("balance_lookback_minutes"),
            mechanism_parameters.get("maximum_balance_to_prior_day_range_ratio"),
            mechanism_parameters.get("breakout_bar_minimum_volume_to_prior_median_ratio"),
        )
    elif mechanism == "failed_breakout_reversal":
        mechanism_numeric_positive = (
            mechanism_parameters.get("balance_lookback_minutes"),
            mechanism_parameters.get("maximum_failure_confirmation_bars"),
        )
    elif mechanism == "trend_pullback_continuation":
        mechanism_numeric_positive = (
            mechanism_parameters.get("trend_lookback_minutes"),
            mechanism_parameters.get("minimum_trend_directional_efficiency"),
            mechanism_parameters.get("pullback_lookback_minutes"),
            mechanism_parameters.get("minimum_pullback_fraction"),
            mechanism_parameters.get("maximum_pullback_fraction"),
        )
    elif mechanism == "overnight_aligned_day_breakout_continuation":
        mechanism_numeric_positive = (
            mechanism_parameters.get("minimum_prior_night_observations"),
            mechanism_parameters.get("overnight_absolute_return_percentile"),
            mechanism_parameters.get("opening_window_minutes"),
        )
    elif mechanism == "overnight_rejection_day_reversal":
        mechanism_numeric_positive = (
            mechanism_parameters.get("minimum_prior_night_observations"),
            mechanism_parameters.get("overnight_absolute_return_percentile"),
            mechanism_parameters.get("opening_window_minutes"),
            mechanism_parameters.get(
                "minimum_opening_to_overnight_absolute_return_ratio"
            ),
        )
    else:
        mechanism_numeric_positive = (
            mechanism_parameters.get("reference_lookback_minutes"),
            mechanism_parameters.get("minimum_event_volume_to_prior_median_ratio"),
            mechanism_parameters.get("maximum_confirmation_bars"),
        )
    numeric_positive = mechanism_numeric_positive + (
        common.get("chop_lookback_minutes"),
        common.get("minimum_directional_efficiency"),
        common.get("atr_lookback_minutes"),
        common.get("initial_stop_atr_multiple"),
        common.get("trailing_stop_atr_multiple"),
        common.get("maximum_holding_minutes"),
        common.get("maximum_round_trips_per_day"),
        common.get("signal_reset_bars"),
        common.get("daily_loss_limit_prior_day_range_multiple"),
    )
    try:
        if any(float(value) <= 0 for value in numeric_positive):
            raise ValueError
        if float(config.get("cost_points_per_side", -1)) < 0:
            raise ValueError
        if int(config.get("annualization_periods", 0)) <= 0:
            raise ValueError
        if float(config.get("point_value_twd", 0)) <= 0:
            raise ValueError
        if float(common["minimum_directional_efficiency"]) > 1:
            raise ValueError
        if int(common["maximum_round_trips_per_day"]) != 2:
            raise ValueError
        if mechanism in {
            "overnight_aligned_day_breakout_continuation",
            "overnight_rejection_day_reversal",
        } and not 0 < float(mechanism_parameters["overnight_absolute_return_percentile"]) < 1:
            raise ValueError
        if mechanism == "trend_pullback_continuation" and not (
            0
            < float(mechanism_parameters["minimum_pullback_fraction"])
            < float(mechanism_parameters["maximum_pullback_fraction"])
            <= 1
        ):
            raise ValueError
    except (TypeError, ValueError) as exc:
        raise IntradayMechanismError(
            "intraday_mechanism_invalid",
            "Intraday mechanism numeric parameters are invalid",
        ) from exc
    _clock(str(common.get("final_entry_time", "")))
    return parameters, common


def _execute_trade(
    bars: list[dict[str, Any]],
    day_text: str,
    signal: dict[str, Any],
    common: dict[str, Any],
    cost: float,
) -> tuple[dict[str, Any], int]:
    entry_index = int(signal["index"]) + 1
    maximum_holding = int(common["maximum_holding_minutes"])
    scheduled_exit_index = min(entry_index + maximum_holding - 1, len(bars) - 1)
    entry_price = float(bars[entry_index]["open"])
    direction = int(signal["direction"])
    entry_atr = _atr_at(bars, int(signal["index"]), int(common["atr_lookback_minutes"]))
    if entry_atr <= 0:
        raise IntradayMechanismError(
            "intraday_market_data_invalid",
            "Intraday ATR is not positive at entry",
        )
    initial_stop = entry_price - direction * entry_atr * float(
        common["initial_stop_atr_multiple"]
    )
    stop_price = initial_stop
    stop_tightened = False
    stop_history = [stop_price]
    favorable_close = entry_price
    exit_price: float | None = None
    exit_reason: str | None = None
    exit_index = scheduled_exit_index
    for held_index in range(entry_index, scheduled_exit_index + 1):
        bar = bars[held_index]
        bar_open = float(bar["open"])
        bar_high = float(bar["high"])
        bar_low = float(bar["low"])
        gap_crossed = (direction > 0 and bar_open <= stop_price) or (
            direction < 0 and bar_open >= stop_price
        )
        stop_touched = (direction > 0 and bar_low <= stop_price) or (
            direction < 0 and bar_high >= stop_price
        )
        if gap_crossed:
            exit_price = bar_open
            exit_reason = "trailing_stop_gap" if stop_tightened else "initial_stop_gap"
        elif stop_touched:
            exit_price = stop_price
            exit_reason = "trailing_stop" if stop_tightened else "initial_stop"
        elif held_index == scheduled_exit_index:
            exit_price = float(bar["close"])
            exit_reason = (
                "maximum_holding"
                if scheduled_exit_index < len(bars) - 1
                else "day_session_close"
            )
        if exit_price is not None:
            exit_index = held_index
            break
        bar_close = float(bar["close"])
        favorable_close = (
            max(favorable_close, bar_close)
            if direction > 0
            else min(favorable_close, bar_close)
        )
        candidate_stop = favorable_close - direction * entry_atr * float(
            common["trailing_stop_atr_multiple"]
        )
        tightened_stop = (
            max(stop_price, candidate_stop)
            if direction > 0
            else min(stop_price, candidate_stop)
        )
        stop_tightened = stop_tightened or tightened_stop != stop_price
        stop_price = tightened_stop
        stop_history.append(stop_price)
    if exit_price is None or exit_reason is None:
        raise IntradayMechanismError(
            "intraday_exit_missing",
            "Intraday mechanism did not produce a bounded exit",
        )
    gross_points = direction * (exit_price - entry_price)
    cost_points = cost * 2
    net_points = gross_points - cost_points
    trade = {
            "direction": "long" if direction > 0 else "short",
            "signal_date": day_text,
            "information_cutoff": signal["information_cutoff"],
            "entry_date": day_text,
            "entry_timestamp": bars[entry_index]["timestamp"],
            "entry_price": entry_price,
            "exit_date": day_text,
            "exit_timestamp": bars[exit_index]["timestamp"],
            "exit_price": exit_price,
            "exit_reason": exit_reason,
            "entry_atr_points": entry_atr,
            "initial_stop_price": initial_stop,
            "final_stop_price": stop_price,
            "trailing_stop_never_loosened": all(
                later >= earlier if direction > 0 else later <= earlier
                for earlier, later in zip(stop_history, stop_history[1:])
            ),
            "end_of_day_position": 0,
            "gross_pnl_points": gross_points,
            "cost_points": cost_points,
            "net_pnl_points": net_points,
            "winning": net_points > 0,
        }
    for key in (
        "night_context_date",
        "night_reference_count",
        "night_reference_includes_current",
    ):
        if key in signal:
            trade[key] = signal[key]
    return trade, exit_index


def evaluate_intraday_hypothesis(
    minute_days: list[dict[str, Any]],
    trading_calendar: list[str],
    day_series: list[dict[str, Any]],
    night_series: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> dict[str, Any]:
    parameters, common = _validate(hypothesis, config)
    mechanism = parameters["mechanism"]
    mechanism_parameters = parameters["mechanism_parameters"]
    balance_lookback = (
        int(mechanism_parameters["balance_lookback_minutes"])
        if mechanism in {"compression_breakout_continuation", "failed_breakout_reversal"}
        else 0
    )
    maximum_balance_ratio = (
        float(mechanism_parameters["maximum_balance_to_prior_day_range_ratio"])
        if mechanism == "compression_breakout_continuation"
        else None
    )
    minimum_volume_ratio = (
        float(mechanism_parameters["breakout_bar_minimum_volume_to_prior_median_ratio"])
        if mechanism == "compression_breakout_continuation"
        else None
    )
    maximum_failure_bars = (
        int(mechanism_parameters["maximum_failure_confirmation_bars"])
        if mechanism == "failed_breakout_reversal"
        else None
    )
    trend_lookback = (
        int(mechanism_parameters["trend_lookback_minutes"])
        if mechanism == "trend_pullback_continuation"
        else 0
    )
    trend_minimum_efficiency = (
        float(mechanism_parameters["minimum_trend_directional_efficiency"])
        if mechanism == "trend_pullback_continuation"
        else None
    )
    pullback_lookback = (
        int(mechanism_parameters["pullback_lookback_minutes"])
        if mechanism == "trend_pullback_continuation"
        else 0
    )
    minimum_pullback_fraction = (
        float(mechanism_parameters["minimum_pullback_fraction"])
        if mechanism == "trend_pullback_continuation"
        else None
    )
    maximum_pullback_fraction = (
        float(mechanism_parameters["maximum_pullback_fraction"])
        if mechanism == "trend_pullback_continuation"
        else None
    )
    minimum_prior_nights = (
        int(mechanism_parameters["minimum_prior_night_observations"])
        if mechanism
        in {
            "overnight_aligned_day_breakout_continuation",
            "overnight_rejection_day_reversal",
        }
        else 0
    )
    overnight_percentile = (
        float(mechanism_parameters["overnight_absolute_return_percentile"])
        if mechanism
        in {
            "overnight_aligned_day_breakout_continuation",
            "overnight_rejection_day_reversal",
        }
        else None
    )
    opening_window = (
        int(mechanism_parameters["opening_window_minutes"])
        if mechanism
        in {
            "overnight_aligned_day_breakout_continuation",
            "overnight_rejection_day_reversal",
        }
        else 0
    )
    minimum_opening_to_overnight_ratio = (
        float(
            mechanism_parameters[
                "minimum_opening_to_overnight_absolute_return_ratio"
            ]
        )
        if mechanism == "overnight_rejection_day_reversal"
        else None
    )
    absorption_reference_lookback = (
        int(mechanism_parameters["reference_lookback_minutes"])
        if mechanism == "high_volume_absorption_reversal"
        else 0
    )
    minimum_absorption_volume_ratio = (
        float(mechanism_parameters["minimum_event_volume_to_prior_median_ratio"])
        if mechanism == "high_volume_absorption_reversal"
        else None
    )
    maximum_absorption_confirmation_bars = (
        int(mechanism_parameters["maximum_confirmation_bars"])
        if mechanism == "high_volume_absorption_reversal"
        else None
    )
    chop_lookback = int(common["chop_lookback_minutes"])
    minimum_efficiency = float(common["minimum_directional_efficiency"])
    final_entry_time = _clock(str(common["final_entry_time"]))
    maximum_round_trips = int(common["maximum_round_trips_per_day"])
    reset_bars_required = int(common["signal_reset_bars"])
    daily_loss_ratio = float(common["daily_loss_limit_prior_day_range_multiple"])
    cost = float(config["cost_points_per_side"])
    annualization = int(config["annualization_periods"])
    point_value = float(config["point_value_twd"])
    evaluation_start = str(config.get("evaluation_start_date", trading_calendar[0]))
    evaluation_end = str(config.get("evaluation_end_date", trading_calendar[-1]))
    if evaluation_start > evaluation_end:
        raise IntradayMechanismError(
            "intraday_mechanism_invalid",
            "Intraday mechanism evaluation window is invalid",
        )

    days_by_date = {str(item["date"]): item["bars"] for item in minute_days}
    day_context = {str(item["date"]): item for item in day_series}
    prior_day_by_date: dict[str, dict[str, Any]] = {}
    previous: dict[str, Any] | None = None
    for day_text in trading_calendar:
        if previous is not None:
            prior_day_by_date[day_text] = previous
        if day_text in day_context:
            previous = day_context[day_text]

    night_feature_by_date: dict[str, dict[str, Any]] = {}
    prior_night_returns: list[float] = []
    for item in sorted(night_series, key=lambda value: str(value["date"])):
        night_open = item.get("open")
        night_close = item.get("close")
        if night_open is None or night_close is None or float(night_open) <= 0:
            continue
        night_return = float(night_close) / float(night_open) - 1
        boundary = (
            _percentile(prior_night_returns, float(overnight_percentile))
            if mechanism
            in {
                "overnight_aligned_day_breakout_continuation",
                "overnight_rejection_day_reversal",
            }
            and len(prior_night_returns) >= minimum_prior_nights
            else None
        )
        night_feature_by_date[str(item["date"])] = {
            "date": str(item["date"]),
            "return": night_return,
            "absolute_return_boundary": boundary,
            "reference_count": len(prior_night_returns),
        }
        prior_night_returns.append(abs(night_return))
    night_context_by_day: dict[str, dict[str, Any]] = {}
    ordered_night_dates = sorted(night_feature_by_date)
    for day_text in trading_calendar:
        eligible = [value for value in ordered_night_dates if value < day_text]
        if eligible:
            night_context_by_day[day_text] = night_feature_by_date[eligible[-1]]

    period_log: list[dict[str, Any]] = []
    trade_log: list[dict[str, Any]] = []
    returns: list[float] = []
    pnl_points: list[float] = []
    daily_round_trip_counts: list[int] = []
    daily_loss_limit_blocks = 0
    chop_filter_blocks = 0
    warmup = max(
        balance_lookback,
        chop_lookback,
        int(common["atr_lookback_minutes"]),
        trend_lookback + pullback_lookback,
        opening_window,
        absorption_reference_lookback,
    )
    for day_text in trading_calendar:
        if day_text < evaluation_start or day_text > evaluation_end:
            continue
        bars = days_by_date.get(day_text)
        prior_day = prior_day_by_date.get(day_text)
        if bars is None or prior_day is None:
            continue
        prior_high = prior_day.get("high")
        prior_low = prior_day.get("low")
        if prior_high is None or prior_low is None or float(prior_high) <= float(prior_low):
            continue
        prior_day_range = float(prior_high) - float(prior_low)
        night_context = night_context_by_day.get(day_text)
        day_trades: list[dict[str, Any]] = []
        realized_net_points = 0.0
        reset_count = reset_bars_required
        pending_breakout: dict[str, Any] | None = None
        pending_absorption: dict[str, Any] | None = None
        index = warmup
        while index < len(bars) - 1 and len(day_trades) < maximum_round_trips:
            if _bar_clock(bars[index + 1]) > final_entry_time:
                break
            current = bars[index]
            current_close = float(current["close"])
            efficiency_window = bars[index - chop_lookback + 1 : index + 1]
            efficiency = _directional_efficiency(efficiency_window)
            direction = 0
            mechanism_triggered = False
            if mechanism == "compression_breakout_continuation":
                reference = bars[index - balance_lookback : index]
                balance_high = max(float(item["high"]) for item in reference)
                balance_low = min(float(item["low"]) for item in reference)
                balance_range = balance_high - balance_low
                median_volume = statistics.median(float(item["volume"]) for item in reference)
                direction = (
                    1
                    if current_close > balance_high
                    else -1
                    if current_close < balance_low
                    else 0
                )
                mechanism_triggered = bool(
                    direction
                    and balance_range / prior_day_range <= float(maximum_balance_ratio)
                    and median_volume > 0
                    and float(current["volume"]) / median_volume
                    >= float(minimum_volume_ratio)
                )
            elif mechanism == "failed_breakout_reversal":
                reference = bars[index - balance_lookback : index]
                balance_high = max(float(item["high"]) for item in reference)
                balance_low = min(float(item["low"]) for item in reference)
                balance_range = balance_high - balance_low
                if pending_breakout is not None:
                    if index > int(pending_breakout["expires_after_index"]):
                        pending_breakout = None
                    elif (
                        float(pending_breakout["balance_low"])
                        <= current_close
                        <= float(pending_breakout["balance_high"])
                    ):
                        direction = -int(pending_breakout["breakout_direction"])
                        mechanism_triggered = True
                        pending_breakout = None
                if pending_breakout is None and not mechanism_triggered:
                    breakout_direction = (
                        1
                        if current_close > balance_high
                        else -1
                        if current_close < balance_low
                        else 0
                    )
                    if breakout_direction:
                        pending_breakout = {
                            "breakout_direction": breakout_direction,
                            "balance_high": balance_high,
                            "balance_low": balance_low,
                            "expires_after_index": index + int(maximum_failure_bars),
                        }
            elif mechanism == "trend_pullback_continuation":
                trend_window = bars[
                    index - pullback_lookback - trend_lookback : index - pullback_lookback
                ]
                pullback_window = bars[index - pullback_lookback : index]
                trend_start = float(trend_window[0]["close"])
                trend_end = float(trend_window[-1]["close"])
                trend_move = trend_end - trend_start
                trend_efficiency = _directional_efficiency(trend_window)
                if trend_move > 0:
                    pullback_extreme = min(float(item["low"]) for item in pullback_window)
                    pullback_fraction = (trend_end - pullback_extreme) / trend_move
                    confirmation = current_close > float(pullback_window[-1]["high"])
                    direction = 1
                elif trend_move < 0:
                    pullback_extreme = max(float(item["high"]) for item in pullback_window)
                    pullback_fraction = (pullback_extreme - trend_end) / abs(trend_move)
                    confirmation = current_close < float(pullback_window[-1]["low"])
                    direction = -1
                else:
                    pullback_fraction = 0.0
                    confirmation = False
                mechanism_triggered = bool(
                    direction
                    and trend_efficiency >= float(trend_minimum_efficiency)
                    and float(minimum_pullback_fraction)
                    <= pullback_fraction
                    <= float(maximum_pullback_fraction)
                    and confirmation
                )
            elif mechanism in {
                "overnight_aligned_day_breakout_continuation",
                "overnight_rejection_day_reversal",
            }:
                opening_bars = bars[:opening_window]
                opening_high = max(float(item["high"]) for item in opening_bars)
                opening_low = min(float(item["low"]) for item in opening_bars)
                opening_return = (
                    float(opening_bars[-1]["close"]) / float(opening_bars[0]["open"]) - 1
                )
                night_return = float(night_context["return"]) if night_context is not None else 0.0
                boundary = (
                    night_context.get("absolute_return_boundary")
                    if night_context is not None
                    else None
                )
                night_direction = 1 if night_return > 0 else -1 if night_return < 0 else 0
                opening_direction = (
                    1 if opening_return > 0 else -1 if opening_return < 0 else 0
                )
                direction = (
                    night_direction
                    if mechanism == "overnight_aligned_day_breakout_continuation"
                    else opening_direction
                )
                beyond_opening_range = (
                    direction > 0 and current_close > opening_high
                ) or (
                    direction < 0 and current_close < opening_low
                )
                mechanism_triggered = bool(
                    night_context is not None
                    and boundary is not None
                    and abs(night_return) >= float(boundary)
                    and (
                        opening_direction == night_direction
                        if mechanism == "overnight_aligned_day_breakout_continuation"
                        else opening_direction == -night_direction
                        and abs(opening_return) / abs(night_return)
                        >= float(minimum_opening_to_overnight_ratio)
                    )
                    and beyond_opening_range
                )
            else:
                reference = bars[index - absorption_reference_lookback : index]
                reference_high = max(float(item["high"]) for item in reference)
                reference_low = min(float(item["low"]) for item in reference)
                median_volume = statistics.median(
                    float(item["volume"]) for item in reference
                )
                if pending_absorption is not None:
                    if index > int(pending_absorption["expires_after_index"]):
                        pending_absorption = None
                    else:
                        pending_direction = int(pending_absorption["direction"])
                        event_open = float(pending_absorption["event_open"])
                        if (pending_direction > 0 and current_close > event_open) or (
                            pending_direction < 0 and current_close < event_open
                        ):
                            direction = pending_direction
                            mechanism_triggered = True
                            pending_absorption = None
                if pending_absorption is None and not mechanism_triggered:
                    volume_exceptional = bool(
                        median_volume > 0
                        and float(current["volume"]) / median_volume
                        >= float(minimum_absorption_volume_ratio)
                    )
                    failed_high = (
                        float(current["high"]) > reference_high
                        and current_close <= reference_high
                    )
                    failed_low = (
                        float(current["low"]) < reference_low
                        and current_close >= reference_low
                    )
                    if volume_exceptional and (failed_high or failed_low):
                        pending_absorption = {
                            "direction": -1 if failed_high else 1,
                            "event_open": float(current["open"]),
                            "expires_after_index": index
                            + int(maximum_absorption_confirmation_bars),
                        }
            if mechanism_triggered and efficiency < minimum_efficiency:
                chop_filter_blocks += 1
            signal_triggered = mechanism_triggered and efficiency >= minimum_efficiency
            if not signal_triggered:
                reset_count = min(reset_bars_required, reset_count + 1)
                index += 1
                continue
            if reset_count < reset_bars_required:
                reset_count = 0
                index += 1
                continue
            if realized_net_points <= -prior_day_range * daily_loss_ratio:
                daily_loss_limit_blocks += 1
                break
            signal = {
                    "index": index,
                    "direction": direction,
                    "information_cutoff": current["timestamp"],
                    "directional_efficiency": efficiency,
                    "balance_range": (
                        balance_range
                        if mechanism
                        in {
                            "compression_breakout_continuation",
                            "failed_breakout_reversal",
                        }
                        else None
                    ),
            }
            if mechanism in {
                "overnight_aligned_day_breakout_continuation",
                "overnight_rejection_day_reversal",
            } and night_context is not None:
                signal.update(
                    {
                        "night_context_date": night_context["date"],
                        "night_reference_count": night_context["reference_count"],
                        "night_reference_includes_current": False,
                    }
                )
            trade, exit_index = _execute_trade(bars, day_text, signal, common, cost)
            day_trades.append(trade)
            trade_log.append(trade)
            realized_net_points += float(trade["net_pnl_points"])
            reset_count = 0
            index = exit_index + 1

        net_points = sum(float(item["net_pnl_points"]) for item in day_trades)
        normalized_return = net_points / float(bars[0]["open"])
        period_log.append(
            {
                "signal_date": day_text,
                "position": 0,
                "end_of_day_position": 0,
                "net_pnl_points": net_points,
                "price_normalized_return": normalized_return,
                "turnover_sides": len(day_trades) * 2,
                "round_trips": len(day_trades),
            }
        )
        returns.append(normalized_return)
        pnl_points.append(net_points)
        daily_round_trip_counts.append(len(day_trades))

    if not period_log:
        raise IntradayMechanismError(
            "intraday_evaluation_period_empty",
            "No complete intraday mechanism observations are available",
        )
    mean_return = statistics.mean(returns)
    deviation = statistics.stdev(returns) if len(returns) > 1 else 0.0
    total_return = math.prod(1 + value for value in returns) - 1
    long_trades = [item for item in trade_log if item["direction"] == "long"]
    short_trades = [item for item in trade_log if item["direction"] == "short"]
    return {
        "sample": {
            "start": period_log[0]["signal_date"],
            "end": period_log[-1]["signal_date"],
            "observations": len(period_log),
        },
        "parameters": parameters,
        "metrics": {
            "total_return_price_normalized": total_return,
            "annualized_return_price_normalized": (
                (1 + total_return) ** (annualization / len(returns)) - 1
                if total_return > -1
                else None
            ),
            "annualized_volatility": deviation * math.sqrt(annualization),
            "sharpe_zero_rate": mean_return / deviation * math.sqrt(annualization) if deviation > 0 else None,
            "max_drawdown": _drawdown(returns),
            "total_pnl_points": sum(pnl_points),
            "total_pnl_twd_per_contract": sum(pnl_points) * point_value,
            "market_exposure_ratio": len(trade_log) / len(period_log),
            "cash_ratio": 1 - len(trade_log) / len(period_log),
            "round_trips": len(trade_log),
            "long_round_trips": len(long_trades),
            "short_round_trips": len(short_trades),
            "long_total_pnl_points": sum(item["net_pnl_points"] for item in long_trades),
            "short_total_pnl_points": sum(item["net_pnl_points"] for item in short_trades),
            "win_rate": sum(item["winning"] for item in trade_log) / len(trade_log) if trade_log else None,
            "turnover_sides": len(trade_log) * 2,
            "maximum_daily_round_trips_observed": max(daily_round_trip_counts or [0]),
            "round_trip_limit_violations": sum(
                value > maximum_round_trips for value in daily_round_trip_counts
            ),
            "daily_loss_limit_blocks": daily_loss_limit_blocks,
            "chop_filter_blocks": chop_filter_blocks,
            "overnight_exposure_observations": 0,
            "end_of_day_open_position_observations": 0,
        },
        "minute_integrity_evidence": {
            "signal_contract": "TXFR1",
            "entry_uses_next_bar_open": True,
            "intraday_agent_discretion": False,
            "future_bar_signal_use": False,
            "position_after_day_close": 0,
        },
        "period_log": period_log,
        "trade_log": trade_log,
        "round_trip_log": trade_log,
        "warnings": [
            "Research-only engine; unavailable to Agent Signal and Go Runtime trading paths",
            "Signals use completed day-session minute bars and execute only at the next bar open",
        ],
    }
