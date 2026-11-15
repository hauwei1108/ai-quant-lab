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
from datetime import date, datetime, time, timedelta
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.bot.lib.book import Book, Position  # noqa: E402
from tools.bot.lib.calendar import CalendarUnknown, TradingCalendar  # noqa: E402
from tools.bot.lib.config import ConfigError, load_config  # noqa: E402
from tools.bot.lib import engine as engine_module  # noqa: E402
from tools.bot.lib.engine import Engine, TickResult, fill_price, market_may_be_open  # noqa: E402
from tools.bot.lib.market import MarketUnavailable, Quote, ServiceMarket  # noqa: E402
from tools.bot.lib.strategies import EntryDecision, load_strategy  # noqa: E402
from tools.bot.lib.strategies import signal_runtime  # noqa: E402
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
        self.codes = {"202611": "TMFK6", "202612": "TMFL6"}
        self.fail: str | None = None
        self.window_fail: str | None = None
        self.quotes: list[tuple[str, str, int]] = []
        self.windows: list[tuple[str, str, str, str]] = []

    def quote(self, product: str, delivery_month: str, max_age_seconds: int) -> Quote:
        self.quotes.append((product, delivery_month, max_age_seconds))
        if self.fail:
            raise MarketUnavailable(self.fail)
        return Quote(self.codes[delivery_month], delivery_month, self.last, self.last - 1, self.last + 1, self.high, self.low, "now")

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
        self.assertEqual(self.tick(engine, "09:01", "2027-01-04").reason, "calendar_unknown")
        self.assertEqual(runner.calls, [])
        self.assertEqual([item["trading_date"] for item in engine.book.events(kind="judgment")], ["2027-01-04"])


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
        self.assertEqual(self.tick(engine, "09:01", "2026-12-15").action, "entered")
        self.tick(engine, "13:40", "2026-12-15")
        # 12/16 是結算日，近月變成 2027 年 1 月；沒有 2027 的休市表就查不到它的結算日。
        result = self.tick(engine, "09:01", "2026-12-16")
        self.assertEqual((result.action, result.reason), ("flat", "expiry_unverified"))
        self.assertEqual(self.tick(engine, "09:02", "2026-12-16").action, "idle")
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
        for day in (date(2026, 12, 16), date(2026, 12, 31), date(2027, 1, 4)):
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
        runner = daily_signal("long", "three_lower_tx_closes", contract="202701")
        engine = self.engine(runner)
        # 12/16 是結算日，近月變成 2027 年 1 月；沒有 2027 的休市表就查不到它的結算日。
        result = self.tick(engine, "08:47", "2026-12-16")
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
            # 近月是 2027 年 1 月：沒有 2027 的休市表就查不到它的最後交易日。
            (t1, "2026-12-16", "expiry_unverified"),
            (b1, "2026-12-31", "expiry_unverified"),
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
            self.assertEqual(self.tick(engine, "08:47", "2026-12-16").reason, "expiry_unverified")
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
            # 12/31 是不是月底要看 2027 年哪一天開市；沒有 2027 的休市表就不知道。
            ("2026-12-31", "month_end_unverified"),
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
        self.assertEqual((status["running"], status["last_tick_at"], status["last_skip"]), (False, None, None))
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

        def window_handler(request: dict, provider):
            self.seen.append(request)
            with provider():
                month = request["delivery_month"]
                return tool_envelope("opening-window", data=window_data(delivery_month=month, canonical_contract="TXF" + month, date=request["date"], through=request["through"])), 0

        quiet = lambda *_args, **_fields: None  # noqa: E731
        budget = market_service.LoginBudget(root / "logins.json", 5)
        self.session = market_service.MarketSession(session, budget, keeps_session=lambda exc: True, log=quiet)
        served = market_service.MarketService(
            self.session, budget, {"quote": quote_handler, "opening-window": window_handler}, envelope=tool_envelope, guard_seconds=None, log=quiet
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
        window = self.market.opening_window("TX", "202612", date.fromisoformat(self.today), "09:00")
        self.assertEqual(window["data"]["canonical_contract"], "TXF202612")
        self.assertEqual([item["command"] for item in self.seen], ["quote", "opening-window"])
        self.assertTrue(self.session.is_open)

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
