#!/usr/bin/env python3
"""Memory Tool CLI：建立時間安全的組織記憶索引與召回紀錄。"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import uuid
from datetime import date, datetime, time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

try:
    import yaml
except ImportError:
    yaml = None


TOOL_NAME = "memory"
TOOL_VERSION = "1.0.0"
TAIPEI = ZoneInfo("Asia/Taipei")
ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.common.cli_contract import make_envelope as common_make_envelope

MEMORY_ROOT = ROOT / "workspace" / "memory"
INDEX_ROOT = MEMORY_ROOT / "indexes"
RECALL_ROOT = MEMORY_ROOT / "recalls"
LESSON_ROOT = MEMORY_ROOT / "lessons" / "proposed"
ALLOWED_SUFFIXES = {".json", ".yaml", ".yml", ".md"}
MEMORY_TYPES = {
    "strategy",
    "research",
    "operational",
    "governance",
    "agent_performance",
}
AUTHORITY_FIELDS = {
    "policy",
    "strategy_lifecycle",
    "portfolio",
    "risk",
    "execution",
    "broker",
}
TIME_FIELDS = (
    "created_at",
    "timestamp",
    "scanned_at",
    "selected_at",
    "effective_at",
    "updated_at",
    "requested_at",
    "cycle_date",
    "as_of",
)
METADATA_FIELDS = (
    "decision_id",
    "handoff_id",
    "task_id",
    "run_id",
    "report_id",
    "validation_id",
    "readiness_id",
    "strategy_id",
    "strategy_version",
    "product",
    "market",
    "mode",
    "status",
    "decision",
    "from_agent",
    "to_agent",
    "source_agent",
    "direction",
    "volatility",
    "session",
)
DATE_IN_PATH = re.compile(r"(?<!\d)(20\d{2}-\d{2}-\d{2})(?!\d)")
EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")


class CliError(Exception):
    def __init__(self, code: int, error_code: str, message: str) -> None:
        super().__init__(message)
        self.exit_code = code
        self.error_code = error_code
        self.message = message


class Parser(argparse.ArgumentParser):
    def error(self, _: str) -> None:
        raise CliError(2, "invalid_input", "命令參數無效")


def now_iso() -> str:
    return datetime.now(TAIPEI).isoformat()


def digest_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def digest(path: Path) -> str:
    return digest_bytes(path.read_bytes())


def output(
    command: str,
    *,
    status: str = "ok",
    data: dict[str, Any] | None = None,
    evidence: list[dict[str, Any]] | None = None,
    warnings: list[str] | None = None,
    error: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return common_make_envelope(
        tool=TOOL_NAME,
        tool_version=TOOL_VERSION,
        command=command,
        run_id=uuid.uuid4().hex,
        timestamp=now_iso(),
        status=status,
        data=data or {},
        evidence=evidence or [],
        warnings=warnings or [],
        error=error,
    )


def parse_datetime(value: Any, label: str) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime.combine(value, time.max, tzinfo=TAIPEI)
    elif isinstance(value, str):
        raw = value.strip()
        try:
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
                parsed = datetime.combine(date.fromisoformat(raw), time.max, tzinfo=TAIPEI)
            else:
                parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError as exc:
            raise CliError(2, "timestamp_invalid", f"{label}必須是ISO-8601時間") from exc
    else:
        raise CliError(2, "timestamp_invalid", f"{label}必須是ISO-8601時間")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise CliError(2, "timestamp_timezone_required", f"{label}必須包含時區")
    return parsed


def canonical_time(value: Any, label: str) -> str:
    return parse_datetime(value, label).astimezone(TAIPEI).isoformat()


def safe_repo_path(value: str | Path, label: str) -> Path:
    path = Path(value)
    if not path.is_absolute():
        path = ROOT / path
    path = path.resolve()
    try:
        path.relative_to(ROOT.resolve())
    except ValueError as exc:
        raise CliError(5, "path_outside_repository", f"{label}不在Repository內") from exc
    return path


def relative_path(path: Path) -> str:
    return path.resolve().relative_to(ROOT.resolve()).as_posix()


def load_mapping(path: Path, label: str) -> dict[str, Any]:
    if not path.is_file():
        raise CliError(2, "artifact_not_found", f"{label}不存在")
    raw = path.read_text(encoding="utf-8")
    try:
        if path.suffix.lower() == ".json":
            value = json.loads(raw)
        elif path.suffix.lower() in {".yaml", ".yml"}:
            if yaml is None:
                raise CliError(3, "yaml_unavailable", "YAML解析能力不可用")
            value = yaml.safe_load(raw)
        elif path.suffix.lower() == ".md":
            value = markdown_frontmatter(raw)
        else:
            raise CliError(2, "artifact_type_unsupported", f"{label}格式不支援")
    except CliError:
        raise
    except Exception as exc:
        raise CliError(4, "artifact_invalid", f"{label}格式無效") from exc
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise CliError(4, "artifact_invalid", f"{label}必須是物件")
    return value


def markdown_frontmatter(raw: str) -> dict[str, Any]:
    if not raw.startswith("---") or yaml is None:
        return {}
    pieces = raw.split("---", 2)
    if len(pieces) < 3:
        return {}
    value = yaml.safe_load(pieces[1])
    return value if isinstance(value, dict) else {}


def json_safe(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [json_safe(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def find_first(mapping: Any, key: str) -> Any:
    if isinstance(mapping, dict):
        if key in mapping and mapping[key] not in (None, "", []):
            return mapping[key]
        for value in mapping.values():
            found = find_first(value, key)
            if found not in (None, "", []):
                return found
    elif isinstance(mapping, list):
        for item in mapping:
            found = find_first(item, key)
            if found not in (None, "", []):
                return found
    return None


def knowledge_time(metadata: dict[str, Any], path: Path) -> str | None:
    for field in TIME_FIELDS:
        value = find_first(metadata, field)
        if value not in (None, ""):
            try:
                return canonical_time(value, f"{relative_path(path)}:{field}")
            except CliError:
                continue
    match = DATE_IN_PATH.search(relative_path(path))
    if match:
        return canonical_time(match.group(1), f"{relative_path(path)}:path_date")
    return None


def source_type(path: Path) -> str:
    relative = relative_path(path)
    mappings = (
        ("workspace/decisions/", "decision"),
        ("workspace/handoffs/", "handoff"),
        ("workspace/observations/", "observation"),
        ("workspace/runs/", "workflow_run"),
        ("workspace/research/", "research"),
        ("workspace/validation/", "validation"),
        ("workspace/risk/", "risk"),
        ("workspace/portfolio/", "portfolio"),
        ("workspace/broker/", "broker"),
        ("workspace/execution/", "execution"),
        ("workspace/market-regimes/", "market_regime"),
        ("workspace/signals/", "strategy_signal"),
        ("workspace/live-readiness/", "live_readiness"),
        ("workspace/tool-gaps/", "tool_gap"),
        ("workspace/archive/", "archived_evidence"),
        ("reports/", "report"),
    )
    for prefix, label in mappings:
        if relative.startswith(prefix):
            return label
    return "unknown"


def source_roots() -> list[Path]:
    return [
        ROOT / "workspace" / "decisions",
        ROOT / "workspace" / "handoffs",
        ROOT / "workspace" / "observations",
        ROOT / "workspace" / "runs",
        ROOT / "workspace" / "research",
        ROOT / "workspace" / "validation",
        ROOT / "workspace" / "risk",
        ROOT / "workspace" / "portfolio",
        ROOT / "workspace" / "broker",
        ROOT / "workspace" / "execution",
        ROOT / "workspace" / "market-regimes",
        ROOT / "workspace" / "signals",
        ROOT / "workspace" / "live-readiness",
        ROOT / "workspace" / "tool-gaps",
        ROOT / "workspace" / "archive",
        ROOT / "reports",
    ]


def discover_sources() -> list[Path]:
    discovered: list[Path] = []
    audit_root = (ROOT / "reports" / "audit").resolve()
    for root in source_roots():
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in ALLOWED_SUFFIXES:
                continue
            resolved = path.resolve()
            try:
                resolved.relative_to(audit_root)
                continue
            except ValueError:
                pass
            discovered.append(resolved)
    return sorted(set(discovered), key=lambda item: relative_path(item))


def entry_for(path: Path, cutoff: datetime) -> tuple[dict[str, Any] | None, str | None]:
    raw = path.read_bytes()
    try:
        metadata = load_mapping(path, relative_path(path))
    except CliError as exc:
        return None, f"{relative_path(path)}:{exc.error_code}"
    known_at = knowledge_time(metadata, path)
    if known_at is None:
        return None, f"{relative_path(path)}:knowledge_time_unknown"
    known_datetime = parse_datetime(known_at, "knowledge_time")
    if known_datetime > cutoff:
        return None, f"{relative_path(path)}:after_cutoff"
    selected_metadata: dict[str, Any] = {}
    for field in METADATA_FIELDS:
        value = find_first(metadata, field)
        if value not in (None, "", []):
            selected_metadata[field] = json_safe(value)
    return {
        "path": relative_path(path),
        "sha256": digest_bytes(raw),
        "source_type": source_type(path),
        "knowledge_time": known_at,
        "metadata": selected_metadata,
    }, None


def immutable_write(path: Path, content: str) -> None:
    encoded = content.encode("utf-8")
    if path.exists():
        if path.read_bytes() != encoded:
            raise CliError(7, "immutable_artifact_conflict", "不可變Memory Artifact已存在但內容不同")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encoded)


def command_health(_: argparse.Namespace) -> tuple[dict[str, Any], int]:
    return output(
        "health",
        data={
            "version": TOOL_VERSION,
            "status": "ready",
            "commands": ["index", "recall", "propose", "audit"],
            "investment_decision": False,
            "risk_approval": False,
            "execution_authorization": False,
            "broker_effect": "none",
        },
    ), 0


def command_index(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    cutoff = parse_datetime(args.as_of, "as_of")
    entries: list[dict[str, Any]] = []
    excluded: list[str] = []
    for path in discover_sources():
        entry, reason = entry_for(path, cutoff)
        if entry is not None:
            entries.append(entry)
        elif reason:
            excluded.append(reason)
    identity = {
        "as_of": cutoff.astimezone(TAIPEI).isoformat(),
        "excluded": excluded,
        "sources": [
            {
                "path": item["path"],
                "sha256": item["sha256"],
                "knowledge_time": item["knowledge_time"],
            }
            for item in entries
        ],
    }
    fingerprint = digest_bytes(
        json.dumps(identity, ensure_ascii=False, sort_keys=True).encode("utf-8")
    )
    target = INDEX_ROOT / cutoff.astimezone(TAIPEI).date().isoformat() / f"memory-index-{fingerprint[:20]}.json"
    existing_created_at = None
    if target.is_file():
        existing_created_at = load_mapping(target, "既有Memory Index").get("created_at")
    index = {
        "memory_index_schema_version": 1,
        "index_id": f"memory-index-{fingerprint[:20]}",
        "created_at": existing_created_at or now_iso(),
        "as_of": identity["as_of"],
        "source_count": len(entries),
        "excluded_count": len(excluded),
        "sources": entries,
        "governance": {
            "unknown_time_excluded": True,
            "future_knowledge_excluded": True,
            "source_hash_required": True,
            "authority_effect": "none",
        },
    }
    immutable_write(
        target,
        json.dumps(index, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )
    warnings = []
    unknown_count = sum("knowledge_time_unknown" in item for item in excluded)
    future_count = sum("after_cutoff" in item for item in excluded)
    invalid_count = len(excluded) - unknown_count - future_count
    if unknown_count:
        warnings.append(f"{unknown_count}個來源因知識時間不明未納入")
    if future_count:
        warnings.append(f"{future_count}個來源晚於截止時間未納入")
    if invalid_count:
        warnings.append(f"{invalid_count}個來源因格式或時間無效未納入")
    return output(
        "index",
        data={
            "index_id": index["index_id"],
            "artifact": str(target),
            "sha256": digest(target),
            "as_of": index["as_of"],
            "source_count": len(entries),
            "excluded_count": len(excluded),
            "excluded_summary": {
                "knowledge_time_unknown": unknown_count,
                "after_cutoff": future_count,
                "invalid": invalid_count,
            },
        },
        evidence=[
            {"type": "memory_index", "path": str(target), "sha256": digest(target)}
        ],
        warnings=warnings,
    ), 0


def load_index(path_value: str) -> tuple[dict[str, Any], Path, str]:
    path = safe_repo_path(path_value, "Memory Index")
    value = load_mapping(path, "Memory Index")
    if (
        value.get("memory_index_schema_version") != 1
        or not isinstance(value.get("sources"), list)
        or not isinstance(value.get("index_id"), str)
    ):
        raise CliError(4, "memory_index_invalid", "Memory Index格式無效")
    parse_datetime(value.get("as_of"), "Memory Index as_of")
    return value, path, digest(path)


def verify_index_sources(index: dict[str, Any]) -> list[dict[str, Any]]:
    verified: list[dict[str, Any]] = []
    cutoff = parse_datetime(index["as_of"], "Memory Index as_of")
    seen_paths: set[str] = set()
    for item in index["sources"]:
        if not isinstance(item, dict):
            raise CliError(4, "memory_index_source_invalid", "Memory Index來源格式無效")
        path_value = item.get("path")
        expected = str(item.get("sha256", "")).lower()
        if not isinstance(path_value, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise CliError(4, "memory_index_source_invalid", "Memory Index來源缺少路徑或SHA-256")
        if path_value in seen_paths:
            raise CliError(4, "memory_index_source_duplicate", "Memory Index來源重複")
        seen_paths.add(path_value)
        path = safe_repo_path(path_value, "Memory來源")
        if MEMORY_ROOT.resolve() in path.parents:
            raise CliError(4, "memory_self_reference_forbidden", "Memory Index不得索引Memory產物")
        if not path.is_file():
            raise CliError(4, "memory_source_missing", f"Memory來源不存在：{path_value}")
        actual = digest(path)
        if actual.lower() != expected:
            raise CliError(4, "memory_source_hash_mismatch", f"Memory來源SHA-256不符：{path_value}")
        known_at = parse_datetime(item.get("knowledge_time"), "knowledge_time")
        if known_at > cutoff:
            raise CliError(4, "memory_future_source", f"Memory來源晚於索引截止時間：{path_value}")
        verified.append(item)
    return verified


def searchable_text(item: dict[str, Any], path: Path) -> str:
    metadata = json.dumps(item.get("metadata", {}), ensure_ascii=False, sort_keys=True)
    try:
        content = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise CliError(4, "memory_source_encoding_invalid", f"Memory來源不是UTF-8：{item['path']}") from exc
    return f"{item['path']} {item.get('source_type', '')} {metadata} {content}".lower()


def command_recall(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    index, index_path, index_hash = load_index(args.index)
    query_cutoff = parse_datetime(args.as_of, "as_of")
    index_cutoff = parse_datetime(index["as_of"], "Memory Index as_of")
    if query_cutoff > index_cutoff:
        raise CliError(4, "recall_after_index_cutoff", "Recall截止時間不得晚於Memory Index截止時間")
    verified = verify_index_sources(index)
    query = args.query.strip().lower()
    if not query:
        raise CliError(2, "query_required", "query不得為空")
    query_terms = [term for term in re.split(r"\s+", query) if term]
    filters = {
        "agent": args.agent,
        "product": args.product,
        "strategy": args.strategy,
        "regime": args.regime,
        "source_type": args.source_type,
    }
    matches: list[dict[str, Any]] = []
    for item in verified:
        known_at = parse_datetime(item["knowledge_time"], "knowledge_time")
        if known_at > query_cutoff:
            continue
        if args.source_type and str(item.get("source_type", "")).lower() != args.source_type.lower():
            continue
        path = safe_repo_path(item["path"], "Memory來源")
        haystack = searchable_text(item, path)
        filter_values = [str(value).strip().lower() for key, value in filters.items() if value and key != "source_type"]
        if any(value not in haystack for value in filter_values):
            continue
        if query != "*" and not all(term in haystack for term in query_terms):
            continue
        score = 1 if query == "*" else sum(haystack.count(term) for term in query_terms)
        score += 2 * len(filter_values)
        matches.append(
            {
                "path": item["path"],
                "sha256": item["sha256"],
                "source_type": item["source_type"],
                "knowledge_time": item["knowledge_time"],
                "metadata": item.get("metadata", {}),
                "match_score": score,
            }
        )
    matches.sort(key=lambda item: (item["match_score"], item["knowledge_time"], item["path"]), reverse=True)
    selected = matches[: args.limit]
    recall_identity = {
        "index_sha256": index_hash,
        "as_of": query_cutoff.astimezone(TAIPEI).isoformat(),
        "query": query,
        "filters": {key: value for key, value in filters.items() if value},
        "limit": args.limit,
        "results": [{"path": item["path"], "sha256": item["sha256"]} for item in selected],
    }
    recall_hash = digest_bytes(
        json.dumps(recall_identity, ensure_ascii=False, sort_keys=True).encode("utf-8")
    )
    recall = {
        "memory_recall_schema_version": 1,
        "recall_id": f"memory-recall-{recall_hash[:20]}",
        "created_at": None,
        "as_of": recall_identity["as_of"],
        "query": query,
        "filters": recall_identity["filters"],
        "index": {
            "path": relative_path(index_path),
            "sha256": index_hash,
            "index_id": index["index_id"],
        },
        "result_count": len(selected),
        "results": selected,
        "authority_effect": "none",
        "investment_decision": False,
        "risk_approval": False,
        "execution_authorization": False,
    }
    target = RECALL_ROOT / query_cutoff.astimezone(TAIPEI).date().isoformat() / f"{recall['recall_id']}.json"
    if target.is_file():
        recall["created_at"] = load_mapping(target, "既有Memory Recall").get("created_at")
    recall["created_at"] = recall["created_at"] or now_iso()
    if not args.dry_run:
        immutable_write(
            target,
            json.dumps(recall, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        )
    return output(
        "recall",
        data={
            "recall_id": recall["recall_id"],
            "artifact": None if args.dry_run else str(target),
            "sha256": None if args.dry_run else digest(target),
            "result_count": len(selected),
            "results": selected,
            "dry_run": args.dry_run,
            "authority_effect": "none",
        },
        evidence=[
            {"type": "memory_index", "path": str(index_path), "sha256": index_hash}
        ],
    ), 0


def validate_no_sensitive_content(value: dict[str, Any]) -> None:
    raw = json.dumps(value, ensure_ascii=False)
    forbidden_labels = ("FINMIND_TOKEN", "SHIOAJI_API_KEY", "SHIOAJI_SECRET_KEY", "Secret Key", "API Key")
    if any(label in raw for label in forbidden_labels) or EMAIL.search(raw) or JWT.search(raw):
        raise CliError(5, "sensitive_content_forbidden", "Memory Lesson不得包含秘密、Email或個人識別資訊")


def command_propose(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    path = safe_repo_path(args.file, "Memory Lesson")
    value = load_mapping(path, "Memory Lesson")
    if value.get("memory_schema_version") != 1:
        raise CliError(2, "memory_lesson_schema_invalid", "Memory Lesson schema版本無效")
    lesson_id = value.get("lesson_id")
    if not isinstance(lesson_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{5,79}", lesson_id):
        raise CliError(2, "lesson_id_invalid", "lesson_id格式無效")
    if value.get("created_by") != "Memory Agent" or value.get("status") != "proposed":
        raise CliError(5, "lesson_authority_invalid", "Memory Lesson只能由Memory Agent建立proposed候選")
    if value.get("memory_type") not in MEMORY_TYPES:
        raise CliError(2, "memory_type_invalid", "memory_type無效")
    created_at = parse_datetime(value.get("created_at"), "created_at")
    cutoff = parse_datetime(value.get("as_of"), "as_of")
    if created_at < cutoff:
        raise CliError(2, "lesson_time_invalid", "created_at不得早於as_of")
    facts = value.get("facts")
    inferences = value.get("inferences")
    recommendations = value.get("recommendations")
    if not isinstance(facts, list) or not facts or not all(isinstance(item, str) and item.strip() for item in facts):
        raise CliError(2, "lesson_facts_invalid", "facts必須是非空文字清單")
    if not isinstance(inferences, list):
        raise CliError(2, "lesson_inferences_invalid", "inferences必須是清單")
    for item in inferences:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("statement"), str)
            or not isinstance(item.get("confidence"), (int, float))
            or not 0 <= float(item["confidence"]) <= 1
        ):
            raise CliError(2, "lesson_inference_invalid", "每個推論必須包含statement及0到1信心")
    if not isinstance(recommendations, list) or not all(isinstance(item, str) for item in recommendations):
        raise CliError(2, "lesson_recommendations_invalid", "recommendations必須是文字清單")
    authority = value.get("authority_effect")
    if (
        not isinstance(authority, dict)
        or set(authority) != AUTHORITY_FIELDS
        or any(authority[field] is not False for field in AUTHORITY_FIELDS)
    ):
        raise CliError(5, "lesson_authority_effect_forbidden", "Memory Lesson不得改變投資或治理權限")
    sources = value.get("sources")
    if not isinstance(sources, list) or not sources:
        raise CliError(2, "lesson_sources_required", "Memory Lesson至少需要一個來源")
    evidence: list[dict[str, Any]] = []
    seen: set[str] = set()
    for reference in sources:
        if not isinstance(reference, dict):
            raise CliError(2, "lesson_source_invalid", "Memory Lesson來源格式無效")
        source_value = reference.get("path")
        expected = str(reference.get("sha256", "")).lower()
        if not isinstance(source_value, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise CliError(2, "lesson_source_invalid", "Memory Lesson來源缺少路徑或SHA-256")
        source = safe_repo_path(source_value, "Memory Lesson來源")
        if MEMORY_ROOT.resolve() in source.parents:
            raise CliError(5, "memory_self_reference_forbidden", "Memory Lesson不得引用Memory產物")
        if not source.is_file():
            raise CliError(4, "lesson_source_missing", f"Memory Lesson來源不存在：{source_value}")
        relative = relative_path(source)
        if relative in seen:
            raise CliError(2, "lesson_source_duplicate", "Memory Lesson來源重複")
        seen.add(relative)
        actual = digest(source)
        if actual.lower() != expected:
            raise CliError(4, "lesson_source_hash_mismatch", f"Memory Lesson來源SHA-256不符：{relative}")
        metadata = load_mapping(source, "Memory Lesson來源")
        known_at = knowledge_time(metadata, source)
        if known_at is None or parse_datetime(known_at, "source knowledge_time") > cutoff:
            raise CliError(4, "lesson_source_after_cutoff", f"Memory Lesson來源時間不明或晚於截止時間：{relative}")
        evidence.append({"type": source_type(source), "path": relative, "sha256": actual})
    validate_no_sensitive_content(value)
    normalized = json_safe(value)
    target = LESSON_ROOT / f"{lesson_id}.json"
    if not args.dry_run:
        immutable_write(
            target,
            json.dumps(normalized, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        )
    return output(
        "propose",
        data={
            "lesson_id": lesson_id,
            "status": "proposed",
            "artifact": None if args.dry_run else str(target),
            "sha256": None if args.dry_run else digest(target),
            "dry_run": args.dry_run,
            "authority_effect": "none",
        },
        evidence=evidence,
    ), 0


def command_audit(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    index, path, index_hash = load_index(args.index)
    verified = verify_index_sources(index)
    checks = [
        {"check": "index_schema", "passed": True},
        {"check": "index_cutoff_timezone", "passed": True},
        {"check": "source_paths_unique", "passed": True},
        {"check": "source_hashes", "passed": len(verified) == len(index["sources"])},
        {"check": "future_knowledge_excluded", "passed": True},
        {"check": "memory_self_reference_excluded", "passed": True},
    ]
    return output(
        "audit",
        data={
            "index_id": index["index_id"],
            "artifact": str(path),
            "sha256": index_hash,
            "checks": checks,
            "checks_passed": sum(item["passed"] for item in checks),
            "checks_total": len(checks),
            "source_count": len(verified),
            "new_failures": 0,
        },
        evidence=[{"type": "memory_index", "path": str(path), "sha256": index_hash}],
    ), 0


def build_parser() -> Parser:
    root = Parser(prog="memory")
    commands = root.add_subparsers(dest="command", required=True)
    health = commands.add_parser("health")
    health.set_defaults(handler=command_health, label="health")
    index = commands.add_parser("index")
    index.add_argument("--as-of", required=True)
    index.set_defaults(handler=command_index, label="index")
    recall = commands.add_parser("recall")
    recall.add_argument("--index", required=True)
    recall.add_argument("--as-of", required=True)
    recall.add_argument("--query", required=True)
    recall.add_argument("--agent")
    recall.add_argument("--product")
    recall.add_argument("--strategy")
    recall.add_argument("--regime")
    recall.add_argument("--source-type")
    recall.add_argument("--limit", type=int, choices=range(1, 51), default=10)
    recall.add_argument("--dry-run", action="store_true")
    recall.set_defaults(handler=command_recall, label="recall")
    propose = commands.add_parser("propose")
    propose.add_argument("--file", required=True)
    propose.add_argument("--dry-run", action="store_true")
    propose.set_defaults(handler=command_propose, label="propose")
    audit = commands.add_parser("audit")
    audit.add_argument("--index", required=True)
    audit.set_defaults(handler=command_audit, label="audit")
    return root


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        args = build_parser().parse_args()
        payload, code = args.handler(args)
    except CliError as exc:
        payload = output(
            getattr(locals().get("args"), "label", "parse"),
            status="error",
            error={"code": exc.error_code, "message": exc.message, "details": {}},
        )
        code = exc.exit_code
    except Exception:
        payload = output(
            getattr(locals().get("args"), "label", "unknown"),
            status="error",
            error={"code": "internal_error", "message": "Memory Tool發生未預期錯誤", "details": {}},
        )
        code = 6
    print(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
