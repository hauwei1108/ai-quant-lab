"""Research-only Bull market-cap leadership continuation evaluator."""

from __future__ import annotations

import math
import statistics
from datetime import date
from typing import Any


class MarketCapLeadershipIntradayError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise MarketCapLeadershipIntradayError(
            "market_cap_leadership_date_invalid",
            "Market-cap leadership input contains an invalid date",
        ) from exc


def _max_drawdown(returns: list[float]) -> float:
    equity = peak = 1.0
    drawdown = 0.0
    for value in returns:
        equity *= 1 + value
        peak = max(peak, equity)
        drawdown = min(drawdown, equity / peak - 1)
    return drawdown


def _regime_evidence(
    period_log: list[dict[str, Any]],
    round_trips: list[dict[str, Any]],
) -> dict[str, Any]:
    buckets: dict[str, dict[str, Any]] = {}
    for period in period_log:
        key = f"{period['regime_direction']}|{period['regime_volatility']}"
        bucket = buckets.setdefault(
            key,
            {
                "observations": 0,
                "round_trips": 0,
                "long_round_trips": 0,
                "short_round_trips": 0,
                "net_pnl_points": 0.0,
                "win_rate": None,
                "best_trade_pnl_points": None,
                "pnl_without_best_trade_points": None,
            },
        )
        bucket["observations"] += 1
    for trade in round_trips:
        key = f"{trade['regime_direction']}|{trade['regime_volatility']}"
        bucket = buckets[key]
        bucket["round_trips"] += 1
        bucket["long_round_trips"] += 1
        bucket["net_pnl_points"] += float(trade["net_pnl_points"])
    for key, bucket in buckets.items():
        values = [
            float(trade["net_pnl_points"])
            for trade in round_trips
            if f"{trade['regime_direction']}|{trade['regime_volatility']}" == key
        ]
        if values:
            best = max(values)
            bucket["win_rate"] = sum(value > 0 for value in values) / len(values)
            bucket["best_trade_pnl_points"] = best
            bucket["pnl_without_best_trade_points"] = bucket["net_pnl_points"] - best
    return {"by_regime": dict(sorted(buckets.items()))}


def _validate_contract(config: dict[str, Any], hypothesis: dict[str, Any]) -> dict[str, Any]:
    if hypothesis.get("hypothesis_id") != "taiwan-market-cap-leadership-bull-continuation":
        raise MarketCapLeadershipIntradayError(
            "market_cap_leadership_hypothesis_unsupported",
            "Only the frozen Bull market-cap leadership hypothesis is supported",
        )
    parameters = hypothesis.get("parameters")
    expected = {
        "source_product": "TAIWAN-MARKET-CAP-NARROW-LEADERSHIP",
        "source_dataset": "TaiwanStockMarketCapLeadership",
        "market_cap_weighted_field": "market_cap_weighted_intraday_return",
        "cross_sectional_median_field": "cross_sectional_median_intraday_return",
        "require_positive_market_cap_weighted_return": True,
        "require_market_cap_weighted_above_median": True,
        "require_tx_signal_day_direction": False,
        "regime_gate_enabled": True,
        "regime_attribution_lag": "prior_completed_day",
        "minimum_trading_days_to_expiry": 3,
        "maximum_calendar_gap_days": 4,
        "maximum_round_trips_per_day": 1,
        "end_of_day_flat": True,
    }
    eligibility = hypothesis.get("regime_eligibility")
    applicable = eligibility.get("applicable") if isinstance(eligibility, dict) else None
    if (
        not isinstance(parameters, dict)
        or any(parameters.get(key) != value for key, value in expected.items())
        or hypothesis.get("regime_attribution_lag") != "prior_completed_day"
        or applicable
        != [
            {
                "direction": "Bull",
                "volatility": ["Low", "Normal", "High"],
                "allowed_positions": ["long"],
            }
        ]
    ):
        raise MarketCapLeadershipIntradayError(
            "market_cap_leadership_parameters_invalid",
            "Bull market-cap leadership frozen parameters are invalid",
        )
    for field in (
        "source_product",
        "market_cap_weighted_field",
        "cross_sectional_median_field",
        "require_positive_market_cap_weighted_return",
        "require_market_cap_weighted_above_median",
        "require_tx_signal_day_direction",
        "minimum_trading_days_to_expiry",
        "maximum_calendar_gap_days",
    ):
        if config.get(field) != expected[field]:
            raise MarketCapLeadershipIntradayError(
                "market_cap_leadership_parameters_changed",
                "Bull market-cap leadership config changed a frozen parameter",
            )
    if config.get("session") != "day":
        raise MarketCapLeadershipIntradayError(
            "market_cap_leadership_config_invalid",
            "Bull market-cap leadership execution must use the TX day session",
        )
    return expected


def evaluate_market_cap_leadership_bull_intraday(
    series: list[dict[str, Any]],
    leadership_rows: list[dict[str, Any]],
    regime_tags: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> dict[str, Any]:
    """Trade the next complete TX day after a completed Bull leadership signal."""

    parameters = _validate_contract(config, hypothesis)
    cost_per_side = float(config.get("cost_points_per_side", -1))
    annualization = int(config.get("annualization_periods", 0))
    point_value = float(config.get("point_value_twd", 0))
    if cost_per_side < 0 or annualization <= 0 or point_value <= 0:
        raise MarketCapLeadershipIntradayError(
            "market_cap_leadership_config_invalid",
            "Bull market-cap leadership reporting or cost config is invalid",
        )
    leadership_by_date: dict[str, tuple[float, float]] = {}
    for row in leadership_rows:
        day_text = str(row.get("date"))
        try:
            weighted = float(row["market_cap_weighted_intraday_return"])
            median = float(row["cross_sectional_median_intraday_return"])
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise MarketCapLeadershipIntradayError(
                "market_cap_leadership_row_invalid",
                "Market-cap leadership row is invalid",
            ) from exc
        if (
            day_text in leadership_by_date
            or not math.isfinite(weighted)
            or not math.isfinite(median)
            or row.get("observation_status") != "complete"
            or row.get("decision_usable_from") != "next_trading_day_only"
        ):
            raise MarketCapLeadershipIntradayError(
                "market_cap_leadership_row_invalid",
                "Market-cap leadership row violates its research data contract",
            )
        _day(day_text)
        leadership_by_date[day_text] = (weighted, median)

    regime_by_date = {str(tag.get("date")): tag for tag in regime_tags}
    if len(regime_by_date) != len(regime_tags):
        raise MarketCapLeadershipIntradayError(
            "market_cap_leadership_regime_duplicate",
            "Bull market-cap leadership input contains duplicate Regime dates",
        )
    evaluation_start = _day(config.get("evaluation_start_date", config.get("start_date")))
    evaluation_end = _day(config.get("evaluation_end_date", config.get("end_date")))
    recent_windows = config.get("recent_oos_windows")
    if (
        not isinstance(recent_windows, list)
        or len(recent_windows) != 2
        or not all(isinstance(item, dict) for item in recent_windows)
        or [item.get("name") for item in recent_windows] != ["recent_oos_1", "recent_oos_2"]
    ):
        raise MarketCapLeadershipIntradayError(
            "market_cap_leadership_config_invalid",
            "Bull market-cap leadership config must freeze both recent OOS windows",
        )
    normalized_windows = [
        {"name": str(item["name"]), "start": _day(item.get("start")), "end": _day(item.get("end"))}
        for item in recent_windows
    ]
    if (
        any(item["start"] > item["end"] for item in normalized_windows)
        or normalized_windows[0]["end"] >= normalized_windows[1]["start"]
    ):
        raise MarketCapLeadershipIntradayError(
            "market_cap_leadership_config_invalid",
            "Bull market-cap leadership recent OOS windows must be ordered and non-overlapping",
        )

    round_trips: list[dict[str, Any]] = []
    period_log: list[dict[str, Any]] = []
    daily_returns: list[float] = []
    missing_signal = 0
    contract_change_cash = 0
    calendar_gap_cash = 0
    expiry_cash = 0
    regime_gate_cash = 0
    non_leadership_cash = 0

    for index, signal in enumerate(series[:-1]):
        signal_date = str(signal.get("date"))
        execution = series[index + 1]
        execution_date = str(execution.get("date"))
        if not (
            evaluation_start <= _day(signal_date)
            and _day(execution_date) <= evaluation_end
        ):
            continue
        leadership = leadership_by_date.get(signal_date)
        reason = "leadership_data_missing"
        position = 0
        weighted = median = None
        if leadership is None:
            missing_signal += 1
        else:
            weighted, median = leadership
            if weighted > 0 and weighted > median:
                position = 1
                reason = "positive_weighted_above_median_bull_long"
            else:
                reason = "nonpositive_or_not_above_median"
                non_leadership_cash += 1

        regime_information_date = str(series[index - 1].get("date")) if index > 0 else None
        regime = regime_by_date.get(regime_information_date or "", {})
        regime_direction = str(regime.get("direction", "uncertain"))
        regime_volatility = str(regime.get("volatility", "uncertain"))
        if position and not (
            regime_direction == "Bull" and regime_volatility in {"Low", "Normal", "High"}
        ):
            position = 0
            reason = "regime_gate_cash"
            regime_gate_cash += 1
        if position and (
            _day(execution_date) <= _day(signal_date)
            or (_day(execution_date) - _day(signal_date)).days
            > int(parameters["maximum_calendar_gap_days"])
        ):
            position = 0
            reason = "calendar_gap_before_execution"
            calendar_gap_cash += 1
        contract = str(signal.get("contract") or "")
        if position and (not contract or contract != str(execution.get("contract") or "")):
            position = 0
            reason = "contract_changed_before_execution"
            contract_change_cash += 1
        if position and any(
            item.get("verified_last_trading_day") is None
            or item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"])
            < int(parameters["minimum_trading_days_to_expiry"])
            for item in (signal, execution)
        ):
            position = 0
            reason = "expiry_not_safe"
            expiry_cash += 1

        gross = net = normalized_return = 0.0
        if position:
            if any(item.get(field) is None for item in (signal, execution) for field in ("open", "close")):
                raise MarketCapLeadershipIntradayError(
                    "intraday_contract_price_missing",
                    "Signal-day or execution-day open or close is missing",
                )
            gross = float(execution["close"]) - float(execution["open"])
            net = gross - 2 * cost_per_side
            normalized_return = net / float(execution["open"])
            round_trips.append(
                {
                    "signal_date": signal_date,
                    "entry_date": execution_date,
                    "exit_date": execution_date,
                    "contract": contract,
                    "direction": "long",
                    "entry_price": float(execution["open"]),
                    "exit_price": float(execution["close"]),
                    "gross_pnl_points": gross,
                    "total_cost_points": 2 * cost_per_side,
                    "net_pnl_points": net,
                    "entry_reason": reason,
                    "exit_reason": "end_of_day_flat",
                    "regime_direction": regime_direction,
                    "regime_volatility": regime_volatility,
                    "regime_information_date": regime_information_date,
                }
            )
        daily_returns.append(normalized_return)
        period_log.append(
            {
                "signal_date": signal_date,
                "execution_date": execution_date,
                "market_cap_weighted_intraday_return": weighted,
                "cross_sectional_median_intraday_return": median,
                "position": position,
                "reason": reason,
                "regime_direction": regime_direction,
                "regime_volatility": regime_volatility,
                "regime_information_date": regime_information_date,
                "gross_pnl_points": gross,
                "net_pnl_points": net,
                "end_of_day_position": 0,
            }
        )

    net_values = [float(item["net_pnl_points"]) for item in round_trips]
    gross_values = [float(item["gross_pnl_points"]) for item in round_trips]
    largest_winner = max(net_values) if net_values else None
    recent_window_metrics = {
        window["name"]: {
            "start": window["start"].isoformat(),
            "end": window["end"].isoformat(),
            "round_trips": sum(
                window["start"] <= _day(trade["signal_date"])
                and _day(trade["entry_date"]) <= window["end"]
                for trade in round_trips
            ),
            "net_pnl_points": sum(
                float(trade["net_pnl_points"])
                for trade in round_trips
                if window["start"] <= _day(trade["signal_date"])
                and _day(trade["entry_date"]) <= window["end"]
            ),
        }
        for window in normalized_windows
    }
    mean_return = statistics.mean(daily_returns) if daily_returns else 0.0
    stdev = statistics.stdev(daily_returns) if len(daily_returns) > 1 else 0.0
    return {
        "metrics": {
            "round_trips": len(round_trips),
            "long_round_trips": len(round_trips),
            "short_round_trips": 0,
            "gross_pnl_points": sum(gross_values),
            "total_cost_points": len(round_trips) * 2 * cost_per_side,
            "net_pnl_points": sum(net_values),
            "largest_winner_pnl_points": largest_winner,
            "net_without_largest_winner_points": (
                sum(net_values) - largest_winner if largest_winner is not None else None
            ),
            "win_rate": sum(value > 0 for value in net_values) / len(net_values) if net_values else None,
            "total_return_price_normalized": sum(daily_returns),
            "sharpe_zero_rate": mean_return / stdev * math.sqrt(annualization) if stdev > 0 else None,
            "max_drawdown": _max_drawdown(daily_returns),
            "contract_change_cash_observations": contract_change_cash,
            "calendar_gap_cash_observations": calendar_gap_cash,
            "expiry_cash_observations": expiry_cash,
            "regime_gate_cash_observations": regime_gate_cash,
            "missing_signal_observations": missing_signal,
            "non_leadership_cash_observations": non_leadership_cash,
            "end_of_day_open_positions": 0,
        },
        "round_trip_log": round_trips,
        "period_log": period_log,
        "recent_oos_window_metrics": recent_window_metrics,
        "regime_evidence": _regime_evidence(period_log, round_trips),
        "integrity": {
            "future_market_cap_observations_used": 0,
            "duplicate_market_cap_dates": 0,
            "held_contract_substitutions": 0,
            "overnight_exposure_observations": 0,
            "end_of_day_open_positions": 0,
            "forbidden_regime_exposures": 0,
        },
        "warnings": [
            "Research-only Bull market-cap leadership result; it cannot authorize Signal, Paper, Risk, Broker, or Live",
            "FinMind market-cap aggregate is used only from the next trading day and has unknown exact daily finalization time",
        ],
    }
