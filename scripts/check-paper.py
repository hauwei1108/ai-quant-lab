#!/usr/bin/env python3
"""Run every independent Paper validation group and print one truthful result.

No AWS, Broker, Risk or scheduler operation is dispatched by this local command.
Linux/CI runs the complete batch, including the Go Host control and adapter tests
and the local host layer (an image named by its local ID, no registry, and a Host
control bundle for linux/amd64 and linux/arm64).
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
PLAN = "PAPER_VALIDATION_PLAN "
CASE = "PAPER_VALIDATION_CASE "
NATIVE_REQUIRED_TESTS = ("TestPortfolioValidationBatch", "TestRehearsedPremarketEnterKeepsTheCanonicalDatabase", "TestPortfolioCloseAllCLI", "TestPortfolioRiskRejectionCLI")
REPLAY_TESTS = "^(" + "|".join(NATIVE_REQUIRED_TESTS) + ")$"

HOST_TESTS = ("TestTickRetainsLateCloseAndPostPollCatchup", "TestFileLockerLinuxInheritedDescriptors", "TestExecRunnerLinuxTimeoutKillsGroupAndReleasesLocks", "TestRuntimeCommandRetainsEveryUnknownTerminalAndTargetsCapturedID", "TestRecoveryResumeUsesInjectedClockAcrossRealSQLiteWakeReceipt")

REQUIRED_SCENARIOS = ('cash_full_day', 'normal_long', 'normal_short', 'snapshot_timeout_recovers', 'snapshot_timeout_stops', 'fill_ack_lost_restart', 'unknown_position_contract', 'stale_snapshot', 'context_expired', 'expired_program_held_close', 'expired_program_pending_close', 'late_day_finalize', 'late_day_finalize_unavailable', 'protective_stop', 'primary_close_failure_backup', 'missing_ledger_position', 'missing_ledger_active_order', 'missing_ledger_unknown_order', 'flat_ledger_position', 'flat_ledger_active_order', 'flat_ledger_unknown_order', 'cancelled_exit_recovery', 'cancelled_exit_recovery_cancelled', 'cancelled_exit_account_mismatch', 'cancelled_exit_active_order', 'contradictory_fill_recovery', 'accepted_enter_buy', 'accepted_enter_sell', 'sqlite_failure_authorized_order_intent', 'sqlite_failure_confirmed_open', 'next_day_readiness')


def parse_replay(output, exit_code, required=None):
    if not isinstance(output,str):
        return {"status":"failed","reason":"invalid_batch_output","scenarios":[]}
    planned, cases, verdicts = [], {}, {}
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            event = {}
        text = event.get("Output",line) if isinstance(event,dict) else line
        if not isinstance(text,str) or isinstance(event,dict) and (not isinstance(event.get("Action",""),str) or not isinstance(event.get("Test",""),str)):
            return {"status":"failed","reason":"invalid_batch_output","scenarios":[]}
        if isinstance(event,dict) and event.get("Action") in {"pass","fail","skip"}:
            name=event.get("Test","").split("/",1)
            if len(name)==2:
                verdicts[name[1]]=event["Action"]
        try:
            if text.startswith(PLAN):
                planned=json.loads(text[len(PLAN):])
                if not isinstance(planned,list) or not planned or any(not isinstance(name,str) or re.fullmatch(r"[a-z0-9_]+",name) is None for name in planned) or len(set(planned))!=len(planned):
                    raise ValueError("invalid plan")
            elif text.startswith(CASE):
                case=json.loads(text[len(CASE):])
                if not isinstance(case,dict) or not isinstance(case.get("scenario_id"),str) or case.get("status") not in {"passed","failed","not_run"} or case["scenario_id"] in cases:
                    raise ValueError("invalid case")
                cases[case["scenario_id"]]=case
        except (json.JSONDecodeError,KeyError,TypeError,ValueError):
            return {"status":"failed","reason":"invalid_batch_output","scenarios":[]}
    if not planned:
        return {"status":"failed","reason":"batch_did_not_start","scenarios":[]}
    if required is not None and set(planned) != set(required):
        return {"status":"failed","reason":"required_scenario_inventory_mismatch","scenarios":[]}
    if set(cases)-set(planned):
        return {"status":"failed","reason":"unexpected_scenario_output","scenarios":[]}
    results=[]
    for name in planned:
        case=cases.get(name,{"scenario_id":name,"status":"not_run","reason":"batch_interrupted_before_scenario"})
        verdict=verdicts.get(name)
        if verdict=="fail": case={**case,"status":"failed","reason":"scenario_assertion_failed"}
        if verdict=="skip": case={**case,"status":"not_run","reason":"required_scenario_skipped"}
        if case.get("status")=="passed" and verdict not in {None,"pass"}:
            case={**case,"status":"failed","reason":"inconsistent_test_result"}
        results.append(case)
    passed=exit_code==0 and all(case.get("status")=="passed" for case in results)
    return {"status":"passed" if passed else "failed","reason":"" if passed else "one_or_more_scenarios_failed_or_not_run","scenarios":results}


def parse_host(output, exit_code):
    verdicts = {}
    for line in output.splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict) and row.get("Test") in HOST_TESTS and row.get("Action") in {"pass", "fail", "skip"}:
            verdicts[row["Test"]] = row["Action"]
    passed = exit_code == 0 and all(verdicts.get(name) == "pass" for name in HOST_TESTS)
    return {"status": "passed" if passed else "failed", "reason": "" if passed else "host_test_failed_or_not_run", "tests": verdicts}


def native_test_verdicts(output):
    verdicts = {}
    for line in output.splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            row = {}
        name, verdict = "", ""
        if isinstance(row, dict) and row.get("Action") in {"pass", "fail", "skip"}:
            name, verdict = row.get("Test"), row["Action"]
        else:
            match = re.match(r"^--- (PASS|FAIL|SKIP): (Test[A-Za-z0-9_]+) \(", line)
            if match:
                verdict, name = match[1].lower(), match[2]
        if name in NATIVE_REQUIRED_TESTS and verdicts.get(name) not in {"fail", "skip"}:
            verdicts[name] = verdict
    return {name: verdicts.get(name, "not_run") for name in NATIVE_REQUIRED_TESTS}


CALENDAR_WARNING_DAYS = 60


def calendar_coverage(today=None):
    """Report how far the loaded TAIFEX calendar reaches; past known_through the Paper path fails closed."""
    from datetime import date, datetime, timedelta, timezone
    taipei = timezone(timedelta(hours=8))
    today = today or datetime.now(taipei).date()
    path = ROOT / "rules" / "calendars" / f"taifex-{today.year}.json"
    try:
        calendar = json.loads(path.read_text(encoding="utf-8"))
        known = date.fromisoformat(calendar["known_through"])
    except (OSError, ValueError, KeyError, TypeError):
        return {"calendar": path.name, "status": "missing", "warning": "calendar_for_current_year_unavailable"}
    # A following year's calendar that starts where this one ends extends the coverage.
    while known == date(known.year, 12, 31):
        following = ROOT / "rules" / "calendars" / f"taifex-{known.year + 1}.json"
        try:
            calendar = json.loads(following.read_text(encoding="utf-8"))
            further = date.fromisoformat(calendar["known_through"])
        except (OSError, ValueError, KeyError, TypeError):
            break
        if further.year != known.year + 1:
            break
        known, path = further, following
    days = (known - today).days
    report = {"calendar": path.name, "version": str(calendar.get("version", "")), "known_through": known.isoformat(), "days_remaining": days}
    if days < CALENDAR_WARNING_DAYS:
        report["warning"] = "calendar_known_through_within_60_days"
    return report


def run_group(name, arguments, *, replay=False):
    environment={key:value for key,value in os.environ.items() if not key.startswith(("AWS_","SHIOAJI_","OPENAI_","FINMIND_")) and key not in {"AIQL_HOST_TOOL_SOCKET","AIQL_IMAGE_DIGEST","GOFLAGS"}}
    environment.update(PYTHONUTF8="1",PYTHONDONTWRITEBYTECODE="1",AIQL_VALIDATION_REPOSITORY_ROOT=str(ROOT))
    started=time.monotonic()
    try:
        result=subprocess.run(arguments,cwd=ROOT,env=environment,text=True,encoding="utf-8",errors="replace",capture_output=True,check=False,timeout=390)
        combined=result.stdout+"\n"+result.stderr
        if replay:
            report=parse_replay(combined,result.returncode,REQUIRED_SCENARIOS)
            report["required_tests"] = native_test_verdicts(combined)
            if report["status"] == "passed" and any(value != "pass" for value in report["required_tests"].values()):
                report.update(status="failed", reason="native_test_failed_or_not_run")
        elif name=="host_go_control":
            report=parse_host(combined,result.returncode)
        else:
            skipped=re.search(r"skipped=(\d+)",combined)
            executed=re.search(r"^Ran (\d+) tests?\b",combined,re.MULTILINE)
            reason="test_group_failed" if result.returncode else "test_summary_missing" if not executed else "no_tests_executed" if int(executed[1])==0 else "required_linux_tests_skipped" if skipped and int(skipped[1]) else ""
            report={"status":"failed" if result.returncode else "not_run" if reason else "passed","reason":reason}
    except subprocess.TimeoutExpired as exc:
        text=exc.stdout or ""
        if isinstance(text,bytes):text=text.decode("utf-8",errors="replace")
        report=parse_replay(text,1,REQUIRED_SCENARIOS) if replay else {"status":"not_run","reason":"group_timeout"}
    except OSError:
        report={"status":"not_run","reason":"required_executable_unavailable"}
    except (TypeError,ValueError,KeyError,AttributeError):
        report={"status":"failed","reason":"invalid_group_output"}
    return {"group":name,"duration_seconds":round(time.monotonic()-started,3),**report}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json",action="store_true",help="print machine-readable batch results")
    parser.add_argument("--native",action="store_true",help="run the same lifecycle cases from the compiled test binary inside an isolated Runtime image")
    parser.add_argument("--native-binary",default="/opt/aiql/bin/qa-portfolio.test")
    args=parser.parse_args()
    groups=[
        ("portfolio_lifecycle",["go","test","-json","./cmd/quant-cloud-runtime","-run",REPLAY_TESTS,"-count=1","-timeout=360s"],True),
        ("sdk_and_worker",[sys.executable,"-B","-m","unittest","tools.broker.tests.test_snapshot_failures","tests.cloud.test_snapshot_worker","tests.cloud.test_host_broker_gateway","tests.cloud.test_check_paper"],False),
        ("host_go_control",["go","test","-json","./internal/papercontrol","-run","^("+"|".join(HOST_TESTS)+")$","-count=1","-timeout=360s"],False),
        ("host_layer",[sys.executable,"-B","-m","unittest","tests.cloud.test_host_layer","tests.cloud.test_deployment_contract","tests.cloud.test_host_control_bundle","tests.cloud.test_go_host_install","tests.cloud.test_watchdog"],False),
    ]
    if args.native:
        groups=[("portfolio_lifecycle",[args.native_binary,"-test.v","-test.run="+REPLAY_TESTS,"-test.timeout=360s"],True)]
    results=[]
    for name,command,replay in groups:
        if not args.json: print(f"Running {name}...",flush=True)
        results.append(run_group(name,command,replay=replay))
    passed=all(result["status"]=="passed" for result in results)
    calendar=calendar_coverage()
    report={"status":"passed" if passed else "incomplete_or_failed","scope":"isolated_native_lifecycle" if args.native else "isolated_offline_validation","groups":results,"calendar":calendar,
            "real_dependencies":"not_observed","external_orders_submitted":False,"paper_changed":False,"full_cycle_completed":False,"live_effect":"none"}
    if args.json: print(json.dumps(report,ensure_ascii=False))
    else:
        for group in results:
            print(f"{group['group']}: {group['status']} {group.get('reason','')}")
            for case in group.get("scenarios",[]): print(f"  {case['scenario_id']}: {case['status']} {case.get('reason','')}")
        print(f"Calendar {calendar.get('calendar')}: known_through={calendar.get('known_through','?')} days_remaining={calendar.get('days_remaining','?')} {calendar.get('warning','')}")
        print("Real AWS/SDK dependencies: not_observed; Paper changed: false")
    return 0 if passed else 1


if __name__=="__main__":
    raise SystemExit(main())
