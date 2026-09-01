"""Deterministic admission ordering for disabled one-day Experimental Paper trials."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import re
from typing import Any


class PaperTrialQueueError(ValueError):
    pass


SHA256 = re.compile(r"^[0-9a-f]{64}$")
IMAGE = re.compile(r"^[^\s@]+@sha256:[0-9a-f]{64}$")
SUPPORTED_TRIAL_MARKET_EVIDENCE_ROOTS = {
    "workspace/data/market/finmind/TaiwanFuturesDaily/TMF",
    "workspace/data/market/finmind/TaiwanFuturesDaily/TX",
    "workspace/data/market/finmind/InstitutionalDerivatives/TX-INSTITUTIONAL",
    "workspace/data/market/twse/TwseSectorTotalReturn/TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN",
}


def _time(value: Any) -> datetime:
    if not isinstance(value, str):
        raise PaperTrialQueueError("qualification timestamp is required")
    try:
        return datetime.fromisoformat(value)
    except ValueError as exc:
        raise PaperTrialQueueError("qualification timestamp is invalid") from exc


def next_trial(admissions: list[dict[str, Any]], *, absolute_planned_loss_twd: int = 6000) -> dict[str, Any]:
    """Return the unique next safe trial without creating a Paper activation.

    The input records are immutable qualification summaries supplied by a caller.
    Only an already-qualified, single-contract, TMF day-session simulation candidate
    with a frozen loss at or below the approved absolute cap can be selected.
    """

    if absolute_planned_loss_twd <= 0:
        raise PaperTrialQueueError("absolute planned-loss cap must be positive")
    eligible: list[tuple[datetime, str, str, int, dict[str, Any]]] = []
    seen: set[tuple[str, str]] = set()
    for item in admissions:
        if not isinstance(item, dict):
            raise PaperTrialQueueError("admission must be an object")
        strategy_id = item.get("strategy_id")
        version = item.get("version")
        identity = (strategy_id, version)
        if not isinstance(strategy_id, str) or not strategy_id or not isinstance(version, str) or not version:
            raise PaperTrialQueueError("strategy identity is invalid")
        if identity in seen:
            raise PaperTrialQueueError("duplicate strategy admission")
        seen.add(identity)
        if item.get("status") != "pending":
            continue
        decision = item.get("qualification_decision")
        qualified = decision == "eligible_for_experimental_paper"
        provisional = (
            decision == "eligible_for_provisional_paper_observation"
            and item.get("admission_class") == "provisional"
            and item.get("qualification_authority") is False
        )
        if (
            not qualified and not provisional
            or item.get("product") != "TMF"
            or item.get("session") != "day"
            or item.get("simulation") is not True
            or item.get("live_effect") != "none"
            or item.get("maximum_contracts") != 1
            or item.get("end_of_day_flat_required") is not True
        ):
            continue
        planned_loss = item.get("frozen_planned_loss_twd")
        if not isinstance(planned_loss, int) or isinstance(planned_loss, bool) or not 0 < planned_loss <= absolute_planned_loss_twd:
            continue
        eligible.append((_time(item.get("qualified_at") if qualified else item.get("admitted_at")), strategy_id, version, planned_loss, item))
    if not eligible:
        return {
            "status": "empty",
            "new_risk": False,
            "live_effect": "none",
        }
    _, strategy_id, version, planned_loss, source = min(eligible, key=lambda value: value[:3])
    return {
        "status": "reserved_next_eligible_day",
        "strategy_id": strategy_id,
        "version": version,
        "frozen_planned_loss_twd": planned_loss,
        "maximum_contracts": 1,
        "session": "day",
        "simulation": True,
        "end_of_day_flat_required": True,
        "qualification_reference": source.get("qualification_reference"),
        "qualification_decision": source.get("qualification_decision"),
        "market_evidence_roots": source.get("market_evidence_roots"),
        "paper_signal_config_reference": source.get("paper_signal_config_reference"),
        "new_risk": False,
        "live_effect": "none",
    }


def prepare_trial_context(
    reservation: dict[str, Any], *, trial_date: date, release_id: str,
    image_digest: str, decision_sha256: str, queue_contract_sha256: str,
    now: datetime,
) -> dict[str, Any]:
    """Create the exact one-day Trial Context; callers still must keep it disabled."""
    if reservation.get("status") != "reserved_next_eligible_day":
        raise PaperTrialQueueError("only a reservation can create a trial context")
    reference = reservation.get("qualification_reference")
    roots = reservation.get("market_evidence_roots")
    signal_config = reservation.get("paper_signal_config_reference")
    if (
        not isinstance(reference, dict)
        or not isinstance(reference.get("path"), str)
        or not SHA256.fullmatch(str(reference.get("sha256", "")))
        or not isinstance(signal_config, dict)
        or not isinstance(signal_config.get("path"), str)
        or not signal_config["path"].startswith("workspace/")
        or ".." in signal_config["path"]
        or not SHA256.fullmatch(str(signal_config.get("sha256", "")))
        or not isinstance(roots, list) or not roots
        or len(set(roots)) != len(roots)
        or not all(isinstance(item, str) and item in SUPPORTED_TRIAL_MARKET_EVIDENCE_ROOTS for item in roots)
        or not isinstance(release_id, str) or not release_id
        or not IMAGE.fullmatch(image_digest)
        or not SHA256.fullmatch(decision_sha256)
        or not SHA256.fullmatch(queue_contract_sha256)
        or now.tzinfo is None
    ):
        raise PaperTrialQueueError("trial context inputs are invalid")
    starts = datetime.combine(trial_date, datetime.min.time(), tzinfo=now.tzinfo).replace(hour=8, minute=0)
    expires = starts + timedelta(hours=7)
    return {
        "trial_context_schema_version": 1,
        "context_id": "qualified-single-day-paper-trial",
        "version": "1.0.0",
        "task_id": "qualified-single-day-paper-trial-" + trial_date.strftime("%Y%m%d"),
        "mode": "paper", "status": "active", "product": "TMF", "execution_session": "day",
        "maximum_total_contracts": 1,
        "maximum_planned_loss_twd": reservation["frozen_planned_loss_twd"],
        "eligible_strategy_id": reservation["strategy_id"],
        "eligible_strategy_version": reservation["version"],
        "eligible_strategy_stage": "provisional_paper" if reservation.get("qualification_decision") == "eligible_for_provisional_paper_observation" else "experimental_paper",
        "market_evidence_roots": roots,
        "paper_signal_config_reference": signal_config,
        "trial_date": trial_date.isoformat(), "not_before": starts.isoformat(), "expires_at": expires.isoformat(),
        "operational_release_id": release_id, "exact_image_digest": image_digest,
        "decision_sha256": decision_sha256, "queue_contract_sha256": queue_contract_sha256,
        "qualification_reference": reference,
        "simulation": True, "live_effect": "none", "automation_initial_state": "PAUSED",
    }


def prepare_trial_rehearsal_context(
    reservation: dict[str, Any], *, trial_date: date, release_id: str,
    image_digest: str, decision_sha256: str, queue_contract_sha256: str,
    now: datetime,
) -> dict[str, Any]:
    """Create a future-date, zero-transaction-only Context for control smoke.

    The status makes this incompatible with every active Trial loader.  Only
    the dedicated control-rehearsal loader accepts it, and it never grants a
    decision, market, Risk, Broker, Simulation, or Live capability.
    """

    context = prepare_trial_context(
        reservation, trial_date=trial_date, release_id=release_id,
        image_digest=image_digest, decision_sha256=decision_sha256,
        queue_contract_sha256=queue_contract_sha256, now=now,
    )
    context["status"] = "rehearsal"
    context["task_id"] = "qualified-single-day-paper-trial-rehearsal-" + trial_date.strftime("%Y%m%d")
    return context
