"""Deterministic Automation control-plane identity and binding semantics.

This module owns the narrow, source-aware identity seam shared by Ops and
Report.  It does not know CLI exit codes, release policy, scheduler APIs or
investment authority.  Callers choose a source explicitly and translate
these structural failures into their own public contract.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from tools.common.document import DocumentError, parse_document_bytes
from tools.common.evidence import ArtifactError, read_snapshot


SOURCE_MAIN_REGISTRY = "main_registry"
SOURCE_RELEASE_SNAPSHOT = "release_snapshot"
ControlPlaneSourceKind = Literal["main_registry", "release_snapshot"]
AUTOMATION_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,100}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class AutomationControlPlaneError(ValueError):
    """A structural control-plane identity or binding failure."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind
        self.message = message


@dataclass(frozen=True)
class ControlPlaneReference:
    """The complete source selection for one Automation identity lookup."""

    automation_id: str
    config_path: Path
    registry_path: Path
    source_kind: ControlPlaneSourceKind
    release_id: str | None = None
    expected_kind: str | None = None
    validate_status: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.automation_id, str) or not AUTOMATION_ID_RE.fullmatch(
            self.automation_id
        ):
            raise AutomationControlPlaneError(
                "automation_id_invalid", "Automation ID 格式無效"
            )
        if self.source_kind not in {
            SOURCE_MAIN_REGISTRY,
            SOURCE_RELEASE_SNAPSHOT,
        }:
            raise AutomationControlPlaneError(
                "source_kind_invalid", "Control Plane source kind 無效"
            )
        if self.source_kind == SOURCE_RELEASE_SNAPSHOT and (
            not isinstance(self.release_id, str) or not self.release_id.strip()
        ):
            raise AutomationControlPlaneError(
                "release_identity_missing",
                "Release Registry snapshot 必須綁定 release_id",
            )
        if self.source_kind == SOURCE_MAIN_REGISTRY and self.release_id is not None:
            raise AutomationControlPlaneError(
                "release_identity_unexpected",
                "Main Registry 不得帶入候選 Release identity",
            )
        if self.expected_kind is not None and (
            not isinstance(self.expected_kind, str) or not self.expected_kind.strip()
        ):
            raise AutomationControlPlaneError(
                "expected_kind_invalid", "Automation kind constraint 無效"
            )


@dataclass(frozen=True)
class DocumentSnapshot:
    """One immutable byte read, parsed value and digest."""

    path: Path
    value: Any
    encoded: bytes
    sha256: str


@dataclass(frozen=True)
class AutomationControlPlaneSnapshot:
    """Resolved Automation identity from exactly one selected source."""

    source_kind: ControlPlaneSourceKind
    release_id: str | None
    automation_id: str
    config_path: Path
    config: dict[str, Any]
    config_sha256: str
    registry_path: Path
    registry_sha256: str
    registry_key: str | None
    registry_entry: dict[str, Any] | None
    definition_sha256: str
    transition_lineage_sha256: str
    configured_status: str | None


def canonical_json_sha256(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def automation_definition_hash(config: dict[str, Any]) -> str:
    """Hash static config identity while allowing status and timestamps to move."""

    definition = {
        key: value
        for key, value in config.items()
        if key not in {"status", "created_at", "updated_at"}
    }
    return canonical_json_sha256(definition)


def automation_transition_lineage_hash(config: dict[str, Any]) -> str:
    """Hash config lineage while allowing only status and updated_at to move."""

    lineage = {
        key: value
        for key, value in config.items()
        if key not in {"status", "updated_at"}
    }
    return canonical_json_sha256(lineage)


def normalized_runtime_definition_hash(automation: dict[str, Any]) -> str:
    """Hash versioned runtime identity excluding governed transitions."""

    normalized = {
        key: value
        for key, value in automation.items()
        if key not in {"desired_status", "status", "updated_at"}
    }
    return canonical_json_sha256(normalized)


def _load_snapshot(path: Path, *, format_hint: str, label: str) -> DocumentSnapshot:
    try:
        raw = read_snapshot(path)
    except ArtifactError as exc:
        raise AutomationControlPlaneError("artifact_not_found", f"{label} 不存在") from exc
    try:
        value = parse_document_bytes(
            path,
            raw.content,
            format_hint=format_hint,
            strict_utf8=True,
        )
    except DocumentError as exc:
        raise AutomationControlPlaneError("artifact_invalid", f"{label} 格式無效") from exc
    if not isinstance(value, dict):
        raise AutomationControlPlaneError("artifact_invalid", f"{label} 必須是物件")
    return DocumentSnapshot(
        path=path,
        value=value,
        encoded=raw.content,
        sha256=raw.sha256,
    )


def load_document_snapshot(
    path: Path,
    *,
    format_hint: str,
    label: str,
) -> DocumentSnapshot:
    """Expose the same single-read semantics for policy adapters."""

    return _load_snapshot(path, format_hint=format_hint, label=label)


def configured_status_from_registry(
    registry_entry: dict[str, Any] | None,
) -> str | None:
    if not isinstance(registry_entry, dict):
        return None
    status = registry_entry.get("status")
    if not isinstance(status, str):
        return None
    lowered = status.lower()
    if lowered.startswith("active"):
        return "ACTIVE"
    if lowered.startswith("paused"):
        return "PAUSED"
    return None


def find_registry_entry(
    registry: dict[str, Any],
    automation_id: str,
) -> tuple[str | None, dict[str, Any] | None]:
    automations = registry.get("automations")
    if not isinstance(automations, dict):
        raise AutomationControlPlaneError(
            "registry_invalid", "Tools Registry 缺少 automations"
        )
    matches = [
        (str(key), value)
        for key, value in automations.items()
        if isinstance(value, dict) and value.get("id") == automation_id
    ]
    if len(matches) > 1:
        raise AutomationControlPlaneError(
            "registry_entry_duplicate", f"Automation Registry identity 重複：{automation_id}"
        )
    return matches[0] if matches else (None, None)


def registry_configuration_checks(
    *,
    registry_key: str | None,
    registry_entry: dict[str, Any] | None,
    definition_hash: str,
    config_hash: str,
    config: dict[str, Any] | None = None,
    repository_root: Path | None = None,
) -> list[dict[str, Any]]:
    """Return deterministic Registry hash and explicit prompt-binding checks."""

    checks: list[dict[str, Any]] = [
        {
            "rule": "registry_entry_present",
            "passed": registry_entry is not None,
            "actual": registry_key,
        }
    ]
    registry_definition_hash = (
        registry_entry.get("automation_definition_sha256")
        if registry_entry
        else None
    )
    registry_config_hash = (
        registry_entry.get("automation_config_sha256")
        if registry_entry
        else None
    )
    if registry_definition_hash is not None:
        checks.append(
            {
                "rule": "definition_sha256_matches_registry",
                "passed": registry_definition_hash == definition_hash,
                "actual": definition_hash,
                "limit": registry_definition_hash,
            }
        )
    if registry_config_hash is not None:
        checks.append(
            {
                "rule": "configuration_sha256_matches_registry",
                "passed": registry_config_hash == config_hash,
                "actual": config_hash,
                "limit": registry_config_hash,
            }
        )
    if registry_entry is not None and (
        registry_definition_hash is None and registry_config_hash is None
    ):
        checks.append(
            {
                "rule": "registry_sha256_binding_present",
                "passed": False,
                "actual": None,
                "limit": "automation_definition_sha256 or automation_config_sha256",
            }
        )
    prompt_fields = ("prompt", "automation_prompt")
    prompt_hash_fields = ("prompt_sha256", "automation_prompt_sha256")
    prompt_binding_declared = registry_entry is not None and any(
        field in registry_entry for field in (*prompt_fields, *prompt_hash_fields)
    )
    if prompt_binding_declared and config is not None:
        prompt_binding_mode = (
            registry_entry.get("prompt_binding_mode", "path")
            if registry_entry is not None
            else "path"
        )
        prompt_binding_mode_supported = prompt_binding_mode in {
            "path",
            "inline_content",
        }
        checks.append(
            {
                "rule": "prompt_binding_mode_supported",
                "passed": prompt_binding_mode_supported,
                "actual": prompt_binding_mode,
                "limit": ["path", "inline_content"],
            }
        )
        configured_prompt = config.get("prompt")
        registry_prompts = [
            registry_entry.get(field)
            for field in prompt_fields
            if registry_entry is not None and field in registry_entry
        ]
        normalized_prompts = [
            value.replace("\\", "/").strip()
            if isinstance(value, str)
            else None
            for value in registry_prompts
        ]
        valid_prompt_paths = [
            value
            for value in normalized_prompts
            if isinstance(value, str) and value and not Path(value).is_absolute()
        ]
        expected_prompt = valid_prompt_paths[0] if valid_prompt_paths else None
        prompt_path_consistent = bool(valid_prompt_paths) and len(
            set(valid_prompt_paths)
        ) == 1
        configured_prompt_normalized = (
            configured_prompt.replace("\\", "/").strip()
            if isinstance(configured_prompt, str)
            else None
        )
        if prompt_binding_mode == "path":
            checks.append(
                {
                    "rule": "prompt_path_matches_registry",
                    "passed": prompt_path_consistent
                    and configured_prompt_normalized == expected_prompt,
                    "actual": configured_prompt_normalized,
                    "limit": expected_prompt,
                }
            )

        registry_prompt_hashes = [
            registry_entry.get(field)
            for field in prompt_hash_fields
            if registry_entry is not None and field in registry_entry
        ]
        valid_prompt_hashes = [
            value
            for value in registry_prompt_hashes
            if isinstance(value, str) and SHA256_RE.fullmatch(value)
        ]
        prompt_hash_consistent = bool(valid_prompt_hashes) and len(
            set(valid_prompt_hashes)
        ) == 1
        actual_prompt_hash = None
        prompt_source_valid = False
        expected_prompt_text = None
        if expected_prompt and repository_root is not None:
            try:
                prompt_path = (repository_root / expected_prompt).resolve()
                prompt_path.relative_to(repository_root.resolve())
                prompt_bytes = prompt_path.read_bytes()
                expected_prompt_text = prompt_bytes.decode("utf-8")
                actual_prompt_hash = hashlib.sha256(prompt_bytes).hexdigest()
                prompt_source_valid = True
            except (OSError, UnicodeDecodeError, ValueError):
                actual_prompt_hash = None
        prompt_content_matches = (
            prompt_binding_mode == "inline_content"
            and isinstance(configured_prompt, str)
            and isinstance(expected_prompt_text, str)
            and configured_prompt.splitlines() == expected_prompt_text.splitlines()
        )
        if prompt_binding_mode == "inline_content":
            checks.append(
                {
                    "rule": "prompt_content_matches_registry_source",
                    "passed": prompt_content_matches,
                    "actual": hashlib.sha256(configured_prompt.encode("utf-8")).hexdigest()
                    if isinstance(configured_prompt, str)
                    else None,
                    "limit": valid_prompt_hashes[0] if valid_prompt_hashes else None,
                }
            )
        prompt_binding_matches = (
            configured_prompt_normalized == expected_prompt
            if prompt_binding_mode == "path"
            else prompt_content_matches
        )
        checks.append(
            {
                "rule": "prompt_sha256_matches_registry",
                "passed": prompt_binding_mode_supported
                and prompt_path_consistent
                and prompt_binding_matches
                and prompt_hash_consistent
                and prompt_source_valid
                and actual_prompt_hash == valid_prompt_hashes[0],
                "actual": actual_prompt_hash,
                "limit": valid_prompt_hashes[0] if valid_prompt_hashes else None,
            }
        )
    return checks


def versioned_definition_binding_check(
    snapshot: AutomationControlPlaneSnapshot,
    *,
    repository_root: Path,
) -> dict[str, Any]:
    """Verify the versioned Definition declared by the selected Registry source."""

    entry = snapshot.registry_entry
    path_value = entry.get("versioned_definition") if entry else None
    expected_hash = entry.get("versioned_definition_sha256") if entry else None
    reference: dict[str, str] | None = None
    if (
        isinstance(path_value, str)
        and path_value.strip()
        and isinstance(expected_hash, str)
        and SHA256_RE.fullmatch(expected_hash)
    ):
        candidate = Path(path_value)
        if not candidate.is_absolute():
            candidate = repository_root / candidate
        try:
            resolved = candidate.resolve()
            resolved.relative_to(repository_root.resolve())
            definition = _load_snapshot(
                resolved,
                format_hint="yaml",
                label="Automation Versioned Definition",
            )
            if definition.sha256 == expected_hash:
                reference = {
                    "path": resolved.relative_to(repository_root.resolve()).as_posix(),
                    "sha256": definition.sha256,
                }
        except (AutomationControlPlaneError, OSError, ValueError):
            reference = None
    return {
        "rule": "versioned_automation_definition_binding_verified",
        "passed": reference is not None,
        "actual": reference,
        "limit": {"path": path_value, "sha256": expected_hash},
    }


def registry_definition_observation_hash(
    snapshot: AutomationControlPlaneSnapshot,
    versioned_definition_reference: dict[str, str] | None,
) -> str:
    """Select the hash representation declared by the selected source.

    Main Registry entries historically bind the local config definition hash.
    Versioned Registry snapshots bind their immutable Definition artifact; the
    local config hash remains separately observable in the snapshot.
    """

    if snapshot.source_kind == SOURCE_RELEASE_SNAPSHOT:
        if isinstance(versioned_definition_reference, dict):
            value = versioned_definition_reference.get("sha256")
            if isinstance(value, str) and SHA256_RE.fullmatch(value):
                return value
        return ""
    return snapshot.definition_sha256


def load_control_plane_snapshot(
    reference: ControlPlaneReference,
) -> AutomationControlPlaneSnapshot:
    """Resolve one Automation from exactly the source selected by the caller."""

    config_snapshot = _load_snapshot(
        reference.config_path,
        format_hint="toml",
        label="Automation TOML",
    )
    config = config_snapshot.value
    if config.get("id") != reference.automation_id:
        raise AutomationControlPlaneError(
            "automation_identity_mismatch", "Automation TOML ID 與查詢 identity 不符"
        )
    if reference.expected_kind is not None and config.get("kind") != reference.expected_kind:
        raise AutomationControlPlaneError(
            "automation_kind_mismatch", "Automation TOML kind 與查詢 constraint 不符"
        )
    if reference.validate_status and config.get("status") not in {"ACTIVE", "PAUSED"}:
        raise AutomationControlPlaneError(
            "automation_status_invalid", "Automation 設定 status 無效"
        )
    registry_snapshot = _load_snapshot(
        reference.registry_path,
        format_hint="yaml",
        label="Automation Registry",
    )
    registry = registry_snapshot.value
    registry_key, registry_entry = find_registry_entry(registry, reference.automation_id)
    if registry_entry is None:
        raise AutomationControlPlaneError(
            "registry_entry_missing",
            f"Automation Registry identity 不存在：{reference.automation_id}",
        )
    return AutomationControlPlaneSnapshot(
        source_kind=reference.source_kind,
        release_id=reference.release_id,
        automation_id=reference.automation_id,
        config_path=reference.config_path,
        config=config,
        config_sha256=config_snapshot.sha256,
        registry_path=reference.registry_path,
        registry_sha256=registry_snapshot.sha256,
        registry_key=registry_key,
        registry_entry=registry_entry,
        definition_sha256=automation_definition_hash(config),
        transition_lineage_sha256=automation_transition_lineage_hash(config),
        configured_status=configured_status_from_registry(registry_entry),
    )
