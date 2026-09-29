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


def _validate_contract(
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> tuple[date, date, list[dict[str, Any]], dict[str, Any]]:
    base_parameters = {
        "mechanism": "opening_vwap_acceptance",
        "observation_start_timestamp": "08:46",
        "observation_end_timestamp": "09:15",
        "bar_price_formula": "typical_price_hlc3",
        "weighting_field": "volume",
        "signal_price_field": "close",
        "entry_timestamp": "09:16",
        "exit_timestamp": "13:45",
        "equality_or_zero_volume_result": "cash",
        "maximum_round_trips_per_day": 1,
        "end_of_day_flat": True,
    }
    contracts = {
        "tx-bull-opening-vwap-acceptance-long": {
            "specialist": "bull_long",
            "comparison": "close_strictly_above_vwap",
            "regime_direction": "Bull",
            "position": 1,
            "trade_direction": "long",
        },
        "tx-bear-opening-vwap-acceptance-short": {
            "specialist": "bear_short",
            "comparison": "close_strictly_below_vwap",
            "regime_direction": "Bear",
            "position": -1,
            "trade_direction": "short",
        },
    }
    contract = contracts.get(hypothesis.get("hypothesis_id"))
    expected_parameters = (
        {
            **base_parameters,
            "specialist": contract["specialist"],
            "comparison": contract["comparison"],
        }
        if contract is not None
        else None
    )
    expected_regime = (
        {
            "attribution_lag": "prior_complete_day",
            "applicable": [
                {
                    "direction": contract["regime_direction"],
                    "volatility": ["Low", "Normal", "High"],
                    "allowed_positions": [contract["trade_direction"]],
                }
            ],
            "all_other_regimes": "cash",
        }
        if contract is not None
        else None
    )
    expected_execution = {
        "entry": "09:16 bar open",
        "exit": "13:45 bar close",
        "stop_loss": "none",
        "take_profit": "none",
        "overnight_exposure": "forbidden",
        "end_of_day_position": 0,
    }
    if (
        contract is None
        or hypothesis.get("parameters") != expected_parameters
        or hypothesis.get("regime_contract") != expected_regime
        or hypothesis.get("regime_attribution_lag") != "prior_complete_day"
        or hypothesis.get("execution_contract") != expected_execution
        or hypothesis.get("coverage_gate")
        != {"minimum_total": 100, "recent_oos_1": 30, "recent_oos_2": 30}
    ):
        raise OpeningVwapAcceptanceIntradayError(
            "opening_vwap_hypothesis_invalid",
            "Only the frozen Bull or Bear opening VWAP acceptance contract is supported",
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
        or config.get("specialist") != contract["specialist"]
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
            "Opening VWAP run must use its frozen specialist pre-holdout config",
        )
    return evaluation_start, evaluation_end, expected_windows, contract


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


def opening_vwap_values(bars: list[dict[str, Any]]) -> tuple[float, float] | None:
    """Use only the first 30 complete bars; no entry or later price is read."""
    if len(bars) != 30:
        return None
    try:
        rows = [[float(bar[field]) for field in ("open", "high", "low", "close", "volume")] for bar in bars]
        if any(any(not math.isfinite(value) for value in row) or min(row[:4]) <= 0 or row[4] < 0 or row[1] < max(row[0], row[2], row[3]) or row[2] > min(row[0], row[1], row[3]) for row in rows):
            raise ValueError("invalid OHLC or volume")
        prices = [(float(bar["high"]) + float(bar["low"]) + float(bar["close"])) / 3 for bar in bars]
        volumes = [float(bar["volume"]) for bar in bars]
        closing = float(bars[-1]["close"])
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise OpeningVwapAcceptanceIntradayError("opening_vwap_bar_invalid", "Opening window requires finite positive consistent OHLC and nonnegative volume") from exc
    if any(not math.isfinite(value) or value <= 0 for value in [*prices, closing]) or any(not math.isfinite(value) or value < 0 for value in volumes) or sum(volumes) <= 0:
        return None
    return sum(price * volume for price, volume in zip(prices, volumes)) / sum(volumes), closing


def evaluate_opening_vwap_acceptance_bull_intraday(
    series: list[dict[str, Any]],
    minute_days: list[dict[str, Any]],
    regime_tags: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> dict[str, Any]:
    """Trade the frozen Bull-long or Bear-short opening-VWAP specialist."""

    evaluation_start, evaluation_end, windows, contract = _validate_contract(config, hypothesis)
    cost_per_side = float(config["cost_points_per_side"])
    expected_regime_direction = contract["regime_direction"]
    configured_position = int(contract["position"])
    trade_direction = str(contract["trade_direction"])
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
    opportunity_log: list[dict[str, Any]] = []
    period_log: list[dict[str, Any]] = []
    incomplete_day_cash = 0
    zero_volume_cash = 0
    non_acceptance_cash = 0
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
            opening_values = opening_vwap_values(opening_bars)
            if opening_values is None:
                reason = "zero_or_invalid_opening_volume"
                zero_volume_cash += 1
            else:
                opening_vwap, signal_close = opening_values
                accepted = (
                    signal_close > opening_vwap
                    if configured_position > 0
                    else signal_close < opening_vwap
                )
                if not accepted:
                    reason = (
                        "close_not_strictly_above_opening_vwap"
                        if configured_position > 0
                        else "close_not_strictly_below_opening_vwap"
                    )
                    non_acceptance_cash += 1
                else:
                    entry_price = float(bars[30]["open"])
                    exit_price = float(bars[299]["close"])
                    raw_gross = (exit_price - entry_price) * configured_position
                    hard_regime_eligible = (
                        direction == expected_regime_direction
                        and volatility in {"Low", "Normal", "High"}
                    )
                    opportunity_log.append(
                        {
                            "opportunity_id": f"bear-vwap-{day_text}",
                            "strategy_id": str(hypothesis["hypothesis_id"]),
                            "mechanism": "trend_continuation",
                            "features_as_of": f"{prior_date}T13:45:00+08:00",
                            "decision_at": f"{day_text}T08:15:00+08:00",
                            "outcome_at": f"{day_text}T13:45:00+08:00",
                            "gross_pnl_points": raw_gross,
                            "policy_evidence": {
                                "hard_regime_eligible": 1.0 if hard_regime_eligible else 0.0,
                                "trailing_return_60": regime.get("evidence", {}).get("trailing_return"),
                                "sma120_distance_fraction": regime.get("evidence", {}).get("sma_distance_fraction"),
                                "volatility_percentile": regime.get("evidence", {}).get("volatility_percentile"),
                            },
                            "regime_direction": direction,
                            "regime_volatility": volatility,
                        }
                    )
                    if not hard_regime_eligible:
                        reason = "prior_regime_not_applicable"
                        forbidden_regime_cash += 1
                    else:
                        position = configured_position
                        reason = (
                            "prior_bull_close_strictly_above_opening_vwap"
                            if configured_position > 0
                            else "prior_bear_close_strictly_below_opening_vwap"
                        )
                        gross = raw_gross
                        net = gross - 2 * cost_per_side
                        trade = {
                            "signal_date": day_text,
                            "entry_date": day_text,
                            "exit_date": day_text,
                            "contract": "TXFR1",
                            "direction": trade_direction,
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
                        key = f"{expected_regime_direction}|{volatility}"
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
    positive_net_total = sum(value for value in net_values if value > 0)
    net_total = sum(net_values)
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
            "long_round_trips": len(round_trips) if configured_position > 0 else 0,
            "short_round_trips": len(round_trips) if configured_position < 0 else 0,
            "gross_pnl_points": sum(gross_values),
            "total_cost_points": len(round_trips) * 2 * cost_per_side,
            "net_pnl_points": net_total,
            "average_net_pnl_points": net_total / len(round_trips) if round_trips else None,
            "win_rate": sum(value > 0 for value in net_values) / len(net_values) if net_values else None,
            "largest_winner_pnl_points": largest_winner,
            "largest_winner_share_of_positive_pnl": (
                largest_winner / positive_net_total
                if largest_winner is not None and positive_net_total > 0
                else None
            ),
            "largest_winner_share_of_net_pnl": (
                largest_winner / net_total
                if largest_winner is not None and net_total > 0
                else None
            ),
            "net_without_largest_winner_points": net_total - largest_winner if largest_winner is not None else None,
            "incomplete_minute_day_cash_observations": incomplete_day_cash,
            "zero_volume_cash_observations": zero_volume_cash,
            "non_acceptance_cash_observations": non_acceptance_cash,
            "equality_or_below_vwap_cash_observations": non_acceptance_cash if configured_position > 0 else 0,
            "equality_or_above_vwap_cash_observations": non_acceptance_cash if configured_position < 0 else 0,
            "forbidden_regime_cash_observations": forbidden_regime_cash,
            "end_of_day_open_positions": 0,
        },
        "round_trip_log": round_trips,
        "opportunity_log": opportunity_log,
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
            "Research-only opening VWAP result; it cannot authorize Signal, Paper, Risk, Broker, or Live",
            "Only bounded snapshots ending no later than 2025-08-19 are permitted",
        ],
    }
