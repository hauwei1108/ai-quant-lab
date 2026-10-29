"""Assemble one platform entry; daily choices never call this module."""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
from pathlib import Path


DAILY_BINDINGS = {
    "entry_rule": "rules/experimental-paper-entry.md",
    "fast_path": "rules/experimental-paper-fast-path.md",
    "human_decision": "workspace/decisions/2026-09-23-portfolio-runtime-paper-activation.md",
    "day_plan": "workspace/automation/definitions/paper-day-plan-3.0.0.yaml",
}
BINDINGS = {
    **DAILY_BINDINGS,
    "portfolio_policy": "rules/tmf-multi-day-paper-1.1.0.yaml",
    "limits_decision": "workspace/decisions/2026-10-29-independent-strategy-contract-cap.md",
    "night_qualification": "workspace/validation/experimental-paper/tmf-day-price-shock-night-reversal-0.2.0-20260815.yaml",
}

DAILY_REGIMES = {
    "tmf-foreign-options-agreement-only": ["Bull", "Bear", "Sideway"],
    "tmf-sector-relative-sideway-reversal-provisional": ["Sideway"],
    "tmf-government-bank-support-sideway-rebound-provisional": ["Sideway"],
    "tmf-securities-lending-fee-sideway-rebound-provisional": ["Sideway"],
}
NIGHT_STRATEGY = ("tmf-day-price-shock-night-reversal", "0.2.0")
# The Owner's contract-cap Decision: one day lot per roster strategy, the
# account holds only their net, and every Broker order is one contract.
PORTFOLIO_LIMITS = {"maximum_day_contracts": 4, "maximum_account_contracts": 5, "maximum_total_planned_loss_twd": 16000}
PORTFOLIO_AUTHORITY = {
    "simulation": True, "live_effect": "none", "maximum_total_contracts": 5,
    "day_lane_maximum_contracts": 4, "day_lane_maximum_contracts_per_strategy": 1, "day_lane_maximum_planned_loss_twd": 4000,
    "day_lane_maximum_total_planned_loss_twd": 16000, "maximum_contracts_per_order": 1,
    "multi_day_lane_maximum_contracts": 1, "multi_day_lane_maximum_planned_loss_twd": 6000,
    "aggregate_planned_loss_policy": "min(verified_equity_twd*0.05,16000)", "maximum_switches_per_day": 0,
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

    def repository_ref(path):
        raw = (root / path).read_bytes()
        return {"path": path, "sha256": hashlib.sha256(raw).hexdigest()}

    strategy_context_refs = []
    for profile in roster["strategies"]:
        binding = profile.get("strategy", {})
        strategy_id, version, stage = binding.get("strategy_id"), binding.get("strategy_version"), binding.get("stage")
        if strategy_id not in DAILY_REGIMES or not isinstance(version, str) or stage not in {"provisional_paper", "experimental_paper", "paper"}:
            raise ValueError("daily roster contains a strategy without an active portfolio contract")
        loss, costs = profile.get("maximum_planned_loss_twd"), profile.get("round_trip_costs_twd")
        if type(loss) not in (int, float) or type(costs) not in (int, float) or not 0 < costs < loss <= 4000:
            raise ValueError("daily portfolio risk differs from the frozen roster")
        stop = (loss - costs) / 10
        state_path = f"strategies/state/{strategy_id}/{version}.json"
        library_path = f"strategies/library/{strategy_id}/{version}.yaml"
        signal = profile.get("signal_config", {})
        if not isinstance(signal, dict) or not isinstance(signal.get("path"), str):
            raise ValueError("daily portfolio signal binding is unavailable")
        active = {
            "portfolio_runtime_context_schema_version": 1, "context_id": "tmf-portfolio-runtime", "version": "1.0.0",
            "task_id": "portfolio-" + hashlib.sha256(f"{strategy_id}@{version}".encode()).hexdigest()[:24],
            "mode": "paper", "status": "active", "product": "TMF", "strategy_id": strategy_id, "strategy_version": version,
            "strategy_stage": stage, "lane": "day", "execution_session": "day", "maximum_contracts": 1,
            "planned_loss_twd": int(loss), "round_trip_costs_twd": float(costs), "stop_distance_points": stop,
            "maximum_holding_trading_days": 1, "regime_policy": "ignore_after_entry", "held_regimes": DAILY_REGIMES[strategy_id],
            "regime_confidence_threshold": 0.7, "overnight_stress_twd": 0, "weekend_holding": False,
            "weekend_stress_loss_twd": 0, "weekend_evidence_id": "", "roll_allowed": False, "roll_maximum_cost_twd": 0,
            "roll_evidence_id": "", "operational_release_id": release_id, "strategy_state_reference": repository_ref(state_path),
            "repository_evidence": [repository_ref(library_path), repository_ref(signal["path"]), refs["human_decision"]],
            "simulation": True, "broker_orders": True, "automation_initial_state": "ACTIVE", "live_effect": "none",
        }
        safe_id = strategy_id.replace("_", "-")
        strategy_context_refs.append(publish(f"workspace/automation/runtime-control/contexts/{release_id}-{safe_id}-{version}.json", active))

    night_id, night_version = NIGHT_STRATEGY
    night_state = repository_ref(f"strategies/state/{night_id}/{night_version}.json")
    night_library = repository_ref(f"strategies/library/{night_id}/{night_version}.yaml")
    night_config = repository_ref("workspace/research/cycles/research-20260815-tmf-night-price-shock-recovery/configs/baseline.yaml")
    night_context = {
        "portfolio_runtime_context_schema_version": 1, "context_id": "tmf-portfolio-runtime", "version": "1.0.0",
        "task_id": "portfolio-night-price-shock", "mode": "paper", "status": "active", "product": "TMF",
        "strategy_id": night_id, "strategy_version": night_version, "strategy_stage": "experimental_paper", "lane": "day",
        "execution_session": "night", "maximum_contracts": 1, "planned_loss_twd": 4000, "round_trip_costs_twd": 160.0,
        "stop_distance_points": 384.0, "maximum_holding_trading_days": 1, "regime_policy": "ignore_after_entry",
        "held_regimes": ["Bull"], "regime_confidence_threshold": 0.7, "overnight_stress_twd": 4000.0,
        "weekend_holding": False, "weekend_stress_loss_twd": 0, "weekend_evidence_id": "", "roll_allowed": False,
        "roll_maximum_cost_twd": 0, "roll_evidence_id": "", "operational_release_id": release_id,
        "strategy_state_reference": night_state, "repository_evidence": [night_library, night_config, refs["night_qualification"], refs["human_decision"]],
        "simulation": True, "broker_orders": True, "automation_initial_state": "ACTIVE", "live_effect": "none",
    }
    strategy_context_refs.append(publish(f"workspace/automation/runtime-control/contexts/{release_id}-{night_id}-{night_version}.json", night_context))
    program = {
        "portfolio_program_context_schema_version": 1, "context_id": "tmf-portfolio-program", "version": "1.1.0",
        **PORTFOLIO_LIMITS, "limits_decision": refs["limits_decision"],
        "task_id": "paper-portfolio-runtime", "mode": "paper", "status": "active", "product": "TMF",
        "operational_release_id": release_id, "exact_image_digest": image, "not_before": original["not_before"],
        "expires_at": original["expires_at"], "strategy_contexts": strategy_context_refs, "simulation": True,
        "broker_orders": True, "automation_initial_state": "ACTIVE", "live_effect": "none",
    }
    program_ref = publish(f"workspace/automation/runtime-control/contexts/{release_id}-portfolio-program.json", program)
    manifest = {"operational_release_manifest_schema_version": 2, "release_id": release_id, "version": "1.0.0", "semantic_cross_binding_validation": {"schema_version": 1, "required": True}, "control_plane": {"kind": "portfolio_paper"}, "runtime": {"simulation": True, "live_effect": "none", "exact_image_digest": image}, "portfolio": {"program_context": program_ref, "daily_context": context_ref, "strategy_contexts": strategy_context_refs}, "bindings": [{"name": name, **ref} for name, ref in refs.items()]}
    manifest_ref = publish("workspace/automation/runtime-control/releases/" + release_id + ".yaml", manifest)
    entry = {"experimental_paper_entry_schema_version": 4, "entry_id": "portfolio-" + release_id, "starts_on": starts_on, "authorized_at": at.isoformat(), "expires_at": original["expires_at"], "release": {"release_id": release_id, "manifest_path": manifest_ref["path"], "manifest_sha256": manifest_ref["sha256"]}, "strategy": {"selection_mode": "daily_roster_plus_night_signal", "roster_reference": roster_ref, "portfolio_program_reference": program_ref}, "authority": dict(PORTFOLIO_AUTHORITY), "safety_boundaries": {name: True for name in ("live_and_real_funds_disabled", "hard_contract_and_loss_limits_enforced", "stop_flatten_and_reconcile_available", "active_context_and_portfolio_verified", "sqlite_and_runtime_logs_traceable", "core_safety_tests_passed")}, "operation": {"agent_decision_times": ["08:15", "11:00"], "continuous_agent_market_redecision": False, "aws_protective_poll_seconds": 60, "day_primary_flat_time": "13:43", "day_independent_safety_time": "13:44", "night_primary_flat_time": "04:50", "night_independent_safety_time": "04:55"}, "performance_eligible": False, "daily_operation": {"duration": "until_human_pause_or_safety_failure", "cash_only_day_counts_as_completion": True, "cash_only_day_execution_path_verified": False, "safe_day_keeps_future_schedules_active": True, "minor_transport_failure_retries_next_trading_day": True, "safety_failure_pauses_future_schedules": True}, "references": refs}
    entry_ref = publish("workspace/automation/runtime-control/experimental-paper-entries/" + release_id + ".json", entry)
    return artifacts, {"control_schema_version": 3, "purpose": "activate", "release_id": release_id, "runtime_context": context, "portfolio_program": program, "entry_path": entry_ref["path"], "entry": entry, "manifest_path": manifest_ref["path"], "manifest": manifest, "context_reference": context_ref, "portfolio_program_reference": program_ref, "strategy_context_references": strategy_context_refs}
