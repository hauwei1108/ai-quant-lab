"""Pure lifecycle rules for disabled provisional Experimental Paper candidates.

This module grants no Paper, Risk, Broker, schedule, or Live authority.  It only
normalizes frozen evidence and calculates deterministic queue/roster state.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta
import math
import re
from typing import Any


class ProvisionalPaperError(ValueError):
    pass


SHA256 = re.compile(r"^[0-9a-f]{64}$")
REQUIRED_FROZEN_FIELDS = (
    "hypothesis",
    "direction",
    "regime",
    "signal",
    "entry",
    "exit",
    "holding",
    "cost",
    "risk",
)
ALLOWED_EVIDENCE_GAPS = {
    "complete_round_trips_8_to_11",
    "recent_window_duration_insufficient",
    "fewer_than_8_complete_round_trips",
    "no_qualifying_historical_trades",
}
ELIGIBLE_DECISIONS = {"eligible_for_provisional_paper_observation"}
# Portfolio lanes a provisional candidate may declare.  The day lane keeps the
# original contract (one round trip, flat at 13:43).  The multi-day lane holds
# one contract across sessions for a predeclared number of trading days with
# a frozen stop; its weekend and overnight exposure must be declared up front
# (workspace/decisions/2026-08-30-provisional-and-multi-day-paper-design.md,
# items 8-11, and rules/tmf-multi-day-paper-1.8.0.yaml `holding`).
LANES = {"day", "multi_day"}
MULTI_DAY_MAXIMUM_HOLDING_TRADING_DAYS = 20


def _aware_time(value: Any, field: str) -> datetime:
    if not isinstance(value, str):
        raise ProvisionalPaperError(f"{field} is required")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ProvisionalPaperError(f"{field} is invalid") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ProvisionalPaperError(f"{field} must include timezone")
    return parsed


def _identity(record: dict[str, Any]) -> tuple[str, str]:
    strategy_id = record.get("strategy_id")
    version = record.get("version")
    if not isinstance(strategy_id, str) or not strategy_id.strip():
        raise ProvisionalPaperError("strategy_id is invalid")
    if not isinstance(version, str) or not version.strip():
        raise ProvisionalPaperError("version is invalid")
    return strategy_id, version


def _finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


# The frozen rerun's environment names its evidence reference. Since
# 2026-10-22 it is the Paper host's Development environment; frozen evidence
# from the retired AWS Development environment keeps its own name and passes.
EVIDENCE_REFERENCES = {
    "development": "development_evidence_reference",
    "aws_development": "aws_development_evidence_reference",
}


def _artifact_reference(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and isinstance(value.get("path"), str)
        and value["path"].startswith("workspace/")
        and ".." not in value["path"]
        and SHA256.fullmatch(str(value.get("sha256", ""))) is not None
    )


def assess_provisional_admission(
    candidate: dict[str, Any], *, absolute_planned_loss_twd: int = 4000,
) -> dict[str, Any]:
    """Assess one frozen candidate without activating it.

    Passing this assessment grants only provisional observation eligibility,
    never formal Qualification.  All other failures are terminal for this
    frozen version rather than tunable rescue prompts.
    """

    if not isinstance(candidate, dict):
        raise ProvisionalPaperError("candidate must be an object")
    if not isinstance(absolute_planned_loss_twd, int) or isinstance(absolute_planned_loss_twd, bool) or absolute_planned_loss_twd <= 0:
        raise ProvisionalPaperError("absolute planned-loss cap must be a positive integer")
    strategy_id, version = _identity(candidate)
    admitted_at = _aware_time(candidate.get("admitted_at"), "admitted_at")
    reasons: list[str] = []

    lane = candidate.get("lane", "day")
    if (
        candidate.get("product") != "TMF"
        or candidate.get("session") != "day"
        or candidate.get("simulation") is not True
        or candidate.get("live_effect") != "none"
        or candidate.get("maximum_contracts") != 1
        or lane not in LANES
        or candidate.get("end_of_day_flat_required") is not (lane == "day")
    ):
        reasons.append("unsupported_exposure_scope")
    if lane == "multi_day":
        holding = candidate.get("maximum_holding_trading_days")
        if (
            not isinstance(holding, int)
            or isinstance(holding, bool)
            or not 1 <= holding <= MULTI_DAY_MAXIMUM_HOLDING_TRADING_DAYS
        ):
            reasons.append("multi_day_holding_invalid")
        overnight = candidate.get("overnight_stress_twd")
        weekend = candidate.get("weekend_holding")
        weekend_stress = candidate.get("weekend_stress_loss_twd")
        planned = candidate.get("frozen_planned_loss_twd")
        if not isinstance(overnight, int) or isinstance(overnight, bool) or overnight < 0:
            reasons.append("overnight_stress_undeclared")
        if not isinstance(weekend, bool):
            reasons.append("weekend_declaration_invalid")
        elif weekend and (
            not isinstance(weekend_stress, int)
            or isinstance(weekend_stress, bool)
            or not isinstance(planned, int)
            or isinstance(planned, bool)
            or weekend_stress < planned
        ):
            reasons.append("weekend_declaration_invalid")
        elif not weekend and weekend_stress not in (None, 0):
            reasons.append("weekend_declaration_invalid")
    elif any(
        field in candidate
        for field in ("maximum_holding_trading_days", "weekend_holding", "weekend_stress_loss_twd", "overnight_stress_twd")
    ):
        reasons.append("unsupported_exposure_scope")

    planned_loss = candidate.get("frozen_planned_loss_twd")
    if (
        not isinstance(planned_loss, int)
        or isinstance(planned_loss, bool)
        or not 0 < planned_loss <= absolute_planned_loss_twd
    ):
        reasons.append("planned_loss_invalid_or_over_cap")

    complete_round_trips = candidate.get("complete_round_trips")
    if (
        not isinstance(complete_round_trips, int)
        or isinstance(complete_round_trips, bool)
        or complete_round_trips < 0
    ):
        reasons.append("complete_round_trips_invalid")

    for field in (
        "normal_cost_net_twd",
        "stress_cost_net_twd",
        "net_without_largest_winner_twd",
    ):
        value = candidate.get(field)
        if field in candidate and field == "net_without_largest_winner_twd" and complete_round_trips == 0 and value is None:
            continue
        if not _finite_number(value):
            reasons.append(f"{field}_invalid")
        elif complete_round_trips == 0 and value != 0:
            reasons.append("zero_trade_result_has_pnl")

    if candidate.get("data_integrity_passed") is not True:
        reasons.append("data_integrity_failed")
    environment = candidate.get("evidence_environment")
    evidence_reference = EVIDENCE_REFERENCES.get(environment) if isinstance(environment, str) else None
    if evidence_reference is None:
        reasons.append("formal_evidence_not_from_development")
        evidence_reference = "development_evidence_reference"
    for other in EVIDENCE_REFERENCES.values():
        if other != evidence_reference and other in candidate:
            reasons.append("evidence_reference_for_another_environment")
    for field in (
        evidence_reference,
        "data_contract_reference",
        "paper_signal_config_reference",
    ):
        if not _artifact_reference(candidate.get(field)):
            reasons.append(f"{field}_invalid")

    frozen_contract = candidate.get("frozen_contract")
    if not isinstance(frozen_contract, dict) or any(
        field not in frozen_contract or frozen_contract[field] in (None, "")
        for field in REQUIRED_FROZEN_FIELDS
    ):
        reasons.append("frozen_contract_incomplete")
    if not SHA256.fullmatch(str(candidate.get("frozen_contract_sha256", ""))):
        reasons.append("frozen_contract_sha256_invalid")

    evidence_gaps = candidate.get("evidence_gaps")
    if not isinstance(evidence_gaps, list) or any(not isinstance(item, str) for item in evidence_gaps):
        reasons.append("evidence_gaps_invalid")
        evidence_gaps = []
    elif len(evidence_gaps) != len(set(evidence_gaps)):
        reasons.append("duplicate_evidence_gap")
    elif any(item not in ALLOWED_EVIDENCE_GAPS for item in evidence_gaps):
        reasons.append("forbidden_evidence_gap")

    if isinstance(complete_round_trips, int) and not isinstance(complete_round_trips, bool):
        has_low_trade_gap = "complete_round_trips_8_to_11" in evidence_gaps
        if has_low_trade_gap and not 8 <= complete_round_trips <= 11:
            reasons.append("low_trade_count_gap_inconsistent")
        if "fewer_than_8_complete_round_trips" in evidence_gaps and not 0 <= complete_round_trips < 8:
            reasons.append("low_trade_count_gap_inconsistent")
        if "no_qualifying_historical_trades" in evidence_gaps and complete_round_trips != 0:
            reasons.append("zero_trade_gap_inconsistent")

    failures = candidate.get("failure_classes", [])
    if not isinstance(failures, list) or any(not isinstance(item, str) for item in failures):
        reasons.append("failure_classes_invalid")
    elif failures:
        reasons.append("candidate_has_non_provisional_failure")

    if reasons:
        return {
            "status": "ineligible",
            "strategy_id": strategy_id,
            "version": version,
            "reasons": sorted(set(reasons)),
            "new_risk": False,
            "live_effect": "none",
        }

    normalized = deepcopy(candidate)
    limitations = []
    if complete_round_trips < 8:
        limitations.append("historical_trade_sample_insufficient")
    if complete_round_trips == 0:
        limitations.append("historical_trade_execution_not_observed")
    for field in ("normal_cost_net_twd", "stress_cost_net_twd", "net_without_largest_winner_twd"):
        if candidate.get(field) is not None and candidate[field] <= 0:
            limitations.append(f"{field}_not_positive")
    normalized.update(
        {
            "status": "pending",
            "admitted_at": admitted_at.isoformat(),
            "admission_class": "provisional",
            "qualification_decision": "eligible_for_provisional_paper_observation",
            "qualification_authority": False,
            "observation_attempts": 0,
            "new_risk": False,
            "live_effect": "none",
        }
    )
    if limitations:
        normalized["research_limitations"] = limitations
    return normalized


def next_provisional_observation(admissions: list[dict[str, Any]]) -> dict[str, Any]:
    """Return the oldest immutable pending admission; never activate it."""

    if not isinstance(admissions, list):
        raise ProvisionalPaperError("admissions must be a list")
    eligible: list[tuple[datetime, str, str, dict[str, Any]]] = []
    seen: set[tuple[str, str]] = set()
    for item in admissions:
        if not isinstance(item, dict):
            raise ProvisionalPaperError("admission must be an object")
        identity = _identity(item)
        if identity in seen:
            raise ProvisionalPaperError("duplicate strategy admission")
        seen.add(identity)
        if item.get("status") != "pending":
            continue
        if (
            item.get("qualification_decision") not in ELIGIBLE_DECISIONS
            or item.get("simulation") is not True
            or item.get("live_effect") != "none"
        ):
            continue
        eligible.append((_aware_time(item.get("admitted_at"), "admitted_at"), *identity, item))
    if not eligible:
        return {"status": "empty", "new_risk": False, "live_effect": "none"}
    _, _, _, source = min(eligible, key=lambda value: value[:3])
    reservation = deepcopy(source)
    reservation["status"] = "reserved_for_observation"
    reservation["new_risk"] = False
    reservation["current_fixed_paper_effect"] = "none_until_separate_activation"
    return reservation


def advance_observation(
    reservation: dict[str, Any], observation: dict[str, Any], active_roster: list[dict[str, Any]],
    *, maximum_roster_size: int = 5,
) -> dict[str, Any]:
    """Calculate cash, completed-trade, or safety-failure lifecycle outcome."""

    if reservation.get("status") != "reserved_for_observation":
        raise ProvisionalPaperError("observation requires a reservation")
    if not isinstance(observation, dict):
        raise ProvisionalPaperError("observation must be an object")
    if not isinstance(active_roster, list):
        raise ProvisionalPaperError("active_roster must be a list")
    if not isinstance(maximum_roster_size, int) or isinstance(maximum_roster_size, bool) or maximum_roster_size <= 0:
        raise ProvisionalPaperError("maximum_roster_size must be positive")
    if len(active_roster) > maximum_roster_size:
        raise ProvisionalPaperError("active roster exceeds maximum size")

    reservation_identity = _identity(reservation)
    roster_identities: set[tuple[str, str]] = set()
    for entry in active_roster:
        if not isinstance(entry, dict):
            raise ProvisionalPaperError("roster entry must be an object")
        identity = _identity(entry)
        if identity in roster_identities:
            raise ProvisionalPaperError("duplicate active roster identity")
        roster_identities.add(identity)
    if reservation_identity in roster_identities:
        raise ProvisionalPaperError("reserved strategy is already active")

    outcome = observation.get("outcome")
    updated = deepcopy(reservation)
    updated["observation_attempts"] = int(updated.get("observation_attempts", 0)) + 1
    updated["new_risk"] = False
    updated["live_effect"] = "none"
    if outcome == "cash":
        updated["status"] = "pending"
        updated["last_observation"] = "cash"
        return {"admission": updated, "active_roster": deepcopy(active_roster), "pnl_effect": "none"}
    if outcome == "safety_failure":
        updated["status"] = "paused_recovery_gate"
        updated["last_observation"] = "safety_failure"
        return {"admission": updated, "active_roster": deepcopy(active_roster), "pnl_effect": "none"}
    if outcome != "complete_round_trip":
        raise ProvisionalPaperError("unsupported observation outcome")

    observed_at = _aware_time(observation.get("observed_at"), "observed_at")
    required_terminal = ("risk_trace", "exit_trace", "flat_confirmed", "reconciliation_confirmed", "decision_trace")
    if any(observation.get(field) is not True for field in required_terminal):
        raise ProvisionalPaperError("complete round trip lacks safe terminal evidence")
    updated["observation_completed_at"] = observed_at.isoformat()
    updated["last_observation"] = "complete_round_trip"
    if len(active_roster) >= maximum_roster_size:
        updated["status"] = "waiting_for_roster_capacity"
        return {
            "admission": updated,
            "active_roster": deepcopy(active_roster),
            "pnl_effect": "observation_only",
        }

    updated["status"] = "active_roster"
    updated["roster_entered_at"] = observed_at.isoformat()
    updated["complete_paper_trades"] = 0
    roster = deepcopy(active_roster)
    roster.append(updated)
    return {"admission": updated, "active_roster": roster, "pnl_effect": "observation_only"}


def fill_roster_capacity(
    waiting: list[dict[str, Any]], active_roster: list[dict[str, Any]], *, maximum_roster_size: int = 5,
) -> dict[str, list[dict[str, Any]]]:
    """Move the oldest completed observations into free roster slots."""

    if not isinstance(waiting, list) or not isinstance(active_roster, list):
        raise ProvisionalPaperError("waiting and active_roster must be lists")
    if not isinstance(maximum_roster_size, int) or isinstance(maximum_roster_size, bool) or maximum_roster_size <= 0:
        raise ProvisionalPaperError("maximum_roster_size must be positive")
    if len(active_roster) > maximum_roster_size:
        raise ProvisionalPaperError("active roster exceeds maximum size")
    identities = {_identity(item) for item in active_roster}
    if len(identities) != len(active_roster):
        raise ProvisionalPaperError("duplicate active roster identity")
    candidates: list[tuple[datetime, str, str, dict[str, Any]]] = []
    waiting_identities: set[tuple[str, str]] = set()
    for item in waiting:
        identity = _identity(item)
        if identity in identities:
            raise ProvisionalPaperError("waiting identity already active")
        if identity in waiting_identities:
            raise ProvisionalPaperError("duplicate waiting identity")
        waiting_identities.add(identity)
        if item.get("status") != "waiting_for_roster_capacity":
            raise ProvisionalPaperError("waiting entry has invalid status")
        candidates.append((*(_aware_time(item.get("observation_completed_at"), "observation_completed_at"), *identity), item))
    remaining = [deepcopy(item) for _, _, _, item in sorted(candidates, key=lambda value: value[:3])]
    roster = deepcopy(active_roster)
    while remaining and len(roster) < maximum_roster_size:
        promoted = remaining.pop(0)
        promoted["status"] = "active_roster"
        promoted["roster_entered_at"] = promoted["observation_completed_at"]
        promoted["complete_paper_trades"] = 0
        roster.append(promoted)
    return {"active_roster": roster, "waiting": remaining}


def revalidation_due(entry: dict[str, Any], *, as_of: datetime) -> dict[str, Any]:
    """Report revalidation timing only; never evict or promote a strategy."""

    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ProvisionalPaperError("as_of must include timezone")
    if entry.get("status") != "active_roster":
        raise ProvisionalPaperError("revalidation requires an active roster entry")
    entered_at = _aware_time(entry.get("roster_entered_at"), "roster_entered_at")
    trades = entry.get("complete_paper_trades")
    if not isinstance(trades, int) or isinstance(trades, bool) or trades < 0:
        raise ProvisionalPaperError("complete_paper_trades is invalid")
    reasons: list[str] = []
    if trades >= 10:
        reasons.append("ten_complete_paper_trades")
    if as_of >= entered_at + timedelta(days=90):
        reasons.append("ninety_calendar_days")
    return {"due": bool(reasons), "reasons": reasons, "automatic_eviction": False, "live_effect": "none"}
