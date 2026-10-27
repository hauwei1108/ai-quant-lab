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
            qa = graph.resolve("qa-runtime")
            self.assertEqual(qa.kind, "zero_transaction_qa")
            self.assertEqual(qa.candidate_sha256, canonical_hash(dict(qa.identity)))

    def test_rejects_missing_alias_before_any_partial_graph_is_returned(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bundle, payload = self.write_graph(root)
            payload["entries"][0]["binding_aliases"] = []
            bundle.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
            with self.assertRaises(CandidateGraphError) as raised:
                load_candidate_graph(
                    ArtifactReference(bundle.relative_to(root).as_posix(), digest(bundle)),
                    expected_release_id=self.release_id,
                    repository_root=root,
                )
            self.assertEqual(raised.exception.kind, "candidate_definition_alias_invalid")

    def test_rejects_qa_authority_expansion(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bundle, payload = self.write_graph(root)
            definition_path = root / payload["entries"][0]["definition"]["path"]
            definition = yaml.safe_load(definition_path.read_text(encoding="utf-8"))
            definition["authority"]["broker_access"] = True
            definition_path.write_text(yaml.safe_dump(definition, sort_keys=False), encoding="utf-8")
            payload["entries"][0]["definition"]["sha256"] = digest(definition_path)
            bundle.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
            with self.assertRaises(CandidateGraphError) as raised:
                load_candidate_graph(
                    ArtifactReference(bundle.relative_to(root).as_posix(), digest(bundle)),
                    expected_release_id=self.release_id,
                    repository_root=root,
                )
            self.assertEqual(raised.exception.kind, "candidate_definition_authority_invalid")

    def test_rejects_retired_bounded_paper_decision_candidates(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bundle, payload = self.write_graph(root)
            payload["entries"][0]["candidate_kind"] = "bounded_paper_decision"
            payload["entries"][0]["authority_profile"] = "paper_decision_artifact_only@1"
            bundle.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
            with self.assertRaises(CandidateGraphError) as raised:
                load_candidate_graph(
                    ArtifactReference(bundle.relative_to(root).as_posix(), digest(bundle)),
                    expected_release_id=self.release_id,
                    repository_root=root,
                )
            self.assertEqual(raised.exception.kind, "candidate_definition_kind_invalid")


if __name__ == "__main__":
    unittest.main()
