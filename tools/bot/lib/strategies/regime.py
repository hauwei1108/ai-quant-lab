"""市場狀態（Regime）這一關。

舊 Paper 自 2026-10-29 起，Regime 不是 AI 判斷，是 Runtime 用前一個交易日收完的
TX 日線照固定門檻算的（internal/paperday/regime_shadow.go 的 ObserveRegimeShadow，
規格 rules/market-regime/tmf-daily-3.0.0.yaml）。這裡是同一個算法，數字也來自同一
組登錄的行情指令，只讀本機已經同步好的 TX 日線，不連線：

- `market summary --product TX --session day`：最後一個收完的日盤是哪一天、收盤多少。
- `market indicators --product TX --indicators …`：120 日均線、60 日報酬、20 日波動，
  以及 20 日波動過去 252 個值的 30 與 70 百分位。

兩份答案要讀的是同一批資料、講的是同一天，而且那一天就是行事曆上的前一個交易日；
任何一項對不上都當作算不出來，當天不進場。

- 方向：收盤高於均線且 60 日報酬不低於門檻是 Bull；低於均線且報酬不高於門檻是
  Bear；其餘 Sideway。
- 波動：20 日波動不高於 30 百分位是 Low，不低於 70 百分位是 High，其餘 Normal。
- 信心：資料齊全時是規格寫定的值。

哪些狀態、哪個方向可以進場，寫在凍結的策略版本裡
（strategies/library/<策略>/<版本>.yaml 的 regime_eligibility），判斷的順序和
`strategy evaluate` 的 regime_allows_signal 相同。
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Callable

import yaml

from ..calendar import CalendarUnknown, TradingCalendar
from ..config import BotConfig, ConfigError
from .signal_runtime import ROOT, last_envelope, run_tool

# 規格的 integrity.required_indicators 必須就是這五個：名稱裡寫死了天數與百分位。
INDICATORS = ("sma120", "return60", "volatility20", "volatility20_p30_252", "volatility20_p70_252")
MarketRunner = Callable[[list[str]], tuple[int, str]]
_SPEC = re.compile(r"rules/market-regime/[a-z0-9][a-z0-9.-]*\.yaml")
_IDENTITY = re.compile(r"[a-z0-9][a-z0-9.-]*")
_DIRECTIONS, _VOLATILITIES, _POSITIONS = ("Bull", "Bear", "Sideway"), ("Low", "Normal", "High"), ("long", "short")


def run_market(arguments: list[str]) -> tuple[int, str]:
    # 兩個行情指令加上訊號程式要在同一個進場時段內做完，所以各只等 25 秒。
    return run_tool("market", arguments, 25)


@dataclass(frozen=True)
class Regime:
    direction: str
    volatility: str
    confidence: float
    source_date: str  # 用哪一個交易日的收盤算的

    def evidence(self) -> dict[str, Any]:
        return {
            "regime_direction": self.direction,
            "regime_volatility": self.volatility,
            "regime_confidence": self.confidence,
            "regime_source_date": self.source_date,
        }


def _real(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _part(raw: Any, *keys: str) -> dict[str, Any]:
    """一層一層往下取對照表；中途不是對照表就回空的。"""
    for key in keys:
        raw = raw.get(key) if isinstance(raw, dict) else None
    return raw if isinstance(raw, dict) else {}


def _read(relative: str, what: str) -> dict[str, Any]:
    try:
        raw = yaml.safe_load((ROOT / relative).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError("bot_config_invalid", f"讀不到{what}：{relative}") from exc
    if not isinstance(raw, dict):
        raise ConfigError("bot_config_invalid", f"{what}的格式不符：{relative}")
    return raw


def _choices(value: Any, allowed: tuple[str, ...]) -> tuple[str, ...] | None:
    """適用條件裡的一份清單；沒寫就是不限（None）。寫了就必須是 allowed 裡的值。"""
    if value is None:
        return None
    if not isinstance(value, list) or not value or any(item not in allowed for item in value):
        raise ConfigError("bot_config_invalid", "凍結的策略版本的 regime_eligibility.applicable 內容不符")
    return tuple(value)


@dataclass(frozen=True)
class Eligibility:
    """凍結的策略版本寫明哪些市場狀態、哪個方向可以進場。"""

    # 每一項：（方向, 可以的波動, 可以的進場方向）；後兩個沒寫就是不限。
    applicable: tuple[tuple[str, tuple[str, ...] | None, tuple[str, ...] | None], ...]
    minimum_confidence: float

    def refusal(self, direction: Any, volatility: Any, side: str) -> str | None:
        """這個狀態下這個方向不能進場的原因；可以進場回 None。"""
        for wanted, volatilities, positions in self.applicable:
            if wanted != direction or (volatilities is not None and volatility not in volatilities):
                continue
            return None if positions is None or side in positions else "position_not_allowed_in_market_regime"
        return "market_regime_not_applicable"


def load_eligibility(config: BotConfig) -> Eligibility:
    """讀這個 bot 的策略版本檔（strategies/library/<策略>/<版本>.yaml）裡的 regime_eligibility。"""
    if not _IDENTITY.fullmatch(config.strategy_id) or not _IDENTITY.fullmatch(config.strategy_version):
        raise ConfigError("bot_config_invalid", "strategy_id 或 strategy_version 不能當成策略版本檔的路徑")
    candidate = _part(_read(f"strategies/library/{config.strategy_id}/{config.strategy_version}.yaml", "凍結的策略版本"), "candidate")
    eligibility = _part(candidate, "regime_eligibility")
    applicable = eligibility.get("applicable")
    minimum = _real(eligibility.get("minimum_live_market_agent_confidence", 1))
    if (
        (candidate.get("strategy_id"), candidate.get("version")) != (config.strategy_id, config.strategy_version)
        or not isinstance(applicable, list)
        or not applicable
        or any(not isinstance(item, dict) or item.get("direction") not in _DIRECTIONS for item in applicable)
        or minimum is None
    ):
        raise ConfigError("bot_config_invalid", "凍結的策略版本沒有可用的 regime_eligibility")
    return Eligibility(
        tuple((item["direction"], _choices(item.get("volatility"), _VOLATILITIES), _choices(item.get("allowed_positions"), _POSITIONS)) for item in applicable),
        minimum,
    )


class RegimeGate:
    def __init__(self, config: BotConfig, calendar: TradingCalendar, spec_path: Any, runner: MarketRunner | None = None) -> None:
        if not isinstance(spec_path, str) or not _SPEC.fullmatch(spec_path):
            raise ConfigError("bot_config_invalid", "plugin_settings.regime_gate 必須是 rules/market-regime/ 下的規格檔")
        spec = _read(spec_path, "Regime 規格")
        bull = _real(_part(spec, "dimensions", "direction", "bull").get("minimum_return"))
        bear = _real(_part(spec, "dimensions", "direction", "bear").get("maximum_return"))
        gap = _part(spec, "integrity").get("maximum_source_calendar_gap_days")
        confidence = _real(_part(spec, "active_selection").get("complete_evidence_confidence"))
        if (
            _part(spec, "active_selection").get("evaluator") != "deterministic_runtime"
            or (_part(spec, "market").get("state_source_product"), _part(spec, "market").get("session")) != ("TX", "day")
            or _part(spec, "integrity").get("required_indicators") != list(INDICATORS)
            or bull is None
            or bull <= 0
            or bear is None
            or bear >= 0
            or isinstance(gap, bool)
            or not isinstance(gap, int)
            or gap < 1
            or confidence is None
            or not 0 < confidence <= 1
        ):
            raise ConfigError("bot_config_invalid", "plugin_settings.regime_gate 指的不是由 Runtime 用 TX 日線照固定門檻算的 Regime 規格")
        self.bull_minimum, self.bear_maximum, self.maximum_gap_days, self.confidence = bull, bear, gap, confidence

        self.eligibility = load_eligibility(config)
        self.calendar = calendar
        self._run = runner or run_market

    def _ask(self, command: str, arguments: list[str]) -> dict[str, Any] | None:
        code, stdout = self._run([command, *arguments])
        envelope = last_envelope(stdout)
        if (
            code != 0
            or envelope is None
            or (envelope.get("tool"), envelope.get("command"), envelope.get("status")) != ("market", command, "ok")
            or not isinstance(envelope.get("data"), dict)
        ):
            return None
        return envelope

    def observe(self, day: date) -> tuple[Regime | None, str]:
        """day 這個交易日開盤前的市場狀態；算不出來時回 None 與原因。"""
        try:
            expected = self.calendar.previous_trading_day(day)
        except CalendarUnknown:
            return None, "regime_unavailable:calendar_unknown"
        summary = self._ask("summary", ["--product", "TX", "--session", "day"])
        if summary is None:
            return None, "regime_unavailable:summary_failed"
        indicators = self._ask("indicators", ["--product", "TX", "--indicators", ",".join(INDICATORS)])
        if indicators is None:
            return None, "regime_unavailable:indicators_failed"
        facts, measures = summary["data"], indicators["data"]
        source = facts.get("date")
        # 最後一個收完的日盤必須就是前一個交易日，兩份答案講的要是同一天，而且離今天不能太久。
        if (
            source != expected.isoformat()
            or facts.get("session_complete") is not True
            or measures.get("data_end") != source
            or (day - expected).days > self.maximum_gap_days
        ):
            return None, "regime_unavailable:source_date_invalid"
        close, latest = _real(_part(facts, "sessions", "position").get("close")), _real(measures.get("latest_close"))
        sma, change, volatility, low, high = (_real(_part(measures, "indicators").get(name)) for name in INDICATORS)
        if (
            None in (close, latest, sma, change, volatility, low, high)
            or min(close, latest, sma, volatility, low, high) <= 0
            or latest != close
            or low > high
            or (facts.get("product"), facts.get("requested_session")) != ("TX", "day")
            or (measures.get("product"), measures.get("session")) != ("TX", "day")
        ):
            return None, "regime_unavailable:evidence_incomplete"
        direction = "Bull" if close > sma and change >= self.bull_minimum else "Bear" if close < sma and change <= self.bear_maximum else "Sideway"
        level = "Low" if volatility <= low else "High" if volatility >= high else "Normal"
        # 兩個指令讀到的資料檔要一模一樣（清單連同每個檔的雜湊）。
        if summary.get("evidence") != indicators.get("evidence"):
            return None, "regime_unavailable:evidence_mismatch"
        return Regime(direction, level, self.confidence, source), ""

    def refusal(self, regime: Regime, side: str) -> str | None:
        """這個狀態下這個方向不能進場的原因；可以進場回 None。"""
        if regime.confidence < self.eligibility.minimum_confidence:
            return "market_regime_confidence_below_minimum"
        return self.eligibility.refusal(regime.direction, regime.volatility, side)
