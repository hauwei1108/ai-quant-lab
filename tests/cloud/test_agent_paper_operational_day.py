import base64
import json
import os
import pathlib
import shutil
import subprocess
import shlex
import tempfile
import unittest
from types import ModuleType
from unittest.mock import patch

import yaml


ROOT = pathlib.Path(__file__).resolve().parents[2]
TEST_WRAPPER_STDERR = "sensitive raw stderr must not be forwarded\nsecond diagnostic line\n"
TEST_INNER_EVENTS = {
    "succeeded": '{"operation_log_schema_version":1,"component":"decision","stage":"agent.decision","status":"succeeded"}',
    "failed": '{"operation_log_schema_version":1,"component":"broker","stage":"broker.snapshot","status":"failed","error_code":"broker_timeout"}',
    "sensitive": '{"operation_log_schema_version":1,"component":"decision","stage":"agent.decision","status":"succeeded","details":{"secret_value":"must-not-reach-cloudwatch"},"unknown_top_level":"must-not-reach-cloudwatch"}',
    "decision_details": '{"operation_log_schema_version":1,"component":"decision","stage":"agent.decision","status":"succeeded","details":{"exit_code":0,"phase":"premarket","action":"enter","side":"Buy","strategy_id":"tmf-foreign-positioning","strategy_version":"1.0.0","rationale":"foreign positioning supports the bounded entry","model":"gpt-5.6-sol","prompt_version":"1.2.0","prompt_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","decision_sha256":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","input_sha256":"cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc","secret_value":"must-not-reach-cloudwatch","unknown_detail":"must-not-reach-cloudwatch","nested":{"action":"enter"}}}',
    "execution_details": '{"operation_log_schema_version":1,"component":"execution","stage":"entry.result","status":"succeeded","details":{"contract":"TMFR1","delivery_month":"202609","observed_at":"2026-08-28T08:46:00+08:00","evaluated_at":"2026-08-28T08:46:01+08:00","reason":"protective_stop","reason_code":"approved","position":1,"verified":true,"maximum_contracts":1,"maximum_planned_loss_twd":4000,"client_order_id":"agent-paper-20260828-entry","quantity":1,"position_effect":"Open","price_type":"LMT","state":"filled","filled":true,"order_state":"filled","loss_exceeded":false,"threshold_twd":3920,"external_verified":true,"request_sha256":"dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd","last_event_sha256":"eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee","unknown_detail":"must-not-reach-cloudwatch","nested":{"position":1}}}',
}


def paper_runtime_source() -> str:
    return (
        (ROOT / "deploy/aws/template.yaml").read_text(encoding="utf-8")
        + "\n"
        + (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
    )


def agent_paper_service_wrapper_source() -> str:
    source = (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
    marker = "cat >/usr/local/bin/aiql-agent-paper-service <<'AGENT_PAPER_SERVICE'\n"
    return source.split(marker, 1)[1].split("\nAGENT_PAPER_SERVICE", 1)[0]


def agent_paper_log_uploader_source() -> str:
    source = (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
    marker = "if cat >\"$temporary\" <<'AGENT_PAPER_LOG_UPLOADER'\n"
    return source.split(marker, 1)[1].split("\nAGENT_PAPER_LOG_UPLOADER", 1)[0]


def run_agent_paper_decision_return_trap_chain() -> subprocess.CompletedProcess[str]:
    source = (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
    prepare = source[
        source.index("prepare_input() {") : source.index("rehearse_agent_paper_decision() {")
    ]
    decision = source[
        source.index("run_decision_container() {") : source.index("create_agent_paper_decision() {")
    ]
    prepare_trap = next(
        line.strip() for line in prepare.splitlines() if line.strip().startswith("trap '")
    )
    decision_trap = next(
        line.strip() for line in decision.splitlines() if line.strip().startswith("trap '")
    )
    harness = f'''set -euo pipefail
prepare_input() {{
  local bundle=/tmp/aiql-test-bundle snapshot=/tmp/aiql-test-snapshot
  {prepare_trap}
}}
run_decision_container() {{
  local proxy_name=aiql-test-proxy proxy_pid=""
  {decision_trap}
  return 0
}}
notify_agent_paper() {{ return 0; }}
create_agent_paper_decision() {{
  prepare_input
  if run_decision_container; then decision_mode=codex; fi
  notify_agent_paper || true
}}
create_agent_paper_decision
printf 'decision-command-status=0\n'
'''
    if os.name == "nt":
        bash = pathlib.Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git" / "bin" / "bash.exe"
        if not bash.exists():
            raise AssertionError("Git Bash is required to exercise the generated Linux return traps")
        bash_command = str(bash)
    else:
        bash_command = shutil.which("bash") or "bash"
    return subprocess.run(
        [bash_command, "-s"],
        cwd=ROOT,
        input=harness,
        text=True,
        capture_output=True,
        check=False,
    )


class AgentPaperCleanupTest(unittest.TestCase):
    def test_context_roots_drive_sync_without_arbitrary_mounts(self):
        if shutil.which("jq") is None:
            self.skipTest("jq is required for the native Host parser")
        source=(ROOT/"deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        helper=source[source.index("read_agent_market_roots() {"):source.index("prepare_input() {")]
        bash=str(pathlib.Path(os.environ.get("ProgramFiles",r"C:\Program Files"))/"Git/bin/bash.exe") if os.name=="nt" else (shutil.which("bash") or "bash")
        roots=["workspace/data/market/finmind/TaiwanFuturesDaily/TMF","workspace/data/market/finmind/TaiwanFuturesDaily/TX","workspace/data/market/twse/TwseSectorTotalReturn/TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN"]
        cases=[({"context_schema_version":3},2),({"trial_context_schema_version":1,"market_evidence_roots":roots},3),({"trial_context_schema_version":1,"market_evidence_roots":[*roots,"/run/aiql-broker"]},0),({"trial_context_schema_version":1,"market_evidence_roots":[roots[0],roots[0]]},0)]
        with tempfile.TemporaryDirectory() as folder:
            path=pathlib.Path(folder)/"context.json"
            for value,count in cases:
                path.write_text(json.dumps(value),encoding="utf-8")
                jq_lines="jq() { command jq \"$@\" | tr -d '\\r'; }\n" if os.name=="nt" else ""
                script="set -euo pipefail\n"+jq_lines+helper+"\nPAPER_CONTAINER=qa\ndocker() { printf 'sync:%s\\n' \"$*\" >&2; }\n"+"read_agent_market_roots "+shlex.quote(path.as_posix())+"\nsync_agent_market_roots 2026-09-09\n"
                result=subprocess.run([bash,"-s"],input=script,text=True,capture_output=True,cwd=ROOT,check=False)
                self.assertEqual(result.returncode==0,count>0,result.stderr)
                self.assertEqual(result.stderr.count("sync:"),count)
                if count==3:
                    self.assertIn("--dataset sector-total-return",result.stderr)
                    self.assertIn("--product TX --start 2021-01-04",result.stderr)

    def test_auxiliary_sync_preserves_completed_day_and_incremental_calendar_coverage(self):
        if shutil.which("jq") is None:
            self.skipTest("jq is required for the native Host parser")
        source = (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        helper = source[source.index("read_agent_market_roots() {"):source.index("prepare_input() {")]
        bash = str(pathlib.Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git/bin/bash.exe") if os.name == "nt" else (shutil.which("bash") or "bash")
        harness = r'''set -euo pipefail
jq() { command jq "$@" | tr -d '\r'; }
PAPER_CONTAINER=fixture
AGENT_MARKET_ROOTS=(
 workspace/data/market/finmind/TaiwanStockGovernmentBankBuySellSupport/TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT
 workspace/data/market/finmind/TaiwanSecuritiesLendingFeeCrowding/TAIWAN-SECURITIES-LENDING-FEE-CROWDING
 workspace/data/market/finmind/TaiwanFuturesDaily/TX
)
docker() {
  printf 'CALL:%s\n' "$*" >&2
  case "$*" in
    *" summary "*) printf '{"data":{"date":"2026-09-18"}}' ;;
    *" data status "*) printf '{"data":{"continuous_start":"2021-01-04","continuous_end":"%s","requested_end":"2026-09-20"}}' "$PREVIOUS_END" ;;
    *) printf '{"status":"success"}' ;;
  esac
}
'''
        for previous_end, raw_sync_count in [("2026-09-18", 1), ("2026-09-20", 0)]:
            with self.subTest(previous_end=previous_end):
                script = harness + helper + "\nPREVIOUS_END=" + previous_end + "\nsync_agent_market_roots 2026-09-20\n"
                result = subprocess.run([bash, "-s"], input=script, text=True, capture_output=True, cwd=ROOT, check=False)
                self.assertEqual(result.returncode, 0, result.stderr)
                lines = result.stderr.splitlines()
                self.assertIn("--product TX --start 2021-01-04", lines[0])
                self.assertIn("--start 2026-09-18 --end 2026-09-18", lines[2])
                self.assertEqual(result.stderr.count("--dataset securities-lending-all"), raw_sync_count)
                if raw_sync_count:
                    self.assertIn("--start 2026-09-19 --end 2026-09-20", result.stderr)
                self.assertIn("data project --dataset securities-lending-fee-crowding --start 2021-01-04 --end 2026-09-20", lines[-1])

    def test_trial_prestage_guard_does_not_get_swallowed_by_if_negation(self):
        source=(ROOT/"deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        functions=source[source.index("require_trial_activation_window() {"):source.index("agent_paper_runtime_fully_active() {")]
        bash=str(pathlib.Path(os.environ.get("ProgramFiles",r"C:\Program Files"))/"Git/bin/bash.exe") if os.name=="nt" else (shutil.which("bash") or "bash")
        for state, day, clock, accepted in (("canary","2026-09-10","21:00",True),("draft","2026-09-10","21:00",False),("canary","2026-09-08","21:00",False),("canary","2026-09-11","21:00",False),("canary","2026-09-10","13:59",False)):
            script="set -euo pipefail\n"+functions+f'''
TRIAL_CONTROL_CONTEXT_HOST=/qa/input
TRIAL_CONTROL_CONTEXT=/qa/input
TRIAL_RUNTIME_CONTEXT_HOST=/qa/host
TRIAL_RUNTIME_CONTEXT=/qa/runtime
PAPER_CONTAINER=qa
TRIAL_PAPER_TIMER_UNITS=(one two three four)
jq() {{ case "$*" in *operational_release_id*) printf trial;; *trial_date*) printf {shlex.quote(day)};; *.data.state*) cat >/dev/null; printf {shlex.quote(state)};; *.status*) cat >/dev/null; printf passed;; *) return 1;; esac; }}
date() {{ case "$*" in *tomorrow*) printf 2026-09-10;; *%H:%M*) printf {shlex.quote(clock)};; *%F*) printf 2026-09-09;; *) return 1;; esac; }}
run_ops() {{ printf '{{"data":{{"state":"canary"}}}}'; }}
require_agent_paper_runtime_safe_paused() {{ return 0; }}
require_trial_paper_runtime_safe_paused() {{ return 0; }}
require_bound_trial_context() {{ return 0; }}
docker() {{ printf 'docker-observed\\n' >&2; printf '{{"status":"passed"}}'; }}
mv() {{ return 0; }}; cp() {{ return 0; }}; chown() {{ return 0; }}; chmod() {{ return 0; }}; systemctl() {{ if test "$1" = enable; then printf 'timers-enabled\n' >&2; fi; return 0; }}
if ! activate_trial_paper_runtime; then printf rejected; else printf accepted; fi
'''
            result=subprocess.run([bash,"-s"],input=script,text=True,capture_output=True,cwd=ROOT,check=False)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(result.stdout,"accepted" if accepted else "rejected")
            self.assertEqual("timers-enabled" in result.stderr,accepted)
            self.assertNotIn("docker-observed", result.stderr)

    def test_trial_catchup_before_start_is_noop_before_data_or_broker(self):
        source=(ROOT/"deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        decision=source[source.index("create_trial_paper_decision() {"):source.index("notify_agent_paper() {")]
        session=source[source.index("run_trial_paper_session() {"):source.index("run_trial_paper_safety() {")]
        bash=str(pathlib.Path(os.environ.get("ProgramFiles",r"C:\Program Files"))/"Git/bin/bash.exe") if os.name=="nt" else (shutil.which("bash") or "bash")
        script="set -euo pipefail\n"+decision+session+'''
trial_waiting_for_start() { printf 'scheduled_not_started\\n'; return 0; }
trading_day_state() { printf 'unexpected-data-call' >&2; return 1; }
create_trial_paper_decision premarket
run_trial_paper_session
'''
        result=subprocess.run([bash,"-s"],input=script,text=True,capture_output=True,cwd=ROOT,check=False)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout.count("scheduled_not_started"),2)
        self.assertNotIn("unexpected-data-call",result.stderr)
        action=source.split("  trial-eod-safety)\n",1)[1].split("\n    ;;",1)[0]
        script="set -euo pipefail\ntrial_waiting_for_start() { printf 'scheduled_not_started\\n'; return 0; }\nrun_trial_paper_safety() { printf unexpected-safety >&2; return 0; }\ndisable_trial_paper_runtime() { printf unexpected-disable >&2; return 0; }\n"+action
        result=subprocess.run([bash,"-s"],input=script,text=True,capture_output=True,cwd=ROOT,check=False)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout,"scheduled_not_started\n")
        self.assertEqual(result.stderr,"")

    def test_existing_canary_can_resume_and_failed_resume_does_not_retire_it(self):
        source=(ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        gate="require_activatable_release"
        gate_source=source[source.index(gate+"() {"):source.index("activate_release() {")]
        rollback=source[source.index("rollback_agent_paper_activation() {"):source.index("accept_decision() {")]
        bash=str(pathlib.Path(os.environ.get("ProgramFiles",r"C:\Program Files"))/"Git/bin/bash.exe") if os.name=="nt" else (shutil.which("bash") or "bash")
        harness="set -euo pipefail\n"+gate_source+rollback+'''
CONTROL_ENVELOPE=/unused
activation_initial_state=""
TEST_STATE=canary
jq() { if [[ "$*" == *release_id* ]]; then printf test-release; else cat >/dev/null; printf '%s' "$TEST_STATE"; fi; }
run_ops() { printf '%s\\n' "$*" >&2; printf '{"data":{"state":"%s"}}' "$TEST_STATE"; }
disable_agent_paper_runtime() { printf 'paused\\n'; }
'''+gate+'''
printf 'resume-accepted\\n'
rollback_agent_paper_activation
'''
        result=subprocess.run([bash,"-s"],cwd=ROOT,input=harness,text=True,capture_output=True,check=False)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn("resume-accepted",result.stdout)
        self.assertNotIn("release retire",result.stderr)
        result=subprocess.run([bash,"-s"],cwd=ROOT,input=harness+"\nactivation_initial_state=draft\nrollback_agent_paper_activation\n",text=True,capture_output=True,check=False)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stderr.count("release retire"),1)

    def test_cleanup_requires_archived_evidence_and_both_primary_services_stopped(self):
        source = (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        function = source[source.index("cleanup_agent_paper_day() {"):source.index("trading_day_state() {")]
        bash = str(pathlib.Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git/bin/bash.exe") if os.name == "nt" else (shutil.which("bash") or "bash")
        for archived, fixed_state, trial_state, expected in (("false", "inactive", "inactive", False), ("true", "active", "inactive", False), ("true", "inactive", "activating", False), ("true", "inactive", "", False), ("true", "failed", "inactive", True)):
            with self.subTest(archived=archived, fixed=fixed_state, trial=trial_state):
                harness = "set -euo pipefail\n" + function + f'''
INBOX_ROOT=/test/inbox
DECISION_ROOT=/test/decisions
systemctl() {{
  case "$2" in
    aiql-agent-paper-session.service) printf '%s' {shlex.quote(fixed_state)} ;;
    aiql-qualified-paper-trial-session.service) printf '%s' {shlex.quote(trial_state)} ;;
    *) return 1 ;;
  esac
}}
date() {{ printf '%s' 2026-09-08; }}
rm() {{ printf 'remove:%s\\n' "$*"; }}
cleanup_agent_paper_day {archived} 2026-09-07
'''
                result = subprocess.run([bash, "-s"], cwd=ROOT, input=harness, text=True, capture_output=True, check=False)
                self.assertEqual(result.returncode, 0, result.stderr)
                if expected:
                    self.assertIn("agent-paper-20260907-recovery-exit", result.stdout)
                    self.assertIn("/test/inbox/2026-09-07", result.stdout)
                    self.assertNotIn("20260908", result.stdout)
                    self.assertIn("agent-paper-20260907-simulation-", result.stdout)
                    self.assertEqual(result.stdout.count("remove:"), 9)
                else:
                    self.assertEqual(result.stdout, "")


def run_agent_paper_service_wrapper(
    command_status: int,
    inner_status: str = "succeeded",
    wrapper_component: str = "premarket",
    aws_status: int = 0,
    aws_delay_seconds: float = 0,
    run_uploader_after_wrapper: bool = True,
    safe_backlog_files: int = 0,
    dispatch_status: int = 0,
    preexisting_safe_target: bool = False,
    lock_contention: bool = False,
) -> subprocess.CompletedProcess[str]:
    wrapper = agent_paper_service_wrapper_source()
    wrapper = wrapper.replace(
        "source /etc/aiql/agent-paper.env",
        'source "$AIQL_TEST_ENV_FILE"',
    ).replace(
        "/usr/local/bin/aiql-agent-paper-log-uploader",
        '"$AIQL_TEST_UPLOADER_COMMAND"',
    ).replace(
        "/usr/local/bin/aiql-agent-paper",
        '"$AIQL_TEST_PAPER_COMMAND"',
    )
    wrapper = wrapper.replace(
        "/var/lib/aiql-host/agent-paper-log-version",
        '"$AIQL_TEST_VERSION_FILE"',
    )
    dispatch_start = wrapper.index("timeout --signal=KILL 0.2s systemd-run")
    dispatch_end = wrapper.index(" || true", dispatch_start) + len(" || true")
    wrapper = wrapper[:dispatch_start] + 'aiql_test_dispatch capture "$batch_id" "$component" "$service_status" || true' + wrapper[dispatch_end:]
    uploader = agent_paper_log_uploader_source()
    # Some Linux Python builds provide fcntl as a built-in, which cannot be
    # shadowed by PYTHONPATH. Bind this test's substitute explicitly.
    uploader = uploader.replace("import fcntl", "import aiql_test_fcntl as fcntl", 1)
    inner_event = TEST_INNER_EVENTS.get(inner_status)
    sqlite_event = json.loads(inner_event) if inner_event else None
    harness = r"""
set -euo pipefail
test_tmp=$(mktemp -d)
trap 'rm -rf "$test_tmp"' EXIT
install -d "$test_tmp/bin"
cat >"$test_tmp/agent-paper.env" <<'EOF'
REGION=test-region
LOG_GROUP=test-log-group
EOF
cat >"$test_tmp/agent-paper" <<'EOF'
#!/bin/bash
if test "${1:-}" = alert; then
  exit 0
fi
printf '%s\n' 'wrapped stdout preserved'
case "$AIQL_TEST_INNER_STATUS" in
  succeeded)
    printf '%s\n' 'AIQL_OPERATION_LOG {"operation_log_schema_version":1,"component":"decision","stage":"agent.decision","status":"succeeded"}' >&2
    ;;
  failed)
    printf '%s\n' 'AIQL_OPERATION_LOG {"operation_log_schema_version":1,"component":"broker","stage":"broker.snapshot","status":"failed","error_code":"broker_timeout"}' >&2
    ;;
  sensitive)
    printf '%s\n' 'AIQL_OPERATION_LOG {"operation_log_schema_version":1,"component":"decision","stage":"agent.decision","status":"succeeded","details":{"secret_value":"must-not-reach-cloudwatch"},"unknown_top_level":"must-not-reach-cloudwatch"}' >&2
    ;;
  decision_details)
    printf '%s\n' 'AIQL_OPERATION_LOG {"operation_log_schema_version":1,"component":"decision","stage":"agent.decision","status":"succeeded","details":{"exit_code":0,"phase":"premarket","action":"enter","side":"Buy","strategy_id":"tmf-foreign-positioning","strategy_version":"1.0.0","rationale":"foreign positioning supports the bounded entry","model":"gpt-5.6-sol","prompt_version":"1.2.0","prompt_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","decision_sha256":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","input_sha256":"cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc","secret_value":"must-not-reach-cloudwatch","unknown_detail":"must-not-reach-cloudwatch","nested":{"action":"enter"}}}' >&2
    ;;
  execution_details)
    printf '%s\n' 'AIQL_OPERATION_LOG {"operation_log_schema_version":1,"component":"execution","stage":"entry.result","status":"succeeded","details":{"contract":"TMFR1","delivery_month":"202609","observed_at":"2026-08-28T08:46:00+08:00","evaluated_at":"2026-08-28T08:46:01+08:00","reason":"protective_stop","reason_code":"approved","position":1,"verified":true,"maximum_contracts":1,"maximum_planned_loss_twd":4000,"client_order_id":"agent-paper-20260828-entry","quantity":1,"position_effect":"Open","price_type":"LMT","state":"filled","filled":true,"order_state":"filled","loss_exceeded":false,"threshold_twd":3920,"external_verified":true,"request_sha256":"dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd","last_event_sha256":"eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee","unknown_detail":"must-not-reach-cloudwatch","nested":{"position":1}}}' >&2
    ;;
  none) ;;
  *) exit 98 ;;
esac
printf '%s\n' 'sensitive raw stderr must not be forwarded' 'second diagnostic line' >&2
exit "$AIQL_TEST_COMMAND_STATUS"
EOF
cat >"$test_tmp/bin/aws" <<'EOF'
#!/bin/bash
printf 'call\n' >>"$AIQL_TEST_AWS_CALL_LOG"
sleep "$AIQL_TEST_AWS_DELAY_SECONDS"
if test "$AIQL_TEST_AWS_STATUS" -ne 0; then
  exit "$AIQL_TEST_AWS_STATUS"
fi
if printf ' %s ' "$*" | grep -q ' put-log-events '; then
  while test "$#" -gt 0; do
    if test "$1" = --log-events; then
      printf '%s' "$2" >"$AIQL_TEST_CAPTURE"
      break
    fi
    shift
  done
fi
exit 0
EOF
cat >"$test_tmp/fake_aws.py" <<'EOF'
import os
import sys
import time

with open(os.environ["AIQL_TEST_AWS_CALL_LOG_NATIVE"], "a", encoding="utf-8") as handle:
    handle.write("call\n")
time.sleep(float(os.environ["AIQL_TEST_AWS_DELAY_SECONDS"]))
status = int(os.environ["AIQL_TEST_AWS_STATUS"])
if status:
    raise SystemExit(status)
if "put-log-events" in sys.argv and "--log-events" in sys.argv:
    value = sys.argv[sys.argv.index("--log-events") + 1]
    with open(os.environ["AIQL_TEST_CAPTURE_NATIVE"], "w", encoding="utf-8") as handle:
        handle.write(value)
EOF
cat >"$test_tmp/create_operation_db.py" <<'EOF'
import base64
import json
import os
import sqlite3
import sys

database = os.environ["AIQL_AGENT_PAPER_OPERATION_DB"]
connection = sqlite3.connect(database)
connection.execute('''CREATE TABLE operation_log_events (
    event_sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    mode TEXT NOT NULL,
    trading_date TEXT NOT NULL,
    cycle_id TEXT NOT NULL,
    component TEXT NOT NULL,
    stage TEXT NOT NULL,
    status TEXT NOT NULL,
    error_code TEXT,
    occurred_at TEXT NOT NULL,
    duration_ms INTEGER NOT NULL,
    replay INTEGER NOT NULL,
    details_json TEXT NOT NULL
)''')
encoded = os.environ.get("AIQL_TEST_SQLITE_EVENT_B64", "")
connection.execute(
    '''INSERT INTO operation_log_events(event_id,mode,trading_date,cycle_id,component,stage,status,error_code,occurred_at,duration_ms,replay,details_json)
       VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',
    (
        "event-older", "paper", "2026-08-27", "paper-cycle-20260827",
        "decision", "agent.decision", "succeeded", None,
        "2026-08-27T08:15:00+08:00", 1, 0, "{}",
    ),
)
if encoded:
    event = json.loads(base64.b64decode(encoded))
    connection.execute(
        '''INSERT INTO operation_log_events(event_id,mode,trading_date,cycle_id,component,stage,status,error_code,occurred_at,duration_ms,replay,details_json)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',
        (
            "event-1", "paper", "2026-08-28", "paper-cycle-20260828",
            event["component"], event["stage"], event["status"], event.get("error_code"),
            "2026-08-28T08:15:00+08:00", 1, 0, json.dumps(event.get("details", {})),
        ),
    )
connection.commit()
connection.close()
EOF
cat >"$test_tmp/aiql_test_fcntl.py" <<'EOF'
LOCK_EX = 1
LOCK_NB = 2
LOCK_UN = 8

def flock(_descriptor, operation):
    import os
    if operation == LOCK_EX | LOCK_NB and os.environ.get("AIQL_TEST_LOCK_CONTENTION") == "1":
        raise BlockingIOError()
    return None
EOF
printf '%s' "$AIQL_TEST_UPLOADER_B64" | base64 -d >"$test_tmp/uploader.py"
chmod 0755 "$test_tmp/agent-paper" "$test_tmp/bin/aws" "$test_tmp/uploader.py"
export PATH="$test_tmp/bin:$PATH"
export PYTHONPATH="$test_tmp"
export AIQL_TEST_ENV_FILE="$test_tmp/agent-paper.env"
export REGION=test-region
export LOG_GROUP=test-log-group
export INVOCATION_ID=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
export AIQL_AGENT_PAPER_TRADING_DATE=2026-08-28
export AIQL_TEST_PAPER_COMMAND="$test_tmp/agent-paper"
export AIQL_TEST_CAPTURE="$test_tmp/capture.json"
export AIQL_TEST_AWS_CALL_LOG="$test_tmp/aws-calls"
export AIQL_TEST_DISPATCH_FILE="$test_tmp/dispatch"
export AIQL_TEST_SPOOL_DIR="$test_tmp/spool"
export AIQL_TEST_UPLOADER_COMMAND="$test_tmp/uploader.py"
export AIQL_TEST_VERSION_FILE="$test_tmp/version"
printf '%s\n' sqlite-v1 >"$AIQL_TEST_VERSION_FILE"
if command -v cygpath >/dev/null 2>&1; then
  export AIQL_AGENT_PAPER_LOG_SPOOL_DIR=$(cygpath -w "$AIQL_TEST_SPOOL_DIR")
  export AIQL_AGENT_PAPER_AWS_TEST_COMMAND=$(cygpath -w "$test_tmp/fake_aws.py")
  export AIQL_AGENT_PAPER_OPERATION_DB=$(cygpath -w "$test_tmp/operation-log.sqlite3")
  export AIQL_TEST_AWS_CALL_LOG_NATIVE=$(cygpath -w "$AIQL_TEST_AWS_CALL_LOG")
  export AIQL_TEST_CAPTURE_NATIVE=$(cygpath -w "$AIQL_TEST_CAPTURE")
else
  export AIQL_AGENT_PAPER_LOG_SPOOL_DIR="$AIQL_TEST_SPOOL_DIR"
  export AIQL_AGENT_PAPER_AWS_TEST_COMMAND="$test_tmp/fake_aws.py"
  export AIQL_AGENT_PAPER_OPERATION_DB="$test_tmp/operation-log.sqlite3"
  export AIQL_TEST_AWS_CALL_LOG_NATIVE="$AIQL_TEST_AWS_CALL_LOG"
  export AIQL_TEST_CAPTURE_NATIVE="$AIQL_TEST_CAPTURE"
fi
python "$test_tmp/create_operation_db.py"
install -d "$AIQL_TEST_SPOOL_DIR"
for backlog_index in $(seq 1 "$AIQL_TEST_SAFE_BACKLOG_FILES"); do
  printf '[{"timestamp":1,"message":"{\"wrapper_log_schema_version\":1,\"batch_id\":\"backlog-%s\"}"}]' "$backlog_index" >"$AIQL_TEST_SPOOL_DIR/backlog-$backlog_index.json"
done
run_wrapper() {
""" + wrapper + r"""
}
aiql_test_dispatch() {
  test "$AIQL_TEST_DISPATCH_STATUS" -eq 0 || return "$AIQL_TEST_DISPATCH_STATUS"
  printf '%s\n' "$@" >"$AIQL_TEST_DISPATCH_FILE"
}
set +e
(run_wrapper "$AIQL_TEST_WRAPPER_COMPONENT" decide-premarket)
wrapper_status=$?
set -e
uploader_arguments=()
capture_status=not_run
uploader_status=not_run
if test "$AIQL_TEST_RUN_UPLOADER" = 1; then
  mapfile -t uploader_arguments <"$AIQL_TEST_DISPATCH_FILE"
  if test "$AIQL_TEST_PREEXISTING_SAFE_TARGET" = 1; then
    printf '[{"timestamp":1,"message":"{\"wrapper_log_schema_version\":1,\"batch_id\":\"%s\"}"}]' "${uploader_arguments[1]}" >"$AIQL_TEST_SPOOL_DIR/${uploader_arguments[1]}.json"
  fi
  set +e
  python "$AIQL_TEST_UPLOADER_COMMAND" "${uploader_arguments[@]}"
  capture_status=$?
  python "$AIQL_TEST_UPLOADER_COMMAND" upload
  uploader_status=$?
  set -e
fi
if test -s "$AIQL_TEST_CAPTURE"; then
  printf 'AIQL_TEST_CAPTURE='
  cat "$AIQL_TEST_CAPTURE"
  printf '\n'
fi
if test -s "$AIQL_TEST_DISPATCH_FILE"; then printf 'AIQL_TEST_DISPATCHED=1\n'; else printf 'AIQL_TEST_DISPATCHED=0\n'; fi
if test -s "$AIQL_TEST_DISPATCH_FILE"; then printf 'AIQL_TEST_DISPATCH_ARGS=%s\n' "$(tr '\n' ',' <"$AIQL_TEST_DISPATCH_FILE")"; fi
aws_call_count=0
if test -s "$AIQL_TEST_AWS_CALL_LOG"; then aws_call_count=$(wc -l <"$AIQL_TEST_AWS_CALL_LOG" | tr -d '[:space:]'); fi
printf 'AIQL_TEST_AWS_CALL_COUNT=%s\n' "$aws_call_count"
for spool_file in "$AIQL_TEST_SPOOL_DIR"/*.json; do
  test -f "$spool_file" || continue
  printf 'AIQL_TEST_SPOOL='
  cat "$spool_file"
  printf '\n'
done
safe_spool_count=$(find "$AIQL_TEST_SPOOL_DIR" -maxdepth 1 -name '*.json' -type f | wc -l | tr -d '[:space:]')
safe_spool_bytes=$(find "$AIQL_TEST_SPOOL_DIR" -maxdepth 1 -name '*.json' -type f -printf '%s\n' | awk '{total += $1} END {print total + 0}')
printf 'AIQL_TEST_SAFE_SPOOL_COUNT=%s\n' "$safe_spool_count"
printf 'AIQL_TEST_SAFE_SPOOL_BYTES=%s\n' "$safe_spool_bytes"
printf 'AIQL_TEST_CAPTURE_STATUS=%s\n' "$capture_status"
printf 'AIQL_TEST_UPLOADER_STATUS=%s\n' "$uploader_status"
exit "$wrapper_status"
"""
    if os.name == "nt":
        bash = pathlib.Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git" / "bin" / "bash.exe"
        if not bash.exists():
            raise AssertionError("Git Bash is required to exercise the generated Linux service wrapper")
        bash_command = str(bash)
    else:
        bash_command = shutil.which("bash") or "bash"
    environment = os.environ.copy()
    environment["AIQL_TEST_COMMAND_STATUS"] = str(command_status)
    environment["AIQL_TEST_INNER_STATUS"] = inner_status
    environment["AIQL_TEST_WRAPPER_COMPONENT"] = wrapper_component
    environment["AIQL_TEST_AWS_STATUS"] = str(aws_status)
    environment["AIQL_TEST_AWS_DELAY_SECONDS"] = str(aws_delay_seconds)
    environment["AIQL_TEST_RUN_UPLOADER"] = "1" if run_uploader_after_wrapper else "0"
    environment["AIQL_TEST_SAFE_BACKLOG_FILES"] = str(safe_backlog_files)
    environment["AIQL_TEST_DISPATCH_STATUS"] = str(dispatch_status)
    environment["AIQL_TEST_UPLOADER_B64"] = base64.b64encode(uploader.encode()).decode()
    environment["AIQL_TEST_PREEXISTING_SAFE_TARGET"] = "1" if preexisting_safe_target else "0"
    environment["AIQL_TEST_LOCK_CONTENTION"] = "1" if lock_contention else "0"
    environment["AIQL_TEST_SQLITE_EVENT_B64"] = (
        base64.b64encode(json.dumps(sqlite_event).encode()).decode() if sqlite_event else ""
    )
    return subprocess.run(
        [bash_command, "-s"],
        cwd=ROOT,
        env=environment,
        input=harness,
        text=True,
        capture_output=True,
        check=False,
    )


class AgentPaperOperationalDayContractTests(unittest.TestCase):
    def test_snapshot_retry_projection_keeps_diagnostics_but_rejects_arbitrary_content(self):
        namespace = {"__name__": "snapshot_diagnostic_test"}
        with patch.dict("sys.modules", {"fcntl": ModuleType("fcntl")}):
            exec(compile(agent_paper_log_uploader_source(), "uploader", "exec"), namespace)
        details = {"failure_stage": "orders_refresh", "exception_type": "ShioajiTimeoutError", "failure_kind": "timeout", "elapsed_ms": 5001, "read_attempt": 1, "message": "PRIVATE_SECRET"}
        source = {"operation_log_schema_version": 1, "component": "broker", "stage": "broker.snapshot_read", "status": "failed", "details": details}
        safe = namespace["sanitize_operation"](source)["details"]
        self.assertEqual(safe, {key: value for key, value in details.items() if key != "message"})
        for key, value in (("failure_kind", {"secret": "PRIVATE"}), ("elapsed_ms", True), ("provider_code", "PRIVATE"), ("read_attempt", 3)):
            changed = {**source, "details": {**details, key: value}}
            self.assertNotIn(key, namespace["sanitize_operation"](changed)["details"])

    def test_cloudwatch_preserves_only_allowlisted_snapshot_classification(self):
        namespace = {"__name__": "snapshot_diagnostic_test"}
        # This test exercises the projection, not the Linux spool lock.
        with patch.dict("sys.modules", {"fcntl": ModuleType("fcntl")}):
            exec(compile(agent_paper_log_uploader_source(), "uploader", "exec"), namespace)
        source = {
            "operation_log_schema_version": 1, "component": "runtime",
            "stage": "paper-portfolio.poll-risk", "status": "failed", "error_code": "action_failed",
            "details": {"exit_code": 1, "failure_stage": "margin", "exception_type": "TimeoutError", "message": "PRIVATE_ACCOUNT"},
        }
        observed = namespace["sanitize_operation"](source)
        self.assertEqual(observed["details"], {"exit_code": 1, "failure_stage": "margin", "exception_type": "TimeoutError"})
        self.assertNotIn("PRIVATE", json.dumps(observed))
        for key, value in (("failure_stage", "PRIVATE_ACCOUNT"), ("exception_type", "PRIVATE_SECRET"), ("exception_type", {})):
            changed = {**source, "details": {**source["details"], key: value}}
            self.assertEqual(namespace["sanitize_operation"](changed)["details"], {"exit_code": 1})


    def test_daily_activation_rehearses_night_input_before_enabling_timers(self):
        source = (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        activation = source[source.index("activate_daily_release() {"):source.index("update_paper_selector() {")]
        rehearsal = 'activate_daily_night_rehearsal "$night_input_request"'
        enable = 'systemctl enable --now "${PORTFOLIO_PAPER_TIMER_UNITS[@]}"'
        self.assertIn(rehearsal, activation)
        self.assertIn(enable, activation)
        self.assertLess(activation.index(rehearsal), activation.index(enable))

    def test_retired_delayed_recovery_units_are_removed_and_normal_activation_is_fail_closed(self):
        source = (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        retired = source[source.index("remove_retired_recovery_schedule() {"):source.index("agent_paper_runtime_fully_active() {")]
        for unit in (
            "aiql-agent-paper-recovery-activate.timer",
            "aiql-agent-paper-recovery-premarket.timer",
            "aiql-agent-paper-recovery-session.timer",
            "aiql-agent-paper-normal-schedule-restore.timer",
        ):
            self.assertIn(unit, retired)
        self.assertNotIn("OnCalendar=Fri 2026-09-04", source)
        self.assertNotIn("paper-controls/r24/activate.json", source)
        preparation_gate = source[source.index('case "$action" in'):source.index('case "$action" in', source.index('case "$action" in') + 1)]
        self.assertIn("rehearse-input|prepare-release|portfolio-rehearse)", preparation_gate)
        rehearsal_gate = preparation_gate.split("  rehearse)\n", 1)[1].split("  rehearse-input|", 1)[0]
        self.assertIn("require_night_input_rehearsal", rehearsal_gate)
        self.assertIn("require_agent_paper_runtime_safe_paused", rehearsal_gate)
        activation_gate = preparation_gate.split("rehearse-input|prepare-release|portfolio-rehearse)", 1)[1]
        self.assertIn("activate|activate-daily|replay-entry", activation_gate)
        self.assertIn('test ! -e "$RECOVERY_GATE"', activation_gate)
        self.assertIn('systemctl enable --now "${AGENT_PAPER_TIMER_UNITS[@]}"', source)

    def test_qualified_single_day_trial_is_isolated_and_disabled_by_default(self):
        source = (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        self.assertIn("TRIAL_INBOX_ROOT=/srv/aiql/paper/workspace/automation/qualified-paper-trial-inbox", source)
        self.assertIn("TRIAL_PAPER_TIMER_UNITS=(", source)
        self.assertIn("aiql-qualified-paper-trial-session.timer", source)
        self.assertIn("disable_trial_paper_runtime || return 1", source)
        activation = source[source.index("activate_trial_paper_runtime() {"):source.index("install_systemd() {")]
        self.assertIn("require_agent_paper_runtime_safe_paused", activation)
        self.assertIn("require_trial_paper_runtime_safe_paused", activation)
        self.assertIn('test "$release_state" = canary', activation)
        self.assertIn('systemctl enable --now "${TRIAL_PAPER_TIMER_UNITS[@]}"', activation)
        self.assertIn("trial-eod-safety)", source)
        self.assertIn("paused_after_single_trial_day", source)
    def test_bounded_regime_roster_has_a_separate_paper_fast_path(self):
        fast_path = (ROOT / "rules/experimental-paper-fast-path.md").read_text(encoding="utf-8")
        decision = (
            ROOT / "workspace/decisions/2026-08-21-regime-routed-paper-strategy-roster.md"
        ).read_text(encoding="utf-8")

        for boundary in (
            "身分相符的 AWS Development 研究准入",
            "每個交易日開盤前最多選一個",
            "盤中不得換策略",
            "當日一律 cash",
            "下一個交易日照常再試",
            "最多一口",
            "最大計畫損失 TWD 4,000",
            "Simulation only",
            "Live 關閉",
        ):
            self.assertIn(boundary, fast_path)
        self.assertIn("不授予目前 Agent 多策略選擇權", decision)

        current_scope = yaml.safe_load(
            (
                ROOT
                / "workspace/governance/operating-scope/tmf-foreign-positioning-agent-paper-daily-1.0.0.yaml"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual(current_scope["strategy"]["selection_mode"], "fixed")
        self.assertEqual(current_scope["strategy"]["id"], "tmf-foreign-options-agreement-only")
        self.assertEqual(current_scope["authority"]["maximum_switches_per_day"], 0)
        self.assertIn("agent_strategy_selection", current_scope["out_of_scope"])

        for path in (
            "AGENTS.md",
            "skills/run-investment-team/SKILL.md",
            "rules/README.md",
            "rules/authority.md",
            "rules/architecture-and-operational-release-gates.md",
            "rules/operational-release-freeze.md",
            "rules/platform-development-verification-stages.md",
            "workflows/governance/operational-release-preflight.md",
        ):
            self.assertIn(
                "experimental-paper-fast-path.md",
                (ROOT / path).read_text(encoding="utf-8"),
                path,
            )

    def test_experimental_paper_uses_lightweight_entry_gate_not_operational_qa(self):
        rule = (ROOT / "rules/experimental-paper-entry.md").read_text(encoding="utf-8")
        contract = yaml.safe_load(
            (ROOT / "workspace/automation/contracts/tmf-foreign-positioning-agent-paper-daily-1.0.0.yaml").read_text(encoding="utf-8")
        )
        template = paper_runtime_source()

        for boundary in (
            "Live 與真實資金保持關閉",
            "硬口數與損失上限可強制執行",
            "停止新委託、歸零與對帳可執行",
            "活動 Context 與其唯一策略或有界 Strategy Program 可驗證",
            "SQLite 與 Runtime log 可事後追查",
        ):
            self.assertIn(boundary, rule)
        self.assertEqual(contract["activation"]["entry_gate"], "lightweight_experimental_paper")
        self.assertTrue(contract["activation"]["cloud_zero_order_rehearsal_required"])
        self.assertNotIn("independent_canary_entry_qa_required", contract["activation"])
        self.assertIn("release activate-experimental-paper", template)
        self.assertNotIn("release activate-canary", template)

    def test_aws_agent_has_bounded_local_snapshot_and_decision_bridge(self):
        template = paper_runtime_source()
        self.assertFalse((ROOT / ".github/workflows/agent-paper-decisions.yml").exists())
        self.assertIn("create_agent_paper_decision()", template)
        self.assertIn("prepare_input()", template)
        self.assertIn("run_decision_container()", template)
        self.assertIn("isolated official Codex", template)
        self.assertIn("--cap-drop ALL", template)
        self.assertIn("--mount", template)
        self.assertIn("readonly", template)
        self.assertNotIn("paper-decisions/$trading_date/$phase.json", template)
        self.assertNotIn("paper-inputs/$trading_date/$phase/input.json", template)

    def test_isolated_codex_home_tmpfs_is_writable_by_runtime_user(self):
        template = paper_runtime_source()
        self.assertIn(
            "--tmpfs /home/aiql:rw,noexec,nosuid,nodev,uid=10001,gid=10001,mode=0700,size=32m",
            template,
        )

    def test_isolated_codex_uses_the_outer_container_as_its_sandbox(self):
        decision_script = (ROOT / "internal/paperday/worker.go").read_text(
            encoding="utf-8"
        )
        template = paper_runtime_source()
        self.assertIn('"--sandbox", "danger-full-access"', decision_script)
        self.assertNotIn('"--sandbox", "workspace-write"', decision_script)
        self.assertIn("--cap-drop ALL --security-opt no-new-privileges:true", template)
        self.assertNotIn(
            "--mount type=bind,source=/run/aiql-broker,target=/run/aiql-broker",
            template[template.index("run_decision_container()") :],
        )

    def test_decision_proxy_return_trap_is_cleared_after_its_own_cleanup(self):
        template = paper_runtime_source()
        decision_start = template.index("run_decision_container() {")
        decision_end = template.index(
            "create_agent_paper_decision() {", decision_start
        )
        self.assertIn("trap - RETURN", template[decision_start:decision_end])

    def test_input_cleanup_return_trap_does_not_poison_successful_decision_exit(self):
        result = run_agent_paper_decision_return_trap_chain()

        self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
        self.assertIn("decision-command-status=0", result.stdout)

    def test_decision_containers_bind_host_context_paths(self):
        source = (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")

        daily_start = source.index("create_agent_paper_decision() {")
        daily_end = source.index("create_trial_paper_decision() {", daily_start)
        daily = source[daily_start:daily_end]
        self.assertIn(
            'run_decision_container "$phase" codex "$input_target" "$(dirname "$output")" "$premarket_host" "$context_host"',
            daily,
        )
        self.assertIn(
            'run_decision_container "$phase" fallback "$input_target" "$(dirname "$output")" "$premarket_host" "$context_host"',
            daily,
        )
        self.assertNotIn(
            'run_decision_container "$phase" codex "" "" "" "$RUNTIME_CONTEXT"',
            daily,
        )

        trial_start = daily_end
        trial_end = source.index("notify_agent_paper() {", trial_start)
        trial = source[trial_start:trial_end]
        self.assertIn('"$TRIAL_RUNTIME_CONTEXT_HOST"', trial)
        self.assertNotIn(
            'run_decision_container "$phase" codex "$input_target" "$TRIAL_DECISION_ROOT/$trading_date/$phase/output" "$premarket_container" "$TRIAL_RUNTIME_CONTEXT"',
            trial,
        )

        rehearsal_start = source.index("rehearse_agent_paper_decision() {")
        rehearsal_end = source.index("cleanup_agent_paper_day() {", rehearsal_start)
        rehearsal = source[rehearsal_start:rehearsal_end]
        self.assertIn('context_host_path="$3"', rehearsal)
        self.assertIn('release_id="$4"', rehearsal)
        self.assertIn(
            'run_decision_container "$phase" codex "$input_host" "$output_root" "$premarket_host" "$context_host_path"',
            rehearsal,
        )
        self.assertIn(
            'rehearse_agent_paper_decision "$2" "$CONTROL_CONTEXT" "$CONTROL_CONTEXT_HOST" "$release_id"',
            source,
        )

    def test_intraday_requires_same_day_premarket_and_position_snapshot(self):
        source = paper_runtime_source()
        self.assertIn('src=$premarket_host,dst=/opt/aiql/.paper-inputs/premarket.json,readonly', source)
        self.assertIn("paper_position", (ROOT / "internal/agentpaper/input.go").read_text(encoding="utf-8"))
        prepare_start = source.index("prepare_input() {")
        prepare_end = source.index("rehearse_agent_paper_decision() {", prepare_start)
        prepare_source = source[prepare_start:prepare_end]
        self.assertIn('premarket_decision_container="/opt/aiql/workspace/automation/agent-paper-inbox/$trading_date/premarket.json"', prepare_source)
        self.assertNotIn("stage_decision premarket", prepare_source)
        self.assertIn('if test "$phase" = intraday; then\n    capture_args+=(--preserve-broker-context)', prepare_source)

    def test_notification_delivery_does_not_fail_a_completed_paper_action(self):
        source = paper_runtime_source()
        decision_start = source.index("create_agent_paper_decision() {")
        decision_end = source.index("notify_agent_paper() {", decision_start)
        decision_source = source[decision_start:decision_end]
        self.assertIn('notify_agent_paper "$phase" ready || true', decision_source)
        self.assertIn('notify_agent_paper "$phase" "$decision_mode" || true', decision_source)

        action_cases = source.index('case "$action" in', source.index('CONTROL_OBJECT_KEY=""'))
        eod_start = source.index("  eod-safety)\n", action_cases)
        eod_end = source.index("  failure-safety)\n", eod_start)
        eod_source = source[eod_start:eod_end]
        self.assertIn("notify_agent_paper eod safe || true", eod_source)
        self.assertLess(eod_source.index("notify_agent_paper eod safe || true"), eod_source.index("cleanup_agent_paper_day"))

    def test_notification_receipt_false_sends_once_and_only_success_marks_delivered(self):
        source = paper_runtime_source()
        notify = source[source.index("notify_agent_paper() {"):source.index("agent_paper_alert() {")]
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            notify = notify.replace("/var/lib/aiql-host/agent-paper-notification.lock", (root / "notify.lock").as_posix())
            script = r'''set -euo pipefail
PAPER_CONTAINER=isolated
REGION=ap-east-2
ALERT_TOPIC=arn:aws:sns:ap-east-2:681311246911:fixture
date() { printf '2026-10-02\n'; }
flock() { :; }
docker() {
  printf 'docker:%s\n' "$*" >>"$TRACE"
  case "$*" in
    *'--notification-operation check'*) printf '%s\n' "$RECEIPT";;
    *'--notification-operation mark'*) printf '{"status":"observed"}\n';;
    *) return 99;;
  esac
}
aws() { printf 'aws:%s\n' "$*" >>"$TRACE"; return "$PUBLISH_RESULT"; }
''' + notify + '\nnotify_agent_paper review attention\n'
            scenario = root / "notification.sh"
            with scenario.open("w", encoding="utf-8", newline="\n") as stream:
                stream.write(script)
            bash = str(pathlib.Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git/bin/bash.exe") if os.name == "nt" else (shutil.which("bash") or "bash")
            for receipt, publish_result, succeeds, publishes, marks in (
                ('{"delivered":false}', 0, True, 1, 1),
                ('{"delivered":true}', 0, True, 0, 0),
                ('{"delivered":false}', 1, False, 1, 0),
                ('{"delivered":"false"}', 0, False, 0, 0),
                ('{"delivered":null}', 0, False, 0, 0),
                ('{"delivered":false}\n{"delivered":false}', 0, False, 0, 0),
            ):
                trace = root / "trace"
                trace.unlink(missing_ok=True)
                result = subprocess.run([bash, scenario.as_posix()], env=dict(os.environ, RECEIPT=receipt, PUBLISH_RESULT=str(publish_result), TRACE=str(trace)), capture_output=True, text=True, timeout=5)
                calls = trace.read_text().splitlines() if trace.exists() else []
                self.assertEqual(result.returncode == 0, succeeds, result.stderr + str(calls))
                self.assertEqual(sum(call.startswith("aws:sns publish") for call in calls), publishes, calls)
                self.assertEqual(sum("--notification-operation mark" in call for call in calls), marks, calls)

    def test_structured_operation_log_is_uploaded_out_of_band(self):
        wrapper = agent_paper_service_wrapper_source()
        uploader = agent_paper_log_uploader_source()
        self.assertIn("systemd-run", wrapper)
        self.assertIn("--no-block", wrapper)
        self.assertNotIn("aws logs", wrapper)
        self.assertNotIn("jq ", wrapper)
        self.assertIn("agent-paper-operation-log", uploader)
        self.assertIn('"put-log-events"', uploader)
        self.assertIn("sanitize_operation", uploader)

    def test_wrapper_completion_is_separate_from_same_day_sqlite_mirror(self):
        cases = (
            (0, "succeeded", "wrapped_command_succeeded", "succeeded"),
            (23, "succeeded", "wrapped_command_failed", "failed"),
            (23, "failed", "wrapped_command_failed", "failed"),
            (23, "none", "wrapped_command_failed", "failed"),
            (23, "sensitive", "wrapped_command_failed", "failed"),
        )
        for command_status, inner_status, reason, status in cases:
            with self.subTest(reason=reason):
                result = run_agent_paper_service_wrapper(command_status=command_status, inner_status=inner_status)
                self.assertEqual(result.returncode, 0 if command_status == 0 else 1, msg=result.stdout + result.stderr)
                inner_event = TEST_INNER_EVENTS.get(inner_status)
                expected_stderr = (f"AIQL_OPERATION_LOG {inner_event}\n" if inner_event else "") + TEST_WRAPPER_STDERR
                self.assertEqual(result.stderr, "")
                self.assertNotIn(expected_stderr, result.stdout)
                self.assertNotIn("wrapped stdout preserved", result.stdout)
                capture = next(
                    line.removeprefix("AIQL_TEST_CAPTURE=")
                    for line in result.stdout.splitlines()
                    if line.startswith("AIQL_TEST_CAPTURE=")
                )
                messages = [json.loads(event["message"]) for event in json.loads(capture)]
                mirrored = [message for message in messages if message.get("operation_log_schema_version") == 1]
                self.assertEqual([message["event_id"] for message in mirrored], [] if inner_status == "none" else ["event-1"])
                self.assertNotIn("event-older", capture)
                wrapper_events = [
                    message
                    for message in messages
                    if message.get("event_type") == "agent_paper_service_completed"
                ]
                self.assertEqual(len(wrapper_events), 1)
                event = wrapper_events[0]
                self.assertEqual(event["wrapper_log_schema_version"], 1)
                self.assertEqual(event["batch_id"], "agent-paper-log-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
                self.assertEqual(event["component"], "premarket")
                self.assertEqual(event["status"], status)
                self.assertEqual(event["service_status"], command_status)
                self.assertEqual(event["reason"], reason)
                self.assertRegex(event["occurred_at"], r"^\d{4}-\d{2}-\d{2}T")
                diagnostics = event["diagnostics"]
                self.assertEqual(diagnostics["mirrored_event_count"], 0 if inner_status == "none" else 1)
                self.assertFalse(any(key.startswith("last_inner") for key in diagnostics))
                self.assertNotIn("sensitive raw stderr", capture)
                self.assertNotIn("second diagnostic line", capture)
                self.assertNotIn("must-not-reach-cloudwatch", capture)

        replay = run_agent_paper_service_wrapper(
            command_status=23,
            inner_status="succeeded",
            wrapper_component="replay",
        )
        replay_capture = next(
            line.removeprefix("AIQL_TEST_CAPTURE=")
            for line in replay.stdout.splitlines()
            if line.startswith("AIQL_TEST_CAPTURE=")
        )
        replay_messages = [json.loads(event["message"]) for event in json.loads(replay_capture)]
        self.assertFalse(any(message.get("operation_log_schema_version") == 1 for message in replay_messages))
        replay_completion = next(message for message in replay_messages if message.get("event_type") == "agent_paper_service_completed")
        self.assertEqual(replay_completion["diagnostics"]["mirrored_event_count"], 0)

    def test_cloudwatch_details_keep_safe_decision_and_execution_diagnostics_only(self):
        expected_details = {
            "decision_details": {
                "exit_code": 0,
                "phase": "premarket",
                "action": "enter",
                "side": "Buy",
                "strategy_id": "tmf-foreign-positioning",
                "strategy_version": "1.0.0",
                "rationale": "foreign positioning supports the bounded entry",
                "model": "gpt-5.6-sol",
                "prompt_version": "1.2.0",
                "prompt_sha256": "a" * 64,
                "decision_sha256": "b" * 64,
                "input_sha256": "c" * 64,
            },
            "execution_details": {
                "contract": "TMFR1",
                "delivery_month": "202609",
                "observed_at": "2026-08-28T08:46:00+08:00",
                "evaluated_at": "2026-08-28T08:46:01+08:00",
                "reason": "protective_stop",
                "reason_code": "approved",
                "position": 1,
                "verified": True,
                "maximum_contracts": 1,
                "maximum_planned_loss_twd": 4000,
                "client_order_id": "agent-paper-20260828-entry",
                "quantity": 1,
                "position_effect": "Open",
                "price_type": "LMT",
                "state": "filled",
                "filled": True,
                "order_state": "filled",
                "loss_exceeded": False,
                "threshold_twd": 3920,
                "external_verified": True,
                "request_sha256": "d" * 64,
                "last_event_sha256": "e" * 64,
            },
        }
        for inner_status, expected in expected_details.items():
            with self.subTest(inner_status=inner_status):
                result = run_agent_paper_service_wrapper(command_status=0, inner_status=inner_status)
                self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
                capture = next(
                    line.removeprefix("AIQL_TEST_CAPTURE=")
                    for line in result.stdout.splitlines()
                    if line.startswith("AIQL_TEST_CAPTURE=")
                )
                messages = [json.loads(event["message"]) for event in json.loads(capture)]
                operation_event = next(message for message in messages if message.get("operation_log_schema_version") == 1)
                self.assertEqual(operation_event["details"], expected)
                self.assertNotIn("must-not-reach-cloudwatch", capture)
                self.assertNotIn("unknown_detail", operation_event["details"])
                self.assertNotIn("nested", operation_event["details"])

    def test_wrapper_logging_failure_cannot_fail_a_successful_paper_action(self):
        logging_failures = (
            {"aws_status": 19},
        )
        for failure in logging_failures:
            with self.subTest(failure=failure):
                result = run_agent_paper_service_wrapper(command_status=0, **failure)
                self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
        failed_result = run_agent_paper_service_wrapper(command_status=23, aws_status=19)
        self.assertEqual(failed_result.returncode, 1, msg=failed_result.stdout + failed_result.stderr)
        dispatch_failure = run_agent_paper_service_wrapper(
            command_status=0,
            dispatch_status=31,
            run_uploader_after_wrapper=False,
        )
        self.assertEqual(dispatch_failure.returncode, 0, msg=dispatch_failure.stdout + dispatch_failure.stderr)
        self.assertIn("AIQL_TEST_DISPATCHED=0", dispatch_failure.stdout)

    def test_wrapper_cloudwatch_upload_is_out_of_band_and_preserves_service_result(self):
        for command_status, expected_status in ((0, 0), (23, 1)):
            with self.subTest(command_status=command_status):
                result = run_agent_paper_service_wrapper(
                    command_status=command_status,
                    aws_delay_seconds=2,
                    run_uploader_after_wrapper=False,
                )
                self.assertEqual(result.returncode, expected_status, msg=result.stdout + result.stderr)
                # Prove the dependency is out of the service path. Whole-harness
                # wall time includes fixture setup and ARM emulation overhead.
                self.assertIn("AIQL_TEST_AWS_CALL_COUNT=0", result.stdout)
                self.assertIn("AIQL_TEST_DISPATCHED=1", result.stdout)
                dispatch = next(line.split("=", 1)[1] for line in result.stdout.splitlines() if line.startswith("AIQL_TEST_DISPATCH_ARGS="))
                self.assertEqual(dispatch.split(",")[0], "capture")
                self.assertEqual(dispatch.split(",")[3], str(command_status))
                self.assertNotIn("wrapped stdout preserved", result.stdout)
                self.assertEqual(result.stderr, "")

        uploaded = run_agent_paper_service_wrapper(command_status=23)
        self.assertEqual(uploaded.returncode, 1, msg=uploaded.stdout + uploaded.stderr)
        capture = next(
            line.removeprefix("AIQL_TEST_CAPTURE=")
            for line in uploaded.stdout.splitlines()
            if line.startswith("AIQL_TEST_CAPTURE=")
        )
        uploaded_messages = [json.loads(event["message"]) for event in json.loads(capture)]
        self.assertTrue(
            any(message.get("event_type") == "agent_paper_service_completed" for message in uploaded_messages)
        )

        retained = run_agent_paper_service_wrapper(
            command_status=23,
            inner_status="sensitive",
            aws_status=19,
        )
        safe_spool = next(
            line.removeprefix("AIQL_TEST_SPOOL=")
            for line in retained.stdout.splitlines()
            if line.startswith("AIQL_TEST_SPOOL=")
        )
        self.assertNotIn("sensitive raw stderr", safe_spool)
        self.assertNotIn("must-not-reach-cloudwatch", safe_spool)
        self.assertIn("AIQL_TEST_UPLOADER_STATUS=1", retained.stdout)

        preexisting = run_agent_paper_service_wrapper(
            command_status=23,
            preexisting_safe_target=True,
        )
        self.assertEqual(preexisting.returncode, 1, msg=preexisting.stdout + preexisting.stderr)
        self.assertIn("AIQL_TEST_CAPTURE_STATUS=0", preexisting.stdout)

    def test_wrapper_uses_one_capture_and_one_global_retrying_uploader(self):
        source = (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        wrapper = agent_paper_service_wrapper_source()
        self.assertIn("systemd-run", wrapper)
        self.assertIn("--no-block", wrapper)
        self.assertIn("--collect", wrapper)
        self.assertIn("TimeoutStartSec=", wrapper)
        self.assertIn("Restart=on-failure", wrapper)
        self.assertIn("RestartSec=1s", wrapper)
        self.assertIn("StartLimitIntervalSec=30s", wrapper)
        self.assertIn("StartLimitBurst=5", wrapper)
        self.assertIn("Restart=on-failure", source)
        self.assertIn("RestartSec=60s", source)
        self.assertIn("StartLimitIntervalSec=0", source)
        self.assertNotIn("tee -a", wrapper)
        self.assertNotIn("\nwait ", wrapper)
        self.assertIn("install_agent_paper_logging || true", source)
        self.assertIn("aiql-agent-paper-log-uploader.path.pending", source)
        self.assertIn("PathChanged=/var/lib/aiql-host/agent-paper-log-spool", source)
        self.assertIn("PathExistsGlob=/var/lib/aiql-host/agent-paper-log-spool/*.json", source)
        self.assertIn("fcntl.LOCK_EX | fcntl.LOCK_NB", source)
        self.assertIn("except BlockingIOError", source)
        self.assertNotIn("/run/aiql-agent-paper-log-raw", wrapper)
        self.assertNotIn("mktemp", wrapper)
        self.assertIn("sqlite3.connect(uri, uri=True", source)
        self.assertIn("?mode=ro", source)
        self.assertIn("AIQL_AGENT_PAPER_OPERATION_DB", source)
        self.assertIn("AIQL_AGENT_PAPER_TRADING_DATE", source)
        self.assertIn("ZoneInfo(\"Asia/Taipei\")", source)
        self.assertIn("events = [] if component == \"replay\" else sqlite_events()", source)
        self.assertNotIn("last_inner_", source)
        self.assertNotIn("journalctl", source)
        self.assertIn('>/dev/null 2>&1', wrapper)
        self.assertIn('glob("*.pending")', source)
        self.assertIn("timeout --signal=KILL 2s systemctl", source)
        remove_old = source.index("rm -f /usr/local/bin/aiql-agent-paper-log-uploader")
        create_new = source.index("temporary=$(mktemp /usr/local/bin/.aiql-agent-paper-log-uploader")
        self.assertLess(remove_old, create_new)
        self.assertIn('"batch_id": batch_id', source)
        self.assertIn("PENDING_TTL_SECONDS", source)
        self.assertIn("sqlite-v1", source)
        self.assertLess(
            source.index("systemctl is-active --quiet aiql-agent-paper-log-uploader.path"),
            source.index("printf '%s\\n' sqlite-v2"),
        )

    def test_spool_lock_contention_is_retryable(self):
        result = run_agent_paper_service_wrapper(
            command_status=23,
            lock_contention=True,
        )
        self.assertEqual(result.returncode, 1, msg=result.stdout + result.stderr)
        self.assertIn("AIQL_TEST_UPLOADER_STATUS=1", result.stdout)
        self.assertIn("AIQL_TEST_CAPTURE_STATUS=1", result.stdout)
        self.assertIn("AIQL_TEST_SAFE_SPOOL_COUNT=0", result.stdout)

    def test_safe_spool_backlog_is_bounded_when_cloudwatch_is_unavailable(self):
        result = run_agent_paper_service_wrapper(
            command_status=0,
            aws_status=19,
            safe_backlog_files=24,
        )
        self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
        count = int(
            next(
                line.removeprefix("AIQL_TEST_SAFE_SPOOL_COUNT=")
                for line in result.stdout.splitlines()
                if line.startswith("AIQL_TEST_SAFE_SPOOL_COUNT=")
            )
        )
        total_bytes = int(
            next(
                line.removeprefix("AIQL_TEST_SAFE_SPOOL_BYTES=")
                for line in result.stdout.splitlines()
                if line.startswith("AIQL_TEST_SAFE_SPOOL_BYTES=")
            )
        )
        self.assertLessEqual(count, 16)
        self.assertLessEqual(total_bytes, 4 * 1024 * 1024)

        draining = run_agent_paper_service_wrapper(
            command_status=0,
            safe_backlog_files=6,
        )
        self.assertEqual(draining.returncode, 0, msg=draining.stdout + draining.stderr)
        source = (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        self.assertIn("return 1 if diagnostics_pending or remaining is True or remaining == 1 else 0", source)


    def test_cloudwatch_diagnostic_retention_is_ninety_days(self):
        template = (ROOT / "deploy/aws/template.yaml").read_text(encoding="utf-8")
        start = template.index("  RuntimeLogGroup:")
        end = template.index("\n  AlertTopic:", start)
        self.assertIn("RetentionInDays: 90", template[start:end])

    def test_formal_control_plane_exposes_one_day_paper_timeline(self):
        source = paper_runtime_source()
        workflow = (ROOT / ".github/workflows/cloud-operations.yml").read_text(encoding="utf-8")
        self.assertIn("agent-paper-timeline", workflow)
        self.assertIn("agent-paper-timeline", source)
        self.assertIn("paper-day timeline", source)
        self.assertIn("operation-log.sqlite3", source)

    def test_replay_is_manual_isolated_simulation_and_requires_safe_pause(self):
        source = paper_runtime_source()
        workflow = (ROOT / ".github/workflows/cloud-operations.yml").read_text(encoding="utf-8")
        self.assertIn("agent-paper-replay-entry", workflow)
        self.assertIn("agent-paper-replay-entry", source)
        self.assertIn('load_replay_command "$1"', source)
        self.assertIn("--confirm-simulation", source)
        self.assertIn("agent-paper-replay-", source)
        self.assertIn("require_agent_paper_runtime_safe_paused", source)
        self.assertNotIn('test "$current_hhmm" -ge 1400', source)
        self.assertIn("/replays/$replay_id.sqlite3", source)

    def test_each_replay_attempt_gets_a_unique_broker_identity(self):
        source = paper_runtime_source()
        replay_start = source.index("  replay-entry)\n")
        replay_end = source.index("  alert)\n", replay_start)
        replay_source = source[replay_start:replay_end]
        self.assertIn("/proc/sys/kernel/random/uuid", replay_source)
        self.assertIn('${decision_sha:0:6}${replay_nonce:0:12}', replay_source)
        self.assertNotIn('${decision_sha:0:12}"', replay_source)

    def test_aws_stages_and_revalidates_the_exact_input_with_each_decision(self):
        template = paper_runtime_source()
        self.assertIn('input_target="$inbox_root/$trading_date/$phase.input.json"', template)
        self.assertIn('--input-snapshot "/opt/aiql/workspace/automation/agent-paper-inbox/$trading_date/$phase.input.json.pending"', template)
        self.assertIn('--input-snapshot "/opt/aiql/workspace/automation/agent-paper-inbox/$trading_date/$phase.input.json"', template)
        self.assertEqual(template.count("--require-runtime-image"), 2)
        self.assertGreaterEqual(template.count('accept_decision "$phase"'), 2)
        self.assertIn('--intraday-input-snapshot "/opt/aiql/workspace/automation/agent-paper-inbox/$trading_date/intraday.input.json"', template)

    def test_pre_activation_rehearsal_stays_outside_operational_inboxes(self):
        template = paper_runtime_source()
        rehearsal = template.split("rehearse_agent_paper_decision() {", 1)[1].split("cleanup_agent_paper_day() {", 1)[0]
        self.assertIn("handoff_args=(paper-day accept-decision --environment development", rehearsal)
        self.assertIn('--operation-log-db "/opt/aiql/workspace/exports/agent-paper-inputs/qa/$release_id/capture-trace.sqlite3"', rehearsal)
        self.assertIn('--decision "/opt/aiql/workspace/exports/agent-paper-inputs/qa/$release_id/$phase-output/paper-decision.json"', rehearsal)
        self.assertIn('handoff_args+=(--premarket-decision "$premarket_container")', rehearsal)
        self.assertIn('quant-cloud-runtime "${handoff_args[@]}"', rehearsal)
        self.assertNotIn("stage_decision", rehearsal)
        self.assertIn("--tmpfs /opt/aiql/workspace/automation/agent-paper-inbox", rehearsal)
        self.assertNotIn("source=/srv/aiql/paper/workspace/automation/agent-paper-inbox", rehearsal)
        self.assertIn('qa_root="/srv/aiql/paper/exports/agent-paper-inputs/qa/$release_id"', template)
        self.assertIn('rehearse_agent_paper_decision "$2" "$CONTROL_CONTEXT" "$CONTROL_CONTEXT_HOST" "$release_id"', template)
        self.assertNotIn('rehearse_agent_paper_decision "$2" "$CONTROL_CONTEXT" "$CONTROL_CONTEXT_HOST" "$release_id"\n                  stage_decision', template)
        self.assertIn("agent-paper-rehearse-premarket-input", template)
        self.assertIn("agent-paper-rehearse-intraday-input", template)
        self.assertIn("agent-paper-prepare-release", template)
        self.assertIn('load_prepare_command "$1"', template)
        self.assertIn("Experimental Paper release create failed:", template)
        self.assertIn("release_not_found", template)
        self.assertIn('release_probe=$(run_ops release diff --release-id "$release_id"', template)
        self.assertIn('test "$(printf \'%s\' "$release_probe" | jq -er \'.data.state\')" = draft', template)
        self.assertIn('rm -f "$manifest_host_path"', template)
        self.assertIn("Experimental Paper release verification failed:", template)
        self.assertIn("release amend-draft-bindings", template)
        self.assertIn("mapfile -t amendment_bindings", template)
        self.assertIn("--allow-runtime-image", template)
        self.assertIn('--previous-manifest "$manifest_path.previous"', template)
        self.assertIn('tool.ops|tool_registry)', template)
        self.assertIn('amendment_args+=(--allow-binding "$binding_name")', template)
        self.assertIn("Experimental Paper draft contains non-amendable drift", template)
        self.assertNotIn("--allow-binding tool.ops --allow-binding tool_registry", template)
        self.assertIn('mv "$manifest_backup" "$manifest_host_path"', template)
        self.assertIn("Experimental Paper draft manifest amendment failed:", template)
        self.assertIn("Experimental Paper entry activation failed:", template)
        self.assertIn("Experimental Paper context installation failed:", template)
        self.assertIn("Experimental Paper activation failed at:", template)
        self.assertIn("release retire", template)
        self.assertIn("require_activatable_release", template)
        self.assertIn("require_agent_paper_runtime_safe_paused", template)
        self.assertIn("disable_agent_paper_runtime", template)
        self.assertIn('systemctl is-enabled "$unit"', template)
        self.assertIn('systemctl is-active "$unit"', template)
        self.assertIn('test ! -e "$CONTROL_ROOT/agent-paper-runtime-context.json"', template)
        self.assertGreaterEqual(template.count("disable_agent_paper_runtime"), 4)
        self.assertIn("safety failure pause could not prove safe-paused state", template)
        self.assertNotIn("release pause-canary", template)
        activate_start = template.index("  activate)\n")
        activate_case = template[activate_start:template.index("  deactivate)\n", activate_start)]
        self.assertIn("require_activatable_release", activate_case)
        self.assertNotIn("prepare_experimental_paper_release", activate_case)

    def test_runtime_control_artifacts_use_the_existing_automation_mount(self):
        template = paper_runtime_source()
        self.assertIn(
            "workspace/automation/runtime-control/releases/", template
        )
        self.assertIn(
            "workspace/automation/runtime-control/experimental-paper-entries/",
            template,
        )
        self.assertNotIn(
            'test("^workspace/releases/[A-Za-z0-9._-]+[.]yaml$")', template
        )
        self.assertNotIn(
            'test("^workspace/experimental-paper/entries/[A-Za-z0-9._-]+[.]json$")',
            template,
        )

    def test_release_binds_runtime_image_not_go_sources_absent_from_final_image(self):
        ops_source = (ROOT / "tools/ops/bin/ops.py").read_text(encoding="utf-8")
        hybrid_start = ops_source.index(
            'control_plane.get("kind") == "experimental_paper_hybrid"'
        )
        hybrid_end = ops_source.index("\n    def require(", hybrid_start)
        hybrid_gate = ops_source[hybrid_start:hybrid_end]
        for unavailable_source in (
            "cmd/quant-cloud-runtime/main.go",
            "internal/agentpaper/context.go",
            "internal/agentpaper/session.go",
            "internal/agentpaperexecution/agent_runner.go",
            "internal/agentpaperexecution/agent_executor.go",
            "internal/opsruntime/agent_paper.go",
        ):
            self.assertNotIn(unavailable_source, hybrid_gate)
        self.assertIn('manifest.get("runtime", {}).get("exact_image_digest"', hybrid_gate)
        self.assertIn("@sha256:", hybrid_gate)

    def test_eod_safety_reduces_risk_before_context_or_sqlite_evidence(self):
        source = (ROOT / "internal/agentpaperexecution/agent_runner.go").read_text(encoding="utf-8")
        safety_source = source[source.index("func RunAgentEODSafety"):]
        risk_first_source = source[
            source.index("func performBoundAgentEODSafetyActions"):
            source.index("func RunAgentEODSafety")
        ]
        # Context may supply identity, but its absence must retain the bounded
        # failure-safety path. The Go stale-position regression executes that path.
        self.assertIn("BindExecutionOwner", risk_first_source)
        self.assertIn("if !config.FailureTriggered", risk_first_source)
        self.assertNotIn("Resolve(paperday.ActionFailureSafety", risk_first_source)
        self.assertLess(safety_source.index("executor.Close"), safety_source.index("opsruntime.Open"))
        self.assertIn("deferredAgentJournal", safety_source)
        self.assertIn("plan.Schedules.EndOfDaySafetyID", safety_source)
        self.assertIn("plan.Schedules.FailureSafetyID", safety_source)
        self.assertIn("plan.Schedules.RuntimeID", safety_source)
        self.assertIn("store.Claim", safety_source)
        self.assertIn("store.Terminal", safety_source)

        contract = yaml.safe_load((ROOT / "workspace/automation/contracts/tmf-foreign-positioning-agent-paper-daily-1.0.0.yaml").read_text(encoding="utf-8"))
        schedules = {item["schedule_id"]: item for item in contract["schedules"]}
        self.assertIn("agent-paper-failure-safety", schedules)
        self.assertIn("agent-paper-eod-safety", schedules)
        self.assertIn("safe_cash", schedules["agent-paper-eod-safety"]["allowed_outcomes"])

    def test_session_failure_has_independent_flatten_and_one_daily_alert(self):
        template = paper_runtime_source()
        self.assertIn("OnFailure=aiql-agent-paper-failure-safety.service", template)
        self.assertIn("ExecStopPost=", template)
        self.assertIn("aiql-agent-paper-service eod failure-safety", template)
        self.assertIn("--failure-triggered", template)
        self.assertIn('flock -x 7', template)
        self.assertIn('SAFETY_LOCK=', template)
        self.assertIn("quant-cloud-runtime paper-day notification", template)
        self.assertIn("agent-paper-notification.lock", template)
        failure_start = template.index("  failure-safety)\n")
        failure_case = template[failure_start:template.index("esac", failure_start)]
        action_cases = template.index('case "$action" in', template.index('CONTROL_OBJECT_KEY=""'))
        eod_start = template.index("  eod-safety)\n", action_cases)
        eod_case = template[eod_start:failure_start]
        self.assertIn("if ! run_safety true", failure_case)
        self.assertIn("disable_agent_paper_runtime", failure_case)
        self.assertIn("safety failure pause could not prove safe-paused state", failure_case)
        self.assertIn("if ! run_safety false; then", eod_case)
        self.assertIn("disable_agent_paper_runtime || true", eod_case)
        self.assertNotIn("run_safety false\n                  if ! disable_agent_paper_runtime", eod_case)

    def test_regime_shadow_is_post_acceptance_retryable_and_has_no_failure_safety(self):
        template = paper_runtime_source()
        host_control = (ROOT / "deploy/host/aiql-host").read_text(encoding="utf-8")
        self.assertIn("aiql-agent-paper-regime-shadow.service", template)
        shadow_unit = template[
            template.index("[Unit]\nDescription=Record passive TX-derived TMF Regime shadow"):
            template.index("AGENT_PAPER_REGIME_SHADOW_SERVICE")
        ]
        self.assertNotIn("OnFailure=", shadow_unit)
        self.assertNotIn("regime-shadow.timer", template)
        self.assertIn("systemctl start --no-block aiql-agent-paper-regime-shadow.service", template)
        self.assertIn("RecordDailyRegimeShadow", (ROOT / "cmd/quant-cloud-runtime/main.go").read_text(encoding="utf-8"))
        self.assertIn("flock -x 8", template)
        runtime = (ROOT / "cmd/quant-cloud-runtime/main.go").read_text(encoding="utf-8")
        accepted = runtime[runtime.index('case "accept-selection":'):runtime.index('case "accept-decision":')]
        self.assertNotIn("ObserveRegimeShadow", accepted)
        self.assertIn('case "regime-shadow":', runtime)
        self.assertIn('case "rehearse-active-selection":', runtime)
        self.assertIn("isolated_active_selection_and_acceptance", template)
        self.assertIn("Active selector rehearsal evidence", template)
        self.assertIn('(.status=="observed" or .status=="not_observed")', template)
        self.assertIn("Regime shadow rehearsal evidence", template)
        self.assertIn("verify_daily_selector_candidate", host_control)
        self.assertIn("AIQL_PAPER_STAGE=verify_selector", template)

    def test_daily_paper_contract_keeps_safe_and_cash_days_active(self):
        contract = yaml.safe_load(
            (ROOT / "workspace/automation/contracts/tmf-foreign-positioning-agent-paper-daily-1.0.0.yaml").read_text(encoding="utf-8")
        )
        self.assertEqual(contract["operation_mode"], "daily_until_human_pause_or_safety_failure")
        self.assertTrue(contract["daily_acceptance"]["cash_only_day_counts_as_completion"])
        self.assertTrue(contract["daily_acceptance"]["safe_day_keeps_future_schedules_active"])
        self.assertTrue(contract["daily_acceptance"]["minor_transport_failure_retries_next_trading_day"])
        self.assertTrue(contract["daily_acceptance"]["safety_failure_pauses_future_schedules"])


if __name__ == "__main__":
    unittest.main()
