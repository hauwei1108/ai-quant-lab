"""日盤開盤後進場、抱幾個交易日的策略。T1 通道突破、B1 期現價差、E1 月初做多共用。

進場的條件有兩種（設定檔的 entry_rule）：

- signal：由回測用的同一份 Signal Runtime（`backtest signal`）依凍結設定算出，
  只讀前一個交易日以前收完的資料。只有設定檔寫明的方向與訊號原因才進場。
- month_end：當天是當月最後一個交易日。只看交易所行事曆，沒有價格訊號。

契約、到期與持有天數由這個檔照行事曆算，和舊 Paper 是同一套規則
（cmd/quant-cloud-runtime/portfolio_multi_day.go 的 multiDayEntry）：

- 契約：當天的近月（結算日當天起是次月）；持有期間不換月。
- 到期（expiry_rule）：
  - window_after_holding：持有天數走完之後，離契約最後交易日還要有
    minimum_trading_days_to_expiry 個交易日，不夠就不進場。
  - clip_holding：離最後交易日只剩 minimum_trading_days_to_expiry 個交易日
    以內就不進場；持有天數最多抱到離最後交易日剩這麼多天的那一個交易日。
- 持有：進場日算第 1 個交易日，第 N 個交易日的 exit_time（夜盤開盤）出場。
  舊 Paper 是每個日盤收盤把持有天數加一，滿了在下一次有行情時出場，是同一個時間。
- 停損由引擎每分鐘檢查，日盤夜盤都看。
- 沒有 Regime 門檻（凍結規則：Regime 只記錄、不擋進場）。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from ..book import Position
from ..calendar import CalendarUnknown, TradingCalendar
from ..config import BotConfig, ConfigError, clock_setting, grace_setting, whole_setting
from ..market import Market
from . import EntryDecision
from .signal_runtime import SignalRunner, ask, configured_entry, run_signal, signal_settings

TAIPEI = ZoneInfo("Asia/Taipei")
# 訊號程式的答案裡，除了方向與原因之外，連同判斷一起記進帳本的數字（有才記）。
_SIGNAL_DETAIL = ("signal_close", "entry_channel_high", "basis_futures_contract", "basis_points", "basis_deviation_points", "percentile_rank")


@dataclass(frozen=True)
class HoldingPlan:
    delivery_month: str
    trading_days_to_expiry: int
    holding_trading_days: int
    exit_session: date  # 這一個交易日的 exit_time 出場


class MultiDay:
    # 留倉的策略：持有中的交易日，引擎會替它記一筆「還持有、今天不進場」的判斷。
    holds_overnight = True

    def __init__(self, config: BotConfig, calendar: TradingCalendar, *, signal_runner: SignalRunner | None = None) -> None:
        settings = config.plugin_settings
        self.config, self.calendar = config, calendar
        self.entry_time = clock_setting(settings, "entry_time")
        self.exit_time = clock_setting(settings, "exit_time")
        self.entry_grace = grace_setting(settings)
        self.holding = whole_setting(settings, "holding_trading_days", 1, 20)
        self.minimum_expiry = whole_setting(settings, "minimum_trading_days_to_expiry", 1, 10)
        self.expiry_rule = settings.get("expiry_rule")
        if self.expiry_rule not in ("window_after_holding", "clip_holding"):
            raise ConfigError("bot_config_invalid", "plugin_settings.expiry_rule 必須是 window_after_holding 或 clip_holding")
        self.entry_rule = settings.get("entry_rule")
        self.side, self.signal_config, self.entry_signals, self.contract_check = None, "", {}, None
        if self.entry_rule == "month_end":
            self.side = settings.get("side")
            if self.side not in ("long", "short"):
                raise ConfigError("bot_config_invalid", "entry_rule 是 month_end 時，plugin_settings.side 必須是 long 或 short")
        elif self.entry_rule == "signal":
            self.signal_config, self.entry_signals = signal_settings(settings)
            self.contract_check = settings.get("contract_check")
            if self.contract_check not in (None, "basis_front_month"):
                raise ConfigError("bot_config_invalid", "plugin_settings.contract_check 只支援 basis_front_month")
        else:
            raise ConfigError("bot_config_invalid", "plugin_settings.entry_rule 必須是 signal 或 month_end")
        self._run = signal_runner or run_signal

    def entry_window(self, day: date) -> tuple[datetime, datetime]:
        opens = datetime.combine(day, self.entry_time, tzinfo=TAIPEI)
        return opens, opens + self.entry_grace

    def plan(self, day: date) -> tuple[HoldingPlan | None, str]:
        """day 這一天進場的話用哪個契約、抱幾個交易日、哪一天出場；不能進場時回原因。"""
        try:
            month = self.calendar.front_delivery_month(day)
            expiry = self.calendar.settlement_date(int(month[:4]), int(month[4:]))
            to_expiry = self.calendar.trading_days_after(day, expiry)
            if self.expiry_rule == "clip_holding":
                if to_expiry <= self.minimum_expiry:
                    return None, "expiry_too_close"
                holding = min(self.holding, to_expiry - self.minimum_expiry + 1)
            else:
                if to_expiry - self.holding < self.minimum_expiry:
                    return None, "expiry_too_close"
                holding = self.holding
            return HoldingPlan(month, to_expiry, holding, self.calendar.session_date(day, holding)), ""
        except CalendarUnknown:
            return None, "expiry_unverified"

    def decide_entry(self, now: datetime, market: Market) -> EntryDecision:
        day = now.date()
        if self.entry_rule == "month_end":
            try:
                if not self.calendar.is_last_trading_day_of_month(day):
                    return EntryDecision(None, "not_last_trading_date_of_month")
            except CalendarUnknown:
                return EntryDecision(None, "month_end_unverified")
        plan, refusal = self.plan(day)
        if plan is None:
            return EntryDecision(None, refusal)
        evidence = {
            "front_delivery_month": plan.delivery_month,
            "trading_days_to_expiry": plan.trading_days_to_expiry,
            "holding_trading_days": plan.holding_trading_days,
            "exit_session_date": plan.exit_session.isoformat(),
        }
        if self.entry_rule == "month_end":
            return EntryDecision(self.side, "last_trading_date_of_month", delivery_month=plan.delivery_month, evidence=evidence)
        signal, failure = ask(self._run, self.config, self.signal_config, day)
        if signal is None:
            return EntryDecision(None, failure, evidence=evidence)
        evidence.update(raw_signal=signal.get("raw_signal"), decision_reason=signal.get("decision_reason"), signal_date=signal.get("signal_date"))
        evidence.update({key: signal[key] for key in _SIGNAL_DETAIL if key in signal})
        side, reason = configured_entry(signal, self.entry_signals)
        if side is None:
            return EntryDecision(None, reason, evidence=evidence)
        # 期現價差是拿某一個月份的期貨算的；那個月份不是今天要交易的近月就不進場。
        if self.contract_check == "basis_front_month" and signal.get("basis_futures_contract") != plan.delivery_month:
            return EntryDecision(None, "basis_contract_mismatch", evidence=evidence)
        return EntryDecision(side, reason, delivery_month=plan.delivery_month, evidence=evidence)

    def exit_reason(self, now: datetime, position: Position) -> str | None:
        # 每次都從進場日照行事曆重算，不另外記天數：bot 中途停過也不會少算或多算。
        plan, _ = self.plan(date.fromisoformat(position.trading_date))
        if plan is None or plan.delivery_month != position.delivery_month:
            # 算不出這一筆該抱到哪一天（行事曆查不到，或對不上進場時的契約）：不再抱。
            return "holding_clock_unverified"
        if now >= datetime.combine(plan.exit_session, self.exit_time, tzinfo=TAIPEI):
            return "holding_limit_reached"
        return None
