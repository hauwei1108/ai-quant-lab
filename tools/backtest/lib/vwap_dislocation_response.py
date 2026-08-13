"""Frozen same-day VWAP dislocation response research calculator."""

from __future__ import annotations

import math
import statistics
from datetime import date, time
from typing import Any


CONTINUATION_ID = "tx-morning-vwap-dislocation-continuation"
REVERSION_ID = "tx-morning-vwap-dislocation-reversion"
SUPPORTED_IDS = {CONTINUATION_ID, REVERSION_ID}


class VwapDislocationResponseError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise VwapDislocationResponseError(
            "vwap_dislocation_date_invalid",
            "VWAP dislocation input contains an invalid date",
        ) from exc


def _clock(value: Any) -> time:
    try:
        return time.fromisoformat(str(value))
    except ValueError as exc:
        raise VwapDislocationResponseError(
            "vwap_dislocation_time_invalid",
            "VWAP dislocation input contains an invalid time",
        ) from exc


def _bar_clock(bar: dict[str, Any]) -> time:
    try:
        return time.fromisoformat(str(bar["timestamp"])[11:19])
    except (KeyError, ValueError) as exc:
        raise VwapDislocationResponseError(
            "vwap_dislocation_market_invalid",
            "Minute data contains an invalid timestamp",
        ) from exc


def _percentile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def _drawdown(returns: list[float]) -> float:
    equity = 1.0
    peak = 1.0
    worst = 0.0
    for value in returns:
        equity *= 1 + value
        peak = max(peak, equity)
        worst = min(worst, equity / peak - 1)
    return worst


def _parameters(config: dict[str, Any], hypothesis: dict[str, Any]) -> dict[str, Any]:
    hypothesis_id = str(hypothesis.get("hypothesis_id", ""))
    if hypothesis_id not in SUPPORTED_IDS:
        raise VwapDislocationResponseError(
            "vwap_dislocation_hypothesis_unsupported",
            "Only the two frozen VWAP dislocation hypotheses are supported",
        )
    expected = {
        "observation_start": "08:46",
        "observation_end": "10:30",
        "vwap_price": "typical_price",
        "normalization": "completed_morning_range",
        "minimum_prior_observations": 126,
        "reference_lookback_observations": 252,
        "absolute_dislocation_percentile": 0.70,
        "response": "continuation" if hypothesis_id == CONTINUATION_ID else "reversion",
        "entry": "next_minute_open",
        "initial_stop_morning_range_multiple": 1.0,
        "exit": "day_session_close",
        "maximum_round_trips_per_day": 1,
        "end_of_day_flat": True,
    }
    supplied = hypothesis.get("parameters")
    if not isinstance(supplied, dict) or any(
        supplied.get(key) != value for key, value in expected.items()
    ):
        raise VwapDislocationResponseError(
            "vwap_dislocation_parameters_invalid",
            "VWAP dislocation parameters differ from the frozen rule",
        )
    try:
        values = {
            **expected,
            "hypothesis_id": hypothesis_id,
            "evaluation_start": _day(config["evaluation_start_date"]),
            "evaluation_end": _day(config["evaluation_end_date"]),
            "cost_per_side": float(config["cost_points_per_side"]),
            "annualization": int(config["annualization_periods"]),
            "point_value": float(config["point_value_twd"]),
        }
    except (KeyError, TypeError, ValueError) as exc:
        raise VwapDislocationResponseError(
            "vwap_dislocation_config_invalid",
            "VWAP dislocation config is incomplete",
        ) from exc
    if (
        values["evaluation_end"] < values["evaluation_start"]
        or not math.isclose(values["cost_per_side"], 6.0, abs_tol=1e-12)
        or values["annualization"] != 252
        or values["point_value"] <= 0
    ):
        raise VwapDislocationResponseError(
            "vwap_dislocation_config_invalid",
            "VWAP dislocation config must preserve frozen cost and annualization",
        )
    return values


def _validated_bars(source: dict[str, Any]) -> list[dict[str, Any]]:
    bars = source.get("bars")
    if not isinstance(bars, list) or len(bars) != 300:
        raise VwapDislocationResponseError(
            "vwap_dislocation_market_invalid",
            "Each TXFR1 day must contain exactly 300 minute bars",
        )
    normalized: list[dict[str, Any]] = []
    timestamps: set[str] = set()
    for item in bars:
        timestamp = str(item.get("timestamp", ""))
        try:
            values = {
                "timestamp": timestamp,
                "open": float(item["open"]),
                "high": float(item["high"]),
                "low": float(item["low"]),
                "close": float(item["close"]),
                "volume": float(item.get("volume", 0)),
            }
        except (KeyError, TypeError, ValueError) as exc:
            raise VwapDislocationResponseError(
                "vwap_dislocation_market_invalid",
                "Minute data contains invalid OHLCV",
            ) from exc
        if (
            timestamp in timestamps
            or min(values["open"], values["high"], values["low"], values["close"]) <= 0
            or values["low"] > min(values["open"], values["close"])
            or values["high"] < max(values["open"], values["close"])
            or values["volume"] < 0
        ):
            raise VwapDislocationResponseError(
                "vwap_dislocation_market_invalid",
                "Minute data violates OHLCV or uniqueness integrity",
            )
        timestamps.add(timestamp)
        normalized.append(values)
    if _bar_clock(normalized[0]) != time(8, 46) or _bar_clock(normalized[-1]) != time(13, 45):
        raise VwapDislocationResponseError(
            "vwap_dislocation_market_invalid",
            "Minute data must cover 08:46 through 13:45",
        )
    return normalized


def _vwap(bars: list[dict[str, Any]]) -> float | None:
    total_volume = sum(float(item["volume"]) for item in bars)
    if total_volume <= 0:
        return None
    weighted = sum(
        ((float(item["high"]) + float(item["low"]) + float(item["close"])) / 3)
        * float(item["volume"])
        for item in bars
    )
    return weighted / total_volume


def evaluate_vwap_dislocation_response(
    minute_days: list[dict[str, Any]],
    trading_calendar: list[str],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate one frozen response using only completed 10:30 information."""

    parameters = _parameters(config, hypothesis)
    observation_end = _clock(parameters["observation_end"])
    days_by_date = {str(item.get("date")): _validated_bars(item) for item in minute_days}
    prior_ratios: list[float] = []
    period_log: list[dict[str, Any]] = []
    trades: list[dict[str, Any]] = []
    reference_missing_cash = 0
    zero_volume_cash = 0
    zero_range_cash = 0

    for day_text in trading_calendar:
        current_day = _day(day_text)
        bars = days_by_date.get(day_text)
        if bars is None:
            continue
        cutoff_indexes = [
            index for index, bar in enumerate(bars) if _bar_clock(bar) == observation_end
        ]
        if len(cutoff_indexes) != 1 or cutoff_indexes[0] + 1 >= len(bars):
            raise VwapDislocationResponseError(
                "vwap_dislocation_market_invalid",
                "The completed 10:30 bar or next entry bar is missing",
            )
        cutoff_index = cutoff_indexes[0]
        morning = bars[: cutoff_index + 1]
        morning_high = max(float(item["high"]) for item in morning)
        morning_low = min(float(item["low"]) for item in morning)
        morning_range = morning_high - morning_low
        morning_vwap = _vwap(morning)
        cutoff_close = float(morning[-1]["close"])
        ratio = (
            abs(cutoff_close - morning_vwap) / morning_range
            if morning_vwap is not None and morning_range > 0
            else None
        )
        reference = prior_ratios[-int(parameters["reference_lookback_observations"]):]
        boundary = (
            _percentile(reference, float(parameters["absolute_dislocation_percentile"]))
            if len(reference) >= int(parameters["minimum_prior_observations"])
            else None
        )
        trade: dict[str, Any] | None = None
        event = "cash"
        if parameters["evaluation_start"] <= current_day <= parameters["evaluation_end"]:
            if morning_vwap is None:
                zero_volume_cash += 1
                event = "zero_morning_volume_cash"
            elif morning_range <= 0 or ratio is None:
                zero_range_cash += 1
                event = "zero_morning_range_cash"
            elif boundary is None:
                reference_missing_cash += 1
                event = "reference_missing_cash"
            elif ratio >= boundary and not math.isclose(cutoff_close, morning_vwap):
                displacement_direction = 1 if cutoff_close > morning_vwap else -1
                direction = displacement_direction
                if parameters["hypothesis_id"] == REVERSION_ID:
                    direction *= -1
                entry_index = cutoff_index + 1
                entry_price = float(bars[entry_index]["open"])
                stop_distance = morning_range * float(
                    parameters["initial_stop_morning_range_multiple"]
                )
                stop_price = entry_price - direction * stop_distance
                exit_price = float(bars[-1]["close"])
                exit_index = len(bars) - 1
                exit_reason = "day_session_close"
                for index in range(entry_index, len(bars)):
                    bar = bars[index]
                    opening = float(bar["open"])
                    high = float(bar["high"])
                    low = float(bar["low"])
                    gap_crossed = (direction > 0 and opening <= stop_price) or (
                        direction < 0 and opening >= stop_price
                    )
                    stop_touched = (direction > 0 and low <= stop_price) or (
                        direction < 0 and high >= stop_price
                    )
                    if gap_crossed:
                        exit_price = opening
                        exit_index = index
                        exit_reason = "initial_stop_gap"
                        break
                    if stop_touched:
                        exit_price = stop_price
                        exit_index = index
                        exit_reason = "initial_stop"
                        break
                gross = direction * (exit_price - entry_price)
                net = gross - parameters["cost_per_side"] * 2
                trade = {
                    "signal_date": day_text,
                    "information_cutoff": bars[cutoff_index]["timestamp"],
                    "entry_timestamp": bars[entry_index]["timestamp"],
                    "entry_price": entry_price,
                    "exit_timestamp": bars[exit_index]["timestamp"],
                    "exit_price": exit_price,
                    "exit_reason": exit_reason,
                    "direction": "long" if direction > 0 else "short",
                    "position": direction,
                    "morning_vwap": morning_vwap,
                    "cutoff_close": cutoff_close,
                    "vwap_dislocation_points": cutoff_close - morning_vwap,
                    "absolute_dislocation_ratio": ratio,
                    "absolute_dislocation_boundary": boundary,
                    "reference_count": len(reference),
                    "reference_includes_current": False,
                    "morning_range_points": morning_range,
                    "initial_stop_price": stop_price,
                    "gross_pnl_points": gross,
                    "cost_points": parameters["cost_per_side"] * 2,
                    "net_pnl_points": net,
                    "end_of_day_position": 0,
                    "event": "vwap_dislocation_trade",
                }
                trades.append(trade)
                event = "vwap_dislocation_trade"
            net = float(trade["net_pnl_points"]) if trade is not None else 0.0
            normalization = float(trade["entry_price"]) if trade is not None else cutoff_close
            period_log.append(
                {
                    "signal_date": day_text,
                    "position": int(trade["position"]) if trade is not None else 0,
                    "net_pnl_points": net,
                    "price_normalized_return": net / normalization,
                    "round_trips": 1 if trade is not None else 0,
                    "end_of_day_position": 0,
                    "event": event,
                }
            )
        if ratio is not None:
            prior_ratios.append(ratio)

    if not period_log:
        raise VwapDislocationResponseError(
            "vwap_dislocation_evaluation_empty",
            "No complete TX minute day is available in the evaluation window",
        )
    returns = [float(item["price_normalized_return"]) for item in period_log]
    total_return = math.prod(1 + value for value in returns) - 1
    mean_return = statistics.mean(returns)
    deviation = statistics.stdev(returns) if len(returns) > 1 else 0.0
    trade_pnls = [float(item["net_pnl_points"]) for item in trades]
    trade_mean = statistics.mean(trade_pnls) if trade_pnls else None
    trade_deviation = statistics.stdev(trade_pnls) if len(trade_pnls) > 1 else None
    trade_t = (
        trade_mean / (trade_deviation / math.sqrt(len(trade_pnls)))
        if trade_mean is not None and trade_deviation not in (None, 0)
        else None
    )
    positive = sum(max(value, 0.0) for value in trade_pnls)
    negative = -sum(min(value, 0.0) for value in trade_pnls)
    return {
        "sample": {
            "start": period_log[0]["signal_date"],
            "end": period_log[-1]["signal_date"],
            "observations": len(period_log),
        },
        "frozen_hypothesis_id": parameters["hypothesis_id"],
        "period_log": period_log,
        "round_trip_log": trades,
        "trade_log": trades,
        "metrics": {
            "total_return_price_normalized": total_return,
            "annualized_return_price_normalized": (
                (1 + total_return) ** (parameters["annualization"] / len(returns)) - 1
                if total_return > -1
                else None
            ),
            "annualized_volatility": deviation * math.sqrt(parameters["annualization"]),
            "sharpe_zero_rate": (
                mean_return / deviation * math.sqrt(parameters["annualization"])
                if deviation
                else None
            ),
            "max_drawdown": _drawdown(returns),
            "round_trips": len(trades),
            "long_round_trips": sum(item["direction"] == "long" for item in trades),
            "short_round_trips": sum(item["direction"] == "short" for item in trades),
            "total_gross_pnl_points": sum(item["gross_pnl_points"] for item in trades),
            "total_pnl_points": sum(trade_pnls),
            "total_pnl_twd_per_contract": sum(trade_pnls) * parameters["point_value"],
            "average_net_pnl_points_per_trade": trade_mean,
            "win_rate": (
                sum(value > 0 for value in trade_pnls) / len(trade_pnls)
                if trade_pnls
                else None
            ),
            "profit_factor": positive / negative if negative else None,
            "trade_pnl_t_statistic": trade_t,
            "trade_pnl_two_sided_normal_p_value": (
                math.erfc(abs(trade_t) / math.sqrt(2)) if trade_t is not None else None
            ),
            "reference_missing_cash_observations": reference_missing_cash,
            "zero_morning_volume_cash_observations": zero_volume_cash,
            "zero_morning_range_cash_observations": zero_range_cash,
            "initial_stop_exits": sum(
                item["exit_reason"].startswith("initial_stop") for item in trades
            ),
            "maximum_daily_round_trips_observed": 1 if trades else 0,
            "round_trip_limit_violations": 0,
            "overnight_exposure_observations": 0,
            "end_of_day_open_position_observations": 0,
        },
        "minute_integrity_evidence": {
            "signal_contract": "TXFR1",
            "information_cutoff": "completed_10:30_bar",
            "entry": "10:31_open",
            "vwap_price": "typical_price",
            "reference_excludes_current_day": True,
            "future_bar_signal_use": False,
            "position_after_day_close": 0,
        },
        "warnings": [
            "Research-only engine; no Agent Signal, Go Runtime, Paper, Risk, Broker, Automation, deployment, or Live effect",
            "The signal uses the completed 10:30 bar and enters only at the 10:31 open",
        ],
    }
