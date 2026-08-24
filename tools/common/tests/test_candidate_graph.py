"""Candidate graph validation tests."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import yaml

from tools.common.candidate_graph import (
    ArtifactReference,
    CandidateGraphError,
    load_candidate_graph,
)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical_hash(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()


class CandidateGraphTests(unittest.TestCase):
    release_id = "paper-release-rc4"

    def write_graph(self, root: Path) -> tuple[Path, dict]:
        contract = root / "workspace/automation/contracts/paper.yaml"
        contract.parent.mkdir(parents=True)
        contract.write_text(
            yaml.safe_dump(
                {
                    "automation_validation_contract_schema_version": 2,
                    "runtime_release": {"release_id": self.release_id},
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        prompt_root = root / "workspace/automation/prompts"
        prompt_root.mkdir(parents=True)
        qa_prompt = prompt_root / "qa.md"
        qa_prompt.write_text(f"Validate {self.release_id}; no trading.\n", encoding="utf-8")
        paper_prompt = prompt_root / "premarket.md"
        paper_prompt.write_text("Submit one bounded Paper decision.\n", encoding="utf-8")

        definition_root = root / "workspace/automation/definitions"
        definition_root.mkdir(parents=True)
        qa_definition = definition_root / "qa.yaml"
        qa_automation = {
            "id": "qa-runtime",
            "name": "QA Runtime",
            "kind": "cron",
            "rrule": "FREQ=DAILY;BYHOUR=23",
            "timezone": "Asia/Taipei",
            "model": "gpt-test",
            "reasoning_effort": "high",
            "notification_policy": "failed_runs_only",
            "execution_environment": "local",
            "target_type": "project",
            "project_id": "project-test",
            "host_id": "local",
            "cwd": str(root),
            "handler": "ops qa runtime-smoke",
            "sandbox": "workspace-write",
            "windows_sandbox": "standard",
            "approval_policy": "never",
            "desired_status": "PAUSED",
        }
        qa_definition.write_text(
            yaml.safe_dump(
                {
                    "automation_definition_record_schema_version": 1,
                    "release_id": self.release_id,
                    "contract": {
                        "path": contract.relative_to(root).as_posix(),
                        "sha256": digest(contract),
                    },
                    "prompt": {
                        "path": qa_prompt.relative_to(root).as_posix(),
                        "sha256": digest(qa_prompt),
                    },
                    "automation": qa_automation,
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
                sort_keys=False,
            ),
            encoding="utf-8",
        )

        paper_definition = definition_root / "premarket.yaml"
        paper_definition.write_text(
            yaml.safe_dump(
                {
                    "schema_version": 2,
                    "automation_key": "agent-paper-premarket",
                    "contract": contract.relative_to(root).as_posix(),
                    "control_plane_id": "paper-premarket",
                    "status": "PAUSED_PENDING_OPERATIONAL_RELEASE",
                    "project": str(root),
                    "cwd": str(root),
                    "timezone": "Asia/Taipei",
                    "schedule": {
                        "kind": "aws_systemd_timer",
                        "weekdays_at": ["08:15"],
                        "persistent_catch_up_before_deadline": True,
                        "retry_contract": "one_immediate_automatic_retry_before_08_35_then_cash",
                    },
                    "model": "gpt-test",
                    "reasoning_effort": "high",
                    "notification_policy": "failed_runs_only",
                    "prompt_file": paper_prompt.relative_to(root).as_posix(),
                    "prompt_sha256": digest(paper_prompt),
                    "authority": {
                        "investment_decision": "tmf_foreign_options_agreement_only_or_cash",
                        "risk_approval": False,
                        "broker": False,
                        "simulation": False,
                        "live": False,
                        "maximum_contracts": 1,
                        "maximum_planned_loss_twd": 4000,
                        "eligible_strategy_id": "tmf-foreign-options-agreement-only",
                        "eligible_strategy_version": "0.1.0",
                        "maximum_switches_per_day": 0,
                    },
                    "transport": {
                        "cli": "ops paper-decision submit",
                        "service": "aiql-agent-paper-decision-premarket.service",
                        "input": "immutable_sanitized_local_snapshot",
                        "decision": "isolated_codex_container_then_operational_validator",
                        "codex_aws_permission": "none",
                        "codex_broker_permission": "none",
                        "openai_secret": "official_responses_proxy_stdin_from_aws_secrets_manager",
                        "long_lived_aws_key": False,
                    },
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )

        bundle = root / "workspace/automation/definitions/candidates.yaml"
        payload = {
            "automation_candidate_definition_bundle_schema_version": 2,
            "target_release_fragment": self.release_id,
            "contract": {
                "path": contract.relative_to(root).as_posix(),
                "sha256": digest(contract),
            },
            "entries": [
                {
                    "automation_id": "qa-runtime",
                    "binding_aliases": ["qa-runtime"],
                    "candidate_kind": "zero_transaction_qa",
                    "authority_profile": "zero_transaction_qa@1",
                    "source_type": "versioned_definition",
                    "definition": {
                        "path": qa_definition.relative_to(root).as_posix(),
                        "sha256": digest(qa_definition),
                    },
                },
                {
                    "automation_id": "paper-premarket",
                    "binding_aliases": ["paper-premarket"],
                    "candidate_kind": "bounded_paper_decision",
                    "authority_profile": "paper_decision_artifact_only@1",
                    "role": "business_candidate_premarket",
                    "source_type": "versioned_definition",
                    "definition": {
                        "path": paper_definition.relative_to(root).as_posix(),
                        "sha256": digest(paper_definition),
                    },
                },
            ],
            "control_plane_state": "not_created",
            "configuration_verified": False,
            "runtime_identity_verified": False,
            "formal_control_plane_modified": False,
            "automation_executed": False,
            "risk_access": False,
            "broker_access": False,
            "simulation_access": False,
            "live_effect": "none",
        }
        bundle.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
        return bundle, payload

    def test_loads_complete_graph_while_control_plane_is_not_created(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bundle, _ = self.write_graph(root)
            graph = load_candidate_graph(
                ArtifactReference(bundle.relative_to(root).as_posix(), digest(bundle)),
                expected_release_id=self.release_id,
                repository_root=root,
            )
            self.assertEqual(graph.control_plane_state, "not_created")
            self.assertEqual(graph.resolve("qa-runtime").kind, "zero_transaction_qa")
            paper = graph.resolve("paper-premarket")
            self.assertEqual(paper.kind, "bounded_paper_decision")
            self.assertEqual(paper.allowed_actions, ("cash", "enter"))
            self.assertEqual(paper.candidate_sha256, canonical_hash(dict(paper.identity)))

    def test_accepts_formally_created_paper_candidate_that_remains_paused_for_qa(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bundle, payload = self.write_graph(root)
            definition_path = root / payload["entries"][1]["definition"]["path"]
            definition = yaml.safe_load(definition_path.read_text(encoding="utf-8"))
            definition["status"] = "PAUSED_PENDING_CANARY_ENTRY_QA"
            definition_path.write_text(yaml.safe_dump(definition, sort_keys=False), encoding="utf-8")
            payload["entries"][1]["definition"]["sha256"] = digest(definition_path)
            bundle.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")

            graph = load_candidate_graph(
                ArtifactReference(bundle.relative_to(root).as_posix(), digest(bundle)),
                expected_release_id=self.release_id,
                repository_root=root,
            )

            self.assertEqual(graph.resolve("paper-premarket").kind, "bounded_paper_decision")

    def test_rejects_missing_alias_before_any_partial_graph_is_returned(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bundle, payload = self.write_graph(root)
            payload["entries"][1]["binding_aliases"] = []
            bundle.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
            with self.assertRaises(CandidateGraphError) as raised:
                load_candidate_graph(
                    ArtifactReference(bundle.relative_to(root).as_posix(), digest(bundle)),
                    expected_release_id=self.release_id,
                    repository_root=root,
                )
            self.assertEqual(raised.exception.kind, "candidate_definition_alias_invalid")

    def test_rejects_paper_authority_expansion(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bundle, payload = self.write_graph(root)
            definition_path = root / payload["entries"][1]["definition"]["path"]
            definition = yaml.safe_load(definition_path.read_text(encoding="utf-8"))
            definition["authority"]["broker"] = True
            definition_path.write_text(yaml.safe_dump(definition, sort_keys=False), encoding="utf-8")
            payload["entries"][1]["definition"]["sha256"] = digest(definition_path)
            bundle.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
            with self.assertRaises(CandidateGraphError) as raised:
                load_candidate_graph(
                    ArtifactReference(bundle.relative_to(root).as_posix(), digest(bundle)),
                    expected_release_id=self.release_id,
                    repository_root=root,
                )
            self.assertEqual(raised.exception.kind, "candidate_definition_authority_invalid")


if __name__ == "__main__":
    unittest.main()
