"""Run the production night shell with isolated Tool responses and no Broker."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import hashlib
import io
import sqlite3
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from tests.cloud.test_agent_paper_operational_day import agent_paper_log_uploader_source

ROOT = Path(__file__).resolve().parents[2]
BASH = shutil.which("bash") if os.name != "nt" else r"C:\Program Files\Git\bin\bash.exe"


def signal(regime="Bull", side="flat"):
    return {"status":"ok","data":{"strategy_id":"tmf-day-price-shock-night-reversal","strategy_version":"0.2.0","risk_approved":False,"execution_authorized":False,"signal":{"as_of":"2026-09-24","regime_direction_evidence":regime,"regime_applicable_evidence":regime=="Bull","raw_signal":side,"signal_near_contract":"202610","execution_contract_rule":"same_explicit_near_contract_if_still_near_and_expiry_safe","future_execution_prices_read":False}}}


@unittest.skipUnless(shutil.which("jq"), "Host jq required")
class NightPaperFlowTests(unittest.TestCase):
    def run_night(self, payload, action="portfolio_night_open", failure="", exchange_date="2026-09-29", cache=None, today="2026-09-24"):
        source=(ROOT/"deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        start=source.index("paper_night_stage() {") if "paper_night_stage() {" in source else source.index("portfolio_night_open() {")
        functions=source[start:source.index("\nportfolio_tick() {",start)]
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            (root/"deployments").mkdir()
            (root/"deployments/paper.current").write_text("example/runtime@sha256:"+"a"*64)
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
timeout() {
 case "$*" in
  *'paper-portfolio observe-night-signal'*)
    printf 'review-observation:%s\n' "$*" >>"$TRACE"
    if test "$FAILURE" = observation_timeout; then return 124; fi
    return 0;;
 esac
 command timeout "$@"
}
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
portfolio_night_input_cash() {
 printf 'cash-proof:%s\n' "$*" >>"$TRACE"
 test "$FAILURE" != unsafe_cash || return 1
 printf '{"status":"cash","cash_only_reason":"night_market_input_unavailable","broker_order_created":false,"transaction_authority":false,"simulation":true,"live_effect":"none"}'
}
require_night_input_rehearsal() { :; }
acquire_portfolio_input_lock() { :; }
historical_night_exchange_date() { printf '2026-09-29'; }
''' + action + (' 2026-09-24\n' if action=="portfolio_night_input_rehearsal" else '\n')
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
                self.assertIn('"status":"cash"',result.stdout)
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

    def test_closed_holiday_night_is_a_noop_before_reconcile_or_market_data(self):
        result,trace,files=self.run_night(signal("Bull","long"),exchange_date="")
        self.assertEqual(result.returncode,0,result.stderr+trace)
        self.assertIn('"status":"market_closed"',result.stdout)
        self.assertNotIn("runtime:reconcile",trace)
        self.assertNotIn("quant-host-tool market",trace)
        self.assertNotIn("ORDER_ATTEMPT",trace)
        self.assertEqual(files,0)

    def test_invalid_or_ineligible_entries_never_reach_open(self):
        for payload in (signal("Sideway","long"),signal("Bear","short"),{"status":"ok"},signal("Bull","unknown"),signal("PRIVATE_SECRET","flat")):
            result,trace,files=self.run_night(payload)
            self.assertEqual(result.returncode,0,result.stderr+trace)
            self.assertIn('"cash_only_reason":"night_market_input_unavailable"',result.stdout)
            self.assertIn("cash-proof:",trace)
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
        self.assertNotIn("cash-proof:",trace)

    def test_order_failure_still_fails_without_data_cash(self):
        result,trace,_=self.run_night(signal("Bull","long"),failure="open")
        self.assertNotEqual(result.returncode,0)
        self.assertIn("ORDER_ATTEMPT",trace)
        self.assertNotIn("cash-proof:",trace)

    @unittest.skipIf(os.name=="nt", "Native Linux flock semantics")
    def test_rehearsal_cannot_delete_another_night_cache_writer(self):
        source=(ROOT/"deploy/host/aiql-agent-paper").read_text()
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

    def test_data_failure_with_unknown_safety_still_fails(self):
        result,trace,files=self.run_night(signal("Bull","long"),failure="unsafe_cash")
        self.assertNotEqual(result.returncode,0)
        self.assertIn("cash-proof:",trace)
        self.assertNotIn("ORDER_ATTEMPT",trace)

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
            self.assertEqual(result.returncode,0,result.stderr+trace)
            self.assertIn('"cash_only_reason":"night_market_input_unavailable"',result.stdout)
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

    def test_research_observation_timeout_cannot_prevent_a_valid_night_entry(self):
        result,trace,files=self.run_night(signal("Bull","long"),failure="observation_timeout")
        self.assertEqual(result.returncode,0,result.stderr+trace)
        self.assertIn("review-observation:",trace)
        self.assertIn("stage:night_review_observation failed",trace)
        self.assertIn("ORDER_ATTEMPT",trace)
        self.assertEqual(files,1)

    def test_research_observation_timeout_cannot_replace_night_close_result(self):
        source=(ROOT/"deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        function=source[source.index("portfolio_finalize_session() {"):source.index("\n}",source.index("portfolio_finalize_session() {"))+2]
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            script=r'''set -euo pipefail
PAPER_CONTAINER=isolated
portfolio_exchange_date() { printf '2026-09-29'; }
portfolio_runtime_call() { printf '{"status":"session_closed","day_lane_flat":true,"pending_order":false}\n'; }
portfolio_program_path() { printf 'fixture-program'; }
timeout() { printf 'review-session-timeout\n' >>"$TRACE"; return 124; }
paper_night_stage() { printf 'stage:%s\n' "$*" >>"$TRACE"; }
rm() { :; }
''' + function + '\nportfolio_finalize_session night\n'
            scenario=root/"finalize.sh";scenario.write_text(script,encoding="utf-8",newline="\n")
            result=subprocess.run([BASH,scenario.as_posix()],env=dict(os.environ,TRACE=str(root/"trace")),capture_output=True,text=True,timeout=5)
            trace=(root/"trace").read_text() if (root/"trace").exists() else ""
            self.assertEqual(result.returncode,0,result.stderr+trace)
            self.assertIn('"status":"session_closed"',result.stdout)
            self.assertIn("review-session-timeout",trace)
            self.assertIn("stage:night_review_observation failed",trace)

    def test_rehearsal_guard_rejects_stale_date_active_timers_services_and_live(self):
        source=(ROOT/"deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        function=source[source.index("require_night_input_rehearsal() {"):source.index("portfolio_night_input_rehearsal() {")]
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/"deployments").mkdir()
            (root/"deployments/paper.current").write_text("fixture-image")
            (root/"context.json").write_text("{}")
            script=r'''set -euo pipefail
ALL_PAPER_TIMER_UNITS=(legacy.timer portfolio.timer)
TRIAL_PAPER_TIMER_UNITS=(trial.timer)
PAPER_CONTAINER=isolated
date() { printf '2026-09-24'; }
python3() { command python "$@"; }
systemctl() {
 case "$1" in
 is-enabled) if test "$FAILURE" = timer; then printf enabled; else printf disabled; fi;;
 is-active) printf inactive;;
 show) if test "$FAILURE" = service; then printf active; else printf inactive; fi;;
 esac
}
docker() {
 if test "${@: -1}" = aiql-live; then
   if test "$FAILURE" = live; then printf running; else printf exited; fi
 else if test "$FAILURE" = image; then printf wrong-image; else printf fixture-image; fi; fi
}
require_healthy_paper() { test "$FAILURE" != health; }
portfolio_program_path() { printf 'fixture'; }
''' + function.replace("/srv/aiql/",root.as_posix()+"/") + '\nrequire_night_input_rehearsal "$REQUEST_DATE"\n'
            scenario=root/"guard.sh";scenario.write_text(script,encoding="utf-8",newline="\n")
            for failure,day,allowed in (("","2026-09-24",True),("","2026-09-17",True),("","2026-09-16",False),("","2026-09-25",False),("timer","2026-09-24",False),("service","2026-09-24",False),("live","2026-09-24",False),("image","2026-09-24",False),("health","2026-09-24",False)):
                env=dict(os.environ,FAILURE=failure,REQUEST_DATE=day,RECOVERY_GATE=str(root/"missing-gate"),RUNTIME_CONTEXT_HOST=str(root/"context.json"))
                result=subprocess.run([BASH,scenario.as_posix()],env=env,capture_output=True,text=True,timeout=5)
                self.assertEqual(result.returncode==0,allowed,result.stderr)

    def test_diagnostic_failure_preserves_json_stdin_and_cannot_stop_the_service(self):
        source=(ROOT/"deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        function=source[source.index("paper_night_stage() {"):source.index("portfolio_night_signal() {")]
        payload=json.dumps({"error":{"code":"secret_unavailable","message":"PRIVATE_SECRET"}})
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);capture=root/"captured.json"
            script=r'''set -euo pipefail
test() { if [[ "$1" = -x ]]; then return 0; fi; builtin test "$@"; }
timeout() { cat >"$CAPTURE"; return 73; }
''' + function + '\npaper_night_stage night_signal failed 2026-09-29 "$PAYLOAD"\nprintf continued\n'
            scenario=root/"diagnostic.sh";scenario.write_text(script,encoding="utf-8",newline="\n")
            result=subprocess.run([BASH,scenario.as_posix()],env=dict(os.environ,CAPTURE=str(capture),PAYLOAD=payload),capture_output=True,text=True,timeout=5)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(result.stdout,"continued")
            self.assertEqual(json.loads(capture.read_text()),json.loads(payload))

    def test_host_update_keeps_old_uploader_argv_until_v2_installed(self):
        source=(ROOT/"deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        function=source[source.index("paper_night_stage() {"):source.index("paper_host_tool_json() {")]
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            script=r'''set -euo pipefail
test() { if [[ "$1" = -x ]]; then return 0; fi; builtin test "$@"; }
cat() { if [[ "${1:-}" = /var/lib/aiql-host/agent-paper-log-version ]]; then printf '%s' "$VERSION"; else command cat "$@"; fi; }
timeout() { if [[ "$*" = *'0.2s cat '* ]]; then if [[ "$VERSION" = stalled ]]; then return 124; fi; printf '%s' "$VERSION"; return 0; fi; printf '%s\n' "$*" >"$TRACE"; command cat >"$CAPTURE"; }
''' + function + '\npaper_night_stage night_session_evidence failed 2026-10-01 \'{"error":{"code":"day_session_incomplete"}}\' 4\n'
            scenario=root/"compat.sh";scenario.write_text(script,encoding="utf-8",newline="\n")
            for version,expected in (("sqlite-v1",'stage night_session_evidence failed 2026-10-01'),("sqlite-v2",'stage night_session_evidence failed 2026-10-01 4 current'),("stalled",'stage night_session_evidence failed 2026-10-01')):
                trace=root/"trace";capture=root/"capture"
                result=subprocess.run([BASH,scenario.as_posix()],env=dict(os.environ,VERSION=version,TRACE=str(trace),CAPTURE=str(capture)),capture_output=True,text=True,timeout=5)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertTrue(trace.read_text().strip().endswith(expected),trace.read_text())
                self.assertEqual(json.loads(capture.read_text())["error"]["code"],"day_session_incomplete")

    def test_historical_night_exchange_date_uses_the_versioned_calendar(self):
        source=(ROOT/"deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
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
        source=(ROOT/"deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        function=source[source.index("rehearse_offsession_daily_selection() {"):source.index("cleanup_agent_paper_day() {")]
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/"deployments").mkdir()
            (root/"deployments/paper.current").write_text("example/runtime@sha256:"+"a"*64)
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

    def test_activation_helper_skips_normal_release_and_propagates_required_failure(self):
        source=(ROOT/"deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        helper=source[source.index("activate_daily_night_rehearsal() {"):source.index("portfolio_tick() {")]
        helper=helper[:helper.index("portfolio_tick() {")] if "portfolio_tick() {" in helper else helper
        # Trim following functions so the isolated shell parses only this helper.
        helper=helper[:helper.index("\nportfolio_tick() {")] if "\nportfolio_tick() {" in helper else helper
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            marker=root/"calls"
            prefix='portfolio_night_input_rehearsal() { printf \"%s\\n\" \"$1\" >>\"$MARKER\"; return \"$RESULT\"; }\n'
            for request,result,allowed,calls in (("",0,True,0),("night-input-2026-09-24",0,True,1),("night-input-2026-09-24",9,False,1),("invalid",0,False,0)):
                script=prefix+helper+'\nactivate_daily_night_rehearsal \"$REQUEST\"\n'
                scenario=root/"activation.sh";scenario.write_text(script,encoding="utf-8",newline="\n")
                marker.unlink(missing_ok=True)
                completed=subprocess.run([BASH,scenario.as_posix()],env=dict(os.environ,MARKER=str(marker),RESULT=str(result),REQUEST=request),capture_output=True,text=True,timeout=5)
                self.assertEqual(completed.returncode==0,allowed,completed.stderr)
                observed=marker.read_text().splitlines() if marker.exists() else []
                self.assertEqual(len(observed),calls)


class NightDiagnosticTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name)
        self.uploader=ModuleType("night_uploader_test")
        locking=SimpleNamespace(LOCK_EX=1,LOCK_NB=4,LOCK_UN=2,flock=lambda *args: None)
        with patch.dict(sys.modules,{"fcntl":locking}):
            exec(compile(agent_paper_log_uploader_source(),"uploader","exec"),self.uploader.__dict__)
        self.uploader.SAFE_SPOOL_DIR=self.root/"spool"
        self.uploader.DIAGNOSTIC_SPOOL_DIR=self.root/"diagnostics"

    def test_portfolio_components_are_captured_without_raw_output(self):
        with patch.object(self.uploader,"sqlite_events",return_value=[]):
            for component in ("portfolio-tick","portfolio-safety"):
                self.assertEqual(self.uploader.capture("batch-"+component,component,"1"),0)
        events=[json.loads(json.loads(p.read_text())[0]["message"]) for p in self.uploader.SAFE_SPOOL_DIR.glob("*.json")]
        self.assertEqual({e["component"] for e in events},{"portfolio-tick","portfolio-safety"})
        self.assertTrue(all(e["service_status"]==1 for e in events))

    def test_transport_failure_classification_survives_retry_wrapper(self):
        payload={"error":{"code":"day_session_evidence_unavailable","details":{
            "last_error_code":"market_data_service_error","last_error_details":{
                "failure_stage":"kbars_request","exception_type":"TimeoutError","message":"PRIVATE_SECRET"}}}}
        with patch.object(sys,"stdin",io.StringIO(json.dumps(payload))):
            self.assertEqual(self.uploader.record_stage("night_session_evidence","failed","2026-10-07","6"),0)
        event=json.loads(next(self.uploader.DIAGNOSTIC_SPOOL_DIR.glob("*.json")).read_text())
        self.assertEqual(event["details"]["failure_stage"],"kbars_request")
        self.assertEqual(event["details"]["exception_type"],"TimeoutError")
        self.assertNotIn("PRIVATE_SECRET",json.dumps(event))

    def test_unknown_exception_detail_is_discarded(self):
        payload={"error":{"code":"internal_error","details":{"failure_stage":"PRIVATE_SECRET","exception_type":"PRIVATE_SECRET"}}}
        with patch.object(sys,"stdin",io.StringIO(json.dumps(payload))):
            self.assertEqual(self.uploader.record_stage("night_session_evidence","failed","2026-10-07","6"),0)
        event=json.loads(next(self.uploader.DIAGNOSTIC_SPOOL_DIR.glob("*.json")).read_text())
        self.assertNotIn("exception_type",event["details"])
        self.assertNotIn("PRIVATE_SECRET",json.dumps(event))

    def test_stage_errors_allow_only_fixed_codes_and_never_store_raw_secrets(self):
        diagnostic={"error":{"code":"day_session_evidence_unavailable","details":{"last_error_code":"day_session_timestamp_mapping_invalid","last_error_details":{"candidate_coverage":{"taipei_wall_clock_epoch_repaired_bar_end":{"bar_count":299,"missing_count":1,"unexpected_count":0,"duplicate":False,"missing_index":0,"before_window":False,"after_window":True},"PRIVATE_SECRET":{"bar_count":300,"missing_count":0,"unexpected_count":0,"duplicate":False}}},"private":"PRIVATE_SECRET"}}}
        for payload,expected in (({"error":{"code":"secret_unavailable","message":"PRIVATE_SECRET"}},"secret_unavailable"),(diagnostic,"day_session_timestamp_mapping_invalid"),({"error":{"code":"day_session_evidence_unavailable","details":{"last_error_code":["PRIVATE_SECRET"]}}},"day_session_evidence_unavailable"),({"error":{"code":["PRIVATE_SECRET"]}},"night_signal_failed"),({"error":{"code":{"private":"PRIVATE_SECRET"}}},"night_signal_failed"),({"error":{"code":"PRIVATE_SECRET\nnext"}},"night_signal_failed"),({"error":{"code":"PRIVATE_SECRET"}},"night_signal_failed"),("PRIVATE_SECRET"*2000,"night_signal_failed")):
            before_paths=set(self.uploader.SAFE_SPOOL_DIR.glob("*.json"))
            with patch.object(sys,"stdin",io.StringIO(json.dumps(payload))):
                self.assertEqual(self.uploader.record_stage("night_signal","failed","2026-09-29"),0)
            created=set(self.uploader.SAFE_SPOOL_DIR.glob("*.json"))-before_paths
            self.assertEqual(len(created),1)
            path=created.pop()
            raw=path.read_text();event=json.loads(json.loads(raw)[0]["message"])
            self.assertEqual(event["error_code"],expected)
            self.assertEqual(event["event_type"],"agent_paper_stage_result")
            self.assertEqual(event["trading_date"],"2026-09-29")
            self.assertNotIn("PRIVATE_SECRET",raw)
            self.assertNotIn("operation_log_schema_version",raw)
            durable=list(self.uploader.DIAGNOSTIC_SPOOL_DIR.glob("*.json"))
            self.assertTrue(any(json.loads(item.read_text())["batch_id"]==event["batch_id"] for item in durable))
            if payload is diagnostic:
                coverage=event["details"]["candidate_coverage"]["taipei_wall_clock_epoch_repaired_bar_end"]
                self.assertEqual(coverage["bar_count"],299)
                self.assertEqual(coverage["missing_index"],0)
                self.assertTrue(coverage["after_window"])
                self.assertNotIn("PRIVATE_SECRET",event["details"]["candidate_coverage"])
        before=len(list(self.uploader.SAFE_SPOOL_DIR.glob("*.json")))
        self.uploader.record_stage("PRIVATE_SECRET","failed","2026-09-29")
        self.uploader.record_stage("night_signal","failed","2026-99-99")
        self.assertEqual(len(list(self.uploader.SAFE_SPOOL_DIR.glob("*.json"))),before)

    def test_failed_market_tool_spools_specific_code_and_retries_sqlite_ack(self):
        payload={"status":"error","error":{"code":"day_session_incomplete","message":"PRIVATE_SECRET"}}
        with patch.object(sys,"stdin",io.StringIO(json.dumps(payload))):
            self.assertEqual(self.uploader.record_stage("night_session_evidence","failed","2026-10-01","4"),0)
        pending=list(self.uploader.DIAGNOSTIC_SPOOL_DIR.glob("*.json"))
        self.assertEqual(len(pending),1)
        event=json.loads(pending[0].read_text())
        self.assertEqual(event["error_code"],"day_session_incomplete")
        self.assertEqual(event["details"],{"response_kind":"structured_error","tool_exit_code":4})
        self.assertNotIn("PRIVATE_SECRET",pending[0].read_text())
        with patch.object(self.uploader.subprocess,"run",return_value=SimpleNamespace(returncode=1,stdout=b"")):
            self.assertEqual(self.uploader.persist_diagnostics(),1)
        self.assertTrue(pending[0].exists())
        receipt=json.dumps({"status":"diagnostic_recorded","event_id":event["batch_id"]}).encode()
        with patch.object(self.uploader.subprocess,"run",return_value=SimpleNamespace(returncode=0,stdout=receipt)) as writer:
            self.assertEqual(self.uploader.persist_diagnostics(),0)
        self.assertFalse(pending[0].exists())
        self.assertIn(b'"error_code":"day_session_incomplete"',writer.call_args.kwargs["input"])
        self.assertNotIn(b"PRIVATE_SECRET",writer.call_args.kwargs["input"])

    def test_full_sqlite_queue_keeps_old_evidence_and_marks_cloudwatch(self):
        self.uploader.MAX_DIAGNOSTIC_FILES=1
        payload={"status":"error","error":{"code":"internal_error","message":"PRIVATE_SECRET"}}
        with patch.object(sys,"stdin",io.StringIO(json.dumps(payload))):
            self.assertEqual(self.uploader.record_stage("night_session_evidence","failed","2026-10-01"),0)
        original=list(self.uploader.DIAGNOSTIC_SPOOL_DIR.glob("*.json"))
        self.assertEqual(len(original),1)
        with patch.object(sys,"stdin",io.StringIO(json.dumps(payload))):
            self.assertEqual(self.uploader.record_stage("night_session_evidence","failed","2026-10-01"),1)
        self.assertEqual(list(self.uploader.DIAGNOSTIC_SPOOL_DIR.glob("*.json")),original)
        cloudwatch=[json.loads(json.loads(path.read_text())[0]["message"])
                    for path in self.uploader.SAFE_SPOOL_DIR.glob("*.json")]
        self.assertTrue(any(event.get("details",{}).get("sqlite_queue_state")=="unavailable" for event in cloudwatch))
        self.assertNotIn("PRIVATE_SECRET",json.dumps(cloudwatch))

    def test_interrupted_pending_write_is_recovered_before_sqlite_ack(self):
        unit_source=(ROOT/"deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        self.assertIn("PathExistsGlob=/var/lib/aiql-host/agent-paper-diagnostic-spool/*.pending",unit_source)
        payload={"status":"error","error":{"code":"day_session_incomplete","message":"PRIVATE_SECRET"}}
        with patch.object(sys,"stdin",io.StringIO(json.dumps(payload))):
            self.assertEqual(self.uploader.record_stage("night_session_evidence","failed","2026-10-01"),0)
        complete=list(self.uploader.DIAGNOSTIC_SPOOL_DIR.glob("*.json"))
        self.assertEqual(len(complete),1)
        interrupted=complete[0].with_suffix(".pending")
        complete[0].replace(interrupted)
        os.utime(interrupted,(self.uploader.time.time()-20,)*2)
        event=json.loads(interrupted.read_text())
        receipt=json.dumps({"status":"diagnostic_recorded","event_id":event["batch_id"]}).encode()
        with patch.object(self.uploader.subprocess,"run",return_value=SimpleNamespace(returncode=0,stdout=receipt)):
            self.assertEqual(self.uploader.persist_diagnostics(),0)
        self.assertFalse(interrupted.exists())
        self.assertFalse(complete[0].exists())

    def test_fsynced_pending_survives_rename_failure_for_later_ack(self):
        payload={"status":"error","error":{"code":"day_session_incomplete","message":"PRIVATE_SECRET"}}
        with patch.object(sys,"stdin",io.StringIO(json.dumps(payload))), patch.object(self.uploader.os,"replace",side_effect=OSError("rename failed")):
            self.assertEqual(self.uploader.record_stage("night_session_evidence","failed","2026-10-01"),1)
        pending=list(self.uploader.DIAGNOSTIC_SPOOL_DIR.glob("*.pending"))
        self.assertEqual(len(pending),1)
        os.utime(pending[0],(self.uploader.time.time()-20,)*2)
        event=json.loads(pending[0].read_text())
        receipt=json.dumps({"status":"diagnostic_recorded","event_id":event["batch_id"]}).encode()
        with patch.object(self.uploader.subprocess,"run",return_value=SimpleNamespace(returncode=0,stdout=receipt)):
            self.assertEqual(self.uploader.persist_diagnostics(),0)
        self.assertFalse(pending[0].exists())
        self.assertNotIn("PRIVATE_SECRET",json.dumps(event))

    def test_historical_rehearsal_does_not_enter_paper_sqlite_queue(self):
        payload={"status":"error","error":{"code":"day_session_incomplete","message":"PRIVATE_SECRET"}}
        with patch.object(sys,"stdin",io.StringIO(json.dumps(payload))):
            self.assertEqual(self.uploader.record_stage("night_session_evidence","failed","2026-10-01","4","historical-rehearsal"),0)
        self.assertEqual(list(self.uploader.DIAGNOSTIC_SPOOL_DIR.glob("*.json")),[])
        cloudwatch=list(self.uploader.SAFE_SPOOL_DIR.glob("*.json"))
        self.assertEqual(len(cloudwatch),1)
        event=json.loads(json.loads(cloudwatch[0].read_text())[0]["message"])
        self.assertEqual((event["mode"],event["replay"]),("replay",True))
        self.assertNotIn("PRIVATE_SECRET",cloudwatch[0].read_text())

    def test_sqlite_mirror_preserves_exchange_dates_and_compares_timezone_instants(self):
        path=self.root/"operations.sqlite3"
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE operation_log_events(event_sequence INTEGER PRIMARY KEY,event_id TEXT,mode TEXT,trading_date TEXT,cycle_id TEXT,component TEXT,stage TEXT,status TEXT,error_code TEXT,occurred_at TEXT,duration_ms INTEGER,replay INTEGER,details_json TEXT)")
            for i,(name,at) in enumerate((("local","2026-09-24T15:00:05+08:00"),("utc","2026-09-24T07:00:05Z"),("midnight","2026-09-23T16:30:00Z"),("before","2026-09-23T15:59:59Z"),("after","2026-09-24T16:00:00Z")),1):
                db.execute("INSERT INTO operation_log_events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(i,name,"paper","2026-09-29","agent-paper-20260929","runtime","paper-portfolio.reconcile","succeeded",None,at,0,0,'{"private":"PRIVATE_SECRET"}'))
        db.close()
        before=hashlib.sha256(path.read_bytes()).digest()
        with patch.dict(os.environ,{"AIQL_AGENT_PAPER_OPERATION_DB":str(path),"AIQL_AGENT_PAPER_TRADING_DATE":"2026-09-24"}):
            events=self.uploader.sqlite_events()
        self.assertEqual({e["event_id"] for e in events},{"local","utc","midnight"})
        self.assertTrue(all(e["trading_date"]=="2026-09-29" for e in events))
        self.assertEqual(hashlib.sha256(path.read_bytes()).digest(),before)
        self.assertNotIn("PRIVATE_SECRET",json.dumps(events))


class NightDiagnosticHostStatusTests(unittest.TestCase):
    def test_status_does_not_fail_before_diagnostic_queue_exists(self):
        source=(ROOT/"deploy/host/aiql-host").read_text(encoding="utf-8")
        start=source.index("report_night_diagnostic_status() {")
        function=source[start:source.index("\n}\n",start)+3]
        with tempfile.TemporaryDirectory() as folder:
            missing=Path(folder)/"diagnostics"
            function=function.replace("/var/lib/aiql-host/agent-paper-diagnostic-spool",missing.as_posix())
            script='set -euo pipefail\nsystemctl() { printf active; }\ncat() { printf sqlite-v2; }\n'+function+'\nreport_night_diagnostic_status\n'
            scenario=Path(folder)/"status.sh";scenario.write_text(script,encoding="utf-8",newline="\n")
            result=subprocess.run([BASH,scenario.as_posix()],capture_output=True,text=True,timeout=5)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertIn("version=sqlite-v2",result.stdout)
            self.assertIn("queued=0",result.stdout)
