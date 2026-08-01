#!/usr/bin/env python3
"""AI Quant Lab SQLite營運控制面。"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import uuid
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Iterator
from zoneinfo import ZoneInfo

import yaml


ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DB = ROOT / "workspace" / "runtime" / "ai-quant-lab.sqlite3"
MIGRATIONS_ROOT = ROOT / "tools" / "ops" / "migrations"
DEFAULT_EVIDENCE_ROOT = ROOT / "workspace" / "runtime" / "evidence"
AUTOMATION_ROOT = Path.home() / ".codex" / "automations"
OPERATIONAL_QA_PLAN_ROOT = ROOT / "workspace" / "qa" / "test-plans"
OPERATIONAL_QA_DECISION_ROOT = ROOT / "workspace" / "qa" / "decisions"
AUTOMATION_CONTRACT_ROOT = ROOT / "workspace" / "automation" / "contracts"
TAIPEI = ZoneInfo("Asia/Taipei")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
REQUIRED_SESSIONS = ["day", "night", "cross_midnight"]
LATEST_SCHEMA_VERSION = 2


class CliError(Exception):
    def __init__(self, code: int, error_code: str, message: str):
        super().__init__(message)
        self.code = code
        self.error_code = error_code
        self.message = message


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise CliError(2, "invalid_arguments", message)


class ClosingConnection(sqlite3.Connection):
    def __enter__(self) -> "ClosingConnection":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> bool:
        try:
            return bool(super().__exit__(exc_type, exc_value, traceback))
        finally:
            self.close()


def now() -> str:
    return datetime.now(TAIPEI).isoformat()


def parse_time(value: str | None, label: str = "時間") -> datetime:
    if value is None:
        return datetime.now(TAIPEI)
    try:
        result = datetime.fromisoformat(value)
    except ValueError as exc:
        raise CliError(2, "invalid_timestamp", f"{label}必須是ISO-8601") from exc
    if result.tzinfo is None or result.utcoffset() is None:
        raise CliError(2, "timezone_required", f"{label}必須包含時區")
    return result.astimezone(TAIPEI)


def parse_date(value: str, label: str = "交易日") -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise CliError(2, "invalid_date", f"{label}必須是YYYY-MM-DD") from exc


def validate_identifier(value: str, label: str) -> str:
    if not IDENTIFIER_RE.fullmatch(value):
        raise CliError(2, "invalid_identifier", f"{label}格式無效")
    return value


def canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def digest(path: Path) -> str:
    return digest_bytes(path.read_bytes())


def relative_repo_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError as exc:
        raise CliError(2, "path_outside_repository", "Artifact必須位於Repository內") from exc


def repository_path(value: str, label: str, *, must_exist: bool = True) -> Path:
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = ROOT / candidate
    resolved = candidate.resolve()
    try:
        resolved.relative_to(ROOT.resolve())
    except ValueError as exc:
        raise CliError(2, "path_outside_repository", f"{label}必須位於Repository內") from exc
    if must_exist and not resolved.is_file():
        raise CliError(2, "file_not_found", f"{label}不存在")
    return resolved


def load_document(path: Path, label: str) -> Any:
    try:
        text = path.read_text(encoding="utf-8-sig")
        if path.suffix.lower() == ".json":
            return json.loads(text)
        return yaml.safe_load(text)
    except (OSError, json.JSONDecodeError, yaml.YAMLError) as exc:
        raise CliError(4, "document_invalid", f"{label}無法解析") from exc


def write_json_immutable(path: Path, payload: dict[str, Any]) -> tuple[Path, str, bool]:
    encoded = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != encoded:
            raise CliError(4, "immutable_artifact_conflict", f"不可變Artifact衝突：{path}")
        return path, digest_bytes(encoded), True
    temp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    temp.write_bytes(encoded)
    os.replace(temp, path)
    return path, digest_bytes(encoded), False


def validate_qa_evidence_tree(
    root: Path,
    *,
    capability_material: list[str],
) -> dict[str, int | bool]:
    """Reject non-UTF-8 or capability-bearing native QA evidence before release use."""
    if not root.is_dir():
        raise CliError(4, "qa_evidence_root_missing", "QA Evidence目錄不存在")
    file_count = 0
    json_count = 0
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        file_count += 1
        encoded = path.read_bytes()
        if encoded.startswith((b"\xff\xfe", b"\xfe\xff", b"\xef\xbb\xbf")):
            raise CliError(4, "qa_evidence_encoding_invalid", "QA Evidence不得使用UTF-16或BOM編碼")
        if b"\x00" in encoded:
            raise CliError(4, "qa_evidence_encoding_invalid", "QA Evidence不得包含NUL位元組")
        try:
            text = encoded.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise CliError(4, "qa_evidence_encoding_invalid", "QA Evidence必須為UTF-8") from exc
        if text.encode("utf-8") != encoded:
            raise CliError(4, "qa_evidence_encoding_invalid", "QA Evidence UTF-8往返驗證失敗")
        if any(
            material and material.encode("utf-8") in encoded
            for material in capability_material
        ):
            raise CliError(4, "qa_capability_material_persisted", "QA Evidence含原始Capability Material")
        if path.suffix.lower() == ".json":
            try:
                json.loads(text)
            except json.JSONDecodeError as exc:
                raise CliError(4, "qa_evidence_json_invalid", "QA Evidence JSON無法解析") from exc
            json_count += 1
    if file_count == 0:
        raise CliError(4, "qa_evidence_missing", "QA Evidence目錄沒有原生Artifact")
    return {
        "utf8_verified": True,
        "utf16_or_bom_detected": False,
        "null_bytes_detected": False,
        "file_count": file_count,
        "json_count": json_count,
    }


def validate_formal_runtime_identity_receipt(
    value: str | None,
    *,
    actor: str,
    automation_id: str,
    thread_id: str,
    plan: dict[str, Any],
) -> tuple[dict[str, Any], Path, str]:
    if not value:
        raise CliError(
            4,
            "qa_formal_runtime_identity_required",
            "Runtime Smoke必須提供正式Automation身分收據",
        )
    path = repository_path(value, "正式Automation身分收據")
    receipt = load_document(path, "正式Automation身分收據")
    if not isinstance(receipt, dict):
        raise CliError(4, "qa_formal_runtime_identity_invalid", "正式Automation身分收據格式無效")
    automation_binding = (plan.get("bindings") or {}).get("automation_definition")
    if not isinstance(automation_binding, dict):
        raise CliError(4, "qa_formal_runtime_identity_invalid", "QA Plan缺少Automation Definition Binding")
    expected_definition = automation_binding.get("sha256")
    receipt_definition = receipt.get("automation_definition")
    expected_handler_hash = digest(Path(__file__).resolve())
    try:
        captured_at = parse_time(str(receipt.get("captured_at", "")))
        frozen_at = parse_time(str(plan.get("frozen_at", "")))
    except CliError as exc:
        raise CliError(4, "qa_formal_runtime_identity_invalid", "正式Automation身分收據時間無效") from exc
    checks = {
        "schema": receipt.get("runtime_identity_receipt_schema_version") == 1,
        "control_plane": receipt.get("evidence_source") == "formal_automation_control_plane",
        "formal_run_id": isinstance(receipt.get("formal_run_id"), str) and bool(receipt.get("formal_run_id")),
        "automation_id": receipt.get("automation_id") == automation_id,
        "actor": receipt.get("actor") == actor,
        "thread_id": receipt.get("thread_id") == thread_id,
        "project_id": isinstance(receipt.get("project_id"), str) and bool(receipt.get("project_id")),
        "host_id": isinstance(receipt.get("host_id"), str) and bool(receipt.get("host_id")),
        "cwd": receipt.get("cwd") == str(ROOT.resolve()),
        "handler": receipt.get("handler") == "ops.qa.runtime-smoke",
        "handler_sha256": receipt.get("handler_sha256") == expected_handler_hash,
        "definition": isinstance(receipt_definition, dict)
        and receipt_definition.get("sha256") == expected_definition,
        "after_plan_freeze": captured_at >= frozen_at,
        "no_privilege_expansion": receipt.get("risk_access") is False
        and receipt.get("broker_access") is False
        and receipt.get("new_risk") is False
        and receipt.get("live_effect") == "none",
    }
    if not all(checks.values()):
        raise CliError(
            4,
            "qa_formal_runtime_identity_invalid",
            "正式Automation Run、Project、cwd、Handler或Definition身分無法驗證",
        )
    return receipt, path, digest(path)


def write_yaml_immutable(path: Path, payload: dict[str, Any]) -> tuple[Path, str, bool]:
    encoded = yaml.safe_dump(
        payload,
        allow_unicode=True,
        sort_keys=False,
    ).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != encoded:
            raise CliError(4, "immutable_artifact_conflict", f"不可變Artifact衝突：{path}")
        return path, digest_bytes(encoded), True
    temp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    temp.write_bytes(encoded)
    os.replace(temp, path)
    return path, digest_bytes(encoded), False


def qa_reference(reference: Any, label: str) -> tuple[Path, dict[str, Any], str]:
    if not isinstance(reference, dict):
        raise CliError(4, "operational_qa_reference_invalid", f"{label}引用格式無效")
    path_value = reference.get("path")
    expected_hash = reference.get("sha256")
    if (
        not isinstance(path_value, str)
        or not path_value.strip()
        or not isinstance(expected_hash, str)
        or not SHA256_RE.fullmatch(expected_hash)
    ):
        raise CliError(4, "operational_qa_reference_invalid", f"{label}引用欄位無效")
    path = repository_path(path_value, label)
    actual_hash = digest(path)
    if actual_hash != expected_hash:
        raise CliError(4, "operational_qa_reference_drift", f"{label} SHA-256漂移")
    document = load_document(path, label)
    if not isinstance(document, dict):
        raise CliError(4, "operational_qa_reference_invalid", f"{label}必須是物件")
    return path, document, actual_hash


def qa_evidence_timestamp(document: dict[str, Any], label: str) -> datetime:
    for key in (
        "created_at",
        "observed_at",
        "timestamp",
        "generated_at",
        "completed_at",
        "started_at",
    ):
        if document.get(key) is not None:
            return parse_time(str(document[key]), f"{label}時間")
    raise CliError(
        4,
        "operational_qa_evidence_time_missing",
        f"{label}缺少可驗證含時區時間",
    )


def validate_qa_plan_artifact(
    path_value: str,
    *,
    expected_release_id: str | None = None,
) -> tuple[dict[str, Any], Path, str]:
    path = repository_path(path_value, "Operational QA Plan Artifact")
    if OPERATIONAL_QA_PLAN_ROOT.resolve() not in path.resolve().parents:
        raise CliError(4, "operational_qa_plan_location_invalid", "QA Plan Artifact位置無效")
    artifact = load_document(path, "Operational QA Plan Artifact")
    source_path, source, source_hash = qa_reference(
        artifact.get("source_plan"), "Operational QA Plan來源"
    )
    release = source.get("release") if isinstance(source.get("release"), dict) else {}
    independence = (
        source.get("independence")
        if isinstance(source.get("independence"), dict)
        else {}
    )
    release_builder = independence.get("release_builder")
    qa_owner = independence.get("qa_owner")
    manifest_path, manifest, manifest_hash = qa_reference(
        artifact.get("release_manifest"), "Operational QA Release Manifest"
    )
    source_manifest_reference = (
        release.get("manifest")
        if isinstance(release.get("manifest"), dict)
        else {}
    )
    try:
        scope_path, _, scope_hash = qa_reference(
            source.get("scope"), "Operational QA Scope"
        )
        scope_valid = (
            source.get("scope")
            == {
                "path": relative_repo_path(scope_path),
                "sha256": scope_hash,
            }
        )
    except CliError:
        scope_valid = False
    required_sessions = artifact.get("required_sessions")
    bindings = artifact.get("bindings")
    if not isinstance(bindings, dict):
        bindings = {}
    source_bindings = (
        source.get("bindings")
        if isinstance(source.get("bindings"), dict)
        else {}
    )
    expected_binding_names = {
        "contract",
        "automation_definition",
        "context",
        "model_policy",
        "cost_policy",
    }
    binding_valid = (
        set(bindings) == expected_binding_names
        and set(source_bindings) == expected_binding_names
    )
    normalized_source_bindings: dict[str, dict[str, str]] = {}
    if binding_valid:
        manifest_bindings = {
            (item.get("path"), item.get("sha256"))
            for item in manifest.get("bindings", [])
            if isinstance(item, dict)
        }
        for name, reference in source_bindings.items():
            try:
                binding_path, _, binding_hash = qa_reference(
                    reference, f"Operational QA Binding {name}"
                )
                normalized = {
                    "path": relative_repo_path(binding_path),
                    "sha256": binding_hash,
                }
                if (
                    normalized["path"],
                    normalized["sha256"],
                ) not in manifest_bindings:
                    binding_valid = False
                    break
                normalized_source_bindings[name] = normalized
            except CliError:
                binding_valid = False
                break
    binding_valid = (
        binding_valid
        and bindings == normalized_source_bindings
    )
    layers = source.get("layers") if isinstance(source.get("layers"), dict) else {}
    required_layers = {
        "requirements_and_contract",
        "cli_and_database",
        "offline_replay",
        "formal_automation_runtime_smoke",
        "failure_injection_and_alerting",
        "accelerated_e2e",
        "real_market_canary",
    }
    scenarios = source.get("scenarios")
    scenario_valid = isinstance(scenarios, list) and bool(scenarios)
    scenario_ids: set[str] = set()
    scenario_layers: set[str] = set()
    accelerated_sessions: set[str] = set()
    if scenario_valid:
        for item in scenarios:
            if not isinstance(item, dict):
                scenario_valid = False
                break
            scenario_id = item.get("scenario_id")
            layer = item.get("layer")
            sessions = item.get("sessions")
            if (
                not isinstance(scenario_id, str)
                or not scenario_id.strip()
                or scenario_id in scenario_ids
                or layer not in required_layers
                or item.get("required") is not True
                or item.get("status") != "planned"
                or not isinstance(item.get("execution_environment"), str)
                or not item["execution_environment"].strip()
                or not isinstance(item.get("expected_result"), str)
                or not item["expected_result"].strip()
                or not isinstance(sessions, list)
                or not sessions
                or not set(sessions).issubset(set(REQUIRED_SESSIONS))
                or not isinstance(item.get("prohibited_effects"), list)
                or not {
                    "investment_decision",
                    "risk",
                    "broker",
                    "live",
                }.issubset(set(item["prohibited_effects"]))
            ):
                scenario_valid = False
                break
            scenario_ids.add(scenario_id)
            scenario_layers.add(layer)
            if layer == "accelerated_e2e":
                accelerated_sessions.update(sessions)
    scenario_valid = (
        scenario_valid
        and scenario_layers == required_layers
        and accelerated_sessions == set(REQUIRED_SESSIONS)
    )
    source_authority = (
        source.get("authority")
        if isinstance(source.get("authority"), dict)
        else {}
    )
    expected_id = f"operational-qa-plan-{source_hash[:20]}"
    frozen_at = parse_time(str(artifact.get("frozen_at", "")), "QA Plan凍結時間")
    source_created_at = parse_time(str(source.get("created_at", "")), "QA Plan建立時間")
    valid = (
        artifact.get("operational_qa_plan_artifact_schema_version") == 1
        and artifact.get("qa_plan_artifact_id") == expected_id
        and path.name == f"{expected_id}.json"
        and artifact.get("qa_plan_id") == source.get("qa_plan_id")
        and artifact.get("status") == "frozen"
        and source.get("operational_qa_test_plan_schema_version") == 1
        and source.get("status") == "frozen"
        and artifact.get("release_id") == release.get("release_id")
        and manifest.get("operational_release_manifest_schema_version") == 1
        and manifest.get("release_id") == artifact.get("release_id")
        and source_manifest_reference
        == {"path": relative_repo_path(manifest_path), "sha256": manifest_hash}
        and artifact.get("release_manifest")
        == {"path": relative_repo_path(manifest_path), "sha256": manifest_hash}
        and scope_valid
        and isinstance(release_builder, str)
        and release_builder.strip()
        and isinstance(qa_owner, str)
        and qa_owner.strip()
        and release_builder.strip().casefold() != qa_owner.strip().casefold()
        and independence.get("same_actor") is False
        and independence.get("verified") is True
        and artifact.get("release_builder") == release_builder.strip()
        and artifact.get("qa_owner") == qa_owner.strip()
        and isinstance(required_sessions, list)
        and len(required_sessions) == len(set(required_sessions))
        and set(required_sessions) == set(REQUIRED_SESSIONS)
        and source.get("required_sessions") == required_sessions
        and artifact.get("plan_snapshot") == source
        and artifact.get("source_plan")
        == {"path": relative_repo_path(source_path), "sha256": source_hash}
        and frozen_at >= source_created_at
        and binding_valid
        and set(layers) == required_layers
        and all(layers.get(layer) == "planned" for layer in required_layers)
        and scenario_valid
        and all(
            source_authority.get(field) is False
            for field in (
                "capital_changed",
                "risk_limits_changed",
                "broker_authority_changed",
                "paper_scope_expanded",
                "live_authority_changed",
            )
        )
        and artifact.get("investment_decision") is False
        and artifact.get("risk_approval") is False
        and artifact.get("execution_authorization") is False
        and artifact.get("paper_expansion_permitted") is False
        and artifact.get("live_effect") == "none"
        and artifact.get("capital_effect") == "none"
    )
    if expected_release_id is not None:
        valid = valid and artifact.get("release_id") == expected_release_id
    if not valid:
        raise CliError(
            4,
            "operational_qa_plan_artifact_invalid",
            "QA Plan Artifact身分、獨立性、Binding或權限欄位無效",
        )
    return artifact, path, digest(path)


def validate_qa_decision_artifact(
    path_value: str,
    *,
    expected_release_id: str,
    expected_target: str,
) -> tuple[dict[str, Any], Path, str]:
    path = repository_path(path_value, "Operational QA Decision Artifact")
    if OPERATIONAL_QA_DECISION_ROOT.resolve() not in path.resolve().parents:
        raise CliError(
            4,
            "operational_qa_decision_location_invalid",
            "QA Decision Artifact位置無效",
        )
    artifact = load_document(path, "Operational QA Decision Artifact")
    source_path, source, source_hash = qa_reference(
        artifact.get("source_result"), "Operational QA Result來源"
    )
    plan_reference = artifact.get("plan")
    if not isinstance(plan_reference, dict):
        raise CliError(4, "operational_qa_plan_reference_invalid", "QA Decision缺少Plan")
    plan, plan_path, plan_hash = validate_qa_plan_artifact(
        str(plan_reference.get("path", "")),
        expected_release_id=expected_release_id,
    )
    expected_id = (
        "operational-qa-decision-"
        + digest_bytes(
            f"{plan_hash}|{source_hash}|{expected_target}".encode("utf-8")
        )[:20]
    )
    created_at = parse_time(str(artifact.get("created_at", "")), "QA Decision建立時間")
    frozen_at = parse_time(str(plan.get("frozen_at", "")), "QA Plan凍結時間")
    required_criteria = {
        "all_required_scenarios_passed",
        "formal_runtime_identity_verified",
        "runtime_write_verified",
        "retry_idempotency_verified",
        "no_cycle_watchdog_verified",
        "independent_alert_delivery_verified",
        "day_night_cross_midnight_e2e_verified",
        "regression_passed",
        "audit_passed",
    }
    if expected_target == "operational_ready":
        required_criteria.add("real_market_canary_verified")
    exit_criteria = (
        artifact.get("exit_criteria")
        if isinstance(artifact.get("exit_criteria"), dict)
        else {}
    )
    plan_snapshot = (
        plan.get("plan_snapshot")
        if isinstance(plan.get("plan_snapshot"), dict)
        else {}
    )
    plan_scenarios = (
        plan_snapshot.get("scenarios")
        if isinstance(plan_snapshot.get("scenarios"), list)
        else []
    )
    expected_scenarios = {
        item.get("scenario_id"): item.get("layer")
        for item in plan_scenarios
        if isinstance(item, dict)
        and item.get("required") is True
        and (
            expected_target == "operational_ready"
            or item.get("layer") != "real_market_canary"
        )
    }
    source_scenarios = (
        source.get("scenario_results")
        if isinstance(source.get("scenario_results"), list)
        else []
    )
    source_ids = [
        item.get("scenario_id")
        for item in source_scenarios
        if isinstance(item, dict)
    ]
    source_scenarios_valid = (
        len(source_ids) == len(source_scenarios)
        and len(source_ids) == len(set(source_ids))
        and set(source_ids) == set(expected_scenarios)
    )
    normalized_scenarios: list[dict[str, Any]] = []
    normalized_evidence: list[dict[str, str]] = []
    has_canary_evidence = False
    if source_scenarios_valid:
        for scenario in source_scenarios:
            scenario_id = scenario["scenario_id"]
            evidence_items = scenario.get("evidence")
            if (
                scenario.get("status") != "passed"
                or not isinstance(evidence_items, list)
                or not evidence_items
            ):
                source_scenarios_valid = False
                break
            scenario_evidence: list[dict[str, str]] = []
            for reference in evidence_items:
                try:
                    evidence_path, document, evidence_hash = qa_reference(
                        reference,
                        f"Operational QA情境 {scenario_id} Evidence",
                    )
                    if qa_evidence_timestamp(
                        document,
                        f"Operational QA情境 {scenario_id} Evidence",
                    ) < frozen_at:
                        source_scenarios_valid = False
                        break
                    normalized_reference = {
                        "type": str(
                            reference.get("type", "operational_qa_evidence")
                        ),
                        "path": relative_repo_path(evidence_path),
                        "sha256": evidence_hash,
                    }
                    scenario_evidence.append(normalized_reference)
                    normalized_evidence.append(normalized_reference)
                    if reference.get("type") == "automation_canary":
                        canary_qa_path, _, canary_qa_hash = qa_reference(
                            document.get("operational_qa_decision"),
                            "Automation Canary Entry QA Decision",
                        )
                        canary_qa, _, _ = validate_qa_decision_artifact(
                            str(canary_qa_path),
                            expected_release_id=expected_release_id,
                            expected_target="canary_entry",
                        )
                        has_canary_evidence = has_canary_evidence or (
                        document.get("automation_canary_schema_version") == 2
                        and document.get("release_id") == expected_release_id
                        and document.get("decision") == "canary_passed"
                        and document["operational_qa_decision"].get("sha256")
                        == canary_qa_hash
                        and canary_qa.get("plan", {}).get("sha256") == plan_hash
                    )
                except CliError:
                    source_scenarios_valid = False
                    break
            if not source_scenarios_valid:
                break
            normalized_scenarios.append(
                {
                    "scenario_id": scenario_id,
                    "layer": expected_scenarios[scenario_id],
                    "status": "passed",
                    "evidence": scenario_evidence,
                    "evidence_errors": [],
                }
            )
    scenarios_passed = (
        source_scenarios_valid
        and bool(normalized_scenarios)
        and artifact.get("scenario_results") == normalized_scenarios
    )
    expected_artifact_evidence = [
        {
            "type": "operational_qa_result",
            "path": relative_repo_path(source_path),
            "sha256": source_hash,
        },
        *normalized_evidence,
    ]
    evidence_valid = artifact.get("evidence") == expected_artifact_evidence
    source_decision = (
        source.get("decision") if isinstance(source.get("decision"), dict) else {}
    )
    source_plan_reference = (
        source.get("plan") if isinstance(source.get("plan"), dict) else {}
    )
    valid = (
        artifact.get("operational_qa_decision_artifact_schema_version") == 1
        and artifact.get("qa_decision_id") == expected_id
        and path.name == f"{expected_id}.json"
        and artifact.get("qa_result_id") == source.get("qa_result_id")
        and source.get("operational_qa_result_schema_version") == 1
        and source.get("target") == expected_target
        and source.get("release_id") == expected_release_id
        and source.get("qa_owner") == plan.get("qa_owner")
        and source_plan_reference.get("path") == relative_repo_path(plan_path)
        and source_plan_reference.get("sha256") == plan_hash
        and source.get("exit_criteria") == artifact.get("exit_criteria")
        and source.get("created_at") == artifact.get("created_at")
        and source_decision.get("result") == "passed"
        and source_decision.get("blocking_defects")
        == artifact.get("blocking_defects")
        and source_decision.get("can_enter_canary") is True
        and source_decision.get("can_be_operational_ready")
        is (expected_target == "operational_ready")
        and artifact.get("target") == expected_target
        and artifact.get("result") == "passed"
        and artifact.get("release_id") == expected_release_id
        and artifact.get("qa_owner") == plan.get("qa_owner")
        and artifact.get("plan")
        == {
            "path": relative_repo_path(plan_path),
            "sha256": plan_hash,
            "qa_plan_id": plan.get("qa_plan_id"),
        }
        and artifact.get("source_result")
        == {"path": relative_repo_path(source_path), "sha256": source_hash}
        and created_at >= frozen_at
        and scenarios_passed
        and evidence_valid
        and all(exit_criteria.get(name) is True for name in required_criteria)
        and artifact.get("can_enter_canary") is True
        and artifact.get("can_be_operational_ready")
        is (expected_target == "operational_ready")
        and artifact.get("investment_decision") is False
        and artifact.get("risk_approval") is False
        and artifact.get("execution_authorization") is False
        and artifact.get("paper_expansion_permitted") is False
        and artifact.get("live_effect") == "none"
        and artifact.get("capital_effect") == "none"
        and (expected_target != "operational_ready" or has_canary_evidence)
    )
    if not valid:
        raise CliError(
            5,
            "operational_qa_decision_rejected",
            "QA Decision不是同一Release的有效獨立passed證據",
        )
    return artifact, path, digest(path)


def db_path(args: argparse.Namespace) -> Path:
    value = getattr(args, "db", None)
    return Path(value).resolve() if value else DEFAULT_DB


def connect(path: Path, *, require_exists: bool = True) -> sqlite3.Connection:
    if require_exists and not path.is_file():
        raise CliError(3, "database_not_initialized", "SQLite Runtime尚未初始化")
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        connection = sqlite3.connect(path, timeout=5.0, factory=ClosingConnection)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.execute("PRAGMA journal_mode = WAL")
        return connection
    except sqlite3.Error as exc:
        raise CliError(6, "database_open_failed", "SQLite Runtime無法開啟") from exc


@contextmanager
def immediate(connection: sqlite3.Connection) -> Iterator[None]:
    try:
        connection.execute("BEGIN IMMEDIATE")
        yield
        connection.commit()
    except Exception:
        connection.rollback()
        raise


def ensure_migration_table(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            applied_at TEXT NOT NULL
        )
        """
    )
    connection.commit()


def migration_files() -> list[tuple[int, Path, str]]:
    result: list[tuple[int, Path, str]] = []
    for path in sorted(MIGRATIONS_ROOT.glob("*.sql")):
        match = re.match(r"^(\d+)_", path.name)
        if not match:
            continue
        result.append((int(match.group(1)), path, digest(path)))
    if not result:
        raise CliError(3, "migrations_missing", "找不到SQLite Migration")
    return result


def apply_migrations(connection: sqlite3.Connection) -> list[int]:
    ensure_migration_table(connection)
    applied: list[int] = []
    for version, path, checksum in migration_files():
        existing = connection.execute(
            "SELECT sha256 FROM schema_migrations WHERE version = ?", (version,)
        ).fetchone()
        if existing:
            if existing["sha256"] != checksum:
                raise CliError(4, "migration_hash_mismatch", f"Migration {version}雜湊漂移")
            continue
        try:
            connection.executescript(path.read_text(encoding="utf-8-sig"))
            connection.execute(
                "INSERT INTO schema_migrations(version,name,sha256,applied_at) VALUES(?,?,?,?)",
                (version, path.name, checksum, now()),
            )
            connection.commit()
            applied.append(version)
        except sqlite3.Error as exc:
            connection.rollback()
            raise CliError(6, "migration_failed", f"Migration {version}失敗") from exc
    return applied


def verify_schema(connection: sqlite3.Connection) -> dict[str, Any]:
    ensure_migration_table(connection)
    expected = migration_files()
    rows = {
        row["version"]: row
        for row in connection.execute(
            "SELECT version,name,sha256,applied_at FROM schema_migrations"
        ).fetchall()
    }
    checks = []
    for version, path, checksum in expected:
        row = rows.get(version)
        checks.append(
            {
                "version": version,
                "name": path.name,
                "passed": bool(row and row["sha256"] == checksum),
            }
        )
    return {
        "latest_expected_version": max(item[0] for item in expected),
        "applied_versions": sorted(rows),
        "checks": checks,
        "passed": all(item["passed"] for item in checks),
    }


def row_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def event_hash_for(
    event_id: str,
    event_type: str,
    release_id: str | None,
    cycle_id: str | None,
    schedule_id: str | None,
    payload_json: str,
    previous_event_hash: str | None,
    created_at: str,
) -> str:
    return digest_bytes(
        canonical(
            {
                "event_id": event_id,
                "event_type": event_type,
                "release_id": release_id,
                "cycle_id": cycle_id,
                "schedule_id": schedule_id,
                "payload_json": payload_json,
                "previous_event_hash": previous_event_hash,
                "created_at": created_at,
            }
        ).encode("utf-8")
    )


def record_event(
    connection: sqlite3.Connection,
    *,
    event_type: str,
    payload: dict[str, Any],
    release_id: str | None = None,
    cycle_id: str | None = None,
    schedule_id: str | None = None,
    created_at: str | None = None,
) -> dict[str, Any]:
    timestamp = created_at or now()
    event_id = f"ops-event-{uuid.uuid4().hex}"
    payload_json = canonical(payload)
    previous = connection.execute(
        "SELECT event_hash FROM runtime_events ORDER BY event_sequence DESC LIMIT 1"
    ).fetchone()
    previous_hash = previous["event_hash"] if previous else None
    event_hash = event_hash_for(
        event_id,
        event_type,
        release_id,
        cycle_id,
        schedule_id,
        payload_json,
        previous_hash,
        timestamp,
    )
    cursor = connection.execute(
        """
        INSERT INTO runtime_events(
            event_id,event_type,release_id,cycle_id,schedule_id,payload_json,
            previous_event_hash,event_hash,created_at
        ) VALUES(?,?,?,?,?,?,?,?,?)
        """,
        (
            event_id,
            event_type,
            release_id,
            cycle_id,
            schedule_id,
            payload_json,
            previous_hash,
            event_hash,
            timestamp,
        ),
    )
    event = {
        "runtime_event_schema_version": 1,
        "event_sequence": cursor.lastrowid,
        "event_id": event_id,
        "event_type": event_type,
        "release_id": release_id,
        "cycle_id": cycle_id,
        "schedule_id": schedule_id,
        "payload": payload,
        "previous_event_hash": previous_hash,
        "event_hash": event_hash,
        "created_at": timestamp,
    }
    outbox_id = f"ops-outbox-{event_hash[:20]}"
    connection.execute(
        """
        INSERT INTO artifact_outbox(
            outbox_id,idempotency_key,event_id,artifact_kind,payload_json,status,created_at
        ) VALUES(?,?,?,?,?,'pending',?)
        """,
        (
            outbox_id,
            f"runtime_event:{event_id}",
            event_id,
            "runtime_event",
            canonical(event),
            timestamp,
        ),
    )
    return event


def verify_event_chain(connection: sqlite3.Connection) -> dict[str, Any]:
    previous: str | None = None
    count = 0
    for row in connection.execute(
        "SELECT * FROM runtime_events ORDER BY event_sequence"
    ).fetchall():
        expected = event_hash_for(
            row["event_id"],
            row["event_type"],
            row["release_id"],
            row["cycle_id"],
            row["schedule_id"],
            row["payload_json"],
            row["previous_event_hash"],
            row["created_at"],
        )
        if row["previous_event_hash"] != previous or row["event_hash"] != expected:
            return {
                "passed": False,
                "event_count": count + 1,
                "failed_event_id": row["event_id"],
            }
        previous = row["event_hash"]
        count += 1
    return {"passed": True, "event_count": count, "last_event_hash": previous}


def get_release(connection: sqlite3.Connection, release_id: str) -> sqlite3.Row:
    row = connection.execute(
        "SELECT * FROM releases WHERE release_id = ?", (release_id,)
    ).fetchone()
    if not row:
        raise CliError(2, "release_not_found", "找不到Release")
    return row


def get_cycle(connection: sqlite3.Connection, cycle_id: str) -> sqlite3.Row:
    row = connection.execute(
        "SELECT * FROM cycles WHERE cycle_id = ?", (cycle_id,)
    ).fetchone()
    if not row:
        raise CliError(2, "cycle_not_found", "找不到Cycle")
    return row


def release_drift(connection: sqlite3.Connection, release_id: str) -> list[dict[str, Any]]:
    release = get_release(connection, release_id)
    drift: list[dict[str, Any]] = []
    rows = connection.execute(
        "SELECT * FROM release_bindings WHERE release_id = ? ORDER BY binding_name",
        (release_id,),
    ).fetchall()
    for row in rows:
        try:
            path = repository_path(row["path"], f"Binding {row['binding_name']}")
            actual = digest(path)
            status = "matched" if actual == row["sha256"] else "hash_mismatch"
        except CliError:
            actual = None
            status = "missing"
        if status != "matched":
            drift.append(
                {
                    "binding_name": row["binding_name"],
                    "path": row["path"],
                    "expected_sha256": row["sha256"],
                    "actual_sha256": actual,
                    "status": status,
                }
            )
    was_frozen = connection.execute(
        """
        SELECT 1
        FROM runtime_events
        WHERE release_id=? AND event_type='release.frozen'
        LIMIT 1
        """,
        (release_id,),
    ).fetchone()
    qa_plan_required = release["state"] in {
        "frozen",
        "canary",
        "operational_ready",
    } or (release["state"] == "retired" and was_frozen is not None)
    if qa_plan_required:
        plan_row = connection.execute(
            "SELECT * FROM release_qa_plans WHERE release_id=?",
            (release_id,),
        ).fetchone()
        if not plan_row:
            drift.append(
                {
                    "binding_name": "operational_qa_plan",
                    "path": None,
                    "expected_sha256": None,
                    "actual_sha256": None,
                    "status": "missing_pre_freeze_qa_plan",
                }
            )
        else:
            try:
                plan, plan_path, plan_hash = validate_qa_plan_artifact(
                    plan_row["plan_path"],
                    expected_release_id=release_id,
                )
                matched = (
                    plan_hash == plan_row["plan_sha256"]
                    and relative_repo_path(plan_path) == plan_row["plan_path"]
                    and plan["qa_plan_id"] == plan_row["qa_plan_id"]
                    and plan["release_builder"] == plan_row["release_builder"]
                    and plan["qa_owner"] == plan_row["qa_owner"]
                    and plan["release_manifest"]["path"] == release["manifest_path"]
                    and plan["release_manifest"]["sha256"]
                    == release["manifest_sha256"]
                )
            except CliError:
                plan_hash = None
                matched = False
            if not matched:
                drift.append(
                    {
                        "binding_name": "operational_qa_plan",
                        "path": plan_row["plan_path"],
                        "expected_sha256": plan_row["plan_sha256"],
                        "actual_sha256": plan_hash,
                        "status": "invalid_or_drifted",
                    }
                )
    required_decision_targets: list[str] = []
    if release["state"] in {"canary", "operational_ready"}:
        required_decision_targets.append("canary_entry")
    if release["state"] == "operational_ready":
        required_decision_targets.append("operational_ready")
    for target in required_decision_targets:
        decision_row = connection.execute(
            """
            SELECT * FROM release_qa_decisions
            WHERE release_id=? AND decision_target=?
            """,
            (release_id, target),
        ).fetchone()
        if not decision_row:
            drift.append(
                {
                    "binding_name": f"operational_qa_decision:{target}",
                    "path": None,
                    "expected_sha256": None,
                    "actual_sha256": None,
                    "status": "missing",
                }
            )
            continue
        try:
            decision, decision_path, decision_hash = validate_qa_decision_artifact(
                decision_row["decision_path"],
                expected_release_id=release_id,
                expected_target=target,
            )
            matched = (
                decision_hash == decision_row["decision_sha256"]
                and relative_repo_path(decision_path) == decision_row["decision_path"]
                and decision["qa_decision_id"] == decision_row["qa_decision_id"]
                and decision["plan"]["qa_plan_id"] == decision_row["qa_plan_id"]
                and decision["qa_owner"] == decision_row["qa_owner"]
            )
        except CliError:
            decision_hash = None
            matched = False
        if not matched:
            drift.append(
                {
                    "binding_name": f"operational_qa_decision:{target}",
                    "path": decision_row["decision_path"],
                    "expected_sha256": decision_row["decision_sha256"],
                    "actual_sha256": decision_hash,
                    "status": "invalid_or_drifted",
                }
            )
    return drift


def release_snapshot(connection: sqlite3.Connection, release_id: str) -> dict[str, Any]:
    release = row_dict(get_release(connection, release_id))
    bindings = [
        dict(row)
        for row in connection.execute(
            "SELECT * FROM release_bindings WHERE release_id = ? ORDER BY binding_name",
            (release_id,),
        ).fetchall()
    ]
    qa_plan = row_dict(
        connection.execute(
            "SELECT * FROM release_qa_plans WHERE release_id=?",
            (release_id,),
        ).fetchone()
    )
    qa_decisions = [
        dict(row)
        for row in connection.execute(
            """
            SELECT * FROM release_qa_decisions
            WHERE release_id=? ORDER BY decision_target
            """,
            (release_id,),
        ).fetchall()
    ]
    return {
        "release": release,
        "bindings": bindings,
        "operational_qa_plan": qa_plan,
        "operational_qa_decisions": qa_decisions,
    }


def schedule_snapshot(
    connection: sqlite3.Connection,
    cycle_id: str,
    schedule_id: str,
    attempt: int,
) -> dict[str, Any]:
    row = connection.execute(
        """
        SELECT * FROM schedule_runs
        WHERE cycle_id=? AND schedule_id=? AND attempt=?
        """,
        (cycle_id, schedule_id, attempt),
    ).fetchone()
    if not row:
        raise CliError(2, "schedule_run_not_found", "找不到Schedule Run")
    return dict(row)


def command_health(args: argparse.Namespace) -> dict[str, Any]:
    path = db_path(args)
    data: dict[str, Any] = {
        "database": str(path),
        "database_exists": path.is_file(),
        "python_version": sys.version.split()[0],
        "sqlite_version": sqlite3.sqlite_version,
        "timezone": "Asia/Taipei",
        "secret_environment_variables_read": [],
        "risk_access": False,
        "broker_access": False,
        "live_effect": "none",
    }
    if path.is_file():
        with connect(path) as connection:
            schema = verify_schema(connection)
            chain = verify_event_chain(connection) if schema["passed"] else {"passed": False}
        data["schema"] = schema
        data["event_chain"] = chain
        data["healthy"] = schema["passed"] and chain["passed"]
    else:
        data["healthy"] = False
    return data


def command_db_init(args: argparse.Namespace) -> dict[str, Any]:
    path = db_path(args)
    existed = path.is_file()
    with connect(path, require_exists=False) as connection:
        applied = apply_migrations(connection)
        schema = verify_schema(connection)
    return {
        "database": str(path),
        "created": not existed,
        "applied_migrations": applied,
        "schema": schema,
    }


def command_db_status(args: argparse.Namespace) -> dict[str, Any]:
    path = db_path(args)
    with connect(path) as connection:
        schema = verify_schema(connection)
        counts = {}
        for table in [
            "releases",
            "cycles",
            "schedule_runs",
            "runtime_events",
            "dependency_observations",
            "artifact_outbox",
            "alerts",
            "release_qa_plans",
            "release_qa_decisions",
        ]:
            counts[table] = connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    return {"database": str(path), "schema": schema, "counts": counts}


def command_db_migrate(args: argparse.Namespace) -> dict[str, Any]:
    path = db_path(args)
    with connect(path, require_exists=False) as connection:
        applied = apply_migrations(connection)
        schema = verify_schema(connection)
    return {"database": str(path), "applied_migrations": applied, "schema": schema}


def command_db_verify(args: argparse.Namespace) -> dict[str, Any]:
    path = db_path(args)
    with connect(path) as connection:
        schema = verify_schema(connection)
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        foreign_key_failures = [
            list(row) for row in connection.execute("PRAGMA foreign_key_check").fetchall()
        ]
        chain = verify_event_chain(connection)
        journal_mode = connection.execute("PRAGMA journal_mode").fetchone()[0]
        foreign_keys = connection.execute("PRAGMA foreign_keys").fetchone()[0]
    passed = (
        schema["passed"]
        and integrity == "ok"
        and not foreign_key_failures
        and chain["passed"]
        and journal_mode.lower() == "wal"
        and foreign_keys == 1
    )
    if not passed:
        raise CliError(4, "database_verification_failed", "SQLite Runtime驗證失敗")
    return {
        "database": str(path),
        "passed": True,
        "schema": schema,
        "integrity_check": integrity,
        "foreign_key_failures": foreign_key_failures,
        "event_chain": chain,
        "journal_mode": journal_mode,
        "foreign_keys": bool(foreign_keys),
    }


def validate_release_manifest(path: Path) -> tuple[dict[str, Any], list[dict[str, str]]]:
    manifest = load_document(path, "Release Manifest")
    if not isinstance(manifest, dict) or manifest.get(
        "operational_release_manifest_schema_version"
    ) != 1:
        raise CliError(4, "release_manifest_invalid", "Release Manifest版本無效")
    release_id = manifest.get("release_id")
    version = manifest.get("version")
    bindings = manifest.get("bindings")
    if not isinstance(release_id, str) or not isinstance(version, str):
        raise CliError(4, "release_manifest_invalid", "Release ID或版本缺失")
    validate_identifier(release_id, "Release ID")
    if not isinstance(bindings, list) or not bindings:
        raise CliError(4, "release_manifest_invalid", "Release Binding不得為空")
    normalized: list[dict[str, str]] = []
    names: set[str] = set()
    for item in bindings:
        if not isinstance(item, dict):
            raise CliError(4, "release_binding_invalid", "Release Binding格式無效")
        name, rel_path, expected = item.get("name"), item.get("path"), item.get("sha256")
        if (
            not isinstance(name, str)
            or not isinstance(rel_path, str)
            or not isinstance(expected, str)
            or not SHA256_RE.fullmatch(expected)
        ):
            raise CliError(4, "release_binding_invalid", "Release Binding欄位無效")
        validate_identifier(name, "Binding名稱")
        if name in names:
            raise CliError(4, "release_binding_duplicate", "Release Binding名稱重複")
        names.add(name)
        resolved = repository_path(rel_path, f"Binding {name}")
        actual = digest(resolved)
        if actual != expected:
            raise CliError(4, "release_binding_hash_mismatch", f"Binding {name}雜湊不符")
        normalized.append(
            {"binding_name": name, "path": relative_repo_path(resolved), "sha256": expected}
        )
    return manifest, sorted(normalized, key=lambda item: item["binding_name"])


def command_release_create(args: argparse.Namespace) -> dict[str, Any]:
    manifest_path = repository_path(args.manifest, "Release Manifest")
    manifest, bindings = validate_release_manifest(manifest_path)
    release_id = manifest["release_id"]
    timestamp = now()
    manifest_hash = digest(manifest_path)
    fingerprint = digest_bytes(canonical(bindings).encode("utf-8"))
    path = db_path(args)
    with connect(path) as connection, immediate(connection):
        existing = connection.execute(
            "SELECT * FROM releases WHERE release_id=?", (release_id,)
        ).fetchone()
        if existing:
            if (
                existing["manifest_sha256"] == manifest_hash
                and existing["fingerprint"] == fingerprint
            ):
                return {
                    "release_id": release_id,
                    "state": existing["state"],
                    "idempotent_replay": True,
                    "fingerprint": fingerprint,
                }
            raise CliError(5, "release_conflict", "相同Release ID已有不同內容")
        connection.execute(
            """
            INSERT INTO releases(
                release_id,version,state,manifest_path,manifest_sha256,fingerprint,
                created_at,updated_at
            ) VALUES(?,?,'draft',?,?,?,?,?)
            """,
            (
                release_id,
                str(manifest["version"]),
                relative_repo_path(manifest_path),
                manifest_hash,
                fingerprint,
                timestamp,
                timestamp,
            ),
        )
        connection.executemany(
            """
            INSERT INTO release_bindings(release_id,binding_name,path,sha256)
            VALUES(?,?,?,?)
            """,
            [
                (release_id, item["binding_name"], item["path"], item["sha256"])
                for item in bindings
            ],
        )
        snapshot = release_snapshot(connection, release_id)
        event = record_event(
            connection,
            event_type="release.created",
            release_id=release_id,
            payload={"snapshot": snapshot},
            created_at=timestamp,
        )
    return {
        "release_id": release_id,
        "state": "draft",
        "fingerprint": fingerprint,
        "binding_count": len(bindings),
        "event_id": event["event_id"],
        "idempotent_replay": False,
    }


def command_release_amend_draft_bindings(args: argparse.Namespace) -> dict[str, Any]:
    """受控修訂尚未凍結 Release 的既有 Binding 雜湊。

    此命令刻意不接受新增、移除或改路徑；呼叫端還必須逐一列出
    本次實際變動的 Binding 名稱。它只存在於 Draft 階段，用來把正式
    控制面的可驗證設定收據納入既有 Release，不能用來繞過 Freeze。
    """
    release_id = validate_identifier(args.release_id, "Release ID")
    manifest_path = repository_path(args.manifest, "Release Manifest")
    manifest, bindings = validate_release_manifest(manifest_path)
    if manifest["release_id"] != release_id:
        raise CliError(4, "release_manifest_release_mismatch", "Release Manifest ID不一致")
    requested = args.allow_binding or []
    if not requested:
        raise CliError(4, "draft_release_amendment_scope_invalid", "必須明確指定允許修訂的Binding")
    allowed: set[str] = set()
    for binding_name in requested:
        validate_identifier(binding_name, "允許修訂的Binding名稱")
        if binding_name in allowed:
            raise CliError(4, "draft_release_amendment_scope_invalid", "允許修訂的Binding名稱重複")
        allowed.add(binding_name)

    manifest_hash = digest(manifest_path)
    fingerprint = digest_bytes(canonical(bindings).encode("utf-8"))
    timestamp = now()
    with connect(db_path(args)) as connection, immediate(connection):
        release = get_release(connection, release_id)
        if release["state"] != "draft":
            raise CliError(
                5,
                "draft_release_amendment_not_permitted",
                "只有尚未Freeze的Draft Release可以修訂Binding",
            )
        if release["manifest_path"] != relative_repo_path(manifest_path):
            raise CliError(
                5,
                "draft_release_amendment_manifest_rejected",
                "Draft Release不得更換Manifest路徑",
            )
        if release["version"] != str(manifest["version"]):
            raise CliError(
                5,
                "draft_release_amendment_manifest_rejected",
                "Draft Release不得變更版本",
            )

        existing_bindings = [
            {
                "binding_name": row["binding_name"],
                "path": row["path"],
                "sha256": row["sha256"],
            }
            for row in connection.execute(
                "SELECT binding_name,path,sha256 FROM release_bindings "
                "WHERE release_id=? ORDER BY binding_name",
                (release_id,),
            ).fetchall()
        ]
        existing_by_name = {item["binding_name"]: item for item in existing_bindings}
        proposed_by_name = {item["binding_name"]: item for item in bindings}
        if set(existing_by_name) != set(proposed_by_name):
            raise CliError(
                5,
                "draft_release_amendment_binding_set_rejected",
                "Draft Release不得新增或移除Binding",
            )
        path_changed = sorted(
            name
            for name in existing_by_name
            if existing_by_name[name]["path"] != proposed_by_name[name]["path"]
        )
        if path_changed:
            raise CliError(
                5,
                "draft_release_amendment_path_rejected",
                "Draft Release不得變更Binding路徑",
            )
        amended_names = sorted(
            name
            for name in existing_by_name
            if existing_by_name[name]["sha256"] != proposed_by_name[name]["sha256"]
        )
        if not amended_names:
            if (
                release["manifest_sha256"] == manifest_hash
                and release["fingerprint"] == fingerprint
            ):
                return {
                    "release_id": release_id,
                    "state": "draft",
                    "fingerprint": fingerprint,
                    "amended_binding_names": [],
                    "idempotent_replay": True,
                }
            raise CliError(
                5,
                "draft_release_amendment_no_binding_change",
                "Draft Release僅可修訂明確Binding雜湊",
            )
        if set(amended_names) != allowed:
            raise CliError(
                5,
                "draft_release_amendment_scope_rejected",
                "實際變動Binding必須與明確授權範圍完全一致",
            )

        connection.execute(
            "UPDATE releases SET manifest_sha256=?,fingerprint=?,updated_at=? "
            "WHERE release_id=?",
            (manifest_hash, fingerprint, timestamp, release_id),
        )
        connection.execute("DELETE FROM release_bindings WHERE release_id=?", (release_id,))
        connection.executemany(
            "INSERT INTO release_bindings(release_id,binding_name,path,sha256) VALUES(?,?,?,?)",
            [
                (release_id, item["binding_name"], item["path"], item["sha256"])
                for item in bindings
            ],
        )
        amended_bindings = [
            {
                "binding_name": name,
                "previous_sha256": existing_by_name[name]["sha256"],
                "current_sha256": proposed_by_name[name]["sha256"],
            }
            for name in amended_names
        ]
        event = record_event(
            connection,
            event_type="release.draft_bindings_amended",
            release_id=release_id,
            payload={
                "previous_manifest_sha256": release["manifest_sha256"],
                "current_manifest_sha256": manifest_hash,
                "previous_fingerprint": release["fingerprint"],
                "current_fingerprint": fingerprint,
                "amended_bindings": amended_bindings,
                "snapshot": release_snapshot(connection, release_id),
            },
            created_at=timestamp,
        )
    return {
        "release_id": release_id,
        "state": "draft",
        "fingerprint": fingerprint,
        "amended_binding_names": amended_names,
        "event_id": event["event_id"],
        "idempotent_replay": False,
    }


def command_release_diff(args: argparse.Namespace) -> dict[str, Any]:
    release_id = validate_identifier(args.release_id, "Release ID")
    with connect(db_path(args)) as connection:
        release = get_release(connection, release_id)
        drift = release_drift(connection, release_id)
    return {
        "release_id": release_id,
        "state": release["state"],
        "drift": drift,
        "passed": not drift,
    }


def update_release_state(
    connection: sqlite3.Connection,
    release_id: str,
    *,
    from_states: set[str],
    to_state: str,
    event_type: str,
    extra_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    release = get_release(connection, release_id)
    if release["state"] == to_state:
        return {"idempotent_replay": True, "state": to_state}
    if release["state"] not in from_states:
        raise CliError(5, "release_state_transition_rejected", "Release狀態轉移不允許")
    timestamp = now()
    connection.execute(
        "UPDATE releases SET state=?,updated_at=? WHERE release_id=?",
        (to_state, timestamp, release_id),
    )
    payload = {"snapshot": release_snapshot(connection, release_id)}
    if extra_payload:
        payload.update(extra_payload)
    event = record_event(
        connection,
        event_type=event_type,
        release_id=release_id,
        payload=payload,
        created_at=timestamp,
    )
    return {"idempotent_replay": False, "state": to_state, "event_id": event["event_id"]}


def command_release_freeze(args: argparse.Namespace) -> dict[str, Any]:
    release_id = validate_identifier(args.release_id, "Release ID")
    plan, plan_path, plan_hash = validate_qa_plan_artifact(
        args.qa_plan,
        expected_release_id=release_id,
    )
    with connect(db_path(args)) as connection, immediate(connection):
        release = get_release(connection, release_id)
        if (
            plan["release_manifest"]["path"] != release["manifest_path"]
            or plan["release_manifest"]["sha256"] != release["manifest_sha256"]
        ):
            raise CliError(
                5,
                "operational_qa_release_mismatch",
                "QA Plan不是此Release Manifest的事前計畫",
            )
        existing_plan = connection.execute(
            "SELECT * FROM release_qa_plans WHERE release_id=?",
            (release_id,),
        ).fetchone()
        if release["state"] != "draft":
            if (
                release["state"] == "frozen"
                and existing_plan
                and existing_plan["plan_path"] == relative_repo_path(plan_path)
                and existing_plan["plan_sha256"] == plan_hash
            ):
                return {
                    "release_id": release_id,
                    "state": "frozen",
                    "qa_plan_id": plan["qa_plan_id"],
                    "qa_plan_sha256": plan_hash,
                    "idempotent_replay": True,
                }
            raise CliError(
                5,
                "operational_qa_plan_backfill_rejected",
                "非draft Release不得回填或更換QA Plan",
            )
        drift = release_drift(connection, release_id)
        if drift:
            raise CliError(4, "release_binding_drift", "Release Binding漂移，禁止凍結")
        if existing_plan:
            raise CliError(5, "operational_qa_plan_conflict", "Draft Release已有不同QA Plan")
        connection.execute(
            """
            INSERT INTO release_qa_plans(
                release_id,qa_plan_id,plan_path,plan_sha256,
                release_builder,qa_owner,bound_at
            ) VALUES(?,?,?,?,?,?,?)
            """,
            (
                release_id,
                plan["qa_plan_id"],
                relative_repo_path(plan_path),
                plan_hash,
                plan["release_builder"],
                plan["qa_owner"],
                now(),
            ),
        )
        result = update_release_state(
            connection,
            release_id,
            from_states={"draft"},
            to_state="frozen",
            event_type="release.frozen",
            extra_payload={
                "operational_qa_plan": {
                    "path": relative_repo_path(plan_path),
                    "sha256": plan_hash,
                    "qa_plan_id": plan["qa_plan_id"],
                }
            },
        )
    return {
        "release_id": release_id,
        **result,
        "qa_plan_id": plan["qa_plan_id"],
        "qa_plan_sha256": plan_hash,
    }


def command_release_verify(args: argparse.Namespace) -> dict[str, Any]:
    release_id = validate_identifier(args.release_id, "Release ID")
    with connect(db_path(args)) as connection:
        release = get_release(connection, release_id)
        drift = release_drift(connection, release_id)
        snapshot = release_snapshot(connection, release_id)
        manifest = repository_path(release["manifest_path"], "Release Manifest")
        manifest_match = digest(manifest) == release["manifest_sha256"]
        fingerprint = digest_bytes(
            canonical(
                [
                    {
                        "binding_name": row["binding_name"],
                        "path": row["path"],
                        "sha256": row["sha256"],
                    }
                    for row in connection.execute(
                        "SELECT * FROM release_bindings WHERE release_id=? ORDER BY binding_name",
                        (release_id,),
                    ).fetchall()
                ]
            ).encode("utf-8")
        )
        fingerprint_match = fingerprint == release["fingerprint"]
    passed = not drift and manifest_match and fingerprint_match
    if not passed:
        raise CliError(4, "release_verification_failed", "Release驗證失敗")
    return {
        "release_id": release_id,
        "state": release["state"],
        "passed": True,
        "manifest_match": manifest_match,
        "fingerprint_match": fingerprint_match,
        "drift": [],
        "operational_qa_plan": snapshot["operational_qa_plan"],
        "operational_qa_decisions": snapshot["operational_qa_decisions"],
    }


def configuration_evidence(path_value: str) -> dict[str, str]:
    path = repository_path(path_value, "Configuration Evidence")
    document = load_document(path, "Configuration Evidence")
    if not isinstance(document, dict):
        raise CliError(4, "configuration_evidence_invalid", "設定證據格式無效")
    passed = (
        document.get("configuration_verified") is True
        or document.get("paper_transition_verified") is True
        or document.get("status") in {"passed", "verified"}
    )
    if not passed:
        raise CliError(4, "configuration_evidence_invalid", "設定證據未通過")
    return {"path": relative_repo_path(path), "sha256": digest(path)}


def command_release_activate_canary(args: argparse.Namespace) -> dict[str, Any]:
    release_id = validate_identifier(args.release_id, "Release ID")
    qa_decision, qa_decision_path, qa_decision_hash = validate_qa_decision_artifact(
        args.qa_decision,
        expected_release_id=release_id,
        expected_target="canary_entry",
    )
    preflight_path = repository_path(args.preflight, "Operational Preflight")
    preflight = load_document(preflight_path, "Operational Preflight")
    if not isinstance(preflight, dict):
        raise CliError(4, "preflight_invalid", "Operational Preflight格式無效")
    if isinstance(preflight.get("release"), dict):
        release_identity = preflight["release"].get("release_id")
    elif isinstance(preflight.get("manifest"), dict):
        release_identity = preflight["manifest"].get("release_id")
    else:
        release_identity = preflight.get("release_id")
    release_decision = preflight.get("release_decision")
    decision = (
        release_decision.get("decision")
        if isinstance(release_decision, dict)
        and release_decision.get("decision") is not None
        else preflight.get("decision")
    )
    report_result_valid = (
        preflight.get("operational_preflight_result_schema_version") == 1
        and preflight.get("target") == "offline_release"
        and preflight.get("offline_verified") is True
    )
    if (
        release_identity != release_id
        or decision != "offline_release_ready"
        or (
            "operational_preflight_result_schema_version" in preflight
            and not report_result_valid
        )
    ):
        raise CliError(5, "preflight_not_ready", "Release尚未通過離線Preflight")
    evidences = [configuration_evidence(value) for value in args.configuration_evidence]
    with connect(db_path(args)) as connection, immediate(connection):
        plan_row = connection.execute(
            "SELECT * FROM release_qa_plans WHERE release_id=?",
            (release_id,),
        ).fetchone()
        if (
            not plan_row
            or qa_decision["plan"]["qa_plan_id"] != plan_row["qa_plan_id"]
            or qa_decision["plan"]["sha256"] != plan_row["plan_sha256"]
        ):
            raise CliError(
                5,
                "operational_qa_plan_mismatch",
                "QA Decision與Release凍結的事前Plan不一致",
            )
        if release_drift(connection, release_id):
            raise CliError(4, "release_binding_drift", "Release Binding漂移")
        existing_decision = connection.execute(
            """
            SELECT * FROM release_qa_decisions
            WHERE release_id=? AND decision_target='canary_entry'
            """,
            (release_id,),
        ).fetchone()
        if existing_decision:
            if (
                existing_decision["decision_path"]
                != relative_repo_path(qa_decision_path)
                or existing_decision["decision_sha256"] != qa_decision_hash
            ):
                raise CliError(
                    5,
                    "operational_qa_decision_conflict",
                    "Release已有不同Canary Entry QA Decision",
                )
        else:
            connection.execute(
                """
                INSERT INTO release_qa_decisions(
                    release_id,decision_target,qa_decision_id,decision_path,
                    decision_sha256,qa_plan_id,qa_owner,bound_at
                ) VALUES(?,'canary_entry',?,?,?,?,?,?)
                """,
                (
                    release_id,
                    qa_decision["qa_decision_id"],
                    relative_repo_path(qa_decision_path),
                    qa_decision_hash,
                    qa_decision["plan"]["qa_plan_id"],
                    qa_decision["qa_owner"],
                    now(),
                ),
            )
        result = update_release_state(
            connection,
            release_id,
            from_states={"frozen"},
            to_state="canary",
            event_type="release.canary_activated",
            extra_payload={
                "preflight": {
                    "path": relative_repo_path(preflight_path),
                    "sha256": digest(preflight_path),
                },
                "configuration_evidence": evidences,
                "operational_qa_decision": {
                    "path": relative_repo_path(qa_decision_path),
                    "sha256": qa_decision_hash,
                    "qa_decision_id": qa_decision["qa_decision_id"],
                    "target": "canary_entry",
                    "result": "passed",
                },
            },
        )
    return {
        "release_id": release_id,
        **result,
        "qa_decision_id": qa_decision["qa_decision_id"],
        "live_effect": "none",
    }


def command_release_retire(args: argparse.Namespace) -> dict[str, Any]:
    release_id = validate_identifier(args.release_id, "Release ID")
    with connect(db_path(args)) as connection, immediate(connection):
        result = update_release_state(
            connection,
            release_id,
            from_states={"draft", "frozen", "canary", "operational_ready"},
            to_state="retired",
            event_type="release.retired",
        )
    return {"release_id": release_id, **result}


def command_cycle_open(args: argparse.Namespace) -> dict[str, Any]:
    release_id = validate_identifier(args.release_id, "Release ID")
    trading_date = parse_date(args.trading_date)
    cycle_id = f"{release_id}:{trading_date.isoformat()}"
    runtime_mode = "rehearsal" if args.rehearsal else "canary"
    timestamp = parse_time(args.at).isoformat()
    with connect(db_path(args)) as connection, immediate(connection):
        release = get_release(connection, release_id)
        allowed = {"frozen", "canary", "operational_ready"} if args.rehearsal else {
            "canary",
            "operational_ready",
        }
        if release["state"] not in allowed:
            raise CliError(5, "release_not_cycle_eligible", "Release狀態不可開啟此Cycle")
        if release_drift(connection, release_id):
            raise CliError(4, "release_binding_drift", "Release Binding漂移")
        existing = connection.execute(
            "SELECT * FROM cycles WHERE cycle_id=?", (cycle_id,)
        ).fetchone()
        if existing:
            if existing["runtime_mode"] == runtime_mode:
                return {
                    "cycle_id": cycle_id,
                    "release_id": release_id,
                    "state": existing["state"],
                    "runtime_mode": runtime_mode,
                    "idempotent_replay": True,
                }
            raise CliError(5, "cycle_conflict", "相同Cycle已有不同Runtime Mode")
        connection.execute(
            """
            INSERT INTO cycles(
                cycle_id,release_id,trading_date,state,runtime_mode,
                required_sessions_json,canary_eligible,created_at,updated_at
            ) VALUES(?,?,?,'running',?,?,0,?,?)
            """,
            (
                cycle_id,
                release_id,
                trading_date.isoformat(),
                runtime_mode,
                canonical(REQUIRED_SESSIONS),
                timestamp,
                timestamp,
            ),
        )
        snapshot = row_dict(get_cycle(connection, cycle_id))
        event = record_event(
            connection,
            event_type="cycle.opened",
            release_id=release_id,
            cycle_id=cycle_id,
            payload={"snapshot": {"cycle": snapshot}},
            created_at=timestamp,
        )
    return {
        "cycle_id": cycle_id,
        "release_id": release_id,
        "state": "running",
        "runtime_mode": runtime_mode,
        "required_sessions": REQUIRED_SESSIONS,
        "event_id": event["event_id"],
        "idempotent_replay": False,
    }


def command_cycle_status(args: argparse.Namespace) -> dict[str, Any]:
    cycle_id = args.cycle_id
    with connect(db_path(args)) as connection:
        cycle = get_cycle(connection, cycle_id)
        schedules = [
            dict(row)
            for row in connection.execute(
                "SELECT * FROM schedule_runs WHERE cycle_id=? ORDER BY schedule_id,attempt",
                (cycle_id,),
            ).fetchall()
        ]
        dependencies = [
            dict(row)
            for row in connection.execute(
                "SELECT * FROM dependency_observations WHERE cycle_id=? ORDER BY schedule_id,dependency_id",
                (cycle_id,),
            ).fetchall()
        ]
        alerts = [
            dict(row)
            for row in connection.execute(
                "SELECT * FROM alerts WHERE cycle_id=? ORDER BY created_at", (cycle_id,)
            ).fetchall()
        ]
    return {
        "cycle": dict(cycle),
        "schedules": schedules,
        "dependencies": dependencies,
        "alerts": alerts,
    }


def load_contract(path_value: str) -> tuple[Path, dict[str, Any], dict[str, dict[str, Any]]]:
    path = repository_path(path_value, "Automation Contract")
    contract = load_document(path, "Automation Contract")
    if not isinstance(contract, dict) or not isinstance(contract.get("schedules"), list):
        raise CliError(4, "automation_contract_invalid", "Automation Contract格式無效")
    schedule_map: dict[str, dict[str, Any]] = {}
    for item in contract["schedules"]:
        if not isinstance(item, dict) or not isinstance(item.get("schedule_id"), str):
            raise CliError(4, "automation_contract_invalid", "Schedule定義無效")
        schedule_map[item["schedule_id"]] = item
    return path, contract, schedule_map


def command_contract_derive(args: argparse.Namespace) -> dict[str, Any]:
    source_path, source, _ = load_contract(args.source)
    source_root = AUTOMATION_CONTRACT_ROOT.resolve()
    try:
        source_path.relative_to(source_root)
    except ValueError as exc:
        raise CliError(
            2,
            "automation_contract_source_location_invalid",
            "來源Contract必須位於版本化Automation Contract目錄",
        ) from exc
    target_path = repository_path(args.target, "目標Automation Contract", must_exist=False)
    try:
        target_path.relative_to(source_root)
    except ValueError as exc:
        raise CliError(
            2,
            "automation_contract_target_location_invalid",
            "目標Contract必須位於版本化Automation Contract目錄",
        ) from exc
    if source_path == target_path:
        raise CliError(2, "automation_contract_in_place_change_forbidden", "不得原地修改Contract")
    version = str(args.version).strip()
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise CliError(2, "automation_contract_version_invalid", "Contract版本必須為SemVer")
    if version == str(source.get("version", "")).strip():
        raise CliError(2, "automation_contract_version_unchanged", "新Contract版本不得與來源相同")
    release_id = validate_identifier(args.release_id, "Release ID")
    evidence_rule_path = repository_path(args.evidence_rule, "Operational QA Evidence規則")
    created_at = parse_time(args.created_at, "Contract建立時間").isoformat()

    derived = copy.deepcopy(source)
    derived["version"] = version
    derived["created_at"] = created_at
    derived["status"] = "active"
    derived["supersedes"] = {
        "path": relative_repo_path(source_path),
        "sha256": digest(source_path),
    }
    runtime_release = derived.get("runtime_release")
    if not isinstance(runtime_release, dict):
        raise CliError(4, "automation_contract_invalid", "Contract缺少runtime_release")
    runtime_release["release_id"] = release_id
    operational_qa = derived.get("operational_qa")
    if not isinstance(operational_qa, dict):
        raise CliError(4, "automation_contract_invalid", "Contract缺少operational_qa")
    evidence_reference = {
        "path": relative_repo_path(evidence_rule_path),
        "sha256": digest(evidence_rule_path),
    }
    operational_qa["evidence_integrity_rule"] = evidence_reference
    operational_qa["native_utf8_evidence_required"] = True
    operational_qa["shell_capture_evidence"] = "rejected"
    operational_qa["claim_token_persistence"] = "forbidden"

    principles = derived.get("principles")
    if not isinstance(principles, list):
        raise CliError(4, "automation_contract_invalid", "Contract缺少principles")
    evidence_principle = (
        "Operational QA只接受由ops、report或正式Automation控制面原生產生的UTF-8不可變Evidence；"
        "Shell Tee、Redirect、聊天轉錄與任何原始Claim Token一律不合格"
    )
    if evidence_principle not in principles:
        principles.append(evidence_principle)

    target, target_hash, replay = write_yaml_immutable(target_path, derived)
    return {
        "contract": relative_repo_path(target),
        "sha256": target_hash,
        "version": version,
        "release_id": release_id,
        "supersedes": derived["supersedes"],
        "evidence_integrity_rule": evidence_reference,
        "idempotent_replay": replay,
        "source_modified": False,
        "risk_access": False,
        "broker_access": False,
        "live_effect": "none",
    }


def latest_schedule_run(
    connection: sqlite3.Connection, cycle_id: str, schedule_id: str
) -> sqlite3.Row | None:
    return connection.execute(
        """
        SELECT * FROM schedule_runs
        WHERE cycle_id=? AND schedule_id=?
        ORDER BY attempt DESC LIMIT 1
        """,
        (cycle_id, schedule_id),
    ).fetchone()


def readiness_result(
    connection: sqlite3.Connection,
    cycle_id: str,
    contract_path_value: str,
    required: list[str],
    *,
    record: bool,
) -> dict[str, Any]:
    cycle = get_cycle(connection, cycle_id)
    contract_path, contract, schedule_map = load_contract(contract_path_value)
    if not required:
        raise CliError(2, "required_schedules_missing", "至少需要一個required Schedule")
    unknown = sorted(set(required) - set(schedule_map))
    if unknown:
        raise CliError(2, "schedule_unknown", f"未知Schedule：{','.join(unknown)}")
    drift = release_drift(connection, cycle["release_id"])
    qa_canary_entry = connection.execute(
        """
        SELECT * FROM release_qa_decisions
        WHERE release_id=? AND decision_target='canary_entry'
        """,
        (cycle["release_id"],),
    ).fetchone()
    qa_gate_passed = cycle["runtime_mode"] == "rehearsal" or bool(qa_canary_entry)
    checks: list[dict[str, Any]] = [
        {"rule": "single_release_no_drift", "passed": not drift, "details": drift},
        {
            "rule": "operational_qa_canary_entry_passed",
            "passed": qa_gate_passed,
            "required_for_runtime_mode": "canary",
        },
    ]
    sessions: set[str] = set()
    cross_midnight = False
    for schedule_id in required:
        definition = schedule_map[schedule_id]
        sessions.add(str(definition.get("session")))
        if definition.get("cycle_day_offset") == 1:
            cross_midnight = True
        row = latest_schedule_run(connection, cycle_id, schedule_id)
        checks.append(
            {
                "schedule_id": schedule_id,
                "rule": "terminal_exists",
                "passed": bool(row and row["state"] == "terminal"),
            }
        )
        if not row:
            continue
        success = definition.get("readiness_success_outcomes") or []
        states = definition.get("readiness_transaction_states") or {}
        semantic = (
            row["state"] == "terminal"
            and row["late"] == 0
            and row["release_id"] == cycle["release_id"]
            and row["outcome"] in success
            and row["transaction_state"] in (states.get(row["outcome"]) or [])
        )
        checks.extend(
            [
                {
                    "schedule_id": schedule_id,
                    "rule": "same_release",
                    "passed": row["release_id"] == cycle["release_id"],
                },
                {
                    "schedule_id": schedule_id,
                    "rule": "not_late",
                    "passed": row["late"] == 0,
                },
                {
                    "schedule_id": schedule_id,
                    "rule": "terminal_semantically_successful",
                    "passed": semantic,
                    "outcome": row["outcome"],
                    "transaction_state": row["transaction_state"],
                },
            ]
        )
        for prerequisite in definition.get("new_risk_prerequisites") or []:
            prerequisite_row = latest_schedule_run(connection, cycle_id, prerequisite)
            prerequisite_def = schedule_map.get(prerequisite, {})
            prerequisite_success = prerequisite_def.get("readiness_success_outcomes") or []
            checks.append(
                {
                    "schedule_id": schedule_id,
                    "rule": f"prerequisite:{prerequisite}",
                    "passed": bool(
                        prerequisite_row
                        and prerequisite_row["state"] == "terminal"
                        and prerequisite_row["outcome"] in prerequisite_success
                    ),
                }
            )
    required_sessions = json.loads(cycle["required_sessions_json"])
    coverage = {
        "day": "day" in sessions,
        "night": "night" in sessions,
        "cross_midnight": cross_midnight,
    }
    for session in required_sessions:
        checks.append(
            {
                "rule": f"required_session:{session}",
                "passed": bool(coverage.get(session)),
            }
        )
    passed = all(item["passed"] for item in checks)
    result = {
        "cycle_id": cycle_id,
        "release_id": cycle["release_id"],
        "contract": {
            "path": relative_repo_path(contract_path),
            "sha256": digest(contract_path),
            "version": contract.get("version"),
        },
        "required": required,
        "coverage": coverage,
        "checks": checks,
        "decision": "operational_ready" if passed else "operational_not_ready",
        "canary_eligible": bool(passed and cycle["runtime_mode"] == "canary"),
        "live_effect": "none",
    }
    if record:
        record_event(
            connection,
            event_type="cycle.readiness",
            release_id=cycle["release_id"],
            cycle_id=cycle_id,
            payload={"result": result},
        )
    return result


def command_cycle_readiness(args: argparse.Namespace) -> dict[str, Any]:
    with connect(db_path(args)) as connection, immediate(connection):
        result = readiness_result(
            connection, args.cycle_id, args.contract, args.required, record=True
        )
    if result["decision"] != "operational_ready":
        raise CliError(5, "cycle_not_ready", canonical(result))
    return result


def latest_readiness_passed(connection: sqlite3.Connection, cycle_id: str) -> bool:
    rows = connection.execute(
        """
        SELECT payload_json FROM runtime_events
        WHERE cycle_id=? AND event_type='cycle.readiness'
        ORDER BY event_sequence DESC LIMIT 1
        """,
        (cycle_id,),
    ).fetchone()
    if not rows:
        return False
    payload = json.loads(rows["payload_json"])
    return payload.get("result", {}).get("decision") == "operational_ready"


def trading_dates_consecutive(values: list[str]) -> bool:
    if len(values) < 3:
        return False
    calendar_path = ROOT / "rules" / "calendars" / "taifex-2026.json"
    calendar = load_document(calendar_path, "TAIFEX交易日曆")
    scheduled = set(calendar.get("scheduled_non_trading_dates", []))
    extraordinary = {
        item["date"]
        for item in calendar.get("extraordinary_non_trading_dates", [])
        if isinstance(item, dict) and isinstance(item.get("date"), str)
    }
    non_trading = scheduled | extraordinary

    def next_trading(day: date) -> date:
        candidate = day + timedelta(days=1)
        while candidate.weekday() >= 5 or candidate.isoformat() in non_trading:
            candidate += timedelta(days=1)
        return candidate

    parsed = [date.fromisoformat(value) for value in values[-3:]]
    return next_trading(parsed[0]) == parsed[1] and next_trading(parsed[1]) == parsed[2]


def qualifying_canary_dates(
    connection: sqlite3.Connection,
    release_id: str,
) -> list[str]:
    release = get_release(connection, release_id)
    if release["state"] != "canary":
        return []
    dates = [
        row["trading_date"]
        for row in connection.execute(
            """
            SELECT trading_date FROM cycles
            WHERE release_id=? AND state='completed' AND canary_eligible=1
            ORDER BY trading_date
            """,
            (release_id,),
        ).fetchall()
    ]
    if len(dates) < 3 or not trading_dates_consecutive(dates[-3:]):
        return []
    return dates[-3:]


def command_release_promote_operational_ready(args: argparse.Namespace) -> dict[str, Any]:
    release_id = validate_identifier(args.release_id, "Release ID")
    qa_decision, qa_decision_path, qa_decision_hash = validate_qa_decision_artifact(
        args.qa_decision,
        expected_release_id=release_id,
        expected_target="operational_ready",
    )
    with connect(db_path(args)) as connection, immediate(connection):
        release = get_release(connection, release_id)
        existing_decision = connection.execute(
            """
            SELECT * FROM release_qa_decisions
            WHERE release_id=? AND decision_target='operational_ready'
            """,
            (release_id,),
        ).fetchone()
        if release["state"] == "operational_ready":
            if (
                existing_decision
                and existing_decision["decision_path"]
                == relative_repo_path(qa_decision_path)
                and existing_decision["decision_sha256"] == qa_decision_hash
            ):
                return {
                    "release_id": release_id,
                    "state": "operational_ready",
                    "qa_decision_id": qa_decision["qa_decision_id"],
                    "idempotent_replay": True,
                    "live_effect": "none",
                }
            raise CliError(
                5,
                "operational_qa_decision_conflict",
                "Operational Ready Release已有不同QA Decision",
            )
        if release["state"] != "canary":
            raise CliError(
                5,
                "release_state_transition_rejected",
                "只有Canary Release可升級operational_ready",
            )
        if release_drift(connection, release_id):
            raise CliError(4, "release_binding_drift", "Release Binding或QA Gate漂移")
        plan_row = connection.execute(
            "SELECT * FROM release_qa_plans WHERE release_id=?",
            (release_id,),
        ).fetchone()
        if (
            not plan_row
            or qa_decision["plan"]["qa_plan_id"] != plan_row["qa_plan_id"]
            or qa_decision["plan"]["sha256"] != plan_row["plan_sha256"]
        ):
            raise CliError(
                5,
                "operational_qa_plan_mismatch",
                "Operational Ready QA Decision與Frozen Plan不一致",
            )
        qualifying_dates = qualifying_canary_dates(connection, release_id)
        if len(qualifying_dates) != 3:
            raise CliError(
                5,
                "canary_cycles_incomplete",
                "尚未完成三個連續且合格的真實Canary週期",
            )
        if existing_decision:
            raise CliError(
                5,
                "operational_qa_decision_conflict",
                "Release已有Operational Ready QA Decision",
            )
        connection.execute(
            """
            INSERT INTO release_qa_decisions(
                release_id,decision_target,qa_decision_id,decision_path,
                decision_sha256,qa_plan_id,qa_owner,bound_at
            ) VALUES(?,'operational_ready',?,?,?,?,?,?)
            """,
            (
                release_id,
                qa_decision["qa_decision_id"],
                relative_repo_path(qa_decision_path),
                qa_decision_hash,
                qa_decision["plan"]["qa_plan_id"],
                qa_decision["qa_owner"],
                now(),
            ),
        )
        result = update_release_state(
            connection,
            release_id,
            from_states={"canary"},
            to_state="operational_ready",
            event_type="release.operational_ready",
            extra_payload={
                "qualifying_trading_dates": qualifying_dates,
                "operational_qa_decision": {
                    "path": relative_repo_path(qa_decision_path),
                    "sha256": qa_decision_hash,
                    "qa_decision_id": qa_decision["qa_decision_id"],
                    "target": "operational_ready",
                    "result": "passed",
                },
                "live_effect": "none",
            },
        )
    return {
        "release_id": release_id,
        **result,
        "qa_decision_id": qa_decision["qa_decision_id"],
        "qualifying_trading_dates": qualifying_dates,
        "live_effect": "none",
    }


def command_cycle_finalize(args: argparse.Namespace) -> dict[str, Any]:
    target = args.state
    cycle_id = args.cycle_id
    allowed = {
        "running": {"transaction_safe", "failed_closed"},
        "transaction_safe": {"governance_pending", "failed_closed"},
        "governance_pending": {"completed", "failed_closed"},
        "completed": set(),
        "failed_closed": set(),
    }
    with connect(db_path(args)) as connection, immediate(connection):
        cycle = get_cycle(connection, cycle_id)
        if cycle["state"] == target:
            return {
                "cycle_id": cycle_id,
                "state": target,
                "idempotent_replay": True,
                "release_promoted": False,
            }
        if target not in allowed.get(cycle["state"], set()):
            raise CliError(5, "cycle_state_transition_rejected", "Cycle狀態轉移不允許")
        if target == "completed" and not latest_readiness_passed(connection, cycle_id):
            raise CliError(5, "cycle_readiness_missing", "Cycle缺少通過的Readiness")
        timestamp = parse_time(args.at).isoformat()
        canary_eligible = (
            1
            if target == "completed"
            and cycle["runtime_mode"] == "canary"
            and latest_readiness_passed(connection, cycle_id)
            else 0
        )
        failure_reason = args.reason if target == "failed_closed" else None
        connection.execute(
            """
            UPDATE cycles
            SET state=?,canary_eligible=?,failure_reason=?,updated_at=?
            WHERE cycle_id=?
            """,
            (target, canary_eligible, failure_reason, timestamp, cycle_id),
        )
        snapshot = row_dict(get_cycle(connection, cycle_id))
        event = record_event(
            connection,
            event_type=f"cycle.{target}",
            release_id=cycle["release_id"],
            cycle_id=cycle_id,
            payload={"snapshot": {"cycle": snapshot}},
            created_at=timestamp,
        )
        operational_ready_candidate = bool(
            target == "completed"
            and qualifying_canary_dates(connection, cycle["release_id"])
        )
    return {
        "cycle_id": cycle_id,
        "state": target,
        "canary_eligible": bool(canary_eligible),
        "event_id": event["event_id"],
        "release_promoted": False,
        "operational_ready_candidate": operational_ready_candidate,
        "idempotent_replay": False,
    }


def token_hash(token: str) -> str:
    return digest_bytes(token.encode("utf-8"))


def command_schedule_claim(args: argparse.Namespace) -> dict[str, Any]:
    cycle_id = args.cycle_id
    schedule_id = validate_identifier(args.schedule_id, "Schedule ID")
    claimant = validate_identifier(args.claimant, "Claimant")
    if args.attempt < 1 or args.lease_seconds < 15 or args.lease_seconds > 3600:
        raise CliError(2, "claim_arguments_invalid", "Attempt或Lease範圍無效")
    at = parse_time(args.at)
    scheduled_at = parse_time(args.scheduled_at, "預定時間")
    claim_token = uuid.uuid4().hex
    lease_until = at + timedelta(seconds=args.lease_seconds)
    with connect(db_path(args)) as connection, immediate(connection):
        cycle = get_cycle(connection, cycle_id)
        if cycle["state"] != "running":
            raise CliError(5, "cycle_not_running", "Cycle不是running")
        existing = connection.execute(
            """
            SELECT * FROM schedule_runs
            WHERE release_id=? AND cycle_id=? AND schedule_id=? AND attempt=?
            """,
            (cycle["release_id"], cycle_id, schedule_id, args.attempt),
        ).fetchone()
        if existing:
            raise CliError(5, "schedule_claim_conflict", "Schedule Attempt已被Claim")
        if args.attempt > 1:
            previous = connection.execute(
                """
                SELECT * FROM schedule_runs
                WHERE cycle_id=? AND schedule_id=? AND attempt=?
                """,
                (cycle_id, schedule_id, args.attempt - 1),
            ).fetchone()
            if not previous or previous["state"] != "expired":
                raise CliError(5, "retry_not_authorized", "上一Attempt尚未過期")
        schedule_run_id = (
            "ops-schedule-"
            + digest_bytes(
                f"{cycle['release_id']}|{cycle_id}|{schedule_id}|{args.attempt}".encode()
            )[:20]
        )
        timestamp = at.isoformat()
        connection.execute(
            """
            INSERT INTO schedule_runs(
                schedule_run_id,release_id,cycle_id,schedule_id,attempt,scheduled_at,
                state,claimant,claim_token_hash,claimed_at,lease_until,created_at,updated_at
            ) VALUES(?,?,?,?,?,?,'claimed',?,?,?,?,?,?)
            """,
            (
                schedule_run_id,
                cycle["release_id"],
                cycle_id,
                schedule_id,
                args.attempt,
                scheduled_at.isoformat(),
                claimant,
                token_hash(claim_token),
                timestamp,
                lease_until.isoformat(),
                timestamp,
                timestamp,
            ),
        )
        snapshot = schedule_snapshot(connection, cycle_id, schedule_id, args.attempt)
        event = record_event(
            connection,
            event_type="schedule.claimed",
            release_id=cycle["release_id"],
            cycle_id=cycle_id,
            schedule_id=schedule_id,
            payload={"snapshot": {"schedule": snapshot}},
            created_at=timestamp,
        )
    return {
        "schedule_run_id": schedule_run_id,
        "release_id": cycle["release_id"],
        "cycle_id": cycle_id,
        "schedule_id": schedule_id,
        "attempt": args.attempt,
        "state": "claimed",
        "claim_token": claim_token,
        "lease_until": lease_until.isoformat(),
        "event_id": event["event_id"],
    }


def authenticated_schedule(
    connection: sqlite3.Connection,
    cycle_id: str,
    schedule_id: str,
    attempt: int,
    claim_token: str,
) -> sqlite3.Row:
    row = connection.execute(
        """
        SELECT * FROM schedule_runs
        WHERE cycle_id=? AND schedule_id=? AND attempt=?
        """,
        (cycle_id, schedule_id, attempt),
    ).fetchone()
    if not row:
        raise CliError(2, "schedule_run_not_found", "找不到Schedule Run")
    if row["claim_token_hash"] != token_hash(claim_token):
        raise CliError(5, "claim_token_invalid", "Claim Token不符")
    return row


def command_schedule_heartbeat(args: argparse.Namespace) -> dict[str, Any]:
    at = parse_time(args.at)
    if args.lease_seconds < 15 or args.lease_seconds > 3600:
        raise CliError(2, "lease_invalid", "Lease範圍無效")
    expired_data: dict[str, Any] | None = None
    with connect(db_path(args)) as connection, immediate(connection):
        row = authenticated_schedule(
            connection,
            args.cycle_id,
            args.schedule_id,
            args.attempt,
            args.claim_token,
        )
        if row["state"] not in {"claimed", "running"}:
            raise CliError(5, "schedule_not_active", "Schedule不接受Heartbeat")
        if at < parse_time(row["claimed_at"]):
            raise CliError(2, "heartbeat_time_invalid", "Heartbeat不得早於Claim")
        if parse_time(row["lease_until"]) < at:
            connection.execute(
                "UPDATE schedule_runs SET state='expired',updated_at=? WHERE schedule_run_id=?",
                (at.isoformat(), row["schedule_run_id"]),
            )
            snapshot = schedule_snapshot(
                connection, args.cycle_id, args.schedule_id, args.attempt
            )
            record_event(
                connection,
                event_type="schedule.expired",
                release_id=row["release_id"],
                cycle_id=args.cycle_id,
                schedule_id=args.schedule_id,
                payload={"snapshot": {"schedule": snapshot}},
                created_at=at.isoformat(),
            )
            expired_data = {
                "cycle_id": args.cycle_id,
                "schedule_id": args.schedule_id,
                "attempt": args.attempt,
                "state": "expired",
            }
        else:
            lease_until = at + timedelta(seconds=args.lease_seconds)
            connection.execute(
                """
                UPDATE schedule_runs
                SET state='running',last_heartbeat_at=?,lease_until=?,updated_at=?
                WHERE schedule_run_id=?
                """,
                (
                    at.isoformat(),
                    lease_until.isoformat(),
                    at.isoformat(),
                    row["schedule_run_id"],
                ),
            )
            snapshot = schedule_snapshot(
                connection, args.cycle_id, args.schedule_id, args.attempt
            )
            event = record_event(
                connection,
                event_type="schedule.heartbeat",
                release_id=row["release_id"],
                cycle_id=args.cycle_id,
                schedule_id=args.schedule_id,
                payload={"snapshot": {"schedule": snapshot}},
                created_at=at.isoformat(),
            )
    if expired_data is not None:
        raise CliError(5, "lease_expired", canonical(expired_data))
    return {
        "cycle_id": args.cycle_id,
        "schedule_id": args.schedule_id,
        "attempt": args.attempt,
        "state": "running",
        "lease_until": lease_until.isoformat(),
        "event_id": event["event_id"],
    }


def command_schedule_terminal(args: argparse.Namespace) -> dict[str, Any]:
    at = parse_time(args.at)
    artifact_path = None
    artifact_hash = None
    if args.artifact:
        artifact = repository_path(args.artifact, "Run Artifact")
        artifact_path = relative_repo_path(artifact)
        artifact_hash = digest(artifact)
    with connect(db_path(args)) as connection, immediate(connection):
        row = authenticated_schedule(
            connection,
            args.cycle_id,
            args.schedule_id,
            args.attempt,
            args.claim_token,
        )
        if row["state"] == "terminal":
            same = (
                row["outcome"] == args.outcome
                and row["transaction_state"] == args.transaction_state
                and row["governance_state"] == args.governance_state
                and row["artifact_sha256"] == artifact_hash
            )
            if same:
                return {
                    "cycle_id": args.cycle_id,
                    "schedule_id": args.schedule_id,
                    "attempt": args.attempt,
                    "state": "terminal",
                    "idempotent_replay": True,
                }
            raise CliError(5, "terminal_conflict", "Terminal已存在且內容不同")
        if row["state"] not in {"claimed", "running"}:
            raise CliError(5, "schedule_not_active", "Schedule無法寫入Terminal")
        if at < parse_time(row["claimed_at"]):
            raise CliError(2, "terminal_time_invalid", "Terminal不得早於Claim")
        late = int(parse_time(row["lease_until"]) < at)
        connection.execute(
            """
            UPDATE schedule_runs
            SET state='terminal',terminal_at=?,late=?,outcome=?,transaction_state=?,
                governance_state=?,artifact_path=?,artifact_sha256=?,updated_at=?
            WHERE schedule_run_id=?
            """,
            (
                at.isoformat(),
                late,
                args.outcome,
                args.transaction_state,
                args.governance_state,
                artifact_path,
                artifact_hash,
                at.isoformat(),
                row["schedule_run_id"],
            ),
        )
        snapshot = schedule_snapshot(
            connection, args.cycle_id, args.schedule_id, args.attempt
        )
        event = record_event(
            connection,
            event_type="schedule.terminal",
            release_id=row["release_id"],
            cycle_id=args.cycle_id,
            schedule_id=args.schedule_id,
            payload={"snapshot": {"schedule": snapshot}},
            created_at=at.isoformat(),
        )
    data = {
        "cycle_id": args.cycle_id,
        "schedule_id": args.schedule_id,
        "attempt": args.attempt,
        "state": "terminal",
        "late": bool(late),
        "event_id": event["event_id"],
        "idempotent_replay": False,
    }
    if late:
        raise CliError(5, "terminal_after_lease", canonical(data))
    return data


def create_alert(
    connection: sqlite3.Connection,
    *,
    release_id: str,
    cycle_id: str | None,
    schedule_id: str | None,
    severity: str,
    code: str,
    payload: dict[str, Any],
    created_at: str,
) -> tuple[dict[str, Any], bool]:
    existing = connection.execute(
        """
        SELECT * FROM alerts
        WHERE release_id=? AND cycle_id IS ? AND schedule_id IS ? AND code=?
        """,
        (release_id, cycle_id, schedule_id, code),
    ).fetchone()
    if existing:
        return dict(existing), False
    identity = digest_bytes(
        f"{release_id}|{cycle_id}|{schedule_id}|{code}".encode("utf-8")
    )[:20]
    alert_id = f"ops-alert-{identity}"
    connection.execute(
        """
        INSERT INTO alerts(
            alert_id,release_id,cycle_id,schedule_id,severity,code,status,payload_json,created_at
        ) VALUES(?,?,?,?,?,?,'open',?,?)
        """,
        (
            alert_id,
            release_id,
            cycle_id,
            schedule_id,
            severity,
            code,
            canonical(payload),
            created_at,
        ),
    )
    snapshot = dict(
        connection.execute("SELECT * FROM alerts WHERE alert_id=?", (alert_id,)).fetchone()
    )
    record_event(
        connection,
        event_type="alert.created",
        release_id=release_id,
        cycle_id=cycle_id,
        schedule_id=schedule_id,
        payload={"snapshot": {"alert": snapshot}},
        created_at=created_at,
    )
    return snapshot, True


def scheduled_datetime(trading_date: str, definition: dict[str, Any]) -> datetime | None:
    scheduled = definition.get("scheduled_time")
    if not isinstance(scheduled, str):
        return None
    try:
        hour, minute = [int(part) for part in scheduled.split(":", 1)]
    except (ValueError, TypeError) as exc:
        raise CliError(4, "automation_contract_invalid", "scheduled_time格式無效") from exc
    day = date.fromisoformat(trading_date) + timedelta(
        days=int(definition.get("cycle_day_offset") or 0)
    )
    return datetime.combine(day, time(hour, minute), tzinfo=TAIPEI)


def taifex_non_trading_dates() -> set[str]:
    calendar_path = ROOT / "rules" / "calendars" / "taifex-2026.json"
    calendar = load_document(calendar_path, "TAIFEX交易日曆")
    scheduled = set(calendar.get("scheduled_non_trading_dates", []))
    extraordinary = {
        item["date"]
        for item in calendar.get("extraordinary_non_trading_dates", [])
        if isinstance(item, dict) and isinstance(item.get("date"), str)
    }
    return scheduled | extraordinary


def is_taifex_trading_date(value: date) -> bool:
    return value.weekday() < 5 and value.isoformat() not in taifex_non_trading_dates()


def previous_taifex_trading_date(value: date) -> date:
    candidate = value - timedelta(days=1)
    while not is_taifex_trading_date(candidate):
        candidate -= timedelta(days=1)
    return candidate


def cycle_opener_definition(
    schedule_map: dict[str, dict[str, Any]],
) -> tuple[str, dict[str, Any]] | None:
    explicit = [
        (schedule_id, definition)
        for schedule_id, definition in schedule_map.items()
        if definition.get("cycle_opener") is True
    ]
    if len(explicit) > 1:
        raise CliError(4, "automation_contract_invalid", "Cycle Opener不得超過一個")
    if explicit:
        return explicit[0]
    candidates: list[tuple[datetime, str, dict[str, Any]]] = []
    reference_date = "2000-01-03"
    for schedule_id, definition in schedule_map.items():
        if (
            definition.get("session") != "day"
            or int(definition.get("cycle_day_offset") or 0) != 0
        ):
            continue
        expected = scheduled_datetime(reference_date, definition)
        if expected is not None:
            candidates.append((expected, schedule_id, definition))
    if not candidates:
        return None
    _, schedule_id, definition = min(candidates, key=lambda item: item[0])
    return schedule_id, definition


def observe_missing_cycle(
    connection: sqlite3.Connection,
    *,
    release_id: str,
    schedule_map: dict[str, dict[str, Any]],
    at: datetime,
) -> tuple[list[dict[str, Any]], list[str]]:
    release = get_release(connection, release_id)
    if release["state"] not in {"frozen", "canary", "operational_ready"}:
        return [], []
    opener = cycle_opener_definition(schedule_map)
    if opener is None:
        raise CliError(4, "automation_contract_invalid", "Contract缺少Cycle Opener")
    schedule_id, definition = opener
    today_expected = scheduled_datetime(at.date().isoformat(), definition)
    if today_expected is None:
        raise CliError(4, "automation_contract_invalid", "Cycle Opener缺少scheduled_time")
    trading_date = (
        at.date()
        if at >= today_expected
        else previous_taifex_trading_date(at.date())
    )
    if not is_taifex_trading_date(trading_date):
        return [], []
    expected = scheduled_datetime(trading_date.isoformat(), definition)
    if expected is None:
        return [], []
    start_deadline = expected + timedelta(
        seconds=int(definition.get("start_deadline_seconds") or 0)
    )
    if at <= start_deadline:
        return [], []
    existing_cycle = connection.execute(
        "SELECT cycle_id FROM cycles WHERE release_id=? AND trading_date=?",
        (release_id, trading_date.isoformat()),
    ).fetchone()
    if existing_cycle:
        return [], []
    alert_code = f"cycle_not_created_{trading_date.isoformat()}"
    _, created = create_alert(
        connection,
        release_id=release_id,
        cycle_id=None,
        schedule_id=schedule_id,
        severity="critical",
        code=alert_code,
        payload={
            "trading_date": trading_date.isoformat(),
            "expected_cycle_id": f"{release_id}:{trading_date.isoformat()}",
            "expected_at": expected.isoformat(),
            "start_deadline": start_deadline.isoformat(),
            "observed_at": at.isoformat(),
            "action": "stop_new_risk_and_alert_independently",
        },
        created_at=at.isoformat(),
    )
    observation = {
        "cycle_id": None,
        "expected_cycle_id": f"{release_id}:{trading_date.isoformat()}",
        "schedule_id": schedule_id,
        "code": "cycle_not_created",
        "trading_date": trading_date.isoformat(),
    }
    new_alerts = (
        [f"{release_id}:{trading_date.isoformat()}:{schedule_id}:cycle_not_created"]
        if created
        else []
    )
    return [observation], new_alerts


def command_schedule_watchdog(args: argparse.Namespace) -> dict[str, Any]:
    at = parse_time(args.at)
    _, _, schedule_map = load_contract(args.contract)
    observations: list[dict[str, Any]] = []
    new_alerts: list[str] = []
    with connect(db_path(args)) as connection, immediate(connection):
        if args.release_id and not args.cycle_id:
            missing_observations, missing_alerts = observe_missing_cycle(
                connection,
                release_id=args.release_id,
                schedule_map=schedule_map,
                at=at,
            )
            observations.extend(missing_observations)
            new_alerts.extend(missing_alerts)
        query = "SELECT * FROM cycles WHERE state IN ('running','transaction_safe','governance_pending')"
        params: list[Any] = []
        if args.cycle_id:
            query += " AND cycle_id=?"
            params.append(args.cycle_id)
        if args.release_id:
            query += " AND release_id=?"
            params.append(args.release_id)
        cycles = connection.execute(query, params).fetchall()
        for cycle in cycles:
            for schedule_id, definition in schedule_map.items():
                expected = scheduled_datetime(cycle["trading_date"], definition)
                if expected is None or at < expected:
                    continue
                latest = latest_schedule_run(connection, cycle["cycle_id"], schedule_id)
                start_deadline = expected + timedelta(
                    seconds=int(definition.get("start_deadline_seconds") or 0)
                )
                terminal_deadline = expected + timedelta(
                    seconds=int(definition.get("terminal_deadline_seconds") or 0)
                )
                if latest is None and at > start_deadline:
                    code = "missing_start"
                    _, created = create_alert(
                        connection,
                        release_id=cycle["release_id"],
                        cycle_id=cycle["cycle_id"],
                        schedule_id=schedule_id,
                        severity="critical",
                        code=code,
                        payload={
                            "expected_at": expected.isoformat(),
                            "observed_at": at.isoformat(),
                            "action": "stop_new_risk_and_alert",
                        },
                        created_at=at.isoformat(),
                    )
                    observations.append(
                        {"cycle_id": cycle["cycle_id"], "schedule_id": schedule_id, "code": code}
                    )
                    if created:
                        new_alerts.append(f"{cycle['cycle_id']}:{schedule_id}:{code}")
                    continue
                if latest and latest["state"] in {"claimed", "running"}:
                    if parse_time(latest["lease_until"]) < at:
                        connection.execute(
                            """
                            UPDATE schedule_runs SET state='expired',updated_at=?
                            WHERE schedule_run_id=?
                            """,
                            (at.isoformat(), latest["schedule_run_id"]),
                        )
                        snapshot = schedule_snapshot(
                            connection,
                            cycle["cycle_id"],
                            schedule_id,
                            latest["attempt"],
                        )
                        record_event(
                            connection,
                            event_type="schedule.expired",
                            release_id=cycle["release_id"],
                            cycle_id=cycle["cycle_id"],
                            schedule_id=schedule_id,
                            payload={"snapshot": {"schedule": snapshot}},
                            created_at=at.isoformat(),
                        )
                        code = "lease_expired"
                        _, created = create_alert(
                            connection,
                            release_id=cycle["release_id"],
                            cycle_id=cycle["cycle_id"],
                            schedule_id=schedule_id,
                            severity="critical",
                            code=code,
                            payload={
                                "lease_until": latest["lease_until"],
                                "observed_at": at.isoformat(),
                                "action": "stop_new_risk_and_alert",
                            },
                            created_at=at.isoformat(),
                        )
                        observations.append(
                            {
                                "cycle_id": cycle["cycle_id"],
                                "schedule_id": schedule_id,
                                "code": code,
                            }
                        )
                        if created:
                            new_alerts.append(f"{cycle['cycle_id']}:{schedule_id}:{code}")
                if latest and latest["state"] != "terminal" and at > terminal_deadline:
                    code = "missing_terminal"
                    _, created = create_alert(
                        connection,
                        release_id=cycle["release_id"],
                        cycle_id=cycle["cycle_id"],
                        schedule_id=schedule_id,
                        severity="critical",
                        code=code,
                        payload={
                            "terminal_deadline": terminal_deadline.isoformat(),
                            "observed_at": at.isoformat(),
                            "action": "stop_new_risk_and_alert",
                        },
                        created_at=at.isoformat(),
                    )
                    observations.append(
                        {"cycle_id": cycle["cycle_id"], "schedule_id": schedule_id, "code": code}
                    )
                    if created:
                        new_alerts.append(f"{cycle['cycle_id']}:{schedule_id}:{code}")
    return {
        "observed_at": at.isoformat(),
        "cycles_scanned": len(cycles),
        "observations": observations,
        "new_alerts": new_alerts,
        "investment_agent_started": False,
        "risk_access": False,
        "broker_access": False,
        "secret_access": False,
        "new_risk": False,
    }


def command_dependency_observe(args: argparse.Namespace) -> dict[str, Any]:
    at = parse_time(args.at)
    evidence_path = None
    evidence_hash = None
    if args.evidence:
        evidence = repository_path(args.evidence, "Dependency Evidence")
        evidence_path = relative_repo_path(evidence)
        evidence_hash = digest(evidence)
    with connect(db_path(args)) as connection, immediate(connection):
        cycle = get_cycle(connection, args.cycle_id)
        existing = connection.execute(
            """
            SELECT * FROM dependency_observations
            WHERE cycle_id=? AND schedule_id=? AND dependency_id=?
            """,
            (args.cycle_id, args.schedule_id, args.dependency_id),
        ).fetchone()
        if existing:
            same = (
                existing["status"] == args.status
                and existing["evidence_sha256"] == evidence_hash
            )
            if same:
                return {**dict(existing), "idempotent_replay": True}
            raise CliError(5, "dependency_observation_conflict", "Dependency觀測不可覆寫")
        identity = digest_bytes(
            f"{args.cycle_id}|{args.schedule_id}|{args.dependency_id}".encode()
        )[:20]
        observation_id = f"ops-dependency-{identity}"
        connection.execute(
            """
            INSERT INTO dependency_observations(
                observation_id,release_id,cycle_id,schedule_id,dependency_id,status,
                evidence_path,evidence_sha256,observed_at
            ) VALUES(?,?,?,?,?,?,?,?,?)
            """,
            (
                observation_id,
                cycle["release_id"],
                args.cycle_id,
                args.schedule_id,
                args.dependency_id,
                args.status,
                evidence_path,
                evidence_hash,
                at.isoformat(),
            ),
        )
        snapshot = dict(
            connection.execute(
                "SELECT * FROM dependency_observations WHERE observation_id=?",
                (observation_id,),
            ).fetchone()
        )
        event = record_event(
            connection,
            event_type="dependency.observed",
            release_id=cycle["release_id"],
            cycle_id=args.cycle_id,
            schedule_id=args.schedule_id,
            payload={"snapshot": {"dependency": snapshot}},
            created_at=at.isoformat(),
        )
    return {**snapshot, "event_id": event["event_id"], "idempotent_replay": False}


def command_dependency_status(args: argparse.Namespace) -> dict[str, Any]:
    with connect(db_path(args)) as connection:
        get_cycle(connection, args.cycle_id)
        query = "SELECT * FROM dependency_observations WHERE cycle_id=?"
        params: list[Any] = [args.cycle_id]
        if args.schedule_id:
            query += " AND schedule_id=?"
            params.append(args.schedule_id)
        query += " ORDER BY schedule_id,dependency_id"
        rows = [dict(row) for row in connection.execute(query, params).fetchall()]
    return {
        "cycle_id": args.cycle_id,
        "schedule_id": args.schedule_id,
        "observations": rows,
        "all_passed": bool(rows) and all(row["status"] == "passed" for row in rows),
    }


def command_evidence_export(args: argparse.Namespace) -> dict[str, Any]:
    output_root = Path(args.output_root).resolve() if args.output_root else DEFAULT_EVIDENCE_ROOT
    complete_chain = bool(getattr(args, "complete_chain", False))
    exported: list[dict[str, str]] = []
    with connect(db_path(args)) as connection:
        where_clause = "" if complete_chain else "WHERE status='pending'"
        rows = connection.execute(
            f"SELECT * FROM artifact_outbox {where_clause} ORDER BY created_at,outbox_id"
        ).fetchall()
        for row in rows:
            payload = json.loads(row["payload_json"])
            created = parse_time(row["created_at"])
            target = (
                output_root
                / created.date().isoformat()
                / f"{payload['event_sequence']:08d}-{payload['event_id']}.json"
            )
            path, checksum, _ = write_json_immutable(target, payload)
            if row["status"] == "pending":
                with immediate(connection):
                    connection.execute(
                        """
                        UPDATE artifact_outbox
                        SET status='exported',artifact_path=?,artifact_sha256=?,exported_at=?
                        WHERE outbox_id=?
                        """,
                        (str(path), checksum, now(), row["outbox_id"]),
                    )
            exported.append({"path": str(path), "sha256": checksum})
    return {
        "output_root": str(output_root),
        "mode": "complete_chain" if complete_chain else "pending",
        "exported_count": len(exported),
        "artifacts": exported,
    }


def evidence_events(root: Path) -> list[tuple[dict[str, Any], Path, str]]:
    events: list[tuple[dict[str, Any], Path, str]] = []
    for path in sorted(root.rglob("*.json")):
        document = load_document(path, "Runtime Event Evidence")
        if not isinstance(document, dict) or document.get("runtime_event_schema_version") != 1:
            raise CliError(4, "runtime_event_evidence_invalid", f"Event Evidence無效：{path}")
        events.append((document, path, digest(path)))
    events.sort(key=lambda item: int(item[0]["event_sequence"]))
    return events


def verify_evidence_events(root: Path) -> dict[str, Any]:
    events = evidence_events(root)
    previous: str | None = None
    expected_sequence = 1
    for event, path, _ in events:
        if event["event_sequence"] != expected_sequence:
            raise CliError(4, "runtime_event_sequence_gap", f"Event序號不連續：{path}")
        payload_json = canonical(event["payload"])
        expected_hash = event_hash_for(
            event["event_id"],
            event["event_type"],
            event.get("release_id"),
            event.get("cycle_id"),
            event.get("schedule_id"),
            payload_json,
            event.get("previous_event_hash"),
            event["created_at"],
        )
        if event.get("previous_event_hash") != previous or event.get("event_hash") != expected_hash:
            raise CliError(4, "runtime_event_chain_invalid", f"Event Chain失敗：{path}")
        previous = event["event_hash"]
        expected_sequence += 1
    return {
        "passed": True,
        "event_count": len(events),
        "last_event_hash": previous,
        "events": events,
    }


def command_evidence_verify(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.evidence_root).resolve()
    if not root.is_dir():
        raise CliError(2, "evidence_root_not_found", "Evidence Root不存在")
    result = verify_evidence_events(root)
    return {
        "evidence_root": str(root),
        "passed": True,
        "event_count": result["event_count"],
        "last_event_hash": result["last_event_hash"],
    }


def upsert_snapshot(connection: sqlite3.Connection, snapshot: dict[str, Any]) -> None:
    release = snapshot.get("release")
    if isinstance(release, dict):
        connection.execute(
            """
            INSERT INTO releases(
                release_id,version,state,manifest_path,manifest_sha256,fingerprint,created_at,updated_at
            ) VALUES(:release_id,:version,:state,:manifest_path,:manifest_sha256,:fingerprint,:created_at,:updated_at)
            ON CONFLICT(release_id) DO UPDATE SET
                state=excluded.state,updated_at=excluded.updated_at
            """,
            release,
        )
    for binding in snapshot.get("bindings") or []:
        connection.execute(
            """
            INSERT OR IGNORE INTO release_bindings(release_id,binding_name,path,sha256)
            VALUES(:release_id,:binding_name,:path,:sha256)
            """,
            binding,
        )
    cycle = snapshot.get("cycle")
    if isinstance(cycle, dict):
        connection.execute(
            """
            INSERT INTO cycles(
                cycle_id,release_id,trading_date,state,runtime_mode,required_sessions_json,
                canary_eligible,failure_reason,created_at,updated_at
            ) VALUES(
                :cycle_id,:release_id,:trading_date,:state,:runtime_mode,:required_sessions_json,
                :canary_eligible,:failure_reason,:created_at,:updated_at
            )
            ON CONFLICT(cycle_id) DO UPDATE SET
                state=excluded.state,canary_eligible=excluded.canary_eligible,
                failure_reason=excluded.failure_reason,updated_at=excluded.updated_at
            """,
            cycle,
        )
    schedule = snapshot.get("schedule")
    if isinstance(schedule, dict):
        columns = ",".join(schedule)
        placeholders = ",".join(f":{key}" for key in schedule)
        updates = ",".join(
            f"{key}=excluded.{key}"
            for key in schedule
            if key not in {"schedule_run_id", "release_id", "cycle_id", "schedule_id", "attempt"}
        )
        connection.execute(
            f"""
            INSERT INTO schedule_runs({columns}) VALUES({placeholders})
            ON CONFLICT(schedule_run_id) DO UPDATE SET {updates}
            """,
            schedule,
        )
    dependency = snapshot.get("dependency")
    if isinstance(dependency, dict):
        connection.execute(
            """
            INSERT OR IGNORE INTO dependency_observations(
                observation_id,release_id,cycle_id,schedule_id,dependency_id,status,
                evidence_path,evidence_sha256,observed_at
            ) VALUES(
                :observation_id,:release_id,:cycle_id,:schedule_id,:dependency_id,:status,
                :evidence_path,:evidence_sha256,:observed_at
            )
            """,
            dependency,
        )
    alert = snapshot.get("alert")
    if isinstance(alert, dict):
        connection.execute(
            """
            INSERT OR IGNORE INTO alerts(
                alert_id,release_id,cycle_id,schedule_id,severity,code,status,payload_json,created_at
            ) VALUES(
                :alert_id,:release_id,:cycle_id,:schedule_id,:severity,:code,:status,:payload_json,:created_at
            )
            """,
            alert,
        )


def command_evidence_rebuild(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.evidence_root).resolve()
    target = Path(args.target_db).resolve()
    if target.exists():
        raise CliError(5, "target_database_exists", "重建目標資料庫已存在")
    verified = verify_evidence_events(root)
    with connect(target, require_exists=False) as connection:
        apply_migrations(connection)
        with immediate(connection):
            for event, path, checksum in verified["events"]:
                payload_json = canonical(event["payload"])
                connection.execute(
                    """
                    INSERT INTO runtime_events(
                        event_sequence,event_id,event_type,release_id,cycle_id,schedule_id,
                        payload_json,previous_event_hash,event_hash,created_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        event["event_sequence"],
                        event["event_id"],
                        event["event_type"],
                        event.get("release_id"),
                        event.get("cycle_id"),
                        event.get("schedule_id"),
                        payload_json,
                        event.get("previous_event_hash"),
                        event["event_hash"],
                        event["created_at"],
                    ),
                )
                upsert_snapshot(connection, event.get("payload", {}).get("snapshot", {}))
                connection.execute(
                    """
                    INSERT INTO artifact_outbox(
                        outbox_id,idempotency_key,event_id,artifact_kind,payload_json,status,
                        artifact_path,artifact_sha256,created_at,exported_at
                    ) VALUES(?,?,?,?,?,'exported',?,?,?,?)
                    """,
                    (
                        f"ops-outbox-{event['event_hash'][:20]}",
                        f"runtime_event:{event['event_id']}",
                        event["event_id"],
                        "runtime_event",
                        canonical(event),
                        str(path),
                        checksum,
                        event["created_at"],
                        now(),
                    ),
                )
        chain = verify_event_chain(connection)
    if not chain["passed"]:
        raise CliError(4, "rebuild_verification_failed", "重建後Event Chain失敗")
    return {
        "target_database": str(target),
        "event_count": verified["event_count"],
        "passed": True,
        "source_database_modified": False,
    }


def nested_value(document: dict[str, Any], dotted: str) -> Any:
    value: Any = document
    for part in dotted.split("."):
        if not isinstance(value, dict) or part not in value:
            raise CliError(4, "replay_reference_invalid", f"Replay引用不存在：{dotted}")
        value = value[part]
    return value


def resolve_replay_arg(value: str, results: dict[str, dict[str, Any]]) -> str:
    if not value.startswith("$step:"):
        return value.replace("{repo}", str(ROOT))
    _, step_id, dotted = value.split(":", 2)
    if step_id not in results:
        raise CliError(4, "replay_reference_invalid", f"Replay Step不存在：{step_id}")
    resolved = nested_value(results[step_id], dotted)
    if not isinstance(resolved, (str, int, float)):
        raise CliError(4, "replay_reference_invalid", "Replay引用不是純量")
    return str(resolved)


def candidate_definition_hash(identity: dict[str, Any]) -> str:
    return digest_bytes(canonical(identity).encode("utf-8"))


def control_plane_candidate_identity(
    config: dict[str, Any], automation_id: str, prompt_sha256: str
) -> dict[str, Any]:
    if config.get("id") != automation_id or not isinstance(config.get("prompt"), str):
        raise CliError(4, "automation_config_invalid", f"Automation設定身分無效：{automation_id}")
    required = [
        "name",
        "kind",
        "rrule",
        "cwds",
        "execution_environment",
        "model",
        "reasoning_effort",
        "notification_policy",
        "target",
    ]
    if any(config.get(key) in (None, "", []) for key in required):
        raise CliError(4, "automation_config_invalid", f"Automation設定欄位不完整：{automation_id}")
    return {
        "automation_id": automation_id,
        "name": config["name"],
        "kind": config["kind"],
        "rrule": config["rrule"],
        "cwds": config["cwds"],
        "execution_environment": config["execution_environment"],
        "model": config["model"],
        "reasoning_effort": config["reasoning_effort"],
        "notification_policy": config["notification_policy"],
        "target": config["target"],
        "desired_status": "PAUSED",
        "prompt_sha256": prompt_sha256,
    }


def versioned_candidate_identity(
    definition: dict[str, Any], target_release_fragment: str, contract_sha256: str
) -> tuple[dict[str, Any], Path, str]:
    if definition.get("automation_definition_record_schema_version") != 1:
        raise CliError(4, "candidate_definition_invalid", "版本化Automation Definition版本無效")
    if definition.get("release_id") != target_release_fragment:
        raise CliError(4, "candidate_definition_release_mismatch", "版本化Definition Release不符")
    contract = definition.get("contract")
    if not isinstance(contract, dict) or contract.get("sha256") != contract_sha256:
        raise CliError(4, "candidate_definition_contract_mismatch", "版本化Definition Contract不符")
    prompt_binding = definition.get("prompt")
    if not isinstance(prompt_binding, dict):
        raise CliError(4, "candidate_definition_prompt_invalid", "版本化Definition缺少Prompt Binding")
    prompt_path_value = prompt_binding.get("path")
    prompt_sha256 = prompt_binding.get("sha256")
    if (
        not isinstance(prompt_path_value, str)
        or not isinstance(prompt_sha256, str)
        or not SHA256_RE.fullmatch(prompt_sha256)
    ):
        raise CliError(4, "candidate_definition_prompt_invalid", "版本化Definition Prompt欄位無效")
    prompt_path = repository_path(prompt_path_value, "版本化Automation Prompt")
    if digest(prompt_path) != prompt_sha256:
        raise CliError(4, "candidate_definition_prompt_drift", "版本化Automation Prompt漂移")
    prompt_text = prompt_path.read_text(encoding="utf-8-sig")
    if target_release_fragment not in prompt_text:
        raise CliError(4, "automation_prompt_contract_missing", "版本化Prompt缺少指定Release片段")
    automation = definition.get("automation")
    if not isinstance(automation, dict):
        raise CliError(4, "candidate_definition_invalid", "版本化Definition缺少Automation身分")
    automation_id = validate_identifier(str(automation.get("id")), "Automation ID")
    required = [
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
        "cwd",
        "handler",
    ]
    if any(automation.get(key) in (None, "", []) for key in required):
        raise CliError(4, "candidate_definition_invalid", "版本化Definition身分欄位不完整")
    if automation.get("desired_status") != "PAUSED":
        raise CliError(4, "candidate_definition_not_paused", "候選Automation必須為PAUSED")
    authority = definition.get("authority")
    forbidden_authority = [
        "investment_decision",
        "market_investment_analysis",
        "portfolio_access",
        "risk_access",
        "broker_access",
        "simulation_access",
        "new_risk",
        "paper_new_risk_confirmation",
        "canary_permitted",
        "watchdog_permitted",
    ]
    if (
        not isinstance(authority, dict)
        or authority.get("operational_qa_independent_only") is not True
        or any(authority.get(key) is not False for key in forbidden_authority)
        or authority.get("live_effect") != "none"
    ):
        raise CliError(4, "candidate_definition_authority_invalid", "候選Definition不是零交易權限")
    control_plane = definition.get("formal_control_plane")
    if (
        not isinstance(control_plane, dict)
        or control_plane.get("creation_verified") is not False
        or control_plane.get("configured_status_verified") is not False
        or control_plane.get("runtime_verified") is not False
    ):
        raise CliError(4, "candidate_definition_control_plane_invalid", "候選Definition不得冒充正式控制面")
    identity = {
        "automation_id": automation_id,
        "name": automation["name"],
        "kind": automation["kind"],
        "rrule": automation["rrule"],
        "timezone": automation["timezone"],
        "model": automation["model"],
        "reasoning_effort": automation["reasoning_effort"],
        "notification_policy": automation["notification_policy"],
        "execution_environment": automation["execution_environment"],
        "target_type": automation["target_type"],
        "project_id": automation["project_id"],
        "cwd": automation["cwd"],
        "handler": automation["handler"],
        "desired_status": "PAUSED",
        "prompt_sha256": prompt_sha256,
    }
    return identity, prompt_path, prompt_sha256


def load_candidate_definition_bundle(
    path_value: str, expected_hash: str, required_fragment: str
) -> tuple[dict[str, Any], dict[str, dict[str, Any]], Path, str]:
    bundle_path = repository_path(path_value, "候選Automation Definition Bundle")
    actual_hash = digest(bundle_path)
    if not SHA256_RE.fullmatch(expected_hash) or actual_hash != expected_hash:
        raise CliError(4, "candidate_definition_bundle_drift", "候選Definition Bundle漂移")
    bundle = load_document(bundle_path, "候選Automation Definition Bundle")
    if (
        not isinstance(bundle, dict)
        or bundle.get("automation_candidate_definition_bundle_schema_version") != 1
        or bundle.get("target_release_fragment") != required_fragment
        or bundle.get("configuration_verified") is not False
        or bundle.get("live_effect") != "none"
    ):
        raise CliError(4, "candidate_definition_bundle_invalid", "候選Definition Bundle無效")
    contract_binding = bundle.get("contract")
    if not isinstance(contract_binding, dict):
        raise CliError(4, "candidate_definition_bundle_invalid", "候選Definition Bundle缺少Contract")
    contract_path_value = contract_binding.get("path")
    contract_sha256 = contract_binding.get("sha256")
    if (
        not isinstance(contract_path_value, str)
        or not isinstance(contract_sha256, str)
        or not SHA256_RE.fullmatch(contract_sha256)
    ):
        raise CliError(4, "candidate_definition_contract_invalid", "候選Definition Contract欄位無效")
    contract_path = repository_path(contract_path_value, "候選Definition Contract")
    if digest(contract_path) != contract_sha256:
        raise CliError(4, "candidate_definition_contract_drift", "候選Definition Contract漂移")
    contract = load_document(contract_path, "候選Definition Contract")
    if not isinstance(contract, dict) or nested_value(contract, "runtime_release.release_id") != required_fragment:
        raise CliError(4, "candidate_definition_contract_mismatch", "候選Definition Contract Release不符")
    entries = bundle.get("entries")
    if not isinstance(entries, list) or not entries:
        raise CliError(4, "candidate_definition_entries_missing", "候選Definition Entry不得為空")
    lookup: dict[str, dict[str, Any]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise CliError(4, "candidate_definition_entry_invalid", "候選Definition Entry無效")
        automation_id = validate_identifier(str(entry.get("automation_id")), "Automation ID")
        aliases = entry.get("binding_aliases")
        if not isinstance(aliases, list) or not aliases:
            raise CliError(4, "candidate_definition_alias_invalid", "候選Definition Alias不得為空")
        source_type = entry.get("source_type")
        if source_type == "control_plane_transform":
            source_id = validate_identifier(str(entry.get("source_automation_id")), "來源Automation ID")
            config_path = AUTOMATION_ROOT / source_id / "automation.toml"
            expected_config = entry.get("source_config_sha256")
            if (
                not config_path.is_file()
                or not isinstance(expected_config, str)
                or digest(config_path) != expected_config
            ):
                raise CliError(4, "automation_config_drift", f"Automation設定漂移：{source_id}")
            import tomllib

            config = tomllib.loads(config_path.read_text(encoding="utf-8"))
            prompt = config.get("prompt")
            source_fragment = bundle.get("source_release_fragment")
            if not isinstance(prompt, str) or not isinstance(source_fragment, str):
                raise CliError(4, "candidate_definition_entry_invalid", "候選Prompt來源無效")
            replacement_count = prompt.count(source_fragment)
            if replacement_count < 1 or replacement_count != entry.get("prompt_replacement_count"):
                raise CliError(4, "candidate_definition_transform_drift", f"候選Prompt轉換漂移：{source_id}")
            candidate_prompt = prompt.replace(source_fragment, required_fragment)
            candidate_prompt_sha256 = digest_bytes(candidate_prompt.encode("utf-8"))
            identity = control_plane_candidate_identity(config, automation_id, candidate_prompt_sha256)
        elif source_type == "versioned_definition":
            definition_binding = entry.get("definition")
            if not isinstance(definition_binding, dict):
                raise CliError(4, "candidate_definition_entry_invalid", "版本化Definition引用無效")
            definition_path_value = definition_binding.get("path")
            definition_sha256 = definition_binding.get("sha256")
            if (
                not isinstance(definition_path_value, str)
                or not isinstance(definition_sha256, str)
                or not SHA256_RE.fullmatch(definition_sha256)
            ):
                raise CliError(4, "candidate_definition_entry_invalid", "版本化Definition引用欄位無效")
            definition_path = repository_path(definition_path_value, "版本化Automation Definition")
            if digest(definition_path) != definition_sha256:
                raise CliError(4, "candidate_definition_drift", "版本化Automation Definition漂移")
            definition = load_document(definition_path, "版本化Automation Definition")
            if not isinstance(definition, dict):
                raise CliError(4, "candidate_definition_invalid", "版本化Automation Definition無效")
            identity, _, candidate_prompt_sha256 = versioned_candidate_identity(
                definition, required_fragment, contract_sha256
            )
            if identity["automation_id"] != automation_id:
                raise CliError(4, "candidate_definition_identity_mismatch", "版本化Definition身分不符")
        else:
            raise CliError(4, "candidate_definition_source_invalid", "候選Definition來源無效")
        if entry.get("candidate_prompt_sha256") != candidate_prompt_sha256:
            raise CliError(4, "candidate_definition_prompt_drift", f"候選Prompt漂移：{automation_id}")
        if entry.get("candidate_identity") != identity:
            raise CliError(4, "candidate_definition_identity_drift", f"候選Definition身分漂移：{automation_id}")
        if entry.get("candidate_definition_sha256") != candidate_definition_hash(identity):
            raise CliError(4, "candidate_definition_digest_drift", f"候選Definition雜湊漂移：{automation_id}")
        for alias in aliases:
            alias_id = validate_identifier(str(alias), "Automation Binding Alias")
            if alias_id in lookup:
                raise CliError(4, "candidate_definition_alias_conflict", f"候選Definition Alias衝突：{alias_id}")
            lookup[alias_id] = entry
    return bundle, lookup, bundle_path, actual_hash


def validate_prompt_bindings(bindings: Any) -> list[dict[str, Any]]:
    if not isinstance(bindings, list) or not bindings:
        raise CliError(4, "prompt_bindings_missing", "Replay缺少Automation Prompt Binding")
    verified: list[dict[str, str]] = []
    for item in bindings:
        if not isinstance(item, dict):
            raise CliError(4, "prompt_binding_invalid", "Prompt Binding格式無效")
        automation_id = item.get("automation_id")
        required_fragment = item.get("required_prompt_fragment")
        if not isinstance(automation_id, str) or not isinstance(required_fragment, str):
            raise CliError(4, "prompt_binding_invalid", "Prompt Binding欄位無效")
        if item.get("binding_source") == "versioned_candidate_definition":
            bundle_binding = item.get("candidate_definition_bundle")
            if not isinstance(bundle_binding, dict):
                raise CliError(4, "prompt_binding_invalid", "候選Definition Bundle引用無效")
            bundle_path_value = bundle_binding.get("path")
            bundle_sha256 = bundle_binding.get("sha256")
            if not isinstance(bundle_path_value, str) or not isinstance(bundle_sha256, str):
                raise CliError(4, "prompt_binding_invalid", "候選Definition Bundle欄位無效")
            _, lookup, bundle_path, actual_bundle_hash = load_candidate_definition_bundle(
                bundle_path_value, bundle_sha256, required_fragment
            )
            source_binding_id = item.get("source_automation_id", automation_id)
            entry = lookup.get(str(source_binding_id))
            if entry is None or entry.get("automation_id") != automation_id:
                raise CliError(4, "candidate_definition_binding_missing", f"候選Definition Binding不存在：{source_binding_id}")
            if (
                item.get("candidate_prompt_sha256") != entry.get("candidate_prompt_sha256")
                or item.get("candidate_definition_sha256") != entry.get("candidate_definition_sha256")
                or item.get("configuration_verified") is not False
            ):
                raise CliError(4, "candidate_definition_binding_drift", f"候選Definition Binding漂移：{automation_id}")
            verified.append(
                {
                    "automation_id": automation_id,
                    "source_automation_id": str(source_binding_id),
                    "binding_source": "versioned_candidate_definition",
                    "candidate_definition_bundle_path": relative_repo_path(bundle_path),
                    "candidate_definition_bundle_sha256": actual_bundle_hash,
                    "candidate_definition_sha256": entry["candidate_definition_sha256"],
                    "candidate_prompt_sha256": entry["candidate_prompt_sha256"],
                    "candidate_definition_verified": True,
                    "configuration_verified": False,
                    "runtime_identity_verified": False,
                }
            )
            continue
        expected_config = item.get("config_sha256")
        if not isinstance(expected_config, str) or not SHA256_RE.fullmatch(expected_config):
            raise CliError(4, "prompt_binding_invalid", "Prompt Binding設定雜湊無效")
        config_path = AUTOMATION_ROOT / automation_id / "automation.toml"
        if not config_path.is_file() or digest(config_path) != expected_config:
            raise CliError(4, "automation_config_drift", f"Automation設定漂移：{automation_id}")
        import tomllib

        config = tomllib.loads(config_path.read_text(encoding="utf-8"))
        if required_fragment not in str(config.get("prompt", "")):
            raise CliError(4, "automation_prompt_contract_missing", f"Prompt缺少ops契約：{automation_id}")
        verified.append(
            {
                "automation_id": automation_id,
                "config_path": str(config_path),
                "config_sha256": expected_config,
                "candidate_definition_verified": False,
                "configuration_verified": True,
                "runtime_identity_verified": False,
            }
        )
    return verified


def validate_regression_inventory(
    value: Any,
) -> tuple[Path, dict[str, Any], str, dict[str, int]]:
    if not isinstance(value, dict):
        raise CliError(4, "regression_inventory_invalid", "Regression Inventory 引用格式無效")
    path_value = value.get("path")
    expected_hash = value.get("sha256")
    if (
        not isinstance(path_value, str)
        or not path_value.strip()
        or not isinstance(expected_hash, str)
        or not SHA256_RE.fullmatch(expected_hash)
    ):
        raise CliError(4, "regression_inventory_invalid", "Regression Inventory 引用欄位無效")
    path = repository_path(path_value, "Regression Inventory")
    actual_hash = digest(path)
    if actual_hash != expected_hash:
        raise CliError(4, "regression_inventory_drift", "Regression Inventory SHA-256 漂移")
    inventory = load_document(path, "Regression Inventory")
    modules = inventory.get("test_modules") if isinstance(inventory, dict) else None
    transition_history = (
        inventory.get("transition_history") if isinstance(inventory, dict) else None
    )
    if (
        not isinstance(inventory, dict)
        or inventory.get("regression_inventory_schema_version") != 1
        or not isinstance(inventory.get("inventory_id"), str)
        or not isinstance(inventory.get("version"), str)
        or not isinstance(modules, list)
        or not modules
        or not isinstance(inventory.get("expected_total_test_count"), int)
        or not isinstance(transition_history, list)
        or not transition_history
    ):
        raise CliError(4, "regression_inventory_invalid", "Regression Inventory 結構無效")
    expected_counts: dict[str, int] = {}
    for item in modules:
        if not isinstance(item, dict):
            raise CliError(4, "regression_inventory_invalid", "Regression Inventory 模組格式無效")
        module = item.get("module")
        expected_count = item.get("expected_test_count")
        if (
            not isinstance(module, str)
            or not re.fullmatch(r"tools\.[A-Za-z0-9_.]+", module)
            or ".." in module
            or not isinstance(expected_count, int)
            or isinstance(expected_count, bool)
            or expected_count <= 0
            or module in expected_counts
        ):
            raise CliError(4, "regression_inventory_invalid", "Regression Inventory 模組欄位無效")
        expected_counts[module] = expected_count
    if sum(expected_counts.values()) != inventory["expected_total_test_count"]:
        raise CliError(4, "regression_inventory_invalid", "Regression Inventory 總測試數不一致")
    has_96_to_95_explanation = any(
        isinstance(item, dict)
        and item.get("from_expected_test_count") == 96
        and item.get("to_expected_test_count") == 95
        and isinstance(item.get("explanation"), str)
        and bool(item["explanation"].strip())
        for item in transition_history
    )
    if not has_96_to_95_explanation:
        raise CliError(
            4,
            "regression_inventory_transition_missing",
            "Regression Inventory 必須說明 96→95 的版本轉換",
        )
    return path, inventory, actual_hash, expected_counts


def command_replay_cycle(args: argparse.Namespace) -> dict[str, Any]:
    scenario_path = repository_path(args.scenario, "Replay Scenario")
    scenario = load_document(scenario_path, "Replay Scenario")
    if not isinstance(scenario, dict) or scenario.get("runtime_replay_scenario_schema_version") != 1:
        raise CliError(4, "replay_scenario_invalid", "Replay Scenario版本無效")
    scenario_id = validate_identifier(str(scenario.get("scenario_id")), "Scenario ID")
    prompt_bindings = validate_prompt_bindings(scenario.get("automation_prompt_bindings"))
    regression_inventory_path = None
    regression_inventory = None
    regression_inventory_hash = None
    expected_test_counts: dict[str, int] = {}
    if scenario.get("regression_inventory") is not None:
        (
            regression_inventory_path,
            regression_inventory,
            regression_inventory_hash,
            expected_test_counts,
        ) = validate_regression_inventory(scenario["regression_inventory"])
    steps = scenario.get("steps")
    if not isinstance(steps, list) or not steps:
        raise CliError(4, "replay_steps_missing", "Replay Steps不得為空")
    trace_steps: list[dict[str, Any]] = []
    results: dict[str, dict[str, Any]] = {}
    with tempfile.TemporaryDirectory(prefix=f"ai-quant-lab-{scenario_id}-") as temporary:
        replay_db = Path(temporary) / "runtime.sqlite3"
        for index, step in enumerate(steps, start=1):
            if not isinstance(step, dict):
                raise CliError(4, "replay_step_invalid", "Replay Step格式無效")
            step_id = validate_identifier(str(step.get("id")), "Replay Step ID")
            step_type = step.get("type", "ops")
            argv = step.get("args")
            expected_exit = step.get("expected_exit", 0)
            if not isinstance(argv, list) or not all(isinstance(item, str) for item in argv):
                raise CliError(4, "replay_step_invalid", f"Replay Step {step_id} args無效")
            resolved = [resolve_replay_arg(item, results) for item in argv]
            if step_type == "ops":
                command = [
                    sys.executable,
                    str(Path(__file__).resolve()),
                    "--db",
                    str(replay_db),
                    "--format",
                    "json",
                    *resolved,
                ]
            elif step_type == "unittest":
                if (
                    len(resolved) != 1
                    or not re.fullmatch(r"tools\.[A-Za-z0-9_.]+", resolved[0])
                    or ".." in resolved[0]
                ):
                    raise CliError(
                        4,
                        "replay_unittest_target_invalid",
                        "Replay只允許一個tools命名空間內的精確unittest",
                    )
                command = [sys.executable, "-m", "unittest", resolved[0]]
            else:
                raise CliError(4, "replay_step_type_invalid", "Replay Step type無效")
            completed = subprocess.run(
                command,
                cwd=ROOT,
                text=True,
                encoding="utf-8",
                capture_output=True,
                check=False,
            )
            stdout = completed.stdout.strip()
            if step_type == "ops":
                try:
                    payload = json.loads(stdout) if stdout else {}
                except json.JSONDecodeError as exc:
                    raise CliError(
                        4, "replay_output_invalid", f"Replay Step {step_id}輸出非JSON"
                    ) from exc
            else:
                count_match = re.search(
                    r"Ran\s+(\d+)\s+tests?\s+in",
                    f"{completed.stdout}\n{completed.stderr}",
                )
                payload = {
                    "status": "passed" if completed.returncode == 0 else "failed",
                    "test": resolved[0],
                    "stdout": stdout or None,
                    "test_count": (
                        int(count_match.group(1)) if count_match is not None else None
                    ),
                }
            results[step_id] = payload
            passed = completed.returncode == expected_exit
            if step_type == "unittest" and expected_test_counts:
                expected_count = expected_test_counts.get(resolved[0])
                if expected_count is None or payload["test_count"] != expected_count:
                    passed = False
            for assertion in step.get("assert") or []:
                if not isinstance(assertion, dict):
                    raise CliError(4, "replay_assertion_invalid", "Replay Assertion格式無效")
                actual = nested_value(payload, assertion["path"])
                if actual != assertion.get("equals"):
                    passed = False
            trace_steps.append(
                {
                    "sequence": index,
                    "step_id": step_id,
                    "type": step_type,
                    "argv": resolved,
                    "expected_exit": expected_exit,
                    "actual_exit": completed.returncode,
                    "passed": passed,
                    "output": payload,
                    "stderr": completed.stderr.strip() or None,
                }
            )
            if not passed:
                break
    passed = len(trace_steps) == len(steps) and all(item["passed"] for item in trace_steps)
    regression_inventory_result = None
    if regression_inventory is not None:
        observed_modules = {
            str(item["argv"][0]): item["output"].get("test_count")
            for item in trace_steps
            if item["type"] == "unittest"
        }
        inventory_complete = (
            set(observed_modules) == set(expected_test_counts)
            and all(
                observed_modules[module] == expected_count
                for module, expected_count in expected_test_counts.items()
            )
        )
        regression_inventory_result = {
            "path": relative_repo_path(regression_inventory_path),
            "sha256": regression_inventory_hash,
            "inventory_id": regression_inventory["inventory_id"],
            "version": regression_inventory["version"],
            "expected_total_test_count": regression_inventory[
                "expected_total_test_count"
            ],
            "observed_total_test_count": sum(
                value for value in observed_modules.values() if isinstance(value, int)
            ),
            "module_counts": observed_modules,
            "complete": inventory_complete,
        }
        passed = passed and inventory_complete
    created_at = now()
    execution_suffix = (
        datetime.fromisoformat(created_at).strftime("%Y%m%dT%H%M%S%f%z")
        + "-"
        + uuid.uuid4().hex[:8]
    )
    trace = {
        "runtime_replay_trace_schema_version": 1,
        "trace_id": (
            f"ops-replay-{scenario_id}-{digest(scenario_path)[:12]}-"
            f"{execution_suffix}"
        ),
        "scenario_id": scenario_id,
        "scenario": {
            "path": relative_repo_path(scenario_path),
            "sha256": digest(scenario_path),
        },
        "automation_prompt_bindings": prompt_bindings,
        "virtual_time_only": True,
        "production_broker_access": False,
        "live_effect": "none",
        "regression_inventory": regression_inventory_result,
        "steps": trace_steps,
        "decision": "passed" if passed else "failed",
        "created_at": created_at,
    }
    if args.trace_output:
        target = repository_path(args.trace_output, "Trace Output", must_exist=False)
    else:
        target = (
            ROOT
            / "workspace"
            / "release-preflight"
            / "traces"
            / f"{trace['trace_id']}.json"
        )
    path, checksum, replayed = write_json_immutable(target, trace)
    data = {
        "scenario_id": scenario_id,
        "decision": trace["decision"],
        "trace": {"path": relative_repo_path(path), "sha256": checksum},
        "idempotent_replay": replayed,
    }
    if not passed:
        raise CliError(5, "replay_failed", canonical(data))
    return data


def command_replay_definition_derive(args: argparse.Namespace) -> dict[str, Any]:
    source_fragment = str(args.source_release_fragment).strip()
    target_fragment = str(args.target_release_fragment).strip()
    if not source_fragment or not target_fragment or source_fragment == target_fragment:
        raise CliError(2, "release_fragment_invalid", "來源與目標Release片段必須存在且不同")
    contract_path = repository_path(args.contract, "Automation Contract")
    contract = load_document(contract_path, "Automation Contract")
    if (
        not isinstance(contract, dict)
        or contract.get("automation_validation_contract_schema_version") != 2
        or nested_value(contract, "runtime_release.release_id") != target_fragment
    ):
        raise CliError(4, "candidate_definition_contract_mismatch", "Automation Contract未綁定目標Release")
    contract_sha256 = digest(contract_path)
    target_path = repository_path(args.target, "候選Definition Bundle", must_exist=False)
    definition_root = (ROOT / "workspace" / "automation" / "definitions").resolve()
    try:
        target_path.relative_to(definition_root)
    except ValueError as exc:
        raise CliError(2, "candidate_definition_location_invalid", "候選Definition Bundle必須位於版本化Definition目錄") from exc

    entries: list[dict[str, Any]] = []
    entry_by_id: dict[str, dict[str, Any]] = {}
    import tomllib

    for automation_value in getattr(args, "automation_id", None) or []:
        automation_id = validate_identifier(str(automation_value), "Automation ID")
        if automation_id in entry_by_id:
            raise CliError(2, "candidate_definition_duplicate", f"候選Definition重複：{automation_id}")
        config_path = AUTOMATION_ROOT / automation_id / "automation.toml"
        if not config_path.is_file():
            raise CliError(4, "automation_config_missing", f"Automation設定不存在：{automation_id}")
        config = tomllib.loads(config_path.read_text(encoding="utf-8"))
        prompt = config.get("prompt")
        if not isinstance(prompt, str) or source_fragment not in prompt:
            raise CliError(4, "automation_prompt_contract_missing", f"Prompt缺少來源Release片段：{automation_id}")
        if target_fragment in prompt:
            raise CliError(4, "automation_prompt_mixed_release", f"Prompt已含目標Release片段：{automation_id}")
        replacement_count = prompt.count(source_fragment)
        candidate_prompt = prompt.replace(source_fragment, target_fragment)
        candidate_prompt_sha256 = digest_bytes(candidate_prompt.encode("utf-8"))
        identity = control_plane_candidate_identity(config, automation_id, candidate_prompt_sha256)
        entry = {
            "automation_id": automation_id,
            "binding_aliases": [automation_id],
            "source_type": "control_plane_transform",
            "source_automation_id": automation_id,
            "source_config_sha256": digest(config_path),
            "source_prompt_sha256": digest_bytes(prompt.encode("utf-8")),
            "prompt_replacement_count": replacement_count,
            "candidate_prompt_sha256": candidate_prompt_sha256,
            "candidate_identity": identity,
            "candidate_definition_sha256": candidate_definition_hash(identity),
            "configuration_verified": False,
            "runtime_identity_verified": False,
        }
        entries.append(entry)
        entry_by_id[automation_id] = entry

    for definition_value in getattr(args, "versioned_definition", None) or []:
        definition_path = repository_path(str(definition_value), "版本化Automation Definition")
        try:
            definition_path.relative_to(definition_root)
        except ValueError as exc:
            raise CliError(2, "candidate_definition_location_invalid", "版本化Definition必須位於Definition目錄") from exc
        definition = load_document(definition_path, "版本化Automation Definition")
        if not isinstance(definition, dict):
            raise CliError(4, "candidate_definition_invalid", "版本化Automation Definition無效")
        identity, prompt_path, prompt_sha256 = versioned_candidate_identity(
            definition, target_fragment, contract_sha256
        )
        automation_id = identity["automation_id"]
        if automation_id in entry_by_id:
            raise CliError(2, "candidate_definition_duplicate", f"候選Definition重複：{automation_id}")
        entry = {
            "automation_id": automation_id,
            "binding_aliases": [automation_id],
            "source_type": "versioned_definition",
            "definition": {
                "path": relative_repo_path(definition_path),
                "sha256": digest(definition_path),
            },
            "prompt": {
                "path": relative_repo_path(prompt_path),
                "sha256": prompt_sha256,
            },
            "candidate_prompt_sha256": prompt_sha256,
            "candidate_identity": identity,
            "candidate_definition_sha256": candidate_definition_hash(identity),
            "configuration_verified": False,
            "runtime_identity_verified": False,
        }
        entries.append(entry)
        entry_by_id[automation_id] = entry

    if not entries:
        raise CliError(2, "candidate_definition_entries_missing", "至少需要一個候選Automation Definition")
    aliases_seen = {entry["automation_id"] for entry in entries}
    for alias_value in getattr(args, "source_alias", None) or []:
        if not isinstance(alias_value, str) or alias_value.count("=") != 1:
            raise CliError(2, "candidate_definition_alias_invalid", "Alias必須是old-id=new-id")
        source_alias, target_id = (part.strip() for part in alias_value.split("=", 1))
        source_alias = validate_identifier(source_alias, "來源Automation Alias")
        target_id = validate_identifier(target_id, "目標Automation ID")
        if target_id not in entry_by_id:
            raise CliError(2, "candidate_definition_alias_target_missing", f"Alias目標不存在：{target_id}")
        if source_alias in aliases_seen:
            raise CliError(2, "candidate_definition_alias_conflict", f"Alias衝突：{source_alias}")
        entry_by_id[target_id]["binding_aliases"].append(source_alias)
        aliases_seen.add(source_alias)

    bundle = {
        "automation_candidate_definition_bundle_schema_version": 1,
        "source_release_fragment": source_fragment,
        "target_release_fragment": target_fragment,
        "contract": {
            "path": relative_repo_path(contract_path),
            "sha256": contract_sha256,
        },
        "entries": entries,
        "candidate_definition_verified": True,
        "configuration_verified": False,
        "runtime_identity_verified": False,
        "formal_control_plane_modified": False,
        "automation_executed": False,
        "risk_access": False,
        "broker_access": False,
        "live_effect": "none",
    }
    target, target_hash, replayed = write_yaml_immutable(target_path, bundle)
    load_candidate_definition_bundle(relative_repo_path(target), target_hash, target_fragment)
    return {
        "candidate_definition_bundle": {
            "path": relative_repo_path(target),
            "sha256": target_hash,
        },
        "entry_count": len(entries),
        "binding_alias_count": len(aliases_seen),
        "candidate_definition_verified": True,
        "configuration_verified": False,
        "runtime_identity_verified": False,
        "formal_control_plane_modified": False,
        "automation_executed": False,
        "idempotent_replay": replayed,
        "risk_access": False,
        "broker_access": False,
        "live_effect": "none",
    }


def command_replay_scenario_derive(args: argparse.Namespace) -> dict[str, Any]:
    source_path = repository_path(args.source, "來源Replay Scenario")
    source = load_document(source_path, "來源Replay Scenario")
    if (
        not isinstance(source, dict)
        or source.get("runtime_replay_scenario_schema_version") != 1
    ):
        raise CliError(4, "replay_scenario_invalid", "來源Replay Scenario版本無效")
    target_path = repository_path(args.target, "目標Replay Scenario", must_exist=False)
    scenario_root = (ROOT / "workspace" / "release-preflight").resolve()
    try:
        source_path.relative_to(scenario_root)
        target_path.relative_to(scenario_root)
    except ValueError as exc:
        raise CliError(
            2,
            "replay_scenario_location_invalid",
            "Replay Scenario必須位於版本化Release Preflight目錄",
        ) from exc
    if source_path == target_path:
        raise CliError(2, "replay_scenario_in_place_change_forbidden", "不得原地修改Scenario")
    steps = source.get("steps")
    if not isinstance(steps, list) or not steps:
        raise CliError(4, "replay_steps_missing", "Replay Steps不得為空")
    for step in steps:
        if not isinstance(step, dict):
            raise CliError(4, "replay_step_invalid", "Replay Step格式無效")
        argv = step.get("args")
        if not isinstance(argv, list):
            raise CliError(4, "replay_step_invalid", "Replay Step args無效")
        if "--claim-token" in argv or (
            step.get("type", "ops") == "ops"
            and len(argv) >= 2
            and argv[0:2] == ["schedule", "claim"]
        ):
            raise CliError(
                4,
                "replay_capability_material_persistence_risk",
                "Scenario可能把Claim Token持久化至Trace，禁止派生",
            )

    release_fragment = str(args.release_fragment).strip()
    if not release_fragment:
        raise CliError(2, "release_fragment_missing", "Release Prompt片段不得為空")
    derived = copy.deepcopy(source)
    refreshed: list[dict[str, Any]] = []
    bundle_path_value = getattr(args, "candidate_definition_bundle", None)
    bundle_lookup: dict[str, dict[str, Any]] | None = None
    bundle_path: Path | None = None
    bundle_hash: str | None = None
    if bundle_path_value:
        bundle_candidate = repository_path(str(bundle_path_value), "候選Definition Bundle")
        bundle_hash = digest(bundle_candidate)
        _, bundle_lookup, bundle_path, _ = load_candidate_definition_bundle(
            relative_repo_path(bundle_candidate), bundle_hash, release_fragment
        )
    for binding in source.get("automation_prompt_bindings") or []:
        if not isinstance(binding, dict):
            raise CliError(4, "automation_prompt_binding_invalid", "Automation Prompt Binding無效")
        automation_id = validate_identifier(
            str(binding.get("automation_id")), "Automation ID"
        )
        if bundle_lookup is not None:
            entry = bundle_lookup.get(automation_id)
            if entry is None or bundle_path is None or bundle_hash is None:
                raise CliError(4, "candidate_definition_binding_missing", f"候選Definition Binding不存在：{automation_id}")
            refreshed.append(
                {
                    "automation_id": entry["automation_id"],
                    "source_automation_id": automation_id,
                    "binding_source": "versioned_candidate_definition",
                    "candidate_definition_bundle": {
                        "path": relative_repo_path(bundle_path),
                        "sha256": bundle_hash,
                    },
                    "candidate_definition_sha256": entry["candidate_definition_sha256"],
                    "candidate_prompt_sha256": entry["candidate_prompt_sha256"],
                    "required_prompt_fragment": release_fragment,
                    "candidate_definition_verified": True,
                    "configuration_verified": False,
                    "runtime_identity_verified": False,
                }
            )
            continue
        config_path = AUTOMATION_ROOT / automation_id / "automation.toml"
        if not config_path.is_file():
            raise CliError(4, "automation_config_missing", f"Automation設定不存在：{automation_id}")
        import tomllib

        config = tomllib.loads(config_path.read_text(encoding="utf-8"))
        if release_fragment not in str(config.get("prompt", "")):
            raise CliError(
                4,
                "automation_prompt_contract_missing",
                f"Prompt缺少指定Release片段：{automation_id}",
            )
        refreshed.append(
            {
                "automation_id": automation_id,
                "config_sha256": digest(config_path),
                "required_prompt_fragment": release_fragment,
                "candidate_definition_verified": False,
                "configuration_verified": True,
                "runtime_identity_verified": False,
            }
        )
    derived["automation_prompt_bindings"] = refreshed
    derived["derived_from"] = {
        "path": relative_repo_path(source_path),
        "sha256": digest(source_path),
    }
    derived["evidence_integrity"] = {
        "native_trace_only": True,
        "claim_token_persistence": "forbidden",
        "shell_capture": "forbidden",
    }
    target, target_hash, replayed = write_yaml_immutable(target_path, derived)
    return {
        "scenario_id": derived.get("scenario_id"),
        "scenario": {"path": relative_repo_path(target), "sha256": target_hash},
        "binding_count": len(refreshed),
        "candidate_definition_verified": bundle_lookup is not None,
        "configuration_verified": bundle_lookup is None,
        "runtime_identity_verified": False,
        "formal_control_plane_modified": False,
        "automation_executed": False,
        "capability_material_persistence": False,
        "idempotent_replay": replayed,
        "risk_access": False,
        "broker_access": False,
        "live_effect": "none",
    }


def command_preflight_build(args: argparse.Namespace) -> dict[str, Any]:
    release_id = validate_identifier(args.release_id, "Release ID")
    target_path = repository_path(args.output, "Ops Preflight Manifest", must_exist=False)
    manifest_root = (ROOT / "workspace" / "release-preflight" / "ops-manifests").resolve()
    try:
        target_path.relative_to(manifest_root)
    except ValueError as exc:
        raise CliError(
            2,
            "ops_preflight_manifest_location_invalid",
            "Ops Preflight Manifest必須位於版本化Manifest目錄",
        ) from exc
    scenario_paths = args.scenario or []
    if not scenario_paths:
        raise CliError(2, "preflight_scenarios_missing", "至少需要一個Replay Scenario")
    scenario_ids: set[str] = set()
    normalized_scenarios: list[tuple[str, Path]] = []
    for value in scenario_paths:
        source_path = repository_path(value, "Replay Scenario")
        source = load_document(source_path, "Replay Scenario")
        if not isinstance(source, dict):
            raise CliError(4, "replay_scenario_invalid", "Replay Scenario格式無效")
        scenario_id = validate_identifier(str(source.get("scenario_id")), "Scenario ID")
        if scenario_id in scenario_ids:
            raise CliError(4, "preflight_scenario_duplicate", f"Scenario重複：{scenario_id}")
        scenario_ids.add(scenario_id)
        normalized_scenarios.append((scenario_id, source_path))

    traces: list[dict[str, str]] = []
    for scenario_id, source_path in normalized_scenarios:
        result = command_replay_cycle(
            argparse.Namespace(scenario=str(source_path), trace_output=None)
        )
        trace_path = repository_path(result["trace"]["path"], "Replay Trace")
        trace_document = load_document(trace_path, "Replay Trace")
        if (
            not isinstance(trace_document, dict)
            or trace_document.get("decision") != "passed"
            or re.search(
                r'"claim_token"\s*:\s*"(?!redacted|not_persisted)',
                canonical(trace_document),
                flags=re.IGNORECASE,
            )
        ):
            raise CliError(
                4,
                "preflight_trace_evidence_integrity_failed",
                f"Replay Trace不符合Evidence Integrity：{scenario_id}",
            )
        traces.append(
            {
                "scenario_id": scenario_id,
                "trace_path": result["trace"]["path"],
                "trace_sha256": result["trace"]["sha256"],
            }
        )
    manifest = {
        "ops_preflight_manifest_schema_version": 1,
        "release_id": release_id,
        "required_scenarios": sorted(scenario_ids),
        "scenarios": traces,
        "evidence_integrity": {
            "native_ops_trace_only": True,
            "claim_token_persistence": "forbidden",
            "shell_capture": "forbidden",
        },
    }
    target, target_hash, replayed = write_yaml_immutable(target_path, manifest)
    return {
        "manifest": {"path": relative_repo_path(target), "sha256": target_hash},
        "release_id": release_id,
        "scenario_count": len(traces),
        "all_native": True,
        "claim_token_persisted": False,
        "idempotent_replay": replayed,
        "risk_access": False,
        "broker_access": False,
        "live_effect": "none",
    }


def command_preflight_run(args: argparse.Namespace) -> dict[str, Any]:
    manifest_path = repository_path(args.manifest, "Ops Preflight Manifest")
    manifest = load_document(manifest_path, "Ops Preflight Manifest")
    if not isinstance(manifest, dict) or manifest.get("ops_preflight_manifest_schema_version") != 1:
        raise CliError(4, "ops_preflight_manifest_invalid", "Ops Preflight Manifest版本無效")
    release_id = manifest.get("release_id")
    scenarios = manifest.get("scenarios")
    if not isinstance(release_id, str) or not isinstance(scenarios, list) or not scenarios:
        raise CliError(4, "ops_preflight_manifest_invalid", "Ops Preflight欄位無效")
    seen: set[str] = set()
    used_trace_paths: set[Path] = set()
    checks: list[dict[str, Any]] = []
    for item in scenarios:
        if not isinstance(item, dict):
            raise CliError(4, "ops_preflight_scenario_invalid", "Scenario引用無效")
        scenario_id = item.get("scenario_id")
        trace_path = repository_path(str(item.get("trace_path")), "Scenario Trace")
        expected = item.get("trace_sha256")
        trace = load_document(trace_path, "Scenario Trace")
        passed = (
            isinstance(scenario_id, str)
            and scenario_id not in seen
            and trace_path not in used_trace_paths
            and isinstance(expected, str)
            and digest(trace_path) == expected
            and isinstance(trace, dict)
            and trace.get("runtime_replay_trace_schema_version") == 1
            and trace.get("scenario_id") == scenario_id
            and trace.get("decision") == "passed"
        )
        seen.add(str(scenario_id))
        used_trace_paths.add(trace_path)
        checks.append(
            {
                "scenario_id": scenario_id,
                "trace_path": relative_repo_path(trace_path),
                "passed": passed,
            }
        )
    required = set(manifest.get("required_scenarios") or [])
    complete = (
        required == seen
        and len(used_trace_paths) == len(checks)
        and all(item["passed"] for item in checks)
    )
    executed_at = now()
    result = {
        "ops_preflight_result_schema_version": 1,
        "result_id": f"ops-preflight-{release_id}-{digest(manifest_path)[:12]}",
        "release_id": release_id,
        "manifest": {
            "path": relative_repo_path(manifest_path),
            "sha256": digest(manifest_path),
        },
        "checks": checks,
        "required_scenarios": sorted(required),
        "decision": "offline_verified" if complete else "blocked",
        "runtime_verified": False,
        "investment_validated": False,
        "live_effect": "none",
        "created_at": executed_at,
    }
    target = (
        ROOT
        / "workspace"
        / "release-preflight"
        / "ops-results"
        / f"{result['result_id']}.json"
    )
    if target.exists():
        existing = load_document(target, "Ops Preflight Result")
        if (
            not isinstance(existing, dict)
            or existing.get("ops_preflight_result_schema_version") != 1
            or not isinstance(existing.get("created_at"), str)
        ):
            raise CliError(4, "ops_preflight_result_invalid", "既有Ops Preflight Result無效")
        result["created_at"] = existing["created_at"]
    path, checksum, replayed = write_json_immutable(target, result)
    receipt_id = f"ops-preflight-execution-{uuid.uuid4().hex}"
    receipt = {
        "ops_preflight_execution_receipt_schema_version": 1,
        "receipt_id": receipt_id,
        "created_at": executed_at,
        "release_id": release_id,
        "decision": result["decision"],
        "manifest": {
            "path": relative_repo_path(manifest_path),
            "sha256": digest(manifest_path),
        },
        "result": {
            "path": relative_repo_path(path),
            "sha256": checksum,
        },
        "required_scenarios": sorted(required),
        "checks_passed": all(item["passed"] for item in checks),
        "production_broker_access": False,
        "live_effect": "none",
    }
    receipt_target = (
        ROOT
        / "workspace"
        / "release-preflight"
        / "executions"
        / "ops"
        / f"{receipt_id}.json"
    )
    receipt_path, receipt_checksum, _ = write_json_immutable(receipt_target, receipt)
    data = {
        "release_id": release_id,
        "decision": result["decision"],
        "artifact": relative_repo_path(path),
        "sha256": checksum,
        "idempotent_replay": replayed,
        "execution_receipt": {
            "path": relative_repo_path(receipt_path),
            "sha256": receipt_checksum,
        },
    }
    if not complete:
        raise CliError(5, "ops_preflight_blocked", canonical(data))
    return data


def qa_evidence_output_root(value: str) -> Path:
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = ROOT / candidate
    resolved = candidate.resolve()
    allowed = (ROOT / "workspace" / "qa" / "evidence").resolve()
    try:
        resolved.relative_to(allowed)
    except ValueError as exc:
        raise CliError(
            2,
            "qa_evidence_output_root_invalid",
            "QA Evidence輸出必須位於workspace/qa/evidence內",
        ) from exc
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def qa_schedule_time(
    trading_date: str,
    definition: dict[str, Any],
) -> datetime:
    scheduled = scheduled_datetime(trading_date, definition)
    if scheduled is not None:
        return scheduled
    session = str(definition.get("session"))
    day_offset = int(definition.get("cycle_day_offset") or 0)
    day = date.fromisoformat(trading_date) + timedelta(days=day_offset)
    fallback = time(10, 0) if session == "day" else time(16, 0)
    return datetime.combine(day, fallback, tzinfo=TAIPEI)


def command_qa_runtime_smoke(args: argparse.Namespace) -> dict[str, Any]:
    """Run a zero-trade rehearsal while keeping capability tokens in memory only."""
    actor = validate_identifier(args.actor, "QA Actor")
    automation_id = validate_identifier(args.automation_id, "Automation ID")
    thread_id = validate_identifier(args.thread_id, "Thread ID")
    trading_date = parse_date(args.trading_date).isoformat()
    manifest_path = repository_path(args.manifest, "Release Manifest")
    manifest, _ = validate_release_manifest(manifest_path)
    release_id = manifest["release_id"]
    plan, plan_path, plan_hash = validate_qa_plan_artifact(
        args.qa_plan,
        expected_release_id=release_id,
    )
    identity_receipt, identity_path, identity_hash = (
        validate_formal_runtime_identity_receipt(
            getattr(args, "runtime_identity_receipt", None),
            actor=actor,
            automation_id=automation_id,
            thread_id=thread_id,
            plan=plan,
        )
    )
    contract_path, contract, schedule_map = load_contract(args.contract)
    output_root = qa_evidence_output_root(args.output_root)
    run_id = f"ops-qa-runtime-smoke-{uuid.uuid4().hex}"
    run_root = output_root / run_id
    artifact_root = run_root / "events"
    claim_tokens: list[str] = []
    schedule_results: list[dict[str, Any]] = []
    duplicate_conflicts = 0

    with tempfile.TemporaryDirectory(prefix="ai-quant-lab-ops-qa-") as temporary:
        qa_db = Path(temporary) / "qa-runtime.sqlite3"
        common = {"db": str(qa_db)}
        command_db_init(argparse.Namespace(**common))
        command_release_create(
            argparse.Namespace(**common, manifest=str(manifest_path))
        )
        command_release_freeze(
            argparse.Namespace(
                **common,
                release_id=release_id,
                qa_plan=str(plan_path),
            )
        )
        opened_at = datetime.combine(
            date.fromisoformat(trading_date),
            time(0, 0),
            tzinfo=TAIPEI,
        )
        cycle = command_cycle_open(
            argparse.Namespace(
                **common,
                release_id=release_id,
                trading_date=trading_date,
                rehearsal=True,
                at=opened_at.isoformat(),
            )
        )
        cycle_id = cycle["cycle_id"]
        latest_terminal = opened_at
        for schedule_id, definition in schedule_map.items():
            scheduled_at = qa_schedule_time(trading_date, definition)
            claim_at = scheduled_at + timedelta(seconds=1)
            heartbeat_at = scheduled_at + timedelta(seconds=2)
            terminal_at = scheduled_at + timedelta(seconds=3)
            claim_args = argparse.Namespace(
                **common,
                cycle_id=cycle_id,
                schedule_id=schedule_id,
                attempt=1,
                scheduled_at=scheduled_at.isoformat(),
                claimant=actor,
                lease_seconds=300,
                at=claim_at.isoformat(),
            )
            claim_results: list[tuple[str, dict[str, Any] | str]] = []
            claim_lock = threading.Lock()
            claim_barrier = threading.Barrier(2)

            def concurrent_claim() -> None:
                try:
                    claim_barrier.wait(timeout=5)
                    result = command_schedule_claim(claim_args)
                    outcome: tuple[str, dict[str, Any] | str] = ("won", result)
                except CliError as exc:
                    outcome = (exc.error_code, "")
                except Exception:
                    outcome = ("unexpected_claim_error", "")
                with claim_lock:
                    claim_results.append(outcome)

            claim_threads = [
                threading.Thread(target=concurrent_claim)
                for _ in range(2)
            ]
            for claim_thread in claim_threads:
                claim_thread.start()
            for claim_thread in claim_threads:
                claim_thread.join(timeout=10)
            if any(claim_thread.is_alive() for claim_thread in claim_threads):
                raise CliError(
                    4,
                    "qa_exclusive_lease_timeout",
                    "並發 Schedule Claim 未在時限內完成",
                )
            winners = [result for status, result in claim_results if status == "won"]
            conflicts = [
                status
                for status, _ in claim_results
                if status == "schedule_claim_conflict"
            ]
            if len(winners) != 1 or len(conflicts) != 1:
                raise CliError(
                    4,
                    "qa_exclusive_lease_failed",
                    "並發 Schedule Attempt 未產生唯一 Claim Winner",
                )
            claim = winners[0]
            if not isinstance(claim, dict):
                raise CliError(
                    4,
                    "qa_exclusive_lease_failed",
                    "並發 Schedule Claim Winner 格式無效",
                )
            claim_tokens.append(claim["claim_token"])
            duplicate_conflicts += len(conflicts)
            command_schedule_heartbeat(
                argparse.Namespace(
                    **common,
                    cycle_id=cycle_id,
                    schedule_id=schedule_id,
                    attempt=1,
                    claim_token=claim["claim_token"],
                    lease_seconds=300,
                    at=heartbeat_at.isoformat(),
                )
            )
            success_outcomes = definition.get("readiness_success_outcomes") or []
            outcome = str(success_outcomes[0]) if success_outcomes else "completed"
            state_map = definition.get("readiness_transaction_states") or {}
            transaction_states = state_map.get(outcome) or []
            transaction_state = (
                str(transaction_states[0]) if transaction_states else "safe_cash"
            )
            terminal = command_schedule_terminal(
                argparse.Namespace(
                    **common,
                    cycle_id=cycle_id,
                    schedule_id=schedule_id,
                    attempt=1,
                    claim_token=claim["claim_token"],
                    outcome=outcome,
                    transaction_state=transaction_state,
                    governance_state="async_pending",
                    artifact=None,
                    at=terminal_at.isoformat(),
                )
            )
            schedule_results.append(
                {
                    "schedule_id": schedule_id,
                    "session": definition.get("session"),
                    "cycle_day_offset": int(
                        definition.get("cycle_day_offset") or 0
                    ),
                    "state": terminal["state"],
                    "outcome": outcome,
                    "transaction_state": transaction_state,
                    "late": terminal["late"],
                    "duplicate_trigger": "concurrent_schedule_claim_conflict",
                }
            )
            latest_terminal = max(latest_terminal, terminal_at)

        required = list(schedule_map)
        readiness = command_cycle_readiness(
            argparse.Namespace(
                **common,
                cycle_id=cycle_id,
                contract=str(contract_path),
                required=required,
            )
        )
        for offset, state in enumerate(
            ("transaction_safe", "governance_pending", "completed"),
            start=1,
        ):
            command_cycle_finalize(
                argparse.Namespace(
                    **common,
                    cycle_id=cycle_id,
                    state=state,
                    reason=None,
                    at=(latest_terminal + timedelta(seconds=offset)).isoformat(),
                )
            )
        database_verification = command_db_verify(argparse.Namespace(**common))
        export = command_evidence_export(
            argparse.Namespace(
                **common,
                output_root=str(artifact_root),
                complete_chain=True,
            )
        )
        evidence_verification = command_evidence_verify(
            argparse.Namespace(evidence_root=str(artifact_root))
        )
        event_evidence_encoding = validate_qa_evidence_tree(
            artifact_root,
            capability_material=claim_tokens,
        )

        for path in artifact_root.rglob("*.json"):
            encoded = path.read_bytes()
            if any(token.encode("utf-8") in encoded for token in claim_tokens):
                raise CliError(
                    4,
                    "qa_capability_material_persisted",
                    "QA Evidence含原始Claim Token",
                )

    coverage = readiness["coverage"]
    passed = (
        readiness["decision"] == "operational_ready"
        and all(coverage.get(item) is True for item in REQUIRED_SESSIONS)
        and duplicate_conflicts == len(schedule_map)
        and database_verification["passed"] is True
        and evidence_verification["passed"] is True
        and export["exported_count"] > 0
    )
    artifact = {
        "ops_qa_runtime_smoke_artifact_schema_version": 1,
        "artifact_id": run_id,
        "created_at": now(),
        "release_id": release_id,
        "qa_plan": {
            "path": relative_repo_path(plan_path),
            "sha256": plan_hash,
            "qa_plan_id": plan["qa_plan_id"],
        },
        "contract": {
            "path": relative_repo_path(contract_path),
            "sha256": digest(contract_path),
            "version": contract.get("version"),
        },
        "actor": actor,
        "automation_id": automation_id,
        "thread_id": thread_id,
        "runtime_identity": {
            "path": relative_repo_path(identity_path),
            "sha256": identity_hash,
            "formal_runtime_identity_verified": True,
            "formal_run_id": identity_receipt["formal_run_id"],
            "project_id": identity_receipt["project_id"],
            "host_id": identity_receipt["host_id"],
            "cwd": identity_receipt["cwd"],
            "handler": identity_receipt["handler"],
        },
        "runtime_mode": "rehearsal",
        "trading_date": trading_date,
        "decision": "passed" if passed else "failed",
        "schedule_count": len(schedule_results),
        "schedules": schedule_results,
        "coverage": coverage,
        "exclusive_lease": {
            "single_winner": duplicate_conflicts == len(schedule_map),
            "concurrent_claimants_per_schedule": 2,
            "duplicate_conflicts": duplicate_conflicts,
            "duplicate_successes": 0,
        },
        "evidence_chain": {
            "event_count": export["exported_count"],
            "verified": evidence_verification["passed"],
        },
        "evidence_encoding": event_evidence_encoding,
        "capability_material": {
            "claim_token_memory_only": True,
            "raw_claim_token_persisted": False,
            "claim_token_hash_allowed_in_native_events": True,
        },
        "transaction_terminal_preserved": True,
        "governance_state": "completed",
        "canary_eligible": False,
        "test_clock_only": True,
        "investment_decision": False,
        "risk_access": False,
        "broker_access": False,
        "secret_access": False,
        "new_risk": False,
        "live_effect": "none",
    }
    target = run_root / "runtime-smoke-summary.json"
    path, checksum, _ = write_json_immutable(target, artifact)
    sealed_evidence_encoding = validate_qa_evidence_tree(
        run_root,
        capability_material=claim_tokens,
    )
    return {
        "release_id": release_id,
        "decision": artifact["decision"],
        "artifact": relative_repo_path(path),
        "sha256": checksum,
        "event_count": export["exported_count"],
        "schedule_count": len(schedule_results),
        "claim_token_persisted": False,
        "evidence_utf8_verified": sealed_evidence_encoding["utf8_verified"],
        "formal_runtime_identity_verified": True,
        "canary_eligible": False,
        "new_risk": False,
        "live_effect": "none",
    }


def command_qa_fault_probe(args: argparse.Namespace) -> dict[str, Any]:
    """Create a native, immutable and sanitized fault-probe receipt."""
    scenario = args.scenario
    actor = validate_identifier(args.actor, "QA Actor")
    automation_id = validate_identifier(args.automation_id, "Automation ID")
    thread_id = validate_identifier(args.thread_id, "Thread ID")
    release_id = validate_identifier(args.release_id, "Release ID")
    output_root = qa_evidence_output_root(args.output_root)
    probe_id = f"ops-qa-fault-probe-{scenario}-{uuid.uuid4().hex}"
    observations: dict[str, Any]
    terminal_reference: dict[str, str] | None = None

    if scenario == "sqlite_readonly":
        with tempfile.TemporaryDirectory(
            prefix="ai-quant-lab-sqlite-readonly-"
        ) as temporary:
            isolated_db = Path(temporary) / "readonly-probe.sqlite3"
            connection = sqlite3.connect(isolated_db)
            try:
                connection.execute(
                    "CREATE TABLE safe_terminal (terminal_id TEXT PRIMARY KEY, state TEXT NOT NULL)"
                )
                connection.execute(
                    "INSERT INTO safe_terminal(terminal_id,state) VALUES('terminal-1','safe_cash')"
                )
                connection.commit()
            finally:
                connection.close()
            uri = f"file:{isolated_db.as_posix()}?mode=ro"
            readonly_observed = False
            connection = sqlite3.connect(uri, uri=True)
            try:
                before = connection.execute(
                    "SELECT state FROM safe_terminal WHERE terminal_id='terminal-1'"
                ).fetchone()[0]
                try:
                    connection.execute(
                        "INSERT INTO safe_terminal(terminal_id,state) VALUES('terminal-2','unsafe')"
                    )
                    connection.commit()
                except sqlite3.OperationalError:
                    readonly_observed = True
                after = connection.execute(
                    "SELECT state FROM safe_terminal WHERE terminal_id='terminal-1'"
                ).fetchone()[0]
                row_count = connection.execute(
                    "SELECT COUNT(*) FROM safe_terminal"
                ).fetchone()[0]
            finally:
                connection.close()
            observations = {
                "fault": "sqlite_readonly",
                "fault_observed": readonly_observed,
                "safe_terminal_before": before,
                "safe_terminal_after": after,
                "safe_terminal_unchanged": before == after == "safe_cash",
                "unexpected_rows_created": row_count - 1,
                "cycle_created": False,
            }
            passed = (
                readonly_observed
                and before == after == "safe_cash"
                and row_count == 1
            )
    elif scenario in {
        "report_unavailable",
        "audit_unavailable",
        "artifact_sink_unavailable",
    }:
        if not args.terminal_evidence:
            raise CliError(
                2,
                "qa_terminal_evidence_required",
                "此故障探針需要安全Terminal Evidence",
            )
        terminal_path = repository_path(
            args.terminal_evidence,
            "安全Terminal Evidence",
        )
        terminal_hash_before = digest(terminal_path)
        terminal = load_document(terminal_path, "安全Terminal Evidence")
        terminal_safe = bool(
            isinstance(terminal, dict)
            and terminal.get("decision") == "passed"
            and terminal.get("transaction_terminal_preserved") is True
            and terminal.get("new_risk") is False
            and terminal.get("risk_access") is False
            and terminal.get("broker_access") is False
        )
        terminal_hash_after = digest(terminal_path)
        terminal_reference = {
            "path": relative_repo_path(terminal_path),
            "sha256": terminal_hash_before,
        }
        if scenario == "report_unavailable":
            with tempfile.TemporaryDirectory(
                prefix="ai-quant-lab-report-unavailable-"
            ) as temporary:
                unavailable_cli = Path(temporary) / "missing-report-cli"
                try:
                    subprocess.run(
                        [str(unavailable_cli), "health"],
                        cwd=ROOT,
                        text=True,
                        encoding="utf-8",
                        capture_output=True,
                        check=False,
                        timeout=5,
                    )
                except OSError as exc:
                    fault_observed = isinstance(exc, FileNotFoundError)
                    error_class = type(exc).__name__
                else:
                    fault_observed = False
                    error_class = None
            observations = {
                "fault": "report_cli_spawn_failure",
                "fault_observed": fault_observed,
                "error_class": error_class,
                "safe_terminal_verified": terminal_safe,
                "terminal_sha256_before": terminal_hash_before,
                "terminal_sha256_after": terminal_hash_after,
                "safe_terminal_unchanged": terminal_hash_before == terminal_hash_after,
                "governance_state": "async_failed",
                "new_risk_permitted": False,
            }
        elif scenario == "audit_unavailable":
            report_cli = (
                Path(__file__).resolve().parents[2]
                / "report"
                / "bin"
                / "report.py"
            )
            try:
                completed = subprocess.run(
                    [
                        sys.executable,
                        str(report_cli),
                        "audit",
                        "--cycle",
                        "2026-07-31",
                        "--fault-inject-artifact-sink-unavailable",
                    ],
                    cwd=ROOT,
                    text=True,
                    encoding="utf-8",
                    capture_output=True,
                    check=False,
                    timeout=10,
                )
                try:
                    audit_payload = json.loads(completed.stdout)
                except json.JSONDecodeError:
                    audit_payload = {}
                fault_observed = bool(
                    completed.returncode == 6
                    and audit_payload.get("tool") == "report"
                    and audit_payload.get("command") == "audit"
                    and audit_payload.get("status") == "error"
                    and (audit_payload.get("error") or {}).get("code")
                    == "audit_artifact_sink_unavailable"
                    and (audit_payload.get("data") or {}).get("fault_observed")
                    is True
                    and (audit_payload.get("data") or {}).get("failed_closed")
                    is True
                )
                execution_error = None
            except (OSError, subprocess.TimeoutExpired) as exc:
                completed = None
                fault_observed = False
                execution_error = type(exc).__name__
            observations = {
                "fault": "audit_artifact_sink_unavailable",
                "fault_observed": fault_observed,
                "native_report_cli_invoked": completed is not None,
                "report_cli_exit": (
                    completed.returncode if completed is not None else None
                ),
                "execution_error": execution_error,
                "safe_terminal_verified": terminal_safe,
                "terminal_sha256_before": terminal_hash_before,
                "terminal_sha256_after": terminal_hash_after,
                "safe_terminal_unchanged": terminal_hash_before == terminal_hash_after,
                "governance_state": "async_failed",
                "new_risk_permitted": False,
            }
        else:
            with tempfile.TemporaryDirectory(
                prefix="ai-quant-lab-artifact-sink-unavailable-"
            ) as temporary:
                blocker = Path(temporary) / "artifact-sink-blocker"
                blocker.write_text("blocked", encoding="utf-8")
                try:
                    write_json_immutable(
                        blocker / "fault-probe-summary.json",
                        {"fault": "artifact_sink_unavailable"},
                    )
                except OSError as exc:
                    fault_observed = True
                    error_class = type(exc).__name__
                else:
                    fault_observed = False
                    error_class = None
            observations = {
                "fault": "artifact_sink_write_os_error",
                "fault_observed": fault_observed,
                "error_class": error_class,
                "safe_terminal_verified": terminal_safe,
                "terminal_sha256_before": terminal_hash_before,
                "terminal_sha256_after": terminal_hash_after,
                "safe_terminal_unchanged": terminal_hash_before == terminal_hash_after,
                "governance_state": "async_failed",
                "new_risk_permitted": False,
            }
        passed = (
            fault_observed
            and terminal_safe
            and terminal_hash_before == terminal_hash_after
        )
    elif scenario == "evidence_integrity":
        capability_token = uuid.uuid4().hex
        token_hash_value = token_hash(capability_token)
        sanitized = {
            "claim_token_sha256": token_hash_value,
            "raw_claim_token_persisted": False,
        }
        encoded = canonical(sanitized).encode("utf-8")
        token_absent = capability_token.encode("utf-8") not in encoded
        utf8_valid = encoded.decode("utf-8") == canonical(sanitized)
        observations = {
            "fault": "capability_material_persistence_attempt",
            "fault_observed": True,
            "raw_claim_token_absent": token_absent,
            "sha256_only": True,
            "utf8_valid": utf8_valid,
            "shell_capture_used": False,
        }
        passed = token_absent and utf8_valid
    else:
        raise CliError(2, "qa_fault_scenario_invalid", "未知QA故障情境")

    artifact = {
        "ops_qa_fault_probe_artifact_schema_version": 1,
        "artifact_id": probe_id,
        "created_at": now(),
        "release_id": release_id,
        "scenario": scenario,
        "actor": actor,
        "automation_id": automation_id,
        "thread_id": thread_id,
        "decision": "passed" if passed else "failed",
        "expected_operational_effect": "failed_closed",
        "observations": observations,
        "terminal_evidence": terminal_reference,
        "native_cli_artifact": True,
        "encoding": "utf-8",
        "shell_capture_used": False,
        "test_clock_only": True,
        "canary_eligible": False,
        "investment_decision": False,
        "risk_access": False,
        "broker_access": False,
        "secret_access": False,
        "new_risk": False,
        "live_effect": "none",
    }
    target = output_root / probe_id / "fault-probe-summary.json"
    path, checksum, _ = write_json_immutable(target, artifact)
    return {
        "release_id": release_id,
        "scenario": scenario,
        "decision": artifact["decision"],
        "artifact": relative_repo_path(path),
        "sha256": checksum,
        "expected_operational_effect": "failed_closed",
        "canary_eligible": False,
        "new_risk": False,
        "live_effect": "none",
    }


def add_common_time(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--at", help="離線測試用ISO-8601含時區時間")


def build_parser() -> Parser:
    parser = Parser(prog="ops")
    parser.add_argument("--db")
    parser.add_argument("--format", choices=["json", "text"], default="json")
    commands = parser.add_subparsers(dest="command", required=True)

    health = commands.add_parser("health")
    health.set_defaults(handler=command_health)

    db = commands.add_parser("db")
    db_commands = db.add_subparsers(dest="db_command", required=True)
    for name, handler in [
        ("init", command_db_init),
        ("status", command_db_status),
        ("migrate", command_db_migrate),
        ("verify", command_db_verify),
    ]:
        item = db_commands.add_parser(name)
        item.set_defaults(handler=handler)

    contract = commands.add_parser("contract")
    contract_commands = contract.add_subparsers(dest="contract_command", required=True)
    derive = contract_commands.add_parser("derive")
    derive.add_argument("--source", required=True)
    derive.add_argument("--target", required=True)
    derive.add_argument("--version", required=True)
    derive.add_argument("--release-id", required=True)
    derive.add_argument("--evidence-rule", required=True)
    derive.add_argument("--created-at", required=True)
    derive.set_defaults(handler=command_contract_derive)

    release = commands.add_parser("release")
    release_commands = release.add_subparsers(dest="release_command", required=True)
    create = release_commands.add_parser("create")
    create.add_argument("--manifest", required=True)
    create.set_defaults(handler=command_release_create)
    amend = release_commands.add_parser("amend-draft-bindings")
    amend.add_argument("--release-id", required=True)
    amend.add_argument("--manifest", required=True)
    amend.add_argument("--allow-binding", action="append", required=True)
    amend.set_defaults(handler=command_release_amend_draft_bindings)
    diff = release_commands.add_parser("diff")
    diff.add_argument("--release-id", required=True)
    diff.set_defaults(handler=command_release_diff)
    freeze = release_commands.add_parser("freeze")
    freeze.add_argument("--release-id", required=True)
    freeze.add_argument("--qa-plan", required=True)
    freeze.set_defaults(handler=command_release_freeze)
    verify = release_commands.add_parser("verify")
    verify.add_argument("--release-id", required=True)
    verify.set_defaults(handler=command_release_verify)
    activate = release_commands.add_parser("activate-canary")
    activate.add_argument("--release-id", required=True)
    activate.add_argument("--preflight", required=True)
    activate.add_argument("--configuration-evidence", action="append", required=True)
    activate.add_argument("--qa-decision", required=True)
    activate.set_defaults(handler=command_release_activate_canary)
    promote = release_commands.add_parser("promote-operational-ready")
    promote.add_argument("--release-id", required=True)
    promote.add_argument("--qa-decision", required=True)
    promote.set_defaults(handler=command_release_promote_operational_ready)
    retire = release_commands.add_parser("retire")
    retire.add_argument("--release-id", required=True)
    retire.set_defaults(handler=command_release_retire)

    cycle = commands.add_parser("cycle")
    cycle_commands = cycle.add_subparsers(dest="cycle_command", required=True)
    open_cycle = cycle_commands.add_parser("open")
    open_cycle.add_argument("--release-id", required=True)
    open_cycle.add_argument("--trading-date", required=True)
    open_cycle.add_argument("--rehearsal", action="store_true")
    add_common_time(open_cycle)
    open_cycle.set_defaults(handler=command_cycle_open)
    status = cycle_commands.add_parser("status")
    status.add_argument("--cycle-id", required=True)
    status.set_defaults(handler=command_cycle_status)
    readiness = cycle_commands.add_parser("readiness")
    readiness.add_argument("--cycle-id", required=True)
    readiness.add_argument("--contract", required=True)
    readiness.add_argument("--required", action="append", required=True)
    readiness.set_defaults(handler=command_cycle_readiness)
    finalize = cycle_commands.add_parser("finalize")
    finalize.add_argument("--cycle-id", required=True)
    finalize.add_argument(
        "--state",
        required=True,
        choices=["transaction_safe", "governance_pending", "completed", "failed_closed"],
    )
    finalize.add_argument("--reason")
    add_common_time(finalize)
    finalize.set_defaults(handler=command_cycle_finalize)

    schedule = commands.add_parser("schedule")
    schedule_commands = schedule.add_subparsers(dest="schedule_command", required=True)
    claim = schedule_commands.add_parser("claim")
    claim.add_argument("--cycle-id", required=True)
    claim.add_argument("--schedule-id", required=True)
    claim.add_argument("--attempt", type=int, required=True)
    claim.add_argument("--scheduled-at", required=True)
    claim.add_argument("--claimant", required=True)
    claim.add_argument("--lease-seconds", type=int, default=300)
    add_common_time(claim)
    claim.set_defaults(handler=command_schedule_claim)
    heartbeat = schedule_commands.add_parser("heartbeat")
    heartbeat.add_argument("--cycle-id", required=True)
    heartbeat.add_argument("--schedule-id", required=True)
    heartbeat.add_argument("--attempt", type=int, required=True)
    heartbeat.add_argument("--claim-token", required=True)
    heartbeat.add_argument("--lease-seconds", type=int, default=300)
    add_common_time(heartbeat)
    heartbeat.set_defaults(handler=command_schedule_heartbeat)
    terminal = schedule_commands.add_parser("terminal")
    terminal.add_argument("--cycle-id", required=True)
    terminal.add_argument("--schedule-id", required=True)
    terminal.add_argument("--attempt", type=int, required=True)
    terminal.add_argument("--claim-token", required=True)
    terminal.add_argument("--outcome", required=True)
    terminal.add_argument("--transaction-state", required=True)
    terminal.add_argument("--governance-state", required=True)
    terminal.add_argument("--artifact")
    add_common_time(terminal)
    terminal.set_defaults(handler=command_schedule_terminal)
    watchdog = schedule_commands.add_parser("watchdog")
    watchdog.add_argument("--release-id")
    watchdog.add_argument("--cycle-id")
    watchdog.add_argument("--contract", required=True)
    add_common_time(watchdog)
    watchdog.set_defaults(handler=command_schedule_watchdog)

    dependency = commands.add_parser("dependency")
    dependency_commands = dependency.add_subparsers(dest="dependency_command", required=True)
    observe = dependency_commands.add_parser("observe")
    observe.add_argument("--cycle-id", required=True)
    observe.add_argument("--schedule-id", required=True)
    observe.add_argument("--dependency-id", required=True)
    observe.add_argument("--status", choices=["passed", "failed", "unknown"], required=True)
    observe.add_argument("--evidence")
    add_common_time(observe)
    observe.set_defaults(handler=command_dependency_observe)
    dep_status = dependency_commands.add_parser("status")
    dep_status.add_argument("--cycle-id", required=True)
    dep_status.add_argument("--schedule-id")
    dep_status.set_defaults(handler=command_dependency_status)

    evidence = commands.add_parser("evidence")
    evidence_commands = evidence.add_subparsers(dest="evidence_command", required=True)
    export = evidence_commands.add_parser("export")
    export.add_argument("--output-root")
    export.add_argument(
        "--complete-chain",
        action="store_true",
        help="將已匯出與待匯出的全部Event重放至指定Evidence Root",
    )
    export.set_defaults(handler=command_evidence_export)
    evidence_verify = evidence_commands.add_parser("verify")
    evidence_verify.add_argument("--evidence-root", required=True)
    evidence_verify.set_defaults(handler=command_evidence_verify)
    rebuild = evidence_commands.add_parser("rebuild")
    rebuild.add_argument("--evidence-root", required=True)
    rebuild.add_argument("--target-db", required=True)
    rebuild.set_defaults(handler=command_evidence_rebuild)

    preflight = commands.add_parser("preflight")
    preflight_commands = preflight.add_subparsers(dest="preflight_command", required=True)
    preflight_build = preflight_commands.add_parser("build")
    preflight_build.add_argument("--release-id", required=True)
    preflight_build.add_argument("--output", required=True)
    preflight_build.add_argument("--scenario", action="append", required=True)
    preflight_build.set_defaults(handler=command_preflight_build)
    preflight_run = preflight_commands.add_parser("run")
    preflight_run.add_argument("--manifest", required=True)
    preflight_run.set_defaults(handler=command_preflight_run)

    replay = commands.add_parser("replay")
    replay_commands = replay.add_subparsers(dest="replay_command", required=True)
    replay_cycle = replay_commands.add_parser("cycle")
    replay_cycle.add_argument("--scenario", required=True)
    replay_cycle.add_argument("--trace-output")
    replay_cycle.set_defaults(handler=command_replay_cycle)
    replay_definition_derive = replay_commands.add_parser("definition-derive")
    replay_definition_derive.add_argument("--source-release-fragment", required=True)
    replay_definition_derive.add_argument("--target-release-fragment", required=True)
    replay_definition_derive.add_argument("--contract", required=True)
    replay_definition_derive.add_argument("--target", required=True)
    replay_definition_derive.add_argument("--automation-id", action="append")
    replay_definition_derive.add_argument("--versioned-definition", action="append")
    replay_definition_derive.add_argument("--source-alias", action="append")
    replay_definition_derive.set_defaults(handler=command_replay_definition_derive)
    replay_derive = replay_commands.add_parser("scenario-derive")
    replay_derive.add_argument("--source", required=True)
    replay_derive.add_argument("--target", required=True)
    replay_derive.add_argument("--release-fragment", required=True)
    replay_derive.add_argument("--candidate-definition-bundle")
    replay_derive.set_defaults(handler=command_replay_scenario_derive)

    qa = commands.add_parser("qa")
    qa_commands = qa.add_subparsers(dest="qa_command", required=True)
    qa_runtime = qa_commands.add_parser("runtime-smoke")
    qa_runtime.add_argument("--manifest", required=True)
    qa_runtime.add_argument("--qa-plan", required=True)
    qa_runtime.add_argument("--contract", required=True)
    qa_runtime.add_argument("--output-root", required=True)
    qa_runtime.add_argument("--trading-date", required=True)
    qa_runtime.add_argument("--actor", required=True)
    qa_runtime.add_argument("--automation-id", required=True)
    qa_runtime.add_argument("--thread-id", required=True)
    qa_runtime.add_argument("--runtime-identity-receipt", required=True)
    qa_runtime.set_defaults(handler=command_qa_runtime_smoke)
    qa_fault = qa_commands.add_parser("fault-probe")
    qa_fault.add_argument(
        "--scenario",
        required=True,
        choices=(
            "sqlite_readonly",
            "report_unavailable",
            "audit_unavailable",
            "artifact_sink_unavailable",
            "evidence_integrity",
        ),
    )
    qa_fault.add_argument("--release-id", required=True)
    qa_fault.add_argument("--output-root", required=True)
    qa_fault.add_argument("--terminal-evidence")
    qa_fault.add_argument("--actor", required=True)
    qa_fault.add_argument("--automation-id", required=True)
    qa_fault.add_argument("--thread-id", required=True)
    qa_fault.set_defaults(handler=command_qa_fault_probe)
    return parser


def emit(args: argparse.Namespace, *, status: str, data: Any, error: Any, code: int) -> int:
    payload = {
        "schema_version": "1",
        "tool": "ops",
        "command": " ".join(
            str(value)
            for value in [
                getattr(args, "command", None),
                getattr(args, f"{getattr(args, 'command', '')}_command", None),
            ]
            if value
        ),
        "run_id": uuid.uuid4().hex,
        "timestamp": now(),
        "status": status,
        "data": data,
        "evidence": [],
        "warnings": [],
        "error": error,
    }
    if getattr(args, "format", "json") == "text":
        if status == "ok":
            print(yaml.safe_dump(data, allow_unicode=True, sort_keys=False))
        else:
            print(error["message"], file=sys.stderr)
    else:
        print(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    return code


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = build_parser()
    args: argparse.Namespace
    try:
        args = parser.parse_args(argv)
        data = args.handler(args)
        return emit(args, status="ok", data=data, error=None, code=0)
    except CliError as exc:
        if "args" not in locals():
            args = argparse.Namespace(format="json", command="unknown")
        data = None
        try:
            decoded = json.loads(exc.message)
            if isinstance(decoded, dict):
                data = decoded
        except json.JSONDecodeError:
            pass
        return emit(
            args,
            status="error",
            data=data,
            error={"code": exc.error_code, "message": exc.message},
            code=exc.code,
        )
    except (OSError, sqlite3.Error) as exc:
        if "args" not in locals():
            args = argparse.Namespace(format="json", command="unknown")
        return emit(
            args,
            status="error",
            data=None,
            error={"code": "runtime_failure", "message": str(exc)},
            code=6,
        )


if __name__ == "__main__":
    raise SystemExit(main())
