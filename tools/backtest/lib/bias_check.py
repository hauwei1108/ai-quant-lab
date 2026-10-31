"""Lookahead and recursive-dependence analysis over engine decision logs.

Modeled on Freqtrade's lookahead-analysis and recursive-analysis, but engine
agnostic: every engine is treated as a black box and only the per-day
decisions in ``period_log`` are compared.

* Lookahead: a rerun whose data ends at a cut date must reproduce every
  decision up to and including that date.  A difference means an earlier
  decision read data after the cut.
* Recursive: a rerun whose data starts later must reproduce the decisions in
  the final tail.  A difference means the result depends on how much history
  preceded it, which a fixed-lookback Paper runtime will not reproduce.

This module only compares logs; it never runs engines, writes files or grants
any lifecycle, Paper, Risk, Broker or Live authority.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any


DATE_KEYS = ("execution_date", "date", "trading_date", "signal_date")
DECISION_FIELDS = (
    "position",
    "held_contract",
    "contract",
    "candidate_position_before_regime",
)
# An engine may flag a row whose decision cannot exist without the next
# trading date (for example "is today the month's last trading day").  Only
# the probe's own data-end row may be excluded on that flag; see
# ``undecidable_cut_dates``.
UNDECIDABLE_FIELD = "undecidable_at_data_end"
UNDECIDABLE_KEY = "_undecidable_at_data_end"
MISMATCH_SAMPLE_LIMIT = 20


class BiasCheckError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def decision_date_key(rows: Any) -> str:
    """The first date field present on every row with unique values."""
    if not isinstance(rows, list) or not rows or not all(isinstance(row, dict) for row in rows):
        raise BiasCheckError("decision_log_missing", "Run lacks a non-empty period_log")
    for key in DATE_KEYS:
        values = [row.get(key) for row in rows]
        if all(isinstance(value, str) and value for value in values) and len(set(values)) == len(values):
            return key
    raise BiasCheckError("decision_date_key_missing", "period_log has no unique decision date field")


def decision_view(rows: list[dict[str, Any]], key: str) -> dict[str, dict[str, Any]]:
    view: dict[str, dict[str, Any]] = {}
    for row in rows:
        day = row.get(key)
        if not isinstance(day, str) or day in view:
            raise BiasCheckError("decision_date_key_missing", "period_log decision dates are not unique")
        if "position" not in row:
            raise BiasCheckError("decision_position_missing", "period_log row lacks position")
        view[day] = {field: row[field] for field in DECISION_FIELDS if field in row}
        if row.get(UNDECIDABLE_FIELD) is True:
            view[day][UNDECIDABLE_KEY] = True
    return view


def undecidable_cut_dates(probe: dict[str, dict[str, Any]], cut: str) -> list[str]:
    """The cut date itself when the probe flags it undecidable at its data end.

    Any other flagged date stays in the comparison: an engine cannot dodge the
    check by flagging rows that had data after them.
    """
    return [cut] if probe.get(cut, {}).get(UNDECIDABLE_KEY) is True else []


def compare_decisions(
    reference: dict[str, dict[str, Any]],
    probe: dict[str, dict[str, Any]],
    dates: list[str],
) -> list[dict[str, Any]]:
    """Every (date, field) where the probe differs from the reference."""
    mismatches: list[dict[str, Any]] = []
    for day in dates:
        expected = reference.get(day)
        actual = probe.get(day)
        if expected is None:
            continue
        if actual is None:
            mismatches.append({"date": day, "field": "row", "reference": "present", "probe": "missing"})
            continue
        for field in sorted((set(expected) | set(actual)) - {UNDECIDABLE_KEY}):
            if expected.get(field, "absent") != actual.get(field, "absent"):
                mismatches.append(
                    {
                        "date": day,
                        "field": field,
                        "reference": expected.get(field, "absent"),
                        "probe": actual.get(field, "absent"),
                    }
                )
    return mismatches


def summarize_mismatches(mismatches: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "count": len(mismatches),
        "first_date": min((item["date"] for item in mismatches), default=None),
        "sample": mismatches[:MISMATCH_SAMPLE_LIMIT],
    }


def select_cut_dates(view: dict[str, dict[str, Any]], max_cuts: int) -> list[str]:
    """Evenly spaced decision-change dates, skipping the first quarter.

    The first quarter is skipped because short truncated windows can fail an
    engine's minimum-sample checks; the last date is skipped because a cut
    there equals the full run.
    """
    if max_cuts < 1:
        raise BiasCheckError("bias_check_settings_invalid", "max_cuts must be positive")
    dates = sorted(view)
    first = len(dates) // 4
    changes = [
        dates[index]
        for index in range(max(first, 1), len(dates) - 1)
        if view[dates[index]].get("position") != view[dates[index - 1]].get("position")
    ]
    if len(changes) <= max_cuts:
        return changes
    step = len(changes) / max_cuts
    return [changes[int(index * step)] for index in range(max_cuts)]


def tail_dates(view: dict[str, dict[str, Any]], tail_observations: int) -> list[str]:
    if tail_observations < 1:
        raise BiasCheckError("bias_check_settings_invalid", "tail_observations must be positive")
    dates = sorted(view)
    return dates[-min(tail_observations, len(dates) // 2):] if len(dates) >= 2 else []


def shifted_start(start: date, shift_days: int, latest_allowed: date) -> date | None:
    """The later data start, or None when it would eat into the scored window."""
    if shift_days < 1:
        raise BiasCheckError("bias_check_settings_invalid", "start shifts must be positive")
    candidate = start + timedelta(days=shift_days)
    return candidate if candidate < latest_allowed else None


def decide(
    *,
    reproduction: dict[str, Any],
    lookahead: list[dict[str, Any]],
    recursive: list[dict[str, Any]],
) -> tuple[str, list[str]]:
    """passed only when every probe ran and matched; any doubt blocks."""
    if reproduction.get("status") != "matched":
        # Probes against an unreproducible baseline prove nothing either way.
        return "inconclusive", ["reproduction_" + str(reproduction.get("status"))]
    reasons: list[str] = []
    if any(item.get("status") == "mismatch" for item in lookahead):
        reasons.append("lookahead_bias_detected")
    if any(item.get("status") == "mismatch" for item in recursive):
        reasons.append("recursive_dependence_detected")
    if "lookahead_bias_detected" in reasons or "recursive_dependence_detected" in reasons:
        return "failed", reasons
    if any(item.get("status") == "probe_failed" for item in [*lookahead, *recursive]):
        reasons.append("probe_failed")
    if not lookahead:
        reasons.append("no_lookahead_cut_dates")
    if not any(item.get("status") == "matched" for item in recursive):
        reasons.append("no_recursive_shift_checked")
    return ("inconclusive", reasons) if reasons else ("passed", [])
