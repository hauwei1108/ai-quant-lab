#!/usr/bin/env python3
"""Start the read-only market data service the strategy bots ask for prices.

The service is `market serve` from the exact Runtime image's copy of the
tools: this file's own directory is that release. It is given the two Shioaji
keys the way the gateway gives them to its tools, in the environment of the
one process that logs in, and nothing of Paper's: no Paper runtime root, no
Host Broker socket and no Paper Task Context. It answers quotes and opening
windows only; it never queries an account and has no order path.
"""

from __future__ import annotations

import os
import pathlib
import sys

SECRET_ROOT = pathlib.Path("/run/aiql-secrets")
SOCKET = "/run/aiql-market/market.sock"
# The bot containers run as 10001:10001; the socket is theirs to connect to.
SOCKET_GID = 10001
STATE_DIR = "/var/lib/aiql-market"
# The SDK log sits beside nothing a bot can see: its directory is not mounted
# into any container.
SDK_LOG = "/run/aiql-market-log/shioaji.log"
CONTEXT = "workspace/context/bot-market-data-1.0.0.json"
# The service ends itself when this link points at another release, so the
# supervisor starts the new code.
RELEASE_LINK = "/opt/aiql/host-broker/current"


def read_secret(secret_root: pathlib.Path, name: str) -> str:
    try:
        value = (secret_root / name).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        value = ""
    if not value:
        # Never the file's content or the OS message: only which one is missing.
        raise RuntimeError(f"secret {name} is unavailable")
    return value


def command(release_root: pathlib.Path, secret_root: pathlib.Path = SECRET_ROOT) -> tuple[str, list[str], dict[str, str]]:
    """The executable, its arguments and its whole environment."""
    python = release_root / "venv" / "bin" / "python"
    script = release_root / "tools" / "market" / "bin" / "market.py"
    if not python.is_file() or not script.is_file() or not (release_root / CONTEXT).is_file():
        raise RuntimeError("release payload is incomplete")
    environment = {
        "PATH": "/usr/bin:/bin",
        "HOME": STATE_DIR,
        "LANG": "C.UTF-8",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "AIQL_REPOSITORY_ROOT": str(release_root),
        "SJ_LOG_PATH": SDK_LOG,
        "SHIOAJI_API_KEY": read_secret(secret_root, "SHIOAJI_API_KEY"),
        "SHIOAJI_SECRET_KEY": read_secret(secret_root, "SHIOAJI_SECRET_KEY"),
    }
    arguments = [
        str(python), "-B", str(script), "serve",
        "--context", CONTEXT,
        "--socket", SOCKET,
        "--socket-gid", str(SOCKET_GID),
        "--state-dir", STATE_DIR,
        "--restart-when-changed", RELEASE_LINK,
        "--format", "json",
    ]
    return str(python), arguments, environment


def main() -> int:
    release_root = pathlib.Path(__file__).resolve().parent
    try:
        executable, arguments, environment = command(release_root)
    except RuntimeError as exc:
        print(f"market service not started: {exc}", file=sys.stderr)
        return 1
    # The runtime directory outlives a restart (the bots keep their mount of the
    # socket's directory), so the previous run's SDK log is dropped here.
    try:
        os.unlink(SDK_LOG)
    except OSError:
        pass
    os.chdir(release_root)
    os.execve(executable, arguments, environment)
    return 1  # pragma: no cover - execve does not return


if __name__ == "__main__":
    raise SystemExit(main())
