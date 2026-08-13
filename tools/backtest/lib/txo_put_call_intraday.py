"""Two exact frozen market-wide TXO Put/Call research rules."""

from __future__ import annotations

import math
import statistics
from bisect import bisect_right
from datetime import date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo


OI_CROWDING_ID = "txo-put-call-open-interest-crowding-reversal"
DISAGREEMENT_ID = "txo-put-call-volume-open-interest-disagreement-reversal"
SUPPORTED_HYPOTHESES = {OI_CROWDING_ID, DISAGREEMENT_ID}
REFERENCE_OBSERVATIONS = 252
MINIMUM_PRIOR_OBSERVATIONS = 126
LOWER_PERCENTILE = 0.20
UPPER_PERCENTILE = 0.80
DISAGREEMENT_THRESHOLD = 0.40
TAIPEI = ZoneInfo("Asia/Taipei")


class TxoPutCallIntradayError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise TxoPutCallIntradayError(
            "txo_put_call_date_invalid",
            "TXO Put/Call research input contains an invalid date",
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


def _percentile_rank(prior_values: list[float], value: float) -> float:
    """Empirical prior-only CDF; ties count as already observed values."""

    return bisect_right(sorted(prior_values), value) / len(prior_values)


def _expiry_unsafe(contract: str, execution_day: date) -> bool:
    if len(contract) != 6 or not contract.isdigit():
        return True
    year = int(contract[:4])
    month = int(contract[4:])
    if not 1 <= month <= 12:
        return True
    first = date(year, month, 1)
    nominal_last_day = date(year, month, 1 + (2 - first.weekday()) % 7 + 14)
    return execution_day >= nominal_last_day


def _drawdown(returns: list[float]) -> float:
    equity = 1.0
    peak = 1.0
    maximum = 0.0
    for value in returns:
        equity *= 1 + value
        peak = max(peak, equity)
        maximum = min(maximum, equity / peak - 1)
    return maximum


def _validated_parameters(config: dict[str, Any], hypothesis: dict[str, Any]) -> dict[str, Any]:
    hypothesis_id = str(hypothesis.get("hypothesis_id", ""))
    if hypothesis_id not in SUPPORTED_HYPOTHESES:
        raise TxoPutCallIntradayError(
            "txo_put_call_hypothesis_unsupported",
            "Only the two frozen TXO Put/Call hypotheses are supported",
        )
    parameters = hypothesis.get("parameters")
    if (
        not isinstance(parameters, dict)
        or parameters.get("maximum_round_trips_per_day") != 1
        or parameters.get("end_of_day_flat") is not True
    ):
        raise TxoPutCallIntradayError(
            "txo_put_call_parameters_invalid",
            "TXO Put/Call hypothesis violates the frozen one-contract day-flat contract",
        )
    try:
        values = {
            "hypothesis_id": hypothesis_id,
            "evaluation_start_date": _day(config["evaluation_start_date"]),
            "evaluation_end_date": _day(config["evaluation_end_date"]),
            "cost_points_per_side": float(config["cost_points_per_side"]),
            "annualization_periods": int(config["annualization_periods"]),
            "point_value_twd": float(config["point_value_twd"]),
        }
    except (KeyError, TypeError, ValueError) as exc:
        raise TxoPutCallIntradayError(
            "txo_put_call_config_invalid",
            "TXO Put/Call backtest config is incomplete",
        ) from exc
    if (
        values["evaluation_end_date"] < values["evaluation_start_date"]
        or not math.isclose(values["cost_points_per_side"], 6.0, abs_tol=1e-12)
        or values["annualization_periods"] != 252
        or values["point_value_twd"] <= 0
    ):
        raise TxoPutCallIntradayError(
            "txo_put_call_config_invalid",
            "TXO Put/Call config must preserve the frozen 12-point round-trip cost",
        )
    return values


def _sentiment_by_date(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    selected: dict[str, dict[str, Any]] = {}
    for source in rows:
        row = dict(source)
        day_text = str(row.get("date", ""))
        _day(day_text)
        existing = selected.get(day_text)
        if existing is not None:
            if existing != row:
                raise TxoPutCallIntradayError(
                    "txo_put_call_conflict",
                    "TXO Put/Call observations conflict for one date",
                )
            continue
        try:
            put_volume = int(row["put_volume"])
            call_volume = int(row["call_volume"])
            put_oi = int(row["put_open_interest"])
            call_oi = int(row["call_open_interest"])
            volume_ratio = float(row["put_call_volume_ratio"])
            oi_ratio = float(row["put_call_open_interest_ratio"])
        except (KeyError, TypeError, ValueError) as exc:
            raise TxoPutCallIntradayError(
                "txo_put_call_market_invalid",
                "TXO Put/Call observation contains invalid totals",
            ) from exc
        publication_status = row.get("publication_time_status")
        publication_at = row.get("publication_at")
        published: datetime | None = None
        if publication_status == "verified":
            try:
                published = datetime.fromisoformat(str(publication_at))
            except ValueError as exc:
                raise TxoPutCallIntradayError(
                    "txo_put_call_publication_invalid",
                    "Verified TXO Put/Call observation lacks a valid publication timestamp",
                ) from exc
            if published.tzinfo is None or row.get("qualification_eligible") is not True:
                raise TxoPutCallIntradayError(
                    "txo_put_call_publication_invalid",
                    "Verified TXO Put/Call publication must be timezone-aware",
                )
        elif (
            publication_status != "UNKNOWN"
            or publication_at is not None
            or row.get("qualification_eligible") is not False
        ):
            raise TxoPutCallIntradayError(
                "txo_put_call_publication_invalid",
                "Unknown TXO Put/Call publication cannot be qualification eligible",
            )
        if (
            row.get("product") != "TXO"
            or row.get("contract_scope") != "monthly_and_weekly_combined"
            or row.get("observation_status") != "complete"
            or min(put_volume, call_volume, put_oi, call_oi) < 0
            or call_volume == 0
            or call_oi == 0
            or not math.isclose(volume_ratio, put_volume / call_volume, abs_tol=1e-12)
            or not math.isclose(oi_ratio, put_oi / call_oi, abs_tol=1e-12)
        ):
            raise TxoPutCallIntradayError(
                "txo_put_call_market_invalid",
                "TXO Put/Call observation violates the official-total data contract",
            )
        selected[day_text] = row
    return selected


def _price_days(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    identities: dict[tuple[str, str], dict[str, Any]] = {}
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
            raise TxoPutCallIntradayError(
                "txo_put_call_price_invalid",
                "TX execution row contains invalid prices",
            ) from exc
        if volume < 0:
            raise TxoPutCallIntradayError(
                "txo_put_call_price_invalid",
                "TX execution row contains invalid prices",
            )
        if opening <= 0 or closing <= 0:
            if volume == 0:
                continue
            raise TxoPutCallIntradayError(
                "txo_put_call_price_invalid",
                "TX execution row contains invalid prices",
            )
        normalized = {**row, "date": day_text, "contract": contract, "open": opening, "close": closing, "volume": volume}
        identity = (day_text, contract)
        existing = identities.get(identity)
        if existing is not None and existing != normalized:
            raise TxoPutCallIntradayError(
                "txo_put_call_price_conflict",
                "TX execution prices conflict for one contract and date",
            )
        identities[identity] = normalized
    for row in identities.values():
        grouped.setdefault(row["date"], []).append(row)
    return [
        max(candidates, key=lambda item: (item["volume"], item["contract"]))
        for _, candidates in sorted(grouped.items())
    ]


def evaluate_txo_put_call_intraday(
    day_rows: list[dict[str, Any]],
    sentiment_rows: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate exactly one frozen prior-only rule from open to close."""

    parameters = _validated_parameters(config, hypothesis)
    prices = _price_days(day_rows)
    sentiment = _sentiment_by_date(sentiment_rows)
    evaluation_indices = [
        index
        for index, row in enumerate(prices)
        if index > 0
        and parameters["evaluation_start_date"] <= _day(row["date"]) <= parameters["evaluation_end_date"]
    ]
    if not evaluation_indices:
        raise TxoPutCallIntradayError(
            "txo_put_call_evaluation_period_empty",
            "No complete TX day is available in the evaluation period",
        )

    eligible_sentiment = [sentiment[key] for key in sorted(sentiment)]
    sentiment_index = {row["date"]: index for index, row in enumerate(eligible_sentiment)}
    returns: list[float] = []
    gross_values: list[float] = []
    net_values: list[float] = []
    period_log: list[dict[str, Any]] = []
    trade_log: list[dict[str, Any]] = []
    reference_warmup_cash = 0
    missing_context_cash = 0
    contract_change_cash = 0
    unsafe_expiry_cash = 0
    publication_lag_cash = 0
    unknown_publication_observations = 0

    for index in evaluation_indices:
        execution = prices[index]
        prior_price = prices[index - 1]
        signal = sentiment.get(prior_price["date"])
        position = 0
        reason = "cash"
        signal_details: dict[str, Any] = {}
        reference_ready = False
        if signal is None:
            missing_context_cash += 1
            reason = "missing_prior_sentiment_cash"
        else:
            signal_index = sentiment_index[signal["date"]]
            prior = eligible_sentiment[max(0, signal_index - REFERENCE_OBSERVATIONS) : signal_index]
            reference_ready = len(prior) >= MINIMUM_PRIOR_OBSERVATIONS
            unknown_publication_observations += int(signal["publication_time_status"] == "UNKNOWN")
            if not reference_ready:
                reference_warmup_cash += 1
                reason = "reference_warmup_cash"
            elif parameters["hypothesis_id"] == OI_CROWDING_ID:
                prior_values = [float(item["put_call_open_interest_ratio"]) for item in prior]
                lower = _percentile(prior_values, LOWER_PERCENTILE)
                upper = _percentile(prior_values, UPPER_PERCENTILE)
                value = float(signal["put_call_open_interest_ratio"])
                signal_details = {
                    "open_interest_ratio": value,
                    "lower_boundary": lower,
                    "upper_boundary": upper,
                }
                if value >= upper:
                    position = 1
                    reason = "upper_crowding_reversal_long"
                elif value <= lower:
                    position = -1
                    reason = "lower_crowding_reversal_short"
            else:
                prior_volume = [float(item["put_call_volume_ratio"]) for item in prior]
                prior_oi = [float(item["put_call_open_interest_ratio"]) for item in prior]
                volume_rank = _percentile_rank(prior_volume, float(signal["put_call_volume_ratio"]))
                oi_rank = _percentile_rank(prior_oi, float(signal["put_call_open_interest_ratio"]))
                score = volume_rank - oi_rank
                signal_details = {
                    "volume_percentile_rank": volume_rank,
                    "open_interest_percentile_rank": oi_rank,
                    "disagreement_score": score,
                }
                if score >= DISAGREEMENT_THRESHOLD:
                    position = 1
                    reason = "positive_disagreement_reversal_long"
                elif score <= -DISAGREEMENT_THRESHOLD:
                    position = -1
                    reason = "negative_disagreement_reversal_short"

        same_contract = prior_price["contract"] == execution["contract"]
        expiry_unsafe = _expiry_unsafe(prior_price["contract"], _day(execution["date"]))
        publication_usable = True
        if signal is not None and signal["publication_time_status"] == "verified":
            published = datetime.fromisoformat(str(signal["publication_at"])).astimezone(TAIPEI)
            execution_open = datetime.combine(
                _day(execution["date"]),
                time(8, 45),
                tzinfo=TAIPEI,
            )
            publication_usable = published <= execution_open
        if position and not publication_usable:
            position = 0
            publication_lag_cash += 1
            reason = "publication_after_execution_open_cash"
        if position and not same_contract:
            position = 0
            contract_change_cash += 1
            reason = "execution_contract_changed_cash"
        if position and expiry_unsafe:
            position = 0
            unsafe_expiry_cash += 1
            reason = "expiry_unsafe_cash"

        gross = position * (execution["close"] - execution["open"])
        net = gross - (2 * parameters["cost_points_per_side"] if position else 0.0)
        normalized = net / execution["open"]
        returns.append(normalized)
        gross_values.append(gross)
        net_values.append(net)
        period_log.append(
            {
                "signal_date": signal["date"] if signal else None,
                "execution_date": execution["date"],
                "position": position,
                "end_of_day_position": 0,
                "round_trips": 1 if position else 0,
                "gross_pnl_points": gross,
                "net_pnl_points": net,
                "event": reason,
                **signal_details,
            }
        )
        if position:
            trade_log.append(
                {
                    "sentiment_date": signal["date"],
                    "execution_date": execution["date"],
                    "contract": execution["contract"],
                    "direction": "long" if position > 0 else "short",
                    "entry_price": execution["open"],
                    "exit_price": execution["close"],
                    "exit_reason": "day_session_close",
                    "gross_pnl_points": gross,
                    "net_pnl_points": net,
                    "publication_time_status": signal["publication_time_status"],
                    "winning": net > 0,
                    **signal_details,
                }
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
    publication_status = (
        "UNKNOWN"
        if any(row["publication_time_status"] == "UNKNOWN" for row in eligible_sentiment)
        else "verified"
    )
    qualification_eligible = publication_status == "verified"
    return {
        "sample": {
            "start": period_log[0]["execution_date"],
            "end": period_log[-1]["execution_date"],
            "observations": len(period_log),
        },
        "frozen_hypothesis_id": parameters["hypothesis_id"],
        "publication_time_status": publication_status,
        "qualification_eligible": qualification_eligible,
        "metrics": {
            "total_return_price_normalized": total_return,
            "annualized_return_price_normalized": (
                (1 + total_return) ** (parameters["annualization_periods"] / len(returns)) - 1
                if total_return > -1
                else None
            ),
            "annualized_volatility": deviation * math.sqrt(parameters["annualization_periods"]),
            "sharpe_zero_rate": mean_return / deviation * math.sqrt(parameters["annualization_periods"]) if deviation else None,
            "max_drawdown": _drawdown(returns),
            "total_gross_pnl_points": sum(gross_values),
            "total_pnl_points": sum(net_values),
            "total_pnl_twd_per_contract": sum(net_values) * parameters["point_value_twd"],
            "round_trips": len(trade_log),
            "long_round_trips": sum(item["direction"] == "long" for item in trade_log),
            "short_round_trips": sum(item["direction"] == "short" for item in trade_log),
            "win_rate": sum(item["winning"] for item in trade_log) / len(trade_log) if trade_log else None,
            "average_net_pnl_points_per_trade": trade_mean,
            "profit_factor": gross_wins / gross_losses if gross_losses else None,
            "trade_pnl_t_statistic": trade_t,
            "trade_pnl_two_sided_normal_p_value": math.erfc(abs(trade_t) / math.sqrt(2)) if trade_t is not None else None,
            "turnover_sides": len(trade_log) * 2,
            "market_exposure_ratio": len(trade_log) / len(period_log),
            "cash_ratio": 1 - len(trade_log) / len(period_log),
            "reference_warmup_cash_observations": reference_warmup_cash,
            "missing_context_cash_observations": missing_context_cash,
            "contract_change_cash_observations": contract_change_cash,
            "unsafe_expiry_cash_observations": unsafe_expiry_cash,
            "publication_lag_cash_observations": publication_lag_cash,
            "unknown_publication_observations": unknown_publication_observations,
            "maximum_daily_round_trips_observed": max(item["round_trips"] for item in period_log),
            "round_trip_limit_violations": 0,
            "overnight_exposure_observations": 0,
            "end_of_day_open_position_observations": 0,
        },
        "period_log": period_log,
        "trade_log": trade_log,
        "round_trip_log": trade_log,
        "warnings": [
            "Research-only engine; no Signal, Go Runtime, Paper, Risk, Broker, Automation, deployment, or Live effect",
            "Historical publication time is UNKNOWN; exploratory results cannot qualify a strategy or authorize Paper",
            "Every position is limited to one explicit TX contract from the next complete day-session open to close",
        ],
    }
