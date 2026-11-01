"""Golden tests of the night-session continuation after the US cash open."""
from __future__ import annotations

from datetime import date, datetime, timedelta
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from tools.backtest.lib import night_us_open_intraday as engine

ROOT = Path(__file__).resolve().parents[3]


def parameters(**overrides):
    values = {
        "us_open_clock": "new_york_0930",
        "observation_minutes": 60,
        "lookback_nights": 3,
        "magnitude_percentile": 0.70,
        "directions": ["long", "short"],
        "exit": "night_session_close",
        "protective_stop_points": 380,
    }
    values.update(overrides)
    return values


def hypothesis(values=None):
    return {"engine_id": engine.ENGINE_ID, "parameters": values or parameters()}


def config(start="2026-01-01", end="2026-12-31", cost=6, point_value=200):
    return {"evaluation_start_date": start, "evaluation_end_date": end, "cost_points_per_side": cost, "point_value_twd": point_value}


def night(day: date, *, price=20000.0, contract="202607", moves=None):
    """840 flat bars stamped 15:01..05:00; ``moves`` maps HH:MM (Taipei) to bar overrides."""
    start = datetime(day.year, day.month, day.day, 15, 1, tzinfo=engine.TAIPEI)
    bars = []
    for minute in range(840):
        stamp = start + timedelta(minutes=minute)
        bar = {"timestamp": stamp.isoformat(), "open": price, "high": price + 5, "low": price - 5, "close": price, "volume": 1, "contract_date": contract}
        bar.update((moves or {}).get(stamp.strftime("%H:%M"), {}))
        bars.append(bar)
    return {"date": day.isoformat(), "contract": "TXFR1", "bars": bars}


def jump(after: float):
    """Observation bar closes at ``after``; following bars trade around it."""
    return {"close": after, "high": max(after, 20005.0), "low": min(after, 19995.0)}


SUMMER = [date(2026, 7, 6), date(2026, 7, 7), date(2026, 7, 8), date(2026, 7, 9), date(2026, 7, 10)]


def summer_nights(last_move=20100.0, extra=None):
    nights = [night(day, moves={"22:30": jump(20000.0 + 10 * (k + 1))}) for k, day in enumerate(SUMMER[:3])]
    moves = {"22:30": jump(last_move)}
    after = {"open": last_move, "high": last_move + 5, "low": last_move - 5, "close": last_move}
    stamp = datetime(2026, 7, 9, 22, 31)
    while stamp <= datetime(2026, 7, 10, 5, 0):
        moves[stamp.strftime("%H:%M")] = dict(after)
        stamp += timedelta(minutes=1)
    moves.update(extra or {})
    nights.append(night(SUMMER[3], moves=moves))
    return nights


class ClockTests(unittest.TestCase):
    def test_us_open_follows_the_us_daylight_saving_rule(self):
        self.assertEqual(engine.us_open_taipei(date(2026, 7, 6)).strftime("%H:%M"), "21:30")
        self.assertEqual(engine.us_open_taipei(date(2026, 1, 5)).strftime("%H:%M"), "22:30")
        # 2026: DST from Sunday 03-08 to Sunday 11-01.
        self.assertEqual(engine.us_open_taipei(date(2026, 3, 6)).strftime("%H:%M"), "22:30")
        self.assertEqual(engine.us_open_taipei(date(2026, 3, 9)).strftime("%H:%M"), "21:30")
        self.assertEqual(engine.us_open_taipei(date(2026, 10, 30)).strftime("%H:%M"), "21:30")
        self.assertEqual(engine.us_open_taipei(date(2026, 11, 2)).strftime("%H:%M"), "22:30")


class NightUsOpenTests(unittest.TestCase):
    def run_engine(self, nights, *, us_days=None, execution=None, cfg=None, **overrides):
        return engine.evaluate(
            signal_nights=nights,
            execution_nights=execution,
            us_trading_dates=[day.isoformat() for day in (us_days or SUMMER)],
            config=cfg or config(),
            hypothesis=hypothesis(parameters(**overrides)),
        )

    def reasons(self, result):
        return {period["date"]: period["reason"] for period in result["period_log"]}

    def test_large_move_is_followed_from_the_next_bar_open_to_the_session_close(self):
        result = self.run_engine(summer_nights())
        self.assertEqual(result["metrics"]["round_trips"], 1)
        trade = result["round_trip_log"][0]
        self.assertEqual(trade["direction"], "long")
        self.assertEqual(trade["us_open_taipei"], "2026-07-09T21:30:00+08:00")
        self.assertEqual(trade["entry_timestamp"], "2026-07-09T22:31:00+08:00")
        self.assertEqual(trade["exit_timestamp"], "2026-07-10T05:00:00+08:00")
        self.assertEqual(trade["exit_reason"], "night_session_close")
        self.assertAlmostEqual(trade["move"], 0.005)
        self.assertEqual(trade["percentile_rank"], 1.0)
        self.assertEqual((trade["entry_price"], trade["exit_price"]), (20100.0, 20100.0))
        self.assertEqual(trade["net_pnl_points"], -12.0)
        reasons = self.reasons(result)
        self.assertEqual(reasons["2026-07-06"], "lookback_history_insufficient")
        self.assertEqual(result["integrity"]["overnight_exposure"], False)

    def test_down_move_goes_short_and_small_or_zero_moves_stay_cash(self):
        trade = self.run_engine(summer_nights(last_move=19900.0))["round_trip_log"][0]
        self.assertEqual(trade["direction"], "short")
        result = self.run_engine(summer_nights(last_move=20015.0))
        self.assertEqual(result["metrics"]["round_trips"], 0)
        self.assertEqual(self.reasons(result)["2026-07-09"], "move_not_large")
        self.assertNotIn("move_not_large", result["metrics"]["events_skipped"])

    def test_ties_use_the_strictly_less_share(self):
        # prior magnitudes 10, 20, 30 points; current 30 → share below = 2/3 < 0.70.
        result = self.run_engine(summer_nights(last_move=20030.0))
        self.assertEqual(self.reasons(result)["2026-07-09"], "move_not_large")
        self.assertAlmostEqual(result["period_log"][-1]["percentile_rank"], 2 / 3)

    def test_us_holiday_nights_are_cash_and_do_not_enter_the_history(self):
        nights = summer_nights()
        result = self.run_engine(nights, us_days=[SUMMER[0], SUMMER[1], SUMMER[3]])
        reasons = self.reasons(result)
        self.assertEqual(reasons["2026-07-08"], "us_market_closed")
        self.assertEqual(reasons["2026-07-09"], "lookback_history_insufficient")
        self.assertEqual(result["metrics"]["us_market_closed_nights"], 1)

    def test_stop_fills_at_the_stop_or_at_a_gapped_open(self):
        trade = self.run_engine(summer_nights(extra={"23:10": {"open": 20100.0, "low": 19700.0, "high": 20105.0, "close": 20100.0}}))["round_trip_log"][0]
        self.assertEqual((trade["exit_reason"], trade["exit_price"], trade["exit_timestamp"]), ("stop_loss", 19720.0, "2026-07-09T23:10:00+08:00"))
        trade = self.run_engine(summer_nights(extra={"23:10": {"open": 19600.0, "low": 19590.0, "close": 19600.0}}))["round_trip_log"][0]
        self.assertEqual((trade["exit_reason"], trade["exit_price"]), ("stop_loss", 19600.0))

    def test_missing_bars_and_execution_contract_mismatch(self):
        nights = summer_nights()
        nights[3]["bars"] = [bar for bar in nights[3]["bars"] if not bar["timestamp"].endswith("T21:30:00+08:00")]
        self.assertEqual(self.reasons(self.run_engine(nights))["2026-07-09"], "signal_bar_missing")
        execution = [night(SUMMER[3], price=21000.0, contract="202608")]
        result = self.run_engine(summer_nights(), execution=execution)
        self.assertEqual(self.reasons(result)["2026-07-09"], "night_contract_mismatch")
        result = self.run_engine(summer_nights(), execution=[])
        self.assertEqual(self.reasons(result)["2026-07-09"], "execution_night_missing")

    def test_execution_bars_price_the_trade_while_tx_bars_give_the_signal(self):
        execution = [night(SUMMER[3], price=21000.0)]
        trade = self.run_engine(summer_nights(), execution=execution, cfg=config(point_value=10))["round_trip_log"][0]
        self.assertEqual((trade["entry_price"], trade["exit_price"], trade["net_pnl_twd"]), (21000.0, 21000.0, -120.0))

    def test_winter_nights_use_2230(self):
        days = [date(2026, 1, 5), date(2026, 1, 6), date(2026, 1, 7), date(2026, 1, 8)]
        nights = [night(day, moves={"23:30": jump(20000.0 + 10 * (k + 1))}) for k, day in enumerate(days[:3])]
        nights.append(night(days[3], moves={"23:30": jump(20100.0)}))
        result = engine.evaluate(signal_nights=nights, execution_nights=None, us_trading_dates=[d.isoformat() for d in days], config=config(), hypothesis=hypothesis())
        trade = result["round_trip_log"][0]
        self.assertEqual(trade["us_open_taipei"], "2026-01-08T22:30:00+08:00")
        self.assertEqual(trade["entry_timestamp"], "2026-01-08T23:31:00+08:00")

    def test_rejects_foreign_parameters_and_regime(self):
        with self.assertRaises(engine.NightUsOpenError):
            self.run_engine(summer_nights(), directions=["long"])
        with self.assertRaises(engine.NightUsOpenError):
            self.run_engine(summer_nights(), us_open_clock="taipei_2130")
        with self.assertRaises(engine.NightUsOpenError) as caught:
            engine.evaluate(signal_nights=summer_nights(), execution_nights=None, us_trading_dates=["2026-07-06"], config=config(), hypothesis={**hypothesis(), "regime_spec": {"id": "x"}})
        self.assertEqual(caught.exception.code, "night_us_open_regime_forbidden")


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class SignalInputTests(unittest.TestCase):
    def test_tmf_reads_tx_signal_nights_from_the_declared_start_and_tmf_execution_nights(self):
        backtest = load("backtest_night_us_open_inputs", ROOT / "tools" / "backtest" / "bin" / "backtest.py")
        calls = []

        def fake_minutes(product, start, end, *, session="day", source="shioaji", sealed_end=None):
            calls.append((product, start, end, session, source))
            return [{"date": start.isoformat(), "bars": []}], [{"type": product}]

        with (
            patch.object(backtest, "load_minute_market", side_effect=fake_minutes),
            patch.object(backtest, "load_official_us_risk_market", return_value=([{"date": "2026-03-02"}], [{"type": "us"}])) as us_loader,
        ):
            inputs, evidence = backtest.night_us_open_signal_inputs(
                product="TMF", config={"signal_history_start_date": "2026-02-02"}, start=date(2026, 3, 2), end=date(2026, 3, 3), minute_source="finmind-tick"
            )
        self.assertEqual(calls, [("TX", date(2026, 2, 2), date(2026, 3, 3), "night", "finmind-tick"), ("TMF", date(2026, 3, 2), date(2026, 3, 3), "night", "finmind-tick")])
        self.assertEqual(us_loader.call_args.args, (date(2026, 2, 2), date(2026, 3, 3)))
        self.assertEqual(inputs["us_trading_dates"], ["2026-03-02"])
        self.assertEqual([item["type"] for item in evidence], ["TX", "TMF", "us"])
        self.assertIn(engine.ENGINE_ID, backtest.RESEARCH_ONLY_ENGINES)


if __name__ == "__main__":
    unittest.main()
