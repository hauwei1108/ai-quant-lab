#!/usr/bin/python3
import datetime
import fcntl
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import uuid
from pathlib import Path
from zoneinfo import ZoneInfo

OPERATION_PREFIX = "AIQL_OPERATION_LOG "
SAFE_SPOOL_DIR = Path(os.environ.get("AIQL_AGENT_PAPER_LOG_SPOOL_DIR", "/var/lib/aiql-host/agent-paper-log-spool"))
DIAGNOSTIC_SPOOL_DIR = Path(os.environ.get("AIQL_AGENT_PAPER_DIAGNOSTIC_SPOOL_DIR", "/var/lib/aiql-host/agent-paper-diagnostic-spool"))
MAX_EVENTS = 256
MAX_BATCH_BYTES = 900_000
MAX_SPOOL_FILES = 16
MAX_SPOOL_BYTES = 4 * 1024 * 1024
MAX_DETAILS_BYTES = 16 * 1024
MAX_FILES_PER_RUN = 4
MAX_DIAGNOSTIC_FILES = 1024
MAX_DIAGNOSTIC_BYTES = 4 * 1024 * 1024
SPOOL_TTL_SECONDS = 7 * 24 * 60 * 60
PENDING_TTL_SECONDS = 10 * 60
TOKEN = re.compile(r"^[a-z0-9][a-z0-9._:-]{0,127}$")
SHA256 = re.compile(r"^[a-f0-9]{64}$")
DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
TIMESTAMP = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T")
CONTRACT = re.compile(r"^[A-Z0-9]{1,16}$")
DELIVERY_MONTH = re.compile(r"^[0-9]{6}$")
COMPONENTS = {
    "runtime", "decision", "market", "strategy", "risk", "broker",
    "execution", "reconciliation", "notification", "evidence", "session",
}
STATUSES = {"started", "succeeded", "failed", "skipped"}
WRAPPER_COMPONENTS = {
    "premarket", "intraday", "session", "eod", "replay", "unknown",
    "portfolio-tick", "portfolio-safety", "portfolio-day-open", "portfolio-day-risk",
    "portfolio-night-open", "portfolio-night-risk", "portfolio-day-close",
    "portfolio-day-finalize", "portfolio-night-close", "portfolio-night-finalize",
}
NIGHT_STAGES = {"night_reconcile", "night_instrument", "night_contracts", "night_session_evidence", "night_signal", "night_validation", "night_cash", "night_input_rehearsal", "night_review_observation"}
NIGHT_ERROR_CODES = {
    "secret_unavailable", "sdk_unavailable", "market_data_service_error", "invalid_context",
    "day_session_not_closed", "day_session_incomplete", "day_session_timestamp_mapping_invalid",
    "day_session_evidence_unavailable", "session_kbars_invalid", "session_evidence_date_not_current",
    "session_evidence_rehearsal_date_invalid",
    "contract_not_found", "contracts_unavailable", "contract_pair_invalid", "contract_pair_not_adjacent",
    "front_contract_volume_mismatch",
    "operational_session_evidence_missing", "operational_session_evidence_invalid",
    "operational_session_evidence_incomplete", "operational_session_evidence_hash_mismatch",
    "operational_session_evidence_aggregate_mismatch", "market_data_missing",
    "signal_date_outside_config", "signal_data_unavailable", "signal_date_unavailable",
    "internal_error", "invalid_input", "context_required", "max_attempts_invalid",
    "retry_interval_invalid", "session_evidence_output_not_allowed",
    "session_evidence_output_format_invalid", "session_evidence_output_exists",
    "session_bar_value_invalid", "product_contracts_not_found",
    "host_tool_response_missing", "host_tool_response_invalid",
}


def is_token(value):
    return isinstance(value, str) and TOKEN.fullmatch(value) is not None


def is_sha256(value):
    return isinstance(value, str) and SHA256.fullmatch(value) is not None


def is_integer(value, minimum, maximum):
    return type(value) is int and minimum <= value <= maximum


def is_number(value, minimum, maximum):
    return type(value) in (int, float) and minimum <= value <= maximum


def is_text(value, maximum):
    return isinstance(value, str) and 0 < len(value) <= maximum and "\n" not in value and "\r" not in value


def add_if(output, source, key, predicate):
    value = source.get(key)
    if predicate(value):
        output[key] = value


def sanitize_details(details):
    if not isinstance(details, dict):
        return {}
    safe = {}
    add_if(safe, details, "exit_code", lambda value: is_integer(value, 0, 255))
    # This pair comes from the Broker snapshot boundary, never provider text.
    snapshot_stages = {"context", "session_login", "account", "orders_refresh", "orders_read", "orders_normalize", "margin", "positions_read", "positions_normalize", "snapshot_build", "artifact_write"}
    snapshot_exceptions = {"CliError", "TimeoutError", "ConnectTimeout", "ReadTimeout", "ConnectionError", "PermissionError", "FileNotFoundError", "OSError", "ValueError", "TypeError", "KeyError", "IndexError", "AttributeError", "RuntimeError", "APIError", "OtherError", "ShioajiTimeoutError", "AuthError", "TokenError", "CaError", "CaExpiredError", "CaPasswordError", "AccountNotSignError", "AccountNotProvideError", "SystemMaintenance", "ServerError", "ValidationError", "BadRequestError", "ShioajiValueError", "ShioajiTypeError", "ShioajiConnectionError", "ShioajiPermissionError"}
    failure_stage, exception_type = details.get("failure_stage"), details.get("exception_type")
    if isinstance(failure_stage, str) and failure_stage in snapshot_stages and isinstance(exception_type, str) and exception_type in snapshot_exceptions:
        safe.update(failure_stage=failure_stage, exception_type=exception_type)
        add_if(safe, details, "failure_kind", lambda value: isinstance(value, str) and value in {"timeout", "connection", "authentication", "permission", "maintenance", "provider", "invalid_data", "local_io", "unknown"})
        add_if(safe, details, "elapsed_ms", lambda value: is_integer(value, 0, 150000))
        add_if(safe, details, "provider_code", lambda value: type(value) is int and value in {400, 401, 403, 408, 422, 429, 500, 502, 503, 504})
    add_if(safe, details, "read_attempt", lambda value: is_integer(value, 1, 2))
    for key in ("input_tokens", "output_tokens", "cached_input_tokens", "market_file_count", "market_root_count"):
        add_if(safe, details, key, lambda value: is_integer(value, 0, 1_000_000_000))
    add_if(safe, details, "phase", lambda value: value in {"premarket", "intraday"})
    for key in (
        "action", "strategy_id", "strategy_version", "model", "prompt_version",
        "reason", "reason_code", "client_order_id", "state", "order_state",
        "submission_result",
    ):
        add_if(safe, details, key, is_token)
    add_if(safe, details, "side", lambda value: value in {"Buy", "Sell", "Flat"})
    add_if(safe, details, "rationale", lambda value: is_text(value, 1024))
    for key in (
        "prompt_sha256", "decision_sha256", "input_sha256", "context_sha256",
        "task_context_sha256", "assessment_sha256", "request_sha256",
        "last_event_sha256",
    ):
        add_if(safe, details, key, is_sha256)
    add_if(safe, details, "contract", lambda value: isinstance(value, str) and CONTRACT.fullmatch(value) is not None)
    add_if(safe, details, "delivery_month", lambda value: isinstance(value, str) and DELIVERY_MONTH.fullmatch(value) is not None)
    for key in ("observed_at", "evaluated_at"):
        add_if(safe, details, key, lambda value: isinstance(value, str) and len(value) <= 64 and TIMESTAMP.match(value) is not None)
    add_if(safe, details, "position", lambda value: is_integer(value, -100, 100))
    add_if(safe, details, "maximum_contracts", lambda value: is_integer(value, 0, 100))
    add_if(safe, details, "maximum_planned_loss_twd", lambda value: is_number(value, 0, 1_000_000_000))
    add_if(safe, details, "quantity", lambda value: is_integer(value, 0, 100))
    add_if(safe, details, "position_effect", lambda value: value in {"Open", "Close"})
    add_if(safe, details, "price_type", lambda value: value in {"LMT", "MKT"})
    add_if(safe, details, "threshold_twd", lambda value: is_number(value, 0, 1_000_000_000))
    for key in (
        "verified", "filled", "external_verified", "loss_exceeded",
        "was_open", "flattened", "reconciled",
    ):
        add_if(safe, details, key, lambda value: type(value) is bool)
    return safe


def sanitize_operation(event):
    if (
        not isinstance(event, dict)
        or event.get("operation_log_schema_version") != 1
        or event.get("component") not in COMPONENTS
        or not is_token(event.get("stage"))
        or event.get("status") not in STATUSES
    ):
        return None
    safe = {
        "operation_log_schema_version": 1,
        "component": event["component"],
        "stage": event["stage"],
        "status": event["status"],
    }
    add_if(safe, event, "event_sequence", lambda value: is_integer(value, 1, 9_223_372_036_854_775_807))
    add_if(safe, event, "event_id", is_token)
    add_if(safe, event, "mode", lambda value: value in {"paper", "live", "replay"})
    add_if(safe, event, "trading_date", lambda value: isinstance(value, str) and DATE.fullmatch(value) is not None)
    add_if(safe, event, "cycle_id", is_token)
    add_if(safe, event, "error_code", is_token)
    add_if(safe, event, "occurred_at", lambda value: isinstance(value, str) and len(value) <= 64 and TIMESTAMP.match(value) is not None)
    add_if(safe, event, "duration_ms", lambda value: is_integer(value, 0, 86_400_000))
    add_if(safe, event, "replay", lambda value: type(value) is bool)
    details = sanitize_details(event.get("details"))
    if details:
        safe["details"] = details
    return safe


def completion_event(batch_id, component, service_status, events):
    return {
        "wrapper_log_schema_version": 1,
        "event_type": "agent_paper_service_completed",
        "batch_id": batch_id,
        "component": component if component in WRAPPER_COMPONENTS else "unknown",
        "status": "succeeded" if service_status == 0 else "failed",
        "service_status": service_status,
        "reason": "wrapped_command_succeeded" if service_status == 0 else "wrapped_command_failed",
        "occurred_at": datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "diagnostics": {"mirrored_event_count": len(events)},
    }


def trading_date():
    injected = os.environ.get("AIQL_AGENT_PAPER_TRADING_DATE", "")
    if DATE.fullmatch(injected):
        return injected
    return datetime.datetime.now(ZoneInfo("Asia/Taipei")).date().isoformat()


def sqlite_events():
    database = os.environ.get(
        "AIQL_AGENT_PAPER_OPERATION_DB",
        "/srv/aiql/paper/runtime/operation-log.sqlite3",
    )
    try:
        civil_day = datetime.date.fromisoformat(trading_date())
        start = datetime.datetime.combine(civil_day, datetime.time(), tzinfo=ZoneInfo("Asia/Taipei"))
        end = start + datetime.timedelta(days=1)
        uri = f"file:{Path(database).resolve().as_posix()}?mode=ro"
        connection = sqlite3.connect(uri, uri=True, timeout=2)
        connection.execute("PRAGMA query_only = ON")
        rows = connection.execute(
            """
            SELECT event_sequence,event_id,mode,trading_date,cycle_id,component,stage,status,
                   COALESCE(error_code,''),occurred_at,duration_ms,replay,
                   CASE WHEN length(details_json) <= ? THEN details_json ELSE '{}' END
            FROM operation_log_events
            WHERE mode='paper' AND (trading_date=? OR
                (julianday(occurred_at)>=julianday(?) AND julianday(occurred_at)<julianday(?)))
            ORDER BY event_sequence DESC
            LIMIT ?
            """,
            (MAX_DETAILS_BYTES, civil_day.isoformat(), start.isoformat(), end.isoformat(), MAX_EVENTS - 1),
        ).fetchall()
        connection.close()
    except (OSError, sqlite3.Error):
        return []
    events = []
    for row in reversed(rows):
        (
            sequence, event_id, mode, event_trading_date, cycle_id, component, stage,
            status, error_code, occurred_at, duration_ms, replay, details_json,
        ) = row
        try:
            details = json.loads(details_json)
        except (TypeError, json.JSONDecodeError):
            details = {}
        event = sanitize_operation({
            "operation_log_schema_version": 1,
            "event_sequence": sequence,
            "event_id": event_id,
            "mode": mode,
            "trading_date": event_trading_date,
            "cycle_id": cycle_id,
            "component": component,
            "stage": stage,
            "status": status,
            "error_code": error_code,
            "occurred_at": occurred_at,
            "duration_ms": duration_ms,
            "replay": bool(replay),
            "details": details,
        })
        if event is not None:
            events.append(event)
    return events


def safe_batch(batch_id, component, service_status):
    events = [] if component == "replay" else sqlite_events()
    wrapper = completion_event(batch_id, component, service_status, events)
    events = events[-(MAX_EVENTS - 1):] + [wrapper]
    timestamp = int(datetime.datetime.now(datetime.timezone.utc).timestamp() * 1000)
    batch = [
        {"timestamp": timestamp + index, "message": json.dumps(event, separators=(",", ":"), ensure_ascii=False)}
        for index, event in enumerate(events)
    ]
    raw = json.dumps(batch, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(raw) > MAX_BATCH_BYTES:
        raw = json.dumps(
            [{"timestamp": timestamp, "message": json.dumps(wrapper, separators=(",", ":"), ensure_ascii=False)}],
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
    return raw if len(raw) <= MAX_BATCH_BYTES else b""


def safe_spool_files():
    now = datetime.datetime.now().timestamp()
    entries = []
    try:
        SAFE_SPOOL_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(SAFE_SPOOL_DIR, 0o700)
    except OSError:
        return []
    for path in list(SAFE_SPOOL_DIR.glob("*.json")) + list(SAFE_SPOOL_DIR.glob("*.pending")):
        try:
            stat = path.stat()
            ttl = PENDING_TTL_SECONDS if path.suffix == ".pending" else SPOOL_TTL_SECONDS
            if stat.st_size > MAX_BATCH_BYTES or now - stat.st_mtime > ttl:
                path.unlink(missing_ok=True)
                continue
            entries.append((stat.st_mtime, stat.st_size, path))
        except OSError:
            continue
    entries.sort()
    total = sum(size for _, size, _ in entries)
    while len(entries) > MAX_SPOOL_FILES or total > MAX_SPOOL_BYTES:
        _, size, path = entries.pop(0)
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        total -= size
    return [entry for entry in entries if entry[2].suffix == ".json"]


def write_safe_spool(batch_id, raw):
    if not raw:
        return None
    target = SAFE_SPOOL_DIR / f"{batch_id}.json"
    pending = SAFE_SPOOL_DIR / f".{batch_id}.{os.getpid()}.pending"
    try:
        SAFE_SPOOL_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
        with pending.open("xb") as handle:
            os.chmod(pending, 0o600)
            handle.write(raw)
        os.replace(pending, target)
        os.chmod(target, 0o600)
        return target
    except OSError:
        try:
            pending.unlink(missing_ok=True)
        except OSError:
            pass
        return None


def valid_batch(path):
    try:
        raw = path.read_bytes()
        if not raw or len(raw) > MAX_BATCH_BYTES:
            return None
        batch = json.loads(raw)
        if not isinstance(batch, list) or not 0 < len(batch) <= MAX_EVENTS:
            return None
        for item in batch:
            if (
                not isinstance(item, dict)
                or type(item.get("timestamp")) is not int
                or not isinstance(item.get("message"), str)
                or len(item["message"].encode("utf-8")) > 262_144
            ):
                return None
            event = json.loads(item["message"])
            if not isinstance(event, dict) or event.get("operation_log_schema_version") != 1 and event.get("wrapper_log_schema_version") != 1:
                return None
            if event.get("wrapper_log_schema_version") == 1 and not is_token(event.get("batch_id")):
                return None
        return raw.decode("utf-8")
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None


def aws_call(arguments):
    test_command = os.environ.get("AIQL_AGENT_PAPER_AWS_TEST_COMMAND", "")
    if test_command:
        arguments = [sys.executable, test_command] + arguments[1:]
    try:
        return subprocess.run(
            arguments,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        ).returncode
    except (OSError, subprocess.TimeoutExpired):
        return 1


def with_spool_lock(action, wait_seconds):
    try:
        SAFE_SPOOL_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
        handle = (SAFE_SPOOL_DIR / "upload.lock").open("a+")
    except OSError:
        return 1
    deadline = time.monotonic() + wait_seconds
    try:
        while True:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    return 1
                time.sleep(0.05)
        return action()
    finally:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            handle.close()
        except OSError:
            pass


def capture(batch_id, component, raw_status):
    if not is_token(batch_id) or component not in WRAPPER_COMPONENTS:
        return 0
    try:
        service_status = int(raw_status)
    except ValueError:
        return 0
    if not 0 <= service_status <= 255:
        return 0

    def write():
        safe_spool_files()
        target = SAFE_SPOOL_DIR / f"{batch_id}.json"
        if target.exists():
            return 0
        if write_safe_spool(batch_id, safe_batch(batch_id, component, service_status)) is None:
            return 1
        safe_spool_files()
        return 0

    return with_spool_lock(write, 2)


def write_diagnostic_spool(batch_id, event):
    # A separate queue preserves failed stages while CloudWatch is unavailable.
    # Go Runtime is the only writer to the append-only SQLite operation log.
    pending = None
    ready = False
    try:
        DIAGNOSTIC_SPOOL_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
        if DIAGNOSTIC_SPOOL_DIR.is_symlink() or not DIAGNOSTIC_SPOOL_DIR.is_dir():
            return False
        os.chmod(DIAGNOSTIC_SPOOL_DIR, 0o700)
        files = list(DIAGNOSTIC_SPOOL_DIR.glob("*.json")) + list(DIAGNOSTIC_SPOOL_DIR.glob("*.pending"))
        if len(files) >= MAX_DIAGNOSTIC_FILES or sum(path.stat().st_size for path in files) >= MAX_DIAGNOSTIC_BYTES:
            return False
        raw = json.dumps(event, separators=(",", ":")).encode("utf-8")
        if len(raw) > 8192:
            return False
        target = DIAGNOSTIC_SPOOL_DIR / (batch_id + ".json")
        pending = DIAGNOSTIC_SPOOL_DIR / (batch_id + ".pending")
        with pending.open("xb") as handle:
            os.chmod(pending, 0o600)
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        ready = True
        os.replace(pending, target)
        return True
    except OSError:
        if not ready and pending is not None:
            try:
                pending.unlink(missing_ok=True)
            except OSError:
                pass
        return False


def record_stage(stage, status, exchange_date, tool_exit_code="", source_mode="current"):
    # The payload is reduced to fixed fields before either durable sink sees it.
    if stage not in NIGHT_STAGES or status not in {"failed", "succeeded"} or not DATE.fullmatch(exchange_date) or source_mode not in {"current", "historical-rehearsal"}:
        return 0
    try:
        datetime.date.fromisoformat(exchange_date)
    except ValueError:
        return 0
    raw = sys.stdin.read(MAX_DETAILS_BYTES + 1)
    if len(raw) > MAX_DETAILS_BYTES:
        payload, response_kind = {}, "oversized_envelope"
    else:
        try:
            payload = json.loads(raw)
            response_kind = "not_applicable" if payload == {} else "structured_success"
        except (ValueError, TypeError):
            payload = {}
            response_kind = "missing_envelope" if not raw.strip() else "invalid_envelope"
    error = payload.get("error") if isinstance(payload, dict) else None
    code = error.get("code") if isinstance(error, dict) else None
    if isinstance(error, dict):
        response_kind = "structured_error" if isinstance(code, str) and code in NIGHT_ERROR_CODES else "unrecognized_error_code"
    details = error.get("details") if isinstance(error, dict) else None
    nested = details.get("last_error_code") if isinstance(details, dict) else None
    nested_details = details.get("last_error_details") if isinstance(details, dict) else None
    if code == "day_session_evidence_unavailable" and isinstance(nested, str) and nested in NIGHT_ERROR_CODES:
        code = nested
    if not isinstance(code, str) or code not in NIGHT_ERROR_CODES:
        code = stage + "_failed"
    batch_id = "agent-paper-stage-" + uuid.uuid4().hex
    at = datetime.datetime.now(datetime.timezone.utc)
    event = {"wrapper_log_schema_version": 1, "event_type": "agent_paper_stage_result",
             "batch_id": batch_id, "component": "portfolio-tick", "stage": stage,
             "status": status, "trading_date": exchange_date,
             "occurred_at": at.replace(microsecond=0).isoformat().replace("+00:00", "Z")}
    if source_mode == "historical-rehearsal":
        event["mode"], event["replay"] = "replay", True
    if status == "failed":
        event["error_code"] = code
        safe_details = {"response_kind": response_kind}
        if isinstance(tool_exit_code, str) and tool_exit_code.isdecimal() and 0 <= int(tool_exit_code) <= 255:
            safe_details["tool_exit_code"] = int(tool_exit_code)
        diagnostic = nested_details if isinstance(error, dict) and code != error.get("code") and isinstance(nested_details, dict) else details
        if isinstance(diagnostic, dict):
            failure_stage = diagnostic.get("failure_stage")
            exception_type = diagnostic.get("exception_type")
            if (isinstance(failure_stage, str) and failure_stage in {
                    "contract_lookup", "contract_metadata", "kbars_request", "kbars_validation", "session_deadline"}
                    and isinstance(exception_type, str) and exception_type in {
                    "TimeoutError", "ConnectionError", "ShioajiConnectionError", "ConnectionResetError", "ConnectionAbortedError", "BrokenPipeError",
                    "OSError", "TypeError", "ValueError", "KeyError", "IndexError", "AttributeError", "RuntimeError", "OverflowError", "OtherError"}):
                safe_details.update(failure_stage=failure_stage, exception_type=exception_type)
        coverage = nested_details.get("candidate_coverage") if isinstance(nested_details, dict) else None
        safe_coverage = {}
        if isinstance(coverage, dict):
            for mode in (
                "unix_epoch", "taipei_wall_clock_epoch_repaired", "iso_or_datetime",
                "unix_epoch_bar_end", "taipei_wall_clock_epoch_repaired_bar_end",
                "iso_or_datetime_bar_end",
            ):
                row = coverage.get(mode)
                if not isinstance(row, dict):
                    continue
                values = {key: row.get(key) for key in ("bar_count", "missing_count", "unexpected_count")}
                flags = {key: row.get(key) for key in ("duplicate", "before_window", "after_window")}
                missing_index = row.get("missing_index")
                if (all(type(value) is int and 0 <= value <= 10000 for value in values.values())
                        and all(type(value) is bool for value in flags.values())
                        and (missing_index is None or type(missing_index) is int and 0 <= missing_index < 300)):
                    safe_coverage[mode] = {**values, **flags}
                    if missing_index is not None:
                        safe_coverage[mode]["missing_index"] = missing_index
        if safe_coverage:
            safe_details["candidate_coverage"] = safe_coverage
        event["details"] = safe_details
    def write():
        safe_spool_files()
        durable = status != "failed" or source_mode == "historical-rehearsal" or write_diagnostic_spool(batch_id, event)
        if not durable:
            event["details"]["sqlite_queue_state"] = "unavailable"
        batch = json.dumps([{"timestamp": int(at.timestamp()*1000), "message": json.dumps(event, separators=(",", ":"))}], separators=(",", ":")).encode()
        cloudwatch = write_safe_spool(batch_id, batch) is not None
        return 0 if durable and cloudwatch else 1
    return with_spool_lock(write, 0.2)


def recover_diagnostic_pending():
    failed = False
    try:
        files = list(DIAGNOSTIC_SPOOL_DIR.glob("*.pending"))
    except OSError:
        return 1
    for path in files:
        try:
            # The stage command is killed after two seconds. Never inspect an
            # in-progress writer; a later uploader attempt can finish it.
            if time.time() - path.stat().st_mtime < 10:
                failed = True
                continue
            if path.is_symlink() or path.stat().st_size > 8192:
                failed = True
                continue
            raw = path.read_bytes()
            event = json.loads(raw)
            if not isinstance(event, dict) or event.get("batch_id") != path.stem:
                failed = True
                continue
            target = path.with_suffix(".json")
            if target.exists():
                if target.read_bytes() != raw:
                    failed = True
                    continue
                path.unlink()
            else:
                os.replace(path, target)
        except (OSError, ValueError):
            failed = True
    return 1 if failed else 0


def persist_diagnostics():
    recovery_pending = recover_diagnostic_pending()
    try:
        if DIAGNOSTIC_SPOOL_DIR.is_symlink():
            return 1
        files = sorted(DIAGNOSTIC_SPOOL_DIR.glob("*.json"), key=lambda path: path.stat().st_mtime)
    except OSError:
        return 1
    failed = False
    for path in files[:MAX_FILES_PER_RUN]:
        try:
            if path.is_symlink() or path.stat().st_size > 8192:
                failed = True
                continue
            raw = path.read_bytes()
            event = json.loads(raw)
            if not isinstance(event, dict) or event.get("batch_id") != path.stem:
                failed = True
                continue
            completed = subprocess.run([
                "docker", "exec", "-i", "aiql-operational", "/opt/aiql/bin/entrypoint",
                "quant-cloud-runtime", "paper-portfolio", "record-night-diagnostic",
                "--environment", "paper", "--operation-log-db", "/var/lib/aiql/operation-log.sqlite3",
            ], input=raw, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5)
            if completed.returncode != 0:
                failed = True
                continue
            receipt = json.loads(completed.stdout)
            if receipt.get("status") != "diagnostic_recorded" or receipt.get("event_id") != path.stem:
                failed = True
                continue
            path.unlink()
        except (OSError, ValueError, subprocess.TimeoutExpired):
            failed = True
    try:
        return 1 if recovery_pending or failed or any(DIAGNOSTIC_SPOOL_DIR.glob("*.json")) else 0
    except OSError:
        return 1


def upload():
    diagnostics_pending = persist_diagnostics()
    def select_batches():
        selected = []
        for _, _, path in safe_spool_files()[:MAX_FILES_PER_RUN]:
            batch = valid_batch(path)
            if batch is None:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
                continue
            selected.append((path, batch))
        return selected

    selected = with_spool_lock(select_batches, 0)
    if not isinstance(selected, list):
        return 1
    if not selected:
        return diagnostics_pending
    region = os.environ.get("REGION", "")
    log_group = os.environ.get("LOG_GROUP", "")
    if not region or not log_group:
        return 1
    aws_call([
        "aws", "logs", "create-log-stream",
        "--region", region,
        "--log-group-name", log_group,
        "--log-stream-name", "agent-paper-operation-log",
    ])
    for path, batch in selected:
        result = aws_call([
            "aws", "logs", "put-log-events",
            "--region", region,
            "--log-group-name", log_group,
            "--log-stream-name", "agent-paper-operation-log",
            "--log-events", batch,
        ])
        if result != 0:
            return 1

        def delete_uploaded():
            try:
                if path.read_text(encoding="utf-8") == batch:
                    path.unlink(missing_ok=True)
                return 0
            except OSError:
                return 1

        if with_spool_lock(delete_uploaded, 0) != 0:
            return 1

    remaining = with_spool_lock(lambda: bool(safe_spool_files()), 0)
    return 1 if diagnostics_pending or remaining is True or remaining == 1 else 0

def main():
    if len(sys.argv) < 2:
        return 0
    if sys.argv[1] == "capture" and len(sys.argv) == 5:
        return capture(*sys.argv[2:])
    if sys.argv[1] == "stage" and len(sys.argv) in (5, 6, 7):
        return record_stage(*sys.argv[2:])
    if sys.argv[1] == "upload" and len(sys.argv) == 2:
        return upload()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
