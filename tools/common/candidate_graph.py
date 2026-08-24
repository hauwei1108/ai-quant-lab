"""Deterministic validation for versioned Automation candidate graphs.

The public seam deliberately separates a valid, bounded candidate from evidence
that a formal control-plane Automation exists.  It performs no scheduler calls
and grants no transaction authority.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

from tools.common.document import DocumentError, parse_document_bytes


SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
ZERO_TRANSACTION_AUTHORITY_FIELDS = (
    "investment_decision",
    "market_investment_analysis",
    "portfolio_access",
    "risk_access",
    "broker_access",
    "simulation_access",
    "new_risk",
    "paper_new_risk_confirmation",
    "canary_permitted",
    "watchdog_permitted",
)
PAPER_CANDIDATE_PAUSED_STATUSES = frozenset(
    {
        "PAUSED_PENDING_OPERATIONAL_RELEASE",
        "PAUSED_PENDING_CANARY_ENTRY_QA",
        "PAUSED_PENDING_AWS_REHEARSAL",
    }
)


class CandidateGraphError(ValueError):
    """A stable, caller-independent candidate graph validation failure."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind
        self.message = message


@dataclass(frozen=True)
class ArtifactReference:
    path: str | Path
    sha256: str


@dataclass(frozen=True)
class VerifiedCandidate:
    automation_id: str
    aliases: tuple[str, ...]
    kind: str
    authority_profile: str
    role: str | None
    prompt_path: Path
    prompt_sha256: str
    definition_path: Path
    definition_sha256: str
    identity: Mapping[str, Any]
    candidate_sha256: str
    allowed_actions: tuple[str, ...]
    exact_config_binding_mode: str | None = None
    allowed_dynamic_config_fields: tuple[str, ...] = ()
    normalized_automation_definition_sha256: str | None = None

    def replay_entry(self) -> dict[str, Any]:
        """Return the complete, derived replay binding; never trust one from YAML."""

        entry = {
            "automation_id": self.automation_id,
            "binding_aliases": list(self.aliases),
            "candidate_kind": self.kind,
            "authority_profile": self.authority_profile,
            "role": self.role,
            "source_type": "versioned_definition",
            "definition": {
                "path": self.definition_path.as_posix(),
                "sha256": self.definition_sha256,
            },
            "prompt": {
                "path": self.prompt_path.as_posix(),
                "sha256": self.prompt_sha256,
            },
            "candidate_prompt_sha256": self.prompt_sha256,
            "candidate_identity": dict(self.identity),
            "candidate_definition_sha256": self.candidate_sha256,
            "candidate_definition_verified": True,
            "configuration_verified": False,
            "runtime_identity_verified": False,
        }
        if self.exact_config_binding_mode is not None:
            entry["exact_config_binding_mode"] = self.exact_config_binding_mode
            entry["allowed_dynamic_config_fields"] = list(
                self.allowed_dynamic_config_fields
            )
            entry["normalized_automation_definition_sha256"] = (
                self.normalized_automation_definition_sha256
            )
        return entry


@dataclass(frozen=True)
class CandidateGraph:
    release_id: str
    bundle_path: Path
    bundle_sha256: str
    contract_path: Path
    contract_sha256: str
    control_plane_state: str
    candidates: tuple[VerifiedCandidate, ...]
    _aliases: Mapping[str, VerifiedCandidate]

    def resolve(self, alias: str) -> VerifiedCandidate:
        try:
            return self._aliases[alias]
        except KeyError as exc:
            raise CandidateGraphError(
                "candidate_definition_binding_missing",
                f"Candidate binding does not exist: {alias}",
            ) from exc


def canonical_hash(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not IDENTIFIER_RE.fullmatch(value):
        raise CandidateGraphError("candidate_definition_invalid", f"{label} is invalid")
    return value


def _repository_path(root: Path, value: Any, label: str) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise CandidateGraphError("candidate_definition_entry_invalid", f"{label} path is invalid")
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise CandidateGraphError("path_outside_repository", f"{label} is outside repository") from exc
    if not resolved.is_file():
        raise CandidateGraphError("candidate_definition_artifact_missing", f"{label} does not exist")
    return resolved


def _read_artifact(root: Path, reference: ArtifactReference, label: str) -> tuple[Path, bytes, str]:
    path = _repository_path(root, str(reference.path), label)
    if not isinstance(reference.sha256, str) or not SHA256_RE.fullmatch(reference.sha256):
        raise CandidateGraphError("candidate_definition_digest_invalid", f"{label} SHA-256 is invalid")
    try:
        encoded = path.read_bytes()
    except OSError as exc:
        raise CandidateGraphError("candidate_definition_artifact_missing", f"{label} cannot be read") from exc
    actual = hashlib.sha256(encoded).hexdigest()
    if actual != reference.sha256:
        raise CandidateGraphError("candidate_definition_drift", f"{label} SHA-256 drifted")
    return path, encoded, actual


def _load_snapshot(root: Path, reference: ArtifactReference, label: str) -> tuple[Path, dict[str, Any], str]:
    path, encoded, actual = _read_artifact(root, reference, label)
    try:
        value = parse_document_bytes(
            path,
            encoded,
            format_hint="json" if path.suffix.lower() == ".json" else "yaml",
            strict_utf8=True,
        )
    except DocumentError as exc:
        raise CandidateGraphError("candidate_definition_invalid", f"{label} is invalid") from exc
    if not isinstance(value, dict):
        raise CandidateGraphError("candidate_definition_invalid", f"{label} must be an object")
    return path, value, actual


def _reference(value: Any, label: str) -> ArtifactReference:
    if not isinstance(value, dict):
        raise CandidateGraphError("candidate_definition_entry_invalid", f"{label} reference is invalid")
    path = value.get("path")
    sha256 = value.get("sha256")
    if not isinstance(path, str) or not isinstance(sha256, str):
        raise CandidateGraphError("candidate_definition_entry_invalid", f"{label} reference is incomplete")
    return ArtifactReference(path, sha256)


def _relative(root: Path, path: Path) -> Path:
    return Path(path.relative_to(root).as_posix())


def _validate_qa_candidate(
    *,
    root: Path,
    definition: dict[str, Any],
    release_id: str,
    contract_sha256: str,
) -> tuple[str, Path, str, dict[str, Any], tuple[str, ...]]:
    if (
        definition.get("automation_definition_record_schema_version") != 1
        or definition.get("release_id") != release_id
    ):
        raise CandidateGraphError("candidate_definition_invalid", "QA candidate definition schema or release is invalid")
    contract = definition.get("contract")
    if not isinstance(contract, dict) or contract.get("sha256") != contract_sha256:
        raise CandidateGraphError("candidate_definition_contract_mismatch", "QA candidate contract does not match")
    prompt_path, _, prompt_sha256 = _read_artifact(
        root,
        _reference(definition.get("prompt"), "QA prompt"),
        "QA prompt",
    )
    if release_id not in prompt_path.read_text(encoding="utf-8-sig"):
        raise CandidateGraphError("automation_prompt_contract_missing", "QA prompt does not name the release")
    automation = definition.get("automation")
    if not isinstance(automation, dict):
        raise CandidateGraphError("candidate_definition_invalid", "QA Automation identity is missing")
    automation_id = _identifier(automation.get("id"), "Automation ID")
    required = (
        "name", "kind", "rrule", "timezone", "model", "reasoning_effort",
        "notification_policy", "execution_environment", "target_type", "project_id",
        "host_id", "cwd", "handler", "sandbox", "windows_sandbox", "approval_policy",
    )
    if any(automation.get(field) in (None, "", []) for field in required):
        raise CandidateGraphError("candidate_definition_invalid", "QA Automation identity is incomplete")
    if automation.get("desired_status") != "PAUSED" or automation.get("host_id") != "local":
        raise CandidateGraphError("candidate_definition_not_paused", "QA candidate must remain PAUSED and local")
    authority = definition.get("authority")
    if (
        not isinstance(authority, dict)
        or authority.get("operational_qa_independent_only") is not True
        or any(authority.get(field) is not False for field in ZERO_TRANSACTION_AUTHORITY_FIELDS)
        or authority.get("live_effect") != "none"
    ):
        raise CandidateGraphError("candidate_definition_authority_invalid", "QA candidate is not zero-transaction")
    control_plane = definition.get("formal_control_plane")
    if (
        not isinstance(control_plane, dict)
        or control_plane.get("creation_verified") is not False
        or control_plane.get("configured_status_verified") is not False
        or control_plane.get("runtime_verified") is not False
    ):
        raise CandidateGraphError(
            "candidate_definition_control_plane_invalid",
            "QA candidate must not claim formal control-plane evidence",
        )
    identity = {
        "automation_id": automation_id,
        **{field: automation[field] for field in required},
        "desired_status": "PAUSED",
        "prompt_sha256": prompt_sha256,
    }
    return automation_id, prompt_path, prompt_sha256, identity, ()


def _validate_paper_candidate(
    *,
    root: Path,
    definition: dict[str, Any],
    contract_path: Path,
    role: Any,
) -> tuple[str, Path, str, dict[str, Any], tuple[str, ...]]:
    if definition.get("schema_version") != 2:
        raise CandidateGraphError("candidate_definition_invalid", "Paper candidate definition schema is invalid")
    automation_id = _identifier(definition.get("control_plane_id"), "Automation ID")
    if definition.get("contract") != _relative(root, contract_path).as_posix():
        raise CandidateGraphError("candidate_definition_contract_mismatch", "Paper candidate contract does not match")
    if definition.get("status") not in PAPER_CANDIDATE_PAUSED_STATUSES:
        raise CandidateGraphError("candidate_definition_not_paused", "Paper candidate must remain pending and PAUSED")
    schedule = definition.get("schedule")
    schedule_times = schedule.get("weekdays_at") if isinstance(schedule, dict) else None
    if isinstance(schedule, dict) and schedule.get("source") == "day_plan":
        day_plan_value = definition.get("day_plan")
        day_plan_phase = schedule.get("phase")
        if not isinstance(day_plan_value, str) or day_plan_phase not in {"premarket_decision", "intraday_decision"}:
            raise CandidateGraphError("candidate_definition_invalid", "Paper candidate day plan binding is invalid")
        day_plan_path = (root / day_plan_value).resolve()
        try:
            day_plan_path.relative_to(root.resolve())
            day_plan = parse_document_bytes(day_plan_path.read_bytes())
            due_at = day_plan["phases"][day_plan_phase]["due_at"]
        except (OSError, KeyError, TypeError, DocumentError, ValueError) as exc:
            raise CandidateGraphError("candidate_definition_invalid", "Paper candidate day plan is unavailable") from exc
        schedule_times = [due_at]
    if (
        not isinstance(schedule, dict)
        or schedule.get("kind") not in {"project_cron", "github_actions_cron", "aws_systemd_timer"}
        or not isinstance(schedule_times, list)
        or not schedule_times
        or not all(isinstance(value, str) and re.fullmatch(r"[0-2][0-9]:[0-5][0-9]", value) for value in schedule_times)
        or schedule.get("retry_contract") not in {
            "second_run_is_the_only_retry_and_duplicate_handoff_is_safe",
            "retry_only_when_same_day_premarket_decision_is_absent",
            "retry_only_when_same_day_intraday_decision_is_absent",
            "one_immediate_automatic_retry_before_08_35_then_cash",
            "one_immediate_automatic_retry_before_11_20_then_flatten",
        }
    ):
        raise CandidateGraphError("candidate_definition_invalid", "Paper candidate schedule is invalid")
    prompt_path_value = definition.get("prompt_file")
    prompt_sha256_value = definition.get("prompt_sha256")
    prompt_path, _, prompt_sha256 = _read_artifact(
        root,
        ArtifactReference(prompt_path_value, prompt_sha256_value),
        "Paper candidate prompt",
    )
    authority = definition.get("authority")
    transport = definition.get("transport")
    if (
        not isinstance(authority, dict)
        or authority.get("risk_approval") is not False
        or authority.get("broker") is not False
        or authority.get("simulation", False) is not False
        or authority.get("live") is not False
        or not isinstance(transport, dict)
        or transport not in (
            {
                "cli": "ops paper-decision submit",
                "service": "aiql-agent-paper-decision-premarket.service",
                "input": "immutable_sanitized_local_snapshot",
                "decision": "isolated_codex_container_then_operational_validator",
                "codex_aws_permission": "none",
                "codex_broker_permission": "none",
                "openai_secret": "official_responses_proxy_stdin_from_aws_secrets_manager",
                "long_lived_aws_key": False,
            },
            {
                "cli": "ops paper-decision submit",
                "service": "aiql-agent-paper-decision-intraday.service",
                "input": "immutable_sanitized_local_snapshot_and_same_day_premarket_decision",
                "decision": "isolated_codex_container_then_operational_validator",
                "codex_aws_permission": "none",
                "codex_broker_permission": "none",
                "openai_secret": "official_responses_proxy_stdin_from_aws_secrets_manager",
                "long_lived_aws_key": False,
            },
        )
    ):
        raise CandidateGraphError(
            "candidate_definition_authority_invalid",
            "Paper candidate may only publish a bounded Paper decision artifact",
        )
    common_authority = {
        "risk_approval", "broker", "simulation", "live", "investment_decision",
        "maximum_switches_per_day", "eligible_strategy_id", "eligible_strategy_version",
    }
    if role == "business_candidate_premarket":
        allowed_authority = common_authority | {"maximum_contracts", "maximum_planned_loss_twd"}
        valid_role = (
            definition.get("automation_key") == "agent-paper-premarket"
            and authority.get("investment_decision")
            == "tmf_foreign_options_agreement_only_or_cash"
            and authority.get("maximum_contracts") == 1
            and authority.get("maximum_planned_loss_twd") == 4000
        )
        allowed_actions = ("cash", "enter")
    elif role == "business_candidate_intraday":
        allowed_authority = common_authority
        valid_role = (
            definition.get("automation_key") == "agent-paper-intraday"
            and authority.get("investment_decision")
            == "hold_or_flatten_same_strategy_only"
        )
        allowed_actions = ("hold", "flatten")
    else:
        raise CandidateGraphError("candidate_definition_role_invalid", "Paper candidate role is unsupported")
    if (
        not valid_role
        or not set(authority).issubset(allowed_authority)
        or authority.get("maximum_switches_per_day") != 0
        or authority.get("eligible_strategy_id") != "tmf-foreign-options-agreement-only"
        or authority.get("eligible_strategy_version") != "0.1.0"
    ):
        raise CandidateGraphError("candidate_definition_authority_invalid", "Paper candidate bounds are invalid")
    required = ("project", "cwd", "timezone", "model", "reasoning_effort", "notification_policy")
    if any(definition.get(field) in (None, "", []) for field in required):
        raise CandidateGraphError("candidate_definition_invalid", "Paper candidate identity is incomplete")
    identity: dict[str, Any] = {
        "automation_id": automation_id,
        "schedule_times": schedule_times,
        "timezone": definition["timezone"],
        "project_path": definition["project"],
        "model": definition["model"],
        "reasoning_effort": definition["reasoning_effort"],
        "notification_policy": definition["notification_policy"],
        "desired_status": "PAUSED",
        "eligible_strategy": (
            f"{authority['eligible_strategy_id']}@{authority['eligible_strategy_version']}"
        ),
        "allowed_actions": list(allowed_actions),
        "maximum_switches_per_day": 0,
        "prompt_sha256": prompt_sha256,
    }
    if role == "business_candidate_premarket":
        identity["maximum_contracts"] = 1
        identity["maximum_planned_loss_twd"] = 4000
    return automation_id, prompt_path, prompt_sha256, identity, allowed_actions


def load_candidate_graph(
    reference: ArtifactReference,
    *,
    expected_release_id: str,
    repository_root: Path,
) -> CandidateGraph:
    """Load and completely validate one schema-2 candidate graph."""

    root = repository_root.resolve()
    bundle_path, bundle, bundle_sha256 = _load_snapshot(root, reference, "Candidate bundle")
    if (
        bundle.get("automation_candidate_definition_bundle_schema_version") != 2
        or bundle.get("target_release_fragment") != expected_release_id
        or bundle.get("control_plane_state") != "not_created"
        or bundle.get("configuration_verified") is not False
        or bundle.get("runtime_identity_verified") is not False
        or bundle.get("formal_control_plane_modified") is not False
        or bundle.get("automation_executed") is not False
        or bundle.get("risk_access") is not False
        or bundle.get("broker_access") is not False
        or bundle.get("simulation_access") is not False
        or bundle.get("live_effect") != "none"
    ):
        raise CandidateGraphError("candidate_definition_bundle_invalid", "Candidate bundle state or schema is invalid")
    contract_path, contract, contract_sha256 = _load_snapshot(
        root,
        _reference(bundle.get("contract"), "Candidate contract"),
        "Candidate contract",
    )
    runtime_release = contract.get("runtime_release")
    if (
        contract.get("automation_validation_contract_schema_version") != 2
        or not isinstance(runtime_release, dict)
        or runtime_release.get("release_id") != expected_release_id
    ):
        raise CandidateGraphError("candidate_definition_contract_mismatch", "Candidate contract release does not match")
    entries = bundle.get("entries")
    if not isinstance(entries, list) or not entries:
        raise CandidateGraphError("candidate_definition_entries_missing", "Candidate entries cannot be empty")
    candidates: list[VerifiedCandidate] = []
    alias_lookup: dict[str, VerifiedCandidate] = {}
    ids: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise CandidateGraphError("candidate_definition_entry_invalid", "Candidate entry is invalid")
        declared_id = _identifier(entry.get("automation_id"), "Automation ID")
        aliases = entry.get("binding_aliases")
        if (
            not isinstance(aliases, list)
            or not aliases
            or declared_id not in aliases
            or len(aliases) != len(set(aliases))
        ):
            raise CandidateGraphError("candidate_definition_alias_invalid", "Candidate aliases must include the canonical ID")
        normalized_aliases = tuple(_identifier(alias, "Automation alias") for alias in aliases)
        if declared_id in ids:
            raise CandidateGraphError("candidate_definition_duplicate", "Candidate Automation ID is duplicated")
        ids.add(declared_id)
        if entry.get("source_type") != "versioned_definition":
            raise CandidateGraphError("candidate_definition_source_invalid", "Candidate source type is unsupported")
        definition_path, definition, definition_sha256 = _load_snapshot(
            root,
            _reference(entry.get("definition"), "Candidate definition"),
            "Candidate definition",
        )
        kind = entry.get("candidate_kind")
        profile = entry.get("authority_profile")
        role = entry.get("role")
        if kind == "zero_transaction_qa" and profile == "zero_transaction_qa@1":
            automation_id, prompt_path, prompt_sha256, identity, allowed_actions = _validate_qa_candidate(
                root=root,
                definition=definition,
                release_id=expected_release_id,
                contract_sha256=contract_sha256,
            )
        elif kind == "bounded_paper_decision" and profile == "paper_decision_artifact_only@1":
            automation_id, prompt_path, prompt_sha256, identity, allowed_actions = _validate_paper_candidate(
                root=root,
                definition=definition,
                contract_path=contract_path,
                role=role,
            )
        else:
            raise CandidateGraphError("candidate_definition_kind_invalid", "Candidate kind or authority profile is unsupported")
        if automation_id != declared_id:
            raise CandidateGraphError("candidate_definition_identity_mismatch", "Candidate Automation ID does not match its definition")
        candidate = VerifiedCandidate(
            automation_id=automation_id,
            aliases=normalized_aliases,
            kind=kind,
            authority_profile=profile,
            role=role if isinstance(role, str) else None,
            prompt_path=_relative(root, prompt_path),
            prompt_sha256=prompt_sha256,
            definition_path=_relative(root, definition_path),
            definition_sha256=definition_sha256,
            identity=MappingProxyType(identity),
            candidate_sha256=canonical_hash(identity),
            allowed_actions=allowed_actions,
            exact_config_binding_mode=(
                definition.get("formal_control_plane", {}).get(
                    "exact_config_binding_mode"
                )
                if kind == "zero_transaction_qa"
                else None
            ),
            allowed_dynamic_config_fields=(
                tuple(
                    definition.get("formal_control_plane", {}).get(
                        "allowed_dynamic_config_fields", []
                    )
                )
                if kind == "zero_transaction_qa"
                else ()
            ),
            normalized_automation_definition_sha256=(
                definition.get("formal_control_plane", {}).get(
                    "normalized_automation_definition_sha256"
                )
                if kind == "zero_transaction_qa"
                else None
            ),
        )
        for alias in normalized_aliases:
            if alias in alias_lookup:
                raise CandidateGraphError("candidate_definition_alias_conflict", f"Candidate alias conflicts: {alias}")
            alias_lookup[alias] = candidate
        candidates.append(candidate)
    return CandidateGraph(
        release_id=expected_release_id,
        bundle_path=_relative(root, bundle_path),
        bundle_sha256=bundle_sha256,
        contract_path=_relative(root, contract_path),
        contract_sha256=contract_sha256,
        control_plane_state="not_created",
        candidates=tuple(candidates),
        _aliases=MappingProxyType(alias_lookup),
    )
