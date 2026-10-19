"""Deterministic mixed binary/text Host artifact and bounded bootstrap."""
import hashlib
import importlib.util
import io
import json
import re
from pathlib import Path
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import yaml
from tests.cloud.test_deployment_contract import CloudFormationLoader

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("host_control_bundle", ROOT / "deploy/aws/prepare-host-control.py")
bundle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bundle)

def fixture_elf():
    raw = bytearray(64)
    raw[:7] = b"\x7fELF\x02\x01\x01"
    struct.pack_into("<HH", raw, 16, 2, 183)
    return bytes(raw) + b"\x00binary\r\nbytes\xff\r\n"

def compiled():
    return bundle.CompiledBinary(fixture_elf(), "a" * 40, "b" * 64)

class HostControlBundleTests(unittest.TestCase):
    def test_bootstrap_extracts_and_cleans_exact_bundle_members(self):
        template = yaml.load((ROOT / "deploy/aws/template.yaml").read_text(encoding="utf-8"), Loader=CloudFormationLoader)
        command = template["Resources"]["HostControlAssociation"]["Properties"]["Parameters"]["commands"][0]
        extraction = next(line for line in command.splitlines() if line.strip().startswith("tar -xzf"))
        extracted = set(extraction.split("--no-same-owner", 1)[1].split())
        cleanup = next(line for line in command.splitlines() if line.strip().startswith("trap "))
        cleaned = set(re.findall(r'\$work/([a-zA-Z0-9_.-]+)', cleanup))
        self.assertEqual(set(bundle.FILES), extracted)
        self.assertTrue(set(bundle.FILES) <= cleaned)

    def test_bundle_preserves_binary_bytes_and_is_reproducible_without_compilation(self):
        with patch.object(bundle, "compile_binary", side_effect=AssertionError("unit test must inject binary")):
            raw = bundle.build_bundle(binary=compiled())
            self.assertEqual(raw, bundle.build_bundle(binary=compiled()))
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
            self.assertEqual(archive.getnames(), list(bundle.FILES))
            manifest = json.loads(archive.extractfile(bundle.BUILD).read())
            self.assertEqual(manifest["target"], "linux/arm64")
            self.assertEqual(manifest["source_revision"], "a" * 40)
            self.assertEqual(manifest["binary_sha256"], hashlib.sha256(fixture_elf()).hexdigest())
            for member in archive.getmembers():
                self.assertTrue(member.isfile())
                self.assertEqual((member.uid, member.gid, member.mtime), (0, 0, 0))
                actual = archive.extractfile(member).read()
                if member.name == bundle.BINARY:
                    self.assertEqual(actual, fixture_elf())
                    self.assertIn(b"\r\n", actual)
                elif member.name != bundle.BUILD:
                    self.assertEqual(actual, bundle.source_path(ROOT, member.name).read_bytes().replace(b"\r\n", b"\n"))
                if member.name not in {bundle.BUILD, "install-control"}:
                    self.assertEqual(manifest["files"][member.name], hashlib.sha256(actual).hexdigest())
            self.assertFalse({"portfolio_recovery.py", "portfolio_repair.py", "paper_switch.py", "daily_release.py"} & set(archive.getnames()))

    def test_binary_and_source_identity_are_required(self):
        wrong = bytearray(fixture_elf())
        struct.pack_into("<H", wrong, 18, 62)
        for value in (bundle.CompiledBinary(bytes(wrong), "a"*40, "b"*64),
                      bundle.CompiledBinary(b"#!/bin/bash\n", "a"*40, "b"*64),
                      bundle.CompiledBinary(fixture_elf(), "unknown", "b"*64)):
            with self.assertRaises(ValueError):
                bundle.build_bundle(binary=value)
        with self.assertRaises(TypeError):
            bundle.build_bundle(binary=Path("untyped"))

    def test_compile_uses_fixed_target_trimpath_and_source_revision(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "cmd/quant-paper-control"
            source.mkdir(parents=True)
            (source / "main.go").write_text("package main\n", encoding="utf-8")
            (root / "go.mod").write_text("module fixture\n", encoding="utf-8")
            (root / "go.sum").write_text("", encoding="utf-8")
            calls = []
            def output(command, **kwargs):
                calls.append(command)
                if command[0] == "git":
                    return "a"*40 + "\n"
                self.assertEqual(kwargs["env"]["GOOS"], "linux")
                self.assertEqual(kwargs["env"]["GOARCH"], "arm64")
                self.assertEqual(kwargs["env"]["CGO_ENABLED"], "0")
                return json.dumps({"Dir": str(source), "GoFiles": ["main.go"]})
            def run(command, **kwargs):
                calls.append(command)
                Path(command[command.index("-o")+1]).write_bytes(fixture_elf())
            with patch.object(bundle.subprocess, "check_output", side_effect=output), patch.object(bundle.subprocess, "run", side_effect=run):
                value = bundle.compile_binary(root)
            build = next(command for command in calls if command[:2] == ["go", "build"])
            self.assertIn("-trimpath", build)
            self.assertIn("-buildvcs=false", build)
            self.assertIn("-ldflags=-X main.sourceRevision="+"a"*40, build)
            self.assertEqual(value.content, fixture_elf())
            self.assertRegex(value.source_hash, r"^[a-f0-9]{64}$")

    def test_plan_bytes_have_one_repository_source(self):
        for name in (bundle.DAILY_PLAN, bundle.TRIAL_PLAN):
            self.assertEqual(bundle.source_path(ROOT, name), ROOT / "workspace/automation/definitions" / name)
            self.assertFalse((ROOT / "deploy/host" / name).exists())

    def test_ssm_size_and_single_identifier_configuration(self):
        template = yaml.load((ROOT / "deploy/aws/template.yaml").read_text(encoding="utf-8"), Loader=CloudFormationLoader)
        parameters = template["Resources"]["HostControlAssociation"]["Properties"]["Parameters"]
        self.assertLessEqual(len(json.dumps(parameters, ensure_ascii=True).encode("utf-8")), 65536)
        command = parameters["commands"][0]
        self.assertIn("sha256sum --check --status", command)
        self.assertIn("LOG_GROUP='/${ProjectName}/runtime'", command)
        self.assertIn("OPENAI_SECRET='${OpenAIPaperDecisionSecret}'", command)
        agent = template["Resources"]["AgentPaperHostAssociation"]["Properties"]["Parameters"]["commands"][0]
        self.assertNotIn("agent-paper.env", agent)
        self.assertIn("/usr/local/bin/aiql-agent-paper install", agent)

    def test_review_remains_read_only_and_normal_build_never_deploys(self):
        service = (ROOT / "deploy/host/aiql-daily-review.service").read_text(encoding="utf-8")
        self.assertIn("aiql-agent-paper daily-review", service)
        self.assertNotIn("failure-safety", service)
        workflow = (ROOT / ".github/workflows/cloud-runtime.yml").read_text(encoding="utf-8")
        self.assertIn("go test ./internal/papercontrol ./internal/paperday ./cmd/quant-paper-control", workflow)
        self.assertIn("Build the verified Linux ARM64 Host control archive", workflow)

if __name__ == "__main__":
    unittest.main()
