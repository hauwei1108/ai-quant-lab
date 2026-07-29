#!/usr/bin/env python3
"""Report Tool CLI：只將既有稽核 Artifact 整理成報告。"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import uuid
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

try:
    import yaml
except ImportError:
    yaml = None


TOOL_NAME = "report"
TOOL_VERSION = "1.11.0"
TAIPEI = ZoneInfo("Asia/Taipei")
ROOT = Path(__file__).resolve().parents[3]
VALIDATION_ROOT = ROOT / "workspace" / "validation" / "results"
READINESS_ROOT = ROOT / "workspace" / "validation" / "readiness"
STRESS_ROOT = ROOT / "workspace" / "risk" / "stress"
REPORT_ROOT = ROOT / "reports" / "daily"
RISK_REPORT_ROOT = ROOT / "reports" / "risk"
AUDIT_ROOT = ROOT / "reports" / "audit"
NOTIFICATION_ROOT = ROOT / "workspace" / "notifications" / "outbox"
NOTIFICATION_RECEIPT_ROOT = ROOT / "workspace" / "notifications" / "receipts"
DECISION_ROOT = ROOT / "workspace" / "decisions"
TOOL_GAP_ROOT = ROOT / "workspace" / "tool-gaps"
TOOL_GAP_RESOLUTION_ROOT = TOOL_GAP_ROOT / "resolutions"
HANDOFF_ROOT = ROOT / "workspace" / "handoffs"
RUN_ROOT = ROOT / "workspace" / "runs"
LIVE_READINESS_VERIFIED_ROOT = ROOT / "workspace" / "live-readiness" / "verified"
LIVE_READINESS_SNAPSHOT_ROOT = ROOT / "workspace" / "live-readiness" / "snapshots"
AI_COST_REPORT_ROOT = ROOT / "reports" / "cost"
AUDIT_ENFORCED_AT = "2026-07-24T17:41:00+08:00"


class CliError(Exception):
    def __init__(self, code: int, error_code: str, message: str) -> None:
        super().__init__(message)
        self.exit_code = code
        self.error_code = error_code
        self.message = message


class Parser(argparse.ArgumentParser):
    def error(self, _: str) -> None:
        raise CliError(2, "invalid_input", "命令參數無效")


def now() -> str:
    return datetime.now(TAIPEI).isoformat()


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def output(command: str, *, status="ok", data=None, evidence=None, error=None):
    return {
        "schema_version": "1",
        "tool": TOOL_NAME,
        "command": command,
        "run_id": uuid.uuid4().hex,
        "timestamp": now(),
        "status": status,
        "data": data or {},
        "evidence": evidence or [],
        "warnings": [],
        "error": error,
    }


def parse_cycle(value: str) -> str:
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise CliError(2, "cycle_invalid", "cycle 必須是 YYYY-MM-DD") from exc


def load_json(path: Path, label: str) -> dict:
    if not path.is_file():
        raise CliError(2, "artifact_not_found", f"{label}不存在")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise CliError(4, "artifact_invalid", f"{label}不是有效 JSON") from exc
    if not isinstance(value, dict):
        raise CliError(4, "artifact_invalid", f"{label}必須是物件")
    return value


def load_yaml(path: Path, label: str) -> dict:
    if yaml is None:
        raise CliError(3, "yaml_unavailable", "YAML 能力不可用")
    if not path.is_file():
        raise CliError(2, "artifact_not_found", f"{label}不存在")
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise CliError(4, "artifact_invalid", f"{label}不是有效 YAML") from exc
    if not isinstance(value, dict):
        raise CliError(4, "artifact_invalid", f"{label}必須是物件")
    return value


def verified_active_policy(selector_relative_path: str, label: str) -> tuple[Path, dict, Path, dict]:
    selector_path = ensure_inside_root(ROOT / selector_relative_path)
    selector = load_yaml(selector_path, f"{label} Selector")
    if selector.get("status") != "active":
        raise CliError(4, "policy_selector_inactive", f"{label} Selector不是active")
    policy_path = ensure_inside_root(ROOT / str(selector.get("path", "")))
    policy = load_yaml(policy_path, label)
    expected_hash = selector.get("sha256")
    if (
        not isinstance(expected_hash, str)
        or len(expected_hash) != 64
        or not policy_path.is_file()
        or digest(policy_path) != expected_hash
        or policy.get("status") != "active"
    ):
        raise CliError(4, "policy_integrity_failed", f"{label}雜湊或狀態驗證失敗")
    return selector_path, selector, policy_path, policy


def nonnegative_integer(value: Any, label: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise CliError(2, "ai_cost_proxy_invalid", f"{label}必須是非負整數")
    return value


def markdown_frontmatter(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}
    parts = text.split("---", 2)
    if len(parts) < 3 or yaml is None:
        return {}
    try:
        value = yaml.safe_load(parts[1])
    except Exception as exc:
        raise CliError(4, "artifact_invalid", f"{path.name} 的 Frontmatter 無效") from exc
    return value if isinstance(value, dict) else {}


def ensure_inside_root(path: Path) -> Path:
    resolved = path.resolve()
    try:
        resolved.relative_to(ROOT.resolve())
    except ValueError as exc:
        raise CliError(4, "evidence_outside_workspace", "證據不在 Repository 內") from exc
    return resolved


def immutable_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_text(encoding="utf-8") != content:
        raise CliError(7, "report_conflict", "既有報告不可覆寫")
    if not path.exists():
        path.write_text(content, encoding="utf-8")


def source_fingerprint(paths: list[Path]) -> str:
    material = "|".join(
        f"{path.resolve().relative_to(ROOT.resolve())}:{digest(path)}"
        for path in sorted(paths)
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def decision_inventory() -> tuple[list[dict[str, Any]], dict[Path, dict[str, Any]]]:
    entries = []
    if not DECISION_ROOT.is_dir():
        return entries, {}
    for path in sorted(DECISION_ROOT.glob("*.md")):
        metadata = markdown_frontmatter(path)
        entries.append(
            {
                "metadata": metadata,
                "path_object": path.resolve(),
                "record": {
                    "decision_id": metadata.get("decision_id"),
                    "status": str(metadata.get("status", "unknown")),
                    "owner": metadata.get("owner"),
                    "decision_type": metadata.get("decision_type"),
                    "created_at": str(metadata.get("created_at", "")),
                    "path": str(path),
                    "sha256": digest(path),
                },
            }
        )

    resolutions: dict[Path, dict[str, Any]] = {}
    decision_root = DECISION_ROOT.resolve()
    for entry in entries:
        metadata = entry["metadata"]
        if (
            str(metadata.get("status")) not in {"approved", "rejected", "superseded"}
            or metadata.get("impact_scan_status") != "completed"
            or metadata.get("unresolved_items") != 0
        ):
            continue
        raw_supersedes = metadata.get("supersedes")
        supersedes_items = (
            raw_supersedes if isinstance(raw_supersedes, list) else [raw_supersedes]
        )
        for supersedes in supersedes_items:
            if not isinstance(supersedes, dict):
                continue
            raw_path = supersedes.get("path")
            expected_hash = str(supersedes.get("sha256", "")).lower()
            if not isinstance(raw_path, str) or not raw_path or len(expected_hash) != 64:
                continue
            target = Path(raw_path)
            if not target.is_absolute():
                target = ROOT / target
            target = target.resolve()
            try:
                target.relative_to(decision_root)
            except ValueError:
                continue
            if not target.is_file() or digest(target) != expected_hash:
                continue
            resolutions[target] = entry["record"]
    return entries, resolutions


def decision_records(status: str | None = None) -> list[dict[str, Any]]:
    entries, resolutions = decision_inventory()
    records = []
    for entry in entries:
        record = entry["record"]
        record_status = record["status"]
        if status is not None and record_status != status:
            continue
        if entry["path_object"] in resolutions:
            continue
        records.append(record)
    return records


def resolved_decision_history(status: str | None = None) -> list[dict[str, Any]]:
    entries, resolutions = decision_inventory()
    resolved = []
    for entry in entries:
        record = entry["record"]
        if entry["path_object"] not in resolutions:
            continue
        if status is not None and record["status"] != status:
            continue
        resolved.append(
            {
                **record,
                "effective_status": "superseded",
                "superseded_by": resolutions[entry["path_object"]],
            }
        )
    return resolved


def tool_gap_inventory() -> list[dict[str, Any]]:
    """Return immutable Tool Gaps with a hash-bound effective lifecycle."""
    if not TOOL_GAP_ROOT.is_dir():
        return []
    tool_gap_root = TOOL_GAP_ROOT.resolve()
    entries: dict[Path, dict[str, Any]] = {}
    for path in sorted(TOOL_GAP_ROOT.rglob("*.md")):
        resolved_path = path.resolve()
        try:
            resolved_path.relative_to(tool_gap_root)
        except ValueError:
            continue
        metadata = markdown_frontmatter(path)
        if "status" not in metadata:
            continue
        entries[resolved_path] = {
            "gap_id": metadata.get("gap_id") or metadata.get("tool_gap_id") or path.stem,
            "declared_status": str(metadata.get("status", "unknown")),
            "severity": metadata.get("severity"),
            "path": str(path),
            "sha256": digest(path),
            "path_object": resolved_path,
            "resolutions": [],
        }

    if TOOL_GAP_RESOLUTION_ROOT.is_dir():
        for path in sorted(TOOL_GAP_RESOLUTION_ROOT.glob("*.yaml")):
            metadata = load_yaml(path, "Tool Gap Resolution")
            original = metadata.get("original_tool_gap")
            if (
                metadata.get("tool_gap_resolution_schema_version") != 1
                or metadata.get("status") != "resolved"
                or not isinstance(original, dict)
            ):
                continue
            raw_path = original.get("path")
            expected_hash = str(original.get("sha256", "")).lower()
            if not isinstance(raw_path, str) or not raw_path or len(expected_hash) != 64:
                continue
            target = Path(raw_path)
            if not target.is_absolute():
                target = ROOT / target
            target = target.resolve()
            try:
                target.relative_to(tool_gap_root)
            except ValueError:
                continue
            entry = entries.get(target)
            if entry is None or entry["sha256"] != expected_hash:
                continue
            entry["resolutions"].append(
                {
                    "resolution_id": metadata.get("resolution_id"),
                    "resolved_at": str(metadata.get("resolved_at", "")),
                    "path": str(path),
                    "sha256": digest(path),
                }
            )

    inventory = []
    for entry in entries.values():
        resolutions = entry.pop("resolutions")
        entry.pop("path_object")
        if len(resolutions) == 1:
            effective_status = "resolved"
            resolution = resolutions[0]
        elif len(resolutions) > 1:
            effective_status = "resolution_ambiguous"
            resolution = None
        else:
            effective_status = entry["declared_status"]
            resolution = None
        inventory.append(
            {
                **entry,
                "effective_status": effective_status,
                "resolution": resolution,
                "valid_resolution_count": len(resolutions),
            }
        )
    return inventory


def tool_gap_records(status: str) -> list[dict[str, Any]]:
    records = []
    for record in tool_gap_inventory():
        effective_status = str(record["effective_status"])
        terminal = (
            effective_status == "resolved"
            or effective_status.startswith("resolved")
            or effective_status.startswith("closed")
            or effective_status.startswith("deferred")
        )
        if status == "resolved" and effective_status != "resolved":
            continue
        if status == "unresolved" and terminal:
            continue
        records.append(record)
    return records


def verified_evidence(validation: dict) -> list[tuple[dict, Path, dict]]:
    loaded = []
    allowed_types = {"baseline_run", "walk_forward"}
    if validation.get("short_circuit_reason") == "integrity_failure":
        allowed_types.add("failed_baseline_run")
    for item in validation.get("evidence", []):
        if item.get("type") not in allowed_types:
            continue
        path = Path(str(item.get("path", ""))).resolve()
        try:
            path.relative_to(ROOT)
        except ValueError as exc:
            raise CliError(4, "evidence_outside_workspace", "報告證據不在 Repository 內") from exc
        if not path.is_file() or digest(path) != item.get("sha256"):
            raise CliError(4, "evidence_integrity_failed", "報告證據雜湊驗證失敗")
        loaded.append((item, path, load_json(path, "Backtest Run")))
    baseline_types = (
        {"failed_baseline_run"}
        if validation.get("short_circuit_reason") == "integrity_failure"
        else {"baseline_run"}
    )
    if not any(item[0].get("type") in baseline_types for item in loaded):
        raise CliError(4, "baseline_missing", "Validation Result 缺少基準 Run")
    return loaded


def verified_readiness_evidence(readiness: dict) -> list[tuple[dict, Path]]:
    loaded = []
    for item in readiness.get("evidence", []):
        path = ensure_inside_root(Path(str(item.get("path", ""))))
        if not path.is_file() or digest(path) != item.get("sha256"):
            raise CliError(4, "evidence_integrity_failed", "Readiness 證據雜湊驗證失敗")
        loaded.append((item, path))
    required = {"readiness_plan", "enriched_backtest_run", "validation_result"}
    present = {str(item.get("type")) for item, _ in loaded}
    if not required.issubset(present):
        raise CliError(4, "readiness_evidence_missing", "Readiness 缺少必要證據")
    return loaded


def percent(value) -> str:
    return "N/A" if value is None else f"{float(value) * 100:.2f}%"


def number(value) -> str:
    return "N/A" if value is None else f"{float(value):.2f}"


def display_value(value) -> str:
    if value is None:
        return "N/A"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (int, float)):
        return number(value)
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def build_validation_report(validation: dict, loaded: list[tuple[dict, Path, dict]], cycle: str) -> str:
    strategy_id = validation["strategy_id"]
    version = validation["strategy_version"]
    decision = validation["decision"]
    if validation.get("short_circuit_reason") == "integrity_failure":
        baseline = next(
            run
            for item, _, run in loaded
            if item.get("type") == "failed_baseline_run"
        )
        failure = baseline.get("integrity_failure") or {}
        details = failure.get("details") or {}
        unexecuted = validation.get("unexecuted_evidence_groups", [])
        lines = [
            "---",
            f"report_id: {strategy_id}-{version}-{validation['validation_id']}",
            f"cycle_date: {cycle}",
            f"created_at: {validation.get('created_at')}",
            "source_agent: Validation Agent",
            f"status: {decision}",
            "---",
            "",
            f"# {strategy_id} {version} 驗證報告",
            "",
            "## Tool 結果",
            "",
            f"- Validation ID：`{validation['validation_id']}`",
            f"- 決策：`{decision}`",
            f"- Backtest Run：`{baseline.get('run_id')}`，狀態 `failed`",
            f"- Backtest Engine：`{baseline.get('engine_version')}`",
            f"- Regime Specification：`{baseline.get('regime_spec_id')}` `{baseline.get('regime_spec_version')}`",
            "",
            "## 完整性硬失敗",
            "",
            f"- 錯誤：`{failure.get('code')}`",
            f"- 說明：{failure.get('message')}",
            f"- 評價日期：`{details.get('valuation_date')}`",
            f"- 持有契約：near `{details.get('near_contract')}`／next `{details.get('next_contract')}`",
            f"- 缺失腿：`{', '.join(details.get('missing_legs', []))}`",
            "- 處置：依 Candidate 禁止補值、替換月份或使用未來資料，Validation 於 integrity gate 直接拒絕。",
            "",
            "## 未執行證據",
            "",
            *(
                [f"- `{group}`" for group in unexecuted]
                if unexecuted
                else ["- 無。"]
            ),
            "",
            "## 績效",
            "",
            "- 未產生報酬、Sharpe、Drawdown、交易數、參數穩定性或成本績效；不得推測。",
            "",
            "## 已知限制",
            "",
            "- 本決策只證明 0.1.0 的到期／持有腿完整性規則失敗，不代表 Carry 經濟假設已由報酬否證。",
            "- 本報告只整理既有 Tool Artifact，不新增投資理由或改寫 Validation Decision。",
            "",
        ]
        return "\n".join(lines)
    baseline = next(run for item, _, run in loaded if item.get("type") == "baseline_run")
    walk_forward = [run for item, _, run in loaded if item.get("type") == "walk_forward"]
    failed = [check for check in validation.get("checks", []) if not check.get("passed")]
    regime_checks = [
        check
        for check in validation.get("checks", [])
        if check.get("rule")
        in ("forbidden_regime_zero_exposure", "uncertain_regime_zero_exposure")
    ]
    lines = [
        "---",
        f"report_id: {strategy_id}-{version}-{validation['validation_id']}",
        f"cycle_date: {cycle}",
        f"created_at: {validation.get('created_at')}",
        "source_agent: Validation Agent",
        f"status: {decision}",
        "---",
        "",
        f"# {strategy_id} {version} 驗證報告",
        "",
        "## Tool 結果",
        "",
        f"- Validation ID：`{validation['validation_id']}`",
        f"- 決策：`{decision}`",
        f"- Backtest Engine：`{baseline.get('engine_version')}`",
        f"- Regime Specification：`{(baseline.get('result', {}).get('regime_evidence') or {}).get('regime_spec_id')}` `{(baseline.get('result', {}).get('regime_evidence') or {}).get('regime_spec_version')}`",
        "",
        "## Walk Forward 證據",
        "",
        "| 期間 | 總報酬 | Sharpe | 最大回撤 | 訊號切換 | 市場曝險 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for run in walk_forward:
        metrics = run["result"]["metrics"]
        sample = run["result"]["sample"]
        lines.append(
            f"| {sample['start']}～{sample['end']} | "
            f"{percent(metrics.get('total_return_price_normalized'))} | "
            f"{number(metrics.get('sharpe_zero_rate'))} | "
            f"{percent(metrics.get('max_drawdown'))} | "
            f"{metrics.get('signal_changes')} | "
            f"{percent(metrics.get('market_exposure_ratio'))} |"
        )
    baseline_metrics = baseline["result"]["metrics"]
    data_method = baseline.get("data_method")
    if (
        data_method
        == "day_session_adjacent_month_curve_signal_explicit_near_contract_settlement"
    ):
        market_data_limitation = (
            "- P&L 使用事前明確 near 契約的日盤結算價，不使用每日最大成交量契約；"
            "結算價仍不保證是可成交價格。"
        )
    elif data_method == "day_session_adjacent_month_calendar_spread_settlement":
        market_data_limitation = (
            "- P&L 使用明確 near／next 契約的日盤結算價；"
            "結算價仍不保證是可成交的 Calendar Spread 價格。"
        )
    else:
        market_data_limitation = "- 每日最大成交量契約換月可能包含不可交易跳動。"
    lines.extend(
        [
            "",
            "## 完整期間",
            "",
            f"- 總報酬：{percent(baseline_metrics.get('total_return_price_normalized'))}",
            f"- Sharpe：{number(baseline_metrics.get('sharpe_zero_rate'))}",
            f"- 最大回撤：{percent(baseline_metrics.get('max_drawdown'))}",
            f"- 市場曝險：{percent(baseline_metrics.get('market_exposure_ratio'))}",
            f"- 現金比例：{percent(baseline_metrics.get('cash_ratio'))}",
            "",
            "## Regime 控制",
            "",
            f"- 禁止與 uncertain Regime 檢查：{sum(check.get('passed') is True for check in regime_checks)}／{len(regime_checks)} 通過。",
            f"- 禁止 Regime 曝險：{percent(baseline_metrics.get('forbidden_regime_exposure_ratio'))}",
            f"- uncertain Regime 曝險：{percent(baseline_metrics.get('uncertain_regime_exposure_ratio'))}",
            "",
            "## 未通過規則",
            "",
        ]
    )
    if failed:
        for check in failed:
            lines.append(
                f"- `{check.get('rule')}`"
                + (f"，Run `{check.get('run_id')}`" if check.get("run_id") else "")
            )
    else:
        lines.append("- 無。")
    lines.extend(
        [
            "",
            "## 已知限制",
            "",
            "- 價格正規化報酬不是以保證金或完整帳戶權益計算的資金報酬。",
            market_data_limitation,
            "- 本報告只整理既有 Tool Artifact，不新增投資理由或改寫 Validation Decision。",
            "",
        ]
    )
    return "\n".join(lines)


def build_readiness_report(readiness: dict, cycle: str) -> str:
    account = readiness.get("account_equity_model") or {}
    selection = readiness.get("selection_bias_model") or {}
    portfolio = readiness.get("portfolio_marginal_model") or {}
    failed_checks = [
        check for check in readiness.get("checks", []) if not check.get("passed")
    ]
    lines = [
        "---",
        f"report_id: {readiness['readiness_id']}",
        f"cycle_date: {cycle}",
        f"created_at: {readiness.get('created_at')}",
        "source_agent: Validation Agent",
        f"status: {readiness.get('decision')}",
        "---",
        "",
        f"# {readiness['strategy_id']} {readiness['strategy_version']} Paper Readiness 報告",
        "",
        "## 結論",
        "",
        f"- Readiness ID：`{readiness['readiness_id']}`",
        f"- 結果：`{readiness.get('decision')}`",
        f"- 生命週期效果：`{readiness.get('lifecycle_effect')}`；本報告不批准 Paper、Simulation、Live、資金或委託。",
        "",
        "## 帳戶權益與保證金研究情境",
        "",
        f"- 初始權益：{number(account.get('initial_equity_twd'))} 元",
        f"- 期末權益：{number(account.get('ending_equity_twd'))} 元",
        f"- 最低權益：{number(account.get('minimum_equity_twd'))} 元",
        f"- 帳戶總報酬：{percent(account.get('total_return_on_initial_equity'))}",
        f"- 年化 Sharpe：{number(account.get('annualized_sharpe_zero_rate'))}",
        f"- 最大帳戶回撤：{percent(account.get('maximum_drawdown'))}",
        f"- 最大保證金使用率：{percent(account.get('maximum_margin_utilization'))}",
        f"- 最差單日損益：{number(account.get('worst_daily_pnl_twd'))} 元",
        f"- 上述 {number(account.get('initial_equity_twd'))} 元為 Readiness 研究情境，不是已批准資本。",
        "",
        "## 多重測試與 Sharpe 校正",
        "",
        f"- 同策略／版本／完整樣本家族試驗數：{selection.get('family_trial_count', 'N/A')}",
        f"- 專案在原 Validation 前的 Backtest Artifact 數：{selection.get('project_backtest_artifact_count_before_validation', 'N/A')}",
        f"- 觀察 Sharpe：{number(selection.get('observed_sharpe'))}",
        f"- 預期最大 Sharpe：{number(selection.get('expected_maximum_sharpe'))}",
        f"- PSR（相對零）：{percent(selection.get('probabilistic_sharpe_ratio_vs_zero'))}",
        f"- DSR：{percent(selection.get('deflated_sharpe_ratio'))}",
        f"- 報酬偏態：{number(selection.get('skewness_population_moment'))}",
        f"- Pearson 峰態：{number(selection.get('pearson_kurtosis_population_moment'))}",
        f"- 專案整體 DSR 未計算原因：{selection.get('project_wide_dsr_not_computed_reason', 'N/A')}",
        "",
        "## Portfolio 邊際結果",
        "",
        f"- 目前 Portfolio：`{portfolio.get('existing_portfolio')}`",
        f"- 既有 Active Strategy 數：{portfolio.get('existing_active_strategy_count', 'N/A')}",
        f"- Candidate 邊際總報酬：{percent(portfolio.get('candidate_marginal_total_return'))}",
        f"- Candidate 邊際 Sharpe：{number(portfolio.get('candidate_marginal_sharpe'))}",
        f"- Candidate 邊際最大回撤：{percent(portfolio.get('candidate_marginal_max_drawdown'))}",
        f"- 與現金相關性：`N/A`；{portfolio.get('correlation_reason', '現金基準無可用相關性')}",
        "- Allocation Decision：無；Readiness Tool 不決定資金配置。",
        "",
        "## 未通過閘門",
        "",
        *(
            [
                (
                    f"- `{check.get('rule')}`：實際值 "
                    f"{display_value(check.get('actual'))}，門檻 {display_value(check.get('limit'))}，"
                    f"效果 `{check.get('failure_effect')}`"
                )
                for check in failed_checks
            ]
            if failed_checks
            else ["- 無。"]
        ),
        "",
        "## 下一步",
        "",
        "- 策略維持 `validated_candidate`。",
        "- 依凍結規則累積至少 252 個新完整交易日與 10 次完整往返的前瞻 Shadow Observation。",
        "- 達到門檻後只提交是否建立新 Validation Cycle 的人類決策，不自動升級至 Paper。",
        "",
        "## 限制",
        "",
        "- 本報告只整理並驗證既有 Readiness Artifact，不新增投資理由、不調整門檻，也不改寫 Validation。",
        "- 歷史分布高度非正態；PSR／DSR 已納入樣本偏態與峰態，但不能消除未來市場改變或模型風險。",
        "",
    ]
    return "\n".join(lines)


def find_stress_artifact(stress_id: str) -> tuple[Path, dict]:
    if not STRESS_ROOT.is_dir():
        raise CliError(2, "artifact_not_found", "Risk Stress Artifact 不存在")
    matches = []
    for path in sorted(STRESS_ROOT.glob("*.json")):
        value = load_json(path, "Risk Stress Artifact")
        if value.get("stress_id") == stress_id:
            matches.append((path.resolve(), value))
    if len(matches) != 1:
        code = "artifact_not_found" if not matches else "artifact_ambiguous"
        raise CliError(2, code, "Risk Stress ID 無法唯一定位")
    return matches[0]


def verified_stress_evidence(stress: dict) -> list[tuple[dict, Path]]:
    loaded = []
    for item in stress.get("evidence", []):
        path = ensure_inside_root(Path(str(item.get("path", ""))))
        if not path.is_file() or digest(path) != item.get("sha256"):
            raise CliError(4, "evidence_integrity_failed", "Risk Stress 證據雜湊驗證失敗")
        loaded.append((item, path))
    required = {"backtest_run", "execution_profile", "investment_mandate", "market_data"}
    present = {str(item.get("type")) for item, _ in loaded}
    if not required.issubset(present):
        raise CliError(4, "stress_evidence_missing", "Risk Stress 缺少必要證據")
    return loaded


def build_stress_report(stress: dict, cycle: str) -> str:
    account = stress.get("account_model") or {}
    stop = stress.get("protective_stop_model") or {}
    activity = stress.get("activity") or {}
    failed_checks = [item for item in stress.get("checks", []) if not item.get("passed")]
    lines = [
        "---",
        f"report_id: {stress['stress_id']}",
        f"cycle_date: {cycle}",
        f"created_at: {stress.get('created_at')}",
        "source_agent: Risk Agent",
        f"status: {stress.get('decision')}",
        "---",
        "",
        f"# {stress['strategy_id']} {stress['strategy_version']} 帳戶風險壓力報告",
        "",
        "## 結論",
        "",
        f"- Stress ID：`{stress['stress_id']}`",
        f"- 結果：`{stress.get('decision')}`",
        f"- 訊號商品／執行商品：`{stress.get('signal_product')}`／`{stress.get('execution_product')}`",
        "- 生命週期效果：無；本報告不批准 Paper、Simulation、Live、資金或委託。",
        "",
        "## 20 萬元帳戶情境",
        "",
        f"- 初始／期末／最低權益：{number(account.get('initial_equity_twd'))}／{number(account.get('ending_equity_twd'))}／{number(account.get('minimum_equity_twd'))} 元",
        f"- 總報酬：{percent(account.get('total_return'))}",
        f"- 最大峰谷回撤：{number(account.get('maximum_drawdown_twd'))} 元",
        f"- 最差單日損益：{number(account.get('worst_daily_pnl_twd'))} 元",
        f"- 最差單筆損益：{number(account.get('worst_trade_pnl_twd'))} 元",
        f"- 每口保證金／最高使用率：{number(account.get('estimated_margin_twd'))} 元／{percent(account.get('maximum_margin_utilization'))}",
        f"- 完整往返：{activity.get('round_trips', 'N/A')} 次；樣本 {activity.get('source_sample_start', 'N/A')} 至 {activity.get('source_sample_end', 'N/A')}",
        "",
        "## 保護停損壓力模型",
        "",
        f"- 預定最大損失：{number(stop.get('maximum_planned_loss_twd'))} 元",
        f"- 停損距離：{display_value(stop.get('stop_distance_points'))} 點",
        f"- 觸發停損：{display_value(stop.get('stop_triggered_trades'))} 筆",
        f"- 跳空超過預定損失：{display_value(stop.get('gap_overrun_trades'))} 筆",
        f"- 保守跳空成交：{display_value(stop.get('conservative_gap_fill'))}",
        "",
        "## 未通過風險界線",
        "",
        *(
            [
                f"- `{item.get('rule')}`：實際值 {display_value(item.get('actual'))}，界線 {display_value(item.get('limit'))}"
                for item in failed_checks
            ]
            if failed_checks
            else ["- 無。"]
        ),
        "",
        "## 治理判斷",
        "",
        "- 即使進場前停損距離符合預定損失，隔夜跳空仍可能使實際損失超過界線。",
        "- Risk Tool 的拒絕不可由 Agent 覆寫；不得用歷史總報酬抵銷單日風險違規。",
        "- 若要改變帳戶風險界線、持倉時段或商品類型，必須建立新的人類決策與新一輪驗證。",
        "",
        "## 限制",
        "",
        "- 本報告重述既有 Risk Tool Artifact；不重算、不調參，也不改寫策略生命週期。",
        "- 歷史壓力結果不保證未來最壞情境，跳空可能比樣本更大。",
        "",
    ]
    return "\n".join(lines)


def command_daily(args: argparse.Namespace):
    cycle = parse_cycle(args.cycle)
    daily_root = REPORT_ROOT / cycle
    report_paths = []
    if daily_root.is_dir():
        report_paths.extend(
            path
            for path in sorted(daily_root.glob("*.md"))
            if not path.name.startswith("daily-summary-")
        )
    risk_report_root = RISK_REPORT_ROOT / cycle
    if risk_report_root.is_dir():
        report_paths.extend(sorted(risk_report_root.glob("*.md")))
    run_paths = (
        sorted(RUN_ROOT.glob(f"{cycle}-*.yaml"))
        + sorted(RUN_ROOT.glob(f"{cycle}-*.yml"))
        if RUN_ROOT.is_dir()
        else []
    )
    reports = []
    for path in report_paths:
        metadata = markdown_frontmatter(path)
        reports.append(
            {
                "report_id": metadata.get("report_id"),
                "source_agent": metadata.get("source_agent", "unknown"),
                "status": str(metadata.get("status", "unknown")),
                "path": str(path),
            }
        )
    runs = []
    for path in run_paths:
        value = load_yaml(path, "Run")
        runs.append(
            {
                "run_id": value.get("run_id"),
                "workflow": value.get("workflow"),
                "status": str(value.get("status", "unknown")),
                "path": str(path),
            }
        )
    pending = decision_records("pending")
    resolved_pending = resolved_decision_history("pending")
    sources = (
        report_paths
        + run_paths
        + [Path(item["path"]) for item in pending]
        + [
            Path(item["superseded_by"]["path"])
            for item in resolved_pending
        ]
    )
    fingerprint = source_fingerprint(sources)
    target = daily_root / f"daily-summary-{fingerprint[:12]}.md"
    lines = [
        "---",
        f"report_id: daily-summary-{cycle}-{fingerprint[:12]}",
        f"cycle_date: {cycle}",
        f"created_at: {cycle}T00:00:00+08:00",
        "source_agent: Report Tool",
        "status: completed",
        "---",
        "",
        f"# {cycle} 每日 Artifact 摘要",
        "",
        "## Tool 事實",
        "",
        f"- 來源報告：{len(reports)}",
        f"- Workflow Run：{len(runs)}",
        f"- 待決策：{len(pending)}",
        f"- 來源指紋：`{fingerprint}`",
        "",
        "## 來源報告",
        "",
        "| Report ID | 來源 Agent | 狀態 | Artifact |",
        "|---|---|---|---|",
    ]
    for item in reports:
        lines.append(
            f"| {item['report_id'] or 'N/A'} | {item['source_agent']} | "
            f"{item['status']} | `{Path(item['path']).name}` |"
        )
    if not reports:
        lines.append("| N/A | N/A | N/A | 無 |")
    lines.extend(
        [
            "",
            "## Workflow Run",
            "",
            "| Run ID | Workflow | 狀態 |",
            "|---|---|---|",
        ]
    )
    for item in runs:
        lines.append(
            f"| {item['run_id'] or 'N/A'} | {item['workflow'] or 'N/A'} | {item['status']} |"
        )
    if not runs:
        lines.append("| N/A | N/A | 無 |")
    lines.extend(["", "## 待決策", ""])
    if pending:
        for item in pending:
            lines.append(
                f"- `{item['decision_id'] or Path(item['path']).stem}`：{item['status']}"
            )
    else:
        lines.append("- 無。")
    lines.extend(
        [
            "",
            "## 未知事項",
            "",
            "- 本報告不推測未寫入 Artifact 的投資理由、績效或批准狀態。",
            "",
        ]
    )
    immutable_write(target, "\n".join(lines))
    return output(
        "daily",
        data={
            "cycle": cycle,
            "report_count": len(reports),
            "run_count": len(runs),
            "pending_decision_count": len(pending),
            "artifact": str(target),
            "sha256": digest(target),
            "source_fingerprint": fingerprint,
        },
        evidence=[
            {"type": "source_artifact", "path": str(path), "sha256": digest(path)}
            for path in sources
        ],
    ), 0


def artifact_evidence_items(value: dict[str, Any]) -> list[dict[str, Any]]:
    candidates: list[Any] = []
    if isinstance(value.get("evidence"), list):
        candidates.extend(value["evidence"])
    tool_evidence = value.get("tool_evidence")
    if isinstance(tool_evidence, dict):
        candidates.extend(tool_evidence.values())
    regime_spec = value.get("regime_spec")
    if isinstance(regime_spec, dict):
        candidates.append(regime_spec)
    result = []
    seen = set()
    for item in candidates:
        if not isinstance(item, dict):
            continue
        key = (
            str(item.get("path", "")),
            str(item.get("data_path", "")),
            str(item.get("sha256", "")),
        )
        if not key[2] or (not key[0] and not key[1]) or key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def audit_evidence_hashes(checks: list[dict[str, Any]]) -> None:
    workspace = ROOT / "workspace"
    if not workspace.is_dir():
        return
    for path in sorted(workspace.rglob("*.json")):
        try:
            value = load_json(path, "JSON Artifact")
        except CliError as exc:
            checks.append(
                {
                    "rule": "json_parse",
                    "path": str(path),
                    "passed": False,
                    "message": exc.message,
                }
            )
            continue
        for item in artifact_evidence_items(value):
            expected = item.get("sha256") if isinstance(item, dict) else None
            candidate = (
                item.get("data_path") or item.get("path")
                if isinstance(item, dict)
                else None
            )
            if not expected or not candidate:
                continue
            evidence_path = ensure_inside_root(Path(str(candidate)))
            passed = evidence_path.is_file() and digest(evidence_path) == expected
            resolved_path = evidence_path if passed else None
            if (
                not passed
                and evidence_path.name == "current-task.yaml"
            ):
                archive_root = ROOT / "workspace" / "context" / "tasks"
                for archived in sorted(archive_root.glob("*.yaml")):
                    if digest(archived) == expected:
                        passed = True
                        resolved_path = archived
                        break
            if not passed:
                archive_root = ROOT / "workspace" / "archive" / "evidence"
                for archived in sorted(archive_root.glob(f"{expected}.*")):
                    if archived.is_file() and digest(archived) == expected:
                        passed = True
                        resolved_path = archived
                        break
            created_at = str(value.get("created_at", ""))
            blocking = not created_at or created_at >= AUDIT_ENFORCED_AT
            checks.append(
                {
                    "rule": "evidence_sha256",
                    "path": str(path),
                    "evidence_path": str(evidence_path),
                    "resolved_path": (
                        str(resolved_path)
                        if resolved_path is not None
                        else None
                    ),
                    "passed": passed,
                    "blocking": blocking,
                    "classification": (
                        "current_integrity"
                        if blocking
                        else "legacy_pre_audit_integrity"
                    ),
                }
            )


def audit_event_chains(checks: list[dict[str, Any]], cycle: str) -> None:
    execution_root = ROOT / "workspace" / "broker" / "executions"
    if not execution_root.is_dir():
        return
    for directory in sorted(path for path in execution_root.iterdir() if path.is_dir()):
        event_paths = sorted((directory / "events").glob("*.json"))
        if not event_paths:
            continue
        events = [load_json(path, "Execution Event") for path in event_paths]
        if not any(str(event.get("created_at", "")).startswith(cycle) for event in events):
            continue
        previous_hash = None
        contiguous = True
        for expected_sequence, (path, event) in enumerate(
            zip(event_paths, events),
            start=1,
        ):
            if event.get("sequence") != expected_sequence:
                contiguous = False
            if expected_sequence == 1:
                if event.get("previous_event_sha256") not in (None, ""):
                    contiguous = False
            elif event.get("previous_event_sha256") != previous_hash:
                contiguous = False
            previous_hash = digest(path)
        checks.append(
            {
                "rule": "execution_event_hash_chain",
                "client_order_id": directory.name,
                "event_count": len(event_paths),
                "passed": contiguous,
                "blocking": True,
                "last_event_sha256": previous_hash,
            }
        )


def memory_source_path(path_value: Any) -> Path:
    candidate = Path(str(path_value))
    if not candidate.is_absolute():
        candidate = ROOT / candidate
    return ensure_inside_root(candidate)


def audit_memory_artifacts(checks: list[dict[str, Any]]) -> None:
    memory_root = ROOT / "workspace" / "memory"
    if not memory_root.is_dir():
        return
    index_root = memory_root / "indexes"
    for path in sorted(index_root.rglob("*.json")) if index_root.is_dir() else []:
        try:
            value = load_json(path, "Memory Index")
            cutoff = datetime.fromisoformat(str(value.get("as_of", "")).replace("Z", "+00:00"))
            if cutoff.tzinfo is None or cutoff.utcoffset() is None:
                raise ValueError("Memory Index as_of缺少時區")
            sources = value.get("sources")
            if (
                value.get("memory_index_schema_version") != 1
                or not isinstance(sources, list)
            ):
                raise ValueError("Memory Index格式無效")
            seen: set[str] = set()
            valid = True
            message = None
            for item in sources:
                if not isinstance(item, dict):
                    valid = False
                    message = "Memory Index來源格式無效"
                    break
                source_value = item.get("path")
                expected = str(item.get("sha256", "")).lower()
                known_at = datetime.fromisoformat(
                    str(item.get("knowledge_time", "")).replace("Z", "+00:00")
                )
                source = memory_source_path(source_value)
                relative = str(source.relative_to(ROOT.resolve())).replace("\\", "/")
                if (
                    relative in seen
                    or "workspace/memory/" in relative
                    or len(expected) != 64
                    or not source.is_file()
                    or digest(source) != expected
                    or known_at.tzinfo is None
                    or known_at.utcoffset() is None
                    or known_at > cutoff
                ):
                    valid = False
                    message = f"Memory Index來源完整性失敗：{relative}"
                    break
                seen.add(relative)
            checks.append(
                {
                    "rule": "memory_index_integrity",
                    "path": str(path),
                    "source_count": len(sources),
                    "passed": valid,
                    "blocking": True,
                    "message": message,
                }
            )
        except (CliError, OSError, TypeError, ValueError) as exc:
            checks.append(
                {
                    "rule": "memory_index_integrity",
                    "path": str(path),
                    "passed": False,
                    "blocking": True,
                    "message": str(exc),
                }
            )
    recall_root = memory_root / "recalls"
    for path in sorted(recall_root.rglob("*.json")) if recall_root.is_dir() else []:
        try:
            value = load_json(path, "Memory Recall")
            cutoff = datetime.fromisoformat(str(value.get("as_of", "")).replace("Z", "+00:00"))
            index = value.get("index")
            results = value.get("results")
            valid = (
                value.get("memory_recall_schema_version") == 1
                and cutoff.tzinfo is not None
                and cutoff.utcoffset() is not None
                and value.get("authority_effect") == "none"
                and value.get("investment_decision") is False
                and value.get("risk_approval") is False
                and value.get("execution_authorization") is False
                and isinstance(index, dict)
                and isinstance(results, list)
            )
            if valid:
                index_path = memory_source_path(index.get("path"))
                expected_index = str(index.get("sha256", "")).lower()
                valid = (
                    index_path.is_file()
                    and len(expected_index) == 64
                    and digest(index_path) == expected_index
                )
            if valid:
                for item in results:
                    source = memory_source_path(item.get("path"))
                    expected = str(item.get("sha256", "")).lower()
                    known_at = datetime.fromisoformat(
                        str(item.get("knowledge_time", "")).replace("Z", "+00:00")
                    )
                    if (
                        not source.is_file()
                        or len(expected) != 64
                        or digest(source) != expected
                        or known_at.tzinfo is None
                        or known_at.utcoffset() is None
                        or known_at > cutoff
                    ):
                        valid = False
                        break
            checks.append(
                {
                    "rule": "memory_recall_integrity",
                    "path": str(path),
                    "result_count": len(results) if isinstance(results, list) else None,
                    "passed": valid,
                    "blocking": True,
                    "message": None if valid else "Memory Recall來源、時間或權限標記無效",
                }
            )
        except (CliError, OSError, TypeError, ValueError) as exc:
            checks.append(
                {
                    "rule": "memory_recall_integrity",
                    "path": str(path),
                    "passed": False,
                    "blocking": True,
                    "message": str(exc),
                }
            )
    lesson_root = memory_root / "lessons" / "proposed"
    for path in sorted(lesson_root.glob("*.json")) if lesson_root.is_dir() else []:
        try:
            value = load_json(path, "Memory Lesson")
            authority = value.get("authority_effect")
            sources = value.get("sources")
            valid = (
                value.get("memory_schema_version") == 1
                and value.get("created_by") == "Memory Agent"
                and value.get("status") == "proposed"
                and isinstance(authority, dict)
                and authority
                and all(item is False for item in authority.values())
                and isinstance(sources, list)
                and bool(sources)
            )
            if valid:
                for item in sources:
                    source = memory_source_path(item.get("path"))
                    expected = str(item.get("sha256", "")).lower()
                    if (
                        not source.is_file()
                        or len(expected) != 64
                        or digest(source) != expected
                    ):
                        valid = False
                        break
            checks.append(
                {
                    "rule": "memory_lesson_integrity",
                    "path": str(path),
                    "passed": valid,
                    "blocking": True,
                    "message": None if valid else "Memory Lesson來源或權限標記無效",
                }
            )
        except (CliError, OSError, TypeError, ValueError) as exc:
            checks.append(
                {
                    "rule": "memory_lesson_integrity",
                    "path": str(path),
                    "passed": False,
                    "blocking": True,
                    "message": str(exc),
                }
            )


def audit_active_task_selection(checks: list[dict[str, Any]]) -> None:
    selector_path = ROOT / "workspace" / "context" / "active-task.yaml"
    mirror_path = ROOT / "workspace" / "context" / "current-task.yaml"
    if not selector_path.exists() and not mirror_path.exists():
        return
    try:
        selector = load_yaml(selector_path, "Active Task Selector")
        selected_raw = selector.get("path")
        expected_hash = selector.get("sha256")
        selected_candidate = Path(str(selected_raw))
        if not selected_candidate.is_absolute():
            selected_candidate = ROOT / selected_candidate
        selected_path = ensure_inside_root(selected_candidate)
        selected_exists = selected_path.is_file()
        selected_hash = digest(selected_path) if selected_exists else None
        mirror_exists = mirror_path.is_file()
        mirror_hash = digest(mirror_path) if mirror_exists else None
        passed = (
            selector.get("status") == "active"
            and isinstance(expected_hash, str)
            and len(expected_hash) == 64
            and selected_exists
            and selected_hash == expected_hash
            and mirror_exists
            and mirror_hash == expected_hash
            and selected_path.read_bytes() == mirror_path.read_bytes()
        )
        checks.append(
            {
                "rule": "active_task_selection_integrity",
                "selector_path": str(selector_path),
                "selected_path": str(selected_path),
                "expected_sha256": expected_hash,
                "selected_sha256": selected_hash,
                "mirror_path": str(mirror_path),
                "mirror_sha256": mirror_hash,
                "passed": passed,
                "blocking": True,
                "message": (
                    None
                    if passed
                    else "活動任務Selector、版本化Context與current-task鏡像必須完全一致"
                ),
            }
        )
    except (CliError, OSError, TypeError, ValueError) as exc:
        checks.append(
            {
                "rule": "active_task_selection_integrity",
                "selector_path": str(selector_path),
                "mirror_path": str(mirror_path),
                "passed": False,
                "blocking": True,
                "message": str(exc),
            }
        )


def audit_notification_receipts(checks: list[dict[str, Any]]) -> None:
    if not NOTIFICATION_RECEIPT_ROOT.is_dir():
        return
    for path in sorted(NOTIFICATION_RECEIPT_ROOT.glob("*.json")):
        try:
            receipt = load_json(path, "Alert送達回執")
            outbox = receipt.get("outbox")
            valid = (
                receipt.get("receipt_schema_version") == 1
                and receipt.get("provider") == "gmail_oauth_connector"
                and receipt.get("recipient_alias") == "fund_manager"
                and receipt.get("contains_recipient_address") is False
                and receipt.get("delivery_status") == "connector_accepted"
                and isinstance(receipt.get("connector_message_id_sha256"), str)
                and len(receipt["connector_message_id_sha256"]) == 64
                and isinstance(outbox, dict)
            )
            outbox_path = None
            if valid:
                outbox_path = ensure_inside_root(Path(str(outbox.get("path", ""))))
                outbox_value = (
                    load_json(outbox_path, "Alert Outbox")
                    if outbox_path.is_file()
                    else {}
                )
                valid = (
                    outbox_path.parent == NOTIFICATION_ROOT.resolve()
                    and outbox_path.is_file()
                    and digest(outbox_path) == outbox.get("sha256")
                    and outbox_value.get("alert_id") == receipt.get("alert_id")
                    and outbox_value.get("recipient_alias") == "fund_manager"
                    and outbox_value.get("contains_recipient_address") is False
                    and "@" not in json.dumps(receipt, ensure_ascii=False)
                )
            checks.append(
                {
                    "rule": "notification_delivery_receipt_integrity",
                    "path": str(path),
                    "outbox_path": str(outbox_path) if outbox_path else None,
                    "passed": valid,
                    "blocking": True,
                    "message": None if valid else "Alert送達回執或Outbox完整性失敗",
                }
            )
        except (CliError, OSError, TypeError, ValueError) as exc:
            checks.append(
                {
                    "rule": "notification_delivery_receipt_integrity",
                    "path": str(path),
                    "passed": False,
                    "blocking": True,
                    "message": str(exc),
                }
            )


def audit_ai_cost_reports(checks: list[dict[str, Any]]) -> None:
    cost_report_root = ROOT / "reports" / "cost"
    if not cost_report_root.is_dir():
        return
    for path in sorted(cost_report_root.rglob("*.json")):
        try:
            report = load_json(path, "AI Cost Report")
            evidence_items = report.get("evidence", [])
            if not isinstance(evidence_items, list):
                evidence_items = []
            report_created_at = datetime.fromisoformat(
                str(report.get("created_at", "")).replace("Z", "+00:00")
            )
            if report_created_at.tzinfo is None:
                raise ValueError("AI Cost Report建立時間缺少時區")
            versioned_policy_types = {
                "active_ai_cost_policy_selector": "ai_cost_policy",
                "active_model_routing_policy_selector": "model_routing_policy",
            }
            selector_paths = {
                "active_ai_cost_policy_selector": (
                    ROOT / "rules" / "active-ai-cost-policy.yaml"
                ).resolve(),
                "active_model_routing_policy_selector": (
                    ROOT / "rules" / "active-model-routing-policy.yaml"
                ).resolve(),
            }
            superseded_selectors: list[str] = []
            evidence_valid = True
            for item in evidence_items:
                if not isinstance(item, dict):
                    evidence_valid = False
                    break
                evidence_path = ensure_inside_root(Path(str(item.get("path", ""))))
                if evidence_path.is_file() and digest(evidence_path) == item.get(
                    "sha256"
                ):
                    continue
                evidence_type = item.get("type")
                historical_policy_type = versioned_policy_types.get(
                    str(evidence_type)
                )
                if (
                    historical_policy_type is None
                    or evidence_path != selector_paths.get(str(evidence_type))
                    or not evidence_path.is_file()
                ):
                    evidence_valid = False
                    break
                selector = load_yaml(evidence_path, "目前活動Policy Selector")
                selected_at = datetime.fromisoformat(
                    str(selector.get("selected_at", "")).replace("Z", "+00:00")
                )
                if (
                    selected_at.tzinfo is None
                    or selected_at <= report_created_at
                    or selector.get("status") != "active"
                ):
                    evidence_valid = False
                    break
                historical_items = [
                    candidate
                    for candidate in evidence_items
                    if isinstance(candidate, dict)
                    and candidate.get("type") == historical_policy_type
                ]
                if len(historical_items) != 1:
                    evidence_valid = False
                    break
                historical_item = historical_items[0]
                historical_path = ensure_inside_root(
                    Path(str(historical_item.get("path", "")))
                )
                if (
                    not historical_path.is_file()
                    or digest(historical_path) != historical_item.get("sha256")
                ):
                    evidence_valid = False
                    break
                historical_policy = load_yaml(
                    historical_path,
                    "AI Cost Report歷史版本Policy",
                )
                selector_policy_id = selector.get("policy_id")
                if (
                    selector_policy_id is not None
                    and historical_policy.get("policy_id") != selector_policy_id
                ):
                    evidence_valid = False
                    break
                superseded_selectors.append(str(evidence_type))
            provider_usage = report.get("provider_usage", {})
            unavailable_valid = (
                provider_usage.get("status") != "unavailable"
                or all(
                    provider_usage.get(field) is None
                    for field in (
                        "input_tokens",
                        "output_tokens",
                        "billed_amount",
                        "currency",
                    )
                )
            )
            valid = (
                report.get("ai_cost_report_schema_version") == 1
                and report.get("authority_effect") == "none"
                and report.get("investment_decision") is False
                and report.get("risk_approval") is False
                and report.get("execution_authorization") is False
                and report.get("route_match") is True
                and isinstance(report.get("hard_limit_breaches"), list)
                and not report["hard_limit_breaches"]
                and evidence_valid
                and unavailable_valid
            )
            checks.append(
                {
                    "rule": "ai_cost_report_integrity",
                    "path": str(path),
                    "passed": valid,
                    "blocking": True,
                    "superseded_selector_evidence": superseded_selectors,
                    "message": None if valid else "AI Cost Report完整性或成本治理閘門失敗",
                }
            )
        except (CliError, OSError, TypeError, ValueError) as exc:
            checks.append(
                {
                    "rule": "ai_cost_report_integrity",
                    "path": str(path),
                    "passed": False,
                    "blocking": True,
                    "message": str(exc),
                }
            )


def command_audit(args: argparse.Namespace):
    cycle = parse_cycle(args.cycle)
    checks: list[dict[str, Any]] = []
    yaml_paths = []
    for base in (RUN_ROOT, ROOT / "workspace" / "context" / "tasks"):
        if base.is_dir():
            yaml_paths.extend(sorted(base.glob(f"*{cycle}*.yaml")))
            yaml_paths.extend(sorted(base.glob(f"*{cycle}*.yml")))
    for path in yaml_paths:
        try:
            load_yaml(path, "YAML Artifact")
            passed = True
            message = None
        except CliError as exc:
            passed = False
            message = exc.message
        checks.append(
            {
                "rule": "yaml_parse",
                "path": str(path),
                "passed": passed,
                "blocking": True,
                "message": message,
            }
        )
    audit_evidence_hashes(checks)
    audit_event_chains(checks, cycle)
    audit_memory_artifacts(checks)
    audit_active_task_selection(checks)
    audit_notification_receipts(checks)
    audit_ai_cost_reports(checks)
    env_files = [
        path
        for path in ROOT.rglob(".env*")
        if path.is_file() and ".git" not in path.parts
    ]
    checks.append(
        {
            "rule": "no_env_files",
            "actual": [str(path) for path in env_files],
            "limit": [],
            "passed": not env_files,
            "blocking": True,
        }
    )
    unresolved = [item for item in checks if not item.get("passed")]
    blocking_failures = [
        item
        for item in unresolved
        if item.get("blocking", True)
    ]
    legacy_gaps = [
        item
        for item in unresolved
        if not item.get("blocking", True)
    ]
    passed = not blocking_failures
    identity = hashlib.sha256(
        json.dumps(checks, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    artifact = {
        "schema_version": "1",
        "audit_id": f"audit-{cycle}-{identity[:12]}",
        "cycle": cycle,
        "created_at": now(),
        "status": (
            "passed_with_legacy_gaps"
            if passed and legacy_gaps
            else ("passed" if passed else "failed")
        ),
        "checks": checks,
    }
    target = AUDIT_ROOT / cycle / f"audit-{identity[:12]}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        existing = load_json(target, "Audit Artifact")
        artifact["created_at"] = existing.get("created_at")
        if existing != artifact:
            raise CliError(7, "report_conflict", "既有 Audit 不可覆寫")
    else:
        target.write_text(
            json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    failures = blocking_failures
    return output(
        "audit",
        status="ok" if passed else "failed",
        data={
            "cycle": cycle,
            "passed": passed,
            "check_count": len(checks),
            "failure_count": len(failures),
            "failures": failures[:20],
            "failures_truncated": len(failures) > 20,
            "legacy_gap_count": len(legacy_gaps),
            "legacy_gaps": legacy_gaps[:20],
            "legacy_gaps_truncated": len(legacy_gaps) > 20,
            "artifact": str(target),
            "sha256": digest(target),
        },
    ), 0 if passed else 5


def command_decisions(args: argparse.Namespace):
    records = decision_records(args.status)
    resolved = resolved_decision_history(args.status)
    evidence_by_path = {
        item["path"]: {
            "type": "decision",
            "path": item["path"],
            "sha256": item["sha256"],
        }
        for item in records
    }
    for item in resolved:
        evidence_by_path[item["path"]] = {
            "type": "superseded_decision_history",
            "path": item["path"],
            "sha256": item["sha256"],
        }
        resolver = item["superseded_by"]
        evidence_by_path[resolver["path"]] = {
            "type": "superseding_decision",
            "path": resolver["path"],
            "sha256": resolver["sha256"],
        }
    return output(
        "decisions",
        data={
            "status_filter": args.status,
            "count": len(records),
            "decisions": records,
            "superseded_history_count": len(resolved),
            "superseded_history": resolved,
        },
        evidence=list(evidence_by_path.values()),
    ), 0


def command_tool_gaps(args: argparse.Namespace):
    records = tool_gap_records(args.status)
    evidence = []
    for record in records:
        evidence.append(
            {
                "type": "tool_gap",
                "path": record["path"],
                "sha256": record["sha256"],
            }
        )
        resolution = record.get("resolution")
        if isinstance(resolution, dict):
            evidence.append(
                {
                    "type": "tool_gap_resolution",
                    "path": resolution["path"],
                    "sha256": resolution["sha256"],
                }
            )
    return output(
        "tool-gaps",
        data={
            "status_filter": args.status,
            "count": len(records),
            "tool_gaps": records,
        },
        evidence=evidence,
    ), 0


def command_agent_performance(args: argparse.Namespace):
    start = date.fromisoformat(parse_cycle(args.date_from))
    end = date.fromisoformat(parse_cycle(args.date_to))
    if end < start:
        raise CliError(2, "date_range_invalid", "to 不可早於 from")
    handoff_counts: Counter[str] = Counter()
    status_counts: Counter[str] = Counter()
    evidence = []
    if HANDOFF_ROOT.is_dir():
        for path in sorted(HANDOFF_ROOT.glob("*.md")):
            metadata = markdown_frontmatter(path)
            raw_day = metadata.get("cycle_date") or str(metadata.get("created_at", ""))[:10]
            try:
                event_day = date.fromisoformat(str(raw_day))
            except ValueError:
                continue
            if not start <= event_day <= end:
                continue
            source = str(metadata.get("from_agent", "unknown"))
            status = str(metadata.get("status", "unknown"))
            handoff_counts[source] += 1
            status_counts[status] += 1
            evidence.append(
                {"type": "handoff", "path": str(path), "sha256": digest(path)}
            )
    return output(
        "agent-performance",
        data={
            "from": start.isoformat(),
            "to": end.isoformat(),
            "measurement": "Artifact 活動統計，不是投資績效評分",
            "handoff_count": sum(handoff_counts.values()),
            "handoffs_by_source_agent": dict(sorted(handoff_counts.items())),
            "handoffs_by_status": dict(sorted(status_counts.items())),
        },
        evidence=evidence,
    ), 0


def command_ai_cost(args: argparse.Namespace):
    observation_path = ensure_inside_root(Path(args.observation))
    observation = load_yaml(observation_path, "AI Cost Observation")
    if observation.get("ai_cost_observation_schema_version") != 1:
        raise CliError(2, "ai_cost_schema_invalid", "ai_cost_observation_schema_version必須是1")

    cycle = parse_cycle(str(observation.get("cycle", "")))
    for field in ("observation_id", "workflow_id"):
        if not isinstance(observation.get(field), str) or not observation[field]:
            raise CliError(2, "ai_cost_observation_incomplete", f"{field}不可為空")
    recorded_at_value = observation.get("recorded_at")
    try:
        recorded_at = (
            recorded_at_value
            if isinstance(recorded_at_value, datetime)
            else datetime.fromisoformat(str(recorded_at_value))
        )
    except (TypeError, ValueError) as exc:
        raise CliError(2, "ai_cost_recorded_at_invalid", "recorded_at必須是含時區時間") from exc
    if recorded_at.tzinfo is None or recorded_at.utcoffset() is None:
        raise CliError(2, "ai_cost_recorded_at_invalid", "recorded_at必須包含時區")

    (
        cost_selector_path,
        _,
        cost_policy_path,
        cost_policy,
    ) = verified_active_policy("rules/active-ai-cost-policy.yaml", "AI Cost Policy")
    (
        model_selector_path,
        _,
        model_policy_path,
        model_policy,
    ) = verified_active_policy(
        "rules/active-model-routing-policy.yaml",
        "Model Routing Policy",
    )

    cost_binding = observation.get("cost_policy")
    model_binding = observation.get("model_routing_policy")
    if not isinstance(cost_binding, dict) or not isinstance(model_binding, dict):
        raise CliError(2, "ai_cost_policy_binding_missing", "Observation缺少Policy綁定")
    if (
        ensure_inside_root(ROOT / str(cost_binding.get("path", ""))) != cost_policy_path
        or cost_binding.get("sha256") != digest(cost_policy_path)
        or ensure_inside_root(ROOT / str(model_binding.get("path", ""))) != model_policy_path
        or model_binding.get("sha256") != digest(model_policy_path)
    ):
        raise CliError(4, "ai_cost_policy_binding_failed", "Observation的Policy路徑或雜湊不符")

    route = observation.get("route")
    if not isinstance(route, dict):
        raise CliError(2, "ai_cost_route_missing", "Observation缺少模型路由")
    route_scope = route.get("scope")
    route_key = route.get("key")
    route_catalog_name = {
        "agent": "agent_routes",
        "automation": "composite_automation_routes",
    }.get(route_scope)
    if route_catalog_name is None or not isinstance(route_key, str) or not route_key:
        raise CliError(2, "ai_cost_route_invalid", "route scope或key無效")
    route_catalog = model_policy.get(route_catalog_name)
    expected_route = (
        route_catalog.get(route_key)
        if isinstance(route_catalog, dict)
        else None
    )
    if not isinstance(expected_route, dict):
        raise CliError(2, "ai_cost_route_unknown", "活動Model Routing Policy沒有此路由")
    route_match = (
        route.get("model") == expected_route.get("model")
        and route.get("reasoning_effort") == expected_route.get("reasoning_effort")
    )

    operating_state = observation.get("operating_state")
    if operating_state not in (
        "normal",
        "no_exposure",
        "failed_gate",
        "emergency_risk_reduction",
    ):
        raise CliError(2, "ai_cost_operating_state_invalid", "operating_state無效")

    provider_usage = observation.get("provider_usage")
    if not isinstance(provider_usage, dict):
        raise CliError(2, "ai_cost_provider_usage_missing", "Observation缺少Provider Usage")
    provider_status = provider_usage.get("status")
    provider_evidence: list[dict[str, Any]] = []
    if provider_status == "unavailable":
        if any(
            provider_usage.get(field) is not None
            for field in (
                "input_tokens",
                "output_tokens",
                "billed_amount",
                "currency",
            )
        ) or provider_usage.get("evidence") not in ([], None):
            raise CliError(
                4,
                "ai_cost_unavailable_values_forbidden",
                "Provider Usage unavailable時Token、金額、幣別與Evidence必須為空",
            )
    elif provider_status == "measured":
        input_tokens = nonnegative_integer(
            provider_usage.get("input_tokens"),
            "input_tokens",
        )
        output_tokens = nonnegative_integer(
            provider_usage.get("output_tokens"),
            "output_tokens",
        )
        billed_amount = provider_usage.get("billed_amount")
        currency = provider_usage.get("currency")
        raw_evidence = provider_usage.get("evidence")
        if (
            not isinstance(billed_amount, (int, float))
            or isinstance(billed_amount, bool)
            or billed_amount < 0
            or not isinstance(currency, str)
            or not currency
            or not isinstance(raw_evidence, list)
            or not raw_evidence
        ):
            raise CliError(2, "ai_cost_measured_values_invalid", "Measured Usage欄位不完整")
        for item in raw_evidence:
            if not isinstance(item, dict):
                raise CliError(2, "ai_cost_usage_evidence_invalid", "Usage Evidence格式無效")
            path = ensure_inside_root(Path(str(item.get("path", ""))))
            if not path.is_file() or digest(path) != item.get("sha256"):
                raise CliError(4, "ai_cost_usage_evidence_failed", "Usage Evidence雜湊驗證失敗")
            provider_evidence.append(
                {"type": "provider_usage", "path": str(path), "sha256": digest(path)}
            )
        provider_usage = {
            **provider_usage,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
        }
    else:
        raise CliError(2, "ai_cost_provider_status_invalid", "Provider Usage status無效")

    proxy = observation.get("proxy_usage")
    required_proxy_fields = (
        "cli_calls",
        "external_capability_calls",
        "unplanned_retries",
        "idea_briefs",
        "formal_candidates",
        "backtest_runs",
        "normal_email_notifications",
        "anomaly_email_notifications",
    )
    if not isinstance(proxy, dict):
        raise CliError(2, "ai_cost_proxy_missing", "Observation缺少Proxy Usage")
    normalized_proxy = {
        field: nonnegative_integer(proxy.get(field), field)
        for field in required_proxy_fields
    }

    controls = observation.get("controls")
    if not isinstance(controls, dict):
        raise CliError(2, "ai_cost_controls_missing", "Observation缺少成本控制聲明")
    for field in (
        "deterministic_cli_first",
        "state_driven_short_circuit_applied",
        "cost_based_model_downgrade_used",
    ):
        if not isinstance(controls.get(field), bool):
            raise CliError(2, "ai_cost_controls_invalid", f"{field}必須是布林值")

    outcome = observation.get("outcome")
    if (
        not isinstance(outcome, dict)
        or outcome.get("status") not in ("completed", "failed", "stopped", "waiting")
        or outcome.get("quality_gate") not in ("passed", "rejected", "not_applicable")
        or outcome.get("safety_gate") not in ("passed", "rejected", "not_applicable")
    ):
        raise CliError(2, "ai_cost_outcome_invalid", "Outcome欄位無效")
    if (
        observation.get("authority_effect") != "none"
        or observation.get("investment_decision") is not False
        or observation.get("risk_approval") is not False
        or observation.get("execution_authorization") is not False
    ):
        raise CliError(4, "ai_cost_authority_forbidden", "AI Cost Observation不得取得投資或執行權")

    hard_limits = cost_policy.get("operational_hard_limits", {})
    global_limits = hard_limits.get("global", {})
    breaches: list[str] = []
    if not route_match:
        breaches.append("model_route_mismatch")
    if controls.get("cost_based_model_downgrade_used"):
        breaches.append("cost_based_model_downgrade_forbidden")
    if normalized_proxy["unplanned_retries"] > int(
        global_limits.get("maximum_unplanned_retries", 0)
    ):
        breaches.append("unplanned_retries_exceeded")
    if normalized_proxy["normal_email_notifications"] > int(
        global_limits.get("maximum_normal_email_notifications", 0)
    ):
        breaches.append("normal_email_notifications_exceeded")
    if operating_state == "no_exposure":
        no_exposure_limit = int(
            hard_limits.get("no_exposure", {}).get(
                "maximum_external_capability_calls",
                0,
            )
        )
        if normalized_proxy["external_capability_calls"] > no_exposure_limit:
            breaches.append("no_exposure_external_calls_exceeded")
    if route_key == "autonomous_nightly_research":
        research_limits = hard_limits.get("autonomous_nightly_research", {})
        if normalized_proxy["idea_briefs"] > int(
            research_limits.get("maximum_idea_briefs", 0)
        ):
            breaches.append("research_idea_briefs_exceeded")
        if normalized_proxy["formal_candidates"] > int(
            research_limits.get("maximum_formal_candidates", 0)
        ):
            breaches.append("research_formal_candidates_exceeded")

    evidence = [
        {"type": "ai_cost_observation", "path": str(observation_path), "sha256": digest(observation_path)},
        {"type": "active_ai_cost_policy_selector", "path": str(cost_selector_path), "sha256": digest(cost_selector_path)},
        {"type": "ai_cost_policy", "path": str(cost_policy_path), "sha256": digest(cost_policy_path)},
        {"type": "active_model_routing_policy_selector", "path": str(model_selector_path), "sha256": digest(model_selector_path)},
        {"type": "model_routing_policy", "path": str(model_policy_path), "sha256": digest(model_policy_path)},
        *provider_evidence,
    ]
    fingerprint = hashlib.sha256(
        json.dumps(
            {
                "observation": digest(observation_path),
                "cost_policy": digest(cost_policy_path),
                "model_policy": digest(model_policy_path),
            },
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()
    report = {
        "ai_cost_report_schema_version": 1,
        "report_id": f"ai-cost-{fingerprint[:20]}",
        "created_at": now(),
        "cycle": cycle,
        "observation_id": observation["observation_id"],
        "workflow_id": observation["workflow_id"],
        "automation_id": observation.get("automation_id"),
        "operating_state": operating_state,
        "route": route,
        "expected_route": {
            "model": expected_route.get("model"),
            "reasoning_effort": expected_route.get("reasoning_effort"),
        },
        "route_match": route_match,
        "provider_usage": provider_usage,
        "provider_cost_known": provider_status == "measured",
        "proxy_usage": normalized_proxy,
        "controls": controls,
        "outcome": outcome,
        "hard_limit_breaches": breaches,
        "decision": "within_operational_budget" if not breaches else "cost_control_breach",
        "evidence": evidence,
        "authority_effect": "none",
        "investment_decision": False,
        "risk_approval": False,
        "execution_authorization": False,
    }
    target = ROOT / "reports" / "cost" / cycle / f"{report['report_id']}.json"
    immutable_write(
        target,
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )
    return output(
        "ai-cost",
        status="ok" if not breaches else "rejected",
        data={
            "report_id": report["report_id"],
            "decision": report["decision"],
            "route_match": route_match,
            "provider_cost_known": report["provider_cost_known"],
            "hard_limit_breaches": breaches,
            "artifact": str(target),
            "sha256": digest(target),
        },
        evidence=evidence,
    ), 0 if not breaches else 5


def command_health(_: argparse.Namespace):
    return output(
        "health",
        data={
            "ready": yaml is not None,
            "tool_version": TOOL_VERSION,
            "implemented_commands": [
                "health",
                "daily",
                "audit",
                "decisions",
                "tool-gaps",
                "agent-performance",
                "ai-cost",
                "validation",
                "readiness",
                "live-readiness",
                "risk-stress",
                "alert",
                "alert-receipt",
            ],
        },
    ), 0


def command_alert(args: argparse.Namespace):
    incident_path = ensure_inside_root(Path(args.incident))
    context_path = ensure_inside_root(Path(args.context))
    incident = load_yaml(incident_path, "Alert Incident")
    context = load_yaml(context_path, "任務 Context")
    if int(incident.get("alert_schema_version", 0)) != 1:
        raise CliError(2, "alert_schema_invalid", "alert_schema_version必須是1")
    if (
        incident.get("task_id") != context.get("task_id")
        or context.get("status") != "active"
    ):
        raise CliError(2, "alert_context_mismatch", "Alert與有效Context不一致")
    if incident.get("severity") not in ("warning", "critical", "major_anomaly"):
        raise CliError(2, "alert_severity_invalid", "Alert嚴重度無效")
    if (
        not isinstance(incident.get("category"), str)
        or not incident["category"]
        or not isinstance(incident.get("summary"), str)
        or not incident["summary"]
        or not isinstance(incident.get("recommended_action"), str)
        or not incident["recommended_action"]
        or not isinstance(incident.get("dedup_key"), str)
        or not incident["dedup_key"]
        or incident.get("recipient_alias") != "fund_manager"
        or incident.get("channel") != "email"
    ):
        raise CliError(2, "alert_content_incomplete", "Alert缺少分類、摘要、建議、去重鍵或通道")
    serialized = json.dumps(incident, ensure_ascii=False, default=str)
    if "@" in serialized or any(
        key in incident
        for key in ("to", "email", "address", "recipient_email")
    ):
        raise CliError(4, "recipient_identity_forbidden", "Alert不得保存Email地址或個人收件資訊")
    try:
        occurred_at = datetime.fromisoformat(str(incident.get("occurred_at", "")))
    except ValueError as exc:
        raise CliError(2, "alert_timestamp_invalid", "occurred_at必須是ISO時間") from exc
    if occurred_at.tzinfo is None:
        raise CliError(2, "alert_timestamp_invalid", "occurred_at必須包含時區")
    notification_policy = context.get("notifications")
    if (
        not isinstance(notification_policy, dict)
        or notification_policy.get("preferred_channel") != "email"
        or notification_policy.get("recipient_alias") != "fund_manager"
        or notification_policy.get("store_recipient_address") is not False
    ):
        raise CliError(4, "notification_policy_invalid", "Context缺少去識別Email通知政策")
    evidence = [
        {
            "type": "alert_incident",
            "path": str(incident_path),
            "sha256": digest(incident_path),
        },
        {
            "type": "task_context",
            "path": str(context_path),
            "sha256": digest(context_path),
        },
    ]
    source_hashes = []
    for item in incident.get("evidence", []):
        if not isinstance(item, dict):
            raise CliError(2, "alert_evidence_invalid", "Alert證據必須是物件")
        path = ensure_inside_root(Path(str(item.get("path", ""))))
        expected = str(item.get("sha256", ""))
        if not path.is_file() or digest(path) != expected:
            raise CliError(4, "alert_evidence_integrity_failed", "Alert證據雜湊驗證失敗")
        source_hashes.append(expected)
        evidence.append(
            {
                "type": str(item.get("type", "source")),
                "path": str(path),
                "sha256": expected,
            }
        )
    stable = {
        "task_id": incident["task_id"],
        "dedup_key": incident["dedup_key"],
        "severity": incident["severity"],
        "category": incident["category"],
        "source_hashes": sorted(source_hashes),
    }
    alert_id = "alert-" + hashlib.sha256(
        json.dumps(stable, sort_keys=True).encode("utf-8")
    ).hexdigest()[:20]
    connector_ready = (
        notification_policy.get("provider") == "Gmail OAuth Connector"
        and notification_policy.get("provider_approved") is True
        and notification_policy.get("connection_status") == "connected_and_verified"
        and notification_policy.get("external_delivery_enabled") is True
    )
    artifact = {
        "schema_version": "1",
        "alert_id": alert_id,
        "created_at": now(),
        "occurred_at": occurred_at.isoformat(),
        "task_id": incident["task_id"],
        "severity": incident["severity"],
        "category": incident["category"],
        "summary": incident["summary"],
        "details": incident.get("details", []),
        "recommended_action": incident["recommended_action"],
        "dedup_key": incident["dedup_key"],
        "recipient_alias": "fund_manager",
        "channel": "email",
        "contains_recipient_address": False,
        "delivery_status": (
            "pending_connector_delivery"
            if connector_ready
            else "awaiting_approved_connector"
        ),
        "external_delivery_attempted": False,
        "requires_connector": True,
        "evidence": evidence,
    }
    target = NOTIFICATION_ROOT / f"{alert_id}.json"
    if target.exists():
        existing = load_json(target, "既有 Alert")
        identity_fields = (
            "alert_id",
            "task_id",
            "severity",
            "category",
            "summary",
            "recommended_action",
            "dedup_key",
            "recipient_alias",
            "channel",
        )
        if any(existing.get(field) != artifact.get(field) for field in identity_fields):
            raise CliError(7, "alert_conflict", "相同 Alert ID 的既有內容不一致")
        return output(
            "alert",
            data={
                "alert_id": alert_id,
                "artifact": str(target),
                "sha256": digest(target),
                "delivery_status": existing.get("delivery_status"),
                "external_delivery_attempted": existing.get(
                    "external_delivery_attempted", False
                ),
                "requires_connector": existing.get("requires_connector", True),
                "idempotent_replay": True,
            },
            evidence=evidence,
        ), 0
    rendered = json.dumps(
        artifact,
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    ) + "\n"
    immutable_write(target, rendered)
    return output(
        "alert",
        data={
            "alert_id": alert_id,
            "artifact": str(target),
            "sha256": digest(target),
            "delivery_status": artifact["delivery_status"],
            "external_delivery_attempted": False,
            "requires_connector": True,
        },
        evidence=evidence,
    ), 0


def command_alert_receipt(args: argparse.Namespace):
    outbox_path = ensure_inside_root(Path(args.outbox))
    if outbox_path.parent != NOTIFICATION_ROOT.resolve():
        raise CliError(4, "alert_outbox_path_invalid", "送達回執只能引用正式Alert Outbox")
    outbox = load_json(outbox_path, "Alert Outbox")
    if (
        outbox.get("schema_version") != "1"
        or not isinstance(outbox.get("alert_id"), str)
        or not outbox["alert_id"]
        or outbox.get("recipient_alias") != "fund_manager"
        or outbox.get("channel") != "email"
        or outbox.get("contains_recipient_address") is not False
        or outbox.get("requires_connector") is not True
        or outbox.get("delivery_status") != "pending_connector_delivery"
    ):
        raise CliError(4, "alert_outbox_not_dispatchable", "Alert Outbox不符合Connector送達條件")
    if args.provider != "gmail_oauth_connector":
        raise CliError(4, "connector_provider_invalid", "只允許已批准的Gmail OAuth Connector")
    message_id = str(args.message_id or "").strip()
    thread_id = str(args.thread_id or "").strip()
    if (
        not message_id
        or len(message_id) > 256
        or "@" in message_id
        or (thread_id and (len(thread_id) > 256 or "@" in thread_id))
    ):
        raise CliError(4, "connector_receipt_invalid", "Connector回執識別碼無效")
    try:
        accepted_at = datetime.fromisoformat(str(args.accepted_at))
    except ValueError as exc:
        raise CliError(2, "connector_receipt_timestamp_invalid", "accepted-at必須是ISO時間") from exc
    if accepted_at.tzinfo is None or accepted_at.utcoffset() is None:
        raise CliError(2, "connector_receipt_timestamp_invalid", "accepted-at必須包含時區")
    message_hash = hashlib.sha256(message_id.encode("utf-8")).hexdigest()
    thread_hash = (
        hashlib.sha256(thread_id.encode("utf-8")).hexdigest()
        if thread_id
        else None
    )
    receipt = {
        "receipt_schema_version": 1,
        "alert_id": outbox["alert_id"],
        "recorded_at": now(),
        "connector_accepted_at": accepted_at.isoformat(),
        "provider": "gmail_oauth_connector",
        "recipient_alias": "fund_manager",
        "contains_recipient_address": False,
        "delivery_status": "connector_accepted",
        "connector_message_id_sha256": message_hash,
        "connector_thread_id_sha256": thread_hash,
        "outbox": {
            "path": str(outbox_path),
            "sha256": digest(outbox_path),
        },
    }
    target = NOTIFICATION_RECEIPT_ROOT / f"{outbox['alert_id']}.json"
    if target.exists():
        existing = load_json(target, "既有Alert送達回執")
        identity_fields = (
            "alert_id",
            "provider",
            "recipient_alias",
            "contains_recipient_address",
            "delivery_status",
            "connector_message_id_sha256",
            "connector_thread_id_sha256",
            "outbox",
        )
        if any(existing.get(field) != receipt.get(field) for field in identity_fields):
            raise CliError(7, "alert_receipt_conflict", "相同Alert已有不同Connector回執")
        return output(
            "alert-receipt",
            data={
                "alert_id": outbox["alert_id"],
                "artifact": str(target),
                "sha256": digest(target),
                "delivery_status": existing.get("delivery_status"),
                "idempotent_replay": True,
            },
            evidence=[
                {
                    "type": "alert_outbox",
                    "path": str(outbox_path),
                    "sha256": digest(outbox_path),
                }
            ],
        ), 0
    immutable_write(
        target,
        json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )
    return output(
        "alert-receipt",
        data={
            "alert_id": outbox["alert_id"],
            "artifact": str(target),
            "sha256": digest(target),
            "delivery_status": "connector_accepted",
            "idempotent_replay": False,
        },
        evidence=[
            {
                "type": "alert_outbox",
                "path": str(outbox_path),
                "sha256": digest(outbox_path),
            }
        ],
    ), 0


def command_validation(args: argparse.Namespace):
    cycle = parse_cycle(args.cycle)
    validation_path = VALIDATION_ROOT / f"{args.validation}.json"
    validation = load_json(validation_path, "Validation Result")
    if validation.get("validation_id") != args.validation:
        raise CliError(4, "validation_id_mismatch", "Validation ID 不一致")
    loaded = verified_evidence(validation)
    content = build_validation_report(validation, loaded, cycle)
    target = (
        REPORT_ROOT
        / cycle
        / f"{validation['strategy_id']}-{validation['strategy_version']}-validation-{args.validation}.md"
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and target.read_text(encoding="utf-8") != content:
        raise CliError(7, "report_conflict", "既有報告不可覆寫")
    if not target.exists():
        target.write_text(content, encoding="utf-8")
    evidence = [
        {
            "type": "validation_result",
            "path": str(validation_path),
            "sha256": digest(validation_path),
        },
        *[
            {"type": item.get("type"), "path": str(path), "sha256": digest(path)}
            for item, path, _ in loaded
        ],
    ]
    return output(
        "validation",
        data={
            "validation_id": args.validation,
            "decision": validation["decision"],
            "artifact": str(target),
            "sha256": digest(target),
        },
        evidence=evidence,
    ), 0


def command_readiness(args: argparse.Namespace):
    cycle = parse_cycle(args.cycle)
    readiness_path = READINESS_ROOT / f"{args.readiness}.json"
    readiness = load_json(readiness_path, "Readiness Result")
    if readiness.get("readiness_id") != args.readiness:
        raise CliError(4, "readiness_id_mismatch", "Readiness ID 不一致")
    loaded = verified_readiness_evidence(readiness)
    content = build_readiness_report(readiness, cycle)
    target = (
        REPORT_ROOT
        / cycle
        / (
            f"{readiness['strategy_id']}-{readiness['strategy_version']}"
            f"-readiness-{args.readiness}.md"
        )
    )
    immutable_write(target, content)
    evidence = [
        {
            "type": "readiness_result",
            "path": str(readiness_path),
            "sha256": digest(readiness_path),
        },
        *[
            {"type": item.get("type"), "path": str(path), "sha256": digest(path)}
            for item, path in loaded
        ],
    ]
    return output(
        "readiness",
        data={
            "readiness_id": args.readiness,
            "decision": readiness["decision"],
            "artifact": str(target),
            "sha256": digest(target),
        },
        evidence=evidence,
    ), 0


def command_risk_stress(args: argparse.Namespace):
    cycle = parse_cycle(args.cycle)
    stress_path, stress = find_stress_artifact(args.stress)
    loaded = verified_stress_evidence(stress)
    content = build_stress_report(stress, cycle)
    target = (
        RISK_REPORT_ROOT
        / cycle
        / f"{stress['strategy_id']}-{stress['strategy_version']}-{stress['stress_id']}.md"
    )
    immutable_write(target, content)
    evidence = [
        {
            "type": "risk_stress",
            "path": str(stress_path),
            "sha256": digest(stress_path),
        },
        *[
            {"type": item.get("type"), "path": str(path), "sha256": digest(path)}
            for item, path in loaded
        ],
    ]
    return output(
        "risk-stress",
        data={
            "stress_id": args.stress,
            "decision": stress["decision"],
            "artifact": str(target),
            "sha256": digest(target),
        },
        evidence=evidence,
    ), 0


LIVE_READINESS_DOMAINS = (
    "strategy_edge_and_regime_fit",
    "paper_execution_quality",
    "realized_and_unrealized_risk_behavior",
    "reconciliation_and_operational_reliability",
    "notification_and_incident_handling",
    "account_fit_and_margin_buffer",
)


def resolve_repo_path(value: Any, label: str) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise CliError(4, "live_readiness_path_invalid", f"{label}缺少有效路徑")
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = ROOT / candidate
    return ensure_inside_root(candidate)


def command_live_readiness(args: argparse.Namespace):
    assessment_path = resolve_repo_path(args.assessment, "Live Readiness Assessment")
    context_path = resolve_repo_path(args.context, "Paper Context")
    assessment = load_yaml(assessment_path, "Live Readiness Assessment")
    context = load_yaml(context_path, "Paper Context")
    assessment_id = assessment.get("assessment_id")
    if not isinstance(assessment_id, str) or not assessment_id.strip():
        raise CliError(4, "live_readiness_id_invalid", "Assessment缺少assessment_id")
    checks: list[dict[str, Any]] = []

    def record(rule: str, passed: bool, actual: Any, expected: Any) -> None:
        checks.append(
            {
                "rule": rule,
                "passed": passed,
                "actual": actual,
                "expected": expected,
            }
        )

    assessment_schema = assessment.get("assessment_schema_version")
    try:
        assessment_schema = int(assessment_schema)
    except (TypeError, ValueError):
        assessment_schema = None
    record(
        "assessment_schema_supported",
        assessment_schema in (2, 3),
        assessment_schema,
        [2, 3],
    )
    context_ref = assessment.get("paper_context")
    context_ref = context_ref if isinstance(context_ref, dict) else {}
    context_hash = digest(context_path)
    declared_context_path = resolve_repo_path(
        context_ref.get("path"),
        "Assessment Paper Context",
    )
    record(
        "paper_context_reference",
        declared_context_path == context_path
        and context_ref.get("sha256") == context_hash,
        {
            "path": str(declared_context_path),
            "sha256": context_ref.get("sha256"),
        },
        {
            "path": str(context_path),
            "sha256": context_hash,
        },
    )
    record(
        "paper_context_mode",
        context.get("mode") == "paper"
        and context.get("status") == "active"
        and context.get("live_trading_approved") is False,
        {
            "mode": context.get("mode"),
            "status": context.get("status"),
            "live_trading_approved": context.get("live_trading_approved"),
        },
        {"mode": "paper", "status": "active", "live_trading_approved": False},
    )
    active_selector_path = ROOT / "workspace" / "context" / "active-task.yaml"
    current_task_path = ROOT / "workspace" / "context" / "current-task.yaml"
    active_selector: dict[str, Any] = {}
    selected_context_path: Path | None = None
    selected_context_hash: str | None = None
    current_task_hash: str | None = None
    selector_valid = False
    if active_selector_path.is_file():
        try:
            active_selector = load_yaml(
                active_selector_path,
                "Active Task Selector",
            )
            selected_context_path = resolve_repo_path(
                active_selector.get("path"),
                "Active Task Selected Context",
            )
            selected_context_hash = (
                digest(selected_context_path)
                if selected_context_path.is_file()
                else None
            )
            current_task_hash = (
                digest(current_task_path)
                if current_task_path.is_file()
                else None
            )
            operational_mirror = active_selector.get("operational_mirror")
            operational_mirror = (
                operational_mirror
                if isinstance(operational_mirror, dict)
                else {}
            )
            mirror_path = resolve_repo_path(
                operational_mirror.get("path"),
                "Active Task Operational Mirror",
            )
            selector_valid = (
                active_selector.get("status") == "active"
                and active_selector.get("sha256") == selected_context_hash
                and mirror_path == current_task_path
                and operational_mirror.get("sha256") == current_task_hash
                and selected_context_hash == current_task_hash
            )
        except CliError:
            selector_valid = False
    selector_matches_context = (
        selector_valid
        and selected_context_path == context_path
        and selected_context_hash == context_hash
    )
    context_root = (ROOT / "workspace" / "context").resolve()
    explicit_versioned_context = (
        context_path.parent == context_root
        and context_path.name not in {"active-task.yaml", "current-task.yaml"}
        and isinstance(context.get("context_id"), str)
        and bool(context.get("context_id", "").strip())
        and context.get("version") is not None
        and declared_context_path == context_path
        and context_ref.get("sha256") == context_hash
    )
    if selector_matches_context:
        context_selection_source = "active_task_selector"
    elif explicit_versioned_context:
        context_selection_source = "explicit_versioned_context"
    else:
        context_selection_source = "invalid"
    record(
        "paper_context_selection",
        context_selection_source != "invalid",
        {
            "source": context_selection_source,
            "selector_valid": selector_valid,
            "selector_path": (
                str(selected_context_path)
                if selected_context_path is not None
                else None
            ),
            "selector_sha256": selected_context_hash,
        },
        {
            "source": [
                "explicit_versioned_context",
                "active_task_selector",
            ],
            "context_path": str(context_path),
            "context_sha256": context_hash,
        },
    )
    has_strategy_list = "strategies" in context
    raw_context_strategies = context.get("strategies")
    if has_strategy_list:
        context_strategies = (
            raw_context_strategies
            if isinstance(raw_context_strategies, list)
            else []
        )
        context_strategies = [
            item for item in context_strategies if isinstance(item, dict)
        ]
        record(
            "context_strategies_format",
            isinstance(raw_context_strategies, list)
            and bool(raw_context_strategies)
            and len(context_strategies) == len(raw_context_strategies),
            {
                "declared": (
                    len(raw_context_strategies)
                    if isinstance(raw_context_strategies, list)
                    else None
                ),
                "valid": len(context_strategies),
            },
            "至少1個物件成員且不得混入其他格式",
        )
    else:
        context_strategy = context.get("strategy")
        context_strategies = (
            [context_strategy] if isinstance(context_strategy, dict) else []
        )
        record(
            "context_legacy_strategy_present",
            len(context_strategies) == 1,
            len(context_strategies),
            1,
        )
    strategy_keys = [
        (item.get("id"), str(item.get("version")))
        for item in context_strategies
    ]
    record(
        "context_strategy_members_unique",
        all(
            isinstance(item[0], str)
            and bool(item[0].strip())
            and item[1] not in ("", "None")
            for item in strategy_keys
        )
        and len(strategy_keys) == len(set(strategy_keys)),
        strategy_keys,
        "每個id/version唯一且有效",
    )
    context_portfolio = context.get("portfolio_policy")
    context_portfolio = (
        context_portfolio if isinstance(context_portfolio, dict) else {}
    )
    explicit_target = assessment.get("target")
    explicit_target = explicit_target if isinstance(explicit_target, dict) else None
    if explicit_target is not None:
        target_type = explicit_target.get("type")
        target_id = explicit_target.get("id")
        target_version = explicit_target.get("version")
    else:
        target_id = assessment.get("strategy_id")
        target_version = assessment.get("strategy_version")
        strategy_match_count = sum(
            item.get("id") == target_id
            and str(item.get("version")) == str(target_version)
            for item in context_strategies
        )
        portfolio_matches = (
            context_portfolio.get("id") == target_id
            and str(context_portfolio.get("version")) == str(target_version)
        )
        if strategy_match_count == 1 and not portfolio_matches:
            target_type = "strategy"
        elif portfolio_matches and strategy_match_count == 0:
            target_type = "portfolio"
        else:
            target_type = None
    record(
        "assessment_schema_3_explicit_target",
        assessment_schema != 3 or explicit_target is not None,
        explicit_target is not None,
        True if assessment_schema == 3 else "schema 2可推斷",
    )
    record(
        "assessment_target_identity",
        target_type in ("strategy", "portfolio")
        and isinstance(target_id, str)
        and bool(target_id.strip())
        and target_version is not None,
        {
            "type": target_type,
            "id": target_id,
            "version": target_version,
        },
        {
            "type": "strategy或portfolio",
            "id": "非空字串",
            "version": "必填",
        },
    )
    matching_strategies = [
        item
        for item in context_strategies
        if item.get("id") == target_id
        and str(item.get("version")) == str(target_version)
    ]
    if target_type == "strategy":
        record(
            "strategy_context_match",
            len(matching_strategies) == 1,
            {
                "target": {"id": target_id, "version": target_version},
                "matches": len(matching_strategies),
            },
            "精確匹配1個Context策略",
        )
        members_to_validate = matching_strategies
    elif target_type == "portfolio":
        portfolio_match = (
            context_portfolio.get("id") == target_id
            and str(context_portfolio.get("version")) == str(target_version)
        )
        record(
            "portfolio_context_match",
            portfolio_match,
            {"id": target_id, "version": target_version},
            {
                "id": context_portfolio.get("id"),
                "version": context_portfolio.get("version"),
            },
        )
        record(
            "portfolio_context_uses_strategy_list",
            has_strategy_list and bool(context_strategies),
            {
                "strategies_field_present": has_strategy_list,
                "member_count": len(context_strategies),
            },
            "portfolio必須綁定非空strategies清單",
        )
        members_to_validate = context_strategies
    else:
        record(
            "assessment_target_resolved",
            False,
            {
                "id": target_id,
                "version": target_version,
                "strategy_matches": len(matching_strategies),
            },
            "唯一strategy或portfolio目標",
        )
        members_to_validate = []
    protocol_ref = assessment.get("protocol")
    protocol_ref = protocol_ref if isinstance(protocol_ref, dict) else {}
    protocol_path = resolve_repo_path(protocol_ref.get("path"), "Protocol")
    protocol_hash = digest(protocol_path) if protocol_path.is_file() else None
    record(
        "protocol_hash",
        protocol_hash is not None and protocol_ref.get("sha256") == protocol_hash,
        protocol_ref.get("sha256"),
        protocol_hash,
    )
    protocol = (
        load_yaml(protocol_path, "Protocol")
        if protocol_path.is_file()
        else {}
    )
    domains = assessment.get("domains")
    domains = domains if isinstance(domains, dict) else {}
    conclusions: dict[str, str] = {}
    bound_evidence = True
    evidence: list[dict[str, Any]] = [
        {"type": "assessment", "path": str(assessment_path), "sha256": digest(assessment_path)},
        {"type": "paper_context", "path": str(context_path), "sha256": context_hash},
        {"type": "protocol", "path": str(protocol_path), "sha256": protocol_hash},
    ]
    if context_selection_source == "active_task_selector":
        evidence.extend(
            [
                {
                    "type": "active_task_selector",
                    "path": str(active_selector_path),
                    "sha256": digest(active_selector_path),
                },
                {
                    "type": "current_task_mirror",
                    "path": str(current_task_path),
                    "sha256": current_task_hash,
                },
            ]
        )
    strategy_state_summaries: list[dict[str, Any]] = []

    def validate_context_reference(
        member_label: str,
        reference_name: str,
        reference: Any,
        *,
        required: bool,
    ) -> tuple[Path | None, str | None]:
        if not isinstance(reference, dict):
            record(
                f"{member_label}_{reference_name}_reference",
                not required,
                reference,
                "含path/sha256物件" if required else "可省略",
            )
            return None, None
        try:
            referenced_path = resolve_repo_path(
                reference.get("path"),
                f"{member_label} {reference_name}",
            )
        except CliError:
            record(
                f"{member_label}_{reference_name}_reference",
                False,
                reference,
                "Repository內有效path與sha256",
            )
            return None, None
        actual_hash = digest(referenced_path) if referenced_path.is_file() else None
        passed = actual_hash is not None and reference.get("sha256") == actual_hash
        record(
            f"{member_label}_{reference_name}_hash",
            passed,
            reference.get("sha256"),
            actual_hash,
        )
        if passed:
            evidence.append(
                {
                    "type": f"strategy_{reference_name}",
                    "strategy": member_label,
                    "path": str(referenced_path),
                    "sha256": actual_hash,
                    "context_hash_bound": True,
                }
            )
        return referenced_path, actual_hash

    for member in members_to_validate:
        member_id = member.get("id")
        member_version = member.get("version")
        member_label = f"{member_id}@{member_version}"
        required_stage = member.get("required_stage", "experimental_paper")
        record(
            f"{member_label}_context_requirements",
            required_stage == "experimental_paper"
            and (
                not has_strategy_list
                or member.get("portfolio_eligible_required") is True
            ),
            {
                "required_stage": required_stage,
                "portfolio_eligible_required": member.get(
                    "portfolio_eligible_required"
                ),
            },
            {
                "required_stage": "experimental_paper",
                "portfolio_eligible_required": (
                    True if has_strategy_list else "legacy不強制"
                ),
            },
        )
        if has_strategy_list:
            for reference_name in ("library", "config", "qualification"):
                validate_context_reference(
                    member_label,
                    reference_name,
                    member.get(reference_name),
                    required=True,
                )
            state_path, state_hash = validate_context_reference(
                member_label,
                "state",
                member.get("state"),
                required=True,
            )
        else:
            state_path = (
                ROOT
                / "strategies"
                / "state"
                / str(member_id)
                / f"{member_version}.json"
            )
            state_hash = digest(state_path) if state_path.is_file() else None
            record(
                f"{member_label}_legacy_state_exists",
                state_hash is not None,
                str(state_path),
                "存在",
            )
        if state_path is None or not state_path.is_file():
            continue
        state = load_json(state_path, f"Strategy State {member_label}")
        state_version = state.get("version", state.get("strategy_version"))
        record(
            f"{member_label}_state_identity",
            state.get("strategy_id") == member_id
            and str(state_version) == str(member_version),
            {
                "strategy_id": state.get("strategy_id"),
                "version": state_version,
            },
            {"strategy_id": member_id, "version": member_version},
        )
        record(
            f"{member_label}_strategy_state",
            state.get("stage") == "experimental_paper"
            and state.get("portfolio_eligible") is True
            and state.get("live_eligible") is False,
            {
                "stage": state.get("stage"),
                "portfolio_eligible": state.get("portfolio_eligible"),
                "live_eligible": state.get("live_eligible"),
            },
            {
                "stage": "experimental_paper",
                "portfolio_eligible": True,
                "live_eligible": False,
            },
        )
        qualification_ref = member.get("qualification")
        qualification_ref = (
            qualification_ref if isinstance(qualification_ref, dict) else {}
        )
        state_qualification = state.get("experimental_paper_qualification")
        state_qualification = (
            state_qualification
            if isinstance(state_qualification, dict)
            else {}
        )
        if has_strategy_list:
            record(
                f"{member_label}_state_qualification_hash",
                state_qualification.get("sha256")
                == qualification_ref.get("sha256"),
                state_qualification.get("sha256"),
                qualification_ref.get("sha256"),
            )
        state_evidence_path = state_path
        if not args.dry_run and state_hash is not None:
            state_evidence_path = (
                LIVE_READINESS_SNAPSHOT_ROOT
                / f"strategy-state-{state_hash}.json"
            )
            immutable_write(
                state_evidence_path,
                state_path.read_text(encoding="utf-8"),
            )
        evidence.append(
            {
                "type": (
                    "strategy_state_snapshot"
                    if not args.dry_run
                    else "strategy_state"
                ),
                "strategy": member_label,
                "path": str(state_evidence_path),
                "sha256": state_hash,
            }
        )
        strategy_state_summaries.append(
            {
                "id": member_id,
                "version": str(member_version),
                "stage": state.get("stage"),
                "portfolio_eligible": state.get("portfolio_eligible"),
                "live_eligible": state.get("live_eligible"),
                "sha256": state_hash,
            }
        )

    protocol_strategies = protocol.get("strategies")
    protocol_strategies = (
        protocol_strategies if isinstance(protocol_strategies, list) else []
    )
    protocol_strategy_keys = [
        (item.get("id"), str(item.get("version")))
        for item in protocol_strategies
        if isinstance(item, dict)
    ]
    protocol_strategy_map = {
        (item.get("id"), str(item.get("version"))): item
        for item in protocol_strategies
        if isinstance(item, dict)
        and isinstance(item.get("id"), str)
        and item.get("version") is not None
    }
    if has_strategy_list and target_type in ("strategy", "portfolio"):
        record(
            "protocol_strategy_members_unique",
            all(
                isinstance(item[0], str)
                and bool(item[0].strip())
                and item[1] not in ("", "None")
                for item in protocol_strategy_keys
            )
            and len(protocol_strategy_keys) == len(protocol_strategies)
            and len(protocol_strategy_keys) == len(set(protocol_strategy_keys)),
            protocol_strategy_keys,
            "每個Protocol策略id/version唯一且有效",
        )
        member_keys = {
            (item.get("id"), str(item.get("version")))
            for item in members_to_validate
        }
        if target_type == "portfolio":
            expected_protocol_keys = set(strategy_keys)
            record(
                "protocol_portfolio_strategy_set",
                set(protocol_strategy_map) == expected_protocol_keys
                and len(protocol_strategy_map) == len(protocol_strategies),
                sorted(
                    (str(item[0]), str(item[1]))
                    for item in protocol_strategy_map
                ),
                sorted(
                    (str(item[0]), str(item[1]))
                    for item in expected_protocol_keys
                ),
            )
        for member in members_to_validate:
            member_key = (member.get("id"), str(member.get("version")))
            protocol_member = protocol_strategy_map.get(member_key, {})
            qualification_ref = member.get("qualification")
            qualification_ref = (
                qualification_ref if isinstance(qualification_ref, dict) else {}
            )
            record(
                f"{member_key[0]}@{member_key[1]}_protocol_membership",
                member_key in member_keys
                and protocol_member.get("stage") == "experimental_paper"
                and protocol_member.get("qualification_sha256")
                == qualification_ref.get("sha256"),
                protocol_member,
                {
                    "id": member_key[0],
                    "version": member_key[1],
                    "stage": "experimental_paper",
                    "qualification_sha256": qualification_ref.get("sha256"),
                },
            )

    portfolio_policy_summary: dict[str, Any] | None = None
    if target_type == "portfolio":
        daily = context_portfolio.get("daily_selection")
        daily = daily if isinstance(daily, dict) else {}
        protocol_selection = protocol.get("portfolio_selection")
        protocol_selection = (
            protocol_selection
            if isinstance(protocol_selection, dict)
            else {}
        )
        expected_rules = {
            "only_one_nonflat_eligible_signal": daily.get(
                "only_one_nonflat_eligible_signal"
            ),
            "both_nonflat_same_direction": daily.get(
                "both_nonflat_same_direction"
            ),
            "both_nonflat_opposite_direction": daily.get(
                "both_nonflat_opposite_direction"
            ),
            "both_flat_or_unverifiable": (
                "cash"
                if daily.get("both_flat") == "cash"
                and daily.get("missing_stale_or_unverifiable_evidence")
                == "cash"
                else None
            ),
            "ex_post_pnl_selection": daily.get("ex_post_pnl_selection"),
        }
        actual_rules = {
            key: protocol_selection.get(key) for key in expected_rules
        }
        record(
            "portfolio_policy_id",
            protocol_selection.get("policy_id") == context_portfolio.get("id"),
            protocol_selection.get("policy_id"),
            context_portfolio.get("id"),
        )
        record(
            "portfolio_policy_fixed_rules",
            actual_rules == expected_rules
            and all(value is not None for value in expected_rules.values()),
            actual_rules,
            expected_rules,
        )
        portfolio_constraints = context.get("portfolio_constraints")
        portfolio_constraints = (
            portfolio_constraints
            if isinstance(portfolio_constraints, dict)
            else {}
        )
        expected_limits = {
            "maximum_selected_strategies": context_portfolio.get(
                "selected_strategy_count_maximum"
            ),
            "maximum_total_contracts": context_portfolio.get(
                "account_contract_count_maximum"
            ),
            "maximum_total_planned_risk_twd": portfolio_constraints.get(
                "maximum_total_planned_risk_twd"
            ),
        }
        actual_limits = {
            key: protocol_selection.get(key) for key in expected_limits
        }
        record(
            "portfolio_policy_limits",
            actual_limits == expected_limits
            and expected_limits["maximum_selected_strategies"] == 1
            and expected_limits["maximum_total_contracts"] == 1,
            actual_limits,
            expected_limits,
        )
        context_alignment = context_portfolio.get("required_alignment_cli")
        protocol_alignment = protocol_selection.get("alignment_cli")
        record(
            "portfolio_policy_alignment_cli",
            isinstance(context_alignment, str)
            and isinstance(protocol_alignment, str)
            and protocol_alignment.startswith(context_alignment)
            and "--purpose paper_planning" in protocol_alignment,
            protocol_alignment,
            f"{context_alignment} --purpose paper_planning",
        )
        historical = context_portfolio.get("historical_comparison")
        historical = historical if isinstance(historical, dict) else {}
        for reference_name in ("plan", "result"):
            validate_context_reference(
                f"portfolio-{target_id}@{target_version}",
                f"historical_{reference_name}",
                historical.get(reference_name),
                required=True,
            )
        portfolio_policy_summary = {
            "id": context_portfolio.get("id"),
            "version": str(context_portfolio.get("version")),
            "daily_selection": daily,
            "limits": expected_limits,
            "alignment_cli": protocol_alignment,
        }
    for domain_name in LIVE_READINESS_DOMAINS:
        domain = domains.get(domain_name)
        domain = domain if isinstance(domain, dict) else {}
        conclusion = domain.get("conclusion")
        conclusions[domain_name] = str(conclusion)
        record(
            f"domain_{domain_name}_conclusion",
            conclusion in ("sufficient", "insufficient", "uncertain"),
            conclusion,
            ["sufficient", "insufficient", "uncertain"],
        )
        domain_evidence = domain.get("evidence")
        domain_evidence = domain_evidence if isinstance(domain_evidence, list) else []
        record(
            f"domain_{domain_name}_evidence_present",
            bool(domain_evidence),
            len(domain_evidence),
            "至少1項",
        )
        for item in domain_evidence:
            if isinstance(item, str):
                item_path = resolve_repo_path(item, domain_name)
                exists = item_path.is_file()
                record(
                    f"domain_{domain_name}_legacy_evidence_exists",
                    exists,
                    str(item_path),
                    "存在",
                )
                bound_evidence = False
                if exists:
                    evidence.append(
                        {
                            "type": domain_name,
                            "path": str(item_path),
                            "sha256": digest(item_path),
                            "assessment_hash_bound": False,
                        }
                    )
            elif isinstance(item, dict):
                item_path = resolve_repo_path(item.get("path"), domain_name)
                actual_hash = digest(item_path) if item_path.is_file() else None
                passed = actual_hash is not None and item.get("sha256") == actual_hash
                record(
                    f"domain_{domain_name}_evidence_hash",
                    passed,
                    item.get("sha256"),
                    actual_hash,
                )
                if passed:
                    evidence.append(
                        {
                            "type": domain_name,
                            "path": str(item_path),
                            "sha256": actual_hash,
                            "assessment_hash_bound": True,
                        }
                    )
            else:
                bound_evidence = False
                record(
                    f"domain_{domain_name}_evidence_format",
                    False,
                    type(item).__name__,
                    "path字串或含path/sha256物件",
                )
    blockers = assessment.get("integrity_blockers")
    blockers = blockers if isinstance(blockers, list) else ["invalid"]
    all_checks_passed = all(item["passed"] for item in checks)
    all_domains_sufficient = all(
        conclusions.get(name) == "sufficient" for name in LIVE_READINESS_DOMAINS
    )
    schema_can_recommend = not (
        target_type == "portfolio" and assessment_schema != 3
    )
    if blockers or not all_checks_passed:
        computed_decision = "insufficient_evidence"
    elif all_domains_sufficient and bound_evidence and schema_can_recommend:
        computed_decision = "recommend_first_live"
    else:
        computed_decision = "continue_paper"
    requested_decision = assessment.get("agent_decision")
    record(
        "agent_decision_consistent",
        requested_decision == computed_decision,
        requested_decision,
        computed_decision,
    )
    verified = all(item["passed"] for item in checks)
    assessment_created_at = assessment.get("created_at")
    if isinstance(assessment_created_at, (date, datetime)):
        assessment_created_at = assessment_created_at.isoformat()
    elif assessment_created_at is not None:
        assessment_created_at = str(assessment_created_at)
    result = {
        "schema_version": "2",
        "verification_id": f"live-ready-{hashlib.sha256((assessment_id + context_hash + TOOL_VERSION).encode('utf-8')).hexdigest()[:20]}",
        "created_at": assessment_created_at,
        "source_tool": "report",
        "tool_version": TOOL_VERSION,
        "command": "live-readiness",
        "assessment_id": assessment_id,
        "assessment_schema_version": assessment_schema,
        "target_type": target_type,
        "target_id": target_id,
        "target_version": str(target_version),
        "strategy_id": target_id if target_type == "strategy" else None,
        "strategy_version": (
            str(target_version) if target_type == "strategy" else None
        ),
        "context_selection_source": context_selection_source,
        "decision": computed_decision if verified else "insufficient_evidence",
        "verified": verified,
        "all_evidence_hash_bound": bound_evidence,
        "strategy_states": strategy_state_summaries,
        "portfolio_policy": portfolio_policy_summary,
        "checks": checks,
        "evidence": evidence,
        "human_approval_required_for_live": True,
        "live_activation": False,
        "capital_effect": "none",
    }
    target = LIVE_READINESS_VERIFIED_ROOT / f"{result['verification_id']}.json"
    if not args.dry_run:
        immutable_write(
            target,
            json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        )
    return output(
        "live-readiness",
        status="ok" if verified else "rejected",
        data={
            "verification_id": result["verification_id"],
            "target_type": target_type,
            "target_id": target_id,
            "target_version": str(target_version),
            "context_selection_source": context_selection_source,
            "decision": result["decision"],
            "verified": verified,
            "all_evidence_hash_bound": bound_evidence,
            "artifact": None if args.dry_run else str(target),
            "sha256": None if args.dry_run else digest(target),
            "dry_run": args.dry_run,
            "checks": checks,
        },
        evidence=evidence,
    ), 0 if verified else 5


def parser():
    root = Parser(prog="report")
    commands = root.add_subparsers(dest="command", required=True)
    health = commands.add_parser("health")
    health.set_defaults(handler=command_health, label="health")
    daily = commands.add_parser("daily")
    daily.add_argument("--cycle", required=True)
    daily.set_defaults(handler=command_daily, label="daily")
    audit = commands.add_parser("audit")
    audit.add_argument("--cycle", required=True)
    audit.set_defaults(handler=command_audit, label="audit")
    decisions = commands.add_parser("decisions")
    decisions.add_argument("--status", required=True)
    decisions.set_defaults(handler=command_decisions, label="decisions")
    tool_gaps = commands.add_parser("tool-gaps")
    tool_gaps.add_argument(
        "--status",
        required=True,
        choices=("unresolved", "resolved", "all"),
    )
    tool_gaps.set_defaults(handler=command_tool_gaps, label="tool-gaps")
    performance = commands.add_parser("agent-performance")
    performance.add_argument("--from", dest="date_from", required=True)
    performance.add_argument("--to", dest="date_to", required=True)
    performance.set_defaults(handler=command_agent_performance, label="agent-performance")
    ai_cost = commands.add_parser("ai-cost")
    ai_cost.add_argument("--observation", required=True)
    ai_cost.set_defaults(handler=command_ai_cost, label="ai-cost")
    validation = commands.add_parser("validation")
    validation.add_argument("--validation", required=True)
    validation.add_argument("--cycle", required=True)
    validation.set_defaults(handler=command_validation, label="validation")
    readiness = commands.add_parser("readiness")
    readiness.add_argument("--readiness", required=True)
    readiness.add_argument("--cycle", required=True)
    readiness.set_defaults(handler=command_readiness, label="readiness")
    live_readiness = commands.add_parser("live-readiness")
    live_readiness.add_argument("--assessment", required=True)
    live_readiness.add_argument("--context", required=True)
    live_readiness.add_argument("--dry-run", action="store_true")
    live_readiness.set_defaults(handler=command_live_readiness, label="live-readiness")
    stress = commands.add_parser("risk-stress")
    stress.add_argument("--stress", required=True)
    stress.add_argument("--cycle", required=True)
    stress.set_defaults(handler=command_risk_stress, label="risk-stress")
    alert = commands.add_parser("alert")
    alert.add_argument("--incident", required=True)
    alert.add_argument("--context", required=True)
    alert.set_defaults(handler=command_alert, label="alert")
    alert_receipt = commands.add_parser("alert-receipt")
    alert_receipt.add_argument("--outbox", required=True)
    alert_receipt.add_argument("--provider", required=True)
    alert_receipt.add_argument("--message-id", required=True)
    alert_receipt.add_argument("--thread-id")
    alert_receipt.add_argument("--accepted-at", required=True)
    alert_receipt.set_defaults(handler=command_alert_receipt, label="alert-receipt")
    return root


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        args = parser().parse_args()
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
            error={"code": "internal_error", "message": "Report Tool 發生未預期錯誤", "details": {}},
        )
        code = 6
    print(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
