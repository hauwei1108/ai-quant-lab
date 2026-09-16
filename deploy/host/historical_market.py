#!/usr/bin/env python3
"""Run only the registered historical Market reader in a bounded host service."""
from __future__ import annotations

import argparse
import base64
from datetime import date
import json
from pathlib import Path
import re
import subprocess
import sys

RELEASES = Path("/opt/aiql/host-broker/releases")
CURRENT = Path("/opt/aiql/host-broker/current")
PAPER_IMAGE = Path("/srv/aiql/deployments/paper.current")
SECRET_ROOT = Path("/run/aiql-secrets")
WORK_ROOT = Path("/run/aiql-historical-market")
MAX_OUTPUT = 1024 * 1024


def require(condition):
    if not condition:
        raise ValueError("invalid bounded historical Market request")


def decode_request(value: str) -> dict:
    require(isinstance(value, str) and 0 < len(value) <= 65536)
    request = json.loads(base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True))
    require(isinstance(request, dict) and set(request) == {"schema_version", "tool", "arguments"})
    require(type(request["schema_version"]) is int and request["schema_version"] == 1 and request["tool"] in {"market","broker"})
    require(isinstance(request["arguments"],list) and 1 <= len(request["arguments"]) <= 64 and all(isinstance(item,str) and 0 < len(item) <= 4096 and "\x00" not in item for item in request["arguments"]))
    return request


def route_request(value: str) -> str:
    request = decode_request(value)
    if request["tool"] == "market" and request["arguments"][0] == "data":
        parse_request(value)
        return "historical"
    return "legacy"


def parse_request(value: str) -> list[str]:
    request = decode_request(value)
    require(request["tool"] == "market")
    args = request["arguments"]
    require(isinstance(args, list) and 2 <= len(args) <= 17 and all(isinstance(item, str) and len(item) <= 100 for item in args) and args[:2] == ["data", "sync"])
    options = {}
    cursor = 2
    while cursor < len(args):
        key = args[cursor]
        require(key not in options)
        if key == "--dry-run":
            options[key] = True
            cursor += 1
        else:
            require(key in {"--source", "--dataset", "--product", "--start", "--end", "--session"} and cursor + 1 < len(args))
            options[key] = args[cursor + 1]
            cursor += 2
    require(options["--source"] == "shioaji" and options["--dataset"] == "futures-kbars" and options["--product"] in {"TX", "TMF"})
    session = options.get("--session", "day")
    require(session in {"day", "night"})
    span = (date.fromisoformat(options["--end"]) - date.fromisoformat(options["--start"])).days
    require(0 <= span <= (29 if session == "day" else 28))
    return list(args)


def bound_release(image: str) -> Path:
    require(re.fullmatch(r"[0-9]{12}\.dkr\.ecr\.[a-z0-9-]+\.amazonaws\.com/[a-z0-9._/-]+@sha256:[a-f0-9]{64}", image) is not None)
    require(PAPER_IMAGE.read_text().strip() == image)
    release = RELEASES / image.rsplit(":", 1)[1]
    require(release.resolve() == release and CURRENT.resolve() == release)
    require((release / "venv/bin/python").is_file() and (release / "tools/market/bin/market.py").is_file())
    return release


def run(value: str, image: str) -> int:
    arguments = parse_request(value)
    release = bound_release(image)
    # Secrets remain solely in the exact registered Market process environment.
    # No AWS credentials, Broker socket, Runtime DB or execution context is used.
    environment = {
        "PATH": "/usr/bin:/bin", "HOME": str(WORK_ROOT), "LANG": "C.UTF-8",
        "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8",
        "AIQL_REPOSITORY_ROOT": str(release),
        "AIQL_MARKET_RUNTIME_ROOT": "/srv/aiql/development",
        "SJ_LOG_PATH": str(WORK_ROOT / "shioaji.log"),
    }
    for name in ("SHIOAJI_API_KEY", "SHIOAJI_SECRET_KEY"):
        secret = (SECRET_ROOT / name).read_text(encoding="utf-8").strip()
        require(bool(secret))
        environment[name] = secret
    try:
        result = subprocess.run([str(release / "venv/bin/python"), "-B", str(release / "tools/market/bin/market.py"), *arguments], cwd=release, env=environment, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=150, check=False)
    except subprocess.TimeoutExpired:
        print("historical Market worker timed out", file=sys.stderr)
        return 124
    require(len(result.stdout.encode("utf-8")) <= MAX_OUTPUT)
    envelope = json.loads(result.stdout)
    require(isinstance(envelope, dict) and envelope.get("tool") == "market" and envelope.get("command") == "data sync")
    sys.stdout.write(result.stdout)
    if result.returncode:
        print("registered historical Market command failed", file=sys.stderr)
    return result.returncode


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--route", action="store_true")
    parser.add_argument("--image")
    parser.add_argument("request")
    args = parser.parse_args()
    try:
        if args.route:
            print(route_request(args.request))
            return 0
        return run(args.request, args.image or "")
    except (KeyError, ValueError, TypeError, OSError):
        print("historical Market request or bound payload is unavailable", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
