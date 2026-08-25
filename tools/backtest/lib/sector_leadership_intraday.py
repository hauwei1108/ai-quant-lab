"""Research-only TWSE sector five-observation leadership evaluator."""

from __future__ import annotations

import math
import statistics
from datetime import date
from typing import Any


class SectorLeadershipIntradayError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise SectorLeadershipIntradayError(
            "sector_leadership_date_invalid",
            "Sector-leadership input contains an invalid date",
        ) from exc


def _max_drawdown(returns: list[float]) -> float:
    equity = peak = 1.0
    drawdown = 0.0
    for value in returns:
        equity *= 1 + value
        peak = max(peak, equity)
        drawdown = min(drawdown, equity / peak - 1)
    return drawdown


def _validate_contract(config: dict[str, Any], hypothesis: dict[str, Any]) -> dict[str, Any]:
    if hypothesis.get("hypothesis_id") != "twse-sector-five-day-leadership-sideway-continuation":
        raise SectorLeadershipIntradayError(
            "sector_leadership_hypothesis_unsupported",
            "Only the frozen TWSE sector-leadership hypothesis is supported",
        )
    expected = {
        "source_product": "TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN",
        "source_dataset": "TwseSectorTotalReturn",
        "electronic_field": "electronic_total_return_index",
        "financial_field": "financial_insurance_total_return_index",
        "signal_field": "electronic_five_day_return_minus_financial_five_day_return",
        "lookback_complete_observations": 5,
        "threshold": 0.0,
        "threshold_comparison": "strict",
        "minimum_trading_days_to_expiry": 3,
        "maximum_calendar_gap_days": 4,
        "maximum_round_trips_per_day": 1,
        "end_of_day_flat": True,
    }
    parameters = hypothesis.get("parameters")
    eligibility = hypothesis.get("regime_eligibility")
    applicable = eligibility.get("applicable") if isinstance(eligibility, dict) else None
    if (
        not isinstance(parameters, dict)
        or any(parameters.get(key) != value for key, value in expected.items())
        or hypothesis.get("regime_attribution_lag") != "prior_completed_day"
        or applicable
        != [
            {
                "direction": "Sideway",
                "volatility": ["Low", "Normal"],
                "allowed_positions": ["long", "short"],
            }
        ]
    ):
        raise SectorLeadershipIntradayError(
            "sector_leadership_parameters_invalid",
            "TWSE sector-leadership frozen parameters are invalid",
        )
    for field in (
        "source_product",
        "electronic_field",
        "financial_field",
        "signal_field",
        "lookback_complete_observations",
        "threshold",
        "threshold_comparison",
        "minimum_trading_days_to_expiry",
        "maximum_calendar_gap_days",
    ):
        if config.get(field) != expected[field]:
            raise SectorLeadershipIntradayError(
                "sector_leadership_parameters_changed",
                "TWSE sector-leadership config changed a frozen parameter",
            )
    if config.get("session") != "day":
        raise SectorLeadershipIntradayError(
            "sector_leadership_config_invalid",
            "TWSE sector-leadership execution must use the TX day session",
        )
    return expected


def _trade_evidence(round_trips: list[dict[str, Any]], key_field: str) -> dict[str, Any]:
    buckets: dict[str, dict[str, Any]] = {}
    for trade in round_trips:
        key = (
            f"{trade['regime_direction']}|{trade['regime_volatility']}"
            if key_field == "regime"
            else str(trade["direction"])
        )
        bucket = buckets.setdefault(
            key,
            {"round_trips": 0, "net_pnl_points": 0.0, "win_rate": None},
        )
        bucket["round_trips"] += 1
        bucket["net_pnl_points"] += float(trade["net_pnl_points"])
    for key, bucket in buckets.items():
        values = [
            float(trade["net_pnl_points"])
            for trade in round_trips
            if (
                f"{trade['regime_direction']}|{trade['regime_volatility']}"
                if key_field == "regime"
                else str(trade["direction"])
            )
            == key
        ]
        bucket["win_rate"] = sum(value > 0 for value in values) / len(values)
        best = max(values)
        bucket["best_trade_pnl_points"] = best
        bucket["pnl_without_best_trade_points"] = bucket["net_pnl_points"] - best
    return dict(sorted(buckets.items()))


def evaluate_sector_five_day_leadership_intraday(
    series: list[dict[str, Any]],
    sector_rows: list[dict[str, Any]],
    regime_tags: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> dict[str, Any]:
    """Follow completed five-observation sector leadership on the next TX day session."""

    parameters = _validate_contract(config, hypothesis)
    cost_per_side = float(config.get("cost_points_per_side", -1))
    annualization = int(config.get("annualization_periods", 0))
    point_value = float(config.get("point_value_twd", 0))
    if cost_per_side < 0 or annualization <= 0 or point_value <= 0:
        raise SectorLeadershipIntradayError(
            "sector_leadership_config_invalid",
            "TWSE sector-leadership reporting or cost config is invalid",
        )
    ordered_sector = sorted(sector_rows, key=lambda row: str(row.get("date")))
    sector_index: dict[str, int] = {}
    for index, row in enumerate(ordered_sector):
        day_text = str(row.get("date"))
        _day(day_text)
        if day_text in sector_index:
            raise SectorLeadershipIntradayError(
                "sector_leadership_duplicate_date",
                "TWSE sector-leadership input contains duplicate dates",
            )
        try:
            electronic = float(row["electronic_total_return_index"])
            financial = float(row["financial_insurance_total_return_index"])
        except (KeyError, TypeError, ValueError) as exc:
            raise SectorLeadershipIntradayError(
                "sector_leadership_row_invalid",
                "TWSE sector-leadership row is invalid",
            ) from exc
        if not math.isfinite(electronic) or not math.isfinite(financial) or min(electronic, financial) <= 0:
            raise SectorLeadershipIntradayError(
                "sector_leadership_row_invalid",
                "TWSE sector-leadership index levels must be finite and positive",
            )
        sector_index[day_text] = index
    regime_by_date = {str(tag.get("date")): tag for tag in regime_tags}
    if len(regime_by_date) != len(regime_tags):
        raise SectorLeadershipIntradayError(
            "sector_leadership_regime_duplicate",
            "TWSE sector-leadership input contains duplicate Regime dates",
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
        raise SectorLeadershipIntradayError(
            "sector_leadership_config_invalid",
            "TWSE sector-leadership config must freeze both recent OOS windows",
        )
    normalized_windows = [
        {"name": str(item["name"]), "start": _day(item["start"]), "end": _day(item["end"])}
        for item in recent_windows
    ]
    if (
        any(item["start"] > item["end"] for item in normalized_windows)
        or normalized_windows[0]["end"] >= normalized_windows[1]["start"]
    ):
        raise SectorLeadershipIntradayError(
            "sector_leadership_config_invalid",
            "TWSE sector-leadership recent OOS windows must be ordered and non-overlapping",
        )

    lookback = int(parameters["lookback_complete_observations"])
    maximum_gap = int(parameters["maximum_calendar_gap_days"])
    round_trips: list[dict[str, Any]] = []
    period_log: list[dict[str, Any]] = []
    daily_returns: list[float] = []
    missing_sector_signal = 0
    insufficient_lookback = 0
    equal_leadership_cash = 0
    contract_change_cash = 0
    calendar_gap_cash = 0
    expiry_cash = 0
    regime_gate_cash = 0

    for series_index, signal in enumerate(series[:-1]):
        signal_date = str(signal.get("date"))
        execution = series[series_index + 1]
        execution_date = str(execution.get("date"))
        if not (evaluation_start <= _day(signal_date) and _day(execution_date) <= evaluation_end):
            continue
        position = 0
        reason = "sector_signal_missing"
        relative_leadership = None
        sector_position = sector_index.get(signal_date)
        if sector_position is None:
            missing_sector_signal += 1
        elif sector_position < lookback - 1:
            insufficient_lookback += 1
            reason = "sector_lookback_not_ready"
        else:
            window = ordered_sector[sector_position - lookback + 1 : sector_position + 1]
            window_days = [_day(row["date"]) for row in window]
            if any((right - left).days > maximum_gap for left, right in zip(window_days, window_days[1:])):
                reason = "sector_calendar_gap_cash"
                calendar_gap_cash += 1
            else:
                electronic_return = (
                    float(window[-1]["electronic_total_return_index"])
                    / float(window[0]["electronic_total_return_index"])
                    - 1.0
                )
                financial_return = (
                    float(window[-1]["financial_insurance_total_return_index"])
                    / float(window[0]["financial_insurance_total_return_index"])
                    - 1.0
                )
                relative_leadership = electronic_return - financial_return
                if relative_leadership > 0.0:
                    position = 1
                    reason = "electronic_five_observation_leadership_long"
                elif relative_leadership < 0.0:
                    position = -1
                    reason = "financial_five_observation_leadership_short"
                else:
                    reason = "equal_sector_leadership_cash"
                    equal_leadership_cash += 1

        regime_information_date = str(series[series_index - 1].get("date")) if series_index > 0 else None
        regime = regime_by_date.get(regime_information_date or "", {})
        regime_direction = str(regime.get("direction", "uncertain"))
        regime_volatility = str(regime.get("volatility", "uncertain"))
        if position and not (regime_direction == "Sideway" and regime_volatility in {"Low", "Normal"}):
            position = 0
            reason = "regime_gate_cash"
            regime_gate_cash += 1
        if position and (_day(execution_date) - _day(signal_date)).days > maximum_gap:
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
            <= int(parameters["minimum_trading_days_to_expiry"])
            for item in (signal, execution)
        ):
            position = 0
            reason = "expiry_not_safe"
            expiry_cash += 1

        gross = net = normalized_return = 0.0
        if position:
            if execution.get("open") is None or execution.get("close") is None:
                raise SectorLeadershipIntradayError(
                    "intraday_contract_price_missing",
                    "Execution-day open or close is missing",
                )
            entry = float(execution["open"])
            exit_price = float(execution["close"])
            gross = position * (exit_price - entry)
            net = gross - 2 * cost_per_side
            normalized_return = net / entry
            direction = "long" if position > 0 else "short"
            round_trips.append(
                {
                    "signal_date": signal_date,
                    "entry_date": execution_date,
                    "exit_date": execution_date,
                    "contract": contract,
                    "direction": direction,
                    "entry_price": entry,
                    "exit_price": exit_price,
                    "gross_pnl_points": gross,
                    "total_cost_points": 2 * cost_per_side,
                    "net_pnl_points": net,
                    "entry_reason": reason,
                    "exit_reason": "end_of_day_flat",
                    "relative_leadership": relative_leadership,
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
                "relative_leadership": relative_leadership,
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
    recent_metrics = {
        item["name"]: {
            "start": item["start"].isoformat(),
            "end": item["end"].isoformat(),
            "round_trips": sum(
                item["start"] <= _day(trade["signal_date"])
                and _day(trade["entry_date"]) <= item["end"]
                for trade in round_trips
            ),
            "net_pnl_points": sum(
                float(trade["net_pnl_points"])
                for trade in round_trips
                if item["start"] <= _day(trade["signal_date"])
                and _day(trade["entry_date"]) <= item["end"]
            ),
        }
        for item in normalized_windows
    }
    mean_return = statistics.mean(daily_returns) if daily_returns else 0.0
    stdev = statistics.stdev(daily_returns) if len(daily_returns) > 1 else 0.0
    return {
        "metrics": {
            "round_trips": len(round_trips),
            "long_round_trips": sum(item["direction"] == "long" for item in round_trips),
            "short_round_trips": sum(item["direction"] == "short" for item in round_trips),
            "gross_pnl_points": sum(gross_values),
            "net_pnl_points": sum(net_values),
            "largest_winner_pnl_points": largest_winner,
            "net_without_largest_winner_points": (
                sum(net_values) - largest_winner if largest_winner is not None else None
            ),
            "total_cost_points": len(round_trips) * 2 * cost_per_side,
            "win_rate": sum(value > 0 for value in net_values) / len(net_values) if net_values else None,
            "total_return_price_normalized": sum(daily_returns),
            "sharpe_zero_rate": mean_return / stdev * math.sqrt(annualization) if stdev > 0 else None,
            "max_drawdown": _max_drawdown(daily_returns),
            "missing_sector_signal_observations": missing_sector_signal,
            "insufficient_sector_lookback_observations": insufficient_lookback,
            "equal_leadership_cash_observations": equal_leadership_cash,
            "contract_change_cash_observations": contract_change_cash,
            "calendar_gap_cash_observations": calendar_gap_cash,
            "expiry_cash_observations": expiry_cash,
            "regime_gate_cash_observations": regime_gate_cash,
            "end_of_day_open_positions": 0,
        },
        "round_trip_log": round_trips,
        "period_log": period_log,
        "recent_oos_window_metrics": recent_metrics,
        "direction_evidence": _trade_evidence(round_trips, "direction"),
        "regime_evidence": {"by_regime": _trade_evidence(round_trips, "regime")},
        "integrity": {
            "future_sector_observations_used": 0,
            "duplicate_sector_dates": 0,
            "held_contract_substitutions": 0,
            "overnight_exposure_observations": 0,
            "end_of_day_open_positions": 0,
            "forbidden_regime_exposures": 0,
        },
        "warnings": [
            "Research-only TWSE sector-leadership result; it cannot authorize Signal, Paper, Risk, Broker, or Live",
        ],
    }
