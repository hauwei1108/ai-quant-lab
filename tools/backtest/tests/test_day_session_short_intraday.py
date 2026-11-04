"""Golden tests of the day-session conditional shorts (research batch 8 D1/D2)."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from tools.backtest.lib import day_session_short_intraday as engine

ROOT = Path(__file__).resolve().parents[3]
TAIPEI = timezone(timedelta(hours=8))


def d1(**overrides):
    values = {
        "rule": "opening_weakness_short",
        "direction": "short",
        "ma_sessions": 3,
        "observation_minutes": 15,
        "exit_time": "13:40",
        "settlement_exit_time": "13:25",
        "protective_stop_points": 380,
    }
    values.update(overrides)
    return values


def d2(**overrides):
    values = {
        "rule": "late_drop_short",
        "direction": "short",
        "signal_time": "13:15",
        "drop_fraction": 0.01,
        "exit_time": "13:40",
        "protective_stop_points": 380,
        "exclude_opening_weakness": {"ma_sessions": 3, "observation_minutes": 15, "protective_stop_points": 380},
    }
    values.update(overrides)
    return values


def config(start="2026-07-01", end="2026-07-31", cost=6, point_value=200):
    return {"evaluation_start_date": start, "evaluation_end_date": end, "cost_points_per_side": cost, "point_value_twd": point_value}


def session(day: date, *, price=20000.0, contract="202608", moves=None):
    """300 flat bars stamped 08:46..13:45; ``moves`` maps HH:MM to bar overrides."""
    start = datetime(day.year, day.month, day.day, 8, 46, tzinfo=TAIPEI)
    bars = []
    for minute in range(300):
        stamp = start + timedelta(minutes=minute)
        bar = {"timestamp": stamp.isoformat(), "open": price, "high": price + 5, "low": price - 5, "close": price, "volume": 1, "contract_date": contract}
        bar.update((moves or {}).get(stamp.strftime("%H:%M"), {}))
        bars.append(bar)
    return {"date": day.isoformat(), "contract": "TXFR1", "bars": bars}


def level(price: float, start: str, end: str = "13:45"):
    """Bars from ``start`` to ``end`` trade flat at ``price``."""
    moves = {}
    clock = datetime(2026, 1, 1, int(start[:2]), int(start[3:]))
    last = datetime(2026, 1, 1, int(end[:2]), int(end[3:]))
    while clock <= last:
        moves[clock.strftime("%H:%M")] = {"open": price, "high": price + 5, "low": price - 5, "close": price}
        clock += timedelta(minutes=1)
    return moves


# July 2026: third Wednesday is 07-15.
DAYS = [date(2026, 7, 6), date(2026, 7, 7), date(2026, 7, 8), date(2026, 7, 9), date(2026, 7, 10), date(2026, 7, 13), date(2026, 7, 14), date(2026, 7, 15)]


def daily(closes, contract="202608"):
    return [{"date": day.isoformat(), "contract": contract, "close": close} for day, close in zip(DAYS, closes)]


WEAK_OPEN = {**level(19950.0, "09:00")}  # opens 20000 at 08:46, 09:00 close below it, rest flat at 19950


class OpeningWeaknessTests(unittest.TestCase):
    def run_engine(self, sessions, closes, *, execution=None, cfg=None, **overrides):
        return engine.evaluate(signal_days=sessions, execution_days=execution, daily_series=daily(closes), config=cfg or config(), hypothesis={"engine_id": engine.ENGINE_ID, "parameters": d1(**overrides)})

    def test_weak_open_below_ma_shorts_at_0901_and_exits_at_1340(self):
        # Prior closes 20300, 20200, 20100 -> MA 20200, prior close 20100 < MA.
        sessions = [session(DAYS[3], moves=WEAK_OPEN)]
        result = self.run_engine(sessions, [20300, 20200, 20100, 19950])
        trade = result["round_trip_log"][0]
        self.assertEqual(trade["entry_timestamp"], "2026-07-09T09:01:00+08:00")
        self.assertEqual(trade["exit_timestamp"], "2026-07-09T13:40:00+08:00")
        self.assertEqual(trade["exit_reason"], "fixed_time_close")
        self.assertEqual((trade["session_open"], trade["observation_close"]), (20000.0, 19950.0))
        self.assertAlmostEqual(trade["prior_close_ma"], 20200.0)
        self.assertEqual(trade["net_pnl_points"], -12.0)
        self.assertEqual(result["integrity"]["overnight_exposure"], False)

    def test_prior_close_above_ma_or_strong_open_stays_cash(self):
        result = self.run_engine([session(DAYS[3], moves=WEAK_OPEN)], [20100, 20200, 20300, 19950])
        self.assertEqual(result["period_log"][0]["reason"], "prior_close_not_below_ma")
        result = self.run_engine([session(DAYS[3], moves=level(20050.0, "09:00"))], [20300, 20200, 20100, 20050])
        self.assertEqual(result["period_log"][0]["reason"], "opening_not_weak")
        # 09:00 close equal to the open is not weak.
        result = self.run_engine([session(DAYS[3])], [20300, 20200, 20100, 20000])
        self.assertEqual(result["period_log"][0]["reason"], "opening_not_weak")
        self.assertEqual(result["metrics"]["round_trips"], 0)

    def test_history_insufficient(self):
        result = self.run_engine([session(DAYS[1], moves=WEAK_OPEN)], [20300, 20200, 20100, 19950])
        self.assertEqual(result["period_log"][0]["reason"], "lookback_history_insufficient")

    def test_settlement_day_exits_at_1325(self):
        closes = [20800, 20700, 20600, 20500, 20400, 20300, 20200, 20000]
        result = self.run_engine([session(DAYS[7], moves=WEAK_OPEN)], closes)
        trade = result["round_trip_log"][0]
        self.assertTrue(trade["settlement_day"])
        self.assertEqual(trade["exit_timestamp"], "2026-07-15T13:25:00+08:00")

    def test_stop_fills_at_stop_price_or_gapped_open(self):
        moves = {**WEAK_OPEN, "10:00": {"open": 19950.0, "high": 20400.0, "low": 19945.0, "close": 19950.0}}
        trade = self.run_engine([session(DAYS[3], moves=moves)], [20300, 20200, 20100, 19950])["round_trip_log"][0]
        self.assertEqual((trade["exit_reason"], trade["exit_price"], trade["exit_timestamp"]), ("stop_loss", 20330.0, "2026-07-09T10:00:00+08:00"))
        moves = {**WEAK_OPEN, "10:00": {"open": 20500.0, "high": 20505.0, "low": 20495.0, "close": 20500.0}}
        trade = self.run_engine([session(DAYS[3], moves=moves)], [20300, 20200, 20100, 19950])["round_trip_log"][0]
        self.assertEqual((trade["exit_reason"], trade["exit_price"]), ("stop_loss", 20500.0))
        self.assertEqual(trade["gross_pnl_points"], -550.0)

    def test_entry_bar_touching_stop_fills_at_stop(self):
        moves = {**WEAK_OPEN, "09:01": {"open": 19950.0, "high": 20400.0, "low": 19945.0, "close": 19950.0}}
        trade = self.run_engine([session(DAYS[3], moves=moves)], [20300, 20200, 20100, 19950])["round_trip_log"][0]
        self.assertEqual((trade["exit_price"], trade["exit_timestamp"]), (20330.0, "2026-07-09T09:01:00+08:00"))

    def test_execution_bars_price_the_trade_and_contract_must_match(self):
        execution = [session(DAYS[3], price=21000.0)]
        trade = self.run_engine([session(DAYS[3], moves=WEAK_OPEN)], [20300, 20200, 20100, 19950], execution=execution, cfg=config(point_value=10))["round_trip_log"][0]
        self.assertEqual((trade["entry_price"], trade["exit_price"], trade["net_pnl_twd"]), (21000.0, 21000.0, -120.0))
        execution = [session(DAYS[3], contract="202609")]
        result = self.run_engine([session(DAYS[3], moves=WEAK_OPEN)], [20300, 20200, 20100, 19950], execution=execution)
        self.assertEqual(result["metrics"]["events_skipped"], {"execution_contract_mismatch": 1})

    def test_rejects_foreign_parameters_and_regime(self):
        with self.assertRaises(engine.DaySessionShortError):
            self.run_engine([session(DAYS[3])], [1, 2, 3, 4], direction="long")
        with self.assertRaises(engine.DaySessionShortError):
            self.run_engine([session(DAYS[3])], [1, 2, 3, 4], settlement_exit_time="13:35")
        with self.assertRaises(engine.DaySessionShortError) as caught:
            engine.evaluate(signal_days=[session(DAYS[3])], execution_days=None, daily_series=daily([1, 2, 3, 4]), config=config(), hypothesis={"engine_id": engine.ENGINE_ID, "parameters": d1(), "regime_spec": {"id": "x"}})
        self.assertEqual(caught.exception.code, "day_short_regime_forbidden")


class LateDropTests(unittest.TestCase):
    def run_engine(self, sessions, closes, *, cfg=None, **overrides):
        return engine.evaluate(signal_days=sessions, execution_days=None, daily_series=daily(closes), config=cfg or config(), hypothesis={"engine_id": engine.ENGINE_ID, "parameters": d2(**overrides)})

    def test_drop_of_one_percent_at_1315_shorts_at_1316_and_exits_at_1340(self):
        # Prior close 20000 -> threshold 19800; 13:15 close 19800 (equal counts).
        sessions = [session(DAYS[3], moves=level(19800.0, "13:15"))]
        result = self.run_engine(sessions, [20000, 20000, 20000, 19800])
        trade = result["round_trip_log"][0]
        self.assertEqual(trade["entry_timestamp"], "2026-07-09T13:16:00+08:00")
        self.assertEqual(trade["exit_timestamp"], "2026-07-09T13:40:00+08:00")
        self.assertAlmostEqual(trade["drop_threshold"], 19800.0)

    def test_smaller_drop_and_settlement_day_stay_cash(self):
        result = self.run_engine([session(DAYS[3], moves=level(19801.0, "13:15"))], [20000, 20000, 20000, 19801])
        self.assertEqual(result["period_log"][0]["reason"], "drop_not_reached")
        closes = [20000] * 7 + [19700]
        result = self.run_engine([session(DAYS[7], moves=level(19700.0, "13:15"))], closes)
        self.assertEqual(result["period_log"][0]["reason"], "settlement_day")
        self.assertEqual(result["metrics"]["round_trips"], 0)

    def test_skips_when_opening_weakness_still_holds_a_short(self):
        # D1 holds: prior closes 20300/20200/20100 (MA 20200), weak open, no stop before 13:15.
        moves = {**level(19950.0, "09:00"), **level(19800.0, "13:15")}
        result = self.run_engine([session(DAYS[3], moves=moves)], [20300, 20200, 20100, 19800])
        self.assertEqual(result["period_log"][0]["reason"], "opening_weakness_position_open")
        self.assertEqual(result["metrics"]["opening_weakness_exclusion_days"], 1)
        # D1 stopped out at 11:00 (high reaches its 20330 stop) -> D2 may trade.
        moves["11:00"] = {"open": 19950.0, "high": 20400.0, "low": 19945.0, "close": 19950.0}
        result = self.run_engine([session(DAYS[3], moves=moves)], [20300, 20200, 20100, 19800])
        self.assertEqual(result["metrics"]["round_trips"], 1)

    def test_prior_close_from_another_contract_is_skipped(self):
        rows = daily([20000, 20000, 20000, 19800])
        rows[2]["contract"] = "202607"
        result = engine.evaluate(signal_days=[session(DAYS[3], moves=level(19800.0, "13:15"))], execution_days=None, daily_series=rows, config=config(), hypothesis={"engine_id": engine.ENGINE_ID, "parameters": d2()})
        self.assertEqual(result["metrics"]["events_skipped"], {"prior_close_contract_mismatch": 1})

    def test_settlement_calendar_moves_to_next_trading_day(self):
        calendar = ["2026-07-14", "2026-07-16", "2026-07-17"]
        self.assertEqual(engine.monthly_settlement_days(calendar), {"2026-07-16"})


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def window(day: date, moves=None, contract="202608"):
    return [bar for bar in session(day, moves=moves, contract=contract)["bars"] if bar["timestamp"][11:16] <= "09:00"]


class ProspectiveSignalTests(unittest.TestCase):
    """The Paper Signal Runtime's D1 answer must equal the study's decision."""

    def test_weak_open_below_the_average_is_short(self):
        result = engine.opening_weakness_signal(
            daily_series=daily([20300.0, 20200.0, 20100.0]), opening_bars=window(DAYS[3], WEAK_OPEN), parameters=d1(), as_of=DAYS[3], previous_trading_date=DAYS[2]
        )
        self.assertEqual(result["raw_signal"], "short")
        self.assertEqual(result["decision_reason"], "signal_short")
        self.assertEqual(result["prior_close"], 20100.0)
        self.assertEqual(result["session_open"], 20000.0)
        self.assertEqual(result["observation_close"], 19950.0)

    def test_prior_close_above_the_average_is_flat(self):
        result = engine.opening_weakness_signal(
            daily_series=daily([20000.0, 20100.0, 20200.0]), opening_bars=window(DAYS[3], WEAK_OPEN), parameters=d1(), as_of=DAYS[3], previous_trading_date=DAYS[2]
        )
        self.assertEqual((result["raw_signal"], result["decision_reason"]), ("flat", "prior_close_not_below_ma"))

    def test_strong_open_is_flat(self):
        result = engine.opening_weakness_signal(
            daily_series=daily([20300.0, 20200.0, 20100.0]), opening_bars=window(DAYS[3]), parameters=d1(), as_of=DAYS[3], previous_trading_date=DAYS[2]
        )
        self.assertEqual((result["raw_signal"], result["decision_reason"]), ("flat", "opening_not_weak"))

    def test_a_missing_previous_session_is_named_and_flat(self):
        result = engine.opening_weakness_signal(
            daily_series=daily([20300.0, 20200.0]), opening_bars=window(DAYS[3], WEAK_OPEN), parameters=d1(), as_of=DAYS[3], previous_trading_date=DAYS[2]
        )
        self.assertEqual((result["raw_signal"], result["decision_reason"]), ("flat", "previous_completed_session_missing"))

    def test_a_missing_0900_bar_is_named_and_flat(self):
        bars = [bar for bar in window(DAYS[3], WEAK_OPEN) if bar["timestamp"][11:16] != "09:00"]
        result = engine.opening_weakness_signal(
            daily_series=daily([20300.0, 20200.0, 20100.0]), opening_bars=bars, parameters=d1(), as_of=DAYS[3], previous_trading_date=DAYS[2]
        )
        self.assertEqual((result["raw_signal"], result["decision_reason"]), ("flat", "signal_bar_missing"))

    def test_rows_on_or_after_as_of_are_never_read(self):
        series = daily([20300.0, 20200.0, 20100.0, 1.0, 1.0])
        result = engine.opening_weakness_signal(
            daily_series=series, opening_bars=window(DAYS[3], WEAK_OPEN), parameters=d1(), as_of=DAYS[3], previous_trading_date=DAYS[2]
        )
        self.assertEqual(result["raw_signal"], "short")

    def test_only_the_opening_rule_has_a_prospective_signal(self):
        with self.assertRaises(engine.DaySessionShortError):
            engine.opening_weakness_signal(daily_series=daily([1.0]), opening_bars=[], parameters=d2(), as_of=DAYS[3], previous_trading_date=DAYS[2])

    def test_every_study_short_day_is_a_prospective_short(self):
        days = DAYS[:6]
        closes = [20300.0, 20200.0, 20100.0, 20050.0, 20000.0, 19900.0]
        signal_days = [session(day, moves=WEAK_OPEN if index % 2 else None) for index, day in enumerate(days)]
        study = engine.evaluate(signal_days=signal_days, execution_days=None, daily_series=daily(closes), config=config(), hypothesis={"engine_id": engine.ENGINE_ID, "parameters": d1()})
        studied = {item["date"] for item in study["period_log"] if item["reason"] == "entry"}
        prospective = set()
        for index in range(1, len(days)):
            answer = engine.opening_weakness_signal(
                daily_series=daily(closes), opening_bars=window(days[index], WEAK_OPEN if index % 2 else None), parameters=d1(), as_of=days[index], previous_trading_date=days[index - 1]
            )
            if answer["raw_signal"] == "short":
                prospective.add(days[index].isoformat())
        self.assertTrue(studied)
        self.assertEqual(prospective, studied)


class OpeningWindowEvidenceTests(unittest.TestCase):
    def envelope(self, day=date(2026, 11, 5), **data):
        import hashlib, json
        bars = [{key: value for key, value in bar.items() if key != "contract_date"} for bar in window(day)]
        body = {
            "source": "sinopac_shioaji", "source_environment": "production_market_data", "product": "TX", "contract": "TXF202611",
            "delivery_month": "202611", "canonical_contract": "TXF202611", "date": day.isoformat(), "session": "day", "through": "09:00",
            "completed": True, "read_only": True, "account_queries": False, "subscribe_trade": False, "order_effect": "none",
            "bar_label": "minute_end", "bar_count": len(bars), "bars": bars,
            "bars_sha256": hashlib.sha256(json.dumps(bars, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()).hexdigest(),
        }
        body.update(data)
        return {"tool": "market", "command": "opening-window", "status": "ok", "data": body}

    def check(self, envelope, *, as_of=date(2026, 11, 5), name="tx-opening-window-2026-11-05.json"):
        import json, tempfile
        backtest = load("backtest_d1_opening_window", ROOT / "tools" / "backtest" / "bin" / "backtest.py")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / name
            path.write_text(json.dumps(envelope), encoding="utf-8")
            with patch.object(backtest, "OPENING_WINDOW_ROOT", root):
                return backtest.load_opening_window_evidence(str(path), as_of=as_of, through="09:00")

    def test_accepts_the_same_day_window_through_0900(self):
        envelope, _, digest = self.check(self.envelope())
        self.assertEqual(envelope["data"]["bar_count"], 15)
        self.assertRegex(digest, "^[0-9a-f]{64}$")

    def test_refuses_another_day_product_window_or_altered_bars(self):
        altered = self.envelope()
        altered["data"]["bars"][3]["close"] += 1
        for envelope, as_of in (
            (self.envelope(), date(2026, 11, 6)),
            (self.envelope(product="TMF"), date(2026, 11, 5)),
            (self.envelope(through="09:01"), date(2026, 11, 5)),
            (self.envelope(read_only=False), date(2026, 11, 5)),
            (altered, date(2026, 11, 5)),
        ):
            with self.subTest(envelope=envelope["data"].get("product"), as_of=as_of):
                with self.assertRaises(Exception) as raised:
                    self.check(envelope, as_of=as_of)
                self.assertEqual(raised.exception.error_code, "opening_window_invalid")


class SignalInputTests(unittest.TestCase):
    def test_tmf_reads_tx_daily_from_history_start_and_minutes_from_start(self):
        backtest = load("backtest_day_session_short_inputs", ROOT / "tools" / "backtest" / "bin" / "backtest.py")
        calls = []

        def fake_minutes(product, start, end, *, session="day", source="shioaji", sealed_end=None):
            calls.append((product, start, end, session, source))
            return [{"date": start.isoformat(), "bars": []}], [{"type": product}]

        with (
            patch.object(backtest, "load_minute_market", side_effect=fake_minutes),
            patch.object(backtest, "load_market", return_value=([], [{"type": "daily"}])) as daily_loader,
        ):
            inputs, evidence = backtest.day_session_short_signal_inputs(
                product="TMF", config={"signal_history_start_date": "2024-06-01"}, start=date(2024, 7, 29), end=date(2024, 8, 2), bounded=False, minute_source="finmind-tick"
            )
        self.assertEqual(daily_loader.call_args.args, ("TX", date(2024, 6, 1), date(2024, 8, 2)))
        self.assertEqual(calls, [("TX", date(2024, 7, 29), date(2024, 8, 2), "day", "finmind-tick"), ("TMF", date(2024, 7, 29), date(2024, 8, 2), "day", "finmind-tick")])
        self.assertEqual(inputs["daily_series"], [])
        self.assertEqual([item["type"] for item in evidence], ["daily", "TX", "TMF"])
        self.assertIn(engine.ENGINE_ID, backtest.RESEARCH_ONLY_ENGINES)


if __name__ == "__main__":
    unittest.main()
