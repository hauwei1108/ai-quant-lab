"""The thin Host bootstrap rejects executable mistakes before any install."""
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

from tests.cloud.test_host_control_bundle import ROOT, fixture_elf
from tests.cloud.test_host_control_bundle import CloudFormationLoader
import yaml

BASH = shutil.which("bash") if os.name != "nt" else r"C:\Program Files\Git\bin\bash.exe"

class GoHostInstallTests(unittest.TestCase):
    def test_bootstrap_only_delegates_policy_to_go(self):
        source = (ROOT / "deploy/host/install-control").read_text(encoding="utf-8")
        self.assertIn('"$binary" self-check', source)
        self.assertIn('exec "$binary" install-host-control', source)
        self.assertNotIn("systemctl", source)
        self.assertNotIn("portfolio_recovery.py", source)
        self.assertNotRegex(source, r"(?m)^\s*(?:source|\.)\s")

    def test_paired_upgrade_has_bounded_formal_request_and_long_enough_wait(self):
        template = yaml.load((ROOT / "deploy/aws/template.yaml").read_text(encoding="utf-8"), Loader=CloudFormationLoader)
        parameters = template["Parameters"]
        for name in ("PairedPaperUpgradeRequestKey", "PairedPaperUpgradeRequestSHA256"):
            self.assertEqual(parameters[name]["Default"], "")
        association = template["Resources"]["HostControlAssociation"]
        self.assertIn("ShioajiValidationAssociation", association["DependsOn"])
        self.assertIn("RuntimeLayoutAssociation", association["DependsOn"])
        properties = association["Properties"]
        self.assertEqual(properties["WaitForSuccessTimeoutSeconds"], 3600)
        self.assertEqual(properties["Parameters"]["executionTimeout"], ["3600"])
        command = properties["Parameters"]["commands"][0]
        self.assertIn("${PairedPaperUpgradeRequestSHA256}", command)
        self.assertIn('"$request" | sha256sum --check --status', command)
        self.assertIn('bash "$work/install-control" "$config" "$request"', command)
        bootstrap = (ROOT / "deploy/host/install-control").read_text(encoding="utf-8")
        self.assertIn('upgrade-paper --bundle-root "$bundle_root" --config-source "$1" --request-file "$2"', bootstrap)

    def test_host_paper_routes_have_one_go_owner(self):
        # The bash host script is gone; the Go control plane is the only route.
        self.assertFalse((ROOT / "deploy/host/aiql-host").exists())
        bundle = (ROOT / "scripts/build-host-control.py").read_text(encoding="utf-8")
        self.assertNotIn('"aiql-host"', bundle)
        install = (ROOT / "internal/papercontrol/install.go").read_text(encoding="utf-8")
        self.assertIn('"/usr/local/bin/aiql-host", "/usr/local/bin/aiql-paper-tools"', install)
        bootstrap = (ROOT / "internal/papercontrol/bootstrap.go").read_text(encoding="utf-8")
        self.assertIn("{cfg.StateDir, 0o710, 0, brokerGID}", bootstrap)

    @unittest.skipUnless(BASH and Path(BASH).exists(), "Bash required")
    def test_bootstrap_syntax_and_wrong_arch_are_checked_without_host_effects(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            script = root / "install-control"
            script.write_bytes((ROOT / "deploy/host/install-control").read_bytes().replace(b"\r\n", b"\n"))
            checked = subprocess.run([BASH, "-n", str(script)], capture_output=True, timeout=5)
            self.assertEqual(checked.returncode, 0, checked.stderr)
            raw = bytearray(fixture_elf())
            struct.pack_into("<H", raw, 18, 40)  # ARM32: no Paper host runs it
            (root / "aiql-agent-paper").write_bytes(raw)
            (root / "host-control.conf").write_text("fixture\n", encoding="utf-8")
            rejected = subprocess.run([BASH, str(script), str(root / "host-control.conf")], capture_output=True, timeout=10)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertNotIn(b"host_control_installed", rejected.stdout)
            self.assertEqual((root / "aiql-agent-paper").read_bytes(), bytes(raw))

if __name__ == "__main__":
    unittest.main()
