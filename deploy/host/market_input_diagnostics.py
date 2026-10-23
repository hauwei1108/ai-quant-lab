#!/usr/bin/python3
"""Record bounded Host diagnostics without raw Tool output.

Trading and accepted Decision evidence remain in canonical Runtime SQLite. This
passive Host projection never stores raw Tool output or changes a result. A
failed night stage of the current Paper day is recorded in the Runtime
operation log through the Paper container (``record-night-diagnostic``); every
event, recorded there or not, goes to the journal through systemd-cat (and to
stderr for whoever runs this by hand). Nothing here holds a trading lock or
talks to a provider.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import subprocess
import sys
import uuid

MAX_INPUT_BYTES = 16 * 1024
JOURNAL_PREFIX = "aiql-diagnostic "
JOURNAL_TAG = "aiql-diagnostic"
JOURNAL_TIMEOUT_SECONDS = 2
RUNTIME_RECORD_TIMEOUT_SECONDS = 5
CONTAINER_NAME = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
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
# The night stage contract mirrors cmd/quant-cloud-runtime/night_diagnostic.go,
# which validates every field again before it records the event once.
NIGHT_STAGES = {
    "night_reconcile", "night_instrument", "night_contracts", "night_session_evidence", "night_signal",
    "night_validation", "night_cash", "night_input_rehearsal", "night_review_observation",
}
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
NIGHT_FAILURE_STAGES = {"contract_lookup", "contract_metadata", "kbars_request", "kbars_validation", "session_deadline"}
NIGHT_EXCEPTION_TYPES = {
    "TimeoutError", "ConnectionError", "ShioajiConnectionError", "ConnectionResetError", "ConnectionAbortedError",
    "BrokenPipeError", "OSError", "TypeError", "ValueError", "KeyError", "IndexError", "AttributeError",
    "RuntimeError", "OverflowError", "OtherError",
}
NIGHT_COVERAGE_MODES = (
    "unix_epoch", "taipei_wall_clock_epoch_repaired", "iso_or_datetime",
    "unix_epoch_bar_end", "taipei_wall_clock_epoch_repaired_bar_end", "iso_or_datetime_bar_end",
)


def valid_date(value) -> bool:
    try:
        return datetime.date.fromisoformat(value).isoformat() == value
    except (ValueError, TypeError):
        return False


def now_text() -> str:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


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
    data = payload.get("data")
    if isinstance(data, dict):
        if isinstance(data.get("selected_provider"), str) and data["selected_provider"] in {"finmind", "taifex"}:
            details["selected_provider"] = data["selected_provider"]
        if valid_date(data.get("required_date")):
            details["required_date"] = data["required_date"]
        if type(data.get("used_verified_cache")) is bool:
            details["used_verified_cache"] = data["used_verified_cache"]
        if isinstance(data.get("primary_error"), str) and data["primary_error"] in ERROR_CODES | {"primary_required_date_unavailable"}:
            details["primary_error"] = data["primary_error"]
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
        "trading_date": trading_date, "occurred_at": now_text(), "details": details,
    }
    if status == "failed":
        event["error_code"] = code if isinstance(code, str) and code in ERROR_CODES else "market_input_" + stage + "_failed"
    if source_mode == "historical-rehearsal":
        event["mode"], event["replay"] = "replay", True
    return event


def make_stage_event(stage: str, status: str, exchange_date: str, raw: str,
                     tool_exit_code: str = "", source_mode: str = "current") -> dict | None:
    """Reduce a night stage result to the fixed fields of the Runtime contract."""
    if (stage not in NIGHT_STAGES or status not in {"failed", "succeeded"} or not valid_date(exchange_date)
            or source_mode not in {"current", "historical-rehearsal"}):
        return None
    if len(raw) > MAX_INPUT_BYTES:
        payload, response_kind = {}, "oversized_envelope"
    else:
        try:
            payload = json.loads(raw)
            response_kind = "not_applicable" if payload == {} else "structured_success"
        except (ValueError, TypeError):
            payload = {}
            response_kind = "missing_envelope" if not raw.strip() else "invalid_envelope"
    if not isinstance(payload, dict):
        payload = {}
    error = payload.get("error")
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
    event = {"wrapper_log_schema_version": 1, "event_type": "agent_paper_stage_result",
             "batch_id": "agent-paper-stage-" + uuid.uuid4().hex, "component": "portfolio-tick",
             "stage": stage, "status": status, "trading_date": exchange_date, "occurred_at": now_text()}
    if source_mode == "historical-rehearsal":
        event["mode"], event["replay"] = "replay", True
    if status != "failed":
        return event
    event["error_code"] = code
    safe = {"response_kind": response_kind}
    if isinstance(tool_exit_code, str) and tool_exit_code.isdecimal() and 0 <= int(tool_exit_code) <= 255:
        safe["tool_exit_code"] = int(tool_exit_code)
    diagnostic = nested_details if isinstance(error, dict) and code != error.get("code") and isinstance(nested_details, dict) else details
    if isinstance(diagnostic, dict):
        failure_stage, exception_type = diagnostic.get("failure_stage"), diagnostic.get("exception_type")
        if (isinstance(failure_stage, str) and failure_stage in NIGHT_FAILURE_STAGES
                and isinstance(exception_type, str) and exception_type in NIGHT_EXCEPTION_TYPES):
            safe.update(failure_stage=failure_stage, exception_type=exception_type)
    coverage = nested_details.get("candidate_coverage") if isinstance(nested_details, dict) else None
    safe_coverage = {}
    if isinstance(coverage, dict):
        for mode in NIGHT_COVERAGE_MODES:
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
        safe["candidate_coverage"] = safe_coverage
    event["details"] = safe
    return event


def record_in_runtime(event: dict) -> bool:
    """Write one failed current-day stage into the Runtime operation log.

    The container validates the contract again and records the event once; a
    receipt naming exactly this event is the only acceptance.
    """
    container = os.environ.get("AIQL_PAPER_CONTAINER", "aiql-operational")
    if not CONTAINER_NAME.fullmatch(container):
        return False
    command = ["docker", "exec", "-i", container, "/opt/aiql/bin/entrypoint", "quant-cloud-runtime",
               "paper-portfolio", "record-night-diagnostic", "--environment", "paper",
               "--operation-log-db", "/var/lib/aiql/operation-log.sqlite3"]
    try:
        completed = subprocess.run(command, input=json.dumps(event, separators=(",", ":")).encode("utf-8"),
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   timeout=RUNTIME_RECORD_TIMEOUT_SECONDS)
        if completed.returncode != 0:
            return False
        receipt = json.loads(completed.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    return (isinstance(receipt, dict) and receipt.get("status") == "diagnostic_recorded"
            and receipt.get("event_id") == event.get("batch_id"))


def journal_line(line: str) -> bool:
    """Hand one line to journald through systemd-cat and echo it on stderr.

    The caller's stderr is usually captured by the Go control plane, so stderr
    alone would lose the line; systemd-cat reaches the journal directly.
    """
    try:
        print(line, file=sys.stderr, flush=True)
    except OSError:
        pass
    try:
        completed = subprocess.run(["systemd-cat", "-t", JOURNAL_TAG, "-p", "warning"], input=(line + "\n").encode("utf-8"),
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=JOURNAL_TIMEOUT_SECONDS)
    except (OSError, subprocess.SubprocessError):
        return False
    return completed.returncode == 0


def record_event(event: dict, *, durable: bool) -> bool:
    """Keep the event in the journal and, when durable, in the Runtime operation log.

    Returns False when a durable event did not reach the operation log or the
    journal did not take the line; the journal line (when it was taken) says
    which with operation_log=recorded|unavailable|not_applicable.
    """
    recorded = record_in_runtime(event) if durable else None
    journal = dict(event)
    journal["operation_log"] = "not_applicable" if recorded is None else ("recorded" if recorded else "unavailable")
    journaled = journal_line(JOURNAL_PREFIX + json.dumps(journal, separators=(",", ":")))
    return recorded is not False and journaled


def main() -> int:
    if 5 <= len(sys.argv) <= 7 and sys.argv[1] == "stage":
        stage, status, exchange_date = sys.argv[2:5]
        tool_exit_code = sys.argv[5] if len(sys.argv) > 5 else ""
        source_mode = sys.argv[6] if len(sys.argv) > 6 else "current"
        event = make_stage_event(stage, status, exchange_date, sys.stdin.read(MAX_INPUT_BYTES + 1),
                                 tool_exit_code, source_mode)
        if event is None:
            return 1
        # Only a failed stage of the current Paper day is Runtime evidence;
        # rehearsals and successes stay in the journal.
        return 0 if record_event(event, durable=status == "failed" and source_mode == "current") else 1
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
    return 0 if record_event(event, durable=False) else 1


if __name__ == "__main__":
    raise SystemExit(main())
