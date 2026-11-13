"""Bot 的行為測試：用假行情與假訊號走完整的進場、停損、出場與各種讀不到的情況。"""
from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.bot.lib.book import Book  # noqa: E402
from tools.bot.lib.calendar import TradingCalendar  # noqa: E402
from tools.bot.lib.config import ConfigError, load_config  # noqa: E402
from tools.bot.lib.engine import Engine, fill_price  # noqa: E402
from tools.bot.lib.market import Contract, MarketUnavailable, Quote, front_contract  # noqa: E402
from tools.bot.lib.strategies import load_strategy  # noqa: E402

TAIPEI = ZoneInfo("Asia/Taipei")
CONFIG = ROOT / "strategies" / "bots" / "d1-opening-weakness.yaml"
DAY = "2026-11-16"  # 週一，交易日


def at(clock: str, day: str = DAY) -> datetime:
    return datetime.fromisoformat(f"{day}T{clock}:05").replace(tzinfo=TAIPEI)


class FakeMarket:
    def __init__(self) -> None:
        self.last = 27000.0
        self.fail: str | None = None
        self.window_fail: str | None = None
        self.quotes = 0

    def contracts(self, product: str, day: date) -> list[Contract]:
        prefix = "TXF" if product == "TX" else "TMF"
        return [Contract(f"{prefix}K6", "202611", "2026/11/18"), Contract(f"{prefix}L6", "202612", "2026/12/16")]

    def quote(self, product: str, contract: str, max_age_seconds: int) -> Quote:
        self.quotes += 1
        if self.fail:
            raise MarketUnavailable(self.fail)
        return Quote(contract, self.last, self.last - 1, self.last + 1, "now")

    def opening_window(self, contract: str, day: date, through: str, name: str) -> Path:
        if self.window_fail:
            raise MarketUnavailable(self.window_fail)
        return Path("/tmp") / name


def signal(raw: str, reason: str, *, day: str | None = None, contract: str = "TXF202611", status: str = "ok", code: int = 0):
    def run(arguments: list[str]) -> tuple[int, str]:
        run.calls.append(arguments)
        body = {
            "status": status,
            "data": {
                "strategy_id": "tmf-day-session-opening-weakness-short",
                "strategy_version": "0.1.0",
                "signal": {"as_of": day or arguments[arguments.index("--as-of") + 1], "raw_signal": raw, "decision_reason": reason, "signal_contract": contract},
            },
            "error": None if status == "ok" else {"code": "opening_window_invalid"},
        }
        return code, json.dumps(body)

    run.calls = []
    return run


class BotTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        self.config = load_config(CONFIG)
        self.market = FakeMarket()

    def engine(self, runner) -> Engine:
        book = Book(self.state / "book.sqlite")
        self.addCleanup(book.close)
        strategy = load_strategy(self.config, signal_runner=runner)
        return Engine(self.config, book, self.market, strategy, TradingCalendar(ROOT / "rules" / "calendars"), self.state)

    def test_short_signal_enters_once_then_exits_at_strategy_time(self) -> None:
        runner = signal("short", "signal_short")
        engine = self.engine(runner)
        self.assertEqual(engine.tick(at("09:00")).action, "idle")
        entered = engine.tick(at("09:01"))
        self.assertEqual(entered.action, "entered")
        # 放空：用買價 26999 再讓 2 點。
        self.assertEqual(entered.detail["fill_price"], 26997.0)
        self.assertEqual(entered.detail["contract"], "TMFK6")
        self.assertEqual(len(runner.calls), 1)
        self.assertIn("--allow-prospective-as-of", runner.calls[0])
        self.market.last = 26900.0
        self.assertEqual(engine.tick(at("13:39")).action, "holding")
        exited = engine.tick(at("13:40"))
        self.assertEqual((exited.action, exited.reason), ("exited", "strategy_exit"))
        # 回補：用賣價 26901 再加 2 點；(26997-26903)*10 - 80。
        self.assertEqual(exited.detail["fill_price"], 26903.0)
        self.assertEqual(exited.detail["pnl_twd"], 860.0)
        self.assertEqual(engine.tick(at("13:41")).action, "idle")
        self.assertIsNone(engine.book.position())

    def test_flat_signal_records_the_reason_and_asks_once(self) -> None:
        runner = signal("flat", "opening_not_weak")
        engine = self.engine(runner)
        result = engine.tick(at("09:01"))
        self.assertEqual((result.action, result.reason), ("flat", "opening_not_weak"))
        engine.tick(at("09:01"))
        self.assertEqual(len(runner.calls), 1)
        judgments = engine.book.events(kind="judgment")
        self.assertEqual(len(judgments), 1)
        self.assertFalse(judgments[0]["payload"]["entered"])

    def test_late_wake_never_opens(self) -> None:
        runner = signal("short", "signal_short")
        engine = self.engine(runner)
        self.assertEqual(engine.tick(at("09:02")).action, "idle")
        self.assertEqual(runner.calls, [])

    def test_protective_stop(self) -> None:
        engine = self.engine(signal("short", "signal_short"))
        engine.tick(at("09:01"))
        self.market.last = 26997.0 + 379
        self.assertEqual(engine.tick(at("10:00")).action, "holding")
        self.market.last = 26997.0 + 380
        exited = engine.tick(at("10:01"))
        self.assertEqual((exited.action, exited.reason), ("exited", "protective_stop"))
        self.assertLess(exited.detail["pnl_twd"], -3800)

    def test_market_outage_never_locks_and_recovers(self) -> None:
        engine = self.engine(signal("short", "signal_short"))
        engine.tick(at("09:01"))
        self.market.fail = "market_quote_timeout"
        for clock in ("09:02", "09:03", "09:04"):
            self.assertEqual(engine.tick(at(clock)).action, "skipped")
        # 連續讀不到只記一筆。
        self.assertEqual(len(engine.book.events(kind="skip")), 1)
        self.market.fail = None
        self.assertEqual(engine.tick(at("09:05")).action, "holding")
        self.assertEqual(engine.tick(at("13:40")).action, "exited")

    def test_missing_window_or_quote_is_a_named_flat_day(self) -> None:
        self.market.window_fail = "internal_error"
        engine = self.engine(signal("short", "signal_short"))
        self.assertEqual(engine.tick(at("09:01")).reason, "opening_window_unavailable:internal_error")
        self.assertIsNone(engine.book.position())

        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        self.state = Path(other.name)
        self.market.window_fail, self.market.fail = None, "quote_stale"
        engine = self.engine(signal("short", "signal_short"))
        self.assertEqual(engine.tick(at("09:01")).reason, "quote_unavailable:quote_stale")
        self.assertIsNone(engine.book.position())

    def test_signal_failures_never_enter(self) -> None:
        cases = [
            (signal("short", "signal_short", contract="TXF202612"), "signal_invalid"),
            (signal("short", "signal_short", day="2026-11-13"), "signal_invalid"),
            (signal("long", "signal_long"), "signal_invalid"),
            (signal("flat", "made_up_reason"), "signal_invalid"),
            (signal("short", "signal_short", status="error", code=4), "signal_failed:opening_window_invalid"),
            (lambda arguments: (124, ""), "signal_failed"),
        ]
        for runner, expected in cases:
            with tempfile.TemporaryDirectory() as folder:
                self.state = Path(folder)
                engine = self.engine(runner)
                self.assertEqual(engine.tick(at("09:01")).reason, expected)
                self.assertIsNone(engine.book.position())
                engine.book.close()

    def test_stop_file_blocks_entry_but_not_exit(self) -> None:
        engine = self.engine(signal("short", "signal_short"))
        (self.state / "STOP").write_text("", encoding="utf-8")
        self.assertEqual(engine.tick(at("09:01")).reason, "stopped_by_owner")
        (self.state / "STOP").unlink()
        engine.tick(at("09:01", "2026-11-17"))
        self.assertIsNotNone(engine.book.position())
        (self.state / "STOP").write_text("", encoding="utf-8")
        self.assertEqual(engine.tick(at("13:40", "2026-11-17")).action, "exited")

    def test_settlement_day_exits_early_and_missed_exit_closes_on_wake(self) -> None:
        engine = self.engine(signal("short", "signal_short"))
        engine.tick(at("09:01", "2026-11-18"))
        self.assertEqual(engine.tick(at("13:24", "2026-11-18")).action, "holding")
        self.assertEqual(engine.tick(at("13:25", "2026-11-18")).reason, "settlement_exit")

        with tempfile.TemporaryDirectory() as folder:
            self.state = Path(folder)
            late = self.engine(signal("short", "signal_short"))
            late.tick(at("09:01"))
            self.assertEqual(late.tick(at("08:50", "2026-11-17")).reason, "late_exit")
            late.book.close()

    def test_non_trading_day_and_unknown_calendar(self) -> None:
        runner = signal("short", "signal_short")
        engine = self.engine(runner)
        self.assertEqual(engine.tick(at("09:01", "2026-11-14")).reason, "not_trading_day")
        self.assertEqual(engine.tick(at("09:01", "2026-12-25")).reason, "not_trading_day")
        self.assertEqual(engine.tick(at("09:01", "2027-01-04")).reason, "calendar_unknown")
        self.assertEqual(runner.calls, [])

    def test_book_is_append_only_and_dry_run_writes_nothing(self) -> None:
        engine = self.engine(signal("short", "signal_short"))
        engine.tick(at("09:01"))
        engine.book.close()
        raw = sqlite3.connect(self.state / "book.sqlite")
        with self.assertRaises(sqlite3.DatabaseError):
            raw.execute("DELETE FROM events")
        with self.assertRaises(sqlite3.DatabaseError):
            raw.execute("UPDATE events SET kind = 'exit'")
        before = raw.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        raw.close()
        dry = Book(self.state / "book.sqlite", dry_run=True)
        self.market.last = 26000.0
        preview = Engine(self.config, dry, self.market, load_strategy(self.config, signal_runner=signal("flat", "opening_not_weak")), TradingCalendar(ROOT / "rules" / "calendars"), self.state)
        self.assertEqual(preview.tick(at("13:40")).action, "exited")
        self.assertEqual(len(dry.pending), 1)
        dry.close()
        raw = sqlite3.connect(self.state / "book.sqlite")
        self.assertEqual(raw.execute("SELECT COUNT(*) FROM events").fetchone()[0], before)
        raw.close()

    def test_fill_price_is_never_better_than_last(self) -> None:
        self.assertEqual(fill_price(Quote("c", 100, 99, 101, ""), "buy", 2), 103)
        self.assertEqual(fill_price(Quote("c", 100, 99, 101, ""), "sell", 2), 97)
        self.assertEqual(fill_price(Quote("c", 100, None, None, ""), "buy", 2), 102)
        # 買賣價落在成交價不利的另一側時不採用。
        self.assertEqual(fill_price(Quote("c", 100, 105, 95, ""), "buy", 2), 102)
        self.assertEqual(fill_price(Quote("c", 100, 105, 95, ""), "sell", 2), 98)

    def test_front_contract_rolls_after_last_trading_date(self) -> None:
        rows = [Contract("TMFK6", "202611", "2026/11/18"), Contract("TMFL6", "202612", "2026/12/16")]
        self.assertEqual(front_contract(rows, date(2026, 11, 18)).code, "TMFK6")
        self.assertEqual(front_contract(rows, date(2026, 11, 19)).code, "TMFL6")
        with self.assertRaises(MarketUnavailable):
            front_contract(rows, date(2026, 12, 17))

    def test_config_rejects_live_and_more_than_one_contract(self) -> None:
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

    def test_cli_status_and_summary(self) -> None:
        engine = self.engine(signal("short", "signal_short"))
        engine.tick(at("09:01"))
        self.market.last = 26900.0
        engine.tick(at("13:40"))
        engine.book.close()
        script = str(ROOT / "tools" / "bot" / "bin" / "bot.py")
        status = json.loads(subprocess.run([sys.executable, "-B", script, "status", "--state-dir", str(self.state)], capture_output=True, text=True, check=True).stdout)
        self.assertEqual((status["data"]["trades"], status["data"]["pnl_twd"], status["data"]["order_effect"]), (1, 860.0, "none"))
        summary = json.loads(subprocess.run([sys.executable, "-B", script, "summary", "--state-root", str(self.state.parent)], capture_output=True, text=True, check=True).stdout)
        self.assertGreaterEqual(summary["data"]["total_trades"], 1)


if __name__ == "__main__":
    unittest.main()
