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


def load(root: Path, *, cutoff: date, required_date: date, history_start: date):
    """Read the frozen history, excluding facts unavailable at the signal cutoff."""
    if not history_start <= required_date <= cutoff:
        raise ValueError("fee projection date bounds are invalid")
    index = json.loads((root / "latest-index.json").read_text(encoding="utf-8"))
    if index.get("source") != "finmind" or index.get("dataset") != DATASET or index.get("product") != PRODUCT:
        raise ValueError("fee projection index identity differs")
    candidates = []
    for snapshot in index.get("snapshots", []):
        start, end = date.fromisoformat(snapshot["requested_start"]), date.fromisoformat(snapshot["requested_end"])
        if start <= history_start <= required_date <= end <= cutoff:
            candidates.append((end, snapshot))
    if not candidates:
        raise ValueError("fee projection does not cover the completed signal date")
    selected = max(enumerate(candidates), key=lambda item: (item[1][0], item[0]))[1][1]

    def read_artifact(reference, digest, suffix):
        name = PurePosixPath(str(reference).replace("\\", "/")).name
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{4}-[0-9]{2}-[0-9]{2}\.[a-f0-9]{32}\."+suffix, name):
            raise ValueError("fee projection artifact name is invalid")
        path = root / name
        if path.is_symlink() or path.resolve().parent != root.resolve():
            raise ValueError("fee projection artifact leaves its frozen root")
        raw = path.read_bytes()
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
    if dates != sorted(set(dates)) or required_date not in dates:
        raise ValueError("fee projection signal date is unavailable or duplicated")
    rows = [row for row in rows if history_start <= date.fromisoformat(row["date"]) <= required_date]
    return rows, [{
        "type": "securities_lending_fee_projection", "path": str(manifest_path),
        "sha256": selected["manifest_sha256"], "data_path": str(data_path),
        "data_sha256": selected["data_sha256"],
    }]
