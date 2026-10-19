#!/usr/bin/python3
"""Queue bounded market-input diagnostics for the existing CloudWatch uploader.

Trading and accepted Decision evidence remain in canonical Runtime SQLite.
This passive Host projection never stores raw Tool output or changes a result.
"""
from __future__ import annotations

import datetime
import json
import os
import re
from pathlib import Path
import sys
import time
import uuid

MAX_INPUT_BYTES = 16 * 1024
MAX_SPOOL_BYTES = 4 * 1024 * 1024
MAX_SPOOL_FILES = 16
PRODUCTS = {
    "TX", "TMF", "TX-INSTITUTIONAL", "TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN",
    "TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT", "TAIWAN-SECURITIES-LENDING-ALL",
    "TAIWAN-SECURITIES-LENDING-FEE-CROWDING", "market-bundle",
}
STAGES = {"sync", "summary", "status", "projection", "archive", "capture", "validation"}
ERROR_CODES = {
    "secret_unavailable", "finmind_http_error", "finmind_unavailable",
    "finmind_invalid_response", "finmind_data_unavailable", "empty_dataset",
    "invalid_dataset", "schema_mismatch", "institutional_data_unavailable", "data_unavailable",
    "institutional_dataset_empty", "institutional_dataset_ambiguous",
    "institutional_dataset_incomplete", "institutional_dataset_invalid", "institutional_schema_mismatch",
    "invalid_date_range", "internal_error", "snapshot_index_invalid",
    "snapshot_index_write_failed", "twse_market_breadth_http_error", "twse_market_breadth_unavailable",
    "twse_market_breadth_invalid_response", "twse_market_breadth_schema_mismatch",
    "twse_sector_total_return_empty", "twse_sector_total_return_schema_mismatch",
    "twse_sector_total_return_duplicate", "twse_sector_total_return_invalid",
    "finmind_government_bank_provider_error", "finmind_government_bank_row_invalid",
    "finmind_government_bank_duplicate", "finmind_government_bank_schema_mismatch",
    "securities_lending_store_invalid", "securities_lending_data_unavailable",
    "securities_lending_projection_invalid", "market_evidence_unusable",
    "market_summary_date_invalid", "market_status_coverage_invalid",
    "resilient_calendar_unavailable", "resilient_product_invalid", "resilient_primary_incomplete",
    "resilient_prefix_incomplete", "resilient_backup_incomplete", "resilient_backup_conflict",
    "resilient_backup_invalid", "resilient_snapshot_date_invalid", "resilient_snapshot_duplicate",
    "resilient_snapshot_hash_mismatch", "resilient_snapshot_index_invalid", "resilient_snapshot_manifest_invalid",
    "resilient_snapshot_missing", "resilient_snapshot_path_invalid", "resilient_snapshot_row_invalid",
    "resilient_snapshot_writer_busy", "artifact_hash_mismatch", "artifact_missing", "market_manifest_invalid",
    "taifex_archive_invalid", "taifex_backup_contract_invalid", "taifex_contract_invalid",
    "taifex_csv_header_invalid", "taifex_csv_row_invalid", "taifex_date_invalid",
    "taifex_duplicate_identity", "taifex_endpoint_invalid", "taifex_http_error",
    "taifex_institutional_incomplete", "taifex_json_schema_invalid", "taifex_ohlc_invalid",
    "taifex_option_type_invalid", "taifex_product_invalid", "taifex_requested_date_unavailable",
    "taifex_response_invalid", "taifex_response_too_large", "taifex_schema_mismatch",
    "taifex_session_invalid", "taifex_unavailable", "taifex_value_invalid",
}
CASH_REASONS = {
    "manual_cash", "selector_unavailable", "market_data_unavailable",
    "no_proven_strategy", "manual_strategy_unavailable",
}


def valid_date(value: str) -> bool:
    try:
        return datetime.date.fromisoformat(value).isoformat() == value
    except (ValueError, TypeError):
        return False


def make_event(*, phase: str, stage: str, product: str, trading_date: str,
               requested_start: str, requested_end: str, status: str, exit_code: int,
               raw: str, source_mode: str = "current") -> dict | None:
    if (phase not in {"premarket", "intraday"} or stage not in STAGES or product not in PRODUCTS
            or not valid_date(trading_date) or not valid_date(requested_start)
            or not valid_date(requested_end) or requested_start > requested_end
            or status not in {"failed", "succeeded"} or type(exit_code) is not int
            or not 0 <= exit_code <= 255 or source_mode not in {"current", "historical-rehearsal"}):
        return None
    payload = {}
    if len(raw) > MAX_INPUT_BYTES:
        response_kind = "oversized_envelope"
    else:
        try:
            decoded = json.loads(raw)
            payload = decoded if isinstance(decoded, dict) else {}
            response_kind = "structured_success" if payload else "invalid_envelope"
        except (ValueError, TypeError):
            response_kind = "missing_envelope" if not raw.strip() else "invalid_envelope"
    error = payload.get("error")
    code = error.get("code") if isinstance(error, dict) else None
    if isinstance(error, dict):
        response_kind = "structured_error" if isinstance(code, str) and code in ERROR_CODES else "unrecognized_error_code"
    details = {
        "product": product, "requested_start": requested_start, "requested_end": requested_end,
        "tool_exit_code": exit_code, "response_kind": response_kind,
    }
    data=payload.get("data")
    if isinstance(data,dict):
        if isinstance(data.get("selected_provider"),str) and data["selected_provider"] in {"finmind","taifex"}:
            details["selected_provider"]=data["selected_provider"]
        if valid_date(data.get("required_date")):
            details["required_date"]=data["required_date"]
        if type(data.get("used_verified_cache")) is bool:
            details["used_verified_cache"]=data["used_verified_cache"]
        if isinstance(data.get("primary_error"),str) and data["primary_error"] in ERROR_CODES | {"primary_required_date_unavailable"}:
            details["primary_error"]=data["primary_error"]
    provider_details = error.get("details") if isinstance(error, dict) else None
    http_status = provider_details.get("http_status") if isinstance(provider_details, dict) else None
    if type(http_status) is int and 100 <= http_status <= 599:
        details["http_status"] = http_status
    for key in ("market_root_count", "market_file_count"):
        value = payload.get(key)
        if type(value) is int and 0 <= value <= 1_000_000:
            details[key] = value
    reason = payload.get("cash_only_reason")
    if isinstance(reason, str) and reason in CASH_REASONS:
        details["cash_only_reason"] = reason
    event = {
        "wrapper_log_schema_version": 1, "event_type": "agent_paper_market_input_stage",
        "batch_id": "agent-paper-market-" + uuid.uuid4().hex,
        "component": phase, "stage": "market_input." + stage, "status": status,
        "trading_date": trading_date, "occurred_at": datetime.datetime.now(datetime.timezone.utc)
            .replace(microsecond=0).isoformat().replace("+00:00", "Z"), "details": details,
    }
    if status == "failed":
        event["error_code"] = code if isinstance(code, str) and code in ERROR_CODES else "market_input_" + stage + "_failed"
    if source_mode == "historical-rehearsal":
        event["mode"], event["replay"] = "replay", True
    return event


def queue_event(event: dict, spool: Path) -> bool:
    # Use the uploader's existing lock and atomic batch format. A full or
    # unavailable diagnostic sink must never stop Market, Risk or Broker work.
    import fcntl
    pending = None
    try:
        if spool.is_symlink():
            return False
        spool.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (spool / "upload.lock").open("a+") as lock:
            deadline = time.monotonic() + 0.2
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        return False
                    time.sleep(0.01)
            files = list(spool.glob("*.json")) + list(spool.glob("*.pending"))
            if len(files) >= MAX_SPOOL_FILES or sum(path.stat().st_size for path in files) >= MAX_SPOOL_BYTES:
                return False
            batch = [{"timestamp": int(time.time() * 1000),
                      "message": json.dumps(event, separators=(",", ":"))}]
            raw = json.dumps(batch, separators=(",", ":")).encode("utf-8")
            target = spool / (event["batch_id"] + ".json")
            pending = spool / (event["batch_id"] + ".pending")
            with pending.open("xb") as output:
                os.chmod(pending, 0o600)
                output.write(raw)
                output.flush()
                os.fsync(output.fileno())
            os.replace(pending, target)
            return True
    except OSError:
        if pending is not None:
            try:
                pending.unlink(missing_ok=True)
            except OSError:
                pass
        return False


def main() -> int:
    if sys.argv[1:] == ["record-control"]:
        return record_control(sys.stdin.read(4097))
    if len(sys.argv) != 10:
        return 1
    phase, stage, product, day, start, end, status, code, source_mode = sys.argv[1:]
    try:
        exit_code = int(code)
    except ValueError:
        return 1
    event = make_event(phase=phase, stage=stage, product=product, trading_date=day,
                       requested_start=start, requested_end=end, status=status, exit_code=exit_code,
                       source_mode=source_mode, raw=sys.stdin.read(MAX_INPUT_BYTES + 1))
    if event is None:
        return 1
    spool = Path(os.environ.get("AIQL_AGENT_PAPER_LOG_SPOOL_DIR", "/var/lib/aiql-host/agent-paper-log-spool"))
    return 0 if queue_event(event, spool) else 1


INSTALLED_UPLOADER = "/usr/local/bin/aiql-agent-paper-log-uploader"


def _sanitize_details():
    """The Host installs the uploader without a .py suffix next to this file."""
    try:
        from agent_paper_log_uploader import sanitize_details
        return sanitize_details
    except ImportError:
        import importlib.util
        from importlib.machinery import SourceFileLoader
        loader = SourceFileLoader("agent_paper_log_uploader", INSTALLED_UPLOADER)
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
        return module.sanitize_details


def _parse_occurred_at(text: str) -> datetime.datetime:
    """Go emits RFC 3339 with up to 9 fractional digits; Python 3.9 takes 6."""
    match = re.fullmatch(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})", text)
    if match is None:
        raise ValueError("occurred_at")
    fraction = "." + (match.group(2) or "")[:6].ljust(6, "0")
    zone = "+00:00" if match.group(3) == "Z" else match.group(3)
    return datetime.datetime.fromisoformat(match.group(1) + fraction + zone)


def record_control(raw: str) -> int:
    """Mechanical sink for a finite Go control failure; never provider text."""
    if not raw or len(raw.encode("utf-8")) > 4096:
        return 1
    try:
        sanitize_details = _sanitize_details()
        value = json.loads(raw)
        if not isinstance(value, dict) or value.get("status") != "failed":
            return 1
        for key in ("stage", "error_code"):
            if not isinstance(value.get(key), str) or re.fullmatch(r"[a-z][a-z0-9_.-]{0,127}", value[key]) is None:
                return 1
        at = _parse_occurred_at(value["occurred_at"])
        if at.tzinfo is None:
            return 1
        details = value.get("details", {})
        if not isinstance(details, dict):
            return 1
        fields = {key: details[key] for key in ("failure_stage", "failure_kind", "exception_type", "elapsed_ms", "provider_code", "tool_exit_code") if key in details}
        event = {"wrapper_log_schema_version": 1, "event_type": "agent_paper_portfolio_recovery",
                 "batch_id": "portfolio-recovery-" + uuid.uuid4().hex, "component": "portfolio-recovery",
                 "stage": value["stage"], "status": "failed", "error_code": value["error_code"],
                 "occurred_at": at.isoformat(), "details": sanitize_details(fields)}
    except (ImportError, OSError, SyntaxError, ValueError, KeyError, TypeError, AttributeError):
        return 1
    spool = Path(os.environ.get("AIQL_AGENT_PAPER_LOG_SPOOL_DIR", "/var/lib/aiql-host/agent-paper-log-spool"))
    return 0 if queue_event(event, spool) else 1


if __name__ == "__main__":
    raise SystemExit(main())
