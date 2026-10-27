from __future__ import annotations

import copy
import importlib.util
import json
import shutil
import sqlite3
import tempfile
import threading
import unittest
from argparse import Namespace
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import yaml


REPOSITORY_ROOT = Path(__file__).resolve().parents[3]


def load_ops_module():
    spec = importlib.util.spec_from_file_location(
        "ai_quant_lab_ops", REPOSITORY_ROOT / "tools" / "ops" / "bin" / "ops.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


OPS = load_ops_module()


class OpsCliTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.db = self.root / "runtime.sqlite3"
        self.migrations = self.root / "migrations"
        self.migrations.mkdir()
        shutil.copy2(
            REPOSITORY_ROOT / "tools" / "ops" / "migrations" / "001_initial.sql",
            self.migrations / "001_initial.sql",
        )
        self.originals = {
            "ROOT": OPS.ROOT,
            "DEFAULT_DB": OPS.DEFAULT_DB,
            "MIGRATIONS_ROOT": OPS.MIGRATIONS_ROOT,
            "DEFAULT_EVIDENCE_ROOT": OPS.DEFAULT_EVIDENCE_ROOT,
            "AUTOMATION_ROOT": OPS.AUTOMATION_ROOT,
            "OPERATIONAL_QA_PLAN_ROOT": OPS.OPERATIONAL_QA_PLAN_ROOT,
            "OPERATIONAL_QA_DECISION_ROOT": OPS.OPERATIONAL_QA_DECISION_ROOT,
            "AUTOMATION_CONTRACT_ROOT": OPS.AUTOMATION_CONTRACT_ROOT,
        }
        OPS.ROOT = self.root
        OPS.DEFAULT_DB = self.db
        OPS.MIGRATIONS_ROOT = self.migrations
        OPS.DEFAULT_EVIDENCE_ROOT = self.root / "evidence"
        OPS.AUTOMATION_ROOT = self.root / "automations"
        OPS.OPERATIONAL_QA_PLAN_ROOT = self.root / "workspace" / "qa" / "test-plans"
        OPS.OPERATIONAL_QA_DECISION_ROOT = (
            self.root / "workspace" / "qa" / "decisions"
        )
        OPS.AUTOMATION_CONTRACT_ROOT = (
            self.root / "workspace" / "automation" / "contracts"
        )
        self.runtime_tool_binding_files = {
            name: self.root / relative_path
            for name, relative_path in OPS.RUNTIME_TOOL_BINDING_PATHS.items()
        }
        for name, target in self.runtime_tool_binding_files.items():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(
                REPOSITORY_ROOT / OPS.RUNTIME_TOOL_BINDING_PATHS[name],
                target,
            )
        self.report_inspector = self.runtime_tool_binding_files["tool.report"]
        calendar_target = self.root / "rules" / "calendars" / "taifex-2026.json"
        calendar_target.parent.mkdir(parents=True)
        shutil.copy2(
            REPOSITORY_ROOT / "rules" / "calendars" / "taifex-2026.json",
            calendar_target,
        )
        for migration in (
            REPOSITORY_ROOT / "tools" / "ops" / "migrations"
        ).glob("*.sql"):
            shutil.copy2(migration, self.migrations / migration.name)
        OPS.command_db_init(Namespace(db=str(self.db)))
        self.binding = self.root / "binding.yaml"
        self.binding.write_text("value: 1\n", encoding="utf-8")
        self.contract = self.root / "contract.yaml"
        self.contract.write_text(
            yaml.safe_dump(
                {
                    "automation_validation_contract_schema_version": 2,
                    "version": "test",
                    "runtime_release": {"release_id": "test-release"},
                    "schedules": [
                        self.schedule_definition("day", "day", "08:15", 0),
                        self.schedule_definition("night", "night", "15:00", 0),
                        self.schedule_definition("cross", "night", "05:00", 1),
                    ],
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        self.qa_prompt = self.root / "automation-prompt.md"
        self.qa_prompt.write_text(
            "執行 test-release 正式Automation零交易Runtime Smoke。\n",
            encoding="utf-8",
        )
        self.qa_binding_files = {
            "contract": self.contract,
            "automation_definition": self.root / "automation-definition.yaml",
            "context": self.root / "context.yaml",
            "model_policy": self.root / "model-policy.yaml",
            "cost_policy": self.root / "cost-policy.yaml",
        }
        for name, path in self.qa_binding_files.items():
            if name not in {"contract", "automation_definition"}:
                path.write_text(f"id: {name}\n", encoding="utf-8")
        self.qa_binding_files["automation_definition"].write_text(
            yaml.safe_dump(
                {
                    "automation_definition_record_schema_version": 1,
                    "record_id": "test-release-qa-runtime-definition",
                    "release_id": "test-release",
                    "contract": {
                        "path": self.contract.name,
                        "sha256": OPS.digest(self.contract),
                    },
                    "prompt": {
                        "path": self.qa_prompt.name,
                        "sha256": OPS.digest(self.qa_prompt),
                    },
                    "automation": {
                        "id": "qa-automation",
                        "name": "QA Runtime",
                        "kind": "cron",
                        "desired_status": "PAUSED",
                        "rrule": "FREQ=DAILY;BYHOUR=23;BYMINUTE=55",
                        "timezone": "Asia/Taipei",
                        "model": "gpt-test",
                        "reasoning_effort": "xhigh",
                        "notification_policy": "failed_runs_only",
                        "execution_environment": "local",
                        "target_type": "project",
                        "project_id": "project-test-001",
                        "host_id": "test-host",
                        "cwd": str(self.root.resolve()),
                        "handler": "ops qa runtime-smoke",
                        "sandbox": "danger-full-access",
                        "windows_sandbox": "elevated",
                        "approval_policy": "never",
                        "prompt_binding": {
                            "release_id": "test-release",
                            "contract_sha256": OPS.digest(self.contract),
                            "prompt_sha256": OPS.digest(self.qa_prompt),
                        },
                    },
                    "formal_control_plane": {
                        "runtime_verified": False,
                        "identity_receipt_required_fields": [
                            "automation_id",
                            "project_id",
                            "host_id",
                            "host_installation_fingerprint_sha256",
                            "cwd",
                            "handler",
                            "handler_sha256",
                            "model",
                            "reasoning_effort",
                            "sandbox",
                            "windows_sandbox",
                            "approval_policy",
                            "run_or_task_id",
                            "prompt_sha256",
                            "release_id",
                            "scenario_id",
                            "qa_plan",
                            "provider_actual",
                            "official_thread_timestamps",
                            "source_evidence",
                        ]
                    },
                    "authority": {
                        "operational_qa_independent_only": True,
                        **{
                            field: False
                            for field in OPS.ZERO_TRANSACTION_AUTHORITY_FIELDS
                        },
                        "live_effect": "none",
                    },
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        self.manifest = self.write_semantic_release_manifest("test-release")
        semantic_root = self.root / "semantic" / "test-release"
        self.contract = semantic_root / "contract.yaml"
        self.qa_prompt = semantic_root / "prompt.md"
        self.qa_binding_files["contract"] = self.contract
        self.qa_binding_files["automation_definition"] = (
            semantic_root / "definition.yaml"
        )
        OPS.command_release_create(Namespace(db=str(self.db), manifest=str(self.manifest)))
        self.qa_config_observation = (
            self.root
            / "workspace"
            / "automation"
            / "control-plane"
            / "qa-config-observation.json"
        )
        self.qa_config_observation.parent.mkdir(parents=True, exist_ok=True)
        self.qa_config_observation.write_text(
            json.dumps(
                {
                    "automation_control_plane_observation_schema_version": 1,
                    "observed_at": "2026-07-28T23:55:00+08:00",
                    "automation_id": "qa-automation",
                    "automation_definition": {
                        "path": OPS.relative_repo_path(
                            self.qa_binding_files["automation_definition"]
                        ),
                        "sha256": OPS.digest(
                            self.qa_binding_files["automation_definition"]
                        ),
                    },
                    "configuration_verified": True,
                    "runtime_verified": False,
                    "configuration": {
                        "status": "PAUSED",
                        "sha256": "a" * 64,
                        "definition_sha256": "b" * 64,
                        "transition_lineage_sha256": "c" * 64,
                        "transition_lineage_dynamic_fields": [
                            "status",
                            "updated_at",
                        ],
                    },
                    "checks": [
                        {
                            "rule": "definition_sha256_matches_registry",
                            "passed": True,
                            "actual": "b" * 64,
                            "limit": "b" * 64,
                        }
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        self.qa_binding_files["automation_config_observation"] = (
            self.qa_config_observation
        )
        self.qa_plan_source = self.root / "qa-plan.yaml"
        qa_layers = [
            "requirements_and_contract",
            "cli_and_database",
            "offline_replay",
            "formal_automation_runtime_smoke",
            "failure_injection_and_alerting",
            "accelerated_e2e",
            "real_market_canary",
        ]
        self.qa_plan_source.write_text(
            yaml.safe_dump(
                {
                    "operational_qa_test_plan_schema_version": 1,
                    "qa_plan_id": "test-release-plan",
                    "created_at": "2026-07-29T00:00:00+08:00",
                    "owner": "Operational QA Agent",
                    "status": "frozen",
                    "independence": {
                        "release_builder": "builder-agent",
                        "qa_owner": "qa-agent",
                        "same_actor": False,
                        "verified": True,
                    },
                    "release": {
                        "release_id": "test-release",
                        "manifest": {
                            "path": OPS.relative_repo_path(self.manifest),
                            "sha256": OPS.digest(self.manifest),
                        },
                    },
                    "scope": {
                        "path": self.binding.name,
                        "sha256": OPS.digest(self.binding),
                    },
                    "required_sessions": ["day", "night", "cross_midnight"],
                    "bindings": {
                        name: {
                            "path": OPS.relative_repo_path(path),
                            "sha256": OPS.digest(path),
                        }
                        for name, path in self.qa_binding_files.items()
                    },
                    "layers": {layer: "planned" for layer in qa_layers},
                    "execution_constraints": {
                        "automation_id": "qa-automation",
                        "formal_runtime_trigger_window": {
                            "mode": "bounded_single_schedule_trigger",
                            "status_before_activation": "PAUSED",
                            "trigger_status": "ACTIVE",
                            "allowed_status_at_runtime_inspector": ["ACTIVE", "PAUSED"],
                            "maximum_active_window_seconds": 300,
                            "exactly_one_automation_thread_required": True,
                            "exact_config_binding_mode": "runtime_transition_lineage",
                            "allowed_dynamic_config_fields": ["status", "updated_at"],
                            "normalized_definition_sha256_must_remain_equal": True,
                            "required_status_after_runtime": "PAUSED",
                            "post_runtime_paused_observation_required": True,
                            "repeated_activation": "forbidden",
                        },
                        "formal_runtime_identity_receipt_required": [
                            "automation_id",
                            "project_id",
                            "host_id",
                            "host_installation_fingerprint_sha256",
                            "cwd",
                            "handler",
                            "handler_sha256",
                            "model",
                            "reasoning_effort",
                            "sandbox",
                            "windows_sandbox",
                            "approval_policy",
                            "run_or_task_id",
                            "prompt_sha256",
                            "release_id",
                            "scenario_id",
                            "qa_plan",
                            "provider_actual",
                            "official_thread_timestamps",
                            "source_evidence",
                            "configured_status",
                            "zero_transaction_authority",
                            "runtime_transition_lineage",
                            "pre_trigger_paused_observation",
                            "single_trigger_observation",
                        ],
                    },
                    "scenarios": [
                        {
                            "scenario_id": (
                                OPS.FORMAL_RUNTIME_SCENARIO_ID
                                if layer == "formal_automation_runtime_smoke"
                                else f"scenario-{layer}"
                            ),
                            "layer": layer,
                            "required": True,
                            "execution_environment": "formal-automation",
                            "sessions": ["day", "night", "cross_midnight"],
                            "preconditions": [],
                            "stimulus": "test",
                            "expected_result": "passed",
                            "prohibited_effects": [
                                "investment_decision",
                                "market",
                                "portfolio",
                                "risk",
                                "broker",
                                "simulation",
                                "live",
                            ],
                            "status": "planned",
                        }
                        for layer in qa_layers
                    ],
                    "authority": {
                        "capital_changed": False,
                        "risk_limits_changed": False,
                        "broker_authority_changed": False,
                        "paper_scope_expanded": False,
                        "live_authority_changed": False,
                    },
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        plan_hash = OPS.digest(self.qa_plan_source)
        plan_id = f"operational-qa-plan-{plan_hash[:20]}"
        self.qa_plan_artifact = OPS.OPERATIONAL_QA_PLAN_ROOT / f"{plan_id}.json"
        self.qa_plan_artifact.parent.mkdir(parents=True)
        qa_plan = yaml.safe_load(self.qa_plan_source.read_text(encoding="utf-8"))
        plan_artifact = {
            "operational_qa_plan_artifact_schema_version": 1,
            "qa_plan_artifact_id": plan_id,
            "qa_plan_id": "test-release-plan",
            "created_at": "2026-07-29T00:00:00+08:00",
            "frozen_at": "2026-07-29T00:05:00+08:00",
            "status": "frozen",
            "release_id": "test-release",
            "release_manifest": {
                "path": OPS.relative_repo_path(self.manifest),
                "sha256": OPS.digest(self.manifest),
            },
            "release_builder": "builder-agent",
            "qa_owner": "qa-agent",
            "required_sessions": ["day", "night", "cross_midnight"],
            "bindings": {
                name: {
                    "path": OPS.relative_repo_path(path),
                    "sha256": OPS.digest(path),
                }
                for name, path in self.qa_binding_files.items()
            },
            "source_plan": {
                "path": self.qa_plan_source.name,
                "sha256": plan_hash,
            },
            "plan_snapshot": qa_plan,
            "investment_decision": False,
            "risk_approval": False,
            "execution_authorization": False,
            "paper_expansion_permitted": False,
            "live_effect": "none",
            "capital_effect": "none",
        }
        self.qa_plan_artifact.write_text(
            json.dumps(plan_artifact, ensure_ascii=False, indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
        OPS.command_release_freeze(
            Namespace(
                db=str(self.db),
                release_id="test-release",
                qa_plan=str(self.qa_plan_artifact),
            )
        )

    def tearDown(self):
        for key, value in self.originals.items():
            setattr(OPS, key, value)
        self.temporary.cleanup()

    def test_immutable_json_and_yaml_publish_are_idempotent_and_conflict(self):
        cases = (
            ("json", OPS.write_json_immutable),
            ("yaml", OPS.write_yaml_immutable),
        )
        for suffix, writer in cases:
            with self.subTest(suffix=suffix):
                target = self.root / "immutable" / f"artifact.{suffix}"
                first = writer(target, {"value": 1})
                snapshot = target.read_bytes()
                second = writer(target, {"value": 1})
                self.assertFalse(first[2])
                self.assertTrue(second[2])
                self.assertEqual(first[1], second[1])
                with self.assertRaises(OPS.CliError) as raised:
                    writer(target, {"value": 2})
                self.assertEqual(
                    raised.exception.error_code,
                    "immutable_artifact_conflict",
                )
                self.assertEqual(target.read_bytes(), snapshot)

    def test_immutable_publish_races_never_overwrite_the_winner(self):
        def race(target, payloads, writer):
            barrier = threading.Barrier(len(payloads))
            results = []
            errors = []
            result_lock = threading.Lock()

            def publish(payload):
                try:
                    barrier.wait()
                    result = writer(target, payload)
                    with result_lock:
                        results.append((payload, result))
                except Exception as exc:  # noqa: BLE001 - thread outcome is asserted below
                    with result_lock:
                        errors.append((payload, exc))

            threads = [
                threading.Thread(target=publish, args=(payload,))
                for payload in payloads
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            return results, errors

        same_target = self.root / "immutable-race" / "same.json"
        same_payloads = [{"writer": "same"} for _ in range(12)]
        same_results, same_errors = race(
            same_target,
            same_payloads,
            OPS.write_json_immutable,
        )
        self.assertEqual(same_errors, [])
        self.assertEqual(sum(not result[2] for _, result in same_results), 1)
        self.assertEqual(sum(result[2] for _, result in same_results), 11)

        different_target = self.root / "immutable-race" / "different.yaml"
        different_payloads = [
            {"writer": "alpha" if index % 2 == 0 else "beta"}
            for index in range(12)
        ]
        different_results, different_errors = race(
            different_target,
            different_payloads,
            OPS.write_yaml_immutable,
        )
        winner = yaml.safe_load(different_target.read_text(encoding="utf-8"))
        self.assertEqual(sum(not result[2] for _, result in different_results), 1)
        self.assertTrue(all(payload == winner for payload, _ in different_results))
        self.assertTrue(different_errors)
        self.assertTrue(
            all(
                isinstance(error, OPS.CliError)
                and error.error_code == "immutable_artifact_conflict"
                and payload != winner
                for payload, error in different_errors
            )
        )
        snapshot = different_target.read_bytes()
        loser = {"writer": "beta" if winner["writer"] == "alpha" else "alpha"}
        with self.assertRaises(OPS.CliError):
            OPS.write_yaml_immutable(different_target, loser)
        self.assertEqual(different_target.read_bytes(), snapshot)

    def test_immutable_publish_failure_leaves_no_artifact_or_temp(self):
        cases = (
            ("json", OPS.write_json_immutable),
            ("yaml", OPS.write_yaml_immutable),
        )
        for suffix, writer in cases:
            with self.subTest(suffix=suffix):
                target = self.root / "immutable-failure" / f"artifact.{suffix}"
                with patch.object(
                    OPS.os,
                    "link",
                    side_effect=OSError("injected publish failure"),
                ):
                    with self.assertRaises(OPS.CliError) as raised:
                        writer(target, {"value": 1})
                self.assertEqual(
                    raised.exception.error_code,
                    "immutable_artifact_publish_failed",
                )
                self.assertFalse(target.exists())
                self.assertEqual(
                    list(target.parent.glob(f".{target.name}.*.tmp")),
                    [],
                )

    def test_release_freeze_persists_authoritative_timeline_order(self):
        plan_bound_at, release_frozen_at = self.authoritative_release_times()
        plan = json.loads(self.qa_plan_artifact.read_text(encoding="utf-8"))
        self.assertLessEqual(
            OPS.parse_time(plan["frozen_at"]),
            OPS.parse_time(plan_bound_at),
        )
        self.assertEqual(plan_bound_at, release_frozen_at)

    @staticmethod
    def schedule_definition(schedule_id, session, scheduled_time, offset):
        return {
            "schedule_id": schedule_id,
            "session": session,
            "scheduled_time": scheduled_time,
            "cycle_day_offset": offset,
            "start_deadline_seconds": 60,
            "terminal_deadline_seconds": 600,
            "readiness_success_outcomes": ["completed"],
            "readiness_transaction_states": {"completed": ["safe_cash"]},
            "new_risk_prerequisites": [],
        }

    def rewrite_qa_plan_artifact_from_source(self):
        source = yaml.safe_load(self.qa_plan_source.read_text(encoding="utf-8"))
        source_hash = OPS.digest(self.qa_plan_source)
        artifact_id = f"operational-qa-plan-{source_hash[:20]}"
        artifact = json.loads(
            self.qa_plan_artifact.read_text(encoding="utf-8")
        )
        artifact["qa_plan_artifact_id"] = artifact_id
        artifact["source_plan"] = {
            "path": OPS.relative_repo_path(self.qa_plan_source),
            "sha256": source_hash,
        }
        artifact["bindings"] = source["bindings"]
        artifact["plan_snapshot"] = source
        target = OPS.OPERATIONAL_QA_PLAN_ROOT / f"{artifact_id}.json"
        target.write_text(
            json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
        return target

    def authoritative_release_times(self):
        with OPS.connect(self.db) as connection:
            plan_row = connection.execute(
                "SELECT bound_at FROM release_qa_plans WHERE release_id='test-release'"
            ).fetchone()
            frozen_row = connection.execute(
                "SELECT created_at FROM runtime_events "
                "WHERE release_id='test-release' AND event_type='release.frozen' "
                "ORDER BY event_sequence DESC LIMIT 1"
            ).fetchone()
        return plan_row["bound_at"], frozen_row["created_at"]

    def write_runtime_identity_receipt(
        self,
        *,
        actor="qa-agent",
        automation_id="qa-automation",
        thread_id="qa-thread",
        provider_actual_status="unavailable_from_formal_control_plane",
        configured_status="ACTIVE",
        configured_status_phase="bounded_trigger",
        pre_trigger_config_sha256_override=None,
        current_config_sha256_override=None,
        captured_at=None,
    ):
        plan = json.loads(self.qa_plan_artifact.read_text(encoding="utf-8"))
        definition = yaml.safe_load(
            self.qa_binding_files["automation_definition"].read_text(
                encoding="utf-8"
            )
        )
        normalized_definition_sha256 = OPS.normalized_automation_definition_hash(
            definition["automation"]
        )
        authoritative_plan_bound_at, authoritative_release_frozen_at = (
            self.authoritative_release_times()
        )
        if captured_at is None:
            captured_at = max(
                datetime.now(OPS.TAIPEI).replace(microsecond=0),
                OPS.parse_time(authoritative_release_frozen_at)
                + timedelta(seconds=5),
            )
        thread_created_at = captured_at - timedelta(seconds=2)
        thread_updated_at = captured_at - timedelta(seconds=1)
        scenario_id = OPS.FORMAL_RUNTIME_SCENARIO_ID
        qa_plan = {
            "path": OPS.relative_repo_path(self.qa_plan_artifact),
            "sha256": OPS.digest(self.qa_plan_artifact),
            "qa_plan_id": plan["qa_plan_id"],
        }
        inspector_checks = [
            {"rule": rule, "passed": True}
            for rule in (
                "thread_source_automation",
                "automation_id_matches_scheduler_header",
                "project_matches_definition",
                "cwd_matches_definition",
                "host_present",
                "prompt_matches_definition",
                "handler_matches_definition",
                "model_routing_matches_definition",
                "sandbox_matches_definition",
                "windows_sandbox_matches_definition",
                "approval_policy_matches_definition",
                "configured_status_phase_verified",
                "runtime_transition_lineage_verified",
                "zero_transaction_authority_verified",
                "report_producer_verified",
                "app_server_protocol_projection_verified",
                "official_timestamps_verified",
            )
        ]
        pre_trigger_observation = json.loads(
            self.qa_config_observation.read_text(encoding="utf-8")
        )
        pre_trigger_configuration = pre_trigger_observation["configuration"]
        pre_trigger_config_sha256 = (
            pre_trigger_config_sha256_override
            or pre_trigger_configuration["sha256"]
        )
        current_config_sha256 = current_config_sha256_override or "2" * 64
        configuration_transition_lineage = {
            "binding_mode": "runtime_transition_lineage",
            "pre_trigger_status": "PAUSED",
            "pre_trigger_exact_sha256": pre_trigger_config_sha256,
            "current_status": "ACTIVE",
            "current_exact_sha256": current_config_sha256,
            "normalized_definition_sha256": pre_trigger_configuration[
                "definition_sha256"
            ],
            "transition_lineage_sha256": pre_trigger_configuration[
                "transition_lineage_sha256"
            ],
            "allowed_dynamic_fields": ["status", "updated_at"],
            "post_runtime_required_status": "PAUSED",
            "post_runtime_paused_observation_required": True,
        }
        provider_actual_model = (
            "gpt-test" if provider_actual_status == "verified" else None
        )
        provider_actual_reasoning_effort = (
            "xhigh" if provider_actual_status == "verified" else None
        )
        source = {
            "formal_automation_runtime_source_evidence_schema_version": 1,
            "producer": {
                "tool": "report",
                "command": "automation-runtime-inspect",
                "path": OPS.REPORT_RUNTIME_INSPECTOR_PATH,
                "sha256": OPS.digest(self.report_inspector),
            },
            "source_type": "codex_app_server_thread_read",
            "immutable": True,
            "captured_at": captured_at.isoformat(),
            "release_id": plan["release_id"],
            "scenario_id": scenario_id,
            "qa_plan": qa_plan,
            "actor": actor,
            "automation_id": automation_id,
            "project_id": "project-test-001",
            "host_id": "local",
            "host_installation_fingerprint_sha256": "4" * 64,
            "cwd": str(self.root.resolve()),
            "prompt_sha256": OPS.digest(self.qa_prompt),
            "handler": "ops qa runtime-smoke",
            "model": "gpt-test",
            "reasoning_effort": "xhigh",
            "sandbox": "danger-full-access",
            "windows_sandbox": "elevated",
            "approval_policy": "never",
            "configured_status": configured_status,
            "configured_status_phase": configured_status_phase,
            "exact_config_binding_mode": "runtime_transition_lineage",
            "allowed_dynamic_config_fields": ["status", "updated_at"],
            "pre_trigger_configured_status": "PAUSED",
            "pre_trigger_config_sha256": pre_trigger_config_sha256,
            "current_config_sha256": current_config_sha256,
            "normalized_automation_definition_sha256": (
                normalized_definition_sha256
            ),
            "configuration_transition_lineage": (
                configuration_transition_lineage
            ),
            "automation_thread_count": 1,
            "qualifying_automation_thread_count": 1,
            "activation_history_status": "unavailable_from_formal_control_plane",
            "activation_count": None,
            "active_window_seconds": 30,
            "provider_actual_status": provider_actual_status,
            "provider_actual_model": provider_actual_model,
            "provider_actual_reasoning_effort": provider_actual_reasoning_effort,
            "official_identifiers": {"thread_id": thread_id},
            "inspector_checks": inspector_checks,
            **{field: False for field in OPS.ZERO_TRANSACTION_AUTHORITY_FIELDS},
            "live_effect": "none",
            "thread": {
                "id": thread_id,
                "source": "automation",
                "created_at": thread_created_at.isoformat(),
                "updated_at": thread_updated_at.isoformat(),
            },
        }
        projection_authority = {
            **{field: False for field in OPS.ZERO_TRANSACTION_AUTHORITY_FIELDS},
            "live_effect": "none",
        }
        projection = {
            "thread": source["thread"],
            "official_identifiers": source["official_identifiers"],
            "automation_id": source["automation_id"],
            "project_id": source["project_id"],
            "host_id": source["host_id"],
            "host_installation_fingerprint_sha256": source[
                "host_installation_fingerprint_sha256"
            ],
            "cwd": source["cwd"],
            "handler": source["handler"],
            "model": source["model"],
            "reasoning_effort": source["reasoning_effort"],
            "sandbox": source["sandbox"],
            "windows_sandbox": source["windows_sandbox"],
            "approval_policy": source["approval_policy"],
            "prompt_sha256": source["prompt_sha256"],
            "configured_status": source["configured_status"],
            "configured_status_phase": source["configured_status_phase"],
            "exact_config_binding_mode": source["exact_config_binding_mode"],
            "allowed_dynamic_config_fields": source[
                "allowed_dynamic_config_fields"
            ],
            "pre_trigger_configured_status": source[
                "pre_trigger_configured_status"
            ],
            "pre_trigger_config_sha256": pre_trigger_config_sha256,
            "current_config_sha256": current_config_sha256,
            "normalized_automation_definition_sha256": (
                normalized_definition_sha256
            ),
            "provider_actual_status": source["provider_actual_status"],
            "provider_actual_model": provider_actual_model,
            "provider_actual_reasoning_effort": provider_actual_reasoning_effort,
            "automation_thread_count": 1,
            "qualifying_automation_thread_count": source[
                "qualifying_automation_thread_count"
            ],
            "activation_history_status": source["activation_history_status"],
            "activation_count": None,
            "active_window_seconds": 30,
            "authority": projection_authority,
        }
        request = {"method": "thread/read", "thread_id": thread_id}
        response_sha256 = "3" * 64
        source["app_server_protocol"] = {
            "protocol": "codex-app-server-jsonrpc",
            "request": request,
            "request_sha256": OPS.digest_bytes(
                OPS.canonical(request).encode("utf-8")
            ),
            "response_sha256": response_sha256,
            "projection": projection,
            "projection_sha256": OPS.digest_bytes(
                OPS.canonical(projection).encode("utf-8")
            ),
            "issuer_signature_status": "unavailable_from_formal_control_plane",
            "cryptographic_issuer_signature_verified": False,
            "provenance_assurance": "procedural_native_cli",
            "cryptographically_unforgeable": False,
        }
        source_path = (
            self.root
            / "workspace"
            / "qa"
            / "evidence"
            / "runtime-identity-sources"
            / f"{OPS.FORMAL_RUNTIME_SOURCE_PREFIX}{response_sha256[:20]}.json"
        )
        source_path.parent.mkdir(parents=True, exist_ok=True)
        source_path.write_text(
            json.dumps(source, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        receipt = {
            "runtime_identity_receipt_schema_version": 2,
            "captured_at": captured_at.isoformat(),
            "thread_created_at": thread_created_at.isoformat(),
            "thread_updated_at": thread_updated_at.isoformat(),
            "evidence_source": "formal_automation_control_plane",
            "producer": {
                "tool": "report",
                "command": "automation-runtime-inspect",
                "artifact_schema_version": 1,
            },
            "source_evidence": {
                "type": "codex_app_server_thread_read",
                "path": OPS.relative_repo_path(source_path),
                "sha256": OPS.digest(source_path),
            },
            "inspector_checks": inspector_checks,
            "thread_id": thread_id,
            "actor": actor,
            "release_id": plan["release_id"],
            "scenario_id": scenario_id,
            "qa_plan": qa_plan,
            "automation_id": automation_id,
            "project_id": "project-test-001",
            "host_id": "local",
            "host_installation_fingerprint_sha256": "4" * 64,
            "cwd": str(self.root.resolve()),
            "handler": "ops qa runtime-smoke",
            "handler_sha256": OPS.digest(
                self.runtime_tool_binding_files["tool.ops"]
            ),
            "model": "gpt-test",
            "reasoning_effort": "xhigh",
            "sandbox": "danger-full-access",
            "windows_sandbox": "elevated",
            "approval_policy": "never",
            "configured_status": configured_status,
            "configured_status_phase": configured_status_phase,
            "exact_config_binding_mode": "runtime_transition_lineage",
            "allowed_dynamic_config_fields": ["status", "updated_at"],
            "pre_trigger_configured_status": "PAUSED",
            "pre_trigger_config_sha256": pre_trigger_config_sha256,
            "current_config_sha256": current_config_sha256,
            "normalized_automation_definition_sha256": (
                normalized_definition_sha256
            ),
            "configuration_transition_lineage": (
                configuration_transition_lineage
            ),
            "automation_thread_count": 1,
            "qualifying_automation_thread_count": 1,
            "activation_history_status": "unavailable_from_formal_control_plane",
            "activation_count": None,
            "active_window_seconds": 30,
            "prompt_sha256": OPS.digest(self.qa_prompt),
            "provider_actual_status": provider_actual_status,
            "provider_actual_model": provider_actual_model,
            "provider_actual_reasoning_effort": provider_actual_reasoning_effort,
            "automation_definition": {
                "path": plan["bindings"]["automation_definition"]["path"],
                "sha256": plan["bindings"]["automation_definition"]["sha256"],
            },
            **{field: False for field in OPS.ZERO_TRANSACTION_AUTHORITY_FIELDS},
            "live_effect": "none",
        }
        target = (
            self.root
            / "workspace"
            / "qa"
            / "evidence"
            / "runtime-identity-receipts"
            / f"{OPS.FORMAL_RUNTIME_RECEIPT_PREFIX}{OPS.digest(source_path)[:20]}.json"
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return target

    def write_semantic_release_manifest(self, release_id, drift=None):
        root = self.root / "semantic" / release_id
        root.mkdir(parents=True)
        contract = root / "contract.yaml"
        contract.write_text(
            yaml.safe_dump(
                {
                    "automation_validation_contract_schema_version": 2,
                    "version": "semantic-test",
                    "runtime_release": {"release_id": release_id},
                    "schedules": [
                        self.schedule_definition("day", "day", "08:15", 0),
                        self.schedule_definition("night", "night", "15:00", 0),
                        self.schedule_definition("cross", "night", "05:00", 1),
                    ],
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        prompt = root / "prompt.md"
        prompt.write_text(f"執行 {release_id} 零交易驗證。\n", encoding="utf-8")
        definition = root / "definition.yaml"
        contract_reference = {
            "path": OPS.relative_repo_path(contract),
            "sha256": OPS.digest(contract),
        }
        prompt_reference = {
            "path": OPS.relative_repo_path(prompt),
            "sha256": OPS.digest(prompt),
        }
        if drift == "definition_contract":
            contract_reference["sha256"] = "0" * 64
        if drift == "definition_prompt":
            prompt_reference["path"] = "wrong/prompt.md"
        automation = {
            "id": "qa-automation" if release_id == "test-release" else f"qa-{release_id}",
            "name": "Semantic QA Runtime",
            "kind": "cron",
            "rrule": "FREQ=DAILY;BYHOUR=23;BYMINUTE=55",
            "timezone": "Asia/Taipei",
            "model": "gpt-test",
            "reasoning_effort": "xhigh",
            "notification_policy": "failed_runs_only",
            "execution_environment": "local",
            "target_type": "project",
            "project_id": "project-test-001",
            "host_id": "local",
            "cwd": str(self.root.resolve()),
            "handler": "ops qa runtime-smoke",
            "sandbox": "danger-full-access",
            "windows_sandbox": "elevated",
            "approval_policy": "never",
            "desired_status": "PAUSED",
            "prompt_binding": {
                "release_id": release_id,
                "contract_sha256": OPS.digest(contract),
                "prompt_sha256": OPS.digest(prompt),
            },
        }
        if drift == "safer_exact_runtime_policy":
            automation.update(
                sandbox="workspace-write",
                windows_sandbox="standard",
                approval_policy="on-request",
            )
        if drift == "active_definition":
            automation["desired_status"] = "ACTIVE"
        authority = {
            "operational_qa_independent_only": True,
            **{
                field: False
                for field in OPS.ZERO_TRANSACTION_AUTHORITY_FIELDS
            },
            "live_effect": "none",
        }
        if drift == "authority_expansion":
            authority["new_risk"] = True
        definition.write_text(
            yaml.safe_dump(
                {
                    "automation_definition_record_schema_version": 1,
                    "release_id": release_id,
                    "contract": contract_reference,
                    "prompt": prompt_reference,
                    "automation": automation,
                    "authority": authority,
                    "formal_control_plane": {
                        "creation_verified": False,
                        "configured_status_verified": False,
                        "runtime_verified": False,
                        "exact_config_binding_mode": "runtime_transition_lineage",
                        "allowed_dynamic_config_fields": ["status", "updated_at"],
                        "normalized_automation_definition_sha256": (
                            OPS.normalized_automation_definition_hash(automation)
                        ),
                    },
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        identity_fields = (
            "name",
            "kind",
            "rrule",
            "timezone",
            "model",
            "reasoning_effort",
            "notification_policy",
            "execution_environment",
            "target_type",
            "project_id",
            "host_id",
            "cwd",
            "handler",
            "sandbox",
            "windows_sandbox",
            "approval_policy",
            "desired_status",
        )
        candidate_identity = {
            "automation_id": automation["id"],
            **{key: automation[key] for key in identity_fields},
            "prompt_sha256": OPS.digest(prompt),
        }
        bundle = root / "candidate-bundle.yaml"
        bundle_definition_reference = {
            "path": OPS.relative_repo_path(definition),
            "sha256": OPS.digest(definition),
        }
        if drift == "candidate_definition":
            bundle_definition_reference["sha256"] = "0" * 64
        bundle.write_text(
            yaml.safe_dump(
                {
                    "automation_candidate_definition_bundle_schema_version": 1,
                    "source_release_fragment": "old-release",
                    "target_release_fragment": release_id,
                    "contract": {
                        "path": OPS.relative_repo_path(contract),
                        "sha256": OPS.digest(contract),
                    },
                    "entries": [
                        {
                            "automation_id": automation["id"],
                            "binding_aliases": [automation["id"]],
                            "source_type": "versioned_definition",
                            "definition": bundle_definition_reference,
                            "prompt": {
                                "path": OPS.relative_repo_path(prompt),
                                "sha256": OPS.digest(prompt),
                            },
                            "candidate_prompt_sha256": OPS.digest(prompt),
                            "candidate_identity": candidate_identity,
                            "candidate_definition_sha256": OPS.candidate_definition_hash(
                                candidate_identity
                            ),
                            "exact_config_binding_mode": "runtime_transition_lineage",
                            "allowed_dynamic_config_fields": ["status", "updated_at"],
                            "normalized_automation_definition_sha256": (
                                OPS.normalized_automation_definition_hash(automation)
                            ),
                            "configuration_verified": False,
                            "runtime_identity_verified": False,
                        }
                    ],
                    "configuration_verified": False,
                    "runtime_identity_verified": False,
                    "live_effect": "none",
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        registry = root / "registry.yaml"
        registry_definition_hash = OPS.digest(definition)
        if drift == "registry_definition":
            registry_definition_hash = "0" * 64
        lifecycle_intent = "freeze_then_independent_operational_qa"
        if drift == "registry_lifecycle":
            lifecycle_intent = "draft"
        registry.write_text(
            yaml.safe_dump(
                {
                    "automations": {
                        f"qa_{release_id}": {
                            "id": automation["id"],
                            "name": (
                                "Wrong Name"
                                if drift == "registry_name"
                                else automation["name"]
                            ),
                            "kind": (
                                "interval"
                                if drift == "registry_kind"
                                else automation["kind"]
                            ),
                            "rrule": (
                                "FREQ=WEEKLY;BYDAY=MO"
                                if drift == "registry_rrule"
                                else automation["rrule"]
                            ),
                            "timezone": (
                                "UTC"
                                if drift == "registry_timezone"
                                else automation["timezone"]
                            ),
                            "model": automation["model"],
                            "reasoning_effort": automation["reasoning_effort"],
                            "notification_policy": (
                                "always"
                                if drift == "registry_notification_policy"
                                else automation["notification_policy"]
                            ),
                            "project_id": automation["project_id"],
                            "host_id": automation["host_id"],
                            "execution_environment": automation[
                                "execution_environment"
                            ],
                            "target_type": (
                                "host"
                                if drift == "registry_target_type"
                                else automation["target_type"]
                            ),
                            "cwd": automation["cwd"],
                            "handler": automation["handler"],
                            "sandbox": automation["sandbox"],
                            "windows_sandbox": (
                                "standard"
                                if drift == "windows_sandbox"
                                else automation["windows_sandbox"]
                            ),
                            "approval_policy": (
                                "on-request"
                                if drift == "approval_policy"
                                else automation["approval_policy"]
                            ),
                            "release_lifecycle_intent": lifecycle_intent,
                            "desired_control_plane_status": "PAUSED",
                            "zero_transaction_only": True,
                            "new_risk_permitted": False,
                            "runtime_verified": False,
                            "exact_config_binding_mode": "runtime_transition_lineage",
                            "allowed_dynamic_config_fields": ["status", "updated_at"],
                            "normalized_automation_definition_sha256": (
                                OPS.normalized_automation_definition_hash(automation)
                            ),
                            "live_effect": "none",
                            "contract": OPS.relative_repo_path(contract),
                            "contract_sha256": OPS.digest(contract),
                            "prompt": OPS.relative_repo_path(prompt),
                            "prompt_sha256": OPS.digest(prompt),
                            "versioned_definition": OPS.relative_repo_path(
                                definition
                            ),
                            "versioned_definition_sha256": registry_definition_hash,
                            "candidate_definition_bundle": OPS.relative_repo_path(
                                bundle
                            ),
                            "candidate_definition_bundle_sha256": OPS.digest(bundle),
                        }
                    }
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        manifest = root / "release.yaml"
        binding_paths = {
            "automation_contract": contract,
            "automation_prompt": prompt,
            "automation_definition": definition,
            "automation_candidate_definition_bundle": bundle,
            "tool_registry": registry,
            **self.runtime_tool_binding_files,
        }
        if drift == "missing_tool_binding":
            binding_paths.pop("tool.report_tests")
        for extra_name in ("context", "model_policy", "cost_policy"):
            extra_path = getattr(self, "qa_binding_files", {}).get(extra_name)
            if isinstance(extra_path, Path):
                binding_paths[extra_name] = extra_path
        manifest.write_text(
            yaml.safe_dump(
                {
                    "operational_release_manifest_schema_version": 2,
                    "release_id": release_id,
                    "version": "1.0.0-rc1",
                    "semantic_cross_binding_validation": {
                        "schema_version": 1,
                        "required": True,
                    },
                    "bindings": [
                        {
                            "name": name,
                            "path": OPS.relative_repo_path(path),
                            "sha256": OPS.digest(path),
                        }
                        for name, path in binding_paths.items()
                    ],
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        return manifest

    def write_qa_decision(
        self,
        target="canary_entry",
        *,
        result="passed",
        qa_owner="qa-agent",
        release_id="test-release",
        post_runtime_paused_observation_verified=True,
        post_runtime_evidence_valid=True,
        post_runtime_reuses_pre_trigger_snapshot=False,
    ):
        canary_entry_decision = None
        if target == "operational_ready" and result == "passed":
            canary_entry_decision = self.write_qa_decision(
                target="canary_entry",
                result="passed",
                qa_owner=qa_owner,
                release_id=release_id,
                post_runtime_paused_observation_verified=(
                    post_runtime_paused_observation_verified
                ),
                post_runtime_evidence_valid=post_runtime_evidence_valid,
                post_runtime_reuses_pre_trigger_snapshot=(
                    post_runtime_reuses_pre_trigger_snapshot
                ),
            )
        plan = json.loads(self.qa_plan_artifact.read_text(encoding="utf-8"))
        definition = yaml.safe_load(
            self.qa_binding_files["automation_definition"].read_text(
                encoding="utf-8"
            )
        )
        automation = definition["automation"]
        pre_trigger_observation = json.loads(
            self.qa_config_observation.read_text(encoding="utf-8")
        )
        pre_trigger_configuration = pre_trigger_observation["configuration"]
        target_scenarios = [
            item
            for item in plan["plan_snapshot"]["scenarios"]
            if target == "operational_ready"
            or item["layer"] != "real_market_canary"
        ]
        evidence_root = self.root / "qa-evidence" / target
        evidence_root.mkdir(parents=True, exist_ok=True)
        source_results = []
        normalized_results = []
        all_evidence = []
        for index, scenario in enumerate(target_scenarios):
            scenario_status = "passed" if result == "passed" else result
            if scenario["scenario_id"] == OPS.FORMAL_RUNTIME_SCENARIO_ID:
                runtime_path = evidence_root / f"{index:02d}-runtime-smoke.json"
                runtime_plan_reference = {
                    "path": self.qa_plan_artifact.relative_to(
                        self.root
                    ).as_posix(),
                    "sha256": OPS.digest(self.qa_plan_artifact),
                    "qa_plan_id": plan["qa_plan_id"],
                }
                configuration_transition_lineage = {
                    "binding_mode": "runtime_transition_lineage",
                    "pre_trigger_status": "PAUSED",
                    "pre_trigger_exact_sha256": pre_trigger_configuration[
                        "sha256"
                    ],
                    "current_status": "ACTIVE",
                    "current_exact_sha256": "2" * 64,
                    "normalized_definition_sha256": pre_trigger_configuration[
                        "definition_sha256"
                    ],
                    "transition_lineage_sha256": pre_trigger_configuration[
                        "transition_lineage_sha256"
                    ],
                    "allowed_dynamic_fields": ["status", "updated_at"],
                    "post_runtime_required_status": "PAUSED",
                    "post_runtime_paused_observation_required": True,
                }
                runtime_document = {
                    "ops_qa_runtime_smoke_artifact_schema_version": 2,
                    "created_at": "2026-07-29T01:00:00+08:00",
                    "release_id": release_id,
                    "qa_plan": runtime_plan_reference,
                    "automation_id": automation["id"],
                    "decision": "passed" if result == "passed" else "failed",
                    "decision_scope": "runtime_smoke_scenario_only",
                    "final_operational_qa_gate": (
                        "pending_post_runtime_paused_observation"
                    ),
                    "final_operational_qa_gate_passed": False,
                    "canary_eligible": False,
                    "runtime_identity": {
                        "formal_runtime_identity_verified": True,
                        "automation_id": automation["id"],
                        "qa_plan": runtime_plan_reference,
                        "captured_at": "2026-07-29T00:59:59+08:00",
                        "normalized_automation_definition_sha256": (
                            OPS.normalized_automation_definition_hash(automation)
                        ),
                        "pre_trigger_configuration_observation": {
                            "path": plan["bindings"][
                                "automation_config_observation"
                            ]["path"],
                            "sha256": plan["bindings"][
                                "automation_config_observation"
                            ]["sha256"],
                            "configuration_sha256": pre_trigger_configuration[
                                "sha256"
                            ],
                            "configuration_definition_sha256": (
                                pre_trigger_configuration["definition_sha256"]
                            ),
                            "transition_lineage_sha256": (
                                pre_trigger_configuration[
                                    "transition_lineage_sha256"
                                ]
                            ),
                        },
                        "configuration_transition_lineage": (
                            configuration_transition_lineage
                        ),
                        "post_runtime_paused_observation_required": True,
                        "post_runtime_paused_observation_verified": False,
                        "checks": {
                            "formal_runtime_identity": True,
                            "authoritative_freeze_timeline": True,
                            "runtime_transition_lineage": True,
                        },
                    },
                }
                runtime_path.write_text(
                    json.dumps(runtime_document, ensure_ascii=False, indent=2)
                    + "\n",
                    encoding="utf-8",
                )
                post_path = evidence_root / f"{index:02d}-post-paused.json"
                post_document = {
                    "automation_control_plane_observation_schema_version": 1,
                    "observed_at": "2026-07-29T01:01:00+08:00",
                    "automation_id": automation["id"],
                    "automation_definition": plan["bindings"][
                        "automation_definition"
                    ],
                    "configuration_verified": True,
                    "runtime_verified": False,
                    "configuration": {
                        "status": (
                            "PAUSED" if post_runtime_evidence_valid else "ACTIVE"
                        ),
                        "sha256": (
                            pre_trigger_configuration["sha256"]
                            if post_runtime_reuses_pre_trigger_snapshot
                            else "d" * 64
                        ),
                        "definition_sha256": pre_trigger_configuration[
                            "definition_sha256"
                        ],
                        "transition_lineage_sha256": pre_trigger_configuration[
                            "transition_lineage_sha256"
                        ],
                        "transition_lineage_dynamic_fields": [
                            "status",
                            "updated_at",
                        ],
                    },
                    "checks": [
                        {
                            "rule": "definition_sha256_matches_registry",
                            "passed": True,
                            "actual": pre_trigger_configuration[
                                "definition_sha256"
                            ],
                            "limit": pre_trigger_configuration[
                                "definition_sha256"
                            ],
                        }
                    ],
                    "new_risk_permitted": False,
                    "capital_effect": "none",
                }
                post_path.write_text(
                    json.dumps(post_document, ensure_ascii=False, indent=2)
                    + "\n",
                    encoding="utf-8",
                )
                scenario_references = [
                    {
                        "type": "ops_qa_runtime_smoke",
                        "path": runtime_path.relative_to(self.root).as_posix(),
                        "sha256": OPS.digest(runtime_path),
                    },
                    {
                        "type": "automation_config_inspection",
                        "path": post_path.relative_to(self.root).as_posix(),
                        "sha256": OPS.digest(post_path),
                    },
                ]
                source_results.append(
                    {
                        "scenario_id": scenario["scenario_id"],
                        "status": scenario_status,
                        "evidence": scenario_references,
                    }
                )
                normalized_results.append(
                    {
                        "scenario_id": scenario["scenario_id"],
                        "layer": scenario["layer"],
                        "status": scenario_status,
                        "evidence": scenario_references,
                        "evidence_errors": [],
                    }
                )
                all_evidence.extend(scenario_references)
                continue
            evidence_path = evidence_root / f"{index:02d}.json"
            document = {
                "created_at": "2026-07-29T01:00:00+08:00",
                "status": "passed" if result == "passed" else result,
            }
            evidence_type = "operational_qa_test_evidence"
            if scenario["layer"] == "real_market_canary":
                evidence_type = "automation_canary"
                document.update(
                    {
                        "automation_canary_schema_version": 2,
                        "release_id": release_id,
                        "decision": "canary_passed",
                        "operational_qa_decision": {
                            "path": canary_entry_decision.relative_to(
                                self.root
                            ).as_posix(),
                            "sha256": OPS.digest(canary_entry_decision),
                        },
                    }
                )
            evidence_path.write_text(
                json.dumps(document, ensure_ascii=False),
                encoding="utf-8",
            )
            reference = {
                "type": evidence_type,
                "path": evidence_path.relative_to(self.root).as_posix(),
                "sha256": OPS.digest(evidence_path),
            }
            source_results.append(
                {
                    "scenario_id": scenario["scenario_id"],
                    "status": scenario_status,
                    "evidence": [reference],
                }
            )
            normalized_results.append(
                {
                    "scenario_id": scenario["scenario_id"],
                    "layer": scenario["layer"],
                    "status": scenario_status,
                    "evidence": [reference],
                    "evidence_errors": [],
                }
            )
            all_evidence.append(reference)
        criteria = {
            "all_required_scenarios_passed": result == "passed",
            "formal_runtime_identity_verified": result == "passed",
            "runtime_write_verified": result == "passed",
            "retry_idempotency_verified": result == "passed",
            "no_cycle_watchdog_verified": result == "passed",
            "independent_alert_delivery_verified": result == "passed",
            "day_night_cross_midnight_e2e_verified": result == "passed",
            "post_runtime_paused_observation_verified": (
                result == "passed"
                and post_runtime_paused_observation_verified
            ),
            "regression_passed": result == "passed",
            "audit_passed": result == "passed",
            "real_market_canary_verified": (
                result == "passed" and target == "operational_ready"
            ),
        }
        plan_hash = OPS.digest(self.qa_plan_artifact)
        result_source = self.root / f"qa-result-{target}-{result}.yaml"
        result_document = {
            "operational_qa_result_schema_version": 1,
            "qa_result_id": f"qa-result-{target}-{result}",
            "created_at": "2026-07-29T01:30:00+08:00",
            "target": target,
            "qa_owner": qa_owner,
            "plan": {
                "path": self.qa_plan_artifact.relative_to(self.root).as_posix(),
                "sha256": plan_hash,
            },
            "release_id": release_id,
            "scenario_results": source_results,
            "exit_criteria": criteria,
            "decision": {
                "result": result,
                "blocking_defects": [] if result == "passed" else ["test-defect"],
                "can_enter_canary": result == "passed",
                "can_be_operational_ready": (
                    result == "passed" and target == "operational_ready"
                ),
            },
            "authority": {
                "capital_changed": False,
                "risk_limits_changed": False,
                "broker_authority_changed": False,
                "paper_scope_expanded": False,
                "live_authority_changed": False,
            },
        }
        result_source.write_text(
            yaml.safe_dump(result_document, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        source_hash = OPS.digest(result_source)
        decision_id = (
            "operational-qa-decision-"
            + OPS.digest_bytes(
                f"{plan_hash}|{source_hash}|{target}".encode("utf-8")
            )[:20]
        )
        artifact_path = OPS.OPERATIONAL_QA_DECISION_ROOT / f"{decision_id}.json"
        artifact_path.parent.mkdir(parents=True, exist_ok=True)
        artifact = {
            "operational_qa_decision_artifact_schema_version": 1,
            "qa_decision_id": decision_id,
            "qa_result_id": result_document["qa_result_id"],
            "created_at": result_document["created_at"],
            "target": target,
            "result": result,
            "release_id": release_id,
            "qa_owner": qa_owner,
            "plan": {
                "path": self.qa_plan_artifact.relative_to(self.root).as_posix(),
                "sha256": plan_hash,
                "qa_plan_id": plan["qa_plan_id"],
            },
            "scenario_results": normalized_results,
            "exit_criteria": criteria,
            "blocking_defects": result_document["decision"]["blocking_defects"],
            "can_enter_canary": result == "passed",
            "can_be_operational_ready": (
                result == "passed" and target == "operational_ready"
            ),
            "evidence": [
                {
                    "type": "operational_qa_result",
                    "path": result_source.relative_to(self.root).as_posix(),
                    "sha256": source_hash,
                },
                *all_evidence,
            ],
            "source_result": {
                "path": result_source.relative_to(self.root).as_posix(),
                "sha256": source_hash,
            },
            "investment_decision": False,
            "risk_approval": False,
            "execution_authorization": False,
            "paper_expansion_permitted": False,
            "live_effect": "none",
            "capital_effect": "none",
        }
        artifact_path.write_text(
            json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
        return artifact_path

    def open_cycle(self, trading_date="2026-07-30", *, rehearsal=True):
        return OPS.command_cycle_open(
            Namespace(
                db=str(self.db),
                release_id="test-release",
                trading_date=trading_date,
                rehearsal=rehearsal,
                at=f"{trading_date}T08:00:00+08:00",
            )
        )

    def claim_and_terminal(self, cycle_id, schedule_id, scheduled_at):
        claim = OPS.command_schedule_claim(
            Namespace(
                db=str(self.db),
                cycle_id=cycle_id,
                schedule_id=schedule_id,
                attempt=1,
                scheduled_at=scheduled_at,
                claimant="test-agent",
                lease_seconds=3600,
                at=scheduled_at,
            )
        )
        terminal_at = (datetime.fromisoformat(scheduled_at) + timedelta(minutes=5)).isoformat()
        return OPS.command_schedule_terminal(
            Namespace(
                db=str(self.db),
                cycle_id=cycle_id,
                schedule_id=schedule_id,
                attempt=1,
                claim_token=claim["claim_token"],
                outcome="completed",
                transaction_state="safe_cash",
                governance_state="async_completed",
                artifact=None,
                at=terminal_at,
            )
        )

    def test_db_init_never_migrates_an_existing_store(self):
        unchanged = OPS.command_db_init(Namespace(db=str(self.db)))
        self.assertFalse(unchanged["created"])
        self.assertEqual(unchanged["applied_migrations"], [])
        (self.migrations / "999_pending.sql").write_text(
            "CREATE TABLE pending_only (id INTEGER PRIMARY KEY);\n", encoding="utf-8"
        )
        with self.assertRaises(OPS.CliError) as raised:
            OPS.command_db_init(Namespace(db=str(self.db)))
        self.assertEqual(raised.exception.error_code, "schema_migration_owned_by_runtime")
        with OPS.connect(self.db) as connection:
            self.assertIsNone(
                connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='pending_only'"
                ).fetchone()
            )
            self.assertIsNone(
                connection.execute(
                    "SELECT 1 FROM schema_migrations WHERE version=999"
                ).fetchone()
            )

    def test_db_pragmas_schema_and_release_drift(self):
        verified = OPS.command_db_verify(Namespace(db=str(self.db)))
        self.assertTrue(verified["passed"])
        self.assertEqual(verified["journal_mode"], "wal")
        release = OPS.command_release_verify(
            Namespace(db=str(self.db), release_id="test-release")
        )
        self.assertTrue(release["passed"])
        self.assertEqual(
            release["operational_qa_plan"]["qa_plan_id"],
            "test-release-plan",
        )
        self.assertTrue(release["semantic_cross_bindings"]["required"])
        self.assertEqual(
            release["semantic_cross_bindings"]["status"],
            "verified",
        )
        self.assertEqual(release["operational_qa_decisions"], [])
        self.binding.write_text("value: 2\n", encoding="utf-8")
        with self.assertRaises(OPS.CliError) as raised:
            OPS.command_release_verify(
                Namespace(db=str(self.db), release_id="test-release")
            )
        self.assertEqual(raised.exception.error_code, "release_verification_failed")

    def test_document_snapshot_hashes_and_parses_the_same_bytes(self):
        target = self.root / "snapshot.yaml"
        target.write_text("value: original\n", encoding="utf-8")
        expected_bytes = target.read_bytes()
        original_read_bytes = Path.read_bytes

        def mutate_after_read(path):
            encoded = original_read_bytes(path)
            if path == target:
                path.write_text("value: changed\n", encoding="utf-8")
            return encoded

        with patch.object(Path, "read_bytes", new=mutate_after_read):
            document, encoded, checksum = OPS.load_document_snapshot(
                target, "Snapshot Test"
            )
        self.assertEqual(document, {"value": "original"})
        self.assertEqual(encoded, expected_bytes)
        self.assertEqual(checksum, OPS.digest_bytes(encoded))
        self.assertNotEqual(checksum, OPS.digest(target))

    def test_qa_reference_and_release_manifest_use_one_byte_snapshot(self):
        reference_target = self.root / "reference-snapshot.yaml"
        reference_target.write_text("value: original\n", encoding="utf-8")
        expected_hash = OPS.digest(reference_target)
        original_read_bytes = Path.read_bytes

        def mutate_reference_after_read(path):
            encoded = original_read_bytes(path)
            if path == reference_target:
                path.write_text("value: changed\n", encoding="utf-8")
            return encoded

        with patch.object(Path, "read_bytes", new=mutate_reference_after_read):
            _, document, checksum = OPS.qa_reference(
                {"path": reference_target.name, "sha256": expected_hash},
                "Snapshot Reference",
            )
        self.assertEqual(document, {"value": "original"})
        self.assertEqual(checksum, expected_hash)

        manifest_bytes = self.manifest.read_bytes()
        manifest_hash = OPS.digest_bytes(manifest_bytes)

        def mutate_manifest_after_read(path):
            encoded = original_read_bytes(path)
            if path == self.manifest:
                path.write_bytes(manifest_bytes + b"\n")
            return encoded

        try:
            with patch.object(Path, "read_bytes", new=mutate_manifest_after_read):
                manifest, _, checksum = OPS.validate_release_manifest(self.manifest)
            self.assertEqual(manifest["release_id"], "test-release")
            self.assertEqual(checksum, manifest_hash)
        finally:
            self.manifest.write_bytes(manifest_bytes)

    def test_release_semantic_cross_binding_opt_in_verifies_complete_graph(self):
        manifest = self.write_semantic_release_manifest("semantic-valid")
        OPS.command_release_create(
            Namespace(db=str(self.db), manifest=str(manifest))
        )
        verified = OPS.command_release_verify(
            Namespace(db=str(self.db), release_id="semantic-valid")
        )
        semantic = verified["semantic_cross_bindings"]
        self.assertTrue(semantic["required"])
        self.assertTrue(semantic["passed"])
        self.assertEqual(semantic["status"], "verified")
        self.assertGreaterEqual(len(semantic["checks"]), 15)

    def test_release_semantic_gate_accepts_safer_exact_runtime_policy(self):
        manifest = self.write_semantic_release_manifest(
            "semantic-safer", drift="safer_exact_runtime_policy"
        )
        OPS.command_release_create(
            Namespace(db=str(self.db), manifest=str(manifest))
        )
        verified = OPS.command_release_verify(
            Namespace(db=str(self.db), release_id="semantic-safer")
        )
        self.assertTrue(verified["semantic_cross_bindings"]["passed"])

    def test_release_semantic_gate_requires_all_ops_and_report_tool_bindings(self):
        manifest = self.write_semantic_release_manifest(
            "semantic-missing-tool", drift="missing_tool_binding"
        )
        OPS.command_release_create(
            Namespace(db=str(self.db), manifest=str(manifest))
        )
        with self.assertRaises(OPS.CliError) as raised:
            OPS.command_release_verify(
                Namespace(db=str(self.db), release_id="semantic-missing-tool")
            )
        self.assertEqual(
            raised.exception.error_code,
            "release_semantic_cross_binding_invalid",
        )

    def test_new_schema_1_release_is_rejected_but_existing_exact_history_replays(self):
        binding = self.root / "legacy-binding.yaml"
        binding.write_text("value: legacy\n", encoding="utf-8")
        manifest = self.root / "legacy-release.yaml"
        manifest.write_text(
            yaml.safe_dump(
                {
                    "operational_release_manifest_schema_version": 1,
                    "release_id": "legacy-release",
                    "version": "1.0.0-legacy",
                    "bindings": [
                        {
                            "name": "legacy_binding",
                            "path": binding.name,
                            "sha256": OPS.digest(binding),
                        }
                    ],
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        with self.assertRaises(OPS.CliError) as raised:
            OPS.command_release_create(
                Namespace(db=str(self.db), manifest=str(manifest))
            )
        self.assertEqual(
            raised.exception.error_code,
            "release_manifest_schema_1_historical_only",
        )

        _, bindings, manifest_hash = OPS.validate_release_manifest(manifest)
        fingerprint = OPS.digest_bytes(
            OPS.canonical(bindings).encode("utf-8")
        )
        timestamp = OPS.now()
        with OPS.connect(self.db) as connection, OPS.immediate(connection):
            connection.execute(
                "INSERT INTO releases(release_id,version,state,manifest_path,"
                "manifest_sha256,fingerprint,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (
                    "legacy-release",
                    "1.0.0-legacy",
                    "retired",
                    OPS.relative_repo_path(manifest),
                    manifest_hash,
                    fingerprint,
                    timestamp,
                    timestamp,
                ),
            )
            connection.executemany(
                "INSERT INTO release_bindings(release_id,binding_name,path,sha256) "
                "VALUES(?,?,?,?)",
                [
                    (
                        "legacy-release",
                        item["binding_name"],
                        item["path"],
                        item["sha256"],
                    )
                    for item in bindings
                ],
            )
        replay = OPS.command_release_create(
            Namespace(db=str(self.db), manifest=str(manifest))
        )
        self.assertTrue(replay["idempotent_replay"])

        with OPS.connect(self.db) as connection, OPS.immediate(connection):
            connection.execute(
                "UPDATE releases SET state='draft' WHERE release_id='legacy-release'"
            )
        legacy_plan = json.loads(
            self.qa_plan_artifact.read_text(encoding="utf-8")
        )
        legacy_plan["release_id"] = "legacy-release"
        legacy_plan["release_manifest"] = {
            "path": OPS.relative_repo_path(manifest),
            "sha256": OPS.digest(manifest),
        }
        with patch.object(
            OPS,
            "validate_qa_plan_artifact",
            return_value=(
                legacy_plan,
                self.qa_plan_artifact,
                OPS.digest(self.qa_plan_artifact),
            ),
        ):
            with self.assertRaises(OPS.CliError) as freeze_raised:
                OPS.command_release_freeze(
                    Namespace(
                        db=str(self.db),
                        release_id="legacy-release",
                        qa_plan=str(self.qa_plan_artifact),
                    )
                )
        self.assertEqual(
            freeze_raised.exception.error_code,
            "release_freeze_schema_1_rejected",
        )

        binding.write_text("value: amended-legacy\n", encoding="utf-8")
        legacy_manifest = yaml.safe_load(manifest.read_text(encoding="utf-8"))
        legacy_manifest["bindings"][0]["sha256"] = OPS.digest(binding)
        manifest.write_text(
            yaml.safe_dump(legacy_manifest, sort_keys=False),
            encoding="utf-8",
        )
        with self.assertRaises(OPS.CliError) as amendment_raised:
            OPS.command_release_amend_draft_bindings(
                Namespace(
                    db=str(self.db),
                    release_id="legacy-release",
                    manifest=str(manifest),
                    allow_binding=["legacy_binding"],
                )
            )
        self.assertEqual(
            amendment_raised.exception.error_code,
            "draft_release_amendment_schema_1_rejected",
        )

    def test_release_manifest_schema_2_requires_semantic_gate(self):
        manifest = yaml.safe_load(self.manifest.read_text(encoding="utf-8"))
        manifest["operational_release_manifest_schema_version"] = 2
        manifest["release_id"] = "schema-2-missing-gate"
        manifest.pop("semantic_cross_binding_validation")
        target = self.root / "schema-2-missing-gate.yaml"
        target.write_text(
            yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        with self.assertRaises(OPS.CliError) as raised:
            OPS.command_release_create(Namespace(db=str(self.db), manifest=str(target)))
        self.assertEqual(raised.exception.error_code, "release_manifest_invalid")

    def test_release_manifest_schema_versions_require_exact_integers(self):
        base = yaml.safe_load(self.manifest.read_text(encoding="utf-8"))
        cases = {
            "manifest-bool": (True, {"schema_version": 1, "required": True}),
            "manifest-float": (2.0, {"schema_version": 1, "required": True}),
            "gate-bool": (2, {"schema_version": True, "required": True}),
            "gate-float": (2, {"schema_version": 1.0, "required": True}),
        }
        for label, (manifest_schema, semantic_gate) in cases.items():
            with self.subTest(label=label):
                manifest = json.loads(json.dumps(base))
                manifest["release_id"] = f"schema-type-{label}"
                manifest[
                    "operational_release_manifest_schema_version"
                ] = manifest_schema
                manifest["semantic_cross_binding_validation"] = semantic_gate
                target = self.root / f"schema-type-{label}.yaml"
                target.write_text(
                    yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False),
                    encoding="utf-8",
                )
                with self.assertRaises(OPS.CliError) as raised:
                    OPS.command_release_create(
                        Namespace(db=str(self.db), manifest=str(target))
                    )
                self.assertEqual(
                    raised.exception.error_code,
                    "release_manifest_invalid",
                )

    def test_release_semantic_cross_binding_rejects_cross_reference_drift(self):
        for index, drift in enumerate(
            (
                "definition_contract",
                "definition_prompt",
                "registry_definition",
                "candidate_definition",
                "active_definition",
                "authority_expansion",
                "approval_policy",
                "windows_sandbox",
                "registry_lifecycle",
                "registry_name",
                "registry_kind",
                "registry_rrule",
                "registry_timezone",
                "registry_notification_policy",
                "registry_target_type",
            ),
            start=1,
        ):
            with self.subTest(drift=drift):
                release_id = f"semantic-drift-{index}"
                manifest = self.write_semantic_release_manifest(
                    release_id, drift=drift
                )
                OPS.command_release_create(
                    Namespace(db=str(self.db), manifest=str(manifest))
                )
                with self.assertRaises(OPS.CliError) as raised:
                    OPS.command_release_verify(
                        Namespace(db=str(self.db), release_id=release_id)
                    )
                self.assertEqual(
                    raised.exception.error_code,
                    "release_semantic_cross_binding_invalid",
                )

    def test_release_freeze_revalidates_semantic_cross_binding_gate(self):
        failure = OPS.CliError(
            4,
            "release_semantic_cross_binding_invalid",
            "test semantic failure",
        )
        with patch.object(
            OPS,
            "validate_release_semantic_cross_bindings",
            side_effect=failure,
        ):
            with self.assertRaises(OPS.CliError) as raised:
                OPS.command_release_freeze(
                    Namespace(
                        db=str(self.db),
                        release_id="test-release",
                        qa_plan=str(self.qa_plan_artifact),
                    )
                )
        self.assertEqual(
            raised.exception.error_code,
            "release_semantic_cross_binding_invalid",
        )

    def test_retired_draft_does_not_require_pre_freeze_qa_plan(self):
        draft_manifest = self.write_semantic_release_manifest(
            "retired-draft-release"
        )
        OPS.command_release_create(
            Namespace(db=str(self.db), manifest=str(draft_manifest))
        )

        retired = OPS.command_release_retire(
            Namespace(db=str(self.db), release_id="retired-draft-release")
        )
        diff = OPS.command_release_diff(
            Namespace(db=str(self.db), release_id="retired-draft-release")
        )
        verified = OPS.command_release_verify(
            Namespace(db=str(self.db), release_id="retired-draft-release")
        )

        self.assertEqual(retired["state"], "retired")
        self.assertTrue(diff["passed"])
        self.assertEqual(diff["drift"], [])
        self.assertTrue(verified["passed"])
        self.assertIsNone(verified["operational_qa_plan"])

    def test_draft_release_binding_amendment_is_scoped_and_audited(self):
        draft_binding = self.root / "draft-binding.yaml"
        draft_binding.write_text("value: first\n", encoding="utf-8")
        draft_manifest = self.write_semantic_release_manifest("draft-amend-release")
        draft_payload = yaml.safe_load(draft_manifest.read_text(encoding="utf-8"))
        draft_payload["bindings"].append(
            {
                "name": "draft_binding",
                "path": draft_binding.name,
                "sha256": OPS.digest(draft_binding),
            }
        )
        draft_manifest.write_text(
            yaml.safe_dump(draft_payload, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        OPS.command_release_create(
            Namespace(db=str(self.db), manifest=str(draft_manifest))
        )
        draft_binding.write_text("value: second\n", encoding="utf-8")
        manifest = yaml.safe_load(draft_manifest.read_text(encoding="utf-8"))
        next(item for item in manifest["bindings"] if item["name"] == "draft_binding")[
            "sha256"
        ] = OPS.digest(draft_binding)
        draft_manifest.write_text(
            yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )

        amended = OPS.command_release_amend_draft_bindings(
            Namespace(
                db=str(self.db),
                release_id="draft-amend-release",
                manifest=str(draft_manifest),
                allow_binding=["draft_binding"],
            )
        )
        verified = OPS.command_release_verify(
            Namespace(db=str(self.db), release_id="draft-amend-release")
        )
        self.assertFalse(amended["idempotent_replay"])
        self.assertEqual(amended["amended_binding_names"], ["draft_binding"])
        self.assertTrue(verified["passed"])
        with OPS.connect(self.db) as connection:
            event = connection.execute(
                "SELECT event_type FROM runtime_events WHERE event_id=?",
                (amended["event_id"],),
            ).fetchone()
        self.assertEqual(event["event_type"], "release.draft_bindings_amended")

    def test_draft_release_can_rebind_only_its_exact_runtime_image(self):
        release_id = "draft-runtime-image-rebind"
        manifest_path = self.write_semantic_release_manifest(release_id)
        manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
        manifest["runtime"] = {
            "simulation": True,
            "live_effect": "none",
            "exact_image_digest": "sha256:" + "1" * 64,
        }
        manifest_path.write_text(
            yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        OPS.command_release_create(
            Namespace(db=str(self.db), manifest=str(manifest_path))
        )
        previous_manifest = manifest_path.with_suffix(".previous.yaml")
        previous_manifest.write_bytes(manifest_path.read_bytes())

        manifest["runtime"]["exact_image_digest"] = (
            "sha256:" + "2" * 64
        )
        manifest_path.write_text(
            yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        amended = OPS.command_release_amend_draft_bindings(
            Namespace(
                db=str(self.db),
                release_id=release_id,
                manifest=str(manifest_path),
                previous_manifest=str(previous_manifest),
                allow_binding=[],
                allow_runtime_image=True,
            )
        )

        self.assertFalse(amended["idempotent_replay"])
        self.assertEqual(amended["amended_binding_names"], [])
        self.assertTrue(amended["runtime_image_amended"])
        self.assertTrue(
            OPS.command_release_verify(
                Namespace(db=str(self.db), release_id=release_id)
            )["passed"]
        )

    def test_draft_release_binding_amendment_rejects_unscoped_and_retired_release(self):
        draft_binding = self.root / "scoped-draft-binding.yaml"
        draft_binding.write_text("value: first\n", encoding="utf-8")
        draft_manifest = self.write_semantic_release_manifest("scoped-draft-release")
        draft_payload = yaml.safe_load(draft_manifest.read_text(encoding="utf-8"))
        draft_payload["bindings"].append(
            {
                "name": "scoped_draft_binding",
                "path": draft_binding.name,
                "sha256": OPS.digest(draft_binding),
            }
        )
        draft_manifest.write_text(
            yaml.safe_dump(draft_payload, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        OPS.command_release_create(
            Namespace(db=str(self.db), manifest=str(draft_manifest))
        )
        draft_binding.write_text("value: second\n", encoding="utf-8")
        manifest = yaml.safe_load(draft_manifest.read_text(encoding="utf-8"))
        next(
            item
            for item in manifest["bindings"]
            if item["name"] == "scoped_draft_binding"
        )["sha256"] = OPS.digest(draft_binding)
        draft_manifest.write_text(
            yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        with self.assertRaises(OPS.CliError) as raised:
            OPS.command_release_amend_draft_bindings(
                Namespace(
                    db=str(self.db),
                    release_id="scoped-draft-release",
                    manifest=str(draft_manifest),
                    allow_binding=["not_the_changed_binding"],
                )
            )
        self.assertEqual(
            raised.exception.error_code, "draft_release_amendment_scope_rejected"
        )
        OPS.command_release_retire(
            Namespace(db=str(self.db), release_id="scoped-draft-release")
        )
        with self.assertRaises(OPS.CliError) as raised:
            OPS.command_release_amend_draft_bindings(
                Namespace(
                    db=str(self.db),
                    release_id="scoped-draft-release",
                    manifest=str(draft_manifest),
                    allow_binding=["scoped_draft_binding"],
                )
            )
        self.assertEqual(
            raised.exception.error_code, "draft_release_amendment_not_permitted"
        )

    def test_claim_is_atomic_and_duplicate_is_rejected(self):
        cycle_id = self.open_cycle()["cycle_id"]
        arguments = Namespace(
            db=str(self.db),
            cycle_id=cycle_id,
            schedule_id="day",
            attempt=1,
            scheduled_at="2026-07-30T08:15:00+08:00",
            claimant="test-agent",
            lease_seconds=300,
            at="2026-07-30T08:15:00+08:00",
        )
        outcomes = []

        def claim():
            try:
                OPS.command_schedule_claim(arguments)
                outcomes.append("won")
            except OPS.CliError as exc:
                outcomes.append(exc.error_code)

        threads = [threading.Thread(target=claim) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertCountEqual(outcomes, ["won", "schedule_claim_conflict"])

    def test_canary_activation_accepts_verified_report_preflight_schema(self):
        preflight = self.root / "operational-preflight.json"
        preflight.write_text(
            json.dumps(
                {
                    "operational_preflight_result_schema_version": 1,
                    "target": "offline_release",
                    "decision": "offline_release_ready",
                    "offline_verified": True,
                    "manifest": {"release_id": "test-release"},
                    "release_decision": {
                        "path": "workspace/decisions/test.md",
                        "sha256": "a" * 64,
                    },
                }
            ),
            encoding="utf-8",
        )
        configuration = self.root / "configuration.json"
        configuration.write_text(
            json.dumps({"status": "verified"}),
            encoding="utf-8",
        )
        qa_decision = self.write_qa_decision()
        result = OPS.command_release_activate_canary(
            Namespace(
                db=str(self.db),
                release_id="test-release",
                preflight=str(preflight),
                configuration_evidence=[str(configuration)],
                qa_decision=str(qa_decision),
            )
        )
        self.assertEqual(result["state"], "canary")
        self.assertEqual(result["live_effect"], "none")
        verified = OPS.command_release_verify(
            Namespace(db=str(self.db), release_id="test-release")
        )
        self.assertEqual(
            verified["operational_qa_decisions"][0]["decision_target"],
            "canary_entry",
        )
        self.assertEqual(
            verified["operational_qa_decisions"][0]["decision_path"],
            qa_decision.relative_to(self.root).as_posix(),
        )
    def test_canary_activation_rejects_failed_unknown_tampered_and_cross_release_qa(self):
        preflight = self.root / "operational-preflight.json"
        preflight.write_text(
            json.dumps(
                {
                    "operational_preflight_result_schema_version": 1,
                    "target": "offline_release",
                    "decision": "offline_release_ready",
                    "offline_verified": True,
                    "manifest": {"release_id": "test-release"},
                    "release_decision": {
                        "path": "workspace/decisions/test.md",
                        "sha256": "a" * 64,
                    },
                }
            ),
            encoding="utf-8",
        )
        configuration = self.root / "configuration.json"
        configuration.write_text(json.dumps({"status": "verified"}), encoding="utf-8")
        for decision in (
            self.write_qa_decision(result="failed"),
            self.write_qa_decision(result="unknown"),
            self.write_qa_decision(release_id="other-release"),
        ):
            with self.assertRaises(OPS.CliError):
                OPS.command_release_activate_canary(
                    Namespace(
                        db=str(self.db),
                        release_id="test-release",
                        preflight=str(preflight),
                        configuration_evidence=[str(configuration)],
                        qa_decision=str(decision),
                    )
                )
        passed = self.write_qa_decision()
        evidence_path = next((self.root / "qa-evidence" / "canary_entry").glob("*.json"))
        evidence_path.write_text('{"created_at":"2026-07-29T01:00:00+08:00","status":"tampered"}', encoding="utf-8")
        with self.assertRaises(OPS.CliError) as raised:
            OPS.command_release_activate_canary(
                Namespace(
                    db=str(self.db),
                    release_id="test-release",
                    preflight=str(preflight),
                    configuration_evidence=[str(configuration)],
                    qa_decision=str(passed),
                )
            )
        self.assertIn(
            raised.exception.error_code,
            {"operational_qa_reference_drift", "operational_qa_decision_rejected"},
        )

    def test_final_qa_decision_requires_semantic_post_runtime_paused_evidence(self):
        false_criterion = self.write_qa_decision(
            post_runtime_paused_observation_verified=False
        )
        with self.assertRaises(OPS.CliError) as criterion_raised:
            OPS.validate_qa_decision_artifact(
                str(false_criterion),
                expected_release_id="test-release",
                expected_target="canary_entry",
            )
        self.assertEqual(
            criterion_raised.exception.error_code,
            "operational_qa_decision_rejected",
        )

        invalid_semantics = self.write_qa_decision(
            post_runtime_paused_observation_verified=True,
            post_runtime_evidence_valid=False,
        )
        with self.assertRaises(OPS.CliError) as semantic_raised:
            OPS.validate_qa_decision_artifact(
                str(invalid_semantics),
                expected_release_id="test-release",
                expected_target="canary_entry",
            )
        self.assertEqual(
            semantic_raised.exception.error_code,
            "operational_qa_decision_rejected",
        )

        bom_decision = self.write_qa_decision()
        decision_document = json.loads(
            bom_decision.read_text(encoding="utf-8")
        )
        result_path = self.root / decision_document["source_result"]["path"]
        result_document = yaml.safe_load(result_path.read_text(encoding="utf-8"))
        formal_result = next(
            item
            for item in result_document["scenario_results"]
            if item["scenario_id"] == OPS.FORMAL_RUNTIME_SCENARIO_ID
        )
        post_reference = next(
            item
            for item in formal_result["evidence"]
            if item["type"] == "automation_config_inspection"
        )
        post_path = self.root / post_reference["path"]
        post_path.write_bytes(b"\xef\xbb\xbf" + post_path.read_bytes())
        with self.assertRaises(OPS.CliError) as bom_raised:
            OPS.validate_qa_decision_artifact(
                str(bom_decision),
                expected_release_id="test-release",
                expected_target="canary_entry",
            )
        self.assertEqual(
            bom_raised.exception.error_code,
            "operational_qa_decision_rejected",
        )

    def test_final_qa_decision_rejects_rebound_pre_trigger_snapshot_as_post(self):
        decision_path = self.write_qa_decision(
            post_runtime_reuses_pre_trigger_snapshot=True,
        )
        decision = json.loads(decision_path.read_text(encoding="utf-8"))
        source_path = self.root / decision["source_result"]["path"]
        self.assertEqual(decision["source_result"]["sha256"], OPS.digest(source_path))
        source = yaml.safe_load(source_path.read_text(encoding="utf-8"))
        formal_source = next(
            item
            for item in source["scenario_results"]
            if item["scenario_id"] == OPS.FORMAL_RUNTIME_SCENARIO_ID
        )
        post_reference = next(
            item
            for item in formal_source["evidence"]
            if item["type"] == "automation_config_inspection"
        )
        post_path = self.root / post_reference["path"]
        self.assertEqual(post_reference["sha256"], OPS.digest(post_path))
        formal_decision = next(
            item
            for item in decision["scenario_results"]
            if item["scenario_id"] == OPS.FORMAL_RUNTIME_SCENARIO_ID
        )
        self.assertIn(post_reference, formal_decision["evidence"])
        self.assertIn(post_reference, decision["evidence"])
        post = json.loads(post_path.read_text(encoding="utf-8"))
        pre = json.loads(self.qa_config_observation.read_text(encoding="utf-8"))
        self.assertEqual(
            post["configuration"]["sha256"],
            pre["configuration"]["sha256"],
        )
        expected_id = "operational-qa-decision-" + OPS.digest_bytes(
            (
                f"{OPS.digest(self.qa_plan_artifact)}|"
                f"{OPS.digest(source_path)}|canary_entry"
            ).encode("utf-8")
        )[:20]
        self.assertEqual(decision["qa_decision_id"], expected_id)
        self.assertEqual(decision_path.name, f"{expected_id}.json")
        with self.assertRaises(OPS.CliError) as raised:
            OPS.validate_qa_decision_artifact(
                str(decision_path),
                expected_release_id="test-release",
                expected_target="canary_entry",
            )
        self.assertEqual(
            raised.exception.error_code,
            "operational_qa_decision_rejected",
        )

    def test_qa_decision_snapshot_hash_matches_the_parsed_bytes(self):
        decision_path = self.write_qa_decision()
        original_bytes = decision_path.read_bytes()
        replacement = json.loads(original_bytes.decode("utf-8"))
        replacement["result"] = "failed"
        replacement_bytes = (
            json.dumps(replacement, ensure_ascii=False, indent=2, sort_keys=True)
            + "\n"
        ).encode("utf-8")
        original_read_bytes = Path.read_bytes
        mutated = False

        def mutate_decision_after_snapshot(path_self):
            nonlocal mutated
            encoded = original_read_bytes(path_self)
            if path_self.resolve() == decision_path.resolve() and not mutated:
                mutated = True
                path_self.write_bytes(replacement_bytes)
            return encoded

        with patch.object(Path, "read_bytes", new=mutate_decision_after_snapshot):
            artifact, _, checksum = OPS.validate_qa_decision_artifact(
                str(decision_path),
                expected_release_id="test-release",
                expected_target="canary_entry",
            )
        self.assertTrue(mutated)
        self.assertEqual(artifact["result"], "passed")
        self.assertEqual(checksum, OPS.digest_bytes(original_bytes))
        self.assertNotEqual(checksum, OPS.digest(decision_path))

    def test_frozen_release_rejects_qa_plan_backfill(self):
        source = yaml.safe_load(self.qa_plan_source.read_text(encoding="utf-8"))
        source["qa_plan_id"] = "replacement-plan"
        replacement_source = self.root / "replacement-plan.yaml"
        replacement_source.write_text(
            yaml.safe_dump(source, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        source_hash = OPS.digest(replacement_source)
        replacement = json.loads(self.qa_plan_artifact.read_text(encoding="utf-8"))
        replacement_id = f"operational-qa-plan-{source_hash[:20]}"
        replacement["qa_plan_artifact_id"] = replacement_id
        replacement["qa_plan_id"] = "replacement-plan"
        replacement["source_plan"] = {
            "path": replacement_source.name,
            "sha256": source_hash,
        }
        replacement["plan_snapshot"] = source
        replacement_path = (
            OPS.OPERATIONAL_QA_PLAN_ROOT / f"{replacement_id}.json"
        )
        replacement_path.write_text(
            json.dumps(replacement, ensure_ascii=False, indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
        with self.assertRaises(OPS.CliError) as raised:
            OPS.command_release_freeze(
                Namespace(
                    db=str(self.db),
                    release_id="test-release",
                    qa_plan=str(replacement_path),
                )
            )
        self.assertEqual(
            raised.exception.error_code,
            "operational_qa_plan_backfill_rejected",
        )

    def test_three_canary_cycles_do_not_auto_promote_and_require_operational_ready_qa(self):
        preflight = self.root / "operational-preflight.json"
        preflight.write_text(
            json.dumps(
                {
                    "operational_preflight_result_schema_version": 1,
                    "target": "offline_release",
                    "decision": "offline_release_ready",
                    "offline_verified": True,
                    "manifest": {"release_id": "test-release"},
                    "release_decision": {
                        "path": "workspace/decisions/test.md",
                        "sha256": "a" * 64,
                    },
                }
            ),
            encoding="utf-8",
        )
        configuration = self.root / "configuration.json"
        configuration.write_text(json.dumps({"status": "verified"}), encoding="utf-8")
        OPS.command_release_activate_canary(
            Namespace(
                db=str(self.db),
                release_id="test-release",
                preflight=str(preflight),
                configuration_evidence=[str(configuration)],
                qa_decision=str(self.write_qa_decision()),
            )
        )
        last_finalize = None
        for trading_date in ("2026-07-27", "2026-07-28", "2026-07-29"):
            cycle_id = self.open_cycle(
                trading_date,
                rehearsal=False,
            )["cycle_id"]
            self.claim_and_terminal(
                cycle_id, "day", f"{trading_date}T08:15:00+08:00"
            )
            self.claim_and_terminal(
                cycle_id, "night", f"{trading_date}T15:00:00+08:00"
            )
            next_day = (
                datetime.fromisoformat(f"{trading_date}T05:00:00+08:00")
                + timedelta(days=1)
            ).date().isoformat()
            self.claim_and_terminal(
                cycle_id, "cross", f"{next_day}T05:00:00+08:00"
            )
            OPS.command_cycle_readiness(
                Namespace(
                    db=str(self.db),
                    cycle_id=cycle_id,
                    contract=str(self.contract),
                    required=["day", "night", "cross"],
                )
            )
            for state in ("transaction_safe", "governance_pending", "completed"):
                last_finalize = OPS.command_cycle_finalize(
                    Namespace(
                        db=str(self.db),
                        cycle_id=cycle_id,
                        state=state,
                        reason=None,
                        at=f"{next_day}T05:10:00+08:00",
                    )
                )
        self.assertIsNotNone(last_finalize)
        self.assertFalse(last_finalize["release_promoted"])
        self.assertTrue(last_finalize["operational_ready_candidate"])
        with closing(sqlite3.connect(self.db)) as connection:
            state = connection.execute(
                "SELECT state FROM releases WHERE release_id='test-release'"
            ).fetchone()[0]
        self.assertEqual(state, "canary")
        promoted = OPS.command_release_promote_operational_ready(
            Namespace(
                db=str(self.db),
                release_id="test-release",
                qa_decision=str(
                    self.write_qa_decision(target="operational_ready")
                ),
            )
        )
        self.assertEqual(promoted["state"], "operational_ready")
        self.assertEqual(len(promoted["qualifying_trading_dates"]), 3)

    def test_lease_expiry_is_persisted_and_retry_requires_expired_attempt(self):
        cycle_id = self.open_cycle()["cycle_id"]
        claim = OPS.command_schedule_claim(
            Namespace(
                db=str(self.db),
                cycle_id=cycle_id,
                schedule_id="day",
                attempt=1,
                scheduled_at="2026-07-30T08:15:00+08:00",
                claimant="test-agent",
                lease_seconds=30,
                at="2026-07-30T08:15:00+08:00",
            )
        )
        with self.assertRaises(OPS.CliError) as raised:
            OPS.command_schedule_heartbeat(
                Namespace(
                    db=str(self.db),
                    cycle_id=cycle_id,
                    schedule_id="day",
                    attempt=1,
                    claim_token=claim["claim_token"],
                    lease_seconds=30,
                    at="2026-07-30T08:16:00+08:00",
                )
            )
        self.assertEqual(raised.exception.error_code, "lease_expired")
        status = OPS.command_cycle_status(Namespace(db=str(self.db), cycle_id=cycle_id))
        self.assertEqual(status["schedules"][0]["state"], "expired")
        retry = OPS.command_schedule_claim(
            Namespace(
                db=str(self.db),
                cycle_id=cycle_id,
                schedule_id="day",
                attempt=2,
                scheduled_at="2026-07-30T08:18:00+08:00",
                claimant="test-agent",
                lease_seconds=30,
                at="2026-07-30T08:18:00+08:00",
            )
        )
        self.assertEqual(retry["attempt"], 2)

    def test_complete_rehearsal_cycle_readiness_and_state_machine(self):
        cycle_id = self.open_cycle()["cycle_id"]
        self.claim_and_terminal(cycle_id, "day", "2026-07-30T08:15:00+08:00")
        self.claim_and_terminal(cycle_id, "night", "2026-07-30T15:00:00+08:00")
        self.claim_and_terminal(cycle_id, "cross", "2026-07-31T05:00:00+08:00")
        readiness = OPS.command_cycle_readiness(
            Namespace(
                db=str(self.db),
                cycle_id=cycle_id,
                contract=str(self.contract),
                required=["day", "night", "cross"],
            )
        )
        self.assertEqual(readiness["decision"], "operational_ready")
        self.assertFalse(readiness["canary_eligible"])
        for state in ["transaction_safe", "governance_pending", "completed"]:
            result = OPS.command_cycle_finalize(
                Namespace(
                    db=str(self.db),
                    cycle_id=cycle_id,
                    state=state,
                    reason=None,
                    at="2026-07-31T05:20:00+08:00",
                )
            )
            self.assertEqual(result["state"], state)
        self.assertFalse(result["canary_eligible"])
        self.assertFalse(result["release_promoted"])

    def test_watchdog_detects_without_trading_authority(self):
        cycle_id = self.open_cycle()["cycle_id"]
        result = OPS.command_schedule_watchdog(
            Namespace(
                db=str(self.db),
                release_id="test-release",
                cycle_id=cycle_id,
                contract=str(self.contract),
                at="2026-07-31T06:00:00+08:00",
            )
        )
        self.assertEqual(len(result["new_alerts"]), 3)
        self.assertFalse(result["investment_agent_started"])
        self.assertFalse(result["risk_access"])
        self.assertFalse(result["broker_access"])
        self.assertFalse(result["secret_access"])
        self.assertFalse(result["new_risk"])

    def test_watchdog_detects_missing_cycle_without_starting_investment_agent(self):
        result = OPS.command_schedule_watchdog(
            Namespace(
                db=str(self.db),
                release_id="test-release",
                cycle_id=None,
                contract=str(self.contract),
                at="2026-07-30T08:30:01+08:00",
            )
        )
        self.assertEqual(result["cycles_scanned"], 0)
        self.assertEqual(len(result["observations"]), 1)
        self.assertEqual(result["observations"][0]["code"], "cycle_not_created")
        self.assertEqual(len(result["new_alerts"]), 1)
        self.assertFalse(result["investment_agent_started"])
        self.assertFalse(result["risk_access"])
        self.assertFalse(result["broker_access"])
        self.assertFalse(result["secret_access"])
        self.assertFalse(result["new_risk"])

        replay = OPS.command_schedule_watchdog(
            Namespace(
                db=str(self.db),
                release_id="test-release",
                cycle_id=None,
                contract=str(self.contract),
                at="2026-07-30T08:31:00+08:00",
            )
        )
        self.assertEqual(len(replay["observations"]), 1)
        self.assertEqual(replay["new_alerts"], [])

    def test_unsupported_partial_fill_state_is_fail_closed_for_readiness(self):
        cycle_id = self.open_cycle()["cycle_id"]
        claim = OPS.command_schedule_claim(
            Namespace(
                db=str(self.db),
                cycle_id=cycle_id,
                schedule_id="day",
                attempt=1,
                scheduled_at="2026-07-30T08:15:00+08:00",
                claimant="test-agent",
                lease_seconds=300,
                at="2026-07-30T08:15:00+08:00",
            )
        )
        OPS.command_schedule_terminal(
            Namespace(
                db=str(self.db),
                cycle_id=cycle_id,
                schedule_id="day",
                attempt=1,
                claim_token=claim["claim_token"],
                outcome="failed_closed",
                transaction_state="unsafe_or_unknown",
                governance_state="async_pending",
                artifact=None,
                at="2026-07-30T08:16:00+08:00",
            )
        )
        with self.assertRaises(OPS.CliError) as raised:
            OPS.command_cycle_readiness(
                Namespace(
                    db=str(self.db),
                    cycle_id=cycle_id,
                    contract=str(self.contract),
                    required=["day"],
                )
            )
        self.assertEqual(raised.exception.error_code, "cycle_not_ready")

    def test_export_verify_and_rebuild_reproduces_state(self):
        cycle_id = self.open_cycle()["cycle_id"]
        self.claim_and_terminal(cycle_id, "day", "2026-07-30T08:15:00+08:00")
        evidence_root = self.root / "export"
        exported = OPS.command_evidence_export(
            Namespace(db=str(self.db), output_root=str(evidence_root))
        )
        self.assertGreater(exported["exported_count"], 0)
        verified = OPS.command_evidence_verify(
            Namespace(evidence_root=str(evidence_root))
        )
        self.assertTrue(verified["passed"])
        rebuilt = self.root / "rebuilt.sqlite3"
        result = OPS.command_evidence_rebuild(
            Namespace(evidence_root=str(evidence_root), target_db=str(rebuilt))
        )
        self.assertTrue(result["passed"])
        source_status = OPS.command_cycle_status(
            Namespace(db=str(self.db), cycle_id=cycle_id)
        )
        rebuilt_status = OPS.command_cycle_status(
            Namespace(db=str(rebuilt), cycle_id=cycle_id)
        )
        self.assertEqual(source_status["cycle"], rebuilt_status["cycle"])
        self.assertEqual(source_status["schedules"], rebuilt_status["schedules"])

    def test_complete_chain_export_replays_already_exported_events(self):
        cycle_id = self.open_cycle()["cycle_id"]
        self.claim_and_terminal(cycle_id, "day", "2026-07-30T08:15:00+08:00")
        first_root = self.root / "first-export"
        first = OPS.command_evidence_export(
            Namespace(
                db=str(self.db),
                output_root=str(first_root),
                complete_chain=False,
            )
        )
        complete_root = self.root / "complete-export"
        complete = OPS.command_evidence_export(
            Namespace(
                db=str(self.db),
                output_root=str(complete_root),
                complete_chain=True,
            )
        )
        self.assertEqual(complete["mode"], "complete_chain")
        self.assertEqual(complete["exported_count"], first["exported_count"])
        verified = OPS.command_evidence_verify(
            Namespace(evidence_root=str(complete_root))
        )
        self.assertTrue(verified["passed"])
        self.assertEqual(verified["event_count"], first["exported_count"])
        rebuilt = self.root / "complete-rebuilt.sqlite3"
        result = OPS.command_evidence_rebuild(
            Namespace(evidence_root=str(complete_root), target_db=str(rebuilt))
        )
        self.assertTrue(result["passed"])
        source_status = OPS.command_cycle_status(
            Namespace(db=str(self.db), cycle_id=cycle_id)
        )
        rebuilt_status = OPS.command_cycle_status(
            Namespace(db=str(rebuilt), cycle_id=cycle_id)
        )
        self.assertEqual(source_status["cycle"], rebuilt_status["cycle"])
        self.assertEqual(source_status["schedules"], rebuilt_status["schedules"])

    def test_runtime_events_are_append_only(self):
        self.open_cycle()
        with closing(sqlite3.connect(self.db)) as connection:
            with self.assertRaises(sqlite3.DatabaseError):
                connection.execute("DELETE FROM runtime_events")

    def test_ops_preflight_rejects_shared_or_missing_trace(self):
        trace = self.root / "trace.json"
        trace.write_text(
            json.dumps(
                {
                    "runtime_replay_trace_schema_version": 1,
                    "scenario_id": "day-cash",
                    "decision": "passed",
                }
            ),
            encoding="utf-8",
        )
        manifest = self.root / "preflight.yaml"
        manifest.write_text(
            yaml.safe_dump(
                {
                    "ops_preflight_manifest_schema_version": 1,
                    "release_id": "test-release",
                    "required_scenarios": ["day-cash", "night-cash"],
                    "scenarios": [
                        {
                            "scenario_id": "day-cash",
                            "trace_path": "trace.json",
                            "trace_sha256": OPS.digest(trace),
                        },
                        {
                            "scenario_id": "night-cash",
                            "trace_path": "trace.json",
                            "trace_sha256": OPS.digest(trace),
                        },
                    ],
                }
            ),
            encoding="utf-8",
        )
        with self.assertRaises(OPS.CliError) as raised:
            OPS.command_preflight_run(Namespace(manifest=str(manifest)))
        self.assertEqual(raised.exception.error_code, "ops_preflight_blocked")

    def test_ops_preflight_rerun_preserves_result_and_creates_fresh_receipt(self):
        traces = []
        for scenario_id in ("day-cash", "night-cash"):
            trace = self.root / f"{scenario_id}.json"
            trace.write_text(
                json.dumps(
                    {
                        "runtime_replay_trace_schema_version": 1,
                        "scenario_id": scenario_id,
                        "decision": "passed",
                    }
                ),
                encoding="utf-8",
            )
            traces.append((scenario_id, trace))
        manifest = self.root / "preflight-rerun.yaml"
        manifest.write_text(
            yaml.safe_dump(
                {
                    "ops_preflight_manifest_schema_version": 1,
                    "release_id": "test-release",
                    "required_scenarios": [item[0] for item in traces],
                    "scenarios": [
                        {
                            "scenario_id": scenario_id,
                            "trace_path": str(trace),
                            "trace_sha256": OPS.digest(trace),
                        }
                        for scenario_id, trace in traces
                    ],
                }
            ),
            encoding="utf-8",
        )
        with patch.object(
            OPS,
            "now",
            side_effect=(
                "2026-07-31T12:00:00+08:00",
                "2026-07-31T12:05:00+08:00",
            ),
        ):
            first = OPS.command_preflight_run(Namespace(manifest=str(manifest)))
            replay = OPS.command_preflight_run(Namespace(manifest=str(manifest)))
        self.assertFalse(first["idempotent_replay"])
        self.assertTrue(replay["idempotent_replay"])
        self.assertEqual(first["artifact"], replay["artifact"])
        self.assertEqual(first["sha256"], replay["sha256"])
        self.assertNotEqual(
            first["execution_receipt"]["path"],
            replay["execution_receipt"]["path"],
        )
        first_receipt = OPS.load_document(
            self.root / first["execution_receipt"]["path"],
            "First Receipt",
        )
        replay_receipt = OPS.load_document(
            self.root / replay["execution_receipt"]["path"],
            "Replay Receipt",
        )
        self.assertEqual(first_receipt["created_at"], "2026-07-31T12:00:00+08:00")
        self.assertEqual(replay_receipt["created_at"], "2026-07-31T12:05:00+08:00")
        self.assertEqual(first_receipt["result"], replay_receipt["result"])

    def test_ops_preflight_run_uses_single_manifest_trace_and_result_snapshots(self):
        trace = self.root / "preflight-single-snapshot-trace.json"
        trace_document = {
            "runtime_replay_trace_schema_version": 1,
            "scenario_id": "single-snapshot",
            "decision": "passed",
        }
        trace.write_text(
            json.dumps(trace_document, ensure_ascii=False),
            encoding="utf-8",
        )
        trace_hash = OPS.digest(trace)
        manifest = self.root / "preflight-single-snapshot.yaml"
        manifest_document = {
            "ops_preflight_manifest_schema_version": 1,
            "release_id": "test-release",
            "required_scenarios": ["single-snapshot"],
            "scenarios": [
                {
                    "scenario_id": "single-snapshot",
                    "trace_path": trace.relative_to(self.root).as_posix(),
                    "trace_sha256": trace_hash,
                }
            ],
        }
        manifest.write_text(
            yaml.safe_dump(manifest_document, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        manifest_hash = OPS.digest(manifest)
        first = OPS.command_preflight_run(Namespace(manifest=str(manifest)))
        result_path = self.root / first["artifact"]

        replacement_trace = {
            **trace_document,
            "scenario_id": "replacement-scenario",
            "decision": "failed",
        }
        replacement_trace_bytes = json.dumps(
            replacement_trace,
            ensure_ascii=False,
        ).encode("utf-8")
        replacement_manifest = {
            **manifest_document,
            "release_id": "replacement-release",
            "required_scenarios": ["replacement-scenario"],
        }
        replacement_manifest_bytes = yaml.safe_dump(
            replacement_manifest,
            allow_unicode=True,
            sort_keys=False,
        ).encode("utf-8")
        original_snapshot = OPS.load_document_snapshot
        snapshot_counts = {}

        def replace_after_snapshot(path, label):
            resolved = path.resolve()
            document, encoded, checksum = original_snapshot(path, label)
            snapshot_counts[resolved] = snapshot_counts.get(resolved, 0) + 1
            if resolved == manifest.resolve():
                manifest.write_bytes(replacement_manifest_bytes)
            elif resolved == trace.resolve():
                trace.write_bytes(replacement_trace_bytes)
            return document, encoded, checksum

        with patch.object(
            OPS,
            "load_document_snapshot",
            side_effect=replace_after_snapshot,
        ):
            replay = OPS.command_preflight_run(Namespace(manifest=str(manifest)))

        self.assertTrue(replay["idempotent_replay"])
        self.assertEqual(snapshot_counts[manifest.resolve()], 1)
        self.assertEqual(snapshot_counts[trace.resolve()], 1)
        self.assertEqual(snapshot_counts[result_path.resolve()], 1)
        result = json.loads(result_path.read_text(encoding="utf-8"))
        self.assertEqual(
            result["result_id"],
            f"ops-preflight-test-release-{manifest_hash[:12]}",
        )
        self.assertEqual(result["manifest"]["sha256"], manifest_hash)
        receipt = OPS.load_document(
            self.root / replay["execution_receipt"]["path"],
            "Preflight Replay Receipt",
        )
        self.assertEqual(receipt["manifest"]["sha256"], manifest_hash)
        self.assertEqual(manifest.read_bytes(), replacement_manifest_bytes)
        self.assertEqual(trace.read_bytes(), replacement_trace_bytes)

    def test_preflight_build_rejects_scenario_drift_and_trace_identity_mismatch(self):
        automation = OPS.AUTOMATION_ROOT / "preflight-source-automation"
        automation.mkdir(parents=True)
        config = automation / "automation.toml"
        config.write_text(
            'prompt = "preflight source snapshot"\n',
            encoding="utf-8",
        )
        scenario = self.root / "preflight-source-scenario.yaml"
        scenario_document = {
            "runtime_replay_scenario_schema_version": 1,
            "scenario_id": "source-snapshot",
            "automation_prompt_bindings": [
                {
                    "automation_id": "preflight-source-automation",
                    "config_sha256": OPS.digest(config),
                    "required_prompt_fragment": "preflight source snapshot",
                }
            ],
            "steps": [
                {
                    "id": "source-snapshot-step",
                    "type": "unittest",
                    "args": ["tools.example.tests.ExampleTests.test_pass"],
                    "expected_exit": 0,
                }
            ],
        }

        def write_scenario(document):
            scenario.write_text(
                yaml.safe_dump(document, allow_unicode=True, sort_keys=False),
                encoding="utf-8",
            )

        write_scenario(scenario_document)
        original_replay = OPS.command_replay_cycle

        def drift_before_replay(arguments):
            write_scenario({**scenario_document, "scenario_id": "drifted-source"})
            return original_replay(arguments)

        drift_output = (
            self.root
            / "workspace"
            / "release-preflight"
            / "ops-manifests"
            / "drift.yaml"
        )
        with patch.object(
            OPS,
            "command_replay_cycle",
            side_effect=drift_before_replay,
        ):
            with self.assertRaises(OPS.CliError) as drift_raised:
                OPS.command_preflight_build(
                    Namespace(
                        release_id="drift-release",
                        output=str(drift_output),
                        scenario=[str(scenario)],
                    )
                )
        self.assertEqual(
            drift_raised.exception.error_code,
            "replay_scenario_source_drift",
        )
        self.assertFalse(drift_output.exists())

        write_scenario(scenario_document)

        def mismatched_trace(arguments):
            trace = self.root / "preflight-mismatched-trace.json"
            trace_document = {
                "runtime_replay_trace_schema_version": 1,
                "scenario_id": "different-scenario",
                "scenario": {
                    "path": scenario.relative_to(self.root).as_posix(),
                    "sha256": arguments.scenario_expected_sha256,
                },
                "decision": "passed",
            }
            trace.write_text(
                json.dumps(trace_document, ensure_ascii=False),
                encoding="utf-8",
            )
            return {
                "scenario_id": "source-snapshot",
                "decision": "passed",
                "trace": {
                    "path": trace.relative_to(self.root).as_posix(),
                    "sha256": OPS.digest(trace),
                },
            }

        mismatch_output = (
            self.root
            / "workspace"
            / "release-preflight"
            / "ops-manifests"
            / "mismatch.yaml"
        )
        with patch.object(
            OPS,
            "command_replay_cycle",
            side_effect=mismatched_trace,
        ):
            with self.assertRaises(OPS.CliError) as mismatch_raised:
                OPS.command_preflight_build(
                    Namespace(
                        release_id="mismatch-release",
                        output=str(mismatch_output),
                        scenario=[str(scenario)],
                    )
                )
        self.assertEqual(
            mismatch_raised.exception.error_code,
            "preflight_trace_evidence_integrity_failed",
        )
        self.assertFalse(mismatch_output.exists())

    def test_replay_rerun_creates_distinct_immutable_trace(self):
        automation = OPS.AUTOMATION_ROOT / "test-automation"
        automation.mkdir(parents=True)
        config = automation / "automation.toml"
        config.write_text(
            'prompt = "先執行 ops schedule claim 再工作"\n',
            encoding="utf-8",
        )
        scenario = self.root / "scenario.yaml"
        scenario.write_text(
            yaml.safe_dump(
                {
                    "runtime_replay_scenario_schema_version": 1,
                    "scenario_id": "rerun-test",
                    "automation_prompt_bindings": [
                        {
                            "automation_id": "test-automation",
                            "config_sha256": OPS.digest(config),
                            "required_prompt_fragment": "ops schedule claim",
                        }
                    ],
                    "steps": [
                        {
                            "id": "exact-test",
                            "type": "unittest",
                            "args": ["tools.example.tests.ExampleTests.test_pass"],
                            "expected_exit": 0,
                            "assert": [{"path": "status", "equals": "passed"}],
                        }
                    ],
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        completed = type(
            "Completed",
            (),
            {"returncode": 0, "stdout": "", "stderr": "OK"},
        )()
        with patch.object(OPS.subprocess, "run", return_value=completed):
            first = OPS.command_replay_cycle(
                Namespace(scenario=str(scenario), trace_output=None)
            )
            second = OPS.command_replay_cycle(
                Namespace(scenario=str(scenario), trace_output=None)
            )
        self.assertNotEqual(first["trace"]["path"], second["trace"]["path"])
        self.assertTrue((self.root / first["trace"]["path"]).is_file())
        self.assertTrue((self.root / second["trace"]["path"]).is_file())
        self.assertFalse(first["idempotent_replay"])
        self.assertFalse(second["idempotent_replay"])

    def test_replay_regression_inventory_requires_exact_versioned_counts(self):
        automation = OPS.AUTOMATION_ROOT / "inventory-automation"
        automation.mkdir(parents=True)
        config = automation / "automation.toml"
        config.write_text(
            'prompt = "執行 versioned regression inventory"\n',
            encoding="utf-8",
        )
        inventory = (
            self.root
            / "workspace"
            / "release-preflight"
            / "inventories"
            / "regression-inventory-1.0.0.yaml"
        )
        inventory.parent.mkdir(parents=True)
        inventory.write_text(
            yaml.safe_dump(
                {
                    "regression_inventory_schema_version": 1,
                    "inventory_id": "test-regression-inventory",
                    "version": "1.0.0",
                    "expected_total_test_count": 2,
                    "transition_history": [
                        {
                            "from_expected_test_count": 96,
                            "to_expected_test_count": 95,
                            "explanation": "E2E 曾被錯誤排除，後續由新版本重新納入。",
                        }
                    ],
                    "test_modules": [
                        {
                            "module": "tools.example.tests.ExampleTests.test_pass",
                            "expected_test_count": 2,
                        }
                    ],
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        scenario = self.root / "inventory-scenario.yaml"
        scenario.write_text(
            yaml.safe_dump(
                {
                    "runtime_replay_scenario_schema_version": 1,
                    "scenario_id": "inventory-test",
                    "automation_prompt_bindings": [
                        {
                            "automation_id": "inventory-automation",
                            "config_sha256": OPS.digest(config),
                            "required_prompt_fragment": "versioned regression",
                        }
                    ],
                    "regression_inventory": {
                        "path": inventory.relative_to(self.root).as_posix(),
                        "sha256": OPS.digest(inventory),
                    },
                    "steps": [
                        {
                            "id": "inventory-test-module",
                            "type": "unittest",
                            "args": ["tools.example.tests.ExampleTests.test_pass"],
                            "expected_exit": 0,
                            "assert": [{"path": "status", "equals": "passed"}],
                        }
                    ],
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        completed = type(
            "Completed",
            (),
            {
                "returncode": 0,
                "stdout": "",
                "stderr": "Ran 2 tests in 0.001s\n\nOK",
            },
        )()
        with patch.object(OPS.subprocess, "run", return_value=completed):
            result = OPS.command_replay_cycle(
                Namespace(scenario=str(scenario), trace_output=None)
            )
        trace = OPS.load_document(
            self.root / result["trace"]["path"],
            "Regression Inventory Trace",
        )
        self.assertEqual(trace["decision"], "passed")
        self.assertTrue(trace["regression_inventory"]["complete"])
        self.assertEqual(
            trace["regression_inventory"]["observed_total_test_count"], 2
        )

    def test_regression_inventory_parse_and_hash_use_one_byte_snapshot(self):
        inventory_path = self.root / "single-snapshot-regression-inventory.yaml"
        initial_document = {
            "regression_inventory_schema_version": 1,
            "inventory_id": "initial-inventory",
            "version": "1.0.0",
            "expected_total_test_count": 1,
            "transition_history": [
                {
                    "from_expected_test_count": 96,
                    "to_expected_test_count": 95,
                    "explanation": "版本化測試計數修正。",
                }
            ],
            "test_modules": [
                {
                    "module": "tools.example.tests.ExampleTests.test_pass",
                    "expected_test_count": 1,
                }
            ],
        }
        replacement_document = {
            **initial_document,
            "inventory_id": "replacement-inventory",
            "version": "9.9.9",
            "expected_total_test_count": 7,
            "test_modules": [
                {
                    "module": "tools.example.tests.ExampleTests.test_pass",
                    "expected_test_count": 7,
                }
            ],
        }
        initial_bytes = yaml.safe_dump(
            initial_document,
            allow_unicode=True,
            sort_keys=False,
        ).encode("utf-8")
        replacement_bytes = yaml.safe_dump(
            replacement_document,
            allow_unicode=True,
            sort_keys=False,
        ).encode("utf-8")
        inventory_path.write_bytes(initial_bytes)
        original_read_bytes = Path.read_bytes
        reads = 0

        def replace_after_first_snapshot(path):
            nonlocal reads
            snapshot = original_read_bytes(path)
            if path.resolve() == inventory_path.resolve():
                reads += 1
                if reads == 1:
                    inventory_path.write_bytes(replacement_bytes)
            return snapshot

        with patch.object(Path, "read_bytes", replace_after_first_snapshot):
            path, inventory, checksum, counts = OPS.validate_regression_inventory(
                {
                    "path": inventory_path.relative_to(self.root).as_posix(),
                    "sha256": OPS.digest_bytes(initial_bytes),
                }
            )
        self.assertEqual(path, inventory_path.resolve())
        self.assertEqual(reads, 1)
        self.assertEqual(checksum, OPS.digest_bytes(initial_bytes))
        self.assertEqual(inventory["inventory_id"], "initial-inventory")
        self.assertEqual(inventory["version"], "1.0.0")
        self.assertEqual(
            counts,
            {"tools.example.tests.ExampleTests.test_pass": 1},
        )
        self.assertEqual(inventory_path.read_bytes(), replacement_bytes)

    def test_qa_plan_allows_only_valid_plan_only_config_observation(self):
        plan, _, _ = OPS.validate_qa_plan_artifact(
            str(self.qa_plan_artifact),
            expected_release_id="test-release",
        )
        observation_reference = plan["bindings"][
            "automation_config_observation"
        ]
        manifest = yaml.safe_load(self.manifest.read_text(encoding="utf-8"))
        self.assertFalse(
            any(
                item.get("path") == observation_reference["path"]
                for item in manifest["bindings"]
            )
        )

        observation = json.loads(
            self.qa_config_observation.read_text(encoding="utf-8")
        )
        observation["configuration"]["status"] = "ACTIVE"
        self.qa_config_observation.write_text(
            json.dumps(observation, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        source = yaml.safe_load(self.qa_plan_source.read_text(encoding="utf-8"))
        source["bindings"]["automation_config_observation"]["sha256"] = (
            OPS.digest(self.qa_config_observation)
        )
        self.qa_plan_source.write_text(
            yaml.safe_dump(source, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        invalid_artifact = self.rewrite_qa_plan_artifact_from_source()
        with self.assertRaises(OPS.CliError) as raised:
            OPS.validate_qa_plan_artifact(
                str(invalid_artifact),
                expected_release_id="test-release",
            )
        self.assertEqual(
            raised.exception.error_code,
            "operational_qa_plan_artifact_invalid",
        )

    def test_qa_plan_rejects_schema2_semantic_gate_type_confusion(self):
        original_manifest = yaml.safe_load(
            self.manifest.read_text(encoding="utf-8")
        )
        original_source = yaml.safe_load(
            self.qa_plan_source.read_text(encoding="utf-8")
        )
        invalid_gates = {
            "missing": None,
            "disabled": {"schema_version": 1, "required": False},
            "boolean-schema": {"schema_version": True, "required": True},
            "float-schema": {"schema_version": 1.0, "required": True},
        }
        for label, invalid_gate in invalid_gates.items():
            with self.subTest(label=label):
                manifest = json.loads(json.dumps(original_manifest))
                if invalid_gate is None:
                    manifest.pop("semantic_cross_binding_validation")
                else:
                    manifest["semantic_cross_binding_validation"] = invalid_gate
                self.manifest.write_text(
                    yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False),
                    encoding="utf-8",
                )
                source = json.loads(json.dumps(original_source))
                source["release"]["manifest"]["sha256"] = OPS.digest(
                    self.manifest
                )
                self.qa_plan_source.write_text(
                    yaml.safe_dump(source, allow_unicode=True, sort_keys=False),
                    encoding="utf-8",
                )
                invalid_artifact = self.rewrite_qa_plan_artifact_from_source()
                artifact = json.loads(
                    invalid_artifact.read_text(encoding="utf-8")
                )
                artifact["release_manifest"]["sha256"] = OPS.digest(
                    self.manifest
                )
                invalid_artifact.write_text(
                    json.dumps(
                        artifact,
                        ensure_ascii=False,
                        indent=2,
                        sort_keys=True,
                    )
                    + "\n",
                    encoding="utf-8",
                )
                with self.assertRaises(OPS.CliError) as raised:
                    OPS.validate_qa_plan_artifact(
                        str(invalid_artifact),
                        expected_release_id="test-release",
                    )
                self.assertEqual(
                    raised.exception.error_code,
                    "operational_qa_plan_artifact_invalid",
                )
        self.manifest.write_text(
            yaml.safe_dump(
                original_manifest,
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        self.qa_plan_source.write_text(
            yaml.safe_dump(
                original_source,
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )

    def test_qa_plan_requires_all_prohibited_tool_effects(self):
        source = yaml.safe_load(self.qa_plan_source.read_text(encoding="utf-8"))
        source["scenarios"][0]["prohibited_effects"].remove("simulation")
        self.qa_plan_source.write_text(
            yaml.safe_dump(source, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        invalid_artifact = self.rewrite_qa_plan_artifact_from_source()
        with self.assertRaises(OPS.CliError) as raised:
            OPS.validate_qa_plan_artifact(
                str(invalid_artifact),
                expected_release_id="test-release",
            )
        self.assertEqual(
            raised.exception.error_code,
            "operational_qa_plan_artifact_invalid",
        )

    def test_qa_runtime_smoke_keeps_claim_tokens_in_memory(self):
        output_root = self.root / "workspace" / "qa" / "evidence" / "runtime-smoke"
        result = OPS.command_qa_runtime_smoke(
            Namespace(
                db=str(self.db),
                manifest=str(self.manifest),
                qa_plan=str(self.qa_plan_artifact),
                contract=str(self.contract),
                output_root=str(output_root),
                trading_date="2026-07-30",
                actor="qa-agent",
                automation_id="qa-automation",
                thread_id="qa-thread",
                runtime_identity_receipt=str(
                    self.write_runtime_identity_receipt()
                ),
            )
        )
        self.assertEqual(result["decision"], "passed")
        self.assertEqual(result["schedule_count"], 3)
        self.assertFalse(result["claim_token_persisted"])
        self.assertTrue(result["evidence_utf8_verified"])
        self.assertTrue(result["formal_runtime_identity_verified"])
        self.assertFalse(result["canary_eligible"])
        artifact_path = self.root / result["artifact"]
        artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
        self.assertTrue(artifact["exclusive_lease"]["single_winner"])
        self.assertEqual(artifact["exclusive_lease"]["duplicate_conflicts"], 3)
        self.assertFalse(
            artifact["capability_material"]["raw_claim_token_persisted"]
        )
        self.assertTrue(
            artifact["runtime_identity"]["formal_runtime_identity_verified"]
        )
        self.assertEqual(
            artifact["runtime_identity"]["automation_id"], "qa-automation"
        )
        self.assertEqual(
            artifact["runtime_identity"]["official_identifiers"]["thread_id"],
            "qa-thread",
        )
        self.assertEqual(artifact["runtime_identity"]["model"], "gpt-test")
        self.assertEqual(artifact["runtime_identity"]["reasoning_effort"], "xhigh")
        self.assertEqual(
            artifact["runtime_identity"]["sandbox"], "danger-full-access"
        )
        self.assertEqual(artifact["runtime_identity"]["windows_sandbox"], "elevated")
        self.assertEqual(artifact["runtime_identity"]["approval_policy"], "never")
        self.assertEqual(
            artifact["runtime_identity"]["prompt_sha256"],
            OPS.digest(self.qa_prompt),
        )
        self.assertEqual(
            artifact["runtime_identity"]["provider_actual_status"],
            "unavailable_from_formal_control_plane",
        )
        self.assertFalse(artifact["runtime_identity"]["single_use_enforced"])
        self.assertEqual(
            artifact["runtime_identity"]["replay_scope"],
            "exact_release_plan_scenario_thread_and_timestamp_only",
        )
        self.assertIsNone(artifact["runtime_identity"]["provider_actual_model"])
        self.assertIsNone(
            artifact["runtime_identity"]["provider_actual_reasoning_effort"]
        )
        self.assertTrue(all(artifact["runtime_identity"]["checks"].values()))
        for event_path in artifact_path.parent.joinpath("events").rglob("*.json"):
            encoded = event_path.read_bytes()
            self.assertFalse(encoded.startswith((b"\xff\xfe", b"\xfe\xff", b"\xef\xbb\xbf")))
            self.assertNotIn(b"\x00", encoded)
            json.loads(encoded.decode("utf-8"))

    def test_qa_evidence_tree_rejects_utf16_and_capability_material(self):
        evidence_root = self.root / "workspace" / "qa" / "evidence" / "encoding"
        evidence_root.mkdir(parents=True)
        utf16 = evidence_root / "utf16.json"
        utf16.write_bytes('{"status":"invalid"}'.encode("utf-16"))
        with self.assertRaises(OPS.CliError) as utf16_raised:
            OPS.validate_qa_evidence_tree(utf16.parent, capability_material=[])
        self.assertEqual(utf16_raised.exception.error_code, "qa_evidence_encoding_invalid")

        utf16.unlink()
        marker = "test-only-capability-material"
        raw_material = evidence_root / "raw-material.json"
        raw_material.write_text(
            json.dumps({"material": marker}), encoding="utf-8"
        )
        with self.assertRaises(OPS.CliError) as material_raised:
            OPS.validate_qa_evidence_tree(
                raw_material.parent,
                capability_material=[marker],
            )
        self.assertEqual(
            material_raised.exception.error_code,
            "qa_capability_material_persisted",
        )

    def test_qa_runtime_smoke_requires_valid_formal_identity_receipt(self):
        output_root = self.root / "workspace" / "qa" / "evidence" / "runtime-smoke"
        base = {
            "db": str(self.db),
            "manifest": str(self.manifest),
            "qa_plan": str(self.qa_plan_artifact),
            "contract": str(self.contract),
            "output_root": str(output_root),
            "trading_date": "2026-07-30",
            "actor": "qa-agent",
            "automation_id": "qa-automation",
            "thread_id": "qa-thread",
        }
        with self.assertRaises(OPS.CliError) as missing_raised:
            OPS.command_qa_runtime_smoke(Namespace(**base))
        self.assertEqual(
            missing_raised.exception.error_code,
            "qa_formal_runtime_identity_required",
        )

        receipt_path = self.write_runtime_identity_receipt()
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        receipt["cwd"] = str(self.root / "wrong-cwd")
        receipt_path.write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        with self.assertRaises(OPS.CliError) as drift_raised:
            OPS.command_qa_runtime_smoke(
                Namespace(**base, runtime_identity_receipt=str(receipt_path))
            )
        self.assertEqual(
            drift_raised.exception.error_code,
            "qa_formal_runtime_identity_invalid",
        )

    def test_qa_runtime_smoke_rejects_non_frozen_authoritative_release(self):
        receipt_path = self.write_runtime_identity_receipt()
        with OPS.connect(self.db) as connection, OPS.immediate(connection):
            connection.execute(
                "UPDATE releases SET state='draft' WHERE release_id='test-release'"
            )
        with self.assertRaises(OPS.CliError) as raised:
            OPS.command_qa_runtime_smoke(
                Namespace(
                    db=str(self.db),
                    manifest=str(self.manifest),
                    qa_plan=str(self.qa_plan_artifact),
                    contract=str(self.contract),
                    output_root=str(
                        self.root / "workspace" / "qa" / "evidence" / "runtime"
                    ),
                    trading_date="2026-07-30",
                    actor="qa-agent",
                    automation_id="qa-automation",
                    thread_id="qa-thread",
                    runtime_identity_receipt=str(receipt_path),
                )
            )
        self.assertEqual(
            raised.exception.error_code,
            "qa_authoritative_release_not_frozen",
        )

    def test_qa_runtime_smoke_rejects_contract_outside_frozen_release_binding(self):
        alternate_contract = self.root / "alternate-contract.yaml"
        alternate_contract.write_text(
            yaml.safe_dump(
                {
                    "automation_validation_contract_schema_version": 2,
                    "version": "alternate",
                    "runtime_release": {"release_id": "test-release"},
                    "schedules": [
                        self.schedule_definition("day", "day", "09:15", 0),
                    ],
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        with self.assertRaises(OPS.CliError) as raised:
            OPS.command_qa_runtime_smoke(
                Namespace(
                    db=str(self.db),
                    manifest=str(self.manifest),
                    qa_plan=str(self.qa_plan_artifact),
                    contract=str(alternate_contract),
                    output_root=str(
                        self.root / "workspace" / "qa" / "evidence" / "runtime"
                    ),
                    trading_date="2026-07-30",
                    actor="qa-agent",
                    automation_id="qa-automation",
                    thread_id="qa-thread",
                    runtime_identity_receipt=str(
                        self.write_runtime_identity_receipt()
                    ),
                )
            )
        self.assertEqual(
            raised.exception.error_code,
            "qa_authoritative_contract_binding_invalid",
        )

    def test_formal_runtime_identity_receipt_rejects_paused_without_activation_history(self):
        plan = json.loads(self.qa_plan_artifact.read_text(encoding="utf-8"))
        receipt_path = self.write_runtime_identity_receipt(
            configured_status="PAUSED",
            configured_status_phase="pre_repository_command",
        )
        with self.assertRaises(OPS.CliError) as raised:
            OPS.validate_formal_runtime_identity_receipt(
                str(receipt_path),
                actor="qa-agent",
                automation_id="qa-automation",
                thread_id="qa-thread",
                plan=plan,
                plan_path=self.qa_plan_artifact,
                plan_hash=OPS.digest(self.qa_plan_artifact),
            )
        self.assertEqual(
            raised.exception.error_code,
            "qa_formal_runtime_identity_invalid",
        )

    def test_formal_runtime_identity_rejects_unbound_or_unchanged_config_hashes(self):
        plan = json.loads(self.qa_plan_artifact.read_text(encoding="utf-8"))
        for kwargs in (
            {"pre_trigger_config_sha256_override": "1" * 64},
            {"current_config_sha256_override": "a" * 64},
        ):
            with self.subTest(kwargs=kwargs):
                receipt_path = self.write_runtime_identity_receipt(**kwargs)
                with self.assertRaises(OPS.CliError) as raised:
                    OPS.validate_formal_runtime_identity_receipt(
                        str(receipt_path),
                        actor="qa-agent",
                        automation_id="qa-automation",
                        thread_id="qa-thread",
                        plan=plan,
                        plan_path=self.qa_plan_artifact,
                        plan_hash=OPS.digest(self.qa_plan_artifact),
                    )
                self.assertEqual(
                    raised.exception.error_code,
                    "qa_formal_runtime_identity_invalid",
                )

    def test_formal_runtime_identity_rejects_thread_before_authoritative_freeze(self):
        plan = json.loads(self.qa_plan_artifact.read_text(encoding="utf-8"))
        receipt_path = self.write_runtime_identity_receipt()
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        after_thread = (
            OPS.parse_time(receipt["thread_created_at"])
            + timedelta(seconds=1)
        ).isoformat()
        with self.assertRaises(OPS.CliError) as raised:
            OPS.validate_formal_runtime_identity_receipt(
                str(receipt_path),
                actor="qa-agent",
                automation_id="qa-automation",
                thread_id="qa-thread",
                plan=plan,
                plan_path=self.qa_plan_artifact,
                plan_hash=OPS.digest(self.qa_plan_artifact),
                authoritative_plan_bound_at=after_thread,
                authoritative_release_frozen_at=after_thread,
            )
        self.assertEqual(
            raised.exception.error_code,
            "qa_formal_runtime_identity_invalid",
        )

    def test_formal_runtime_identity_rejects_bom_in_receipt_or_source(self):
        plan = json.loads(self.qa_plan_artifact.read_text(encoding="utf-8"))
        receipt_path = self.write_runtime_identity_receipt()
        receipt_path.write_bytes(b"\xef\xbb\xbf" + receipt_path.read_bytes())
        with self.assertRaises(OPS.CliError) as receipt_raised:
            OPS.validate_formal_runtime_identity_receipt(
                str(receipt_path),
                actor="qa-agent",
                automation_id="qa-automation",
                thread_id="qa-thread",
                plan=plan,
                plan_path=self.qa_plan_artifact,
                plan_hash=OPS.digest(self.qa_plan_artifact),
            )
        self.assertEqual(
            receipt_raised.exception.error_code,
            "qa_formal_runtime_identity_invalid",
        )

        receipt_path = self.write_runtime_identity_receipt()
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        source_path = self.root / receipt["source_evidence"]["path"]
        source_path.write_bytes(b"\xef\xbb\xbf" + source_path.read_bytes())
        receipt["source_evidence"]["sha256"] = OPS.digest(source_path)
        rebound_receipt = receipt_path.with_name(
            f"{OPS.FORMAL_RUNTIME_RECEIPT_PREFIX}"
            f"{receipt['source_evidence']['sha256'][:20]}.json"
        )
        rebound_receipt.write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        with self.assertRaises(OPS.CliError) as source_raised:
            OPS.validate_formal_runtime_identity_receipt(
                str(rebound_receipt),
                actor="qa-agent",
                automation_id="qa-automation",
                thread_id="qa-thread",
                plan=plan,
                plan_path=self.qa_plan_artifact,
                plan_hash=OPS.digest(self.qa_plan_artifact),
            )
        self.assertEqual(
            source_raised.exception.error_code,
            "qa_formal_runtime_identity_invalid",
        )

    def test_formal_runtime_identity_receipt_rejects_each_required_field_drift(self):
        plan = json.loads(self.qa_plan_artifact.read_text(encoding="utf-8"))
        receipt_path = self.write_runtime_identity_receipt()
        base_receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        mutations = {
            "schema": lambda item: item.update(
                runtime_identity_receipt_schema_version=1
            ),
            "control_plane": lambda item: item.update(evidence_source="shell"),
            "producer": lambda item: item["producer"].update(command="wrong"),
            "source_hash": lambda item: item["source_evidence"].update(
                sha256="0" * 64
            ),
            "inspector_check": lambda item: item["inspector_checks"][0].update(
                passed=False
            ),
            "automation_id": lambda item: item.update(automation_id="wrong"),
            "release_id": lambda item: item.update(release_id="wrong-release"),
            "scenario_id": lambda item: item.update(scenario_id="wrong-scenario"),
            "qa_plan": lambda item: item["qa_plan"].update(sha256="0" * 64),
            "run_or_task_id": lambda item: (
                item.pop("formal_run_id", None),
                item.pop("task_id", None),
                item.pop("thread_id", None),
            ),
            "run_or_task_link": lambda item: item.update(task_id="wrong-task"),
            "project_id": lambda item: item.update(project_id="wrong-project"),
            "host_id": lambda item: item.update(host_id=""),
            "cwd": lambda item: item.update(cwd="C:/wrong"),
            "handler": lambda item: item.update(handler="wrong handler"),
            "handler_sha256": lambda item: item.update(handler_sha256="0" * 64),
            "model": lambda item: item.update(model="wrong-model"),
            "reasoning_effort": lambda item: item.update(reasoning_effort="low"),
            "sandbox": lambda item: item.update(sandbox="workspace-write"),
            "windows_sandbox": lambda item: item.update(windows_sandbox="standard"),
            "approval_policy": lambda item: item.update(
                approval_policy="on-request"
            ),
            "prompt_sha256": lambda item: item.update(prompt_sha256="0" * 64),
            "provider_actual_status": lambda item: item.update(
                provider_actual_status="unknown"
            ),
            "unbacked_provider_verified": lambda item: item.update(
                provider_actual_status="verified",
                provider_actual_model="gpt-test",
                provider_actual_reasoning_effort="xhigh",
            ),
            "unbacked_formal_run": lambda item: item.update(
                formal_run_id="self-reported-run"
            ),
            "definition_path": lambda item: item["automation_definition"].update(
                path="wrong.yaml"
            ),
            "definition_sha256": lambda item: item["automation_definition"].update(
                sha256="0" * 64
            ),
            "actor": lambda item: item.update(actor="wrong-actor"),
            "plan_freeze_time": lambda item: item.update(
                captured_at="2026-07-29T00:04:59+08:00"
            ),
            "authority": lambda item: item.update(new_risk=True),
        }
        for name, mutate in mutations.items():
            with self.subTest(field=name):
                receipt = json.loads(json.dumps(base_receipt))
                mutate(receipt)
                receipt_path.write_text(
                    json.dumps(receipt, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
                with self.assertRaises(OPS.CliError) as raised:
                    OPS.validate_formal_runtime_identity_receipt(
                        str(receipt_path),
                        actor="qa-agent",
                        automation_id="qa-automation",
                        thread_id="qa-thread",
                        plan=plan,
                        plan_path=self.qa_plan_artifact,
                        plan_hash=OPS.digest(self.qa_plan_artifact),
                    )
                self.assertEqual(
                    raised.exception.error_code,
                    "qa_formal_runtime_identity_invalid",
                )

    def test_formal_runtime_identity_rejects_every_runtime_authority_expansion(self):
        plan = json.loads(self.qa_plan_artifact.read_text(encoding="utf-8"))
        receipt_path = self.write_runtime_identity_receipt()
        base_receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        for field in OPS.ZERO_TRANSACTION_AUTHORITY_FIELDS:
            with self.subTest(field=field):
                receipt = json.loads(json.dumps(base_receipt))
                receipt[field] = True
                receipt_path.write_text(
                    json.dumps(receipt, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
                with self.assertRaises(OPS.CliError) as raised:
                    OPS.validate_formal_runtime_identity_receipt(
                        str(receipt_path),
                        actor="qa-agent",
                        automation_id="qa-automation",
                        thread_id="qa-thread",
                        plan=plan,
                        plan_path=self.qa_plan_artifact,
                        plan_hash=OPS.digest(self.qa_plan_artifact),
                    )
                self.assertEqual(
                    raised.exception.error_code,
                    "qa_formal_runtime_identity_invalid",
                )

    def test_formal_runtime_identity_accepts_other_required_scenarios_in_same_layer(self):
        plan = json.loads(self.qa_plan_artifact.read_text(encoding="utf-8"))
        plan["plan_snapshot"]["scenarios"].append(
            {
                "scenario_id": "retry-once-and-duplicate-claim-single-winner",
                "layer": "formal_automation_runtime_smoke",
                "required": True,
            }
        )
        receipt_path = self.write_runtime_identity_receipt()
        _, _, _, verification = OPS.validate_formal_runtime_identity_receipt(
            str(receipt_path),
            actor="qa-agent",
            automation_id="qa-automation",
            thread_id="qa-thread",
            plan=plan,
            plan_path=self.qa_plan_artifact,
            plan_hash=OPS.digest(self.qa_plan_artifact),
        )
        self.assertEqual(
            verification["scenario_id"], OPS.FORMAL_RUNTIME_SCENARIO_ID
        )

    def test_formal_runtime_identity_rejects_stale_receipt(self):
        plan = json.loads(self.qa_plan_artifact.read_text(encoding="utf-8"))
        stale = (
            datetime.now(OPS.TAIPEI).replace(microsecond=0)
            - timedelta(seconds=OPS.RUNTIME_RECEIPT_MAX_SOURCE_AGE_SECONDS + 1)
        )
        receipt_path = self.write_runtime_identity_receipt(captured_at=stale)
        with self.assertRaises(OPS.CliError) as raised:
            OPS.validate_formal_runtime_identity_receipt(
                str(receipt_path),
                actor="qa-agent",
                automation_id="qa-automation",
                thread_id="qa-thread",
                plan=plan,
                plan_path=self.qa_plan_artifact,
                plan_hash=OPS.digest(self.qa_plan_artifact),
            )
        self.assertEqual(
            raised.exception.error_code,
            "qa_formal_runtime_identity_invalid",
        )

    def test_formal_runtime_identity_accepts_run_or_task_and_provider_observability_modes(self):
        plan = json.loads(self.qa_plan_artifact.read_text(encoding="utf-8"))
        receipt_path = self.write_runtime_identity_receipt()
        _, _, _, run_verification = OPS.validate_formal_runtime_identity_receipt(
            str(receipt_path),
            actor="qa-agent",
            automation_id="qa-automation",
            thread_id="qa-thread",
            plan=plan,
            plan_path=self.qa_plan_artifact,
            plan_hash=OPS.digest(self.qa_plan_artifact),
        )
        self.assertEqual(
            run_verification["official_identifiers"],
            {"thread_id": "qa-thread"},
        )

        verified_path = self.write_runtime_identity_receipt(
            provider_actual_status="verified"
        )
        _, _, _, provider_verification = OPS.validate_formal_runtime_identity_receipt(
            str(verified_path),
            actor="qa-agent",
            automation_id="qa-automation",
            thread_id="qa-thread",
            plan=plan,
            plan_path=self.qa_plan_artifact,
            plan_hash=OPS.digest(self.qa_plan_artifact),
        )
        self.assertEqual(provider_verification["provider_actual_status"], "verified")

    def test_formal_runtime_identity_rejects_builder_actor_even_when_receipt_matches(self):
        plan = json.loads(self.qa_plan_artifact.read_text(encoding="utf-8"))
        receipt_path = self.write_runtime_identity_receipt(actor="builder-agent")
        with self.assertRaises(OPS.CliError) as raised:
            OPS.validate_formal_runtime_identity_receipt(
                str(receipt_path),
                actor="builder-agent",
                automation_id="qa-automation",
                thread_id="qa-thread",
                plan=plan,
                plan_path=self.qa_plan_artifact,
                plan_hash=OPS.digest(self.qa_plan_artifact),
            )
        self.assertEqual(
            raised.exception.error_code,
            "qa_formal_runtime_identity_invalid",
        )

    def test_formal_runtime_identity_rejects_future_official_thread_timestamps(self):
        plan = json.loads(self.qa_plan_artifact.read_text(encoding="utf-8"))
        receipt_path = self.write_runtime_identity_receipt()
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        source_path = self.root / receipt["source_evidence"]["path"]
        source = json.loads(source_path.read_text(encoding="utf-8"))
        future = datetime.now(OPS.TAIPEI).replace(microsecond=0) + timedelta(minutes=10)
        created = future - timedelta(seconds=2)
        updated = future - timedelta(seconds=1)
        source["captured_at"] = future.isoformat()
        source["thread"]["created_at"] = created.isoformat()
        source["thread"]["updated_at"] = updated.isoformat()
        source_path.write_text(
            json.dumps(source, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        receipt["captured_at"] = future.isoformat()
        receipt["thread_created_at"] = created.isoformat()
        receipt["thread_updated_at"] = updated.isoformat()
        receipt["source_evidence"]["sha256"] = OPS.digest(source_path)
        receipt_path.write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        with self.assertRaises(OPS.CliError) as raised:
            OPS.validate_formal_runtime_identity_receipt(
                str(receipt_path),
                actor="qa-agent",
                automation_id="qa-automation",
                thread_id="qa-thread",
                plan=plan,
                plan_path=self.qa_plan_artifact,
                plan_hash=OPS.digest(self.qa_plan_artifact),
            )
        self.assertEqual(
            raised.exception.error_code,
            "qa_formal_runtime_identity_invalid",
        )

    def test_formal_runtime_identity_rejects_thread_created_before_plan_freeze(self):
        plan = json.loads(self.qa_plan_artifact.read_text(encoding="utf-8"))
        receipt_path = self.write_runtime_identity_receipt()
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        source_path = self.root / receipt["source_evidence"]["path"]
        source = json.loads(source_path.read_text(encoding="utf-8"))
        before_freeze = (
            datetime.fromisoformat(plan["frozen_at"]) - timedelta(seconds=1)
        ).isoformat()
        source["thread"]["created_at"] = before_freeze
        source_path.write_text(
            json.dumps(source, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        receipt["thread_created_at"] = before_freeze
        receipt["source_evidence"]["sha256"] = OPS.digest(source_path)
        receipt_path.write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        with self.assertRaises(OPS.CliError) as raised:
            OPS.validate_formal_runtime_identity_receipt(
                str(receipt_path),
                actor="qa-agent",
                automation_id="qa-automation",
                thread_id="qa-thread",
                plan=plan,
                plan_path=self.qa_plan_artifact,
                plan_hash=OPS.digest(self.qa_plan_artifact),
            )
        self.assertEqual(
            raised.exception.error_code,
            "qa_formal_runtime_identity_invalid",
        )

    def test_formal_runtime_identity_rejects_rehashed_wrong_native_source_identity(self):
        plan = json.loads(self.qa_plan_artifact.read_text(encoding="utf-8"))
        receipt_path = self.write_runtime_identity_receipt()
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        source_path = self.root / receipt["source_evidence"]["path"]
        source = json.loads(source_path.read_text(encoding="utf-8"))
        source["project_id"] = "wrong-project"
        source_path.write_text(
            json.dumps(source, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        receipt["source_evidence"]["sha256"] = OPS.digest(source_path)
        receipt_path.write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        with self.assertRaises(OPS.CliError) as raised:
            OPS.validate_formal_runtime_identity_receipt(
                str(receipt_path),
                actor="qa-agent",
                automation_id="qa-automation",
                thread_id="qa-thread",
                plan=plan,
                plan_path=self.qa_plan_artifact,
                plan_hash=OPS.digest(self.qa_plan_artifact),
            )
        self.assertEqual(
            raised.exception.error_code,
            "qa_formal_runtime_identity_invalid",
        )

    def test_formal_runtime_identity_rejects_definition_or_plan_field_omission(self):
        plan = json.loads(self.qa_plan_artifact.read_text(encoding="utf-8"))
        receipt_path = self.write_runtime_identity_receipt()
        definition_path = self.qa_binding_files["automation_definition"]
        original = definition_path.read_text(encoding="utf-8")
        definition = yaml.safe_load(original)
        definition["automation"].pop("sandbox")
        definition_path.write_text(
            yaml.safe_dump(definition, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        missing_definition_field = json.loads(json.dumps(plan))
        missing_definition_field["bindings"]["automation_definition"][
            "sha256"
        ] = OPS.digest(definition_path)
        try:
            with self.assertRaises(OPS.CliError) as definition_raised:
                OPS.validate_formal_runtime_identity_receipt(
                    str(receipt_path),
                    actor="qa-agent",
                    automation_id="qa-automation",
                    thread_id="qa-thread",
                    plan=missing_definition_field,
                    plan_path=self.qa_plan_artifact,
                    plan_hash=OPS.digest(self.qa_plan_artifact),
                )
            self.assertEqual(
                definition_raised.exception.error_code,
                "qa_formal_runtime_identity_invalid",
            )
        finally:
            definition_path.write_text(original, encoding="utf-8")

        missing_plan_field = json.loads(json.dumps(plan))
        missing_plan_field["plan_snapshot"]["execution_constraints"][
            "formal_runtime_identity_receipt_required"
        ].remove("sandbox")
        with self.assertRaises(OPS.CliError) as plan_raised:
            OPS.validate_formal_runtime_identity_receipt(
                str(receipt_path),
                actor="qa-agent",
                automation_id="qa-automation",
                thread_id="qa-thread",
                plan=missing_plan_field,
                plan_path=self.qa_plan_artifact,
                plan_hash=OPS.digest(self.qa_plan_artifact),
            )
        self.assertEqual(
            plan_raised.exception.error_code,
            "qa_formal_runtime_identity_invalid",
        )

    def test_contract_derive_creates_new_immutable_version_without_touching_source(self):
        contract_root = OPS.AUTOMATION_CONTRACT_ROOT
        contract_root.mkdir(parents=True)
        source = contract_root / "test-1.0.0.yaml"
        source.write_text(
            yaml.safe_dump(
                {
                    "automation_validation_contract_schema_version": 2,
                    "contract_id": "test-contract",
                    "version": "1.0.0",
                    "created_at": "2026-07-30T12:00:00+08:00",
                    "status": "active",
                    "timezone": "Asia/Taipei",
                    "runtime_release": {"release_id": "old-release"},
                    "operational_qa": {"pre_execution_plan_required": True},
                    "principles": ["既有原則"],
                    "schedules": [
                        self.schedule_definition("day", "day", "08:15", 0),
                    ],
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        original = source.read_bytes()
        evidence_rule = self.root / "rules" / "qa-evidence.md"
        evidence_rule.parent.mkdir(parents=True, exist_ok=True)
        evidence_rule.write_text("# Evidence\n", encoding="utf-8")
        target = contract_root / "test-1.1.0.yaml"
        args = Namespace(
            source=str(source),
            target=str(target),
            version="1.1.0",
            release_id="new-release",
            evidence_rule=str(evidence_rule),
            created_at="2026-07-31T14:30:00+08:00",
        )
        result = OPS.command_contract_derive(args)
        replay = OPS.command_contract_derive(args)
        derived = yaml.safe_load(target.read_text(encoding="utf-8"))
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(derived["runtime_release"]["release_id"], "new-release")
        self.assertTrue(derived["operational_qa"]["native_utf8_evidence_required"])
        self.assertEqual(
            derived["operational_qa"]["evidence_integrity_rule"]["sha256"],
            OPS.digest(evidence_rule),
        )
        self.assertFalse(result["idempotent_replay"])
        self.assertTrue(replay["idempotent_replay"])
        self.assertFalse(result["source_modified"])
        self.assertEqual(result["live_effect"], "none")

    def test_replay_scenario_derive_refreshes_binding_and_rejects_claim_token_flow(self):
        automation = OPS.AUTOMATION_ROOT / "qa-automation"
        automation.mkdir(parents=True)
        config = automation / "automation.toml"
        config.write_text(
            'id = "qa-automation"\nkind = "cron"\nstatus = "PAUSED"\n'
            'prompt = "驗收 tmf-paper-rc-20260731-9"\n',
            encoding="utf-8",
        )
        source_root = self.root / "workspace" / "release-preflight" / "scenarios-rc8"
        target_root = self.root / "workspace" / "release-preflight" / "scenarios-rc9"
        source_root.mkdir(parents=True)
        safe = source_root / "safe.yaml"
        safe.write_text(
            yaml.safe_dump(
                {
                    "runtime_replay_scenario_schema_version": 1,
                    "scenario_id": "safe",
                    "automation_prompt_bindings": [
                        {
                            "automation_id": "qa-automation",
                            "config_sha256": "0" * 64,
                            "required_prompt_fragment": "old-release",
                        }
                    ],
                    "steps": [
                        {
                            "id": "test",
                            "type": "unittest",
                            "args": [
                                "tools.ops.tests.test_ops_cli.OpsCliTests.test_health_never_reads_secret_environment_variables"
                            ],
                            "expected_exit": 0,
                        }
                    ],
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        result = OPS.command_replay_scenario_derive(
            Namespace(
                source=str(safe),
                target=str(target_root / "safe.yaml"),
                release_fragment="tmf-paper-rc-20260731-9",
            )
        )
        derived = OPS.load_document(self.root / result["scenario"]["path"], "Derived")
        self.assertEqual(
            derived["automation_prompt_bindings"][0]["config_sha256"],
            OPS.digest(config),
        )
        self.assertEqual(derived["evidence_integrity"]["claim_token_persistence"], "forbidden")

        unsafe = source_root / "unsafe.yaml"
        unsafe.write_text(
            yaml.safe_dump(
                {
                    "runtime_replay_scenario_schema_version": 1,
                    "scenario_id": "unsafe",
                    "automation_prompt_bindings": [],
                    "steps": [
                        {
                            "id": "claim",
                            "type": "ops",
                            "args": ["schedule", "claim"],
                            "expected_exit": 0,
                        }
                    ],
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        with self.assertRaises(OPS.CliError) as raised:
            OPS.command_replay_scenario_derive(
                Namespace(
                    source=str(unsafe),
                    target=str(target_root / "unsafe.yaml"),
                    release_fragment="tmf-paper-rc-20260731-9",
                )
            )
        self.assertEqual(
            raised.exception.error_code,
            "replay_capability_material_persistence_risk",
        )

    def test_candidate_definition_bundle_derives_offline_without_control_plane_change(self):
        automation = OPS.AUTOMATION_ROOT / "paper-automation"
        automation.mkdir(parents=True)
        config = automation / "automation.toml"
        source_prompt = "執行 old-release 的離線驗證"
        config.write_text(
            'id = "paper-automation"\nname = "Paper"\nkind = "cron"\nstatus = "ACTIVE"\n'
            'rrule = "FREQ=DAILY;BYHOUR=8"\ncwds = ["C:/repo"]\n'
            'execution_environment = "local"\nmodel = "gpt-test"\nreasoning_effort = "high"\n'
            'notification_policy = "failed_runs_only"\ntarget = "project-test"\n'
            f'prompt = "{source_prompt}"\n',
            encoding="utf-8",
        )
        contract = self.root / "workspace" / "automation" / "contracts" / "candidate.yaml"
        contract.parent.mkdir(parents=True)
        contract.write_text(
            yaml.safe_dump(
                {
                    "automation_validation_contract_schema_version": 2,
                    "runtime_release": {"release_id": "new-release"},
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        definition_root = self.root / "workspace" / "automation" / "definitions"
        bundle_path = definition_root / "candidate-bundle.yaml"
        bundle_result = OPS.command_replay_definition_derive(
            Namespace(
                source_release_fragment="old-release",
                target_release_fragment="new-release",
                contract=str(contract),
                target=str(bundle_path),
                automation_id=["paper-automation"],
                versioned_definition=None,
                source_alias=None,
            )
        )
        self.assertFalse(bundle_result["configuration_verified"])
        self.assertFalse(bundle_result["formal_control_plane_modified"])
        self.assertEqual(config.read_text(encoding="utf-8").split('prompt = "', 1)[1][:-2], source_prompt)
        self.assertNotIn(source_prompt, bundle_path.read_text(encoding="utf-8"))

        source_root = self.root / "workspace" / "release-preflight" / "scenarios-old"
        target_root = self.root / "workspace" / "release-preflight" / "scenarios-new"
        source_root.mkdir(parents=True)
        scenario = source_root / "safe.yaml"
        scenario.write_text(
            yaml.safe_dump(
                {
                    "runtime_replay_scenario_schema_version": 1,
                    "scenario_id": "candidate-safe",
                    "automation_prompt_bindings": [
                        {
                            "automation_id": "paper-automation",
                            "config_sha256": OPS.digest(config),
                            "required_prompt_fragment": "old-release",
                        }
                    ],
                    "steps": [
                        {
                            "id": "test",
                            "type": "unittest",
                            "args": ["tools.ops.tests.test_ops_cli"],
                            "expected_exit": 0,
                        }
                    ],
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        scenario_result = OPS.command_replay_scenario_derive(
            Namespace(
                source=str(scenario),
                target=str(target_root / "safe.yaml"),
                release_fragment="new-release",
                candidate_definition_bundle=str(bundle_path),
            )
        )
        derived = OPS.load_document(self.root / scenario_result["scenario"]["path"], "Derived")
        binding = derived["automation_prompt_bindings"][0]
        self.assertEqual(binding["binding_source"], "versioned_candidate_definition")
        self.assertTrue(binding["candidate_definition_verified"])
        self.assertFalse(binding["configuration_verified"])
        verified = OPS.validate_prompt_bindings(derived["automation_prompt_bindings"])
        self.assertTrue(verified[0]["candidate_definition_verified"])
        self.assertFalse(verified[0]["configuration_verified"])
        config.write_text(config.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        with self.assertRaises(OPS.CliError) as raised:
            OPS.validate_prompt_bindings(derived["automation_prompt_bindings"])
        self.assertEqual(raised.exception.error_code, "automation_config_drift")

    def test_candidate_versioned_qa_definition_maps_old_scenario_identity(self):
        contract = self.root / "workspace" / "automation" / "contracts" / "candidate.yaml"
        contract.parent.mkdir(parents=True)
        contract.write_text(
            yaml.safe_dump(
                {
                    "automation_validation_contract_schema_version": 2,
                    "runtime_release": {"release_id": "new-release"},
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        prompt = self.root / "workspace" / "automation" / "prompts" / "qa.md"
        prompt.parent.mkdir(parents=True)
        prompt.write_text("驗證 new-release；不得交易。\n", encoding="utf-8")
        definition_root = self.root / "workspace" / "automation" / "definitions"
        definition_root.mkdir(parents=True)
        definition = definition_root / "qa-definition.yaml"
        definition.write_text(
            yaml.safe_dump(
                {
                    "automation_definition_record_schema_version": 1,
                    "release_id": "new-release",
                    "contract": {
                        "path": OPS.relative_repo_path(contract),
                        "sha256": OPS.digest(contract),
                    },
                    "prompt": {
                        "path": OPS.relative_repo_path(prompt),
                        "sha256": OPS.digest(prompt),
                    },
                    "automation": {
                        "id": "new-qa-runtime",
                        "name": "QA Runtime",
                        "kind": "cron",
                        "desired_status": "PAUSED",
                        "rrule": "FREQ=DAILY;BYHOUR=23",
                        "timezone": "Asia/Taipei",
                        "model": "gpt-test",
                        "reasoning_effort": "xhigh",
                        "notification_policy": "failed_runs_only",
                        "execution_environment": "local",
                        "target_type": "project",
                        "project_id": "project-test",
                        "cwd": "C:/repo",
                        "handler": "ops qa runtime-smoke",
                        "sandbox": "workspace-write",
                    },
                    "authority": {
                        "operational_qa_independent_only": True,
                        "investment_decision": False,
                        "market_investment_analysis": False,
                        "portfolio_access": False,
                        "risk_access": False,
                        "broker_access": False,
                        "simulation_access": False,
                        "new_risk": False,
                        "paper_new_risk_confirmation": False,
                        "canary_permitted": False,
                        "watchdog_permitted": False,
                        "live_effect": "none",
                    },
                    "formal_control_plane": {
                        "creation_verified": True,
                        "configured_status_verified": True,
                        "runtime_verified": False,
                    },
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        definition_payload = yaml.safe_load(definition.read_text(encoding="utf-8"))
        definition_payload["automation"].update(
            {
                "host_id": "local",
                "windows_sandbox": "standard",
                "approval_policy": "never",
            }
        )
        definition_payload["formal_control_plane"].update(
            {
                "exact_config_binding_mode": "runtime_transition_lineage",
                "allowed_dynamic_config_fields": ["status", "updated_at"],
                "normalized_automation_definition_sha256": (
                    OPS.normalized_automation_definition_hash(
                        definition_payload["automation"]
                    )
                ),
            }
        )
        definition.write_text(
            yaml.safe_dump(
                definition_payload,
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        bundle_path = definition_root / "candidate-bundle.yaml"
        OPS.command_replay_definition_derive(
            Namespace(
                source_release_fragment="old-release",
                target_release_fragment="new-release",
                contract=str(contract),
                target=str(bundle_path),
                automation_id=None,
                versioned_definition=[str(definition)],
                source_alias=["old-qa-runtime=new-qa-runtime"],
            )
        )
        source = self.root / "workspace" / "release-preflight" / "scenarios-old" / "qa.yaml"
        source.parent.mkdir(parents=True)
        source.write_text(
            yaml.safe_dump(
                {
                    "runtime_replay_scenario_schema_version": 1,
                    "scenario_id": "qa-identity-map",
                    "automation_prompt_bindings": [
                        {
                            "automation_id": "old-qa-runtime",
                            "config_sha256": "0" * 64,
                            "required_prompt_fragment": "old-release",
                        }
                    ],
                    "steps": [
                        {
                            "id": "test",
                            "type": "unittest",
                            "args": ["tools.ops.tests.test_ops_cli"],
                            "expected_exit": 0,
                        }
                    ],
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        result = OPS.command_replay_scenario_derive(
            Namespace(
                source=str(source),
                target=str(self.root / "workspace" / "release-preflight" / "scenarios-new" / "qa.yaml"),
                release_fragment="new-release",
                candidate_definition_bundle=str(bundle_path),
            )
        )
        derived = OPS.load_document(self.root / result["scenario"]["path"], "Derived")
        binding = derived["automation_prompt_bindings"][0]
        self.assertEqual(binding["source_automation_id"], "old-qa-runtime")
        self.assertEqual(binding["automation_id"], "new-qa-runtime")
        verified = OPS.validate_prompt_bindings(derived["automation_prompt_bindings"])
        self.assertEqual(verified[0]["automation_id"], "new-qa-runtime")
        self.assertFalse(verified[0]["runtime_identity_verified"])

    def test_schema_2_candidate_bundle_uses_shared_full_graph_loader(self):
        bundle_path = (
            self.root
            / "workspace"
            / "automation"
            / "definitions"
            / "candidate-v2.yaml"
        )
        bundle_path.parent.mkdir(parents=True)
        bundle_path.write_text(
            yaml.safe_dump(
                {
                    "automation_candidate_definition_bundle_schema_version": 2,
                    "target_release_fragment": "release-rc4",
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )

        class Candidate:
            automation_id = "paper-premarket"
            aliases = ("paper-premarket",)

            @staticmethod
            def replay_entry():
                return {
                    "automation_id": "paper-premarket",
                    "binding_aliases": ["paper-premarket"],
                    "candidate_kind": "bounded_paper_decision",
                    "candidate_prompt_sha256": "1" * 64,
                    "candidate_definition_sha256": "2" * 64,
                    "configuration_verified": False,
                    "runtime_identity_verified": False,
                }

        graph = type("Graph", (), {"candidates": (Candidate(),)})()
        with patch.object(OPS, "common_load_candidate_graph", return_value=graph) as loader:
            bundle, lookup, returned_path, returned_hash = (
                OPS.load_candidate_definition_bundle(
                    OPS.relative_repo_path(bundle_path),
                    OPS.digest(bundle_path),
                    "release-rc4",
                )
            )
        loader.assert_called_once()
        self.assertEqual(returned_path, bundle_path)
        self.assertEqual(returned_hash, OPS.digest(bundle_path))
        self.assertTrue(bundle["candidate_definition_verified"])
        self.assertEqual(
            lookup["paper-premarket"]["candidate_kind"],
            "bounded_paper_decision",
        )

    def test_preflight_build_uses_native_replays_and_rejects_duplicate_scenarios(self):
        scenario_root = self.root / "workspace" / "release-preflight" / "scenarios-rc9"
        scenario_root.mkdir(parents=True)
        automation = OPS.AUTOMATION_ROOT / "test-automation"
        automation.mkdir(parents=True)
        automation_config = automation / "automation.toml"
        automation_config.write_text(
            'id = "test-automation"\nkind = "cron"\nstatus = "PAUSED"\n'
            'prompt = "執行原生Replay"\n',
            encoding="utf-8",
        )
        scenario = scenario_root / "native.yaml"
        scenario.write_text(
            yaml.safe_dump(
                {
                    "runtime_replay_scenario_schema_version": 1,
                    "scenario_id": "native",
                    "automation_prompt_bindings": [
                        {
                            "automation_id": "test-automation",
                            "config_sha256": OPS.digest(automation_config),
                            "required_prompt_fragment": "原生Replay",
                        }
                    ],
                    "steps": [
                        {
                            "id": "test",
                            "type": "unittest",
                            "args": ["tools.example.tests.ExampleTests.test_pass"],
                            "expected_exit": 0,
                        }
                    ],
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        completed = type(
            "Completed",
            (),
            {"returncode": 0, "stdout": "", "stderr": "OK"},
        )()
        with patch.object(OPS.subprocess, "run", return_value=completed):
            result = OPS.command_preflight_build(
                Namespace(
                    release_id="test-release",
                    output=str(
                        self.root
                        / "workspace"
                        / "release-preflight"
                        / "ops-manifests"
                        / "test-release.yaml"
                    ),
                    scenario=[str(scenario)],
                )
            )
        self.assertEqual(result["scenario_count"], 1)
        self.assertTrue(result["all_native"])
        self.assertFalse(result["claim_token_persisted"])
        with self.assertRaises(OPS.CliError) as raised:
            OPS.command_preflight_build(
                Namespace(
                    release_id="test-release-duplicate",
                    output=str(
                        self.root
                        / "workspace"
                        / "release-preflight"
                        / "ops-manifests"
                        / "duplicate.yaml"
                    ),
                    scenario=[str(scenario), str(scenario)],
                )
            )
        self.assertEqual(raised.exception.error_code, "preflight_scenario_duplicate")

    def test_qa_fault_probes_are_native_utf8_and_fail_closed(self):
        output_root = self.root / "workspace" / "qa" / "evidence" / "fault-probes"
        runtime = OPS.command_qa_runtime_smoke(
            Namespace(
                db=str(self.db),
                manifest=str(self.manifest),
                qa_plan=str(self.qa_plan_artifact),
                contract=str(self.contract),
                output_root=str(output_root),
                trading_date="2026-07-30",
                actor="qa-agent",
                automation_id="qa-automation",
                thread_id="qa-thread",
                runtime_identity_receipt=str(
                    self.write_runtime_identity_receipt()
                ),
            )
        )
        for scenario in (
            "sqlite_readonly",
            "evidence_integrity",
            "report_unavailable",
            "audit_unavailable",
            "artifact_sink_unavailable",
        ):
            result = OPS.command_qa_fault_probe(
                Namespace(
                    scenario=scenario,
                    release_id="test-release",
                    output_root=str(output_root),
                    terminal_evidence=(
                        str(self.root / runtime["artifact"])
                        if scenario
                        in {
                            "report_unavailable",
                            "audit_unavailable",
                            "artifact_sink_unavailable",
                        }
                        else None
                    ),
                    actor="qa-agent",
                    automation_id="qa-automation",
                    thread_id="qa-thread",
                )
            )
            self.assertEqual(result["decision"], "passed")
            self.assertEqual(result["expected_operational_effect"], "failed_closed")
            self.assertFalse(result["new_risk"])
            artifact_path = self.root / result["artifact"]
            artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
            self.assertEqual(artifact["encoding"], "utf-8")
            self.assertFalse(artifact["shell_capture_used"])
            self.assertFalse(artifact["risk_access"])
            self.assertFalse(artifact["broker_access"])

    def test_health_never_reads_secret_environment_variables(self):
        health = OPS.command_health(Namespace(db=str(self.db)))
        self.assertEqual(health["secret_environment_variables_read"], [])
        self.assertFalse(health["risk_access"])
        self.assertFalse(health["broker_access"])


class WindowsServiceReleaseFreezeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.db = self.root / "runtime.sqlite3"
        self.migrations = self.root / "migrations"
        self.migrations.mkdir()
        for migration in (REPOSITORY_ROOT / "tools" / "ops" / "migrations").glob("*.sql"):
            shutil.copy2(migration, self.migrations / migration.name)
        self.originals = {"ROOT": OPS.ROOT, "DEFAULT_DB": OPS.DEFAULT_DB, "MIGRATIONS_ROOT": OPS.MIGRATIONS_ROOT, "OPERATIONAL_QA_PLAN_ROOT": OPS.OPERATIONAL_QA_PLAN_ROOT, "OPERATIONAL_QA_DECISION_ROOT": OPS.OPERATIONAL_QA_DECISION_ROOT, "PRE_CANARY_AUTHORIZATION_ROOT": OPS.PRE_CANARY_AUTHORIZATION_ROOT}
        OPS.ROOT = self.root
        OPS.DEFAULT_DB = self.db
        OPS.MIGRATIONS_ROOT = self.migrations
        OPS.OPERATIONAL_QA_PLAN_ROOT = self.root / "workspace" / "qa" / "test-plans"
        OPS.OPERATIONAL_QA_DECISION_ROOT = self.root / "workspace" / "qa" / "decisions"
        OPS.PRE_CANARY_AUTHORIZATION_ROOT = self.root / "workspace" / "qa" / "authorizations"
        OPS.command_db_init(Namespace(db=str(self.db)))

    def tearDown(self):
        for name, value in self.originals.items():
            setattr(OPS, name, value)
        self.temporary.cleanup()

    def _write(self, relative, value):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(value, bytes):
            path.write_bytes(value)
        else:
            path.write_text(yaml.safe_dump(value, allow_unicode=True, sort_keys=False), encoding="utf-8")
        return path

    def _create_windows_service_plan(self):
        binary = self._write("bin/runtime.exe", b"binary")
        config = self._write("config/runtime.json", b"{}\n")
        handler = self._write("handler.json", b"{}\n")
        bundle_manifest = self._write(
            "bundle/manifest.json",
            (
                json.dumps(
                    {
                        "schema_version": 2,
                        "version": "1.0.0-rc1",
                        "release_id": "service-release",
                        "plan_sha256": "a" * 64,
                        "files": [
                            {
                                "name": "config/runtime.json",
                                "sha256": OPS.digest(config),
                                "bytes": config.stat().st_size,
                            }
                        ],
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                )
                + "\n"
            ).encode("utf-8"),
        )
        bindings = {
            "contract": self._write("contract.yaml", {"id": "contract"}),
            "context": self._write("context.yaml", {"id": "context"}),
            "model_policy": self._write("model.yaml", {"id": "model"}),
            "cost_policy": self._write("cost.yaml", {"id": "cost"}),
            "legacy_automation_definition": self._write(
                "legacy-definition.yaml",
                {
                    "automation_definition_record_schema_version": 1,
                    "automation": {"id": "legacy-paper-automation"},
                },
            ),
            "legacy_automation_observation": self._write(
                "legacy-observation.yaml",
                {
                    "automation_control_plane_observation_schema_version": 1,
                    "automation_id": "legacy-paper-automation",
                    "configuration_verified": True,
                    "runtime_verified": False,
                    "configuration": {"status": "PAUSED"},
                },
            ),
        }
        bindings["service_definition"] = self._write("service.yaml", {
            "windows_service_definition_schema_version": 1,
            "release_id": "service-release",
            "qa_plan_id": "service-plan",
            "service_name": "AIQuantLabRuntime",
            "service_type": "WIN32_OWN_PROCESS",
            "account": "NT AUTHORITY\\LocalService",
            "start_type": "Manual",
            "zero_transaction_authority": True,
            "plan_sha256": "a" * 64,
            "bundle_manifest_sha256": OPS.digest(bundle_manifest),
            "binary": {"path": OPS.relative_repo_path(binary), "sha256": OPS.digest(binary)},
            "runtime_config": {"path": OPS.relative_repo_path(config), "sha256": OPS.digest(config)},
            "handler": {"path": OPS.relative_repo_path(handler), "sha256": OPS.digest(handler)},
        })
        scope = self._write("scope.yaml", {"scope_id": "scope"})
        manifest = self._write("release.yaml", {
            "operational_release_manifest_schema_version": 2,
            "release_id": "service-release",
            "version": "1.0.0-rc1",
            "control_plane": {"kind": "windows_service"},
            "semantic_cross_binding_validation": {"schema_version": 1, "required": True},
            "bindings": [{"name": name, "path": OPS.relative_repo_path(path), "sha256": OPS.digest(path)} for name, path in bindings.items()],
        })
        OPS.command_release_create(Namespace(db=str(self.db), manifest=str(manifest)))
        layers = ["requirements_and_contract", "cli_and_database", "offline_replay", "formal_windows_service_runtime_smoke", "failure_injection_and_alerting", "accelerated_e2e", "real_market_canary"]
        source = {
            "operational_qa_test_plan_schema_version": 2,
            "qa_plan_id": "service-plan",
            "created_at": "2026-08-10T08:00:00+08:00",
            "owner": "Operational QA Agent",
            "status": "frozen",
            "independence": {"release_builder": "terra", "qa_owner": "luna", "same_actor": False, "verified": True},
            "release": {"release_id": "service-release", "manifest": {"path": OPS.relative_repo_path(manifest), "sha256": OPS.digest(manifest)}},
            "scope": {"path": OPS.relative_repo_path(scope), "sha256": OPS.digest(scope)},
            "required_sessions": ["day", "night", "cross_midnight"],
            "control_plane": {"kind": "windows_service", "service_name": "AIQuantLabRuntime"},
            "bindings": {name: {"path": OPS.relative_repo_path(path), "sha256": OPS.digest(path)} for name, path in bindings.items()},
            "layers": {layer: "planned" for layer in layers},
            "scenarios": [{"scenario_id": "formal-service-same-identity-runtime-smoke" if layer == "formal_windows_service_runtime_smoke" else f"scenario-{layer}", "layer": layer, "required": True, "execution_environment": "windows-service", "sessions": ["day", "night", "cross_midnight"], "expected_result": "fail closed", "prohibited_effects": ["investment_decision", "market", "portfolio", "risk", "broker", "simulation", "live"], "status": "planned"} for layer in layers],
            "authority": {"capital_changed": False, "risk_limits_changed": False, "broker_authority_changed": False, "paper_scope_expanded": False, "live_authority_changed": False},
        }
        source_path = self._write("source-plan.yaml", source)
        source_hash = OPS.digest(source_path)
        artifact_id = f"operational-qa-plan-{source_hash[:20]}"
        artifact_path = OPS.OPERATIONAL_QA_PLAN_ROOT / f"{artifact_id}.json"
        artifact_path.parent.mkdir(parents=True, exist_ok=True)
        artifact = {"operational_qa_plan_artifact_schema_version": 1, "qa_plan_artifact_id": artifact_id, "qa_plan_id": "service-plan", "created_at": "2026-08-10T08:00:00+08:00", "frozen_at": "2026-08-10T08:01:00+08:00", "status": "frozen", "release_id": "service-release", "release_manifest": source["release"]["manifest"], "release_builder": "terra", "qa_owner": "luna", "required_sessions": source["required_sessions"], "bindings": source["bindings"], "control_plane": source["control_plane"], "source_plan": {"path": OPS.relative_repo_path(source_path), "sha256": source_hash}, "plan_snapshot": source, "investment_decision": False, "risk_approval": False, "execution_authorization": False, "paper_expansion_permitted": False, "live_effect": "none", "capital_effect": "none"}
        artifact_path.write_text(json.dumps(artifact, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
        return bindings, artifact_path

    def _write_offline_preflight(self, plan_path):
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        manifest_reference = plan["release_manifest"]
        preflight_source = self._write(
            "preflight-source.yaml",
            {
                "operational_preflight_schema_version": 1,
                "preflight_id": "service-release-offline",
                "release_id": "service-release",
            },
        )
        evidence = self._write(
            "preflight-evidence.yaml",
            {"created_at": "2026-08-10T08:02:00+08:00", "status": "passed"},
        )
        scope = self._write(
            "preflight-scope.yaml",
            {"created_at": "2026-08-10T08:02:00+08:00", "status": "approved"},
        )
        release_decision = self._write(
            "preflight-release-decision.yaml",
            {"created_at": "2026-08-10T08:02:00+08:00", "decision": "approved"},
        )
        return self._write(
            "operational-preflight.yaml",
            {
                "operational_preflight_result_schema_version": 1,
                "result_id": "operational-preflight-service-release",
                "created_at": "2026-08-10T08:03:00+08:00",
                "target": "offline_release",
                "decision": "offline_release_ready",
                "manifest": {
                    "path": OPS.relative_repo_path(preflight_source),
                    "sha256": OPS.digest(preflight_source),
                    "preflight_id": "service-release-offline",
                    "release_id": "service-release",
                },
                "release_manifest": manifest_reference,
                "scope": {
                    "path": OPS.relative_repo_path(scope),
                    "sha256": OPS.digest(scope),
                },
                "release_decision": {
                    "path": OPS.relative_repo_path(release_decision),
                    "sha256": OPS.digest(release_decision),
                },
                "checks": [
                    {"rule": "architecture_scope_confirmed", "passed": True},
                    {"rule": "release_manifest_bound", "passed": True},
                    {"rule": "required_offline_scenarios_exact_and_passed", "passed": True},
                    {"rule": "authority_not_expanded", "passed": True},
                ],
                "evidence": [
                    {
                        "type": "operational_preflight_scenario",
                        "path": OPS.relative_repo_path(evidence),
                        "sha256": OPS.digest(evidence),
                    }
                ],
                "offline_verified": True,
                "configuration_verified": False,
                "runtime_verified": False,
                "investment_validated": False,
                "new_risk_permitted": False,
                "paper_expansion_permitted": False,
                "live_effect": "none",
                "capital_effect": "none",
            },
        )

    def _pre_canary_args(self, *, freeze=True, actor="luna"):
        bindings, plan_path = self._create_windows_service_plan()
        if freeze:
            OPS.command_release_freeze(
                Namespace(
                    db=str(self.db),
                    release_id="service-release",
                    qa_plan=str(plan_path),
                )
            )
        service_definition = yaml.safe_load(
            bindings["service_definition"].read_text(encoding="utf-8")
        )
        bundle_manifest = self.root / "bundle" / "manifest.json"
        runtime_config = self.root / service_definition["runtime_config"]["path"]
        preflight = self._write_offline_preflight(plan_path)
        output = OPS.PRE_CANARY_AUTHORIZATION_ROOT / "service-release.json"
        return Namespace(
            db=str(self.db),
            release_id="service-release",
            bundle_manifest=str(bundle_manifest),
            runtime_config=str(runtime_config),
            preflight=str(preflight),
            actor=actor,
            output=str(output),
        ), output

    def test_freeze_accepts_windows_service_plan_with_release_scope_and_policy_bindings(self):
        _, artifact_path = self._create_windows_service_plan()
        result = OPS.command_release_freeze(Namespace(db=str(self.db), release_id="service-release", qa_plan=str(artifact_path)))
        self.assertEqual(result["state"], "frozen")
        self.assertEqual(result["semantic_cross_bindings"]["service_name"], "AIQuantLabRuntime")

    def test_malformed_control_plane_fails_closed_with_cli_error(self):
        artifact_path = OPS.OPERATIONAL_QA_PLAN_ROOT / "malformed.json"
        artifact_path.parent.mkdir(parents=True)
        artifact_path.write_text(
            json.dumps({"control_plane": None}) + "\n",
            encoding="utf-8",
        )
        with self.assertRaises(OPS.CliError):
            OPS.validate_qa_plan_artifact(str(artifact_path))

    def test_authorize_pre_canary_smoke_writes_go_loadable_immutable_json(self):
        args, output = self._pre_canary_args()
        parsed = OPS.build_parser().parse_args(
            [
                "--db", str(self.db),
                "release", "authorize-pre-canary-smoke",
                "--release-id", args.release_id,
                "--bundle-manifest", args.bundle_manifest,
                "--runtime-config", args.runtime_config,
                "--preflight", args.preflight,
                "--actor", args.actor,
                "--output", args.output,
            ]
        )
        self.assertIs(parsed.handler, OPS.command_release_authorize_pre_canary_smoke)

        result = OPS.command_release_authorize_pre_canary_smoke(args)

        self.assertFalse(result["idempotent_replay"])
        authorization = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(
            authorization,
            {
                "operational_qa_decision_artifact_schema_version": 1,
                "target": "pre_canary_qa_smoke",
                "release_id": "service-release",
                "result": "passed",
                "can_enter_canary": False,
                "offline_release_preflight": "passed",
                "zero_transaction_only": True,
                "release_canary_state": "frozen",
                "plan": {"sha256": "a" * 64},
                "bundle_manifest_sha256": OPS.digest(self.root / "bundle" / "manifest.json"),
                "config_sha256": OPS.digest(self.root / "config" / "runtime.json"),
                "capital_effect": "none",
                "execution_authorization": False,
                "investment_decision": False,
                "live_effect": "none",
                "paper_expansion_permitted": False,
                "risk_approval": False,
                "broker_authority_changed": False,
            },
        )
        replay = OPS.command_release_authorize_pre_canary_smoke(args)
        self.assertTrue(replay["idempotent_replay"])
        self.assertEqual(result["sha256"], replay["sha256"])

        output.write_text("{}\n", encoding="utf-8")
        with self.assertRaises(OPS.CliError):
            OPS.command_release_authorize_pre_canary_smoke(args)

    def test_authorize_pre_canary_smoke_rejects_missing_preflight_without_output(self):
        args, output = self._pre_canary_args()
        args.preflight = str(self.root / "missing-preflight.json")

        with self.assertRaises(OPS.CliError):
            OPS.command_release_authorize_pre_canary_smoke(args)

        self.assertFalse(output.exists())

    def test_authorize_pre_canary_smoke_rejects_non_frozen_release_without_output(self):
        args, output = self._pre_canary_args(freeze=False)

        with self.assertRaises(OPS.CliError):
            OPS.command_release_authorize_pre_canary_smoke(args)

        self.assertFalse(output.exists())

    def test_authorize_pre_canary_smoke_rejects_actor_mismatch_without_output(self):
        args, output = self._pre_canary_args(actor="terra")

        with self.assertRaises(OPS.CliError):
            OPS.command_release_authorize_pre_canary_smoke(args)

        self.assertFalse(output.exists())

    def test_authorize_pre_canary_smoke_rejects_bundle_or_config_hash_drift_without_output(self):
        for drift in ("bundle", "config"):
            with self.subTest(drift=drift):
                args, output = self._pre_canary_args()
                if drift == "bundle":
                    args.bundle_manifest = str(
                        self._write(f"wrong-{drift}.json", b"{}\n")
                    )
                else:
                    args.runtime_config = str(
                        self._write(f"wrong-{drift}.json", b"{}\n")
                    )

                with self.assertRaises(OPS.CliError):
                    OPS.command_release_authorize_pre_canary_smoke(args)

                self.assertFalse(output.exists())

    def test_schema_2_service_decision_requires_native_stopped_receipt(self):
        bindings, plan_path = self._create_windows_service_plan()
        plan, _, plan_hash = OPS.validate_qa_plan_artifact(str(plan_path))
        service_definition = yaml.safe_load(
            bindings["service_definition"].read_text(encoding="utf-8")
        )
        receipt = {
            "windows_service_runtime_receipt_schema_version": 1,
            "created_at": "2026-08-10T08:02:00+08:00",
            "release_id": "service-release",
            "qa_plan_id": "service-plan",
            "scenario_id": "formal-service-same-identity-runtime-smoke",
            "authorization_sha256": "c" * 64,
            "service": {
                "name": "AIQuantLabRuntime",
                "service_type": "WIN32_OWN_PROCESS",
                "account": "NT AUTHORITY\\LocalService",
                "start_type": "Manual",
                "state_before": "Stopped",
                "state_after": "Stopped",
            },
            "bindings": {
                "qa_plan_sha256": plan_hash,
                "service_definition_sha256": OPS.digest(bindings["service_definition"]),
                "plan_sha256": service_definition["plan_sha256"],
                "bundle_manifest_sha256": service_definition["bundle_manifest_sha256"],
                "binary_sha256": service_definition["binary"]["sha256"],
                "runtime_config_sha256": service_definition["runtime_config"]["sha256"],
                "handler_sha256": service_definition["handler"]["sha256"],
            },
            "zero_transaction_authority": True,
            "schedule_triggers_started": False,
            **{name: False for name in OPS.ZERO_TRANSACTION_AUTHORITY_FIELDS},
            "live_effect": "none",
        }
        receipt_path = self._write("receipt.yaml", receipt)
        generic_path = self._write(
            "generic-evidence.yaml",
            {"created_at": "2026-08-10T08:02:00+08:00", "status": "passed"},
        )
        scenarios = []
        for scenario in plan["plan_snapshot"]["scenarios"]:
            if scenario["layer"] == "real_market_canary":
                continue
            evidence_path = receipt_path if scenario["scenario_id"] == receipt["scenario_id"] else generic_path
            evidence_type = "windows_service_runtime_receipt" if evidence_path == receipt_path else "operational_qa_test_evidence"
            scenarios.append(
                {
                    "scenario_id": scenario["scenario_id"],
                    "status": "passed",
                    "evidence": [{"type": evidence_type, "path": OPS.relative_repo_path(evidence_path), "sha256": OPS.digest(evidence_path)}],
                }
            )
        criteria = {
            "all_required_scenarios_passed": True,
            "formal_runtime_identity_verified": True,
            "runtime_write_verified": True,
            "retry_idempotency_verified": True,
            "no_cycle_watchdog_verified": True,
            "independent_alert_delivery_verified": True,
            "day_night_cross_midnight_e2e_verified": True,
            "post_runtime_stopped_observation_verified": True,
            "legacy_automation_paused_verified": True,
            "regression_passed": True,
            "audit_passed": True,
        }
        result = {
            "operational_qa_result_schema_version": 2,
            "qa_result_id": "service-result",
            "created_at": "2026-08-10T08:03:00+08:00",
            "target": "canary_entry",
            "release_id": "service-release",
            "qa_owner": "luna",
            "plan": {"path": OPS.relative_repo_path(plan_path), "sha256": plan_hash},
            "scenario_results": scenarios,
            "exit_criteria": criteria,
            "decision": {"result": "passed", "blocking_defects": [], "can_enter_canary": True, "can_be_operational_ready": False},
        }
        result_path = self._write("qa-result.yaml", result)
        result_hash = OPS.digest(result_path)
        decision_id = "operational-qa-decision-" + OPS.digest_bytes(f"{plan_hash}|{result_hash}|canary_entry".encode("utf-8"))[:20]
        decision_path = OPS.OPERATIONAL_QA_DECISION_ROOT / f"{decision_id}.json"
        decision_path.parent.mkdir(parents=True)
        decision = {
            "operational_qa_decision_artifact_schema_version": 2,
            "qa_decision_id": decision_id,
            "qa_result_id": "service-result",
            "created_at": result["created_at"],
            "target": "canary_entry",
            "result": "passed",
            "release_id": "service-release",
            "qa_owner": "luna",
            "plan": {"path": OPS.relative_repo_path(plan_path), "sha256": plan_hash, "qa_plan_id": "service-plan"},
            "source_result": {"path": OPS.relative_repo_path(result_path), "sha256": result_hash},
            "scenario_results": [{"scenario_id": item["scenario_id"], "layer": next(s["layer"] for s in plan["plan_snapshot"]["scenarios"] if s["scenario_id"] == item["scenario_id"]), "status": "passed", "evidence": item["evidence"], "evidence_errors": []} for item in scenarios],
            "evidence": [{"type": "operational_qa_result", "path": OPS.relative_repo_path(result_path), "sha256": result_hash}, *[reference for item in scenarios for reference in item["evidence"]]],
            "exit_criteria": criteria,
            "blocking_defects": [],
            "can_enter_canary": True,
            "can_be_operational_ready": False,
            "investment_decision": False,
            "risk_approval": False,
            "execution_authorization": False,
            "paper_expansion_permitted": False,
            "live_effect": "none",
            "capital_effect": "none",
        }
        decision_path.write_text(json.dumps(decision, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")

        artifact, _, _ = OPS.validate_qa_decision_artifact(
            str(decision_path),
            expected_release_id="service-release",
            expected_target="canary_entry",
        )
        self.assertEqual(artifact["operational_qa_decision_artifact_schema_version"], 2)

        receipt["service"]["state_after"] = "Running"
        receipt_path.write_text(yaml.safe_dump(receipt, sort_keys=False), encoding="utf-8")
        with self.assertRaises(OPS.CliError):
            OPS.validate_qa_decision_artifact(
                str(decision_path),
                expected_release_id="service-release",
                expected_target="canary_entry",
            )

        receipt["service"]["state_after"] = "Stopped"
        receipt_path.write_text(yaml.safe_dump(receipt, sort_keys=False), encoding="utf-8")
        automation_canary_path = self._write(
            "automation-canary.yaml",
            {
                "created_at": "2026-08-10T08:04:00+08:00",
                "automation_canary_schema_version": 2,
                "release_id": "service-release",
                "qa_plan_id": "service-plan",
            },
        )
        rejected_result = copy.deepcopy(result)
        rejected_result["target"] = "operational_ready"
        rejected_result["exit_criteria"]["real_market_canary_verified"] = True
        rejected_result["decision"]["can_be_operational_ready"] = True
        rejected_result["scenario_results"].append(
            {
                "scenario_id": "scenario-real_market_canary",
                "status": "passed",
                "evidence": [{"type": "automation_canary", "path": OPS.relative_repo_path(automation_canary_path), "sha256": OPS.digest(automation_canary_path)}],
            }
        )
        rejected_result_path = self._write("qa-result-operational-ready.yaml", rejected_result)
        rejected_result_hash = OPS.digest(rejected_result_path)
        rejected_id = "operational-qa-decision-" + OPS.digest_bytes(f"{plan_hash}|{rejected_result_hash}|operational_ready".encode("utf-8"))[:20]
        rejected_path = OPS.OPERATIONAL_QA_DECISION_ROOT / f"{rejected_id}.json"
        rejected_decision = copy.deepcopy(decision)
        rejected_decision.update(
            {
                "qa_decision_id": rejected_id,
                "target": "operational_ready",
                "can_be_operational_ready": True,
                "source_result": {"path": OPS.relative_repo_path(rejected_result_path), "sha256": rejected_result_hash},
                "exit_criteria": rejected_result["exit_criteria"],
                "scenario_results": [
                    {"scenario_id": item["scenario_id"], "layer": next(s["layer"] for s in plan["plan_snapshot"]["scenarios"] if s["scenario_id"] == item["scenario_id"]), "status": "passed", "evidence": item["evidence"], "evidence_errors": []}
                    for item in rejected_result["scenario_results"]
                ],
            }
        )
        rejected_decision["evidence"] = [{"type": "operational_qa_result", "path": OPS.relative_repo_path(rejected_result_path), "sha256": rejected_result_hash}, *[reference for item in rejected_result["scenario_results"] for reference in item["evidence"]]]
        rejected_path.write_text(json.dumps(rejected_decision, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
        with self.assertRaises(OPS.CliError):
            OPS.validate_qa_decision_artifact(
                str(rejected_path),
                expected_release_id="service-release",
                expected_target="operational_ready",
            )


if __name__ == "__main__":
    unittest.main()
