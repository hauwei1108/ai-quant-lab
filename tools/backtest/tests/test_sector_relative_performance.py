from argparse import Namespace
import importlib.util
from pathlib import Path
import unittest
P=Path(__file__).resolve().parents[1]/"bin/backtest.py"; S=importlib.util.spec_from_file_location("sector_run",P); B=importlib.util.module_from_spec(S); S.loader.exec_module(B)
class SectorRelativePerformanceTests(unittest.TestCase):
    def test_health_and_binding(self):
        h,c=B.command_health(Namespace()); e="tx-twse-sector-relative-strength-sideway-reversal-intraday"; self.assertEqual(c,0); self.assertIn(e,h["data"]["supported_strategies"]); self.assertNotIn(e,h["data"]["coverage_only_engines"])
        self.assertIn("tmf-twse-sector-relative-strength-sideway-reversal-intraday",h["data"]["supported_strategies"])
        attributes=(Path(__file__).resolve().parents[3]/".gitattributes").read_text(encoding="utf-8")
        self.assertIn("workspace/research/cycles/research-20260824-twse-sector-relative-strength-ai-era/coverage/ai-era-pre-holdout-coverage.json -text -diff",attributes)
        root=Path(__file__).resolve().parents[3]/"workspace/research/cycles/research-20260831-rejected-strategy-reassessment"; hyp,_,_=B.load_yaml(str(root/"hypotheses/sector-relative-exploratory-reassessment-0.1.0.yaml"),"H"); cfg,_,_=B.load_yaml(str(root/"configs/sector-relative-baseline.yaml"),"C"); binding,evidence=B.load_sector_relative_coverage_binding(hyp,cfg); self.assertEqual(binding["eligible_total_events"],61); self.assertEqual(len(evidence),3)
        holdout,_,_=B.load_yaml(str(root/"configs/sector-relative-final-holdout-baseline.yaml"),"Holdout"); binding,_=B.load_sector_relative_coverage_binding(hyp,holdout); self.assertEqual(binding["evidence_use"],"exploratory_performance_screen_only")
if __name__=="__main__": unittest.main()
