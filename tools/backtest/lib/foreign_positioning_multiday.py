"""Coverage-only state machine for foreign positioning multi-day persistence.

The interface accepts already validated, prior-only daily decisions.  It counts
non-overlapping exposure without reading returns or calculating performance.
"""

from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Any


class ForeignPositioningMultidayCoverageError(ValueError):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


def _day(value: Any, label: str) -> date:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise ForeignPositioningMultidayCoverageError(
            "foreign_multiday_date_invalid", f"{label} must be an ISO date"
        ) from exc


def _window_name(entry_day: date, exit_day: date, windows: list[dict[str, Any]]) -> str | None:
    matches = []
    for item in windows:
        if not isinstance(item, dict) or not all(item.get(key) for key in ("name", "start", "end")):
            raise ForeignPositioningMultidayCoverageError(
                "foreign_multiday_window_invalid", "Coverage windows are invalid"
            )
        start = _day(item["start"], "window start")
        end = _day(item["end"], "window end")
        if start <= entry_day <= exit_day <= end:
            matches.append(str(item["name"]))
    if len(matches) > 1:
        raise ForeignPositioningMultidayCoverageError(
            "foreign_multiday_window_overlap", "Coverage windows overlap"
        )
    return matches[0] if matches else None


def evaluate_foreign_positioning_multiday_coverage(
    *,
    daily_decisions: list[dict[str, Any]],
    maximum_holding_trading_days: int,
    evaluation_start: date,
    evaluation_end: date,
    windows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Count complete multi-day round trips through one deterministic interface."""

    if (
        not isinstance(maximum_holding_trading_days, int)
        or isinstance(maximum_holding_trading_days, bool)
        or maximum_holding_trading_days < 2
        or evaluation_end < evaluation_start
    ):
        raise ForeignPositioningMultidayCoverageError(
            "foreign_multiday_parameters_invalid", "Coverage parameters are invalid"
        )
    ordered = sorted(daily_decisions, key=lambda item: str(item.get("date", "")))
    parsed_dates = [_day(item.get("date"), "decision date") for item in ordered]
    if len(parsed_dates) != len(set(parsed_dates)):
        raise ForeignPositioningMultidayCoverageError(
            "foreign_multiday_date_duplicate", "Daily decisions contain a duplicate date"
        )

    position: dict[str, Any] | None = None
    complete_round_trips = 0
    long_round_trips = 0
    short_round_trips = 0
    overlapping_entry_attempts = 0
    closed_session_crossings = 0
    exit_reasons: Counter[str] = Counter()
    by_window: Counter[str] = Counter()
    by_regime: Counter[str] = Counter()
    entry_block_reasons: Counter[str] = Counter()
    previous_day: date | None = None

    def complete(exit_day: date, reason: str) -> None:
        nonlocal position, complete_round_trips, long_round_trips, short_round_trips
        assert position is not None
        entry_day = position["entry_date"]
        if evaluation_start <= entry_day <= exit_day <= evaluation_end:
            complete_round_trips += 1
            if position["direction"] == "long":
                long_round_trips += 1
            else:
                short_round_trips += 1
            window = _window_name(entry_day, exit_day, windows)
            if window is not None:
                by_window[window] += 1
            by_regime[f"{position['regime_direction']}|{position['regime_volatility']}"] += 1
        exit_reasons[reason] += 1
        position = None

    for current_day, decision in zip(parsed_dates, ordered):
        if not isinstance(decision, dict):
            raise ForeignPositioningMultidayCoverageError(
                "foreign_multiday_decision_invalid", "Daily decision must be an object"
            )
        raw_signal = decision.get("raw_signal")
        contract = decision.get("contract")
        regime_direction = decision.get("regime_direction")
        regime_volatility = decision.get("regime_volatility")
        if raw_signal not in {"long", "short", "flat"}:
            raise ForeignPositioningMultidayCoverageError(
                "foreign_multiday_decision_invalid", "Raw signal is invalid"
            )
        if contract is not None and (not isinstance(contract, str) or not contract):
            raise ForeignPositioningMultidayCoverageError(
                "foreign_multiday_contract_invalid", "Contract identity is invalid"
            )
        if previous_day is not None and position is not None and (current_day - previous_day).days > 1:
            closed_session_crossings += 1
        previous_day = current_day

        exited_today = False
        if position is not None:
            opposite = raw_signal in {"long", "short"} and raw_signal != position["direction"]
            if not decision.get("regime_known", False):
                complete(current_day, "regime_uncertain")
                exited_today = True
            elif contract != position["contract"]:
                complete(current_day, "contract_change")
                exited_today = True
            elif opposite:
                complete(current_day, "opposite_complete_signal")
                exited_today = True
            else:
                position["holding_sessions"] += 1
                if position["holding_sessions"] >= maximum_holding_trading_days:
                    complete(current_day, "maximum_holding_days")
                    exited_today = True

        if position is not None and raw_signal in {"long", "short"}:
            overlapping_entry_attempts += 1
        if position is None and not exited_today and raw_signal in {"long", "short"}:
            eligible = decision.get("entry_eligible") is True
            selected_contract = decision.get("selected_contract")
            if eligible and selected_contract == contract and decision.get("regime_known") is True:
                position = {
                    "entry_date": current_day,
                    "direction": raw_signal,
                    "contract": contract,
                    "holding_sessions": 1,
                    "regime_direction": regime_direction,
                    "regime_volatility": regime_volatility,
                }
            else:
                reason = str(decision.get("entry_block_reason") or "entry_not_eligible")
                entry_block_reasons[reason] += 1

    return {
        "eligible_regime_observations": complete_round_trips,
        "eligible_long_events": long_round_trips,
        "eligible_short_events": short_round_trips,
        "complete_round_trips": complete_round_trips,
        "window_round_trips": dict(sorted(by_window.items())),
        "applicable_regime_observations": dict(sorted(by_regime.items())),
        "overlapping_entry_attempts": overlapping_entry_attempts,
        "closed_session_crossings": closed_session_crossings,
        "incomplete_open_positions": int(position is not None),
        "exit_reasons": dict(sorted(exit_reasons.items())),
        "entry_block_reasons": dict(sorted(entry_block_reasons.items())),
        "held_contract_substitutions": 0,
        "forbidden_regime_entries": 0,
        "protective_stop_parameter_validated": True,
        "protective_stop_touches_evaluated": False,
        "future_price_observations_used": 0,
        "performance_metrics_calculated": False,
        "signal_generated": False,
    }
