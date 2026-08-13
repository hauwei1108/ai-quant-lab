"""Exact frozen overnight-gap response research behind one small interface."""

from __future__ import annotations

import math
import statistics
from datetime import date
from typing import Any

from tools.backtest.lib.institutional_global_intraday import (
    continuous_r1_delivery_month,
)


CONTINUATION_ID = "tx-overnight-gap-opening-confirmation-continuation"
REVERSAL_ID = "tx-overnight-gap-opening-rejection-reversal"
SUPPORTED_IDS = {CONTINUATION_ID, REVERSAL_ID}


class OvernightGapOpeningError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise OvernightGapOpeningError(
            "overnight_gap_opening_date_invalid",
            "Overnight-gap input contains an invalid date",
        ) from exc


def _percentile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def _drawdown(returns: list[float]) -> float:
    equity = 1.0
    peak = 1.0
    maximum = 0.0
    for value in returns:
        equity *= 1 + value
        peak = max(peak, equity)
        maximum = min(maximum, equity / peak - 1)
    return maximum


def _parameters(config: dict[str, Any], hypothesis: dict[str, Any]) -> dict[str, Any]:
    hypothesis_id = str(hypothesis.get("hypothesis_id", ""))
    if hypothesis_id not in SUPPORTED_IDS:
        raise OvernightGapOpeningError(
            "overnight_gap_opening_hypothesis_unsupported",
            "Only the two frozen overnight-gap hypotheses are supported",
        )
    expected = {
        "reference_observations": 252,
        "minimum_prior_observations": 126,
        "absolute_gap_percentile": 0.80,
        "opening_bar_time": "08:46",
        "entry_bar_time": "08:47",
        "opening_response": (
            "same_direction_confirmation"
            if hypothesis_id == CONTINUATION_ID
            else "half_gap_rejection"
        ),
        "rejection_fraction": None if hypothesis_id == CONTINUATION_ID else 0.50,
        "exit": "day_session_close",
        "maximum_round_trips_per_day": 1,
        "end_of_day_flat": True,
    }
    supplied = hypothesis.get("parameters")
    if not isinstance(supplied, dict) or any(
        supplied.get(key) != value for key, value in expected.items()
    ):
        raise OvernightGapOpeningError(
            "overnight_gap_opening_parameters_invalid",
            "Overnight-gap parameters differ from the frozen rule",
        )
    try:
        values = {
            "hypothesis_id": hypothesis_id,
            "evaluation_start": _day(config["evaluation_start_date"]),
            "evaluation_end": _day(config["evaluation_end_date"]),
            "cost_per_side": float(config["cost_points_per_side"]),
            "annualization": int(config["annualization_periods"]),
            "point_value": float(config["point_value_twd"]),
        }
    except (KeyError, TypeError, ValueError) as exc:
        raise OvernightGapOpeningError(
            "overnight_gap_opening_config_invalid",
            "Overnight-gap config is incomplete",
        ) from exc
    if (
        values["evaluation_end"] < values["evaluation_start"]
        or not math.isclose(values["cost_per_side"], 6.0, abs_tol=1e-12)
        or values["annualization"] != 252
        or values["point_value"] <= 0
    ):
        raise OvernightGapOpeningError(
            "overnight_gap_opening_config_invalid",
            "Overnight-gap config must preserve the frozen cost and annualization",
        )
    return values


def _daily_by_identity(rows: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    selected: dict[tuple[str, str], dict[str, Any]] = {}
    for source in rows:
        row = dict(source)
        day_text = str(row.get("date", ""))
        contract = str(row.get("contract", ""))
        _day(day_text)
        try:
            opening = float(row["open"])
            closing = float(row["close"])
            volume = float(row.get("volume") or 0)
        except (KeyError, TypeError, ValueError) as exc:
            raise OvernightGapOpeningError(
                "overnight_gap_opening_daily_invalid",
                "TX daily row contains invalid prices",
            ) from exc
        if len(contract) != 6 or not contract.isdigit() or volume < 0:
            raise OvernightGapOpeningError(
                "overnight_gap_opening_daily_invalid",
                "TX daily row violates the explicit-contract data contract",
            )
        if volume == 0 and opening == 0 and closing == 0:
            continue
        if min(opening, closing) <= 0:
            raise OvernightGapOpeningError(
                "overnight_gap_opening_daily_invalid",
                "A traded TX daily row contains a non-positive price",
            )
        normalized = {**row, "date": day_text, "contract": contract, "open": opening, "close": closing, "volume": volume}
        key = (day_text, contract)
        existing = selected.get(key)
        if existing is not None and existing != normalized:
            raise OvernightGapOpeningError(
                "overnight_gap_opening_daily_conflict",
                "TX daily rows conflict for one contract and date",
            )
        selected[key] = normalized
    return selected


def _minute_by_date(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    selected: dict[str, list[dict[str, Any]]] = {}
    for source in rows:
        day_text = str(source.get("date", ""))
        _day(day_text)
        bars = source.get("bars")
        if source.get("contract") != "TXFR1" or not isinstance(bars, list) or len(bars) != 300:
            raise OvernightGapOpeningError(
                "overnight_gap_opening_minute_invalid",
                "Overnight-gap replay requires one complete TXFR1 day",
            )
        copied = [dict(bar) for bar in bars]
        existing = selected.get(day_text)
        if existing is not None and existing != copied:
            raise OvernightGapOpeningError(
                "overnight_gap_opening_minute_conflict",
                "TXFR1 minute days conflict for one date",
            )
        selected[day_text] = copied
    return selected


def evaluate_overnight_gap_opening(
    day_rows: list[dict[str, Any]],
    minute_days: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate one frozen gap response using only 08:46 information at entry."""

    parameters = _parameters(config, hypothesis)
    daily = _daily_by_identity(day_rows)
    minute = _minute_by_date(minute_days)
    trading_days = sorted({_day(day_text) for day_text in minute})
    trading_day_set = set(trading_days)
    eligible_gaps: list[float] = []
    period_log: list[dict[str, Any]] = []
    trade_log: list[dict[str, Any]] = []
    returns: list[float] = []
    net_values: list[float] = []
    gross_values: list[float] = []
    warmup_cash = 0
    contract_mismatch_cash = 0

    for index, execution_day in enumerate(trading_days):
        if index == 0:
            continue
        previous_day = trading_days[index - 1]
        delivery_month = continuous_r1_delivery_month(execution_day, trading_day_set)
        previous_delivery_month = continuous_r1_delivery_month(previous_day, trading_day_set)
        current_daily = daily.get((execution_day.isoformat(), str(delivery_month)))
        previous_daily = daily.get((previous_day.isoformat(), str(previous_delivery_month)))
        bars = minute[execution_day.isoformat()]
        complete_context = (
            delivery_month is not None
            and previous_delivery_month is not None
            and delivery_month == previous_delivery_month
            and current_daily is not None
            and previous_daily is not None
        )
        gap = None
        opening_move = None
        rejection_observed = None
        boundary = (
            _percentile(eligible_gaps[-252:], 0.80)
            if len(eligible_gaps) >= 126
            else None
        )
        position = 0
        event = "cash"
        if not complete_context:
            event = "contract_mismatch_or_roll_unsafe_cash"
        else:
            opening = float(bars[0]["open"])
            opening_close = float(bars[0]["close"])
            entry_price = float(bars[1]["open"])
            day_close = float(bars[-1]["close"])
            if min(opening, opening_close, entry_price, day_close, previous_daily["close"]) <= 0:
                raise OvernightGapOpeningError(
                    "overnight_gap_opening_minute_invalid",
                    "Overnight-gap replay contains invalid opening prices",
                )
            gap = opening - float(previous_daily["close"])
            opening_move = opening_close - opening
            rejection_observed = (
                -opening_move / gap if gap != 0 and opening_move * gap < 0 else 0.0
            )
            if boundary is None:
                event = "reference_warmup_cash"
            elif gap == 0:
                event = "zero_gap_cash"
            elif abs(gap) < boundary:
                event = "gap_below_boundary_cash"
            elif parameters["hypothesis_id"] == CONTINUATION_ID:
                if opening_move * gap > 0:
                    position = 1 if gap > 0 else -1
                    event = "opening_confirmation_continuation"
                else:
                    event = "opening_confirmation_missing_cash"
            elif rejection_observed >= 0.50:
                position = -1 if gap > 0 else 1
                event = "half_gap_rejection_reversal"
            else:
                event = "half_gap_rejection_missing_cash"
            eligible_gaps.append(abs(gap))

        if not parameters["evaluation_start"] <= execution_day <= parameters["evaluation_end"]:
            continue
        if event == "reference_warmup_cash":
            warmup_cash += 1
        elif event == "contract_mismatch_or_roll_unsafe_cash":
            contract_mismatch_cash += 1
        entry_price = float(bars[1]["open"]) if position else None
        exit_price = float(bars[-1]["close"]) if position else None
        gross = position * (float(exit_price) - float(entry_price)) if position else 0.0
        net = gross - (parameters["cost_per_side"] * 2 if position else 0.0)
        normalization = float(entry_price or bars[1]["open"])
        returns.append(net / normalization)
        gross_values.append(gross)
        net_values.append(net)
        item = {
            "signal_date": execution_day.isoformat(),
            "position": position,
            "end_of_day_position": 0,
            "event": event,
            "gap_points": gap,
            "gap_boundary": boundary,
            "opening_bar_move_points": opening_move,
            "rejection_fraction_observed": rejection_observed,
            "gross_pnl_points": gross,
            "net_pnl_points": net,
        }
        period_log.append(item)
        if position:
            trade_log.append(
                {
                    **item,
                    "direction": "long" if position > 0 else "short",
                    "contract": delivery_month,
                    "information_cutoff": bars[0]["timestamp"],
                    "entry_timestamp": bars[1]["timestamp"],
                    "entry_price": entry_price,
                    "exit_timestamp": bars[-1]["timestamp"],
                    "exit_price": exit_price,
                    "exit_reason": "day_session_close",
                    "winning": net > 0,
                }
            )
    if not period_log:
        raise OvernightGapOpeningError(
            "overnight_gap_opening_evaluation_empty",
            "No complete overnight-gap evaluation day is available",
        )
    mean_return = statistics.mean(returns)
    deviation = statistics.stdev(returns) if len(returns) > 1 else 0.0
    total_return = math.prod(1 + value for value in returns) - 1
    trade_pnls = [float(item["net_pnl_points"]) for item in trade_log]
    trade_mean = statistics.mean(trade_pnls) if trade_pnls else None
    trade_deviation = statistics.stdev(trade_pnls) if len(trade_pnls) > 1 else None
    trade_t = (
        trade_mean / (trade_deviation / math.sqrt(len(trade_pnls)))
        if trade_mean is not None and trade_deviation not in (None, 0)
        else None
    )
    gross_wins = sum(max(value, 0.0) for value in trade_pnls)
    gross_losses = -sum(min(value, 0.0) for value in trade_pnls)
    return {
        "sample": {"start": period_log[0]["signal_date"], "end": period_log[-1]["signal_date"], "observations": len(period_log)},
        "frozen_hypothesis_id": parameters["hypothesis_id"],
        "metrics": {
            "total_return_price_normalized": total_return,
            "annualized_return_price_normalized": ((1 + total_return) ** (parameters["annualization"] / len(returns)) - 1 if total_return > -1 else None),
            "annualized_volatility": deviation * math.sqrt(parameters["annualization"]),
            "sharpe_zero_rate": mean_return / deviation * math.sqrt(parameters["annualization"]) if deviation else None,
            "max_drawdown": _drawdown(returns),
            "total_gross_pnl_points": sum(gross_values),
            "total_pnl_points": sum(net_values),
            "total_pnl_twd_per_contract": sum(net_values) * parameters["point_value"],
            "round_trips": len(trade_log),
            "long_round_trips": sum(item["direction"] == "long" for item in trade_log),
            "short_round_trips": sum(item["direction"] == "short" for item in trade_log),
            "win_rate": sum(item["winning"] for item in trade_log) / len(trade_log) if trade_log else None,
            "average_net_pnl_points_per_trade": trade_mean,
            "profit_factor": gross_wins / gross_losses if gross_losses else None,
            "trade_pnl_t_statistic": trade_t,
            "trade_pnl_two_sided_normal_p_value": math.erfc(abs(trade_t) / math.sqrt(2)) if trade_t is not None else None,
            "reference_warmup_cash_observations": warmup_cash,
            "contract_mismatch_cash_observations": contract_mismatch_cash,
            "maximum_daily_round_trips_observed": 1 if trade_log else 0,
            "round_trip_limit_violations": 0,
            "overnight_exposure_observations": 0,
            "end_of_day_open_position_observations": 0,
        },
        "minute_integrity_evidence": {
            "signal_contract": "TXFR1",
            "signal_information_cutoff": "completed_08_46_bar",
            "entry_uses_08_47_open": True,
            "reference_includes_current": False,
            "reference_uses_future_observations": False,
            "position_after_day_close": 0,
        },
        "feature_log": period_log,
        "period_log": period_log,
        "trade_log": trade_log,
        "round_trip_log": trade_log,
        "warnings": [
            "Research-only engine; no Agent Signal, Go Runtime, Paper, Risk, Broker, Automation, deployment, or Live effect",
            "The overnight gap includes price movement after the prior day close, including the completed night session where present",
            "Every signal uses only the completed 08:46 bar and enters at the 08:47 open",
        ],
    }
