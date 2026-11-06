from contextlib import ExitStack
from types import SimpleNamespace
from copy import deepcopy
from datetime import date, datetime, time, timedelta
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools.backtest.lib import strategy_api, tmf_paper_candidates as paper
from tools.backtest.bin import backtest


def daily_rows():
    return [
        {"date": "2025-07-21", "open": 20000, "close": 20010},
        {"date": "2025-07-22", "open": 20000, "close": 19900},
        {"date": "2025-07-23", "open": 99999, "close": 1},
    ]


def minute_rows(start="08:46", count=300):
    first = datetime.fromisoformat("2025-07-23T" + start + ":00+08:00")
    return {"date": "2025-07-23", "bars": [{"timestamp": (first + timedelta(minutes=i)).isoformat(), "open": 1000.0, "high": 1002.0, "low": 998.0, "close": 1000.0, "volume": 10} for i in range(count)]}


class PaperCandidateTests(unittest.TestCase):
    def test_prospective_government_signal_preserves_rule_and_has_no_invented_gap_filter(self):
        strategy={"engine_id":paper.BANK,"parameters":paper.SIGNAL_RULES[paper.BANK],"execution_contract":paper.execution_contract(paper.BANK)}
        config={"engine_id":paper.BANK,"status":"frozen","product":"TMF","session":"day","point_value_twd":10,"cost_points_per_side":6}
        tmf=[{"date":"2025-07-22","contract":"202508","close":20000}]
        inputs=dict(strategy=strategy,config=config,as_of=date(2025,7,23),previous_trading_date=date(2025,7,22),tx_series=daily_rows(),tmf_series=tmf,regime_tags=[{"date":"2025-07-21","direction":"Sideway","volatility":"Normal"}],auxiliary_rows=[{"date":"2025-07-22","net_buy_amount_twd":100}],execution_metadata={"date":"2025-07-23","near_contract":"202508","verified_last_trading_day":"2025-08-20","trading_days_to_last_trading_day":20})
        result=paper.evaluate_daily_open_signal(**inputs)
        self.assertEqual(result["raw_signal"],"long")
        self.assertEqual(result["execution_binding"],{"execution_date":"2025-07-23","contract":"202508"})
        self.assertEqual(result["protective_stop_distance_points"],380)
        self.assertNotIn("opening_gap_guard",result)
        tmf.append({"date":"2025-07-23","contract":"209912","close":1})
        self.assertEqual(paper.evaluate_daily_open_signal(**inputs),result)
        inputs["execution_metadata"]["trading_days_to_last_trading_day"]=3
        self.assertEqual(paper.evaluate_daily_open_signal(**inputs)["raw_signal"],"flat")
        inputs["previous_trading_date"]=date(2025,7,21)
        self.assertEqual(paper.evaluate_daily_open_signal(**inputs)["decision_reason"],"previous_completed_session_missing")

    def test_s3_signal_needs_four_falling_closes_of_one_contract_and_ignores_the_trading_day(self):
        def rows(closes, contracts=None):
            days = ["2025-07-16", "2025-07-17", "2025-07-18", "2025-07-21", "2025-07-22", "2025-07-23"]
            return [{"date": d, "contract": (contracts or ["202508"] * 6)[i], "open": c, "close": c} for i, (d, c) in enumerate(zip(days, closes))]
        decide = lambda tx: paper.causal_signal(paper.STREAK, "2025-07-23", tx, [], [])
        long = decide(rows([20500, 20400, 20300, 20200, 20100, 1]))
        self.assertEqual((long["side"], long["reason"], long["signal_date"]), ("long", "three_lower_tx_closes", "2025-07-22"))
        self.assertEqual(long["signal_closes"], [20400.0, 20300.0, 20200.0, 20100.0])
        # The trading day's own row (close 1 above) never changes the answer.
        self.assertEqual(decide(rows([20500, 20400, 20300, 20200, 20100, 99999])), long)
        self.assertEqual(decide(rows([20500, 20400, 20300, 20300, 20100, 1]))["reason"], "signal_not_triggered")
        self.assertEqual(decide(rows([20500, 20400, 20300, 20250, 20300, 1]))["reason"], "signal_not_triggered")
        self.assertEqual(decide(rows([20500, 20400, 20300, 20200, 20100, 1], ["202507"] * 3 + ["202508"] * 3))["reason"], "signal_contract_changed")
        self.assertEqual(decide(rows([20500, 20400, 20300, 20200, 20100, 1])[3:])["reason"], "signal_history_missing")
        self.assertEqual(decide(rows([20500, 20400, 20300, 20200, float("nan"), 1]))["reason"], "signal_history_invalid")
        self.assertIn("signal_history_invalid", paper.DATA_GAP_REASONS)
        # No Regime gate: an empty or bearish Regime list does not change the answer.
        self.assertEqual(paper.causal_signal(paper.STREAK, "2025-07-23", rows([20500, 20400, 20300, 20200, 20100, 1]), [{"date": "2025-07-21", "direction": "Bear", "volatility": "High"}], []), long)

    def test_prospective_s3_signal_uses_the_shared_rule_and_expiry_guard(self):
        strategy = {"engine_id": paper.STREAK, "parameters": paper.SIGNAL_RULES[paper.STREAK], "execution_contract": paper.execution_contract(paper.STREAK)}
        config = {"engine_id": paper.STREAK, "status": "frozen", "product": "TMF", "session": "day", "point_value_twd": 10, "cost_points_per_side": 6}
        tx = [{"date": d, "contract": "202508", "open": c, "close": c} for d, c in (("2025-07-17", 20400), ("2025-07-18", 20300), ("2025-07-21", 20200), ("2025-07-22", 20100))]
        inputs = dict(strategy=strategy, config=config, as_of=date(2025, 7, 23), previous_trading_date=date(2025, 7, 22), tx_series=tx, tmf_series=[{"date": "2025-07-22", "contract": "202508", "close": 20000}], regime_tags=[], auxiliary_rows=[], execution_metadata={"date": "2025-07-23", "near_contract": "202508", "verified_last_trading_day": "2025-08-20", "trading_days_to_last_trading_day": 20})
        result = paper.evaluate_daily_open_signal(**inputs)
        self.assertEqual((result["raw_signal"], result["decision_reason"]), ("long", "three_lower_tx_closes"))
        self.assertEqual(result["execution_binding"], {"execution_date": "2025-07-23", "contract": "202508"})
        inputs["execution_metadata"] = {**inputs["execution_metadata"], "trading_days_to_last_trading_day": 3}
        self.assertEqual(paper.evaluate_daily_open_signal(**inputs)["decision_reason"], "execution_contract_or_expiry_ineligible")
        changed = {**strategy, "parameters": {**paper.SIGNAL_RULES[paper.STREAK], "consecutive_lower_closes": 2}}
        with self.assertRaises(paper.PaperCandidateError):
            paper.evaluate_daily_open_signal(**{**inputs, "strategy": changed})

    def test_fee_signal_command_uses_frozen_projection_and_prior_completed_date(self):
        strategy = {"engine_id": paper.FEE, "parameters": paper.SIGNAL_RULES[paper.FEE],
                    "execution_contract": paper.execution_contract(paper.FEE)}
        config = {"engine_id": paper.FEE, "status": "frozen", "product": "TMF",
                  "session": "day", "point_value_twd": 10, "cost_points_per_side": 6,
                  "start_date": "2024-07-29", "end_date": "2025-07-23",
                  "signal_data_start_date": "2021-01-04", "auxiliary_start_date": "2021-01-04"}
        begin = date(2024, 1, 1)
        facts = [{"date": (begin + timedelta(days=i)).isoformat(),
                  "unique_security_count": 100, "median_stock_fee_rate": 1.0,
                  "observation_status": "complete", "decision_usable_from": "next_trading_day_only"}
                 for i in range(252)]
        facts.append({**facts[-1], "date": "2025-07-22", "median_stock_fee_rate": 2.0})
        tmf = [{"date": "2025-07-22", "contract": "202508", "close": 20000}]
        path = Path("frozen-fixture.yaml")
        ref = lambda value: (value, path, "a" * 64)
        def expiry(rows, _spec):
            for row in rows:
                row.update(verified_last_trading_day="2025-08-20", trading_days_to_last_trading_day=20)
        bindings = {
            "load_strategy": lambda *_: ref(strategy),
            "load_yaml": lambda *_: ref(config),
            "load_regime_spec": lambda *_: ref({}),
            "load_product_spec": lambda *_: ref({"product": "TMF"}),
            "validate_product_alignment": lambda *_: None,
            "load_market": lambda product, *_: (tmf if product == "TMF" else daily_rows(), []),
            "front_series": lambda rows, *_: rows,
            "term_structure_series": lambda *_: [],
            "apply_contract_expiry_calendar": expiry,
            "load_official_market_calendar": lambda *_: ref({"year": 2025, "scheduled_non_trading_dates": []}),
            "apply_official_future_expiry_calendar": lambda *_: None,
            "tag_regimes": lambda *_: [{"date": "2025-07-21", "direction": "Sideway", "volatility": "Normal"}],
        }
        args = SimpleNamespace(strategy="fee-fixture", version="0.1.0", data="TMF",
                               config=str(path), as_of="2025-07-23", allow_prospective_as_of=False)
        with ExitStack() as stack:
            for name, value in bindings.items():
                stack.enter_context(patch.object(backtest, name, value))
            reader = stack.enter_context(patch.object(backtest.fee_projection, "load", return_value=(facts, [])))
            result, code = backtest.command_signal(args)
            self.assertEqual(code, 0)
            self.assertEqual(result["data"]["signal"]["raw_signal"], "long")
            self.assertEqual(result["data"]["signal"]["execution_binding"]["contract"], "202508")
            self.assertNotIn("opening_gap_guard", result["data"]["signal"])
            self.assertEqual(reader.call_args.kwargs, {"cutoff": date(2025, 7, 22),
                             "required_date": date(2025, 7, 22), "history_start": date(2021, 1, 4)})
            reader.side_effect = ValueError("missing completed date")
            with self.assertRaises(backtest.CliError) as caught:
                backtest.command_signal(args)
            self.assertEqual(caught.exception.error_code, "fee_projection_invalid")

    def test_government_loader_reads_all_batches_in_the_requested_window(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            identity = {"source": "finmind", "dataset": "TaiwanStockGovernmentBankBuySellSupport", "product": "TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT"}
            contract = {**identity, "provider_dataset": "TaiwanStockGovernmentBankBuySell", "scope": "government_bank_all_provider_rows", "aggregation": "sum_all_provider_rows", "current_membership_join": "forbidden", "decision_usable_from": "next_trading_day_only", "provider_request_granularity": "one_calendar_day", "known_provider_missing_dates": backtest.FINMIND_GOVERNMENT_BANK_KNOWN_MISSING_DATES, "historical_revision_risk": "provider_history_may_include_later_corrections", "research_only": True, "qualification_eligible": False, "immutable": True, "read_only": True, "order_effect": "none", "paper_effect": "none", "live_effect": "none", "empty_requested_weekdays": []}
            snapshots = []
            for day in ("2025-01-01", "2025-01-02", "2025-01-03"):
                row = {"date": day, "market": "TAIWAN_MIXED", "scope": "government_bank_all_provider_rows", "observation_status": "complete", "decision_usable_from": "next_trading_day_only", "total_buy_amount_twd": 20, "total_sell_amount_twd": 10, "net_buy_amount_twd": 10, "total_buy_shares": 2, "total_sell_shares": 1, "net_buy_shares": 1, "provider_row_count": 1, "distinct_security_count": 1, "distinct_bank_count": 1}
                data_path = root / (day + ".jsonl")
                data_path.write_text(json.dumps(row) + "\n", encoding="utf-8")
                sha = hashlib.sha256(data_path.read_bytes()).hexdigest()
                manifest_path = root / (day + ".manifest.json")
                manifest_path.write_text(json.dumps({**contract, "sha256": sha, "data_path": str(data_path)}), encoding="utf-8")
                snapshots.append({"requested_start": day, "requested_end": day, "data_path": str(data_path), "data_sha256": sha, "manifest_path": str(manifest_path), "manifest_sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest()})
            (root / "latest-index.json").write_text(json.dumps({**identity, "snapshots": snapshots}), encoding="utf-8")
            with patch.object(backtest, "FINMIND_GOVERNMENT_BANK_SUPPORT_ROOT", root):
                rows, evidence = backtest.load_finmind_government_bank_buy_sell_support(date(2025, 1, 1), date(2025, 1, 3))
                self.assertEqual([row["date"] for row in rows], ["2025-01-01", "2025-01-02", "2025-01-03"])
                self.assertEqual(len(evidence), 3)

    def test_missing_auxiliary_and_regime_are_counted_as_data_gaps(self):
        for engine in (paper.BANK, paper.FEE):
            with self.subTest(engine=engine):
                sample = {"data_start": "2024-07-29", "signal_data_start": "2021-01-04", "auxiliary_start": "2021-01-04", "evaluation_start": "2025-07-23", "evaluation_end": "2025-07-23"}
                hypothesis = {"engine_id": engine, "parameters": paper.SIGNAL_RULES[engine], "market": {"product": "TMF", "session": "day", "signal_product": "TX"}, "execution_contract": paper.execution_contract(engine), "sample_plan": sample, "parameter_search": "forbidden"}
                config = {"engine_id": engine, "product": "TMF", "session": "day", "status": "frozen", "mode": "research", "point_value_twd": 10, "cost_points_per_side": 8, "parameter_search": "forbidden", "start_date": sample["data_start"], "signal_data_start_date": sample["signal_data_start"], "auxiliary_start_date": sample["auxiliary_start"], "evaluation_start_date": sample["evaluation_start"], "evaluation_end_date": sample["evaluation_end"], "end_date": sample["evaluation_end"]}
                tags = [{"date": "2025-07-21", "direction": "Sideway", "volatility": "Normal"}]
                result = paper.evaluate(hypothesis=hypothesis, config=config, tx_series=daily_rows(), tmf_series=daily_rows(), regime_tags=tags, auxiliary_rows=[], tmf_minutes=[])
                self.assertEqual(result["metrics"]["round_trips"], 0)
                self.assertEqual(result["integrity"]["missing_signal_sessions"], 1)
                self.assertEqual(result["period_log"][0]["reason"], "auxiliary_data_missing")
                self.assertEqual(paper.causal_signal(engine, "2025-07-23", daily_rows(), [], [])["reason"], "regime_data_missing")

    def test_invalid_opening_ohlc_cannot_create_a_trade(self):
        minutes = minute_rows(count=30)
        for bar in minutes["bars"]:
            bar.update(high=2000, low=-1, close=1000)
        minutes["bars"][-1]["close"] = 900
        tags = [{"date": "2025-07-22", "direction": "Bear", "volatility": "Normal"}]
        result = paper.causal_signal(paper.BEAR, "2025-07-23", daily_rows(), tags, [], minutes, observed_at=datetime(2025, 7, 23, 9, 16, tzinfo=paper.TAIPEI))
        self.assertEqual(result["side"], "cash")
        self.assertEqual(result["reason"], "opening_window_invalid")

    def test_bounded_snapshot_uses_latest_eligible_end_not_last_download(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / "TMF"
            target.mkdir()
            snapshots = []
            for end, close in [("2025-08-19", 200), ("2025-07-23", 100)]:
                data = target / (end + ".jsonl")
                data.write_text(json.dumps({"date": end, "contract_date": "202509", "trading_session": "position", "close": close}) + "\n")
                digest = hashlib.sha256(data.read_bytes()).hexdigest()
                manifest = target / (end + ".manifest.json")
                manifest.write_text(json.dumps({"source": "finmind", "dataset": "TaiwanFuturesDaily", "product": "TMF", "immutable": True, "sha256": digest, "data_path": str(data)}))
                snapshots.append({"requested_start": "2024-07-29", "requested_end": end, "manifest_path": str(manifest), "manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(), "data_path": str(data), "data_sha256": digest})
            (target / "latest-index.json").write_text(json.dumps({"source": "finmind", "dataset": "TaiwanFuturesDaily", "product": "TMF", "snapshots": snapshots}))
            with patch.object(backtest, "MARKET_ROOT", root):
                rows, _ = backtest.load_bounded_market_snapshot("TMF", date(2024, 7, 29), date(2025, 8, 19))
            self.assertEqual(rows[0]["date"], "2025-08-19")
            self.assertEqual(rows[0]["close"], 200)

    def test_government_rule_keeps_original_regime_lag_and_excludes_future_support(self):
        tags = [{"date": "2025-07-21", "direction": "Sideway", "volatility": "Normal"}, {"date": "2025-07-22", "direction": "Bull", "volatility": "High"}]
        support = [{"date": "2025-07-22", "net_buy_amount_twd": 100}, {"date": "2025-07-23", "net_buy_amount_twd": -999999}]
        result = paper.causal_signal(paper.BANK, "2025-07-23", daily_rows(), tags, support)
        self.assertEqual(result["side"], "long")
        self.assertEqual(result["regime_information_date"], "2025-07-21")
        support[0]["net_buy_amount_twd"] = -1
        self.assertEqual(paper.causal_signal(paper.BANK, "2025-07-23", daily_rows(), tags, support)["side"], "cash")

    def test_bear_needs_only_the_completed_opening_window_and_ignores_later_prices(self):
        tags = [{"date": "2025-07-22", "direction": "Bear", "volatility": "Normal"}]
        minutes = minute_rows(count=30)
        minutes["bars"][-1].update(low=990, close=992)
        after = datetime(2025, 7, 23, 9, 16, tzinfo=paper.TAIPEI)
        before = after - timedelta(minutes=2)
        result = paper.causal_signal(paper.BEAR, "2025-07-23", daily_rows(), tags, [], minutes, observed_at=after)
        self.assertEqual(result["side"], "short")
        self.assertEqual(result["signal_date"], "2025-07-23")
        self.assertEqual(paper.causal_signal(paper.BEAR, "2025-07-23", daily_rows(), tags, [], minutes, observed_at=before)["side"], "cash")
        with_future = deepcopy(minutes)
        with_future["bars"].append({**minutes["bars"][-1], "timestamp": "2025-07-23T09:16:00+08:00", "high": 999999, "low": 1, "close": 99999})
        self.assertEqual(paper.causal_signal(paper.BEAR, "2025-07-23", daily_rows(), tags, [], with_future, observed_at=after), result)
        minutes["bars"].pop()
        self.assertEqual(paper.causal_signal(paper.BEAR, "2025-07-23", daily_rows(), tags, [], minutes, observed_at=after)["reason"], "opening_window_incomplete")

    def test_fee_threshold_uses_only_prior_eligible_observations(self):
        begin = date(2025, 1, 1)
        rows = [{"date": (begin + timedelta(days=i)).isoformat(), "unique_security_count": 100, "median_stock_fee_rate": 1.0, "observation_status": "complete", "decision_usable_from": "next_trading_day_only"} for i in range(126)]
        rows += [{**rows[-1], "date": "2025-07-22", "median_stock_fee_rate": 2.0}, {**rows[-1], "date": "2025-07-24", "median_stock_fee_rate": 99999}]
        tags = [{"date": "2025-07-21", "direction": "Sideway", "volatility": "Low"}]
        self.assertEqual(paper.causal_signal(paper.FEE, "2025-07-23", daily_rows(), tags, rows)["side"], "long")
        rows[-2]["median_stock_fee_rate"] = 0.5
        self.assertEqual(paper.causal_signal(paper.FEE, "2025-07-23", daily_rows(), tags, rows)["side"], "cash")

    def test_tmf_execution_uses_post_entry_bar_and_does_not_clip_gap_loss(self):
        minutes = minute_rows()
        for bar in minutes["bars"]:
            if "T09:16:" in bar["timestamp"]:
                bar.update(open=9000, high=9002, low=8998, close=9000)
        contract = strategy_api.ExecutionContract.from_mapping(paper.execution_contract(paper.BEAR))
        result = strategy_api.day_flat_fixed_stop_fill("2025-07-23", minutes, "short", contract, 8, point_value_twd=10)
        self.assertEqual(result["entry_price"], 1000)
        self.assertEqual(result["entry_source_bar_label"], "09:17")
        self.assertEqual(result["net_pnl_points"], -16)
        for bar in minutes["bars"]:
            if "T09:18:" in bar["timestamp"]:
                bar.update(open=1500, high=1502, low=1498, close=1500)
        stopped = strategy_api.day_flat_fixed_stop_fill("2025-07-23", minutes, "short", contract, 8, point_value_twd=10)
        self.assertEqual(stopped["exit_price"], 1500)
        self.assertEqual(stopped["planned_loss_overrun_twd"], 1200)
        self.assertEqual(stopped["exit_reason"], "protective_stop")

    def test_missing_tmf_execution_minutes_are_not_imputed(self):
        minutes = minute_rows()
        minutes["bars"] = [bar for bar in minutes["bars"] if "T11:00:" not in bar["timestamp"]]
        self.assertIsNone(strategy_api.day_flat_fixed_stop_fill("2025-07-23", minutes, "long", strategy_api.ExecutionContract.from_mapping(paper.execution_contract(paper.BANK)), 8, point_value_twd=10))

    def test_frozen_subject_rejects_different_signal_or_execution_assumptions(self):
        hypothesis = {"engine_id": paper.BANK, "parameters": paper.SIGNAL_RULES[paper.BANK], "market": {"product": "TMF", "session": "day", "signal_product": "TX"}, "execution_contract": paper.execution_contract(paper.BANK), "sample_plan": {"data_start": "2024-07-29", "evaluation_start": "2024-07-30", "evaluation_end": "2025-07-23"}}
        config = {"engine_id": paper.BANK, "product": "TMF", "session": "day", "status": "frozen", "mode": "research", "point_value_twd": 10, "cost_points_per_side": 8, "parameter_search": "forbidden", "start_date": "2024-07-29", "evaluation_start_date": "2024-07-30", "evaluation_end_date": "2025-07-23", "end_date": "2025-07-23"}
        hypothesis["parameter_search"] = "forbidden"
        hypothesis["sample_plan"].update(signal_data_start="2021-01-04", auxiliary_start="2021-06-30")
        config.update(signal_data_start_date="2021-01-04", auxiliary_start_date="2021-06-30")
        paper.validate_subject(hypothesis, config)
        changed = deepcopy(hypothesis)
        changed["parameters"]["regime_lag_trading_days"] = 1
        with self.assertRaises(paper.PaperCandidateError):
            paper.validate_subject(changed, config)
        changed = deepcopy(hypothesis)
        changed["execution_contract"]["protective_stop_points"] = 400
        with self.assertRaises(paper.PaperCandidateError):
            paper.validate_subject(changed, config)


if __name__ == "__main__":
    unittest.main()
