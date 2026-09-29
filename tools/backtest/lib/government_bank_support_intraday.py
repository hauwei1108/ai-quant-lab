"""Bounded exploratory performance for government-bank Sideway support."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
import math
from typing import Any


class GovernmentBankSupportError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise GovernmentBankSupportError("government_bank_date_invalid", "Government-bank date is invalid") from exc


def government_support_signal(signal: dict[str, Any], support: dict[str, Any] | None, prior_regime: dict[str, Any]) -> bool:
    """The original signal-day rule, independent of fills and sample-count gates."""
    if support is None:
        return False
    try:
        net, opening, closing = float(support["net_buy_amount_twd"]), float(signal["open"]), float(signal["close"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return False
    return all(math.isfinite(value) for value in (net, opening, closing)) and net > 0 and opening > 0 and 0 < closing < opening and prior_regime.get("direction") == "Sideway" and prior_regime.get("volatility") in {"Low", "Normal"}


def evaluate_government_bank_support_intraday(
    series: list[dict[str, Any]],
    support_rows: list[dict[str, Any]],
    regime_tags: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> dict[str, Any]:
    expected = {
        "source_product": "TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT",
        "source_dataset": "TaiwanStockGovernmentBankBuySell",
        "signal_field": "net_buy_amount_twd",
        "require_positive_government_bank_net_buy": True,
        "require_negative_tx_signal_day_open_to_close": True,
        "known_provider_missing_dates": ["2023-01-11", "2023-03-16", "2023-04-06", "2023-10-25", "2025-03-26"],
        "minimum_trading_days_to_expiry": 3,
        "maximum_calendar_gap_days": 4,
        "maximum_round_trips_per_day": 1,
        "end_of_day_flat": True,
    }
    expected_windows = [
        {"name": "recent_oos_1", "start": "2021-07-01", "end": "2023-06-30"},
        {"name": "recent_oos_2", "start": "2023-07-03", "end": "2025-08-19"},
    ]
    windows = [{"name": str(item.get("name")), "start": str(item.get("start")), "end": str(item.get("end"))} for item in config.get("recent_oos_windows", [])]
    final = config.get("final_unseen_history", {})
    holdout = config.get("purpose") == "final_holdout_confirmation"
    evaluation_start = date(2025,8,20) if holdout else date(2021,7,1)
    evaluation_end = date(2026,8,19) if holdout else date(2025,8,19)
    if holdout: expected_windows=[{"name":"final_holdout","start":"2025-08-20","end":"2026-08-19"}]
    if (
        hypothesis.get("hypothesis_id") != "taiwan-government-bank-support-sideway-rebound-exploratory-reassessment"
        or hypothesis.get("engine_id") != "tx-taiwan-government-bank-support-sideway-rebound-intraday"
        or hypothesis.get("parameters") != expected
        or hypothesis.get("evaluation_use") != "exploratory_performance_screen_only"
        or config.get("status") != "frozen" or config.get("mode") != "research"
        or config.get("engine_id") != hypothesis.get("engine_id") or config.get("product") != "TX" or config.get("session") != "day"
        or _day(config.get("start_date")) != date(2021, 6, 30) or _day(config.get("end_date")) != evaluation_end
        or _day(config.get("evaluation_start_date")) != evaluation_start or _day(config.get("evaluation_end_date")) != evaluation_end
        or windows != expected_windows
        or (not holdout and {"start": str(final.get("start")), "end": str(final.get("end")), "access": final.get("access")} != {"start": "2025-08-20", "end": "2026-08-19", "access": "sealed"})
        or (holdout and (config.get("minimum_holdout_events") != 15 or config.get("minimum_regime_events_for_nonnegative_gate") != 5 or config.get("final_holdout_open_count") != 1))
        or float(config.get("cost_points_per_side", -1)) not in {6.0, 8.0} or config.get("parameter_search") != "forbidden"
    ):
        raise GovernmentBankSupportError("government_bank_performance_contract_invalid", "Government-bank performance must use the frozen pre-holdout contract")
    if len(series) != len(regime_tags):
        raise GovernmentBankSupportError("government_bank_regime_alignment_invalid", "Government-bank Regime tags do not align")
    rows = {str(row.get("date")): row for row in support_rows}
    if len(rows) != len(support_rows):
        raise GovernmentBankSupportError("government_bank_duplicate_date", "Government-bank rows contain duplicate dates")
    events = []
    for index, signal in enumerate(series[:-1]):
        signal_date = _day(signal.get("date")); execution = series[index + 1]; execution_date = _day(execution.get("date"))
        if not evaluation_start <= signal_date or execution_date > evaluation_end: continue
        row = rows.get(signal_date.isoformat())
        tag = regime_tags[index - 1] if index > 0 else {"direction": "uncertain", "volatility": "uncertain"}
        if not government_support_signal(signal, row, tag): continue
        if execution_date <= signal_date or (execution_date - signal_date).days > 4: continue
        contract = str(signal.get("contract") or "")
        if not contract or contract != str(execution.get("contract") or ""): continue
        if any(item.get("trading_days_to_last_trading_day") is None or int(item["trading_days_to_last_trading_day"]) <= 3 for item in (signal, execution)): continue
        prices = [float(execution["open"]), float(execution["close"])]
        if not all(math.isfinite(value) and value > 0 for value in prices): continue
        events.append({"signal_date": signal_date.isoformat(), "entry_date": execution_date.isoformat(), "exit_date": execution_date.isoformat(), "contract": contract, "direction": "long", "regime_direction": "Sideway", "regime_volatility": str(tag["volatility"]), "entry_price": prices[0], "exit_price": prices[1]})
    ranges = {item["name"]: (_day(item["start"]), _day(item["end"])) for item in expected_windows}
    counts = {name: sum(start <= _day(item["signal_date"]) and _day(item["entry_date"]) <= end for item in events) for name, (start, end) in ranges.items()}
    regimes: dict[str, int] = defaultdict(int)
    for event in events: regimes[f"Sideway|{event['regime_volatility']}"] += 1
    if not holdout and (len(events) != 61 or counts != {"recent_oos_1": 13, "recent_oos_2": 48} or dict(sorted(regimes.items())) != {"Sideway|Low": 26, "Sideway|Normal": 35}):
        raise GovernmentBankSupportError("government_bank_coverage_reproduction_mismatch", "Government-bank performance must reproduce the original 61-event Coverage exactly")
    cost = float(config["cost_points_per_side"]); trades = []
    for event in events:
        gross = event["exit_price"] - event["entry_price"]; net = gross - 2 * cost
        trades.append({**event, "gross_pnl_points": gross, "total_cost_points": 2 * cost, "net_pnl_points": net, "exit_reason": "end_of_day_flat", "end_of_day_position": 0})
    values = [item["net_pnl_points"] for item in trades]; total = sum(values); best = max(values) if values else None; positive = sum(value for value in values if value > 0)
    window_metrics = {name: {"round_trips": sum(start <= _day(item["signal_date"]) and _day(item["entry_date"]) <= end for item in trades), "gross_pnl_points": sum(item["gross_pnl_points"] for item in trades if start <= _day(item["signal_date"]) and _day(item["entry_date"]) <= end), "net_pnl_points": sum(item["net_pnl_points"] for item in trades if start <= _day(item["signal_date"]) and _day(item["entry_date"]) <= end)} for name, (start, end) in ranges.items()}
    by_regime: dict[str, dict[str, Any]] = defaultdict(lambda: {"round_trips": 0, "net_pnl_points": 0.0})
    for trade in trades: by_regime[f"Sideway|{trade['regime_volatility']}"]["round_trips"] += 1; by_regime[f"Sideway|{trade['regime_volatility']}"]["net_pnl_points"] += trade["net_pnl_points"]
    if holdout:
        n=len(trades)
        return {"metrics":{"round_trips":n,"long_round_trips":n,"short_round_trips":0,"gross_pnl_points":sum(t["gross_pnl_points"] for t in trades),"total_cost_points":2*n*cost,"net_pnl_points":total,"average_net_pnl_points":total/n if n else None,"win_rate":sum(v>0 for v in values)/n if n else None,"largest_winner_pnl_points":best,"largest_winner_share_of_positive_pnl":best/positive if best is not None and positive>0 else None,"net_without_largest_winner_points":total-best if best is not None else None,"end_of_day_open_positions":0},"round_trip_log":trades,"recent_oos_window_metrics":window_metrics,"regime_evidence":{"by_regime":dict(sorted(by_regime.items()))},"coverage_reproduction":{"eligible_regime_observations":n,"eligible_long_events":n,"eligible_short_events":0,"recent_window_event_counts":counts,"applicable_regime_observations":dict(sorted(regimes.items()))},"integrity":{"future_support_observations_used":0,"post_sealed_history_observations_used":0,"forbidden_regime_exposures":0,"contract_mismatch_exposures":0,"overnight_exposure_observations":0,"end_of_day_open_positions":0},"warnings":["Final holdout opened once; no Strategy, Paper, Risk, Broker, or Live authority"]}
    return {"metrics": {"round_trips": 61, "long_round_trips": 61, "short_round_trips": 0, "gross_pnl_points": sum(item["gross_pnl_points"] for item in trades), "total_cost_points": 61 * 2 * cost, "net_pnl_points": total, "average_net_pnl_points": total / 61, "win_rate": sum(value > 0 for value in values) / 61, "largest_winner_pnl_points": best, "largest_winner_share_of_positive_pnl": best / positive if positive > 0 else None, "largest_winner_share_of_net_pnl": best / total if total > 0 else None, "net_without_largest_winner_points": total - best, "end_of_day_open_positions": 0}, "round_trip_log": trades, "recent_oos_window_metrics": window_metrics, "regime_evidence": {"by_regime": dict(sorted(by_regime.items()))}, "coverage_reproduction": {"eligible_regime_observations": 61, "eligible_long_events": 61, "eligible_short_events": 0, "recent_window_event_counts": counts, "applicable_regime_observations": dict(sorted(regimes.items()))}, "integrity": {"future_support_observations_used": 0, "post_sealed_history_observations_used": 0, "forbidden_regime_exposures": 0, "contract_mismatch_exposures": 0, "overnight_exposure_observations": 0, "end_of_day_open_positions": 0}, "warnings": ["Exploratory government-bank support performance only; no Strategy, Paper, Risk, Broker, or Live authority"]}
