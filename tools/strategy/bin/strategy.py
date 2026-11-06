#!/usr/bin/env python3
"""Strategy Tool CLI：管理不可變 Strategy Library。"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import uuid
from datetime import date, datetime
from contextlib import contextmanager
from functools import wraps
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

try:
    import yaml
except ImportError:
    yaml = None


TOOL_NAME = "strategy"
TAIPEI = ZoneInfo("Asia/Taipei")
ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.common.cli_contract import make_envelope as common_make_envelope
from tools.ops.lib.provisional_paper import assess_provisional_admission, ProvisionalPaperError
from tools.common.cli_execution import (
    CliExecutionError,
    run_json_cli,
)

LIBRARY = ROOT / "strategies" / "library"
STATE_ROOT = ROOT / "strategies" / "state"
BACKTEST_ROOT = ROOT / "workspace" / "backtests" / "runs"
VALIDATION_ROOT = ROOT / "workspace" / "validation" / "results"
SIGNAL_ROOT = ROOT / "workspace" / "signals"
LIVE_READINESS_VERIFIED_ROOT = ROOT / "workspace" / "live-readiness" / "verified"
LIVE_RECOMMENDATION_ROOT = ROOT / "workspace" / "validation" / "live-recommendations"
BACKTEST_CLI = ROOT / "tools" / "backtest" / "bin" / "backtest.py"
IDENTIFIER = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")
VERSION = re.compile(r"^\d+\.\d+\.\d+$")
SHA256 = re.compile(r"^[a-f0-9]{64}$")
SUPPORTED_ENGINE_IDS = {
    "tmf-government-bank-support-paper",
    "tmf-securities-lending-fee-paper",
    "tmf-three-down-days-paper",
    "tx-trend-following",
    "tx-sideway-mean-reversion",
    "tx-sideway-confirmed-reversion",
    "tx-high-volatility-breakout",
    "tx-term-structure-carry",
    "tx-directional-carry",
    "tx-prior-day-carry-intraday",
    "tx-prior-day-price-shock-intraday-reversal",
    "tx-prior-day-session-feature-intraday",
    "tx-foreign-positioning-global-intraday",
    "tx-day-price-shock-night-reversal",
    "tx-day-price-shock-cross-session-reversal",
    "tx-taiwan-foreign-trust-disagreement-sideway-reversal-intraday",
    "tx-taiwan-total-turnover-participation-bull-continuation-intraday",
    "tx-prior-day-failed-breakout-sideway-reversal-intraday",
    "tx-prior-day-range-contraction-sideway-reversal-intraday",
    "tx-twse-sector-five-day-leadership-sideway-continuation-intraday",
    "tmf-twse-sector-relative-strength-sideway-reversal-intraday",
    "txo-oi-strike-magnet-sideway-reversion-intraday",
    "tx-taiwan-securities-lending-fee-crowding-sideway-rebound-intraday",
    "tx-daily-event-multiday",
    "tx-day-session-short-intraday",
}
DAILY_EVENT_MULTIDAY_CONSTRAINTS = {
    "protective_stop_points > 0",
    "minimum_trading_days_to_expiry >= 1",
    "maximum_contracts == 1",
    "entry at the day-session open of the event day; exit at the day-session close of the last planned holding day or at the protective stop",
    "contract roll inside the planned window or unverified expiry maps to cash",
    "no add-on and no re-entry while a position is held",
    "market regime is recorded only and never gates entry",
}
# D1 (research batch 8): a day-lane short with its own frozen entry and exit
# minutes; the day lane's 13:43 flatten is only its backstop.
DAY_SESSION_SHORT_CONSTRAINTS = {
    "protective_stop_points > 0",
    "maximum_contracts == 1",
    "short only, one entry per trading date at the 09:01 minute and no catch-up order",
    "exit at the frozen exit minute or at the protective stop; never held overnight",
    "signal and execution day contract must match",
    "market regime is recorded only and never gates entry",
}
DAY_SESSION_SHORT_EXIT_SCHEDULE = {
    "entry_at": "09:01",
    "exit_at": "13:40",
    "settlement_exit_at": "13:25",
    "backstop_exit_at": "13:43",
    "protective_stop_poll_seconds": 60,
}
MULTI_DAY_REGIME_POLICIES = {"ignore_after_entry", "exit_outside_held_regimes"}
MULTI_DAY_MAXIMUM_HOLDING_TRADING_DAYS = 20
MULTI_DAY_EXIT_SCHEDULE = {
    "holding_clock": "day_session_end_ages_clock",
    "exit_at": "next_open_session_poll_after_clock_expiry",
    "protective_stop_poll_seconds": 60,
}
TX_DIRECTIONAL_CARRY_CONSTRAINTS = {
    "lower_entry_percentile < lower_exit_percentile < upper_exit_percentile < upper_entry_percentile",
    "lower_entry_percentile + upper_entry_percentile = 1",
    "lower_exit_percentile + upper_exit_percentile = 1",
    "minimum_reference_observations <= reference_observations",
    "minimum_trading_days_to_expiry >= 1",
    "所有滾動分位只使用訊號日前合格觀察",
    "每日只能持有單一明確 near 契約，不以主力契約替換持有契約",
}
PRIOR_DAY_INTRADAY_CONSTRAINTS = {
    "lower_entry_percentile < upper_entry_percentile",
    "lower_entry_percentile + upper_entry_percentile = 1",
    "minimum_reference_observations <= reference_observations",
    "minimum_trading_days_to_expiry >= 1",
    "所有滾動分位只使用訊號日前合格觀察",
    "每筆部位只存在於下一個完整日盤，日盤收盤後部位必須為零",
    "日內損益只使用訊號日明確 near 契約在執行日的 open 與 close",
}
PRICE_SHOCK_INTRADAY_CONSTRAINTS = {
    "0 < shock_percentile < 1",
    "minimum_reference_observations <= reference_observations",
    "atr_lookback >= 2",
    "minimum_true_range_atr_ratio > 0",
    "minimum_trading_days_to_expiry >= 1",
    "衝擊分位與ATR只使用訊號日前合格觀察",
    "正報酬衝擊映射次日日盤空單，負報酬衝擊映射次日日盤多單",
    "執行日契約改變或到期不安全時維持現金",
    "每筆部位只存在於下一個完整日盤，日盤收盤後部位必須為零",
    "日內損益只使用訊號日明確 near 契約在執行日的 open 與 close",
}
DAY_FLAT_FEATURE_CONSTRAINTS = {
    "signal_family in {prior_return, close_location, volume_confirmed_return}",
    "signal_direction in {continuation, reversal}",
    "0 < entry_percentile < 1",
    "minimum_reference_observations <= reference_observations",
    "volume_lookback >= 2",
    "minimum_volume_ratio >= 1",
    "minimum_trading_days_to_expiry >= 1",
    "all rolling references exclude the signal day and future observations",
    "execution contract change or unsafe expiry results in cash",
    "each position exists only from next complete day-session open to close",
    "intraday pnl uses only the signal-day explicit near contract on execution-day open and close",
}
FOREIGN_POSITIONING_INTRADAY_CONSTRAINTS = {
    "mechanism == foreign_options_agreement_only",
    "all positioning, gap, and stop references precede the execution day",
    "foreign futures position and change must agree",
    "foreign options must confirm the same direction",
    "Go Runtime evaluates the opening gap using the completed 08:46 minute bar",
    "missing or stale evidence, contract mismatch, or unsafe expiry results in cash",
    "maximum_round_trips_per_day == 1",
    "end_of_day_flat == true",
}
PRICE_SHOCK_NIGHT_CONSTRAINTS = {
    "0 < shock_percentile < 1",
    "minimum_reference_observations <= reference_observations",
    "atr_lookback >= 2",
    "minimum_true_range_atr_ratio > 0",
    "minimum_trading_days_to_expiry >= 1",
    "衝擊分位與ATR只使用訊號日前合格觀察",
    "正報酬衝擊映射同一交易日夜盤空單，負報酬衝擊映射同一交易日夜盤多單",
    "日盤與夜盤明確near契約不同或到期不安全時維持現金",
    "每筆部位只存在於同一交易日夜盤，次日05:00夜盤收盤後部位必須為零",
    "夜盤損益只使用訊號日明確 near 契約在同一交易日夜盤的 open 與 close",
}
PRICE_SHOCK_CROSS_SESSION_CONSTRAINTS = {
    "0 < shock_percentile < 1",
    "minimum_reference_observations <= reference_observations",
    "atr_lookback >= 2",
    "minimum_true_range_atr_ratio > 0",
    "minimum_trading_days_to_expiry >= 1",
    "protective_stop_points > 0",
    "衝擊分位與ATR只使用訊號日前合格觀察",
    "正報酬衝擊映射同一交易日夜盤空單，負報酬衝擊映射同一交易日夜盤多單",
    "訊號日夜盤與下一完整日盤必須使用同一明確near契約",
    "下一日曆日不是交易日、契約改變或到期不安全時維持現金",
    "05:00至08:45停損不可執行，跳空穿越停損時以下一日盤open保守成交",
    "每筆部位自夜盤15:00持有，最晚於下一完整日盤13:45歸零",
    "損益分列夜盤、閉市跳空與下一日盤，且不得替換或補值持有契約",
}


class CliError(Exception):
    def __init__(self, code: int, error_code: str, message: str) -> None:
        super().__init__(message)
        self.exit_code = code
        self.error_code = error_code
        self.message = message


class Parser(argparse.ArgumentParser):
    def error(self, _: str) -> None:
        raise CliError(2, "invalid_input", "命令參數無效")


def now() -> str:
    return datetime.now(TAIPEI).isoformat()


def canonical_sha256(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def research_coverage_profile(candidate: dict[str, Any]) -> dict[str, Any]:
    """建立與 Backtest coverage 相同的、不可被 Evidence 欄位影響的輸入指紋。"""
    market = candidate.get("market")
    regime_spec = candidate.get("regime_spec")
    eligibility = candidate.get("regime_eligibility")
    coverage = candidate.get("research_coverage")
    if (
        not isinstance(market, dict)
        or not isinstance(market.get("product"), str)
        or not isinstance(regime_spec, dict)
        or not all(regime_spec.get(field) for field in ("id", "version", "path"))
        or not isinstance(eligibility, dict)
        or not isinstance(eligibility.get("applicable"), list)
        or not eligibility["applicable"]
        or not isinstance(coverage, dict)
    ):
        raise CliError(
            2,
            "research_coverage_incomplete",
            "Candidate 缺少 Regime 覆蓋率預檢所需欄位",
        )
    minimum = coverage.get("minimum_eligible_regime_observations")
    if (
        not isinstance(minimum, int)
        or isinstance(minimum, bool)
        or minimum < 12
    ):
        raise CliError(
            2,
            "research_coverage_minimum_invalid",
            "最低適用 Regime 觀察數必須是至少 12 的整數",
        )
    regime_attribution_lag = candidate.get("regime_attribution_lag")
    allowed_regime_lags = (None, "prior_completed_day")
    if candidate.get("engine_id") == "txo-oi-strike-magnet-sideway-reversion-intraday":
        allowed_regime_lags = (*allowed_regime_lags, "prior_complete_day")
    if regime_attribution_lag not in allowed_regime_lags:
        raise CliError(
            2,
            "research_coverage_regime_lag_invalid",
            "Regime 覆蓋率只接受當日或前一完成日標籤",
        )
    profile = {
        "research_coverage_schema_version": 1,
        "engine_id": candidate.get("engine_id"),
        "product": market["product"].upper(),
        "regime_spec": {
            "id": regime_spec["id"],
            "version": str(regime_spec["version"]),
            "path": regime_spec["path"],
        },
        "regime_eligibility": eligibility,
        "minimum_eligible_regime_observations": minimum,
    }
    if candidate.get("engine_id") == "txo-oi-strike-magnet-sideway-reversion-intraday":
        parameters = candidate.get("parameters")
        event_filter = coverage.get("event_filter")
        expected_parameters = {
            "option_session": "position",
            "monthly_contract_only": True,
            "expiry_calendar_days": {"minimum": 5, "maximum": 20},
            "require_call_and_put_same_strike": True,
            "minimum_distinct_strikes": 10,
            "strike_open_interest_formula": "call_plus_put",
            "dominant_strike_rule": "unique_maximum_combined_open_interest",
            "minimum_absolute_distance_fraction": 0.005,
            "minimum_trading_days_to_expiry": 3,
            "maximum_calendar_gap_days": 4,
            "protective_stop_points": 380,
        }
        expected_eligibility = [
            {
                "direction": "Sideway",
                "volatility": ["Low", "Normal"],
                "allowed_positions": ["long", "short"],
            }
        ]
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = (
            [
                {
                    "name": item.get("name"),
                    "start": str(item.get("start")),
                    "end": str(item.get("end")),
                }
                for item in windows
            ]
            if isinstance(windows, list) and all(isinstance(item, dict) for item in windows)
            else None
        )
        recent_minimums = (
            event_filter.get("minimum_recent_window_events")
            if isinstance(event_filter, dict)
            else None
        )
        if (
            parameters != expected_parameters
            or eligibility.get("applicable") != expected_eligibility
            or not isinstance(event_filter, dict)
            or event_filter.get("minimum_total_events") != minimum
            or event_filter.get("minimum_long_events") != 30
            or event_filter.get("minimum_short_events") != 30
            or recent_minimums != {"recent_oos_1": 40, "recent_oos_2": 40}
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows]
            != ["recent_oos_1", "recent_oos_2"]
            or any(
                date.fromisoformat(item["start"]) > date.fromisoformat(item["end"])
                for item in normalized_windows
            )
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "TXO OI strike-magnet Coverage 必須固定月契約、唯一 magnet、Sideway 多空與近期門檻",
            )
        profile["parameters"] = expected_parameters
        profile["event_filter"] = {
            "minimum_total_events": minimum,
            "minimum_long_events": 30,
            "minimum_short_events": 30,
            "minimum_recent_window_events": dict(recent_minimums),
            "recent_windows": normalized_windows,
        }
    if candidate.get("engine_id") == "tx-taiwan-securities-lending-fee-crowding-sideway-rebound-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
            "source_product": "TAIWAN-SECURITIES-LENDING-ALL",
            "stock_id_pattern": "^[1-9][0-9]{3}$",
            "minimum_unique_security_count": 100,
            "per_stock_fee_aggregation": "volume_weighted_mean",
            "daily_market_fee_aggregation": "cross_sectional_median",
            "transaction_type_filter": "none",
            "reference_observations": 252,
            "minimum_prior_observations": 126,
            "upper_percentile": 0.70,
            "percentile_method": "nearest_rank",
            "threshold_comparison": "at_or_above",
            "maximum_execution_calendar_gap_days": 4,
            "protective_stop_points": 380,
            "direction_alignment": "Sideway_Low_Normal_long",
        }
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = (
            [
                {"name": item.get("name"), "start": str(item.get("start")), "end": str(item.get("end"))}
                for item in windows
            ]
            if isinstance(windows, list) and all(isinstance(item, dict) for item in windows)
            else None
        )
        minimum_each_window = event_filter.get("minimum_events_each_recent_window") if isinstance(event_filter, dict) else None
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or event_filter.get("minimum_long_events") != minimum
            or event_filter.get("minimum_short_events") != 0
            or not isinstance(minimum_each_window, int)
            or isinstance(minimum_each_window, bool)
            or minimum_each_window < 1
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows] != ["recent_oos_1", "recent_oos_2"]
            or any(date.fromisoformat(item["start"]) > date.fromisoformat(item["end"]) for item in normalized_windows)
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "借券費率擁擠 Coverage 必須固定費率聚合、Sideway多方與兩段近期門檻",
            )
        profile["event_filter"] = {
            **expected_fixed,
            "minimum_long_events": minimum,
            "minimum_short_events": 0,
            "minimum_events_each_recent_window": minimum_each_window,
            "recent_windows": normalized_windows,
        }
    if candidate.get("engine_id") == "tx-taiwan-foreign-trust-disagreement-sideway-reversal-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
            "institutional_product": "TAIWAN-FOREIGN-TRUST-DISAGREEMENT-BREADTH",
            "disagreement_condition": "disagreement_stock_count > agreement_stock_count",
            "signal_day_tx_return": "nonzero",
            "direction_alignment": "Sideway_reverse_signal_day_return",
        }
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = (
            [
                {
                    "name": item.get("name"),
                    "start": str(item.get("start")),
                    "end": str(item.get("end")),
                }
                for item in windows
            ]
            if isinstance(windows, list)
            and all(isinstance(item, dict) for item in windows)
            else None
        )
        minimum_each_window = (
            event_filter.get("minimum_events_each_recent_window")
            if isinstance(event_filter, dict)
            else None
        )
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or not isinstance(event_filter.get("minimum_long_events"), int)
            or isinstance(event_filter.get("minimum_long_events"), bool)
            or event_filter["minimum_long_events"] < 0
            or not isinstance(event_filter.get("minimum_short_events"), int)
            or isinstance(event_filter.get("minimum_short_events"), bool)
            or event_filter["minimum_short_events"] < 0
            or not isinstance(minimum_each_window, int)
            or isinstance(minimum_each_window, bool)
            or minimum_each_window < 1
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows]
            != ["recent_discovery", "recent_validation"]
            or any(
                date.fromisoformat(item["start"]) > date.fromisoformat(item["end"])
                for item in normalized_windows
            )
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "法人分歧 Coverage 必須固定分歧定義、Sideway 反轉方向與兩段近期事件門檻",
            )
        profile["event_filter"] = {
            **expected_fixed,
            "minimum_long_events": event_filter["minimum_long_events"],
            "minimum_short_events": event_filter["minimum_short_events"],
            "minimum_events_each_recent_window": minimum_each_window,
            "recent_windows": normalized_windows,
        }
    if candidate.get("engine_id") == "tx-taiwan-total-turnover-participation-bull-continuation-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
            "source_product": "TAIWAN-TOP10-TURNOVER-CONCENTRATION",
            "signal_field": "total_turnover_money_twd",
            "reference_observations": 252,
            "minimum_prior_observations": 126,
            "upper_percentile": 0.70,
            "require_positive_tx_signal_day_open_to_close": True,
            "maximum_calendar_gap_days": 4,
            "direction_alignment": "Bull_positive_long_only",
        }
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = (
            [
                {
                    "name": item.get("name"),
                    "start": str(item.get("start")),
                    "end": str(item.get("end")),
                }
                for item in windows
            ]
            if isinstance(windows, list)
            and all(isinstance(item, dict) for item in windows)
            else None
        )
        minimum_recent_window_events = (
            event_filter.get("minimum_recent_window_events")
            if isinstance(event_filter, dict)
            else None
        )
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or event_filter.get("minimum_total_events") != minimum
            or event_filter.get("minimum_long_events") != minimum
            or event_filter.get("minimum_short_events") != 0
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows]
            != ["recent_oos_1", "recent_oos_2"]
            or not isinstance(minimum_recent_window_events, dict)
            or list(minimum_recent_window_events) != ["recent_oos_1", "recent_oos_2"]
            or any(
                not isinstance(value, int)
                or isinstance(value, bool)
                or value < 1
                for value in minimum_recent_window_events.values()
            )
            or any(
                date.fromisoformat(item["start"]) > date.fromisoformat(item["end"])
                for item in normalized_windows
            )
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "Bull 總成交金額 Coverage 必須固定 prior-only 門檻、正向 TX、多方與兩段近期事件門檻",
            )
        profile["event_filter"] = {
            **expected_fixed,
            "minimum_total_events": minimum,
            "minimum_long_events": minimum,
            "minimum_short_events": 0,
            "minimum_recent_window_events": dict(minimum_recent_window_events),
            "recent_windows": normalized_windows,
        }
    if candidate.get("engine_id") == "tx-prior-day-failed-breakout-sideway-reversal-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
            "source_product": "TX",
            "previous_reference_sessions": 1,
            "upper_break_comparison": "signal_high_strictly_greater_than_previous_high",
            "upper_recovery_comparison": "signal_close_less_than_or_equal_to_previous_high",
            "lower_break_comparison": "signal_low_strictly_less_than_previous_low",
            "lower_recovery_comparison": "signal_close_greater_than_or_equal_to_previous_low",
            "exactly_one_failed_side_required": True,
            "require_previous_signal_same_contract": True,
            "maximum_calendar_gap_days": 4,
            "direction_alignment": "Sideway_failed_upper_short_failed_lower_long",
        }
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = (
            [
                {
                    "name": item.get("name"),
                    "start": str(item.get("start")),
                    "end": str(item.get("end")),
                }
                for item in windows
            ]
            if isinstance(windows, list)
            and all(isinstance(item, dict) for item in windows)
            else None
        )
        recent_minimums = (
            event_filter.get("minimum_recent_window_events")
            if isinstance(event_filter, dict)
            else None
        )
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or event_filter.get("minimum_total_events") != minimum
            or not isinstance(event_filter.get("minimum_long_events"), int)
            or isinstance(event_filter.get("minimum_long_events"), bool)
            or event_filter["minimum_long_events"] < 1
            or not isinstance(event_filter.get("minimum_short_events"), int)
            or isinstance(event_filter.get("minimum_short_events"), bool)
            or event_filter["minimum_short_events"] < 1
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows]
            != ["recent_oos_1", "recent_oos_2"]
            or not isinstance(recent_minimums, dict)
            or list(recent_minimums) != ["recent_oos_1", "recent_oos_2"]
            or any(
                not isinstance(value, int)
                or isinstance(value, bool)
                or value < 1
                for value in recent_minimums.values()
            )
            or any(
                date.fromisoformat(item["start"]) > date.fromisoformat(item["end"])
                for item in normalized_windows
            )
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "Sideway 假突破 Coverage 必須固定同契約邊界定義、多空門檻與兩段近期事件門檻",
            )
        profile["event_filter"] = {
            **expected_fixed,
            "minimum_total_events": minimum,
            "minimum_long_events": event_filter["minimum_long_events"],
            "minimum_short_events": event_filter["minimum_short_events"],
            "minimum_recent_window_events": dict(recent_minimums),
            "recent_windows": normalized_windows,
        }
    if candidate.get("engine_id") == "tx-prior-day-range-contraction-sideway-reversal-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
            "source_product": "TX",
            "previous_reference_sessions": 1,
            "contraction_comparison": "signal_range_strictly_less_than_previous_range",
            "positive_body_direction": "short",
            "negative_body_direction": "long",
            "doji_result": "cash",
            "require_reference_signal_execution_same_contract": True,
            "maximum_calendar_gap_days": 4,
            "direction_alignment": "Sideway_contracted_positive_short_negative_long",
        }
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = (
            [
                {
                    "name": item.get("name"),
                    "start": str(item.get("start")),
                    "end": str(item.get("end")),
                }
                for item in windows
            ]
            if isinstance(windows, list)
            and all(isinstance(item, dict) for item in windows)
            else None
        )
        recent_minimums = (
            event_filter.get("minimum_recent_window_events")
            if isinstance(event_filter, dict)
            else None
        )
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or event_filter.get("minimum_total_events") != minimum
            or not isinstance(event_filter.get("minimum_long_events"), int)
            or isinstance(event_filter.get("minimum_long_events"), bool)
            or event_filter["minimum_long_events"] < 1
            or not isinstance(event_filter.get("minimum_short_events"), int)
            or isinstance(event_filter.get("minimum_short_events"), bool)
            or event_filter["minimum_short_events"] < 1
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows]
            != ["recent_oos_1", "recent_oos_2"]
            or not isinstance(recent_minimums, dict)
            or list(recent_minimums) != ["recent_oos_1", "recent_oos_2"]
            or any(
                not isinstance(value, int)
                or isinstance(value, bool)
                or value < 1
                for value in recent_minimums.values()
            )
            or any(
                date.fromisoformat(item["start"]) > date.fromisoformat(item["end"])
                for item in normalized_windows
            )
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "Sideway 區間收縮 Coverage 必須固定同契約兩日區間、反轉方向與近期事件門檻",
            )
        profile["event_filter"] = {
            **expected_fixed,
            "minimum_total_events": minimum,
            "minimum_long_events": event_filter["minimum_long_events"],
            "minimum_short_events": event_filter["minimum_short_events"],
            "minimum_recent_window_events": dict(recent_minimums),
            "recent_windows": normalized_windows,
        }
    if candidate.get("engine_id") == "tx-twse-sector-five-day-leadership-sideway-continuation-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
            "source_product": "TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN",
            "electronic_field": "electronic_total_return_index",
            "financial_field": "financial_insurance_total_return_index",
            "signal_field": "electronic_five_day_return_minus_financial_five_day_return",
            "lookback_complete_observations": 5,
            "threshold": 0.0,
            "threshold_comparison": "strict",
            "maximum_calendar_gap_days": 4,
            "direction_alignment": "Sideway_follow_sector_five_day_leadership",
            "regime_direction": "Sideway",
            "regime_volatility": ["Low", "Normal"],
        }
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = [
            {"name": item.get("name"), "start": str(item.get("start")), "end": str(item.get("end"))}
            for item in windows
        ] if isinstance(windows, list) and all(isinstance(item, dict) for item in windows) else None
        recent_minimums = event_filter.get("minimum_recent_window_events") if isinstance(event_filter, dict) else None
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or event_filter.get("minimum_total_events") != minimum
            or not isinstance(event_filter.get("minimum_long_events"), int)
            or isinstance(event_filter.get("minimum_long_events"), bool)
            or event_filter["minimum_long_events"] < 1
            or not isinstance(event_filter.get("minimum_short_events"), int)
            or isinstance(event_filter.get("minimum_short_events"), bool)
            or event_filter["minimum_short_events"] < 1
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows] != ["recent_oos_1", "recent_oos_2"]
            or not isinstance(recent_minimums, dict)
            or list(recent_minimums) != ["recent_oos_1", "recent_oos_2"]
            or any(not isinstance(value, int) or isinstance(value, bool) or value < 1 for value in recent_minimums.values())
            or any(date.fromisoformat(item["start"]) > date.fromisoformat(item["end"]) for item in normalized_windows)
        ):
            raise CliError(2, "research_coverage_event_filter_invalid", "TWSE 五日類股領先 Coverage 必須固定官方報酬指數、五日比較、Sideway 延續與兩段近期門檻")
        profile["event_filter"] = {
            **expected_fixed,
            "minimum_total_events": minimum,
            "minimum_long_events": event_filter["minimum_long_events"],
            "minimum_short_events": event_filter["minimum_short_events"],
            "minimum_recent_window_events": dict(recent_minimums),
            "recent_windows": normalized_windows,
        }
    if candidate.get("engine_id") == "tx-day-price-shock-night-reversal":
        session_intersection = coverage.get("session_intersection")
        expected_intersection = {
            "signal_session": "day",
            "execution_session": "night",
            "contract_identity": "same_explicit_near_contract",
            "required_execution_prices": ["open", "close"],
            "position_after_session_close": 0,
        }
        if session_intersection != expected_intersection:
            raise CliError(
                2,
                "research_coverage_session_intersection_invalid",
                "夜盤 Coverage 必須聲明同一明確 near 契約、完整夜盤 open/close 與 05:00 後歸零",
            )
        profile["session_intersection"] = expected_intersection
    if regime_attribution_lag is not None:
        profile["regime_attribution_lag"] = regime_attribution_lag
    return profile


def bull_total_turnover_coverage_evidence_valid(
    profile: dict[str, Any],
    artifact_coverage: dict[str, Any],
) -> bool:
    """Require exact Backtest coverage fields for the Bull-only turnover engine."""

    if profile.get("engine_id") != "tx-taiwan-total-turnover-participation-bull-continuation-intraday":
        return True
    event_filter = profile.get("event_filter")
    if not isinstance(event_filter, dict):
        return False
    eligible_long = artifact_coverage.get("eligible_long_events")
    eligible_short = artifact_coverage.get("eligible_short_events")
    recent_counts = artifact_coverage.get("recent_window_event_counts")
    recent_minimums = event_filter["minimum_recent_window_events"]
    return bool(
        isinstance(eligible_long, int)
        and not isinstance(eligible_long, bool)
        and eligible_long >= event_filter["minimum_long_events"]
        and eligible_short == 0
        and artifact_coverage.get("eligible_regime_observations")
        == eligible_long + eligible_short
        and artifact_coverage.get("minimum_long_events")
        == event_filter["minimum_long_events"]
        and artifact_coverage.get("minimum_short_events") == 0
        and artifact_coverage.get("minimum_recent_window_events")
        == recent_minimums
        and isinstance(recent_counts, dict)
        and list(recent_counts) == list(recent_minimums)
        and all(
            isinstance(recent_counts[name], int)
            and not isinstance(recent_counts[name], bool)
            and recent_counts[name] >= minimum
            for name, minimum in recent_minimums.items()
        )
        and artifact_coverage.get("failed_gates") == []
    )


def sideway_failed_breakout_coverage_evidence_valid(
    profile: dict[str, Any],
    artifact_coverage: dict[str, Any],
) -> bool:
    """Require exact event counts for the two-sided failed-breakout engine."""

    if profile.get("engine_id") != "tx-prior-day-failed-breakout-sideway-reversal-intraday":
        return True
    event_filter = profile.get("event_filter")
    if not isinstance(event_filter, dict):
        return False
    eligible_long = artifact_coverage.get("eligible_long_events")
    eligible_short = artifact_coverage.get("eligible_short_events")
    recent_counts = artifact_coverage.get("recent_window_event_counts")
    recent_minimums = event_filter["minimum_recent_window_events"]
    return bool(
        isinstance(eligible_long, int)
        and not isinstance(eligible_long, bool)
        and eligible_long >= event_filter["minimum_long_events"]
        and isinstance(eligible_short, int)
        and not isinstance(eligible_short, bool)
        and eligible_short >= event_filter["minimum_short_events"]
        and artifact_coverage.get("eligible_regime_observations")
        == eligible_long + eligible_short
        and artifact_coverage.get("minimum_long_events")
        == event_filter["minimum_long_events"]
        and artifact_coverage.get("minimum_short_events")
        == event_filter["minimum_short_events"]
        and artifact_coverage.get("minimum_recent_window_events")
        == recent_minimums
        and isinstance(recent_counts, dict)
        and list(recent_counts) == list(recent_minimums)
        and all(
            isinstance(recent_counts[name], int)
            and not isinstance(recent_counts[name], bool)
            and recent_counts[name] >= minimum
            for name, minimum in recent_minimums.items()
        )
        and artifact_coverage.get("failed_gates") == []
    )


def sideway_range_contraction_coverage_evidence_valid(
    profile: dict[str, Any],
    artifact_coverage: dict[str, Any],
) -> bool:
    """Require exact event counts for the two-sided range-contraction engine."""

    if profile.get("engine_id") != "tx-prior-day-range-contraction-sideway-reversal-intraday":
        return True
    event_filter = profile.get("event_filter")
    if not isinstance(event_filter, dict):
        return False
    eligible_long = artifact_coverage.get("eligible_long_events")
    eligible_short = artifact_coverage.get("eligible_short_events")
    recent_counts = artifact_coverage.get("recent_window_event_counts")
    recent_minimums = event_filter["minimum_recent_window_events"]
    return bool(
        isinstance(eligible_long, int)
        and not isinstance(eligible_long, bool)
        and eligible_long >= event_filter["minimum_long_events"]
        and isinstance(eligible_short, int)
        and not isinstance(eligible_short, bool)
        and eligible_short >= event_filter["minimum_short_events"]
        and artifact_coverage.get("eligible_regime_observations")
        == eligible_long + eligible_short
        and artifact_coverage.get("minimum_long_events")
        == event_filter["minimum_long_events"]
        and artifact_coverage.get("minimum_short_events")
        == event_filter["minimum_short_events"]
        and artifact_coverage.get("minimum_recent_window_events")
        == recent_minimums
        and isinstance(recent_counts, dict)
        and list(recent_counts) == list(recent_minimums)
        and all(
            isinstance(recent_counts[name], int)
            and not isinstance(recent_counts[name], bool)
            and recent_counts[name] >= minimum
            for name, minimum in recent_minimums.items()
        )
        and artifact_coverage.get("failed_gates") == []
    )


def sector_five_day_leadership_coverage_evidence_valid(
    profile: dict[str, Any],
    artifact_coverage: dict[str, Any],
) -> bool:
    """Require exact event counts for the two-sided sector-leadership engine."""

    if profile.get("engine_id") != "tx-twse-sector-five-day-leadership-sideway-continuation-intraday":
        return True
    event_filter = profile.get("event_filter")
    if not isinstance(event_filter, dict):
        return False
    eligible_long = artifact_coverage.get("eligible_long_events")
    eligible_short = artifact_coverage.get("eligible_short_events")
    recent_counts = artifact_coverage.get("recent_window_event_counts")
    recent_minimums = event_filter["minimum_recent_window_events"]
    return bool(
        isinstance(eligible_long, int)
        and not isinstance(eligible_long, bool)
        and eligible_long >= event_filter["minimum_long_events"]
        and isinstance(eligible_short, int)
        and not isinstance(eligible_short, bool)
        and eligible_short >= event_filter["minimum_short_events"]
        and artifact_coverage.get("eligible_regime_observations") == eligible_long + eligible_short
        and artifact_coverage.get("minimum_long_events") == event_filter["minimum_long_events"]
        and artifact_coverage.get("minimum_short_events") == event_filter["minimum_short_events"]
        and artifact_coverage.get("minimum_recent_window_events") == recent_minimums
        and isinstance(recent_counts, dict)
        and list(recent_counts) == list(recent_minimums)
        and all(
            isinstance(recent_counts[name], int)
            and not isinstance(recent_counts[name], bool)
            and recent_counts[name] >= minimum
            for name, minimum in recent_minimums.items()
        )
        and artifact_coverage.get("failed_gates") == []
    )


def oi_strike_magnet_coverage_evidence_valid(
    profile: dict[str, Any],
    artifact_coverage: dict[str, Any],
) -> bool:
    """Require the frozen two-sided OI magnet counts and clean gate result."""

    if profile.get("engine_id") != "txo-oi-strike-magnet-sideway-reversion-intraday":
        return True
    event_filter = profile.get("event_filter")
    if not isinstance(event_filter, dict):
        return False
    eligible_long = artifact_coverage.get("eligible_long_events")
    eligible_short = artifact_coverage.get("eligible_short_events")
    recent_counts = artifact_coverage.get("recent_window_event_counts")
    recent_minimums = event_filter["minimum_recent_window_events"]
    return bool(
        isinstance(eligible_long, int)
        and not isinstance(eligible_long, bool)
        and eligible_long >= event_filter["minimum_long_events"]
        and isinstance(eligible_short, int)
        and not isinstance(eligible_short, bool)
        and eligible_short >= event_filter["minimum_short_events"]
        and artifact_coverage.get("eligible_regime_observations")
        == eligible_long + eligible_short
        and artifact_coverage.get("minimum_long_events")
        == event_filter["minimum_long_events"]
        and artifact_coverage.get("minimum_short_events")
        == event_filter["minimum_short_events"]
        and artifact_coverage.get("minimum_recent_window_events") == recent_minimums
        and isinstance(recent_counts, dict)
        and list(recent_counts) == list(recent_minimums)
        and all(
            isinstance(recent_counts[name], int)
            and not isinstance(recent_counts[name], bool)
            and recent_counts[name] >= minimum
            for name, minimum in recent_minimums.items()
        )
        and artifact_coverage.get("failed_gates") == []
    )


def securities_lending_fee_coverage_evidence_valid(
    profile: dict[str, Any],
    artifact_coverage: dict[str, Any],
) -> bool:
    """Require exact long-only lending-fee counts and both recent windows."""

    if profile.get("engine_id") != "tx-taiwan-securities-lending-fee-crowding-sideway-rebound-intraday":
        return True
    event_filter = profile.get("event_filter")
    if not isinstance(event_filter, dict):
        return False
    eligible_long = artifact_coverage.get("eligible_long_events")
    recent_counts = artifact_coverage.get("recent_window_event_counts")
    minimum_each = event_filter["minimum_events_each_recent_window"]
    return bool(
        isinstance(eligible_long, int)
        and not isinstance(eligible_long, bool)
        and eligible_long >= event_filter["minimum_long_events"]
        and artifact_coverage.get("eligible_short_events") == 0
        and artifact_coverage.get("eligible_regime_observations") == eligible_long
        and artifact_coverage.get("minimum_long_events") == event_filter["minimum_long_events"]
        and artifact_coverage.get("minimum_short_events") == 0
        and artifact_coverage.get("minimum_events_each_recent_window") == minimum_each
        and isinstance(recent_counts, dict)
        and list(recent_counts) == ["recent_oos_1", "recent_oos_2"]
        and all(
            isinstance(recent_counts[name], int)
            and not isinstance(recent_counts[name], bool)
            and recent_counts[name] >= minimum_each
            for name in ("recent_oos_1", "recent_oos_2")
        )
        and artifact_coverage.get("failed_gates") == []
    )


def verify_research_coverage(candidate: dict[str, Any]) -> None:
    if candidate.get("engine_id") == "tx-day-price-shock-cross-session-reversal":
        raise CliError(
            2,
            "research_coverage_session_intersection_unsupported",
            "現行 Regime 覆蓋率 Evidence 尚未支援跨 Session 持倉的訊號與執行資料交集",
        )
    coverage = candidate.get("research_coverage")
    if not isinstance(coverage, dict) or not isinstance(coverage.get("evidence"), dict):
        raise CliError(
            2,
            "research_coverage_evidence_missing",
            "Schema v5 Candidate 必須引用 Regime 覆蓋率預檢 Evidence",
        )
    evidence = coverage["evidence"]
    path_value = evidence.get("path")
    expected_hash = evidence.get("sha256")
    if not isinstance(path_value, str) or not SHA256.fullmatch(str(expected_hash)):
        raise CliError(
            2,
            "research_coverage_evidence_invalid",
            "Regime 覆蓋率 Evidence 缺少 Repository 路徑或 SHA-256",
        )
    path = (ROOT / path_value).resolve()
    try:
        path.relative_to(ROOT / "workspace" / "research" / "cycles")
    except ValueError as exc:
        raise CliError(
            2,
            "research_coverage_evidence_invalid",
            "Regime 覆蓋率 Evidence 必須位於 workspace/research/cycles/",
        ) from exc
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected_hash:
        raise CliError(
            4,
            "research_coverage_evidence_mismatch",
            "Regime 覆蓋率 Evidence 不存在或 SHA-256 不一致",
        )
    try:
        artifact = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CliError(
            4,
            "research_coverage_evidence_invalid",
            "Regime 覆蓋率 Evidence 不是有效 JSON",
        ) from exc
    profile = research_coverage_profile(candidate)
    profile_hash = canonical_sha256(profile)
    artifact_coverage = artifact.get("coverage") if isinstance(artifact, dict) else None
    if (
        not isinstance(artifact, dict)
        or artifact.get("research_coverage_precheck_schema_version") != 1
        or artifact.get("decision") != "coverage_sufficient"
        or artifact.get("candidate_coverage_profile") != profile
        or artifact.get("candidate_coverage_profile_sha256") != profile_hash
        or not isinstance(artifact_coverage, dict)
        or artifact_coverage.get("minimum_eligible_regime_observations")
        != profile["minimum_eligible_regime_observations"]
        or not isinstance(artifact_coverage.get("eligible_regime_observations"), int)
        or artifact_coverage["eligible_regime_observations"]
        < profile["minimum_eligible_regime_observations"]
        or not bull_total_turnover_coverage_evidence_valid(profile, artifact_coverage)
        or not sideway_failed_breakout_coverage_evidence_valid(profile, artifact_coverage)
        or not sideway_range_contraction_coverage_evidence_valid(profile, artifact_coverage)
        or not oi_strike_magnet_coverage_evidence_valid(profile, artifact_coverage)
        or not securities_lending_fee_coverage_evidence_valid(profile, artifact_coverage)
        or not sector_five_day_leadership_coverage_evidence_valid(profile, artifact_coverage)
        or (
            profile.get("engine_id") == "tx-day-price-shock-night-reversal"
            and (
                not isinstance(
                    artifact_coverage.get("session_intersection_observations"), int
                )
                or artifact_coverage["session_intersection_observations"]
                < artifact_coverage["eligible_regime_observations"]
            )
        )
        or any(
            artifact.get(field) is not False
            for field in (
                "backtest_executed",
                "performance_metrics_calculated",
                "signal_generated",
                "strategy_registered",
                "portfolio_decision",
                "risk_approved",
                "execution_authorized",
            )
        )
        or artifact.get("lifecycle_effect") != "none"
    ):
        raise CliError(
            4,
            "research_coverage_evidence_invalid",
            "Regime 覆蓋率 Evidence 與 Candidate 或無績效預檢契約不一致",
        )


def json_safe(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [json_safe(item) for item in value]
    return value


def wrap(
    command: str,
    *,
    status: str = "ok",
    data: Any = None,
    evidence=None,
    warnings=None,
    error=None,
):
    return common_make_envelope(
        tool=TOOL_NAME,
        command=command,
        run_id=uuid.uuid4().hex,
        timestamp=now(),
        status=status,
        data=data or {},
        evidence=evidence or [],
        warnings=warnings or [],
        error=error,
    )


def load_yaml(path_value: str) -> tuple[dict[str, Any], Path, str]:
    if yaml is None:
        raise CliError(3, "yaml_unavailable", "YAML 能力不可用")
    path = Path(path_value).resolve()
    if not path.is_file():
        raise CliError(2, "candidate_not_found", "Candidate 不存在")
    raw = path.read_bytes()
    try:
        data = yaml.safe_load(raw.decode("utf-8"))
    except Exception as exc:
        raise CliError(2, "candidate_invalid", "Candidate 不是有效 YAML") from exc
    if not isinstance(data, dict):
        raise CliError(2, "candidate_invalid", "Candidate 必須是物件")
    return data, path, hashlib.sha256(raw).hexdigest()


def validate(candidate: dict[str, Any]) -> tuple[str, str]:
    strategy_id = candidate.get("strategy_id")
    version = candidate.get("version")
    if not isinstance(strategy_id, str) or not IDENTIFIER.fullmatch(strategy_id):
        raise CliError(2, "strategy_id_invalid", "strategy_id 格式無效")
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        raise CliError(2, "version_invalid", "version 必須是三段數字")
    if candidate.get("stage") != "idea":
        raise CliError(2, "stage_not_allowed", "Research Agent 只能登錄 idea")
    required = ("hypothesis", "falsifiable_claim", "rules", "parameters", "failure_conditions")
    if any(not candidate.get(field) for field in required):
        raise CliError(2, "candidate_incomplete", "Candidate 缺少必要研究欄位")
    schema_version = int(candidate.get("candidate_schema_version", 1))
    if schema_version not in (1, 2, 3, 4, 5):
        raise CliError(2, "candidate_schema_unsupported", "不支援此 Candidate Schema 版本")
    if schema_version >= 2:
        regime_spec = candidate.get("regime_spec")
        eligibility = candidate.get("regime_eligibility")
        if not isinstance(regime_spec, dict) or not all(
            regime_spec.get(field) for field in ("id", "version", "path")
        ):
            raise CliError(2, "regime_spec_incomplete", "Candidate 缺少版本化 Regime Specification")
        if not isinstance(eligibility, dict) or not eligibility.get("applicable"):
            raise CliError(2, "regime_eligibility_incomplete", "Candidate 缺少適用 Regime")
        required_eligibility = (
            "prohibited",
            "signal_conflict_result",
            "no_matching_regime_result",
            "exit_on_regime_change",
            "minimum_live_market_agent_confidence",
        )
        if any(field not in eligibility for field in required_eligibility):
            raise CliError(2, "regime_eligibility_incomplete", "Candidate 缺少 Regime 治理欄位")
        if eligibility.get("signal_conflict_result") != "cash" or eligibility.get(
            "no_matching_regime_result"
        ) != "cash":
            raise CliError(2, "cash_fallback_required", "Regime 不相符時必須持有現金")
        confidence = eligibility.get("minimum_live_market_agent_confidence")
        if not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
            raise CliError(2, "regime_confidence_invalid", "最低 Market Agent 信心必須介於 0 與 1")
    if schema_version >= 3 and candidate.get("strategy_role") not in (
        "return_seeking",
        "regime_specialist",
        "hedge",
    ):
        raise CliError(2, "strategy_role_invalid", "Candidate Schema v3 以上必須指定有效策略角色")
    if schema_version >= 4:
        engine_id = candidate.get("engine_id")
        lineage = candidate.get("research_lineage")
        governance = candidate.get("trial_governance")
        if engine_id not in SUPPORTED_ENGINE_IDS:
            raise CliError(2, "engine_id_invalid", "自主研究 Candidate 必須指定已登錄 Backtest Engine")
        if not isinstance(lineage, dict) or not all(
            lineage.get(field)
            for field in (
                "family_id",
                "cycle_id",
                "hypothesis_fingerprint",
                "prior_result_access",
                "evaluation_use",
            )
        ):
            raise CliError(2, "research_lineage_incomplete", "Candidate 缺少自主研究 Lineage")
        if (
            not IDENTIFIER.fullmatch(str(lineage.get("family_id")))
            or not IDENTIFIER.fullmatch(str(lineage.get("cycle_id")))
            or not SHA256.fullmatch(str(lineage.get("hypothesis_fingerprint")))
            or lineage.get("prior_result_access")
            not in ("none", "family_results_seen", "full_library_seen")
            or lineage.get("evaluation_use")
            not in ("historical_validation_allowed", "exploratory_only", "prospective_required")
            or lineage.get("trial_declared_before_backtest") is not True
        ):
            raise CliError(2, "research_lineage_invalid", "自主研究 Lineage 欄位無效")
        if (
            lineage.get("prior_result_access") != "none"
            and lineage.get("evaluation_use") == "historical_validation_allowed"
        ):
            raise CliError(
                2,
                "historical_reuse_not_independent",
                "已看過既有結果的 Candidate 不得把相同歷史資料聲稱為獨立驗證",
            )
        if not isinstance(governance, dict):
            raise CliError(2, "trial_governance_incomplete", "Candidate 缺少 Trial Governance")
        ideas = governance.get("ideas_considered")
        formal = governance.get("formal_candidates_selected")
        rank = governance.get("formal_candidate_rank")
        trial_number = governance.get("family_trial_number")
        if (
            not isinstance(ideas, int)
            or isinstance(ideas, bool)
            or not 1 <= ideas <= 15
            or not isinstance(formal, int)
            or isinstance(formal, bool)
            or not 1 <= formal <= 2
            or not isinstance(rank, int)
            or isinstance(rank, bool)
            or not 1 <= rank <= formal
            or not isinstance(trial_number, int)
            or isinstance(trial_number, bool)
            or trial_number <= 0
            or not governance.get("selection_basis")
            or not governance.get("data_reuse_disclosure")
        ):
            raise CliError(2, "trial_governance_invalid", "自主研究試驗數、排名或揭露無效")
        if engine_id == "tx-directional-carry":
            constraints = candidate.get("parameter_constraints")
            if not isinstance(constraints, list) or not TX_DIRECTIONAL_CARRY_CONSTRAINTS.issubset(
                {str(item) for item in constraints}
            ):
                raise CliError(
                    2,
                    "parameter_constraints_incomplete",
                    "Directional Carry Candidate 缺少引擎必要參數約束",
                )
        if engine_id == "tx-prior-day-carry-intraday":
            constraints = candidate.get("parameter_constraints")
            if not isinstance(constraints, list) or not PRIOR_DAY_INTRADAY_CONSTRAINTS.issubset(
                {str(item) for item in constraints}
            ):
                raise CliError(
                    2,
                    "parameter_constraints_incomplete",
                    "Prior-Day Carry Intraday Candidate 缺少引擎必要參數約束",
                )
        if engine_id == "tx-prior-day-price-shock-intraday-reversal":
            constraints = candidate.get("parameter_constraints")
            if not isinstance(constraints, list) or not PRICE_SHOCK_INTRADAY_CONSTRAINTS.issubset(
                {str(item) for item in constraints}
            ):
                raise CliError(
                    2,
                    "parameter_constraints_incomplete",
                    "Price-Shock Intraday Reversal Candidate 缺少引擎必要參數約束",
                )
        if engine_id == "tx-prior-day-session-feature-intraday":
            constraints = candidate.get("parameter_constraints")
            if not isinstance(constraints, list) or not DAY_FLAT_FEATURE_CONSTRAINTS.issubset(
                {str(item) for item in constraints}
            ):
                raise CliError(
                    2,
                    "parameter_constraints_incomplete",
                    "Day-Flat Feature Candidate is missing required engine constraints",
                )
            eligibility = candidate.get("regime_eligibility")
            prohibited = (
                eligibility.get("prohibited")
                if isinstance(eligibility, dict)
                else None
            )
            if (
                not isinstance(eligibility, dict)
                or not isinstance(eligibility.get("applicable"), list)
                or not eligibility["applicable"]
                or not all(
                    isinstance(rule, dict)
                    and rule.get("direction") in {"Bull", "Bear", "Sideway"}
                    and isinstance(rule.get("volatility"), list)
                    and bool(rule["volatility"])
                    and set(rule["volatility"]).issubset({"Low", "Normal", "High"})
                    and isinstance(rule.get("allowed_positions"), list)
                    and bool(rule["allowed_positions"])
                    and set(rule["allowed_positions"]).issubset({"long", "short"})
                    for rule in eligibility["applicable"]
                )
                or not isinstance(prohibited, dict)
                or "uncertain" not in set(prohibited.get("direction", []))
                or "uncertain" not in set(prohibited.get("volatility", []))
            ):
                raise CliError(
                    2,
                    "regime_eligibility_invalid",
                    "Day-Flat Feature Candidate must predeclare long, short, or both for each explicit regime",
                )
        if engine_id == "tx-foreign-positioning-global-intraday":
            constraints = candidate.get("parameter_constraints")
            parameters = candidate.get("parameters")
            if (
                not isinstance(constraints, list)
                or not FOREIGN_POSITIONING_INTRADAY_CONSTRAINTS.issubset(
                    {str(item) for item in constraints}
                )
                or not isinstance(parameters, dict)
                or parameters.get("mechanism") != "foreign_options_agreement_only"
                or parameters.get("require_futures_position_and_change_agreement") is not True
                or parameters.get("end_of_day_flat") is not True
                or parameters.get("maximum_round_trips_per_day") != 1
            ):
                raise CliError(
                    2,
                    "parameter_constraints_incomplete",
                    "Foreign Positioning Candidate is missing its frozen day-flat safety contract",
                )
        if engine_id == "tx-day-price-shock-night-reversal":
            constraints = candidate.get("parameter_constraints")
            if not isinstance(constraints, list) or not PRICE_SHOCK_NIGHT_CONSTRAINTS.issubset(
                {str(item) for item in constraints}
            ):
                raise CliError(
                    2,
                    "parameter_constraints_incomplete",
                    "Price-Shock Night Reversal Candidate 缺少引擎必要參數約束",
                )
        if engine_id == "tx-day-price-shock-cross-session-reversal":
            constraints = candidate.get("parameter_constraints")
            if not isinstance(constraints, list) or not PRICE_SHOCK_CROSS_SESSION_CONSTRAINTS.issubset(
                {str(item) for item in constraints}
            ):
                raise CliError(
                    2,
                    "parameter_constraints_incomplete",
                    "Price-Shock Cross-Session Reversal Candidate 缺少引擎必要參數約束",
                )
        if engine_id == "tx-daily-event-multiday":
            constraints = candidate.get("parameter_constraints")
            if not isinstance(constraints, list) or not DAILY_EVENT_MULTIDAY_CONSTRAINTS.issubset(
                {str(item) for item in constraints}
            ):
                raise CliError(
                    2,
                    "parameter_constraints_incomplete",
                    "Daily-event multi-day Candidate is missing required engine constraints",
                )
            validate_multi_day_declaration(candidate)
        if engine_id == "tx-day-session-short-intraday":
            constraints = candidate.get("parameter_constraints")
            market = candidate.get("market")
            if not isinstance(constraints, list) or not DAY_SESSION_SHORT_CONSTRAINTS.issubset(
                {str(item) for item in constraints}
            ):
                raise CliError(
                    2,
                    "parameter_constraints_incomplete",
                    "Day-session short Candidate is missing required engine constraints",
                )
            if not isinstance(market, dict) or market.get("lane") != "day" or market.get("session") != "day" or "multi_day" in candidate:
                raise CliError(2, "day_lane_invalid", "Day-session short Candidate must enter and exit in the day session on lane day")
        if schema_version == 5:
            verify_research_coverage(candidate)
    return strategy_id, version


def validate_multi_day_declaration(candidate: dict[str, Any]) -> None:
    """A multi-day lane Candidate predeclares its holding and exposure (Decision 2026-08-30 items 8-11)."""
    market = candidate.get("market")
    if not isinstance(market, dict) or market.get("lane") != "multi_day" or market.get("session") != "day":
        raise CliError(2, "multi_day_lane_invalid", "Multi-day Candidate must enter in the day session on lane multi_day")
    declaration = candidate.get("multi_day")
    if not isinstance(declaration, dict):
        raise CliError(2, "multi_day_declaration_incomplete", "Multi-day Candidate lacks its multi_day declaration")
    holding = declaration.get("maximum_holding_trading_days")
    if isinstance(holding, bool) or not isinstance(holding, int) or not 1 <= holding <= MULTI_DAY_MAXIMUM_HOLDING_TRADING_DAYS:
        raise CliError(2, "multi_day_declaration_invalid", "maximum_holding_trading_days must be 1 to 20")
    weekend = declaration.get("weekend_holding")
    if not isinstance(weekend, bool):
        raise CliError(2, "multi_day_declaration_invalid", "weekend_holding must be declared true or false")
    for field in ("overnight_stress_twd", "weekend_stress_loss_twd"):
        value = declaration.get(field)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise CliError(2, "multi_day_declaration_invalid", field + " must be a non-negative integer")
    if not weekend and declaration.get("weekend_stress_loss_twd") != 0:
        raise CliError(2, "multi_day_declaration_invalid", "weekend_stress_loss_twd must be 0 without weekend holding")
    if declaration.get("regime_policy") not in MULTI_DAY_REGIME_POLICIES:
        raise CliError(2, "multi_day_declaration_invalid", "regime_policy must be ignore_after_entry or exit_outside_held_regimes")
    if declaration.get("roll_allowed") is not False:
        raise CliError(2, "multi_day_declaration_invalid", "roll_allowed must be false; rolling needs its own frozen rule")


def library_path(strategy_id: str, version: str) -> Path:
    return LIBRARY / strategy_id / f"{version}.yaml"


def state_path(strategy_id: str, version: str) -> Path:
    return STATE_ROOT / strategy_id / f"{version}.json"


def load_state(strategy_id: str, version: str) -> dict[str, Any]:
    path = state_path(strategy_id, version)
    if not path.is_file():
        return {"stage": "idea", "history": []}
    return json.loads(path.read_text(encoding="utf-8"))


def command_health(_: argparse.Namespace):
    return wrap(
        "health",
        data={
            "ready": yaml is not None,
            "library": str(LIBRARY),
            "register_stage": "idea",
            "lifecycle_transition": "idea_to_backtested_to_agent_experimental_paper",
            "candidate_schema_version": 5,
            "legacy_read_supported": True,
            "autonomous_research_governance": {
                "maximum_ideas_per_cycle": 15,
                "maximum_formal_candidates_per_cycle": 2,
                "registered_engine_required": True,
                "historical_result_reuse_must_be_non_independent": True,
                "regime_coverage_precheck_required_for_schema_v5": True,
                "minimum_eligible_regime_observations": 12,
            },
            "signal_runtime": {
                "implemented": True,
                "supported_engines": [
                    "tx-directional-carry",
                    "tx-prior-day-carry-intraday",
                    "tx-prior-day-price-shock-intraday-reversal",
                    "tx-foreign-positioning-global-intraday",
                    "tx-day-price-shock-night-reversal",
                    "tx-day-price-shock-cross-session-reversal",
                ],
                "schema_v4_strategy_aliases": True,
                "prospective_as_of_for_operational_purpose": True,
                "research_outside_config_rejected": True,
                "historical_config_mutation": False,
                "portfolio_decision": False,
                "execution_authorization": False,
            },
            "experimental_paper": {
                "agent_activation": True,
                "fixed_forward_days_required": 0,
                "fixed_round_trips_required": 0,
                "live_effect": False,
            },
        },
    ), 0


def load_regime_artifact(path_value: str, as_of: str, product: str) -> tuple[dict[str, Any], Path, str]:
    path = Path(path_value).resolve()
    if not path.is_file():
        raise CliError(2, "market_regime_not_found", "Market Regime Artifact 不存在")
    try:
        if path.suffix.lower() == ".json":
            value = json.loads(path.read_text(encoding="utf-8"))
        else:
            if yaml is None:
                raise CliError(3, "yaml_unavailable", "YAML 能力不可用")
            value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except CliError:
        raise
    except Exception as exc:
        raise CliError(4, "market_regime_invalid", "Market Regime Artifact 格式無效") from exc
    if not isinstance(value, dict):
        raise CliError(4, "market_regime_invalid", "Market Regime Artifact 必須是物件")
    if (
        str(value.get("as_of")) != as_of
        or str(value.get("product", "")).upper() != product.upper()
        or value.get("direction") not in ("Bull", "Bear", "Sideway", "uncertain")
        or value.get("volatility") not in ("Low", "Normal", "High", "uncertain")
        or not isinstance(value.get("confidence"), (int, float))
        or not 0 <= float(value["confidence"]) <= 1
    ):
        raise CliError(4, "market_regime_invalid", "Market Regime Artifact 日期、商品或分類無效")
    return value, path, hashlib.sha256(path.read_bytes()).hexdigest()


def regime_allows_signal(
    candidate: dict[str, Any],
    regime: dict[str, Any],
    raw_signal: str,
) -> tuple[bool, str]:
    if regime["direction"] == "uncertain" or regime["volatility"] == "uncertain":
        return False, "market_regime_uncertain"
    minimum_confidence = float(
        candidate.get("regime_eligibility", {}).get(
            "minimum_live_market_agent_confidence",
            1,
        )
    )
    if float(regime["confidence"]) < minimum_confidence:
        return False, "market_regime_confidence_below_minimum"
    if raw_signal == "flat":
        return True, "raw_signal_flat"
    position_name = "long" if raw_signal == "long" else "short"
    for item in candidate.get("regime_eligibility", {}).get("applicable", []):
        if item.get("direction") != regime["direction"]:
            continue
        volatilities = item.get("volatility")
        if isinstance(volatilities, list) and regime["volatility"] not in volatilities:
            continue
        allowed = item.get("allowed_positions")
        if isinstance(allowed, list) and position_name not in allowed:
            return False, "position_not_allowed_in_market_regime"
        return True, "market_regime_applicable"
    return False, "market_regime_not_applicable"


def validate_provisional_paper_state(
    state: dict[str, Any], strategy_id: str, version: str
) -> None:
    reference = state.get("provisional_paper_admission")
    if not isinstance(reference, dict):
        raise CliError(5, "provisional_paper_admission_missing", "Provisional Paper 缺少 admission")
    relative = reference.get("path")
    expected = reference.get("sha256")
    if not isinstance(relative, str) or not relative.startswith("workspace/") or ".." in relative or not SHA256.fullmatch(str(expected or "")):
        raise CliError(5, "provisional_paper_admission_invalid", "Provisional Paper admission 參考無效")
    path = (ROOT / relative).resolve()
    try:
        path.relative_to(ROOT)
    except ValueError as exc:
        raise CliError(5, "provisional_paper_admission_invalid", "Provisional Paper admission 離開 Repository") from exc
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise CliError(5, "provisional_paper_admission_drift", "Provisional Paper admission 漂移")
    try:
        artifact = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(5, "provisional_paper_admission_invalid", "Provisional Paper admission 無效") from exc
    assessment = artifact.get("assessment")
    if (
        not isinstance(assessment, dict)
        or assessment.get("strategy_id") != strategy_id
        or assessment.get("version") != version
        or assessment.get("admission_class") != "provisional"
        or assessment.get("qualification_decision")
        != "eligible_for_provisional_paper_observation"
        or assessment.get("qualification_authority") is not False
        or assessment.get("status") not in {"pending", "reserved_for_observation", "active_roster"}
        or artifact.get("risk_approved") is not False
        or artifact.get("broker_authorized") is not False
        or artifact.get("live_effect") != "none"
    ):
        raise CliError(5, "provisional_paper_admission_invalid", "Provisional Paper admission 不允許 observation")


def command_evaluate(args: argparse.Namespace):
    registration, strategy_path, strategy_hash = get_registered(args.id, args.version)
    candidate = registration.get("candidate", {})
    state = load_state(args.id, args.version)
    stage = state.get("stage")
    if stage == "provisional_paper":
        validate_provisional_paper_state(state, args.id, args.version)
    if stage not in (
        "provisional_paper",
        "experimental_paper",
        "validated_candidate",
        "paper",
        "live_eligible",
        "live",
    ):
        raise CliError(5, "strategy_not_evaluable", "策略尚未取得營運訊號資格")
    purpose = args.purpose
    session_evidence = getattr(args, "session_evidence", None)
    if session_evidence and purpose == "research":
        raise CliError(
            5,
            "operational_session_evidence_research_forbidden",
            "營運 Session Evidence 不得用於研究用途",
        )
    if purpose in ("paper", "live") and not args.market_regime:
        raise CliError(2, "market_regime_required", "Paper／Live Signal 必須提供 Market Agent Regime Artifact")
    if purpose == "paper" and (
        stage not in (
            "provisional_paper",
            "experimental_paper",
            "validated_candidate",
            "paper",
            "live_eligible",
            "live",
        )
        or state.get("portfolio_eligible") is not True
    ):
        raise CliError(5, "strategy_not_paper_eligible", "策略尚未取得 Paper Portfolio 資格")
    if purpose == "live" and (
        stage != "live" or state.get("portfolio_eligible") is not True
    ):
        raise CliError(5, "strategy_not_live_eligible", "策略尚未取得 Live 資格")
    try:
        parsed_as_of = date.fromisoformat(args.as_of).isoformat()
    except ValueError as exc:
        raise CliError(2, "signal_date_invalid", "as-of 必須是 YYYY-MM-DD") from exc
    command = [
        sys.executable,
        "-B",
        str(BACKTEST_CLI),
        "signal",
        "--strategy",
        args.id,
        "--version",
        args.version,
        "--data",
        args.data,
        "--config",
        args.config,
        "--as-of",
        parsed_as_of,
    ]
    if purpose in ("paper", "live"):
        command.append("--allow-prospective-as-of")
    if session_evidence:
        command.extend(["--session-evidence", session_evidence])
    try:
        completed = run_json_cli(command, cwd=ROOT, runner=subprocess.run)
        raw_payload = completed.payload
    except CliExecutionError as exc:
        raise CliError(6, "signal_engine_invalid_output", "Backtest Signal Runtime 輸出無效") from exc
    if completed.returncode != 0 or raw_payload.get("status") != "ok":
        error = raw_payload.get("error") or {}
        raise CliError(
            completed.returncode or 4,
            str(error.get("code", "signal_engine_failed")),
            str(error.get("message", "Backtest Signal Runtime 失敗")),
        )
    raw = raw_payload.get("data", {}).get("signal")
    if not isinstance(raw, dict) or raw.get("as_of") != parsed_as_of:
        raise CliError(4, "signal_engine_invalid_output", "Backtest Signal Runtime 缺少指定日期訊號")
    signal_window = raw_payload.get("data", {}).get("signal_window")
    operational_purpose = purpose in ("paper", "live")
    if (
        not isinstance(signal_window, dict)
        or signal_window.get("as_of") != parsed_as_of
        or signal_window.get("historical_config_unchanged") is not True
        or signal_window.get("market_data_cutoff") != parsed_as_of
        or signal_window.get("prospective_extension_requested")
        is not operational_purpose
        or bool(signal_window.get("operational_session_evidence_used", False))
        is not bool(session_evidence)
        or (
            purpose == "research"
            and signal_window.get("prospective_extension_used") is not False
        )
    ):
        raise CliError(4, "signal_engine_invalid_output", "Backtest Signal Runtime 缺少日期契約證據")
    raw_signal = str(raw.get("raw_signal"))
    if raw_signal not in ("long", "short", "flat"):
        raise CliError(4, "signal_engine_invalid_output", "原始訊號分類無效")
    opening_gap_guard = raw.get("opening_gap_guard")
    execution_binding = raw.get("execution_binding")
    if execution_binding is not None:
        if not isinstance(execution_binding,dict) or set(execution_binding)!={"execution_date","contract"} or execution_binding.get("execution_date")!=parsed_as_of or not isinstance(execution_binding.get("contract"),str) or not re.fullmatch(r"[0-9]{6}",execution_binding["contract"]):
            raise CliError(4,"signal_engine_invalid_output","執行日期或契約身分無效")
        try: datetime.strptime(execution_binding["contract"],"%Y%m")
        except ValueError as exc: raise CliError(4,"signal_engine_invalid_output","執行契約月份無效") from exc
        if opening_gap_guard is not None and (not isinstance(opening_gap_guard,dict) or any(opening_gap_guard.get(key)!=execution_binding[key] for key in ("execution_date","contract"))):
            raise CliError(4,"signal_engine_invalid_output","開盤濾網與執行契約不一致")
    protective_stop_distance_points = raw.get("protective_stop_distance_points")
    if opening_gap_guard is not None:
        if not isinstance(opening_gap_guard, dict):
            raise CliError(4, "signal_engine_invalid_output", "開盤安全條件格式無效")
        try:
            guard_prior_close = float(opening_gap_guard.get("prior_close"))
            guard_maximum_gap = float(
                opening_gap_guard.get("maximum_directional_gap_return")
            )
        except (TypeError, ValueError) as exc:
            raise CliError(4, "signal_engine_invalid_output", "開盤安全條件數值無效") from exc
        if (
            opening_gap_guard.get("execution_date") != parsed_as_of
            or not isinstance(opening_gap_guard.get("contract"), str)
            or not opening_gap_guard["contract"].strip()
            or not math.isfinite(guard_prior_close)
            or guard_prior_close <= 0
            or not math.isfinite(guard_maximum_gap)
            or guard_maximum_gap < 0
            or guard_maximum_gap >= 1
        ):
            raise CliError(4, "signal_engine_invalid_output", "開盤安全條件內容無效")
    if protective_stop_distance_points is not None:
        if isinstance(protective_stop_distance_points, bool):
            raise CliError(4, "signal_engine_invalid_output", "保護停損距離無效")
        try:
            stop_distance = float(protective_stop_distance_points)
        except (TypeError, ValueError) as exc:
            raise CliError(4, "signal_engine_invalid_output", "保護停損距離無效") from exc
        if not math.isfinite(stop_distance) or stop_distance <= 0:
            raise CliError(4, "signal_engine_invalid_output", "保護停損距離無效")
    if (
        candidate.get("engine_id") == "tx-foreign-positioning-global-intraday"
        and raw_signal != "flat"
        and (opening_gap_guard is None or protective_stop_distance_points is None)
    ):
        raise CliError(4, "signal_engine_invalid_output", "外資定位訊號缺少開盤或停損安全條件")

    market_regime = None
    market_regime_path = None
    market_regime_hash = None
    if args.market_regime:
        market_regime, market_regime_path, market_regime_hash = load_regime_artifact(
            args.market_regime,
            parsed_as_of,
            args.data,
        )
        regime_allowed, regime_reason = regime_allows_signal(
            candidate,
            market_regime,
            raw_signal,
        )
    else:
        regime_allowed = purpose == "research"
        regime_reason = "research_uses_trailing_regime_evidence_only"
    effective_signal = raw_signal if regime_allowed else "flat"
    state_path_value = state_path(args.id, args.version)
    state_hash = hashlib.sha256(state_path_value.read_bytes()).hexdigest()
    combined_evidence = [
        {"type": "strategy", "path": str(strategy_path), "sha256": strategy_hash},
        {"type": "strategy_state", "path": str(state_path_value), "sha256": state_hash},
        *raw_payload.get("evidence", []),
    ]
    if market_regime_path is not None:
        combined_evidence.append(
            {
                "type": "market_agent_regime",
                "path": str(market_regime_path),
                "sha256": market_regime_hash,
            }
        )
    evidence = []
    seen_evidence = set()
    for item in combined_evidence:
        if not isinstance(item, dict):
            continue
        key = (
            str(item.get("type", "")),
            str(item.get("path", "")),
            str(item.get("sha256", "")),
        )
        if key in seen_evidence:
            continue
        seen_evidence.add(key)
        evidence.append(item)
    stable_material = {
        "strategy_sha256": strategy_hash,
        "state_sha256": state_hash,
        "as_of": parsed_as_of,
        "purpose": purpose,
        "raw_signal": raw,
        "signal_window": signal_window,
        "market_regime_sha256": market_regime_hash,
        "effective_signal": effective_signal,
    }
    signal_id = "sig-" + hashlib.sha256(
        json.dumps(stable_material, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:20]
    artifact_value = {
        "schema_version": "1",
        "signal_id": signal_id,
        "created_at": now(),
        "strategy_id": args.id,
        "strategy_version": args.version,
        "strategy_stage": stage,
        "purpose": purpose,
        "as_of": parsed_as_of,
        "data_product": args.data.upper(),
        "raw_signal": raw_signal,
        "effective_signal": effective_signal,
        "regime_gate": {
            "passed": regime_allowed,
            "reason": regime_reason,
            "market_agent_regime": market_regime,
        },
        "signal_detail": raw,
        "signal_runtime_window": signal_window,
        "portfolio_decision": False,
        "portfolio_eligible": state.get("portfolio_eligible") is True,
        "risk_approved": False,
        "execution_authorized": False,
        "lifecycle_effect": "none",
        "evidence": evidence,
    }
    target = SIGNAL_ROOT / parsed_as_of / f"{signal_id}.json"
    if not args.dry_run:
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            existing = json.loads(target.read_text(encoding="utf-8"))
            artifact_value["created_at"] = existing.get("created_at")
            if existing != artifact_value:
                raise CliError(7, "signal_conflict", "既有 Signal Artifact 不可覆寫")
        else:
            target.write_text(
                json.dumps(artifact_value, ensure_ascii=False, indent=2, sort_keys=True)
                + "\n",
                encoding="utf-8",
            )
        artifact = str(target)
        artifact_hash = hashlib.sha256(target.read_bytes()).hexdigest()
    else:
        artifact = None
        artifact_hash = None
    warnings = list(raw_payload.get("warnings", []))
    if purpose == "research":
        warnings.append("Research Signal 不具 Portfolio、Risk 或 Execution 權限")
    return wrap(
        "evaluate",
        data={
            "signal_id": signal_id,
            "strategy_id": args.id,
            "strategy_version": args.version,
            "strategy_stage": stage,
            "purpose": purpose,
            "as_of": parsed_as_of,
            "raw_signal": raw_signal,
            "effective_signal": effective_signal,
            "opening_gap_guard": opening_gap_guard,
            **({"execution_binding":execution_binding} if execution_binding is not None else {}),
            "protective_stop_distance_points": protective_stop_distance_points,
            "signal_runtime_window": signal_window,
            "portfolio_eligible": state.get("portfolio_eligible") is True,
            "portfolio_decision": False,
            "risk_approved": False,
            "execution_authorized": False,
            "dry_run": args.dry_run,
            "artifact": artifact,
            "sha256": artifact_hash,
        },
        evidence=evidence,
        warnings=warnings,
    ), 0


@contextmanager
def strategy_state_lock(strategy_id: str, version: str):
    """All CLI lifecycle writers share one kernel lock, released on process exit."""
    if not IDENTIFIER.fullmatch(strategy_id) or not VERSION.fullmatch(version):
        raise CliError(2,"invalid_strategy_identity","策略身分無效")
    directory=state_path(strategy_id,version).parent
    directory.mkdir(parents=True,exist_ok=True)
    if os.name=="nt":
        import ctypes
        from ctypes import wintypes
        kernel=ctypes.WinDLL("kernel32",use_last_error=True)
        kernel.CreateMutexW.argtypes=(ctypes.c_void_p,wintypes.BOOL,wintypes.LPCWSTR);kernel.CreateMutexW.restype=wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes=(wintypes.HANDLE,wintypes.DWORD);kernel.WaitForSingleObject.restype=wintypes.DWORD
        kernel.ReleaseMutex.argtypes=(wintypes.HANDLE,);kernel.CloseHandle.argtypes=(wintypes.HANDLE,)
        name="Local\\AIQLStrategyState_"+hashlib.sha256(str(directory.resolve()).casefold().encode()).hexdigest()
        handle=kernel.CreateMutexW(None,False,name)
        if not handle:raise CliError(7,"strategy_state_lock_failed","策略狀態鎖定失敗")
        acquired=kernel.WaitForSingleObject(handle,0) in (0,0x80)
        try:
            if not acquired:raise CliError(7,"strategy_state_busy","同一策略已有狀態寫入，未覆寫")
            yield
        finally:
            if acquired:kernel.ReleaseMutex(handle)
            kernel.CloseHandle(handle)
    else:
        import fcntl
        descriptor=os.open(directory,os.O_RDONLY|os.O_DIRECTORY)
        try:
            try:fcntl.flock(descriptor,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError as exc:raise CliError(7,"strategy_state_busy","同一策略已有狀態寫入，未覆寫") from exc
            yield
        finally:os.close(descriptor)


def strategy_state_writer(function):
    @wraps(function)
    def locked(args):
        if function.__name__=="command_register":
            args._registration_snapshot=load_yaml(args.file)
            strategy_id,version=validate(args._registration_snapshot[0])
        else:strategy_id,version=args.id,args.version
        with strategy_state_lock(strategy_id,version):return function(args)
    return locked


@strategy_state_writer
def command_register(args: argparse.Namespace):
    candidate, source, source_hash = args._registration_snapshot
    strategy_id, version = validate(candidate)
    target = library_path(strategy_id, version)
    if target.exists():
        existing = yaml.safe_load(target.read_text(encoding="utf-8"))
        if existing.get("candidate") != candidate:
            raise CliError(7, "strategy_conflict", "相同策略版本已存在且內容不同")
        registration = existing
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        registration = {
            "registration": {
                "registered_at": now(),
                "source_path": str(source),
                "source_sha256": source_hash,
            },
            "candidate": candidate,
        }
        target.write_bytes(
            yaml.safe_dump(registration, allow_unicode=True, sort_keys=False).encode("utf-8")
        )
    lifecycle_path = state_path(strategy_id, version)
    if not lifecycle_path.exists():
        lifecycle_path.parent.mkdir(parents=True, exist_ok=True)
        lifecycle_path.write_bytes(
            (json.dumps(
                {
                    "strategy_id": strategy_id,
                    "version": version,
                    "stage": "idea",
                    "history": [
                        {
                            "from": None,
                            "to": "idea",
                            "at": now(),
                            "evidence": source_hash,
                        }
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n").encode("utf-8")
        )
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    return wrap(
        "register",
        data={
            "strategy_id": strategy_id,
            "version": version,
            "stage": "idea",
            "artifact": str(target),
            "sha256": digest,
        },
        evidence=[{"type": "candidate", "path": str(source), "sha256": source_hash}],
    ), 0


def command_list(args: argparse.Namespace):
    rows = []
    if LIBRARY.exists():
        for path in sorted(LIBRARY.glob("*/*.yaml")):
            value = yaml.safe_load(path.read_text(encoding="utf-8"))
            candidate = value.get("candidate", {})
            lifecycle = load_state(candidate.get("strategy_id"), candidate.get("version"))
            current_stage = lifecycle.get("stage", "idea")
            if args.status and current_stage != args.status:
                continue
            rows.append(
                {
                    "strategy_id": candidate.get("strategy_id"),
                    "version": candidate.get("version"),
                    "stage": current_stage,
                    "portfolio_eligible": lifecycle.get("portfolio_eligible") is True,
                    "live_eligible": lifecycle.get("live_eligible") is True,
                    "research_disposition": verified_research_disposition(lifecycle),
                    "name": candidate.get("name"),
                    "candidate_schema_version": candidate.get("candidate_schema_version", 1),
                    "engine_id": candidate.get("engine_id") or candidate.get("strategy_id"),
                    "strategy_role": candidate.get("strategy_role"),
                    "research_family_id": (
                        candidate.get("research_lineage", {}).get("family_id")
                        if isinstance(candidate.get("research_lineage"), dict)
                        else None
                    ),
                    "evaluation_use": (
                        candidate.get("research_lineage", {}).get("evaluation_use")
                        if isinstance(candidate.get("research_lineage"), dict)
                        else None
                    ),
                }
            )
    return wrap("list", data={"count": len(rows), "strategies": rows}), 0


def get_registered(strategy_id: str, version: str) -> tuple[dict[str, Any], Path, str]:
    path = library_path(strategy_id, version)
    if not path.is_file():
        raise CliError(2, "strategy_not_found", "Strategy Library 找不到指定版本")
    value = yaml.safe_load(path.read_text(encoding="utf-8"))
    return value, path, hashlib.sha256(path.read_bytes()).hexdigest()


def command_show(args: argparse.Namespace):
    value, path, digest = get_registered(args.id, args.version)
    lifecycle = load_state(args.id, args.version)
    # Keep the lifecycle contract explicit for read-only callers. Missing
    # qualification state is false; a stage name alone never grants Paper.
    lifecycle.setdefault("portfolio_evaluation_eligible", False)
    lifecycle.setdefault("portfolio_eligible", False)
    lifecycle.setdefault("live_eligible", False)
    value["lifecycle"] = lifecycle
    value["research_disposition"] = verified_research_disposition(lifecycle)
    warnings = []
    candidate = value.get("candidate") if isinstance(value.get("candidate"), dict) else {}
    reuse_policy = (
        candidate.get("data_reuse_policy")
        if isinstance(candidate.get("data_reuse_policy"), dict)
        else {}
    )
    if (
        lifecycle.get("stage") == "experimental_paper"
        and reuse_policy.get("historical_validation_allowed") is False
    ):
        qualification = lifecycle.get("experimental_paper_qualification")
        value["lifecycle_interpretation"] = {
            "historical_candidate_restriction_preserved": True,
            "historical_validation_claim": False,
            "experimental_paper_authority": "Mandate 2.0 Qualification",
            "qualification": qualification,
            "live_effect": "none",
        }
        warnings.append(
            "Candidate內的歷史資料限制仍有效；目前Experimental Paper權限來自Mandate 2.0 Qualification，不代表歷史Validation或Live資格。"
        )
    return wrap(
        "show",
        data=value,
        evidence=[{"type": "strategy", "path": str(path), "sha256": digest}],
        warnings=warnings,
    ), 0


def verified_research_disposition(state: dict[str, Any]) -> dict[str, Any] | None:
    disposition = state.get("research_disposition")
    if not isinstance(disposition, dict):
        return None
    evidence = disposition.get("evidence", {})
    path = (ROOT / str(evidence.get("path", ""))).resolve()
    allowed = (ROOT / "workspace" / "research" / "cycles").resolve()
    verified = path.is_relative_to(allowed) and path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == evidence.get("sha256")
    return {**disposition, "evidence_verified": verified, "status": disposition.get("status") if verified else "unknown", "authority_effect": "none"}


@strategy_state_writer
def command_research_disposition(args: argparse.Namespace):
    if not IDENTIFIER.fullmatch(args.id) or not VERSION.fullmatch(args.version):
        raise CliError(2, "invalid_strategy_identity", "策略身分無效")
    get_registered(args.id, args.version)
    path = state_path(args.id, args.version)
    before = path.read_bytes()
    state = json.loads(before)
    if state.get("stage") not in ("idea", "backtested") or state.get("portfolio_eligible") is True:
        raise CliError(5, "research_disposition_operational_strategy", "此命令只整理尚未取得營運資格的研究版本")
    allowed = {"retired", "needs_evidence", "watch", "reference_only", "promising_unqualified"}
    if args.status not in allowed or len(args.reason.strip()) < 8:
        raise CliError(2, "research_disposition_invalid", "研究狀態與具體原因必須明確")
    evidence_path = (ROOT / args.evidence).resolve()
    if not evidence_path.is_relative_to((ROOT / "workspace" / "research" / "cycles").resolve()) or not evidence_path.is_file() or evidence_path.suffix not in (".yaml", ".yml", ".md"):
        raise CliError(2, "research_disposition_evidence_invalid", "必須引用現行研究結論")
    evidence = {"path": evidence_path.relative_to(ROOT).as_posix(), "sha256": hashlib.sha256(evidence_path.read_bytes()).hexdigest()}
    item = {"status": args.status, "reason": args.reason.strip(), "evidence": evidence, "authority_effect": "none"}
    existing = state.get("research_disposition", {})
    replayed = all(existing.get(key) == value for key, value in item.items())
    if not args.dry_run and not replayed:
        item["recorded_at"] = datetime.now(TAIPEI).isoformat()
        state["research_disposition"] = item
        state.setdefault("history", []).append({"event": "research_disposition_recorded", **item})
        pending = path.with_suffix(".research-disposition.pending")
        owned = False
        try:
            with pending.open("x", encoding="utf-8", newline="\n") as stream:
                owned = True
                stream.write(json.dumps(state, ensure_ascii=False, indent=2) + "\n")
            if path.read_bytes() != before:
                raise CliError(7, "strategy_state_changed", "策略狀態已被其他工作修改，未覆寫")
            os.replace(pending, path)
        finally:
            if owned:
                pending.unlink(missing_ok=True)
    return wrap("research-disposition", data={"strategy_id": args.id, "version": args.version, "stage": state["stage"], "research_disposition": existing if replayed else item, "dry_run": args.dry_run, "replayed": replayed, "lifecycle_effect": "none", "paper_effect": "none", "live_effect": "none"}), 0


def command_evidence(args: argparse.Namespace):
    value, path, digest = get_registered(args.id, args.version)
    registration = value.get("registration", {})
    return wrap(
        "evidence",
        data={
            "strategy_id": args.id,
            "version": args.version,
            "stage": load_state(args.id, args.version).get("stage"),
            "library_sha256": digest,
            "source_sha256": registration.get("source_sha256"),
        },
        evidence=[{"type": "strategy", "path": str(path), "sha256": digest}],
    ), 0


@strategy_state_writer
def command_transition(args: argparse.Namespace):
    get_registered(args.id, args.version)
    if args.to != "backtested":
        raise CliError(2, "transition_not_allowed", "目前只允許轉換至 backtested")
    run_path = BACKTEST_ROOT / f"{args.evidence}.json"
    if not run_path.is_file():
        raise CliError(2, "evidence_not_found", "Backtest Run 不存在")
    run = json.loads(run_path.read_text(encoding="utf-8"))
    if run.get("strategy_id") != args.id or run.get("strategy_version") != args.version:
        raise CliError(4, "evidence_mismatch", "Backtest Run 與策略版本不一致")
    path = state_path(args.id, args.version)
    state = load_state(args.id, args.version)
    if state.get("stage") == "backtested":
        existing = {item.get("evidence") for item in state.get("history", [])}
        if args.evidence not in existing:
            state.setdefault("history", []).append(
                {"from": "backtested", "to": "backtested", "at": now(), "evidence": args.evidence}
            )
    elif state.get("stage") == "idea":
        state["stage"] = "backtested"
        state.setdefault("history", []).append(
            {"from": "idea", "to": "backtested", "at": now(), "evidence": args.evidence}
        )
    else:
        raise CliError(2, "transition_not_allowed", "目前階段不可轉換至 backtested")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return wrap(
        "transition",
        data={
            "strategy_id": args.id,
            "version": args.version,
            "stage": state["stage"],
            "evidence": args.evidence,
            "artifact": str(path),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        },
    ), 0


def load_qualification_reference(
    reference: dict[str, Any],
    label: str,
) -> tuple[dict[str, Any], Path, str]:
    if not isinstance(reference, dict):
        raise CliError(4, "qualification_evidence_invalid", f"{label}引用無效")
    path_value = reference.get("artifact")
    expected = str(reference.get("sha256", "")).lower()
    if not isinstance(path_value, str) or not SHA256.fullmatch(expected):
        raise CliError(4, "qualification_evidence_invalid", f"{label}缺少Artifact或SHA-256")
    path = Path(path_value)
    if not path.is_absolute():
        path = ROOT / path
    path = path.resolve()
    try:
        path.relative_to(ROOT.resolve())
    except ValueError as exc:
        raise CliError(4, "qualification_evidence_invalid", f"{label}必須位於Repository") from exc
    if not path.is_file():
        raise CliError(4, "qualification_evidence_missing", f"{label}不存在")
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual != expected:
        raise CliError(4, "qualification_evidence_hash_mismatch", f"{label} SHA-256不符")
    try:
        value = (
            json.loads(path.read_text(encoding="utf-8"))
            if path.suffix.lower() == ".json"
            else yaml.safe_load(path.read_text(encoding="utf-8"))
        )
    except Exception as exc:
        raise CliError(4, "qualification_evidence_invalid", f"{label}格式無效") from exc
    if not isinstance(value, dict):
        raise CliError(4, "qualification_evidence_invalid", f"{label}必須是物件")
    return value, path, actual


@strategy_state_writer
def command_admit_provisional(args: argparse.Namespace):
    """Record an existing bounded admission; never activate Runtime or Live."""
    if not IDENTIFIER.fullmatch(args.id) or not VERSION.fullmatch(args.version):
        raise CliError(2,"invalid_strategy_identity","策略身分無效")
    registration,_,_=get_registered(args.id,args.version)
    candidate=registration["candidate"]
    path=state_path(args.id,args.version);before=path.read_bytes();state=json.loads(before)
    if state.get("validation_status") in {"rejected","needs_revision"} or state.get("integrity_rejected_before_backtested") is True:
        raise CliError(5,"provisional_validation_rejected","已被 Validation 拒絕的版本不得轉入 Provisional")
    admission_path=(ROOT/args.admission).resolve()
    if not admission_path.is_relative_to((ROOT/"workspace/validation/provisional-paper").resolve()) or admission_path.is_symlink():
        raise CliError(5,"provisional_admission_path_invalid","必須引用正式 Provisional admission")
    raw=admission_path.read_bytes();reference={"path":admission_path.relative_to(ROOT).as_posix(),"sha256":hashlib.sha256(raw).hexdigest()}
    artifact=json.loads(raw)
    probe={**state,"provisional_paper_admission":reference}
    validate_provisional_paper_state(probe,args.id,args.version)
    lane=candidate.get("market",{}).get("lane","day")
    if candidate.get("provisional_paper_admission")!=reference or candidate.get("market",{}).get("product")!="TMF" or candidate.get("market",{}).get("session")!="day" or lane not in {"day","multi_day"}:
        raise CliError(5,"provisional_candidate_mismatch","Library 與 admission 或日盤範圍不一致")
    def bound(value,label):
        if not isinstance(value,dict) or not str(value.get("path","")).startswith("workspace/") or not SHA256.fullmatch(str(value.get("sha256",""))) or any(part.startswith(".env") for part in Path(value["path"]).parts):
            raise CliError(5,"provisional_reference_invalid",label+" 缺少正式來源")
        path=(ROOT/value["path"]).resolve()
        if not path.is_relative_to((ROOT/"workspace").resolve()):raise CliError(5,"provisional_reference_invalid",label+" 離開 workspace")
        raw=path.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=value["sha256"]:raise CliError(5,"provisional_reference_drift",label+" SHA-256 漂移")
        document=yaml.safe_load(raw)
        if not isinstance(document,dict):raise CliError(5,"provisional_reference_invalid",label+" 格式無效")
        return document
    source=bound(artifact.get("candidate_source"),"Provisional candidate")
    try: expected=assess_provisional_admission(source)
    except ProvisionalPaperError as exc: raise CliError(5,"provisional_assessment_invalid",str(exc)) from exc
    assessment=artifact.get("assessment")
    if expected!=assessment or expected.get("status")!="pending" or expected.get("strategy_id")!=args.id or expected.get("version")!=args.version or expected.get("frozen_contract_sha256")!=expected.get("data_contract_reference",{}).get("sha256") or expected.get("lane","day")!=lane:
        raise CliError(5,"provisional_assessment_mismatch","Admission 不符合來源的既有規則")
    # The frozen rerun's environment names its reference: development since
    # 2026-10-22, aws_development for the evidence recorded before.
    environment=expected.get("evidence_environment")
    if environment not in {"development","aws_development"}:
        raise CliError(5,"provisional_assessment_mismatch","凍結重跑不是 Development 環境")
    evidence=bound(expected.get(environment+"_evidence_reference"),"Development evidence")
    contract=bound(expected.get("data_contract_reference"),"Frozen safety contract")
    signal=bound(expected.get("paper_signal_config_reference"),"Frozen signal config")
    subject=evidence.get("frozen_subject",{})
    hypothesis=bound({"path":subject.get("hypothesis"),"sha256":subject.get("hypothesis_sha256")},"Frozen hypothesis")
    engine=candidate.get("engine_id");parameters=candidate.get("parameters",{});costs=candidate.get("cost_assumption",{})
    schema=contract.get("paper_signal_contract_schema_version")
    if schema==2:
        frozen=hypothesis.get("execution_contract",{})
        stop=frozen.get("protective_stop_points")
        if (contract.get("execution_hypothesis_reference")!={"path":subject.get("hypothesis"),"sha256":subject.get("hypothesis_sha256")}
            or candidate.get("execution_contract")!=frozen or contract.get("signal",{}).get("opening_gap_filter")!="none"
            or any(key in hypothesis.get("parameters",{}) or key in parameters for key in ("maximum_directional_gap_return","maximum_directional_gap_percentile"))
            or frozen.get("product")!="TMF" or frozen.get("session")!="day" or frozen.get("maximum_contracts")!=1
            or frozen.get("entry_at")!="08:47" or frozen.get("exit_at")!="13:43"
            or frozen.get("stress_round_trip_cost_twd")!=contract.get("risk",{}).get("stress_cost_buffer_twd")
            or frozen.get("maximum_planned_loss_twd")!=expected["frozen_planned_loss_twd"]):
            raise CliError(5,"provisional_signal_contract_mismatch","Paper 執行規則未綁定凍結研究")
    elif schema==1:
        stop=parameters.get("protective_stop_points")
        if (parameters.get("maximum_directional_gap_return")!=contract.get("signal",{}).get("maximum_directional_gap_return") or parameters.get("maximum_directional_gap_return")!=0.1
            or hypothesis.get("parameters",{}).get("protective_stop_points")!=stop or signal.get("protective_stop_points")!=stop
            or hypothesis.get("parameters",{}).get("force_flat_at")!=parameters.get("force_flat_at") or parameters.get("force_flat_at")!="13:43" or signal.get("earlier_exit_at")!="13:43"):
            raise CliError(5,"provisional_signal_contract_mismatch","既有策略的開盤與退出規則不同")
    elif schema==3:
        # Multi-day lane: the frozen hypothesis `execution` block, the Candidate's
        # multi_day declaration, the contract's holding block and the assessed
        # candidate must all state the same holding, exposure and stop.
        frozen=hypothesis.get("execution",{})
        stop=hypothesis.get("parameters",{}).get("protective_stop_points")
        declared=candidate.get("multi_day",{});holding=contract.get("holding",{})
        if (lane!="multi_day" or contract.get("lane")!="multi_day"
            or contract.get("execution_hypothesis_reference")!={"path":subject.get("hypothesis"),"sha256":subject.get("hypothesis_sha256")}
            or frozen.get("maximum_contracts")!=1 or hypothesis.get("regime_gate")!="none"
            or holding.get("maximum_trading_days")!=declared.get("maximum_holding_trading_days") or holding.get("maximum_trading_days")!=expected.get("maximum_holding_trading_days")
            or holding.get("weekend_holding")!=declared.get("weekend_holding") or holding.get("weekend_holding")!=expected.get("weekend_holding")
            or holding.get("weekend_stress_loss_twd")!=declared.get("weekend_stress_loss_twd") or holding.get("weekend_stress_loss_twd")!=expected.get("weekend_stress_loss_twd")
            or holding.get("overnight_stress_twd")!=declared.get("overnight_stress_twd") or holding.get("overnight_stress_twd")!=expected.get("overnight_stress_twd")
            or holding.get("regime_policy")!=declared.get("regime_policy") or holding.get("regime_policy") not in MULTI_DAY_REGIME_POLICIES
            or holding.get("roll_allowed") is not False or declared.get("roll_allowed") is not False
            or signal.get("protective_stop_points")!=stop
            or any(signal.get(key)!=value for key,value in hypothesis.get("parameters",{}).items())
            or contract.get("exit_schedule")!=MULTI_DAY_EXIT_SCHEDULE):
            raise CliError(5,"provisional_signal_contract_mismatch","Multi-day Paper 執行規則未綁定凍結研究")
    elif schema==4:
        # Day-lane generator with its own frozen minutes (D1): no overnight
        # exposure, its own entry and exit, the 13:43 flatten as backstop.
        frozen=hypothesis.get("execution",{})
        stop=hypothesis.get("parameters",{}).get("protective_stop_points")
        holding=contract.get("holding",{})
        if (lane!="day" or contract.get("lane")!="day" or "multi_day" in candidate
            or contract.get("execution_hypothesis_reference")!={"path":subject.get("hypothesis"),"sha256":subject.get("hypothesis_sha256")}
            or frozen.get("maximum_contracts")!=1 or frozen.get("overnight")!="none" or hypothesis.get("regime_gate")!="none"
            or holding!={"maximum_trading_days":1,"weekend_holding":False,"weekend_stress_loss_twd":0,"overnight_stress_twd":0,"regime_policy":"ignore_after_entry","roll_allowed":False}
            or expected.get("end_of_day_flat_required") is not True
            or signal.get("protective_stop_points")!=stop or signal.get("lane")!="day"
            or any(signal.get(key)!=value for key,value in hypothesis.get("parameters",{}).items())
            or contract.get("exit_schedule")!=DAY_SESSION_SHORT_EXIT_SCHEDULE
            or hypothesis.get("parameters",{}).get("exit_time")!=DAY_SESSION_SHORT_EXIT_SCHEDULE["exit_at"]
            or hypothesis.get("parameters",{}).get("settlement_exit_time")!=DAY_SESSION_SHORT_EXIT_SCHEDULE["settlement_exit_at"]):
            raise CliError(5,"provisional_signal_contract_mismatch","Day-lane 固定時間規則未綁定凍結研究")
    else:
        raise CliError(5,"provisional_signal_contract_mismatch","未知的 Paper 執行契約")
    threshold=contract.get("risk",{}).get("regime_confidence_threshold",0.7) if schema in (3,4) else 0.7
    if schema in (3,4) and (not isinstance(threshold,(int,float)) or isinstance(threshold,bool) or not 0.6<=threshold<=0.85):
        raise CliError(5,"provisional_signal_contract_mismatch","Multi-day Regime 信心門檻必須介於 0.60 與 0.85")
    if (not engine or hypothesis.get("engine_id")!=engine or signal.get("engine_id")!=engine
        or hypothesis.get("hypothesis_id")!=candidate.get("research_lineage",{}).get("hypothesis_id") or not hypothesis.get("hypothesis_id")
        or any(parameters.get(key)!=value for key,value in hypothesis.get("parameters",{}).items())
        or any(candidate.get("regime_eligibility",{}).get(key)!=value for key,value in hypothesis.get("regime_eligibility",{}).items())
        or candidate.get("regime_eligibility",{}).get("minimum_live_market_agent_confidence")!=threshold
        or hypothesis.get("version")!=args.version or hypothesis.get("status")!="frozen" or signal.get("status")!="frozen"
        or hypothesis.get("market",{}).get("product")!="TMF" or hypothesis.get("market",{}).get("session")!="day" or signal.get("product")!="TMF" or signal.get("session")!="day"
        or (schema not in (3,4) and contract.get("exit_schedule")!={"primary_flatten_at":"13:43","independent_safety_at":"13:44"})
        or signal.get("cost_points_per_side")!=costs.get("points_per_side") or evidence.get("baseline",{}).get("cost_points_per_side")!=costs.get("points_per_side")
        or evidence.get("stress",{}).get("cost_points_per_side")!=costs.get("stress_points_per_side") or contract.get("risk",{}).get("stress_cost_buffer_twd")!=costs.get("stress_points_per_side",0)*20):
        raise CliError(5,"provisional_signal_contract_mismatch","實際 Hypothesis、Signal、成本或退出規則未綁定")
    baseline=evidence.get("baseline",{}).get("metrics",{});stress=evidence.get("stress",{}).get("metrics",{})
    for metrics in (baseline,stress):
        count=metrics.get("round_trips")
        if not isinstance(count,int) or isinstance(count,bool) or count<0:
            raise CliError(5,"provisional_frozen_evidence_mismatch","Development 交易次數須為非負整數")
    def result_twd(metrics,key,allow_empty=False):
        if key not in metrics:
            raise CliError(5,"provisional_frozen_evidence_mismatch","Development 結果缺少指標，不得視為零")
        value=metrics[key]
        if value is None and allow_empty: return None
        if not isinstance(value,(int,float)) or isinstance(value,bool) or not math.isfinite(value):
            raise CliError(5,"provisional_frozen_evidence_mismatch","Development 結果指標無效")
        return value*10
    baseline_net=result_twd(baseline,"net_pnl_points")
    stress_net=result_twd(stress,"net_pnl_points")
    without_winner=result_twd(stress,"net_without_largest_winner_points",expected["complete_round_trips"]==0)
    risk=contract.get("risk",{})
    if (evidence.get("environment")!=environment or evidence.get("integrity",{}).get("data_integrity_passed") is not True
        or evidence.get("frozen_subject",{}).get("hypothesis_sha256")!=candidate.get("research_lineage",{}).get("hypothesis_fingerprint")
        or baseline.get("round_trips")!=expected["complete_round_trips"] or stress.get("round_trips")!=expected["complete_round_trips"]
        or baseline_net!=expected["normal_cost_net_twd"] or stress_net!=expected["stress_cost_net_twd"]
        or without_winner!=expected["net_without_largest_winner_twd"]
        or contract.get("strategy_id")!=args.id or contract.get("version")!=args.version or contract.get("status")!="frozen"
        or contract.get("product")!="TMF" or contract.get("session")!="day" or risk.get("maximum_contracts")!=1
        or risk.get("protective_stop_points")!=stop
        or risk.get("stress_cost_buffer_twd",0)<80 or risk.get("protective_stop_points",0)*10+risk.get("stress_cost_buffer_twd",0)!=expected["frozen_planned_loss_twd"]
        or risk.get("maximum_planned_loss_twd")!=expected["frozen_planned_loss_twd"] or risk.get("absolute_paper_cap_twd")!=4000 or risk.get("simulation") is not True or risk.get("live_effect")!="none"):
        raise CliError(5,"provisional_frozen_evidence_mismatch","Development 結果、策略版本或凍結風險不一致")
    replayed=state.get("stage")=="provisional_paper" and state.get("provisional_paper_admission")==reference
    if not replayed and (state.get("stage") not in {"idea","backtested"} or state.get("portfolio_eligible") is True or state.get("live_eligible") is True):
        raise CliError(5,"provisional_stage_transition_rejected","只能登記尚未啟用的研究版本")
    if not replayed:
        state.setdefault("history",[]).append({"from":state["stage"],"to":"provisional_paper","at":now(),"event":"provisional_paper_admitted","evidence":reference["sha256"]})
        state.update(stage="provisional_paper",portfolio_evaluation_eligible=True,portfolio_eligible=True,qualification_authority=False,provisional_paper_admission=reference,paper_activated=False,live_eligible=False)
    if not args.dry_run and not replayed:
        pending=path.with_suffix(".admission.pending");owned=False
        try:
            with pending.open("x",encoding="utf-8",newline="\n") as stream:
                owned=True;stream.write(json.dumps(state,ensure_ascii=False,indent=2)+"\n")
            if path.read_bytes()!=before:raise CliError(7,"strategy_state_changed","策略狀態已改變，未覆寫")
            os.replace(pending,path)
        finally:
            if owned:pending.unlink(missing_ok=True)
    return wrap("admit-provisional",data={"strategy_id":args.id,"version":args.version,"stage":"provisional_paper","admission":reference,"artifact":str(path),"sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"dry_run":args.dry_run,"replayed":replayed,"qualification_authority":False,"paper_activated":False,"risk_approved":False,"broker_authorized":False,"live_effect":"none"}),0


@strategy_state_writer
def command_activate_experimental(args: argparse.Namespace):
    get_registered(args.id, args.version)
    qualification, qualification_path, qualification_hash = load_yaml(args.qualification)
    if (
        int(qualification.get("qualification_schema_version", 0)) != 1
        or qualification.get("decision") != "eligible_for_experimental_paper"
        or qualification.get("strategy_id") != args.id
        or str(qualification.get("strategy_version")) != str(args.version)
        or qualification.get("decision_owner")
        != "Validation Agent_and_Portfolio Agent"
        or not qualification.get("rationale")
    ):
        raise CliError(4, "experimental_qualification_invalid", "Experimental Paper Qualification內容無效")
    required_gates = {
        "successful_backtest",
        "evidence_integrity",
        "realistic_cost_resilience",
        "actual_product_account_risk",
        "deterministic_signal_runtime",
        "paper_broker_and_reconciliation_available",
        "no_lookahead_or_recursive_bias",
    }
    gates = qualification.get("gates")
    if not isinstance(gates, dict) or any(gates.get(name) is not True for name in required_gates):
        raise CliError(5, "experimental_qualification_failed", "Experimental Paper必要閘門未全部通過")
    state = load_state(args.id, args.version)
    previous_stage = state.get("stage")
    if state.get("validation_status") in ("rejected", "needs_revision"):
        raise CliError(5, "experimental_validation_blocked", "已拒絕或需修正的策略不得進Experimental Paper")
    if previous_stage not in (
        "backtested",
        "validated_candidate",
        "suspended",
        "experimental_paper",
    ):
        raise CliError(5, "experimental_stage_invalid", "策略必須先完成Backtest")

    context, context_path, context_hash = load_qualification_reference(
        qualification.get("context"),
        "Experimental Paper Context",
    )
    mandate, mandate_path, mandate_hash = load_qualification_reference(
        qualification.get("mandate"),
        "Investment Mandate",
    )
    baseline, baseline_path, baseline_hash = load_qualification_reference(
        qualification.get("baseline_run"),
        "Baseline Backtest Run",
    )
    realistic, realistic_path, realistic_hash = load_qualification_reference(
        qualification.get("realistic_cost_run"),
        "Realistic Cost Backtest Run",
    )
    stress, stress_path, stress_hash = load_qualification_reference(
        qualification.get("account_risk_stress"),
        "Account Risk Stress",
    )
    bias, bias_path, bias_hash = load_qualification_reference(
        qualification.get("bias_check"),
        "Lookahead／Recursive Bias Check",
    )
    if (
        context.get("status") != "active"
        or context.get("mode") != "experimental_paper_planning"
        or context.get("experimental_paper_activation_approved") is not True
        or qualification.get("task_id") != context.get("task_id")
        or str(mandate.get("version")) not in {"2.0.0", "2.0.1"}
        or mandate.get("status") != "approved"
        or mandate.get("agent_authority", {})
        .get("experimental_paper", {})
        .get("activation")
        != "agent_autonomous_after_tool_gates"
    ):
        raise CliError(5, "experimental_context_not_approved", "Context或Mandate未授權Agent啟用Experimental Paper")
    for run, label in ((baseline, "Baseline"), (realistic, "Realistic Cost")):
        metrics = run.get("result", {}).get("metrics", {})
        if (
            run.get("execution_status") != "completed"
            or run.get("strategy_id") != args.id
            or str(run.get("strategy_version")) != str(args.version)
            or run.get("integrity_failure") is not None
            or not isinstance(metrics.get("total_return_price_normalized"), (int, float))
            or metrics.get("total_return_price_normalized") <= 0
        ):
            raise CliError(5, "experimental_backtest_not_qualified", f"{label} Backtest未通過")
    if (
        stress.get("strategy_id") != args.id
        or str(stress.get("strategy_version")) != str(args.version)
        or stress.get("decision") != "account_limits_passed"
        or stress.get("paper_approved") is not False
        or stress.get("live_approved") is not False
    ):
        raise CliError(5, "experimental_account_risk_not_qualified", "帳戶風險壓力測試未通過")
    # The baseline run itself must have survived the automatic lookahead and
    # recursive-dependence reruns; a check of any other run proves nothing.
    if (
        bias.get("bias_check_schema_version") != 1
        or bias.get("decision") != "passed"
        or bias.get("run_id") != baseline.get("run_id")
        or bias.get("run_sha256") != baseline_hash
        or bias.get("strategy_id") != args.id
        or str(bias.get("strategy_version")) != str(args.version)
        or bias.get("qualification_authority") is not False
    ):
        raise CliError(5, "experimental_bias_check_not_passed", "Baseline Backtest未通過Lookahead／Recursive檢查")

    new_state = {
        **state,
        "stage": "experimental_paper",
        "portfolio_evaluation_eligible": True,
        "portfolio_eligible": True,
        "experimental_paper_qualification": {
            "qualification_id": qualification.get("qualification_id"),
            "path": str(qualification_path),
            "sha256": qualification_hash,
            "mandate_sha256": mandate_hash,
            "context_sha256": context_hash,
            "bias_check_sha256": bias_hash,
        },
        "live_eligible": False,
    }
    existing = {
        item.get("evidence")
        for item in new_state.get("history", [])
        if item.get("event") == "experimental_paper_activated"
    }
    if qualification_hash not in existing:
        new_state.setdefault("history", []).append(
            {
                "from": previous_stage,
                "to": "experimental_paper",
                "at": now(),
                "event": "experimental_paper_activated",
                "evidence": qualification_hash,
            }
        )
    if not args.dry_run:
        target = state_path(args.id, args.version)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(new_state, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        artifact = str(target)
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
    else:
        artifact = None
        digest = None
    evidence = [
        {"type": "experimental_qualification", "path": str(qualification_path), "sha256": qualification_hash},
        {"type": "experimental_context", "path": str(context_path), "sha256": context_hash},
        {"type": "investment_mandate", "path": str(mandate_path), "sha256": mandate_hash},
        {"type": "baseline_backtest", "path": str(baseline_path), "sha256": baseline_hash},
        {"type": "realistic_cost_backtest", "path": str(realistic_path), "sha256": realistic_hash},
        {"type": "account_risk_stress", "path": str(stress_path), "sha256": stress_hash},
        {"type": "bias_check", "path": str(bias_path), "sha256": bias_hash},
    ]
    return wrap(
        "activate-experimental",
        data={
            "strategy_id": args.id,
            "version": args.version,
            "stage": "experimental_paper",
            "portfolio_eligible": True,
            "live_eligible": False,
            "dry_run": args.dry_run,
            "artifact": artifact,
            "sha256": digest,
        },
        evidence=evidence,
        warnings=["Experimental Paper不使用真實資金，也不構成Live資格"],
    ), 0


@strategy_state_writer
def command_recommend_live(args: argparse.Namespace):
    get_registered(args.id, args.version)
    assessment_path = Path(args.assessment)
    if not assessment_path.is_absolute():
        assessment_path = ROOT / assessment_path
    assessment_path = assessment_path.resolve()
    try:
        assessment_path.relative_to(LIVE_READINESS_VERIFIED_ROOT.resolve())
    except ValueError as exc:
        raise CliError(
            4,
            "live_readiness_source_invalid",
            "Live Readiness驗證結果必須位於受治理的verified目錄",
        ) from exc
    if not assessment_path.is_file() or assessment_path.suffix.lower() != ".json":
        raise CliError(2, "live_readiness_not_found", "Live Readiness驗證結果不存在")
    try:
        assessment = json.loads(assessment_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise CliError(4, "live_readiness_invalid", "Live Readiness驗證結果格式無效") from exc
    if not isinstance(assessment, dict):
        raise CliError(4, "live_readiness_invalid", "Live Readiness驗證結果必須是物件")
    checks = assessment.get("checks")
    checks = checks if isinstance(checks, list) else []
    if (
        assessment.get("source_tool") != "report"
        or assessment.get("command") != "live-readiness"
        or assessment.get("verified") is not True
        or assessment.get("decision") != "recommend_first_live"
        or assessment.get("all_evidence_hash_bound") is not True
        or assessment.get("human_approval_required_for_live") is not True
        or assessment.get("live_activation") is not False
        or assessment.get("capital_effect") != "none"
        or not checks
        or any(
            not isinstance(item, dict) or item.get("passed") is not True
            for item in checks
        )
    ):
        raise CliError(
            5,
            "live_readiness_not_recommended",
            "Live Readiness尚未確定性建議首次Live",
        )
    if (
        assessment.get("strategy_id") != args.id
        or str(assessment.get("strategy_version")) != str(args.version)
    ):
        raise CliError(4, "live_readiness_strategy_mismatch", "Live Readiness與策略版本不一致")
    assessment_hash = hashlib.sha256(assessment_path.read_bytes()).hexdigest()
    state = load_state(args.id, args.version)
    previous_stage = state.get("stage")
    if previous_stage not in ("experimental_paper", "live_eligible"):
        raise CliError(5, "live_recommendation_stage_invalid", "策略必須先處於Experimental Paper")
    if state.get("portfolio_eligible") is not True:
        raise CliError(5, "live_recommendation_portfolio_invalid", "策略尚未取得Portfolio資格")
    recommendation_id = f"live-rec-{assessment_hash[:20]}"
    recommendation = {
        "schema_version": "1",
        "recommendation_id": recommendation_id,
        "created_at": assessment.get("created_at"),
        "decision_owner": "Validation Agent_and_Portfolio Agent",
        "decision": "live_eligible",
        "strategy_id": args.id,
        "strategy_version": args.version,
        "live_readiness": {
            "verification_id": assessment.get("verification_id"),
            "path": str(assessment_path),
            "sha256": assessment_hash,
        },
        "human_approval_required_for_first_live": True,
        "live_activation": False,
        "capital_effect": "none",
        "broker_order_effect": "none",
    }
    recommendation_text = (
        json.dumps(recommendation, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    )
    recommendation_path = LIVE_RECOMMENDATION_ROOT / f"{recommendation_id}.json"
    new_state = {
        **state,
        "stage": "live_eligible",
        "portfolio_eligible": True,
        "live_eligible": True,
        "live_recommendation": {
            "recommendation_id": recommendation_id,
            "path": str(recommendation_path),
            "sha256": hashlib.sha256(recommendation_text.encode("utf-8")).hexdigest(),
        },
    }
    existing = {
        item.get("evidence")
        for item in new_state.get("history", [])
        if item.get("event") == "live_eligible_recommended"
    }
    if assessment_hash not in existing:
        new_state.setdefault("history", []).append(
            {
                "from": previous_stage,
                "to": "live_eligible",
                "at": now(),
                "event": "live_eligible_recommended",
                "evidence": assessment_hash,
            }
        )
    if not args.dry_run:
        recommendation_path.parent.mkdir(parents=True, exist_ok=True)
        if (
            recommendation_path.exists()
            and recommendation_path.read_text(encoding="utf-8") != recommendation_text
        ):
            raise CliError(7, "live_recommendation_conflict", "既有Live Recommendation不可覆寫")
        if not recommendation_path.exists():
            recommendation_path.write_text(recommendation_text, encoding="utf-8")
        target = state_path(args.id, args.version)
        target.write_text(
            json.dumps(new_state, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        state_artifact = str(target)
        state_hash = hashlib.sha256(target.read_bytes()).hexdigest()
    else:
        state_artifact = None
        state_hash = None
    return wrap(
        "recommend-live",
        data={
            "strategy_id": args.id,
            "version": args.version,
            "stage": "live_eligible",
            "portfolio_eligible": True,
            "live_eligible": True,
            "recommendation_id": recommendation_id,
            "recommendation_artifact": None if args.dry_run else str(recommendation_path),
            "state_artifact": state_artifact,
            "state_sha256": state_hash,
            "dry_run": args.dry_run,
            "live_activation": False,
            "capital_effect": "none",
        },
        evidence=[
            {
                "type": "verified_live_readiness",
                "path": str(assessment_path),
                "sha256": assessment_hash,
            }
        ],
        warnings=["live_eligible只代表Agent建議；首次Live、入金與實際委託仍須人類批准"],
    ), 0


@strategy_state_writer
def command_deactivate_experimental(args: argparse.Namespace):
    get_registered(args.id, args.version)
    state = load_state(args.id, args.version)
    # A provisional Paper strategy leaves the roster the same way: its
    # admission stays on record, only the stage stops the daily roster.
    source_stage = state.get("stage")
    if source_stage not in ("experimental_paper", "provisional_paper"):
        raise CliError(5, "experimental_stage_invalid", "只有Experimental或Provisional Paper策略可停用或退役")
    if args.to not in ("suspended", "retired") or len(args.reason.strip()) < 8:
        raise CliError(2, "experimental_deactivation_invalid", "目標或Agent理由無效")
    new_state = {
        **state,
        "stage": args.to,
        "portfolio_eligible": False,
        "live_eligible": False,
    }
    new_state.setdefault("history", []).append(
        {
            "from": source_stage,
            "to": args.to,
            "at": now(),
            "event": f"{source_stage}_{args.to}",
            "reason": args.reason.strip(),
        }
    )
    if not args.dry_run:
        target = state_path(args.id, args.version)
        target.write_text(
            json.dumps(new_state, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        artifact = str(target)
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
    else:
        artifact = None
        digest = None
    return wrap(
        "deactivate-experimental",
        data={
            "strategy_id": args.id,
            "version": args.version,
            "stage": args.to,
            "portfolio_eligible": False,
            "dry_run": args.dry_run,
            "artifact": artifact,
            "sha256": digest,
        },
    ), 0


@strategy_state_writer
def command_record_validation(args: argparse.Namespace):
    get_registered(args.id, args.version)
    validation_path = VALIDATION_ROOT / f"{args.validation}.json"
    if not validation_path.is_file():
        raise CliError(2, "validation_not_found", "Validation Result 不存在")
    validation = json.loads(validation_path.read_text(encoding="utf-8"))
    if (
        validation.get("validation_id") != args.validation
        or validation.get("strategy_id") != args.id
        or str(validation.get("strategy_version")) != str(args.version)
    ):
        raise CliError(4, "validation_mismatch", "Validation Result 與策略版本不一致")
    decision = validation.get("decision")
    if decision not in ("rejected", "needs_revision", "validated_candidate"):
        raise CliError(4, "validation_invalid", "Validation Decision 無效")
    state = load_state(args.id, args.version)
    integrity_rejected_before_backtest = False
    if state.get("stage") == "idea":
        integrity_rejected_before_backtest = (
            decision == "rejected"
            and validation.get("short_circuit_reason") == "integrity_failure"
        )
        if not integrity_rejected_before_backtest:
            raise CliError(2, "validation_stage_invalid", "策略必須先完成 backtested")
        checks = validation.get("checks", [])
        integrity_check = next(
            (
                item
                for item in checks
                if item.get("rule") == "backtest_integrity_failure"
                and item.get("gate") == "integrity"
                and item.get("failure_effect") == "rejected"
                and item.get("passed") is False
            ),
            None,
        )
        failed_evidence = next(
            (
                item
                for item in validation.get("evidence", [])
                if item.get("type") == "failed_baseline_run"
            ),
            None,
        )
        if integrity_check is None or not isinstance(failed_evidence, dict):
            raise CliError(4, "integrity_rejection_invalid", "完整性拒絕缺少必要證據")
        failed_path = Path(str(failed_evidence.get("path", ""))).resolve()
        try:
            failed_path.relative_to(BACKTEST_ROOT.resolve())
        except ValueError as exc:
            raise CliError(
                4,
                "integrity_rejection_invalid",
                "Failed Run 必須位於 Backtest Run 工作區",
            ) from exc
        if (
            not failed_path.is_file()
            or hashlib.sha256(failed_path.read_bytes()).hexdigest()
            != failed_evidence.get("sha256")
        ):
            raise CliError(4, "integrity_rejection_invalid", "Failed Run 雜湊驗證失敗")
        failed_run = json.loads(failed_path.read_text(encoding="utf-8"))
        if (
            failed_run.get("execution_status") != "failed"
            or failed_run.get("result") is not None
            or failed_run.get("strategy_id") != args.id
            or str(failed_run.get("strategy_version")) != str(args.version)
            or not isinstance(failed_run.get("integrity_failure"), dict)
        ):
            raise CliError(4, "integrity_rejection_invalid", "Failed Run 內容無效")
    elif state.get("stage") not in ("backtested", "validated_candidate"):
        raise CliError(2, "validation_stage_invalid", "策略必須先完成 backtested")
    previous_stage = state["stage"]
    next_stage = (
        "idea"
        if integrity_rejected_before_backtest
        else ("validated_candidate" if decision == "validated_candidate" else "backtested")
    )
    new_state = {
        **state,
        "stage": next_stage,
        "validation_status": decision,
        "validation_id": args.validation,
        "portfolio_evaluation_eligible": decision == "validated_candidate",
        "portfolio_eligible": False,
        "integrity_rejected_before_backtested": integrity_rejected_before_backtest,
    }
    existing = {
        item.get("evidence")
        for item in new_state.get("history", [])
        if item.get("event") == f"validation_{decision}"
    }
    if args.validation not in existing:
        new_state.setdefault("history", []).append(
            {
                "from": previous_stage,
                "to": next_stage,
                "at": now(),
                "event": f"validation_{decision}",
                "evidence": args.validation,
            }
        )
    if not args.dry_run:
        path = state_path(args.id, args.version)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(new_state, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        artifact = str(path)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
    else:
        artifact = None
        digest = None
    return wrap(
        "record-validation",
        data={
            "strategy_id": args.id,
            "version": args.version,
            "stage": next_stage,
            "validation_status": decision,
            "validation_id": args.validation,
            "portfolio_evaluation_eligible": decision == "validated_candidate",
            "portfolio_eligible": False,
            "integrity_rejected_before_backtested": integrity_rejected_before_backtest,
            "dry_run": args.dry_run,
            "artifact": artifact,
            "sha256": digest,
        },
        evidence=[
            {
                "type": "validation_result",
                "path": str(validation_path),
                "sha256": hashlib.sha256(validation_path.read_bytes()).hexdigest(),
            }
        ],
    ), 0


def build_parser() -> argparse.ArgumentParser:
    root = Parser(prog="strategy")
    commands = root.add_subparsers(dest="command", required=True)
    disposition = commands.add_parser("research-disposition")
    disposition.add_argument("--id", required=True)
    disposition.add_argument("--version", required=True)
    disposition.add_argument("--status", required=True, choices=("retired", "needs_evidence", "watch", "reference_only", "promising_unqualified"))
    disposition.add_argument("--evidence", required=True)
    disposition.add_argument("--reason", required=True)
    disposition.add_argument("--dry-run", action="store_true")
    disposition.set_defaults(handler=command_research_disposition, label="research-disposition")
    health = commands.add_parser("health")
    health.set_defaults(handler=command_health, label="health")
    register = commands.add_parser("register")
    register.add_argument("--file", required=True)
    register.set_defaults(handler=command_register, label="register")
    listing = commands.add_parser("list")
    listing.add_argument("--status")
    listing.set_defaults(handler=command_list, label="list")
    show = commands.add_parser("show")
    show.add_argument("--id", required=True)
    show.add_argument("--version", required=True)
    show.set_defaults(handler=command_show, label="show")
    evidence = commands.add_parser("evidence")
    evidence.add_argument("--id", required=True)
    evidence.add_argument("--version", required=True)
    evidence.set_defaults(handler=command_evidence, label="evidence")
    evaluate = commands.add_parser("evaluate")
    evaluate.add_argument("--id", required=True)
    evaluate.add_argument("--version", required=True)
    evaluate.add_argument("--data", required=True)
    evaluate.add_argument("--config", required=True)
    evaluate.add_argument("--as-of", required=True)
    evaluate.add_argument(
        "--purpose",
        choices=("research", "paper", "live"),
        default="research",
    )
    evaluate.add_argument("--market-regime")
    evaluate.add_argument("--session-evidence")
    evaluate.add_argument("--dry-run", action="store_true")
    evaluate.set_defaults(handler=command_evaluate, label="evaluate")
    transition = commands.add_parser("transition")
    transition.add_argument("--id", required=True)
    transition.add_argument("--version", required=True)
    transition.add_argument("--to", required=True)
    transition.add_argument("--evidence", required=True)
    transition.set_defaults(handler=command_transition, label="transition")
    admit_provisional=commands.add_parser("admit-provisional")
    admit_provisional.add_argument("--id",required=True)
    admit_provisional.add_argument("--version",required=True)
    admit_provisional.add_argument("--admission",required=True)
    admit_provisional.add_argument("--dry-run",action="store_true")
    admit_provisional.set_defaults(handler=command_admit_provisional,label="admit-provisional")
    activate_experimental = commands.add_parser("activate-experimental")
    activate_experimental.add_argument("--id", required=True)
    activate_experimental.add_argument("--version", required=True)
    activate_experimental.add_argument("--qualification", required=True)
    activate_experimental.add_argument("--dry-run", action="store_true")
    activate_experimental.set_defaults(
        handler=command_activate_experimental,
        label="activate-experimental",
    )
    deactivate_experimental = commands.add_parser("deactivate-experimental")
    deactivate_experimental.add_argument("--id", required=True)
    deactivate_experimental.add_argument("--version", required=True)
    deactivate_experimental.add_argument(
        "--to",
        choices=("suspended", "retired"),
        required=True,
    )
    deactivate_experimental.add_argument("--reason", required=True)
    deactivate_experimental.add_argument("--dry-run", action="store_true")
    deactivate_experimental.set_defaults(
        handler=command_deactivate_experimental,
        label="deactivate-experimental",
    )
    recommend_live = commands.add_parser("recommend-live")
    recommend_live.add_argument("--id", required=True)
    recommend_live.add_argument("--version", required=True)
    recommend_live.add_argument("--assessment", required=True)
    recommend_live.add_argument("--dry-run", action="store_true")
    recommend_live.set_defaults(
        handler=command_recommend_live,
        label="recommend-live",
    )
    record_validation = commands.add_parser("record-validation")
    record_validation.add_argument("--id", required=True)
    record_validation.add_argument("--version", required=True)
    record_validation.add_argument("--validation", required=True)
    record_validation.add_argument("--dry-run", action="store_true")
    record_validation.set_defaults(
        handler=command_record_validation,
        label="record-validation",
    )
    return root


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        args = build_parser().parse_args()
        payload, code = args.handler(args)
    except CliError as exc:
        payload = wrap(
            getattr(locals().get("args"), "label", "parse"),
            status="error",
            error={"code": exc.error_code, "message": exc.message, "details": {}},
        )
        code = exc.exit_code
    except Exception:
        payload = wrap(
            getattr(locals().get("args"), "label", "unknown"),
            status="error",
            error={"code": "internal_error", "message": "Strategy Tool 發生未預期錯誤", "details": {}},
        )
        code = 6
    print(json.dumps(json_safe(payload), ensure_ascii=False, separators=(",", ":")))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
