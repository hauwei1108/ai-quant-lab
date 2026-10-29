"""The current Paper Release is recorded once, as a pointer, in Git.

workspace/releases/paper-current.yaml names the Release the local Paper host
runs: release id, the Runtime image ID (a local build's content hash), its
platform, Host bundle SHA, source SHA and install time. The Agent updates it
after every successful local release or migrate; the host-side runtime-control
directory is a working copy and stays out of Git. The pointer grants nothing
and proves nothing about the live state, which the host's status command
reads. Reasons: workspace/decisions/2026-10-21-architecture-review-remediation.md
(choice 7) and workspace/decisions/2026-10-22-aws-decommission-and-local-paper.md
(approved scope, choices 4 and 10).
"""

from __future__ import annotations

import pathlib
import re
import unittest

import yaml


ROOT = pathlib.Path(__file__).resolve().parents[2]
RELEASES = ROOT / "workspace" / "releases"
POINTER = RELEASES / "paper-current.yaml"
FIELDS = ("release_id", "source_sha", "host_bundle_sha256", "installed_at")


class ReleasePointerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.pointer = yaml.safe_load(POINTER.read_text(encoding="utf-8"))

    def test_pointer_is_the_only_release_file_in_git(self) -> None:
        self.assertEqual([path.name for path in sorted(RELEASES.iterdir())], ["paper-current.yaml"])

    def test_pointer_names_an_exact_local_release_or_none(self) -> None:
        self.assertEqual(self.pointer["paper_current_schema_version"], 2)
        self.assertEqual(set(self.pointer), {"paper_current_schema_version", "installed", "runtime_image", "verification", *FIELDS})
        self.assertEqual(set(self.pointer["runtime_image"]), {"image_id", "platform"})
        self.assertIn(self.pointer["installed"], (True, False))
        if not self.pointer["installed"]:
            for field in FIELDS:
                self.assertIsNone(self.pointer[field], field)
            self.assertEqual(self.pointer["runtime_image"], {"image_id": None, "platform": None})
            return
        self.assertRegex(self.pointer["release_id"], r"^paper-[a-z0-9-]+-\d{8}-(?:[a-z0-9]+-)*[0-9a-f]{8}$")
        self.assertRegex(self.pointer["source_sha"], r"^[0-9a-f]{8,40}$")
        self.assertTrue(self.pointer["release_id"].endswith(self.pointer["source_sha"][:8]))
        # The image identity is the Docker image ID of the local build, never a registry reference.
        self.assertRegex(self.pointer["runtime_image"]["image_id"], r"^sha256:[0-9a-f]{64}$")
        self.assertIn(self.pointer["runtime_image"]["platform"], ("linux/amd64", "linux/arm64"))
        self.assertRegex(self.pointer["host_bundle_sha256"], r"^[0-9a-f]{64}$")
        self.assertRegex(str(self.pointer["installed_at"]), r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+08:00$")

    def test_pointer_grants_nothing(self) -> None:
        self.assertEqual(self.pointer["verification"], "owner_status_required")
        text = POINTER.read_text(encoding="utf-8")
        for forbidden in ("live_trading_approved", "approved: true", "authorized", "amazonaws.com"):
            self.assertNotIn(forbidden, text)

    def test_runtime_control_working_copy_stays_out_of_git(self) -> None:
        self.assertIn("workspace/automation/runtime-control/\n", (ROOT / ".gitignore").read_text(encoding="utf-8"))

    def test_release_procedures_update_the_pointer(self) -> None:
        for skill in ("deploy", "paper-ops"):
            text = (ROOT / ".claude" / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("workspace/releases/paper-current.yaml", text, skill)


if __name__ == "__main__":
    unittest.main()
