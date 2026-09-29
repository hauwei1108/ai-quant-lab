"""The Host artifact has one deterministic source and a bounded SSM bootstrap."""
import importlib.util
import io
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest

import yaml
from tests.cloud.test_deployment_contract import CloudFormationLoader

ROOT = Path(__file__).resolve().parents[2]
BASH = shutil.which("bash") if os.name != "nt" else r"C:\Program Files\Git\bin\bash.exe"
spec = importlib.util.spec_from_file_location("host_control_bundle", ROOT / "deploy/aws/prepare-host-control.py")
bundle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bundle)


class HostControlBundleTests(unittest.TestCase):
    def test_bootstrap_extracts_and_cleans_every_file_in_the_actual_bundle(self):
        template = yaml.load((ROOT / "deploy/aws/template.yaml").read_text(encoding="utf-8"),Loader=CloudFormationLoader)
        command = template["Resources"]["HostControlAssociation"]["Properties"]["Parameters"]["commands"][0]
        extraction = next(line for line in command.splitlines() if line.strip().startswith("tar -xzf"))
        extracted = set(extraction.split("--no-same-owner",1)[1].split())
        cleanup = next(line for line in command.splitlines() if line.strip().startswith("trap "))
        cleaned = set(re.findall(r'\$work/([a-zA-Z0-9_.-]+)',cleanup))
        with tarfile.open(fileobj=io.BytesIO(bundle.build_bundle()),mode="r:gz") as archive:
            self.assertEqual(set(archive.getnames()),extracted)
            self.assertTrue(set(archive.getnames()) <= cleaned)

    def test_bundle_is_deterministic_and_contains_only_the_installed_sources(self):
        raw = bundle.build_bundle()
        self.assertEqual(raw, bundle.build_bundle())
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
            self.assertEqual(archive.getnames(), list(bundle.FILES))
            for member in archive.getmembers():
                self.assertTrue(member.isfile())
                self.assertEqual(member.uid, 0)
                self.assertEqual(member.mtime, 0)
                self.assertEqual(archive.extractfile(member).read(), bundle.source_path(ROOT, member.name).read_bytes().replace(b"\r\n", b"\n"))

    def test_ssm_parameter_size_stays_within_the_actual_service_limit(self):
        template = yaml.load((ROOT / "deploy/aws/template.yaml").read_text(encoding="utf-8"), Loader=CloudFormationLoader)
        parameters = template["Resources"]["HostControlAssociation"]["Properties"]["Parameters"]
        self.assertLessEqual(len(json.dumps(parameters, ensure_ascii=True).encode("utf-8")), 65536)
        command = parameters["commands"][0]
        self.assertIn("sha256sum --check --status", command)
        self.assertIn("HostControlBundleSHA256", command)
        self.assertNotIn("release_paper_candidate()", command)
        self.assertEqual(template["Parameters"]["HostControlBundleSHA256"]["AllowedPattern"], "[a-f0-9]{64}")

    def test_daily_review_is_an_independent_read_only_timer(self):
        with tarfile.open(fileobj=io.BytesIO(bundle.build_bundle()), mode="r:gz") as archive:
            self.assertIn("aiql-daily-review.service", archive.getnames())
            self.assertIn("aiql-daily-review.timer", archive.getnames())
            service = archive.extractfile("aiql-daily-review.service").read().decode()
            timer = archive.extractfile("aiql-daily-review.timer").read().decode()
        self.assertIn("aiql-agent-paper daily-review", service)
        self.assertNotIn("failure-safety", service)
        self.assertIn("Mon..Fri *-*-* 07:45:00 Asia/Taipei", timer)
        self.assertIn("Persistent=false", timer)
        installer = (ROOT / "deploy/host/install-control").read_text(encoding="utf-8")
        self.assertNotIn("systemctl enable --now aiql-daily-review.timer", installer)
        self.assertIn('if test "$review_was_enabled" = true', installer)

    def test_night_review_observations_are_bounded_and_cannot_gate_trading(self):
        host = (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        signal = host.split("portfolio_night_open() {", 1)[1].split("\n}", 1)[0]
        finalize = host.split("portfolio_finalize_session() {", 1)[1].split("\n}", 1)[0]
        for body, action in ((signal, "observe-night-signal"), (finalize, "observe-night-session")):
            command = next(line for line in body.splitlines() if "paper-portfolio " + action in line)
            self.assertIn("timeout --signal=TERM --kill-after=1s 3s docker exec", command)
            self.assertIn('paper_night_stage night_review_observation failed "$trading_date"', body)
        self.assertLess(signal.index("observe-night-signal"), signal.index('if test "$signal_side" = flat'))
        self.assertIn('return 0', signal.split('if test "$signal_side" = flat', 1)[1])
        self.assertLess(finalize.index("observe-night-session"), finalize.index('printf \'%s\\n\' "$output"'))

    @unittest.skipUnless(BASH and shutil.which("jq"), "Bash and jq required")
    def test_review_timer_requires_exact_active_portfolio_and_stopped_live(self):
        host = (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        start = host.index("rollback_failed_review_enable() {")
        function = host[start:host.index("\n}", host.index("enable_portfolio_daily_review() {", start)) + 2]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "context.json").write_text('{"operational_release_id":"review-release"}', encoding="utf-8")
            (root / "paper.current").write_text("example/runtime@sha256:" + "a" * 64, encoding="utf-8")
            function = function.replace("/srv/aiql/deployments/paper.current", (root / "paper.current").as_posix())
            function = function.replace("/var/lib/aiql-host/paper-switch.pending.json", (root / "pending").as_posix())
            script = r'''set -euo pipefail
PAPER_CONTAINER=fixture
RUNTIME_CONTEXT_HOST="$TEST_ROOT/context.json"
RECOVERY_GATE="$TEST_ROOT/recovery-gate"
portfolio_paper_runtime_fully_active() { return 0; }
require_healthy_paper() { return 0; }
portfolio_program_path() { printf 'fixture-program'; }
docker() {
 case "$*" in
  *'inspect --format'*'aiql-live'*) printf '%s' "$LIVE_STATE";;
  *'inspect --format'*'fixture'*) cat "$TEST_ROOT/paper.current";;
  *'paper-portfolio status'*) printf '{"status":"observed","release_id":"review-release","pending_order":%s,"simulation":true,"live_effect":"none"}' "$PENDING";;
  *) return 1;;
 esac
}
systemctl() {
 case "$1" in
  is-enabled) if [[ "$*" = *--quiet* ]]; then test -f "$TEST_ROOT/enabled"; elif test -f "$TEST_ROOT/enabled"; then printf enabled; else printf disabled; fi;;
  is-active) if [[ "$*" = *--quiet* ]]; then test -f "$TEST_ROOT/enabled"; elif test -f "$TEST_ROOT/enabled"; then printf active; else printf inactive; fi;;
  enable) touch "$TEST_ROOT/enabled"; printf 'enable\n' >>"$TEST_ROOT/trace"; test "$ENABLE_FAILURE" != true;;
  disable) if test "$DISABLE_FAILURE" = true; then return 1; fi; rm -f "$TEST_ROOT/enabled";;
  *) return 1;;
 esac
}
''' + function + '\nenable_portfolio_daily_review "$EXPECTED_RELEASE"\n'
            scenario = root / "review-enable.sh"
            scenario.write_text(script, encoding="utf-8", newline="\n")
            for expected, live, pending, allowed in (("review-release", "exited", "false", True), ("other-release", "exited", "false", False), ("review-release", "running", "false", False), ("review-release", "exited", "true", False)):
                (root / "enabled").unlink(missing_ok=True)
                result = subprocess.run([BASH, scenario.as_posix()], env=dict(os.environ, TEST_ROOT=root.as_posix(), EXPECTED_RELEASE=expected, LIVE_STATE=live, PENDING=pending, ENABLE_FAILURE="false", DISABLE_FAILURE="false"), capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode == 0, allowed, result.stderr)
                self.assertEqual((root / "enabled").exists(), allowed)
                if allowed:
                    self.assertIn('"status":"review_timer_enabled"', result.stdout)
            for disable_failure, expected_rollback in (("false", "rollback=true"), ("true", "rollback=false")):
                (root / "enabled").unlink(missing_ok=True)
                result = subprocess.run([BASH, scenario.as_posix()], env=dict(os.environ, TEST_ROOT=root.as_posix(), EXPECTED_RELEASE="review-release", LIVE_STATE="exited", PENDING="false", ENABLE_FAILURE="true", DISABLE_FAILURE=disable_failure), capture_output=True, text=True, timeout=5)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(expected_rollback, result.stderr)
                self.assertEqual((root / "enabled").exists(), disable_failure == "true")
            (root / "enabled").unlink(missing_ok=True)
            (root / "pending").write_text("migration in progress", encoding="utf-8")
            result = subprocess.run([BASH, scenario.as_posix()], env=dict(os.environ, TEST_ROOT=root.as_posix(), EXPECTED_RELEASE="review-release", LIVE_STATE="exited", PENDING="false", ENABLE_FAILURE="false", DISABLE_FAILURE="false"), capture_output=True, text=True, timeout=5)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse((root / "enabled").exists())
        workflow = (ROOT / ".github/workflows/cloud-operations.yml").read_text(encoding="utf-8")
        template = (ROOT / "deploy/aws/template.yaml").read_text(encoding="utf-8")
        self.assertIn("- paper-review-enable", workflow)
        self.assertIn('paper-review-enable) sudo /usr/local/bin/aiql-agent-paper review-enable "$SSM_ObjectKey"', template)


if __name__ == "__main__":
    unittest.main()
