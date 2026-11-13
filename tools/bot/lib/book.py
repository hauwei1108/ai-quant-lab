"""每個 bot 自己的帳本：一個 SQLite 檔，只能新增，不能改也不能刪。"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    trading_date TEXT NOT NULL,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
BEGIN SELECT RAISE(ABORT, 'bot book is append-only'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
BEGIN SELECT RAISE(ABORT, 'bot book is append-only'); END;
"""

KINDS = ("judgment", "entry", "exit", "skip", "error")


@dataclass(frozen=True)
class Position:
    side: str
    contract: str
    delivery_month: str
    contracts: int
    entry_price: float
    stop_price: float
    entry_at: str
    trading_date: str
    # 進場那一刻的當盤最高與最低：之後只有比它更高（更低）的新極值才算進場後發生的。
    session_high_at_entry: float | None
    session_low_at_entry: float | None


class Book:
    """dry_run 時不寫檔，只把本來要寫的事件留在 pending 給呼叫端看。"""

    def __init__(self, path: str | Path, *, dry_run: bool = False) -> None:
        self.path, self.dry_run = Path(path), dry_run
        self.pending: list[dict[str, Any]] = []
        if dry_run and not self.path.exists():
            self._db = sqlite3.connect(":memory:")
        elif dry_run:
            self._db = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._db = sqlite3.connect(self.path, timeout=10)
        if not dry_run or not self.path.exists():
            self._db.executescript(SCHEMA)

    def close(self) -> None:
        self._db.close()

    def append(self, at: datetime, trading_date: str, kind: str, payload: dict[str, Any]) -> None:
        if kind not in KINDS:
            raise ValueError(f"unknown event kind {kind}")
        record = {"at": at.isoformat(), "trading_date": trading_date, "kind": kind, "payload": payload}
        if self.dry_run:
            self.pending.append(record)
            return
        with self._db:
            self._db.execute(
                "INSERT INTO events (at, trading_date, kind, payload) VALUES (?, ?, ?, ?)",
                (record["at"], trading_date, kind, json.dumps(payload, ensure_ascii=False, sort_keys=True)),
            )

    def events(self, *, kind: str | None = None, trading_date: str | None = None, limit: int | None = None) -> list[dict[str, Any]]:
        query, values = "SELECT seq, at, trading_date, kind, payload FROM events", []
        clauses = []
        if kind:
            clauses.append("kind = ?")
            values.append(kind)
        if trading_date:
            clauses.append("trading_date = ?")
            values.append(trading_date)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY seq DESC" if limit else " ORDER BY seq"
        if limit:
            query += " LIMIT ?"
            values.append(limit)
        rows = [
            {"seq": seq, "at": at, "trading_date": day, "kind": event_kind, "payload": json.loads(payload)}
            for seq, at, day, event_kind, payload in self._db.execute(query, values)
        ]
        rows = rows[::-1] if limit else rows
        if not kind and not trading_date and not limit:
            return rows + [{"seq": None, **item} for item in self.pending]
        extra = [
            {"seq": None, **item}
            for item in self.pending
            if (not kind or item["kind"] == kind) and (not trading_date or item["trading_date"] == trading_date)
        ]
        return rows + extra

    def position(self) -> Position | None:
        """最後一筆進場之後沒有出場，就是還持有。"""
        last = None
        for event in self.events():
            if event["kind"] == "entry":
                last = event
            elif event["kind"] == "exit":
                last = None
        if last is None:
            return None
        data = last["payload"]
        return Position(
            side=data["side"],
            contract=data["contract"],
            delivery_month=data["delivery_month"],
            contracts=data["contracts"],
            entry_price=data["fill_price"],
            stop_price=data["stop_price"],
            entry_at=last["at"],
            trading_date=last["trading_date"],
            session_high_at_entry=data.get("session_high_at_entry"),
            session_low_at_entry=data.get("session_low_at_entry"),
        )

    def judged(self, trading_date: str) -> bool:
        return bool(self.events(kind="judgment", trading_date=trading_date))

    def trades(self) -> list[dict[str, Any]]:
        return [event for event in self.events() if event["kind"] == "exit"]
