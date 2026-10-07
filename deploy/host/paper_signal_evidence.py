"""Bounded, read-only explanation of an already accepted premarket decision.

No imports from the trading repository, source refresh, Signal recomputation,
Broker calls, SQLite writes or authorization are permitted here.
"""
from __future__ import annotations

import base64
from contextlib import closing
from datetime import date, datetime
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys

MAX_ARTIFACT_BYTES = 256 * 1024


def decode_bytes(value):
    if not isinstance(value, str):
        raise ValueError("canonical_bytes_missing")
    return base64.b64decode(value, validate=True)


def artifact_observation(raw, proposal):
    if not raw or len(raw) > MAX_ARTIFACT_BYTES:
        raise ValueError("artifact_size_invalid")
    a = json.loads(raw)
    if (a.get("schema_version") != "1" or a.get("purpose") != "paper"
        or a.get("as_of") != proposal["trading_date"]
        or a.get("strategy_id") != proposal["strategy_id"]
        or a.get("strategy_version") != proposal["strategy_version"]
        or a.get("data_product") != "TMF"
        or not re.fullmatch(r"sig-[0-9a-f]{20}", a.get("signal_id", ""))
        or a.get("raw_signal") not in {"flat", "long", "short"}
        or a.get("effective_signal") not in {"flat", "long", "short"}
        or not isinstance(a.get("portfolio_eligible"), bool)
        or any(a.get(k) is not False for k in ("portfolio_decision", "risk_approved", "execution_authorized"))
        or a.get("lifecycle_effect") != "none"):
        raise ValueError("artifact_identity_invalid")
    detail, gate = a.get("signal_detail"), a.get("regime_gate")
    if (not isinstance(detail, dict) or detail.get("as_of") != a["as_of"]
        or detail.get("raw_signal") != a["raw_signal"]
        or not isinstance(gate, dict) or not isinstance(gate.get("passed"), bool)):
        raise ValueError("artifact_detail_invalid")
    return a


def projection(a, raw):
    detail, gate = a["signal_detail"], a["regime_gate"]
    result = {key: a[key] for key in ("signal_id", "strategy_id", "strategy_version", "as_of", "raw_signal", "effective_signal", "portfolio_eligible")}
    result.update(artifact_sha256=hashlib.sha256(raw).hexdigest(),
                  decision_reason=detail.get("decision_reason", "not_reported_by_engine"),
                  regime_gate_passed=gate["passed"], regime_gate_reason=gate.get("reason"))
    # Never emit arbitrary engine fields. These are bounded market diagnostics.
    fields = ("institutional_date", "night_context_date", "selected_contract", "checks", "foreign_position_diagnostics")
    for key in fields:
        if key in detail and len(json.dumps(detail[key], ensure_ascii=True)) <= 4096:
            result[key] = detail[key]
    return result


def inspect_signal(day: str, db: Path, signal_root: Path):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or date.fromisoformat(day).isoformat() != day:
        raise ValueError("invalid_trading_date")
    result = {"status": "not_observed", "trading_date": day, "phase": "premarket",
              "canonical_decision_changed": False, "transaction_authority": False, "live_effect": "none"}
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.execute("PRAGMA query_only=ON")
        row = conn.execute("SELECT payload_json,created_at FROM runtime_events WHERE event_type=? AND schedule_id=? ORDER BY event_sequence LIMIT 1",
                           ("paper.daily_decision.accepted", "paper-decision-" + day + "-premarket")).fetchone()
    if row is None:
        return dict(result, reason="accepted_decision_missing")
    accepted = json.loads(row[0])
    accepted_at = datetime.fromisoformat(row[1].replace("Z", "+00:00"))
    if accepted_at.tzinfo is None:
        raise ValueError("accepted_time_unverified")
    decision_raw, input_raw, proposal_raw = (decode_bytes(accepted[k]) for k in ("decision_bytes", "input_bytes", "proposal_bytes"))
    decision, snapshot, proposal = map(json.loads, (decision_raw, input_raw, proposal_raw))
    if any(v.get("trading_date") != day or v.get("phase") != "premarket" for v in (decision, snapshot, proposal)):
        raise ValueError("canonical_identity_invalid")
    input_sha = hashlib.sha256(input_raw).hexdigest()
    if proposal.get("input_sha256") != input_sha or decision.get("input_binding", {}).get("input_sha256", decision.get("input_binding", {}).get("input_snapshot_sha256")) != input_sha:
        raise ValueError("canonical_input_binding_invalid")
    result.update(decision_action=decision["action"], decision_sha256=hashlib.sha256(decision_raw).hexdigest(),
                  input_sha256=input_sha, proposal_sha256=hashlib.sha256(proposal_raw).hexdigest(),
                  release_id=snapshot.get("operational_release_id"))
    if proposal.get("action") != "select":
        return dict(result, status="not_evaluated", reason=proposal.get("fallback_reason") or snapshot.get("cash_only_reason") or "chooser_cash")
    if "signal_evaluation" in accepted:
        evidence = accepted["signal_evaluation"]
        if evidence["status"] != "observed":
            return dict(result, reason=evidence["reason"], binding="canonical_journal")
        raw = decode_bytes(evidence["artifact_bytes"])
        if hashlib.sha256(raw).hexdigest() != evidence["artifact_sha256"]:
            raise ValueError("canonical_signal_hash_mismatch")
        a = artifact_observation(raw, proposal)
        return dict(result, status="observed", binding="canonical_journal", signal=projection(a, raw))
    # Old decisions lack the Signal hash. A unique identity/time match is useful
    # diagnostic evidence but is explicitly NOT a canonical hash binding.
    directory = signal_root / day
    if not directory.is_dir() or directory.is_symlink():
        return dict(result, reason="legacy_signal_artifact_unavailable")
    paths = sorted(directory.glob("sig-*.json"))
    if len(paths) > 128:
        return dict(result, reason="legacy_artifact_count_exceeded")
    matches = []
    for path in paths:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_ARTIFACT_BYTES:
            continue
        raw = path.read_bytes()
        try:
            a = artifact_observation(raw, proposal)
            created = datetime.fromisoformat(a["created_at"].replace("Z", "+00:00"))
            earliest = datetime.fromisoformat(snapshot["issued_at"].replace("Z", "+00:00"))
            latest = accepted_at
            if created.tzinfo is None or not earliest <= created <= latest or path.name != a["signal_id"] + ".json":
                continue
            if a["regime_gate"].get("market_agent_regime") != proposal.get("regime"):
                continue
            matches.append((a, raw))
        except (KeyError, ValueError, TypeError):
            continue
    if len(matches) != 1:
        return dict(result, reason="legacy_signal_artifact_ambiguous" if matches else "legacy_signal_artifact_unavailable")
    a, raw = matches[0]
    return dict(result, status="observed", binding="legacy_identity_and_time_only", canonical_signal_binding=False, signal=projection(a, raw))


def main():
    try:
        if len(sys.argv) != 2:
            raise ValueError("invalid_arguments")
        result = inspect_signal(sys.argv[1], Path("/var/lib/aiql/runtime.sqlite3"), Path("/opt/aiql/workspace/signals"))
        print(json.dumps(result, ensure_ascii=True, separators=(",", ":")))
        return 0
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error):
        print(json.dumps({"status":"not_observed", "reason":"signal_evidence_invalid_or_unavailable", "transaction_authority":False,"live_effect":"none"}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
