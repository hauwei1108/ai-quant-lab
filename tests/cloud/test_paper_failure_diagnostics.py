"""Failure recovery keeps required inputs and verifies exact replay evidence."""
from pathlib import Path
import os
import shutil
import subprocess
import unittest
import hashlib
import json
import tempfile

ROOT = Path(__file__).resolve().parents[2]
BASH = shutil.which("bash") if os.name != "nt" else r"C:\Program Files\Git\bin\bash.exe"


class PaperDayRecoveryTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("jq"), "native Host jq required")
    def test_daily_prepare_rejects_parent_release_names_before_candidate_cleanup(self):
        import base64
        source = (ROOT / "deploy/host/aiql-host").read_text(encoding="utf-8")
        function = source[source.index("prepare_daily_candidate() ("):]
        validation = function[:function.index("  image=$(")] + "\nprintf accepted\n)\nprepare_daily_candidate \"$1\"\n"
        if os.name == "nt":
            validation = 'set -o pipefail\njq() { command jq "$@" | tr -d "\\r"; }\npython3() { command python "$@"; }\n' + validation
        for release, accepted in (("daily-r5",True),(".",False),("..",False)):
            request = json.dumps({"release_id":release},separators=(",",":")).encode()
            encoded = base64.urlsafe_b64encode(request).decode().rstrip("=")
            completed = subprocess.run([BASH,"-c",validation,"test",encoded],capture_output=True,text=True,timeout=5)
            self.assertEqual(completed.returncode==0,accepted,completed.stderr)

    @unittest.skipUnless(shutil.which("jq"), "native Host jq required")
    def test_daily_prepare_can_use_only_an_exact_bound_prior_candidate_context(self):
        source = (ROOT / "deploy/host/aiql-host").read_text(encoding="utf-8")
        helper = source[source.index("daily_original_context() {"):source.index("prepare_daily_candidate() (")]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            runtime = root / "paper/runtime"
            runtime.mkdir(parents=True)
            candidate = root / "daily-candidates/prior"
            context = candidate / "runtime-control/contexts/prior.json"
            context.parent.mkdir(parents=True)
            source_image = "example.invalid/runtime@sha256:" + "a" * 64
            raw = json.dumps({
                "daily_context_schema_version":1,"context_id":"paper-daily-selection",
                "task_id":"paper-daily-selection","mode":"paper","status":"active","product":"TMF",
                "maximum_total_contracts":1,"maximum_planned_loss_twd":4000,
                "operational_release_id":"prior","exact_image_digest":source_image,
                "simulation":True,"live_effect":"none",
            },sort_keys=True,separators=(",",":")).encode()
            context.write_bytes(raw)
            relative = "workspace/automation/runtime-control/contexts/prior.json"
            metadata = {
                "portfolio_candidate_schema_version": 2,
                "release_id": "prior",
                "image_digest": source_image,
                "context_reference": {"path": relative, "sha256": hashlib.sha256(raw).hexdigest()},
                "artifacts": [{"path": relative, "sha256": hashlib.sha256(raw).hexdigest()}],
            }
            (candidate / "prepared.json").write_text(json.dumps(metadata),encoding="utf-8")
            request = json.dumps({"source_release_id":"prior"})
            mapped = helper.replace("/srv/aiql/paper/runtime",runtime.as_posix()).replace(
                "/srv/aiql/daily-candidates",(root/"daily-candidates").as_posix()
            )
            script = 'set -o pipefail\n' + (('jq() { command jq "$@" | tr -d "\\r"; }\n') if os.name == "nt" else "") + mapped + '\ndaily_original_context "$1" "$2"\n'
            completed = subprocess.run([BASH,"-c",script,"test",request,"target"],capture_output=True,text=True,timeout=5)
            self.assertEqual(completed.returncode,0,completed.stderr)
            self.assertEqual(Path(completed.stdout.strip()),context)
            active = runtime / "agent-paper-runtime-context.json"
            active.mkdir()
            invalid_active = subprocess.run([BASH,"-c",script,"test",request,"target"],capture_output=True,text=True,timeout=5)
            self.assertNotEqual(invalid_active.returncode,0)
            active.rmdir()
            metadata["artifacts"][0]["sha256"] = "0" * 64
            (candidate / "prepared.json").write_text(json.dumps(metadata),encoding="utf-8")
            rejected = subprocess.run([BASH,"-c",script,"test",request,"target"],capture_output=True,text=True,timeout=5)
            self.assertNotEqual(rejected.returncode,0)
            metadata["artifacts"][0]["sha256"] = hashlib.sha256(raw).hexdigest()
            mismatched = json.loads(raw)
            mismatched["operational_release_id"] = "other"
            mismatched_raw = json.dumps(mismatched,sort_keys=True,separators=(",",":")).encode()
            context.write_bytes(mismatched_raw)
            metadata["context_reference"]["sha256"] = hashlib.sha256(mismatched_raw).hexdigest()
            metadata["artifacts"][0]["sha256"] = hashlib.sha256(mismatched_raw).hexdigest()
            (candidate / "prepared.json").write_text(json.dumps(metadata),encoding="utf-8")
            identity_mismatch = subprocess.run([BASH,"-c",script,"test",request,"target"],capture_output=True,text=True,timeout=5)
            self.assertNotEqual(identity_mismatch.returncode,0)
            context.write_bytes(raw)
            metadata["context_reference"]["sha256"] = hashlib.sha256(raw).hexdigest()
            metadata["artifacts"][0]["sha256"] = hashlib.sha256(raw).hexdigest()
            (candidate / "prepared.json").write_text(json.dumps(metadata),encoding="utf-8")
            self_reference = subprocess.run([BASH,"-c",script,"test",request,"prior"],capture_output=True,text=True,timeout=5)
            self.assertNotEqual(self_reference.returncode,0)

    @unittest.skipIf(os.name == "nt", "Linux Host memory limit required")
    def test_prepare_request_validation_fits_bounded_host_memory(self):
        import resource
        source = (ROOT / "deploy/host/aiql-host").read_text(encoding="utf-8")
        function = source[source.index("prepare_daily_candidate() ("):]
        validation = function[:function.index("  request=$(")] + "\nprintf 'accepted'\n)\nprepare_daily_candidate \"$1\"\n"
        def limit_memory():
            resource.setrlimit(resource.RLIMIT_AS, (128 * 1024 * 1024, 128 * 1024 * 1024))
        for value, accepted in (("a" * 4000, True), ("a" * 16384, True), ("a" * 16385, False), ("", False), ("bad/input", False)):
            with self.subTest(length=len(value), accepted=accepted):
                result = subprocess.run([BASH, "-c", validation, "test", value], capture_output=True, text=True, timeout=5, preexec_fn=limit_memory)
                self.assertEqual(result.returncode == 0, accepted, result.stderr)

    def test_bounded_operation_has_an_explicit_execution_timeout(self):
        from tests.cloud.test_deployment_contract import CloudFormationLoader
        import yaml
        template=yaml.load((ROOT/"deploy/aws/template.yaml").read_text(encoding="utf-8"),Loader=CloudFormationLoader)
        steps=template["Resources"]["CloudOperationsDocument"]["Properties"]["Content"]["mainSteps"]
        self.assertEqual(steps[0]["inputs"]["timeoutSeconds"],"1200")

    @unittest.skipUnless(shutil.which("jq"), "native Host jq required")
    def test_prepared_cache_must_prove_this_exact_requested_rehearsal(self):
        source = (ROOT / "deploy/host/aiql-host").read_text(encoding="utf-8")
        helper = source[source.index("verify_daily_rehearsal_cache() {"):source.index("prepare_daily_candidate() (")]
        proposal = {"action":"select","strategy_id":"A"}
        digest = hashlib.sha256((json.dumps(proposal,sort_keys=True,separators=(",",":"))+"\n").encode()).hexdigest()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"prepared.json"
            for existing, accepted in (({},False),({"status":"passed","proposal_sha256":"0"*64},False),({"status":"passed","proposal_sha256":digest},True)):
                path.write_text(json.dumps({"selection_rehearsal":existing}),encoding="utf-8")
                script = ('set -o pipefail\n' + ('jq() { command jq \"$@\" | tr -d \"\\r\"; }\n' if os.name == 'nt' else '') + helper) + '\nverify_daily_rehearsal_cache "$1" "$2"\n'
                result = subprocess.run([BASH,"-c",script,"test",str(path),json.dumps({"replay_proposal":proposal})],capture_output=True,text=True,timeout=5)
                self.assertEqual(result.returncode==0,accepted,result.stderr)

    def test_failure_safety_keeps_inputs_and_eod_removes_them(self):
        source = (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        cleanup = source[source.index("cleanup_agent_paper_day() {"):source.index("trading_day_state() {")]
        start = source.index('  eod-safety)\n', source.index('case "$action" in', source.index('CONTROL_OBJECT_KEY=""')))
        end = source.index('  trial-eod-safety)\n', start)
        action_cases = source[start:end]
        for action, removed in (("failure-safety", False), ("eod-safety", True)):
            with self.subTest(action=action):
                script = '''set -eu
INBOX_ROOT=/isolated/inbox
DECISION_ROOT=/isolated/decisions
systemctl() { printf 'failed'; }
rm() { printf 'remove:%s\\n' "$*"; }
date() { printf '2026-09-11'; }
trading_day_state() { printf 'open'; }
notify_agent_paper() { :; }
run_safety() { EXECUTION_CLEANUP_READY=true; EXECUTION_CLEANUP_TRADING_DATE=2026-09-11; }
record_agent_paper_profit_loss() { printf 'report:%s\n' "$1"; return 1; }
''' + cleanup + '\naction=' + action + '\ncase "$action" in\n' + action_cases + '\nesac\n'
                result = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("report:2026-09-11", result.stdout)
                self.assertLess(result.stdout.index("report:2026-09-11"), result.stdout.index("agent-paper-broker-context.json"))
                self.assertEqual("/isolated/inbox/2026-09-11" in result.stdout, removed)
                self.assertIn("agent-paper-broker-context.json", result.stdout)

    def test_profit_loss_report_is_bounded_and_requires_cleanup_readiness(self):
        source = (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        helper = source[source.index("record_agent_paper_profit_loss() {"):source.index("run_trial_paper_session() {")]
        self.assertIn("timeout --signal=TERM --kill-after=5s 30s", helper)
        self.assertIn("quant-cloud-runtime paper-day trade-report", helper)
        self.assertIn("--environment paper", helper)
        self.assertIn("--db /var/lib/aiql/runtime.sqlite3", helper)
        self.assertIn('--task-context "$RUNTIME_CONTEXT"', helper)
        start = source.index('  eod-safety)\n', source.index('case "$action" in', source.index('CONTROL_OBJECT_KEY=""')))
        end = source.index('  trial-eod-safety)\n', start)
        action_cases = source[start:end]
        script = '''set -eu
INBOX_ROOT=/isolated/inbox
DECISION_ROOT=/isolated/decisions
systemctl() { printf 'failed'; }
rm() { :; }
date() { printf '2026-09-11'; }
trading_day_state() { printf 'open'; }
notify_agent_paper() { :; }
run_safety() { EXECUTION_CLEANUP_READY=false; EXECUTION_CLEANUP_TRADING_DATE=2026-09-11; }
record_agent_paper_profit_loss() { printf 'unexpected-report\n'; }
cleanup_agent_paper_day() { :; }
action=eod-safety
case "$action" in
''' + action_cases + '\nesac\n'
        result = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("unexpected-report", result.stdout)

    def test_intraday_restores_premarket_before_its_own_phase(self):
        source = (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        helper = source[source.index("create_agent_paper_decision() {"):source.index("# The Trial has a separate inbox")]
        script = '''set -eu
date() { printf '2026-09-11'; }
jq() { return 0; }
trading_day_state() { printf 'open'; }
restore_daily_selection() { printf 'restore:%s\\n' "$1"; }
''' + helper + '\ncreate_agent_paper_decision intraday /context /host-context /inbox /decisions\n'
        result = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["restore:premarket", "restore:intraday"])
