"""Bounded exploratory performance for the frozen Bull opening-countermove rule."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
import math
from typing import Any
from zoneinfo import ZoneInfo


TAIPEI = ZoneInfo("Asia/Taipei")


class OpeningCountermoveFailureError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise OpeningCountermoveFailureError("opening_countermove_date_invalid", "Opening countermove date is invalid") from exc


def _complete_bars(day_text: str, minute_day: dict[str, Any] | None) -> list[dict[str, Any]] | None:
    if not isinstance(minute_day, dict) or minute_day.get("contract") != "TXFR1" or not isinstance(minute_day.get("bars"), list) or len(minute_day["bars"]) != 300:
        return None
    start = datetime.combine(_day(day_text), datetime.min.time(), tzinfo=TAIPEI).replace(hour=8, minute=46)
    for index, bar in enumerate(minute_day["bars"]):
        if not isinstance(bar, dict):
            return None
        try:
            timestamp = datetime.fromisoformat(str(bar.get("timestamp")))
            values = [float(bar[field]) for field in ("open", "high", "low", "close", "volume")]
        except (KeyError, TypeError, ValueError, OverflowError):
            return None
        if timestamp != start + timedelta(minutes=index) or not all(math.isfinite(value) for value in values):
            return None
    return minute_day["bars"]


def evaluate_opening_countermove_failure_intraday(
    series: list[dict[str, Any]],
    minute_days: list[dict[str, Any]],
    regime_tags: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> dict[str, Any]:
    expected_parameters = {
        "mechanism": "opening_countermove_failure",
        "specialist": "bull_long",
        "opening_reference_timestamp": "08:46",
        "first_half_close_timestamp": "09:00",
        "full_observation_close_timestamp": "09:15",
        "entry_timestamp": "09:16",
        "exit_timestamp": "13:45",
        "opening_reference_field": "open",
        "observation_field": "close",
        "equality_result": "cash",
        "maximum_round_trips_per_day": 1,
        "end_of_day_flat": True,
    }
    expected_windows = [
        {"name": "recent_oos_1", "start": "2020-03-23", "end": "2022-12-30"},
        {"name": "recent_oos_2", "start": "2023-01-03", "end": "2025-08-19"},
    ]
    windows = [{"name": str(item.get("name")), "start": str(item.get("start")), "end": str(item.get("end"))} for item in config.get("recent_oos_windows", [])]
    final = config.get("final_unseen_history", {})
    normalized_final = {"start": str(final.get("start")), "end": str(final.get("end")), "access": final.get("access")}
    if (
        hypothesis.get("hypothesis_id") != "tx-bull-opening-countermove-failure-exploratory-reassessment"
        or hypothesis.get("engine_id") != "tx-regime-opening-countermove-failure-intraday"
        or hypothesis.get("parameters") != expected_parameters
        or hypothesis.get("evaluation_use") != "exploratory_performance_screen_only"
        or config.get("status") != "frozen" or config.get("mode") != "research"
        or config.get("engine_id") != hypothesis.get("engine_id") or config.get("product") != "TX" or config.get("session") != "day"
        or _day(config.get("start_date")) != date(2020, 3, 23) or _day(config.get("end_date")) != date(2025, 8, 19)
        or _day(config.get("evaluation_start_date")) != date(2020, 3, 23) or _day(config.get("evaluation_end_date")) != date(2025, 8, 19)
        or windows != expected_windows
        or normalized_final != {"start": "2025-08-20", "end": "2026-08-19", "access": "sealed"}
        or config.get("parameter_search") != "forbidden" or float(config.get("cost_points_per_side", -1)) not in {6.0, 8.0}
    ):
        raise OpeningCountermoveFailureError("opening_countermove_performance_contract_invalid", "Opening countermove performance must use the exact frozen Bull contract")
    if len(series) != len(regime_tags):
        raise OpeningCountermoveFailureError("opening_countermove_regime_alignment_invalid", "Opening countermove Regime tags do not align")

    minute_by_date = {str(item.get("date")): item for item in minute_days}
    events = []
    lagged_tags = [{"direction": "uncertain", "volatility": "uncertain"}, *regime_tags[:-1]]
    for observation, tag in zip(series, lagged_tags):
        day_text = str(observation.get("date"))
        trading_day = _day(day_text)
        if not date(2020, 3, 23) <= trading_day <= date(2025, 8, 19):
            continue
        bars = _complete_bars(day_text, minute_by_date.get(day_text))
        if bars is None:
            continue
        opening = float(bars[0]["open"])
        first_close = float(bars[14]["close"])
        full_close = float(bars[29]["close"])
        if not (first_close < opening and full_close > opening):
            continue
        if tag.get("direction") != "Bull" or tag.get("volatility") not in {"Low", "Normal", "High"}:
            continue
        events.append({
            "entry_date": day_text, "exit_date": day_text, "contract": "TXFR1", "direction": "long",
            "regime_direction": "Bull", "regime_volatility": str(tag["volatility"]),
            "entry_price": float(bars[30]["open"]), "exit_price": float(bars[299]["close"]),
        })
    window_ranges = {item["name"]: (_day(item["start"]), _day(item["end"])) for item in expected_windows}
    window_counts = {name: sum(start <= _day(item["entry_date"]) <= end for item in events) for name, (start, end) in window_ranges.items()}
    regime_counts: dict[str, int] = defaultdict(int)
    for event in events:
        regime_counts[f"Bull|{event['regime_volatility']}"] += 1
    if len(events) != 48 or window_counts != {"recent_oos_1": 5, "recent_oos_2": 43} or dict(sorted(regime_counts.items())) != {"Bull|High": 20, "Bull|Low": 16, "Bull|Normal": 12}:
        raise OpeningCountermoveFailureError("opening_countermove_coverage_reproduction_mismatch", "Opening countermove performance must reproduce the original 48-event Coverage exactly")

    cost = float(config["cost_points_per_side"])
    trades = []
    for event in events:
        gross = event["exit_price"] - event["entry_price"]
        net = gross - 2 * cost
        trades.append({**event, "entry_timestamp": f"{event['entry_date']}T09:16:00+08:00", "exit_timestamp": f"{event['exit_date']}T13:45:00+08:00", "gross_pnl_points": gross, "total_cost_points": 2 * cost, "net_pnl_points": net, "exit_reason": "end_of_day_flat", "end_of_day_position": 0})
    net_values = [float(item["net_pnl_points"]) for item in trades]
    net_total = sum(net_values)
    largest = max(net_values) if net_values else None
    positive_total = sum(value for value in net_values if value > 0)
    by_regime: dict[str, dict[str, Any]] = defaultdict(lambda: {"round_trips": 0, "long_round_trips": 0, "net_pnl_points": 0.0})
    for trade in trades:
        bucket = by_regime[f"Bull|{trade['regime_volatility']}"]
        bucket["round_trips"] += 1; bucket["long_round_trips"] += 1; bucket["net_pnl_points"] += trade["net_pnl_points"]
    window_metrics = {name: {"start": start.isoformat(), "end": end.isoformat(), "round_trips": sum(start <= _day(item["entry_date"]) <= end for item in trades), "gross_pnl_points": sum(item["gross_pnl_points"] for item in trades if start <= _day(item["entry_date"]) <= end), "total_cost_points": sum(item["total_cost_points"] for item in trades if start <= _day(item["entry_date"]) <= end), "net_pnl_points": sum(item["net_pnl_points"] for item in trades if start <= _day(item["entry_date"]) <= end)} for name, (start, end) in window_ranges.items()}
    return {
        "metrics": {"round_trips": len(trades), "long_round_trips": len(trades), "short_round_trips": 0, "gross_pnl_points": sum(item["gross_pnl_points"] for item in trades), "total_cost_points": len(trades) * 2 * cost, "net_pnl_points": net_total, "average_net_pnl_points": net_total / len(trades), "win_rate": sum(value > 0 for value in net_values) / len(net_values), "largest_winner_pnl_points": largest, "largest_winner_share_of_positive_pnl": largest / positive_total if largest is not None and positive_total > 0 else None, "largest_winner_share_of_net_pnl": largest / net_total if largest is not None and net_total > 0 else None, "net_without_largest_winner_points": net_total - largest if largest is not None else None, "end_of_day_open_positions": 0},
        "round_trip_log": trades,
        "period_log": [{"date": item["entry_date"], "direction": "long", "regime_direction": "Bull", "regime_volatility": item["regime_volatility"], "net_pnl_points": item["net_pnl_points"], "end_of_day_position": 0} for item in trades],
        "recent_oos_window_metrics": window_metrics,
        "regime_evidence": {"by_regime": dict(sorted(by_regime.items()))},
        "coverage_reproduction": {"eligible_regime_observations": 48, "eligible_long_events": 48, "eligible_short_events": 0, "recent_window_event_counts": window_counts, "applicable_regime_observations": dict(sorted(regime_counts.items()))},
        "integrity": {"future_regime_observations_used": 0, "post_sealed_history_observations_used": 0, "forbidden_regime_exposures": 0, "early_entry_observations": 0, "overnight_exposure_observations": 0, "end_of_day_open_positions": 0},
        "warnings": ["Exploratory Bull opening-countermove performance only; it cannot authorize Strategy, Validation, Paper, Risk, Broker, or Live", "Only bounded snapshots ending no later than 2025-08-19 are permitted"],
    }
