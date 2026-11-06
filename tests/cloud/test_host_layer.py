"""The local Paper host layer, as `scripts/check-paper.py` checks it.

Since the AWS deployment was retired on 2026-10-22
(workspace/decisions/2026-10-22-aws-decommission-and-local-paper.md) the
Paper host builds its Runtime image on the machine, names it by image ID and
installs a Host control bundle built for linux/amd64 or linux/arm64. These
checks prove that no build, install or control path names a container
registry, that the control plane accepts only the local image ID, and that the
bundle builds for both architectures.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
# The research transfer (workspace/decisions/2026-10-30-research-host.md) talks to
# the project bucket's regional S3 endpoint only; every other AWS endpoint stays out.
# `sts.amazonaws.com` is the GitHub OIDC token audience in an IAM trust policy
# (deploy/aws-access/github-host-command-role.yaml), not an endpoint any host calls.
REGISTRY = re.compile(r"dkr\.ecr\.|(?<!\.s3\.ap-east-2\.)(?<!\bsts\.)amazonaws\.com|docker push|buildx build[^\n]*--push")
MACHINES = {"amd64": 62, "arm64": 183}


def host_layer_sources() -> list[Path]:
    """Every non-test file that builds, installs, deploys or controls Paper."""
    roots = [ROOT / "deploy", ROOT / "internal", ROOT / "cmd"]
    files = [path for root in roots for path in root.rglob("*") if path.is_file()]
    files += [ROOT / "scripts/build-runtime-image.sh", ROOT / "scripts/build-host-control.py"]
    return sorted(path for path in files if not path.name.endswith("_test.go") and "testdata" not in path.parts)


class HostLayerTests(unittest.TestCase):
    def test_no_build_install_or_control_path_names_a_registry(self) -> None:
        offenders = [str(path.relative_to(ROOT)) for path in host_layer_sources()
                     if REGISTRY.search(path.read_text(encoding="utf-8", errors="replace"))]
        self.assertEqual(offenders, [])
        script = (ROOT / "scripts/build-runtime-image.sh").read_text(encoding="utf-8")
        self.assertIn("docker buildx build --load", script)
        self.assertIn("--target runtime", script)

    def test_every_container_the_host_creates_uses_only_a_local_image(self) -> None:
        # A locally built image has no registry to fall back on; a pull would
        # either fail or fetch a different image under the same name.
        missing = []
        go_call = re.compile(r'(?:\{|"docker", )"(?:create|run)", "--')
        for path in sorted((ROOT / "internal/papercontrol").glob("*.go")):
            if path.name.endswith("_test.go"):
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if go_call.search(line) and '"--pull", "never"' not in line:
                    missing.append(f"{path.relative_to(ROOT)}:{number}")
        shell_call = re.compile(r"\bdocker (?:create|run)\b")
        for path in sorted((ROOT / "deploy/host").iterdir()):
            if not path.is_file() or path.suffix in (".service", ".timer", ".py"):
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if shell_call.search(line) and not line.lstrip().startswith("#") and "--pull never" not in line:
                    missing.append(f"{path.relative_to(ROOT)}:{number}")
        self.assertEqual(missing, [])

    def test_the_control_plane_accepts_only_the_local_image_id(self) -> None:
        helpers = (ROOT / "internal/papercontrol/recovery_helpers.go").read_text(encoding="utf-8")
        self.assertIn("var recoveryImage = regexp.MustCompile(`^sha256:[a-f0-9]{64}$`)", helpers)
        pattern = re.compile(r"^sha256:[a-f0-9]{64}$")
        self.assertTrue(pattern.fullmatch("sha256:" + "a" * 64))
        for value in ("681311246911.dkr.ecr.ap-east-2.amazonaws.com/ai-quant-lab-runtime@sha256:" + "a" * 64,
                      "aiql-runtime@sha256:" + "a" * 64, "sha256:" + "A" * 64, "sha256:" + "a" * 63, "aiql-runtime:local"):
            self.assertIsNone(pattern.fullmatch(value), value)

    @unittest.skipUnless(shutil.which("go"), "the Go toolchain builds the Host control bundle")
    def test_the_host_control_bundle_builds_for_both_architectures(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            for arch, machine in MACHINES.items():
                with self.subTest(arch=arch):
                    output = Path(directory) / f"host-control-{arch}.tar.gz"
                    result = subprocess.run(
                        [sys.executable, "-B", str(ROOT / "scripts/build-host-control.py"), "--arch", arch, "--output", str(output)],
                        cwd=ROOT, capture_output=True, text=True, timeout=300, check=False)
                    self.assertEqual(result.returncode, 0, result.stderr[-2000:])
                    summary = json.loads(result.stdout.strip().splitlines()[-1])
                    self.assertEqual(summary["target"], "linux/" + arch)
                    with tarfile.open(output) as bundle:
                        member = bundle.extractfile("aiql-agent-paper")
                        self.assertIsNotNone(member)
                        binary = member.read()
                    self.assertEqual(binary[:4], b"\x7fELF")
                    self.assertEqual(int.from_bytes(binary[18:20], "little"), machine)


if __name__ == "__main__":
    unittest.main()
