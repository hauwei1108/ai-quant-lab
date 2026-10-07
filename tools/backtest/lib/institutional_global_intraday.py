"""Pure foreign-positioning and global-context TX day-session research engine."""

from __future__ import annotations

import math
import statistics
from bisect import bisect_left
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from tools.backtest.lib.global_risk_intraday import build_us_risk_features


MECHANISMS = {
    "foreign_plus_either_confirmation",
    "foreign_us_agreement_only",
    "foreign_options_agreement_only",
    "foreign_overrides_us_with_options_confirmation",
    "foreign_transaction_flow_agreement",
    "foreign_position_unwind_with_options_flow",
    "foreign_flow_position_disagreement",
}
RESEARCH_ONLY_MECHANISMS = {
    "foreign_transaction_flow_agreement",
    "foreign_position_unwind_with_options_flow",
    "foreign_flow_position_disagreement",
}
FLOW_THRESHOLD_MECHANISMS = {
    "foreign_transaction_flow_agreement",
    "foreign_flow_position_disagreement",
}


class InstitutionalGlobalIntradayError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise InstitutionalGlobalIntradayError(
            "institutional_date_invalid",
            "Institutional research input contains an invalid date",
        ) from exc


def _sign(value: float) -> int:
    return 1 if value > 0 else -1 if value < 0 else 0


def _percentile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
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


def _contract_is_expiry_unsafe(contract: str, execution_day: date) -> bool:
    if len(contract) != 6 or not contract.isdigit():
        return True
    year = int(contract[:4])
    month = int(contract[4:])
    if not 1 <= month <= 12:
        return True
    first = date(year, month, 1)
    third_wednesday = date(year, month, 1 + (2 - first.weekday()) % 7 + 14)
    return execution_day >= third_wednesday


def _next_contract_month(year: int, month: int) -> str:
    if month == 12:
        return f"{year + 1:04d}01"
    return f"{year:04d}{month + 1:02d}"


def _continuous_r1_delivery_month(
    execution_day: date,
    trading_days: set[date],
) -> str | None:
    """Resolve R1 only where Shioaji's settlement-day roll is unambiguous."""

    first = execution_day.replace(day=1)
    nominal = first.replace(day=1 + (2 - first.weekday()) % 7 + 14)
    if execution_day < nominal:
        return f"{execution_day.year:04d}{execution_day.month:02d}"
    if execution_day > nominal + timedelta(days=7):
        return _next_contract_month(execution_day.year, execution_day.month)
    adjusted = next(
        (
            item
            for item in sorted(trading_days)
            if nominal <= item <= nominal + timedelta(days=7)
        ),
        None,
    )
    if adjusted is None or execution_day == adjusted:
        return None
    if execution_day < adjusted:
        return f"{execution_day.year:04d}{execution_day.month:02d}"
    return _next_contract_month(execution_day.year, execution_day.month)


def build_selected_contract_opening_gap_history(
    day_rows: list[dict[str, Any]],
    night_rows: list[dict[str, Any]],
    *,
    maximum_calendar_gap_days: int,
    opening_observations: dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    """Build prior-only TX opening gaps along the contract selected by completed nights."""

    day_by_identity = {
        (str(row.get("date", "")), str(row.get("contract", ""))): row
        for row in day_rows
    }
    contract_history: dict[str, list[dict[str, Any]]] = {}
    for row in sorted(day_rows, key=lambda item: str(item.get("date", ""))):
        contract_history.setdefault(str(row.get("contract", "")), []).append(row)
    nights = sorted(night_rows, key=lambda item: str(item.get("date", "")))
    night_days = [_day(item.get("date")) for item in nights]
    observations: list[dict[str, Any]] = []
    for day_text in sorted({str(row.get("date", "")) for row in day_rows}):
        execution_day = _day(day_text)
        night_index = bisect_left(night_days, execution_day) - 1
        if night_index < 0:
            continue
        night = nights[night_index]
        if (execution_day - _day(night["date"])).days > maximum_calendar_gap_days:
            continue
        contract = str(night.get("contract", ""))
        if _contract_is_expiry_unsafe(contract, execution_day):
            continue
        row = day_by_identity.get((day_text, contract))
        histories = [
            item
            for item in contract_history.get(contract, [])
            if _day(item.get("date")) < execution_day
        ]
        if row is None or not histories:
            continue
        try:
            prior_close = float(histories[-1]["close"])
            current_open = float(
                opening_observations[day_text]
                if opening_observations is not None
                else row["open"]
            )
        except (KeyError, TypeError, ValueError):
            continue
        if prior_close <= 0 or current_open <= 0:
            continue
        observations.append(
            {
                "date": day_text,
                "day": execution_day,
                "contract": contract,
                "absolute_gap": abs(current_open / prior_close - 1),
            }
        )
    return observations


def _completed_0846_observations(
    minute_days: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Validate the immutable minute-loader seam and expose completed 08:46 bars."""

    taipei = ZoneInfo("Asia/Taipei")
    observations: dict[str, dict[str, Any]] = {}
    for minute_day in minute_days:
        day_text = str(minute_day.get("date", ""))
        bars = minute_day.get("bars")
        contract = str(minute_day.get("contract", ""))
        try:
            trading_day = _day(day_text)
        except InstitutionalGlobalIntradayError:
            raise
        if contract != "TMFR1" or not isinstance(bars, list) or len(bars) != 300:
            raise InstitutionalGlobalIntradayError(
                "institutional_minute_market_invalid",
                "Runtime-parity replay requires one complete TMFR1 day-session minute series",
            )
        expected_start = datetime.combine(
            trading_day,
            datetime.min.time(),
            tzinfo=taipei,
        ).replace(hour=8, minute=46)
        for index, bar in enumerate(bars):
            if not isinstance(bar, dict) or bar.get("timestamp") != (
                expected_start + timedelta(minutes=index)
            ).isoformat():
                raise InstitutionalGlobalIntradayError(
                    "institutional_minute_market_invalid",
                    "Runtime-parity replay minute timestamps are incomplete or ambiguous",
                )
            try:
                values = [float(bar[field]) for field in ("open", "high", "low", "close")]
            except (KeyError, TypeError, ValueError) as exc:
                raise InstitutionalGlobalIntradayError(
                    "institutional_minute_market_invalid",
                    "Runtime-parity replay minute OHLC is invalid",
                ) from exc
            open_price, high_price, low_price, close_price = values
            if (
                min(values) <= 0
                or high_price < max(open_price, close_price)
                or low_price > min(open_price, close_price)
                or high_price < low_price
            ):
                raise InstitutionalGlobalIntradayError(
                    "institutional_minute_market_invalid",
                    "Runtime-parity replay minute OHLC violates price integrity",
                )
        if day_text in observations:
            raise InstitutionalGlobalIntradayError(
                "institutional_minute_market_invalid",
                "Runtime-parity replay contains duplicate minute days",
            )
        observations[day_text] = {
            "contract": contract,
            "observed_at": bars[0]["timestamp"],
            "open": float(bars[0]["open"]),
            "close": float(bars[0]["close"]),
            "bars_after_entry": bars[1:],
            "day_close": float(bars[-1]["close"]),
        }
    return observations


def _validate(config: dict[str, Any], hypothesis: dict[str, Any]) -> dict[str, Any]:
    parameters = hypothesis.get("parameters")
    if not isinstance(parameters, dict):
        raise InstitutionalGlobalIntradayError(
            "institutional_parameters_invalid",
            "Institutional research parameters are missing",
        )
    try:
        values = {
            "mechanism": str(parameters["mechanism"]),
            "minimum_prior_position_observations": int(parameters["minimum_prior_position_observations"]),
            "position_lookback_observations": int(parameters["position_lookback_observations"]),
            "position_strength_percentile": float(parameters["position_strength_percentile"]),
            "minimum_prior_us_observations": int(parameters["minimum_prior_us_observations"]),
            "strong_move_lookback_observations": int(parameters["strong_move_lookback_observations"]),
            "strong_move_percentile": float(parameters["strong_move_percentile"]),
            "minimum_prior_gap_observations": int(parameters["minimum_prior_gap_observations"]),
            "gap_lookback_observations": int(parameters["gap_lookback_observations"]),
            "maximum_directional_gap_percentile": float(parameters["maximum_directional_gap_percentile"]),
            "stop_range_lookback_days": int(parameters["stop_range_lookback_days"]),
            "stop_range_multiple": float(parameters["stop_range_multiple"]),
            "maximum_calendar_gap_days": int(parameters["maximum_calendar_gap_days"]),
            "cost_points_per_side": float(config["cost_points_per_side"]),
            "annualization_periods": int(config["annualization_periods"]),
            "point_value_twd": float(config["point_value_twd"]),
            "evaluation_start_date": _day(config["evaluation_start_date"]),
            "evaluation_end_date": _day(config["evaluation_end_date"]),
        }
    except (KeyError, TypeError, ValueError) as exc:
        raise InstitutionalGlobalIntradayError(
            "institutional_parameters_invalid",
            "Institutional research parameters are incomplete",
        ) from exc
    flow_values: dict[str, Any] = {}
    if values["mechanism"] in FLOW_THRESHOLD_MECHANISMS:
        try:
            flow_values = {
                "minimum_prior_flow_observations": int(
                    parameters["minimum_prior_flow_observations"]
                ),
                "flow_lookback_observations": int(
                    parameters["flow_lookback_observations"]
                ),
                "flow_strength_percentile": float(
                    parameters["flow_strength_percentile"]
                ),
            }
        except (KeyError, TypeError, ValueError) as exc:
            raise InstitutionalGlobalIntradayError(
                "institutional_parameters_invalid",
                "Institutional transaction-flow parameters are incomplete",
            ) from exc
    if (
        values["mechanism"] not in MECHANISMS
        or values["minimum_prior_position_observations"] < 2
        or values["position_lookback_observations"] < values["minimum_prior_position_observations"]
        or not 0 < values["position_strength_percentile"] < 1
        or values["minimum_prior_us_observations"] < 2
        or values["strong_move_lookback_observations"] < values["minimum_prior_us_observations"]
        or not 0 < values["strong_move_percentile"] < 1
        or values["minimum_prior_gap_observations"] < 2
        or values["gap_lookback_observations"] < values["minimum_prior_gap_observations"]
        or not 0 < values["maximum_directional_gap_percentile"] < 1
        or values["stop_range_lookback_days"] < 2
        or values["stop_range_multiple"] <= 0
        or values["maximum_calendar_gap_days"] < 1
        or values["cost_points_per_side"] < 0
        or values["annualization_periods"] <= 0
        or values["point_value_twd"] <= 0
        or values["evaluation_end_date"] < values["evaluation_start_date"]
        or (
            values["mechanism"] not in RESEARCH_ONLY_MECHANISMS
            and parameters.get("require_futures_position_and_change_agreement") is not True
        )
        or (
            values["mechanism"] in FLOW_THRESHOLD_MECHANISMS
            and (
                flow_values["minimum_prior_flow_observations"] < 2
                or flow_values["flow_lookback_observations"]
                < flow_values["minimum_prior_flow_observations"]
                or not 0 < flow_values["flow_strength_percentile"] < 1
            )
        )
        or (
            values["mechanism"] in RESEARCH_ONLY_MECHANISMS
            and parameters.get("require_futures_and_options_flow_agreement")
            is not True
        )
        or (
            "regime_gate_enabled" in parameters
            and not isinstance(parameters.get("regime_gate_enabled"), bool)
        )
        or parameters.get("end_of_day_flat") is not True
        or parameters.get("maximum_round_trips_per_day") != 1
    ):
        raise InstitutionalGlobalIntradayError(
            "institutional_parameters_invalid",
            "Institutional research parameters violate the frozen safety contract",
        )
    return {**parameters, **values, **flow_values}


def _position_features(
    rows: list[dict[str, Any]],
    parameters: dict[str, Any],
) -> list[dict[str, Any]]:
    grouped: dict[str, dict[tuple[str, Any], dict[str, Any]]] = {}
    for row in rows:
        if row.get("investor") != "foreign" or row.get("observation_status") != "complete":
            continue
        grouped.setdefault(str(row.get("date", "")), {})[
            (str(row.get("market", "")), row.get("option_type"))
        ] = row
    observations: list[dict[str, Any]] = []
    previous_futures_net: float | None = None
    for day_text in sorted(grouped):
        identity = grouped[day_text]
        futures = identity.get(("futures", None))
        call = identity.get(("options", "call"))
        put = identity.get(("options", "put"))
        if futures is None or call is None or put is None:
            continue
        try:
            futures_net = float(futures["long_open_interest"]) - float(futures["short_open_interest"])
            call_net = float(call["long_open_interest"]) - float(call["short_open_interest"])
            put_bullish_net = float(put["short_open_interest"]) - float(put["long_open_interest"])
            futures_flow = float(futures["long_deal_volume"]) - float(
                futures["short_deal_volume"]
            )
            call_flow = float(call["long_deal_volume"]) - float(
                call["short_deal_volume"]
            )
            put_bullish_flow = float(put["short_deal_volume"]) - float(
                put["long_deal_volume"]
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise InstitutionalGlobalIntradayError(
                "institutional_market_invalid",
                "Institutional positioning contains invalid values",
            ) from exc
        futures_change = (
            futures_net - previous_futures_net
            if previous_futures_net is not None
            else None
        )
        prior_positions = [
            abs(item["futures_net_open_interest"])
            for item in observations[-parameters["position_lookback_observations"] :]
        ]
        prior_changes = [
            abs(item["futures_net_open_interest_change"])
            for item in observations[-parameters["position_lookback_observations"] :]
            if item["futures_net_open_interest_change"] is not None
        ]
        position_threshold = (
            _percentile(prior_positions, parameters["position_strength_percentile"])
            if len(prior_positions) >= parameters["minimum_prior_position_observations"]
            else None
        )
        change_threshold = (
            _percentile(prior_changes, parameters["position_strength_percentile"])
            if len(prior_changes) >= parameters["minimum_prior_position_observations"]
            else None
        )
        position_direction = _sign(futures_net)
        change_direction = _sign(futures_change or 0)
        options_direction = _sign(call_net + put_bullish_net)
        prior_flows = [
            abs(item["futures_net_deal_volume"])
            for item in observations[-parameters.get("flow_lookback_observations", 0) :]
        ]
        flow_threshold = (
            _percentile(prior_flows, parameters["flow_strength_percentile"])
            if len(prior_flows)
            >= parameters.get("minimum_prior_flow_observations", math.inf)
            else None
        )
        futures_flow_direction = _sign(futures_flow)
        options_flow_direction = _sign(call_flow + put_bullish_flow)
        observations.append(
            {
                "date": day_text,
                "day": _day(day_text),
                "futures_net_open_interest": futures_net,
                "futures_net_open_interest_change": futures_change,
                "futures_position_threshold": position_threshold,
                "futures_change_threshold": change_threshold,
                "futures_direction": position_direction,
                "futures_change_direction": change_direction,
                "foreign_options_direction": options_direction,
                "futures_net_deal_volume": futures_flow,
                "futures_flow_threshold": flow_threshold,
                "futures_flow_direction": futures_flow_direction,
                "foreign_options_flow_direction": options_flow_direction,
                "flow_qualified": bool(
                    flow_threshold is not None
                    and futures_flow_direction != 0
                    and abs(futures_flow) >= flow_threshold
                ),
                "position_large": bool(
                    position_threshold is not None
                    and abs(futures_net) >= position_threshold
                ),
                "change_large": bool(
                    futures_change is not None
                    and change_threshold is not None
                    and abs(futures_change) >= change_threshold
                ),
                "position_unwind_qualified": bool(
                    futures_change is not None
                    and position_threshold is not None
                    and change_threshold is not None
                    and position_direction != 0
                    and change_direction == -position_direction
                    and abs(futures_net) >= position_threshold
                    and abs(futures_change) >= change_threshold
                ),
                "qualified": bool(
                    futures_change is not None
                    and position_threshold is not None
                    and change_threshold is not None
                    and position_direction != 0
                    and position_direction == change_direction
                    and abs(futures_net) >= position_threshold
                    and abs(futures_change) >= change_threshold
                ),
            }
        )
        previous_futures_net = futures_net
    return observations


def _mechanism_position(
    mechanism: str,
    foreign: dict[str, Any],
    us: dict[str, Any] | None,
) -> int:
    if mechanism == "foreign_flow_position_disagreement":
        direction = int(foreign["futures_flow_direction"])
        return (
            direction
            if foreign["flow_qualified"]
            and foreign["position_large"]
            and direction == -int(foreign["futures_direction"])
            and int(foreign["foreign_options_flow_direction"]) == direction
            else 0
        )
    if mechanism == "foreign_position_unwind_with_options_flow":
        direction = int(foreign["futures_change_direction"])
        return (
            direction
            if foreign["position_unwind_qualified"]
            and int(foreign["foreign_options_flow_direction"]) == direction
            else 0
        )
    if mechanism == "foreign_transaction_flow_agreement":
        direction = int(foreign["futures_flow_direction"])
        return (
            direction
            if foreign["flow_qualified"]
            and int(foreign["foreign_options_flow_direction"]) == direction
            else 0
        )
    if not foreign["qualified"]:
        return 0
    direction = int(foreign["futures_direction"])
    options_agree = int(foreign["foreign_options_direction"]) == direction
    us_agrees = bool(us and us["qualified"] and int(us["direction"]) == direction)
    us_opposes = bool(us and us["qualified"] and int(us["direction"]) == -direction)
    if mechanism == "foreign_plus_either_confirmation":
        return direction if us_agrees or options_agree else 0
    if mechanism == "foreign_us_agreement_only":
        return direction if us_agrees else 0
    if mechanism == "foreign_options_agreement_only":
        return direction if options_agree else 0
    return direction if us_opposes and options_agree else 0


def _regime_allowed_positions(
    regime_tag: dict[str, Any] | None,
    eligibility: dict[str, Any],
) -> set[str]:
    if (
        regime_tag is None
        or regime_tag.get("direction") == "uncertain"
        or regime_tag.get("volatility") == "uncertain"
    ):
        return set()
    for rule in eligibility.get("applicable", []):
        allowed_positions = rule.get("allowed_positions")
        if (
            regime_tag.get("direction") == rule.get("direction")
            and regime_tag.get("volatility") in rule.get("volatility", [])
            and isinstance(allowed_positions, list)
        ):
            return {
                str(item)
                for item in allowed_positions
                if str(item) in {"long", "short"}
            }
    return set()


def evaluate_institutional_signal(
    day_rows: list[dict[str, Any]],
    night_rows: list[dict[str, Any]],
    institutional_rows: list[dict[str, Any]],
    us_rows: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
    as_of: str | date,
) -> dict[str, Any]:
    """Build a pre-open direction and a runtime-owned opening-gap guard."""

    parameters = _validate(config, hypothesis)
    if parameters.get("regime_gate_enabled") is True:
        raise InstitutionalGlobalIntradayError(
            "institutional_signal_regime_gate_unsupported",
            "Regime-gated foreign positioning remains research-only",
        )
    if parameters["mechanism"] in RESEARCH_ONLY_MECHANISMS:
        raise InstitutionalGlobalIntradayError(
            "institutional_signal_mechanism_unsupported",
            "Transaction-flow mechanisms are research-only and have no Signal Runtime",
        )
    execution_day = _day(as_of)
    foreign_features = _position_features(institutional_rows, parameters)
    foreign = next(
        (item for item in reversed(foreign_features) if item["day"] < execution_day),
        None,
    )
    nights = sorted(
        (item for item in night_rows if _day(item.get("date")) < execution_day),
        key=lambda item: str(item.get("date", "")),
    )
    night = nights[-1] if nights else None
    context_fresh = bool(
        foreign is not None
        and night is not None
        and (execution_day - foreign["day"]).days
        <= parameters["maximum_calendar_gap_days"]
        and (execution_day - _day(night.get("date"))).days
        <= parameters["maximum_calendar_gap_days"]
    )
    if not context_fresh:
        return _cash_signal(execution_day, "positioning_or_night_context_stale")

    us_features = build_us_risk_features(us_rows, parameters) if us_rows else []
    us = next(
        (item for item in reversed(us_features) if item["day"] < execution_day),
        None,
    )
    us_fresh = bool(
        us is not None
        and (execution_day - us["day"]).days
        <= parameters["maximum_calendar_gap_days"]
    )
    mechanism = parameters["mechanism"]
    if mechanism != "foreign_options_agreement_only" and not us_fresh:
        return _cash_signal(execution_day, "us_context_stale")

    contract = str(night.get("contract", ""))
    if _contract_is_expiry_unsafe(contract, execution_day):
        return _cash_signal(execution_day, "execution_contract_unsafe")
    position = _mechanism_position(mechanism, foreign, us if us_fresh else None)
    if position == 0:
        signal = _cash_signal(execution_day, "foreign_signal_not_confirmed")
        signal["institutional_date"] = foreign["date"]
        signal["night_context_date"] = str(night.get("date"))
        signal["foreign_position_diagnostics"] = {
            key: foreign[key] for key in (
                "futures_net_open_interest", "futures_net_open_interest_change",
                "futures_position_threshold", "futures_change_threshold",
                "futures_direction", "futures_change_direction", "foreign_options_direction",
                "position_large", "change_large", "qualified",
            )
        }
        return signal

    histories = sorted(
        (
            item
            for item in day_rows
            if str(item.get("contract", "")) == contract
            and _day(item.get("date")) < execution_day
        ),
        key=lambda item: str(item.get("date", "")),
    )
    if not histories:
        return _cash_signal(execution_day, "selected_contract_history_missing")
    try:
        prior_close = float(histories[-1]["close"])
    except (KeyError, TypeError, ValueError):
        return _cash_signal(execution_day, "selected_contract_history_missing")
    if prior_close <= 0:
        return _cash_signal(execution_day, "selected_contract_history_missing")

    opening_gap_history = build_selected_contract_opening_gap_history(
        day_rows,
        night_rows,
        maximum_calendar_gap_days=parameters["maximum_calendar_gap_days"],
    )
    prior_gaps = [
        item["absolute_gap"]
        for item in opening_gap_history
        if item["day"] < execution_day
    ][-parameters["gap_lookback_observations"] :]
    if len(prior_gaps) < parameters["minimum_prior_gap_observations"]:
        return _cash_signal(execution_day, "opening_gap_history_missing")
    gap_threshold = _percentile(
        prior_gaps,
        parameters["maximum_directional_gap_percentile"],
    )

    prior_ranges = []
    for item in histories[-parameters["stop_range_lookback_days"] :]:
        try:
            high, low = float(item["high"]), float(item["low"])
        except (KeyError, TypeError, ValueError):
            continue
        if high >= low > 0:
            prior_ranges.append(high - low)
    if len(prior_ranges) < parameters["stop_range_lookback_days"]:
        return _cash_signal(execution_day, "stop_history_missing")

    return {
        "as_of": execution_day.isoformat(),
        "raw_signal": "long" if position > 0 else "short",
        "effective_session": "day",
        "decision_reason": "foreign_position_and_options_confirmed",
        "institutional_date": foreign["date"],
        "night_context_date": str(night.get("date")),
        "selected_contract": contract,
        "opening_gap_guard": {
            "execution_date": execution_day.isoformat(),
            "contract": contract,
            "prior_close": prior_close,
            "maximum_directional_gap_return": gap_threshold,
        },
        "protective_stop_distance_points": statistics.median(prior_ranges)
        * parameters["stop_range_multiple"],
        "maximum_round_trips_per_day": 1,
        "end_of_day_flat": True,
        "uses_execution_day_close": False,
    }


def build_institutional_coverage_signals(
    day_rows: list[dict[str, Any]],
    night_rows: list[dict[str, Any]],
    institutional_rows: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
    execution_days: list[date],
) -> dict[str, dict[str, Any]]:
    """Build the unchanged parent signal once for a bounded Coverage date set."""

    parameters = _validate(config, hypothesis)
    if parameters["mechanism"] != "foreign_options_agreement_only":
        raise InstitutionalGlobalIntradayError(
            "institutional_coverage_mechanism_unsupported",
            "Multi-day Coverage only supports the frozen options-agreement parent signal",
        )
    foreign_features = _position_features(institutional_rows, parameters)
    foreign_days = [item["day"] for item in foreign_features]
    nights = sorted(night_rows, key=lambda item: str(item.get("date", "")))
    night_days = [_day(item.get("date")) for item in nights]
    opening_gap_history = build_selected_contract_opening_gap_history(
        day_rows,
        night_rows,
        maximum_calendar_gap_days=parameters["maximum_calendar_gap_days"],
    )
    opening_gap_days = [item["day"] for item in opening_gap_history]
    contract_history: dict[str, list[dict[str, Any]]] = {}
    for row in sorted(day_rows, key=lambda item: str(item.get("date", ""))):
        contract_history.setdefault(str(row.get("contract", "")), []).append(row)

    signals: dict[str, dict[str, Any]] = {}
    for execution_day in sorted(set(execution_days)):
        foreign_index = bisect_left(foreign_days, execution_day) - 1
        night_index = bisect_left(night_days, execution_day) - 1
        foreign = foreign_features[foreign_index] if foreign_index >= 0 else None
        night = nights[night_index] if night_index >= 0 else None
        if (
            foreign is None
            or night is None
            or (execution_day - foreign["day"]).days > parameters["maximum_calendar_gap_days"]
            or (execution_day - _day(night.get("date"))).days > parameters["maximum_calendar_gap_days"]
        ):
            signals[execution_day.isoformat()] = _cash_signal(
                execution_day, "positioning_or_night_context_stale"
            )
            continue
        contract = str(night.get("contract", ""))
        if _contract_is_expiry_unsafe(contract, execution_day):
            signals[execution_day.isoformat()] = _cash_signal(
                execution_day, "execution_contract_unsafe"
            )
            continue
        position = _mechanism_position(parameters["mechanism"], foreign, None)
        if position == 0:
            signals[execution_day.isoformat()] = _cash_signal(
                execution_day, "foreign_signal_not_confirmed"
            )
            continue
        histories = [
            item
            for item in contract_history.get(contract, [])
            if _day(item.get("date")) < execution_day
        ]
        if not histories:
            signals[execution_day.isoformat()] = _cash_signal(
                execution_day, "selected_contract_history_missing"
            )
            continue
        try:
            prior_close = float(histories[-1]["close"])
        except (KeyError, TypeError, ValueError):
            prior_close = 0
        prior_gap_index = bisect_left(opening_gap_days, execution_day)
        prior_gaps = [
            item["absolute_gap"]
            for item in opening_gap_history[
                max(0, prior_gap_index - parameters["gap_lookback_observations"]):prior_gap_index
            ]
        ]
        prior_ranges = []
        for item in histories[-parameters["stop_range_lookback_days"] :]:
            try:
                high, low = float(item["high"]), float(item["low"])
            except (KeyError, TypeError, ValueError):
                continue
            if high >= low > 0:
                prior_ranges.append(high - low)
        if prior_close <= 0 or len(prior_gaps) < parameters["minimum_prior_gap_observations"]:
            signals[execution_day.isoformat()] = _cash_signal(
                execution_day, "opening_gap_history_missing"
            )
            continue
        if len(prior_ranges) < parameters["stop_range_lookback_days"]:
            signals[execution_day.isoformat()] = _cash_signal(
                execution_day, "stop_history_missing"
            )
            continue
        signals[execution_day.isoformat()] = {
            "as_of": execution_day.isoformat(),
            "raw_signal": "long" if position > 0 else "short",
            "effective_session": "day",
            "decision_reason": "foreign_position_and_options_confirmed",
            "institutional_date": foreign["date"],
            "night_context_date": str(night.get("date")),
            "selected_contract": contract,
            "opening_gap_guard": {
                "execution_date": execution_day.isoformat(),
                "contract": contract,
                "prior_close": prior_close,
                "maximum_directional_gap_return": _percentile(
                    prior_gaps,
                    parameters["maximum_directional_gap_percentile"],
                ),
            },
            "protective_stop_distance_points": statistics.median(prior_ranges)
            * parameters["stop_range_multiple"],
            "maximum_round_trips_per_day": 1,
            "end_of_day_flat": True,
            "uses_execution_day_close": False,
        }
    return signals


def _cash_signal(execution_day: date, reason: str) -> dict[str, Any]:
    return {
        "as_of": execution_day.isoformat(),
        "raw_signal": "flat",
        "effective_session": "day",
        "decision_reason": reason,
        "selected_contract": None,
        "opening_gap_guard": None,
        "protective_stop_distance_points": None,
        "maximum_round_trips_per_day": 1,
        "end_of_day_flat": True,
        "uses_execution_day_close": False,
    }


def evaluate_institutional_global_intraday(
    day_rows: list[dict[str, Any]],
    night_rows: list[dict[str, Any]],
    institutional_rows: list[dict[str, Any]],
    us_rows: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
    *,
    minute_days: list[dict[str, Any]] | None,
    regime_tags: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Evaluate one frozen foreign-positioning rule with bounded TX day exposure."""

    parameters = _validate(config, hypothesis)
    regime_gate_enabled = parameters.get("regime_gate_enabled") is True
    regime_eligibility = hypothesis.get("regime_eligibility")
    if regime_gate_enabled and (
        regime_tags is None
        or not isinstance(regime_eligibility, dict)
        or not isinstance(regime_eligibility.get("applicable"), list)
        or not regime_eligibility["applicable"]
        or regime_eligibility.get("no_matching_regime_result") != "cash"
    ):
        raise InstitutionalGlobalIntradayError(
            "institutional_regime_gate_invalid",
            "Regime-gated research requires prior-day tags and explicit cash eligibility",
        )
    foreign_features = _position_features(institutional_rows, parameters)
    foreign_days = [item["day"] for item in foreign_features]
    us_features = build_us_risk_features(us_rows, parameters)
    us_days = [item["day"] for item in us_features]
    nights = sorted(night_rows, key=lambda item: str(item.get("date", "")))
    night_days = [_day(item.get("date")) for item in nights]
    trading_days = {_day(item.get("date")) for item in day_rows}
    entry_observations = (
        _completed_0846_observations(minute_days)
        if minute_days is not None
        else None
    )
    if entry_observations is not None:
        for day_text, item in entry_observations.items():
            item["delivery_month"] = _continuous_r1_delivery_month(
                _day(day_text),
                trading_days,
            )
    contract_bound_opening_observations: dict[str, float] | None = None
    if entry_observations is not None:
        contract_bound_opening_observations = {}
        for day_text, item in entry_observations.items():
            execution_day = _day(day_text)
            night_index = bisect_left(night_days, execution_day) - 1
            selected_contract = (
                str(nights[night_index].get("contract", ""))
                if night_index >= 0
                else ""
            )
            if item["delivery_month"] == selected_contract:
                contract_bound_opening_observations[day_text] = item["open"]
    opening_gap_history = build_selected_contract_opening_gap_history(
        day_rows,
        night_rows,
        maximum_calendar_gap_days=parameters["maximum_calendar_gap_days"],
        opening_observations=contract_bound_opening_observations,
    )
    opening_gap_days = [item["day"] for item in opening_gap_history]

    day_by_date_contract: dict[tuple[str, str], dict[str, Any]] = {}
    dates: set[str] = set()
    for row in day_rows:
        day_text = str(row.get("date", ""))
        contract = str(row.get("contract", ""))
        day_by_date_contract[(day_text, contract)] = row
        dates.add(day_text)
    evaluation_dates = [
        day_text
        for day_text in sorted(dates)
        if parameters["evaluation_start_date"] <= _day(day_text) <= parameters["evaluation_end_date"]
    ]
    if not evaluation_dates:
        raise InstitutionalGlobalIntradayError(
            "institutional_evaluation_period_empty",
            "No complete TX day observations are available in the evaluation period",
        )

    ordered_regime_tags = sorted(
        regime_tags or [],
        key=lambda item: str(item.get("date", "")),
    )
    regime_days = [_day(item.get("date")) for item in ordered_regime_tags]
    regime_buckets: dict[str, dict[str, Any]] = {}
    missing_prior_regime_observations = 0

    contract_history: dict[str, list[dict[str, Any]]] = {}
    for row in sorted(day_rows, key=lambda item: str(item.get("date", ""))):
        contract_history.setdefault(str(row.get("contract", "")), []).append(row)

    returns: list[float] = []
    gross_points: list[float] = []
    net_points: list[float] = []
    period_log: list[dict[str, Any]] = []
    trade_log: list[dict[str, Any]] = []
    gap_blocks = 0
    missing_context = 0
    missing_gap_history = 0
    stale_us_observations = 0
    unsafe_expiry = 0
    stop_exits = 0
    missing_entry_observations = 0
    entry_contract_mismatches = 0
    entry_contract_identity_unknown = 0
    candidate_signals_before_regime = 0
    blocked_candidate_signals = 0
    for day_text in evaluation_dates:
        execution_day = _day(day_text)
        regime_tag: dict[str, Any] | None = None
        if regime_tags is not None:
            regime_index = bisect_left(regime_days, execution_day) - 1
            if regime_index >= 0:
                regime_tag = ordered_regime_tags[regime_index]
            else:
                missing_prior_regime_observations += 1
                regime_tag = {
                    "date": None,
                    "direction": "uncertain",
                    "volatility": "uncertain",
                }
        regime_date = str(regime_tag.get("date")) if regime_tag and regime_tag.get("date") else None
        regime_direction = str(regime_tag.get("direction")) if regime_tag else None
        regime_volatility = str(regime_tag.get("volatility")) if regime_tag else None
        foreign_index = bisect_left(foreign_days, execution_day) - 1
        us_index = bisect_left(us_days, execution_day) - 1
        night_index = bisect_left(night_days, execution_day) - 1
        foreign = foreign_features[foreign_index] if foreign_index >= 0 else None
        us = us_features[us_index] if us_index >= 0 else None
        night = nights[night_index] if night_index >= 0 else None
        contract = str(night.get("contract", "")) if night else ""
        row = day_by_date_contract.get((day_text, contract))
        entry_observation = (
            entry_observations.get(day_text)
            if entry_observations is not None
            else None
        )
        entry_contract_matches = bool(
            entry_observation is not None
            and entry_observation["delivery_month"] is not None
            and entry_observation["delivery_month"] == contract
        )
        histories = [
            item
            for item in contract_history.get(contract, [])
            if _day(item.get("date")) < execution_day
        ]
        previous = histories[-1] if histories else None
        context_valid = bool(
            foreign is not None
            and (execution_day - foreign["day"]).days <= parameters["maximum_calendar_gap_days"]
            and night is not None
            and (execution_day - _day(night["date"])).days <= parameters["maximum_calendar_gap_days"]
            and row is not None
            and previous is not None
        )
        us_fresh = bool(
            us is not None
            and (execution_day - us["day"]).days <= parameters["maximum_calendar_gap_days"]
        )
        if us is not None and not us_fresh:
            stale_us_observations += 1
        expiry_unsafe = _contract_is_expiry_unsafe(contract, execution_day)
        if expiry_unsafe:
            unsafe_expiry += 1
        if not context_valid:
            missing_context += 1
        if entry_observations is not None and entry_observation is None:
            missing_entry_observations += 1
        elif entry_observation is not None and entry_observation["delivery_month"] is None:
            entry_contract_identity_unknown += 1
        elif entry_observation is not None and not entry_contract_matches:
            entry_contract_mismatches += 1
        position = (
            _mechanism_position(parameters["mechanism"], foreign, us if us_fresh else None)
            if context_valid
            and not expiry_unsafe
            and (entry_observations is None or entry_contract_matches)
            else 0
        )
        candidate_position_before_regime = position
        candidate_signals_before_regime += int(bool(candidate_position_before_regime))
        regime_allowed_positions = (
            _regime_allowed_positions(regime_tag, regime_eligibility)
            if regime_gate_enabled and isinstance(regime_eligibility, dict)
            else set()
        )
        regime_eligible = bool(regime_allowed_positions) if regime_gate_enabled else None
        candidate_direction = (
            "long"
            if candidate_position_before_regime > 0
            else "short"
            if candidate_position_before_regime < 0
            else None
        )
        regime_gate_blocked = bool(
            regime_gate_enabled
            and candidate_direction is not None
            and candidate_direction not in regime_allowed_positions
        )
        if regime_gate_blocked:
            position = 0
            blocked_candidate_signals += 1

        prior_gap_index = bisect_left(opening_gap_days, execution_day)
        prior_gaps = [
            item["absolute_gap"]
            for item in opening_gap_history[
                max(0, prior_gap_index - parameters["gap_lookback_observations"]):prior_gap_index
            ]
        ]
        gap_threshold = (
            _percentile(
                prior_gaps,
                parameters["maximum_directional_gap_percentile"],
            )
            if len(prior_gaps) >= parameters["minimum_prior_gap_observations"]
            else None
        )
        opening_gap = None
        if context_valid:
            if entry_observations is None:
                opening_gap = float(row["open"]) / float(previous["close"]) - 1
            elif entry_contract_matches:
                opening_gap = float(entry_observation["open"]) / float(previous["close"]) - 1
        if position:
            if gap_threshold is None:
                position = 0
                missing_gap_history += 1
            elif position * float(opening_gap) > gap_threshold:
                position = 0
                gap_blocks += 1

        prior_ranges = [
            float(item["high"]) - float(item["low"])
            for item in histories[-parameters["stop_range_lookback_days"] :]
            if item.get("high") not in (None, "") and item.get("low") not in (None, "")
        ]
        if len(prior_ranges) < parameters["stop_range_lookback_days"]:
            position = 0
        gross = 0.0
        net = 0.0
        if position:
            entry = (
                float(entry_observation["close"])
                if entry_observation is not None
                else float(row["open"])
            )
            stop_distance = statistics.median(prior_ranges) * parameters["stop_range_multiple"]
            stop_price = entry - position * stop_distance
            stop_hit = False
            exit_price = (
                float(entry_observation["day_close"])
                if entry_observation is not None
                else float(row["close"])
            )
            if entry_observation is not None:
                for bar in entry_observation["bars_after_entry"]:
                    bar_open = float(bar["open"])
                    stop_touched = (
                        float(bar["low"]) <= stop_price
                        if position > 0
                        else float(bar["high"]) >= stop_price
                    )
                    if stop_touched:
                        stop_hit = True
                        exit_price = (
                            min(bar_open, stop_price)
                            if position > 0
                            else max(bar_open, stop_price)
                        )
                        break
            else:
                stop_hit = (
                    float(row["low"]) <= stop_price
                    if position > 0
                    else float(row["high"]) >= stop_price
                )
                exit_price = stop_price if stop_hit else float(row["close"])
            exit_reason = "volatility_stop" if stop_hit else "day_close"
            gross = position * (exit_price - entry)
            net = gross - 2 * parameters["cost_points_per_side"]
            stop_exits += int(stop_hit)
            trade_log.append(
                {
                    "signal_date": day_text,
                    "institutional_date": foreign["date"],
                    "us_date": us["date"] if us else None,
                    "contract": contract,
                    "direction": "long" if position > 0 else "short",
                    "entry_price": entry,
                    "entry_price_source": (
                        "completed_08_46_close"
                        if entry_observation is not None
                        else "daily_open_legacy"
                    ),
                    "entry_observation_at": (
                        entry_observation["observed_at"]
                        if entry_observation is not None
                        else None
                    ),
                    "entry_market_contract": (
                        entry_observation["contract"]
                        if entry_observation is not None
                        else None
                    ),
                    "entry_market_delivery_month": (
                        entry_observation["delivery_month"]
                        if entry_observation is not None
                        else None
                    ),
                    "opening_gap_observation_open": (
                        entry_observation["open"]
                        if entry_observation is not None
                        else float(row["open"])
                    ),
                    "exit_price": exit_price,
                    "exit_reason": exit_reason,
                    "gross_pnl_points": gross,
                    "net_pnl_points": net,
                    "winning": net > 0,
                    "futures_direction": foreign["futures_direction"],
                    "foreign_options_direction": foreign["foreign_options_direction"],
                    "futures_flow_direction": foreign["futures_flow_direction"],
                    "foreign_options_flow_direction": foreign[
                        "foreign_options_flow_direction"
                    ],
                    "us_direction": us["direction"] if us else None,
                    "opening_gap_return": opening_gap,
                    "opening_gap_threshold": gap_threshold,
                    "stop_distance_points": stop_distance,
                    "regime_date": regime_date,
                    "regime_direction": regime_direction,
                    "regime_volatility": regime_volatility,
                    "regime_known_before_entry": regime_date is not None,
                    "regime_gate_enabled": regime_gate_enabled,
                    "regime_eligible": regime_eligible,
                }
            )
        base_price = (
            float(entry_observation["close"])
            if entry_observation is not None
            else float(row["open"])
            if row is not None and float(row["open"]) > 0
            else 1.0
        )
        normalized = net / base_price
        returns.append(normalized)
        gross_points.append(gross)
        net_points.append(net)
        period_log.append(
            {
                "signal_date": day_text,
                "position": position,
                "end_of_day_position": 0,
                "gross_pnl_points": gross,
                "net_pnl_points": net,
                "price_normalized_return": normalized,
                "round_trips": 1 if position else 0,
                "regime_date": regime_date,
                "regime_direction": regime_direction,
                "regime_volatility": regime_volatility,
                "regime_known_before_entry": regime_date is not None,
                "candidate_position_before_regime": (
                    candidate_position_before_regime
                    if regime_gate_enabled
                    else None
                ),
                "regime_gate_enabled": regime_gate_enabled,
                "regime_eligible": regime_eligible,
                "regime_gate_blocked": regime_gate_blocked,
            }
        )
        if regime_tag is not None:
            regime_key = f"{regime_direction}|{regime_volatility}"
            bucket = regime_buckets.setdefault(
                regime_key,
                {
                    "observations": 0,
                    "round_trips": 0,
                    "long_round_trips": 0,
                    "short_round_trips": 0,
                    "long_net_pnl_points": 0.0,
                    "short_net_pnl_points": 0.0,
                    "gross_pnl_points": 0.0,
                    "net_pnl_points": 0.0,
                    "eligible_observations": 0,
                    "candidate_signals_before_regime": 0,
                    "blocked_candidate_signals": 0,
                    "winning_trades": 0,
                    "trade_net_pnl_points": [],
                },
            )
            bucket["observations"] += 1
            bucket["round_trips"] += int(bool(position))
            bucket["long_round_trips"] += int(position > 0)
            bucket["short_round_trips"] += int(position < 0)
            bucket["long_net_pnl_points"] += net if position > 0 else 0.0
            bucket["short_net_pnl_points"] += net if position < 0 else 0.0
            bucket["gross_pnl_points"] += gross
            bucket["net_pnl_points"] += net
            if regime_gate_enabled:
                bucket["eligible_observations"] += int(bool(regime_eligible))
                bucket["candidate_signals_before_regime"] += int(
                    bool(candidate_position_before_regime)
                )
                bucket["blocked_candidate_signals"] += int(regime_gate_blocked)
            if position:
                bucket["winning_trades"] += int(net > 0)
                bucket["trade_net_pnl_points"].append(net)

    mean_return = statistics.mean(returns)
    deviation = statistics.stdev(returns) if len(returns) > 1 else 0.0
    total_return = math.prod(1 + value for value in returns) - 1
    annualization = parameters["annualization_periods"]
    regime_evidence = None
    if regime_tags is not None:
        by_regime = {}
        for key, bucket in sorted(regime_buckets.items()):
            trade_points = bucket.pop("trade_net_pnl_points")
            winning_trades = bucket.pop("winning_trades")
            round_trips = bucket["round_trips"]
            best_trade = max(trade_points) if trade_points else None
            by_regime[key] = {
                **bucket,
                "market_exposure_ratio": round_trips / bucket["observations"],
                "win_rate": winning_trades / round_trips if round_trips else None,
                "best_trade_points": best_trade,
                "net_without_best_trade_points": (
                    bucket["net_pnl_points"] - best_trade
                    if best_trade is not None
                    else None
                ),
            }
        regime_reference = hypothesis.get("regime_spec")
        regime_evidence = {
            "regime_spec_id": (
                regime_reference.get("id")
                if isinstance(regime_reference, dict)
                else None
            ),
            "regime_spec_version": (
                str(regime_reference.get("version"))
                if isinstance(regime_reference, dict)
                else None
            ),
            "attribution_lag": "prior_completed_day",
            "uses_execution_day_regime": False,
            "attribution_only": not regime_gate_enabled,
            "changes_positions_or_exits": regime_gate_enabled,
            "regime_gate_enabled": regime_gate_enabled,
            "candidate_signals_before_regime": candidate_signals_before_regime,
            "blocked_candidate_signals": blocked_candidate_signals,
            "missing_prior_regime_observations": missing_prior_regime_observations,
            "by_regime": by_regime,
        }
    return {
        "sample": {
            "start": period_log[0]["signal_date"],
            "end": period_log[-1]["signal_date"],
            "observations": len(period_log),
        },
        "parameters": hypothesis["parameters"],
        "metrics": {
            "total_return_price_normalized": total_return,
            "annualized_return_price_normalized": (
                (1 + total_return) ** (annualization / len(returns)) - 1
                if total_return > -1
                else None
            ),
            "annualized_volatility": deviation * math.sqrt(annualization),
            "sharpe_zero_rate": mean_return / deviation * math.sqrt(annualization) if deviation else None,
            "max_drawdown": _drawdown(returns),
            "total_gross_pnl_points": sum(gross_points),
            "total_pnl_points": sum(net_points),
            "total_pnl_twd_per_contract": sum(net_points) * parameters["point_value_twd"],
            "market_exposure_ratio": len(trade_log) / len(period_log),
            "cash_ratio": 1 - len(trade_log) / len(period_log),
            "round_trips": len(trade_log),
            "long_round_trips": sum(item["direction"] == "long" for item in trade_log),
            "short_round_trips": sum(item["direction"] == "short" for item in trade_log),
            "win_rate": sum(item["winning"] for item in trade_log) / len(trade_log) if trade_log else None,
            "turnover_sides": len(trade_log) * 2,
            "opening_gap_blocks": gap_blocks,
            "missing_gap_history_cash_observations": missing_gap_history,
            "stale_us_observations": stale_us_observations,
            "unsafe_expiry_cash_observations": unsafe_expiry,
            "volatility_stop_exits": stop_exits,
            "missing_context_cash_observations": missing_context,
            "missing_entry_observation_cash_observations": missing_entry_observations,
            "entry_contract_mismatch_cash_observations": entry_contract_mismatches,
            "entry_contract_identity_unknown_cash_observations": entry_contract_identity_unknown,
            "maximum_daily_round_trips_observed": max(item["round_trips"] for item in period_log),
            "round_trip_limit_violations": 0,
            "overnight_exposure_observations": 0,
            "end_of_day_open_position_observations": 0,
        },
        "regime_evidence": regime_evidence,
        "period_log": period_log,
        "trade_log": trade_log,
        "round_trip_log": trade_log,
        "warnings": [
            "Historical research result grants no Signal, Paper, Risk, Broker, or Live authority",
            "Foreign positioning and US closes must be complete before the next TX day session",
            "An unusually large opening move in the signal direction, missing context, or unsafe execution contract results in cash",
            "Runtime-parity replay uses the completed 08:46 bar open for the gap guard and its close for entry; protective-stop evaluation starts with 08:47",
            "Continuous R1 evidence is used only when Shioaji's settlement-day roll rule resolves to the Strategy-selected delivery month; mismatch or ambiguous roll day remains cash",
        ],
    }
