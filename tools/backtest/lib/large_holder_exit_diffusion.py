"""Deterministic weekly large-holder exit-diffusion coverage calculations."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Any


class LargeHolderExitDiffusionError(Exception):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


def _day(value: Any, label: str) -> date:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise LargeHolderExitDiffusionError(
            "large_holder_data_invalid",
            f"{label} must be an ISO date",
        ) from exc


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        raise LargeHolderExitDiffusionError(
            "large_holder_reference_invalid",
            "Prior-only diffusion distribution is empty",
        )
    index = (len(ordered) - 1) * fraction
    lower = int(index)
    upper = min(lower + 1, len(ordered) - 1)
    weight = index - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def _weekly_diffusions(
    rows: list[dict[str, Any]],
    *,
    drop_threshold: float,
    minimum_security_count: int,
    minimum_gap_days: int,
    maximum_gap_days: int,
    reference_observations: int,
    minimum_prior_observations: int,
    upper_percentile: float,
    embargo_days: int,
) -> tuple[list[dict[str, Any]], int]:
    grouped: dict[date, dict[str, float]] = defaultdict(dict)
    for row in rows:
        report_day = _day(row.get("date"), "large-holder date")
        stock_id = str(row.get("stock_id") or "")
        try:
            large_holder_percent = float(row["large_holder_percent"])
        except (KeyError, TypeError, ValueError) as exc:
            raise LargeHolderExitDiffusionError(
                "large_holder_data_invalid",
                "Large-holder percentage is invalid",
            ) from exc
        if not stock_id or stock_id in grouped[report_day]:
            raise LargeHolderExitDiffusionError(
                "large_holder_data_duplicate",
                "Large-holder stock/date is duplicated",
            )
        grouped[report_day][stock_id] = large_holder_percent

    report_dates = sorted(grouped)
    diffusions: list[dict[str, Any]] = []
    prior_values: list[float] = []
    skipped_report_gaps = 0
    for prior_day, current_day in zip(report_dates, report_dates[1:]):
        gap_days = (current_day - prior_day).days
        if not minimum_gap_days <= gap_days <= maximum_gap_days:
            skipped_report_gaps += 1
            continue
        common = sorted(set(grouped[prior_day]) & set(grouped[current_day]))
        if len(common) < minimum_security_count:
            continue
        exits = sum(
            grouped[current_day][stock_id] - grouped[prior_day][stock_id]
            <= -drop_threshold
            for stock_id in common
        )
        diffusion = exits / len(common)
        threshold = None
        triggered = False
        if len(prior_values) >= minimum_prior_observations:
            threshold = _percentile(prior_values[-reference_observations:], upper_percentile)
            triggered = diffusion >= threshold
        diffusions.append(
            {
                "report_date": current_day,
                "available_on_or_after": current_day + timedelta(days=embargo_days),
                "eligible_security_count": len(common),
                "exit_security_count": exits,
                "exit_diffusion": diffusion,
                "prior_observation_count": min(len(prior_values), reference_observations),
                "threshold": threshold,
                "triggered": triggered,
            }
        )
        prior_values.append(diffusion)
    return diffusions, skipped_report_gaps


def evaluate_large_holder_exit_diffusion_coverage(
    *,
    weekly_rows: list[dict[str, Any]],
    daily_rows: list[dict[str, Any]],
    regime_tags_by_date: dict[str, dict[str, Any]],
    parameters: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    recent_oos_2_start: date,
    recent_oos_2_end: date,
) -> dict[str, Any]:
    """Count executable non-overlapping round trips without calculating returns."""

    diffusions, skipped_report_gaps = _weekly_diffusions(
        weekly_rows,
        drop_threshold=float(parameters["per_stock_exit_threshold_percentage_points"]),
        minimum_security_count=int(parameters["minimum_cross_sectional_security_count"]),
        minimum_gap_days=int(parameters["minimum_report_gap_calendar_days"]),
        maximum_gap_days=int(parameters["maximum_report_gap_calendar_days"]),
        reference_observations=int(parameters["reference_observations"]),
        minimum_prior_observations=int(parameters["minimum_prior_observations"]),
        upper_percentile=float(parameters["upper_percentile"]),
        embargo_days=int(parameters["availability_embargo_calendar_days"]),
    )
    ordered_daily = sorted(daily_rows, key=lambda row: _day(row.get("date"), "TX date"))
    daily_dates = [_day(row.get("date"), "TX date") for row in ordered_daily]
    if len(daily_dates) != len(set(daily_dates)):
        raise LargeHolderExitDiffusionError(
            "large_holder_tx_date_duplicate",
            "TX daily observations contain a duplicate date",
        )
    available_by_daily_index: dict[int, list[dict[str, Any]]] = defaultdict(list)
    daily_cursor = 0
    for observation in diffusions:
        while (
            daily_cursor < len(daily_dates)
            and daily_dates[daily_cursor] < observation["available_on_or_after"]
        ):
            daily_cursor += 1
        if daily_cursor < len(daily_dates):
            available_by_daily_index[daily_cursor].append(observation)

    maximum_holding_days = int(parameters["maximum_holding_trading_days"])
    minimum_expiry_days = int(parameters["minimum_trading_days_to_expiry"])
    position: dict[str, Any] | None = None
    complete_round_trips = 0
    recent_round_trips = 0
    overlapping_entry_attempts = 0
    exit_reasons: Counter[str] = Counter()
    applicable_regimes: Counter[str] = Counter()
    for daily_index, (trading_day, daily_row) in enumerate(zip(daily_dates, ordered_daily)):
        date_key = trading_day.isoformat()
        tag = regime_tags_by_date.get(
            date_key,
            {"direction": "uncertain", "volatility": "uncertain"},
        )
        available = available_by_daily_index.get(daily_index, [])
        near_contract = str(daily_row.get("near_contract") or daily_row.get("contract") or "")
        close_by_contract = daily_row.get("close_by_contract")
        if not isinstance(close_by_contract, dict) and near_contract:
            close_by_contract = {near_contract: daily_row.get("close")}
        expiry_days = daily_row.get("trading_days_to_last_trading_day")

        exited_today = False
        if position is not None:
            held_contract = position["contract"]
            if not isinstance(close_by_contract, dict) or close_by_contract.get(held_contract) is None:
                raise LargeHolderExitDiffusionError(
                    "held_contract_price_missing",
                    "Held TX contract has no completed daily close",
                    {"date": date_key, "contract": held_contract},
                )
            exit_reason = None
            if tag.get("direction") != "Bear" or tag.get("volatility") == "uncertain":
                exit_reason = "regime_end"
            elif any(
                item.get("threshold") is not None and not item.get("triggered")
                for item in available
            ):
                exit_reason = "weekly_signal_end"
            elif near_contract != held_contract:
                exit_reason = "contract_change"
            elif not isinstance(expiry_days, int) or isinstance(expiry_days, bool) or expiry_days < 1:
                exit_reason = "expiry_safety"
            elif daily_index - position["entry_index"] >= maximum_holding_days:
                exit_reason = "maximum_holding_days"
            if exit_reason is not None:
                entry_day = position["entry_date"]
                if evaluation_start <= entry_day <= trading_day <= evaluation_end:
                    complete_round_trips += 1
                    applicable_regimes[
                        f"{position['entry_direction']}|{position['entry_volatility']}"
                    ] += 1
                    if recent_oos_2_start <= entry_day <= trading_day <= recent_oos_2_end:
                        recent_round_trips += 1
                exit_reasons[exit_reason] += 1
                position = None
                exited_today = True

        triggered = [item for item in available if item.get("triggered")]
        if position is not None:
            overlapping_entry_attempts += len(triggered)
        if position is None and not exited_today and triggered:
            if (
                tag.get("direction") == "Bear"
                and tag.get("volatility") in {"Low", "Normal", "High"}
                and near_contract
                and isinstance(expiry_days, int)
                and not isinstance(expiry_days, bool)
                and expiry_days >= minimum_expiry_days
                and isinstance(close_by_contract, dict)
                and close_by_contract.get(near_contract) is not None
            ):
                position = {
                    "contract": near_contract,
                    "entry_index": daily_index,
                    "entry_date": trading_day,
                    "entry_direction": tag["direction"],
                    "entry_volatility": tag["volatility"],
                }

    return {
        "weekly_report_observations": len({str(row.get("date")) for row in weekly_rows}),
        "eligible_diffusion_observations": len(diffusions),
        "threshold_ready_observations": sum(item["threshold"] is not None for item in diffusions),
        "triggered_weekly_observations": sum(item["triggered"] for item in diffusions),
        "skipped_report_gap_observations": skipped_report_gaps,
        "eligible_regime_observations": complete_round_trips,
        "eligible_long_events": 0,
        "eligible_short_events": complete_round_trips,
        "complete_round_trips": complete_round_trips,
        "recent_oos_2_round_trips": recent_round_trips,
        "overlapping_entry_attempts": overlapping_entry_attempts,
        "incomplete_open_positions": int(position is not None),
        "exit_reasons": dict(sorted(exit_reasons.items())),
        "applicable_regime_observations": dict(sorted(applicable_regimes.items())),
        "future_weekly_observations_used": 0,
        "performance_metrics_calculated": False,
        "signal_generated": False,
    }
