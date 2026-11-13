"""策略外掛：一個策略一個檔，只回答「現在要不要進場」「現在要不要出場」。

策略不知道別的策略存在，也不碰帳本、成交與行情以外的東西。停損由 bot
引擎統一每分鐘檢查，策略不用自己做。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from ..book import Position
from ..config import BotConfig
from ..market import Market


@dataclass(frozen=True)
class EntryDecision:
    side: str | None  # "long"、"short"，或 None 表示今天不做
    reason: str
    contract: str = ""
    last_trading_date: str = ""
    evidence: dict[str, Any] = field(default_factory=dict)


class Strategy(Protocol):
    def entry_due(self, now: datetime) -> bool:
        """現在是不是這個策略判斷進場的那一分鐘。"""

    def decide_entry(self, now: datetime, market: Market) -> EntryDecision:
        """在進場那一分鐘判斷一次；回 side=None 就是今天不做，並說明原因。"""

    def exit_reason(self, now: datetime, position: Position) -> str | None:
        """持有中每分鐘問一次；回原因就出場，回 None 就續抱。"""


def load_strategy(config: BotConfig, **options: Any) -> Strategy:
    if config.plugin == "opening_weakness":
        from .opening_weakness import OpeningWeakness

        return OpeningWeakness(config, **options)
    from ..config import ConfigError

    raise ConfigError("bot_plugin_unknown", f"沒有名為 {config.plugin} 的策略外掛")
