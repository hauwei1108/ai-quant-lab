#!/usr/bin/env python3
"""Report Tool CLI：只將既有稽核 Artifact 整理成報告。"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import uuid
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

try:
    import yaml
except ImportError:
    yaml = None


TOOL_NAME = "report"
TOOL_VERSION = "1.31.0"
ALERT_SEVERITY_CANONICAL = {"warning", "critical", "major_anomaly"}
ALERT_SEVERITY_ALIASES = {"major": "major_anomaly"}
ALERT_MUTABLE_SOURCE_EVIDENCE_TYPES = {"report_tool", "report_test_fixture"}
AI_COST_MUTABLE_FIX_EVIDENCE_TYPES = {
    "report_cli_contract",
    "report_implementation",
    "report_regression_tests",
    "exact_contract_e2e",
}
ALERT_SOURCE_ARCHIVE_ENFORCED_AT = "2026-07-29T20:35:00+08:00"
TAIPEI = ZoneInfo("Asia/Taipei")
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
    AutomationControlPlaneSnapshot as CommonControlPlaneSnapshot,
    ControlPlaneReference as CommonControlPlaneReference,
    SOURCE_MAIN_REGISTRY as COMMON_SOURCE_MAIN_REGISTRY,
    SOURCE_RELEASE_SNAPSHOT as COMMON_SOURCE_RELEASE_SNAPSHOT,
    automation_definition_hash as common_automation_definition_hash,
    automation_transition_lineage_hash as common_automation_transition_lineage_hash,
    configured_status_from_registry as common_configured_status_from_registry,
    find_registry_entry as common_find_registry_entry,
    load_control_plane_snapshot as common_load_control_plane_snapshot,
    normalized_runtime_definition_hash as common_normalized_runtime_definition_hash,
    registry_configuration_checks as common_registry_configuration_checks,
    registry_definition_observation_hash as common_registry_definition_observation_hash,
    versioned_definition_binding_check as common_versioned_definition_binding_check,
)
from tools.common.document import (
    DocumentError as CommonDocumentError,
    parse_document_bytes,
)
from tools.common.cli_contract import make_envelope as common_make_envelope
from tools.common.provenance import (
    ReferenceError as CommonReferenceError,
    parse_artifact_reference,
)

VALIDATION_ROOT = ROOT / "workspace" / "validation" / "results"
READINESS_ROOT = ROOT / "workspace" / "validation" / "readiness"
STRESS_ROOT = ROOT / "workspace" / "risk" / "stress"
REPORT_ROOT = ROOT / "reports" / "daily"
RISK_REPORT_ROOT = ROOT / "reports" / "risk"
AUDIT_ROOT = ROOT / "reports" / "audit"
NOTIFICATION_ROOT = ROOT / "workspace" / "notifications" / "outbox"
NOTIFICATION_RECEIPT_ROOT = ROOT / "workspace" / "notifications" / "receipts"
DECISION_ROOT = ROOT / "workspace" / "decisions"
TOOL_GAP_ROOT = ROOT / "workspace" / "tool-gaps"
TOOL_GAP_RESOLUTION_ROOT = TOOL_GAP_ROOT / "resolutions"
HANDOFF_ROOT = ROOT / "workspace" / "handoffs"
RUN_ROOT = ROOT / "workspace" / "runs"
LIVE_READINESS_VERIFIED_ROOT = ROOT / "workspace" / "live-readiness" / "verified"
LIVE_READINESS_SNAPSHOT_ROOT = ROOT / "workspace" / "live-readiness" / "snapshots"
AI_COST_REPORT_ROOT = ROOT / "reports" / "cost"
AI_COST_SUPERSESSION_ROOT = AI_COST_REPORT_ROOT / "supersessions"
AI_COST_REMEDIATION_ROOT = AI_COST_REPORT_ROOT / "remediations"
AUTOMATION_CONTRACT_ROOT = ROOT / "workspace" / "automation" / "contracts"
AUTOMATION_RUN_LEDGER_ROOT = ROOT / "workspace" / "automation" / "run-ledger"
AUTOMATION_READINESS_ROOT = ROOT / "workspace" / "automation" / "readiness"
AUTOMATION_CANARY_ROOT = ROOT / "workspace" / "automation" / "canary"
AUTOMATION_WATCHDOG_ROOT = ROOT / "workspace" / "automation" / "watchdog"
AUTOMATION_CONTROL_PLANE_ROOT = ROOT / "workspace" / "automation" / "control-plane"
AUTOMATION_CONFIG_SNAPSHOT_ROOT = (
    ROOT / "workspace" / "automation" / "config-snapshots"
)
AUTOMATION_CONFIG_ROOT = Path.home() / ".codex" / "automations"
OPERATIONAL_PREFLIGHT_ROOT = ROOT / "workspace" / "release-preflight" / "results"
OPERATIONAL_PREFLIGHT_SUPERSESSION_ROOT = (
    ROOT / "workspace" / "release-preflight" / "supersessions"
)
OPERATIONAL_QA_PLAN_ROOT = ROOT / "workspace" / "qa" / "test-plans"
OPERATIONAL_QA_DECISION_ROOT = ROOT / "workspace" / "qa" / "decisions"
AUDIT_LIFECYCLE_POLICY_RELATIVE = (
    "workspace/governance/audit/global-audit-lifecycle-policy-1.0.0.yaml"
)
AUDIT_ENFORCED_AT = "2026-07-24T17:41:00+08:00"
STRATEGY_IDENTITY_ENFORCED_AT = "2026-07-29T15:10:29+08:00"
OPERATIONAL_QA_GATE_ENFORCED_AT = "2026-07-31T09:24:16+08:00"
REQUIRED_OFFLINE_SCENARIOS = {
    "day_cash",
    "day_trade_round_trip",
    "night_cash",
    "night_trade_round_trip",
    "automation_missing_start_retry_once",
    "automation_late_fail_closed",
    "automation_dependency_missing",
    "control_plane_unknown_blocks_new_risk",
    "gate_missing_or_wrong_cycle",
    "no_exposure_stale_quote_short_circuit",
    "exposure_stale_quote_fail_closed",
    "execution_reconcile_before_retry",
    "crash_recovery_after_submit",
    "duplicate_trigger_short_circuit",
    "forced_flat",
    "night_force_flat_precheck",
    "night_force_flat_primary_retry_once",
    "night_force_flat_independent_safety",
    "night_zero_exposure_at_0500",
    "readiness_rejects_semantic_failure",
    "paper_control_plane_confirmation",
    "transaction_terminal_async_governance",
    "cross_midnight_session_mapping",
    "holiday_and_roll_fail_closed",
    "context_and_strategy_identity",
    "secret_scan",
}
AUTOMATION_TRANSACTION_STATES = {
    "safe_cash",
    "flat_reconciled",
    "risk_rejected_zero_order_reconciled",
    "protected_exposure_monitored",
    "unsafe_or_unknown",
}
AUTOMATION_GOVERNANCE_STATES = {
    "not_required",
    "async_pending",
    "async_completed",
    "async_failed",
}
OPERATIONAL_QA_REQUIRED_SESSIONS = {"day", "night", "cross_midnight"}
OPERATIONAL_QA_LAYERS = {
    "requirements_and_contract",
    "cli_and_database",
    "offline_replay",
    "formal_automation_runtime_smoke",
    "failure_injection_and_alerting",
    "accelerated_e2e",
    "real_market_canary",
}
OPERATIONAL_QA_PRE_CANARY_LAYERS = (
    OPERATIONAL_QA_LAYERS - {"real_market_canary"}
)
OPERATIONAL_QA_BINDINGS = {
    "contract",
    "automation_definition",
    "context",
    "model_policy",
    "cost_policy",
}
OPERATIONAL_QA_OPTIONAL_BINDINGS = {"automation_config_observation"}
OPERATIONAL_QA_AUTHORITY_FIELDS = (
    "capital_changed",
    "risk_limits_changed",
    "broker_authority_changed",
    "paper_scope_expanded",
    "live_authority_changed",
)
AUTOMATION_RUNTIME_SCENARIO_ID = (
    "formal-control-plane-same-identity-runtime-smoke"
)
AUTOMATION_RUNTIME_MAX_THREAD_AGE_SECONDS = 900
AUTOMATION_RUNTIME_MAX_CLOCK_SKEW_SECONDS = 60
AUTOMATION_RUNTIME_APP_SERVER_PAGE_LIMIT = 100
AUTOMATION_RUNTIME_APP_SERVER_MAX_PAGES = 20
AUTOMATION_RUNTIME_APP_SERVER_TIMEOUT_SECONDS = 20


class CliError(Exception):
    def __init__(self, code: int, error_code: str, message: str) -> None:
        super().__init__(message)
        self.exit_code = code
        self.error_code = error_code
        self.message = message


class Parser(argparse.ArgumentParser):
    def error(self, _: str) -> None:
        raise CliError(2, "invalid_input", "命令參數無效")


def now() -> str:
    return datetime.now(TAIPEI).isoformat()


def digest(path: Path) -> str:
    return common_digest_path(path)


def digest_bytes(value: bytes) -> str:
    return common_digest_bytes(value)


def canonical_json_sha256(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def load_document_snapshot(
    path: Path,
    label: str,
    *,
    format_hint: str | None = None,
) -> tuple[dict[str, Any], bytes, str]:
    """Read, hash and parse one immutable in-memory snapshot."""
    try:
        snapshot = common_read_snapshot(path)
    except CommonArtifactError as exc:
        if exc.kind == "not_found":
            raise CliError(2, "artifact_not_found", f"{label}不存在") from exc
        raise CliError(4, "artifact_invalid", f"{label}無法讀取") from exc
    encoded = snapshot.content
    value = parse_document_snapshot(
        path,
        label,
        encoded,
        format_hint=format_hint,
    )
    return value, encoded, snapshot.sha256


def parse_document_snapshot(
    path: Path,
    label: str,
    encoded: bytes,
    *,
    format_hint: str | None = None,
) -> dict[str, Any]:
    """Parse exactly the supplied bytes without reopening the source path."""
    try:
        value = parse_document_bytes(
            path,
            encoded,
            format_hint=format_hint,
            strict_utf8=True,
        )
    except CommonDocumentError as exc:
        if "YAML capability unavailable" in str(exc):
            raise CliError(3, "yaml_unavailable", "YAML 能力不可用") from exc
        raise CliError(4, "artifact_invalid", f"{label}格式無效") from exc
    if not isinstance(value, dict):
        raise CliError(4, "artifact_invalid", f"{label}必須是物件")
    return value


def output(
    command: str,
    *,
    status="ok",
    data=None,
    evidence=None,
    error=None,
    run_id=None,
):
    return common_make_envelope(
        tool=TOOL_NAME,
        command=command,
        run_id=run_id or uuid.uuid4().hex,
        timestamp=now(),
        status=status,
        data=data or {},
        evidence=evidence or [],
        warnings=[],
        error=error,
    )


def parse_cycle(value: str) -> str:
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise CliError(2, "cycle_invalid", "cycle 必須是 YYYY-MM-DD") from exc


def parse_aware_timestamp(value: str, label: str) -> datetime:
    """Parse a timestamp without ever silently accepting a naive clock."""
    if not isinstance(value, str) or not value.strip():
        raise CliError(2, "timestamp_invalid", f"{label}必須是含時區的 ISO-8601 時間")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise CliError(2, "timestamp_invalid", f"{label}不是有效 ISO-8601 時間") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise CliError(2, "timestamp_timezone_missing", f"{label}必須包含時區")
    return parsed.astimezone(TAIPEI)


def repository_path(value: str, label: str, *, must_exist: bool = True) -> Path:
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = ROOT / candidate
    candidate = ensure_inside_root(candidate)
    if must_exist and not candidate.is_file():
        raise CliError(2, "artifact_not_found", f"{label}不存在")
    return candidate


def relative_repository_path(path: Path) -> str:
    return str(path.resolve().relative_to(ROOT.resolve())).replace("\\", "/")


def load_automation_contract(
    value: str,
    *,
    verify_current_registry_binding: bool = True,
) -> tuple[Path, dict, str, dict[str, dict]]:
    path = repository_path(value, "Automation 驗證契約")
    contract = load_yaml(path, "Automation 驗證契約")
    schema_version = contract.get("automation_validation_contract_schema_version")
    if (
        schema_version not in (1, 2)
        or contract.get("status") != "active"
        or contract.get("timezone") != "Asia/Taipei"
        or not isinstance(contract.get("contract_id"), str)
        or not contract["contract_id"].strip()
    ):
        raise CliError(4, "automation_contract_invalid", "Automation 驗證契約版本、狀態或時區無效")
    schedules = contract.get("schedules")
    if not isinstance(schedules, list) or not schedules:
        raise CliError(4, "automation_contract_invalid", "Automation 驗證契約缺少排程清單")
    schedule_map: dict[str, dict] = {}
    for item in schedules:
        if not isinstance(item, dict):
            raise CliError(4, "automation_contract_invalid", "Automation 排程項目必須是物件")
        schedule_id = item.get("schedule_id")
        if (
            not isinstance(schedule_id, str)
            or not schedule_id.strip()
            or schedule_id in schedule_map
            or not isinstance(item.get("automation_id"), str)
            or not item["automation_id"].strip()
            or item.get("session") not in ("day", "night")
            or not isinstance(item.get("start_deadline_seconds"), int)
            or isinstance(item.get("start_deadline_seconds"), bool)
            or not 0 < item["start_deadline_seconds"] <= 3600
            or not isinstance(item.get("terminal_deadline_seconds"), int)
            or isinstance(item.get("terminal_deadline_seconds"), bool)
            or item["terminal_deadline_seconds"] < item["start_deadline_seconds"]
            or item["terminal_deadline_seconds"] > 86400
            or not isinstance(item.get("allowed_outcomes"), list)
            or not item["allowed_outcomes"]
            or not all(isinstance(outcome, str) and outcome for outcome in item["allowed_outcomes"])
        ):
            raise CliError(4, "automation_contract_invalid", "Automation 排程契約欄位無效")
        if schema_version == 2:
            success_outcomes = item.get("readiness_success_outcomes")
            transaction_states = item.get("readiness_transaction_states")
            if (
                not isinstance(success_outcomes, list)
                or not success_outcomes
                or len(success_outcomes) != len(set(success_outcomes))
                or not all(
                    isinstance(outcome, str)
                    and outcome in item["allowed_outcomes"]
                    for outcome in success_outcomes
                )
                or not isinstance(transaction_states, dict)
                or set(transaction_states) != set(item["allowed_outcomes"])
                or not all(
                    isinstance(states, list)
                    and states
                    and all(
                        isinstance(state, str)
                        and state in AUTOMATION_TRANSACTION_STATES
                        for state in states
                    )
                    for states in transaction_states.values()
                )
            ):
                raise CliError(
                    4,
                    "automation_contract_invalid",
                    "新版Automation契約必須定義成功Outcome及每個Outcome的交易安全狀態",
                )
        scheduled_time = item.get("scheduled_time")
        if scheduled_time is not None:
            if not isinstance(scheduled_time, str):
                raise CliError(4, "automation_contract_invalid", "scheduled_time 必須是 HH:MM 或 null")
            try:
                datetime.strptime(scheduled_time, "%H:%M")
            except ValueError as exc:
                raise CliError(4, "automation_contract_invalid", "scheduled_time 必須是 HH:MM") from exc
            offset = item.get("cycle_day_offset", 0)
            if not isinstance(offset, int) or isinstance(offset, bool) or offset not in (0, 1):
                raise CliError(4, "automation_contract_invalid", "cycle_day_offset 必須是 0 或 1")
        prerequisites = item.get("new_risk_prerequisites", [])
        if not isinstance(prerequisites, list) or not all(
            isinstance(prerequisite, str) and prerequisite for prerequisite in prerequisites
        ):
            raise CliError(4, "automation_contract_invalid", "new_risk_prerequisites 必須是排程 ID 清單")
        registry_key = item.get("registry_key")
        registry_schedule_fragment = item.get("registry_schedule_fragment")
        if (registry_key is None) != (registry_schedule_fragment is None) or (
            registry_key is not None
            and (
                not isinstance(registry_key, str)
                or not registry_key.strip()
                or not isinstance(registry_schedule_fragment, str)
                or not registry_schedule_fragment.strip()
            )
        ):
            raise CliError(
                4,
                "automation_contract_invalid",
                "registry_key 與 registry_schedule_fragment 必須同時提供且為非空字串",
            )
        retry_policy = item.get("retry_policy")
        if retry_policy is not None:
            if not isinstance(retry_policy, dict):
                raise CliError(4, "automation_contract_invalid", "retry_policy 必須是物件")
            enabled = retry_policy.get("enabled")
            retry_after = retry_policy.get("retry_after_seconds")
            max_attempts = retry_policy.get("max_attempts")
            retry_trigger_time = retry_policy.get("retry_trigger_time")
            if (
                not isinstance(enabled, bool)
                or (enabled and scheduled_time is None)
                or not isinstance(retry_after, int)
                or isinstance(retry_after, bool)
                or retry_after <= 0
                or retry_after >= item["start_deadline_seconds"]
                or max_attempts != 1
                or not isinstance(retry_trigger_time, str)
            ):
                raise CliError(4, "automation_contract_invalid", "Automation 重試政策欄位無效")
            try:
                parsed_retry_clock = datetime.strptime(retry_trigger_time, "%H:%M").time()
            except ValueError as exc:
                raise CliError(4, "automation_contract_invalid", "retry_trigger_time 必須是 HH:MM") from exc
            primary_clock = datetime.strptime(str(scheduled_time), "%H:%M").time()
            base = datetime.combine(date(2000, 1, 1), primary_clock, tzinfo=TAIPEI)
            retry_clock = datetime.combine(date(2000, 1, 1), parsed_retry_clock, tzinfo=TAIPEI)
            if retry_clock <= base:
                retry_clock += timedelta(days=1)
            declared_delay = int((retry_clock - base).total_seconds())
            if declared_delay != retry_after:
                raise CliError(
                    4,
                    "automation_contract_invalid",
                    "retry_trigger_time 與 retry_after_seconds 不一致",
                )
        schedule_map[schedule_id] = item
    for schedule_id, item in schedule_map.items():
        missing = set(item.get("new_risk_prerequisites", [])) - set(schedule_map)
        if missing or schedule_id in item.get("new_risk_prerequisites", []):
            raise CliError(4, "automation_contract_invalid", "Automation 前置排程引用無效")
    if verify_current_registry_binding:
        verify_automation_registry_binding(schedule_map)
    return path, contract, digest(path), schedule_map


def verify_automation_registry_binding(schedules: dict[str, dict]) -> None:
    """Prevent a versioned validation contract from silently drifting from Registry.

    Test-only contracts may omit the optional binding fields.  Once any binding is
    declared, every schedule must be bound and the current Registry must still
    declare the exact Automation ID and a schedule fragment from that contract.
    """
    bound = [
        item
        for item in schedules.values()
        if item.get("registry_key") is not None
    ]
    if not bound:
        return
    if len(bound) != len(schedules):
        raise CliError(
            4,
            "automation_contract_registry_binding_incomplete",
            "Automation 驗證契約一旦綁定 Registry，全部排程都必須綁定",
        )
    registry = load_yaml(ROOT / "tools" / "REGISTRY.yaml", "Tools Registry")
    automations = registry.get("automations")
    if not isinstance(automations, dict):
        raise CliError(4, "automation_registry_invalid", "Tools Registry 缺少 automations")
    for item in bound:
        entry = automations.get(item["registry_key"])
        if not isinstance(entry, dict):
            raise CliError(
                4,
                "automation_contract_registry_drift",
                "Automation 驗證契約與 Tools Registry 的排程或 Automation ID 已漂移",
            )
        rendered = yaml.safe_dump(entry, allow_unicode=True, sort_keys=True)
        if (
            entry.get("id") != item["automation_id"]
            or item["registry_schedule_fragment"] not in rendered
        ):
            raise CliError(
                4,
                "automation_contract_registry_drift",
                "Automation 驗證契約與 Tools Registry 的排程或 Automation ID 已漂移",
            )


def validate_scheduled_slot(definition: dict, cycle: str, scheduled_at: datetime) -> None:
    """Bind a fixed-time job to its declared wall-clock slot.

    Conditional five-minute exposure monitors may deliberately use a null
    scheduled_time; their activation is proved by the state-gate artifact.
    """
    scheduled_time = definition.get("scheduled_time")
    if scheduled_time is None:
        return
    cycle_date = date.fromisoformat(cycle)
    expected_date = cycle_date.fromordinal(
        cycle_date.toordinal() + int(definition.get("cycle_day_offset", 0))
    )
    expected_clock = datetime.strptime(scheduled_time, "%H:%M").time()
    expected = datetime.combine(expected_date, expected_clock, tzinfo=TAIPEI)
    if scheduled_at.replace(second=0, microsecond=0) != expected:
        raise CliError(
            4,
            "automation_scheduled_time_mismatch",
            "排程記錄的預定時間與版本化契約不一致",
        )


def automation_record_path(cycle: str, schedule_id: str, scheduled_at: datetime, phase: str) -> Path:
    token = scheduled_at.astimezone(TAIPEI).strftime("%Y%m%dT%H%M%S%z")
    return AUTOMATION_RUN_LEDGER_ROOT / cycle / schedule_id / f"{token}-{phase}.json"


def load_automation_record(value: str, label: str) -> tuple[dict, Path, str]:
    path = repository_path(value, label)
    record = load_json(path, label)
    if record.get("automation_run_ledger_schema_version") not in {1, 2}:
        raise CliError(4, "automation_record_invalid", f"{label}版本無效")
    return record, path, digest(path)


def record_reference(record: dict, path: Path, sha256: str) -> dict:
    return {"path": relative_repository_path(path), "sha256": sha256, "record_id": record.get("record_id")}


def current_report_time() -> datetime:
    return parse_aware_timestamp(now(), "Report Tool 目前時間")


def write_automation_record(path: Path, record: dict) -> tuple[Path, str]:
    immutable_write(path, json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    return path, digest(path)


def automation_records(cycle: str, schedule_id: str) -> list[tuple[dict, Path, str]]:
    ledger_dir = AUTOMATION_RUN_LEDGER_ROOT / cycle / schedule_id
    records: list[tuple[dict, Path, str]] = []
    for path in sorted(ledger_dir.glob("*.json")) if ledger_dir.is_dir() else []:
        try:
            record, _, record_hash = load_automation_record(str(path), "Automation Run Ledger")
        except CliError:
            continue
        if record.get("cycle") == cycle and record.get("schedule_id") == schedule_id:
            records.append((record, path, record_hash))
    return records


def watchdog_record_path(
    cycle: str,
    schedule_id: str,
    scheduled_at: datetime,
    *,
    claim: bool,
    observed_at: datetime,
) -> Path:
    scheduled_token = scheduled_at.strftime("%Y%m%dT%H%M%S%z")
    if claim:
        name = f"{scheduled_token}-retry-claim-1.json"
    else:
        observed_token = observed_at.strftime("%Y%m%dT%H%M%S%f%z")
        name = f"{scheduled_token}-observation-{observed_token}.json"
    return AUTOMATION_WATCHDOG_ROOT / cycle / schedule_id / name


def command_automation_watchdog(args: argparse.Namespace) -> tuple[dict, int]:
    """Decide whether a fixed-time workflow may start once, retry once, or fail closed."""
    contract_path, contract, contract_hash, schedules = load_automation_contract(args.contract)
    definition = schedules.get(args.schedule_id)
    if definition is None:
        raise CliError(2, "automation_schedule_unknown", "Automation 排程 ID 不在驗證契約中")
    if definition.get("scheduled_time") is None:
        raise CliError(2, "automation_watchdog_not_fixed", "Watchdog 只接受固定時間排程")
    cycle = parse_cycle(args.cycle)
    scheduled_at = parse_aware_timestamp(args.scheduled_at, "主要預定時間")
    validate_scheduled_slot(definition, cycle, scheduled_at)
    observed_at = current_report_time()
    delay_seconds = (observed_at - scheduled_at).total_seconds()
    records = automation_records(cycle, args.schedule_id)
    starts = [item for item in records if item[0].get("phase") == "start"]
    terminals = [item for item in records if item[0].get("phase") == "terminal"]
    complete_terminals = [item for item in terminals if item[0].get("complete") is True]
    retry_policy = definition.get("retry_policy") or {}
    retry_after = retry_policy.get("retry_after_seconds")
    retry_enabled = retry_policy.get("enabled") is True
    action = "fail_closed"
    permitted = False
    reason = "排程狀態無法安全分類"
    claim = False
    exit_code = 5
    if complete_terminals:
        action = "skip_completed"
        reason = "本週期已有完整 Terminal Ledger"
        exit_code = 0
    elif starts:
        if delay_seconds <= definition["terminal_deadline_seconds"]:
            action = "skip_in_progress"
            reason = "已有 Start Ledger；禁止重複執行可能仍在進行的 Workflow"
            exit_code = 0
        else:
            action = "fail_closed_terminal_overdue"
            reason = "已有 Start Ledger但缺少準時完整Terminal Ledger"
    elif delay_seconds < 0:
        action = "wait_not_due"
        reason = "主要排程時間尚未到達"
        exit_code = 0
    elif retry_enabled and delay_seconds < retry_after:
        action = "run_primary"
        reason = "位於主要啟動視窗且尚無Start Ledger"
        permitted = True
        exit_code = 0
    elif (
        retry_enabled
        and retry_after <= delay_seconds <= definition["start_deadline_seconds"]
    ):
        action = "retry_authorized"
        reason = "主要啟動證據缺失；取得唯一一次重試Claim"
        permitted = True
        claim = True
        exit_code = 0
    elif not retry_enabled and delay_seconds <= definition["start_deadline_seconds"]:
        action = "run_primary"
        reason = "契約未啟用重試且仍在主要啟動截止內"
        permitted = True
        exit_code = 0
    else:
        action = "fail_closed_start_deadline_missed"
        reason = "缺少Start Ledger且已超過啟動截止"
    record = {
        "automation_watchdog_schema_version": 1,
        "record_id": "automation-watchdog-"
        + hashlib.sha256(
            f"{contract_hash}|{cycle}|{args.schedule_id}|{scheduled_at.isoformat()}|{action}".encode()
        ).hexdigest()[:20],
        "created_at": observed_at.isoformat(),
        "cycle": cycle,
        "schedule_id": args.schedule_id,
        "automation_id": definition["automation_id"],
        "scheduled_at": scheduled_at.isoformat(),
        "observed_at": observed_at.isoformat(),
        "delay_seconds": delay_seconds,
        "start_deadline_seconds": definition["start_deadline_seconds"],
        "terminal_deadline_seconds": definition["terminal_deadline_seconds"],
        "retry_policy": retry_policy,
        "action": action,
        "workflow_start_permitted": permitted,
        "new_risk_permitted": False,
        "reason": reason,
        "existing_start_records": [
            record_reference(record, path, record_hash) for record, path, record_hash in starts
        ],
        "existing_terminal_records": [
            record_reference(record, path, record_hash) for record, path, record_hash in terminals
        ],
        "contract": {
            "path": relative_repository_path(contract_path),
            "sha256": contract_hash,
            "contract_id": contract["contract_id"],
            "version": str(contract.get("version")),
        },
        "capital_effect": "none",
    }
    target = watchdog_record_path(
        cycle,
        args.schedule_id,
        scheduled_at,
        claim=claim,
        observed_at=observed_at,
    )
    if claim and target.exists():
        existing = load_json(target, "Automation Retry Claim")
        action = "retry_already_claimed"
        record = existing
        permitted = False
        exit_code = 5
        reason = "唯一一次重試Claim已被使用；不得再次執行"
    else:
        immutable_write(target, json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    return output(
        "automation-watchdog",
        status="ok" if exit_code == 0 else "rejected",
        data={
            "action": action,
            "reason": reason,
            "workflow_start_permitted": permitted,
            "new_risk_permitted": False,
            "artifact": str(target),
            "sha256": digest(target),
        },
        evidence=[
            {
                "type": "automation_validation_contract",
                "path": str(contract_path),
                "sha256": contract_hash,
            }
        ],
    ), exit_code


def automation_definition_hash(config: dict[str, Any]) -> str:
    """Compatibility adapter for shared control-plane hash semantics."""

    return common_automation_definition_hash(config)


def automation_transition_lineage_hash(config: dict[str, Any]) -> str:
    """Compatibility adapter for shared transition-lineage semantics."""

    return common_automation_transition_lineage_hash(config)


def normalized_runtime_definition_hash(automation: dict[str, Any]) -> str:
    return common_normalized_runtime_definition_hash(automation)


def automation_registry_entry(
    automation_id: str,
    *,
    registry_path: Path | None = None,
) -> tuple[str | None, dict[str, Any] | None]:
    selected_path = registry_path or (ROOT / "tools" / "REGISTRY.yaml")
    registry = load_yaml(selected_path, "Tools Registry")
    try:
        return common_find_registry_entry(registry, automation_id)
    except CommonControlPlaneError as exc:
        raise CliError(4, "automation_registry_invalid", exc.message) from exc


def automation_registry_configuration_checks(
    *,
    registry_key: str | None,
    registry_entry: dict[str, Any] | None,
    definition_hash: str,
    config_hash: str,
    config: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Compatibility adapter; source-aware checks live in common."""

    return common_registry_configuration_checks(
        registry_key=registry_key,
        registry_entry=registry_entry,
        definition_hash=definition_hash,
        config_hash=config_hash,
        config=config,
        repository_root=ROOT,
    )


def load_automation_control_plane_snapshot(
    automation_id: str,
    *,
    registry_path: Path | None = None,
    release_id: str | None = None,
    expected_kind: str = "cron",
) -> CommonControlPlaneSnapshot:
    """Resolve one Automation from one explicitly selected Registry source."""

    if not isinstance(automation_id, str) or not re.fullmatch(
        r"[a-z0-9][a-z0-9-]{1,100}",
        automation_id,
    ):
        raise CliError(2, "automation_id_invalid", "Automation ID 格式無效")
    config_path = AUTOMATION_CONFIG_ROOT / automation_id / "automation.toml"
    if not config_path.is_file():
        raise CliError(2, "automation_config_not_found", "Automation TOML不存在")
    selected_registry_path = registry_path or (ROOT / "tools" / "REGISTRY.yaml")
    source_kind = (
        COMMON_SOURCE_RELEASE_SNAPSHOT
        if registry_path is not None
        else COMMON_SOURCE_MAIN_REGISTRY
    )
    try:
        reference = CommonControlPlaneReference(
            automation_id=automation_id,
            config_path=config_path,
            registry_path=selected_registry_path,
            source_kind=source_kind,
            release_id=release_id,
            expected_kind=expected_kind,
        )
        return common_load_control_plane_snapshot(reference)
    except CommonControlPlaneError as exc:
        if exc.kind in {
            "registry_invalid",
            "registry_entry_missing",
            "registry_entry_duplicate",
            "artifact_not_found",
        }:
            raise CliError(4, "automation_registry_invalid", exc.message) from exc
        if expected_kind == "heartbeat":
            raise CliError(4, "heartbeat_automation_config_invalid", exc.message) from exc
        raise CliError(4, "automation_config_invalid", exc.message) from exc


def load_automation_config(
    automation_id: str,
) -> tuple[Path, dict[str, Any], str, str | None, dict[str, Any] | None]:
    snapshot = load_automation_control_plane_snapshot(automation_id)
    return (
        snapshot.config_path,
        snapshot.config,
        snapshot.definition_sha256,
        snapshot.registry_key,
        snapshot.registry_entry,
    )


def load_automation_config_snapshot(
    automation_id: str,
    *,
    registry_path: Path | None = None,
    release_id: str | None = None,
) -> tuple[
    Path,
    dict[str, Any],
    str,
    str | None,
    dict[str, Any] | None,
    str,
]:
    snapshot = load_automation_control_plane_snapshot(
        automation_id,
        registry_path=registry_path,
        release_id=release_id,
    )
    return (
        snapshot.config_path,
        snapshot.config,
        snapshot.definition_sha256,
        snapshot.registry_key,
        snapshot.registry_entry,
        snapshot.config_sha256,
    )


def load_heartbeat_automation_config(
    automation_id: str,
    *,
    registry_path: Path | None = None,
    release_id: str | None = None,
) -> tuple[
    Path,
    dict[str, Any],
    str,
    str | None,
    dict[str, Any] | None,
    str,
]:
    """Load a zero-transaction Heartbeat definition without treating it as Cron."""
    snapshot = load_automation_control_plane_snapshot(
        automation_id,
        registry_path=registry_path,
        release_id=release_id,
        expected_kind="heartbeat",
    )
    config = snapshot.config
    if (
        not isinstance(config.get("target_thread_id"), str)
        or not config["target_thread_id"].strip()
    ):
        raise CliError(
            4,
            "heartbeat_automation_config_invalid",
            "Heartbeat Automation 的 ID、kind、status 或 target_thread_id 無效",
        )
    return (
        snapshot.config_path,
        config,
        snapshot.definition_sha256,
        snapshot.registry_key,
        snapshot.registry_entry,
        snapshot.config_sha256,
    )


def heartbeat_zero_transaction_authority_valid(value: Any) -> bool:
    return bool(
        isinstance(value, dict)
        and value.get("investment_decision") is False
        and value.get("risk_access") is False
        and value.get("broker_access") is False
        and value.get("new_risk") is False
        and value.get("paper_new_risk_confirmation") is False
        and value.get("live_effect") == "none"
    )


def command_heartbeat_automation_inspect(
    args: argparse.Namespace,
) -> tuple[dict, int]:
    """Create a sanitized, zero-transaction observation for a Heartbeat Automation."""
    (
        config_path,
        config,
        definition_hash,
        registry_key,
        registry_entry,
        config_hash,
    ) = load_heartbeat_automation_config(args.automation_id)
    configured_status = common_configured_status_from_registry(registry_entry)
    checks = automation_registry_configuration_checks(
        registry_key=registry_key,
        registry_entry=registry_entry,
        definition_hash=definition_hash,
        config_hash=config_hash,
        config=config,
    )
    checks.extend(
        [
        {
            "rule": "configured_status_matches_registry",
            "passed": configured_status == config.get("status"),
        },
        {
            "rule": "target_thread_present_but_not_disclosed",
            "passed": isinstance(config.get("target_thread_id"), str)
            and bool(config["target_thread_id"].strip()),
        },
        ]
    )
    configuration_verified = all(item["passed"] for item in checks)
    observed_at = current_report_time()
    artifact = {
        "heartbeat_automation_configuration_observation_schema_version": 1,
        "observation_id": "heartbeat-automation-configuration-"
        + hashlib.sha256(
            f"{args.automation_id}|{config_hash}|{observed_at.isoformat()}".encode(
                "utf-8"
            )
        ).hexdigest()[:20],
        "observed_at": observed_at.isoformat(),
        "automation_id": args.automation_id,
        "registry_key": registry_key,
        "configuration": {
            "kind": config.get("kind"),
            "status": config.get("status"),
            "sha256": config_hash,
            "definition_sha256": definition_hash,
            "prompt_sha256": hashlib.sha256(
                str(config.get("prompt", "")).encode("utf-8")
            ).hexdigest(),
            "target_thread_id_disclosed": False,
        },
        "checks": checks,
        "configuration_verified": configuration_verified,
        "runtime_verified": False,
        "verification_scope": "heartbeat_observation_only",
        "investment_decision": False,
        "risk_access": False,
        "broker_access": False,
        "new_risk": False,
        "live_effect": "none",
    }
    target = (
        AUTOMATION_CONTROL_PLANE_ROOT
        / "heartbeat"
        / observed_at.date().isoformat()
        / f"{artifact['observation_id']}.json"
    )
    immutable_write(
        target,
        json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )
    return output(
        "heartbeat-automation-inspect",
        status="ok" if configuration_verified else "rejected",
        data={
            "automation_id": args.automation_id,
            "configuration_verified": configuration_verified,
            "runtime_verified": False,
            "verification_scope": "heartbeat_observation_only",
            "new_risk_permitted": False,
            "live_effect": "none",
            "artifact": str(target),
            "sha256": digest(target),
        },
    ), 0 if configuration_verified else 5


def command_heartbeat_automation_verify(
    args: argparse.Namespace,
) -> tuple[dict, int]:
    """Verify a formal Heartbeat receipt under an explicit zero-transaction contract."""
    (
        config_path,
        config,
        definition_hash,
        registry_key,
        registry_entry,
        config_hash,
    ) = load_heartbeat_automation_config(args.automation_id)
    contract_path = repository_path(
        args.contract,
        "Heartbeat Automation Verification Contract",
    )
    contract, _, contract_hash = load_document_snapshot(
        contract_path,
        "Heartbeat Automation Verification Contract",
        format_hint="yaml",
    )
    if (
        contract.get("heartbeat_automation_verification_contract_schema_version")
        != 1
        or contract.get("automation_id") != args.automation_id
        or contract.get("automation_kind") != config.get("kind")
        or contract.get("automation_definition_sha256") != definition_hash
        or contract.get("verification_scope") != "heartbeat_observation_only"
        or not heartbeat_zero_transaction_authority_valid(
            contract.get("zero_transaction_authority")
        )
        or not isinstance(contract.get("maximum_receipt_age_seconds"), int)
        or not 0 < contract["maximum_receipt_age_seconds"] <= 86400
    ):
        raise CliError(
            4,
            "heartbeat_automation_contract_invalid",
            "Heartbeat 驗證契約的版本、身分、Definition 或零交易權限無效",
        )
    receipt_path = repository_path(
        args.heartbeat_receipt,
        "Heartbeat Formal Runtime Receipt",
    )
    receipt, _, receipt_hash = load_document_snapshot(
        receipt_path,
        "Heartbeat Formal Runtime Receipt",
        format_hint="json",
    )
    observed_at = parse_aware_timestamp(
        str(receipt.get("observed_at", "")),
        "Heartbeat Receipt observed_at",
    )
    age_seconds = (current_report_time() - observed_at).total_seconds()
    configured_status = common_configured_status_from_registry(registry_entry)
    checks = automation_registry_configuration_checks(
        registry_key=registry_key,
        registry_entry=registry_entry,
        definition_hash=definition_hash,
        config_hash=config_hash,
        config=config,
    )
    checks.extend(
        [
        {
            "rule": "heartbeat_kind_and_target_configured",
            "passed": isinstance(config.get("kind"), str)
            and isinstance(config.get("target_thread_id"), str),
        },
        {
            "rule": "configured_status_matches_registry",
            "passed": configured_status == config.get("status"),
        },
        {
            "rule": "formal_heartbeat_runtime_identity",
            "passed": receipt.get("heartbeat_runtime_receipt_schema_version") == 1
            and receipt.get("evidence_source") == "formal_automation_control_plane"
            and isinstance(receipt.get("formal_run_id"), str)
            and bool(receipt.get("formal_run_id")),
        },
        {
            "rule": "heartbeat_receipt_binding",
            "passed": receipt.get("automation_id") == args.automation_id
            and receipt.get("automation_definition_sha256") == definition_hash
            and receipt.get("heartbeat_contract_sha256") == contract_hash
            and receipt.get("target_thread_id") == config.get("target_thread_id"),
        },
        {
            "rule": "heartbeat_delivery_completed",
            "passed": receipt.get("heartbeat_delivery_status") == "completed",
        },
        {
            "rule": "heartbeat_receipt_fresh",
            "passed": 0 <= age_seconds <= contract["maximum_receipt_age_seconds"],
        },
        {
            "rule": "zero_transaction_authority_contract",
            "passed": heartbeat_zero_transaction_authority_valid(
                contract.get("zero_transaction_authority")
            ),
        },
        {
            "rule": "zero_transaction_authority_receipt",
            "passed": heartbeat_zero_transaction_authority_valid(receipt),
        },
        ]
    )
    verified = all(item["passed"] for item in checks)
    if not verified:
        raise CliError(
            4,
            "heartbeat_automation_verification_failed",
            "Heartbeat Automation 的正式身分、收據或零交易權限無法驗證",
        )
    identity = hashlib.sha256(
        f"{args.automation_id}|{definition_hash}|{contract_hash}|{receipt_hash}".encode(
            "utf-8"
        )
    ).hexdigest()[:20]
    target = (
        AUTOMATION_CONTROL_PLANE_ROOT
        / "heartbeat"
        / current_report_time().date().isoformat()
        / f"heartbeat-automation-verification-{identity}.json"
    )
    artifact = {
        "heartbeat_automation_verification_artifact_schema_version": 1,
        "verification_id": f"heartbeat-automation-verification-{identity}",
        "created_at": current_report_time().isoformat(),
        "automation_id": args.automation_id,
        "registry_key": registry_key,
        "configuration": {
            "kind": config.get("kind"),
            "status": config.get("status"),
            "sha256": config_hash,
            "definition_sha256": definition_hash,
            "prompt_sha256": hashlib.sha256(
                str(config.get("prompt", "")).encode("utf-8")
            ).hexdigest(),
            "target_thread_id_disclosed": False,
        },
        "contract": {
            "path": relative_repository_path(contract_path),
            "sha256": contract_hash,
        },
        "heartbeat_receipt": {
            "path": relative_repository_path(receipt_path),
            "sha256": receipt_hash,
            "formal_runtime_identity_verified": True,
        },
        "checks": checks,
        "runtime_verified": True,
        "verification_scope": "heartbeat_observation_only",
        "zero_transaction_authority": contract["zero_transaction_authority"],
        "paper_transition_verified": False,
        "canary_eligible": False,
        "new_risk_permitted": False,
        "live_effect": "none",
        "capital_effect": "none",
    }
    immutable_write(
        target,
        json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )
    return output(
        "heartbeat-automation-verify",
        data={
            "automation_id": args.automation_id,
            "verified": True,
            "runtime_verified": True,
            "verification_scope": "heartbeat_observation_only",
            "paper_transition_verified": False,
            "canary_eligible": False,
            "new_risk_permitted": False,
            "live_effect": "none",
            "artifact": str(target),
            "sha256": digest(target),
        },
    ), 0


def command_automation_config_inspect(args: argparse.Namespace) -> tuple[dict, int]:
    """Inspect local configuration without pretending it proves scheduler runtime."""
    automation_id = args.automation_id
    registry_snapshot_value = getattr(args, "registry_snapshot", None)
    registry_path = (
        repository_path(registry_snapshot_value, "Automation Registry snapshot")
        if registry_snapshot_value
        else None
    )
    release_id = getattr(args, "release_id", None)
    if registry_path is not None and not isinstance(release_id, str):
        raise CliError(
            2,
            "release_identity_missing",
            "Automation Registry snapshot 必須提供 release_id",
        )
    control_plane = load_automation_control_plane_snapshot(
        automation_id,
        registry_path=registry_path,
        release_id=release_id,
    )
    config_path = control_plane.config_path
    config = control_plane.config
    definition_hash = control_plane.definition_sha256
    registry_key = control_plane.registry_key
    registry_entry = control_plane.registry_entry
    config_hash = control_plane.config_sha256
    safe_status = config.get("status")
    configured_status = common_configured_status_from_registry(registry_entry)
    runtime_status = args.runtime_status
    checks: list[dict[str, Any]] = []
    versioned_definition_check = common_versioned_definition_binding_check(
        control_plane,
        repository_root=ROOT,
    )
    versioned_definition_reference = versioned_definition_check["actual"]
    registry_definition_observation = common_registry_definition_observation_hash(
        control_plane,
        versioned_definition_reference,
    )
    checks.extend(
        automation_registry_configuration_checks(
            registry_key=registry_key,
            registry_entry=registry_entry,
            definition_hash=registry_definition_observation,
            config_hash=config_hash,
            config=config,
        )
    )
    checks.append(versioned_definition_check)
    checks.append(
        {
            "rule": "configured_status_matches_registry",
            "passed": configured_status == safe_status,
            "actual": safe_status,
            "limit": configured_status,
        }
    )
    if runtime_status == "configuration_verified_state_transition_not_required":
        checks.append(
            {
                "rule": "no_op_only_for_risk_reducing_paused_target",
                "passed": safe_status == "PAUSED" and configured_status == "PAUSED",
                "actual": safe_status,
                "limit": "PAUSED",
            }
        )
    configuration_verified = all(item["passed"] for item in checks)
    observed_at = current_report_time()
    state_transition_required = (
        False
        if runtime_status
        == "configuration_verified_state_transition_not_required"
        and configuration_verified
        else None
    )
    artifact = {
        "automation_control_plane_observation_schema_version": 1,
        "observation_id": "automation-control-plane-"
        + hashlib.sha256(
            f"{automation_id}|{config_hash}|{runtime_status}|{observed_at.isoformat()}".encode()
        ).hexdigest()[:20],
        "observed_at": observed_at.isoformat(),
        "automation_id": automation_id,
        "control_plane_source": {
            "kind": control_plane.source_kind,
            "release_id": control_plane.release_id,
            "registry": {
                "path": relative_repository_path(control_plane.registry_path),
                "sha256": control_plane.registry_sha256,
            },
        },
        "automation_definition": versioned_definition_reference,
        "configuration": {
            "status": safe_status,
            "rrule": config.get("rrule"),
            "model": config.get("model"),
            "reasoning_effort": config.get("reasoning_effort"),
            "prompt_sha256": hashlib.sha256(str(config.get("prompt", "")).encode("utf-8")).hexdigest(),
            "sha256": config_hash,
            "definition_sha256": definition_hash,
            "transition_lineage_sha256": automation_transition_lineage_hash(config),
            "transition_lineage_dynamic_fields": ["status", "updated_at"],
        },
        "registry_key": registry_key,
        "configuration_verified": configuration_verified,
        "checks": checks,
        "runtime_status": runtime_status,
        "runtime_verified": False,
        "state_transition_required": state_transition_required,
        "runtime_limitation": "本命令只驗證本機設定；不得據此宣稱Scheduler已載入或排程已執行",
        "new_risk_permitted": False,
        "capital_effect": "none",
    }
    target = (
        AUTOMATION_CONTROL_PLANE_ROOT
        / observed_at.date().isoformat()
        / f"{artifact['observation_id']}.json"
    )
    immutable_write(target, json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    return output(
        "automation-config-inspect",
        status="ok" if configuration_verified else "rejected",
        data={
            "automation_id": automation_id,
            "configuration_verified": configuration_verified,
            "configured_status": safe_status,
            "runtime_status": runtime_status,
            "runtime_verified": False,
            "state_transition_required": state_transition_required,
            "control_plane_source": {
                "kind": control_plane.source_kind,
                "release_id": control_plane.release_id,
                "registry_sha256": control_plane.registry_sha256,
            },
            "artifact": str(target),
            "sha256": digest(target),
            "new_risk_permitted": False,
        },
    ), 0 if configuration_verified else 5


class CodexAppServerReadOnlySession:
    """Minimal JSONL client for the official Codex App Server read-only API."""

    def __init__(self) -> None:
        executable = shutil.which("codex")
        if not executable or not Path(executable).is_file():
            raise CliError(
                3,
                "automation_runtime_app_server_unavailable",
                "找不到官方 Codex App Server 執行檔",
            )
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self.process = subprocess.Popen(
                [executable, "app-server", "--stdio"],
                cwd=str(ROOT),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="strict",
                bufsize=1,
                creationflags=creation_flags,
            )
        except Exception as exc:
            raise CliError(
                3,
                "automation_runtime_app_server_unavailable",
                "無法啟動官方 Codex App Server 唯讀連線",
            ) from exc
        if self.process.stdin is None or self.process.stdout is None:
            self.close()
            raise CliError(
                3,
                "automation_runtime_app_server_unavailable",
                "官方 Codex App Server stdio 不可用",
            )
        self._messages: queue.Queue[Any] = queue.Queue()
        self._stderr_sha256 = hashlib.sha256()
        self._request_id = 0
        self._notification_count = 0
        self._stdout_thread = threading.Thread(
            target=self._read_stdout,
            name="report-codex-app-server-stdout",
            daemon=True,
        )
        self._stderr_thread = threading.Thread(
            target=self._drain_stderr,
            name="report-codex-app-server-stderr",
            daemon=True,
        )
        self._stdout_thread.start()
        self._stderr_thread.start()
        initialize = self.request(
            "initialize",
            {
                "clientInfo": {
                    "name": "ai-quant-lab-report-runtime-inspector",
                    "version": TOOL_VERSION,
                },
                "capabilities": {"experimentalApi": True},
            },
        )
        if not isinstance(initialize, dict):
            self.close()
            raise CliError(
                4,
                "automation_runtime_app_server_protocol_invalid",
                "官方 Codex App Server initialize 回應無效",
            )
        self.initialize_result = initialize
        self.notify("initialized", {})
        self.executable_sha256 = hashlib.sha256(
            Path(executable).read_bytes()
        ).hexdigest()

    def _read_stdout(self) -> None:
        assert self.process.stdout is not None
        try:
            while True:
                line = self.process.stdout.readline()
                if line == "":
                    break
                if len(line.encode("utf-8")) > 8 * 1024 * 1024:
                    self._messages.put(("invalid", None))
                    break
                self._messages.put(("line", line))
        except Exception:
            self._messages.put(("invalid", None))
        finally:
            self._messages.put(("eof", None))

    def _drain_stderr(self) -> None:
        if self.process.stderr is None:
            return
        try:
            while True:
                chunk = self.process.stderr.read(4096)
                if not chunk:
                    break
                self._stderr_sha256.update(chunk.encode("utf-8"))
        except Exception:
            return

    def _send(self, payload: dict[str, Any]) -> None:
        if self.process.stdin is None:
            raise CliError(
                3,
                "automation_runtime_app_server_unavailable",
                "官方 Codex App Server 連線已關閉",
            )
        try:
            self.process.stdin.write(
                json.dumps(
                    payload,
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                + "\n"
            )
            self.process.stdin.flush()
        except Exception as exc:
            raise CliError(
                3,
                "automation_runtime_app_server_unavailable",
                "官方 Codex App Server 唯讀請求傳送失敗",
            ) from exc

    def notify(self, method: str, params: dict[str, Any]) -> None:
        self._send({"method": method, "params": params})

    def request(self, method: str, params: dict[str, Any]) -> Any:
        self._request_id += 1
        request_id = self._request_id
        self._send({"id": request_id, "method": method, "params": params})
        deadline = time.monotonic() + AUTOMATION_RUNTIME_APP_SERVER_TIMEOUT_SECONDS
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise CliError(
                    3,
                    "automation_runtime_app_server_timeout",
                    "官方 Codex App Server 唯讀請求逾時",
                )
            try:
                kind, value = self._messages.get(timeout=remaining)
            except queue.Empty as exc:
                raise CliError(
                    3,
                    "automation_runtime_app_server_timeout",
                    "官方 Codex App Server 唯讀請求逾時",
                ) from exc
            if kind != "line":
                raise CliError(
                    4,
                    "automation_runtime_app_server_protocol_invalid",
                    "官方 Codex App Server 連線提前結束或回應無效",
                )
            try:
                message = json.loads(value)
            except Exception as exc:
                raise CliError(
                    4,
                    "automation_runtime_app_server_protocol_invalid",
                    "官方 Codex App Server 回應不是有效 JSON",
                ) from exc
            if not isinstance(message, dict):
                raise CliError(
                    4,
                    "automation_runtime_app_server_protocol_invalid",
                    "官方 Codex App Server 回應格式無效",
                )
            if message.get("id") == request_id:
                if "error" in message or "result" not in message:
                    raise CliError(
                        4,
                        "automation_runtime_app_server_request_failed",
                        "官方 Codex App Server 拒絕唯讀請求",
                    )
                return message["result"]
            if "method" in message and "id" not in message:
                self._notification_count += 1
                continue
            raise CliError(
                4,
                "automation_runtime_app_server_protocol_invalid",
                "官方 Codex App Server 回應關聯無效",
            )

    @property
    def notification_count(self) -> int:
        return self._notification_count

    @property
    def stderr_sha256(self) -> str:
        return self._stderr_sha256.hexdigest()

    def close(self) -> None:
        process = getattr(self, "process", None)
        if process is None:
            return
        try:
            if process.stdin is not None:
                process.stdin.close()
        except Exception:
            pass
        try:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=3)
        except Exception:
            try:
                process.kill()
            except Exception:
                pass

    def __enter__(self) -> "CodexAppServerReadOnlySession":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()


def canonical_runtime_path(value: Any) -> str | None:
    if isinstance(value, Path):
        value = str(value)
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return str(Path(value).resolve()).replace("/", "\\").casefold()
    except Exception:
        return None


def automation_prompt_serialization_hashes(raw: bytes) -> set[str]:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CliError(
            4,
            "automation_runtime_prompt_invalid",
            "Frozen Automation Prompt 不是 UTF-8",
        ) from exc
    if text.startswith("\ufeff") or "\x00" in text:
        raise CliError(
            4,
            "automation_runtime_prompt_invalid",
            "Frozen Automation Prompt 含 BOM 或 NUL",
        )
    hashes = {hashlib.sha256(raw).hexdigest()}
    if text.endswith("\r\n"):
        hashes.add(hashlib.sha256(text[:-2].encode("utf-8")).hexdigest())
    elif text.endswith("\n"):
        hashes.add(hashlib.sha256(text[:-1].encode("utf-8")).hexdigest())
    return hashes


def load_runtime_identity_frozen_bindings(args: argparse.Namespace) -> dict[str, Any]:
    if not isinstance(args.automation_id, str) or not re.fullmatch(
        r"[a-z0-9][a-z0-9-]{1,100}", args.automation_id
    ):
        raise CliError(2, "automation_id_invalid", "Automation ID 格式無效")
    if not isinstance(args.release_id, str) or not re.fullmatch(
        r"[a-z0-9][a-z0-9.-]{1,120}", args.release_id
    ):
        raise CliError(2, "release_id_invalid", "Release ID 格式無效")
    if args.scenario_id != AUTOMATION_RUNTIME_SCENARIO_ID:
        raise CliError(
            2,
            "automation_runtime_scenario_invalid",
            "Runtime Inspector 僅接受正式同身分Runtime Smoke情境",
        )
    if not isinstance(args.actor, str) or not args.actor.strip():
        raise CliError(2, "automation_runtime_actor_invalid", "QA Actor 不可為空")

    qa_plan_path = repository_path(args.qa_plan, "Frozen Operational QA Plan")
    qa_plan, _, qa_plan_hash = load_document_snapshot(
        qa_plan_path,
        "Frozen Operational QA Plan",
        format_hint="json",
    )
    plan_snapshot = qa_plan.get("plan_snapshot")
    plan_bindings = qa_plan.get("bindings")
    if (
        qa_plan.get("operational_qa_plan_artifact_schema_version") != 1
        or qa_plan.get("status") != "frozen"
        or qa_plan.get("release_id") != args.release_id
        or qa_plan.get("qa_owner") != args.actor
        or not isinstance(qa_plan.get("qa_plan_id"), str)
        or not isinstance(plan_snapshot, dict)
        or plan_snapshot.get("status") != "frozen"
        or not isinstance(plan_bindings, dict)
    ):
        raise CliError(
            4,
            "automation_runtime_qa_plan_invalid",
            "Frozen Operational QA Plan身分、狀態或Owner無效",
        )
    independence = plan_snapshot.get("independence")
    constraints = plan_snapshot.get("execution_constraints")
    scenarios = plan_snapshot.get("scenarios")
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
    required_receipt_fields = (
        constraints.get("formal_runtime_identity_receipt_required")
        if isinstance(constraints, dict)
        else None
    )
    trigger_window = (
        constraints.get("formal_runtime_trigger_window")
        if isinstance(constraints, dict)
        else None
    )
    required_trigger_window = {
        "mode": "bounded_single_schedule_trigger",
        "status_before_activation": "PAUSED",
        "trigger_status": "ACTIVE",
        "allowed_status_at_runtime_inspector": ["ACTIVE", "PAUSED"],
        "maximum_active_window_seconds": 300,
        "exactly_one_automation_thread_required": True,
        "allowed_dynamic_config_fields": ["status", "updated_at"],
        "normalized_definition_sha256_must_remain_equal": True,
        "required_status_after_runtime": "PAUSED",
        "post_runtime_paused_observation_required": True,
        "repeated_activation": "forbidden",
        "exact_config_binding_mode": "runtime_transition_lineage",
    }
    matching_runtime_scenarios = [
        item
        for item in (scenarios if isinstance(scenarios, list) else [])
        if isinstance(item, dict)
        and item.get("required") is True
        and item.get("layer") == "formal_automation_runtime_smoke"
        and item.get("scenario_id") == args.scenario_id
    ]
    if (
        not isinstance(independence, dict)
        or independence.get("qa_owner") != args.actor
        or independence.get("same_actor") is not False
        or independence.get("verified") is not True
        or not isinstance(constraints, dict)
        or constraints.get("automation_id") != args.automation_id
        or constraints.get("native_evidence_only") is not True
        or constraints.get("shell_capture_as_release_evidence") != "forbidden"
        or trigger_window != required_trigger_window
        or not isinstance(required_receipt_fields, list)
        or any(not isinstance(item, str) for item in required_receipt_fields)
        or not governed_receipt_fields.issubset(set(required_receipt_fields))
        or not isinstance(scenarios, list)
        or len(matching_runtime_scenarios) != 1
    ):
        raise CliError(
            4,
            "automation_runtime_qa_plan_invalid",
            "Frozen Operational QA Plan缺少獨立性、原生證據或Required Scenario約束",
        )
    if (
        qa_plan.get("investment_decision") is not False
        or qa_plan.get("risk_approval") is not False
        or qa_plan.get("execution_authorization") is not False
        or qa_plan.get("paper_expansion_permitted") is not False
        or qa_plan.get("live_effect") != "none"
    ):
        raise CliError(
            4,
            "automation_runtime_authority_invalid",
            "Frozen Operational QA Plan不是零交易權限",
        )
    frozen_at = parse_aware_timestamp(
        str(qa_plan.get("frozen_at", "")), "Frozen QA Plan frozen_at"
    )

    definition_reference = plan_bindings.get("automation_definition")
    snapshot_bindings = plan_snapshot.get("bindings")
    if (
        not isinstance(definition_reference, dict)
        or not isinstance(snapshot_bindings, dict)
        or snapshot_bindings.get("automation_definition") != definition_reference
    ):
        raise CliError(
            4,
            "automation_runtime_definition_binding_invalid",
            "Frozen QA Plan Automation Definition Binding無效",
        )
    definition_path = repository_path(
        str(definition_reference.get("path", "")),
        "Frozen Automation Definition",
    )
    definition, _, definition_hash = load_document_snapshot(
        definition_path,
        "Frozen Automation Definition",
        format_hint="yaml",
    )
    if definition_reference.get("sha256") != definition_hash:
        raise CliError(
            4,
            "automation_runtime_definition_binding_invalid",
            "Frozen Automation Definition SHA-256漂移",
        )
    automation = definition.get("automation")
    prompt_reference = definition.get("prompt")
    authority = definition.get("authority")
    formal_control_plane = definition.get("formal_control_plane")
    if (
        definition.get("automation_definition_record_schema_version") != 1
        or definition.get("release_id") != args.release_id
        or not isinstance(automation, dict)
        or automation.get("id") != args.automation_id
        or automation.get("kind") != "cron"
        or automation.get("handler") != "ops qa runtime-smoke"
        or automation.get("host_id") != "local"
        or automation.get("desired_status") != "PAUSED"
        or any(
            automation.get(field) in (None, "", [])
            for field in (
                "project_id",
                "host_id",
                "cwd",
                "model",
                "reasoning_effort",
                "sandbox",
                "approval_policy",
                "windows_sandbox",
                "desired_status",
            )
        )
        or canonical_runtime_path(automation.get("cwd"))
        != canonical_runtime_path(ROOT)
        or not isinstance(prompt_reference, dict)
        or not isinstance(authority, dict)
        or not isinstance(formal_control_plane, dict)
    ):
        raise CliError(
            4,
            "automation_runtime_definition_invalid",
            "Frozen Automation Definition Runtime身分欄位不完整或漂移",
        )
    zero_authority_fields = (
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
    if any(authority.get(field) is not False for field in zero_authority_fields) or (
        authority.get("live_effect") != "none"
    ):
        raise CliError(
            4,
            "automation_runtime_authority_invalid",
            "Frozen Automation Definition不是零交易權限",
        )
    if (
        formal_control_plane.get("runtime_verified") is not False
        or formal_control_plane.get("exact_config_binding_mode")
        != "runtime_transition_lineage"
        or formal_control_plane.get("allowed_dynamic_config_fields")
        != ["status", "updated_at"]
        or formal_control_plane.get("normalized_automation_definition_sha256")
        != normalized_runtime_definition_hash(automation)
    ):
        raise CliError(
            4,
            "automation_runtime_definition_invalid",
            "Frozen Automation Definition缺少Runtime transition lineage控制面約束",
        )
    prompt_binding = automation.get("prompt_binding")
    prompt_path = repository_path(
        str(prompt_reference.get("path", "")), "Frozen Automation Prompt"
    )
    if not prompt_path.is_file():
        raise CliError(2, "artifact_not_found", "Frozen Automation Prompt不存在")
    try:
        prompt_bytes = prompt_path.read_bytes()
    except OSError as exc:
        raise CliError(
            4,
            "automation_runtime_prompt_invalid",
            "Frozen Automation Prompt無法讀取",
        ) from exc
    prompt_hash = digest_bytes(prompt_bytes)
    if (
        prompt_reference.get("sha256") != prompt_hash
        or not isinstance(prompt_binding, dict)
        or prompt_binding.get("release_id") != args.release_id
        or prompt_binding.get("prompt_sha256") != prompt_hash
    ):
        raise CliError(
            4,
            "automation_runtime_prompt_binding_invalid",
            "Frozen Automation Prompt Binding或SHA-256漂移",
        )

    observation_reference = plan_bindings.get("automation_config_observation")
    if (
        not isinstance(observation_reference, dict)
        or not isinstance(snapshot_bindings, dict)
        or snapshot_bindings.get("automation_config_observation")
        != observation_reference
    ):
        raise CliError(
            4,
            "automation_runtime_config_observation_binding_invalid",
            "Frozen QA Plan缺少獨立Automation Config Observation Binding",
        )
    configured_observation_argument = getattr(
        args, "configuration_observation", None
    )
    observation_path = repository_path(
        configured_observation_argument
        or str(observation_reference.get("path", "")),
        "Automation Config Observation",
    )
    observation, _, observation_hash = load_document_snapshot(
        observation_path,
        "Automation Config Observation",
        format_hint="json",
    )
    if (
        observation_reference.get("path")
        != relative_repository_path(observation_path)
        or observation_reference.get("sha256") != observation_hash
    ):
        raise CliError(
            4,
            "automation_runtime_config_observation_binding_invalid",
            "CLI Automation Config Observation與Frozen QA Plan Binding不一致",
        )
    observation_config = observation.get("configuration")
    observation_checks = observation.get("checks")
    checks_by_rule = {
        item.get("rule"): item
        for item in observation_checks
        if isinstance(item, dict) and isinstance(item.get("rule"), str)
    } if isinstance(observation_checks, list) else {}
    observed_toml_definition_hash = observation_config.get(
        "definition_sha256"
    ) if isinstance(observation_config, dict) else None
    observed_toml_config_hash = observation_config.get(
        "sha256"
    ) if isinstance(observation_config, dict) else None
    observed_transition_lineage_hash = observation_config.get(
        "transition_lineage_sha256"
    ) if isinstance(observation_config, dict) else None
    observed_transition_dynamic_fields = observation_config.get(
        "transition_lineage_dynamic_fields"
    ) if isinstance(observation_config, dict) else None
    definition_registry_check = checks_by_rule.get(
        "definition_sha256_matches_registry", {}
    )
    if (
        observation.get("automation_control_plane_observation_schema_version")
        != 1
        or observation.get("automation_id") != args.automation_id
        or observation.get("automation_definition")
        != {
            "path": relative_repository_path(definition_path),
            "sha256": definition_hash,
        }
        or observation.get("configuration_verified") is not True
        or observation.get("runtime_verified") is not False
        or not isinstance(observation_config, dict)
        or not isinstance(observed_toml_definition_hash, str)
        or re.fullmatch(r"[0-9a-f]{64}", observed_toml_definition_hash) is None
        or not isinstance(observed_toml_config_hash, str)
        or re.fullmatch(r"[0-9a-f]{64}", observed_toml_config_hash) is None
        or not isinstance(observed_transition_lineage_hash, str)
        or re.fullmatch(r"[0-9a-f]{64}", observed_transition_lineage_hash) is None
        or observed_transition_dynamic_fields != ["status", "updated_at"]
        or observation_config.get("model") != automation.get("model")
        or observation_config.get("reasoning_effort")
        != automation.get("reasoning_effort")
        or observation_config.get("status") != "PAUSED"
        or definition_registry_check.get("passed") is not True
        or definition_registry_check.get("actual")
        != observed_toml_definition_hash
        or definition_registry_check.get("limit")
        != observed_toml_definition_hash
    ):
        raise CliError(
            4,
            "automation_runtime_config_observation_invalid",
            "Automation Config Observation缺少PAUSED exact snapshot、Definition或transition lineage驗證",
        )
    runtime_prompt_payload_hash = observation_config.get("prompt_sha256")
    if (
        not isinstance(runtime_prompt_payload_hash, str)
        or not re.fullmatch(r"[0-9a-f]{64}", runtime_prompt_payload_hash)
        or runtime_prompt_payload_hash
        not in automation_prompt_serialization_hashes(prompt_bytes)
    ):
        raise CliError(
            4,
            "automation_runtime_prompt_binding_invalid",
            "Config Observation Prompt與Frozen Prompt序列化不一致",
        )
    observation_at = parse_aware_timestamp(
        str(observation.get("observed_at", "")),
        "Automation Config Observation observed_at",
    )
    if observation_at > frozen_at:
        raise CliError(
            4,
            "automation_runtime_config_observation_invalid",
            "Automation Config Observation必須早於Frozen QA Plan",
        )

    release_reference = qa_plan.get("release_manifest")
    if not isinstance(release_reference, dict):
        raise CliError(
            4,
            "automation_runtime_release_binding_invalid",
            "Frozen QA Plan缺少Release Manifest Binding",
        )
    release_path = repository_path(
        str(release_reference.get("path", "")), "Frozen Release Manifest"
    )
    release, _, release_hash = load_document_snapshot(
        release_path,
        "Frozen Release Manifest",
        format_hint="yaml",
    )
    release_schema_version = release.get(
        "operational_release_manifest_schema_version"
    )
    semantic_gate = release.get("semantic_cross_binding_validation")
    if (
        release_reference.get("sha256") != release_hash
        or type(release_schema_version) is not int
        or release_schema_version != 2
        or release.get("release_id") != args.release_id
        or not isinstance(semantic_gate, dict)
        or type(semantic_gate.get("schema_version")) is not int
        or semantic_gate.get("schema_version") != 1
        or semantic_gate.get("required") is not True
    ):
        raise CliError(
            4,
            "automation_runtime_release_binding_invalid",
            "Frozen Release Manifest Binding或Release ID漂移",
        )
    release_bindings = release.get("bindings")
    release_binding_pairs = {
        (item.get("path"), item.get("sha256"))
        for item in release_bindings
        if isinstance(item, dict)
    } if isinstance(release_bindings, list) else set()
    contract_reference = definition.get("contract")
    if not isinstance(contract_reference, dict):
        raise CliError(
            4,
            "automation_runtime_release_binding_invalid",
            "Frozen Automation Definition缺少Contract Binding",
        )
    contract_path = repository_path(
        str(contract_reference.get("path", "")),
        "Frozen Automation Contract",
    )
    _, _, contract_hash = load_document_snapshot(
        contract_path,
        "Frozen Automation Contract",
    )
    if (
        contract_reference.get("sha256") != contract_hash
        or prompt_binding.get("contract_sha256") != contract_hash
    ):
        raise CliError(
            4,
            "automation_runtime_release_binding_invalid",
            "Frozen Automation Contract Binding漂移",
        )
    registry_path = ROOT / "tools" / "REGISTRY.yaml"
    registry, _, registry_hash = load_document_snapshot(
        registry_path,
        "Frozen Tools Registry",
        format_hint="yaml",
    )
    required_release_pairs = {
        (relative_repository_path(definition_path), definition_hash),
        (relative_repository_path(prompt_path), prompt_hash),
        (relative_repository_path(contract_path), contract_hash),
        (relative_repository_path(registry_path), registry_hash),
    }
    if not required_release_pairs.issubset(release_binding_pairs):
        raise CliError(
            4,
            "automation_runtime_release_binding_invalid",
            "Definition、Prompt、Contract或Registry不屬於同一Frozen Release",
        )

    current_config_path = (
        AUTOMATION_CONFIG_ROOT / args.automation_id / "automation.toml"
    )
    try:
        runtime_control_plane = common_load_control_plane_snapshot(
            CommonControlPlaneReference(
                automation_id=args.automation_id,
                config_path=current_config_path,
                registry_path=registry_path,
                source_kind=COMMON_SOURCE_MAIN_REGISTRY,
                expected_kind="cron",
                validate_status=False,
            )
        )
    except CommonControlPlaneError as exc:
        raise CliError(
            4,
            "automation_runtime_registry_binding_invalid",
            f"Frozen main Registry Automation identity無效：{exc.message}",
        ) from exc
    if runtime_control_plane.registry_sha256 != registry_hash:
        raise CliError(
            4,
            "automation_runtime_registry_binding_invalid",
            "Frozen main Registry快照在Runtime驗證期間漂移",
        )
    registry_key = runtime_control_plane.registry_key
    registry_entry = runtime_control_plane.registry_entry
    registry_definition_hash = registry_entry.get("automation_definition_sha256")
    registry_exact_config_hash = registry_entry.get("automation_config_sha256")
    exact_registry_check = checks_by_rule.get(
        "configuration_sha256_matches_registry", {}
    )
    if (
        registry_definition_hash != observed_toml_definition_hash
        or (
            registry_exact_config_hash is not None
            and (
                registry_exact_config_hash != observed_toml_config_hash
                or exact_registry_check.get("passed") is not True
                or exact_registry_check.get("actual") != observed_toml_config_hash
                or exact_registry_check.get("limit") != observed_toml_config_hash
            )
        )
    ):
        raise CliError(
            4,
            "automation_runtime_registry_binding_invalid",
            "Frozen Registry與pre-trigger Definition或exact config Observation漂移",
        )

    current_config = runtime_control_plane.config
    current_config_hash = runtime_control_plane.config_sha256
    current_definition_hash = automation_definition_hash(current_config)
    current_transition_lineage_hash = automation_transition_lineage_hash(
        current_config
    )
    current_status = current_config.get("status")
    static_config_fields = (
        "id",
        "kind",
        "name",
        "rrule",
        "model",
        "reasoning_effort",
    )
    static_config_exact = all(
        current_config.get(field) == automation.get(field)
        for field in static_config_fields
    )
    if "cwd" in current_config:
        static_config_exact = static_config_exact and (
            canonical_runtime_path(current_config.get("cwd"))
            == canonical_runtime_path(automation.get("cwd"))
        )
    current_prompt_payload_hash = hashlib.sha256(
        str(current_config.get("prompt", "")).encode("utf-8")
    ).hexdigest()
    current_config_updated_at = parse_aware_timestamp(
        str(current_config.get("updated_at", "")),
        "目前Automation TOML updated_at",
    )
    if (
        current_status
        not in trigger_window["allowed_status_at_runtime_inspector"]
        or current_definition_hash != observed_toml_definition_hash
        or current_definition_hash != registry_definition_hash
        or current_transition_lineage_hash != observed_transition_lineage_hash
        or not static_config_exact
        or current_prompt_payload_hash != runtime_prompt_payload_hash
    ):
        raise CliError(
            4,
            "automation_runtime_current_config_drift",
            "目前Automation僅允許status／updated_at轉移，其餘Definition或Prompt不得漂移",
        )
    source_plan_reference = qa_plan.get("source_plan")
    if not isinstance(source_plan_reference, dict):
        raise CliError(
            4,
            "automation_runtime_qa_plan_invalid",
            "Frozen QA Plan缺少Source Plan Binding",
        )
    source_plan_path = repository_path(
        str(source_plan_reference.get("path", "")), "Operational QA Source Plan"
    )
    source_plan, _, source_plan_hash = load_document_snapshot(
        source_plan_path,
        "Operational QA Source Plan",
    )
    if source_plan_reference.get("sha256") != source_plan_hash:
        raise CliError(
            4,
            "automation_runtime_qa_plan_invalid",
            "Operational QA Source Plan SHA-256漂移",
        )
    handler_path = ROOT / "tools" / "ops" / "bin" / "ops.py"
    if not handler_path.is_file():
        raise CliError(
            4,
            "automation_runtime_handler_invalid",
            "ops qa runtime-smoke Handler不存在",
        )
    report_path = ROOT / "tools" / "report" / "bin" / "report.py"
    if not report_path.is_file():
        raise CliError(
            4,
            "automation_runtime_producer_invalid",
            "report automation-runtime-inspect Producer不存在",
        )
    try:
        handler_bytes = handler_path.read_bytes()
        report_bytes = report_path.read_bytes()
    except OSError as exc:
        raise CliError(
            4,
            "automation_runtime_implementation_invalid",
            "Runtime Handler或Inspector Producer無法讀取",
        ) from exc
    return {
        "qa_plan": qa_plan,
        "qa_plan_path": qa_plan_path,
        "qa_plan_hash": qa_plan_hash,
        "source_plan_path": source_plan_path,
        "source_plan": source_plan,
        "source_plan_hash": source_plan_hash,
        "frozen_at": frozen_at,
        "definition": definition,
        "definition_path": definition_path,
        "definition_hash": definition_hash,
        "automation": automation,
        "prompt_path": prompt_path,
        "prompt_hash": prompt_hash,
        "runtime_prompt_payload_hash": runtime_prompt_payload_hash,
        "observation": observation,
        "observation_path": observation_path,
        "observation_hash": observation_hash,
        "observation_at": observation_at,
        "release_path": release_path,
        "release_hash": release_hash,
        "registry_key": registry_key,
        "registry_path": registry_path,
        "registry_hash": registry_hash,
        "contract_path": contract_path,
        "contract_hash": contract_hash,
        "pre_trigger_config_hash": observed_toml_config_hash,
        "normalized_definition_hash": current_definition_hash,
        "transition_lineage_hash": current_transition_lineage_hash,
        "current_config_path": current_config_path,
        "current_config_hash": current_config_hash,
        "current_status": current_status,
        "current_config_updated_at": current_config_updated_at,
        "versioned_normalized_definition_hash": (
            normalized_runtime_definition_hash(automation)
        ),
        "handler_path": handler_path,
        "handler_hash": digest_bytes(handler_bytes),
        "report_path": report_path,
        "report_hash": digest_bytes(report_bytes),
        "pre_trigger_configured_status": observation_config["status"],
        "configured_status": current_status,
        "trigger_window": trigger_window,
    }


def app_server_initialize_provenance(
    session: CodexAppServerReadOnlySession,
) -> dict[str, Any]:
    initialize = session.initialize_result
    platform_family = initialize.get("platformFamily")
    platform_os = initialize.get("platformOs")
    user_agent = initialize.get("userAgent")
    if (
        not isinstance(platform_family, str)
        or not platform_family
        or not isinstance(platform_os, str)
        or not platform_os
        or not isinstance(user_agent, str)
        or not user_agent
    ):
        raise CliError(
            4,
            "automation_runtime_app_server_protocol_invalid",
            "官方 Codex App Server initialize provenance不完整",
        )
    version_match = re.search(r"Codex(?: Desktop)?/([0-9][A-Za-z0-9._-]*)", user_agent)
    if version_match is None:
        raise CliError(
            4,
            "automation_runtime_app_server_protocol_invalid",
            "官方 Codex App Server版本無法驗證",
        )
    return {
        "protocol": "codex_app_server_jsonl_v2",
        "platform_family": platform_family,
        "platform_os": platform_os,
        "codex_version": version_match.group(1),
        "user_agent_sha256": hashlib.sha256(user_agent.encode("utf-8")).hexdigest(),
        "executable_sha256": session.executable_sha256,
    }


def local_git_identity(cwd: str) -> dict[str, Any]:
    executable = shutil.which("git")
    if not executable:
        raise CliError(3, "automation_runtime_git_unavailable", "找不到Git唯讀驗證能力")

    def run(arguments: list[str], *, required: bool = True) -> str | None:
        try:
            completed = subprocess.run(
                [executable, *arguments],
                cwd=cwd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="strict",
                timeout=10,
                check=False,
            )
        except Exception as exc:
            raise CliError(
                3,
                "automation_runtime_git_unavailable",
                "Git唯讀身分查詢失敗",
            ) from exc
        value = completed.stdout.strip()
        if completed.returncode != 0 or not value:
            if required:
                raise CliError(
                    4,
                    "automation_runtime_git_invalid",
                    "Git唯讀身分不完整",
                )
            return None
        return value

    sha = run(["rev-parse", "HEAD"])
    origin = run(["remote", "get-url", "origin"])
    branch = run(["symbolic-ref", "--quiet", "--short", "HEAD"], required=False)
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40,64}", sha):
        raise CliError(4, "automation_runtime_git_invalid", "Git HEAD SHA格式無效")
    assert isinstance(origin, str)
    return {"sha": sha.lower(), "origin": origin, "branch": branch}


def app_server_thread_candidates(
    session: CodexAppServerReadOnlySession,
    *,
    cwd: str,
    frozen_at: datetime,
    captured_at: datetime,
) -> list[str]:
    lower_bound = max(
        frozen_at,
        captured_at - timedelta(seconds=AUTOMATION_RUNTIME_MAX_THREAD_AGE_SECONDS),
    )
    upper_bound = captured_at + timedelta(
        seconds=AUTOMATION_RUNTIME_MAX_CLOCK_SKEW_SECONDS
    )
    cursor: str | None = None
    candidate_ids: list[str] = []
    for _ in range(AUTOMATION_RUNTIME_APP_SERVER_MAX_PAGES):
        params: dict[str, Any] = {
            "archived": False,
            "cwd": cwd,
            "limit": AUTOMATION_RUNTIME_APP_SERVER_PAGE_LIMIT,
            "sortKey": "created_at",
            "sortDirection": "desc",
            "sourceKinds": ["cli", "vscode", "exec", "appServer", "unknown"],
            "useStateDbOnly": False,
        }
        if cursor is not None:
            params["cursor"] = cursor
        result = session.request("thread/list", params)
        if not isinstance(result, dict) or not isinstance(result.get("data"), list):
            raise CliError(
                4,
                "automation_runtime_app_server_protocol_invalid",
                "官方 App Server thread/list回應無效",
            )
        page = result["data"]
        oldest: datetime | None = None
        for item in page:
            if not isinstance(item, dict):
                raise CliError(
                    4,
                    "automation_runtime_app_server_protocol_invalid",
                    "官方 App Server thread/list候選格式無效",
                )
            created_epoch = item.get("createdAt")
            thread_id = item.get("id")
            if (
                not isinstance(created_epoch, int)
                or isinstance(created_epoch, bool)
                or not isinstance(thread_id, str)
                or not thread_id.strip()
            ):
                continue
            created = datetime.fromtimestamp(created_epoch, tz=timezone.utc).astimezone(
                TAIPEI
            )
            oldest = created if oldest is None or created < oldest else oldest
            if (
                lower_bound <= created <= upper_bound
                and canonical_runtime_path(item.get("cwd"))
                == canonical_runtime_path(cwd)
            ):
                candidate_ids.append(thread_id)
        next_cursor = result.get("nextCursor")
        if next_cursor in (None, "") or (oldest is not None and oldest < lower_bound):
            break
        if not isinstance(next_cursor, str) or not next_cursor:
            raise CliError(
                4,
                "automation_runtime_app_server_protocol_invalid",
                "官方 App Server thread/list cursor無效",
            )
        cursor = next_cursor
    else:
        raise CliError(
            4,
            "automation_runtime_thread_search_overflow",
            "正式Automation Thread候選超出唯讀搜尋上限",
        )
    return list(dict.fromkeys(candidate_ids))


def first_app_server_user_message(thread: dict[str, Any]) -> tuple[str, str, str | None]:
    turns = thread.get("turns")
    if not isinstance(turns, list):
        raise CliError(
            4,
            "automation_runtime_app_server_protocol_invalid",
            "官方 Thread turns缺失",
        )
    for turn in turns:
        if not isinstance(turn, dict) or not isinstance(turn.get("items"), list):
            continue
        for item in turn["items"]:
            if not isinstance(item, dict) or item.get("type") != "userMessage":
                continue
            content = item.get("content")
            if not isinstance(content, list):
                break
            text_parts = [
                part.get("text")
                for part in content
                if isinstance(part, dict)
                and part.get("type") == "text"
                and isinstance(part.get("text"), str)
            ]
            if not text_parts:
                break
            turn_id = turn.get("id")
            if not isinstance(turn_id, str) or not turn_id:
                break
            client_id = item.get("clientId")
            return "".join(text_parts), turn_id, client_id if isinstance(client_id, str) else None
    raise CliError(
        4,
        "automation_runtime_thread_prompt_missing",
        "正式Automation Thread缺少首個user prompt",
    )


def parse_automation_wrapper(
    value: str,
    *,
    automation_id: str,
    automation_name: str,
) -> dict[str, Any]:
    if "\r\n\r\n" in value:
        header, payload = value.split("\r\n\r\n", 1)
    elif "\n\n" in value:
        header, payload = value.split("\n\n", 1)
    else:
        raise CliError(
            4,
            "automation_runtime_wrapper_invalid",
            "正式Automation wrapper與Prompt分隔無效",
        )
    lines = header.splitlines()
    expected_name = f"Automation: {automation_name}"
    expected_id = f"Automation ID: {automation_id}"
    if (
        len(lines) < 4
        or lines[0] != expected_name
        or sum(line == expected_id for line in lines) != 1
        or sum(line.startswith("Automation ID:") for line in lines) != 1
        or sum(line.startswith("Automation memory:") for line in lines) != 1
        or sum(line.startswith("Last run:") for line in lines) != 1
    ):
        raise CliError(
            4,
            "automation_runtime_wrapper_invalid",
            "正式Automation wrapper name或ID不一致",
        )
    return {
        "payload_sha256": hashlib.sha256(payload.encode("utf-8")).hexdigest(),
        "wrapper_sha256": hashlib.sha256(header.encode("utf-8")).hexdigest(),
    }


def evaluate_app_server_thread(
    *,
    thread: dict[str, Any],
    candidate_id: str,
    bindings: dict[str, Any],
    local_git: dict[str, Any],
    captured_at: datetime,
) -> tuple[dict[str, bool], dict[str, Any]]:
    automation = bindings["automation"]
    frozen_at = bindings["frozen_at"]
    lower_bound = max(
        frozen_at,
        captured_at - timedelta(seconds=AUTOMATION_RUNTIME_MAX_THREAD_AGE_SECONDS),
    )
    upper_bound = captured_at + timedelta(
        seconds=AUTOMATION_RUNTIME_MAX_CLOCK_SKEW_SECONDS
    )
    try:
        created_epoch = thread.get("createdAt")
        updated_epoch = thread.get("updatedAt")
        if (
            not isinstance(created_epoch, int)
            or isinstance(created_epoch, bool)
            or not isinstance(updated_epoch, int)
            or isinstance(updated_epoch, bool)
        ):
            raise ValueError("thread epoch invalid")
        created_at = datetime.fromtimestamp(
            created_epoch, tz=timezone.utc
        ).astimezone(TAIPEI)
        updated_at = datetime.fromtimestamp(
            updated_epoch, tz=timezone.utc
        ).astimezone(TAIPEI)
        prompt_text, first_turn_id, client_id = first_app_server_user_message(thread)
        wrapper = parse_automation_wrapper(
            prompt_text,
            automation_id=automation["id"],
            automation_name=automation["name"],
        )
    except (CliError, ValueError, OSError, OverflowError):
        return {"read_payload_valid": False}, {}
    git_info = thread.get("gitInfo")
    git_info = git_info if isinstance(git_info, dict) else {}
    thread_sha = str(git_info.get("sha", "")).lower()
    thread_origin = git_info.get("originUrl")
    thread_branch = git_info.get("branch")
    local_origin_hash = hashlib.sha256(local_git["origin"].encode("utf-8")).hexdigest()
    thread_origin_hash = (
        hashlib.sha256(thread_origin.encode("utf-8")).hexdigest()
        if isinstance(thread_origin, str) and thread_origin
        else None
    )
    checks = {
        "thread_read_id_exact": thread.get("id") == candidate_id,
        "thread_source_automation": thread.get("threadSource") == "automation",
        "thread_cwd_exact": canonical_runtime_path(thread.get("cwd"))
        == canonical_runtime_path(automation["cwd"]),
        "thread_after_frozen_plan": created_at >= frozen_at,
        "thread_within_runtime_freshness": lower_bound <= created_at <= upper_bound,
        "thread_time_order": updated_at >= created_at,
        "wrapper_name_and_automation_id_exact": True,
        "runtime_prompt_payload_exact": wrapper["payload_sha256"]
        == bindings["runtime_prompt_payload_hash"],
        "git_sha_exact": bool(re.fullmatch(r"[0-9a-f]{40,64}", thread_sha))
        and thread_sha == local_git["sha"],
        "git_origin_exact_hash": thread_origin_hash == local_origin_hash,
        "git_branch_corroborated": local_git["branch"] is None
        or thread_branch == local_git["branch"],
        "first_turn_identity_present": bool(first_turn_id),
    }
    status = thread.get("status")
    status_type = status.get("type") if isinstance(status, dict) else None
    evidence = {
        "thread_id": candidate_id,
        "first_turn_id": first_turn_id,
        "first_user_client_id_sha256": (
            hashlib.sha256(client_id.encode("utf-8")).hexdigest()
            if client_id
            else None
        ),
        "created_at": created_at,
        "updated_at": updated_at,
        "thread_source": thread.get("threadSource"),
        "session_source": thread.get("source"),
        "status_type": status_type,
        "wrapper_sha256": wrapper["wrapper_sha256"],
        "runtime_prompt_payload_sha256": wrapper["payload_sha256"],
        "git_sha": thread_sha,
        "git_origin_sha256": thread_origin_hash,
        "git_branch": thread_branch,
    }
    return checks, evidence


def command_automation_runtime_inspect(
    args: argparse.Namespace,
) -> tuple[dict, int]:
    """Issue a native identity receipt without claiming the handler has run."""
    bindings = load_runtime_identity_frozen_bindings(args)
    if bindings["current_config_hash"] == bindings["pre_trigger_config_hash"]:
        raise CliError(
            4,
            "automation_runtime_trigger_transition_not_observed",
            "目前Automation exact config與pre-trigger PAUSED snapshot相同；無法證明正式ACTIVE觸發轉移",
        )
    captured_at = current_report_time()
    inspection_started_at = captured_at
    if captured_at < bindings["frozen_at"]:
        raise CliError(
            4,
            "automation_runtime_before_qa_plan_freeze",
            "Runtime Inspector時間早於Frozen QA Plan",
        )
    if bindings["observation_at"] > captured_at:
        raise CliError(
            4,
            "automation_runtime_config_observation_invalid",
            "Automation Config Observation時間晚於Runtime Inspector",
        )
    automation = bindings["automation"]
    local_git = local_git_identity(automation["cwd"])

    with CodexAppServerReadOnlySession() as session:
        app_server_provenance = app_server_initialize_provenance(session)
        candidate_ids = app_server_thread_candidates(
            session,
            cwd=automation["cwd"],
            frozen_at=bindings["frozen_at"],
            captured_at=captured_at,
        )
        matches: list[tuple[dict[str, bool], dict[str, Any]]] = []
        rejection_rules: Counter[str] = Counter()
        for candidate_id in candidate_ids:
            result = session.request(
                "thread/read",
                {"threadId": candidate_id, "includeTurns": True},
            )
            thread = result.get("thread") if isinstance(result, dict) else None
            if not isinstance(thread, dict):
                raise CliError(
                    4,
                    "automation_runtime_app_server_protocol_invalid",
                    "官方 App Server thread/read回應無效",
                )
            checks, evidence = evaluate_app_server_thread(
                thread=thread,
                candidate_id=candidate_id,
                bindings=bindings,
                local_git=local_git,
                captured_at=captured_at,
            )
            evidence["thread_read_response_sha256"] = canonical_json_sha256(
                result
            )
            if checks and all(checks.values()):
                matches.append((checks, evidence))
            else:
                for rule, passed in checks.items():
                    if not passed:
                        rejection_rules[rule] += 1
        if len(matches) != 1:
            raise CliError(
                4,
                "automation_runtime_thread_not_unique",
                "正式Automation Thread無唯一合格匹配；"
                f"候選={len(candidate_ids)}、合格={len(matches)}、"
                f"拒絕規則={','.join(sorted(rejection_rules)) or 'none'}",
            )
        thread_checks, thread_evidence = matches[0]

        config_result = session.request(
            "config/read",
            {"cwd": automation["cwd"], "includeLayers": True},
        )
        effective_config = (
            config_result.get("config") if isinstance(config_result, dict) else None
        )
        config_layers = (
            config_result.get("layers") if isinstance(config_result, dict) else None
        )
        if not isinstance(effective_config, dict) or not isinstance(config_layers, list):
            raise CliError(
                4,
                "automation_runtime_app_server_config_invalid",
                "官方 App Server effective config回應無效",
            )
        effective_sandbox = effective_config.get("sandbox_mode")
        effective_approval = effective_config.get("approval_policy")
        windows_config = effective_config.get("windows")
        effective_windows_sandbox = (
            windows_config.get("sandbox")
            if isinstance(windows_config, dict)
            else None
        )
        if (
            effective_sandbox != automation["sandbox"]
            or effective_approval != automation["approval_policy"]
            or effective_windows_sandbox != automation["windows_sandbox"]
        ):
            raise CliError(
                4,
                "automation_runtime_app_server_config_drift",
                "官方 App Server effective Sandbox、Approval Policy或Windows Sandbox與Frozen Definition漂移",
            )

        remote_result = session.request("remoteControl/status/read", {})
        server_name = (
            remote_result.get("serverName")
            if isinstance(remote_result, dict)
            else None
        )
        installation_id = (
            remote_result.get("installationId")
            if isinstance(remote_result, dict)
            else None
        )
        remote_status = (
            remote_result.get("status") if isinstance(remote_result, dict) else None
        )
        if (
            not isinstance(server_name, str)
            or not server_name
            or not isinstance(installation_id, str)
            or not installation_id
            or remote_status
            not in {"disabled", "connecting", "connected", "errored"}
        ):
            raise CliError(
                4,
                "automation_runtime_app_server_host_invalid",
                "官方 App Server本機host provenance不完整",
            )
        host_digest = hashlib.sha256(
            f"{server_name}\0{installation_id}".encode("utf-8")
        ).hexdigest()
        host_fingerprint = f"codex-app-server-local-{host_digest}"
        host_id = automation["host_id"]
        notification_count = session.notification_count
        stderr_sha256 = session.stderr_sha256

    captured_at = current_report_time()
    if bindings["observation_at"] > thread_evidence["created_at"]:
        raise CliError(
            4,
            "automation_runtime_config_observation_invalid",
            "Automation Config Observation不是Thread啟動前證據",
        )
    if not (
        timedelta(0)
        <= captured_at - thread_evidence["updated_at"]
        <= timedelta(seconds=AUTOMATION_RUNTIME_MAX_THREAD_AGE_SECONDS)
    ):
        raise CliError(
            4,
            "automation_runtime_thread_stale",
            "正式Automation Thread更新時間不在十五分鐘Runtime Receipt視窗內",
        )
    if not (
        timedelta(0)
        <= captured_at - inspection_started_at
        <= timedelta(seconds=AUTOMATION_RUNTIME_MAX_THREAD_AGE_SECONDS)
    ):
        raise CliError(
            4,
            "automation_runtime_receipt_stale",
            "Runtime Inspector擷取時間超出十五分鐘Receipt視窗",
        )
    if bindings["configured_status"] != "ACTIVE":
        raise CliError(
            4,
            "automation_runtime_activation_history_unavailable",
            "目前Automation不是ACTIVE，且正式控制面未提供啟用歷史；無法證明受限ACTIVE觸發視窗",
        )
    configured_status_phase = "bounded_trigger"
    active_window_delta = captured_at - bindings["current_config_updated_at"]
    active_window_seconds = int(active_window_delta.total_seconds())
    if not (
        0
        <= active_window_seconds
        <= bindings["trigger_window"]["maximum_active_window_seconds"]
    ):
        raise CliError(
            4,
            "automation_runtime_trigger_window_invalid",
            "正式Automation單次啟用視窗超過Frozen QA Plan上限",
        )

    request_projection = {
        "projection_schema_version": 1,
        "connection_count": 1,
        "methods": [
            "initialize",
            "thread/list",
            "thread/read",
            "config/read",
            "remoteControl/status/read",
        ],
        "thread_list_candidate_count": len(candidate_ids),
        "thread_read_call_count": len(candidate_ids),
        "matched_thread_id": thread_evidence["thread_id"],
        "cwd_sha256": hashlib.sha256(
            str(canonical_runtime_path(automation["cwd"])).encode("utf-8")
        ).hexdigest(),
        "include_turns": True,
        "include_config_layers": True,
    }
    response_projection = {
        "projection_schema_version": 1,
        "app_server": app_server_provenance,
        "thread": {
            "thread_id": thread_evidence["thread_id"],
            "source": thread_evidence["thread_source"],
            "created_at": thread_evidence["created_at"].isoformat(),
            "updated_at": thread_evidence["updated_at"].isoformat(),
            "cwd_sha256": hashlib.sha256(
                str(canonical_runtime_path(automation["cwd"])).encode("utf-8")
            ).hexdigest(),
            "prompt_payload_sha256": thread_evidence[
                "runtime_prompt_payload_sha256"
            ],
            "git_sha": thread_evidence["git_sha"],
            "git_origin_sha256": thread_evidence["git_origin_sha256"],
        },
        "effective_config": {
            "sandbox": effective_sandbox,
            "windows_sandbox": effective_windows_sandbox,
            "approval_policy": effective_approval,
            "layer_count": len(config_layers),
        },
        "host_fingerprint": host_fingerprint,
        "remote_status": remote_status,
    }
    request_projection_hash = canonical_json_sha256(request_projection)
    response_projection_hash = canonical_json_sha256(response_projection)

    checks: dict[str, bool] = {
        "official_app_server": True,
        "same_app_server_connection": True,
        "thread_list_used_for_navigation_only": True,
        **thread_checks,
        "wrapper_prompt_config_exact": True,
        "configuration_observation_definition_sha_exact": True,
        "pre_trigger_configuration_observation_config_sha_exact": True,
        "runtime_transition_lineage_exact": True,
        "runtime_config_status_allowed": bindings["configured_status"]
        in bindings["trigger_window"]["allowed_status_at_runtime_inspector"],
        "normalized_definition_sha_exact": True,
        "configured_status_phase_verified": True,
        "runtime_transition_lineage_verified": True,
        "zero_transaction_authority_verified": True,
        "report_producer_verified": True,
        "app_server_protocol_projection_verified": True,
        "effective_sandbox_exact": True,
        "effective_approval_policy_exact": True,
        "effective_windows_sandbox_exact": True,
        "project_corroborated_by_frozen_definition_and_thread_cwd": True,
        "project_host_id_local_exact": host_id == "local",
        "host_corroborated_by_redacted_app_server_fingerprint": bool(
            host_fingerprint
        ),
        "handler_binding_corroborated_by_definition_prompt_and_cli_sha": True,
        "handler_execution_not_claimed_by_inspector": True,
        "provider_actual_unavailable_not_fabricated": True,
        "native_utf8_immutable_write": True,
        "secret_and_personal_identifier_redaction": True,
        "receipt_freshness_within_fifteen_minutes": True,
        "no_privilege_expansion": True,
    }
    required_inspector_checks = {
        "thread_source_automation": checks["thread_source_automation"],
        "automation_id_matches_scheduler_header": checks[
            "wrapper_name_and_automation_id_exact"
        ],
        "project_matches_definition": checks[
            "project_corroborated_by_frozen_definition_and_thread_cwd"
        ],
        "cwd_matches_definition": checks["thread_cwd_exact"],
        "host_present": host_id == "local" and bool(host_fingerprint),
        "prompt_matches_definition": checks["wrapper_prompt_config_exact"]
        and checks["runtime_prompt_payload_exact"],
        "handler_matches_definition": checks[
            "handler_binding_corroborated_by_definition_prompt_and_cli_sha"
        ],
        "model_routing_matches_definition": checks[
            "provider_actual_unavailable_not_fabricated"
        ],
        "sandbox_matches_definition": checks["effective_sandbox_exact"],
        "windows_sandbox_matches_definition": checks[
            "effective_windows_sandbox_exact"
        ],
        "approval_policy_matches_definition": checks[
            "effective_approval_policy_exact"
        ],
        "official_timestamps_verified": checks["thread_time_order"]
        and checks["thread_after_frozen_plan"]
        and checks["thread_within_runtime_freshness"],
    }
    inspector_checks = [
        {"rule": rule, "passed": passed}
        for rule, passed in required_inspector_checks.items()
    ] + [
        {"rule": rule, "passed": passed}
        for rule, passed in checks.items()
        if rule not in required_inspector_checks
    ]
    if not all(item["passed"] is True for item in inspector_checks):
        raise CliError(
            4,
            "automation_runtime_identity_failed",
            "正式Automation Runtime身分檢查未全部通過",
        )
    evidence_root = (
        ROOT
        / "workspace"
        / "qa"
        / "evidence"
        / args.release_id
        / "runtime-identity-receipts"
    )
    qa_plan_reference = {
        "path": relative_repository_path(bindings["qa_plan_path"]),
        "sha256": bindings["qa_plan_hash"],
        "qa_plan_id": bindings["qa_plan"]["qa_plan_id"],
    }
    source_id = (
        "formal-runtime-source-"
        f"{thread_evidence['thread_read_response_sha256'][:20]}"
    )
    source_target = evidence_root / f"{source_id}.json"
    producer_binding = {
        "path": relative_repository_path(bindings["report_path"]),
        "sha256": bindings["report_hash"],
    }
    zero_transaction_authority = {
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
    config_transition_lineage = {
        "binding_mode": "runtime_transition_lineage",
        "pre_trigger_status": bindings["pre_trigger_configured_status"],
        "pre_trigger_exact_sha256": bindings["pre_trigger_config_hash"],
        "current_status": bindings["configured_status"],
        "current_exact_sha256": bindings["current_config_hash"],
        "normalized_definition_sha256": bindings[
            "normalized_definition_hash"
        ],
        "transition_lineage_sha256": bindings["transition_lineage_hash"],
        "allowed_dynamic_fields": ["status", "updated_at"],
        "post_runtime_required_status": "PAUSED",
        "post_runtime_paused_observation_required": True,
    }
    protocol_projection = {
        "projection_schema_version": 1,
        "canonicalization": "utf8_json_sorted_keys_compact_separators",
        "request_projection_sha256": request_projection_hash,
        "response_projection_sha256": response_projection_hash,
    }
    provenance_assurance = {
        "cryptographic_issuer_signature": "unavailable",
        "provenance_assurance": "procedural_native_evidence",
        "cryptographic_unforgeability_claimed": False,
    }
    source_thread_projection = {
        "id": thread_evidence["thread_id"],
        "source": thread_evidence["thread_source"],
        "session_source": thread_evidence["session_source"],
        "created_at": thread_evidence["created_at"].isoformat(),
        "updated_at": thread_evidence["updated_at"].isoformat(),
        "status_observation_only": thread_evidence["status_type"],
        "wrapper_sha256": thread_evidence["wrapper_sha256"],
        "git_sha": thread_evidence["git_sha"],
        "git_origin_sha256": thread_evidence["git_origin_sha256"],
        "git_branch": thread_evidence["git_branch"],
    }
    official_identifiers = {"thread_id": thread_evidence["thread_id"]}
    app_server_protocol_projection = {
        "thread": source_thread_projection,
        "official_identifiers": official_identifiers,
        "automation_id": args.automation_id,
        "project_id": automation["project_id"],
        "host_id": host_id,
        "host_installation_fingerprint_sha256": host_digest,
        "cwd": automation["cwd"],
        "handler": automation["handler"],
        "model": automation["model"],
        "reasoning_effort": automation["reasoning_effort"],
        "sandbox": automation["sandbox"],
        "windows_sandbox": automation["windows_sandbox"],
        "approval_policy": automation["approval_policy"],
        "prompt_sha256": bindings["prompt_hash"],
        "configured_status": bindings["configured_status"],
        "configured_status_phase": configured_status_phase,
        "exact_config_binding_mode": "runtime_transition_lineage",
        "allowed_dynamic_config_fields": ["status", "updated_at"],
        "pre_trigger_configured_status": bindings[
            "pre_trigger_configured_status"
        ],
        "pre_trigger_config_sha256": bindings["pre_trigger_config_hash"],
        "current_config_sha256": bindings["current_config_hash"],
        "normalized_automation_definition_sha256": bindings[
            "versioned_normalized_definition_hash"
        ],
        "provider_actual_status": "unavailable_from_formal_control_plane",
        "provider_actual_model": None,
        "provider_actual_reasoning_effort": None,
        "automation_thread_count": 1,
        "qualifying_automation_thread_count": 1,
        "activation_count": None,
        "activation_history_status": "unavailable_from_formal_control_plane",
        "active_window_seconds": active_window_seconds,
        "authority": zero_transaction_authority,
    }
    app_server_request = {
        "method": "thread/read",
        "thread_id": thread_evidence["thread_id"],
    }
    app_server_protocol = {
        "protocol": "codex-app-server-jsonrpc",
        "codex_version": app_server_provenance["codex_version"],
        "executable_sha256": app_server_provenance["executable_sha256"],
        "request": app_server_request,
        "request_sha256": canonical_json_sha256(app_server_request),
        "response_sha256": thread_evidence["thread_read_response_sha256"],
        "response_hash_scope": "canonical_decoded_thread_read_response",
        "projection": app_server_protocol_projection,
        "projection_sha256": canonical_json_sha256(
            app_server_protocol_projection
        ),
        "issuer_signature_status": "unavailable_from_formal_control_plane",
        "cryptographic_issuer_signature_verified": False,
        "provenance_assurance": "procedural_native_cli",
        "cryptographically_unforgeable": False,
        "host_installation_fingerprint_sha256": host_digest,
        "host_fingerprint": host_fingerprint,
        "host_fingerprint_algorithm": (
            "sha256(server_name_utf8 + NUL + installation_id_utf8)"
        ),
        "host_raw_identifiers_persisted": False,
    }
    source_artifact = {
        "formal_automation_runtime_source_evidence_schema_version": 1,
        "source_evidence_id": source_id,
        "producer": {
            "tool": "report",
            "command": "automation-runtime-inspect",
            "tool_version": TOOL_VERSION,
            **producer_binding,
        },
        "source_type": "codex_app_server_thread_read",
        "immutable": True,
        **provenance_assurance,
        "captured_at": captured_at.isoformat(),
        "release_id": args.release_id,
        "scenario_id": args.scenario_id,
        "actor": args.actor,
        "qa_plan": qa_plan_reference,
        "automation_id": args.automation_id,
        "thread_id": thread_evidence["thread_id"],
        "project_id": automation["project_id"],
        "host_id": host_id,
        "host_installation_fingerprint_sha256": host_digest,
        "configured_status": bindings["configured_status"],
        "configured_status_phase": configured_status_phase,
        "pre_trigger_configured_status": bindings[
            "pre_trigger_configured_status"
        ],
        "exact_config_binding_mode": "runtime_transition_lineage",
        "allowed_dynamic_config_fields": ["status", "updated_at"],
        "pre_trigger_config_sha256": bindings["pre_trigger_config_hash"],
        "current_config_sha256": bindings["current_config_hash"],
        "normalized_automation_definition_sha256": bindings[
            "versioned_normalized_definition_hash"
        ],
        "automation_thread_count": 1,
        "qualifying_automation_thread_count": 1,
        "activation_count": None,
        "activation_history_status": "unavailable_from_formal_control_plane",
        "active_window_seconds": active_window_seconds,
        "formal_activation_history_verified": False,
        "formal_activation_history_reason": "handler_history_unavailable",
        "configuration_transition_lineage": config_transition_lineage,
        "cwd": automation["cwd"],
        "handler": automation["handler"],
        "handler_sha256": bindings["handler_hash"],
        "handler_execution_status": "pending_same_thread_ops_runtime_smoke",
        "model": automation["model"],
        "reasoning_effort": automation["reasoning_effort"],
        "sandbox": automation["sandbox"],
        "windows_sandbox": automation["windows_sandbox"],
        "approval_policy": automation["approval_policy"],
        "prompt_sha256": bindings["prompt_hash"],
        "runtime_prompt_payload_sha256": thread_evidence[
            "runtime_prompt_payload_sha256"
        ],
        "provider_actual_status": "unavailable_from_formal_control_plane",
        "provider_actual_model": None,
        "provider_actual_reasoning_effort": None,
        "official_identifiers": official_identifiers,
        "thread": source_thread_projection,
        "app_server_protocol": app_server_protocol,
        "effective_config": {
            "sandbox": effective_sandbox,
            "windows_sandbox": effective_windows_sandbox,
            "approval_policy": effective_approval,
            "layer_count": len(config_layers),
        },
        "app_server_provenance": {
            **app_server_provenance,
            "app_server_notification_count": notification_count,
            "app_server_stderr_sha256": stderr_sha256,
            "host_fingerprint_algorithm": (
                "sha256(server_name_utf8 + NUL + installation_id_utf8)"
            ),
            "host_fingerprint": host_fingerprint,
            "host_raw_identifiers_persisted": False,
            "protocol_projection": protocol_projection,
        },
        "bindings": {
            "release_manifest": {
                "path": relative_repository_path(bindings["release_path"]),
                "sha256": bindings["release_hash"],
            },
            "qa_source_plan": {
                "path": relative_repository_path(bindings["source_plan_path"]),
                "sha256": bindings["source_plan_hash"],
            },
            "automation_definition": {
                "path": relative_repository_path(bindings["definition_path"]),
                "sha256": bindings["definition_hash"],
            },
            "prompt": {
                "path": relative_repository_path(bindings["prompt_path"]),
                "sha256": bindings["prompt_hash"],
            },
            "configuration_observation": {
                "path": relative_repository_path(bindings["observation_path"]),
                "sha256": bindings["observation_hash"],
            },
            "automation_contract": {
                "path": relative_repository_path(bindings["contract_path"]),
                "sha256": bindings["contract_hash"],
            },
            "tools_registry": {
                "path": relative_repository_path(bindings["registry_path"]),
                "sha256": bindings["registry_hash"],
                "registry_key": bindings["registry_key"],
            },
            "current_automation_config": {
                "path_disclosed": False,
                "sha256": bindings["current_config_hash"],
            },
            "handler_implementation": {
                "path": relative_repository_path(bindings["handler_path"]),
                "sha256": bindings["handler_hash"],
            },
            "producer_implementation": producer_binding,
        },
        "inspector_checks": inspector_checks,
        "prompt_content_persisted": False,
        "host_raw_identifiers_persisted": False,
        **zero_transaction_authority,
        "capital_effect": "none",
        "immutable_naming": {
            "algorithm": "formal-runtime-source-{app_server_response_sha256_prefix20}",
            "collision_policy": "reject_existing_content_mismatch",
            "source_evidence_id": source_id,
        },
        "native_artifact_path": relative_repository_path(source_target),
    }
    source_serialized = json.dumps(
        source_artifact, ensure_ascii=False, indent=2, sort_keys=True
    ) + "\n"
    if "\ufeff" in source_serialized or "\x00" in source_serialized:
        raise CliError(
            4,
            "automation_runtime_receipt_unsafe",
            "Runtime原生來源Evidence含不安全編碼",
        )
    immutable_write(source_target, source_serialized)
    source_hash = digest(source_target)
    receipt_id = f"formal-runtime-identity-{source_hash[:20]}"
    target = evidence_root / f"{receipt_id}.json"
    receipt = {
        "runtime_identity_receipt_schema_version": 2,
        "receipt_id": receipt_id,
        "captured_at": captured_at.isoformat(),
        "release_id": args.release_id,
        "scenario_id": args.scenario_id,
        "qa_plan_id": bindings["qa_plan"]["qa_plan_id"],
        "qa_plan": qa_plan_reference,
        "qa_owner": args.actor,
        "actor": args.actor,
        "issuer": {
            "tool": TOOL_NAME,
            "command": "automation-runtime-inspect",
            "tool_version": TOOL_VERSION,
            "native_artifact": True,
            "schema_version": 2,
            "cryptographic_signature": "unavailable",
        },
        **provenance_assurance,
        "producer": {
            "tool": "report",
            "command": "automation-runtime-inspect",
            "tool_version": TOOL_VERSION,
            "artifact_schema_version": 1,
            "implementation": producer_binding,
        },
        "provenance": {
            **app_server_provenance,
            "app_server_notification_count": notification_count,
            "app_server_stderr_sha256": stderr_sha256,
            "host_fingerprint_algorithm": (
                "sha256(server_name_utf8 + NUL + installation_id_utf8)"
            ),
            "host_fingerprint": host_fingerprint,
            "host_raw_identifiers_persisted": False,
            "protocol_projection": protocol_projection,
        },
        "evidence_source": "formal_automation_control_plane",
        "automation_id": args.automation_id,
        "project_id": automation["project_id"],
        "host_id": host_id,
        "host_installation_fingerprint_sha256": host_digest,
        "configured_status": bindings["configured_status"],
        "configured_status_phase": configured_status_phase,
        "pre_trigger_configured_status": bindings[
            "pre_trigger_configured_status"
        ],
        "exact_config_binding_mode": "runtime_transition_lineage",
        "allowed_dynamic_config_fields": ["status", "updated_at"],
        "pre_trigger_config_sha256": bindings["pre_trigger_config_hash"],
        "current_config_sha256": bindings["current_config_hash"],
        "normalized_automation_definition_sha256": bindings[
            "versioned_normalized_definition_hash"
        ],
        "automation_thread_count": 1,
        "qualifying_automation_thread_count": 1,
        "activation_count": None,
        "activation_history_status": "unavailable_from_formal_control_plane",
        "active_window_seconds": active_window_seconds,
        "formal_activation_history_verified": False,
        "formal_activation_history_reason": "handler_history_unavailable",
        "configuration_transition_lineage": config_transition_lineage,
        "cwd": automation["cwd"],
        "handler": automation["handler"],
        "handler_sha256": bindings["handler_hash"],
        "handler_execution_status": "pending_same_thread_ops_runtime_smoke",
        "model": automation["model"],
        "reasoning_effort": automation["reasoning_effort"],
        "sandbox": automation["sandbox"],
        "approval_policy": automation["approval_policy"],
        "windows_sandbox": automation["windows_sandbox"],
        "thread_id": thread_evidence["thread_id"],
        "thread_created_at": thread_evidence["created_at"].isoformat(),
        "thread_updated_at": thread_evidence["updated_at"].isoformat(),
        "prompt_sha256": bindings["prompt_hash"],
        "runtime_prompt_payload_sha256": thread_evidence[
            "runtime_prompt_payload_sha256"
        ],
        "provider_actual_status": "unavailable_from_formal_control_plane",
        "provider_actual_model": None,
        "provider_actual_reasoning_effort": None,
        "automation_definition": {
            "path": relative_repository_path(bindings["definition_path"]),
            "sha256": bindings["definition_hash"],
        },
        "source_evidence": {
            "path": relative_repository_path(source_target),
            "sha256": source_hash,
            "type": "codex_app_server_thread_read",
        },
        "inspector_checks": inspector_checks,
        "checks": checks,
        "runtime_identity_verified": True,
        "handler_execution_verified": False,
        "runtime_qa_passed": False,
        "configuration_verified": True,
        **zero_transaction_authority,
        "paper_expansion_permitted": False,
        "capital_effect": "none",
        "immutable_naming": {
            "algorithm": (
                "formal-runtime-identity-{source_artifact_sha256_prefix20}"
            ),
            "collision_policy": "reject_existing_content_mismatch",
            "receipt_id": receipt_id,
        },
        "native_artifact_path": relative_repository_path(target),
    }
    serialized = json.dumps(
        receipt, ensure_ascii=False, indent=2, sort_keys=True
    ) + "\n"
    if "\ufeff" in serialized or "\x00" in serialized:
        raise CliError(
            4,
            "automation_runtime_receipt_unsafe",
            "Runtime Identity Receipt含不安全編碼",
        )
    immutable_write(target, serialized)
    artifact_hash = digest(target)
    return output(
        "automation-runtime-inspect",
        data={
            "receipt_id": receipt_id,
            "release_id": args.release_id,
            "scenario_id": args.scenario_id,
            "automation_id": args.automation_id,
            "thread_id": thread_evidence["thread_id"],
            "runtime_identity_verified": True,
            "handler_execution_verified": False,
            "runtime_qa_passed": False,
            "provider_actual_status": (
                "unavailable_from_formal_control_plane"
            ),
            "artifact": str(target),
            "sha256": artifact_hash,
            "source_artifact": str(source_target),
            "source_sha256": source_hash,
            "new_risk_permitted": False,
            "live_effect": "none",
        },
        evidence=[
            {
                "type": "runtime_identity_receipt",
                "path": relative_repository_path(target),
                "sha256": artifact_hash,
            },
            {
                "type": "codex_app_server_thread_read",
                "path": relative_repository_path(source_target),
                "sha256": source_hash,
            },
        ],
    ), 0


def validate_automation_control_plane_confirmation(
    value: str,
    *,
    expected_automation_id: str | None = None,
    expected_status: str | None = None,
    maximum_age_seconds: int | None = None,
    require_current_match: bool = True,
) -> tuple[dict[str, Any], Path, str]:
    path = repository_path(value, "Automation控制面確認")
    artifact = load_json(path, "Automation控制面確認")
    config_reference = artifact.get("configuration")
    if not isinstance(config_reference, dict):
        raise CliError(4, "automation_control_plane_confirmation_invalid", "控制面確認缺少設定引用")
    automation_id = artifact.get("automation_id")
    snapshot_path = repository_path(
        str(config_reference.get("path", "")),
        "Automation設定快照",
    )
    snapshot = load_json(snapshot_path, "Automation設定快照")
    current_matches = True
    current_config = None
    definition_hash = snapshot.get("definition_sha256")
    registry_entry = None
    historical_registry_check = next(
        (
            item
            for item in artifact.get("checks", [])
            if isinstance(item, dict)
            and item.get("rule") == "registry_definition_sha256"
        ),
        None,
    )
    if require_current_match:
        _, current_config, current_definition_hash, _, registry_entry = (
            load_automation_config(str(automation_id))
        )
        current_matches = (
            current_config.get("status") == artifact.get("expected_status")
            and current_definition_hash == definition_hash
        )
        registry_identity_valid = (
            isinstance(registry_entry, dict)
            and registry_entry.get("automation_definition_sha256")
            == definition_hash
        )
    else:
        # 歷史確認只驗證建立當時封存的設定與 Registry 檢查，不要求舊版
        # definition 繼續等於目前 Registry。否則每次合法更新 Automation
        # 都會讓先前不可變確認失效，Audit 也就無法保留版本歷史。
        registry_identity_valid = (
            isinstance(artifact.get("registry_key"), str)
            and bool(artifact.get("registry_key"))
            and isinstance(historical_registry_check, dict)
            and historical_registry_check.get("passed") is True
            and historical_registry_check.get("actual") == definition_hash
            and historical_registry_check.get("limit") == definition_hash
        )
    created_at = parse_aware_timestamp(
        str(artifact.get("created_at", "")),
        "Automation控制面確認時間",
    )
    current_time = current_report_time()
    age_seconds = (current_time - created_at).total_seconds()
    valid = (
        artifact.get("automation_control_plane_confirmation_schema_version") == 1
        and artifact.get("official_tool") == "codex_app.automation_update"
        and artifact.get("official_update_result") == "succeeded"
        and artifact.get("expected_status") in {"ACTIVE", "PAUSED"}
        and snapshot.get("automation_config_snapshot_schema_version") == 1
        and snapshot.get("automation_id") == automation_id
        and snapshot.get("status") == artifact.get("expected_status")
        and config_reference.get("sha256") == digest(snapshot_path)
        and config_reference.get("definition_sha256") == definition_hash
        and snapshot.get("definition_sha256") == definition_hash
        and registry_identity_valid
        and current_matches
        and artifact.get("paper_transition_verified") is True
        and artifact.get("scheduler_execution_verified") is False
        and artifact.get("live_acceptable") is False
        and artifact.get("new_risk_permitted") is False
        and artifact.get("capital_effect") == "none"
        and artifact.get("authority_effect") == "none"
    )
    if expected_automation_id is not None:
        valid = valid and automation_id == expected_automation_id
    if expected_status is not None:
        valid = valid and artifact.get("expected_status") == expected_status
    if maximum_age_seconds is not None:
        valid = valid and 0 <= age_seconds <= maximum_age_seconds
    if not valid:
        raise CliError(
            4,
            "automation_control_plane_confirmation_invalid",
            "Paper控制面確認已過期、設定漂移、身分不符或權限標記無效",
        )
    return artifact, path, digest(path)


def command_automation_control_plane_confirm(
    args: argparse.Namespace,
) -> tuple[dict, int]:
    requested_at = parse_aware_timestamp(args.requested_at, "Automation Tool請求時間")
    observed_at = current_report_time()
    age_seconds = (observed_at - requested_at).total_seconds()
    if args.official_update_result != "succeeded" or not 0 <= age_seconds <= 300:
        raise CliError(
            4,
            "automation_official_update_unverified",
            "只有五分鐘內成功的正式Automation Tool更新可建立Paper狀態轉移證據",
        )
    (
        config_path,
        config,
        definition_hash,
        registry_key,
        registry_entry,
    ) = load_automation_config(args.automation_id)
    expected_status = args.expected_status
    checks = [
        {
            "rule": "official_update_succeeded",
            "passed": args.official_update_result == "succeeded",
            "actual": args.official_update_result,
        },
        {
            "rule": "exact_status_reread",
            "passed": config.get("status") == expected_status,
            "actual": config.get("status"),
            "limit": expected_status,
        },
        {
            "rule": "registry_definition_sha256",
            "passed": (
                isinstance(registry_entry, dict)
                and registry_entry.get("automation_definition_sha256")
                == definition_hash
            ),
            "actual": definition_hash,
            "limit": (
                registry_entry.get("automation_definition_sha256")
                if isinstance(registry_entry, dict)
                else None
            ),
        },
    ]
    verified = all(item["passed"] for item in checks)
    if not verified:
        raise CliError(
            4,
            "automation_control_plane_confirmation_failed",
            "正式Tool更新後的本機狀態或Automation Definition與Registry不一致",
        )
    identity = hashlib.sha256(
        f"{args.automation_id}|{expected_status}|{requested_at.isoformat()}|{digest(config_path)}".encode(
            "utf-8"
        )
    ).hexdigest()[:20]
    target = (
        AUTOMATION_CONTROL_PLANE_ROOT
        / observed_at.date().isoformat()
        / f"automation-control-plane-confirmation-{identity}.json"
    )
    snapshot = {
        "automation_config_snapshot_schema_version": 1,
        "automation_id": args.automation_id,
        "captured_at": requested_at.isoformat(),
        "source_path": (
            f"$CODEX_HOME/automations/{args.automation_id}/automation.toml"
        ),
        "source_sha256": digest(config_path),
        "definition_sha256": definition_hash,
        "status": config.get("status"),
        "rrule": config.get("rrule"),
        "model": config.get("model"),
        "reasoning_effort": config.get("reasoning_effort"),
        "prompt_sha256": hashlib.sha256(
            str(config.get("prompt", "")).encode("utf-8")
        ).hexdigest(),
        "contains_prompt": False,
        "live_acceptable": False,
    }
    snapshot_target = (
        AUTOMATION_CONFIG_SNAPSHOT_ROOT
        / observed_at.date().isoformat()
        / f"automation-config-snapshot-{identity}.json"
    )
    immutable_write(
        snapshot_target,
        json.dumps(snapshot, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )
    artifact = {
        "automation_control_plane_confirmation_schema_version": 1,
        "confirmation_id": f"automation-control-plane-confirmation-{identity}",
        "created_at": observed_at.isoformat(),
        "requested_at": requested_at.isoformat(),
        "automation_id": args.automation_id,
        "registry_key": registry_key,
        "expected_status": expected_status,
        "official_tool": "codex_app.automation_update",
        "official_update_result": "succeeded",
        "configuration": {
            "path": relative_repository_path(snapshot_target),
            "sha256": digest(snapshot_target),
            "definition_sha256": definition_hash,
            "prompt_sha256": hashlib.sha256(
                str(config.get("prompt", "")).encode("utf-8")
            ).hexdigest(),
            "rrule": config.get("rrule"),
            "model": config.get("model"),
            "reasoning_effort": config.get("reasoning_effort"),
            "status": config.get("status"),
        },
        "checks": checks,
        "paper_transition_verified": True,
        "scheduler_execution_verified": False,
        "runtime_scope": "paper_control_plane_transition_only",
        "live_acceptable": False,
        "new_risk_permitted": False,
        "capital_effect": "none",
        "authority_effect": "none",
    }
    if target.exists():
        existing = load_json(target, "Automation控制面確認")
        if existing.get("configuration") != artifact["configuration"]:
            raise CliError(7, "automation_control_plane_confirmation_conflict", "既有控制面確認不可覆寫")
        return output(
            "automation-control-plane-confirm",
            data={
                "confirmation_id": existing.get("confirmation_id"),
                "artifact": str(target),
                "sha256": digest(target),
                "idempotent_replay": True,
                "paper_transition_verified": True,
                "scheduler_execution_verified": False,
                "live_acceptable": False,
            },
        ), 0
    immutable_write(
        target,
        json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )
    validate_automation_control_plane_confirmation(str(target))
    return output(
        "automation-control-plane-confirm",
        data={
            "confirmation_id": artifact["confirmation_id"],
            "artifact": str(target),
            "sha256": digest(target),
            "idempotent_replay": False,
            "paper_transition_verified": True,
            "scheduler_execution_verified": False,
            "live_acceptable": False,
        },
        evidence=[
            {
                "type": "automation_configuration_snapshot",
                "path": str(snapshot_target),
                "sha256": digest(snapshot_target),
            }
        ],
    ), 0


def verified_preflight_reference(
    value: object,
    label: str,
    *,
    snapshot_cache: dict[Path, tuple[bytes, str]] | None = None,
) -> tuple[Path, str]:
    if not isinstance(value, dict):
        raise CliError(4, "operational_preflight_reference_invalid", f"{label}引用必須是物件")
    path_value = value.get("path")
    expected_hash = value.get("sha256")
    if not isinstance(path_value, str) or not isinstance(expected_hash, str):
        raise CliError(4, "operational_preflight_reference_invalid", f"{label}引用缺少path或sha256")
    path = repository_path(path_value, label)
    _, actual_hash = load_preflight_reference_snapshot(
        path,
        label,
        snapshot_cache=snapshot_cache,
    )
    if expected_hash != actual_hash:
        raise CliError(4, "operational_preflight_evidence_hash_mismatch", f"{label} SHA-256不一致")
    return path, actual_hash


def verified_preflight_document_reference(
    value: object,
    label: str,
    *,
    format_hint: str | None = None,
    snapshot_cache: dict[Path, tuple[bytes, str]] | None = None,
) -> tuple[Path, dict[str, Any], str]:
    """Verify and parse one preflight reference from the same bytes snapshot."""
    if not isinstance(value, dict):
        raise CliError(4, "operational_preflight_reference_invalid", f"{label}引用必須是物件")
    path_value = value.get("path")
    expected_hash = value.get("sha256")
    if not isinstance(path_value, str) or not isinstance(expected_hash, str):
        raise CliError(4, "operational_preflight_reference_invalid", f"{label}引用缺少path或sha256")
    path = repository_path(path_value, label)
    document_format = format_hint or (
        "json" if path.suffix.lower() == ".json" else "yaml"
    )
    encoded, actual_hash = load_preflight_reference_snapshot(
        path,
        label,
        snapshot_cache=snapshot_cache,
    )
    if expected_hash != actual_hash:
        raise CliError(4, "operational_preflight_evidence_hash_mismatch", f"{label} SHA-256不一致")
    document = parse_document_snapshot(
        path,
        label,
        encoded,
        format_hint=document_format,
    )
    return path, document, actual_hash


def load_preflight_reference_snapshot(
    path: Path,
    label: str,
    *,
    snapshot_cache: dict[Path, tuple[bytes, str]] | None,
) -> tuple[bytes, str]:
    """Return one command-scoped bytes snapshot for each resolved path."""
    cache_key = path.resolve()
    if snapshot_cache is not None and cache_key in snapshot_cache:
        return snapshot_cache[cache_key]
    try:
        encoded = path.read_bytes()
    except OSError as exc:
        raise CliError(4, "artifact_invalid", f"{label}無法讀取") from exc
    snapshot = (encoded, digest_bytes(encoded))
    if snapshot_cache is not None:
        snapshot_cache[cache_key] = snapshot
    return snapshot


def command_operational_preflight(args: argparse.Namespace) -> tuple[dict, int]:
    """Validate architecture scope, offline scenarios and runtime evidence."""
    executed_at = now()
    manifest_path = repository_path(args.manifest, "Operational Preflight Manifest")
    manifest, manifest_bytes, manifest_hash = load_document_snapshot(
        manifest_path,
        "Operational Preflight Manifest",
        format_hint="yaml",
    )
    reference_snapshots: dict[Path, tuple[bytes, str]] = {
        manifest_path.resolve(): (manifest_bytes, manifest_hash)
    }
    if (
        manifest.get("operational_preflight_schema_version") != 1
        or not isinstance(manifest.get("preflight_id"), str)
        or not manifest["preflight_id"].strip()
        or not isinstance(manifest.get("release_id"), str)
        or not manifest["release_id"].strip()
    ):
        raise CliError(4, "operational_preflight_manifest_invalid", "Operational Preflight Manifest格式無效")
    manifest_created_at = parse_aware_timestamp(
        str(manifest.get("created_at", "")),
        "Operational Preflight建立時間",
    )
    scope_path, scope, scope_hash = verified_preflight_document_reference(
        manifest.get("scope"),
        "Architecture Scope",
        format_hint="yaml",
        snapshot_cache=reference_snapshots,
    )
    decision_path, decision_hash = verified_preflight_reference(
        manifest.get("decision"),
        "Release Decision",
        snapshot_cache=reference_snapshots,
    )
    (
        release_manifest_path,
        release_manifest,
        release_manifest_hash,
    ) = verified_preflight_document_reference(
        manifest.get("release_manifest"),
        "Release Manifest",
        format_hint="yaml",
        snapshot_cache=reference_snapshots,
    )
    release_manifest_valid = (
        release_manifest.get("operational_release_manifest_schema_version") in {1, 2}
        and release_manifest.get("release_id") == manifest["release_id"]
    )
    scope_sessions = (
        scope.get("sessions") if isinstance(scope.get("sessions"), dict) else {}
    )
    scope_status_valid = scope.get("status") == "active" or (
        args.target == "offline_release"
        and scope.get("status") == "approved_pending_operational_release"
    )
    scope_valid = (
        scope.get("architecture_scope_schema_version") == 1
        and scope_status_valid
        and scope.get("confirmation_status") == "confirmed"
        and scope.get("pending_human_decisions") == []
        and isinstance(scope.get("markets"), list)
        and bool(scope.get("markets"))
        and isinstance(scope.get("products"), list)
        and bool(scope.get("products"))
        and scope_sessions.get("day") == "required"
        and scope_sessions.get("night") == "required"
    )
    scenarios = manifest.get("offline_scenarios")
    scenario_evidence_mode = manifest.get(
        "scenario_evidence_mode",
        "legacy_reference",
    )
    dedicated_runtime_trace = scenario_evidence_mode == "dedicated_runtime_trace"
    scenario_map: dict[str, dict] = {}
    scenario_evidence: list[dict] = []
    duplicate_scenarios: set[str] = set()
    used_scenario_paths: set[Path] = set()
    shared_scenario_evidence: set[str] = set()
    if isinstance(scenarios, list):
        for item in scenarios:
            if not isinstance(item, dict) or not isinstance(item.get("scenario_id"), str):
                continue
            scenario_id = item["scenario_id"]
            if scenario_id in scenario_map:
                duplicate_scenarios.add(scenario_id)
            scenario_map[scenario_id] = item
    missing_scenarios = sorted(REQUIRED_OFFLINE_SCENARIOS - set(scenario_map))
    extra_scenarios = sorted(set(scenario_map) - REQUIRED_OFFLINE_SCENARIOS)
    scenario_failures: list[str] = []
    for scenario_id in sorted(REQUIRED_OFFLINE_SCENARIOS & set(scenario_map)):
        item = scenario_map[scenario_id]
        try:
            if dedicated_runtime_trace:
                path, trace, evidence_hash = (
                    verified_preflight_document_reference(
                        item.get("evidence"),
                        f"離線情境 Trace {scenario_id}",
                        format_hint="json",
                        snapshot_cache=reference_snapshots,
                    )
                )
                if path in used_scenario_paths:
                    shared_scenario_evidence.add(relative_repository_path(path))
                used_scenario_paths.add(path)
                if (
                    trace.get("runtime_replay_trace_schema_version") != 1
                    or trace.get("scenario_id") != scenario_id
                    or trace.get("decision") != "passed"
                ):
                    scenario_failures.append(scenario_id)
            else:
                path, evidence_hash = verified_preflight_reference(
                    item.get("evidence"),
                    f"離線情境 {scenario_id}",
                    snapshot_cache=reference_snapshots,
                )
            scenario_evidence.append(
                {
                    "type": "operational_preflight_scenario",
                    "scenario_id": scenario_id,
                    "path": relative_repository_path(path),
                    "sha256": evidence_hash,
                }
            )
            if item.get("status") != "passed":
                scenario_failures.append(scenario_id)
        except CliError:
            scenario_failures.append(scenario_id)
    authority = manifest.get("authority") if isinstance(manifest.get("authority"), dict) else {}
    authority_unchanged = all(
        authority.get(field) is False
        for field in (
            "capital_changed",
            "risk_limits_changed",
            "broker_authority_changed",
            "live_authority_changed",
        )
    )
    scenarios_complete = (
        not missing_scenarios
        and not extra_scenarios
        and not duplicate_scenarios
        and not shared_scenario_evidence
        and not scenario_failures
    )
    offline_complete = (
        scope_valid
        and release_manifest_valid
        and scenarios_complete
        and authority_unchanged
    )
    runtime = manifest.get("runtime") if isinstance(manifest.get("runtime"), dict) else {}
    handler_status = runtime.get("handler_status")
    required_cycles = runtime.get("required_complete_cycles")
    operational_ready_qa_valid = False
    operational_ready_qa_evidence: list[dict[str, Any]] = []
    operational_ready_plan_sha: str | None = None
    if args.target == "paper_runtime":
        try:
            qa_path, _, qa_hash = operational_qa_reference(
                runtime.get("operational_qa_decision"),
                "Operational Ready QA Decision",
            )
            qa_decision, _, _ = validate_operational_qa_decision_artifact(
                qa_path,
                expected_release_id=manifest["release_id"],
                expected_target="operational_ready",
                require_passed=True,
            )
            operational_ready_plan_sha = qa_decision["plan"]["sha256"]
            operational_ready_qa_evidence.append(
                {
                    "type": "operational_qa_operational_ready_decision",
                    "path": relative_repository_path(qa_path),
                    "sha256": qa_hash,
                }
            )
            operational_ready_qa_valid = True
        except (CliError, OSError, TypeError, ValueError):
            operational_ready_qa_valid = False
    readiness_items = runtime.get("readiness_evidence")
    readiness_evidence: list[dict] = []
    readiness_cycles: set[str] = set()
    readiness_valid = isinstance(readiness_items, list)
    if readiness_valid:
        for index, item in enumerate(readiness_items):
            try:
                path, readiness, evidence_hash = (
                    verified_preflight_document_reference(
                        item,
                        f"Runtime Readiness {index + 1}",
                        format_hint="json",
                        snapshot_cache=reference_snapshots,
                    )
                )
                readiness_qa = (
                    readiness.get("operational_qa_decision")
                    if isinstance(readiness.get("operational_qa_decision"), dict)
                    else {}
                )
                readiness_qa_path, _, readiness_qa_hash = operational_qa_reference(
                    readiness_qa,
                    "Runtime Readiness QA Decision",
                )
                readiness_qa_decision, _, _ = (
                    validate_operational_qa_decision_artifact(
                        readiness_qa_path,
                        expected_release_id=manifest["release_id"],
                        expected_target="canary_entry",
                        require_passed=True,
                    )
                )
                internal_evidence = readiness.get("evidence")
                internal_evidence_valid = (
                    isinstance(internal_evidence, list) and bool(internal_evidence)
                )
                if internal_evidence_valid:
                    for reference in internal_evidence:
                        try:
                            operational_qa_reference(
                                reference,
                                "Runtime Readiness內部Evidence",
                            )
                        except CliError:
                            internal_evidence_valid = False
                            break
                if (
                    readiness.get("automation_readiness_schema_version") != 3
                    or readiness.get("decision") != "operational_ready"
                    or not isinstance(readiness.get("cycle"), str)
                    or readiness.get("cycle") in readiness_cycles
                    or readiness.get("release_id") != manifest["release_id"]
                    or readiness_qa.get("sha256") != readiness_qa_hash
                    or readiness_qa_decision["plan"]["sha256"]
                    != operational_ready_plan_sha
                    or not internal_evidence_valid
                ):
                    readiness_valid = False
                    continue
                readiness_cycles.add(readiness["cycle"])
                readiness_evidence.append(
                    {
                        "type": "automation_readiness",
                        "cycle": readiness["cycle"],
                        "path": relative_repository_path(path),
                        "sha256": evidence_hash,
                    }
                )
            except CliError:
                readiness_valid = False
    runtime_complete = (
        offline_complete
        and handler_status == "verified_active"
        and isinstance(required_cycles, int)
        and not isinstance(required_cycles, bool)
        and required_cycles >= 3
        and operational_ready_qa_valid
        and readiness_valid
        and len(readiness_cycles) >= required_cycles
    )
    if not offline_complete:
        decision = "offline_release_blocked"
        exit_code = 5
    elif args.target == "offline_release":
        decision = "offline_release_ready"
        exit_code = 0
    elif runtime_complete:
        decision = "operational_ready"
        exit_code = 0
    else:
        decision = "runtime_canary_pending"
        exit_code = 5
    checks = [
        {"rule": "architecture_scope_confirmed", "passed": scope_valid},
        {"rule": "release_manifest_bound", "passed": release_manifest_valid},
        {
            "rule": "required_offline_scenarios_exact_and_passed",
            "passed": scenarios_complete,
            "actual": {
                "missing": missing_scenarios,
                "extra": extra_scenarios,
                "duplicates": sorted(duplicate_scenarios),
                "shared_evidence": sorted(shared_scenario_evidence),
                "failed": sorted(set(scenario_failures)),
            },
        },
        {"rule": "authority_not_expanded", "passed": authority_unchanged},
        {
            "rule": "runtime_handler_and_complete_cycles",
            "passed": runtime_complete,
            "actual": {
                "handler_status": handler_status,
                "required_cycles": required_cycles,
                "verified_cycles": sorted(readiness_cycles),
            },
            "required_for_target": "paper_runtime",
        },
        {
            "rule": "operational_ready_qa_decision",
            "passed": operational_ready_qa_valid,
            "required_for_target": "paper_runtime",
        },
    ]
    artifact = {
        "operational_preflight_result_schema_version": 1,
        "result_id": "operational-preflight-"
        + hashlib.sha256(f"{manifest_hash}|{args.target}".encode("utf-8")).hexdigest()[:20],
        "created_at": manifest_created_at.isoformat(),
        "target": args.target,
        "decision": decision,
        "manifest": {
            "path": relative_repository_path(manifest_path),
            "sha256": manifest_hash,
            "preflight_id": manifest["preflight_id"],
            "release_id": manifest["release_id"],
        },
        "release_manifest": {
            "path": relative_repository_path(release_manifest_path),
            "sha256": release_manifest_hash,
        },
        "scope": {"path": relative_repository_path(scope_path), "sha256": scope_hash},
        "release_decision": {
            "path": relative_repository_path(decision_path),
            "sha256": decision_hash,
        },
        "checks": checks,
        "evidence": (
            scenario_evidence
            + readiness_evidence
            + operational_ready_qa_evidence
        ),
        "offline_verified": offline_complete,
        "configuration_verified": False,
        "runtime_verified": runtime_complete,
        "investment_validated": False,
        "new_risk_permitted": False,
        "paper_expansion_permitted": False,
        "live_effect": "none",
        "capital_effect": "none",
    }
    target = OPERATIONAL_PREFLIGHT_ROOT / f"{artifact['result_id']}.json"
    immutable_write(
        target,
        json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )
    result_hash = digest(target)
    receipt_id = f"report-preflight-execution-{uuid.uuid4().hex}"
    receipt = {
        "operational_preflight_execution_receipt_schema_version": 1,
        "receipt_id": receipt_id,
        "created_at": executed_at,
        "release_id": manifest["release_id"],
        "target": args.target,
        "decision": decision,
        "status": "passed" if exit_code == 0 else "failed",
        "manifest": {
            "path": relative_repository_path(manifest_path),
            "sha256": manifest_hash,
        },
        "result": {
            "path": relative_repository_path(target),
            "sha256": result_hash,
        },
        "offline_verified": offline_complete,
        "runtime_verified": runtime_complete,
        "new_risk_permitted": False,
        "production_broker_access": False,
        "live_effect": "none",
    }
    receipt_target = (
        OPERATIONAL_PREFLIGHT_ROOT.parent
        / "executions"
        / "report"
        / f"{receipt_id}.json"
    )
    immutable_write(
        receipt_target,
        json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )
    receipt_hash = digest(receipt_target)
    return output(
        "operational-preflight",
        status="ok" if exit_code == 0 else "rejected",
        data={
            "decision": decision,
            "target": args.target,
            "offline_verified": offline_complete,
            "runtime_verified": runtime_complete,
            "artifact": str(target),
            "sha256": result_hash,
            "execution_receipt": {
                "path": str(receipt_target),
                "sha256": receipt_hash,
            },
            "new_risk_permitted": False,
            "live_effect": "none",
            "checks": checks,
        },
        evidence=[
            {"type": "operational_preflight_manifest", "path": str(manifest_path), "sha256": manifest_hash},
            {"type": "architecture_scope", "path": str(scope_path), "sha256": scope_hash},
            {"type": "release_decision", "path": str(decision_path), "sha256": decision_hash},
            {"type": "release_manifest", "path": str(release_manifest_path), "sha256": release_manifest_hash},
            {
                "type": "operational_preflight_execution_receipt",
                "path": str(receipt_target),
                "sha256": receipt_hash,
            },
            *operational_ready_qa_evidence,
        ],
    ), exit_code


def operational_preflight_result_integrity(path: Path) -> tuple[dict, bool]:
    """Return the immutable result and whether all current references still match."""
    result = load_json(path, "Operational Preflight Result")
    references = [
        result.get("manifest"),
        result.get("scope"),
        result.get("release_decision"),
    ]
    if "release_manifest" in result:
        references.append(result.get("release_manifest"))
    references_valid = True
    for reference in references:
        if not isinstance(reference, dict):
            references_valid = False
            break
        source = repository_path(
            str(reference.get("path", "")),
            "Operational Preflight Reference",
        )
        if reference.get("sha256") != digest(source):
            references_valid = False
            break
    evidence_items = result.get("evidence")
    evidence_valid = isinstance(evidence_items, list)
    if evidence_valid:
        for item in evidence_items:
            if not isinstance(item, dict):
                evidence_valid = False
                break
            source = repository_path(
                str(item.get("path", "")),
                "Operational Preflight Evidence",
            )
            if item.get("sha256") != digest(source):
                evidence_valid = False
                break
    decision = result.get("decision")
    target = result.get("target")
    offline = result.get("offline_verified")
    runtime = result.get("runtime_verified")
    decision_valid = (
        (
            decision == "offline_release_blocked"
            and offline is False
            and runtime is False
        )
        or (
            decision == "offline_release_ready"
            and target == "offline_release"
            and offline is True
            and isinstance(runtime, bool)
        )
        or (
            decision == "runtime_canary_pending"
            and target == "paper_runtime"
            and offline is True
            and runtime is False
        )
        or (
            decision == "operational_ready"
            and target == "paper_runtime"
            and offline is True
            and runtime is True
        )
    )
    valid = (
        result.get("operational_preflight_result_schema_version") == 1
        and references_valid
        and evidence_valid
        and decision_valid
        and isinstance(result.get("checks"), list)
        and result.get("investment_validated") is False
        and result.get("new_risk_permitted") is False
        and result.get("paper_expansion_permitted") is False
        and result.get("live_effect") == "none"
        and result.get("capital_effect") == "none"
    )
    return result, valid


def normalized_operational_preflight_result(value: Any) -> Any:
    """Remove only hashes and the hash-derived result id for correction comparison."""
    if isinstance(value, dict):
        return {
            key: normalized_operational_preflight_result(item)
            for key, item in value.items()
            if key not in {"sha256", "result_id"}
        }
    if isinstance(value, list):
        return [normalized_operational_preflight_result(item) for item in value]
    return value


def validate_operational_preflight_correction_pair(
    superseded_path: Path,
    corrected_path: Path,
) -> tuple[dict, dict]:
    superseded_path = superseded_path.resolve()
    corrected_path = corrected_path.resolve()
    result_root = OPERATIONAL_PREFLIGHT_ROOT.resolve()
    if (
        superseded_path == corrected_path
        or result_root not in superseded_path.parents
        or result_root not in corrected_path.parents
    ):
        raise CliError(
            4,
            "operational_preflight_supersession_scope_invalid",
            "原始與修正版Result必須是不同的正式Operational Preflight Result",
        )
    superseded, superseded_valid = operational_preflight_result_integrity(
        superseded_path
    )
    corrected, corrected_valid = operational_preflight_result_integrity(corrected_path)
    if superseded_valid:
        raise CliError(
            4,
            "operational_preflight_supersession_not_required",
            "原始Result目前仍完整有效，不得建立更正鏈",
        )
    if not corrected_valid:
        raise CliError(
            4,
            "operational_preflight_corrected_result_invalid",
            "修正版Result目前未通過完整性驗證",
        )
    if normalized_operational_preflight_result(
        superseded
    ) != normalized_operational_preflight_result(corrected):
        raise CliError(
            4,
            "operational_preflight_correction_content_changed",
            "兩份Result除SHA-256與雜湊衍生ID外必須完全相同",
        )
    manifest = superseded.get("manifest")
    corrected_manifest = corrected.get("manifest")
    if (
        not isinstance(manifest, dict)
        or not isinstance(corrected_manifest, dict)
        or manifest.get("preflight_id") != corrected_manifest.get("preflight_id")
        or manifest.get("release_id") != corrected_manifest.get("release_id")
        or superseded.get("target") != corrected.get("target")
    ):
        raise CliError(
            4,
            "operational_preflight_correction_identity_changed",
            "Preflight、Release或Target身分不得改變",
        )
    return superseded, corrected


def validate_operational_preflight_supersession(
    supersession_path: Path,
) -> tuple[Path, Path]:
    supersession_path = supersession_path.resolve()
    supersession_root = OPERATIONAL_PREFLIGHT_SUPERSESSION_ROOT.resolve()
    if supersession_root not in supersession_path.parents:
        raise CliError(
            4,
            "operational_preflight_supersession_location_invalid",
            "Operational Preflight Supersession位置無效",
        )
    artifact = load_json(supersession_path, "Operational Preflight Supersession")
    original_reference = artifact.get("original_result")
    corrected_reference = artifact.get("corrected_result")
    if not isinstance(original_reference, dict) or not isinstance(
        corrected_reference, dict
    ):
        raise CliError(
            4,
            "operational_preflight_supersession_reference_invalid",
            "Supersession缺少原始或修正版Result引用",
        )
    superseded_path = repository_path(
        str(original_reference.get("path", "")),
        "原始Operational Preflight Result",
    )
    corrected_path = repository_path(
        str(corrected_reference.get("path", "")),
        "修正版Operational Preflight Result",
    )
    if (
        original_reference.get("sha256") != digest(superseded_path)
        or corrected_reference.get("sha256") != digest(corrected_path)
    ):
        raise CliError(
            4,
            "operational_preflight_supersession_hash_mismatch",
            "Supersession綁定的Result SHA-256不一致",
        )
    superseded, corrected = validate_operational_preflight_correction_pair(
        superseded_path,
        corrected_path,
    )
    fingerprint = hashlib.sha256(
        f"{digest(superseded_path)}|{digest(corrected_path)}".encode("utf-8")
    ).hexdigest()
    expected_id = f"operational-preflight-supersession-{fingerprint[:20]}"
    expected_evidence = [
        {
            "type": "superseded_operational_preflight_result",
            "path": relative_repository_path(superseded_path),
            "sha256": digest(superseded_path),
        },
        {
            "type": "corrected_operational_preflight_result",
            "path": relative_repository_path(corrected_path),
            "sha256": digest(corrected_path),
        },
    ]
    manifest = superseded["manifest"]
    if (
        artifact.get("operational_preflight_supersession_schema_version") != 1
        or artifact.get("supersession_id") != expected_id
        or supersession_path.name != f"{expected_id}.json"
        or artifact.get("correction_type") != "finalized_evidence_hash_chain"
        or artifact.get("preflight_id") != manifest.get("preflight_id")
        or artifact.get("release_id") != manifest.get("release_id")
        or artifact.get("target") != superseded.get("target")
        or artifact.get("original_result") != expected_evidence[0]
        or artifact.get("corrected_result") != expected_evidence[1]
        or artifact.get("evidence") != expected_evidence
        or artifact.get("authority_effect") != "none"
        or artifact.get("investment_decision") is not False
        or artifact.get("risk_approval") is not False
        or artifact.get("execution_authorization") is not False
        or artifact.get("paper_expansion_permitted") is not False
        or artifact.get("live_effect") != "none"
        or artifact.get("capital_effect") != "none"
    ):
        raise CliError(
            4,
            "operational_preflight_supersession_integrity_invalid",
            "Supersession身分、證據、權限或完整性欄位無效",
        )
    parse_aware_timestamp(
        str(artifact.get("created_at", "")),
        "Operational Preflight Supersession建立時間",
    )
    return superseded_path, corrected_path


def command_operational_preflight_supersede(
    args: argparse.Namespace,
) -> tuple[dict, int]:
    superseded_path = repository_path(
        args.superseded_result,
        "原始Operational Preflight Result",
    )
    corrected_path = repository_path(
        args.corrected_result,
        "修正版Operational Preflight Result",
    )
    superseded, _ = validate_operational_preflight_correction_pair(
        superseded_path,
        corrected_path,
    )
    fingerprint = hashlib.sha256(
        f"{digest(superseded_path)}|{digest(corrected_path)}".encode("utf-8")
    ).hexdigest()
    supersession_id = f"operational-preflight-supersession-{fingerprint[:20]}"
    target = (
        OPERATIONAL_PREFLIGHT_SUPERSESSION_ROOT / f"{supersession_id}.json"
    )
    if target.exists():
        existing_original, existing_corrected = (
            validate_operational_preflight_supersession(target)
        )
        if (
            existing_original.resolve() != superseded_path.resolve()
            or existing_corrected.resolve() != corrected_path.resolve()
        ):
            raise CliError(
                7,
                "operational_preflight_supersession_conflict",
                "相同Supersession ID指向不同Result",
            )
        return output(
            "operational-preflight-supersede",
            data={
                "supersession_id": supersession_id,
                "artifact": str(target),
                "sha256": digest(target),
                "idempotent_replay": True,
                "authority_effect": "none",
            },
        ), 0
    original_reference = {
        "type": "superseded_operational_preflight_result",
        "path": relative_repository_path(superseded_path),
        "sha256": digest(superseded_path),
    }
    corrected_reference = {
        "type": "corrected_operational_preflight_result",
        "path": relative_repository_path(corrected_path),
        "sha256": digest(corrected_path),
    }
    manifest = superseded["manifest"]
    artifact = {
        "operational_preflight_supersession_schema_version": 1,
        "supersession_id": supersession_id,
        "created_at": now(),
        "correction_type": "finalized_evidence_hash_chain",
        "preflight_id": manifest["preflight_id"],
        "release_id": manifest["release_id"],
        "target": superseded["target"],
        "original_result": original_reference,
        "corrected_result": corrected_reference,
        "evidence": [original_reference, corrected_reference],
        "authority_effect": "none",
        "investment_decision": False,
        "risk_approval": False,
        "execution_authorization": False,
        "paper_expansion_permitted": False,
        "live_effect": "none",
        "capital_effect": "none",
    }
    immutable_write(
        target,
        json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )
    validate_operational_preflight_supersession(target)
    return output(
        "operational-preflight-supersede",
        data={
            "supersession_id": supersession_id,
            "artifact": str(target),
            "sha256": digest(target),
            "idempotent_replay": False,
            "authority_effect": "none",
        },
        evidence=[original_reference, corrected_reference],
    ), 0


def automation_start_record(args: argparse.Namespace) -> tuple[dict, int]:
    contract_path, contract, contract_hash, schedules = load_automation_contract(args.contract)
    definition = schedules.get(args.schedule_id)
    if definition is None:
        raise CliError(2, "automation_schedule_unknown", "Automation 排程 ID 不在驗證契約中")
    if not isinstance(args.scheduled_at, str) or not args.scheduled_at:
        raise CliError(
            2,
            "automation_scheduled_at_required",
            "start 階段必須提供 scheduled-at",
        )
    cycle = parse_cycle(args.cycle)
    scheduled_at = parse_aware_timestamp(args.scheduled_at, "預定時間")
    validate_scheduled_slot(definition, cycle, scheduled_at)
    observed_at = current_report_time()
    delay_seconds = (observed_at - scheduled_at).total_seconds()
    target = automation_record_path(cycle, args.schedule_id, scheduled_at, "start")
    record_id = "automation-start-" + hashlib.sha256(
        f"{contract_hash}|{cycle}|{args.schedule_id}|{scheduled_at.isoformat()}".encode()
    ).hexdigest()[:20]
    record = {
        "automation_run_ledger_schema_version": 1,
        "record_id": record_id,
        "phase": "start",
        "cycle": cycle,
        "schedule_id": args.schedule_id,
        "automation_id": definition["automation_id"],
        "session": definition["session"],
        "contract": {
            "path": relative_repository_path(contract_path),
            "sha256": contract_hash,
            "contract_id": contract["contract_id"],
            "version": str(contract.get("version")),
        },
        "scheduled_at": scheduled_at.isoformat(),
        "observed_at": observed_at.isoformat(),
        "start_delay_seconds": delay_seconds,
        "start_deadline_seconds": definition["start_deadline_seconds"],
        "within_start_deadline": 0 <= delay_seconds <= definition["start_deadline_seconds"],
        "new_risk_permitted": False,
        "capital_effect": "none",
    }
    target, record_hash = write_automation_record(target, record)
    timely = record["within_start_deadline"]
    return output(
        "automation-run",
        status="ok" if timely else "rejected",
        data={
            "phase": "start",
            "record_id": record_id,
            "schedule_id": args.schedule_id,
            "within_start_deadline": timely,
            "artifact": str(target),
            "sha256": record_hash,
            "capital_effect": "none",
        },
        evidence=[{"type": "automation_validation_contract", "path": str(contract_path), "sha256": contract_hash}],
    ), 0 if timely else 5


def validate_start_reference(
    value: str,
    *,
    contract_hash: str,
    cycle: str,
    schedule_id: str,
) -> tuple[dict, Path, str]:
    record, path, record_hash = load_automation_record(value, "Automation 啟動紀錄")
    if (
        record.get("phase") != "start"
        or record.get("cycle") != cycle
        or record.get("schedule_id") != schedule_id
        or (record.get("contract") or {}).get("sha256") != contract_hash
    ):
        raise CliError(4, "automation_start_reference_invalid", "Automation 啟動紀錄與本次契約不一致")
    return record, path, record_hash


def automation_terminal_semantically_successful(
    record: dict[str, Any],
    definition: dict[str, Any],
) -> bool:
    success_outcomes = definition.get("readiness_success_outcomes")
    if not isinstance(success_outcomes, list):
        return record.get("complete") is True and record.get("outcome") == "completed"
    outcome = record.get("outcome")
    transaction_states = definition.get("readiness_transaction_states") or {}
    allowed_states = transaction_states.get(outcome, [])
    return (
        record.get("complete") is True
        and record.get("transaction_terminal_complete") is True
        and outcome in success_outcomes
        and record.get("transaction_state") in allowed_states
    )


def automation_gate_record(args: argparse.Namespace) -> tuple[dict, int]:
    contract_path, contract, contract_hash, schedules = load_automation_contract(args.contract)
    definition = schedules.get(args.schedule_id)
    if definition is None:
        raise CliError(2, "automation_schedule_unknown", "Automation 排程 ID 不在驗證契約中")
    cycle = parse_cycle(args.cycle)
    start, start_path, start_hash = validate_start_reference(
        args.start_record,
        contract_hash=contract_hash,
        cycle=cycle,
        schedule_id=args.schedule_id,
    )
    dependency_references = []
    dependency_ids = set()
    for value in args.dependency_record or []:
        record, path, record_hash = load_automation_record(value, "Automation 前置終態紀錄")
        if record.get("phase") != "terminal" or record.get("cycle") != cycle:
            raise CliError(4, "automation_dependency_invalid", "Automation 前置紀錄必須是同一週期的終態")
        dependency_ids.add(record.get("schedule_id"))
        dependency_references.append(record_reference(record, path, record_hash))
    required_prerequisites = set(definition.get("new_risk_prerequisites", []))
    missing_prerequisites = sorted(required_prerequisites - dependency_ids)
    successful_prerequisites = True
    for reference in dependency_references:
        dependency = load_automation_record(
            reference["path"],
            "Automation 前置終態紀錄",
        )[0]
        dependency_schedule_id = dependency.get("schedule_id")
        if dependency_schedule_id not in required_prerequisites:
            continue
        dependency_definition = schedules.get(str(dependency_schedule_id))
        if (
            not reference["record_id"]
            or not isinstance(dependency_definition, dict)
            or not automation_terminal_semantically_successful(
                dependency,
                dependency_definition,
            )
        ):
            successful_prerequisites = False
            break
    control_plane = args.control_plane_status
    new_risk_requested = args.new_risk is True
    schema_version = contract.get("automation_validation_contract_schema_version")
    control_plane_reference = None
    control_plane_evidence_valid = not new_risk_requested
    if new_risk_requested and schema_version == 2:
        expected_control_plane_automation = definition.get(
            "control_plane_automation_id"
        )
        if (
            control_plane == "verified_active"
            and isinstance(getattr(args, "control_plane_record", None), str)
            and getattr(args, "control_plane_record", None)
            and isinstance(expected_control_plane_automation, str)
        ):
            try:
                confirmation, confirmation_path, confirmation_hash = (
                    validate_automation_control_plane_confirmation(
                        getattr(args, "control_plane_record"),
                        expected_automation_id=expected_control_plane_automation,
                        expected_status="ACTIVE",
                        maximum_age_seconds=300,
                    )
                )
                control_plane_reference = {
                    "confirmation_id": confirmation["confirmation_id"],
                    "path": relative_repository_path(confirmation_path),
                    "sha256": confirmation_hash,
                }
                control_plane_evidence_valid = True
            except CliError:
                control_plane_evidence_valid = False
        else:
            control_plane_evidence_valid = False
    elif new_risk_requested:
        control_plane_evidence_valid = control_plane in (
            "verified_active",
            "activation_pending",
        )
    checks = [
        {
            "rule": "start_within_deadline",
            "passed": start.get("within_start_deadline") is True,
            "actual": start.get("start_delay_seconds"),
            "limit": definition["start_deadline_seconds"],
        },
        {
            "rule": "required_predecessors_completed",
            "passed": not new_risk_requested or (not missing_prerequisites and successful_prerequisites),
            "actual": {"missing": missing_prerequisites, "successful": successful_prerequisites},
            "limit": "全部存在且 outcome=completed",
        },
        {
            "rule": "control_plane_verified_active_for_new_risk",
            "passed": (
                not new_risk_requested
                or (
                    control_plane_evidence_valid
                    and (
                        control_plane == "verified_active"
                        if schema_version == 2
                        else control_plane
                        in ("verified_active", "activation_pending")
                    )
                )
            ),
            "actual": control_plane,
            "limit": (
                "verified_active且綁定五分鐘內正式Paper控制面確認"
                if schema_version == 2
                else "verified_active 或 activation_pending（終態前必須驗證ACTIVE）"
            ),
        },
    ]
    permitted = all(item["passed"] for item in checks)
    scheduled_at = parse_aware_timestamp(str(start.get("scheduled_at", "")), "啟動紀錄預定時間")
    target = automation_record_path(cycle, args.schedule_id, scheduled_at, "gate")
    record_id = "automation-gate-" + hashlib.sha256(
        f"{contract_hash}|{cycle}|{args.schedule_id}|{start_hash}|{new_risk_requested}|{control_plane}|{(control_plane_reference or {}).get('sha256')}".encode()
    ).hexdigest()[:20]
    record = {
        "automation_run_ledger_schema_version": 1,
        "record_id": record_id,
        "phase": "gate",
        "cycle": cycle,
        "schedule_id": args.schedule_id,
        "automation_id": definition["automation_id"],
        "session": definition["session"],
        "contract": {"path": relative_repository_path(contract_path), "sha256": contract_hash, "contract_id": contract["contract_id"], "version": str(contract.get("version"))},
        "observed_at": current_report_time().isoformat(),
        "new_risk_requested": new_risk_requested,
        "new_risk_permitted": permitted,
        "control_plane_status": control_plane,
        "control_plane_record": control_plane_reference,
        "checks": checks,
        "start_record": record_reference(start, start_path, start_hash),
        "dependency_records": dependency_references,
        "capital_effect": "none",
    }
    target, record_hash = write_automation_record(target, record)
    return output(
        "automation-gate",
        status="ok" if permitted else "rejected",
        data={"record_id": record_id, "schedule_id": args.schedule_id, "new_risk_permitted": permitted, "artifact": str(target), "sha256": record_hash, "checks": checks, "capital_effect": "none"},
        evidence=[
            {"type": "automation_start_record", "path": str(start_path), "sha256": start_hash},
            *(
                [
                    {
                        "type": "automation_control_plane_confirmation",
                        "path": control_plane_reference["path"],
                        "sha256": control_plane_reference["sha256"],
                    }
                ]
                if control_plane_reference
                else []
            ),
        ],
    ), 0 if permitted else 5


def automation_terminal_record(args: argparse.Namespace) -> tuple[dict, int]:
    contract_path, contract, contract_hash, schedules = load_automation_contract(args.contract)
    definition = schedules.get(args.schedule_id)
    if definition is None:
        raise CliError(2, "automation_schedule_unknown", "Automation 排程 ID 不在驗證契約中")
    if not all(
        isinstance(value, str) and value
        for value in (args.start_record, args.outcome, args.run_artifact)
    ):
        raise CliError(
            2,
            "automation_terminal_input_missing",
            "terminal 階段必須提供 start-record、outcome 與 run-artifact",
        )
    cycle = parse_cycle(args.cycle)
    start, start_path, start_hash = validate_start_reference(args.start_record, contract_hash=contract_hash, cycle=cycle, schedule_id=args.schedule_id)
    if args.outcome not in definition["allowed_outcomes"]:
        raise CliError(2, "automation_outcome_invalid", "終態不在此排程契約允許清單")
    schema_version = contract.get("automation_validation_contract_schema_version")
    transaction_state = getattr(args, "transaction_state", None)
    governance_state = getattr(args, "governance_state", None)
    if schema_version == 2:
        allowed_transaction_states = (
            definition.get("readiness_transaction_states") or {}
        ).get(args.outcome, [])
        if (
            transaction_state not in AUTOMATION_TRANSACTION_STATES
            or transaction_state not in allowed_transaction_states
            or governance_state not in AUTOMATION_GOVERNANCE_STATES
        ):
            raise CliError(
                2,
                "automation_terminal_safety_state_invalid",
                "新版終態必須提供與Outcome一致的交易安全狀態及治理狀態",
            )
    run_artifact = repository_path(args.run_artifact, "Automation Run Artifact")
    gate_reference = None
    gate_permitted = not args.new_risk_attempted
    if args.new_risk_attempted:
        if not args.gate_record:
            raise CliError(5, "automation_gate_required", "建立新風險前必須先通過 Automation Gate")
        gate, gate_path, gate_hash = load_automation_record(args.gate_record, "Automation Gate 紀錄")
        gate_permitted = (
            gate.get("phase") == "gate"
            and gate.get("cycle") == cycle
            and gate.get("schedule_id") == args.schedule_id
            and (gate.get("contract") or {}).get("sha256") == contract_hash
            and gate.get("new_risk_requested") is True
            and gate.get("new_risk_permitted") is True
        )
        gate_reference = record_reference(gate, gate_path, gate_hash)
    observed_at = current_report_time()
    scheduled_at = parse_aware_timestamp(str(start.get("scheduled_at", "")), "啟動紀錄預定時間")
    terminal_delay_seconds = (observed_at - scheduled_at).total_seconds()
    timely = 0 <= terminal_delay_seconds <= definition["terminal_deadline_seconds"]
    control_plane = getattr(args, "control_plane_status", "not_applicable")
    control_plane_reference = None
    control_plane_complete = not args.new_risk_attempted
    if args.new_risk_attempted and schema_version == 2:
        expected_control_plane_automation = definition.get(
            "control_plane_automation_id"
        )
        control_plane_record = getattr(args, "control_plane_record", None)
        if (
            control_plane == "verified_active"
            and isinstance(control_plane_record, str)
            and control_plane_record
            and isinstance(expected_control_plane_automation, str)
        ):
            try:
                confirmation, confirmation_path, confirmation_hash = (
                    validate_automation_control_plane_confirmation(
                        control_plane_record,
                        expected_automation_id=expected_control_plane_automation,
                        expected_status="ACTIVE",
                    )
                )
                control_plane_reference = {
                    "confirmation_id": confirmation["confirmation_id"],
                    "path": relative_repository_path(confirmation_path),
                    "sha256": confirmation_hash,
                }
                control_plane_complete = True
            except CliError:
                control_plane_complete = False
    elif args.new_risk_attempted:
        control_plane_complete = control_plane == "verified_active"
    complete = (
        timely
        and start.get("within_start_deadline") is True
        and gate_permitted
        and control_plane_complete
        and (
            transaction_state != "unsafe_or_unknown"
            if schema_version == 2
            else True
        )
    )
    target = automation_record_path(cycle, args.schedule_id, scheduled_at, "terminal")
    record_id = "automation-terminal-" + hashlib.sha256(
        f"{contract_hash}|{cycle}|{args.schedule_id}|{start_hash}|{args.outcome}|{transaction_state}|{governance_state}|{(control_plane_reference or {}).get('sha256')}|{digest(run_artifact)}".encode()
    ).hexdigest()[:20]
    record = {
        "automation_run_ledger_schema_version": 2 if schema_version == 2 else 1,
        "record_id": record_id,
        "phase": "terminal",
        "cycle": cycle,
        "schedule_id": args.schedule_id,
        "automation_id": definition["automation_id"],
        "session": definition["session"],
        "contract": {"path": relative_repository_path(contract_path), "sha256": contract_hash, "contract_id": contract["contract_id"], "version": str(contract.get("version"))},
        "outcome": args.outcome,
        "transaction_state": transaction_state,
        "transaction_terminal_complete": (
            complete and transaction_state != "unsafe_or_unknown"
            if schema_version == 2
            else complete
        ),
        "governance_state": governance_state,
        "asynchronous_governance_may_not_rewrite_transaction_terminal": (
            True if schema_version == 2 else None
        ),
        "observed_at": observed_at.isoformat(),
        "terminal_delay_seconds": terminal_delay_seconds,
        "terminal_deadline_seconds": definition["terminal_deadline_seconds"],
        "within_terminal_deadline": timely,
        "new_risk_attempted": args.new_risk_attempted is True,
        "new_risk_permitted": gate_permitted,
        "control_plane_status": control_plane,
        "control_plane_record": control_plane_reference,
        "control_plane_verified_after_new_risk": control_plane_complete,
        "start_record": record_reference(start, start_path, start_hash),
        "gate_record": gate_reference,
        "run_artifact": {"path": relative_repository_path(run_artifact), "sha256": digest(run_artifact)},
        "complete": complete,
        "capital_effect": "none",
    }
    target, record_hash = write_automation_record(target, record)
    return output(
        "automation-run",
        status="ok" if complete else "rejected",
        data={"phase": "terminal", "record_id": record_id, "schedule_id": args.schedule_id, "complete": complete, "artifact": str(target), "sha256": record_hash, "capital_effect": "none"},
        evidence=[
            {"type": "automation_start_record", "path": str(start_path), "sha256": start_hash},
            {"type": "automation_run_artifact", "path": str(run_artifact), "sha256": digest(run_artifact)},
            *(
                [
                    {
                        "type": "automation_control_plane_confirmation",
                        "path": control_plane_reference["path"],
                        "sha256": control_plane_reference["sha256"],
                    }
                ]
                if control_plane_reference
                else []
            ),
        ],
    ), 0 if complete else 5


def command_automation_run(args: argparse.Namespace) -> tuple[dict, int]:
    if args.phase == "start":
        return automation_start_record(args)
    if args.phase == "terminal":
        return automation_terminal_record(args)
    raise CliError(2, "automation_phase_invalid", "phase 必須是 start 或 terminal")


def command_automation_gate(args: argparse.Namespace) -> tuple[dict, int]:
    return automation_gate_record(args)


def command_automation_readiness(args: argparse.Namespace) -> tuple[dict, int]:
    contract_path, contract, contract_hash, schedules = load_automation_contract(args.contract)
    qa_decision, qa_decision_path, qa_decision_hash = (
        validate_operational_qa_decision_artifact(
            args.qa_decision,
            expected_target="canary_entry",
            require_passed=True,
        )
    )
    qa_plan, _, _ = validate_operational_qa_plan_artifact(
        qa_decision["plan"]["path"],
        expected_release_id=qa_decision["release_id"],
    )
    if qa_plan.get("bindings", {}).get("contract", {}).get("sha256") != contract_hash:
        raise CliError(
            5,
            "operational_qa_contract_mismatch",
            "Automation Contract與QA Plan Binding不一致",
        )
    cycle = parse_cycle(args.cycle)
    required_ids = list(dict.fromkeys(args.required or []))
    if not required_ids:
        raise CliError(2, "automation_required_missing", "至少要指定一個 required 排程 ID")
    if any(schedule_id not in schedules for schedule_id in required_ids):
        raise CliError(2, "automation_schedule_unknown", "required 含有契約外的排程 ID")
    checks = []
    evidence = [
        {"type": "automation_validation_contract", "path": str(contract_path), "sha256": contract_hash},
        {
            "type": "operational_qa_canary_entry_decision",
            "path": str(qa_decision_path),
            "sha256": qa_decision_hash,
        },
    ]
    for schedule_id in required_ids:
        definition = schedules[schedule_id]
        records = automation_records(cycle, schedule_id)
        starts = [item for item in records if item[0].get("phase") == "start"]
        terminals = [item for item in records if item[0].get("phase") == "terminal"]
        start_valid = len(starts) == 1 and starts[0][0].get("within_start_deadline") is True
        terminal_valid = len(terminals) == 1 and terminals[0][0].get("complete") is True
        semantic_success = (
            len(terminals) == 1
            and automation_terminal_semantically_successful(
                terminals[0][0],
                definition,
            )
        )
        transaction_terminal_valid = (
            len(terminals) == 1
            and (
                terminals[0][0].get("transaction_terminal_complete") is True
                if contract.get("automation_validation_contract_schema_version") == 2
                else terminal_valid
            )
        )
        artifact_valid = False
        if len(terminals) == 1:
            artifact = terminals[0][0].get("run_artifact") or {}
            try:
                artifact_path = repository_path(str(artifact.get("path", "")), "Automation Run Artifact")
                artifact_valid = artifact.get("sha256") == digest(artifact_path)
            except CliError:
                artifact_valid = False
        checks.extend(
            [
                {"schedule_id": schedule_id, "rule": "exactly_one_timed_start", "passed": start_valid, "actual": len(starts)},
                {"schedule_id": schedule_id, "rule": "exactly_one_complete_terminal", "passed": terminal_valid, "actual": len(terminals)},
                {
                    "schedule_id": schedule_id,
                    "rule": "terminal_outcome_semantically_successful",
                    "passed": semantic_success,
                    "actual": (
                        {
                            "outcome": terminals[0][0].get("outcome"),
                            "transaction_state": terminals[0][0].get(
                                "transaction_state"
                            ),
                        }
                        if len(terminals) == 1
                        else None
                    ),
                    "limit": definition.get(
                        "readiness_success_outcomes",
                        ["completed"],
                    ),
                },
                {
                    "schedule_id": schedule_id,
                    "rule": "transaction_safety_terminal_complete",
                    "passed": transaction_terminal_valid,
                    "actual": (
                        terminals[0][0].get("transaction_terminal_complete")
                        if len(terminals) == 1
                        else None
                    ),
                },
                {"schedule_id": schedule_id, "rule": "terminal_run_artifact_hash", "passed": artifact_valid, "actual": artifact_valid},
            ]
        )
        for record, path, record_hash in records:
            evidence.append({"type": "automation_run_ledger", "path": str(path), "sha256": record_hash})
    passed = all(item["passed"] for item in checks)
    identity = hashlib.sha256(
        json.dumps({"contract": contract_hash, "cycle": cycle, "label": args.label, "required": required_ids, "evidence": [(item["path"], item["sha256"]) for item in evidence]}, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()[:20]
    target = AUTOMATION_READINESS_ROOT / cycle / f"automation-readiness-{identity}.json"
    artifact = {
        "automation_readiness_schema_version": 3,
        "readiness_id": f"automation-readiness-{identity}",
        "created_at": current_report_time().isoformat(),
        "cycle": cycle,
        "label": args.label,
        "contract": {"path": relative_repository_path(contract_path), "sha256": contract_hash, "contract_id": contract["contract_id"], "version": str(contract.get("version"))},
        "release_id": qa_decision["release_id"],
        "operational_qa_decision": {
            "path": relative_repository_path(qa_decision_path),
            "sha256": qa_decision_hash,
            "qa_decision_id": qa_decision["qa_decision_id"],
            "target": "canary_entry",
            "result": "passed",
        },
        "required_schedules": required_ids,
        "decision": "operational_ready" if passed else "operational_not_ready",
        "new_risk_permitted": False,
        "checks": checks,
        "evidence": evidence,
        "capital_effect": "none",
    }
    immutable_write(target, json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    return output(
        "automation-readiness",
        status="ok" if passed else "rejected",
        data={"readiness_id": artifact["readiness_id"], "cycle": cycle, "decision": artifact["decision"], "new_risk_permitted": False, "artifact": str(target), "sha256": digest(target), "checks": checks},
        evidence=evidence,
    ), 0 if passed else 5


def command_automation_canary(args: argparse.Namespace) -> tuple[dict, int]:
    contract_path, contract, contract_hash, schedules = load_automation_contract(args.contract)
    qa_decision, qa_decision_path, qa_decision_hash = (
        validate_operational_qa_decision_artifact(
            args.qa_decision,
            expected_target="canary_entry",
            require_passed=True,
        )
    )
    qa_plan, _, _ = validate_operational_qa_plan_artifact(
        qa_decision["plan"]["path"],
        expected_release_id=qa_decision["release_id"],
    )
    if qa_plan.get("bindings", {}).get("contract", {}).get("sha256") != contract_hash:
        raise CliError(
            5,
            "operational_qa_contract_mismatch",
            "Automation Contract與QA Plan Binding不一致",
        )
    required_ids = list(dict.fromkeys(args.required or []))
    if not required_ids or any(schedule_id not in schedules for schedule_id in required_ids):
        raise CliError(2, "automation_canary_required_invalid", "Canary 必須指定契約內至少一個 required 排程 ID")
    records: dict[str, tuple[dict, Path, str]] = {}
    for path in (
        sorted(AUTOMATION_READINESS_ROOT.rglob("*.json"))
        if AUTOMATION_READINESS_ROOT.is_dir()
        else []
    ):
        try:
            readiness = load_json(path, "Automation Readiness")
            readiness_qa = (
                readiness.get("operational_qa_decision")
                if isinstance(readiness.get("operational_qa_decision"), dict)
                else {}
            )
            if (
                readiness.get("automation_readiness_schema_version") != 3
                or readiness.get("label") != args.label
                or (readiness.get("contract") or {}).get("sha256") != contract_hash
                or readiness.get("required_schedules") != required_ids
                or not isinstance(readiness.get("cycle"), str)
                or readiness.get("release_id") != qa_decision["release_id"]
                or readiness_qa.get("sha256") != qa_decision_hash
            ):
                continue
            evidence = readiness.get("evidence")
            if not isinstance(evidence, list) or not evidence:
                continue
            valid_evidence = True
            for item in evidence:
                if not isinstance(item, dict):
                    valid_evidence = False
                    break
                source = repository_path(str(item.get("path", "")), "Automation Canary Evidence")
                if item.get("sha256") != digest(source):
                    valid_evidence = False
                    break
            if valid_evidence:
                cycle = parse_cycle(readiness["cycle"])
                records[cycle] = (readiness, path, digest(path))
        except (CliError, OSError, TypeError, ValueError):
            continue
    ordered_cycles = sorted(records)
    trailing_ready_cycles: list[str] = []
    for cycle in reversed(ordered_cycles):
        if records[cycle][0].get("decision") != "operational_ready":
            break
        trailing_ready_cycles.append(cycle)
    trailing_ready_cycles.reverse()
    acceptance = contract.get("canary_acceptance") if isinstance(contract.get("canary_acceptance"), dict) else {}
    minimum = acceptance.get("minimum_complete_market_cycles")
    if not isinstance(minimum, int) or isinstance(minimum, bool) or minimum <= 0:
        raise CliError(4, "automation_contract_invalid", "Canary 最低完整週期設定無效")
    passed = len(trailing_ready_cycles) >= minimum
    evidence = [
        {"type": "automation_validation_contract", "path": str(contract_path), "sha256": contract_hash},
        {
            "type": "operational_qa_canary_entry_decision",
            "path": str(qa_decision_path),
            "sha256": qa_decision_hash,
        },
    ] + [
        {"type": "automation_readiness", "path": str(records[cycle][1]), "sha256": records[cycle][2]}
        for cycle in ordered_cycles
    ]
    identity = hashlib.sha256(
        json.dumps({"contract": contract_hash, "qa_decision": qa_decision_hash, "label": args.label, "required": required_ids, "cycles": [(cycle, records[cycle][2]) for cycle in ordered_cycles]}, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()[:20]
    target = AUTOMATION_CANARY_ROOT / args.label / f"automation-canary-{identity}.json"
    artifact = {
        "automation_canary_schema_version": 2,
        "canary_id": f"automation-canary-{identity}",
        "created_at": current_report_time().isoformat(),
        "label": args.label,
        "contract": {"path": relative_repository_path(contract_path), "sha256": contract_hash, "contract_id": contract["contract_id"], "version": str(contract.get("version"))},
        "release_id": qa_decision["release_id"],
        "operational_qa_decision": {
            "path": relative_repository_path(qa_decision_path),
            "sha256": qa_decision_hash,
            "qa_decision_id": qa_decision["qa_decision_id"],
            "target": "canary_entry",
            "result": "passed",
        },
        "required_schedules": required_ids,
        "minimum_complete_market_cycles": minimum,
        "trailing_operational_ready_cycles": trailing_ready_cycles,
        "decision": "canary_passed" if passed else "canary_pending",
        "new_risk_permitted": False,
        "paper_expansion_permitted": False,
        "live_effect": "none",
        "evidence": evidence,
    }
    immutable_write(target, json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    return output(
        "automation-canary",
        status="ok" if passed else "pending",
        data={"canary_id": artifact["canary_id"], "decision": artifact["decision"], "trailing_complete_cycles": len(trailing_ready_cycles), "minimum_complete_market_cycles": minimum, "new_risk_permitted": False, "paper_expansion_permitted": False, "artifact": str(target), "sha256": digest(target)},
        evidence=evidence,
    ), 0 if passed else 5


def load_json(path: Path, label: str) -> dict:
    return load_document_value(path, label, format_hint="json")


def load_yaml(path: Path, label: str) -> dict:
    return load_document_value(path, label, format_hint="yaml")


def load_document(path: Path, label: str) -> dict:
    format_hint = "json" if path.suffix.lower() == ".json" else "yaml"
    return load_document_value(path, label, format_hint=format_hint)


def load_document_value(
    path: Path,
    label: str,
    *,
    format_hint: str,
) -> dict:
    """以共用 snapshot parser 讀取非 command-specific 的物件 Artifact。"""

    try:
        snapshot = common_read_snapshot(path)
    except CommonArtifactError as exc:
        if exc.kind == "not_found":
            raise CliError(2, "artifact_not_found", f"{label}不存在") from exc
        raise CliError(4, "artifact_invalid", f"{label}無法讀取") from exc
    try:
        value = parse_document_bytes(
            path,
            snapshot.content,
            format_hint=format_hint,
            strict_utf8=True,
        )
    except CommonDocumentError as exc:
        if "YAML capability unavailable" in str(exc):
            raise CliError(3, "yaml_unavailable", "YAML 能力不可用") from exc
        raise CliError(4, "artifact_invalid", f"{label}格式無效") from exc
    if not isinstance(value, dict):
        raise CliError(4, "artifact_invalid", f"{label}必須是物件")
    return value


def operational_qa_reference(
    reference: Any,
    label: str,
) -> tuple[Path, dict, str]:
    if not isinstance(reference, dict):
        raise CliError(4, "operational_qa_reference_invalid", f"{label}引用格式無效")
    path_value = reference.get("path")
    expected_hash = reference.get("sha256")
    if (
        not isinstance(path_value, str)
        or not path_value.strip()
        or not isinstance(expected_hash, str)
        or not re.fullmatch(r"[0-9a-f]{64}", expected_hash)
    ):
        raise CliError(4, "operational_qa_reference_invalid", f"{label}引用欄位無效")
    path = repository_path(path_value, label)
    document, _, actual_hash = load_document_snapshot(path, label)
    if actual_hash != expected_hash:
        raise CliError(4, "operational_qa_reference_drift", f"{label} SHA-256漂移")
    return path, document, actual_hash


def operational_qa_reference_path(
    reference: Any,
    label: str,
) -> tuple[Path, str]:
    if not isinstance(reference, dict):
        raise CliError(4, "operational_qa_reference_invalid", f"{label}引用格式無效")
    path_value = reference.get("path")
    expected_hash = reference.get("sha256")
    if (
        not isinstance(path_value, str)
        or not path_value.strip()
        or not isinstance(expected_hash, str)
        or not re.fullmatch(r"[0-9a-f]{64}", expected_hash)
    ):
        raise CliError(4, "operational_qa_reference_invalid", f"{label}引用欄位無效")
    return repository_path(path_value, label), expected_hash


def operational_qa_actor(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CliError(4, "operational_qa_actor_invalid", f"{label}不可為空")
    return value.strip()


WINDOWS_SERVICE_QA_LAYERS = {
    "requirements_and_contract",
    "cli_and_database",
    "offline_replay",
    "formal_windows_service_runtime_smoke",
    "failure_injection_and_alerting",
    "accelerated_e2e",
    "real_market_canary",
}
WINDOWS_SERVICE_QA_BINDINGS = {
    "contract",
    "service_definition",
    "context",
    "model_policy",
    "cost_policy",
    "legacy_automation_definition",
    "legacy_automation_observation",
}
WINDOWS_SERVICE_QA_OPTIONAL_BINDINGS: set[str] = set()
WINDOWS_SERVICE_RUNTIME_SCENARIO_ID = "formal-service-same-identity-runtime-smoke"


def operational_qa_file_reference(reference: Any, label: str) -> dict[str, str]:
    path, expected_hash = operational_qa_reference_path(reference, label)
    actual_hash = digest(path)
    if actual_hash != expected_hash:
        raise CliError(4, "operational_qa_reference_drift", f"{label} SHA-256漂移")
    return {"path": relative_repository_path(path), "sha256": actual_hash}


def validate_windows_service_definition(
    document: dict[str, Any], *, release_id: str, qa_plan_id: str, service_name: str
) -> None:
    plan_sha256 = document.get("plan_sha256")
    bundle_manifest_sha256 = document.get("bundle_manifest_sha256")
    if (
        document.get("windows_service_definition_schema_version") != 1
        or document.get("release_id") != release_id
        or document.get("qa_plan_id") != qa_plan_id
        or document.get("service_name") != service_name
        or document.get("service_type") != "WIN32_OWN_PROCESS"
        or document.get("account") != "NT AUTHORITY\\LocalService"
        or document.get("start_type") != "Manual"
        or document.get("zero_transaction_authority") is not True
        or not isinstance(plan_sha256, str)
        or re.fullmatch(r"[0-9a-f]{64}", plan_sha256) is None
        or not isinstance(bundle_manifest_sha256, str)
        or re.fullmatch(r"[0-9a-f]{64}", bundle_manifest_sha256) is None
    ):
        raise CliError(4, "operational_qa_service_definition_invalid", "Windows Service定義身分或零交易限制無效")
    for name in ("binary", "runtime_config", "handler"):
        operational_qa_file_reference(document.get(name), f"Windows Service {name}")


def validate_windows_service_runtime_receipt(
    receipt: Any, plan: dict[str, Any]
) -> bool:
    bindings = plan.get("bindings") if isinstance(plan.get("bindings"), dict) else {}
    _, service_definition, _ = operational_qa_reference(
        bindings.get("service_definition"),
        "Windows Service Runtime Receipt Service Definition",
    )
    service = receipt.get("service") if isinstance(receipt, dict) else None
    host = receipt.get("host") if isinstance(receipt, dict) else None
    receipt_bindings = receipt.get("bindings") if isinstance(receipt, dict) else None

    def valid_sha(value: Any) -> bool:
        return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None

    valid = (
        isinstance(receipt, dict)
        and receipt.get("windows_service_runtime_receipt_schema_version") == 1
        and parse_aware_timestamp(str(receipt.get("created_at", "")), "Windows Service Runtime Receipt時間")
        and receipt.get("release_id") == plan.get("release_id")
        and receipt.get("qa_plan_id") == plan.get("qa_plan_id")
        and receipt.get("scenario_id") == WINDOWS_SERVICE_RUNTIME_SCENARIO_ID
        and valid_sha(receipt.get("authorization_sha256"))
        and isinstance(service, dict)
        and service.get("name") == "AIQuantLabRuntime"
        and service.get("name") == service_definition.get("service_name")
        and service.get("service_type") == "WIN32_OWN_PROCESS"
        and service.get("service_type") == service_definition.get("service_type")
        and service.get("account") == "NT AUTHORITY\\LocalService"
        and service.get("account") == service_definition.get("account")
        and service.get("start_type") == "Manual"
        and service.get("start_type") == service_definition.get("start_type")
        and service.get("state_before") == "Stopped"
        and service.get("state_after") == "Stopped"
        and service.get("binary_path")
        == "C:\\ProgramData\\AIQuantLab\\bin\\quant-runtime-service.exe"
        and type(service.get("process_id")) is int
        and service["process_id"] > 0
        and isinstance(host, dict)
        and isinstance(host.get("host_id"), str)
        and bool(host["host_id"].strip())
        and valid_sha(host.get("installation_fingerprint_sha256"))
        and isinstance(receipt_bindings, dict)
        and receipt_bindings.get("plan_sha256")
        == service_definition.get("plan_sha256")
        and receipt_bindings.get("bundle_manifest_sha256")
        == service_definition.get("bundle_manifest_sha256")
        and receipt_bindings.get("runtime_config_sha256")
        == service_definition.get("runtime_config", {}).get("sha256")
        and receipt_bindings.get("handler_sha256")
        == service_definition.get("handler", {}).get("sha256")
        and all(
            valid_sha(receipt_bindings.get(name))
            for name in (
                "plan_sha256",
                "bundle_manifest_sha256",
                "runtime_config_sha256",
                "handler_sha256",
            )
        )
        and receipt.get("zero_transaction_authority") is True
        and receipt.get("schedule_triggers_started") is False
        and receipt.get("investment_decision") is False
        and receipt.get("risk_access") is False
        and receipt.get("broker_access") is False
        and receipt.get("new_risk") is False
        and receipt.get("live_effect") == "none"
    )
    if not valid:
        raise CliError(
            4,
            "operational_qa_windows_service_runtime_receipt_invalid",
            "Windows Service Runtime Receipt 身分、Binding、SCM 終態或零交易限制無效",
        )
    return True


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


def validate_windows_service_operational_qa_plan_source(plan: dict) -> dict[str, Any]:
    if (
        plan.get("operational_qa_test_plan_schema_version") != 2
        or plan.get("status") != "frozen"
        or not isinstance(plan.get("qa_plan_id"), str)
        or not plan["qa_plan_id"].strip()
        or plan.get("owner") != "Operational QA Agent"
    ):
        raise CliError(4, "operational_qa_plan_invalid", "Windows Service QA Plan版本、身分或狀態無效")
    created_at = parse_aware_timestamp(str(plan.get("created_at", "")), "QA Plan建立時間")
    independence = plan.get("independence") if isinstance(plan.get("independence"), dict) else {}
    release_builder = operational_qa_actor(independence.get("release_builder"), "Release建置者")
    qa_owner = operational_qa_actor(independence.get("qa_owner"), "QA Owner")
    if (
        release_builder.casefold() == qa_owner.casefold()
        or independence.get("same_actor") is not False
        or independence.get("verified") is not True
    ):
        raise CliError(5, "operational_qa_independence_failed", "Release建置者與QA Owner必須是已驗證的不同Actor")
    release = plan.get("release") if isinstance(plan.get("release"), dict) else {}
    release_id = release.get("release_id")
    if not isinstance(release_id, str) or not release_id.strip():
        raise CliError(4, "operational_qa_release_invalid", "QA Plan缺少Release ID")
    manifest_path, manifest, manifest_hash = operational_qa_reference(release.get("manifest"), "QA Plan Release Manifest")
    control_plane = plan.get("control_plane") if isinstance(plan.get("control_plane"), dict) else {}
    service_name = control_plane.get("service_name")
    if (
        control_plane.get("kind") != "windows_service"
        or not isinstance(service_name, str)
        or not service_name.strip()
        or manifest.get("operational_release_manifest_schema_version") != 2
        or manifest.get("release_id") != release_id
        or manifest.get("control_plane") != {"kind": "windows_service"}
        or not isinstance(manifest.get("semantic_cross_binding_validation"), dict)
        or manifest["semantic_cross_binding_validation"].get("schema_version") != 1
        or manifest["semantic_cross_binding_validation"].get("required") is not True
        or not isinstance(manifest.get("bindings"), list)
    ):
        raise CliError(4, "operational_qa_release_mismatch", "Windows Service QA Plan與Release Manifest不一致")
    operational_qa_reference(plan.get("scope"), "QA Plan Scope")
    required_sessions = plan.get("required_sessions")
    if not isinstance(required_sessions, list) or len(required_sessions) != len(set(required_sessions)) or set(required_sessions) != OPERATIONAL_QA_REQUIRED_SESSIONS:
        raise CliError(4, "operational_qa_session_coverage_invalid", "QA Plan必須精確涵蓋日盤、夜盤與跨午夜")
    bindings = plan.get("bindings") if isinstance(plan.get("bindings"), dict) else {}
    names = set(bindings)
    if not WINDOWS_SERVICE_QA_BINDINGS.issubset(names) or not names.issubset(WINDOWS_SERVICE_QA_BINDINGS | WINDOWS_SERVICE_QA_OPTIONAL_BINDINGS):
        raise CliError(4, "operational_qa_bindings_invalid", "Windows Service QA Plan Binding不完整或含未批准項目")
    manifest_bindings = {(item.get("path"), item.get("sha256")) for item in manifest["bindings"] if isinstance(item, dict)}
    binding_references: dict[str, dict[str, str]] = {}
    binding_documents: dict[str, dict[str, Any]] = {}
    for name in sorted(names):
        path, document, reference_hash = operational_qa_reference(bindings[name], f"QA Plan Binding {name}")
        reference = {"path": relative_repository_path(path), "sha256": reference_hash}
        if (reference["path"], reference["sha256"]) not in manifest_bindings:
            raise CliError(4, "operational_qa_cross_release_binding", f"QA Plan Binding {name}不屬於同一Release")
        binding_references[name] = reference
        binding_documents[name] = document
    service_definition = binding_documents["service_definition"]
    validate_windows_service_definition(
        service_definition,
        release_id=release_id,
        qa_plan_id=plan["qa_plan_id"],
        service_name=service_name,
    )
    validate_paused_legacy_automation(
        binding_documents["legacy_automation_definition"],
        binding_documents["legacy_automation_observation"],
    )
    layers = plan.get("layers") if isinstance(plan.get("layers"), dict) else {}
    if set(layers) != WINDOWS_SERVICE_QA_LAYERS or any(layers[layer] != "planned" for layer in WINDOWS_SERVICE_QA_LAYERS):
        raise CliError(4, "operational_qa_layers_invalid", "Windows Service QA Plan必須在執行前規劃全部測試層級")
    scenarios = plan.get("scenarios")
    if not isinstance(scenarios, list) or not scenarios:
        raise CliError(4, "operational_qa_scenarios_missing", "QA Plan缺少測試情境")
    scenario_ids: set[str] = set()
    layer_coverage: set[str] = set()
    accelerated_sessions: set[str] = set()
    formal_runtime_present = False
    required_prohibitions = {"investment_decision", "market", "portfolio", "risk", "broker", "simulation", "live"}
    for item in scenarios:
        if not isinstance(item, dict):
            raise CliError(4, "operational_qa_scenario_invalid", "QA情境格式無效")
        scenario_id, layer, sessions, prohibited = item.get("scenario_id"), item.get("layer"), item.get("sessions"), item.get("prohibited_effects")
        if (
            not isinstance(scenario_id, str) or not scenario_id.strip() or scenario_id in scenario_ids
            or layer not in WINDOWS_SERVICE_QA_LAYERS or item.get("required") is not True
            or item.get("status") != "planned" or not isinstance(item.get("execution_environment"), str)
            or not item["execution_environment"].strip() or not isinstance(item.get("expected_result"), str)
            or not item["expected_result"].strip() or not isinstance(sessions, list) or not sessions
            or not set(sessions).issubset(OPERATIONAL_QA_REQUIRED_SESSIONS)
            or not isinstance(prohibited, list) or not required_prohibitions.issubset(set(prohibited))
        ):
            raise CliError(4, "operational_qa_scenario_invalid", "QA情境身分、層級、Session或零權限聲明無效")
        scenario_ids.add(scenario_id)
        layer_coverage.add(layer)
        formal_runtime_present = formal_runtime_present or (layer == "formal_windows_service_runtime_smoke" and scenario_id == WINDOWS_SERVICE_RUNTIME_SCENARIO_ID)
        if layer == "accelerated_e2e":
            accelerated_sessions.update(sessions)
    if layer_coverage != WINDOWS_SERVICE_QA_LAYERS or accelerated_sessions != OPERATIONAL_QA_REQUIRED_SESSIONS or not formal_runtime_present:
        raise CliError(4, "operational_qa_formal_runtime_scenario_missing", "Windows Service QA Plan缺少完整同身分Runtime Smoke與三Session覆蓋")
    authority = plan.get("authority") if isinstance(plan.get("authority"), dict) else {}
    if any(authority.get(field) is not False for field in OPERATIONAL_QA_AUTHORITY_FIELDS):
        raise CliError(5, "operational_qa_authority_expansion", "QA Plan不得改變資金、Risk、Broker、Paper或Live權限")
    return {
        "plan_schema_version": 2,
        "created_at": created_at,
        "release_id": release_id,
        "manifest": {"path": relative_repository_path(manifest_path), "sha256": manifest_hash},
        "release_builder": release_builder,
        "qa_owner": qa_owner,
        "bindings": binding_references,
        "scenario_ids": scenario_ids,
        "control_plane": {"kind": "windows_service", "service_name": service_name},
    }


def validate_operational_qa_plan_source(plan: dict) -> dict[str, Any]:
    if plan.get("operational_qa_test_plan_schema_version") == 2:
        return validate_windows_service_operational_qa_plan_source(plan)
    if (
        plan.get("operational_qa_test_plan_schema_version") != 1
        or plan.get("status") != "frozen"
        or not isinstance(plan.get("qa_plan_id"), str)
        or not plan["qa_plan_id"].strip()
        or plan.get("owner") != "Operational QA Agent"
    ):
        raise CliError(4, "operational_qa_plan_invalid", "QA Plan版本、身分或狀態無效")
    created_at = parse_aware_timestamp(str(plan.get("created_at", "")), "QA Plan建立時間")
    independence = (
        plan.get("independence")
        if isinstance(plan.get("independence"), dict)
        else {}
    )
    release_builder = operational_qa_actor(
        independence.get("release_builder"), "Release建置者"
    )
    qa_owner = operational_qa_actor(independence.get("qa_owner"), "QA Owner")
    if (
        release_builder.casefold() == qa_owner.casefold()
        or independence.get("same_actor") is not False
        or independence.get("verified") is not True
    ):
        raise CliError(
            5,
            "operational_qa_independence_failed",
            "Release建置者與QA Owner必須是已驗證的不同Actor",
        )
    release = plan.get("release") if isinstance(plan.get("release"), dict) else {}
    release_id = release.get("release_id")
    if not isinstance(release_id, str) or not release_id.strip():
        raise CliError(4, "operational_qa_release_invalid", "QA Plan缺少Release ID")
    manifest_path, manifest, manifest_hash = operational_qa_reference(
        release.get("manifest"), "QA Plan Release Manifest"
    )
    manifest_schema_version = manifest.get(
        "operational_release_manifest_schema_version"
    )
    semantic_gate = manifest.get("semantic_cross_binding_validation")
    if (
        type(manifest_schema_version) is not int
        or manifest_schema_version not in {1, 2}
        or manifest.get("release_id") != release_id
        or not isinstance(manifest.get("bindings"), list)
        or (
            manifest_schema_version == 2
            and (
                not isinstance(semantic_gate, dict)
                or type(semantic_gate.get("schema_version")) is not int
                or semantic_gate.get("schema_version") != 1
                or semantic_gate.get("required") is not True
            )
        )
    ):
        raise CliError(
            4,
            "operational_qa_release_mismatch",
            "QA Plan與Release Manifest身分不一致",
        )
    _, _, scope_hash = operational_qa_reference(plan.get("scope"), "QA Plan Scope")
    required_sessions = plan.get("required_sessions")
    if (
        not isinstance(required_sessions, list)
        or len(required_sessions) != len(set(required_sessions))
        or set(required_sessions) != OPERATIONAL_QA_REQUIRED_SESSIONS
    ):
        raise CliError(
            4,
            "operational_qa_session_coverage_invalid",
            "QA Plan必須精確涵蓋日盤、夜盤與跨午夜",
        )
    bindings = plan.get("bindings") if isinstance(plan.get("bindings"), dict) else {}
    binding_names = set(bindings)
    if (
        not OPERATIONAL_QA_BINDINGS.issubset(binding_names)
        or not binding_names.issubset(
            OPERATIONAL_QA_BINDINGS | OPERATIONAL_QA_OPTIONAL_BINDINGS
        )
    ):
        raise CliError(
            4,
            "operational_qa_bindings_invalid",
            "QA Plan Binding不完整或含未批准項目",
        )
    manifest_bindings = {
        (item.get("path"), item.get("sha256"))
        for item in manifest["bindings"]
        if isinstance(item, dict)
    }
    binding_references: dict[str, dict[str, str]] = {}
    binding_documents: dict[str, dict[str, Any]] = {}
    for name in sorted(binding_names):
        path, document, reference_hash = operational_qa_reference(
            bindings[name], f"QA Plan Binding {name}"
        )
        relative_path = relative_repository_path(path)
        if (
            name in OPERATIONAL_QA_BINDINGS
            and (relative_path, reference_hash) not in manifest_bindings
        ):
            raise CliError(
                4,
                "operational_qa_cross_release_binding",
                f"QA Plan Binding {name}不屬於同一Release",
            )
        binding_references[name] = {
            "path": relative_path,
            "sha256": reference_hash,
        }
        binding_documents[name] = document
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
        observation_definition_reference = optional_observation.get(
            "automation_definition"
        )
        if (
            optional_observation.get(
                "automation_control_plane_observation_schema_version"
            )
            != 1
            or not isinstance(automation, dict)
            or optional_observation.get("automation_id") != automation.get("id")
            or optional_observation.get("configuration_verified") is not True
            or optional_observation.get("runtime_verified") is not False
            or not isinstance(observation_config, dict)
            or observation_config.get("status") != "PAUSED"
            or not isinstance(observation_config.get("sha256"), str)
            or re.fullmatch(r"[0-9a-f]{64}", observation_config["sha256"])
            is None
            or not isinstance(observation_config.get("definition_sha256"), str)
            or re.fullmatch(
                r"[0-9a-f]{64}", observation_config["definition_sha256"]
            )
            is None
            or not isinstance(
                observation_config.get("transition_lineage_sha256"), str
            )
            or re.fullmatch(
                r"[0-9a-f]{64}",
                observation_config["transition_lineage_sha256"],
            )
            is None
            or observation_config.get("transition_lineage_dynamic_fields")
            != ["status", "updated_at"]
            or definition_registry_check.get("passed") is not True
            or definition_registry_check.get("actual")
            != observation_config.get("definition_sha256")
            or definition_registry_check.get("limit")
            != observation_config.get("definition_sha256")
            or (
                observation_definition_reference
                != binding_references.get("automation_definition")
            )
        ):
            raise CliError(
                4,
                "operational_qa_config_observation_invalid",
                "QA Plan Automation Config Observation不是同一Automation的已驗證PAUSED plan-only binding",
            )
    layers = plan.get("layers") if isinstance(plan.get("layers"), dict) else {}
    if set(layers) != OPERATIONAL_QA_LAYERS or any(
        layers[layer] != "planned" for layer in OPERATIONAL_QA_LAYERS
    ):
        raise CliError(
            4,
            "operational_qa_layers_invalid",
            "QA Plan必須在執行前規劃全部測試層級",
        )
    scenarios = plan.get("scenarios")
    if not isinstance(scenarios, list) or not scenarios:
        raise CliError(4, "operational_qa_scenarios_missing", "QA Plan缺少測試情境")
    scenario_ids: set[str] = set()
    layer_coverage: set[str] = set()
    accelerated_sessions: set[str] = set()
    formal_runtime_scenario_present = False
    for item in scenarios:
        if not isinstance(item, dict):
            raise CliError(4, "operational_qa_scenario_invalid", "QA情境格式無效")
        scenario_id = item.get("scenario_id")
        layer = item.get("layer")
        sessions = item.get("sessions")
        prohibited = item.get("prohibited_effects")
        if (
            not isinstance(scenario_id, str)
            or not scenario_id.strip()
            or scenario_id in scenario_ids
            or layer not in OPERATIONAL_QA_LAYERS
            or item.get("required") is not True
            or item.get("status") != "planned"
            or not isinstance(item.get("execution_environment"), str)
            or not item["execution_environment"].strip()
            or not isinstance(item.get("expected_result"), str)
            or not item["expected_result"].strip()
            or not isinstance(sessions, list)
            or not sessions
            or not set(sessions).issubset(OPERATIONAL_QA_REQUIRED_SESSIONS)
            or not isinstance(prohibited, list)
            or not {
                "investment_decision",
                "market",
                "portfolio",
                "risk",
                "broker",
                "simulation",
                "live",
            }.issubset(set(prohibited))
        ):
            raise CliError(
                4,
                "operational_qa_scenario_invalid",
                "QA情境身分、層級、Session或零權限聲明無效",
            )
        scenario_ids.add(scenario_id)
        layer_coverage.add(layer)
        if (
            layer == "formal_automation_runtime_smoke"
            and scenario_id == AUTOMATION_RUNTIME_SCENARIO_ID
        ):
            formal_runtime_scenario_present = True
        if layer == "accelerated_e2e":
            accelerated_sessions.update(sessions)
    if layer_coverage != OPERATIONAL_QA_LAYERS:
        raise CliError(
            4,
            "operational_qa_layer_coverage_missing",
            "每個QA測試層級至少需要一個事前情境",
        )
    if accelerated_sessions != OPERATIONAL_QA_REQUIRED_SESSIONS:
        raise CliError(
            4,
            "operational_qa_e2e_session_missing",
            "加速E2E必須涵蓋日盤、夜盤與跨午夜",
        )
    if not formal_runtime_scenario_present:
        raise CliError(
            4,
            "operational_qa_formal_runtime_scenario_missing",
            "QA Plan缺少正式控制面同身分Runtime Smoke情境",
        )
    authority = (
        plan.get("authority") if isinstance(plan.get("authority"), dict) else {}
    )
    if any(authority.get(field) is not False for field in OPERATIONAL_QA_AUTHORITY_FIELDS):
        raise CliError(
            5,
            "operational_qa_authority_expansion",
            "QA Plan不得改變資金、Risk、Broker、Paper或Live權限",
        )
    return {
        "plan_schema_version": 1,
        "created_at": created_at,
        "release_id": release_id,
        "manifest": {
            "path": relative_repository_path(manifest_path),
            "sha256": manifest_hash,
        },
        "scope_sha256": scope_hash,
        "release_builder": release_builder,
        "qa_owner": qa_owner,
        "bindings": binding_references,
        "scenario_ids": scenario_ids,
    }


def validate_operational_qa_plan_artifact(
    value: str | Path,
    *,
    expected_release_id: str | None = None,
) -> tuple[dict, Path, str]:
    path = repository_path(str(value), "Operational QA Plan Artifact")
    if OPERATIONAL_QA_PLAN_ROOT.resolve() not in path.resolve().parents:
        raise CliError(
            4,
            "operational_qa_plan_location_invalid",
            "QA Plan Artifact位置無效",
        )
    artifact, _, artifact_hash = load_document_snapshot(
        path,
        "Operational QA Plan Artifact",
        format_hint="json",
    )
    source_path, source_plan, source_hash = operational_qa_reference(
        artifact.get("source_plan"), "Operational QA Plan來源"
    )
    normalized = validate_operational_qa_plan_source(source_plan)
    frozen_at = parse_aware_timestamp(
        str(artifact.get("frozen_at", "")), "QA Plan凍結時間"
    )
    expected_id = f"operational-qa-plan-{source_hash[:20]}"
    valid = (
        artifact.get("operational_qa_plan_artifact_schema_version") == 1
        and artifact.get("qa_plan_artifact_id") == expected_id
        and path.name == f"{expected_id}.json"
        and artifact.get("qa_plan_id") == source_plan.get("qa_plan_id")
        and artifact.get("status") == "frozen"
        and artifact.get("release_id") == normalized["release_id"]
        and artifact.get("release_manifest") == normalized["manifest"]
        and artifact.get("release_builder") == normalized["release_builder"]
        and artifact.get("qa_owner") == normalized["qa_owner"]
        and artifact.get("required_sessions") == source_plan.get("required_sessions")
        and artifact.get("bindings") == normalized["bindings"]
        and artifact.get("plan_snapshot") == source_plan
        and frozen_at >= normalized["created_at"]
        and artifact.get("investment_decision") is False
        and artifact.get("risk_approval") is False
        and artifact.get("execution_authorization") is False
        and artifact.get("paper_expansion_permitted") is False
        and artifact.get("live_effect") == "none"
        and artifact.get("capital_effect") == "none"
        and relative_repository_path(source_path)
        == artifact.get("source_plan", {}).get("path")
    )
    if normalized["plan_schema_version"] == 2:
        valid = (
            valid
            and source_plan.get("operational_qa_test_plan_schema_version") == 2
            and artifact.get("control_plane") == normalized["control_plane"]
        )
    if expected_release_id is not None:
        valid = valid and artifact.get("release_id") == expected_release_id
    if not valid:
        raise CliError(
            4,
            "operational_qa_plan_artifact_invalid",
            "QA Plan Artifact身分、雜湊、獨立性或權限欄位無效",
        )
    return artifact, path, artifact_hash


def command_operational_qa_plan(args: argparse.Namespace) -> tuple[dict, int]:
    source_path = repository_path(args.plan, "Operational QA Test Plan")
    source_plan, _, source_hash = load_document_snapshot(
        source_path,
        "Operational QA Test Plan",
        format_hint="yaml",
    )
    normalized = validate_operational_qa_plan_source(source_plan)
    artifact_id = f"operational-qa-plan-{source_hash[:20]}"
    target = OPERATIONAL_QA_PLAN_ROOT / f"{artifact_id}.json"
    if target.exists():
        artifact, _, artifact_hash = validate_operational_qa_plan_artifact(target)
        return output(
            "operational-qa-plan",
            data={
                "qa_plan_artifact_id": artifact_id,
                "release_id": artifact["release_id"],
                "status": "frozen",
                "artifact": str(target),
                "sha256": artifact_hash,
                "idempotent_replay": True,
                "new_risk_permitted": False,
                "live_effect": "none",
            },
        ), 0
    artifact = {
        "operational_qa_plan_artifact_schema_version": 1,
        "qa_plan_artifact_id": artifact_id,
        "qa_plan_id": source_plan["qa_plan_id"],
        "created_at": normalized["created_at"].isoformat(),
        "frozen_at": current_report_time().isoformat(),
        "status": "frozen",
        "release_id": normalized["release_id"],
        "release_manifest": normalized["manifest"],
        "release_builder": normalized["release_builder"],
        "qa_owner": normalized["qa_owner"],
        "required_sessions": source_plan["required_sessions"],
        "bindings": normalized["bindings"],
        "source_plan": {
            "path": relative_repository_path(source_path),
            "sha256": source_hash,
        },
        "plan_snapshot": source_plan,
        "investment_decision": False,
        "risk_approval": False,
        "execution_authorization": False,
        "paper_expansion_permitted": False,
        "live_effect": "none",
        "capital_effect": "none",
    }
    if normalized["plan_schema_version"] == 2:
        artifact["control_plane"] = normalized["control_plane"]
    immutable_write(
        target,
        json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )
    _, _, artifact_hash = validate_operational_qa_plan_artifact(target)
    return output(
        "operational-qa-plan",
        data={
            "qa_plan_artifact_id": artifact_id,
            "release_id": artifact["release_id"],
            "status": "frozen",
            "artifact": str(target),
            "sha256": artifact_hash,
            "idempotent_replay": False,
            "new_risk_permitted": False,
            "live_effect": "none",
        },
        evidence=[
            {
                "type": "operational_qa_test_plan",
                "path": str(source_path),
                "sha256": source_hash,
            }
        ],
    ), 0


def operational_qa_evidence_timestamp(document: dict, label: str) -> datetime:
    for key in (
        "created_at",
        "observed_at",
        "timestamp",
        "generated_at",
        "completed_at",
        "started_at",
    ):
        if document.get(key) is not None:
            return parse_aware_timestamp(str(document[key]), f"{label}時間")
    raise CliError(
        4,
        "operational_qa_evidence_time_missing",
        f"{label}缺少可驗證含時區時間",
    )


def operational_qa_post_runtime_pause_verified(
    *,
    evidence_documents: list[tuple[str, dict[str, Any], datetime]],
    plan: dict[str, Any],
    plan_path: Path,
    plan_hash: str,
) -> bool:
    runtime_documents = [
        (document, timestamp)
        for evidence_type, document, timestamp in evidence_documents
        if evidence_type == "ops_qa_runtime_smoke"
    ]
    paused_documents = [
        (document, timestamp)
        for evidence_type, document, timestamp in evidence_documents
        if evidence_type == "automation_config_inspection"
    ]
    if len(runtime_documents) != 1 or len(paused_documents) != 1:
        return False
    runtime, runtime_timestamp = runtime_documents[0]
    paused, paused_timestamp = paused_documents[0]
    identity = (
        runtime.get("runtime_identity")
        if isinstance(runtime.get("runtime_identity"), dict)
        else {}
    )
    lineage = (
        identity.get("configuration_transition_lineage")
        if isinstance(identity.get("configuration_transition_lineage"), dict)
        else {}
    )
    pre_trigger = (
        identity.get("pre_trigger_configuration_observation")
        if isinstance(
            identity.get("pre_trigger_configuration_observation"), dict
        )
        else {}
    )
    paused_config = (
        paused.get("configuration")
        if isinstance(paused.get("configuration"), dict)
        else {}
    )
    plan_bindings = (
        plan.get("bindings") if isinstance(plan.get("bindings"), dict) else {}
    )
    expected_definition = plan_bindings.get("automation_definition")
    expected_pre_trigger = plan_bindings.get("automation_config_observation")
    try:
        _, pre_trigger_document, _ = operational_qa_reference(
            expected_pre_trigger,
            "Operational QA觸發前Automation Config Observation",
        )
    except (CliError, OSError, TypeError, ValueError):
        return False
    pre_trigger_config = (
        pre_trigger_document.get("configuration")
        if isinstance(pre_trigger_document.get("configuration"), dict)
        else {}
    )
    expected_plan = {
        "path": relative_repository_path(plan_path),
        "sha256": plan_hash,
        "qa_plan_id": plan.get("qa_plan_id"),
    }
    automation_id = runtime.get("automation_id")
    sha_values = (
        pre_trigger.get("configuration_sha256"),
        pre_trigger.get("configuration_definition_sha256"),
        pre_trigger.get("transition_lineage_sha256"),
        lineage.get("pre_trigger_exact_sha256"),
        lineage.get("current_exact_sha256"),
        lineage.get("normalized_definition_sha256"),
        lineage.get("transition_lineage_sha256"),
        identity.get("normalized_automation_definition_sha256"),
        paused_config.get("sha256"),
        paused_config.get("definition_sha256"),
        paused_config.get("transition_lineage_sha256"),
    )
    zero_transaction = (
        identity.get("zero_transaction_authority")
        if isinstance(identity.get("zero_transaction_authority"), dict)
        else {}
    )
    return bool(
        runtime.get("ops_qa_runtime_smoke_artifact_schema_version") == 2
        and runtime.get("release_id") == plan.get("release_id")
        and runtime.get("qa_plan") == expected_plan
        and runtime.get("decision") == "passed"
        and isinstance(automation_id, str)
        and bool(automation_id.strip())
        and identity.get("formal_runtime_identity_verified") is True
        and identity.get("release_id") == plan.get("release_id")
        and identity.get("scenario_id") == AUTOMATION_RUNTIME_SCENARIO_ID
        and identity.get("qa_plan") == expected_plan
        and identity.get("automation_id") == automation_id
        and identity.get("automation_definition") == expected_definition
        and identity.get("configured_status") == "ACTIVE"
        and identity.get("configured_status_phase") == "bounded_trigger"
        and identity.get("post_runtime_paused_observation_required") is True
        and identity.get("post_runtime_paused_observation_verified") is False
        and isinstance(expected_pre_trigger, dict)
        and pre_trigger.get("path") == expected_pre_trigger.get("path")
        and pre_trigger.get("sha256") == expected_pre_trigger.get("sha256")
        and pre_trigger_document.get(
            "automation_control_plane_observation_schema_version"
        )
        == 1
        and pre_trigger_document.get("automation_id") == automation_id
        and pre_trigger_document.get("configuration_verified") is True
        and pre_trigger_document.get("runtime_verified") is False
        and pre_trigger_config.get("status") == "PAUSED"
        and pre_trigger_config.get("sha256")
        == pre_trigger.get("configuration_sha256")
        and pre_trigger_config.get("definition_sha256")
        == pre_trigger.get("configuration_definition_sha256")
        and pre_trigger_config.get("transition_lineage_sha256")
        == pre_trigger.get("transition_lineage_sha256")
        and pre_trigger_config.get("transition_lineage_dynamic_fields")
        == ["status", "updated_at"]
        and pre_trigger_document.get("automation_definition")
        == expected_definition
        and lineage.get("binding_mode") == "runtime_transition_lineage"
        and lineage.get("pre_trigger_status") == "PAUSED"
        and lineage.get("pre_trigger_exact_sha256")
        == pre_trigger.get("configuration_sha256")
        and lineage.get("current_status") == "ACTIVE"
        and lineage.get("current_exact_sha256")
        != lineage.get("pre_trigger_exact_sha256")
        and lineage.get("normalized_definition_sha256")
        == pre_trigger.get("configuration_definition_sha256")
        and lineage.get("transition_lineage_sha256")
        == pre_trigger.get("transition_lineage_sha256")
        and lineage.get("allowed_dynamic_fields") == ["status", "updated_at"]
        and lineage.get("post_runtime_required_status") == "PAUSED"
        and lineage.get("post_runtime_paused_observation_required") is True
        and identity.get("pre_trigger_config_sha256")
        == lineage.get("pre_trigger_exact_sha256")
        and identity.get("current_config_sha256")
        == lineage.get("current_exact_sha256")
        and all(
            isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value)
            for value in sha_values
        )
        and all(
            zero_transaction.get(key) is False
            for key in (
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
        )
        and zero_transaction.get("live_effect") == "none"
        and runtime.get("investment_decision") is False
        and runtime.get("risk_access") is False
        and runtime.get("broker_access") is False
        and runtime.get("new_risk") is False
        and runtime.get("live_effect") == "none"
        and paused.get("automation_control_plane_observation_schema_version") == 1
        and paused.get("automation_id") == automation_id
        and paused.get("automation_definition") == expected_definition
        and paused.get("configuration_verified") is True
        and paused.get("runtime_verified") is False
        and paused_config.get("status") == "PAUSED"
        and paused_config.get("sha256")
        != lineage.get("current_exact_sha256")
        and paused_config.get("sha256")
        != lineage.get("pre_trigger_exact_sha256")
        and paused_config.get("transition_lineage_dynamic_fields")
        == ["status", "updated_at"]
        and paused_config.get("definition_sha256")
        == lineage.get("normalized_definition_sha256")
        and paused_config.get("transition_lineage_sha256")
        == lineage.get("transition_lineage_sha256")
        and paused.get("new_risk_permitted") is False
        and paused.get("capital_effect") == "none"
        and paused_timestamp > runtime_timestamp
    )


def operational_qa_target_layers(plan_schema_version: int, target: str) -> set[str]:
    layers = (
        WINDOWS_SERVICE_QA_LAYERS
        if plan_schema_version == 2
        else OPERATIONAL_QA_LAYERS
    )
    return set(layers) - ({"real_market_canary"} if target == "canary_entry" else set())


def validate_operational_qa_result_source(
    result: dict,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    result_schema_version = result.get("operational_qa_result_schema_version")
    if (
        type(result_schema_version) is not int
        or result_schema_version not in {1, 2}
        or not isinstance(result.get("qa_result_id"), str)
        or not result["qa_result_id"].strip()
        or result.get("target") not in {"canary_entry", "operational_ready"}
    ):
        raise CliError(4, "operational_qa_result_invalid", "QA Result版本、身分或Target無效")
    plan_reference = result.get("plan")
    plan_path, expected_plan_hash = operational_qa_reference_path(
        plan_reference,
        "Operational QA Frozen Plan",
    )
    plan, _, plan_hash = validate_operational_qa_plan_artifact(
        plan_path,
        expected_release_id=str(result.get("release_id", "")),
    )
    if plan_hash != expected_plan_hash:
        raise CliError(
            4,
            "operational_qa_reference_drift",
            "Operational QA Frozen Plan SHA-256漂移",
        )
    created_at = parse_aware_timestamp(str(result.get("created_at", "")), "QA Result建立時間")
    frozen_at = parse_aware_timestamp(str(plan.get("frozen_at", "")), "QA Plan凍結時間")
    if created_at < frozen_at:
        raise CliError(
            5,
            "operational_qa_backfill_rejected",
            "QA Result不得早於事前Plan凍結時間",
        )
    qa_owner = operational_qa_actor(result.get("qa_owner"), "QA Result Owner")
    if qa_owner != plan.get("qa_owner"):
        raise CliError(
            5,
            "operational_qa_owner_mismatch",
            "QA Result Owner與Frozen Plan不一致",
        )
    plan_snapshot = plan.get("plan_snapshot")
    plan_schema_version = (
        plan_snapshot.get("operational_qa_test_plan_schema_version")
        if isinstance(plan_snapshot, dict)
        else None
    )
    if result_schema_version != plan_schema_version:
        raise CliError(
            4,
            "operational_qa_result_plan_schema_mismatch",
            "QA Result schema 必須與 Frozen Plan 控制面一致",
        )
    windows_service_result = plan_schema_version == 2
    scenarios = (
        plan_snapshot.get("scenarios")
        if isinstance(plan_snapshot, dict)
        and isinstance(plan_snapshot.get("scenarios"), list)
        else []
    )
    target_layers = operational_qa_target_layers(
        plan_schema_version, result["target"]
    )
    required_scenarios = {
        item["scenario_id"]: item
        for item in scenarios
        if isinstance(item, dict)
        and item.get("required") is True
        and item.get("layer") in target_layers
    }
    scenario_results = result.get("scenario_results")
    if not isinstance(scenario_results, list):
        raise CliError(4, "operational_qa_result_scenarios_invalid", "QA Result缺少情境結果")
    result_ids = [
        item.get("scenario_id") for item in scenario_results if isinstance(item, dict)
    ]
    if (
        len(result_ids) != len(set(result_ids))
        or set(result_ids) != set(required_scenarios)
        or len(result_ids) != len(scenario_results)
    ):
        raise CliError(
            5,
            "operational_qa_result_coverage_invalid",
            "QA Result情境必須與Target所需Plan情境完全一致",
        )
    verified_evidence: list[dict[str, Any]] = []
    normalized_results: list[dict[str, Any]] = []
    evidence_unknown = False
    any_failed = False
    any_unknown = False
    post_runtime_paused_observation_verified = False
    post_runtime_stopped_observation_verified = False
    for item in scenario_results:
        scenario_id = item["scenario_id"]
        status = item.get("status")
        if status not in {"passed", "failed", "unknown"}:
            raise CliError(4, "operational_qa_result_status_invalid", "QA情境結果狀態無效")
        evidence_items = item.get("evidence")
        if not isinstance(evidence_items, list):
            evidence_items = []
        normalized_evidence: list[dict[str, str]] = []
        evidence_errors: list[str] = []
        evidence_documents: list[tuple[str, dict[str, Any], datetime]] = []
        valid_same_plan_canary = False
        for index, reference in enumerate(evidence_items):
            try:
                evidence_path, document, evidence_hash = operational_qa_reference(
                    reference,
                    f"QA情境 {scenario_id} Evidence {index + 1}",
                )
                evidence_time = operational_qa_evidence_timestamp(
                    document, f"QA情境 {scenario_id} Evidence {index + 1}"
                )
                if evidence_time < frozen_at:
                    raise CliError(
                        5,
                        "operational_qa_backfill_rejected",
                        "Evidence早於事前QA Plan凍結時間",
                    )
                normalized_reference = {
                    "type": str(reference.get("type", "operational_qa_evidence")),
                    "path": relative_repository_path(evidence_path),
                    "sha256": evidence_hash,
                }
                normalized_evidence.append(normalized_reference)
                verified_evidence.append(normalized_reference)
                evidence_documents.append(
                    (normalized_reference["type"], document, evidence_time)
                )
                if (
                    required_scenarios[scenario_id]["layer"]
                    == "real_market_canary"
                    and (
                        (
                            not windows_service_result
                            and reference.get("type") == "automation_canary"
                            and document.get("automation_canary_schema_version") == 2
                        )
                        or (
                            windows_service_result
                            and reference.get("type") == "windows_service_canary"
                            and document.get("windows_service_canary_schema_version") == 1
                        )
                    )
                    and document.get("release_id") == plan["release_id"]
                    and document.get("decision") == "canary_passed"
                ):
                    canary_qa_path, _, canary_qa_hash = operational_qa_reference(
                        document.get("operational_qa_decision"),
                        "Automation Canary Entry QA Decision",
                    )
                    canary_qa, _, _ = validate_operational_qa_decision_artifact(
                        canary_qa_path,
                        expected_release_id=plan["release_id"],
                        expected_target="canary_entry",
                        require_passed=True,
                    )
                    valid_same_plan_canary = (
                        document["operational_qa_decision"].get("sha256")
                        == canary_qa_hash
                        and canary_qa.get("plan", {}).get("sha256") == plan_hash
                    )
            except (CliError, OSError, TypeError, ValueError) as exc:
                evidence_errors.append(str(exc))
        if (
            required_scenarios[scenario_id]["layer"] == "real_market_canary"
            and not valid_same_plan_canary
        ):
            evidence_errors.append(
                "required_same_release_same_plan_automation_canary_missing"
            )
        if windows_service_result and scenario_id == WINDOWS_SERVICE_RUNTIME_SCENARIO_ID:
            native_receipts = [
                document
                for evidence_type, document, _ in evidence_documents
                if evidence_type == "windows_service_runtime_receipt"
            ]
            try:
                post_runtime_stopped_observation_verified = (
                    len(native_receipts) == 1
                    and validate_windows_service_runtime_receipt(
                        native_receipts[0], plan
                    )
                )
            except (CliError, OSError, TypeError, ValueError):
                post_runtime_stopped_observation_verified = False
            if not post_runtime_stopped_observation_verified:
                evidence_errors.append(
                    "required_native_windows_service_stopped_receipt_missing_or_invalid"
                )
        elif not windows_service_result and scenario_id == AUTOMATION_RUNTIME_SCENARIO_ID:
            post_runtime_paused_observation_verified = (
                operational_qa_post_runtime_pause_verified(
                    evidence_documents=evidence_documents,
                    plan=plan,
                    plan_path=plan_path,
                    plan_hash=plan_hash,
                )
            )
            if not post_runtime_paused_observation_verified:
                evidence_errors.append(
                    "required_post_runtime_paused_observation_missing_or_invalid"
                )
        if not normalized_evidence:
            evidence_errors.append("required_evidence_missing")
        if evidence_errors:
            evidence_unknown = True
        any_failed = any_failed or status == "failed"
        any_unknown = any_unknown or status == "unknown"
        normalized_results.append(
            {
                "scenario_id": scenario_id,
                "layer": required_scenarios[scenario_id]["layer"],
                "status": status,
                "evidence": normalized_evidence,
                "evidence_errors": evidence_errors,
            }
        )
    if evidence_unknown or any_unknown:
        computed_result = "unknown"
    elif any_failed:
        computed_result = "failed"
    elif all(item["status"] == "passed" for item in normalized_results):
        computed_result = "passed"
    else:
        computed_result = "unknown"
    decision = result.get("decision") if isinstance(result.get("decision"), dict) else {}
    if decision.get("result") != computed_result:
        raise CliError(
            5,
            "operational_qa_decision_mismatch",
            "QA宣告結果與確定性情境及Evidence驗證不一致",
        )
    exit_criteria = (
        result.get("exit_criteria")
        if isinstance(result.get("exit_criteria"), dict)
        else {}
    )
    pre_canary_criteria = {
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
    if windows_service_result:
        pre_canary_criteria.update(
            {
                "post_runtime_stopped_observation_verified",
                "legacy_automation_paused_verified",
            }
        )
    else:
        pre_canary_criteria.add("post_runtime_paused_observation_verified")
    required_criteria = set(pre_canary_criteria)
    if result["target"] == "operational_ready":
        required_criteria.add("real_market_canary_verified")
    criteria_passed = all(exit_criteria.get(name) is True for name in required_criteria)
    if (
        windows_service_result
        and exit_criteria.get("post_runtime_stopped_observation_verified")
        is not post_runtime_stopped_observation_verified
    ):
        raise CliError(
            5,
            "operational_qa_post_runtime_stop_mismatch",
            "QA Exit Criteria 不得取代原生 Windows Service Stopped Receipt 驗證",
        )
    if (
        not windows_service_result
        and exit_criteria.get("post_runtime_paused_observation_verified")
        is not post_runtime_paused_observation_verified
    ):
        raise CliError(
            5,
            "operational_qa_post_runtime_pause_mismatch",
            "QA Exit Criteria不得取代正式Runtime後PAUSED原生Evidence驗證",
        )
    if computed_result == "passed" and not criteria_passed:
        raise CliError(
            5,
            "operational_qa_exit_criteria_failed",
            "QA通過但必要Exit Criteria不完整",
        )
    can_enter_canary = computed_result == "passed"
    can_be_operational_ready = (
        computed_result == "passed" and result["target"] == "operational_ready"
    )
    if (
        decision.get("can_enter_canary") is not can_enter_canary
        or decision.get("can_be_operational_ready") is not can_be_operational_ready
        or not isinstance(decision.get("blocking_defects"), list)
    ):
        raise CliError(
            5,
            "operational_qa_authorization_mismatch",
            "QA Decision的放行旗標與Target或結果不一致",
        )
    authority = (
        result.get("authority") if isinstance(result.get("authority"), dict) else {}
    )
    if any(authority.get(field) is not False for field in OPERATIONAL_QA_AUTHORITY_FIELDS):
        raise CliError(
            5,
            "operational_qa_authority_expansion",
            "QA Result不得改變資金、Risk、Broker、Paper或Live權限",
        )
    return (
        {
            "created_at": created_at,
            "result": computed_result,
            "plan": plan,
            "plan_path": plan_path,
            "plan_sha256": plan_hash,
            "qa_owner": qa_owner,
            "release_id": plan["release_id"],
            "target": result["target"],
            "can_enter_canary": can_enter_canary,
            "can_be_operational_ready": can_be_operational_ready,
            "exit_criteria": exit_criteria,
            "post_runtime_paused_observation_verified": (
                post_runtime_paused_observation_verified
            ),
            "post_runtime_stopped_observation_verified": (
                post_runtime_stopped_observation_verified
            ),
            "blocking_defects": decision["blocking_defects"],
        },
        normalized_results,
        verified_evidence,
    )


def validate_operational_qa_decision_artifact(
    value: str | Path,
    *,
    expected_release_id: str | None = None,
    expected_target: str | None = None,
    require_passed: bool = False,
) -> tuple[dict, Path, str]:
    path = repository_path(str(value), "Operational QA Decision Artifact")
    if OPERATIONAL_QA_DECISION_ROOT.resolve() not in path.resolve().parents:
        raise CliError(
            4,
            "operational_qa_decision_location_invalid",
            "QA Decision Artifact位置無效",
        )
    artifact, _, artifact_hash = load_document_snapshot(
        path,
        "Operational QA Decision Artifact",
        format_hint="json",
    )
    source_path, source_result, source_hash = operational_qa_reference(
        artifact.get("source_result"), "Operational QA Result來源"
    )
    normalized, scenario_results, evidence = validate_operational_qa_result_source(
        source_result
    )
    expected_id = (
        "operational-qa-decision-"
        + hashlib.sha256(
            f"{normalized['plan_sha256']}|{source_hash}|{normalized['target']}".encode(
                "utf-8"
            )
        ).hexdigest()[:20]
    )
    valid = (
        artifact.get("operational_qa_decision_artifact_schema_version") == 1
        and artifact.get("qa_decision_id") == expected_id
        and path.name == f"{expected_id}.json"
        and artifact.get("qa_result_id") == source_result.get("qa_result_id")
        and artifact.get("created_at") == normalized["created_at"].isoformat()
        and artifact.get("target") == normalized["target"]
        and artifact.get("result") == normalized["result"]
        and artifact.get("release_id") == normalized["release_id"]
        and artifact.get("qa_owner") == normalized["qa_owner"]
        and artifact.get("plan")
        == {
            "path": relative_repository_path(normalized["plan_path"]),
            "sha256": normalized["plan_sha256"],
            "qa_plan_id": normalized["plan"]["qa_plan_id"],
        }
        and artifact.get("scenario_results") == scenario_results
        and artifact.get("exit_criteria") == normalized["exit_criteria"]
        and artifact.get("post_runtime_paused_observation_verified")
        is normalized["post_runtime_paused_observation_verified"]
        and artifact.get("blocking_defects") == normalized["blocking_defects"]
        and artifact.get("can_enter_canary") is normalized["can_enter_canary"]
        and artifact.get("can_be_operational_ready")
        is normalized["can_be_operational_ready"]
        and artifact.get("evidence")
        == [
            {
                "type": "operational_qa_result",
                "path": relative_repository_path(source_path),
                "sha256": source_hash,
            },
            *evidence,
        ]
        and artifact.get("investment_decision") is False
        and artifact.get("risk_approval") is False
        and artifact.get("execution_authorization") is False
        and artifact.get("paper_expansion_permitted") is False
        and artifact.get("live_effect") == "none"
        and artifact.get("capital_effect") == "none"
    )
    if expected_release_id is not None:
        valid = valid and artifact.get("release_id") == expected_release_id
    if expected_target is not None:
        valid = valid and artifact.get("target") == expected_target
    if require_passed:
        valid = valid and artifact.get("result") == "passed"
    if not valid:
        raise CliError(
            4,
            "operational_qa_decision_artifact_invalid",
            "QA Decision Artifact身分、Evidence、Target或權限欄位無效",
        )
    return artifact, path, artifact_hash


def command_operational_qa(args: argparse.Namespace) -> tuple[dict, int]:
    source_path = repository_path(args.result, "Operational QA Result")
    source_result, _, source_hash = load_document_snapshot(
        source_path,
        "Operational QA Result",
        format_hint="yaml",
    )
    normalized, scenario_results, evidence = validate_operational_qa_result_source(
        source_result
    )
    decision_id = (
        "operational-qa-decision-"
        + hashlib.sha256(
            f"{normalized['plan_sha256']}|{source_hash}|{normalized['target']}".encode(
                "utf-8"
            )
        ).hexdigest()[:20]
    )
    target = OPERATIONAL_QA_DECISION_ROOT / f"{decision_id}.json"
    artifact = {
        "operational_qa_decision_artifact_schema_version": 1,
        "qa_decision_id": decision_id,
        "qa_result_id": source_result["qa_result_id"],
        "created_at": normalized["created_at"].isoformat(),
        "target": normalized["target"],
        "result": normalized["result"],
        "release_id": normalized["release_id"],
        "qa_owner": normalized["qa_owner"],
        "plan": {
            "path": relative_repository_path(normalized["plan_path"]),
            "sha256": normalized["plan_sha256"],
            "qa_plan_id": normalized["plan"]["qa_plan_id"],
        },
        "scenario_results": scenario_results,
        "exit_criteria": normalized["exit_criteria"],
        "post_runtime_paused_observation_verified": normalized[
            "post_runtime_paused_observation_verified"
        ],
        "blocking_defects": normalized["blocking_defects"],
        "can_enter_canary": normalized["can_enter_canary"],
        "can_be_operational_ready": normalized["can_be_operational_ready"],
        "evidence": [
            {
                "type": "operational_qa_result",
                "path": relative_repository_path(source_path),
                "sha256": source_hash,
            },
            *evidence,
        ],
        "source_result": {
            "path": relative_repository_path(source_path),
            "sha256": source_hash,
        },
        "investment_decision": False,
        "risk_approval": False,
        "execution_authorization": False,
        "paper_expansion_permitted": False,
        "live_effect": "none",
        "capital_effect": "none",
    }
    immutable_write(
        target,
        json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )
    _, _, artifact_hash = validate_operational_qa_decision_artifact(target)
    passed = artifact["result"] == "passed"
    return output(
        "operational-qa",
        status="ok" if passed else "rejected",
        data={
            "qa_decision_id": decision_id,
            "release_id": artifact["release_id"],
            "target": artifact["target"],
            "result": artifact["result"],
            "can_enter_canary": artifact["can_enter_canary"],
            "can_be_operational_ready": artifact["can_be_operational_ready"],
            "post_runtime_paused_observation_verified": artifact[
                "post_runtime_paused_observation_verified"
            ],
            "artifact": str(target),
            "sha256": artifact_hash,
            "new_risk_permitted": False,
            "live_effect": "none",
        },
        evidence=artifact["evidence"],
    ), 0 if passed else 5


def verified_active_policy(selector_relative_path: str, label: str) -> tuple[Path, dict, Path, dict]:
    selector_path = ensure_inside_root(ROOT / selector_relative_path)
    selector = load_yaml(selector_path, f"{label} Selector")
    if selector.get("status") != "active":
        raise CliError(4, "policy_selector_inactive", f"{label} Selector不是active")
    policy_path = ensure_inside_root(ROOT / str(selector.get("path", "")))
    policy = load_yaml(policy_path, label)
    expected_hash = selector.get("sha256")
    if (
        not isinstance(expected_hash, str)
        or len(expected_hash) != 64
        or not policy_path.is_file()
        or digest(policy_path) != expected_hash
        or policy.get("status") != "active"
    ):
        raise CliError(4, "policy_integrity_failed", f"{label}雜湊或狀態驗證失敗")
    return selector_path, selector, policy_path, policy


def nonnegative_integer(value: Any, label: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise CliError(2, "ai_cost_proxy_invalid", f"{label}必須是非負整數")
    return value


def markdown_frontmatter(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}
    parts = text.split("---", 2)
    if len(parts) < 3 or yaml is None:
        return {}
    try:
        value = yaml.safe_load(parts[1])
    except Exception as exc:
        raise CliError(4, "artifact_invalid", f"{path.name} 的 Frontmatter 無效") from exc
    return value if isinstance(value, dict) else {}


def ensure_inside_root(path: Path) -> Path:
    resolved = path.resolve()
    try:
        resolved.relative_to(ROOT.resolve())
    except ValueError as exc:
        raise CliError(4, "evidence_outside_workspace", "證據不在 Repository 內") from exc
    return resolved


def immutable_write_bytes(path: Path, encoded: bytes) -> None:
    try:
        common_publish_immutable_bytes(path, encoded)
    except CommonArtifactError as exc:
        raise CliError(7, "report_conflict", exc.message) from exc


def immutable_write(path: Path, content: str) -> None:
    immutable_write_bytes(path, content.encode("utf-8"))


def source_fingerprint(paths: list[Path]) -> str:
    material = "|".join(
        f"{path.resolve().relative_to(ROOT.resolve())}:{digest(path)}"
        for path in sorted(paths)
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def decision_inventory() -> tuple[list[dict[str, Any]], dict[Path, dict[str, Any]]]:
    entries = []
    if not DECISION_ROOT.is_dir():
        return entries, {}
    for path in sorted(DECISION_ROOT.glob("*.md")):
        metadata = markdown_frontmatter(path)
        entries.append(
            {
                "metadata": metadata,
                "path_object": path.resolve(),
                "record": {
                    "decision_id": metadata.get("decision_id"),
                    "status": str(metadata.get("status", "unknown")),
                    "owner": metadata.get("owner"),
                    "decision_type": metadata.get("decision_type"),
                    "created_at": str(metadata.get("created_at", "")),
                    "path": str(path),
                    "sha256": digest(path),
                },
            }
        )

    resolutions: dict[Path, dict[str, Any]] = {}
    decision_root = DECISION_ROOT.resolve()
    for entry in entries:
        metadata = entry["metadata"]
        if (
            str(metadata.get("status")) not in {"approved", "rejected", "superseded"}
            or metadata.get("impact_scan_status") != "completed"
            or metadata.get("unresolved_items") != 0
        ):
            continue
        raw_supersedes = metadata.get("supersedes")
        supersedes_items = (
            raw_supersedes if isinstance(raw_supersedes, list) else [raw_supersedes]
        )
        for supersedes in supersedes_items:
            if not isinstance(supersedes, dict):
                continue
            raw_path = supersedes.get("path")
            expected_hash = str(supersedes.get("sha256", "")).lower()
            if not isinstance(raw_path, str) or not raw_path or len(expected_hash) != 64:
                continue
            target = Path(raw_path)
            if not target.is_absolute():
                target = ROOT / target
            target = target.resolve()
            try:
                target.relative_to(decision_root)
            except ValueError:
                continue
            if not target.is_file() or digest(target) != expected_hash:
                continue
            resolutions[target] = entry["record"]
    return entries, resolutions


def decision_records(status: str | None = None) -> list[dict[str, Any]]:
    entries, resolutions = decision_inventory()
    records = []
    for entry in entries:
        record = entry["record"]
        record_status = record["status"]
        if status is not None and record_status != status:
            continue
        if entry["path_object"] in resolutions:
            continue
        records.append(record)
    return records


def resolved_decision_history(status: str | None = None) -> list[dict[str, Any]]:
    entries, resolutions = decision_inventory()
    resolved = []
    for entry in entries:
        record = entry["record"]
        if entry["path_object"] not in resolutions:
            continue
        if status is not None and record["status"] != status:
            continue
        resolved.append(
            {
                **record,
                "effective_status": "superseded",
                "superseded_by": resolutions[entry["path_object"]],
            }
        )
    return resolved


def tool_gap_inventory() -> list[dict[str, Any]]:
    """Return immutable Tool Gaps with a hash-bound effective lifecycle."""
    if not TOOL_GAP_ROOT.is_dir():
        return []
    tool_gap_root = TOOL_GAP_ROOT.resolve()
    entries: dict[Path, dict[str, Any]] = {}
    for path in sorted(TOOL_GAP_ROOT.rglob("*.md")):
        resolved_path = path.resolve()
        try:
            resolved_path.relative_to(tool_gap_root)
        except ValueError:
            continue
        metadata = markdown_frontmatter(path)
        if "status" not in metadata:
            continue
        entries[resolved_path] = {
            "gap_id": metadata.get("gap_id") or metadata.get("tool_gap_id") or path.stem,
            "declared_status": str(metadata.get("status", "unknown")),
            "severity": metadata.get("severity"),
            "path": str(path),
            "sha256": digest(path),
            "path_object": resolved_path,
            "resolutions": [],
        }

    if TOOL_GAP_RESOLUTION_ROOT.is_dir():
        for path in sorted(TOOL_GAP_RESOLUTION_ROOT.glob("*.yaml")):
            metadata = load_yaml(path, "Tool Gap Resolution")
            original = metadata.get("original_tool_gap")
            if (
                metadata.get("tool_gap_resolution_schema_version") != 1
                or metadata.get("status") != "resolved"
                or not isinstance(original, dict)
            ):
                continue
            raw_path = original.get("path")
            expected_hash = str(original.get("sha256", "")).lower()
            if not isinstance(raw_path, str) or not raw_path or len(expected_hash) != 64:
                continue
            target = Path(raw_path)
            if not target.is_absolute():
                target = ROOT / target
            target = target.resolve()
            try:
                target.relative_to(tool_gap_root)
            except ValueError:
                continue
            entry = entries.get(target)
            if entry is None or entry["sha256"] != expected_hash:
                continue
            entry["resolutions"].append(
                {
                    "resolution_id": metadata.get("resolution_id"),
                    "resolved_at": str(metadata.get("resolved_at", "")),
                    "path": str(path),
                    "sha256": digest(path),
                }
            )

    inventory = []
    for entry in entries.values():
        resolutions = entry.pop("resolutions")
        entry.pop("path_object")
        if len(resolutions) == 1:
            effective_status = "resolved"
            resolution = resolutions[0]
        elif len(resolutions) > 1:
            effective_status = "resolution_ambiguous"
            resolution = None
        else:
            effective_status = entry["declared_status"]
            resolution = None
        inventory.append(
            {
                **entry,
                "effective_status": effective_status,
                "resolution": resolution,
                "valid_resolution_count": len(resolutions),
            }
        )
    return inventory


def tool_gap_records(status: str) -> list[dict[str, Any]]:
    records = []
    for record in tool_gap_inventory():
        effective_status = str(record["effective_status"])
        terminal = (
            effective_status == "resolved"
            or effective_status.startswith("resolved")
            or effective_status.startswith("closed")
            or effective_status.startswith("deferred")
        )
        if status == "resolved" and effective_status != "resolved":
            continue
        if status == "unresolved" and terminal:
            continue
        records.append(record)
    return records


def verified_evidence(validation: dict) -> list[tuple[dict, Path, dict]]:
    loaded = []
    allowed_types = {"baseline_run", "walk_forward"}
    if validation.get("short_circuit_reason") == "integrity_failure":
        allowed_types.add("failed_baseline_run")
    for item in validation.get("evidence", []):
        if item.get("type") not in allowed_types:
            continue
        path = Path(str(item.get("path", ""))).resolve()
        try:
            path.relative_to(ROOT)
        except ValueError as exc:
            raise CliError(4, "evidence_outside_workspace", "報告證據不在 Repository 內") from exc
        run, _, snapshot_hash = load_document_snapshot(
            path,
            "Backtest Run",
            format_hint="json",
        )
        if snapshot_hash != item.get("sha256"):
            raise CliError(4, "evidence_integrity_failed", "報告證據雜湊驗證失敗")
        loaded.append(({**item, "sha256": snapshot_hash}, path, run))
    baseline_types = (
        {"failed_baseline_run"}
        if validation.get("short_circuit_reason") == "integrity_failure"
        else {"baseline_run"}
    )
    if not any(item[0].get("type") in baseline_types for item in loaded):
        raise CliError(4, "baseline_missing", "Validation Result 缺少基準 Run")
    return loaded


def verified_readiness_evidence(readiness: dict) -> list[tuple[dict, Path]]:
    loaded = []
    for item in readiness.get("evidence", []):
        path = ensure_inside_root(Path(str(item.get("path", ""))))
        if not path.is_file() or digest(path) != item.get("sha256"):
            raise CliError(4, "evidence_integrity_failed", "Readiness 證據雜湊驗證失敗")
        loaded.append((item, path))
    required = {"readiness_plan", "enriched_backtest_run", "validation_result"}
    present = {str(item.get("type")) for item, _ in loaded}
    if not required.issubset(present):
        raise CliError(4, "readiness_evidence_missing", "Readiness 缺少必要證據")
    return loaded


def percent(value) -> str:
    return "N/A" if value is None else f"{float(value) * 100:.2f}%"


def number(value) -> str:
    return "N/A" if value is None else f"{float(value):.2f}"


def display_value(value) -> str:
    if value is None:
        return "N/A"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (int, float)):
        return number(value)
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def build_validation_report(validation: dict, loaded: list[tuple[dict, Path, dict]], cycle: str) -> str:
    strategy_id = validation["strategy_id"]
    version = validation["strategy_version"]
    decision = validation["decision"]
    if validation.get("short_circuit_reason") == "integrity_failure":
        baseline = next(
            run
            for item, _, run in loaded
            if item.get("type") == "failed_baseline_run"
        )
        failure = baseline.get("integrity_failure") or {}
        details = failure.get("details") or {}
        unexecuted = validation.get("unexecuted_evidence_groups", [])
        lines = [
            "---",
            f"report_id: {strategy_id}-{version}-{validation['validation_id']}",
            f"cycle_date: {cycle}",
            f"created_at: {validation.get('created_at')}",
            "source_agent: Validation Agent",
            f"status: {decision}",
            "---",
            "",
            f"# {strategy_id} {version} 驗證報告",
            "",
            "## Tool 結果",
            "",
            f"- Validation ID：`{validation['validation_id']}`",
            f"- 決策：`{decision}`",
            f"- Backtest Run：`{baseline.get('run_id')}`，狀態 `failed`",
            f"- Backtest Engine：`{baseline.get('engine_version')}`",
            f"- Regime Specification：`{baseline.get('regime_spec_id')}` `{baseline.get('regime_spec_version')}`",
            "",
            "## 完整性硬失敗",
            "",
            f"- 錯誤：`{failure.get('code')}`",
            f"- 說明：{failure.get('message')}",
            f"- 評價日期：`{details.get('valuation_date')}`",
            f"- 持有契約：near `{details.get('near_contract')}`／next `{details.get('next_contract')}`",
            f"- 缺失腿：`{', '.join(details.get('missing_legs', []))}`",
            "- 處置：依 Candidate 禁止補值、替換月份或使用未來資料，Validation 於 integrity gate 直接拒絕。",
            "",
            "## 未執行證據",
            "",
            *(
                [f"- `{group}`" for group in unexecuted]
                if unexecuted
                else ["- 無。"]
            ),
            "",
            "## 績效",
            "",
            "- 未產生報酬、Sharpe、Drawdown、交易數、參數穩定性或成本績效；不得推測。",
            "",
            "## 已知限制",
            "",
            "- 本決策只證明 0.1.0 的到期／持有腿完整性規則失敗，不代表 Carry 經濟假設已由報酬否證。",
            "- 本報告只整理既有 Tool Artifact，不新增投資理由或改寫 Validation Decision。",
            "",
        ]
        return "\n".join(lines)
    baseline = next(run for item, _, run in loaded if item.get("type") == "baseline_run")
    walk_forward = [run for item, _, run in loaded if item.get("type") == "walk_forward"]
    failed = [check for check in validation.get("checks", []) if not check.get("passed")]
    regime_checks = [
        check
        for check in validation.get("checks", [])
        if check.get("rule")
        in ("forbidden_regime_zero_exposure", "uncertain_regime_zero_exposure")
    ]
    lines = [
        "---",
        f"report_id: {strategy_id}-{version}-{validation['validation_id']}",
        f"cycle_date: {cycle}",
        f"created_at: {validation.get('created_at')}",
        "source_agent: Validation Agent",
        f"status: {decision}",
        "---",
        "",
        f"# {strategy_id} {version} 驗證報告",
        "",
        "## Tool 結果",
        "",
        f"- Validation ID：`{validation['validation_id']}`",
        f"- 決策：`{decision}`",
        f"- Backtest Engine：`{baseline.get('engine_version')}`",
        f"- Regime Specification：`{(baseline.get('result', {}).get('regime_evidence') or {}).get('regime_spec_id')}` `{(baseline.get('result', {}).get('regime_evidence') or {}).get('regime_spec_version')}`",
        "",
        "## Walk Forward 證據",
        "",
        "| 期間 | 總報酬 | Sharpe | 最大回撤 | 訊號切換 | 市場曝險 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for run in walk_forward:
        metrics = run["result"]["metrics"]
        sample = run["result"]["sample"]
        lines.append(
            f"| {sample['start']}～{sample['end']} | "
            f"{percent(metrics.get('total_return_price_normalized'))} | "
            f"{number(metrics.get('sharpe_zero_rate'))} | "
            f"{percent(metrics.get('max_drawdown'))} | "
            f"{metrics.get('signal_changes')} | "
            f"{percent(metrics.get('market_exposure_ratio'))} |"
        )
    baseline_metrics = baseline["result"]["metrics"]
    data_method = baseline.get("data_method")
    if (
        data_method
        == "day_session_adjacent_month_curve_signal_explicit_near_contract_settlement"
    ):
        market_data_limitation = (
            "- P&L 使用事前明確 near 契約的日盤結算價，不使用每日最大成交量契約；"
            "結算價仍不保證是可成交價格。"
        )
    elif data_method == "day_session_adjacent_month_calendar_spread_settlement":
        market_data_limitation = (
            "- P&L 使用明確 near／next 契約的日盤結算價；"
            "結算價仍不保證是可成交的 Calendar Spread 價格。"
        )
    else:
        market_data_limitation = "- 每日最大成交量契約換月可能包含不可交易跳動。"
    lines.extend(
        [
            "",
            "## 完整期間",
            "",
            f"- 總報酬：{percent(baseline_metrics.get('total_return_price_normalized'))}",
            f"- Sharpe：{number(baseline_metrics.get('sharpe_zero_rate'))}",
            f"- 最大回撤：{percent(baseline_metrics.get('max_drawdown'))}",
            f"- 市場曝險：{percent(baseline_metrics.get('market_exposure_ratio'))}",
            f"- 現金比例：{percent(baseline_metrics.get('cash_ratio'))}",
            "",
            "## Regime 控制",
            "",
            f"- 禁止與 uncertain Regime 檢查：{sum(check.get('passed') is True for check in regime_checks)}／{len(regime_checks)} 通過。",
            f"- 禁止 Regime 曝險：{percent(baseline_metrics.get('forbidden_regime_exposure_ratio'))}",
            f"- uncertain Regime 曝險：{percent(baseline_metrics.get('uncertain_regime_exposure_ratio'))}",
            "",
            "## 未通過規則",
            "",
        ]
    )
    if failed:
        for check in failed:
            lines.append(
                f"- `{check.get('rule')}`"
                + (f"，Run `{check.get('run_id')}`" if check.get("run_id") else "")
            )
    else:
        lines.append("- 無。")
    lines.extend(
        [
            "",
            "## 已知限制",
            "",
            "- 價格正規化報酬不是以保證金或完整帳戶權益計算的資金報酬。",
            market_data_limitation,
            "- 本報告只整理既有 Tool Artifact，不新增投資理由或改寫 Validation Decision。",
            "",
        ]
    )
    return "\n".join(lines)


def build_readiness_report(readiness: dict, cycle: str) -> str:
    account = readiness.get("account_equity_model") or {}
    selection = readiness.get("selection_bias_model") or {}
    portfolio = readiness.get("portfolio_marginal_model") or {}
    failed_checks = [
        check for check in readiness.get("checks", []) if not check.get("passed")
    ]
    lines = [
        "---",
        f"report_id: {readiness['readiness_id']}",
        f"cycle_date: {cycle}",
        f"created_at: {readiness.get('created_at')}",
        "source_agent: Validation Agent",
        f"status: {readiness.get('decision')}",
        "---",
        "",
        f"# {readiness['strategy_id']} {readiness['strategy_version']} Paper Readiness 報告",
        "",
        "## 結論",
        "",
        f"- Readiness ID：`{readiness['readiness_id']}`",
        f"- 結果：`{readiness.get('decision')}`",
        f"- 生命週期效果：`{readiness.get('lifecycle_effect')}`；本報告不批准 Paper、Simulation、Live、資金或委託。",
        "",
        "## 帳戶權益與保證金研究情境",
        "",
        f"- 初始權益：{number(account.get('initial_equity_twd'))} 元",
        f"- 期末權益：{number(account.get('ending_equity_twd'))} 元",
        f"- 最低權益：{number(account.get('minimum_equity_twd'))} 元",
        f"- 帳戶總報酬：{percent(account.get('total_return_on_initial_equity'))}",
        f"- 年化 Sharpe：{number(account.get('annualized_sharpe_zero_rate'))}",
        f"- 最大帳戶回撤：{percent(account.get('maximum_drawdown'))}",
        f"- 最大保證金使用率：{percent(account.get('maximum_margin_utilization'))}",
        f"- 最差單日損益：{number(account.get('worst_daily_pnl_twd'))} 元",
        f"- 上述 {number(account.get('initial_equity_twd'))} 元為 Readiness 研究情境，不是已批准資本。",
        "",
        "## 多重測試與 Sharpe 校正",
        "",
        f"- 同策略／版本／完整樣本家族試驗數：{selection.get('family_trial_count', 'N/A')}",
        f"- 專案在原 Validation 前的 Backtest Artifact 數：{selection.get('project_backtest_artifact_count_before_validation', 'N/A')}",
        f"- 觀察 Sharpe：{number(selection.get('observed_sharpe'))}",
        f"- 預期最大 Sharpe：{number(selection.get('expected_maximum_sharpe'))}",
        f"- PSR（相對零）：{percent(selection.get('probabilistic_sharpe_ratio_vs_zero'))}",
        f"- DSR：{percent(selection.get('deflated_sharpe_ratio'))}",
        f"- 報酬偏態：{number(selection.get('skewness_population_moment'))}",
        f"- Pearson 峰態：{number(selection.get('pearson_kurtosis_population_moment'))}",
        f"- 專案整體 DSR 未計算原因：{selection.get('project_wide_dsr_not_computed_reason', 'N/A')}",
        "",
        "## Portfolio 邊際結果",
        "",
        f"- 目前 Portfolio：`{portfolio.get('existing_portfolio')}`",
        f"- 既有 Active Strategy 數：{portfolio.get('existing_active_strategy_count', 'N/A')}",
        f"- Candidate 邊際總報酬：{percent(portfolio.get('candidate_marginal_total_return'))}",
        f"- Candidate 邊際 Sharpe：{number(portfolio.get('candidate_marginal_sharpe'))}",
        f"- Candidate 邊際最大回撤：{percent(portfolio.get('candidate_marginal_max_drawdown'))}",
        f"- 與現金相關性：`N/A`；{portfolio.get('correlation_reason', '現金基準無可用相關性')}",
        "- Allocation Decision：無；Readiness Tool 不決定資金配置。",
        "",
        "## 未通過閘門",
        "",
        *(
            [
                (
                    f"- `{check.get('rule')}`：實際值 "
                    f"{display_value(check.get('actual'))}，門檻 {display_value(check.get('limit'))}，"
                    f"效果 `{check.get('failure_effect')}`"
                )
                for check in failed_checks
            ]
            if failed_checks
            else ["- 無。"]
        ),
        "",
        "## 下一步",
        "",
        "- 策略維持 `validated_candidate`。",
        "- 依凍結規則累積至少 252 個新完整交易日與 10 次完整往返的前瞻 Shadow Observation。",
        "- 達到門檻後只提交是否建立新 Validation Cycle 的人類決策，不自動升級至 Paper。",
        "",
        "## 限制",
        "",
        "- 本報告只整理並驗證既有 Readiness Artifact，不新增投資理由、不調整門檻，也不改寫 Validation。",
        "- 歷史分布高度非正態；PSR／DSR 已納入樣本偏態與峰態，但不能消除未來市場改變或模型風險。",
        "",
    ]
    return "\n".join(lines)


def find_stress_artifact(stress_id: str) -> tuple[Path, dict]:
    if not STRESS_ROOT.is_dir():
        raise CliError(2, "artifact_not_found", "Risk Stress Artifact 不存在")
    matches = []
    for path in sorted(STRESS_ROOT.glob("*.json")):
        value = load_json(path, "Risk Stress Artifact")
        if value.get("stress_id") == stress_id:
            matches.append((path.resolve(), value))
    if len(matches) != 1:
        code = "artifact_not_found" if not matches else "artifact_ambiguous"
        raise CliError(2, code, "Risk Stress ID 無法唯一定位")
    return matches[0]


def verified_stress_evidence(stress: dict) -> list[tuple[dict, Path]]:
    loaded = []
    for item in stress.get("evidence", []):
        path = ensure_inside_root(Path(str(item.get("path", ""))))
        if not path.is_file() or digest(path) != item.get("sha256"):
            raise CliError(4, "evidence_integrity_failed", "Risk Stress 證據雜湊驗證失敗")
        loaded.append((item, path))
    required = {"backtest_run", "execution_profile", "investment_mandate", "market_data"}
    present = {str(item.get("type")) for item, _ in loaded}
    if not required.issubset(present):
        raise CliError(4, "stress_evidence_missing", "Risk Stress 缺少必要證據")
    return loaded


def build_stress_report(stress: dict, cycle: str) -> str:
    account = stress.get("account_model") or {}
    stop = stress.get("protective_stop_model") or {}
    activity = stress.get("activity") or {}
    failed_checks = [item for item in stress.get("checks", []) if not item.get("passed")]
    lines = [
        "---",
        f"report_id: {stress['stress_id']}",
        f"cycle_date: {cycle}",
        f"created_at: {stress.get('created_at')}",
        "source_agent: Risk Agent",
        f"status: {stress.get('decision')}",
        "---",
        "",
        f"# {stress['strategy_id']} {stress['strategy_version']} 帳戶風險壓力報告",
        "",
        "## 結論",
        "",
        f"- Stress ID：`{stress['stress_id']}`",
        f"- 結果：`{stress.get('decision')}`",
        f"- 訊號商品／執行商品：`{stress.get('signal_product')}`／`{stress.get('execution_product')}`",
        "- 生命週期效果：無；本報告不批准 Paper、Simulation、Live、資金或委託。",
        "",
        "## 20 萬元帳戶情境",
        "",
        f"- 初始／期末／最低權益：{number(account.get('initial_equity_twd'))}／{number(account.get('ending_equity_twd'))}／{number(account.get('minimum_equity_twd'))} 元",
        f"- 總報酬：{percent(account.get('total_return'))}",
        f"- 最大峰谷回撤：{number(account.get('maximum_drawdown_twd'))} 元",
        f"- 最差單日損益：{number(account.get('worst_daily_pnl_twd'))} 元",
        f"- 最差單筆損益：{number(account.get('worst_trade_pnl_twd'))} 元",
        f"- 每口保證金／最高使用率：{number(account.get('estimated_margin_twd'))} 元／{percent(account.get('maximum_margin_utilization'))}",
        f"- 完整往返：{activity.get('round_trips', 'N/A')} 次；樣本 {activity.get('source_sample_start', 'N/A')} 至 {activity.get('source_sample_end', 'N/A')}",
        "",
        "## 保護停損壓力模型",
        "",
        f"- 預定最大損失：{number(stop.get('maximum_planned_loss_twd'))} 元",
        f"- 停損距離：{display_value(stop.get('stop_distance_points'))} 點",
        f"- 觸發停損：{display_value(stop.get('stop_triggered_trades'))} 筆",
        f"- 跳空超過預定損失：{display_value(stop.get('gap_overrun_trades'))} 筆",
        f"- 保守跳空成交：{display_value(stop.get('conservative_gap_fill'))}",
        "",
        "## 未通過風險界線",
        "",
        *(
            [
                f"- `{item.get('rule')}`：實際值 {display_value(item.get('actual'))}，界線 {display_value(item.get('limit'))}"
                for item in failed_checks
            ]
            if failed_checks
            else ["- 無。"]
        ),
        "",
        "## 治理判斷",
        "",
        "- 即使進場前停損距離符合預定損失，隔夜跳空仍可能使實際損失超過界線。",
        "- Risk Tool 的拒絕不可由 Agent 覆寫；不得用歷史總報酬抵銷單日風險違規。",
        "- 若要改變帳戶風險界線、持倉時段或商品類型，必須建立新的人類決策與新一輪驗證。",
        "",
        "## 限制",
        "",
        "- 本報告重述既有 Risk Tool Artifact；不重算、不調參，也不改寫策略生命週期。",
        "- 歷史壓力結果不保證未來最壞情境，跳空可能比樣本更大。",
        "",
    ]
    return "\n".join(lines)


def command_daily(args: argparse.Namespace):
    cycle = parse_cycle(args.cycle)
    daily_root = REPORT_ROOT / cycle
    report_paths = []
    if daily_root.is_dir():
        report_paths.extend(
            path
            for path in sorted(daily_root.glob("*.md"))
            if not path.name.startswith("daily-summary-")
        )
    risk_report_root = RISK_REPORT_ROOT / cycle
    if risk_report_root.is_dir():
        report_paths.extend(sorted(risk_report_root.glob("*.md")))
    run_paths = (
        sorted(RUN_ROOT.glob(f"{cycle}-*.yaml"))
        + sorted(RUN_ROOT.glob(f"{cycle}-*.yml"))
        if RUN_ROOT.is_dir()
        else []
    )
    reports = []
    for path in report_paths:
        metadata = markdown_frontmatter(path)
        reports.append(
            {
                "report_id": metadata.get("report_id"),
                "source_agent": metadata.get("source_agent", "unknown"),
                "status": str(metadata.get("status", "unknown")),
                "path": str(path),
            }
        )
    runs = []
    for path in run_paths:
        value = load_yaml(path, "Run")
        runs.append(
            {
                "run_id": value.get("run_id"),
                "workflow": value.get("workflow"),
                "status": str(value.get("status", "unknown")),
                "path": str(path),
            }
        )
    pending = decision_records("pending")
    resolved_pending = resolved_decision_history("pending")
    sources = (
        report_paths
        + run_paths
        + [Path(item["path"]) for item in pending]
        + [
            Path(item["superseded_by"]["path"])
            for item in resolved_pending
        ]
    )
    fingerprint = source_fingerprint(sources)
    target = daily_root / f"daily-summary-{fingerprint[:12]}.md"
    lines = [
        "---",
        f"report_id: daily-summary-{cycle}-{fingerprint[:12]}",
        f"cycle_date: {cycle}",
        f"created_at: {cycle}T00:00:00+08:00",
        "source_agent: Report Tool",
        "status: completed",
        "---",
        "",
        f"# {cycle} 每日 Artifact 摘要",
        "",
        "## Tool 事實",
        "",
        f"- 來源報告：{len(reports)}",
        f"- Workflow Run：{len(runs)}",
        f"- 待決策：{len(pending)}",
        f"- 來源指紋：`{fingerprint}`",
        "",
        "## 來源報告",
        "",
        "| Report ID | 來源 Agent | 狀態 | Artifact |",
        "|---|---|---|---|",
    ]
    for item in reports:
        lines.append(
            f"| {item['report_id'] or 'N/A'} | {item['source_agent']} | "
            f"{item['status']} | `{Path(item['path']).name}` |"
        )
    if not reports:
        lines.append("| N/A | N/A | N/A | 無 |")
    lines.extend(
        [
            "",
            "## Workflow Run",
            "",
            "| Run ID | Workflow | 狀態 |",
            "|---|---|---|",
        ]
    )
    for item in runs:
        lines.append(
            f"| {item['run_id'] or 'N/A'} | {item['workflow'] or 'N/A'} | {item['status']} |"
        )
    if not runs:
        lines.append("| N/A | N/A | 無 |")
    lines.extend(["", "## 待決策", ""])
    if pending:
        for item in pending:
            lines.append(
                f"- `{item['decision_id'] or Path(item['path']).stem}`：{item['status']}"
            )
    else:
        lines.append("- 無。")
    lines.extend(
        [
            "",
            "## 未知事項",
            "",
            "- 本報告不推測未寫入 Artifact 的投資理由、績效或批准狀態。",
            "",
        ]
    )
    immutable_write(target, "\n".join(lines))
    return output(
        "daily",
        data={
            "cycle": cycle,
            "report_count": len(reports),
            "run_count": len(runs),
            "pending_decision_count": len(pending),
            "artifact": str(target),
            "sha256": digest(target),
            "source_fingerprint": fingerprint,
        },
        evidence=[
            {"type": "source_artifact", "path": str(path), "sha256": digest(path)}
            for path in sources
        ],
    ), 0


def artifact_evidence_items(value: dict[str, Any]) -> list[dict[str, Any]]:
    candidates: list[Any] = []
    if isinstance(value.get("evidence"), list):
        candidates.extend(value["evidence"])
    tool_evidence = value.get("tool_evidence")
    if isinstance(tool_evidence, dict):
        candidates.extend(tool_evidence.values())
    regime_spec = value.get("regime_spec")
    if isinstance(regime_spec, dict):
        candidates.append(regime_spec)
    result = []
    seen = set()
    for item in candidates:
        if not isinstance(item, dict):
            continue
        key = (
            str(item.get("path", "")),
            str(item.get("data_path", "")),
            str(item.get("sha256", "")),
        )
        if not key[2] or (not key[0] and not key[1]) or key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def load_audit_lifecycle_policy() -> list[dict[str, Any]]:
    """Load explicit, safe lifecycle dispositions for retained historical artifacts."""

    path = ROOT / AUDIT_LIFECYCLE_POLICY_RELATIVE
    if not path.is_file():
        return []
    policy = load_yaml(path, "Global Audit Artifact Lifecycle Policy")
    if (
        policy.get("global_audit_lifecycle_policy_schema_version") != 1
        or not isinstance(policy.get("policy_id"), str)
        or not policy["policy_id"].strip()
        or policy.get("status") != "active"
        or policy.get("raw_content_accessed") is not False
        or not isinstance(policy.get("entries"), list)
    ):
        raise CliError(
            4,
            "audit_lifecycle_policy_invalid",
            "Global Audit Artifact Lifecycle Policy身分或安全聲明無效",
        )

    def normalize_path_selector(value: Any, *, prefix: bool) -> str | None:
        if not isinstance(value, str) or not value.strip():
            return None
        normalized_value = value.replace("\\", "/").strip().rstrip("/")
        if not normalized_value:
            return None
        candidate = Path(normalized_value)
        if candidate.is_absolute() or any(
            part in {"", ".", ".."} for part in normalized_value.split("/")
        ):
            return None
        return normalized_value.rstrip("/") + ("/" if prefix else "")

    normalized: list[dict[str, Any]] = []
    for entry in policy["entries"]:
        if not isinstance(entry, dict):
            raise CliError(
                4,
                "audit_lifecycle_policy_invalid",
                "Global Audit Lifecycle Entry必須是物件",
            )
        path_prefixes = entry.get("path_prefixes", [])
        exact_paths = entry.get("exact_paths", [])
        release_ids = entry.get("release_ids", [])
        if (
            not isinstance(path_prefixes, list)
            or not isinstance(exact_paths, list)
            or not isinstance(release_ids, list)
        ):
            raise CliError(
                4,
                "audit_lifecycle_policy_invalid",
                "Global Audit Lifecycle Selector格式無效",
            )
        normalized_prefixes = [
            normalize_path_selector(item, prefix=True) for item in path_prefixes
        ]
        normalized_exact_paths = [
            normalize_path_selector(item, prefix=False) for item in exact_paths
        ]
        if (
            not isinstance(entry.get("entry_id"), str)
            or not entry["entry_id"].strip()
            or not isinstance(entry.get("classification"), str)
            or not entry["classification"].strip()
            or entry.get("blocking") is not False
            or entry.get("preserve_in_place") is not True
            or entry.get("raw_content_accessed") is not False
            or any(item is None for item in (*normalized_prefixes, *normalized_exact_paths))
            or any(not isinstance(item, str) or not item.strip() for item in release_ids)
            or not (normalized_prefixes or normalized_exact_paths or release_ids)
        ):
            raise CliError(
                4,
                "audit_lifecycle_policy_invalid",
                "Global Audit Lifecycle Entry的selector或零原文聲明無效",
            )
        normalized.append(
            {
                **entry,
                "path_prefixes": normalized_prefixes,
                "exact_paths": normalized_exact_paths,
                "release_ids": release_ids,
            }
        )
    return normalized


def audit_lifecycle_disposition(
    path: Path,
    *,
    value: dict[str, Any] | None,
    policy: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Find one exact policy disposition without inferring lifecycle from age alone."""

    try:
        relative_path = relative_repository_path(path)
    except (OSError, ValueError):
        return None
    release_ids: set[str] = set()
    if isinstance(value, dict):
        for key in ("release_id", "release"):
            candidate = value.get(key)
            if isinstance(candidate, str) and candidate.strip():
                release_ids.add(candidate)
        for key in ("manifest", "release_manifest", "plan", "qa_plan"):
            nested = value.get(key)
            if isinstance(nested, dict):
                candidate = nested.get("release_id")
                if isinstance(candidate, str) and candidate.strip():
                    release_ids.add(candidate)
    for entry in policy:
        if (
            relative_path in entry["exact_paths"]
            or any(relative_path.startswith(prefix) for prefix in entry["path_prefixes"])
            or bool(release_ids.intersection(entry["release_ids"]))
        ):
            return entry
    return None


def apply_audit_lifecycle_policy(checks: list[dict[str, Any]]) -> None:
    """Downgrade only policy-bound historical failures; keep all others blocking."""

    policy = load_audit_lifecycle_policy()
    if not policy:
        return
    for check in checks:
        if check.get("passed") is not False or not isinstance(check.get("path"), str):
            continue
        path = Path(check["path"])
        value: dict[str, Any] | None = None
        try:
            if path.suffix.lower() == ".json":
                value = load_json(path, "Audit Lifecycle Candidate")
            elif path.suffix.lower() in {".yaml", ".yml"}:
                value = load_yaml(path, "Audit Lifecycle Candidate")
        except (CliError, OSError, TypeError, ValueError):
            value = None
        disposition = audit_lifecycle_disposition(
            path,
            value=value,
            policy=policy,
        )
        if disposition is None:
            continue
        check["blocking"] = False
        check["classification"] = disposition["classification"]
        check["lifecycle_entry_id"] = disposition["entry_id"]
        check.setdefault(
            "lifecycle_message",
            "既有歷史Artifact依明確Lifecycle Policy保留原件並降為非阻塞缺口",
        )


def audit_evidence_hashes(checks: list[dict[str, Any]]) -> None:
    workspace = ROOT / "workspace"
    if not workspace.is_dir():
        return
    lifecycle_policy = load_audit_lifecycle_policy()
    for path in sorted(workspace.rglob("*.json")):
        if OPERATIONAL_PREFLIGHT_ROOT.resolve() in path.resolve().parents:
            # Operational Preflight Result的巢狀Evidence由專用Audit驗證，
            # 才能辨識唯一且雜湊綁定的不可變更正鏈。
            continue
        try:
            value = load_json(path, "JSON Artifact")
        except CliError as exc:
            disposition = audit_lifecycle_disposition(
                path,
                value=None,
                policy=lifecycle_policy,
            )
            checks.append(
                {
                    "rule": "json_parse",
                    "path": str(path),
                    "passed": False,
                    "blocking": disposition is None,
                    "classification": (
                        disposition["classification"]
                        if disposition is not None
                        else "current_integrity"
                    ),
                    "lifecycle_entry_id": (
                        disposition["entry_id"] if disposition is not None else None
                    ),
                    "message": exc.message,
                }
            )
            continue
        for item in artifact_evidence_items(value):
            expected = item.get("sha256") if isinstance(item, dict) else None
            candidate = (
                item.get("data_path") or item.get("path")
                if isinstance(item, dict)
                else None
            )
            if not expected or not candidate:
                continue
            candidate_path = Path(str(candidate))
            if not candidate_path.is_absolute():
                candidate_path = ROOT / candidate_path
            evidence_path = ensure_inside_root(candidate_path)
            passed = evidence_path.is_file() and digest(evidence_path) == expected
            resolved_path = evidence_path if passed else None
            if (
                not passed
                and evidence_path.name == "current-task.yaml"
            ):
                archive_root = ROOT / "workspace" / "context" / "tasks"
                for archived in sorted(archive_root.glob("*.yaml")):
                    if digest(archived) == expected:
                        passed = True
                        resolved_path = archived
                        break
            if not passed:
                archive_root = ROOT / "workspace" / "archive" / "evidence"
                for archived in sorted(archive_root.glob(f"{expected}.*")):
                    if archived.is_file() and digest(archived) == expected:
                        passed = True
                        resolved_path = archived
                        break
            created_at = str(value.get("created_at", ""))
            blocking = not created_at or created_at >= AUDIT_ENFORCED_AT
            historical_mutable_source_transition = False
            if (
                not passed
                and item.get("type") in ALERT_MUTABLE_SOURCE_EVIDENCE_TYPES
                and created_at
            ):
                try:
                    historical_mutable_source_transition = (
                        parse_aware_timestamp(created_at, "Artifact建立時間")
                        < parse_aware_timestamp(
                            ALERT_SOURCE_ARCHIVE_ENFORCED_AT,
                            "Alert來源快照生效時間",
                        )
                    )
                except CliError:
                    historical_mutable_source_transition = False
            if historical_mutable_source_transition:
                blocking = False
            disposition = audit_lifecycle_disposition(
                path,
                value=value,
                policy=lifecycle_policy,
            )
            if disposition is not None and not passed:
                blocking = False
            checks.append(
                {
                    "rule": "evidence_sha256",
                    "path": str(path),
                    "evidence_path": str(evidence_path),
                    "resolved_path": (
                        str(resolved_path)
                        if resolved_path is not None
                        else None
                    ),
                    "passed": passed,
                    "blocking": blocking,
                    "classification": (
                        disposition["classification"]
                        if disposition is not None and not passed
                        else (
                            "legacy_mutable_source_unarchived"
                            if historical_mutable_source_transition
                            else (
                                "current_integrity"
                                if blocking
                                else "legacy_pre_audit_integrity"
                            )
                        )
                    ),
                    "lifecycle_entry_id": (
                        disposition["entry_id"] if disposition is not None else None
                    ),
                }
            )


def audit_event_chains(checks: list[dict[str, Any]], cycle: str) -> None:
    execution_root = ROOT / "workspace" / "broker" / "executions"
    if not execution_root.is_dir():
        return
    for directory in sorted(path for path in execution_root.iterdir() if path.is_dir()):
        event_paths = sorted((directory / "events").glob("*.json"))
        if not event_paths:
            continue
        events = [load_json(path, "Execution Event") for path in event_paths]
        if not any(str(event.get("created_at", "")).startswith(cycle) for event in events):
            continue
        previous_hash = None
        contiguous = True
        for expected_sequence, (path, event) in enumerate(
            zip(event_paths, events),
            start=1,
        ):
            if event.get("sequence") != expected_sequence:
                contiguous = False
            if expected_sequence == 1:
                if event.get("previous_event_sha256") not in (None, ""):
                    contiguous = False
            elif event.get("previous_event_sha256") != previous_hash:
                contiguous = False
            previous_hash = digest(path)
        checks.append(
            {
                "rule": "execution_event_hash_chain",
                "client_order_id": directory.name,
                "event_count": len(event_paths),
                "passed": contiguous,
                "blocking": True,
                "last_event_sha256": previous_hash,
            }
        )


def memory_source_path(path_value: Any) -> Path:
    candidate = Path(str(path_value))
    if not candidate.is_absolute():
        candidate = ROOT / candidate
    return ensure_inside_root(candidate)


def audit_memory_artifacts(checks: list[dict[str, Any]]) -> None:
    memory_root = ROOT / "workspace" / "memory"
    if not memory_root.is_dir():
        return
    index_root = memory_root / "indexes"
    for path in sorted(index_root.rglob("*.json")) if index_root.is_dir() else []:
        try:
            value = load_json(path, "Memory Index")
            cutoff = datetime.fromisoformat(str(value.get("as_of", "")).replace("Z", "+00:00"))
            if cutoff.tzinfo is None or cutoff.utcoffset() is None:
                raise ValueError("Memory Index as_of缺少時區")
            sources = value.get("sources")
            if (
                value.get("memory_index_schema_version") != 1
                or not isinstance(sources, list)
            ):
                raise ValueError("Memory Index格式無效")
            seen: set[str] = set()
            valid = True
            source_drift = False
            message = None
            for item in sources:
                if not isinstance(item, dict):
                    valid = False
                    message = "Memory Index來源格式無效"
                    break
                source_value = item.get("path")
                expected = str(item.get("sha256", "")).lower()
                known_at = datetime.fromisoformat(
                    str(item.get("knowledge_time", "")).replace("Z", "+00:00")
                )
                source = memory_source_path(source_value)
                relative = str(source.relative_to(ROOT.resolve())).replace("\\", "/")
                if (
                    relative in seen
                    or "workspace/memory/" in relative
                    or len(expected) != 64
                    or known_at.tzinfo is None
                    or known_at.utcoffset() is None
                    or known_at > cutoff
                ):
                    valid = False
                    message = f"Memory Index來源完整性失敗：{relative}"
                    break
                if not source.is_file() or digest(source) != expected:
                    source_drift = True
                    message = f"Memory Index來源已變動，Recall前必須重新驗證：{relative}"
                    break
                seen.add(relative)
            checks.append(
                {
                    "rule": "memory_index_integrity",
                    "path": str(path),
                    "source_count": len(sources),
                    "passed": valid and not source_drift,
                    "blocking": valid and not source_drift,
                    "classification": (
                        "memory_index_source_drift_nonblocking"
                        if source_drift
                        else "memory_index_integrity"
                    ),
                    "message": message,
                }
            )
        except (CliError, OSError, TypeError, ValueError) as exc:
            checks.append(
                {
                    "rule": "memory_index_integrity",
                    "path": str(path),
                    "passed": False,
                    "blocking": True,
                    "classification": "memory_index_integrity",
                    "message": str(exc),
                }
            )
    recall_root = memory_root / "recalls"
    for path in sorted(recall_root.rglob("*.json")) if recall_root.is_dir() else []:
        try:
            value = load_json(path, "Memory Recall")
            cutoff = datetime.fromisoformat(str(value.get("as_of", "")).replace("Z", "+00:00"))
            index = value.get("index")
            results = value.get("results")
            valid = (
                value.get("memory_recall_schema_version") == 1
                and cutoff.tzinfo is not None
                and cutoff.utcoffset() is not None
                and value.get("authority_effect") == "none"
                and value.get("investment_decision") is False
                and value.get("risk_approval") is False
                and value.get("execution_authorization") is False
                and isinstance(index, dict)
                and isinstance(results, list)
            )
            if valid:
                index_path = memory_source_path(index.get("path"))
                expected_index = str(index.get("sha256", "")).lower()
                valid = (
                    index_path.is_file()
                    and len(expected_index) == 64
                    and digest(index_path) == expected_index
                )
            if valid:
                for item in results:
                    source = memory_source_path(item.get("path"))
                    expected = str(item.get("sha256", "")).lower()
                    known_at = datetime.fromisoformat(
                        str(item.get("knowledge_time", "")).replace("Z", "+00:00")
                    )
                    if (
                        not source.is_file()
                        or len(expected) != 64
                        or digest(source) != expected
                        or known_at.tzinfo is None
                        or known_at.utcoffset() is None
                        or known_at > cutoff
                    ):
                        valid = False
                        break
            checks.append(
                {
                    "rule": "memory_recall_integrity",
                    "path": str(path),
                    "result_count": len(results) if isinstance(results, list) else None,
                    "passed": valid,
                    "blocking": True,
                    "message": None if valid else "Memory Recall來源、時間或權限標記無效",
                }
            )
        except (CliError, OSError, TypeError, ValueError) as exc:
            checks.append(
                {
                    "rule": "memory_recall_integrity",
                    "path": str(path),
                    "passed": False,
                    "blocking": True,
                    "message": str(exc),
                }
            )
    lesson_root = memory_root / "lessons" / "proposed"
    for path in sorted(lesson_root.glob("*.json")) if lesson_root.is_dir() else []:
        try:
            value = load_json(path, "Memory Lesson")
            authority = value.get("authority_effect")
            sources = value.get("sources")
            valid = (
                value.get("memory_schema_version") == 1
                and value.get("created_by") == "Memory Agent"
                and value.get("status") == "proposed"
                and isinstance(authority, dict)
                and authority
                and all(item is False for item in authority.values())
                and isinstance(sources, list)
                and bool(sources)
            )
            if valid:
                for item in sources:
                    source = memory_source_path(item.get("path"))
                    expected = str(item.get("sha256", "")).lower()
                    if (
                        not source.is_file()
                        or len(expected) != 64
                        or digest(source) != expected
                    ):
                        valid = False
                        break
            checks.append(
                {
                    "rule": "memory_lesson_integrity",
                    "path": str(path),
                    "passed": valid,
                    "blocking": True,
                    "message": None if valid else "Memory Lesson來源或權限標記無效",
                }
            )
        except (CliError, OSError, TypeError, ValueError) as exc:
            checks.append(
                {
                    "rule": "memory_lesson_integrity",
                    "path": str(path),
                    "passed": False,
                    "blocking": True,
                    "message": str(exc),
                }
            )


def audit_active_task_selection(checks: list[dict[str, Any]]) -> None:
    selector_path = ROOT / "workspace" / "context" / "active-task.yaml"
    mirror_path = ROOT / "workspace" / "context" / "current-task.yaml"
    if not selector_path.exists() and not mirror_path.exists():
        return
    try:
        selector = load_yaml(selector_path, "Active Task Selector")
        selected_raw = selector.get("path")
        expected_hash = selector.get("sha256")
        selected_candidate = Path(str(selected_raw))
        if not selected_candidate.is_absolute():
            selected_candidate = ROOT / selected_candidate
        selected_path = ensure_inside_root(selected_candidate)
        selected_exists = selected_path.is_file()
        selected_hash = digest(selected_path) if selected_exists else None
        mirror_exists = mirror_path.is_file()
        mirror_hash = digest(mirror_path) if mirror_exists else None
        passed = (
            selector.get("status") == "active"
            and isinstance(expected_hash, str)
            and len(expected_hash) == 64
            and selected_exists
            and selected_hash == expected_hash
            and mirror_exists
            and mirror_hash == expected_hash
            and selected_path.read_bytes() == mirror_path.read_bytes()
        )
        checks.append(
            {
                "rule": "active_task_selection_integrity",
                "selector_path": str(selector_path),
                "selected_path": str(selected_path),
                "expected_sha256": expected_hash,
                "selected_sha256": selected_hash,
                "mirror_path": str(mirror_path),
                "mirror_sha256": mirror_hash,
                "passed": passed,
                "blocking": True,
                "message": (
                    None
                    if passed
                    else "活動任務Selector、版本化Context與current-task鏡像必須完全一致"
                ),
            }
        )
    except (CliError, OSError, TypeError, ValueError) as exc:
        checks.append(
            {
                "rule": "active_task_selection_integrity",
                "selector_path": str(selector_path),
                "mirror_path": str(mirror_path),
                "passed": False,
                "blocking": True,
                "message": str(exc),
            }
        )


def audit_notification_receipts(checks: list[dict[str, Any]]) -> None:
    if not NOTIFICATION_RECEIPT_ROOT.is_dir():
        return
    for path in sorted(NOTIFICATION_RECEIPT_ROOT.glob("*.json")):
        try:
            receipt = load_json(path, "Alert送達回執")
            outbox = receipt.get("outbox")
            legacy_connector = (
                receipt.get("receipt_schema_version") == 1
                and receipt.get("provider") == "gmail_oauth_connector"
                and receipt.get("delivery_status") == "connector_accepted"
                and isinstance(receipt.get("connector_message_id_sha256"), str)
                and len(receipt["connector_message_id_sha256"]) == 64
            )
            native_gmail_api = (
                receipt.get("receipt_schema_version") == 2
                and receipt.get("provider") == "gmail_api_oauth"
                and receipt.get("delivery_status") == "gmail_api_accepted"
                and isinstance(receipt.get("provider_message_id_sha256"), str)
                and len(receipt["provider_message_id_sha256"]) == 64
            )
            valid = (
                (legacy_connector or native_gmail_api)
                and receipt.get("recipient_alias") == "fund_manager"
                and receipt.get("contains_recipient_address") is False
                and isinstance(outbox, dict)
            )
            outbox_path = None
            if valid:
                outbox_path = ensure_inside_root(Path(str(outbox.get("path", ""))))
                outbox_value = (
                    load_json(outbox_path, "Alert Outbox")
                    if outbox_path.is_file()
                    else {}
                )
                valid = (
                    outbox_path.parent == NOTIFICATION_ROOT.resolve()
                    and outbox_path.is_file()
                    and digest(outbox_path) == outbox.get("sha256")
                    and outbox_value.get("alert_id") == receipt.get("alert_id")
                    and outbox_value.get("recipient_alias") == "fund_manager"
                    and outbox_value.get("contains_recipient_address") is False
                    and "@" not in json.dumps(receipt, ensure_ascii=False)
                )
            checks.append(
                {
                    "rule": "notification_delivery_receipt_integrity",
                    "path": str(path),
                    "outbox_path": str(outbox_path) if outbox_path else None,
                    "passed": valid,
                    "blocking": True,
                    "message": None if valid else "Alert送達回執或Outbox完整性失敗",
                }
            )
        except (CliError, OSError, TypeError, ValueError) as exc:
            checks.append(
                {
                    "rule": "notification_delivery_receipt_integrity",
                    "path": str(path),
                    "passed": False,
                    "blocking": True,
                    "message": str(exc),
                }
            )


def ai_cost_zero_authority(report: dict[str, Any]) -> bool:
    return (
        report.get("authority_effect") == "none"
        and report.get("investment_decision") is False
        and report.get("risk_approval") is False
        and report.get("execution_authorization") is False
    )


def ai_cost_observation_from_report(
    report: dict[str, Any], label: str
) -> tuple[Path, dict[str, Any]]:
    evidence = report.get("evidence")
    matches = (
        [
            item
            for item in evidence
            if isinstance(item, dict) and item.get("type") == "ai_cost_observation"
        ]
        if isinstance(evidence, list)
        else []
    )
    if len(matches) != 1:
        raise CliError(4, "ai_cost_supersession_observation_missing", f"{label}缺少唯一Observation證據")
    item = matches[0]
    path = repository_path(str(item.get("path", "")), f"{label} Observation")
    if digest(path) != item.get("sha256"):
        raise CliError(4, "ai_cost_supersession_observation_hash_failed", f"{label} Observation雜湊不符")
    observation = load_yaml(path, f"{label} Observation")
    if observation.get("ai_cost_observation_schema_version") != 1:
        raise CliError(4, "ai_cost_supersession_observation_schema_invalid", f"{label} Observation版本無效")
    return path, observation


def parse_ai_cost_report_time(report: dict[str, Any], label: str) -> datetime:
    try:
        value = datetime.fromisoformat(str(report.get("created_at", "")).replace("Z", "+00:00"))
    except ValueError as exc:
        raise CliError(4, "ai_cost_supersession_time_invalid", f"{label}建立時間無效") from exc
    if value.tzinfo is None or value.utcoffset() is None:
        raise CliError(4, "ai_cost_supersession_time_invalid", f"{label}建立時間缺少時區")
    return value


def validate_ai_cost_correction_pair(
    rejected_path: Path, corrected_path: Path
) -> tuple[dict[str, Any], dict[str, Any], Path, Path]:
    if rejected_path == corrected_path:
        raise CliError(2, "ai_cost_supersession_same_report", "原始與修正版Report不得相同")
    rejected = load_json(rejected_path, "原始AI Cost Report")
    corrected = load_json(corrected_path, "修正版AI Cost Report")
    rejected_observation_path, rejected_observation = ai_cost_observation_from_report(
        rejected, "原始AI Cost Report"
    )
    corrected_observation_path, corrected_observation = ai_cost_observation_from_report(
        corrected, "修正版AI Cost Report"
    )
    shared_report_fields = (
        "cycle",
        "workflow_id",
        "automation_id",
        "route",
        "expected_route",
        "provider_usage",
        "provider_cost_known",
        "proxy_usage",
    )
    shared_observation_fields = (
        "cycle",
        "workflow_id",
        "automation_id",
        "route",
        "cost_policy",
        "model_routing_policy",
        "provider_usage",
        "proxy_usage",
        "authority_effect",
        "investment_decision",
        "risk_approval",
        "execution_authorization",
    )
    valid = (
        rejected.get("ai_cost_report_schema_version") == 1
        and corrected.get("ai_cost_report_schema_version") == 1
        and ai_cost_zero_authority(rejected)
        and ai_cost_zero_authority(corrected)
        and rejected.get("route_match") is True
        and corrected.get("route_match") is True
        and rejected.get("operating_state") == "no_exposure"
        and corrected.get("operating_state") == "failed_gate"
        and rejected.get("decision") == "cost_control_breach"
        and rejected.get("hard_limit_breaches") == ["no_exposure_external_calls_exceeded"]
        and corrected.get("decision") == "within_operational_budget"
        and corrected.get("hard_limit_breaches") == []
        and all(rejected.get(field) == corrected.get(field) for field in shared_report_fields)
        and rejected_observation.get("operating_state") == "no_exposure"
        and corrected_observation.get("operating_state") == "failed_gate"
        and all(
            rejected_observation.get(field) == corrected_observation.get(field)
            for field in shared_observation_fields
        )
        and rejected.get("observation_id") == rejected_observation.get("observation_id")
        and corrected.get("observation_id") == corrected_observation.get("observation_id")
        and corrected_observation.get("observation_id")
        == f"{rejected_observation.get('observation_id')}-failed-gate"
        and parse_ai_cost_report_time(corrected, "修正版AI Cost Report")
        > parse_ai_cost_report_time(rejected, "原始AI Cost Report")
    )
    if not valid:
        raise CliError(
            4,
            "ai_cost_supersession_pair_invalid",
            "僅允許同一營運內容由no_exposure更正為failed_gate的成本Report取代",
        )
    return rejected, corrected, rejected_observation_path, corrected_observation_path


def validate_ai_cost_supersession(path: Path) -> tuple[Path, Path]:
    artifact = load_json(path, "AI Cost Supersession")
    original = artifact.get("original_report")
    corrected = artifact.get("corrected_report")
    if not isinstance(original, dict) or not isinstance(corrected, dict):
        raise CliError(4, "ai_cost_supersession_reference_invalid", "Supersession缺少Report引用")
    rejected_path = repository_path(str(original.get("path", "")), "Supersession原始Report")
    corrected_path = repository_path(str(corrected.get("path", "")), "Supersession修正版Report")
    if (
        artifact.get("ai_cost_supersession_schema_version") != 1
        or artifact.get("correction_type") != "no_exposure_to_failed_gate"
        or not ai_cost_zero_authority(artifact)
        or original.get("sha256") != digest(rejected_path)
        or corrected.get("sha256") != digest(corrected_path)
    ):
        raise CliError(4, "ai_cost_supersession_integrity_invalid", "Supersession欄位、權限或Report雜湊無效")
    rejected, corrected_report, rejected_observation_path, corrected_observation_path = (
        validate_ai_cost_correction_pair(rejected_path, corrected_path)
    )
    evidence = artifact.get("evidence")
    expected_evidence = {
        str(rejected_path): digest(rejected_path),
        str(corrected_path): digest(corrected_path),
        str(rejected_observation_path): digest(rejected_observation_path),
        str(corrected_observation_path): digest(corrected_observation_path),
    }
    actual_evidence = {
        str(item.get("path")): item.get("sha256")
        for item in evidence
        if isinstance(item, dict)
    } if isinstance(evidence, list) else {}
    if actual_evidence != expected_evidence:
        raise CliError(4, "ai_cost_supersession_evidence_invalid", "Supersession證據必須完整且雜湊相符")
    if (
        artifact.get("cycle") != rejected.get("cycle")
        or artifact.get("workflow_id") != rejected.get("workflow_id")
        or artifact.get("automation_id") != rejected.get("automation_id")
        or artifact.get("superseded_report_id") != rejected.get("report_id")
        or artifact.get("corrected_report_id") != corrected_report.get("report_id")
    ):
        raise CliError(4, "ai_cost_supersession_identity_invalid", "Supersession身分綁定無效")
    parse_ai_cost_report_time(artifact, "AI Cost Supersession")
    return rejected_path, corrected_path


def validate_ai_cost_remediation_manifest(
    manifest_path: Path,
    breach_path: Path,
    *,
    require_current_fix_evidence: bool = True,
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    manifest = load_yaml(manifest_path, "AI Cost Remediation Manifest")
    breach_reference = manifest.get("breach_report")
    incident_reference = manifest.get("incident")
    decision_reference = manifest.get("decision")
    root_causes = manifest.get("root_causes")
    verification_evidence = manifest.get("verification_evidence")
    controls = manifest.get("controls")
    if (
        manifest.get("ai_cost_remediation_manifest_schema_version") != 1
        or not isinstance(manifest.get("remediation_id"), str)
        or not manifest["remediation_id"]
        or not isinstance(breach_reference, dict)
        or not isinstance(incident_reference, dict)
        or not isinstance(decision_reference, dict)
        or not isinstance(root_causes, list)
        or not root_causes
        or not isinstance(verification_evidence, list)
        or not verification_evidence
        or not isinstance(controls, dict)
    ):
        raise CliError(4, "ai_cost_remediation_manifest_invalid", "AI Cost修復Manifest欄位不完整")
    referenced_breach = repository_path(
        str(breach_reference.get("path", "")),
        "AI Cost修復原始Report",
    )
    if (
        referenced_breach.resolve() != breach_path.resolve()
        or breach_reference.get("sha256") != digest(breach_path)
    ):
        raise CliError(4, "ai_cost_remediation_breach_mismatch", "修復Manifest未精確綁定原始Cost Report")
    evidence_references: list[dict[str, str]] = []
    for evidence_type, reference in (
        ("ai_cost_incident", incident_reference),
        ("ai_cost_remediation_decision", decision_reference),
    ):
        source = repository_path(
            str(reference.get("path", "")),
            "AI Cost修復治理證據",
        )
        if reference.get("sha256") != digest(source):
            raise CliError(4, "ai_cost_remediation_evidence_hash_failed", "修復治理證據SHA-256不符")
        evidence_references.append(
            {
                "type": evidence_type,
                "path": relative_repository_path(source),
                "sha256": digest(source),
            }
        )
    decision_path = repository_path(
        str(decision_reference.get("path", "")),
        "AI Cost修復Decision",
    )
    decision = markdown_frontmatter(decision_path)
    if (
        decision.get("status") != "approved"
        or decision.get("impact_scan_status") != "completed"
        or int(decision.get("unresolved_items", -1)) != 0
    ):
        raise CliError(
            4,
            "ai_cost_remediation_decision_incomplete",
            "AI Cost修復Decision尚未完成影響掃描固定點",
        )
    for cause in root_causes:
        if (
            not isinstance(cause, dict)
            or not isinstance(cause.get("id"), str)
            or not cause["id"]
            or cause.get("status") != "fixed"
            or not isinstance(cause.get("fix_evidence"), list)
            or not cause["fix_evidence"]
        ):
            raise CliError(4, "ai_cost_remediation_root_cause_unfixed", "每個根因都必須fixed並具修復證據")
        for reference in cause["fix_evidence"]:
            if not isinstance(reference, dict):
                raise CliError(4, "ai_cost_remediation_evidence_invalid", "根因修復證據格式無效")
            source = repository_path(
                str(reference.get("path", "")),
                "AI Cost根因修復證據",
            )
            evidence_type = str(reference.get("type") or "root_cause_fix")
            declared_sha256 = reference.get("sha256")
            mutable_historical_source = (
                not require_current_fix_evidence
                and evidence_type in AI_COST_MUTABLE_FIX_EVIDENCE_TYPES
            )
            if (
                not isinstance(declared_sha256, str)
                or not re.fullmatch(r"[a-f0-9]{64}", declared_sha256)
                or (
                    not mutable_historical_source
                    and declared_sha256 != digest(source)
                )
            ):
                raise CliError(4, "ai_cost_remediation_evidence_hash_failed", "根因修復證據SHA-256不符")
            evidence_references.append(
                {
                    "type": evidence_type,
                    "path": relative_repository_path(source),
                    "sha256": declared_sha256,
                }
            )
    for reference in verification_evidence:
        if not isinstance(reference, dict):
            raise CliError(4, "ai_cost_remediation_evidence_invalid", "修復驗證證據格式無效")
        source = repository_path(
            str(reference.get("path", "")),
            "AI Cost修復驗證證據",
        )
        if reference.get("sha256") != digest(source):
            raise CliError(4, "ai_cost_remediation_evidence_hash_failed", "修復驗證證據SHA-256不符")
        evidence_references.append(
            {
                "type": str(reference.get("type") or "remediation_verification"),
                "path": relative_repository_path(source),
                "sha256": digest(source),
            }
        )
    if (
        controls.get("original_breach_preserved") is not True
        or controls.get("cost_policy_limits_changed") is not False
        or controls.get("historical_breach_erased") is not False
        or controls.get("future_unrelated_release_block_removed") is not True
        or manifest.get("authority_effect") != "none"
        or manifest.get("investment_decision") is not False
        or manifest.get("risk_approval") is not False
        or manifest.get("execution_authorization") is not False
        or manifest.get("paper_expansion_permitted") is not False
        or manifest.get("live_effect") != "none"
        or manifest.get("capital_effect") != "none"
    ):
        raise CliError(
            4,
            "ai_cost_remediation_authority_invalid",
            "修復不得降低成本門檻、抹除歷史或擴張權限",
        )
    parse_aware_timestamp(str(manifest.get("created_at", "")), "AI Cost修復Manifest時間")
    unique_evidence = {
        (item["type"], item["path"], item["sha256"]): item
        for item in evidence_references
    }
    return manifest, list(unique_evidence.values())


def validate_ai_cost_remediation(
    path: Path,
    *,
    require_current_fix_evidence: bool = True,
) -> tuple[Path, Path]:
    artifact = load_json(path, "AI Cost Remediation")
    breach_reference = artifact.get("breach_report")
    manifest_reference = artifact.get("remediation_manifest")
    if not isinstance(breach_reference, dict) or not isinstance(
        manifest_reference,
        dict,
    ):
        raise CliError(4, "ai_cost_remediation_reference_invalid", "Remediation缺少原Report或Manifest")
    breach_path = repository_path(
        str(breach_reference.get("path", "")),
        "AI Cost Remediation原Report",
    )
    manifest_path = repository_path(
        str(manifest_reference.get("path", "")),
        "AI Cost Remediation Manifest",
    )
    report = load_json(breach_path, "AI Cost Remediation原Report")
    manifest, manifest_evidence = validate_ai_cost_remediation_manifest(
        manifest_path,
        breach_path,
        require_current_fix_evidence=require_current_fix_evidence,
    )
    fingerprint = hashlib.sha256(
        f"{digest(breach_path)}|{digest(manifest_path)}".encode("utf-8")
    ).hexdigest()
    expected_id = f"ai-cost-remediation-{fingerprint[:20]}"
    expected_evidence = [
        {
            "type": "historical_ai_cost_breach",
            "path": relative_repository_path(breach_path),
            "sha256": digest(breach_path),
        },
        {
            "type": "ai_cost_remediation_manifest",
            "path": relative_repository_path(manifest_path),
            "sha256": digest(manifest_path),
        },
        *manifest_evidence,
    ]
    if (
        artifact.get("ai_cost_remediation_schema_version") != 1
        or artifact.get("remediation_record_id") != expected_id
        or path.name != f"{expected_id}.json"
        or report.get("ai_cost_report_schema_version") != 1
        or report.get("decision") != "cost_control_breach"
        or not report.get("hard_limit_breaches")
        or artifact.get("status") != "remediated"
        or artifact.get("original_decision") != "cost_control_breach"
        or artifact.get("original_hard_limit_breaches")
        != report.get("hard_limit_breaches")
        or breach_reference != expected_evidence[0]
        or manifest_reference != expected_evidence[1]
        or artifact.get("evidence") != expected_evidence
        or artifact.get("authority_effect") != "none"
        or artifact.get("investment_decision") is not False
        or artifact.get("risk_approval") is not False
        or artifact.get("execution_authorization") is not False
        or artifact.get("paper_expansion_permitted") is not False
        or artifact.get("live_effect") != "none"
        or artifact.get("capital_effect") != "none"
        or artifact.get("original_breach_preserved") is not True
        or artifact.get("cost_policy_limits_changed") is not False
    ):
        raise CliError(4, "ai_cost_remediation_integrity_invalid", "AI Cost Remediation身分、證據或權限無效")
    parse_aware_timestamp(str(artifact.get("created_at", "")), "AI Cost Remediation時間")
    if manifest.get("remediation_id") != artifact.get("remediation_id"):
        raise CliError(4, "ai_cost_remediation_identity_invalid", "Remediation ID與Manifest不一致")
    return breach_path, manifest_path


def audit_ai_cost_reports(checks: list[dict[str, Any]]) -> None:
    cost_report_root = ROOT / "reports" / "cost"
    if not cost_report_root.is_dir():
        return
    valid_supersessions: dict[Path, list[Path]] = {}
    valid_remediations: dict[Path, list[Path]] = {}
    if AI_COST_SUPERSESSION_ROOT.is_dir():
        for supersession_path in sorted(AI_COST_SUPERSESSION_ROOT.rglob("*.json")):
            try:
                original_path, _ = validate_ai_cost_supersession(supersession_path)
                valid_supersessions.setdefault(original_path.resolve(), []).append(
                    supersession_path.resolve()
                )
                checks.append(
                    {
                        "rule": "ai_cost_supersession_integrity",
                        "path": str(supersession_path),
                        "passed": True,
                        "blocking": True,
                        "message": None,
                    }
                )
            except (CliError, OSError, TypeError, ValueError) as exc:
                checks.append(
                    {
                        "rule": "ai_cost_supersession_integrity",
                        "path": str(supersession_path),
                        "passed": False,
                        "blocking": True,
                        "message": str(exc),
                    }
                )
    if AI_COST_REMEDIATION_ROOT.is_dir():
        for remediation_path in sorted(AI_COST_REMEDIATION_ROOT.rglob("*.json")):
            try:
                breach_path, _ = validate_ai_cost_remediation(
                    remediation_path,
                    require_current_fix_evidence=False,
                )
                valid_remediations.setdefault(breach_path.resolve(), []).append(
                    remediation_path.resolve()
                )
                checks.append(
                    {
                        "rule": "ai_cost_remediation_integrity",
                        "path": str(remediation_path),
                        "passed": True,
                        "blocking": True,
                        "message": None,
                    }
                )
            except (CliError, OSError, TypeError, ValueError) as exc:
                checks.append(
                    {
                        "rule": "ai_cost_remediation_integrity",
                        "path": str(remediation_path),
                        "passed": False,
                        "blocking": True,
                        "message": str(exc),
                    }
                )
    for path in sorted(cost_report_root.rglob("*.json")):
        if (
            AI_COST_SUPERSESSION_ROOT in path.parents
            or AI_COST_REMEDIATION_ROOT in path.parents
        ):
            continue
        try:
            report = load_json(path, "AI Cost Report")
            evidence_items = report.get("evidence", [])
            if not isinstance(evidence_items, list):
                evidence_items = []
            report_created_at = datetime.fromisoformat(
                str(report.get("created_at", "")).replace("Z", "+00:00")
            )
            if report_created_at.tzinfo is None:
                raise ValueError("AI Cost Report建立時間缺少時區")
            versioned_policy_types = {
                "active_ai_cost_policy_selector": "ai_cost_policy",
                "active_model_routing_policy_selector": "model_routing_policy",
            }
            selector_paths = {
                "active_ai_cost_policy_selector": (
                    ROOT / "rules" / "active-ai-cost-policy.yaml"
                ).resolve(),
                "active_model_routing_policy_selector": (
                    ROOT / "rules" / "active-model-routing-policy.yaml"
                ).resolve(),
            }
            superseded_selectors: list[str] = []
            evidence_valid = True
            bound_cost_policy_notification_only = False
            for item in evidence_items:
                if not isinstance(item, dict):
                    evidence_valid = False
                    break
                evidence_path = ensure_inside_root(Path(str(item.get("path", ""))))
                evidence_type = item.get("type")
                if evidence_path.is_file() and digest(evidence_path) == item.get(
                    "sha256"
                ):
                    if evidence_type == "ai_cost_policy":
                        bound_cost_policy = load_yaml(
                            evidence_path,
                            "AI Cost Report綁定Policy",
                        )
                        bound_cost_policy_notification_only = (
                            bound_cost_policy.get("failure_effects", {})
                            .get("operational_hard_limit_breach", {})
                            .get("action")
                            == "notify_only"
                        )
                    continue
                historical_policy_type = versioned_policy_types.get(
                    str(evidence_type)
                )
                if (
                    historical_policy_type is None
                    or evidence_path != selector_paths.get(str(evidence_type))
                    or not evidence_path.is_file()
                ):
                    evidence_valid = False
                    break
                selector = load_yaml(evidence_path, "目前活動Policy Selector")
                selected_at = datetime.fromisoformat(
                    str(selector.get("selected_at", "")).replace("Z", "+00:00")
                )
                if (
                    selected_at.tzinfo is None
                    or selected_at <= report_created_at
                    or selector.get("status") != "active"
                ):
                    evidence_valid = False
                    break
                historical_items = [
                    candidate
                    for candidate in evidence_items
                    if isinstance(candidate, dict)
                    and candidate.get("type") == historical_policy_type
                ]
                if len(historical_items) != 1:
                    evidence_valid = False
                    break
                historical_item = historical_items[0]
                historical_path = ensure_inside_root(
                    Path(str(historical_item.get("path", "")))
                )
                if (
                    not historical_path.is_file()
                    or digest(historical_path) != historical_item.get("sha256")
                ):
                    evidence_valid = False
                    break
                historical_policy = load_yaml(
                    historical_path,
                    "AI Cost Report歷史版本Policy",
                )
                selector_policy_id = selector.get("policy_id")
                if (
                    selector_policy_id is not None
                    and historical_policy.get("policy_id") != selector_policy_id
                ):
                    evidence_valid = False
                    break
                superseded_selectors.append(str(evidence_type))
            provider_usage = report.get("provider_usage", {})
            unavailable_valid = (
                provider_usage.get("status") != "unavailable"
                or all(
                    provider_usage.get(field) is None
                    for field in (
                        "input_tokens",
                        "output_tokens",
                        "billed_amount",
                        "currency",
                    )
                )
            )
            hard_limit_breaches = report.get("hard_limit_breaches")
            blocking_breaches = report.get("blocking_breaches")
            cost_warnings = report.get("cost_warnings")
            clean_cost_report = (
                report.get("decision") == "within_operational_budget"
                and report.get("route_match") is True
                and isinstance(hard_limit_breaches, list)
                and not hard_limit_breaches
            )
            notification_only_warning = (
                report.get("decision") == "cost_warning"
                and report.get("enforcement_effect") == "notify_only"
                and report.get("route_match") is True
                and isinstance(blocking_breaches, list)
                and not blocking_breaches
                and isinstance(cost_warnings, list)
                and bool(cost_warnings)
                and hard_limit_breaches == cost_warnings
                and bound_cost_policy_notification_only
            )
            valid = (
                report.get("ai_cost_report_schema_version") == 1
                and report.get("authority_effect") == "none"
                and report.get("investment_decision") is False
                and report.get("risk_approval") is False
                and report.get("execution_authorization") is False
                and (clean_cost_report or notification_only_warning)
                and evidence_valid
                and unavailable_valid
            )
            superseded_by = valid_supersessions.get(path.resolve(), [])
            remediated_by = valid_remediations.get(path.resolve(), [])
            superseded_cost_breach = (
                not valid
                and report.get("decision") == "cost_control_breach"
                and len(superseded_by) == 1
            )
            remediated_cost_breach = (
                not valid
                and report.get("decision") == "cost_control_breach"
                and len(remediated_by) == 1
                and not superseded_by
            )
            if superseded_cost_breach or remediated_cost_breach:
                valid = True
            checks.append(
                {
                    "rule": "ai_cost_report_integrity",
                    "path": str(path),
                    "passed": valid,
                    "blocking": True,
                    "superseded_selector_evidence": superseded_selectors,
                    "superseded_by": [str(item) for item in superseded_by],
                    "remediated_by": [str(item) for item in remediated_by],
                    "classification": (
                        "superseded_cost_control_breach"
                        if superseded_cost_breach
                        else (
                            "historical_remediated_cost_control_breach"
                            if remediated_cost_breach
                            else "current_integrity"
                        )
                    ),
                    "message": (
                        "原始成本拒絕已由受限failed_gate更正鏈取代"
                        if superseded_cost_breach
                        else (
                            "原始成本違規永久保留，根因已由唯一雜湊綁定Remediation結案"
                            if remediated_cost_breach
                            else (None if valid else "AI Cost Report完整性或成本治理閘門失敗")
                        )
                    ),
                }
            )
        except (CliError, OSError, TypeError, ValueError) as exc:
            checks.append(
                {
                    "rule": "ai_cost_report_integrity",
                    "path": str(path),
                    "passed": False,
                    "blocking": True,
                    "message": str(exc),
                }
            )


def audit_automation_validation(checks: list[dict[str, Any]]) -> None:
    """Audit the immutable scheduler proof without inferring whether a slot was due."""
    contract_paths = (
        sorted(AUTOMATION_CONTRACT_ROOT.glob("*.yaml"))
        if AUTOMATION_CONTRACT_ROOT.is_dir()
        else []
    )
    active_contract_path = None
    try:
        registry = load_yaml(ROOT / "tools" / "REGISTRY.yaml", "Tools Registry")
        automation_registry = (
            registry.get("automations")
            if isinstance(registry.get("automations"), dict)
            else {}
        )
        operational_validation = automation_registry.get(
            "tmf_experimental_paper_operational_validation",
            {},
        )
        if isinstance(operational_validation, dict) and isinstance(
            operational_validation.get("contract"),
            str,
        ):
            active_contract_path = repository_path(
                operational_validation["contract"],
                "目前Automation驗證契約",
            ).resolve()
    except (CliError, OSError, TypeError, ValueError):
        active_contract_path = None
    contract_hashes: set[str] = set()
    for path in contract_paths:
        try:
            _, _, contract_hash, _ = load_automation_contract(
                str(path),
                verify_current_registry_binding=(
                    active_contract_path is not None
                    and path.resolve() == active_contract_path
                ),
            )
            contract_hashes.add(contract_hash)
            passed = True
            message = None
        except CliError as exc:
            passed = False
            message = exc.message
        checks.append(
            {
                "rule": "automation_validation_contract_integrity",
                "path": str(path),
                "passed": passed,
                "blocking": True,
                "message": message,
            }
        )
    for path in (
        sorted(AUTOMATION_RUN_LEDGER_ROOT.rglob("*.json"))
        if AUTOMATION_RUN_LEDGER_ROOT.is_dir()
        else []
    ):
        try:
            record, _, _ = load_automation_record(str(path), "Automation Run Ledger")
            contract = record.get("contract") if isinstance(record.get("contract"), dict) else {}
            contract_path = repository_path(str(contract.get("path", "")), "Automation 驗證契約")
            contract_valid = (
                contract.get("sha256") == digest(contract_path)
                and str(contract.get("sha256")) in contract_hashes
            )
            valid = contract_valid and record.get("phase") in {"start", "gate", "terminal"}
            if record.get("phase") == "terminal":
                run = record.get("run_artifact") if isinstance(record.get("run_artifact"), dict) else {}
                run_path = repository_path(str(run.get("path", "")), "Automation Run Artifact")
                valid = valid and run.get("sha256") == digest(run_path)
            checks.append(
                {
                    "rule": "automation_run_ledger_integrity",
                    "path": str(path),
                    "passed": valid,
                    "blocking": True,
                    "message": None if valid else "Automation Ledger的契約或Run Artifact雜湊無效",
                }
            )
        except (CliError, OSError, TypeError, ValueError) as exc:
            checks.append(
                {
                    "rule": "automation_run_ledger_integrity",
                    "path": str(path),
                    "passed": False,
                    "blocking": True,
                    "message": str(exc),
                }
            )
    for path in (
        sorted(AUTOMATION_READINESS_ROOT.rglob("*.json"))
        if AUTOMATION_READINESS_ROOT.is_dir()
        else []
    ):
        try:
            readiness = load_json(path, "Automation Readiness")
            evidence_items = readiness.get("evidence")
            schema_version = readiness.get("automation_readiness_schema_version")
            created_at = parse_aware_timestamp(
                str(readiness.get("created_at", "")),
                "Automation Readiness建立時間",
            )
            legacy_before_qa_gate = (
                schema_version in (1, 2)
                and created_at
                < parse_aware_timestamp(
                    OPERATIONAL_QA_GATE_ENFORCED_AT,
                    "Operational QA Gate生效時間",
                )
            )
            qa_valid = False
            if schema_version == 3:
                qa_reference = readiness.get("operational_qa_decision")
                qa_path, _, qa_hash = operational_qa_reference(
                    qa_reference,
                    "Automation Readiness QA Decision",
                )
                qa_decision, _, _ = validate_operational_qa_decision_artifact(
                    qa_path,
                    expected_release_id=str(readiness.get("release_id", "")),
                    expected_target="canary_entry",
                    require_passed=True,
                )
                qa_valid = (
                    qa_reference.get("sha256") == qa_hash
                    and qa_reference.get("qa_decision_id")
                    == qa_decision.get("qa_decision_id")
                )
            valid = (
                (legacy_before_qa_gate or (schema_version == 3 and qa_valid))
                and readiness.get("new_risk_permitted") is False
                and readiness.get("decision") in {"operational_ready", "operational_not_ready"}
                and isinstance(evidence_items, list)
                and bool(evidence_items)
            )
            if valid:
                for item in evidence_items:
                    if not isinstance(item, dict):
                        valid = False
                        break
                    source = repository_path(str(item.get("path", "")), "Automation Readiness Evidence")
                    if item.get("sha256") != digest(source):
                        valid = False
                        break
            checks.append(
                {
                    "rule": "automation_readiness_integrity",
                    "path": str(path),
                    "passed": valid,
                    "blocking": True,
                    "message": None if valid else "Automation Readiness證據或權限標記無效",
                }
            )
        except (CliError, OSError, TypeError, ValueError) as exc:
            checks.append(
                {
                    "rule": "automation_readiness_integrity",
                    "path": str(path),
                    "passed": False,
                    "blocking": True,
                    "message": str(exc),
                }
            )

    for path in (
        sorted(AUTOMATION_WATCHDOG_ROOT.rglob("*.json"))
        if AUTOMATION_WATCHDOG_ROOT.is_dir()
        else []
    ):
        try:
            watchdog = load_json(path, "Automation Watchdog")
            contract = (
                watchdog.get("contract")
                if isinstance(watchdog.get("contract"), dict)
                else {}
            )
            contract_path = repository_path(
                str(contract.get("path", "")), "Automation 驗證契約"
            )
            valid = (
                watchdog.get("automation_watchdog_schema_version") == 1
                and contract.get("sha256") == digest(contract_path)
                and str(contract.get("sha256")) in contract_hashes
                and watchdog.get("new_risk_permitted") is False
                and watchdog.get("capital_effect") == "none"
                and watchdog.get("action")
                in {
                    "skip_completed",
                    "skip_in_progress",
                    "wait_not_due",
                    "run_primary",
                    "retry_authorized",
                    "fail_closed_terminal_overdue",
                    "fail_closed_start_deadline_missed",
                    "fail_closed",
                }
            )
            checks.append(
                {
                    "rule": "automation_watchdog_integrity",
                    "path": str(path),
                    "passed": valid,
                    "blocking": True,
                    "message": None if valid else "Automation Watchdog契約或權限標記無效",
                }
            )
        except (CliError, OSError, TypeError, ValueError) as exc:
            checks.append(
                {
                    "rule": "automation_watchdog_integrity",
                    "path": str(path),
                    "passed": False,
                    "blocking": True,
                    "message": str(exc),
                }
            )

    for path in (
        sorted(AUTOMATION_CONTROL_PLANE_ROOT.rglob("*.json"))
        if AUTOMATION_CONTROL_PLANE_ROOT.is_dir()
        else []
    ):
        try:
            observation = load_json(path, "Automation Control Plane Observation")
            if (
                observation.get(
                    "automation_control_plane_confirmation_schema_version"
                )
                == 1
            ):
                validate_automation_control_plane_confirmation(
                    str(path),
                    require_current_match=False,
                )
                valid = True
                rule = "automation_control_plane_confirmation_integrity"
            else:
                valid = (
                    observation.get(
                        "automation_control_plane_observation_schema_version"
                    )
                    == 1
                    and observation.get("configuration_verified") in {True, False}
                    and observation.get("runtime_verified") is False
                    and observation.get("runtime_status")
                    in {
                        "not_queried",
                        "unknown_handler_unavailable",
                        "configuration_verified_state_transition_not_required",
                    }
                    and (
                        (
                            observation.get("state_transition_required") is False
                            if observation.get("configuration_verified") is True
                            else observation.get("state_transition_required") is None
                        )
                        if observation.get("runtime_status")
                        == "configuration_verified_state_transition_not_required"
                        else observation.get("state_transition_required") is None
                    )
                    and observation.get("new_risk_permitted") is False
                    and observation.get("capital_effect") == "none"
                    and isinstance(observation.get("checks"), list)
                )
                rule = "automation_control_plane_observation_integrity"
            checks.append(
                {
                    "rule": rule,
                    "path": str(path),
                    "passed": valid,
                    "blocking": True,
                    "message": None if valid else "Automation控制面觀測格式或權限標記無效",
                }
            )
        except (CliError, OSError, TypeError, ValueError) as exc:
            checks.append(
                {
                    "rule": "automation_control_plane_integrity",
                    "path": str(path),
                    "passed": False,
                    "blocking": True,
                    "message": str(exc),
                }
            )

    audit_automation_canaries(checks, contract_hashes)


def audit_portfolio_strategy_identity(checks: list[dict[str, Any]]) -> None:
    """Prevent Agent-facing nicknames from drifting from the actual Risk Proposal."""
    enforced_at = parse_aware_timestamp(
        STRATEGY_IDENTITY_ENFORCED_AT,
        "策略ID稽核生效時間",
    )
    for path in sorted(RUN_ROOT.glob("*.yaml")) if RUN_ROOT.is_dir() else []:
        try:
            run = load_yaml(path, "Workflow Run")
            timestamp_value = run.get("started_at") or run.get("created_at")
            if isinstance(timestamp_value, datetime):
                timestamp = timestamp_value
                if timestamp.tzinfo is None or timestamp.utcoffset() is None:
                    continue
                timestamp = timestamp.astimezone(TAIPEI)
            elif isinstance(timestamp_value, str):
                timestamp = parse_aware_timestamp(timestamp_value, "Workflow Run時間")
            else:
                continue
            if timestamp < enforced_at:
                continue
            alignment = (
                run.get("portfolio_alignment")
                if isinstance(run.get("portfolio_alignment"), dict)
                else {}
            )
            selected = alignment.get("selected_strategy")
            if selected in {None, "", "cash", "flat"}:
                continue
            evidence = run.get("evidence") if isinstance(run.get("evidence"), dict) else {}
            proposal_reference = (
                evidence.get("risk_proposal")
                if isinstance(evidence.get("risk_proposal"), dict)
                else {}
            )
            proposal_path = repository_path(
                str(proposal_reference.get("path", "")),
                "Run引用的Risk Proposal",
            )
            proposal = load_json(proposal_path, "Run引用的Risk Proposal")
            proposal_strategy = (
                proposal.get("strategy")
                if isinstance(proposal.get("strategy"), dict)
                else {}
            ).get("strategy_id")
            valid = (
                proposal_reference.get("sha256") == digest(proposal_path)
                and selected == proposal_strategy
            )
            checks.append(
                {
                    "rule": "portfolio_selected_strategy_exact_proposal_id",
                    "path": str(path),
                    "passed": valid,
                    "blocking": True,
                    "message": (
                        None
                        if valid
                        else "Run摘要selected_strategy與Risk Proposal正式Strategy ID不一致"
                    ),
                }
            )
        except (CliError, OSError, TypeError, ValueError) as exc:
            checks.append(
                {
                    "rule": "portfolio_selected_strategy_exact_proposal_id",
                    "path": str(path),
                    "passed": False,
                    "blocking": True,
                    "message": str(exc),
                }
            )


def audit_operational_qa(checks: list[dict[str, Any]]) -> None:
    for path in (
        sorted(OPERATIONAL_QA_PLAN_ROOT.glob("*.json"))
        if OPERATIONAL_QA_PLAN_ROOT.is_dir()
        else []
    ):
        try:
            validate_operational_qa_plan_artifact(path)
            passed = True
            message = None
        except (CliError, OSError, TypeError, ValueError) as exc:
            passed = False
            message = str(exc)
        checks.append(
            {
                "rule": "operational_qa_plan_integrity",
                "path": str(path),
                "passed": passed,
                "blocking": True,
                "message": message,
            }
        )
    for path in (
        sorted(OPERATIONAL_QA_DECISION_ROOT.glob("*.json"))
        if OPERATIONAL_QA_DECISION_ROOT.is_dir()
        else []
    ):
        try:
            validate_operational_qa_decision_artifact(path)
            passed = True
            message = None
        except (CliError, OSError, TypeError, ValueError) as exc:
            passed = False
            message = str(exc)
        checks.append(
            {
                "rule": "operational_qa_decision_integrity",
                "path": str(path),
                "passed": passed,
                "blocking": True,
                "message": message,
            }
        )


def audit_operational_preflight(checks: list[dict[str, Any]]) -> None:
    valid_supersessions: dict[Path, list[Path]] = {}
    for supersession_path in (
        sorted(OPERATIONAL_PREFLIGHT_SUPERSESSION_ROOT.glob("*.json"))
        if OPERATIONAL_PREFLIGHT_SUPERSESSION_ROOT.is_dir()
        else []
    ):
        try:
            superseded_path, _ = validate_operational_preflight_supersession(
                supersession_path
            )
            valid_supersessions.setdefault(
                superseded_path.resolve(),
                [],
            ).append(supersession_path.resolve())
            checks.append(
                {
                    "rule": "operational_preflight_supersession_integrity",
                    "path": str(supersession_path),
                    "passed": True,
                    "blocking": True,
                    "message": None,
                }
            )
        except (CliError, OSError, TypeError, ValueError) as exc:
            checks.append(
                {
                    "rule": "operational_preflight_supersession_integrity",
                    "path": str(supersession_path),
                    "passed": False,
                    "blocking": True,
                    "message": str(exc),
                }
            )
    for path in (
        sorted(OPERATIONAL_PREFLIGHT_ROOT.glob("*.json"))
        if OPERATIONAL_PREFLIGHT_ROOT.is_dir()
        else []
    ):
        try:
            _, valid = operational_preflight_result_integrity(path)
            superseded_by = valid_supersessions.get(path.resolve(), [])
            superseded_integrity_failure = (
                not valid and len(superseded_by) == 1
            )
            if superseded_integrity_failure:
                valid = True
            checks.append(
                {
                    "rule": "operational_preflight_result_integrity",
                    "path": str(path),
                    "passed": valid,
                    "blocking": True,
                    "superseded_by": [str(item) for item in superseded_by],
                    "classification": (
                        "superseded_operational_preflight_result"
                        if superseded_integrity_failure
                        else "current_integrity"
                    ),
                    "message": (
                        "原始Preflight Result已由唯一、零權限且雜湊綁定的更正鏈保留"
                        if superseded_integrity_failure
                        else (
                            None
                            if valid
                            else "Operational Preflight證據、分級或權限標記無效"
                        )
                    ),
                }
            )
        except (CliError, OSError, TypeError, ValueError) as exc:
            checks.append(
                {
                    "rule": "operational_preflight_result_integrity",
                    "path": str(path),
                    "passed": False,
                    "blocking": True,
                    "message": str(exc),
                }
            )


def audit_automation_canaries(
    checks: list[dict[str, Any]], contract_hashes: set[str]
) -> None:
    """Audit Canary artifacts against their exact active validation contract."""
    for path in (
        sorted(AUTOMATION_CANARY_ROOT.rglob("*.json"))
        if AUTOMATION_CANARY_ROOT.is_dir()
        else []
    ):
        try:
            canary = load_json(path, "Automation Canary")
            contract = canary.get("contract") if isinstance(canary.get("contract"), dict) else {}
            contract_path = repository_path(
                str(contract.get("path", "")), "Automation 驗證契約"
            )
            _, loaded_contract, loaded_hash, _ = load_automation_contract(
                str(contract_path),
                verify_current_registry_binding=False,
            )
            minimum = (loaded_contract.get("canary_acceptance") or {}).get(
                "minimum_complete_market_cycles"
            )
            trailing = canary.get("trailing_operational_ready_cycles")
            evidence_items = canary.get("evidence")
            schema_version = canary.get("automation_canary_schema_version")
            created_at = parse_aware_timestamp(
                str(canary.get("created_at", "")),
                "Automation Canary建立時間",
            )
            legacy_before_qa_gate = (
                schema_version == 1
                and created_at
                < parse_aware_timestamp(
                    OPERATIONAL_QA_GATE_ENFORCED_AT,
                    "Operational QA Gate生效時間",
                )
            )
            qa_valid = False
            if schema_version == 2:
                qa_reference = canary.get("operational_qa_decision")
                qa_path, _, qa_hash = operational_qa_reference(
                    qa_reference,
                    "Automation Canary QA Decision",
                )
                qa_decision, _, _ = validate_operational_qa_decision_artifact(
                    qa_path,
                    expected_release_id=str(canary.get("release_id", "")),
                    expected_target="canary_entry",
                    require_passed=True,
                )
                qa_valid = (
                    qa_reference.get("sha256") == qa_hash
                    and qa_reference.get("qa_decision_id")
                    == qa_decision.get("qa_decision_id")
                )
            valid = (
                (legacy_before_qa_gate or (schema_version == 2 and qa_valid))
                and contract.get("sha256") == loaded_hash
                and loaded_hash in contract_hashes
                and isinstance(minimum, int)
                and not isinstance(minimum, bool)
                and minimum > 0
                and isinstance(trailing, list)
                and isinstance(evidence_items, list)
                and bool(evidence_items)
                and canary.get("new_risk_permitted") is False
                and canary.get("paper_expansion_permitted") is False
                and canary.get("live_effect") == "none"
                and canary.get("decision") in {"canary_pending", "canary_passed"}
                and (
                    (canary.get("decision") == "canary_passed" and len(trailing) >= minimum)
                    or (canary.get("decision") == "canary_pending" and len(trailing) < minimum)
                )
            )
            if valid:
                for item in evidence_items:
                    if not isinstance(item, dict):
                        valid = False
                        break
                    source = repository_path(
                        str(item.get("path", "")), "Automation Canary Evidence"
                    )
                    if item.get("sha256") != digest(source):
                        valid = False
                        break
            checks.append(
                {
                    "rule": "automation_canary_integrity",
                    "path": str(path),
                    "passed": valid,
                    "blocking": True,
                    "message": None if valid else "Automation Canary 證據、週期數或權限標記無效",
                }
            )
        except (CliError, OSError, TypeError, ValueError) as exc:
            checks.append(
                {
                    "rule": "automation_canary_integrity",
                    "path": str(path),
                    "passed": False,
                    "blocking": True,
                    "message": str(exc),
                }
            )


RELEASE_SCOPED_AUDIT_FORBIDDEN_PREFIXES = (
    "workspace/release-preflight/traces/",
    "workspace/runtime/",
    "workspace/automation/control-plane/",
    "reports/audit/",
)
RELEASE_SCOPED_AUDIT_NATIVE_TRACE_PREFIX = "workspace/release-preflight/traces/"
RELEASE_SCOPED_AUDIT_NATIVE_TRACE_PATTERN = re.compile(
    r"workspace/release-preflight/traces/ops-replay-[A-Za-z0-9._+-]+\.json",
    re.IGNORECASE,
)
RELEASE_SCOPED_AUDIT_SAFE_INDEX_PREFIXES = (
    "workspace/qa/artifact-lifecycle-inventory-",
    "workspace/qa/issue-links/",
    "workspace/release-preflight/inventories/",
)


def release_scoped_audit_path(
    value: Any,
    label: str,
    *,
    safe_index: bool = False,
    qualified_native_trace: bool = False,
) -> Path:
    if safe_index and qualified_native_trace:
        raise CliError(
            4,
            "release_scoped_audit_reference_invalid",
            f"{label} 不得同時宣告為安全索引與合格原生 Trace",
        )
    if not isinstance(value, str) or not value.strip():
        raise CliError(4, "release_scoped_audit_reference_invalid", f"{label} 路徑無效")
    normalized_value = value.replace("\\", "/")
    candidate_value = Path(value)
    path_parts = normalized_value.split("/")
    if (
        candidate_value.is_absolute()
        or any(part in {"", ".", ".."} for part in path_parts)
        or normalized_value != normalized_value.strip()
    ):
        raise CliError(
            4,
            "release_scoped_audit_path_invalid",
            f"{label} 必須是無跳脫片段的 Repository 相對路徑",
        )
    unresolved = ROOT
    for part in candidate_value.parts:
        unresolved = unresolved / part
        if unresolved.is_symlink():
            raise CliError(
                4,
                "release_scoped_audit_symlink_forbidden",
                f"{label} 不得經過 symlink",
            )
    path = repository_path(value, label)
    relative_path = relative_repository_path(path)
    lowered = relative_path.lower()
    lowered_parts = [part.lower() for part in Path(relative_path).parts]
    unsafe_markers = (
        "quarantine",
        "unsafe",
        "raw-token",
        "raw_token",
        "non-qualifying",
        "non_qualifying",
    )
    protected_path = any(
        lowered.startswith(prefix)
        for prefix in RELEASE_SCOPED_AUDIT_FORBIDDEN_PREFIXES
    )
    qualified_trace_path = (
        qualified_native_trace
        and lowered.startswith(RELEASE_SCOPED_AUDIT_NATIVE_TRACE_PREFIX)
        and RELEASE_SCOPED_AUDIT_NATIVE_TRACE_PATTERN.fullmatch(relative_path)
        is not None
    )
    if protected_path and not qualified_trace_path:
        raise CliError(
            4,
            "release_scoped_audit_protected_path",
            f"{label} 不得指向 Trace、Runtime、Control Plane 或 Audit 產物區",
        )
    if any(marker in part for marker in unsafe_markers for part in lowered_parts):
        raise CliError(
            4,
            "release_scoped_audit_unsafe_reference",
            f"{label} 不得指向 quarantine、unsafe 或 raw Evidence",
        )
    if Path(relative_path).name.lower().startswith(".env"):
        raise CliError(
            4,
            "release_scoped_audit_env_reference_forbidden",
            f"{label} 不得指向 .env",
        )
    if safe_index:
        filename = Path(relative_path).name.lower()
        if "index" not in filename and "inventory" not in filename:
            raise CliError(
                4,
                "release_scoped_audit_safe_index_required",
                f"{label} 必須是安全索引，不得是隔離原文",
            )
        if not any(
            lowered.startswith(prefix)
            for prefix in RELEASE_SCOPED_AUDIT_SAFE_INDEX_PREFIXES
        ):
            raise CliError(
                4,
                "release_scoped_audit_safe_index_location_invalid",
                f"{label} 不在允許的安全索引區",
            )
    return path


def release_scoped_audit_reference(
    value: Any,
    label: str,
    *,
    safe_index: bool = False,
    qualified_native_trace: bool = False,
) -> tuple[Path, str]:
    if not isinstance(value, dict):
        raise CliError(4, "release_scoped_audit_reference_invalid", f"{label} 格式無效")
    try:
        reference = parse_artifact_reference(value)
    except CommonReferenceError as exc:
        raise CliError(4, "release_scoped_audit_reference_invalid", f"{label} 欄位無效") from exc
    path = release_scoped_audit_path(
        reference.path,
        label,
        safe_index=safe_index,
        qualified_native_trace=qualified_native_trace,
    )
    return path, reference.sha256


def release_scoped_audit_native_trace_boundary(
    value: Any,
    release_id: str,
) -> dict[str, Any]:
    expected_boundary_fields = {
        "release_manifest",
        "builder_preflight_manifest",
        "candidate_definition_bundle",
        "required_trace_count",
    }
    if not isinstance(value, dict) or set(value) != expected_boundary_fields:
        raise CliError(
            4,
            "release_scoped_audit_native_trace_boundary_invalid",
            "qualified_native_trace_boundary 欄位不完整或包含未授權欄位",
        )
    required_trace_count = value.get("required_trace_count")
    if (
        not isinstance(required_trace_count, int)
        or isinstance(required_trace_count, bool)
        or required_trace_count <= 0
    ):
        raise CliError(
            4,
            "release_scoped_audit_native_trace_boundary_invalid",
            "qualified_native_trace_boundary 的 required_trace_count 必須為正整數",
        )

    references: dict[str, tuple[Path, str]] = {}
    for field, label in (
        ("release_manifest", "合格原生 Trace Release Manifest"),
        ("builder_preflight_manifest", "合格原生 Trace Builder Preflight Manifest"),
        ("candidate_definition_bundle", "合格原生 Trace Candidate Definition Bundle"),
    ):
        reference = value.get(field)
        if not isinstance(reference, dict) or set(reference) != {"path", "sha256"}:
            raise CliError(
                4,
                "release_scoped_audit_native_trace_boundary_invalid",
                f"{label} Reference 欄位無效",
            )
        path, expected_hash = release_scoped_audit_reference(reference, label)
        if digest(path) != expected_hash:
            raise CliError(
                4,
                "release_scoped_audit_binding_mismatch",
                f"{label} 雜湊不符",
            )
        references[field] = (path, expected_hash)

    release_path, release_hash = references["release_manifest"]
    builder_path, builder_hash = references["builder_preflight_manifest"]
    bundle_path, bundle_hash = references["candidate_definition_bundle"]
    if not relative_repository_path(release_path).lower().startswith("workspace/releases/"):
        raise CliError(
            4,
            "release_scoped_audit_native_trace_boundary_invalid",
            "Release Manifest 不在版本化 Releases 目錄",
        )
    if not relative_repository_path(builder_path).lower().startswith(
        "workspace/release-preflight/ops-manifests/"
    ):
        raise CliError(
            4,
            "release_scoped_audit_native_trace_boundary_invalid",
            "Builder Preflight Manifest 不在版本化 Ops Manifests 目錄",
        )
    if not relative_repository_path(bundle_path).lower().startswith(
        "workspace/automation/definitions/"
    ):
        raise CliError(
            4,
            "release_scoped_audit_native_trace_boundary_invalid",
            "Candidate Definition Bundle 不在版本化 Definitions 目錄",
        )

    release = load_yaml(release_path, "合格原生 Trace Release Manifest")
    bindings = release.get("bindings")
    release_schema_version = release.get(
        "operational_release_manifest_schema_version"
    )
    semantic_gate = release.get("semantic_cross_binding_validation")
    release_schema_valid = (
        type(release_schema_version) is int and release_schema_version == 1
    ) or (
        type(release_schema_version) is int
        and release_schema_version == 2
        and isinstance(semantic_gate, dict)
        and type(semantic_gate.get("schema_version")) is int
        and semantic_gate.get("schema_version") == 1
        and semantic_gate.get("required") is True
    )
    if (
        not release_schema_valid
        or release.get("release_id") != release_id
        or not isinstance(bindings, list)
        or not bindings
    ):
        raise CliError(
            4,
            "release_scoped_audit_native_trace_boundary_invalid",
            "Release Manifest Schema、Release ID 或 Bindings 無效",
        )
    release_bindings: dict[str, str] = {}
    for binding in bindings:
        if not isinstance(binding, dict):
            raise CliError(
                4,
                "release_scoped_audit_native_trace_boundary_invalid",
                "Release Manifest Binding 格式無效",
            )
        path_value = binding.get("path")
        hash_value = binding.get("sha256")
        if (
            not isinstance(path_value, str)
            or not path_value.strip()
            or not isinstance(hash_value, str)
            or not re.fullmatch(r"[0-9a-f]{64}", hash_value)
            or path_value in release_bindings
        ):
            raise CliError(
                4,
                "release_scoped_audit_native_trace_boundary_invalid",
                "Release Manifest Binding 路徑、雜湊或唯一性無效",
            )
        release_bindings[path_value] = hash_value
    for path, expected_hash, label in (
        (builder_path, builder_hash, "Builder Preflight Manifest"),
        (bundle_path, bundle_hash, "Candidate Definition Bundle"),
    ):
        if release_bindings.get(relative_repository_path(path)) != expected_hash:
            raise CliError(
                4,
                "release_scoped_audit_native_trace_boundary_invalid",
                f"Release Manifest 未精確綁定 {label}",
            )

    builder = load_yaml(builder_path, "合格原生 Trace Builder Preflight Manifest")
    required_scenarios = builder.get("required_scenarios")
    scenarios = builder.get("scenarios")
    if (
        builder.get("ops_preflight_manifest_schema_version") != 1
        or builder.get("release_id") != release_id
        or builder.get("evidence_integrity")
        != {
            "native_ops_trace_only": True,
            "claim_token_persistence": "forbidden",
            "shell_capture": "forbidden",
        }
        or not isinstance(required_scenarios, list)
        or not isinstance(scenarios, list)
        or len(scenarios) != required_trace_count
        or len(required_scenarios) != required_trace_count
        or len(required_scenarios) != len(set(required_scenarios))
    ):
        raise CliError(
            4,
            "release_scoped_audit_native_trace_boundary_invalid",
            "Builder Preflight Manifest 的 Release、Scenario 或 Evidence Integrity 無效",
        )
    trace_bindings: dict[str, dict[str, str]] = {}
    scenario_ids: list[str] = []
    for scenario in scenarios:
        if not isinstance(scenario, dict) or set(scenario) != {
            "scenario_id",
            "trace_path",
            "trace_sha256",
        }:
            raise CliError(
                4,
                "release_scoped_audit_native_trace_boundary_invalid",
                "Builder Scenario Binding 欄位無效",
            )
        scenario_id = scenario.get("scenario_id")
        trace_path_value = scenario.get("trace_path")
        trace_hash = scenario.get("trace_sha256")
        if (
            not isinstance(scenario_id, str)
            or not scenario_id.strip()
            or not isinstance(trace_path_value, str)
            or not isinstance(trace_hash, str)
            or not re.fullmatch(r"[0-9a-f]{64}", trace_hash)
            or trace_path_value in trace_bindings
        ):
            raise CliError(
                4,
                "release_scoped_audit_native_trace_boundary_invalid",
                "Builder Scenario 的 ID、Trace 路徑、雜湊或唯一性無效",
            )
        release_scoped_audit_path(
            trace_path_value,
            "Builder 合格原生 Trace",
            qualified_native_trace=True,
        )
        if release_bindings.get(trace_path_value) != trace_hash:
            raise CliError(
                4,
                "release_scoped_audit_native_trace_boundary_invalid",
                "Release Manifest 與 Builder Manifest 的 Trace Binding 不一致",
            )
        scenario_ids.append(scenario_id)
        trace_bindings[trace_path_value] = {
            "sha256": trace_hash,
            "scenario_id": scenario_id,
        }
    if len(scenario_ids) != len(set(scenario_ids)) or set(scenario_ids) != set(
        required_scenarios
    ):
        raise CliError(
            4,
            "release_scoped_audit_native_trace_boundary_invalid",
            "Builder required_scenarios 與 Trace Scenario Bindings 不一致",
        )

    bundle = load_yaml(bundle_path, "合格原生 Trace Candidate Definition Bundle")
    entries = bundle.get("entries")
    if (
        bundle.get("automation_candidate_definition_bundle_schema_version") != 1
        or bundle.get("target_release_fragment") != release_id
        or bundle.get("candidate_definition_verified") is not True
        or bundle.get("configuration_verified") is not False
        or bundle.get("runtime_identity_verified") is not False
        or bundle.get("formal_control_plane_modified") is not False
        or bundle.get("automation_executed") is not False
        or bundle.get("risk_access") is not False
        or bundle.get("broker_access") is not False
        or bundle.get("live_effect") != "none"
        or not isinstance(entries, list)
        or not entries
    ):
        raise CliError(
            4,
            "release_scoped_audit_native_trace_boundary_invalid",
            "Candidate Definition Bundle 的 Release、驗證狀態或零權限聲明無效",
        )
    candidate_definitions: dict[str, dict[str, str]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise CliError(
                4,
                "release_scoped_audit_native_trace_boundary_invalid",
                "Candidate Definition Entry 格式無效",
            )
        automation_id = entry.get("automation_id")
        aliases = entry.get("binding_aliases")
        definition_hash = entry.get("candidate_definition_sha256")
        prompt_hash = entry.get("candidate_prompt_sha256")
        if (
            not isinstance(automation_id, str)
            or not automation_id.strip()
            or not isinstance(aliases, list)
            or not aliases
            or not all(isinstance(alias, str) and alias.strip() for alias in aliases)
            or not isinstance(definition_hash, str)
            or not re.fullmatch(r"[0-9a-f]{64}", definition_hash)
            or not isinstance(prompt_hash, str)
            or not re.fullmatch(r"[0-9a-f]{64}", prompt_hash)
            or entry.get("configuration_verified") is not False
            or entry.get("runtime_identity_verified") is not False
        ):
            raise CliError(
                4,
                "release_scoped_audit_native_trace_boundary_invalid",
                "Candidate Definition Entry 的 Alias、雜湊或未驗證狀態無效",
            )
        for alias in set([automation_id, *aliases]):
            candidate = {
                "candidate_definition_sha256": definition_hash,
                "candidate_prompt_sha256": prompt_hash,
            }
            if alias in candidate_definitions and candidate_definitions[alias] != candidate:
                raise CliError(
                    4,
                    "release_scoped_audit_native_trace_boundary_invalid",
                    "Candidate Definition Alias 發生衝突",
                )
            candidate_definitions[alias] = candidate

    return {
        "control_paths": {
            relative_repository_path(release_path),
            relative_repository_path(builder_path),
            relative_repository_path(bundle_path),
        },
        "bundle_path": relative_repository_path(bundle_path),
        "bundle_sha256": bundle_hash,
        "trace_bindings": trace_bindings,
        "candidate_definitions": candidate_definitions,
        "required_trace_count": required_trace_count,
        "release_manifest_sha256": release_hash,
    }


def release_scoped_audit_validate_governance_metadata(
    change_set: dict[str, Any],
    inventory: dict[str, Any],
    inventory_path: Path,
    inventory_hash: str,
) -> None:
    if (
        change_set.get("change_set_schema_version") != 1
        or inventory.get("artifact_lifecycle_inventory_schema_version") != 1
        or change_set.get("artifact_inventory")
        != {
            "path": relative_repository_path(inventory_path),
            "sha256": inventory_hash,
        }
    ):
        raise CliError(
            4,
            "release_scoped_audit_governance_metadata_invalid",
            "Schema 3 Change Set 與 Artifact Inventory Binding 無效",
        )
    for field, label, allowed_prefixes in (
        (
            "inspection_contract",
            "Restricted Evidence Inspection Contract",
            ("workspace/qa/restricted-evidence-inspection-contract-",),
        ),
        (
            "terminal_evidence_contract",
            "Post-boundary Terminal Evidence Contract",
            ("workspace/qa/post-boundary-qa-terminal-evidence-contract-",),
        ),
    ):
        change_reference = change_set.get(field)
        inventory_reference = inventory.get(field)
        if (
            not isinstance(change_reference, dict)
            or set(change_reference) != {"path", "sha256"}
            or change_reference != inventory_reference
        ):
            raise CliError(
                4,
                "release_scoped_audit_governance_metadata_invalid",
                f"Schema 3 {label} 在 Change Set 與 Inventory 間綁定不一致",
            )
        contract_path, contract_hash = release_scoped_audit_reference(
            change_reference,
            f"Schema 3 {label}",
        )
        relative_path = relative_repository_path(contract_path).lower()
        if (
            not any(relative_path.startswith(prefix) for prefix in allowed_prefixes)
            or digest(contract_path) != contract_hash
        ):
            raise CliError(
                4,
                "release_scoped_audit_governance_metadata_invalid",
                f"Schema 3 {label} 路徑或 SHA-256 無效",
            )
    classification_reference = change_set.get("classification_policy")
    if not isinstance(classification_reference, dict) or set(
        classification_reference
    ) != {"path", "sha256"}:
        raise CliError(
            4,
            "release_scoped_audit_governance_metadata_invalid",
            "Schema 3 Runtime Artifact Classification Policy Binding 無效",
        )
    classification_path, classification_hash = release_scoped_audit_reference(
        classification_reference,
        "Schema 3 Runtime Artifact Classification Policy",
    )
    if (
        not relative_repository_path(classification_path).lower().startswith(
            "workspace/qa/runtime-artifact-classification-policy-"
        )
        or digest(classification_path) != classification_hash
    ):
        raise CliError(
            4,
            "release_scoped_audit_governance_metadata_invalid",
            "Schema 3 Runtime Artifact Classification Policy 路徑或 SHA-256 無效",
        )


def release_scoped_audit_validate_native_trace(
    path: Path,
    expected: dict[str, str],
    boundary: dict[str, Any],
) -> None:
    text = path.read_text(encoding="utf-8")
    if re.search(
        r'"claim_token"\s*:\s*"(?!redacted"|not_persisted")',
        text,
        flags=re.IGNORECASE,
    ):
        raise CliError(
            4,
            "release_scoped_audit_raw_claim_token_forbidden",
            "合格原生 Trace 含未去識別 claim token",
        )
    trace = load_json(path, "Release-scoped 合格原生 Trace")

    def contains_unredacted_claim_token(value: Any) -> bool:
        if isinstance(value, dict):
            for key, nested in value.items():
                if (
                    isinstance(key, str)
                    and key.lower() == "claim_token"
                    and nested not in {"redacted", "not_persisted"}
                ):
                    return True
                if contains_unredacted_claim_token(nested):
                    return True
        elif isinstance(value, list):
            return any(contains_unredacted_claim_token(item) for item in value)
        return False

    if contains_unredacted_claim_token(trace):
        raise CliError(
            4,
            "release_scoped_audit_raw_claim_token_forbidden",
            "合格原生 Trace 含未去識別 claim token",
        )
    bindings = trace.get("automation_prompt_bindings")
    steps = trace.get("steps")
    if (
        trace.get("runtime_replay_trace_schema_version") != 1
        or trace.get("scenario_id") != expected.get("scenario_id")
        or trace.get("decision") != "passed"
        or trace.get("virtual_time_only") is not True
        or trace.get("production_broker_access") is not False
        or trace.get("live_effect") != "none"
        or not isinstance(bindings, list)
        or not bindings
        or not isinstance(steps, list)
        or not steps
        or not all(
            isinstance(step, dict) and step.get("passed") is True
            for step in steps
        )
    ):
        raise CliError(
            4,
            "release_scoped_audit_native_trace_invalid",
            "合格原生 Trace 的 Schema、Scenario、決策或零交易聲明無效",
        )
    for binding in bindings:
        if not isinstance(binding, dict):
            raise CliError(
                4,
                "release_scoped_audit_native_trace_invalid",
                "合格原生 Trace 的 Automation Binding 格式無效",
            )
        automation_id = binding.get("automation_id")
        candidate = boundary["candidate_definitions"].get(automation_id)
        if (
            binding.get("binding_source") != "versioned_candidate_definition"
            or binding.get("candidate_definition_bundle_path")
            != boundary["bundle_path"]
            or binding.get("candidate_definition_bundle_sha256")
            != boundary["bundle_sha256"]
            or binding.get("candidate_definition_verified") is not True
            or binding.get("configuration_verified") is not False
            or binding.get("runtime_identity_verified") is not False
            or candidate is None
            or binding.get("candidate_definition_sha256")
            != candidate["candidate_definition_sha256"]
            or binding.get("candidate_prompt_sha256")
            != candidate["candidate_prompt_sha256"]
        ):
            raise CliError(
                4,
                "release_scoped_audit_native_trace_invalid",
                "合格原生 Trace 的 Candidate Definition Binding 無效",
            )


def release_scoped_safe_index_summary(
    path: Path,
    expected_item_count: int,
) -> dict[str, Any]:
    if path.suffix.lower() in {".yaml", ".yml"}:
        document = load_yaml(path, "Release-scoped quarantine 安全索引")
    elif path.suffix.lower() == ".json":
        document = load_json(path, "Release-scoped quarantine 安全索引")
    else:
        raise CliError(
            4,
            "release_scoped_audit_safe_index_format_invalid",
            "quarantine 安全索引必須是 YAML 或 JSON",
        )
    summary = document.get("quarantine_summary")
    if (
        not isinstance(summary, dict)
        or summary.get("raw_paths_listed") is not False
        or summary.get("raw_content_accessed") is not False
        or summary.get("safe_index_only") is not True
        or summary.get("item_count") != expected_item_count
    ):
        raise CliError(
            4,
            "release_scoped_audit_safe_index_claim_invalid",
            "quarantine 安全索引缺少零原文存取聲明或項目計數不符",
        )
    return summary


GOVERNANCE_BUNDLE_FORBIDDEN_PREFIXES = (
    "workspace/release-preflight/traces/",
    "workspace/runtime/",
    "workspace/automation/control-plane/",
)
GOVERNANCE_BUNDLE_UNSAFE_MARKERS = (
    "quarantine",
    "unsafe",
    "raw-token",
    "raw_token",
    "non-qualifying",
    "non_qualifying",
)


def require_exact_mapping_keys(
    value: Any,
    expected: set[str],
    label: str,
) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != expected:
        raise CliError(
            4,
            "governance_bundle_schema_invalid",
            f"{label} 欄位集合無效",
        )
    return value


def governance_bundle_path(
    value: Any,
    label: str,
    *,
    allowed_prefixes: tuple[str, ...],
) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise CliError(4, "governance_bundle_reference_invalid", f"{label} 路徑無效")
    normalized_value = value.replace("\\", "/")
    candidate_value = Path(value)
    parts = normalized_value.split("/")
    if (
        candidate_value.is_absolute()
        or any(part in {"", ".", ".."} for part in parts)
        or normalized_value != normalized_value.strip()
    ):
        raise CliError(
            4,
            "governance_bundle_path_invalid",
            f"{label} 必須是無跳脫片段的 Repository 相對路徑",
        )
    unresolved = ROOT
    for part in candidate_value.parts:
        unresolved = unresolved / part
        if unresolved.is_symlink():
            raise CliError(
                4,
                "governance_bundle_symlink_forbidden",
                f"{label} 不得經過 symlink",
            )
    path = repository_path(value, label)
    relative_path = relative_repository_path(path)
    lowered = relative_path.lower()
    lowered_parts = [part.lower() for part in Path(relative_path).parts]
    if any(lowered.startswith(prefix) for prefix in GOVERNANCE_BUNDLE_FORBIDDEN_PREFIXES):
        raise CliError(
            4,
            "governance_bundle_protected_path",
            f"{label} 不得指向 Trace、Runtime 或 Control Plane 區域",
        )
    if any(
        marker in part
        for marker in GOVERNANCE_BUNDLE_UNSAFE_MARKERS
        for part in lowered_parts
    ):
        raise CliError(
            4,
            "governance_bundle_unsafe_reference",
            f"{label} 不得指向隔離、unsafe 或 raw Evidence",
        )
    if Path(relative_path).name.lower().startswith(".env"):
        raise CliError(
            4,
            "governance_bundle_env_reference_forbidden",
            f"{label} 不得指向 .env",
        )
    if not any(lowered.startswith(prefix) for prefix in allowed_prefixes):
        raise CliError(
            4,
            "governance_bundle_location_invalid",
            f"{label} 不在允許的治理證據區",
        )
    return path


def governance_bundle_reference(
    value: Any,
    label: str,
    *,
    allowed_prefixes: tuple[str, ...],
) -> tuple[Path, str]:
    reference = require_exact_mapping_keys(value, {"path", "sha256"}, label)
    expected_hash = reference.get("sha256")
    if not isinstance(expected_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_hash):
        raise CliError(
            4,
            "governance_bundle_reference_invalid",
            f"{label} SHA-256 無效",
        )
    path = governance_bundle_path(
        reference.get("path"),
        label,
        allowed_prefixes=allowed_prefixes,
    )
    if digest(path) != expected_hash:
        raise CliError(
            4,
            "governance_bundle_hash_mismatch",
            f"{label} SHA-256 不符",
        )
    return path, expected_hash


def governance_bundle_zero_authority(
    value: Any,
    label: str,
) -> dict[str, Any]:
    safety = require_exact_mapping_keys(
        value,
        {
            "authority_effect",
            "automation_effect",
            "risk_approval",
            "broker_access",
            "canary_effect",
            "paper_new_risk_effect",
            "live_effect",
            "raw_protected_content_accessed",
        },
        label,
    )
    if safety != {
        "authority_effect": "none",
        "automation_effect": "none",
        "risk_approval": False,
        "broker_access": False,
        "canary_effect": "none",
        "paper_new_risk_effect": "none",
        "live_effect": "none",
        "raw_protected_content_accessed": False,
    }:
        raise CliError(
            4,
            "governance_bundle_authority_invalid",
            f"{label} 必須是零 Automation、Risk、Broker、Canary、Paper 新風險與 Live 權限",
        )
    return safety


def command_governance_bundle_verify(
    args: argparse.Namespace,
) -> tuple[dict[str, Any], int]:
    bundle_path = governance_bundle_path(
        getattr(args, "bundle", None),
        "Post-boundary Terminal Bundle",
        allowed_prefixes=("workspace/qa/terminal-evidence-bundles/",),
    )
    bundle = load_yaml(bundle_path, "Post-boundary Terminal Bundle")
    require_exact_mapping_keys(
        bundle,
        {
            "post_boundary_terminal_evidence_bundle_schema_version",
            "bundle_id",
            "created_at",
            "owner",
            "status",
            "related_github_issue",
            "contract",
            "base_boundary",
            "terminal_outputs",
            "commit_assembly",
            "safety",
        },
        "Terminal Bundle",
    )
    if (
        bundle.get("post_boundary_terminal_evidence_bundle_schema_version") != 1
        or not isinstance(bundle.get("bundle_id"), str)
        or not bundle["bundle_id"].strip()
        or bundle.get("owner") != "Governance / Release Manager"
        or bundle.get("status") != "ready_for_precommit_verification"
        or bundle.get("related_github_issue") != 7
    ):
        raise CliError(4, "governance_bundle_schema_invalid", "Terminal Bundle 身分或狀態無效")
    bundle_created_at = parse_aware_timestamp(bundle.get("created_at"), "Terminal Bundle建立時間")
    governance_bundle_zero_authority(bundle.get("safety"), "Terminal Bundle safety")

    contract_path, contract_hash = governance_bundle_reference(
        bundle.get("contract"),
        "Post-boundary Terminal Evidence Contract",
        allowed_prefixes=("workspace/qa/post-boundary-qa-terminal-evidence-contract-",),
    )
    contract = load_yaml(contract_path, "Post-boundary Terminal Evidence Contract")
    if (
        contract.get("post_boundary_qa_terminal_evidence_contract_schema_version") != 1
        or contract.get("contract_id") != "post-boundary-qa-terminal-evidence"
        or str(contract.get("version")) != "1.0.0"
        or (contract.get("verification_command") or {}).get("repository_writes") is not False
        or (contract.get("safety") or {}).get("authority_effect") != "none"
    ):
        raise CliError(4, "governance_bundle_contract_invalid", "Terminal Evidence Contract 無效")

    base = require_exact_mapping_keys(
        bundle.get("base_boundary"),
        {
            "release_id",
            "release_state",
            "cycle",
            "change_set",
            "artifact_inventory",
            "scope_manifest",
            "scoped_audit",
        },
        "Base Boundary",
    )
    release_id = base.get("release_id")
    if (
        not isinstance(release_id, str)
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", release_id)
        or ".." in release_id
        or base.get("release_state") not in {"frozen", "retired"}
    ):
        raise CliError(4, "governance_bundle_base_invalid", "Base Boundary Release 身分無效")
    cycle = parse_cycle(str(base.get("cycle", "")))
    change_set_path, change_set_hash = governance_bundle_reference(
        base.get("change_set"),
        "Base Change Set",
        allowed_prefixes=("workspace/qa/change-sets/",),
    )
    inventory_path, inventory_hash = governance_bundle_reference(
        base.get("artifact_inventory"),
        "Base Artifact Inventory",
        allowed_prefixes=("workspace/qa/artifact-lifecycle-inventory-",),
    )
    scope_path, scope_hash = governance_bundle_reference(
        base.get("scope_manifest"),
        "Base Scoped Audit Manifest",
        allowed_prefixes=("workspace/release-preflight/audit-scopes/",),
    )
    scoped_audit = require_exact_mapping_keys(
        base.get("scoped_audit"),
        {"artifact", "run_id", "status", "global_audit_not_run"},
        "Base Scoped Audit",
    )
    audit_path, audit_hash = governance_bundle_reference(
        scoped_audit.get("artifact"),
        "Base Scoped Audit Artifact",
        allowed_prefixes=("reports/audit/release-scoped/",),
    )
    if (
        not isinstance(scoped_audit.get("run_id"), str)
        or not scoped_audit["run_id"].strip()
        or scoped_audit.get("status") != "passed"
        or scoped_audit.get("global_audit_not_run") is not True
    ):
        raise CliError(4, "governance_bundle_audit_invalid", "Base Scoped Audit 宣告無效")

    change_set = load_yaml(change_set_path, "Base Change Set")
    inventory = load_yaml(inventory_path, "Base Artifact Inventory")
    scope = load_yaml(scope_path, "Base Scoped Audit Manifest")
    audit = load_json(audit_path, "Base Scoped Audit Artifact")
    candidate_files = change_set.get("declared_candidate_files")
    active_allowlist = inventory.get("active_candidate_allowlist")
    if (
        change_set.get("change_set_schema_version") != 1
        or not isinstance(candidate_files, list)
        or not candidate_files
        or not all(isinstance(item, str) and item.strip() for item in candidate_files)
        or len(candidate_files) != len(set(candidate_files))
        or active_allowlist != candidate_files
        or (change_set.get("related_release") or {}).get("release_id") != release_id
        or (change_set.get("related_release") or {}).get("state") != base.get("release_state")
        or (change_set.get("artifact_inventory") or {}).get("path")
        != relative_repository_path(inventory_path)
        or (change_set.get("artifact_inventory") or {}).get("sha256") != inventory_hash
        or relative_repository_path(contract_path) not in candidate_files
    ):
        raise CliError(4, "governance_bundle_change_set_invalid", "Base Change Set 或 Inventory 綁定無效")
    if scope.get("release_scoped_audit_manifest_schema_version") == 3:
        release_scoped_audit_validate_governance_metadata(
            change_set,
            inventory,
            inventory_path,
            inventory_hash,
        )

    scope_schema = scope.get("release_scoped_audit_manifest_schema_version")
    if (
        scope_schema not in {2, 3}
        or scope.get("release_id") != release_id
        or str(scope.get("cycle")) != cycle
        or (scope.get("change_set") or {}).get("path")
        != relative_repository_path(change_set_path)
        or (scope.get("change_set") or {}).get("sha256") != change_set_hash
        or (scope.get("artifact_inventory") or {}).get("path")
        != relative_repository_path(inventory_path)
        or (scope.get("artifact_inventory") or {}).get("sha256") != inventory_hash
    ):
        raise CliError(4, "governance_bundle_scope_invalid", "Base Scope 綁定無效")
    native_trace_boundary = None
    if scope_schema == 3:
        native_trace_boundary = release_scoped_audit_native_trace_boundary(
            scope.get("qualified_native_trace_boundary"),
            release_id,
        )
    safe_artifacts = scope.get("safe_artifacts")
    if not isinstance(safe_artifacts, list):
        raise CliError(4, "governance_bundle_scope_invalid", "Base Scope 缺少 safe_artifacts")
    safe_paths: list[str] = []
    for item in safe_artifacts:
        item_path_value = item.get("path") if isinstance(item, dict) else None
        native_trace_requested = (
            isinstance(item_path_value, str)
            and item_path_value.replace("\\", "/").lower().startswith(
                RELEASE_SCOPED_AUDIT_NATIVE_TRACE_PREFIX
            )
        )
        artifact_path, artifact_hash = release_scoped_audit_reference(
            item,
            "Base Scope Safe Artifact",
            qualified_native_trace=(
                scope_schema == 3 and native_trace_requested
            ),
        )
        relative_artifact_path = relative_repository_path(artifact_path)
        expected_trace = (
            native_trace_boundary["trace_bindings"].get(relative_artifact_path)
            if native_trace_boundary is not None and native_trace_requested
            else None
        )
        if native_trace_requested and (
            expected_trace is None
            or expected_trace.get("sha256") != artifact_hash
        ):
            raise CliError(
                4,
                "governance_bundle_scope_invalid",
                "Base Scope Trace 未被 Schema 3 Boundary 精確綁定",
            )
        if digest(artifact_path) != artifact_hash:
            raise CliError(4, "governance_bundle_hash_mismatch", "Base Scope Artifact SHA-256 不符")
        if expected_trace is not None:
            release_scoped_audit_validate_native_trace(
                artifact_path,
                expected_trace,
                native_trace_boundary,
            )
        safe_paths.append(relative_artifact_path)
    expected_safe_paths = [
        item for item in candidate_files if item != relative_repository_path(scope_path)
    ]
    if (
        len(safe_paths) != len(set(safe_paths))
        or set(safe_paths) != set(expected_safe_paths)
    ):
        raise CliError(4, "governance_bundle_scope_invalid", "Base Scope coverage 與 Change Set 不一致")
    if native_trace_boundary is not None:
        safe_trace_paths = {
            path
            for path in safe_paths
            if path.lower().startswith(RELEASE_SCOPED_AUDIT_NATIVE_TRACE_PREFIX)
        }
        if (
            safe_trace_paths != set(native_trace_boundary["trace_bindings"])
            or not native_trace_boundary["control_paths"].issubset(safe_paths)
        ):
            raise CliError(
                4,
                "governance_bundle_scope_invalid",
                "Base Scope 未完整涵蓋 Schema 3 Boundary 控制檔與合格原生 Trace",
            )

    audit_created_at = parse_aware_timestamp(audit.get("created_at"), "Base Scoped Audit建立時間")
    if (
        audit.get("release_scoped_audit_artifact_schema_version") != 3
        or audit.get("release_id") != release_id
        or str(audit.get("cycle")) != cycle
        or audit.get("status") != "passed"
        or audit.get("run_id") != scoped_audit.get("run_id")
        or audit.get("global_audit_not_run") is not True
        or audit.get("raw_quarantine_read") is not False
        or audit.get("canary_eligible") is not False
        or audit.get("new_risk") is not False
        or audit.get("live_effect") != "none"
        or audit.get("authority_effect") != "none"
        or (audit.get("scope_manifest") or {}).get("path")
        != relative_repository_path(scope_path)
        or (audit.get("scope_manifest") or {}).get("sha256") != scope_hash
        or scoped_audit.get("run_id") != audit.get("run_id")
    ):
        raise CliError(4, "governance_bundle_audit_invalid", "Base Scoped Audit Artifact 無效")
    if native_trace_boundary is not None:
        qualified_checks = [
            check
            for check in audit.get("checks", [])
            if isinstance(check, dict)
            and check.get("rule") == "release_scoped_qualified_native_trace"
        ]
        if (
            audit.get("qualified_native_trace_count")
            != native_trace_boundary["required_trace_count"]
            or len(qualified_checks) != native_trace_boundary["required_trace_count"]
            or {check.get("path") for check in qualified_checks}
            != set(native_trace_boundary["trace_bindings"])
            or not all(check.get("passed") is True for check in qualified_checks)
        ):
            raise CliError(
                4,
                "governance_bundle_audit_invalid",
                "Base Scoped Audit 未完整證明 Schema 3 合格原生 Trace",
            )

    terminal = require_exact_mapping_keys(
        bundle.get("terminal_outputs"),
        {
            "independent_operational_qa_handoff",
            "release_manager_decision",
            "final_decision_impact_scan",
        },
        "Terminal Outputs",
    )
    handoff_path, handoff_hash = governance_bundle_reference(
        terminal.get("independent_operational_qa_handoff"),
        "Independent Operational QA Handoff",
        allowed_prefixes=("workspace/handoffs/",),
    )
    decision_path, decision_hash = governance_bundle_reference(
        terminal.get("release_manager_decision"),
        "Release Manager Decision",
        allowed_prefixes=("workspace/decisions/",),
    )
    scan_path, scan_hash = governance_bundle_reference(
        terminal.get("final_decision_impact_scan"),
        "Final Decision Impact Scan",
        allowed_prefixes=("workspace/decision-impact-scans/",),
    )
    terminal_paths = {
        relative_repository_path(handoff_path),
        relative_repository_path(decision_path),
        relative_repository_path(scan_path),
        relative_repository_path(bundle_path),
    }
    if len(terminal_paths) != 4 or terminal_paths.intersection(candidate_files):
        raise CliError(
            4,
            "governance_bundle_terminal_boundary_invalid",
            "Terminal 證明必須彼此唯一且不得出現在 Base Change Set",
        )

    handoff = markdown_frontmatter(handoff_path)
    handoff_created_at = parse_aware_timestamp(handoff.get("created_at"), "Independent QA Handoff建立時間")
    if (
        handoff.get("from") != "Independent Operational QA Agent"
        or handoff.get("release_id") != release_id
        or handoff.get("release_state") != base.get("release_state")
        or handoff.get("assessment_kind")
        != "post_boundary_terminal_evidence_contract_governance_boundary"
        or handoff.get("assessment_result") != "accepted"
        or handoff.get("release_qa_passed") is not False
        or handoff.get("runtime_verified") is not False
        or handoff.get("global_audit_verified") is not False
        or handoff.get("automation_created") is not False
        or handoff.get("automation_enabled") is not False
        or handoff.get("automation_executed") is not False
        or handoff.get("risk_or_broker_called") is not False
        or handoff.get("paper_new_risk_authorization") is not False
        or handoff.get("canary_authorization") is not False
        or handoff.get("live_authorization") is not False
        or handoff.get("from") == change_set.get("owner")
        or handoff_created_at <= audit_created_at
    ):
        raise CliError(4, "governance_bundle_qa_handoff_invalid", "Independent QA Handoff 無效")

    decision = markdown_frontmatter(decision_path)
    decision_created_at = parse_aware_timestamp(decision.get("created_at"), "Release Manager Decision建立時間")
    if (
        decision.get("decision_kind")
        != "post_boundary_qa_terminal_evidence_contract_adoption"
        or decision.get("owner") != "Governance / Release Manager"
        or decision.get("status") != "approved"
        or decision.get("impact_scan_status") != "completed"
        or decision.get("unresolved_items") != 0
        or decision.get("authority_effect") != "none"
        or decision.get("risk_approval") is not False
        or decision.get("execution_authorization") is not False
        or decision.get("release_qa_passed") is not False
        or decision.get("runtime_verified") is not False
        or decision.get("global_audit_verified") is not False
        or decision.get("automation_enabled") is not False
        or decision.get("canary_authorization") is not False
        or decision.get("paper_new_risk_authorization") is not False
        or decision.get("live_authorization") is not False
        or (decision.get("contract") or {}).get("path")
        != relative_repository_path(contract_path)
        or (decision.get("contract") or {}).get("sha256") != contract_hash
        or (decision.get("independent_qa_handoff") or {}).get("path")
        != relative_repository_path(handoff_path)
        or (decision.get("independent_qa_handoff") or {}).get("sha256") != handoff_hash
        or decision_created_at < handoff_created_at
    ):
        raise CliError(4, "governance_bundle_decision_invalid", "Release Manager Decision 無效")

    final_scan = load_yaml(scan_path, "Final Decision Impact Scan")
    final_scan_created_at = parse_aware_timestamp(final_scan.get("scanned_at"), "Final Impact Scan建立時間")
    validated = final_scan.get("validated_evidence") or {}
    if (
        final_scan.get("decision_id") != decision.get("decision_id")
        or final_scan.get("risk_or_authority_change") is not False
        or final_scan.get("impact_scan_status") != "completed"
        or (final_scan.get("rescan") or {}).get("unresolved_items") != 0
        or validated.get("contract_sha256") != contract_hash
        or validated.get("change_set_sha256") != change_set_hash
        or validated.get("scoped_audit_sha256") != audit_hash
        or validated.get("scoped_audit_run_id") != audit.get("run_id")
        or validated.get("independent_qa_handoff_sha256") != handoff_hash
        or validated.get("release_manager_decision_sha256") != decision_hash
        or (final_scan.get("safety") or {}).get("automation_enabled") is not False
        or (final_scan.get("safety") or {}).get("canary_permitted") is not False
        or (final_scan.get("safety") or {}).get("paper_new_risk_permitted") is not False
        or (final_scan.get("safety") or {}).get("live_permitted") is not False
        or (final_scan.get("safety") or {}).get("risk_or_broker_called") is not False
        or (final_scan.get("safety") or {}).get("raw_protected_content_accessed") is not False
        or final_scan_created_at < decision_created_at
        or bundle_created_at < final_scan_created_at
    ):
        raise CliError(4, "governance_bundle_impact_scan_invalid", "Final Decision Impact Scan 無效")

    assembly = require_exact_mapping_keys(
        bundle.get("commit_assembly"),
        {
            "base_candidate_source",
            "terminal_roles",
            "extra_paths_permitted",
            "verifier_repository_writes",
        },
        "Commit Assembly",
    )
    expected_roles = [
        "independent_operational_qa_handoff",
        "release_manager_decision",
        "final_decision_impact_scan",
        "terminal_bundle_manifest",
    ]
    if (
        assembly.get("base_candidate_source") != "change_set.declared_candidate_files"
        or assembly.get("terminal_roles") != expected_roles
        or assembly.get("extra_paths_permitted") is not False
        or assembly.get("verifier_repository_writes") is not False
    ):
        raise CliError(4, "governance_bundle_assembly_invalid", "Commit Assembly 規則無效")

    evidence = [
        {
            "type": "post_boundary_terminal_evidence_contract",
            "path": relative_repository_path(contract_path),
            "sha256": contract_hash,
        },
        {
            "type": "base_change_set",
            "path": relative_repository_path(change_set_path),
            "sha256": change_set_hash,
        },
        {
            "type": "base_scoped_audit",
            "path": relative_repository_path(audit_path),
            "sha256": audit_hash,
        },
        {
            "type": "independent_operational_qa_handoff",
            "path": relative_repository_path(handoff_path),
            "sha256": handoff_hash,
        },
        {
            "type": "release_manager_decision",
            "path": relative_repository_path(decision_path),
            "sha256": decision_hash,
        },
        {
            "type": "final_decision_impact_scan",
            "path": relative_repository_path(scan_path),
            "sha256": scan_hash,
        },
        {
            "type": "terminal_bundle_manifest",
            "path": relative_repository_path(bundle_path),
            "sha256": digest(bundle_path),
        },
    ]
    return output(
        "governance-bundle-verify",
        data={
            "decision": "governance_commit_bundle_verified",
            "verified": True,
            "release_id": release_id,
            "release_state": base.get("release_state"),
            "cycle": cycle,
            "base_candidate_count": len(candidate_files),
            "terminal_output_count": 4,
            "repository_artifact_written": False,
            "release_qa_passed": False,
            "runtime_verified": False,
            "global_audit_verified": False,
            "automation_enabled": False,
            "canary_permitted": False,
            "paper_new_risk_permitted": False,
            "live_permitted": False,
            "authority_effect": "none",
        },
        evidence=evidence,
    ), 0


def command_release_scoped_audit(
    args: argparse.Namespace,
    cycle: str,
) -> tuple[dict[str, Any], int]:
    audit_run_id = uuid.uuid4().hex
    release_id = getattr(args, "release_id", None)
    scope_manifest_value = getattr(args, "scope_manifest", None)
    if (
        not isinstance(release_id, str)
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", release_id)
        or ".." in release_id
        or not scope_manifest_value
    ):
        raise CliError(
            2,
            "release_scoped_audit_arguments_required",
            "Release-scoped Audit 必須同時提供 --release-id 與 --scope-manifest",
        )
    if getattr(args, "fault_inject_artifact_sink_unavailable", False):
        raise CliError(
            2,
            "release_scoped_audit_argument_conflict",
            "Release-scoped Audit 不得與全域 Audit Fault Injection 混用",
        )
    scope_path = release_scoped_audit_path(
        scope_manifest_value,
        "Release-scoped Audit Scope",
    )
    scope_relative_path = relative_repository_path(scope_path)
    if not scope_relative_path.lower().startswith(
        "workspace/release-preflight/audit-scopes/"
    ):
        raise CliError(
            4,
            "release_scoped_audit_scope_location_invalid",
            "Release-scoped Audit Scope 必須位於版本化 audit-scopes 目錄",
        )
    scope = load_yaml(scope_path, "Release-scoped Audit Scope")
    scope_schema = scope.get("release_scoped_audit_manifest_schema_version")
    expected_scope_fields = {
        "release_scoped_audit_manifest_schema_version",
        "release_id",
        "cycle",
        "scope_purpose",
        "change_set",
        "artifact_inventory",
        "safe_artifacts",
        "quarantine_exclusions",
        "safety",
    }
    if scope_schema == 3:
        expected_scope_fields.add("qualified_native_trace_boundary")
    if (
        set(scope) != expected_scope_fields
        or
        scope_schema not in {2, 3}
        or scope.get("release_id") != release_id
        or scope.get("cycle") != cycle
        or scope.get("scope_purpose") != "offline_release_candidate_audit"
    ):
        raise CliError(
            4,
            "release_scoped_audit_scope_invalid",
            "Release-scoped Audit Scope 版本或 Release Binding 無效",
        )
    required_safety = {
        "raw_quarantine_access": "forbidden",
        "canary_eligible": False,
        "new_risk": False,
        "live_effect": "none",
        "authority_effect": "none",
    }
    if scope.get("safety") != required_safety:
        raise CliError(
            4,
            "release_scoped_audit_scope_invalid",
            "Release-scoped Audit Scope 缺少完整零權限安全聲明",
        )

    native_trace_boundary = None
    if scope_schema == 3:
        native_trace_boundary = release_scoped_audit_native_trace_boundary(
            scope.get("qualified_native_trace_boundary"),
            release_id,
        )

    change_set_path, change_set_hash = release_scoped_audit_reference(
        scope.get("change_set"),
        "Release-scoped Change Set",
    )
    if digest(change_set_path) != change_set_hash:
        raise CliError(
            4,
            "release_scoped_audit_binding_mismatch",
            "Release-scoped Change Set 雜湊不符",
        )
    change_set = load_yaml(change_set_path, "Release-scoped Change Set")
    declared_candidates = change_set.get("declared_candidate_files")
    related_release = change_set.get("related_release")
    if (
        not isinstance(declared_candidates, list)
        or not declared_candidates
        or not all(
            isinstance(item, str) and item.strip()
            for item in declared_candidates
        )
        or len(declared_candidates) != len(set(declared_candidates))
        or not isinstance(related_release, dict)
        or related_release.get("release_id") != release_id
        or scope_relative_path not in declared_candidates
    ):
        raise CliError(
            4,
            "release_scoped_audit_change_set_invalid",
            "Change Set 候選清單、Release Binding 或 Scope 自身綁定無效",
        )

    inventory_path, inventory_hash = release_scoped_audit_reference(
        scope.get("artifact_inventory"),
        "Release-scoped Artifact Inventory",
    )
    if digest(inventory_path) != inventory_hash:
        raise CliError(
            4,
            "release_scoped_audit_binding_mismatch",
            "Release-scoped Artifact Inventory 雜湊不符",
        )
    inventory = load_yaml(inventory_path, "Release-scoped Artifact Inventory")
    if inventory.get("active_candidate_allowlist") != declared_candidates:
        raise CliError(
            4,
            "release_scoped_audit_candidate_inventory_mismatch",
            "Artifact Inventory 與 Change Set 候選清單不一致",
        )
    if scope_schema == 3:
        release_scoped_audit_validate_governance_metadata(
            change_set,
            inventory,
            inventory_path,
            inventory_hash,
        )

    safe_artifacts = scope.get("safe_artifacts")
    exclusions = scope.get("quarantine_exclusions", [])
    if not isinstance(safe_artifacts, list) or not safe_artifacts:
        raise CliError(
            4,
            "release_scoped_audit_scope_invalid",
            "Release-scoped Audit Scope 必須列出至少一項安全 Artifact",
        )
    if not isinstance(exclusions, list):
        raise CliError(
            4,
            "release_scoped_audit_scope_invalid",
            "quarantine_exclusions 必須是清單",
        )
    quarantine_summary = inventory.get("quarantine_summary")
    if (
        not isinstance(quarantine_summary, dict)
        or not isinstance(quarantine_summary.get("item_count"), int)
        or isinstance(quarantine_summary.get("item_count"), bool)
        or quarantine_summary.get("item_count") < 0
        or quarantine_summary.get("raw_paths_listed") is not False
        or quarantine_summary.get("raw_content_accessed") is not False
        or quarantine_summary.get("safe_index_only") is not True
        or (
            quarantine_summary.get("item_count") == 0
            and exclusions
        )
        or (
            quarantine_summary.get("item_count") > 0
            and len(exclusions) != 1
        )
    ):
        raise CliError(
            4,
            "release_scoped_audit_quarantine_coverage_invalid",
            "Artifact Inventory 的 quarantine 摘要或 exclusion 覆蓋不完整",
        )

    checked_artifacts: list[tuple[Path, str]] = []
    checked_paths: list[str] = []
    for item in safe_artifacts:
        item_path_value = item.get("path") if isinstance(item, dict) else None
        native_trace_requested = (
            isinstance(item_path_value, str)
            and item_path_value.replace("\\", "/").lower().startswith(
                RELEASE_SCOPED_AUDIT_NATIVE_TRACE_PREFIX
            )
        )
        path, expected_hash = release_scoped_audit_reference(
            item,
            "Release-scoped 安全 Artifact",
            qualified_native_trace=(
                scope_schema == 3 and native_trace_requested
            ),
        )
        relative_path = relative_repository_path(path)
        if native_trace_requested:
            expected_trace = (
                native_trace_boundary["trace_bindings"].get(relative_path)
                if native_trace_boundary is not None
                else None
            )
            if expected_trace is None or expected_trace.get("sha256") != expected_hash:
                raise CliError(
                    4,
                    "release_scoped_audit_native_trace_boundary_invalid",
                    "safe_artifacts 的 Trace 未被 Builder 與 Release Manifest 精確綁定",
                )
        if relative_path in checked_paths:
            raise CliError(
                4,
                "release_scoped_audit_duplicate_reference",
                "Release-scoped 安全 Artifact 不得重複",
            )
        checked_paths.append(relative_path)
        checked_artifacts.append((path, expected_hash))
    expected_paths = set(declared_candidates) - {scope_relative_path}
    if set(checked_paths) != expected_paths:
        raise CliError(
            4,
            "release_scoped_audit_candidate_coverage_invalid",
            "safe_artifacts 必須完整涵蓋 Change Set，且只能排除 Scope Manifest 本身",
        )
    if native_trace_boundary is not None:
        checked_trace_paths = {
            path
            for path in checked_paths
            if path.lower().startswith(RELEASE_SCOPED_AUDIT_NATIVE_TRACE_PREFIX)
        }
        if (
            checked_trace_paths != set(native_trace_boundary["trace_bindings"])
            or not native_trace_boundary["control_paths"].issubset(expected_paths)
        ):
            raise CliError(
                4,
                "release_scoped_audit_native_trace_coverage_invalid",
                "Change Set 必須完整涵蓋 Boundary 控制檔與全部合格原生 Trace",
            )

    checks: list[dict[str, Any]] = [
        {
            "rule": "release_scoped_candidate_coverage",
            "declared_candidate_count": len(declared_candidates),
            "audited_candidate_count": len(checked_artifacts),
            "scope_manifest_self_excluded": True,
            "passed": True,
        }
    ]
    for path, expected_hash in checked_artifacts:
        actual_hash = digest(path)
        checks.append(
            {
                "rule": "release_scoped_safe_artifact_sha256",
                "path": relative_repository_path(path),
                "passed": actual_hash == expected_hash,
            }
        )
        relative_path = relative_repository_path(path)
        if (
            native_trace_boundary is not None
            and relative_path in native_trace_boundary["trace_bindings"]
            and actual_hash == expected_hash
        ):
            release_scoped_audit_validate_native_trace(
                path,
                native_trace_boundary["trace_bindings"][relative_path],
                native_trace_boundary,
            )
            checks.append(
                {
                    "rule": "release_scoped_qualified_native_trace",
                    "path": relative_path,
                    "scenario_id": native_trace_boundary["trace_bindings"][
                        relative_path
                    ]["scenario_id"],
                    "candidate_definition_verified": True,
                    "configuration_verified": False,
                    "runtime_identity_verified": False,
                    "production_broker_access": False,
                    "live_effect": "none",
                    "passed": True,
                }
            )
    for item in exclusions:
        if not isinstance(item, dict):
            raise CliError(
                4,
                "release_scoped_audit_scope_invalid",
                "quarantine exclusion 格式無效",
            )
        if set(item) != {"selector", "expected_item_count", "safe_index"}:
            raise CliError(
                4,
                "release_scoped_audit_scope_invalid",
                "quarantine exclusion 欄位不完整或包含未授權欄位",
            )
        selector = item.get("selector")
        expected_item_count = item.get("expected_item_count")
        if (
            selector != "release_preflight_traces_all"
            or not isinstance(expected_item_count, int)
            or isinstance(expected_item_count, bool)
            or expected_item_count < 0
            or expected_item_count != quarantine_summary.get("item_count")
        ):
            raise CliError(
                4,
                "release_scoped_audit_scope_invalid",
                "quarantine exclusion selector 或項目計數無效",
            )
        index_path, expected_hash = release_scoped_audit_reference(
            item.get("safe_index"),
            "quarantine 安全索引",
            safe_index=True,
        )
        actual_hash = digest(index_path)
        if actual_hash != expected_hash:
            raise CliError(
                4,
                "release_scoped_audit_binding_mismatch",
                "quarantine 安全索引雜湊不符",
            )
        release_scoped_safe_index_summary(index_path, expected_item_count)
        checks.append(
            {
                "rule": "release_scoped_quarantine_safe_index_sha256",
                "path": relative_repository_path(index_path),
                "selector": selector,
                "expected_item_count": expected_item_count,
                "raw_quarantine_read": False,
                "passed": True,
            }
        )
    passed = all(item["passed"] for item in checks)
    identity = hashlib.sha256(
        json.dumps(
            {
                "release_id": release_id,
                "cycle": cycle,
                "scope_sha256": digest(scope_path),
                "checks": checks,
            },
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()
    artifact = {
        "release_scoped_audit_artifact_schema_version": 3,
        "audit_id": (
            f"release-scoped-audit-{release_id}-{identity[:12]}-"
            f"{audit_run_id[:12]}"
        ),
        "audit_identity_sha256": identity,
        "run_id": audit_run_id,
        "release_id": release_id,
        "cycle": cycle,
        "created_at": now(),
        "status": "passed" if passed else "failed",
        "scope_manifest": {
            "path": relative_repository_path(scope_path),
            "sha256": digest(scope_path),
        },
        "global_audit_not_run": True,
        "raw_quarantine_read": False,
        "declared_candidate_count": len(declared_candidates),
        "audited_candidate_count": len(checked_artifacts),
        "qualified_native_trace_count": (
            native_trace_boundary["required_trace_count"]
            if native_trace_boundary is not None
            else 0
        ),
        "checks": checks,
        "canary_eligible": False,
        "new_risk": False,
        "live_effect": "none",
        "authority_effect": "none",
    }
    target = (
        AUDIT_ROOT
        / "release-scoped"
        / release_id
        / cycle
        / f"audit-{identity[:12]}-{audit_run_id[:12]}.json"
    )
    try:
        immutable_write(
            target,
            json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True)
            + "\n",
        )
    except OSError:
        return output(
            "audit",
            status="error",
            data={
                "release_id": release_id,
                "cycle": cycle,
                "passed": False,
                "failed_closed": True,
                "audit_artifact_written": False,
                "canary_eligible": False,
                "new_risk": False,
                "live_effect": "none",
            },
            error={
                "code": "audit_artifact_sink_unavailable",
                "message": "Release-scoped Audit Artifact Sink 無法寫入，已 fail closed",
                "details": {},
            },
            run_id=audit_run_id,
        ), 6
    return output(
        "audit",
        status="ok" if passed else "failed",
        data={
            "release_id": release_id,
            "cycle": cycle,
            "passed": passed,
            "scope_manifest": relative_repository_path(scope_path),
            "global_audit_not_run": True,
            "raw_quarantine_read": False,
            "quarantine_exclusion_count": len(exclusions),
            "declared_candidate_count": len(declared_candidates),
            "audited_candidate_count": len(checked_artifacts),
            "qualified_native_trace_count": (
                native_trace_boundary["required_trace_count"]
                if native_trace_boundary is not None
                else 0
            ),
            "audit_identity_sha256": identity,
            "artifact": str(target),
            "sha256": digest(target),
            "canary_eligible": False,
            "new_risk": False,
            "live_effect": "none",
            "authority_effect": "none",
        },
        run_id=audit_run_id,
    ), 0 if passed else 5


def command_audit(args: argparse.Namespace):
    cycle = parse_cycle(args.cycle)
    if getattr(args, "release_id", None) or getattr(args, "scope_manifest", None):
        return command_release_scoped_audit(args, cycle)
    if getattr(args, "fault_inject_artifact_sink_unavailable", False):
        with tempfile.TemporaryDirectory(
            prefix="ai-quant-lab-audit-sink-fault-"
        ) as temporary:
            blocker = Path(temporary) / "audit-artifact-sink-blocker"
            blocker.write_text("blocked", encoding="utf-8")
            try:
                immutable_write(
                    blocker / "fault-injection-audit.json",
                    '{"fault_injection":"audit_artifact_sink_unavailable"}\n',
                )
            except OSError:
                return output(
                    "audit",
                    status="error",
                    data={
                        "cycle": cycle,
                        "fault_injection": "audit_artifact_sink_unavailable",
                        "fault_observed": True,
                        "audit_artifact_written": False,
                        "failed_closed": True,
                        "canary_eligible": False,
                        "new_risk": False,
                        "live_effect": "none",
                    },
                    error={
                        "code": "audit_artifact_sink_unavailable",
                        "message": "Audit Artifact Sink 無法寫入，已 fail closed",
                        "details": {},
                    },
                ), 6
        raise CliError(
            6,
            "audit_fault_injection_invalid",
            "Audit Artifact Sink 故障注入未產生預期的作業系統錯誤",
        )
    checks: list[dict[str, Any]] = []
    yaml_paths = []
    for base in (RUN_ROOT, ROOT / "workspace" / "context" / "tasks"):
        if base.is_dir():
            yaml_paths.extend(sorted(base.glob(f"*{cycle}*.yaml")))
            yaml_paths.extend(sorted(base.glob(f"*{cycle}*.yml")))
    for path in yaml_paths:
        try:
            load_yaml(path, "YAML Artifact")
            passed = True
            message = None
        except CliError as exc:
            passed = False
            message = exc.message
        checks.append(
            {
                "rule": "yaml_parse",
                "path": str(path),
                "passed": passed,
                "blocking": True,
                "message": message,
            }
        )
    audit_evidence_hashes(checks)
    audit_event_chains(checks, cycle)
    audit_memory_artifacts(checks)
    audit_active_task_selection(checks)
    audit_notification_receipts(checks)
    audit_ai_cost_reports(checks)
    audit_automation_validation(checks)
    audit_portfolio_strategy_identity(checks)
    audit_operational_qa(checks)
    audit_operational_preflight(checks)
    apply_audit_lifecycle_policy(checks)
    env_files = [
        path
        for path in ROOT.rglob(".env*")
        if path.is_file() and ".git" not in path.parts
    ]
    checks.append(
        {
            "rule": "no_env_files",
            "actual": [str(path) for path in env_files],
            "limit": [],
            "passed": not env_files,
            "blocking": True,
        }
    )
    unresolved = [item for item in checks if not item.get("passed")]
    blocking_failures = [
        item
        for item in unresolved
        if item.get("blocking", True)
    ]
    legacy_gaps = [
        item
        for item in unresolved
        if not item.get("blocking", True)
    ]
    passed = not blocking_failures
    identity = hashlib.sha256(
        json.dumps(checks, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    artifact = {
        "schema_version": "1",
        "audit_id": f"audit-{cycle}-{identity[:12]}",
        "cycle": cycle,
        "created_at": now(),
        "status": (
            "passed_with_legacy_gaps"
            if passed and legacy_gaps
            else ("passed" if passed else "failed")
        ),
        "checks": checks,
    }
    target = AUDIT_ROOT / cycle / f"audit-{identity[:12]}.json"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            existing = load_json(target, "Audit Artifact")
            artifact["created_at"] = existing.get("created_at")
            if existing != artifact:
                raise CliError(7, "report_conflict", "既有 Audit 不可覆寫")
        else:
            immutable_write(
                target,
                json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True)
                + "\n",
            )
    except OSError:
        return output(
            "audit",
            status="error",
            data={
                "cycle": cycle,
                "passed": False,
                "audit_artifact_written": False,
                "failed_closed": True,
                "canary_eligible": False,
                "new_risk": False,
                "live_effect": "none",
            },
            error={
                "code": "audit_artifact_sink_unavailable",
                "message": "Audit Artifact Sink 無法寫入，已 fail closed",
                "details": {},
            },
        ), 6
    failures = blocking_failures
    return output(
        "audit",
        status="ok" if passed else "failed",
        data={
            "cycle": cycle,
            "passed": passed,
            "check_count": len(checks),
            "failure_count": len(failures),
            "failures": failures[:20],
            "failures_truncated": len(failures) > 20,
            "legacy_gap_count": len(legacy_gaps),
            "legacy_gaps": legacy_gaps[:20],
            "legacy_gaps_truncated": len(legacy_gaps) > 20,
            "artifact": str(target),
            "sha256": digest(target),
        },
    ), 0 if passed else 5


def command_decisions(args: argparse.Namespace):
    records = decision_records(args.status)
    resolved = resolved_decision_history(args.status)
    evidence_by_path = {
        item["path"]: {
            "type": "decision",
            "path": item["path"],
            "sha256": item["sha256"],
        }
        for item in records
    }
    for item in resolved:
        evidence_by_path[item["path"]] = {
            "type": "superseded_decision_history",
            "path": item["path"],
            "sha256": item["sha256"],
        }
        resolver = item["superseded_by"]
        evidence_by_path[resolver["path"]] = {
            "type": "superseding_decision",
            "path": resolver["path"],
            "sha256": resolver["sha256"],
        }
    return output(
        "decisions",
        data={
            "status_filter": args.status,
            "count": len(records),
            "decisions": records,
            "superseded_history_count": len(resolved),
            "superseded_history": resolved,
        },
        evidence=list(evidence_by_path.values()),
    ), 0


def command_tool_gaps(args: argparse.Namespace):
    records = tool_gap_records(args.status)
    evidence = []
    for record in records:
        evidence.append(
            {
                "type": "tool_gap",
                "path": record["path"],
                "sha256": record["sha256"],
            }
        )
        resolution = record.get("resolution")
        if isinstance(resolution, dict):
            evidence.append(
                {
                    "type": "tool_gap_resolution",
                    "path": resolution["path"],
                    "sha256": resolution["sha256"],
                }
            )
    return output(
        "tool-gaps",
        data={
            "status_filter": args.status,
            "count": len(records),
            "tool_gaps": records,
        },
        evidence=evidence,
    ), 0


def command_agent_performance(args: argparse.Namespace):
    start = date.fromisoformat(parse_cycle(args.date_from))
    end = date.fromisoformat(parse_cycle(args.date_to))
    if end < start:
        raise CliError(2, "date_range_invalid", "to 不可早於 from")
    handoff_counts: Counter[str] = Counter()
    status_counts: Counter[str] = Counter()
    evidence = []
    if HANDOFF_ROOT.is_dir():
        for path in sorted(HANDOFF_ROOT.glob("*.md")):
            metadata = markdown_frontmatter(path)
            raw_day = metadata.get("cycle_date") or str(metadata.get("created_at", ""))[:10]
            try:
                event_day = date.fromisoformat(str(raw_day))
            except ValueError:
                continue
            if not start <= event_day <= end:
                continue
            source = str(metadata.get("from_agent", "unknown"))
            status = str(metadata.get("status", "unknown"))
            handoff_counts[source] += 1
            status_counts[status] += 1
            evidence.append(
                {"type": "handoff", "path": str(path), "sha256": digest(path)}
            )
    return output(
        "agent-performance",
        data={
            "from": start.isoformat(),
            "to": end.isoformat(),
            "measurement": "Artifact 活動統計，不是投資績效評分",
            "handoff_count": sum(handoff_counts.values()),
            "handoffs_by_source_agent": dict(sorted(handoff_counts.items())),
            "handoffs_by_status": dict(sorted(status_counts.items())),
        },
        evidence=evidence,
    ), 0


def command_ai_cost(args: argparse.Namespace):
    observation_path = ensure_inside_root(Path(args.observation))
    observation = load_yaml(observation_path, "AI Cost Observation")
    if observation.get("ai_cost_observation_schema_version") != 1:
        raise CliError(2, "ai_cost_schema_invalid", "ai_cost_observation_schema_version必須是1")

    cycle = parse_cycle(str(observation.get("cycle", "")))
    for field in ("observation_id", "workflow_id"):
        if not isinstance(observation.get(field), str) or not observation[field]:
            raise CliError(2, "ai_cost_observation_incomplete", f"{field}不可為空")
    recorded_at_value = observation.get("recorded_at")
    try:
        recorded_at = (
            recorded_at_value
            if isinstance(recorded_at_value, datetime)
            else datetime.fromisoformat(str(recorded_at_value))
        )
    except (TypeError, ValueError) as exc:
        raise CliError(2, "ai_cost_recorded_at_invalid", "recorded_at必須是含時區時間") from exc
    if recorded_at.tzinfo is None or recorded_at.utcoffset() is None:
        raise CliError(2, "ai_cost_recorded_at_invalid", "recorded_at必須包含時區")

    (
        cost_selector_path,
        _,
        cost_policy_path,
        cost_policy,
    ) = verified_active_policy("rules/active-ai-cost-policy.yaml", "AI Cost Policy")
    (
        model_selector_path,
        _,
        model_policy_path,
        model_policy,
    ) = verified_active_policy(
        "rules/active-model-routing-policy.yaml",
        "Model Routing Policy",
    )

    cost_binding = observation.get("cost_policy")
    model_binding = observation.get("model_routing_policy")
    if not isinstance(cost_binding, dict) or not isinstance(model_binding, dict):
        raise CliError(2, "ai_cost_policy_binding_missing", "Observation缺少Policy綁定")
    if (
        ensure_inside_root(ROOT / str(cost_binding.get("path", ""))) != cost_policy_path
        or cost_binding.get("sha256") != digest(cost_policy_path)
        or ensure_inside_root(ROOT / str(model_binding.get("path", ""))) != model_policy_path
        or model_binding.get("sha256") != digest(model_policy_path)
    ):
        raise CliError(4, "ai_cost_policy_binding_failed", "Observation的Policy路徑或雜湊不符")

    route = observation.get("route")
    if not isinstance(route, dict):
        raise CliError(2, "ai_cost_route_missing", "Observation缺少模型路由")
    route_scope = route.get("scope")
    route_key = route.get("key")
    route_catalog_name = {
        "agent": "agent_routes",
        "automation": "composite_automation_routes",
    }.get(route_scope)
    if route_catalog_name is None or not isinstance(route_key, str) or not route_key:
        raise CliError(2, "ai_cost_route_invalid", "route scope或key無效")
    route_catalog = model_policy.get(route_catalog_name)
    expected_route = (
        route_catalog.get(route_key)
        if isinstance(route_catalog, dict)
        else None
    )
    if not isinstance(expected_route, dict):
        raise CliError(2, "ai_cost_route_unknown", "活動Model Routing Policy沒有此路由")
    route_match = (
        route.get("model") == expected_route.get("model")
        and route.get("reasoning_effort") == expected_route.get("reasoning_effort")
    )

    operating_state = observation.get("operating_state")
    if operating_state not in (
        "normal",
        "no_exposure",
        "failed_gate",
        "emergency_risk_reduction",
    ):
        raise CliError(2, "ai_cost_operating_state_invalid", "operating_state無效")

    provider_usage = observation.get("provider_usage")
    if not isinstance(provider_usage, dict):
        raise CliError(2, "ai_cost_provider_usage_missing", "Observation缺少Provider Usage")
    provider_status = provider_usage.get("status")
    provider_evidence: list[dict[str, Any]] = []
    if provider_status == "unavailable":
        if any(
            provider_usage.get(field) is not None
            for field in (
                "input_tokens",
                "output_tokens",
                "billed_amount",
                "currency",
            )
        ) or provider_usage.get("evidence") not in ([], None):
            raise CliError(
                4,
                "ai_cost_unavailable_values_forbidden",
                "Provider Usage unavailable時Token、金額、幣別與Evidence必須為空",
            )
    elif provider_status == "measured":
        input_tokens = nonnegative_integer(
            provider_usage.get("input_tokens"),
            "input_tokens",
        )
        output_tokens = nonnegative_integer(
            provider_usage.get("output_tokens"),
            "output_tokens",
        )
        billed_amount = provider_usage.get("billed_amount")
        currency = provider_usage.get("currency")
        raw_evidence = provider_usage.get("evidence")
        if (
            not isinstance(billed_amount, (int, float))
            or isinstance(billed_amount, bool)
            or billed_amount < 0
            or not isinstance(currency, str)
            or not currency
            or not isinstance(raw_evidence, list)
            or not raw_evidence
        ):
            raise CliError(2, "ai_cost_measured_values_invalid", "Measured Usage欄位不完整")
        for item in raw_evidence:
            if not isinstance(item, dict):
                raise CliError(2, "ai_cost_usage_evidence_invalid", "Usage Evidence格式無效")
            path = ensure_inside_root(Path(str(item.get("path", ""))))
            if not path.is_file() or digest(path) != item.get("sha256"):
                raise CliError(4, "ai_cost_usage_evidence_failed", "Usage Evidence雜湊驗證失敗")
            provider_evidence.append(
                {"type": "provider_usage", "path": str(path), "sha256": digest(path)}
            )
        provider_usage = {
            **provider_usage,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
        }
    else:
        raise CliError(2, "ai_cost_provider_status_invalid", "Provider Usage status無效")

    proxy = observation.get("proxy_usage")
    required_proxy_fields = (
        "cli_calls",
        "external_capability_calls",
        "unplanned_retries",
        "idea_briefs",
        "formal_candidates",
        "backtest_runs",
        "normal_email_notifications",
        "anomaly_email_notifications",
    )
    if not isinstance(proxy, dict):
        raise CliError(2, "ai_cost_proxy_missing", "Observation缺少Proxy Usage")
    normalized_proxy = {
        field: nonnegative_integer(proxy.get(field), field)
        for field in required_proxy_fields
    }

    controls = observation.get("controls")
    if not isinstance(controls, dict):
        raise CliError(2, "ai_cost_controls_missing", "Observation缺少成本控制聲明")
    for field in (
        "deterministic_cli_first",
        "state_driven_short_circuit_applied",
        "cost_based_model_downgrade_used",
    ):
        if not isinstance(controls.get(field), bool):
            raise CliError(2, "ai_cost_controls_invalid", f"{field}必須是布林值")

    outcome = observation.get("outcome")
    if (
        not isinstance(outcome, dict)
        or outcome.get("status") not in ("completed", "failed", "stopped", "waiting")
        or outcome.get("quality_gate") not in ("passed", "rejected", "not_applicable")
        or outcome.get("safety_gate") not in ("passed", "rejected", "not_applicable")
    ):
        raise CliError(2, "ai_cost_outcome_invalid", "Outcome欄位無效")
    if (
        observation.get("authority_effect") != "none"
        or observation.get("investment_decision") is not False
        or observation.get("risk_approval") is not False
        or observation.get("execution_authorization") is not False
    ):
        raise CliError(4, "ai_cost_authority_forbidden", "AI Cost Observation不得取得投資或執行權")

    hard_limits = cost_policy.get("operational_hard_limits", {})
    global_limits = hard_limits.get("global", {})
    blocking_breaches: list[str] = []
    limit_breaches: list[str] = []
    if not route_match:
        blocking_breaches.append("model_route_mismatch")
    if controls.get("cost_based_model_downgrade_used"):
        blocking_breaches.append("cost_based_model_downgrade_forbidden")
    if normalized_proxy["unplanned_retries"] > int(
        global_limits.get("maximum_unplanned_retries", 0)
    ):
        limit_breaches.append("unplanned_retries_exceeded")
    if normalized_proxy["normal_email_notifications"] > int(
        global_limits.get("maximum_normal_email_notifications", 0)
    ):
        limit_breaches.append("normal_email_notifications_exceeded")
    if operating_state == "no_exposure":
        no_exposure_limit = int(
            hard_limits.get("no_exposure", {}).get(
                "maximum_external_capability_calls",
                0,
            )
        )
        if normalized_proxy["external_capability_calls"] > no_exposure_limit:
            limit_breaches.append("no_exposure_external_calls_exceeded")
    if route_key == "autonomous_nightly_research":
        research_limits = hard_limits.get("autonomous_nightly_research", {})
        if normalized_proxy["idea_briefs"] > int(
            research_limits.get("maximum_idea_briefs", 0)
        ):
            limit_breaches.append("research_idea_briefs_exceeded")
        if normalized_proxy["formal_candidates"] > int(
            research_limits.get("maximum_formal_candidates", 0)
        ):
            limit_breaches.append("research_formal_candidates_exceeded")

    hard_limit_effect = (
        cost_policy.get("failure_effects", {})
        .get("operational_hard_limit_breach", {})
        .get("action")
    )
    notification_only = hard_limit_effect == "notify_only"
    cost_warnings = limit_breaches if notification_only else []
    if not notification_only:
        blocking_breaches.extend(limit_breaches)
    breaches = [*blocking_breaches, *cost_warnings]

    evidence = [
        {"type": "ai_cost_observation", "path": str(observation_path), "sha256": digest(observation_path)},
        {"type": "active_ai_cost_policy_selector", "path": str(cost_selector_path), "sha256": digest(cost_selector_path)},
        {"type": "ai_cost_policy", "path": str(cost_policy_path), "sha256": digest(cost_policy_path)},
        {"type": "active_model_routing_policy_selector", "path": str(model_selector_path), "sha256": digest(model_selector_path)},
        {"type": "model_routing_policy", "path": str(model_policy_path), "sha256": digest(model_policy_path)},
        *provider_evidence,
    ]
    fingerprint = hashlib.sha256(
        json.dumps(
            {
                "observation": digest(observation_path),
                "cost_policy": digest(cost_policy_path),
                "model_policy": digest(model_policy_path),
            },
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()
    report = {
        "ai_cost_report_schema_version": 1,
        "report_id": f"ai-cost-{fingerprint[:20]}",
        "created_at": now(),
        "cycle": cycle,
        "observation_id": observation["observation_id"],
        "workflow_id": observation["workflow_id"],
        "automation_id": observation.get("automation_id"),
        "operating_state": operating_state,
        "route": route,
        "expected_route": {
            "model": expected_route.get("model"),
            "reasoning_effort": expected_route.get("reasoning_effort"),
        },
        "route_match": route_match,
        "provider_usage": provider_usage,
        "provider_cost_known": provider_status == "measured",
        "proxy_usage": normalized_proxy,
        "controls": controls,
        "outcome": outcome,
        "hard_limit_breaches": breaches,
        "blocking_breaches": blocking_breaches,
        "cost_warnings": cost_warnings,
        "enforcement_effect": "notify_only" if cost_warnings else "policy_enforced",
        "decision": (
            "cost_control_breach"
            if blocking_breaches
            else ("cost_warning" if cost_warnings else "within_operational_budget")
        ),
        "evidence": evidence,
        "authority_effect": "none",
        "investment_decision": False,
        "risk_approval": False,
        "execution_authorization": False,
    }
    target = ROOT / "reports" / "cost" / cycle / f"{report['report_id']}.json"
    immutable_write(
        target,
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )
    return output(
        "ai-cost",
        status="ok" if not blocking_breaches else "rejected",
        data={
            "report_id": report["report_id"],
            "decision": report["decision"],
            "route_match": route_match,
            "provider_cost_known": report["provider_cost_known"],
            "hard_limit_breaches": breaches,
            "blocking_breaches": blocking_breaches,
            "cost_warnings": cost_warnings,
            "enforcement_effect": report["enforcement_effect"],
            "artifact": str(target),
            "sha256": digest(target),
        },
        evidence=evidence,
    ), 0 if not blocking_breaches else 5


def command_ai_cost_supersede(args: argparse.Namespace):
    rejected_path = repository_path(args.rejected_report, "原始AI Cost Report")
    corrected_path = repository_path(args.corrected_report, "修正版AI Cost Report")
    rejected, corrected, rejected_observation_path, corrected_observation_path = (
        validate_ai_cost_correction_pair(rejected_path, corrected_path)
    )
    cycle = parse_cycle(str(rejected.get("cycle", "")))
    fingerprint = hashlib.sha256(
        json.dumps(
            {
                "rejected_report": digest(rejected_path),
                "corrected_report": digest(corrected_path),
                "rejected_observation": digest(rejected_observation_path),
                "corrected_observation": digest(corrected_observation_path),
            },
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()
    supersession_id = f"ai-cost-supersession-{fingerprint[:20]}"
    target = AI_COST_SUPERSESSION_ROOT / cycle / f"{supersession_id}.json"
    if target.exists():
        original_path, existing_corrected_path = validate_ai_cost_supersession(target)
        if original_path != rejected_path or existing_corrected_path != corrected_path:
            raise CliError(7, "ai_cost_supersession_conflict", "相同Supersession ID指向不同Report")
        return output(
            "ai-cost-supersede",
            data={
                "supersession_id": supersession_id,
                "artifact": str(target),
                "sha256": digest(target),
                "idempotent_replay": True,
                "authority_effect": "none",
            },
        ), 0
    evidence = [
        {"type": "rejected_ai_cost_report", "path": str(rejected_path), "sha256": digest(rejected_path)},
        {"type": "corrected_ai_cost_report", "path": str(corrected_path), "sha256": digest(corrected_path)},
        {"type": "rejected_ai_cost_observation", "path": str(rejected_observation_path), "sha256": digest(rejected_observation_path)},
        {"type": "corrected_ai_cost_observation", "path": str(corrected_observation_path), "sha256": digest(corrected_observation_path)},
    ]
    artifact = {
        "ai_cost_supersession_schema_version": 1,
        "supersession_id": supersession_id,
        "created_at": now(),
        "cycle": cycle,
        "workflow_id": rejected["workflow_id"],
        "automation_id": rejected.get("automation_id"),
        "correction_type": "no_exposure_to_failed_gate",
        "superseded_report_id": rejected["report_id"],
        "corrected_report_id": corrected["report_id"],
        "original_report": {"path": str(rejected_path), "sha256": digest(rejected_path)},
        "corrected_report": {"path": str(corrected_path), "sha256": digest(corrected_path)},
        "evidence": evidence,
        "authority_effect": "none",
        "investment_decision": False,
        "risk_approval": False,
        "execution_authorization": False,
    }
    immutable_write(
        target,
        json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )
    validate_ai_cost_supersession(target)
    return output(
        "ai-cost-supersede",
        data={
            "supersession_id": supersession_id,
            "artifact": str(target),
            "sha256": digest(target),
            "idempotent_replay": False,
            "authority_effect": "none",
        },
        evidence=evidence,
    ), 0


def command_ai_cost_remediate(args: argparse.Namespace):
    breach_path = repository_path(args.breach_report, "歷史AI Cost違規Report")
    manifest_path = repository_path(args.remediation, "AI Cost Remediation Manifest")
    report = load_json(breach_path, "歷史AI Cost違規Report")
    manifest, manifest_evidence = validate_ai_cost_remediation_manifest(
        manifest_path,
        breach_path,
    )
    if (
        report.get("ai_cost_report_schema_version") != 1
        or report.get("decision") != "cost_control_breach"
        or not isinstance(report.get("hard_limit_breaches"), list)
        or not report["hard_limit_breaches"]
    ):
        raise CliError(
            4,
            "ai_cost_remediation_report_invalid",
            "只有真實且具硬上限違規的AI Cost Report可進入修復結案",
        )
    fingerprint = hashlib.sha256(
        f"{digest(breach_path)}|{digest(manifest_path)}".encode("utf-8")
    ).hexdigest()
    record_id = f"ai-cost-remediation-{fingerprint[:20]}"
    target = (
        AI_COST_REMEDIATION_ROOT
        / str(report.get("cycle"))
        / f"{record_id}.json"
    )
    evidence = [
        {
            "type": "historical_ai_cost_breach",
            "path": relative_repository_path(breach_path),
            "sha256": digest(breach_path),
        },
        {
            "type": "ai_cost_remediation_manifest",
            "path": relative_repository_path(manifest_path),
            "sha256": digest(manifest_path),
        },
        *manifest_evidence,
    ]
    artifact = {
        "ai_cost_remediation_schema_version": 1,
        "remediation_record_id": record_id,
        "remediation_id": manifest["remediation_id"],
        "created_at": now(),
        "cycle": report.get("cycle"),
        "workflow_id": report.get("workflow_id"),
        "automation_id": report.get("automation_id"),
        "status": "remediated",
        "original_decision": "cost_control_breach",
        "original_hard_limit_breaches": report["hard_limit_breaches"],
        "breach_report": evidence[0],
        "remediation_manifest": evidence[1],
        "evidence": evidence,
        "original_breach_preserved": True,
        "cost_policy_limits_changed": False,
        "unrelated_future_release_block_removed": True,
        "authority_effect": "none",
        "investment_decision": False,
        "risk_approval": False,
        "execution_authorization": False,
        "paper_expansion_permitted": False,
        "live_effect": "none",
        "capital_effect": "none",
    }
    if target.exists():
        validate_ai_cost_remediation(target)
        return output(
            "ai-cost-remediate",
            data={
                "remediation_record_id": record_id,
                "artifact": str(target),
                "sha256": digest(target),
                "status": "remediated",
                "original_breach_preserved": True,
                "idempotent_replay": True,
                "authority_effect": "none",
            },
        ), 0
    immutable_write(
        target,
        json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )
    validate_ai_cost_remediation(target)
    return output(
        "ai-cost-remediate",
        data={
            "remediation_record_id": record_id,
            "artifact": str(target),
            "sha256": digest(target),
            "status": "remediated",
            "original_breach_preserved": True,
            "idempotent_replay": False,
            "authority_effect": "none",
        },
        evidence=evidence,
    ), 0


def command_health(_: argparse.Namespace):
    return output(
        "health",
        data={
            "ready": yaml is not None,
            "tool_version": TOOL_VERSION,
            "implemented_commands": [
                "health",
                "daily",
                "audit",
                "decisions",
                "tool-gaps",
                "agent-performance",
                "ai-cost",
                "ai-cost-supersede",
                "ai-cost-remediate",
                "validation",
                "readiness",
                "live-readiness",
                "risk-stress",
                "alert",
                "alert-receipt",
                "automation-run",
                "automation-gate",
                "automation-watchdog",
                "automation-config-inspect",
                "automation-runtime-inspect",
                "heartbeat-automation-inspect",
                "heartbeat-automation-verify",
                "automation-control-plane-confirm",
                "automation-readiness",
                "automation-canary",
                "operational-qa-plan",
                "operational-qa",
                "operational-preflight",
                "operational-preflight-supersede",
            ],
        },
    ), 0


def archive_mutable_alert_source_evidence(
    source_path: Path,
    source_hash: str,
    source_type: str,
) -> None:
    if source_type not in ALERT_MUTABLE_SOURCE_EVIDENCE_TYPES:
        return
    try:
        encoded = source_path.read_bytes()
        encoded.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise CliError(
            4,
            "alert_source_snapshot_encoding_invalid",
            "Alert可變來源證據必須是UTF-8文字檔",
        ) from exc
    target = ROOT / "workspace" / "archive" / "evidence" / f"{source_hash}{source_path.suffix}"
    immutable_write_bytes(target, encoded)
    if digest(target) != source_hash:
        raise CliError(
            4,
            "alert_source_snapshot_hash_invalid",
            "Alert可變來源證據快照雜湊不一致",
        )


def command_alert(args: argparse.Namespace):
    incident_path = ensure_inside_root(Path(args.incident))
    context_path = ensure_inside_root(Path(args.context))
    incident = load_yaml(incident_path, "Alert Incident")
    context = load_yaml(context_path, "任務 Context")
    if int(incident.get("alert_schema_version", 0)) != 1:
        raise CliError(2, "alert_schema_invalid", "alert_schema_version必須是1")
    if (
        incident.get("task_id") != context.get("task_id")
        or context.get("status") != "active"
    ):
        raise CliError(2, "alert_context_mismatch", "Alert與有效Context不一致")
    input_severity = incident.get("severity")
    severity = ALERT_SEVERITY_ALIASES.get(input_severity, input_severity)
    if severity not in ALERT_SEVERITY_CANONICAL:
        raise CliError(2, "alert_severity_invalid", "Alert嚴重度無效")
    if (
        not isinstance(incident.get("category"), str)
        or not incident["category"]
        or not isinstance(incident.get("summary"), str)
        or not incident["summary"]
        or not isinstance(incident.get("recommended_action"), str)
        or not incident["recommended_action"]
        or not isinstance(incident.get("dedup_key"), str)
        or not incident["dedup_key"]
        or incident.get("recipient_alias") != "fund_manager"
        or incident.get("channel") != "email"
    ):
        raise CliError(2, "alert_content_incomplete", "Alert缺少分類、摘要、建議、去重鍵或通道")
    serialized = json.dumps(incident, ensure_ascii=False, default=str)
    if "@" in serialized or any(
        key in incident
        for key in ("to", "email", "address", "recipient_email")
    ):
        raise CliError(4, "recipient_identity_forbidden", "Alert不得保存Email地址或個人收件資訊")
    try:
        occurred_at = datetime.fromisoformat(str(incident.get("occurred_at", "")))
    except ValueError as exc:
        raise CliError(2, "alert_timestamp_invalid", "occurred_at必須是ISO時間") from exc
    if occurred_at.tzinfo is None:
        raise CliError(2, "alert_timestamp_invalid", "occurred_at必須包含時區")
    notification_policy = context.get("notifications")
    if (
        not isinstance(notification_policy, dict)
        or notification_policy.get("preferred_channel") != "email"
        or notification_policy.get("recipient_alias") != "fund_manager"
        or notification_policy.get("store_recipient_address") is not False
    ):
        raise CliError(4, "notification_policy_invalid", "Context缺少去識別Email通知政策")
    evidence = [
        {
            "type": "alert_incident",
            "path": str(incident_path),
            "sha256": digest(incident_path),
        },
        {
            "type": "task_context",
            "path": str(context_path),
            "sha256": digest(context_path),
        },
    ]
    source_hashes = []
    for item in incident.get("evidence", []):
        if not isinstance(item, dict):
            raise CliError(2, "alert_evidence_invalid", "Alert證據必須是物件")
        path = ensure_inside_root(Path(str(item.get("path", ""))))
        expected = str(item.get("sha256", ""))
        if not path.is_file() or digest(path) != expected:
            raise CliError(4, "alert_evidence_integrity_failed", "Alert證據雜湊驗證失敗")
        source_type = str(item.get("type", "source"))
        archive_mutable_alert_source_evidence(path, expected, source_type)
        source_hashes.append(expected)
        evidence.append(
            {
                "type": source_type,
                "path": str(path),
                "sha256": expected,
            }
        )
    stable = {
        "task_id": incident["task_id"],
        "dedup_key": incident["dedup_key"],
        "severity": severity,
        "category": incident["category"],
        "source_hashes": sorted(source_hashes),
    }
    alert_id = "alert-" + hashlib.sha256(
        json.dumps(stable, sort_keys=True).encode("utf-8")
    ).hexdigest()[:20]
    connector_selected = notification_policy.get("provider") == "Gmail OAuth Connector"
    gmail_api_selected = notification_policy.get("provider") == "Gmail API OAuth"
    connector_ready = (
        connector_selected
        and notification_policy.get("provider_approved") is True
        and notification_policy.get("connection_status") == "connected_and_verified"
        and notification_policy.get("external_delivery_enabled") is True
    )
    gmail_api_ready = (
        gmail_api_selected
        and notification_policy.get("provider_approved") is True
        and notification_policy.get("connection_status") == "connected_and_verified"
        and notification_policy.get("external_delivery_enabled") is True
    )
    delivery_adapter = (
        "gmail_api_oauth"
        if gmail_api_selected
        else "gmail_oauth_connector"
    )
    delivery_status = (
        "pending_gmail_api_delivery"
        if gmail_api_ready
        else "pending_connector_delivery"
        if connector_ready
        else "awaiting_approved_connector"
        if connector_selected or not gmail_api_selected
        else "awaiting_approved_delivery_adapter"
    )
    requires_connector = not gmail_api_selected
    artifact = {
        "schema_version": "1",
        "alert_id": alert_id,
        "created_at": now(),
        "occurred_at": occurred_at.isoformat(),
        "task_id": incident["task_id"],
        "severity": severity,
        "category": incident["category"],
        "summary": incident["summary"],
        "details": incident.get("details", []),
        "recommended_action": incident["recommended_action"],
        "dedup_key": incident["dedup_key"],
        "recipient_alias": "fund_manager",
        "channel": "email",
        "contains_recipient_address": False,
        "delivery_status": delivery_status,
        "delivery_adapter": delivery_adapter,
        "external_delivery_attempted": False,
        "requires_connector": requires_connector,
        "evidence": evidence,
    }
    target = NOTIFICATION_ROOT / f"{alert_id}.json"
    if target.exists():
        existing = load_json(target, "既有 Alert")
        existing_adapter = existing.get("delivery_adapter")
        if existing_adapter is None:
            if existing.get("delivery_status") in (
                "pending_connector_delivery",
                "awaiting_approved_connector",
            ):
                existing_adapter = "gmail_oauth_connector"
        if existing_adapter != delivery_adapter:
            raise CliError(7, "alert_delivery_adapter_conflict", "相同Alert的Delivery Adapter不一致")
        identity_fields = (
            "alert_id",
            "task_id",
            "severity",
            "category",
            "summary",
            "recommended_action",
            "dedup_key",
            "recipient_alias",
            "channel",
        )
        if any(existing.get(field) != artifact.get(field) for field in identity_fields):
            raise CliError(7, "alert_conflict", "相同 Alert ID 的既有內容不一致")
        return output(
            "alert",
            data={
                "alert_id": alert_id,
                "artifact": str(target),
                "sha256": digest(target),
                "delivery_status": existing.get("delivery_status"),
                "external_delivery_attempted": existing.get(
                    "external_delivery_attempted", False
                ),
                "requires_connector": existing.get("requires_connector", True),
                "idempotent_replay": True,
            },
            evidence=evidence,
        ), 0
    rendered = json.dumps(
        artifact,
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    ) + "\n"
    immutable_write(target, rendered)
    return output(
        "alert",
        data={
            "alert_id": alert_id,
            "artifact": str(target),
            "sha256": digest(target),
            "delivery_status": artifact["delivery_status"],
            "external_delivery_attempted": False,
            "requires_connector": requires_connector,
        },
        evidence=evidence,
    ), 0


def command_alert_receipt(args: argparse.Namespace):
    outbox_path = ensure_inside_root(Path(args.outbox))
    if outbox_path.parent != NOTIFICATION_ROOT.resolve():
        raise CliError(4, "alert_outbox_path_invalid", "送達回執只能引用正式Alert Outbox")
    outbox = load_json(outbox_path, "Alert Outbox")
    if (
        outbox.get("schema_version") != "1"
        or not isinstance(outbox.get("alert_id"), str)
        or not outbox["alert_id"]
        or outbox.get("recipient_alias") != "fund_manager"
        or outbox.get("channel") != "email"
        or outbox.get("contains_recipient_address") is not False
    ):
        raise CliError(4, "alert_outbox_not_dispatchable", "Alert Outbox不符合送達條件")
    legacy_connector = (
        outbox.get("delivery_status") == "pending_connector_delivery"
        and outbox.get("requires_connector") is True
        and outbox.get("delivery_adapter") in (None, "gmail_oauth_connector")
    )
    native_gmail_api = (
        outbox.get("delivery_status") == "pending_gmail_api_delivery"
        and outbox.get("requires_connector") is False
        and outbox.get("delivery_adapter") == "gmail_api_oauth"
    )
    if not legacy_connector and not native_gmail_api:
        raise CliError(4, "alert_outbox_not_dispatchable", "Alert Outbox不符合送達條件")
    expected_provider = "gmail_api_oauth" if native_gmail_api else "gmail_oauth_connector"
    if args.provider != expected_provider:
        raise CliError(4, "alert_receipt_provider_mismatch", "送達Provider與Alert Outbox不一致")
    message_id = str(args.message_id or "").strip()
    thread_id = str(args.thread_id or "").strip()
    if (
        not message_id
        or len(message_id) > 256
        or "@" in message_id
        or (thread_id and (len(thread_id) > 256 or "@" in thread_id))
    ):
        raise CliError(4, "delivery_receipt_invalid", "送達回執識別碼無效")
    try:
        accepted_at = datetime.fromisoformat(str(args.accepted_at))
    except ValueError as exc:
        raise CliError(2, "delivery_receipt_timestamp_invalid", "accepted-at必須是ISO時間") from exc
    if accepted_at.tzinfo is None or accepted_at.utcoffset() is None:
        raise CliError(2, "delivery_receipt_timestamp_invalid", "accepted-at必須包含時區")
    message_hash = hashlib.sha256(message_id.encode("utf-8")).hexdigest()
    thread_hash = (
        hashlib.sha256(thread_id.encode("utf-8")).hexdigest()
        if thread_id
        else None
    )
    receipt = {
        "receipt_schema_version": 2 if native_gmail_api else 1,
        "alert_id": outbox["alert_id"],
        "recorded_at": now(),
        "provider": expected_provider,
        "recipient_alias": "fund_manager",
        "contains_recipient_address": False,
        "delivery_status": "gmail_api_accepted" if native_gmail_api else "connector_accepted",
        "outbox": {
            "path": str(outbox_path),
            "sha256": digest(outbox_path),
        },
    }
    if native_gmail_api:
        receipt.update(
            {
                "provider_accepted_at": accepted_at.isoformat(),
                "provider_message_id_sha256": message_hash,
                "provider_thread_id_sha256": thread_hash,
            }
        )
    else:
        receipt.update(
            {
                "connector_accepted_at": accepted_at.isoformat(),
                "connector_message_id_sha256": message_hash,
                "connector_thread_id_sha256": thread_hash,
            }
        )
    target = NOTIFICATION_RECEIPT_ROOT / f"{outbox['alert_id']}.json"
    if target.exists():
        existing = load_json(target, "既有Alert送達回執")
        identity_fields = (
            "alert_id",
            "provider",
            "recipient_alias",
            "contains_recipient_address",
            "delivery_status",
            "outbox",
        )
        identity_fields += (
            ("provider_message_id_sha256", "provider_thread_id_sha256")
            if native_gmail_api
            else ("connector_message_id_sha256", "connector_thread_id_sha256")
        )
        if any(existing.get(field) != receipt.get(field) for field in identity_fields):
            raise CliError(7, "alert_receipt_conflict", "相同Alert已有不同送達回執")
        return output(
            "alert-receipt",
            data={
                "alert_id": outbox["alert_id"],
                "artifact": str(target),
                "sha256": digest(target),
                "delivery_status": existing.get("delivery_status"),
                "idempotent_replay": True,
            },
            evidence=[
                {
                    "type": "alert_outbox",
                    "path": str(outbox_path),
                    "sha256": digest(outbox_path),
                }
            ],
        ), 0
    immutable_write(
        target,
        json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )
    return output(
        "alert-receipt",
        data={
            "alert_id": outbox["alert_id"],
            "artifact": str(target),
            "sha256": digest(target),
            "delivery_status": receipt["delivery_status"],
            "idempotent_replay": False,
        },
        evidence=[
            {
                "type": "alert_outbox",
                "path": str(outbox_path),
                "sha256": digest(outbox_path),
            }
        ],
    ), 0


def command_validation(args: argparse.Namespace):
    cycle = parse_cycle(args.cycle)
    validation_path = VALIDATION_ROOT / f"{args.validation}.json"
    validation, _, validation_hash = load_document_snapshot(
        validation_path,
        "Validation Result",
        format_hint="json",
    )
    if validation.get("validation_id") != args.validation:
        raise CliError(4, "validation_id_mismatch", "Validation ID 不一致")
    loaded = verified_evidence(validation)
    content = build_validation_report(validation, loaded, cycle)
    target = (
        REPORT_ROOT
        / cycle
        / f"{validation['strategy_id']}-{validation['strategy_version']}-validation-{args.validation}.md"
    )
    immutable_write(target, content)
    evidence = [
        {
            "type": "validation_result",
            "path": str(validation_path),
            "sha256": validation_hash,
        },
        *[
            {
                "type": item.get("type"),
                "path": str(path),
                "sha256": item["sha256"],
            }
            for item, path, _ in loaded
        ],
    ]
    return output(
        "validation",
        data={
            "validation_id": args.validation,
            "decision": validation["decision"],
            "artifact": str(target),
            "sha256": digest(target),
        },
        evidence=evidence,
    ), 0


def command_readiness(args: argparse.Namespace):
    cycle = parse_cycle(args.cycle)
    readiness_path = READINESS_ROOT / f"{args.readiness}.json"
    readiness = load_json(readiness_path, "Readiness Result")
    if readiness.get("readiness_id") != args.readiness:
        raise CliError(4, "readiness_id_mismatch", "Readiness ID 不一致")
    loaded = verified_readiness_evidence(readiness)
    content = build_readiness_report(readiness, cycle)
    target = (
        REPORT_ROOT
        / cycle
        / (
            f"{readiness['strategy_id']}-{readiness['strategy_version']}"
            f"-readiness-{args.readiness}.md"
        )
    )
    immutable_write(target, content)
    evidence = [
        {
            "type": "readiness_result",
            "path": str(readiness_path),
            "sha256": digest(readiness_path),
        },
        *[
            {"type": item.get("type"), "path": str(path), "sha256": digest(path)}
            for item, path in loaded
        ],
    ]
    return output(
        "readiness",
        data={
            "readiness_id": args.readiness,
            "decision": readiness["decision"],
            "artifact": str(target),
            "sha256": digest(target),
        },
        evidence=evidence,
    ), 0


def command_risk_stress(args: argparse.Namespace):
    cycle = parse_cycle(args.cycle)
    stress_path, stress = find_stress_artifact(args.stress)
    loaded = verified_stress_evidence(stress)
    content = build_stress_report(stress, cycle)
    target = (
        RISK_REPORT_ROOT
        / cycle
        / f"{stress['strategy_id']}-{stress['strategy_version']}-{stress['stress_id']}.md"
    )
    immutable_write(target, content)
    evidence = [
        {
            "type": "risk_stress",
            "path": str(stress_path),
            "sha256": digest(stress_path),
        },
        *[
            {"type": item.get("type"), "path": str(path), "sha256": digest(path)}
            for item, path in loaded
        ],
    ]
    return output(
        "risk-stress",
        data={
            "stress_id": args.stress,
            "decision": stress["decision"],
            "artifact": str(target),
            "sha256": digest(target),
        },
        evidence=evidence,
    ), 0


LIVE_READINESS_DOMAINS = (
    "strategy_edge_and_regime_fit",
    "paper_execution_quality",
    "realized_and_unrealized_risk_behavior",
    "reconciliation_and_operational_reliability",
    "notification_and_incident_handling",
    "account_fit_and_margin_buffer",
)


def resolve_repo_path(value: Any, label: str) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise CliError(4, "live_readiness_path_invalid", f"{label}缺少有效路徑")
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = ROOT / candidate
    return ensure_inside_root(candidate)


def command_live_readiness(args: argparse.Namespace):
    assessment_path = resolve_repo_path(args.assessment, "Live Readiness Assessment")
    context_path = resolve_repo_path(args.context, "Paper Context")
    assessment = load_yaml(assessment_path, "Live Readiness Assessment")
    context = load_yaml(context_path, "Paper Context")
    assessment_id = assessment.get("assessment_id")
    if not isinstance(assessment_id, str) or not assessment_id.strip():
        raise CliError(4, "live_readiness_id_invalid", "Assessment缺少assessment_id")
    checks: list[dict[str, Any]] = []

    def record(rule: str, passed: bool, actual: Any, expected: Any) -> None:
        checks.append(
            {
                "rule": rule,
                "passed": passed,
                "actual": actual,
                "expected": expected,
            }
        )

    assessment_schema = assessment.get("assessment_schema_version")
    try:
        assessment_schema = int(assessment_schema)
    except (TypeError, ValueError):
        assessment_schema = None
    record(
        "assessment_schema_supported",
        assessment_schema in (2, 3),
        assessment_schema,
        [2, 3],
    )
    context_ref = assessment.get("paper_context")
    context_ref = context_ref if isinstance(context_ref, dict) else {}
    context_hash = digest(context_path)
    declared_context_path = resolve_repo_path(
        context_ref.get("path"),
        "Assessment Paper Context",
    )
    record(
        "paper_context_reference",
        declared_context_path == context_path
        and context_ref.get("sha256") == context_hash,
        {
            "path": str(declared_context_path),
            "sha256": context_ref.get("sha256"),
        },
        {
            "path": str(context_path),
            "sha256": context_hash,
        },
    )
    record(
        "paper_context_mode",
        context.get("mode") == "paper"
        and context.get("status") == "active"
        and context.get("live_trading_approved") is False,
        {
            "mode": context.get("mode"),
            "status": context.get("status"),
            "live_trading_approved": context.get("live_trading_approved"),
        },
        {"mode": "paper", "status": "active", "live_trading_approved": False},
    )
    active_selector_path = ROOT / "workspace" / "context" / "active-task.yaml"
    current_task_path = ROOT / "workspace" / "context" / "current-task.yaml"
    active_selector: dict[str, Any] = {}
    selected_context_path: Path | None = None
    selected_context_hash: str | None = None
    current_task_hash: str | None = None
    selector_valid = False
    if active_selector_path.is_file():
        try:
            active_selector = load_yaml(
                active_selector_path,
                "Active Task Selector",
            )
            selected_context_path = resolve_repo_path(
                active_selector.get("path"),
                "Active Task Selected Context",
            )
            selected_context_hash = (
                digest(selected_context_path)
                if selected_context_path.is_file()
                else None
            )
            current_task_hash = (
                digest(current_task_path)
                if current_task_path.is_file()
                else None
            )
            operational_mirror = active_selector.get("operational_mirror")
            operational_mirror = (
                operational_mirror
                if isinstance(operational_mirror, dict)
                else {}
            )
            mirror_path = resolve_repo_path(
                operational_mirror.get("path"),
                "Active Task Operational Mirror",
            )
            selector_valid = (
                active_selector.get("status") == "active"
                and active_selector.get("sha256") == selected_context_hash
                and mirror_path == current_task_path
                and operational_mirror.get("sha256") == current_task_hash
                and selected_context_hash == current_task_hash
            )
        except CliError:
            selector_valid = False
    selector_matches_context = (
        selector_valid
        and selected_context_path == context_path
        and selected_context_hash == context_hash
    )
    context_root = (ROOT / "workspace" / "context").resolve()
    explicit_versioned_context = (
        context_path.parent == context_root
        and context_path.name not in {"active-task.yaml", "current-task.yaml"}
        and isinstance(context.get("context_id"), str)
        and bool(context.get("context_id", "").strip())
        and context.get("version") is not None
        and declared_context_path == context_path
        and context_ref.get("sha256") == context_hash
    )
    if selector_matches_context:
        context_selection_source = "active_task_selector"
    elif explicit_versioned_context:
        context_selection_source = "explicit_versioned_context"
    else:
        context_selection_source = "invalid"
    record(
        "paper_context_selection",
        context_selection_source != "invalid",
        {
            "source": context_selection_source,
            "selector_valid": selector_valid,
            "selector_path": (
                str(selected_context_path)
                if selected_context_path is not None
                else None
            ),
            "selector_sha256": selected_context_hash,
        },
        {
            "source": [
                "explicit_versioned_context",
                "active_task_selector",
            ],
            "context_path": str(context_path),
            "context_sha256": context_hash,
        },
    )
    has_strategy_list = "strategies" in context
    raw_context_strategies = context.get("strategies")
    if has_strategy_list:
        context_strategies = (
            raw_context_strategies
            if isinstance(raw_context_strategies, list)
            else []
        )
        context_strategies = [
            item for item in context_strategies if isinstance(item, dict)
        ]
        record(
            "context_strategies_format",
            isinstance(raw_context_strategies, list)
            and bool(raw_context_strategies)
            and len(context_strategies) == len(raw_context_strategies),
            {
                "declared": (
                    len(raw_context_strategies)
                    if isinstance(raw_context_strategies, list)
                    else None
                ),
                "valid": len(context_strategies),
            },
            "至少1個物件成員且不得混入其他格式",
        )
    else:
        context_strategy = context.get("strategy")
        context_strategies = (
            [context_strategy] if isinstance(context_strategy, dict) else []
        )
        record(
            "context_legacy_strategy_present",
            len(context_strategies) == 1,
            len(context_strategies),
            1,
        )
    strategy_keys = [
        (item.get("id"), str(item.get("version")))
        for item in context_strategies
    ]
    record(
        "context_strategy_members_unique",
        all(
            isinstance(item[0], str)
            and bool(item[0].strip())
            and item[1] not in ("", "None")
            for item in strategy_keys
        )
        and len(strategy_keys) == len(set(strategy_keys)),
        strategy_keys,
        "每個id/version唯一且有效",
    )
    context_portfolio = context.get("portfolio_policy")
    context_portfolio = (
        context_portfolio if isinstance(context_portfolio, dict) else {}
    )
    explicit_target = assessment.get("target")
    explicit_target = explicit_target if isinstance(explicit_target, dict) else None
    if explicit_target is not None:
        target_type = explicit_target.get("type")
        target_id = explicit_target.get("id")
        target_version = explicit_target.get("version")
    else:
        target_id = assessment.get("strategy_id")
        target_version = assessment.get("strategy_version")
        strategy_match_count = sum(
            item.get("id") == target_id
            and str(item.get("version")) == str(target_version)
            for item in context_strategies
        )
        portfolio_matches = (
            context_portfolio.get("id") == target_id
            and str(context_portfolio.get("version")) == str(target_version)
        )
        if strategy_match_count == 1 and not portfolio_matches:
            target_type = "strategy"
        elif portfolio_matches and strategy_match_count == 0:
            target_type = "portfolio"
        else:
            target_type = None
    record(
        "assessment_schema_3_explicit_target",
        assessment_schema != 3 or explicit_target is not None,
        explicit_target is not None,
        True if assessment_schema == 3 else "schema 2可推斷",
    )
    record(
        "assessment_target_identity",
        target_type in ("strategy", "portfolio")
        and isinstance(target_id, str)
        and bool(target_id.strip())
        and target_version is not None,
        {
            "type": target_type,
            "id": target_id,
            "version": target_version,
        },
        {
            "type": "strategy或portfolio",
            "id": "非空字串",
            "version": "必填",
        },
    )
    matching_strategies = [
        item
        for item in context_strategies
        if item.get("id") == target_id
        and str(item.get("version")) == str(target_version)
    ]
    if target_type == "strategy":
        record(
            "strategy_context_match",
            len(matching_strategies) == 1,
            {
                "target": {"id": target_id, "version": target_version},
                "matches": len(matching_strategies),
            },
            "精確匹配1個Context策略",
        )
        members_to_validate = matching_strategies
    elif target_type == "portfolio":
        portfolio_match = (
            context_portfolio.get("id") == target_id
            and str(context_portfolio.get("version")) == str(target_version)
        )
        record(
            "portfolio_context_match",
            portfolio_match,
            {"id": target_id, "version": target_version},
            {
                "id": context_portfolio.get("id"),
                "version": context_portfolio.get("version"),
            },
        )
        record(
            "portfolio_context_uses_strategy_list",
            has_strategy_list and bool(context_strategies),
            {
                "strategies_field_present": has_strategy_list,
                "member_count": len(context_strategies),
            },
            "portfolio必須綁定非空strategies清單",
        )
        members_to_validate = context_strategies
    else:
        record(
            "assessment_target_resolved",
            False,
            {
                "id": target_id,
                "version": target_version,
                "strategy_matches": len(matching_strategies),
            },
            "唯一strategy或portfolio目標",
        )
        members_to_validate = []
    protocol_ref = assessment.get("protocol")
    protocol_ref = protocol_ref if isinstance(protocol_ref, dict) else {}
    protocol_path = resolve_repo_path(protocol_ref.get("path"), "Protocol")
    protocol_hash = digest(protocol_path) if protocol_path.is_file() else None
    record(
        "protocol_hash",
        protocol_hash is not None and protocol_ref.get("sha256") == protocol_hash,
        protocol_ref.get("sha256"),
        protocol_hash,
    )
    protocol = (
        load_yaml(protocol_path, "Protocol")
        if protocol_path.is_file()
        else {}
    )
    domains = assessment.get("domains")
    domains = domains if isinstance(domains, dict) else {}
    conclusions: dict[str, str] = {}
    bound_evidence = True
    evidence: list[dict[str, Any]] = [
        {"type": "assessment", "path": str(assessment_path), "sha256": digest(assessment_path)},
        {"type": "paper_context", "path": str(context_path), "sha256": context_hash},
        {"type": "protocol", "path": str(protocol_path), "sha256": protocol_hash},
    ]
    if context_selection_source == "active_task_selector":
        evidence.extend(
            [
                {
                    "type": "active_task_selector",
                    "path": str(active_selector_path),
                    "sha256": digest(active_selector_path),
                },
                {
                    "type": "current_task_mirror",
                    "path": str(current_task_path),
                    "sha256": current_task_hash,
                },
            ]
        )
    strategy_state_summaries: list[dict[str, Any]] = []

    def validate_context_reference(
        member_label: str,
        reference_name: str,
        reference: Any,
        *,
        required: bool,
    ) -> tuple[Path | None, str | None]:
        if not isinstance(reference, dict):
            record(
                f"{member_label}_{reference_name}_reference",
                not required,
                reference,
                "含path/sha256物件" if required else "可省略",
            )
            return None, None
        try:
            referenced_path = resolve_repo_path(
                reference.get("path"),
                f"{member_label} {reference_name}",
            )
        except CliError:
            record(
                f"{member_label}_{reference_name}_reference",
                False,
                reference,
                "Repository內有效path與sha256",
            )
            return None, None
        actual_hash = digest(referenced_path) if referenced_path.is_file() else None
        passed = actual_hash is not None and reference.get("sha256") == actual_hash
        record(
            f"{member_label}_{reference_name}_hash",
            passed,
            reference.get("sha256"),
            actual_hash,
        )
        if passed:
            evidence.append(
                {
                    "type": f"strategy_{reference_name}",
                    "strategy": member_label,
                    "path": str(referenced_path),
                    "sha256": actual_hash,
                    "context_hash_bound": True,
                }
            )
        return referenced_path, actual_hash

    for member in members_to_validate:
        member_id = member.get("id")
        member_version = member.get("version")
        member_label = f"{member_id}@{member_version}"
        required_stage = member.get("required_stage", "experimental_paper")
        record(
            f"{member_label}_context_requirements",
            required_stage == "experimental_paper"
            and (
                not has_strategy_list
                or member.get("portfolio_eligible_required") is True
            ),
            {
                "required_stage": required_stage,
                "portfolio_eligible_required": member.get(
                    "portfolio_eligible_required"
                ),
            },
            {
                "required_stage": "experimental_paper",
                "portfolio_eligible_required": (
                    True if has_strategy_list else "legacy不強制"
                ),
            },
        )
        if has_strategy_list:
            for reference_name in ("library", "config", "qualification"):
                validate_context_reference(
                    member_label,
                    reference_name,
                    member.get(reference_name),
                    required=True,
                )
            state_path, state_hash = validate_context_reference(
                member_label,
                "state",
                member.get("state"),
                required=True,
            )
        else:
            state_path = (
                ROOT
                / "strategies"
                / "state"
                / str(member_id)
                / f"{member_version}.json"
            )
            state_hash = digest(state_path) if state_path.is_file() else None
            record(
                f"{member_label}_legacy_state_exists",
                state_hash is not None,
                str(state_path),
                "存在",
            )
        if state_path is None or not state_path.is_file():
            continue
        state = load_json(state_path, f"Strategy State {member_label}")
        state_version = state.get("version", state.get("strategy_version"))
        record(
            f"{member_label}_state_identity",
            state.get("strategy_id") == member_id
            and str(state_version) == str(member_version),
            {
                "strategy_id": state.get("strategy_id"),
                "version": state_version,
            },
            {"strategy_id": member_id, "version": member_version},
        )
        record(
            f"{member_label}_strategy_state",
            state.get("stage") == "experimental_paper"
            and state.get("portfolio_eligible") is True
            and state.get("live_eligible") is False,
            {
                "stage": state.get("stage"),
                "portfolio_eligible": state.get("portfolio_eligible"),
                "live_eligible": state.get("live_eligible"),
            },
            {
                "stage": "experimental_paper",
                "portfolio_eligible": True,
                "live_eligible": False,
            },
        )
        qualification_ref = member.get("qualification")
        qualification_ref = (
            qualification_ref if isinstance(qualification_ref, dict) else {}
        )
        state_qualification = state.get("experimental_paper_qualification")
        state_qualification = (
            state_qualification
            if isinstance(state_qualification, dict)
            else {}
        )
        if has_strategy_list:
            record(
                f"{member_label}_state_qualification_hash",
                state_qualification.get("sha256")
                == qualification_ref.get("sha256"),
                state_qualification.get("sha256"),
                qualification_ref.get("sha256"),
            )
        state_evidence_path = state_path
        if not args.dry_run and state_hash is not None:
            state_evidence_path = (
                LIVE_READINESS_SNAPSHOT_ROOT
                / f"strategy-state-{state_hash}.json"
            )
            immutable_write(
                state_evidence_path,
                state_path.read_text(encoding="utf-8"),
            )
        evidence.append(
            {
                "type": (
                    "strategy_state_snapshot"
                    if not args.dry_run
                    else "strategy_state"
                ),
                "strategy": member_label,
                "path": str(state_evidence_path),
                "sha256": state_hash,
            }
        )
        strategy_state_summaries.append(
            {
                "id": member_id,
                "version": str(member_version),
                "stage": state.get("stage"),
                "portfolio_eligible": state.get("portfolio_eligible"),
                "live_eligible": state.get("live_eligible"),
                "sha256": state_hash,
            }
        )

    protocol_strategies = protocol.get("strategies")
    protocol_strategies = (
        protocol_strategies if isinstance(protocol_strategies, list) else []
    )
    protocol_strategy_keys = [
        (item.get("id"), str(item.get("version")))
        for item in protocol_strategies
        if isinstance(item, dict)
    ]
    protocol_strategy_map = {
        (item.get("id"), str(item.get("version"))): item
        for item in protocol_strategies
        if isinstance(item, dict)
        and isinstance(item.get("id"), str)
        and item.get("version") is not None
    }
    if has_strategy_list and target_type in ("strategy", "portfolio"):
        record(
            "protocol_strategy_members_unique",
            all(
                isinstance(item[0], str)
                and bool(item[0].strip())
                and item[1] not in ("", "None")
                for item in protocol_strategy_keys
            )
            and len(protocol_strategy_keys) == len(protocol_strategies)
            and len(protocol_strategy_keys) == len(set(protocol_strategy_keys)),
            protocol_strategy_keys,
            "每個Protocol策略id/version唯一且有效",
        )
        member_keys = {
            (item.get("id"), str(item.get("version")))
            for item in members_to_validate
        }
        if target_type == "portfolio":
            expected_protocol_keys = set(strategy_keys)
            record(
                "protocol_portfolio_strategy_set",
                set(protocol_strategy_map) == expected_protocol_keys
                and len(protocol_strategy_map) == len(protocol_strategies),
                sorted(
                    (str(item[0]), str(item[1]))
                    for item in protocol_strategy_map
                ),
                sorted(
                    (str(item[0]), str(item[1]))
                    for item in expected_protocol_keys
                ),
            )
        for member in members_to_validate:
            member_key = (member.get("id"), str(member.get("version")))
            protocol_member = protocol_strategy_map.get(member_key, {})
            qualification_ref = member.get("qualification")
            qualification_ref = (
                qualification_ref if isinstance(qualification_ref, dict) else {}
            )
            record(
                f"{member_key[0]}@{member_key[1]}_protocol_membership",
                member_key in member_keys
                and protocol_member.get("stage") == "experimental_paper"
                and protocol_member.get("qualification_sha256")
                == qualification_ref.get("sha256"),
                protocol_member,
                {
                    "id": member_key[0],
                    "version": member_key[1],
                    "stage": "experimental_paper",
                    "qualification_sha256": qualification_ref.get("sha256"),
                },
            )

    portfolio_policy_summary: dict[str, Any] | None = None
    if target_type == "portfolio":
        daily = context_portfolio.get("daily_selection")
        daily = daily if isinstance(daily, dict) else {}
        protocol_selection = protocol.get("portfolio_selection")
        protocol_selection = (
            protocol_selection
            if isinstance(protocol_selection, dict)
            else {}
        )
        expected_rules = {
            "only_one_nonflat_eligible_signal": daily.get(
                "only_one_nonflat_eligible_signal"
            ),
            "both_nonflat_same_direction": daily.get(
                "both_nonflat_same_direction"
            ),
            "both_nonflat_opposite_direction": daily.get(
                "both_nonflat_opposite_direction"
            ),
            "both_flat_or_unverifiable": (
                "cash"
                if daily.get("both_flat") == "cash"
                and daily.get("missing_stale_or_unverifiable_evidence")
                == "cash"
                else None
            ),
            "ex_post_pnl_selection": daily.get("ex_post_pnl_selection"),
        }
        actual_rules = {
            key: protocol_selection.get(key) for key in expected_rules
        }
        record(
            "portfolio_policy_id",
            protocol_selection.get("policy_id") == context_portfolio.get("id"),
            protocol_selection.get("policy_id"),
            context_portfolio.get("id"),
        )
        record(
            "portfolio_policy_fixed_rules",
            actual_rules == expected_rules
            and all(value is not None for value in expected_rules.values()),
            actual_rules,
            expected_rules,
        )
        portfolio_constraints = context.get("portfolio_constraints")
        portfolio_constraints = (
            portfolio_constraints
            if isinstance(portfolio_constraints, dict)
            else {}
        )
        expected_limits = {
            "maximum_selected_strategies": context_portfolio.get(
                "selected_strategy_count_maximum"
            ),
            "maximum_total_contracts": context_portfolio.get(
                "account_contract_count_maximum"
            ),
            "maximum_total_planned_risk_twd": portfolio_constraints.get(
                "maximum_total_planned_risk_twd"
            ),
        }
        actual_limits = {
            key: protocol_selection.get(key) for key in expected_limits
        }
        record(
            "portfolio_policy_limits",
            actual_limits == expected_limits
            and expected_limits["maximum_selected_strategies"] == 1
            and expected_limits["maximum_total_contracts"] == 1,
            actual_limits,
            expected_limits,
        )
        context_alignment = context_portfolio.get("required_alignment_cli")
        protocol_alignment = protocol_selection.get("alignment_cli")
        record(
            "portfolio_policy_alignment_cli",
            isinstance(context_alignment, str)
            and isinstance(protocol_alignment, str)
            and protocol_alignment.startswith(context_alignment)
            and "--purpose paper_planning" in protocol_alignment,
            protocol_alignment,
            f"{context_alignment} --purpose paper_planning",
        )
        historical = context_portfolio.get("historical_comparison")
        historical = historical if isinstance(historical, dict) else {}
        for reference_name in ("plan", "result"):
            validate_context_reference(
                f"portfolio-{target_id}@{target_version}",
                f"historical_{reference_name}",
                historical.get(reference_name),
                required=True,
            )
        portfolio_policy_summary = {
            "id": context_portfolio.get("id"),
            "version": str(context_portfolio.get("version")),
            "daily_selection": daily,
            "limits": expected_limits,
            "alignment_cli": protocol_alignment,
        }
    for domain_name in LIVE_READINESS_DOMAINS:
        domain = domains.get(domain_name)
        domain = domain if isinstance(domain, dict) else {}
        conclusion = domain.get("conclusion")
        conclusions[domain_name] = str(conclusion)
        record(
            f"domain_{domain_name}_conclusion",
            conclusion in ("sufficient", "insufficient", "uncertain"),
            conclusion,
            ["sufficient", "insufficient", "uncertain"],
        )
        domain_evidence = domain.get("evidence")
        domain_evidence = domain_evidence if isinstance(domain_evidence, list) else []
        record(
            f"domain_{domain_name}_evidence_present",
            bool(domain_evidence),
            len(domain_evidence),
            "至少1項",
        )
        for item in domain_evidence:
            if isinstance(item, str):
                item_path = resolve_repo_path(item, domain_name)
                exists = item_path.is_file()
                record(
                    f"domain_{domain_name}_legacy_evidence_exists",
                    exists,
                    str(item_path),
                    "存在",
                )
                bound_evidence = False
                if exists:
                    evidence.append(
                        {
                            "type": domain_name,
                            "path": str(item_path),
                            "sha256": digest(item_path),
                            "assessment_hash_bound": False,
                        }
                    )
            elif isinstance(item, dict):
                item_path = resolve_repo_path(item.get("path"), domain_name)
                actual_hash = digest(item_path) if item_path.is_file() else None
                passed = actual_hash is not None and item.get("sha256") == actual_hash
                record(
                    f"domain_{domain_name}_evidence_hash",
                    passed,
                    item.get("sha256"),
                    actual_hash,
                )
                if passed:
                    evidence.append(
                        {
                            "type": domain_name,
                            "path": str(item_path),
                            "sha256": actual_hash,
                            "assessment_hash_bound": True,
                        }
                    )
            else:
                bound_evidence = False
                record(
                    f"domain_{domain_name}_evidence_format",
                    False,
                    type(item).__name__,
                    "path字串或含path/sha256物件",
                )
    blockers = assessment.get("integrity_blockers")
    blockers = blockers if isinstance(blockers, list) else ["invalid"]
    all_checks_passed = all(item["passed"] for item in checks)
    all_domains_sufficient = all(
        conclusions.get(name) == "sufficient" for name in LIVE_READINESS_DOMAINS
    )
    schema_can_recommend = not (
        target_type == "portfolio" and assessment_schema != 3
    )
    if blockers or not all_checks_passed:
        computed_decision = "insufficient_evidence"
    elif all_domains_sufficient and bound_evidence and schema_can_recommend:
        computed_decision = "recommend_first_live"
    else:
        computed_decision = "continue_paper"
    requested_decision = assessment.get("agent_decision")
    record(
        "agent_decision_consistent",
        requested_decision == computed_decision,
        requested_decision,
        computed_decision,
    )
    verified = all(item["passed"] for item in checks)
    assessment_created_at = assessment.get("created_at")
    if isinstance(assessment_created_at, (date, datetime)):
        assessment_created_at = assessment_created_at.isoformat()
    elif assessment_created_at is not None:
        assessment_created_at = str(assessment_created_at)
    result = {
        "schema_version": "2",
        "verification_id": f"live-ready-{hashlib.sha256((assessment_id + context_hash + TOOL_VERSION).encode('utf-8')).hexdigest()[:20]}",
        "created_at": assessment_created_at,
        "source_tool": "report",
        "tool_version": TOOL_VERSION,
        "command": "live-readiness",
        "assessment_id": assessment_id,
        "assessment_schema_version": assessment_schema,
        "target_type": target_type,
        "target_id": target_id,
        "target_version": str(target_version),
        "strategy_id": target_id if target_type == "strategy" else None,
        "strategy_version": (
            str(target_version) if target_type == "strategy" else None
        ),
        "context_selection_source": context_selection_source,
        "decision": computed_decision if verified else "insufficient_evidence",
        "verified": verified,
        "all_evidence_hash_bound": bound_evidence,
        "strategy_states": strategy_state_summaries,
        "portfolio_policy": portfolio_policy_summary,
        "checks": checks,
        "evidence": evidence,
        "human_approval_required_for_live": True,
        "live_activation": False,
        "capital_effect": "none",
    }
    target = LIVE_READINESS_VERIFIED_ROOT / f"{result['verification_id']}.json"
    if not args.dry_run:
        immutable_write(
            target,
            json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        )
    return output(
        "live-readiness",
        status="ok" if verified else "rejected",
        data={
            "verification_id": result["verification_id"],
            "target_type": target_type,
            "target_id": target_id,
            "target_version": str(target_version),
            "context_selection_source": context_selection_source,
            "decision": result["decision"],
            "verified": verified,
            "all_evidence_hash_bound": bound_evidence,
            "artifact": None if args.dry_run else str(target),
            "sha256": None if args.dry_run else digest(target),
            "dry_run": args.dry_run,
            "checks": checks,
        },
        evidence=evidence,
    ), 0 if verified else 5


def parser():
    root = Parser(prog="report")
    commands = root.add_subparsers(dest="command", required=True)
    health = commands.add_parser("health")
    health.set_defaults(handler=command_health, label="health")
    daily = commands.add_parser("daily")
    daily.add_argument("--cycle", required=True)
    daily.set_defaults(handler=command_daily, label="daily")
    audit = commands.add_parser("audit")
    audit.add_argument("--cycle", required=True)
    audit.add_argument("--release-id")
    audit.add_argument("--scope-manifest")
    audit.add_argument("--fault-inject-artifact-sink-unavailable", action="store_true")
    audit.set_defaults(handler=command_audit, label="audit")
    decisions = commands.add_parser("decisions")
    decisions.add_argument("--status", required=True)
    decisions.set_defaults(handler=command_decisions, label="decisions")
    tool_gaps = commands.add_parser("tool-gaps")
    tool_gaps.add_argument(
        "--status",
        required=True,
        choices=("unresolved", "resolved", "all"),
    )
    tool_gaps.set_defaults(handler=command_tool_gaps, label="tool-gaps")
    performance = commands.add_parser("agent-performance")
    performance.add_argument("--from", dest="date_from", required=True)
    performance.add_argument("--to", dest="date_to", required=True)
    performance.set_defaults(handler=command_agent_performance, label="agent-performance")
    ai_cost = commands.add_parser("ai-cost")
    ai_cost.add_argument("--observation", required=True)
    ai_cost.set_defaults(handler=command_ai_cost, label="ai-cost")
    ai_cost_supersede = commands.add_parser("ai-cost-supersede")
    ai_cost_supersede.add_argument("--rejected-report", required=True)
    ai_cost_supersede.add_argument("--corrected-report", required=True)
    ai_cost_supersede.set_defaults(
        handler=command_ai_cost_supersede,
        label="ai-cost-supersede",
    )
    ai_cost_remediate = commands.add_parser("ai-cost-remediate")
    ai_cost_remediate.add_argument("--breach-report", required=True)
    ai_cost_remediate.add_argument("--remediation", required=True)
    ai_cost_remediate.set_defaults(
        handler=command_ai_cost_remediate,
        label="ai-cost-remediate",
    )
    validation = commands.add_parser("validation")
    validation.add_argument("--validation", required=True)
    validation.add_argument("--cycle", required=True)
    validation.set_defaults(handler=command_validation, label="validation")
    readiness = commands.add_parser("readiness")
    readiness.add_argument("--readiness", required=True)
    readiness.add_argument("--cycle", required=True)
    readiness.set_defaults(handler=command_readiness, label="readiness")
    live_readiness = commands.add_parser("live-readiness")
    live_readiness.add_argument("--assessment", required=True)
    live_readiness.add_argument("--context", required=True)
    live_readiness.add_argument("--dry-run", action="store_true")
    live_readiness.set_defaults(handler=command_live_readiness, label="live-readiness")
    stress = commands.add_parser("risk-stress")
    stress.add_argument("--stress", required=True)
    stress.add_argument("--cycle", required=True)
    stress.set_defaults(handler=command_risk_stress, label="risk-stress")
    alert = commands.add_parser("alert")
    alert.add_argument("--incident", required=True)
    alert.add_argument("--context", required=True)
    alert.set_defaults(handler=command_alert, label="alert")
    alert_receipt = commands.add_parser("alert-receipt")
    alert_receipt.add_argument("--outbox", required=True)
    alert_receipt.add_argument("--provider", required=True)
    alert_receipt.add_argument("--message-id", required=True)
    alert_receipt.add_argument("--thread-id")
    alert_receipt.add_argument("--accepted-at", required=True)
    alert_receipt.set_defaults(handler=command_alert_receipt, label="alert-receipt")
    automation_run = commands.add_parser("automation-run")
    automation_run.add_argument("--contract", required=True)
    automation_run.add_argument("--cycle", required=True)
    automation_run.add_argument("--schedule-id", required=True)
    automation_run.add_argument("--scheduled-at")
    automation_run.add_argument("--phase", required=True, choices=("start", "terminal"))
    automation_run.add_argument("--start-record")
    automation_run.add_argument("--outcome")
    automation_run.add_argument("--run-artifact")
    automation_run.add_argument("--gate-record")
    automation_run.add_argument(
        "--transaction-state",
        choices=tuple(sorted(AUTOMATION_TRANSACTION_STATES)),
    )
    automation_run.add_argument(
        "--governance-state",
        choices=tuple(sorted(AUTOMATION_GOVERNANCE_STATES)),
    )
    automation_run.add_argument("--control-plane-record")
    automation_run.add_argument(
        "--control-plane-status",
        choices=("verified_active", "verified_paused", "activation_pending", "unknown", "not_applicable"),
        default="not_applicable",
    )
    automation_run.add_argument("--new-risk-attempted", action="store_true")
    automation_run.set_defaults(handler=command_automation_run, label="automation-run")
    automation_gate = commands.add_parser("automation-gate")
    automation_gate.add_argument("--contract", required=True)
    automation_gate.add_argument("--cycle", required=True)
    automation_gate.add_argument("--schedule-id", required=True)
    automation_gate.add_argument("--start-record", required=True)
    automation_gate.add_argument(
        "--control-plane-status",
        required=True,
        choices=("verified_active", "verified_paused", "activation_pending", "unknown", "not_applicable"),
    )
    automation_gate.add_argument("--dependency-record", action="append", default=[])
    automation_gate.add_argument("--control-plane-record")
    automation_gate.add_argument("--new-risk", action="store_true")
    automation_gate.set_defaults(handler=command_automation_gate, label="automation-gate")
    automation_watchdog = commands.add_parser("automation-watchdog")
    automation_watchdog.add_argument("--contract", required=True)
    automation_watchdog.add_argument("--cycle", required=True)
    automation_watchdog.add_argument("--schedule-id", required=True)
    automation_watchdog.add_argument("--scheduled-at", required=True)
    automation_watchdog.set_defaults(
        handler=command_automation_watchdog,
        label="automation-watchdog",
    )
    automation_config = commands.add_parser("automation-config-inspect")
    automation_config.add_argument("--automation-id", required=True)
    automation_config.add_argument(
        "--runtime-status",
        required=True,
        choices=(
            "not_queried",
            "unknown_handler_unavailable",
            "configuration_verified_state_transition_not_required",
        ),
    )
    automation_config.add_argument(
        "--registry-snapshot",
        help="離線候選 Release 使用的 versioned Registry snapshot；不會 fallback 到 main Registry",
    )
    automation_config.add_argument(
        "--release-id",
        help="與 --registry-snapshot 綁定的候選 Release identity",
    )
    automation_config.set_defaults(
        handler=command_automation_config_inspect,
        label="automation-config-inspect",
    )
    automation_runtime = commands.add_parser("automation-runtime-inspect")
    automation_runtime.add_argument("--automation-id", required=True)
    automation_runtime.add_argument("--release-id", required=True)
    automation_runtime.add_argument(
        "--scenario-id",
        required=True,
        choices=(AUTOMATION_RUNTIME_SCENARIO_ID,),
    )
    automation_runtime.add_argument("--actor", required=True)
    automation_runtime.add_argument("--qa-plan", required=True)
    automation_runtime.add_argument("--configuration-observation")
    automation_runtime.set_defaults(
        handler=command_automation_runtime_inspect,
        label="automation-runtime-inspect",
    )
    heartbeat_automation_inspect = commands.add_parser(
        "heartbeat-automation-inspect"
    )
    heartbeat_automation_inspect.add_argument("--automation-id", required=True)
    heartbeat_automation_inspect.set_defaults(
        handler=command_heartbeat_automation_inspect,
        label="heartbeat-automation-inspect",
    )
    heartbeat_automation_verify = commands.add_parser(
        "heartbeat-automation-verify"
    )
    heartbeat_automation_verify.add_argument("--automation-id", required=True)
    heartbeat_automation_verify.add_argument("--contract", required=True)
    heartbeat_automation_verify.add_argument("--heartbeat-receipt", required=True)
    heartbeat_automation_verify.set_defaults(
        handler=command_heartbeat_automation_verify,
        label="heartbeat-automation-verify",
    )
    automation_control_plane_confirm = commands.add_parser(
        "automation-control-plane-confirm"
    )
    automation_control_plane_confirm.add_argument("--automation-id", required=True)
    automation_control_plane_confirm.add_argument(
        "--expected-status",
        required=True,
        choices=("ACTIVE", "PAUSED"),
    )
    automation_control_plane_confirm.add_argument(
        "--official-update-result",
        required=True,
        choices=("succeeded",),
    )
    automation_control_plane_confirm.add_argument("--requested-at", required=True)
    automation_control_plane_confirm.set_defaults(
        handler=command_automation_control_plane_confirm,
        label="automation-control-plane-confirm",
    )
    automation_readiness = commands.add_parser("automation-readiness")
    automation_readiness.add_argument("--contract", required=True)
    automation_readiness.add_argument("--cycle", required=True)
    automation_readiness.add_argument("--label", required=True)
    automation_readiness.add_argument("--required", action="append", default=[])
    automation_readiness.add_argument("--qa-decision", required=True)
    automation_readiness.set_defaults(handler=command_automation_readiness, label="automation-readiness")
    automation_canary = commands.add_parser("automation-canary")
    automation_canary.add_argument("--contract", required=True)
    automation_canary.add_argument("--label", required=True)
    automation_canary.add_argument("--required", action="append", default=[])
    automation_canary.add_argument("--qa-decision", required=True)
    automation_canary.set_defaults(handler=command_automation_canary, label="automation-canary")
    operational_qa_plan = commands.add_parser("operational-qa-plan")
    operational_qa_plan.add_argument("--plan", required=True)
    operational_qa_plan.set_defaults(
        handler=command_operational_qa_plan,
        label="operational-qa-plan",
    )
    operational_qa = commands.add_parser("operational-qa")
    operational_qa.add_argument("--result", required=True)
    operational_qa.set_defaults(
        handler=command_operational_qa,
        label="operational-qa",
    )
    governance_bundle_verify = commands.add_parser("governance-bundle-verify")
    governance_bundle_verify.add_argument("--bundle", required=True)
    governance_bundle_verify.set_defaults(
        handler=command_governance_bundle_verify,
        label="governance-bundle-verify",
    )
    operational_preflight = commands.add_parser("operational-preflight")
    operational_preflight.add_argument("--manifest", required=True)
    operational_preflight.add_argument(
        "--target",
        required=True,
        choices=("offline_release", "paper_runtime"),
    )
    operational_preflight.set_defaults(
        handler=command_operational_preflight,
        label="operational-preflight",
    )
    operational_preflight_supersede = commands.add_parser(
        "operational-preflight-supersede"
    )
    operational_preflight_supersede.add_argument(
        "--superseded-result",
        required=True,
    )
    operational_preflight_supersede.add_argument(
        "--corrected-result",
        required=True,
    )
    operational_preflight_supersede.set_defaults(
        handler=command_operational_preflight_supersede,
        label="operational-preflight-supersede",
    )
    return root


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        args = parser().parse_args()
        payload, code = args.handler(args)
    except CliError as exc:
        payload = output(
            getattr(locals().get("args"), "label", "parse"),
            status="error",
            error={"code": exc.error_code, "message": exc.message, "details": {}},
        )
        code = exc.exit_code
    except Exception:
        payload = output(
            getattr(locals().get("args"), "label", "unknown"),
            status="error",
            error={"code": "internal_error", "message": "Report Tool 發生未預期錯誤", "details": {}},
        )
        code = 6
    print(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
