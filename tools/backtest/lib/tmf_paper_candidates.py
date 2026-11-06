"""Frozen TMF execution studies and causal signals for the day candidates.

Signal calculations are shared with the original TX research. Historical fills
use TMF bars and expose their timestamp/price proxy; no result grants trading.
The study (`evaluate`) and the Paper signal (`evaluate_daily_open_signal`) both
decide through the registered `strategy_api` strategy below.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
import math
from typing import Any
from zoneinfo import ZoneInfo

from . import strategy_api
from .government_bank_support_intraday import government_support_signal
from .opening_vwap_acceptance_intraday import opening_vwap_values, OpeningVwapAcceptanceIntradayError
from .securities_lending_fee_crowding import _signal_dates, SecuritiesLendingFeeCrowdingError

TAIPEI = ZoneInfo("Asia/Taipei")
BEAR = "tmf-bear-opening-vwap-paper"
BANK = "tmf-government-bank-support-paper"
FEE = "tmf-securities-lending-fee-paper"
# S3 (research batch 12): four strictly falling completed TX day closes of one
# contract → TMF long the next day. No Regime gate and no auxiliary data.
STREAK = "tmf-three-down-days-paper"
ENGINES = {BEAR, BANK, FEE, STREAK}
DATA_GAP_REASONS = {"signal_history_missing", "regime_data_missing", "regime_data_invalid", "auxiliary_data_missing", "auxiliary_data_invalid", "auxiliary_history_insufficient", "opening_window_incomplete", "opening_window_invalid", "signal_history_invalid"}
SIGNAL_RULES = {
    BEAR: {"source_product": "TX", "source_contract": "TXFR1", "regime_lag_trading_days": 1, "observation_start": "08:46", "observation_end": "09:15", "bar_count": 30, "price": "HLC3", "weight": "volume", "comparison": "close_strictly_below_vwap", "regime_direction": "Bear"},
    BANK: {"source_product": "TX", "auxiliary_product": "TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT", "regime_lag_trading_days": 2, "require_positive_government_net_buy": True, "require_negative_tx_signal_day": True, "regime_direction": "Sideway", "regime_volatility": ["Low", "Normal"]},
    STREAK: {"source_product": "TX", "consecutive_lower_closes": 3, "same_contract_required": True, "comparison": "close_strictly_below_previous_close"},
    FEE: {"source_product": "TX", "auxiliary_product": "TAIWAN-SECURITIES-LENDING-ALL", "regime_lag_trading_days": 2, "minimum_unique_security_count": 100, "reference_observations": 252, "minimum_prior_observations": 126, "upper_percentile": 0.70, "percentile_method": "nearest_rank", "regime_direction": "Sideway", "regime_volatility": ["Low", "Normal"]},
}
EXECUTION = {
    "product": "TMF", "session": "day", "maximum_contracts": 1,
    "protective_stop_points": 380, "stress_round_trip_cost_twd": 160,
    "maximum_planned_loss_twd": 3960, "exit_at": "13:43",
    "exit_price_proxy": "13:42_bar_close_or_prior_causal_stop",
    "minute_timestamp_assumption": "source_minute_end_label",
    "maximum_execution_calendar_gap_days": 4, "minimum_trading_days_to_expiry": 3,
}


class PaperCandidateError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def execution_contract(engine: str) -> dict[str, Any]:
    if engine not in ENGINES:
        raise PaperCandidateError("paper_candidate_engine_invalid", "Unknown frozen Paper candidate")
    return {**EXECUTION, "entry_at": "09:16" if engine == BEAR else "08:47", "entry_price_bar_label": "09:17" if engine == BEAR else "08:48"}


def validate_subject(hypothesis: dict[str, Any], config: dict[str, Any]) -> None:
    engine = hypothesis.get("engine_id")
    sample = hypothesis.get("sample_plan", {})
    try:
        sample_dates = {key: date.fromisoformat(str(sample[key])) for key in ("data_start", "signal_data_start", "auxiliary_start", "evaluation_start", "evaluation_end")}
        dates_valid = sample_dates["signal_data_start"] <= sample_dates["data_start"] <= sample_dates["evaluation_start"] <= sample_dates["evaluation_end"] and sample_dates["auxiliary_start"] <= sample_dates["evaluation_end"]
    except (KeyError, ValueError, TypeError):
        dates_valid = False
    if (engine not in ENGINES or hypothesis.get("execution_contract") != execution_contract(engine)
            or hypothesis.get("parameters") != SIGNAL_RULES[engine]
            or hypothesis.get("market") != {"product": "TMF", "session": "day", "signal_product": "TX"}
            or config.get("engine_id") != engine or config.get("product") != "TMF" or config.get("session") != "day"
            or config.get("status") != "frozen" or config.get("mode") != "research" or config.get("point_value_twd") != 10
            or config.get("cost_points_per_side") not in (6, 8) or isinstance(config.get("cost_points_per_side"), bool)
            or config.get("parameter_search") != "forbidden"
            or hypothesis.get("parameter_search") != "forbidden" or not dates_valid
            or str(config.get("signal_data_start_date")) != str(sample.get("signal_data_start"))
            or str(config.get("auxiliary_start_date")) != str(sample.get("auxiliary_start"))
            or str(config.get("start_date")) != str(sample.get("data_start"))
            or str(config.get("evaluation_start_date")) != str(sample.get("evaluation_start"))
            or str(config.get("end_date")) != str(sample.get("evaluation_end"))
            or str(config.get("evaluation_end_date")) != str(sample.get("evaluation_end"))):
        raise PaperCandidateError("paper_candidate_contract_invalid", "The TMF study differs from its frozen execution/sample contract")


def _bars_by_time(day: str, value: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for bar in (value or {}).get("bars", []):
        at = datetime.fromisoformat(str(bar["timestamp"]))
        if at.tzinfo is None or at.second or at.microsecond or at.astimezone(TAIPEI).date().isoformat() != day:
            raise PaperCandidateError("paper_candidate_minute_date_invalid", "Minute evidence has no matching explicit trading date/timezone")
        key = at.astimezone(TAIPEI).strftime("%H:%M")
        if key in result:
            raise PaperCandidateError("paper_candidate_minute_duplicate", "Duplicate minute evidence")
        result[key] = bar
    return result


def causal_signal(engine: str, trading_day: str, tx_series: list[dict[str, Any]], regime_tags: list[dict[str, Any]], auxiliary_rows: list[dict[str, Any]], tx_minutes: dict[str, Any] | None = None, *, observed_at: datetime | None = None) -> dict[str, Any]:
    """Return the frozen raw signal, excluding every future daily observation."""
    execution_contract(engine)
    day = date.fromisoformat(trading_day)
    prior = [row for row in tx_series if date.fromisoformat(str(row["date"])) < day]
    dates = [str(row["date"]) for row in prior]
    if dates != sorted(set(dates)):
        raise PaperCandidateError("paper_candidate_daily_order_invalid", "Daily signal observations must be unique and increasing")
    if not prior:
        return {"side": "cash", "reason": "signal_history_missing"}
    signal = prior[-1]
    signal_date = str(signal["date"])
    if (day - date.fromisoformat(signal_date)).days > 4:
        return {"side": "cash", "reason": "signal_calendar_gap"}
    if engine == STREAK:
        return _streak_signal(prior, signal_date)
    regime_date = signal_date if engine == BEAR else str(prior[-2]["date"]) if len(prior) >= 2 else ""
    tags = {str(tag.get("date")): tag for tag in regime_tags}
    if len(tags) != len(regime_tags):
        raise PaperCandidateError("paper_candidate_regime_duplicate", "Duplicate regime dates")
    regime = tags.get(regime_date, {})
    result = {"side": "cash", "reason": "signal_not_triggered", "signal_date": signal_date, "regime_information_date": regime_date}
    if not regime:
        return {**result, "reason": "regime_data_missing"}
    if regime.get("direction") not in {"Bull", "Bear", "Sideway", "uncertain"} or regime.get("volatility") not in {"Low", "Normal", "High", "uncertain"}:
        return {**result, "reason": "regime_data_invalid"}
    if engine == BEAR:
        result["signal_date"] = trading_day
        result["daily_reference_date"] = signal_date
        if regime.get("direction") != "Bear" or regime.get("volatility") not in {"Low", "Normal", "High"}:
            return {**result, "reason": "prior_regime_not_applicable"}
        cutoff = datetime.combine(day, time(9, 15), tzinfo=TAIPEI)
        if observed_at is None or observed_at.tzinfo is None or observed_at < cutoff:
            return {**result, "reason": "opening_window_not_complete"}
        bars = _bars_by_time(trading_day, tx_minutes)
        keys = [(datetime.combine(day, time(8, 46)) + timedelta(minutes=i)).strftime("%H:%M") for i in range(30)]
        if any(key not in bars for key in keys):
            return {**result, "reason": "opening_window_incomplete"}
        try:
            values = opening_vwap_values([bars[key] for key in keys])
        except OpeningVwapAcceptanceIntradayError:
            return {**result, "reason": "opening_window_invalid"}
        if values is None:
            return {**result, "reason": "zero_opening_volume"}
        if values is not None:
            vwap, closing = values
            result.update(opening_vwap=vwap, signal_close=closing)
            if closing < vwap:
                result.update(side="short", reason="prior_bear_opening_vwap_acceptance")
    elif engine == BANK:
        eligible = [row for row in auxiliary_rows if str(row.get("date")) <= signal_date]
        rows = {str(row.get("date")): row for row in eligible}
        if len(rows) != len(eligible):
            raise PaperCandidateError("paper_candidate_auxiliary_duplicate", "Duplicate government support dates")
        if signal_date not in rows:
            return {**result, "reason": "auxiliary_data_missing"}
        try:
            values = [float(rows[signal_date]["net_buy_amount_twd"]), float(signal["open"]), float(signal["close"])]
            if any(not math.isfinite(value) for value in values) or min(values[1:]) <= 0:
                raise ValueError("invalid signal price or support")
        except (KeyError, TypeError, ValueError, OverflowError):
            return {**result, "reason": "auxiliary_data_invalid"}
        if government_support_signal(signal, rows.get(signal_date), regime):
            result.update(side="long", reason="prior_sideway_government_support_rebound")
    else:
        rows = [row for row in auxiliary_rows if str(row.get("date")) <= signal_date]
        current = next((row for row in rows if str(row.get("date")) == signal_date), None)
        if current is None:
            return {**result, "reason": "auxiliary_data_missing"}
        try:
            dates = _signal_dates(rows, minimum_unique=100, reference_observations=252, minimum_prior=126, upper_percentile=0.70)
            prior_count = sum(str(row.get("date")) < signal_date and int(row["unique_security_count"]) >= 100 for row in rows)
        except (SecuritiesLendingFeeCrowdingError, KeyError, TypeError, ValueError, OverflowError):
            return {**result, "reason": "auxiliary_data_invalid"}
        if int(current["unique_security_count"]) < 100:
            return {**result, "reason": "fee_day_below_coverage_threshold"}
        if prior_count < 126:
            return {**result, "reason": "auxiliary_history_insufficient"}
        if signal_date in dates and regime.get("direction") == "Sideway" and regime.get("volatility") in {"Low", "Normal"}:
            result.update(side="long", reason="prior_sideway_lending_fee_rebound")
    return result


def _streak_signal(prior: list[dict[str, Any]], signal_date: str) -> dict[str, Any]:
    """S3: the last four completed TX day rows share one contract and each close
    is strictly below the one before. Only rows before the trading day are used."""
    count = SIGNAL_RULES[STREAK]["consecutive_lower_closes"]
    result = {"side": "cash", "reason": "signal_not_triggered", "signal_date": signal_date, "regime_information_date": None}
    window = prior[-(count + 1):]
    if len(window) < count + 1:
        return {**result, "reason": "signal_history_missing"}
    if len({str(row.get("contract", "")) for row in window}) != 1 or not str(window[-1].get("contract", "")):
        return {**result, "reason": "signal_contract_changed"}
    try:
        closes = [float(row["close"]) for row in window]
    except (KeyError, TypeError, ValueError, OverflowError):
        return {**result, "reason": "signal_history_invalid"}
    if any(not math.isfinite(value) or value <= 0 for value in closes):
        return {**result, "reason": "signal_history_invalid"}
    result["signal_closes"] = closes
    if all(later < earlier for earlier, later in zip(closes, closes[1:])):
        result.update(side="long", reason="three_lower_tx_closes")
    return result


class _Candidate:
    """The frozen candidate behind the shared strategy interface."""

    def __init__(self, engine: str):
        self.engine_id = engine

    def validate(self, strategy: dict[str, Any], config: dict[str, Any]) -> None:
        validate_subject(strategy, config)

    def execution(self) -> strategy_api.ExecutionContract:
        return strategy_api.ExecutionContract.from_mapping(execution_contract(self.engine_id))

    def view(self, trading_day: date, *, tx_series: list[dict[str, Any]], regime_tags: list[dict[str, Any]], auxiliary_rows: list[dict[str, Any]], tx_minutes: dict[str, Any] | None = None) -> strategy_api.CausalView:
        return strategy_api.CausalView(
            self.execution().decision_at(trading_day),
            daily={"tx": tx_series, "regime": regime_tags, "auxiliary": auxiliary_rows},
            minutes={"tx": tx_minutes or {}},
        )

    def decide(self, view: strategy_api.CausalView) -> strategy_api.Intent:
        try:
            signal = causal_signal(self.engine_id, view.trading_day.isoformat(), view.daily("tx"), view.daily("regime"), view.daily("auxiliary"), view.minutes("tx"), observed_at=view.decision_at)
        except strategy_api.StrategyApiError as exc:
            raise PaperCandidateError("paper_candidate_" + exc.code, exc.message) from exc
        return strategy_api.Intent(signal.pop("side"), signal.pop("reason"), signal)


STRATEGIES = {engine: strategy_api.register(_Candidate(engine)) for engine in sorted(ENGINES)}


def evaluate(*, hypothesis: dict[str, Any], config: dict[str, Any], tx_series: list[dict[str, Any]], tmf_series: list[dict[str, Any]], regime_tags: list[dict[str, Any]], auxiliary_rows: list[dict[str, Any]], tmf_minutes: list[dict[str, Any]], tx_minutes: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    validate_subject(hypothesis, config)
    engine = hypothesis["engine_id"]
    strategy = STRATEGIES[engine]
    contract = strategy.execution()
    actual = {str(row["date"]): row for row in tmf_minutes}
    signal_minutes = {str(row["date"]): row for row in tx_minutes or []}
    if len(actual) != len(tmf_minutes) or len(signal_minutes) != len(tx_minutes or []):
        raise PaperCandidateError("paper_candidate_duplicate_session", "Duplicate historical minute session")
    trades, periods, missing, missing_signal = [], [], 0, 0
    for i, row in enumerate(tmf_series):
        day = str(row["date"])
        if not str(config["evaluation_start_date"]) <= day <= str(config["evaluation_end_date"]):
            continue
        signal = strategy.decide(strategy.view(date.fromisoformat(day), tx_series=tx_series, regime_tags=regime_tags, auxiliary_rows=auxiliary_rows, tx_minutes=signal_minutes)).record()
        if signal["reason"] in DATA_GAP_REASONS:
            missing_signal += 1
        if signal["side"] != "cash":
            prior = tmf_series[i - 1] if i > 0 else {}
            if not prior or prior.get("contract") != row.get("contract") or any(item.get("trading_days_to_last_trading_day") is None or int(item["trading_days_to_last_trading_day"]) <= 3 for item in (prior, row)):
                signal = {**signal, "side": "cash", "reason": "contract_or_expiry_ineligible"}
            else:
                try:
                    fill = strategy_api.day_flat_fixed_stop_fill(day, actual.get(day), signal["side"], contract, float(config["cost_points_per_side"]), point_value_twd=config["point_value_twd"])
                except strategy_api.StrategyApiError as exc:
                    raise PaperCandidateError("paper_candidate_" + exc.code, exc.message) from exc
                if fill is None:
                    missing += 1
                    signal = {**signal, "side": "cash", "reason": "execution_minutes_missing"}
                else:
                    trades.append({**fill, "signal_date": signal["signal_date"], "regime_information_date": signal["regime_information_date"], "held_contract": prior["contract"]})
        periods.append({"execution_date": day, **signal})
    values = [item["net_pnl_points"] for item in trades]
    total, best = sum(values), max(values) if values else None
    return {"metrics": {"round_trips": len(trades), "long_round_trips": sum(item["direction"] == "long" for item in trades), "short_round_trips": sum(item["direction"] == "short" for item in trades), "net_pnl_points": total, "gross_pnl_points": sum(item["gross_pnl_points"] for item in trades), "total_cost_points": sum(item["cost_points"] for item in trades), "largest_winner_pnl_points": best, "net_without_largest_winner_points": total - best if best is not None else None, "end_of_day_open_positions": 0}, "round_trip_log": trades, "period_log": periods, "integrity": {"missing_execution_sessions": missing, "missing_signal_sessions": missing_signal, "future_signal_observations_used": 0, "execution_product": "TMF"}, "warnings": ["TMF minute execution study; source minute-end labels and pre-deadline close are declared historical fill proxies, not guaranteed live fill prices. Original TX signal/regime lag is retained. No trading or qualification authority."]}


def evaluate_daily_open_signal(*, strategy: dict[str, Any], config: dict[str, Any], as_of: date, previous_trading_date: date, tx_series: list[dict[str, Any]], tmf_series: list[dict[str, Any]], regime_tags: list[dict[str, Any]], auxiliary_rows: list[dict[str, Any]], execution_metadata: dict[str, Any]) -> dict[str, Any]:
    """Prospective Gov/Fee/S3 signal using the same causal rule as the study.

    Execution identity is required; a directional opening-gap filter is not
    part of these frozen strategies and is deliberately absent.
    """
    engine = strategy.get("engine_id")
    if (engine not in {BANK, FEE, STREAK} or strategy.get("parameters") != SIGNAL_RULES[engine]
            or strategy.get("execution_contract") != execution_contract(engine)
            or config.get("engine_id") != engine or config.get("status") != "frozen"
            or config.get("product") != "TMF" or config.get("session") != "day"
            or config.get("point_value_twd") != 10 or config.get("cost_points_per_side") != 6):
        raise PaperCandidateError("paper_candidate_signal_contract_invalid", "Prospective signal differs from the frozen research/execution rules")
    result = {"as_of": as_of.isoformat(), "raw_signal": "flat", "effective_session": "day", "decision_reason": "signal_not_triggered", "uses_execution_day_close": False, "end_of_day_flat": True}
    prior_tmf = [row for row in tmf_series if str(row.get("date", "")) < as_of.isoformat()]
    prior_tx = [row for row in tx_series if str(row.get("date", "")) < as_of.isoformat()]
    if not prior_tmf or not prior_tx or any(str(rows[-1].get("date")) != previous_trading_date.isoformat() for rows in (prior_tmf, prior_tx)):
        return {**result, "decision_reason": "previous_completed_session_missing"}
    contract = str(prior_tmf[-1].get("contract", ""))
    try:
        valid_contract = len(contract) == 6 and date(int(contract[:4]), int(contract[4:]), 1).strftime("%Y%m") == contract
    except ValueError:
        valid_contract = False
    expiry = execution_metadata.get("trading_days_to_last_trading_day")
    if (not valid_contract or execution_metadata.get("date") != as_of.isoformat() or execution_metadata.get("near_contract") != contract
            or not execution_metadata.get("verified_last_trading_day") or type(expiry) is not int or expiry <= EXECUTION["minimum_trading_days_to_expiry"]):
        return {**result, "decision_reason": "execution_contract_or_expiry_ineligible"}
    strategy_impl = STRATEGIES[engine]
    signal = strategy_impl.decide(strategy_impl.view(as_of, tx_series=tx_series, regime_tags=regime_tags, auxiliary_rows=auxiliary_rows)).record()
    result.update(decision_reason=signal["reason"], signal_date=signal.get("signal_date"), historical_regime_information_date=signal.get("regime_information_date"))
    if signal["side"] != "cash":
        result.update(raw_signal=signal["side"], execution_binding={"execution_date":as_of.isoformat(),"contract":contract}, selected_contract=contract, protective_stop_distance_points=EXECUTION["protective_stop_points"], maximum_round_trips_per_day=1)
    return result
