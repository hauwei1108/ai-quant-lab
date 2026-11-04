#!/usr/bin/env python3
"""Host-native Shioaji Tool gateway for read-only data and bounded simulation."""

from __future__ import annotations

import json
import os
import pathlib
import re
import select
import socket
import socketserver
import stat
import subprocess
import sys
from typing import Any, Callable

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from snapshot_worker import SnapshotReader


SCHEMA_VERSION = 1
MAX_REQUEST_BYTES = 64 * 1024
MAX_OUTPUT_BYTES = 1024 * 1024
DEFAULT_SOCKET = "/run/aiql-broker/broker.sock"

ALLOWED_COMMANDS = {
    "broker": {
        "health",
        "capabilities",
        "accounts",
        "balance",
        "positions",
        "snapshot",
        "orders",
        "reconcile",
        "simulation-instrument",
        "simulation-snapshot",
        "simulation-profit-loss",
        "simulation-recovery-order",
        "simulation-night-probe",
        "execution-submit",
        "execution-cancel",
        "execution-status",
        "execution-reconcile",
        "execution-evidence",
    },
    "market": {"quote", "contracts", "opening-observation", "opening-window", "session-evidence"},
}

PATH_OPTIONS = {
    "--context": "read",
    "--authorization": "read",
    "--snapshot": "read",
    "--output": "write",
}

AGENT_PAPER_COMMANDS = {
    "execution-evidence",
    "simulation-instrument",
    "simulation-snapshot",
    "simulation-profit-loss",
    "simulation-recovery-order",
    "execution-submit",
    "execution-cancel",
    "execution-status",
    "execution-reconcile",
}
AGENT_PAPER_CONTEXT = "/opt/aiql/workspace/automation/agent-paper-broker-context.json"
AGENT_PAPER_SAFETY_CONTEXT = re.compile(r"^/opt/aiql/workspace/automation/agent-paper-safety-[a-f0-9]{24}\.json$")
AGENT_PAPER_REHEARSAL_CONTEXT = re.compile(r"^/opt/aiql/workspace/automation/agent-paper-rehearsal-[a-f0-9]{24}\.json$")
AGENT_PAPER_OBSERVATION_CONTEXT = re.compile(r"^/opt/aiql/workspace/automation/agent-paper-observation-([a-f0-9]{24})\.json$")
AGENT_PAPER_VALIDATION_CONTEXT = (
    "/opt/aiql/workspace/automation/agent-paper-candidate-validation-context.yaml"
)
# A close order id names its effect by suffix; day and multi-day lots carry
# their program slot, 1 through 9.
AGENT_PAPER_CLOSE_SUFFIX = re.compile(r"-(exit|recovery-exit|multi-day-exit-[1-9]|day-exit-[1-9]|recovery-exit-[1-9])$")
AGENT_PAPER_ORDER_ID = re.compile(
    r"^(agent-paper-[0-9]{8}|agent-paper-replay-[0-9]{8}-[a-z0-9]{6,24})-(entry|exit|recovery-exit|day-entry-[1-9]|day-exit-[1-9]|recovery-exit-[1-9]|multi-day-entry-[1-9]|multi-day-exit-[1-9])$"
)


class ProtocolError(Exception):
    pass


def _inside(path: pathlib.Path, root: pathlib.Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


class Gateway:
    def __init__(
        self,
        release_root: pathlib.Path,
        paper_root: pathlib.Path = pathlib.Path("/srv/aiql/paper"),
        secret_root: pathlib.Path = pathlib.Path("/run/aiql-secrets"),
        runner: Callable[[str, list[str]], tuple[int, str, str]] | None = None,
        recovery_gate: pathlib.Path = pathlib.Path("/var/lib/aiql-host/RECOVERY_REQUIRES_RECONCILIATION"),
    ) -> None:
        self.release_root = release_root.resolve()
        self.paper_root = paper_root.resolve()
        self.secret_root = secret_root.resolve()
        self._runner = runner
        self._recovery_gate = recovery_gate
        self._snapshot_reader = SnapshotReader(self.release_root)

    def close(self) -> None:
        self._snapshot_reader.close()

    def execute(self, request: Any, *, cancelled=lambda: False) -> dict[str, Any]:
        try:
            tool, arguments = self._validate_request(request)
            translated = self._translate_arguments(arguments)
            # Host control owns this single Gate. Check at the Broker boundary
            # as well: a paused in-flight producer cannot create fresh exposure.
            # Risk reduction and read-only reconciliation deliberately bypass it.
            if tool == "broker" and arguments[0] == "execution-submit":
                self._require_submission_admission(translated)
            if tool == "broker" and arguments[0] == "simulation-night-probe":
                # The probe is a buy that cannot fill, still never while the
                # recovery Gate blocks new exposure.
                self._require_entry_admission()
            if self._runner is not None:
                exit_code, stdout, stderr = self._runner(tool, translated)
            else:
                exit_code, stdout, stderr = self._run_tool(tool, translated, cancelled=cancelled)
            return {
                "schema_version": SCHEMA_VERSION,
                "exit_code": exit_code,
                "stdout": stdout,
                "stderr": stderr,
            }

        except ProtocolError as exc:
            return {
                "schema_version": SCHEMA_VERSION,
                "exit_code": 2,
                "stdout": "",
                "stderr": f"host Broker Tool request rejected: {exc}\n",
            }
        except Exception:
            return {
                "schema_version": SCHEMA_VERSION,
                "exit_code": 1,
                "stdout": "",
                "stderr": "host Broker Tool gateway failed safely\n",
            }

    def _require_entry_admission(self) -> None:
        try:
            before = self._recovery_gate.parent.lstat()
            if not stat.S_ISDIR(before.st_mode):
                raise ProtocolError("Paper control root is unknown")
        except OSError:
            raise ProtocolError("Paper control root is unknown") from None
        try:
            self._recovery_gate.lstat()
        except FileNotFoundError:
            try:
                after = self._recovery_gate.parent.lstat()
                if not stat.S_ISDIR(after.st_mode) or (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino):
                    raise ProtocolError("Paper control root changed")
            except OSError:
                raise ProtocolError("Paper control root is unknown") from None
            return
        except OSError:
            raise ProtocolError("Paper recovery gate state is unknown") from None
        raise ProtocolError("Paper recovery gate blocks new exposure")

    def _require_submission_admission(self, arguments: list[str]) -> None:
        try:
            self._require_entry_admission()
            return
        except ProtocolError:
            # An ID suffix is not an order effect. Only an explicit Close in
            # the existing immutable Risk authorization may bypass a Gate.
            # The Broker Tool still verifies all authorization/hash/Risk facts.
            options = self._options(arguments[1:])
            if not AGENT_PAPER_CLOSE_SUFFIX.search(options.get("--client-order-id") or ""):
                raise
        try:
            path = pathlib.Path(options["--authorization"])
            before = path.lstat()
            if not stat.S_ISREG(before.st_mode) or before.st_size > 131072:
                raise ValueError("invalid authorization")
            with path.open("rb") as source:
                opened = os.fstat(source.fileno())
                raw = source.read(131073)
            if (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino) or len(raw) > 131072:
                raise ValueError("authorization changed")
            authorization = json.loads(raw)
            if authorization.get("order", {}).get("position_effect") != "Close":
                raise ValueError("not a closing authorization")
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            raise ProtocolError("Paper recovery gate rejects unverified closing request") from None

    def _validate_request(self, request: Any) -> tuple[str, list[str]]:
        if not isinstance(request, dict) or set(request) != {
            "schema_version",
            "tool",
            "arguments",
        }:
            raise ProtocolError("invalid envelope")
        if request["schema_version"] != SCHEMA_VERSION:
            raise ProtocolError("unsupported schema")
        tool = request["tool"]
        arguments = request["arguments"]
        if tool not in ALLOWED_COMMANDS or not isinstance(arguments, list):
            raise ProtocolError("tool is not allowed")
        if not arguments or len(arguments) > 64:
            raise ProtocolError("argument count is invalid")
        if any(
            not isinstance(value, str)
            or not value
            or len(value.encode("utf-8")) > 4096
            or "\x00" in value
            for value in arguments
        ):
            raise ProtocolError("argument is invalid")
        if arguments[0] not in ALLOWED_COMMANDS[tool]:
            raise ProtocolError("command is not allowed")
        for index, value in enumerate(arguments):
            if value == "--format":
                if index + 1 >= len(arguments) or arguments[index + 1] != "json":
                    raise ProtocolError("only JSON output is allowed")
            if value.startswith("--format=") and value != "--format=json":
                raise ProtocolError("only JSON output is allowed")
        if tool == "broker" and arguments[0] in AGENT_PAPER_COMMANDS:
            self._validate_agent_paper_command(arguments)
        if tool == "broker" and arguments[0] == "simulation-night-probe":
            options = self._options(arguments[1:])
            if (set(options) != {"--context", "--client-order-id", "--confirm-simulation", "--format"}
                    or not re.fullmatch(r"/opt/aiql/workspace/automation/agent-paper-night-probe-[a-f0-9]{24}\.json", options["--context"] or "")
                    or options["--confirm-simulation"] is not None
                    or not re.fullmatch(r"night-probe-[0-9]{12}", options["--client-order-id"] or "")):
                raise ProtocolError("night probe accepts only its own context and order id")
        return tool, list(arguments)

    def _validate_agent_paper_command(self, arguments: list[str]) -> None:
        command = arguments[0]
        options = self._options(arguments[1:])
        context = options.get("--context")
        safety_context = isinstance(context, str) and AGENT_PAPER_SAFETY_CONTEXT.fullmatch(context) is not None
        rehearsal_context = isinstance(context, str) and AGENT_PAPER_REHEARSAL_CONTEXT.fullmatch(context) is not None
        observation_context = AGENT_PAPER_OBSERVATION_CONTEXT.fullmatch(context) if isinstance(context, str) else None
        if observation_context and command != "simulation-snapshot":
            raise ProtocolError("observation context permits only a simulation snapshot")
        if command == "simulation-instrument":
            if context not in {AGENT_PAPER_CONTEXT, AGENT_PAPER_VALIDATION_CONTEXT}:
                raise ProtocolError("Agent Paper simulation context is required")
        elif context != AGENT_PAPER_CONTEXT and not safety_context and not rehearsal_context and not observation_context:
            raise ProtocolError("Agent Paper simulation context is required")
        if "--confirm-taiwan-ip" in options or "--dry-run" in options:
            raise ProtocolError("production or dry-run execution is not allowed")
        if command == "simulation-instrument":
            if options.get("--contract") != "TMFR1":
                raise ProtocolError("only TMFR1 is allowed")
            return
        if command == "simulation-snapshot":
            output = options.get("--output", "")
            if observation_context:
                if (set(options) - {"--context", "--output", "--check-orders", "--format"}
                        or "--check-orders" not in options
                        or not re.fullmatch(r"/opt/aiql/workspace/risk/snapshots/agent-paper-[0-9]{8}-observation-"
                                            + observation_context.group(1) + r"-simulation-[0-9T.]+\.json", output)):
                    raise ProtocolError("observation snapshot must verify orders and own its output")
                return
            if not re.fullmatch(
                r"/opt/aiql/workspace/risk/snapshots/(agent-paper-[0-9]{8}|agent-paper-replay-[0-9]{8}-[a-z0-9]{6,24})-simulation-[0-9T.]+\.json",
                output,
            ):
                raise ProtocolError("Agent Paper snapshot path is invalid")
            return
        if command == "simulation-profit-loss":
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", options.get("--trading-date", "")):
                raise ProtocolError("exact trading date is required")
            if set(options) - {"--context", "--trading-date", "--format"}:
                raise ProtocolError("profit-loss query accepts no execution options")
            return
        if command == "execution-evidence":
            if not re.fullmatch(r"agent-paper-(?:[0-9]{8}|replay-[0-9]{8}-[a-z0-9]{6,24})", options.get("--cycle-id", "")):
                raise ProtocolError("exact Paper cycle is required")
            return
        client_order_id = options.get("--client-order-id", "")
        if not AGENT_PAPER_ORDER_ID.fullmatch(client_order_id):
            raise ProtocolError("Agent Paper client order id is invalid")
        if command == "simulation-recovery-order":
            if not re.fullmatch(
                r"agent-paper-replay-[0-9]{8}-[a-z0-9]{6,24}-(entry|exit)",
                client_order_id,
            ):
                raise ProtocolError("only an isolated Replay order may be recovered")
            if "--confirm-simulation" not in options:
                raise ProtocolError("simulation confirmation is required")
        elif command == "execution-submit":
            if rehearsal_context:
                raise ProtocolError("rehearsal context cannot submit an order")
            if safety_context and not AGENT_PAPER_CLOSE_SUFFIX.search(client_order_id):
                raise ProtocolError("safety context cannot submit an opening order")
            expected = (
                "/opt/aiql/workspace/execution/authorizations/"
                f"{client_order_id}.json"
            )
            if options.get("--authorization") != expected:
                raise ProtocolError("Agent Paper authorization path is invalid")
            if "--confirm-simulation" not in options:
                raise ProtocolError("simulation confirmation is required")
        elif command == "execution-cancel":
            if "--confirm-simulation" not in options:
                raise ProtocolError("simulation confirmation is required")
        elif "--refresh" not in options:
            raise ProtocolError("external refresh is required")

    def _options(self, arguments: list[str]) -> dict[str, str | None]:
        parsed: dict[str, str | None] = {}
        index = 0
        while index < len(arguments):
            value = arguments[index]
            if not value.startswith("--"):
                raise ProtocolError("positional argument is not allowed")
            if "=" in value:
                option, option_value = value.split("=", 1)
                if option in parsed or not option_value:
                    raise ProtocolError("option is invalid")
                parsed[option] = option_value
                index += 1
                continue
            if value in parsed:
                raise ProtocolError("option is duplicated")
            if index + 1 < len(arguments) and not arguments[index + 1].startswith("--"):
                parsed[value] = arguments[index + 1]
                index += 2
            else:
                parsed[value] = None
                index += 1
        return parsed

    def _translate_arguments(self, arguments: list[str]) -> list[str]:
        translated: list[str] = []
        index = 0
        while index < len(arguments):
            value = arguments[index]
            if value in PATH_OPTIONS:
                if index + 1 >= len(arguments):
                    raise ProtocolError(f"{value} requires a path")
                translated.extend(
                    [value, str(self._translate_path(arguments[index + 1], PATH_OPTIONS[value]))]
                )
                index += 2
                continue
            matched = next(
                (option for option in PATH_OPTIONS if value.startswith(option + "=")),
                None,
            )
            if matched:
                raw = value.split("=", 1)[1]
                translated.append(f"{matched}={self._translate_path(raw, PATH_OPTIONS[matched])}")
            else:
                translated.append(value)
            index += 1
        return translated

    def _translate_path(self, value: str, mode: str) -> pathlib.Path:
        source = pathlib.PurePosixPath(value)
        if not source.is_absolute() or ".." in source.parts:
            raise ProtocolError("path must be absolute and normalized")

        workspace = pathlib.PurePosixPath("/opt/aiql/workspace")
        runtime = pathlib.PurePosixPath("/var/lib/aiql")
        if source == runtime or runtime in source.parents:
            relative = source.relative_to(runtime)
            target = self.paper_root / "runtime" / pathlib.Path(*relative.parts)
        elif source == workspace or workspace in source.parents:
            relative = source.relative_to(workspace)
            persistent = relative.parts and relative.parts[0] in {
                "data",
                "risk",
                "execution",
                "broker",
                "automation",
                "exports",
            }
            if persistent:
                target = self.paper_root / "workspace" / pathlib.Path(*relative.parts)
            elif mode == "read":
                target = self.release_root / "workspace" / pathlib.Path(*relative.parts)
            else:
                raise ProtocolError("output path is not persistent")
        else:
            raise ProtocolError("path leaves the Paper workspace")

        resolved_parent = target.parent.resolve(strict=False)
        allowed_roots = [
            (self.paper_root / "runtime").resolve(strict=False),
            (self.paper_root / "workspace").resolve(strict=False),
            (self.release_root / "workspace").resolve(strict=False),
        ]
        if not any(_inside(resolved_parent, root) or resolved_parent == root for root in allowed_roots):
            raise ProtocolError("resolved path leaves the allowed roots")
        return target

    def _run_tool(self, tool: str, arguments: list[str], *, cancelled=lambda: False) -> tuple[int, str, str]:
        python = self.release_root / "venv" / "bin" / "python"
        script = self.release_root / "tools" / tool / "bin" / f"{tool}.py"
        if not python.is_file() or not script.is_file():
            raise RuntimeError("release payload is incomplete")
        environment = {
            "PATH": "/usr/bin:/bin",
            "HOME": "/var/lib/aiql-broker",
            "LANG": "C.UTF-8",
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "AIQL_REPOSITORY_ROOT": str(self.release_root),
            "AIQL_MARKET_RUNTIME_ROOT": str(self.paper_root),
            "SJ_LOG_PATH": "/run/aiql-broker/shioaji.log",
            "SHIOAJI_API_KEY": self._read_secret("SHIOAJI_API_KEY"),
            "SHIOAJI_SECRET_KEY": self._read_secret("SHIOAJI_SECRET_KEY"),
        }
        if tool == "broker" and arguments[0] == "simulation-snapshot":
            return self._snapshot_reader.read(arguments, environment, cancelled)
        try:
            completed = subprocess.run(
                [str(python), "-B", str(script), *arguments],
                cwd=self.release_root,
                env=environment,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=150,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return 124, "", "host Broker Tool timed out\n"
        stdout = completed.stdout
        stderr = completed.stderr
        if len(stdout.encode("utf-8")) > MAX_OUTPUT_BYTES or len(stderr.encode("utf-8")) > MAX_OUTPUT_BYTES:
            return 1, "", "host Broker Tool output exceeded the limit\n"
        return completed.returncode, stdout, stderr

    def _read_secret(self, name: str) -> str:
        path = self.secret_root / name
        value = path.read_text(encoding="utf-8").strip()
        if not value:
            raise RuntimeError("secret is unavailable")
        return value


class RequestHandler(socketserver.StreamRequestHandler):
    gateway: Gateway

    def disconnected(self) -> bool:
        # Stop a bounded read if its Runtime deadline/cancellation closed the
        # socket. Never keep a dead read ahead of a safety operation.
        ready, _, _ = select.select([self.request], [], [], 0)
        return bool(ready) and self.request.recv(1, socket.MSG_PEEK) == b""

    def handle(self) -> None:
        payload = self.rfile.readline(MAX_REQUEST_BYTES + 1)
        if not payload or len(payload) > MAX_REQUEST_BYTES or not payload.endswith(b"\n"):
            response = self.gateway.execute(None)
        else:
            try:
                request = json.loads(payload)
            except (UnicodeDecodeError, json.JSONDecodeError):
                request = None
            response = self.gateway.execute(request, cancelled=self.disconnected)
        encoded = json.dumps(response, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.wfile.write(encoded)


if hasattr(socketserver, "UnixStreamServer"):

    class Server(socketserver.UnixStreamServer):
        allow_reuse_address = True

else:

    class Server:  # pragma: no cover - the service runs only on Linux
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            raise RuntimeError("Unix domain sockets are unavailable")


def main() -> int:
    release_root = pathlib.Path(__file__).resolve().parent
    socket_path = pathlib.Path(os.environ.get("AIQL_BROKER_SOCKET", DEFAULT_SOCKET))
    socket_gid = int(os.environ.get("AIQL_BROKER_SOCKET_GID", "10001"))
    socket_path.parent.mkdir(parents=True, exist_ok=True)
    socket_path.unlink(missing_ok=True)
    gateway = Gateway(release_root)
    RequestHandler.gateway = gateway
    try:
        with Server(str(socket_path), RequestHandler) as server:
            os.chmod(socket_path, 0o660)
            os.chown(socket_path, os.getuid(), socket_gid)
            server.serve_forever(poll_interval=0.5)
    finally:
        gateway.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
