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


class SectorRelativeReplayParityTests(unittest.TestCase):
    """The TMF sector-relative study and its Paper signal share one rule core.

    Two known 0.1.1 differences are excluded explicitly (issue #143): the study
    also needs the execution day to have more than three trading days to expiry
    on the same contract, and it reads the prior TMF day's TX regime even after
    a calendar gap longer than four days.
    """

    def test_paper_signal_matches_the_study_outside_the_known_differences(self):
        from tools.backtest.lib import sector_leadership_intraday as sector

        rnd = random.Random(11)
        days, day = [], date(2023, 6, 1)
        while day <= date(2026, 8, 19):
            if day.weekday() < 5 and rnd.random() > 0.03:
                days.append(day)
            day += timedelta(days=1)
        rows, tmf, tx, tags = [], [], [], []
        electronic = financial = 100.0
        for day in days:
            electronic *= 1 + rnd.gauss(0, 0.012)
            financial *= 1 + rnd.gauss(0, 0.008)
            rows.append({"date": day.isoformat(), "electronic_total_return_index": electronic, "financial_insurance_total_return_index": financial})
            opening = 20000 + rnd.gauss(0, 200)
            closing = opening + rnd.gauss(0, 150)
            tx.append({"date": day.isoformat(), "open": opening, "close": closing})
            tags.append({"date": day.isoformat(), "direction": rnd.choice(["Sideway", "Sideway", "Bull", "Bear", "uncertain"]), "volatility": rnd.choice(["Low", "Normal", "High"])})
            if day >= date(2024, 7, 29):
                tmf.append({"date": day.isoformat(), "open": opening, "high": max(opening, closing) + rnd.uniform(0, 450), "low": min(opening, closing) - rnd.uniform(0, 450), "close": closing, "contract": day.strftime("%Y%m"), "trading_days_to_last_trading_day": rnd.choice([2, 3, 4, 5, 9, 15])})
        parameters = {"source_product": "TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN", "source_dataset": "TwseSectorTotalReturn", "electronic_field": "electronic_total_return_index", "financial_field": "financial_insurance_total_return_index", "signal_field": "electronic_return_minus_financial_return", "reference_observations": 252, "lower_percentile": 0.20, "upper_percentile": 0.80, "threshold_comparison": "strict", "quantile_method": "nearest_rank", "reference_excludes_current": True, "minimum_trading_days_to_expiry": 3, "maximum_calendar_gap_days": 4, "maximum_round_trips_per_day": 1, "end_of_day_flat": True, "protective_stop_points": 380}
        hypothesis = {"hypothesis_id": "tmf-twse-sector-relative-strength-sideway-reversal-provisional", "version": "0.1.0", "parameters": parameters}
        config = {"status": "frozen", "mode": "research", "purpose": "tmf_provisional_transfer", "product": "TMF", "session": "day", "start_date": "2024-07-29", "evaluation_start_date": "2024-07-29", "end_date": "2026-08-19", "recent_oos_windows": [{"name": "tmf_available", "start": "2024-07-29", "end": "2026-08-19"}], "protective_stop_points": 380, "cost_points_per_side": 6}
        strategy = {"strategy_id": "tmf-sector-relative-sideway-reversal-provisional", "engine_id": "tmf-twse-sector-relative-strength-sideway-reversal-intraday", "version": "0.1.0", "parameters": {**parameters, "maximum_directional_gap_return": 0.10}}
        tag_by_date = {row["date"]: tag for row, tag in zip(tx, tags)}
        study_tags = [tag_by_date[row["date"]] for row in tmf]
        trades = {trade["entry_date"]: trade["direction"] for trade in sector.evaluate_sector_relative_reversal_intraday(tmf, rows, study_tags, config, hypothesis, None)["round_trip_log"]}
        compared = directional = 0
        for index in range(2, len(tmf)):
            signal_day, execution_day, regime_day = tmf[index - 1], tmf[index], tmf[index - 2]
            if (execution_day["trading_days_to_last_trading_day"] <= 3 or signal_day["contract"] != execution_day["contract"]
                    or (date.fromisoformat(signal_day["date"]) - date.fromisoformat(regime_day["date"])).days > 4):
                continue
            as_of = date.fromisoformat(execution_day["date"])
            known = lambda values: [row for row in values if row["date"] < as_of.isoformat()]
            signal = sector.evaluate_sector_relative_reversal_signal(known(tmf), known(rows), known(tx), known(tags), config, strategy, as_of)
            with self.subTest(day=as_of):
                self.assertEqual(signal["raw_signal"], trades.get(as_of.isoformat(), "flat"))
            compared += 1
            directional += signal["raw_signal"] != "flat"
        self.assertGreater(compared, 300)
        self.assertGreater(directional, 5)


FOREIGN_PARAMETERS = {'mechanism': 'foreign_options_agreement_only', 'minimum_prior_position_observations': 126, 'position_lookback_observations': 252, 'position_strength_percentile': 0.7, 'minimum_prior_us_observations': 126, 'strong_move_lookback_observations': 252, 'strong_move_percentile': 0.7, 'minimum_prior_gap_observations': 126, 'gap_lookback_observations': 252, 'maximum_directional_gap_percentile': 0.7, 'stop_range_lookback_days': 20, 'stop_range_multiple': 1.0, 'maximum_calendar_gap_days': 4, 'require_futures_position_and_change_agreement': True, 'end_of_day_flat': True, 'maximum_round_trips_per_day': 1}

def foreign_contract_for(day):
    first = date(day.year, day.month, 1)
    third = date(day.year, day.month, 1 + (2 - first.weekday()) % 7 + 14)
    if day < third:
        return day.strftime("%Y%m")
    nxt = (first + timedelta(days=32)).replace(day=1)
    return nxt.strftime("%Y%m")

def foreign_market(seed=5, start=date(2022, 1, 3), end=date(2025, 6, 30)):
    rnd = random.Random(seed)
    days, day = [], start
    while day <= end:
        if day.weekday() < 5 and rnd.random() > 0.03:
            days.append(day)
        day += timedelta(days=1)
    day_rows, night_rows, inst = [], [], []
    net = 0.0; call = put = 0.0; price = 15000.0
    for index, day in enumerate(days):
        # Day rows for the selected (night) contract of this day; nights are dated by their session day.
        contract = foreign_contract_for(day)
        opening = price * (1 + rnd.gauss(0, 0.006)); closing = opening * (1 + rnd.gauss(0, 0.01))
        day_rows.append({"date": day.isoformat(), "contract": contract, "open": opening, "high": max(opening, closing) * (1 + rnd.uniform(0, 0.01)), "low": min(opening, closing) * (1 - rnd.uniform(0, 0.01)), "close": closing})
        # Also keep a row for the next contract so rolls have history.
        nxt = foreign_contract_for(day + timedelta(days=25))
        if nxt != contract:
            day_rows.append({"date": day.isoformat(), "contract": nxt, "open": opening + 20, "high": max(opening, closing) + 60, "low": min(opening, closing) - 20, "close": closing + 20})
        price = closing
        night_rows.append({"date": day.isoformat(), "contract": foreign_contract_for(day + timedelta(days=1))})
        net += rnd.gauss(0, 3000); call = rnd.gauss(0, 2000); put = rnd.gauss(0, 2000)
        for market_name, option_type, long_oi, short_oi in (("futures", None, max(net, 0) + 50000, max(-net, 0) + 50000), ("options", "call", max(call, 0) + 1000, max(-call, 0) + 1000), ("options", "put", max(put, 0) + 1000, max(-put, 0) + 1000)):
            if rnd.random() < 0.01:
                continue
            inst.append({"date": day.isoformat(), "investor": "foreign", "observation_status": "complete", "market": market_name, "option_type": option_type, "long_open_interest": long_oi, "short_open_interest": short_oi, "long_deal_volume": rnd.randint(0, 9999), "short_deal_volume": rnd.randint(0, 9999)})
    return days, day_rows, night_rows, inst

def foreign_config(days):
    return {"cost_points_per_side": 2, "annualization_periods": 252, "point_value_twd": 200, "evaluation_start_date": days[300].isoformat(), "evaluation_end_date": days[-1].isoformat()}


class ForeignPositioningReplayParityTests(unittest.TestCase):
    """The foreign-options study and its Paper signal share freshness, gap and stop rules.

    The Paper side applies the opening-gap guard at the open, so the replay
    applies it here to the execution-day open.  Known differences, kept as
    they are: the study also needs the execution-day row of the selected
    contract, ignores invalid ranges differently, and with 08:46 minute data
    builds its gap history from 08:46 opens instead of daily opens.
    """

    def test_paper_signal_plus_open_guard_matches_the_study_on_every_day(self):
        from tools.backtest.lib import institutional_global_intraday as foreign

        days, day_rows, night_rows, institutional = foreign_market()
        config, hypothesis = foreign_config(days), {"parameters": FOREIGN_PARAMETERS}
        trades = {trade["signal_date"]: trade["direction"] for trade in foreign.evaluate_institutional_global_intraday(day_rows, night_rows, institutional, [], config, hypothesis, minute_days=None)["trade_log"]}
        rows = {(row["date"], row["contract"]): row for row in day_rows}
        compared = directional = 0
        for day in days[300::4]:  # every fourth session keeps the replay fast
            known = lambda values: [row for row in values if row["date"] < day.isoformat()]
            signal = foreign.evaluate_institutional_signal(known(day_rows), known(night_rows), known(institutional), [], config, hypothesis, day)
            side = signal["raw_signal"]
            if side != "flat":
                guard = signal["opening_gap_guard"]
                row = rows.get((day.isoformat(), guard["contract"]))
                if row is None:
                    continue
                gap = row["open"] / guard["prior_close"] - 1
                if (1 if side == "long" else -1) * gap > guard["maximum_directional_gap_return"]:
                    side = "flat"
            with self.subTest(day=day):
                self.assertEqual(side, trades.get(day.isoformat(), "flat"))
            compared += 1
            directional += side != "flat"
        self.assertGreater(compared, 120)
        self.assertGreater(directional, 2)
