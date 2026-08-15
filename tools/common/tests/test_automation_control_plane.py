"""Automation control-plane identity seam tests."""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

import yaml

from tools.common.automation_control_plane import (
    AutomationControlPlaneError,
    ControlPlaneReference,
    SOURCE_MAIN_REGISTRY,
    SOURCE_RELEASE_SNAPSHOT,
    automation_definition_hash,
    automation_transition_lineage_hash,
    configured_status_from_registry,
    load_control_plane_snapshot,
    normalized_runtime_definition_hash,
    registry_configuration_checks,
)


class AutomationControlPlaneTests(unittest.TestCase):
    def write_registry(self, path: Path, entry: dict) -> None:
        path.write_text(
            yaml.safe_dump(
                {"automations": {"paper": entry}},
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )

    def write_config(self, root: Path, automation_id: str, *, status: str = "PAUSED") -> Path:
        target = root / automation_id / "automation.toml"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            "\n".join(
                [
                    'version = 1',
                    f'id = "{automation_id}"',
                    'kind = "cron"',
                    'name = "QA"',
                    f'status = "{status}"',
                    'rrule = "FREQ=DAILY;BYHOUR=23"',
                    'model = "gpt-test"',
                    'reasoning_effort = "high"',
                    'prompt = "zero transaction"',
                    'updated_at = "2026-08-03T09:00:00+08:00"',
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        return target

    def test_source_kind_is_explicit_and_never_falls_back_to_main_registry(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config_path = self.write_config(root / "configs", "paper")
            main_registry = root / "main.yaml"
            release_registry = root / "release.yaml"
            entry = {
                "id": "paper",
                "status": "paused_no_exposure",
                "automation_definition_sha256": automation_definition_hash(
                    {
                        "id": "paper",
                        "kind": "cron",
                        "name": "QA",
                        "status": "PAUSED",
                        "rrule": "FREQ=DAILY;BYHOUR=23",
                        "model": "gpt-test",
                        "reasoning_effort": "high",
                        "prompt": "zero transaction",
                        "updated_at": "2026-08-03T09:00:00+08:00",
                    }
                ),
            }
            self.write_registry(main_registry, entry)
            self.write_registry(
                release_registry,
                {"id": "different-automation", "status": "paused"},
            )

            main = load_control_plane_snapshot(
                ControlPlaneReference(
                    automation_id="paper",
                    config_path=config_path,
                    registry_path=main_registry,
                    source_kind=SOURCE_MAIN_REGISTRY,
                )
            )
            self.assertEqual(main.source_kind, SOURCE_MAIN_REGISTRY)
            self.assertEqual(main.registry_key, "paper")

            with self.assertRaises(AutomationControlPlaneError) as raised:
                load_control_plane_snapshot(
                    ControlPlaneReference(
                        automation_id="paper",
                        config_path=config_path,
                        registry_path=release_registry,
                        source_kind=SOURCE_RELEASE_SNAPSHOT,
                        release_id="release-1",
                    )
                )
            self.assertEqual(raised.exception.kind, "registry_entry_missing")

    def test_registry_checks_require_a_hash_binding_and_report_status(self):
        checks = registry_configuration_checks(
            registry_key="paper",
            registry_entry={"id": "paper", "status": "active_candidate"},
            definition_hash="a" * 64,
            config_hash="b" * 64,
        )
        self.assertFalse(all(item["passed"] for item in checks))
        self.assertEqual(checks[-1]["rule"], "registry_sha256_binding_present")
        self.assertEqual(
            configured_status_from_registry({"status": "active_candidate"}),
            "ACTIVE",
        )
        self.assertEqual(
            configured_status_from_registry({"status": "paused_no_exposure"}),
            "PAUSED",
        )

    def test_registry_checks_reject_prompt_binding_drift(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            expected_prompt = root / "workspace" / "automation" / "prompts" / "rc24.md"
            expected_prompt.parent.mkdir(parents=True, exist_ok=True)
            expected_prompt.write_text("RC24 prompt\n", encoding="utf-8")
            expected_sha256 = hashlib.sha256(expected_prompt.read_bytes()).hexdigest()
            checks = registry_configuration_checks(
                registry_key="paper",
                registry_entry={
                    "id": "paper",
                    "status": "paused_no_exposure",
                    "prompt": "workspace/automation/prompts/rc24.md",
                    "prompt_sha256": expected_sha256,
                },
                definition_hash="a" * 64,
                config_hash="b" * 64,
                config={"prompt": "workspace/automation/prompts/rc23.md"},
                repository_root=root,
            )
            checks_by_rule = {item["rule"]: item for item in checks}
            self.assertFalse(checks_by_rule["prompt_path_matches_registry"]["passed"])
            self.assertFalse(checks_by_rule["prompt_sha256_matches_registry"]["passed"])

    def test_registry_checks_reject_inline_prompt_content_drift(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            expected_prompt = root / "workspace" / "automation" / "prompts" / "rc8.md"
            expected_prompt.parent.mkdir(parents=True, exist_ok=True)
            expected_prompt.write_text("approved prompt\n", encoding="utf-8")
            expected_sha256 = hashlib.sha256(expected_prompt.read_bytes()).hexdigest()
            checks = registry_configuration_checks(
                registry_key="paper",
                registry_entry={
                    "id": "paper",
                    "status": "paused_pending_canary",
                    "prompt": "workspace/automation/prompts/rc8.md",
                    "prompt_sha256": expected_sha256,
                    "prompt_binding_mode": "inline_content",
                },
                definition_hash="a" * 64,
                config_hash="b" * 64,
                config={"prompt": "different prompt"},
                repository_root=root,
            )
            checks_by_rule = {item["rule"]: item for item in checks}
            self.assertFalse(
                checks_by_rule["prompt_content_matches_registry_source"]["passed"]
            )
            self.assertFalse(checks_by_rule["prompt_sha256_matches_registry"]["passed"])

    def test_hash_variants_keep_runtime_transition_semantics_distinct(self):
        value = {
            "id": "paper",
            "desired_status": "PAUSED",
            "status": "ACTIVE",
            "updated_at": "2026-08-03T09:00:00+08:00",
            "created_at": "2026-08-01T09:00:00+08:00",
            "prompt": "zero transaction",
        }
        changed = dict(value)
        changed["status"] = "PAUSED"
        changed["updated_at"] = "2026-08-03T09:01:00+08:00"
        self.assertEqual(automation_definition_hash(value), automation_definition_hash(changed))
        self.assertEqual(automation_transition_lineage_hash(value), automation_transition_lineage_hash(changed))
        self.assertEqual(
            normalized_runtime_definition_hash(value),
            normalized_runtime_definition_hash(changed),
        )

    def test_release_reference_requires_a_release_identity(self):
        with self.assertRaises(AutomationControlPlaneError) as raised:
            ControlPlaneReference(
                automation_id="paper",
                config_path=Path("config.toml"),
                registry_path=Path("registry.yaml"),
                source_kind=SOURCE_RELEASE_SNAPSHOT,
            )
        self.assertEqual(raised.exception.kind, "release_identity_missing")


if __name__ == "__main__":
    unittest.main()
