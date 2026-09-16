from copy import deepcopy
from datetime import date, datetime, time, timedelta
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools.backtest.lib import tmf_paper_candidates as paper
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
        contract = paper.execution_contract(paper.BEAR)
        result = paper._fill("2025-07-23", minutes, "short", contract, 8)
        self.assertEqual(result["entry_price"], 1000)
        self.assertEqual(result["entry_source_bar_label"], "09:17")
        self.assertEqual(result["net_pnl_points"], -16)
        for bar in minutes["bars"]:
            if "T09:18:" in bar["timestamp"]:
                bar.update(open=1500, high=1502, low=1498, close=1500)
        stopped = paper._fill("2025-07-23", minutes, "short", contract, 8)
        self.assertEqual(stopped["exit_price"], 1500)
        self.assertEqual(stopped["planned_loss_overrun_twd"], 1200)
        self.assertEqual(stopped["exit_reason"], "protective_stop")

    def test_missing_tmf_execution_minutes_are_not_imputed(self):
        minutes = minute_rows()
        minutes["bars"] = [bar for bar in minutes["bars"] if "T11:00:" not in bar["timestamp"]]
        self.assertIsNone(paper._fill("2025-07-23", minutes, "long", paper.execution_contract(paper.BANK), 8))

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
