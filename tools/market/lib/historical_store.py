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


def canonical_margin_rows(rows: list[dict[str, Any]]) -> bytes:
    ordered = sorted(
        rows,
        key=lambda row: (str(row.get("date", "")), str(row.get("stock_id", ""))),
    )
    lines = [
        json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        for row in ordered
    ]
    return (("\n".join(lines) + "\n") if lines else "").encode("utf-8")


def canonical_securities_lending_rows(rows: list[dict[str, Any]]) -> bytes:
    ordered = sorted(
        rows,
        key=lambda row: (
            str(row.get("date", "")),
            str(row.get("stock_id", "")),
            str(row.get("transaction_type", "")),
            float(row.get("fee_rate", 0.0)),
            int(row.get("volume", 0)),
            str(row.get("original_return_date", "")),
            int(row.get("original_lending_period", 0)),
            float(row.get("close", 0.0)),
        ),
    )
    lines = [
        json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        for row in ordered
    ]
    return (("\n".join(lines) + "\n") if lines else "").encode("utf-8")


def canonical_dealer_volume_rows(rows: list[dict[str, Any]]) -> bytes:
    ordered = sorted(
        rows,
        key=lambda row: (
            str(row.get("date", "")), str(row.get("instrument_id", "")),
            bool(row.get("is_after_hour")), str(row.get("dealer_code", "")),
        ),
    )
    lines = [json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")) for row in ordered]
    return (("\n".join(lines) + "\n") if lines else "").encode("utf-8")


def canonical_tick_time_burst_rows(rows: list[dict[str, Any]]) -> bytes:
    ordered = sorted(rows, key=lambda row: (str(row.get("date", "")), str(row.get("contract_date", ""))))
    return ("\n".join(json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")) for row in ordered) + "\n").encode("utf-8") if ordered else b""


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
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS margin_maintenance_observations (
                dataset VARCHAR NOT NULL,
                product VARCHAR NOT NULL,
                observation_date DATE NOT NULL,
                stock_id VARCHAR NOT NULL,
                margin_maintenance DOUBLE NOT NULL,
                row_json VARCHAR NOT NULL,
                PRIMARY KEY (dataset, product, observation_date, stock_id)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS margin_maintenance_batch_membership (
                batch_id VARCHAR NOT NULL,
                dataset VARCHAR NOT NULL,
                product VARCHAR NOT NULL,
                observation_date DATE NOT NULL,
                stock_id VARCHAR NOT NULL,
                PRIMARY KEY (batch_id, dataset, product, observation_date, stock_id)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS securities_lending_observations (
                dataset VARCHAR NOT NULL,
                product VARCHAR NOT NULL,
                observation_date DATE NOT NULL,
                row_sha256 VARCHAR NOT NULL,
                occurrence_index INTEGER NOT NULL,
                stock_id VARCHAR NOT NULL,
                volume BIGINT NOT NULL,
                fee_rate DOUBLE NOT NULL,
                row_json VARCHAR NOT NULL,
                PRIMARY KEY (
                    dataset, product, observation_date, row_sha256, occurrence_index
                )
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS securities_lending_batch_membership (
                batch_id VARCHAR NOT NULL,
                dataset VARCHAR NOT NULL,
                product VARCHAR NOT NULL,
                observation_date DATE NOT NULL,
                row_sha256 VARCHAR NOT NULL,
                occurrence_index INTEGER NOT NULL,
                PRIMARY KEY (
                    batch_id, dataset, product, observation_date,
                    row_sha256, occurrence_index
                )
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS dealer_volume_observations (
                dataset VARCHAR NOT NULL, product VARCHAR NOT NULL,
                observation_date DATE NOT NULL, instrument_id VARCHAR NOT NULL,
                dealer_code VARCHAR NOT NULL, is_after_hour BOOLEAN NOT NULL,
                volume BIGINT NOT NULL, row_json VARCHAR NOT NULL,
                PRIMARY KEY (dataset, product, observation_date, instrument_id, dealer_code, is_after_hour)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS dealer_volume_batch_membership (
                batch_id VARCHAR NOT NULL, dataset VARCHAR NOT NULL, product VARCHAR NOT NULL,
                observation_date DATE NOT NULL, instrument_id VARCHAR NOT NULL,
                dealer_code VARCHAR NOT NULL, is_after_hour BOOLEAN NOT NULL,
                PRIMARY KEY (batch_id, dataset, product, observation_date, instrument_id, dealer_code, is_after_hour)
            )
            """
        )
        connection.execute("""
            CREATE TABLE IF NOT EXISTS tick_time_burst_observations (
                dataset VARCHAR NOT NULL, product VARCHAR NOT NULL, observation_date DATE NOT NULL,
                contract_date VARCHAR NOT NULL, row_json VARCHAR NOT NULL,
                PRIMARY KEY (dataset, product, observation_date, contract_date)
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS tick_time_burst_batch_membership (
                batch_id VARCHAR NOT NULL, dataset VARCHAR NOT NULL, product VARCHAR NOT NULL,
                observation_date DATE NOT NULL, contract_date VARCHAR NOT NULL,
                PRIMARY KEY (batch_id, dataset, product, observation_date, contract_date)
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS loan_collateral_daily_summaries (
                dataset VARCHAR NOT NULL, product VARCHAR NOT NULL, observation_date DATE NOT NULL,
                row_json VARCHAR NOT NULL, PRIMARY KEY (dataset, product, observation_date)
            )
        """)

    def ingest_loan_collateral_summaries(self, *, batch_id: str, source: str, dataset: str, product: str, requested_start: date, requested_end: date, fetched_at: str, rows: list[dict[str, Any]], safety_contract: dict[str, Any]) -> StoredBatch:
        ordered=sorted(rows,key=lambda row:str(row["date"])); raw=("\n".join(json.dumps(row,ensure_ascii=False,sort_keys=True,separators=(",",":")) for row in ordered)+"\n").encode("utf-8") if ordered else b""; digest=hashlib.sha256(raw).hexdigest(); connection=self._connect(); inserted=0
        try:
            connection.execute("BEGIN TRANSACTION")
            if connection.execute("SELECT 1 FROM historical_batches WHERE batch_id=?",[batch_id]).fetchone(): raise HistoricalStoreError("historical batch identity already exists")
            for row in ordered:
                value=json.dumps(row,ensure_ascii=False,sort_keys=True,separators=(",",":")); key=[dataset,product,str(row["date"])]
                existing=connection.execute("SELECT row_json FROM loan_collateral_daily_summaries WHERE dataset=? AND product=? AND observation_date=?",key).fetchone()
                if existing is not None and existing[0]!=value: raise HistoricalStoreError("an existing observation has different values")
                if existing is None: connection.execute("INSERT INTO loan_collateral_daily_summaries VALUES (?, ?, ?, ?)",[ *key,value]); inserted+=1
            dates=[str(row["date"]) for row in ordered]
            connection.execute("INSERT INTO historical_batches VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",[batch_id,source,dataset,product,requested_start.isoformat(),requested_end.isoformat(),dates[0] if dates else None,dates[-1] if dates else None,fetched_at,len(rows),digest,json.dumps(safety_contract,ensure_ascii=False,sort_keys=True,separators=(",",":"))]); connection.execute("COMMIT")
        except Exception: connection.execute("ROLLBACK"); raise
        finally: connection.close()
        return StoredBatch(batch_id,len(rows),inserted,requested_start.isoformat(),requested_end.isoformat(),dates[0] if dates else None,dates[-1] if dates else None,digest,self.path)

    def ingest_tick_time_burst(self, *, batch_id: str, source: str, dataset: str, product: str,
                               requested_start: date, requested_end: date, fetched_at: str,
                               rows: list[dict[str, Any]], safety_contract: dict[str, Any]) -> StoredBatch:
        raw = canonical_tick_time_burst_rows(rows); digest = hashlib.sha256(raw).hexdigest()
        dates = sorted({str(row["date"]) for row in rows}); connection = self._connect(); inserted = 0
        try:
            connection.execute("BEGIN TRANSACTION")
            if connection.execute("SELECT 1 FROM historical_batches WHERE batch_id=?", [batch_id]).fetchone(): raise HistoricalStoreError("historical batch identity already exists")
            for row in rows:
                row_json = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                key = [dataset, product, str(row["date"]), str(row["contract_date"])]
                existing = connection.execute("SELECT row_json FROM tick_time_burst_observations WHERE dataset=? AND product=? AND observation_date=? AND contract_date=?", key).fetchone()
                if existing is not None and existing[0] != row_json: raise HistoricalStoreError("an existing observation has different values")
                if existing is None:
                    connection.execute("INSERT INTO tick_time_burst_observations VALUES (?, ?, ?, ?, ?)", [*key, row_json]); inserted += 1
                connection.execute("INSERT INTO tick_time_burst_batch_membership VALUES (?, ?, ?, ?, ?)", [batch_id, *key])
            connection.execute("INSERT INTO historical_batches VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [batch_id, source, dataset, product, requested_start.isoformat(), requested_end.isoformat(), dates[0] if dates else None, dates[-1] if dates else None, fetched_at, len(rows), digest, json.dumps(safety_contract, ensure_ascii=False, sort_keys=True, separators=(",", ":"))])
            connection.execute("COMMIT")
        except Exception:
            connection.execute("ROLLBACK"); raise
        finally: connection.close()
        return StoredBatch(batch_id, len(rows), inserted, requested_start.isoformat(), requested_end.isoformat(), dates[0] if dates else None, dates[-1] if dates else None, digest, self.path)

    def ingest_dealer_volume(self, *, batch_id: str, source: str, dataset: str, product: str,
                             requested_start: date, requested_end: date, fetched_at: str,
                             rows: list[dict[str, Any]], safety_contract: dict[str, Any]) -> StoredBatch:
        raw = canonical_dealer_volume_rows(rows)
        digest = hashlib.sha256(raw).hexdigest()
        dates = sorted({str(row["date"]) for row in rows})
        connection = self._connect()
        temporary_path: Path | None = None
        inserted = 0
        try:
            connection.execute("BEGIN TRANSACTION")
            if connection.execute("SELECT 1 FROM historical_batches WHERE batch_id = ?", [batch_id]).fetchone():
                raise HistoricalStoreError("historical batch identity already exists")
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".jsonl", prefix=f".{batch_id}.", dir=self.path.parent, delete=False) as temporary:
                temporary_path = Path(temporary.name)
                for row in rows:
                    row_json = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                    temporary.write(json.dumps({
                        "dataset": dataset, "product": product, "observation_date": str(row["date"]),
                        "instrument_id": str(row["instrument_id"]), "dealer_code": str(row["dealer_code"]),
                        "is_after_hour": bool(row["is_after_hour"]), "volume": int(row["volume"]),
                        "row_json": row_json,
                    }, ensure_ascii=False, separators=(",", ":")) + "\n")
            connection.execute("""
                CREATE TEMP TABLE incoming_dealer_volume AS SELECT
                    CAST(dataset AS VARCHAR) dataset, CAST(product AS VARCHAR) product,
                    CAST(observation_date AS DATE) observation_date, CAST(instrument_id AS VARCHAR) instrument_id,
                    CAST(dealer_code AS VARCHAR) dealer_code, CAST(is_after_hour AS BOOLEAN) is_after_hour,
                    CAST(volume AS BIGINT) volume, CAST(row_json AS VARCHAR) row_json
                FROM read_json_auto(?)
            """, [str(temporary_path)])
            duplicate = connection.execute("""
                SELECT 1 FROM incoming_dealer_volume
                GROUP BY dataset, product, observation_date, instrument_id, dealer_code, is_after_hour
                HAVING COUNT(*) > 1 LIMIT 1
            """).fetchone()
            if duplicate is not None:
                raise HistoricalStoreError("a batch contains duplicate observations")
            conflict = connection.execute("""
                SELECT 1 FROM incoming_dealer_volume incoming JOIN dealer_volume_observations existing USING
                (dataset, product, observation_date, instrument_id, dealer_code, is_after_hour)
                WHERE incoming.row_json <> existing.row_json LIMIT 1
            """).fetchone()
            if conflict is not None:
                raise HistoricalStoreError("an existing observation has different values")
            existing_before = int(connection.execute("""
                SELECT COUNT(*) FROM dealer_volume_observations existing JOIN incoming_dealer_volume incoming USING
                (dataset, product, observation_date, instrument_id, dealer_code, is_after_hour)
            """).fetchone()[0])
            inserted = len(rows) - existing_before
            connection.execute("""
                INSERT INTO dealer_volume_observations SELECT incoming.* FROM incoming_dealer_volume incoming
                LEFT JOIN dealer_volume_observations existing USING
                (dataset, product, observation_date, instrument_id, dealer_code, is_after_hour)
                WHERE existing.dataset IS NULL
            """)
            connection.execute("""
                INSERT INTO dealer_volume_batch_membership SELECT ?, dataset, product, observation_date, instrument_id, dealer_code, is_after_hour
                FROM incoming_dealer_volume
            """, [batch_id])
            connection.execute("INSERT INTO historical_batches VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [
                batch_id, source, dataset, product, requested_start.isoformat(), requested_end.isoformat(),
                dates[0] if dates else None, dates[-1] if dates else None, fetched_at, len(rows), digest,
                json.dumps(safety_contract, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
            ])
            connection.execute("COMMIT")
        except Exception:
            connection.execute("ROLLBACK")
            raise
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
            connection.close()
        return StoredBatch(batch_id, len(rows), inserted, requested_start.isoformat(), requested_end.isoformat(),
                           dates[0] if dates else None, dates[-1] if dates else None, digest, self.path)

    def ingest_securities_lending(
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
        raw = canonical_securities_lending_rows(rows)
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
            occurrence_counts: dict[tuple[str, str], int] = {}
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                suffix=".jsonl",
                prefix=f".{batch_id}.",
                dir=self.path.parent,
                delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)
                for row in sorted(
                    rows,
                    key=lambda item: (
                        str(item["date"]),
                        str(item["stock_id"]),
                        str(item["transaction_type"]),
                        float(item["fee_rate"]),
                        int(item["volume"]),
                        str(item["original_return_date"]),
                        int(item["original_lending_period"]),
                        float(item["close"]),
                    ),
                ):
                    row_json = json.dumps(
                        row, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                    )
                    row_hash = hashlib.sha256(row_json.encode("utf-8")).hexdigest()
                    occurrence_key = (str(row["date"]), row_hash)
                    occurrence_index = occurrence_counts.get(occurrence_key, 0)
                    occurrence_counts[occurrence_key] = occurrence_index + 1
                    temporary.write(
                        json.dumps(
                            {
                                "dataset": dataset,
                                "product": product,
                                "observation_date": str(row["date"]),
                                "row_sha256": row_hash,
                                "occurrence_index": occurrence_index,
                                "stock_id": str(row["stock_id"]),
                                "volume": int(row["volume"]),
                                "fee_rate": float(row["fee_rate"]),
                                "row_json": row_json,
                            },
                            ensure_ascii=False,
                            separators=(",", ":"),
                        )
                        + "\n"
                    )
            if rows:
                connection.execute(
                    """
                    CREATE TEMP TABLE incoming_securities_lending AS
                    SELECT
                        CAST(dataset AS VARCHAR) AS dataset,
                        CAST(product AS VARCHAR) AS product,
                        CAST(observation_date AS DATE) AS observation_date,
                        CAST(row_sha256 AS VARCHAR) AS row_sha256,
                        CAST(occurrence_index AS INTEGER) AS occurrence_index,
                        CAST(stock_id AS VARCHAR) AS stock_id,
                        CAST(volume AS BIGINT) AS volume,
                        CAST(fee_rate AS DOUBLE) AS fee_rate,
                        CAST(row_json AS VARCHAR) AS row_json
                    FROM read_json_auto(?)
                    """,
                    [str(temporary_path)],
                )
            else:
                # A verified non-trading interval still closes calendar coverage.
                connection.execute(
                    "CREATE TEMP TABLE incoming_securities_lending AS "
                    "SELECT * FROM securities_lending_observations WHERE FALSE"
                )
            overlap_dates = connection.execute(
                """
                SELECT DISTINCT incoming.observation_date
                FROM incoming_securities_lending AS incoming
                JOIN securities_lending_observations AS existing USING (
                    dataset, product, observation_date
                )
                ORDER BY incoming.observation_date
                """
            ).fetchall()
            for (overlap_date,) in overlap_dates:
                incoming_json = [
                    row[0]
                    for row in connection.execute(
                        """
                        SELECT row_json FROM incoming_securities_lending
                        WHERE observation_date = ? ORDER BY row_json, occurrence_index
                        """,
                        [overlap_date],
                    ).fetchall()
                ]
                existing_json = [
                    row[0]
                    for row in connection.execute(
                        """
                        SELECT row_json FROM securities_lending_observations
                        WHERE dataset = ? AND product = ? AND observation_date = ?
                        ORDER BY row_json, occurrence_index
                        """,
                        [dataset, product, overlap_date],
                    ).fetchall()
                ]
                if incoming_json != existing_json:
                    raise HistoricalStoreError("an existing observation date has different values")
            existing_before = int(
                connection.execute(
                    """
                    SELECT COUNT(*)
                    FROM securities_lending_observations AS existing
                    JOIN incoming_securities_lending AS incoming USING (
                        dataset, product, observation_date, row_sha256, occurrence_index
                    )
                    """
                ).fetchone()[0]
            )
            inserted = len(rows) - existing_before
            connection.execute(
                """
                INSERT INTO securities_lending_observations
                SELECT incoming.*
                FROM incoming_securities_lending AS incoming
                LEFT JOIN securities_lending_observations AS existing USING (
                    dataset, product, observation_date, row_sha256, occurrence_index
                )
                WHERE existing.dataset IS NULL
                """
            )
            connection.execute(
                """
                INSERT INTO securities_lending_batch_membership
                SELECT ?, dataset, product, observation_date, row_sha256, occurrence_index
                FROM incoming_securities_lending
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
                    json.dumps(safety_contract, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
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

    def ingest_margin_maintenance(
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
        raw = canonical_margin_rows(rows)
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
                                "stock_id": str(row["stock_id"]),
                                "margin_maintenance": float(row["margin_maintenance"]),
                                "row_json": row_json,
                            },
                            ensure_ascii=False,
                            separators=(",", ":"),
                        )
                        + "\n"
                    )
            connection.execute(
                """
                CREATE TEMP TABLE incoming_margin_maintenance AS
                SELECT
                    CAST(dataset AS VARCHAR) AS dataset,
                    CAST(product AS VARCHAR) AS product,
                    CAST(observation_date AS DATE) AS observation_date,
                    CAST(stock_id AS VARCHAR) AS stock_id,
                    CAST(margin_maintenance AS DOUBLE) AS margin_maintenance,
                    CAST(row_json AS VARCHAR) AS row_json
                FROM read_json_auto(?)
                """,
                [str(temporary_path)],
            )
            duplicate = connection.execute(
                """
                SELECT 1 FROM incoming_margin_maintenance
                GROUP BY dataset, product, observation_date, stock_id
                HAVING COUNT(*) > 1 LIMIT 1
                """
            ).fetchone()
            if duplicate is not None:
                raise HistoricalStoreError("a batch contains duplicate observations")
            conflict = connection.execute(
                """
                SELECT 1
                FROM incoming_margin_maintenance AS incoming
                JOIN margin_maintenance_observations AS existing USING (
                    dataset, product, observation_date, stock_id
                )
                WHERE incoming.row_json <> existing.row_json
                LIMIT 1
                """
            ).fetchone()
            if conflict is not None:
                raise HistoricalStoreError("an existing observation has different values")
            existing_before = int(
                connection.execute(
                    """
                    SELECT COUNT(*)
                    FROM margin_maintenance_observations AS existing
                    JOIN incoming_margin_maintenance AS incoming USING (
                        dataset, product, observation_date, stock_id
                    )
                    """
                ).fetchone()[0]
            )
            inserted = len(rows) - existing_before
            connection.execute(
                """
                INSERT INTO margin_maintenance_observations
                SELECT incoming.*
                FROM incoming_margin_maintenance AS incoming
                LEFT JOIN margin_maintenance_observations AS existing USING (
                    dataset, product, observation_date, stock_id
                )
                WHERE existing.dataset IS NULL
                """
            )
            connection.execute(
                """
                INSERT INTO margin_maintenance_batch_membership
                SELECT ?, dataset, product, observation_date, stock_id
                FROM incoming_margin_maintenance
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

    def margin_maintenance_status(self, *, dataset: str, product: str) -> dict[str, Any]:
        connection = self._connect(read_only=True)
        try:
            batch = connection.execute(
                """
                SELECT COUNT(*), MIN(requested_start), MAX(requested_end), MIN(source)
                FROM historical_batches
                WHERE dataset = ? AND product = ?
                """,
                [dataset, product],
            ).fetchone()
            observations = connection.execute(
                """
                SELECT COUNT(*), COUNT(DISTINCT observation_date),
                       MIN(observation_date), MAX(observation_date)
                FROM margin_maintenance_observations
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
            "observation_date_count": int(observations[1]),
            "data_start": observations[2].isoformat(),
            "data_end": observations[3].isoformat(),
            "sources": [str(batch[3])],
        }

    def dealer_volume_status(self, *, dataset: str, product: str) -> dict[str, Any]:
        connection = self._connect(read_only=True)
        try:
            batch = connection.execute("SELECT COUNT(*), MIN(source) FROM historical_batches WHERE dataset = ? AND product = ?", [dataset, product]).fetchone()
            observations = connection.execute("""
                SELECT COUNT(*), COUNT(DISTINCT observation_date), MIN(observation_date), MAX(observation_date)
                FROM dealer_volume_observations WHERE dataset = ? AND product = ?
            """, [dataset, product]).fetchone()
        finally:
            connection.close()
        if batch is None or int(batch[0]) == 0 or observations is None or int(observations[0]) == 0:
            raise HistoricalStoreError("historical dataset is unavailable")
        return {"batch_count": int(batch[0]), "record_count": int(observations[0]),
                "observation_date_count": int(observations[1]), "data_start": observations[2].isoformat(),
                "data_end": observations[3].isoformat(), "sources": [str(batch[1])]}

    def load_tick_time_burst(self, *, start: date, end: date) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        connection = self._connect(read_only=True)
        try:
            rows = connection.execute("SELECT row_json FROM tick_time_burst_observations WHERE dataset='TaiwanFuturesTickTimeBurst' AND product='TX-TICK-TIME-BURST' AND observation_date BETWEEN ? AND ? ORDER BY observation_date", [start.isoformat(), end.isoformat()]).fetchall()
            batches = connection.execute("SELECT batch_id, data_sha256 FROM historical_batches WHERE dataset='TaiwanFuturesTickTimeBurst' AND product='TX-TICK-TIME-BURST' AND requested_end <= ? ORDER BY requested_start", [end.isoformat()]).fetchall()
        finally: connection.close()
        decoded=[json.loads(row[0]) for row in rows]
        if not decoded: raise HistoricalStoreError("historical dataset has no requested observations")
        return decoded, [{"type":"tick_time_burst_database_batch","path":str(self.path),"batch_id":str(batch_id),"sha256":str(digest),"bounded_research_snapshot":True,"qualification_eligible":False} for batch_id,digest in batches]

    @staticmethod
    def _validate_loan_collateral_contract(source: str, contract_raw: str) -> None:
        try:
            contract = json.loads(contract_raw)
        except json.JSONDecodeError as exc:
            raise HistoricalStoreError("historical batch contract is invalid") from exc
        expected_components = [
            "MarginCurrentDayBalance",
            "SecuritiesFirmLoanCurrentDayBalance",
            "UnrestrictedLoanCurrentDayBalance",
            "SecuritiesFinanceSecuredLoanCurrentDayBalance",
            "SettlementMarginCurrentDayBalance",
        ]
        if (
            source != "finmind"
            or contract.get("components") != expected_components
            or contract.get("universe") != "numeric_four_digit_common_stock"
            or contract.get("metric") != "daily_deleveraging_breadth"
            or contract.get("immutable") is not True
            or contract.get("read_only") is not True
            or contract.get("qualification_eligible") is not False
            or contract.get("account_queries") is not False
            or contract.get("order_effect") != "none"
            or contract.get("paper_effect") != "none"
            or contract.get("live_effect") != "none"
        ):
            raise HistoricalStoreError("loan-collateral batch safety contract is invalid")

    def load_loan_collateral_deleveraging_breadth(
        self,
        *,
        dataset: str,
        product: str,
        start: date,
        end: date,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Load and verify bounded daily loan-collateral breadth summaries."""

        connection = self._connect(read_only=True)
        try:
            batches = connection.execute(
                """
                SELECT batch_id, source, requested_start, requested_end,
                       data_start, data_end, record_count, data_sha256,
                       safety_contract_json
                FROM historical_batches
                WHERE dataset = ? AND product = ?
                  AND data_start <= ? AND data_end >= ?
                ORDER BY requested_start, requested_end, batch_id
                """,
                [dataset, product, end.isoformat(), start.isoformat()],
            ).fetchall()
            if not batches:
                raise HistoricalStoreError("historical dataset has no requested batches")
            evidence: list[dict[str, Any]] = []
            for batch in batches:
                (
                    batch_id,
                    source,
                    requested_start,
                    requested_end,
                    data_start,
                    data_end,
                    record_count,
                    digest,
                    contract_raw,
                ) = batch
                self._validate_loan_collateral_contract(str(source), str(contract_raw))
                raw_rows = connection.execute(
                    """
                    SELECT row_json
                    FROM loan_collateral_daily_summaries
                    WHERE dataset = ? AND product = ?
                      AND observation_date BETWEEN ? AND ?
                    ORDER BY observation_date
                    """,
                    [dataset, product, data_start.isoformat(), data_end.isoformat()],
                ).fetchall()
                if len(raw_rows) != int(record_count):
                    raise HistoricalStoreError("loan-collateral batch row count is invalid")
                actual_digest = hashlib.sha256(
                    ("\n".join(str(row[0]) for row in raw_rows) + "\n").encode("utf-8")
                ).hexdigest()
                if actual_digest != str(digest):
                    raise HistoricalStoreError("loan-collateral batch hash check failed")
                evidence.append(
                    {
                        "type": "loan_collateral_database_batch",
                        "path": str(self.path),
                        "batch_id": str(batch_id),
                        "requested_start": requested_start.isoformat(),
                        "requested_end": requested_end.isoformat(),
                        "sha256": str(digest),
                        "bounded_research_snapshot": True,
                        "qualification_eligible": False,
                    }
                )
            rows = connection.execute(
                """
                SELECT row_json
                FROM loan_collateral_daily_summaries
                WHERE dataset = ? AND product = ?
                  AND observation_date BETWEEN ? AND ?
                ORDER BY observation_date
                """,
                [dataset, product, start.isoformat(), end.isoformat()],
            ).fetchall()
        finally:
            connection.close()
        decoded = [json.loads(row[0]) for row in rows]
        if not decoded:
            raise HistoricalStoreError("historical dataset has no requested observations")
        return decoded, evidence

    @staticmethod
    def _validate_dealer_volume_contract(source: str, contract_raw: str) -> None:
        try:
            contract = json.loads(contract_raw)
        except json.JSONDecodeError as exc:
            raise HistoricalStoreError("historical batch contract is invalid") from exc
        if (source != "finmind" or contract.get("request_scope") != "paired_tx_txo_dealer_volume_range"
                or contract.get("signal_session") != "day_only" or contract.get("metric") != "dealer_volume_hhi"
                or contract.get("directional_information") != "none" or contract.get("decision_usable_from") != "next_trading_day_only"
                or contract.get("immutable") is not True or contract.get("read_only") is not True
                or contract.get("qualification_eligible") is not False or contract.get("account_queries") is not False
                or contract.get("order_effect") != "none" or contract.get("paper_effect") != "none" or contract.get("live_effect") != "none"):
            raise HistoricalStoreError("historical batch safety contract is invalid")

    def load_dealer_volume_concentration(self, *, dataset: str, product: str, start: date, end: date) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        connection = self._connect(read_only=True)
        try:
            batches = self._select_margin_batches(connection, dataset=dataset, product=product, start=start, end=end)
            batch_ids: list[str] = []
            evidence: list[dict[str, Any]] = []
            for batch_id, source, requested_start, requested_end, count, digest, contract_raw in batches:
                self._validate_dealer_volume_contract(source, contract_raw)
                raw_rows = connection.execute("""
                    SELECT observations.row_json FROM dealer_volume_batch_membership membership
                    JOIN dealer_volume_observations observations USING (dataset, product, observation_date, instrument_id, dealer_code, is_after_hour)
                    WHERE membership.batch_id = ?
                """, [batch_id]).fetchall()
                decoded = [json.loads(row[0]) for row in raw_rows]
                if len(decoded) != int(count) or hashlib.sha256(canonical_dealer_volume_rows(decoded)).hexdigest() != digest:
                    raise HistoricalStoreError(f"historical batch integrity invalid: {batch_id}")
                batch_ids.append(str(batch_id))
                evidence.append({"type": "dealer_volume_market_database_batch", "path": str(self.path), "batch_id": str(batch_id),
                                 "requested_start": requested_start.isoformat(), "requested_end": requested_end.isoformat(),
                                 "sha256": str(digest), "bounded_research_snapshot": True, "qualification_eligible": False})
            placeholders = ",".join("?" for _ in batch_ids)
            grouped = connection.execute(f"""
                WITH selected AS (
                    SELECT DISTINCT observations.observation_date, observations.instrument_id, observations.dealer_code, observations.volume
                    FROM dealer_volume_batch_membership membership JOIN dealer_volume_observations observations USING
                    (dataset, product, observation_date, instrument_id, dealer_code, is_after_hour)
                    WHERE membership.batch_id IN ({placeholders}) AND observations.observation_date BETWEEN ? AND ?
                    AND observations.is_after_hour = FALSE AND observations.volume > 0
                ), totals AS (
                    SELECT observation_date, instrument_id, SUM(volume) total_volume, COUNT(*) dealer_count
                    FROM selected GROUP BY observation_date, instrument_id
                ), hhi AS (
                    SELECT selected.observation_date, selected.instrument_id, totals.dealer_count,
                    SUM(POWER(selected.volume::DOUBLE / totals.total_volume, 2)) hhi
                    FROM selected JOIN totals USING (observation_date, instrument_id)
                    GROUP BY selected.observation_date, selected.instrument_id, totals.dealer_count
                )
                SELECT tx.observation_date, tx.dealer_count, tx.hhi, txo.dealer_count, txo.hhi
                FROM hhi tx JOIN hhi txo ON tx.observation_date = txo.observation_date
                WHERE tx.instrument_id = 'TX' AND txo.instrument_id = 'TXO'
                ORDER BY tx.observation_date
            """, [*batch_ids, start.isoformat(), end.isoformat()]).fetchall()
        finally:
            connection.close()
        rows = [{"date": day.isoformat(), "tx_positive_dealer_count": int(tx_count), "tx_hhi": float(tx_hhi),
                 "txo_positive_dealer_count": int(txo_count), "txo_hhi": float(txo_hhi),
                 "observation_status": "complete", "decision_usable_from": "next_trading_day_only"}
                for day, tx_count, tx_hhi, txo_count, txo_hhi in grouped]
        if not rows:
            raise HistoricalStoreError("historical dataset has no requested observations")
        return rows, evidence

    def securities_lending_status(self, *, dataset: str, product: str) -> dict[str, Any]:
        connection = self._connect(read_only=True)
        try:
            batch = connection.execute(
                """
                SELECT COUNT(*), MIN(requested_start), MAX(requested_end), MIN(source)
                FROM historical_batches WHERE dataset = ? AND product = ?
                """,
                [dataset, product],
            ).fetchone()
            observations = connection.execute(
                """
                SELECT COUNT(*), COUNT(DISTINCT observation_date),
                       MIN(observation_date), MAX(observation_date)
                FROM securities_lending_observations
                WHERE dataset = ? AND product = ?
                """,
                [dataset, product],
            ).fetchone()
            ranges = connection.execute(
                "SELECT requested_start, requested_end FROM historical_batches "
                "WHERE dataset = ? AND product = ? ORDER BY requested_start, requested_end",
                [dataset, product],
            ).fetchall()
        finally:
            connection.close()
        if batch is None or int(batch[0]) == 0 or observations is None or int(observations[0]) == 0:
            raise HistoricalStoreError("historical dataset is unavailable")
        continuous_end = ranges[0][1]
        for start, end in ranges[1:]:
            if start > continuous_end + timedelta(days=1):
                break
            continuous_end = max(continuous_end, end)
        return {
            "continuous_start": ranges[0][0].isoformat(),
            "continuous_end": continuous_end.isoformat(),
            "batch_count": int(batch[0]),
            "requested_start": batch[1].isoformat(),
            "requested_end": batch[2].isoformat(),
            "record_count": int(observations[0]),
            "observation_date_count": int(observations[1]),
            "data_start": observations[2].isoformat(),
            "data_end": observations[3].isoformat(),
            "sources": [str(batch[3])],
        }

    @staticmethod
    def _validate_securities_lending_contract(source: str, contract_raw: str) -> None:
        try:
            contract = json.loads(contract_raw)
        except json.JSONDecodeError as exc:
            raise HistoricalStoreError("historical batch contract is invalid") from exc
        if (
            source != "finmind"
            or contract.get("request_scope")
            != "trading_dates_all_securities_lending_transactions"
            or contract.get("stock_id_pattern") != "^[1-9][0-9]{3}$"
            or contract.get("per_stock_fee_aggregation") != "volume_weighted_mean"
            or contract.get("daily_market_fee_aggregation") != "cross_sectional_median"
            or contract.get("decision_usable_from") != "next_trading_day_only"
            or contract.get("immutable") is not True
            or contract.get("read_only") is not True
            or contract.get("qualification_eligible") is not False
            or contract.get("account_queries") is not False
            or contract.get("order_effect") != "none"
            or contract.get("paper_effect") != "none"
            or contract.get("live_effect") != "none"
        ):
            raise HistoricalStoreError("historical batch safety contract is invalid")

    @staticmethod
    def _select_securities_lending_batches(
        connection: Any,
        *,
        dataset: str,
        product: str,
        start: date,
        end: date,
    ) -> list[Any]:
        available = connection.execute(
            """
            SELECT batch_id, source, requested_start, requested_end,
                   record_count, data_sha256, safety_contract_json
            FROM historical_batches
            WHERE dataset = ? AND product = ? AND requested_end <= ?
            ORDER BY requested_start, requested_end, batch_id
            """,
            [dataset, product, end.isoformat()],
        ).fetchall()
        selected: list[Any] = []
        cursor = start
        while cursor <= end:
            candidates = [row for row in available if row[2] <= cursor <= row[3]]
            if not candidates:
                raise HistoricalStoreError("bounded historical batches do not cover the research window")
            chosen = max(candidates, key=lambda row: (row[3], row[2], row[0]))
            selected.append(chosen)
            cursor = chosen[3] + timedelta(days=1)
        return selected

    @staticmethod
    def _verify_securities_lending_batch(
        connection: Any,
        *,
        batch_id: str,
        expected_count: int,
        expected_digest: str,
    ) -> None:
        cursor = connection.execute(
            """
            SELECT observations.row_json
            FROM securities_lending_batch_membership AS membership
            JOIN securities_lending_observations AS observations USING (
                dataset, product, observation_date, row_sha256, occurrence_index
            )
            WHERE membership.batch_id = ?
            ORDER BY observations.observation_date,
                     observations.stock_id,
                     json_extract_string(observations.row_json, '$.transaction_type'),
                     CAST(json_extract_string(observations.row_json, '$.fee_rate') AS DOUBLE),
                     CAST(json_extract_string(observations.row_json, '$.volume') AS BIGINT),
                     json_extract_string(observations.row_json, '$.original_return_date'),
                     CAST(json_extract_string(observations.row_json, '$.original_lending_period') AS BIGINT),
                     CAST(json_extract_string(observations.row_json, '$.close') AS DOUBLE),
                     observations.occurrence_index
            """,
            [batch_id],
        )
        count = 0
        digest = hashlib.sha256()
        while rows := cursor.fetchmany(512):
            for (raw,) in rows:
                canonical = json.dumps(json.loads(raw), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                digest.update((canonical + "\n").encode("utf-8"))
                count += 1
        if count != expected_count:
            raise HistoricalStoreError(f"historical batch row count is invalid: {batch_id}")
        if digest.hexdigest() != expected_digest:
            raise HistoricalStoreError(f"historical batch hash check failed: {batch_id}")

    def load_securities_lending_fee_crowding(
        self,
        *,
        dataset: str,
        product: str,
        start: date,
        end: date,
        stock_id_pattern: str,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        if stock_id_pattern != "^[1-9][0-9]{3}$":
            raise HistoricalStoreError("securities-lending fee contract is invalid")
        connection = self._connect(read_only=True)
        spill = None
        try:
            # Paper shares its 512 MiB container with the Go runtime. Keep both
            # DuckDB working memory and Python batch decoding bounded; sorting
            # may spill, and per-call files are removed on normal/exception exits.
            spill = tempfile.TemporaryDirectory(prefix=".fee-projection-", dir=self.path.parent)
            connection.execute("SET memory_limit = '256MB'")
            connection.execute("SET threads = 1")
            connection.execute("SET preserve_insertion_order = false")
            connection.execute("SET temp_directory = ?", [spill.name])
            batches = self._select_securities_lending_batches(
                connection, dataset=dataset, product=product, start=start, end=end
            )
            batch_ids: list[str] = []
            evidence: list[dict[str, Any]] = []
            for batch in batches:
                batch_id, source, requested_start, requested_end, count, digest, contract_raw = batch
                self._validate_securities_lending_contract(source, contract_raw)
                self._verify_securities_lending_batch(
                    connection,
                    batch_id=str(batch_id),
                    expected_count=int(count),
                    expected_digest=str(digest),
                )
                batch_ids.append(str(batch_id))
                evidence.append(
                    {
                        "type": "securities_lending_market_database_batch",
                        "path": str(self.path),
                        "batch_id": str(batch_id),
                        "requested_start": requested_start.isoformat(),
                        "requested_end": requested_end.isoformat(),
                        "sha256": str(digest),
                        "bounded_research_snapshot": True,
                        "qualification_eligible": False,
                    }
                )
            placeholders = ",".join("?" for _ in batch_ids)
            grouped = []
            window_start = start
            while window_start <= end:
                window_end = min(window_start + timedelta(days=30), end)
                grouped.extend(
                    connection.execute(
                        f"""
                        WITH selected AS (
                            SELECT DISTINCT observations.observation_date,
                                   observations.row_sha256,
                                   observations.occurrence_index,
                                   observations.stock_id,
                                   observations.volume,
                                   observations.fee_rate
                            FROM securities_lending_batch_membership AS membership
                            JOIN securities_lending_observations AS observations USING (
                                dataset, product, observation_date, row_sha256, occurrence_index
                            )
                            WHERE membership.batch_id IN ({placeholders})
                              AND observations.observation_date BETWEEN ? AND ?
                              AND regexp_full_match(observations.stock_id, ?)
                        ), per_stock AS (
                            SELECT observation_date, stock_id,
                                   SUM(volume * fee_rate) / SUM(volume) AS stock_fee_rate
                            FROM selected
                            GROUP BY observation_date, stock_id
                        )
                        SELECT observation_date,
                               COUNT(*) AS unique_security_count,
                               MEDIAN(stock_fee_rate) AS median_stock_fee_rate
                        FROM per_stock
                        GROUP BY observation_date
                        ORDER BY observation_date
                        """,
                        [*batch_ids, window_start.isoformat(), window_end.isoformat(), stock_id_pattern],
                    ).fetchall()
                )
                window_start = window_end + timedelta(days=1)
        finally:
            connection.close()
            if spill is not None:
                spill.cleanup()
        rows = [
            {
                "date": observation_date.isoformat(),
                "unique_security_count": int(unique_count),
                "median_stock_fee_rate": float(median_fee),
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            }
            for observation_date, unique_count, median_fee in grouped
        ]
        if not rows:
            raise HistoricalStoreError("historical dataset has no requested observations")
        return rows, evidence

    def load_securities_lending_activity(
        self,
        *,
        dataset: str,
        product: str,
        start: date,
        end: date,
        stock_id_pattern: str,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        if stock_id_pattern != "^[1-9][0-9]{3}$":
            raise HistoricalStoreError("securities-lending activity contract is invalid")
        connection = self._connect(read_only=True)
        try:
            batches = self._select_securities_lending_batches(
                connection, dataset=dataset, product=product, start=start, end=end
            )
            batch_ids: list[str] = []
            evidence: list[dict[str, Any]] = []
            for batch in batches:
                batch_id, source, requested_start, requested_end, count, digest, contract_raw = batch
                self._validate_securities_lending_contract(source, contract_raw)
                self._verify_securities_lending_batch(connection, batch_id=str(batch_id), expected_count=int(count), expected_digest=str(digest))
                batch_ids.append(str(batch_id))
                evidence.append({"type": "securities_lending_market_database_batch", "path": str(self.path), "batch_id": str(batch_id), "requested_start": requested_start.isoformat(), "requested_end": requested_end.isoformat(), "sha256": str(digest), "bounded_research_snapshot": True, "qualification_eligible": False})
            placeholders = ",".join("?" for _ in batch_ids)
            grouped = connection.execute(
                f"""
                WITH selected AS (
                    SELECT DISTINCT observations.observation_date, observations.row_sha256,
                           observations.occurrence_index, observations.stock_id,
                           observations.volume, observations.row_json
                    FROM securities_lending_batch_membership AS membership
                    JOIN securities_lending_observations AS observations USING (
                        dataset, product, observation_date, row_sha256, occurrence_index
                    )
                    WHERE membership.batch_id IN ({placeholders})
                      AND observations.observation_date BETWEEN ? AND ?
                      AND regexp_full_match(observations.stock_id, ?)
                )
                SELECT observation_date, COUNT(DISTINCT stock_id) AS unique_security_count,
                       SUM(volume * CAST(json_extract_string(row_json, '$.close') AS DOUBLE)) AS total_lending_value_twd
                FROM selected
                GROUP BY observation_date
                ORDER BY observation_date
                """,
                [*batch_ids, start.isoformat(), end.isoformat(), stock_id_pattern],
            ).fetchall()
        finally:
            connection.close()
        rows = [{"date": day.isoformat(), "unique_security_count": int(count), "total_lending_value_twd": float(value), "observation_status": "complete", "decision_usable_from": "next_trading_day_only"} for day, count, value in grouped]
        if not rows:
            raise HistoricalStoreError("historical dataset has no requested observations")
        return rows, evidence

    @staticmethod
    def _validate_margin_contract(source: str, contract_raw: str) -> None:
        try:
            contract = json.loads(contract_raw)
        except json.JSONDecodeError as exc:
            raise HistoricalStoreError("historical batch contract is invalid") from exc
        if (
            source != "finmind"
            or contract.get("request_scope")
            != "trading_dates_all_available_margin_securities"
            or contract.get("stock_id_pattern") != "^[1-9][0-9]{3}$"
            or float(contract.get("stress_threshold_percent", 0.0)) != 130.0
            or contract.get("decision_usable_from") != "next_trading_day_only"
            or contract.get("immutable") is not True
            or contract.get("read_only") is not True
            or contract.get("qualification_eligible") is not False
            or contract.get("account_queries") is not False
            or contract.get("order_effect") != "none"
            or contract.get("paper_effect") != "none"
            or contract.get("live_effect") != "none"
        ):
            raise HistoricalStoreError("historical batch safety contract is invalid")

    @staticmethod
    def _verify_margin_batch(
        connection: Any,
        *,
        batch_id: str,
        expected_count: int,
        expected_digest: str,
    ) -> None:
        rows = connection.execute(
            """
            SELECT observations.row_json
            FROM margin_maintenance_batch_membership AS membership
            JOIN margin_maintenance_observations AS observations USING (
                dataset, product, observation_date, stock_id
            )
            WHERE membership.batch_id = ?
            ORDER BY observation_date, stock_id
            """,
            [batch_id],
        ).fetchall()
        if len(rows) != expected_count:
            raise HistoricalStoreError(f"historical batch row count is invalid: {batch_id}")
        digest = hashlib.sha256()
        for (row_json,) in rows:
            digest.update(str(row_json).encode("utf-8"))
            digest.update(b"\n")
        if digest.hexdigest() != expected_digest:
            raise HistoricalStoreError(f"historical batch hash check failed: {batch_id}")

    @staticmethod
    def _select_margin_batches(
        connection: Any,
        *,
        dataset: str,
        product: str,
        start: date,
        end: date,
    ) -> list[Any]:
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
        available = [row for row in raw_batches if row[2] <= row[3] and row[3] >= start]
        selected: list[Any] = []
        cursor = start
        while cursor <= end:
            candidates = [row for row in available if row[2] <= cursor <= row[3]]
            if not candidates:
                raise HistoricalStoreError(
                    "bounded historical batches do not cover the research window"
                )
            chosen = max(candidates, key=lambda row: (row[3], row[2], row[0]))
            selected.append(chosen)
            cursor = chosen[3] + timedelta(days=1)
        return selected

    def load_margin_maintenance(
        self,
        *,
        dataset: str,
        product: str,
        start: date,
        end: date,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        connection = self._connect(read_only=True)
        try:
            batches = self._select_margin_batches(
                connection, dataset=dataset, product=product, start=start, end=end
            )
            evidence: list[dict[str, Any]] = []
            batch_ids: list[str] = []
            for batch in batches:
                batch_id, source, requested_start, requested_end, count, digest, contract_raw = batch
                self._validate_margin_contract(source, contract_raw)
                self._verify_margin_batch(
                    connection,
                    batch_id=batch_id,
                    expected_count=int(count),
                    expected_digest=str(digest),
                )
                batch_ids.append(str(batch_id))
                evidence.append(
                    {
                        "type": "margin_maintenance_market_database_batch",
                        "path": str(self.path),
                        "batch_id": str(batch_id),
                        "requested_start": requested_start.isoformat(),
                        "requested_end": requested_end.isoformat(),
                        "sha256": str(digest),
                        "bounded_research_snapshot": True,
                        "qualification_eligible": False,
                    }
                )
            placeholders = ",".join("?" for _ in batch_ids)
            raw_rows = connection.execute(
                f"""
                SELECT DISTINCT observations.row_json
                FROM margin_maintenance_batch_membership AS membership
                JOIN margin_maintenance_observations AS observations USING (
                    dataset, product, observation_date, stock_id
                )
                WHERE membership.batch_id IN ({placeholders})
                  AND observations.observation_date BETWEEN ? AND ?
                ORDER BY observations.observation_date, observations.stock_id
                """,
                [*batch_ids, start.isoformat(), end.isoformat()],
            ).fetchall()
            rows = [json.loads(row[0]) for row in raw_rows]
        finally:
            connection.close()
        if not rows:
            raise HistoricalStoreError("historical dataset has no requested observations")
        return rows, evidence

    def load_margin_maintenance_stress_breadth(
        self,
        *,
        dataset: str,
        product: str,
        start: date,
        end: date,
        stock_id_pattern: str,
        stress_threshold_percent: float,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        if stock_id_pattern != "^[1-9][0-9]{3}$" or stress_threshold_percent != 130.0:
            raise HistoricalStoreError("margin-maintenance breadth contract is invalid")
        connection = self._connect(read_only=True)
        try:
            batches = self._select_margin_batches(
                connection, dataset=dataset, product=product, start=start, end=end
            )
            evidence: list[dict[str, Any]] = []
            batch_ids: list[str] = []
            for batch in batches:
                batch_id, source, requested_start, requested_end, count, digest, contract_raw = batch
                self._validate_margin_contract(source, contract_raw)
                self._verify_margin_batch(
                    connection,
                    batch_id=str(batch_id),
                    expected_count=int(count),
                    expected_digest=str(digest),
                )
                batch_ids.append(str(batch_id))
                evidence.append(
                    {
                        "type": "margin_maintenance_market_database_batch",
                        "path": str(self.path),
                        "batch_id": str(batch_id),
                        "requested_start": requested_start.isoformat(),
                        "requested_end": requested_end.isoformat(),
                        "sha256": str(digest),
                        "bounded_research_snapshot": True,
                        "qualification_eligible": False,
                    }
                )
            placeholders = ",".join("?" for _ in batch_ids)
            grouped = connection.execute(
                f"""
                WITH selected AS (
                    SELECT DISTINCT observations.observation_date,
                           observations.stock_id,
                           observations.margin_maintenance
                    FROM margin_maintenance_batch_membership AS membership
                    JOIN margin_maintenance_observations AS observations USING (
                        dataset, product, observation_date, stock_id
                    )
                    WHERE membership.batch_id IN ({placeholders})
                      AND observations.observation_date BETWEEN ? AND ?
                      AND regexp_full_match(observations.stock_id, ?)
                )
                SELECT observation_date,
                       COUNT(*) AS eligible_security_count,
                       SUM(CASE WHEN margin_maintenance < ? THEN 1 ELSE 0 END)
                           AS stress_security_count
                FROM selected
                GROUP BY observation_date
                ORDER BY observation_date
                """,
                [
                    *batch_ids,
                    start.isoformat(),
                    end.isoformat(),
                    stock_id_pattern,
                    stress_threshold_percent,
                ],
            ).fetchall()
        finally:
            connection.close()
        rows = [
            {
                "date": observation_date.isoformat(),
                "eligible_security_count": int(eligible_count),
                "stress_security_count": int(stress_count),
                "stress_share": int(stress_count) / int(eligible_count),
                "stress_threshold_percent": stress_threshold_percent,
                "threshold_comparison": "strictly_less_than",
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            }
            for observation_date, eligible_count, stress_count in grouped
            if int(eligible_count) > 0
        ]
        if not rows:
            raise HistoricalStoreError("historical dataset has no requested observations")
        return rows, evidence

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
