import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
SPEC=importlib.util.spec_from_file_location("check_paper",ROOT/"scripts/check-paper.py")
check=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check)


class PaperBatchCollectorTests(unittest.TestCase):
    def test_old_or_incomplete_green_batch_is_rejected(self):
        text = 'PAPER_VALIDATION_PLAN ["cash_full_day"]\nPAPER_VALIDATION_CASE {"scenario_id":"cash_full_day","status":"passed"}\n'
        result=check.parse_replay(text,0,check.REQUIRED_SCENARIOS)
        self.assertEqual(result["reason"],"required_scenario_inventory_mismatch")

    def test_reports_failed_and_unrun_cases_without_losing_independent_success(self):
        text='PAPER_VALIDATION_PLAN ["first","second","last"]\n'
        text+='PAPER_VALIDATION_CASE '+json.dumps({"scenario_id":"first","status":"failed"})+'\n'
        text+='PAPER_VALIDATION_CASE '+json.dumps({"scenario_id":"second","status":"passed"})+'\n'
        result=check.parse_replay(text,1)
        self.assertEqual([case["status"] for case in result["scenarios"]],["failed","passed","not_run"])
        self.assertEqual(result["scenarios"][2]["reason"],"batch_interrupted_before_scenario")

    def test_rejects_invalid_plans_and_cases_as_results(self):
        for text in ('PAPER_VALIDATION_PLAN [{}]\n','PAPER_VALIDATION_PLAN "wrong"\n','PAPER_VALIDATION_PLAN ["a","a"]\n',
                     '{"Output":null}\n','{"Action":"pass","Test":null}\n','{"Action":{},"Output":"x"}\n',
                     'PAPER_VALIDATION_PLAN ["a"]\nPAPER_VALIDATION_CASE []\n',
                     'PAPER_VALIDATION_PLAN ["a"]\nPAPER_VALIDATION_CASE {"scenario_id":"a","status":{}}\n'):
            with self.subTest(text=text):
                self.assertEqual(check.parse_replay(text,0)["status"],"failed")

    def test_test_process_failure_overrides_a_passed_payload(self):
        output=[{"Output":'PAPER_VALIDATION_PLAN ["a"]\n'},
                {"Output":'PAPER_VALIDATION_CASE {"scenario_id":"a","status":"passed"}\n'},
                {"Action":"fail","Test":"TestPortfolioValidationBatch/a"}]
        result=check.parse_replay('\n'.join(map(json.dumps,output)),1)
        self.assertEqual(result["scenarios"][0]["status"],"failed")

    def test_invalid_first_group_does_not_prevent_later_groups(self):
        outputs=[subprocess.CompletedProcess([],0,'PAPER_VALIDATION_PLAN [{}]\n',''),
                 subprocess.CompletedProcess([],0,'','Ran 3 tests\nOK\n'),
                 subprocess.CompletedProcess([],0,'','Ran 2 tests\nOK\n')]
        stream=io.StringIO()
        with patch.object(sys,"argv",["check-paper.py","--json"]),patch.object(check.subprocess,"run",side_effect=outputs) as run,contextlib.redirect_stdout(stream):
            code=check.main()
        self.assertEqual(code,1)
        self.assertEqual(run.call_count,3)
        result=json.loads(stream.getvalue())
        self.assertEqual([group["status"] for group in result["groups"]],["failed","passed","passed"])
        self.assertEqual(result["real_dependencies"],"not_observed")

    def test_skipped_required_linux_checks_are_not_passed(self):
        with patch.object(check.subprocess,"run",return_value=subprocess.CompletedProcess([],0,'','Ran 4 tests\nOK (skipped=4)')):
            result=check.run_group("worker",["python"])
        self.assertEqual(result["status"],"not_run")
        self.assertEqual(result["reason"],"required_linux_tests_skipped")

    def test_group_removes_external_capabilities(self):
        with patch.dict(check.os.environ,{"AWS_ACCESS_KEY_ID":"fixture","SHIOAJI_API_KEY":"fixture","OPENAI_API_KEY":"fixture","AIQL_HOST_TOOL_SOCKET":"fixture"}),patch.object(check.subprocess,"run",return_value=subprocess.CompletedProcess([],0,'','Ran 1 test\nOK')) as run:
            check.run_group("fixture",["python"])
        environment=run.call_args.kwargs["env"]
        self.assertFalse(any(key.startswith(("AWS_","SHIOAJI_","OPENAI_")) for key in environment))
        self.assertNotIn("AIQL_HOST_TOOL_SOCKET",environment)

    def test_empty_or_zero_test_group_cannot_pass(self):
        for output,reason in (("","test_summary_missing"),("OK","test_summary_missing"),("Ran 0 tests\nOK","no_tests_executed")):
            with self.subTest(output=output),patch.object(check.subprocess,"run",return_value=subprocess.CompletedProcess([],0,'',output)):
                result=check.run_group("fixture",["python"])
                self.assertEqual(result["status"],"not_run")
                self.assertEqual(result["reason"],reason)


if __name__=="__main__":unittest.main()
