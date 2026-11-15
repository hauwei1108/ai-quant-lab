"""盤前就有訊號、開盤後進場、當天出場的日盤策略。S3 連跌三天做多、類股相對強弱共用。

訊號本身不寫在這裡：由回測用的同一份 Signal Runtime（`backtest signal`）依
凍結設定算出，只讀前一個交易日以前收完的資料。這個檔只做凍結規則裡屬於
執行的部分：

- 方向：只有設定檔寫明的方向與訊號原因才進場，其他答案一律當天空手。
- 契約：訊號程式把這一筆綁在當天與一個契約月份上，那個月份必須是當天的近月；
  不是就不進場。
- 進場：進場時間起的時段內判斷一次；過了時段就是當天空手，不補單。
- 出場：出場時間一到就出場；日內策略不留倉。

凍結規則另有要求時，在設定檔打開（S3 都不用，類股相對強弱三個都要）：

- previous_session_field：訊號答案裡這個欄位的日期必須是前一個交易日。訊號程式
  自己只擋「隔太久」，前一個交易日的資料沒到時它會拿更早一天的來算。
- regime_gate：前一個交易日收盤的市場狀態（Regime）要是凍結的策略版本寫明可以
  進場的那幾種，算法見 regime.py。
- opening_gap_guard：訊號程式給了前一個交易日的收盤與跳空上限；當盤的開盤價順著
  進場方向跳空超過上限就不進場。
"""
from __future__ import annotations

import math
import re
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from ..book import Position
from ..calendar import CalendarUnknown, TradingCalendar
from ..config import BotConfig, ConfigError, clock_setting, grace_setting
from ..market import Market, MarketUnavailable
from . import EntryDecision
from .regime import MarketRunner, RegimeGate
from .signal_runtime import CODE, SignalRunner, ask, configured_entry, run_signal, signal_settings

TAIPEI = ZoneInfo("Asia/Taipei")
_MONTH = re.compile(r"[0-9]{6}")
# 訊號程式的答案裡，除了方向與原因之外，連同判斷一起記進帳本的數字（有才記）。
_SIGNAL_DETAIL = ("historical_regime_information_date", "relative_return", "lower_threshold", "upper_threshold")


def _gap_limit(guard: Any, bound: dict[str, str]) -> tuple[float, float] | None:
    """訊號程式給的開盤跳空條件：（前一個交易日的收盤, 順著進場方向最多可以跳空的比例）。

    格式不對、數字不合理，或綁的不是這一天這個契約，就回 None。
    """
    if not isinstance(guard, dict) or {key: guard.get(key) for key in bound} != bound:
        return None
    prior_close, maximum = guard.get("prior_close"), guard.get("maximum_directional_gap_return")
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) for value in (prior_close, maximum)):
        return None
    if prior_close <= 0 or not 0 <= maximum < 1:
        return None
    return float(prior_close), float(maximum)


class DailyOpen:
    def __init__(
        self,
        config: BotConfig,
        calendar: TradingCalendar,
        *,
        signal_runner: SignalRunner | None = None,
        market_runner: MarketRunner | None = None,
    ) -> None:
        settings = config.plugin_settings
        self.config, self.calendar = config, calendar
        self.entry_time = clock_setting(settings, "entry_time")
        self.exit_time = clock_setting(settings, "exit_time")
        self.entry_grace = grace_setting(settings)
        self.signal_config, self.entry_signals = signal_settings(settings)
        self.session_field = settings.get("previous_session_field")
        if self.session_field is not None and (not isinstance(self.session_field, str) or not CODE.fullmatch(self.session_field)):
            raise ConfigError("bot_config_invalid", "plugin_settings.previous_session_field 必須是訊號答案裡的一個欄位名稱")
        self.gap_guard = settings.get("opening_gap_guard", False)
        if not isinstance(self.gap_guard, bool):
            raise ConfigError("bot_config_invalid", "plugin_settings.opening_gap_guard 必須是 true 或 false")
        gate = settings.get("regime_gate")
        self.regime_gate = None if gate is None else RegimeGate(config, calendar, gate, market_runner)
        self._run = signal_runner or run_signal

    def entry_window(self, day: date) -> tuple[datetime, datetime]:
        opens = datetime.combine(day, self.entry_time, tzinfo=TAIPEI)
        return opens, opens + self.entry_grace

    def decide_entry(self, now: datetime, market: Market) -> EntryDecision:
        day = now.date()
        try:
            month = self.calendar.front_delivery_month(day)
        except CalendarUnknown:
            return EntryDecision(None, "expiry_unverified")
        signal, failure = ask(self._run, self.config, self.signal_config, day)
        if signal is None:
            return EntryDecision(None, failure)
        selected = signal.get("selected_contract")
        evidence = {
            "raw_signal": signal.get("raw_signal"),
            "decision_reason": signal.get("decision_reason"),
            "signal_date": signal.get(self.session_field or "signal_date"),
            "selected_contract": selected,
            "front_delivery_month": month,
        }
        evidence.update({key: signal[key] for key in _SIGNAL_DETAIL if signal.get(key) is not None})
        side, reason = configured_entry(signal, self.entry_signals)
        if side is None:
            return EntryDecision(None, reason, evidence=evidence)
        # 訊號程式把這一筆綁在當天與一個契約月份上；綁的不是當天、或兩處寫的月份不同，就不採用。
        # 綁定寫在 execution_binding；有開盤跳空條件的訊號寫在那個條件裡，兩處都有就都要對。
        bound = {"execution_date": day.isoformat(), "contract": selected}
        binding, guard, limit = signal.get("execution_binding"), signal.get("opening_gap_guard"), None
        if self.gap_guard:
            limit = _gap_limit(guard, bound)
            bound_here = limit is not None and binding in (None, bound)
        else:
            # 訊號帶了開盤跳空條件、設定檔卻沒有打開這一關：不能當作沒看到。
            bound_here = binding == bound and guard is None
        if not isinstance(selected, str) or not _MONTH.fullmatch(selected) or not bound_here:
            return EntryDecision(None, "signal_invalid", evidence=evidence)
        if selected != month:
            return EntryDecision(None, "signal_contract_not_front_month", evidence=evidence)
        if self.session_field is not None:
            try:
                previous = self.calendar.previous_trading_day(day).isoformat()
            except CalendarUnknown:
                return EntryDecision(None, "calendar_unknown", evidence=evidence)
            if evidence["signal_date"] != previous:
                return EntryDecision(None, "signal_not_from_previous_session", evidence=evidence)
        if self.regime_gate is not None:
            regime, unavailable = self.regime_gate.observe(day)
            if regime is None:
                return EntryDecision(None, unavailable, evidence=evidence)
            evidence.update(regime.evidence())
            refusal = self.regime_gate.refusal(regime, side)
            if refusal is not None:
                return EntryDecision(None, refusal, evidence=evidence)
        if limit is not None:
            prior_close, maximum = limit
            # 當盤的開盤價跟著報價一起來；行情服務兩秒內的同一個報價只問券商一次，
            # 引擎接著成交用的就是這一筆。讀不到就下一分鐘再試。
            try:
                quote = market.quote(self.config.product, month, self.config.fill.quote_max_age_seconds)
            except MarketUnavailable as exc:
                return EntryDecision(None, f"quote_unavailable:{exc.code}", retry=True)
            if quote.open is None:
                return EntryDecision(None, "opening_price_unavailable", retry=True)
            gap = (quote.open / prior_close - 1) * (1 if side == "long" else -1)
            evidence.update(prior_close=prior_close, opening_price=quote.open, directional_gap_return=round(gap, 6), maximum_directional_gap_return=maximum)
            if gap > maximum:
                return EntryDecision(None, "opening_gap_exceeded", evidence=evidence)
        return EntryDecision(side, reason, delivery_month=month, evidence=evidence)

    def exit_reason(self, now: datetime, position: Position) -> str | None:
        if position.trading_date != now.date().isoformat():
            # 日內策略不留倉；bot 在出場時間沒醒著，醒來第一件事就是出場。
            return "late_exit"
        if now.time().replace(second=0, microsecond=0) >= self.exit_time:
            return "strategy_exit"
        return None
