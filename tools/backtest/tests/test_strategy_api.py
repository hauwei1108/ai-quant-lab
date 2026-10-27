from __future__ import annotations

from datetime import date, datetime, timedelta
import random
import unittest

from tools.backtest.lib import strategy_api, tmf_paper_candidates as paper


TAIPEI = strategy_api.TAIPEI


def synthetic_market(seed: int = 7, sessions: int = 320):
    """Daily, regime, auxiliary and minute rows with gaps, rolls and invalid days."""
    rnd = random.Random(seed)
    days, day = [], date(2023, 1, 2)
    while len(days) < sessions:
        if day.weekday() < 5 and rnd.random() > 0.03:
            days.append(day)
        day += timedelta(days=1)
    market = {"days": days, "tx": [], "tmf": [], "regime": [], paper.BANK: [], paper.FEE: [], "tmf_minutes": [], "tx_minutes": []}
    price = 15000.0
    for day in days:
        opening, price = price, price * (1 + rnd.gauss(0, 0.01))
        roll = day.replace(day=28) + timedelta(days=7)
        contract = day.strftime("%Y%m") if day.day < 18 else roll.strftime("%Y%m")
        market["tx"].append({"date": day.isoformat(), "open": opening, "close": price, "contract": contract})
        market["tmf"].append({"date": day.isoformat(), "open": opening, "close": price, "contract": contract, "trading_days_to_last_trading_day": rnd.choice([2, 3, 4, 8, 15])})
        market["regime"].append({"date": day.isoformat(), "direction": rnd.choice(["Bull", "Bear", "Sideway", "Sideway", "uncertain"]), "volatility": rnd.choice(["Low", "Normal", "High"])})
        market[paper.BANK].append({"date": day.isoformat(), "net_buy_amount_twd": rnd.randint(-100, 100)})
        market[paper.FEE].append({"date": day.isoformat(), "unique_security_count": rnd.choice([90, 150, 150, 150]), "median_stock_fee_rate": rnd.random(), "observation_status": "complete", "decision_usable_from": "next_trading_day_only"})
        for name in ("tmf_minutes", "tx_minutes"):
            if rnd.random() < 0.05:
                continue
            bars, level = [], price
            start = datetime.combine(day, datetime.min.time(), tzinfo=TAIPEI).replace(hour=8, minute=46)
            for minute in range(300):
                after = level + rnd.gauss(0, 8)
                bars.append({"timestamp": (start + timedelta(minutes=minute)).isoformat(), "open": level, "high": max(level, after) + 2, "low": min(level, after) - 2, "close": after, "volume": rnd.randint(0, 5)})
                level = after
            market[name].append({"date": day.isoformat(), "bars": bars})
    return market


def study(engine: str, market) -> dict:
    days = market["days"]
    sample = {"data_start": days[0].isoformat(), "signal_data_start": days[0].isoformat(), "auxiliary_start": days[0].isoformat(), "evaluation_start": days[1].isoformat(), "evaluation_end": days[-1].isoformat()}
    hypothesis = {"engine_id": engine, "parameters": paper.SIGNAL_RULES[engine], "market": {"product": "TMF", "session": "day", "signal_product": "TX"}, "execution_contract": paper.execution_contract(engine), "sample_plan": sample, "parameter_search": "forbidden"}
    config = {"engine_id": engine, "product": "TMF", "session": "day", "status": "frozen", "mode": "research", "point_value_twd": 10, "cost_points_per_side": 6, "parameter_search": "forbidden", "start_date": sample["data_start"], "signal_data_start_date": sample["signal_data_start"], "auxiliary_start_date": sample["auxiliary_start"], "evaluation_start_date": sample["evaluation_start"], "evaluation_end_date": sample["evaluation_end"], "end_date": sample["evaluation_end"]}
    return paper.evaluate(hypothesis=hypothesis, config=config, tx_series=market["tx"], tmf_series=market["tmf"], regime_tags=market["regime"], auxiliary_rows=market.get(engine, []), tmf_minutes=market["tmf_minutes"], tx_minutes=market["tx_minutes"] if engine == paper.BEAR else None)


class StrategyApiTests(unittest.TestCase):
    def test_execution_contract_reads_the_frozen_runtime_fields(self):
        contract = strategy_api.ExecutionContract.from_mapping(paper.execution_contract(paper.BANK))
        self.assertEqual(contract.last_bar_label, "13:42")
        self.assertEqual(contract.decision_at(date(2025, 7, 23)), datetime(2025, 7, 23, 8, 47, tzinfo=TAIPEI))
        for broken in ({"protective_stop_points": 0}, {"maximum_contracts": True}, {"exit_at": "25:00"}, {"entry_at": None}):
            with self.subTest(broken=broken), self.assertRaises(strategy_api.StrategyApiError):
                strategy_api.ExecutionContract.from_mapping({**paper.execution_contract(paper.BANK), **broken})

    def test_view_never_returns_rows_or_bars_after_the_decision_time(self):
        at = datetime(2025, 7, 23, 9, 16, tzinfo=TAIPEI)
        rows = [{"date": "2025-07-22"}, {"date": "2025-07-23"}, {"date": "2025-07-24"}, {"value": "undated"}]
        bars = [{"timestamp": "2025-07-23T09:15:00+08:00"}, {"timestamp": "2025-07-23T09:16:00+08:00"}, {"timestamp": "2025-07-23T09:17:00+08:00"}]
        view = strategy_api.CausalView(at, daily={"tx": rows}, minutes={"tx": {"2025-07-23": {"date": "2025-07-23", "bars": bars}}})
        self.assertEqual(view.daily("tx"), [{"date": "2025-07-22"}])
        self.assertEqual(view.minutes("tx")["bars"], bars[:2])
        self.assertIsNone(view.minutes("tmf"))
        with self.assertRaises(strategy_api.StrategyApiError):
            strategy_api.CausalView(datetime(2025, 7, 23, 9, 16), daily={})
        naive = strategy_api.CausalView(at, daily={}, minutes={"tx": {"2025-07-23": {"bars": [{"timestamp": "2025-07-23T09:00:00"}]}}})
        with self.assertRaises(strategy_api.StrategyApiError):
            naive.minutes("tx")

    def test_intent_rejects_unknown_sides_and_shadowed_keys(self):
        self.assertEqual(strategy_api.Intent("long", "rule", {"signal_date": "2025-07-22"}).record(), {"side": "long", "reason": "rule", "signal_date": "2025-07-22"})
        for side, reason, detail in (("buy", "rule", {}), ("long", "", {}), ("long", "rule", {"side": "short"})):
            with self.subTest(side=side), self.assertRaises(strategy_api.StrategyApiError):
                strategy_api.Intent(side, reason, detail)

    def test_every_tmf_candidate_engine_is_registered_once(self):
        for engine in paper.ENGINES:
            self.assertIs(strategy_api.lookup(engine), paper.STRATEGIES[engine])
        with self.assertRaises(strategy_api.StrategyApiError):
            strategy_api.register(paper.STRATEGIES[paper.BANK])


class ReplayParityTests(unittest.TestCase):
    """Each study day must equal the Paper answer computed without any later data."""

    @classmethod
    def setUpClass(cls):
        cls.market = synthetic_market()

    def test_paper_signal_matches_the_study_on_every_day(self):
        market, days = self.market, self.market["days"]
        for engine in (paper.BANK, paper.FEE):
            strategy = {"engine_id": engine, "parameters": paper.SIGNAL_RULES[engine], "execution_contract": paper.execution_contract(engine)}
            config = {"engine_id": engine, "status": "frozen", "product": "TMF", "session": "day", "point_value_twd": 10, "cost_points_per_side": 6}
            periods = {item["execution_date"]: item for item in study(engine, market)["period_log"]}
            compared = directional = 0
            for index in range(1, len(days)):
                as_of = days[index]
                known = lambda rows: [row for row in rows if row["date"] < as_of.isoformat()]
                metadata = {"date": as_of.isoformat(), "near_contract": market["tmf"][index - 1]["contract"], "verified_last_trading_day": "fixture", "trading_days_to_last_trading_day": 20}
                signal = paper.evaluate_daily_open_signal(strategy=strategy, config=config, as_of=as_of, previous_trading_date=days[index - 1], tx_series=known(market["tx"]), tmf_series=known(market["tmf"]), regime_tags=known(market["regime"]), auxiliary_rows=known(market[engine]), execution_metadata=metadata)
                period = periods[as_of.isoformat()]
                if period["reason"] in ("contract_or_expiry_ineligible", "execution_minutes_missing"):
                    continue
                with self.subTest(engine=engine, day=as_of):
                    self.assertEqual(signal["raw_signal"], "flat" if period["side"] == "cash" else period["side"])
                    self.assertEqual(signal["decision_reason"], period["reason"])
                    self.assertEqual(signal.get("signal_date"), period.get("signal_date"))
                compared += 1
                directional += period["side"] != "cash"
            self.assertGreater(compared, 200)
            self.assertGreater(directional, 2)

    def test_opening_vwap_decision_ignores_bars_and_days_after_09_16(self):
        market, days = self.market, self.market["days"]
        strategy = paper.STRATEGIES[paper.BEAR]
        minutes = {item["date"]: item for item in market["tx_minutes"]}
        directional = 0
        for index in range(1, len(days)):
            day = days[index]
            full = strategy.decide(strategy.view(day, tx_series=market["tx"], regime_tags=market["regime"], auxiliary_rows=[], tx_minutes=minutes))
            cutoff = datetime.combine(day, datetime.min.time(), tzinfo=TAIPEI).replace(hour=9, minute=16)
            session = minutes.get(day.isoformat())
            known_minutes = {day.isoformat(): {**session, "bars": [bar for bar in session["bars"] if datetime.fromisoformat(bar["timestamp"]) <= cutoff]}} if session else {}
            known = strategy.decide(strategy.view(day, tx_series=market["tx"][:index], regime_tags=market["regime"][:index], auxiliary_rows=[], tx_minutes=known_minutes))
            with self.subTest(day=day):
                self.assertEqual(known, full)
            directional += full.side != "cash"
        self.assertGreater(directional, 5)


if __name__ == "__main__":
    unittest.main()
