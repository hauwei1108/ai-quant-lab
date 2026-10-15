#!/usr/bin/env python3
"""AI Quant Lab SQLite營運控制面。"""

from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import json
import math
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
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.common.evidence import (
    ArtifactError as CommonArtifactError,
    digest_bytes as common_digest_bytes,
    digest_path as common_digest_path,
    publish_immutable_bytes as common_publish_immutable_bytes,
    read_snapshot as common_read_snapshot,
)
from tools.common.automation_control_plane import (
    AutomationControlPlaneError as CommonControlPlaneError,
    load_document_snapshot as common_control_plane_document_snapshot,
    normalized_runtime_definition_hash as common_normalized_runtime_definition_hash,
)
from tools.common.candidate_graph import (
    ArtifactReference as CommonCandidateArtifactReference,
    CandidateGraphError as CommonCandidateGraphError,
    load_candidate_graph as common_load_candidate_graph,
)
from tools.common.document import (
    DocumentError as CommonDocumentError,
    parse_document_bytes,
)
from tools.common.cli_contract import make_envelope as common_make_envelope
from tools.common.provenance import (
    ReferenceError as CommonReferenceError,
    TOOL_BINDING_PATHS,
    digest_matches as common_digest_matches,
    parse_artifact_reference,
)
from tools.ops.lib.paper_trial_queue import PaperTrialQueueError, next_trial, prepare_trial_context, prepare_trial_rehearsal_context
from tools.ops.lib.provisional_paper import ProvisionalPaperError, assess_provisional_admission
from tools.ops.lib.trial_qa import TrialQAError, TRIAL_CRITERIA, run_isolated_tests, validate_native_receipt

DEFAULT_DB = ROOT / "workspace" / "runtime" / "ai-quant-lab.sqlite3"
MIGRATIONS_ROOT = ROOT / "tools" / "ops" / "migrations"
DEFAULT_EVIDENCE_ROOT = ROOT / "workspace" / "runtime" / "evidence"
AUTOMATION_ROOT = Path.home() / ".codex" / "automations"
OPERATIONAL_QA_PLAN_ROOT = ROOT / "workspace" / "qa" / "test-plans"
OPERATIONAL_QA_DECISION_ROOT = ROOT / "workspace" / "qa" / "decisions"
PRE_CANARY_AUTHORIZATION_ROOT = ROOT / "workspace" / "qa" / "authorizations"
AUTOMATION_CONTRACT_ROOT = ROOT / "workspace" / "automation" / "contracts"
TAIPEI = ZoneInfo("Asia/Taipei")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
REQUIRED_SESSIONS = ["day", "night", "cross_midnight"]
LATEST_SCHEMA_VERSION = 2
RUNTIME_RECEIPT_MAX_CLOCK_SKEW_SECONDS = 60
RUNTIME_RECEIPT_MAX_SOURCE_AGE_SECONDS = 900
FORMAL_RUNTIME_SCENARIO_ID = "formal-control-plane-same-identity-runtime-smoke"
FORMAL_RUNTIME_SOURCE_PREFIX = "formal-runtime-source-"
FORMAL_RUNTIME_RECEIPT_PREFIX = "formal-runtime-identity-"
RUNTIME_TOOL_BINDING_PATHS = {
    **TOOL_BINDING_PATHS,
    "candidate_graph_validator": "tools/common/candidate_graph.py",
    "candidate_graph_tests": "tools/common/tests/test_candidate_graph.py",
}
REPORT_RUNTIME_INSPECTOR_PATH = RUNTIME_TOOL_BINDING_PATHS["tool.report"]
ZERO_TRANSACTION_AUTHORITY_FIELDS = (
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
)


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
    return common_digest_bytes(value)


def digest(path: Path) -> str:
    return common_digest_path(path)


def normalized_automation_definition_hash(automation: dict[str, Any]) -> str:
    """Compatibility adapter for shared runtime identity hash semantics."""

    return common_normalized_runtime_definition_hash(automation)


def load_automation_config_document(
    path: Path,
    label: str = "Automation TOML",
) -> tuple[dict[str, Any], str]:
    """Read one Automation TOML snapshot and return its parsed value and SHA."""

    try:
        snapshot = common_control_plane_document_snapshot(
            path,
            format_hint="toml",
            label=label,
        )
    except CommonControlPlaneError as exc:
        raise CliError(4, "automation_config_invalid", exc.message) from exc
    if not isinstance(snapshot.value, dict):
        raise CliError(4, "automation_config_invalid", f"{label} 必須是物件")
    return snapshot.value, snapshot.sha256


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
        snapshot = common_read_snapshot(path)
        format_hint = "json" if path.suffix.lower() == ".json" else "yaml"
        return parse_document_bytes(
            path,
            snapshot.content,
            format_hint=format_hint,
            strict_utf8=False,
        )
    except (CommonArtifactError, CommonDocumentError) as exc:
        raise CliError(4, "document_invalid", f"{label}無法解析") from exc


def load_document_snapshot(path: Path, label: str) -> tuple[Any, bytes, str]:
    """Parse and hash one immutable byte snapshot instead of reading a path twice."""
    try:
        snapshot = common_read_snapshot(path)
        encoded = snapshot.content
        document = parse_document_bytes(
            path,
            encoded,
            strict_utf8=False,
        )
    except CommonArtifactError as exc:
        raise CliError(4, "document_invalid", f"{label}無法解析") from exc
    except CommonDocumentError as exc:
        raise CliError(4, "document_invalid", f"{label}無法解析") from exc
    return document, encoded, snapshot.sha256


def require_strict_utf8_snapshot(
    encoded: bytes,
    label: str,
    *,
    error_code: str,
) -> None:
    """Reject BOM, NUL and non-UTF-8 bytes at native QA evidence boundaries."""
    if encoded.startswith((b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff")) or b"\x00" in encoded:
        raise CliError(4, error_code, f"{label}必須為無BOM、無NUL的原生UTF-8")
    try:
        encoded.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CliError(4, error_code, f"{label}不是有效UTF-8") from exc


def publish_immutable_bytes(path: Path, encoded: bytes) -> tuple[Path, str, bool]:
    """Publish complete bytes without ever replacing an existing artifact."""
    try:
        result = common_publish_immutable_bytes(path, encoded)
    except CommonArtifactError as exc:
        error_code = (
            "immutable_artifact_conflict"
            if exc.kind == "conflict"
            else "immutable_artifact_publish_failed"
        )
        raise CliError(4, error_code, exc.message) from exc
    except OSError as exc:
        raise CliError(
            4,
            "immutable_artifact_publish_failed",
            f"不可變Artifact原子發布失敗：{path}",
        ) from exc
    return result.path, result.sha256, result.replayed


def write_json_immutable(path: Path, payload: dict[str, Any]) -> tuple[Path, str, bool]:
    encoded = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    return publish_immutable_bytes(path, encoded)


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
    plan_path: Path,
    plan_hash: str,
    authoritative_plan_bound_at: str | None = None,
    authoritative_release_frozen_at: str | None = None,
) -> tuple[dict[str, Any], Path, str, dict[str, Any]]:
    if not value:
        raise CliError(
            4,
            "qa_formal_runtime_identity_required",
            "Runtime Smoke必須提供正式Automation身分收據",
        )
    path = repository_path(value, "正式Automation身分收據")
    qa_evidence_root = (ROOT / "workspace" / "qa" / "evidence").resolve()
    if qa_evidence_root not in path.resolve().parents:
        raise CliError(
            4,
            "qa_formal_runtime_identity_invalid",
            "正式Automation身分收據必須位於Operational QA Evidence目錄",
        )
    receipt, receipt_bytes, receipt_hash = load_document_snapshot(
        path, "正式Automation身分收據"
    )
    require_strict_utf8_snapshot(
        receipt_bytes,
        "正式Automation身分收據",
        error_code="qa_formal_runtime_identity_invalid",
    )
    if not isinstance(receipt, dict):
        raise CliError(4, "qa_formal_runtime_identity_invalid", "正式Automation身分收據格式無效")
    automation_binding = (plan.get("bindings") or {}).get("automation_definition")
    if not isinstance(automation_binding, dict):
        raise CliError(4, "qa_formal_runtime_identity_invalid", "QA Plan缺少Automation Definition Binding")
    definition_path_value = automation_binding.get("path")
    expected_definition = automation_binding.get("sha256")
    if (
        not isinstance(definition_path_value, str)
        or not definition_path_value.strip()
        or not isinstance(expected_definition, str)
        or not SHA256_RE.fullmatch(expected_definition)
    ):
        raise CliError(4, "qa_formal_runtime_identity_invalid", "QA Plan Automation Definition Binding無效")
    definition_path = repository_path(
        definition_path_value, "QA Plan Automation Definition"
    )
    definition, _, definition_hash = load_document_snapshot(
        definition_path, "QA Plan Automation Definition"
    )
    if (
        definition_hash != expected_definition
        or not isinstance(definition, dict)
        or definition.get("automation_definition_record_schema_version") != 1
    ):
        raise CliError(4, "qa_formal_runtime_identity_invalid", "QA Plan Automation Definition漂移或格式無效")
    automation = definition.get("automation")
    definition_prompt = definition.get("prompt")
    if not isinstance(automation, dict) or not isinstance(definition_prompt, dict):
        raise CliError(4, "qa_formal_runtime_identity_invalid", "Automation Definition身分或Prompt Binding缺失")
    prompt_path_value = definition_prompt.get("path")
    expected_prompt_hash = definition_prompt.get("sha256")
    if (
        not isinstance(prompt_path_value, str)
        or not prompt_path_value.strip()
        or not isinstance(expected_prompt_hash, str)
        or not SHA256_RE.fullmatch(expected_prompt_hash)
    ):
        raise CliError(4, "qa_formal_runtime_identity_invalid", "Automation Definition Prompt Binding無效")
    prompt_path = repository_path(prompt_path_value, "Automation Definition Prompt")
    try:
        prompt_bytes = prompt_path.read_bytes()
    except OSError as exc:
        raise CliError(
            4,
            "qa_formal_runtime_identity_invalid",
            "Automation Definition Prompt無法讀取",
        ) from exc
    if digest_bytes(prompt_bytes) != expected_prompt_hash:
        raise CliError(4, "qa_formal_runtime_identity_invalid", "Automation Definition Prompt漂移")

    pre_trigger_observation_binding = (plan.get("bindings") or {}).get(
        "automation_config_observation"
    )
    if not isinstance(pre_trigger_observation_binding, dict):
        raise CliError(
            4,
            "qa_formal_runtime_identity_invalid",
            "Frozen QA Plan缺少觸發前PAUSED Automation Config Observation",
        )
    (
        pre_trigger_observation_path,
        pre_trigger_observation,
        pre_trigger_observation_hash,
    ) = qa_reference(
        pre_trigger_observation_binding,
        "觸發前Automation Config Observation",
        strict_native_utf8=True,
    )
    pre_trigger_configuration = pre_trigger_observation.get("configuration")
    if not isinstance(pre_trigger_configuration, dict):
        raise CliError(
            4,
            "qa_formal_runtime_identity_invalid",
            "觸發前Automation Config Observation缺少configuration",
        )
    try:
        pre_trigger_observed_at = parse_time(
            str(pre_trigger_observation.get("observed_at", "")),
            "觸發前Automation Config Observation時間",
        )
        plan_frozen_at = parse_time(str(plan.get("frozen_at", "")), "QA Plan凍結時間")
    except CliError as exc:
        raise CliError(
            4,
            "qa_formal_runtime_identity_invalid",
            "觸發前Automation Config Observation時間無效",
        ) from exc
    if pre_trigger_observed_at > plan_frozen_at:
        raise CliError(
            4,
            "qa_formal_runtime_identity_invalid",
            "觸發前Automation Config Observation必須早於Frozen QA Plan",
        )

    required_definition_fields = (
        "id",
        "project_id",
        "host_id",
        "cwd",
        "handler",
        "model",
        "reasoning_effort",
        "sandbox",
        "windows_sandbox",
        "approval_policy",
        "desired_status",
    )
    if (
        any(automation.get(key) in (None, "", []) for key in required_definition_fields)
        or automation.get("desired_status") != "PAUSED"
    ):
        raise CliError(4, "qa_formal_runtime_identity_invalid", "Automation Definition Runtime身分欄位不完整")
    prompt_binding = automation.get("prompt_binding")
    definition_contract = definition.get("contract")
    if (
        not isinstance(prompt_binding, dict)
        or not isinstance(definition_contract, dict)
        or prompt_binding.get("release_id") != definition.get("release_id")
        or prompt_binding.get("prompt_sha256") != expected_prompt_hash
        or prompt_binding.get("contract_sha256")
        != definition_contract.get("sha256")
    ):
        raise CliError(4, "qa_formal_runtime_identity_invalid", "Automation Definition內部Prompt Binding不一致")

    plan_snapshot = plan.get("plan_snapshot")
    execution_constraints = (
        plan_snapshot.get("execution_constraints")
        if isinstance(plan_snapshot, dict)
        and isinstance(plan_snapshot.get("execution_constraints"), dict)
        else {}
    )
    required_receipt_fields = execution_constraints.get(
        "formal_runtime_identity_receipt_required"
    )
    governed_receipt_fields = {
        "automation_id",
        "project_id",
        "cwd",
        "handler",
        "model",
        "reasoning_effort",
        "sandbox",
        "windows_sandbox",
        "approval_policy",
        "host_id",
        "host_installation_fingerprint_sha256",
        "handler_sha256",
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
    }
    trigger_window = execution_constraints.get("formal_runtime_trigger_window")
    required_trigger_window = {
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
    }
    if (
        not isinstance(required_receipt_fields, list)
        or any(not isinstance(item, str) for item in required_receipt_fields)
        or not governed_receipt_fields.issubset(set(required_receipt_fields))
        or execution_constraints.get("automation_id") != automation.get("id")
        or trigger_window != required_trigger_window
    ):
        raise CliError(4, "qa_formal_runtime_identity_invalid", "Frozen QA Plan Runtime身分約束不完整或漂移")

    formal_runtime_scenarios = [
        item
        for item in (
            plan_snapshot.get("scenarios")
            if isinstance(plan_snapshot, dict)
            and isinstance(plan_snapshot.get("scenarios"), list)
            else []
        )
        if isinstance(item, dict)
        and item.get("scenario_id") == FORMAL_RUNTIME_SCENARIO_ID
        and item.get("required") is True
        and item.get("layer") == "formal_automation_runtime_smoke"
    ]
    if len(formal_runtime_scenarios) != 1:
        raise CliError(
            4,
            "qa_formal_runtime_identity_invalid",
            "Frozen QA Plan必須有唯一正式Automation身分Runtime Smoke情境",
        )
    scenario_id = FORMAL_RUNTIME_SCENARIO_ID

    receipt_definition = receipt.get("automation_definition")
    receipt_plan = receipt.get("qa_plan")
    producer = receipt.get("producer")
    source_reference = receipt.get("source_evidence")
    if not isinstance(source_reference, dict):
        raise CliError(
            4,
            "qa_formal_runtime_identity_invalid",
            "正式Automation身分收據缺少原生來源Evidence",
        )
    source_path_value = source_reference.get("path")
    source_expected_hash = source_reference.get("sha256")
    if (
        not isinstance(source_path_value, str)
        or not source_path_value.strip()
        or not isinstance(source_expected_hash, str)
        or not SHA256_RE.fullmatch(source_expected_hash)
        or source_reference.get("type") != "codex_app_server_thread_read"
    ):
        raise CliError(
            4,
            "qa_formal_runtime_identity_invalid",
            "正式Automation身分收據原生來源Binding無效",
        )
    source_path = repository_path(
        source_path_value, "正式Automation Runtime原生來源Evidence"
    )
    if qa_evidence_root not in source_path.resolve().parents:
        raise CliError(
            4,
            "qa_formal_runtime_identity_invalid",
            "正式Automation Runtime原生來源Evidence位置無效",
        )
    if source_path.resolve() == path.resolve():
        raise CliError(
            4,
            "qa_formal_runtime_identity_invalid",
            "正式Automation身分收據不得把自身冒充原生來源Evidence",
        )
    source, source_bytes, source_hash = load_document_snapshot(
        source_path, "正式Automation Runtime原生來源Evidence"
    )
    require_strict_utf8_snapshot(
        source_bytes,
        "正式Automation Runtime原生來源Evidence",
        error_code="qa_formal_runtime_identity_invalid",
    )
    if source_hash != source_expected_hash or not isinstance(source, dict):
        raise CliError(
            4,
            "qa_formal_runtime_identity_invalid",
            "正式Automation Runtime原生來源Evidence漂移或格式無效",
        )

    source_thread = (
        source.get("thread") if isinstance(source.get("thread"), dict) else {}
    )
    expected_handler_hash = digest(
        repository_path(RUNTIME_TOOL_BINDING_PATHS["tool.ops"], "Ops Runtime Handler")
    )
    expected_normalized_definition_hash = normalized_automation_definition_hash(
        automation
    )
    report_inspector_path = repository_path(
        REPORT_RUNTIME_INSPECTOR_PATH, "Automation Runtime Inspector"
    )
    report_inspector_hash = digest(report_inspector_path)
    source_producer = source.get("producer")
    protocol_evidence = source.get("app_server_protocol")
    protocol_request = (
        protocol_evidence.get("request")
        if isinstance(protocol_evidence, dict)
        and isinstance(protocol_evidence.get("request"), dict)
        else {}
    )
    protocol_projection = (
        protocol_evidence.get("projection")
        if isinstance(protocol_evidence, dict)
        and isinstance(protocol_evidence.get("projection"), dict)
        else {}
    )
    protocol_response_hash = (
        protocol_evidence.get("response_sha256")
        if isinstance(protocol_evidence, dict)
        else None
    )
    try:
        captured_at = parse_time(str(receipt.get("captured_at", "")))
        frozen_at = parse_time(str(plan.get("frozen_at", "")))
        thread_created_at = parse_time(str(receipt.get("thread_created_at", "")))
        thread_updated_at = parse_time(str(receipt.get("thread_updated_at", "")))
        source_captured_at = parse_time(str(source.get("captured_at", "")))
        source_thread_created_at = parse_time(
            str(source_thread.get("created_at", ""))
        )
        source_thread_updated_at = parse_time(
            str(source_thread.get("updated_at", ""))
        )
        plan_bound_at = parse_time(
            authoritative_plan_bound_at or str(plan.get("frozen_at", "")),
            "權威QA Plan綁定時間",
        )
        release_frozen_at = parse_time(
            authoritative_release_frozen_at or str(plan.get("frozen_at", "")),
            "權威Release凍結時間",
        )
    except CliError as exc:
        raise CliError(4, "qa_formal_runtime_identity_invalid", "正式Automation身分收據時間無效") from exc
    current_time = datetime.now(TAIPEI)
    receipt_official_identifiers = {
        key: receipt.get(key)
        for key in ("formal_run_id", "task_id", "thread_id")
        if isinstance(receipt.get(key), str) and bool(receipt.get(key).strip())
    }
    source_official_identifiers = source.get("official_identifiers")
    official_identifiers = (
        dict(source_official_identifiers)
        if isinstance(source_official_identifiers, dict)
        else {}
    )
    provider_actual_status = receipt.get("provider_actual_status")
    if provider_actual_status == "verified":
        provider_actual_valid = (
            source.get("provider_actual_status") == "verified"
            and receipt.get("provider_actual_model") == automation.get("model")
            and receipt.get("provider_actual_reasoning_effort")
            == automation.get("reasoning_effort")
            and source.get("provider_actual_model") == automation.get("model")
            and source.get("provider_actual_reasoning_effort")
            == automation.get("reasoning_effort")
        )
    elif provider_actual_status == "unavailable_from_formal_control_plane":
        provider_actual_valid = (
            source.get("provider_actual_status")
            == "unavailable_from_formal_control_plane"
            and receipt.get("provider_actual_model") in (None, "")
            and receipt.get("provider_actual_reasoning_effort") in (None, "")
            and source.get("provider_actual_model") in (None, "")
            and source.get("provider_actual_reasoning_effort") in (None, "")
        )
    else:
        provider_actual_valid = False
    inspector_checks = receipt.get("inspector_checks")
    source_inspector_checks = source.get("inspector_checks")
    required_inspector_checks = {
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
    }
    observed_inspector_checks = {
        item.get("rule")
        for item in inspector_checks or []
        if isinstance(item, dict) and item.get("passed") is True
    }
    receipt_plan_expected = {
        "path": relative_repo_path(plan_path),
        "sha256": plan_hash,
        "qa_plan_id": plan.get("qa_plan_id"),
    }
    configured_status = source.get("configured_status")
    configured_status_phase = source.get("configured_status_phase")
    configured_status_valid = (
        configured_status == "ACTIVE"
        and configured_status_phase == "bounded_trigger"
    )
    source_authority = {
        key: source.get(key) for key in ZERO_TRANSACTION_AUTHORITY_FIELDS
    }
    source_authority["live_effect"] = source.get("live_effect")
    expected_protocol_projection = {
        "thread": source_thread,
        "official_identifiers": official_identifiers,
        "automation_id": source.get("automation_id"),
        "project_id": source.get("project_id"),
        "host_id": source.get("host_id"),
        "host_installation_fingerprint_sha256": source.get(
            "host_installation_fingerprint_sha256"
        ),
        "cwd": source.get("cwd"),
        "handler": source.get("handler"),
        "model": source.get("model"),
        "reasoning_effort": source.get("reasoning_effort"),
        "sandbox": source.get("sandbox"),
        "windows_sandbox": source.get("windows_sandbox"),
        "approval_policy": source.get("approval_policy"),
        "prompt_sha256": source.get("prompt_sha256"),
        "configured_status": configured_status,
        "configured_status_phase": configured_status_phase,
        "exact_config_binding_mode": source.get("exact_config_binding_mode"),
        "allowed_dynamic_config_fields": source.get(
            "allowed_dynamic_config_fields"
        ),
        "pre_trigger_configured_status": source.get(
            "pre_trigger_configured_status"
        ),
        "pre_trigger_config_sha256": source.get("pre_trigger_config_sha256"),
        "current_config_sha256": source.get("current_config_sha256"),
        "normalized_automation_definition_sha256": source.get(
            "normalized_automation_definition_sha256"
        ),
        "provider_actual_status": source.get("provider_actual_status"),
        "provider_actual_model": source.get("provider_actual_model"),
        "provider_actual_reasoning_effort": source.get(
            "provider_actual_reasoning_effort"
        ),
        "automation_thread_count": source.get("automation_thread_count"),
        "qualifying_automation_thread_count": source.get(
            "qualifying_automation_thread_count"
        ),
        "activation_history_status": source.get("activation_history_status"),
        "activation_count": source.get("activation_count"),
        "active_window_seconds": source.get("active_window_seconds"),
        "authority": source_authority,
    }
    request_hash_valid = (
        isinstance(protocol_evidence, dict)
        and protocol_evidence.get("request_sha256")
        == digest_bytes(canonical(protocol_request).encode("utf-8"))
    )
    projection_hash_valid = (
        isinstance(protocol_evidence, dict)
        and protocol_evidence.get("projection_sha256")
        == digest_bytes(canonical(protocol_projection).encode("utf-8"))
    )
    response_hash_valid = isinstance(protocol_response_hash, str) and bool(
        SHA256_RE.fullmatch(protocol_response_hash)
    )
    expected_configuration_transition_lineage = {
        "binding_mode": "runtime_transition_lineage",
        "pre_trigger_status": "PAUSED",
        "pre_trigger_exact_sha256": pre_trigger_configuration.get("sha256"),
        "current_status": "ACTIVE",
        "current_exact_sha256": source.get("current_config_sha256"),
        "normalized_definition_sha256": pre_trigger_configuration.get(
            "definition_sha256"
        ),
        "transition_lineage_sha256": pre_trigger_configuration.get(
            "transition_lineage_sha256"
        ),
        "allowed_dynamic_fields": ["status", "updated_at"],
        "post_runtime_required_status": "PAUSED",
        "post_runtime_paused_observation_required": True,
    }
    lineage_valid = (
        receipt.get("exact_config_binding_mode")
        == source.get("exact_config_binding_mode")
        == trigger_window.get("exact_config_binding_mode")
        == "runtime_transition_lineage"
        and receipt.get("allowed_dynamic_config_fields")
        == source.get("allowed_dynamic_config_fields")
        == trigger_window.get("allowed_dynamic_config_fields")
        == ["status", "updated_at"]
        and receipt.get("pre_trigger_configured_status")
        == source.get("pre_trigger_configured_status")
        == trigger_window.get("status_before_activation")
        == "PAUSED"
        and isinstance(source.get("pre_trigger_config_sha256"), str)
        and bool(SHA256_RE.fullmatch(source["pre_trigger_config_sha256"]))
        and isinstance(source.get("current_config_sha256"), str)
        and bool(SHA256_RE.fullmatch(source["current_config_sha256"]))
        and source.get("pre_trigger_config_sha256")
        == pre_trigger_configuration.get("sha256")
        and source.get("current_config_sha256")
        != source.get("pre_trigger_config_sha256")
        and receipt.get("pre_trigger_config_sha256")
        == source.get("pre_trigger_config_sha256")
        and receipt.get("current_config_sha256")
        == source.get("current_config_sha256")
        and receipt.get("normalized_automation_definition_sha256")
        == source.get("normalized_automation_definition_sha256")
        == expected_normalized_definition_hash
        and source.get("configuration_transition_lineage")
        == expected_configuration_transition_lineage
        and receipt.get("configuration_transition_lineage")
        == expected_configuration_transition_lineage
    )
    single_trigger_valid = (
        receipt.get("automation_thread_count")
        == source.get("automation_thread_count")
        == 1
        and receipt.get("qualifying_automation_thread_count")
        == source.get("qualifying_automation_thread_count")
        == 1
        and receipt.get("activation_history_status")
        == source.get("activation_history_status")
        == "unavailable_from_formal_control_plane"
        and receipt.get("activation_count") is None
        and source.get("activation_count") is None
        and isinstance(source.get("active_window_seconds"), int)
        and not isinstance(source.get("active_window_seconds"), bool)
        and 0
        <= source["active_window_seconds"]
        <= trigger_window.get("maximum_active_window_seconds")
        and receipt.get("active_window_seconds")
        == source.get("active_window_seconds")
    )
    checks = {
        "schema": receipt.get("runtime_identity_receipt_schema_version") == 2,
        "control_plane": receipt.get("evidence_source") == "formal_automation_control_plane",
        "native_report_inspector": isinstance(producer, dict)
        and producer.get("tool") == "report"
        and producer.get("command") == "automation-runtime-inspect"
        and producer.get("artifact_schema_version") == 1,
        "native_source_schema": source.get(
            "formal_automation_runtime_source_evidence_schema_version"
        )
        == 1
        and source.get("source_type") == "codex_app_server_thread_read"
        and source.get("immutable") is True,
        "source_immutable_path": response_hash_valid
        and source_path.name
        == f"{FORMAL_RUNTIME_SOURCE_PREFIX}{protocol_response_hash[:20]}.json"
        and path.name == f"{FORMAL_RUNTIME_RECEIPT_PREFIX}{source_hash[:20]}.json",
        "source_producer": isinstance(source_producer, dict)
        and source_producer.get("tool") == "report"
        and source_producer.get("command") == "automation-runtime-inspect"
        and source_producer.get("path") == REPORT_RUNTIME_INSPECTOR_PATH
        and source_producer.get("sha256") == report_inspector_hash,
        "app_server_protocol": isinstance(protocol_evidence, dict)
        and protocol_evidence.get("protocol") == "codex-app-server-jsonrpc"
        and protocol_request.get("method") == "thread/read"
        and protocol_request.get("thread_id") == thread_id
        and request_hash_valid
        and response_hash_valid
        and protocol_projection == expected_protocol_projection
        and projection_hash_valid
        and protocol_evidence.get("issuer_signature_status")
        == "unavailable_from_formal_control_plane"
        and protocol_evidence.get("cryptographic_issuer_signature_verified")
        is False
        and protocol_evidence.get("provenance_assurance")
        == "procedural_native_cli"
        and protocol_evidence.get("cryptographically_unforgeable") is False,
        "inspector_checks": isinstance(inspector_checks, list)
        and inspector_checks == source_inspector_checks
        and required_inspector_checks.issubset(observed_inspector_checks)
        and all(
            isinstance(item, dict) and item.get("passed") is True
            for item in inspector_checks
        ),
        "run_or_task_id": bool(official_identifiers)
        and receipt_official_identifiers == official_identifiers
        and set(official_identifiers).issubset(
            {"formal_run_id", "task_id", "thread_id"}
        )
        and all(value == source_thread.get("id") for value in official_identifiers.values())
        and thread_id == source_thread.get("id")
        and thread_id in official_identifiers.values(),
        "automation_id": receipt.get("automation_id") == automation_id
        and automation_id == automation.get("id")
        and source.get("automation_id") == automation_id,
        "actor": receipt.get("actor") == actor == plan.get("qa_owner"),
        "source_actor": source.get("actor") == actor,
        "release": receipt.get("release_id") == plan.get("release_id")
        and plan.get("release_id") == definition.get("release_id")
        and source.get("release_id") == plan.get("release_id"),
        "scenario": receipt.get("scenario_id") == scenario_id
        and source.get("scenario_id") == scenario_id,
        "qa_plan": receipt_plan == receipt_plan_expected
        and source.get("qa_plan") == receipt_plan_expected,
        "project_id": receipt.get("project_id") == automation.get("project_id")
        and source.get("project_id") == automation.get("project_id"),
        "host_id": receipt.get("host_id")
        == source.get("host_id")
        == automation.get("host_id")
        == "local",
        "host_installation_fingerprint": isinstance(
            source.get("host_installation_fingerprint_sha256"), str
        )
        and bool(
            SHA256_RE.fullmatch(source["host_installation_fingerprint_sha256"])
        )
        and receipt.get("host_installation_fingerprint_sha256")
        == source.get("host_installation_fingerprint_sha256"),
        "cwd": receipt.get("cwd") == automation.get("cwd")
        and source.get("cwd") == automation.get("cwd"),
        "handler": receipt.get("handler") == automation.get("handler"),
        "source_handler": source.get("handler") == automation.get("handler"),
        "handler_sha256": receipt.get("handler_sha256") == expected_handler_hash,
        "model": receipt.get("model") == automation.get("model"),
        "source_model": source.get("model") == automation.get("model"),
        "reasoning_effort": receipt.get("reasoning_effort")
        == automation.get("reasoning_effort"),
        "source_reasoning_effort": source.get("reasoning_effort")
        == automation.get("reasoning_effort"),
        "sandbox": receipt.get("sandbox") == automation.get("sandbox"),
        "source_sandbox": source.get("sandbox") == automation.get("sandbox"),
        "windows_sandbox": receipt.get("windows_sandbox")
        == automation.get("windows_sandbox")
        and source.get("windows_sandbox") == automation.get("windows_sandbox"),
        "approval_policy": receipt.get("approval_policy")
        == automation.get("approval_policy")
        and source.get("approval_policy") == automation.get("approval_policy"),
        "configured_status": configured_status_valid
        and configured_status
        in trigger_window.get("allowed_status_at_runtime_inspector", [])
        and receipt.get("configured_status") == configured_status
        and receipt.get("configured_status_phase") == configured_status_phase,
        "runtime_transition_lineage": lineage_valid,
        "bounded_single_trigger": single_trigger_valid,
        "prompt_sha256": receipt.get("prompt_sha256") == expected_prompt_hash
        and source.get("prompt_sha256") == expected_prompt_hash,
        "provider_actual": provider_actual_valid,
        "definition": isinstance(receipt_definition, dict)
        and receipt_definition.get("path") == relative_repo_path(definition_path)
        and receipt_definition.get("sha256") == expected_definition,
        "official_thread_source": source_thread.get("source") == "automation",
        "official_thread_timestamps": thread_created_at == source_thread_created_at
        and thread_updated_at == source_thread_updated_at
        and source_captured_at == captured_at
        and frozen_at <= thread_created_at <= thread_updated_at <= captured_at,
        "authoritative_freeze_timeline": frozen_at
        <= plan_bound_at
        <= release_frozen_at
        <= thread_created_at
        <= captured_at,
        "freshness": timedelta(0)
        <= captured_at - thread_updated_at
        <= timedelta(seconds=RUNTIME_RECEIPT_MAX_SOURCE_AGE_SECONDS)
        and captured_at
        >= current_time - timedelta(seconds=RUNTIME_RECEIPT_MAX_SOURCE_AGE_SECONDS)
        and captured_at
        <= current_time
        + timedelta(seconds=RUNTIME_RECEIPT_MAX_CLOCK_SKEW_SECONDS),
        "no_privilege_expansion": all(
            receipt.get(key) is False and source.get(key) is False
            for key in ZERO_TRANSACTION_AUTHORITY_FIELDS
        )
        and receipt.get("live_effect") == source.get("live_effect") == "none",
    }
    if not all(checks.values()):
        raise CliError(
            4,
            "qa_formal_runtime_identity_invalid",
            "正式Automation Runtime身分欄位缺失或與Frozen Definition漂移："
            + ",".join(name for name, passed in checks.items() if not passed),
        )
    verification = {
        "automation_id": automation["id"],
        "automation_definition": {
            "path": relative_repo_path(definition_path),
            "sha256": definition_hash,
        },
        "prompt": {
            "path": relative_repo_path(prompt_path),
            "sha256": expected_prompt_hash,
        },
        "official_identifiers": official_identifiers,
        "release_id": plan["release_id"],
        "scenario_id": scenario_id,
        "qa_plan": receipt_plan_expected,
        "source_evidence": {
            "path": relative_repo_path(source_path),
            "sha256": source_hash,
            "type": "codex_app_server_thread_read",
            "producer": {
                "path": REPORT_RUNTIME_INSPECTOR_PATH,
                "sha256": report_inspector_hash,
            },
            "request_sha256": protocol_evidence["request_sha256"],
            "response_sha256": protocol_response_hash,
            "projection_sha256": protocol_evidence["projection_sha256"],
            "cryptographic_issuer_signature_verified": False,
            "provenance_assurance": "procedural_native_cli",
        },
        "project_id": automation["project_id"],
        "host_id": receipt["host_id"],
        "host_installation_fingerprint_sha256": source[
            "host_installation_fingerprint_sha256"
        ],
        "cwd": automation["cwd"],
        "handler": automation["handler"],
        "handler_sha256": expected_handler_hash,
        "model": automation["model"],
        "reasoning_effort": automation["reasoning_effort"],
        "sandbox": automation["sandbox"],
        "windows_sandbox": automation["windows_sandbox"],
        "approval_policy": automation["approval_policy"],
        "configured_status": configured_status,
        "configured_status_phase": configured_status_phase,
        "exact_config_binding_mode": "runtime_transition_lineage",
        "allowed_dynamic_config_fields": ["status", "updated_at"],
        "pre_trigger_configured_status": "PAUSED",
        "pre_trigger_config_sha256": source["pre_trigger_config_sha256"],
        "current_config_sha256": source["current_config_sha256"],
        "pre_trigger_configuration_observation": {
            "path": relative_repo_path(pre_trigger_observation_path),
            "sha256": pre_trigger_observation_hash,
            "configuration_sha256": pre_trigger_configuration["sha256"],
            "configuration_definition_sha256": pre_trigger_configuration[
                "definition_sha256"
            ],
            "transition_lineage_sha256": pre_trigger_configuration[
                "transition_lineage_sha256"
            ],
        },
        "configuration_transition_lineage": (
            expected_configuration_transition_lineage
        ),
        "normalized_automation_definition_sha256": (
            expected_normalized_definition_hash
        ),
        "automation_thread_count": 1,
        "qualifying_automation_thread_count": 1,
        "activation_history_status": "unavailable_from_formal_control_plane",
        "activation_count": None,
        "active_window_seconds": source["active_window_seconds"],
        "post_runtime_paused_observation_required": True,
        "post_runtime_paused_observation_verified": False,
        "prompt_sha256": expected_prompt_hash,
        "provider_actual_status": provider_actual_status,
        "provider_actual_model": receipt.get("provider_actual_model"),
        "provider_actual_reasoning_effort": receipt.get(
            "provider_actual_reasoning_effort"
        ),
        "thread_created_at": thread_created_at.isoformat(),
        "thread_updated_at": thread_updated_at.isoformat(),
        "captured_at": captured_at.isoformat(),
        "authoritative_plan_bound_at": plan_bound_at.isoformat(),
        "authoritative_release_frozen_at": release_frozen_at.isoformat(),
        "zero_transaction_authority": {
            **{key: False for key in ZERO_TRANSACTION_AUTHORITY_FIELDS},
            "live_effect": "none",
        },
        "single_use_enforced": False,
        "replay_scope": "exact_release_plan_scenario_thread_and_timestamp_only",
        "checks": checks,
    }
    return receipt, path, receipt_hash, verification


def write_yaml_immutable(path: Path, payload: dict[str, Any]) -> tuple[Path, str, bool]:
    encoded = yaml.safe_dump(
        payload,
        allow_unicode=True,
        sort_keys=False,
    ).encode("utf-8")
    return publish_immutable_bytes(path, encoded)


def qa_reference(
    reference: Any,
    label: str,
    *,
    strict_native_utf8: bool = False,
) -> tuple[Path, dict[str, Any], str]:
    if not isinstance(reference, dict):
        raise CliError(4, "operational_qa_reference_invalid", f"{label}引用格式無效")
    try:
        parsed_reference = parse_artifact_reference(reference)
    except CommonReferenceError as exc:
        raise CliError(4, "operational_qa_reference_invalid", f"{label}引用欄位無效") from exc
    path = repository_path(parsed_reference.path, label)
    document, encoded, actual_hash = load_document_snapshot(path, label)
    if strict_native_utf8:
        require_strict_utf8_snapshot(
            encoded,
            label,
            error_code="operational_qa_evidence_encoding_invalid",
        )
    if not common_digest_matches(parsed_reference, actual_hash):
        raise CliError(4, "operational_qa_reference_drift", f"{label} SHA-256漂移")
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


WINDOWS_SERVICE_QA_REQUIRED_BINDINGS = {
    "contract",
    "service_definition",
    "context",
    "model_policy",
    "cost_policy",
    "legacy_automation_definition",
    "legacy_automation_observation",
}
WINDOWS_SERVICE_QA_OPTIONAL_BINDINGS: set[str] = set()
WINDOWS_SERVICE_QA_LAYERS = {
    "requirements_and_contract",
    "cli_and_database",
    "offline_replay",
    "formal_windows_service_runtime_smoke",
    "failure_injection_and_alerting",
    "accelerated_e2e",
    "real_market_canary",
}


def qa_file_reference(reference: Any, label: str) -> dict[str, str]:
    if not isinstance(reference, dict):
        raise CliError(4, "operational_qa_reference_invalid", f"{label}引用格式無效")
    path_value, expected_hash = reference.get("path"), reference.get("sha256")
    if not isinstance(path_value, str) or not isinstance(expected_hash, str) or not SHA256_RE.fullmatch(expected_hash):
        raise CliError(4, "operational_qa_reference_invalid", f"{label}引用欄位無效")
    path = repository_path(path_value, label)
    actual_hash = digest(path)
    if actual_hash != expected_hash:
        raise CliError(4, "operational_qa_reference_drift", f"{label} SHA-256漂移")
    return {"path": relative_repo_path(path), "sha256": actual_hash}


def validate_paused_legacy_automation(
    definition: Any, observation: Any
) -> None:
    automation = definition.get("automation") if isinstance(definition, dict) else None
    automation_id = automation.get("id") if isinstance(automation, dict) else None
    configuration = (
        observation.get("configuration") if isinstance(observation, dict) else None
    )
    if (
        not isinstance(definition, dict)
        or definition.get("automation_definition_record_schema_version") != 1
        or not isinstance(automation_id, str)
        or not automation_id.strip()
        or not isinstance(observation, dict)
        or observation.get("automation_control_plane_observation_schema_version") != 1
        or observation.get("automation_id") != automation_id
        or observation.get("configuration_verified") is not True
        or observation.get("runtime_verified") is not False
        or not isinstance(configuration, dict)
        or configuration.get("status") != "PAUSED"
    ):
        raise CliError(
            4,
            "operational_qa_legacy_automation_not_paused",
            "舊 Automation 必須提供同一身分且已驗證為 PAUSED 的控制面證據",
        )


def valid_sha256(value: Any) -> bool:
    return isinstance(value, str) and SHA256_RE.fullmatch(value) is not None


def validate_windows_service_definition(
    document: Any,
    *,
    release_id: str,
    qa_plan_id: str,
    service_name: str,
) -> None:
    if (
        not isinstance(document, dict)
        or document.get("windows_service_definition_schema_version") != 1
        or document.get("release_id") != release_id
        or document.get("qa_plan_id") != qa_plan_id
        or document.get("service_name") != service_name
        or document.get("service_type") != "WIN32_OWN_PROCESS"
        or document.get("account") != "NT AUTHORITY\\LocalService"
        or document.get("start_type") != "Manual"
        or document.get("zero_transaction_authority") is not True
        or not valid_sha256(document.get("plan_sha256"))
        or not valid_sha256(document.get("bundle_manifest_sha256"))
    ):
        raise CliError(
            4,
            "operational_qa_service_definition_invalid",
            "Windows Service定義身分、Plan或零交易限制無效",
        )
    for name in ("binary", "runtime_config", "handler"):
        qa_file_reference(document.get(name), f"Windows Service {name}")


def validate_windows_service_runtime_receipt(
    receipt: Any,
    *,
    plan: dict[str, Any],
    plan_path: Path,
    plan_hash: str,
) -> bool:
    bindings = plan.get("bindings") if isinstance(plan.get("bindings"), dict) else {}
    service_reference = bindings.get("service_definition")
    _, service_definition, service_definition_hash = qa_reference(
        service_reference,
        "Windows Service Runtime Receipt Service Definition",
        strict_native_utf8=True,
    )
    control_plane = plan.get("control_plane") if isinstance(plan.get("control_plane"), dict) else {}
    service = receipt.get("service") if isinstance(receipt, dict) and isinstance(receipt.get("service"), dict) else {}
    receipt_bindings = receipt.get("bindings") if isinstance(receipt, dict) and isinstance(receipt.get("bindings"), dict) else {}
    try:
        receipt_time = qa_evidence_timestamp(receipt, "Windows Service Runtime Receipt")
        frozen_at = parse_time(str(plan.get("frozen_at", "")), "QA Plan凍結時間")
    except CliError:
        return False
    valid = (
        isinstance(receipt, dict)
        and receipt.get("windows_service_runtime_receipt_schema_version") == 1
        and receipt_time > frozen_at
        and receipt.get("release_id") == plan.get("release_id")
        and receipt.get("qa_plan_id") == plan.get("qa_plan_id")
        and receipt.get("scenario_id") == "formal-service-same-identity-runtime-smoke"
        and valid_sha256(receipt.get("authorization_sha256"))
        and service.get("name") == control_plane.get("service_name")
        and service.get("name") == service_definition.get("service_name")
        and service.get("service_type") == "WIN32_OWN_PROCESS"
        and service.get("service_type") == service_definition.get("service_type")
        and service.get("account") == "NT AUTHORITY\\LocalService"
        and service.get("account") == service_definition.get("account")
        and service.get("start_type") == "Manual"
        and service.get("start_type") == service_definition.get("start_type")
        and service.get("state_before") == "Stopped"
        and service.get("state_after") == "Stopped"
        and receipt_bindings.get("qa_plan_sha256") == plan_hash
        and receipt_bindings.get("service_definition_sha256") == service_definition_hash
        and receipt_bindings.get("plan_sha256") == service_definition.get("plan_sha256")
        and receipt_bindings.get("bundle_manifest_sha256") == service_definition.get("bundle_manifest_sha256")
        and receipt_bindings.get("binary_sha256") == service_definition.get("binary", {}).get("sha256")
        and receipt_bindings.get("runtime_config_sha256") == service_definition.get("runtime_config", {}).get("sha256")
        and receipt_bindings.get("handler_sha256") == service_definition.get("handler", {}).get("sha256")
        and all(
            valid_sha256(receipt_bindings.get(name))
            for name in (
                "qa_plan_sha256",
                "service_definition_sha256",
                "plan_sha256",
                "bundle_manifest_sha256",
                "binary_sha256",
                "runtime_config_sha256",
                "handler_sha256",
            )
        )
        and receipt.get("zero_transaction_authority") is True
        and receipt.get("schedule_triggers_started") is False
        and all(receipt.get(name) is False for name in ZERO_TRANSACTION_AUTHORITY_FIELDS)
        and receipt.get("live_effect") == "none"
    )
    if not valid:
        raise CliError(
            4,
            "operational_qa_windows_service_runtime_receipt_invalid",
            "Windows Service Runtime Receipt身分、Binding、SCM終態或零交易限制無效",
        )
    return True


def validate_windows_service_qa_plan_artifact(
    artifact: dict[str, Any],
    path: Path,
    artifact_hash: str,
    *,
    expected_release_id: str | None,
) -> tuple[dict[str, Any], Path, str]:
    source_path, source, source_hash = qa_reference(artifact.get("source_plan"), "Operational QA Plan來源")
    release = source.get("release") if isinstance(source.get("release"), dict) else {}
    control_plane = source.get("control_plane") if isinstance(source.get("control_plane"), dict) else {}
    service_name = control_plane.get("service_name")
    manifest_path, manifest, manifest_hash = qa_reference(artifact.get("release_manifest"), "Operational QA Release Manifest")
    try:
        scope_path, _, scope_hash = qa_reference(source.get("scope"), "Operational QA Scope")
        scope_valid = source.get("scope") == {"path": relative_repo_path(scope_path), "sha256": scope_hash}
    except CliError:
        scope_valid = False
    source_bindings = source.get("bindings") if isinstance(source.get("bindings"), dict) else {}
    bindings = artifact.get("bindings") if isinstance(artifact.get("bindings"), dict) else {}
    names = set(source_bindings)
    binding_valid = (
        WINDOWS_SERVICE_QA_REQUIRED_BINDINGS.issubset(names)
        and names.issubset(WINDOWS_SERVICE_QA_REQUIRED_BINDINGS | WINDOWS_SERVICE_QA_OPTIONAL_BINDINGS)
        and set(bindings) == names
    )
    normalized_bindings: dict[str, dict[str, str]] = {}
    documents: dict[str, dict[str, Any]] = {}
    manifest_bindings = {(item.get("path"), item.get("sha256")) for item in manifest.get("bindings", []) if isinstance(item, dict)}
    if binding_valid:
        for name, reference in source_bindings.items():
            try:
                binding_path, document, binding_hash = qa_reference(reference, f"Operational QA Binding {name}")
                normalized = {"path": relative_repo_path(binding_path), "sha256": binding_hash}
                if (normalized["path"], normalized["sha256"]) not in manifest_bindings:
                    binding_valid = False
                    break
                normalized_bindings[name] = normalized
                documents[name] = document
            except CliError:
                binding_valid = False
                break
    service_definition = documents.get("service_definition", {})
    validate_paused_legacy_automation(
        documents.get("legacy_automation_definition"),
        documents.get("legacy_automation_observation"),
    )
    service_definition_valid = False
    if isinstance(service_name, str):
        try:
            validate_windows_service_definition(
                service_definition,
                release_id=str(release.get("release_id", "")),
                qa_plan_id=str(source.get("qa_plan_id", "")),
                service_name=service_name,
            )
            service_definition_valid = True
        except CliError:
            service_definition_valid = False
    layers = source.get("layers") if isinstance(source.get("layers"), dict) else {}
    scenarios = source.get("scenarios")
    scenario_ids: set[str] = set()
    scenario_layers: set[str] = set()
    accelerated_sessions: set[str] = set()
    scenario_valid = isinstance(scenarios, list) and bool(scenarios)
    if scenario_valid:
        for item in scenarios:
            if not isinstance(item, dict):
                scenario_valid = False
                break
            scenario_id, layer, sessions, prohibited = item.get("scenario_id"), item.get("layer"), item.get("sessions"), item.get("prohibited_effects")
            if (
                not isinstance(scenario_id, str) or not scenario_id.strip() or scenario_id in scenario_ids
                or layer not in WINDOWS_SERVICE_QA_LAYERS or item.get("required") is not True
                or item.get("status") != "planned" or not isinstance(item.get("execution_environment"), str)
                or not item["execution_environment"].strip() or not isinstance(item.get("expected_result"), str)
                or not item["expected_result"].strip() or not isinstance(sessions, list) or not sessions
                or not set(sessions).issubset(set(REQUIRED_SESSIONS)) or not isinstance(prohibited, list)
                or not {"investment_decision", "market", "portfolio", "risk", "broker", "simulation", "live"}.issubset(set(prohibited))
            ):
                scenario_valid = False
                break
            scenario_ids.add(scenario_id)
            scenario_layers.add(layer)
            if layer == "accelerated_e2e":
                accelerated_sessions.update(sessions)
    scenario_valid = (
        scenario_valid and scenario_layers == WINDOWS_SERVICE_QA_LAYERS
        and accelerated_sessions == set(REQUIRED_SESSIONS)
        and "formal-service-same-identity-runtime-smoke" in scenario_ids
    )
    independence = source.get("independence") if isinstance(source.get("independence"), dict) else {}
    authority = source.get("authority") if isinstance(source.get("authority"), dict) else {}
    expected_id = f"operational-qa-plan-{source_hash[:20]}"
    try:
        frozen_at = parse_time(str(artifact.get("frozen_at", "")), "QA Plan凍結時間")
        created_at = parse_time(str(source.get("created_at", "")), "QA Plan建立時間")
        timestamp_valid = frozen_at >= created_at
    except CliError:
        timestamp_valid = False
    valid = (
        artifact.get("operational_qa_plan_artifact_schema_version") == 1
        and artifact.get("qa_plan_artifact_id") == expected_id
        and path.name == f"{expected_id}.json"
        and source.get("operational_qa_test_plan_schema_version") == 2
        and source.get("status") == "frozen"
        and artifact.get("qa_plan_id") == source.get("qa_plan_id")
        and artifact.get("status") == "frozen"
        and artifact.get("release_id") == release.get("release_id")
        and manifest.get("operational_release_manifest_schema_version") == 2
        and manifest.get("release_id") == artifact.get("release_id")
        and manifest.get("control_plane") == {"kind": "windows_service"}
        and isinstance(manifest.get("semantic_cross_binding_validation"), dict)
        and manifest["semantic_cross_binding_validation"].get("schema_version") == 1
        and manifest["semantic_cross_binding_validation"].get("required") is True
        and source.get("release", {}).get("manifest") == {"path": relative_repo_path(manifest_path), "sha256": manifest_hash}
        and artifact.get("release_manifest") == {"path": relative_repo_path(manifest_path), "sha256": manifest_hash}
        and control_plane == {"kind": "windows_service", "service_name": service_name}
        and artifact.get("control_plane") == control_plane
        and scope_valid and binding_valid and bindings == normalized_bindings and service_definition_valid
        and isinstance(artifact.get("required_sessions"), list) and set(artifact["required_sessions"]) == set(REQUIRED_SESSIONS)
        and source.get("required_sessions") == artifact.get("required_sessions")
        and artifact.get("source_plan") == {"path": relative_repo_path(source_path), "sha256": source_hash}
        and artifact.get("plan_snapshot") == source and timestamp_valid
        and independence.get("same_actor") is False and independence.get("verified") is True
        and isinstance(independence.get("release_builder"), str) and isinstance(independence.get("qa_owner"), str)
        and independence["release_builder"].casefold() != independence["qa_owner"].casefold()
        and artifact.get("release_builder") == independence["release_builder"]
        and artifact.get("qa_owner") == independence["qa_owner"]
        and set(layers) == WINDOWS_SERVICE_QA_LAYERS and all(layers.get(layer) == "planned" for layer in WINDOWS_SERVICE_QA_LAYERS)
        and scenario_valid
        and all(authority.get(field) is False for field in ("capital_changed", "risk_limits_changed", "broker_authority_changed", "paper_scope_expanded", "live_authority_changed"))
        and artifact.get("investment_decision") is False and artifact.get("risk_approval") is False
        and artifact.get("execution_authorization") is False and artifact.get("paper_expansion_permitted") is False
        and artifact.get("live_effect") == "none" and artifact.get("capital_effect") == "none"
    )
    if expected_release_id is not None:
        valid = valid and artifact.get("release_id") == expected_release_id
    if not valid:
        raise CliError(4, "operational_qa_plan_artifact_invalid", "Windows Service QA Plan Artifact身分、Binding或零權限欄位無效")
    return artifact, path, artifact_hash


def validate_qa_plan_artifact(
    path_value: str,
    *,
    expected_release_id: str | None = None,
) -> tuple[dict[str, Any], Path, str]:
    path = repository_path(path_value, "Operational QA Plan Artifact")
    if OPERATIONAL_QA_PLAN_ROOT.resolve() not in path.resolve().parents:
        raise CliError(4, "operational_qa_plan_location_invalid", "QA Plan Artifact位置無效")
    artifact, _, artifact_hash = load_document_snapshot(
        path, "Operational QA Plan Artifact"
    )
    if not isinstance(artifact, dict):
        raise CliError(4, "operational_qa_plan_artifact_invalid", "QA Plan Artifact格式無效")
    artifact_control_plane = artifact.get("control_plane")
    if (
        isinstance(artifact_control_plane, dict)
        and artifact_control_plane.get("kind") == "windows_service"
    ):
        return validate_windows_service_qa_plan_artifact(
            artifact,
            path,
            artifact_hash,
            expected_release_id=expected_release_id,
        )
    if (
        isinstance(artifact_control_plane, dict)
        and artifact_control_plane.get("kind") == "qualified_single_day_paper_trial"
    ):
        return validate_trial_qa_plan_artifact(
            artifact, path, artifact_hash, expected_release_id=expected_release_id
        )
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
    required_binding_names = {
        "contract",
        "automation_definition",
        "context",
        "model_policy",
        "cost_policy",
    }
    optional_binding_names = {"automation_config_observation"}
    allowed_binding_names = required_binding_names | optional_binding_names
    observed_binding_names = set(bindings)
    observed_source_binding_names = set(source_bindings)
    binding_valid = (
        required_binding_names.issubset(observed_binding_names)
        and observed_binding_names.issubset(allowed_binding_names)
        and observed_binding_names == observed_source_binding_names
    )
    normalized_source_bindings: dict[str, dict[str, str]] = {}
    binding_documents: dict[str, dict[str, Any]] = {}
    if binding_valid:
        manifest_bindings = {
            (item.get("path"), item.get("sha256"))
            for item in manifest.get("bindings", [])
            if isinstance(item, dict)
        }
        for name, reference in source_bindings.items():
            try:
                binding_path, binding_document, binding_hash = qa_reference(
                    reference, f"Operational QA Binding {name}"
                )
                normalized = {
                    "path": relative_repo_path(binding_path),
                    "sha256": binding_hash,
                }
                if name in required_binding_names and (
                    normalized["path"],
                    normalized["sha256"],
                ) not in manifest_bindings:
                    binding_valid = False
                    break
                normalized_source_bindings[name] = normalized
                binding_documents[name] = binding_document
            except CliError:
                binding_valid = False
                break
    binding_valid = (
        binding_valid
        and bindings == normalized_source_bindings
    )
    optional_observation = binding_documents.get("automation_config_observation")
    if optional_observation is not None:
        definition = binding_documents.get("automation_definition")
        automation = (
            definition.get("automation") if isinstance(definition, dict) else None
        )
        observation_config = optional_observation.get("configuration")
        observation_checks = optional_observation.get("checks")
        checks_by_rule = {
            item.get("rule"): item
            for item in observation_checks
            if isinstance(item, dict) and isinstance(item.get("rule"), str)
        } if isinstance(observation_checks, list) else {}
        definition_registry_check = checks_by_rule.get(
            "definition_sha256_matches_registry", {}
        )
        binding_valid = binding_valid and (
            optional_observation.get(
                "automation_control_plane_observation_schema_version"
            )
            == 1
            and optional_observation.get("automation_definition")
            == normalized_source_bindings.get("automation_definition")
            and isinstance(automation, dict)
            and optional_observation.get("automation_id") == automation.get("id")
            and optional_observation.get("configuration_verified") is True
            and optional_observation.get("runtime_verified") is False
            and isinstance(observation_config, dict)
            and observation_config.get("status") == "PAUSED"
            and isinstance(observation_config.get("sha256"), str)
            and bool(SHA256_RE.fullmatch(observation_config["sha256"]))
            and isinstance(observation_config.get("definition_sha256"), str)
            and bool(
                SHA256_RE.fullmatch(observation_config["definition_sha256"])
            )
            and isinstance(
                observation_config.get("transition_lineage_sha256"), str
            )
            and bool(
                SHA256_RE.fullmatch(
                    observation_config["transition_lineage_sha256"]
                )
            )
            and observation_config.get("transition_lineage_dynamic_fields")
            == ["status", "updated_at"]
            and definition_registry_check.get("passed") is True
            and definition_registry_check.get("actual")
            == observation_config.get("definition_sha256")
            and definition_registry_check.get("limit")
            == observation_config.get("definition_sha256")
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
                    "market",
                    "portfolio",
                    "risk",
                    "broker",
                    "simulation",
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
    manifest_schema_version = manifest.get(
        "operational_release_manifest_schema_version"
    )
    manifest_semantic_gate = manifest.get(
        "semantic_cross_binding_validation"
    )
    manifest_schema_valid = (
        type(manifest_schema_version) is int and manifest_schema_version == 1
    ) or (
        type(manifest_schema_version) is int
        and manifest_schema_version == 2
        and isinstance(manifest_semantic_gate, dict)
        and type(manifest_semantic_gate.get("schema_version")) is int
        and manifest_semantic_gate.get("schema_version") == 1
        and manifest_semantic_gate.get("required") is True
    )
    valid = (
        artifact.get("operational_qa_plan_artifact_schema_version") == 1
        and artifact.get("qa_plan_artifact_id") == expected_id
        and path.name == f"{expected_id}.json"
        and artifact.get("qa_plan_id") == source.get("qa_plan_id")
        and artifact.get("status") == "frozen"
        and source.get("operational_qa_test_plan_schema_version") == 1
        and source.get("status") == "frozen"
        and artifact.get("release_id") == release.get("release_id")
        and manifest_schema_valid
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
    return artifact, path, artifact_hash


def validate_trial_qa_plan_artifact(
    artifact: dict[str, Any], path: Path, artifact_hash: str, *, expected_release_id: str | None,
) -> tuple[dict[str, Any], Path, str]:
    source_path, source, source_hash = qa_reference(artifact.get("source_plan"), "Trial QA Plan來源")
    release = source.get("release") if isinstance(source.get("release"), dict) else {}
    independence = source.get("independence") if isinstance(source.get("independence"), dict) else {}
    manifest_path, manifest, manifest_hash = qa_reference(artifact.get("release_manifest"), "Trial QA Release Manifest")
    required_bindings = {"queue_contract", "trial_definition", "trial_day_plan", "trial_risk_policy"}
    source_bindings = source.get("bindings") if isinstance(source.get("bindings"), dict) else {}
    manifest_bindings = {
        (item.get("path"), item.get("sha256"))
        for item in manifest.get("bindings", []) if isinstance(item, dict)
    }
    bindings_valid = set(source_bindings) == required_bindings and artifact.get("bindings") == source_bindings
    if bindings_valid:
        for reference in source_bindings.values():
            try:
                binding_path, _, binding_hash = qa_reference(reference, "Trial QA Binding")
                normalized = {"path": relative_repo_path(binding_path), "sha256": binding_hash}
                if reference != normalized or (normalized["path"], normalized["sha256"]) not in manifest_bindings:
                    bindings_valid = False
                    break
            except CliError:
                bindings_valid = False
                break
    layers = source.get("layers") if isinstance(source.get("layers"), dict) else {}
    required_layers = {"requirements_and_contract", "cli_and_database", "offline_replay", "formal_automation_runtime_smoke", "failure_injection_and_alerting", "accelerated_e2e", "real_market_canary"}
    scenarios = source.get("scenarios") if isinstance(source.get("scenarios"), list) else []
    scenario_ids: set[str] = set()
    layers_seen: set[str] = set()
    scenarios_valid = bool(scenarios)
    for scenario in scenarios:
        prohibited = scenario.get("prohibited_effects") if isinstance(scenario, dict) else []
        if (
            not isinstance(scenario, dict)
            or not isinstance(scenario.get("scenario_id"), str)
            or not scenario["scenario_id"].strip()
            or scenario["scenario_id"] in scenario_ids
            or scenario.get("layer") not in required_layers
            or scenario.get("required") is not True
            or scenario.get("status") != "planned"
            or scenario.get("sessions") != ["day"]
            or not isinstance(scenario.get("execution_environment"), str)
            or not scenario["execution_environment"].strip()
            or not isinstance(scenario.get("expected_result"), str)
            or not scenario["expected_result"].strip()
            or not {"investment_decision", "market", "portfolio", "risk", "broker", "simulation", "live"}.issubset(set(prohibited))
        ):
            scenarios_valid = False
            break
        scenario_ids.add(scenario["scenario_id"])
        layers_seen.add(scenario["layer"])
    try:
        frozen_at = parse_time(str(artifact.get("frozen_at", "")), "Trial QA Plan凍結時間")
        created_at = parse_time(str(source.get("created_at", "")), "Trial QA Plan建立時間")
        scope_path, _, scope_hash = qa_reference(source.get("scope"), "Trial QA Scope")
    except CliError:
        frozen_at = created_at = None
        scope_path, scope_hash = None, None
    source_authority = source.get("authority") if isinstance(source.get("authority"), dict) else {}
    expected_id = f"operational-qa-plan-{source_hash[:20]}"
    valid = (
        artifact.get("operational_qa_plan_artifact_schema_version") == 1
        and artifact.get("qa_plan_artifact_id") == expected_id
        and path.name == f"{expected_id}.json"
        and artifact.get("qa_plan_id") == source.get("qa_plan_id")
        and artifact.get("status") == "frozen"
        and source.get("operational_qa_test_plan_schema_version") == 1
        and source.get("status") == "frozen"
        and source.get("owner") == "Operational QA Agent"
        and source.get("control_plane") == {"kind": "qualified_single_day_paper_trial"}
        and artifact.get("control_plane") == source.get("control_plane")
        and artifact.get("release_id") == release.get("release_id") == manifest.get("release_id")
        and source.get("release", {}).get("manifest") == {"path": relative_repo_path(manifest_path), "sha256": manifest_hash}
        and artifact.get("release_manifest") == {"path": relative_repo_path(manifest_path), "sha256": manifest_hash}
        and source.get("scope") == {"path": relative_repo_path(scope_path), "sha256": scope_hash}
        and source.get("required_sessions") == artifact.get("required_sessions") == ["day"]
        and source.get("plan_snapshot", source) == source
        and artifact.get("plan_snapshot") == source
        and artifact.get("source_plan") == {"path": relative_repo_path(source_path), "sha256": source_hash}
        and artifact.get("release_builder") == independence.get("release_builder")
        and artifact.get("qa_owner") == independence.get("qa_owner")
        and independence.get("same_actor") is False and independence.get("verified") is True
        and isinstance(independence.get("release_builder"), str) and isinstance(independence.get("qa_owner"), str)
        and independence["release_builder"].casefold() != independence["qa_owner"].casefold()
        and bindings_valid
        and set(layers) == required_layers and all(layers.get(layer) == "planned" for layer in required_layers)
        and scenarios_valid and layers_seen == required_layers and "trial-control-rehearsal-same-image" in scenario_ids
        and all(source_authority.get(field) is False for field in ("capital_changed", "risk_limits_changed", "broker_authority_changed", "paper_scope_expanded", "live_authority_changed"))
        and artifact.get("investment_decision") is False and artifact.get("risk_approval") is False
        and artifact.get("execution_authorization") is False and artifact.get("paper_expansion_permitted") is False
        and artifact.get("live_effect") == "none" and artifact.get("capital_effect") == "none"
        and frozen_at is not None and created_at is not None and frozen_at >= created_at
    )
    if expected_release_id is not None:
        valid = valid and artifact.get("release_id") == expected_release_id
    if not valid:
        raise CliError(4, "trial_operational_qa_plan_artifact_invalid", "Trial QA Plan Artifact身分、Binding或日盤範圍無效")
    return artifact, path, artifact_hash


def validate_windows_service_qa_decision_artifact(
    artifact: dict[str, Any],
    path: Path,
    artifact_hash: str,
    source: dict[str, Any],
    source_path: Path,
    source_hash: str,
    plan: dict[str, Any],
    plan_path: Path,
    plan_hash: str,
    *,
    expected_release_id: str,
    expected_target: str,
) -> tuple[dict[str, Any], Path, str]:
    required_criteria = {
        "all_required_scenarios_passed",
        "formal_runtime_identity_verified",
        "runtime_write_verified",
        "retry_idempotency_verified",
        "no_cycle_watchdog_verified",
        "independent_alert_delivery_verified",
        "day_night_cross_midnight_e2e_verified",
        "post_runtime_stopped_observation_verified",
        "legacy_automation_paused_verified",
        "regression_passed",
        "audit_passed",
    }
    if expected_target == "operational_ready":
        required_criteria.add("real_market_canary_verified")
    plan_scenarios = plan.get("plan_snapshot", {}).get("scenarios", [])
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
    source_scenarios = source.get("scenario_results")
    source_scenarios_valid = isinstance(source_scenarios, list)
    source_ids = [
        item.get("scenario_id")
        for item in source_scenarios
        if isinstance(item, dict)
    ] if isinstance(source_scenarios, list) else []
    source_scenarios_valid = (
        source_scenarios_valid
        and len(source_ids) == len(source_scenarios)
        and len(source_ids) == len(set(source_ids))
        and set(source_ids) == set(expected_scenarios)
    )
    normalized_scenarios: list[dict[str, Any]] = []
    normalized_evidence: list[dict[str, str]] = []
    native_receipts: list[dict[str, Any]] = []
    service_canary_valid = expected_target != "operational_ready"
    frozen_at = parse_time(str(plan.get("frozen_at", "")), "QA Plan凍結時間")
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
            normalized_items: list[dict[str, str]] = []
            for reference in evidence_items:
                try:
                    evidence_path, document, evidence_hash = qa_reference(
                        reference,
                        f"Windows Service Operational QA情境 {scenario_id} Evidence",
                        strict_native_utf8=True,
                    )
                    if qa_evidence_timestamp(document, f"Windows Service Operational QA情境 {scenario_id} Evidence") <= frozen_at:
                        raise CliError(4, "operational_qa_evidence_time_invalid", "Windows Service QA Evidence必須晚於Frozen Plan")
                    evidence_type = reference.get("type")
                    if not isinstance(evidence_type, str) or not evidence_type:
                        raise CliError(4, "operational_qa_reference_invalid", "Windows Service QA Evidence type無效")
                    normalized = {
                        "type": evidence_type,
                        "path": relative_repo_path(evidence_path),
                        "sha256": evidence_hash,
                    }
                    normalized_items.append(normalized)
                    normalized_evidence.append(normalized)
                    if scenario_id == "formal-service-same-identity-runtime-smoke":
                        if evidence_type == "windows_service_runtime_receipt":
                            native_receipts.append(document)
                        elif evidence_type.startswith("automation"):
                            raise CliError(4, "operational_qa_windows_service_runtime_receipt_invalid", "Automation Receipt不得冒充Windows Service Runtime Receipt")
                    if scenario_id in expected_scenarios and expected_scenarios[scenario_id] == "real_market_canary":
                        service_canary_valid = (
                            evidence_type == "windows_service_canary"
                            and document.get("windows_service_canary_schema_version") == 1
                            and document.get("release_id") == expected_release_id
                            and document.get("qa_plan_id") == plan.get("qa_plan_id")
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
                    "evidence": normalized_items,
                    "evidence_errors": [],
                }
            )
    try:
        native_receipt_valid = (
            len(native_receipts) == 1
            and validate_windows_service_runtime_receipt(
                native_receipts[0],
                plan=plan,
                plan_path=plan_path,
                plan_hash=plan_hash,
            )
        )
    except CliError:
        native_receipt_valid = False
    scenarios_valid = (
        source_scenarios_valid
        and bool(normalized_scenarios)
        and artifact.get("scenario_results") == normalized_scenarios
        and native_receipt_valid
        and service_canary_valid
    )
    exit_criteria = artifact.get("exit_criteria") if isinstance(artifact.get("exit_criteria"), dict) else {}
    source_decision = source.get("decision") if isinstance(source.get("decision"), dict) else {}
    expected_plan_reference = {
        "path": relative_repo_path(plan_path),
        "sha256": plan_hash,
        "qa_plan_id": plan.get("qa_plan_id"),
    }
    expected_evidence = [
        {
            "type": "operational_qa_result",
            "path": relative_repo_path(source_path),
            "sha256": source_hash,
        },
        *normalized_evidence,
    ]
    expected_id = "operational-qa-decision-" + digest_bytes(
        f"{plan_hash}|{source_hash}|{expected_target}".encode("utf-8")
    )[:20]
    try:
        created_at = parse_time(str(artifact.get("created_at", "")), "QA Decision建立時間")
    except CliError:
        created_at = None
    valid = (
        artifact.get("operational_qa_decision_artifact_schema_version") == 2
        and artifact.get("qa_decision_id") == expected_id
        and path.name == f"{expected_id}.json"
        and artifact.get("qa_result_id") == source.get("qa_result_id")
        and source.get("operational_qa_result_schema_version") == 2
        and source.get("target") == expected_target
        and source.get("release_id") == expected_release_id
        and source.get("qa_owner") == plan.get("qa_owner")
        and source.get("plan") == {"path": relative_repo_path(plan_path), "sha256": plan_hash}
        and source.get("exit_criteria") == exit_criteria
        and source.get("created_at") == artifact.get("created_at")
        and source_decision.get("result") == "passed"
        and source_decision.get("blocking_defects") == artifact.get("blocking_defects")
        and source_decision.get("can_enter_canary") is True
        and source_decision.get("can_be_operational_ready") is (expected_target == "operational_ready")
        and artifact.get("target") == expected_target
        and artifact.get("result") == "passed"
        and artifact.get("release_id") == expected_release_id
        and artifact.get("qa_owner") == plan.get("qa_owner")
        and artifact.get("plan") == expected_plan_reference
        and artifact.get("source_result") == {"path": relative_repo_path(source_path), "sha256": source_hash}
        and created_at is not None
        and created_at >= frozen_at
        and scenarios_valid
        and all(exit_criteria.get(name) is True for name in required_criteria)
        and artifact.get("can_enter_canary") is True
        and artifact.get("can_be_operational_ready") is (expected_target == "operational_ready")
        and artifact.get("evidence") == expected_evidence
        and artifact.get("investment_decision") is False
        and artifact.get("risk_approval") is False
        and artifact.get("execution_authorization") is False
        and artifact.get("paper_expansion_permitted") is False
        and artifact.get("live_effect") == "none"
        and artifact.get("capital_effect") == "none"
    )
    if not valid:
        raise CliError(5, "operational_qa_decision_rejected", "Windows Service QA Decision不是有效的schema 2獨立passed證據")
    return artifact, path, artifact_hash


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
    artifact, _, artifact_hash = load_document_snapshot(
        path, "Operational QA Decision Artifact"
    )
    if not isinstance(artifact, dict):
        raise CliError(4, "operational_qa_decision_invalid", "QA Decision格式無效")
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
    if plan.get("control_plane",{}).get("kind")=="qualified_single_day_paper_trial":
        report_path=Path(__file__).resolve().parents[2]/"report/bin/report.py"
        spec=importlib.util.spec_from_file_location("native_trial_report_validation",report_path)
        report_module=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(report_module)
        report_module.ROOT=ROOT
        report_module.OPERATIONAL_QA_PLAN_ROOT=OPERATIONAL_QA_PLAN_ROOT
        report_module.OPERATIONAL_QA_DECISION_ROOT=OPERATIONAL_QA_DECISION_ROOT
        try:
            return report_module.validate_operational_qa_decision_artifact(path,expected_release_id=expected_release_id,expected_target=expected_target,require_passed=True)
        except report_module.CliError as exc:
            raise CliError(5,"trial_native_qa_decision_rejected",str(exc)) from exc
    if (
        isinstance(plan.get("control_plane"), dict)
        and plan["control_plane"].get("kind") == "windows_service"
    ):
        return validate_windows_service_qa_decision_artifact(
            artifact,
            path,
            artifact_hash,
            source,
            source_path,
            source_hash,
            plan,
            plan_path,
            plan_hash,
            expected_release_id=expected_release_id,
            expected_target=expected_target,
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
        "post_runtime_paused_observation_verified",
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
    formal_runtime_artifacts: list[tuple[dict[str, Any], dict[str, str]]] = []
    post_runtime_paused_observations: list[
        tuple[dict[str, Any], dict[str, str]]
    ] = []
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
                        strict_native_utf8=(
                            scenario_id == FORMAL_RUNTIME_SCENARIO_ID
                        ),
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
                    if scenario_id == FORMAL_RUNTIME_SCENARIO_ID:
                        if reference.get("type") == "ops_qa_runtime_smoke":
                            formal_runtime_artifacts.append(
                                (document, normalized_reference)
                            )
                        elif (
                            reference.get("type")
                            == "automation_config_inspection"
                        ):
                            post_runtime_paused_observations.append(
                                (document, normalized_reference)
                            )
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
    formal_runtime_evidence_valid = False
    if (
        len(formal_runtime_artifacts) == 1
        and len(post_runtime_paused_observations) == 1
    ):
        runtime_artifact, runtime_reference = formal_runtime_artifacts[0]
        post_observation, _ = post_runtime_paused_observations[0]
        runtime_identity = (
            runtime_artifact.get("runtime_identity")
            if isinstance(runtime_artifact.get("runtime_identity"), dict)
            else {}
        )
        runtime_lineage = (
            runtime_identity.get("configuration_transition_lineage")
            if isinstance(
                runtime_identity.get("configuration_transition_lineage"), dict
            )
            else {}
        )
        runtime_pre_observation = (
            runtime_identity.get("pre_trigger_configuration_observation")
            if isinstance(
                runtime_identity.get("pre_trigger_configuration_observation"),
                dict,
            )
            else {}
        )
        post_configuration = (
            post_observation.get("configuration")
            if isinstance(post_observation.get("configuration"), dict)
            else {}
        )
        post_checks = post_observation.get("checks")
        post_checks_by_rule = {
            item.get("rule"): item
            for item in post_checks
            if isinstance(item, dict) and isinstance(item.get("rule"), str)
        } if isinstance(post_checks, list) else {}
        post_definition_registry_check = post_checks_by_rule.get(
            "definition_sha256_matches_registry", {}
        )
        plan_bindings = plan.get("bindings")
        pre_observation_reference = (
            plan_bindings.get("automation_config_observation")
            if isinstance(plan_bindings, dict)
            else None
        )
        definition_reference = (
            plan_bindings.get("automation_definition")
            if isinstance(plan_bindings, dict)
            else None
        )
        try:
            _, runtime_definition, _ = qa_reference(
                definition_reference,
                "Final QA Runtime Automation Definition",
            )
            runtime_automation = runtime_definition.get("automation")
            runtime_created_at = qa_evidence_timestamp(
                runtime_artifact,
                "Ops QA Runtime Smoke",
            )
            runtime_captured_at = parse_time(
                str(runtime_identity.get("captured_at", "")),
                "Ops QA Runtime Identity captured_at",
            )
            post_observed_at = qa_evidence_timestamp(
                post_observation,
                "Post-runtime PAUSED Automation Observation",
            )
        except CliError:
            runtime_automation = None
            runtime_created_at = None
            runtime_captured_at = None
            post_observed_at = None
        runtime_checks = runtime_identity.get("checks")
        expected_plan_reference = {
            "path": relative_repo_path(plan_path),
            "sha256": plan_hash,
            "qa_plan_id": plan.get("qa_plan_id"),
        }
        formal_runtime_evidence_valid = (
            runtime_artifact.get("ops_qa_runtime_smoke_artifact_schema_version")
            == 2
            and runtime_artifact.get("release_id") == expected_release_id
            and runtime_artifact.get("qa_plan") == expected_plan_reference
            and runtime_artifact.get("decision") == "passed"
            and runtime_artifact.get("decision_scope")
            == "runtime_smoke_scenario_only"
            and runtime_artifact.get("final_operational_qa_gate")
            == "pending_post_runtime_paused_observation"
            and runtime_artifact.get("final_operational_qa_gate_passed") is False
            and runtime_artifact.get("canary_eligible") is False
            and isinstance(runtime_automation, dict)
            and runtime_artifact.get("automation_id")
            == runtime_automation.get("id")
            and runtime_identity.get("formal_runtime_identity_verified") is True
            and runtime_identity.get("automation_id") == runtime_automation.get("id")
            and runtime_identity.get("qa_plan") == expected_plan_reference
            and runtime_identity.get(
                "normalized_automation_definition_sha256"
            )
            == normalized_automation_definition_hash(runtime_automation)
            and runtime_identity.get(
                "post_runtime_paused_observation_required"
            )
            is True
            and runtime_identity.get(
                "post_runtime_paused_observation_verified"
            )
            is False
            and isinstance(runtime_checks, dict)
            and runtime_checks
            and runtime_checks.get("authoritative_freeze_timeline") is True
            and runtime_checks.get("runtime_transition_lineage") is True
            and all(value is True for value in runtime_checks.values())
            and runtime_pre_observation.get("path")
            == (
                pre_observation_reference.get("path")
                if isinstance(pre_observation_reference, dict)
                else None
            )
            and runtime_pre_observation.get("sha256")
            == (
                pre_observation_reference.get("sha256")
                if isinstance(pre_observation_reference, dict)
                else None
            )
            and runtime_pre_observation.get("configuration_sha256")
            == runtime_lineage.get("pre_trigger_exact_sha256")
            and runtime_pre_observation.get("configuration_definition_sha256")
            == runtime_lineage.get("normalized_definition_sha256")
            and runtime_pre_observation.get("transition_lineage_sha256")
            == runtime_lineage.get("transition_lineage_sha256")
            and runtime_lineage.get("binding_mode")
            == "runtime_transition_lineage"
            and runtime_lineage.get("pre_trigger_status") == "PAUSED"
            and runtime_lineage.get("current_status") == "ACTIVE"
            and runtime_lineage.get("current_exact_sha256")
            != runtime_lineage.get("pre_trigger_exact_sha256")
            and runtime_lineage.get("allowed_dynamic_fields")
            == ["status", "updated_at"]
            and runtime_lineage.get("post_runtime_required_status") == "PAUSED"
            and runtime_lineage.get(
                "post_runtime_paused_observation_required"
            )
            is True
            and post_observation.get(
                "automation_control_plane_observation_schema_version"
            )
            == 1
            and post_observation.get("automation_id")
            == runtime_automation.get("id")
            and post_observation.get("automation_definition")
            == definition_reference
            and post_observation.get("configuration_verified") is True
            and post_observation.get("runtime_verified") is False
            and post_configuration.get("status") == "PAUSED"
            and post_configuration.get("definition_sha256")
            == runtime_lineage.get("normalized_definition_sha256")
            and post_configuration.get("transition_lineage_sha256")
            == runtime_lineage.get("transition_lineage_sha256")
            and post_configuration.get("transition_lineage_dynamic_fields")
            == ["status", "updated_at"]
            and isinstance(post_configuration.get("sha256"), str)
            and bool(SHA256_RE.fullmatch(post_configuration["sha256"]))
            and post_configuration.get("sha256")
            != runtime_lineage.get("pre_trigger_exact_sha256")
            and post_configuration.get("sha256")
            != runtime_lineage.get("current_exact_sha256")
            and post_definition_registry_check.get("passed") is True
            and post_definition_registry_check.get("actual")
            == post_configuration.get("definition_sha256")
            and post_definition_registry_check.get("limit")
            == post_configuration.get("definition_sha256")
            and post_observation.get("new_risk_permitted") is False
            and runtime_created_at is not None
            and runtime_captured_at is not None
            and post_observed_at is not None
            and runtime_captured_at <= runtime_created_at < post_observed_at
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
        and formal_runtime_evidence_valid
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
    return artifact, path, artifact_hash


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
    paper_entry_row = connection.execute(
        """
        SELECT payload_json FROM runtime_events
        WHERE release_id=? AND event_type='release.experimental_paper_activated'
        ORDER BY event_sequence DESC LIMIT 1
        """,
        (release_id,),
    ).fetchone()
    paper_entry_active = paper_entry_row is not None
    if paper_entry_active:
        reference: dict[str, Any] = {}
        try:
            payload = json.loads(paper_entry_row["payload_json"])
            reference = payload.get("experimental_paper_entry", {})
            entry_path, _, entry_hash = validate_experimental_paper_entry(
                reference.get("path"), expected_release_id=release_id
            )
            entry_valid = (
                reference.get("path") == relative_repo_path(entry_path)
                and reference.get("sha256") == entry_hash
            )
        except (CliError, json.JSONDecodeError, AttributeError):
            entry_hash = None
            entry_valid = False
        if not entry_valid:
            drift.append(
                {
                    "binding_name": "experimental_paper_entry",
                    "path": reference.get("path") if isinstance(reference, dict) else None,
                    "expected_sha256": reference.get("sha256") if isinstance(reference, dict) else None,
                    "actual_sha256": entry_hash,
                    "status": "invalid_or_drifted",
                }
            )
    qa_plan_required = not paper_entry_active and (
        release["state"] in {"frozen", "canary", "operational_ready"}
        or (release["state"] == "retired" and was_frozen is not None)
    )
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
    if not paper_entry_active and release["state"] in {"canary", "operational_ready"}:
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


def validate_trial_release_files(manifest: dict[str, Any], bindings: list[dict[str, str]]) -> dict[str, Any]:
    """Validate the frozen Trial files without requiring an installed Release."""
    release_id = manifest["release_id"]
    control_plane = manifest.get("control_plane", {})
    rows = {row["binding_name"]: row for row in bindings}
    from tools.ops.lib.paper_trial_candidate import TRIAL_BINDING_PATHS
    expected_paths = dict(TRIAL_BINDING_PATHS)
    if "runtime_context" in rows or control_plane.get("native_trial_qa_schema_version") == 1:
        expected_paths["runtime_context"] = "workspace/automation/runtime-control/contexts/" + release_id + ".json"
    if set(rows) != set(expected_paths):
        raise CliError(4, "release_semantic_cross_binding_invalid", "Qualified Trial Release必要Binding集合不一致")
    documents: dict[str, Any] = {}
    checks: list[dict[str, Any]] = []
    for name, expected_path in expected_paths.items():
        row = rows[name]
        if row["path"] != expected_path:
            raise CliError(4, "release_semantic_cross_binding_invalid", f"Qualified Trial Binding {name}路徑不一致")
        path = repository_path(expected_path, f"Qualified Trial Binding {name}")
        if digest(path) != row["sha256"]:
            raise CliError(4, "release_semantic_cross_binding_invalid", f"Qualified Trial Binding {name} SHA-256漂移")
        if path.suffix.lower() in {".yaml", ".yml", ".json"}:
            documents[name] = load_document(path, f"Qualified Trial Binding {name}")
        checks.append({"rule": f"release_binding_sha256:{name}", "passed": True})
    contract = documents["queue_contract"]
    definition = documents["trial_definition"]
    plan = documents["trial_day_plan"]
    scope = documents["operating_scope"]
    risk_policy = documents["trial_risk_policy"]
    trial_context = documents.get("runtime_context")
    if trial_context is not None:
        if not isinstance(trial_context,dict) or trial_context.get("trial_context_schema_version") != 1 or trial_context.get("operational_release_id") != release_id or trial_context.get("exact_image_digest") != manifest.get("runtime",{}).get("exact_image_digest") or trial_context.get("maximum_total_contracts") != 1 or trial_context.get("maximum_planned_loss_twd",0) <= 0 or trial_context.get("maximum_planned_loss_twd",0) > (4000 if trial_context.get("eligible_strategy_stage")=="provisional_paper" else 6000):
            raise CliError(4,"release_trial_context_invalid","Trial release and exact Context disagree")
        for key in ("qualification_reference","paper_signal_config_reference"):
            qa_reference(trial_context.get(key),"Trial "+key)
        checks.append({"rule":"trial_exact_context_bound","passed":True})
    valid = (
        isinstance(contract, dict)
        and contract.get("status") == "disabled_pending_full_operational_release"
        and contract.get("scope", {}).get("product") == "TMF"
        and contract.get("scope", {}).get("session") == "day"
        and contract.get("scope", {}).get("simulation") is True
        and contract.get("scope", {}).get("live_effect") == "none"
        and contract.get("scope", {}).get("maximum_total_contracts") == 1
        and contract.get("scope", {}).get("absolute_maximum_planned_loss_twd") == 6000
        and contract.get("activation", {}).get("automation_initial_state") == "PAUSED"
        and contract.get("activation", {}).get("full_operational_release_required") is True
        and contract.get("activation", {}).get("independent_operational_qa_required") is True
        and isinstance(definition, dict)
        and definition.get("status") == "disabled_pending_full_operational_release"
        and definition.get("automation", {}).get("initial_state") == "PAUSED"
        and definition.get("runtime", {}).get("maximum_contracts") == 1
        and definition.get("runtime", {}).get("maximum_planned_loss_twd") == 6000
        and isinstance(plan, dict)
        and plan.get("paper_day_plan_schema_version") == 1
        and plan.get("plan_id") == "qualified-single-day-paper-trial"
        and plan.get("strategy", {}).get("selection_mode") == "trial_context"
        and plan.get("limits", {}).get("maximum_total_contracts") == 1
        and plan.get("limits", {}).get("maximum_planned_loss_twd") == 6000
        and plan.get("operation", {}).get("duration") == "single_trading_day_then_paused"
        and plan.get("operation", {}).get("safe_day_keeps_future_schedules_active") is False
        and isinstance(scope, dict)
        and scope.get("authority", {}).get("simulation") is True
        and scope.get("authority", {}).get("live") == "forbidden"
        and scope.get("authority", {}).get("maximum_total_contracts") == 1
        and scope.get("authority", {}).get("maximum_planned_loss_twd") == 6000
        and scope.get("authority", {}).get("automatic_activation") is False
        and isinstance(risk_policy, dict)
        and risk_policy.get("status") == "disabled_pending_full_operational_release"
        and risk_policy.get("limits", {}).get("maximum_contracts") == 1
        and risk_policy.get("limits", {}).get("maximum_planned_loss_twd") == 6000
        and manifest.get("runtime", {}).get("simulation") is True
        and manifest.get("runtime", {}).get("live_effect") == "none"
        and re.fullmatch(r"[^\s@]+@sha256:[0-9a-f]{64}", str(manifest.get("runtime", {}).get("exact_image_digest", ""))) is not None
    )
    if not valid:
        raise CliError(4, "release_semantic_cross_binding_invalid", "Qualified Trial Release語意Binding不一致")
    checks.append({"rule": "qualified_single_day_trial_scope", "passed": True})
    return {
        "required": True,
        "schema_version": 1,
        "status": "verified",
        "passed": True,
        "control_plane": "qualified_single_day_paper_trial",
        "checks": checks,
    }


def validate_release_semantic_cross_bindings(
    connection: sqlite3.Connection,
    release_id: str,
) -> dict[str, Any]:
    """Validate an opt-in Release semantic graph without changing historical releases."""
    release = get_release(connection, release_id)
    manifest_path = repository_path(release["manifest_path"], "Release Manifest")
    manifest, _, manifest_hash = load_document_snapshot(
        manifest_path, "Release Manifest"
    )
    if not isinstance(manifest, dict):
        raise CliError(4, "release_semantic_cross_binding_invalid", "Release Manifest格式無效")
    manifest_schema_version = manifest.get("operational_release_manifest_schema_version")
    if manifest_hash != release["manifest_sha256"]:
        raise CliError(
            4,
            "release_semantic_cross_binding_invalid",
            "Release Manifest SHA-256漂移",
        )
    gate = manifest.get("semantic_cross_binding_validation")
    if type(manifest_schema_version) is int and manifest_schema_version == 1:
        return {
            "required": False,
            "schema_version": 1,
            "status": "not_required_for_historical_manifest_schema_1",
            "passed": True,
            "checks": [],
        }
    if (
        type(manifest_schema_version) is not int
        or manifest_schema_version != 2
        or not isinstance(gate, dict)
        or type(gate.get("schema_version")) is not int
        or gate.get("schema_version") != 1
        or gate.get("required") is not True
    ):
        raise CliError(
            4,
            "release_semantic_cross_binding_invalid",
            "Release Semantic Cross-binding Gate設定無效",
        )

    if manifest.get("control_plane") == {"kind": "daily_paper_roster"}:
        from tools.ops.lib.daily_release import DAILY_BINDINGS
        rows = {row["binding_name"]: dict(row) for row in connection.execute("SELECT * FROM release_bindings WHERE release_id=?", (release_id,))}
        if set(rows) != set(DAILY_BINDINGS):
            raise CliError(4,"daily_release_bindings_invalid","Daily platform release must bind only its fixed execution policies")
        for name,path in DAILY_BINDINGS.items():
            if rows[name]["path"]!=path or digest(ROOT/path)!=rows[name]["sha256"]:
                raise CliError(4,"daily_release_bindings_invalid","Daily platform binding drift")
        runtime=manifest.get("runtime",{})
        plan=load_document(ROOT/DAILY_BINDINGS["day_plan"],"Daily plan")
        if runtime.get("simulation") is not True or runtime.get("live_effect")!="none" or plan.get("paper_day_plan_schema_version")!=2 or plan.get("limits",{}).get("maximum_total_contracts")!=1 or plan.get("limits",{}).get("maximum_planned_loss_twd")!=4000:
            raise CliError(4,"daily_release_scope_invalid","Daily platform exceeds its frozen scope")
        return {"passed":True,"required":True,"schema_version":1,"control_plane":"daily_paper_roster","checks":[{"rule":"fixed_platform_bindings","passed":True}]}

    if manifest.get("control_plane") == {"kind": "portfolio_paper"}:
        from tools.ops.lib.daily_release import BINDINGS
        rows = {row["binding_name"]: dict(row) for row in connection.execute("SELECT * FROM release_bindings WHERE release_id=?", (release_id,))}
        if set(rows) != set(BINDINGS):
            raise CliError(4,"portfolio_release_bindings_invalid","Portfolio Paper release differs from its fixed policies")
        for name,path in BINDINGS.items():
            if rows[name]["path"]!=path or digest(ROOT/path)!=rows[name]["sha256"]:
                raise CliError(4,"portfolio_release_bindings_invalid","Portfolio Paper binding drift")
        runtime=manifest.get("runtime",{})
        plan=load_document(ROOT/BINDINGS["day_plan"],"Portfolio day plan")
        portfolio=manifest.get("portfolio") if isinstance(manifest.get("portfolio"),dict) else {}
        if runtime.get("simulation") is not True or runtime.get("live_effect")!="none" or plan.get("paper_day_plan_schema_version")!=2 or plan.get("limits",{}).get("maximum_total_contracts")!=1 or plan.get("limits",{}).get("maximum_planned_loss_twd")!=4000 or set(portfolio)!={"program_context","daily_context","strategy_contexts"}:
            raise CliError(4,"portfolio_release_scope_invalid","Portfolio Paper release exceeds or omits its frozen scope")
        program_ref=parse_artifact_reference(portfolio["program_context"])
        program_path=repository_path(program_ref.path,"Portfolio program Context")
        if digest(program_path)!=program_ref.sha256:
            raise CliError(4,"portfolio_release_scope_invalid","Portfolio program Context drift")
        program=load_document(program_path,"Portfolio program Context")
        daily_ref=parse_artifact_reference(portfolio["daily_context"])
        daily_path=repository_path(daily_ref.path,"Portfolio daily selection Context")
        daily_context=load_document(daily_path,"Portfolio daily selection Context")
        if digest(daily_path)!=daily_ref.sha256 or not isinstance(daily_context,dict) or daily_context.get("daily_context_schema_version")!=1 or daily_context.get("operational_release_id")!=release_id or daily_context.get("exact_image_digest")!=runtime.get("exact_image_digest"):
            raise CliError(4,"portfolio_release_scope_invalid","Portfolio daily selection Context is invalid")
        strategy_refs=portfolio["strategy_contexts"]
        if (not isinstance(program,dict) or program.get("portfolio_program_context_schema_version")!=1
                or program.get("operational_release_id")!=release_id or program.get("exact_image_digest")!=runtime.get("exact_image_digest")
                or program.get("mode")!="paper" or program.get("status")!="active" or program.get("broker_orders") is not True
                or program.get("automation_initial_state")!="ACTIVE" or program.get("live_effect")!="none"
                or not isinstance(strategy_refs,list) or not 1<=len(strategy_refs)<=7 or program.get("strategy_contexts")!=strategy_refs):
            raise CliError(4,"portfolio_release_scope_invalid","Portfolio program Context is invalid")
        for reference in strategy_refs:
            parsed=parse_artifact_reference(reference)
            path=repository_path(parsed.path,"Portfolio strategy Context")
            value=load_document(path,"Portfolio strategy Context")
            if digest(path)!=parsed.sha256 or not isinstance(value,dict) or value.get("portfolio_runtime_context_schema_version")!=1 or value.get("operational_release_id")!=release_id or value.get("mode")!="paper" or value.get("status")!="active" or value.get("broker_orders") is not True or value.get("live_effect")!="none":
                raise CliError(4,"portfolio_release_scope_invalid","Portfolio strategy Context is invalid")
        return {"passed":True,"required":True,"schema_version":1,"control_plane":"portfolio_paper","checks":[{"rule":"fixed_platform_bindings","passed":True},{"rule":"active_portfolio_program","passed":True}]}

    if manifest.get("control_plane") == {"kind": "windows_service"}:
        rows = {
            row["binding_name"]: dict(row)
            for row in connection.execute(
                "SELECT * FROM release_bindings WHERE release_id=?", (release_id,)
            ).fetchall()
        }
        missing = WINDOWS_SERVICE_QA_REQUIRED_BINDINGS - set(rows)
        if missing:
            raise CliError(4, "release_semantic_cross_binding_invalid", "Windows Service Release缺少必要Binding")
        checks: list[dict[str, Any]] = []
        for name in sorted(WINDOWS_SERVICE_QA_REQUIRED_BINDINGS):
            path = repository_path(rows[name]["path"], f"Windows Service Binding {name}")
            if digest(path) != rows[name]["sha256"]:
                raise CliError(4, "release_semantic_cross_binding_invalid", f"Windows Service Binding {name} SHA-256漂移")
            checks.append({"rule": f"release_binding_sha256:{name}", "passed": True})
        service_path = repository_path(rows["service_definition"]["path"], "Windows Service Definition")
        service_definition, _, _ = load_document_snapshot(service_path, "Windows Service Definition")
        if not isinstance(service_definition, dict):
            raise CliError(4, "release_semantic_cross_binding_invalid", "Windows Service Definition格式無效")
        service_name = service_definition.get("service_name")
        if (
            service_definition.get("windows_service_definition_schema_version") != 1
            or service_definition.get("release_id") != release_id
            or not isinstance(service_name, str)
            or not service_name.strip()
            or service_definition.get("service_type") != "WIN32_OWN_PROCESS"
            or service_definition.get("account") != "NT AUTHORITY\\LocalService"
            or service_definition.get("start_type") != "Manual"
            or service_definition.get("zero_transaction_authority") is not True
        ):
            raise CliError(4, "release_semantic_cross_binding_invalid", "Windows Service身分或零交易限制無效")
        try:
            for name in ("binary", "runtime_config", "handler"):
                qa_file_reference(service_definition.get(name), f"Windows Service {name}")
        except CliError as exc:
            raise CliError(4, "release_semantic_cross_binding_invalid", exc.message) from exc
        legacy_definition_path = repository_path(
            rows["legacy_automation_definition"]["path"],
            "Legacy Automation Definition",
        )
        legacy_observation_path = repository_path(
            rows["legacy_automation_observation"]["path"],
            "Legacy Automation Observation",
        )
        legacy_definition, _, _ = load_document_snapshot(
            legacy_definition_path, "Legacy Automation Definition"
        )
        legacy_observation, _, _ = load_document_snapshot(
            legacy_observation_path, "Legacy Automation Observation"
        )
        validate_paused_legacy_automation(
            legacy_definition, legacy_observation
        )
        checks.append({"rule": "windows_service_identity_and_bundle", "passed": True})
        checks.append({"rule": "legacy_automation_paused", "passed": True})
        return {
            "required": True,
            "schema_version": 1,
            "status": "verified",
            "passed": True,
            "control_plane": "windows_service",
            "service_name": service_name,
            "checks": checks,
        }

    control_plane = manifest.get("control_plane")
    if isinstance(control_plane, dict) and control_plane.get("kind") == "qualified_single_day_paper_trial":
        rows = {
            row["binding_name"]: dict(row)
            for row in connection.execute(
                "SELECT * FROM release_bindings WHERE release_id=?", (release_id,)
            ).fetchall()
        }
        return validate_trial_release_files(manifest, list(rows.values()))

    if isinstance(control_plane, dict) and control_plane.get("kind") == "experimental_paper_hybrid":
        rows = {
            row["binding_name"]: dict(row)
            for row in connection.execute(
                "SELECT * FROM release_bindings WHERE release_id=?", (release_id,)
            ).fetchall()
        }
        expected_paths = {
            "decision": "workspace/decisions/2026-08-24-aws-codex-agent-paper-schedule.md",
            "operation_log_decision": "workspace/decisions/2026-08-26-paper-live-operation-log-and-replay.md",
            "entry_rule": "rules/experimental-paper-entry.md",
            "operating_scope": "workspace/governance/operating-scope/tmf-foreign-positioning-agent-paper-daily-1.0.0.yaml",
            "task_context": "workspace/context/tmf-agent-paper-daily-1.0.0.yaml",
            "automation_contract": "workspace/automation/contracts/tmf-foreign-positioning-agent-paper-daily-1.0.0.yaml",
            "premarket_definition": "workspace/automation/definitions/agent-paper-premarket.yaml",
            "intraday_definition": "workspace/automation/definitions/agent-paper-intraday.yaml",
            "day_plan": "workspace/automation/definitions/tmf-agent-paper-day-plan-2.0.0.yaml",
            "strategy_definition": "strategies/library/tmf-foreign-options-agreement-only/0.1.0.yaml",
            "strategy_state": "strategies/state/tmf-foreign-options-agreement-only/0.1.0.json",
            "risk_policy": "rules/risk-policy-1.3.0.yaml",
            "broker_policy": "rules/paper-broker-policy-tmf-1.2.0.yaml",
            "tool_registry": "tools/REGISTRY.yaml",
            "tool.ops": "tools/ops/bin/ops.py",
        }
        if set(expected_paths) != set(rows):
            raise CliError(4, "release_semantic_cross_binding_invalid", "Experimental Paper Release必要Binding集合不一致")
        checks: list[dict[str, Any]] = []
        documents: dict[str, Any] = {}
        for name, expected_path in expected_paths.items():
            row = rows[name]
            if row["path"] != expected_path:
                raise CliError(4, "release_semantic_cross_binding_invalid", f"Experimental Paper Binding {name}路徑不一致")
            path = repository_path(expected_path, f"Experimental Paper Binding {name}")
            if digest(path) != row["sha256"]:
                raise CliError(4, "release_semantic_cross_binding_invalid", f"Experimental Paper Binding {name} SHA-256漂移")
            if path.suffix.lower() in {".yaml", ".yml", ".json"}:
                documents[name] = load_document(path, f"Experimental Paper Binding {name}")
            checks.append({"rule": f"release_binding_sha256:{name}", "passed": True})

        contract = documents["automation_contract"]
        scope = documents["operating_scope"]
        context = documents["task_context"]
        premarket = documents["premarket_definition"]
        intraday = documents["intraday_definition"]
        day_plan = documents["day_plan"]
        strategy_state = documents["strategy_state"]
        risk_policy = documents["risk_policy"]
        broker_policy = documents["broker_policy"]
        expected_contract = expected_paths["automation_contract"]
        expected_scope = expected_paths["operating_scope"]
        valid = (
            isinstance(contract, dict)
            and contract.get("runtime_release", {}).get("release_id") == release_id
            and contract.get("entry_rule") == expected_paths["entry_rule"]
            and contract.get("decision") == expected_paths["decision"]
            and contract.get("operation_log_decision") == expected_paths["operation_log_decision"]
            and contract.get("operating_scope") == expected_scope
            and contract.get("activation", {}).get("entry_gate") == "lightweight_experimental_paper"
            and contract.get("activation", {}).get("cloud_zero_order_rehearsal_required") is True
            and contract.get("runtime", {}).get("simulation") is True
            and contract.get("runtime", {}).get("live_effect") == "none"
            and contract.get("runtime", {}).get("maximum_contracts") == 1
            and contract.get("runtime", {}).get("maximum_planned_loss_twd") == 4000
            and contract.get("runtime", {}).get("continuous_agent_market_redecision") is False
            and isinstance(scope, dict)
            and scope.get("authority", {}).get("simulation") is True
            and scope.get("authority", {}).get("live") == "forbidden"
            and scope.get("daily_operation", {}).get("duration") == "until_human_pause_or_safety_failure"
            and scope.get("daily_operation", {}).get("cash_only_day_counts_as_complete") is True
            and scope.get("daily_operation", {}).get("safe_day_keeps_future_schedules_active") is True
            and scope.get("daily_operation", {}).get("minor_transport_or_data_failure_next_day_retry") is True
            and scope.get("daily_operation", {}).get("safety_failure_pauses_future_schedules") is True
            and isinstance(context, dict)
            and context.get("mode") == "paper"
            and context.get("live") == "forbidden"
            and context.get("maximum_total_contracts") == 1
            and context.get("maximum_planned_loss_twd") == 4000
            and context.get("decision") == expected_paths["decision"]
            and all(
                isinstance(item, dict)
                and item.get("contract") == expected_contract
                and item.get("operating_scope") == expected_scope
                and item.get("day_plan") == expected_paths["day_plan"]
                for item in (premarket, intraday)
            )
            and isinstance(day_plan, dict)
            and day_plan.get("paper_day_plan_schema_version") == 1
            and day_plan.get("plan_id") == "tmf-agent-paper-day-plan"
            and day_plan.get("version") == "2.0.0"
            and day_plan.get("timezone") == "Asia/Taipei"
            and day_plan.get("mode") == "paper"
            and day_plan.get("simulation") is True
            and day_plan.get("live_effect") == "none"
            and day_plan.get("strategy", {}).get("selection_mode") == "fixed"
            and day_plan.get("strategy", {}).get("id") == "tmf-foreign-options-agreement-only"
            and day_plan.get("strategy", {}).get("version") == "0.1.0"
            and day_plan.get("limits", {}).get("maximum_total_contracts") == 1
            and day_plan.get("limits", {}).get("maximum_planned_loss_twd") == 4000
            and day_plan.get("limits", {}).get("maximum_switches_per_day") == 0
            and isinstance(strategy_state, dict)
            and strategy_state.get("strategy_id") == "tmf-foreign-options-agreement-only"
            and strategy_state.get("version") == "0.1.0"
            and strategy_state.get("stage") == "experimental_paper"
            and isinstance(risk_policy, dict)
            and risk_policy.get("version") == "1.3.0"
            and risk_policy.get("governance", {}).get("experimental_paper_has_no_live_effect") is True
            and isinstance(broker_policy, dict)
            and broker_policy.get("status") == "active_for_experimental_paper"
            and broker_policy.get("session_control", {}).get("position_after_authorized_session_close") == 0
            and control_plane.get("scheduler") == "aws_systemd"
            and control_plane.get("agent_decisions") == "aws_isolated_codex"
            and manifest.get("runtime", {}).get("simulation") is True
            and manifest.get("runtime", {}).get("live_effect") == "none"
            and re.fullmatch(r"[^\s@]+@sha256:[0-9a-f]{64}", str(manifest.get("runtime", {}).get("exact_image_digest", ""))) is not None
        )
        if not valid:
            raise CliError(4, "release_semantic_cross_binding_invalid", "Experimental Paper Release語意Binding不一致")
        checks.append({"rule": "experimental_paper_lightweight_entry_scope", "passed": True})
        return {
            "required": True,
            "schema_version": 1,
            "status": "verified",
            "passed": True,
            "control_plane": "experimental_paper_hybrid",
            "checks": checks,
        }

    checks: list[dict[str, Any]] = []

    def require(rule: str, condition: bool, message: str) -> None:
        if not condition:
            raise CliError(
                4,
                "release_semantic_cross_binding_invalid",
                f"Release Semantic Cross-binding失敗（{rule}）：{message}",
            )
        checks.append({"rule": rule, "passed": True})

    rows = {
        row["binding_name"]: dict(row)
        for row in connection.execute(
            "SELECT * FROM release_bindings WHERE release_id=?",
            (release_id,),
        ).fetchall()
    }
    required_bindings = {
        "automation_contract",
        "automation_prompt",
        "automation_definition",
        "automation_candidate_definition_bundle",
        "tool_registry",
        *RUNTIME_TOOL_BINDING_PATHS,
    }
    require(
        "required_release_bindings",
        required_bindings.issubset(rows),
        "Release缺少Definition、Prompt、Contract、Registry、Candidate Bundle或必要Ops／Report Tool Binding",
    )

    resolved: dict[str, Path] = {}
    snapshots: dict[str, tuple[Any, bytes, str]] = {}
    for name in sorted(required_bindings):
        row = rows[name]
        path = repository_path(row["path"], f"Semantic Binding {name}")
        if name == "automation_prompt" or name in RUNTIME_TOOL_BINDING_PATHS:
            try:
                encoded = path.read_bytes()
            except OSError as exc:
                raise CliError(
                    4,
                    "release_semantic_cross_binding_invalid",
                    "Automation Prompt無法讀取",
                ) from exc
            snapshot = (None, encoded, digest_bytes(encoded))
        else:
            snapshot = load_document_snapshot(path, f"Semantic Binding {name}")
        require(
            f"release_binding_sha256:{name}",
            snapshot[2] == row["sha256"],
            f"{name} SHA-256漂移",
        )
        resolved[name] = path
        snapshots[name] = snapshot

    require(
        "runtime_tool_binding_paths",
        all(
            rows[name]["path"] == expected_path
            for name, expected_path in RUNTIME_TOOL_BINDING_PATHS.items()
        ),
        "Ops／Report Tool Binding路徑與權威Runtime元件不一致",
    )

    definition = snapshots["automation_definition"][0]
    contract = snapshots["automation_contract"][0]
    registry = snapshots["tool_registry"][0]
    candidate_bundle = snapshots["automation_candidate_definition_bundle"][0]
    require(
        "semantic_documents",
        all(isinstance(item, dict) for item in (definition, contract, registry, candidate_bundle)),
        "Semantic Binding文件格式無效",
    )
    assert isinstance(definition, dict)
    assert isinstance(contract, dict)
    assert isinstance(registry, dict)
    assert isinstance(candidate_bundle, dict)

    try:
        candidate_bundle, candidate_lookup, _, _ = load_candidate_definition_bundle(
            rows["automation_candidate_definition_bundle"]["path"],
            rows["automation_candidate_definition_bundle"]["sha256"],
            release_id,
        )
    except CliError as exc:
        raise CliError(
            4,
            "release_semantic_cross_binding_invalid",
            f"Candidate graph validation failed: {exc.error_code}: {exc.message}",
        ) from exc
    checks.append({"rule": "candidate_graph_full_loader", "passed": True})

    require(
        "definition_schema_and_release",
        definition.get("automation_definition_record_schema_version") == 1
        and definition.get("release_id") == release_id,
        "Automation Definition版本或Release不符",
    )
    definition_contract = definition.get("contract")
    definition_prompt = definition.get("prompt")
    require(
        "definition_contract_reference",
        isinstance(definition_contract, dict)
        and definition_contract.get("path") == rows["automation_contract"]["path"]
        and definition_contract.get("sha256")
        == rows["automation_contract"]["sha256"],
        "Definition→Contract path/SHA不一致",
    )
    require(
        "definition_prompt_reference",
        isinstance(definition_prompt, dict)
        and definition_prompt.get("path") == rows["automation_prompt"]["path"]
        and definition_prompt.get("sha256") == rows["automation_prompt"]["sha256"],
        "Definition→Prompt path/SHA不一致",
    )
    runtime_release = contract.get("runtime_release")
    require(
        "contract_release",
        isinstance(runtime_release, dict)
        and runtime_release.get("release_id") == release_id,
        "Contract→Release不一致",
    )

    automation = definition.get("automation")
    identity_fields = (
        "id",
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
    require(
        "definition_runtime_identity",
        isinstance(automation, dict)
        and all(automation.get(key) not in (None, "", []) for key in identity_fields),
        "Definition Runtime身分欄位不完整",
    )
    assert isinstance(automation, dict)
    automation_id = str(automation["id"])
    normalized_definition_sha256 = normalized_automation_definition_hash(automation)
    authority = definition.get("authority")
    require(
        "definition_paused_zero_transaction_authority",
        automation.get("desired_status") == "PAUSED"
        and automation.get("host_id") == "local"
        and isinstance(authority, dict)
        and authority.get("operational_qa_independent_only") is True
        and all(authority.get(key) is False for key in ZERO_TRANSACTION_AUTHORITY_FIELDS)
        and authority.get("live_effect") == "none",
        "Definition必須為PAUSED且具完整零交易權限",
    )
    formal_control_plane = definition.get("formal_control_plane")
    require(
        "definition_formal_control_plane_runtime_unverified",
        isinstance(formal_control_plane, dict)
        and formal_control_plane.get("runtime_verified") is False
        and formal_control_plane.get("exact_config_binding_mode")
        == "runtime_transition_lineage"
        and formal_control_plane.get("allowed_dynamic_config_fields")
        == ["status", "updated_at"]
        and formal_control_plane.get("normalized_automation_definition_sha256")
        == normalized_definition_sha256,
        "Definition不得冒充正式Runtime已驗證",
    )
    prompt_binding = automation.get("prompt_binding")
    require(
        "definition_prompt_contract_binding",
        isinstance(prompt_binding, dict)
        and prompt_binding.get("release_id") == release_id
        and prompt_binding.get("contract_sha256")
        == rows["automation_contract"]["sha256"]
        and prompt_binding.get("prompt_sha256") == rows["automation_prompt"]["sha256"],
        "Definition內部Prompt／Contract Binding不一致",
    )

    automations = registry.get("automations")
    registry_matches = []
    if isinstance(automations, dict):
        registry_matches = [
            item
            for item in automations.values()
            if isinstance(item, dict) and item.get("id") == automation_id
        ]
    require(
        "registry_unique_automation",
        len(registry_matches) == 1,
        "Registry沒有唯一Automation ID",
    )
    registry_entry = registry_matches[0]
    registry_references = {
        "contract": rows["automation_contract"]["path"],
        "contract_sha256": rows["automation_contract"]["sha256"],
        "prompt": rows["automation_prompt"]["path"],
        "prompt_sha256": rows["automation_prompt"]["sha256"],
        "versioned_definition": rows["automation_definition"]["path"],
        "versioned_definition_sha256": rows["automation_definition"]["sha256"],
        "candidate_definition_bundle": rows[
            "automation_candidate_definition_bundle"
        ]["path"],
        "candidate_definition_bundle_sha256": rows[
            "automation_candidate_definition_bundle"
        ]["sha256"],
    }
    require(
        "registry_references",
        all(registry_entry.get(key) == value for key, value in registry_references.items()),
        "Registry→Contract／Prompt／Definition／Candidate Bundle path/SHA不一致",
    )
    registry_identity = {
        "name": automation["name"],
        "kind": automation["kind"],
        "rrule": automation["rrule"],
        "timezone": automation["timezone"],
        "model": automation["model"],
        "reasoning_effort": automation["reasoning_effort"],
        "notification_policy": automation["notification_policy"],
        "project_id": automation["project_id"],
        "host_id": automation["host_id"],
        "execution_environment": automation["execution_environment"],
        "target_type": automation["target_type"],
        "cwd": automation["cwd"],
        "handler": automation["handler"],
        "sandbox": automation["sandbox"],
        "windows_sandbox": automation["windows_sandbox"],
        "approval_policy": automation["approval_policy"],
    }
    require(
        "registry_runtime_identity",
        all(registry_entry.get(key) == value for key, value in registry_identity.items()),
        "Registry Runtime身分與Definition不一致",
    )
    require(
        "registry_immutable_release_intent",
        registry_entry.get("release_lifecycle_intent")
        == "freeze_then_independent_operational_qa"
        and registry_entry.get("desired_control_plane_status") == "PAUSED"
        and registry_entry.get("zero_transaction_only") is True
        and registry_entry.get("new_risk_permitted") is False
        and registry_entry.get("runtime_verified") is False
        and registry_entry.get("exact_config_binding_mode")
        == "runtime_transition_lineage"
        and registry_entry.get("allowed_dynamic_config_fields")
        == ["status", "updated_at"]
        and registry_entry.get("normalized_automation_definition_sha256")
        == normalized_definition_sha256
        and registry_entry.get("live_effect") == "none",
        "Registry缺少不可變Release生命週期與零交易意圖",
    )

    bundle_contract = candidate_bundle.get("contract")
    require(
        "candidate_bundle_contract",
        candidate_bundle.get("automation_candidate_definition_bundle_schema_version")
        in {1, 2}
        and candidate_bundle.get("target_release_fragment") == release_id
        and isinstance(bundle_contract, dict)
        and bundle_contract.get("path") == rows["automation_contract"]["path"]
        and bundle_contract.get("sha256") == rows["automation_contract"]["sha256"]
        and candidate_bundle.get("configuration_verified") is False
        and candidate_bundle.get("runtime_identity_verified") is False
        and candidate_bundle.get("live_effect") == "none",
        "Candidate Bundle→Release／Contract不一致",
    )
    entries = candidate_bundle.get("entries")
    candidate_matches = []
    if isinstance(entries, list):
        candidate_matches = [
            item
            for item in entries
            if isinstance(item, dict) and item.get("automation_id") == automation_id
        ]
    require(
        "candidate_bundle_unique_automation",
        len(candidate_matches) == 1,
        "Candidate Bundle沒有唯一Automation ID",
    )
    candidate = candidate_matches[0]
    candidate_definition = candidate.get("definition")
    candidate_prompt = candidate.get("prompt")
    require(
        "candidate_bundle_definition_reference",
        candidate.get("source_type") == "versioned_definition"
        and isinstance(candidate_definition, dict)
        and candidate_definition.get("path") == rows["automation_definition"]["path"]
        and candidate_definition.get("sha256") == rows["automation_definition"]["sha256"],
        "Candidate Bundle→Definition path/SHA不一致",
    )
    require(
        "candidate_bundle_prompt_reference",
        isinstance(candidate_prompt, dict)
        and candidate_prompt.get("path") == rows["automation_prompt"]["path"]
        and candidate_prompt.get("sha256") == rows["automation_prompt"]["sha256"]
        and candidate.get("candidate_prompt_sha256")
        == rows["automation_prompt"]["sha256"],
        "Candidate Bundle→Prompt path/SHA不一致",
    )
    expected_candidate_identity = {
        "automation_id": automation_id,
        **{key: automation[key] for key in identity_fields if key != "id"},
        "prompt_sha256": rows["automation_prompt"]["sha256"],
    }
    require(
        "candidate_bundle_runtime_identity",
        candidate.get("candidate_identity") == expected_candidate_identity
        and candidate.get("candidate_definition_sha256")
        == candidate_definition_hash(expected_candidate_identity)
        and candidate.get("configuration_verified") is False
        and candidate.get("runtime_identity_verified") is False
        and candidate.get("exact_config_binding_mode")
        == "runtime_transition_lineage"
        and candidate.get("allowed_dynamic_config_fields")
        == ["status", "updated_at"]
        and candidate.get("normalized_automation_definition_sha256")
        == normalized_definition_sha256,
        "Candidate Bundle Runtime身分或Digest與Definition不一致",
    )
    control_plane = manifest.get("control_plane")
    if isinstance(control_plane, dict) and control_plane.get("kind") == "codex_automation_composite":
        business_ids = control_plane.get("candidate_automation_ids")
        require(
            "candidate_graph_composite_identity",
            control_plane.get("qa_runtime_automation_id") == automation_id
            and isinstance(business_ids, list)
            and len(business_ids) == 2
            and len(set(business_ids)) == 2
            and set(candidate_lookup) >= {automation_id, *business_ids}
            and {
                item.get("automation_id")
                for item in candidate_bundle.get("entries", [])
                if isinstance(item, dict)
            }
            == {automation_id, *business_ids},
            "Composite Release must bind exactly one QA and both Paper candidates",
        )
        qa_entry = candidate_lookup.get(automation_id)
        business_entries = [candidate_lookup.get(item) for item in business_ids]
        require(
            "candidate_graph_composite_authority_profiles",
            isinstance(qa_entry, dict)
            and qa_entry.get("candidate_kind") == "zero_transaction_qa"
            and all(
                isinstance(item, dict)
                and item.get("candidate_kind") == "bounded_paper_decision"
                for item in business_entries
            )
            and {item.get("role") for item in business_entries if isinstance(item, dict)}
            == {"business_candidate_premarket", "business_candidate_intraday"},
            "Composite Release candidate kinds or Paper roles are invalid",
        )
    return {
        "required": True,
        "schema_version": 1,
        "status": "verified",
        "passed": True,
        "automation_id": automation_id,
        "checks": checks,
    }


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


def validate_release_manifest(
    path: Path,
) -> tuple[dict[str, Any], list[dict[str, str]], str]:
    manifest, _, manifest_hash = load_document_snapshot(path, "Release Manifest")
    manifest_schema_version = (
        manifest.get("operational_release_manifest_schema_version")
        if isinstance(manifest, dict)
        else None
    )
    if (
        type(manifest_schema_version) is not int
        or manifest_schema_version not in {1, 2}
    ):
        raise CliError(4, "release_manifest_invalid", "Release Manifest版本無效")
    semantic_gate = manifest.get("semantic_cross_binding_validation")
    if manifest_schema_version == 2 and (
        not isinstance(semantic_gate, dict)
        or type(semantic_gate.get("schema_version")) is not int
        or semantic_gate.get("schema_version") != 1
        or semantic_gate.get("required") is not True
    ):
        raise CliError(
            4,
            "release_manifest_invalid",
            "Release Manifest schema 2必須啟用Semantic Cross-binding Gate",
        )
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
        try:
            encoded = resolved.read_bytes()
        except OSError as exc:
            raise CliError(
                4,
                "release_binding_invalid",
                f"Binding {name}無法讀取",
            ) from exc
        actual = digest_bytes(encoded)
        if actual != expected:
            raise CliError(4, "release_binding_hash_mismatch", f"Binding {name}雜湊不符")
        normalized.append(
            {"binding_name": name, "path": relative_repo_path(resolved), "sha256": expected}
        )
    return (
        manifest,
        sorted(normalized, key=lambda item: item["binding_name"]),
        manifest_hash,
    )


def command_release_create(args: argparse.Namespace) -> dict[str, Any]:
    manifest_path = repository_path(args.manifest, "Release Manifest")
    manifest, bindings, manifest_hash = validate_release_manifest(manifest_path)
    release_id = manifest["release_id"]
    timestamp = now()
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
        if manifest.get("operational_release_manifest_schema_version") != 2:
            raise CliError(
                4,
                "release_manifest_schema_1_historical_only",
                "新Release必須使用Manifest schema 2；schema 1僅允許既存Release完全相同的冪等重放",
            )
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
    """受控修訂尚未凍結 Release 的 Binding 或精確 Runtime 映像。

    此命令刻意不接受新增、移除或改路徑；呼叫端還必須逐一列出
    本次實際變動的 Binding 名稱。它只存在於 Draft 階段，用來把正式
    控制面的可驗證設定收據納入既有 Release，不能用來繞過 Freeze。
    """
    release_id = validate_identifier(args.release_id, "Release ID")
    manifest_path = repository_path(args.manifest, "Release Manifest")
    manifest, bindings, manifest_hash = validate_release_manifest(manifest_path)
    if manifest.get("operational_release_manifest_schema_version") != 2:
        raise CliError(
            4,
            "draft_release_amendment_schema_1_rejected",
            "Draft Binding修訂只接受Manifest schema 2；歷史schema 1僅允許完全相同的冪等重放",
        )
    if manifest["release_id"] != release_id:
        raise CliError(4, "release_manifest_release_mismatch", "Release Manifest ID不一致")
    requested = getattr(args, "allow_binding", None) or []
    allow_runtime_image = bool(getattr(args, "allow_runtime_image", False))
    previous_manifest_path_value = getattr(args, "previous_manifest", None)
    if not requested and not allow_runtime_image:
        raise CliError(4, "draft_release_amendment_scope_invalid", "必須明確指定允許修訂的Binding")
    allowed: set[str] = set()
    for binding_name in requested:
        validate_identifier(binding_name, "允許修訂的Binding名稱")
        if binding_name in allowed:
            raise CliError(4, "draft_release_amendment_scope_invalid", "允許修訂的Binding名稱重複")
        allowed.add(binding_name)

    previous_manifest: dict[str, Any] | None = None
    previous_manifest_hash: str | None = None
    if allow_runtime_image:
        if not isinstance(previous_manifest_path_value, str):
            raise CliError(
                4,
                "draft_release_amendment_manifest_rejected",
                "Runtime映像修訂必須提供前一版Manifest",
            )
        previous_path = repository_path(
            previous_manifest_path_value, "前一版Release Manifest"
        )
        (
            loaded_previous,
            previous_bytes,
            previous_manifest_hash,
        ) = load_document_snapshot(previous_path, "前一版Release Manifest")
        require_strict_utf8_snapshot(
            previous_bytes,
            "前一版Release Manifest",
            error_code="draft_release_amendment_manifest_rejected",
        )
        if not isinstance(loaded_previous, dict):
            raise CliError(
                4,
                "draft_release_amendment_manifest_rejected",
                "前一版Release Manifest格式無效",
            )
        previous_manifest = loaded_previous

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

        runtime_image_amended = False
        if allow_runtime_image:
            if previous_manifest_hash != release["manifest_sha256"]:
                raise CliError(
                    5,
                    "draft_release_amendment_manifest_rejected",
                    "前一版Release Manifest不是目前Draft快照",
                )
            previous_copy = copy.deepcopy(previous_manifest)
            proposed_copy = copy.deepcopy(manifest)
            previous_runtime = previous_copy.get("runtime")
            proposed_runtime = proposed_copy.get("runtime")
            previous_image = (
                previous_runtime.get("exact_image_digest")
                if isinstance(previous_runtime, dict)
                else None
            )
            proposed_image = (
                proposed_runtime.get("exact_image_digest")
                if isinstance(proposed_runtime, dict)
                else None
            )
            if (
                not isinstance(previous_image, str)
                or not isinstance(proposed_image, str)
                or re.fullmatch(r"[^\s@]+@sha256:[0-9a-f]{64}", previous_image)
                is None
                or re.fullmatch(r"[^\s@]+@sha256:[0-9a-f]{64}", proposed_image)
                is None
            ):
                raise CliError(
                    5,
                    "draft_release_amendment_manifest_rejected",
                    "Draft Runtime映像必須使用精確SHA-256 Digest",
                )
            previous_runtime["exact_image_digest"] = proposed_image
            previous_bindings = {
                item.get("name"): item
                for item in previous_copy.get("bindings", [])
                if isinstance(item, dict)
            }
            proposed_bindings = {
                item.get("name"): item
                for item in proposed_copy.get("bindings", [])
                if isinstance(item, dict)
            }
            for name in allowed:
                if name in previous_bindings and name in proposed_bindings:
                    previous_bindings[name]["sha256"] = proposed_bindings[name].get(
                        "sha256"
                    )
            if previous_copy != proposed_copy:
                raise CliError(
                    5,
                    "draft_release_amendment_manifest_rejected",
                    "Draft Runtime映像修訂夾帶未授權Manifest變更",
                )
            runtime_image_amended = previous_image != proposed_image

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
        if set(amended_names) != allowed:
            raise CliError(
                5,
                "draft_release_amendment_scope_rejected",
                "實際變動Binding必須與明確授權範圍完全一致",
            )
        if not amended_names and not runtime_image_amended:
            if (
                release["manifest_sha256"] == manifest_hash
                and release["fingerprint"] == fingerprint
            ):
                return {
                    "release_id": release_id,
                    "state": "draft",
                    "fingerprint": fingerprint,
                    "amended_binding_names": [],
                    "runtime_image_amended": False,
                    "idempotent_replay": True,
                }
            raise CliError(
                5,
                "draft_release_amendment_no_binding_change",
                "Draft Release僅可修訂明確Binding雜湊",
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
                "runtime_image_amended": runtime_image_amended,
                "snapshot": release_snapshot(connection, release_id),
            },
            created_at=timestamp,
        )
    return {
        "release_id": release_id,
        "state": "draft",
        "fingerprint": fingerprint,
        "amended_binding_names": amended_names,
        "runtime_image_amended": runtime_image_amended,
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
    transition_at: str | None = None,
) -> dict[str, Any]:
    release = get_release(connection, release_id)
    if release["state"] == to_state:
        return {"idempotent_replay": True, "state": to_state}
    if release["state"] not in from_states:
        raise CliError(5, "release_state_transition_rejected", "Release狀態轉移不允許")
    timestamp = transition_at or now()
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
        release_manifest_path = repository_path(
            release["manifest_path"], "Release Manifest"
        )
        release_manifest, _, release_manifest_hash = validate_release_manifest(
            release_manifest_path
        )
        if release_manifest_hash != release["manifest_sha256"]:
            raise CliError(4, "release_binding_drift", "Release Manifest漂移，禁止凍結")
        if (
            release["state"] == "draft"
            and release_manifest.get("operational_release_manifest_schema_version")
            != 2
        ):
            raise CliError(
                5,
                "release_freeze_schema_1_rejected",
                "任何draft→frozen轉移都必須使用Manifest schema 2與Semantic Gate",
            )
        if (
            plan["release_manifest"]["path"] != release["manifest_path"]
            or plan["release_manifest"]["sha256"] != release["manifest_sha256"]
        ):
            raise CliError(
                5,
                "operational_qa_release_mismatch",
                "QA Plan不是此Release Manifest的事前計畫",
            )
        semantic_cross_bindings = validate_release_semantic_cross_bindings(
            connection, release_id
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
                    "semantic_cross_bindings": semantic_cross_bindings,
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
        semantic_cross_bindings = validate_release_semantic_cross_bindings(
            connection, release_id
        )
        if existing_plan:
            raise CliError(5, "operational_qa_plan_conflict", "Draft Release已有不同QA Plan")
        freeze_timestamp = now()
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
                freeze_timestamp,
            ),
        )
        result = update_release_state(
            connection,
            release_id,
            from_states={"draft"},
            to_state="frozen",
            event_type="release.frozen",
            transition_at=freeze_timestamp,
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
        "semantic_cross_bindings": semantic_cross_bindings,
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
        semantic_cross_bindings = validate_release_semantic_cross_bindings(
            connection, release_id
        )
    passed = (
        not drift
        and manifest_match
        and fingerprint_match
        and semantic_cross_bindings["passed"]
    )
    if not passed:
        raise CliError(4, "release_verification_failed", "Release驗證失敗")
    return {
        "release_id": release_id,
        "state": release["state"],
        "passed": True,
        "manifest_match": manifest_match,
        "fingerprint_match": fingerprint_match,
        "semantic_cross_bindings": semantic_cross_bindings,
        "drift": [],
        "operational_qa_plan": snapshot["operational_qa_plan"],
        "operational_qa_decisions": snapshot["operational_qa_decisions"],
    }


def validate_offline_release_preflight(
    path_value: str,
    *,
    release_id: str,
    manifest_path: str,
    manifest_sha256: str,
) -> tuple[Path, str]:
    path = repository_path(path_value, "Operational Preflight")
    document, encoded, artifact_hash = load_document_snapshot(
        path, "Operational Preflight"
    )
    require_strict_utf8_snapshot(
        encoded,
        "Operational Preflight",
        error_code="operational_preflight_invalid",
    )
    if not isinstance(document, dict):
        raise CliError(4, "operational_preflight_invalid", "Operational Preflight格式無效")
    preflight_manifest = (
        document.get("manifest") if isinstance(document.get("manifest"), dict) else {}
    )
    release_manifest = (
        document.get("release_manifest")
        if isinstance(document.get("release_manifest"), dict)
        else {}
    )
    references_valid = True
    for reference, label in (
        (document.get("scope"), "Operational Preflight Scope"),
        (document.get("release_decision"), "Operational Preflight Release Decision"),
    ):
        try:
            qa_reference(reference, label, strict_native_utf8=True)
        except CliError:
            references_valid = False
            break
    checks = document.get("checks") if isinstance(document.get("checks"), list) else []
    checks_by_rule = {
        item.get("rule"): item.get("passed")
        for item in checks
        if isinstance(item, dict) and isinstance(item.get("rule"), str)
    }
    required_checks = {
        "architecture_scope_confirmed",
        "release_manifest_bound",
        "required_offline_scenarios_exact_and_passed",
        "authority_not_expanded",
    }
    evidence = document.get("evidence")
    evidence_valid = isinstance(evidence, list) and bool(evidence)
    if evidence_valid:
        for reference in evidence:
            try:
                qa_reference(reference, "Operational Preflight Evidence", strict_native_utf8=True)
            except CliError:
                evidence_valid = False
                break
    valid = (
        document.get("operational_preflight_result_schema_version") == 1
        and isinstance(document.get("result_id"), str)
        and bool(document["result_id"].strip())
        and document.get("target") == "offline_release"
        and document.get("decision") == "offline_release_ready"
        and preflight_manifest.get("release_id") == release_id
        and release_manifest.get("path") == manifest_path
        and release_manifest.get("sha256") == manifest_sha256
        and references_valid
        and document.get("offline_verified") is True
        and isinstance(document.get("runtime_verified"), bool)
        and document.get("configuration_verified") is False
        and document.get("investment_validated") is False
        and document.get("new_risk_permitted") is False
        and document.get("paper_expansion_permitted") is False
        and document.get("live_effect") == "none"
        and document.get("capital_effect") == "none"
        and required_checks.issubset(checks_by_rule)
        and all(checks_by_rule[name] is True for name in required_checks)
        and evidence_valid
    )
    if not valid:
        raise CliError(
            5,
            "operational_preflight_not_ready",
            "Operational Preflight不是同一Release的offline_release_ready證據",
        )
    return path, artifact_hash


def command_release_authorize_pre_canary_smoke(
    args: argparse.Namespace,
) -> dict[str, Any]:
    release_id = validate_identifier(args.release_id, "Release ID")
    actor = str(args.actor)
    if not actor or actor.strip() != actor:
        raise CliError(2, "operational_qa_actor_invalid", "Actor格式無效")
    bundle_path = repository_path(args.bundle_manifest, "Bundle Manifest")
    config_path = repository_path(args.runtime_config, "Runtime Config")
    output_path = repository_path(args.output, "Pre-canary QA Smoke Authorization", must_exist=False)
    authorization_root = PRE_CANARY_AUTHORIZATION_ROOT.resolve()
    if authorization_root not in output_path.parents or output_path.suffix.lower() != ".json":
        raise CliError(
            2,
            "pre_canary_authorization_output_invalid",
            "Pre-canary Authorization必須是QA Authorization目錄內的JSON",
        )

    with connect(db_path(args)) as connection:
        release = get_release(connection, release_id)
        if release["state"] != "frozen":
            raise CliError(
                5,
                "pre_canary_authorization_release_not_frozen",
                "只有Frozen Release可建立Pre-canary QA Smoke Authorization",
            )
        plan_row = connection.execute(
            "SELECT * FROM release_qa_plans WHERE release_id=?",
            (release_id,),
        ).fetchone()
        if not plan_row:
            raise CliError(5, "operational_qa_plan_missing", "Release缺少Frozen QA Plan")
        plan, plan_path, plan_hash = validate_qa_plan_artifact(
            plan_row["plan_path"],
            expected_release_id=release_id,
        )
        if (
            plan_hash != plan_row["plan_sha256"]
            or relative_repo_path(plan_path) != plan_row["plan_path"]
            or plan.get("qa_plan_id") != plan_row["qa_plan_id"]
            or plan.get("control_plane")
            != {"kind": "windows_service", "service_name": "AIQuantLabRuntime"}
            or plan.get("plan_snapshot", {}).get(
                "operational_qa_test_plan_schema_version"
            )
            != 2
        ):
            raise CliError(
                5,
                "operational_qa_plan_mismatch",
                "Release未綁定同一Frozen schema 2 Windows Service QA Plan",
            )
        semantic = validate_release_semantic_cross_bindings(connection, release_id)
        if (
            semantic.get("passed") is not True
            or semantic.get("control_plane") != "windows_service"
        ):
            raise CliError(
                4,
                "release_semantic_cross_binding_invalid",
                "Windows Service Release Semantic Cross-bindings未通過",
            )

    release_builder = plan.get("release_builder")
    qa_owner = plan.get("qa_owner")
    if (
        not isinstance(release_builder, str)
        or not isinstance(qa_owner, str)
        or release_builder.casefold() == qa_owner.casefold()
        or actor != qa_owner
    ):
        raise CliError(
            5,
            "pre_canary_authorization_actor_rejected",
            "Actor必須是與Release Builder不同的Frozen Plan QA Owner",
        )

    service_reference = plan.get("bindings", {}).get("service_definition")
    _, service_definition, service_definition_hash = qa_reference(
        service_reference,
        "Pre-canary Windows Service Definition",
        strict_native_utf8=True,
    )
    expected_service_hash = plan.get("bindings", {}).get("service_definition", {}).get("sha256")
    runtime_reference = service_definition.get("runtime_config") if isinstance(service_definition, dict) else None
    bundle_document, bundle_encoded, bundle_hash = load_document_snapshot(
        bundle_path, "Bundle Manifest"
    )
    require_strict_utf8_snapshot(
        bundle_encoded,
        "Bundle Manifest",
        error_code="pre_canary_bundle_invalid",
    )
    config_hash = digest(config_path)
    files = bundle_document.get("files") if isinstance(bundle_document, dict) else None
    config_entries = [
        item
        for item in files
        if isinstance(item, dict) and item.get("name") == "config/runtime.json"
    ] if isinstance(files, list) else []
    bundle_valid = (
        isinstance(bundle_document, dict)
        and bundle_document.get("schema_version") == 2
        and bundle_document.get("release_id") == release_id
        and bundle_document.get("plan_sha256") == service_definition.get("plan_sha256")
        and bundle_hash == service_definition.get("bundle_manifest_sha256")
        and service_definition_hash == expected_service_hash
        and isinstance(runtime_reference, dict)
        and runtime_reference.get("path") == relative_repo_path(config_path)
        and runtime_reference.get("sha256") == config_hash
        and len(config_entries) == 1
        and config_entries[0].get("sha256") == config_hash
    )
    if not bundle_valid:
        raise CliError(
            4,
            "pre_canary_bundle_binding_invalid",
            "Bundle Manifest或Runtime Config與Release Service Definition不一致",
        )

    preflight_path, preflight_hash = validate_offline_release_preflight(
        args.preflight,
        release_id=release_id,
        manifest_path=release["manifest_path"],
        manifest_sha256=release["manifest_sha256"],
    )
    authorization = {
        "operational_qa_decision_artifact_schema_version": 1,
        "target": "pre_canary_qa_smoke",
        "release_id": release_id,
        "result": "passed",
        "can_enter_canary": False,
        "offline_release_preflight": "passed",
        "zero_transaction_only": True,
        "release_canary_state": "frozen",
        "plan": {"sha256": service_definition["plan_sha256"]},
        "bundle_manifest_sha256": bundle_hash,
        "config_sha256": config_hash,
        "capital_effect": "none",
        "execution_authorization": False,
        "investment_decision": False,
        "live_effect": "none",
        "paper_expansion_permitted": False,
        "risk_approval": False,
        "broker_authority_changed": False,
    }
    encoded = (json.dumps(authorization, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    published_path, authorization_hash, replayed = publish_immutable_bytes(
        output_path, encoded
    )
    return {
        "release_id": release_id,
        "target": "pre_canary_qa_smoke",
        "artifact": relative_repo_path(published_path),
        "sha256": authorization_hash,
        "qa_plan": {
            "path": relative_repo_path(plan_path),
            "sha256": plan_hash,
            "qa_plan_id": plan["qa_plan_id"],
        },
        "operational_preflight": {
            "path": relative_repo_path(preflight_path),
            "sha256": preflight_hash,
        },
        "can_enter_canary": False,
        "zero_transaction_only": True,
        "live_effect": "none",
        "idempotent_replay": replayed,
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


def validate_experimental_paper_entry(
    path_value: str | None,
    *,
    expected_release_id: str,
) -> tuple[Path, dict[str, Any], str]:
    if not isinstance(path_value, str):
        raise CliError(4, "experimental_paper_entry_invalid", "Experimental Paper Entry路徑無效")
    path = repository_path(path_value, "Experimental Paper Entry")
    entry, encoded, entry_hash = load_document_snapshot(path, "Experimental Paper Entry")
    require_strict_utf8_snapshot(
        encoded,
        "Experimental Paper Entry",
        error_code="experimental_paper_entry_invalid",
    )
    if not isinstance(entry, dict):
        raise CliError(4, "experimental_paper_entry_invalid", "Experimental Paper Entry格式無效")

    daily_roster = entry.get("experimental_paper_entry_schema_version") == 3
    portfolio_paper = entry.get("experimental_paper_entry_schema_version") == 4
    expected_references = {
        "entry_rule": "rules/experimental-paper-entry.md",
        "human_decision": "workspace/decisions/2026-08-24-aws-codex-agent-paper-schedule.md",
        "task_context": "workspace/context/tmf-agent-paper-daily-1.0.0.yaml",
        "automation_contract": "workspace/automation/contracts/tmf-foreign-positioning-agent-paper-daily-1.0.0.yaml",
        "operating_scope": "workspace/governance/operating-scope/tmf-foreign-positioning-agent-paper-daily-1.0.0.yaml",
    }
    if daily_roster:
        from tools.ops.lib.daily_release import DAILY_BINDINGS
        expected_references = DAILY_BINDINGS
    elif portfolio_paper:
        from tools.ops.lib.daily_release import BINDINGS
        expected_references = BINDINGS
    references = entry.get("references") if isinstance(entry.get("references"), dict) else {}
    references_valid = set(references) == set(expected_references)
    if references_valid:
        for name, expected_path in expected_references.items():
            try:
                parsed_reference = parse_artifact_reference(references[name])
                reference_path = repository_path(
                    parsed_reference.path, f"Experimental Paper Entry {name}"
                )
                snapshot = common_read_snapshot(reference_path)
                encoded, reference_hash = snapshot.content, snapshot.sha256
                require_strict_utf8_snapshot(
                    encoded,
                    f"Experimental Paper Entry {name}",
                    error_code="experimental_paper_entry_invalid",
                )
                if references[name] != {
                    "path": expected_path,
                    "sha256": reference_hash,
                } or relative_repo_path(reference_path) != expected_path or not common_digest_matches(
                    parsed_reference, reference_hash
                ):
                    references_valid = False
                    break
            except (CliError, CommonArtifactError, CommonReferenceError):
                references_valid = False
                break

    release = entry.get("release") if isinstance(entry.get("release"), dict) else {}
    strategy = entry.get("strategy") if isinstance(entry.get("strategy"), dict) else {}
    authority = entry.get("authority") if isinstance(entry.get("authority"), dict) else {}
    safety = entry.get("safety_boundaries") if isinstance(entry.get("safety_boundaries"), dict) else {}
    operation = entry.get("operation") if isinstance(entry.get("operation"), dict) else {}
    daily = entry.get("daily_operation") if isinstance(entry.get("daily_operation"), dict) else {}
    required_safety = {
        "live_and_real_funds_disabled",
        "hard_contract_and_loss_limits_enforced",
        "stop_flatten_and_reconcile_available",
        "active_context_and_exact_strategy_verified",
        "sqlite_and_runtime_logs_traceable",
        "core_safety_tests_passed",
    }
    if daily_roster:
        required_safety.remove("active_context_and_exact_strategy_verified")
        required_safety.add("active_context_and_roster_verified")
    elif portfolio_paper:
        required_safety.remove("active_context_and_exact_strategy_verified")
        required_safety.add("active_context_and_portfolio_verified")
    expected_operation = {
        "agent_decision_times": ["08:15", "11:00"],
        "continuous_agent_market_redecision": False,
        "aws_protective_poll_seconds": 60,
        "normal_flat_time": "13:43",
        "independent_safety_time": "13:44",
    }
    if portfolio_paper:
        expected_operation = {
            "agent_decision_times": ["08:15", "11:00"],
            "continuous_agent_market_redecision": False,
            "aws_protective_poll_seconds": 60,
            "day_primary_flat_time": "13:43",
            "day_independent_safety_time": "13:44",
            "night_primary_flat_time": "04:50",
            "night_independent_safety_time": "04:55",
        }
    performance_eligibility_valid = entry.get("performance_eligible", True) is (False if daily_roster or portfolio_paper else True)
    strategy_valid = strategy == {"id":"tmf-foreign-options-agreement-only","version":"0.1.0","stage":"experimental_paper"}
    if daily_roster:
        strategy_valid = set(strategy)=={"selection_mode","roster_reference"} and strategy.get("selection_mode")=="daily_roster"
        if strategy_valid:
            qa_reference(strategy["roster_reference"],"Daily roster")
    elif portfolio_paper:
        strategy_valid = set(strategy)=={"selection_mode","roster_reference","portfolio_program_reference"} and strategy.get("selection_mode")=="daily_roster_plus_night_signal"
        if strategy_valid:
            qa_reference(strategy["roster_reference"],"Portfolio daily roster")
            qa_reference(strategy["portfolio_program_reference"],"Portfolio program Context")
    expected_authority = {
        "simulation": True,
        "live_effect": "none",
        "maximum_contracts": 1,
        "maximum_planned_loss_twd": 4000,
        "maximum_switches_per_day": 0,
    }
    if portfolio_paper:
        expected_authority = {
            "simulation": True, "live_effect": "none", "maximum_total_contracts": 2,
            "day_lane_maximum_contracts": 1, "day_lane_maximum_planned_loss_twd": 4000,
            "multi_day_lane_maximum_contracts": 1, "multi_day_lane_maximum_planned_loss_twd": 6000,
            "aggregate_planned_loss_policy": "min(verified_equity_twd*0.05,12000)", "maximum_switches_per_day": 0,
        }
    valid = (
        entry.get("experimental_paper_entry_schema_version") in (2, 3, 4)
        and isinstance(entry.get("entry_id"), str)
        and bool(entry["entry_id"].strip())
        and release.get("release_id") == expected_release_id
        and isinstance(release.get("manifest_path"), str)
        and isinstance(release.get("manifest_sha256"), str)
        and bool(SHA256_RE.fullmatch(release["manifest_sha256"]))
        and strategy_valid
        and authority == expected_authority
        and set(safety) == required_safety
        and all(safety.get(name) is True for name in required_safety)
        and operation == expected_operation
        and performance_eligibility_valid
        and daily == {
            "duration": "until_human_pause_or_safety_failure",
            "cash_only_day_counts_as_completion": True,
            "cash_only_day_execution_path_verified": False,
            "safe_day_keeps_future_schedules_active": True,
            "minor_transport_failure_retries_next_trading_day": True,
            "safety_failure_pauses_future_schedules": True,
        }
        and isinstance(entry.get("starts_on"), str)
        and references_valid
    )
    try:
        starts_on = date.fromisoformat(str(entry.get("starts_on", "")))
        valid = valid and is_taifex_trading_date(starts_on)
        parse_time(str(entry.get("authorized_at", "")), "Experimental Paper Entry授權時間")
        expires_at = parse_time(str(entry.get("expires_at", "")), "Experimental Paper Entry到期時間")
        valid = valid and starts_on < expires_at.date() <= starts_on + timedelta(days=366)
    except (CliError, ValueError):
        valid = False
    if not valid:
        raise CliError(5, "experimental_paper_entry_invalid", "Experimental Paper輕量進場證據無效")
    return path, entry, entry_hash


def experimental_paper_runtime_context_path(
    path_value: str | None, database: Path
) -> Path:
    if not isinstance(path_value, str) or not path_value.strip():
        raise CliError(2, "experimental_paper_context_invalid", "Experimental Paper Runtime Context路徑無效")
    candidate = Path(path_value)
    if not candidate.is_absolute():
        return repository_path(path_value, "Experimental Paper Runtime Context")
    resolved = candidate.resolve()
    expected = (database.resolve().parent / "agent-paper-control-context.pending.json").resolve()
    if resolved != expected or not resolved.is_file():
        raise CliError(2, "experimental_paper_context_invalid", "Experimental Paper Runtime Context必須使用SQLite同目錄的固定控制檔")
    return resolved


def control_rehearsal_checks_valid(smoke: dict[str, Any]) -> bool:
    required = {"cycle_created", "claim_acquired", "duplicate_claim_rejected", "invalid_token_rejected", "heartbeat_recorded", "terminal_recorded", "terminal_replay_idempotent", "terminal_conflict_rejected", "terminal_readback", "event_chain_valid"}
    checks = smoke.get("control_checks")
    trace = smoke.get("control_trace")
    if smoke.get("agent_paper_control_smoke_schema_version") != 2 or not isinstance(checks, dict) or set(checks) != required or not all(value is True for value in checks.values()):
        return False
    if not isinstance(trace, list) or len(trace) != 4 or any(not isinstance(item, dict) for item in trace):
        return False
    if [item.get("type") for item in trace] != ["cycle.opened", "schedule.claimed", "schedule.heartbeat", "schedule.terminal"]:
        return False
    if any(set(item) != {"type", "at", "sha256"} or not isinstance(item["sha256"], str) or not SHA256_RE.fullmatch(item["sha256"]) for item in trace):
        return False
    encoded = canonical(trace).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest() == smoke.get("control_trace_sha256")


def command_release_activate_experimental_paper(args: argparse.Namespace) -> dict[str, Any]:
    release_id = validate_identifier(args.release_id, "Release ID")
    entry_path, entry, entry_hash = validate_experimental_paper_entry(
        args.entry,
        expected_release_id=release_id,
    )
    context_path = experimental_paper_runtime_context_path(
        args.task_context, db_path(args)
    )
    context_hash = digest(context_path)
    at = datetime.now(TAIPEI)
    starts_on = date.fromisoformat(entry["starts_on"])
    next_trading_day = at.date()
    if not is_taifex_trading_date(next_trading_day):
        while not is_taifex_trading_date(next_trading_day):
            next_trading_day += timedelta(days=1)
    elif next_trading_day < starts_on:
        next_trading_day += timedelta(days=1)
        while not is_taifex_trading_date(next_trading_day):
            next_trading_day += timedelta(days=1)
    authorized_at = parse_time(entry["authorized_at"], "Experimental Paper Entry授權時間")
    expires_at = parse_time(entry["expires_at"], "Experimental Paper Entry到期時間")
    if (
        authorized_at > at
        or expires_at <= at
    ):
        raise CliError(5, "experimental_paper_entry_expired", "Experimental Paper日常授權尚未生效或已過期")

    if entry.get("experimental_paper_entry_schema_version") in (3,4):
        context_value=load_document(context_path,"Daily runtime Context")
        if context_value.get("daily_context_schema_version")!=1 or context_value.get("operational_release_id")!=release_id or context_value.get("roster_reference")!=entry["strategy"]["roster_reference"] or context_value.get("exact_image_digest")!=os.environ.get("AIQL_IMAGE_DIGEST"):
            raise CliError(5,"daily_context_mismatch","Daily entry differs from installed Context/image")
        checked=subprocess.run([str(ROOT/"bin/quant-cloud-runtime"),"paper-day","roster-check","--repository-root",str(ROOT),"--db",str(db_path(args)),"--task-context",str(context_path),"--trading-date",entry["starts_on"]],capture_output=True,text=True,encoding="utf-8",timeout=30)
        if checked.returncode!=0:
            raise CliError(5,"daily_roster_admission_invalid","Daily roster does not have valid frozen Paper admission or completed observation")
        if entry.get("experimental_paper_entry_schema_version")==4:
            program_ref=parse_artifact_reference(entry["strategy"]["portfolio_program_reference"])
            program_path=repository_path(program_ref.path,"Portfolio program Context")
            if digest(program_path)!=program_ref.sha256:
                raise CliError(5,"portfolio_context_mismatch","Portfolio program Context differs")
            checked=subprocess.run([str(ROOT/"bin/quant-cloud-runtime"),"paper-portfolio","status","--environment","paper","--repository-root",str(ROOT),"--db",str(db_path(args)),"--task-context",str(program_path)],capture_output=True,text=True,encoding="utf-8",timeout=30)
            if checked.returncode!=0:
                raise CliError(5,"portfolio_context_mismatch","Portfolio program Context failed exact image or strategy validation")
    with connect(db_path(args)) as connection, immediate(connection):
        release = get_release(connection, release_id)
        if (
            entry["release"]["manifest_path"] != release["manifest_path"]
            or entry["release"]["manifest_sha256"] != release["manifest_sha256"]
        ):
            raise CliError(5, "experimental_paper_release_mismatch", "Experimental Paper Entry與Release不一致")
        existing_event = connection.execute(
            """
            SELECT payload_json FROM runtime_events
            WHERE release_id=? AND event_type='release.experimental_paper_activated'
            ORDER BY event_sequence DESC LIMIT 1
            """,
            (release_id,),
        ).fetchone()
        if release["state"] == "canary" and existing_event:
            existing = json.loads(existing_event["payload_json"])
            if (starts_on > at.date() and starts_on != next_trading_day) or existing.get("task_context_sha256") != context_hash:
                raise CliError(5, "experimental_paper_context_conflict", "恢復必須使用同一個已生效且未到期的Context")
            if release_drift(connection, release_id) or validate_release_semantic_cross_bindings(connection, release_id).get("passed") is not True:
                raise CliError(4, "release_binding_drift", "恢復前Release Binding必須仍一致")
            reference = existing.get("experimental_paper_entry", {})
            if reference == {
                "path": relative_repo_path(entry_path),
                "sha256": entry_hash,
                "entry_id": entry["entry_id"],
            }:
                return {
                    "release_id": release_id,
                    "state": "canary",
                    "entry_id": entry["entry_id"],
                    "idempotent_replay": True,
                    "live_effect": "none",
                }
            raise CliError(5, "experimental_paper_entry_conflict", "Release已有不同Experimental Paper Entry")
        if release["state"] != "draft":
            raise CliError(5, "release_state_transition_rejected", "只有Draft Release可進入日常Experimental Paper")
        if starts_on not in {at.date(), next_trading_day}:
            raise CliError(5, "experimental_paper_entry_expired", "首次啟用的交易日起點已過期")
        if release_drift(connection, release_id):
            raise CliError(4, "release_binding_drift", "Release Binding漂移")
        semantic = validate_release_semantic_cross_bindings(connection, release_id)
        if semantic.get("passed") is not True:
            raise CliError(4, "release_semantic_cross_binding_invalid", "Release安全Binding不一致")
        smoke_rows = connection.execute(
            """
            SELECT payload_json FROM runtime_events
            WHERE event_type='paper.agent_control_smoke'
            ORDER BY event_sequence DESC
            """
        ).fetchall()
        smoke_valid = False
        for row in smoke_rows:
            try:
                smoke = json.loads(row["payload_json"])
            except json.JSONDecodeError:
                continue
            if (
                smoke.get("candidate_release_id") == release_id
                and smoke.get("task_context_sha256") == context_hash
                and control_rehearsal_checks_valid(smoke)
                and smoke.get("zero_transaction_authority") is True
                and all(smoke.get(name) is False for name in (
                    "market_access", "portfolio_access", "risk_access",
                    "broker_access", "simulation_access",
                ))
                and smoke.get("live_effect") == "none"
            ):
                smoke_valid = True
                break
        if not smoke_valid:
            raise CliError(5, "experimental_paper_cloud_rehearsal_missing", "缺少同一Runtime與Context的無委託雲端演練")
        result = update_release_state(
            connection,
            release_id,
            from_states={"draft"},
            to_state="canary",
            event_type="release.experimental_paper_activated",
            extra_payload={
                "experimental_paper_entry": {
                    "path": relative_repo_path(entry_path),
                    "sha256": entry_hash,
                    "entry_id": entry["entry_id"],
                },
                "task_context_sha256": context_hash,
                "cloud_zero_order_rehearsal": "passed",
                "strict_operational_qa_required": False,
                "qualification_promotion_permitted": False,
                "live_effect": "none",
            },
        )
    return {
        "release_id": release_id,
        **result,
        "entry_id": entry["entry_id"],
        "starts_on": entry["starts_on"],
        "live_effect": "none",
    }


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
    _,qa_plan,_=qa_reference(qa_decision["plan"],"Canary QA plan")
    if qa_plan.get("control_plane",{}).get("kind")=="qualified_single_day_paper_trial":
        _,source_result,_=qa_reference(qa_decision["source_result"],"Native Trial QA source")
        refs=[r for s in source_result.get("scenario_results",[]) for r in s.get("evidence",[])]
        hashes={r.get("sha256") for r in refs}
        if preflight.get("trial_native_qa_receipt_schema_version")!=2 or len(hashes)!=1 or digest(preflight_path) not in hashes or len(args.configuration_evidence)!=1 or digest(repository_path(args.configuration_evidence[0],"Trial configuration receipt"))!=digest(preflight_path):
            raise CliError(5,"trial_qa_facets_mismatch","Trial offline and configuration evidence must be the reviewed native receipt")
    if isinstance(preflight.get("release"), dict):
        release_identity = preflight["release"].get("release_id")
    elif isinstance(preflight.get("manifest"), dict) and "release_id" in preflight["manifest"]:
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
        if qa_plan.get("control_plane",{}).get("kind")=="qualified_single_day_paper_trial":
            validate_trial_smoke_in_database(connection,preflight,release_id)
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


def load_contract(
    path_value: str,
) -> tuple[Path, dict[str, Any], dict[str, dict[str, Any]], str]:
    path = repository_path(path_value, "Automation Contract")
    contract, _, contract_hash = load_document_snapshot(path, "Automation Contract")
    if not isinstance(contract, dict) or not isinstance(contract.get("schedules"), list):
        raise CliError(4, "automation_contract_invalid", "Automation Contract格式無效")
    schedule_map: dict[str, dict[str, Any]] = {}
    for item in contract["schedules"]:
        if not isinstance(item, dict) or not isinstance(item.get("schedule_id"), str):
            raise CliError(4, "automation_contract_invalid", "Schedule定義無效")
        schedule_map[item["schedule_id"]] = item
    return path, contract, schedule_map, contract_hash


def command_contract_derive(args: argparse.Namespace) -> dict[str, Any]:
    source_path, source, _, source_hash = load_contract(args.source)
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
        "sha256": source_hash,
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
    contract_path, contract, schedule_map, _ = load_contract(contract_path_value)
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
    _, _, schedule_map, _ = load_contract(args.contract)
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
        "sandbox",
        "host_id",
        "windows_sandbox",
        "approval_policy",
    ]
    if any(automation.get(key) in (None, "", []) for key in required):
        raise CliError(4, "candidate_definition_invalid", "版本化Definition身分欄位不完整")
    if (
        automation.get("desired_status") != "PAUSED"
        or automation.get("host_id") != "local"
    ):
        raise CliError(4, "candidate_definition_not_paused", "候選Automation必須為PAUSED")
    authority = definition.get("authority")
    if (
        not isinstance(authority, dict)
        or authority.get("operational_qa_independent_only") is not True
        or any(
            authority.get(key) is not False
            for key in ZERO_TRANSACTION_AUTHORITY_FIELDS
        )
        or authority.get("live_effect") != "none"
    ):
        raise CliError(4, "candidate_definition_authority_invalid", "候選Definition不是零交易權限")
    control_plane = definition.get("formal_control_plane")
    creation_verified = (
        control_plane.get("creation_verified")
        if isinstance(control_plane, dict)
        else None
    )
    configured_status_verified = (
        control_plane.get("configured_status_verified")
        if isinstance(control_plane, dict)
        else None
    )
    if (
        not isinstance(control_plane, dict)
        or creation_verified not in {False, True}
        or configured_status_verified not in {False, True}
        or (
            configured_status_verified is True
            and creation_verified is not True
        )
        or control_plane.get("runtime_verified") is not False
        or control_plane.get("exact_config_binding_mode")
        != "runtime_transition_lineage"
        or control_plane.get("allowed_dynamic_config_fields")
        != ["status", "updated_at"]
        or control_plane.get("normalized_automation_definition_sha256")
        != normalized_automation_definition_hash(automation)
    ):
        raise CliError(
            4,
            "candidate_definition_control_plane_invalid",
            "候選Definition正式控制面狀態不一致或冒充Runtime驗證",
        )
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
        "sandbox": automation["sandbox"],
        "desired_status": "PAUSED",
        "prompt_sha256": prompt_sha256,
    }
    if automation.get("host_id") not in (None, ""):
        identity["host_id"] = automation["host_id"]
    if automation.get("windows_sandbox") not in (None, ""):
        identity["windows_sandbox"] = automation["windows_sandbox"]
    if automation.get("approval_policy") not in (None, ""):
        identity["approval_policy"] = automation["approval_policy"]
    return identity, prompt_path, prompt_sha256


def load_candidate_definition_bundle(
    path_value: str, expected_hash: str, required_fragment: str
) -> tuple[dict[str, Any], dict[str, dict[str, Any]], Path, str]:
    bundle_path = repository_path(path_value, "候選Automation Definition Bundle")
    actual_hash = digest(bundle_path)
    candidate_schema = load_document(bundle_path, "Candidate Definition Bundle")
    if (
        isinstance(candidate_schema, dict)
        and candidate_schema.get(
            "automation_candidate_definition_bundle_schema_version"
        )
        == 2
    ):
        try:
            graph = common_load_candidate_graph(
                CommonCandidateArtifactReference(
                    relative_repo_path(bundle_path), expected_hash
                ),
                expected_release_id=required_fragment,
                repository_root=ROOT,
            )
        except CommonCandidateGraphError as exc:
            raise CliError(4, exc.kind, exc.message) from exc
        normalized_entries = [candidate.replay_entry() for candidate in graph.candidates]
        lookup: dict[str, dict[str, Any]] = {}
        by_id = {
            entry["automation_id"]: entry for entry in normalized_entries
        }
        for candidate in graph.candidates:
            entry = by_id[candidate.automation_id]
            for alias in candidate.aliases:
                lookup[alias] = entry
        normalized_bundle = {
            **candidate_schema,
            "entries": normalized_entries,
            "candidate_definition_verified": True,
            "configuration_verified": False,
            "runtime_identity_verified": False,
            "formal_control_plane_modified": False,
            "automation_executed": False,
            "risk_access": False,
            "broker_access": False,
            "simulation_access": False,
            "live_effect": "none",
        }
        return normalized_bundle, lookup, bundle_path, actual_hash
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
                or not SHA256_RE.fullmatch(expected_config)
            ):
                raise CliError(4, "automation_config_drift", f"Automation設定漂移：{source_id}")
            config, config_hash = load_automation_config_document(config_path)
            if config_hash != expected_config:
                raise CliError(4, "automation_config_drift", f"Automation設定漂移：{source_id}")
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
        if not config_path.is_file():
            raise CliError(4, "automation_config_drift", f"Automation設定漂移：{automation_id}")
        config, actual_config_hash = load_automation_config_document(config_path)
        if actual_config_hash != expected_config:
            raise CliError(4, "automation_config_drift", f"Automation設定漂移：{automation_id}")
        if required_fragment not in str(config.get("prompt", "")):
            raise CliError(4, "automation_prompt_contract_missing", f"Prompt缺少ops契約：{automation_id}")
        verified.append(
            {
                "automation_id": automation_id,
                "config_path": str(config_path),
                "config_sha256": actual_config_hash,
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
    inventory, _, actual_hash = load_document_snapshot(path, "Regression Inventory")
    if actual_hash != expected_hash:
        raise CliError(4, "regression_inventory_drift", "Regression Inventory SHA-256 漂移")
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
    scenario, _, scenario_hash = load_document_snapshot(
        scenario_path,
        "Replay Scenario",
    )
    expected_scenario_hash = getattr(args, "scenario_expected_sha256", None)
    if (
        expected_scenario_hash is not None
        and (
            not isinstance(expected_scenario_hash, str)
            or not SHA256_RE.fullmatch(expected_scenario_hash)
            or scenario_hash != expected_scenario_hash
        )
    ):
        raise CliError(
            4,
            "replay_scenario_source_drift",
            "Replay Scenario與Preflight Build首次快照不一致",
        )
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
            f"ops-replay-{scenario_id}-{scenario_hash[:12]}-"
            f"{execution_suffix}"
        ),
        "scenario_id": scenario_id,
        "scenario": {
            "path": relative_repo_path(scenario_path),
            "sha256": scenario_hash,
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
    for automation_value in getattr(args, "automation_id", None) or []:
        automation_id = validate_identifier(str(automation_value), "Automation ID")
        if automation_id in entry_by_id:
            raise CliError(2, "candidate_definition_duplicate", f"候選Definition重複：{automation_id}")
        config_path = AUTOMATION_ROOT / automation_id / "automation.toml"
        if not config_path.is_file():
            raise CliError(4, "automation_config_missing", f"Automation設定不存在：{automation_id}")
        config, source_config_hash = load_automation_config_document(config_path)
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
            "source_config_sha256": source_config_hash,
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
            "exact_config_binding_mode": definition["formal_control_plane"][
                "exact_config_binding_mode"
            ],
            "allowed_dynamic_config_fields": definition["formal_control_plane"][
                "allowed_dynamic_config_fields"
            ],
            "normalized_automation_definition_sha256": definition[
                "formal_control_plane"
            ]["normalized_automation_definition_sha256"],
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
        config, actual_config_hash = load_automation_config_document(config_path)
        if release_fragment not in str(config.get("prompt", "")):
            raise CliError(
                4,
                "automation_prompt_contract_missing",
                f"Prompt缺少指定Release片段：{automation_id}",
            )
        refreshed.append(
            {
                "automation_id": automation_id,
                "config_sha256": actual_config_hash,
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
    normalized_scenarios: list[tuple[str, Path, str]] = []
    for value in scenario_paths:
        source_path = repository_path(value, "Replay Scenario")
        source, _, source_hash = load_document_snapshot(
            source_path,
            "Replay Scenario",
        )
        if not isinstance(source, dict):
            raise CliError(4, "replay_scenario_invalid", "Replay Scenario格式無效")
        scenario_id = validate_identifier(str(source.get("scenario_id")), "Scenario ID")
        if scenario_id in scenario_ids:
            raise CliError(4, "preflight_scenario_duplicate", f"Scenario重複：{scenario_id}")
        scenario_ids.add(scenario_id)
        normalized_scenarios.append((scenario_id, source_path, source_hash))

    traces: list[dict[str, str]] = []
    for scenario_id, source_path, source_hash in normalized_scenarios:
        result = command_replay_cycle(
            argparse.Namespace(
                scenario=str(source_path),
                trace_output=None,
                scenario_expected_sha256=source_hash,
            )
        )
        trace_path = repository_path(result["trace"]["path"], "Replay Trace")
        trace_document, _, trace_hash = load_document_snapshot(
            trace_path,
            "Replay Trace",
        )
        if (
            not isinstance(trace_document, dict)
            or trace_document.get("decision") != "passed"
            or result.get("scenario_id") != scenario_id
            or trace_document.get("scenario_id") != scenario_id
            or trace_document.get("scenario")
            != {
                "path": relative_repo_path(source_path),
                "sha256": source_hash,
            }
            or result.get("trace", {}).get("sha256") != trace_hash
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
                "trace_sha256": trace_hash,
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
    manifest, _, manifest_hash = load_document_snapshot(
        manifest_path,
        "Ops Preflight Manifest",
    )
    if not isinstance(manifest, dict) or manifest.get("ops_preflight_manifest_schema_version") != 1:
        raise CliError(4, "ops_preflight_manifest_invalid", "Ops Preflight Manifest版本無效")
    release_id = manifest.get("release_id")
    scenarios = manifest.get("scenarios")
    if not isinstance(release_id, str) or not isinstance(scenarios, list) or not scenarios:
        raise CliError(4, "ops_preflight_manifest_invalid", "Ops Preflight欄位無效")
    seen: set[str] = set()
    used_trace_paths: set[Path] = set()
    trace_snapshots: dict[Path, tuple[Any, str]] = {}
    checks: list[dict[str, Any]] = []
    for item in scenarios:
        if not isinstance(item, dict):
            raise CliError(4, "ops_preflight_scenario_invalid", "Scenario引用無效")
        scenario_id = item.get("scenario_id")
        trace_path = repository_path(str(item.get("trace_path")), "Scenario Trace")
        expected = item.get("trace_sha256")
        if trace_path not in trace_snapshots:
            trace, _, trace_hash = load_document_snapshot(
                trace_path,
                "Scenario Trace",
            )
            trace_snapshots[trace_path] = (trace, trace_hash)
        else:
            trace, trace_hash = trace_snapshots[trace_path]
        passed = (
            isinstance(scenario_id, str)
            and scenario_id not in seen
            and trace_path not in used_trace_paths
            and isinstance(expected, str)
            and trace_hash == expected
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
        "result_id": f"ops-preflight-{release_id}-{manifest_hash[:12]}",
        "release_id": release_id,
        "manifest": {
            "path": relative_repo_path(manifest_path),
            "sha256": manifest_hash,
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
        existing, _, _ = load_document_snapshot(target, "Ops Preflight Result")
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
            "sha256": manifest_hash,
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


def validate_authoritative_runtime_release(
    args: argparse.Namespace,
    *,
    release_id: str,
    manifest_path: Path,
    manifest_hash: str,
    plan: dict[str, Any],
    plan_path: Path,
    plan_hash: str,
    contract_path: Path,
    contract_hash: str,
) -> dict[str, Any]:
    """Read-only proof that Runtime Smoke targets the already-frozen authority DB."""
    with connect(db_path(args)) as connection:
        release = get_release(connection, release_id)
        binding_rows = connection.execute(
            "SELECT binding_name,path,sha256 FROM release_bindings "
            "WHERE release_id=? ORDER BY binding_name",
            (release_id,),
        ).fetchall()
        binding_map = {
            row["binding_name"]: {
                "path": row["path"],
                "sha256": row["sha256"],
            }
            for row in binding_rows
        }
        fingerprint = digest_bytes(
            canonical([dict(row) for row in binding_rows]).encode("utf-8")
        )
        drift = release_drift(connection, release_id)
        semantic = validate_release_semantic_cross_bindings(connection, release_id)
        runtime_binding_names = {
            "automation_contract",
            "tool.ops",
            "tool.report",
        }
        if not runtime_binding_names.issubset(binding_map):
            raise CliError(
                5,
                "qa_runtime_tool_provenance_invalid",
                "權威Release缺少Runtime Contract、Ops Handler或Report Inspector Binding",
            )
        plan_row = connection.execute(
            "SELECT * FROM release_qa_plans WHERE release_id=?",
            (release_id,),
        ).fetchone()
        frozen_event_row = connection.execute(
            "SELECT created_at FROM runtime_events "
            "WHERE release_id=? AND event_type='release.frozen' "
            "ORDER BY event_sequence DESC LIMIT 1",
            (release_id,),
        ).fetchone()
        contract_reference = {
            "path": relative_repo_path(contract_path),
            "sha256": contract_hash,
        }
        plan_contract_reference = (
            plan.get("bindings", {}).get("contract")
            if isinstance(plan.get("bindings"), dict)
            else None
        )
        if (
            binding_map.get("automation_contract") != contract_reference
            or plan_contract_reference != contract_reference
        ):
            raise CliError(
                5,
                "qa_authoritative_contract_binding_invalid",
                "Runtime Smoke Contract path／SHA必須與權威Release及Frozen QA Plan完全一致",
            )
        verified = (
            release["state"] == "frozen"
            and release["manifest_path"] == relative_repo_path(manifest_path)
            and release["manifest_sha256"] == manifest_hash
            and release["fingerprint"] == fingerprint
            and not drift
            and semantic.get("passed") is True
            and plan_row is not None
            and frozen_event_row is not None
            and plan_row["plan_path"] == relative_repo_path(plan_path)
            and plan_row["plan_sha256"] == plan_hash
            and plan_row["qa_plan_id"] == plan.get("qa_plan_id")
            and plan_row["qa_owner"] == plan.get("qa_owner")
            and plan_row["release_builder"] == plan.get("release_builder")
        )
        if not verified:
            raise CliError(
                5,
                "qa_authoritative_release_not_frozen",
                "Runtime Smoke只接受權威SQLite中同Manifest、同Frozen Plan且Release verify通過的frozen Release",
            )
        return {
            "database": str(db_path(args)),
            "release_id": release_id,
            "state": "frozen",
            "manifest_sha256": manifest_hash,
            "qa_plan_sha256": plan_hash,
            "qa_plan_bound_at": plan_row["bound_at"],
            "release_frozen_at": frozen_event_row["created_at"],
            "fingerprint": fingerprint,
            "semantic_cross_bindings": semantic,
            "bindings": {
                name: binding_map[name]
                for name in (
                    "automation_contract",
                    "tool.ops",
                    "tool.report",
                )
            },
            "drift": [],
        }


def command_qa_runtime_smoke(args: argparse.Namespace) -> dict[str, Any]:
    """Run a zero-trade rehearsal while keeping capability tokens in memory only."""
    actor = validate_identifier(args.actor, "QA Actor")
    automation_id = validate_identifier(args.automation_id, "Automation ID")
    thread_id = validate_identifier(args.thread_id, "Thread ID")
    trading_date = parse_date(args.trading_date).isoformat()
    manifest_path = repository_path(args.manifest, "Release Manifest")
    manifest, _, manifest_hash = validate_release_manifest(manifest_path)
    release_id = manifest["release_id"]
    plan, plan_path, plan_hash = validate_qa_plan_artifact(
        args.qa_plan,
        expected_release_id=release_id,
    )
    contract_path, contract, schedule_map, contract_hash = load_contract(
        args.contract
    )
    authoritative_release = validate_authoritative_runtime_release(
        args,
        release_id=release_id,
        manifest_path=manifest_path,
        manifest_hash=manifest_hash,
        plan=plan,
        plan_path=plan_path,
        plan_hash=plan_hash,
        contract_path=contract_path,
        contract_hash=contract_hash,
    )
    identity_receipt, identity_path, identity_hash, identity_verification = (
        validate_formal_runtime_identity_receipt(
            getattr(args, "runtime_identity_receipt", None),
            actor=actor,
            automation_id=automation_id,
            thread_id=thread_id,
            plan=plan,
            plan_path=plan_path,
            plan_hash=plan_hash,
            authoritative_plan_bound_at=authoritative_release[
                "qa_plan_bound_at"
            ],
            authoritative_release_frozen_at=authoritative_release[
                "release_frozen_at"
            ],
        )
    )
    authoritative_bindings = authoritative_release["bindings"]
    runtime_tool_provenance = {
        "handler": {
            "path": RUNTIME_TOOL_BINDING_PATHS["tool.ops"],
            "sha256": identity_verification["handler_sha256"],
        },
        "inspector": identity_verification["source_evidence"]["producer"],
    }
    if (
        authoritative_bindings["tool.ops"]
        != runtime_tool_provenance["handler"]
        or authoritative_bindings["tool.report"]
        != runtime_tool_provenance["inspector"]
    ):
        raise CliError(
            5,
            "qa_runtime_tool_provenance_invalid",
            "Runtime Receipt Handler或原生Inspector Producer未由權威Release Tool Binding佐證",
        )
    authoritative_release["runtime_tool_provenance"] = {
        **runtime_tool_provenance,
        "verified": True,
    }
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
        "ops_qa_runtime_smoke_artifact_schema_version": 2,
        "artifact_id": run_id,
        "created_at": now(),
        "release_id": release_id,
        "qa_plan": {
            "path": relative_repo_path(plan_path),
            "sha256": plan_hash,
            "qa_plan_id": plan["qa_plan_id"],
        },
        "authoritative_release": authoritative_release,
        "contract": {
            "path": relative_repo_path(contract_path),
            "sha256": contract_hash,
            "version": contract.get("version"),
        },
        "actor": actor,
        "automation_id": automation_id,
        "thread_id": thread_id,
        "runtime_identity": {
            "path": relative_repo_path(identity_path),
            "sha256": identity_hash,
            "formal_runtime_identity_verified": True,
            "automation_id": identity_verification["automation_id"],
            "official_identifiers": identity_verification["official_identifiers"],
            "release_id": identity_verification["release_id"],
            "scenario_id": identity_verification["scenario_id"],
            "qa_plan": identity_verification["qa_plan"],
            "source_evidence": identity_verification["source_evidence"],
            "automation_definition": identity_verification[
                "automation_definition"
            ],
            "prompt": identity_verification["prompt"],
            "project_id": identity_verification["project_id"],
            "host_id": identity_verification["host_id"],
            "host_installation_fingerprint_sha256": identity_verification[
                "host_installation_fingerprint_sha256"
            ],
            "cwd": identity_verification["cwd"],
            "handler": identity_verification["handler"],
            "handler_sha256": identity_verification["handler_sha256"],
            "model": identity_verification["model"],
            "reasoning_effort": identity_verification["reasoning_effort"],
            "sandbox": identity_verification["sandbox"],
            "windows_sandbox": identity_verification["windows_sandbox"],
            "approval_policy": identity_verification["approval_policy"],
            "configured_status": identity_verification["configured_status"],
            "configured_status_phase": identity_verification[
                "configured_status_phase"
            ],
            "exact_config_binding_mode": identity_verification[
                "exact_config_binding_mode"
            ],
            "allowed_dynamic_config_fields": identity_verification[
                "allowed_dynamic_config_fields"
            ],
            "pre_trigger_configured_status": identity_verification[
                "pre_trigger_configured_status"
            ],
            "pre_trigger_config_sha256": identity_verification[
                "pre_trigger_config_sha256"
            ],
            "current_config_sha256": identity_verification[
                "current_config_sha256"
            ],
            "pre_trigger_configuration_observation": identity_verification[
                "pre_trigger_configuration_observation"
            ],
            "configuration_transition_lineage": identity_verification[
                "configuration_transition_lineage"
            ],
            "normalized_automation_definition_sha256": identity_verification[
                "normalized_automation_definition_sha256"
            ],
            "automation_thread_count": identity_verification[
                "automation_thread_count"
            ],
            "qualifying_automation_thread_count": identity_verification[
                "qualifying_automation_thread_count"
            ],
            "activation_history_status": identity_verification[
                "activation_history_status"
            ],
            "activation_count": identity_verification["activation_count"],
            "active_window_seconds": identity_verification[
                "active_window_seconds"
            ],
            "post_runtime_paused_observation_required": identity_verification[
                "post_runtime_paused_observation_required"
            ],
            "post_runtime_paused_observation_verified": identity_verification[
                "post_runtime_paused_observation_verified"
            ],
            "prompt_sha256": identity_verification["prompt_sha256"],
            "provider_actual_status": identity_verification[
                "provider_actual_status"
            ],
            "provider_actual_model": identity_verification[
                "provider_actual_model"
            ],
            "provider_actual_reasoning_effort": identity_verification[
                "provider_actual_reasoning_effort"
            ],
            "thread_created_at": identity_verification["thread_created_at"],
            "thread_updated_at": identity_verification["thread_updated_at"],
            "captured_at": identity_verification["captured_at"],
            "authoritative_plan_bound_at": identity_verification[
                "authoritative_plan_bound_at"
            ],
            "authoritative_release_frozen_at": identity_verification[
                "authoritative_release_frozen_at"
            ],
            "zero_transaction_authority": identity_verification[
                "zero_transaction_authority"
            ],
            "single_use_enforced": identity_verification["single_use_enforced"],
            "replay_scope": identity_verification["replay_scope"],
            "checks": identity_verification["checks"],
        },
        "runtime_mode": "rehearsal",
        "trading_date": trading_date,
        "decision": "passed" if passed else "failed",
        "decision_scope": "runtime_smoke_scenario_only",
        "final_operational_qa_gate": (
            "pending_post_runtime_paused_observation"
        ),
        "final_operational_qa_gate_passed": False,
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
        "decision_scope": artifact["decision_scope"],
        "final_operational_qa_gate": artifact["final_operational_qa_gate"],
        "final_operational_qa_gate_passed": False,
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
                except CliError as exc:
                    if exc.error_code != "immutable_artifact_publish_failed":
                        raise
                    fault_observed = True
                    error_class = (
                        type(exc.__cause__).__name__
                        if isinstance(exc.__cause__, OSError)
                        else type(exc).__name__
                    )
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


def command_paper_decision_submit(args: argparse.Namespace) -> dict[str, Any]:
    at = parse_time(args.at, "Agent 決策時間")
    trading_date = at.date().isoformat()
    expected_strategy_id = "tmf-foreign-options-agreement-only"
    expected_strategy_version = "0.1.0"
    maximum_planned_loss_twd = 4000.0
    permitted_stages = {"experimental_paper", "paper"}

    # The operational GitHub path binds every decision to one immutable,
    # sanitized AWS input snapshot. Legacy local validation may omit this; the
    # operational publisher and Runtime reject an omitted binding.
    input_snapshot_path = getattr(args, "input_snapshot", None)
    input_binding = None
    if input_snapshot_path:
        snapshot_path = Path(input_snapshot_path).resolve()
        try:
            snapshot_path.relative_to(ROOT.resolve())
        except ValueError as exc:
            raise CliError(2, "paper_input_path_invalid", "Paper Input Snapshot 必須位於本次工作區") from exc
        snapshot = load_document(snapshot_path, "Paper Input Snapshot")
        if (
            not isinstance(snapshot, dict)
            or snapshot.get("agent_paper_input_schema_version") != 2
            or snapshot.get("trading_date") != trading_date
            or snapshot.get("phase") != args.phase
            or not isinstance(snapshot.get("operational_release_id"), str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", snapshot["operational_release_id"])
            or not isinstance(snapshot.get("task_context_sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", snapshot["task_context_sha256"])
            or snapshot.get("simulation") is not True
            or snapshot.get("live_effect") != "none"
        ):
            raise CliError(5, "paper_input_invalid", "Paper Input Snapshot 與本次決策不一致")
        premarket_sha = snapshot.get("premarket_decision_sha256")
        if args.phase == "intraday" and (
            not isinstance(premarket_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", premarket_sha)
        ):
            raise CliError(5, "paper_input_premarket_missing", "盤中決策缺少同日盤前決策綁定")
        input_binding = {
            "operational_release_id": snapshot["operational_release_id"],
            "task_context_sha256": snapshot["task_context_sha256"],
            "input_snapshot_sha256": digest(snapshot_path),
        }
        if args.phase == "intraday":
            input_binding["premarket_decision_sha256"] = premarket_sha

    task_context_path = getattr(args, "task_context", None)
    if task_context_path:
        context_path = Path(task_context_path).resolve()
        try:
            context_path.relative_to(ROOT.resolve())
        except ValueError as exc:
            raise CliError(2, "paper_trial_context_path_invalid", "Trial Context 必須位於本次工作區") from exc
        context = load_document(context_path, "Trial Context")
        if (
            not isinstance(context, dict)
            or context.get("trial_context_schema_version") != 1
            or context.get("context_id") != "qualified-single-day-paper-trial"
            or context.get("version") != "1.0.0"
            or context.get("status") != "active"
            or context.get("mode") != "paper"
            or context.get("product") != "TMF"
            or context.get("execution_session") != "day"
            or context.get("trial_date") != trading_date
            or context.get("maximum_total_contracts") != 1
            or not isinstance(context.get("maximum_planned_loss_twd"), (int, float))
            or isinstance(context.get("maximum_planned_loss_twd"), bool)
            or not 0 < float(context["maximum_planned_loss_twd"]) <= 6000
            or not isinstance(context.get("eligible_strategy_id"), str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", context["eligible_strategy_id"])
            or not isinstance(context.get("eligible_strategy_version"), str)
            or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", context["eligible_strategy_version"])
            or context.get("eligible_strategy_stage", "experimental_paper") not in {"experimental_paper", "provisional_paper"}
            or context.get("eligible_strategy_stage") == "provisional_paper" and float(context["maximum_planned_loss_twd"]) > 4000
            or input_binding is None
            or input_binding.get("task_context_sha256") != digest(context_path)
        ):
            raise CliError(5, "paper_trial_context_invalid", "Trial Context 與輸入或風險上限不一致")
        expected_strategy_id = context["eligible_strategy_id"]
        expected_strategy_version = context["eligible_strategy_version"]
        maximum_planned_loss_twd = float(context["maximum_planned_loss_twd"])
        permitted_stages = {context.get("eligible_strategy_stage", "experimental_paper")}
    permitted = {
        "premarket": {"cash", "enter"},
        "intraday": {"hold", "flatten"},
    }
    if args.phase not in permitted or args.action not in permitted[args.phase]:
        raise CliError(2, "paper_decision_phase_invalid", "Paper Decision 的階段與動作不相容")
    requires_strategy = args.action in {"enter", "hold"}
    inherited_premarket = None
    premarket_decision_path = getattr(args, "premarket_decision", None)
    if args.action == "hold" and not premarket_decision_path:
        raise CliError(5, "paper_premarket_decision_required", "盤中續抱必須綁定同日盤前進場決策")
    if args.action == "hold" and premarket_decision_path:
        premarket_path = Path(premarket_decision_path).resolve()
        try:
            premarket_path.relative_to(ROOT.resolve())
        except ValueError as exc:
            raise CliError(2, "paper_premarket_path_invalid", "同日盤前決策必須位於本次工作區") from exc
        inherited_premarket = load_document(premarket_path, "同日盤前決策")
        if (
            not isinstance(inherited_premarket, dict)
            or inherited_premarket.get("agent_paper_decision_schema_version") != 2
            or inherited_premarket.get("trading_date") != trading_date
            or inherited_premarket.get("phase") != "premarket"
            or inherited_premarket.get("action") != "enter"
            or inherited_premarket.get("simulation") is not True
            or inherited_premarket.get("live_effect") != "none"
            or not isinstance(inherited_premarket.get("strategy"), dict)
            or not isinstance(inherited_premarket.get("signal"), dict)
            or inherited_premarket.get("side") not in {"Buy", "Sell"}
            or input_binding is None
            or input_binding.get("premarket_decision_sha256") != digest(premarket_path)
        ):
            raise CliError(5, "paper_premarket_decision_invalid", "盤中持有缺少相符的同日盤前進場決策")
    if requires_strategy:
        if inherited_premarket is not None:
            strategy = inherited_premarket["strategy"]
            signal_binding = inherited_premarket["signal"]
            inherited_side = inherited_premarket["side"]
        elif not args.strategy_id or not args.strategy_version or args.side not in {"Buy", "Sell"} or not args.signal_artifact:
            raise CliError(2, "paper_strategy_required", "這個動作必須指定合格策略、版本與方向")
        else:
            validate_identifier(args.strategy_id, "策略 ID")
            if args.strategy_id != expected_strategy_id or args.strategy_version != expected_strategy_version:
                raise CliError(5, "paper_strategy_binding_invalid", "本輪只允許Context綁定的唯一 Paper 策略與版本")
            if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", args.strategy_version):
                raise CliError(2, "paper_strategy_version_invalid", "策略版本格式無效")
            definition = ROOT / "strategies" / "library" / args.strategy_id / f"{args.strategy_version}.yaml"
            state_path = ROOT / "strategies" / "state" / args.strategy_id / f"{args.strategy_version}.json"
            if not definition.is_file() or not state_path.is_file():
                raise CliError(5, "paper_strategy_missing", "策略定義或狀態不存在")
            state = load_document(state_path, "策略狀態")
            if (
                not isinstance(state, dict)
                or state.get("strategy_id") != args.strategy_id
                or state.get("version") != args.strategy_version
                or state.get("stage") not in permitted_stages
            ):
                raise CliError(5, "paper_strategy_not_eligible", "策略尚未取得 Paper 資格")
            strategy = {
                "strategy_id": args.strategy_id,
                "strategy_version": args.strategy_version,
                "stage": state["stage"],
                "definition_sha256": digest(definition),
                "state_sha256": digest(state_path),
            }

        decision_side = inherited_side if inherited_premarket is not None else args.side
        if inherited_premarket is not None:
            definition = ROOT / "strategies" / "library" / strategy.get("strategy_id", "") / f"{strategy.get('strategy_version', '')}.yaml"
            state_path = ROOT / "strategies" / "state" / strategy.get("strategy_id", "") / f"{strategy.get('strategy_version', '')}.json"
            if (
                strategy.get("strategy_id") != expected_strategy_id
                or strategy.get("strategy_version") != expected_strategy_version
                or strategy.get("stage") not in permitted_stages
                or not definition.is_file()
                or not state_path.is_file()
                or strategy.get("definition_sha256") != digest(definition)
                or strategy.get("state_sha256") != digest(state_path)
                or signal_binding.get("raw_signal") != ("long" if decision_side == "Buy" else "short")
                or signal_binding.get("effective_signal") != signal_binding.get("raw_signal")
            ):
                raise CliError(5, "paper_premarket_decision_invalid", "盤前決策的策略或訊號綁定已漂移")
        else:
            signal_path = Path(args.signal_artifact).resolve()
            try:
                signal_path.relative_to((ROOT / "workspace" / "signals").resolve())
            except ValueError as exc:
                raise CliError(2, "paper_signal_path_invalid", "Paper Signal 必須位於正式 Signal 目錄") from exc
            signal = load_document(signal_path, "Paper Signal")
            detail = signal.get("signal_detail") if isinstance(signal, dict) else None
            guard = detail.get("opening_gap_guard") if isinstance(detail, dict) else None
            stop_distance = detail.get("protective_stop_distance_points") if isinstance(detail, dict) else None
            expected_signal = "long" if decision_side == "Buy" else "short"
            valid_signal = (
                isinstance(signal, dict)
                and signal.get("schema_version") == "1"
                and signal.get("strategy_id") == args.strategy_id
                and signal.get("strategy_version") == args.strategy_version
                and signal.get("strategy_stage") == state["stage"]
                and signal.get("purpose") == "paper"
                and signal.get("as_of") == trading_date
                and signal.get("data_product") == "TMF"
                and signal.get("raw_signal") == expected_signal
                and signal.get("effective_signal") == expected_signal
                and signal.get("portfolio_eligible") is True
                and signal.get("portfolio_decision") is False
                and signal.get("risk_approved") is False
                and signal.get("execution_authorized") is False
                and isinstance(guard, dict)
                and guard.get("execution_date") == trading_date
                and isinstance(guard.get("contract"), str)
                and re.fullmatch(r"[0-9]{6}", guard["contract"])
            )
            try:
                prior_close = float(guard.get("prior_close")) if isinstance(guard, dict) else 0.0
                maximum_gap = float(guard.get("maximum_directional_gap_return")) if isinstance(guard, dict) else -1.0
                stop_distance = float(stop_distance)
            except (TypeError, ValueError):
                valid_signal = False
                prior_close = 0.0
                maximum_gap = -1.0
                stop_distance = 0.0
            if (
                not valid_signal
                or not math.isfinite(prior_close)
                or prior_close <= 0
                or not math.isfinite(maximum_gap)
                or maximum_gap < 0
                or maximum_gap >= 1
                or not math.isfinite(stop_distance)
                or stop_distance <= 0
            ):
                raise CliError(5, "paper_signal_not_eligible", "Paper Signal 與凍結策略、方向、日期或風險上限不一致")
            effective_stop_distance = min(stop_distance, (maximum_planned_loss_twd - 80.0) / 10.0)
            signal_binding = {
                "signal_id": signal.get("signal_id"),
                "artifact_sha256": digest(signal_path),
                "raw_signal": expected_signal,
                "effective_signal": expected_signal,
                "opening_gap_guard": {
                    "execution_date": trading_date,
                    "contract": guard["contract"],
                    "prior_close": prior_close,
                    "maximum_directional_gap_return": maximum_gap,
                },
                "strategy_stop_distance_points": stop_distance,
                "protective_stop_distance_points": effective_stop_distance,
            }
            if not isinstance(signal_binding["signal_id"], str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", signal_binding["signal_id"]):
                raise CliError(5, "paper_signal_not_eligible", "Paper Signal 身分無效")
    else:
        if args.strategy_id or args.strategy_version or args.side or args.signal_artifact:
            raise CliError(2, "paper_no_exposure_binding_invalid", "現金或歸零動作不得夾帶策略與方向")
        strategy = None
        signal_binding = None
    automation_id = (
        "ai-quant-lab-paper-premarket"
        if args.phase == "premarket"
        else "ai-quant-lab-paper-intraday"
    )
    payload: dict[str, Any] = {
        "agent_paper_decision_schema_version": 2,
        "cycle_id": "agent-paper-" + at.strftime("%Y%m%d"),
        "trading_date": trading_date,
        "phase": args.phase,
        "issued_at": at.isoformat(),
        "expires_at": (at + timedelta(minutes=20)).isoformat(),
        "automation_id": automation_id,
        "action": args.action,
        "rationale": args.rationale,
        "origin": "agent",
        "limits": {"maximum_contracts": 1, "maximum_planned_loss_twd": maximum_planned_loss_twd},
        "simulation": True,
        "live_effect": "none",
    }
    if not isinstance(args.rationale, str) or not args.rationale.strip() or args.rationale.strip() != args.rationale:
        raise CliError(2, "paper_rationale_required", "Agent 必須提供決策理由")
    if strategy is not None:
        payload["strategy"] = strategy
        payload["signal"] = signal_binding
        payload["side"] = decision_side
    if input_binding is not None:
        payload["input_binding"] = input_binding
    encoded = (json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    output = getattr(args, "output", None)
    if output:
        target, checksum, replayed = publish_immutable_bytes(Path(output).resolve(), encoded)
        return {
            "decision": str(target),
            "decision_sha256": checksum,
            "cycle_id": payload["cycle_id"],
            "phase": payload["phase"],
            "transport": "local_validated_file",
            "replayed": replayed,
            "aws_sso_required": False,
            "long_lived_aws_key": False,
            "investment_decision": False,
            "risk_approval": False,
            "execution_authorization": False,
            "live_effect": "none",
        }
    raise CliError(2, "paper_output_required", "Paper 決策只能寫入本次 Runner 的本機輸出，再由固定 Workflow 驗證與發布")


def command_paper_daily_prepare(args):
    from tools.ops.lib.daily_release import prepare
    release_id=validate_identifier(args.release_id,"Daily platform release")
    if args.image_digest != os.environ.get("AIQL_IMAGE_DIGEST"):
        raise CliError(5,"daily_image_mismatch","Candidate must use its actual immutable image")
    if Path("/run/aiql-broker/broker.sock").exists() or any(os.environ.get(key) for key in ("FINMIND_TOKEN","SHIOAJI_API_KEY","SHIOAJI_SECRET_KEY","OPENAI_API_KEY","AWS_ACCESS_KEY_ID","AWS_SECRET_ACCESS_KEY","AWS_SESSION_TOKEN")):
        raise CliError(5,"daily_candidate_not_isolated","Candidate preparation requires no Broker or credentials")
    # Exercise the changed execution and safety path in the candidate's exact
    # ARM64 Runtime. All Broker responses and trading days are isolated fixtures.
    native=subprocess.run([str(ROOT/"bin/qa-agentpaperexecution.test"),"-test.v","-test.run","^(TestDaily|TestObservation|TestIntradayQuote|TestSnapshotErrorEnvelope|TestPositionPoll|TestActivePortfolio|TestPortfolioRuntime)"],cwd=ROOT/"tools/ops",capture_output=True,text=True,encoding="utf-8",timeout=90)
    required={"TestDailyManualSelectionRunsACashBThroughOneExecutionPath","TestDailyAIWorkerUsesTheSameProposalAndIndependentSelectorData","TestDailySessionRejectsValidButUnacceptedTransportBeforeBroker","TestDailySafetyResolvesBrokerOwnerWithoutDecisionOrSQLite","TestDailySelectionConvertsWithoutChangingStrategySideOrRegime","TestActivePortfolioProgramBindsOnlyExactActiveStrategyContexts","TestPortfolioRuntimeDayClosePreservesAndAgesMultiDayLane","TestPortfolioRuntimeNightCloseUsesExchangeDateAndDoesNotAgeMultiDayLane","TestPortfolioRuntimeProtectivePollClosesOnlyTriggeredLane","TestPortfolioRuntimePollAcceptsSnapshotCapturedAfterBrokerDelay","TestPortfolioRuntimeRehearsalStopsBeforeBrokerOrderAndCleansIntent","TestSnapshotErrorEnvelopePreservesSafeFailureCode","TestPositionPollRetriesOnlyOneTransportRead","TestPositionPollNeverRetriesCancellationOrFutureEvidence"}
    required.update({"TestDailyInputCapturePreservesPortfolioContext", "TestObservationBrokerCannotMutateExecution", "TestObservationContextsAndArtifactsAreOwnedPerInvocation", "TestIntradayQuoteReadsTheRegisteredMarketEnvelope", "TestPortfolioRuntimeLateDayCloseKeepsMarketBoundaryAndRealEventTime"})
    if native.returncode or set(re.findall(r"(?m)^--- PASS: ([A-Za-z0-9_]+) ",native.stdout)) != required:
        raise CliError(5,"daily_native_rehearsal_failed","Candidate daily execution/safety rehearsal failed")
    original=json.loads(Path(args.original_context).read_bytes())
    at=datetime.now(TAIPEI)
    starts=at.date() + (timedelta(days=1) if at.hour>=14 else timedelta())
    while not is_taifex_trading_date(starts): starts += timedelta(days=1)
    if parse_time(original["expires_at"]) <= datetime.combine(starts,datetime.min.time(),tzinfo=TAIPEI):
        raise CliError(5,"daily_context_expired","Original approved Context expires before the next Paper day")
    preview=subprocess.run([str(ROOT/"bin/quant-cloud-runtime"),"paper-day","roster-preview","--repository-root",str(ROOT),"--db",args.source_db,"--trading-date",starts.isoformat()],capture_output=True,text=True,encoding="utf-8",timeout=60)
    if preview.returncode!=0: raise CliError(5,"daily_roster_unavailable","Canonical roster preview failed")
    observed=json.loads(preview.stdout)
    artifacts,envelope=prepare(ROOT,original,observed["roster"],release_id,args.image_digest,starts.isoformat(),at)
    references=[]
    for relative,raw in artifacts.items():
        path=ROOT/relative;path.parent.mkdir(parents=True,exist_ok=True)
        published=common_publish_immutable_bytes(path,raw)
        references.append({"path":relative,"sha256":published.sha256})
    output=Path(args.output)
    selector_path=ROOT/"workspace/automation/selector/paper-selector-2.0.0.json"
    selector_raw=selector_path.read_bytes()
    try: selector_value=json.loads(selector_raw)
    except ValueError as error: raise CliError(5,"daily_selector_invalid","Candidate selector is not valid JSON") from error
    if selector_value.get("paper_selector_schema_version")!=1 or selector_value.get("version")!="2.0.0":
        raise CliError(5,"daily_selector_invalid","Candidate selector identity is invalid")
    selector_output=output.parent/"selector.json"
    selector_published=common_publish_immutable_bytes(selector_output,selector_raw)
    replay = None
    if getattr(args,"replay_proposal",None):
        replayed=subprocess.run([str(ROOT/"bin/quant-cloud-runtime"),"paper-day","rehearse-selection","--environment","development","--repository-root",str(ROOT),"--db",args.source_db,"--task-context",str(ROOT/envelope["context_reference"]["path"]),"--proposal",args.replay_proposal,"--operation-log-db","/tmp/daily-rehearsal-operation-log.sqlite3"],capture_output=True,text=True,encoding="utf-8",timeout=180)
        if replayed.returncode != 0:
            raise CliError(5,"daily_real_tool_rehearsal_failed",replayed.stderr[-3000:])
        replay=json.loads(replayed.stdout)
        if replay.get("status")!="passed" or replay.get("orders_submitted")!=0 or replay.get("canonical_decision_changed") is not False:
            raise CliError(5,"daily_real_tool_rehearsal_invalid","Isolated replay did not prove its required result")
    result={"portfolio_candidate_schema_version":2,"release_id":release_id,"image_digest":args.image_digest,"starts_on":starts.isoformat(),"context_reference":envelope["context_reference"],"portfolio_program_reference":envelope["portfolio_program_reference"],"portfolio_program":envelope["portfolio_program"],"strategy_context_references":envelope["strategy_context_references"],"manifest_path":envelope["manifest_path"],"entry_path":envelope["entry_path"],"artifacts":references,"selector":{"path":"selector.json","sha256":selector_published.sha256},"roster":observed["roster"],"rejected":observed["rejected"],"paper_changed":False,"live_effect":"none"}
    result["selection_rehearsal"] = replay
    common_publish_immutable_bytes(output,(canonical(result)+"\n").encode("utf-8"))
    return result


def command_paper_trial_prepare(args):
    from tools.ops.lib.paper_trial_candidate import prepare, encoded
    try:
        request = prepare(ROOT, args.strategy, parse_date(args.trial_date), args.image_digest, args.builder, args.qa_owner, datetime.now(TAIPEI))
    except (ValueError, KeyError, OSError) as error:
        raise CliError(4, "paper_candidate_incomplete", str(error)) from error
    published = common_publish_immutable_bytes(Path(args.output).resolve(), encoded(request))
    return {"artifact": str(published.path), "sha256": published.sha256, "release_id": request["release_id"], "replayed": published.replayed, "timers_activated": False, "live_effect": "none"}


def command_paper_trial_switch_capability(args):
    return {"configuration_switch_version": 1, "configuration_files": 5, "image_digest": os.environ.get("AIQL_IMAGE_DIGEST"), "live_effect": "none"}


def command_paper_trial_admit(args):
    """Import reviewed candidate authority and record a fresh canonical control smoke.

    This replaces manual create/freeze/rehearse/activate calls. It never installs
    an active Context or enables a timer; the Host transaction owns that step.
    """
    receipt_path = repository_path(args.receipt, "Candidate receipt")
    receipt = load_document(receipt_path, "Candidate receipt")
    release_id = validate_identifier(receipt.get("release_id"), "Candidate release")
    plan, plan_path, plan_hash = validate_qa_plan_artifact(receipt.get("plan", {}).get("path", ""), expected_release_id=release_id)
    try:
        validate_native_receipt(receipt, plan, ROOT, plan_hash)
    except (TrialQAError, KeyError, TypeError, ValueError) as error:
        raise CliError(5, "trial_native_receipt_invalid", str(error)) from error
    if os.environ.get("AIQL_IMAGE_DIGEST") != receipt.get("image", {}).get("bound_digest"):
        raise CliError(5, "trial_installed_image_mismatch", "Installed executable differs from the reviewed candidate")
    validate_qa_decision_artifact(args.qa_decision, expected_release_id=release_id, expected_target="canary_entry")
    created = command_release_create(argparse.Namespace(db=args.db, manifest=receipt["manifest"]["path"]))
    if created["state"] in {"draft", "frozen"}:
        command_release_freeze(argparse.Namespace(db=args.db, release_id=release_id, qa_plan=str(plan_path)))
    elif created["state"] != "canary":
        raise CliError(5, "trial_release_not_activatable", "Candidate release is no longer activatable")
    rehearsal = repository_path(receipt["rehearsal_context"]["path"], "Canonical control Context")
    canonical_rehearsal = db_path(args).parent / ("paper-switch-control-" + release_id + ".json")
    common_publish_immutable_bytes(canonical_rehearsal, rehearsal.read_bytes())
    try:
        smoke = subprocess.run([str(ROOT / "bin/quant-cloud-runtime"), "paper-day", "rehearse-control", "--environment", "paper", "--repository-root", str(ROOT), "--db", str(db_path(args)), "--task-context", str(canonical_rehearsal)], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=180)
    finally:
        canonical_rehearsal.unlink(missing_ok=True)
    if smoke.returncode != 0:
        raise CliError(5, "trial_canonical_smoke_failed", "Canonical control rehearsal failed")
    admitted = command_release_activate_canary(argparse.Namespace(db=args.db, release_id=release_id, qa_decision=args.qa_decision, preflight=str(receipt_path), configuration_evidence=[str(receipt_path)]))
    return {"release_id": release_id, "state": admitted["state"], "timers_activated": False, "live_effect": "none"}


def command_paper_trial_switch_event(args):
    raw = sys.stdin.read(8193)
    if len(raw) > 8192:
        raise CliError(4, "paper_switch_result_invalid", "Switch result exceeds its bound")
    result = json.loads(raw)
    if result.get("status") not in {"configured_for_one_trial_day", "switch_failed_original_restored", "recovery_required"} or result.get("live_effect") != "none" or result.get("runtime_started") != "not_observed" or result.get("full_cycle_completed") != "not_observed":
        raise CliError(4, "paper_switch_result_invalid", "Invalid configuration-only result")
    if result["status"] == "configured_for_one_trial_day":
        validate_identifier(result.get("strategy_id"), "Switch strategy")
        parse_date(result.get("trial_date"))
        if result.get("configured") is not True or not re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+", str(result.get("strategy_version", ""))) or not re.fullmatch(r"[a-f0-9]{64}", str(result.get("configuration_sha256", ""))) or not re.fullmatch(r"[^\s@]+@sha256:[a-f0-9]{64}", str(result.get("image_digest", ""))):
            raise CliError(4, "paper_switch_result_invalid", "Configuration identity is incomplete")
    with connect(db_path(args)) as connection, immediate(connection):
        if result["status"] == "configured_for_one_trial_day":
            identity = ("strategy_id", "strategy_version", "trial_date", "image_digest", "configuration_sha256")
            for row in connection.execute("SELECT event_id,payload_json FROM runtime_events WHERE event_type='paper.configuration_switch' ORDER BY event_sequence DESC"):
                previous = json.loads(row["payload_json"])
                if previous.get("status") == result["status"] and all(previous.get(key) == result.get(key) for key in identity):
                    return {"event_id": row["event_id"], "idempotent_replay": True, "live_effect": "none"}
        recorded = record_event(connection, event_type="paper.configuration_switch", payload=result)
    return {"event_id": recorded["event_id"], "live_effect": "none"}


def validate_trial_smoke_in_database(connection, receipt, release_id):
    """Admission needs a real canonical smoke, distinct from the candidate event."""
    expected = receipt["rehearsal_context"]["sha256"]
    rows = connection.execute("SELECT * FROM runtime_events WHERE release_id=? AND event_type='paper.agent_control_smoke' ORDER BY event_sequence DESC", (release_id,)).fetchall()
    for row in rows:
        payload = json.loads(row["payload_json"])
        if payload.get("candidate_release_id") == release_id and payload.get("task_context_sha256") == expected and control_rehearsal_checks_valid(payload):
            return
    raise CliError(5, "trial_native_smoke_not_recorded", "This candidate has no verified control smoke in canonical Paper SQLite")


def command_paper_trial_qa_finalize(args: argparse.Namespace) -> dict[str, Any]:
    receipt_path=repository_path(args.receipt,"Native Trial receipt")
    receipt,_,receipt_hash=load_document_snapshot(receipt_path,"Native Trial receipt")
    plan,plan_path,plan_hash=validate_qa_plan_artifact(receipt.get("plan",{}).get("path",""),expected_release_id=args.release_id)
    if args.qa_owner!=plan.get("qa_owner") or args.qa_owner==plan.get("release_builder"):
        raise CliError(5,"trial_qa_owner_mismatch","Finalize must match the independent frozen QA owner")
    try:
        validate_native_receipt(receipt,plan,ROOT,plan_hash)
    except (TrialQAError,KeyError,TypeError,ValueError) as exc:
        raise CliError(5,"trial_native_receipt_invalid",str(exc)) from exc
    source={"operational_qa_result_schema_version":1,"qa_result_id":"trial-native-"+receipt_hash[:20],"created_at":receipt["created_at"],"target":"canary_entry","release_id":args.release_id,"qa_owner":args.qa_owner,"plan":{"path":relative_repo_path(plan_path),"sha256":plan_hash},"scenario_results":[{"scenario_id":s["scenario_id"],"status":"passed","evidence":[{"type":"trial_native_evidence","path":relative_repo_path(receipt_path),"sha256":receipt_hash}]} for s in plan["plan_snapshot"]["scenarios"] if s.get("required") is True and s.get("layer")!="real_market_canary"],"decision":{"result":"passed","can_enter_canary":True,"can_be_operational_ready":False,"blocking_defects":[]},"exit_criteria":{key:True for key in TRIAL_CRITERIA},"authority":{key:False for key in ("capital_changed","risk_limits_changed","broker_authority_changed","paper_scope_expanded","live_authority_changed")}}
    source_path=ROOT/"workspace/qa/results"/(source["qa_result_id"]+".json")
    source_path.parent.mkdir(parents=True,exist_ok=True)
    common_publish_immutable_bytes(source_path,(canonical(source)+"\n").encode("utf-8"))
    result=subprocess.run([sys.executable,"-B",str(ROOT/"tools/report/bin/report.py"),"operational-qa","--result",str(source_path)],cwd=ROOT,env={key:value for key,value in os.environ.items() if key.upper() in {"PATH","HOME","USERPROFILE","SYSTEMROOT","PYTHONUTF8","PYTHONIOENCODING"}},capture_output=True,text=True,encoding="utf-8",timeout=180)
    if result.returncode!=0:
        raise CliError(5,"trial_report_qa_rejected",result.stdout or result.stderr)
    reported=json.loads(result.stdout)
    artifact=reported["data"]["artifact"]
    return {"release_id":args.release_id,"state":"candidate_verified","qa_decision":artifact,"receipt_sha256":receipt_hash,"timers_activated":False,"live_effect":"none"}


def command_paper_trial_qa_candidate(args: argparse.Namespace) -> dict[str, Any]:
    """Run the frozen candidate in its own mounts; never install a Paper release."""
    if os.environ.get("AIQL_TRIAL_QA_ISOLATED") != "1" or str(db_path(args)) != "/var/lib/aiql/runtime.sqlite3":
        raise CliError(4, "trial_candidate_isolation_required", "Candidate QA requires its private container database")
    request_path = Path("/run/aiql-candidate/request.json")
    request_raw = request_path.read_bytes()
    if not 0 < len(request_raw) <= 131072:
        raise CliError(4, "trial_candidate_request_invalid", "Candidate request size is invalid")
    request = json.loads(request_raw)
    release_id = validate_identifier(request.get("release_id"), "Candidate release")
    context_value = request.get("runtime_context", {})
    if request.get("control_schema_version") != 2 or request.get("purpose") != "trial_prepare" or context_value.get("operational_release_id") != release_id or context_value.get("exact_image_digest") != args.image_digest:
        raise CliError(4, "trial_candidate_request_invalid", "Candidate Context and image must match the frozen request")
    context_relative = "workspace/automation/runtime-control/contexts/" + release_id + ".json"
    manifest_relative = "workspace/automation/runtime-control/releases/" + release_id + ".yaml"
    plan_relative = "workspace/qa/scenarios/" + release_id + ".yaml"
    output_relative = args.output
    if request.get("manifest_path") != manifest_relative or not re.fullmatch(r"workspace/qa/evidence/native-trial/[A-Za-z0-9._-]+/[a-f0-9]{32}/tests[.]json", output_relative):
        raise CliError(4, "trial_candidate_path_invalid", "Candidate output or manifest path is invalid")
    if output_relative.split("/")[4] != release_id:
        raise CliError(4, "trial_candidate_path_invalid", "Candidate output belongs to another release")

    def publish(relative, value):
        path = repository_path(relative, "Candidate artifact", must_exist=False)
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = (canonical(value) + "\n").encode("utf-8")
        common_publish_immutable_bytes(path, raw)
        return {"path": relative, "sha256": digest_bytes(raw)}

    active_ref = publish(context_relative, context_value)
    manifest_ref = publish(manifest_relative, request["manifest"])
    manifest, bindings, _ = validate_release_manifest(ROOT / manifest_relative)
    if next((b for b in bindings if b["binding_name"] == "runtime_context"), None) != {"binding_name": "runtime_context", **active_ref}:
        raise CliError(4, "trial_candidate_binding_invalid", "Candidate Context differs from the manifest")
    semantic = validate_trial_release_files(manifest, bindings)
    plan_source = copy.deepcopy(request["qa_plan"])
    plan_source["release"]["manifest"] = manifest_ref
    publish(plan_relative, plan_source)
    clean_env = {key: value for key, value in os.environ.items() if key in {"PATH", "HOME", "PYTHONUTF8", "PYTHONIOENCODING"}}
    planned = subprocess.run([sys.executable, "-B", str(ROOT / "tools/report/bin/report.py"), "operational-qa-plan", "--plan", str(ROOT / plan_relative)], cwd=ROOT, env=clean_env, capture_output=True, text=True, encoding="utf-8", timeout=180)
    if planned.returncode != 0:
        raise CliError(4, "trial_candidate_plan_failed", planned.stdout or planned.stderr)
    plan_path = Path(json.loads(planned.stdout)["data"]["artifact"])
    plan, plan_path, plan_hash = validate_qa_plan_artifact(str(plan_path), expected_release_id=release_id)
    if plan["plan_snapshot"]["acceptance_scope"].get("runtime_context") != active_ref:
        raise CliError(4, "trial_candidate_binding_invalid", "Frozen Plan targets another Context")

    started = datetime.now(TAIPEI).isoformat()
    output_root = Path(output_relative).parent.as_posix()
    rehearsal = {**context_value, "status": "rehearsal", "task_id": "qualified-single-day-paper-trial-rehearsal-" + context_value["trial_date"].replace("-", "")}
    rehearsal_ref = publish(output_root + "/rehearsal-context.json", rehearsal)
    private_context = Path("/var/lib/aiql/rehearsal-context.json")
    common_publish_immutable_bytes(private_context, (canonical(rehearsal) + "\n").encode("utf-8"))
    environment = {**clean_env, "AIQL_IMAGE_DIGEST": args.image_digest}
    smoke = subprocess.run([str(ROOT / "bin/quant-cloud-runtime"), "paper-day", "rehearse-control", "--environment", "paper", "--repository-root", str(ROOT), "--db", str(db_path(args)), "--task-context", str(private_context)], cwd=ROOT, env=environment, capture_output=True, text=True, encoding="utf-8", timeout=180)
    if smoke.returncode != 0:
        raise CliError(4, "trial_candidate_control_failed", smoke.stdout or smoke.stderr)
    with connect(db_path(args)) as connection:
        row = connection.execute("SELECT * FROM runtime_events WHERE event_type='paper.agent_control_smoke' ORDER BY event_sequence DESC LIMIT 1").fetchone()
        payload = json.loads(row["payload_json"]) if row is not None else {}
        if payload.get("candidate_release_id") != release_id or payload.get("task_context_sha256") != rehearsal_ref["sha256"] or not control_rehearsal_checks_valid(payload):
            raise CliError(4, "trial_candidate_control_failed", "Private control trace is absent or invalid")
        native_smoke = {"event_id": row["event_id"], "event_hash": row["event_hash"], "payload": payload}
    tests = run_isolated_tests(ROOT, ROOT / context_relative, ROOT / output_relative, args.image_digest)
    results = json.loads((ROOT / tests["artifact"]).read_bytes())
    document = {
        "trial_native_qa_observation_schema_version": 2, "execution_scope": "candidate_isolated",
        "created_at": datetime.now(TAIPEI).isoformat(), "started_at": started, "completed_at": datetime.now(TAIPEI).isoformat(),
        "release_id": release_id, "manifest": manifest_ref, "plan": {"path": relative_repo_path(plan_path), "sha256": plan_hash},
        "active_context": active_ref, "rehearsal_context": rehearsal_ref, "run_root": output_root,
        "native_smoke": native_smoke, "database_verification": command_db_verify(args),
        "release_verification": {"release_id": release_id, "passed": True, "manifest_match": True, "fingerprint_match": True, "drift": [], "semantic_cross_bindings": semantic, "execution_scope": "candidate_files"},
        "tests": results["tests"], "day_trace": results["day_trace"],
        "groups": {name: {"status": "passed"} for name in ("context_contract", "database", "signal_cost_replay", "control_smoke", "failure_rejection", "day_e2e")},
        "transaction_authority": False, "broker_access": False, "live_effect": "none",
    }
    reference = publish(output_root + "/candidate-results.json", document)
    return {"status": "candidate_tests_passed", "observation": reference, "timers_activated": False, "live_effect": "none"}


def command_paper_trial_preview(args: argparse.Namespace) -> dict[str, Any]:
    """Read-only validation of a disabled future single-day Paper queue."""

    source = repository_path(args.admissions, "Paper Trial admissions")
    admissions = load_document(source, "Paper Trial admissions")
    if not isinstance(admissions, list):
        raise CliError(2, "paper_trial_admissions_invalid", "Paper Trial admissions 必須是陣列")
    try:
        preview = next_trial(admissions, absolute_planned_loss_twd=6000)
    except PaperTrialQueueError as exc:
        raise CliError(4, "paper_trial_admissions_invalid", str(exc)) from exc
    return {
        "admissions_path": relative_repo_path(source),
        "admissions_sha256": digest(source),
        "queue_preview": preview,
        "queue_enabled": False,
        "simulation": True,
        "new_risk": False,
        "live_effect": "none",
    }


def command_provisional_paper_assess(args: argparse.Namespace) -> dict[str, Any]:
    source = repository_path(args.candidate, "Provisional Paper candidate")
    candidate = load_document(source, "Provisional Paper candidate")
    if not isinstance(candidate, dict):
        raise CliError(2, "provisional_candidate_invalid", "Provisional Paper candidate 必須是物件")
    try:
        result = assess_provisional_admission(candidate, absolute_planned_loss_twd=4000)
    except ProvisionalPaperError as exc:
        raise CliError(4, "provisional_candidate_invalid", str(exc)) from exc
    output = Path(args.output).resolve()
    try:
        relative = output.relative_to(ROOT)
    except ValueError as exc:
        raise CliError(2, "provisional_output_invalid", "Provisional admission輸出必須位於Repository") from exc
    if tuple(relative.parts[:3]) != ("workspace", "validation", "provisional-paper"):
        raise CliError(2, "provisional_output_invalid", "Provisional admission輸出必須位於workspace/validation/provisional-paper")
    payload = {"provisional_paper_admission_schema_version": 1, "policy": "rules/provisional-paper-admission-1.0.0.yaml", "candidate_source": {"path": relative_repo_path(source), "sha256": digest(source)}, "assessment": result, "paper_activated": False, "risk_approved": False, "broker_authorized": False, "live_effect": "none"}
    target, checksum, replayed = write_json_immutable(output, payload)
    return {"artifact": relative_repo_path(target), "sha256": checksum, "status": result["status"], "replayed": replayed, "paper_activated": False, "live_effect": "none"}


def command_paper_trial_preview_context(args: argparse.Namespace) -> dict[str, Any]:
    source = repository_path(args.admissions, "Paper Trial admissions")
    admissions = load_document(source, "Paper Trial admissions")
    if not isinstance(admissions, list):
        raise CliError(2, "paper_trial_admissions_invalid", "Paper Trial admissions 必須是陣列")
    try:
        reservation = next_trial(admissions, absolute_planned_loss_twd=6000)
        trial_day = parse_date(args.trial_date, "Trial交易日")
        if not is_taifex_trading_date(trial_day):
            raise CliError(2, "paper_trial_date_invalid", "Trial 必須是TAIFEX交易日")
        reference = reservation.get("qualification_reference")
        if not isinstance(reference, dict):
            raise CliError(4, "paper_trial_qualification_invalid", "Trial 缺少 Qualification 參考")
        qualification_path = repository_path(reference.get("path"), "Trial Qualification")
        if digest(qualification_path) != reference.get("sha256"):
            raise CliError(4, "paper_trial_qualification_invalid", "Trial Qualification 雜湊不一致")
        qualification = load_document(qualification_path, "Trial Qualification")
        assessment = qualification.get("assessment") if isinstance(qualification, dict) else None
        qualified = isinstance(qualification, dict) and qualification.get("decision") == "eligible_for_experimental_paper"
        provisional = (
            isinstance(assessment, dict)
            and assessment.get("qualification_decision") == "eligible_for_provisional_paper_observation"
            and assessment.get("qualification_authority") is False
            and assessment.get("strategy_id") == reservation.get("strategy_id")
            and assessment.get("version") == reservation.get("version")
            and assessment.get("status") in {"pending", "reserved_for_observation", "active_roster"}
            and qualification.get("risk_approved") is False
            and qualification.get("broker_authorized") is False
            and qualification.get("live_effect") == "none"
        )
        if not qualified and not provisional:
            raise CliError(4, "paper_trial_qualification_invalid", "Trial Qualification 不允許Experimental Paper observation")
        signal_config = reservation.get("paper_signal_config_reference")
        if not isinstance(signal_config, dict):
            raise CliError(4, "paper_trial_signal_config_invalid", "Trial 缺少凍結Signal設定")
        signal_config_path = repository_path(signal_config.get("path"), "Trial Signal設定")
        if digest(signal_config_path) != signal_config.get("sha256"):
            raise CliError(4, "paper_trial_signal_config_invalid", "Trial Signal設定雜湊不一致")
        context_builder = prepare_trial_rehearsal_context if args.rehearsal else prepare_trial_context
        decision_path = "workspace/decisions/2026-09-01-provisional-paper-opportunity-activation.md" if provisional else "workspace/decisions/2026-08-29-qualified-single-day-paper-queue.md"
        queue_path = "workspace/automation/contracts/provisional-paper-roster-1.0.0.yaml" if provisional else "workspace/automation/contracts/qualified-single-day-paper-trial-queue-1.0.0.yaml"
        context = context_builder(
            reservation, trial_date=trial_day, release_id=args.release_id,
            image_digest=args.image_digest, decision_sha256=digest(repository_path(decision_path, "Trial Decision")),
            queue_contract_sha256=digest(repository_path(queue_path, "Trial Queue Contract")), now=datetime.now(TAIPEI),
        )
    except PaperTrialQueueError as exc:
        raise CliError(4, "paper_trial_context_invalid", str(exc)) from exc
    return {"queue_preview": reservation, "trial_context": context, "context_sha256": hashlib.sha256((json.dumps(context, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")).hexdigest(), "queue_enabled": False, "new_risk": False, "live_effect": "none"}


def add_common_time(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--at", help="離線測試用ISO-8601含時區時間")


def build_parser() -> Parser:
    parser = Parser(prog="ops")
    parser.add_argument("--db")
    parser.add_argument("--format", choices=["json", "text"], default="json")
    commands = parser.add_subparsers(dest="command", required=True)

    health = commands.add_parser("health")
    health.set_defaults(handler=command_health)

    paper_decision = commands.add_parser("paper-decision")
    paper_decision_commands = paper_decision.add_subparsers(
        dest="paper_decision_command", required=True
    )
    submit_paper_decision = paper_decision_commands.add_parser("submit")
    submit_paper_decision.add_argument("--phase", choices=("premarket", "intraday"), required=True)
    submit_paper_decision.add_argument("--action", choices=("cash", "enter", "hold", "flatten"), required=True)
    submit_paper_decision.add_argument("--rationale", required=True)
    submit_paper_decision.add_argument("--strategy-id")
    submit_paper_decision.add_argument("--strategy-version")
    submit_paper_decision.add_argument("--side", choices=("Buy", "Sell"))
    submit_paper_decision.add_argument("--signal-artifact")
    submit_paper_decision.add_argument("--input-snapshot")
    submit_paper_decision.add_argument("--premarket-decision")
    submit_paper_decision.add_argument("--task-context", help="已驗證的單日Trial Context；未提供時只允許既有固定Paper策略")
    submit_paper_decision.add_argument("--at", help="離線測試用 ISO-8601 含時區時間")
    submit_paper_decision.add_argument(
        "--output", required=True,
        help="只將已驗證的決策封裝為不可變本機 JSON；不觸發 GitHub 或 AWS",
    )
    submit_paper_decision.set_defaults(handler=command_paper_decision_submit)

    daily_prepare=commands.add_parser("paper-daily-prepare")
    daily_prepare.add_argument("--release-id",required=True)
    daily_prepare.add_argument("--image-digest",required=True)
    daily_prepare.add_argument("--original-context",required=True)
    daily_prepare.add_argument("--source-db",required=True)
    daily_prepare.add_argument("--output",required=True)
    daily_prepare.add_argument("--replay-proposal")
    daily_prepare.set_defaults(handler=command_paper_daily_prepare)

    paper_trial = commands.add_parser("paper-trial")
    paper_trial_commands = paper_trial.add_subparsers(dest="paper_trial_command", required=True)
    prepare_trial = paper_trial_commands.add_parser("prepare")
    prepare_trial.add_argument("--strategy", required=True)
    prepare_trial.add_argument("--trial-date", required=True)
    prepare_trial.add_argument("--image-digest", required=True)
    prepare_trial.add_argument("--builder", required=True)
    prepare_trial.add_argument("--qa-owner", required=True)
    prepare_trial.add_argument("--output", required=True)
    prepare_trial.set_defaults(handler=command_paper_trial_prepare)
    switch_capability = paper_trial_commands.add_parser("switch-capability")
    switch_capability.set_defaults(handler=command_paper_trial_switch_capability)
    admit_trial = paper_trial_commands.add_parser("admit")
    admit_trial.add_argument("--receipt", required=True)
    admit_trial.add_argument("--qa-decision", required=True)
    admit_trial.set_defaults(handler=command_paper_trial_admit)
    switch_event = paper_trial_commands.add_parser("switch-event")
    switch_event.set_defaults(handler=command_paper_trial_switch_event)
    preview_trial = paper_trial_commands.add_parser("preview")
    preview_trial.add_argument("--admissions", required=True)
    preview_trial.set_defaults(handler=command_paper_trial_preview)
    preview_context = paper_trial_commands.add_parser("preview-context")
    preview_context.add_argument("--admissions", required=True)
    preview_context.add_argument("--trial-date", required=True)
    preview_context.add_argument("--release-id", required=True)
    preview_context.add_argument("--image-digest", required=True)
    preview_context.add_argument("--rehearsal", action="store_true", help="產生只能供零委託control smoke使用的未來Trial Context")
    preview_context.set_defaults(handler=command_paper_trial_preview_context)
    qa_candidate=paper_trial_commands.add_parser("qa-candidate")
    qa_candidate.add_argument("--output", required=True)
    qa_candidate.add_argument("--image-digest", required=True)
    qa_candidate.set_defaults(handler=command_paper_trial_qa_candidate)
    qa_finalize=paper_trial_commands.add_parser("qa-finalize")
    qa_finalize.add_argument("--release-id",required=True)
    qa_finalize.add_argument("--receipt",required=True)
    qa_finalize.add_argument("--qa-owner",required=True)
    qa_finalize.set_defaults(handler=command_paper_trial_qa_finalize)

    provisional_paper = commands.add_parser("provisional-paper")
    provisional_commands = provisional_paper.add_subparsers(dest="provisional_paper_command", required=True)
    provisional_assess = provisional_commands.add_parser("assess")
    provisional_assess.add_argument("--candidate", required=True)
    provisional_assess.add_argument("--output", required=True)
    provisional_assess.set_defaults(handler=command_provisional_paper_assess)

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
    amend.add_argument("--allow-binding", action="append")
    amend.add_argument("--allow-runtime-image", action="store_true")
    amend.add_argument("--previous-manifest")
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
    authorize_pre_canary = release_commands.add_parser(
        "authorize-pre-canary-smoke"
    )
    authorize_pre_canary.add_argument("--release-id", required=True)
    authorize_pre_canary.add_argument("--bundle-manifest", required=True)
    authorize_pre_canary.add_argument("--runtime-config", required=True)
    authorize_pre_canary.add_argument("--preflight", required=True)
    authorize_pre_canary.add_argument("--actor", required=True)
    authorize_pre_canary.add_argument("--output", required=True)
    authorize_pre_canary.set_defaults(
        handler=command_release_authorize_pre_canary_smoke
    )
    activate = release_commands.add_parser("activate-canary")
    activate.add_argument("--release-id", required=True)
    activate.add_argument("--preflight", required=True)
    activate.add_argument("--configuration-evidence", action="append", required=True)
    activate.add_argument("--qa-decision", required=True)
    activate.set_defaults(handler=command_release_activate_canary)
    activate_experimental = release_commands.add_parser("activate-experimental-paper")
    activate_experimental.add_argument("--release-id", required=True)
    activate_experimental.add_argument("--entry", required=True)
    activate_experimental.add_argument("--task-context", required=True)
    activate_experimental.set_defaults(
        handler=command_release_activate_experimental_paper
    )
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
    payload = common_make_envelope(
        tool="ops",
        command=" ".join(
            str(value)
            for value in [
                getattr(args, "command", None),
                getattr(args, f"{getattr(args, 'command', '')}_command", None),
            ]
            if value
        ),
        run_id=uuid.uuid4().hex,
        timestamp=now(),
        status=status,
        data=data,
        evidence=[],
        warnings=[],
        error=error,
    )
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
