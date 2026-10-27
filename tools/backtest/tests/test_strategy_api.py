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


SECTOR_PARAMETERS = {"source_product": "TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN", "source_dataset": "TwseSectorTotalReturn", "electronic_field": "electronic_total_return_index", "financial_field": "financial_insurance_total_return_index", "signal_field": "electronic_return_minus_financial_return", "reference_observations": 252, "lower_percentile": 0.20, "upper_percentile": 0.80, "threshold_comparison": "strict", "quantile_method": "nearest_rank", "reference_excludes_current": True, "minimum_trading_days_to_expiry": 3, "maximum_calendar_gap_days": 4, "maximum_round_trips_per_day": 1, "end_of_day_flat": True, "protective_stop_points": 380, "maximum_directional_gap_return": 0.10, "force_flat_at": "13:43"}


def sector_market(seed=17):
    """TMF, sector, TX rows and 300 TMF minute bars per day with a long holiday and limit-size opening gaps."""
    rnd = random.Random(seed)
    holiday = (date(2025, 1, 25), date(2025, 2, 3))
    days, day = [], date(2023, 6, 1)
    while day <= date(2026, 8, 19):
        if day.weekday() < 5 and rnd.random() > 0.03 and not holiday[0] <= day <= holiday[1]:
            days.append(day)
        day += timedelta(days=1)
    sector, tmf, tx, tags, minutes = [], [], [], [], []
    electronic = financial = 100.0
    closing = 20000.0
    for day in days:
        electronic *= 1 + rnd.gauss(0, 0.012)
        financial *= 1 + rnd.gauss(0, 0.008)
        sector.append({"date": day.isoformat(), "electronic_total_return_index": electronic, "financial_insurance_total_return_index": financial})
        opening = closing * (1 + rnd.choice([-0.12, 0.12])) if rnd.random() < 0.04 else closing + rnd.gauss(0, 150)
        closing = opening + rnd.gauss(0, 150)
        tx.append({"date": day.isoformat(), "open": opening, "close": closing})
        tags.append({"date": day.isoformat(), "direction": rnd.choice(["Sideway", "Sideway", "Bull", "Bear", "uncertain"]), "volatility": rnd.choice(["Low", "Normal", "High"])})
        if day < date(2024, 7, 29):
            continue
        high, low = max(opening, closing) + rnd.uniform(1, 450), min(opening, closing) - rnd.uniform(1, 450)
        tmf.append({"date": day.isoformat(), "open": opening, "high": high, "low": low, "close": closing, "contract": day.strftime("%Y%m"), "trading_days_to_last_trading_day": rnd.choice([2, 3, 4, 5, 9, 15])})
        start = datetime.combine(day, datetime.min.time(), tzinfo=TAIPEI).replace(hour=8, minute=46)
        path = [opening + (closing - opening) * step / 299 for step in range(300)]
        bars = [{"timestamp": (start + timedelta(minutes=step)).isoformat(), "open": path[step - 1] if step else opening, "high": max(path[step - 1] if step else opening, path[step]), "low": min(path[step - 1] if step else opening, path[step]), "close": path[step]} for step in range(300)]
        bars[100]["high"], bars[200]["low"] = high, low
        minutes.append({"date": day.isoformat(), "bars": bars})
    return tmf, sector, tx, tags, minutes


class SectorRelative012ReplayParityTests(unittest.TestCase):
    """From 0.1.2 the study and the Paper signal make one decision, so no day is excluded.

    The only step outside the signal is the Runtime's opening check, which the
    replay applies as the Runtime does: same contract at the open and a
    directional gap no larger than the frozen limit.
    """

    @classmethod
    def setUpClass(cls):
        from tools.backtest.lib import sector_leadership_intraday as sector

        cls.sector = sector
        cls.tmf, cls.rows, cls.tx, cls.tags, cls.minutes = sector_market()
        cls.config = {"status": "frozen", "mode": "research", "purpose": "tmf_provisional_transfer", "product": "TMF", "session": "day", "start_date": "2024-07-29", "evaluation_start_date": "2024-07-29", "end_date": "2026-08-19", "recent_oos_windows": [{"name": "tmf_available", "start": "2024-07-29", "end": "2026-08-19"}], "protective_stop_points": 380, "cost_points_per_side": 6, "earlier_exit_at": "13:43"}
        cls.hypothesis = {"hypothesis_id": "tmf-twse-sector-relative-strength-sideway-reversal-provisional", "version": "0.1.2", "parameters": {key: value for key, value in SECTOR_PARAMETERS.items() if key != "force_flat_at"} | {"force_flat_at": "13:43"}}
        cls.strategy = {"strategy_id": "tmf-sector-relative-sideway-reversal-provisional", "engine_id": "tmf-twse-sector-relative-strength-sideway-reversal-intraday", "version": "0.1.2", "parameters": SECTOR_PARAMETERS}
        cls.study = sector.evaluate_sector_relative_reversal_intraday(cls.tmf, cls.rows, [], cls.config, cls.hypothesis, cls.minutes, tx_series=cls.tx, tx_regime_tags=cls.tags)

    def signal(self, execution_day):
        known = lambda values: [row for row in values if row["date"] < execution_day]
        return self.sector.evaluate_sector_relative_reversal_signal(known(self.tmf), known(self.rows), known(self.tx), known(self.tags), self.config, self.strategy, execution_day)

    def test_every_day_matches_the_signal_after_the_runtime_opening_check(self):
        trades = {trade["entry_date"]: trade["direction"] for trade in self.study["round_trip_log"]}
        reasons, gap_blocked = set(), 0
        for row in self.tmf[1:]:
            signal = self.signal(row["date"])
            side = signal["raw_signal"]
            reasons.add(signal["decision_reason"])
            if side != "flat":
                guard = signal["opening_gap_guard"]
                if guard["contract"] != row["contract"]:
                    side = "flat"
                elif self.sector._opening_gap_blocked(1 if side == "long" else -1, guard["prior_close"], row["open"], guard["maximum_directional_gap_return"]):
                    side, gap_blocked = "flat", gap_blocked + 1
            with self.subTest(day=row["date"]):
                self.assertEqual(side, trades.get(row["date"], "flat"))
        self.assertGreater(len(trades), 10)
        self.assertGreater(gap_blocked, 0)
        self.assertTrue({"tmf_contract_unsafe", "prior_tx_regime_not_applicable", "tmf_signal_stale"} <= reasons)

    def test_expiry_reads_the_execution_day(self):
        signal_day = next(index for index, row in enumerate(self.tmf[:-1]) if row["trading_days_to_last_trading_day"] == 4)
        execution_day = self.tmf[signal_day + 1]["date"]
        self.assertEqual(self.signal(execution_day)["decision_reason"], "tmf_contract_unsafe")
        earlier = {**self.strategy, "version": "0.1.1", "parameters": SECTOR_PARAMETERS}
        known = lambda values: [row for row in values if row["date"] < execution_day]
        self.assertNotEqual(self.sector.evaluate_sector_relative_reversal_signal(known(self.tmf), known(self.rows), known(self.tx), known(self.tags), self.config, earlier, execution_day)["decision_reason"], "tmf_contract_unsafe")

    def always_long_in_sideway(self):
        """Every day is a long extreme in Sideway Low, so only the 0.1.2 gates decide."""
        original = self.sector._relative_extreme
        self.sector._relative_extreme = lambda relative, index, parameters: (1, 0.0, 0.0, 0.0)
        self.addCleanup(setattr, self.sector, "_relative_extreme", original)
        tags = [{"date": row["date"], "direction": "Sideway", "volatility": "Low"} for row in self.tx]
        return {trade["entry_date"] for trade in self.sector.evaluate_sector_relative_reversal_intraday(self.tmf, self.rows, [], self.config, self.hypothesis, self.minutes, tx_series=self.tx, tx_regime_tags=tags)["round_trip_log"]}

    def test_study_takes_the_tx_regime_gap_from_the_signal(self):
        traded = self.always_long_in_sideway()
        after_holiday = [row["date"] for row in self.tmf if row["date"] > "2025-02-03"]
        # The first day's TMF signal is stale; on the second the prior TX regime is more than four days old.
        self.assertNotIn(after_holiday[0], traded)
        self.assertNotIn(after_holiday[1], traded)
        if next(row for row in self.tmf if row["date"] == after_holiday[1])["trading_days_to_last_trading_day"] > 4:
            self.assertIn(after_holiday[2], traded)

    def test_study_applies_the_opening_gap_guard(self):
        traded = self.always_long_in_sideway()
        gaps = [row["date"] for previous, row in zip(self.tmf, self.tmf[1:]) if row["open"] / previous["close"] - 1 > 0.10]
        self.assertTrue(gaps)
        self.assertFalse(set(gaps) & traded)
        self.assertGreater(len(traded), 100)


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


def price_shock_market(seed=11, sessions=240):
    """Day and night curves with rolls, shocks, ineligible days and holidays."""
    rnd = random.Random(seed)
    days, day = [], date(2024, 1, 2)
    while len(days) < sessions:
        if day.weekday() < 5 and rnd.random() > 0.05:
            days.append(day)
        day += timedelta(days=1)
    holidays = [day.isoformat() for day in (days[0] + timedelta(days=offset) for offset in range((days[-1] - days[0]).days)) if day.weekday() < 5 and day not in days]
    day_curve, night_curve, regime, tags = [], [], [], {}
    price = 18000.0
    for index, day in enumerate(days):
        contract, roll = f"C{index // 20:03d}", f"C{index // 20 + 1:03d}"
        opening, price = price, price * (1 + rnd.gauss(0, 0.006) * (6 if rnd.random() < 0.12 else 1))
        row = {"date": day.isoformat(), "complete": rnd.random() > 0.03, "near_contract": contract, "near_open_interest": 5000.0 if rnd.random() > 0.03 else None, "near_settlement": price, "open_by_contract": {contract: opening}, "high_by_contract": {contract: max(opening, price) + abs(rnd.gauss(0, 30))}, "low_by_contract": {contract: min(opening, price) - abs(rnd.gauss(0, 30))}, "close_by_contract": {contract: price} if rnd.random() > 0.02 else {}, "verified_last_trading_day": "2024-12-31", "trading_days_to_last_trading_day": 19 - index % 20}
        day_curve.append(row)
        night = contract if rnd.random() > 0.05 else roll
        night_open = price * (1 + rnd.gauss(0, 0.003))
        night_close = night_open * (1 + rnd.gauss(0, 0.004))
        prices = lambda value: {night: value, contract: value}
        night_curve.append({**row, "complete": True, "near_contract": night, "open_by_contract": prices(night_open), "high_by_contract": prices(max(night_open, night_close) + 20), "low_by_contract": prices(min(night_open, night_close) - 20), "close_by_contract": prices(night_close)})
        regime.append({"date": day.isoformat(), "contract": contract, "close": price, "volume": 1000})
        tags[day.isoformat()] = {"date": day.isoformat(), "direction": rnd.choice(["Sideway", "Sideway", "Bull", "uncertain", "Bear"]), "volatility": rnd.choice(["Normal", "High", "uncertain"]), "evidence": {}}
    return days, day_curve, night_curve, regime, tags, {"year": 2024, "scheduled_non_trading_dates": holidays}


class PriceShockReplayParityTests(unittest.TestCase):
    """The price-shock backtests and the Paper signal share one rule chain.

    Execution-side gates exist only in the backtest, which sees the execution
    session: a changed contract or unsafe expiry there stays cash.  For the
    cross-session engine the backtest takes the weekend/holiday rule from the
    next observed day and the signal from the official calendar; the fixture
    builds the calendar from the same days so both must agree.
    """

    @classmethod
    def setUpClass(cls):
        from tools.backtest.tests import test_backtest_cli as cli

        cls.backtest = cli.BACKTEST
        fixtures = cli.TermStructureCarryTests()
        fixtures.setUp()
        cls.days, cls.day_curve, cls.night_curve, cls.regime, cls.tags, cls.calendar = price_shock_market()
        cls.config = {"reference_observations": 40, "shock_percentile": 0.8, "atr_lookback": 10, "minimum_true_range_atr_ratio": 1.0, "minimum_trading_days_to_expiry": 3, "comparison_warmup": 12, "cost_points_per_side": 2, "annualization_periods": 252, "point_value_twd": 10}

        def frozen(strategy):
            strategy["parameters"] = {"minimum_reference_observations": 10}
            strategy["regime_eligibility"]["applicable"] = [{"direction": "Sideway", "volatility": ["Normal", "High"], "allowed_positions": ["long", "short"]}, {"direction": "Bull", "volatility": ["Normal"], "allowed_positions": ["long", "short"]}]
            strategy["parameter_space"].update({name: [cls.config[name]] for name in ("reference_observations", "shock_percentile", "atr_lookback", "minimum_true_range_atr_ratio", "minimum_trading_days_to_expiry")})
            return strategy

        cls.night = frozen(fixtures.make_price_shock_night_strategy())
        cls.cross = frozen(fixtures.make_price_shock_cross_session_strategy())
        cls.cross["parameter_space"]["protective_stop_points"] = [150]

    def setUp(self):
        original = self.backtest.tag_regimes
        self.backtest.tag_regimes = lambda rows, _spec: [self.tags[row["date"]] for row in rows]
        self.addCleanup(setattr, self.backtest, "tag_regimes", original)

    def replay(self, strategy, session, config, state_log, backtest_reason, excluded, rename):
        compared = directional = 0
        for state in state_log:
            index = next(index for index, day in enumerate(self.days) if day.isoformat() == state["signal_date"])
            signal = self.backtest.evaluate_price_shock_intraday_signal(self.day_curve[: index + 1], self.regime[: index + 1], config, strategy, {"regime_spec_id": "t", "version": "1"}, self.days[index], execution_session=session, official_calendar=self.calendar)
            expected, position = backtest_reason(state)
            if expected in excluded:
                continue
            with self.subTest(day=state["signal_date"]):
                self.assertEqual(rename.get(signal["decision_reason"], signal["decision_reason"]), rename.get(expected, expected))
                self.assertEqual(signal["target_position_during_session"], position)
            compared += 1
            directional += position != 0
        self.assertGreater(compared, 180)
        self.assertGreater(directional, 4)

    def test_night_reversal_signal_matches_the_backtest(self):
        result = self.backtest.run_price_shock_intraday_reversal(self.day_curve, self.regime, self.config, self.night, {"regime_spec_id": "t", "version": "1"}, {"product_spec_id": "p", "version": "1"}, execution_curve_series=self.night_curve, execution_session="night")
        rename = {"positive_shock_intraday_short_next_session": "positive_shock_intraday_short", "negative_shock_intraday_long_next_session": "negative_shock_intraday_long"}
        self.replay(self.night, "night", self.config, result["state_log"], lambda state: (state["event"], state["intraday_position"]), {"execution_contract_changed_cash", "expiry_safety_cash"}, rename)

    def test_cross_session_signal_matches_the_backtest(self):
        config = {**self.config, "protective_stop_points": 150}
        result = self.backtest.run_price_shock_cross_session_reversal(self.day_curve, self.regime, self.night_curve, config, self.cross, {"regime_spec_id": "t", "version": "1"}, {"product_spec_id": "p", "version": "1"})
        rename = {"weekend_or_holiday_cash": "calendar_cash", "next_calendar_day_non_trading_cash": "calendar_cash"}
        self.replay(self.cross, "cross_session", config, result["state_log"], lambda state: (state["entry_event"], state["cross_session_position"]), {"cross_session_contract_changed_cash", "expiry_safety_cash"}, rename)


def carry_market(seed=21, sessions=260):
    """Adjacent-month curves with rolls, thin or missing liquidity and expiry countdowns."""
    rnd = random.Random(seed)
    days, day = [], date(2020, 1, 2)
    while len(days) < sessions:
        if day.weekday() < 5 and rnd.random() > 0.04:
            days.append(day)
        day += timedelta(days=1)
    curve, price = [], 12000.0
    for index, day in enumerate(days):
        previous, near, following = (f"N{index // 20 + offset:03d}" for offset in (-1, 0, 1))
        slope, opening = rnd.gauss(0, 0.004), price
        price *= 1 + rnd.gauss(0, 0.008)
        ratio = rnd.choice([0.005, 0.05, 0.2, 0.5, 0.9, 1.2])
        curve.append({"date": day.isoformat(), "complete": rnd.random() > 0.03, "incomplete_reason": None, "pair": (near, following), "near_contract": near, "next_contract": following, "near_settlement": price, "next_settlement": price * (1 + slope), "near_volume": 1000.0, "next_volume": 1000.0 * ratio, "near_open_interest": 5000.0 if rnd.random() > 0.03 else None, "next_open_interest": 1000.0, "volume_ratio": ratio, "monthly_slope": slope, "settlement_by_contract": {previous: price * 0.999, near: price, following: price * (1 + slope)}, "open_by_contract": {near: opening}, "close_by_contract": {near: price}, "verified_last_trading_day": "2020-12-31", "expiry_calendar_status": "verified_nominal", "trading_days_to_last_trading_day": 19 - index % 20})
    regime = [{"date": row["date"], "contract": row["near_contract"], "close": row["near_settlement"], "volume": 1000} for row in curve]
    tag_rnd = random.Random(4)
    tags = {row["date"]: {"date": row["date"], "direction": tag_rnd.choice(["Sideway", "Sideway", "Bull", "Bear", "uncertain"]), "volatility": tag_rnd.choice(["Normal", "Normal", "High", "uncertain"]), "evidence": {}} for row in regime}
    return days, curve, regime, tags


class CarryReplayParityTests(unittest.TestCase):
    """The carry backtests and their signals share eligibility, rolling boundaries and rules.

    The prior-day backtest also sees the execution day, so a changed contract
    or unsafe expiry there stays cash; those days are excluded.
    """

    @classmethod
    def setUpClass(cls):
        from tools.backtest.tests import test_backtest_cli as cli

        cls.backtest = cli.BACKTEST
        fixtures = cli.TermStructureCarryTests()
        fixtures.setUp()
        cls.days, cls.curve, cls.regime, cls.tags = carry_market()
        cls.directional = fixtures.make_directional_strategy()
        cls.directional["product_spec"] = {"product_spec_id": "p", "version": "1"}
        cls.directional["parameter_space"]["minimum_trading_days_to_expiry"] = [3]
        cls.directional["parameter_constraints"].append("minimum_trading_days_to_expiry >= 1")
        cls.directional_config = {**fixtures.config, "comparison_warmup": 6, "minimum_trading_days_to_expiry": 3}
        cls.prior = fixtures.make_prior_day_intraday_strategy()
        cls.prior["parameter_space"]["minimum_trading_days_to_expiry"] = [3]
        cls.prior_config = {"reference_observations": 5, "lower_entry_percentile": 0.1, "upper_entry_percentile": 0.9, "minimum_next_to_near_volume_ratio": 0.01, "minimum_trading_days_to_expiry": 3, "comparison_warmup": 6, "cost_points_per_side": 2, "annualization_periods": 252, "point_value_twd": 10}

    def setUp(self):
        original = self.backtest.tag_regimes
        self.backtest.tag_regimes = lambda rows, _spec: [self.tags[row["date"]] for row in rows]
        self.addCleanup(setattr, self.backtest, "tag_regimes", original)

    def replay(self, evaluate, config, strategy, state_log, backtest_decision, excluded, rename):
        index_by_date = {day.isoformat(): index for index, day in enumerate(self.days)}
        compared = directional = 0
        for state in state_log:
            index = index_by_date[state["signal_date"]]
            signal = evaluate(self.curve[: index + 1], self.regime[: index + 1], config, strategy, {"regime_spec_id": "t", "version": "1"}, self.days[index])
            expected, position = backtest_decision(state)
            if expected in excluded:
                continue
            with self.subTest(day=state["signal_date"]):
                self.assertEqual(rename.get(signal["decision_reason"], signal["decision_reason"]), expected)
                self.assertEqual({"long": 1, "short": -1, "flat": 0}[signal["raw_signal"]], position)
            compared += 1
            directional += position != 0
        self.assertGreater(compared, 200)
        self.assertGreater(directional, 8)

    def test_directional_carry_signal_matches_the_backtest_state(self):
        result = self.backtest.run_term_structure_carry(self.curve, self.regime, self.directional_config, self.directional, {"regime_spec_id": "t", "version": "1"}, {"product_spec_id": "p", "version": "1"})
        self.replay(self.backtest.evaluate_directional_carry_signal, self.directional_config, self.directional, result["state_log"], lambda state: (state["event"], state["to_position"]), {"end_of_sample_exit"}, {})

    def test_prior_day_carry_signal_matches_the_backtest(self):
        result = self.backtest.run_prior_day_carry_intraday(self.curve, self.regime, self.prior_config, self.prior, {"regime_spec_id": "t", "version": "1"}, {"product_spec_id": "p", "version": "1"})
        rename = {"intraday_long_next_session": "intraday_long", "intraday_short_next_session": "intraday_short"}
        self.replay(self.backtest.evaluate_prior_day_intraday_signal, self.prior_config, self.prior, result["state_log"], lambda state: (state["event"], state["intraday_position"]), {"execution_contract_changed_cash", "expiry_safety_cash"}, rename)
