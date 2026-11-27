"""Bot 的行為測試：用假行情與假訊號走完整的進場、停損、出場與各種讀不到的情況。"""
from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import io
import json
import os
import socket
import socketserver
import sqlite3
import subprocess
import sys
import tempfile
import importlib.util
import threading
import unittest
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.bot.lib.book import Book, Position  # noqa: E402
from tools.bot.lib.calendar import CalendarUnknown, TradingCalendar, session_day  # noqa: E402
from tools.bot.lib.config import ConfigError, load_config  # noqa: E402
from tools.bot.lib import engine as engine_module  # noqa: E402
from tools.bot.lib.engine import Engine, TickResult, fill_price, market_may_be_open  # noqa: E402
from tools.bot.lib.market import MarketUnavailable, Quote, ServiceMarket  # noqa: E402
from tools.bot.lib.strategies import EntryDecision, load_strategy  # noqa: E402
from tools.bot.lib.strategies import night_session, signal_runtime  # noqa: E402
from tools.market.lib import service as market_service  # noqa: E402

TAIPEI = ZoneInfo("Asia/Taipei")
CONFIG = ROOT / "strategies" / "bots" / "d1-opening-weakness.yaml"
CALENDARS = ROOT / "rules" / "calendars"
DAY = "2026-11-16"  # 週一，交易日；11 月的結算日是 11/18
HAS_UNIX_SOCKETS = hasattr(socket, "AF_UNIX") and hasattr(socketserver, "UnixStreamServer")


def at(clock: str, day: str = DAY) -> datetime:
    return datetime.fromisoformat(f"{day}T{clock}:05").replace(tzinfo=TAIPEI)


def quote(last: float, *, high: float | None = None, low: float | None = None, contract: str = "TMFK6", month: str = "202611") -> Quote:
    return Quote(contract, month, last, last - 1, last + 1, high, low, "now")


class FakeMarket:
    def __init__(self) -> None:
        self.last = 27000.0
        self.high: float | None = 27050.0
        self.low: float | None = 26950.0
        # 當盤的開盤價；只有要看開盤跳空的策略會用到。
        self.open: float | None = None
        self.codes = {"202611": "TMFK6", "202612": "TMFL6"}
        self.fail: str | None = None
        self.window_fail: str | None = None
        self.quotes: list[tuple[str, str, int]] = []
        self.windows: list[tuple[str, str, str, str]] = []
        self.watch_fail: str | None = None
        self.watches: list[tuple[str, str, str, str]] = []

    def watch_opening_window(self, product: str, delivery_month: str, day: date, through: str) -> None:
        self.watches.append((product, delivery_month, day.isoformat(), through))
        if self.watch_fail:
            raise MarketUnavailable(self.watch_fail)

    def quote(self, product: str, delivery_month: str, max_age_seconds: int) -> Quote:
        self.quotes.append((product, delivery_month, max_age_seconds))
        if self.fail:
            raise MarketUnavailable(self.fail)
        return Quote(self.codes[delivery_month], delivery_month, self.last, self.last - 1, self.last + 1, self.high, self.low, "now", self.open)

    def opening_window(self, product: str, delivery_month: str, day: date, through: str) -> dict:
        self.windows.append((product, delivery_month, day.isoformat(), through))
        if self.window_fail:
            raise MarketUnavailable(self.window_fail)
        return {"tool": "market", "command": "opening-window", "status": "ok", "data": {"product": product, "delivery_month": delivery_month, "date": day.isoformat(), "bars": [{"close": 27000.5}]}}


def signal(
    raw: str,
    reason: str,
    *,
    day: str | None = None,
    contract: str | None = None,
    status: str = "ok",
    code: int = 0,
    error: object = "opening_window_invalid",
    strategy_id: str = "tmf-day-session-opening-weakness-short",
    version: str = "0.1.0",
):
    def run(arguments: list[str]) -> tuple[int, str]:
        run.calls.append(arguments)
        window = json.loads(Path(arguments[arguments.index("--opening-window") + 1]).read_text(encoding="utf-8"))
        body = {
            "status": status,
            "data": {
                "strategy_id": strategy_id,
                "strategy_version": version,
                "signal": {
                    "as_of": day or arguments[arguments.index("--as-of") + 1],
                    "raw_signal": raw,
                    "decision_reason": reason,
                    # 真的訊號程式回的是開盤區間那個契約；測試預設也照開盤區間的月份。
                    "signal_contract": contract or "TXF" + window["data"]["delivery_month"],
                },
            },
            "error": None if status == "ok" else {"code": error},
        }
        return code, json.dumps(body)

    run.calls = []
    return run


class BotFixture(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / "state"
        self.state.mkdir()
        self.realtime = Path(self.tmp.name) / "realtime"
        self.config = load_config(CONFIG)
        self.market = FakeMarket()
        self.calendar = TradingCalendar(CALENDARS)
        # 預設：判斷做完的那一刻就是 tick 開始的那一刻。
        self.finished_at: datetime | None = None
        self.now: datetime | None = None

    def engine(self, runner, *, dry_run: bool = False) -> Engine:
        book = Book(self.state / "book.sqlite", dry_run=dry_run)
        self.addCleanup(book.close)
        strategy = load_strategy(self.config, self.calendar, signal_runner=runner, realtime_dir=self.realtime)
        return Engine(self.config, book, self.market, strategy, self.calendar, self.state, clock=lambda: self.finished_at or self.now)

    def tick(self, engine: Engine, clock: str, day: str = DAY):
        self.now = at(clock, day)
        return engine.tick(self.now)


class OpeningWindowWatchTest(BotFixture):
    """D1 的開盤區間是行情服務從開盤起自己組的，bot 要在開盤前預約。"""

    def test_the_window_is_put_under_watch_before_the_open_and_only_then(self) -> None:
        runner = signal("short", "signal_short")
        engine = self.engine(runner)
        for clock, asked in (("08:34", 0), ("08:35", 1), ("08:36", 2), ("08:43", 3), ("08:44", 3), ("08:45", 3), ("09:00", 3)):
            result = self.tick(engine, clock)
            self.assertEqual(result.action, "idle")
            self.assertEqual(len(self.market.watches), asked, clock)
            self.assertEqual(result.reason, "opening_window_watched" if "08:35" <= clock < "08:44" else "waiting", clock)
        self.assertEqual(set(self.market.watches), {("TX", "202611", DAY, "09:00")})
        # 預約不是判斷：沒有問開盤區間、沒有報價、沒有跑訊號，帳本也沒有紀錄。
        self.assertEqual((self.market.windows, self.market.quotes, runner.calls), ([], [], []))
        self.assertFalse(engine.book.judged(DAY))

    def test_a_failed_watch_is_only_noted_and_asked_again_the_next_minute(self) -> None:
        engine = self.engine(signal("short", "signal_short"))
        self.market.watch_fail = "market_login_backoff"
        self.assertEqual(self.tick(engine, "08:35").reason, "opening_window_watch_failed:market_login_backoff")
        self.market.watch_fail = None
        self.assertEqual(self.tick(engine, "08:36").reason, "opening_window_watched")
        self.assertFalse(engine.book.judged(DAY))

    def test_the_watch_names_the_next_month_from_the_settlement_day(self) -> None:
        engine = self.engine(signal("short", "signal_short"))
        self.tick(engine, "08:35", "2026-11-18")
        self.assertEqual(self.market.watches, [("TX", "202612", "2026-11-18", "09:00")])

    def test_nothing_is_watched_on_a_closed_day_while_holding_or_when_stopped(self) -> None:
        engine = self.engine(signal("short", "signal_short"))
        self.tick(engine, "08:35", "2026-11-15")  # 週日
        (self.state / "STOP").write_text("", encoding="utf-8")
        self.tick(engine, "08:36")
        self.assertEqual(self.market.watches, [])

    def test_only_the_opening_weakness_plugin_prepares(self) -> None:
        from tools.bot.lib.strategies import daily_open, multi_day, night_session

        for module in (daily_open, multi_day, night_session):
            self.assertFalse([name for name in vars(module) if name == "prepare_entry"])
            self.assertNotIn("prepare_entry", (ROOT / "tools" / "bot" / "lib" / "strategies" / (module.__name__.rsplit(".", 1)[1] + ".py")).read_text(encoding="utf-8"))


class EntryTest(BotFixture):
    def test_short_signal_enters_once_then_exits_at_strategy_time(self) -> None:
        runner = signal("short", "signal_short")
        engine = self.engine(runner)
        self.assertEqual(self.tick(engine, "09:00").action, "idle")
        self.assertEqual(self.market.windows, [])
        entered = self.tick(engine, "09:01")
        self.assertEqual((entered.action, entered.reason), ("entered", "signal_short"))
        # 放空：用買價 26999 再讓 2 點；停損在進場價上方 380 點。
        self.assertEqual((entered.detail["fill_price"], entered.detail["stop_price"]), (26997.0, 27377.0))
        self.assertEqual((entered.detail["contract"], entered.detail["delivery_month"], entered.detail["contracts"]), ("TMFK6", "202611", 1))
        self.assertEqual((entered.detail["session_high_at_entry"], entered.detail["session_low_at_entry"]), (27050.0, 26950.0))
        self.assertEqual(self.market.windows, [("TX", "202611", DAY, "09:00")])
        self.assertEqual(self.market.quotes, [("TMF", "202611", 60)])
        self.assertEqual(len(runner.calls), 1)
        arguments = runner.calls[0]
        self.assertEqual(arguments[:5], ["signal", "--strategy", "tmf-day-session-opening-weakness-short", "--version", "0.1.0"])
        self.assertIn("--allow-prospective-as-of", arguments)
        self.assertEqual(arguments[arguments.index("--as-of") + 1], DAY)
        self.market.last = 26900.0
        self.assertEqual(self.tick(engine, "13:39").action, "holding")
        exited = self.tick(engine, "13:40")
        self.assertEqual((exited.action, exited.reason), ("exited", "strategy_exit"))
        # 回補：用賣價 26901 再加 2 點；(26997-26903)*10 - 80。
        self.assertEqual((exited.detail["fill_price"], exited.detail["pnl_twd"], exited.detail["stop_seen_by"]), (26903.0, 860.0, None))
        self.assertEqual(self.tick(engine, "13:41").action, "idle")
        self.assertIsNone(engine.book.position())
        self.assertEqual(len(runner.calls), 1)

    def test_the_opening_window_is_saved_where_the_signal_program_reads_it(self) -> None:
        runner = signal("flat", "opening_not_weak")
        engine = self.engine(runner)
        self.tick(engine, "09:01")
        expected = self.realtime / f"bot-d1-opening-weakness-opening-window-{DAY}.json"
        arguments = runner.calls[0]
        self.assertEqual(arguments[arguments.index("--opening-window") + 1], str(expected))
        saved = json.loads(expected.read_text(encoding="utf-8"))
        self.assertEqual((saved["command"], saved["data"]["delivery_month"], saved["data"]["bars"]), ("opening-window", "202611", [{"close": 27000.5}]))
        self.assertEqual(sorted(path.name for path in self.realtime.iterdir()), [expected.name])
        # 隔天寫的是隔天自己的檔，舊的不動。
        self.tick(engine, "09:01", "2026-11-17")
        self.assertEqual(len(list(self.realtime.iterdir())), 2)

    def test_flat_signal_records_the_reason_and_asks_once(self) -> None:
        runner = signal("flat", "opening_not_weak")
        engine = self.engine(runner)
        result = self.tick(engine, "09:01")
        self.assertEqual((result.action, result.reason), ("flat", "opening_not_weak"))
        self.assertEqual(self.tick(engine, "09:02").action, "idle")
        self.assertEqual(len(runner.calls), 1)
        judgments = engine.book.events(kind="judgment")
        self.assertEqual(len(judgments), 1)
        self.assertFalse(judgments[0]["payload"]["entered"])
        self.assertEqual(judgments[0]["payload"]["evidence"]["front_delivery_month"], "202611")
        self.assertEqual(self.market.quotes, [])

    def test_a_late_wake_records_a_missed_day_and_never_opens(self) -> None:
        runner = signal("short", "signal_short")
        engine = self.engine(runner)
        result = self.tick(engine, "09:03")
        self.assertEqual((result.action, result.reason), ("flat", "outside_entry_minute"))
        self.assertEqual(self.tick(engine, "09:04").action, "idle")
        self.assertEqual(self.tick(engine, "11:00").action, "idle")
        self.assertEqual((runner.calls, self.market.windows, self.market.quotes), ([], [], []))
        judgments = engine.book.events(kind="judgment")
        self.assertEqual([(item["payload"]["entered"], item["payload"]["reason"], item["payload"]["entry_window_closed"]) for item in judgments], [(False, "outside_entry_minute", True)])
        self.assertIsNone(engine.book.position())

    def test_a_market_failure_inside_the_window_is_tried_again_the_next_minute(self) -> None:
        runner = signal("short", "signal_short")
        engine = self.engine(runner)
        self.market.window_fail = "market_login_backoff"
        first = self.tick(engine, "09:01")
        self.assertEqual((first.action, first.reason), ("skipped", "opening_window_unavailable:market_login_backoff"))
        self.assertEqual(engine.book.events(kind="judgment"), [])
        self.market.window_fail = None
        self.assertEqual(self.tick(engine, "09:02").action, "entered")
        self.assertEqual(len(self.market.windows), 2)

    def test_a_window_that_never_arrives_is_a_named_flat_day(self) -> None:
        runner = signal("short", "signal_short")
        engine = self.engine(runner)
        self.market.window_fail = "internal_error"
        for clock in ("09:01", "09:02"):
            self.assertEqual(self.tick(engine, clock).action, "skipped")
        self.assertEqual(len(engine.book.events(kind="skip")), 1)  # 同一個原因只記一筆
        closed = self.tick(engine, "09:03")
        self.assertEqual((closed.action, closed.reason), ("flat", "opening_window_unavailable:internal_error"))
        self.market.window_fail = None
        self.assertEqual(self.tick(engine, "09:04").action, "idle")
        self.assertEqual((runner.calls, len(self.market.windows)), ([], 2))
        self.assertIsNone(engine.book.position())

    def test_a_quote_that_never_arrives_is_a_named_flat_day_with_no_position(self) -> None:
        engine = self.engine(signal("short", "signal_short"))
        self.market.fail = "quote_stale"
        self.assertEqual(self.tick(engine, "09:01").reason, "quote_unavailable:quote_stale")
        self.assertEqual(self.tick(engine, "09:02").reason, "quote_unavailable:quote_stale")
        self.assertEqual(self.tick(engine, "09:03").reason, "quote_unavailable:quote_stale")
        self.assertEqual(self.tick(engine, "09:04").action, "idle")
        self.assertIsNone(engine.book.position())
        self.assertEqual(len(engine.book.events(kind="judgment")), 1)

    def test_a_decision_that_finishes_after_the_window_does_not_open(self) -> None:
        runner = signal("short", "signal_short")
        engine = self.engine(runner)
        self.now = at("09:02")
        self.finished_at = self.now + timedelta(seconds=54)  # 09:02:59：還在時段內
        self.assertEqual(engine.tick(self.now).action, "entered")

        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        self.state = Path(other.name)
        engine = self.engine(runner)
        self.now = at("09:02")
        self.finished_at = self.now + timedelta(seconds=55)  # 09:03:00：時段已過
        result = engine.tick(self.now)
        self.assertEqual((result.action, result.reason), ("flat", "outside_entry_minute"))
        judgment = engine.book.events(kind="judgment")[0]["payload"]
        self.assertEqual((judgment["entered"], judgment["signal"]), (False, "short"))
        self.assertIsNone(engine.book.position())

    def test_the_entry_window_starts_at_its_first_second_and_ends_before_its_last(self) -> None:
        runner = signal("short", "signal_short")
        # 時段外連行情都不問：(時間, 結果, 這一次問了幾次開盤區間)
        for clock, expected, asked in (("09:00:59", "idle", 0), ("09:01:00", "entered", 1), ("09:02:59", "entered", 1), ("09:03:00", "flat", 0)):
            with tempfile.TemporaryDirectory() as folder:
                self.state = Path(folder)
                engine = self.engine(runner)
                self.now = datetime.fromisoformat(f"{DAY}T{clock}").replace(tzinfo=TAIPEI)
                before = len(self.market.windows)
                self.assertEqual(engine.tick(self.now).action, expected, clock)
                self.assertEqual(len(self.market.windows) - before, asked, clock)
                engine.book.close()

    def test_a_missed_day_is_not_blamed_on_an_outage_while_holding(self) -> None:
        engine = self.engine(signal("short", "signal_short"))
        self.tick(engine, "09:01")
        # 隔天一早還抱著昨天的部位，行情斷了一下，恢復後出場；之後 bot 錯過了進場時段。
        self.market.fail = "market_service_timeout"
        self.assertEqual(self.tick(engine, "08:50", "2026-11-17").reason, "quote_unavailable:market_service_timeout")
        self.market.fail = None
        self.assertEqual(self.tick(engine, "08:55", "2026-11-17").reason, "late_exit")
        missed = self.tick(engine, "09:03", "2026-11-17")
        self.assertEqual((missed.action, missed.reason), ("flat", "outside_entry_minute"))

    def test_signal_failures_never_enter(self) -> None:
        cases = [
            (signal("short", "signal_short", contract="TXF202612"), "signal_invalid"),
            (signal("short", "signal_short", day="2026-11-13"), "signal_invalid"),
            (signal("long", "signal_long"), "signal_invalid"),
            (signal("flat", "made_up_reason"), "signal_invalid"),
            (signal("short", "signal_short", strategy_id="tmf-monthly-start-long"), "signal_invalid"),
            (signal("short", "signal_short", version="0.2.0"), "signal_invalid"),
            (signal("short", "signal_short", status="error", code=4), "signal_failed:opening_window_invalid"),
            (signal("short", "signal_short", status="error", code=0), "signal_failed:opening_window_invalid"),
            (signal("short", "signal_short", status="error", code=4, error="Not A Code"), "signal_failed:unknown"),
            (signal("short", "signal_short", code=1), "signal_failed:unknown"),
            (lambda arguments: (124, ""), "signal_failed"),
            (lambda arguments: (0, "[1]"), "signal_failed"),
        ]
        for runner, expected in cases:
            with tempfile.TemporaryDirectory() as folder:
                self.state = Path(folder)
                engine = self.engine(runner)
                result = self.tick(engine, "09:01")
                self.assertEqual((result.action, result.reason), ("flat", expected))
                self.assertIsNone(engine.book.position())
                # 訊號程式答不出來不是行情暫時讀不到：當天就此定案，不再問。
                self.assertEqual(self.tick(engine, "09:02").action, "idle")
                engine.book.close()

    def test_an_unwritable_evidence_folder_is_a_named_flat_day(self) -> None:
        self.realtime.write_text("a file where the folder should be", encoding="utf-8")
        runner = signal("short", "signal_short")
        engine = self.engine(runner)
        self.assertEqual(self.tick(engine, "09:01").reason, "opening_window_unwritable")
        self.assertEqual(self.tick(engine, "09:03").reason, "opening_window_unwritable")
        self.assertEqual(runner.calls, [])

    def test_stop_file_blocks_entry_but_not_exit(self) -> None:
        engine = self.engine(signal("short", "signal_short"))
        (self.state / "STOP").write_text("", encoding="utf-8")
        self.assertEqual(self.tick(engine, "09:01").reason, "stopped_by_owner")
        self.assertEqual(self.market.windows, [])
        (self.state / "STOP").unlink()
        self.assertEqual(self.tick(engine, "09:02").action, "idle")  # 今天已經定案
        self.tick(engine, "09:01", "2026-11-17")
        self.assertIsNotNone(engine.book.position())
        (self.state / "STOP").write_text("", encoding="utf-8")
        self.assertEqual(self.tick(engine, "13:40", "2026-11-17").action, "exited")

    def test_non_trading_day_and_unknown_calendar(self) -> None:
        runner = signal("short", "signal_short")
        engine = self.engine(runner)
        self.assertEqual(self.tick(engine, "09:01", "2026-11-14").reason, "not_trading_day")
        self.assertEqual(self.tick(engine, "09:01", "2026-12-25").reason, "not_trading_day")
        self.assertEqual(self.tick(engine, "09:01", "2028-01-03").reason, "calendar_unknown")
        self.assertEqual(runner.calls, [])
        self.assertEqual([item["trading_date"] for item in engine.book.events(kind="judgment")], ["2028-01-03"])


class ContractAndExitTest(BotFixture):
    def test_the_front_month_rolls_on_the_settlement_day_and_that_day_exits_early(self) -> None:
        runner = signal("short", "signal_short")
        engine = self.engine(runner)
        entered = self.tick(engine, "09:01", "2026-11-17")
        self.assertEqual((entered.detail["contract"], entered.detail["delivery_month"]), ("TMFK6", "202611"))
        self.assertEqual(self.tick(engine, "13:25", "2026-11-17").action, "holding")
        self.assertEqual(self.tick(engine, "13:40", "2026-11-17").reason, "strategy_exit")
        # 結算日當天起，訊號與成交都用次月；出場提早到 13:25。
        entered = self.tick(engine, "09:01", "2026-11-18")
        self.assertEqual((entered.detail["contract"], entered.detail["delivery_month"]), ("TMFL6", "202612"))
        self.assertEqual(self.market.windows[-1], ("TX", "202612", "2026-11-18", "09:00"))
        self.assertEqual(self.market.quotes[-1], ("TMF", "202612", 60))
        self.assertEqual(self.tick(engine, "13:24", "2026-11-18").action, "holding")
        exited = self.tick(engine, "13:25", "2026-11-18")
        self.assertEqual((exited.reason, exited.detail["contract"]), ("settlement_exit", "TMFL6"))
        entered = self.tick(engine, "09:01", "2026-11-19")
        self.assertEqual(entered.detail["delivery_month"], "202612")
        self.assertEqual(self.tick(engine, "13:25", "2026-11-19").action, "holding")

    def test_a_signal_for_another_month_than_the_front_month_never_enters(self) -> None:
        engine = self.engine(signal("short", "signal_short", contract="TXF202611"))
        result = self.tick(engine, "09:01", "2026-11-18")
        self.assertEqual((result.action, result.reason), ("flat", "signal_invalid"))

    def test_a_front_month_whose_expiry_cannot_be_checked_is_a_flat_day(self) -> None:
        runner = signal("short", "signal_short")
        engine = self.engine(runner)
        self.market.codes["202712"] = "TMFL7"
        self.assertEqual(self.tick(engine, "09:01", "2027-12-14").action, "entered")
        self.tick(engine, "13:40", "2027-12-14")
        # 2027/12/15 是結算日，近月變成 2028 年 1 月；沒有 2028 的休市表就查不到它的結算日。
        result = self.tick(engine, "09:01", "2027-12-15")
        self.assertEqual((result.action, result.reason), ("flat", "expiry_unverified"))
        self.assertEqual(self.tick(engine, "09:02", "2027-12-15").action, "idle")
        self.assertEqual(len(runner.calls), 1)

    def test_a_missed_exit_closes_on_wake(self) -> None:
        engine = self.engine(signal("short", "signal_short"))
        self.tick(engine, "09:01")
        # 隔天一早的當盤最高比昨天進場時高，也高過停損價；那不是進場後同一盤的事。
        self.market.high = 27500.0
        result = self.tick(engine, "08:50", "2026-11-17")
        self.assertEqual((result.action, result.reason, result.detail["stop_seen_by"]), ("exited", "late_exit", None))

    def test_when_the_settlement_day_cannot_be_checked_the_earlier_exit_is_used(self) -> None:
        with tempfile.TemporaryDirectory() as empty:
            strategy = load_strategy(self.config, TradingCalendar(empty))
            position = Position("short", "TMFK6", "202611", 1, 26997.0, 27377.0, at("09:01").isoformat(), DAY, None, None)
            self.assertIsNone(strategy.exit_reason(at("13:24"), position))
            self.assertEqual(strategy.exit_reason(at("13:25"), position), "settlement_exit")

    def test_an_extraordinary_closure_is_a_closed_day_and_moves_the_settlement_day(self) -> None:
        self.assertFalse(TradingCalendar(CALENDARS).is_trading_day(date(2026, 7, 10)))  # 颱風休市，週五
        with tempfile.TemporaryDirectory() as folder:
            closures = {"scheduled_non_trading_dates": ["2030-01-01"], "extraordinary_non_trading_dates": [{"date": "2030-01-16", "reason": "颱風休市"}]}
            (Path(folder) / "taifex-2030.json").write_text(json.dumps(closures), encoding="utf-8")
            calendar = TradingCalendar(folder)
            self.assertEqual(date(2030, 1, 16).weekday(), 2)  # 第三個週三
            self.assertFalse(calendar.is_trading_day(date(2030, 1, 16)))
            self.assertEqual(calendar.settlement_date(2030, 1), date(2030, 1, 17))
            self.assertEqual(calendar.front_delivery_month(date(2030, 1, 16)), "203001")
            self.assertEqual(calendar.front_delivery_month(date(2030, 1, 17)), "203002")

    def test_the_previous_trading_day_skips_weekends_and_closures(self) -> None:
        for day, expected in (
            ("2026-11-10", "2026-11-09"),
            ("2026-11-09", "2026-11-06"),  # 週一的前一個交易日是週五
            ("2026-11-08", "2026-11-06"),  # 週日問也是週五
            ("2026-03-02", "2026-02-26"),  # 2/27 休市
            ("2026-02-23", "2026-02-11"),  # 春節
            ("2026-01-05", "2026-01-02"),
        ):
            asked, previous = date.fromisoformat(day), date.fromisoformat(expected)
            self.assertEqual(self.calendar.previous_trading_day(asked), previous, day)
            # 反過來走也對得上：前一個交易日的下一個交易日，就是問的那一天（問的那一天自己是交易日時）。
            if self.calendar.is_trading_day(asked):
                self.assertEqual(self.calendar.next_trading_day(previous), asked, day)
        # 2026 年第一個交易日的前一個交易日在 2025 年，沒有那一年的休市表。
        with self.assertRaises(CalendarUnknown):
            self.calendar.previous_trading_day(date(2026, 1, 2))

    def test_calendar_settlement_dates_follow_the_official_closures(self) -> None:
        calendar = TradingCalendar(CALENDARS)
        self.assertEqual(calendar.settlement_date(2026, 11), date(2026, 11, 18))
        self.assertEqual(calendar.settlement_date(2026, 12), date(2026, 12, 16))
        # 2026 年 2 月的第三個週三在春節休市期間，順延到 2/23。
        self.assertEqual(calendar.settlement_date(2026, 2), date(2026, 2, 23))
        self.assertEqual(calendar.front_delivery_month(date(2026, 2, 11)), "202602")
        self.assertEqual(calendar.front_delivery_month(date(2026, 2, 23)), "202603")
        self.assertEqual(calendar.front_delivery_month(date(2026, 11, 2)), "202611")
        self.assertEqual(calendar.front_delivery_month(date(2026, 11, 17)), "202611")
        self.assertEqual(calendar.front_delivery_month(date(2026, 11, 18)), "202612")
        self.assertEqual(calendar.front_delivery_month(date(2026, 12, 15)), "202612")
        # 跨年：2026/12/16 起近月是 2027 年 1 月，它的結算日 1/20 查得到。
        self.assertEqual(calendar.front_delivery_month(date(2026, 12, 16)), "202701")
        self.assertEqual(calendar.front_delivery_month(date(2026, 12, 31)), "202701")
        self.assertEqual(calendar.settlement_date(2027, 1), date(2027, 1, 20))
        # 2027 年 2 月的第三個週三是 2/17，春節休市只到 2/10，不必順延。
        self.assertEqual(calendar.settlement_date(2027, 2), date(2027, 2, 17))
        # 2027 年 9 月的第三個週三 9/15 是中秋節，順延到 9/16。
        self.assertEqual(calendar.settlement_date(2027, 9), date(2027, 9, 16))
        self.assertEqual(calendar.front_delivery_month(date(2027, 9, 14)), "202709")
        self.assertEqual(calendar.front_delivery_month(date(2027, 9, 16)), "202710")
        self.assertEqual(calendar.front_delivery_month(date(2027, 2, 1)), "202702")
        self.assertFalse(calendar.is_trading_day(date(2027, 2, 3)))
        self.assertTrue(calendar.is_trading_day(date(2027, 2, 11)))
        for day in (date(2027, 12, 15), date(2027, 12, 30), date(2028, 1, 3)):
            with self.assertRaises(CalendarUnknown):
                calendar.front_delivery_month(day)


class StopTest(BotFixture):
    def enter(self) -> Engine:
        engine = self.engine(signal("short", "signal_short"))
        entered = self.tick(engine, "09:01")
        self.assertEqual((entered.detail["fill_price"], entered.detail["stop_price"]), (26997.0, 27377.0))
        return engine

    def test_the_last_price_reaching_the_stop_closes_at_the_price_then(self) -> None:
        engine = self.enter()
        self.market.last, self.market.high = 27376.0, 27376.0
        self.assertEqual(self.tick(engine, "10:00").action, "holding")
        self.market.last, self.market.high = 27400.0, 27400.0
        exited = self.tick(engine, "10:01")
        self.assertEqual((exited.action, exited.reason, exited.detail["stop_seen_by"]), ("exited", "protective_stop", "last"))
        # 價格已經在停損價之外：用當下的賣價 27401 再加 2 點。
        self.assertEqual(exited.detail["fill_price"], 27403.0)
        self.assertEqual(exited.detail["pnl_twd"], (26997.0 - 27403.0) * 10 - 80)

    def test_a_new_session_high_between_ticks_closes_at_the_stop_price(self) -> None:
        engine = self.enter()
        # 兩次 tick 之間衝到 27380 又回來：成交價沒看到，當盤最高看得到。
        self.market.last, self.market.high = 27100.0, 27380.0
        exited = self.tick(engine, "10:00")
        self.assertEqual((exited.action, exited.reason, exited.detail["stop_seen_by"]), ("exited", "protective_stop", "session_high"))
        # 和研究的算法一樣以停損價成交，再讓 2 點滑價。
        self.assertEqual(exited.detail["fill_price"], 27379.0)
        self.assertEqual(exited.detail["stop_price"], 27377.0)

    def test_a_high_exactly_at_the_stop_counts(self) -> None:
        engine = self.enter()
        self.market.last, self.market.high = 27200.0, 27377.0
        self.assertEqual(self.tick(engine, "10:00").reason, "protective_stop")

    def test_a_high_made_before_entry_is_not_a_stop(self) -> None:
        self.market.high = 27400.0  # 開盤時就到過 27400，之後才跌到進場價
        engine = self.enter()
        self.market.last = 27100.0
        self.assertEqual(self.tick(engine, "10:00").action, "holding")
        self.market.high = 27401.0  # 進場後創新高：這才是進場後發生的
        self.assertEqual(self.tick(engine, "10:01").reason, "protective_stop")

    def test_without_a_session_high_only_the_last_price_is_watched(self) -> None:
        self.market.high = None
        engine = self.enter()
        self.assertIsNone(engine.book.position().session_high_at_entry)
        self.market.last, self.market.high = 27100.0, 27500.0
        self.assertEqual(self.tick(engine, "10:00").action, "holding")
        self.market.last = 27377.0
        self.assertEqual(self.tick(engine, "10:01").reason, "protective_stop")

    def test_the_stop_comes_before_the_timed_exit(self) -> None:
        engine = self.enter()
        self.market.last, self.market.high = 27000.0, 27390.0
        exited = self.tick(engine, "13:40")
        self.assertEqual((exited.reason, exited.detail["fill_price"]), ("protective_stop", 27379.0))

    def test_market_outage_never_locks_and_recovers(self) -> None:
        engine = self.enter()
        self.market.fail = "market_service_timeout"
        for clock in ("09:02", "09:03", "09:04"):
            result = self.tick(engine, clock)
            self.assertEqual((result.action, result.reason), ("skipped", "quote_unavailable:market_service_timeout"))
        skips = engine.book.events(kind="skip")
        self.assertEqual([(item["payload"]["reason"], item["payload"]["phase"]) for item in skips], [("quote_unavailable:market_service_timeout", "holding")])
        self.market.fail = None
        self.assertEqual(self.tick(engine, "09:05").action, "holding")
        self.assertEqual(self.tick(engine, "13:40").action, "exited")

    def test_a_quote_for_another_contract_is_not_used(self) -> None:
        engine = self.enter()
        self.market.codes["202611"] = "TMFX9"
        self.market.last = 27500.0
        result = self.tick(engine, "10:00")
        self.assertEqual((result.action, result.reason), ("skipped", "quote_unavailable:quote_contract_changed"))
        self.assertIsNotNone(engine.book.position())


class LongOnly:
    """只為了走引擎做多的那一側：09:01 起兩分鐘內進場做多，13:40 出場，不留倉。"""

    def entry_window(self, day: date) -> tuple[datetime, datetime]:
        opens = datetime.combine(day, time(9, 1), tzinfo=TAIPEI)
        return opens, opens + timedelta(minutes=2)

    def decide_entry(self, now: datetime, market) -> EntryDecision:
        return EntryDecision("long", "test_long", delivery_month="202611")

    def exit_reason(self, now: datetime, position: Position) -> str | None:
        if position.trading_date != now.date().isoformat():
            return "late_exit"
        return "strategy_exit" if now.time() >= time(13, 40) else None


class LongSideTest(BotFixture):
    """D1 只放空；之後的做多策略共用同一個引擎，做多那一側的成交與停損在這裡走過。"""

    def enter(self) -> Engine:
        book = Book(self.state / "book.sqlite")
        self.addCleanup(book.close)
        engine = Engine(self.config, book, self.market, LongOnly(), self.calendar, self.state, clock=lambda: self.now)
        entered = self.tick(engine, "09:01")
        # 做多：用賣價 27001 再加 2 點；停損在進場價下方 380 點。
        self.assertEqual((entered.action, entered.detail["side"], entered.detail["fill_price"], entered.detail["stop_price"]), ("entered", "long", 27003.0, 26623.0))
        return engine

    def test_a_long_exits_at_the_bid_and_profits_when_the_price_rises(self) -> None:
        engine = self.enter()
        self.market.last = 27100.0
        exited = self.tick(engine, "13:40")
        # 賣出：用買價 27099 再讓 2 點；(27097-27003)*10 - 80。
        self.assertEqual((exited.reason, exited.detail["fill_price"], exited.detail["points"], exited.detail["pnl_twd"]), ("strategy_exit", 27097.0, 94.0, 860.0))

    def test_the_last_price_reaching_a_long_stop_closes_at_the_price_then(self) -> None:
        engine = self.enter()
        self.market.last = 26624.0
        self.assertEqual(self.tick(engine, "10:00").action, "holding")
        self.market.last = 26623.0
        exited = self.tick(engine, "10:01")
        self.assertEqual((exited.reason, exited.detail["stop_seen_by"]), ("protective_stop", "last"))
        # 買價 26622 已經比停損價差：用它再讓 2 點。
        self.assertEqual((exited.detail["fill_price"], exited.detail["pnl_twd"]), (26620.0, (26620.0 - 27003.0) * 10 - 80))

    def test_a_new_session_low_between_ticks_closes_a_long_at_the_stop_price(self) -> None:
        engine = self.enter()
        self.market.last, self.market.low = 26900.0, 26624.0
        self.assertEqual(self.tick(engine, "10:00").action, "holding")
        self.market.low = 26623.0  # 剛好碰到停損價也算
        exited = self.tick(engine, "10:01")
        self.assertEqual((exited.reason, exited.detail["stop_seen_by"], exited.detail["fill_price"]), ("protective_stop", "session_low", 26621.0))

    def test_a_low_made_before_a_long_entry_is_not_a_stop(self) -> None:
        self.market.low = 26600.0  # 開盤時就到過 26600，之後才漲到進場價
        engine = self.enter()
        self.assertEqual(self.tick(engine, "10:00").action, "holding")
        self.market.low = 26599.0
        self.assertEqual(self.tick(engine, "10:01").reason, "protective_stop")

    def test_the_next_days_low_is_not_compared_with_the_entry_days(self) -> None:
        engine = self.enter()
        self.market.low = 26000.0
        result = self.tick(engine, "08:50", "2026-11-17")
        self.assertEqual((result.reason, result.detail["stop_seen_by"]), ("late_exit", None))


S3_CONFIG = ROOT / "strategies" / "bots" / "s3-three-down-days.yaml"
S3_SIGNAL_CONFIG = "workspace/research/cycles/research-20261106-batch-12/s3/baseline-0.1.0.yaml"
S3_DAY = "2026-11-09"  # 週一，交易日；離 11 月的結算日 11/18 還有 7 個交易日
S3_ARGUMENTS = [
    "signal", "--strategy", "tmf-three-down-days-long", "--version", "0.1.0", "--data", "TMF",
    "--config", S3_SIGNAL_CONFIG, "--as-of", S3_DAY, "--allow-prospective-as-of",
]


def daily_signal(
    raw: object,
    reason: object,
    *,
    contract: object = "202611",
    day: str | None = None,
    status: str = "ok",
    code: int = 0,
    error: object = "market_data_missing",
    strategy_id: str = "tmf-three-down-days-long",
    version: str = "0.1.0",
    **changes: object,
):
    """S3 這一型的假訊號程式：有方向時帶契約月份與 execution_binding，和真的訊號程式回的一樣。"""

    def run(arguments: list[str]) -> tuple[int, str]:
        run.calls.append(arguments)
        as_of = day or arguments[arguments.index("--as-of") + 1]
        answer = {"as_of": as_of, "raw_signal": raw, "effective_session": "day", "decision_reason": reason, "signal_date": "2026-11-06"}
        if raw != "flat":
            answer.update(execution_binding={"execution_date": as_of, "contract": contract}, selected_contract=contract)
        answer.update(changes)
        body = {
            "status": status,
            "data": {"strategy_id": strategy_id, "strategy_version": version, "signal": answer},
            "error": None if status == "ok" else {"code": error},
        }
        return code, json.dumps(body)

    run.calls = []
    return run


class DailyOpenFixture(BotFixture):
    def setUp(self) -> None:
        super().setUp()
        self.config = load_config(S3_CONFIG)

    def engine(self, runner, *, dry_run: bool = False) -> Engine:
        book = Book(self.state / "book.sqlite", dry_run=dry_run)
        self.addCleanup(book.close)
        strategy = load_strategy(self.config, self.calendar, signal_runner=runner)
        return Engine(self.config, book, self.market, strategy, self.calendar, self.state, clock=lambda: self.finished_at or self.now)

    def tick(self, engine: Engine, clock: str, day: str = S3_DAY):
        return super().tick(engine, clock, day)


class DailyOpenTest(DailyOpenFixture):
    """S3 連跌三天做多：盤前的日線訊號，08:47 進場、13:43 出場。"""

    def test_a_long_signal_enters_at_0847_and_exits_at_1343(self) -> None:
        runner = daily_signal("long", "three_lower_tx_closes")
        engine = self.engine(runner)
        self.assertEqual(self.tick(engine, "08:46").action, "idle")
        self.assertEqual((runner.calls, self.market.quotes), ([], []))
        entered = self.tick(engine, "08:47")
        self.assertEqual((entered.action, entered.reason), ("entered", "three_lower_tx_closes"))
        # 做多：用賣價 27001 再加 2 點；停損在進場價下方 380 點。
        self.assertEqual((entered.detail["side"], entered.detail["fill_price"], entered.detail["stop_price"]), ("long", 27003.0, 26623.0))
        self.assertEqual((entered.detail["contract"], entered.detail["delivery_month"], entered.detail["contracts"]), ("TMFK6", "202611", 1))
        # 訊號程式只收到這幾個參數；這一型不用開盤區間，不向行情服務要。
        self.assertEqual(runner.calls, [S3_ARGUMENTS])
        self.assertEqual((self.market.windows, self.market.quotes), ([], [("TMF", "202611", 60)]))
        judgment = engine.book.events(kind="judgment")[0]["payload"]
        self.assertEqual((judgment["entered"], judgment["signal"]), (True, "long"))
        self.assertEqual(
            judgment["evidence"],
            {"raw_signal": "long", "decision_reason": "three_lower_tx_closes", "signal_date": "2026-11-06", "selected_contract": "202611", "front_delivery_month": "202611"},
        )
        self.market.last = 27100.0
        self.assertEqual(self.tick(engine, "13:42").action, "holding")
        exited = self.tick(engine, "13:43")
        # 賣出：用買價 27099 再讓 2 點；(27097-27003)*10 - 80。
        self.assertEqual((exited.action, exited.reason, exited.detail["fill_price"], exited.detail["pnl_twd"]), ("exited", "strategy_exit", 27097.0, 860.0))
        self.assertEqual(self.tick(engine, "13:44").action, "idle")
        self.assertIsNone(engine.book.position())
        self.assertEqual(len(runner.calls), 1)

    def test_a_configured_short_entry_sells(self) -> None:
        # 這一型的外掛多空都能做，方向照設定檔與訊號程式的答案。
        path = self.state / "short.yaml"
        text = S3_CONFIG.read_text(encoding="utf-8")
        self.assertEqual(text.count("    long: three_lower_tx_closes"), 1)
        path.write_text(text.replace("    long: three_lower_tx_closes", "    short: three_higher_tx_closes"), encoding="utf-8")
        self.config = load_config(path)
        engine = self.engine(daily_signal("short", "three_higher_tx_closes"))
        entered = self.tick(engine, "08:47")
        # 放空：用買價 26999 再讓 2 點，停損在進場價上方 380 點。
        self.assertEqual((entered.action, entered.reason), ("entered", "three_higher_tx_closes"))
        self.assertEqual((entered.detail["side"], entered.detail["fill_price"], entered.detail["stop_price"]), ("short", 26997.0, 27377.0))

    def test_a_flat_day_records_the_signal_programs_own_reason(self) -> None:
        for reason in ("signal_not_triggered", "previous_completed_session_missing", "execution_contract_or_expiry_ineligible", "market_closed"):
            with tempfile.TemporaryDirectory() as folder:
                self.state = Path(folder)
                runner = daily_signal("flat", reason)
                engine = self.engine(runner)
                result = self.tick(engine, "08:47")
                self.assertEqual((result.action, result.reason), ("flat", reason))
                judgment = engine.book.events(kind="judgment")[0]["payload"]
                self.assertEqual((judgment["entered"], judgment["evidence"]["decision_reason"], judgment["evidence"]["front_delivery_month"]), (False, reason, "202611"))
                # 當天就此定案，不再問。
                self.assertEqual(self.tick(engine, "08:48").action, "idle")
                self.assertEqual(len(runner.calls), 1)
                engine.book.close()
        self.assertEqual(self.market.quotes, [])

    def test_answers_that_are_not_the_configured_entry_never_enter(self) -> None:
        long = "three_lower_tx_closes"
        cases = [
            (daily_signal("short", long), "signal_invalid"),  # 這個策略只做多
            (daily_signal("long", "prior_sideway_government_support_rebound"), "signal_invalid"),  # 別的策略的進場原因
            (daily_signal("long", None), "signal_invalid"),
            (daily_signal("short", None), "signal_invalid"),
            (daily_signal(["long"], long), "signal_invalid"),
            (daily_signal(None, long), "signal_invalid"),
            (daily_signal("flat", "Not A Code"), "signal_invalid"),
            (daily_signal("flat", None), "signal_invalid"),
            (daily_signal("flat", 7), "signal_invalid"),
            (daily_signal("long", long, execution_binding=None), "signal_invalid"),
            (daily_signal("long", long, execution_binding={"execution_date": "2026-11-06", "contract": "202611"}), "signal_invalid"),
            (daily_signal("long", long, execution_binding={"execution_date": S3_DAY, "contract": "202612"}), "signal_invalid"),
            (daily_signal("long", long, execution_binding={"execution_date": S3_DAY, "contract": "202611", "extra": 1}), "signal_invalid"),
            # 答案帶了開盤跳空條件，這個 bot 的設定檔卻沒有打開那一關：不能當作沒看到。
            (daily_signal("long", long, opening_gap_guard={"execution_date": S3_DAY, "contract": "202611", "prior_close": 27000.0, "maximum_directional_gap_return": 0.1}), "signal_invalid"),
            (daily_signal("long", long, opening_gap_guard={}), "signal_invalid"),
            (daily_signal("long", long, opening_gap_guard=0.1), "signal_invalid"),
            (daily_signal("long", long, selected_contract=None), "signal_invalid"),
            (daily_signal("long", long, contract="TXF202611"), "signal_invalid"),
            (daily_signal("long", long, contract="2026111"), "signal_invalid"),
            (daily_signal("long", long, contract=202611), "signal_invalid"),
            (daily_signal("long", long, day="2026-11-06"), "signal_invalid"),
            # 答案是別天的：就算綁的日期寫今天也不採用；別天的「沒觸發」也不當成今天的原因。
            (daily_signal("long", long, day="2026-11-06", execution_binding={"execution_date": S3_DAY, "contract": "202611"}), "signal_invalid"),
            (daily_signal("flat", "signal_not_triggered", day="2026-11-06"), "signal_invalid"),
            (daily_signal("long", long, strategy_id="tmf-monthly-start-long"), "signal_invalid"),
            (daily_signal("long", long, version="0.2.0"), "signal_invalid"),
            (daily_signal("long", long, status="error", code=4), "signal_failed:market_data_missing"),
            (daily_signal("long", long, status="error", code=0), "signal_failed:market_data_missing"),
            (daily_signal("long", long, status="error", code=4, error="Not A Code"), "signal_failed:unknown"),
            (daily_signal("long", long, status="error", code=4, error=None), "signal_failed:unknown"),
            (daily_signal("long", long, code=1), "signal_failed:unknown"),
            (lambda arguments: (124, ""), "signal_failed"),
            (lambda arguments: (0, "[1]"), "signal_failed"),
            (lambda arguments: (0, "not json"), "signal_failed"),
            (lambda arguments: (0, json.dumps({"status": "ok", "data": [], "error": None})), "signal_invalid"),
            (lambda arguments: (0, json.dumps({"status": "ok", "data": {"strategy_id": "tmf-three-down-days-long", "strategy_version": "0.1.0", "signal": "long"}})), "signal_invalid"),
        ]
        for number, (runner, expected) in enumerate(cases):
            with tempfile.TemporaryDirectory() as folder:
                self.state = Path(folder)
                engine = self.engine(runner)
                result = self.tick(engine, "08:47")
                self.assertEqual((result.action, result.reason), ("flat", expected), number)
                self.assertIsNone(engine.book.position())
                # 訊號程式答不出來不是行情暫時讀不到：當天就此定案，不再問。
                self.assertEqual(self.tick(engine, "08:48").action, "idle", number)
                engine.book.close()
        self.assertEqual(self.market.quotes, [])

    def test_the_last_json_line_of_the_signal_programs_output_is_the_answer(self) -> None:
        answer = daily_signal("long", "three_lower_tx_closes")

        def noisy(arguments: list[str]) -> tuple[int, str]:
            return 0, "a warning line\n" + json.dumps({"status": "error"}) + "\n" + answer(arguments)[1] + "\n\n"

        self.assertEqual(self.tick(self.engine(noisy), "08:47").action, "entered")

    def test_a_signal_for_a_month_that_is_not_the_front_month_never_enters(self) -> None:
        # 11/17 的近月還是 11 月，訊號程式卻選了 12 月（成交量提早換到次月時會這樣）。
        runner = daily_signal("long", "three_lower_tx_closes", contract="202612")
        engine = self.engine(runner)
        result = self.tick(engine, "08:47", "2026-11-17")
        self.assertEqual((result.action, result.reason), ("flat", "signal_contract_not_front_month"))
        evidence = engine.book.events(kind="judgment")[0]["payload"]["evidence"]
        self.assertEqual((evidence["selected_contract"], evidence["front_delivery_month"]), ("202612", "202611"))
        self.assertEqual(self.market.quotes, [])
        # 結算日 11/18 起近月是 12 月：選 11 月的不進場；選 12 月的進場，成交的是 12 月契約。
        with tempfile.TemporaryDirectory() as folder:
            self.state = Path(folder)
            other = self.engine(daily_signal("long", "three_lower_tx_closes", contract="202611"))
            self.assertEqual(self.tick(other, "08:47", "2026-11-18").reason, "signal_contract_not_front_month")
            other.book.close()
        entered = self.tick(engine, "08:47", "2026-11-18")
        self.assertEqual((entered.action, entered.detail["contract"], entered.detail["delivery_month"]), ("entered", "TMFL6", "202612"))
        self.assertEqual(self.market.quotes, [("TMF", "202612", 60)])

    def test_the_entry_window_is_two_minutes_from_0847(self) -> None:
        runner = daily_signal("long", "three_lower_tx_closes")
        # 時段外連訊號程式都不問：(時間, 結果, 這一次問了幾次訊號)
        for clock, expected, asked in (("08:46:59", "idle", 0), ("08:47:00", "entered", 1), ("08:48:59", "entered", 1), ("08:49:00", "flat", 0)):
            with tempfile.TemporaryDirectory() as folder:
                self.state = Path(folder)
                engine = self.engine(runner)
                self.now = datetime.fromisoformat(f"{S3_DAY}T{clock}").replace(tzinfo=TAIPEI)
                before = len(runner.calls)
                result = engine.tick(self.now)
                self.assertEqual(result.action, expected, clock)
                self.assertEqual(len(runner.calls) - before, asked, clock)
                if expected == "flat":
                    self.assertEqual(result.reason, "outside_entry_minute")
                    self.assertEqual(engine.tick(self.now + timedelta(minutes=1)).action, "idle")
                engine.book.close()

    def test_a_quote_that_is_missing_at_0847_is_asked_again_at_0848_then_given_up(self) -> None:
        runner = daily_signal("long", "three_lower_tx_closes")
        engine = self.engine(runner)
        self.market.fail = "market_login_backoff"
        first = self.tick(engine, "08:47")
        self.assertEqual((first.action, first.reason), ("skipped", "quote_unavailable:market_login_backoff"))
        self.assertEqual(engine.book.events(kind="judgment"), [])
        self.market.fail = None
        self.assertEqual(self.tick(engine, "08:48").action, "entered")
        self.assertEqual(len(runner.calls), 2)
        # 兩分鐘都讀不到報價：當天空手，記下的原因是行情，不是訊號。
        with tempfile.TemporaryDirectory() as folder:
            self.state = Path(folder)
            other = self.engine(runner)
            self.market.fail = "quote_stale"
            for clock in ("08:47", "08:48"):
                self.assertEqual(self.tick(other, clock).action, "skipped")
            closed = self.tick(other, "08:49")
            self.assertEqual((closed.action, closed.reason), ("flat", "quote_unavailable:quote_stale"))
            self.assertIsNone(other.book.position())
            other.book.close()

    def test_the_stop_comes_before_the_timed_exit(self) -> None:
        engine = self.engine(daily_signal("long", "three_lower_tx_closes"))
        self.assertEqual(self.tick(engine, "08:47").detail["stop_price"], 26623.0)
        # 13:43 那一分鐘之前當盤新低碰過停損價：以停損價再讓 2 點成交，不是時間出場。
        self.market.last, self.market.low = 26900.0, 26623.0
        exited = self.tick(engine, "13:43")
        self.assertEqual((exited.reason, exited.detail["stop_seen_by"], exited.detail["fill_price"]), ("protective_stop", "session_low", 26621.0))

    def test_a_position_left_overnight_closes_on_wake_and_the_new_day_is_judged(self) -> None:
        runner = daily_signal("long", "three_lower_tx_closes")
        engine = self.engine(runner)
        self.tick(engine, "08:47")
        self.assertEqual(self.tick(engine, "13:42").action, "holding")
        # bot 在 13:43 沒醒著；隔天醒來第一件事是出場，之後照常判斷當天。
        result = self.tick(engine, "08:46", "2026-11-10")
        self.assertEqual((result.action, result.reason, result.detail["entry_trading_date"]), ("exited", "late_exit", S3_DAY))
        self.assertEqual(self.tick(engine, "08:47", "2026-11-10").action, "entered")
        self.assertEqual(self.tick(engine, "13:43", "2026-11-10").reason, "strategy_exit")

    def test_a_front_month_whose_expiry_cannot_be_checked_is_a_flat_day(self) -> None:
        runner = daily_signal("long", "three_lower_tx_closes", contract="202801")
        engine = self.engine(runner)
        # 2027/12/15 是結算日，近月變成 2028 年 1 月；沒有 2028 的休市表就查不到它的結算日。
        result = self.tick(engine, "08:47", "2027-12-15")
        self.assertEqual((result.action, result.reason), ("flat", "expiry_unverified"))
        self.assertEqual(runner.calls, [])

    def test_the_s3_bot_follows_the_frozen_strategy_version(self) -> None:
        import yaml

        from tools.backtest.lib import tmf_paper_candidates

        frozen = yaml.safe_load((ROOT / "strategies" / "library" / self.config.strategy_id / f"{self.config.strategy_version}.yaml").read_text(encoding="utf-8"))["candidate"]
        execution, settings = frozen["execution_contract"], self.config.plugin_settings
        self.assertEqual((settings["entry_time"], settings["exit_time"]), (execution["entry_at"], execution["exit_at"]))
        self.assertEqual((self.config.protective_stop_points, self.config.maximum_contracts, self.config.product), (execution["protective_stop_points"], execution["maximum_contracts"], execution["product"]))
        self.assertLessEqual(execution["maximum_planned_loss_twd"], self.config.maximum_planned_loss_twd)
        # 進場的方向與原因，就是凍結規則在同一個契約連四個收盤一個比一個低時回的那一組。
        rows = [{"date": day, "contract": "202611", "close": close} for day, close in (("2026-11-03", 27300), ("2026-11-04", 27200), ("2026-11-05", 27100), ("2026-11-06", 27000))]
        answer = tmf_paper_candidates.causal_signal(frozen["engine_id"], S3_DAY, rows, [], [])
        self.assertEqual(settings["entry_signals"], {answer["side"]: answer["reason"]})
        self.assertEqual(frozen["rules"]["direction"], "Long only.")
        # 訊號設定就是策略准入時綁定的那一份。
        admission = json.loads((ROOT / frozen["provisional_paper_admission"]["path"]).read_text(encoding="utf-8"))["assessment"]
        self.assertEqual(settings["signal_config"], admission["paper_signal_config_reference"]["path"])
        signal_config = yaml.safe_load((ROOT / settings["signal_config"]).read_text(encoding="utf-8"))
        self.assertEqual((signal_config["engine_id"], signal_config["status"], signal_config["product"]), (frozen["engine_id"], "frozen", "TMF"))
        opens, closes = load_strategy(self.config, self.calendar).entry_window(date(2026, 11, 9))
        self.assertEqual((opens.isoformat(), closes.isoformat()), ("2026-11-09T08:47:00+08:00", "2026-11-09T08:49:00+08:00"))

    def test_daily_open_settings_are_checked_when_the_bot_starts(self) -> None:
        text = S3_CONFIG.read_text(encoding="utf-8")
        entries = "  entry_signals:\n    long: three_lower_tx_closes\n"
        signal_config = f"  signal_config: {S3_SIGNAL_CONFIG}\n"
        for old, new in [
            (entries, ""),
            (entries, "  entry_signals: {}\n"),
            (entries, "  entry_signals: long\n"),
            (entries, "  entry_signals:\n    buy: three_lower_tx_closes\n"),
            (entries, "  entry_signals:\n    flat: signal_not_triggered\n"),
            (entries, "  entry_signals:\n    long: Not A Code\n"),
            (entries, "  entry_signals:\n    long: 3\n"),
            # YAML 把 .inf 讀成數字，印出來卻是 inf，長得像一個原因碼。
            (entries, "  entry_signals:\n    long: .inf\n"),
            (entries, "  entry_signals:\n    long: three_lower_tx_closes\n    sideways: three_lower_tx_closes\n"),
            (signal_config, ""),
            (signal_config, "  signal_config: 3\n"),
            (signal_config, '  signal_config: ""\n'),
            ('entry_time: "08:47"', 'entry_time: "0847"'),
            # 沒加引號的 13:43 會被 YAML 讀成一個數字。
            ('exit_time: "13:43"', "exit_time: 13:43"),
            ('exit_time: "13:43"', "exit_hour: 13"),
            ("entry_grace_seconds: 120", "entry_grace_seconds: 0"),
            ("entry_grace_seconds: 120", "entry_grace_seconds: 601"),
            ("entry_grace_seconds: 120", "entry_grace_seconds: true"),
            ("entry_grace_seconds: 120", 'entry_grace_seconds: "120"'),
        ]:
            self.assertEqual(text.count(old), 1, old)
            path = self.state / "bad.yaml"
            path.write_text(text.replace(old, new), encoding="utf-8")
            with self.assertRaises(ConfigError, msg=new) as caught:
                load_strategy(load_config(path), self.calendar)
            self.assertEqual(caught.exception.code, "bot_config_invalid", new)
        for seconds, window_end in ((1, "08:47:01"), (600, "08:57:00")):
            path.write_text(text.replace("entry_grace_seconds: 120", f"entry_grace_seconds: {seconds}"), encoding="utf-8")
            closes = load_strategy(load_config(path), self.calendar).entry_window(date(2026, 11, 9))[1]
            self.assertEqual(closes.isoformat(), f"2026-11-09T{window_end}+08:00")
        path.write_text(text.replace("plugin: daily_open", "plugin: daily_close"), encoding="utf-8")
        with self.assertRaises(ConfigError) as caught:
            load_strategy(load_config(path), self.calendar)
        self.assertEqual(caught.exception.code, "bot_plugin_unknown")


def daily_rows(days: list[str], closes: list[float], contract: str = "202611") -> list[dict]:
    return [
        {"date": day, "contract_date": contract, "trading_session": "position", "open": close, "max": close, "min": close, "close": close, "volume": 1000}
        for day, close in zip(days, closes)
    ]


class RealSignalProgramFixture(DailyOpenFixture):
    """真的訊號程式（`backtest signal` 的 main）配上合成的日線：外掛送的參數它要收，它回的答案外掛要看得懂。"""

    def setUp(self) -> None:
        super().setUp()
        from tools.backtest.bin import backtest

        self.backtest = backtest
        self.store = Path(self.tmp.name) / "TaiwanFuturesDaily"
        self.calls: list[list[str]] = []

    def publish(self, product: str, rows: list[dict]) -> None:
        folder = self.store / product
        folder.mkdir(parents=True, exist_ok=True)
        data = folder / "daily.jsonl"
        data.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        manifest = {"data_path": str(data), "sha256": hashlib.sha256(data.read_bytes()).hexdigest()}
        (folder / "daily.manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    def program(self, arguments: list[str]) -> tuple[int, str]:
        self.calls.append(arguments)
        out, here = io.StringIO(), os.getcwd()
        os.chdir(ROOT)  # 外掛也是在 repo 根目錄執行訊號程式
        try:
            with mock.patch.object(self.backtest, "MARKET_ROOT", self.store), mock.patch.object(sys, "argv", ["backtest.py", *arguments]), contextlib.redirect_stdout(out):
                code = self.backtest.main()
        finally:
            os.chdir(here)
        return code, out.getvalue()


class DailyOpenWithTheRealSignalProgramTest(RealSignalProgramFixture):
    """S3 的外掛配上真的訊號程式。"""

    WEEK = ["2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06"]
    FALLING = [27400.0, 27300.0, 27200.0, 27100.0, 27000.0]

    def judge(self, day: str = S3_DAY):
        return self.judge_with(self.program, day)

    def judge_with(self, runner, day: str = S3_DAY):
        with tempfile.TemporaryDirectory() as folder:
            self.state = Path(folder)
            engine = self.engine(runner)
            result = self.tick(engine, "08:47", day)
            judgment = engine.book.events(kind="judgment")[0]["payload"]
            engine.book.close()
        return result, judgment

    def test_four_falling_tx_closes_open_a_long_the_next_trading_day(self) -> None:
        self.publish("TX", daily_rows(self.WEEK, self.FALLING))
        self.publish("TMF", daily_rows(self.WEEK, self.FALLING))
        result, judgment = self.judge()
        self.assertEqual((result.action, result.reason), ("entered", "three_lower_tx_closes"))
        self.assertEqual((result.detail["side"], result.detail["contract"], result.detail["delivery_month"], result.detail["fill_price"]), ("long", "TMFK6", "202611", 27003.0))
        self.assertEqual(
            judgment["evidence"],
            {"raw_signal": "long", "decision_reason": "three_lower_tx_closes", "signal_date": "2026-11-06", "selected_contract": "202611", "front_delivery_month": "202611"},
        )
        self.assertEqual(self.calls, [S3_ARGUMENTS])

    def test_the_real_reasons_for_a_flat_day_reach_the_book(self) -> None:
        # 最後一個收盤沒有更低：規則沒觸發。
        self.publish("TX", daily_rows(self.WEEK, [27400.0, 27300.0, 27200.0, 27100.0, 27100.0]))
        self.publish("TMF", daily_rows(self.WEEK, self.FALLING))
        self.assertEqual(self.judge()[0].reason, "signal_not_triggered")
        # 前一個交易日（11/6）的日線還沒到。
        self.publish("TX", daily_rows(self.WEEK[:4], self.FALLING[:4]))
        self.assertEqual(self.judge()[0].reason, "previous_completed_session_missing")
        # 離結算日 11/18 只剩 3 個交易日的 11/13 不進場；前一天 11/12 還可以。
        days = ["2026-11-05", "2026-11-06", "2026-11-09", "2026-11-10", "2026-11-11", "2026-11-12"]
        closes = [27500.0, *self.FALLING]
        self.publish("TX", daily_rows(days, closes))
        self.publish("TMF", daily_rows(days, closes))
        self.assertEqual(self.judge("2026-11-13")[0].reason, "execution_contract_or_expiry_ineligible")
        self.publish("TX", daily_rows(days[:5], closes[:5]))
        self.publish("TMF", daily_rows(days[:5], closes[:5]))
        self.assertEqual(self.judge("2026-11-12")[0].action, "entered")
        self.assertEqual(self.market.quotes, [("TMF", "202611", 60)])

    def test_a_signal_for_the_next_month_before_the_settlement_day_is_not_traded(self) -> None:
        # 前一天成交量最大的 TMF 已經是 12 月，11/9 的近月還是 11 月。
        self.publish("TX", daily_rows(self.WEEK, self.FALLING))
        self.publish("TMF", daily_rows(self.WEEK, self.FALLING, contract="202612"))
        result, judgment = self.judge()
        self.assertEqual((result.action, result.reason), ("flat", "signal_contract_not_front_month"))
        self.assertEqual((judgment["evidence"]["selected_contract"], judgment["evidence"]["front_delivery_month"]), ("202612", "202611"))
        self.assertEqual(self.market.quotes, [])

    def test_missing_daily_data_is_a_named_flat_day(self) -> None:
        result, judgment = self.judge()
        self.assertEqual((result.action, result.reason), ("flat", "signal_failed:market_data_missing"))
        self.assertEqual(judgment["evidence"], {})

    def test_the_signal_program_runs_as_a_child_process_from_the_repository_root(self) -> None:
        # 設定開始日以前的日期在讀任何行情資料之前就被拒絕，所以這個結果不看這台機器上有沒有資料。
        # 從別的目錄呼叫：訊號設定的相對路徑要由子行程自己在 repo 根目錄解開。
        here = os.getcwd()
        os.chdir(self.tmp.name)
        try:
            signal, reason = signal_runtime.ask(signal_runtime.run_signal, self.config, S3_SIGNAL_CONFIG, date(2024, 1, 2))
            code, stdout = signal_runtime.run_signal([*S3_ARGUMENTS[:10], "2024-01-02", S3_ARGUMENTS[11]])
        finally:
            os.chdir(here)
        self.assertEqual((signal, reason), (None, "signal_failed:signal_date_outside_config"))
        # 子行程自己的 exit code 與 stdout 原樣回來。
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(stdout.strip().splitlines()[-1])["error"]["code"], "signal_date_outside_config")

    def test_a_signal_program_that_cannot_start_or_hangs_is_a_named_flat_day(self) -> None:
        for failure in (OSError("cannot start"), subprocess.TimeoutExpired(cmd="backtest", timeout=50)):
            with mock.patch.object(signal_runtime.subprocess, "run", side_effect=failure) as run:
                self.assertEqual(signal_runtime.run_signal(S3_ARGUMENTS), (124, ""))
                result, judgment = self.judge_with(signal_runtime.run_signal)
            self.assertEqual((result.action, result.reason, judgment["evidence"]), ("flat", "signal_failed", {}))
            command = run.call_args.args[0]
            self.assertEqual(command, [sys.executable, "-B", str(ROOT / "tools" / "backtest" / "bin" / "backtest.py"), *S3_ARGUMENTS])
            # 一分鐘一次判斷：訊號程式最多等 50 秒，而且在 repo 根目錄執行。
            self.assertEqual((run.call_args.kwargs["timeout"], run.call_args.kwargs["cwd"], run.call_args.kwargs["check"]), (50, ROOT, False))


T1_CONFIG = ROOT / "strategies" / "bots" / "t1-channel-breakout.yaml"
B1_CONFIG = ROOT / "strategies" / "bots" / "b1-basis-deviation.yaml"
E1_CONFIG = ROOT / "strategies" / "bots" / "e1-turn-of-month.yaml"
T1_SIGNAL_CONFIG = "workspace/research/cycles/research-20261101-batch-7/t1-paper-signal-0.1.0.yaml"
B1_SIGNAL_CONFIG = "workspace/research/cycles/research-20261101-batch-6/b1-paper-signal-0.1.0.yaml"
T1_DAY = "2026-11-10"  # 週二；離 11 月的結算日 11/18 還有 6 個交易日
# 11/10 進場的 T1：最多抱到離結算日剩 3 個交易日的 11/13，連進場日共 4 個交易日。
T1_PLAN = {"front_delivery_month": "202611", "trading_days_to_expiry": 6, "holding_trading_days": 4, "exit_session_date": "2026-11-13"}


def signal_arguments(strategy_id: str, signal_config: str, day: str) -> list[str]:
    return ["signal", "--strategy", strategy_id, "--version", "0.1.0", "--data", "TMF", "--config", signal_config, "--as-of", day, "--allow-prospective-as-of"]


def held_signal(
    raw: object,
    reason: object,
    *,
    strategy_id: str = "tmf-channel-breakout-long",
    version: str = "0.1.0",
    day: str | None = None,
    status: str = "ok",
    code: int = 0,
    error: object = "market_data_missing",
    **fields: object,
):
    """T1、B1 這一型的假訊號程式：答案只有方向、原因與訊號日的數字，契約與持有天數不在裡面。"""

    def run(arguments: list[str]) -> tuple[int, str]:
        run.calls.append(arguments)
        as_of = day or arguments[arguments.index("--as-of") + 1]
        answer = {"as_of": as_of, "raw_signal": raw, "effective_session": "day", "decision_reason": reason, "uses_execution_day_close": False, "end_of_day_flat": False, "signal_date": "2026-11-09", **fields}
        body = {
            "status": status,
            "data": {"strategy_id": strategy_id, "strategy_version": version, "signal": answer},
            "error": None if status == "ok" else {"code": error},
        }
        return code, json.dumps(body)

    run.calls = []
    return run


def no_signal_program(arguments: list[str]) -> tuple[int, str]:
    raise AssertionError("這個策略不該執行訊號程式")


class MultiDayFixture(DailyOpenFixture):
    BOT_CONFIG = T1_CONFIG

    def setUp(self) -> None:
        super().setUp()
        self.config = load_config(self.BOT_CONFIG)

    def tick(self, engine: Engine, clock: str, day: str = T1_DAY):
        return BotFixture.tick(self, engine, clock, day)

    def judgments(self, engine: Engine) -> list[tuple[str, bool, str]]:
        return [(item["trading_date"], item["payload"]["entered"], item["payload"]["reason"]) for item in engine.book.events(kind="judgment")]

    def evidence(self, engine: Engine, day: str = T1_DAY) -> dict:
        return engine.book.events(kind="judgment", trading_date=day)[0]["payload"]["evidence"]


class ChannelBreakoutBotTest(MultiDayFixture):
    """T1 通道突破做多：前一天的日線訊號，08:47 進場，抱到第 N 個交易日的夜盤開盤。"""

    def test_a_breakout_enters_at_0847_and_leaves_at_the_night_open_of_the_last_session(self) -> None:
        runner = held_signal("long", "signal_long", signal_close=27100.0, entry_channel_high=27050.0)
        engine = self.engine(runner)
        self.assertEqual(self.tick(engine, "08:46").action, "idle")
        self.assertEqual((runner.calls, self.market.quotes), ([], []))
        entered = self.tick(engine, "08:47")
        self.assertEqual((entered.action, entered.reason), ("entered", "signal_long"))
        # 做多：用賣價 27001 再加 2 點；停損在進場價下方 380 點。
        self.assertEqual((entered.detail["side"], entered.detail["fill_price"], entered.detail["stop_price"]), ("long", 27003.0, 26623.0))
        self.assertEqual((entered.detail["contract"], entered.detail["delivery_month"], entered.detail["contracts"]), ("TMFK6", "202611", 1))
        self.assertEqual(runner.calls, [signal_arguments("tmf-channel-breakout-long", T1_SIGNAL_CONFIG, T1_DAY)])
        self.assertEqual((self.market.windows, self.market.quotes), ([], [("TMF", "202611", 60)]))
        self.assertEqual(
            self.evidence(engine),
            {**T1_PLAN, "raw_signal": "long", "decision_reason": "signal_long", "signal_date": "2026-11-09", "signal_close": 27100.0, "entry_channel_high": 27050.0},
        )
        # 日盤、夜盤、半夜都續抱並看停損；兩盤之間沒有行情，不問。隔天進場時段之前也只是續抱。
        for day, clock, reason in (
            (T1_DAY, "13:44", ""), (T1_DAY, "13:45", "market_closed"), (T1_DAY, "14:59", "market_closed"), (T1_DAY, "15:00", ""), (T1_DAY, "23:59", ""),
            ("2026-11-11", "04:59", ""), ("2026-11-11", "05:00", "market_closed"), ("2026-11-11", "08:44", "market_closed"), ("2026-11-11", "08:46", ""),
        ):
            result = self.tick(engine, clock, day)
            self.assertEqual((result.action, result.reason), ("holding", reason), (day, clock))
        self.assertEqual(len(self.market.quotes), 1 + 5)
        self.assertEqual((self.judgments(engine), engine.book.events(kind="skip")), ([(T1_DAY, True, "signal_long")], []))
        # 持有中的交易日，進場時段一到就記一筆「還持有」，一天只記一筆。
        for clock in ("08:47", "08:48", "13:00"):
            self.assertEqual(self.tick(engine, clock, "2026-11-11").action, "holding")
        self.assertEqual(self.judgments(engine)[1:], [("2026-11-11", False, "position_held")])
        held = engine.book.events(kind="judgment", trading_date="2026-11-11")[0]
        self.assertEqual((held["at"], held["payload"]["evidence"]), ("2026-11-11T08:47:05+08:00", {"entry_trading_date": T1_DAY}))
        self.assertEqual(self.tick(engine, "08:47", "2026-11-12").action, "holding")
        self.market.last = 27100.0
        self.assertEqual(self.tick(engine, "08:47", "2026-11-13").action, "holding")
        self.assertEqual(self.tick(engine, "14:59", "2026-11-13").action, "holding")
        exited = self.tick(engine, "15:00", "2026-11-13")
        # 賣出：用買價 27099 再讓 2 點；(27097-27003)*10 - 80。
        self.assertEqual((exited.action, exited.reason, exited.detail["fill_price"], exited.detail["pnl_twd"]), ("exited", "holding_limit_reached", 27097.0, 860.0))
        self.assertEqual((exited.detail["entry_trading_date"], exited.detail["stop_seen_by"]), (T1_DAY, None))
        self.assertEqual(
            self.judgments(engine),
            [(T1_DAY, True, "signal_long"), ("2026-11-11", False, "position_held"), ("2026-11-12", False, "position_held"), ("2026-11-13", False, "position_held")],
        )
        # 出場之後當天不再判斷；訊號只在進場那天問過一次。
        self.assertEqual(self.tick(engine, "15:01", "2026-11-13").action, "idle")
        self.assertIsNone(engine.book.position())
        self.assertEqual(len(runner.calls), 1)

    def test_the_holding_plan_follows_the_old_papers_expiry_rules(self) -> None:
        t1, b1, e1 = (load_strategy(load_config(path), self.calendar) for path in (T1_CONFIG, B1_CONFIG, E1_CONFIG))
        cases = [
            # clip_holding（T1）：最多 20 個交易日，而且只抱到離最後交易日還剩 3 個交易日的那一天。
            (t1, "2026-11-10", ("202611", 6, 4, "2026-11-13")),
            (t1, "2026-11-12", ("202611", 4, 2, "2026-11-13")),
            (t1, "2026-11-13", "expiry_too_close"),  # 只剩 3 個交易日
            (t1, "2026-11-17", "expiry_too_close"),
            (t1, "2026-11-18", ("202612", 20, 18, "2026-12-11")),  # 結算日當天起是 12 月契約
            (t1, "2026-04-15", ("202605", 24, 20, "2026-05-13")),  # 離到期夠遠：抱滿 20 個交易日
            # window_after_holding（B1 抱 3 天、E1 抱 4 天）：抱完之後還要剩 3 個交易日。
            (b1, "2026-11-05", ("202611", 9, 3, "2026-11-09")),  # 跨一個週末
            (b1, "2026-11-10", ("202611", 6, 3, "2026-11-12")),
            (b1, "2026-11-11", "expiry_too_close"),
            (b1, "2026-11-18", ("202612", 20, 3, "2026-11-20")),
            (e1, "2026-11-09", ("202611", 7, 4, "2026-11-12")),
            (e1, "2026-11-10", "expiry_too_close"),
            (e1, "2026-11-30", ("202612", 12, 4, "2026-12-03")),
            # 舊 Paper 自己的測試裡寫死的答案（cmd/quant-cloud-runtime 的 portfolio_*_test.go）。
            (t1, "2026-10-13", ("202610", 6, 4, "2026-10-16")),
            (t1, "2026-10-16", "expiry_too_close"),
            (t1, "2026-09-17", ("202610", 21, 19, "2026-10-16")),
            (t1, "2026-10-22", ("202611", 17, 15, "2026-11-13")),
            (b1, "2026-10-13", ("202610", 6, 3, "2026-10-15")),
            (b1, "2026-10-14", "expiry_too_close"),
            (e1, "2026-10-30", ("202611", 13, 4, "2026-11-04")),
            # 跨年：2026/12/16 起近月是 2027 年 1 月（最後交易日 2027-01-20）。
            (t1, "2026-12-16", ("202701", 23, 20, "2027-01-14")),
            # 近月是 2028 年 1 月：沒有 2028 的休市表就查不到它的最後交易日。
            (t1, "2027-12-15", "expiry_unverified"),
            (b1, "2027-12-30", "expiry_unverified"),
        ]
        for strategy, day, expected in cases:
            plan, refusal = strategy.plan(date.fromisoformat(day))
            if isinstance(expected, str):
                self.assertEqual((plan, refusal), (None, expected), (strategy.config.name, day))
            else:
                self.assertEqual(
                    (plan.delivery_month, plan.trading_days_to_expiry, plan.holding_trading_days, plan.exit_session.isoformat(), refusal),
                    (*expected, ""),
                    (strategy.config.name, day),
                )
            # 最後一個持有日之後，離最後交易日至少還有 3 個交易日。
            if plan is not None:
                month = plan.delivery_month
                expiry = self.calendar.settlement_date(int(month[:4]), int(month[4:]))
                self.assertGreaterEqual(self.calendar.trading_days_after(plan.exit_session, expiry), 3, (strategy.config.name, day))
        # 持有天數從一個交易日起算、至少 1 天；不是的話算不出出場日，也就不進場。
        self.assertEqual(self.calendar.session_date(date(2026, 11, 13), 2), date(2026, 11, 16))
        for first, sessions in ((date(2026, 11, 21), 1), (date(2026, 11, 10), 0)):
            with self.assertRaises(CalendarUnknown, msg=(first, sessions)):
                self.calendar.session_date(first, sessions)
        self.assertEqual(t1.plan(date(2026, 11, 21)), (None, "expiry_unverified"))  # 週六

    def test_a_day_too_close_to_expiry_is_flat_without_asking_the_signal(self) -> None:
        runner = held_signal("long", "signal_long")
        engine = self.engine(runner)
        result = self.tick(engine, "08:47", "2026-11-13")
        self.assertEqual((result.action, result.reason), ("flat", "expiry_too_close"))
        self.assertEqual((runner.calls, self.market.quotes, self.evidence(engine, "2026-11-13")), ([], [], {}))
        self.assertEqual(self.tick(engine, "08:48", "2026-11-13").action, "idle")
        engine.book.close()
        # 前一天還可以進場，但只抱 2 個交易日：隔天夜盤開盤就出場。
        with tempfile.TemporaryDirectory() as folder:
            self.state = Path(folder)
            engine = self.engine(runner)
            self.assertEqual(self.tick(engine, "08:47", "2026-11-12").action, "entered")
            evidence = self.evidence(engine, "2026-11-12")
            self.assertEqual((evidence["trading_days_to_expiry"], evidence["holding_trading_days"], evidence["exit_session_date"]), (4, 2, "2026-11-13"))
            self.assertEqual(self.tick(engine, "14:59", "2026-11-13").action, "holding")
            self.assertEqual(self.tick(engine, "15:00", "2026-11-13").reason, "holding_limit_reached")
            engine.book.close()
        # 結算日當天起交易的是 12 月契約。
        with tempfile.TemporaryDirectory() as folder:
            self.state = Path(folder)
            engine = self.engine(runner)
            entered = self.tick(engine, "08:47", "2026-11-18")
            self.assertEqual((entered.action, entered.detail["contract"], entered.detail["delivery_month"]), ("entered", "TMFL6", "202612"))
            self.assertEqual(self.evidence(engine, "2026-11-18")["exit_session_date"], "2026-12-11")
            engine.book.close()
        # 近月的最後交易日查不到（跨年而沒有下一年的休市表）：當天空手。
        with tempfile.TemporaryDirectory() as folder:
            self.state = Path(folder)
            engine = self.engine(runner)
            self.assertEqual(self.tick(engine, "08:47", "2027-12-15").reason, "expiry_unverified")
            engine.book.close()
        self.assertEqual(len(runner.calls), 2)

    def test_answers_that_are_not_the_configured_entry_never_enter(self) -> None:
        answered = {"raw_signal": "flat", "signal_date": "2026-11-09"}
        cases = [
            # 訊號程式自己的空手原因照記，連同它算出來的數字。
            (held_signal("flat", "no_breakout", signal_close=27000.0, entry_channel_high=27050.0), "no_breakout", {**answered, "decision_reason": "no_breakout", "signal_close": 27000.0, "entry_channel_high": 27050.0}),
            (held_signal("flat", "lookback_history_insufficient", entry_channel_high=None), "lookback_history_insufficient", {**answered, "decision_reason": "lookback_history_insufficient", "entry_channel_high": None}),
            (held_signal("flat", "previous_completed_session_missing"), "previous_completed_session_missing", {**answered, "decision_reason": "previous_completed_session_missing"}),
            (held_signal("flat", "Not A Code"), "signal_invalid", {**answered, "decision_reason": "Not A Code"}),
            # 這個策略只做多，而且只認自己的進場原因。
            (held_signal("short", "signal_long"), "signal_invalid", {**answered, "raw_signal": "short", "decision_reason": "signal_long"}),
            (held_signal("long", "three_lower_tx_closes"), "signal_invalid", {**answered, "raw_signal": "long", "decision_reason": "three_lower_tx_closes"}),
            # 不是這個策略、這個版本、當天的答案，或訊號程式失敗：只留下行事曆算出來的部分。
            (held_signal("long", "signal_long", strategy_id="tmf-basis-deviation-long"), "signal_invalid", {}),
            (held_signal("long", "signal_long", version="0.2.0"), "signal_invalid", {}),
            (held_signal("long", "signal_long", day="2026-11-09"), "signal_invalid", {}),
            (held_signal("long", "signal_long", status="error", code=4), "signal_failed:market_data_missing", {}),
            (lambda arguments: (124, ""), "signal_failed", {}),
        ]
        for number, (runner, expected, extra) in enumerate(cases):
            with tempfile.TemporaryDirectory() as folder:
                self.state = Path(folder)
                engine = self.engine(runner)
                result = self.tick(engine, "08:47")
                self.assertEqual((result.action, result.reason), ("flat", expected), number)
                self.assertEqual(self.evidence(engine), {**T1_PLAN, **extra}, number)
                self.assertIsNone(engine.book.position())
                # 當天就此定案，不再問。
                self.assertEqual(self.tick(engine, "08:48").action, "idle", number)
                engine.book.close()
        self.assertEqual(self.market.quotes, [])

    def test_the_stop_is_watched_at_night_and_on_the_days_after_entry(self) -> None:
        runner = held_signal("long", "signal_long")
        # 進場當晚夜盤的成交價碰到停損價：當下出場，買價 26622 已經比停損價差，用它再讓 2 點。
        engine = self.engine(runner)
        self.assertEqual(self.tick(engine, "08:47").detail["stop_price"], 26623.0)
        self.market.last = 26624.0
        self.assertEqual(self.tick(engine, "20:00").action, "holding")
        self.market.last = 26623.0
        exited = self.tick(engine, "20:01")
        self.assertEqual((exited.reason, exited.detail["stop_seen_by"], exited.detail["fill_price"], exited.detail["pnl_twd"]), ("protective_stop", "last", 26620.0, -3910.0))
        engine.book.close()
        # 隔天之後只看每分鐘的成交價：當盤最低和進場那一刻的不能比。
        with tempfile.TemporaryDirectory() as folder:
            self.state, self.market.last = Path(folder), 27000.0
            engine = self.engine(runner)
            self.tick(engine, "08:47")
            self.market.last, self.market.low = 26900.0, 26000.0
            self.assertEqual(self.tick(engine, "10:00", "2026-11-11").action, "holding")
            # 隔天一開盤就跳空到停損價之下：用當下的價出場，不是停損價。
            self.market.last = 26000.0
            exited = self.tick(engine, "08:45", "2026-11-12")
            self.assertEqual((exited.reason, exited.detail["stop_seen_by"], exited.detail["fill_price"], exited.detail["pnl_twd"]), ("protective_stop", "last", 25997.0, -10140.0))
            engine.book.close()

    def test_a_day_that_began_holding_is_not_entered_again_after_a_stop(self) -> None:
        runner = held_signal("long", "signal_long")
        engine = self.engine(runner)
        self.tick(engine, "08:47")
        self.assertEqual(self.tick(engine, "08:47", "2026-11-11").action, "holding")
        # 第二天 10:00 停損：當天已經記過「還持有」，不再判斷進場。
        self.market.last = 26600.0
        self.assertEqual(self.tick(engine, "10:00", "2026-11-11").reason, "protective_stop")
        self.market.last = 27000.0
        self.assertEqual(self.tick(engine, "10:01", "2026-11-11").action, "idle")
        self.assertEqual((self.judgments(engine)[1:], len(runner.calls)), ([("2026-11-11", False, "position_held")], 1))
        # 再下一個交易日照常判斷，有訊號就再進場。
        self.assertEqual(self.tick(engine, "08:47", "2026-11-12").action, "entered")
        self.assertEqual(len(runner.calls), 2)
        # 停損剛好發生在進場時段的那一分鐘：那一分鐘開始時還持有，當天也不再進場。
        self.market.last = 26600.0
        stopped = self.tick(engine, "08:47", "2026-11-13")
        self.assertEqual((stopped.action, stopped.reason), ("exited", "protective_stop"))
        self.market.last = 27000.0
        self.assertEqual(self.tick(engine, "08:48", "2026-11-13").action, "idle")
        self.assertEqual((self.judgments(engine)[-1], len(runner.calls)), (("2026-11-13", False, "position_held"), 2))

    def test_a_stop_before_the_entry_window_leaves_the_day_to_be_judged(self) -> None:
        runner = held_signal("long", "signal_long")
        engine = self.engine(runner)
        self.tick(engine, "08:47")
        # 半夜夜盤停損：進場時段開始時已經空手，當天照訊號判斷。
        self.market.last = 26600.0
        self.assertEqual(self.tick(engine, "03:00", "2026-11-11").reason, "protective_stop")
        self.market.last = 27000.0
        self.assertEqual(self.tick(engine, "08:46", "2026-11-11").action, "idle")
        self.assertEqual(self.tick(engine, "08:47", "2026-11-11").action, "entered")
        self.assertEqual((self.judgments(engine), len(runner.calls)), ([(T1_DAY, True, "signal_long"), ("2026-11-11", True, "signal_long")], 2))

    def test_an_outage_or_a_bot_that_was_down_only_delays_the_exit(self) -> None:
        runner = held_signal("long", "signal_long")
        engine = self.engine(runner)
        self.tick(engine, "08:47")
        # 持有中讀不到報價：當天「還持有」照記，讀不到的事只記一筆。
        self.market.fail = "quote_stale"
        for clock in ("08:47", "08:48"):
            result = self.tick(engine, clock, "2026-11-11")
            self.assertEqual((result.action, result.reason), ("skipped", "quote_unavailable:quote_stale"))
        self.assertEqual(self.judgments(engine)[1:], [("2026-11-11", False, "position_held")])
        # 最後一個持有日 15:00 也讀不到：下一分鐘再試，讀到就出場。
        self.assertEqual(self.tick(engine, "15:00", "2026-11-13").action, "skipped")
        self.market.fail = None
        exited = self.tick(engine, "15:01", "2026-11-13")
        self.assertEqual((exited.action, exited.reason), ("exited", "holding_limit_reached"))
        self.assertEqual(
            [(item["trading_date"], item["payload"]["reason"], item["payload"]["phase"]) for item in engine.book.events(kind="skip")],
            [("2026-11-11", "quote_unavailable:quote_stale", "holding"), ("2026-11-13", "quote_unavailable:quote_stale", "holding")],
        )
        engine.book.close()
        # bot 從進場後一直沒醒著，下週一開盤前才醒：一開盤就出場，之後照常判斷當天。
        with tempfile.TemporaryDirectory() as folder:
            self.state = Path(folder)
            engine = self.engine(runner)
            self.tick(engine, "08:47")
            self.assertEqual(self.tick(engine, "08:30", "2026-11-16").reason, "market_closed")
            late = self.tick(engine, "08:45", "2026-11-16")
            self.assertEqual((late.action, late.reason, late.detail["entry_trading_date"]), ("exited", "holding_limit_reached", T1_DAY))
            self.assertEqual(self.tick(engine, "08:47", "2026-11-16").reason, "expiry_too_close")
            self.assertEqual(self.judgments(engine), [(T1_DAY, True, "signal_long"), ("2026-11-16", False, "expiry_too_close")])
            engine.book.close()

    def test_the_exit_time_and_the_held_day_note_start_at_their_first_second(self) -> None:
        engine = self.engine(held_signal("long", "signal_long"))
        self.tick(engine, "08:47")
        position = engine.book.position()
        # 出場時間的第一秒就算到了，早一秒還沒到。
        limit = datetime(2026, 11, 13, 15, 0, tzinfo=TAIPEI)
        self.assertIsNone(engine.strategy.exit_reason(limit - timedelta(seconds=1), position))
        self.assertEqual(engine.strategy.exit_reason(limit, position), "holding_limit_reached")
        # 「還持有」那一筆在進場時段的第一秒就記，早一秒不記。
        opens = datetime(2026, 11, 11, 8, 47, tzinfo=TAIPEI)
        self.assertEqual(engine.tick(opens - timedelta(seconds=1)).action, "holding")
        self.assertEqual(self.judgments(engine)[1:], [])
        self.assertEqual(engine.tick(opens).action, "holding")
        self.assertEqual(
            [(item["at"], item["payload"]["reason"]) for item in engine.book.events(kind="judgment", trading_date="2026-11-11")],
            [("2026-11-11T08:47:00+08:00", "position_held")],
        )

    def test_a_held_trading_day_is_noted_even_when_the_bot_wakes_between_sessions(self) -> None:
        engine = self.engine(held_signal("long", "signal_long"))
        self.tick(engine, "08:47")
        asked = len(self.market.quotes)
        # bot 隔天早上沒醒著，13:50 才醒：這時沒有盤、不問行情，但當天「還持有」照記，每個交易日都有一筆。
        result = self.tick(engine, "13:50", "2026-11-11")
        self.assertEqual((result.action, result.reason, len(self.market.quotes)), ("holding", "market_closed", asked))
        self.assertEqual(self.judgments(engine)[1:], [("2026-11-11", False, "position_held")])
        self.assertEqual(self.tick(engine, "15:00", "2026-11-11").reason, "")
        self.assertEqual(len(self.judgments(engine)), 2)

    def test_a_holding_clock_that_cannot_be_checked_closes_the_position(self) -> None:
        engine = self.engine(held_signal("long", "signal_long"))
        self.tick(engine, "08:47")
        position, noon = engine.book.position(), at("12:00", "2026-11-11")
        self.assertIsNone(engine.strategy.exit_reason(noon, position))
        # 部位的契約不是進場日的近月：算出來的持有天數不是這一筆的。
        self.assertEqual(engine.strategy.exit_reason(noon, dataclasses.replace(position, delivery_month="202612")), "holding_clock_unverified")
        engine.book.close()
        # 休市表讀不到：不知道該抱到哪一天，有報價就出場；那一天也不記成「還持有」。
        empty = Path(self.tmp.name) / "no-calendars"
        empty.mkdir()
        self.calendar = TradingCalendar(empty)
        blind = self.engine(held_signal("long", "signal_long"))
        exited = self.tick(blind, "08:47", "2026-11-11")
        self.assertEqual((exited.action, exited.reason), ("exited", "holding_clock_unverified"))
        self.assertEqual(self.judgments(blind), [(T1_DAY, True, "signal_long")])

    def test_the_stop_file_blocks_new_entries_but_not_a_held_position(self) -> None:
        runner = held_signal("long", "signal_long")
        engine = self.engine(runner)
        self.tick(engine, "08:47")
        (self.state / "STOP").write_text("", encoding="utf-8")
        self.assertEqual(self.tick(engine, "08:47", "2026-11-11").action, "holding")
        self.assertEqual(self.tick(engine, "15:00", "2026-11-13").reason, "holding_limit_reached")
        # 出場之後 STOP 還在：下一個能進場的交易日不進場，也不問訊號。
        result = self.tick(engine, "08:47", "2026-11-18")
        self.assertEqual((result.action, result.reason), ("flat", "stopped_by_owner"))
        self.assertEqual(
            (self.judgments(engine), len(runner.calls)),
            ([(T1_DAY, True, "signal_long"), ("2026-11-11", False, "position_held"), ("2026-11-13", False, "position_held"), ("2026-11-18", False, "stopped_by_owner")], 1),
        )

    def test_multi_day_settings_are_checked_when_the_bot_starts(self) -> None:
        t1, b1, e1 = (path.read_text(encoding="utf-8") for path in (T1_CONFIG, B1_CONFIG, E1_CONFIG))
        entries = "  entry_signals:\n    long: signal_long\n"
        path = self.state / "bad.yaml"
        for text, old, new in [
            (t1, "holding_trading_days: 20", "holding_trading_days: 0"),
            (t1, "holding_trading_days: 20", "holding_trading_days: 21"),
            (t1, "holding_trading_days: 20", "holding_trading_days: true"),
            (t1, "holding_trading_days: 20", 'holding_trading_days: "20"'),
            (t1, "holding_trading_days: 20", "holding_trading_days: 2.5"),
            (t1, "holding_trading_days: 20", "holding_days: 20"),
            (t1, "minimum_trading_days_to_expiry: 3", "minimum_trading_days_to_expiry: 0"),
            (t1, "minimum_trading_days_to_expiry: 3", "minimum_trading_days_to_expiry: 11"),
            (t1, "minimum_trading_days_to_expiry: 3", "minimum_days_to_expiry: 3"),
            (t1, "expiry_rule: clip_holding", "expiry_rule: roll"),
            (t1, "expiry_rule: clip_holding", "expiry_policy: clip_holding"),
            (t1, "entry_rule: signal", "entry_rule: always"),
            (t1, "entry_rule: signal", "entry_kind: signal"),
            (t1, f"  signal_config: {T1_SIGNAL_CONFIG}\n", ""),
            (t1, entries, ""),
            (t1, entries, "  entry_signals:\n    flat: no_breakout\n"),
            # 沒加引號的 15:00 會被 YAML 讀成一個數字。
            (t1, 'exit_time: "15:00"', "exit_time: 15:00"),
            (t1, 'entry_time: "08:47"', 'entry_time: "8h47"'),
            (t1, "entry_grace_seconds: 120", "entry_grace_seconds: 601"),
            (b1, "contract_check: basis_front_month", "contract_check: any_month"),
            (e1, "side: long", "side: flat"),
            (e1, "  side: long\n", ""),
        ]:
            self.assertEqual(text.count(old), 1, old)
            path.write_text(text.replace(old, new), encoding="utf-8")
            with self.assertRaises(ConfigError, msg=new) as caught:
                load_strategy(load_config(path), self.calendar)
            self.assertEqual(caught.exception.code, "bot_config_invalid", new)
        # 邊界上的值可以用：持有 1 至 20 個交易日，離到期至少 1 至 10 個交易日。
        for old, new, day, expected in [
            ("holding_trading_days: 20", "holding_trading_days: 1", "2026-11-10", (1, "2026-11-10")),
            ("holding_trading_days: 20", "holding_trading_days: 19", "2026-04-15", (19, "2026-05-12")),
            ("minimum_trading_days_to_expiry: 3", "minimum_trading_days_to_expiry: 1", "2026-11-16", (2, "2026-11-17")),
            ("minimum_trading_days_to_expiry: 3", "minimum_trading_days_to_expiry: 10", "2026-11-18", (11, "2026-12-02")),
        ]:
            path.write_text(t1.replace(old, new), encoding="utf-8")
            plan, refusal = load_strategy(load_config(path), self.calendar).plan(date.fromisoformat(day))
            self.assertEqual((plan.holding_trading_days, plan.exit_session.isoformat(), refusal), (*expected, ""), new)

    def test_an_intraday_bot_gets_no_held_day_judgment(self) -> None:
        # S3 是日內策略：隔天進場時段裡醒來還有部位，先出場，下一分鐘照常判斷當天。
        self.config = load_config(S3_CONFIG)
        runner = daily_signal("long", "three_lower_tx_closes")
        engine = self.engine(runner)
        self.tick(engine, "08:47", S3_DAY)
        # 13:43 沒醒著：收盤後與隔天開盤前都沒有盤，出不了場。
        for day, clock in ((S3_DAY, "13:45"), ("2026-11-10", "08:44")):
            self.assertEqual(self.tick(engine, clock, day).reason, "market_closed")
        late = self.tick(engine, "08:47", "2026-11-10")
        self.assertEqual((late.action, late.reason), ("exited", "late_exit"))
        self.assertEqual(self.tick(engine, "08:48", "2026-11-10").action, "entered")
        self.assertEqual(self.judgments(engine), [(S3_DAY, True, "three_lower_tx_closes"), ("2026-11-10", True, "three_lower_tx_closes")])


class MarketHoursTest(MultiDayFixture):
    """持有中只在交易所可能有行情的時段問行情。"""

    def test_the_sessions_are_the_product_specs(self) -> None:
        sessions = json.loads((ROOT / "rules" / "product-specs" / "tmf-1.0.0.json").read_text(encoding="utf-8"))["trading_sessions"]
        self.assertEqual(sessions["day"], f"{engine_module.DAY_OPENS:%H:%M}-{engine_module.DAY_CLOSES:%H:%M}")
        self.assertEqual(sessions["night"], f"{engine_module.NIGHT_OPENS:%H:%M}-{engine_module.NIGHT_CLOSES:%H:%M}")

    def test_the_market_may_be_open_only_in_the_day_and_night_sessions_of_trading_days(self) -> None:
        for moment, expected in (
            # 11/16 是週一：日盤 08:45 到 13:45，夜盤 15:00 到隔天 05:00。
            ("2026-11-16T08:44:59", False), ("2026-11-16T08:45:00", True), ("2026-11-16T13:44:59", True), ("2026-11-16T13:45:00", False),
            ("2026-11-16T14:59:59", False), ("2026-11-16T15:00:00", True), ("2026-11-16T23:59:59", True),
            ("2026-11-17T00:00:00", True), ("2026-11-17T04:59:59", True), ("2026-11-17T05:00:00", False),
            # 週五的夜盤開到週六清晨；週末其餘時間與週一清晨都沒有盤。
            ("2026-11-14T04:59:59", True), ("2026-11-14T05:00:00", False), ("2026-11-14T10:00:00", False), ("2026-11-14T15:00:00", False),
            ("2026-11-15T02:00:00", False), ("2026-11-15T20:00:00", False), ("2026-11-16T02:00:00", False),
            # 10/23（五）與 10/26（一）休市：10/22 開的夜盤算到 10/23 清晨，之後到 10/27 日盤才有盤。
            ("2026-10-22T15:00:00", True), ("2026-10-23T02:00:00", True), ("2026-10-23T10:00:00", False), ("2026-10-23T16:00:00", False),
            ("2026-10-24T02:00:00", False), ("2026-10-26T10:00:00", False), ("2026-10-26T16:00:00", False), ("2026-10-27T02:00:00", False), ("2026-10-27T08:45:00", True),
            # 沒有休市表的年份：平日有盤的鐘點當作有盤（寧可多問），本來就沒盤的鐘點與週末還是沒有。
            ("2027-01-04T10:00:00", True), ("2027-01-04T20:00:00", True), ("2027-01-05T03:00:00", True),
            ("2027-01-04T06:00:00", False), ("2027-01-04T14:00:00", False), ("2027-01-02T10:00:00", False), ("2027-01-03T03:00:00", False),
        ):
            now = datetime.fromisoformat(moment).replace(tzinfo=TAIPEI)
            self.assertEqual(market_may_be_open(self.calendar, now), expected, moment)

    def test_a_held_position_is_neither_priced_nor_closed_while_there_is_no_market(self) -> None:
        engine = self.engine(held_signal("long", "signal_long"))
        self.tick(engine, "08:47")
        asked = len(self.market.quotes)
        # 日盤收盤後到夜盤開盤前不問行情：就算報價掉到停損價之下，也不會在沒有盤的時候成交。
        self.market.last = 26000.0
        for clock in ("13:45", "14:59"):
            result = self.tick(engine, clock)
            self.assertEqual((result.action, result.reason, result.detail), ("holding", "market_closed", None), clock)
        self.assertEqual((len(self.market.quotes), engine.book.events(kind="skip")), (asked, []))
        # 夜盤一開盤看到價格在停損價之下：用當下的價出場。
        exited = self.tick(engine, "15:00")
        self.assertEqual((exited.reason, exited.detail["fill_price"]), ("protective_stop", 25997.0))
        self.assertEqual(len(self.market.quotes), asked + 1)


class BasisDeviationBotTest(MultiDayFixture):
    """B1 期現價差反向做多：抱 3 個交易日；算價差的那個期貨月份必須是當天的近月。"""

    BOT_CONFIG = B1_CONFIG

    def basis(self, raw: str = "long", reason: str = "signal_long", contract: object = "202611", **fields: object):
        return held_signal(raw, reason, strategy_id="tmf-basis-deviation-long", basis_futures_contract=contract, basis_points=-35.0, basis_deviation_points=-41.5, percentile_rank=0.05, **fields)

    def test_a_cheap_future_is_bought_and_held_three_sessions_across_a_weekend(self) -> None:
        runner = self.basis(signal_date="2026-11-04")
        engine = self.engine(runner)
        entered = self.tick(engine, "08:47", "2026-11-05")  # 週四
        self.assertEqual((entered.action, entered.reason, entered.detail["side"], entered.detail["contract"]), ("entered", "signal_long", "long", "TMFK6"))
        self.assertEqual(runner.calls, [signal_arguments("tmf-basis-deviation-long", B1_SIGNAL_CONFIG, "2026-11-05")])
        self.assertEqual(
            self.evidence(engine, "2026-11-05"),
            {
                "front_delivery_month": "202611", "trading_days_to_expiry": 9, "holding_trading_days": 3, "exit_session_date": "2026-11-09",
                "raw_signal": "long", "decision_reason": "signal_long", "signal_date": "2026-11-04",
                "basis_futures_contract": "202611", "basis_points": -35.0, "basis_deviation_points": -41.5, "percentile_rank": 0.05,
            },
        )
        self.assertEqual(self.tick(engine, "15:00", "2026-11-06").action, "holding")
        # 週五的夜盤開到週六清晨；之後整個週末沒有盤：不問行情、不記「還持有」，價格也不會被拿來成交。
        self.assertEqual(self.tick(engine, "04:59", "2026-11-07").reason, "")
        asked = len(self.market.quotes)
        self.market.last = 26000.0
        for day, clock in (("2026-11-07", "05:00"), ("2026-11-07", "08:47"), ("2026-11-08", "08:47"), ("2026-11-08", "20:00"), ("2026-11-09", "02:00"), ("2026-11-09", "08:44")):
            result = self.tick(engine, clock, day)
            self.assertEqual((result.action, result.reason), ("holding", "market_closed"), (day, clock))
        self.assertEqual(len(self.market.quotes), asked)
        self.market.last = 27100.0
        self.assertEqual(self.tick(engine, "08:45", "2026-11-09").reason, "")
        self.assertEqual(self.tick(engine, "14:59", "2026-11-09").action, "holding")
        exited = self.tick(engine, "15:00", "2026-11-09")
        self.assertEqual((exited.action, exited.reason, exited.detail["pnl_twd"]), ("exited", "holding_limit_reached", 860.0))
        self.assertEqual(
            self.judgments(engine),
            [("2026-11-05", True, "signal_long"), ("2026-11-06", False, "position_held"), ("2026-11-09", False, "position_held")],
        )
        self.assertEqual(engine.book.events(kind="skip"), [])

    def test_the_basis_month_must_be_the_front_month(self) -> None:
        # (日期, 價差用的月份, 結果)。結算日 11/18 當天起近月是 12 月。
        for day, contract, expected in (
            ("2026-11-10", "202612", "basis_contract_mismatch"),
            ("2026-11-10", None, "basis_contract_mismatch"),
            ("2026-11-10", "TXF202611", "basis_contract_mismatch"),
            ("2026-11-18", "202611", "basis_contract_mismatch"),
            ("2026-11-18", "202612", "signal_long"),
        ):
            with tempfile.TemporaryDirectory() as folder:
                self.state = Path(folder)
                engine = self.engine(self.basis(contract=contract))
                result = self.tick(engine, "08:47", day)
                self.assertEqual(result.reason, expected, (day, contract))
                self.assertEqual(result.action, "entered" if expected == "signal_long" else "flat", (day, contract))
                evidence = self.evidence(engine, day)
                self.assertEqual((evidence["basis_futures_contract"], evidence["front_delivery_month"]), (contract, day < "2026-11-18" and "202611" or "202612"))
                engine.book.close()
        self.assertEqual(self.market.quotes, [("TMF", "202612", 60)])

    def test_a_window_that_would_end_too_close_to_expiry_is_flat_without_asking_the_signal(self) -> None:
        runner = self.basis()
        engine = self.engine(runner)
        # 11/11 進場的話抱到 11/13，之後離結算日 11/18 只剩 3 個交易日；規則要抱完還有 3 天以上。
        result = self.tick(engine, "08:47", "2026-11-11")
        self.assertEqual((result.action, result.reason, runner.calls), ("flat", "expiry_too_close", []))
        engine.book.close()
        with tempfile.TemporaryDirectory() as folder:
            self.state = Path(folder)
            engine = self.engine(runner)
            self.assertEqual(self.tick(engine, "08:47", "2026-11-10").action, "entered")
            self.assertEqual(self.tick(engine, "14:59", "2026-11-12").action, "holding")
            self.assertEqual(self.tick(engine, "15:00", "2026-11-12").reason, "holding_limit_reached")
            engine.book.close()

    def test_the_signal_programs_own_flat_reasons_reach_the_book(self) -> None:
        for reason in ("deviation_not_extreme", "basis_input_missing", "basis_contract_mismatch", "lookback_history_insufficient", "previous_completed_session_missing"):
            with tempfile.TemporaryDirectory() as folder:
                self.state = Path(folder)
                engine = self.engine(self.basis("flat", reason))
                result = self.tick(engine, "08:47")
                self.assertEqual((result.action, result.reason), ("flat", reason))
                self.assertEqual((self.evidence(engine)["decision_reason"], self.evidence(engine)["percentile_rank"]), (reason, 0.05))
                engine.book.close()
        self.assertEqual(self.market.quotes, [])


class TurnOfMonthBotTest(MultiDayFixture):
    """E1 月初做多：當月最後一個交易日 08:47 進場，抱到下個月第 3 個交易日的夜盤開盤。沒有價格訊號。"""

    BOT_CONFIG = E1_CONFIG

    def test_the_last_trading_day_of_the_month_is_bought_and_held_into_the_next_month(self) -> None:
        engine = self.engine(no_signal_program)
        self.assertEqual(self.tick(engine, "08:46", "2026-11-30").action, "idle")
        entered = self.tick(engine, "08:47", "2026-11-30")
        self.assertEqual((entered.action, entered.reason), ("entered", "last_trading_date_of_month"))
        self.assertEqual((entered.detail["side"], entered.detail["fill_price"], entered.detail["stop_price"]), ("long", 27003.0, 26623.0))
        # 11/30 已經過了 11 月的結算日：交易的是 12 月契約。
        self.assertEqual((entered.detail["contract"], entered.detail["delivery_month"]), ("TMFL6", "202612"))
        self.assertEqual(
            self.evidence(engine, "2026-11-30"),
            {"front_delivery_month": "202612", "trading_days_to_expiry": 12, "holding_trading_days": 4, "exit_session_date": "2026-12-03"},
        )
        self.assertEqual((self.market.windows, self.market.quotes), ([], [("TMF", "202612", 60)]))
        for day in ("2026-12-01", "2026-12-02"):
            self.assertEqual(self.tick(engine, "08:47", day).action, "holding")
        self.market.last = 27100.0
        self.assertEqual(self.tick(engine, "14:59", "2026-12-03").action, "holding")
        exited = self.tick(engine, "15:00", "2026-12-03")
        self.assertEqual((exited.action, exited.reason, exited.detail["fill_price"], exited.detail["pnl_twd"]), ("exited", "holding_limit_reached", 27097.0, 860.0))
        self.assertEqual(
            self.judgments(engine),
            [("2026-11-30", True, "last_trading_date_of_month"), ("2026-12-01", False, "position_held"), ("2026-12-02", False, "position_held"), ("2026-12-03", False, "position_held")],
        )

    def test_other_days_are_flat_and_say_why(self) -> None:
        engine = self.engine(no_signal_program)
        # 11/16 離結算日很近，但先看的是「是不是月底」，和舊 Paper 的順序一樣。
        for day, expected in (
            ("2026-11-16", "not_last_trading_date_of_month"),
            ("2026-11-27", "not_last_trading_date_of_month"),
            ("2026-12-30", "not_last_trading_date_of_month"),
            # 2027/12/30 是不是月底要看 2028 年哪一天開市；沒有 2028 的休市表就不知道。
            ("2027-12-30", "month_end_unverified"),
        ):
            result = self.tick(engine, "08:47", day)
            self.assertEqual((result.action, result.reason, self.evidence(engine, day)), ("flat", expected, {}), day)
        self.assertEqual(self.market.quotes, [])

    def test_every_month_end_exits_on_the_third_session_of_the_next_month(self) -> None:
        strategy = load_strategy(self.config, self.calendar)

        def sessions(month: int) -> list[date]:
            first = date(2026, month, 1)
            return [first + timedelta(days=offset) for offset in range(31) if (first + timedelta(days=offset)).month == month and self.calendar.is_trading_day(first + timedelta(days=offset))]

        for month in range(1, 12):
            this_month, next_month = sessions(month), sessions(month + 1)
            last = this_month[-1]
            self.assertTrue(self.calendar.is_last_trading_day_of_month(last), last)
            self.assertFalse(self.calendar.is_last_trading_day_of_month(this_month[-2]), last)
            plan, refusal = strategy.plan(last)
            self.assertEqual((refusal, plan.delivery_month, plan.holding_trading_days, plan.exit_session), ("", f"2026{month + 1:02d}", 4, next_month[2]), last)
        # 週末不是交易日，也就不是最後一個交易日。
        self.assertFalse(self.calendar.is_last_trading_day_of_month(date(2026, 10, 31)))

    def test_the_configured_side_and_holding_are_what_the_bot_trades(self) -> None:
        text = E1_CONFIG.read_text(encoding="utf-8")
        path = self.state / "changed.yaml"
        # 方向寫 short 就放空：用買價 26999 再讓 2 點，停損在進場價上方。
        path.write_text(text.replace("side: long", "side: short"), encoding="utf-8")
        self.config = load_config(path)
        engine = self.engine(no_signal_program)
        entered = self.tick(engine, "08:47", "2026-11-30")
        self.assertEqual((entered.action, entered.detail["side"], entered.detail["fill_price"], entered.detail["stop_price"]), ("entered", "short", 26997.0, 27377.0))
        engine.book.close()
        # 抱 20 個交易日的話，10/30 進場會抱進 11 月契約的最後幾天：不進場（舊 Paper 的測試也是這一例）。
        with tempfile.TemporaryDirectory() as folder:
            self.state = Path(folder)
            path.write_text(text.replace("holding_trading_days: 4", "holding_trading_days: 20"), encoding="utf-8")
            self.config = load_config(path)
            engine = self.engine(no_signal_program)
            self.assertEqual(self.tick(engine, "08:47", "2026-10-30").reason, "expiry_too_close")
            engine.book.close()


class MultiDayFrozenVersionTest(MultiDayFixture):
    def test_the_multi_day_bots_follow_their_frozen_strategy_versions(self) -> None:
        import yaml

        listing = yaml.safe_load((ROOT / "rules" / "paper-roster.yaml").read_text(encoding="utf-8"))
        roster, each = {item["strategy_id"]: item for item in listing["strategies"]}, listing["per_strategy"]
        sessions = json.loads((ROOT / "rules" / "product-specs" / "tmf-1.0.0.json").read_text(encoding="utf-8"))["trading_sessions"]
        for path in (T1_CONFIG, B1_CONFIG, E1_CONFIG):
            config = load_config(path)
            settings, name = config.plugin_settings, path.name
            frozen = yaml.safe_load((ROOT / "strategies" / "library" / config.strategy_id / f"{config.strategy_version}.yaml").read_text(encoding="utf-8"))["candidate"]
            parameters, listed = frozen["parameters"], roster[config.strategy_id]
            admission = json.loads((ROOT / frozen["provisional_paper_admission"]["path"]).read_text(encoding="utf-8"))["assessment"]
            self.assertEqual((config.plugin, listed["version"], listed["lane"], frozen["market"]["lane"]), ("multi_day", config.strategy_version, "multi_day", "multi_day"), name)
            self.assertEqual(settings["holding_trading_days"], frozen["multi_day"]["maximum_holding_trading_days"], name)
            self.assertEqual(settings["holding_trading_days"], admission["maximum_holding_trading_days"], name)
            self.assertEqual(settings["minimum_trading_days_to_expiry"], parameters["minimum_trading_days_to_expiry"], name)
            self.assertEqual((config.protective_stop_points, config.product, config.maximum_contracts), (parameters["protective_stop_points"], frozen["market"]["product"], admission["maximum_contracts"]), name)
            self.assertLessEqual(admission["frozen_planned_loss_twd"], config.maximum_planned_loss_twd, name)
            # 每個策略最多 1 口、計畫損失最多 4,000：名單上寫的上限，bot 的設定不能比它寬。
            self.assertEqual((config.maximum_contracts, config.maximum_planned_loss_twd), (each["maximum_contracts"], each["maximum_planned_loss_twd"]), name)
            self.assertEqual((frozen["rules"]["direction"], frozen["multi_day"]["roll_allowed"], frozen["multi_day"]["regime_policy"]), ("Long only.", False, "ignore_after_entry"), name)
            # 舊 Paper 在每個交易日 08:47 判斷多日策略；持有天數滿了，在夜盤開盤出場。
            self.assertEqual((settings["entry_time"], settings["exit_time"]), ("08:47", sessions["night"].split("-")[0]), name)
            opens, closes = load_strategy(config, self.calendar).entry_window(date(2026, 11, 10))
            self.assertEqual((opens.isoformat(), closes.isoformat()), ("2026-11-10T08:47:00+08:00", "2026-11-10T08:49:00+08:00"), name)
            if listed["entry"] == "month_end_generator":
                # 月末產生器的方向、到期規則與天數在舊 Paper 是寫死的（portfolio_multi_day.go）。
                self.assertEqual((settings["entry_rule"], settings["side"], settings["expiry_rule"], settings["minimum_trading_days_to_expiry"]), ("month_end", "long", "window_after_holding", 3), name)
                self.assertEqual((parameters["entry_day"], parameters["exit_trading_day_of_next_month"]), ("last_trading_day_of_month", settings["holding_trading_days"] - 1), name)
                continue
            generator = listed["generator"]
            self.assertEqual((listed["entry"], settings["entry_rule"]), ("signal_runtime", "signal"), name)
            self.assertEqual((settings["expiry_rule"], settings.get("contract_check")), (generator["expiry_rule"], generator.get("contract_check")), name)
            self.assertEqual(settings["signal_config"], admission["paper_signal_config_reference"]["path"], name)
            signal_config = yaml.safe_load((ROOT / settings["signal_config"]).read_text(encoding="utf-8"))
            self.assertEqual((signal_config["engine_id"], signal_config["status"], signal_config["product"]), (frozen["engine_id"], "frozen", "TMF"), name)

    def test_the_frozen_rules_own_answers_are_the_configured_entries(self) -> None:
        import yaml

        from tools.backtest.lib import daily_event_multiday

        roster = {item["strategy_id"]: item for item in yaml.safe_load((ROOT / "rules" / "paper-roster.yaml").read_text(encoding="utf-8"))["strategies"]}
        as_of, previous = date(2026, 11, 10), date(2026, 11, 9)
        days = [previous - timedelta(days=offset) for offset in range(69, -1, -1)]

        def parameters(path: Path) -> dict:
            config = load_config(path)
            return yaml.safe_load((ROOT / "strategies" / "library" / config.strategy_id / f"{config.strategy_version}.yaml").read_text(encoding="utf-8"))["candidate"]["parameters"]

        def channel(last_close: float) -> dict:
            rows = [{"date": day.isoformat(), "high": 27000.0, "low": 26900.0, "close": 26950.0} for day in days]
            rows[-1]["close"] = last_close
            return daily_event_multiday.channel_breakout_signal(rows, parameters(T1_CONFIG), as_of, previous)

        def basis(last_basis: float) -> dict:
            rows = [{"date": day.isoformat(), "futures_contract": "202611", "index_close": 27000.0, "futures_price": 27000.0 + number % 7} for number, day in enumerate(days)]
            rows[-1]["futures_price"] = 27000.0 + last_basis
            return daily_event_multiday.basis_deviation_signal(rows, parameters(B1_CONFIG), as_of, previous)

        for path, long, flat in ((T1_CONFIG, channel(27000.5), channel(27000.0)), (B1_CONFIG, basis(-100.0), basis(100.0))):
            self.config = load_config(path)
            settings = self.config.plugin_settings
            # 凍結規則成立時回的方向與原因，就是設定檔寫的那一組；沒成立時回的是名單上的空手原因。
            self.assertEqual(settings["entry_signals"], {long["raw_signal"]: long["decision_reason"]}, path.name)
            self.assertEqual((flat["raw_signal"], flat["decision_reason"]), ("flat", roster[self.config.strategy_id]["generator"]["flat_reason"]), path.name)
            for answer, expected in ((long, "entered"), (flat, "flat")):
                with tempfile.TemporaryDirectory() as folder:
                    self.state = Path(folder)
                    body = {"status": "ok", "data": {"strategy_id": self.config.strategy_id, "strategy_version": self.config.strategy_version, "signal": answer}, "error": None}
                    engine = self.engine(lambda arguments, body=body: (0, json.dumps(body)))
                    result = self.tick(engine, "08:47")
                    self.assertEqual((result.action, result.reason), (expected, answer["decision_reason"]), path.name)
                    self.assertEqual(self.evidence(engine)["signal_date"], "2026-11-09", path.name)
                    engine.book.close()
        # 價差用的月份在答案裡，外掛拿它和當天的近月比。
        self.assertEqual(basis(-100.0)["basis_futures_contract"], "202611")

    def test_the_cli_runs_the_multi_day_bots(self) -> None:
        script = str(ROOT / "tools" / "bot" / "bin" / "bot.py")
        # 沒有行情服務的 socket：走到要報價的那一步就是讀不到，不會碰到真的行情。
        environment = {**os.environ, "AIQL_BOT_MARKET_SOCKET": str(self.state / "no-market.sock")}
        for path, now, expected in (
            (T1_CONFIG, "2026-11-13T08:47:05", ("flat", "expiry_too_close", ["judgment"])),
            (B1_CONFIG, "2026-11-11T08:47:05", ("flat", "expiry_too_close", ["judgment"])),
            (E1_CONFIG, "2026-11-27T08:47:05", ("flat", "not_last_trading_date_of_month", ["judgment"])),
            (E1_CONFIG, "2026-11-30T08:47:05", ("skipped", "quote_unavailable:market_service_unreachable", ["skip"])),
        ):
            command = [sys.executable, "-B", script, "tick", "--config", str(path), "--state-dir", str(self.state / path.stem), "--now", now, "--dry-run"]
            stdout = subprocess.run(command, capture_output=True, text=True, check=True, env=environment).stdout
            data = json.loads(stdout.strip().splitlines()[-1])["data"]
            self.assertEqual((data["name"], data["order_effect"], data["broker_order_created"]), (path.stem, "none", False))
            self.assertEqual((data["result"]["action"], data["result"]["reason"], [item["kind"] for item in data["would_record"]]), expected, (path.name, now))


class ChannelBreakoutWithTheRealSignalProgramTest(RealSignalProgramFixture):
    """T1 的外掛配上真的訊號程式與合成的 TX、TMF 日線。"""

    def setUp(self) -> None:
        super().setUp()
        self.config = load_config(T1_CONFIG)
        # 8/3 到 11/9 的每一個交易日，共 66 天；55 天的通道要 56 天以上。
        first = date(2026, 8, 3)
        self.days = [day.isoformat() for day in (first + timedelta(days=offset) for offset in range(99)) if self.calendar.is_trading_day(day)]
        self.assertEqual((len(self.days), self.days[-1]), (66, "2026-11-09"))

    def publish_closes(self, closes: list[float], days: list[str] | None = None) -> None:
        days = days or self.days
        self.publish("TX", daily_rows(days, closes))
        self.publish("TMF", daily_rows(days, closes))

    def judge(self, day: str = T1_DAY):
        with tempfile.TemporaryDirectory() as folder:
            self.state = Path(folder)
            engine = self.engine(self.program)
            result = BotFixture.tick(self, engine, "08:47", day)
            judgment = engine.book.events(kind="judgment")[0]["payload"]
            engine.book.close()
        return result, judgment

    def test_a_close_above_the_55_session_high_opens_a_long_the_next_trading_day(self) -> None:
        self.publish_closes([27000.0] * 65 + [27100.0])
        result, judgment = self.judge()
        self.assertEqual((result.action, result.reason), ("entered", "signal_long"))
        self.assertEqual((result.detail["side"], result.detail["contract"], result.detail["delivery_month"], result.detail["fill_price"]), ("long", "TMFK6", "202611", 27003.0))
        self.assertEqual(
            judgment["evidence"],
            {**T1_PLAN, "raw_signal": "long", "decision_reason": "signal_long", "signal_date": "2026-11-09", "signal_close": 27100.0, "entry_channel_high": 27000.0},
        )
        self.assertEqual(self.calls, [signal_arguments("tmf-channel-breakout-long", T1_SIGNAL_CONFIG, T1_DAY)])

    def test_the_real_reasons_for_a_flat_day_reach_the_book(self) -> None:
        # 收盤剛好等於前 55 天的最高價：不算突破。
        self.publish_closes([27000.0] * 66)
        result, judgment = self.judge()
        self.assertEqual((result.action, result.reason), ("flat", "no_breakout"))
        self.assertEqual((judgment["evidence"]["signal_close"], judgment["evidence"]["entry_channel_high"]), (27000.0, 27000.0))
        # 前一個交易日（11/9）的日線還沒到。
        self.publish_closes([27000.0] * 64 + [27100.0], self.days[:-1])
        self.assertEqual(self.judge()[0].reason, "previous_completed_session_missing")
        # 日線不到 56 天。
        self.publish_closes([27000.0] * 54 + [27100.0], self.days[-55:])
        self.assertEqual(self.judge()[0].reason, "lookback_history_insufficient")
        self.assertEqual(self.market.quotes, [])

    def test_missing_daily_data_is_a_named_flat_day(self) -> None:
        result, judgment = self.judge()
        self.assertEqual((result.action, result.reason), ("flat", "signal_failed:market_data_missing"))
        self.assertEqual(judgment["evidence"], T1_PLAN)


class BasisDeviationWithTheRealSignalProgramTest(RealSignalProgramFixture):
    """B1 的外掛配上真的訊號程式。

    訊號程式自己去讀 TX 分鐘線、加權指數收盤與 Paper 主機每天 14:00 的期現價差擷取檔，
    再整理成每天一筆的價差；這裡把「讀那三份資料」換成合成的價差序列，其餘都是真的：
    參數檢查、凍結設定的比對、行事曆、凍結規則本身與回答的格式。
    """

    PLAN = {"front_delivery_month": "202611", "trading_days_to_expiry": 6, "holding_trading_days": 3, "exit_session_date": "2026-11-12"}

    def setUp(self) -> None:
        super().setUp()
        self.config = load_config(B1_CONFIG)
        first = date(2026, 6, 1)
        self.days = [day.isoformat() for day in (first + timedelta(days=offset) for offset in range(162)) if self.calendar.is_trading_day(day)]
        self.assertEqual(self.days[-1], "2026-11-09")
        for product in ("TX", "TMF"):
            self.publish(product, daily_rows(self.days, [27000.0] * len(self.days)))

    def judge(self, last_basis: float, *, contract: str = "202611", days: list[str] | None = None):
        days = days or self.days
        inputs = [{"date": day, "futures_contract": contract, "index_close": 27000.0, "futures_price": 27000.0 + number % 7} for number, day in enumerate(days)]
        inputs[-1]["futures_price"] = 27000.0 + last_basis
        with mock.patch.object(self.backtest, "daily_event_signal_inputs", return_value=({"basis_inputs": inputs}, [])) as loader, tempfile.TemporaryDirectory() as folder:
            self.state = Path(folder)
            engine = self.engine(self.program)
            result = BotFixture.tick(self, engine, "08:47", T1_DAY)
            judgment = engine.book.events(kind="judgment")[0]["payload"]
            engine.book.close()
        return result, judgment, loader

    def test_a_future_far_below_its_usual_basis_opens_a_long_the_next_trading_day(self) -> None:
        result, judgment, loader = self.judge(-100.0)
        self.assertEqual((result.action, result.reason), ("entered", "signal_long"))
        self.assertEqual((result.detail["side"], result.detail["contract"], result.detail["delivery_month"], result.detail["fill_price"]), ("long", "TMFK6", "202611", 27003.0))
        evidence = judgment["evidence"]
        self.assertEqual({key: evidence[key] for key in self.PLAN}, self.PLAN)
        self.assertEqual(
            (evidence["raw_signal"], evidence["decision_reason"], evidence["signal_date"], evidence["basis_futures_contract"], evidence["basis_points"]),
            ("long", "signal_long", "2026-11-09", "202611", -100.0),
        )
        self.assertLess(evidence["basis_deviation_points"], -90.0)
        self.assertLessEqual(evidence["percentile_rank"], 0.1)
        self.assertEqual(self.calls, [signal_arguments("tmf-basis-deviation-long", B1_SIGNAL_CONFIG, T1_DAY)])
        # 訊號程式為這一筆要的資料：到前一個交易日為止的 TX 分鐘線（FinMind tick 那一份），缺的日子用主機擷取的期現價差補。
        asked = loader.call_args.kwargs
        self.assertEqual(
            (asked["family"], asked["product"], asked["end"], asked["minute_source"], asked["operational_basis_evidence"], asked["bounded"]),
            ("basis_deviation", "TMF", date(2026, 11, 9), "finmind-tick", True, False),
        )

    def test_the_real_reasons_for_a_flat_day_reach_the_book(self) -> None:
        # 價差比平常高：不是便宜的那一端。
        result, judgment, _ = self.judge(100.0)
        self.assertEqual((result.action, result.reason), ("flat", "deviation_not_extreme"))
        self.assertEqual((judgment["evidence"]["basis_points"], judgment["evidence"]["basis_futures_contract"]), (100.0, "202611"))
        # 價差是拿 12 月的期貨算的，當天要交易的近月是 11 月：訊號成立也不進場。
        result, judgment, _ = self.judge(-100.0, contract="202612")
        self.assertEqual((result.action, result.reason), ("flat", "basis_contract_mismatch"))
        self.assertEqual((judgment["evidence"]["raw_signal"], judgment["evidence"]["basis_futures_contract"], judgment["evidence"]["front_delivery_month"]), ("long", "202612", "202611"))
        # 前一個交易日（11/9）的價差還沒到。
        self.assertEqual(self.judge(-100.0, days=self.days[:-1])[0].reason, "previous_completed_session_missing")
        self.assertEqual(self.market.quotes, [])


SECTOR_CONFIG = ROOT / "strategies" / "bots" / "sector-relative-strength.yaml"
SECTOR_ID = "tmf-sector-relative-sideway-reversal-provisional"
SECTOR_SIGNAL_CONFIG = "workspace/research/cycles/research-20261027-sector-relative-0.1.2/baseline-0.1.2.yaml"
SECTOR_REASON = "sector_relative_extreme_with_prior_sideway_regime"
SECTOR_ARGUMENTS = [
    "signal", "--strategy", SECTOR_ID, "--version", "0.1.2", "--data", "TMF",
    "--config", SECTOR_SIGNAL_CONFIG, "--as-of", S3_DAY, "--allow-prospective-as-of",
]
REGIME_SPEC = "rules/market-regime/tmf-daily-3.0.0.yaml"
# 算市場狀態要問行情指令的兩件事，都只讀本機的 TX 日線。
REGIME_COMMANDS = [
    ["summary", "--product", "TX", "--session", "day"],
    ["indicators", "--product", "TX", "--indicators", "sma120,return60,volatility20,volatility20_p30_252,volatility20_p70_252"],
]
# 假訊號帶的那幾個數字，連同判斷一起記進帳本。
SECTOR_DETAIL = {"historical_regime_information_date": "2026-11-05", "relative_return": -0.05, "lower_threshold": -0.003, "upper_threshold": 0.003}
SECTOR_SIGNAL_EVIDENCE = {
    "raw_signal": "long", "decision_reason": SECTOR_REASON, "signal_date": "2026-11-06", "selected_contract": "202611", "front_delivery_month": "202611", **SECTOR_DETAIL,
}
QUIET_SIDEWAY = {"regime_direction": "Sideway", "regime_volatility": "Normal", "regime_confidence": 0.8, "regime_source_date": "2026-11-06"}
DATA_FILES = [{"type": "dataset", "path": "TX/daily.jsonl", "sha256": "a" * 64}]


def sector_signal(
    raw: object,
    reason: object = SECTOR_REASON,
    *,
    contract: object = "202611",
    day: str | None = None,
    session: object = "2026-11-06",
    prior_close: object = 27000.0,
    maximum: object = 0.1,
    **changes: object,
):
    """類股相對強弱這一型的假訊號程式：有方向時帶契約月份與開盤跳空條件，沒有 execution_binding，和真的訊號程式回的一樣。"""

    def run(arguments: list[str]) -> tuple[int, str]:
        run.calls.append(arguments)
        as_of = day or arguments[arguments.index("--as-of") + 1]
        answer = {"as_of": as_of, "raw_signal": raw, "effective_session": "day", "decision_reason": reason}
        if raw != "flat":
            answer.update(
                sector_signal_date=run.session,
                selected_contract=contract,
                opening_gap_guard={"execution_date": as_of, "contract": contract, "prior_close": prior_close, "maximum_directional_gap_return": maximum},
                protective_stop_distance_points=380,
                **SECTOR_DETAIL,
            )
        answer.update(changes)
        return 0, json.dumps({"status": "ok", "data": {"strategy_id": SECTOR_ID, "strategy_version": "0.1.2", "signal": answer}, "error": None})

    run.calls = []
    run.session = session
    return run


def regime_answers(
    *, day: str = "2026-11-06", close: float = 26940.0, sma: float = 27000.0, change: float = 0.0, volatility: float = 0.0716, low: float = 0.0612, high: float = 0.0891
) -> dict:
    """`market summary` 與 `market indicators` 對 TX 日線的兩份答案；預設是盤整、波動正常。"""
    return {
        "summary": {
            "tool": "market", "command": "summary", "status": "ok", "error": None, "evidence": [dict(item) for item in DATA_FILES],
            "data": {"product": "TX", "date": day, "requested_session": "day", "session_complete": True, "sessions": {"position": {"close": close}}},
        },
        "indicators": {
            "tool": "market", "command": "indicators", "status": "ok", "error": None, "evidence": [dict(item) for item in DATA_FILES],
            "data": {
                "product": "TX", "session": "day", "data_end": day, "latest_close": close,
                "indicators": {"sma120": sma, "return60": change, "volatility20": volatility, "volatility20_p30_252": low, "volatility20_p70_252": high},
            },
        },
    }


def market_program(answers: dict, codes: dict | None = None):
    """假的行情指令：照第一個參數（summary 或 indicators）回那一份答案。"""

    def run(arguments: list[str]) -> tuple[int, str]:
        run.calls.append(arguments)
        answer = answers[arguments[0]]
        return (codes or {}).get(arguments[0], 0), answer if isinstance(answer, str) else json.dumps(answer)

    run.calls = []
    return run


class SectorFixture(DailyOpenFixture):
    def setUp(self) -> None:
        super().setUp()
        self.config = load_config(SECTOR_CONFIG)
        self.market.open = 27010.0
        self.answers = regime_answers()
        self.regime = market_program(self.answers)

    def engine(self, runner, *, dry_run: bool = False) -> Engine:
        book = Book(self.state / "book.sqlite", dry_run=dry_run)
        self.addCleanup(book.close)
        strategy = load_strategy(self.config, self.calendar, signal_runner=runner, market_runner=self.regime)
        return Engine(self.config, book, self.market, strategy, self.calendar, self.state, clock=lambda: self.finished_at or self.now)

    def judge(self, runner, day: str = S3_DAY):
        """在一個全新的 bot 上跑 08:47 那一次判斷；回傳結果與當天的判斷紀錄（還沒定案就是 None）。"""
        with tempfile.TemporaryDirectory() as folder:
            self.state = Path(folder)
            engine = self.engine(runner)
            result = self.tick(engine, "08:47", day)
            judgments = engine.book.events(kind="judgment")
            engine.book.close()
        return result, judgments[0]["payload"] if judgments else None

    def rewritten(self, old: str, new: str):
        """把設定檔的一行換掉再載入。"""
        text = SECTOR_CONFIG.read_text(encoding="utf-8")
        self.assertEqual(text.count(old), 1, old)
        path = Path(self.tmp.name) / "rewritten.yaml"
        path.write_text(text.replace(old, new), encoding="utf-8")
        return load_config(path)


class SectorRelativeStrengthBotTest(SectorFixture):
    """類股相對強弱反轉：盤前的訊號，加上前一個交易日收盤的市場狀態與開盤跳空兩關；08:47 進場、13:43 出場。"""

    def test_a_long_signal_in_a_quiet_sideway_market_enters_at_0847_and_exits_at_1343(self) -> None:
        runner = sector_signal("long")
        engine = self.engine(runner)
        self.assertEqual(self.tick(engine, "08:46").action, "idle")
        self.assertEqual((runner.calls, self.regime.calls, self.market.quotes), ([], [], []))
        entered = self.tick(engine, "08:47")
        self.assertEqual((entered.action, entered.reason), ("entered", SECTOR_REASON))
        # 做多：用賣價 27001 再加 2 點；停損在進場價下方 380 點。
        self.assertEqual((entered.detail["side"], entered.detail["fill_price"], entered.detail["stop_price"]), ("long", 27003.0, 26623.0))
        self.assertEqual((entered.detail["contract"], entered.detail["delivery_month"], entered.detail["contracts"]), ("TMFK6", "202611", 1))
        # 訊號程式與兩個行情指令各問一次；報價問兩次，一次看當盤的開盤價，一次成交。這一型不用開盤區間。
        self.assertEqual((runner.calls, self.regime.calls), ([SECTOR_ARGUMENTS], REGIME_COMMANDS))
        self.assertEqual((self.market.windows, self.market.quotes), ([], [("TMF", "202611", 60)] * 2))
        judgment = engine.book.events(kind="judgment")[0]["payload"]
        self.assertEqual((judgment["entered"], judgment["signal"]), (True, "long"))
        # 開盤 27010 比前一個交易日收盤 27000 高 0.037%，離 10% 的上限很遠。
        self.assertEqual(
            judgment["evidence"],
            {**SECTOR_SIGNAL_EVIDENCE, **QUIET_SIDEWAY, "prior_close": 27000.0, "opening_price": 27010.0, "directional_gap_return": 0.00037, "maximum_directional_gap_return": 0.1},
        )
        self.market.last = 27100.0
        self.assertEqual(self.tick(engine, "13:42").action, "holding")
        exited = self.tick(engine, "13:43")
        self.assertEqual((exited.action, exited.reason, exited.detail["fill_price"], exited.detail["pnl_twd"]), ("exited", "strategy_exit", 27097.0, 860.0))
        self.assertEqual(self.tick(engine, "13:44").action, "idle")
        self.assertIsNone(engine.book.position())
        self.assertEqual((len(runner.calls), len(self.regime.calls)), (1, 2))

    def test_a_short_signal_sells_and_measures_the_gap_downward(self) -> None:
        self.market.open = 26990.0
        result, judgment = self.judge(sector_signal("short", relative_return=0.05))
        self.assertEqual((result.action, result.reason), ("entered", SECTOR_REASON))
        # 放空：用買價 26999 再讓 2 點，停損在進場價上方 380 點。
        self.assertEqual((result.detail["side"], result.detail["fill_price"], result.detail["stop_price"]), ("short", 26997.0, 27377.0))
        # 放空看的是往下跳空：26990 比 27000 低 0.037%。
        evidence = judgment["evidence"]
        self.assertEqual((judgment["signal"], evidence["raw_signal"], evidence["opening_price"], evidence["directional_gap_return"]), ("short", "short", 26990.0, 0.00037))

    def test_a_flat_day_records_the_signal_programs_own_reason_and_asks_nothing_else(self) -> None:
        for reason in (
            "sector_relative_not_extreme", "prior_tx_regime_not_applicable", "prior_tx_regime_missing", "sector_reference_not_ready", "sector_row_invalid",
            "tmf_contract_unsafe", "tmf_contract_evidence_missing", "tmf_signal_stale", "tmf_history_missing",
        ):
            result, judgment = self.judge(sector_signal("flat", reason))
            self.assertEqual((result.action, result.reason), ("flat", reason))
            self.assertEqual(judgment["evidence"], {"raw_signal": "flat", "decision_reason": reason, "signal_date": None, "selected_contract": None, "front_delivery_month": "202611"})
        self.assertEqual((self.regime.calls, self.market.quotes), ([], []))

    def test_the_signal_must_be_computed_from_the_previous_trading_day(self) -> None:
        # 11/6 的 TMF 日線沒到時，訊號程式會拿 11/5 的資料算出一樣格式的答案（它自己只擋隔超過 4 天的）。
        for session in ("2026-11-05", "2026-11-09", "2026-11-07", "20261106", "", None, 20261106):
            result, judgment = self.judge(sector_signal("long", session=session))
            self.assertEqual((result.action, result.reason), ("flat", "signal_not_from_previous_session"), session)
            self.assertEqual(judgment["evidence"], {**SECTOR_SIGNAL_EVIDENCE, "signal_date": session}, session)
        self.assertEqual((self.regime.calls, self.market.quotes), ([], []))
        # 3/2（一）的前一個交易日是 2/26（四），2/27 休市：用 2/26 的資料算的才進場。
        self.market.codes["202603"] = "TMFC6"
        self.answers.update(regime_answers(day="2026-02-26"))
        entered, _ = self.judge(sector_signal("long", contract="202603", session="2026-02-26"), "2026-03-02")
        self.assertEqual((entered.action, entered.detail["delivery_month"]), ("entered", "202603"))
        self.assertEqual(self.judge(sector_signal("long", contract="202603", session="2026-02-27"), "2026-03-02")[0].reason, "signal_not_from_previous_session")

    def test_a_previous_trading_day_that_the_calendar_cannot_name_is_a_flat_day(self) -> None:
        # 2026/1/2 的前一個交易日在 2025 年，沒有那一年的休市表。
        signal_program = sector_signal("long", contract="202601", session="2025-12-31")
        result, judgment = self.judge(signal_program, "2026-01-02")
        self.assertEqual((result.action, result.reason, judgment["evidence"]["signal_date"]), ("flat", "calendar_unknown", "2025-12-31"))
        # 沒有打開「訊號要是前一個交易日的」那一關時，市場狀態這一關自己也要知道前一個交易日是哪一天。
        self.config = self.rewritten("  previous_session_field: sector_signal_date\n", "")
        result, judgment = self.judge(signal_program, "2026-01-02")
        self.assertEqual((result.action, result.reason, judgment["evidence"]["signal_date"]), ("flat", "regime_unavailable:calendar_unknown", None))
        self.assertEqual((self.regime.calls, self.market.quotes), ([], []))

    def test_only_a_sideway_market_with_low_or_normal_volatility_may_enter(self) -> None:
        # (TX 前一個交易日的數字, 方向, 波動, 進場或不進場的原因)
        low = {"volatility": 0.05}
        high = {"volatility": 0.10}
        bull = {"close": 27500.0, "change": 0.06}
        bear = {"close": 26500.0, "change": -0.06}
        for numbers, direction, volatility, expected in (
            ({}, "Sideway", "Normal", "entered"),
            (low, "Sideway", "Low", "entered"),
            (high, "Sideway", "High", "market_regime_not_applicable"),
            (bull, "Bull", "Normal", "market_regime_not_applicable"),
            ({**bull, **low}, "Bull", "Low", "market_regime_not_applicable"),
            ({**bull, **high}, "Bull", "High", "market_regime_not_applicable"),
            (bear, "Bear", "Normal", "market_regime_not_applicable"),
            ({**bear, **low}, "Bear", "Low", "market_regime_not_applicable"),
            ({**bear, **high}, "Bear", "High", "market_regime_not_applicable"),
        ):
            for side in ("long", "short"):
                self.answers.update(regime_answers(**numbers))
                self.market.quotes.clear()
                result, judgment = self.judge(sector_signal(side))
                name = (direction, volatility, side)
                self.assertEqual(result.action if expected == "entered" else (result.action, result.reason), expected if expected == "entered" else ("flat", expected), name)
                evidence = judgment["evidence"]
                self.assertEqual(
                    {key: evidence[key] for key in QUIET_SIDEWAY},
                    {"regime_direction": direction, "regime_volatility": volatility, "regime_confidence": 0.8, "regime_source_date": "2026-11-06"},
                    name,
                )
                # 市場狀態不合就不必看開盤價，也不問報價。
                self.assertEqual(("opening_price" in evidence, len(self.market.quotes)), (True, 2) if expected == "entered" else (False, 0), name)

    def test_the_old_papers_own_regime_examples_give_the_same_answers(self) -> None:
        # internal/paperday/regime_shadow_test.go 的算例：9/23 開盤前，TX 9/22 收 106、均線 100、60 日報酬 6%、波動 0.20 落在 0.15 與 0.30 之間。
        numbers = {"day": "2026-09-22", "close": 106.0, "sma": 100.0, "change": 0.06, "volatility": 0.20, "low": 0.15, "high": 0.30}
        signal_program = sector_signal("long", contract="202610", session="2026-09-22")

        def judged(change=None, **override):
            self.answers.update(regime_answers(**{**numbers, **override}))
            if change:
                change(self.answers)
            return self.judge(signal_program, "2026-09-23")

        result, judgment = judged()
        self.assertEqual((result.action, result.reason), ("flat", "market_regime_not_applicable"))
        self.assertEqual(
            {key: judgment["evidence"][key] for key in QUIET_SIDEWAY},
            {"regime_direction": "Bull", "regime_volatility": "Normal", "regime_confidence": 0.8, "regime_source_date": "2026-09-22"},
        )
        # 少了指標、資料停在更早一天、波動是負的、兩個指令讀到的資料檔不一樣：舊 Paper 都算不出來。
        self.assertEqual(judged(lambda answers: answers["indicators"]["data"].update(indicators={"sma120": 100.0}))[0].reason, "regime_unavailable:evidence_incomplete")
        self.assertEqual(judged(day="2026-09-21")[0].reason, "regime_unavailable:source_date_invalid")
        self.assertEqual(judged(volatility=-0.20)[0].reason, "regime_unavailable:evidence_incomplete")
        self.assertEqual(judged(lambda answers: answers["indicators"]["evidence"][0].update(sha256="b" * 64))[0].reason, "regime_unavailable:evidence_mismatch")
        self.assertEqual(self.market.quotes, [])

    def test_a_market_state_that_cannot_be_computed_is_a_named_flat_day(self) -> None:
        def summary(**fields):
            return lambda answers: answers["summary"]["data"].update(fields)

        def measures(**fields):
            return lambda answers: answers["indicators"]["data"].update(fields)

        def indicator(**fields):
            return lambda answers: answers["indicators"]["data"]["indicators"].update(fields)

        def close(value):
            return lambda answers: answers["summary"]["data"].update(sessions={"position": {"close": value}})

        def without(name):
            return lambda answers: answers["indicators"]["data"]["indicators"].pop(name)

        cases = [
            # 最後一個收完的日盤不是前一個交易日、那一盤還沒收完，或兩份答案講的不是同一天。
            (summary(date="2026-11-05"), "source_date_invalid"),
            (summary(date="2026-11-09"), "source_date_invalid"),
            (summary(date=None), "source_date_invalid"),
            (summary(session_complete=False), "source_date_invalid"),
            (summary(session_complete="true"), "source_date_invalid"),
            (summary(session_complete=1), "source_date_invalid"),
            (lambda answers: answers["summary"]["data"].pop("session_complete"), "source_date_invalid"),
            (measures(data_end="2026-11-05"), "source_date_invalid"),
            (measures(data_end="2026-11-09"), "source_date_invalid"),
            (measures(data_end=None), "source_date_invalid"),
            # 數字缺了、不是正數，或彼此矛盾。
            *[(without(name), "evidence_incomplete") for name in REGIME_COMMANDS[1][-1].split(",")],
            (indicator(sma120=0), "evidence_incomplete"),
            (indicator(sma120=-27000.0), "evidence_incomplete"),
            (indicator(sma120="27000"), "evidence_incomplete"),
            (indicator(return60=None), "evidence_incomplete"),
            (indicator(return60=True), "evidence_incomplete"),
            (indicator(return60=float("nan")), "evidence_incomplete"),
            (indicator(return60=float("inf")), "evidence_incomplete"),
            (indicator(volatility20=0), "evidence_incomplete"),
            (indicator(volatility20_p30_252=0), "evidence_incomplete"),
            (indicator(volatility20_p70_252=0), "evidence_incomplete"),
            (indicator(volatility20_p30_252=0.09, volatility20_p70_252=0.08), "evidence_incomplete"),
            (measures(indicators=[]), "evidence_incomplete"),
            (close(0), "evidence_incomplete"),
            (close(None), "evidence_incomplete"),
            (close("26940"), "evidence_incomplete"),
            (close(True), "evidence_incomplete"),
            (summary(sessions=[]), "evidence_incomplete"),
            (summary(sessions={"after_market": {"close": 26940.0}}), "evidence_incomplete"),
            (measures(latest_close=26941.0), "evidence_incomplete"),
            (measures(latest_close=0), "evidence_incomplete"),
            (measures(latest_close=None), "evidence_incomplete"),
            (summary(product="TMF"), "evidence_incomplete"),
            (summary(requested_session="night"), "evidence_incomplete"),
            (measures(product="TMF"), "evidence_incomplete"),
            (measures(session="night"), "evidence_incomplete"),
            # 兩個指令讀到的資料檔不一樣。
            (lambda answers: answers["indicators"]["evidence"][0].update(sha256="b" * 64), "evidence_mismatch"),
            (lambda answers: answers["indicators"]["evidence"].append({"type": "manifest"}), "evidence_mismatch"),
            (lambda answers: answers["summary"].pop("evidence"), "evidence_mismatch"),
        ]
        for number, (change, expected) in enumerate(cases):
            self.answers.update(regime_answers())
            change(self.answers)
            result, judgment = self.judge(sector_signal("long"))
            self.assertEqual((result.action, result.reason), ("flat", "regime_unavailable:" + expected), number)
            # 算不出來就沒有市場狀態可記；訊號那一段照記。當天就此定案，不問報價。
            self.assertEqual(judgment["evidence"], SECTOR_SIGNAL_EVIDENCE, number)
        self.assertEqual(self.market.quotes, [])
        # 60 日報酬是零或負的、兩個百分位相等，都是正常的數字。
        self.answers.update(regime_answers(change=-0.01, low=0.07, high=0.07, volatility=0.0716))
        self.assertEqual(self.judge(sector_signal("long"))[1]["evidence"]["regime_volatility"], "High")

    def test_a_market_command_that_fails_is_a_named_flat_day(self) -> None:
        good = regime_answers()
        broken = [
            ({**good["summary"], "status": "error", "error": {"code": "market_data_missing"}}, 0),
            (good["summary"], 4),
            ({**good["summary"], "tool": "backtest"}, 0),
            ({**good["summary"], "command": "indicators"}, 0),
            ({**good["summary"], "data": []}, 0),
            ({**good["summary"], "data": None}, 0),
            ([good["summary"]], 0),
            ("not json", 0),
            ("", 124),
        ]
        for number, (answer, code) in enumerate(broken):
            # summary 答不出來就不再問 indicators。
            self.regime = market_program({"summary": answer, "indicators": good["indicators"]}, {"summary": code})
            result, judgment = self.judge(sector_signal("long"))
            self.assertEqual((result.action, result.reason, self.regime.calls), ("flat", "regime_unavailable:summary_failed", REGIME_COMMANDS[:1]), number)
            self.assertEqual(judgment["evidence"], SECTOR_SIGNAL_EVIDENCE, number)
            if isinstance(answer, dict):
                answer = {**answer, "command": "summary" if answer["command"] == "indicators" else "indicators"}
                if isinstance(answer["data"], dict):
                    answer["data"] = good["indicators"]["data"]
            self.regime = market_program({"summary": good["summary"], "indicators": answer}, {"indicators": code})
            result, _ = self.judge(sector_signal("long"))
            self.assertEqual((result.action, result.reason, self.regime.calls), ("flat", "regime_unavailable:indicators_failed", REGIME_COMMANDS), number)
        self.assertEqual(self.market.quotes, [])
        # 行情指令的答案和訊號程式的一樣，取 stdout 最後一行 JSON。
        noisy = {name: "a warning line\n" + json.dumps({"status": "error"}) + "\n" + json.dumps(answer) + "\n\n" for name, answer in good.items()}
        self.regime = market_program(noisy)
        self.assertEqual(self.judge(sector_signal("long"))[0].action, "entered")

    def test_after_a_holiday_longer_than_four_days_there_is_no_market_state(self) -> None:
        # 10/27（二）的前一個交易日是 10/22（四），隔 5 天；規格只認 4 天以內的，舊 Paper 也一樣。
        self.answers.update(regime_answers(day="2026-10-22"))
        result, judgment = self.judge(sector_signal("long", session="2026-10-22"), "2026-10-27")
        self.assertEqual((result.action, result.reason, judgment["evidence"]["signal_date"]), ("flat", "regime_unavailable:source_date_invalid", "2026-10-22"))
        # 隔 4 天的還可以：10/12（一）的前一個交易日是 10/8（四）。
        self.answers.update(regime_answers(day="2026-10-08"))
        self.market.codes["202610"] = "TMFJ6"
        self.assertEqual(self.judge(sector_signal("long", contract="202610", session="2026-10-08"), "2026-10-12")[0].action, "entered")
        # 2026 年前一個交易日隔超過 4 天的交易日有四個（年初第一個交易日要前一年的休市表，不算在內）。
        trading = [day for day in (date(2026, 1, 1) + timedelta(days=offset) for offset in range(365)) if self.calendar.is_trading_day(day)]
        self.assertEqual(
            [day.isoformat() for day in trading[1:] if (day - self.calendar.previous_trading_day(day)).days > 4],
            ["2026-02-23", "2026-04-07", "2026-09-29", "2026-10-27"],
        )

    def test_an_opening_gap_beyond_the_limit_in_the_entry_direction_is_a_flat_day(self) -> None:
        # 前一個交易日收盤 27000、上限 10%：做多只擋往上跳空超過 10%，放空只擋往下的。
        for side, opening, gap, expected in (
            ("long", 29699.0, 0.099963, "entered"),
            ("long", 29701.0, 0.100037, "opening_gap_exceeded"),
            ("long", 24000.0, -0.111111, "entered"),
            ("short", 24301.0, 0.099963, "entered"),
            ("short", 24299.0, 0.100037, "opening_gap_exceeded"),
            ("short", 30000.0, -0.111111, "entered"),
        ):
            self.market.open = opening
            self.market.quotes.clear()
            result, judgment = self.judge(sector_signal(side))
            self.assertEqual(result.action if expected == "entered" else (result.action, result.reason), expected if expected == "entered" else ("flat", expected), (side, opening))
            evidence = judgment["evidence"]
            self.assertEqual(
                (evidence["prior_close"], evidence["opening_price"], evidence["directional_gap_return"], evidence["maximum_directional_gap_return"]),
                (27000.0, opening, gap, 0.1),
                (side, opening),
            )
            # 跳空太大的那一筆只問了一次報價，沒有成交。
            self.assertEqual(len(self.market.quotes), 2 if expected == "entered" else 1, (side, opening))
            self.assertEqual({key: evidence[key] for key in QUIET_SIDEWAY}, QUIET_SIDEWAY)
        # 剛好等於上限不算超過（用二進位算得準的數字：20000 的 25% 是 5000）。
        for side, opening, expected in (("long", 25000.0, "entered"), ("long", 25000.5, "flat"), ("short", 15000.0, "entered"), ("short", 14999.5, "flat")):
            self.market.open = opening
            result, judgment = self.judge(sector_signal(side, prior_close=20000.0, maximum=0.25))
            self.assertEqual(result.action, expected, (side, opening))
            self.assertEqual(judgment["evidence"]["maximum_directional_gap_return"], 0.25)
        # 上限是 0：開盤順著進場方向高出一點點就不進場，平盤或逆向可以。
        for opening, expected in ((27000.0, "entered"), (26999.0, "entered"), (27000.5, "flat")):
            self.market.open = opening
            self.assertEqual(self.judge(sector_signal("long", maximum=0))[0].action, expected, opening)

    def test_an_opening_price_that_is_missing_at_0847_is_asked_again_at_0848_then_given_up(self) -> None:
        runner = sector_signal("long")
        engine = self.engine(runner)
        self.market.open = None
        first = self.tick(engine, "08:47")
        self.assertEqual((first.action, first.reason), ("skipped", "opening_price_unavailable"))
        self.assertEqual((engine.book.events(kind="judgment"), len(self.market.quotes)), ([], 1))
        self.market.open = 27010.0
        self.assertEqual(self.tick(engine, "08:48").action, "entered")
        # 下一分鐘整個重問一次：訊號、市場狀態、報價。
        self.assertEqual((len(runner.calls), len(self.regime.calls), len(self.market.quotes)), (2, 4, 3))
        # 兩分鐘都拿不到開盤價，或都讀不到報價：當天空手，記下的原因是行情，不是訊號。
        for change, reason in ((lambda: setattr(self.market, "open", None), "opening_price_unavailable"), (lambda: setattr(self.market, "fail", "market_login_backoff"), "quote_unavailable:market_login_backoff")):
            with tempfile.TemporaryDirectory() as folder:
                self.state = Path(folder)
                other = self.engine(runner)
                change()
                self.market.quotes.clear()
                for clock in ("08:47", "08:48"):
                    skipped = self.tick(other, clock)
                    self.assertEqual((skipped.action, skipped.reason), ("skipped", reason))
                # 外掛自己問報價讀不到時，引擎不會再問一次。
                self.assertEqual(len(self.market.quotes), 2)
                closed = self.tick(other, "08:49")
                self.assertEqual((closed.action, closed.reason), ("flat", reason))
                self.assertIsNone(other.book.position())
                other.book.close()

    def test_a_signal_without_a_usable_gap_condition_never_enters(self) -> None:
        guard = {"execution_date": S3_DAY, "contract": "202611", "prior_close": 27000.0, "maximum_directional_gap_return": 0.1}
        binding = {"execution_date": S3_DAY, "contract": "202611"}
        cases = [
            sector_signal("long", opening_gap_guard=None),
            # S3 那一型的答案（只有 execution_binding）在這個 bot 不夠：凍結規則要看開盤跳空。
            sector_signal("long", opening_gap_guard=None, execution_binding=binding),
            sector_signal("long", opening_gap_guard=[guard]),
            sector_signal("long", opening_gap_guard="27000"),
            sector_signal("long", opening_gap_guard={**guard, "execution_date": "2026-11-06"}),
            sector_signal("long", opening_gap_guard={**guard, "contract": "202612"}),
            sector_signal("long", opening_gap_guard={key: value for key, value in guard.items() if key != "contract"}),
            sector_signal("long", opening_gap_guard={key: value for key, value in guard.items() if key != "prior_close"}),
            sector_signal("long", opening_gap_guard={key: value for key, value in guard.items() if key != "maximum_directional_gap_return"}),
            *[sector_signal("long", prior_close=value) for value in (0, -27000.0, "27000", True, None, float("nan"), float("inf"))],
            *[sector_signal("long", maximum=value) for value in (-0.1, 1, 1.5, "0.1", True, None, float("nan"), float("inf"))],
            # 綁定寫了兩處，有一處不是當天這個契約。
            sector_signal("long", execution_binding={**binding, "execution_date": "2026-11-06"}),
            sector_signal("long", execution_binding={**binding, "contract": "202612"}),
            sector_signal("long", execution_binding={**binding, "extra": 1}),
            sector_signal("long", execution_binding=[]),
            sector_signal("long", selected_contract=None),
            sector_signal("long", selected_contract="202612"),
            sector_signal("long", contract="TMF202611"),
            sector_signal("long", contract=202611),
            # 不是設定檔寫明的那一組方向與原因，或答案是別的策略、別天的。
            sector_signal("long", "three_lower_tx_closes"),
            sector_signal("sideways"),
            sector_signal("long", None),
            sector_signal("long", day="2026-11-06"),
            sector_signal("flat", "sector_relative_not_extreme", day="2026-11-06"),
        ]
        for number, runner in enumerate(cases):
            result, judgment = self.judge(runner)
            self.assertEqual((result.action, result.reason), ("flat", "signal_invalid"), number)
        self.assertEqual((self.regime.calls, self.market.quotes), ([], []))
        # 兩處都寫而且都對的可以進場；上限寫整數 0 也是合格的數字。
        self.assertEqual(self.judge(sector_signal("long", execution_binding=binding))[0].action, "entered")
        self.market.open = 27000.0
        self.assertEqual(self.judge(sector_signal("long", maximum=0, prior_close=27000))[0].action, "entered")

    def test_a_signal_for_a_month_that_is_not_the_front_month_never_enters(self) -> None:
        # 11/17 的近月還是 11 月，訊號程式選了 12 月；結算日 11/18 起近月是 12 月。
        self.answers.update(regime_answers(day="2026-11-16"))
        result, judgment = self.judge(sector_signal("long", contract="202612", session="2026-11-16"), "2026-11-17")
        self.assertEqual((result.action, result.reason), ("flat", "signal_contract_not_front_month"))
        self.assertEqual((judgment["evidence"]["selected_contract"], judgment["evidence"]["front_delivery_month"]), ("202612", "202611"))
        self.assertEqual((self.regime.calls, self.market.quotes), ([], []))
        self.answers.update(regime_answers(day="2026-11-17"))
        self.assertEqual(self.judge(sector_signal("long", contract="202611", session="2026-11-17"), "2026-11-18")[0].reason, "signal_contract_not_front_month")
        entered, _ = self.judge(sector_signal("long", contract="202612", session="2026-11-17"), "2026-11-18")
        self.assertEqual((entered.action, entered.detail["contract"], entered.detail["delivery_month"]), ("entered", "TMFL6", "202612"))
        self.assertEqual(self.market.quotes, [("TMF", "202612", 60)] * 2)

    def test_a_judgment_that_finishes_after_the_window_does_not_open(self) -> None:
        # 訊號、市場狀態與報價加起來拖過 08:49：當天空手，判斷照記。
        engine = self.engine(sector_signal("long"))
        self.finished_at = datetime.fromisoformat(f"{S3_DAY}T08:49:00").replace(tzinfo=TAIPEI)
        result = self.tick(engine, "08:48")
        self.assertEqual((result.action, result.reason), ("flat", "outside_entry_minute"))
        judgment = engine.book.events(kind="judgment")[0]["payload"]
        self.assertEqual((judgment["entered"], judgment["signal"], judgment["evidence"]["regime_direction"], judgment["evidence"]["opening_price"]), (False, "long", "Sideway", 27010.0))
        self.assertIsNone(engine.book.position())

    def test_the_stop_and_a_missed_exit_work_like_any_intraday_bot(self) -> None:
        runner = sector_signal("short")
        engine = self.engine(runner)
        self.assertEqual(self.tick(engine, "08:47").detail["stop_price"], 27377.0)
        self.market.last, self.market.high = 27400.0, 27400.0
        stopped = self.tick(engine, "09:30")
        self.assertEqual((stopped.reason, stopped.detail["fill_price"]), ("protective_stop", 27403.0))
        # 當天已經判斷過，停損後不再進場。
        self.assertEqual(self.tick(engine, "09:31").action, "idle")
        # 隔天還有部位只會是 bot 沒醒著：醒來第一件事是出場。
        self.market.last, self.market.high = 27000.0, 27050.0
        self.answers.update(regime_answers(day="2026-11-09"))
        runner.session = "2026-11-09"
        self.assertEqual(self.tick(engine, "08:47", "2026-11-10").action, "entered")
        late = self.tick(engine, "08:46", "2026-11-11")
        self.assertEqual((late.action, late.reason, late.detail["entry_trading_date"]), ("exited", "late_exit", "2026-11-10"))


class RegimeGateTest(SectorFixture):
    """市場狀態這一關自己的算法，以及 bot 啟動時對規格與凍結策略版本的檢查。"""

    def setUp(self) -> None:
        super().setUp()
        from tools.bot.lib.strategies import regime as regime_module

        self.regime_module = regime_module

    def gate(self, root: Path = ROOT, *, config=None):
        with mock.patch.object(self.regime_module, "ROOT", root):
            return self.regime_module.RegimeGate(config or self.config, self.calendar, REGIME_SPEC, self.regime)

    def refused(self, root: Path = ROOT, *, config=None, path: object = REGIME_SPEC) -> None:
        with mock.patch.object(self.regime_module, "ROOT", root), self.assertRaises(ConfigError) as caught:
            self.regime_module.RegimeGate(config or self.config, self.calendar, path, self.regime)
        self.assertEqual(caught.exception.code, "bot_config_invalid")

    def tree(self, name: str, *, spec: str | None = None, candidate: dict | None = None, frozen: str | None = None) -> Path:
        """一棵只有 Regime 規格與凍結策略版本的 repo；沒給的那一份照抄真的。"""
        import yaml

        root = Path(self.tmp.name) / name
        library = root / "strategies" / "library" / SECTOR_ID
        library.mkdir(parents=True)
        (root / REGIME_SPEC).parent.mkdir(parents=True)
        (root / REGIME_SPEC).write_text(spec if spec is not None else (ROOT / REGIME_SPEC).read_text(encoding="utf-8"), encoding="utf-8")
        if candidate is not None:
            frozen = yaml.safe_dump({"candidate": candidate})
        (library / "0.1.2.yaml").write_text(frozen if frozen is not None else (ROOT / "strategies" / "library" / SECTOR_ID / "0.1.2.yaml").read_text(encoding="utf-8"), encoding="utf-8")
        return root

    def observed(self, **numbers):
        self.answers.update(regime_answers(**numbers))
        regime, reason = self.gate().observe(date(2026, 11, 9))
        self.assertEqual(reason, "")
        return regime.direction, regime.volatility

    def test_direction_and_volatility_follow_the_fixed_thresholds(self) -> None:
        # 方向：收盤高於 120 日均線且 60 日報酬不低於 5% 是 Bull；低於均線且報酬不高於 -5% 是 Bear；其餘 Sideway。
        for close, change, expected in (
            (27000.5, 0.05, "Bull"), (27000.5, 0.0499, "Sideway"), (27000.0, 0.30, "Sideway"), (26999.5, 0.30, "Sideway"),
            (26999.5, -0.05, "Bear"), (26999.5, -0.0499, "Sideway"), (27000.0, -0.30, "Sideway"), (27000.5, -0.30, "Sideway"),
            (27000.5, 0.0, "Sideway"), (26999.5, 0.0, "Sideway"),
        ):
            self.assertEqual(self.observed(close=close, change=change)[0], expected, (close, change))
        # 波動：20 日波動不高於 30 百分位是 Low，不低於 70 百分位是 High，其餘 Normal。
        for volatility, expected in ((0.0612, "Low"), (0.0613, "Normal"), (0.05, "Low"), (0.0891, "High"), (0.0890, "Normal"), (0.2, "High")):
            self.assertEqual(self.observed(volatility=volatility)[1], expected, volatility)
        # 兩個百分位相等而波動剛好等於它：先看 Low。
        self.assertEqual(self.observed(volatility=0.07, low=0.07, high=0.07)[1], "Low")
        self.answers.update(regime_answers())
        regime, reason = self.gate().observe(date(2026, 11, 9))
        self.assertEqual((regime, reason), (self.regime_module.Regime("Sideway", "Normal", 0.8, "2026-11-06"), ""))
        self.assertEqual(regime.evidence(), QUIET_SIDEWAY)
        self.assertEqual(self.regime.calls[-2:], REGIME_COMMANDS)

    def test_the_gate_agrees_with_strategy_evaluate_on_every_state(self) -> None:
        import yaml

        from tools.strategy.bin import strategy as strategy_tool

        real = yaml.safe_load((ROOT / "strategies" / "library" / SECTOR_ID / "0.1.2.yaml").read_text(encoding="utf-8"))["candidate"]
        eligibilities = [
            real["regime_eligibility"],
            {"applicable": [{"direction": "Bull", "volatility": ["Normal", "High"], "allowed_positions": ["long"]}], "minimum_live_market_agent_confidence": 0.7},
            # 同一個方向寫了兩項：先符合的那一項說了算。
            {"applicable": [{"direction": "Sideway", "allowed_positions": ["long"]}, {"direction": "Sideway", "allowed_positions": ["short"]}], "minimum_live_market_agent_confidence": 0.8},
            {
                "applicable": [{"direction": "Sideway", "volatility": ["Low"], "allowed_positions": ["short"]}, {"direction": "Sideway"}, {"direction": "Bear", "volatility": ["High"]}],
                "minimum_live_market_agent_confidence": 0.6,
            },
            {"applicable": [{"direction": "Bull"}, {"direction": "Bear"}, {"direction": "Sideway"}], "minimum_live_market_agent_confidence": 0.81},
            # 沒寫最低信心就是 1：程式算的信心是 0.8，一律不進場。
            {"applicable": [{"direction": "Bull"}, {"direction": "Bear"}, {"direction": "Sideway"}]},
        ]
        answers: dict = {}
        for number, eligibility in enumerate(eligibilities):
            candidate = {**real, "regime_eligibility": eligibility}
            gate = self.gate(self.tree(f"eligibility-{number}", candidate=candidate))
            for direction in ("Bull", "Bear", "Sideway"):
                for volatility in ("Low", "Normal", "High"):
                    for side in ("long", "short"):
                        allowed, reason = strategy_tool.regime_allows_signal(candidate, {"direction": direction, "volatility": volatility, "confidence": 0.8}, side)
                        refusal = gate.refusal(self.regime_module.Regime(direction, volatility, 0.8, "2026-11-06"), side)
                        self.assertEqual(refusal, None if allowed else reason, (number, direction, volatility, side))
                        answers[(number, direction, volatility, side)] = refusal
        self.assertEqual(len(answers), 6 * 18)
        # 凍結的類股相對強弱 0.1.2：只有 Sideway 配 Low 或 Normal 可以，多空都行。
        self.assertEqual([key[1:] for key, refusal in answers.items() if key[0] == 0 and refusal is None], [("Sideway", "Low", "long"), ("Sideway", "Low", "short"), ("Sideway", "Normal", "long"), ("Sideway", "Normal", "short")])
        self.assertEqual({refusal for key, refusal in answers.items() if key[0] == 0 and refusal is not None}, {"market_regime_not_applicable"})
        # 其他寫法：方向不對、先符合的那一項、沒寫波動、信心不夠。
        self.assertEqual((answers[(1, "Bull", "Normal", "long")], answers[(1, "Bull", "Normal", "short")], answers[(1, "Bull", "Low", "long")]), (None, "position_not_allowed_in_market_regime", "market_regime_not_applicable"))
        self.assertEqual((answers[(2, "Sideway", "High", "long")], answers[(2, "Sideway", "High", "short")]), (None, "position_not_allowed_in_market_regime"))
        self.assertEqual((answers[(3, "Sideway", "Low", "long")], answers[(3, "Sideway", "Normal", "long")], answers[(3, "Bear", "High", "short")]), ("position_not_allowed_in_market_regime", None, None))
        self.assertEqual({refusal for key, refusal in answers.items() if key[0] in (4, 5)}, {"market_regime_confidence_below_minimum"})

    def test_the_regime_spec_is_checked_when_the_bot_starts(self) -> None:
        spec = (ROOT / REGIME_SPEC).read_text(encoding="utf-8")
        indicators = "required_indicators: [sma120, return60, volatility20, volatility20_p30_252, volatility20_p70_252]"
        gap, confidence = "maximum_source_calendar_gap_days: 4", "complete_evidence_confidence: 0.80"
        for number, (old, new) in enumerate([
            # 不是由 Runtime 照固定門檻算的規格，或不是拿 TX 日盤算的。
            ("evaluator: deterministic_runtime\n", "evaluator: market_agent\n"),
            ("evaluator: deterministic_runtime\n", ""),
            ("state_source_product: TX", "state_source_product: TMF"),
            ("  session: day\n", "  session: night\n"),
            # 要的指標不是程式裡寫的那五個。
            (indicators, "required_indicators: [sma120, return60, volatility20, volatility20_p30_252]"),
            (indicators, "required_indicators: [return60, sma120, volatility20, volatility20_p30_252, volatility20_p70_252]"),
            (indicators, "required_indicators: [sma60, return60, volatility20, volatility20_p30_252, volatility20_p70_252]"),
            (indicators, "required_indicators: sma120"),
            ("minimum_return: 0.05", "minimum_return: 0"),
            ("minimum_return: 0.05", "minimum_return: -0.05"),
            ("minimum_return: 0.05", "minimum_return: '0.05'"),
            ("minimum_return: 0.05", "minimum_return: true"),
            ("minimum_return: 0.05", "minimum_return: .inf"),
            ("minimum_return: 0.05, ", ""),
            ("maximum_return: -0.05", "maximum_return: 0"),
            ("maximum_return: -0.05", "maximum_return: 0.05"),
            ("maximum_return: -0.05, ", ""),
            (gap, "maximum_source_calendar_gap_days: 0"),
            (gap, "maximum_source_calendar_gap_days: true"),
            (gap, "maximum_source_calendar_gap_days: 4.5"),
            (gap, "maximum_source_calendar_gap_days: '4'"),
            (gap, "maximum_source_calendar_gap: 4"),
            (confidence, "complete_evidence_confidence: 0"),
            (confidence, "complete_evidence_confidence: 1.01"),
            (confidence, "complete_evidence_confidence: high"),
            (confidence, "complete_evidence: 0.80"),
        ]):
            self.assertEqual(spec.count(old), 1, old)
            self.refused(self.tree(f"spec-{number}", spec=spec.replace(old, new)))
        self.refused(self.tree("spec-list", spec="- not a mapping\n"))
        self.refused(self.tree("spec-broken", spec="market: [unclosed\n"))
        self.refused(self.tree("spec-flat", spec="market: TX\nintegrity: 4\nactive_selection: deterministic_runtime\ndimensions: []\n"))
        # 只認 rules/market-regime/ 下的規格檔。
        for path in (
            3, "", ["rules/market-regime/tmf-daily-3.0.0.yaml"], "rules/paper-roster.yaml", "rules/market-regime/../paper-roster.yaml", "/etc/hostname",
            "rules/market-regime/TMF-daily-3.0.0.yaml", "rules/market-regime/tmf-daily-3.0.0.yml", "rules/market-regime/sub/tmf-daily-3.0.0.yaml",
            "rules/market-regime/missing-9.9.9.yaml",
            # 內容是同一份合格的規格，只是路徑的寫法不是 rules/market-regime/<檔名>：一樣不收。
            str(ROOT / REGIME_SPEC), "rules/market-regime/../market-regime/tmf-daily-3.0.0.yaml", "./" + REGIME_SPEC, REGIME_SPEC + "\n",
        ):
            self.refused(path=path)
        # rules/market-regime/ 底下有個名字像規格檔的資料夾、裡面放了合格的規格：路徑多一層，一樣不收。
        nested = self.tree("spec-nested")
        (nested / "rules" / "market-regime" / "folder.yaml").mkdir()
        (nested / "rules" / "market-regime" / "folder.yaml" / "tmf-daily-3.0.0.yaml").write_text(spec, encoding="utf-8")
        self.refused(nested, path="rules/market-regime/folder.yaml/tmf-daily-3.0.0.yaml")
        self.assertEqual(self.gate(nested).maximum_gap_days, 4)
        # 另外兩份舊規格是給 Market Agent 判斷用的，不是程式照固定門檻算的那一份。
        for path in ("rules/market-regime/tmf-daily-1.0.0.yaml", "rules/market-regime/tx-daily-1.0.0.yaml"):
            self.assertTrue((ROOT / path).is_file())
            self.refused(path=path)
        # 設定檔的三個開關各自的格式。
        for old, new in [
            ("  previous_session_field: sector_signal_date\n", "  previous_session_field: 3\n"),
            ("  previous_session_field: sector_signal_date\n", "  previous_session_field: Sector Date\n"),
            ("  previous_session_field: sector_signal_date\n", '  previous_session_field: ""\n'),
            ("  opening_gap_guard: true\n", '  opening_gap_guard: "true"\n'),
            ("  opening_gap_guard: true\n", "  opening_gap_guard: 1\n"),
            ("  opening_gap_guard: true\n", "  opening_gap_guard:\n"),
            ("  regime_gate: rules/market-regime/tmf-daily-3.0.0.yaml\n", "  regime_gate: 3\n"),
            ("  regime_gate: rules/market-regime/tmf-daily-3.0.0.yaml\n", "  regime_gate: rules/market-regime/tmf-daily-1.0.0.yaml\n"),
            ("  regime_gate: rules/market-regime/tmf-daily-3.0.0.yaml\n", "  regime_gate: true\n"),
        ]:
            with self.assertRaises(ConfigError, msg=new) as caught:
                load_strategy(self.rewritten(old, new), self.calendar)
            self.assertEqual(caught.exception.code, "bot_config_invalid", new)

    def test_the_frozen_strategy_version_is_checked_when_the_bot_starts(self) -> None:
        import yaml

        real = yaml.safe_load((ROOT / "strategies" / "library" / SECTOR_ID / "0.1.2.yaml").read_text(encoding="utf-8"))["candidate"]
        eligibility = real["regime_eligibility"]
        item = eligibility["applicable"][0]

        def applicable(*items):
            return {**real, "regime_eligibility": {**eligibility, "applicable": list(items)}}

        def minimum(value):
            return {**real, "regime_eligibility": {**eligibility, "minimum_live_market_agent_confidence": value}}

        for number, candidate in enumerate([
            # 檔案裡寫的不是這個策略、這個版本。
            {**real, "strategy_id": "tmf-three-down-days-long"},
            {**real, "version": "0.1.1"},
            # 沒有適用條件，或格式不符。
            {key: value for key, value in real.items() if key != "regime_eligibility"},
            {**real, "regime_eligibility": []},
            {**real, "regime_eligibility": {**eligibility, "applicable": []}},
            {**real, "regime_eligibility": {**eligibility, "applicable": {"direction": "Sideway"}}},
            {**real, "regime_eligibility": {key: value for key, value in eligibility.items() if key != "applicable"}},
            applicable("Sideway"),
            applicable({**item, "direction": "Sideways"}),
            applicable({**item, "direction": "uncertain"}),
            applicable({key: value for key, value in item.items() if key != "direction"}),
            applicable({**item, "volatility": []}),
            applicable({**item, "volatility": "Low"}),
            applicable({**item, "volatility": ["Low", "Calm"]}),
            applicable({**item, "volatility": {"Low": True}}),
            applicable({**item, "allowed_positions": []}),
            applicable({**item, "allowed_positions": ["long", "flat"]}),
            applicable({**item, "allowed_positions": {"long": True}}),
            applicable(item, {**item, "allowed_positions": "long"}),
            minimum("high"),
            minimum(True),
            minimum(None),
            minimum(float("nan")),
        ]):
            self.refused(self.tree(f"frozen-{number}", candidate=candidate))
        self.refused(self.tree("frozen-list", frozen="- candidate\n"))
        self.refused(self.tree("frozen-no-candidate", frozen="registration: {}\n"))
        self.refused(self.tree("frozen-broken", frozen="candidate: [unclosed\n"))
        # 沒有這個策略版本的檔。
        missing = self.tree("frozen-missing")
        (missing / "strategies" / "library" / SECTOR_ID / "0.1.2.yaml").unlink()
        self.refused(missing)
        # 策略代號與版本不能拿來組出 library 那一層以外的路徑。
        for field, value in (("strategy_id", "../library/" + SECTOR_ID), ("strategy_id", "Sector"), ("strategy_id", ""), ("strategy_version", "../0.1.2"), ("strategy_version", "0.1.2/x")):
            self.refused(config=dataclasses.replace(self.config, **{field: value}))
        # 就算 library 底下真的有那個路徑、檔案裡寫的代號與版本也一樣，帶斜線的還是不收。
        nested = self.tree("frozen-nested")
        for folder, name, candidate, changed in (
            (f"nested/{SECTOR_ID}", "0.1.2", {**real, "strategy_id": f"nested/{SECTOR_ID}"}, {"strategy_id": f"nested/{SECTOR_ID}"}),
            (f"{SECTOR_ID}/sub", "0.1.2", {**real, "version": "sub/0.1.2"}, {"strategy_version": "sub/0.1.2"}),
        ):
            (nested / "strategies" / "library" / folder).mkdir(parents=True)
            (nested / "strategies" / "library" / folder / f"{name}.yaml").write_text(yaml.safe_dump({"candidate": candidate}), encoding="utf-8")
            self.refused(nested, config=dataclasses.replace(self.config, **changed))
        # 讀的是設定檔寫的那個策略、那個版本的檔：換一個版本或代號，讀的就是那一份。
        other = self.tree("frozen-other")
        library = other / "strategies" / "library"
        (library / SECTOR_ID / "0.1.3.yaml").write_text(yaml.safe_dump({"candidate": {**applicable({"direction": "Bull"}), "version": "0.1.3"}}), encoding="utf-8")
        (library / "tmf-another-strategy").mkdir()
        (library / "tmf-another-strategy" / "0.1.2.yaml").write_text(yaml.safe_dump({"candidate": {**applicable({"direction": "Bear"}), "strategy_id": "tmf-another-strategy"}}), encoding="utf-8")
        self.assertEqual(self.gate(other, config=dataclasses.replace(self.config, strategy_version="0.1.3")).eligibility.applicable, (("Bull", None, None),))
        self.assertEqual(self.gate(other, config=dataclasses.replace(self.config, strategy_id="tmf-another-strategy")).eligibility.applicable, (("Bear", None, None),))
        self.assertEqual(self.gate(other).eligibility.applicable, (("Sideway", ("Low", "Normal"), ("long", "short")),))
        # 合格的寫法：波動與方向沒寫就是不限；最低信心剛好等於規格的 0.8 可以。
        gate = self.gate(self.tree("frozen-open", candidate=applicable({"direction": "Bear"}, {"direction": "Sideway", "volatility": ["High"]})))
        self.assertEqual(gate.eligibility.applicable, (("Bear", None, None), ("Sideway", ("High",), None)))
        gate = self.gate(self.tree("frozen-equal", candidate=minimum(0.8)))
        self.assertIsNone(gate.refusal(self.regime_module.Regime("Sideway", "Low", 0.8, "2026-11-06"), "short"))

    def test_a_side_or_a_confidence_the_frozen_version_does_not_allow_is_a_flat_day(self) -> None:
        import yaml

        real = yaml.safe_load((ROOT / "strategies" / "library" / SECTOR_ID / "0.1.2.yaml").read_text(encoding="utf-8"))["candidate"]
        eligibility = real["regime_eligibility"]
        # 假設凍結的版本在盤整時只准做多：放空的訊號不進場，做多的照常。
        long_only = {**real, "regime_eligibility": {**eligibility, "applicable": [{**eligibility["applicable"][0], "allowed_positions": ["long"]}]}}
        with mock.patch.object(self.regime_module, "ROOT", self.tree("long-only", candidate=long_only)):
            result, judgment = self.judge(sector_signal("short"))
            self.assertEqual(self.judge(sector_signal("long"))[0].action, "entered")
        self.assertEqual((result.action, result.reason), ("flat", "position_not_allowed_in_market_regime"))
        self.assertEqual({key: judgment["evidence"][key] for key in QUIET_SIDEWAY}, QUIET_SIDEWAY)
        self.assertNotIn("opening_price", judgment["evidence"])
        # 假設凍結的版本要的信心比程式算的 0.8 高。
        strict = {**real, "regime_eligibility": {**eligibility, "minimum_live_market_agent_confidence": 0.85}}
        with mock.patch.object(self.regime_module, "ROOT", self.tree("strict", candidate=strict)):
            result, judgment = self.judge(sector_signal("long"))
        self.assertEqual((result.action, result.reason, judgment["evidence"]["regime_confidence"]), ("flat", "market_regime_confidence_below_minimum", 0.8))
        self.assertEqual(len(self.market.quotes), 2)

    def test_thresholds_the_allowed_gap_and_the_confidence_come_from_the_spec_file(self) -> None:
        spec = (ROOT / REGIME_SPEC).read_text(encoding="utf-8")
        for old, new in (
            ("minimum_return: 0.05", "minimum_return: 0.08"),
            ("maximum_return: -0.05", "maximum_return: -0.02"),
            ("maximum_source_calendar_gap_days: 4", "maximum_source_calendar_gap_days: 5"),
            ("complete_evidence_confidence: 0.80", "complete_evidence_confidence: 0.65"),
        ):
            self.assertEqual(spec.count(old), 1, old)
            spec = spec.replace(old, new)
        gate = self.gate(self.tree("other-spec", spec=spec))
        self.assertEqual((gate.bull_minimum, gate.bear_maximum, gate.maximum_gap_days, gate.confidence), (0.08, -0.02, 5, 0.65))
        # 60 日報酬 6% 在這份規格下還不到 Bull 的 8%；-3% 已經低於 Bear 的 -2%。
        self.answers.update(regime_answers(close=27500.0, change=0.06))
        self.assertEqual(gate.observe(date(2026, 11, 9))[0].direction, "Sideway")
        self.answers.update(regime_answers(close=26500.0, change=-0.03))
        regime, _ = gate.observe(date(2026, 11, 9))
        self.assertEqual((regime.direction, regime.confidence), ("Bear", 0.65))
        # 信心 0.65 低於凍結策略版本要的 0.7：就算狀態合也不進場。
        self.assertEqual(gate.refusal(dataclasses.replace(regime, direction="Sideway", volatility="Low"), "long"), "market_regime_confidence_below_minimum")
        # 這份規格容許隔 5 天：10/27 的前一個交易日 10/22 可以用；隔 12 天的春節之後還是不行。
        self.answers.update(regime_answers(day="2026-10-22"))
        self.assertEqual(gate.observe(date(2026, 10, 27))[0].source_date, "2026-10-22")
        self.answers.update(regime_answers(day="2026-02-11"))
        self.assertEqual(gate.observe(date(2026, 2, 23)), (None, "regime_unavailable:source_date_invalid"))
        # 真的那一份：5%、-5%、4 天、0.8。
        real = self.gate()
        self.assertEqual((real.bull_minimum, real.bear_maximum, real.maximum_gap_days, real.confidence), (0.05, -0.05, 4, 0.8))

    def test_the_market_commands_run_as_child_processes_from_the_repository_root(self) -> None:
        for failure in (OSError("cannot start"), subprocess.TimeoutExpired(cmd="market", timeout=25)):
            with mock.patch.object(signal_runtime.subprocess, "run", side_effect=failure) as run:
                self.assertEqual(self.regime_module.run_market(REGIME_COMMANDS[0]), (124, ""))
                # 沒有另外指定時，bot 用的就是這個子行程。
                self.regime = None
                result, judgment = self.judge(sector_signal("long"))
            self.assertEqual((result.action, result.reason, judgment["evidence"]), ("flat", "regime_unavailable:summary_failed", SECTOR_SIGNAL_EVIDENCE))
            self.assertEqual(run.call_count, 2)
            for call in run.call_args_list:
                self.assertEqual(call.args[0], [sys.executable, "-B", str(ROOT / "tools" / "market" / "bin" / "market.py"), *REGIME_COMMANDS[0]])
                # 訊號程式最多等 50 秒，兩個行情指令各 25 秒，合起來不超過 120 秒的進場時段。
                self.assertEqual((call.kwargs["timeout"], call.kwargs["cwd"], call.kwargs["check"]), (25, ROOT, False))
        self.assertLessEqual(50 + 2 * 25, self.config.plugin_settings["entry_grace_seconds"])

    def test_the_sector_bot_follows_the_frozen_strategy_version_and_the_old_papers_regime(self) -> None:
        import re

        import yaml

        frozen = yaml.safe_load((ROOT / "strategies" / "library" / SECTOR_ID / "0.1.2.yaml").read_text(encoding="utf-8"))["candidate"]
        parameters, settings = frozen["parameters"], self.config.plugin_settings
        admission = json.loads((ROOT / frozen["provisional_paper_admission"]["path"]).read_text(encoding="utf-8"))["assessment"]
        listing = yaml.safe_load((ROOT / "rules" / "paper-roster.yaml").read_text(encoding="utf-8"))
        listed = {item["strategy_id"]: item for item in listing["strategies"]}[SECTOR_ID]
        self.assertEqual(
            (self.config.plugin, self.config.strategy_id, self.config.strategy_version, listed["version"], listed["lane"]),
            ("daily_open", frozen["strategy_id"], frozen["version"], "0.1.2", "day"),
        )
        self.assertEqual(
            (self.config.protective_stop_points, settings["exit_time"], self.config.product, self.config.maximum_contracts),
            (parameters["protective_stop_points"], parameters["force_flat_at"], frozen["market"]["product"], admission["maximum_contracts"]),
        )
        self.assertLessEqual(admission["frozen_planned_loss_twd"], self.config.maximum_planned_loss_twd)
        # 每個策略最多 1 口、計畫損失最多 4,000：名單上寫的上限，bot 的設定不能比它寬。
        self.assertEqual((self.config.maximum_contracts, self.config.maximum_planned_loss_twd), (listing["per_strategy"]["maximum_contracts"], listing["per_strategy"]["maximum_planned_loss_twd"]))
        # 凍結規則：08:46 那一分鐘的開盤觀察完成之後才進場。
        self.assertIn("after the completed 08:46 opening observation", frozen["rules"]["entry"])
        strategy = load_strategy(self.config, self.calendar)
        opens, closes = strategy.entry_window(date(2026, 11, 9))
        self.assertEqual((settings["entry_time"], opens.isoformat(), closes.isoformat()), ("08:47", "2026-11-09T08:47:00+08:00", "2026-11-09T08:49:00+08:00"))
        # 訊號設定就是策略准入時綁定的那一份。
        self.assertEqual(settings["signal_config"], admission["paper_signal_config_reference"]["path"])
        self.assertEqual(hashlib.sha256((ROOT / settings["signal_config"]).read_bytes()).hexdigest(), admission["paper_signal_config_reference"]["sha256"])
        signal_config = yaml.safe_load((ROOT / settings["signal_config"]).read_text(encoding="utf-8"))
        self.assertEqual(
            (signal_config["engine_id"], signal_config["status"], signal_config["product"], signal_config["protective_stop_points"], signal_config["earlier_exit_at"]),
            (frozen["engine_id"], "frozen", "TMF", self.config.protective_stop_points, settings["exit_time"]),
        )
        # 多空都做；訊號要是前一個交易日的、要看開盤跳空，兩關都打開。
        self.assertEqual(settings["entry_signals"], {"long": SECTOR_REASON, "short": SECTOR_REASON})
        self.assertEqual((settings["previous_session_field"], settings["opening_gap_guard"], strategy.session_field, strategy.gap_guard), ("sector_signal_date", True, "sector_signal_date", True))
        self.assertEqual(frozen["rules"]["missing_stale_or_mismatched_evidence"], "cash")
        # 市場狀態：和舊 Paper 同一份規格（同一個檔、同一個雜湊）、同一組指標。
        source = (ROOT / "internal" / "paperday" / "regime_shadow.go").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r'const regimeShadowSpecPath = "([^"]+)"', source), [settings["regime_gate"]])
        self.assertEqual(re.findall(r'const regimeShadowSpecSHA256 = "([0-9a-f]{64})"', source), [hashlib.sha256((ROOT / settings["regime_gate"]).read_bytes()).hexdigest()])
        client = (ROOT / "internal" / "toolclient" / "toolclient.go").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r'TXRegimeShadowIndicators = "([^"]+)"', client), [",".join(self.regime_module.INDICATORS)])
        self.assertEqual(REGIME_COMMANDS[1][-1], ",".join(self.regime_module.INDICATORS))
        # 可以進場的狀態照凍結的策略版本；名單上舊 Paper 也只收 Sideway。
        gate = strategy.regime_gate
        self.assertEqual(gate.eligibility.applicable, tuple((item["direction"], tuple(item["volatility"]), tuple(item["allowed_positions"])) for item in frozen["regime_eligibility"]["applicable"]))
        self.assertEqual((gate.eligibility.applicable, listed["held_regimes"]), ((("Sideway", ("Low", "Normal"), ("long", "short")),), ["Sideway"]))
        self.assertEqual((gate.eligibility.minimum_confidence, gate.confidence), (frozen["regime_eligibility"]["minimum_live_market_agent_confidence"], 0.8))
        self.assertEqual((gate.bull_minimum, gate.bear_maximum, gate.maximum_gap_days), (0.05, -0.05, parameters["maximum_calendar_gap_days"]))
        # S3 沒有這三關（Owner 2026-11-06 的例外：S3 不看市場狀態）。
        plain = load_strategy(load_config(S3_CONFIG), self.calendar)
        self.assertEqual((plain.session_field, plain.gap_guard, plain.regime_gate), (None, False, None))

    def test_the_cli_builds_the_sector_bot(self) -> None:
        script = str(ROOT / "tools" / "bot" / "bin" / "bot.py")
        # 過了進場時段才醒：不問訊號、不問行情，記一筆當天空手。這一步要先讀得到規格與凍結的策略版本。
        command = [sys.executable, "-B", script, "tick", "--config", str(SECTOR_CONFIG), "--state-dir", str(self.state), "--now", f"{S3_DAY}T08:49:05", "--dry-run"]
        environment = {**os.environ, "AIQL_BOT_MARKET_SOCKET": str(self.state / "no-market.sock")}
        stdout = subprocess.run(command, capture_output=True, text=True, check=True, env=environment).stdout
        data = json.loads(stdout.strip().splitlines()[-1])["data"]
        self.assertEqual((data["name"], data["order_effect"], data["broker_order_created"]), ("sector-relative-strength", "none", False))
        self.assertEqual((data["result"]["action"], data["result"]["reason"], [item["kind"] for item in data["would_record"]]), ("flat", "outside_entry_minute", ["judgment"]))


def weekdays_through(last: str, count: int) -> list[str]:
    days, at = [], date.fromisoformat(last)
    while len(days) < count:
        if at.weekday() < 5:
            days.append(at.isoformat())
        at -= timedelta(days=1)
    return days[::-1]


def swinging_closes(count: int) -> list[float]:
    """在 27000 上下來回的收盤價：每 20 天換一次擺幅（30、60、90 點），20 日波動因此有高有低。"""
    return [27000.0 + (30.0, 60.0, 90.0)[(number // 20) % 3] * (1 if number % 2 == 0 else -1) for number in range(count)]


def sector_rows(days: list[str], last_relative: float) -> list[dict]:
    """電子與金融的報酬指數：電子每天相對金融的報酬在正負 0.5% 之間來回，最後一天是 last_relative。"""
    rows, electronic = [], 1000.0
    for number, day in enumerate(days):
        if number:
            electronic *= 1 + (last_relative if number == len(days) - 1 else ((number % 11) - 5) * 0.001)
        rows.append({
            "date": day, "market": "TWSE", "scope": "sector_total_return_indices", "observation_status": "complete", "decision_usable_from": "next_trading_day_only",
            "electronic_total_return_index": electronic, "financial_insurance_total_return_index": 1000.0,
        })
    return rows


class SectorWithTheRealProgramsTest(RealSignalProgramFixture):
    """類股相對強弱的外掛配上真的訊號程式（`backtest signal`）與真的行情指令（`market summary`、`market indicators`）。

    TX、TMF 日線是合成的，兩支程式照平常的方式讀檔；類股報酬指數把「讀檔」那一步換成合成的序列，
    行情指令的「現在幾點」固定在判斷的那一刻。其餘都是真的。
    """

    def setUp(self) -> None:
        super().setUp()
        from tools.market.bin import market as market_tool

        self.market_tool = market_tool
        self.config = load_config(SECTOR_CONFIG)
        self.runtime_root = Path(self.tmp.name) / "runtime"
        self.data_root = self.runtime_root / "workspace" / "data" / "market"
        self.store = self.data_root / "finmind" / "TaiwanFuturesDaily"
        # 到 11/6（五）為止的 340 個平日；最後一段的擺幅是 60 點，20 日波動落在過去一年的中間。
        self.days = weekdays_through("2026-11-06", 340)
        self.closes = swinging_closes(340)
        self.assertEqual((self.days[-1], self.closes[-2:]), ("2026-11-06", [27060.0, 26940.0]))
        # 最後一天電子比金融弱 5%，遠低於平常的正負 0.5%。
        self.sector = sector_rows(self.days, -0.05)
        self.cli_now = at("08:47", S3_DAY)
        self.market_calls: list[list[str]] = []
        self.market.open = 26950.0
        self.publish_closes(self.closes)

    def publish_closes(self, closes: list[float], days: list[str] | None = None, products: tuple = ("TX", "TMF")) -> None:
        for product in products:
            self.publish(product, daily_rows(days or self.days, closes))

    def program(self, arguments: list[str]) -> tuple[int, str]:
        with mock.patch.object(self.backtest, "load_twse_sector_total_return", return_value=(self.sector, [])) as self.sector_loader:
            return super().program(arguments)

    def market_cli(self, arguments: list[str]) -> tuple[int, str]:
        self.market_calls.append(arguments)
        out = io.StringIO()
        with mock.patch.object(self.market_tool, "DATA_ROOT", self.data_root), mock.patch.object(self.market_tool, "current_time", lambda: self.cli_now), mock.patch.object(
            sys, "argv", ["market.py", *arguments]
        ), contextlib.redirect_stdout(out):
            code = self.market_tool.main()
        return code, out.getvalue()

    def engine(self, runner, *, dry_run: bool = False) -> Engine:
        book = Book(self.state / "book.sqlite", dry_run=dry_run)
        self.addCleanup(book.close)
        strategy = load_strategy(self.config, self.calendar, signal_runner=runner, market_runner=self.market_cli)
        return Engine(self.config, book, self.market, strategy, self.calendar, self.state, clock=lambda: self.finished_at or self.now)

    def judge(self, day: str = S3_DAY):
        with tempfile.TemporaryDirectory() as folder:
            self.state = Path(folder)
            engine = self.engine(self.program)
            result = self.tick(engine, "08:47", day)
            judgment = engine.book.events(kind="judgment")[0]["payload"]
            engine.book.close()
        return result, judgment

    def test_a_weak_electronic_day_in_a_quiet_sideway_market_opens_a_long_the_next_trading_day(self) -> None:
        result, judgment = self.judge()
        self.assertEqual((result.action, result.reason), ("entered", SECTOR_REASON))
        self.assertEqual(
            (result.detail["side"], result.detail["contract"], result.detail["delivery_month"], result.detail["fill_price"], result.detail["stop_price"]),
            ("long", "TMFK6", "202611", 27003.0, 26623.0),
        )
        evidence = dict(judgment["evidence"])
        # 電子比金融弱 5%，在過去 252 天的最低兩成（-0.3%）之下。
        self.assertAlmostEqual(evidence.pop("relative_return"), -0.05)
        self.assertAlmostEqual(evidence.pop("lower_threshold"), -0.003)
        self.assertAlmostEqual(evidence.pop("upper_threshold"), 0.003)
        self.assertEqual(
            evidence,
            {
                "raw_signal": "long", "decision_reason": SECTOR_REASON, "signal_date": "2026-11-06", "selected_contract": "202611", "front_delivery_month": "202611",
                # 訊號程式自己看的 TX 狀態是再前一天（11/5）的；bot 這一關看的是 11/6 收盤的。
                "historical_regime_information_date": "2026-11-05",
                **QUIET_SIDEWAY,
                # 11/6 TMF 收 26940，11/9 開 26950：往上跳空 0.037%，凍結規則的上限是 10%。
                "prior_close": 26940.0, "opening_price": 26950.0, "directional_gap_return": 0.000371, "maximum_directional_gap_return": 0.1,
            },
        )
        self.assertEqual((self.calls, self.market_calls), ([SECTOR_ARGUMENTS], REGIME_COMMANDS))
        self.assertEqual(self.market.quotes, [("TMF", "202611", 60)] * 2)
        # 訊號程式要的類股資料：從凍結設定的起始日到判斷當天。
        self.assertEqual(self.sector_loader.call_args.args, (date(2021, 1, 4), date(2026, 11, 9)))

    def test_a_strong_electronic_day_opens_a_short(self) -> None:
        self.sector = sector_rows(self.days, 0.05)
        self.market.open = 26930.0
        result, judgment = self.judge()
        self.assertEqual((result.action, result.detail["side"], result.detail["fill_price"], result.detail["stop_price"]), ("entered", "short", 26997.0, 27377.0))
        evidence = judgment["evidence"]
        self.assertEqual((evidence["raw_signal"], evidence["decision_reason"], evidence["directional_gap_return"]), ("short", SECTOR_REASON, 0.000371))
        self.assertAlmostEqual(evidence["relative_return"], 0.05)

    def test_the_real_reasons_for_a_flat_day_reach_the_book(self) -> None:
        # 相對報酬不在兩端：規則沒觸發。
        self.sector = sector_rows(self.days, 0.0)
        result, judgment = self.judge()
        self.assertEqual((result.action, result.reason), ("flat", "sector_relative_not_extreme"))
        self.assertEqual(judgment["evidence"], {"raw_signal": "flat", "decision_reason": "sector_relative_not_extreme", "signal_date": None, "selected_contract": None, "front_delivery_month": "202611"})
        # 類股資料還沒有前一個交易日（11/6）的那一筆。
        self.sector = sector_rows(self.days[:-1], -0.05)
        self.assertEqual(self.judge()[0].reason, "sector_reference_not_ready")
        # 再前一個交易日（11/5）大跌 2.3%：訊號程式自己的條件（11/5 收盤的 TX 狀態要是盤整、波動不高）不成立。
        self.sector = sector_rows(self.days, -0.05)
        self.publish_closes(self.closes[:-2] + [26440.0, 26500.0])
        self.assertEqual(self.judge()[0].reason, "prior_tx_regime_not_applicable")
        # 訊號程式答空手的日子，市場狀態與報價都不必問。
        self.assertEqual((self.market_calls, self.market.quotes), ([], []))

    def test_a_violent_previous_day_is_not_a_quiet_market_even_when_the_signal_says_long(self) -> None:
        # 11/6 大跌 2.3%（27060 到 26440）：20 日波動跳到過去一年的 70 百分位以上。訊號程式看的是 11/5 的狀態，照樣回做多。
        self.publish_closes(self.closes[:-1] + [26440.0])
        result, judgment = self.judge()
        self.assertEqual((result.action, result.reason), ("flat", "market_regime_not_applicable"))
        evidence = judgment["evidence"]
        self.assertEqual((evidence["raw_signal"], evidence["historical_regime_information_date"]), ("long", "2026-11-05"))
        self.assertEqual({key: evidence[key] for key in QUIET_SIDEWAY}, {**QUIET_SIDEWAY, "regime_volatility": "High"})
        # 11/6 大漲 6%：站上 120 日均線而且 60 日報酬超過 5%，是 Bull。
        self.publish_closes(self.closes[:-1] + [28700.0])
        evidence = self.judge()[1]["evidence"]
        self.assertEqual((evidence["raw_signal"], evidence["regime_direction"], evidence["regime_volatility"], evidence["regime_source_date"]), ("long", "Bull", "High", "2026-11-06"))
        self.assertEqual(self.market.quotes, [])

    def test_data_that_stops_before_the_previous_trading_day_is_a_flat_day(self) -> None:
        # 只有 TX 日線少了 11/6：訊號程式照樣回做多（它看的是 11/5 的 TX 狀態），bot 這一關算不出 11/6 的狀態。
        self.publish_closes(self.closes[:-1], self.days[:-1], products=("TX",))
        result, judgment = self.judge()
        self.assertEqual((result.action, result.reason, judgment["evidence"]["raw_signal"]), ("flat", "regime_unavailable:source_date_invalid", "long"))
        # TMF 日線與類股資料也都停在 11/5：訊號程式改用 11/5 的資料回做多，bot 不採用。
        self.publish_closes(self.closes[:-1], self.days[:-1])
        self.sector = sector_rows(self.days[:-1], -0.05)
        result, judgment = self.judge()
        self.assertEqual(
            (result.action, result.reason, judgment["evidence"]["raw_signal"], judgment["evidence"]["signal_date"]),
            ("flat", "signal_not_from_previous_session", "long", "2026-11-05"),
        )
        self.assertEqual(self.market.quotes, [])

    def test_a_replay_of_a_past_day_cannot_compute_the_market_state(self) -> None:
        # `market summary` 看的是電腦上真正的現在：資料已經有 11/9 的日線之後再重播 11/9，最後一個收完的日盤是 11/9 自己。
        self.publish_closes(self.closes + [27060.0], self.days + [S3_DAY])
        self.cli_now = at("08:47", "2026-11-10")
        result, judgment = self.judge()
        self.assertEqual((result.action, result.reason, judgment["evidence"]["raw_signal"]), ("flat", "regime_unavailable:source_date_invalid", "long"))

    def test_the_real_market_commands_answer_from_a_child_process(self) -> None:
        from tools.bot.lib.strategies.regime import Regime, RegimeGate

        # 照 bot 實際的跑法：子行程、repo 根目錄。行情資料的位置用 Market Tool 自己的環境變數指到合成的那一份；
        # 資料停在 11/6，之後不管哪一天跑，最後一個收完的日盤都是 11/6。
        empty = Path(self.tmp.name) / "empty"
        empty.mkdir()
        gate = RegimeGate(self.config, self.calendar, REGIME_SPEC)
        here = os.getcwd()
        os.chdir(self.tmp.name)
        try:
            with mock.patch.dict(os.environ, {"AIQL_MARKET_RUNTIME_ROOT": str(self.runtime_root)}):
                observed = gate.observe(date(2026, 11, 9))
            # 那個位置沒有日線：指令自己回錯誤，這一關算不出來。
            with mock.patch.dict(os.environ, {"AIQL_MARKET_RUNTIME_ROOT": str(empty)}):
                missing = gate.observe(date(2026, 11, 9))
        finally:
            os.chdir(here)
        self.assertEqual(observed, (Regime("Sideway", "Normal", 0.8, "2026-11-06"), ""))
        self.assertEqual(missing, (None, "regime_unavailable:summary_failed"))


NIGHT_CONFIG = ROOT / "strategies" / "bots" / "night-price-shock.yaml"
NIGHT_ID = "tmf-day-price-shock-night-reversal"
NIGHT_SIGNAL_CONFIG = "workspace/research/cycles/research-20260815-tmf-night-price-shock-recovery/configs/baseline.yaml"
NIGHT_DAY = "2026-11-10"  # 週二；當晚的夜盤收在 11/11（三）清晨 05:00。離 11 月的結算日 11/18 還有 6 個交易日
NIGHT_MORNING = "2026-11-11"
NIGHT_LONG = "negative_shock_intraday_long_next_session"
NIGHT_SHORT = "positive_shock_intraday_short_next_session"
NIGHT_RELEASE = "paper-aws-20261113-carried-3848f636"  # 舊 Paper 寫的檔名帶它當時的 release
NIGHT_EFFECTIVE_SESSION = "next_exchange_trading_date_night_session_1500_to_0500"
NIGHT_CONTRACT_RULE = "same_explicit_near_contract_if_still_near_and_expiry_safe"
# 假訊號帶的那幾個數字，連同判斷一起記進帳本。
NIGHT_DETAIL = {"intraday_return": -0.021, "shock_boundary": 0.012, "true_range_atr_ratio": 1.6}


def night_arguments(day: str, evidence: Path) -> list[str]:
    return [
        "signal", "--strategy", NIGHT_ID, "--version", "0.2.0", "--data", "TMF", "--config", NIGHT_SIGNAL_CONFIG,
        "--as-of", day, "--allow-prospective-as-of", "--session-evidence", str(evidence),
    ]


def night_signal(
    raw: object,
    reason: object,
    *,
    near: object = "202611",
    day: str | None = None,
    status: str = "ok",
    code: int = 0,
    error: object = "market_data_missing",
    strategy_id: str = NIGHT_ID,
    version: str = "0.2.0",
    listed=None,
    approvals: dict | None = None,
    **changes: object,
):
    """夜盤價格衝擊的假訊號程式：欄位和真的訊號程式回的一樣，並回報它讀的是哪一份日盤 K 棒檔。

    listed 把「回報讀了哪些檔」那一段換掉（它收到正常該回報的那一項）；approvals 換掉 data 裡訊號以外的欄位。
    """

    def run(arguments: list[str]) -> tuple[int, str]:
        run.calls.append(arguments)
        as_of = day or arguments[arguments.index("--as-of") + 1]
        path = Path(arguments[arguments.index("--session-evidence") + 1])
        entering = raw != "flat"
        answer = {
            "as_of": as_of, "effective_session": NIGHT_EFFECTIVE_SESSION, "raw_signal": raw, "decision_reason": reason,
            "signal_near_contract": near, "execution_contract_rule": NIGHT_CONTRACT_RULE, **NIGHT_DETAIL,
            "signal_contract_eligible": True, "ohlc_complete": True, "reference_ready": True, "shock_triggered": entering, "true_range_filter_passed": entering,
            "regime_direction_evidence": "Bull", "regime_volatility_evidence": "Normal", "regime_applicable_evidence": True,
            "future_execution_prices_read": False, **changes,
        }
        read = {"type": "operational_session_evidence", "path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        body = {
            "status": status,
            "data": {"strategy_id": strategy_id, "strategy_version": version, "signal": answer, "risk_approved": False, "execution_authorized": False, **(approvals or {})},
            "evidence": [{"type": "config", "path": NIGHT_SIGNAL_CONFIG, "sha256": "c" * 64}, read] if listed is None else listed(read),
            "error": None if status == "ok" else {"code": error},
        }
        return code, json.dumps(body)

    run.calls = []
    return run


def night_judgment(path: Path, raw: str, reason: str, month: str = "202611", **fields: object) -> dict:
    """bot 連同判斷記進帳本的證據：讀的是哪一份檔，以及假訊號程式預設回的那幾項。"""
    entering = raw != "flat"
    return {
        "front_delivery_month": month, "session_evidence": path.name, "session_evidence_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "raw_signal": raw, "decision_reason": reason, "signal_near_contract": month,
        "regime_direction": "Bull", "regime_volatility": "Normal", "regime_applicable": True,
        **NIGHT_DETAIL, "signal_contract_eligible": True, "shock_triggered": entering, "true_range_filter_passed": entering, **fields,
    }


class NightFixture(BotFixture):
    def setUp(self) -> None:
        super().setUp()
        self.config = load_config(NIGHT_CONFIG)
        self.evidence_dir = Path(self.tmp.name) / "session-evidence"
        self.evidence_dir.mkdir()

    def engine(self, runner, *, dry_run: bool = False) -> Engine:
        book = Book(self.state / "book.sqlite", dry_run=dry_run)
        self.addCleanup(book.close)
        strategy = load_strategy(self.config, self.calendar, signal_runner=runner, evidence_dir=self.evidence_dir)
        return Engine(self.config, book, self.market, strategy, self.calendar, self.state, clock=lambda: self.finished_at or self.now)

    def tick(self, engine: Engine, clock: str, day: str = NIGHT_DAY):
        return super().tick(engine, clock, day)

    @contextlib.contextmanager
    def bot(self, runner):
        """一個帳本全新的 bot。"""
        with tempfile.TemporaryDirectory() as folder:
            self.state = Path(folder)
            engine = self.engine(runner)
            try:
                yield engine
            finally:
                engine.book.close()

    def publish(self, day: str = NIGHT_DAY, *, release: str = NIGHT_RELEASE, name: str | None = None, text: str | None = None, **data: object) -> Path:
        """舊 Paper 15:00 抓好的那一份日盤 K 棒檔。這裡只放 bot 自己會看的欄位；K 棒本身由訊號程式檢查。"""
        path = self.evidence_dir / (name or f"tmf-{day}-{release}.json")
        envelope = {"tool": "market", "command": "session-evidence", "status": "ok", "data": {"product": "TMF", "date": day, "session": "day", "historical_rehearsal": False, **data}}
        path.write_text(json.dumps(envelope) if text is None else text, encoding="utf-8")
        return path

    def judge(self, runner, clock: str = "15:01", day: str = NIGHT_DAY):
        """在一個全新的 bot 上跑一次判斷；回傳結果與當天的判斷紀錄（還沒定案就是 None）。"""
        with self.bot(runner) as engine:
            result = self.tick(engine, clock, day)
            judgments = engine.book.events(kind="judgment")
        return result, judgments[0]["payload"] if judgments else None

    def judgments(self, engine: Engine) -> list[tuple[str, bool, str]]:
        return [(item["trading_date"], item["payload"]["entered"], item["payload"]["reason"]) for item in engine.book.events(kind="judgment")]

    def rewritten(self, old: str, new: str):
        """把設定檔的一段換掉再載入。"""
        text = NIGHT_CONFIG.read_text(encoding="utf-8")
        self.assertEqual(text.count(old), 1, old)
        path = Path(self.tmp.name) / "rewritten.yaml"
        path.write_text(text.replace(old, new), encoding="utf-8")
        return load_config(path)


class NightSessionBotTest(NightFixture):
    """夜盤價格衝擊：日盤收盤後的訊號。15:00 起十分鐘內，等舊 Paper 抓好的日盤 K 棒檔出現就判斷一次；隔天清晨 04:50 出場。"""

    def test_a_long_signal_waits_for_the_evidence_then_enters_and_leaves_before_the_morning_close(self) -> None:
        runner = night_signal("long", NIGHT_LONG)
        engine = self.engine(runner)
        self.assertEqual(self.tick(engine, "14:59").action, "idle")
        # 15:00：舊 Paper 還沒抓好當天的日盤 K 棒。這一分鐘沒有答案，下一分鐘再看；訊號程式與報價都還不必問。
        waiting = self.tick(engine, "15:00")
        self.assertEqual((waiting.action, waiting.reason), ("skipped", "session_evidence_unavailable"))
        self.assertEqual((runner.calls, self.market.quotes, engine.book.events(kind="judgment")), ([], [], []))
        path = self.publish()
        entered = self.tick(engine, "15:01")
        self.assertEqual((entered.action, entered.reason), ("entered", NIGHT_LONG))
        # 做多：用賣價 27001 再加 2 點；停損在進場價下方 384 點。
        self.assertEqual((entered.detail["side"], entered.detail["fill_price"], entered.detail["stop_price"]), ("long", 27003.0, 26619.0))
        self.assertEqual((entered.detail["contract"], entered.detail["delivery_month"], entered.detail["contracts"]), ("TMFK6", "202611", 1))
        # 訊號程式收到的參數：回測用的同一份凍結設定、當天的日期，加上舊 Paper 抓的那一份檔。
        self.assertEqual(runner.calls, [night_arguments(NIGHT_DAY, path)])
        self.assertEqual((self.market.windows, self.market.quotes), ([], [("TMF", "202611", 60)]))
        judgment = engine.book.events(kind="judgment")
        self.assertEqual([(item["trading_date"], item["payload"]["entered"], item["payload"]["reason"], item["payload"]["signal"]) for item in judgment], [(NIGHT_DAY, True, NIGHT_LONG, "long")])
        self.assertEqual(judgment[0]["payload"]["evidence"], night_judgment(path, "long", NIGHT_LONG))
        self.assertEqual([(item["payload"]["reason"], item["payload"]["phase"]) for item in engine.book.events(kind="skip")], [("session_evidence_unavailable", "entry")])
        # 夜盤跨過午夜仍是同一盤：一路續抱並看停損，到清晨 04:50 才出場。
        for day, clock in ((NIGHT_DAY, "15:02"), (NIGHT_DAY, "23:59"), (NIGHT_MORNING, "00:00"), (NIGHT_MORNING, "04:49")):
            result = self.tick(engine, clock, day)
            self.assertEqual((result.action, result.reason), ("holding", ""), (day, clock))
        self.market.last = 27100.0
        exited = self.tick(engine, "04:50", NIGHT_MORNING)
        # 賣出：用買價 27099 再讓 2 點；(27097-27003)*10 - 80。
        self.assertEqual((exited.action, exited.reason, exited.detail["fill_price"], exited.detail["pnl_twd"]), ("exited", "strategy_exit", 27097.0, 860.0))
        self.assertEqual((exited.detail["entry_trading_date"], exited.detail["stop_seen_by"]), (NIGHT_DAY, None))
        # 出場之後到 15:00 之前只是等；11/11 的判斷要 11/11 自己的檔，昨天那一份不算。
        for clock in ("04:51", "08:45", "14:59"):
            self.assertEqual(self.tick(engine, clock, NIGHT_MORNING).action, "idle", clock)
        again = self.tick(engine, "15:00", NIGHT_MORNING)
        self.assertEqual((again.action, again.reason), ("skipped", "session_evidence_unavailable"))
        self.assertEqual((len(runner.calls), self.judgments(engine)), (1, [(NIGHT_DAY, True, NIGHT_LONG)]))
        self.assertIsNone(engine.book.position())

    def test_a_short_signal_enters_short(self) -> None:
        path = self.publish()
        engine = self.engine(night_signal("short", NIGHT_SHORT, intraday_return=0.021))
        entered = self.tick(engine, "15:00")
        # 放空：用買價 26999 再讓 2 點；停損在進場價上方 384 點。
        self.assertEqual(
            (entered.action, entered.reason, entered.detail["side"], entered.detail["fill_price"], entered.detail["stop_price"]),
            ("entered", NIGHT_SHORT, "short", 26997.0, 27381.0),
        )
        self.assertEqual(engine.book.events(kind="judgment")[0]["payload"]["evidence"], night_judgment(path, "short", NIGHT_SHORT, intraday_return=0.021))
        self.market.last = 26900.0
        self.assertEqual(self.tick(engine, "04:49", NIGHT_MORNING).action, "holding")
        exited = self.tick(engine, "04:50", NIGHT_MORNING)
        # 回補：用賣價 26901 再加 2 點；(26997-26903)*10 - 80。
        self.assertEqual((exited.reason, exited.detail["fill_price"], exited.detail["pnl_twd"]), ("strategy_exit", 26903.0, 860.0))

    def test_the_signal_programs_own_reasons_for_a_flat_night_reach_the_book(self) -> None:
        path = self.publish()
        cases = [
            ("signal_contract_ineligible_cash", {"signal_contract_eligible": False}),
            ("signal_ohlc_incomplete_cash", {"ohlc_complete": False, "intraday_return": None, "true_range_atr_ratio": None}),
            ("regime_cash", {"regime_direction_evidence": "Sideway", "regime_volatility_evidence": "Low", "regime_applicable_evidence": False}),
            ("regime_cash", {"regime_direction_evidence": "uncertain", "regime_volatility_evidence": "uncertain", "regime_applicable_evidence": False}),
            ("reference_warmup_cash", {"reference_ready": False, "shock_boundary": None, "true_range_atr_ratio": None}),
            ("shock_below_threshold_cash", {"intraday_return": 0.001}),
            ("true_range_filter_cash", {"shock_triggered": True, "true_range_atr_ratio": 0.8}),
            ("zero_return_cash", {"intraday_return": 0.0}),
            # 空手的答案可以沒有近月。
            ("signal_contract_ineligible_cash", {"signal_near_contract": None, "signal_contract_eligible": False}),
        ]
        for reason, changes in cases:
            runner = night_signal("flat", reason, **changes)
            with self.bot(runner) as engine:
                result = self.tick(engine, "15:01")
                self.assertEqual((result.action, result.reason), ("flat", reason), changes)
                judgment = engine.book.events(kind="judgment")[0]["payload"]
                self.assertEqual((judgment["entered"], judgment["reason"], judgment["evidence"]["raw_signal"], judgment["evidence"]["decision_reason"]), (False, reason, "flat", reason))
                self.assertEqual((judgment["evidence"]["session_evidence"], judgment["evidence"]["front_delivery_month"]), (path.name, "202611"))
                # 當天就此定案，不再問。
                self.assertEqual((self.tick(engine, "15:02").action, len(runner.calls)), ("idle", 1))
        # 訊號程式沒算出來的數字（null）不記，其餘照記。
        _, judgment = self.judge(night_signal("flat", "signal_ohlc_incomplete_cash", ohlc_complete=False, intraday_return=None, true_range_atr_ratio=None))
        expected = night_judgment(path, "flat", "signal_ohlc_incomplete_cash")
        del expected["intraday_return"], expected["true_range_atr_ratio"]
        self.assertEqual(judgment["evidence"], expected)
        self.assertEqual(self.market.quotes, [])

    def test_only_todays_finished_file_for_this_product_is_read(self) -> None:
        day = date.fromisoformat(NIGHT_DAY)
        # 資料夾不在、那個位置其實是個檔、資料夾是空的：還沒有檔。
        occupied = Path(self.tmp.name) / "occupied"
        occupied.write_text("a file where the folder should be", encoding="utf-8")
        for folder in (Path(self.tmp.name) / "nowhere", occupied, self.evidence_dir):
            self.assertEqual(night_session.todays_evidence(folder, "TMF", day), (None, "", "session_evidence_unavailable"), folder.name)
        # 別天的、別的商品的、B1 用的期現價差檔、還在寫的暫存檔、檔名不合規矩的、同名的資料夾：都不是今天的檔。
        for name in (
            f"tmf-2026-11-09-{NIGHT_RELEASE}.json", f"tmf-2026-11-11-{NIGHT_RELEASE}.json", f"tx-{NIGHT_DAY}-{NIGHT_RELEASE}.json", f"tx-basis-{NIGHT_DAY}.json",
            f"tmf-{NIGHT_DAY}-{NIGHT_RELEASE}.json.tmp", f"tmf-{NIGHT_DAY}-{NIGHT_RELEASE}.txt", f"tmf-{NIGHT_DAY}-.json", f"tmf-{NIGHT_DAY}--x.json", f"tmf-{NIGHT_DAY}-a b.json", f"tmf-{NIGHT_DAY}.json",
        ):
            self.publish(name=name)
        (self.evidence_dir / f"tmf-{NIGHT_DAY}-folder.json").mkdir()
        self.assertEqual(night_session.todays_evidence(self.evidence_dir, "TMF", day), (None, "", "session_evidence_unavailable"))
        # 指到別處的捷徑也不算（這台機器不能建捷徑就略過這一項）。
        elsewhere = self.publish(name="elsewhere.json")
        with contextlib.suppress(OSError, NotImplementedError):
            (self.evidence_dir / f"tmf-{NIGHT_DAY}-linked.json").symlink_to(elsewhere)
        self.assertEqual(night_session.todays_evidence(self.evidence_dir, "TMF", day), (None, "", "session_evidence_unavailable"))
        # 今天的檔在，但還不能用：換版演練留下的、寫到一半的、內容不是擷取指令寫的樣子的。
        unusable = [
            json.dumps({"data": {"historical_rehearsal": True}}), '{"tool": "market", "command": "session-evidence", "data": {"historical_rehe', "",
            "[]", '{"data": []}', '{"data": {}}', '{"data": {"historical_rehearsal": null}}', '{"data": {"historical_rehearsal": 0}}', '{"data": {"historical_rehearsal": "false"}}',
            # 擷取失敗時，擷取指令在同一個位置留下的是一份錯誤回應。
            json.dumps({"tool": "market", "command": "session-evidence", "status": "error", "data": {}, "error": {"code": "day_session_evidence_unavailable"}}),
        ]
        for text in unusable:
            self.publish(text=text)
            self.assertEqual(night_session.todays_evidence(self.evidence_dir, "TMF", day), (None, "", "session_evidence_not_ready"), text)
        # 抓好了：回傳那一份檔與它內容的 SHA-256。商品代號大小寫都可以。
        path = self.publish()
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        for product in ("TMF", "tmf"):
            self.assertEqual(night_session.todays_evidence(self.evidence_dir, product, day), (path, digest, ""))
        self.assertEqual(night_session.todays_evidence(self.evidence_dir, "TX", day)[2], "")  # tx-2026-11-10-… 是 TX 自己的檔
        self.assertEqual(night_session.todays_evidence(self.evidence_dir, "TMF", date(2026, 11, 12)), (None, "", "session_evidence_unavailable"))

    def test_with_several_files_for_the_day_the_newest_usable_one_is_read(self) -> None:
        day = date.fromisoformat(NIGHT_DAY)
        older = self.publish(release="paper-aws-20261109-a", attempt=1)
        newer = self.publish(release="paper-aws-20261110-b", attempt=2)
        os.utime(older, ns=(1_000_000_000, 1_000_000_000))
        os.utime(newer, ns=(2_000_000_000, 2_000_000_000))
        self.assertEqual(night_session.todays_evidence(self.evidence_dir, "TMF", day)[0], newer)
        os.utime(older, ns=(3_000_000_000, 3_000_000_000))
        self.assertEqual(night_session.todays_evidence(self.evidence_dir, "TMF", day)[0], older)
        # 寫入時間一樣就照檔名，結果固定。
        os.utime(older, ns=(2_000_000_000, 2_000_000_000))
        self.assertEqual(night_session.todays_evidence(self.evidence_dir, "TMF", day)[0], newer)
        # 最新的那一份是換版演練留下的：用前一份真的。
        rehearsal = self.publish(release="paper-aws-20261110-c", historical_rehearsal=True)
        os.utime(rehearsal, ns=(9_000_000_000, 9_000_000_000))
        self.assertEqual(night_session.todays_evidence(self.evidence_dir, "TMF", day)[0], newer)

    def test_a_rehearsal_or_half_written_file_is_waited_out(self) -> None:
        runner = night_signal("long", NIGHT_LONG)
        engine = self.engine(runner)
        # 換版的夜盤演練留下的檔：舊 Paper 自己不拿它進場，會刪掉重抓；bot 等重抓的那一份。
        self.publish(historical_rehearsal=True)
        first = self.tick(engine, "15:00")
        self.assertEqual((first.action, first.reason), ("skipped", "session_evidence_not_ready"))
        # 重抓寫到一半。
        self.publish(text='{"tool": "market", "command": "session-evidence", "data": {"product": "TMF", "historical_rehe')
        self.assertEqual(self.tick(engine, "15:01").reason, "session_evidence_not_ready")
        self.assertEqual((runner.calls, self.market.quotes), ([], []))
        path = self.publish()
        self.assertEqual((self.tick(engine, "15:02").action, runner.calls), ("entered", [night_arguments(NIGHT_DAY, path)]))
        self.assertEqual([(item["payload"]["reason"], item["payload"]["phase"]) for item in engine.book.events(kind="skip")], [("session_evidence_not_ready", "entry")])

    def test_a_day_without_a_usable_file_is_a_named_flat_day(self) -> None:
        runner = night_signal("long", NIGHT_LONG)
        # 舊 Paper 當天沒抓（被鎖、停著、抓失敗）：整個時段都沒有檔。
        engine = self.engine(runner)
        for clock in ("15:00", "15:05", "15:09"):
            waiting = self.tick(engine, clock)
            self.assertEqual((waiting.action, waiting.reason), ("skipped", "session_evidence_unavailable"), clock)
        self.assertEqual(len(engine.book.events(kind="skip")), 1)  # 同一個原因只記一筆
        closed = self.tick(engine, "15:10")
        self.assertEqual((closed.action, closed.reason), ("flat", "session_evidence_unavailable"))
        # 檔在時段過後才出現：不補單。
        self.publish()
        self.assertEqual(self.tick(engine, "15:11").action, "idle")
        judgment = engine.book.events(kind="judgment")[0]["payload"]
        self.assertEqual((judgment["entered"], judgment["reason"], judgment["entry_window_closed"], judgment["evidence"]), (False, "session_evidence_unavailable", True, {}))
        self.assertEqual((runner.calls, self.market.quotes), ([], []))
        engine.book.close()
        # 整個時段只有換版演練留下的那一份：原因是「還不能用」。
        self.publish(historical_rehearsal=True)
        with self.bot(runner) as engine:
            self.assertEqual(self.tick(engine, "15:09").reason, "session_evidence_not_ready")
            closed = self.tick(engine, "15:10")
            self.assertEqual((closed.action, closed.reason, runner.calls), ("flat", "session_evidence_not_ready", []))

    def test_a_file_the_signal_program_cannot_read_yet_is_asked_again_the_next_minute(self) -> None:
        path = self.publish()
        # bot 看的時候檔是好的，訊號程式讀的時候剛好被換掉重寫：訊號程式回的這幾種錯誤都是暫時的。
        for kind in ("missing", "invalid", "incomplete", "hash_mismatch", "aggregate_mismatch"):
            answers = [night_signal("long", NIGHT_LONG, status="error", code=4, error=f"operational_session_evidence_{kind}"), night_signal("long", NIGHT_LONG)]
            with self.bot(lambda arguments: answers.pop(0)(arguments)) as engine:
                first = self.tick(engine, "15:01")
                self.assertEqual((first.action, first.reason), ("skipped", f"signal_failed:operational_session_evidence_{kind}"))
                self.assertEqual(engine.book.events(kind="judgment"), [])
                self.assertEqual((self.tick(engine, "15:02").action, answers), ("entered", []), kind)
        # 一直讀不了：時段過了就是當天空手，原因是最後一次的那一個。
        failing = night_signal("long", NIGHT_LONG, status="error", code=4, error="operational_session_evidence_incomplete")
        with self.bot(failing) as engine:
            for clock in ("15:08", "15:09"):
                self.assertEqual(self.tick(engine, clock).action, "skipped")
            closed = self.tick(engine, "15:10")
            self.assertEqual((closed.action, closed.reason), ("flat", "signal_failed:operational_session_evidence_incomplete"))
            self.assertEqual(failing.calls, [night_arguments(NIGHT_DAY, path)] * 2)
        self.assertEqual(self.market.quotes, [("TMF", "202611", 60)] * 5)

    def test_other_signal_failures_settle_the_day(self) -> None:
        path = self.publish()
        files = {"front_delivery_month": "202611", "session_evidence": path.name, "session_evidence_sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        cases = [
            # 檔不在受治理的資料夾、裡面的契約不對：再問也是一樣的答案。
            (night_signal("long", NIGHT_LONG, status="error", code=4, error="operational_session_evidence_path_invalid"), "signal_failed:operational_session_evidence_path_invalid"),
            (night_signal("long", NIGHT_LONG, status="error", code=4, error="operational_session_contract_invalid"), "signal_failed:operational_session_contract_invalid"),
            (night_signal("long", NIGHT_LONG, status="error", code=4, error="operational_session_contract_pair_invalid"), "signal_failed:operational_session_contract_pair_invalid"),
            (night_signal("long", NIGHT_LONG, status="error", code=4, error="operational_session_front_contract_invalid"), "signal_failed:operational_session_front_contract_invalid"),
            (night_signal("long", NIGHT_LONG, status="error", code=4), "signal_failed:market_data_missing"),
            (night_signal("long", NIGHT_LONG, status="error", code=0, error="signal_date_unavailable"), "signal_failed:signal_date_unavailable"),
            (night_signal("long", NIGHT_LONG, status="error", code=4, error="Not A Code"), "signal_failed:unknown"),
            (night_signal("long", NIGHT_LONG, code=1), "signal_failed:unknown"),
            (lambda arguments: (124, ""), "signal_failed"),
            (lambda arguments: (0, "[1]"), "signal_failed"),
            # 不是這個策略、這個版本、當天的答案。
            (night_signal("long", NIGHT_LONG, strategy_id="tmf-three-down-days-long"), "signal_invalid"),
            (night_signal("long", NIGHT_LONG, version="0.1.0"), "signal_invalid"),
            (night_signal("long", NIGHT_LONG, day="2026-11-09"), "signal_invalid"),
        ]
        for number, (runner, expected) in enumerate(cases):
            with self.bot(runner) as engine:
                result = self.tick(engine, "15:01")
                self.assertEqual((result.action, result.reason), ("flat", expected), number)
                # 只留下 bot 自己知道的部分：近月，以及讀的是哪一份檔。
                self.assertEqual(engine.book.events(kind="judgment")[0]["payload"]["evidence"], files, number)
                self.assertEqual(self.tick(engine, "15:02").action, "idle", number)
                self.assertIsNone(engine.book.position())
        self.assertEqual(self.market.quotes, [])

    def test_an_answer_about_another_copy_of_the_file_is_not_used(self) -> None:
        path = self.publish(attempt=1)
        first_digest = hashlib.sha256(path.read_bytes()).hexdigest()
        answer = night_signal("long", NIGHT_LONG)
        replaced = []

        def runner(arguments: list[str]) -> tuple[int, str]:
            # 第一次：bot 看過之後、訊號程式讀之前，舊 Paper 把檔換成重抓的那一份。
            if not replaced:
                replaced.append(self.publish(attempt=2))
            return answer(arguments)

        engine = self.engine(runner)
        first = self.tick(engine, "15:01")
        self.assertEqual((first.action, first.reason), ("skipped", "session_evidence_changed"))
        self.assertEqual((engine.book.events(kind="judgment"), self.market.quotes), ([], []))
        # 下一分鐘 bot 看到的就是新的那一份，訊號程式讀的也是它。
        self.assertEqual(self.tick(engine, "15:02").action, "entered")
        recorded = engine.book.events(kind="judgment")[0]["payload"]["evidence"]["session_evidence_sha256"]
        self.assertEqual(recorded, hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertNotEqual(recorded, first_digest)
        engine.book.close()
        # 回報的雜湊對不上（包括沒附雜湊）：一樣當成檔被換過，時段內再問；一直對不上就是當天空手。
        for listed in (lambda read: [{**read, "sha256": "0" * 64}], lambda read: [{"type": "operational_session_evidence", "path": read["path"]}]):
            stale = night_signal("long", NIGHT_LONG, listed=listed)
            with self.bot(stale) as engine:
                self.assertEqual(self.tick(engine, "15:09").reason, "session_evidence_changed")
                closed = self.tick(engine, "15:10")
                self.assertEqual((closed.action, closed.reason, len(stale.calls)), ("flat", "session_evidence_changed", 1))
        # 沒回報讀了哪一份、回報了兩份、回報的不是清單：答案對不上 bot 看過的檔，不採用，當天定案。
        for number, listed in enumerate((
            lambda read: [], lambda read: [read, read], lambda read: "not a list", lambda read: None, lambda read: {"0": read},
            lambda read: [{**read, "type": "dataset"}], lambda read: [read["sha256"]],
            lambda read: [{**read, "sha256": "0" * 64}, read], lambda read: [read, {**read, "sha256": "0" * 64}],
        )):
            result, judgment = self.judge(night_signal("long", NIGHT_LONG, listed=listed))
            self.assertEqual((result.action, result.reason, judgment["evidence"]["raw_signal"]), ("flat", "signal_invalid", "long"), number)
        # 清單裡別的項目不影響：只要日盤 K 棒檔那一項剛好一份而且對得上。
        result, _ = self.judge(night_signal("long", NIGHT_LONG, listed=lambda read: [None, "text", {"type": "dataset", "sha256": "0" * 64}, read]))
        self.assertEqual(result.action, "entered")

    def test_answers_outside_the_night_contract_never_enter(self) -> None:
        path = self.publish()
        # 不管方向：必須是「當晚夜盤進場、清晨歸零」的那一種答案，沒有讀未來的成交價，也不帶風控或下單的核准。
        always = [
            {"regime_direction_evidence": "Bullish"}, {"regime_direction_evidence": None}, {"regime_direction_evidence": ["Bull"]},
            {"effective_session": "next_complete_day_session_open_to_close"}, {"effective_session": "same_trading_date_night_1500_through_next_complete_day_1345"}, {"effective_session": None},
            {"execution_contract_rule": "any_contract"}, {"execution_contract_rule": None},
            {"future_execution_prices_read": True}, {"future_execution_prices_read": None}, {"future_execution_prices_read": 0},
            {"approvals": {"risk_approved": True}}, {"approvals": {"risk_approved": None}}, {"approvals": {"risk_approved": 0}},
            {"approvals": {"execution_authorized": True}}, {"approvals": {"execution_authorized": None}},
        ]
        for changes in always:
            for raw, reason in (("long", NIGHT_LONG), ("short", NIGHT_SHORT), ("flat", "shock_below_threshold_cash")):
                result, judgment = self.judge(night_signal(raw, reason, **changes))
                self.assertEqual((result.action, result.reason, judgment["entered"]), ("flat", "signal_invalid", False), (raw, changes))
                self.assertEqual((judgment["evidence"]["raw_signal"], judgment["evidence"]["session_evidence"]), (raw, path.name), (raw, changes))
        # 有方向的答案還要：近月是六位數的月份、市場狀態是凍結版本寫明可以進場的（Bull 而且波動 Normal 或 High）、
        # 到期夠遠、參考樣本夠、衝擊與波幅都成立、日盤的開高低收齊全。
        entering = [
            {"near": None}, {"near": "TMF202611"}, {"near": 202611}, {"near": "2026-11"}, {"near": ""}, {"near": "202611x"}, {"near": "2026110"}, {"near": "20261"}, {"near": "202611\n"},
            {"regime_applicable_evidence": False}, {"regime_applicable_evidence": None}, {"regime_applicable_evidence": "true"}, {"regime_applicable_evidence": 1},
            {"regime_direction_evidence": "Bear"}, {"regime_direction_evidence": "Sideway"}, {"regime_direction_evidence": "uncertain"},
            {"regime_volatility_evidence": "Low"}, {"regime_volatility_evidence": "uncertain"}, {"regime_volatility_evidence": None},
            {"signal_contract_eligible": False}, {"signal_contract_eligible": None}, {"reference_ready": False}, {"reference_ready": None},
            {"shock_triggered": False}, {"shock_triggered": 1}, {"true_range_filter_passed": False}, {"true_range_filter_passed": None},
            {"ohlc_complete": False},
        ]
        for changes in entering:
            for raw, reason in (("long", NIGHT_LONG), ("short", NIGHT_SHORT)):
                result, judgment = self.judge(night_signal(raw, reason, **changes))
                self.assertEqual((result.action, result.reason, judgment["evidence"]["raw_signal"]), ("flat", "signal_invalid", raw), (raw, changes))
        # 方向和原因不是設定檔寫明的那一組。
        for raw, reason in (("long", NIGHT_SHORT), ("short", NIGHT_LONG), ("long", "signal_long"), ("both", NIGHT_LONG), (None, NIGHT_LONG), ("long", None), ("flat", "Not A Code"), ("flat", None)):
            result, _ = self.judge(night_signal(raw, reason))
            self.assertEqual((result.action, result.reason), ("flat", "signal_invalid"), (raw, reason))
        # 舊 Paper 對日盤開高低收只要求「不是 false」；High 波動和 Normal 一樣可以進場。
        for changes in ({"ohlc_complete": None}, {"regime_volatility_evidence": "High"}):
            for raw, reason in (("long", NIGHT_LONG), ("short", NIGHT_SHORT)):
                self.assertEqual(self.judge(night_signal(raw, reason, **changes))[0].action, "entered", (raw, changes))
        self.assertEqual(self.market.quotes, [("TMF", "202611", 60)] * 4)

    def test_the_signal_contract_must_be_tonights_front_month(self) -> None:
        self.publish()
        # 訊號綁的是 12 月，當晚的近月還是 11 月：訊號成立也不進場。
        result, judgment = self.judge(night_signal("long", NIGHT_LONG, near="202612"))
        self.assertEqual((result.action, result.reason), ("flat", "signal_contract_not_front_month"))
        self.assertEqual((judgment["evidence"]["raw_signal"], judgment["evidence"]["signal_near_contract"], judgment["evidence"]["front_delivery_month"]), ("long", "202612", "202611"))
        self.assertEqual(self.market.quotes, [])
        # 結算日（11/18）當天起，當晚夜盤的近月是 12 月。
        settlement = "2026-11-18"
        self.publish(settlement)
        result, judgment = self.judge(night_signal("long", NIGHT_LONG, near="202612"), day=settlement)
        self.assertEqual((result.action, result.detail["contract"], result.detail["delivery_month"]), ("entered", "TMFL6", "202612"))
        self.assertEqual(judgment["evidence"]["front_delivery_month"], "202612")
        result, _ = self.judge(night_signal("long", NIGHT_LONG, near="202611"), day=settlement)
        self.assertEqual((result.action, result.reason), ("flat", "signal_contract_not_front_month"))
        # 近月是 2028 年 1 月的那幾天：沒有 2028 的休市表就查不到它的最後交易日，當天空手，檔和訊號都不看。
        self.publish("2027-12-15")
        runner = night_signal("long", NIGHT_LONG, near="202801")
        result, judgment = self.judge(runner, day="2027-12-15")
        self.assertEqual((result.action, result.reason, judgment["evidence"], runner.calls), ("flat", "expiry_unverified", {}, []))
        self.assertEqual(self.market.quotes, [("TMF", "202612", 60)])


class NightSessionHoldingTest(NightFixture):
    """夜盤進場的部位：停損看到隔天清晨 05:00 收盤為止，出場時間錯過了就在下一次有盤時出場。"""

    def enter(self, engine: Engine, side: str = "long", day: str = NIGHT_DAY) -> None:
        self.publish(day)
        entered = self.tick(engine, "15:01", day)
        expected = ("long", 27003.0, 26619.0) if side == "long" else ("short", 26997.0, 27381.0)
        self.assertEqual((entered.action, entered.detail["side"], entered.detail["fill_price"], entered.detail["stop_price"]), ("entered", *expected))
        self.assertEqual((entered.detail["session_high_at_entry"], entered.detail["session_low_at_entry"]), (27050.0, 26950.0))

    def test_the_stop_uses_the_sessions_extremes_until_the_morning_close(self) -> None:
        # 兩次 tick 之間跌到 26600 又回來：成交價沒看到，當盤最低看得到。午夜之後仍是進場的那一盤。
        for day, clock in ((NIGHT_DAY, "15:02"), (NIGHT_DAY, "23:59"), (NIGHT_MORNING, "00:00"), (NIGHT_MORNING, "04:49")):
            with self.bot(night_signal("long", NIGHT_LONG)) as engine:
                self.enter(engine)
                self.market.last, self.market.low = 26900.0, 26620.0
                self.assertEqual(self.tick(engine, clock, day).action, "holding", (day, clock))
                self.market.low = 26619.0  # 剛好碰到停損價也算
                exited = self.tick(engine, clock, day)
                # 和研究的算法一樣以停損價成交，再讓 2 點滑價；(26617-27003)*10 - 80。
                self.assertEqual(
                    (exited.reason, exited.detail["stop_seen_by"], exited.detail["fill_price"], exited.detail["pnl_twd"]),
                    ("protective_stop", "session_low", 26617.0, -3940.0),
                    (day, clock),
                )
            self.market.last, self.market.low = 27000.0, 26950.0
        # 放空的那一側看當盤最高。
        for day, clock in ((NIGHT_DAY, "23:59"), (NIGHT_MORNING, "00:00"), (NIGHT_MORNING, "04:49")):
            with self.bot(night_signal("short", NIGHT_SHORT)) as engine:
                self.enter(engine, "short")
                self.market.last, self.market.high = 27100.0, 27380.0
                self.assertEqual(self.tick(engine, clock, day).action, "holding", (day, clock))
                self.market.high = 27381.0
                exited = self.tick(engine, clock, day)
                self.assertEqual(
                    (exited.reason, exited.detail["stop_seen_by"], exited.detail["fill_price"], exited.detail["pnl_twd"]),
                    ("protective_stop", "session_high", 27383.0, -3940.0),
                    (day, clock),
                )
            self.market.last, self.market.high = 27000.0, 27050.0

    def test_the_last_price_reaching_the_stop_closes_at_the_price_then(self) -> None:
        engine = self.engine(night_signal("long", NIGHT_LONG))
        self.enter(engine)
        self.market.last = 26620.0
        self.assertEqual(self.tick(engine, "02:00", NIGHT_MORNING).action, "holding")
        self.market.last = 26500.0
        exited = self.tick(engine, "02:01", NIGHT_MORNING)
        # 價格已經在停損價之外：用當下的買價 26499 再讓 2 點。
        self.assertEqual((exited.reason, exited.detail["stop_seen_by"], exited.detail["fill_price"]), ("protective_stop", "last", 26497.0))
        # 半夜停損之後當天（11/11）還沒判斷過：15:00 照常判斷當晚的夜盤。
        self.market.last = 27000.0
        self.assertEqual(self.tick(engine, "02:02", NIGHT_MORNING).action, "idle")
        self.publish(NIGHT_MORNING)
        self.assertEqual(self.tick(engine, "15:00", NIGHT_MORNING).action, "entered")
        self.assertEqual(self.judgments(engine), [(NIGHT_DAY, True, NIGHT_LONG), (NIGHT_MORNING, True, NIGHT_LONG)])

    def test_a_stop_on_the_entry_evening_does_not_open_again_that_night(self) -> None:
        runner = night_signal("long", NIGHT_LONG)
        engine = self.engine(runner)
        self.enter(engine)
        self.market.last = 26600.0
        self.assertEqual(self.tick(engine, "15:05").reason, "protective_stop")
        self.market.last = 27000.0
        # 還在進場時段內，檔也還在：當天已經判斷過，不再進場。
        for clock in ("15:06", "15:09", "23:00"):
            self.assertEqual(self.tick(engine, clock).action, "idle", clock)
        self.assertEqual((self.judgments(engine), len(runner.calls)), ([(NIGHT_DAY, True, NIGHT_LONG)], 1))

    def test_a_low_made_before_entry_is_not_a_stop(self) -> None:
        self.market.low = 26600.0  # 夜盤一開盤就到過 26600，之後才回到進場價
        engine = self.engine(night_signal("long", NIGHT_LONG))
        self.publish()
        self.assertEqual(self.tick(engine, "15:01").action, "entered")
        self.assertEqual(self.tick(engine, "01:00", NIGHT_MORNING).action, "holding")
        self.market.low = 26599.0  # 進場後創新低：這才是進場後發生的
        self.assertEqual(self.tick(engine, "01:01", NIGHT_MORNING).reason, "protective_stop")

    def test_the_stop_comes_before_the_timed_exit(self) -> None:
        engine = self.engine(night_signal("long", NIGHT_LONG))
        self.enter(engine)
        self.market.last, self.market.low = 26900.0, 26600.0
        exited = self.tick(engine, "04:50", NIGHT_MORNING)
        self.assertEqual((exited.reason, exited.detail["fill_price"]), ("protective_stop", 26617.0))

    def test_the_exit_time_starts_at_its_first_second_and_the_morning_close_ends_the_session(self) -> None:
        engine = self.engine(night_signal("long", NIGHT_LONG))
        self.enter(engine)
        position, strategy = engine.book.position(), engine.strategy
        self.assertEqual((position.trading_date, position.entry_at), (NIGHT_DAY, f"{NIGHT_DAY}T15:01:05+08:00"))
        for moment, expected in (
            ("2026-11-10T15:01:05", None), ("2026-11-10T23:59:59", None), ("2026-11-11T00:00:00", None), ("2026-11-11T04:49:59", None),
            ("2026-11-11T04:50:00", "strategy_exit"), ("2026-11-11T04:59:59", "strategy_exit"),
            # 05:00 夜盤收了還有部位：這一型不留到下一盤。
            ("2026-11-11T05:00:00", "late_exit"), ("2026-11-11T08:45:00", "late_exit"), ("2026-11-11T15:00:00", "late_exit"), ("2026-11-12T04:50:00", "late_exit"),
        ):
            self.assertEqual(strategy.exit_reason(datetime.fromisoformat(moment).replace(tzinfo=TAIPEI), position), expected, moment)

    def test_a_position_left_after_the_morning_close_leaves_when_the_market_reopens(self) -> None:
        runner = night_signal("long", NIGHT_LONG)
        engine = self.engine(runner)
        self.enter(engine)
        asked = len(self.market.quotes)
        # bot 從進場後沒醒著，清晨 05:00 夜盤收盤後才醒：沒有盤，不問行情也不成交。
        self.market.last = 26000.0
        for clock in ("05:00", "08:44"):
            result = self.tick(engine, clock, NIGHT_MORNING)
            self.assertEqual((result.action, result.reason, result.detail), ("holding", "market_closed", None), clock)
        self.assertEqual((len(self.market.quotes), engine.book.events(kind="skip")), (asked, []))
        # 日盤一開盤就出場。這時價格已經在停損價之下，記的原因是停損，用當下的價成交。
        late = self.tick(engine, "08:45", NIGHT_MORNING)
        self.assertEqual((late.action, late.reason, late.detail["stop_seen_by"], late.detail["fill_price"]), ("exited", "protective_stop", "last", 25997.0))
        engine.book.close()
        # 價格沒碰到停損：原因是錯過了出場時間。隔天的當盤最低和進場那一刻的不能比，不拿來判停損。
        with self.bot(runner) as engine:
            self.market.last, self.market.low = 27000.0, 26950.0
            self.enter(engine)
            self.market.last, self.market.low = 26900.0, 26000.0
            late = self.tick(engine, "08:45", NIGHT_MORNING)
            self.assertEqual((late.action, late.reason, late.detail["stop_seen_by"], late.detail["entry_trading_date"]), ("exited", "late_exit", None, NIGHT_DAY))
            # 賣出：用買價 26899 再讓 2 點。
            self.assertEqual(late.detail["fill_price"], 26897.0)
            # 當天的夜盤照常判斷。
            self.market.last, self.market.low = 27000.0, 26950.0
            self.assertEqual(self.tick(engine, "14:59", NIGHT_MORNING).action, "idle")
            self.enter(engine, day=NIGHT_MORNING)
            self.assertEqual(self.judgments(engine), [(NIGHT_DAY, True, NIGHT_LONG), (NIGHT_MORNING, True, NIGHT_LONG)])

    def test_a_friday_night_position_leaves_on_saturday_morning(self) -> None:
        friday, saturday, sunday, monday = "2026-11-06", "2026-11-07", "2026-11-08", "2026-11-09"
        runner = night_signal("long", NIGHT_LONG)
        with self.bot(runner) as engine:
            self.enter(engine, day=friday)
            self.assertEqual(self.tick(engine, "04:49", saturday).action, "holding")
            exited = self.tick(engine, "04:50", saturday)
            self.assertEqual((exited.action, exited.reason, exited.detail["entry_trading_date"]), ("exited", "strategy_exit", friday))
            # 週末不判斷；週一 15:00 才是下一次。
            for day, clock in ((saturday, "15:00"), (sunday, "15:00"), (monday, "14:59")):
                self.assertEqual(self.tick(engine, clock, day).action, "idle", (day, clock))
            self.assertEqual(self.judgments(engine), [(friday, True, NIGHT_LONG)])
        # 週六清晨沒醒著：週末沒有盤，要到週一 08:45 日盤開盤才出得了場。
        with self.bot(runner) as engine:
            self.enter(engine, day=friday)
            asked = len(self.market.quotes)
            for day, clock in ((saturday, "05:00"), (saturday, "10:00"), (saturday, "16:00"), (sunday, "20:00"), (monday, "02:00"), (monday, "08:44")):
                result = self.tick(engine, clock, day)
                self.assertEqual((result.action, result.reason), ("holding", "market_closed"), (day, clock))
            self.assertEqual(len(self.market.quotes), asked)
            late = self.tick(engine, "08:45", monday)
            self.assertEqual((late.action, late.reason, late.detail["entry_trading_date"]), ("exited", "late_exit", friday))

    def test_an_outage_while_holding_only_delays_the_exit(self) -> None:
        engine = self.engine(night_signal("long", NIGHT_LONG))
        self.enter(engine)
        self.market.fail = "market_service_timeout"
        for clock in ("04:50", "04:51"):
            result = self.tick(engine, clock, NIGHT_MORNING)
            self.assertEqual((result.action, result.reason), ("skipped", "quote_unavailable:market_service_timeout"), clock)
        self.market.fail = None
        exited = self.tick(engine, "04:52", NIGHT_MORNING)
        self.assertEqual((exited.action, exited.reason), ("exited", "strategy_exit"))
        self.assertEqual([(item["payload"]["reason"], item["payload"]["phase"]) for item in engine.book.events(kind="skip")], [("quote_unavailable:market_service_timeout", "holding")])


class NightSessionWindowAndSettingsTest(NightFixture):
    def test_the_entry_window_is_the_first_ten_minutes_of_the_night_session(self) -> None:
        self.publish()
        runner = night_signal("long", NIGHT_LONG)
        # 時段外連檔都不看、訊號也不問：(時間, 結果, 這一次問了幾次訊號)
        for clock, expected, asked in (("14:59:59", "idle", 0), ("15:00:00", "entered", 1), ("15:09:59", "entered", 1), ("15:10:00", "flat", 0)):
            with self.bot(runner) as engine:
                self.now = datetime.fromisoformat(f"{NIGHT_DAY}T{clock}").replace(tzinfo=TAIPEI)
                before = len(runner.calls)
                self.assertEqual(engine.tick(self.now).action, expected, clock)
                self.assertEqual(len(runner.calls) - before, asked, clock)
        strategy = load_strategy(self.config, self.calendar)
        opens, closes = strategy.entry_window(date(2026, 11, 10))
        self.assertEqual((opens.isoformat(), closes.isoformat()), ("2026-11-10T15:00:00+08:00", "2026-11-10T15:10:00+08:00"))
        # 沒有另外指定時，檔在 repo 的行情資料夾下（主機上是舊 Paper 的那一份，唯讀），訊號程式最多等 170 秒。
        self.assertEqual(strategy.evidence_dir, ROOT / "workspace" / "data" / "market" / "session-evidence")
        with mock.patch.object(signal_runtime.subprocess, "run", side_effect=subprocess.TimeoutExpired(cmd="backtest", timeout=170)) as run:
            self.assertEqual(night_session.run_night_signal(["signal"]), (124, ""))
        self.assertEqual(run.call_args.args[0], [sys.executable, "-B", str(ROOT / "tools" / "backtest" / "bin" / "backtest.py"), "signal"])
        self.assertEqual((run.call_args.kwargs["timeout"], run.call_args.kwargs["cwd"]), (170, ROOT))

    def test_a_late_wake_records_a_missed_night_and_never_opens(self) -> None:
        self.publish()
        runner = night_signal("long", NIGHT_LONG)
        engine = self.engine(runner)
        result = self.tick(engine, "15:10")
        self.assertEqual((result.action, result.reason), ("flat", "outside_entry_minute"))
        for clock in ("15:11", "20:00"):
            self.assertEqual(self.tick(engine, clock).action, "idle", clock)
        self.assertEqual(self.tick(engine, "03:00", NIGHT_MORNING).action, "idle")
        self.assertEqual((runner.calls, self.market.quotes, self.judgments(engine)), ([], [], [(NIGHT_DAY, False, "outside_entry_minute")]))

    def test_a_decision_that_finishes_after_the_window_does_not_open(self) -> None:
        path = self.publish()
        runner = night_signal("long", NIGHT_LONG)
        with self.bot(runner) as engine:
            self.now = at("15:09", NIGHT_DAY)
            self.finished_at = self.now + timedelta(seconds=54)  # 15:09:59：還在時段內
            self.assertEqual(engine.tick(self.now).action, "entered")
        with self.bot(runner) as engine:
            self.now = at("15:09", NIGHT_DAY)
            self.finished_at = self.now + timedelta(seconds=55)  # 15:10:00：訊號程式跑太久，時段已過
            result = engine.tick(self.now)
            self.assertEqual((result.action, result.reason), ("flat", "outside_entry_minute"))
            judgment = engine.book.events(kind="judgment")[0]["payload"]
            self.assertEqual((judgment["entered"], judgment["signal"], judgment["evidence"]), (False, "long", night_judgment(path, "long", NIGHT_LONG)))
            self.assertIsNone(engine.book.position())

    def test_a_quote_that_fails_inside_the_window_is_tried_again(self) -> None:
        self.publish()
        runner = night_signal("long", NIGHT_LONG)
        engine = self.engine(runner)
        self.market.fail = "quote_stale"
        first = self.tick(engine, "15:01")
        self.assertEqual((first.action, first.reason), ("skipped", "quote_unavailable:quote_stale"))
        self.market.fail = None
        self.assertEqual((self.tick(engine, "15:02").action, len(runner.calls)), ("entered", 2))
        engine.book.close()
        # 一直沒有報價：時段過了就是當天空手，沒有部位。
        with self.bot(runner) as engine:
            self.market.fail = "quote_stale"
            self.assertEqual(self.tick(engine, "15:09").action, "skipped")
            closed = self.tick(engine, "15:10")
            self.assertEqual((closed.action, closed.reason), ("flat", "quote_unavailable:quote_stale"))
            self.assertIsNone(engine.book.position())

    def test_the_stop_file_and_days_without_a_market(self) -> None:
        self.publish()
        runner = night_signal("long", NIGHT_LONG)
        engine = self.engine(runner)
        (self.state / "STOP").write_text("", encoding="utf-8")
        self.assertEqual(self.tick(engine, "15:00").reason, "stopped_by_owner")
        (self.state / "STOP").unlink()
        self.assertEqual(self.tick(engine, "15:01").action, "idle")  # 今天已經定案
        # 已經持有的照常出場。
        self.publish(NIGHT_MORNING)
        self.assertEqual(self.tick(engine, "15:00", NIGHT_MORNING).action, "entered")
        (self.state / "STOP").write_text("", encoding="utf-8")
        self.assertEqual(self.tick(engine, "04:50", "2026-11-12").reason, "strategy_exit")
        # 週六與休市日（12/25）不判斷；沒有休市表的年份記一筆當天不做。
        for day, expected in (("2026-11-14", "not_trading_day"), ("2026-12-25", "not_trading_day"), ("2028-01-03", "calendar_unknown")):
            self.assertEqual(self.tick(engine, "15:00", day).reason, expected, day)
        self.assertEqual(len(runner.calls), 1)

    def test_night_settings_are_checked_when_the_bot_starts(self) -> None:
        entries = f"  entry_signals:\n    long: {NIGHT_LONG}\n    short: {NIGHT_SHORT}\n"
        for old, new in [
            # 進場要在夜盤開盤之後，而且整個時段在同一個日曆日；出場要在隔天清晨夜盤收盤之前。
            ('entry_time: "15:00"', 'entry_time: "14:59"'),
            ('entry_time: "15:00"', 'entry_time: "08:47"'),
            ('entry_time: "15:00"', 'entry_time: "23:51"'),
            ('entry_time: "15:00"', "entry_time: 15:00"),  # 沒加引號會被 YAML 讀成一個數字
            ('entry_time: "15:00"', 'entry_hour: "15:00"'),
            ('exit_time: "04:50"', 'exit_time: "05:00"'),
            ('exit_time: "04:50"', 'exit_time: "13:43"'),
            ('exit_time: "04:50"', 'exit_time: "4h50"'),
            ('  exit_time: "04:50"\n', ""),
            ("entry_grace_seconds: 600", "entry_grace_seconds: 601"),
            ("entry_grace_seconds: 600", "entry_grace_seconds: 0"),
            (f"  signal_config: {NIGHT_SIGNAL_CONFIG}\n", ""),
            (entries, ""),
            (entries, "  entry_signals:\n    flat: regime_cash\n"),
            (entries, "  entry_signals:\n    long: Not A Code\n"),
            # 沒有這個版本的凍結策略檔，就不知道哪些市場狀態可以進場。
            ("strategy_version: 0.2.0", "strategy_version: 0.9.9"),
        ]:
            with self.assertRaises(ConfigError, msg=new) as caught:
                load_strategy(self.rewritten(old, new), self.calendar)
            self.assertEqual(caught.exception.code, "bot_config_invalid", new)
        # 邊界上的值可以用。
        for old, new, window in [
            ('entry_time: "15:00"', 'entry_time: "23:49"', ("23:49:00", "23:59:00")),
            ("entry_grace_seconds: 600", "entry_grace_seconds: 1", ("15:00:00", "15:00:01")),
            ('exit_time: "04:50"', 'exit_time: "04:59"', ("15:00:00", "15:10:00")),
            ('exit_time: "04:50"', 'exit_time: "00:00"', ("15:00:00", "15:10:00")),
        ]:
            opens, closes = load_strategy(self.rewritten(old, new), self.calendar).entry_window(date(2026, 11, 10))
            self.assertEqual((f"{opens:%H:%M:%S}", f"{closes:%H:%M:%S}", closes.date()), (*window, date(2026, 11, 10)), new)
        # 只做其中一個方向也可以：另一個方向的答案就不是設定檔寫明的那一組。
        self.config = self.rewritten(entries, f"  entry_signals:\n    long: {NIGHT_LONG}\n")
        self.publish()
        self.assertEqual(self.judge(night_signal("long", NIGHT_LONG))[0].action, "entered")
        self.assertEqual(self.judge(night_signal("short", NIGHT_SHORT))[0].reason, "signal_invalid")

    def test_the_night_bot_follows_its_frozen_strategy_version(self) -> None:
        import yaml

        listing = yaml.safe_load((ROOT / "rules" / "paper-roster.yaml").read_text(encoding="utf-8"))
        listed, each = {item["strategy_id"]: item for item in listing["strategies"]}[NIGHT_ID], listing["per_strategy"]
        sessions = json.loads((ROOT / "rules" / "product-specs" / "tmf-1.0.0.json").read_text(encoding="utf-8"))["trading_sessions"]
        config = self.config
        settings = config.plugin_settings
        frozen = yaml.safe_load((ROOT / "strategies" / "library" / NIGHT_ID / f"{config.strategy_version}.yaml").read_text(encoding="utf-8"))["candidate"]
        self.assertEqual((config.name, config.plugin, config.strategy_id, config.strategy_version), ("night-price-shock", "night_session", NIGHT_ID, listed["version"]))
        self.assertEqual((listed["entry"], frozen["strategy_id"], frozen["version"], frozen["market"]["product"]), ("night_signal", NIGHT_ID, config.strategy_version, config.product))
        # 訊號設定就是名單上舊 Paper 用的那一份；它是日盤的訊號、夜盤執行，數字和凍結版本的參數相同。
        self.assertEqual((settings["signal_config"], listed["signal_config"]), (NIGHT_SIGNAL_CONFIG, NIGHT_SIGNAL_CONFIG))
        signal_config = yaml.safe_load((ROOT / NIGHT_SIGNAL_CONFIG).read_text(encoding="utf-8"))
        self.assertEqual((signal_config["session"], signal_config["execution_session"], frozen["market"]["signal_session"], frozen["market"]["execution_session"]), ("day", "night", "day", "night"))
        for name in ("reference_observations", "shock_percentile", "atr_lookback", "minimum_true_range_atr_ratio", "minimum_trading_days_to_expiry"):
            self.assertEqual(signal_config[name], frozen["parameters"][name], name)
        # 兩個方向都做，原因碼是訊號程式寫死的那兩個；可以進場的市場狀態照凍結版本，名單上舊 Paper 也只收 Bull。
        self.assertEqual(settings["entry_signals"], {"long": NIGHT_LONG, "short": NIGHT_SHORT})
        strategy = load_strategy(config, self.calendar)
        applicable = frozen["regime_eligibility"]["applicable"]
        self.assertEqual(strategy.eligibility.applicable, tuple((item["direction"], tuple(item["volatility"]), tuple(item["allowed_positions"])) for item in applicable))
        self.assertEqual((strategy.eligibility.applicable, listed["held_regimes"]), ((("Bull", ("Normal", "High"), ("long", "short")),), ["Bull"]))
        # 每個策略最多 1 口、計畫損失最多 4,000：名單上寫的上限，bot 的設定不能比它寬。
        self.assertEqual((config.maximum_contracts, config.maximum_planned_loss_twd), (each["maximum_contracts"], each["maximum_planned_loss_twd"]))
        self.assertLessEqual(config.protective_stop_points * config.fill.point_value_twd, config.maximum_planned_loss_twd)
        # 凍結規則：15:00 夜盤開盤進場、隔天 05:00 收盤歸零。停損距離與提早平倉的時間照舊 Paper 給夜盤那一筆的。
        self.assertEqual((settings["entry_time"], sessions["night"]), ("15:00", "15:00-05:00"))
        old_paper = (ROOT / "tools" / "ops" / "lib" / "daily_release.py").read_text(encoding="utf-8")
        self.assertIn(f'"stop_distance_points": {float(config.protective_stop_points)}', old_paper)
        self.assertIn(f'"night_primary_flat_time": "{settings["exit_time"]}"', old_paper)
        self.assertFalse(getattr(strategy, "holds_overnight", False))  # 只抱一盤，不記「還持有」
        # 外掛認的答案種類，就是訊號程式給夜盤執行寫死的那兩個字串。
        program = (ROOT / "tools" / "backtest" / "bin" / "backtest.py").read_text(encoding="utf-8")
        for constant in (NIGHT_EFFECTIVE_SESSION, NIGHT_CONTRACT_RULE, NIGHT_LONG, NIGHT_SHORT):
            self.assertIn(f'"{constant}"', program, constant)
        self.assertEqual((night_session._EFFECTIVE_SESSION, night_session._CONTRACT_RULE), (NIGHT_EFFECTIVE_SESSION, NIGHT_CONTRACT_RULE))

    def test_the_cli_runs_the_night_bot(self) -> None:
        script = str(ROOT / "tools" / "bot" / "bin" / "bot.py")
        environment = {**os.environ, "AIQL_BOT_MARKET_SOCKET": str(self.state / "no-market.sock")}
        # 進場時段之前只是等；時段過了才醒就記一筆當天沒進場。這兩種都不看檔，結果不看這台機器上有沒有行情資料。
        for now, expected in (
            ("2026-11-10T14:59:05", ("idle", "waiting", [])),
            ("2026-11-10T15:10:05", ("flat", "outside_entry_minute", ["judgment"])),
            ("2026-11-14T15:00:05", ("idle", "not_trading_day", [])),
        ):
            command = [sys.executable, "-B", script, "tick", "--config", str(NIGHT_CONFIG), "--state-dir", str(self.state / "night"), "--now", now, "--dry-run"]
            stdout = subprocess.run(command, capture_output=True, text=True, check=True, env=environment).stdout
            data = json.loads(stdout.strip().splitlines()[-1])["data"]
            self.assertEqual((data["name"], data["order_effect"], data["broker_order_created"]), ("night-price-shock", "none", False))
            self.assertEqual((data["result"]["action"], data["result"]["reason"], [item["kind"] for item in data["would_record"]]), expected, now)


class AfterMidnight:
    """只為了走引擎：凌晨 01:00 起兩分鐘內進場做多，自己不出場。現有的外掛都不在午夜之後進場。"""

    def entry_window(self, day: date) -> tuple[datetime, datetime]:
        opens = datetime.combine(day, time(1, 0), tzinfo=TAIPEI)
        return opens, opens + timedelta(minutes=2)

    def decide_entry(self, now: datetime, market) -> EntryDecision:
        return EntryDecision("long", "test_long", delivery_month="202611")

    def exit_reason(self, now: datetime, position: Position) -> str | None:
        return None


class SessionDayTest(MultiDayFixture):
    """夜盤跨過午夜仍是同一盤：清晨 05:00 收盤前的那一段，算在它開盤的那一個日曆日。"""

    def test_the_session_day_changes_at_the_morning_close(self) -> None:
        for moment, expected in (
            ("2026-11-10T08:45:00", "2026-11-10"), ("2026-11-10T15:00:00", "2026-11-10"), ("2026-11-10T23:59:59", "2026-11-10"),
            ("2026-11-11T00:00:00", "2026-11-10"), ("2026-11-11T04:59:59", "2026-11-10"), ("2026-11-11T05:00:00", "2026-11-11"), ("2026-11-11T08:45:00", "2026-11-11"),
            # 週六清晨是週五開的夜盤；跨月、跨年也一樣。
            ("2026-11-14T03:00:00", "2026-11-13"), ("2026-12-01T02:00:00", "2026-11-30"), ("2027-01-01T04:00:00", "2026-12-31"),
        ):
            self.assertEqual(session_day(datetime.fromisoformat(moment).replace(tzinfo=TAIPEI)).isoformat(), expected, moment)

    def test_a_day_session_entry_keeps_its_session_extremes_through_that_night(self) -> None:
        runner = held_signal("long", "signal_long")
        # T1 在 11/10 08:47 進場（當盤最低 26950、停損 26623）。當晚夜盤到隔天清晨 05:00 前創的新低都算進場後發生的；
        # 隔天日盤起，當盤最低和進場那一刻的不能比，只看成交價。
        for day, clock, seen in ((T1_DAY, "20:00", "session_low"), (T1_DAY, "23:59", "session_low"), ("2026-11-11", "00:00", "session_low"), ("2026-11-11", "04:59", "session_low"), ("2026-11-11", "08:45", None)):
            with tempfile.TemporaryDirectory() as folder:
                self.state, self.market.last, self.market.low = Path(folder), 27000.0, 26950.0
                engine = self.engine(runner)
                self.assertEqual(self.tick(engine, "08:47").detail["stop_price"], 26623.0)
                self.market.last, self.market.low = 26900.0, 26600.0
                result = self.tick(engine, clock, day)
                if seen is None:
                    self.assertEqual(result.action, "holding", (day, clock))
                else:
                    self.assertEqual((result.reason, result.detail["stop_seen_by"], result.detail["fill_price"]), ("protective_stop", seen, 26621.0), (day, clock))
                engine.book.close()

    def test_an_entry_after_midnight_belongs_to_the_session_that_opened_the_evening_before(self) -> None:
        # 11/11（三）凌晨 01:00 進場：那是 11/10 開的夜盤。同一盤到 05:00 收盤前創的新低算進場後發生的；
        # 當天的日盤與 15:00 開的夜盤是之後的盤，它們的當盤最低和進場那一刻的不能比，只看成交價。
        morning = "2026-11-11"
        for clock, seen in (("01:30", "session_low"), ("04:59", "session_low"), ("08:45", None), ("15:00", None), ("23:59", None)):
            with tempfile.TemporaryDirectory() as folder:
                self.state, self.market.last, self.market.low = Path(folder), 27000.0, 26950.0
                book = Book(self.state / "book.sqlite")
                engine = Engine(self.config, book, self.market, AfterMidnight(), self.calendar, self.state, clock=lambda: self.now)
                entered = self.tick(engine, "01:00", morning)
                self.assertEqual((entered.action, entered.detail["stop_price"], book.position().trading_date), ("entered", 26623.0, morning))
                self.market.last, self.market.low = 26900.0, 26600.0
                result = self.tick(engine, clock, morning)
                if seen is None:
                    self.assertEqual(result.action, "holding", clock)
                else:
                    self.assertEqual((result.reason, result.detail["stop_seen_by"], result.detail["fill_price"]), ("protective_stop", seen, 26621.0), clock)
                book.close()


def third_wednesday(year: int, month: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(2 - first.weekday()) % 7 + 14)


def month_after(month: str) -> str:
    index = int(month[:4]) * 12 + int(month[4:])
    return f"{index // 12}{index % 12 + 1:02d}"


def listed_months(day: date) -> tuple[str, str]:
    """日線資料裡這一天日盤成交的近月與次月：到當月第三個週三（最後交易日）為止是當月，之後是下個月。"""
    near = f"{day.year}{day.month:02d}"
    if day > third_wednesday(day.year, day.month):
        near = month_after(near)
    return near, month_after(near)


def tmf_code(month: str) -> str:
    """永豐的契約代號：月份是 A 到 L，年份只留最後一碼（202611 是 TMFK6）。"""
    return f"TMF{'ABCDEFGHIJKL'[int(month[4:]) - 1]}{month[3]}"


def trending_rows(days: list[str], *, daily_change: float = 0.0015, last_close: float = 27000.0) -> list[dict]:
    """合成的 TMF 日線，每天近月與次月各一筆：收盤每天漲 daily_change，最後一天收在 last_close 附近。

    收盤另外上下擺一點，擺幅每 20 天換一次（0.02%、0.04%、0.06%），最後 20 天是最大的那一種：最後幾天的
    20 日波動因此在過去一年的高檔，不會是 Low。開盤離收盤 0.1% 到 0.3%，日內報酬的 85 百分位在 0.3% 附近。
    """
    rows = []
    for number, day in enumerate(days):
        back = len(days) - 1 - number
        swing = (0.0006, 0.0002, 0.0004)[(back // 20) % 3] * (1 if number % 2 else -1)
        close = round(last_close * (1 + daily_change) ** -back * (1 + swing), 1)
        open_price = round(close * (1 + (0.001, 0.002, 0.003)[number % 3] * (1 if number % 2 else -1)), 1)
        for contract, volume in zip(listed_months(date.fromisoformat(day)), (1000, 100)):
            rows.append({
                "date": day, "contract_date": contract, "trading_session": "position", "open": open_price, "max": max(open_price, close) + 5.0,
                "min": min(open_price, close) - 5.0, "close": close, "volume": volume, "settlement_price": close, "open_interest": 5000,
            })
    return rows


def session_kbars(day: str, opening: float, closing: float, *, every: int = 1, volume: int = 20) -> dict[str, list]:
    """永豐回的日盤一分鐘 K 棒：08:46 到 13:45 每分鐘結束時各一根，共 300 根，價格從 opening 直線走到 closing。

    every 大於 1 是只有零星成交的次月（每 every 分鐘一根）。永豐的時間戳是把台北的鐘面時間當成 UTC 算出來的奈秒數。
    """
    first = datetime.fromisoformat(f"{day}T08:46:00").replace(tzinfo=timezone.utc)
    bars: dict[str, list] = {name: [] for name in ("ts", "Open", "High", "Low", "Close", "Volume", "Amount")}
    for index in range(0, 300, every):
        start, end = (round(opening + (closing - opening) * step / 300, 1) for step in (index, index + 1))
        bars["ts"].append(int((first + timedelta(minutes=index)).timestamp()) * 1_000_000_000)
        bars["Open"].append(start)
        bars["High"].append(max(start, end) + 1.0)
        bars["Low"].append(min(start, end) - 1.0)
        bars["Close"].append(end)
        bars["Volume"].append(volume)
        bars["Amount"].append(volume * end)
    return bars


class NightWithTheRealProgramsTest(RealSignalProgramFixture):
    """夜盤價格衝擊的外掛配上真的訊號程式（`backtest signal`）與真的日盤 K 棒擷取指令（`market session-evidence`）。

    舊 Paper 每天 15:00 用那一支擷取指令抓當天的日盤 K 棒寫成檔，bot 讀那一份檔。這裡 TMF 日線與永豐回的
    一分鐘 K 棒是合成的，登入永豐那一步換成假的；擷取指令照平常的方式整理、檢查並寫檔，訊號程式照平常的
    方式讀日線與那一份檔。
    """

    def setUp(self) -> None:
        super().setUp()
        from tools.market.bin import market as market_tool

        self.market_tool = market_tool
        self.config = load_config(NIGHT_CONFIG)
        self.runtime_root = Path(self.tmp.name) / "runtime"
        self.data_root = self.runtime_root / "workspace" / "data" / "market"
        self.store = self.data_root / "finmind" / "TaiwanFuturesDaily"
        self.evidence_dir = self.data_root / "session-evidence"
        self.evidence_dir.mkdir(parents=True)
        # 擷取指令要一份准許唯讀登入永豐行情的任務 Context。
        self.context = self.runtime_root / "workspace" / "context.yaml"
        self.context.write_text(
            "status: active\nrealtime_market_data:\n  source: sinopac_shioaji\n  environment: production_market_data\n"
            "  read_only_login_approved: true\n  account_queries: false\n  trading: false\n  subscribe_trade: false\n",
            encoding="utf-8",
        )
        self.market.codes["202701"] = "TMFA7"
        self.publish_days(NIGHT_DAY)

    def publish_days(self, as_of: str, **shape: float) -> None:
        """到 as_of 前一個平日為止的 340 天日線；as_of 當天的日盤只在擷取檔裡。"""
        previous = date.fromisoformat(as_of) - timedelta(days=1)
        while previous.weekday() >= 5:
            previous -= timedelta(days=1)
        self.days = weekdays_through(previous.isoformat(), 340)
        self.publish("TMF", trending_rows(self.days, **shape))

    def capture(self, opening: float, closing: float, day: str = NIGHT_DAY, *, rehearsal: bool = False, fail: bool = False) -> tuple[Path, int]:
        """照舊 Paper 15:00 的做法抓 day 的日盤 K 棒：近月從 opening 走到 closing。回傳（檔, 擷取指令的 exit code）。"""
        near = self.calendar.front_delivery_month(date.fromisoformat(day))
        months = (near, month_after(near))
        contracts = {tmf_code(month): SimpleNamespace(code=tmf_code(month), delivery_month=month, delivery_date="") for month in months}
        bars = {tmf_code(near): session_kbars(day, opening, closing), tmf_code(months[1]): session_kbars(day, opening + 30.0, closing + 30.0, every=10, volume=1)}

        def kbars(contract, **_):
            if fail:
                raise TimeoutError("kbars request timed out")
            return bars[contract.code]

        api = SimpleNamespace(Contracts=SimpleNamespace(Futures=SimpleNamespace(TMF=SimpleNamespace(**contracts))), kbars=kbars)

        @contextlib.contextmanager
        def session():
            yield api, "1.2.8"

        path = self.evidence_dir / f"tmf-{day}-{NIGHT_RELEASE}.json"
        arguments = [
            "session-evidence", "--product", "TMF", "--near-contract", tmf_code(near), "--next-contract", tmf_code(months[1]), "--date", day,
            "--max-attempts", "1", "--retry-interval-seconds", "0", "--context", str(self.context), "--output", str(path),
        ]
        tool, out = self.market_tool, io.StringIO()
        with mock.patch.object(tool, "REPOSITORY_ROOT", self.runtime_root), mock.patch.object(tool, "DATA_ROOT", self.data_root), mock.patch.object(
            tool, "realtime_market_session", session
        ), mock.patch.object(tool, "current_time", lambda: at("15:00", day)), mock.patch.object(
            sys, "argv", ["market.py", *arguments, *(["--allow-historical-rehearsal"] if rehearsal else [])]
        ), contextlib.redirect_stdout(out):
            code = tool.main()
        return path, code

    def program(self, arguments: list[str]) -> tuple[int, str]:
        with mock.patch.object(self.backtest, "SESSION_EVIDENCE_ROOT", self.evidence_dir):
            return super().program(arguments)

    def engine(self, runner, *, dry_run: bool = False) -> Engine:
        book = Book(self.state / "book.sqlite", dry_run=dry_run)
        self.addCleanup(book.close)
        strategy = load_strategy(self.config, self.calendar, signal_runner=runner, evidence_dir=self.evidence_dir)
        return Engine(self.config, book, self.market, strategy, self.calendar, self.state, clock=lambda: self.finished_at or self.now)

    def judge(self, day: str = NIGHT_DAY, runner=None):
        """在一個全新的 bot 上跑 15:01 那一次判斷；回傳結果與當天的判斷紀錄（還沒定案就是 None）。"""
        with tempfile.TemporaryDirectory() as folder:
            self.state = Path(folder)
            engine = self.engine(runner or self.program)
            result = BotFixture.tick(self, engine, "15:01", day)
            judgments = engine.book.events(kind="judgment")
            engine.book.close()
        return result, judgments[0]["payload"] if judgments else None

    def test_a_day_session_that_fell_two_percent_in_a_rising_market_opens_a_long_that_night(self) -> None:
        path, code = self.capture(27000.0, 26460.0)
        self.assertEqual(code, 0)
        result, judgment = self.judge()
        self.assertEqual((result.action, result.reason), ("entered", NIGHT_LONG))
        self.assertEqual(
            (result.detail["side"], result.detail["contract"], result.detail["delivery_month"], result.detail["fill_price"], result.detail["stop_price"]),
            ("long", "TMFK6", "202611", 27003.0, 26619.0),
        )
        evidence = dict(judgment["evidence"])
        # 日盤從 27000 跌到 26460 是 -2%；過去 126 個合格日盤裡，日內報酬的 85 百分位是 0.3% 上下；當天的真實波幅是前 20 天平均的好幾倍。
        self.assertAlmostEqual(evidence.pop("intraday_return"), -0.02)
        self.assertAlmostEqual(evidence.pop("shock_boundary"), 0.003, places=4)
        self.assertGreater(evidence.pop("true_range_atr_ratio"), 4.0)
        self.assertEqual(
            evidence,
            {
                "front_delivery_month": "202611", "session_evidence": path.name, "session_evidence_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "raw_signal": "long", "decision_reason": NIGHT_LONG, "signal_near_contract": "202611",
                # 訊號程式自己照 TMF 日線算的市場狀態，算到當天收盤：每天漲 0.15% 是 Bull，當天的大跌讓 20 日波動到了高檔。
                "regime_direction": "Bull", "regime_volatility": "High", "regime_applicable": True,
                "signal_contract_eligible": True, "shock_triggered": True, "true_range_filter_passed": True,
            },
        )
        self.assertEqual(self.calls, [night_arguments(NIGHT_DAY, path)])
        self.assertEqual(self.market.quotes, [("TMF", "202611", 60)])
        # 擷取指令寫的檔：不是換版演練的、當天的、TMF 的，近月有完整的 300 根。
        written = json.loads(path.read_text(encoding="utf-8"))
        near = written["data"]["contracts"][0]
        self.assertEqual((written["status"], written["data"]["historical_rehearsal"], written["data"]["date"], written["data"]["product"]), ("ok", False, NIGHT_DAY, "TMF"))
        self.assertEqual((near["delivery_month"], near["bar_count"], near["bar_coverage"], near["open"], near["close"]), ("202611", 300, "complete", 27000.0, 26460.0))

    def test_a_day_session_that_rose_two_percent_opens_a_short(self) -> None:
        self.capture(27000.0, 27540.0)
        result, judgment = self.judge()
        self.assertEqual((result.action, result.reason, result.detail["side"], result.detail["fill_price"], result.detail["stop_price"]), ("entered", NIGHT_SHORT, "short", 26997.0, 27381.0))
        evidence = judgment["evidence"]
        self.assertAlmostEqual(evidence["intraday_return"], 0.02)
        self.assertEqual((evidence["raw_signal"], evidence["regime_direction"], evidence["regime_volatility"], evidence["regime_applicable"]), ("short", "Bull", "High", True))

    def test_the_real_reasons_for_a_flat_night_reach_the_book(self) -> None:
        # 日盤只跌 0.1%：不到衝擊門檻。
        path, _ = self.capture(27040.0, 27013.0)
        result, judgment = self.judge()
        self.assertEqual((result.action, result.reason), ("flat", "shock_below_threshold_cash"))
        evidence = judgment["evidence"]
        self.assertEqual((evidence["raw_signal"], evidence["regime_direction"], evidence["regime_applicable"], evidence["shock_triggered"]), ("flat", "Bull", True, False))
        self.assertIn(evidence["regime_volatility"], ("Normal", "High"))
        self.assertLess(abs(evidence["intraday_return"]), evidence["shock_boundary"])
        # 盤整的市場（日線不漲不跌）：日盤大跌 2% 也不進場。
        path.unlink()
        self.publish_days(NIGHT_DAY, daily_change=0.0)
        self.capture(27000.0, 26460.0)
        result, judgment = self.judge()
        self.assertEqual((result.action, result.reason), ("flat", "regime_cash"))
        self.assertEqual((judgment["evidence"]["regime_direction"], judgment["evidence"]["regime_applicable"], judgment["evidence"]["shock_triggered"]), ("Sideway", False, True))
        # 11/16（一）離結算日 11/18 只剩 2 個交易日：到期太近，大跌也不進場。
        self.publish_days("2026-11-16")
        self.capture(27000.0, 26460.0, "2026-11-16")
        result, judgment = self.judge("2026-11-16")
        self.assertEqual((result.action, result.reason), ("flat", "signal_contract_ineligible_cash"))
        self.assertEqual((judgment["evidence"]["signal_near_contract"], judgment["evidence"]["signal_contract_eligible"]), ("202611", False))
        # 再前一個交易日 11/13（五）還有 3 個交易日，可以進場。
        self.publish_days("2026-11-13")
        self.capture(27000.0, 26460.0, "2026-11-13")
        self.assertEqual(self.judge("2026-11-13")[0].action, "entered")
        self.assertEqual(self.market.quotes, [("TMF", "202611", 60)])

    def test_on_the_settlement_day_the_night_trade_is_in_the_next_month(self) -> None:
        # 11/18 是 11 月契約的最後交易日：日盤收完，舊 Paper 15:00 抓的近月已經是 12 月，當晚夜盤交易的也是 12 月。
        day = "2026-11-18"
        self.publish_days(day)
        path, code = self.capture(27000.0, 26460.0, day)
        written = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual((code, [item["delivery_month"] for item in written["data"]["contracts"]]), (0, ["202612", "202701"]))
        result, judgment = self.judge(day)
        self.assertEqual((result.action, result.reason, result.detail["contract"], result.detail["delivery_month"]), ("entered", NIGHT_LONG, "TMFL6", "202612"))
        self.assertEqual((judgment["evidence"]["signal_near_contract"], judgment["evidence"]["front_delivery_month"]), ("202612", "202612"))
        self.assertEqual(self.market.quotes, [("TMF", "202612", 60)])

    def test_a_rehearsal_capture_or_a_failed_capture_is_never_used(self) -> None:
        # 換版的夜盤演練抓的那一份：內容一樣是當天的日盤，但標了演練。舊 Paper 不拿它進場，bot 也不拿。
        path, code = self.capture(27000.0, 26460.0, rehearsal=True)
        self.assertEqual((code, json.loads(path.read_text(encoding="utf-8"))["data"]["historical_rehearsal"]), (0, True))
        result, judgment = self.judge()
        self.assertEqual((result.action, result.reason, judgment, self.calls), ("skipped", "session_evidence_not_ready", None, []))
        # 擷取失敗（向永豐要 K 棒逾時）：擷取指令在同一個位置留下的是錯誤回應，不是日盤 K 棒。
        path.unlink()
        path, code = self.capture(27000.0, 26460.0, fail=True)
        written = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual((code != 0, written["status"], written["error"]["code"]), (True, "error", "day_session_evidence_unavailable"))
        result, judgment = self.judge()
        self.assertEqual((result.action, result.reason, judgment, self.calls), ("skipped", "session_evidence_not_ready", None, []))
        # 舊 Paper 刪掉重抓成功之後，下一分鐘就用得上。
        path.unlink()
        self.capture(27000.0, 26460.0)
        self.assertEqual(self.judge()[0].action, "entered")

    def test_a_file_replaced_while_the_signal_program_runs_is_asked_again(self) -> None:
        path, _ = self.capture(27000.0, 26460.0)
        replaced = []

        def runner(arguments: list[str]) -> tuple[int, str]:
            # 第一次：bot 看過之後、訊號程式讀之前，舊 Paper 把檔刪掉重抓（這一次日盤是漲 2%）。
            if not replaced:
                path.unlink()
                replaced.append(self.capture(27000.0, 27540.0))
            return self.program(arguments)

        with tempfile.TemporaryDirectory() as folder:
            self.state = Path(folder)
            engine = self.engine(runner)
            first = BotFixture.tick(self, engine, "15:01", NIGHT_DAY)
            # 訊號程式照新的那一份答了放空，但它讀的不是 bot 看過的那一份：這個答案不用。
            self.assertEqual((first.action, first.reason, engine.book.events(kind="judgment"), self.market.quotes), ("skipped", "session_evidence_changed", [], []))
            second = BotFixture.tick(self, engine, "15:02", NIGHT_DAY)
            self.assertEqual((second.action, second.reason, second.detail["side"]), ("entered", NIGHT_SHORT, "short"))
            self.assertEqual(engine.book.events(kind="judgment")[0]["payload"]["evidence"]["session_evidence_sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
            engine.book.close()

    def test_a_file_the_signal_program_rejects_is_named(self) -> None:
        path, _ = self.capture(27000.0, 26460.0)
        written = json.loads(path.read_text(encoding="utf-8"))
        # 少了一根 K 棒卻沒有重算雜湊（檔寫到一半被讀到時可能的樣子之一）：訊號程式自己驗出來，時段內下一分鐘再問。
        written["data"]["contracts"][0]["bars"].pop(150)
        path.write_text(json.dumps(written), encoding="utf-8")
        result, judgment = self.judge()
        self.assertEqual((result.action, judgment), ("skipped", None))
        self.assertIn(result.reason, night_session._EVIDENCE_NOT_READY)
        # 檔不在訊號程式認的那個資料夾下：再問也一樣，當天定案。
        elsewhere = Path(self.tmp.name) / "elsewhere"
        elsewhere.mkdir()
        path.unlink()
        good, _ = self.capture(27000.0, 26460.0)
        (elsewhere / good.name).write_bytes(good.read_bytes())
        governed, self.evidence_dir = self.evidence_dir, elsewhere
        with tempfile.TemporaryDirectory() as folder:
            self.state = Path(folder)
            engine = self.engine(lambda arguments: RealSignalProgramFixture.program(self, arguments))
            with mock.patch.object(self.backtest, "SESSION_EVIDENCE_ROOT", governed):
                result = BotFixture.tick(self, engine, "15:01", NIGHT_DAY)
            self.assertEqual((result.action, result.reason), ("flat", "signal_failed:operational_session_evidence_path_invalid"))
            engine.book.close()

    def test_missing_daily_data_is_a_named_flat_night(self) -> None:
        path, _ = self.capture(27000.0, 26460.0)
        for item in (self.store / "TMF").iterdir():
            item.unlink()
        (self.store / "TMF").rmdir()
        result, judgment = self.judge()
        self.assertEqual((result.action, result.reason), ("flat", "signal_failed:market_data_missing"))
        self.assertEqual(judgment["evidence"], {"front_delivery_month": "202611", "session_evidence": path.name, "session_evidence_sha256": hashlib.sha256(path.read_bytes()).hexdigest()})

    def test_the_night_signal_program_runs_as_a_child_process_from_the_repository_root(self) -> None:
        # 設定開始日以前的日期在讀任何行情資料之前就被拒絕，所以這個結果不看這台機器上有沒有資料。
        # 從別的目錄呼叫：訊號設定的相對路徑要由子行程自己在 repo 根目錄解開，`--session-evidence` 這個參數它也要收。
        here = os.getcwd()
        os.chdir(self.tmp.name)
        try:
            code, stdout = night_session.run_night_signal(night_arguments("2024-01-02", self.evidence_dir / "tmf-2024-01-02-none.json"))
        finally:
            os.chdir(here)
        self.assertEqual((code, json.loads(stdout.strip().splitlines()[-1])["error"]["code"]), (2, "signal_date_outside_config"))


class BookAndConfigTest(BotFixture):
    def test_book_is_append_only_and_dry_run_writes_nothing(self) -> None:
        engine = self.engine(signal("short", "signal_short"))
        self.tick(engine, "09:01")
        engine.book.close()
        raw = sqlite3.connect(self.state / "book.sqlite")
        with self.assertRaises(sqlite3.DatabaseError):
            raw.execute("DELETE FROM events")
        with self.assertRaises(sqlite3.DatabaseError):
            raw.execute("UPDATE events SET kind = 'exit'")
        before = raw.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        raw.close()
        self.market.last = 26000.0
        preview = self.engine(signal("flat", "opening_not_weak"), dry_run=True)
        self.assertEqual(self.tick(preview, "13:40").action, "exited")
        self.assertEqual(len(preview.book.pending), 1)
        preview.book.close()
        raw = sqlite3.connect(self.state / "book.sqlite")
        self.assertEqual(raw.execute("SELECT COUNT(*) FROM events").fetchone()[0], before)
        raw.close()

    def test_fill_price_is_never_better_than_last(self) -> None:
        self.assertEqual(fill_price(quote(100), "buy", 2), 103)
        self.assertEqual(fill_price(quote(100), "sell", 2), 97)
        self.assertEqual(fill_price(Quote("c", "202611", 100, None, None, None, None, ""), "buy", 2), 102)
        # 買賣價落在成交價不利的另一側時不採用。
        crossed = Quote("c", "202611", 100, 105, 95, None, None, "")
        self.assertEqual(fill_price(crossed, "buy", 2), 102)
        self.assertEqual(fill_price(crossed, "sell", 2), 98)

    def test_config_rejects_live_more_than_one_contract_and_a_bad_entry_window(self) -> None:
        text = CONFIG.read_text(encoding="utf-8")
        for old, new, code in [
            ("mode: simulation", "mode: live", "bot_mode_unsupported"),
            ("maximum_contracts: 1", "maximum_contracts: 2", "bot_config_invalid"),
            ("protective_stop_points: 380", "protective_stop_points: 500", "bot_config_invalid"),
        ]:
            path = self.state / "bad.yaml"
            path.write_text(text.replace(old, new), encoding="utf-8")
            with self.assertRaises(ConfigError) as caught:
                load_config(path)
            self.assertEqual(caught.exception.code, code)
        for value in ("0", "601", "true", '"120"', "12.5"):
            path = self.state / "grace.yaml"
            self.assertIn("entry_grace_seconds: 120", text)
            path.write_text(text.replace("entry_grace_seconds: 120", f"entry_grace_seconds: {value}"), encoding="utf-8")
            with self.assertRaises(ConfigError) as caught:
                load_strategy(load_config(path), self.calendar)
            self.assertEqual(caught.exception.code, "bot_config_invalid", value)

    def test_the_d1_bot_follows_the_frozen_strategy_version(self) -> None:
        import yaml

        frozen = yaml.safe_load((ROOT / "strategies" / "library" / self.config.strategy_id / f"{self.config.strategy_version}.yaml").read_text(encoding="utf-8"))["candidate"]
        parameters = frozen["parameters"]
        settings = self.config.plugin_settings
        self.assertEqual((settings["exit_time"], settings["settlement_exit_time"]), (parameters["exit_time"], parameters["settlement_exit_time"]))
        self.assertEqual(self.config.protective_stop_points, parameters["protective_stop_points"])
        self.assertEqual((settings["through"], settings["entry_time"]), ("09:00", "09:01"))
        self.assertEqual(parameters["observation_minutes"], 15)
        signal_config = yaml.safe_load((ROOT / settings["signal_config"]).read_text(encoding="utf-8"))
        self.assertEqual((signal_config["strategy_id"], signal_config["version"], signal_config["status"]), (self.config.strategy_id, self.config.strategy_version, "frozen"))
        opens, closes = load_strategy(self.config, self.calendar).entry_window(date(2026, 11, 16))
        self.assertEqual((opens.isoformat(), closes.isoformat()), ("2026-11-16T09:01:00+08:00", "2026-11-16T09:03:00+08:00"))

    def test_a_replayed_tick_lives_entirely_at_the_given_time(self) -> None:
        spec = importlib.util.spec_from_file_location("aiql_bot_cli_under_test", ROOT / "tools" / "bot" / "bin" / "bot.py")
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        seen: dict = {}

        class StubEngine:
            def tick(self, now: datetime) -> TickResult:
                seen["now"] = now
                return TickResult("idle", "waiting")

        class StubBook:
            pending: list = []

            def close(self) -> None:
                seen["closed"] = True

        def build(config, state_dir, *, dry_run, clock=None):
            seen["clock"], seen["dry_run"] = clock, dry_run
            return StubEngine(), StubBook()

        base = ["tick", "--config", str(CONFIG), "--state-dir", str(self.state)]
        with mock.patch.object(cli, "build_engine", build):
            result, code = cli.command_tick(cli.build_parser().parse_args([*base, "--now", "2026-11-12T09:01:05", "--dry-run"]))
            self.assertEqual((code, result["data"]["result"]["reason"], result["data"]["order_effect"]), (0, "waiting", "none"))
            # 判斷做完時「現在幾點」也是重播的那個時間，不是今天。
            self.assertEqual(seen["clock"](), seen["now"])
            self.assertEqual((seen["now"].isoformat(), seen["dry_run"], seen["closed"]), ("2026-11-12T09:01:05+08:00", True, True))
            cli.command_tick(cli.build_parser().parse_args(base))
            self.assertIsNone(seen["clock"])
            self.assertFalse(seen["dry_run"])

    def test_cli_status_and_summary(self) -> None:
        engine = self.engine(signal("short", "signal_short"))
        self.tick(engine, "09:01")
        self.market.last = 26900.0
        self.tick(engine, "13:40")
        engine.book.close()
        script = str(ROOT / "tools" / "bot" / "bin" / "bot.py")

        def run(*arguments: str) -> dict:
            # `run` 每個有事的 tick 先印一行，最後一行才是結果。
            stdout = subprocess.run([sys.executable, "-B", script, *arguments], capture_output=True, text=True, check=True).stdout
            return json.loads(stdout.strip().splitlines()[-1])

        status = run("status", "--state-dir", str(self.state))["data"]
        self.assertEqual((status["trades"], status["pnl_twd"], status["order_effect"], status["position"]), (1, 860.0, "none", None))
        self.assertEqual((status["running"], status["last_tick_at"], status["last_skip"], status["last_error"]), (False, None, None, None))
        # 最近一筆出場的價格都看得到：出場比停損差很多時，分得出是行情跳過去還是報價有問題。
        last_exit = status["last_exit"]
        self.assertEqual(
            (last_exit["at"], last_exit["trading_date"], last_exit["reason"], last_exit["stop_seen_by"], last_exit["entry_at"]),
            (at("13:40").isoformat(), DAY, "strategy_exit", None, at("09:01").isoformat()),
        )
        self.assertEqual(
            (last_exit["entry_price"], last_exit["stop_price"], last_exit["fill_price"], last_exit["points"], last_exit["pnl_twd"]),
            (26997.0, 27377.0, 26903.0, 94.0, 860.0),
        )
        self.assertEqual(last_exit["quote"], {"last": 26900.0, "bid": 26899.0, "ask": 26901.0, "high": 27050.0, "low": 26950.0, "observed_at": "now"})
        # 這筆不是停損出場。
        self.assertIsNone(status["last_stop_exit"])
        summary = run("summary", "--state-root", str(self.state.parent))["data"]
        self.assertGreaterEqual(summary["total_trades"], 1)
        # 常駐跑過一次就有心跳，status 看得到 bot 還活著。
        ran = run("run", "--config", str(CONFIG), "--state-dir", str(self.state), "--max-ticks", "1")["data"]
        self.assertEqual((ran["ticks"], ran["stopped_by_signal"], ran["order_effect"]), (1, False, "none"))
        status = run("status", "--state-dir", str(self.state))["data"]
        self.assertTrue(status["running"])
        self.assertLessEqual(status["last_tick_age_seconds"], 120)
        self.assertIn(status["last_tick"]["action"], ("idle", "flat", "skipped"))
        stale = {"at": (datetime.now(TAIPEI) - timedelta(minutes=10)).isoformat(), "action": "idle", "reason": "waiting"}
        (self.state / "heartbeat.json").write_text(json.dumps(stale), encoding="utf-8")
        self.assertFalse(run("status", "--state-dir", str(self.state))["data"]["running"])
        (self.state / "heartbeat.json").write_text("{broken", encoding="utf-8")
        self.assertFalse(run("status", "--state-dir", str(self.state))["data"]["running"])
        # 出錯的 tick 那一分鐘沒有看停損：最近一次是什麼時候、什麼例外。
        book = Book(self.state / "book.sqlite")
        book.append(at("13:41"), DAY, "error", {"exception_type": "TimeoutError"})
        book.close()
        self.assertEqual(run("status", "--state-dir", str(self.state))["data"]["last_error"], {"at": at("13:41").isoformat(), "exception_type": "TimeoutError"})
        # 停損出場之後又有一筆照規則出場：最近一筆是後者，停損那筆的報價仍看得到。
        book = Book(self.state / "book.sqlite")
        book.append(at("13:42"), DAY, "exit", {"reason": "protective_stop", "stop_seen_by": "last", "stop_price": 27377.0, "fill_price": 27681.0, "pnl_twd": -6900.0, "quote": {"last": 27679.0, "ask": 27679.0, "high": 27700.0}})
        book.append(at("13:43"), DAY, "exit", {"reason": "strategy_exit", "pnl_twd": 900.0, "quote": {"last": 27000.0}})
        book.close()
        status = run("status", "--state-dir", str(self.state))["data"]
        self.assertEqual((status["last_exit"]["at"], status["last_exit"]["reason"]), (at("13:43").isoformat(), "strategy_exit"))
        stop_exit = status["last_stop_exit"]
        self.assertEqual(
            (stop_exit["at"], stop_exit["reason"], stop_exit["stop_seen_by"], stop_exit["stop_price"], stop_exit["fill_price"], stop_exit["pnl_twd"]),
            (at("13:42").isoformat(), "protective_stop", "last", 27377.0, 27681.0, -6900.0),
        )
        self.assertEqual(stop_exit["quote"], {"last": 27679.0, "bid": None, "ask": 27679.0, "high": 27700.0, "low": None, "observed_at": None})


def tool_envelope(command: str, *, status: str = "ok", data: dict | None = None, error: dict | None = None) -> dict:
    return {"schema_version": "1", "tool": "market", "command": command, "status": status, "data": data or {}, "error": error}


def quote_data(**observation) -> dict:
    base = {
        "product": "TMF", "contract": "TMFK6", "delivery_month": "202611", "fresh": True, "observed_at": "2026-11-16T09:01:06+08:00",
        "last": 27000.0, "bid_price": 26999.0, "ask_price": 27001.0, "high": 27050.0, "low": 26950.0,
    }
    return {"observation": {**base, **observation}, "artifact": None, "read_only": True, "subscribe_trade": False, "order_effect": "none"}


def window_data(**fields) -> dict:
    base = {
        "product": "TX", "contract": "TXFK6", "delivery_month": "202611", "canonical_contract": "TXF202611", "date": DAY, "through": "09:00",
        "completed": True, "read_only": True, "account_queries": False, "subscribe_trade": False, "order_effect": "none", "bars": [],
    }
    return {**base, **fields}


@unittest.skipUnless(HAS_UNIX_SOCKETS, "Unix domain sockets are unavailable")
class ServiceMarketTest(unittest.TestCase):
    """bot 這一端：只送固定的請求，只收行情服務的 envelope，其餘一律當作讀不到。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="bt")
        self.addCleanup(self.tmp.cleanup)
        self.socket_path = Path(self.tmp.name) / "m.sock"
        if len(str(self.socket_path)) > 100:
            self.skipTest("temporary directory path is too long for a Unix socket")
        self.requests: list[dict] = []
        self.reply: bytes = b""
        test = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self) -> None:
                test.requests.append(json.loads(self.rfile.readline()))
                self.wfile.write(test.reply)

        self.server = socketserver.UnixStreamServer(str(self.socket_path), Handler)
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.market = ServiceMarket(socket_path=str(self.socket_path), timeout_seconds=5)

    def answer(self, envelope: object) -> None:
        self.reply = json.dumps(envelope).encode("utf-8") + b"\n"

    def refused(self, call, code: str) -> None:
        with self.assertRaises(MarketUnavailable) as raised:
            call()
        self.assertEqual(raised.exception.code, code)

    def ask_quote(self) -> Quote:
        return self.market.quote("TMF", "202611", 60)

    def ask_window(self) -> dict:
        return self.market.opening_window("TX", "202611", date(2026, 11, 16), "09:00")

    def test_a_quote_request_is_exactly_the_fixed_fields(self) -> None:
        self.answer(tool_envelope("quote", data=quote_data()))
        self.assertEqual(self.ask_quote(), Quote("TMFK6", "202611", 27000.0, 26999.0, 27001.0, 27050.0, 26950.0, "2026-11-16T09:01:06+08:00"))
        self.assertEqual(self.requests, [{"schema_version": 1, "command": "quote", "product": "TMF", "delivery_month": "202611", "max_age_seconds": 60}])

    def test_session_extremes_that_contradict_the_last_price_are_dropped(self) -> None:
        self.answer(tool_envelope("quote", data=quote_data(high=26990.0, low=27010.0, bid_price=0, ask_price=None)))
        result = self.ask_quote()
        self.assertEqual((result.high, result.low, result.bid, result.ask), (None, None, None, None))

    def test_the_session_open_comes_with_the_quote_when_it_is_usable(self) -> None:
        # 當盤的開盤價要落在當盤最高與最低之間；拿不到最高最低時照收。
        for observation, expected in (
            ({"open": 27010.0}, 27010.0),
            ({"open": 27050}, 27050.0),
            ({"open": 26950.0}, 26950.0),
            ({"open": 27050.5}, None),
            ({"open": 26949.5}, None),
            ({"open": 27010.0, "high": None, "low": None}, 27010.0),
            ({"open": 27060.0, "high": None}, 27060.0),
            ({"open": 26940.0, "high": None}, None),
            ({"open": 26940.0, "low": None}, 26940.0),
            ({"open": 27060.0, "low": None}, None),
            ({"open": 0}, None),
            ({"open": -27010.0}, None),
            ({"open": "27010"}, None),
            ({"open": True}, None),
            ({"open": None}, None),
            ({}, None),
        ):
            with self.subTest(observation=observation):
                self.answer(tool_envelope("quote", data=quote_data(**observation)))
                self.assertEqual(self.ask_quote().open, expected)
        # 開盤價和現在的成交價矛盾的最高最低照舊丟掉，開盤價自己不受影響。
        self.answer(tool_envelope("quote", data=quote_data(open=26995.0, high=26990.0, low=26980.0)))
        result = self.ask_quote()
        self.assertEqual((result.high, result.low, result.open), (None, 26980.0, None))

    def test_a_quote_that_is_not_the_one_asked_for_is_refused(self) -> None:
        for change in ({"product": "TX"}, {"delivery_month": "202612"}, {"fresh": False}, {"contract": "tmf k6"}, {"contract": None}):
            with self.subTest(change=change):
                self.answer(tool_envelope("quote", data=quote_data(**change)))
                self.refused(self.ask_quote, "quote_invalid")
        for last in (0, -1, None, "27000", True):
            with self.subTest(last=last):
                self.answer(tool_envelope("quote", data=quote_data(last=last)))
                self.refused(self.ask_quote, "quote_price_invalid")
        self.answer(tool_envelope("quote", data={"read_only": True, "order_effect": "none"}))
        self.refused(self.ask_quote, "quote_invalid")

    def test_stale_error_and_malformed_answers_are_named(self) -> None:
        self.answer(tool_envelope("quote", status="stale", data=quote_data(fresh=False)))
        self.refused(self.ask_quote, "quote_stale")
        self.answer(tool_envelope("quote", status="error", error={"code": "market_login_backoff", "message": "x", "details": {}}))
        self.refused(self.ask_quote, "market_login_backoff")
        self.answer(tool_envelope("serve", status="error", error={"code": "request_invalid", "message": "x", "details": {}}))
        self.refused(self.ask_quote, "request_invalid")
        for error in ({"code": "Not A Code"}, {"code": 7}, None, "text"):
            self.answer(tool_envelope("quote", status="error", error=error))
            self.refused(self.ask_quote, "market_service_failed")
        for envelope in ([1], "text", {"tool": "broker", "command": "quote", "status": "ok", "data": quote_data()}, tool_envelope("opening-window", data=quote_data())):
            self.answer(envelope)
            self.refused(self.ask_quote, "market_service_response_invalid")
        for change in ({"read_only": False}, {"order_effect": "order"}):
            self.answer(tool_envelope("quote", data={**quote_data(), **change}))
            self.refused(self.ask_quote, "market_service_response_invalid")
        self.reply = b"not json\n"
        self.refused(self.ask_quote, "market_service_response_invalid")
        self.reply = b""
        self.refused(self.ask_quote, "market_service_response_invalid")

    def test_an_opening_window_comes_back_whole_and_must_be_the_one_asked_for(self) -> None:
        envelope = tool_envelope("opening-window", data=window_data(bars=[{"timestamp": "2026-11-16T08:46:00+08:00", "open": 27000.0}]))
        self.answer(envelope)
        self.assertEqual(self.ask_window(), envelope)
        self.assertEqual(self.requests, [{"schema_version": 1, "command": "opening-window", "product": "TX", "delivery_month": "202611", "date": DAY, "through": "09:00"}])
        for change in (
            {"product": "TMF"}, {"delivery_month": "202612"}, {"canonical_contract": "TXF202612"}, {"date": "2026-11-13"}, {"through": "09:15"},
            {"completed": False}, {"account_queries": True},
        ):
            with self.subTest(change=change):
                self.answer(tool_envelope("opening-window", data=window_data(**change)))
                self.refused(self.ask_window, "opening_window_invalid")

    def test_no_service_or_a_silent_one_is_a_named_miss(self) -> None:
        missing = ServiceMarket(socket_path=str(Path(self.tmp.name) / "none.sock"), timeout_seconds=1)
        self.refused(lambda: missing.quote("TMF", "202611", 60), "market_service_unreachable")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as silent:
            path = str(Path(self.tmp.name) / "silent.sock")
            silent.bind(path)
            silent.listen(1)
            slow = ServiceMarket(socket_path=path, timeout_seconds=0.2)
            self.refused(lambda: slow.quote("TMF", "202611", 60), "market_service_timeout")

    def test_an_endless_answer_is_cut_off(self) -> None:
        # 內容本身是一筆合格的報價，只是大得不像行情服務的回應。
        self.answer(tool_envelope("quote", data={**quote_data(), "padding": "x" * (1024 * 1024)}))
        self.refused(self.ask_quote, "market_service_response_invalid")
        self.answer(tool_envelope("quote", data={**quote_data(), "padding": "x" * 1024}))
        self.assertEqual(self.ask_quote().last, 27000.0)

    def test_the_default_socket_is_the_market_service_never_the_broker(self) -> None:
        self.assertEqual(ServiceMarket().socket_path, "/run/aiql-market/market.sock")
        source = (ROOT / "tools" / "bot" / "lib" / "market.py").read_text(encoding="utf-8")
        for forbidden in ("aiql-broker", "execution-submit", "broker.sock", '"tool": "broker"'):
            self.assertNotIn(forbidden, source)


@unittest.skipUnless(HAS_UNIX_SOCKETS, "Unix domain sockets are unavailable")
class BotAgainstTheRealServiceTest(unittest.TestCase):
    """bot 的請求要過得了行情服務真正的檢查，回應也要過得了 bot 自己的檢查。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="bs")
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.socket_path = root / "m.sock"
        if len(str(self.socket_path)) > 100:
            self.skipTest("temporary directory path is too long for a Unix socket")
        self.seen: list[dict] = []
        today = market_service.taipei_today().isoformat()
        self.today = today

        @contextlib.contextmanager
        def session():
            yield "session"

        def quote_handler(request: dict, provider):
            self.seen.append(request)
            with provider():
                return tool_envelope("quote", data=quote_data(product=request["product"], delivery_month=request["delivery_month"])), 0

        self.collectors: list = []

        def watch_handler(request: dict, provider, collector):
            self.seen.append(request)
            with provider():
                self.collectors.append(collector)
                return {"delivery_month": request["delivery_month"], "release": lambda: None}

        def window_envelope(request: dict, watched: dict, window: dict, evaluated_at):
            month = watched["delivery_month"]
            return tool_envelope("opening-window", data=window_data(delivery_month=month, canonical_contract="TXF" + month, date=request["date"], through=request["through"], bars=window["bars"]))

        # 行情服務自己看的時間：預約只在開盤前受理，開盤區間要等最後一根收完。
        self.clock = "08:40"

        quiet = lambda *_args, **_fields: None  # noqa: E731
        budget = market_service.LoginBudget(root / "logins.json", 5)
        self.session = market_service.MarketSession(session, budget, keeps_session=lambda exc: True, log=quiet)
        def unused_handler(request: dict, provider):
            # 日盤 K 棒那一種請求是主機的資料工作在問，bot 不問。
            raise AssertionError(request["command"])

        served = market_service.MarketService(
            self.session, budget, {"quote": quote_handler, "session-evidence": unused_handler},
            watch=watch_handler, window_envelope=window_envelope,
            envelope=tool_envelope, guard_seconds=None, log=quiet,
            now=lambda: datetime.fromisoformat(f"{today}T{self.clock}:05+08:00"),
        )
        stop, listening = threading.Event(), threading.Event()
        thread = threading.Thread(
            target=market_service.serve,
            args=(served, self.session, self.socket_path),
            kwargs={
                "should_stop": stop.is_set,
                # 固定在日盤中，測試不會剛好跨過行情服務每天的重啟時間。
                "now": lambda: datetime(2026, 11, 16, 9, 0, tzinfo=TAIPEI),
                "log": lambda event, **_fields: listening.set() if event == "listening" else None,
            },
            daemon=True,
        )
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(stop.set)
        self.assertTrue(listening.wait(10))
        self.market = ServiceMarket(socket_path=str(self.socket_path), timeout_seconds=10)

    def test_quote_and_opening_window_round_trip(self) -> None:
        result = self.market.quote("TMF", "202612", 60)
        self.assertEqual((result.contract, result.delivery_month, result.last, result.high), ("TMFK6", "202612", 27000.0, 27050.0))
        day = date.fromisoformat(self.today)
        self.market.watch_opening_window("TX", "202612", day, "09:00")
        self.market.watch_opening_window("TX", "202612", day, "09:00")  # 再問一次只是「已經在收」
        # 成交相隔不超過 30 秒；09:00:00 那一筆讓服務知道區間裡的成交都到了。
        for minute in range(45, 60):
            for second in (15, 45):
                self.collectors[0].add(datetime.fromisoformat(f"{self.today}T08:{minute}:{second}"), "27000", 1, simulated=False)
        self.clock = "09:01"
        with self.assertRaises(MarketUnavailable) as raised:
            self.market.opening_window("TX", "202612", day, "09:00")
        self.assertEqual(raised.exception.code, "opening_window_end_not_seen")
        self.collectors[0].add(datetime.fromisoformat(f"{self.today}T09:00:00"), "27000", 1, simulated=False)
        window = self.market.opening_window("TX", "202612", day, "09:00")
        self.assertEqual(window["data"]["canonical_contract"], "TXF202612")
        self.assertEqual(len(window["data"]["bars"]), 15)
        self.assertEqual([item["command"] for item in self.seen], ["quote", "opening-window-watch"])
        self.assertTrue(self.session.is_open)

    def test_a_window_nobody_watched_before_the_open_is_refused(self) -> None:
        self.clock = "09:01"
        with self.assertRaises(MarketUnavailable) as raised:
            self.market.opening_window("TX", "202612", date.fromisoformat(self.today), "09:00")
        self.assertEqual(raised.exception.code, "opening_window_not_watched")
        with self.assertRaises(MarketUnavailable) as raised:
            self.market.watch_opening_window("TX", "202612", date.fromisoformat(self.today), "09:00")
        self.assertEqual(raised.exception.code, "opening_window_watch_closed")
        self.assertEqual(self.seen, [])

    def test_the_services_own_refusal_reaches_the_bot_by_its_code(self) -> None:
        with self.assertRaises(MarketUnavailable) as raised:
            self.market.opening_window("TX", "202612", date(2020, 1, 2), "09:00")
        self.assertEqual(raised.exception.code, "opening_window_date_not_current")
        with self.assertRaises(MarketUnavailable) as raised:
            self.market.quote("MXF", "202612", 60)
        self.assertEqual(raised.exception.code, "request_invalid")
        self.assertEqual(self.seen, [])


if __name__ == "__main__":
    unittest.main()
