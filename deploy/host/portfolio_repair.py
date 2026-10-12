"""Paired, paused repair of one already-filled Portfolio day order."""
from __future__ import annotations

import base64
import contextlib
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import uuid

REF = re.compile(r"workspace/automation/runtime-control/(contexts|rosters|releases|experimental-paper-entries)/[A-Za-z0-9._-]+\.(json|yaml)")
IDENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
SHA = re.compile(r"[a-f0-9]{64}")
IMAGE = re.compile(r"[0-9]{12}\.dkr\.ecr\.[a-z0-9-]+\.amazonaws\.com/[a-z0-9._/-]+@sha256:[a-f0-9]{64}")
BINDING = ("release_id", "context_sha256", "program_sha256", "image_digest")
REVIEW = "aiql-daily-review.timer"


class RepairError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def require(condition, code):
    if not condition:
        raise RepairError(code)


def raw_file(path, maximum=4*1024*1024):
    require(not path.is_symlink() and path.is_file() and path.stat().st_size <= maximum, "repair_file_invalid")
    return path.read_bytes()


def encoded(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def write(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    require(not path.is_symlink(), "repair_file_invalid")
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".pending")
    try:
        with temporary.open("xb") as stream:
            os.chmod(temporary, 0o600)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def request(value, now):
    try:
        require(isinstance(value, str) and 1 <= len(value) <= 8192 and re.fullmatch(r"[A-Za-z0-9_-]+", value), "repair_request_invalid")
        body = json.loads(base64.urlsafe_b64decode(value + "="*((-len(value)) % 4)))
        keys = {"portfolio_recovery_schema_version", "mode", *BINDING, "target_release_id", "target_image_digest", "client_order_id", "issued_at", "expires_at"}
        require(isinstance(body, dict) and set(body) == keys and type(body["portfolio_recovery_schema_version"]) is int and body["portfolio_recovery_schema_version"] == 1 and body["mode"] == "repair", "repair_request_invalid")
        issued, expiry = (dt.datetime.fromisoformat(body[key]) for key in ("issued_at", "expires_at"))
        require(issued.tzinfo is not None and expiry.tzinfo is not None and issued <= now < expiry and dt.timedelta(0) < expiry-issued <= dt.timedelta(minutes=10), "repair_request_expired")
        require(all(isinstance(body[key], str) and IDENT.fullmatch(body[key]) for key in ("release_id", "target_release_id")) and body["release_id"] != body["target_release_id"], "repair_request_invalid")
        require(all(isinstance(body[key], str) and SHA.fullmatch(body[key]) for key in ("context_sha256", "program_sha256")), "repair_request_invalid")
        require(all(isinstance(body[key], str) and IMAGE.fullmatch(body[key]) for key in ("image_digest", "target_image_digest")) and body["image_digest"] != body["target_image_digest"], "repair_request_invalid")
        require(body["image_digest"].split("@")[0] == body["target_image_digest"].split("@")[0], "repair_image_repository_changed")
        require(body["client_order_id"] == "agent-paper-" + now.strftime("%Y%m%d") + "-day-entry", "repair_order_scope_invalid")
        return body
    except (ValueError, TypeError, KeyError):
        raise RepairError("repair_request_invalid") from None


def stable_request(body):
    return {key: value for key, value in body.items() if key not in {"issued_at", "expires_at"}}


def without(value, *keys):
    return {key: item for key, item in value.items() if key not in keys}


def reference(root, ref, candidate=False):
    require(isinstance(ref, dict) and isinstance(ref.get("path"), str) and REF.fullmatch(ref["path"]) and isinstance(ref.get("sha256"), str) and SHA.fullmatch(ref["sha256"]), "repair_reference_invalid")
    relative = ref["path"].removeprefix("workspace/automation/runtime-control/")
    path = root / ("runtime-control/" + relative if candidate else ref["path"])
    require(not any(parent.is_symlink() for parent in path.parents if parent != root and root in parent.parents), "repair_reference_invalid")
    raw = raw_file(path)
    require(hashlib.sha256(raw).hexdigest() == ref["sha256"], "repair_reference_changed")
    return json.loads(raw), raw


def plan(c, body, source_context_raw=None):
    directory = c.root / "daily-candidates" / body["target_release_id"]
    require(not directory.is_symlink(), "repair_candidate_invalid")
    raw = raw_file(directory / "prepared.json")
    metadata = json.loads(raw)
    require(metadata.get("portfolio_candidate_schema_version") == 2 and metadata.get("release_id") == body["target_release_id"] and metadata.get("image_digest") == body["target_image_digest"], "repair_candidate_binding_invalid")
    artifacts = metadata.get("artifacts")
    require(isinstance(artifacts, list) and 1 <= len(artifacts) <= 32 and len({item["path"] for item in artifacts}) == len(artifacts), "repair_artifacts_invalid")
    by_path = {ref["path"]: ref for ref in artifacts}
    for ref in artifacts:
        reference(directory, ref, True)
    require(metadata["entry_path"] in by_path and metadata["manifest_path"] in by_path, "repair_artifacts_invalid")
    entry, _ = reference(directory, by_path[metadata["entry_path"]], True)
    reference(directory, by_path[metadata["manifest_path"]], True)
    source_context = json.loads(source_context_raw if source_context_raw is not None else raw_file(c.context))
    source_program = json.loads(raw_file(c.paper / ("workspace/automation/runtime-control/contexts/" + body["release_id"] + "-portfolio-program.json")))
    context, context_raw = reference(directory, metadata["context_reference"], True)
    program, _ = reference(directory, metadata["portfolio_program_reference"], True)
    require(program == metadata["portfolio_program"], "repair_candidate_binding_invalid")
    require(without(context, "operational_release_id", "exact_image_digest", "roster_reference") == without(source_context, "operational_release_id", "exact_image_digest", "roster_reference"), "repair_daily_scope_changed")
    require(without(program, "operational_release_id", "exact_image_digest", "strategy_contexts") == without(source_program, "operational_release_id", "exact_image_digest", "strategy_contexts"), "repair_program_scope_changed")
    require(context["operational_release_id"] == program["operational_release_id"] == body["target_release_id"] and context["exact_image_digest"] == program["exact_image_digest"] == body["target_image_digest"], "repair_candidate_binding_invalid")
    def strategies(root, value, candidate):
        rows = {}
        for ref in value["strategy_contexts"]:
            row, _ = reference(root, ref, candidate)
            key = (row.get("strategy_id"), row.get("strategy_version"))
            require(key not in rows, "repair_strategy_scope_changed")
            rows[key] = without(row, "operational_release_id")
        return rows
    require(strategies(c.paper, source_program, False) == strategies(directory, program, True), "repair_strategy_scope_changed")
    old_roster, _ = reference(c.paper, source_context["roster_reference"])
    new_roster, _ = reference(directory, context["roster_reference"], True)
    require(old_roster == new_roster, "repair_roster_scope_changed")
    old_entry = json.loads(raw_file(c.paper / ("workspace/automation/runtime-control/experimental-paper-entries/" + body["release_id"] + ".json")))
    require(entry["authority"] == old_entry["authority"], "repair_authority_changed")
    selector = c.root / "paper-selector/current.json"
    require(metadata["selector"]["sha256"] == hashlib.sha256(raw_file(selector)).hexdigest(), "repair_selector_changed")
    require(all(ref in artifacts for ref in (metadata["context_reference"], metadata["portfolio_program_reference"])), "repair_artifacts_invalid")
    return {"metadata": metadata, "metadata_sha256": hashlib.sha256(raw).hexdigest(), "directory": directory,
            "context_raw": context_raw, "program_sha256": metadata["portfolio_program_reference"]["sha256"]}


def ledger(c):
    path = c.paper / "runtime/runtime.sqlite3"
    require(not path.is_symlink(), "repair_ledger_invalid")
    with contextlib.closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as database:
        row = database.execute("SELECT payload_json FROM runtime_events WHERE event_type='paper.portfolio_ledger' AND schedule_id='tmf-paper-portfolio' ORDER BY event_sequence DESC LIMIT 1").fetchone()
    require(row is not None and len(row[0]) <= 256*1024, "repair_ledger_invalid")
    value = json.loads(row[0])
    require(value.get("portfolio_ledger_schema_version") == 1, "repair_ledger_invalid")
    return value["ledger"]


def initial_order(c, body, status):
    current = ledger(c)
    pending = current.get("pending_order_intent") or {}
    require(status.get("pending_order") is True and status.get("day_lane_flat") is True and status.get("multi_day_held") is False and current.get("revision") == status.get("revision"), "repair_ledger_not_pending_entry")
    require(pending.get("client_order_id") == body["client_order_id"] and pending.get("position_effect") == "Open" and pending.get("lane") == "day" and pending.get("opening", {}).get("Contracts") == 1 and not current["state"].get("positions"), "repair_order_scope_invalid")
    authorization = c.paper / "workspace/execution/authorizations" / (body["client_order_id"] + ".json")
    require(hashlib.sha256(raw_file(authorization)).hexdigest() == pending.get("authorization_sha256"), "repair_authorization_changed")
    result = c.command(["docker", "exec", "aiql-operational", "/opt/aiql/bin/entrypoint", "quant-host-tool", "broker", "execution-reconcile", "--context", "/opt/aiql/workspace/automation/agent-paper-broker-context.json", "--client-order-id", body["client_order_id"], "--refresh", "--format", "json"], json_result=True, code="repair_existing_order_unverified")
    data = result.get("data", {})
    require(result.get("schema_version") == "1" and result.get("tool") == "broker" and result.get("command") == "execution-reconcile" and result.get("status") == "ok" and data.get("mode") == "simulation" and data.get("client_order_id") == body["client_order_id"] and data.get("matched") is True and data.get("external_state_verified") is True and data.get("state") == "filled" and data.get("production_accessed") is False, "repair_existing_order_unverified")
    snapshot = c.snapshot()
    require(snapshot["current_total_contracts"] == snapshot["position_count"] == 1 and snapshot["active_order_count"] == snapshot["unknown_order_count"] == 0, "repair_existing_position_unverified")
    return {"pending_sha256": hashlib.sha256(encoded(pending)).hexdigest(),
            "entry_order_id": body["client_order_id"], "entry_cycle_id": pending["cycle_id"], "owner_task_id": pending["task_id"],
            "rule_sha256": pending["rule_sha256"], "stop_price_points": pending["stop_price_points"], "costs_twd": pending["costs_twd"],
            "risk": {key: pending["opening"][key] for key in ("PositionID", "Lane", "StrategyID", "StrategyVersion", "ContractID", "Side", "Contracts", "PlannedLossTWD")}}


def order_scope(current, identity):
    positions = current["state"].get("positions") or []
    pending = current.get("pending_order_intent")
    require(isinstance(positions, list) and len(positions) <= 1, "repair_order_scope_changed")
    if pending and pending.get("position_effect") == "Open":
        require(not positions and hashlib.sha256(encoded(pending)).hexdigest() == identity["pending_sha256"], "repair_order_scope_changed")
        return
    if not positions:
        require(pending is None, "repair_order_scope_changed")
        return
    held = positions[0]
    require(all(held.get(key) == identity[key] for key in ("entry_order_id", "entry_cycle_id", "owner_task_id", "rule_sha256", "stop_price_points", "costs_twd")) and all(held.get("risk", {}).get(key) == value for key, value in identity["risk"].items()), "repair_order_scope_changed")
    if pending:
        require(pending.get("position_effect") == "Close" and pending.get("client_order_id") == identity["entry_order_id"].removesuffix("-entry")+"-exit" and pending.get("lane") == "day" and pending.get("task_id") == identity["owner_task_id"] and pending.get("cycle_id") == identity["entry_cycle_id"], "repair_order_scope_changed")


def gate_stamp(c):
    value = c.gate_observation()
    require(value is not None, "repair_safety_gate_required")
    return [item.hex() if isinstance(item, bytes) else item for item in value]


def runtime(c, group, action, *arguments, json_result=True):
    return c.command(["docker", "exec", "aiql-operational", "/opt/aiql/bin/entrypoint", "quant-cloud-runtime", group, action,
                      "--environment", "paper", "--repository-root", "/opt/aiql", "--db", "/var/lib/aiql/runtime.sqlite3", *arguments],
                     json_result=json_result, code="repair_" + action.replace("-", "_") + "_failed")


def admit(c, selected, guard):
    meta, directory = selected["metadata"], selected["directory"]
    for ref in meta["artifacts"]:
        _, raw = reference(directory, ref, True)
        target = c.paper / ref["path"]
        if target.exists():
            require(raw_file(target) == raw, "repair_immutable_artifact_conflict")
        else:
            write(target, raw)
            c.share_file(target)
    temporary = c.paper / "runtime/agent-paper-control-context.pending.json"
    if temporary.exists():
        require(raw_file(temporary) == selected["context_raw"], "repair_context_collision")
    else:
        write(temporary, selected["context_raw"])
        c.share_file(temporary)
    context = "/var/lib/aiql/" + temporary.name
    def ops(*args):
        return c.command(["docker", "exec", "aiql-operational", "/opt/venv/bin/python", "-B", "/opt/aiql/tools/ops/bin/ops.py", "--db", "/var/lib/aiql/runtime.sqlite3", *args], json_result=True, code="repair_admission_failed")
    try:
        ops("release", "create", "--manifest", meta["manifest_path"])
        runtime(c, "paper-day", "rehearse-control", "--task-context", context)
        ops("release", "activate-experimental-paper", "--release-id", meta["release_id"], "--entry", meta["entry_path"], "--task-context", context)
        with c.locks(c.host / "agent-paper-safety.lock", 7):
            guard()
            runtime(c, "paper-day", "activate", "--task-context", context, "--install-context", "/var/lib/aiql/agent-paper-runtime-context.json")
    finally:
        temporary.unlink(missing_ok=True)


def repair(c, encoded_request, error_type):
    try:
        return execute(c, encoded_request)
    except RepairError as error:
        raise error_type(error.code) from None
    except (ValueError, TypeError, KeyError, OSError, sqlite3.Error):
        raise error_type("repair_evidence_invalid") from None


def execute(c, encoded_request):
    body = request(encoded_request, c.now())
    pending_path = c.host / "portfolio-repair.pending.json"
    with contextlib.ExitStack() as locks:
        for name, inherited in (("control.lock", 9), ("portfolio-runtime.lock", None)):
            fd = locks.enter_context(c.locks(c.host / name, inherited))
            if type(fd) is int:
                c.inherited_fds.append(fd)
                if name == "control.lock" and fd != 9:
                    try:
                        os.fstat(9)
                    except OSError:
                        os.dup2(fd, 9)
                        c.inherited_fds.append(9)
                        locks.callback(os.close, 9)
                    else:
                        raise RepairError("repair_control_descriptor_busy")
        c.paused()
        services = c.service_state()
        current_gate = gate_stamp(c)
        require(not (c.host / "paper-switch.pending.json").exists(), "repair_other_operation_pending")
        if pending_path.exists():
            saved = json.loads(raw_file(pending_path))
            require(saved.get("schema") == 1 and saved.get("phase") in {"prepared", "image_started", "paired", "safety_started"} and saved.get("request") == stable_request(body) and saved.get("gate") == current_gate, "repair_pending_binding_changed")
            require(not saved.get("release_terminal_unknown"), "repair_release_terminal_unknown")
            # Validate the original immutable inputs even after the active pair changes.
            source_context = base64.b64decode(saved["context"])
            selected = plan(c, body, source_context)
            require(selected["metadata_sha256"] == saved["metadata_sha256"], "repair_candidate_binding_invalid")
        else:
            before, status = c.bindings()
            control_context = c.paper / "runtime/agent-paper-control-context.pending.json"
            require(not control_context.exists() and not control_context.is_symlink(), "repair_control_context_busy")
            require(all(before[key] == body[key] for key in BINDING), "repair_source_binding_changed")
            selected = plan(c, body)
            identity = initial_order(c, body, status)
            c.same(before, c.bindings()[0])
            require(c.service_state() == services and gate_stamp(c) == current_gate, "repair_state_changed")
            review = c.units([REVIEW])[REVIEW]
            require((review.get("UnitFileState"), review.get("ActiveState")) in {("enabled", "active"), ("disabled", "inactive")}, "repair_review_state_invalid")
            saved = {"schema": 1, "request": stable_request(body), "metadata_sha256": selected["metadata_sha256"],
                     "context": base64.b64encode(raw_file(c.context)).decode(), "gate": current_gate, "phase": "prepared",
                     "ledger_sha256": hashlib.sha256(encoded(ledger(c))).hexdigest(),
                     "entry_identity": identity,
                     "review_enabled": review["UnitFileState"] == "enabled"}
            write(pending_path, encoded(saved))
        def guard():
            c.paused()
            require(c.service_state() == services and gate_stamp(c) == saved["gate"], "repair_state_changed")
            request(encoded_request, c.now())
        def phase(name):
            saved["phase"] = name
            write(pending_path, encoded(saved))
        try:
            c.command(["systemctl", "disable", "--now", REVIEW], timeout=10)
            review_service = c.units(["aiql-daily-review.service"])["aiql-daily-review.service"]
            require(review_service.get("ActiveState") in {"inactive", "failed"} and review_service.get("Job", "") in {"", "0"}, "repair_review_busy")
            if saved["phase"] in {"prepared", "image_started"}:
                guard()
                phase("image_started")
                image = (c.root / "deployments/paper.current").read_text().strip()
                require(image in {body["image_digest"], body["target_image_digest"]}, "repair_image_changed")
                if image != body["target_image_digest"]:
                    c.command(["/usr/local/bin/aiql-host", "release", body["target_image_digest"]], timeout=600, code="repair_release_terminal_unknown")
                require(not c.context.is_symlink(), "repair_active_context_changed")
                active_context = raw_file(c.context) if c.context.exists() else None
                require(active_context is None or active_context in (base64.b64decode(saved["context"]), selected["context_raw"]), "repair_active_context_changed")
                if active_context != selected["context_raw"]:
                    admit(c, selected, guard)
                phase("paired")
            binding, _ = c.bindings()
            require(binding["release_id"] == body["target_release_id"] and binding["image_digest"] == body["target_image_digest"] and binding["program_sha256"] == selected["program_sha256"] and binding["context_sha256"] == hashlib.sha256(selected["context_raw"]).hexdigest(), "repair_target_binding_invalid")
            guard()
            phase("safety_started")
            # Reuse the fixed exit path: reconcile the existing fill, then close
            # its day lane. Never call open, open-daily, or replay a new entry.
            with c.locks(c.host / "agent-paper-safety.lock", 7):
                guard()
                order_scope(ledger(c), saved["entry_identity"])
                day = body["client_order_id"][12:20]
                day = day[:4] + "-" + day[4:6] + "-" + day[6:]
                closed = c.runtime("close-day", "--session", "day", "--trading-date", day, "--close-reason", "safety_flatten", code="repair_safe_close_failed")
                require(closed.get("status") == "day_lane_flat" and closed.get("simulation") is True and closed.get("live_effect") == "none", "repair_close_terminal_invalid")
                c.flat(closed)
                reconciled = c.runtime("reconcile", "--session", "day", "--trading-date", day, code="repair_reconcile_failed")
                require(reconciled.get("status") == "reconciled" and reconciled.get("simulation") is True and reconciled.get("live_effect") == "none", "repair_reconcile_terminal_invalid")
                c.flat(reconciled)
            snapshot = c.snapshot()
            require(snapshot["safe_for_resume"], "repair_final_broker_not_flat")
            after, status = c.bindings()
            c.same(binding, after)
            c.flat(status)
            guard()
            if saved["review_enabled"]:
                c.command(["systemctl", "enable", "--now", REVIEW], timeout=10)
            pending_path.unlink()
            return {"status": "portfolio_repaired_paused", **{key: after[key] for key in BINDING}, **snapshot,
                    "gate_present": True, "safe_for_resume": False, "reconciled": True, "timers_enabled_active": False,
                    "missed_entries_replayed": False, "simulation": True, "live_effect": "none"}
        except BaseException as failure:
            # A submitted close must remain on the capable matched version.
            # Unknown release termination is left as a resumable transition.
            if saved["phase"] == "prepared":
                if saved["review_enabled"]:
                    c.command(["systemctl", "enable", "--now", REVIEW], timeout=10)
                pending_path.unlink(missing_ok=True)
            elif saved["phase"] == "image_started" and getattr(failure, "code", "") == "repair_release_terminal_unknown":
                saved["release_terminal_unknown"] = True
                write(pending_path, encoded(saved))
            elif saved["phase"] == "image_started" and getattr(failure, "code", "") not in {"repair_active_context_changed", "repair_state_changed"}:
                # Roll back only a proven unchanged order ledger and idle services;
                # otherwise retain the transition marker for exact-pair recovery.
                try:
                    require(c.service_state() == services and gate_stamp(c) == saved["gate"] and hashlib.sha256(encoded(ledger(c))).hexdigest() == saved["ledger_sha256"], "repair_rollback_state_changed")
                    c.command(["/usr/local/bin/aiql-host", "release", body["image_digest"]], timeout=600, code="repair_rollback_failed")
                    write(c.context, base64.b64decode(saved["context"]))
                    c.share_file(c.context)
                    original, _ = c.bindings()
                    require(all(original[key] == body[key] for key in BINDING), "repair_rollback_binding_invalid")
                    c.paused()
                    if saved["review_enabled"]:
                        c.command(["systemctl", "enable", "--now", REVIEW], timeout=10)
                    pending_path.unlink()
                except Exception:
                    pass
            raise
