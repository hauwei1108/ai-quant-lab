"""Bot 引擎：每分鐘跑一次 tick。

原則：
- 行情讀不到 = 這一分鐘沒有新價，記一筆 skip，下一分鐘再來。沒有自動鎖。
- 唯一的鎖是 Owner 在 bot 的資料夾放一個 STOP 檔：有它就不進新場，
  已經持有的照常停損與出場。
- 進場只在策略的進場時段內。時段內行情暫時讀不到會在下一分鐘再試；
  時段一過就記下「今天沒進場」與原因，不補單。
- 一個 bot 同時最多一筆部位。會留倉的策略持有中的每個交易日也有一筆判斷
  （position_held）；日內策略隔天還有部位，醒來就出場。
- 持有中只在交易所可能有行情的時段問行情（日盤與夜盤）；收盤後、週末與
  休市日不問，行情服務可以登出，也不會在沒有盤的時候模擬成交。
- 成交在本機模擬：買進用賣價（沒有就用成交價）再加滑價，賣出用買價再減滑價，
  另扣每口單邊手續費。bot 沒有任何送單能力。
- 停損每分鐘看一次，兩個條件任一成立就算觸及：現在的成交價已經越過停損價，
  或進場後當盤創了新的最高（做多是最低）而且越過停損價。成交價不會比停損價好，
  和研究用分鐘 K 棒最高價判停損、以停損價成交的算法一致。當盤極值只用到進場後
  第一個清晨 05:00 夜盤收盤為止（夜盤跨過午夜仍是同一盤），之後只看成交價。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

from .book import Book, Position
from .calendar import DAY_CLOSES, DAY_OPENS, NIGHT_CLOSES, NIGHT_OPENS, CalendarUnknown, TradingCalendar, session_day
from .config import BotConfig
from .market import Market, MarketUnavailable, Quote
from .strategies import Strategy

TAIPEI = ZoneInfo("Asia/Taipei")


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


def stop_touched(position: Position, quote: Quote, *, entry_day: bool) -> str | None:
    """停損有沒有被觸及；回傳是哪一個條件看到的。

    當盤最高（最低）可能是進場前留下的，所以只認比進場那一刻更高（更低）的
    新極值，而且只在進場那一天的盤用（entry_day；到進場後第一個清晨 05:00
    夜盤收盤為止）：之後的當盤極值和進場那一刻的不能比。進場時拿不到當盤極值，
    或已經過了那一段，就只看每分鐘的成交價。
    """
    if position.side == "short":
        if quote.last >= position.stop_price:
            return "last"
        before = position.session_high_at_entry
        if entry_day and before is not None and quote.high is not None and quote.high > before and quote.high >= position.stop_price:
            return "session_high"
        return None
    if quote.last <= position.stop_price:
        return "last"
    before = position.session_low_at_entry
    if entry_day and before is not None and quote.low is not None and quote.low < before and quote.low <= position.stop_price:
        return "session_low"
    return None


def market_may_be_open(calendar: TradingCalendar, now: datetime) -> bool:
    """這一刻交易所可能有行情嗎：交易日的日盤，以及交易日開的夜盤（到隔天清晨）。

    持有中只在這些時段問行情；收盤後、週末與休市日不問，也就不會有模擬成交。
    寧可多問：那一天的休市表查不到就當作有盤。
    """
    clock = now.time()
    if NIGHT_CLOSES <= clock < DAY_OPENS or DAY_CLOSES <= clock < NIGHT_OPENS:
        return False
    # 午夜到清晨的那一段是前一個日曆日開的夜盤。
    try:
        return calendar.is_trading_day(session_day(now))
    except CalendarUnknown:
        return True


class Engine:
    def __init__(
        self,
        config: BotConfig,
        book: Book,
        market: Market,
        strategy: Strategy,
        calendar: TradingCalendar,
        state_dir: str | Path,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.config, self.book, self.market, self.strategy, self.calendar = config, book, market, strategy, calendar
        self.state_dir = Path(state_dir)
        # tick 收到的 now 是這一分鐘開始判斷的時間；clock 是判斷做完那一刻的時間，
        # 用來確認成交還落在進場時段內。
        self.clock = clock or (lambda: datetime.now(TAIPEI))

    def stopped(self) -> bool:
        return (self.state_dir / "STOP").exists()

    def tick(self, now: datetime) -> TickResult:
        day = now.date().isoformat()
        position = self.book.position()
        if position is not None:
            if getattr(self.strategy, "holds_overnight", False):
                self._note_held_day(now, day, position)
            if not market_may_be_open(self.calendar, now):
                return TickResult("holding", "market_closed")
            return self._manage(now, day, position)
        try:
            if not self.calendar.is_trading_day(now.date()):
                return TickResult("idle", "not_trading_day")
        except CalendarUnknown:
            return self._judge_once(now, day, "calendar_unknown")
        if self.book.judged(day):
            return TickResult("idle", "waiting")
        opens, closes = self.strategy.entry_window(now.date())
        if now < opens:
            prepare = getattr(self.strategy, "prepare_entry", None)
            note = prepare(now, self.market) if prepare is not None and not self.stopped() else None
            return TickResult("idle", note or "waiting")
        if now >= closes:
            return self._window_closed(now, day)
        if self.stopped():
            return self._judge_once(now, day, "stopped_by_owner")
        decision = self.strategy.decide_entry(now, self.market)
        if decision.side is None:
            if decision.retry:
                return self._skip(now, day, decision.reason, phase="entry")
            self.book.append(now, day, "judgment", {"entered": False, "reason": decision.reason, "evidence": decision.evidence})
            return TickResult("flat", decision.reason)
        fill = self.config.fill
        try:
            quote = self.market.quote(self.config.product, decision.delivery_month, fill.quote_max_age_seconds)
        except MarketUnavailable as exc:
            return self._skip(now, day, f"quote_unavailable:{exc.code}", phase="entry")
        if self.clock() >= closes:
            # 判斷與報價花掉的時間把這一筆推到進場時段之外：當天空手，不補單。
            self.book.append(now, day, "judgment", {"entered": False, "reason": "outside_entry_minute", "signal": decision.side, "evidence": decision.evidence})
            return TickResult("flat", "outside_entry_minute")
        short = decision.side == "short"
        price = fill_price(quote, "sell" if short else "buy", fill.slippage_points)
        stop = price + self.config.protective_stop_points if short else price - self.config.protective_stop_points
        self.book.append(now, day, "judgment", {"entered": True, "reason": decision.reason, "signal": decision.side, "evidence": decision.evidence})
        entry = {
            "side": decision.side,
            "contract": quote.contract,
            "delivery_month": decision.delivery_month,
            "contracts": self.config.maximum_contracts,
            "fill_price": price,
            "stop_price": stop,
            "session_high_at_entry": quote.high,
            "session_low_at_entry": quote.low,
            "quote": {"last": quote.last, "bid": quote.bid, "ask": quote.ask, "observed_at": quote.observed_at},
            "simulated": True,
        }
        self.book.append(now, day, "entry", entry)
        return TickResult("entered", decision.reason, entry)

    def _note_held_day(self, now: datetime, day: str, position: Position) -> None:
        """留倉策略持有中的交易日：進場時段一到就記下今天不進場，原因是還持有。

        這一筆記下之後，當天就算稍後停損出場也不會再判斷進場；進場時段開始之前
        就已經出場的那一天照常判斷。
        """
        if self.book.judged(day):
            return
        try:
            if not self.calendar.is_trading_day(now.date()) or now < self.strategy.entry_window(now.date())[0]:
                return
        except CalendarUnknown:
            return
        self.book.append(now, day, "judgment", {"entered": False, "reason": "position_held", "evidence": {"entry_trading_date": position.trading_date}})

    def _judge_once(self, now: datetime, day: str, reason: str) -> TickResult:
        if not self.book.judged(day):
            self.book.append(now, day, "judgment", {"entered": False, "reason": reason, "evidence": {}})
        return TickResult("flat", reason)

    def _window_closed(self, now: datetime, day: str) -> TickResult:
        """進場時段過了還沒有結論：今天沒進場，原因是時段內最後一次讀不到行情的那個，否則是 bot 來晚了。"""
        waiting = [event for event in self.book.events(kind="skip", trading_date=day) if event["payload"].get("phase") == "entry"]
        reason = waiting[-1]["payload"]["reason"] if waiting else "outside_entry_minute"
        self.book.append(now, day, "judgment", {"entered": False, "reason": reason, "entry_window_closed": True, "evidence": {}})
        return TickResult("flat", reason)

    def _skip(self, now: datetime, day: str, reason: str, *, phase: str) -> TickResult:
        latest = self.book.events(limit=1)
        # 連續同一個原因只記第一筆，免得帳本被同一件事灌滿。
        if not latest or latest[-1]["kind"] != "skip" or latest[-1]["payload"].get("reason") != reason or latest[-1]["payload"].get("phase") != phase:
            self.book.append(now, day, "skip", {"reason": reason, "phase": phase})
        return TickResult("skipped", reason)

    def _manage(self, now: datetime, day: str, position: Position) -> TickResult:
        fill = self.config.fill
        try:
            quote = self.market.quote(self.config.product, position.delivery_month, fill.quote_max_age_seconds)
            if quote.contract != position.contract:
                raise MarketUnavailable("quote_contract_changed")
        except MarketUnavailable as exc:
            # 持有中讀不到價：記下來，下一分鐘再試。恢復後用當下的價處理停損與出場。
            return self._skip(now, day, f"quote_unavailable:{exc.code}", phase="holding")
        short = position.side == "short"
        # 夜盤進場的部位過了午夜還在同一盤：比的是「盤算在哪一天」，不是日曆日。
        touched = stop_touched(position, quote, entry_day=session_day(datetime.fromisoformat(position.entry_at)) == session_day(now))
        reason = "protective_stop" if touched else self.strategy.exit_reason(now, position)
        if reason is None:
            return TickResult("holding", "", {"last": quote.last, "stop_price": position.stop_price})
        if touched:
            # 停損的成交價不會比停損價好：價格還在停損價之外就用當下的價，已經回來就用停損價。
            market_price = fill_price(quote, "buy" if short else "sell", 0.0)
            base = max(position.stop_price, market_price) if short else min(position.stop_price, market_price)
            price = base + fill.slippage_points if short else base - fill.slippage_points
        else:
            price = fill_price(quote, "buy" if short else "sell", fill.slippage_points)
        points = (position.entry_price - price) if short else (price - position.entry_price)
        fees = 2 * fill.fee_twd_per_side * position.contracts
        exit_event = {
            "side": position.side,
            "contract": position.contract,
            "delivery_month": position.delivery_month,
            "contracts": position.contracts,
            "reason": reason,
            "entry_price": position.entry_price,
            "entry_at": position.entry_at,
            "entry_trading_date": position.trading_date,
            "stop_price": position.stop_price,
            "stop_seen_by": touched,
            "fill_price": price,
            "points": points,
            "fees_twd": fees,
            "pnl_twd": points * fill.point_value_twd * position.contracts - fees,
            "quote": {"last": quote.last, "bid": quote.bid, "ask": quote.ask, "high": quote.high, "low": quote.low, "observed_at": quote.observed_at},
            "simulated": True,
        }
        self.book.append(now, day, "exit", exit_event)
        return TickResult("exited", reason, exit_event)
