from argparse import Namespace
import importlib.util
from pathlib import Path
import unittest

MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "backtest.py"
SPEC = importlib.util.spec_from_file_location("government_bank_run", MODULE_PATH)
BACKTEST = importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(BACKTEST)

class GovernmentBankSupportPerformanceTests(unittest.TestCase):
    def test_health_and_binding_expose_exploratory_run(self):
        health, code = BACKTEST.command_health(Namespace()); engine = "tx-taiwan-government-bank-support-sideway-rebound-intraday"
        self.assertEqual(code, 0); self.assertIn(engine, health["data"]["supported_strategies"]); self.assertNotIn(engine, health["data"]["coverage_only_engines"])
        root = Path(__file__).resolve().parents[3]; cycle = root / "workspace/research/cycles/research-20260831-rejected-strategy-reassessment"
        hypothesis, _, _ = BACKTEST.load_yaml(str(cycle / "hypotheses/government-bank-support-exploratory-reassessment-0.1.0.yaml"), "Hypothesis")
        config, _, _ = BACKTEST.load_yaml(str(cycle / "configs/government-bank-support-baseline.yaml"), "Config")
        binding, evidence = BACKTEST.load_government_bank_coverage_binding(hypothesis, config)
        self.assertEqual(binding["eligible_total_events"], 61); self.assertEqual(binding["recent_window_event_counts"], {"recent_oos_1": 13, "recent_oos_2": 48}); self.assertEqual(len(evidence), 3)
        holdout,_,_=BACKTEST.load_yaml(str(cycle / "configs/government-bank-final-holdout-baseline.yaml"),"Holdout"); binding,_=BACKTEST.load_government_bank_coverage_binding(hypothesis,holdout); self.assertEqual(binding["decision"],"coverage_insufficient")

if __name__ == "__main__": unittest.main()
