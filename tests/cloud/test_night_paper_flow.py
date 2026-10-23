"""Run the data-only night adapter and its diagnostic recorder in isolation."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
BASH = shutil.which("bash") if os.name != "nt" else r"C:\Program Files\Git\bin\bash.exe"


def signal(regime="Bull", side="flat"):
    return {"status":"ok","data":{"strategy_id":"tmf-day-price-shock-night-reversal","strategy_version":"0.2.0","risk_approved":False,"execution_authorized":False,"signal":{"as_of":"2026-09-24","regime_direction_evidence":regime,"regime_applicable_evidence":regime=="Bull","raw_signal":side,"signal_near_contract":"202610","execution_contract_rule":"same_explicit_near_contract_if_still_near_and_expiry_safe","future_execution_prices_read":False}}}


@unittest.skipUnless(shutil.which("jq"), "Host jq required")
class NightPaperFlowTests(unittest.TestCase):
    def run_night(self, payload, action="collect_night_signal", failure="", exchange_date="2026-09-29", cache=None, today="2026-09-24"):
        source=(ROOT/"deploy/host/aiql-paper-tools").read_text(encoding="utf-8")
        start=source.index("paper_night_stage() {") if "paper_night_stage() {" in source else source.index("portfolio_night_open() {")
        functions=source[start:source.index("\nread_agent_market_roots() {",start)]
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            (root/"deployments").mkdir()
            (root/"deployments/paper.current").write_text("sha256:"+"a"*64)
            (root/"runtime-context.json").write_text('{"operational_release_id":"fixture-release"}')
            functions=functions.replace("/srv/aiql/",root.as_posix()+"/")
            if cache is not None:
                evidence=root/"paper/workspace/data/market/session-evidence/tmf-2026-09-24-fixture-release.json"
                evidence.parent.mkdir(parents=True)
                evidence.write_text(json.dumps(cache))
            script=r'''set -euo pipefail
PAPER_CONTAINER=isolated
RUNTIME_CONTEXT_HOST="$TEST_ROOT/runtime-context.json"
jq() { command jq "$@" | tr -d '\r'; }
date() { case "$*" in *iso-8601*) printf '2026-09-24T15:00:02+08:00';; *) printf '%s' "$TODAY";; esac; }
python3() { printf '202611'; }
portfolio_exchange_date() { printf '%s' "$EXCHANGE_DATE"; }
portfolio_program_path() { printf 'workspace/automation/runtime-control/contexts/fixture.json'; }
portfolio_runtime_call() { printf 'runtime:%s\n' "$*" >>"$TRACE"; }
install_agent_paper_logging() { :; }
install() { mkdir -p "${@: -1}"; }
chown() { :; }
docker() {
 printf 'docker:%s\n' "$*" >>"$TRACE"
 case "$*" in
  *'broker simulation-instrument'*) printf 'SDK PRIVATE CONNECTION EVENT\n{"data":{"instrument":{"delivery_month":"202610"}}}\n';;
  *'quant-host-tool market contracts'*)
    if test "$FAILURE" = contracts; then printf '{"status":"error","error":{"code":"contracts_unavailable","message":"PRIVATE_SECRET"}}'; return 4; fi
    if test "$FAILURE" = gapped_contracts; then
      printf 'SDK PRIVATE CONNECTION EVENT\n{"status":"ok","data":{"source":"sinopac_shioaji","source_environment":"production_market_data","product":"TMF","read_only":true,"account_queries":false,"order_effect":"none","contracts":[{"code":"TMFJ6","delivery_month":"202610","canonical_contract":"TMF202610"},{"code":"TMFL6","delivery_month":"202612","canonical_contract":"TMF202612"}]}}\n'
    else
      printf 'SDK PRIVATE CONNECTION EVENT\n{"status":"ok","data":{"source":"sinopac_shioaji","source_environment":"production_market_data","product":"TMF","read_only":true,"account_queries":false,"order_effect":"none","contracts":[{"code":"TMFJ6","delivery_month":"202610","canonical_contract":"TMF202610"},{"code":"TMFK6","delivery_month":"202611","canonical_contract":"TMF202611"}]}}\n'
    fi;;
  *'quant-host-tool market session-evidence'*)
    if test "$FAILURE" = market || test "$FAILURE" = unsafe_cash; then printf 'PRIVATE_STDERR' >&2; printf '{"status":"error","error":{"code":"day_session_incomplete","message":"PRIVATE_SECRET"}}'; return 4; fi
    if test "$FAILURE" = market_zero_exit; then printf '{"status":"error","error":{"code":"day_session_incomplete","message":"PRIVATE_SECRET"}}'; return 0; fi
    if test "$FAILURE" = gapped_contracts; then printf '{"status":"error","error":{"code":"contract_pair_not_adjacent","message":"PRIVATE_SECRET"}}'; return 4; fi
    printf 'SDK PRIVATE CONNECTION EVENT\n{"status":"ok"}\n';;
  *'/market.py session-evidence'*) printf '{"status":"error","error":{"code":"secret_unavailable"}}'; return 3;;
  *'/backtest.py signal'*)
    if test "$FAILURE" = corrupt_cache && test ! -f "$TEST_ROOT/refreshed"; then
      touch "$TEST_ROOT/refreshed"
      printf '{"status":"error","error":{"code":"operational_session_evidence_hash_mismatch"}}'; return 4
    fi
    if test "$FAILURE" = signal; then printf '{"status":"error","error":{"code":"operational_session_evidence_invalid","message":"PRIVATE_SECRET"}}'; return 4; fi
    printf '%s' "$RAW";;
  *'paper-portfolio open '*) printf 'ORDER_ATTEMPT\n' >>"$TRACE"; test "$FAILURE" != open;;
  *) printf 'UNEXPECTED\n' >>"$TRACE"; return 99;;
 esac
}
''' + functions + r'''
paper_night_stage() { printf 'stage:%s\n' "$*" >>"$TRACE"; }
require_night_input_rehearsal() { :; }
acquire_portfolio_input_lock() { :; }
historical_night_exchange_date() { printf '2026-09-29'; }
''' + action + (' 2026-09-24\n' if action=="portfolio_night_input_rehearsal" else ' 2026-09-24 2026-09-29\n')
            env=dict(os.environ,TRACE=str(root/"trace"),RAW=json.dumps(payload),FAILURE=failure,TEST_ROOT=str(root),EXCHANGE_DATE=exchange_date,TODAY=today)
            scenario=root/"scenario.sh"
            scenario.write_text(script,encoding="utf-8",newline="\n")
            result=subprocess.run([BASH,scenario.as_posix()],env=env,capture_output=True,text=True,timeout=10)
            trace=(root/"trace").read_text() if (root/"trace").exists() else ""
            created=list(root.rglob("*-night.json"))
            return result,trace,len(created)

    def test_flat_is_cash_for_every_regime_and_uses_host_market_gateway(self):
        for regime in ("Bull","Sideway","Bear","uncertain"):
            with self.subTest(regime=regime):
                payload=signal(regime)
                payload["data"]["signal"]["signal_near_contract"]=None
                result,trace,files=self.run_night(payload)
                self.assertEqual(result.returncode,0,result.stderr+trace)
                self.assertEqual(json.loads(result.stdout)["data"]["signal"]["raw_signal"],"flat")
                self.assertIn("quant-host-tool market session-evidence",trace)
                self.assertIn("--near-contract TMFJ6 --next-contract TMFK6",trace)
                self.assertNotIn("/market.py session-evidence",trace)
                self.assertNotIn("ORDER_ATTEMPT",trace)
                self.assertEqual(files,0)

    def test_host_tool_boundary_keeps_only_the_final_json_envelope(self):
        result,trace,files=self.run_night(signal("Bull","flat"))
        self.assertEqual(result.returncode,0,result.stderr+trace)
        self.assertNotIn("SDK PRIVATE CONNECTION EVENT",result.stdout+result.stderr)
        self.assertEqual(files,0)


    def test_invalid_or_ineligible_entries_never_reach_open(self):
        for payload in (signal("Sideway","long"),signal("Bear","short"),{"status":"ok"},signal("Bull","unknown"),signal("PRIVATE_SECRET","flat")):
            result,trace,files=self.run_night(payload)
            self.assertNotEqual(result.returncode,0,result.stderr+trace)
            self.assertNotIn("ORDER_ATTEMPT",trace)
            self.assertEqual(files,0)

    def test_failed_evidence_cache_is_refetched_before_signal(self):
        for cache in ({"status":"error","error":{"code":"internal_error"}}, {}, {"status":"ok","data":{"date":"2026-09-23"}}):
            result,trace,files=self.run_night(signal("Bull","flat"),cache=cache)
            self.assertEqual(result.returncode,0,result.stderr+trace)
            self.assertIn("quant-host-tool market session-evidence",trace)
            self.assertNotIn("ORDER_ATTEMPT",trace)

    def valid_cache(self, historical=False):
        return {"tool":"market","command":"session-evidence","status":"ok","data":{
            "date":"2026-09-24","product":"TMF","session":"day","source":"sinopac_shioaji",
            "source_environment":"production_market_data","session_complete":True,"read_only":True,
            "account_queries":False,"subscribe_trade":False,"order_effect":"none",
            "historical_rehearsal":historical,"contracts":[{},{}]}}

    def test_good_current_cache_is_reused_and_replay_cache_cannot_enter(self):
        result,trace,_=self.run_night(signal("Bull","flat"),cache=self.valid_cache())
        self.assertEqual(result.returncode,0,result.stderr+trace)
        self.assertNotIn("quant-host-tool market session-evidence",trace)
        result,trace,_=self.run_night(signal("Bull","flat"),cache=self.valid_cache(True))
        self.assertEqual(result.returncode,0,result.stderr+trace)
        self.assertIn("quant-host-tool market session-evidence",trace)

    def test_corrupt_header_valid_cache_gets_only_one_refresh(self):
        result,trace,_=self.run_night(signal("Bull","flat"),failure="corrupt_cache",cache=self.valid_cache())
        self.assertEqual(result.returncode,0,result.stderr+trace)
        self.assertEqual(trace.count("quant-host-tool market session-evidence"),1)
        self.assertEqual(trace.count("/backtest.py signal"),2)


    @unittest.skipIf(os.name=="nt", "Native Linux flock semantics")
    def test_rehearsal_cannot_delete_another_night_cache_writer(self):
        source=(ROOT/"deploy/host/aiql-paper-tools").read_text()
        start=source.index("acquire_portfolio_input_lock() {")
        function=source[start:source.index("\nportfolio_night_input_rehearsal() {",start)]
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            cache=root/"evidence.json"
            cache.write_text("successful-first-request")
            prefix='set -euo pipefail\nPORTFOLIO_RUNTIME_LOCK="'+str(root/"portfolio.lock")+'"\n'+function+'\nacquire_portfolio_input_lock\n'
            writer=subprocess.Popen([BASH,"-c",prefix+'printf "locked\\n"; read -r release'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
            try:
                self.assertEqual(writer.stdout.readline().strip(),"locked")
                contender=subprocess.run([BASH,"-c",prefix+'rm -f "'+str(cache)+'"'],capture_output=True,text=True,timeout=3)
                self.assertNotEqual(contender.returncode,0)
                self.assertEqual(cache.read_text(),"successful-first-request")
            finally:
                writer.communicate("release\n",timeout=3)


    def test_night_input_rehearsal_never_reconciles_or_opens_even_with_entry_signal(self):
        for side in ("flat","long","short"):
            with self.subTest(side=side):
                result,trace,files=self.run_night(signal("Bull",side),"portfolio_night_input_rehearsal")
                self.assertEqual(result.returncode,0,result.stderr+trace)
                self.assertIn('"orders_submitted":0',result.stdout)
                self.assertNotIn("runtime:reconcile",trace)
                self.assertNotIn("ORDER_ATTEMPT",trace)
                self.assertNotIn("authorization",trace.lower())
                self.assertNotIn("--allow-historical-rehearsal",trace)
                self.assertIn('"evidence_mode":"current"',result.stdout)
                self.assertEqual(files,0)

    def test_data_and_signal_failures_are_bounded_and_do_not_open(self):
        for failure in ("contracts","gapped_contracts","market","market_zero_exit","signal"):
            result,trace,files=self.run_night(signal("Bull","long"),failure=failure)
            self.assertNotEqual(result.returncode,0,result.stderr+trace)
            self.assertNotIn("ORDER_ATTEMPT",trace)
            self.assertNotIn("PRIVATE_SECRET",result.stdout+result.stderr)
            self.assertNotIn("PRIVATE_STDERR",result.stdout+result.stderr)
            self.assertIn("stage:night_",trace)
            if failure == "market_zero_exit":
                self.assertIn("stage:night_session_evidence failed",trace)
            self.assertEqual(files,0)

    def test_historical_rehearsal_failure_is_marked_replay(self):
        result,trace,files=self.run_night(signal("Bull","long"),action="portfolio_night_input_rehearsal",failure="market")
        self.assertNotEqual(result.returncode,0)
        self.assertIn("stage:night_session_evidence failed",trace)
        self.assertIn("historical-rehearsal",trace)
        self.assertNotIn("ORDER_ATTEMPT",trace)
        self.assertEqual(files,0)

    def test_same_day_rehearsal_uses_current_data_but_keeps_failures_replay_only(self):
        result,trace,_=self.run_night(signal(),action="portfolio_night_input_rehearsal",failure="market")
        self.assertNotEqual(result.returncode,0)
        self.assertNotIn("--allow-historical-rehearsal",trace)
        self.assertIn("historical-rehearsal",trace)

    def test_prior_day_rehearsal_retains_explicit_historical_scope(self):
        result,trace,_=self.run_night(signal(),action="portfolio_night_input_rehearsal",today="2026-09-25")
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn("--allow-historical-rehearsal",trace)
        self.assertIn('"evidence_mode":"historical-rehearsal"',result.stdout)



    def test_rehearsal_guard_delegates_pause_proof_to_go_before_tools(self):
        source=(ROOT/"deploy/host/aiql-paper-tools").read_text(encoding="utf-8")
        function=source[source.index("require_night_input_rehearsal() {"):source.index("cleanup_control() {")]
        function=function.replace("/usr/local/bin/aiql-agent-paper", "controller")
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            script='set -euo pipefail\ncontroller() { test "$*" = assert-paused; printf checked >"$TRACE"; test "$FAILURE" != paused; }\n'+function+'\nrequire_night_input_rehearsal "$REQUEST_DATE"\n'
            scenario=root/"guard.sh";scenario.write_text(script,encoding="utf-8",newline="\n")
            for failure,day,allowed,checked in (("","2026-09-24",True,True),("paused","2026-09-24",False,True),("","invalid",False,False)):
                trace=root/"trace";trace.unlink(missing_ok=True)
                result=subprocess.run([BASH,scenario.as_posix()],env=dict(os.environ,FAILURE=failure,REQUEST_DATE=day,TRACE=str(trace)),capture_output=True,text=True,timeout=5)
                self.assertEqual(result.returncode==0,allowed,result.stderr)
                self.assertEqual(trace.exists(),checked)

    def test_fresh_instrument_delivery_must_match_entry_signal_near(self):
        for side in ("long","short"):
            payload=signal("Bull",side)
            payload["data"]["signal"]["signal_near_contract"]="202611"
            result,trace,files=self.run_night(payload)
            self.assertNotEqual(result.returncode,0,result.stderr+trace)
            self.assertIn("broker simulation-instrument",trace)
            self.assertIn("stage:night_validation failed",trace)
            self.assertNotIn("ORDER_ATTEMPT",trace)
            self.assertEqual(files,0)

    def test_diagnostic_failure_preserves_json_stdin_and_cannot_stop_the_service(self):
        source=(ROOT/"deploy/host/aiql-paper-tools").read_text(encoding="utf-8")
        function=source[source.index("paper_night_stage() {"):source.index("paper_host_tool_json() {")]
        payload=json.dumps({"error":{"code":"secret_unavailable","message":"PRIVATE_SECRET"}})
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);capture=root/"captured.json"
            script=r'''set -euo pipefail
test() { if [[ "$1" = -f ]]; then return 0; fi; builtin test "$@"; }
timeout() { cat >"$CAPTURE"; return 73; }
''' + function + '\npaper_night_stage night_signal failed 2026-09-29 "$PAYLOAD"\nprintf continued\n'
            scenario=root/"diagnostic.sh";scenario.write_text(script,encoding="utf-8",newline="\n")
            result=subprocess.run([BASH,scenario.as_posix()],env=dict(os.environ,CAPTURE=str(capture),PAYLOAD=payload),capture_output=True,text=True,timeout=5)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertTrue(result.stdout.endswith("continued"))
            self.assertNotIn("PRIVATE_SECRET",result.stdout)
            self.assertEqual(json.loads(result.stdout.splitlines()[0])["error"],{"stage":"night_signal","code":"tool_failed"})
            self.assertEqual(json.loads(capture.read_text()),json.loads(payload))


    @unittest.skipUnless(os.name == "posix", "the container fake is a PATH executable")
    def test_failed_night_stage_is_recorded_in_the_runtime_operation_log_and_the_journal(self):
        source=(ROOT/"deploy/host/aiql-paper-tools").read_text(encoding="utf-8")
        function=source[source.index("paper_night_stage() {"):source.index("paper_host_tool_json() {")]
        function=function.replace("/usr/local/bin/market_input_diagnostics.py",shlex.quote((ROOT/"deploy/host/market_input_diagnostics.py").as_posix()))
        payload=json.dumps({"error":{"code":"day_session_incomplete","message":"PRIVATE_SECRET","details":{"failure_stage":"kbars_validation","exception_type":"ValueError","token":"PRIVATE_SECRET"}}})
        cases=(("current",0,True,"recorded"),("current",1,True,"unavailable"),("historical-rehearsal",0,False,"not_applicable"))
        for mode,runtime_status,expect_container,expect_log in cases:
            with self.subTest(mode=mode,runtime_status=runtime_status), tempfile.TemporaryDirectory() as folder:
                root=Path(folder);capture=root/"docker-stdin.json";calls=root/"docker-calls"
                # The recorder is a child process, so the container command must be a
                # PATH executable rather than a shell function.
                (root/"bin").mkdir()
                docker=root/"bin/docker"
                docker.write_text(r'''#!/bin/bash
set -euo pipefail
printf '%s\n' "$*" >>"$CALLS"
cat >"$CAPTURE"
if test "$RUNTIME_STATUS" -ne 0; then exit "$RUNTIME_STATUS"; fi
printf '{"status":"diagnostic_recorded","event_id":"%s"}\n' "$("$TEST_PYTHON" -c 'import json,sys; print(json.load(open(sys.argv[1]))["batch_id"])' "$CAPTURE")"
''',encoding="utf-8",newline="\n")
                docker.chmod(0o755)
                journal_file=root/"journal"
                (root/"bin/systemd-cat").write_text('#!/bin/bash\nset -euo pipefail\ntest "$*" = "-t aiql-diagnostic -p warning"\ncat >>"$JOURNAL"\n',encoding="utf-8",newline="\n")
                (root/"bin/systemd-cat").chmod(0o755)
                script=r'''set -euo pipefail
PAPER_CONTAINER=aiql-operational
python3() { command "$TEST_PYTHON" "$@"; }
timeout() { shift 2; "$@"; }
''' + function + f'\npaper_night_stage night_session_evidence failed 2026-10-01 "$PAYLOAD" 4 {mode}\nprintf continued\n'
                scenario=root/"record.sh";scenario.write_text(script,encoding="utf-8",newline="\n")
                env=dict(os.environ,PATH=str(root/"bin")+os.pathsep+os.environ["PATH"],TEST_PYTHON=Path(sys.executable).as_posix(),CAPTURE=str(capture),CALLS=str(calls),JOURNAL=str(journal_file),PAYLOAD=payload,RUNTIME_STATUS=str(runtime_status))
                result=subprocess.run([BASH,scenario.as_posix()],env=env,capture_output=True,text=True,timeout=20)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertTrue(result.stdout.endswith("continued"),result.stdout)
                self.assertEqual(json.loads(result.stdout.splitlines()[0])["error"],{"stage":"night_session_evidence","code":"tool_failed"})
                journal=[json.loads(line[len("aiql-diagnostic "):]) for line in result.stderr.splitlines() if line.startswith("aiql-diagnostic ")]
                self.assertEqual(len(journal),1,result.stderr)
                event=journal[0]
                # The same line reached journald through systemd-cat; stderr alone is
                # captured by the Go control plane in production.
                self.assertEqual(journal_file.read_text().splitlines(),["aiql-diagnostic "+json.dumps(event,separators=(",",":"))])
                self.assertEqual((event["event_type"],event["component"],event["stage"],event["status"]),("agent_paper_stage_result","portfolio-tick","night_session_evidence","failed"))
                self.assertEqual(event["error_code"],"day_session_incomplete")
                self.assertEqual(event["details"],{"response_kind":"structured_error","tool_exit_code":4,"failure_stage":"kbars_validation","exception_type":"ValueError"})
                self.assertEqual(event["operation_log"],expect_log)
                self.assertEqual(event.get("replay"),True if mode=="historical-rehearsal" else None)
                self.assertNotIn("PRIVATE_SECRET",result.stdout+result.stderr)
                self.assertEqual(calls.exists(),expect_container)
                if expect_container:
                    self.assertEqual(calls.read_text().splitlines(),["exec -i aiql-operational /opt/aiql/bin/entrypoint quant-cloud-runtime paper-portfolio record-night-diagnostic --environment paper --operation-log-db /var/lib/aiql/operation-log.sqlite3"])
                    sent=json.loads(capture.read_text())
                    self.assertEqual(sent["batch_id"],event["batch_id"])
                    self.assertNotIn("operation_log",sent)
                    self.assertNotIn("PRIVATE_SECRET",capture.read_text())

    def test_historical_night_exchange_date_uses_the_versioned_calendar(self):
        source=(ROOT/"deploy/host/aiql-paper-tools").read_text(encoding="utf-8")
        function=source[source.index("historical_night_exchange_date() {"):source.index("portfolio_night_input_rehearsal() {")]
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            calendar=root/"paper/rules/calendars"
            calendar.mkdir(parents=True)
            calendar.joinpath("taifex-2026.json").write_text(json.dumps({
                "calendar_id":"taifex-futures-market-calendar","year":2026,
                "scheduled_non_trading_dates":["2026-09-25","2026-09-28"],
                "extraordinary_non_trading_dates":[],
                "runtime_policy":{"weekends_are_non_trading":True},
            }),encoding="utf-8")
            script=('PAPER_CONTAINER=isolated\n'+
                    'docker() { command python "${@:5}"; }\n'+
                    function.replace("/opt/aiql/rules/calendars",calendar.as_posix())+
                    '\nhistorical_night_exchange_date 2026-09-24\n')
            scenario=root/"exchange-date.sh";scenario.write_text(script,encoding="utf-8",newline="\n")
            completed=subprocess.run([BASH,scenario.as_posix()],capture_output=True,text=True,timeout=5)
            self.assertEqual(completed.returncode,0,completed.stderr)
            self.assertEqual(completed.stdout.strip(),"2026-09-29")

    def test_offsession_selector_rehearsal_has_no_network_broker_or_order_capability(self):
        source=(ROOT/"deploy/host/aiql-paper-tools").read_text(encoding="utf-8")
        function=source[source.index("rehearse_offsession_daily_selection() {"):source.index("add_daily_roster_mount() {")]
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/"deployments").mkdir()
            (root/"deployments/paper.current").write_text("sha256:"+"a"*64)
            market_root=root/"paper/workspace/data/market/fixture";market_root.mkdir(parents=True)
            context=root/"context.json";context.write_text("{}")
            payload={
                "status":"passed","execution_scope":"isolated_selection_and_acceptance",
                "selector_version":"2.0.0","regime_binding_version":"2.1.0",
                "strategy_eligibility_verified":True,
                "decision_action":"cash","proposal_sha256":"b"*64,"broker_access":False,
                "orders_submitted":0,"canonical_decision_changed":False,
                "trading_date":"2026-09-23","replay_anchor":"2026-09-24","replay_age_days":1,
                "historical_regime_binding_verified":True,"canonical_shadow_reused":False,
                "transaction_authority":False,"simulation":True,"live_effect":"none",
            }
            function=function.replace("/srv/aiql/",root.as_posix()+"/").replace("/usr/local/bin/aiql-host","aiql_host")
            script=r'''set -euo pipefail
PAPER_CONTAINER=isolated
read_agent_market_roots() { AGENT_MARKET_ROOTS=(workspace/data/market/fixture); }
aiql_host() { :; }
add_daily_roster_mount() { :; }
docker() { printf 'docker:%s\n' "$*" >>"$TRACE"; printf '%s' "$PAYLOAD"; }
''' + function + '\nrehearse_offsession_daily_selection "$CONTEXT" release-r5 2026-09-24\n'
            scenario=root/"offsession.sh";scenario.write_text(script,encoding="utf-8",newline="\n")
            completed=subprocess.run([BASH,scenario.as_posix()],env=dict(os.environ,TRACE=str(root/"trace"),PAYLOAD=json.dumps(payload),CONTEXT=str(context)),capture_output=True,text=True,timeout=5)
            trace=(root/"trace").read_text()
            self.assertEqual(completed.returncode,0,completed.stderr+trace)
            self.assertIn("Off-session selector replay evidence",completed.stdout)
            self.assertIn("--network none",trace)
            self.assertIn("--tmpfs /opt/aiql/workspace/signals:",trace)
            self.assertIn("--tmpfs /opt/aiql/workspace/automation/agent-paper-inbox:",trace)
            self.assertIn("dst=/opt/aiql/workspace/data/market/fixture,readonly",trace)
            self.assertIn("rehearse-offsession-selection",trace)
            self.assertNotIn("quant-host-tool",trace)
            self.assertNotIn("order",trace.lower())
            unavailable=dict(payload,status="not_observed",reason="historical_control_incompatible")
            for key in ("selector_version","regime_binding_version","strategy_eligibility_verified","decision_action","historical_regime_binding_verified","canonical_shadow_reused"):
                unavailable.pop(key)
            retried=subprocess.run([BASH,scenario.as_posix()],env=dict(os.environ,TRACE=str(root/"trace2"),PAYLOAD=json.dumps(unavailable),CONTEXT=str(context)),capture_output=True,text=True,timeout=5)
            self.assertEqual(retried.returncode,0,retried.stderr)
            self.assertIn("Off-session selector replay evidence",retried.stdout)
