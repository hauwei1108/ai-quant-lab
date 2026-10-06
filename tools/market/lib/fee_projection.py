"""Immutable daily fee facts for the Paper reader; raw transactions stay in DuckDB."""
from __future__ import annotations

from datetime import date
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re

DATASET = "TaiwanSecuritiesLendingFeeCrowding"
PRODUCT = "TAIWAN-SECURITIES-LENDING-FEE-CROWDING"
CONTRACT = {
    "feature_contract_version": "1.0.0",
    "source_dataset": "TaiwanStockSecuritiesLending",
    "stock_id_pattern": "^[1-9][0-9]{3}$",
    "per_stock_fee_aggregation": "volume_weighted_mean",
    "daily_market_fee_aggregation": "cross_sectional_median",
    "decision_usable_from": "next_trading_day_only",
    "account_queries": False,
}


def _read_bytes(path: Path, max_bytes=None):
    if path.is_symlink() or not path.is_file():
        raise ValueError("fee projection requires regular artifacts")
    if max_bytes is not None and path.stat().st_size > max_bytes:
        raise ValueError("fee projection comparison artifact exceeds its byte limit")
    with path.open("rb") as stream:
        raw = stream.read() if max_bytes is None else stream.read(max_bytes + 1)
    if max_bytes is not None and len(raw) > max_bytes:
        raise ValueError("fee projection comparison artifact exceeds its byte limit")
    return raw


def _read_index(root: Path, max_bytes=None):
    index = json.loads(_read_bytes(root / "latest-index.json", max_bytes))
    if index.get("source") != "finmind" or index.get("dataset") != DATASET or index.get("product") != PRODUCT:
        raise ValueError("fee projection index identity differs")
    return index


def load(root: Path, *, cutoff: date, required_date: date, history_start: date):
    """Read the frozen history, excluding facts unavailable at the signal cutoff."""
    if not history_start <= required_date <= cutoff:
        raise ValueError("fee projection date bounds are invalid")
    index = _read_index(root)
    candidates = []
    for snapshot in index.get("snapshots", []):
        start, end = date.fromisoformat(snapshot["requested_start"]), date.fromisoformat(snapshot["requested_end"])
        if start <= history_start <= required_date <= end <= cutoff:
            candidates.append((end, snapshot))
    if not candidates:
        raise ValueError("fee projection does not cover the completed signal date")
    selected = max(enumerate(candidates), key=lambda item: (item[1][0], item[0]))[1][1]
    rows, evidence, _ = _read_snapshot(root, selected)
    if required_date.isoformat() not in {row["date"] for row in rows}:
        raise ValueError("fee projection signal date is unavailable or duplicated")
    return [row for row in rows if history_start <= date.fromisoformat(row["date"]) <= required_date], evidence


def _read_snapshot(root: Path, selected: dict, max_bytes=None):
    def read_artifact(reference, digest, suffix):
        name = PurePosixPath(str(reference).replace("\\", "/")).name
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{4}-[0-9]{2}-[0-9]{2}\.[a-f0-9]{32}\."+suffix, name):
            raise ValueError("fee projection artifact name is invalid")
        path = root / name
        if path.is_symlink() or path.resolve().parent != root.resolve():
            raise ValueError("fee projection artifact leaves its frozen root")
        raw = _read_bytes(path, max_bytes)
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("fee projection artifact hash differs")
        return raw, path

    manifest_raw, manifest_path = read_artifact(
        selected["manifest_path"], selected["manifest_sha256"], r"manifest\.json"
    )
    raw, data_path = read_artifact(selected["data_path"], selected["data_sha256"], "jsonl")
    manifest = json.loads(manifest_raw)
    expected = {
        "source": "finmind", "dataset": DATASET, "product": PRODUCT,
        "immutable": True, "read_only": True, "order_effect": "none",
        "paper_effect": "none", "live_effect": "none", **CONTRACT,
    }
    if (
        any(type(manifest.get(key)) is not type(value) or manifest[key] != value
            for key, value in expected.items())
        or manifest.get("sha256") != selected["data_sha256"]
        or manifest.get("requested_start") != selected["requested_start"]
        or manifest.get("requested_end") != selected["requested_end"]
    ):
        raise ValueError("fee projection data contract differs")
    batches = manifest.get("source_batches")
    if not isinstance(batches, list) or not batches or any(
        not isinstance(item, dict) or not item.get("batch_id")
        or not re.fullmatch(r"[a-f0-9]{64}", str(item.get("sha256", "")))
        for item in batches
    ):
        raise ValueError("fee projection has no bounded source provenance")
    rows = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line]
    if manifest.get("record_count") != len(rows):
        raise ValueError("fee projection row count differs")
    dates = []
    for row in rows:
        day = date.fromisoformat(row["date"])
        count, fee = row.get("unique_security_count"), row.get("median_stock_fee_rate")
        if (
            not date.fromisoformat(selected["requested_start"]) <= day <= date.fromisoformat(selected["requested_end"])
            or type(count) is not int or count <= 0
            or type(fee) not in (int, float) or not math.isfinite(fee) or fee < 0
            or row.get("observation_status") != "complete"
            or row.get("decision_usable_from") != "next_trading_day_only"
        ):
            raise ValueError("fee projection observation is invalid")
        dates.append(day)
    if dates != sorted(set(dates)):
        raise ValueError("fee projection signal date is unavailable or duplicated")
    return rows, [{
        "type": "securities_lending_fee_projection", "path": str(manifest_path),
        "sha256": selected["manifest_sha256"], "data_path": str(data_path),
        "data_sha256": selected["data_sha256"],
    }], manifest


def compare(root: Path, *, left_sha256: str, right_sha256: str):
    """Compare indexed facts and the existing frozen fee gate; never publish or authorize."""
    from tools.backtest.lib.securities_lending_fee_crowding import _signal_dates
    from tools.backtest.lib.tmf_paper_candidates import FEE, SIGNAL_RULES

    if any(not re.fullmatch(r"[a-f0-9]{64}", value) for value in (left_sha256, right_sha256)):
        raise ValueError("fee projection comparison requires two data SHA-256 values")
    if any(path.is_symlink() for path in (root, *root.parents)):
        raise ValueError("fee projection comparison root must not contain symlinks")
    max_bytes = 8 * 1024 * 1024
    index = _read_index(root, max_bytes)

    def read(digest):
        matches = [item for item in index.get("snapshots", []) if item.get("data_sha256") == digest]
        if not matches:
            raise ValueError("fee projection comparison digest is not indexed")
        return _read_snapshot(root, matches[-1], max_bytes)

    left, left_evidence, left_manifest = read(left_sha256)
    right, right_evidence, right_manifest = read(right_sha256)
    for key in ("requested_start", "requested_end"):
        if left_manifest[key] != right_manifest[key]:
            raise ValueError("fee projection comparison date ranges differ")

    def provenance(manifest):
        return sorted((item["batch_id"], item["sha256"], item["requested_start"], item["requested_end"])
                      for item in manifest["source_batches"])

    sources = provenance(left_manifest)
    if sources != provenance(right_manifest):
        raise ValueError("fee projection comparison source batches differ")
    fields = {"date", "unique_security_count", "median_stock_fee_rate", "observation_status", "decision_usable_from"}
    if any(set(row) != fields for row in (*left, *right)):
        raise ValueError("fee projection comparison observation shape differs")
    left_by_day, right_by_day = ({row["date"]: row for row in rows} for rows in (left, right))
    differences = []
    changed_count, fee_changed_count, max_delta = 0, 0, 0.0
    for day in sorted(left_by_day.keys() | right_by_day.keys()):
        a, b = left_by_day.get(day, {}), right_by_day.get(day, {})
        changed = sorted(key for key in fields if a.get(key) != b.get(key))
        if not changed:
            continue
        changed_count += 1
        if "median_stock_fee_rate" in changed:
            fee_changed_count += 1
            if a and b:
                max_delta = max(max_delta, abs(a["median_stock_fee_rate"] - b["median_stock_fee_rate"]))
        if len(differences) < 20:
            differences.append({"date": day, "changed_fields": changed,
                                "left": {key: a.get(key) for key in changed},
                                "right": {key: b.get(key) for key in changed}})
    rule = SIGNAL_RULES[FEE]
    parameters = {"minimum_unique": rule["minimum_unique_security_count"],
                  "reference_observations": rule["reference_observations"],
                  "minimum_prior": rule["minimum_prior_observations"],
                  "upper_percentile": rule["upper_percentile"]}
    left_signals, right_signals = (_signal_dates(rows, **parameters) for rows in (left, right))
    changed_signals = sorted(left_signals ^ right_signals)
    return {
        "left_sha256": left_sha256, "right_sha256": right_sha256,
        "requested_start": left_manifest["requested_start"], "requested_end": left_manifest["requested_end"],
        "left_row_count": len(left), "right_row_count": len(right), "source_batch_count": len(sources),
        "source_provenance_equal": True, "content_identical": left_sha256 == right_sha256,
        "differing_row_count": changed_count, "fee_differing_row_count": fee_changed_count,
        "max_absolute_fee_delta": max_delta, "differences": differences,
        "differences_truncated": changed_count > len(differences),
        "fee_threshold_rule": {"engine_id": FEE, **parameters},
        "fee_threshold_changed_count": len(changed_signals),
        "fee_threshold_changes": [{"date": day, "left": day in left_signals, "right": day in right_signals}
                                  for day in changed_signals[:20]],
        "fee_threshold_changes_truncated": len(changed_signals) > 20,
        "full_entry_signal_compared": False,
        "signal_comparison_scope": "frozen_fee_threshold_before_regime_and_execution_gates",
        "read_only": True, "account_queries": False, "order_effect": "none", "paper_effect": "none",
        "live_effect": "none", "qualification_eligible": False,
    }, [*left_evidence, *right_evidence]
