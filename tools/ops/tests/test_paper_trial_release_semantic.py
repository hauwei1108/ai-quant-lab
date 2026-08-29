from __future__ import annotations

import importlib.util
import shutil
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path

import yaml


REPOSITORY_ROOT = Path(__file__).resolve().parents[3]


def load_ops():
    spec = importlib.util.spec_from_file_location(
        "paper_trial_release_ops", REPOSITORY_ROOT / "tools" / "ops" / "bin" / "ops.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


OPS = load_ops()


class QualifiedTrialReleaseSemanticTests(unittest.TestCase):
    paths = (
        "workspace/decisions/2026-08-29-qualified-single-day-paper-queue.md",
        "rules/experimental-paper-entry.md",
        "workspace/governance/operating-scope/qualified-single-day-paper-trial-1.0.0.yaml",
        "workspace/automation/contracts/qualified-single-day-paper-trial-queue-1.0.0.yaml",
        "workspace/automation/definitions/qualified-single-day-paper-trial-1.0.0.yaml",
        "workspace/automation/definitions/qualified-single-day-paper-trial-day-plan-1.0.0.yaml",
        "rules/paper-trial-risk-policy-tmf-1.0.0.yaml",
        "workspace/automation/prompts/agent-paper-trial-premarket-1.0.0.md",
        "workspace/automation/prompts/agent-paper-trial-intraday-1.0.0.md",
        "tools/ops/lib/paper_trial_queue.py",
        "tools/ops/bin/ops.py",
        "internal/agentpaper/context.go",
        "internal/agentpaper/decision.go",
        "internal/paperday/plan.go",
        "internal/agentpaperexecution/agent_executor.go",
        "internal/agentpaperexecution/agent_runner.go",
        "deploy/host/aiql-agent-paper",
        "cmd/quant-cloud-runtime/main.go",
        "tools/REGISTRY.yaml",
    )

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.original_root = OPS.ROOT
        self.original_default_db = OPS.DEFAULT_DB
        self.original_migrations = OPS.MIGRATIONS_ROOT
        OPS.ROOT = self.root
        OPS.DEFAULT_DB = self.root / "runtime.sqlite3"
        OPS.MIGRATIONS_ROOT = self.root / "migrations"
        OPS.MIGRATIONS_ROOT.mkdir()
        for migration in (REPOSITORY_ROOT / "tools" / "ops" / "migrations").glob("*.sql"):
            shutil.copy2(migration, OPS.MIGRATIONS_ROOT / migration.name)
        for relative in self.paths:
            source = REPOSITORY_ROOT / relative
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        OPS.command_db_init(Namespace(db=str(OPS.DEFAULT_DB)))

    def tearDown(self):
        OPS.ROOT = self.original_root
        OPS.DEFAULT_DB = self.original_default_db
        OPS.MIGRATIONS_ROOT = self.original_migrations
        self.temporary.cleanup()

    def test_release_requires_the_full_disabled_trial_binding_set(self):
        names = (
            "decision", "entry_rule", "operating_scope", "queue_contract",
            "trial_definition", "trial_day_plan", "trial_risk_policy",
            "premarket_prompt", "intraday_prompt", "queue_runtime", "queue_cli",
            "runtime_context", "runtime_decision", "runtime_day_plan", "runtime_execution",
            "runtime_safety", "runtime_host", "runtime_entrypoint", "tool_registry",
        )
        manifest = {
            "operational_release_manifest_schema_version": 2,
            "release_id": "qualified-trial-release-test",
            "version": "1.0.0-rc1",
            "semantic_cross_binding_validation": {"schema_version": 1, "required": True},
            "control_plane": {"kind": "qualified_single_day_paper_trial"},
            "runtime": {
                "simulation": True,
                "live_effect": "none",
                "exact_image_digest": "example.invalid/aiql@sha256:" + "a" * 64,
            },
            "bindings": [
                {"name": name, "path": path, "sha256": OPS.digest(self.root / path)}
                for name, path in zip(names, self.paths, strict=True)
            ],
        }
        manifest_path = self.root / "workspace" / "releases" / "qualified-trial-release-test.yaml"
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")

        OPS.command_release_create(Namespace(db=str(OPS.DEFAULT_DB), manifest=str(manifest_path.relative_to(self.root))))
        verified = OPS.command_release_verify(Namespace(db=str(OPS.DEFAULT_DB), release_id="qualified-trial-release-test"))

        self.assertEqual(verified["state"], "draft")
        self.assertEqual(verified["semantic_cross_bindings"]["control_plane"], "qualified_single_day_paper_trial")

    def test_checked_in_trial_release_manifest_verifies_against_its_exact_bindings(self):
        relative = "workspace/releases/qualified-single-day-paper-trial-1.0.0-rc1.yaml"
        source = REPOSITORY_ROOT / relative
        target = self.root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)

        OPS.command_release_create(Namespace(db=str(OPS.DEFAULT_DB), manifest=relative))
        verified = OPS.command_release_verify(
            Namespace(db=str(OPS.DEFAULT_DB), release_id="qualified-single-day-paper-trial-1.0.0-rc1")
        )

        self.assertEqual(verified["state"], "draft")
        self.assertTrue(verified["passed"])
