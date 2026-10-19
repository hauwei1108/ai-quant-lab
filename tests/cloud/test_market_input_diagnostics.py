"""Exercise the real market command boundary and the CloudWatch spool contract."""
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import shlex
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

from tests.cloud.test_agent_paper_operational_day import agent_paper_log_uploader_source

ROOT = Path(__file__).resolve().parents[2]
BASH = r"C:\Program Files\Git\bin\bash.exe" if os.name == "nt" else shutil.which("bash")


class MarketInputDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        if os.name == "nt":
            stub = types.SimpleNamespace(LOCK_EX=1, LOCK_NB=2, flock=lambda *args: None)
            module_patch = patch.dict(sys.modules, {"fcntl": stub})
            module_patch.start()
            self.addCleanup(module_patch.stop)
        spec = importlib.util.spec_from_file_location(
            "market_input_diagnostics", ROOT / "deploy/host/market_input_diagnostics.py"
        )
        self.recorder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.recorder)

    def event(self, **overrides):
        values = dict(
            phase="premarket", stage="sync", product="TX", trading_date="2026-10-01",
            requested_start="2021-01-04", requested_end="2026-09-30",
            status="failed", exit_code=6, source_mode="current",
            raw=json.dumps({"status": "error", "error": {"code": "finmind_http_error",
                "message": "PRIVATE_SECRET", "details": {"http_status": 503,
                    "token": "PRIVATE_SECRET"}}}),
        )
        values.update(overrides)
        return self.recorder.make_event(**values)

    def test_failure_identifies_the_dataset_dates_step_and_provider_code(self):
        event = self.event()
        self.assertEqual(event["stage"], "market_input.sync")
        self.assertEqual(event["status"], "failed")
        self.assertEqual(event["error_code"], "finmind_http_error")
        self.assertEqual(event["details"], {
            "product": "TX", "requested_start": "2021-01-04", "requested_end": "2026-09-30",
            "tool_exit_code": 6, "response_kind": "structured_error", "http_status": 503,
        })
        self.assertNotIn("PRIVATE_SECRET", json.dumps(event))

    def test_archive_and_market_root_validation_have_different_error_codes(self):
        for stage in ("archive", "validation"):
            event = self.event(stage=stage, product="market-bundle", raw="", exit_code=1)
            self.assertEqual(event["error_code"], "market_input_" + stage + "_failed")
            self.assertNotEqual(event["error_code"], "market_data_unavailable")

    def test_backup_provider_success_has_bounded_reason_without_raw_data(self):
        event=self.event(status="succeeded",exit_code=0,raw=json.dumps({"data":{
            "selected_provider":"taifex","required_date":"2026-10-06","used_verified_cache":False,
            "primary_error":"finmind_unavailable","token":"PRIVATE_SECRET","rows":["PRIVATE_SECRET"]}}))
        self.assertEqual(event["details"]["selected_provider"],"taifex")
        self.assertEqual(event["details"]["primary_error"],"finmind_unavailable")
        self.assertNotIn("PRIVATE_SECRET",json.dumps(event))

    def test_used_provider_errors_keep_their_existing_fixed_error_codes(self):
        codes = (
            "schema_mismatch", "finmind_government_bank_provider_error", "finmind_government_bank_row_invalid",
            "finmind_government_bank_duplicate", "finmind_government_bank_schema_mismatch",
            "institutional_dataset_empty", "institutional_dataset_ambiguous", "institutional_dataset_incomplete",
            "institutional_dataset_invalid", "institutional_schema_mismatch", "twse_sector_total_return_empty",
            "twse_sector_total_return_schema_mismatch", "twse_sector_total_return_duplicate",
            "twse_sector_total_return_invalid", "twse_market_breadth_schema_mismatch",
            "twse_market_breadth_http_error", "twse_market_breadth_unavailable", "twse_market_breadth_invalid_response",
        )
        for code in codes:
            with self.subTest(code=code):
                event = self.event(raw=json.dumps({"error": {"code": code, "message": "PRIVATE_SECRET"}}))
                self.assertEqual(event["error_code"], code)
                self.assertNotIn("PRIVATE_SECRET", json.dumps(event))

    def test_raw_output_unknown_codes_and_invalid_fields_cannot_reach_the_spool(self):
        for raw in ("PRIVATE_SECRET", json.dumps({"error": {"code": "PRIVATE_SECRET"}}),
                    "PRIVATE_SECRET" * 2000):
            self.assertNotIn("PRIVATE_SECRET", json.dumps(self.event(raw=raw)))
        for changes in ({"product": "PRIVATE_SECRET"}, {"stage": "PRIVATE_SECRET"},
                        {"trading_date": "2026-99-99"}, {"requested_end": "PRIVATE_SECRET"},
                        {"exit_code": 256}, {"phase": "PRIVATE_SECRET"}):
            self.assertIsNone(self.event(**changes))

    def test_cloudwatch_uploader_accepts_the_atomically_queued_event(self):
        uploader = types.ModuleType("uploader")
        exec(compile(agent_paper_log_uploader_source(), "uploader", "exec"), uploader.__dict__)
        with tempfile.TemporaryDirectory() as folder:
            spool = Path(folder) / "spool"
            self.assertTrue(self.recorder.queue_event(self.event(), spool))
            paths = list(spool.glob("*.json"))
            self.assertEqual(len(paths), 1)
            self.assertIsNotNone(uploader.valid_batch(paths[0]))
            self.assertEqual(list(spool.glob("*.pending")), [])
            self.assertNotIn("PRIVATE_SECRET", paths[0].read_text())
            # A blocked recorder remains best effort and does not overwrite logs.
            self.assertFalse(self.recorder.queue_event(self.event(), paths[0]))

    def test_control_record_loads_the_installed_uploader_and_go_nanoseconds(self):
        # On the Host the uploader is installed without a .py suffix, so the
        # plain import fails; Go emits nine fractional digits.
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            installed = root / "aiql-agent-paper-log-uploader"
            installed.write_bytes((ROOT / "deploy/host/agent_paper_log_uploader.py").read_bytes())
            spool = root / "spool"
            event = {"stage": "portfolio.runtime.reconcile", "status": "failed", "error_code": "broker_snapshot_failed",
                     "occurred_at": "2026-10-19T14:05:00.123456789+08:00",
                     "details": {"failure_stage": "orders_refresh", "account": "PRIVATE_ACCOUNT"}}
            with patch.dict(sys.modules, {"agent_paper_log_uploader": None}), \
                    patch.dict(os.environ, {"AIQL_AGENT_PAPER_LOG_SPOOL_DIR": str(spool)}), \
                    patch.object(self.recorder, "INSTALLED_UPLOADER", str(installed)):
                self.assertEqual(self.recorder.record_control(json.dumps(event)), 0)
                self.assertEqual(self.recorder.record_control(json.dumps({**event, "occurred_at": "2026-10-19T06:05:00.1Z"})), 0)
            records = sorted(json.loads(json.loads(path.read_text())[0]["message"])["occurred_at"] for path in spool.glob("*.json"))
            self.assertEqual(records, ["2026-10-19T06:05:00.100000+00:00", "2026-10-19T14:05:00.123456+08:00"])
            self.assertNotIn("PRIVATE_", "".join(path.read_text() for path in spool.glob("*.json")))
            with patch.dict(sys.modules, {"agent_paper_log_uploader": None}), \
                    patch.dict(os.environ, {"AIQL_AGENT_PAPER_LOG_SPOOL_DIR": str(spool)}), \
                    patch.object(self.recorder, "INSTALLED_UPLOADER", str(root / "missing")):
                self.assertEqual(self.recorder.record_control(json.dumps(event)), 1)

    def test_rehearsal_records_are_explicitly_distinguished_from_paper(self):
        event = self.event(source_mode="historical-rehearsal")
        self.assertEqual(event["mode"], "replay")
        self.assertTrue(event["replay"])

    @unittest.skipUnless(BASH, "Bash required")
    def test_real_command_wrapper_preserves_exit_code_and_discards_sensitive_diagnostics(self):
        source = (ROOT / "deploy/host/aiql-paper-tools").read_text(encoding="utf-8")
        helpers = source[source.index("paper_market_stage() {"):source.index("sync_agent_market_roots() {")]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            if os.name == "nt":
                (path / "fcntl.py").write_text("LOCK_EX=1\nLOCK_NB=2\ndef flock(*args): pass\n")
            script = helpers.replace("/usr/local/bin/market_input_diagnostics.py",
                                     shlex.quote((ROOT / "deploy/host/market_input_diagnostics.py").as_posix()))
            script = "set -euo pipefail\n" + script + r'''
market_input_phase=premarket
market_input_day=2026-10-01
python3() { command "$TEST_PYTHON" "$@"; }
timeout() { shift 2; "$@"; }
docker() { printf '{"error":{"code":"finmind_http_error","message":"PRIVATE_SECRET","details":{"http_status":429}}}'; return 6; }
if output=$(paper_market_command sync TX 2021-01-04 2026-09-30 docker exec fixture); then
  exit 90
else
  result=$?
fi
test "$result" -eq 6
printf 'original-command-exit=%s\n' "$result"
'''
            env = dict(os.environ, TEST_PYTHON=Path(sys.executable).as_posix(),
                       AIQL_AGENT_PAPER_LOG_SPOOL_DIR=path.as_posix(), PYTHONPATH=path.as_posix())
            result = subprocess.run([BASH, "-s"], input=script, text=True, capture_output=True,
                                    cwd=ROOT, env=env, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("original-command-exit=6", result.stdout)
            event = json.loads(json.loads(next(path.glob("*.json")).read_text())[0]["message"])
            self.assertEqual(event["error_code"], "finmind_http_error")
            self.assertEqual(event["details"]["http_status"], 429)
            self.assertNotIn("PRIVATE_SECRET", next(path.glob("*.json")).read_text())

    @unittest.skipUnless(BASH and shutil.which("jq"), "Bash and jq required")
    def test_real_prepare_input_distinguishes_archive_failure_from_rejected_market_roots(self):
        source = (ROOT / "deploy/host/aiql-paper-tools").read_text(encoding="utf-8")
        helpers = source[source.index("paper_market_stage() {"):source.index("sync_agent_market_roots() {")]
        prepare = source[source.index("capture_inputs() {"):source.index("rehearse_agent_paper_decision() {")]
        archive = source[source.index("archive_agent_market_roots() {"):source.index("agent_market_root_available() {")]
        for archive_failure, missing_roots, validate_code in ((True, False, 0), (False, True, 0), (False, False, 5)):
            with self.subTest(archive_failure=archive_failure, missing_roots=missing_roots, validate_code=validate_code), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                (root / "context.json").write_text('{"daily_context_schema_version":1}')
                if os.name == "nt":
                    (root / "fcntl.py").write_text("LOCK_EX=1\nLOCK_NB=2\ndef flock(*args): pass\n")
                functions = (helpers + archive + prepare).replace(
                    "/usr/local/bin/market_input_diagnostics.py", shlex.quote((ROOT / "deploy/host/market_input_diagnostics.py").as_posix())
                ).replace("export_root=/srv/aiql/paper/exports/agent-paper-inputs", "export_root=" + shlex.quote((root / "exports").as_posix()))
                fixture = dict(cash_only_reason="market_data_unavailable" if missing_roots or archive_failure else "",
                               market_roots=[] if missing_roots or archive_failure else [{"file_count": 1}])
                harness = r'''set -euo pipefail
PAPER_CONTAINER=fixture
RUNTIME_CONTEXT=/fixture/context
RUNTIME_CONTEXT_HOST="$TEST_ROOT/context.json"
TRIAL_RUNTIME_CONTEXT=/fixture/trial
INBOX_ROOT="$TEST_ROOT/inbox"
python3() { command "$TEST_PYTHON" "$@"; }
timeout() { shift 2; "$@"; }
jq() { command jq "$@" | tr -d '\r'; }
date() { if [[ "$*" = *yesterday* ]]; then printf 2026-09-30; else printf 2026-10-01; fi; }
install() { mkdir -p "${!#}"; }
chown() { :; }
chmod() { :; }
read_agent_market_roots() { AGENT_MARKET_ROOTS=(workspace/data/market/finmind/TaiwanFuturesDaily/TX); AGENT_MARKET_AVAILABLE_ROOTS=("${AGENT_MARKET_ROOTS[@]}"); AGENT_MARKET_FAILED_ROOTS=(); }
sync_agent_market_roots() { return 0; }
tar() { if test "$ARCHIVE_FAILURE" = true; then return 2; fi; printf data >"$4"; }
docker() {
 case "$*" in
  *' capture-input '*) printf '%s' "$SNAPSHOT" >"$TEST_ROOT/inbox/2026-10-01/premarket.input.json.pending"
     printf '%s\n' "$*" >"$TEST_ROOT/capture-arguments";;
  *' validate-input '*) return "$VALIDATE_CODE";;
  *) return 1;;
 esac
}
''' + functions + "\ncapture_inputs premarket\n"
                env = dict(os.environ, TEST_ROOT=root.as_posix(), TEST_PYTHON=Path(sys.executable).as_posix(),
                           ARCHIVE_FAILURE=str(archive_failure).lower(), VALIDATE_CODE=str(validate_code),
                           SNAPSHOT=json.dumps(fixture), PYTHONPATH=root.as_posix(),
                           AIQL_AGENT_PAPER_LOG_SPOOL_DIR=(root / "spool").as_posix())
                result = subprocess.run([BASH, "-s"], input=harness, text=True, capture_output=True,
                                        cwd=ROOT, env=env, timeout=10)
                self.assertEqual(result.returncode, validate_code, result.stderr)
                events = [json.loads(json.loads(path.read_text())[0]["message"]) for path in (root / "spool").glob("*.json")]
                failures = [event for event in events if event["status"] == "failed"]
                self.assertEqual(len(failures), 1, events)
                self.assertEqual(failures[0]["stage"], "market_input.archive" if archive_failure else "market_input.validation")
                if archive_failure:
                    self.assertIn("--cash-only-reason market_data_unavailable", (root / "capture-arguments").read_text())
                if missing_roots:
                    self.assertEqual(failures[0]["error_code"], "market_evidence_unusable")
                    self.assertEqual(failures[0]["details"]["cash_only_reason"], "market_data_unavailable")
                    self.assertEqual(failures[0]["details"]["market_file_count"], 0)
                    self.assertEqual(failures[0]["details"]["market_root_count"], 0)


if __name__ == "__main__":
    unittest.main()
