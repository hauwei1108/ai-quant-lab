"""The Host artifact has one deterministic source and a bounded SSM bootstrap."""
import importlib.util
import io
import json
import re
from pathlib import Path
import tarfile
import unittest

import yaml
from tests.cloud.test_deployment_contract import CloudFormationLoader

ROOT = Path(__file__).resolve().parents[2]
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


if __name__ == "__main__":
    unittest.main()
