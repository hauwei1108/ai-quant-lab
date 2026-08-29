"""Deterministic admission ordering for disabled one-day Experimental Paper trials."""

from __future__ import annotations

from datetime import datetime
from typing import Any


class PaperTrialQueueError(ValueError):
    pass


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
        if (
            item.get("qualification_decision") != "eligible_for_experimental_paper"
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
        eligible.append((_time(item.get("qualified_at")), strategy_id, version, planned_loss, item))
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
        "new_risk": False,
        "live_effect": "none",
    }
