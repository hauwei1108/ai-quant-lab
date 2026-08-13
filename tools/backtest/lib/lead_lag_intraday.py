from __future__ import annotations

import math
import statistics
from datetime import time
from typing import Any


class LeadLagIntradayError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _clock(value: str) -> time:
    try:
        hour, minute = (int(part) for part in value.split(":"))
        return time(hour, minute)
    except (TypeError, ValueError) as exc:
        raise LeadLagIntradayError(
            "lead_lag_hypothesis_invalid",
            "Lead-lag hypothesis contains an invalid time",
        ) from exc


def _bar_clock(bar: dict[str, Any]) -> time:
    try:
        return time.fromisoformat(str(bar["timestamp"])[11:19])
    except (KeyError, ValueError) as exc:
        raise LeadLagIntradayError(
            "lead_lag_market_alignment_invalid",
            "Lead-lag minute timestamp is invalid",
        ) from exc


def _drawdown(returns: list[float]) -> float:
    equity = 1.0
    peak = 1.0
    worst = 0.0
    for value in returns:
        equity *= 1 + value
        peak = max(peak, equity)
        worst = min(worst, equity / peak - 1)
    return worst


def _directional_efficiency(bars: list[dict[str, Any]]) -> float:
    closes = [float(item["close"]) for item in bars]
    travelled = sum(
        abs(current - previous)
        for previous, current in zip(closes, closes[1:])
    )
    if travelled == 0:
        return 0.0
    return abs(closes[-1] - closes[0]) / travelled


def _atr_at(bars: list[dict[str, Any]], end_index: int, lookback: int) -> float:
    start = end_index - lookback + 1
    if start < 0:
        return 0.0
    ranges = []
    for index in range(start, end_index + 1):
        bar = bars[index]
        previous_close = (
            float(bars[index - 1]["close"])
            if index > 0
            else float(bar["open"])
        )
        high = float(bar["high"])
        low = float(bar["low"])
        ranges.append(
            max(high - low, abs(high - previous_close), abs(low - previous_close))
        )
    return statistics.mean(ranges)


def _validate(
    hypothesis: dict[str, Any],
    config: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    parameters = hypothesis.get("parameters")
    if not isinstance(parameters, dict):
        raise LeadLagIntradayError(
            "lead_lag_hypothesis_invalid",
            "Lead-lag parameters are missing",
        )
    mechanism = parameters.get("mechanism")
    mechanism_parameters = parameters.get("mechanism_parameters")
    common = parameters.get("common")
    if (
        mechanism != "tx_leads_tmf_catch_up"
        or not isinstance(mechanism_parameters, dict)
        or not isinstance(common, dict)
        or mechanism_parameters.get("require_tmf_same_direction_or_flat") is not True
        or common.get("entry_confirmation")
        != "completed_aligned_minute_bars"
        or common.get("entry_execution") != "next_tmf_bar_open"
        or common.get("end_of_day_flat") is not True
    ):
        raise LeadLagIntradayError(
            "lead_lag_hypothesis_invalid",
            "Lead-lag declaration is unsupported or incomplete",
        )
    positive_values = (
        mechanism_parameters.get("return_lookback_minutes"),
        mechanism_parameters.get("minimum_tx_absolute_return"),
        mechanism_parameters.get("minimum_tx_directional_efficiency"),
        mechanism_parameters.get("maximum_tmf_to_tx_return_ratio"),
        mechanism_parameters.get("minimum_same_direction_return_gap"),
        common.get("atr_lookback_minutes"),
        common.get("initial_stop_atr_multiple"),
        common.get("maximum_holding_minutes"),
        common.get("maximum_round_trips_per_day"),
        common.get("signal_reset_bars"),
        config.get("annualization_periods"),
        config.get("point_value_twd"),
    )
    try:
        if any(float(value) <= 0 for value in positive_values):
            raise ValueError
        if float(config.get("cost_points_per_side", -1)) < 0:
            raise ValueError
        if not 0 < float(
            mechanism_parameters["minimum_tx_directional_efficiency"]
        ) <= 1:
            raise ValueError
        if not 0 < float(
            mechanism_parameters["maximum_tmf_to_tx_return_ratio"]
        ) <= 1:
            raise ValueError
        if int(common["maximum_round_trips_per_day"]) != 2:
            raise ValueError
    except (TypeError, ValueError) as exc:
        raise LeadLagIntradayError(
            "lead_lag_hypothesis_invalid",
            "Lead-lag numeric parameters are invalid",
        ) from exc
    _clock(str(common.get("final_entry_time", "")))
    return parameters, mechanism_parameters, common


def _paired_days(
    tx_minute_days: list[dict[str, Any]],
    tmf_minute_days: list[dict[str, Any]],
) -> list[
    tuple[
        str,
        list[dict[str, Any]] | None,
        list[dict[str, Any]],
    ]
]:
    tx_by_date = {str(item.get("date")): item for item in tx_minute_days}
    tmf_by_date = {str(item.get("date")): item for item in tmf_minute_days}
    if (
        not tx_by_date
        or not tmf_by_date
        or len(tx_by_date) != len(tx_minute_days)
        or len(tmf_by_date) != len(tmf_minute_days)
    ):
        raise LeadLagIntradayError(
            "lead_lag_market_alignment_invalid",
            "TX and TMF minute-day identities must be unique and non-empty",
        )
    paired = []
    for day_text in sorted(tmf_by_date):
        tx_day = tx_by_date.get(day_text)
        tmf_day = tmf_by_date[day_text]
        tmf_bars = tmf_day.get("bars")
        if (
            tmf_day.get("contract") != "TMFR1"
            or not isinstance(tmf_bars, list)
            or len(tmf_bars) != 300
        ):
            raise LeadLagIntradayError(
                "lead_lag_market_alignment_invalid",
                "TMF target minute bars must be complete",
            )
        if tx_day is None:
            paired.append((day_text, None, tmf_bars))
            continue
        tx_bars = tx_day.get("bars")
        if (
            tx_day.get("contract") != "TXFR1"
            or not isinstance(tx_bars, list)
            or len(tx_bars) != 300
            or [item.get("timestamp") for item in tx_bars]
            != [item.get("timestamp") for item in tmf_bars]
        ):
            raise LeadLagIntradayError(
                "lead_lag_market_alignment_invalid",
                "Available TX and TMF minute bars must be complete and timestamp-aligned",
            )
        paired.append((day_text, tx_bars, tmf_bars))
    return paired


def _execute_trade(
    tmf_bars: list[dict[str, Any]],
    day_text: str,
    signal: dict[str, Any],
    common: dict[str, Any],
    cost_points_per_side: float,
) -> tuple[dict[str, Any], int]:
    signal_index = int(signal["index"])
    entry_index = signal_index + 1
    scheduled_exit_index = min(
        entry_index + int(common["maximum_holding_minutes"]) - 1,
        len(tmf_bars) - 1,
    )
    entry_price = float(tmf_bars[entry_index]["open"])
    direction = int(signal["direction"])
    entry_atr = _atr_at(
        tmf_bars,
        signal_index,
        int(common["atr_lookback_minutes"]),
    )
    if entry_atr <= 0:
        raise LeadLagIntradayError(
            "lead_lag_market_data_invalid",
            "TMF ATR is not positive at entry",
        )
    stop_price = entry_price - direction * entry_atr * float(
        common["initial_stop_atr_multiple"]
    )
    exit_price = None
    exit_reason = None
    exit_index = scheduled_exit_index
    for held_index in range(entry_index, scheduled_exit_index + 1):
        bar = tmf_bars[held_index]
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
            exit_reason = "initial_stop_gap"
        elif stop_touched:
            exit_price = stop_price
            exit_reason = "initial_stop"
        elif held_index == scheduled_exit_index:
            exit_price = float(bar["close"])
            exit_reason = (
                "maximum_holding"
                if scheduled_exit_index < len(tmf_bars) - 1
                else "day_session_close"
            )
        if exit_price is not None:
            exit_index = held_index
            break
    if exit_price is None or exit_reason is None:
        raise LeadLagIntradayError(
            "lead_lag_exit_missing",
            "Lead-lag trade did not produce a bounded exit",
        )
    gross_points = direction * (exit_price - entry_price)
    cost_points = cost_points_per_side * 2
    net_points = gross_points - cost_points
    return {
        "direction": "long" if direction > 0 else "short",
        "signal_date": day_text,
        "information_cutoff": signal["information_cutoff"],
        "entry_date": day_text,
        "entry_timestamp": tmf_bars[entry_index]["timestamp"],
        "entry_price": entry_price,
        "exit_date": day_text,
        "exit_timestamp": tmf_bars[exit_index]["timestamp"],
        "exit_price": exit_price,
        "exit_reason": exit_reason,
        "leader_contract": "TXFR1",
        "target_contract": "TMFR1",
        "tx_return": signal["tx_return"],
        "tmf_return": signal["tmf_return"],
        "same_direction_return_gap": signal["same_direction_return_gap"],
        "tx_directional_efficiency": signal["tx_directional_efficiency"],
        "entry_atr_points": entry_atr,
        "initial_stop_price": stop_price,
        "end_of_day_position": 0,
        "gross_pnl_points": gross_points,
        "cost_points": cost_points,
        "net_pnl_points": net_points,
        "winning": net_points > 0,
    }, exit_index


def evaluate_lead_lag_hypothesis(
    tx_minute_days: list[dict[str, Any]],
    tmf_minute_days: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> dict[str, Any]:
    parameters, mechanism, common = _validate(hypothesis, config)
    paired = _paired_days(tx_minute_days, tmf_minute_days)
    lookback = int(mechanism["return_lookback_minutes"])
    atr_lookback = int(common["atr_lookback_minutes"])
    earliest_signal_index = max(lookback, atr_lookback - 1)
    final_entry_time = _clock(str(common["final_entry_time"]))
    maximum_round_trips = int(common["maximum_round_trips_per_day"])
    reset_bars = int(common["signal_reset_bars"])
    cost = float(config["cost_points_per_side"])
    annualization = int(config["annualization_periods"])
    point_value = float(config["point_value_twd"])
    trade_log = []
    period_log = []
    returns = []
    pnl_points = []
    daily_round_trip_counts = []
    missing_leader_cash_days = 0

    for day_text, tx_bars, tmf_bars in paired:
        if tx_bars is None:
            missing_leader_cash_days += 1
            period_log.append(
                {
                    "signal_date": day_text,
                    "position": 0,
                    "end_of_day_position": 0,
                    "net_pnl_points": 0.0,
                    "price_normalized_return": 0.0,
                    "turnover_sides": 0,
                    "round_trips": 0,
                    "cash_reason": "leader_tx_complete_day_missing",
                }
            )
            returns.append(0.0)
            pnl_points.append(0.0)
            daily_round_trip_counts.append(0)
            continue
        day_trades = []
        next_signal_index = earliest_signal_index
        index = earliest_signal_index
        while index < len(tmf_bars) - 1 and len(day_trades) < maximum_round_trips:
            if index < next_signal_index or _bar_clock(tmf_bars[index + 1]) > final_entry_time:
                index += 1
                continue
            tx_start = float(tx_bars[index - lookback]["close"])
            tmf_start = float(tmf_bars[index - lookback]["close"])
            tx_return = float(tx_bars[index]["close"]) / tx_start - 1
            tmf_return = float(tmf_bars[index]["close"]) / tmf_start - 1
            tx_efficiency = _directional_efficiency(
                tx_bars[index - lookback : index + 1]
            )
            direction = 1 if tx_return > 0 else -1
            same_direction_tmf_return = direction * tmf_return
            same_direction_gap = abs(tx_return) - same_direction_tmf_return
            return_ratio = (
                same_direction_tmf_return / abs(tx_return)
                if tx_return != 0
                else math.inf
            )
            triggered = bool(
                abs(tx_return) >= float(mechanism["minimum_tx_absolute_return"])
                and tx_efficiency
                >= float(mechanism["minimum_tx_directional_efficiency"])
                and same_direction_tmf_return >= 0
                and return_ratio
                <= float(mechanism["maximum_tmf_to_tx_return_ratio"])
                and same_direction_gap
                >= float(mechanism["minimum_same_direction_return_gap"])
            )
            if not triggered:
                index += 1
                continue
            signal = {
                "index": index,
                "direction": direction,
                "information_cutoff": tx_bars[index]["timestamp"],
                "tx_return": tx_return,
                "tmf_return": tmf_return,
                "same_direction_return_gap": same_direction_gap,
                "tx_directional_efficiency": tx_efficiency,
            }
            trade, exit_index = _execute_trade(
                tmf_bars,
                day_text,
                signal,
                common,
                cost,
            )
            day_trades.append(trade)
            trade_log.append(trade)
            next_signal_index = exit_index + reset_bars + 1
            index = exit_index + 1

        net_points = sum(float(item["net_pnl_points"]) for item in day_trades)
        normalized_return = net_points / float(tmf_bars[0]["open"])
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
        raise LeadLagIntradayError(
            "lead_lag_evaluation_period_empty",
            "No aligned complete TX and TMF minute days are available",
        )
    mean_return = statistics.mean(returns)
    deviation = statistics.stdev(returns) if len(returns) > 1 else 0.0
    total_return = math.prod(1 + value for value in returns) - 1
    long_trades = [item for item in trade_log if item["direction"] == "long"]
    short_trades = [item for item in trade_log if item["direction"] == "short"]
    traded_days = sum(value > 0 for value in daily_round_trip_counts)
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
            "sharpe_zero_rate": (
                mean_return / deviation * math.sqrt(annualization)
                if deviation > 0
                else None
            ),
            "max_drawdown": _drawdown(returns),
            "total_pnl_points": sum(pnl_points),
            "total_pnl_twd_per_contract": sum(pnl_points) * point_value,
            "market_exposure_ratio": traded_days / len(period_log),
            "cash_ratio": 1 - traded_days / len(period_log),
            "round_trips": len(trade_log),
            "long_round_trips": len(long_trades),
            "short_round_trips": len(short_trades),
            "long_total_pnl_points": sum(
                item["net_pnl_points"] for item in long_trades
            ),
            "short_total_pnl_points": sum(
                item["net_pnl_points"] for item in short_trades
            ),
            "win_rate": (
                sum(item["winning"] for item in trade_log) / len(trade_log)
                if trade_log
                else None
            ),
            "turnover_sides": len(trade_log) * 2,
            "maximum_daily_round_trips_observed": max(
                daily_round_trip_counts or [0]
            ),
            "round_trip_limit_violations": sum(
                value > maximum_round_trips for value in daily_round_trip_counts
            ),
            "missing_leader_cash_days": missing_leader_cash_days,
            "overnight_exposure_observations": 0,
            "end_of_day_open_position_observations": 0,
        },
        "minute_integrity_evidence": {
            "leader_contract": "TXFR1",
            "target_contract": "TMFR1",
            "paired_timestamp_alignment": True,
            "missing_leader_effect": "cash",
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
            "Signals use completed aligned TX and TMF minute bars and execute TMF only at the next bar open",
        ],
    }
