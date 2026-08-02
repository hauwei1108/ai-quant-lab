"""Deterministic document parsing for evidence snapshots."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError:  # pragma: no cover - callers retain their own capability error
    yaml = None


class DocumentError(ValueError):
    """The supplied snapshot cannot be decoded or parsed."""


def parse_document_bytes(
    path: Path,
    encoded: bytes,
    *,
    format_hint: str | None = None,
    strict_utf8: bool = False,
) -> Any:
    """Parse exactly the supplied bytes without reopening ``path``."""

    if strict_utf8 and (
        encoded.startswith(b"\xef\xbb\xbf") or b"\x00" in encoded
    ):
        raise DocumentError("snapshot contains BOM or NUL")
    try:
        text = encoded.decode("utf-8" if strict_utf8 else "utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DocumentError("document is not valid UTF-8") from exc
    document_format = format_hint or (
        "json" if path.suffix.lower() == ".json" else "yaml"
    )
    if document_format == "json":
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise DocumentError("document is invalid") from exc
    if document_format == "yaml":
        if yaml is None:
            raise DocumentError("YAML capability unavailable")
        try:
            return yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise DocumentError("document is invalid") from exc
    if document_format == "toml":
        try:
            return tomllib.loads(text)
        except tomllib.TOMLDecodeError as exc:
            raise DocumentError("document is invalid") from exc
    raise DocumentError(f"unsupported document format: {document_format}")
