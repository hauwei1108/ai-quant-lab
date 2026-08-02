"""Shared JSON envelope construction for deterministic CLI tools."""

from __future__ import annotations

from typing import Any


def make_envelope(
    *,
    tool: str,
    command: str,
    timestamp: str,
    run_id: str,
    status: str,
    data: Any,
    evidence: list[dict[str, Any]],
    warnings: list[Any],
    error: dict[str, Any] | None,
    tool_version: str | None = None,
) -> dict[str, Any]:
    """Build the stable JSON contract without owning tool policy."""

    payload: dict[str, Any] = {
        "schema_version": "1",
        "tool": tool,
    }
    if tool_version is not None:
        payload["tool_version"] = tool_version
    payload.update(
        {
            "command": command,
            "run_id": run_id,
            "timestamp": timestamp,
            "status": status,
            "data": data,
            "evidence": evidence,
            "warnings": warnings,
            "error": error,
        }
    )
    return payload
