"""Research-only multi-day engine for calendar and daily-report events on TX/TMF.

Seven frozen families share one causal execution contract: the signal is known
before the execution session opens (a trading-calendar date, a report
published on an earlier trading day, the completed night session that
precedes the day session, the prior trading day's basis or option-implied
volatility spread, or the prior trading day's close against its price
channel), and the position is entered at that session's day-session open.
Six families hold for a fixed number of trading sessions and close at the
day-session close of the last session unless a protective stop is touched
first; ``channel_breakout`` holds a variable number of sessions (channel exit,
expiry safety, maximum holding or stop, whichever comes first). No Regime gate
exists in this engine. Results grant no Strategy, Paper,
Risk, Broker or Live authority.
"""
from __future__ import annotations

from datetime import date, timedelta
import math
from typing import Any

ENGINE_ID = "tx-daily-event-multiday"
ENGINE_VERSION = "1.4.0"
TURN_OF_MONTH = "turn_of_month"
PUT_CALL_EXTREME = "put_call_oi_ratio_extreme"
PRE_HOLIDAY = "pre_holiday"
NIGHT_VOLUME_BURST = "night_volume_burst"
BASIS_DEVIATION = "basis_deviation"
OPTION_IV_SPREAD = "option_iv_spread"
CHANNEL_BREAKOUT = "channel_breakout"
FAMILIES = {TURN_OF_MONTH, PUT_CALL_EXTREME, PRE_HOLIDAY, NIGHT_VOLUME_BURST, BASIS_DEVIATION, OPTION_IV_SPREAD, CHANNEL_BREAKOUT}
EXIT_FIXED = "fixed_window_close"
EXIT_STOP = "stop_loss"
EXIT_TRUNCATED = "evaluation_window_truncated"
EXIT_CHANNEL = "channel_exit"
EXIT_MAX_HOLDING = "max_holding_exit"
EXIT_EXPIRY_SAFETY = "expiry_safety_exit"
UNDECIDABLE_FLAG = "undecidable_at_data_end"
PRE_HOLIDAY_ENTRY_DAY = "last_trading_day_before_weekday_closure"
NIGHT_PRICE_FILTER = "close_below_open"
COMMON_KEYS = {"event_family", "protective_stop_points", "minimum_trading_days_to_expiry"}
FAMILY_KEYS = {
    TURN_OF_MONTH: {"direction", "entry_day", "exit_trading_day_of_next_month"},
    PUT_CALL_EXTREME: {
        "direction",
        "ratio_field",
        "lookback_observations",
        "upper_percentile",
        "lower_percentile",
        "holding_trading_days",
    },
    PRE_HOLIDAY: {"direction", "entry_day", "exit_trading_days_after_reopen"},
    NIGHT_VOLUME_BURST: {
        "direction",
        "lookback_sessions",
        "volume_percentile",
        "price_filter",
        "holding_trading_days",
    },
    BASIS_DEVIATION: {
        "direction",
        "basis_price_time",
        "baseline_sessions",
        "lookback_signals",
        "deviation_percentile",
        "holding_trading_days",
    },
    OPTION_IV_SPREAD: {
        "directions",
        "option_contract",
        "minimum_option_calendar_days",
        "maximum_option_calendar_days",
        "moneyness_band",
        "minimum_leg_volume",
        "minimum_pairs",
        "risk_free_rate",
        "lookback_sessions",
        "z_threshold",
        "holding_trading_days",
    },
    CHANNEL_BREAKOUT: {
        "direction",
        "entry_channel_sessions",
        "exit_channel_sessions",
        "maximum_holding_trading_days",
    },
}
IV_LOWER = 0.01
IV_UPPER = 3.0
IV_TOLERANCE = 1e-6
IV_MAX_ITERATIONS = 200
NON_COUNTED_REASONS = {
    "no_event",
    "ratio_not_extreme",
    "volume_not_extreme",
    "night_close_not_below_open",
    "calendar_end_unknown",
    "deviation_not_extreme",
    "spread_not_extreme",
    "no_breakout",
}


class DailyEventMultidayError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise DailyEventMultidayError("daily_event_date_invalid", "Daily observation date is invalid") from exc


def _finite(value: Any, code: str, message: str) -> float:
    if isinstance(value, bool):
        raise DailyEventMultidayError(code, message)
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise DailyEventMultidayError(code, message) from exc
    if not math.isfinite(result):
        raise DailyEventMultidayError(code, message)
    return result


def _positive_int(value: Any, code: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise DailyEventMultidayError(code, "Daily event parameter must be a positive integer")
    return value


def validate_parameters(parameters: Any) -> dict[str, Any]:
    """Return the frozen parameters after checking the family contract exactly."""
    if not isinstance(parameters, dict):
        raise DailyEventMultidayError("daily_event_parameters_invalid", "Hypothesis parameters must be a mapping")
    family = parameters.get("event_family")
    if family not in FAMILIES:
        raise DailyEventMultidayError("daily_event_family_invalid", "Unknown daily event family")
    if set(parameters) != COMMON_KEYS | FAMILY_KEYS[family]:
        raise DailyEventMultidayError(
            "daily_event_parameters_invalid",
            "Hypothesis parameters must contain exactly the family's frozen keys",
        )
    stop = _finite(parameters["protective_stop_points"], "daily_event_parameters_invalid", "Protective stop must be finite")
    if stop <= 0:
        raise DailyEventMultidayError("daily_event_parameters_invalid", "Protective stop must be positive")
    minimum_expiry = parameters["minimum_trading_days_to_expiry"]
    if isinstance(minimum_expiry, bool) or not isinstance(minimum_expiry, int) or minimum_expiry < 0:
        raise DailyEventMultidayError("daily_event_parameters_invalid", "Minimum trading days to expiry must be a non-negative integer")
    if family == TURN_OF_MONTH:
        if parameters["direction"] != "long" or parameters["entry_day"] != "last_trading_day_of_month":
            raise DailyEventMultidayError("daily_event_parameters_invalid", "Turn-of-month family is long only from the last trading day of the month")
        _positive_int(parameters["exit_trading_day_of_next_month"], "daily_event_parameters_invalid")
    elif family == PRE_HOLIDAY:
        if parameters["direction"] != "long" or parameters["entry_day"] != PRE_HOLIDAY_ENTRY_DAY:
            raise DailyEventMultidayError("daily_event_parameters_invalid", "Pre-holiday family is long only from the last trading day before a weekday closure")
        _positive_int(parameters["exit_trading_days_after_reopen"], "daily_event_parameters_invalid")
    elif family == NIGHT_VOLUME_BURST:
        if parameters["direction"] != "short" or parameters["price_filter"] != NIGHT_PRICE_FILTER:
            raise DailyEventMultidayError("daily_event_parameters_invalid", "Night volume burst family is short only after a night that closed below its open")
        _positive_int(parameters["lookback_sessions"], "daily_event_parameters_invalid")
        _positive_int(parameters["holding_trading_days"], "daily_event_parameters_invalid")
        percentile = _finite(parameters["volume_percentile"], "daily_event_parameters_invalid", "Percentile must be finite")
        if not 0.0 < percentile < 1.0:
            raise DailyEventMultidayError("daily_event_parameters_invalid", "Volume percentile must satisfy 0 < p < 1")
    elif family == BASIS_DEVIATION:
        if parameters["direction"] != "long" or parameters["basis_price_time"] != "13:30":
            raise DailyEventMultidayError("daily_event_parameters_invalid", "Basis deviation family is long only on the 13:30 futures price")
        _positive_int(parameters["baseline_sessions"], "daily_event_parameters_invalid")
        _positive_int(parameters["lookback_signals"], "daily_event_parameters_invalid")
        _positive_int(parameters["holding_trading_days"], "daily_event_parameters_invalid")
        percentile = _finite(parameters["deviation_percentile"], "daily_event_parameters_invalid", "Percentile must be finite")
        if not 0.0 < percentile < 1.0:
            raise DailyEventMultidayError("daily_event_parameters_invalid", "Deviation percentile must satisfy 0 < p < 1")
    elif family == OPTION_IV_SPREAD:
        if parameters["directions"] != ["long", "short"] or parameters["option_contract"] != "nearest_monthly":
            raise DailyEventMultidayError("daily_event_parameters_invalid", "Option IV spread family trades both directions on the nearest monthly option")
        minimum_days = _positive_int(parameters["minimum_option_calendar_days"], "daily_event_parameters_invalid")
        maximum_days = _positive_int(parameters["maximum_option_calendar_days"], "daily_event_parameters_invalid")
        if minimum_days > maximum_days:
            raise DailyEventMultidayError("daily_event_parameters_invalid", "Option calendar-day window is reversed")
        band = _finite(parameters["moneyness_band"], "daily_event_parameters_invalid", "Moneyness band must be finite")
        if not 0.0 < band < 1.0:
            raise DailyEventMultidayError("daily_event_parameters_invalid", "Moneyness band must satisfy 0 < band < 1")
        _positive_int(parameters["minimum_leg_volume"], "daily_event_parameters_invalid")
        _positive_int(parameters["minimum_pairs"], "daily_event_parameters_invalid")
        rate = _finite(parameters["risk_free_rate"], "daily_event_parameters_invalid", "Risk-free rate must be finite")
        if not 0.0 <= rate < 1.0:
            raise DailyEventMultidayError("daily_event_parameters_invalid", "Risk-free rate must satisfy 0 <= r < 1")
        if _positive_int(parameters["lookback_sessions"], "daily_event_parameters_invalid") < 2:
            raise DailyEventMultidayError("daily_event_parameters_invalid", "Spread lookback needs at least two sessions")
        threshold = _finite(parameters["z_threshold"], "daily_event_parameters_invalid", "Z threshold must be finite")
        if threshold <= 0:
            raise DailyEventMultidayError("daily_event_parameters_invalid", "Z threshold must be positive")
        _positive_int(parameters["holding_trading_days"], "daily_event_parameters_invalid")
    elif family == CHANNEL_BREAKOUT:
        if parameters["direction"] != "long":
            raise DailyEventMultidayError("daily_event_parameters_invalid", "Channel breakout family is long only")
        _positive_int(parameters["entry_channel_sessions"], "daily_event_parameters_invalid")
        _positive_int(parameters["exit_channel_sessions"], "daily_event_parameters_invalid")
        _positive_int(parameters["maximum_holding_trading_days"], "daily_event_parameters_invalid")
    else:
        if parameters["direction"] != "contrarian" or parameters["ratio_field"] != "put_call_open_interest_ratio":
            raise DailyEventMultidayError("daily_event_parameters_invalid", "Put/Call family is contrarian on the open-interest ratio")
        _positive_int(parameters["lookback_observations"], "daily_event_parameters_invalid")
        _positive_int(parameters["holding_trading_days"], "daily_event_parameters_invalid")
        upper = _finite(parameters["upper_percentile"], "daily_event_parameters_invalid", "Percentile must be finite")
        lower = _finite(parameters["lower_percentile"], "daily_event_parameters_invalid", "Percentile must be finite")
        if not (0.0 < lower < upper < 1.0):
            raise DailyEventMultidayError("daily_event_parameters_invalid", "Percentiles must satisfy 0 < lower < upper < 1")
    return parameters


def validate_hypothesis(hypothesis: dict[str, Any]) -> dict[str, Any]:
    if hypothesis.get("engine_id") != ENGINE_ID:
        raise DailyEventMultidayError("daily_event_engine_invalid", "Hypothesis is not bound to tx-daily-event-multiday")
    if hypothesis.get("regime_spec") is not None or hypothesis.get("regime_eligibility") is not None:
        raise DailyEventMultidayError("daily_event_regime_forbidden", "Daily event engine has no Regime gate")
    return validate_parameters(hypothesis.get("parameters"))


def _validate_series(day_series: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not day_series:
        raise DailyEventMultidayError("daily_event_series_missing", "Daily series is empty")
    rows = []
    previous: date | None = None
    for row in day_series:
        current = _day(row.get("date"))
        if previous is not None and current <= previous:
            raise DailyEventMultidayError("daily_event_series_order_invalid", "Daily observations must be unique and increasing")
        previous = current
        prices = {}
        for field in ("open", "high", "low", "close"):
            prices[field] = _finite(row.get(field), "daily_event_price_invalid", f"Daily {field} is missing or invalid")
            if prices[field] <= 0:
                raise DailyEventMultidayError("daily_event_price_invalid", f"Daily {field} must be positive")
        if not prices["low"] <= min(prices["open"], prices["close"]) <= max(prices["open"], prices["close"]) <= prices["high"]:
            raise DailyEventMultidayError("daily_event_price_invalid", "Daily high/low must bracket open and close")
        expiry = row.get("trading_days_to_last_trading_day")
        if expiry is not None and (isinstance(expiry, bool) or not isinstance(expiry, int)):
            raise DailyEventMultidayError("daily_event_expiry_invalid", "Trading days to expiry must be an integer or null")
        rows.append({"date": current, **prices, "contract": str(row.get("contract", "")), "trading_days_to_last_trading_day": expiry})
    return rows


def _ratio_history(put_call_rows: list[dict[str, Any]], field: str) -> list[tuple[date, float]]:
    history: dict[date, float] = {}
    for row in put_call_rows:
        report_day = _day(row.get("date"))
        value = _finite(row.get(field), "daily_event_put_call_invalid", "Put/Call ratio row is invalid")
        if value <= 0:
            raise DailyEventMultidayError("daily_event_put_call_invalid", "Put/Call ratio must be positive")
        if report_day in history and history[report_day] != value:
            raise DailyEventMultidayError("daily_event_put_call_conflict", "Put/Call ratio rows conflict for one date")
        history[report_day] = value
    return sorted(history.items())


def _night_history(night_series: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Return the completed night sessions in date order and the rows dropped for missing prices.

    A night row is keyed by its session-open calendar date (the trading date
    whose 15:00 session it is). Rows without a positive open, close or volume
    carry no usable signal and are dropped, never filled.
    """
    rows: list[dict[str, Any]] = []
    dropped = 0
    previous: date | None = None
    for row in night_series:
        night_day = _day(row.get("date"))
        if previous is not None and night_day <= previous:
            raise DailyEventMultidayError("daily_event_night_order_invalid", "Night observations must be unique and increasing")
        previous = night_day
        values = {}
        usable = True
        for field in ("open", "close", "volume"):
            value = row.get(field)
            if value is None:
                usable = False
                break
            number = _finite(value, "daily_event_night_invalid", f"Night {field} is invalid")
            if number <= 0:
                usable = False
                break
            values[field] = number
        if not usable:
            dropped += 1
            continue
        rows.append({"date": night_day, "contract": str(row.get("contract", "")), **values})
    return rows, dropped


def _normal_cdf(value: float) -> float:
    return 0.5 * math.erfc(-value / math.sqrt(2.0))


def black76_price(*, forward: float, strike: float, years: float, rate: float, volatility: float, call_put: str) -> float:
    """Black-76 price of a European option on a futures price."""
    discount = math.exp(-rate * years)
    deviation = volatility * math.sqrt(years)
    d1 = (math.log(forward / strike) + 0.5 * volatility * volatility * years) / deviation
    d2 = d1 - deviation
    if call_put == "call":
        return discount * (forward * _normal_cdf(d1) - strike * _normal_cdf(d2))
    return discount * (strike * _normal_cdf(-d2) - forward * _normal_cdf(-d1))


def black76_implied_volatility(*, price: float, forward: float, strike: float, years: float, rate: float, call_put: str) -> float | None:
    """Bisect the Black-76 volatility on [0.01, 3.0]; ``None`` when no root lies inside."""
    if price <= 0 or forward <= 0 or strike <= 0 or years <= 0:
        return None
    low, high = IV_LOWER, IV_UPPER
    low_price = black76_price(forward=forward, strike=strike, years=years, rate=rate, volatility=low, call_put=call_put)
    high_price = black76_price(forward=forward, strike=strike, years=years, rate=rate, volatility=high, call_put=call_put)
    if price < low_price - IV_TOLERANCE or price > high_price + IV_TOLERANCE:
        return None
    for _ in range(IV_MAX_ITERATIONS):
        middle = 0.5 * (low + high)
        middle_price = black76_price(forward=forward, strike=strike, years=years, rate=rate, volatility=middle, call_put=call_put)
        if abs(middle_price - price) <= IV_TOLERANCE or (high - low) <= IV_TOLERANCE:
            return middle
        if middle_price < price:
            low = middle
        else:
            high = middle
    return 0.5 * (low + high)


def _optional_positive(value: Any, code: str, message: str) -> float | None:
    if value is None:
        return None
    number = _finite(value, code, message)
    if number <= 0:
        raise DailyEventMultidayError(code, message)
    return number


def _basis_signals(basis_inputs: list[dict[str, Any]], parameters: dict[str, Any]) -> tuple[list[date], dict[date, dict[str, Any]], int]:
    """Classify every signal-calendar day of the basis family.

    Each input is one TX day-session trading date carrying the near-month
    contract's 13:30 minute close and the TAIEX close of that date (either may
    be null). The deviation compares the day's basis with the mean of the
    previous ``baseline_sessions`` bases of the same contract; the percentile
    uses only earlier valid deviations, never the current one.
    """
    baseline = int(parameters["baseline_sessions"])
    lookback = int(parameters["lookback_signals"])
    threshold = float(parameters["deviation_percentile"])
    calendar: list[date] = []
    records: dict[date, dict[str, Any]] = {}
    bases: list[float | None] = []
    contracts: list[str | None] = []
    deviations: list[float] = []
    previous: date | None = None
    for item in basis_inputs:
        current = _day(item.get("date"))
        if previous is not None and current <= previous:
            raise DailyEventMultidayError("daily_event_basis_order_invalid", "Basis inputs must be unique and increasing")
        previous = current
        price = _optional_positive(item.get("futures_price"), "daily_event_basis_invalid", "Basis futures price is invalid")
        index_close = _optional_positive(item.get("index_close"), "daily_event_basis_invalid", "Basis index close is invalid")
        contract = item.get("futures_contract")
        contract = str(contract) if contract not in (None, "") else None
        basis = price - index_close if price is not None and index_close is not None and contract is not None else None
        record: dict[str, Any] = {"signal_date": current.isoformat(), "event": BASIS_DEVIATION, "basis_futures_contract": contract, "basis_points": basis}
        position = len(bases)
        bases.append(basis)
        contracts.append(contract)
        calendar.append(current)
        records[current] = record
        if basis is None:
            record["status"] = "basis_input_missing"
            continue
        if position < baseline:
            record["status"] = "lookback_history_insufficient"
            continue
        window = range(position - baseline, position)
        if any(bases[k] is None for k in window):
            record["status"] = "basis_input_missing"
            continue
        if any(contracts[k] != contract for k in window):
            record["status"] = "basis_contract_mismatch"
            continue
        deviation = basis - sum(bases[k] for k in window) / baseline
        record["basis_deviation_points"] = deviation
        if len(deviations) < lookback:
            record["status"] = "lookback_history_insufficient"
        else:
            rank = _percentile_rank(deviations[-lookback:], deviation)
            record["percentile_rank"] = rank
            record["status"] = "signal_long" if rank <= threshold else "deviation_not_extreme"
        deviations.append(deviation)
    return calendar, records, len(deviations)


def _iv_spread_signals(
    option_rows: list[dict[str, Any]],
    futures_closes: list[dict[str, Any]],
    parameters: dict[str, Any],
) -> tuple[list[date], dict[date, dict[str, Any]], dict[str, int]]:
    """Classify every TX trading date by its call-minus-put Black-76 IV spread.

    The underlying of each monthly option is the same-month TX day-session
    close of that date. Weekly series, strikes outside the moneyness band and
    legs below the minimum volume are excluded. The z-score uses only earlier
    valid spreads (sample standard deviation), never the current one.
    """
    minimum_days = int(parameters["minimum_option_calendar_days"])
    maximum_days = int(parameters["maximum_option_calendar_days"])
    band = float(parameters["moneyness_band"])
    minimum_volume = float(parameters["minimum_leg_volume"])
    minimum_pairs = int(parameters["minimum_pairs"])
    rate = float(parameters["risk_free_rate"])
    lookback = int(parameters["lookback_sessions"])
    threshold = float(parameters["z_threshold"])
    futures: dict[date, dict[str, float]] = {}
    for row in futures_closes:
        current = _day(row.get("date"))
        contract = str(row.get("contract", ""))
        close = _optional_positive(row.get("close"), "daily_event_futures_close_invalid", "Futures close is invalid")
        if close is None or not contract:
            continue
        if contract in futures.setdefault(current, {}) and futures[current][contract] != close:
            raise DailyEventMultidayError("daily_event_futures_close_conflict", "Futures closes conflict for one contract and date")
        futures[current][contract] = close
    options: dict[date, dict[str, dict[float, dict[str, tuple[float, float]]]]] = {}
    expiries: dict[str, date] = {}
    weekly_rows = 0
    for row in option_rows:
        contract = str(row.get("contract_date", ""))
        if len(contract) != 6 or not contract.isdigit():
            weekly_rows += 1
            continue
        current = _day(row.get("date"))
        expiry = _day(row.get("expiry_date"))
        if expiries.setdefault(contract, expiry) != expiry:
            raise DailyEventMultidayError("daily_event_option_expiry_conflict", "Option expiry conflicts for one contract")
        call_put = row.get("call_put")
        if call_put not in {"call", "put"}:
            raise DailyEventMultidayError("daily_event_option_invalid", "Option call_put is invalid")
        strike = _finite(row.get("strike_price"), "daily_event_option_invalid", "Option strike is invalid")
        close = _finite(row.get("close"), "daily_event_option_invalid", "Option close is invalid")
        volume = _finite(row.get("volume"), "daily_event_option_invalid", "Option volume is invalid")
        if strike <= 0 or close < 0 or volume < 0:
            raise DailyEventMultidayError("daily_event_option_invalid", "Option values must be non-negative")
        legs = options.setdefault(current, {}).setdefault(contract, {}).setdefault(strike, {})
        if call_put in legs:
            raise DailyEventMultidayError("daily_event_option_duplicate", "Option rows repeat one contract, strike and side")
        legs[call_put] = (close, volume)
    calendar = sorted(futures)
    records: dict[date, dict[str, Any]] = {}
    spreads: list[float] = []
    counters = {"iv_unsolvable_legs": 0, "weekly_option_rows_excluded": weekly_rows}
    for current in calendar:
        record: dict[str, Any] = {"signal_date": current.isoformat(), "event": OPTION_IV_SPREAD}
        records[current] = record
        candidates = [
            ((expiries[contract] - current).days, contract)
            for contract in options.get(current, {})
            if (expiries[contract] - current).days >= minimum_days
        ]
        if not candidates or min(candidates)[0] > maximum_days:
            record["status"] = "option_contract_unavailable"
            continue
        days, contract = min(candidates)
        record.update({"option_contract": contract, "option_calendar_days": days})
        forward = futures[current].get(contract)
        if forward is None:
            record["status"] = "option_underlying_missing"
            continue
        years = days / 365.0
        weighted = 0.0
        weights = 0.0
        pairs = 0
        for strike, legs in sorted(options[current][contract].items()):
            if abs(strike / forward - 1.0) > band or set(legs) != {"call", "put"}:
                continue
            (call_close, call_volume), (put_close, put_volume) = legs["call"], legs["put"]
            if call_volume < minimum_volume or put_volume < minimum_volume or call_close <= 0 or put_close <= 0:
                continue
            call_iv = black76_implied_volatility(price=call_close, forward=forward, strike=strike, years=years, rate=rate, call_put="call")
            put_iv = black76_implied_volatility(price=put_close, forward=forward, strike=strike, years=years, rate=rate, call_put="put")
            if call_iv is None or put_iv is None:
                counters["iv_unsolvable_legs"] += (call_iv is None) + (put_iv is None)
                continue
            weight = min(call_volume, put_volume)
            weighted += weight * (call_iv - put_iv)
            weights += weight
            pairs += 1
        record.update({"underlying_futures_close": forward, "option_pairs": pairs})
        if pairs < minimum_pairs:
            record["status"] = "option_pairs_insufficient"
            continue
        spread = weighted / weights
        record["iv_spread"] = spread
        if len(spreads) < lookback:
            record["status"] = "lookback_history_insufficient"
        else:
            prior = spreads[-lookback:]
            mean = sum(prior) / lookback
            deviation = math.sqrt(sum((value - mean) ** 2 for value in prior) / (lookback - 1))
            if deviation == 0:
                record["status"] = "spread_dispersion_zero"
            else:
                z_score = (spread - mean) / deviation
                record["z_score"] = z_score
                record["status"] = "signal_long" if z_score >= threshold else "signal_short" if z_score <= -threshold else "spread_not_extreme"
        spreads.append(spread)
    counters["valid_spreads"] = len(spreads)
    return calendar, records, counters


def _channel_signals(
    channel_series: list[dict[str, Any]], parameters: dict[str, Any]
) -> tuple[list[date], dict[date, dict[str, Any]]]:
    """Breakout and channel-exit flags per signal date from completed day rows only.

    A row's entry flag compares its close with the highest high of the
    ``entry_channel_sessions`` rows strictly before it; its exit flag compares
    the close with the lowest low of the ``exit_channel_sessions`` rows strictly
    before it. Equality is not a breakout. The signal series is the TX front
    series, also when TMF is executed, so roll jumps enter the channel as they
    are.
    """
    entry_sessions = int(parameters["entry_channel_sessions"])
    exit_sessions = int(parameters["exit_channel_sessions"])
    calendar: list[date] = []
    highs: list[float] = []
    lows: list[float] = []
    records: dict[date, dict[str, Any]] = {}
    previous: date | None = None
    for row in channel_series:
        current = _day(row.get("date"))
        if previous is not None and current <= previous:
            raise DailyEventMultidayError("daily_event_channel_order_invalid", "Channel signal rows must be unique and increasing")
        previous = current
        values = {}
        for field in ("high", "low", "close"):
            values[field] = _finite(row.get(field), "daily_event_channel_price_invalid", f"Channel signal {field} is missing or invalid")
            if values[field] <= 0:
                raise DailyEventMultidayError("daily_event_channel_price_invalid", f"Channel signal {field} must be positive")
        position = len(calendar)
        record: dict[str, Any] = {"signal_date": current.isoformat(), "event": CHANNEL_BREAKOUT, "signal_close": values["close"]}
        if position < entry_sessions:
            record["status"] = "lookback_history_insufficient"
        else:
            channel_high = max(highs[position - entry_sessions:position])
            record["entry_channel_high"] = channel_high
            record["status"] = "signal_long" if values["close"] > channel_high else "no_breakout"
        if position < exit_sessions:
            record["exit_signal"] = None
        else:
            channel_low = min(lows[position - exit_sessions:position])
            record["exit_channel_low"] = channel_low
            record["exit_signal"] = values["close"] < channel_low
        records[current] = record
        calendar.append(current)
        highs.append(values["high"])
        lows.append(values["low"])
    return calendar, records


def channel_breakout_signal(
    channel_series: list[dict[str, Any]], parameters: dict[str, Any], as_of: date, previous_trading_date: date
) -> dict[str, Any]:
    """Prospective channel-breakout entry for ``as_of`` from completed TX day rows only.

    The same rule as the study: the previous trading date's close must break
    strictly above the highest high of the ``entry_channel_sessions`` rows
    before it, and that row must be the immediately previous trading date.
    Contract, expiry and holding are not decided here; the Paper Runtime
    derives them from the exchange calendar. No order, Risk or Paper authority.
    """
    validated = validate_parameters(parameters)
    if validated.get("event_family") != CHANNEL_BREAKOUT or validated.get("direction") != "long":
        raise DailyEventMultidayError("daily_event_channel_signal_unsupported", "Only the long channel breakout has a prospective signal")
    result: dict[str, Any] = {
        "as_of": as_of.isoformat(),
        "raw_signal": "flat",
        "effective_session": "day",
        "decision_reason": "signal_not_triggered",
        "uses_execution_day_close": False,
        "end_of_day_flat": False,
    }
    prior = [row for row in channel_series if _day(row.get("date")) < as_of]
    if not prior or _day(prior[-1].get("date")) != previous_trading_date:
        return {**result, "decision_reason": "previous_completed_session_missing"}
    _, records = _channel_signals(prior, validated)
    record = records[previous_trading_date]
    result.update(
        decision_reason=record["status"],
        signal_date=record["signal_date"],
        signal_close=record["signal_close"],
        entry_channel_high=record.get("entry_channel_high"),
    )
    if record["status"] == "signal_long":
        result["raw_signal"] = "long"
    return result


def basis_deviation_signal(
    basis_inputs: list[dict[str, Any]], parameters: dict[str, Any], as_of: date, previous_trading_date: date
) -> dict[str, Any]:
    """Prospective basis-deviation entry for ``as_of`` from completed TX sessions only.

    The same rule as the study: the previous trading date's 13:30 near-month
    futures price minus the TAIEX close, compared with the mean of the prior
    ``baseline_sessions`` bases of the same contract, must rank at or below
    ``deviation_percentile`` among the prior ``lookback_signals`` deviations.
    The basis contract is returned so the caller can require it to be the
    executed front month (the study skips a mismatch). Expiry and holding are
    decided by the Paper Runtime. No order, Risk or Paper authority.
    """
    validated = validate_parameters(parameters)
    if validated.get("event_family") != BASIS_DEVIATION or validated.get("direction") != "long":
        raise DailyEventMultidayError("daily_event_basis_signal_unsupported", "Only the long basis deviation has a prospective signal")
    result: dict[str, Any] = {
        "as_of": as_of.isoformat(),
        "raw_signal": "flat",
        "effective_session": "day",
        "decision_reason": "signal_not_triggered",
        "uses_execution_day_close": False,
        "end_of_day_flat": False,
    }
    prior = [item for item in basis_inputs if _day(item.get("date")) < as_of]
    if not prior or _day(prior[-1].get("date")) != previous_trading_date:
        return {**result, "decision_reason": "previous_completed_session_missing"}
    _, records, _ = _basis_signals(prior, validated)
    record = records[previous_trading_date]
    result.update(
        decision_reason=record["status"],
        signal_date=record["signal_date"],
        basis_futures_contract=record.get("basis_futures_contract"),
        basis_points=record.get("basis_points"),
        basis_deviation_points=record.get("basis_deviation_points"),
        percentile_rank=record.get("percentile_rank"),
    )
    if record["status"] == "signal_long":
        result["raw_signal"] = "long"
    return result


def _fill_channel_trade(rows, entry_index, last_index, records, stop_points, minimum_expiry, maximum_holding, cost, point_value, extra) -> tuple[dict[str, Any], int, bool]:
    """Fill one long channel trip; return (trip, exit index, truncated).

    Per held session the order is: a pending channel exit fills at that
    session's open; then the protective stop (gap fills at the open after the
    entry session); then expiry safety and maximum holding at the close; then
    the session's own close is checked against the exit channel, which fills at
    the next session's open. A trip still open at ``last_index`` (the last
    evaluation session) is truncated and excluded from metrics.
    """
    entry_price = rows[entry_index]["open"]
    stop_price = entry_price - stop_points
    contract = rows[entry_index]["contract"]
    exit_price = None
    exit_reason = None
    exit_at = last_index
    pending_channel = False
    missing_exit_flags = 0
    for k in range(entry_index, last_index + 1):
        row = rows[k]
        if pending_channel:
            exit_price, exit_reason, exit_at = row["open"], EXIT_CHANNEL, k
            break
        if row["contract"] != contract:
            raise DailyEventMultidayError("daily_event_channel_roll_while_held", "Held contract changed before the expiry-safety exit")
        if row["low"] <= stop_price:
            gap = row["open"] <= stop_price and k > entry_index
            exit_price, exit_reason, exit_at = (row["open"] if gap else stop_price), EXIT_STOP, k
            break
        expiry = row["trading_days_to_last_trading_day"]
        if expiry is not None and expiry <= minimum_expiry:
            exit_price, exit_reason, exit_at = row["close"], EXIT_EXPIRY_SAFETY, k
            break
        if k - entry_index + 1 >= maximum_holding:
            exit_price, exit_reason, exit_at = row["close"], EXIT_MAX_HOLDING, k
            break
        record = records.get(row["date"])
        flag = None if record is None else record.get("exit_signal")
        if flag is None:
            missing_exit_flags += 1
        elif flag:
            pending_channel = True
    truncated = exit_price is None
    if truncated:
        exit_price, exit_reason, exit_at = rows[last_index]["close"], EXIT_TRUNCATED, last_index
    gross = exit_price - entry_price
    cost_points = 2.0 * cost
    net = gross - cost_points
    return {
        "direction": "long",
        "entry_date": rows[entry_index]["date"].isoformat(),
        "entry_price": entry_price,
        "exit_date": rows[exit_at]["date"].isoformat(),
        "exit_price": exit_price,
        "exit_reason": exit_reason,
        "stop_price": stop_price,
        "held_contract": contract,
        "holding_sessions": exit_at - entry_index + 1,
        "planned_exit_date": None,
        "truncated_at_evaluation_end": truncated,
        "missing_exit_channel_flags": missing_exit_flags,
        "gross_pnl_points": gross,
        "cost_points": cost_points,
        "net_pnl_points": net,
        "net_pnl_twd": net * point_value,
        "winning": net > 0,
        **extra,
    }, exit_at, truncated


def _weekday_closures_between(first: date, second: date) -> int:
    """Count Monday-to-Friday calendar days strictly between two trading dates."""
    closures = 0
    current = first + timedelta(days=1)
    while current < second:
        if current.weekday() < 5:
            closures += 1
        current += timedelta(days=1)
    return closures


def _percentile_rank(prior: list[float], current: float) -> float:
    """Share of prior observations strictly below the current value."""
    return sum(value < current for value in prior) / len(prior)


def _window_eligibility(rows, entry_index, exit_index, minimum_expiry, planned_sessions=None) -> str | None:
    """Roll is checked over the sessions available; expiry over the planned window."""
    if exit_index >= len(rows) or exit_index < entry_index:
        return "window_beyond_data"
    contract = rows[entry_index]["contract"]
    if any(rows[k]["contract"] != contract for k in range(entry_index, exit_index + 1)):
        return "contract_roll_inside_window"
    expiry = rows[entry_index]["trading_days_to_last_trading_day"]
    if expiry is None:
        return "expiry_unverified"
    sessions = (exit_index - entry_index) if planned_sessions is None else planned_sessions
    if expiry - sessions < minimum_expiry:
        return "expiry_too_close"
    return None


def _fill_trade(rows, entry_index, exit_index, direction, stop_points, cost, point_value, extra, truncated=False) -> tuple[dict[str, Any], int]:
    """Fill one trip; ``exit_index`` is the last session available inside the window.

    A truncated trip is one whose planned exit lies beyond the evaluation
    window: it is marked, closed at the last available session, and never
    counted in metrics, so the entry decision stays visible in ``period_log``
    without a partial P&L leaking into the scored sample.
    """
    sign = 1 if direction == "long" else -1
    entry_price = rows[entry_index]["open"]
    stop_price = entry_price - sign * stop_points
    exit_price = None
    exit_reason = EXIT_FIXED
    exit_at = exit_index
    for k in range(entry_index, exit_index + 1):
        row = rows[k]
        touched = row["low"] <= stop_price if sign == 1 else row["high"] >= stop_price
        if touched:
            gap = row["open"] <= stop_price if sign == 1 else row["open"] >= stop_price
            exit_price = row["open"] if gap and k > entry_index else stop_price
            exit_reason = EXIT_STOP
            exit_at = k
            break
    if exit_price is None:
        exit_price = rows[exit_index]["close"]
        if truncated:
            exit_reason = EXIT_TRUNCATED
    gross = sign * (exit_price - entry_price)
    cost_points = 2.0 * cost
    net = gross - cost_points
    return {
        "direction": direction,
        "entry_date": rows[entry_index]["date"].isoformat(),
        "entry_price": entry_price,
        "exit_date": rows[exit_at]["date"].isoformat(),
        "exit_price": exit_price,
        "exit_reason": exit_reason,
        "stop_price": stop_price,
        "held_contract": rows[entry_index]["contract"],
        "holding_sessions": exit_at - entry_index + 1,
        "planned_exit_date": None if truncated else rows[exit_index]["date"].isoformat(),
        "truncated_at_evaluation_end": truncated,
        "gross_pnl_points": gross,
        "cost_points": cost_points,
        "net_pnl_points": net,
        "net_pnl_twd": net * point_value,
        "winning": net > 0,
        **extra,
    }, exit_at


def evaluate(
    *,
    day_series: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
    put_call_rows: list[dict[str, Any]] | None = None,
    night_series: list[dict[str, Any]] | None = None,
    basis_inputs: list[dict[str, Any]] | None = None,
    option_rows: list[dict[str, Any]] | None = None,
    futures_closes: list[dict[str, Any]] | None = None,
    channel_series: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    parameters = validate_hypothesis(hypothesis)
    family = parameters["event_family"]
    rows = _validate_series(day_series)
    nights: list[dict[str, Any]] = []
    night_rows_dropped = 0
    if family == NIGHT_VOLUME_BURST:
        nights, night_rows_dropped = _night_history(night_series or [])
        if not nights:
            raise DailyEventMultidayError("daily_event_night_missing", "Night volume burst family requires completed night sessions")
    night_index_by_date = {night["date"]: position for position, night in enumerate(nights)}
    signal_calendar: list[date] = []
    signal_records: dict[date, dict[str, Any]] = {}
    signal_counters: dict[str, int] = {}
    if family == BASIS_DEVIATION:
        signal_calendar, signal_records, valid_deviations = _basis_signals(basis_inputs or [], parameters)
        if not signal_calendar:
            raise DailyEventMultidayError("daily_event_basis_missing", "Basis deviation family requires basis inputs")
        signal_counters = {"basis_signal_days": len(signal_calendar), "valid_deviations": valid_deviations}
    elif family == OPTION_IV_SPREAD:
        signal_calendar, signal_records, signal_counters = _iv_spread_signals(option_rows or [], futures_closes or [], parameters)
        if not signal_calendar:
            raise DailyEventMultidayError("daily_event_option_missing", "Option IV spread family requires futures closes and option rows")
    elif family == CHANNEL_BREAKOUT:
        signal_calendar, signal_records = _channel_signals(channel_series if channel_series is not None else day_series, parameters)
        if not signal_calendar:
            raise DailyEventMultidayError("daily_event_channel_missing", "Channel breakout family requires signal rows")
        signal_counters = {"channel_signal_days": len(signal_calendar), "breakout_signal_days": sum(record["status"] == "signal_long" for record in signal_records.values())}
    signal_position = {value: position for position, value in enumerate(signal_calendar)}
    evaluation_start = _day(config.get("evaluation_start_date"))
    evaluation_end = _day(config.get("evaluation_end_date"))
    if evaluation_end < evaluation_start:
        raise DailyEventMultidayError("daily_event_config_invalid", "Evaluation window is reversed")
    cost = _finite(config.get("cost_points_per_side"), "daily_event_config_invalid", "Cost per side must be finite")
    point_value = _finite(config.get("point_value_twd"), "daily_event_config_invalid", "Point value must be finite")
    if cost < 0 or point_value <= 0:
        raise DailyEventMultidayError("daily_event_config_invalid", "Cost and point value must be non-negative and positive")
    stop_points = float(parameters["protective_stop_points"])
    minimum_expiry = int(parameters["minimum_trading_days_to_expiry"])

    history: list[tuple[date, float]] = []
    if family == PUT_CALL_EXTREME:
        history = _ratio_history(put_call_rows or [], str(parameters["ratio_field"]))
        if not history:
            raise DailyEventMultidayError("daily_event_put_call_missing", "Put/Call family requires ratio observations")
    history_dates = [item[0] for item in history]
    history_values = [item[1] for item in history]

    trades: list[dict[str, Any]] = []
    truncated_trades: list[dict[str, Any]] = []
    periods: list[dict[str, Any]] = []
    skips: dict[str, int] = {}
    events_detected = 0
    in_position_until = -1
    held_direction = None
    last_index = len(rows) - 1
    evaluation_indices = [index for index, row in enumerate(rows) if evaluation_start <= row["date"] <= evaluation_end]
    evaluation_last_index = evaluation_indices[-1] if evaluation_indices else -1

    def skip(reason: str) -> None:
        skips[reason] = skips.get(reason, 0) + 1

    for index, row in enumerate(rows):
        current = row["date"]
        if not evaluation_start <= current <= evaluation_end:
            continue
        if index <= in_position_until:
            periods.append({"date": current.isoformat(), "position": held_direction, "reason": "holding"})
            continue
        direction = None
        extra: dict[str, Any] = {}
        reason = "no_event"
        exit_index = -1
        if family == TURN_OF_MONTH:
            if index == last_index:
                reason = "calendar_end_unknown"
            elif rows[index + 1]["date"].month != current.month or rows[index + 1]["date"].year != current.year:
                events_detected += 1
                direction = "long"
                exit_index = index + int(parameters["exit_trading_day_of_next_month"])
                extra = {"signal_date": current.isoformat(), "event": TURN_OF_MONTH, "event_month": current.strftime("%Y-%m")}
                if exit_index <= last_index and rows[exit_index]["date"].month != rows[index + 1]["date"].month:
                    direction = None
                    reason = "next_month_too_short"
        elif family == PRE_HOLIDAY:
            if index == last_index:
                reason = "calendar_end_unknown"
            else:
                closures = _weekday_closures_between(current, rows[index + 1]["date"])
                if closures > 0:
                    events_detected += 1
                    direction = "long"
                    exit_index = index + int(parameters["exit_trading_days_after_reopen"])
                    extra = {
                        "signal_date": current.isoformat(),
                        "event": PRE_HOLIDAY,
                        "closure_weekdays": closures,
                        "reopen_date": rows[index + 1]["date"].isoformat(),
                    }
        elif family == NIGHT_VOLUME_BURST:
            if index == 0:
                reason = "signal_history_missing"
            else:
                night_day = rows[index - 1]["date"]
                position = night_index_by_date.get(night_day)
                if position is None:
                    reason = "night_session_missing"
                else:
                    night = nights[position]
                    lookback = int(parameters["lookback_sessions"])
                    if position < lookback:
                        reason = "lookback_history_insufficient"
                    else:
                        prior = [item["volume"] for item in nights[position - lookback:position]]
                        rank = _percentile_rank(prior, night["volume"])
                        extra = {
                            "signal_date": night_day.isoformat(),
                            "event": NIGHT_VOLUME_BURST,
                            "night_contract": night["contract"],
                            "night_volume": night["volume"],
                            "percentile_rank": rank,
                            "night_open": night["open"],
                            "night_close": night["close"],
                        }
                        if rank < float(parameters["volume_percentile"]):
                            reason = "volume_not_extreme"
                        elif not night["close"] < night["open"]:
                            reason = "night_close_not_below_open"
                        elif night["contract"] != row["contract"]:
                            reason = "night_contract_mismatch"
                        else:
                            events_detected += 1
                            direction = "short"
                            exit_index = index + int(parameters["holding_trading_days"]) - 1
        elif family in {BASIS_DEVIATION, OPTION_IV_SPREAD, CHANNEL_BREAKOUT}:
            if index == 0:
                reason = "signal_history_missing"
            else:
                signal_day = rows[index - 1]["date"]
                position = signal_position.get(signal_day)
                if position is None:
                    reason = "signal_session_missing"
                elif position + 1 < len(signal_calendar) and signal_calendar[position + 1] < current:
                    reason = "signal_session_gap"
                else:
                    record = signal_records[signal_day]
                    extra = {key: value for key, value in record.items() if key != "status"}
                    reason = record["status"]
                    if reason in {"signal_long", "signal_short"}:
                        if family == BASIS_DEVIATION and record["basis_futures_contract"] != row["contract"]:
                            reason = "basis_contract_mismatch"
                        elif family == CHANNEL_BREAKOUT:
                            expiry = row["trading_days_to_last_trading_day"]
                            if expiry is None:
                                reason = "expiry_unverified"
                            elif expiry <= minimum_expiry:
                                reason = "expiry_too_close"
                            else:
                                events_detected += 1
                                direction = "long"
                                exit_index = -1
                        else:
                            events_detected += 1
                            direction = "long" if reason == "signal_long" else "short"
                            exit_index = index + int(parameters["holding_trading_days"]) - 1
        else:
            if index == 0:
                reason = "signal_history_missing"
            else:
                signal_day = rows[index - 1]["date"]
                if signal_day not in history_dates:
                    reason = "report_missing_for_prior_trading_day"
                else:
                    position = history_dates.index(signal_day)
                    lookback = int(parameters["lookback_observations"])
                    if position < lookback:
                        reason = "lookback_history_insufficient"
                    else:
                        current_ratio = history_values[position]
                        prior = history_values[position - lookback:position]
                        rank = _percentile_rank(prior, current_ratio)
                        extra = {
                            "signal_date": signal_day.isoformat(),
                            "event": PUT_CALL_EXTREME,
                            "put_call_open_interest_ratio": current_ratio,
                            "percentile_rank": rank,
                        }
                        if rank >= float(parameters["upper_percentile"]):
                            direction = "long"
                        elif rank <= float(parameters["lower_percentile"]):
                            direction = "short"
                        else:
                            reason = "ratio_not_extreme"
                        if direction is not None:
                            events_detected += 1
                            exit_index = index + int(parameters["holding_trading_days"]) - 1
        truncated = False
        if direction is not None and family == CHANNEL_BREAKOUT:
            trade, exit_at, truncated = _fill_channel_trade(
                rows, index, evaluation_last_index, signal_records, stop_points, minimum_expiry,
                int(parameters["maximum_holding_trading_days"]), cost, point_value,
                {key: value for key, value in extra.items() if key != "exit_signal"},
            )
            (truncated_trades if truncated else trades).append(trade)
            in_position_until = exit_at
            held_direction = direction
            entry = {"date": current.isoformat(), "position": direction, "reason": "entry", **{k: v for k, v in extra.items() if k != "exit_signal"}}
            if truncated:
                entry["truncated_at_evaluation_end"] = True
            periods.append(entry)
            continue
        if direction is not None:
            # The entry decision never depends on the window being complete:
            # a planned exit beyond the evaluation end is held to the last
            # session inside the window and excluded from metrics.
            truncated = exit_index > evaluation_last_index
            available_exit = min(exit_index, evaluation_last_index)
            ineligible = _window_eligibility(rows, index, available_exit, minimum_expiry, planned_sessions=exit_index - index)
            if ineligible is not None:
                reason = ineligible
                direction = None
        if direction is None:
            if reason not in NON_COUNTED_REASONS:
                skip(reason)
            period = {"date": current.isoformat(), "position": "cash", "reason": reason, **({k: v for k, v in extra.items() if k != "event"})}
            if reason == "calendar_end_unknown":
                period[UNDECIDABLE_FLAG] = True
            periods.append(period)
            continue
        trade, exit_at = _fill_trade(rows, index, available_exit, direction, stop_points, cost, point_value, extra, truncated=truncated)
        (truncated_trades if truncated else trades).append(trade)
        in_position_until = exit_at
        held_direction = direction
        entry = {"date": current.isoformat(), "position": direction, "reason": "entry", **extra}
        if truncated:
            entry["truncated_at_evaluation_end"] = True
        periods.append(entry)

    nets = [trade["net_pnl_points"] for trade in trades]
    total = sum(nets)
    best = max(nets) if nets else None
    exit_reasons: dict[str, int] = {}
    for trade in trades:
        exit_reasons[trade["exit_reason"]] = exit_reasons.get(trade["exit_reason"], 0) + 1
    metrics = {
        "round_trips": len(trades),
        "long_round_trips": sum(trade["direction"] == "long" for trade in trades),
        "short_round_trips": sum(trade["direction"] == "short" for trade in trades),
        "gross_pnl_points": sum(trade["gross_pnl_points"] for trade in trades),
        "total_cost_points": sum(trade["cost_points"] for trade in trades),
        "net_pnl_points": total,
        "total_pnl_points": total,
        "total_pnl_twd_per_contract": total * point_value,
        "largest_winner_pnl_points": best,
        "net_without_largest_winner_points": total - best if best is not None else None,
        "winning_trades": sum(trade["winning"] for trade in trades),
        "win_rate": (sum(trade["winning"] for trade in trades) / len(trades)) if trades else None,
        "exit_reasons": exit_reasons,
        "events_detected": events_detected,
        "events_skipped": skips,
        "cash_observations": sum(period["position"] == "cash" for period in periods),
        "holding_observations": sum(period["position"] != "cash" for period in periods),
        "truncated_round_trips": len(truncated_trades),
        "end_of_window_open_positions": 0,
    }
    if family == NIGHT_VOLUME_BURST:
        metrics["night_sessions_available"] = len(nights)
        metrics["night_rows_dropped"] = night_rows_dropped
    metrics.update(signal_counters)
    overnight_exposure = not (family in {NIGHT_VOLUME_BURST, OPTION_IV_SPREAD} and int(parameters["holding_trading_days"]) == 1)
    information_cutoff = {
        TURN_OF_MONTH: "trading_calendar_known_before_session",
        PRE_HOLIDAY: "trading_calendar_known_before_session",
        PUT_CALL_EXTREME: "put_call_report_dated_prior_trading_day_percentile_over_prior_reports_only",
        NIGHT_VOLUME_BURST: "completed_night_session_of_prior_trading_day_percentile_over_prior_nights_only",
        BASIS_DEVIATION: "prior_trading_day_1330_futures_minus_index_close_percentile_over_prior_deviations_only",
        OPTION_IV_SPREAD: "prior_trading_day_option_and_futures_day_close_z_over_prior_spreads_only",
        CHANNEL_BREAKOUT: "prior_trading_day_close_against_channel_of_strictly_earlier_day_rows",
    }[family]
    return {
        "metrics": metrics,
        "parameters": {**parameters, "cost_points_per_side": cost, "point_value_twd": point_value},
        "round_trip_log": trades,
        "truncated_round_trip_log": truncated_trades,
        "period_log": periods,
        "sample": {
            "start": evaluation_start.isoformat(),
            "end": evaluation_end.isoformat(),
            "observations": sum(evaluation_start <= row["date"] <= evaluation_end for row in rows),
        },
        "integrity": {
            "regime_gate_configured": False,
            "entry_uses_execution_session_open": True,
            "signal_information_cutoff": information_cutoff,
            "future_observations_used": 0,
            "stop_evaluated_on_daily_extremes": True,
            "closed_gap_fill": "session_open",
            "same_day_stop_and_fixed_exit_resolution": "stop_first",
            "overnight_exposure": overnight_exposure,
            "position_after_window": 0,
            "evaluation_end_truncation": "planned_exit_beyond_window_held_in_period_log_excluded_from_metrics",
            "undecidable_rows_flagged": UNDECIDABLE_FLAG,
        },
        "warnings": [
            "Research-only engine; it is unavailable to Agent Signal and Go Runtime trading paths",
            "Daily OHLC stop evaluation is a conservative proxy; intrabar path is unknown",
            "Put/Call official files carry no publication time; results are exploratory only",
            "Pre-holiday closures are read from the day-session calendar of the data itself; a missing data day is indistinguishable from a closure",
            "Night volume burst uses the daily after-market row of the prior trading date (open, close, volume), not minute bars",
            "Basis deviation pairs the FinMind tick-derived 13:30 minute close with the TAIEX price-index close; exploratory only",
            "Option IV spread uses option day closes that carry no last-trade time; a close may be stale relative to the futures close",
            "Channel breakout reads the TX front series across rolls, so roll price jumps enter the channel; exits are forced by the expiry-safety rule before any roll",
        ],
    }
