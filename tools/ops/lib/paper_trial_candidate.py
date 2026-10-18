"""Mechanical candidate preparation from one exact, already admitted strategy."""
from __future__ import annotations

import base64
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path

import yaml

from tools.ops.lib.paper_configuration import checksum, data_path, files, regular_file
from tools.ops.lib.paper_trial_queue import next_trial, prepare_trial_context
from tools.ops.lib.trial_qa import TRIAL_SCENARIOS

TRIAL_BINDING_PATHS = {
    "decision": "workspace/decisions/2026-08-29-qualified-single-day-paper-queue.md",
    "entry_rule": "rules/experimental-paper-entry.md",
    "operating_scope": "workspace/governance/operating-scope/qualified-single-day-paper-trial-1.0.0.yaml",
    "queue_contract": "workspace/automation/contracts/qualified-single-day-paper-trial-queue-1.0.0.yaml",
    "trial_definition": "workspace/automation/definitions/qualified-single-day-paper-trial-1.0.0.yaml",
    "trial_day_plan": "workspace/automation/definitions/qualified-single-day-paper-trial-day-plan-1.0.0.yaml",
    "trial_risk_policy": "rules/paper-trial-risk-policy-tmf-1.0.0.yaml",
    "premarket_prompt": "workspace/automation/prompts/agent-paper-trial-premarket-1.1.0.md",
    "intraday_prompt": "workspace/automation/prompts/agent-paper-trial-intraday-1.1.0.md",
    "queue_runtime": "tools/ops/lib/paper_trial_queue.py",
    "queue_cli": "tools/ops/bin/ops.py",
    "tool_registry": "tools/REGISTRY.yaml",
}


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def prepare(root: Path, strategy: str, trial_date: date, image: str, builder: str, qa_owner: str, now: datetime) -> dict:
    import re
    if now.tzinfo is None:
        raise ValueError("candidate preparation time requires a timezone")
    now = now.astimezone(timezone(timedelta(hours=8)))
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}@[0-9]+[.][0-9]+[.][0-9]+", strategy):
        raise ValueError("strategy must be strategy-id@version")
    if not builder.strip() or not qa_owner.strip() or builder == qa_owner:
        raise ValueError("candidate builder and independent QA owner must differ")
    strategy_id, version = strategy.split("@")
    admission_path = f"workspace/validation/provisional-paper/{strategy_id}-{version}.json"
    admission_raw = regular_file(root / admission_path)
    admission = json.loads(admission_raw)
    assessment = admission["assessment"]
    contract_path = data_path(assessment["data_contract_reference"]["path"])
    contract = yaml.safe_load(regular_file(root / contract_path))
    if admission.get("risk_approved") is not False or admission.get("broker_authorized") is not False or admission.get("live_effect") != "none":
        raise ValueError("admission carries unexpected trading authority")
    state_path = f"strategies/state/{strategy_id}/{version}.json"
    state = json.loads(regular_file(root / state_path))
    reference = {"path": admission_path, "sha256": checksum(admission_raw)}
    if state.get("strategy_id") != strategy_id or state.get("version") != version or state.get("stage") != "provisional_paper" or state.get("provisional_paper_admission") != reference:
        raise ValueError("strategy state does not bind this provisional admission")
    reservation = next_trial([{**assessment, "qualification_reference": reference, "market_evidence_roots": contract.get("market_evidence_roots")}], absolute_planned_loss_twd=4000)
    if reservation.get("strategy_id") != strategy_id or reservation.get("version") != version:
        raise ValueError("this exact strategy has no eligible pending admission")
    references = {name: {"path": path, "sha256": checksum(regular_file(root / path, maximum=4 * 1024 * 1024))} for name, path in TRIAL_BINDING_PATHS.items()}
    identity = {"strategy": strategy, "trial_date": trial_date.isoformat(), "image": image, "admission": reference, "bindings": references}
    release_id = "paper-" + trial_date.strftime("%Y%m%d") + "-" + checksum(encoded(identity))[:20]
    context = prepare_trial_context(reservation, trial_date=trial_date, release_id=release_id, image_digest=image,
                                    decision_sha256=checksum(regular_file(root / "workspace/decisions/2026-09-01-provisional-paper-opportunity-activation.md")),
                                    queue_contract_sha256=checksum(regular_file(root / "workspace/automation/contracts/provisional-paper-roster-1.0.0.yaml")), now=now)
    context_ref = {"path": "workspace/automation/runtime-control/contexts/" + release_id + ".json", "sha256": checksum(encoded(context))}
    references["runtime_context"] = context_ref
    manifest = {"operational_release_manifest_schema_version": 2, "release_id": release_id, "version": "1.0.0", "semantic_cross_binding_validation": {"schema_version": 1, "required": True}, "control_plane": {"kind": "qualified_single_day_paper_trial", "native_trial_qa_schema_version": 1}, "runtime": {"simulation": True, "live_effect": "none", "exact_image_digest": image}, "bindings": [{"name": name, **reference} for name, reference in references.items()]}
    manifest_ref = {"path": "workspace/automation/runtime-control/releases/" + release_id + ".yaml", "sha256": checksum(encoded(manifest))}
    scenarios = [{"scenario_id": name, "layer": layer} for name, (layer, _) in TRIAL_SCENARIOS.items()]
    scenarios.append({"scenario_id": "trial-real-market-day", "layer": "real_market_canary"})
    for scenario in scenarios:
        scenario.update(required=True, status="planned", sessions=["day"], execution_environment="isolated candidate; real market remains unobserved", expected_result="exercise the frozen strategy and scoped safety contract", prohibited_effects=["investment_decision", "market", "portfolio", "risk", "broker", "simulation", "live"])
    qa_plan = {"operational_qa_test_plan_schema_version": 1, "qa_plan_id": release_id + "-qa", "created_at": now.isoformat(), "owner": "Operational QA Agent", "status": "frozen", "control_plane": {"kind": "qualified_single_day_paper_trial"}, "independence": {"release_builder": builder, "qa_owner": qa_owner, "same_actor": False, "verified": True}, "release": {"release_id": release_id, "manifest": manifest_ref}, "scope": references["operating_scope"], "required_sessions": ["day"], "bindings": {name: references[name] for name in ("queue_contract", "trial_definition", "trial_day_plan", "trial_risk_policy")}, "layers": {scenario["layer"]: "planned" for scenario in scenarios}, "scenarios": scenarios, "acceptance_scope": {"runtime_context": context_ref, "strategy_id": strategy_id, "strategy_version": version, "trial_date": trial_date.isoformat(), "frozen_planned_loss_twd": reservation["frozen_planned_loss_twd"], "exact_image_digest": image}, "authority": {name: False for name in ("capital_changed", "risk_limits_changed", "broker_authority_changed", "paper_scope_expanded", "live_authority_changed")}}
    paths = (f"strategies/library/{strategy_id}/{version}.yaml", state_path, admission_path, assessment["paper_signal_config_reference"]["path"], contract_path)
    assets = []
    for path in paths:
        raw = regular_file(root / path)
        assets.append({"path": path, "sha256": checksum(raw), "content_base64": base64.b64encode(raw).decode()})
    request = {"control_schema_version": 2, "purpose": "trial_prepare", "release_id": release_id, "runtime_context": context, "manifest_path": manifest_ref["path"], "manifest": manifest, "qa_plan_path": "workspace/qa/scenarios/" + release_id + ".yaml", "qa_plan": qa_plan, "strategy_assets": assets}
    files(request, complete=True)
    if len(encoded(request)) > 131072:
        raise ValueError("candidate request exceeds the formal control limit")
    return request
