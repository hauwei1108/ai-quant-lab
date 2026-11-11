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
    "day_plan": "workspace/automation/definitions/paper-day-plan-4.0.0.yaml",
}
ROSTER_PATH = "rules/paper-roster.yaml"
BINDINGS = {
    **DAILY_BINDINGS,
    # The one strategy list (load_roster); every lane and account limit of the
    # program is derived from it, never typed here.
    "paper_roster": ROSTER_PATH,
    "portfolio_policy": "rules/tmf-multi-day-paper-1.8.0.yaml",
    # 2026-10-29: one day lot per roster strategy. 2026-11-01: the caps grow
    # with the admitted strategies up to the Decision's ceilings; it is the
    # program's limits Decision because it states every account limit.
    "contract_cap_decision": "workspace/decisions/2026-10-29-independent-strategy-contract-cap.md",
    "limits_decision": "workspace/decisions/2026-11-01-paper-caps-scale-with-strategy-count.md",
    # 2026-10-31: the multi-day lane alone may declare a buffered overnight
    # stress up to the aggregate cap (20,000); the day lane keeps 15,000.
    "overnight_stress_decision": "workspace/decisions/2026-10-31-multi-day-lane-overnight-stress-cap-20000.md",
    "night_qualification": "workspace/validation/experimental-paper/tmf-day-price-shock-night-reversal-0.2.0-20260815.yaml",
}

# The entry kinds the Runtime already runs, each in its lane. A roster line
# with any other kind is a new generator (plan B3), not a roster change.
ENTRY_LANES = {
    "runtime_selection": "day", "night_signal": "day", "opening_weakness": "day",
    "month_end_generator": "multi_day", "signal_runtime": "multi_day",
}
# A signal_runtime line declares how the Runtime re-derives its entry around
# the frozen rule (plan B2): the expiry rule and the rule's own no-entry
# reason, and for a basis rule the contract check. The Runtime and the Host
# read these from the strategy Context; neither names the strategy in source.
GENERATOR_EXPIRY_RULES = ("window_after_holding", "clip_holding")
GENERATOR_CONTRACT_CHECKS = ("basis_front_month",)
GENERATOR_MINIMUM_EXPIRY_TRADING_DAYS = 3
REGIMES = ("Bull", "Bear", "Sideway")
# The Owner's ceilings (Decision 2026-11-01): the roster restates them and may
# not raise them; a higher cap is a new Decision and a change here.
DECISION_CEILINGS = {
    "decision": BINDINGS["limits_decision"],
    "maximum_day_contracts": 6, "maximum_multi_day_contracts": 3, "maximum_account_contracts": 9,
    "maximum_total_planned_loss_twd": 36000, "equity_fraction": 0.1125, "multi_day_overnight_stress_cap_twd": 20000,
}
# A multi-day strategy may freeze a planned loss above the day lot's 4,000
# (its contract is checked against this bound, not the roster's).
MULTI_DAY_MAXIMUM_PLANNED_LOSS_TWD = 6000
DAY_RULE_EXIT_SCHEDULE = {"entry_at": "09:01", "exit_at": "13:40", "settlement_exit_at": "13:25", "backstop_exit_at": "13:43", "protective_stop_poll_seconds": 60}
_IDENTIFIER = __import__("re").compile(r"^[a-z0-9][a-z0-9-]{0,127}$")
_REASON = __import__("re").compile(r"^[a-z][a-z0-9_]{0,63}$")
_VERSION = __import__("re").compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")


def load_roster(root: Path) -> dict:
    """Read rules/paper-roster.yaml and derive the program's limits from it:
    one lot per strategy in its lane, the account their sum, the aggregate
    planned loss 4,000 per account contract, all within the Owner's ceilings.
    Raises ValueError on any shape, duplicate or ceiling problem."""
    import yaml
    raw = yaml.safe_load((root / ROSTER_PATH).read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("paper_roster_schema_version") != 1 or raw.get("policy") != BINDINGS["portfolio_policy"]:
        raise ValueError("paper roster schema or policy binding is invalid")
    per_strategy, ceilings = raw.get("per_strategy"), raw.get("ceilings")
    if per_strategy != {"maximum_contracts": 1, "maximum_planned_loss_twd": 4000}:
        raise ValueError("paper roster per-strategy limits differ from the Owner's Decision")
    if ceilings != DECISION_CEILINGS:
        raise ValueError("paper roster ceilings differ from the Owner's Decision")
    rows = raw.get("strategies")
    if not isinstance(rows, list) or not rows:
        raise ValueError("paper roster lists no strategy")
    strategies, seen = [], set()
    for row in rows:
        entry = row.get("entry") if isinstance(row, dict) else None
        allowed = {"strategy_id", "version", "lane", "entry", "held_regimes"} | ({"signal_config"} if entry == "night_signal" else set()) | ({"generator"} if entry == "signal_runtime" else set())
        if not isinstance(row, dict) or set(row) != allowed:
            raise ValueError("paper roster line has an unexpected shape")
        strategy_id, version, lane, regimes = row["strategy_id"], row["version"], row["lane"], row["held_regimes"]
        if (not isinstance(strategy_id, str) or not _IDENTIFIER.match(strategy_id) or not isinstance(version, str) or not _VERSION.match(version)
                or ENTRY_LANES.get(entry) != lane or not isinstance(regimes, list) or not regimes or any(item not in REGIMES for item in regimes) or len(set(regimes)) != len(regimes)):
            raise ValueError("paper roster line is invalid")
        if entry == "night_signal" and (not isinstance(row.get("signal_config"), str) or not row["signal_config"].startswith("workspace/research/")):
            raise ValueError("paper roster night strategy has no frozen signal config")
        line = {"strategy_id": strategy_id, "version": version, "lane": lane, "entry": entry, "held_regimes": list(regimes)}
        if entry == "night_signal":
            line["signal_config"] = row["signal_config"]
        if entry == "signal_runtime":
            line["generator"] = generator_rule(row.get("generator"))
        if strategy_id in seen:
            raise ValueError("paper roster lists a strategy twice")
        seen.add(strategy_id)
        strategies.append(line)
    nights = [item for item in strategies if item["entry"] == "night_signal"]
    if len(nights) != 1:
        raise ValueError("paper roster must name exactly one night strategy")
    day = sum(1 for item in strategies if item["lane"] == "day")
    multi_day = sum(1 for item in strategies if item["lane"] == "multi_day")
    account = day + multi_day
    loss = account * 4000
    if multi_day < 1 or day > ceilings["maximum_day_contracts"] or multi_day > ceilings["maximum_multi_day_contracts"] or account > ceilings["maximum_account_contracts"] or loss > ceilings["maximum_total_planned_loss_twd"]:
        raise ValueError("paper roster exceeds the Owner's ceilings")
    fraction = ceilings["equity_fraction"]
    limits = {"maximum_day_contracts": day, "maximum_multi_day_contracts": multi_day, "maximum_account_contracts": account, "maximum_total_planned_loss_twd": loss}
    authority = {
        "simulation": True, "live_effect": "none", "maximum_total_contracts": account,
        "day_lane_maximum_contracts": day, "day_lane_maximum_contracts_per_strategy": 1, "day_lane_maximum_planned_loss_twd": 4000,
        "day_lane_maximum_total_planned_loss_twd": day * 4000, "maximum_contracts_per_order": 1,
        "multi_day_lane_maximum_contracts": multi_day, "multi_day_lane_maximum_contracts_per_strategy": 1, "multi_day_lane_maximum_planned_loss_twd": MULTI_DAY_MAXIMUM_PLANNED_LOSS_TWD,
        "multi_day_lane_overnight_stress_cap_twd": ceilings["multi_day_overnight_stress_cap_twd"], "multi_day_lane_entry": "runtime_frozen_generators_before_day_entry",
        "aggregate_planned_loss_policy": f"min(verified_equity_twd*{fraction},{loss})", "maximum_switches_per_day": 0,
    }
    return {
        "strategies": strategies, "limits": limits, "authority": authority, "ceilings": dict(ceilings),
        "runtime_selection": {(item["strategy_id"], item["version"]): item["held_regimes"] for item in strategies if item["entry"] == "runtime_selection"},
        "night": nights[0],
        "multi_day": [item for item in strategies if item["lane"] == "multi_day"],
        "day_rules": [item for item in strategies if item["entry"] == "opening_weakness"],
    }


def generator_rule(raw) -> dict:
    """The frozen entry rule of one signal_runtime roster line, in the shape
    the strategy Context carries: both the Runtime (strategy-ready, open) and
    the Host read it there. Raises ValueError on any shape problem."""
    if not isinstance(raw, dict) or not {"expiry_rule", "flat_reason"} <= set(raw) <= {"expiry_rule", "flat_reason", "contract_check"}:
        raise ValueError("paper roster signal_runtime line has no complete generator rule")
    expiry_rule, flat_reason, contract_check = raw["expiry_rule"], raw["flat_reason"], raw.get("contract_check")
    if (expiry_rule not in GENERATOR_EXPIRY_RULES or not isinstance(flat_reason, str) or not _REASON.match(flat_reason)
            or "contract_check" in raw and contract_check not in GENERATOR_CONTRACT_CHECKS):
        raise ValueError("paper roster generator rule is invalid")
    rule = {"expiry_rule": expiry_rule, "flat_reason": flat_reason, "minimum_expiry_trading_days": GENERATOR_MINIMUM_EXPIRY_TRADING_DAYS}
    if contract_check:
        rule["contract_check"] = contract_check
    return rule


def portfolio_limits(root: Path) -> dict:
    return load_roster(root)["limits"]


def portfolio_authority(root: Path) -> dict:
    return load_roster(root)["authority"]


def encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def prepare(root: Path, original: dict, roster: dict, release_id: str, image: str, starts_on: str, at: datetime):
    if original.get("mode") != "paper" or original.get("status") != "active" or original.get("maximum_total_contracts") != 1 or original.get("maximum_planned_loss_twd") != 4000 or not roster.get("strategies"):
        raise ValueError("original approved scope or proven strategy roster is unavailable")
    declared = load_roster(root)
    observed = {(profile.get("strategy", {}).get("strategy_id"), profile.get("strategy", {}).get("strategy_version")) for profile in roster["strategies"]}
    if observed != set(declared["runtime_selection"]):
        raise ValueError("daily roster differs from rules/paper-roster.yaml")
    artifacts = {}

    def publish(path, value):
        raw = encode(value)
        artifacts[path] = raw
        return {"path": path, "sha256": hashlib.sha256(raw).hexdigest()}

    refs = {name: {"path": path, "sha256": hashlib.sha256((root / path).read_bytes()).hexdigest()} for name, path in BINDINGS.items()}

    def repository_ref(path):
        raw = (root / path).read_bytes()
        return {"path": path, "sha256": hashlib.sha256(raw).hexdigest()}

    # Each multi-day Context is built from its frozen admission first: the
    # roots its contract reads that no day strategy reads (B1's basis inputs)
    # join the daily input, so the Host refreshes and fingerprints them.
    multi_day = [(item["strategy_id"], item["version"], multi_day_context(root, release_id, item["strategy_id"], item["version"], item, refs, repository_ref))
                 for item in declared["multi_day"]]
    day_rules = [(item["strategy_id"], item["version"], day_rule_context(root, release_id, item["strategy_id"], item["version"], item, refs, repository_ref))
                 for item in declared["day_rules"]]
    day_roots = {item for profile in roster["strategies"] for item in profile.get("market_roots", [])}
    extra_roots = sorted({item for strategy_id, version, _ in multi_day + day_rules for item in multi_day_market_roots(root, strategy_id, version)} - day_roots)
    roster = {key: value for key, value in roster.items() if key != "multi_day_market_roots"}
    if extra_roots:
        roster["multi_day_market_roots"] = extra_roots
    roster_ref = publish("workspace/automation/runtime-control/rosters/" + release_id + ".json", roster)
    context = {"daily_context_schema_version": 1, "context_id": "paper-daily-selection", "task_id": "paper-daily-selection", "mode": "paper", "status": "active", "product": "TMF", "execution_session": "day", "maximum_total_contracts": 1, "maximum_planned_loss_twd": 4000, "not_before": original["not_before"], "expires_at": original["expires_at"], "operational_release_id": release_id, "exact_image_digest": image, "decision_sha256": refs["human_decision"]["sha256"], "roster_reference": roster_ref, "plan_reference": refs["day_plan"], "simulation": True, "live_effect": "none"}
    context_ref = publish("workspace/automation/runtime-control/contexts/" + release_id + ".json", context)

    strategy_context_refs = []
    for profile in roster["strategies"]:
        binding = profile.get("strategy", {})
        strategy_id, version, stage = binding.get("strategy_id"), binding.get("strategy_version"), binding.get("stage")
        if (strategy_id, version) not in declared["runtime_selection"] or stage not in {"provisional_paper", "experimental_paper", "paper"}:
            raise ValueError("daily roster contains a strategy without an active portfolio contract")
        loss, costs = profile.get("maximum_planned_loss_twd"), profile.get("round_trip_costs_twd")
        if type(loss) not in (int, float) or type(costs) not in (int, float) or not 0 < costs < loss <= 4000:
            raise ValueError("daily portfolio risk differs from the frozen roster")
        stop = (loss - costs) / 10
        state_path = f"strategies/state/{strategy_id}/{version}.json"
        library_path = f"strategies/library/{strategy_id}/{version}.yaml"
        signal = profile.get("signal_config", {})
        if not isinstance(signal, dict) or not isinstance(signal.get("path"), str) or repository_ref(signal["path"])["sha256"] != signal.get("sha256"):
            raise ValueError("daily portfolio signal binding is unavailable")
        active = {
            "portfolio_runtime_context_schema_version": 1, "context_id": "tmf-portfolio-runtime", "version": "1.0.0",
            "task_id": "portfolio-" + hashlib.sha256(f"{strategy_id}@{version}".encode()).hexdigest()[:24],
            "mode": "paper", "status": "active", "product": "TMF", "strategy_id": strategy_id, "strategy_version": version,
            "strategy_stage": stage, "entry": "runtime_selection", "signal_config_reference": {"path": signal["path"], "sha256": signal.get("sha256")},
            "lane": "day", "execution_session": "day", "maximum_contracts": 1,
            "planned_loss_twd": int(loss), "round_trip_costs_twd": float(costs), "stop_distance_points": stop,
            "maximum_holding_trading_days": 1, "regime_policy": "ignore_after_entry", "held_regimes": list(declared["runtime_selection"][(strategy_id, version)]),
            "regime_confidence_threshold": 0.7, "overnight_stress_twd": 0, "weekend_holding": False,
            "weekend_stress_loss_twd": 0, "weekend_evidence_id": "", "roll_allowed": False, "roll_maximum_cost_twd": 0,
            "roll_evidence_id": "", "operational_release_id": release_id, "strategy_state_reference": repository_ref(state_path),
            "repository_evidence": [repository_ref(library_path), repository_ref(signal["path"]), refs["human_decision"]],
            "simulation": True, "broker_orders": True, "automation_initial_state": "ACTIVE", "live_effect": "none",
        }
        safe_id = strategy_id.replace("_", "-")
        strategy_context_refs.append(publish(f"workspace/automation/runtime-control/contexts/{release_id}-{safe_id}-{version}.json", active))

    for strategy_id, version, multi_day_value in multi_day:
        strategy_context_refs.append(publish(f"workspace/automation/runtime-control/contexts/{release_id}-{strategy_id}-{version}.json", multi_day_value))

    night_id, night_version = declared["night"]["strategy_id"], declared["night"]["version"]
    night_state = repository_ref(f"strategies/state/{night_id}/{night_version}.json")
    night_library = repository_ref(f"strategies/library/{night_id}/{night_version}.yaml")
    night_config = repository_ref(declared["night"]["signal_config"])
    night_context = {
        "portfolio_runtime_context_schema_version": 1, "context_id": "tmf-portfolio-runtime", "version": "1.0.0",
        "task_id": "portfolio-night-price-shock", "mode": "paper", "status": "active", "product": "TMF",
        "strategy_id": night_id, "strategy_version": night_version, "strategy_stage": "experimental_paper",
        "entry": "night_signal", "signal_config_reference": dict(night_config), "lane": "day",
        "execution_session": "night", "maximum_contracts": 1, "planned_loss_twd": 4000, "round_trip_costs_twd": 160.0,
        "stop_distance_points": 384.0, "maximum_holding_trading_days": 1, "regime_policy": "ignore_after_entry",
        "held_regimes": list(declared["night"]["held_regimes"]), "regime_confidence_threshold": 0.7, "overnight_stress_twd": 4000.0,
        "weekend_holding": False, "weekend_stress_loss_twd": 0, "weekend_evidence_id": "", "roll_allowed": False,
        "roll_maximum_cost_twd": 0, "roll_evidence_id": "", "operational_release_id": release_id,
        "strategy_state_reference": night_state, "repository_evidence": [night_library, night_config, refs["night_qualification"], refs["human_decision"]],
        "simulation": True, "broker_orders": True, "automation_initial_state": "ACTIVE", "live_effect": "none",
    }
    strategy_context_refs.append(publish(f"workspace/automation/runtime-control/contexts/{release_id}-{night_id}-{night_version}.json", night_context))
    for strategy_id, version, day_rule_value in day_rules:
        strategy_context_refs.append(publish(f"workspace/automation/runtime-control/contexts/{release_id}-{strategy_id}-{version}.json", day_rule_value))
    program = {
        "portfolio_program_context_schema_version": 1, "context_id": "tmf-portfolio-program", "version": "1.1.0",
        **declared["limits"], "limits_decision": refs["limits_decision"],
        "task_id": "paper-portfolio-runtime", "mode": "paper", "status": "active", "product": "TMF",
        "operational_release_id": release_id, "exact_image_digest": image, "not_before": original["not_before"],
        "expires_at": original["expires_at"], "strategy_contexts": strategy_context_refs, "simulation": True,
        "broker_orders": True, "automation_initial_state": "ACTIVE", "live_effect": "none",
    }
    program_ref = publish(f"workspace/automation/runtime-control/contexts/{release_id}-portfolio-program.json", program)
    manifest = {"operational_release_manifest_schema_version": 2, "release_id": release_id, "version": "1.0.0", "semantic_cross_binding_validation": {"schema_version": 1, "required": True}, "control_plane": {"kind": "portfolio_paper"}, "runtime": {"simulation": True, "live_effect": "none", "exact_image_digest": image}, "portfolio": {"program_context": program_ref, "daily_context": context_ref, "strategy_contexts": strategy_context_refs}, "bindings": [{"name": name, **ref} for name, ref in refs.items()]}
    manifest_ref = publish("workspace/automation/runtime-control/releases/" + release_id + ".yaml", manifest)
    entry = {"experimental_paper_entry_schema_version": 4, "entry_id": "portfolio-" + release_id, "starts_on": starts_on, "authorized_at": at.isoformat(), "expires_at": original["expires_at"], "release": {"release_id": release_id, "manifest_path": manifest_ref["path"], "manifest_sha256": manifest_ref["sha256"]}, "strategy": {"selection_mode": "daily_roster_plus_night_signal", "roster_reference": roster_ref, "portfolio_program_reference": program_ref}, "authority": dict(declared["authority"]), "safety_boundaries": {name: True for name in ("live_and_real_funds_disabled", "hard_contract_and_loss_limits_enforced", "stop_flatten_and_reconcile_available", "active_context_and_portfolio_verified", "sqlite_and_runtime_logs_traceable", "core_safety_tests_passed")}, "operation": {"signal_time": "08:15", "continuous_agent_market_redecision": False, "aws_protective_poll_seconds": 60, "day_primary_flat_time": "13:43", "day_independent_safety_time": "13:44", "night_primary_flat_time": "04:50", "night_independent_safety_time": "04:55"}, "performance_eligible": False, "daily_operation": {"duration": "until_human_pause_or_safety_failure", "cash_only_day_counts_as_completion": True, "cash_only_day_execution_path_verified": False, "safe_day_keeps_future_schedules_active": True, "minor_transport_failure_retries_next_trading_day": True, "safety_failure_pauses_future_schedules": True}, "references": refs}
    entry_ref = publish("workspace/automation/runtime-control/experimental-paper-entries/" + release_id + ".json", entry)
    return artifacts, {"control_schema_version": 3, "purpose": "activate", "release_id": release_id, "runtime_context": context, "portfolio_program": program, "entry_path": entry_ref["path"], "entry": entry, "manifest_path": manifest_ref["path"], "manifest": manifest, "context_reference": context_ref, "portfolio_program_reference": program_ref, "strategy_context_references": strategy_context_refs, "roster": roster}


def multi_day_market_roots(root: Path, strategy_id: str, version: str) -> list:
    """The market roots a multi-day or day-rule strategy's frozen contract
    declares; read only after its Context builder verified the admission's
    frozen bytes."""
    import yaml
    admission = json.loads((root / f"workspace/validation/provisional-paper/{strategy_id}-{version}.json").read_bytes())
    contract_path = (admission.get("assessment") or {}).get("data_contract_reference", {}).get("path")
    roots = yaml.safe_load((root / contract_path).read_text(encoding="utf-8")).get("market_evidence_roots")
    if not isinstance(roots, list) or not roots or any(not isinstance(item, str) or not item.startswith("workspace/data/market/") for item in roots):
        raise ValueError("multi-day contract market roots are invalid")
    return roots


def multi_day_context(root: Path, release_id: str, strategy_id: str, version: str, declaration: dict, refs: dict, repository_ref):
    """One multi-day lane strategy Context, every number taken from the frozen
    provisional admission and the contract it binds (strategy register / admit)."""
    state_path = f"strategies/state/{strategy_id}/{version}.json"
    library_path = f"strategies/library/{strategy_id}/{version}.yaml"
    state = json.loads((root / state_path).read_bytes())
    admission_ref = state.get("provisional_paper_admission") or {}
    admission_path = f"workspace/validation/provisional-paper/{strategy_id}-{version}.json"
    if state.get("stage") != "provisional_paper" or admission_ref.get("path") != admission_path or repository_ref(admission_path)["sha256"] != admission_ref.get("sha256"):
        raise ValueError("multi-day strategy is not an admitted provisional Paper candidate")
    admission = json.loads((root / admission_path).read_bytes())
    assessment = admission.get("assessment") or {}
    contract_ref, signal_ref, evidence_ref = assessment.get("data_contract_reference") or {}, assessment.get("paper_signal_config_reference") or {}, assessment.get("development_evidence_reference") or {}
    for reference in (contract_ref, signal_ref, evidence_ref):
        if not isinstance(reference.get("path"), str) or repository_ref(reference["path"])["sha256"] != reference.get("sha256"):
            raise ValueError("multi-day admission evidence drifted from its frozen bytes")
    import yaml
    contract = yaml.safe_load((root / contract_ref["path"]).read_text(encoding="utf-8"))
    risk, holding = contract.get("risk") or {}, contract.get("holding") or {}
    loss, costs, stop = risk.get("maximum_planned_loss_twd"), risk.get("stress_cost_buffer_twd"), risk.get("protective_stop_points")
    overnight, weekend_loss = holding.get("overnight_stress_twd"), holding.get("weekend_stress_loss_twd")
    if (admission.get("risk_approved") is not False or admission.get("broker_authorized") is not False or admission.get("live_effect") != "none"
            or assessment.get("qualification_decision") != "eligible_for_provisional_paper_observation" or assessment.get("lane") != "multi_day"
            or assessment.get("session") != "day" or contract.get("paper_signal_contract_schema_version") != 3 or contract.get("lane") != "multi_day"
            or contract.get("status") != "frozen" or contract.get("strategy_id") != strategy_id or contract.get("version") != version
            or type(loss) is not int or type(costs) not in (int, float) or type(stop) not in (int, float) or stop * 10 + costs != loss
            or loss != assessment.get("frozen_planned_loss_twd") or not 0 < loss <= MULTI_DAY_MAXIMUM_PLANNED_LOSS_TWD or risk.get("maximum_contracts") != 1
            or holding.get("maximum_trading_days") != assessment.get("maximum_holding_trading_days") or not 1 <= holding["maximum_trading_days"] <= 20
            or holding.get("regime_policy") != "ignore_after_entry" or holding.get("roll_allowed") is not False
            or holding.get("weekend_holding") is not True or type(weekend_loss) is not int or weekend_loss != assessment.get("weekend_stress_loss_twd") or weekend_loss < loss
            or type(overnight) is not int or overnight != assessment.get("overnight_stress_twd") or not loss <= overnight <= 20000
            or not 0.6 <= risk.get("regime_confidence_threshold", 0) <= 0.85):
        raise ValueError("multi-day contract differs from its frozen admission")
    entry = declaration["entry"]
    if entry not in ("month_end_generator", "signal_runtime"):
        raise ValueError("multi-day roster line names an entry the Runtime has no generator for")
    return {
        "portfolio_runtime_context_schema_version": 1, "context_id": "tmf-portfolio-runtime", "version": "1.0.0",
        "task_id": "portfolio-" + hashlib.sha256(f"{strategy_id}@{version}".encode()).hexdigest()[:24],
        "mode": "paper", "status": "active", "product": "TMF", "strategy_id": strategy_id, "strategy_version": version,
        "strategy_stage": "provisional_paper", "entry": entry, "signal_config_reference": dict(signal_ref),
        **({"generator": dict(declaration["generator"])} if entry == "signal_runtime" else {}),
        "lane": "multi_day", "execution_session": "day", "maximum_contracts": 1,
        "planned_loss_twd": loss, "round_trip_costs_twd": float(costs), "stop_distance_points": float(stop),
        "maximum_holding_trading_days": holding["maximum_trading_days"], "regime_policy": "ignore_after_entry", "held_regimes": list(declaration["held_regimes"]),
        "regime_confidence_threshold": float(risk["regime_confidence_threshold"]), "overnight_stress_twd": float(overnight), "weekend_holding": True,
        "weekend_stress_loss_twd": weekend_loss, "weekend_evidence_id": evidence_ref["path"] + "@" + evidence_ref["sha256"][:16], "roll_allowed": False, "roll_maximum_cost_twd": 0,
        "roll_evidence_id": "", "operational_release_id": release_id, "strategy_state_reference": repository_ref(state_path),
        "repository_evidence": [repository_ref(library_path), repository_ref(admission_path), dict(contract_ref), dict(signal_ref), dict(evidence_ref), refs["limits_decision"], refs["overnight_stress_decision"]],
        "simulation": True, "broker_orders": True, "automation_initial_state": "ACTIVE", "live_effect": "none",
    }


def day_rule_context(root: Path, release_id: str, strategy_id: str, version: str, declaration: dict, refs: dict, repository_ref):
    """One day-lane Context for a strategy with its own frozen entry and exit
    minutes (contract schema 4), every number taken from the frozen
    provisional admission and the contract it binds."""
    state_path = f"strategies/state/{strategy_id}/{version}.json"
    library_path = f"strategies/library/{strategy_id}/{version}.yaml"
    state = json.loads((root / state_path).read_bytes())
    admission_ref = state.get("provisional_paper_admission") or {}
    admission_path = f"workspace/validation/provisional-paper/{strategy_id}-{version}.json"
    if state.get("stage") != "provisional_paper" or admission_ref.get("path") != admission_path or repository_ref(admission_path)["sha256"] != admission_ref.get("sha256"):
        raise ValueError("day-rule strategy is not an admitted provisional Paper candidate")
    admission = json.loads((root / admission_path).read_bytes())
    assessment = admission.get("assessment") or {}
    contract_ref, signal_ref, evidence_ref = assessment.get("data_contract_reference") or {}, assessment.get("paper_signal_config_reference") or {}, assessment.get("development_evidence_reference") or {}
    for reference in (contract_ref, signal_ref, evidence_ref):
        if not isinstance(reference.get("path"), str) or repository_ref(reference["path"])["sha256"] != reference.get("sha256"):
            raise ValueError("day-rule admission evidence drifted from its frozen bytes")
    import yaml
    contract = yaml.safe_load((root / contract_ref["path"]).read_text(encoding="utf-8"))
    risk, holding = contract.get("risk") or {}, contract.get("holding") or {}
    loss, costs, stop = risk.get("maximum_planned_loss_twd"), risk.get("stress_cost_buffer_twd"), risk.get("protective_stop_points")
    if (admission.get("risk_approved") is not False or admission.get("broker_authorized") is not False or admission.get("live_effect") != "none"
            or assessment.get("qualification_decision") != "eligible_for_provisional_paper_observation" or assessment.get("lane") != "day"
            or assessment.get("session") != "day" or assessment.get("end_of_day_flat_required") is not True
            or contract.get("paper_signal_contract_schema_version") != 4 or contract.get("lane") != "day"
            or contract.get("status") != "frozen" or contract.get("strategy_id") != strategy_id or contract.get("version") != version
            or contract.get("exit_schedule") != DAY_RULE_EXIT_SCHEDULE
            or type(loss) is not int or type(costs) not in (int, float) or type(stop) not in (int, float) or stop * 10 + costs != loss
            or loss != assessment.get("frozen_planned_loss_twd") or not 0 < loss <= 4000 or risk.get("maximum_contracts") != 1
            or holding != {"maximum_trading_days": 1, "weekend_holding": False, "weekend_stress_loss_twd": 0, "overnight_stress_twd": 0, "regime_policy": "ignore_after_entry", "roll_allowed": False}
            or not 0.6 <= risk.get("regime_confidence_threshold", 0) <= 0.85):
        raise ValueError("day-rule contract differs from its frozen admission")
    return {
        "portfolio_runtime_context_schema_version": 1, "context_id": "tmf-portfolio-runtime", "version": "1.0.0",
        "task_id": "portfolio-" + hashlib.sha256(f"{strategy_id}@{version}".encode()).hexdigest()[:24],
        "mode": "paper", "status": "active", "product": "TMF", "strategy_id": strategy_id, "strategy_version": version,
        "strategy_stage": "provisional_paper", "entry": declaration["entry"], "signal_config_reference": dict(signal_ref),
        "lane": "day", "execution_session": "day", "maximum_contracts": 1,
        "planned_loss_twd": loss, "round_trip_costs_twd": float(costs), "stop_distance_points": float(stop),
        "maximum_holding_trading_days": 1, "regime_policy": "ignore_after_entry", "held_regimes": list(declaration["held_regimes"]),
        "regime_confidence_threshold": float(risk["regime_confidence_threshold"]), "overnight_stress_twd": 0, "weekend_holding": False,
        "weekend_stress_loss_twd": 0, "weekend_evidence_id": "", "roll_allowed": False, "roll_maximum_cost_twd": 0,
        "roll_evidence_id": "", "operational_release_id": release_id, "strategy_state_reference": repository_ref(state_path),
        "repository_evidence": [repository_ref(library_path), repository_ref(admission_path), dict(contract_ref), dict(signal_ref), dict(evidence_ref), refs["limits_decision"]],
        "simulation": True, "broker_orders": True, "automation_initial_state": "ACTIVE", "live_effect": "none",
    }
