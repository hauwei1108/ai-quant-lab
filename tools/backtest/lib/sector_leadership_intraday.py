"""Research-only TWSE sector five-observation leadership evaluator."""

from __future__ import annotations

import math
import hashlib
import json
import statistics
from collections import defaultdict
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


def _relative_return(prior: dict[str, Any], current: dict[str, Any]) -> float:
    """Electronic minus financial one-observation total return; the frozen signal field."""
    electronic = float(current["electronic_total_return_index"]) / float(prior["electronic_total_return_index"])
    financial = float(current["financial_insurance_total_return_index"]) / float(prior["financial_insurance_total_return_index"])
    return electronic - financial


def _relative_extreme(relative: list[tuple[date, float]], index: int, parameters: dict[str, Any]) -> tuple[int, float, float, float]:
    """Reverse a strict nearest-rank extreme against the prior-only reference window.

    Returns (position, current, lower, upper); position 1 is long, -1 short, 0 none.
    Shared by the study and the Paper signal so the rule exists once.
    """
    reference = sorted(value for _, value in relative[index - parameters["reference_observations"]:index])
    current = relative[index][1]
    lower = reference[math.ceil(parameters["lower_percentile"] * len(reference)) - 1]
    upper = reference[math.ceil(parameters["upper_percentile"] * len(reference)) - 1]
    return (1 if current < lower else -1 if current > upper else 0), current, lower, upper


def _sideway_reversal_regime(tag: dict[str, Any]) -> bool:
    return tag.get("direction") == "Sideway" and tag.get("volatility") in {"Low", "Normal"}


EARLIER_EXIT_VERSIONS = {"0.1.1", "0.1.2"}
# 0.1.2 (issue #143): the signal and the study call one decision, so the
# expiry rule reads the execution day and the study adopts the signal's TX
# regime gap and opening gap guard.
EXECUTION_DAY_EXPIRY_VERSIONS = {"0.1.2"}


def _opening_gap_blocked(position: int, prior_close: float, opening: float, maximum_gap: float) -> bool:
    """The Runtime's opening guard (`internal/runtime/opening_gap.go`): a directional gap beyond the limit stays cash."""
    return position * (opening / prior_close - 1) > maximum_gap


def _relative_cash_signal(execution_day: date, reason: str) -> dict[str, Any]:
    return {
        "as_of": execution_day.isoformat(),
        "raw_signal": "flat",
        "effective_session": "day",
        "decision_reason": reason,
        "maximum_round_trips_per_day": 1,
        "end_of_day_flat": True,
        "uses_execution_day_close": False,
    }


def evaluate_sector_relative_reversal_signal(
    series: list[dict[str, Any]],
    sector_rows: list[dict[str, Any]],
    tx_series: list[dict[str, Any]],
    tx_regime_tags: list[dict[str, Any]],
    config: dict[str, Any],
    strategy: dict[str, Any],
    as_of: str | date,
) -> dict[str, Any]:
    """Calculate one prospective TMF signal without execution-day close data."""

    execution_day = _day(as_of)
    expected_parameters = {
        "source_product": "TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN",
        "source_dataset": "TwseSectorTotalReturn",
        "electronic_field": "electronic_total_return_index",
        "financial_field": "financial_insurance_total_return_index",
        "signal_field": "electronic_return_minus_financial_return",
        "reference_observations": 252,
        "lower_percentile": 0.20,
        "upper_percentile": 0.80,
        "threshold_comparison": "strict",
        "quantile_method": "nearest_rank",
        "reference_excludes_current": True,
        "minimum_trading_days_to_expiry": 3,
        "maximum_calendar_gap_days": 4,
        "maximum_round_trips_per_day": 1,
        "end_of_day_flat": True,
        "protective_stop_points": 380,
        "maximum_directional_gap_return": 0.10,
    }
    parameters = strategy.get("parameters")
    earlier_exit = strategy.get("version") in EARLIER_EXIT_VERSIONS
    if (
        strategy.get("strategy_id")
        != "tmf-sector-relative-sideway-reversal-provisional"
        or strategy.get("engine_id")
        != "tmf-twse-sector-relative-strength-sideway-reversal-intraday"
        or not isinstance(parameters, dict)
        or any(parameters.get(key) != value for key, value in expected_parameters.items())
        or config.get("status") != "frozen"
        or config.get("mode") != "research"
        or config.get("purpose") != "tmf_provisional_transfer"
        or config.get("product") != "TMF"
        or config.get("session") != "day"
        or int(config.get("protective_stop_points", 0)) != 380
        or float(config.get("cost_points_per_side", -1)) != 6.0
        or earlier_exit and (parameters.get("force_flat_at") != "13:43" or config.get("earlier_exit_at") != "13:43")
        or not earlier_exit and config.get("earlier_exit_at") is not None
    ):
        raise SectorLeadershipIntradayError(
            "sector_relative_signal_contract_invalid",
            "TMF sector-relative Signal contract changed",
        )
    return _relative_reversal_decision(
        series,
        sector_rows,
        tx_series,
        tx_regime_tags,
        parameters,
        execution_day,
        execution_day_expiry=strategy.get("version") in EXECUTION_DAY_EXPIRY_VERSIONS,
    )[0]


def _relative_reversal_decision(
    series: list[dict[str, Any]],
    sector_rows: list[dict[str, Any]],
    tx_series: list[dict[str, Any]],
    tx_regime_tags: list[dict[str, Any]],
    parameters: dict[str, Any],
    execution_day: date,
    *,
    execution_day_expiry: bool,
) -> tuple[dict[str, Any], int, dict[str, Any] | None]:
    """The one causal decision for an execution day, shared by the Paper signal and the 0.1.2 study.

    Reads only rows dated before `execution_day`.  Returns the signal record,
    the extreme position before the regime check (0 when no extreme was
    reached) and the prior TX regime tag that was read.  With
    `execution_day_expiry` the expiry rule applies to the execution day, which
    is the next trading day and so has one trading day fewer than the signal
    day.
    """
    completed = sorted(
        (item for item in series if _day(item.get("date")) < execution_day),
        key=lambda item: str(item.get("date")),
    )
    if not completed:
        return _relative_cash_signal(execution_day, "tmf_history_missing"), 0, None
    signal_day = completed[-1]
    signal_date = _day(signal_day.get("date"))
    if (execution_day - signal_date).days > parameters["maximum_calendar_gap_days"]:
        return _relative_cash_signal(execution_day, "tmf_signal_stale"), 0, None
    contract = str(signal_day.get("contract") or "")
    try:
        prior_close = float(signal_day.get("close"))
        expiry_days = int(signal_day.get("trading_days_to_last_trading_day"))
    except (TypeError, ValueError):
        return _relative_cash_signal(execution_day, "tmf_contract_evidence_missing"), 0, None
    if execution_day_expiry:
        expiry_days -= 1
    if not contract or prior_close <= 0 or expiry_days <= parameters["minimum_trading_days_to_expiry"]:
        return _relative_cash_signal(execution_day, "tmf_contract_unsafe"), 0, None

    ordered_sector = sorted(
        (item for item in sector_rows if _day(item.get("date")) <= signal_date),
        key=lambda item: str(item.get("date")),
    )
    relative: list[tuple[date, float]] = []
    for prior, current in zip(ordered_sector, ordered_sector[1:]):
        try:
            value = _relative_return(prior, current)
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            return _relative_cash_signal(execution_day, "sector_row_invalid"), 0, None
        relative.append((_day(current["date"]), value))
    relative_index = next((index for index, item in enumerate(relative) if item[0] == signal_date), None)
    reference_count = parameters["reference_observations"]
    if relative_index is None or relative_index < reference_count:
        return _relative_cash_signal(execution_day, "sector_reference_not_ready"), 0, None
    position, current_relative, lower, upper = _relative_extreme(relative, relative_index, parameters)
    if position == 0:
        return _relative_cash_signal(execution_day, "sector_relative_not_extreme"), 0, None

    if len(tx_series) != len(tx_regime_tags):
        raise SectorLeadershipIntradayError(
            "sector_relative_signal_regime_invalid", "TX Regime evidence is misaligned"
        )
    prior_tx = [
        (item, tag)
        for item, tag in zip(tx_series, tx_regime_tags)
        if _day(item.get("date")) < signal_date
    ]
    if not prior_tx:
        return _relative_cash_signal(execution_day, "prior_tx_regime_missing"), position, None
    regime_row, regime = prior_tx[-1]
    regime_date = _day(regime_row.get("date"))
    if (
        (signal_date - regime_date).days > parameters["maximum_calendar_gap_days"]
        or not _sideway_reversal_regime(regime)
    ):
        return _relative_cash_signal(execution_day, "prior_tx_regime_not_applicable"), position, regime

    return {
        "as_of": execution_day.isoformat(),
        "raw_signal": "long" if position > 0 else "short",
        "effective_session": "day",
        "decision_reason": "sector_relative_extreme_with_prior_sideway_regime",
        "sector_signal_date": signal_date.isoformat(),
        "historical_regime_information_date": regime_date.isoformat(),
        "selected_contract": contract,
        "relative_return": current_relative,
        "lower_threshold": lower,
        "upper_threshold": upper,
        "opening_gap_guard": {
            "execution_date": execution_day.isoformat(),
            "contract": contract,
            "prior_close": prior_close,
            "maximum_directional_gap_return": parameters["maximum_directional_gap_return"],
        },
        "protective_stop_distance_points": parameters["protective_stop_points"],
        "maximum_round_trips_per_day": 1,
        "end_of_day_flat": True,
        "uses_execution_day_close": False,
    }, position, regime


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


def _relative_minute_exit(execution: dict[str, Any], bars: list[dict[str, Any]], position: int, exit_at: str) -> tuple[float, bool]:
    """Use only bars strictly before the deadline as a historical fill proxy."""
    day = str(execution["date"])
    if exit_at not in {"13:43", "13:45"} or position not in {-1, 1} or len(bars) != 300:
        raise SectorLeadershipIntradayError("sector_exit_minutes_missing", "The frozen day requires all 300 TMF minute bars")
    if any(not math.isfinite(float(bar[key])) or float(bar[key]) <= 0 for bar in bars for key in ("open", "high", "low", "close")):
        raise SectorLeadershipIntradayError("sector_exit_price_invalid", "Minute prices must be finite and positive")
    minute_ohlc = {"open":float(bars[0]["open"]),"close":float(bars[-1]["close"]),"high":max(float(bar["high"]) for bar in bars),"low":min(float(bar["low"]) for bar in bars)}
    if any(minute_ohlc[key] != float(execution[key]) for key in ("open", "high", "low")):
        raise SectorLeadershipIntradayError("sector_exit_price_basis_mismatch", "Minute R1 and the frozen daily contract do not share an observed price basis")
    cutoff = day + "T" + exit_at + ":00+08:00"
    eligible = [bar for bar in bars if str(bar.get("timestamp", "")) < cutoff]
    expected_last = day + "T" + ("13:42" if exit_at == "13:43" else "13:44") + ":00+08:00"
    if not eligible or eligible[-1].get("timestamp") != expected_last:
        raise SectorLeadershipIntradayError("sector_exit_minutes_missing", "The last completed minute before exit is missing")
    stop = float(execution["open"]) - position * 380
    daily_stop = float(execution["low"]) <= stop if position > 0 else float(execution["high"]) >= stop
    minute_stop = minute_ohlc["low"] <= stop if position > 0 else minute_ohlc["high"] >= stop
    if daily_stop != minute_stop:
        raise SectorLeadershipIntradayError("sector_exit_stop_basis_mismatch", "Daily and minute data disagree about the frozen stop boundary")
    for bar in eligible:
        opening = float(bar["open"])
        if position * (opening-stop) <= 0:
            return opening, True
        if position > 0 and float(bar["low"]) <= stop or position < 0 and float(bar["high"]) >= stop:
            return stop, True
    return float(eligible[-1]["close"]), False


def evaluate_sector_relative_reversal_intraday(
    series: list[dict[str, Any]], sector_rows: list[dict[str, Any]], regime_tags: list[dict[str, Any]], config: dict[str, Any], hypothesis: dict[str, Any], minute_sessions: list[dict[str, Any]] | None = None,
    *, tx_series: list[dict[str, Any]] | None = None, tx_regime_tags: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Reverse prior-only p20/p80 electronic-minus-financial extremes in Sideway.

    From 0.1.2 each execution day is decided by `_relative_reversal_decision`,
    the same call the Paper signal makes, using the TX rows and tags instead
    of `regime_tags`; the Runtime's opening gap guard is then applied to the
    execution-day open.
    """
    provisional = hypothesis.get("hypothesis_id") == "tmf-twse-sector-relative-strength-sideway-reversal-provisional"
    shared_decision = provisional and hypothesis.get("version") in EXECUTION_DAY_EXPIRY_VERSIONS
    expected = {"source_product": "TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN", "source_dataset": "TwseSectorTotalReturn", "electronic_field": "electronic_total_return_index", "financial_field": "financial_insurance_total_return_index", "signal_field": "electronic_return_minus_financial_return", "reference_observations": 252, "lower_percentile": 0.20, "upper_percentile": 0.80, "threshold_comparison": "strict", "quantile_method": "nearest_rank", "reference_excludes_current": True, "minimum_trading_days_to_expiry": 3, "maximum_calendar_gap_days": 4, "maximum_round_trips_per_day": 1, "end_of_day_flat": True}
    if provisional: expected["protective_stop_points"] = 380
    if shared_decision:
        expected["maximum_directional_gap_return"] = 0.10
        if config.get("purpose") != "tmf_provisional_transfer" or tx_series is None or tx_regime_tags is None:
            raise SectorLeadershipIntradayError("sector_relative_contract_invalid", "0.1.2 needs the TMF transfer purpose and the TX regime rows")
    earlier_exit = config.get("earlier_exit_at") == "13:43"
    if earlier_exit:
        if not provisional or hypothesis.get("version") not in EARLIER_EXIT_VERSIONS:
            raise SectorLeadershipIntradayError("sector_exit_contract_invalid", "Earlier exit requires a frozen 0.1.1 or later hypothesis")
        expected["force_flat_at"] = "13:43"
    elif config.get("earlier_exit_at") is not None:
        raise SectorLeadershipIntradayError("sector_exit_contract_invalid", "Only the declared 13:43 comparison is supported")
    minute_days = {str(item["date"]): item["bars"] for item in (minute_sessions or [])}
    if len(minute_days) != len(minute_sessions or []):
        raise SectorLeadershipIntradayError("sector_exit_minutes_duplicate", "Duplicate minute days cannot be selected")
    windows = [{"name": str(x.get("name")), "start": str(x.get("start")), "end": str(x.get("end"))} for x in config.get("recent_oos_windows", [])]
    final = config.get("final_unseen_history", {})
    holdout = config.get("purpose") == "final_holdout_confirmation"
    transfer = config.get("purpose") == "tmf_provisional_transfer"
    evaluation_start = date(2024,7,29) if transfer else date(2025,8,20) if holdout else date(2023,1,3)
    evaluation_end = date(2026,8,19) if (holdout or transfer) else date(2025,8,19)
    expected_windows = ([{"name":"tmf_available","start":"2024-07-29","end":"2026-08-19"}] if transfer else [{"name":"final_holdout","start":"2025-08-20","end":"2026-08-19"}] if holdout else [{"name":"ai_era_oos_1","start":"2023-01-03","end":"2024-06-28"},{"name":"ai_era_oos_2","start":"2024-07-01","end":"2025-08-19"}])
    expected_id = "tmf-twse-sector-relative-strength-sideway-reversal-provisional" if transfer else "twse-sector-relative-strength-sideway-reversal-exploratory-reassessment"
    expected_product = "TMF" if transfer else "TX"
    expected_start = date(2024,7,29) if transfer else date(2021,1,4)
    if hypothesis.get("hypothesis_id") != expected_id or hypothesis.get("parameters") != expected or config.get("status") != "frozen" or config.get("mode") != "research" or config.get("product") != expected_product or config.get("session") != "day" or _day(config.get("start_date")) != expected_start or _day(config.get("evaluation_start_date")) != evaluation_start or _day(config.get("end_date")) != evaluation_end or windows != expected_windows or (not holdout and not transfer and {"start":str(final.get("start")),"end":str(final.get("end")),"access":final.get("access")} != {"start":"2025-08-20","end":"2026-08-19","access":"sealed"}) or (holdout and (config.get("minimum_holdout_events") != 20 or config.get("minimum_direction_events_for_nonnegative_gate") != 10 or config.get("final_holdout_open_count") != 1)) or (transfer and config.get("protective_stop_points") != 380) or float(config.get("cost_points_per_side",-1)) not in {6.0,8.0}:
        raise SectorLeadershipIntradayError("sector_relative_contract_invalid", "Sector-relative reassessment contract changed")
    ordered = sorted(sector_rows, key=lambda x: str(x.get("date"))); relative=[]
    for prior,row in zip(ordered,ordered[1:]):
        relative.append((_day(row["date"]), _relative_return(prior, row)))
    rel_index={day.isoformat():i for i,(day,_) in enumerate(relative)}; cost=float(config["cost_points_per_side"]); trades=[]; opportunities=[]; reference_ready=0; extreme_ready=0; regime_ready=0; execution_ready=0; holdout_tag_counts=defaultdict(int)
    for i,signal in enumerate(series[:-1]):
        sd=_day(signal["date"]); execution=series[i+1]; ed=_day(execution["date"])
        if sd<evaluation_start or ed>evaluation_end: continue
        if shared_decision:
            decision,position,tag=_relative_reversal_decision(series,sector_rows,tx_series,tx_regime_tags,expected,ed,execution_day_expiry=True)
            if not position or signal.get("contract")!=execution.get("contract"): continue
            if _opening_gap_blocked(position,float(signal["close"]),float(execution["open"]),expected["maximum_directional_gap_return"]): continue
            tag=tag or {}
            hard_regime_eligible=decision["raw_signal"]!="flat"
        else:
            ri=rel_index.get(sd.isoformat())
            if ri is None or ri<252: continue
            reference_ready+=1; position,current,lower,upper=_relative_extreme(relative,ri,expected)
            if not position: continue
            extreme_ready+=1
            tag=regime_tags[i-1] if i>0 else {}
            holdout_tag_counts[f"{tag.get('direction')}|{tag.get('volatility')}"]+=1
            hard_regime_eligible = _sideway_reversal_regime(tag)
            if ed<=sd or (ed-sd).days>4 or signal.get("contract")!=execution.get("contract"): continue
            if any(x.get("trading_days_to_last_trading_day") is None or int(x["trading_days_to_last_trading_day"])<=3 for x in (signal,execution)): continue
        entry=float(execution["open"]); exit_price=float(execution["close"]); stop_triggered=False
        if transfer:
            stop=entry-380 if position>0 else entry+380
            stop_triggered=float(execution["low"])<=stop if position>0 else float(execution["high"])>=stop
            if stop_triggered: exit_price=stop
        comparison = {}
        if earlier_exit:
            original_net = position*(exit_price-entry)-2*cost
            paired_exit,_ = _relative_minute_exit(execution,minute_days.get(ed.isoformat(),[]),position,"13:45")
            exit_price,stop_triggered = _relative_minute_exit(execution,minute_days.get(ed.isoformat(),[]),position,"13:43")
            terminal_close=float(minute_days[ed.isoformat()][-1]["close"])
            comparison = {"prior_daily_close_net_points":original_net,"paired_1345_net_points":position*(paired_exit-entry)-2*cost,"exit_price_proxy":exit_price,"force_flat_at":"13:43","daily_terminal_close":float(execution["close"]),"minute_terminal_close":terminal_close,"terminal_close_difference":terminal_close-float(execution["close"]),"terminal_close_difference_cause":"UNKNOWN" if terminal_close!=float(execution["close"]) else "not_applicable","entry_assumption":"frozen_daily_open_not_prospective_limit_fill","exit_assumption":"last_bar_strictly_before_deadline_close_or_causal_stop"}
        gross=position*(exit_price-entry); net=gross-2*cost
        opportunities.append({"opportunity_id":f"sector-relative-{ed.isoformat()}","strategy_id":"tmf-sector-relative-sideway-reversal-provisional","strategy_version":str(hypothesis["version"]),"mechanism":"sideway_reversal","features_as_of":f"{sd.isoformat()}T13:45:00+08:00","decision_at":f"{ed.isoformat()}T08:15:00+08:00","outcome_at":f"{ed.isoformat()}T13:43:00+08:00" if earlier_exit else f"{ed.isoformat()}T13:45:00+08:00","gross_pnl_points":gross,"policy_evidence":{"hard_regime_eligible":1.0 if hard_regime_eligible else 0.0,"trailing_return_60":tag.get("evidence",{}).get("trailing_return"),"sma120_distance_fraction":tag.get("evidence",{}).get("sma_distance_fraction"),"volatility_percentile":tag.get("evidence",{}).get("volatility_percentile")},"regime_direction":str(tag.get("direction")),"regime_volatility":str(tag.get("volatility"))})
        if not hard_regime_eligible: continue
        regime_ready+=1; execution_ready+=1
        trades.append({"signal_date":sd.isoformat(),"entry_date":ed.isoformat(),"direction":"long" if position>0 else "short","regime_direction":"Sideway","regime_volatility":str(tag["volatility"]),"gross_pnl_points":gross,"total_cost_points":2*cost,"net_pnl_points":net,"stop_triggered":stop_triggered,"end_of_day_position":0,**comparison})
    ranges=({"tmf_available":(date(2024,7,29),date(2026,8,19))} if transfer else {"final_holdout":(date(2025,8,20),date(2026,8,19))} if holdout else {"ai_era_oos_1":(date(2023,1,3),date(2024,6,28)),"ai_era_oos_2":(date(2024,7,1),date(2025,8,19))})
    counts={name:sum(start<=_day(t["signal_date"]) and _day(t["entry_date"])<=end for t in trades) for name,(start,end) in ranges.items()}
    if not holdout and not transfer and (len(trades)!=61 or sum(t["direction"]=="long" for t in trades)!=30 or sum(t["direction"]=="short" for t in trades)!=31 or counts!={"ai_era_oos_1":27,"ai_era_oos_2":34}): raise SectorLeadershipIntradayError("sector_relative_coverage_reproduction_mismatch","Sector-relative run must reproduce 61 events")
    values=[t["net_pnl_points"] for t in trades]; total=sum(values); best=max(values) if values else None; positive=sum(v for v in values if v>0)
    winmetrics={name:{"round_trips":sum(a<=_day(t["signal_date"]) and _day(t["entry_date"])<=b for t in trades),"net_pnl_points":sum(t["net_pnl_points"] for t in trades if a<=_day(t["signal_date"]) and _day(t["entry_date"])<=b)} for name,(a,b) in ranges.items()}
    n=len(trades); long_n=sum(t["direction"]=="long" for t in trades); short_n=n-long_n
    if earlier_exit:
        original_values=[trade["prior_daily_close_net_points"] for trade in trades]
        expected_net,expected_without_best=(1559,1228) if cost==6 else (1427,1100)
        if not shared_decision and (n!=33 or long_n!=17 or short_n!=16 or sum(original_values)!=expected_net or sum(original_values)-max(original_values)!=expected_without_best):
            raise SectorLeadershipIntradayError("sector_exit_baseline_reproduction_failed","The published 33-trade TMF baseline summary was not reproduced")
        fingerprint=hashlib.sha256(json.dumps([(t["signal_date"],t["entry_date"],t["direction"]) for t in trades],separators=(",",":")).encode()).hexdigest()
        for trade in trades: trade["recomputed_sample_sha256"]=fingerprint
    return {"metrics":{"round_trips":n,"long_round_trips":long_n,"short_round_trips":short_n,"gross_pnl_points":sum(t["gross_pnl_points"] for t in trades),"total_cost_points":2*n*cost,"net_pnl_points":total,"win_rate":sum(v>0 for v in values)/n if n else None,"largest_winner_pnl_points":best if values else None,"largest_winner_share_of_positive_pnl":best/positive if values and positive else None,"net_without_largest_winner_points":total-best if values else None,"end_of_day_open_positions":0},"round_trip_log":trades,"opportunity_log":opportunities,"recent_oos_window_metrics":winmetrics,"direction_evidence":{"long":{"round_trips":long_n,"net_pnl_points":sum(t["net_pnl_points"] for t in trades if t["direction"]=="long")},"short":{"round_trips":short_n,"net_pnl_points":sum(t["net_pnl_points"] for t in trades if t["direction"]=="short")}},"coverage_reproduction":{"eligible_regime_observations":n,"eligible_long_events":long_n,"eligible_short_events":short_n,"recent_window_event_counts":counts},"integrity":{"future_sector_observations_used":0,"post_sealed_history_observations_used":0,"forbidden_regime_exposures":0,"overnight_exposure_observations":0,"end_of_day_open_positions":0},"warnings":["Final holdout opened once; no Strategy, Paper, Risk, Broker, or Live authority" if holdout else "Exploratory sector-relative performance only; no Strategy, Paper, Risk, Broker, or Live authority"]}
