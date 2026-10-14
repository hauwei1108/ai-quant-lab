"""One bounded, read-only Simulation session behind the existing Gateway.

The Gateway owns this child and its private socket. Native SDK output never
shares the response channel. An unresponsive/disconnected read kills the child;
it cannot delay subsequent cancellation or run an order command.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import pathlib
import select
import socket
import subprocess
import sys
import time
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

MAX_REQUEST_BYTES = 64 * 1024
MAX_RESPONSE_BYTES = 1024 * 1024
READ_TIMEOUT = 30.0
SESSION_MAX_AGE = 15 * 60
IDLE_TIMEOUT = 120.0


class SimulationReadSession:
    """Reuse only the existing hardcoded Simulation login; never cache facts."""
    def __init__(self, factory, clock=time.monotonic, day=None):
        self.factory, self.clock = factory, clock
        self.day = day or (lambda: datetime.now(ZoneInfo("Asia/Taipei")).date())
        self.manager = self.value = None
        self.opened_at, self.opened_day = 0.0, None

    def close(self):
        manager, self.manager, self.value = self.manager, None, None
        if manager is not None:
            manager.__exit__(None, None, None)

    @contextlib.contextmanager
    def acquire(self, *, fetch_contract):
        if self.manager is not None and (self.clock() - self.opened_at >= SESSION_MAX_AGE or self.day() != self.opened_day):
            self.close()
        if self.manager is None:
            manager = self.factory(fetch_contract=True)
            value = manager.__enter__()
            self.manager, self.value = manager, value
            self.opened_at, self.opened_day = self.clock(), self.day()
        try:
            yield self.value
        except BaseException:
            with contextlib.suppress(Exception):
                self.close()
            raise


def execute_snapshot(broker, session, arguments):
    """Revalidate every request at the real CLI, even with an existing session."""
    try:
        if (not isinstance(arguments, list) or not arguments or arguments[0] != "simulation-snapshot"
                or len(arguments) > 10 or any(not isinstance(v, str) or len(v) > 4096 for v in arguments)):
            raise ValueError("invalid snapshot request")
        # Deliberately no generic dispatch, dry-run, confirm or authority flags.
        options = {}
        i = 1
        while i < len(arguments):
            name = arguments[i]
            if name not in {"--context", "--output", "--check-orders", "--format"} or name in options:
                raise ValueError("invalid snapshot option")
            if name == "--check-orders":
                options[name], i = True, i + 1
            else:
                if i + 1 == len(arguments):
                    raise ValueError("missing snapshot option")
                options[name], i = arguments[i + 1], i + 2
        if not options.get("--context") or not options.get("--output") or options.get("--format", "json") != "json":
            raise ValueError("missing snapshot binding")
        args = broker.build_parser().parse_args(arguments)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            envelope, code = broker.command_simulation_snapshot(args, session_provider=session.acquire)
        return code, json.dumps(envelope, ensure_ascii=True)
    except Exception as exc:
        with contextlib.suppress(Exception):
            session.close()
        if isinstance(exc, broker.CliError):
            code, error = exc.exit_code, {"code": exc.error_code, "message": exc.message, "details": exc.details}
        else:
            code, error = 6, {"code": "internal_error", "message": "Simulation snapshot worker rejected the read", "details": {}}
        return code, json.dumps(broker.make_envelope("simulation-snapshot", status="error", error=error), ensure_ascii=True)


class SnapshotReader:
    """Small parent interface: one read, cancellation, and deterministic cleanup."""
    def __init__(self, release_root, timeout=READ_TIMEOUT):
        self.root, self.timeout = pathlib.Path(release_root), timeout
        self.process = self.channel = self.secret_key = None
        self.last_used_at = 0.0

    @staticmethod
    def owned_outputs(arguments):
        # Snapshot output is disposable, unlike order/ledger Evidence. Remember
        # only initially absent files in the request's own snapshot directory.
        try:
            context = pathlib.Path(arguments[arguments.index("--context") + 1]).resolve()
            output = pathlib.Path(arguments[arguments.index("--output") + 1]).resolve()
            output.relative_to((context.parent.parent / "risk/snapshots").resolve())
            if output.suffix != ".json":
                return []
            return [(p, p.parent.resolve()) for p in (output, output.with_suffix(".json.tmp")) if not os.path.lexists(p)]
        except (ValueError, IndexError, TypeError):
            return []

    @staticmethod
    def discard_outputs(owned):
        for path, parent in owned:
            if path.parent.resolve() == parent and not path.is_symlink():
                with contextlib.suppress(OSError):
                    path.unlink(missing_ok=True)

    def close(self):
        process, channel = self.process, self.channel
        self.process = self.channel = self.secret_key = None
        if channel is not None:
            channel.close()
        if process is not None:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=2)

    def _start(self, environment):
        key = hashlib.sha256(json.dumps(environment, sort_keys=True).encode()).digest()
        if self.process is not None and (self.process.poll() is not None or key != self.secret_key or time.monotonic() - self.last_used_at >= IDLE_TIMEOUT - 1):
            self.close()
        if self.process is not None:
            return
        parent, child = socket.socketpair()
        try:
            self.process = subprocess.Popen(
                [str(self.root / "venv/bin/python"), "-B", str(self.root / "snapshot_worker.py"), str(child.fileno())],
                cwd=self.root, env=environment, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, pass_fds=(child.fileno(),),
            )
            self.channel, self.secret_key = parent, key
            self.last_used_at = time.monotonic()
            self.channel.setblocking(False)
        except BaseException:
            parent.close()
            raise
        finally:
            child.close()

    def read(self, arguments, environment, cancelled=lambda: False):
        started, request_id = time.monotonic(), uuid.uuid4().hex
        owned = self.owned_outputs(arguments)
        try:
            if cancelled():
                raise ConnectionAbortedError()
            self._start(environment)
            pending = memoryview(json.dumps({"request_id": request_id, "arguments": arguments}).encode() + b"\n")
            if len(pending) > MAX_REQUEST_BYTES:
                raise ValueError("snapshot request exceeds bound")
            received = bytearray()
            while True:
                left = self.timeout - (time.monotonic() - started)
                if left <= 0:
                    raise TimeoutError()
                if cancelled():
                    raise ConnectionAbortedError()
                readable, writable, _ = select.select([] if pending else [self.channel], [self.channel] if pending else [], [], min(left, 0.05))
                if writable:
                    pending = pending[self.channel.send(pending):]
                if readable:
                    part = self.channel.recv(65536)
                    if not part:
                        raise ConnectionError()
                    received.extend(part)
                    if len(received) > MAX_RESPONSE_BYTES:
                        raise ValueError("snapshot response exceeds bound")
                    if b"\n" in received:
                        result = json.loads(received)
                        if (not isinstance(result, dict) or set(result) != {"request_id", "exit_code", "stdout"}
                                or result["request_id"] != request_id or type(result["exit_code"]) is not int
                                or not 0 <= result["exit_code"] <= 255 or not isinstance(result["stdout"], str)):
                            raise ValueError("invalid snapshot response")
                        if cancelled():
                            raise ConnectionAbortedError()
                        if result["exit_code"] != 0:
                            self.close()
                            self.discard_outputs(owned)
                        self.last_used_at = time.monotonic()
                        return result["exit_code"], result["stdout"], ""
        except Exception as exc:
            with contextlib.suppress(Exception):
                self.close()
            self.discard_outputs(owned)
            # Only a known transport timeout is retryable. Protocol or child
            # death cannot masquerade as a safe-to-repeat provider read.
            timeout = isinstance(exc, TimeoutError)
            details = {"failure_stage": "session_login", "exception_type": "TimeoutError" if timeout else "OtherError",
                       "failure_kind": "timeout" if timeout else "unknown",
                       "elapsed_ms": min(150000, int((time.monotonic() - started) * 1000))}
            payload = {"schema_version": "1", "tool": "broker", "command": "simulation-snapshot", "status": "error", "data": None,
                       "error": {"code": "internal_error", "message": "Simulation snapshot reader failed", "details": details}}
            return 6, json.dumps(payload), ""


def serve(descriptor):
    # Only the private inherited socket can carry a response. Native SDK stdout,
    # stderr and callbacks are discarded by the parent's DEVNULL redirection.
    root = pathlib.Path(__file__).resolve().parent
    sys.path.insert(0, str(root))
    from tools.broker.bin import broker
    session = SimulationReadSession(broker.simulation_session)
    with socket.socket(fileno=descriptor) as channel:
        channel.settimeout(IDLE_TIMEOUT)
        pending = bytearray()
        try:
            while True:
                part = channel.recv(4096)
                if not part:
                    return
                pending.extend(part)
                if len(pending) > MAX_REQUEST_BYTES:
                    return
                if b"\n" not in pending:
                    continue
                request = json.loads(pending)
                pending.clear()
                if (not isinstance(request, dict) or set(request) != {"request_id", "arguments"}
                        or not isinstance(request["request_id"], str) or len(request["request_id"]) != 32):
                    return
                code, stdout = execute_snapshot(broker, session, request["arguments"])
                response = json.dumps({"request_id": request["request_id"], "exit_code": code, "stdout": stdout}).encode() + b"\n"
                if len(response) > MAX_RESPONSE_BYTES:
                    return
                channel.sendall(response)
        finally:
            with contextlib.suppress(Exception):
                session.close()


if __name__ == "__main__":
    serve(int(sys.argv[1]))
