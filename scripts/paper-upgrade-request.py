#!/usr/bin/env python3
"""Write the fixed seven-field paired Paper upgrade request; never deploys.

The file is the exact object bound by PairedPaperUpgradeRequestKey/SHA256. This
script only writes a new local file and prints its SHA-256. It never uploads,
creates or executes a change set, and grants no Paper, Risk, Broker or Live
authority. Go Upgrade re-verifies every field, derives the target Context and
Program from the SHA-verified prepared candidate, and fails closed on expiry.
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, time, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[1]
CALENDARS = ROOT / "rules" / "calendars"
TAIPEI = timezone(timedelta(hours=8), "Asia/Taipei")
# internal/papercontrol/deployment_upgrade.go upgradeRequestValidityCap.
MAX_VALIDITY_MINUTES = 30
# internal/papercontrol/migration.go paused-night-repair age bound.
MAX_NIGHT_AGE_DAYS = 7
# A trading date is completed once its TAIFEX day session has closed.
DAY_SESSION_CLOSE = time(13, 45)
MAX_REQUEST_BYTES = 8192
BEFORE_RELEASE = re.compile(r"[A-Za-z0-9._-]{1,128}\Z")
TARGET_RELEASE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
SHA256 = re.compile(r"[a-f0-9]{64}\Z")
IMAGE = re.compile(r"[0-9]{12}\.dkr\.ecr\.[a-z0-9-]+\.amazonaws\.com/[a-z0-9._/-]+@sha256:[a-f0-9]{64}\Z")


class RequestError(ValueError):
    """The request cannot be produced; nothing was written."""


def _date(value: object, year: int) -> date:
    if not isinstance(value, str):
        raise RequestError("calendar date is invalid")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as error:
        raise RequestError("calendar date is invalid") from error
    if parsed.isoformat() != value or parsed.year != year:
        raise RequestError("calendar date is invalid")
    return parsed


def load_closures(year: int, calendars: Path = CALENDARS) -> frozenset[date]:
    """Load one versioned TAIFEX year with the same fail-closed policy as Go."""
    path = calendars / f"taifex-{year}.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise RequestError(f"official trading calendar required: {path.name}") from error
    policy = raw.get("runtime_policy") if isinstance(raw, dict) else None
    if (not isinstance(raw, dict) or raw.get("calendar_id") != "taifex-futures-market-calendar"
            or raw.get("market") != "TAIFEX" or raw.get("year") != year or not isinstance(policy, dict)
            or policy.get("weekends_are_non_trading") is not True
            or policy.get("unknown_year_effect") != "fail_closed"
            or not isinstance(raw.get("scheduled_non_trading_dates"), list)
            or not isinstance(raw.get("extraordinary_non_trading_dates"), list)):
        raise RequestError(f"official trading calendar invalid: {path.name}")
    closed = {_date(value, year) for value in raw["scheduled_non_trading_dates"]}
    for item in raw["extraordinary_non_trading_dates"]:
        if not isinstance(item, dict):
            raise RequestError(f"official trading calendar invalid: {path.name}")
        closed.add(_date(item.get("date"), year))
    return frozenset(closed)


def last_completed_trading_date(now: datetime, calendars: Path = CALENDARS) -> date:
    """Return the newest TAIFEX trading date whose day session has closed."""
    if now.tzinfo is None:
        raise RequestError("clock must be timezone-aware")
    local = now.astimezone(TAIPEI)
    cache: dict[int, frozenset[date]] = {}

    def trading(day: date) -> bool:
        if day.weekday() >= 5:
            return False
        if day.year not in cache:
            cache[day.year] = load_closures(day.year, calendars)
        return day not in cache[day.year]

    day = local.date()
    if trading(day) and local.time() >= DAY_SESSION_CLOSE:
        return day
    for _ in range(31):
        day -= timedelta(days=1)
        if trading(day):
            return day
    raise RequestError("no completed trading date within 31 days")


def build_request(before: dict[str, str], target_release_id: str, target_image_digest: str,
                  host_bundle_sha256: str, now: datetime, validity_minutes: int = MAX_VALIDITY_MINUTES,
                  calendars: Path = CALENDARS) -> tuple[bytes, dict[str, object]]:
    """Return the exact request bytes and the decoded body."""
    keys = {"release_id", "context_sha256", "program_sha256", "image_digest"}
    if (set(before) != keys or not BEFORE_RELEASE.fullmatch(before["release_id"])
            or not SHA256.fullmatch(before["context_sha256"])
            or not SHA256.fullmatch(before["program_sha256"])
            or not IMAGE.fullmatch(before["image_digest"])):
        raise RequestError("expected_before must be the exact active Release, Context, Program and image binding")
    if not TARGET_RELEASE.fullmatch(target_release_id) or not IMAGE.fullmatch(target_image_digest):
        raise RequestError("target must name the prepared Release and exact image digest")
    if not SHA256.fullmatch(host_bundle_sha256):
        raise RequestError("host_bundle_sha256 must be a lowercase SHA-256")
    if isinstance(validity_minutes, bool) or not isinstance(validity_minutes, int) or not 1 <= validity_minutes <= MAX_VALIDITY_MINUTES:
        raise RequestError(f"validity must be 1 to {MAX_VALIDITY_MINUTES} minutes")
    if now.tzinfo is None:
        raise RequestError("clock must be timezone-aware")
    issued = now.astimezone(TAIPEI).replace(microsecond=0)
    expires = issued + timedelta(minutes=validity_minutes)
    night = last_completed_trading_date(issued, calendars)
    # Go measures the age on the Host clock at apply time, anywhere in the lease.
    if (issued.date() - night).days < 0 or (expires.date() - night).days > MAX_NIGHT_AGE_DAYS:
        raise RequestError(f"last completed trading date {night.isoformat()} is older than {MAX_NIGHT_AGE_DAYS} days; Go rejects it")
    body: dict[str, object] = {
        "paper_upgrade_schema_version": 1,
        "expected_before": dict(before),
        "target": {"release_id": target_release_id, "image_digest": target_image_digest},
        "host_bundle_sha256": host_bundle_sha256,
        "issued_at": issued.isoformat(),
        "expires_at": expires.isoformat(),
        "night_input_date": night.isoformat(),
    }
    raw = (json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii")
    if len(raw) > MAX_REQUEST_BYTES:
        raise RequestError("request exceeds 8192 bytes")
    return raw, body


def write_new(path: Path, raw: bytes) -> None:
    """Create the request exactly once; an existing file is never replaced."""
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    except FileExistsError as error:
        raise RequestError(f"output already exists: {path}") from error
    except OSError as error:
        raise RequestError(f"output cannot be created: {path}") from error
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(raw)


def main(argv: list[str] | None = None, now: datetime | None = None, calendars: Path = CALENDARS) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before-release-id", required=True)
    parser.add_argument("--before-context-sha256", required=True)
    parser.add_argument("--before-program-sha256", required=True)
    parser.add_argument("--before-image-digest", required=True)
    parser.add_argument("--target-release-id", required=True)
    parser.add_argument("--target-image-digest", required=True)
    parser.add_argument("--host-bundle-sha256", required=True)
    parser.add_argument("--validity-minutes", type=int, default=MAX_VALIDITY_MINUTES)
    parser.add_argument("--output", required=True, type=Path, help="new local file; never overwritten")
    args = parser.parse_args(argv)
    before = {"release_id": args.before_release_id, "context_sha256": args.before_context_sha256,
              "program_sha256": args.before_program_sha256, "image_digest": args.before_image_digest}
    try:
        raw, body = build_request(before, args.target_release_id, args.target_image_digest,
                                  args.host_bundle_sha256, now or datetime.now(timezone.utc),
                                  args.validity_minutes, calendars)
        write_new(args.output, raw)
    except RequestError as error:
        print(json.dumps({"status": "error", "error": str(error), "written": False,
                          "transaction_authority": False, "live_effect": "none"}), file=sys.stderr)
        return 2
    issued = datetime.fromisoformat(str(body["issued_at"]))
    print(json.dumps({
        "status": "paper_upgrade_request_written",
        "request_path": str(args.output),
        "request_sha256": hashlib.sha256(raw).hexdigest(),
        "request_bytes": len(raw),
        "issued_at": body["issued_at"],
        "expires_at": body["expires_at"],
        "night_input_date": body["night_input_date"],
        "offsession_replay": body["night_input_date"] != issued.date().isoformat(),
        "uploaded": False,
        "transaction_authority": False,
        "live_effect": "none",
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
