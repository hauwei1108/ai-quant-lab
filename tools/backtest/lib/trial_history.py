"""Append-only research trial summaries, independent of disposable run files.

The normal durable destination is the Development environment's own EBS
SQLite file. A local caller must explicitly supply a temporary QA database.
This inventory never claims that unrecorded historical research is complete.
"""
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class TrialHistoryError(ValueError):
    pass


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def stamp(value: str) -> str:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise TrialHistoryError("trial timestamp must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat()


def default_database(repository_root: Path) -> Path | None:
    if repository_root.resolve() == Path("/opt/aiql") and Path("/var/lib/aiql").is_dir():
        return Path("/var/lib/aiql/research-trials.sqlite3")
    return None


def family_id(candidate: dict[str, Any], strategy_id: str) -> str:
    lineage = candidate.get("research_lineage") or {}
    return str(lineage.get("family_id") or "legacy:" + strategy_id)


def summary(run: dict[str, Any], candidate: dict[str, Any], source_sha256: str) -> dict[str, Any]:
    result = run.get("result") or {}
    metrics = result.get("metrics") or {}
    config = run.get("config") or {}
    sample = result.get("sample") or {}
    sharpe = metrics.get("sharpe_zero_rate")
    if isinstance(sharpe, bool) or not isinstance(sharpe, (int, float)) or not math.isfinite(sharpe):
        sharpe = None
    strategy = str(run.get("strategy_id") or candidate.get("strategy_id") or "")
    run_id = str(run.get("run_id") or "")
    if not strategy or not run_id or len(source_sha256) != 64 or any(c not in "0123456789abcdef" for c in source_sha256):
        raise TrialHistoryError("trial identity is incomplete")
    return {
        "run_id": run_id,
        "created_at": stamp(run["created_at"]),
        "run_created_at": str(run["created_at"]),
        "family_id": family_id(candidate, strategy),
        "strategy_id": strategy,
        "strategy_version": str(run.get("strategy_version") or run.get("version") or candidate.get("version") or ""),
        "data_product": run.get("data_product"),
        "sample": {"start": str(sample.get("start") or config.get("evaluation_start_date") or config.get("start_date") or ""), "end": str(sample.get("end") or config.get("evaluation_end_date") or config.get("end_date") or "")},
        "cost_points_per_side": config.get("cost_points_per_side"),
        "annualization_periods": config.get("annualization_periods", 252),
        "input_fingerprint_sha256": hashlib.sha256(canonical(run.get("input_fingerprint")).encode()).hexdigest(),
        "source_run_sha256": source_sha256,
        "result_sha256": hashlib.sha256(canonical(result).encode()).hexdigest(),
        "sharpe_zero_rate": sharpe,
        "round_trips": metrics.get("round_trips"),
        "net_pnl_points": metrics.get("net_pnl_points", metrics.get("total_pnl_points")),
        "integrity_failure": (run.get("integrity_failure") or {}).get("code"),
        "authority_effect": "none",
    }


def record(database: Path, item: dict[str, Any]) -> dict[str, Any]:
    database = database.resolve()
    database.parent.mkdir(parents=True, exist_ok=True)
    payload = canonical(item)
    digest = hashlib.sha256(payload.encode()).hexdigest()
    with closing(sqlite3.connect(database, timeout=10)) as connection, connection:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        if tables - {"research_trials"}:
            raise TrialHistoryError("trial history must use its own Development database")
        connection.execute("""CREATE TABLE IF NOT EXISTS research_trials (
            run_id TEXT PRIMARY KEY, family_id TEXT NOT NULL, created_at TEXT NOT NULL,
            recorded_at TEXT NOT NULL, payload TEXT NOT NULL, sha256 TEXT NOT NULL)""")
        connection.execute("CREATE INDEX IF NOT EXISTS research_trials_family_time ON research_trials(family_id,created_at)")
        connection.execute("CREATE TRIGGER IF NOT EXISTS research_trials_no_update BEFORE UPDATE ON research_trials BEGIN SELECT RAISE(ABORT,'research trials are append-only'); END")
        connection.execute("CREATE TRIGGER IF NOT EXISTS research_trials_no_delete BEFORE DELETE ON research_trials BEGIN SELECT RAISE(ABORT,'research trials are append-only'); END")
        connection.execute("BEGIN IMMEDIATE")
        existing = connection.execute("SELECT payload,sha256 FROM research_trials WHERE run_id=?", (item["run_id"],)).fetchone()
        if existing:
            previous=json.loads(existing[0])
            ignored={"created_at","run_created_at","source_run_sha256"}
            if {key:value for key,value in previous.items() if key not in ignored} != {key:value for key,value in item.items() if key not in ignored}:
                raise TrialHistoryError("a recorded run cannot be overwritten")
            if hashlib.sha256(existing[0].encode()).hexdigest()!=existing[1]:
                raise TrialHistoryError("trial history integrity mismatch")
            return {"status": "recorded", "replayed": True, "sha256": existing[1], "first_created_at":previous["run_created_at"]}
        connection.execute("INSERT INTO research_trials VALUES(?,?,?,?,?,?)", (item["run_id"], item["family_id"], item["created_at"], datetime.now(timezone.utc).isoformat(), payload, digest))
    return {"status": "recorded", "replayed": False, "sha256": digest}


def lookup(database: Path, run_id: str) -> dict[str, Any] | None:
    if not database.is_file(): return None
    with closing(sqlite3.connect(database.resolve().as_uri()+"?mode=ro",uri=True)) as connection:
        row=connection.execute("SELECT payload,sha256 FROM research_trials WHERE run_id=?",(run_id,)).fetchone()
    if row is None: return None
    if hashlib.sha256(row[0].encode()).hexdigest()!=row[1]: raise TrialHistoryError("trial history integrity mismatch")
    return json.loads(row[0])


def inventory(database: Path, family: str, as_of: str, cohort: dict[str, Any]) -> dict[str, Any]:
    if not database.is_file():
        raise TrialHistoryError("durable trial history is unavailable")
    cutoff = stamp(as_of)
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        project_count = connection.execute("SELECT COUNT(*) FROM research_trials WHERE created_at<=?", (cutoff,)).fetchone()[0]
        rows = connection.execute("SELECT payload,sha256 FROM research_trials WHERE family_id=? AND created_at<=? ORDER BY created_at,run_id", (family, cutoff)).fetchall()
    selected = []
    family_count = 0
    for payload, digest in rows:
        if hashlib.sha256(payload.encode()).hexdigest() != digest:
            raise TrialHistoryError("trial history integrity mismatch")
        item = json.loads(payload)
        family_count += 1
        if all(item.get(key) == cohort.get(key) for key in ("sample", "data_product", "cost_points_per_side", "annualization_periods")) and item.get("sharpe_zero_rate") is not None:
            selected.append({**item, "record_sha256": digest})
    return {
        "family_id": family,
        "as_of": cutoff,
        "project_recorded_run_count": project_count,
        "family_recorded_run_count": family_count,
        "comparable_runs": selected,
        "historical_coverage_complete": False,
        "coverage": "recorded_trials_only",
        "independent_trial_count": None,
        "limitation": "Runs survive file cleanup and span strategy versions. Missing pre-ledger trials and dependence between trials remain unknown.",
        "authority_effect": "none",
    }
