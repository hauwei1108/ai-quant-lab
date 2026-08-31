"""Bounded exploratory performance for the frozen Bear-Friday rule."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
import math
from typing import Any


class BearFridayIntradayError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise BearFridayIntradayError(
            "bear_friday_date_invalid",
            "Bear-Friday input date is invalid",
        ) from exc


def evaluate_bear_friday_intraday(
    series: list[dict[str, Any]],
    regime_tags: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> dict[str, Any]:
    """Short the exact eligible Friday open-to-close observations."""

    expected_parameters = {
        "timezone": "Asia/Taipei",
        "eligible_iso_weekday": 5,
        "holiday_substitution": "none",
        "preholiday_filter": "none",
        "regime_gate_enabled": True,
        "regime_attribution_lag": "prior_completed_day",
        "minimum_trading_days_to_expiry": 3,
        "maximum_prior_regime_calendar_gap_days": 4,
        "maximum_round_trips_per_day": 1,
        "end_of_day_flat": True,
    }
    expected_windows = [
        {"name": "old_stress", "start": "2010-01-04", "end": "2018-12-28"},
        {"name": "recent_oos_1", "start": "2019-01-02", "end": "2022-12-30"},
        {"name": "recent_oos_2", "start": "2023-01-03", "end": "2025-08-19"},
    ]
    raw_windows = config.get("evaluation_windows")
    normalized_windows = (
        [
            {"name": str(item.get("name")), "start": str(item.get("start")), "end": str(item.get("end"))}
            for item in raw_windows
        ]
        if isinstance(raw_windows, list) and all(isinstance(item, dict) for item in raw_windows)
        else None
    )
    raw_final_unseen = config.get("final_unseen_history")
    normalized_final_unseen = (
        {
            "start": str(raw_final_unseen.get("start")),
            "end": str(raw_final_unseen.get("end")),
            "access": raw_final_unseen.get("access"),
        }
        if isinstance(raw_final_unseen, dict)
        else None
    )
    if (
        hypothesis.get("hypothesis_id") != "tx-bear-friday-de-risking-exploratory-reassessment"
        or hypothesis.get("engine_id") != "tx-bear-friday-de-risking-intraday"
        or hypothesis.get("parameters") != expected_parameters
        or hypothesis.get("evaluation_use") != "exploratory_performance_screen_only"
        or config.get("status") != "frozen"
        or config.get("mode") != "research"
        or config.get("engine_id") != hypothesis.get("engine_id")
        or config.get("product") != "TX"
        or config.get("session") != "day"
        or _day(config.get("start_date")) != date(2010, 1, 4)
        or _day(config.get("end_date")) != date(2025, 8, 19)
        or _day(config.get("evaluation_start_date")) != date(2010, 1, 4)
        or _day(config.get("evaluation_end_date")) != date(2025, 8, 19)
        or normalized_windows != expected_windows
        or normalized_final_unseen
        != {"start": "2025-08-20", "end": "2026-08-19", "access": "sealed"}
        or config.get("parameter_search") != "forbidden"
        or float(config.get("cost_points_per_side", -1)) not in {6.0, 8.0}
        or config.get("evaluation_use") != "exploratory_performance_screen_only"
    ):
        raise BearFridayIntradayError(
            "bear_friday_performance_contract_invalid",
            "Bear-Friday performance must use the exact frozen pre-holdout contract",
        )
    if len(series) != len(regime_tags):
        raise BearFridayIntradayError(
            "bear_friday_regime_alignment_invalid",
            "Bear-Friday Regime tags do not align with TX observations",
        )

    windows = {
        item["name"]: (_day(item["start"]), _day(item["end"])) for item in expected_windows
    }
    events: list[dict[str, Any]] = []
    friday_market_observations = 0
    for index in range(1, len(series)):
        prior = series[index - 1]
        execution = series[index]
        prior_tag = regime_tags[index - 1]
        execution_date = _day(execution.get("date"))
        if not date(2010, 1, 4) <= execution_date <= date(2025, 8, 19):
            continue
        if execution_date.isoweekday() != 5:
            continue
        friday_market_observations += 1
        prior_date = _day(prior.get("date"))
        if prior_date >= execution_date or (execution_date - prior_date).days > 4:
            continue
        if prior_tag.get("direction") != "Bear" or prior_tag.get("volatility") not in {"Low", "Normal", "High"}:
            continue
        contract = str(execution.get("contract") or "")
        if not contract:
            continue
        try:
            open_price = float(execution["open"])
            close_price = float(execution["close"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if not all(math.isfinite(value) and value > 0 for value in (open_price, close_price)):
            continue
        if (
            execution.get("verified_last_trading_day") is None
            or execution.get("trading_days_to_last_trading_day") is None
            or int(execution["trading_days_to_last_trading_day"]) < 3
        ):
            continue
        events.append(
            {
                "regime_information_date": prior_date.isoformat(),
                "entry_date": execution_date.isoformat(),
                "exit_date": execution_date.isoformat(),
                "contract": contract,
                "direction": "short",
                "regime_direction": "Bear",
                "regime_volatility": str(prior_tag["volatility"]),
                "entry_price": open_price,
                "exit_price": close_price,
            }
        )

    window_counts = {
        name: sum(start <= _day(item["entry_date"]) <= end for item in events)
        for name, (start, end) in windows.items()
    }
    regime_counts: dict[str, int] = defaultdict(int)
    for event in events:
        regime_counts[f"Bear|{event['regime_volatility']}"] += 1
    if (
        len(events) != 112
        or window_counts != {"old_stress": 65, "recent_oos_1": 38, "recent_oos_2": 9}
        or dict(sorted(regime_counts.items())) != {"Bear|High": 80, "Bear|Low": 2, "Bear|Normal": 30}
        or friday_market_observations != 750
    ):
        raise BearFridayIntradayError(
            "bear_friday_coverage_reproduction_mismatch",
            "Bear-Friday performance must reproduce the original 112-event Coverage exactly",
        )

    cost_per_side = float(config["cost_points_per_side"])
    round_trips = []
    for event in events:
        gross = float(event["entry_price"]) - float(event["exit_price"])
        net = gross - 2 * cost_per_side
        round_trips.append(
            {
                **event,
                "entry_timestamp": f"{event['entry_date']}T08:45:00+08:00",
                "exit_timestamp": f"{event['exit_date']}T13:45:00+08:00",
                "gross_pnl_points": gross,
                "total_cost_points": 2 * cost_per_side,
                "net_pnl_points": net,
                "exit_reason": "end_of_day_flat",
                "end_of_day_position": 0,
            }
        )
    net_values = [float(item["net_pnl_points"]) for item in round_trips]
    gross_values = [float(item["gross_pnl_points"]) for item in round_trips]
    net_total = sum(net_values)
    largest_winner = max(net_values) if net_values else None
    positive_net_total = sum(value for value in net_values if value > 0)
    by_regime: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"round_trips": 0, "short_round_trips": 0, "net_pnl_points": 0.0}
    )
    for trade in round_trips:
        key = f"Bear|{trade['regime_volatility']}"
        by_regime[key]["round_trips"] += 1
        by_regime[key]["short_round_trips"] += 1
        by_regime[key]["net_pnl_points"] += float(trade["net_pnl_points"])
    window_metrics = {
        name: {
            "start": start.isoformat(),
            "end": end.isoformat(),
            "round_trips": sum(start <= _day(item["entry_date"]) <= end for item in round_trips),
            "gross_pnl_points": sum(float(item["gross_pnl_points"]) for item in round_trips if start <= _day(item["entry_date"]) <= end),
            "total_cost_points": sum(float(item["total_cost_points"]) for item in round_trips if start <= _day(item["entry_date"]) <= end),
            "net_pnl_points": sum(float(item["net_pnl_points"]) for item in round_trips if start <= _day(item["entry_date"]) <= end),
        }
        for name, (start, end) in windows.items()
    }
    return {
        "metrics": {
            "round_trips": len(round_trips),
            "long_round_trips": 0,
            "short_round_trips": len(round_trips),
            "gross_pnl_points": sum(gross_values),
            "total_cost_points": len(round_trips) * 2 * cost_per_side,
            "net_pnl_points": net_total,
            "average_net_pnl_points": net_total / len(round_trips) if round_trips else None,
            "win_rate": sum(value > 0 for value in net_values) / len(net_values) if net_values else None,
            "largest_winner_pnl_points": largest_winner,
            "largest_winner_share_of_positive_pnl": largest_winner / positive_net_total if largest_winner is not None and positive_net_total > 0 else None,
            "largest_winner_share_of_net_pnl": largest_winner / net_total if largest_winner is not None and net_total > 0 else None,
            "net_without_largest_winner_points": net_total - largest_winner if largest_winner is not None else None,
            "end_of_day_open_positions": 0,
        },
        "round_trip_log": round_trips,
        "period_log": [
            {
                "date": item["entry_date"],
                "direction": "short",
                "regime_direction": "Bear",
                "regime_volatility": item["regime_volatility"],
                "net_pnl_points": item["net_pnl_points"],
                "end_of_day_position": 0,
            }
            for item in round_trips
        ],
        "recent_oos_window_metrics": window_metrics,
        "regime_evidence": {"by_regime": dict(sorted(by_regime.items()))},
        "coverage_reproduction": {
            "eligible_regime_observations": 112,
            "eligible_long_events": 0,
            "eligible_short_events": 112,
            "window_event_counts": window_counts,
            "friday_market_observations": friday_market_observations,
            "applicable_regime_observations": dict(sorted(regime_counts.items())),
        },
        "integrity": {
            "future_price_observations_used": 0,
            "post_sealed_history_observations_used": 0,
            "forbidden_regime_exposures": 0,
            "non_friday_exposures": 0,
            "overnight_exposure_observations": 0,
            "end_of_day_open_positions": 0,
        },
        "warnings": [
            "Exploratory Bear-Friday performance only; it cannot authorize Strategy, Validation, Paper, Risk, Broker, or Live",
            "Only bounded snapshots ending no later than 2025-08-19 are permitted",
        ],
    }
