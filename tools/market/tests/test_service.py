"""The market service core: login limit, session lifetime, request shape, socket."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import socket
import socketserver
import stat
import sys
import tempfile
import threading
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.market.lib import service  # noqa: E402

HAS_UNIX_SOCKETS = hasattr(socket, "AF_UNIX") and hasattr(socketserver, "UnixStreamServer")


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class Day:
    def __init__(self, value: date = date(2026, 11, 16)) -> None:
        self.value = value

    def __call__(self) -> date:
        return self.value


class Broker:
    """Counts logins and logouts in place of the SDK session."""

    def __init__(self) -> None:
        self.logins = 0
        self.logouts = 0
        self.fail_login: BaseException | None = None
        self.fail_logout = False

    def __call__(self):
        @contextlib.contextmanager
        def manager():
            if self.fail_login is not None:
                raise self.fail_login
            self.logins += 1
            try:
                yield f"session-{self.logins}"
            finally:
                self.logouts += 1
                if self.fail_logout:
                    raise RuntimeError("logout failed")

        return manager()


class ToolError(Exception):
    """The shape of the Market Tool's own error."""

    def __init__(self, error_code: str, message: str = "訊息", details: dict | None = None) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.details = details or {}


def keeps_tool_errors(exc: BaseException) -> bool:
    return isinstance(exc, (ToolError, service.ServiceError)) and exc.error_code != "market_data_service_error"


def envelope(command: str, *, status: str = "ok", data=None, error=None) -> dict:
    return {"schema_version": "1", "tool": "market", "command": command, "status": status, "data": data or {}, "error": error}


def line(**fields) -> bytes:
    return json.dumps({"schema_version": 1, **fields}).encode("utf-8") + b"\n"


QUOTE = {"command": "quote", "product": "TMF", "delivery_month": "202612", "max_age_seconds": 15}
WINDOW = {"command": "opening-window", "product": "TX", "delivery_month": "202612", "date": "2026-11-16", "through": "09:00"}
WATCH = {**WINDOW, "command": "opening-window-watch"}


def trade(clock: str, price: float, volume: int = 1, day: str = "2026-11-16") -> tuple:
    """One pushed trade as the SDK gives it: a wall-clock time without a zone, a price as text."""
    return datetime.fromisoformat(f"{day}T{clock}"), str(price), volume, str(price * volume * 200)


def opening_trades(collector, *, skip: tuple[str, ...] = (), day: str = "2026-11-16", end: bool = True) -> None:
    """Two trades in every minute from 08:45 to 08:59: each bar opens at 27000 + its minute and closes one higher.

    They are never more than 30 seconds apart, and unless ``end`` is False a
    trade stamped 09:00:00 follows: the one that tells the window nothing of
    its own is still on the way.
    """
    for minute in range(45, 60):
        if f"08:{minute + 1:02d}" in skip or (minute == 59 and "09:00" in skip):
            continue
        collector.add(*trade(f"08:{minute}:15", 27000 + minute, day=day), simulated=False)
        collector.add(*trade(f"08:{minute}:45", 27001 + minute, 2, day=day), simulated=False)
    if end:
        collector.add(*trade("09:00:00", 28000, day=day), simulated=False)


EVIDENCE = {"command": "session-evidence", "product": "TMF", "date": "2026-11-16", "near_month": "202612", "next_month": "202701"}


class OpeningWindowCollectorTest(unittest.TestCase):
    """Minute bars from pushed trades: what counts, where a trade lands, and when there is no window."""

    def setUp(self) -> None:
        self.collector = service.OpeningWindowCollector(date(2026, 11, 16), "09:00")
        self.after = datetime(2026, 11, 16, 9, 1, tzinfo=service.TAIPEI)

    def bars(self) -> list[dict]:
        return self.collector.window(self.after)["bars"]

    def refused(self) -> tuple[str, dict]:
        with self.assertRaises(service.ServiceError) as raised:
            self.collector.window(self.after)
        return raised.exception.error_code, raised.exception.details

    def test_a_trade_belongs_to_the_bar_that_ends_at_the_next_whole_minute(self) -> None:
        opening_trades(self.collector)
        # The first trade of 08:45 is the 08:46 bar's open; the last of 08:59 is the 09:00 bar's close.
        bars = self.bars()
        self.assertEqual([bar["timestamp"][11:16] for bar in bars], [f"08:{minute}" for minute in range(46, 60)] + ["09:00"])
        self.assertEqual((bars[0]["open"], bars[-1]["close"]), (27045.0, 27060.0))
        for bar in bars:
            self.assertTrue(bar["low"] <= min(bar["open"], bar["close"]) and bar["high"] >= max(bar["open"], bar["close"]))
            self.assertEqual(set(bar), {"timestamp", "open", "high", "low", "close", "volume", "amount"})

    def test_trial_matches_and_trades_outside_the_window_are_not_part_of_it(self) -> None:
        opening_trades(self.collector)
        before = self.bars()
        # Trial matches before the open (and one flagged inside the window), the
        # night session's last trades, and everything from 09:00:00 on.
        self.collector.add(*trade("08:44:59.999", 1.0), simulated=False)
        self.collector.add(*trade("08:30:00", 1.0), simulated=True)
        self.collector.add(*trade("08:50:00", 1.0), simulated=True)
        self.collector.add(*trade("08:50:00", 1.0), simulated=1)
        self.collector.add(*trade("09:00:00", 1.0), simulated=False)
        self.collector.add(*trade("09:00:30", 99999.0), simulated=False)
        self.collector.add(*trade("05:00:00", 1.0), simulated=False)
        self.collector.add(*trade("08:50:00", 1.0, day="2026-11-13"), simulated=False)
        self.assertEqual(self.bars(), before)
        self.assertEqual(self.collector.window(self.after)["trade_count"], 30)

    def test_a_trade_time_with_a_zone_is_read_in_taipei_time(self) -> None:
        opening_trades(self.collector, end=False)
        self.collector.add(datetime(2026, 11, 16, 0, 46, 30, tzinfo=timezone.utc), "30000", 1, simulated=False)
        self.collector.add(*trade("09:00:00", 28000.0), simulated=False)
        self.assertEqual(self.bars()[1]["high"], 30000.0)

    def test_high_low_volume_and_amount_are_of_every_trade_of_the_minute(self) -> None:
        opening_trades(self.collector, end=False)
        self.collector.add(*trade("08:45:20", 26900.0, 4), simulated=False)
        self.collector.add(*trade("08:45:30", 27100.0, 5), simulated=False)
        # No amount pushed: price times volume.
        self.collector.add(datetime(2026, 11, 16, 8, 45, 40), "27050", 1, None, simulated=False)
        self.collector.add(*trade("09:00:00", 28000.0), simulated=False)
        first = self.bars()[0]
        self.assertEqual((first["open"], first["high"], first["low"], first["close"], first["volume"]), (27045.0, 27100.0, 26900.0, 27046.0, 13.0))
        self.assertEqual(first["amount"], (27045.0 + 27046.0 * 2 + 26900.0 * 4 + 27100.0 * 5) * 200 + 27050.0)

    def test_a_trade_pushed_out_of_order_lands_where_its_own_time_puts_it(self) -> None:
        self.collector.add(*trade("08:45:30", 27010.0), simulated=False)
        self.collector.add(*trade("08:45:10", 27005.0), simulated=False)
        self.collector.add(*trade("08:45:50", 27020.0), simulated=False)
        self.collector.add(*trade("08:45:40", 27015.0), simulated=False)
        # Two trades of the same instant: the later push is the later trade.
        self.collector.add(*trade("08:45:50", 27021.0), simulated=False)
        bar = self.collector._bars[datetime(2026, 11, 16, 8, 46, tzinfo=service.TAIPEI)]
        self.assertEqual((bar["open"], bar["close"]), (27005.0, 27021.0))

    def test_no_window_before_one_minute_past_its_last_label(self) -> None:
        opening_trades(self.collector)
        for moment in (datetime(2026, 11, 16, 8, 59, 59), datetime(2026, 11, 16, 9, 0, 59, 999999)):
            with self.assertRaises(service.ServiceError) as raised:
                self.collector.window(moment.replace(tzinfo=service.TAIPEI))
            self.assertEqual(raised.exception.error_code, "opening_window_incomplete")
        self.assertEqual(len(self.bars()), 15)

    def test_a_minute_without_a_trade_means_no_window(self) -> None:
        # A minute without a trade is a stretch of more than 30 seconds without one.
        opening_trades(self.collector, skip=("08:53",))
        self.assertEqual(self.refused(), ("opening_window_watch_lost", {"reason": "trade_gap"}))
        self.assertEqual(self.collector.state(self.after), "lost")

    def test_a_stretch_of_more_than_thirty_seconds_without_a_trade_means_no_window(self) -> None:
        for clocks, lost in (
            (("08:45:30", "08:46:00"), ""),
            (("08:45:30.001",), "trade_gap"),
            (("08:45:10", "08:45:40.001"), "trade_gap"),
            # Counted to the window's end: a first trade after it says the same about the last half minute.
            (("08:45:30", "08:46:00", "09:05:00"), "trade_gap"),
        ):
            with self.subTest(clocks=clocks):
                collector = service.OpeningWindowCollector(date(2026, 11, 16), "08:47")
                for clock in clocks:
                    collector.add(*trade(clock, 27000.0), simulated=False)
                self.assertEqual(collector.lost(), lost)
        quiet_end = service.OpeningWindowCollector(date(2026, 11, 16), "08:46")
        quiet_end.add(*trade("08:45:30", 27000.0), simulated=False)
        quiet_end.add(*trade("08:47:00", 27001.0), simulated=False)
        self.assertEqual((quiet_end.lost(), quiet_end.ended), ("", True))

    def test_no_window_until_a_trade_from_after_its_end_has_arrived(self) -> None:
        opening_trades(self.collector, end=False)
        self.assertEqual(self.refused(), ("opening_window_end_not_seen", {}))
        self.assertEqual((self.collector.state(self.after), self.collector.ended), ("incomplete", False))
        # A trade of the window's last second that arrives after 09:00:00 on the clock is still part of it.
        self.collector.add(*trade("08:59:59.999", 27100.0), simulated=False)
        self.collector.add(*trade("09:00:00", 28000.0), simulated=False)
        self.assertEqual((self.bars()[-1]["close"], self.collector.ended, self.collector.state(self.after)), (27100.0, True, "complete"))
        # Later trades from after the window change nothing.
        self.collector.add(*trade("09:00:01", 1.0), simulated=False)
        self.assertEqual(self.bars()[-1]["close"], 27100.0)
        # One of the window pushed after that was missing from it: there is no window.
        self.collector.add(*trade("08:59:59.999", 26500.0), simulated=False)
        self.assertEqual(self.refused(), ("opening_window_watch_lost", {"reason": "trade_out_of_order"}))

    def test_only_a_readable_trade_of_the_same_day_says_the_window_is_over(self) -> None:
        for bad in (trade("09:00:00", 1.0, day="2026-11-17"), trade("09:00:00", "x"), trade("09:00:00", 1.0, 0)):
            with self.subTest(bad=bad):
                self.setUp()
                opening_trades(self.collector, end=False)
                self.collector.add(*bad, simulated=False)
                self.assertEqual((self.collector.ended, self.collector.lost()), (False, "tick_invalid"))
        # Trial matches and earlier days do not either, and are not an error.
        self.setUp()
        opening_trades(self.collector, end=False)
        self.collector.add(*trade("09:00:00", 1.0), simulated=True)
        self.collector.add(*trade("13:00:00", 1.0, day="2026-11-13"), simulated=False)
        self.assertEqual((self.collector.ended, self.collector.lost()), (False, ""))

    def test_pushes_before_the_open_are_counted_as_evidence_the_stream_was_live(self) -> None:
        self.collector.add(*trade("08:44:00", 1.0), simulated=True)
        self.collector.add(*trade("08:44:30", 1.0), simulated=False)
        self.collector.add(*trade("08:44:30", 1.0, day="2026-11-13"), simulated=False)
        opening_trades(self.collector)
        self.assertEqual(self.collector.window(self.after)["pushes_before_open"], 1)

    def test_a_push_that_cannot_be_a_trade_means_no_window(self) -> None:
        for bad in (
            dict(price="0"), dict(price="-1"), dict(price="nan"), dict(price="inf"), dict(price=None), dict(price="x"),
            dict(volume=0), dict(volume=-1), dict(volume=1.5), dict(volume=None),
            dict(simulated=None), dict(simulated="0"), dict(when="2026-11-16T08:50:00"), dict(when=None),
        ):
            with self.subTest(bad=bad):
                self.setUp()
                opening_trades(self.collector, end=False)
                fields = {"when": datetime(2026, 11, 16, 8, 50), "price": "27000", "volume": 1, "simulated": False, **bad}
                self.collector.add(fields["when"], fields["price"], fields["volume"], simulated=fields["simulated"])
                self.assertEqual(self.refused(), ("opening_window_watch_lost", {"reason": "tick_invalid"}))
                self.assertEqual(self.collector.state(self.after), "lost")

    def test_a_stream_lost_before_the_end_was_seen_means_no_window_and_after_it_changes_nothing(self) -> None:
        opening_trades(self.collector)
        self.collector.lose("stream_down", datetime(2026, 11, 16, 9, 0, 1, tzinfo=service.TAIPEI))
        self.assertEqual(len(self.bars()), 15)
        # Without the later trade the clock does not help: a trade of the window may have been on its way.
        self.setUp()
        opening_trades(self.collector, end=False)
        self.collector.lose("PRIVATE text", datetime(2026, 11, 16, 9, 0, 30, tzinfo=service.TAIPEI))
        self.assertEqual(self.refused(), ("opening_window_watch_lost", {"reason": "stream_lost"}))
        # The first reason stays, and later trades change nothing.
        self.collector.lose("stream_down", datetime(2026, 11, 16, 8, 50, tzinfo=service.TAIPEI))
        self.collector.add(*trade("09:00:00", 1.0), simulated=False)
        self.assertEqual(self.refused(), ("opening_window_watch_lost", {"reason": "stream_lost"}))

    def test_the_states_of_a_window(self) -> None:
        at = lambda clock: datetime.fromisoformat(f"2026-11-16T{clock}+08:00")  # noqa: E731
        self.assertEqual(self.collector.state(at("08:40:00")), "collecting")
        opening_trades(self.collector)
        self.assertEqual((self.collector.state(at("08:59:59")), self.collector.state(at("09:00:00"))), ("collecting", "complete"))

    def test_trades_pushed_from_another_thread_while_the_window_is_read(self) -> None:
        opening_trades(self.collector)
        stop = threading.Event()

        def push() -> None:
            while not stop.is_set():
                self.collector.add(*trade("09:00:30", 27052.5), simulated=False)

        pusher = threading.Thread(target=push, daemon=True)
        pusher.start()
        try:
            for _ in range(200):
                window = self.collector.window(self.after)
                self.assertEqual(
                    window["bars_sha256"],
                    service.hashlib.sha256(json.dumps(window["bars"], ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")).hexdigest(),
                )
        finally:
            stop.set()
            pusher.join(5)

    def test_other_ends_of_the_window(self) -> None:
        early = service.OpeningWindowCollector(date(2026, 11, 16), "08:46")
        early.add(*trade("08:45:00", 27000.0), simulated=False)
        early.add(*trade("08:45:30", 27000.0), simulated=False)
        early.add(*trade("08:46:00", 1.0), simulated=False)
        self.assertEqual([bar["timestamp"][11:16] for bar in early.window(datetime(2026, 11, 16, 8, 47, tzinfo=service.TAIPEI))["bars"]], ["08:46"])
        late = service.OpeningWindowCollector(date(2026, 11, 16), "09:15")
        self.assertEqual(len(late._expected()), 30)


class LoginBudgetTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "state" / "logins.json"
        self.clock = Clock()
        self.day = Day()

    def budget(self, limit: int = 3) -> service.LoginBudget:
        return service.LoginBudget(self.path, limit, today=self.day, clock=self.clock)

    def test_a_restart_does_not_forget_todays_logins(self) -> None:
        first = self.budget()
        self.assertEqual(first.used(), 0)
        self.assertEqual(first.admit(), 1)
        self.assertEqual(first.admit(), 2)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), {"date": "2026-11-16", "count": 2})
        self.assertEqual(self.budget().used(), 2)

    def test_the_limit_refuses_without_counting(self) -> None:
        budget = self.budget(limit=2)
        budget.admit()
        budget.admit()
        with self.assertRaises(service.ServiceError) as raised:
            budget.admit()
        self.assertEqual((raised.exception.error_code, raised.exception.details), ("market_login_limit_reached", {"limit": 2}))
        self.assertEqual(budget.used(), 2)

    def test_a_new_day_starts_from_zero(self) -> None:
        budget = self.budget(limit=1)
        budget.admit()
        self.day.value = date(2026, 11, 17)
        self.assertEqual(budget.used(), 0)
        self.assertEqual(budget.admit(), 1)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["date"], "2026-11-17")

    def test_a_count_that_cannot_be_written_refuses_the_login(self) -> None:
        blocker = Path(self.temp.name) / "state"
        blocker.write_text("not a directory", encoding="utf-8")
        with self.assertRaises(service.ServiceError) as raised:
            self.budget().admit()
        self.assertEqual(raised.exception.error_code, "market_login_count_unwritable")

    def test_a_damaged_file_cannot_lower_what_this_process_counted(self) -> None:
        budget = self.budget(limit=3)
        budget.admit()
        budget.admit()
        self.path.write_text("{broken", encoding="utf-8")
        self.assertEqual(budget.used(), 2)
        self.path.write_text(json.dumps({"date": "2026-11-16", "count": True}), encoding="utf-8")
        self.assertEqual(budget.used(), 2)
        # A file that reads well but says fewer (put back from a copy, written by hand) does not either.
        self.path.write_text(json.dumps({"date": "2026-11-16", "count": 0}), encoding="utf-8")
        self.assertEqual(budget.used(), 2)
        self.assertEqual(budget.admit(), 3)
        with self.assertRaises(service.ServiceError):
            budget.admit()

    def test_a_failure_delays_the_next_login_longer_each_time(self) -> None:
        budget = self.budget(limit=50)
        waits = []
        for _ in range(7):
            budget.failed()
            with self.assertRaises(service.ServiceError) as raised:
                budget.admit()
            self.assertEqual(raised.exception.error_code, "market_login_backoff")
            waits.append(raised.exception.details["retry_after_seconds"])
            self.clock.advance(601)
        self.assertEqual(waits, [31, 61, 121, 241, 481, 601, 601])
        self.assertEqual(budget.used(), 0)
        budget.failed()
        self.clock.advance(600)
        self.assertEqual(budget.admit(), 1)

    def test_an_answer_clears_the_delay(self) -> None:
        budget = self.budget()
        budget.failed()
        budget.failed()
        budget.answered()
        self.assertEqual(budget.admit(), 1)
        budget.failed()
        with self.assertRaises(service.ServiceError) as raised:
            budget.admit()
        self.assertEqual(raised.exception.details["retry_after_seconds"], 31)

    def test_a_limit_below_one_is_a_programming_error(self) -> None:
        with self.assertRaises(ValueError):
            service.LoginBudget(self.path, 0)


class MarketSessionTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.clock = Clock()
        self.day = Day()
        self.broker = Broker()
        self.events: list[tuple[str, dict]] = []
        self.budget = service.LoginBudget(Path(self.temp.name) / "logins.json", 40, today=self.day, clock=self.clock)
        self.session = service.MarketSession(
            self.broker,
            self.budget,
            keeps_session=keeps_tool_errors,
            idle_seconds=600.0,
            max_age_seconds=3600.0,
            today=self.day,
            clock=self.clock,
            log=lambda event, **fields: self.events.append((event, fields)),
        )

    def test_it_logs_in_only_when_first_asked_and_then_reuses_the_session(self) -> None:
        self.assertFalse(self.session.is_open)
        self.assertEqual(self.broker.logins, 0)
        with self.session.acquire() as first:
            self.assertEqual(first, "session-1")
        self.clock.advance(599)
        with self.session.acquire() as second:
            self.assertEqual(second, "session-1")
        self.assertEqual((self.broker.logins, self.broker.logouts, self.budget.used()), (1, 0, 1))
        self.assertEqual(self.events, [("login", {"logins_today": 1})])

    def test_entering_again_while_held_does_not_log_in_twice(self) -> None:
        with self.session.acquire() as outer:
            with self.session.acquire() as inner:
                self.assertEqual(inner, outer)
        self.assertEqual(self.broker.logins, 1)

    def test_an_idle_session_is_logged_out_and_the_next_request_logs_in_again(self) -> None:
        with self.session.acquire():
            pass
        self.clock.advance(599)
        self.session.expire()
        self.assertTrue(self.session.is_open)
        self.clock.advance(1)
        self.session.expire()
        self.assertFalse(self.session.is_open)
        self.assertEqual(self.broker.logouts, 1)
        self.assertEqual(self.events[-1], ("logout", {"reason": "idle"}))
        with self.session.acquire() as value:
            self.assertEqual(value, "session-2")
        self.assertEqual(self.budget.used(), 2)

    def test_a_busy_session_is_still_replaced_when_it_gets_old(self) -> None:
        with self.session.acquire():
            pass
        for _ in range(8):
            self.clock.advance(500)
            with self.session.acquire():
                pass
        self.assertEqual(self.broker.logins, 2)
        self.assertIn(("logout", {"reason": "max_age"}), self.events)

    def test_a_session_does_not_outlive_its_day(self) -> None:
        with self.session.acquire():
            pass
        self.day.value = date(2026, 11, 17)
        self.session.expire()
        self.assertFalse(self.session.is_open)
        self.assertEqual(self.events[-1], ("logout", {"reason": "new_day"}))

    def test_an_error_the_tool_raised_on_purpose_keeps_the_session(self) -> None:
        with self.assertRaises(ToolError):
            with self.session.acquire():
                raise ToolError("quote_unavailable")
        self.assertTrue(self.session.is_open)
        with self.session.acquire() as value:
            self.assertEqual(value, "session-1")

    def test_an_unexpected_error_drops_the_session_and_delays_the_next_login(self) -> None:
        with self.assertRaises(RuntimeError):
            with self.session.acquire():
                raise RuntimeError("sdk broke")
        self.assertFalse(self.session.is_open)
        self.assertEqual(self.broker.logouts, 1)
        self.assertEqual(self.events[-1], ("logout", {"reason": "request_failed"}))
        with self.assertRaises(service.ServiceError) as raised:
            with self.session.acquire():
                self.fail("no session should be handed out during the pause")
        self.assertEqual(raised.exception.error_code, "market_login_backoff")
        self.assertEqual(self.broker.logins, 1)
        self.clock.advance(30)
        with self.session.acquire() as value:
            self.assertEqual(value, "session-2")

    def test_a_tool_error_naming_the_data_service_drops_the_session(self) -> None:
        with self.assertRaises(ToolError):
            with self.session.acquire():
                raise ToolError("market_data_service_error")
        self.assertFalse(self.session.is_open)

    def test_a_failed_login_is_counted_logged_without_its_message_and_not_retried_at_once(self) -> None:
        self.broker.fail_login = ToolError("market_data_service_error", "PRIVATE detail")
        with self.assertRaises(ToolError):
            with self.session.acquire():
                self.fail("login failed, nothing to hand out")
        self.assertFalse(self.session.is_open)
        self.assertEqual(self.budget.used(), 1)
        self.assertEqual(self.events, [("login_failed", {"logins_today": 1, "error": "market_data_service_error"})])
        self.broker.fail_login = None
        with self.assertRaises(service.ServiceError) as raised:
            with self.session.acquire():
                pass
        self.assertEqual(raised.exception.error_code, "market_login_backoff")
        self.assertEqual(self.budget.used(), 1)

    def test_an_unexpected_login_failure_is_logged_by_its_class_only(self) -> None:
        self.broker.fail_login = RuntimeError("PRIVATE detail")
        with self.assertRaises(RuntimeError):
            with self.session.acquire():
                pass
        self.assertEqual(self.events, [("login_failed", {"logins_today": 1, "error": "RuntimeError"})])

    def test_a_login_failure_whose_code_has_no_tool_shape_is_logged_by_its_class(self) -> None:
        failure = ToolError("placeholder", "PRIVATE detail")
        failure.error_code = "PRIVATE free text"
        self.broker.fail_login = failure
        with self.assertRaises(ToolError):
            with self.session.acquire():
                pass
        self.assertEqual(self.events, [("login_failed", {"logins_today": 1, "error": "ToolError"})])

    def test_nothing_logs_in_while_the_context_has_not_approved_the_login(self) -> None:
        for value in (False, None, 1, "true"):
            with self.subTest(login_approved=value):
                session = service.MarketSession(
                    self.broker, self.budget, keeps_session=keeps_tool_errors, login_approved=value, today=self.day, clock=self.clock,
                    log=lambda event, **fields: self.events.append((event, fields)),
                )
                self.assertFalse(session.login_approved)
                for _ in range(3):
                    with self.assertRaises(service.ServiceError) as raised:
                        with session.acquire():
                            self.fail("no session may be handed out")
                    self.assertEqual((raised.exception.error_code, raised.exception.exit_code), ("market_login_not_approved", 5))
        # Refused before it is counted, tried or delayed: nothing reached the broker.
        self.assertEqual((self.broker.logins, self.budget.used(), self.events), (0, 0, []))
        self.assertTrue(self.session.login_approved)
        with self.session.acquire() as value:
            self.assertEqual(value, "session-1")

    def test_closing_twice_or_a_failing_logout_is_harmless(self) -> None:
        self.session.close("shutdown")
        with self.session.acquire():
            pass
        self.broker.fail_logout = True
        self.session.close("shutdown")
        self.session.close("shutdown")
        self.assertFalse(self.session.is_open)
        self.assertEqual(self.broker.logouts, 1)

    def test_closing_the_session_logs_out_at_the_broker(self) -> None:
        exits: list[tuple] = []

        class Manager:
            def __enter__(self) -> str:
                return "held"

            def __exit__(self, *exc_info) -> bool:
                exits.append(exc_info)
                return False

        # Kept alive here, so only the session's own call can count as the logout.
        manager = Manager()
        session = service.MarketSession(
            lambda: manager, self.budget, keeps_session=keeps_tool_errors, today=self.day, clock=self.clock, log=lambda *_a, **_k: None
        )
        with session.acquire() as value:
            self.assertEqual(value, "held")
        self.assertEqual(exits, [])
        session.close("shutdown")
        self.assertEqual(exits, [(None, None, None)])
        session.close("shutdown")
        self.assertEqual(len(exits), 1)

    def test_dropping_with_no_session_open_does_not_delay_a_login(self) -> None:
        self.session.drop("empty_answers")
        with self.session.acquire() as value:
            self.assertEqual(value, "session-1")


class MarketServiceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.clock = Clock()
        self.day = Day()
        # The wall clock: only the day session's bars look at the time of day.
        self.at = "14:02"
        self.broker = Broker()
        self.events: list[tuple[str, dict]] = []
        self.calls: list[dict] = []
        self.answers: list = []
        self.collectors: list = []
        self.released: list[str] = []
        log = lambda event, **fields: self.events.append((event, fields))  # noqa: E731
        self.budget = service.LoginBudget(Path(self.temp.name) / "logins.json", 40, today=self.day, clock=self.clock)
        self.session = service.MarketSession(
            self.broker, self.budget, keeps_session=keeps_tool_errors, today=self.day, clock=self.clock, log=log
        )
        self.service = service.MarketService(
            self.session,
            self.budget,
            {"quote": self.run_command, "session-evidence": self.run_command},
            watch=self.run_watch,
            window_envelope=self.window_envelope,
            envelope=envelope,
            tool_errors=(ToolError,),
            requests_per_minute=30,
            guard_seconds=None,
            today=self.day,
            clock=self.clock,
            now=self.wall_clock,
            log=log,
            check_path=Path(self.temp.name) / "opening-window-check.json",
        )

    def restarted(self) -> None:
        """The same host's service started again: a new process, the same state folder."""
        self.service = service.MarketService(
            self.session, self.budget, {"quote": self.run_command, "session-evidence": self.run_command},
            watch=self.run_watch, window_envelope=self.window_envelope, envelope=envelope, tool_errors=(ToolError,),
            guard_seconds=None, today=self.day, clock=self.clock, now=self.wall_clock,
            log=lambda event, **fields: self.events.append((event, fields)),
            check_path=Path(self.temp.name) / "opening-window-check.json",
        )

    def wall_clock(self) -> datetime:
        hour, minute = self.at.split(":")
        return datetime(self.day.value.year, self.day.value.month, self.day.value.day, int(hour), int(minute), 30, tzinfo=service.TAIPEI)

    def run_command(self, request: dict, provider) -> tuple[dict, int]:
        """Stand in for the Tool command: use the shared session, then answer as scripted."""
        self.calls.append(request)
        with provider() as session:
            answer = self.answers.pop(0) if self.answers else envelope(request["command"], data={"session": session, "n": len(self.calls)})
            if isinstance(answer, BaseException):
                raise answer
            return answer, 0

    def run_watch(self, request: dict, provider, collector) -> dict:
        """Stand in for the Tool's subscription: use the shared session, keep the collector."""
        self.calls.append(request)
        with provider():
            if self.answers and isinstance(self.answers[0], BaseException):
                raise self.answers.pop(0)
            self.collectors.append(collector)
            return {"contract": "TXFL6", "delivery_month": request["delivery_month"], "release": lambda: self.released.append(request["through"])}

    def window_envelope(self, request: dict, watched: dict, window: dict, evaluated_at: datetime) -> dict:
        return envelope("opening-window", data={"contract": watched["contract"], "evaluated_at": evaluated_at.isoformat(), **window})

    def watched(self, **changes) -> dict:
        """Watch the window before the open, feed it a whole opening, and move to 09:01."""
        self.at = "08:40"
        self.assertEqual(self.ask(**{**WATCH, **changes})["status"], "ok")
        opening_trades(self.collectors[-1], day=changes.get("date", "2026-11-16"))
        self.at = "09:01"
        return {**WINDOW, **changes}

    def ask(self, **fields) -> dict:
        raw = self.service.handle(line(**fields))
        self.assertTrue(raw.endswith(b"\n"))
        self.assertEqual(raw.count(b"\n"), 1)
        return json.loads(raw)

    def refused(self, raw: bytes) -> dict:
        answer = json.loads(self.service.handle(raw))
        self.assertEqual(answer["status"], "error")
        self.assertEqual((self.broker.logins, self.calls), (0, []), "a refused request must not reach the session")
        return answer["error"]

    def test_only_one_line_of_the_expected_json_is_read(self) -> None:
        self.assertEqual(self.refused(b'{"schema_version":1,"command":"status"}')["code"], "request_invalid")
        self.assertEqual(self.refused(b"not json\n")["code"], "request_invalid")
        self.assertEqual(self.refused(b"\xff\xfe\n")["code"], "request_invalid")
        self.assertEqual(self.refused(b"[1]\n")["code"], "request_invalid")
        self.assertEqual(self.refused(b" " * service.MAX_REQUEST_BYTES + b"\n")["code"], "request_invalid")
        # Valid JSON is refused for its size alone.
        padded = line(command="status")[:-1] + b" " * service.MAX_REQUEST_BYTES + b"\n"
        self.assertEqual(self.refused(padded)["code"], "request_invalid")
        self.assertEqual(json.loads(self.service.handle(line(command="status")))["status"], "ok")
        self.assertEqual(self.refused(line(**QUOTE).replace(b'"schema_version": 1', b'"schema_version": 2'))["code"], "request_invalid")
        self.assertEqual(self.refused(line(**QUOTE).replace(b'"schema_version": 1', b'"schema_version": true'))["code"], "request_invalid")
        self.assertEqual(self.refused(line(**QUOTE).replace(b'"schema_version": 1', b'"schema_version": "1"'))["code"], "request_invalid")

    def test_requests_outside_the_fixed_list_are_refused(self) -> None:
        for command in ("contracts", "kbars", "session_evidence", "execution-submit", "serve", "", None, 7, ["quote"]):
            with self.subTest(command=command):
                self.assertEqual(self.refused(line(command=command))["code"], "request_command_not_allowed")
        self.assertEqual(self.refused(b'{"schema_version":1}\n')["code"], "request_command_not_allowed")

    def test_a_request_must_carry_exactly_its_fields_with_valid_values(self) -> None:
        self.assertEqual(self.refused(line(**QUOTE, contract="TMFR1"))["code"], "request_invalid")
        self.assertEqual(self.refused(line(**QUOTE, output="/tmp/x.json"))["code"], "request_invalid")
        self.assertEqual(self.refused(line(command="status", product="TMF"))["code"], "request_invalid")
        # The day session's bars name two months and a date: no contract code, no file, no retry count, no rehearsal.
        for extra in ({"near_contract": "TMFR1"}, {"output": "/tmp/x.json"}, {"max_attempts": 3}, {"allow_historical_rehearsal": True}):
            self.assertEqual(self.refused(line(**EVIDENCE, **extra))["code"], "request_invalid")
        self.assertEqual(self.refused(line(**{name: value for name, value in EVIDENCE.items() if name != "next_month"}))["code"], "request_invalid")
        missing = {name: value for name, value in QUOTE.items() if name != "max_age_seconds"}
        self.assertEqual(self.refused(line(**missing))["code"], "request_invalid")
        bad_values = [
            (QUOTE, "product", "MXF"), (QUOTE, "product", "tmf"), (QUOTE, "product", ["TMF"]),
            (QUOTE, "delivery_month", "202613"), (QUOTE, "delivery_month", "2026-12"), (QUOTE, "delivery_month", 202612),
            (QUOTE, "delivery_month", "TMFR1"), (QUOTE, "delivery_month", "202612\n"),
            (QUOTE, "max_age_seconds", 0), (QUOTE, "max_age_seconds", 301), (QUOTE, "max_age_seconds", True), (QUOTE, "max_age_seconds", "15"),
            (QUOTE, "max_age_seconds", 15.0),
            (WINDOW, "date", "2026-02-30"), (WINDOW, "date", "20261116"), (WINDOW, "date", None),
            (WINDOW, "through", "9:00"), (WINDOW, "through", "24:00"), (WINDOW, "through", "09:00:00"),
            # Outside what the Tool reads as an opening window: refused before the broker is asked.
            (WINDOW, "through", "08:45"), (WINDOW, "through", "09:16"), (WINDOW, "through", "13:30"), (WINDOW, "through", "00:00"),
            (EVIDENCE, "product", "MXF"), (EVIDENCE, "date", "2026/11/16"), (EVIDENCE, "date", 20261116),
            (EVIDENCE, "near_month", "TMFR1"), (EVIDENCE, "near_month", "202613"), (EVIDENCE, "near_month", 202612),
            (EVIDENCE, "next_month", "TMFR2"), (EVIDENCE, "next_month", "2027-01"), (EVIDENCE, "next_month", None),
        ]
        for base, name, value in bad_values:
            with self.subTest(field=name, value=value):
                error = self.refused(line(**{**base, name: value}))
                self.assertEqual((error["code"], error["details"]), ("request_invalid", {"field": name}))

    def test_a_quote_is_answered_through_the_shared_session(self) -> None:
        answer = self.ask(**QUOTE)
        self.assertEqual((answer["status"], answer["command"]), ("ok", "quote"))
        self.assertEqual(answer["data"], {"session": "session-1", "n": 1})
        self.assertEqual(self.calls, [{"schema_version": 1, **QUOTE}])
        self.clock.advance(60)
        self.assertEqual(self.ask(**QUOTE)["data"], {"session": "session-1", "n": 2})
        self.assertEqual(self.broker.logins, 1)

    def test_bots_asking_in_the_same_moment_cost_one_broker_query(self) -> None:
        first = self.ask(**QUOTE)
        self.clock.advance(1.9)
        self.assertEqual(self.ask(**QUOTE), first)
        self.assertEqual(len(self.calls), 1)
        other = self.ask(**{**QUOTE, "product": "TX"})
        self.assertEqual(other["data"]["n"], 2)
        self.clock.advance(0.2)
        self.assertEqual(self.ask(**QUOTE)["data"]["n"], 3)
        self.assertEqual(self.ask(command="status")["data"]["requests_served"], 4)

    def test_a_stale_quote_is_passed_on_as_stale(self) -> None:
        self.answers.append(envelope("quote", status="stale", data={"observation": {"fresh": False}}))
        self.assertEqual(self.ask(**QUOTE)["status"], "stale")

    def test_quotes_too_old_to_reuse_are_not_kept(self) -> None:
        for index in range(5):
            self.assertEqual(self.ask(**{**QUOTE, "max_age_seconds": index + 1})["status"], "ok")
            self.clock.advance(3)
        self.assertEqual(len(self.service._quotes), 1)

    def test_an_opening_window_is_only_for_today(self) -> None:
        for command in ("opening-window", "opening-window-watch"):
            answer = self.ask(**{**WINDOW, "command": command, "date": "2026-11-13"})
            self.assertEqual(answer["error"]["code"], "opening_window_date_not_current")
        self.assertEqual((self.calls, self.broker.logins), ([], 0))

    def test_a_watched_window_is_answered_from_its_trades_and_never_from_the_broker(self) -> None:
        window = self.watched()
        self.assertEqual((self.broker.logins, self.calls), (1, [{"schema_version": 1, **WATCH}]))
        answer = self.ask(**window)
        self.assertEqual((answer["status"], answer["command"]), ("ok", "opening-window"))
        data = answer["data"]
        self.assertEqual((data["contract"], data["bar_count"], data["bar_label"], data["bars_basis"], data["trade_count"]), ("TXFL6", 15, "minute_end", "realtime_trades", 30))
        self.assertEqual((data["first_bar_at"], data["last_bar_at"]), ("2026-11-16T08:46:00+08:00", "2026-11-16T09:00:00+08:00"))
        first, last = data["bars"][0], data["bars"][-1]
        self.assertEqual(first, {"timestamp": "2026-11-16T08:46:00+08:00", "open": 27045.0, "high": 27046.0, "low": 27045.0, "close": 27046.0, "volume": 3.0, "amount": 27045.0 * 200 + 27046.0 * 400})
        self.assertEqual((last["open"], last["close"]), (27059.0, 27060.0))
        # The same hash the signal runtime recomputes over the bars.
        self.assertEqual(data["bars_sha256"], service.hashlib.sha256(json.dumps(data["bars"], ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")).hexdigest())
        # Kept for the day; asking again, or a quote in between, costs nothing more.
        self.clock.advance(3600)
        self.assertEqual(self.ask(**window), answer)
        self.assertEqual(len(self.calls), 1)

    def test_a_window_nobody_watched_is_refused_without_asking_the_broker(self) -> None:
        self.at = "09:01"
        answer = self.ask(**WINDOW)
        self.assertEqual((answer["status"], answer["error"]["code"]), ("error", "opening_window_not_watched"))
        # Another end or month than the one watched was not watched either.
        self.watched()
        for other in ({"through": "09:15"}, {"delivery_month": "202701"}, {"product": "TMF"}):
            self.assertEqual(self.ask(**{**WINDOW, **other})["error"]["code"], "opening_window_not_watched")
        self.assertEqual(len(self.calls), 1)

    def test_a_watch_is_taken_only_before_the_open(self) -> None:
        for clock, accepted in (("08:29", False), ("08:30", True), ("08:43", True), ("08:44", False), ("08:45", False), ("09:01", False), ("14:00", False)):
            with self.subTest(clock=clock):
                self.setUp()
                self.at = clock
                answer = self.ask(**WATCH)
                if accepted:
                    self.assertEqual((answer["status"], answer["data"]["watching"]), ("ok", True))
                    self.assertEqual({name: answer["data"][name] for name in ("read_only", "account_queries", "subscribe_trade", "order_effect")},
                                     {"read_only": True, "account_queries": False, "subscribe_trade": False, "order_effect": "none"})
                else:
                    self.assertEqual((answer["error"]["code"], answer["error"]["details"]), ("opening_window_watch_closed", {"opens": "08:30", "closes": "08:44"}))
                    self.assertEqual((self.calls, self.broker.logins), ([], 0))

    def test_watching_again_is_answered_from_memory_even_after_the_open(self) -> None:
        self.at = "08:40"
        first = self.ask(**WATCH)
        for clock in ("08:41", "08:50", "09:05"):
            self.at = clock
            self.assertEqual(self.ask(**WATCH), first)
        self.assertEqual((len(self.calls), len(self.collectors), self.broker.logins), (1, 1, 1))

    def test_a_failed_watch_is_tried_again_and_stops_being_tried(self) -> None:
        self.at = "08:35"
        self.answers = [ToolError("contract_not_found")] * service.WATCH_ATTEMPTS_PER_DAY
        for _ in range(service.WATCH_ATTEMPTS_PER_DAY):
            self.assertEqual(self.ask(**WATCH)["error"]["code"], "contract_not_found")
            self.clock.advance(10)
        answer = self.ask(**WATCH)
        self.assertEqual((answer["error"]["code"], answer["error"]["details"]), ("opening_window_watch_attempts_exhausted", {"limit": service.WATCH_ATTEMPTS_PER_DAY}))
        self.assertEqual((len(self.calls), self.collectors), (service.WATCH_ATTEMPTS_PER_DAY, []))
        self.at = "09:01"
        self.assertEqual(self.ask(**WINDOW)["error"]["code"], "opening_window_not_watched")

    def test_only_a_few_windows_are_watched_at_once(self) -> None:
        self.at = "08:40"
        self.assertEqual(self.ask(**WATCH)["status"], "ok")
        self.assertEqual(self.ask(**{**WATCH, "product": "TMF"})["status"], "ok")
        answer = self.ask(**{**WATCH, "through": "09:15"})
        self.assertEqual((answer["error"]["code"], answer["error"]["details"]), ("opening_window_watch_limit", {"limit": service.WATCH_LIMIT}))
        self.assertEqual(len(self.calls), service.WATCH_LIMIT)

    def test_a_window_is_refused_until_its_last_bar_is_complete(self) -> None:
        window = self.watched()
        for clock in ("08:50", "09:00"):
            self.at = clock
            self.assertEqual(self.ask(**window)["error"]["code"], "opening_window_incomplete")
        self.at = "09:01"
        self.assertEqual(self.ask(**window)["status"], "ok")

    def test_a_window_with_a_minute_without_trades_is_refused(self) -> None:
        self.at = "08:40"
        self.ask(**WATCH)
        opening_trades(self.collectors[0], skip=("08:53",))
        self.at = "09:01"
        answer = self.ask(**WINDOW)
        self.assertEqual((answer["error"]["code"], answer["error"]["details"]), ("opening_window_watch_lost", {"reason": "trade_gap"}))
        # A refusal is not kept: it is the same refusal when asked again.
        self.assertEqual(self.ask(**WINDOW)["error"]["code"], "opening_window_watch_lost")

    def test_a_window_whose_end_was_not_seen_is_refused_until_it_is(self) -> None:
        self.at = "08:40"
        self.ask(**WATCH)
        opening_trades(self.collectors[0], end=False)
        self.at = "09:01"
        self.assertEqual(self.ask(**WINDOW)["error"]["code"], "opening_window_end_not_seen")
        self.assertEqual(self.ask(command="status")["data"]["opening_window_watch"], "incomplete")
        self.collectors[0].add(*trade("09:00:00", 28000.0), simulated=False)
        self.assertEqual(self.ask(**WINDOW)["status"], "ok")

    def test_the_session_is_kept_while_a_window_is_watched_and_let_go_after(self) -> None:
        self.at = "08:40"
        self.ask(**WATCH)
        # 08:40:30 to 09:00:00 is 1170 s; the session is held 120 s past that.
        self.clock.advance(1170 + 119)
        self.service.tick()
        self.assertTrue(self.session.is_open)
        self.clock.advance(1)
        self.service.tick()
        self.assertFalse(self.session.is_open)
        self.assertEqual(self.events[-1], ("logout", {"reason": "idle"}))

    def test_the_subscription_is_ended_once_a_trade_from_after_the_window_has_arrived(self) -> None:
        self.at = "08:40"
        self.ask(**WATCH)
        opening_trades(self.collectors[0], end=False)
        self.at = "09:00"
        self.service.tick()
        # 09:00 on the clock is not enough: a trade of 08:59:59 may still be on its way.
        self.assertEqual(self.released, [])
        self.collectors[0].add(*trade("09:00:00", 28000.0), simulated=False)
        self.service.tick()
        self.service.tick()
        self.assertEqual(self.released, ["09:00"])

    def test_without_that_trade_the_subscription_is_ended_a_minute_after_the_window(self) -> None:
        self.at = "08:40"
        self.ask(**WATCH)
        self.at = "09:00"
        self.service.tick()
        self.assertEqual(self.released, [])
        self.at = "09:01"
        self.service.tick()
        self.service.tick()
        self.assertEqual(self.released, ["09:00"])

    def test_a_session_that_ends_before_the_last_bar_loses_the_window(self) -> None:
        self.at = "08:40"
        self.ask(**WATCH)
        opening_trades(self.collectors[0], end=False)
        self.at = "08:50"
        # A quote the broker did not answer drops the shared session.
        self.answers.append(RuntimeError("PRIVATE"))
        self.assertEqual(self.ask(**QUOTE)["error"]["code"], "internal_error")
        self.assertFalse(self.session.is_open)
        self.at = "09:01"
        answer = self.ask(**WINDOW)
        self.assertEqual((answer["error"]["code"], answer["error"]["details"]), ("opening_window_watch_lost", {"reason": "session_closed"}))
        self.assertEqual(self.ask(command="status")["data"]["opening_window_watch"], "lost")
        # The subscription went with the session: there is nothing left to end, and no login is made to end it.
        self.service.tick()
        self.assertEqual((self.released, self.broker.logins), ([], 1))
        # It is not watched again today: the opening trade cannot be had back, and asking again says so.
        self.at = "08:43"
        again = self.ask(**WATCH)
        self.assertEqual((again["error"]["code"], again["error"]["details"]), ("opening_window_watch_lost", {"reason": "session_closed"}))
        self.assertEqual(len(self.collectors), 1)

    def test_a_session_that_ends_after_the_last_bar_keeps_the_window(self) -> None:
        window = self.watched()
        self.session.close("idle")
        self.assertEqual(self.ask(**window)["status"], "ok")

    def test_yesterdays_windows_and_watches_are_forgotten(self) -> None:
        window = self.watched()
        self.ask(**window)
        self.day.value = date(2026, 11, 17)
        self.service.tick()
        self.assertEqual(self.ask(**window)["error"]["code"], "opening_window_date_not_current")
        self.assertEqual(self.ask(**{**window, "date": "2026-11-17"})["error"]["code"], "opening_window_not_watched")
        self.assertEqual(self.ask(command="status")["data"]["opening_window_watch"], "none")
        again = self.watched(date="2026-11-17")
        self.assertEqual(self.ask(**again)["data"]["first_bar_at"], "2026-11-17T08:46:00+08:00")

    def test_the_days_own_bars_are_compared_with_the_watched_window(self) -> None:
        def reference(changed: dict | None = None, *, normalization: str = "taipei_wall_clock_epoch_repaired_bar_end", month: str = "202612") -> dict:
            bars = [
                {"timestamp": f"2026-11-16T08:{minute}:00+08:00", "open": 27000.0 + minute, "high": 27001.0 + minute, "low": 27000.0 + minute,
                 "close": 27001.0 + minute, "volume": 9.0, "timestamp_normalization": normalization}
                for minute in range(45, 60)
            ]
            for index, fields in (changed or {}).items():
                bars[index].update(fields)
            return envelope("session-evidence", data={"contracts": [{"delivery_month": month, "bars": bars}, {"delivery_month": "202701", "bars": []}]})

        evidence = {**EVIDENCE, "product": "TX"}
        cases = (
            (reference(), ("match", 0, "match")),
            # A different volume is not a different price.
            (reference({3: {"high": 27999.0}}), ("mismatch", 1, "match")),
            (reference({0: {"open": 26000.0, "low": 26000.0}, 14: {"close": 27500.0}}), ("mismatch", 2, "mismatch")),
            # Bars stamped another way, or of another month, are not this window's reference.
            (reference(normalization="taipei_wall_clock_epoch_repaired"), ("not_compared", 0, "")),
            (reference(month="202611"), ("not_compared", 0, "")),
        )
        for answer, expected in cases:
            with self.subTest(expected=expected):
                self.setUp()
                self.watched()
                self.assertEqual(self.ask(command="status")["data"]["opening_window_check"], "not_compared")
                self.at = "14:02"
                self.answers.append(answer)
                self.assertEqual(self.ask(**evidence)["status"], "ok")
                status = self.ask(command="status")["data"]
                self.assertEqual(
                    (status["opening_window_watch"], status["opening_window_check"], status["opening_window_check_differing_bars"], status["opening_window_check_signal_prices"]),
                    ("complete", *expected),
                )
        # Another product's bars say nothing about a TX window; a window that never completed has nothing to compare.
        self.setUp()
        self.watched()
        self.at = "14:02"
        self.answers.append(reference())
        self.ask(**EVIDENCE)
        self.assertEqual(self.ask(command="status")["data"]["opening_window_check"], "not_compared")
        self.setUp()
        self.at = "08:40"
        self.ask(**WATCH)
        self.at = "14:02"
        self.answers.append(reference())
        self.ask(**evidence)
        status = self.ask(command="status")["data"]
        self.assertEqual((status["opening_window_watch"], status["opening_window_check"]), ("incomplete", "not_compared"))

    def test_the_days_comparison_is_still_reported_after_a_restart_that_day_and_not_the_next(self) -> None:
        bars = [
            {"timestamp": f"2026-11-16T08:{minute}:00+08:00", "open": 27000.0 + minute, "high": 27001.0 + minute, "low": 27000.0 + minute,
             "close": 27001.0 + minute, "volume": 9.0, "timestamp_normalization": "taipei_wall_clock_epoch_repaired_bar_end"}
            for minute in range(45, 60)
        ]
        bars[3]["high"] = 27999.0
        self.watched()
        self.at = "14:02"
        self.answers.append(envelope("session-evidence", data={"contracts": [{"delivery_month": "202612", "bars": bars}]}))
        self.ask(**{**EVIDENCE, "product": "TX"})
        self.restarted()
        status = self.ask(command="status")["data"]
        self.assertEqual(
            (status["opening_window_watch"], status["opening_window_check"], status["opening_window_check_differing_bars"], status["opening_window_check_signal_prices"]),
            ("none", "mismatch", 1, "match"),
        )
        self.day.value = date(2026, 11, 17)
        self.restarted()
        self.assertEqual(self.ask(command="status")["data"]["opening_window_check"], "not_compared")

    def test_a_comparison_that_cannot_be_saved_leaves_no_older_result_behind(self) -> None:
        path = Path(self.temp.name) / "opening-window-check.json"
        path.write_text('{"date":"2026-11-16","result":"match","differing_bars":0,"signal_prices":"match"}', encoding="utf-8")
        self.restarted()
        bars = [
            {"timestamp": f"2026-11-16T08:{minute}:00+08:00", "open": 26000.0, "high": 27001.0 + minute, "low": 26000.0,
             "close": 27001.0 + minute, "volume": 9.0, "timestamp_normalization": "taipei_wall_clock_epoch_repaired_bar_end"}
            for minute in range(45, 60)
        ]
        self.watched()
        self.at = "14:02"
        self.answers.append(envelope("session-evidence", data={"contracts": [{"delivery_month": "202612", "bars": bars}]}))
        with patch.object(service.os, "replace", side_effect=OSError("disk full")):
            self.assertEqual(self.ask(**{**EVIDENCE, "product": "TX"})["status"], "ok")
        self.assertEqual(self.ask(command="status")["data"]["opening_window_check"], "mismatch")
        self.assertIn(("opening_window_check_unsaved", {}), self.events)
        self.assertFalse(path.exists())
        self.restarted()
        self.assertEqual(self.ask(command="status")["data"]["opening_window_check"], "not_compared")

    def test_a_saved_comparison_that_cannot_be_read_is_none(self) -> None:
        path = Path(self.temp.name) / "opening-window-check.json"
        for saved in ("not json", "[]", '{"date":"2026-11-16","result":"match","differing_bars":31,"signal_prices":"match"}',
                      '{"date":"2026-11-16","result":"PRIVATE","differing_bars":0,"signal_prices":"match"}',
                      '{"date":"2026-11-16","result":"match","differing_bars":true,"signal_prices":"match"}',
                      '{"date":"2026-11-16","result":"match","differing_bars":0}'):
            with self.subTest(saved=saved):
                path.write_text(saved, encoding="utf-8")
                self.restarted()
                self.assertEqual(self.ask(command="status")["data"]["opening_window_check"], "not_compared")
        path.write_text('{"date":"2026-11-16","result":"match","differing_bars":0,"signal_prices":"match"}', encoding="utf-8")
        self.restarted()
        self.assertEqual(self.ask(command="status")["data"]["opening_window_check"], "match")
        # A link in its place is not followed.
        target = Path(self.temp.name) / "elsewhere.json"
        target.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
        path.unlink()
        path.symlink_to(target)
        self.restarted()
        self.assertEqual(self.ask(command="status")["data"]["opening_window_check"], "not_compared")

    def test_the_day_sessions_bars_are_asked_once_a_day_when_they_work(self) -> None:
        first = self.ask(**EVIDENCE)
        self.assertEqual((first["status"], first["command"], self.calls), ("ok", "session-evidence", [{"schema_version": 1, **EVIDENCE}]))
        self.clock.advance(600)
        self.assertEqual(self.ask(**EVIDENCE), first)
        # What was read is still handed out after the night session has opened.
        self.at = "15:12"
        self.assertEqual(self.ask(**EVIDENCE), first)
        self.assertEqual((len(self.calls), self.broker.logins), (1, 1))
        # Another product is another request.
        self.at = "14:02"
        self.assertEqual(self.ask(**{**EVIDENCE, "product": "TX"})["data"]["n"], 2)

    def test_the_day_sessions_bars_are_only_for_today_and_two_months_in_order(self) -> None:
        answer = self.ask(**{**EVIDENCE, "date": "2026-11-13"})
        self.assertEqual(answer["error"]["code"], "session_evidence_date_not_current")
        for near, following in (("202612", "202612"), ("202701", "202612")):
            answer = self.ask(**{**EVIDENCE, "near_month": near, "next_month": following})
            self.assertEqual((answer["error"]["code"], answer["error"]["details"]), ("request_invalid", {"field": "next_month"}))
        self.assertEqual((self.calls, self.broker.logins), ([], 0))

    def test_the_day_sessions_bars_are_read_only_between_the_close_and_the_night_open(self) -> None:
        self.assertEqual((service.SESSION_EVIDENCE_OPENS, service.SESSION_EVIDENCE_CLOSES), ("13:45", "14:55"))
        for at in ("00:00", "08:44", "09:01", "13:44", "14:55", "15:00", "23:59"):
            self.at = at
            answer = self.ask(**EVIDENCE)
            self.assertEqual((answer["error"]["code"], answer["error"]["details"]), ("session_evidence_window_closed", {"opens": "13:45", "closes": "14:55"}), at)
        self.assertEqual((self.calls, self.broker.logins), ([], 0))
        # A refusal for the hour is not one of the day's attempts.
        for index, at in enumerate(("13:45", "14:54")):
            self.at = at
            self.assertEqual(self.ask(**{**EVIDENCE, "product": ("TMF", "TX")[index]})["status"], "ok", at)
        self.assertEqual(len(self.calls), 2)

    def test_only_good_day_session_bars_are_kept(self) -> None:
        self.answers.append(envelope("session-evidence", status="stale", data={"n": 0}))
        self.assertEqual(self.ask(**EVIDENCE)["status"], "stale")
        again = self.ask(**EVIDENCE)
        self.assertEqual((again["status"], len(self.calls)), ("ok", 2))
        self.assertEqual(self.ask(**EVIDENCE), again)
        self.assertEqual(len(self.calls), 2)

    def test_failing_day_session_bars_stop_being_asked(self) -> None:
        self.assertEqual(service.SESSION_EVIDENCE_ATTEMPTS_PER_DAY, 3)
        self.answers = [ToolError("day_session_evidence_unavailable")] * service.SESSION_EVIDENCE_ATTEMPTS_PER_DAY
        for _ in range(service.SESSION_EVIDENCE_ATTEMPTS_PER_DAY):
            self.assertEqual(self.ask(**EVIDENCE)["error"]["code"], "day_session_evidence_unavailable")
            self.clock.advance(600)
        answer = self.ask(**EVIDENCE)
        self.assertEqual(
            (answer["error"]["code"], answer["error"]["details"]),
            ("session_evidence_attempts_exhausted", {"limit": service.SESSION_EVIDENCE_ATTEMPTS_PER_DAY}),
        )
        self.assertEqual(len(self.calls), service.SESSION_EVIDENCE_ATTEMPTS_PER_DAY)
        # The other product, and tomorrow, are separate.
        self.assertEqual(self.ask(**{**EVIDENCE, "product": "TX"})["status"], "ok")
        self.day.value = date(2026, 11, 17)
        self.service.tick()
        self.assertEqual(self.ask(**{**EVIDENCE, "date": "2026-11-17"})["status"], "ok")

    def test_all_day_session_bars_together_stop_being_asked(self) -> None:
        # A caller that keeps changing the months gets no more broker queries
        # than the day's total: each request is two whole-day kbars queries.
        self.assertEqual(service.SESSION_EVIDENCE_ATTEMPTS_PER_DAY_ALL, 6)
        answered = self.ask(**EVIDENCE)
        self.assertEqual(answered["status"], "ok")
        variants = [
            {**EVIDENCE, "product": product, "near_month": near, "next_month": following}
            for product in ("TX", "TMF") for near, following in (("202611", "202612"), ("202612", "202702"), ("202701", "202702"), ("202702", "202703"))
        ]
        self.assertGreater(len(variants), service.SESSION_EVIDENCE_ATTEMPTS_PER_DAY_ALL)
        asked = 1
        for variant in variants:
            self.clock.advance(60)
            self.answers.append(ToolError("contract_not_found"))
            answer = self.ask(**variant)
            if asked < service.SESSION_EVIDENCE_ATTEMPTS_PER_DAY_ALL:
                asked += 1
                self.assertEqual(answer["error"]["code"], "contract_not_found")
            else:
                self.answers.pop()
                self.assertEqual(
                    (answer["error"]["code"], answer["error"]["details"]),
                    ("session_evidence_attempts_exhausted", {"limit": service.SESSION_EVIDENCE_ATTEMPTS_PER_DAY_ALL}),
                )
        self.assertEqual(len(self.calls), service.SESSION_EVIDENCE_ATTEMPTS_PER_DAY_ALL)
        # What was already answered is still given from memory; quotes have their own count.
        self.assertEqual(self.ask(**EVIDENCE), answered)
        self.assertEqual(self.ask(**QUOTE)["status"], "ok")
        self.day.value = date(2026, 11, 17)
        self.service.tick()
        self.assertEqual(self.ask(**{**EVIDENCE, "date": "2026-11-17"})["status"], "ok")

    def paused(self) -> int:
        """A quote now is refused for the pause before the next login: the seconds it is told to wait."""
        answer = self.ask(**QUOTE)
        self.assertEqual((answer["status"], (answer["error"] or {}).get("code")), ("error", "market_login_backoff"))
        return answer["error"]["details"]["retry_after_seconds"]

    def test_failing_day_session_bars_do_not_lengthen_the_pause_the_bots_logins_meet(self) -> None:
        # The bars are asked a few times in an afternoon in which no bot asks
        # anything, so no answer in between would clear the count of failures.
        waits = []
        for _ in range(service.SESSION_EVIDENCE_ATTEMPTS_PER_DAY):
            self.answers.append(RuntimeError("the data service"))
            self.assertEqual(self.ask(**EVIDENCE)["error"]["code"], "internal_error")
            self.assertFalse(self.session.is_open)
            waits.append(self.paused())
            self.clock.advance(600)
        # Each failure delays the login that replaces its session as a first failure does.
        self.assertEqual(waits, [31, 31, 31])
        # A login that fails for the bars is not counted either.
        self.broker.fail_login = RuntimeError("no login")
        self.assertEqual(self.ask(**{**EVIDENCE, "product": "TX"})["error"]["code"], "internal_error")
        self.assertEqual(self.paused(), 31)
        self.broker.fail_login = None
        # At the night open a bot's failing request is a first failure too...
        self.at = "15:00"
        self.clock.advance(600)
        self.answers.append(RuntimeError("a quote"))
        self.assertEqual(self.ask(**QUOTE)["error"]["code"], "internal_error")
        self.assertEqual(self.paused(), 31)
        # ...and the bots' own failures still add up from there.
        self.clock.advance(31)
        self.answers.append(RuntimeError("another quote"))
        self.assertEqual(self.ask(**QUOTE)["error"]["code"], "internal_error")
        self.assertEqual(self.paused(), 61)

    def test_failing_day_session_bars_leave_the_count_of_the_bots_failures_as_it_was(self) -> None:
        for wait in (31, 61):
            self.answers.append(RuntimeError("a quote"))
            self.assertEqual(self.ask(**QUOTE)["error"]["code"], "internal_error")
            self.assertEqual(self.paused(), wait)
            self.clock.advance(wait)
        # After two failures in a row the bars fail: the pause that sets is the next step up...
        self.answers.append(RuntimeError("the data service"))
        self.assertEqual(self.ask(**EVIDENCE)["error"]["code"], "internal_error")
        self.assertEqual(self.paused(), 121)
        # ...and the bots' next failure is their third, not their fourth.
        self.clock.advance(121)
        self.answers.append(RuntimeError("a third quote"))
        self.assertEqual(self.ask(**QUOTE)["error"]["code"], "internal_error")
        self.assertEqual(self.paused(), 121)

    def test_yesterdays_day_session_bars_are_forgotten(self) -> None:
        self.ask(**EVIDENCE)
        self.assertEqual(len(self.service._sessions), 1)
        self.day.value = date(2026, 11, 17)
        self.service.tick()
        # Some hundred kilobytes a day would otherwise stay in memory until the restart.
        self.assertEqual(self.service._sessions, {})
        self.assertEqual(self.ask(**EVIDENCE)["error"]["code"], "session_evidence_date_not_current")
        self.assertEqual(self.ask(**{**EVIDENCE, "date": "2026-11-17"})["data"]["n"], 2)

    def test_day_session_bars_count_as_a_broker_query_and_a_busy_minute_is_not_an_attempt(self) -> None:
        for index in range(30):
            self.assertEqual(self.ask(**{**QUOTE, "max_age_seconds": index + 1})["status"], "ok")
        for _ in range(service.SESSION_EVIDENCE_ATTEMPTS_PER_DAY + 1):
            self.assertEqual(self.ask(**EVIDENCE)["error"]["code"], "market_service_busy")
        self.assertEqual(len(self.calls), 30)
        self.clock.advance(60)
        self.assertEqual(self.ask(**EVIDENCE)["status"], "ok")
        self.assertEqual(len(self.calls), 31)

    def test_broker_queries_per_minute_are_capped(self) -> None:
        for index in range(30):
            self.assertEqual(self.ask(**{**QUOTE, "max_age_seconds": index + 1})["status"], "ok")
        answer = self.ask(**{**QUOTE, "max_age_seconds": 40})
        self.assertEqual((answer["error"]["code"], answer["error"]["details"]), ("market_service_busy", {"requests_per_minute": 30}))
        self.assertEqual(len(self.calls), 30)
        # An answer from memory costs no query and is still given.
        self.assertEqual(self.ask(**{**QUOTE, "max_age_seconds": 30})["status"], "ok")
        self.clock.advance(59)
        self.assertEqual(self.ask(**{**QUOTE, "max_age_seconds": 40})["error"]["code"], "market_service_busy")
        self.assertEqual(len(self.calls), 30)
        self.clock.advance(1)
        self.assertEqual(self.ask(**{**QUOTE, "max_age_seconds": 40})["status"], "ok")

    def test_status_reports_without_logging_in(self) -> None:
        answer = self.ask(command="status")
        self.assertEqual(answer["command"], "serve-status")
        self.assertEqual(
            answer["data"],
            {
                "session_open": False, "login_approved": True, "logins_today": 0, "daily_login_limit": 40, "uptime_seconds": 0,
                "requests_served": 0, "requests_failed": 0,
                "last_error": "", "last_error_command": "", "last_error_stage": "", "last_error_exception": "",
                "opening_window_watch": "none", "opening_window_check": "not_compared",
                "opening_window_check_differing_bars": 0, "opening_window_check_signal_prices": "",
                "read_only": True, "account_queries": False, "order_effect": "none",
            },
        )
        self.assertEqual(self.broker.logins, 0)
        self.ask(**QUOTE)
        self.answers.append(ToolError("quote_price_invalid"))
        self.clock.advance(5)
        self.ask(**QUOTE)
        data = self.ask(command="status")["data"]
        self.assertEqual(
            (data["session_open"], data["logins_today"], data["requests_served"], data["requests_failed"], data["last_error"], data["uptime_seconds"]),
            (True, 1, 1, 1, "quote_price_invalid", 5),
        )

    def test_a_tool_error_is_passed_on_with_its_code_message_and_details(self) -> None:
        self.answers.append(ToolError("contract_not_found", "找不到唯一的指定月份期貨契約", {"hint": 1}))
        answer = self.ask(**QUOTE)
        self.assertEqual(answer["status"], "error")
        self.assertEqual(answer["error"], {"code": "contract_not_found", "message": "找不到唯一的指定月份期貨契約", "details": {"hint": 1}})
        self.assertEqual(self.events[-1], ("request_failed", {"command": "quote", "error": "contract_not_found"}))
        self.assertTrue(self.session.is_open)

    def test_an_unexpected_failure_names_its_class_only_and_replaces_the_session(self) -> None:
        self.answers.append(RuntimeError("PRIVATE sdk message"))
        raw = self.service.handle(line(**QUOTE))
        answer = json.loads(raw)
        self.assertEqual(answer["error"]["code"], "internal_error")
        self.assertEqual(answer["error"]["details"], {"exception_type": "RuntimeError"})
        self.assertNotIn(b"PRIVATE", raw)
        self.assertNotIn("PRIVATE", json.dumps(self.events))
        self.assertFalse(self.session.is_open)
        self.assertEqual(self.ask(**{**QUOTE, "product": "TX"})["error"]["code"], "market_login_backoff")

    def test_an_exception_that_is_not_the_tools_own_is_never_passed_on(self) -> None:
        # An SDK or library exception may carry fields with the same names.
        class Foreign(Exception):
            error_code = "looks_like_a_code"
            message = "PRIVATE sdk text"
            details = {"account": "PRIVATE"}

        self.answers.append(Foreign("PRIVATE"))
        raw = self.service.handle(line(**QUOTE))
        answer = json.loads(raw)
        self.assertEqual(answer["error"]["code"], "internal_error")
        self.assertEqual(answer["error"]["details"], {"exception_type": "Foreign"})
        self.assertNotIn(b"PRIVATE", raw)
        self.assertNotIn(b"looks_like_a_code", raw)
        self.assertEqual(self.events[-1], ("request_failed", {"command": "quote", "error": "internal_error", "exception_type": "Foreign"}))
        status = self.ask(command="status")["data"]
        self.assertEqual(
            (status["last_error"], status["last_error_command"], status["last_error_stage"], status["last_error_exception"]),
            ("internal_error", "quote", "", "Foreign"),
        )
        self.assertFalse(self.session.is_open)

    def test_the_log_says_at_which_step_a_tool_failure_happened_and_nothing_else(self) -> None:
        # A Tool command can fail as internal_error with the step it stopped at
        # (tools/market/bin/market.py); on the host the journal is where that is read.
        self.answers.append(ToolError("internal_error", "讀取發生未預期錯誤", {"failure_stage": "kbars_request", "exception_type": "TimeoutError"}))
        answer = self.ask(**EVIDENCE)
        self.assertEqual(answer["error"]["details"], {"failure_stage": "kbars_request", "exception_type": "TimeoutError"})
        self.assertEqual(
            self.events[-1],
            ("request_failed", {"command": "session-evidence", "error": "internal_error", "failure_stage": "kbars_request", "exception_type": "TimeoutError"}),
        )
        # The host's bot-status reads the same three words from the status answer.
        status = self.ask(command="status")["data"]
        self.assertEqual(
            (status["last_error"], status["last_error_command"], status["last_error_stage"], status["last_error_exception"]),
            ("internal_error", "session-evidence", "kbars_request", "TimeoutError"),
        )
        # Anything that is not one word stays out of the journal, and so does every other detail.
        for stage, kind in (("PRIVATE sdk text", "TimeoutError"), ("x" * 65, 7), ({"nested": 1}, None)):
            with self.subTest(stage=stage):
                self.clock.advance(3)
                self.answers.append(ToolError("internal_error", "PRIVATE message", {"failure_stage": stage, "exception_type": kind, "contract": "PRIVATE", "price": 27000.0}))
                self.ask(**{**QUOTE, "max_age_seconds": 30})
                event, fields = self.events[-1]
                self.assertEqual((event, fields["command"], fields["error"]), ("request_failed", "quote", "internal_error"))
                self.assertLessEqual(set(fields), {"command", "error", "failure_stage", "exception_type"})
                self.assertNotIn("failure_stage", fields)
                self.assertEqual(fields.get("exception_type"), kind if isinstance(kind, str) else None)
                self.assertNotIn("PRIVATE", json.dumps(self.events))
                status = self.ask(command="status")["data"]
                self.assertEqual(
                    (status["last_error_command"], status["last_error_stage"], status["last_error_exception"]),
                    ("quote", "", kind if isinstance(kind, str) else ""),
                )
                self.assertNotIn("PRIVATE", json.dumps(status))

    def test_a_service_without_an_approved_login_refuses_before_anything_is_counted(self) -> None:
        self.session.login_approved = False
        for index in range(40):  # more than a minute's worth: the refusal is not a broker query
            answer = self.ask(**{**QUOTE, "max_age_seconds": index + 1})
            self.assertEqual((answer["status"], answer["error"]["code"]), ("error", "market_login_not_approved"))
        self.at = "08:40"
        for _ in range(service.WATCH_ATTEMPTS_PER_DAY + 1):
            self.assertEqual(self.ask(**WATCH)["error"]["code"], "market_login_not_approved")
            self.assertEqual(self.ask(**WINDOW)["error"]["code"], "market_login_not_approved")
        self.assertEqual((self.calls, self.broker.logins, self.budget.used()), ([], 0, 0))
        status = self.ask(command="status")["data"]
        self.assertEqual((status["login_approved"], status["session_open"], status["last_error"]), (False, False, "market_login_not_approved"))
        # Approved again (a new Context means a new process in practice): nothing was used up.
        self.session.login_approved = True
        self.assertEqual(self.ask(**WATCH)["status"], "ok")

    def test_a_request_to_stop_the_process_is_not_answered_as_a_failure(self) -> None:
        for stop in (KeyboardInterrupt(), SystemExit(0)):
            with self.subTest(stop=type(stop).__name__):
                self.clock.advance(601)
                self.answers.append(stop)
                with self.assertRaises(type(stop)):
                    self.service.handle(line(**QUOTE))
        self.assertNotIn("request_failed", [event for event, _ in self.events])
        self.assertEqual(json.loads(self.service.handle(line(command="status")))["data"]["requests_failed"], 0)

    def test_an_error_code_of_an_unexpected_shape_is_not_echoed(self) -> None:
        for code in ("Bad Code", "x" * 80, 7, None):
            with self.subTest(code=code):
                failure = ToolError("placeholder")
                failure.error_code = code
                self.answers.append(failure)
                self.assertEqual(self.ask(**{**QUOTE, "max_age_seconds": 20})["error"]["code"], "internal_error")
                self.clock.advance(700)

    def test_a_command_that_returns_no_valid_result_is_an_error(self) -> None:
        for bad in (None, {"status": "error"}, {"status": "weird"}, "text"):
            with self.subTest(bad=bad):
                self.answers.append(bad)
                self.assertEqual(self.ask(**QUOTE)["error"]["code"], "market_service_response_invalid")
                self.clock.advance(3)

    def test_three_empty_answers_in_a_row_replace_the_session(self) -> None:
        self.ask(**QUOTE)
        self.assertEqual(self.broker.logins, 1)
        for _ in range(2):
            self.clock.advance(3)
            self.answers.append(ToolError("quote_unavailable"))
            self.assertEqual(self.ask(**QUOTE)["error"]["code"], "quote_unavailable")
        self.assertTrue(self.session.is_open)
        self.clock.advance(3)
        self.assertEqual(self.ask(**QUOTE)["status"], "ok")  # an answer in between starts the count again
        for _ in range(3):
            self.clock.advance(3)
            self.answers.append(ToolError("quote_unavailable"))
            self.ask(**QUOTE)
        self.assertFalse(self.session.is_open)
        self.assertIn(("logout", {"reason": "empty_answers"}), self.events)
        self.clock.advance(3)
        self.assertEqual(self.ask(**QUOTE)["error"]["code"], "market_login_backoff")
        self.clock.advance(30)
        self.assertEqual(self.ask(**QUOTE)["data"]["session"], "session-2")

    def test_an_answer_ends_the_pause_that_followed_a_failure(self) -> None:
        self.answers.append(RuntimeError("once"))
        self.ask(**QUOTE)
        self.clock.advance(31)
        self.assertEqual(self.ask(**QUOTE)["status"], "ok")
        self.session.close("test")
        self.clock.advance(3)
        self.assertEqual(self.ask(**QUOTE)["data"]["session"], "session-3")
        # The next failure waits the short pause again, not the doubled one.
        self.clock.advance(3)
        self.answers.append(RuntimeError("again"))
        self.assertEqual(self.ask(**QUOTE)["error"]["code"], "internal_error")
        self.clock.advance(29)
        self.assertEqual(self.ask(**QUOTE)["error"]["code"], "market_login_backoff")
        self.clock.advance(2)
        self.assertEqual(self.ask(**QUOTE)["data"]["session"], "session-4")

    def test_the_login_limit_reaches_the_caller_as_an_error(self) -> None:
        self.budget.limit = 1
        self.ask(**QUOTE)
        self.session.close("test")
        self.clock.advance(3)
        answer = self.ask(**QUOTE)
        self.assertEqual((answer["error"]["code"], answer["error"]["details"]), ("market_login_limit_reached", {"limit": 1}))
        self.assertEqual(self.broker.logins, 1)

    def test_between_requests_an_idle_session_is_logged_out(self) -> None:
        self.ask(**QUOTE)
        self.clock.advance(599)
        self.service.tick()
        self.assertTrue(self.session.is_open)
        self.clock.advance(1)
        self.service.tick()
        self.assertFalse(self.session.is_open)

    def test_a_broker_request_and_the_logout_run_under_the_hang_guard(self) -> None:
        guarded = service.MarketService(
            self.session, self.budget, {"quote": self.run_command, "session-evidence": self.run_command},
            watch=self.run_watch, window_envelope=self.window_envelope,
            envelope=envelope, tool_errors=(ToolError,), guard_seconds=120.0, today=self.day, clock=self.clock, log=lambda *_a, **_k: None,
        )
        with patch.object(service.faulthandler, "dump_traceback_later") as armed, patch.object(
            service.faulthandler, "cancel_dump_traceback_later"
        ) as disarmed:
            guarded.handle(line(command="status"))
            self.assertEqual((armed.call_count, disarmed.call_count), (0, 0))
            guarded.handle(line(**QUOTE))
            self.assertEqual((armed.call_count, disarmed.call_count), (1, 1))
            self.assertEqual(armed.call_args.args, (120.0,))
            self.assertTrue(armed.call_args.kwargs["exit"])
            self.answers.append(RuntimeError("boom"))
            guarded.handle(line(**{**QUOTE, "product": "TX"}))
            self.assertEqual((armed.call_count, disarmed.call_count), (2, 2))
            guarded.tick()  # no session open: nothing to guard
            self.assertEqual(armed.call_count, 2)
        self.clock.advance(60)
        self.ask(**QUOTE)
        with patch.object(service.faulthandler, "dump_traceback_later") as armed, patch.object(
            service.faulthandler, "cancel_dump_traceback_later"
        ) as disarmed:
            guarded.tick()
            self.assertEqual((armed.call_count, disarmed.call_count), (1, 1))

    def test_handlers_must_cover_exactly_the_broker_requests(self) -> None:
        every = {"quote": self.run_command, "session-evidence": self.run_command}
        self.assertEqual(sorted(service.REQUEST_FIELDS), ["opening-window", "opening-window-watch", "quote", "session-evidence", "status"])
        # An opening window is not a broker query: a handler for it is refused like any other extra.
        for handlers in ({}, {"quote": self.run_command}, {**every, "opening-window": self.run_command}, {**every, "contracts": self.run_command}):
            with self.assertRaises(ValueError):
                service.MarketService(self.session, self.budget, handlers, watch=self.run_watch, window_envelope=self.window_envelope, envelope=envelope)


@unittest.skipUnless(HAS_UNIX_SOCKETS, "Unix domain sockets are unavailable")
class ServeTest(unittest.TestCase):
    def setUp(self) -> None:
        # A Unix socket path is at most about a hundred bytes.
        self.temp = tempfile.TemporaryDirectory(prefix="mk")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.socket_path = self.root / "run" / "m.sock"
        if len(str(self.socket_path)) > 100:
            self.skipTest("temporary directory path is too long for a Unix socket")
        self.broker = Broker()
        self.events: list[tuple[str, dict]] = []
        log = lambda event, **fields: self.events.append((event, fields))  # noqa: E731
        self.budget = service.LoginBudget(self.root / "state" / "logins.json", 40)
        self.session = service.MarketSession(self.broker, self.budget, keeps_session=keeps_tool_errors, log=log)

        def run_command(request: dict, provider) -> tuple[dict, int]:
            with provider() as session:
                return envelope(request["command"], data={"session": session}), 0

        self.service = service.MarketService(
            self.session, self.budget, {"quote": run_command, "session-evidence": run_command},
            watch=lambda *_: {}, window_envelope=lambda *_: {},
            envelope=envelope, guard_seconds=None, log=log
        )
        self.stop = threading.Event()
        self.result: list[str] = []
        self.thread: threading.Thread | None = None
        # 測試裡的時間固定在日盤中，不會剛好跨過每天的重啟時間。
        self.wall = datetime(2026, 11, 16, 9, 0, tzinfo=service.TAIPEI)

    def start(self, **options) -> None:
        listening = threading.Event()
        self.loop_events: list[tuple[str, dict]] = []

        def log(event: str, **fields) -> None:
            self.loop_events.append((event, fields))
            if event == "listening":
                listening.set()

        def run() -> None:
            self.result.append(
                service.serve(self.service, self.session, self.socket_path, should_stop=self.stop.is_set, now=lambda: self.wall, log=log, **options)
            )

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        self.addCleanup(self.finish)
        self.assertTrue(listening.wait(10), "the service did not start listening")

    def finish(self) -> str:
        self.stop.set()
        assert self.thread is not None
        self.thread.join(timeout=10)
        self.assertFalse(self.thread.is_alive())
        return self.result[0]

    def exchange(self, raw: bytes) -> dict:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(10)
            client.connect(str(self.socket_path))
            client.sendall(raw)
            chunks = []
            while True:
                chunk = client.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
        return json.loads(b"".join(chunks))

    def test_a_caller_gets_one_answer_per_connection_and_the_socket_is_group_only(self) -> None:
        self.start()
        mode = stat.S_IMODE(os.stat(self.socket_path).st_mode)
        self.assertEqual(mode, 0o660)
        self.assertEqual(self.exchange(line(command="status"))["data"]["session_open"], False)
        self.assertEqual(self.exchange(line(**QUOTE))["data"], {"session": "session-1"})
        self.assertEqual(self.exchange(line(command="status"))["data"]["session_open"], True)
        self.assertEqual(self.exchange(b"x" * (service.MAX_REQUEST_BYTES + 50) + b"\n")["error"]["code"], "request_invalid")
        # A line with no end in sight is refused once it is too long; the caller is still connected.
        self.assertEqual(self.exchange(b"x" * (service.MAX_REQUEST_BYTES + 50))["error"]["code"], "request_invalid")
        self.assertEqual(self.exchange(line(command="execution-submit"))["error"]["code"], "request_command_not_allowed")
        self.assertEqual(self.finish(), "stopped")
        self.assertFalse(self.socket_path.exists())
        self.assertEqual((self.broker.logins, self.broker.logouts), (1, 1))
        self.assertEqual(self.events[-1], ("logout", {"reason": "shutdown"}))

    def test_the_start_says_whether_this_process_may_log_in(self) -> None:
        self.session.login_approved = False
        self.start()
        self.assertEqual(self.loop_events[0], ("listening", {"login_approved": False}))
        self.assertEqual(self.exchange(line(**QUOTE))["error"]["code"], "market_login_not_approved")
        self.assertEqual(self.exchange(line(command="status"))["data"]["login_approved"], False)
        self.assertEqual(self.finish(), "stopped")
        self.assertEqual(self.broker.logins, 0)

    def test_a_caller_that_sends_nothing_does_not_stop_the_next_one(self) -> None:
        self.start()
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as silent:
            silent.connect(str(self.socket_path))
        self.assertEqual(self.exchange(line(command="status"))["status"], "ok")

    def test_a_caller_that_stays_connected_and_silent_is_given_up_on(self) -> None:
        # The wait is bounded and short; here it is shortened further to keep the test quick.
        self.assertEqual(service._Handler.timeout, service.CLIENT_TIMEOUT_SECONDS)
        self.assertTrue(0 < service.CLIENT_TIMEOUT_SECONDS <= 5)
        with patch.object(service._Handler, "timeout", 0.3):
            self.start()
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as silent:
                silent.connect(str(self.socket_path))
                self.assertEqual(self.exchange(line(command="status"))["status"], "ok")
                silent.settimeout(10)
                self.assertEqual(silent.recv(1), b"", "the silent caller is closed without an answer")
            self.assertEqual(self.finish(), "stopped")

    def test_the_socket_is_handed_to_the_group_that_was_named(self) -> None:
        with patch.object(service.os, "chown") as chown:
            self.start(socket_gid=10001)
            self.assertEqual(self.finish(), "stopped")
        chown.assert_called_once_with(self.socket_path, -1, 10001)
        with patch.object(service.os, "chown") as chown:
            self.stop.clear()
            self.result.clear()
            self.start()
            self.assertEqual(self.finish(), "stopped")
        chown.assert_not_called()

    def test_sigterm_ends_it_after_logging_out(self) -> None:
        if threading.current_thread() is not threading.main_thread():
            self.skipTest("a signal handler can only be set from the main thread")
        before = signal.getsignal(signal.SIGTERM)
        self.addCleanup(signal.signal, signal.SIGTERM, before)
        asked: list[int] = []

        def now() -> datetime:
            # A service that ignored the signal would end here instead, at its restart hour.
            asked.append(1)
            return self.wall if len(asked) <= 4 else self.wall + timedelta(days=2)

        def log(event: str, **_fields) -> None:
            if event == "listening":
                with self.session.acquire():
                    pass
                os.kill(os.getpid(), signal.SIGTERM)

        self.assertEqual(service.serve(self.service, self.session, self.socket_path, now=now, log=log), "terminated")
        self.assertIs(signal.getsignal(signal.SIGTERM), before)
        self.assertFalse(self.socket_path.exists())
        self.assertEqual((self.broker.logins, self.broker.logouts), (1, 1))

    def test_a_stale_socket_file_is_replaced(self) -> None:
        self.socket_path.parent.mkdir(parents=True)
        self.socket_path.write_text("left behind", encoding="utf-8")
        self.start()
        self.assertTrue(stat.S_ISSOCK(os.stat(self.socket_path).st_mode))
        self.assertEqual(self.exchange(line(command="status"))["status"], "ok")

    def test_it_ends_when_the_release_it_started_from_is_replaced(self) -> None:
        old, new, link = self.root / "old", self.root / "new", self.root / "current"
        old.mkdir()
        new.mkdir()
        os.symlink(old, link)
        self.start(watched_link=link)
        self.assertEqual(self.exchange(line(**QUOTE))["status"], "ok")
        staged = self.root / "current.next"
        os.symlink(new, staged)
        os.replace(staged, link)
        assert self.thread is not None
        self.thread.join(timeout=10)
        self.assertFalse(self.thread.is_alive())
        self.assertEqual(self.result, ["release_changed"])
        self.assertFalse(self.session.is_open)
        self.assertFalse(self.socket_path.exists())

    def test_a_release_that_was_replaced_while_this_one_was_starting_is_seen_at_once(self) -> None:
        # The launcher resolved the link, the interpreter took seconds to start,
        # and by then the link already named another release.
        mine, other, link = self.root / "mine", self.root / "other", self.root / "current"
        mine.mkdir()
        other.mkdir()
        os.symlink(other, link)
        rounds: list[int] = []

        def gave_up() -> bool:
            # Seen in the first round; a service that missed it stops here and fails the test.
            rounds.append(1)
            return len(rounds) > 3

        self.assertEqual(
            service.serve(self.service, self.session, self.socket_path, watched_link=link, started_from=mine, should_stop=gave_up,
                          now=lambda: self.wall, log=lambda *_a, **_k: None),
            "release_changed",
        )
        self.assertEqual(len(rounds), 1)
        self.assertFalse(self.socket_path.exists())
        self.assertEqual(self.broker.logins, 0)

    def test_the_release_it_runs_from_may_be_named_through_a_link(self) -> None:
        real, alias, link = self.root / "real", self.root / "alias", self.root / "current"
        real.mkdir()
        os.symlink(real, alias)
        os.symlink(real, link)
        self.start(watched_link=link, started_from=alias)
        self.assertEqual(self.exchange(line(command="status"))["status"], "ok")
        self.assertEqual(self.finish(), "stopped")

    def test_it_ends_itself_at_the_daily_restart_hour_after_answering(self) -> None:
        self.wall = datetime(2026, 11, 16, 5, 59, 59, tzinfo=service.TAIPEI)
        self.start()
        self.assertEqual(self.exchange(line(**QUOTE))["status"], "ok")
        self.assertTrue(self.session.is_open)
        self.wall = datetime(2026, 11, 16, 6, 0, 0, tzinfo=service.TAIPEI)
        assert self.thread is not None
        self.thread.join(timeout=10)
        self.assertFalse(self.thread.is_alive())
        self.assertEqual(self.result, ["daily_restart"])
        # 結束前先登出，socket 也收掉；下一個行程自己重新登入。
        self.assertFalse(self.session.is_open)
        self.assertEqual((self.broker.logins, self.broker.logouts), (1, 1))
        self.assertFalse(self.socket_path.exists())

    def test_the_daily_restart_is_the_next_six_oclock_in_taipei(self) -> None:
        at = lambda *parts: datetime(*parts, tzinfo=service.TAIPEI)  # noqa: E731
        self.assertEqual(service.next_daily_restart(at(2026, 11, 16, 5, 59, 59)), at(2026, 11, 16, 6, 0))
        # 剛好在 06:00 啟動的行程不會馬上又結束。
        self.assertEqual(service.next_daily_restart(at(2026, 11, 16, 6, 0, 0)), at(2026, 11, 17, 6, 0))
        self.assertEqual(service.next_daily_restart(at(2026, 11, 16, 13, 45)), at(2026, 11, 17, 6, 0))
        self.assertEqual(service.next_daily_restart(at(2026, 12, 31, 23, 59)), at(2027, 1, 1, 6, 0))
        # 其他時區的同一刻也算台北時間：UTC 21:59 是台北隔天 05:59。
        from datetime import timezone

        utc = datetime(2026, 11, 15, 21, 59, tzinfo=timezone.utc)
        self.assertEqual(service.next_daily_restart(utc), at(2026, 11, 16, 6, 0))
        self.assertEqual(service.next_daily_restart(utc + timedelta(minutes=1)), at(2026, 11, 17, 6, 0))


if __name__ == "__main__":
    unittest.main()
