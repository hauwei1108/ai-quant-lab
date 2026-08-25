"""Research-only prior-Regime opening VWAP acceptance evaluator."""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo


TAIPEI = ZoneInfo("Asia/Taipei")


class OpeningVwapAcceptanceIntradayError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise OpeningVwapAcceptanceIntradayError(
            "opening_vwap_date_invalid",
            "Opening VWAP input contains an invalid date",
        ) from exc


def _validate_contract(config: dict[str, Any], hypothesis: dict[str, Any]) -> tuple[date, date, list[dict[str, Any]]]:
    expected_parameters = {
        "mechanism": "opening_vwap_acceptance",
        "specialist": "bull_long",
        "observation_start_timestamp": "08:46",
        "observation_end_timestamp": "09:15",
        "bar_price_formula": "typical_price_hlc3",
        "weighting_field": "volume",
        "signal_price_field": "close",
        "comparison": "close_strictly_above_vwap",
        "entry_timestamp": "09:16",
        "exit_timestamp": "13:45",
        "equality_or_zero_volume_result": "cash",
        "maximum_round_trips_per_day": 1,
        "end_of_day_flat": True,
    }
    expected_regime = {
        "attribution_lag": "prior_complete_day",
        "applicable": [
            {
                "direction": "Bull",
                "volatility": ["Low", "Normal", "High"],
                "allowed_positions": ["long"],
            }
        ],
        "all_other_regimes": "cash",
    }
    expected_execution = {
        "entry": "09:16 bar open",
        "exit": "13:45 bar close",
        "stop_loss": "none",
        "take_profit": "none",
        "overnight_exposure": "forbidden",
        "end_of_day_position": 0,
    }
    if (
        hypothesis.get("hypothesis_id") != "tx-bull-opening-vwap-acceptance-long"
        or hypothesis.get("parameters") != expected_parameters
        or hypothesis.get("regime_contract") != expected_regime
        or hypothesis.get("regime_attribution_lag") != "prior_complete_day"
        or hypothesis.get("execution_contract") != expected_execution
        or hypothesis.get("coverage_gate")
        != {"minimum_total": 100, "recent_oos_1": 30, "recent_oos_2": 30}
    ):
        raise OpeningVwapAcceptanceIntradayError(
            "opening_vwap_hypothesis_invalid",
            "Only the frozen Bull opening VWAP acceptance contract is supported",
        )

    evaluation_start = _day(config.get("evaluation_start_date", config.get("start_date")))
    evaluation_end = _day(config.get("evaluation_end_date", config.get("end_date")))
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
        {"name": "recent_oos_1", "start": "2020-03-23", "end": "2022-12-30"},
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
    if (
        config.get("status") != "frozen"
        or config.get("mode") != "research"
        or config.get("product") != "TX"
        or config.get("session") != "day"
        or config.get("specialist") != "bull_long"
        or _day(config.get("start_date")) != date(2020, 3, 23)
        or _day(config.get("end_date")) != date(2025, 8, 19)
        or evaluation_start != date(2020, 3, 23)
        or evaluation_end != date(2025, 8, 19)
        or normalized_windows != expected_windows
        or normalized_final_unseen
        != {"start": "2025-08-20", "end": "2026-08-19", "access": "sealed"}
        or config.get("parameter_search") != "forbidden"
        or float(config.get("cost_points_per_side", -1)) not in {6.0, 8.0}
    ):
        raise OpeningVwapAcceptanceIntradayError(
            "opening_vwap_config_invalid",
            "Opening VWAP run must use the frozen Bull pre-holdout config",
        )
    return evaluation_start, evaluation_end, expected_windows


def _complete_bars(day_text: str, minute_day: dict[str, Any] | None) -> list[dict[str, Any]] | None:
    if (
        not isinstance(minute_day, dict)
        or minute_day.get("contract") != "TXFR1"
        or not isinstance(minute_day.get("bars"), list)
        or len(minute_day["bars"]) != 300
    ):
        return None
    trading_day = _day(day_text)
    expected_start = datetime.combine(trading_day, datetime.min.time(), tzinfo=TAIPEI).replace(hour=8, minute=46)
    bars: list[dict[str, Any]] = []
    for index, raw in enumerate(minute_day["bars"]):
        if not isinstance(raw, dict):
            return None
        try:
            timestamp = datetime.fromisoformat(str(raw.get("timestamp")))
            values = tuple(float(raw[field]) for field in ("open", "high", "low", "close", "volume"))
        except (KeyError, TypeError, ValueError, OverflowError):
            return None
        bar_open, high, low, close, volume = values
        if (
            timestamp != expected_start + timedelta(minutes=index)
            or not all(math.isfinite(value) for value in values)
            or min(bar_open, high, low, close) <= 0
            or high < max(bar_open, close)
            or low > min(bar_open, close)
            or low > high
        ):
            return None
        if volume < 0:
            return None
        bars.append(raw)
    return bars


def evaluate_opening_vwap_acceptance_bull_intraday(
    series: list[dict[str, Any]],
    minute_days: list[dict[str, Any]],
    regime_tags: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> dict[str, Any]:
    """Trade same-day 09:16-to-13:45 long after strict 09:15 VWAP acceptance."""

    evaluation_start, evaluation_end, windows = _validate_contract(config, hypothesis)
    cost_per_side = float(config["cost_points_per_side"])
    minute_by_date = {str(item.get("date")): item for item in minute_days}
    if len(minute_by_date) != len(minute_days):
        raise OpeningVwapAcceptanceIntradayError(
            "opening_vwap_minute_duplicate",
            "Opening VWAP minute input contains duplicate trading dates",
        )
    regime_by_date = {str(tag.get("date")): tag for tag in regime_tags}
    if len(regime_by_date) != len(regime_tags):
        raise OpeningVwapAcceptanceIntradayError(
            "opening_vwap_regime_duplicate",
            "Opening VWAP Regime input contains duplicate dates",
        )

    round_trips: list[dict[str, Any]] = []
    period_log: list[dict[str, Any]] = []
    incomplete_day_cash = 0
    zero_volume_cash = 0
    equality_or_below_cash = 0
    forbidden_regime_cash = 0
    by_regime: dict[str, dict[str, Any]] = {}

    for index, observation in enumerate(series):
        day_text = str(observation.get("date"))
        trading_day = _day(day_text)
        if not evaluation_start <= trading_day <= evaluation_end:
            continue
        prior_date = str(series[index - 1].get("date")) if index > 0 else None
        regime = regime_by_date.get(prior_date or "", {})
        direction = str(regime.get("direction", "uncertain"))
        volatility = str(regime.get("volatility", "uncertain"))
        bars = _complete_bars(day_text, minute_by_date.get(day_text))
        position = 0
        reason = "incomplete_txfr1_day"
        opening_vwap = signal_close = entry_price = exit_price = None
        gross = net = 0.0
        if bars is None:
            incomplete_day_cash += 1
        else:
            opening_bars = bars[:30]
            total_volume = sum(float(bar["volume"]) for bar in opening_bars)
            if not math.isfinite(total_volume) or total_volume <= 0:
                reason = "zero_or_invalid_opening_volume"
                zero_volume_cash += 1
            else:
                weighted_sum = sum(
                    ((float(bar["high"]) + float(bar["low"]) + float(bar["close"])) / 3.0)
                    * float(bar["volume"])
                    for bar in opening_bars
                )
                opening_vwap = weighted_sum / total_volume
                signal_close = float(bars[29]["close"])
                if not signal_close > opening_vwap:
                    reason = "close_not_strictly_above_opening_vwap"
                    equality_or_below_cash += 1
                elif direction != "Bull" or volatility not in {"Low", "Normal", "High"}:
                    reason = "prior_regime_not_applicable"
                    forbidden_regime_cash += 1
                else:
                    position = 1
                    reason = "prior_bull_close_strictly_above_opening_vwap"
                    entry_price = float(bars[30]["open"])
                    exit_price = float(bars[299]["close"])
                    gross = exit_price - entry_price
                    net = gross - 2 * cost_per_side
                    trade = {
                        "signal_date": day_text,
                        "entry_date": day_text,
                        "exit_date": day_text,
                        "contract": "TXFR1",
                        "direction": "long",
                        "information_cutoff": f"{day_text}T09:15:00+08:00",
                        "entry_timestamp": f"{day_text}T09:16:00+08:00",
                        "exit_timestamp": f"{day_text}T13:45:00+08:00",
                        "entry_price": entry_price,
                        "exit_price": exit_price,
                        "opening_vwap": opening_vwap,
                        "signal_close": signal_close,
                        "gross_pnl_points": gross,
                        "total_cost_points": 2 * cost_per_side,
                        "net_pnl_points": net,
                        "exit_reason": "end_of_day_flat",
                        "end_of_day_position": 0,
                        "regime_information_date": prior_date,
                        "regime_direction": direction,
                        "regime_volatility": volatility,
                    }
                    round_trips.append(trade)
                    key = f"Bull|{volatility}"
                    bucket = by_regime.setdefault(
                        key,
                        {"round_trips": 0, "gross_pnl_points": 0.0, "total_cost_points": 0.0, "net_pnl_points": 0.0},
                    )
                    bucket["round_trips"] += 1
                    bucket["gross_pnl_points"] += gross
                    bucket["total_cost_points"] += 2 * cost_per_side
                    bucket["net_pnl_points"] += net
        period_log.append(
            {
                "date": day_text,
                "regime_information_date": prior_date,
                "regime_direction": direction,
                "regime_volatility": volatility,
                "opening_vwap": opening_vwap,
                "signal_close": signal_close,
                "position": position,
                "reason": reason,
                "gross_pnl_points": gross,
                "net_pnl_points": net,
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
            "round_trips": sum(_day(window["start"]) <= _day(trade["entry_date"]) <= _day(window["end"]) for trade in round_trips),
            "gross_pnl_points": sum(float(trade["gross_pnl_points"]) for trade in round_trips if _day(window["start"]) <= _day(trade["entry_date"]) <= _day(window["end"])),
            "total_cost_points": sum(float(trade["total_cost_points"]) for trade in round_trips if _day(window["start"]) <= _day(trade["entry_date"]) <= _day(window["end"])),
            "net_pnl_points": sum(float(trade["net_pnl_points"]) for trade in round_trips if _day(window["start"]) <= _day(trade["entry_date"]) <= _day(window["end"])),
        }
        for window in windows
    }
    return {
        "metrics": {
            "round_trips": len(round_trips),
            "long_round_trips": len(round_trips),
            "short_round_trips": 0,
            "gross_pnl_points": sum(gross_values),
            "total_cost_points": len(round_trips) * 2 * cost_per_side,
            "net_pnl_points": sum(net_values),
            "largest_winner_pnl_points": largest_winner,
            "net_without_largest_winner_points": sum(net_values) - largest_winner if largest_winner is not None else None,
            "incomplete_minute_day_cash_observations": incomplete_day_cash,
            "zero_volume_cash_observations": zero_volume_cash,
            "equality_or_below_vwap_cash_observations": equality_or_below_cash,
            "forbidden_regime_cash_observations": forbidden_regime_cash,
            "end_of_day_open_positions": 0,
        },
        "round_trip_log": round_trips,
        "period_log": period_log,
        "recent_oos_window_metrics": recent_metrics,
        "regime_evidence": {"by_regime": dict(sorted(by_regime.items()))},
        "integrity": {
            "future_regime_observations_used": 0,
            "post_sealed_history_observations_used": 0,
            "forbidden_regime_exposures": 0,
            "multiple_round_trips_same_day": 0,
            "overnight_exposure_observations": 0,
            "end_of_day_open_positions": 0,
            "wrong_entry_or_exit_timestamp_observations": 0,
        },
        "warnings": [
            "Research-only Bull opening VWAP result; it cannot authorize Signal, Paper, Risk, Broker, or Live",
            "Only bounded snapshots ending no later than 2025-08-19 are permitted",
        ],
    }
