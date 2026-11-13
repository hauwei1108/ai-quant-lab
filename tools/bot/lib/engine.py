"""Bot 引擎：每分鐘跑一次 tick。

原則：
- 行情讀不到 = 這一分鐘沒有新價，記一筆 skip，下一分鐘再來。沒有自動鎖。
- 唯一的鎖是 Owner 在 bot 的資料夾放一個 STOP 檔：有它就不進新場，
  已經持有的照常停損與出場。
- 成交在本機模擬：買進用賣價（沒有就用成交價）再加滑價，賣出用買價再減滑價，
  另扣每口單邊手續費。bot 沒有任何送單能力。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from .book import Book, Position
from .calendar import CalendarUnknown, TradingCalendar
from .config import BotConfig
from .market import Market, MarketUnavailable, Quote
from .strategies import Strategy


@dataclass
class TickResult:
    action: str
    reason: str = ""
    detail: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"action": self.action, "reason": self.reason, "detail": self.detail or {}}


def fill_price(quote: Quote, action: str, slippage: float) -> float:
    """action 是 buy 或 sell。對自己不利的方向取價再加滑價。"""
    if action == "buy":
        return (quote.ask if quote.ask and quote.ask >= quote.last else quote.last) + slippage
    return (quote.bid if quote.bid and quote.bid <= quote.last else quote.last) - slippage


class Engine:
    def __init__(self, config: BotConfig, book: Book, market: Market, strategy: Strategy, calendar: TradingCalendar, state_dir: str | Path) -> None:
        self.config, self.book, self.market, self.strategy, self.calendar = config, book, market, strategy, calendar
        self.state_dir = Path(state_dir)

    def stopped(self) -> bool:
        return (self.state_dir / "STOP").exists()

    def tick(self, now: datetime) -> TickResult:
        day = now.date().isoformat()
        position = self.book.position()
        if position is not None:
            return self._manage(now, day, position)
        try:
            if not self.calendar.is_trading_day(now.date()):
                return TickResult("idle", "not_trading_day")
        except CalendarUnknown:
            return self._judge_once(now, day, "calendar_unknown")
        if not self.strategy.entry_due(now) or self.book.judged(day):
            return TickResult("idle", "waiting")
        if self.stopped():
            return self._judge_once(now, day, "stopped_by_owner")
        decision = self.strategy.decide_entry(now, self.market)
        if decision.side is None:
            self.book.append(now, day, "judgment", {"entered": False, "reason": decision.reason, "evidence": decision.evidence})
            return TickResult("flat", decision.reason)
        try:
            quote = self.market.quote(self.config.product, decision.contract, self.config.fill.quote_max_age_seconds)
        except MarketUnavailable as exc:
            reason = f"quote_unavailable:{exc.code}"
            self.book.append(now, day, "judgment", {"entered": False, "reason": reason, "signal": decision.side, "evidence": decision.evidence})
            return TickResult("flat", reason)
        price = fill_price(quote, "sell" if decision.side == "short" else "buy", self.config.fill.slippage_points)
        stop = price + self.config.protective_stop_points if decision.side == "short" else price - self.config.protective_stop_points
        self.book.append(now, day, "judgment", {"entered": True, "reason": decision.reason, "signal": decision.side, "evidence": decision.evidence})
        entry = {
            "side": decision.side,
            "contract": decision.contract,
            "contracts": self.config.maximum_contracts,
            "fill_price": price,
            "stop_price": stop,
            "quote": {"last": quote.last, "bid": quote.bid, "ask": quote.ask, "observed_at": quote.observed_at},
            "last_trading_date": decision.last_trading_date,
            "simulated": True,
        }
        self.book.append(now, day, "entry", entry)
        return TickResult("entered", decision.reason, entry)

    def _judge_once(self, now: datetime, day: str, reason: str) -> TickResult:
        if not self.book.judged(day):
            self.book.append(now, day, "judgment", {"entered": False, "reason": reason, "evidence": {}})
        return TickResult("flat", reason)

    def _manage(self, now: datetime, day: str, position: Position) -> TickResult:
        fill = self.config.fill
        try:
            quote = self.market.quote(self.config.product, position.contract, fill.quote_max_age_seconds)
        except MarketUnavailable as exc:
            # 持有中讀不到價：記下來，下一分鐘再試。恢復後用當下的價處理停損與出場。
            reason = f"quote_unavailable:{exc.code}"
            latest = self.book.events(limit=1)
            # 連續讀不到只記第一筆，免得帳本被同一件事灌滿。
            if not latest or latest[-1]["kind"] != "skip" or latest[-1]["payload"].get("reason") != reason:
                self.book.append(now, day, "skip", {"reason": reason, "holding": True})
            return TickResult("skipped", f"quote_unavailable:{exc.code}")
        short = position.side == "short"
        stop = position.entry_price + self.config.protective_stop_points if short else position.entry_price - self.config.protective_stop_points
        reason = None
        if (short and quote.last >= stop) or (not short and quote.last <= stop):
            reason = "protective_stop"
        if reason is None:
            reason = self.strategy.exit_reason(now, position)
        if reason is None:
            return TickResult("holding", "", {"last": quote.last, "stop_price": stop})
        price = fill_price(quote, "buy" if short else "sell", fill.slippage_points)
        points = (position.entry_price - price) if short else (price - position.entry_price)
        fees = 2 * fill.fee_twd_per_side * position.contracts
        exit_event = {
            "side": position.side,
            "contract": position.contract,
            "contracts": position.contracts,
            "reason": reason,
            "entry_price": position.entry_price,
            "entry_at": position.entry_at,
            "entry_trading_date": position.trading_date,
            "fill_price": price,
            "points": points,
            "fees_twd": fees,
            "pnl_twd": points * fill.point_value_twd * position.contracts - fees,
            "quote": {"last": quote.last, "bid": quote.bid, "ask": quote.ask, "observed_at": quote.observed_at},
            "simulated": True,
        }
        self.book.append(now, day, "exit", exit_event)
        return TickResult("exited", reason, exit_event)
