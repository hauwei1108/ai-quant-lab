"""Deterministic byte snapshots and immutable artifact publication.

This module deliberately owns byte-level mechanics only.  Tool-specific
authority, error codes, path policy and schema validation stay in the caller.
"""

from __future__ import annotations

import hashlib
import os
import uuid
from dataclasses import dataclass
from pathlib import Path


class ArtifactError(Exception):
    """A deterministic artifact operation failed without tool authority."""

    def __init__(self, kind: str, path: Path, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.path = path
        self.message = message


@dataclass(frozen=True)
class ByteSnapshot:
    """The bytes and digest observed from one read of an artifact."""

    path: Path
    content: bytes
    sha256: str


@dataclass(frozen=True)
class PublishResult:
    """The result of an immutable publication attempt."""

    path: Path
    sha256: str
    replayed: bool


def digest_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def digest_path(path: Path) -> str:
    return digest_bytes(path.read_bytes())


def resolve_relocated_artifact_path(root: Path, recorded_path: object) -> Path:
    """Resolve an immutable artifact after its directory tree moves across hosts.

    Manifests retain the producer's absolute path as provenance.  When that path
    is unavailable, only the recorded basename may be rebound inside the
    caller-supplied trusted artifact directory; callers still verify hashes.
    """

    recorded = str(recorded_path or "")
    original = Path(recorded)
    if original.is_file():
        return original.resolve()
    basename = recorded.replace("\\", "/").rsplit("/", 1)[-1]
    relocated = (root / basename).resolve()
    if basename and relocated.is_file():
        return relocated
    return original.resolve()


def read_snapshot(path: Path) -> ByteSnapshot:
    try:
        content = path.read_bytes()
    except FileNotFoundError as exc:
        raise ArtifactError("not_found", path, f"Artifact不存在：{path}") from exc
    except OSError as exc:
        raise ArtifactError("read_failed", path, f"Artifact無法讀取：{path}") from exc
    return ByteSnapshot(path=path, content=content, sha256=digest_bytes(content))


def publish_immutable_bytes(path: Path, content: bytes) -> PublishResult:
    """Publish complete bytes without replacing an existing artifact."""

    checksum = digest_bytes(content)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    descriptor: int | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_BINARY"):
            flags |= os.O_BINARY
        descriptor = os.open(temporary, flags, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            descriptor = None
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())

        for _ in range(3):
            try:
                os.link(temporary, path)
                return PublishResult(path=path, sha256=checksum, replayed=False)
            except FileExistsError:
                try:
                    existing = path.read_bytes()
                except FileNotFoundError:
                    continue
                except OSError as exc:
                    raise ArtifactError(
                        "publish_failed",
                        path,
                        f"既有不可變Artifact無法驗證：{path}",
                    ) from exc
                if existing == content:
                    return PublishResult(path=path, sha256=checksum, replayed=True)
                raise ArtifactError(
                    "conflict",
                    path,
                    f"不可變Artifact衝突：{path}",
                )
        raise ArtifactError("conflict", path, f"Artifact建立狀態不穩定：{path}")
    except ArtifactError:
        raise
    finally:
        if descriptor is not None:
            os.close(descriptor)
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
