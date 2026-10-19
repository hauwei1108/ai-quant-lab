"""Run the real log uploader against private SQLite, spool and an inert AWS sink."""

from __future__ import annotations

import hashlib
import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from typing import Optional


ROOT = pathlib.Path(__file__).resolve().parents[2]
BATCH_ID = "agent-paper-log-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
RAW_INPUT = "sensitive raw stderr must not be forwarded\nsecond diagnostic line\n"


def agent_paper_log_uploader_source() -> str:
    return (ROOT / "deploy/host/agent_paper_log_uploader.py").read_text(encoding="utf-8")


@dataclass
class UploaderRun:
    capture: subprocess.CompletedProcess
    upload: Optional[subprocess.CompletedProcess]
    batches: list
    spool: list
    spool_count: int
    spool_bytes: int
    aws_calls: int
    database_unchanged: bool
    preexisting_preserved: bool


def run_log_uploader(
    service_status: int,
    event: Optional[dict] = None,
    component: str = "premarket",
    aws_status: int = 0,
    run_upload: bool = True,
    backlog_files: int = 0,
    preexisting_target: bool = False,
    lock_contention: bool = False,
) -> UploaderRun:
    with tempfile.TemporaryDirectory(prefix="aiql-uploader-test-") as directory:
        root = pathlib.Path(directory)
        spool = root / "spool"
        spool.mkdir()
        database = root / "operation-log.sqlite3"
        with sqlite3.connect(database) as connection:
            connection.execute("""CREATE TABLE operation_log_events (
                event_sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL UNIQUE, mode TEXT NOT NULL,
                trading_date TEXT NOT NULL, cycle_id TEXT NOT NULL,
                component TEXT NOT NULL, stage TEXT NOT NULL, status TEXT NOT NULL,
                error_code TEXT, occurred_at TEXT NOT NULL, duration_ms INTEGER NOT NULL,
                replay INTEGER NOT NULL, details_json TEXT NOT NULL
            )""")
            rows = [("event-older", "paper", "2026-08-27", "paper-cycle-20260827",
                     "decision", "agent.decision", "succeeded", None,
                     "2026-08-27T08:15:00+08:00", 1, 0, "{}")]
            if event is not None:
                rows.append(("event-1", "paper", "2026-08-28", "paper-cycle-20260828",
                             event["component"], event["stage"], event["status"], event.get("error_code"),
                             "2026-08-28T08:15:00+08:00", 1, 0, json.dumps(event.get("details", {}))))
            connection.executemany("""INSERT INTO operation_log_events
                (event_id,mode,trading_date,cycle_id,component,stage,status,error_code,
                 occurred_at,duration_ms,replay,details_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""", rows)
        before = hashlib.sha256(database.read_bytes()).digest()

        source = agent_paper_log_uploader_source()
        # Do not give the inert uploader fixture ambient AWS/SDK credentials.
        environment = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "TEMP", "TMP") if key in os.environ}
        # An accidental fallback to real aws/docker must fail, never reach the host.
        empty_bin = root / "bin"
        empty_bin.mkdir()
        environment.update(
            PATH=str(empty_bin), REGION="fixture-region", LOG_GROUP="fixture-log-group",
            AIQL_AGENT_PAPER_TRADING_DATE="2026-08-28",
            AIQL_AGENT_PAPER_LOG_SPOOL_DIR=str(spool),
            AIQL_AGENT_PAPER_DIAGNOSTIC_SPOOL_DIR=str(root / "diagnostic-spool"),
            AIQL_AGENT_PAPER_OPERATION_DB=str(database),
            AIQL_AGENT_PAPER_AWS_TEST_COMMAND=str(root / "fake_aws.py"),
            AIQL_TEST_AWS_CALLS=str(root / "aws-calls"),
            AIQL_TEST_CAPTURE=str(root / "captured.jsonl"),
            AIQL_TEST_AWS_STATUS=str(aws_status),
        )
        if os.name == "nt":
            # Windows has no fcntl. Linux exercises the real cross-process lock below.
            source = source.replace("import fcntl", "import fixture_fcntl as fcntl", 1)
            (root / "fixture_fcntl.py").write_text(
                "LOCK_EX=1\nLOCK_NB=2\nLOCK_UN=8\n"
                "def flock(fd, operation):\n"
                " import os\n"
                " if operation == (LOCK_EX | LOCK_NB) and os.environ.get('AIQL_TEST_LOCK_CONTENTION') == '1':\n"
                "  raise BlockingIOError()\n", encoding="utf-8")
            environment["AIQL_TEST_LOCK_CONTENTION"] = "1" if lock_contention else "0"
        uploader = root / "uploader.py"
        uploader.write_text(source, encoding="utf-8")
        (root / "fake_aws.py").write_text(
            "import json, os, pathlib, sys\n"
            "with open(os.environ['AIQL_TEST_AWS_CALLS'], 'a', encoding='utf-8') as stream: stream.write('call\\n')\n"
            "status=int(os.environ['AIQL_TEST_AWS_STATUS'])\n"
            "if status: raise SystemExit(status)\n"
            "if 'put-log-events' in sys.argv:\n"
            " payload=sys.argv[sys.argv.index('--log-events')+1]\n"
            " with open(os.environ['AIQL_TEST_CAPTURE'], 'a', encoding='utf-8') as stream: stream.write(payload+'\\n')\n",
            encoding="utf-8")
        for index in range(backlog_files):
            payload = [{"timestamp": 1, "message": json.dumps({"wrapper_log_schema_version": 1, "batch_id": "backlog-" + str(index)})}]
            (spool / ("backlog-" + str(index) + ".json")).write_text(json.dumps(payload), encoding="utf-8")
        target = spool / (BATCH_ID + ".json")
        previous = None
        if preexisting_target:
            previous = json.dumps([{"timestamp": 1, "message": json.dumps({"wrapper_log_schema_version": 1, "batch_id": BATCH_ID})}])
            target.write_text(previous, encoding="utf-8")

        held = None
        if lock_contention and os.name != "nt":
            import fcntl
            held = (spool / "upload.lock").open("a+")
            fcntl.flock(held.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            capture = subprocess.run(
                [sys.executable, "-B", str(uploader), "capture", BATCH_ID, component, str(service_status)],
                input=RAW_INPUT + json.dumps(event or {}), env=environment,
                text=True, capture_output=True, timeout=15, check=False,
            )
            preserved = previous is not None and target.read_text(encoding="utf-8") == previous
            upload = None
            if run_upload:
                upload = subprocess.run(
                    [sys.executable, "-B", str(uploader), "upload"], env=environment,
                    text=True, capture_output=True, timeout=30, check=False,
                )
        finally:
            if held is not None:
                held.close()
        captured = root / "captured.jsonl"
        batches = [json.loads(line) for line in captured.read_text(encoding="utf-8").splitlines()] if captured.exists() else []
        files = list(spool.glob("*.json"))
        calls = root / "aws-calls"
        return UploaderRun(
            capture=capture, upload=upload, batches=batches,
            spool=[json.loads(path.read_text(encoding="utf-8")) for path in files],
            spool_count=len(files), spool_bytes=sum(path.stat().st_size for path in files),
            aws_calls=len(calls.read_text(encoding="utf-8").splitlines()) if calls.exists() else 0,
            database_unchanged=hashlib.sha256(database.read_bytes()).digest() == before,
            preexisting_preserved=preserved,
        )
