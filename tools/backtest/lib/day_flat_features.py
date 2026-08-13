"""Pure, trailing-only feature calculations for day-flat research engines."""

from __future__ import annotations

import math
import statistics
from typing import Any


SIGNAL_FAMILIES = {
    "prior_return",
    "close_location",
    "volume_confirmed_return",
    "directional_range_expansion",
}
SIGNAL_DIRECTIONS = {"continuation", "reversal"}


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def position_for_signal(signed_feature: float, direction: str) -> int:
    """Map a non-zero signed feature to a fixed continuation/reversal position."""
    if direction not in SIGNAL_DIRECTIONS:
        raise ValueError(f"unsupported signal direction: {direction}")
    if signed_feature == 0:
        return 0
    sign = 1 if signed_feature > 0 else -1
    return sign if direction == "continuation" else -sign


def build_feature_observations(
    curve_series: list[dict[str, Any]],
    *,
    signal_family: str,
    reference_observations: int,
    minimum_reference_observations: int,
    entry_percentile: float,
    volume_lookback: int,
    minimum_volume_ratio: float,
    minimum_expiry_days: int,
) -> list[dict[str, Any]]:
    """Build one record per completed day; every boundary excludes that record."""
    if signal_family not in SIGNAL_FAMILIES:
        raise ValueError(f"unsupported signal family: {signal_family}")

    strength_history: list[float] = []
    volume_history: list[float] = []
    records: list[dict[str, Any]] = []
    for observation in curve_series:
        contract = str(observation.get("near_contract") or "")
        open_price = observation.get("open_by_contract", {}).get(contract)
        high_price = observation.get("high_by_contract", {}).get(contract)
        low_price = observation.get("low_by_contract", {}).get(contract)
        close_price = observation.get("close_by_contract", {}).get(contract)
        volume = observation.get("near_volume")
        ohlcv_complete = all(
            value is not None
            for value in (open_price, high_price, low_price, close_price, volume)
        )

        intraday_return = None
        close_location = None
        day_range_fraction = None
        if ohlcv_complete:
            intraday_return = float(close_price) / float(open_price) - 1
            day_range = float(high_price) - float(low_price)
            if day_range > 0:
                close_location = (
                    2 * (float(close_price) - float(low_price)) / day_range - 1
                )
                day_range_fraction = day_range / float(open_price)

        if signal_family == "close_location":
            signed_feature = close_location
        elif signal_family == "directional_range_expansion":
            signed_feature = (
                close_location * day_range_fraction
                if close_location is not None and day_range_fraction is not None
                else None
            )
        else:
            signed_feature = intraday_return
        strength = (
            abs(float(signed_feature)) if signed_feature is not None else None
        )
        reference = strength_history[-reference_observations:]
        boundary = (
            _percentile(reference, entry_percentile)
            if len(reference) >= minimum_reference_observations
            else None
        )
        prior_volumes = volume_history[-volume_lookback:]
        prior_mean_volume = (
            statistics.mean(prior_volumes)
            if len(prior_volumes) >= volume_lookback
            else None
        )
        volume_ratio = (
            float(volume) / prior_mean_volume
            if volume is not None and prior_mean_volume not in (None, 0)
            else None
        )
        volume_filter_passed = bool(
            signal_family != "volume_confirmed_return"
            or (
                volume_ratio is not None
                and volume_ratio >= minimum_volume_ratio
            )
        )
        signal_contract_eligible = bool(
            contract
            and observation.get("complete")
            and (
                observation.get("near_open_interest") is not None
                or observation.get("operational_contract_identity_verified") is True
            )
            and observation.get("verified_last_trading_day") is not None
            and observation.get("trading_days_to_last_trading_day") is not None
            and int(observation["trading_days_to_last_trading_day"])
            > minimum_expiry_days
        )
        current_reference_eligible = bool(
            signal_contract_eligible
            and ohlcv_complete
            and signed_feature is not None
            and strength is not None
        )
        records.append(
            {
                "date": observation["date"],
                "near_contract": contract or None,
                "open": open_price,
                "high": high_price,
                "low": low_price,
                "close": close_price,
                "volume": volume,
                "intraday_return": intraday_return,
                "close_location": close_location,
                "day_range_fraction": day_range_fraction,
                "signed_feature": signed_feature,
                "feature_strength": strength,
                "reference_count": len(reference),
                "entry_boundary": boundary,
                "prior_volume_reference_count": len(prior_volumes),
                "prior_mean_volume": prior_mean_volume,
                "volume_ratio": volume_ratio,
                "volume_filter_passed": volume_filter_passed,
                "ohlcv_complete": ohlcv_complete,
                "signal_contract_eligible": signal_contract_eligible,
                "reference_ready": boundary is not None,
                "current_reference_eligible": current_reference_eligible,
            }
        )
        if current_reference_eligible:
            strength_history.append(float(strength))
            volume_history.append(float(volume))
    return records
