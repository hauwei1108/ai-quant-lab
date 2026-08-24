"""Research-only Sideway reversal after foreign/trust disagreement."""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from datetime import date
from typing import Any


class InstitutionalDisagreementIntradayError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise InstitutionalDisagreementIntradayError(
            "institutional_disagreement_date_invalid",
            "Institutional disagreement input contains an invalid date",
        ) from exc


def _max_drawdown(returns: list[float]) -> float:
    equity = peak = 1.0
    drawdown = 0.0
    for value in returns:
        equity *= 1 + value
        peak = max(peak, equity)
        drawdown = min(drawdown, equity / peak - 1)
    return drawdown


def _regime_evidence(
    period_log: list[dict[str, Any]],
    round_trips: list[dict[str, Any]],
) -> dict[str, Any]:
    buckets: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "observations": 0,
            "round_trips": 0,
            "long_round_trips": 0,
            "short_round_trips": 0,
            "net_pnl_points": 0.0,
            "win_rate": None,
            "best_trade_pnl_points": None,
            "pnl_without_best_trade_points": None,
        }
    )
    for period in period_log:
        key = f"{period['regime_direction']}|{period['regime_volatility']}"
        buckets[key]["observations"] += 1
    for trade in round_trips:
        key = f"{trade['regime_direction']}|{trade['regime_volatility']}"
        bucket = buckets[key]
        bucket["round_trips"] += 1
        bucket[f"{trade['direction']}_round_trips"] += 1
        bucket["net_pnl_points"] += float(trade["net_pnl_points"])
    for key, bucket in buckets.items():
        values = [
            float(trade["net_pnl_points"])
            for trade in round_trips
            if f"{trade['regime_direction']}|{trade['regime_volatility']}" == key
        ]
        if values:
            best = max(values)
            bucket["win_rate"] = sum(value > 0 for value in values) / len(values)
            bucket["best_trade_pnl_points"] = best
            bucket["pnl_without_best_trade_points"] = sum(values) - best
    return {"by_regime": dict(sorted(buckets.items()))}


def _validate_contract(config: dict[str, Any], candidate: dict[str, Any]) -> tuple[int, float, int]:
    parameters = candidate.get("parameters")
    coverage = candidate.get("research_coverage")
    event_filter = coverage.get("event_filter") if isinstance(coverage, dict) else None
    eligibility = candidate.get("regime_eligibility")
    expected_parameters = {
        "institutional_product": "TAIWAN-FOREIGN-TRUST-DISAGREEMENT-BREADTH",
        "investor_names": ["Foreign_Investor", "Investment_Trust"],
        "stock_id_pattern": "^[1-9][0-9]{3}$",
        "eligible_stock": "both investor daily net values are nonzero",
        "disagreement_condition": "disagreement_stock_count > agreement_stock_count",
        "signal_day_tx_return": "nonzero",
        "percentile_threshold": "none",
    }
    expected_filter = {
        "institutional_product": expected_parameters["institutional_product"],
        "disagreement_condition": expected_parameters["disagreement_condition"],
        "signal_day_tx_return": "nonzero",
        "direction_alignment": "Sideway_reverse_signal_day_return",
    }
    applicable = eligibility.get("applicable") if isinstance(eligibility, dict) else None
    expected_applicable = [
        {
            "direction": "Sideway",
            "volatility": ["Low", "Normal", "High"],
            "allowed_positions": ["long", "short"],
        }
    ]
    if (
        not isinstance(parameters, dict)
        or any(parameters.get(key) != value for key, value in expected_parameters.items())
        or not isinstance(event_filter, dict)
        or any(event_filter.get(key) != value for key, value in expected_filter.items())
        or candidate.get("regime_attribution_lag") != "prior_completed_day"
        or applicable != expected_applicable
    ):
        raise InstitutionalDisagreementIntradayError(
            "institutional_disagreement_parameters_invalid",
            "Institutional disagreement candidate changed its frozen rule",
        )
    minimum_expiry = parameters.get("minimum_trading_days_to_expiry")
    if (
        not isinstance(minimum_expiry, int)
        or isinstance(minimum_expiry, bool)
        or minimum_expiry < 1
        or config.get("minimum_trading_days_to_expiry") != minimum_expiry
    ):
        raise InstitutionalDisagreementIntradayError(
            "institutional_disagreement_parameters_changed",
            "Institutional disagreement config changed the frozen expiry rule",
        )
    cost_per_side = config.get("cost_points_per_side")
    annualization = config.get("annualization_periods")
    point_value = config.get("point_value_twd")
    if (
        not isinstance(cost_per_side, (int, float))
        or isinstance(cost_per_side, bool)
        or cost_per_side < 0
        or not isinstance(annualization, int)
        or isinstance(annualization, bool)
        or annualization <= 0
        or not isinstance(point_value, (int, float))
        or isinstance(point_value, bool)
        or point_value <= 0
    ):
        raise InstitutionalDisagreementIntradayError(
            "institutional_disagreement_config_invalid",
            "Institutional disagreement reporting or cost config is invalid",
        )
    return minimum_expiry, float(cost_per_side), annualization


def evaluate_institutional_disagreement_intraday(
    series: list[dict[str, Any]],
    disagreement_rows: list[dict[str, Any]],
    regime_tags: list[dict[str, Any]],
    config: dict[str, Any],
    candidate: dict[str, Any],
) -> dict[str, Any]:
    """Reverse the completed TX day only when the frozen disagreement state is active."""

    minimum_expiry, cost_per_side, annualization = _validate_contract(config, candidate)
    if len(series) != len(regime_tags):
        raise InstitutionalDisagreementIntradayError(
            "institutional_disagreement_regime_invalid",
            "Institutional disagreement Regime tags do not align with TX observations",
        )
    rows_by_date: dict[str, dict[str, Any]] = {}
    for row in disagreement_rows:
        day_text = str(row.get("date"))
        try:
            agreement = int(row["agreement_stocks"])
            disagreement = int(row["disagreement_stocks"])
            eligible = int(row["eligible_stocks"])
        except (KeyError, TypeError, ValueError) as exc:
            raise InstitutionalDisagreementIntradayError(
                "institutional_disagreement_row_invalid",
                "Institutional disagreement row is invalid",
            ) from exc
        if (
            row.get("market") != "TAIWAN_MIXED"
            or row.get("scope") != "numeric_four_digit_foreign_trust_disagreement_flow"
            or row.get("investor_names") != ["Foreign_Investor", "Investment_Trust"]
            or row.get("observation_status") != "complete"
            or row.get("decision_usable_from") != "next_trading_day_only"
            or agreement < 0
            or disagreement < 0
            or eligible <= 0
            or eligible != agreement + disagreement
            or row.get("disagreement_state") is not (disagreement > agreement)
        ):
            raise InstitutionalDisagreementIntradayError(
                "institutional_disagreement_row_invalid",
                "Institutional disagreement row violates its frozen contract",
            )
        _day(day_text)
        if day_text in rows_by_date:
            raise InstitutionalDisagreementIntradayError(
                "institutional_disagreement_duplicate",
                "Institutional disagreement contains a duplicate date",
            )
        rows_by_date[day_text] = row

    evaluation_start = _day(config.get("evaluation_start_date", config.get("start_date")))
    evaluation_end = _day(config.get("evaluation_end_date", config.get("end_date")))
    if evaluation_end < evaluation_start:
        raise InstitutionalDisagreementIntradayError(
            "institutional_disagreement_evaluation_invalid",
            "Institutional disagreement evaluation range is invalid",
        )

    period_log: list[dict[str, Any]] = []
    round_trips: list[dict[str, Any]] = []
    daily_returns: list[float] = []
    missing_observations = 0
    contract_change_cash = 0
    calendar_gap_cash = 0
    expiry_cash = 0
    regime_gate_cash = 0
    for index, signal in enumerate(series[:-1]):
        signal_date = str(signal.get("date"))
        execution = series[index + 1]
        execution_date = str(execution.get("date"))
        if not (
            evaluation_start <= _day(signal_date)
            and _day(execution_date) <= evaluation_end
        ):
            continue
        row = rows_by_date.get(signal_date)
        prior_tag = (
            regime_tags[index - 1]
            if index > 0
            else {"direction": "uncertain", "volatility": "uncertain", "date": None}
        )
        position = 0
        reason = "no_disagreement_state"
        if row is None:
            missing_observations += 1
            reason = "institutional_observation_missing"
        elif row["disagreement_state"]:
            signal_move = float(signal["close"]) - float(signal["open"])
            if signal_move > 0:
                position, reason = -1, "disagreement_positive_tx_reversal"
            elif signal_move < 0:
                position, reason = 1, "disagreement_negative_tx_reversal"
            else:
                reason = "zero_signal_day_tx_return"
        if position and not (
            prior_tag.get("direction") == "Sideway"
            and prior_tag.get("volatility") in {"Low", "Normal", "High"}
        ):
            position, reason = 0, "regime_gate_cash"
            regime_gate_cash += 1
        if position and (_day(execution_date) - _day(signal_date)).days > 4:
            position, reason = 0, "calendar_gap_before_execution"
            calendar_gap_cash += 1
        signal_contract = str(signal.get("contract"))
        if position and (not signal_contract or signal_contract != str(execution.get("contract"))):
            position, reason = 0, "contract_changed_before_execution"
            contract_change_cash += 1
        if position and any(
            item.get("verified_last_trading_day") is None
            or item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"]) <= minimum_expiry
            for item in (signal, execution)
        ):
            position, reason = 0, "expiry_not_safe"
            expiry_cash += 1

        gross = net = normalized_return = 0.0
        if position:
            if execution.get("open") is None or execution.get("close") is None:
                raise InstitutionalDisagreementIntradayError(
                    "intraday_contract_price_missing",
                    "Execution-day open or close is missing",
                )
            gross = position * (float(execution["close"]) - float(execution["open"]))
            net = gross - 2 * cost_per_side
            normalized_return = net / float(execution["open"])
            round_trips.append(
                {
                    "signal_date": signal_date,
                    "entry_date": execution_date,
                    "exit_date": execution_date,
                    "contract": signal_contract,
                    "direction": "long" if position > 0 else "short",
                    "entry_price": float(execution["open"]),
                    "exit_price": float(execution["close"]),
                    "gross_pnl_points": gross,
                    "total_cost_points": 2 * cost_per_side,
                    "net_pnl_points": net,
                    "entry_reason": reason,
                    "exit_reason": "end_of_day_flat",
                    "regime_direction": prior_tag.get("direction"),
                    "regime_volatility": prior_tag.get("volatility"),
                    "regime_information_date": prior_tag.get("date"),
                }
            )
        daily_returns.append(normalized_return)
        period_log.append(
            {
                "signal_date": signal_date,
                "execution_date": execution_date,
                "agreement_stocks": row.get("agreement_stocks") if row else None,
                "disagreement_stocks": row.get("disagreement_stocks") if row else None,
                "disagreement_state": row.get("disagreement_state") if row else None,
                "position": position,
                "reason": reason,
                "regime_direction": prior_tag.get("direction"),
                "regime_volatility": prior_tag.get("volatility"),
                "regime_information_date": prior_tag.get("date"),
                "gross_pnl_points": gross,
                "net_pnl_points": net,
                "end_of_day_position": 0,
            }
        )

    net_values = [float(item["net_pnl_points"]) for item in round_trips]
    gross_values = [float(item["gross_pnl_points"]) for item in round_trips]
    mean_return = statistics.mean(daily_returns) if daily_returns else 0.0
    stdev = statistics.stdev(daily_returns) if len(daily_returns) > 1 else 0.0
    best_trade = max(net_values) if net_values else None
    return {
        "metrics": {
            "round_trips": len(round_trips),
            "long_round_trips": sum(item["direction"] == "long" for item in round_trips),
            "short_round_trips": sum(item["direction"] == "short" for item in round_trips),
            "gross_pnl_points": sum(gross_values),
            "net_pnl_points": sum(net_values),
            "total_cost_points": len(round_trips) * 2 * cost_per_side,
            "win_rate": (sum(value > 0 for value in net_values) / len(net_values)) if net_values else None,
            "best_trade_pnl_points": best_trade,
            "pnl_without_best_trade_points": sum(net_values) - best_trade if best_trade is not None else None,
            "total_return_price_normalized": sum(daily_returns),
            "sharpe_zero_rate": (mean_return / stdev * math.sqrt(annualization)) if stdev > 0 else None,
            "max_drawdown": _max_drawdown(daily_returns),
            "contract_change_cash_observations": contract_change_cash,
            "calendar_gap_cash_observations": calendar_gap_cash,
            "expiry_cash_observations": expiry_cash,
            "regime_gate_cash_observations": regime_gate_cash,
            "missing_institutional_observations": missing_observations,
            "end_of_day_open_positions": 0,
        },
        "round_trip_log": round_trips,
        "period_log": period_log,
        "regime_evidence": _regime_evidence(period_log, round_trips),
        "integrity": {
            "future_institutional_observations_used": 0,
            "duplicate_institutional_dates": 0,
            "held_contract_substitutions": 0,
            "overnight_exposure_observations": 0,
            "end_of_day_open_positions": 0,
            "forbidden_regime_exposures": 0,
        },
        "warnings": [
            "Research-only institutional disagreement result; it cannot authorize Signal, Paper, Risk, Broker, or Live",
            "FinMind institutional observations are used only from the next trading day; exact daily finalization time is unknown",
        ],
    }
