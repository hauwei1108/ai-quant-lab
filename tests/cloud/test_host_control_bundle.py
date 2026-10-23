"""Deterministic mixed binary/text Host artifact and bounded bootstrap."""
import hashlib
import importlib.util
import io
import json
import re
from pathlib import Path
import shutil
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
spec = importlib.util.spec_from_file_location("host_control_bundle", ROOT / "scripts/build-host-control.py")
bundle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bundle)

def fixture_elf(arch="amd64"):
    raw = bytearray(64)
    raw[:7] = b"\x7fELF\x02\x01\x01"
    struct.pack_into("<HH", raw, 16, 2, bundle.MACHINES[arch])
    return bytes(raw) + b"\x00binary\r\nbytes\xff\r\n"

def compiled(arch="amd64"):
    return bundle.CompiledBinary(fixture_elf(arch), "a" * 64)

FIXTURE_MAIN = b'package main\n\nvar sourceRevision = "unbuilt"\n\nfunc main() { println(sourceRevision) }\n'

def fixture_module(root, main=FIXTURE_MAIN):
    """A minimal Go module laid out like the Host control command."""
    source = root / "cmd/quant-paper-control"
    source.mkdir(parents=True)
    (source / "main.go").write_bytes(main)
    (root / "go.mod").write_bytes(b"module fixture\n\ngo 1.20\n")
    (root / "go.sum").write_bytes(b"")
    return source

def docs_only_change(root):
    """Everything a docs, test or Runtime-only commit may touch outside Go build inputs."""
    (root / "README.md").write_bytes(b"# docs-only commit\n")
    (root / "docs").mkdir()
    (root / "docs/notes.md").write_bytes(b"unrelated prose\n")
    (root / "cmd/quant-paper-control/main_test.go").write_bytes(b"package main\n")

def expected_source_revision(root, names):
    digest = hashlib.sha256()
    for name in sorted(names):
        digest.update(name.encode() + b"\0" + hashlib.sha256((root / name).read_bytes()).digest())
    return digest.hexdigest()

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
            self.assertEqual(manifest["target"], "linux/amd64")
            self.assertEqual(manifest["source_revision"], "a" * 64)
            self.assertNotIn("source_hash", manifest)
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

    def test_bundle_target_follows_the_binary_architecture(self):
        for arch in ("amd64", "arm64"):
            with patch.object(bundle, "compile_binary", side_effect=AssertionError("unit test must inject binary")):
                raw = bundle.build_bundle(binary=compiled(arch))
            with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
                manifest = json.loads(archive.extractfile(bundle.BUILD).read())
            self.assertEqual(manifest["target"], "linux/" + arch)
            self.assertEqual(bundle.binary_arch(compiled(arch).content), arch)
        self.assertIn(bundle.host_arch(), bundle.MACHINES)

    def test_binary_and_source_identity_are_required(self):
        wrong = bytearray(fixture_elf())
        struct.pack_into("<H", wrong, 18, 40)  # ARM32 is not a Paper host
        for value in (bundle.CompiledBinary(bytes(wrong), "a"*64),
                      bundle.CompiledBinary(b"#!/bin/bash\n", "a"*64),
                      bundle.CompiledBinary(fixture_elf(), "unknown"),
                      # A git commit is not a content address of the Go build inputs.
                      bundle.CompiledBinary(fixture_elf(), "a"*40),
                      bundle.CompiledBinary(fixture_elf(), "A"*64)):
            with self.assertRaises(ValueError):
                bundle.build_bundle(binary=value)
        with self.assertRaises(TypeError):
            bundle.build_bundle(binary=Path("untyped"))

    def test_compile_binds_go_source_content_not_the_git_commit(self):
        sources = ["cmd/quant-paper-control/main.go", "go.mod", "go.sum",
                   "internal/control/control.go", "internal/control/policy.json"]
        def checkout(root):
            fixture_module(root)
            (root / "internal/control").mkdir(parents=True)
            (root / "internal/control/control.go").write_bytes(b"package control\n")
            (root / "internal/control/policy.json").write_bytes(b"{}\n")
        calls = []
        def output(command, **kwargs):
            calls.append(command)
            self.assertNotEqual(command[0], "git", "Host identity must not embed the git commit")
            self.assertEqual(command[:2], ["go", "list"])
            self.assertEqual(kwargs["env"]["GOOS"], "linux")
            self.assertEqual(kwargs["env"]["GOARCH"], "arm64")
            self.assertEqual(kwargs["env"]["GOWORK"], "off")
            self.assertEqual(kwargs["env"]["CGO_ENABLED"], "0")
            root = Path(kwargs["cwd"])
            return "\n".join(json.dumps(package) for package in (
                {"Dir": str(Path(sys.prefix)), "GoFiles": ["outside_module.go"]},
                {"Dir": str(root / "internal/control"), "GoFiles": ["control.go"], "EmbedFiles": ["policy.json"]},
                {"Dir": str(root / "cmd/quant-paper-control"), "GoFiles": ["main.go"], "TestGoFiles": ["main_test.go"]}))
        def run(command, **kwargs):
            calls.append(command)
            # Simulate the linker: the embedded revision is part of the binary bytes.
            ldflags = next(argument for argument in command if argument.startswith("-ldflags="))
            Path(command[command.index("-o")+1]).write_bytes(fixture_elf("arm64") + ldflags.encode())
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            left_root, right_root = Path(first), Path(second)
            checkout(left_root)
            checkout(right_root)
            docs_only_change(right_root)
            with patch.object(bundle.subprocess, "check_output", side_effect=output), patch.object(bundle.subprocess, "run", side_effect=run):
                left = bundle.compile_binary(left_root, arch="arm64")
                right = bundle.compile_binary(right_root, arch="arm64")
                build = next(command for command in calls if command[:2] == ["go", "build"])
                self.assertIn("-trimpath", build)
                self.assertIn("-buildvcs=false", build)
                self.assertIn("-ldflags=-X main.sourceRevision=" + left.source_revision, build)
                self.assertEqual(left.source_revision, expected_source_revision(left_root, sources))
                self.assertEqual(left, right)
                self.assertEqual(bundle.build_bundle(binary=left), bundle.build_bundle(binary=right))
                for name, changed in (("cmd/quant-paper-control/main.go", b"package main\n\nfunc main() {}\n"),
                                      ("internal/control/policy.json", b"{\"changed\": true}\n"),
                                      ("go.sum", b"example.com/dependency v1.0.0 h1:changed=\n")):
                    original = (right_root / name).read_bytes()
                    (right_root / name).write_bytes(changed)
                    moved = bundle.compile_binary(right_root, arch="arm64")
                    (right_root / name).write_bytes(original)
                    self.assertNotEqual(moved.source_revision, left.source_revision, name)
                    self.assertNotEqual(bundle.build_bundle(binary=moved), bundle.build_bundle(binary=left), name)
        self.assertFalse(any(command[0] == "git" for command in calls))

    @unittest.skipUnless(shutil.which("go"), "the Go toolchain is unavailable")
    def test_real_build_of_two_checkouts_differing_only_in_docs_has_one_bundle_sha(self):
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            left_root, right_root = Path(first), Path(second)
            fixture_module(left_root)
            fixture_module(right_root)
            docs_only_change(right_root)
            left = bundle.compile_binary(left_root)
            right = bundle.compile_binary(right_root)
            self.assertIn(left.source_revision.encode(), left.content)
            self.assertEqual(left, right)
            self.assertEqual(hashlib.sha256(bundle.build_bundle(binary=left)).hexdigest(),
                             hashlib.sha256(bundle.build_bundle(binary=right)).hexdigest())
            (right_root / "cmd/quant-paper-control/main.go").write_bytes(FIXTURE_MAIN.replace(b"println", b"print"))
            moved = bundle.compile_binary(right_root)
            self.assertNotEqual(moved.source_revision, left.source_revision)
            self.assertNotEqual(bundle.build_bundle(binary=moved), bundle.build_bundle(binary=left))

    def test_release_and_status_bind_the_content_address_not_the_commit(self):
        workflow = yaml.safe_load((ROOT / ".github/workflows/cloud-runtime.yml").read_text(encoding="utf-8"))
        step = next(step for step in workflow["jobs"]["build-verify-image"]["steps"]
                    if step.get("name") == "Build the verified Linux ARM64 Host control archive")
        self.assertNotIn("GITHUB_SHA", step["run"])
        self.assertIn("host-control-build.json", step["run"])
        self.assertIn('"source_revision"', step["run"])
        self.assertIn("[a-f0-9]{64}", step["run"])
        # The Go installer binds the binary's self-check to the build record and
        # the Go status reports the installed bundle's content address.
        install = (ROOT / "internal/papercontrol/install.go").read_text(encoding="utf-8")
        self.assertIn('value["source_revision"] != build.SourceRevision', install)
        status = (ROOT / "internal/papercontrol/host_status.go").read_text(encoding="utf-8")
        self.assertIn('"bundle_sha256": c.cfg.Configuration["CONTROL_BUNDLE_SHA256"]', status)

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
