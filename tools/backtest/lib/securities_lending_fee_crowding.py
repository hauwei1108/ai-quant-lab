"""Research-only Sideway rebound from market-wide securities-lending fee crowding."""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import date
from typing import Any


class SecuritiesLendingFeeCrowdingError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise SecuritiesLendingFeeCrowdingError(
            "securities_lending_fee_date_invalid",
            "Securities-lending fee input contains an invalid date",
        ) from exc


def _nearest_rank(values: list[float], fraction: float) -> float:
    if not values or not 0 < fraction <= 1:
        raise SecuritiesLendingFeeCrowdingError(
            "securities_lending_fee_percentile_invalid",
            "Securities-lending fee percentile input is invalid",
        )
    ordered = sorted(values)
    rank = max(1, math.ceil(fraction * len(ordered)))
    return ordered[rank - 1]


def _signal_dates(
    lending_rows: list[dict[str, Any]],
    *,
    minimum_unique: int,
    reference_observations: int,
    minimum_prior: int,
    upper_percentile: float,
) -> set[str]:
    eligible: list[float] = []
    signals: set[str] = set()
    seen: set[str] = set()
    for row in sorted(lending_rows, key=lambda item: str(item.get("date"))):
        day_text = _day(row.get("date")).isoformat()
        if day_text in seen:
            raise SecuritiesLendingFeeCrowdingError(
                "securities_lending_fee_date_duplicate",
                "Securities-lending fee input contains a duplicate date",
            )
        seen.add(day_text)
        try:
            unique_count = int(row["unique_security_count"])
            median_fee = float(row["median_stock_fee_rate"])
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise SecuritiesLendingFeeCrowdingError(
                "securities_lending_fee_data_invalid",
                "Securities-lending fee input is invalid",
            ) from exc
        if (
            row.get("observation_status") != "complete"
            or row.get("decision_usable_from") != "next_trading_day_only"
            or unique_count < 0
            or not math.isfinite(median_fee)
            or median_fee < 0
        ):
            raise SecuritiesLendingFeeCrowdingError(
                "securities_lending_fee_data_invalid",
                "Securities-lending fee input violates its contract",
            )
        if unique_count < minimum_unique:
            continue
        prior = eligible[-reference_observations:]
        if len(prior) >= minimum_prior and median_fee >= _nearest_rank(prior, upper_percentile):
            signals.add(day_text)
        eligible.append(median_fee)
    return signals


def evaluate_securities_lending_fee_crowding_intraday(
    series: list[dict[str, Any]],
    lending_rows: list[dict[str, Any]],
    regime_tags: list[dict[str, Any]],
    config: dict[str, Any],
    strategy: dict[str, Any],
) -> dict[str, Any]:
    """Trade one next-day long in Sideway Low/Normal, stop-first then day-close flat."""

    if len(series) != len(regime_tags):
        raise SecuritiesLendingFeeCrowdingError(
            "securities_lending_fee_regime_alignment_invalid",
            "Securities-lending fee Regime tags do not align with TX observations",
        )
    expected_parameters = {
        "source_product": "TAIWAN-SECURITIES-LENDING-ALL",
        "stock_id_pattern": "^[1-9][0-9]{3}$",
        "minimum_unique_security_count": 100,
        "per_stock_fee_aggregation": "volume_weighted_mean",
        "daily_market_fee_aggregation": "cross_sectional_median",
        "transaction_type_filter": "none",
        "reference_observations": 252,
        "minimum_prior_observations": 126,
        "upper_percentile": 0.70,
        "percentile_method": "nearest_rank",
        "threshold_comparison": "at_or_above",
        "maximum_execution_calendar_gap_days": 4,
        "protective_stop_points": 380,
    }
    if strategy.get("engine_id") != "tx-taiwan-securities-lending-fee-crowding-sideway-rebound-intraday" or any(
        strategy.get("parameters", {}).get(field) != value
        for field, value in expected_parameters.items()
    ):
        raise SecuritiesLendingFeeCrowdingError(
            "securities_lending_fee_strategy_invalid",
            "Only the frozen securities-lending fee strategy is supported",
        )
    if any(config.get(field) != value for field, value in expected_parameters.items()):
        raise SecuritiesLendingFeeCrowdingError(
            "securities_lending_fee_config_invalid",
            "Securities-lending fee run must use the frozen parameters",
        )
    start = _day(config.get("evaluation_start_date"))
    end = _day(config.get("evaluation_end_date"))
    final_contract = config.get("final_unseen_history")
    pre_holdout = (
        end <= date(2025, 8, 19)
        and final_contract
        == {"start": "2025-08-20", "end": "2026-08-19", "access": "sealed"}
    )
    opened_holdout = (
        start == date(2025, 8, 20)
        and end == date(2026, 8, 19)
        and final_contract
        == {
            "start": "2025-08-20",
            "end": "2026-08-19",
            "access": "opened_once_after_pre_holdout_pass",
        }
    )
    if (
        not (pre_holdout or opened_holdout)
        or config.get("parameter_search") != "forbidden"
        or float(config.get("cost_points_per_side", -1)) not in {6.0, 8.0}
    ):
        raise SecuritiesLendingFeeCrowdingError(
            "securities_lending_fee_config_invalid",
            "Securities-lending fee run violates the frozen sample or cost contract",
        )
    signals = _signal_dates(
        lending_rows,
        minimum_unique=100,
        reference_observations=252,
        minimum_prior=126,
        upper_percentile=0.70,
    )
    regime_by_date = {str(tag.get("date")): tag for tag in regime_tags}
    cost_per_side = float(config["cost_points_per_side"])
    stop_points = 380.0
    minimum_expiry = int(config["minimum_trading_days_to_expiry"])
    windows = {
        str(item["name"]): (_day(item["start"]), _day(item["end"]))
        for item in config["recent_oos_windows"]
    }
    round_trips: list[dict[str, Any]] = []
    period_log: list[dict[str, Any]] = []
    by_regime: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"round_trips": 0, "net_pnl_points": 0.0}
    )
    for index, signal in enumerate(series[:-1]):
        signal_date = _day(signal.get("date"))
        if not start <= signal_date <= end:
            continue
        prior_date = str(series[index - 1].get("date")) if index > 0 else None
        regime = regime_by_date.get(prior_date or "", {})
        position = 0
        gross = net = 0.0
        stop_triggered = False
        reason = "fee_not_crowded"
        if signal_date.isoformat() in signals:
            reason = "prior_regime_not_applicable"
            if regime.get("direction") == "Sideway" and regime.get("volatility") in {"Low", "Normal"}:
                execution = series[index + 1]
                execution_date = _day(execution.get("date"))
                contract = str(signal.get("contract") or "")
                if execution_date > end or (execution_date - signal_date).days > 4:
                    reason = "execution_calendar_gap"
                elif not contract or contract != str(execution.get("contract") or ""):
                    reason = "execution_contract_change"
                elif any(
                    item.get("trading_days_to_last_trading_day") is None
                    or int(item["trading_days_to_last_trading_day"]) <= minimum_expiry
                    for item in (signal, execution)
                ):
                    reason = "unsafe_expiry"
                else:
                    try:
                        entry = float(execution["open"])
                        high = float(execution["high"])
                        low = float(execution["low"])
                        close = float(execution["close"])
                    except (KeyError, TypeError, ValueError, OverflowError):
                        reason = "incomplete_execution_ohlc"
                    else:
                        if not all(math.isfinite(value) and value > 0 for value in (entry, high, low, close)):
                            reason = "invalid_execution_ohlc"
                        else:
                            position = 1
                            stop_price = entry - stop_points
                            stop_triggered = low <= stop_price
                            exit_price = stop_price if stop_triggered else close
                            gross = exit_price - entry
                            net = gross - 2.0 * cost_per_side
                            reason = "protective_stop" if stop_triggered else "end_of_day_flat"
                            trade = {
                                "signal_date": signal_date.isoformat(),
                                "entry_date": execution_date.isoformat(),
                                "exit_date": execution_date.isoformat(),
                                "contract": contract,
                                "direction": "long",
                                "entry_price": entry,
                                "exit_price": exit_price,
                                "stop_price": stop_price,
                                "stop_triggered": stop_triggered,
                                "gross_pnl_points": gross,
                                "total_cost_points": 2.0 * cost_per_side,
                                "net_pnl_points": net,
                                "exit_reason": reason,
                                "end_of_day_position": 0,
                                "regime_information_date": prior_date,
                                "regime_direction": "Sideway",
                                "regime_volatility": str(regime.get("volatility")),
                            }
                            round_trips.append(trade)
                            bucket = by_regime[f"Sideway|{regime.get('volatility')}"]
                            bucket["round_trips"] += 1
                            bucket["net_pnl_points"] += net
        period_log.append(
            {
                "signal_date": signal_date.isoformat(),
                "regime_information_date": prior_date,
                "position": position,
                "reason": reason,
                "gross_pnl_points": gross,
                "net_pnl_points": net,
                "stop_triggered": stop_triggered,
                "end_of_day_position": 0,
            }
        )
    net_values = [float(trade["net_pnl_points"]) for trade in round_trips]
    gross_values = [float(trade["gross_pnl_points"]) for trade in round_trips]
    largest_winner = max(net_values) if net_values else None
    recent_metrics = {}
    for name, (window_start, window_end) in windows.items():
        trades = [
            trade
            for trade in round_trips
            if window_start <= _day(trade["signal_date"])
            and _day(trade["entry_date"]) <= window_end
        ]
        recent_metrics[name] = {
            "start": window_start.isoformat(),
            "end": window_end.isoformat(),
            "round_trips": len(trades),
            "gross_pnl_points": sum(float(trade["gross_pnl_points"]) for trade in trades),
            "total_cost_points": sum(float(trade["total_cost_points"]) for trade in trades),
            "net_pnl_points": sum(float(trade["net_pnl_points"]) for trade in trades),
        }
    return {
        "metrics": {
            "round_trips": len(round_trips),
            "long_round_trips": len(round_trips),
            "short_round_trips": 0,
            "gross_pnl_points": sum(gross_values),
            "total_cost_points": len(round_trips) * 2.0 * cost_per_side,
            "net_pnl_points": sum(net_values),
            "largest_winner_pnl_points": largest_winner,
            "net_without_largest_winner_points": (
                sum(net_values) - largest_winner if largest_winner is not None else None
            ),
            "win_rate": (
                sum(value > 0 for value in net_values) / len(net_values)
                if net_values else None
            ),
            "protective_stop_exits": sum(bool(trade["stop_triggered"]) for trade in round_trips),
            "end_of_day_open_positions": 0,
        },
        "round_trip_log": round_trips,
        "period_log": period_log,
        "recent_oos_window_metrics": recent_metrics,
        "direction_evidence": {
            "long": {"round_trips": len(round_trips), "net_pnl_points": sum(net_values)},
            "short": {"round_trips": 0, "net_pnl_points": 0.0},
        },
        "regime_evidence": {"by_regime": dict(sorted(by_regime.items()))},
        "integrity": {
            "future_reference_observations_used": 0,
            "post_sealed_history_observations_used": 0,
            "forbidden_regime_exposures": 0,
            "contract_substitutions": 0,
            "multiple_round_trips_same_day": 0,
            "overnight_exposure_observations": 0,
            "end_of_day_open_positions": 0,
        },
        "warnings": [
            "Research-only securities-lending fee result; no Signal, Paper, Risk, Broker, or Live authority",
            "Borrow transactions are not proof of immediate directional short selling",
        ],
    }
