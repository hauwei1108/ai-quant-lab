"""`market serve`: the Tool side of the market service.

The service core is tested in ``test_service``. These tests cover what the
Tool adds: finding the dated contract of a delivery month, running the real
``quote``, ``opening-window`` and ``session-evidence`` commands on the shared
session without an Artifact, and the command's own argument checks.
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tools.market.lib import service
from tools.market.tests.test_market_cli import complete_day_kbars, market_cli

APPROVED_CONTEXT = (
    "status: active\nrealtime_market_data:\n  source: sinopac_shioaji\n  environment: production_market_data\n"
    "  read_only_login_approved: true\n  account_queries: false\n  trading: false\n  subscribe_trade: false\n"
)
# The same Context once it records what the Owner said about the broker's connections.
CONFIRMED_CONNECTIONS = (
    "shioaji_connection_budget:\n  owner_other_programs: 1\n"
    "  owner_confirmation: workspace/decisions/2026-11-16-owner-shioaji-connections.md\n"
)
MONDAY_0840 = datetime(2026, 11, 16, 8, 40, 5, tzinfo=market_cli.TAIPEI)
MONDAY_0901 = datetime(2026, 11, 16, 9, 1, 2, tzinfo=market_cli.TAIPEI)
WINDOW = {"command": "opening-window", "product": "TX", "delivery_month": "202612", "date": "2026-11-16", "through": "09:00"}
WATCH = {**WINDOW, "command": "opening-window-watch"}
# What the Tool reads of the SDK module when it subscribes.
SDK = SimpleNamespace(QuoteType=SimpleNamespace(Tick="tick"), QuoteVersion=SimpleNamespace(v1="v1"))
MONDAY_1402 = datetime(2026, 11, 16, 14, 2, 5, tzinfo=market_cli.TAIPEI)
DAY_BARS = {"command": "session-evidence", "product": "TMF", "date": "2026-11-16", "near_month": "202612", "next_month": "202701"}


def line(**fields) -> bytes:
    return json.dumps({"schema_version": 1, **fields}).encode("utf-8") + b"\n"


def snapshot(code: str, *, close: float = 22010.0, at: datetime | None = None) -> SimpleNamespace:
    observed = at or market_cli.datetime.now(market_cli.TAIPEI)
    return SimpleNamespace(
        code=code, ts=int(observed.timestamp() * 1_000_000_000), open=22000, high=22020, low=21980, close=close,
        average_price=22005, buy_price=close - 1, buy_volume=3, sell_price=close + 1, sell_volume=4, volume=1, total_volume=100,
    )


class Group:
    """A product's contracts: iterable, and addressable by code."""

    def __init__(self, *contracts: SimpleNamespace) -> None:
        self.items = list(contracts)

    def __iter__(self):
        return iter(self.items)

    def __getitem__(self, code: str) -> SimpleNamespace:
        for contract in self.items:
            if contract.code == code:
                return contract
        raise KeyError(code)


class LegacyApi:
    """The older SDK shape: contract groups that carry their delivery month."""

    def __init__(self) -> None:
        self.tmf = Group(
            SimpleNamespace(code="TMFR1", delivery_month="202612"),
            SimpleNamespace(code="TMFR2", delivery_month="202701"),
            SimpleNamespace(code="TMFL6", delivery_month="202612"),
            SimpleNamespace(code="TMFA7", delivery_month="202701"),
        )
        self.txf = Group(
            SimpleNamespace(code="TXFR1", delivery_month="202612"),
            SimpleNamespace(code="TXFL6", delivery_month="202612"),
            SimpleNamespace(code="TXFA7", delivery_month="202701"),
        )
        self.Contracts = SimpleNamespace(Futures=SimpleNamespace(TMF=self.tmf, TXF=self.txf))
        self.snapshot_calls: list[str] = []
        self.kbars_calls: list[str] = []
        self.kbars_failure: BaseException | None = None
        self.empty_snapshots = False
        self.subscriptions: list[tuple[str, str, str]] = []
        self.unsubscribed: list[str] = []
        self.subscribe_failure: BaseException | None = None
        self.on_trade = None
        self.on_down = None
        self.on_event = None

    def set_event_callback(self, callback) -> None:
        self.on_event = callback

    def set_on_tick_fop_v1_callback(self, callback) -> None:
        self.on_trade = callback

    def set_session_down_callback(self, callback) -> None:
        self.on_down = callback

    def subscribe(self, contract, quote_type, version) -> None:
        if self.subscribe_failure is not None:
            raise self.subscribe_failure
        self.subscriptions.append((contract.code, quote_type, version))

    def unsubscribe(self, contract, quote_type, version) -> None:
        self.unsubscribed.append(contract.code)

    def push(self, clock: str, price: float, *, code: str = "TXFL6", volume: int = 1, simtrade: object = False, day: str = "2026-11-16") -> None:
        """One trade as Shioaji 1.7 pushes it: text prices and a wall-clock time without a zone."""
        self.on_trade(SimpleNamespace(
            code=code, datetime=datetime.fromisoformat(f"{day}T{clock}"), close=str(price), volume=volume,
            amount=str(price * volume), total_volume=0, simtrade=simtrade,
        ))

    def push_opening(self, *, code: str = "TXFL6", end: bool = True) -> None:
        """Two trades a minute, never more than 30 s apart, then (unless ``end`` is False) the first trade after the window."""
        for minute in range(45, 60):
            self.push(f"08:{minute}:15", 27000.0 + minute, code=code)
            self.push(f"08:{minute}:45", 27001.0 + minute, code=code, volume=2)
        if end:
            self.push("09:00:00", 28000.0, code=code)

    def snapshots(self, contracts, timeout):
        self.snapshot_calls.extend(contract.code for contract in contracts)
        return [] if self.empty_snapshots else [snapshot(contract.code) for contract in contracts]

    def kbars(self, contract, start, end, timeout):
        self.kbars_calls.append(contract.code)
        if self.kbars_failure is not None:
            raise self.kbars_failure
        return complete_day_kbars(date.fromisoformat(start))


class LightweightApi:
    """Shioaji 1.7: contracts are looked up, and the month comes from ``info``."""

    def __init__(self, codes: dict[str, str]) -> None:
        self.months = codes
        self.listed: list[str] = []
        self.contracts = SimpleNamespace(futures=self.futures, info=self.info, get=self.get)

    def futures(self, root: str):
        self.listed.append(root)
        return [SimpleNamespace(code=code) for code in self.months if code.startswith(root)]

    def info(self, contract):
        month = self.months[contract.code]
        if month == "broken":
            raise RuntimeError("no metadata")
        return SimpleNamespace(code=contract.code, delivery_month=month)

    def get(self, code: str):
        return SimpleNamespace(code=code)


class ExplicitMonthContractTest(unittest.TestCase):
    def test_it_finds_the_dated_contract_and_skips_the_rolling_aliases(self) -> None:
        api = LegacyApi()
        self.assertEqual(market_cli.explicit_month_contract_code(api, "TMF", "202612"), "TMFL6")
        self.assertEqual(market_cli.explicit_month_contract_code(api, "TMF", "202701"), "TMFA7")
        self.assertEqual(market_cli.explicit_month_contract_code(api, "TX", "202612"), "TXFL6")

    def test_it_reads_the_month_from_contract_metadata_on_the_newer_sdk(self) -> None:
        api = LightweightApi({"TXFR1": "202612", "TXFL6": "202612", "TXFA7": "202701", "TXFB7": "broken", "TMFL6": "202612"})
        self.assertEqual(market_cli.explicit_month_contract_code(api, "TX", "202612"), "TXFL6")
        self.assertEqual(api.listed, ["TXF"])

    def test_no_contract_or_two_contracts_for_a_month_is_an_error(self) -> None:
        api = LegacyApi()
        for month in ("202703", "203001"):
            with self.assertRaises(market_cli.CliError) as raised:
                market_cli.explicit_month_contract_code(api, "TMF", month)
            self.assertEqual(raised.exception.error_code, "contract_not_found")
        api.tmf.items.append(SimpleNamespace(code="TMFL6X", delivery_month="202612"))
        with self.assertRaises(market_cli.CliError) as raised:
            market_cli.explicit_month_contract_code(api, "TMF", "202612")
        self.assertEqual(raised.exception.error_code, "contract_not_found")

    def test_a_code_of_an_unexpected_shape_is_never_returned(self) -> None:
        for code in ("tmf l6; rm", "TMFL6\n", "", None, "X" * 21):
            with self.subTest(code=code):
                api = LegacyApi()
                api.tmf.items[:] = [SimpleNamespace(code=code, delivery_month="202612")]
                with self.assertRaises(market_cli.CliError) as raised:
                    market_cli.explicit_month_contract_code(api, "TMF", "202612")
                self.assertEqual(raised.exception.error_code, "contract_not_found")


class ServeFixture(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.data_root = self.root / "workspace" / "data" / "market"
        self.context = self.root / "workspace" / "context" / "bot-market-data.json"
        self.context.parent.mkdir(parents=True)
        self.context.write_text(APPROVED_CONTEXT, encoding="utf-8")
        originals = (market_cli.REPOSITORY_ROOT, market_cli.DATA_ROOT, market_cli.REALTIME_ROOT)

        def restore() -> None:
            market_cli.REPOSITORY_ROOT, market_cli.DATA_ROOT, market_cli.REALTIME_ROOT = originals

        self.addCleanup(restore)
        market_cli.REPOSITORY_ROOT = self.root
        market_cli.DATA_ROOT = self.data_root
        market_cli.REALTIME_ROOT = self.data_root / "realtime"
        self.now = MONDAY_0901
        clock = patch.object(market_cli, "current_time", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def files_written(self) -> list[str]:
        return sorted(str(path.relative_to(self.root)) for path in self.root.rglob("*") if path.is_file() and path != self.context)


class ServeHandlersTest(ServeFixture):
    """The whole service without a socket: real limit, session and commands, a stand-in SDK."""

    def setUp(self) -> None:
        super().setUp()
        self.api = LegacyApi()
        self.logins = 0
        self.logouts = 0
        self.login_failure: BaseException | None = None
        self.login_done_at: datetime | None = None
        self.monotonic = 5000.0
        self.budget = service.LoginBudget(self.root / "state" / "logins.json", 5, today=lambda: self.now.date(), clock=lambda: self.monotonic)
        self.session = service.MarketSession(
            self.factory,
            self.budget,
            keeps_session=lambda exc: isinstance(exc, (market_cli.CliError, service.ServiceError))
            and exc.error_code not in market_cli.SERVE_SESSION_FAILURE_CODES,
            today=lambda: self.now.date(),
            clock=lambda: self.monotonic,
            log=lambda *_args, **_fields: None,
        )
        sdk = patch.object(market_cli, "quiet_import_shioaji", return_value=SDK)
        sdk.start()
        self.addCleanup(sdk.stop)
        handlers = market_cli.serve_handlers(str(self.context))
        self.service = service.MarketService(
            self.session, self.budget, {name: handlers[name] for name in service.BROKER_QUERIES},
            watch=handlers["opening-window-watch"], window_envelope=handlers["opening-window"], envelope=market_cli.make_envelope,
            tool_errors=(market_cli.CliError,),
            guard_seconds=None, today=lambda: self.now.date(), clock=lambda: self.monotonic, now=lambda: self.now,
            log=lambda *_args, **_fields: None,
        )

    @contextlib.contextmanager
    def factory(self):
        if self.login_failure is not None:
            raise self.login_failure
        self.logins += 1
        if self.login_done_at is not None:
            self.now = self.login_done_at
        try:
            yield self.api, "1.7.7"
        finally:
            self.logouts += 1

    def ask(self, **fields) -> dict:
        return json.loads(self.service.handle(line(**fields)))

    def watch(self) -> None:
        self.now = MONDAY_0840
        self.assertEqual(self.ask(**WATCH)["status"], "ok")

    def test_the_service_accepts_exactly_the_window_ends_the_tool_reads(self) -> None:
        self.assertEqual(service.OPENING_WINDOW_FIRST_THROUGH, market_cli.OPENING_WINDOW_FIRST_BAR.strftime("%H:%M"))
        self.assertEqual(service.OPENING_WINDOW_LATEST_THROUGH, market_cli.OPENING_WINDOW_LATEST_THROUGH.strftime("%H:%M"))
        for through in ("08:45", "09:16"):
            answer = self.ask(command="opening-window", product="TX", delivery_month="202612", date="2026-11-16", through=through)
            self.assertEqual((answer["error"]["code"], answer["error"]["details"]), ("request_invalid", {"field": "through"}))
        self.assertEqual((self.logins, self.api.kbars_calls), (0, []))

    def test_a_quote_names_a_month_and_comes_back_without_an_artifact(self) -> None:
        answer = self.ask(command="quote", product="TMF", delivery_month="202612", max_age_seconds=15)
        self.assertEqual((answer["tool"], answer["command"], answer["status"], answer["error"]), ("market", "quote", "ok", None))
        data = answer["data"]
        observation = data["observation"]
        self.assertEqual(
            (observation["product"], observation["contract"], observation["delivery_month"], observation["canonical_contract"]),
            ("TMF", "TMFL6", "202612", "TMF202612"),
        )
        self.assertEqual((observation["last"], observation["bid_price"], observation["ask_price"], observation["high"], observation["low"]), (22010.0, 22009.0, 22011.0, 22020.0, 21980.0))
        # The session open rides along: the sector-relative bot checks its opening gap against it.
        self.assertEqual(observation["open"], 22000.0)
        self.assertTrue(observation["fresh"])
        self.assertIsNone(data["artifact"])
        self.assertEqual((data["read_only"], data["subscribe_trade"], data["order_effect"]), (True, False, "none"))
        self.assertEqual(answer["evidence"][0]["path"], str(self.context.resolve()))
        self.assertEqual(self.files_written(), ["state/logins.json"])

    def test_the_contract_list_is_read_once_a_day_and_one_login_serves_every_request(self) -> None:
        listed: list[str] = []
        original = market_cli.futures_contracts

        def counting(api, product):
            listed.append(product)
            return original(api, product)

        with patch.object(market_cli, "futures_contracts", side_effect=counting):
            for _ in range(3):
                self.assertEqual(self.ask(command="quote", product="TMF", delivery_month="202612", max_age_seconds=15)["status"], "ok")
                self.monotonic += 60
            self.assertEqual(self.ask(command="quote", product="TX", delivery_month="202612", max_age_seconds=15)["data"]["observation"]["contract"], "TXFL6")
            self.assertEqual(listed, ["TMF", "TX"])
            self.now = datetime(2026, 11, 17, 9, 1, 2, tzinfo=market_cli.TAIPEI)
            self.service.tick()
            self.assertEqual(self.ask(command="quote", product="TMF", delivery_month="202612", max_age_seconds=15)["status"], "ok")
            self.assertEqual(listed, ["TMF", "TX", "TMF"])
        self.assertEqual(self.api.snapshot_calls, ["TMFL6", "TMFL6", "TMFL6", "TXFL6", "TMFL6"])
        self.assertEqual((self.logins, self.budget.used()), (2, 1))  # the second login is the new day's first

    def test_a_watch_subscribes_the_months_dated_contract_to_market_trades_only(self) -> None:
        self.now = MONDAY_0840
        answer = self.ask(**WATCH)
        self.assertEqual((answer["tool"], answer["command"], answer["status"], answer["error"]), ("market", "opening-window-watch", "ok", None))
        self.assertEqual(
            answer["data"],
            {"product": "TX", "delivery_month": "202612", "date": "2026-11-16", "through": "09:00", "watching": True,
             "read_only": True, "account_queries": False, "subscribe_trade": False, "order_effect": "none"},
        )
        self.assertEqual(self.api.subscriptions, [("TXFL6", "tick", "v1")])
        self.assertTrue(callable(self.api.on_trade) and callable(self.api.on_down))
        self.assertEqual((self.logins, self.api.kbars_calls, self.api.snapshot_calls), (1, [], []))
        self.assertEqual(self.files_written(), ["state/logins.json"])
        # Asked again by a bot that restarted: nothing more is subscribed.
        self.ask(**WATCH)
        self.assertEqual(len(self.api.subscriptions), 1)

    def test_an_opening_window_is_built_from_the_pushed_trades_and_no_bars_are_queried(self) -> None:
        self.watch()
        # Before the open: trial matches. During it: the watched contract and another one.
        self.api.push("08:44:50", 26000.0, simtrade=True)
        self.api.push_opening(end=False)
        self.api.push_opening(code="TMFL6")
        # A trade of the last second that arrives late is still the 09:00 bar's; the first one after it is not.
        self.api.push("08:59:59.9", 27060.0)
        self.api.push("09:00:00", 30000.0)
        self.now = MONDAY_0901
        answer = self.ask(**WINDOW)
        self.assertEqual((answer["command"], answer["status"]), ("opening-window", "ok"))
        data = answer["data"]
        self.assertEqual((data["product"], data["contract"], data["canonical_contract"], data["date"], data["through"]), ("TX", "TXFL6", "TXF202612", "2026-11-16", "09:00"))
        self.assertEqual((data["bar_count"], data["first_bar_at"], data["last_bar_at"]), (15, "2026-11-16T08:46:00+08:00", "2026-11-16T09:00:00+08:00"))
        self.assertEqual((data["completed"], data["read_only"], data["account_queries"], data["subscribe_trade"], data["order_effect"]), (True, True, False, False, "none"))
        self.assertEqual((data["source"], data["source_environment"], data["session"], data["bar_label"], data["bars_basis"]), ("sinopac_shioaji", "production_market_data", "day", "minute_end", "realtime_trades"))
        self.assertEqual((data["sdk_version"], data["delivery_month"], data["evaluated_at"], data["trade_count"]), ("1.7.7", "202612", MONDAY_0901.isoformat(), 31))
        self.assertIsNone(data["artifact"])
        self.assertEqual((data["bars"][0]["open"], data["bars"][0]["close"], data["bars"][-1]["open"], data["bars"][-1]["close"]), (27045.0, 27046.0, 27059.0, 27060.0))
        self.assertEqual((data["bars"][0]["volume"], data["bars"][-1]["volume"]), (3.0, 4.0))
        self.assertEqual(answer["evidence"][0]["path"], str(self.context.resolve()))
        self.monotonic += 1800
        self.assertEqual(self.ask(**WINDOW), answer)
        self.assertEqual((self.api.kbars_calls, self.logins), ([], 1))
        self.assertEqual(self.files_written(), ["state/logins.json"])

    def test_the_signal_runtime_accepts_a_window_built_from_trades(self) -> None:
        from tools.backtest.bin import backtest as backtest_cli

        self.watch()
        self.api.push_opening()
        self.now = MONDAY_0901
        answer = self.ask(**WINDOW)
        realtime = self.data_root / "realtime"
        realtime.mkdir(parents=True)
        saved = realtime / "bot-d1-opening-window-2026-11-16.json"
        saved.write_text(json.dumps(answer, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
        with patch.object(backtest_cli, "OPENING_WINDOW_ROOT", realtime):
            envelope, path, _ = backtest_cli.load_opening_window_evidence(str(saved), as_of=date(2026, 11, 16), through="09:00")
            self.assertEqual((path, envelope["data"]["bars"][0]["open"], envelope["data"]["bars"][-1]["close"]), (saved.resolve(), 27045.0, 27060.0))
            # One price changed after the fact no longer matches the hash.
            answer["data"]["bars"][-1]["close"] = 26000.0
            saved.write_text(json.dumps(answer), encoding="utf-8")
            with self.assertRaises(backtest_cli.CliError) as raised:
                backtest_cli.load_opening_window_evidence(str(saved), as_of=date(2026, 11, 16), through="09:00")
            self.assertEqual(raised.exception.error_code, "opening_window_invalid")

    def test_the_subscription_ends_once_a_trade_from_after_the_window_has_arrived(self) -> None:
        self.watch()
        self.api.push_opening(end=False)
        self.now = datetime(2026, 11, 16, 9, 0, 0, tzinfo=market_cli.TAIPEI)
        self.service.tick()
        # The clock alone does not end it: a trade of 08:59:59 may still be on its way.
        self.assertEqual(self.api.unsubscribed, [])
        self.api.push("08:59:59.9", 27090.0)
        self.api.push("09:00:00", 28000.0)
        # Kept five seconds more, so a trade of the window pushed out of order would still be seen.
        self.now = datetime(2026, 11, 16, 9, 0, 4, tzinfo=market_cli.TAIPEI)
        self.service.tick()
        self.assertEqual(self.api.unsubscribed, [])
        self.now = datetime(2026, 11, 16, 9, 0, 5, tzinfo=market_cli.TAIPEI)
        self.service.tick()
        self.service.tick()
        self.assertEqual(self.api.unsubscribed, ["TXFL6"])
        # A trade the SDK still pushes after that goes nowhere.
        self.api.push("08:59:59.9", 1.0)
        self.now = MONDAY_0901
        self.assertEqual(self.ask(**WINDOW)["data"]["bars"][-1]["close"], 27090.0)

    def test_a_trade_of_the_window_pushed_after_a_later_one_loses_the_window(self) -> None:
        self.watch()
        self.api.push_opening()
        self.api.push("08:59:59.9", 26500.0)
        self.now = MONDAY_0901
        answer = self.ask(**WINDOW)
        self.assertEqual((answer["error"]["code"], answer["error"]["details"]), ("opening_window_watch_lost", {"reason": "trade_out_of_order"}))

    def test_without_a_later_trade_the_subscription_ends_a_minute_after_the_window_and_there_is_no_window(self) -> None:
        self.watch()
        self.api.push_opening(end=False)
        self.now = datetime(2026, 11, 16, 9, 0, 59, tzinfo=market_cli.TAIPEI)
        self.service.tick()
        self.assertEqual(self.api.unsubscribed, [])
        self.now = MONDAY_0901
        self.service.tick()
        self.assertEqual(self.api.unsubscribed, ["TXFL6"])
        self.assertEqual(self.ask(**WINDOW)["error"]["code"], "opening_window_end_not_seen")
        self.assertEqual(self.api.kbars_calls, [])

    def test_a_subscription_finished_too_close_to_the_open_is_ended_and_refused(self) -> None:
        # The request came in time, but the login took until 08:44:31: the opening trade may be missed.
        self.now = MONDAY_0840
        self.login_done_at = datetime(2026, 11, 16, 8, 44, 31, tzinfo=market_cli.TAIPEI)
        answer = self.ask(**WATCH)
        self.assertEqual(answer["error"]["code"], "opening_window_watch_late")
        self.assertEqual((self.api.subscriptions, self.api.unsubscribed), ([("TXFL6", "tick", "v1")], ["TXFL6"]))
        # A login that ends 30 s before the open is in time.
        self.setUp()
        self.now, self.login_done_at = MONDAY_0840, datetime(2026, 11, 16, 8, 44, 30, tzinfo=market_cli.TAIPEI)
        self.assertEqual(self.ask(**WATCH)["status"], "ok")
        self.setUp()
        self.now, self.login_done_at = MONDAY_0840, datetime(2026, 11, 16, 8, 44, 31, tzinfo=market_cli.TAIPEI)
        self.ask(**WATCH)
        self.api.push_opening()
        self.now = MONDAY_0901
        self.assertEqual(self.ask(**WINDOW)["error"]["code"], "opening_window_not_watched")

    def test_an_opening_window_asked_too_early_or_never_watched_is_refused(self) -> None:
        answer = self.ask(**WINDOW)
        self.assertEqual(answer["error"]["code"], "opening_window_not_watched")
        self.watch()
        self.api.push_opening()
        self.now = datetime(2026, 11, 16, 9, 0, 59, tzinfo=market_cli.TAIPEI)
        self.assertEqual(self.ask(**WINDOW)["error"]["code"], "opening_window_incomplete")
        self.assertTrue(self.session.is_open)
        self.assertEqual((self.logins, self.api.kbars_calls), (1, []))

    def test_a_stream_the_sdk_reports_broken_or_a_push_it_cannot_read_loses_the_window(self) -> None:
        for name, break_it, reason in (
            ("down", lambda: self.api.on_down(), "stream_down"),
            ("reconnecting", lambda: self.api.on_event(0, 12, "Session reconnecting", "PRIVATE"), "stream_down"),
            ("reconnected", lambda: self.api.on_event(0, 13, "Session reconnected", "PRIVATE"), "stream_down"),
            ("event that cannot be read", lambda: self.api.on_event(), "stream_down"),
            ("unreadable", lambda: self.api.on_trade(), "tick_invalid"),
            ("no trial-match flag", lambda: self.api.push("08:59:50", 27000.0, simtrade=None), "tick_invalid"),
            ("price is not a number", lambda: self.api.push("08:59:50", "PRIVATE"), "tick_invalid"),
        ):
            with self.subTest(name=name):
                self.setUp()
                self.watch()
                self.api.push_opening(end=False)
                # After 09:00 on the clock too: until a later trade arrives, one of the window's may be missing.
                self.now = datetime(2026, 11, 16, 9, 0, 20, tzinfo=market_cli.TAIPEI)
                break_it()
                self.api.push("09:00:00", 28000.0)
                self.now = MONDAY_0901
                raw = self.service.handle(line(**WINDOW))
                answer = json.loads(raw)
                self.assertEqual((answer["error"]["code"], answer["error"]["details"]), ("opening_window_watch_lost", {"reason": reason}))
                self.assertNotIn(b"PRIVATE", raw)
                self.assertEqual(self.api.kbars_calls, [])
                # Asked to watch it again: the same refusal, and nothing more is subscribed.
                self.now = MONDAY_0840
                self.assertEqual(self.ask(**WATCH)["error"]["code"], "opening_window_watch_lost")
                self.assertEqual(len(self.api.subscriptions), 1)
        # Reported only after a trade from after the window arrived, or an ordinary event: the window stands.
        self.setUp()
        self.watch()
        self.api.on_event(0, 0, "Session up", "PRIVATE")
        self.api.on_event(200, 16, "Subscribe or Unsubscribe ok", "PRIVATE")
        self.api.push_opening()
        self.api.on_down()
        self.api.on_event(0, 12, "Session reconnecting", "PRIVATE")
        self.now = MONDAY_0901
        self.assertEqual(self.ask(**WINDOW)["status"], "ok")

    def test_a_second_window_of_the_same_contract_is_refused(self) -> None:
        self.watch()
        answer = self.ask(**{**WATCH, "through": "09:15"})
        self.assertEqual(answer["error"]["code"], "opening_window_watch_limit")
        self.assertEqual(len(self.api.subscriptions), 1)
        # The first one still gets the contract's trades.
        self.api.push_opening()
        self.now = MONDAY_0901
        self.assertEqual(self.ask(**WINDOW)["status"], "ok")

    def test_a_subscription_the_sdk_refuses_is_the_data_services_failure_and_replaces_the_session(self) -> None:
        self.api.subscribe_failure = TimeoutError("PRIVATE sdk message")
        self.now = MONDAY_0840
        raw = self.service.handle(line(**WATCH))
        answer = json.loads(raw)
        self.assertEqual((answer["error"]["code"], answer["error"]["details"]), ("market_data_service_error", {"exception_type": "TimeoutError"}))
        self.assertNotIn(b"PRIVATE", raw)
        self.assertFalse(self.session.is_open)
        # Nothing is collected for it, and a later try (after the pause) starts from nothing.
        self.api.subscribe_failure = None
        self.assertEqual(self.ask(**WATCH)["error"]["code"], "market_login_backoff")
        self.monotonic += 31
        self.assertEqual(self.ask(**WATCH)["status"], "ok")
        self.assertEqual((self.api.subscriptions, self.logins), ([("TXFL6", "tick", "v1")], 2))

    def test_a_watch_of_a_month_with_no_contract_keeps_the_session_and_subscribes_nothing(self) -> None:
        self.now = MONDAY_0840
        answer = self.ask(**{**WATCH, "delivery_month": "202703"})
        self.assertEqual(answer["error"]["code"], "contract_not_found")
        self.assertTrue(self.session.is_open)
        self.assertEqual(self.api.subscriptions, [])

    def test_a_month_with_no_contract_is_an_error_that_keeps_the_session(self) -> None:
        answer = self.ask(command="quote", product="TMF", delivery_month="202703", max_age_seconds=15)
        self.assertEqual(answer["error"]["code"], "contract_not_found")
        self.assertTrue(self.session.is_open)
        self.assertEqual(self.api.snapshot_calls, [])

    def test_a_refused_login_reaches_the_caller_under_its_own_code_on_both_requests(self) -> None:
        self.login_failure = market_cli.CliError(6, "market_data_service_error", "永豐即時行情服務呼叫失敗", {"exception_type": "TimeoutError"})
        first = self.ask(command="quote", product="TMF", delivery_month="202612", max_age_seconds=15)
        self.assertEqual((first["error"]["code"], first["error"]["details"]), ("market_data_service_error", {"exception_type": "TimeoutError"}))
        self.login_failure = None
        self.now = MONDAY_0840
        for request in ({"command": "quote", "product": "TMF", "delivery_month": "202612", "max_age_seconds": 15}, WATCH):
            answer = self.ask(**request)
            self.assertEqual(answer["error"]["code"], "market_login_backoff", request["command"])
            self.assertEqual(answer["error"]["details"], {"retry_after_seconds": 31})
        self.assertEqual((self.logins, self.budget.used()), (0, 1))

    def test_a_refused_login_inside_the_command_is_not_reported_as_an_unexpected_failure(self) -> None:
        self.now = MONDAY_0840
        self.assertEqual(self.ask(command="quote", product="TX", delivery_month="202612", max_age_seconds=15)["status"], "ok")
        self.session.close("test")  # the month's contract is known, the session is gone
        self.budget.limit = 1
        answer = self.ask(**WATCH)
        self.assertEqual((answer["error"]["code"], answer["error"]["details"]), ("market_login_limit_reached", {"limit": 1}))

    def test_an_unexpected_sdk_failure_replaces_the_session(self) -> None:
        with patch.object(self.api, "snapshots", side_effect=AttributeError("PRIVATE sdk message")):
            raw = self.service.handle(line(command="quote", product="TMF", delivery_month="202612", max_age_seconds=15))
        answer = json.loads(raw)
        self.assertEqual(answer["error"]["code"], "internal_error")
        self.assertEqual(answer["error"]["details"], {"exception_type": "AttributeError"})
        self.assertNotIn(b"PRIVATE", raw)
        self.assertFalse(self.session.is_open)
        self.assertEqual(self.logouts, 1)

    def test_three_empty_snapshots_replace_the_session(self) -> None:
        self.api.empty_snapshots = True
        for _ in range(3):
            self.assertEqual(self.ask(command="quote", product="TMF", delivery_month="202612", max_age_seconds=15)["error"]["code"], "quote_unavailable")
            self.monotonic += 5
        self.assertFalse(self.session.is_open)

    def test_a_request_can_not_name_a_contract_an_output_or_another_command(self) -> None:
        self.now = MONDAY_1402
        for request in (
            {"command": "quote", "product": "TMF", "delivery_month": "202612", "max_age_seconds": 15, "output": "x.json"},
            {"command": "quote", "product": "TMF", "contract": "TMFR1", "max_age_seconds": 15},
            {"command": "contracts", "product": "TMF"},
            {"command": "session-evidence"},
            {"command": "session-evidence", "product": "TMF", "date": "2026-11-16", "near_contract": "TMFR1", "next_contract": "TMFR2"},
            {**DAY_BARS, "output": "workspace/data/market/session-evidence/x.json"},
        ):
            self.assertEqual(self.ask(**request)["status"], "error")
        self.assertEqual((self.logins, self.api.snapshot_calls, self.api.kbars_calls, self.files_written()), (0, [], [], []))

    def test_the_day_sessions_bars_are_the_commands_own_answer_kept_for_the_day(self) -> None:
        self.now = MONDAY_1402
        answer = self.ask(**DAY_BARS)
        self.assertEqual((answer["tool"], answer["command"], answer["status"], answer["error"]), ("market", "session-evidence", "ok", None))
        data = answer["data"]
        self.assertEqual((data["product"], data["date"], data["session"], data["session_complete"], data["historical_rehearsal"]), ("TMF", "2026-11-16", "day", True, False))
        self.assertEqual(
            [(item["code"], item["delivery_month"], item["canonical_contract"], item["bar_count"]) for item in data["contracts"]],
            [("TMFL6", "202612", "TMF202612", 300), ("TMFA7", "202701", "TMF202701", 300)],
        )
        self.assertEqual((data["read_only"], data["account_queries"], data["subscribe_trade"], data["order_effect"]), (True, False, False, "none"))
        self.assertEqual((data["source"], data["source_environment"]), ("sinopac_shioaji", "production_market_data"))
        # One try, and no file: the answer is the envelope.
        self.assertEqual((data["maximum_attempts"], [item["result"] for item in data["attempts"]]), (1, ["complete"]))
        self.assertIsNone(data["artifact"])
        self.assertRegex(data["session_sha256"], r"^[a-f0-9]{64}$")
        self.assertEqual(self.api.kbars_calls, ["TMFL6", "TMFA7"])
        self.assertEqual(self.files_written(), ["state/logins.json"])
        # Asked again, and after the night session has opened: from memory.
        self.monotonic += 600
        self.assertEqual(self.ask(**DAY_BARS), answer)
        self.now = datetime(2026, 11, 16, 15, 12, tzinfo=market_cli.TAIPEI)
        self.assertEqual(self.ask(**DAY_BARS), answer)
        self.assertEqual((self.api.kbars_calls, self.logins), (["TMFL6", "TMFA7"], 1))
        # Saved as a file, the answer is what the Tool's own reader of such evidence accepts.
        saved = self.data_root / "session-evidence" / "tmf-2026-11-16-bot-data.json"
        saved.parent.mkdir(parents=True)
        saved.write_text(json.dumps(answer), encoding="utf-8")
        loaded, _, _ = market_cli.load_session_evidence_artifact(str(saved), product="TMF", trading_date="2026-11-16")
        self.assertEqual(loaded["data"]["session_sha256"], data["session_sha256"])

    def test_the_data_jobs_tx_capture_is_what_b1s_1330_reader_accepts(self) -> None:
        # The bots' data job saves the service's TX answer as is under the name
        # the old Paper uses; B1's signal reads its 13:30 price from there.
        from tools.backtest.bin import backtest as backtest_cli

        self.now = MONDAY_1402
        answer = self.ask(**{**DAY_BARS, "product": "TX"})
        self.assertEqual(answer["status"], "ok")
        folder = self.data_root / "session-evidence"
        folder.mkdir(parents=True)
        (folder / "tx-basis-2026-11-16.json").write_text(json.dumps(answer, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
        with patch.object(backtest_cli, "SESSION_EVIDENCE_ROOT", folder):
            prices, evidence = backtest_cli.load_operational_basis_1330(date(2026, 11, 16), date(2026, 11, 16))
        near = answer["data"]["contracts"][0]
        bar = next(item for item in near["bars"] if item["timestamp"] == "2026-11-16T13:29:00+08:00")
        self.assertEqual(prices, {"2026-11-16": ("202612", float(bar["close"]))})
        self.assertEqual([item["type"] for item in evidence], ["operational_basis_session_evidence"])

    def test_the_two_months_asked_for_decide_the_contracts(self) -> None:
        self.now = MONDAY_1402
        answer = self.ask(**{**DAY_BARS, "product": "TX"})
        self.assertEqual([item["code"] for item in answer["data"]["contracts"]], ["TXFL6", "TXFA7"])
        # A month with no contract is refused before any bar is read; the session stays.
        answer = self.ask(**{**DAY_BARS, "near_month": "202701", "next_month": "202703"})
        self.assertEqual(answer["error"]["code"], "contract_not_found")
        self.assertEqual(self.api.kbars_calls, ["TXFL6", "TXFA7"])
        # Two months that are not neighbours are the command's own refusal.
        self.api.tmf.items.append(SimpleNamespace(code="TMFB7", delivery_month="202702"))
        answer = self.ask(**{**DAY_BARS, "next_month": "202702"})
        self.assertEqual(answer["error"]["code"], "contract_pair_not_adjacent")
        self.assertTrue(self.session.is_open)
        self.assertEqual(self.files_written(), ["state/logins.json"])

    def test_the_day_sessions_bars_are_not_read_before_the_close_or_once_the_night_session_is_near(self) -> None:
        for moment in (MONDAY_0901, datetime(2026, 11, 16, 13, 44, 59, tzinfo=market_cli.TAIPEI), datetime(2026, 11, 16, 14, 55, tzinfo=market_cli.TAIPEI)):
            self.now = moment
            answer = self.ask(**DAY_BARS)
            self.assertEqual(answer["error"]["code"], "session_evidence_window_closed", moment)
        self.assertEqual((self.logins, self.api.kbars_calls), (0, []))
        # The service opens when the command itself takes the session as complete.
        self.now = datetime(2026, 11, 16, 13, 45, tzinfo=market_cli.TAIPEI)
        self.assertEqual(self.ask(**DAY_BARS)["status"], "ok")

    def test_a_broker_call_that_times_out_is_one_try_and_replaces_the_session(self) -> None:
        self.now = MONDAY_1402
        self.api.kbars_failure = TimeoutError("PRIVATE sdk message")
        raw = self.service.handle(line(**DAY_BARS))
        answer = json.loads(raw)
        self.assertEqual(answer["error"]["code"], "market_data_service_error")
        self.assertEqual(answer["error"]["details"], {"failure_stage": "kbars_request", "exception_type": "TimeoutError"})
        self.assertNotIn(b"PRIVATE", raw)
        # No retry inside the request, and the next month is not asked after the near one failed.
        self.assertEqual(self.api.kbars_calls, ["TMFL6"])
        self.assertFalse(self.session.is_open)
        self.assertEqual(self.logouts, 1)
        # The login that replaces the session waits, like after any failure of the data service.
        self.api.kbars_failure = None
        self.assertEqual(self.ask(**DAY_BARS)["error"]["code"], "market_login_backoff")
        self.monotonic += 31
        self.assertEqual(self.ask(**DAY_BARS)["status"], "ok")
        self.assertEqual(self.logins, 2)

    def test_bars_that_are_not_complete_yet_keep_the_session_and_say_why(self) -> None:
        self.now = MONDAY_1402
        whole = self.api.kbars
        self.api.kbars = lambda contract, start, end, timeout: {name: values[:200] for name, values in whole(contract, start, end, timeout).items()}
        answer = self.ask(**DAY_BARS)
        self.assertEqual(answer["error"]["code"], "day_session_evidence_unavailable")
        # The Tool's own word for a day whose bars do not cover the whole session yet.
        self.assertEqual(answer["error"]["details"]["last_error_code"], "day_session_timestamp_mapping_invalid")
        self.assertEqual([item["result"] for item in answer["error"]["details"]["attempts"]], ["retryable_failure"])
        self.assertTrue(self.session.is_open)
        self.assertEqual(self.api.kbars_calls, ["TMFL6"])
        # Asked again once the bars are whole, the same request is answered.
        self.api.kbars = whole
        self.monotonic += 300
        self.assertEqual(self.ask(**DAY_BARS)["status"], "ok")
        self.assertEqual(self.logins, 1)


class CommandContractTest(ServeFixture):
    """What changed in the three CLI commands must not change the CLI."""

    def args(self, **fields) -> SimpleNamespace:
        return SimpleNamespace(context=str(self.context), **fields)

    def session(self, api):
        @contextlib.contextmanager
        def manager():
            yield api, "1.7.7"

        return manager

    def test_the_cli_still_refuses_an_empty_output_path(self) -> None:
        api = LegacyApi()
        with patch.object(market_cli, "realtime_market_session", side_effect=self.session(api)):
            with self.assertRaises(market_cli.CliError) as quote:
                market_cli.command_quote(self.args(product="TMF", contract="TMFL6", max_age_seconds=15, output=""))
            with self.assertRaises(market_cli.CliError) as window:
                market_cli.command_opening_window(self.args(product="TX", contract="TXFL6", date="2026-11-16", through="09:00", output=""))
        self.assertEqual((quote.exception.error_code, window.exception.error_code), ("quote_output_not_allowed", "quote_output_not_allowed"))
        self.assertEqual((api.snapshot_calls, api.kbars_calls), ([], []))

    def test_the_cli_parser_still_requires_an_output_for_both_commands(self) -> None:
        parser = market_cli.build_parser()
        for arguments in (
            ["quote", "--product", "TMF", "--contract", "TMFL6", "--context", "c"],
            ["opening-window", "--product", "TX", "--contract", "TXFL6", "--date", "2026-11-16", "--through", "09:00", "--context", "c"],
        ):
            with self.assertRaises(market_cli.CliError) as raised:
                parser.parse_args(arguments)
            self.assertEqual(raised.exception.error_code, "invalid_input")

    def test_the_cli_logs_in_by_itself_and_names_its_artifact(self) -> None:
        api = LegacyApi()
        output = self.data_root / "realtime" / "quote.json"
        with patch.object(market_cli, "realtime_market_session", side_effect=self.session(api)) as login:
            envelope, exit_code = market_cli.command_quote(self.args(product="TMF", contract="TMFL6", max_age_seconds=15, output=str(output)))
        self.assertEqual((exit_code, envelope["data"]["artifact"], login.call_count), (0, str(output.resolve()), 1))

    def day_bars_args(self, **overrides) -> SimpleNamespace:
        values = {"product": "TMF", "near_contract": "TMFL6", "next_contract": "TMFA7", "date": "2026-11-16", "max_attempts": 3, "retry_interval_seconds": 0}
        return self.args(**{**values, **overrides})

    def test_the_cli_day_session_evidence_still_needs_a_governed_output_and_names_it(self) -> None:
        self.now = MONDAY_1402
        api = LegacyApi()
        output = self.data_root / "session-evidence" / "tmf-2026-11-16-test.json"
        with patch.object(market_cli, "realtime_market_session", side_effect=self.session(api)) as login:
            for refused, code in (("", "session_evidence_output_not_allowed"), (str(self.root / "elsewhere.json"), "session_evidence_output_not_allowed"),
                                  (str(output.with_suffix(".txt")), "session_evidence_output_format_invalid")):
                with self.assertRaises(market_cli.CliError) as raised:
                    market_cli.command_session_evidence(self.day_bars_args(output=refused))
                self.assertEqual(raised.exception.error_code, code)
            self.assertEqual((login.call_count, api.kbars_calls), (0, []))
            envelope, exit_code = market_cli.command_session_evidence(self.day_bars_args(output=str(output)))
        self.assertEqual((exit_code, envelope["data"]["artifact"], envelope["data"]["maximum_attempts"], login.call_count), (0, str(output.resolve()), 3, 1))
        with self.assertRaises(market_cli.CliError) as raised:
            market_cli.build_parser().parse_args(
                ["session-evidence", "--product", "TMF", "--near-contract", "TMFL6", "--next-contract", "TMFA7", "--date", "2026-11-16", "--context", "c"]
            )
        self.assertEqual(raised.exception.error_code, "invalid_input")

    def test_the_cli_day_session_evidence_still_reports_a_timeout_under_its_own_code(self) -> None:
        # Only the service renames it (to let its shared session go); the CLI and the Host Broker gateway see what they always saw.
        self.now = MONDAY_1402
        api = LegacyApi()
        api.kbars_failure = TimeoutError("slow")
        output = self.data_root / "session-evidence" / "tmf-2026-11-16-test.json"
        with patch.object(market_cli, "realtime_market_session", side_effect=self.session(api)):
            with self.assertRaises(market_cli.CliError) as raised:
                market_cli.command_session_evidence(self.day_bars_args(output=str(output)))
        self.assertEqual((raised.exception.error_code, raised.exception.details["last_error_code"]), ("day_session_evidence_unavailable", "market_data_service_error"))
        self.assertEqual(api.kbars_calls, ["TMFL6"] * 3)


class CommandServeTest(ServeFixture):
    def args(self, **overrides) -> SimpleNamespace:
        values = {
            "context": str(self.context), "socket": "/run/aiql-market/market.sock", "socket_gid": 10001, "state_dir": "/var/lib/aiql-market",
            "daily_login_limit": 40, "idle_seconds": 600, "restart_when_changed": "/opt/aiql/host-broker/current", "check": True, "format": "json",
        }
        values.update(overrides)
        return SimpleNamespace(**values)

    def test_check_describes_the_service_without_logging_in_or_listening(self) -> None:
        with patch.object(market_cli, "realtime_market_session", side_effect=AssertionError("no login")), patch.object(
            market_cli, "require_shioaji_secrets", side_effect=AssertionError("no secret read")
        ), patch.object(market_cli.market_service, "serve", side_effect=AssertionError("no socket")):
            envelope, exit_code = market_cli.command_serve(self.args())
        self.assertEqual((exit_code, envelope["command"], envelope["status"]), (0, "serve", "ok"))
        self.assertEqual(
            envelope["data"],
            {
                "source": "sinopac_shioaji", "source_environment": "production_market_data",
                "socket": "/run/aiql-market/market.sock", "state_dir": "/var/lib/aiql-market",
                "daily_login_limit": 40, "idle_seconds": 600, "requests": ["opening-window", "opening-window-watch", "quote", "session-evidence", "status"],
                # This Context does not say how many connections the Owner's other programs hold.
                "login_approved": False,
                "shioaji_connections": {
                    "limit_per_person": 5, "host_broker": 2, "market_service": 1,
                    "owner_other_programs": None, "owner_confirmation": None, "login_approved": False,
                },
                "read_only": True, "account_queries": False, "subscribe_trade": False, "order_effect": "none",
                "checked": True, "started": False,
            },
        )
        self.assertEqual(envelope["evidence"][0]["type"], "task_context")

    def test_the_login_needs_the_owners_recorded_count_of_other_connections(self) -> None:
        decision = "workspace/decisions/2026-11-16-owner-shioaji-connections.md"
        cases = [
            # (owner_other_programs, owner_confirmation, approved)
            ("0", decision, True), ("1", decision, True), ("2", decision, True),
            # Three more would leave the Host Broker's two and this one no room within five.
            ("3", decision, False), ("5", decision, False), ("40", decision, False),
            ("-1", decision, False), ("1.0", decision, False), ("true", decision, False), ("'1'", decision, False), ("null", decision, False),
            # A number nobody recorded the Owner saying is not a confirmation.
            ("1", "null", False), ("1", "''", False), ("1", "true", False), ("1", "notes/owner-said-so.md", False),
            ("1", "workspace/decisions/../context/x.md", False), ("1", "workspace/decisions/2026-11-16-owner.txt", False),
        ]
        for others, confirmation, approved in cases:
            with self.subTest(others=others, confirmation=confirmation):
                self.context.write_text(
                    APPROVED_CONTEXT + f"shioaji_connection_budget:\n  owner_other_programs: {others}\n  owner_confirmation: {confirmation}\n",
                    encoding="utf-8",
                )
                data = market_cli.command_serve(self.args())[0]["data"]
                self.assertIs(data["login_approved"], approved)
                self.assertIs(data["shioaji_connections"]["login_approved"], approved)
        for block in ("", "shioaji_connection_budget: 1\n", "shioaji_connection_budget: [1]\n", "shioaji_connection_budget: {}\n"):
            with self.subTest(block=block):
                self.context.write_text(APPROVED_CONTEXT + block, encoding="utf-8")
                self.assertIs(market_cli.command_serve(self.args())[0]["data"]["login_approved"], False)
        self.assertEqual(
            (market_cli.SHIOAJI_CONNECTIONS_PER_PERSON, market_cli.HOST_BROKER_CONNECTIONS, market_cli.MARKET_SERVICE_CONNECTIONS), (5, 2, 1)
        )

    def test_the_context_must_approve_read_only_market_data(self) -> None:
        for change in ("status: active", "read_only_login_approved: true", "account_queries: false", "trading: false", "environment: production_market_data"):
            with self.subTest(change=change):
                self.context.write_text(APPROVED_CONTEXT.replace(change, change.split(":")[0] + ": other"), encoding="utf-8")
                with self.assertRaises(market_cli.CliError) as raised:
                    market_cli.command_serve(self.args())
                self.assertEqual(raised.exception.error_code, "realtime_market_context_not_approved")
        with self.assertRaises(market_cli.CliError) as raised:
            market_cli.command_serve(self.args(context=""))
        self.assertEqual(raised.exception.error_code, "context_required")

    def test_paths_and_limits_are_checked_before_anything_starts(self) -> None:
        cases = [
            ({"socket": "market.sock"}, "serve_path_invalid"),
            ({"state_dir": "state"}, "serve_path_invalid"),
            ({"restart_when_changed": "current"}, "serve_path_invalid"),
            ({"daily_login_limit": 0}, "serve_login_limit_invalid"),
            ({"daily_login_limit": 201}, "serve_login_limit_invalid"),
            ({"idle_seconds": 59}, "serve_idle_invalid"),
            ({"idle_seconds": 3601}, "serve_idle_invalid"),
            ({"socket_gid": -1}, "serve_socket_gid_invalid"),
        ]
        with patch.object(market_cli.market_service, "serve", side_effect=AssertionError("no socket")):
            for overrides, code in cases:
                with self.subTest(overrides=overrides):
                    with self.assertRaises(market_cli.CliError) as raised:
                        market_cli.command_serve(self.args(check=False, **overrides))
                    self.assertEqual(raised.exception.error_code, code)

    def test_without_the_broker_keys_it_stops_before_listening(self) -> None:
        with patch.dict(os.environ, {}, clear=False), patch.object(market_cli.market_service, "serve", side_effect=AssertionError("no socket")):
            os.environ.pop("SHIOAJI_API_KEY", None)
            os.environ.pop("SHIOAJI_SECRET_KEY", None)
            with self.assertRaises(market_cli.CliError) as raised:
                market_cli.command_serve(self.args(check=False))
        self.assertEqual(raised.exception.error_code, "secret_unavailable")

    def test_it_serves_with_the_given_limit_idle_time_and_socket(self) -> None:
        seen: dict = {}

        def fake_serve(served, session, socket_path, *, socket_gid=None, watched_link=None, started_from=None):
            seen.update(service=served, session=session, socket_path=socket_path, socket_gid=socket_gid, watched_link=watched_link, started_from=started_from)
            return "terminated"

        state_dir = self.root / "var" / "state"
        with patch.object(market_cli, "require_shioaji_secrets", return_value=("k", "s")), patch.object(
            market_cli, "quiet_import_shioaji", return_value=SimpleNamespace(__version__="1.7.7")
        ), patch.object(market_cli.market_service, "serve", side_effect=fake_serve):
            envelope, exit_code = market_cli.command_serve(
                self.args(check=False, state_dir=str(state_dir), daily_login_limit=7, idle_seconds=120, restart_when_changed=None, socket_gid=None)
            )
        self.assertEqual((exit_code, envelope["data"]["started"], envelope["data"]["stopped"]), (0, True, "terminated"))
        self.assertNotIn("checked", envelope["data"])
        self.assertEqual((seen["socket_path"], seen["socket_gid"], seen["watched_link"], seen["started_from"]), (Path("/run/aiql-market/market.sock"), None, None, None))
        session = seen["session"]
        self.assertIsInstance(session, service.MarketSession)
        self.assertIsInstance(seen["service"], service.MarketService)
        # The Tool's own errors are passed on to a caller; nothing else is.
        self.assertEqual(seen["service"]._tool_errors, (service.ServiceError, market_cli.CliError))
        # Without the Owner's recorded count the service runs but never logs in.
        self.assertIs(session.login_approved, False)
        self.assertIs(envelope["data"]["login_approved"], False)
        self.assertEqual((session._budget.path, session._budget.limit, session._idle_seconds), (state_dir / "logins.json", 7, 120.0))
        self.assertIs(session._factory, market_cli.realtime_market_session)
        keeps = session._keeps_session
        self.assertTrue(keeps(market_cli.CliError(4, "quote_unavailable", "x")))
        self.assertTrue(keeps(service.ServiceError("market_service_busy", "x")))
        self.assertFalse(keeps(market_cli.CliError(6, "market_data_service_error", "x")))
        self.assertFalse(keeps(RuntimeError("x")))
        self.assertFalse(keeps(KeyboardInterrupt()))
        self.assertFalse(state_dir.exists(), "nothing is written before the first login")

    def test_a_confirmed_context_lets_it_log_in_and_the_release_link_is_compared_with_its_own_code(self) -> None:
        self.context.write_text(APPROVED_CONTEXT + CONFIRMED_CONNECTIONS, encoding="utf-8")
        seen: dict = {}

        def fake_serve(served, session, socket_path, **options):
            seen.update(session=session, **options)
            return "release_changed"

        with patch.object(market_cli, "require_shioaji_secrets", return_value=("k", "s")), patch.object(
            market_cli, "quiet_import_shioaji", return_value=SimpleNamespace(__version__="1.7.7")
        ), patch.object(market_cli.market_service, "serve", side_effect=fake_serve):
            envelope, _ = market_cli.command_serve(self.args(check=False, state_dir=str(self.root / "var" / "state")))
        self.assertIs(seen["session"].login_approved, True)
        self.assertEqual(
            envelope["data"]["shioaji_connections"],
            {"limit_per_person": 5, "host_broker": 2, "market_service": 1, "owner_other_programs": 1,
             "owner_confirmation": "workspace/decisions/2026-11-16-owner-shioaji-connections.md", "login_approved": True},
        )
        # Not where the link points by now: the release this process's code is in.
        self.assertEqual((seen["watched_link"], seen["started_from"]), (Path("/opt/aiql/host-broker/current"), market_cli.REPOSITORY_ROOT))

    def test_the_parser_offers_serve_with_safe_defaults(self) -> None:
        args = market_cli.build_parser().parse_args(["serve", "--context", "c", "--socket", "/s", "--state-dir", "/d"])
        self.assertIs(args.handler, market_cli.command_serve)
        self.assertEqual((args.daily_login_limit, args.idle_seconds, args.socket_gid, args.restart_when_changed, args.check), (40, 600, None, None, False))


if __name__ == "__main__":
    unittest.main()
