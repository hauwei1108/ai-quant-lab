"""Deterministic research-only TX–US linkage drift coverage calculations."""

from __future__ import annotations

import math
import statistics
from datetime import date
from typing import Any


class TxUsLinkageDriftError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise TxUsLinkageDriftError(
            "tx_us_linkage_drift_date_invalid",
            "TX–US linkage drift input contains an invalid date",
        ) from exc


def _nearest_rank(values: list[float], fraction: float) -> float:
    if not values:
        raise TxUsLinkageDriftError(
            "tx_us_linkage_drift_data_invalid",
            "TX–US linkage drift requires a nonempty reference distribution",
        )
    return sorted(values)[max(0, math.ceil(len(values) * fraction) - 1)]


def _average_ranks(values: list[float]) -> list[float]:
    ordered = sorted(enumerate(values), key=lambda item: item[1])
    ranks = [0.0] * len(values)
    position = 0
    while position < len(ordered):
        end = position
        while end + 1 < len(ordered) and ordered[end + 1][1] == ordered[position][1]:
            end += 1
        average_rank = (position + end + 2) / 2.0
        for index in range(position, end + 1):
            ranks[ordered[index][0]] = average_rank
        position = end + 1
    return ranks


def _spearman(left: list[float], right: list[float]) -> float | None:
    if len(left) != len(right) or len(left) < 2:
        return None
    left_ranks = _average_ranks(left)
    right_ranks = _average_ranks(right)
    left_mean = statistics.fmean(left_ranks)
    right_mean = statistics.fmean(right_ranks)
    numerator = sum(
        (left_value - left_mean) * (right_value - right_mean)
        for left_value, right_value in zip(left_ranks, right_ranks)
    )
    left_variance = sum((value - left_mean) ** 2 for value in left_ranks)
    right_variance = sum((value - right_mean) ** 2 for value in right_ranks)
    if left_variance <= 0 or right_variance <= 0:
        return None
    return numerator / math.sqrt(left_variance * right_variance)


def _normalized_rank(current: float, reference: list[float]) -> float:
    return (sum(value <= current for value in reference) + 1) / (len(reference) + 1)


def validate_plan(plan: dict[str, Any]) -> dict[str, Any]:
    try:
        method_id = str(plan["method_id"])
        version = str(plan["version"])
        status = str(plan["status"])
        features = list(plan["frozen_features"])
        rule = dict(plan["frozen_drift_rule"])
        evaluation = dict(plan["evaluation_plan"])
        tx_contract = dict(plan["data_contract"]["tx"])
        us_contract = dict(plan["data_contract"]["us_risk"])
    except (KeyError, TypeError, ValueError) as exc:
        raise TxUsLinkageDriftError(
            "tx_us_linkage_drift_plan_invalid",
            "TX–US linkage drift research plan is incomplete",
        ) from exc
    expected_features = [
        "tx_20_day_realized_volatility_of_same_day_open_to_close_returns",
        "tx_5_day_absolute_compounded_same_day_open_to_close_return",
        "paired_20_day_spearman_correlation_of_tx_return_to_sp500_return",
        "paired_20_day_spearman_correlation_of_tx_return_to_nasdaq_return",
        "paired_20_day_spearman_correlation_of_tx_return_to_vix_change",
    ]
    expected_rule = {
        "feature_window_trading_days": 20,
        "reference_observations": 252,
        "minimum_prior_observations": 126,
        "us_to_tx_maximum_calendar_gap_days": 4,
        "normalization": "each current feature receives a normalized rank only against its own prior reference observations",
        "score": "maximum absolute distance of any current normalized feature rank from 0.50",
        "trigger": "score at or above its own prior-only nearest-rank 90th percentile",
        "output_when_triggered": "cash_only_research_gate",
        "output_when_not_triggered": "stable_for_research_only",
        "no_direction_prediction": True,
        "no_position_sizing": True,
    }
    if (
        plan.get("research_method_schema_version") != 1
        or method_id != "tx-us-linkage-drift-gate"
        or version != "0.2.0"
        or status != "frozen_pending_coverage_tool"
        or plan.get("mode") != "research"
        or plan.get("role") != "research_validity_gate"
        or features != expected_features
        or any(rule.get(key) != value for key, value in expected_rule.items())
        or tx_contract.get("product") != "TX"
        or tx_contract.get("dataset") != "TaiwanFuturesDaily"
        or us_contract.get("product") != "US-RISK"
        or us_contract.get("dataset") != "GlobalDailyClose"
        or us_contract.get("session") != "us_cash_close"
        or evaluation.get("historical_mechanism_window") != "2019-01-02 through 2022-12-30"
        or evaluation.get("recent_oos_window") != "2023-01-03 through 2025-08-19"
        or evaluation.get("final_unseen_history") != "2025-08-20 through 2026-08-13"
        or evaluation.get("final_unseen_access") != "sealed"
    ):
        raise TxUsLinkageDriftError(
            "tx_us_linkage_drift_plan_invalid",
            "TX–US linkage drift research plan violates its frozen contract",
        )
    return {
        "feature_window": 20,
        "reference_observations": 252,
        "minimum_prior_observations": 126,
        "maximum_gap_days": 4,
        "trigger_percentile": 0.90,
        "historical_window": (date(2019, 1, 2), date(2022, 12, 30)),
        "recent_window": (date(2023, 1, 3), date(2025, 8, 19)),
    }


def _daily_tx_returns(rows: list[dict[str, Any]]) -> dict[date, float]:
    values: dict[date, float] = {}
    for row in rows:
        day = _day(row.get("date"))
        try:
            opening = float(row["open"])
            closing = float(row["close"])
        except (KeyError, TypeError, ValueError) as exc:
            raise TxUsLinkageDriftError(
                "tx_us_linkage_drift_tx_invalid",
                "TX day observation has invalid open or close",
            ) from exc
        if not math.isfinite(opening) or not math.isfinite(closing) or opening <= 0 or closing <= 0:
            raise TxUsLinkageDriftError(
                "tx_us_linkage_drift_tx_invalid",
                "TX day observation has nonpositive or nonfinite prices",
            )
        if day in values:
            raise TxUsLinkageDriftError(
                "tx_us_linkage_drift_tx_invalid",
                "TX drift input contains duplicate dates",
            )
        values[day] = closing / opening - 1.0
    return values


def _us_returns(rows: list[dict[str, Any]]) -> list[tuple[date, float, float, float]]:
    ordered = sorted(rows, key=lambda row: str(row.get("date", "")))
    results: list[tuple[date, float, float, float]] = []
    for previous, current in zip(ordered, ordered[1:]):
        day = _day(current.get("date"))
        try:
            previous_sp500 = float(previous["sp500_close"])
            previous_nasdaq = float(previous["nasdaq_close"])
            previous_vix = float(previous["vix_close"])
            sp500 = float(current["sp500_close"])
            nasdaq = float(current["nasdaq_close"])
            vix = float(current["vix_close"])
        except (KeyError, TypeError, ValueError) as exc:
            raise TxUsLinkageDriftError(
                "tx_us_linkage_drift_us_invalid",
                "US risk observation contains invalid closes",
            ) from exc
        values = (previous_sp500, previous_nasdaq, previous_vix, sp500, nasdaq, vix)
        if not all(math.isfinite(value) and value > 0 for value in values):
            raise TxUsLinkageDriftError(
                "tx_us_linkage_drift_us_invalid",
                "US risk observation has nonpositive or nonfinite closes",
            )
        results.append(
            (
                day,
                sp500 / previous_sp500 - 1.0,
                nasdaq / previous_nasdaq - 1.0,
                vix / previous_vix - 1.0,
            )
        )
    return results


def build_drift_coverage(
    tx_rows: list[dict[str, Any]],
    us_rows: list[dict[str, Any]],
    parameters: dict[str, Any],
) -> dict[str, Any]:
    """Build a no-PnL, no-direction drift gate from completed TX and US closes."""

    tx_returns = _daily_tx_returns(tx_rows)
    tx_days = sorted(tx_returns)
    if not tx_days:
        raise TxUsLinkageDriftError(
            "tx_us_linkage_drift_tx_invalid",
            "TX drift input has no complete day observations",
        )
    pairs: list[dict[str, Any]] = []
    skipped_us_mappings = 0
    next_tx_index = 0
    for us_day, sp500_return, nasdaq_return, vix_return in _us_returns(us_rows):
        while next_tx_index < len(tx_days) and tx_days[next_tx_index] <= us_day:
            next_tx_index += 1
        if next_tx_index >= len(tx_days):
            continue
        tx_day = tx_days[next_tx_index]
        if (tx_day - us_day).days > parameters["maximum_gap_days"]:
            skipped_us_mappings += 1
            continue
        pairs.append(
            {
                "date": tx_day,
                "tx_return": tx_returns[tx_day],
                "sp500_return": sp500_return,
                "nasdaq_return": nasdaq_return,
                "vix_return": vix_return,
            }
        )
    if not pairs:
        raise TxUsLinkageDriftError(
            "tx_us_linkage_drift_mapping_empty",
            "No completed US close can be mapped to a following TX day",
        )

    feature_rows: list[dict[str, Any]] = []
    feature_window = parameters["feature_window"]
    for index, pair in enumerate(pairs):
        if index + 1 < feature_window:
            continue
        window = pairs[index - feature_window + 1 : index + 1]
        tx_returns_window = [float(item["tx_return"]) for item in window]
        sp500_window = [float(item["sp500_return"]) for item in window]
        nasdaq_window = [float(item["nasdaq_return"]) for item in window]
        vix_window = [float(item["vix_return"]) for item in window]
        compounded = math.prod(1.0 + value for value in tx_returns_window[-5:]) - 1.0
        correlations = (
            _spearman(tx_returns_window, sp500_window),
            _spearman(tx_returns_window, nasdaq_window),
            _spearman(tx_returns_window, vix_window),
        )
        if any(value is None or not math.isfinite(float(value)) for value in correlations):
            continue
        feature_rows.append(
            {
                "date": pair["date"],
                "features": [
                    statistics.stdev(tx_returns_window),
                    abs(compounded),
                    float(correlations[0]),
                    float(correlations[1]),
                    float(correlations[2]),
                ],
            }
        )

    feature_history: list[list[float]] = []
    score_history: list[float] = []
    drift_rows: list[dict[str, Any]] = []
    for row in feature_rows:
        features = list(row["features"])
        if len(feature_history) < parameters["minimum_prior_observations"]:
            feature_history.append(features)
            continue
        references = [
            [history[index] for history in feature_history[-parameters["reference_observations"] :]]
            for index in range(len(features))
        ]
        score = max(
            abs(_normalized_rank(feature, reference) - 0.50)
            for feature, reference in zip(features, references)
        )
        threshold = (
            _nearest_rank(
                score_history[-parameters["reference_observations"] :],
                parameters["trigger_percentile"],
            )
            if len(score_history) >= parameters["minimum_prior_observations"]
            else None
        )
        if threshold is not None:
            drift_rows.append(
                {
                    "date": row["date"],
                    "score": score,
                    "threshold": threshold,
                    "cash_only_research_gate": score >= threshold,
                }
            )
        feature_history.append(features)
        score_history.append(score)

    windows = {
        "historical_mechanism": parameters["historical_window"],
        "recent_oos": parameters["recent_window"],
    }
    drift_counts = {
        name: sum(start <= row["date"] <= end and row["cash_only_research_gate"] for row in drift_rows)
        for name, (start, end) in windows.items()
    }
    ready_counts = {
        name: sum(start <= row["date"] <= end for row in drift_rows)
        for name, (start, end) in windows.items()
    }
    return {
        "paired_tx_us_observations": len(pairs),
        "feature_ready_observations": len(feature_rows),
        "threshold_ready_observations": len(drift_rows),
        "cash_only_research_gate_observations": sum(
            row["cash_only_research_gate"] for row in drift_rows
        ),
        "window_cash_only_counts": drift_counts,
        "window_threshold_ready_counts": ready_counts,
        "skipped_us_mappings_over_maximum_gap": skipped_us_mappings,
        "drift_rows": drift_rows,
    }


def diagnose_benchmark(
    round_trips: list[dict[str, Any]],
    drift_rows: list[dict[str, Any]],
    *,
    minimum_drift_tagged_round_trips: int,
    minimum_stable_round_trips: int,
) -> dict[str, Any]:
    """Tag existing trades; never filter, replace, or recompute benchmark P&L."""

    drift_dates = {
        row["date"].isoformat()
        for row in drift_rows
        if row.get("cash_only_research_gate") is True
    }
    groups: dict[str, list[float]] = {"drift_tagged": [], "stable": []}
    for trade in round_trips:
        try:
            entry_date = _day(trade["entry_date"]).isoformat()
            net_pnl = float(trade["net_pnl_points"])
        except (KeyError, TypeError, ValueError) as exc:
            raise TxUsLinkageDriftError(
                "tx_us_linkage_drift_benchmark_invalid",
                "Benchmark round trip lacks a valid entry date or net P&L",
            ) from exc
        if not math.isfinite(net_pnl):
            raise TxUsLinkageDriftError(
                "tx_us_linkage_drift_benchmark_invalid",
                "Benchmark round trip has nonfinite net P&L",
            )
        groups["drift_tagged" if entry_date in drift_dates else "stable"].append(net_pnl)

    drift_values = groups["drift_tagged"]
    stable_values = groups["stable"]
    counts_sufficient = (
        len(drift_values) >= minimum_drift_tagged_round_trips
        and len(stable_values) >= minimum_stable_round_trips
    )
    drift_mean = statistics.fmean(drift_values) if drift_values else None
    stable_mean = statistics.fmean(stable_values) if stable_values else None
    decision = (
        "diagnostic_inconclusive"
        if not counts_sufficient
        else (
            "gate_warns_of_worse_trade_subset"
            if drift_mean is not None and stable_mean is not None and drift_mean < stable_mean
            else "no_benchmark_warning_support"
        )
    )
    return {
        "decision": decision,
        "total_round_trips": len(round_trips),
        "drift_tagged_round_trips": len(drift_values),
        "stable_round_trips": len(stable_values),
        "drift_tagged_total_net_pnl_points": sum(drift_values),
        "stable_total_net_pnl_points": sum(stable_values),
        "drift_tagged_mean_net_pnl_points": drift_mean,
        "stable_mean_net_pnl_points": stable_mean,
        "minimum_drift_tagged_round_trips": minimum_drift_tagged_round_trips,
        "minimum_stable_round_trips": minimum_stable_round_trips,
        "counts_sufficient": counts_sufficient,
        "filtered_counterfactual_calculated": False,
    }
