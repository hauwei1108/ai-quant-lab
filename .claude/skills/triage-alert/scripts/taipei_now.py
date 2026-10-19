"""Print the current Asia/Taipei time for alert triage.

Stdlib only. Asia/Taipei is a fixed UTC+8 offset with no daylight saving,
so the script does not need tzdata (absent from Windows Python). Output is
ASCII so a cp1252 console cannot break it, and the exit code is always 0
because a non-zero exit aborts the skill that injects this output.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone

TAIPEI = timezone(timedelta(hours=8), "Asia/Taipei")
NIGHT_WINDOW_END_HOUR = 5


def describe(now_utc: datetime) -> list[str]:
    local = now_utc.astimezone(TAIPEI)
    lines = [
        f"analysis_as_of: {local.isoformat(timespec='seconds')} Asia/Taipei",
        f"utc: {now_utc.isoformat(timespec='seconds')}",
        f"weekday: {local.strftime('%A')}",
        "clock_source: local system clock, fixed UTC+8 (no DST)",
    ]
    if local.hour < NIGHT_WINDOW_END_HOUR:
        lines.append(
            "night_session_window: 00:00-05:00, state the previous trading day mapping and the session boundary"
        )
    return lines


def main() -> int:
    try:
        print("\n".join(describe(datetime.now(timezone.utc))))
    except Exception as error:  # the skill must still load; the reader marks the time UNKNOWN
        print(f"analysis_as_of: UNKNOWN ({type(error).__name__})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
