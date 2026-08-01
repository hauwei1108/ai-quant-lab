"""正式TMF日／夜盤Automation契約的離線完整週期E2E。

此測試直接複製並驗證Repository目前的版本化契約與Registry綁定，使用臨時
Workspace建立Start、Gate、Terminal、Readiness與Canary。它不啟動Codex
Scheduler、不登入券商、不建立正式或Simulation委託，也不替代市場時段證據。
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import tempfile
import unittest
from argparse import Namespace
from datetime import datetime, timedelta
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[3]


def load_report_module():
    spec = importlib.util.spec_from_file_location(
        "operational_cycle_e2e_report",
        REPOSITORY_ROOT / "tools" / "report" / "bin" / "report.py",
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


REPORT = load_report_module()


class TmfOperationalCycleE2ETests(unittest.TestCase):
    DAY_REQUIRED = [
        "day-pre-market",
        "day-open-state-gate",
        "day-close-state-gate",
        "day-post-market",
    ]
    NIGHT_REQUIRED = [
        "night-pre-session",
        "night-entry-state-gate",
        "night-force-flat-precheck",
        "night-force-flat-primary",
        "night-force-flat-safety",
        "night-zero-exposure-verification",
        "night-post-session",
    ]
    ALL_SCHEDULES = DAY_REQUIRED + [
        "day-exposure-monitor",
    ] + NIGHT_REQUIRED + [
        "night-exposure-monitor",
    ]

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.originals = {
            "ROOT": REPORT.ROOT,
            "AUTOMATION_CONTRACT_ROOT": REPORT.AUTOMATION_CONTRACT_ROOT,
            "AUTOMATION_RUN_LEDGER_ROOT": REPORT.AUTOMATION_RUN_LEDGER_ROOT,
            "AUTOMATION_READINESS_ROOT": REPORT.AUTOMATION_READINESS_ROOT,
            "AUTOMATION_CANARY_ROOT": REPORT.AUTOMATION_CANARY_ROOT,
            "AUTOMATION_WATCHDOG_ROOT": REPORT.AUTOMATION_WATCHDOG_ROOT,
            "AUTOMATION_CONTROL_PLANE_ROOT": REPORT.AUTOMATION_CONTROL_PLANE_ROOT,
            "AUTOMATION_CONFIG_ROOT": REPORT.AUTOMATION_CONFIG_ROOT,
            "AUTOMATION_CONFIG_SNAPSHOT_ROOT": REPORT.AUTOMATION_CONFIG_SNAPSHOT_ROOT,
            "OPERATIONAL_QA_PLAN_ROOT": REPORT.OPERATIONAL_QA_PLAN_ROOT,
            "OPERATIONAL_QA_DECISION_ROOT": REPORT.OPERATIONAL_QA_DECISION_ROOT,
            "now": REPORT.now,
        }
        REPORT.ROOT = self.root
        REPORT.AUTOMATION_CONTRACT_ROOT = (
            self.root / "workspace" / "automation" / "contracts"
        )
        REPORT.AUTOMATION_RUN_LEDGER_ROOT = (
            self.root / "workspace" / "automation" / "run-ledger"
        )
        REPORT.AUTOMATION_READINESS_ROOT = (
            self.root / "workspace" / "automation" / "readiness"
        )
        REPORT.AUTOMATION_CANARY_ROOT = (
            self.root / "workspace" / "automation" / "canary"
        )
        REPORT.AUTOMATION_WATCHDOG_ROOT = (
            self.root / "workspace" / "automation" / "watchdog"
        )
        REPORT.AUTOMATION_CONTROL_PLANE_ROOT = (
            self.root / "workspace" / "automation" / "control-plane"
        )
        REPORT.AUTOMATION_CONFIG_ROOT = self.root / "automation-config"
        REPORT.AUTOMATION_CONFIG_SNAPSHOT_ROOT = (
            self.root / "workspace" / "automation" / "config-snapshots"
        )
        REPORT.OPERATIONAL_QA_PLAN_ROOT = (
            self.root / "workspace" / "qa" / "test-plans"
        )
        REPORT.OPERATIONAL_QA_DECISION_ROOT = (
            self.root / "workspace" / "qa" / "decisions"
        )
        registry = self.root / "tools" / "REGISTRY.yaml"
        registry.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPOSITORY_ROOT / "tools" / "REGISTRY.yaml", registry)
        self.contract = (
            REPORT.AUTOMATION_CONTRACT_ROOT / "tmf-experimental-paper-1.7.0.yaml"
        )
        self.contract.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(
            REPOSITORY_ROOT
            / "workspace"
            / "automation"
            / "contracts"
            / "tmf-experimental-paper-1.7.0.yaml",
            self.contract,
        )
        registry_value = REPORT.load_yaml(registry, "測試Registry")
        for automation_id, registry_key in (
            (
                "ai-quant-lab-tmf-experimental-paper",
                "tmf_experimental_paper_intraday_exposure_monitor",
            ),
            (
                "ai-quant-lab-tmf-experimental-paper-3",
                "tmf_night_experimental_paper_exposure_monitor",
            ),
        ):
            config = {
                "version": 1,
                "id": automation_id,
                "kind": "cron",
                "name": f"{automation_id} test",
                "prompt": "離線E2E控制面測試，不啟動Scheduler或券商",
                "status": "ACTIVE",
                "rrule": "FREQ=WEEKLY;BYDAY=MO;BYHOUR=8;BYMINUTE=0",
                "model": "gpt-5.6-terra",
                "reasoning_effort": "high",
                "execution_environment": "local",
            }
            config_path = (
                REPORT.AUTOMATION_CONFIG_ROOT / automation_id / "automation.toml"
            )
            config_path.parent.mkdir(parents=True, exist_ok=True)
            config_path.write_text(
                "\n".join(
                    [
                        'version = 1',
                        f'id = "{automation_id}"',
                        'kind = "cron"',
                        f'name = "{automation_id} test"',
                        'prompt = "離線E2E控制面測試，不啟動Scheduler或券商"',
                        'status = "ACTIVE"',
                        'rrule = "FREQ=WEEKLY;BYDAY=MO;BYHOUR=8;BYMINUTE=0"',
                        'model = "gpt-5.6-terra"',
                        'reasoning_effort = "high"',
                        'execution_environment = "local"',
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            registry_value["automations"][registry_key][
                "automation_definition_sha256"
            ] = REPORT.automation_definition_hash(config)
        registry.write_text(
            REPORT.yaml.safe_dump(
                registry_value,
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        _, _, _, schedules = REPORT.load_automation_contract(str(self.contract))
        self.schedules = schedules
        self.assertEqual(set(self.ALL_SCHEDULES), set(schedules))
        self.qa_decision = self.create_qa_decision()

    def create_qa_decision(self):
        fixture = self.root / "qa-fixture"
        fixture.mkdir()
        automation_id = "tmf-e2e-qa-runtime"
        bindings = {
            "contract": self.contract,
            "automation_definition": fixture / "automation-definition.yaml",
            "context": fixture / "context.yaml",
            "model_policy": fixture / "model-policy.yaml",
            "cost_policy": fixture / "cost-policy.yaml",
        }
        for name, path in bindings.items():
            if name != "contract":
                value = (
                    {"automation": {"id": automation_id}}
                    if name == "automation_definition"
                    else {"id": name}
                )
                path.write_text(
                    REPORT.yaml.safe_dump(value, allow_unicode=True, sort_keys=False),
                    encoding="utf-8",
                )
        definition_reference = {
            "path": bindings["automation_definition"].relative_to(
                self.root
            ).as_posix(),
            "sha256": REPORT.digest(bindings["automation_definition"]),
        }
        config_definition_sha256 = REPORT.hashlib.sha256(
            b"tmf-e2e-toml-definition"
        ).hexdigest()
        transition_sha256 = REPORT.hashlib.sha256(
            b"tmf-e2e-transition-lineage"
        ).hexdigest()
        pre_trigger = fixture / "pre-trigger-observation.json"
        pre_trigger.write_text(
            json.dumps(
                {
                    "automation_control_plane_observation_schema_version": 1,
                    "automation_id": automation_id,
                    "observed_at": "2026-07-23T23:55:00+08:00",
                    "automation_definition": definition_reference,
                    "configuration_verified": True,
                    "runtime_verified": False,
                    "configuration": {
                        "status": "PAUSED",
                        "sha256": REPORT.hashlib.sha256(
                            b"tmf-e2e-pre-trigger-config"
                        ).hexdigest(),
                        "definition_sha256": config_definition_sha256,
                        "transition_lineage_sha256": transition_sha256,
                        "transition_lineage_dynamic_fields": [
                            "status",
                            "updated_at",
                        ],
                    },
                    "checks": [
                        {
                            "rule": "definition_sha256_matches_registry",
                            "passed": True,
                            "actual": config_definition_sha256,
                            "limit": config_definition_sha256,
                        }
                    ],
                    "new_risk_permitted": False,
                    "capital_effect": "none",
                }
            )
            + "\n",
            encoding="utf-8",
        )
        bindings["automation_config_observation"] = pre_trigger
        scope = fixture / "scope.yaml"
        scope.write_text("scope_id: e2e\n", encoding="utf-8")
        manifest = fixture / "release.yaml"
        manifest.write_text(
            REPORT.yaml.safe_dump(
                {
                    "operational_release_manifest_schema_version": 1,
                    "release_id": "tmf-e2e-release",
                    "version": "1.0.0-rc1",
                    "bindings": [
                        {
                            "name": name,
                            "path": path.relative_to(self.root).as_posix(),
                            "sha256": REPORT.digest(path),
                        }
                        for name, path in bindings.items()
                        if name != "automation_config_observation"
                    ],
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        layers = [
            "requirements_and_contract",
            "cli_and_database",
            "offline_replay",
            "formal_automation_runtime_smoke",
            "failure_injection_and_alerting",
            "accelerated_e2e",
            "real_market_canary",
        ]
        plan = fixture / "qa-plan.yaml"
        plan.write_text(
            REPORT.yaml.safe_dump(
                {
                    "operational_qa_test_plan_schema_version": 1,
                    "qa_plan_id": "tmf-e2e-plan",
                    "created_at": "2026-07-24T00:00:00+08:00",
                    "owner": "Operational QA Agent",
                    "status": "frozen",
                    "independence": {
                        "release_builder": "e2e-builder",
                        "qa_owner": "e2e-independent-qa",
                        "same_actor": False,
                        "verified": True,
                    },
                    "release": {
                        "release_id": "tmf-e2e-release",
                        "manifest": {
                            "path": manifest.relative_to(self.root).as_posix(),
                            "sha256": REPORT.digest(manifest),
                        },
                    },
                    "scope": {
                        "path": scope.relative_to(self.root).as_posix(),
                        "sha256": REPORT.digest(scope),
                    },
                    "required_sessions": ["day", "night", "cross_midnight"],
                    "bindings": {
                        name: {
                            "path": path.relative_to(self.root).as_posix(),
                            "sha256": REPORT.digest(path),
                        }
                        for name, path in bindings.items()
                    },
                    "layers": {layer: "planned" for layer in layers},
                    "scenarios": [
                        {
                            "scenario_id": (
                                REPORT.AUTOMATION_RUNTIME_SCENARIO_ID
                                if layer == "formal_automation_runtime_smoke"
                                else f"scenario-{layer}"
                            ),
                            "layer": layer,
                            "required": True,
                            "execution_environment": "formal-automation",
                            "sessions": ["day", "night", "cross_midnight"],
                            "preconditions": [],
                            "stimulus": "e2e",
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
                        for layer in layers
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
        REPORT.now = lambda: "2026-07-24T00:05:00+08:00"
        plan_payload, plan_code = REPORT.command_operational_qa_plan(
            Namespace(plan=str(plan))
        )
        self.assertEqual(plan_code, 0)
        plan_artifact = Path(plan_payload["data"]["artifact"])
        scenario_results = []
        evidence_dir = fixture / "evidence"
        evidence_dir.mkdir()
        for index, layer in enumerate(layers[:-1]):
            evidence = evidence_dir / f"{index:02d}.json"
            evidence_references = []
            if layer == "formal_automation_runtime_smoke":
                frozen_plan = json.loads(plan_artifact.read_text(encoding="utf-8"))
                plan_reference = {
                    "path": plan_artifact.relative_to(self.root).as_posix(),
                    "sha256": REPORT.digest(plan_artifact),
                    "qa_plan_id": frozen_plan["qa_plan_id"],
                }
                pre_reference = frozen_plan["bindings"][
                    "automation_config_observation"
                ]
                pre_document = json.loads(
                    (self.root / pre_reference["path"]).read_text(encoding="utf-8")
                )
                pre_config = pre_document["configuration"]
                active_sha = REPORT.hashlib.sha256(
                    b"tmf-e2e-active-config"
                ).hexdigest()
                lineage = {
                    "binding_mode": "runtime_transition_lineage",
                    "pre_trigger_status": "PAUSED",
                    "pre_trigger_exact_sha256": pre_config["sha256"],
                    "current_status": "ACTIVE",
                    "current_exact_sha256": active_sha,
                    "normalized_definition_sha256": pre_config[
                        "definition_sha256"
                    ],
                    "transition_lineage_sha256": pre_config[
                        "transition_lineage_sha256"
                    ],
                    "allowed_dynamic_fields": ["status", "updated_at"],
                    "post_runtime_required_status": "PAUSED",
                    "post_runtime_paused_observation_required": True,
                }
                zero = {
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
                }
                runtime_document = {
                    "ops_qa_runtime_smoke_artifact_schema_version": 2,
                    "artifact_id": "tmf-e2e-runtime",
                    "created_at": "2026-07-24T01:00:00+08:00",
                    "release_id": "tmf-e2e-release",
                    "qa_plan": plan_reference,
                    "automation_id": automation_id,
                    "decision": "passed",
                    "runtime_identity": {
                        "formal_runtime_identity_verified": True,
                        "release_id": "tmf-e2e-release",
                        "scenario_id": REPORT.AUTOMATION_RUNTIME_SCENARIO_ID,
                        "qa_plan": plan_reference,
                        "automation_id": automation_id,
                        "automation_definition": definition_reference,
                        "configured_status": "ACTIVE",
                        "configured_status_phase": "bounded_trigger",
                        "pre_trigger_config_sha256": pre_config["sha256"],
                        "current_config_sha256": active_sha,
                        "normalized_automation_definition_sha256": (
                            REPORT.hashlib.sha256(
                                b"tmf-e2e-versioned-definition"
                            ).hexdigest()
                        ),
                        "pre_trigger_configuration_observation": {
                            "path": pre_reference["path"],
                            "sha256": pre_reference["sha256"],
                            "configuration_sha256": pre_config["sha256"],
                            "configuration_definition_sha256": pre_config[
                                "definition_sha256"
                            ],
                            "transition_lineage_sha256": pre_config[
                                "transition_lineage_sha256"
                            ],
                        },
                        "configuration_transition_lineage": lineage,
                        "post_runtime_paused_observation_required": True,
                        "post_runtime_paused_observation_verified": False,
                        "zero_transaction_authority": zero,
                    },
                    "investment_decision": False,
                    "risk_access": False,
                    "broker_access": False,
                    "new_risk": False,
                    "live_effect": "none",
                }
                runtime_path = evidence_dir / "formal-runtime.json"
                runtime_path.write_text(
                    json.dumps(runtime_document) + "\n",
                    encoding="utf-8",
                )
                paused_document = {
                    "automation_control_plane_observation_schema_version": 1,
                    "observation_id": "tmf-e2e-post-paused",
                    "observed_at": "2026-07-24T01:05:00+08:00",
                    "automation_id": automation_id,
                    "automation_definition": definition_reference,
                    "configuration_verified": True,
                    "runtime_verified": False,
                    "configuration": {
                        "status": "PAUSED",
                        "sha256": REPORT.hashlib.sha256(
                            b"tmf-e2e-post-paused-config"
                        ).hexdigest(),
                        "definition_sha256": config_definition_sha256,
                        "transition_lineage_sha256": transition_sha256,
                        "transition_lineage_dynamic_fields": [
                            "status",
                            "updated_at",
                        ],
                    },
                    "new_risk_permitted": False,
                    "capital_effect": "none",
                }
                paused_path = evidence_dir / "formal-post-paused.json"
                paused_path.write_text(
                    json.dumps(paused_document) + "\n",
                    encoding="utf-8",
                )
                evidence_references = [
                    {
                        "type": "ops_qa_runtime_smoke",
                        "path": runtime_path.relative_to(self.root).as_posix(),
                        "sha256": REPORT.digest(runtime_path),
                    },
                    {
                        "type": "automation_config_inspection",
                        "path": paused_path.relative_to(self.root).as_posix(),
                        "sha256": REPORT.digest(paused_path),
                    },
                ]
            else:
                evidence.write_text(
                    json.dumps(
                        {
                            "created_at": "2026-07-24T01:00:00+08:00",
                            "status": "passed",
                        }
                    ),
                    encoding="utf-8",
                )
                evidence_references = [
                    {
                        "type": "operational_qa_test_evidence",
                        "path": evidence.relative_to(self.root).as_posix(),
                        "sha256": REPORT.digest(evidence),
                    }
                ]
            scenario_results.append(
                {
                    "scenario_id": (
                        REPORT.AUTOMATION_RUNTIME_SCENARIO_ID
                        if layer == "formal_automation_runtime_smoke"
                        else f"scenario-{layer}"
                    ),
                    "status": "passed",
                    "evidence": evidence_references,
                }
            )
        result = fixture / "qa-result.yaml"
        result.write_text(
            REPORT.yaml.safe_dump(
                {
                    "operational_qa_result_schema_version": 1,
                    "qa_result_id": "tmf-e2e-canary-entry",
                    "created_at": "2026-07-24T01:30:00+08:00",
                    "target": "canary_entry",
                    "qa_owner": "e2e-independent-qa",
                    "plan": {
                        "path": plan_artifact.relative_to(self.root).as_posix(),
                        "sha256": REPORT.digest(plan_artifact),
                    },
                    "release_id": "tmf-e2e-release",
                    "scenario_results": scenario_results,
                    "exit_criteria": {
                        "all_required_scenarios_passed": True,
                        "formal_runtime_identity_verified": True,
                        "runtime_write_verified": True,
                        "retry_idempotency_verified": True,
                        "no_cycle_watchdog_verified": True,
                        "independent_alert_delivery_verified": True,
                        "day_night_cross_midnight_e2e_verified": True,
                        "post_runtime_paused_observation_verified": True,
                        "regression_passed": True,
                        "audit_passed": True,
                        "real_market_canary_verified": False,
                    },
                    "decision": {
                        "result": "passed",
                        "blocking_defects": [],
                        "can_enter_canary": True,
                        "can_be_operational_ready": False,
                    },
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
        decision_payload, decision_code = REPORT.command_operational_qa(
            Namespace(result=str(result))
        )
        self.assertEqual(decision_code, 0)
        REPORT.now = self.originals["now"]
        return Path(decision_payload["data"]["artifact"])

    def tearDown(self):
        for name, value in self.originals.items():
            setattr(REPORT, name, value)
        self.temporary.cleanup()

    @staticmethod
    def scheduled_at(cycle: str, definition: dict) -> datetime:
        base = datetime.fromisoformat(f"{cycle}T00:00:00+08:00")
        if definition.get("scheduled_time") is None:
            if definition["schedule_id"] == "day-exposure-monitor":
                return base.replace(hour=9)
            return base.replace(hour=16)
        hour, minute = map(int, definition["scheduled_time"].split(":"))
        return (base + timedelta(days=int(definition.get("cycle_day_offset", 0)))).replace(
            hour=hour,
            minute=minute,
        )

    def set_clock(self, observed_at: datetime) -> None:
        REPORT.now = lambda: observed_at.isoformat()

    def start_schedule(
        self,
        cycle: str,
        schedule_id: str,
        *,
        delay_seconds: int = 10,
    ) -> tuple[dict, datetime]:
        definition = self.schedules[schedule_id]
        scheduled_at = self.scheduled_at(cycle, definition)
        self.set_clock(scheduled_at + timedelta(seconds=delay_seconds))
        result, code = REPORT.command_automation_run(
            Namespace(
                contract=str(self.contract),
                cycle=cycle,
                schedule_id=schedule_id,
                scheduled_at=scheduled_at.isoformat(),
                phase="start",
                start_record=None,
                outcome=None,
                run_artifact=None,
                gate_record=None,
                new_risk_attempted=False,
                control_plane_status="not_applicable",
                control_plane_record=None,
                transaction_state=None,
                governance_state=None,
            )
        )
        return {"payload": result, "code": code}, scheduled_at

    def terminal_schedule(
        self,
        cycle: str,
        schedule_id: str,
        start: dict,
        scheduled_at: datetime,
        *,
        outcome: str,
        gate_record: str | None = None,
        new_risk_attempted: bool = False,
        control_plane_status: str = "not_applicable",
        control_plane_record: str | None = None,
        transaction_state: str | None = None,
        governance_state: str = "async_pending",
        terminal_delay_seconds: int = 60,
    ) -> dict:
        run_artifact = (
            self.root
            / "workspace"
            / "runs"
            / f"{cycle}-{schedule_id}.json"
        )
        run_artifact.parent.mkdir(parents=True, exist_ok=True)
        run_artifact.write_text(
            json.dumps(
                {
                    "run_schema_version": 1,
                    "cycle": cycle,
                    "schedule_id": schedule_id,
                    "status": outcome,
                    "agents": ["Market", "Portfolio", "Risk", "Execution", "Review"],
                    "cli_only": True,
                    "production_accessed": False,
                    "simulation_accessed": False,
                    "capital_effect": "none",
                },
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        self.set_clock(scheduled_at + timedelta(seconds=terminal_delay_seconds))
        result, code = REPORT.command_automation_run(
            Namespace(
                contract=str(self.contract),
                cycle=cycle,
                schedule_id=schedule_id,
                scheduled_at=None,
                phase="terminal",
                start_record=start["data"]["artifact"],
                outcome=outcome,
                run_artifact=str(run_artifact),
                gate_record=gate_record,
                new_risk_attempted=new_risk_attempted,
                control_plane_status=control_plane_status,
                control_plane_record=control_plane_record,
                transaction_state=transaction_state,
                governance_state=governance_state,
            )
        )
        return {"payload": result, "code": code}

    def gate_schedule(
        self,
        cycle: str,
        schedule_id: str,
        start: dict,
        scheduled_at: datetime,
        *,
        dependency_records: list[str] | None = None,
        control_plane_status: str = "verified_active",
    ) -> tuple[dict, str | None]:
        control_plane_record = None
        if control_plane_status == "verified_active":
            automation_id = self.schedules[schedule_id][
                "control_plane_automation_id"
            ]
            requested_at = scheduled_at + timedelta(seconds=20)
            self.set_clock(requested_at)
            confirmation, confirmation_code = (
                REPORT.command_automation_control_plane_confirm(
                    Namespace(
                        automation_id=automation_id,
                        expected_status="ACTIVE",
                        official_update_result="succeeded",
                        requested_at=requested_at.isoformat(),
                    )
                )
            )
            self.assertEqual(confirmation_code, 0)
            control_plane_record = confirmation["data"]["artifact"]
            confirmation_value = REPORT.load_json(
                Path(control_plane_record),
                "控制面確認",
            )
            snapshot_value = REPORT.load_json(
                self.root / confirmation_value["configuration"]["path"],
                "去識別Automation設定快照",
            )
            self.assertEqual(
                snapshot_value["source_path"],
                f"$CODEX_HOME/automations/{automation_id}/automation.toml",
            )
            self.assertNotIn("Users", snapshot_value["source_path"])
        self.set_clock(scheduled_at + timedelta(seconds=30))
        result, code = REPORT.command_automation_gate(
            Namespace(
                contract=str(self.contract),
                cycle=cycle,
                schedule_id=schedule_id,
                start_record=start["data"]["artifact"],
                control_plane_status=control_plane_status,
                control_plane_record=control_plane_record,
                dependency_record=dependency_records or [],
                new_risk=True,
            )
        )
        return {"payload": result, "code": code}, control_plane_record

    def run_complete_cycle(self, cycle: str) -> tuple[dict, dict]:
        terminals: dict[str, str] = {}
        for schedule_id in self.ALL_SCHEDULES:
            started, scheduled_at = self.start_schedule(cycle, schedule_id)
            self.assertEqual(started["code"], 0, schedule_id)
            start_payload = started["payload"]
            gate_record = None
            new_risk_attempted = False
            control_plane_status = "not_applicable"
            control_plane_record = None
            if schedule_id == "day-pre-market":
                gated, control_plane_record = self.gate_schedule(
                    cycle,
                    schedule_id,
                    start_payload,
                    scheduled_at,
                )
                self.assertEqual(gated["code"], 0)
                gate_record = gated["payload"]["data"]["artifact"]
                new_risk_attempted = True
                control_plane_status = "verified_active"
            elif schedule_id == "night-entry-state-gate":
                gated, control_plane_record = self.gate_schedule(
                    cycle,
                    schedule_id,
                    start_payload,
                    scheduled_at,
                    dependency_records=[terminals["night-pre-session"]],
                )
                self.assertEqual(gated["code"], 0)
                gate_record = gated["payload"]["data"]["artifact"]
                new_risk_attempted = True
                control_plane_status = "verified_active"
            outcome = (
                "skipped_no_exposure"
                if schedule_id in {
                    "day-exposure-monitor",
                    "night-exposure-monitor",
                }
                else "completed"
            )
            if outcome == "skipped_no_exposure":
                transaction_state = "safe_cash"
            elif schedule_id in {
                "day-post-market",
                "night-force-flat-primary",
                "night-force-flat-safety",
                "night-zero-exposure-verification",
                "night-post-session",
            }:
                transaction_state = "flat_reconciled"
            elif new_risk_attempted:
                transaction_state = "protected_exposure_monitored"
            else:
                transaction_state = "safe_cash"
            terminal = self.terminal_schedule(
                cycle,
                schedule_id,
                start_payload,
                scheduled_at,
                outcome=outcome,
                gate_record=gate_record,
                new_risk_attempted=new_risk_attempted,
                control_plane_status=control_plane_status,
                control_plane_record=control_plane_record,
                transaction_state=transaction_state,
            )
            self.assertEqual(terminal["code"], 0, schedule_id)
            terminals[schedule_id] = terminal["payload"]["data"]["artifact"]

        self.set_clock(datetime.fromisoformat(f"{cycle}T19:00:00+08:00"))
        day, day_code = REPORT.command_automation_readiness(
            Namespace(
                contract=str(self.contract),
                cycle=cycle,
                label="日盤",
                required=self.DAY_REQUIRED,
                qa_decision=str(self.qa_decision),
            )
        )
        night, night_code = REPORT.command_automation_readiness(
            Namespace(
                contract=str(self.contract),
                cycle=cycle,
                label="夜盤",
                required=self.NIGHT_REQUIRED,
                qa_decision=str(self.qa_decision),
            )
        )
        self.assertEqual((day_code, night_code), (0, 0))
        return day, night

    def test_exact_contract_three_complete_day_and_night_cycles_pass_canary(self):
        for cycle in ("2026-07-27", "2026-07-28", "2026-07-29"):
            day, night = self.run_complete_cycle(cycle)
            self.assertEqual(day["data"]["decision"], "operational_ready")
            self.assertEqual(night["data"]["decision"], "operational_ready")
        self.set_clock(datetime.fromisoformat("2026-07-30T08:00:00+08:00"))
        day_canary, day_code = REPORT.command_automation_canary(
            Namespace(
                contract=str(self.contract),
                label="日盤",
                required=self.DAY_REQUIRED,
                qa_decision=str(self.qa_decision),
            )
        )
        night_canary, night_code = REPORT.command_automation_canary(
            Namespace(
                contract=str(self.contract),
                label="夜盤",
                required=self.NIGHT_REQUIRED,
                qa_decision=str(self.qa_decision),
            )
        )
        self.assertEqual((day_code, night_code), (0, 0))
        self.assertEqual(day_canary["data"]["decision"], "canary_passed")
        self.assertEqual(night_canary["data"]["decision"], "canary_passed")
        self.assertFalse(day_canary["data"]["new_risk_permitted"])
        self.assertFalse(night_canary["data"]["paper_expansion_permitted"])

    def test_missing_fixed_schedule_blocks_operational_readiness(self):
        cycle = "2026-07-29"
        for schedule_id in self.DAY_REQUIRED[:-1]:
            started, scheduled_at = self.start_schedule(cycle, schedule_id)
            self.assertEqual(started["code"], 0)
            terminal = self.terminal_schedule(
                cycle,
                schedule_id,
                started["payload"],
                scheduled_at,
                outcome="completed",
                transaction_state=(
                    "flat_reconciled"
                    if schedule_id == "day-post-market"
                    else "safe_cash"
                ),
            )
            self.assertEqual(terminal["code"], 0)
        self.set_clock(datetime.fromisoformat("2026-07-29T19:00:00+08:00"))
        readiness, code = REPORT.command_automation_readiness(
            Namespace(
                contract=str(self.contract),
                cycle=cycle,
                label="日盤",
                required=self.DAY_REQUIRED,
                qa_decision=str(self.qa_decision),
            )
        )
        self.assertEqual(code, 5)
        self.assertEqual(readiness["data"]["decision"], "operational_not_ready")
        failed = [
            item
            for item in readiness["data"]["checks"]
            if item["schedule_id"] == "day-post-market" and not item["passed"]
        ]
        self.assertEqual(len(failed), 5)

    def test_late_night_force_flat_cannot_be_counted_as_complete_cycle(self):
        cycle = "2026-07-29"
        started, scheduled_at = self.start_schedule(
            cycle,
            "night-force-flat-primary",
            delay_seconds=181,
        )
        self.assertEqual(started["code"], 5)
        terminal = self.terminal_schedule(
            cycle,
            "night-force-flat-primary",
            started["payload"],
            scheduled_at,
            outcome="failed_closed",
            transaction_state="unsafe_or_unknown",
            terminal_delay_seconds=150,
        )
        self.assertEqual(terminal["code"], 5)
        self.set_clock(datetime.fromisoformat("2026-07-30T05:10:00+08:00"))
        readiness, code = REPORT.command_automation_readiness(
            Namespace(
                contract=str(self.contract),
                cycle=cycle,
                label="夜盤",
                required=self.NIGHT_REQUIRED,
                qa_decision=str(self.qa_decision),
            )
        )
        self.assertEqual(code, 5)
        self.assertEqual(readiness["data"]["decision"], "operational_not_ready")
        force_flat_start = next(
            item
            for item in readiness["data"]["checks"]
            if item["schedule_id"] == "night-force-flat-primary"
            and item["rule"] == "exactly_one_timed_start"
        )
        self.assertFalse(force_flat_start["passed"])

    def test_control_plane_unknown_blocks_new_night_risk(self):
        cycle = "2026-07-29"
        pre_started, pre_scheduled = self.start_schedule(cycle, "night-pre-session")
        pre_terminal = self.terminal_schedule(
            cycle,
            "night-pre-session",
            pre_started["payload"],
            pre_scheduled,
            outcome="completed",
            transaction_state="safe_cash",
        )
        self.assertEqual(pre_terminal["code"], 0)
        entry_started, entry_scheduled = self.start_schedule(
            cycle,
            "night-entry-state-gate",
        )
        gated, control_plane_record = self.gate_schedule(
            cycle,
            "night-entry-state-gate",
            entry_started["payload"],
            entry_scheduled,
            dependency_records=[pre_terminal["payload"]["data"]["artifact"]],
            control_plane_status="unknown",
        )
        self.assertEqual(gated["code"], 5)
        self.assertFalse(gated["payload"]["data"]["new_risk_permitted"])
        self.assertIsNone(control_plane_record)

    def test_semantic_failure_is_not_counted_even_when_terminal_is_timely(self):
        cycle = "2026-07-29"
        started, scheduled_at = self.start_schedule(
            cycle,
            "day-open-state-gate",
        )
        terminal = self.terminal_schedule(
            cycle,
            "day-open-state-gate",
            started["payload"],
            scheduled_at,
            outcome="control_plane_unknown",
            transaction_state="safe_cash",
            governance_state="async_failed",
        )
        self.assertEqual(terminal["code"], 0)
        self.set_clock(datetime.fromisoformat("2026-07-29T09:00:00+08:00"))
        readiness, code = REPORT.command_automation_readiness(
            Namespace(
                contract=str(self.contract),
                cycle=cycle,
                label="日盤狀態語意",
                required=["day-open-state-gate"],
                qa_decision=str(self.qa_decision),
            )
        )
        self.assertEqual(code, 5)
        semantic = next(
            item
            for item in readiness["data"]["checks"]
            if item["rule"] == "terminal_outcome_semantically_successful"
        )
        self.assertFalse(semantic["passed"])

    def test_transaction_terminal_is_immutable_when_async_governance_fails(self):
        cycle = "2026-07-29"
        started, scheduled_at = self.start_schedule(
            cycle,
            "night-zero-exposure-verification",
        )
        terminal = self.terminal_schedule(
            cycle,
            "night-zero-exposure-verification",
            started["payload"],
            scheduled_at,
            outcome="completed",
            transaction_state="flat_reconciled",
            governance_state="async_failed",
        )
        self.assertEqual(terminal["code"], 0)
        terminal_artifact = REPORT.load_json(
            Path(terminal["payload"]["data"]["artifact"]),
            "交易安全終態",
        )
        self.assertTrue(terminal_artifact["transaction_terminal_complete"])
        self.assertEqual(terminal_artifact["governance_state"], "async_failed")
        self.assertTrue(
            terminal_artifact[
                "asynchronous_governance_may_not_rewrite_transaction_terminal"
            ]
        )
        self.set_clock(datetime.fromisoformat("2026-07-30T05:05:00+08:00"))
        readiness, code = REPORT.command_automation_readiness(
            Namespace(
                contract=str(self.contract),
                cycle=cycle,
                label="夜盤交易安全",
                required=["night-zero-exposure-verification"],
                qa_decision=str(self.qa_decision),
            )
        )
        self.assertEqual(code, 0)
        self.assertEqual(readiness["data"]["decision"], "operational_ready")
