"""Research-only comparison of TMF-native and TX-derived market state.

The diagnostic uses completed daily observations only.  It does not select a
strategy, calculate strategy PnL, or grant Paper/Live authority.
"""

from __future__ import annotations

import math
import statistics
from datetime import date
from typing import Any


class RegimeSelectionPolicyError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise RegimeSelectionPolicyError(
            "regime_selection_date_invalid", "Regime selection dates must be YYYY-MM-DD"
        ) from exc


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def _finite_positive(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) and parsed > 0 else None


def frozen_policy_features(
    evidence: dict[str, Any],
    contract: dict[str, Any],
    mechanism: str,
    hard_regime_eligible: bool,
) -> dict[str, float]:
    """Apply only the transformation declared by a versioned research contract."""

    trailing_return = evidence.get("trailing_return_60")
    sma_distance = evidence.get("sma120_distance_fraction")
    volatility_percentile = evidence.get("volatility_percentile")
    values = (trailing_return, sma_distance, volatility_percentile)
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) for value in values):
        raise RegimeSelectionPolicyError(
            "regime_policy_feature_missing", "Continuous policy evidence is incomplete"
        )
    rule = contract.get("direction_fit", {}).get(mechanism, {})
    scale = rule.get("scale")
    if isinstance(scale, bool) or not isinstance(scale, (int, float)) or not math.isfinite(scale) or scale <= 0:
        raise RegimeSelectionPolicyError(
            "regime_policy_contract_invalid", "Direction-fit scale is invalid"
        )
    if (
        rule.get("operator") == "minimum_clamped_negative_ratio"
        and rule.get("inputs") == ["trailing_return_60", "sma120_distance_fraction"]
    ):
        direction_fit = min(
            max(0.0, min(1.0, -float(trailing_return) / scale)),
            max(0.0, min(1.0, -float(sma_distance) / scale)),
        )
    elif (
        rule.get("operator") == "one_minus_max_clamped_absolute_ratio"
        and rule.get("inputs") == ["trailing_return_60", "sma120_distance_fraction"]
    ):
        direction_fit = 1.0 - max(
            max(0.0, min(1.0, abs(float(trailing_return)) / scale)),
            max(0.0, min(1.0, abs(float(sma_distance)) / scale)),
        )
    else:
        raise RegimeSelectionPolicyError(
            "regime_policy_contract_invalid", "Unsupported versioned direction-fit rule"
        )
    return {
        "hard_regime_eligible": 1.0 if hard_regime_eligible else 0.0,
        "continuous_direction_fit": direction_fit,
        "volatility_percentile": max(0.0, min(1.0, float(volatility_percentile))),
    }


def build_regime_observations(
    series: list[dict[str, Any]],
    spec: dict[str, Any],
    require_unique_ordered_dates: bool = True,
) -> list[dict[str, Any]]:
    """Reproduce Regime v1 while exposing continuous prior-only evidence."""

    dimensions = spec.get("dimensions", {})
    direction_spec = dimensions.get("direction", {})
    volatility_spec = dimensions.get("volatility", {})
    sma_window = int(direction_spec.get("close_sma_window", 0))
    return_lookback = int(direction_spec.get("return_lookback", 0))
    bull_minimum = float(direction_spec.get("bull", {}).get("minimum_return", 0))
    bear_maximum = float(direction_spec.get("bear", {}).get("maximum_return", 0))
    realized_window = int(volatility_spec.get("realized_window", 0))
    annualization = int(volatility_spec.get("annualization_periods", 0))
    reference_window = int(volatility_spec.get("trailing_reference_window", 0))
    low_fraction = float(volatility_spec.get("low_percentile", -1))
    high_fraction = float(volatility_spec.get("high_percentile", -1))
    if (
        sma_window <= 1
        or return_lookback <= 0
        or realized_window <= 1
        or annualization <= 0
        or reference_window <= 1
        or not 0 <= low_fraction < high_fraction <= 1
        or volatility_spec.get("reference_includes_current") is not False
    ):
        raise RegimeSelectionPolicyError(
            "regime_selection_spec_invalid", "The frozen Regime specification is invalid"
        )

    ordered = (
        sorted(series, key=lambda item: str(item.get("date")))
        if require_unique_ordered_dates
        else list(series)
    )
    dates = [str(item.get("date")) for item in ordered]
    if require_unique_ordered_dates and (
        len(set(dates)) != len(dates)
        or any(_day(left) >= _day(right) for left, right in zip(dates, dates[1:]))
    ):
        raise RegimeSelectionPolicyError(
            "regime_selection_series_invalid", "Daily observations must be unique and ordered"
        )
    closes = [_finite_positive(item.get("close")) for item in ordered]
    if any(value is None for value in closes):
        raise RegimeSelectionPolicyError(
            "regime_selection_series_invalid", "Every market-state observation needs a positive close"
        )
    close_values = [float(value) for value in closes if value is not None]

    daily_returns: list[float | None] = [None]
    for index in range(1, len(close_values)):
        daily_returns.append(close_values[index] / close_values[index - 1] - 1)
    realized: list[float | None] = []
    for index in range(len(close_values)):
        window = daily_returns[index - realized_window + 1 : index + 1]
        if index < realized_window or len(window) != realized_window or any(value is None for value in window):
            realized.append(None)
        else:
            realized.append(
                statistics.stdev(float(value) for value in window if value is not None)
                * math.sqrt(annualization)
            )

    result: list[dict[str, Any]] = []
    for index, item in enumerate(ordered):
        close = close_values[index]
        sma = (
            statistics.mean(close_values[index - sma_window + 1 : index + 1])
            if index + 1 >= sma_window
            else None
        )
        trailing_return = (
            close / close_values[index - return_lookback] - 1
            if index >= return_lookback
            else None
        )
        direction = "uncertain"
        if sma is not None and trailing_return is not None:
            if close > sma and trailing_return >= bull_minimum:
                direction = "Bull"
            elif close < sma and trailing_return <= bear_maximum:
                direction = "Bear"
            else:
                direction = "Sideway"

        current_volatility = realized[index]
        prior = [
            float(value)
            for value in realized[max(0, index - reference_window) : index]
            if value is not None
        ]
        low_boundary = high_boundary = volatility_percentile = None
        volatility = "uncertain"
        if current_volatility is not None and len(prior) == reference_window:
            low_boundary = _percentile(prior, low_fraction)
            high_boundary = _percentile(prior, high_fraction)
            volatility_percentile = sum(value <= current_volatility for value in prior) / len(prior)
            if current_volatility <= low_boundary:
                volatility = "Low"
            elif current_volatility >= high_boundary:
                volatility = "High"
            else:
                volatility = "Normal"
        result.append(
            {
                "date": str(item["date"]),
                "direction": direction,
                "volatility": volatility,
                "determinate": direction != "uncertain" and volatility != "uncertain",
                "evidence": {
                    "close": close,
                    "direction_sma": sma,
                    "sma_distance_fraction": close / sma - 1 if sma else None,
                    "trailing_return": trailing_return,
                    "realized_volatility": current_volatility,
                    "volatility_percentile": volatility_percentile,
                    "low_volatility_boundary": low_boundary,
                    "high_volatility_boundary": high_boundary,
                },
            }
        )
    return result


def _median(rows: list[dict[str, Any]], field: str) -> float | None:
    values = [float(item[field]) for item in rows if item.get(field) is not None]
    return statistics.median(values) if values else None


def _bucket(rows: list[dict[str, Any]], field: str, value: str) -> dict[str, Any]:
    selected = [item for item in rows if item[field] == value]
    return {
        "observations": len(selected),
        "median_next_day_return": _median(selected, "next_day_return"),
        "median_normalized_range": _median(selected, "normalized_range"),
        "median_directional_efficiency": _median(selected, "directional_efficiency"),
    }


def _dynamics(labels: list[dict[str, Any]]) -> dict[str, Any]:
    keys = [
        f'{item["direction"]}|{item["volatility"]}'
        for item in labels
        if item.get("determinate")
    ]
    transitions = sum(left != right for left, right in zip(keys, keys[1:]))
    dwell: list[int] = []
    for key in keys:
        if not dwell or key != previous:
            dwell.append(1)
        else:
            dwell[-1] += 1
        previous = key
    return {
        "determinate_observations": len(keys),
        "transition_count": transitions,
        "transition_rate": transitions / (len(keys) - 1) if len(keys) > 1 else None,
        "median_dwell_observations": statistics.median(dwell) if dwell else None,
    }


def _effects(rows: list[dict[str, Any]]) -> dict[str, Any]:
    direction = {name: _bucket(rows, "direction", name) for name in ("Bull", "Bear", "Sideway")}
    volatility = {name: _bucket(rows, "volatility", name) for name in ("High", "Normal", "Low")}
    bull_return = direction["Bull"]["median_next_day_return"]
    bear_return = direction["Bear"]["median_next_day_return"]
    high_range = volatility["High"]["median_normalized_range"]
    low_range = volatility["Low"]["median_normalized_range"]
    directional_rows = [item for item in rows if item["direction"] in {"Bull", "Bear"}]
    sideway_rows = [item for item in rows if item["direction"] == "Sideway"]
    directional_efficiency = _median(directional_rows, "directional_efficiency")
    sideway_efficiency = _median(sideway_rows, "directional_efficiency")
    return {
        "by_direction": direction,
        "by_volatility": volatility,
        "bull_minus_bear_median_next_day_return": (
            bull_return - bear_return if bull_return is not None and bear_return is not None else None
        ),
        "high_divided_by_low_median_normalized_range": (
            high_range / low_range if high_range is not None and low_range not in (None, 0) else None
        ),
        "directional_minus_sideway_median_efficiency": (
            directional_efficiency - sideway_efficiency
            if directional_efficiency is not None and sideway_efficiency is not None
            else None
        ),
    }


def evaluate_regime_selection_source(
    tx_series: list[dict[str, Any]],
    tmf_series: list[dict[str, Any]],
    spec: dict[str, Any],
    config: dict[str, Any],
) -> dict[str, Any]:
    """Compare sources and test whether the hard labels separate next-day outcomes."""

    if config.get("mode") != "research" or config.get("parameter_search") != "forbidden":
        raise RegimeSelectionPolicyError(
            "regime_selection_config_invalid", "The source diagnostic must be frozen research"
        )
    start = _day(config.get("tmf_overlap_start"))
    end = _day(config.get("evaluation_end"))
    windows = config.get("recent_windows")
    if not isinstance(windows, list) or len(windows) != 2:
        raise RegimeSelectionPolicyError(
            "regime_selection_config_invalid", "Exactly two diagnostic windows are required"
        )
    normalized_windows = [
        {"name": str(item["name"]), "start": _day(item["start"]), "end": _day(item["end"])}
        for item in windows
    ]
    if normalized_windows[0]["end"] >= normalized_windows[1]["start"]:
        raise RegimeSelectionPolicyError(
            "regime_selection_config_invalid", "Diagnostic windows must be ordered and disjoint"
        )

    tx_labels = build_regime_observations(tx_series, spec)
    tmf_labels = build_regime_observations(tmf_series, spec)
    tx_by_date = {item["date"]: item for item in tx_labels}
    tmf_by_date = {item["date"]: item for item in tmf_labels}
    ordered_tmf = sorted(tmf_series, key=lambda item: str(item.get("date")))
    rows: list[dict[str, Any]] = []
    for index in range(1, len(ordered_tmf)):
        signal = ordered_tmf[index - 1]
        outcome = ordered_tmf[index]
        signal_day, outcome_day = _day(signal.get("date")), _day(outcome.get("date"))
        if outcome_day < start or outcome_day > end or (outcome_day - signal_day).days > 4:
            continue
        tx = tx_by_date.get(str(signal["date"]))
        tmf = tmf_by_date.get(str(signal["date"]))
        opening = _finite_positive(outcome.get("open"))
        high = _finite_positive(outcome.get("high"))
        low = _finite_positive(outcome.get("low"))
        close = _finite_positive(outcome.get("close"))
        if tx is None or tmf is None or None in (opening, high, low, close) or high < low:
            continue
        intraday_range = float(high) - float(low)
        if intraday_range <= 0:
            continue
        rows.append(
            {
                "signal_date": str(signal["date"]),
                "outcome_date": str(outcome["date"]),
                "tx": tx,
                "tmf": tmf,
                "direction": tx["direction"],
                "volatility": tx["volatility"],
                "next_day_return": float(close) / float(opening) - 1,
                "normalized_range": intraday_range / float(opening),
                "directional_efficiency": abs(float(close) - float(opening)) / intraday_range,
            }
        )

    both = [item for item in rows if item["tx"]["determinate"] and item["tmf"]["determinate"]]
    tmf_uncertain_tx_ready = [
        item for item in rows if item["tx"]["determinate"] and not item["tmf"]["determinate"]
    ]
    coverage = {
        "paired_next_day_outcomes": len(rows),
        "tx_determinate": sum(item["tx"]["determinate"] for item in rows),
        "tmf_determinate": sum(item["tmf"]["determinate"] for item in rows),
        "both_sources_determinate": len(both),
        "tmf_uncertain_tx_determinate": len(tmf_uncertain_tx_ready),
    }
    agreement = {
        "direction": (
            sum(item["tx"]["direction"] == item["tmf"]["direction"] for item in both) / len(both)
            if both
            else None
        ),
        "full_key": (
            sum(
                item["tx"]["direction"] == item["tmf"]["direction"]
                and item["tx"]["volatility"] == item["tmf"]["volatility"]
                for item in both
            )
            / len(both)
            if both
            else None
        ),
    }
    tx_ready_rows = [item for item in rows if item["tx"]["determinate"]]
    overall = _effects(tx_ready_rows)
    by_window = {
        window["name"]: _effects(
            [item for item in tx_ready_rows if window["start"] <= _day(item["outcome_date"]) <= window["end"]]
        )
        for window in normalized_windows
    }

    coverage_passed = (
        coverage["paired_next_day_outcomes"] >= int(config["minimum_paired_next_day_outcomes"])
        and coverage["both_sources_determinate"] >= int(config["minimum_both_sources_determinate"])
        and coverage["tmf_uncertain_tx_determinate"]
        >= int(config["minimum_tmf_uncertain_tx_determinate_reduction"])
    )
    equivalence_passed = (
        agreement["direction"] is not None
        and agreement["direction"] >= float(config["minimum_direction_agreement_when_both_determinate"])
        and agreement["full_key"] is not None
        and agreement["full_key"] >= float(config["minimum_full_key_agreement_when_both_determinate"])
    )
    direction_effect = overall["bull_minus_bear_median_next_day_return"]
    range_effect = overall["high_divided_by_low_median_normalized_range"]
    efficiency_effect = overall["directional_minus_sideway_median_efficiency"]
    direction_passed = direction_effect is not None and direction_effect >= float(
        config["bull_minus_bear_median_next_day_return"]
    )
    range_passed = range_effect is not None and range_effect >= float(
        config["high_divided_by_low_median_normalized_range"]
    )
    efficiency_passed = efficiency_effect is not None and efficiency_effect >= float(
        config["directional_minus_sideway_median_efficiency"]
    )
    if config.get("effect_direction_must_repeat_each_window") is True:
        direction_passed = direction_passed and all(
            value["bull_minus_bear_median_next_day_return"] is not None
            and value["bull_minus_bear_median_next_day_return"] > 0
            for value in by_window.values()
        )
        range_passed = range_passed and all(
            value["high_divided_by_low_median_normalized_range"] is not None
            and value["high_divided_by_low_median_normalized_range"] > 1
            for value in by_window.values()
        )
        efficiency_passed = efficiency_passed and all(
            value["directional_minus_sideway_median_efficiency"] is not None
            and value["directional_minus_sideway_median_efficiency"] > 0
            for value in by_window.values()
        )
    hard_label_utility_passed = direction_passed and range_passed and efficiency_passed
    if not coverage_passed or not equivalence_passed:
        decision = "tx_derived_source_rejected"
    elif hard_label_utility_passed:
        decision = "tx_derived_source_and_hard_labels_supported"
    else:
        decision = "tx_derived_source_supported_hard_label_utility_rejected"
    return {
        "decision": decision,
        "coverage": coverage,
        "agreement_when_both_determinate": agreement,
        "dynamics": {
            "tx_derived": _dynamics([item["tx"] for item in rows]),
            "tmf_native": _dynamics([item["tmf"] for item in rows]),
        },
        "outcomes": {"overall": overall, "by_window": by_window},
        "gates": {
            "coverage_passed": coverage_passed,
            "source_equivalence_passed": equivalence_passed,
            "direction_label_utility_passed": direction_passed,
            "volatility_label_utility_passed": range_passed,
            "sideway_label_utility_passed": efficiency_passed,
            "hard_label_utility_passed": hard_label_utility_passed,
        },
        "strategy_performance_metrics_calculated": False,
        "strategy_signal_generated": False,
        "authority_effect": "none",
    }
