#!/usr/bin/python3
"""Bounded observation and restoration of an already approved Portfolio Paper."""
from __future__ import annotations

import base64
import contextlib
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import time
import uuid

TAIPEI = dt.timezone(dt.timedelta(hours=8))
SHA = re.compile(r"^[a-f0-9]{64}$")
ID = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
IMAGE = re.compile(r"^[0-9]{12}\.dkr\.ecr\.[a-z0-9-]+\.amazonaws\.com/[a-z0-9._/-]+@sha256:[a-f0-9]{64}$")
PAPER = "aiql-operational"
PORTFOLIO_TIMERS = ["aiql-agent-paper-decision-premarket.timer", "aiql-agent-paper-decision-intraday.timer", "aiql-portfolio-paper-tick.timer"]
LEGACY_TIMERS = ["aiql-agent-paper-session.timer", "aiql-agent-paper-eod.timer"]
TRIAL_TIMERS = ["aiql-qualified-paper-trial-" + name + ".timer" for name in
                ("decision-premarket", "decision-intraday", "session", "eod")]
SERVICES = ["aiql-agent-paper-decision-premarket.service", "aiql-agent-paper-decision-intraday.service",
            "aiql-agent-paper-session.service", "aiql-agent-paper-eod.service", "aiql-agent-paper-failure-safety.service",
            "aiql-portfolio-paper-tick.service", "aiql-portfolio-paper-failure-safety.service"] + [
                name.removesuffix(".timer") + ".service" for name in TRIAL_TIMERS] + ["aiql-qualified-paper-trial-failure-safety.service"]
BROKER_CODES = {"sdk_unavailable", "secret_unavailable", "invalid_context", "context_required", "simulation_required",
                "simulation_account_unavailable", "simulation_snapshot_failed", "simulation_snapshot_invalid",
                "broker_snapshot_failed", "internal_error", "host_tool_timeout", "host_tool_failed", "host_tool_response_invalid",
                "broker_timeout", "broker_unreachable", "authentication_rejected", "access_restricted", "broker_service_error"}


def snapshot_failure_details(value):
    """Project only the Broker producer's finite, non-sensitive diagnostics."""
    if not isinstance(value, dict): return {}
    allowed = {
        "failure_stage": {"context", "session_login", "account", "orders_refresh", "orders_read", "orders_normalize",
                          "margin", "positions_read", "positions_normalize", "snapshot_build", "artifact_write"},
        "failure_kind": {"timeout", "connection", "authentication", "permission", "maintenance", "provider", "invalid_data", "local_io", "unknown"},
        "exception_type": {"CliError", "TimeoutError", "ConnectTimeout", "ReadTimeout", "ConnectionError", "PermissionError",
                           "FileNotFoundError", "OSError", "ValueError", "TypeError", "KeyError", "IndexError", "AttributeError",
                           "RuntimeError", "APIError", "OtherError", "ShioajiTimeoutError", "AuthError", "TokenError", "CaError",
                           "CaExpiredError", "CaPasswordError", "AccountNotSignError", "AccountNotProvideError", "SystemMaintenance",
                           "ServerError", "ValidationError", "BadRequestError", "ShioajiValueError", "ShioajiTypeError"},
    }
    result = {key: value[key] for key, values in allowed.items() if isinstance(value.get(key), str) and value[key] in values}
    elapsed = value.get("elapsed_ms")
    if type(elapsed) is int and 0 <= elapsed <= 150000: result["elapsed_ms"] = elapsed
    provider = value.get("provider_code")
    if type(provider) is int and provider in {400, 401, 422, 503}: result["provider_code"] = provider
    return result


class RecoveryError(Exception):
    def __init__(self, code, details=None):
        self.code = code
        self.details = snapshot_failure_details(details)
        super().__init__(code)


def digest(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 128 * 1024:
        raise RecoveryError("context_file_unavailable")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def position_observation(rows):
    """Expose only bounded, deidentified facts from the verified snapshot."""
    if not isinstance(rows, list) or len(rows) > 2:
        return None
    result = []
    for row in rows:
        if not isinstance(row, dict):
            return None
        code, direction = row.get("code"), row.get("direction")
        item = {"code": code if isinstance(code, str) and re.fullmatch(r"TMF(?:[0-9]{6}|[A-L][0-9])", code) else None,
                "direction": direction if direction in ("Buy", "Sell") else None}
        for key in ("quantity", "price", "last_price", "pnl"):
            value = row.get(key)
            item[key] = value if type(value) in (int, float) and abs(value) <= 1e12 and math.isfinite(value) else None
        result.append(item)
    return result


@contextlib.contextmanager
def hold_lock(path, inherited=None):
    import fcntl
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = None
    if inherited is not None:
        try:
            existing = os.fstat(inherited)
            actual = path.stat()
            if (existing.st_dev, existing.st_ino) == (actual.st_dev, actual.st_ino):
                fd = inherited
        except OSError:
            pass
    handle = None if fd is not None else path.open("a+")
    fd = fd if fd is not None else handle.fileno()
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RecoveryError("recovery_control_busy") from None
        yield fd
    finally:
        if handle is not None:
            handle.close()


def share_file(path):
    import grp
    os.chown(path, 10001, grp.getgrnam("aiql-runtime").gr_gid)
    os.chmod(path, 0o770 if path.is_dir() else 0o640)


def emit(stage, code, exit_code=1, details=None):
    try:
        from market_input_diagnostics import queue_event
        event = {"wrapper_log_schema_version": 1, "event_type": "agent_paper_portfolio_recovery",
                 "batch_id": "portfolio-recovery-" + uuid.uuid4().hex, "component": "portfolio-recovery",
                 "stage": stage, "status": "failed", "error_code": code,
                 "occurred_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                 "details": {"tool_exit_code": exit_code, **snapshot_failure_details(details)}}
        queue_event(event, Path("/var/lib/aiql-host/agent-paper-log-spool"))
    except Exception:
        pass


def runtime_error(stage, raw, exit_code):
    if stage not in {"poll-risk", "reconcile", "close-day", "close-session", "open", "open-daily"}: return
    code = "portfolio_" + stage.replace("-", "_") + "_failed"
    match = re.search(r"broker simulation-snapshot failed: ([a-z0-9_]+)", raw)
    if match and match.group(1) in BROKER_CODES: code = match.group(1)
    elif "host Broker Tool unavailable:" in raw: code = "host_broker_transport_error"
    elif "simulation snapshot artifact" in raw: code = "broker_snapshot_artifact_invalid"
    elif "simulation snapshot timestamp invalid" in raw: code = "broker_snapshot_timestamp_invalid"
    elif "portfolio order is pending" in raw: code = "portfolio_order_pending"
    emit("portfolio.runtime." + stage, code, exit_code)


def runtime_call(arguments, runner=subprocess.run):
    # Capture the channels separately in memory; warnings must not corrupt JSON stdout.
    if len(arguments) not in {4, 6}: return 1
    action, session, trading_date, program, *extra = arguments
    if action not in {"poll-risk", "reconcile", "close-day", "close-session"} or session not in {"day", "night"}: return 1
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", trading_date) or not re.fullmatch(
            r"/opt/aiql/workspace/automation/runtime-control/contexts/[A-Za-z0-9._-]{1,128}-portfolio-program\.json", program): return 1
    if extra and (action != "close-day" or extra[0] != "--close-reason" or not re.fullmatch(r"[a-z_]{1,64}", extra[1])): return 1
    command = ["docker", "exec", PAPER, "/opt/aiql/bin/entrypoint", "quant-cloud-runtime", "paper-portfolio", action,
               "--environment", "paper", "--repository-root", "/opt/aiql", "--db", "/var/lib/aiql/runtime.sqlite3",
               "--task-context", program, "--session", session, "--trading-date", trading_date, *extra]
    try:
        completed = runner(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError:
        emit("portfolio.runtime." + action, "portfolio_runtime_launch_failed")
        return 1
    if completed.returncode:
        runtime_error(action, completed.stderr[:16384] + completed.stdout[:16384], completed.returncode)
    else:
        sys.stdout.write(completed.stdout)
        sys.stderr.write(completed.stderr)
    return completed.returncode if completed.returncode >= 0 else 128 - completed.returncode


class PortfolioRecovery:
    def __init__(self, root=Path("/srv/aiql"), *, runner=None, now=None, locks=None, share_file=share_file, emit=emit):
        self.root = Path(root)
        self.paper = self.root / "paper"
        self.host = self.root / "host" if runner is not None else Path("/var/lib/aiql-host")
        self.context = self.paper / "runtime/agent-paper-runtime-context.json"
        self.broker_context = self.paper / "workspace/automation/agent-paper-broker-context.json"
        self.gate = self.host / "RECOVERY_REQUIRES_RECONCILIATION"
        self.runner = runner or subprocess.run
        self.now = now or (lambda: dt.datetime.now(TAIPEI))
        self.locks = locks or hold_lock
        self.share_file, self.emit = share_file, emit
        self.owned_gate = None
        self.inherited_fds = []

    def command(self, arguments, *, json_result=False, code="recovery_command_failed", timeout=170):
        try:
            completed = self.runner(arguments, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                    timeout=timeout, pass_fds=tuple(self.inherited_fds))
        except (OSError, subprocess.TimeoutExpired):
            raise RecoveryError(code) from None
        if completed.returncode:
            safe_code = None
            safe_details = {}
            try:
                payload = json.loads(completed.stdout.strip().splitlines()[-1])
                candidate = payload.get("error", {}).get("code")
                if candidate in BROKER_CODES: safe_code = candidate
                if (code == "broker_snapshot_failed" and payload.get("schema_version") == "1" and payload.get("tool") == "broker"
                        and payload.get("command") == "simulation-snapshot" and payload.get("status") == "error"):
                    safe_details = snapshot_failure_details(payload.get("error", {}).get("details"))
            except (ValueError, IndexError, AttributeError, TypeError): pass
            if safe_code is None:
                match = re.search(r"broker simulation-snapshot failed: ([a-z0-9_]+)", completed.stderr)
                if match and match.group(1) in BROKER_CODES: safe_code = match.group(1)
            if safe_details: self.emit(code, safe_code or code, completed.returncode, safe_details)
            else: self.emit(code, safe_code or code, completed.returncode)
            raise RecoveryError(safe_code or code, safe_details)
        output = completed.stdout.strip()
        if not json_result: return output
        try:
            return json.loads(output.splitlines()[-1])
        except (ValueError, IndexError):
            raise RecoveryError(code) from None

    def runtime(self, action, *arguments, code="portfolio_runtime_failed"):
        return self.command(["docker", "exec", PAPER, "/opt/aiql/bin/entrypoint", "quant-cloud-runtime", "paper-portfolio", action,
                             "--environment", "paper", "--repository-root", "/opt/aiql", "--db", "/var/lib/aiql/runtime.sqlite3",
                             "--task-context", self.program_container, *arguments], json_result=True, code=code)

    def units(self, names):
        output = self.command(["systemctl", "show", *names, "--property=Id,LoadState,UnitFileState,ActiveState,Job,InvocationID"], timeout=3)
        states = {}
        for block in output.strip().split("\n\n"):
            state = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
            states[state.get("Id")] = state
        if set(states) != set(names): raise RecoveryError("recovery_unit_state_invalid")
        return states

    def trial_absent(self):
        contexts = [self.paper / "runtime/qualified-single-day-paper-trial-runtime-context.json"]
        if self.runner is subprocess.run: contexts.append(Path("/var/lib/aiql/qualified-single-day-paper-trial-runtime-context.json"))
        if any(path.exists() or path.is_symlink() for path in contexts): raise RecoveryError("trial_context_present")

    def paused(self):
        self.trial_absent()
        for state in self.units(PORTFOLIO_TIMERS + LEGACY_TIMERS + TRIAL_TIMERS).values():
            if state.get("LoadState") != "loaded" or state.get("UnitFileState") != "disabled" or state.get("ActiveState") != "inactive":
                raise RecoveryError("portfolio_timers_not_paused")

    def service_state(self):
        states = self.units(SERVICES)
        for state in states.values():
            if state.get("LoadState") != "loaded" or state.get("ActiveState") not in {"inactive", "failed"} or state.get("Job", "") not in {"", "0"}:
                raise RecoveryError("portfolio_service_not_idle")
        return states

    def bindings(self):
        try:
            context_sha = digest(self.context)
            context = json.loads(self.context.read_text())
            release = context["operational_release_id"]
            if not ID.fullmatch(release) or context.get("daily_context_schema_version") != 1 or context.get("mode") != "paper" or context.get("status") != "active":
                raise RecoveryError("portfolio_context_invalid")
            not_before = dt.datetime.fromisoformat(context["not_before"])
            expires = dt.datetime.fromisoformat(context["expires_at"])
            if not_before.tzinfo is None or expires.tzinfo is None or not not_before <= self.now() < expires:
                raise RecoveryError("portfolio_context_expired")
            self.program_container = "/opt/aiql/workspace/automation/runtime-control/contexts/" + release + "-portfolio-program.json"
            program_path = self.paper / self.program_container.removeprefix("/opt/aiql/")
            program_file_sha = digest(program_path)
            image = (self.root / "deployments/paper.current").read_text().strip()
            if not IMAGE.fullmatch(image) or context.get("exact_image_digest") != image:
                raise RecoveryError("portfolio_image_invalid")
            observed = self.command(["docker", "inspect", "--format", "{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}|{{.Config.Image}}", PAPER], timeout=5)
            if observed != "running|healthy|" + image: raise RecoveryError("paper_not_healthy_exact_image")
            live = self.command(["docker", "inspect", "--format", "{{.State.Status}}", "aiql-live"], timeout=5)
            if live not in {"created", "exited"}: raise RecoveryError("live_not_stopped")
            if self.command(["systemctl", "is-active", "aiql-host-broker.service"], timeout=5) != "active": raise RecoveryError("broker_not_active")
            broker_release = self.command(["readlink", "-f", "/opt/aiql/host-broker/current"], timeout=5)
            if Path(broker_release).name != image.rsplit(":", 1)[1]: raise RecoveryError("broker_image_mismatch")
            self.command(["docker", "exec", PAPER, "test", "-S", "/run/aiql-broker/broker.sock"], timeout=5, code="broker_socket_unavailable")
            status = self.runtime("status", code="portfolio_program_invalid")
            if status.get("status") != "observed" or status.get("release_id") != release or not isinstance(status.get("program_sha256"), str) or not SHA.fullmatch(status["program_sha256"]) or status.get("simulation") is not True or status.get("live_effect") != "none":
                raise RecoveryError("portfolio_program_invalid")
            return {"release_id": release, "context_sha256": context_sha, "program_sha256": status["program_sha256"],
                    "program_file_sha256": program_file_sha, "image_digest": image,
                    "context_not_before": not_before.isoformat(), "context_expires_at": expires.isoformat(),
                    "broker_context_sha256": digest(self.broker_context) if self.broker_context.exists() else None}, status
        except (OSError, ValueError, KeyError, TypeError):
            raise RecoveryError("portfolio_context_unavailable") from None

    def request(self, encoded, mode, binding):
        try:
            if not 1 <= len(encoded) <= 8192 or not re.fullmatch(r"[A-Za-z0-9_-]+", encoded): raise ValueError()
            request = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
            keys = {"portfolio_recovery_schema_version", "mode", "release_id", "context_sha256", "program_sha256", "image_digest", "issued_at", "expires_at"}
            if not isinstance(request, dict) or set(request) != keys or type(request["portfolio_recovery_schema_version"]) is not int or request["portfolio_recovery_schema_version"] != 1 or request["mode"] != mode: raise ValueError()
            issued, expiry = dt.datetime.fromisoformat(request["issued_at"]), dt.datetime.fromisoformat(request["expires_at"])
            now = self.now()
            if issued.tzinfo is None or expiry.tzinfo is None or not issued <= now < expiry or not dt.timedelta(0) < expiry-issued <= dt.timedelta(minutes=10): raise ValueError()
            if any(request[key] != binding[key] for key in ("release_id", "context_sha256", "program_sha256", "image_digest")): raise ValueError()
            return request
        except (ValueError, TypeError, KeyError): raise RecoveryError("portfolio_recovery_request_invalid") from None

    def snapshot(self):
        nonce = os.urandom(12).hex()
        current = self.now()
        context_container = "/opt/aiql/workspace/automation/agent-paper-observation-" + nonce + ".json"
        output_container = "/opt/aiql/workspace/risk/snapshots/agent-paper-" + current.strftime("%Y%m%d") + "-observation-" + nonce + "-simulation-" + current.strftime("%Y%m%dT%H%M%S.%f") + ".json"
        context_path = self.paper / context_container.removeprefix("/opt/aiql/")
        output_path = self.paper / output_container.removeprefix("/opt/aiql/")
        created_context = False
        output_owned = False
        try:
            for parent in (context_path.parent, output_path.parent):
                if not parent.exists():
                    parent.mkdir(parents=True)
                    self.share_file(parent)
                if parent.is_symlink() or not parent.is_dir(): raise RecoveryError("observation_path_invalid")
            if output_path.exists() or output_path.is_symlink(): raise RecoveryError("observation_path_collision")
            output_owned = True
            with context_path.open("x") as out:
                created_context = True
                json.dump({"task_id": "agent-paper-recovery-status", "mode": "simulation", "status": "active", "test_only": True,
                           "products": ["TMF"], "trading": False, "execution_authorization_ttl_minutes": 15}, out)
            self.share_file(context_path)
            envelope = self.command(["docker", "exec", PAPER, "/opt/aiql/bin/entrypoint", "quant-host-tool", "broker", "simulation-snapshot",
                "--context", context_container, "--output", output_container, "--check-orders", "--format", "json"], json_result=True, code="broker_snapshot_failed")
            data = envelope.get("data", {})
            if envelope.get("status") == "error":
                error = envelope.get("error", {})
                if isinstance(error, dict) and error.get("code") in BROKER_CODES: raise RecoveryError(error["code"])
            if envelope.get("schema_version") != "1" or envelope.get("tool") != "broker" or envelope.get("command") != "simulation-snapshot" or envelope.get("status") != "ok": raise RecoveryError("broker_envelope_invalid")
            if data.get("artifact") not in {str(output_path), str(output_path.resolve()), output_container} or data.get("sha256") != digest(output_path): raise RecoveryError("broker_artifact_mismatch")
            snapshot = json.loads(output_path.read_text())
            if snapshot.get("verified") is not True or snapshot.get("source_tool") != "broker" or snapshot.get("schema_version") != 1 or snapshot.get("test_fixture") is not False or snapshot.get("environment") != "simulation": raise RecoveryError("broker_snapshot_invalid")
            for source in (data, snapshot):
                if source.get("simulation") is not True or source.get("production_accessed") is not False or source.get("identifiers_redacted") is not True or source.get("orders_verified") is not True: raise RecoveryError("broker_snapshot_isolation_unknown")
            fields = ("current_total_contracts", "position_count", "order_count", "active_order_count", "unknown_order_count")
            if any(type(data.get(key)) is not int or data[key] < 0 or data[key] != snapshot.get(key) for key in fields): raise RecoveryError("broker_snapshot_counts_invalid")
            if snapshot.get("position_count") == 0 and snapshot.get("positions") != []: raise RecoveryError("broker_snapshot_positions_invalid")
            as_of = dt.datetime.fromisoformat(data["as_of"])
            if as_of.tzinfo is None or snapshot.get("as_of") != data["as_of"] or not dt.timedelta(seconds=-2) <= self.now()-as_of <= dt.timedelta(seconds=90): raise RecoveryError("broker_snapshot_not_fresh")
            counts = {key: data[key] for key in fields}
            return {**counts, "orders_verified": True, "as_of": data["as_of"],
                    "position_observation": position_observation(snapshot.get("positions")),
                    "safe_for_resume": all(counts[key] == 0 for key in fields if key != "order_count")}
        except (OSError, ValueError, KeyError, TypeError): raise RecoveryError("broker_snapshot_invalid") from None
        finally:
            for path in ([context_path] if created_context else []) + ([output_path] if created_context and output_owned else []):
                try: path.unlink(missing_ok=True)
                except OSError: pass

    def flat(self, status):
        if status.get("pending_order") is not False or status.get("day_lane_flat") is not True or status.get("multi_day_held") is not False: raise RecoveryError("portfolio_ledger_not_flat")

    def same(self, before, after):
        if before != after: raise RecoveryError("portfolio_binding_changed")

    def gate_matches(self, intent):
        try:
            raw = self.gate.read_bytes()
            return not self.gate.is_symlink() and json.loads(raw) == intent and self.gate.stat().st_mtime_ns == intent["owned_stamp_ns"]
        except (OSError, ValueError): return False

    def gate_observation(self):
        """Compare a bounded safety marker without interpreting or changing it."""
        def identity(value):
            return (value.st_dev, value.st_ino, value.st_mtime_ns, value.st_ctime_ns, value.st_size)
        try:
            before = self.gate.lstat()
        except FileNotFoundError:
            return None
        except OSError:
            raise RecoveryError("safety_gate_unreadable") from None
        try:
            if not stat.S_ISREG(before.st_mode) or before.st_size > 4096:
                raise RecoveryError("safety_gate_unreadable")
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            with os.fdopen(os.open(self.gate, flags), "rb") as stream:
                opened = os.fstat(stream.fileno())
                if not stat.S_ISREG(opened.st_mode) or (before.st_dev, before.st_ino) != (opened.st_dev, opened.st_ino):
                    raise RecoveryError("safety_gate_changed")
                raw = stream.read(4097)
                after = os.fstat(stream.fileno())
            if len(raw) > 4096 or identity(opened) != identity(after) or identity(before) != identity(self.gate.lstat()):
                raise RecoveryError("safety_gate_changed")
            return (*identity(before), hashlib.sha256(raw).digest())
        except OSError:
            raise RecoveryError("safety_gate_changed") from None

    def create_gate(self, binding):
        self.host.mkdir(parents=True, exist_ok=True)
        intent = {"purpose": "portfolio_resume_intent", "nonce": uuid.uuid4().hex, "owned_stamp_ns": time.time_ns(),
                  **{key: binding[key] for key in ("release_id", "context_sha256", "program_sha256", "image_digest")}}
        temporary = self.host / ("portfolio-resume-" + intent["nonce"] + ".pending")
        try:
            with temporary.open("x") as out:
                os.chmod(temporary, 0o600)
                json.dump(intent, out, separators=(",", ":"))
                out.flush(); os.fsync(out.fileno())
            os.utime(temporary, ns=(intent["owned_stamp_ns"], intent["owned_stamp_ns"]))
            os.link(temporary, self.gate)
            self.owned_gate = intent
        except OSError: raise RecoveryError("recovery_gate_present") from None
        finally: temporary.unlink(missing_ok=True)

    def existing_intent(self, binding):
        if not self.gate.exists() and not self.gate.is_symlink(): return None
        try:
            if self.gate.is_symlink() or self.gate.stat().st_size > 4096: raise ValueError()
            intent = json.loads(self.gate.read_text())
            expected = {"purpose", "nonce", "owned_stamp_ns", "release_id", "context_sha256", "program_sha256", "image_digest"}
            if set(intent) != expected or intent["purpose"] != "portfolio_resume_intent" or not re.fullmatch(r"[a-f0-9]{32}", intent["nonce"]) or type(intent["owned_stamp_ns"]) is not int:
                raise ValueError()
            if any(intent[key] != binding[key] for key in ("release_id", "context_sha256", "program_sha256", "image_digest")) or not self.gate_matches(intent):
                raise ValueError()
            return intent
        except (OSError, ValueError, TypeError, KeyError): raise RecoveryError("recovery_gate_present") from None

    def static_same(self, before):
        current = {"context_sha256": digest(self.context),
                   "program_file_sha256": digest(self.paper / self.program_container.removeprefix("/opt/aiql/")),
                   "image_digest": (self.root / "deployments/paper.current").read_text().strip(),
                   "broker_context_sha256": digest(self.broker_context) if self.broker_context.exists() else None}
        if any(current[key] != before[key] for key in current): raise RecoveryError("portfolio_binding_changed")
        context = json.loads(self.context.read_text())
        if not dt.datetime.fromisoformat(context["not_before"]) <= self.now() < dt.datetime.fromisoformat(context["expires_at"]):
            raise RecoveryError("portfolio_context_expired")
        self.trial_absent()
        if self.command(["docker", "inspect", "--format", "{{.State.Status}}", "aiql-live"], timeout=2) not in {"created", "exited"}:
            raise RecoveryError("live_not_stopped")

    def enabled(self):
        states = self.units(PORTFOLIO_TIMERS + LEGACY_TIMERS + TRIAL_TIMERS)
        for unit in PORTFOLIO_TIMERS:
            state = states[unit]
            if state.get("UnitFileState") != "enabled" or state.get("ActiveState") != "active": raise RecoveryError("portfolio_timer_enable_failed")
        for unit in LEGACY_TIMERS + TRIAL_TIMERS:
            state = states[unit]
            if state.get("UnitFileState") != "disabled" or state.get("ActiveState") != "inactive": raise RecoveryError("legacy_timer_mixed")

    def entry_window(self):
        if self.now().strftime("%H:%M") in {"08:46", "08:47", "08:48", "14:59", "15:00", "15:01"}:
            raise RecoveryError("entry_minute_restore_forbidden")

    def night_input_cash(self, trading_date):
        """Skip only the unsubmitted night entry; never restore or pause timers."""
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", trading_date):
            raise RecoveryError("cash_trading_date_invalid")
        # The production caller must already own the tick mutex. Do not let an
        # unrelated invocation acquire it and declare an in-flight entry cash.
        if self.runner is subprocess.run:
            try:
                inherited, actual = os.fstat(6), (self.host / "portfolio-runtime.lock").stat()
                if (inherited.st_dev, inherited.st_ino) != (actual.st_dev, actual.st_ino): raise OSError()
            except OSError: raise RecoveryError("cash_runtime_lock_missing") from None
        with contextlib.ExitStack() as locks:
            for name, inherited in (("portfolio-runtime.lock", 6), ("control.lock", 9)):
                fd = locks.enter_context(self.locks(self.host / name, inherited))
                if type(fd) is int: self.inherited_fds.append(fd)
            if self.gate.exists() or self.gate.is_symlink(): raise RecoveryError("recovery_gate_present")
            before, status = self.bindings()
            self.flat(status)
            self.enabled()
            timers = self.units(PORTFOLIO_TIMERS + LEGACY_TIMERS + TRIAL_TIMERS)
            services = self.cash_service_state()
            date = self.command(["docker", "exec", PAPER, "/opt/aiql/bin/entrypoint", "quant-cloud-runtime", "paper-portfolio",
                "exchange-date", "--repository-root", "/opt/aiql", "--session", "night"], json_result=True)
            if date.get("status") != "resolved" or date.get("trading_date") != trading_date:
                raise RecoveryError("cash_session_not_current")
            reconciled = self.runtime("reconcile", "--session", "night", "--trading-date", trading_date, code="canonical_reconcile_failed")
            if reconciled.get("status") != "reconciled" or reconciled.get("simulation") is not True or reconciled.get("live_effect") != "none":
                raise RecoveryError("canonical_reconcile_failed")
            self.flat(reconciled)
            snapshot = self.snapshot()
            if not snapshot["safe_for_resume"]: raise RecoveryError("broker_not_flat_or_orders_unknown")
            after, status = self.bindings()
            self.same(before, after)
            self.flat(status)
            # Network reads never hold the risk-reduction mutex. The short
            # final check serializes with safety and rejects any intervening run.
            with self.locks(self.host / "agent-paper-safety.lock", 7):
                if self.gate.exists() or self.gate.is_symlink(): raise RecoveryError("recovery_gate_present")
                self.static_same(before)
                if self.cash_service_state() != services or self.units(PORTFOLIO_TIMERS + LEGACY_TIMERS + TRIAL_TIMERS) != timers:
                    raise RecoveryError("portfolio_service_changed")
                if not dt.timedelta(seconds=-2) <= self.now()-dt.datetime.fromisoformat(snapshot["as_of"]) <= dt.timedelta(seconds=90):
                    raise RecoveryError("broker_snapshot_not_fresh")
                if self.gate.exists() or self.gate.is_symlink(): raise RecoveryError("recovery_gate_present")
                return {"status": "cash", "cash_only_reason": "night_market_input_unavailable", "trading_date": trading_date,
                    "release_id": before["release_id"], "program_sha256": before["program_sha256"],
                    "broker_order_created": False, "transaction_authority": False, "future_timers_preserved": True,
                    "simulation": True, "live_effect": "none"}

    def cash_service_state(self):
        self.trial_absent()
        states = self.units(SERVICES)
        for unit, state in states.items():
            if state.get("LoadState") != "loaded": raise RecoveryError("portfolio_service_not_idle")
            if unit == "aiql-portfolio-paper-tick.service":
                if state.get("ActiveState") not in {"active", "activating", "inactive", "failed"}:
                    raise RecoveryError("portfolio_service_not_idle")
            elif state.get("ActiveState") not in {"inactive", "failed"} or state.get("Job", "") not in {"", "0"}:
                raise RecoveryError("portfolio_service_not_idle")
        return states

    def execute(self, mode, encoded=""):
        if mode not in {"inspect", "verify", "resume"}: raise RecoveryError("recovery_mode_invalid")
        if mode == "resume" and ((self.host / "portfolio-repair.pending.json").exists() or (self.host / "portfolio-repair.pending.json").is_symlink()): raise RecoveryError("portfolio_repair_pending")
        with contextlib.ExitStack() as locks:
            # The network observation never holds the safety mutex.
            for name, inherited in (("control.lock", 9), ("portfolio-runtime.lock", None)):
                fd = locks.enter_context(self.locks(self.host / name, inherited))
                if type(fd) is int: self.inherited_fds.append(fd)
            before, status = self.bindings()
            if mode != "inspect": request = self.request(encoded, mode, before)
            # Verification is proof-only, including under a preexisting safety
            # gate. Only resume may recover this module's own untouched intent.
            verify_gate = self.gate_observation() if mode == "verify" else None
            interrupted_intent = self.existing_intent(before) if mode == "resume" else None
            if interrupted_intent:
                # Repair only an untouched, hash-bound intent from this module.
                # Keep its gate until a new real snapshot and reconcile succeed.
                self.command(["systemctl", "disable", "--now", *PORTFOLIO_TIMERS], timeout=10)
            self.paused()
            services = self.service_state()
            snapshot = self.snapshot()
            after, status = self.bindings()
            self.same(before, after)
            if self.service_state() != services: raise RecoveryError("portfolio_service_changed")
            result = {"status": "verified", **{key: before[key] for key in ("release_id", "context_sha256", "program_sha256", "image_digest")},
                      "context_not_before": before["context_not_before"], "context_expires_at": before["context_expires_at"],
                      **snapshot, "simulation": True, "production_accessed": False, "live_effect": "none", "gate_present": self.gate.exists()}
            if mode == "inspect":
                result["safe_for_resume"] = snapshot["safe_for_resume"] and not self.gate.exists() and status.get("pending_order") is False and status.get("day_lane_flat") is True and status.get("multi_day_held") is False
                return result
            if not snapshot["safe_for_resume"]: raise RecoveryError("broker_not_flat_or_orders_unknown")
            self.flat(status)
            session = "night" if self.now().hour >= 15 or self.now().hour < 5 else "day"
            date = self.command(["docker", "exec", PAPER, "/opt/aiql/bin/entrypoint", "quant-cloud-runtime", "paper-portfolio", "exchange-date", "--repository-root", "/opt/aiql", "--session", session], json_result=True)
            trading_date = date.get("trading_date") if date.get("status") == "resolved" else self.now().date().isoformat()
            reconciled = self.runtime("reconcile", "--trading-date", trading_date, code="canonical_reconcile_failed")
            if reconciled.get("status") != "reconciled" or reconciled.get("simulation") is not True or reconciled.get("live_effect") != "none": raise RecoveryError("canonical_reconcile_failed")
            self.flat(reconciled)
            after, status = self.bindings()
            self.same(before, after)
            self.flat(status)
            self.request(encoded, mode, after)
            self.paused()
            if self.service_state() != services: raise RecoveryError("portfolio_service_changed")
            if mode == "verify":
                with self.locks(self.host / "agent-paper-safety.lock", None):
                    self.request(encoded, mode, before)
                    self.static_same(before)
                    self.paused()
                    if self.service_state() != services: raise RecoveryError("portfolio_service_changed")
                    if self.gate_observation() != verify_gate: raise RecoveryError("safety_gate_changed")
                    if not dt.timedelta(seconds=-2) <= self.now()-dt.datetime.fromisoformat(snapshot["as_of"]) <= dt.timedelta(seconds=90):
                        raise RecoveryError("broker_snapshot_not_fresh")
                    self.request(encoded, mode, before)
                    return {**result, "status": "verified_not_resumed", "gate_present": verify_gate is not None,
                            "safe_for_resume": verify_gate is None, "reconciled": True,
                            "timers_enabled_active": False, "orders_submitted": 0}
            self.entry_window()
            with self.locks(self.host / "agent-paper-safety.lock", None):
                self.request(encoded, mode, after)
                self.static_same(before)
                if self.service_state() != services: raise RecoveryError("portfolio_service_changed")
                self.paused()
                if interrupted_intent:
                    if not self.gate_matches(interrupted_intent): raise RecoveryError("safety_gate_changed")
                    self.gate.unlink()
                self.create_gate(before)
                try:
                    self.entry_window()
                    self.command(["systemctl", "enable", "--now", *PORTFOLIO_TIMERS], code="portfolio_timer_enable_failed", timeout=2)
                    self.enabled()
                    self.static_same(before)
                    self.entry_window()
                    self.request(encoded, mode, before)
                    if self.service_state() != services: raise RecoveryError("portfolio_service_changed")
                    self.entry_window()
                    if not self.gate_matches(self.owned_gate): raise RecoveryError("safety_gate_changed")
                    self.gate.unlink()
                    self.owned_gate = None
                except BaseException:
                    try:
                        self.command(["systemctl", "disable", "--now", *PORTFOLIO_TIMERS], timeout=10)
                        self.paused()
                        if self.service_state() == services and self.owned_gate and self.gate_matches(self.owned_gate): self.gate.unlink()
                    except RecoveryError: pass
                    raise
            return {**result, "status": "portfolio_resumed", "reconciled": True, "timers_enabled_active": True,
                    "gate_present": False, "orders_submitted": 0, "transaction_authority": False, "missed_entries_replayed": False}


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "runtime-call":
        return runtime_call(sys.argv[2:])
    def interrupted(*args): raise RecoveryError("recovery_interrupted")
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    mode, request = (sys.argv[1], sys.argv[2] if len(sys.argv) == 3 else "") if len(sys.argv) in (2, 3) else ("invalid", "")
    if mode == "request":
        try:
            if not 1 <= len(request) <= 8192 or not re.fullmatch(r"[A-Za-z0-9_-]+", request): raise ValueError()
            mode = json.loads(base64.urlsafe_b64decode(request + "=" * (-len(request) % 4))).get("mode")
            if mode not in {"verify", "resume", "repair"}: raise ValueError()
        except (ValueError, AttributeError, TypeError): mode = "invalid"
    controller = PortfolioRecovery()
    try:
        if mode == "repair":
            from portfolio_repair import repair
            result = repair(controller, request, RecoveryError)
        else:
            result = controller.night_input_cash(request) if mode == "input-cash" else controller.execute(mode, request)
        print(json.dumps(result, separators=(",", ":")))
        return 0
    except RecoveryError as error:
        safe_error = {"code": error.code}
        if error.details:
            safe_error["details"] = error.details
            controller.emit("portfolio.recovery." + mode, error.code, 1, error.details)
        else:
            controller.emit("portfolio.recovery." + mode, error.code)
        print(json.dumps({"status": "attention", "error": safe_error, "new_risk": False, "simulation": True, "live_effect": "none"}))
        return 1
    except Exception:
        controller.emit("portfolio.recovery." + mode, "recovery_internal_error")
        print('{"status":"attention","error":{"code":"recovery_internal_error"},"new_risk":false,"live_effect":"none"}')
        return 1


if __name__ == "__main__": raise SystemExit(main())
