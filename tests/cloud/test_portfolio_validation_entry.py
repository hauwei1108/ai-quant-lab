"""Run the new AWS Host entry with isolated command adapters, never AWS."""
import json
import os
from pathlib import Path
import shlex
import sqlite3
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]
SOURCE=(ROOT/"deploy/host/aiql-paper-tools").read_text(encoding="utf-8")


def definition(name):
    start=SOURCE.index(name+"() ")
    end="\n)\n" if SOURCE[start+len(name)+3]=="(" else "\n}\n"
    return SOURCE[start:SOURCE.index(end,start)+len(end)]


@unittest.skipUnless(os.name=="posix","Host entry runs on Linux")
class PortfolioValidationEntryTests(unittest.TestCase):
    def test_isolated_rehearsal_cleanup_never_removes_another_control_intent(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            owned=[root/name for name in ('envelope','signal','rehearsal.sqlite3','rehearsal.sqlite3-wal','rehearsal.sqlite3-shm')]
            foreign=[root/name for name in ('control-context','trial-context','replay-decision')]
            for path in owned+foreign:path.write_text('retain identity')
            variables={"CONTROL_ENVELOPE":owned[0],"PORTFOLIO_SIGNAL_HOST":owned[1],"PORTFOLIO_REHEARSAL_DB_HOST":owned[2],"CONTROL_CONTEXT_HOST":foreign[0],"TRIAL_CONTROL_CONTEXT_HOST":foreign[1],"TRIAL_CONTROL_CONTEXT":foreign[1],"REPLAY_DECISION_HOST":foreign[2]}
            script='set -euo pipefail\n'+'\n'.join(key+'='+shlex.quote(str(value)) for key,value in variables.items())+'\n'+definition('cleanup_control')+'\ncleanup_control\n'
            result=subprocess.run(['bash','-s'],input=script,text=True,capture_output=True)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertTrue(all(not path.exists() for path in owned))
            self.assertTrue(all(path.read_text()=='retain identity' for path in foreign))

    def run_batch(self, *, failure="", retained_context=True):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            digest="a"*64
            image="example/runtime@sha256:"+digest
            for path in ("paper/runtime","paper/workspace/automation","paper/workspace/risk/snapshots","deployments"):
                (root/path).mkdir(parents=True)
            (root/"deployments/paper.current").write_text(image)
            context=root/"paper/runtime/context.json"
            if retained_context:context.write_text('{"invalid":true}' if failure=="invalid_context" else '{"operational_release_id":"fixture"}')
            trace=root/"trace"
            functions="\n".join(definition(name) for name in ("portfolio_validation_native","require_portfolio_validation_paused","require_portfolio_validation_broker_image","portfolio_validation_snapshot","rehearsal_failure_code","rehearsal_capture_stage","portfolio_validation_batch"))
            functions=functions.replace("/usr/local/bin/aiql-agent-paper", "go_control").replace("/srv/aiql/paper",str(root/"paper")).replace("/srv/aiql/deployments",str(root/"deployments")).replace("/opt/aiql/host-broker",str(root/"host"))
            script=f'''set -euo pipefail
TEST_ROOT={shlex.quote(str(root))}
TRACE={shlex.quote(str(trace))}
FAIL={shlex.quote(failure or '_')}
IMAGE={shlex.quote(image)}
DIGEST={digest}
RUNTIME_CONTEXT_HOST={shlex.quote(str(context))}
RUNTIME_CONTEXT=/var/lib/aiql/context.json
PAPER_CONTAINER=aiql-paper
ALL_PAPER_TIMER_UNITS=(daily.timer portfolio.timer)
TRIAL_PAPER_TIMER_UNITS=(trial.timer)
require_healthy_paper() {{ return 0; }}
# The safety implementation is covered by Go's real command/SQLite seams.
# This adapter test isolates only the transport and result aggregation.
go_control() {{
  printf 'go-control %s\\n' "$*" >>"$TRACE"
  case "$1" in
    assert-paused) test "$FAIL" != active_timer && test "$FAIL" != active_service || return 17
      printf '%s\\n' '{{"status":"verified_paused"}}' ;;
    validation-snapshot) test "$FAIL" != snapshot || return 18
      printf '%s\\n' '{{"status":"passed","scope":"real_read_only_snapshot","orders_verified":true,"current_total_contracts":0,"active_order_count":0,"unknown_order_count":0}}' ;;
    *) return 19 ;;
  esac
}}
systemctl() {{
  case "$1" in
    is-enabled) if test "$FAIL" = active_timer; then printf enabled; else printf disabled; fi ;;
    is-active) printf inactive ;;
    show) if test "$2" = aiql-host-broker.service; then printf 987; elif test "$FAIL" = active_service; then printf active; else printf inactive; fi ;;
    *) printf 'FORBIDDEN systemctl %s\\n' "$*" >>"$TRACE"; return 1 ;;
  esac
}}
readlink() {{
  if [[ "${{@: -1}}" = /proc/*/cwd ]] && test "$FAIL" = old_broker_process; then printf '%s/host/releases/old' "$TEST_ROOT";
  else printf '%s/host/releases/%s' "$TEST_ROOT" "$DIGEST"; fi
}}
timeout() {{ shift 3; "$@"; }}
chown() {{ return 0; }}
install() {{ test "$FAIL" != setup || return 21; mkdir -p "${{@: -1}}"; }}
docker() {{
  printf 'docker %s\\n' "$*" >>"$TRACE"
  case "$1" in
    inspect) if test "$3" = '{{{{.Config.Image}}}}'; then printf '%s' "$IMAGE"; elif [[ "$3" = *State.Health* ]]; then printf 'running healthy'; else printf created; fi ;;
    run) test "$FAIL" != native || return 17
      printf '%s\\n' '{{"status":"passed","scope":"isolated_native_lifecycle","external_orders_submitted":false,"paper_changed":false,"live_effect":"none"}}' ;;
    *) return 19 ;;
  esac
}}
rehearse_agent_paper_decision() {{
  printf 'input %s keep=%s\\n' "$1" "$5" >>"$TRACE"
  test "$(stat -c %a "$qa_root/$1.stderr")" = 600 || return 24
  REHEARSAL_DECISION_MODE=codex
  REHEARSAL_STAGE=acceptance_runtime
  if test "$FAIL" = fallback; then REHEARSAL_DECISION_MODE=fallback; fi
  if test "$FAIL" = diagnostic && test "$1" = intraday; then
    printf 'PRIVATE_MODEL_TRACE\\nactive daily selection rehearsal failed: agent Paper decision invalid\\n' >&2
    return 20
  fi
  if test "$FAIL" = regime && test "$1" = premarket; then
    printf 'PRIVATE_MODEL_TRACE\\nactive daily selection rehearsal failed: fresh selector proposal differs from deterministic v2.1 Regime\\n' >&2
    return 20
  fi
  if test "$FAIL" = capture_diagnostic && test "$1" = intraday; then
    REHEARSAL_STAGE=capture
    REHEARSAL_DECISION_MODE=unknown
    printf 'PRIVATE_MODEL_TRACE\\nAgent Paper input capture failed closed: input capture premarket_validate: agent Paper decision invalid: daily context binding\\n' >&2
    return 20
  fi
  if test "$FAIL" = capture_quote && test "$1" = intraday; then
    REHEARSAL_STAGE=capture
    REHEARSAL_DECISION_MODE=unknown
    printf 'PRIVATE_MODEL_TRACE\\nAgent Paper input capture failed closed: input capture validation: agent Paper decision invalid: intraday quote freshness\\n' >&2
    return 20
  fi
  if test "$FAIL" = capture_unknown && test "$1" = intraday; then
    REHEARSAL_STAGE=capture
    REHEARSAL_DECISION_MODE=unknown
    printf 'input capture PRIVATE_SECRET: agent Paper decision invalid: PRIVATE_ACCOUNT\\n' >&2
    return 20
  fi
  if test "$FAIL" = capture_stop && test "$1" = intraday; then
    REHEARSAL_STAGE=capture
    REHEARSAL_DECISION_MODE=unknown
    printf 'PRIVATE_MODEL_TRACE\\ninput capture premarket_validate: agent Paper decision invalid: account stop overlay mismatch\\n' >&2
    return 20
  fi
  test "$FAIL" != "$1" || return 20
  if test "$1" = premarket; then mkdir -p "$qa_root/premarket-output"; printf '{{}}' >"$qa_root/premarket-output/paper-decision.json";
  else test -s "$qa_root/premarket-output/paper-decision.json"; fi
  if test "$FAIL" = drift; then printf '{{"operational_release_id":"changed"}}' >"$RUNTIME_CONTEXT_HOST"; fi
}}
{functions}
portfolio_validation_batch "$DIGEST"
'''
            result=subprocess.run(["bash","-s"],input=script,text=True,capture_output=True,check=False)
            output=json.loads(result.stdout) if result.stdout.strip() else None
            calls=trace.read_text() if trace.exists() else ""
            remaining=list((root/"paper/workspace/automation").glob("agent-paper-observation-*"))+list((root/"paper/workspace/risk/snapshots").glob("*"))+list((root/"paper/exports/agent-paper-inputs/qa").glob("validation-*"))
            return result,output,calls,remaining

    def test_retained_context_can_run_all_groups_and_inputs_share_owned_outputs(self):
        result,output,calls,remaining=self.run_batch()
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(output["status"],"passed")
        self.assertIn("input premarket keep=true",calls)
        self.assertIn("input intraday keep=true",calls)
        self.assertEqual(remaining,[])
        self.assertIn("--network none --read-only --cap-drop ALL",calls)
        self.assertNotIn("--mount",calls)
        self.assertNotIn("FORBIDDEN",calls)

    def test_independent_groups_continue_and_dependent_intraday_is_not_invented(self):
        for failure in ("native","snapshot","premarket","intraday"):
            with self.subTest(failure=failure):
                result,output,calls,remaining=self.run_batch(failure=failure)
                self.assertEqual(result.returncode,1,result.stderr)
                self.assertEqual(output["status"],"incomplete_or_failed")
                self.assertIn("input premarket",calls)
                if failure=="premarket":
                    self.assertNotIn("input intraday",calls)
                    self.assertEqual(output["groups"]["intraday_input"]["reason"],"premarket_rehearsal_failed")
                else:self.assertIn("input intraday",calls)
                self.assertEqual(remaining,[])

    def test_active_or_unknown_runtime_and_stale_broker_process_are_rejected(self):
        for failure in ("active_timer","active_service","old_broker_process"):
            with self.subTest(failure=failure):
                result,output,calls,remaining=self.run_batch(failure=failure)
                self.assertNotEqual(result.returncode,0)
                self.assertNotIn("docker run",calls)
                self.assertNotIn("input premarket",calls)

    def test_context_drift_and_missing_context_cannot_pass(self):
        for options in ({"failure":"drift"},{"retained_context":False}):
            result,output,calls,remaining=self.run_batch(**options)
            self.assertEqual(result.returncode,1,result.stderr)
            self.assertEqual(output["status"],"incomplete_or_failed")
            self.assertEqual(remaining,[])

    def test_model_fallback_does_not_claim_the_model_service_was_observed(self):
        result,output,_,_=self.run_batch(failure="fallback")
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(output["groups"]["premarket_input"]["model_service"],"unavailable_fallback_used")

    def test_failed_receiver_retains_safe_stage_without_forwarding_model_trace(self):
        result,output,_,remaining=self.run_batch(failure="diagnostic")
        self.assertEqual(result.returncode,1,result.stderr)
        group=output["groups"]["intraday_input"]
        self.assertEqual(group["status"],"failed")
        self.assertEqual(group["model_service"],"observed")
        self.assertEqual(group["failure_stage"],"acceptance_runtime")
        self.assertEqual(group["error_code"],"invalid_decision")
        self.assertNotIn("PRIVATE_MODEL_TRACE",result.stdout+result.stderr)
        self.assertEqual(remaining,[])

    def test_capture_retains_the_rejecting_boundary_without_forwarding_private_trace(self):
        for failure,stage,code in (
            ("capture_diagnostic","capture.premarket_validate","decision_context_mismatch"),
            ("capture_quote","capture.validation","intraday_quote_stale_or_future"),
            ("capture_stop","capture.premarket_validate","decision_stop_mismatch"),
            ("capture_unknown","capture","invalid_decision"),
        ):
            with self.subTest(failure=failure):
                result,output,_,remaining=self.run_batch(failure=failure)
                self.assertEqual(result.returncode,1,result.stderr)
                group=output["groups"]["intraday_input"]
                self.assertEqual(group["model_service"],"not_observed")
                self.assertEqual(group["failure_stage"],stage)
                self.assertEqual(group["error_code"],code)
                self.assertNotIn("PRIVATE_",result.stdout+result.stderr)
                self.assertEqual(remaining,[])

    def test_regime_rejection_retains_its_safe_reason_and_stops_before_intraday(self):
        result,output,calls,remaining=self.run_batch(failure="regime")
        self.assertEqual(result.returncode,1,result.stderr)
        group=output["groups"]["premarket_input"]
        self.assertEqual(group["failure_stage"],"acceptance_runtime")
        self.assertEqual(group["error_code"],"selector_regime_mismatch")
        self.assertEqual(output["groups"]["intraday_input"]["status"],"not_run")
        self.assertNotIn("input intraday",calls)
        self.assertNotIn("PRIVATE_",result.stdout+result.stderr)
        self.assertEqual(remaining,[])

    def test_input_setup_failure_retains_results_of_already_completed_groups(self):
        for failure in ("setup","invalid_context"):
            with self.subTest(failure=failure):
                result,output,calls,remaining=self.run_batch(failure=failure)
                self.assertEqual(result.returncode,1,result.stderr)
                self.assertEqual(output["groups"]["native"]["status"],"passed")
                self.assertEqual(output["groups"]["broker_snapshot"]["status"],"passed")
                self.assertEqual(output["groups"]["premarket_input"]["reason"],"input_setup_failed")
                self.assertEqual(output["groups"]["intraday_input"]["status"],"not_run")
                self.assertEqual(remaining,[])

    def test_closed_wal_database_is_readable_from_the_readonly_receiver_mount(self):
        with tempfile.TemporaryDirectory() as temporary:
            base=Path(temporary)/"qa"
            root=base/"validation-abcdefghijkl"
            accepted=root/"accepted"
            accepted.mkdir(parents=True)
            database=accepted/"runtime.sqlite3"
            connection=sqlite3.connect(database)
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("CREATE TABLE evidence(value TEXT)")
            connection.execute("INSERT INTO evidence VALUES('accepted bytes')")
            connection.commit()
            connection.close()
            self.assertFalse(Path(str(database)+"-wal").exists())
            script=definition("prepare_rehearsal_readonly_database").replace("/srv/aiql/paper/exports/agent-paper-inputs/qa",str(base))
            result=subprocess.run(["bash","-s","--",str(root)],input="set -euo pipefail\n"+script+'\nprepare_rehearsal_readonly_database "$1"\n',text=True,capture_output=True)
            self.assertEqual(result.returncode,0,result.stderr)
            try:
                database.chmod(0o400)
                accepted.chmod(0o500)
                reader=sqlite3.connect(database.as_uri()+"?mode=ro",uri=True)
                self.assertEqual(reader.execute("PRAGMA journal_mode").fetchone(),("delete",))
                self.assertEqual(reader.execute("SELECT value FROM evidence").fetchall(),[("accepted bytes",)])
                reader.close()
                self.assertFalse(Path(str(database)+"-wal").exists())
                self.assertFalse(Path(str(database)+"-shm").exists())
            finally:
                accepted.chmod(0o700)

    def test_readonly_preparation_rejects_canonical_and_symlinked_databases(self):
        with tempfile.TemporaryDirectory() as temporary:
            base=Path(temporary)/"qa"
            root=base/"validation-abcdefghijkl"
            (root/"accepted").mkdir(parents=True)
            canonical=Path(temporary)/"runtime.sqlite3"
            canonical.write_bytes(b"canonical must not change")
            (root/"accepted/runtime.sqlite3").symlink_to(canonical)
            script=definition("prepare_rehearsal_readonly_database").replace("/srv/aiql/paper/exports/agent-paper-inputs/qa",str(base))
            for target in (root,Path(temporary)):
                result=subprocess.run(["bash","-s","--",str(target)],input="set -euo pipefail\n"+script+'\nprepare_rehearsal_readonly_database "$1"\n',text=True,capture_output=True)
                self.assertNotEqual(result.returncode,0)
                self.assertEqual(canonical.read_bytes(),b"canonical must not change")

    def test_readonly_preparation_does_not_override_an_active_writer(self):
        with tempfile.TemporaryDirectory() as temporary:
            base=Path(temporary)/"qa"
            root=base/"validation-abcdefghijkl"
            (root/"accepted").mkdir(parents=True)
            database=root/"accepted/runtime.sqlite3"
            connection=sqlite3.connect(database)
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("CREATE TABLE evidence(value TEXT)")
            connection.commit()
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("INSERT INTO evidence VALUES('pending writer')")
            try:
                script=definition("prepare_rehearsal_readonly_database").replace("/srv/aiql/paper/exports/agent-paper-inputs/qa",str(base))
                result=subprocess.run(["bash","-s","--",str(root)],input="set -euo pipefail\n"+script+'\nprepare_rehearsal_readonly_database "$1"\n',text=True,capture_output=True)
                self.assertNotEqual(result.returncode,0)
                self.assertEqual(connection.execute("PRAGMA journal_mode").fetchone(),("wal",))
                self.assertEqual(connection.execute("SELECT value FROM evidence").fetchall(),[("pending writer",)])
            finally:
                connection.rollback()
                connection.close()


if __name__=="__main__":unittest.main()
