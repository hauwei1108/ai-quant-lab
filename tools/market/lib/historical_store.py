"""Local research-only historical market store.

The public Market and Backtest CLIs own the safety contract.  This module keeps
DuckDB schema and SQL private so callers only deal with immutable batches and
bounded row reads.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

try:
    import duckdb
except ImportError:  # pragma: no cover - exercised through the public CLI guard
    duckdb = None


SCHEMA_VERSION = "1"
STORE_FILE_NAME = "research-history.duckdb"


class HistoricalStoreError(Exception):
    """A fail-closed local historical-store contract violation."""


@dataclass(frozen=True)
class StoredBatch:
    batch_id: str
    record_count: int
    inserted_record_count: int
    requested_start: str
    requested_end: str
    data_start: str | None
    data_end: str | None
    data_sha256: str
    database_path: Path


def canonical_rows(rows: list[dict[str, Any]]) -> bytes:
    ordered = sorted(
        rows,
        key=lambda row: (
            str(row.get("date", "")),
            str(row.get("contract_date", "")),
            float(row.get("strike_price", 0.0)),
            str(row.get("call_put", "")),
            str(row.get("option_id", "")),
            str(row.get("trading_session", "")),
        ),
    )
    lines = [
        json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        for row in ordered
    ]
    return (("\n".join(lines) + "\n") if lines else "").encode("utf-8")


def database_path(data_root: Path) -> Path:
    return data_root / STORE_FILE_NAME


def _require_duckdb() -> Any:
    if duckdb is None:
        raise HistoricalStoreError(
            "DuckDB is unavailable; install tools/research-requirements.txt"
        )
    return duckdb


class HistoricalStore:
    """Own one local DuckDB file for research history."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def _connect(self, *, read_only: bool = False) -> Any:
        driver = _require_duckdb()
        if read_only and not self.path.is_file():
            raise HistoricalStoreError("historical store is unavailable")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = driver.connect(str(self.path), read_only=read_only)
        if not read_only:
            self._initialize(connection)
        return connection

    @staticmethod
    def _initialize(connection: Any) -> None:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS historical_store_metadata (
                singleton BOOLEAN PRIMARY KEY,
                schema_version VARCHAR NOT NULL,
                research_only BOOLEAN NOT NULL,
                qualification_eligible BOOLEAN NOT NULL
            )
            """
        )
        connection.execute(
            """
            INSERT INTO historical_store_metadata
            SELECT TRUE, ?, TRUE, FALSE
            WHERE NOT EXISTS (SELECT 1 FROM historical_store_metadata)
            """,
            [SCHEMA_VERSION],
        )
        metadata = connection.execute(
            """
            SELECT schema_version, research_only, qualification_eligible
            FROM historical_store_metadata WHERE singleton = TRUE
            """
        ).fetchone()
        if metadata != (SCHEMA_VERSION, True, False):
            raise HistoricalStoreError("historical store metadata is invalid")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS historical_batches (
                batch_id VARCHAR PRIMARY KEY,
                source VARCHAR NOT NULL,
                dataset VARCHAR NOT NULL,
                product VARCHAR NOT NULL,
                requested_start DATE NOT NULL,
                requested_end DATE NOT NULL,
                data_start DATE,
                data_end DATE,
                fetched_at VARCHAR NOT NULL,
                record_count BIGINT NOT NULL,
                data_sha256 VARCHAR NOT NULL,
                safety_contract_json VARCHAR NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS option_daily_observations (
                dataset VARCHAR NOT NULL,
                product VARCHAR NOT NULL,
                observation_date DATE NOT NULL,
                option_id VARCHAR NOT NULL,
                contract_date VARCHAR NOT NULL,
                strike_price DOUBLE NOT NULL,
                call_put VARCHAR NOT NULL,
                trading_session VARCHAR NOT NULL,
                row_json VARCHAR NOT NULL,
                PRIMARY KEY (
                    dataset, product, observation_date, option_id,
                    contract_date, strike_price, call_put, trading_session
                )
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS option_daily_batch_membership (
                batch_id VARCHAR NOT NULL,
                dataset VARCHAR NOT NULL,
                product VARCHAR NOT NULL,
                observation_date DATE NOT NULL,
                option_id VARCHAR NOT NULL,
                contract_date VARCHAR NOT NULL,
                strike_price DOUBLE NOT NULL,
                call_put VARCHAR NOT NULL,
                trading_session VARCHAR NOT NULL,
                PRIMARY KEY (
                    batch_id, dataset, product, observation_date, option_id,
                    contract_date, strike_price, call_put, trading_session
                )
            )
            """
        )

    def ingest_option_daily(
        self,
        *,
        batch_id: str,
        source: str,
        dataset: str,
        product: str,
        requested_start: date,
        requested_end: date,
        fetched_at: str,
        rows: list[dict[str, Any]],
        safety_contract: dict[str, Any],
    ) -> StoredBatch:
        raw = canonical_rows(rows)
        digest = hashlib.sha256(raw).hexdigest()
        dates = sorted({str(row["date"]) for row in rows})
        data_start = dates[0] if dates else None
        data_end = dates[-1] if dates else None
        connection = self._connect()
        inserted = 0
        temporary_path: Path | None = None
        try:
            connection.execute("BEGIN TRANSACTION")
            if connection.execute(
                "SELECT 1 FROM historical_batches WHERE batch_id = ?", [batch_id]
            ).fetchone():
                raise HistoricalStoreError("historical batch identity already exists")
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                suffix=".jsonl",
                prefix=f".{batch_id}.",
                dir=self.path.parent,
                delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)
                for row in rows:
                    row_json = json.dumps(
                        row, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                    )
                    temporary.write(
                        json.dumps(
                            {
                                "dataset": dataset,
                                "product": product,
                                "observation_date": str(row["date"]),
                                "option_id": str(row["option_id"]),
                                "contract_date": str(row["contract_date"]),
                                "strike_price": float(row["strike_price"]),
                                "call_put": str(row["call_put"]),
                                "trading_session": str(row["trading_session"]),
                                "row_json": row_json,
                            },
                            ensure_ascii=False,
                            separators=(",", ":"),
                        )
                        + "\n"
                    )
            connection.execute(
                """
                CREATE TEMP TABLE incoming_option_daily AS
                SELECT
                    CAST(dataset AS VARCHAR) AS dataset,
                    CAST(product AS VARCHAR) AS product,
                    CAST(observation_date AS DATE) AS observation_date,
                    CAST(option_id AS VARCHAR) AS option_id,
                    CAST(contract_date AS VARCHAR) AS contract_date,
                    CAST(strike_price AS DOUBLE) AS strike_price,
                    CAST(call_put AS VARCHAR) AS call_put,
                    CAST(trading_session AS VARCHAR) AS trading_session,
                    CAST(row_json AS VARCHAR) AS row_json
                FROM read_json_auto(?)
                """,
                [str(temporary_path)],
            )
            duplicate = connection.execute(
                """
                SELECT 1 FROM incoming_option_daily
                GROUP BY dataset, product, observation_date, option_id,
                         contract_date, strike_price, call_put, trading_session
                HAVING COUNT(*) > 1 LIMIT 1
                """
            ).fetchone()
            if duplicate is not None:
                raise HistoricalStoreError("a batch contains duplicate observations")
            conflict = connection.execute(
                """
                SELECT 1
                FROM incoming_option_daily AS incoming
                JOIN option_daily_observations AS existing USING (
                    dataset, product, observation_date, option_id,
                    contract_date, strike_price, call_put, trading_session
                )
                WHERE incoming.row_json <> existing.row_json
                LIMIT 1
                """
            ).fetchone()
            if conflict is not None:
                raise HistoricalStoreError("an existing observation has different values")
            existing_before = int(connection.execute(
                """
                SELECT COUNT(*)
                FROM option_daily_observations AS existing
                JOIN incoming_option_daily AS incoming USING (
                    dataset, product, observation_date, option_id,
                    contract_date, strike_price, call_put, trading_session
                )
                """
            ).fetchone()[0])
            inserted = len(rows) - existing_before
            connection.execute(
                """
                INSERT INTO option_daily_observations
                SELECT incoming.*
                FROM incoming_option_daily AS incoming
                LEFT JOIN option_daily_observations AS existing USING (
                    dataset, product, observation_date, option_id,
                    contract_date, strike_price, call_put, trading_session
                )
                WHERE existing.dataset IS NULL
                """
            )
            connection.execute(
                """
                INSERT INTO option_daily_batch_membership
                SELECT ?, dataset, product, observation_date, option_id,
                       contract_date, strike_price, call_put, trading_session
                FROM incoming_option_daily
                """,
                [batch_id],
            )
            connection.execute(
                """
                INSERT INTO historical_batches
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    batch_id,
                    source,
                    dataset,
                    product,
                    requested_start.isoformat(),
                    requested_end.isoformat(),
                    data_start,
                    data_end,
                    fetched_at,
                    len(rows),
                    digest,
                    json.dumps(
                        safety_contract,
                        ensure_ascii=False,
                        sort_keys=True,
                        separators=(",", ":"),
                    ),
                ],
            )
            connection.execute("COMMIT")
        except Exception:
            connection.execute("ROLLBACK")
            raise
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
            connection.close()
        return StoredBatch(
            batch_id=batch_id,
            record_count=len(rows),
            inserted_record_count=inserted,
            requested_start=requested_start.isoformat(),
            requested_end=requested_end.isoformat(),
            data_start=data_start,
            data_end=data_end,
            data_sha256=digest,
            database_path=self.path,
        )

    def option_daily_status(self, *, dataset: str, product: str) -> dict[str, Any]:
        connection = self._connect(read_only=True)
        try:
            batch = connection.execute(
                """
                SELECT COUNT(*), MIN(requested_start), MAX(requested_end),
                       MIN(data_start), MAX(data_end), MIN(source)
                FROM historical_batches
                WHERE dataset = ? AND product = ?
                """,
                [dataset, product],
            ).fetchone()
            observations = connection.execute(
                """
                SELECT COUNT(*), MIN(observation_date), MAX(observation_date)
                FROM option_daily_observations
                WHERE dataset = ? AND product = ?
                """,
                [dataset, product],
            ).fetchone()
        finally:
            connection.close()
        if batch is None or int(batch[0]) == 0 or observations is None or int(observations[0]) == 0:
            raise HistoricalStoreError("historical dataset is unavailable")
        return {
            "batch_count": int(batch[0]),
            "record_count": int(observations[0]),
            "data_start": observations[1].isoformat(),
            "data_end": observations[2].isoformat(),
            "sources": [str(batch[5])],
        }

    def load_option_daily(
        self,
        *,
        dataset: str,
        product: str,
        start: date,
        end: date,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Read only batches fully known by ``end`` and covering the range."""

        connection = self._connect(read_only=True)
        try:
            raw_batches = connection.execute(
                """
                SELECT batch_id, source, requested_start, requested_end,
                       record_count, data_sha256, safety_contract_json
                FROM historical_batches
                WHERE dataset = ? AND product = ? AND requested_end <= ?
                ORDER BY requested_start, requested_end, batch_id
                """,
                [dataset, product, end.isoformat()],
            ).fetchall()
            available = [
                row
                for row in raw_batches
                if row[2] <= row[3] and row[3] >= start
            ]
            selected_batches: list[Any] = []
            cursor = start
            while cursor <= end:
                candidates = [row for row in available if row[2] <= cursor <= row[3]]
                if not candidates:
                    raise HistoricalStoreError(
                        "bounded historical batches do not cover the research window"
                    )
                chosen = max(candidates, key=lambda row: (row[3], row[2], row[0]))
                selected_batches.append(chosen)
                cursor = chosen[3] + timedelta(days=1)

            selected: dict[tuple[str, str, float, str], dict[str, Any]] = {}
            evidence: list[dict[str, Any]] = []
            for batch in selected_batches:
                batch_id, source, requested_start, requested_end, count, digest, contract_raw = batch
                try:
                    contract = json.loads(contract_raw)
                except json.JSONDecodeError as exc:
                    raise HistoricalStoreError("historical batch contract is invalid") from exc
                if (
                    source != "finmind"
                    or contract.get("provider_product") != "TXO"
                    or contract.get("sessions") != ["position"]
                    or contract.get("immutable") is not True
                    or contract.get("read_only") is not True
                    or contract.get("qualification_eligible") is not False
                    or contract.get("account_queries") is not False
                    or contract.get("order_effect") != "none"
                    or contract.get("paper_effect") != "none"
                    or contract.get("live_effect") != "none"
                ):
                    raise HistoricalStoreError("historical batch safety contract is invalid")
                batch_rows = connection.execute(
                    """
                    SELECT observations.row_json
                    FROM option_daily_batch_membership AS membership
                    JOIN option_daily_observations AS observations USING (
                        dataset, product, observation_date, option_id,
                        contract_date, strike_price, call_put, trading_session
                    )
                    WHERE membership.batch_id = ?
                    ORDER BY observation_date, contract_date, strike_price, call_put,
                             option_id, trading_session
                    """,
                    [batch_id],
                ).fetchall()
                decoded = [json.loads(row[0]) for row in batch_rows]
                if len(decoded) != int(count):
                    raise HistoricalStoreError(f"historical batch row count is invalid: {batch_id}")
                if hashlib.sha256(canonical_rows(decoded)).hexdigest() != digest:
                    raise HistoricalStoreError(f"historical batch hash check failed: {batch_id}")
                for row in decoded:
                    row_day = date.fromisoformat(str(row["date"]))
                    if not start <= row_day <= end:
                        continue
                    key = (
                        row_day.isoformat(),
                        str(row["contract_date"]),
                        float(row["strike_price"]),
                        str(row["call_put"]),
                    )
                    existing = selected.get(key)
                    if existing is not None and existing != row:
                        raise HistoricalStoreError(
                            "bounded historical observations conflict"
                        )
                    selected[key] = row
                evidence.append(
                    {
                        "type": "txo_option_daily_market_database_batch",
                        "path": str(self.path),
                        "batch_id": batch_id,
                        "requested_start": requested_start.isoformat(),
                        "requested_end": requested_end.isoformat(),
                        "sha256": digest,
                        "bounded_research_snapshot": True,
                        "qualification_eligible": False,
                    }
                )
        finally:
            connection.close()
        if not selected:
            raise HistoricalStoreError("historical dataset has no requested observations")
        return [selected[key] for key in sorted(selected)], evidence
