from argparse import Namespace
from datetime import date, datetime, timedelta, timezone
import importlib.util
from pathlib import Path
import unittest
from tools.backtest.lib.sector_leadership_intraday import evaluate_sector_relative_reversal_signal, _relative_minute_exit, SectorLeadershipIntradayError
P=Path(__file__).resolve().parents[1]/"bin/backtest.py"; S=importlib.util.spec_from_file_location("sector_run",P); B=importlib.util.module_from_spec(S); S.loader.exec_module(B)
class SectorRelativePerformanceTests(unittest.TestCase):
    def test_early_exit_excludes_later_prices_and_keeps_causal_stops(self):
        start=datetime(2026,8,14,8,46,tzinfo=timezone(timedelta(hours=8)))
        bars=[{"timestamp":(start+timedelta(minutes=i)).isoformat(),"open":20000.0,"high":20010.0,"low":19990.0,"close":20000.0} for i in range(300)]
        daily={"date":"2026-08-14","open":20000.0,"close":20000.0,"high":20500.0,"low":19500.0}
        for i,bar in enumerate(bars):
            if "T13:43:" in bar["timestamp"]: bar["high"]=20500;bar["low"]=19500
        self.assertEqual(_relative_minute_exit(daily,bars,1,"13:43"),(20000.0,False))
        self.assertEqual(_relative_minute_exit(daily,bars,1,"13:45"),(19620.0,True))
        self.assertEqual(_relative_minute_exit(daily,bars,-1,"13:45"),(20380.0,True))
        bars[50].update(open=19590.0,low=19580.0,high=19600.0,close=19595.0)
        self.assertEqual(_relative_minute_exit(daily,bars,1,"13:43"),(19590.0,True))
        with self.assertRaises(SectorLeadershipIntradayError): _relative_minute_exit(daily,bars[:-1],1,"13:43")
        self.assertEqual(_relative_minute_exit({**daily,"close":20002},bars,1,"13:43"),(19590.0,True))
        with self.assertRaises(SectorLeadershipIntradayError): _relative_minute_exit({**daily,"open":20001},bars,1,"13:43")
        with self.assertRaises(SectorLeadershipIntradayError): _relative_minute_exit(daily,bars,1,"13:41")
        boundary_bars=[{**bar,"open":20000.0,"high":20010.0,"low":19621.0,"close":20000.0} for bar in bars]
        with self.assertRaises(SectorLeadershipIntradayError): _relative_minute_exit({**daily,"high":20010.0,"low":19620.0},boundary_bars,1,"13:43")

    def test_health_and_binding(self):
        h,c=B.command_health(Namespace()); e="tx-twse-sector-relative-strength-sideway-reversal-intraday"; self.assertEqual(c,0); self.assertIn(e,h["data"]["supported_strategies"]); self.assertNotIn(e,h["data"]["coverage_only_engines"])
        self.assertIn("tmf-twse-sector-relative-strength-sideway-reversal-intraday",h["data"]["supported_strategies"])
        attributes=(Path(__file__).resolve().parents[3]/".gitattributes").read_text(encoding="utf-8")
        self.assertIn("workspace/research/cycles/research-20260824-twse-sector-relative-strength-ai-era/coverage/ai-era-pre-holdout-coverage.json -text -diff",attributes)
        root=Path(__file__).resolve().parents[3]/"workspace/research/cycles/research-20260831-rejected-strategy-reassessment"; hyp,_,_=B.load_yaml(str(root/"hypotheses/sector-relative-exploratory-reassessment-0.1.0.yaml"),"H"); cfg,_,_=B.load_yaml(str(root/"configs/sector-relative-baseline.yaml"),"C"); binding,evidence=B.load_sector_relative_coverage_binding(hyp,cfg); self.assertEqual(binding["eligible_total_events"],61); self.assertEqual(len(evidence),3)
        holdout,_,_=B.load_yaml(str(root/"configs/sector-relative-final-holdout-baseline.yaml"),"Holdout"); binding,_=B.load_sector_relative_coverage_binding(hyp,holdout); self.assertEqual(binding["evidence_use"],"exploratory_performance_screen_only")

    def test_provisional_signal_uses_only_completed_sector_and_prior_tx_regime(self):
        first=date(2025,1,1); sector=[]
        for index in range(254):
            day=first+timedelta(days=index)
            sector.append({"date":day.isoformat(),"electronic_total_return_index":99.0 if index==253 else 100.0,"financial_insurance_total_return_index":100.0})
        signal_day=first+timedelta(days=253); execution_day=signal_day+timedelta(days=1)
        series=[{"date":signal_day.isoformat(),"contract":"202612","close":100.0,"trading_days_to_last_trading_day":20}]
        tx_series=[{"date":(signal_day-timedelta(days=1)).isoformat()}]
        tags=[{"direction":"Sideway","volatility":"Normal"}]
        parameters={"source_product":"TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN","source_dataset":"TwseSectorTotalReturn","electronic_field":"electronic_total_return_index","financial_field":"financial_insurance_total_return_index","signal_field":"electronic_return_minus_financial_return","reference_observations":252,"lower_percentile":0.20,"upper_percentile":0.80,"threshold_comparison":"strict","quantile_method":"nearest_rank","reference_excludes_current":True,"minimum_trading_days_to_expiry":3,"maximum_calendar_gap_days":4,"maximum_round_trips_per_day":1,"end_of_day_flat":True,"protective_stop_points":380,"maximum_directional_gap_return":0.10}
        strategy={"strategy_id":"tmf-sector-relative-sideway-reversal-provisional","engine_id":"tmf-twse-sector-relative-strength-sideway-reversal-intraday","parameters":parameters}
        config={"status":"frozen","mode":"research","purpose":"tmf_provisional_transfer","product":"TMF","session":"day","protective_stop_points":380,"cost_points_per_side":6}
        signal=evaluate_sector_relative_reversal_signal(series,sector,tx_series,tags,config,strategy,execution_day)
        self.assertEqual(signal["raw_signal"],"long")
        self.assertEqual(signal["protective_stop_distance_points"],380)
        self.assertEqual(signal["opening_gap_guard"]["contract"],"202612")
        self.assertFalse(signal["uses_execution_day_close"])
        future=[*sector,{"date":(execution_day+timedelta(days=1)).isoformat(),"electronic_total_return_index":1000.0,"financial_insurance_total_return_index":1.0}]
        self.assertEqual(evaluate_sector_relative_reversal_signal(series,future,tx_series,tags,config,strategy,execution_day),signal)
        self.assertEqual(evaluate_sector_relative_reversal_signal(series,sector,tx_series,[{"direction":"Bull","volatility":"Normal"}],config,strategy,execution_day)["raw_signal"],"flat")
if __name__=="__main__": unittest.main()
