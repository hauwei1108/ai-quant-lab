from __future__ import annotations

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
        self.qa_binding_files = {
            "contract": self.contract,
            "automation_definition": self.root / "automation-definition.yaml",
            "context": self.root / "context.yaml",
            "model_policy": self.root / "model-policy.yaml",
            "cost_policy": self.root / "cost-policy.yaml",
        }
        for name, path in self.qa_binding_files.items():
            if name != "contract":
                path.write_text(f"id: {name}\n", encoding="utf-8")
        self.manifest = self.root / "release.yaml"
        self.manifest.write_text(
            yaml.safe_dump(
                {
                    "operational_release_manifest_schema_version": 1,
                    "release_id": "test-release",
                    "version": "1.0.0-rc1",
                    "bindings": [
                        {
                            "name": "binding",
                            "path": "binding.yaml",
                            "sha256": OPS.digest(self.binding),
                        },
                        *[
                            {
                                "name": name,
                                "path": path.name,
                                "sha256": OPS.digest(path),
                            }
                            for name, path in self.qa_binding_files.items()
                        ],
                    ],
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        OPS.command_release_create(Namespace(db=str(self.db), manifest=str(self.manifest)))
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
                            "path": self.manifest.name,
                            "sha256": OPS.digest(self.manifest),
                        },
                    },
                    "scope": {
                        "path": self.binding.name,
                        "sha256": OPS.digest(self.binding),
                    },
                    "required_sessions": ["day", "night", "cross_midnight"],
                    "bindings": {
                        name: {"path": path.name, "sha256": OPS.digest(path)}
                        for name, path in self.qa_binding_files.items()
                    },
                    "layers": {layer: "planned" for layer in qa_layers},
                    "scenarios": [
                        {
                            "scenario_id": f"scenario-{layer}",
                            "layer": layer,
                            "required": True,
                            "execution_environment": "formal-automation",
                            "sessions": ["day", "night", "cross_midnight"],
                            "preconditions": [],
                            "stimulus": "test",
                            "expected_result": "passed",
                            "prohibited_effects": [
                                "investment_decision",
                                "risk",
                                "broker",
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
                "path": self.manifest.name,
                "sha256": OPS.digest(self.manifest),
            },
            "release_builder": "builder-agent",
            "qa_owner": "qa-agent",
            "required_sessions": ["day", "night", "cross_midnight"],
            "bindings": {
                name: {"path": path.name, "sha256": OPS.digest(path)}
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

    def write_runtime_identity_receipt(
        self,
        *,
        actor="qa-agent",
        automation_id="qa-automation",
        thread_id="qa-thread",
    ):
        plan = json.loads(self.qa_plan_artifact.read_text(encoding="utf-8"))
        receipt = {
            "runtime_identity_receipt_schema_version": 1,
            "captured_at": "2026-07-29T00:06:00+08:00",
            "evidence_source": "formal_automation_control_plane",
            "formal_run_id": "formal-run-001",
            "actor": actor,
            "automation_id": automation_id,
            "thread_id": thread_id,
            "project_id": "project-test-001",
            "host_id": "test-host",
            "cwd": str(self.root.resolve()),
            "handler": "ops.qa.runtime-smoke",
            "handler_sha256": OPS.digest(Path(OPS.__file__).resolve()),
            "automation_definition": {
                "sha256": plan["bindings"]["automation_definition"]["sha256"],
            },
            "risk_access": False,
            "broker_access": False,
            "new_risk": False,
            "live_effect": "none",
        }
        target = (
            self.root
            / "workspace"
            / "qa"
            / "evidence"
            / "runtime-identity-receipts"
            / "formal-runtime-identity.json"
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return target

    def write_qa_decision(
        self,
        target="canary_entry",
        *,
        result="passed",
        qa_owner="qa-agent",
        release_id="test-release",
    ):
        canary_entry_decision = None
        if target == "operational_ready" and result == "passed":
            canary_entry_decision = self.write_qa_decision(
                target="canary_entry",
                result="passed",
                qa_owner=qa_owner,
                release_id=release_id,
            )
        plan = json.loads(self.qa_plan_artifact.read_text(encoding="utf-8"))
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
            scenario_status = "passed" if result == "passed" else result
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
        self.assertEqual(release["operational_qa_decisions"], [])
        self.binding.write_text("value: 2\n", encoding="utf-8")
        with self.assertRaises(OPS.CliError) as raised:
            OPS.command_release_verify(
                Namespace(db=str(self.db), release_id="test-release")
            )
        self.assertEqual(raised.exception.error_code, "release_verification_failed")

    def test_retired_draft_does_not_require_pre_freeze_qa_plan(self):
        draft_manifest = self.root / "draft-release.yaml"
        manifest = yaml.safe_load(self.manifest.read_text(encoding="utf-8"))
        manifest["release_id"] = "retired-draft-release"
        draft_manifest.write_text(
            yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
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
        draft_manifest = self.root / "draft-amend-release.yaml"
        draft_manifest.write_text(
            yaml.safe_dump(
                {
                    "operational_release_manifest_schema_version": 1,
                    "release_id": "draft-amend-release",
                    "version": "1.0.0-rc1",
                    "bindings": [
                        {
                            "name": "draft_binding",
                            "path": draft_binding.name,
                            "sha256": OPS.digest(draft_binding),
                        }
                    ],
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        OPS.command_release_create(
            Namespace(db=str(self.db), manifest=str(draft_manifest))
        )
        draft_binding.write_text("value: second\n", encoding="utf-8")
        manifest = yaml.safe_load(draft_manifest.read_text(encoding="utf-8"))
        manifest["bindings"][0]["sha256"] = OPS.digest(draft_binding)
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

    def test_draft_release_binding_amendment_rejects_unscoped_and_retired_release(self):
        draft_binding = self.root / "scoped-draft-binding.yaml"
        draft_binding.write_text("value: first\n", encoding="utf-8")
        draft_manifest = self.root / "scoped-draft-release.yaml"
        draft_manifest.write_text(
            yaml.safe_dump(
                {
                    "operational_release_manifest_schema_version": 1,
                    "release_id": "scoped-draft-release",
                    "version": "1.0.0-rc1",
                    "bindings": [
                        {
                            "name": "scoped_draft_binding",
                            "path": draft_binding.name,
                            "sha256": OPS.digest(draft_binding),
                        }
                    ],
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        OPS.command_release_create(
            Namespace(db=str(self.db), manifest=str(draft_manifest))
        )
        draft_binding.write_text("value: second\n", encoding="utf-8")
        manifest = yaml.safe_load(draft_manifest.read_text(encoding="utf-8"))
        manifest["bindings"][0]["sha256"] = OPS.digest(draft_binding)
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

    def test_qa_runtime_smoke_keeps_claim_tokens_in_memory(self):
        output_root = self.root / "workspace" / "qa" / "evidence" / "runtime-smoke"
        result = OPS.command_qa_runtime_smoke(
            Namespace(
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
            artifact["runtime_identity"]["formal_run_id"], "formal-run-001"
        )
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
                        "creation_verified": False,
                        "configured_status_verified": False,
                        "runtime_verified": False,
                    },
                },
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


if __name__ == "__main__":
    unittest.main()
