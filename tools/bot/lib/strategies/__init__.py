"""策略外掛：一個策略一個檔，只回答「什麼時候進場」「要不要進場」「要不要出場」。

策略不知道別的策略存在，也不碰帳本、成交與行情以外的東西。停損由 bot
引擎統一每分鐘檢查，策略不用自己做。

會留倉過夜的策略另外宣告 `holds_overnight = True`：持有中的交易日，引擎在
進場時段一到就替它記一筆「還持有、今天不進場」的判斷，每個交易日都有紀錄。
沒宣告的只抱一盤（日盤當天出場，夜盤隔天清晨收盤前出場），那一盤收了還有部位
只會是 bot 沒醒著，醒來就出場。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Protocol

from ..book import Position
from ..calendar import TradingCalendar
from ..config import BotConfig
from ..market import Market


@dataclass(frozen=True)
class EntryDecision:
    side: str | None  # "long"、"short"，或 None 表示沒有進場
    reason: str
    delivery_month: str = ""  # 要交易的近月契約月份
    # True＝這次沒有答案只是因為行情暫時讀不到；還在進場時段內，下一分鐘再問一次。
    retry: bool = False
    evidence: dict[str, Any] = field(default_factory=dict)


class Strategy(Protocol):
    def entry_window(self, day: date) -> tuple[datetime, datetime]:
        """這一天可以進場的時段 [開始, 結束)。過了結束就是今天不做，不補單。"""

    def decide_entry(self, now: datetime, market: Market) -> EntryDecision:
        """在進場時段內判斷；回 side=None 就是沒有進場，並說明原因。"""

    def exit_reason(self, now: datetime, position: Position) -> str | None:
        """持有中每分鐘問一次；回原因就出場，回 None 就續抱。"""

    # 選用：`prepare_entry(now, market) -> str | None`。交易日進場時段開始前、
    # 空手而且還沒判斷時，引擎每分鐘叫一次，讓策略先向行情服務預約它之後要的
    # 資料。回一個原因碼給 log，或 None 表示這一分鐘沒事要做。它不能進場，
    # 出錯也只是那一分鐘沒準備到。


def load_strategy(config: BotConfig, calendar: TradingCalendar, **options: Any) -> Strategy:
    if config.plugin == "opening_weakness":
        from .opening_weakness import OpeningWeakness

        return OpeningWeakness(config, calendar, **options)
    if config.plugin == "daily_open":
        from .daily_open import DailyOpen

        return DailyOpen(config, calendar, **options)
    if config.plugin == "multi_day":
        from .multi_day import MultiDay

        return MultiDay(config, calendar, **options)
    if config.plugin == "night_session":
        from .night_session import NightSession

        return NightSession(config, calendar, **options)
    from ..config import ConfigError

    raise ConfigError("bot_plugin_unknown", f"沒有名為 {config.plugin} 的策略外掛")
