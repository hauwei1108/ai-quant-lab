import hashlib
import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

from tools.backtest.tests.test_backtest_cli import BACKTEST
from tools.backtest.tests.test_trial_history import run


class TrialHistoryCliTests(unittest.TestCase):
    def test_formal_strategy_import_and_readiness_use_verified_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runs = root / "runs"
            runs.mkdir()
            source = root / "strategies/library/registered-strategy/0.1.0.yaml"
            source.parent.mkdir(parents=True)
            candidate = {"strategy_id": "registered-strategy", "version": "0.1.0", "research_lineage": {"family_id": "registered-family"}}
            source.write_text(json.dumps({"candidate": candidate}), encoding="utf-8")
            value = run()
            value.update(strategy_id=candidate["strategy_id"], subject_type="formal_strategy", evidence=[{"type": "formal_strategy", "path": "/opt/aiql/strategies/library/registered-strategy/0.1.0.yaml", "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}])
            (runs / (value["run_id"] + ".json")).write_text(json.dumps(value), encoding="utf-8")
            args = Namespace(trial_ledger=str(root / "research-trials.sqlite3"), import_existing=True, dry_run=False, run=None, as_of=None)
            with patch.multiple(BACKTEST, ROOT=root, RUN_ROOT=runs):
                result, code = BACKTEST.command_trial_history(args)
                self.assertEqual(code, 0)
                self.assertEqual(result["data"]["imported_runs"], [value["run_id"]])
                inventory = BACKTEST.readiness_trial_inventory(args, value, "2026-09-07T00:00:00+08:00")
                self.assertEqual(inventory["family_id"], "registered-family")
                self.assertEqual(len(inventory["comparable_runs"]), 1)
                source.write_text("{}", encoding="utf-8")
                with self.assertRaises(BACKTEST.CliError):
                    BACKTEST.readiness_trial_inventory(args, value, "2026-09-07T00:00:00+08:00")

    def test_hypothesis_import_and_query_do_not_require_library_or_run_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);runs=root/"runs";runs.mkdir()
            hypothesis=root/"workspace/research/cycles/history-test/hypothesis.yaml"
            hypothesis.parent.mkdir(parents=True)
            subject={"hypothesis_id":"unregistered-hypothesis","version":"0.1.0","research_lineage":{"family_id":"hypothesis-family"}}
            hypothesis.write_text(json.dumps(subject),encoding="utf-8")
            value=run();value.update(strategy_id=subject["hypothesis_id"],subject_type="research_hypothesis",evidence=[{"type":"research_hypothesis","path":"/opt/aiql/workspace/research/cycles/history-test/hypothesis.yaml","sha256":hashlib.sha256(hypothesis.read_bytes()).hexdigest()}])
            path=runs/(value["run_id"]+".json");path.write_text(json.dumps(value),encoding="utf-8")
            args=Namespace(trial_ledger=str(root/"research-trials.sqlite3"),import_existing=True,dry_run=False,run=None,as_of=None)
            with patch.multiple(BACKTEST,ROOT=root,RUN_ROOT=runs):
                result,code=BACKTEST.command_trial_history(args)
                self.assertEqual(code,0);self.assertEqual(result["data"]["imported_runs"],[value["run_id"]])
                path.unlink();hypothesis.unlink()
                args.import_existing=False;args.run=value["run_id"];args.as_of="2026-09-07T00:00:00+08:00"
                result,code=BACKTEST.command_trial_history(args)
                self.assertEqual(result["data"]["family_id"],"hypothesis-family")
                self.assertEqual(len(result["data"]["comparable_runs"]),1)
                self.assertEqual(BACKTEST.original_trial_creation(args,value["run_id"],"2027-01-01T00:00:00+08:00"),value["created_at"])
