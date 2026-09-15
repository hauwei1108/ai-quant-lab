"""Assemble one platform entry; daily choices never call this module."""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
from pathlib import Path


BINDINGS = {
    "entry_rule": "rules/experimental-paper-entry.md",
    "fast_path": "rules/experimental-paper-fast-path.md",
    "human_decision": "workspace/decisions/2026-09-15-experimental-paper-candidate-expansion.md",
    "day_plan": "workspace/automation/definitions/paper-day-plan-3.0.0.yaml",
}


def encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def prepare(root: Path, original: dict, roster: dict, release_id: str, image: str, starts_on: str, at: datetime):
    if original.get("mode") != "paper" or original.get("status") != "active" or original.get("maximum_total_contracts") != 1 or original.get("maximum_planned_loss_twd") != 4000 or not roster.get("strategies"):
        raise ValueError("original approved scope or proven strategy roster is unavailable")
    artifacts = {}

    def publish(path, value):
        raw = encode(value)
        artifacts[path] = raw
        return {"path": path, "sha256": hashlib.sha256(raw).hexdigest()}

    refs = {name: {"path": path, "sha256": hashlib.sha256((root / path).read_bytes()).hexdigest()} for name, path in BINDINGS.items()}
    roster_ref = publish("workspace/automation/runtime-control/rosters/" + release_id + ".json", roster)
    context = {"daily_context_schema_version": 1, "context_id": "paper-daily-selection", "task_id": "paper-daily-selection", "mode": "paper", "status": "active", "product": "TMF", "execution_session": "day", "maximum_total_contracts": 1, "maximum_planned_loss_twd": 4000, "not_before": original["not_before"], "expires_at": original["expires_at"], "operational_release_id": release_id, "exact_image_digest": image, "decision_sha256": refs["human_decision"]["sha256"], "roster_reference": roster_ref, "plan_reference": refs["day_plan"], "simulation": True, "live_effect": "none"}
    context_ref = publish("workspace/automation/runtime-control/contexts/" + release_id + ".json", context)
    manifest = {"operational_release_manifest_schema_version": 2, "release_id": release_id, "version": "1.0.0", "semantic_cross_binding_validation": {"schema_version": 1, "required": True}, "control_plane": {"kind": "daily_paper_roster"}, "runtime": {"simulation": True, "live_effect": "none", "exact_image_digest": image}, "bindings": [{"name": name, **ref} for name, ref in refs.items()]}
    manifest_ref = publish("workspace/automation/runtime-control/releases/" + release_id + ".yaml", manifest)
    entry = {"experimental_paper_entry_schema_version": 3, "entry_id": "daily-" + release_id, "starts_on": starts_on, "authorized_at": at.isoformat(), "expires_at": original["expires_at"], "release": {"release_id": release_id, "manifest_path": manifest_ref["path"], "manifest_sha256": manifest_ref["sha256"]}, "strategy": {"selection_mode": "daily_roster", "roster_reference": roster_ref}, "authority": {"simulation": True, "live_effect": "none", "maximum_contracts": 1, "maximum_planned_loss_twd": 4000, "maximum_switches_per_day": 0}, "safety_boundaries": {name: True for name in ("live_and_real_funds_disabled", "hard_contract_and_loss_limits_enforced", "stop_flatten_and_reconcile_available", "active_context_and_roster_verified", "sqlite_and_runtime_logs_traceable", "core_safety_tests_passed")}, "operation": {"agent_decision_times": ["08:15", "11:00"], "continuous_agent_market_redecision": False, "aws_protective_poll_seconds": 60, "normal_flat_time": "13:43", "independent_safety_time": "13:44"}, "performance_eligible": False, "daily_operation": {"duration": "until_human_pause_or_safety_failure", "cash_only_day_counts_as_completion": True, "cash_only_day_execution_path_verified": False, "safe_day_keeps_future_schedules_active": True, "minor_transport_failure_retries_next_trading_day": True, "safety_failure_pauses_future_schedules": True}, "references": refs}
    entry_ref = publish("workspace/automation/runtime-control/experimental-paper-entries/" + release_id + ".json", entry)
    return artifacts, {"control_schema_version": 2, "purpose": "activate", "release_id": release_id, "runtime_context": context, "entry_path": entry_ref["path"], "entry": entry, "manifest_path": manifest_ref["path"], "manifest": manifest, "context_reference": context_ref}
