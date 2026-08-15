"""Bounded, read-only transport for immutable qualification JSON artifacts."""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
from pathlib import Path
from typing import Any


CHUNK_CHARACTERS = 12000


class QualificationExportError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def export_json_chunk(
    *,
    source: Path,
    allowed_root: Path,
    artifact_id: str,
    identity_field: str,
    chunk_index: int,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return one deterministic gzip+base64 chunk without accepting a source path."""

    try:
        root = allowed_root.resolve(strict=True)
        resolved = source.resolve(strict=True)
    except OSError as exc:
        raise QualificationExportError(
            "artifact_not_found", "qualification artifact does not exist"
        ) from exc
    if resolved.parent != root or not resolved.is_file():
        raise QualificationExportError(
            "artifact_source_not_allowed",
            "qualification artifact must be a direct file in its approved root",
        )
    raw = resolved.read_bytes()
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise QualificationExportError(
            "artifact_invalid", "qualification artifact is not valid JSON"
        ) from exc
    if not isinstance(document, dict) or document.get(identity_field) != artifact_id:
        raise QualificationExportError(
            "artifact_identity_mismatch",
            "qualification artifact identity does not match the requested id",
        )
    if isinstance(chunk_index, bool) or not isinstance(chunk_index, int) or chunk_index < 0:
        raise QualificationExportError(
            "chunk_invalid", "qualification export chunk must be a non-negative integer"
        )

    compressed = gzip.compress(raw, mtime=0)
    encoded = base64.b64encode(compressed).decode("ascii")
    chunks = [
        encoded[offset : offset + CHUNK_CHARACTERS]
        for offset in range(0, len(encoded), CHUNK_CHARACTERS)
    ] or [""]
    if chunk_index >= len(chunks):
        raise QualificationExportError(
            "chunk_not_found", "qualification export chunk is outside the artifact"
        )
    chunk = chunks[chunk_index]
    return (
        {
            "artifact_id": artifact_id,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "size_bytes": len(raw),
            "encoding": "gzip+base64",
            "encoded_sha256": hashlib.sha256(encoded.encode("ascii")).hexdigest(),
            "chunk_index": chunk_index,
            "chunk_count": len(chunks),
            "chunk_sha256": hashlib.sha256(chunk.encode("ascii")).hexdigest(),
            "chunk": chunk,
            "read_only": True,
            "qualification_only": True,
            "paper_effect": "none",
            "live_effect": "none",
        },
        document,
    )
