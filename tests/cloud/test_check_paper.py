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


class CalendarCoverageTests(unittest.TestCase):
    def test_warns_inside_sixty_days_and_reports_a_missing_year(self):
        from datetime import date
        # The 2027 calendar continues the 2026 one, so late 2026 is covered through 2027-12-31.
        far=check.calendar_coverage(date(2026,11,15))
        self.assertEqual((far["calendar"],far["known_through"]),("taifex-2027.json","2027-12-31"))
        self.assertEqual(far["days_remaining"],411)
        self.assertNotIn("warning",far)
        far=check.calendar_coverage(date(2027,10,21))
        self.assertEqual(far["days_remaining"],71)
        self.assertNotIn("warning",far)
        near=check.calendar_coverage(date(2027,11,15))
        self.assertEqual(near["days_remaining"],46)
        self.assertEqual(near["warning"],"calendar_known_through_within_60_days")
        missing=check.calendar_coverage(date(2028,1,3))
        self.assertEqual(missing["status"],"missing")
        self.assertEqual(missing["warning"],"calendar_for_current_year_unavailable")


class PaperBatchCollectorTests(unittest.TestCase):
    def test_native_named_safety_tests_must_actually_run_and_pass(self):
        for json_mode in (False,True):
            for last in ("pass","fail","skip","not_run"):
                with self.subTest(json_mode=json_mode,last=last):
                    lines=[]
                    for index,name in enumerate(check.NATIVE_REQUIRED_TESTS):
                        verdict=last if index==len(check.NATIVE_REQUIRED_TESTS)-1 else "pass"
                        if verdict=="not_run":continue
                        lines.append(json.dumps({"Action":verdict,"Test":name}) if json_mode else f"--- {verdict.upper()}: {name} (0.01s)")
                    got=check.native_test_verdicts("\n".join(lines))
                    self.assertEqual(got[check.NATIVE_REQUIRED_TESTS[-1]],last)

    def test_old_green_native_batch_cannot_hide_missing_safety_or_risk_proof(self):
        for missing in ('TestPortfolioCloseAllCLI','TestPortfolioRiskRejectionCLI'):
            with self.subTest(missing=missing):
                output='PAPER_VALIDATION_PLAN '+json.dumps(check.REQUIRED_SCENARIOS)+'\n'
                output+='\n'.join('PAPER_VALIDATION_CASE '+json.dumps({'scenario_id':name,'status':'passed'}) for name in check.REQUIRED_SCENARIOS)+'\n'
                output+='\n'.join(f'--- PASS: {name} (0.01s)' for name in check.NATIVE_REQUIRED_TESTS if name!=missing)
                with patch.object(check.subprocess,'run',return_value=subprocess.CompletedProcess([],0,output,'')):
                    result=check.run_group('portfolio_lifecycle',['fixture'],replay=True)
                self.assertEqual(result['reason'],'native_test_failed_or_not_run')
                self.assertEqual(result['required_tests'][missing],'not_run')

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
                 subprocess.CompletedProcess([],0,'\n'.join(json.dumps({'Action':'pass','Test':name}) for name in check.HOST_TESTS),''),
                 subprocess.CompletedProcess([],0,'','Ran 5 tests\nOK\n')]
        stream=io.StringIO()
        with patch.object(sys,"argv",["check-paper.py","--json"]),patch.object(check.subprocess,"run",side_effect=outputs) as run,contextlib.redirect_stdout(stream):
            code=check.main()
        self.assertEqual(code,1)
        self.assertEqual(run.call_count,4)
        result=json.loads(stream.getvalue())
        self.assertEqual([group["status"] for group in result["groups"]],["failed","passed","passed","passed"])
        self.assertEqual(result["groups"][3]["group"],"host_layer")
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
