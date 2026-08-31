from argparse import Namespace
import importlib.util
from pathlib import Path
import unittest


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "backtest.py"
SPEC = importlib.util.spec_from_file_location("opening_countermove_backtest_cli", MODULE_PATH)
BACKTEST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BACKTEST)


class OpeningCountermovePerformanceTests(unittest.TestCase):
    def test_health_and_binding_expose_bounded_bull_screen_only(self):
        health, code = BACKTEST.command_health(Namespace())
        engine = "tx-regime-opening-countermove-failure-intraday"
        self.assertEqual(code, 0)
        self.assertIn(engine, health["data"]["supported_strategies"])
        self.assertNotIn(engine, health["data"]["coverage_only_engines"])

        root = Path(__file__).resolve().parents[3]
        cycle = root / "workspace/research/cycles/research-20260831-rejected-strategy-reassessment"
        hypothesis, hypothesis_path, hypothesis_hash = BACKTEST.load_yaml(
            str(cycle / "hypotheses/bull-opening-countermove-exploratory-reassessment-0.1.0.yaml"),
            "Research Hypothesis",
        )
        config, _, _ = BACKTEST.load_yaml(
            str(cycle / "configs/bull-opening-countermove-baseline.yaml"),
            "Backtest Config",
        )
        binding, evidence = BACKTEST.load_opening_countermove_coverage_binding(
            hypothesis, hypothesis_path, hypothesis_hash, config
        )
        self.assertEqual(binding["eligible_total_events"], 48)
        self.assertEqual(binding["recent_window_event_counts"], {"recent_oos_1": 5, "recent_oos_2": 43})
        self.assertEqual(binding["evidence_use"], "exploratory_performance_screen_only")
        self.assertEqual(len(evidence), 4)


if __name__ == "__main__":
    unittest.main()
