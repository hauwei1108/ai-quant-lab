"""FinMind TaiwanFuturesTick → day-session minute bars (FuturesKbars1mFromTick)."""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
MODULE_PATH = ROOT / "tools" / "market" / "bin" / "market.py"
SPEC = importlib.util.spec_from_file_location("market_cli_tick", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
market_cli = importlib.util.module_from_spec(SPEC)
sys.modules["market_cli_tick"] = market_cli
SPEC.loader.exec_module(market_cli)


def tick(trading_date: date, hour: int, minute: int, second: float, contract: str, price: float, volume: int = 1, futures_id: str = "TX") -> dict:
    whole = int(second)
    micro = int(round((second - whole) * 1_000_000))
    stamp = datetime.combine(trading_date, time(hour, minute, whole, micro))
    return {"date": stamp.strftime("%Y-%m-%d %H:%M:%S.%f"), "futures_id": futures_id, "contract_date": contract, "price": price, "volume": volume}


def complete_day_ticks(trading_date: date, contract: str, *, base: float = 20000.0, skip_minutes: set[int] = frozenset(), futures_id: str = "TX") -> list[dict]:
    rows = []
    for index in range(300):
        if index in skip_minutes:
            continue
        hour, minute = divmod(8 * 60 + 45 + index, 60)
        rows.append(tick(trading_date, hour, minute, 0.5, contract, base + index, 2, futures_id))
        rows.append(tick(trading_date, hour, minute, 30.0, contract, base + index + 1, 1, futures_id))
        rows.append(tick(trading_date, hour, minute, 59.9, contract, base + index - 1, 1, futures_id))
    return rows


class AggregationTest(unittest.TestCase):
    def test_complete_day_builds_300_minute_end_labelled_bars(self) -> None:
        day = date(2026, 1, 5)
        rows = complete_day_ticks(day, "202601")
        rows.append(tick(day, 13, 45, 0.0, "202601", 20500.0, 7))  # closing match joins 13:45
        rows.append(tick(day, 13, 46, 0.0, "202601", 1.0, 1))  # after the session, ignored
        rows.append(tick(day, 9, 0, 1.0, "202601/202602", 50.0, 1))  # spread, ignored
        rows.append(tick(day, 9, 0, 1.0, "202602", 20100.0, 3))  # next month, sparse
        rows.append(tick(day - timedelta(days=1), 9, 0, 1.0, "202601", 1.0, 1))  # night session of prior date
        aggregate = market_cli.aggregate_tick_day_session_bars(rows, futures_id="TX", trading_date=day)
        self.assertTrue(aggregate["complete"])
        self.assertEqual((aggregate["near_contract"], aggregate["next_contract"]), ("202601", "202602"))
        bars = aggregate["near_bars"]
        self.assertEqual(len(bars), 300)
        self.assertEqual(bars[0]["timestamp"], datetime.combine(day, time(8, 46), tzinfo=market_cli.TAIPEI).isoformat())
        self.assertEqual(bars[-1]["timestamp"], datetime.combine(day, time(13, 45), tzinfo=market_cli.TAIPEI).isoformat())
        first = bars[0]
        # FinMind tick volume is double sided; stored volume/amount are halved to match Shioaji.
        self.assertEqual((first["open"], first["high"], first["low"], first["close"], first["volume"]), (20000.0, 20001.0, 19999.0, 19999.0, 2))
        self.assertEqual(first["amount"], (20000.0 * 2 + 20001.0 + 19999.0) / 2)
        self.assertEqual(first["tick_count"], 3)
        last = bars[-1]
        self.assertEqual((last["close"], last["volume"], last["tick_count"]), (20500.0, 5.5, 4))
        self.assertEqual(len(aggregate["next_bars"]), 1)
        self.assertEqual(aggregate["near_tick_count"], 901)

    def test_missing_minute_marks_day_incomplete_without_filling(self) -> None:
        day = date(2026, 1, 5)
        aggregate = market_cli.aggregate_tick_day_session_bars(complete_day_ticks(day, "202601", skip_minutes={120}), futures_id="TX", trading_date=day)
        self.assertFalse(aggregate["complete"])
        self.assertEqual(aggregate["exclusion_reason"], "incomplete_day")
        self.assertEqual(len(aggregate["near_bars"]), 299)

    def test_near_month_follows_third_wednesday_and_flags_expiry_day(self) -> None:
        expiry = market_cli.third_wednesday(2026, 1)
        months = {"202601", "202602", "202603"}
        self.assertEqual(market_cli.select_tick_continuous_contracts(months, expiry - timedelta(days=1)), ("202601", "202602", "202603", False))
        self.assertEqual(market_cli.select_tick_continuous_contracts(months, expiry), ("202601", "202602", "202603", True))
        self.assertEqual(market_cli.select_tick_continuous_contracts(months, expiry + timedelta(days=1)), ("202602", "202603", None, False))
        self.assertEqual(market_cli.select_tick_continuous_contracts({"202601/202602", "2026W1"}, expiry), (None, None, None, False))

    def test_expiry_day_splices_expiring_month_through_13_30_then_next_month(self) -> None:
        expiry = market_cli.third_wednesday(2026, 1)
        expiring = [row for row in complete_day_ticks(expiry, "202601", base=20000.0) if row["date"] < f"{expiry} 13:30:00"]
        expiring.append(tick(expiry, 13, 30, 0.2, "202601", 1.0, 2))  # 13:30:00.2 tick of the expiring month is dropped, as in Shioaji
        following = complete_day_ticks(expiry, "202602", base=21000.0)
        third = complete_day_ticks(expiry, "202603", base=22000.0)
        aggregate = market_cli.aggregate_tick_day_session_bars(expiring + following + third, futures_id="TX", trading_date=expiry)
        self.assertTrue(aggregate["complete"])
        self.assertEqual((aggregate["near_contract"], aggregate["next_contract"]), ("202601", "202602"))
        self.assertEqual(aggregate["expiry_day_roll"], {"last_expiring_bar": "13:30", "near_after_roll": "202602", "next_after_roll": "202603"})
        bars = aggregate["near_bars"]
        self.assertEqual(len(bars), 300)
        by_time = {bar["timestamp"][11:16]: bar for bar in bars}
        self.assertEqual((by_time["13:30"]["contract_date"], by_time["13:30"]["open"]), ("202601", 20000.0 + 284))
        self.assertEqual((by_time["13:31"]["contract_date"], by_time["13:31"]["open"]), ("202602", 21000.0 + 285))
        self.assertEqual({bar["contract_date"] for bar in bars[:285]}, {"202601"})
        self.assertEqual({bar["contract_date"] for bar in bars[285:]}, {"202602"})
        self.assertEqual(aggregate["near_tick_count"], 900)
        next_bars = aggregate["next_bars"]
        self.assertEqual(len(next_bars), 300)
        self.assertEqual(({bar["contract_date"] for bar in next_bars[:285]}, {bar["contract_date"] for bar in next_bars[285:]}), ({"202602"}, {"202603"}))
        # A day before expiry is not spliced.
        plain = market_cli.aggregate_tick_day_session_bars(complete_day_ticks(expiry - timedelta(days=1), "202601") + complete_day_ticks(expiry - timedelta(days=1), "202602", base=21000.0), futures_id="TX", trading_date=expiry - timedelta(days=1))
        self.assertIsNone(plain["expiry_day_roll"])
        self.assertEqual({bar["contract_date"] for bar in plain["near_bars"]}, {"202601"})

    def test_foreign_product_rows_are_rejected(self) -> None:
        day = date(2026, 1, 5)
        with self.assertRaises(market_cli.CliError) as raised:
            market_cli.aggregate_tick_day_session_bars([tick(day, 9, 0, 1.0, "202601", 100.0, 1, futures_id="MTX")], futures_id="TX", trading_date=day)
        self.assertEqual(raised.exception.error_code, "futures_tick_schema_invalid")


class SyncTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.original_root = market_cli.DATA_ROOT
        market_cli.DATA_ROOT = Path(self.temp.name)
        self.addCleanup(setattr, market_cli, "DATA_ROOT", self.original_root)
        self.days = [date(2026, 1, 5), date(2026, 1, 6), date(2026, 1, 7)]
        patcher = patch.object(market_cli, "taiwan_research_request_dates", side_effect=lambda start, end: [day for day in self.days if start <= day <= end])
        patcher.start(); self.addCleanup(patcher.stop)
        sleep = patch.object(market_cli.time_module, "sleep", return_value=None)
        self.sleep = sleep.start(); self.addCleanup(sleep.stop)

    def args(self, **overrides) -> SimpleNamespace:
        values = {"context": None, "source": "finmind", "dataset": "futures-kbars-from-tick", "product": "TMF", "start": "2026-01-05", "end": "2026-01-07", "session": "day", "dry_run": False}
        values.update(overrides)
        return SimpleNamespace(**values)

    def test_dry_run_lists_dates_and_writes_nothing(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            envelope, code = market_cli.command_data_sync(self.args(dry_run=True))
        self.assertEqual(code, 0)
        self.assertTrue(envelope["data"]["dry_run"])
        self.assertEqual(envelope["data"]["trading_dates"], ["2026-01-05", "2026-01-06", "2026-01-07"])
        self.assertEqual(envelope["data"]["contracts"], ["TMFR1", "TMFR2"])
        self.assertFalse(envelope["data"]["qualification_eligible"])
        self.assertEqual(list(Path(self.temp.name).rglob("*")), [])

    def test_sync_requires_token_and_bounded_range(self) -> None:
        with patch.dict(os.environ, {}, clear=True), self.assertRaises(market_cli.CliError) as raised:
            market_cli.command_data_sync(self.args())
        self.assertEqual(raised.exception.error_code, "secret_unavailable")
        with patch.dict(os.environ, {"FINMIND_TOKEN": "t"}), self.assertRaises(market_cli.CliError) as raised:
            market_cli.command_data_sync(self.args(end="2026-01-20"))
        self.assertEqual(raised.exception.error_code, "finmind_tick_kbars_range_too_large")
        with patch.dict(os.environ, {"FINMIND_TOKEN": "t"}), self.assertRaises(market_cli.CliError) as raised:
            market_cli.command_data_sync(self.args(product="MTX"))
        self.assertEqual(raised.exception.error_code, "finmind_tick_kbars_product_unsupported")
        self.assertEqual(list(Path(self.temp.name).rglob("*")), [])

    def test_sync_writes_same_shape_snapshot_and_excludes_incomplete_days(self) -> None:
        calls: list[tuple[str, date]] = []

        def fake_request(token, futures_id, day):
            calls.append((futures_id, day))
            if day == self.days[1]:
                raise market_cli.CliError(4, "empty_dataset", "none")
            skip = {10} if day == self.days[2] else set()
            rows = complete_day_ticks(day, "202601", skip_minutes=skip, futures_id="TMF")
            rows.append(tick(day, 9, 0, 1.0, "202602", 20100.0, 3, futures_id="TMF"))
            return rows

        with patch.dict(os.environ, {"FINMIND_TOKEN": "t"}), patch.object(market_cli, "request_finmind_futures_tick", side_effect=fake_request):
            envelope, code = market_cli.command_data_sync(self.args())
        self.assertEqual(code, 0)
        self.assertEqual(calls, [("TMF", day) for day in self.days])
        self.assertEqual(self.sleep.call_count, 2)
        data = envelope["data"]
        self.assertEqual((data["source"], data["dataset"], data["product"]), ("finmind", "FuturesKbars1mFromTick", "TMF"))
        self.assertEqual((data["data_start"], data["data_end"], data["trading_date_count"]), ("2026-01-05", "2026-01-05", 1))
        self.assertEqual(data["excluded_signal_dates"]["2026-01-06"]["reason"], "no_ticks")
        self.assertEqual(data["excluded_signal_dates"]["2026-01-07"], {"reason": "incomplete_day", "contract": "202601", "observed_bar_count": 299, "expected_bar_count": 300})
        self.assertEqual(data["record_count"], 301)
        root = Path(self.temp.name) / "finmind" / "FuturesKbars1mFromTick" / "TMF"
        index = json.loads((root / "latest-index.json").read_text(encoding="utf-8"))
        self.assertEqual((index["source"], index["dataset"], index["product"], len(index["snapshots"])), ("finmind", "FuturesKbars1mFromTick", "TMF", 1))
        manifest = json.loads(Path(data["manifest"]).read_text(encoding="utf-8"))
        for field, value in market_cli.MINUTE_SNAPSHOT_SAFETY_FIELDS.items():
            self.assertEqual(manifest[field], value)
        self.assertFalse(manifest["qualification_eligible"])
        self.assertTrue(manifest["research_only"])
        self.assertEqual(manifest["derivation"], market_cli.FINMIND_TICK_DERIVATION)
        coverage = manifest["contract_coverage"]["TMFR1"]
        self.assertEqual((coverage["role"], coverage["signal_eligible"], coverage["requires_complete_day"]), ("signal_source", True, True))
        self.assertEqual(coverage["dates"]["2026-01-05"]["status"], "complete")
        self.assertEqual(coverage["dates"]["2026-01-05"]["contract_date"], "202601")
        self.assertEqual(manifest["contract_coverage"]["TMFR2"]["dates"]["2026-01-05"]["observed_bar_count"], 1)
        rows = [json.loads(line) for line in Path(data["artifact"]).read_text(encoding="utf-8").splitlines()]
        signal_rows = [row for row in rows if row["contract"] == "TMFR1"]
        self.assertEqual(len(signal_rows), 300)
        self.assertEqual({row["trading_date"] for row in signal_rows}, {"2026-01-05"})
        self.assertEqual({row["session"] for row in rows}, {"day"})
        self.assertEqual({row["research_role"] for row in signal_rows}, {"signal_source"})
        self.assertTrue(all(row["signal_eligible"] for row in signal_rows))
        self.assertEqual(set(signal_rows[0]) >= {"source", "dataset", "product", "contract", "continuous_contract", "research_role", "signal_eligible", "trading_date", "session", "timestamp", "open", "high", "low", "close", "volume", "amount", "contract_date", "tick_count"}, True)
        # A second batch appends a new immutable snapshot and leaves the first untouched.
        with patch.dict(os.environ, {"FINMIND_TOKEN": "t"}), patch.object(market_cli, "request_finmind_futures_tick", side_effect=fake_request):
            market_cli.command_data_sync(self.args(start="2026-01-05", end="2026-01-05"))
        index = json.loads((root / "latest-index.json").read_text(encoding="utf-8"))
        self.assertEqual(len(index["snapshots"]), 2)
        self.assertTrue(Path(data["artifact"]).is_file())
        status, code = market_cli.command_data_status(SimpleNamespace(context=None, product="TMF", dataset="futures-kbars-from-tick"))
        self.assertEqual(code, 0)
        self.assertEqual((status["data"]["complete_day_count"], status["data"]["partition_count"], status["data"]["data_start"]), (1, 2, "2026-01-05"))
        self.assertFalse(status["data"]["qualification_eligible"])
        self.assertIn("2026-01-07", status["data"]["excluded_signal_dates"])

    def test_sync_retries_throttling_then_fails_whole_batch_without_writing(self) -> None:
        attempts = []

        def throttled(token, futures_id, day):
            attempts.append(day)
            raise market_cli.CliError(6, "finmind_http_error", "throttled", {"http_status": 429})

        with patch.dict(os.environ, {"FINMIND_TOKEN": "t"}), patch.object(market_cli, "request_finmind_futures_tick", side_effect=throttled), self.assertRaises(market_cli.CliError) as raised:
            market_cli.command_data_sync(self.args())
        self.assertEqual(raised.exception.error_code, "finmind_http_error")
        self.assertEqual(len(attempts), market_cli.FINMIND_TICK_MAX_ATTEMPTS)
        self.assertEqual(list(Path(self.temp.name).rglob("*")), [])

    def test_sync_rejects_foreign_index_without_writing(self) -> None:
        root = Path(self.temp.name) / "finmind" / "FuturesKbars1mFromTick" / "TMF"
        root.mkdir(parents=True)
        (root / "latest-index.json").write_text(json.dumps({"source": "shioaji", "dataset": "FuturesKbars1m", "product": "TMF", "snapshots": []}), encoding="utf-8")
        with patch.dict(os.environ, {"FINMIND_TOKEN": "t"}), patch.object(market_cli, "request_finmind_futures_tick", side_effect=AssertionError("must not fetch")), self.assertRaises(market_cli.CliError) as raised:
            market_cli.command_data_sync(self.args())
        self.assertEqual(raised.exception.error_code, "snapshot_index_invalid")
        self.assertEqual(sorted(path.name for path in root.iterdir()), ["latest-index.json"])


def complete_night_ticks(session_date: date, contract: str, *, base: float = 20000.0, skip_minutes: set[int] = frozenset(), futures_id: str = "TX") -> list[dict]:
    rows = []
    opening = datetime.combine(session_date, time(15, 0))
    for index in range(840):
        if index in skip_minutes:
            continue
        minute = opening + timedelta(minutes=index)
        for second, offset, volume in ((0.5, 0, 2), (30.0, 1, 1), (59.9, -1, 1)):
            stamp = minute + timedelta(seconds=second)
            rows.append({"date": stamp.strftime("%Y-%m-%d %H:%M:%S.%f"), "futures_id": futures_id, "contract_date": contract, "price": base + index + offset, "volume": volume})
    return rows


def night_daily_row(daily_date: str, contract: str, *, base: float = 20000.0) -> dict:
    return {"date": daily_date, "futures_id": "TMF", "contract_date": contract, "trading_session": "after_market", "open": base, "max": base + 840, "min": base - 1, "close": base + 838, "volume": 1680}


class NightAggregationTest(unittest.TestCase):
    def test_complete_night_builds_840_bars_across_midnight(self) -> None:
        night = date(2026, 1, 5)
        rows = complete_night_ticks(night, "202601")
        rows.append(tick(night + timedelta(days=1), 5, 0, 0.0, "202601", 20900.0, 4))  # 05:00:00 closing match joins 05:00
        rows.append(tick(night + timedelta(days=1), 5, 0, 1.0, "202601", 1.0, 1))  # after the close, ignored
        rows.append(tick(night, 14, 59, 59.0, "202601", 1.0, 1))  # before the open, ignored
        rows.append(tick(night, 13, 0, 0.0, "202601", 1.0, 1))  # day session, ignored
        rows.append(tick(night, 16, 0, 1.0, "202602", 20100.0, 2))  # next month, sparse
        aggregate = market_cli.aggregate_tick_night_session_bars(rows, futures_id="TX", session_date=night)
        self.assertTrue(aggregate["complete"])
        self.assertEqual((aggregate["near_contract"], aggregate["next_contract"]), ("202601", "202602"))
        bars = aggregate["near_bars"]
        self.assertEqual(len(bars), 840)
        self.assertEqual(bars[0]["timestamp"], datetime.combine(night, time(15, 1), tzinfo=market_cli.TAIPEI).isoformat())
        self.assertEqual(bars[540]["timestamp"], datetime.combine(night + timedelta(days=1), time(0, 1), tzinfo=market_cli.TAIPEI).isoformat())
        self.assertEqual(bars[-1]["timestamp"], datetime.combine(night + timedelta(days=1), time(5, 0), tzinfo=market_cli.TAIPEI).isoformat())
        self.assertEqual((bars[-1]["close"], bars[-1]["volume"], bars[-1]["tick_count"]), (20900.0, 4, 4))
        self.assertEqual((bars[0]["open"], bars[0]["high"], bars[0]["low"], bars[0]["volume"]), (20000.0, 20001.0, 19999.0, 2))
        self.assertEqual(len(aggregate["next_bars"]), 1)

    def test_expiry_day_night_uses_the_next_month(self) -> None:
        expiry = market_cli.third_wednesday(2026, 1)
        rows = complete_night_ticks(expiry, "202602") + complete_night_ticks(expiry, "202603", base=21000.0)
        aggregate = market_cli.aggregate_tick_night_session_bars(rows, futures_id="TX", session_date=expiry)
        self.assertEqual((aggregate["near_contract"], aggregate["next_contract"]), ("202602", "202603"))
        eve = expiry - timedelta(days=1)
        aggregate = market_cli.aggregate_tick_night_session_bars(complete_night_ticks(eve, "202601") + complete_night_ticks(eve, "202602"), futures_id="TX", session_date=eve)
        self.assertEqual(aggregate["near_contract"], "202601")

    def test_quiet_minutes_up_to_the_limit_are_filled_with_the_previous_close(self) -> None:
        night = date(2026, 1, 5)
        skipped = set(range(700, 700 + market_cli.NIGHT_MAX_FILLED_MINUTES - 1)) | {839}
        aggregate = market_cli.aggregate_tick_night_session_bars(complete_night_ticks(night, "202601", skip_minutes=skipped), futures_id="TX", session_date=night)
        self.assertTrue(aggregate["complete"])
        bars = aggregate["near_bars"]
        self.assertEqual(len(bars), 840)
        self.assertEqual(aggregate["filled_minutes"][0], "02:41")
        self.assertEqual(aggregate["filled_minutes"][-1], "05:00")
        self.assertEqual(len(aggregate["filled_minutes"]), market_cli.NIGHT_MAX_FILLED_MINUTES)
        previous_close = bars[699]["close"]
        self.assertEqual((bars[700]["open"], bars[700]["high"], bars[700]["low"], bars[700]["close"], bars[700]["volume"], bars[700]["tick_count"]), (previous_close,) * 4 + (0, 0))
        self.assertTrue(bars[700]["filled_from_previous_close"])
        self.assertNotIn("filled_from_previous_close", bars[699])
        self.assertEqual(bars[-1]["close"], bars[-2]["close"])

    def test_more_missing_minutes_or_a_missing_first_bar_exclude_the_night(self) -> None:
        night = date(2026, 1, 5)
        for skipped, observed in ((set(range(100, 100 + market_cli.NIGHT_MAX_FILLED_MINUTES + 1)), 840 - market_cli.NIGHT_MAX_FILLED_MINUTES - 1), ({0}, 839)):
            aggregate = market_cli.aggregate_tick_night_session_bars(complete_night_ticks(night, "202601", skip_minutes=skipped), futures_id="TX", session_date=night)
            self.assertFalse(aggregate["complete"])
            self.assertEqual((aggregate["exclusion_reason"], len(aggregate["near_bars"]), aggregate["filled_minutes"]), ("incomplete_session", observed, []))


class NightSyncTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.original_root = market_cli.DATA_ROOT
        market_cli.DATA_ROOT = Path(self.temp.name)
        self.addCleanup(setattr, market_cli, "DATA_ROOT", self.original_root)
        self.days = [date(2026, 1, 5), date(2026, 1, 6), date(2026, 1, 7), date(2026, 1, 8)]
        patcher = patch.object(market_cli, "taiwan_research_request_dates", side_effect=lambda start, end: [day for day in self.days if start <= day <= end])
        patcher.start(); self.addCleanup(patcher.stop)
        sleep = patch.object(market_cli.time_module, "sleep", return_value=None)
        sleep.start(); self.addCleanup(sleep.stop)
        # FinMind dates after_market daily rows by the following trading date; 01-07 disagrees with the ticks.
        daily = [night_daily_row("2026-01-06", "202601"), {**night_daily_row("2026-01-08", "202601"), "close": 1.0}]
        loader = patch.object(market_cli, "load_rows", return_value=(daily, [{"type": "manifest", "path": "daily", "sha256": "x"}]))
        loader.start(); self.addCleanup(loader.stop)

    def args(self, **overrides) -> SimpleNamespace:
        values = {"context": None, "source": "finmind", "dataset": "futures-kbars-from-tick", "product": "TMF", "start": "2026-01-05", "end": "2026-01-07", "session": "night", "dry_run": False}
        values.update(overrides)
        return SimpleNamespace(**values)

    def provider(self, nights: dict[date, list[date]]):
        calls: list[date] = []

        def fake_request(token, futures_id, day):
            calls.append(day)
            rows = [row for night, request_dates in nights.items() if day in request_dates for row in complete_night_ticks(night, "202601", futures_id="TMF")]
            if not rows:
                raise market_cli.CliError(4, "empty_dataset", "none")
            return rows

        return calls, fake_request

    def test_night_sync_assigns_ticks_by_time_validates_and_writes_night_snapshot(self) -> None:
        # Night ticks arrive under the next trading date's request; 01-06 has no night session.
        calls, fake_request = self.provider({date(2026, 1, 5): [date(2026, 1, 6)], date(2026, 1, 7): [date(2026, 1, 8)]})
        with patch.dict(os.environ, {"FINMIND_TOKEN": "t"}), patch.object(market_cli, "request_finmind_futures_tick", side_effect=fake_request):
            envelope, code = market_cli.command_data_sync(self.args())
        self.assertEqual(code, 0)
        self.assertEqual(calls, [date(2026, 1, day) for day in (5, 6, 7, 8)])
        data = envelope["data"]
        self.assertEqual((data["session"], data["data_start"], data["data_end"], data["trading_date_count"]), ("night", "2026-01-05", "2026-01-05", 1))
        self.assertEqual(data["tick_request_dates"], {"2026-01-05": ["2026-01-06"]})
        self.assertEqual(data["daily_dates"], {"2026-01-05": "2026-01-06"})
        self.assertEqual(data["volume_mismatch_dates"], [])
        self.assertEqual(data["volume_checks"], {"2026-01-05": {"daily_volume": 1680.0, "bars_volume": 1680}})
        self.assertEqual(data["excluded_signal_dates"]["2026-01-06"]["reason"], "no_session")
        self.assertEqual(data["excluded_signal_dates"]["2026-01-07"]["reason"], "daily_mismatch")
        root = Path(self.temp.name) / "finmind" / "FuturesKbars1mFromTick" / "night" / "TMF"
        index = json.loads((root / "latest-index.json").read_text(encoding="utf-8"))
        self.assertEqual((index["session"], index["date_kind"]), ("night", "session_open_calendar_date"))
        manifest = json.loads(Path(data["manifest"]).read_text(encoding="utf-8"))
        self.assertEqual((manifest["session"], manifest["requested_physical_end"], manifest["derivation"]), ("night", "2026-01-08", market_cli.FINMIND_TICK_NIGHT_DERIVATION))
        self.assertFalse(manifest["qualification_eligible"])
        coverage = manifest["contract_coverage"]["TMFR1"]
        self.assertTrue(coverage["requires_complete_session"])
        self.assertEqual(coverage["dates"]["2026-01-05"]["observed_bar_count"], 840)
        rows = [json.loads(line) for line in Path(data["artifact"]).read_text(encoding="utf-8").splitlines()]
        self.assertEqual(({row["session"] for row in rows}, len(rows)), ({"night"}, 840))
        status, _ = market_cli.command_data_status(SimpleNamespace(context=None, product="TMF", dataset="futures-kbars-from-tick", session="night"))
        self.assertEqual((status["data"]["sessions"], status["data"]["complete_day_count"]), (["night"], 1))
        # The day-session dataset is untouched.
        self.assertFalse((Path(self.temp.name) / "finmind" / "FuturesKbars1mFromTick" / "TMF").exists())

    def test_filled_night_is_written_and_disclosed(self) -> None:
        night = date(2026, 1, 5)
        ticks = complete_night_ticks(night, "202601", skip_minutes={300, 301}, futures_id="TMF")

        def fake_request(token, futures_id, day):
            if day != date(2026, 1, 6):
                raise market_cli.CliError(4, "empty_dataset", "none")
            return ticks

        with patch.dict(os.environ, {"FINMIND_TOKEN": "t"}), patch.object(market_cli, "request_finmind_futures_tick", side_effect=fake_request):
            envelope, _ = market_cli.command_data_sync(self.args(end="2026-01-05"))
        data = envelope["data"]
        self.assertEqual(data["filled_minutes"], {"2026-01-05": ["20:01", "20:02"]})
        self.assertEqual(data["volume_checks"]["2026-01-05"], {"daily_volume": 1680.0, "bars_volume": 1676})
        coverage = json.loads(Path(data["manifest"]).read_text(encoding="utf-8"))["contract_coverage"]["TMFR1"]["dates"]["2026-01-05"]
        self.assertEqual((coverage["status"], coverage["observed_bar_count"], coverage["missing_bar_count"], coverage["filled_bar_count"]), ("complete", 840, 0, 2))
        rows = [json.loads(line) for line in Path(data["artifact"]).read_text(encoding="utf-8").splitlines()]
        self.assertEqual(sum(1 for row in rows if row.get("filled_from_previous_close")), 2)

    def test_night_split_or_repeated_across_requests_is_merged_once(self) -> None:
        night = date(2026, 1, 5)
        ticks = complete_night_ticks(night, "202601", futures_id="TMF")
        before_midnight = [row for row in ticks if row["date"] < "2026-01-06"]
        after_midnight = [row for row in ticks if row["date"] >= "2026-01-06"]
        for responses in ({date(2026, 1, 5): before_midnight, date(2026, 1, 6): after_midnight}, {date(2026, 1, 5): ticks, date(2026, 1, 6): ticks}):
            def fake_request(token, futures_id, day, responses=responses):
                if not responses.get(day):
                    raise market_cli.CliError(4, "empty_dataset", "none")
                return responses[day]
            with patch.dict(os.environ, {"FINMIND_TOKEN": "t"}), patch.object(market_cli, "request_finmind_futures_tick", side_effect=fake_request):
                envelope, _ = market_cli.command_data_sync(self.args(end="2026-01-05"))
            self.assertEqual(envelope["data"]["tick_request_dates"], {"2026-01-05": ["2026-01-05", "2026-01-06"]})
            self.assertEqual(envelope["data"]["daily_dates"], {"2026-01-05": "2026-01-06"})
            manifest = json.loads(Path(envelope["data"]["manifest"]).read_text(encoding="utf-8"))
            self.assertEqual(manifest["contract_coverage"]["TMFR1"]["dates"]["2026-01-05"]["tick_count"], 2520)

    def test_conflicting_overlap_between_requests_is_rejected_without_writing(self) -> None:
        night = date(2026, 1, 5)
        ticks = complete_night_ticks(night, "202601", futures_id="TMF")
        altered = [dict(row, price=row["price"] + 1) if index == 100 else row for index, row in enumerate(ticks)]
        responses = {date(2026, 1, 5): ticks, date(2026, 1, 6): altered}

        def fake_request(token, futures_id, day):
            if day not in responses:
                raise market_cli.CliError(4, "empty_dataset", "none")
            return responses[day]

        with patch.dict(os.environ, {"FINMIND_TOKEN": "t"}), patch.object(market_cli, "request_finmind_futures_tick", side_effect=fake_request), self.assertRaises(market_cli.CliError) as raised:
            market_cli.command_data_sync(self.args(end="2026-01-05"))
        self.assertEqual(raised.exception.error_code, "night_tick_source_ambiguous")
        self.assertEqual(list(Path(self.temp.name).rglob("*.jsonl")), [])

    def test_night_dry_run_lists_sessions_and_request_dates(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            envelope, code = market_cli.command_data_sync(self.args(dry_run=True, start="2026-01-05", end="2026-01-05"))
        self.assertEqual(code, 0)
        self.assertEqual((envelope["data"]["session_dates"], envelope["data"]["request_dates"]), (["2026-01-05"], ["2026-01-05", "2026-01-06"]))
        self.assertEqual(list(Path(self.temp.name).rglob("*")), [])


if __name__ == "__main__":
    unittest.main()
