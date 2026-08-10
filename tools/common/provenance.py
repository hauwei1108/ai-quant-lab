"""Shared artifact-reference semantics for governance evidence."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
TOOL_BINDING_PATHS = {
    "tool.ops": "tools/ops/bin/ops.py",
    "tool.ops_cli_contract": "tools/ops/CLI.md",
    "tool.ops_tests": "tools/ops/tests/test_ops_cli.py",
    "tool.report": "tools/report/bin/report.py",
    "tool.report_cli_contract": "tools/report/CLI.md",
    "tool.report_tests": "tools/report/tests/test_report_cli.py",
    "tool.report_alert": "cmd/report/main.go",
    "tool.report_alert_tests": "cmd/report/main_test.go",
}


class ReferenceError(ValueError):
    """An evidence reference is not structurally valid."""


def tool_binding_path(root: Path, binding_name: str) -> Path:
    try:
        relative_path = TOOL_BINDING_PATHS[binding_name]
    except KeyError as exc:
        raise ReferenceError(f"unknown tool binding: {binding_name}") from exc
    return root / relative_path


@dataclass(frozen=True)
class ArtifactReference:
    """The untrusted path and expected byte digest from an evidence document."""

    path: str
    sha256: str


def parse_artifact_reference(value: Any) -> ArtifactReference:
    if not isinstance(value, dict):
        raise ReferenceError("reference must be an object")
    path = value.get("path")
    sha256 = value.get("sha256")
    if (
        not isinstance(path, str)
        or not path.strip()
        or not isinstance(sha256, str)
        or not SHA256_RE.fullmatch(sha256)
    ):
        raise ReferenceError("reference path or sha256 is invalid")
    return ArtifactReference(path=path, sha256=sha256)


def digest_matches(reference: ArtifactReference, actual_sha256: str) -> bool:
    return reference.sha256 == actual_sha256
