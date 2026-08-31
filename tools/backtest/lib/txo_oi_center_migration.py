"""Coverage-only evaluator for dynamic TXO open-interest center migration."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
import math
from typing import Any

from tools.backtest.lib.txo_open_interest_chain import (
    TxoOpenInterestChainError,
    build_paired_open_interest_chain,
    select_monthly_option_contract,
)


class TxoOiCenterMigrationError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise TxoOiCenterMigrationError(
            "txo_oi_center_migration_date_invalid", "OI-center input date is invalid"
        ) from exc


def evaluate_txo_oi_center_migration_coverage(
    *,
    series: list[dict[str, Any]],
    regime_tags: list[dict[str, Any]],
    futures_curve: list[dict[str, Any]],
    option_rows: list[dict[str, Any]],
    parameters: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    recent_windows: list[dict[str, Any]],
    minimum_recent_window_events: dict[str, int],
    include_events: bool = False,
) -> dict[str, Any]:
    """Count executable Bull-up and Bear-down center migrations without returns."""

    if len(series) != len(regime_tags):
        raise TxoOiCenterMigrationError(
            "txo_oi_center_migration_regime_alignment_invalid",
            "OI-center Regime tags do not align with TX observations",
        )
    curve_by_date = {str(row.get("date")): row for row in futures_curve}
    if len(curve_by_date) != len(futures_curve):
        raise TxoOiCenterMigrationError(
            "txo_oi_center_migration_futures_duplicate",
            "OI-center futures curve contains duplicate dates",
        )
    option_by_day_contract: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    contracts_by_day: dict[str, set[str]] = defaultdict(set)
    for row in option_rows:
        day_text = str(row.get("date"))
        contract = str(row.get("contract_date"))
        option_by_day_contract[(day_text, contract)].append(row)
        contracts_by_day[day_text].add(contract)

    minimum_days = int(parameters["expiry_calendar_days"]["minimum"])
    maximum_days = int(parameters["expiry_calendar_days"]["maximum"])
    minimum_strikes = int(parameters["minimum_distinct_paired_strikes"])
    migration_threshold = float(parameters["minimum_absolute_migration_fraction"])
    maximum_center_gap = int(parameters["maximum_center_observation_calendar_gap_days"])
    minimum_tx_expiry = int(parameters["minimum_trading_days_to_expiry"])
    maximum_execution_gap = int(parameters["maximum_execution_calendar_gap_days"])
    if (
        minimum_days < 1
        or maximum_days < minimum_days
        or minimum_strikes < 1
        or not 0 < migration_threshold < 1
        or maximum_center_gap < 1
        or minimum_tx_expiry < 1
        or maximum_execution_gap < 1
    ):
        raise TxoOiCenterMigrationError(
            "txo_oi_center_migration_parameters_invalid", "OI-center parameters are invalid"
        )
    windows = {
        str(item["name"]): (_day(item["start"]), _day(item["end"]))
        for item in recent_windows
    }
    window_counts = {name: 0 for name in windows}

    chain_by_date: dict[str, dict[str, Any]] = {}
    monthly_contract_observations = 0
    futures_reference_observations = 0
    chain_ready_observations = 0
    for observation in series:
        day_text = str(observation.get("date"))
        trading_day = _day(day_text)
        curve = curve_by_date.get(day_text)
        if curve is None:
            continue
        option_contract = select_monthly_option_contract(
            trading_day,
            contracts_by_day.get(day_text, set()),
            minimum_days,
            maximum_days,
        )
        if option_contract is None:
            continue
        monthly_contract_observations += 1
        settlements = curve.get("settlement_by_contract")
        closes = curve.get("close_by_contract")
        futures_value = settlements.get(option_contract) if isinstance(settlements, dict) else None
        if futures_value is None and isinstance(closes, dict):
            futures_value = closes.get(option_contract)
        try:
            futures_price = float(futures_value)
        except (TypeError, ValueError, OverflowError):
            continue
        if not math.isfinite(futures_price) or futures_price <= 0:
            continue
        futures_reference_observations += 1
        try:
            chain = build_paired_open_interest_chain(
                option_by_day_contract[(day_text, option_contract)],
                minimum_distinct_strikes=minimum_strikes,
            )
        except TxoOpenInterestChainError as exc:
            raise TxoOiCenterMigrationError(
                "txo_oi_center_migration_chain_invalid", str(exc)
            ) from exc
        if chain is None:
            continue
        chain_ready_observations += 1
        chain_by_date[day_text] = {
            "date": trading_day,
            "option_contract": option_contract,
            "tx_contract": str(observation.get("contract") or ""),
            "futures_price": futures_price,
            "weighted_center": chain.weighted_center,
        }

    long_events = 0
    short_events = 0
    same_contract_migration_ready = 0
    below_threshold = 0
    regime_mismatch_cash = 0
    option_tx_contract_mismatch_cash = 0
    contract_change_cash = 0
    calendar_gap_cash = 0
    expiry_cash = 0
    incomplete_execution_cash = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)
    eligible_events: list[dict[str, Any]] = []
    previous_chain: dict[str, Any] | None = None
    for index, (signal, regime) in enumerate(zip(series[:-1], regime_tags[:-1])):
        signal_date = _day(signal.get("date"))
        day_text = signal_date.isoformat()
        current_chain = chain_by_date.get(day_text)
        if current_chain is None:
            continue
        comparison_chain = previous_chain
        migration_direction: str | None = None
        if comparison_chain is not None:
            gap = (signal_date - comparison_chain["date"]).days
            if (
                current_chain["option_contract"] == comparison_chain["option_contract"]
                and 0 < gap <= maximum_center_gap
            ):
                same_contract_migration_ready += 1
                migration = (
                    current_chain["weighted_center"] - comparison_chain["weighted_center"]
                ) / current_chain["futures_price"]
                if abs(migration) < migration_threshold:
                    below_threshold += 1
                elif migration > 0:
                    migration_direction = "up"
                else:
                    migration_direction = "down"
        previous_chain = current_chain
        if migration_direction is None or not evaluation_start <= signal_date <= evaluation_end:
            continue
        direction = None
        if regime.get("direction") == "Bull" and migration_direction == "up":
            direction = "long"
        elif regime.get("direction") == "Bear" and migration_direction == "down":
            direction = "short"
        else:
            regime_mismatch_cash += 1
            continue
        if current_chain["option_contract"] != current_chain["tx_contract"]:
            option_tx_contract_mismatch_cash += 1
            continue
        execution = series[index + 1]
        execution_date = _day(execution.get("date"))
        if execution_date > evaluation_end or (execution_date - signal_date).days > maximum_execution_gap:
            calendar_gap_cash += 1
            continue
        if current_chain["tx_contract"] != str(execution.get("contract") or ""):
            contract_change_cash += 1
            continue
        if any(
            item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"]) <= minimum_tx_expiry
            for item in (signal, execution)
        ):
            expiry_cash += 1
            continue
        try:
            execution_open = float(execution["open"])
            execution_close = float(execution["close"])
        except (KeyError, TypeError, ValueError, OverflowError):
            incomplete_execution_cash += 1
            continue
        if not all(
            math.isfinite(value) and value > 0
            for value in (execution_open, execution_close)
        ):
            incomplete_execution_cash += 1
            continue
        long_events += int(direction == "long")
        short_events += int(direction == "short")
        applicable_by_regime[f"{regime['direction']}|{regime['volatility']}"] += 1
        if include_events:
            try:
                execution_high = float(execution["high"])
                execution_low = float(execution["low"])
            except (KeyError, TypeError, ValueError, OverflowError) as exc:
                raise TxoOiCenterMigrationError(
                    "txo_oi_center_migration_execution_ohlc_invalid",
                    "OI-center performance requires complete execution-day OHLC",
                ) from exc
            if (
                not all(math.isfinite(value) and value > 0 for value in (execution_high, execution_low))
                or execution_high < max(execution_open, execution_close)
                or execution_low > min(execution_open, execution_close)
                or execution_low > execution_high
            ):
                raise TxoOiCenterMigrationError(
                    "txo_oi_center_migration_execution_ohlc_invalid",
                    "OI-center performance requires valid execution-day OHLC",
                )
            eligible_events.append(
                {
                    "signal_date": signal_date.isoformat(),
                    "entry_date": execution_date.isoformat(),
                    "exit_date": execution_date.isoformat(),
                    "contract": current_chain["tx_contract"],
                    "direction": direction,
                    "regime_direction": str(regime.get("direction")),
                    "regime_volatility": str(regime.get("volatility")),
                    "option_contract": current_chain["option_contract"],
                    "previous_weighted_center": comparison_chain["weighted_center"],
                    "current_weighted_center": current_chain["weighted_center"],
                    "normalized_migration": migration,
                    "entry_price": execution_open,
                    "execution_high": execution_high,
                    "execution_low": execution_low,
                    "execution_close": execution_close,
                }
            )
        for name, (window_start, window_end) in windows.items():
            if window_start <= signal_date and execution_date <= window_end:
                window_counts[name] += 1

    result = {
        "eligible_regime_observations": long_events + short_events,
        "eligible_long_events": long_events,
        "eligible_short_events": short_events,
        "recent_window_event_counts": window_counts,
        "minimum_recent_window_events": dict(minimum_recent_window_events),
        "monthly_contract_observations": monthly_contract_observations,
        "futures_reference_observations": futures_reference_observations,
        "chain_ready_observations": chain_ready_observations,
        "same_contract_migration_ready_observations": same_contract_migration_ready,
        "below_threshold_observations": below_threshold,
        "regime_mismatch_cash_observations": regime_mismatch_cash,
        "option_tx_contract_mismatch_cash_observations": option_tx_contract_mismatch_cash,
        "contract_change_cash_observations": contract_change_cash,
        "calendar_gap_cash_observations": calendar_gap_cash,
        "expiry_cash_observations": expiry_cash,
        "incomplete_execution_cash_observations": incomplete_execution_cash,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
        "future_option_observations_used": 0,
        "performance_metrics_calculated": False,
        "signal_generated": False,
    }
    if include_events:
        result["_eligible_events"] = eligible_events
    return result


def evaluate_txo_oi_center_migration_intraday(
    series: list[dict[str, Any]],
    futures_curve: list[dict[str, Any]],
    option_rows: list[dict[str, Any]],
    regime_tags: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> dict[str, Any]:
    """Run one bounded exploratory screen for the frozen OI-center migration rule."""

    expected_parameters = {
        "option_session": "position",
        "monthly_contract_only": True,
        "expiry_calendar_days": {"minimum": 5, "maximum": 20},
        "require_call_and_put_same_strike": True,
        "minimum_distinct_paired_strikes": 10,
        "combined_open_interest_formula": "call_open_interest_plus_put_open_interest",
        "weighted_center_formula": "sum_strike_times_combined_oi_divided_by_sum_combined_oi",
        "center_comparison": "consecutive_complete_same_option_contract",
        "maximum_center_observation_calendar_gap_days": 4,
        "normalization": "current_center_minus_previous_center_divided_by_current_tx_settlement",
        "minimum_absolute_migration_fraction": 0.0025,
        "minimum_trading_days_to_expiry": 3,
        "maximum_execution_calendar_gap_days": 4,
        "protective_stop_points": 380,
    }
    expected_windows = [
        {"name": "recent_oos_1", "start": "2019-01-02", "end": "2022-12-30"},
        {"name": "recent_oos_2", "start": "2023-01-03", "end": "2025-08-19"},
    ]
    raw_windows = config.get("recent_oos_windows")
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
        hypothesis.get("hypothesis_id")
        != "txo-oi-center-migration-regime-continuation-exploratory-reassessment"
        or hypothesis.get("engine_id")
        != "txo-oi-center-migration-regime-continuation-intraday"
        or hypothesis.get("parameters") != expected_parameters
        or hypothesis.get("evaluation_use") != "exploratory_performance_screen_only"
        or config.get("status") != "frozen"
        or config.get("mode") != "research"
        or config.get("product") != "TX"
        or config.get("session") != "day"
        or _day(config.get("start_date")) != date(2019, 1, 2)
        or _day(config.get("end_date")) != date(2025, 8, 19)
        or _day(config.get("evaluation_start_date")) != date(2019, 1, 2)
        or _day(config.get("evaluation_end_date")) != date(2025, 8, 19)
        or normalized_windows != expected_windows
        or normalized_final_unseen
        != {"start": "2025-08-20", "end": "2026-08-19", "access": "sealed"}
        or config.get("parameter_search") != "forbidden"
        or float(config.get("cost_points_per_side", -1)) not in {6.0, 8.0}
        or int(config.get("protective_stop_points", -1)) != 380
    ):
        raise TxoOiCenterMigrationError(
            "txo_oi_center_migration_performance_contract_invalid",
            "OI-center exploratory performance must use the exact frozen pre-holdout contract",
        )

    lagged_regime_tags = [
        {"direction": "uncertain", "volatility": "uncertain"},
        *regime_tags[:-1],
    ]
    coverage = evaluate_txo_oi_center_migration_coverage(
        series=series,
        regime_tags=lagged_regime_tags,
        futures_curve=futures_curve,
        option_rows=option_rows,
        parameters=expected_parameters,
        evaluation_start=date(2019, 1, 2),
        evaluation_end=date(2025, 8, 19),
        recent_windows=expected_windows,
        minimum_recent_window_events={"recent_oos_1": 40, "recent_oos_2": 40},
        include_events=True,
    )
    events = coverage.pop("_eligible_events")
    if (
        coverage.get("eligible_regime_observations") != 97
        or coverage.get("eligible_long_events") != 66
        or coverage.get("eligible_short_events") != 31
        or coverage.get("recent_window_event_counts")
        != {"recent_oos_1": 57, "recent_oos_2": 40}
        or len(events) != 97
    ):
        raise TxoOiCenterMigrationError(
            "txo_oi_center_migration_coverage_reproduction_mismatch",
            "OI-center performance must reproduce the original 97-event Coverage exactly",
        )
    cost_per_side = float(config["cost_points_per_side"])
    stop_points = float(config["protective_stop_points"])
    round_trips: list[dict[str, Any]] = []
    for event in events:
        position = 1 if event["direction"] == "long" else -1
        entry_price = float(event["entry_price"])
        stop_price = entry_price - stop_points if position > 0 else entry_price + stop_points
        stop_triggered = (
            float(event["execution_low"]) <= stop_price
            if position > 0
            else float(event["execution_high"]) >= stop_price
        )
        exit_price = stop_price if stop_triggered else float(event["execution_close"])
        gross = (exit_price - entry_price) * position
        net = gross - 2 * cost_per_side
        round_trips.append(
            {
                **event,
                "entry_timestamp": f"{event['entry_date']}T08:45:00+08:00",
                "exit_timestamp": f"{event['exit_date']}T13:45:00+08:00",
                "stop_price": stop_price,
                "stop_triggered": stop_triggered,
                "exit_price": exit_price,
                "gross_pnl_points": gross,
                "total_cost_points": 2 * cost_per_side,
                "net_pnl_points": net,
                "exit_reason": "protective_stop" if stop_triggered else "end_of_day_flat",
                "end_of_day_position": 0,
            }
        )

    net_values = [float(item["net_pnl_points"]) for item in round_trips]
    gross_values = [float(item["gross_pnl_points"]) for item in round_trips]
    net_total = sum(net_values)
    largest_winner = max(net_values) if net_values else None
    positive_net_total = sum(value for value in net_values if value > 0)
    by_regime: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "round_trips": 0,
            "long_round_trips": 0,
            "short_round_trips": 0,
            "net_pnl_points": 0.0,
        }
    )
    for trade in round_trips:
        key = f"{trade['regime_direction']}|{trade['regime_volatility']}"
        bucket = by_regime[key]
        bucket["round_trips"] += 1
        bucket["long_round_trips"] += int(trade["direction"] == "long")
        bucket["short_round_trips"] += int(trade["direction"] == "short")
        bucket["net_pnl_points"] += float(trade["net_pnl_points"])
    windows = {
        item["name"]: (_day(item["start"]), _day(item["end"])) for item in expected_windows
    }
    window_metrics = {
        name: {
            "start": start.isoformat(),
            "end": end.isoformat(),
            "round_trips": sum(start <= _day(item["entry_date"]) <= end for item in round_trips),
            "long_round_trips": sum(start <= _day(item["entry_date"]) <= end and item["direction"] == "long" for item in round_trips),
            "short_round_trips": sum(start <= _day(item["entry_date"]) <= end and item["direction"] == "short" for item in round_trips),
            "gross_pnl_points": sum(float(item["gross_pnl_points"]) for item in round_trips if start <= _day(item["entry_date"]) <= end),
            "total_cost_points": sum(float(item["total_cost_points"]) for item in round_trips if start <= _day(item["entry_date"]) <= end),
            "net_pnl_points": sum(float(item["net_pnl_points"]) for item in round_trips if start <= _day(item["entry_date"]) <= end),
        }
        for name, (start, end) in windows.items()
    }
    return {
        "metrics": {
            "round_trips": len(round_trips),
            "long_round_trips": sum(item["direction"] == "long" for item in round_trips),
            "short_round_trips": sum(item["direction"] == "short" for item in round_trips),
            "gross_pnl_points": sum(gross_values),
            "total_cost_points": len(round_trips) * 2 * cost_per_side,
            "net_pnl_points": net_total,
            "average_net_pnl_points": net_total / len(round_trips) if round_trips else None,
            "win_rate": sum(value > 0 for value in net_values) / len(net_values) if net_values else None,
            "largest_winner_pnl_points": largest_winner,
            "largest_winner_share_of_positive_pnl": largest_winner / positive_net_total if largest_winner is not None and positive_net_total > 0 else None,
            "largest_winner_share_of_net_pnl": largest_winner / net_total if largest_winner is not None and net_total > 0 else None,
            "net_without_largest_winner_points": net_total - largest_winner if largest_winner is not None else None,
            "protective_stop_triggers": sum(bool(item["stop_triggered"]) for item in round_trips),
            "end_of_day_open_positions": 0,
        },
        "round_trip_log": round_trips,
        "period_log": [
            {
                "date": item["entry_date"],
                "signal_date": item["signal_date"],
                "direction": item["direction"],
                "regime_direction": item["regime_direction"],
                "regime_volatility": item["regime_volatility"],
                "net_pnl_points": item["net_pnl_points"],
                "end_of_day_position": 0,
            }
            for item in round_trips
        ],
        "recent_oos_window_metrics": window_metrics,
        "regime_evidence": {"by_regime": dict(sorted(by_regime.items()))},
        "coverage_reproduction": coverage,
        "integrity": {
            "future_option_observations_used": 0,
            "post_sealed_history_observations_used": 0,
            "forbidden_regime_exposures": 0,
            "contract_mismatch_exposures": 0,
            "overnight_exposure_observations": 0,
            "end_of_day_open_positions": 0,
        },
        "warnings": [
            "Exploratory OI-center performance only; it cannot authorize Strategy, Validation, Paper, Risk, Broker, or Live",
            "Only bounded snapshots ending no later than 2025-08-19 are permitted",
        ],
    }
