"""Exercise the real market command boundary and the diagnostic recorder contract."""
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

ROOT = Path(__file__).resolve().parents[2]
BASH = r"C:\Program Files\Git\bin\bash.exe" if os.name == "nt" else shutil.which("bash")


class MarketInputDiagnosticsTests(unittest.TestCase):
    def setUp(self):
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

    def test_raw_output_unknown_codes_and_invalid_fields_cannot_reach_the_journal(self):
        for raw in ("PRIVATE_SECRET", json.dumps({"error": {"code": "PRIVATE_SECRET"}}),
                    "PRIVATE_SECRET" * 2000):
            self.assertNotIn("PRIVATE_SECRET", json.dumps(self.event(raw=raw)))
        for changes in ({"product": "PRIVATE_SECRET"}, {"stage": "PRIVATE_SECRET"},
                        {"trading_date": "2026-99-99"}, {"requested_end": "PRIVATE_SECRET"},
                        {"exit_code": 256}, {"phase": "PRIVATE_SECRET"}):
            self.assertIsNone(self.event(**changes))



    def test_failed_current_night_stage_reaches_the_runtime_operation_log_and_rehearsal_stays_in_the_journal(self):
        raw = json.dumps({"error": {"code": "day_session_evidence_unavailable", "message": "PRIVATE_SECRET", "details": {
            "last_error_code": "day_session_incomplete", "last_error_details": {
                "failure_stage": "kbars_validation", "exception_type": "ValueError", "token": "PRIVATE_SECRET",
                "candidate_coverage": {"unix_epoch": {"bar_count": 299, "missing_count": 1, "unexpected_count": 0, "duplicate": False,
                                                      "before_window": False, "after_window": False, "missing_index": 7},
                                       "PRIVATE_MODE": {"bar_count": 1}}}}}})
        event = self.recorder.make_stage_event("night_session_evidence", "failed", "2026-10-01", raw, "4", "current")
        self.assertEqual((event["event_type"], event["component"], event["error_code"]), ("agent_paper_stage_result", "portfolio-tick", "day_session_incomplete"))
        self.assertRegex(event["batch_id"], r"^agent-paper-stage-[a-f0-9]{32}$")
        self.assertEqual(event["details"], {"response_kind": "structured_error", "tool_exit_code": 4, "failure_stage": "kbars_validation",
                                            "exception_type": "ValueError", "candidate_coverage": {"unix_epoch": {
                                                "bar_count": 299, "missing_count": 1, "unexpected_count": 0, "duplicate": False,
                                                "before_window": False, "after_window": False, "missing_index": 7}}})
        self.assertNotIn("PRIVATE", json.dumps(event))
        calls = []

        def fake_run(command, **kwargs):
            calls.append((command, kwargs))
            if command[0] == "systemd-cat":
                return types.SimpleNamespace(returncode=0, stdout=b"")
            sent = json.loads(kwargs["input"])
            return types.SimpleNamespace(returncode=0, stdout=json.dumps({"status": "diagnostic_recorded", "event_id": sent["batch_id"]}).encode())

        journal = io.StringIO()
        with patch.object(self.recorder.subprocess, "run", fake_run), patch.object(sys, "stderr", journal), \
                patch.dict(os.environ, {"AIQL_PAPER_CONTAINER": "aiql-operational"}):
            self.assertTrue(self.recorder.record_event(event, durable=True))
        self.assertEqual([c[0][0] for c in calls], ["docker", "systemd-cat"])
        self.assertEqual(calls[0][0], ["docker", "exec", "-i", "aiql-operational", "/opt/aiql/bin/entrypoint", "quant-cloud-runtime",
                                       "paper-portfolio", "record-night-diagnostic", "--environment", "paper",
                                       "--operation-log-db", "/var/lib/aiql/operation-log.sqlite3"])
        self.assertEqual(calls[0][1]["timeout"], self.recorder.RUNTIME_RECORD_TIMEOUT_SECONDS)
        self.assertEqual(json.loads(calls[0][1]["input"]), event)
        line = journal.getvalue()
        self.assertTrue(line.startswith("aiql-diagnostic "), line)
        self.assertEqual(json.loads(line[len("aiql-diagnostic "):]), {**event, "operation_log": "recorded"})
        # The journal copy goes through systemd-cat because the caller's stderr is
        # captured by the Go control plane; it is the same line.
        self.assertEqual(calls[1][0], ["systemd-cat", "-t", "aiql-diagnostic", "-p", "warning"])
        self.assertEqual(calls[1][1]["input"].decode("utf-8"), line)
        self.assertEqual(calls[1][1]["timeout"], self.recorder.JOURNAL_TIMEOUT_SECONDS)
        # A receipt for another event, a failed container command or an unusable
        # container name is not a record; the journal line says so.
        failures = (
            types.SimpleNamespace(returncode=0, stdout=json.dumps({"status": "diagnostic_recorded", "event_id": "agent-paper-stage-" + "0" * 32}).encode()),
            types.SimpleNamespace(returncode=1, stdout=b""),
            types.SimpleNamespace(returncode=0, stdout=b"not json"),
        )
        for response in failures:
            journal = io.StringIO()
            with patch.object(self.recorder.subprocess, "run", return_value=response), patch.object(sys, "stderr", journal):
                self.assertFalse(self.recorder.record_event(event, durable=True))
            self.assertEqual(json.loads(journal.getvalue()[len("aiql-diagnostic "):])["operation_log"], "unavailable")
        def no_container(command, **kwargs):
            if command[0] != "systemd-cat":
                raise AssertionError("container must not be called")
            return types.SimpleNamespace(returncode=0, stdout=b"")

        journal = io.StringIO()
        with patch.object(self.recorder.subprocess, "run", no_container), \
                patch.object(sys, "stderr", journal), patch.dict(os.environ, {"AIQL_PAPER_CONTAINER": "PRIVATE SPACE"}):
            self.assertFalse(self.recorder.record_event(event, durable=True))
        self.assertEqual(json.loads(journal.getvalue()[len("aiql-diagnostic "):])["operation_log"], "unavailable")
        # Rehearsal results and successes never enter the Paper operation log.
        rehearsal = self.recorder.make_stage_event("night_signal", "failed", "2026-09-29", "{}", "", "historical-rehearsal")
        self.assertEqual((rehearsal["mode"], rehearsal["replay"], rehearsal["error_code"], rehearsal["details"]),
                         ("replay", True, "night_signal_failed", {"response_kind": "not_applicable"}))
        success = self.recorder.make_stage_event("night_input_rehearsal", "succeeded", "2026-09-29", "{}", "", "historical-rehearsal")
        self.assertNotIn("error_code", success)
        for event_without_runtime in (rehearsal, success):
            journal = io.StringIO()
            with patch.object(self.recorder.subprocess, "run", no_container), patch.object(sys, "stderr", journal):
                self.assertTrue(self.recorder.record_event(event_without_runtime, durable=False))
            self.assertEqual(json.loads(journal.getvalue()[len("aiql-diagnostic "):])["operation_log"], "not_applicable")
        for invalid in (("PRIVATE_STAGE", "failed", "2026-10-01"), ("night_signal", "PRIVATE", "2026-10-01"), ("night_signal", "failed", "2026-99-99")):
            self.assertIsNone(self.recorder.make_stage_event(*invalid, "{}"))
        oversized = self.recorder.make_stage_event("night_signal", "failed", "2026-10-01", "x" * (self.recorder.MAX_INPUT_BYTES + 1))
        self.assertEqual(oversized["details"], {"response_kind": "oversized_envelope"})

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
            env = dict(os.environ, TEST_PYTHON=Path(sys.executable).as_posix())
            result = subprocess.run([BASH, "-s"], input=script, text=True, capture_output=True,
                                    cwd=ROOT, env=env, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("original-command-exit=6", result.stdout)
            events = [json.loads(line[len("aiql-diagnostic "):]) for line in result.stderr.splitlines() if line.startswith("aiql-diagnostic ")]
            self.assertEqual(len(events), 1, result.stderr)
            self.assertEqual(events[0]["error_code"], "finmind_http_error")
            self.assertEqual(events[0]["details"]["http_status"], 429)
            self.assertEqual(events[0]["operation_log"], "not_applicable")
            self.assertNotIn("PRIVATE_SECRET", result.stdout + result.stderr)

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
                           SNAPSHOT=json.dumps(fixture))
                result = subprocess.run([BASH, "-s"], input=harness, text=True, capture_output=True,
                                        cwd=ROOT, env=env, timeout=10)
                self.assertEqual(result.returncode, validate_code, result.stderr)
                events = [json.loads(line[len("aiql-diagnostic "):]) for line in result.stderr.splitlines() if line.startswith("aiql-diagnostic ")]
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
