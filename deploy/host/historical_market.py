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
SECRET_ROOT = Path("/run/aiql-secrets")
WORK_ROOT = Path("/run/aiql-historical-market")
MAX_OUTPUT = 1024 * 1024


class HistoricalMarketError(ValueError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def require(condition, code="request_invalid"):
    if not condition:
        raise HistoricalMarketError(code)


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
    require(re.fullmatch(r"[0-9]{12}\.dkr\.ecr\.[a-z0-9-]+\.amazonaws\.com/[a-z0-9._/-]+@sha256:[a-f0-9]{64}", image) is not None,"image_invalid")
    # The root dispatcher obtains this digest from paper.current before dropping
    # privileges. Its 0700 deployment directory remains inaccessible here.
    release = RELEASES / image.rsplit(":", 1)[1]
    require(release.resolve() == release and CURRENT.resolve() == release,"broker_release_mismatch")
    require((release / "venv/bin/python").is_file() and (release / "tools/market/bin/market.py").is_file(),"market_payload_missing")
    return release


def market_envelope(stdout: str, stderr: str, exit_code: int) -> dict:
    require(len(stdout.encode("utf-8")) <= MAX_OUTPUT,"output_too_large")
    # Native SDK messages can bypass Python's redirected stdout. Forward only
    # one verified Tool envelope, never the surrounding SDK text.
    decoder = json.JSONDecoder()
    envelopes = []
    for match in re.finditer(r"(?m)^[ \t]*\{",stdout):
        try: value,_ = decoder.raw_decode(stdout[match.start():].lstrip())
        except ValueError: continue
        if isinstance(value,dict) and value.get("tool")=="market" and (value.get("command")=="data sync" or exit_code != 0 and value.get("command")=="parse" and value.get("status")=="error"):
            envelopes.append(value)
    if not envelopes:
        for kind,code in (("ModuleNotFoundError:","dependency_unavailable"),("ImportError:","dependency_unavailable"),("PermissionError:","filesystem_denied"),("FileNotFoundError:","payload_file_missing")):
            if kind in stderr: raise HistoricalMarketError(code)
        raise HistoricalMarketError("market_process_no_envelope")
    require(len(envelopes)==1,"market_response_ambiguous")
    return envelopes[0]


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
        try:
            secret = (SECRET_ROOT / name).read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise HistoricalMarketError("secret_unavailable") from exc
        require(bool(secret),"secret_unavailable")
        environment[name] = secret
    try:
        result = subprocess.run([str(release / "venv/bin/python"), "-B", str(release / "tools/market/bin/market.py"), *arguments], cwd=release, env=environment, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=150, check=False)
    except subprocess.TimeoutExpired:
        print("historical Market worker timed out", file=sys.stderr)
        return 124
    envelope = market_envelope(result.stdout,result.stderr,result.returncode)
    sys.stdout.write(json.dumps(envelope,ensure_ascii=False)+"\n")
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
    except HistoricalMarketError as exc:
        print("historical_market_"+exc.code,file=sys.stderr)
        return 2
    except (KeyError, ValueError, TypeError, OSError):
        print("historical_market_request_or_payload_unavailable", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
