"""盤前就有訊號、開盤後進場、當天出場的日盤策略。S3 連跌三天做多是第一個。

訊號本身不寫在這裡：由回測用的同一份 Signal Runtime（`backtest signal`）依
凍結設定算出，只讀前一個交易日以前收完的日線。這個檔只做凍結規則裡屬於
執行的部分（S3：strategies/library/tmf-three-down-days-long/0.1.0.yaml）：

- 方向：只有設定檔寫明的方向與訊號原因才進場，其他答案一律當天空手。
- 契約：訊號程式選的契約月份必須是當天的近月；不是就不進場。
- 進場：進場時間起的時段內判斷一次；過了時段就是當天空手，不補單。
- 出場：出場時間一到就出場；日內策略不留倉。
- 沒有 Regime 門檻。
"""
from __future__ import annotations

import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from ..book import Position
from ..calendar import CalendarUnknown, TradingCalendar
from ..config import BotConfig, ConfigError, clock_setting, grace_setting
from ..market import Market
from . import EntryDecision
from .signal_runtime import CODE, SignalRunner, ask, run_signal

TAIPEI = ZoneInfo("Asia/Taipei")
_MONTH = re.compile(r"[0-9]{6}")


class DailyOpen:
    def __init__(self, config: BotConfig, calendar: TradingCalendar, *, signal_runner: SignalRunner | None = None) -> None:
        settings = config.plugin_settings
        self.config, self.calendar = config, calendar
        self.entry_time = clock_setting(settings, "entry_time")
        self.exit_time = clock_setting(settings, "exit_time")
        self.entry_grace = grace_setting(settings)
        signal_config = settings.get("signal_config")
        if not isinstance(signal_config, str) or not signal_config:
            raise ConfigError("bot_config_invalid", "plugin_settings 缺少 signal_config")
        self.signal_config = signal_config
        entries = settings.get("entry_signals")
        if (
            not isinstance(entries, dict)
            or not entries
            or any(side not in ("long", "short") or not isinstance(reason, str) or not CODE.fullmatch(reason) for side, reason in entries.items())
        ):
            raise ConfigError("bot_config_invalid", "plugin_settings.entry_signals 必須寫明進場的方向（long 或 short）與訊號原因")
        self.entry_signals = dict(entries)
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
        raw, reason, selected = signal.get("raw_signal"), signal.get("decision_reason"), signal.get("selected_contract")
        evidence = {
            "raw_signal": raw,
            "decision_reason": reason,
            "signal_date": signal.get("signal_date"),
            "selected_contract": selected,
            "front_delivery_month": month,
        }
        if raw == "flat":
            # 訊號程式自己的原因照記：之後才分得出是規則沒觸發，還是前一天的日線沒到。
            return EntryDecision(None, reason if isinstance(reason, str) and CODE.fullmatch(reason) else "signal_invalid", evidence=evidence)
        if not isinstance(raw, str) or not isinstance(reason, str) or self.entry_signals.get(raw) != reason:
            return EntryDecision(None, "signal_invalid", evidence=evidence)
        # 訊號程式把這一筆綁在當天與一個契約月份上；綁的不是當天、或兩處寫的月份不同，就不採用。
        if not isinstance(selected, str) or not _MONTH.fullmatch(selected) or signal.get("execution_binding") != {"execution_date": day.isoformat(), "contract": selected}:
            return EntryDecision(None, "signal_invalid", evidence=evidence)
        if selected != month:
            return EntryDecision(None, "signal_contract_not_front_month", evidence=evidence)
        return EntryDecision(raw, reason, delivery_month=month, evidence=evidence)

    def exit_reason(self, now: datetime, position: Position) -> str | None:
        if position.trading_date != now.date().isoformat():
            # 日內策略不留倉；bot 在出場時間沒醒著，醒來第一件事就是出場。
            return "late_exit"
        if now.time().replace(second=0, microsecond=0) >= self.exit_time:
            return "strategy_exit"
        return None
