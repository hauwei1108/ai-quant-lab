#!/usr/bin/env python3
"""Risk Tool CLI：確定性風險關卡，預設拒絕。"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

try:
    import yaml
except ImportError:
    yaml = None


TOOL_NAME = "risk"
SCHEMA_VERSION = "1"
TAIPEI = ZoneInfo("Asia/Taipei")
REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))
from tools.common.cli_contract import make_envelope as common_make_envelope
from tools.common.qualification_export import (
    QualificationExportError,
    export_json_chunk,
)

POLICY_PATH = REPOSITORY_ROOT / "rules" / "risk-policy.yaml"
DECISION_ROOT = REPOSITORY_ROOT / "workspace" / "risk" / "decisions"
AUTHORIZATION_ROOT = REPOSITORY_ROOT / "workspace" / "execution" / "authorizations"
SIMULATION_CAPITAL_ROOT = REPOSITORY_ROOT / "workspace" / "risk" / "simulation-capital"
STRESS_ROOT = REPOSITORY_ROOT / "workspace" / "risk" / "stress"
AUTOMATION_RISK_BINDING_SELECTOR = (
    REPOSITORY_ROOT / "rules" / "active-automation-risk-gate-bindings.yaml"
)


class CliError(Exception):
    def __init__(
        self,
        exit_code: int,
        error_code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.exit_code = exit_code
        self.error_code = error_code
        self.message = message
        self.details = details or {}


class RiskArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        reason = "缺少必要參數" if "required" in message else "參數格式或選項不正確"
        raise CliError(2, "invalid_input", "命令參數無效", {"reason": reason})


def now_iso() -> str:
    return datetime.now(TAIPEI).isoformat()


def envelope(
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
        command=command,
        run_id=uuid.uuid4().hex,
        timestamp=now_iso(),
        status=status,
        data=data or {},
        evidence=evidence or [],
        warnings=warnings or [],
        error=error,
    )


def emit(payload: dict[str, Any], output_format: str) -> None:
    indent = None if output_format == "json" else 2
    separators = (",", ":") if indent is None else None
    print(
        json.dumps(
            payload,
            ensure_ascii=False,
            indent=indent,
            separators=separators,
        )
    )


def load_yaml(path_value: str | Path, label: str) -> tuple[dict[str, Any], Path, str]:
    if yaml is None:
        raise CliError(3, "yaml_unavailable", "YAML 解析能力不可用")
    path = Path(path_value).resolve()
    if not path.is_file():
        raise CliError(2, "artifact_not_found", f"{label}不存在")
    raw = path.read_bytes()
    try:
        data = yaml.safe_load(raw.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        raise CliError(2, "invalid_artifact", f"{label}不是有效 YAML") from exc
    if not isinstance(data, dict):
        raise CliError(2, "invalid_artifact", f"{label}必須是物件")
    return data, path, hashlib.sha256(raw).hexdigest()


def load_policy(
    context: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], Path, str]:
    reference = context.get("risk_policy") if isinstance(context, dict) else None
    if reference is None:
        return load_yaml(POLICY_PATH, "風險政策")
    if not isinstance(reference, dict) or not isinstance(reference.get("path"), str):
        raise CliError(2, "risk_policy_reference_invalid", "Context 的 Risk Policy 引用無效")
    path = (REPOSITORY_ROOT / reference["path"]).resolve()
    try:
        path.relative_to(REPOSITORY_ROOT)
    except ValueError as exc:
        raise CliError(2, "risk_policy_reference_invalid", "Risk Policy 必須位於 Repository 內") from exc
    policy, path, digest = load_yaml(path, "風險政策")
    expected_hash = reference.get("sha256")
    if (
        policy.get("policy_id") != reference.get("id")
        or str(policy.get("version")) != str(reference.get("version"))
        or (
            isinstance(expected_hash, str)
            and expected_hash
            and digest != expected_hash.lower()
        )
    ):
        raise CliError(4, "risk_policy_mismatch", "Context 的 Risk Policy ID、版本或 SHA-256 不一致")
    return policy, path, digest


def load_json(path_value: str | Path, label: str) -> tuple[dict[str, Any], Path, str]:
    path = Path(path_value).resolve()
    if not path.is_file():
        raise CliError(2, "artifact_not_found", f"{label}不存在")
    raw = path.read_bytes()
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CliError(2, "invalid_artifact", f"{label}不是有效 JSON") from exc
    if not isinstance(data, dict):
        raise CliError(2, "invalid_artifact", f"{label}必須是物件")
    return data, path, hashlib.sha256(raw).hexdigest()


def resolve_decision_path(value: str) -> Path:
    candidate = Path(value)
    if candidate.is_file():
        return candidate.resolve()
    candidate = DECISION_ROOT / f"{value}.json"
    if not candidate.is_file():
        raise CliError(2, "decision_not_found", "Risk Decision 不存在")
    return candidate.resolve()


def authorization_output_path(value: str) -> Path:
    root = AUTHORIZATION_ROOT.resolve()
    candidate = Path(value)
    candidate = (
        (Path.cwd() / candidate).resolve()
        if not candidate.is_absolute()
        else candidate.resolve()
    )
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise CliError(
            2,
            "authorization_output_not_allowed",
            "Execution Authorization 只能寫入 workspace/execution/authorizations",
        ) from exc
    if candidate.suffix.lower() != ".json":
        raise CliError(
            2,
            "authorization_output_format_invalid",
            "Execution Authorization 必須使用 .json",
        )
    if candidate.exists():
        raise CliError(
            7,
            "authorization_output_exists",
            "Execution Authorization 已存在，不得覆寫",
        )
    return candidate


def restricted_json_output(value: str, root: Path, label: str) -> Path:
    root = root.resolve()
    candidate = Path(value)
    candidate = (
        (Path.cwd() / candidate).resolve()
        if not candidate.is_absolute()
        else candidate.resolve()
    )
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise CliError(2, "output_not_allowed", f"{label}輸出路徑不允許") from exc
    if candidate.suffix.lower() != ".json":
        raise CliError(2, "output_format_invalid", f"{label}必須使用 .json")
    if candidate.exists():
        raise CliError(7, "output_exists", f"{label}已存在，不得覆寫")
    return candidate


def evidence_hash(decision: dict[str, Any], evidence_type: str) -> str | None:
    evidence = decision.get("evidence")
    if not isinstance(evidence, list):
        return None
    for item in evidence:
        if isinstance(item, dict) and item.get("type") == evidence_type:
            value = item.get("sha256")
            return value if isinstance(value, str) else None
    return None


def automation_gate_requirement(
    context: dict[str, Any],
    proposal: dict[str, Any],
    value: str | None,
) -> tuple[bool, dict[str, Any], Path | None, str | None]:
    """Validate the immutable Report Tool gate required before creating new risk."""
    automation: dict[str, Any] = {}
    binding_error = None
    governed_context = (
        context.get("mode") == "paper"
        and context.get("experimental_paper") is True
        and context.get("test_only") is not True
    )
    selector_path = AUTOMATION_RISK_BINDING_SELECTOR
    if selector_path.is_file():
        try:
            selector, _, _ = load_yaml(selector_path, "Automation Risk Gate Selector")
            policy_path = (REPOSITORY_ROOT / str(selector.get("path", ""))).resolve()
            try:
                policy_path.relative_to(REPOSITORY_ROOT.resolve())
            except ValueError as exc:
                raise CliError(
                    4,
                    "automation_risk_binding_path_invalid",
                    "Automation Risk Gate Binding Policy必須位於Repository內",
                ) from exc
            policy, _, policy_hash = load_yaml(
                policy_path,
                "Automation Risk Gate Binding Policy",
            )
            if (
                selector.get("status") != "active"
                or policy.get("status") != "active"
                or selector.get("policy_id") != policy.get("policy_id")
                or str(selector.get("version")) != str(policy.get("version"))
                or selector.get("sha256") != policy_hash
                or policy.get("automation_risk_gate_binding_schema_version") != 1
            ):
                if governed_context:
                    binding_error = "automation_risk_binding_selector_invalid"
            else:
                matches = [
                    item
                    for item in policy.get("bindings", [])
                    if isinstance(item, dict)
                    and item.get("context_id") == context.get("context_id")
                    and str(item.get("context_version")) == str(context.get("version"))
                    and item.get("task_id") == context.get("task_id")
                    and item.get("mode") == context.get("mode")
                ]
                if len(matches) == 1:
                    automation = matches[0]
                elif governed_context:
                    binding_error = "active_experimental_paper_context_binding_missing"
        except CliError as exc:
            if governed_context:
                binding_error = exc.error_code
        except (OSError, ValueError) as exc:
            if governed_context:
                binding_error = str(exc)
    elif governed_context:
        binding_error = "automation_risk_binding_selector_missing"
    required = bool(automation) or binding_error is not None
    expected_schedule = automation.get("risk_schedule_id")
    contract = automation.get("contract") if isinstance(automation.get("contract"), dict) else {}
    actual: dict[str, Any] = {
        "required": required,
        "provided": bool(value),
        "schedule_id": None,
        "cycle": None,
        "new_risk_permitted": None,
        "control_plane_status": None,
        "error": None,
    }
    if binding_error is not None:
        actual["error"] = binding_error
        return False, actual, None, None
    if not required:
        return True, actual, None, None
    if (
        not isinstance(expected_schedule, str)
        or not expected_schedule
        or not isinstance(contract.get("path"), str)
        or not isinstance(contract.get("sha256"), str)
    ):
        actual["error"] = "context_automation_validation_invalid"
        return False, actual, None, None
    if not value:
        actual["error"] = "automation_gate_missing"
        return False, actual, None, None
    try:
        gate, gate_path, gate_hash = load_json(value, "Automation Gate")
        gate_path.relative_to(REPOSITORY_ROOT.resolve())
        gate_path.relative_to(
            (REPOSITORY_ROOT / "workspace" / "automation" / "run-ledger").resolve()
        )
        contract_path = (REPOSITORY_ROOT / contract["path"]).resolve()
        contract_path.relative_to(REPOSITORY_ROOT.resolve())
        contract_hash = hashlib.sha256(contract_path.read_bytes()).hexdigest()
        gate_contract = gate.get("contract") if isinstance(gate.get("contract"), dict) else {}
        gate_checks = gate.get("checks")
        safety = (
            policy.get("safety")
            if isinstance(policy.get("safety"), dict)
            else {}
        )
        allowed_control_plane_statuses = safety.get(
            "gate_control_plane_status_allowed",
            [],
        )
        confirmation_required = (
            safety.get("gate_control_plane_confirmation_required") is True
        )
        confirmation_reference = (
            gate.get("control_plane_record")
            if isinstance(gate.get("control_plane_record"), dict)
            else None
        )
        confirmation_valid = not confirmation_required
        if confirmation_required and confirmation_reference is not None:
            try:
                confirmation_path = (
                    REPOSITORY_ROOT / str(confirmation_reference.get("path", ""))
                ).resolve()
                confirmation_path.relative_to(REPOSITORY_ROOT.resolve())
                confirmation = json.loads(
                    confirmation_path.read_text(encoding="utf-8")
                )
                confirmation_valid = (
                    confirmation_reference.get("sha256")
                    == hashlib.sha256(confirmation_path.read_bytes()).hexdigest()
                    and confirmation.get(
                        "automation_control_plane_confirmation_schema_version"
                    )
                    == 1
                    and confirmation.get("expected_status") == "ACTIVE"
                    and confirmation.get("paper_transition_verified") is True
                    and confirmation.get("scheduler_execution_verified") is False
                    and confirmation.get("live_acceptable") is False
                    and confirmation.get("new_risk_permitted") is False
                    and confirmation.get("authority_effect") == "none"
                )
            except (OSError, TypeError, ValueError):
                confirmation_valid = False
        proposal_cycle = str(proposal.get("as_of", ""))[:10]
        valid = (
            gate.get("automation_run_ledger_schema_version") == 1
            and gate.get("phase") == "gate"
            and gate.get("schedule_id") == expected_schedule
            and gate.get("cycle") == proposal_cycle
            and gate.get("new_risk_requested") is True
            and gate.get("new_risk_permitted") is True
            and gate.get("control_plane_status")
            in allowed_control_plane_statuses
            and confirmation_valid
            and isinstance(gate_checks, list)
            and bool(gate_checks)
            and all(
                isinstance(item, dict) and item.get("passed") is True
                for item in gate_checks
            )
            and contract_hash == contract["sha256"]
            and gate_contract.get("sha256") == contract["sha256"]
            and gate_contract.get("path") == contract["path"]
        )
        actual.update(
            {
                "schedule_id": gate.get("schedule_id"),
                "cycle": gate.get("cycle"),
                "new_risk_permitted": gate.get("new_risk_permitted"),
                "control_plane_status": gate.get("control_plane_status"),
                "sha256": gate_hash,
            }
        )
        if not valid:
            actual["error"] = "automation_gate_contract_or_state_invalid"
        return valid, actual, gate_path, gate_hash
    except (CliError, OSError, ValueError) as exc:
        actual["error"] = str(exc)
        return False, actual, None, None


def write_immutable_json(path: Path, payload: dict[str, Any]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    rendered = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    path.write_text(rendered, encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(
    checks: list[dict[str, Any]],
    rule: str,
    passed: bool,
    *,
    actual: Any,
    limit: Any,
    message: str,
) -> None:
    checks.append(
        {
            "rule": rule,
            "status": "passed" if passed else "failed",
            "actual": actual,
            "limit": limit,
            "message": message,
        }
    )


def finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def is_mandate_policy(policy: dict[str, Any]) -> bool:
    return str(policy.get("version")) in {"1.1.0", "1.2.0", "1.3.0"}


def is_layered_policy(policy: dict[str, Any]) -> bool:
    return str(policy.get("version")) in {"1.2.0", "1.3.0"}


def layered_thresholds(risk: dict[str, Any]) -> dict[str, float] | None:
    names = (
        "daily_new_risk_stop",
        "max_daily_loss",
        "daily_major_anomaly_loss",
        "drawdown_warning",
        "drawdown_de_risk",
        "max_peak_to_trough_drawdown",
    )
    values = {name: risk.get(name) for name in names}
    if not all(finite_number(value) and value > 0 for value in values.values()):
        return None
    if not (
        values["daily_new_risk_stop"]
        < values["max_daily_loss"]
        < values["daily_major_anomaly_loss"]
        and values["drawdown_warning"]
        < values["drawdown_de_risk"]
        < values["max_peak_to_trough_drawdown"]
    ):
        return None
    return {name: float(value) for name, value in values.items()}


def derive_risk_state(
    daily_pnl: Any,
    drawdown_twd: Any,
    risk: dict[str, Any],
    policy: dict[str, Any],
) -> str:
    if not is_layered_policy(policy):
        return "normal"
    thresholds = layered_thresholds(risk)
    if thresholds is None or not finite_number(daily_pnl) or not finite_number(drawdown_twd):
        return "invalid"
    daily_loss = max(0.0, -float(daily_pnl))
    drawdown = max(0.0, float(drawdown_twd))
    if (
        daily_loss >= thresholds["daily_major_anomaly_loss"]
        or drawdown >= thresholds["max_peak_to_trough_drawdown"]
    ):
        return "major_anomaly"
    if daily_loss >= thresholds["max_daily_loss"]:
        return "forced_pause"
    if drawdown >= thresholds["drawdown_de_risk"]:
        return "de_risk"
    if daily_loss >= thresholds["daily_new_risk_stop"]:
        return "new_risk_blocked"
    if drawdown >= thresholds["drawdown_warning"]:
        return "warning"
    return "normal"


def snapshot_risk_state(
    snapshot: dict[str, Any] | None,
    context: dict[str, Any],
    policy: dict[str, Any],
) -> str:
    if not isinstance(snapshot, dict):
        return "invalid"
    realized = snapshot.get("daily_realized_pnl")
    unrealized = snapshot.get("daily_unrealized_pnl")
    daily_pnl = (
        float(realized) + float(unrealized)
        if finite_number(realized) and finite_number(unrealized)
        else None
    )
    equity = snapshot.get("equity")
    high_water = snapshot.get("account_high_water_mark")
    drawdown = (
        float(high_water) - float(equity)
        if finite_number(high_water)
        and high_water > 0
        and finite_number(equity)
        else None
    )
    risk = context.get("risk") if isinstance(context.get("risk"), dict) else {}
    return derive_risk_state(daily_pnl, drawdown, risk, policy)


def resolve_snapshot(proposal_path: Path, value: Any) -> Path | None:
    if not isinstance(value, str) or not value.strip():
        return None
    candidate = Path(value)
    if not candidate.is_absolute():
        repository_candidate = (REPOSITORY_ROOT / candidate).resolve()
        if repository_candidate.exists():
            return repository_candidate
        candidate = proposal_path.parent / candidate
    return candidate.resolve()


def parse_timestamp(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def evaluate_rules(
    proposal: dict[str, Any],
    context: dict[str, Any],
    snapshot: dict[str, Any] | None,
    simulation_capital: dict[str, Any] | None,
    overnight_stress: dict[str, Any] | None,
    policy: dict[str, Any],
    evaluation_time: datetime,
) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    order = proposal.get("order") if isinstance(proposal.get("order"), dict) else {}
    strategy = (
        proposal.get("strategy") if isinstance(proposal.get("strategy"), dict) else {}
    )
    risk = context.get("risk") if isinstance(context.get("risk"), dict) else {}
    mode = context.get("mode")
    proposal_mode = proposal.get("mode")
    product = order.get("product")
    products = context.get("products") if isinstance(context.get("products"), list) else []
    strict_mandate = is_mandate_policy(policy)
    layered_mandate = is_layered_policy(policy)

    check(
        checks,
        "task_match",
        bool(proposal.get("task_id")) and proposal.get("task_id") == context.get("task_id"),
        actual=proposal.get("task_id"),
        limit=context.get("task_id"),
        message="Proposal 與 Context 的 task_id 必須一致",
    )
    check(
        checks,
        "mode_match",
        bool(proposal_mode) and proposal_mode == mode,
        actual=proposal_mode,
        limit=mode,
        message="Proposal 與 Context 的 mode 必須一致",
    )
    trading_modes = ("paper", "simulation", "live")
    check(
        checks,
        "trading_mode",
        mode in trading_modes,
        actual=mode,
        limit=list(trading_modes),
        message="只有 paper、simulation 或 live 可提出交易",
    )
    check(
        checks,
        "product_allowed",
        bool(product) and product in products,
        actual=product,
        limit=products,
        message="商品必須由 Context 明確允許",
    )

    allowed_status = policy.get("strategy_status_by_mode", {}).get(mode, [])
    lifecycle_status = strategy.get("lifecycle_status")
    check(
        checks,
        "strategy_validated",
        bool(lifecycle_status) and lifecycle_status in allowed_status,
        actual=lifecycle_status,
        limit=allowed_status,
        message="策略生命週期必須符合任務模式",
    )

    quantity = order.get("quantity")
    quantity_valid = isinstance(quantity, int) and not isinstance(quantity, bool) and quantity > 0
    check(
        checks,
        "quantity_positive_integer",
        quantity_valid,
        actual=quantity,
        limit="正整數",
        message="口數必須是正整數",
    )
    max_order = risk.get("max_contracts_per_order")
    check(
        checks,
        "max_contracts_per_order",
        quantity_valid
        and isinstance(max_order, int)
        and max_order > 0
        and quantity <= max_order,
        actual=quantity,
        limit=max_order,
        message="單筆口數不可超過限額，限額缺失或為零時拒絕",
    )

    allowed_values = policy.get("allowed_order_values", {})
    for field, rule_name in (
        ("action", "action_allowed"),
        ("position_effect", "position_effect_allowed"),
        ("price_type", "price_type_allowed"),
        ("time_in_force", "time_in_force_allowed"),
    ):
        allowed = allowed_values.get(field, [])
        check(
            checks,
            rule_name,
            order.get(field) in allowed,
            actual=order.get(field),
            limit=allowed,
            message=f"{field} 必須在固定允許清單",
        )
    price_type = order.get("price_type")
    price = order.get("price")
    context_execution = (
        context.get("execution")
        if isinstance(context.get("execution"), dict)
        else {}
    )
    expected_opening_price_type = context_execution.get("opening_price_type")
    if (
        str(policy.get("version")) == "1.3.0"
        and order.get("position_effect") == "Open"
    ):
        check(
            checks,
            "context_opening_price_type",
            expected_opening_price_type in ("LMT", "MKT")
            and price_type == expected_opening_price_type,
            actual=price_type,
            limit=expected_opening_price_type,
            message="Policy 1.3開倉委託類型必須與活動Context完全一致",
        )
    check(
        checks,
        "limit_price_valid",
        price_type != "LMT" or (finite_number(price) and price > 0),
        actual=price,
        limit="LMT 必須大於 0",
        message="限價委託必須提供正價格",
    )
    check(
        checks,
        "contract_present",
        isinstance(order.get("contract"), str) and bool(order.get("contract").strip()),
        actual=order.get("contract"),
        limit="非空白契約",
        message="必須指定明確契約",
    )
    if strict_mandate and order.get("position_effect") == "Open":
        planned_loss = order.get("planned_loss_twd")
        stop_price = order.get("protective_stop_price")
        point_value = risk.get("point_value_twd")
        cost_buffer = risk.get("round_trip_cost_buffer_twd")
        recomputed_loss = (
            abs(float(price) - float(stop_price))
            * float(point_value)
            * int(quantity)
            + float(cost_buffer)
            if (
                price_type == "LMT"
                and finite_number(price)
                and finite_number(stop_price)
                and finite_number(point_value)
                and point_value > 0
                and finite_number(cost_buffer)
                and cost_buffer >= 0
                and quantity_valid
            )
            else None
        )
        stop_direction_valid = (
            finite_number(price)
            and finite_number(stop_price)
            and stop_price > 0
            and (
                (order.get("action") == "Buy" and stop_price < price)
                or (order.get("action") == "Sell" and stop_price > price)
            )
        )
        max_planned_loss = risk.get("max_planned_loss_per_trade")
        check(
            checks,
            "protective_stop_direction",
            stop_direction_valid,
            actual={"entry": price, "stop": stop_price, "action": order.get("action")},
            limit="停損價必須位於開倉方向的不利側",
            message="保護性停損方向必須有效",
        )
        check(
            checks,
            "max_planned_loss_per_trade",
            finite_number(planned_loss)
            and finite_number(recomputed_loss)
            and finite_number(max_planned_loss)
            and max_planned_loss > 0
            and planned_loss >= recomputed_loss
            and planned_loss <= max_planned_loss,
            actual={
                "declared_twd": planned_loss,
                "recomputed_twd": recomputed_loss,
            },
            limit=max_planned_loss,
            message="預定損失必須涵蓋停損價差與成本，且不可超過單筆上限",
        )
        if layered_mandate:
            qualification = (
                proposal.get("risk_qualification")
                if isinstance(proposal.get("risk_qualification"), dict)
                else {}
            )
            overnight = qualification.get("overnight_position")
            weekend = qualification.get("weekend_position")
            check(
                checks,
                "holding_period_qualification_present",
                isinstance(overnight, bool) and isinstance(weekend, bool),
                actual={"overnight_position": overnight, "weekend_position": weekend},
                limit="兩個欄位都必須是布林值",
                message="Policy 1.2 開倉必須明確聲明是否隔夜及週末持倉",
            )
            if str(policy.get("version")) == "1.2.0":
                check(
                    checks,
                    "initial_live_weekend_position_forbidden",
                    weekend is False,
                    actual=weekend,
                    limit=False,
                    message="Policy 1.2 第一次實盤前禁止週末持倉",
                )
            else:
                check(
                    checks,
                    "weekend_requires_overnight_qualification",
                    weekend is False or overnight is True,
                    actual={"overnight_position": overnight, "weekend_position": weekend},
                    limit="週末持倉必須同時聲明隔夜並通過壓力證據",
                    message="Policy 1.3 由Agent決定週末持倉，但不得省略隔夜資格",
                )
            stress_checks = (
                overnight_stress.get("checks")
                if isinstance(overnight_stress, dict)
                and isinstance(overnight_stress.get("checks"), list)
                else []
            )
            buffered_check = next(
                (
                    item
                    for item in stress_checks
                    if isinstance(item, dict)
                    and item.get("rule") == "buffered_overnight_worst_loss"
                ),
                None,
            )
            stress_valid = (
                isinstance(overnight_stress, dict)
                and overnight_stress.get("source_tool") == "risk"
                and overnight_stress.get("decision") == "account_limits_passed"
                and overnight_stress.get("strategy_id") == strategy.get("strategy_id")
                and str(overnight_stress.get("strategy_version"))
                == str(strategy.get("version"))
                and str(overnight_stress.get("execution_product", "")).upper()
                == str(product or "").upper()
                and isinstance(buffered_check, dict)
                and buffered_check.get("passed") is True
            )
            check(
                checks,
                "overnight_stress_qualified",
                overnight is False or stress_valid,
                actual={
                    "overnight_position": overnight,
                    "stress_id": (
                        overnight_stress.get("stress_id")
                        if isinstance(overnight_stress, dict)
                        else None
                    ),
                    "stress_decision": (
                        overnight_stress.get("decision")
                        if isinstance(overnight_stress, dict)
                        else None
                    ),
                },
                limit="隔夜開倉必須綁定同策略、同商品且通過1.25倍緩衝的 Risk Stress",
                message="隔夜策略缺少合格的帳戶壓力證據",
            )

    snapshot_ok = isinstance(snapshot, dict)
    check(
        checks,
        "broker_snapshot_present",
        snapshot_ok,
        actual="present" if snapshot_ok else "missing",
        limit="required",
        message="必須提供 Broker Snapshot",
    )
    if snapshot_ok:
        check(
            checks,
            "broker_snapshot_verified",
            snapshot.get("source_tool") == "broker" and snapshot.get("verified") is True,
            actual={
                "source_tool": snapshot.get("source_tool"),
                "verified": snapshot.get("verified"),
            },
            limit={"source_tool": "broker", "verified": True},
            message="Snapshot 必須由 Broker Tool 驗證",
        )
        is_fixture = snapshot.get("test_fixture") is True
        check(
            checks,
            "broker_snapshot_scope",
            not is_fixture
            or (
                context.get("test_only") is True
                and proposal.get("test_only") is True
                and mode in {"paper", "simulation"}
            ),
            actual={
                "test_fixture": is_fixture,
                "context_test_only": context.get("test_only"),
                "proposal_test_only": proposal.get("test_only"),
            },
            limit="測試 Fixture 只能用於 test_only Paper／Simulation",
            message="測試 Snapshot 不得進入一般或 Live 任務",
        )
        as_of = parse_timestamp(snapshot.get("as_of"))
        max_age = risk.get("max_snapshot_age_minutes")
        age_minutes = (
            (evaluation_time - as_of.astimezone(TAIPEI)).total_seconds() / 60
            if as_of
            else None
        )
        current = (
            age_minutes is not None
            and age_minutes >= -1
            and finite_number(max_age)
            and max_age > 0
            and age_minutes <= max_age
        )
        check(
            checks,
            "broker_snapshot_current",
            current,
            actual=age_minutes,
            limit=max_age,
            message="Broker Snapshot 必須在 Context 時效內",
        )
        current_contracts = snapshot.get("current_total_contracts")
        max_total = risk.get("max_total_contracts")
        resulting = (
            current_contracts + quantity
            if finite_number(current_contracts)
            and quantity_valid
            and order.get("position_effect") == "Open"
            else current_contracts
        )
        check(
            checks,
            "max_total_contracts",
            finite_number(resulting)
            and isinstance(max_total, int)
            and max_total >= 0
            and resulting <= max_total,
            actual=resulting,
            limit=max_total,
            message="交易後總口數不可超過限額",
        )
        realized = snapshot.get("daily_realized_pnl")
        unrealized = snapshot.get("daily_unrealized_pnl")
        daily_pnl = (
            realized + unrealized
            if finite_number(realized) and finite_number(unrealized)
            else None
        )
        if layered_mandate:
            thresholds = layered_thresholds(risk)
            is_open = order.get("position_effect") == "Open"
            check(
                checks,
                "layered_risk_thresholds_valid",
                thresholds is not None,
                actual={
                    "daily_new_risk_stop": risk.get("daily_new_risk_stop"),
                    "daily_forced_pause": risk.get("max_daily_loss"),
                    "daily_major_anomaly": risk.get("daily_major_anomaly_loss"),
                    "drawdown_warning": risk.get("drawdown_warning"),
                    "drawdown_de_risk": risk.get("drawdown_de_risk"),
                    "drawdown_hard_stop": risk.get("max_peak_to_trough_drawdown"),
                },
                limit="每日與回撤門檻必須完整且嚴格遞增",
                message="Risk Policy 1.2 分層門檻缺失或順序無效",
            )
            daily_loss = max(0.0, -float(daily_pnl)) if finite_number(daily_pnl) else None
            for rule, threshold_name, message in (
                (
                    "daily_new_risk_stop",
                    "daily_new_risk_stop",
                    "達 5% 後只允許降低風險，不得開新倉",
                ),
                (
                    "daily_forced_pause",
                    "max_daily_loss",
                    "達 7.5% 後必須暫停並只允許降低風險",
                ),
                (
                    "daily_major_anomaly",
                    "daily_major_anomaly_loss",
                    "達 10% 後視為重大異常，只允許降低風險",
                ),
            ):
                threshold = thresholds.get(threshold_name) if thresholds else None
                check(
                    checks,
                    rule,
                    finite_number(daily_loss)
                    and finite_number(threshold)
                    and (not is_open or daily_loss < threshold),
                    actual=daily_loss,
                    limit=threshold,
                    message=message,
                )
        else:
            max_loss = risk.get("max_daily_loss")
            check(
                checks,
                "max_daily_loss",
                finite_number(daily_pnl)
                and finite_number(max_loss)
                and max_loss > 0
                and daily_pnl >= -max_loss,
                actual=daily_pnl,
                limit=-max_loss if finite_number(max_loss) else max_loss,
                message="當日損益不可低於每日虧損限制",
            )
        if strict_mandate:
            equity = snapshot.get("equity")
            high_water = snapshot.get("account_high_water_mark")
            drawdown_twd = (
                float(high_water) - float(equity)
                if finite_number(high_water)
                and high_water > 0
                and finite_number(equity)
                else None
            )
            max_drawdown = risk.get("max_peak_to_trough_drawdown")
            check(
                checks,
                "max_peak_to_trough_drawdown",
                finite_number(drawdown_twd)
                and finite_number(max_drawdown)
                and max_drawdown > 0
                and (
                    not layered_mandate
                    or order.get("position_effect") != "Open"
                    or drawdown_twd < max_drawdown
                )
                and (layered_mandate or drawdown_twd <= max_drawdown),
                actual=drawdown_twd,
                limit=max_drawdown,
                message="帳戶由高水位起算的回撤不可超過硬上限",
            )
            if layered_mandate:
                thresholds = layered_thresholds(risk)
                de_risk = thresholds.get("drawdown_de_risk") if thresholds else None
                check(
                    checks,
                    "drawdown_de_risk",
                    finite_number(drawdown_twd)
                    and finite_number(de_risk)
                    and (
                        order.get("position_effect") != "Open"
                        or drawdown_twd < de_risk
                    ),
                    actual=drawdown_twd,
                    limit=de_risk,
                    message="達 15% 回撤後只允許降低風險",
                )
        estimated_margin = order.get("estimated_margin")
        broker_available_margin = snapshot.get("available_margin")
        use_simulation_capital = (
            mode == "simulation"
            and context.get("test_only") is True
            and snapshot.get("simulation") is True
            and finite_number(broker_available_margin)
            and broker_available_margin <= 0
        )
        if use_simulation_capital:
            ledger_valid = (
                isinstance(simulation_capital, dict)
                and simulation_capital.get("source_tool") == "risk"
                and simulation_capital.get("mode") == "simulation"
                and simulation_capital.get("test_only") is True
                and simulation_capital.get("task_id") == context.get("task_id")
                and finite_number(simulation_capital.get("available_capital"))
                and simulation_capital.get("available_capital") > 0
            )
            check(
                checks,
                "simulation_capital_ledger",
                ledger_valid,
                actual="valid" if ledger_valid else "missing_or_invalid",
                limit="同 task 的 test-only Risk Ledger",
                message="零保證金 Simulation 必須使用隔離的 Risk Capital Ledger",
            )
            available_margin = (
                simulation_capital.get("available_capital")
                if ledger_valid
                else None
            )
        else:
            available_margin = broker_available_margin
        max_util = risk.get("max_margin_utilization")
        if strict_mandate:
            equity_for_margin = snapshot.get("equity")
            existing_reserved = snapshot.get("reserved_margin")
            if (
                not finite_number(existing_reserved)
                and finite_number(equity_for_margin)
                and finite_number(broker_available_margin)
            ):
                existing_reserved = max(
                    0.0,
                    float(equity_for_margin) - float(broker_available_margin),
                )
            projected_margin = (
                float(existing_reserved) + float(estimated_margin)
                if finite_number(existing_reserved)
                and finite_number(estimated_margin)
                and order.get("position_effect") == "Open"
                else existing_reserved
            )
            margin_ratio = (
                float(projected_margin) / float(equity_for_margin)
                if finite_number(projected_margin)
                and finite_number(equity_for_margin)
                and equity_for_margin > 0
                else None
            )
        else:
            margin_ratio = (
                estimated_margin / available_margin
                if finite_number(estimated_margin)
                and finite_number(available_margin)
                and available_margin > 0
                else None
            )
        check(
            checks,
            "max_margin_utilization",
            finite_number(margin_ratio)
            and finite_number(max_util)
            and 0 < max_util <= 1
            and margin_ratio <= max_util,
            actual=margin_ratio,
            limit=max_util,
            message="預估保證金使用率不可超過限額",
        )
        active_stops = snapshot.get("active_stop_conditions")
        check(
            checks,
            "no_active_stop_condition",
            isinstance(active_stops, list) and len(active_stops) == 0,
            actual=active_stops,
            limit=[],
            message="存在停止條件時永遠拒絕",
        )
    live_approved = context.get("live_trading_approved") is True
    check(
        checks,
        "live_human_approval",
        mode != "live" or live_approved,
        actual=live_approved,
        limit=True if mode == "live" else "not_required",
        message="實盤必須具有人類明確批准",
    )
    return checks


def decision_identity(hashes: list[str], policy_version: Any, kind: str) -> str:
    material = "|".join([kind, str(policy_version), *hashes]).encode("utf-8")
    return f"risk-{hashlib.sha256(material).hexdigest()[:20]}"


def persist_decision(decision: dict[str, Any], dry_run: bool) -> tuple[str | None, str]:
    if dry_run:
        canonical = json.dumps(
            decision,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        digest = hashlib.sha256(canonical).hexdigest()
        return None, digest
    DECISION_ROOT.mkdir(parents=True, exist_ok=True)
    path = DECISION_ROOT / f"{decision['decision_id']}.json"
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8"))
        comparable_existing = {key: value for key, value in existing.items() if key != "created_at"}
        comparable_new = {key: value for key, value in decision.items() if key != "created_at"}
        if comparable_existing != comparable_new:
            raise CliError(7, "decision_conflict", "既有 Risk Decision 不可覆寫")
        decision["created_at"] = existing.get("created_at")
    else:
        rendered = json.dumps(decision, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        path.write_text(rendered, encoding="utf-8")
    artifact_digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return str(path), artifact_digest


def command_health(_: argparse.Namespace) -> tuple[dict[str, Any], int]:
    policy, path, digest = load_policy()
    return (
        envelope(
            "health",
            data={
                "ready": True,
                "policy_id": policy.get("policy_id"),
                "policy_version": policy.get("version"),
                "default_action": policy.get("default_action"),
                "rejection_overridable": False,
            },
            evidence=[{"type": "risk_policy", "path": str(path), "sha256": digest}],
        ),
        0,
    )


def command_evaluate(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    proposal, proposal_path, proposal_hash = load_yaml(args.proposal, "Proposal")
    context, context_path, context_hash = load_yaml(args.context, "Context")
    policy, policy_path, policy_hash = load_policy(context)
    snapshot_path = resolve_snapshot(proposal_path, proposal.get("account_snapshot"))
    snapshot = None
    snapshot_hash = "missing"
    simulation_capital = None
    simulation_capital_hash = "missing"
    overnight_stress = None
    overnight_stress_hash = "missing"
    evidence = [
        {"type": "proposal", "path": str(proposal_path), "sha256": proposal_hash},
        {"type": "task_context", "path": str(context_path), "sha256": context_hash},
        {"type": "risk_policy", "path": str(policy_path), "sha256": policy_hash},
    ]
    gate_valid, gate_actual, gate_path, gate_hash = automation_gate_requirement(
        context,
        proposal,
        getattr(args, "automation_gate", None),
    )
    if gate_path is not None and gate_hash is not None:
        evidence.append(
            {
                "type": "automation_gate",
                "path": str(gate_path),
                "sha256": gate_hash,
            }
        )
    if snapshot_path and snapshot_path.is_file():
        snapshot, snapshot_path, snapshot_hash = load_yaml(snapshot_path, "Broker Snapshot")
        evidence.append(
            {"type": "broker_snapshot", "path": str(snapshot_path), "sha256": snapshot_hash}
        )
    capital_path = resolve_snapshot(
        proposal_path,
        proposal.get("simulation_capital_ledger"),
    )
    if capital_path and capital_path.is_file():
        simulation_capital, capital_path, simulation_capital_hash = load_json(
            capital_path,
            "Simulation Capital Ledger",
        )
        evidence.append(
            {
                "type": "simulation_capital_ledger",
                "path": str(capital_path),
                "sha256": simulation_capital_hash,
            }
        )
    qualification = (
        proposal.get("risk_qualification")
        if isinstance(proposal.get("risk_qualification"), dict)
        else {}
    )
    stress_path = resolve_snapshot(
        proposal_path,
        qualification.get("overnight_stress_artifact"),
    )
    if stress_path and stress_path.is_file():
        overnight_stress, stress_path, overnight_stress_hash = load_json(
            stress_path,
            "Overnight Risk Stress",
        )
        evidence.append(
            {
                "type": "overnight_risk_stress",
                "path": str(stress_path),
                "sha256": overnight_stress_hash,
            }
        )
    evaluation_time = datetime.now(TAIPEI).replace(second=0, microsecond=0)
    checks = evaluate_rules(
        proposal,
        context,
        snapshot,
        simulation_capital,
        overnight_stress,
        policy,
        evaluation_time,
    )
    check(
        checks,
        "automation_gate_required_and_valid",
        gate_valid,
        actual=gate_actual,
        limit="Context要求時必須是同週期、同排程、同契約且允許新風險的Gate",
        message="新風險必須先通過不可變Automation Gate",
    )
    risk_state = snapshot_risk_state(snapshot, context, policy)
    approved = all(item["status"] == "passed" for item in checks)
    decision_id = decision_identity(
        [
            proposal_hash,
            context_hash,
            snapshot_hash,
            simulation_capital_hash,
            overnight_stress_hash,
            gate_hash or "not_required",
            policy_hash,
            evaluation_time.isoformat(),
        ],
        policy.get("version"),
        "evaluate",
    )
    decision = {
        "schema_version": "1",
        "decision_id": decision_id,
        "decision": "approved" if approved else "rejected",
        "overridable": False,
        "created_at": evaluation_time.isoformat(),
        "task_id": context.get("task_id"),
        "proposal_id": proposal.get("proposal_id"),
        "policy_id": policy.get("policy_id"),
        "policy_version": policy.get("version"),
        "risk_state": risk_state,
        "checks": checks,
        "evidence": evidence,
    }
    artifact, digest = persist_decision(decision, args.dry_run)
    return (
        envelope(
            "evaluate",
            status="ok" if approved else "rejected",
            data={
                "decision_id": decision_id,
                "decision": decision["decision"],
                "risk_state": risk_state,
                "overridable": False,
                "dry_run": args.dry_run,
                "artifact": artifact,
                "sha256": digest,
                "checks": checks,
            },
            evidence=evidence,
        ),
        0 if approved else 5,
    )


def command_monitor(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    synthetic = {
        "proposal_id": "monitor-only",
        "task_id": None,
        "mode": None,
        "strategy": {},
        "order": {},
        "account_snapshot": args.positions,
    }
    context, context_path, context_hash = load_yaml(args.context, "Context")
    synthetic["task_id"] = context.get("task_id")
    synthetic["mode"] = context.get("mode")
    with Path(args.positions).resolve().open("rb") as stream:
        snapshot_hash = hashlib.sha256(stream.read()).hexdigest()
    snapshot, snapshot_path, _ = load_yaml(args.positions, "Positions Snapshot")
    risk = context.get("risk") if isinstance(context.get("risk"), dict) else {}
    policy, policy_path, policy_hash = load_policy(context)
    checks: list[dict[str, Any]] = []
    check(
        checks,
        "broker_snapshot_verified",
        snapshot.get("source_tool") == "broker" and snapshot.get("verified") is True,
        actual={
            "source_tool": snapshot.get("source_tool"),
            "verified": snapshot.get("verified"),
        },
        limit={"source_tool": "broker", "verified": True},
        message="Monitor Snapshot 必須由 Broker Tool 驗證",
    )
    is_fixture = snapshot.get("test_fixture") is True
    check(
        checks,
        "broker_snapshot_scope",
        not is_fixture or context.get("test_only") is True,
        actual={
            "test_fixture": is_fixture,
            "context_test_only": context.get("test_only"),
        },
        limit="Fixture 只能用於 test_only Context",
        message="測試 Snapshot 不得進入一般營運監控",
    )
    evaluation_time = datetime.now(TAIPEI).replace(second=0, microsecond=0)
    as_of = parse_timestamp(snapshot.get("as_of"))
    max_age = risk.get("max_snapshot_age_minutes")
    snapshot_time = as_of.astimezone(TAIPEI) if as_of else None
    freshness_not_before = (
        snapshot_time - timedelta(minutes=1)
        if snapshot_time is not None
        else None
    )
    freshness_expires_at = (
        snapshot_time + timedelta(minutes=float(max_age))
        if snapshot_time is not None
        and finite_number(max_age)
        and max_age > 0
        else None
    )
    if freshness_not_before is None or freshness_expires_at is None:
        freshness_state = "invalid"
    elif evaluation_time < freshness_not_before:
        freshness_state = "future"
    elif evaluation_time <= freshness_expires_at:
        freshness_state = "current"
    else:
        freshness_state = "stale"
    check(
        checks,
        "broker_snapshot_current",
        freshness_state == "current",
        actual={
            "state": freshness_state,
            "as_of": snapshot_time.isoformat() if snapshot_time else None,
            "not_before": (
                freshness_not_before.isoformat()
                if freshness_not_before
                else None
            ),
            "expires_at": (
                freshness_expires_at.isoformat()
                if freshness_expires_at
                else None
            ),
        },
        limit={
            "state": "current",
            "max_snapshot_age_minutes": max_age,
        },
        message="Monitor Snapshot 必須在 Context 時效內",
    )
    total = snapshot.get("current_total_contracts")
    max_total = risk.get("max_total_contracts")
    check(
        checks,
        "max_total_contracts",
        finite_number(total)
        and isinstance(max_total, int)
        and max_total >= 0
        and total <= max_total,
        actual=total,
        limit=max_total,
        message="目前總口數不可超過限額",
    )
    realized = snapshot.get("daily_realized_pnl")
    unrealized = snapshot.get("daily_unrealized_pnl")
    daily_pnl = (
        realized + unrealized
        if finite_number(realized) and finite_number(unrealized)
        else None
    )
    layered_mandate = is_layered_policy(policy)
    if layered_mandate:
        thresholds = layered_thresholds(risk)
        check(
            checks,
            "layered_risk_thresholds_valid",
            thresholds is not None,
            actual={
                "daily_new_risk_stop": risk.get("daily_new_risk_stop"),
                "daily_forced_pause": risk.get("max_daily_loss"),
                "daily_major_anomaly": risk.get("daily_major_anomaly_loss"),
                "drawdown_warning": risk.get("drawdown_warning"),
                "drawdown_de_risk": risk.get("drawdown_de_risk"),
                "drawdown_hard_stop": risk.get("max_peak_to_trough_drawdown"),
            },
            limit="每日與回撤門檻必須完整且嚴格遞增",
            message="Risk Policy 1.2 分層門檻缺失或順序無效",
        )
        daily_loss = max(0.0, -float(daily_pnl)) if finite_number(daily_pnl) else None
        for rule, threshold_name, message in (
            ("daily_new_risk_stop", "daily_new_risk_stop", "達 5% 後禁止新增風險"),
            ("daily_forced_pause", "max_daily_loss", "達 7.5% 後強制暫停"),
            (
                "daily_major_anomaly",
                "daily_major_anomaly_loss",
                "達 10% 後視為重大異常並要求人類審核",
            ),
        ):
            threshold = thresholds.get(threshold_name) if thresholds else None
            check(
                checks,
                rule,
                finite_number(daily_loss)
                and finite_number(threshold)
                and daily_loss < threshold,
                actual=daily_loss,
                limit=threshold,
                message=message,
            )
    else:
        max_loss = risk.get("max_daily_loss")
        check(
            checks,
            "max_daily_loss",
            finite_number(daily_pnl)
            and finite_number(max_loss)
            and max_loss > 0
            and daily_pnl >= -max_loss,
            actual=daily_pnl,
            limit=-max_loss if finite_number(max_loss) else max_loss,
            message="當日損益不可低於每日虧損限制",
        )
    equity = snapshot.get("equity")
    drawdown_twd = None
    if is_mandate_policy(policy):
        high_water = snapshot.get("account_high_water_mark")
        drawdown_twd = (
            float(high_water) - float(equity)
            if finite_number(high_water)
            and high_water > 0
            and finite_number(equity)
            else None
        )
        max_drawdown = risk.get("max_peak_to_trough_drawdown")
        check(
            checks,
            "max_peak_to_trough_drawdown",
            finite_number(drawdown_twd)
            and finite_number(max_drawdown)
            and max_drawdown > 0
            and drawdown_twd <= max_drawdown,
            actual=drawdown_twd,
            limit=max_drawdown,
            message="帳戶由高水位起算的回撤不可超過硬上限",
        )
        if layered_mandate:
            thresholds = layered_thresholds(risk)
            de_risk = thresholds.get("drawdown_de_risk") if thresholds else None
            check(
                checks,
                "drawdown_de_risk",
                finite_number(drawdown_twd)
                and finite_number(de_risk)
                and drawdown_twd < de_risk,
                actual=drawdown_twd,
                limit=de_risk,
                message="達 15% 回撤後必須降低風險",
            )
    available_margin = snapshot.get("available_margin")
    margin_utilization = (
        max(0.0, float(equity) - float(available_margin)) / float(equity)
        if finite_number(equity)
        and equity > 0
        and finite_number(available_margin)
        else None
    )
    max_utilization = risk.get("max_margin_utilization")
    check(
        checks,
        "max_margin_utilization",
        finite_number(margin_utilization)
        and finite_number(max_utilization)
        and 0 < max_utilization <= 1
        and margin_utilization <= max_utilization,
        actual=margin_utilization,
        limit=max_utilization,
        message="目前保證金使用率不可超過限額",
    )
    stops = snapshot.get("active_stop_conditions")
    check(
        checks,
        "no_active_stop_condition",
        isinstance(stops, list) and len(stops) == 0,
        actual=stops,
        limit=[],
        message="存在停止條件時拒絕繼續持有",
    )
    risk_state = derive_risk_state(daily_pnl, drawdown_twd, risk, policy)
    safe = all(item["status"] == "passed" for item in checks)
    check_state_hash = hashlib.sha256(
        json.dumps(
            checks,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    decision_id = decision_identity(
        [snapshot_hash, context_hash, policy_hash, check_state_hash],
        policy.get("version"),
        "monitor",
    )
    decision = {
        "schema_version": "1",
        "decision_id": decision_id,
        "decision": "approved" if safe else "rejected",
        "overridable": False,
        "created_at": evaluation_time.isoformat(),
        "task_id": context.get("task_id"),
        "policy_id": policy.get("policy_id"),
        "policy_version": policy.get("version"),
        "risk_state": risk_state,
        "checks": checks,
        "evidence": [
            {
                "type": "task_context",
                "path": str(context_path),
                "sha256": context_hash,
            },
            {"type": "positions_snapshot", "path": str(snapshot_path), "sha256": snapshot_hash},
            {"type": "risk_policy", "path": str(policy_path), "sha256": policy_hash},
        ],
    }
    artifact, digest = persist_decision(decision, args.dry_run)
    return (
        envelope(
            "monitor",
            status="ok" if safe else "rejected",
            data={
                "decision_id": decision_id,
                "decision": decision["decision"],
                "risk_state": risk_state,
                "overridable": False,
                "dry_run": args.dry_run,
                "artifact": artifact,
                "sha256": digest,
                "checks": checks,
            },
            evidence=decision["evidence"],
        ),
        0 if safe else 5,
    )


def command_explain(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    candidate = Path(args.decision)
    if not candidate.is_file():
        candidate = DECISION_ROOT / f"{args.decision}.json"
    if not candidate.is_file():
        raise CliError(2, "decision_not_found", "Risk Decision 不存在")
    try:
        decision = json.loads(candidate.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "decision_invalid", "Risk Decision 無法驗證") from exc
    return (
        envelope(
            "explain",
            data=decision,
            evidence=[
                {
                    "type": "risk_decision",
                    "path": str(candidate.resolve()),
                    "sha256": hashlib.sha256(candidate.read_bytes()).hexdigest(),
                }
            ],
        ),
        0,
    )


def command_export_stress(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    if not re.fullmatch(r"stress-[a-f0-9]{20}", args.stress):
        raise CliError(2, "artifact_id_invalid", "Risk Stress ID 格式無效")
    matches: list[Path] = []
    root = STRESS_ROOT.resolve()
    if STRESS_ROOT.is_dir():
        for candidate in STRESS_ROOT.glob("*.json"):
            try:
                resolved = candidate.resolve(strict=True)
                if resolved.parent != root or not resolved.is_file():
                    continue
                document = json.loads(resolved.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                continue
            if isinstance(document, dict) and document.get("stress_id") == args.stress:
                matches.append(candidate)
    if not matches:
        raise CliError(2, "stress_not_found", "找不到 Risk Stress Qualification Artifact")
    if len(matches) != 1:
        raise CliError(4, "stress_ambiguous", "Risk Stress ID 對應到多份 Artifact")
    try:
        data, _ = export_json_chunk(
            source=matches[0],
            allowed_root=STRESS_ROOT,
            artifact_id=args.stress,
            identity_field="stress_id",
            chunk_index=args.chunk,
        )
    except QualificationExportError as exc:
        raise CliError(2, exc.code, exc.message) from exc
    return (
        envelope(
            "export-stress",
            data=data,
            evidence=[
                {
                    "type": "risk_stress",
                    "artifact_id": args.stress,
                    "sha256": data["sha256"],
                }
            ],
            warnings=["匯出內容只供 Qualification 驗證，不批准 Paper 或 Live"],
        ),
        0,
    )


def command_stress_backtest(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    run, run_path, run_hash = load_json(args.run, "Backtest Run")
    profile, profile_path, profile_hash = load_yaml(
        args.execution_profile,
        "Execution Profile",
    )
    mandate, mandate_path, mandate_hash = load_yaml(args.mandate, "Investment Mandate")
    if (
        run.get("execution_status") != "completed"
        or not isinstance(run.get("result", {}).get("round_trip_log"), list)
        or str(profile.get("signal_product", "")).upper()
        != str(run.get("data_product", "")).upper()
        or profile.get("status") != "validated_for_paper_planning"
        or mandate.get("status")
        not in ("approved_for_research_and_paper_planning", "approved")
    ):
        raise CliError(4, "stress_input_mismatch", "Backtest、Execution Profile 或 Mandate 不相容")
    eligible = profile.get("eligible_strategies")
    if not isinstance(eligible, list) or not any(
        isinstance(item, dict)
        and item.get("strategy_id") == run.get("strategy_id")
        and str(item.get("version")) == str(run.get("strategy_version"))
        for item in eligible
    ):
        raise CliError(4, "stress_strategy_ineligible", "Execution Profile 未允許此策略版本")
    overlay = profile.get("risk_overlay")
    if (
        not isinstance(overlay, dict)
        or overlay.get("protective_stop_required_for_open") is not True
        or overlay.get("paper_stop_enforced_by_broker_tool") is not True
    ):
        raise CliError(4, "stress_overlay_unavailable", "Execution Profile 未聲明可強制的 Paper 停損")
    if run.get("engine_id") == "tx-foreign-positioning-global-intraday" and (
        profile.get("signal_session") != "day"
        or profile.get("execution_session") != "day"
        or overlay.get("end_of_session_flat_required") is not True
        or overlay.get("mandatory_flat_time") != "13:45"
        or overlay.get("post_session_position_allowed") is not False
        or overlay.get("overnight_position_allowed") is not False
        or overlay.get("weekend_position_allowed") is not False
        or run.get("result", {})
        .get("metrics", {})
        .get("overnight_exposure_observations")
        != 0
        or run.get("result", {})
        .get("metrics", {})
        .get("end_of_day_open_position_observations")
        != 0
    ):
        raise CliError(
            4,
            "stress_day_flat_profile_invalid",
            "外資定位日盤壓力測試必須強制13:45歸零且禁止隔夜與週末曝險",
        )
    accounting = profile.get("accounting")
    capital = mandate.get("capital")
    risk_limits = mandate.get("risk_limits")
    if not all(isinstance(item, dict) for item in (accounting, capital, risk_limits)):
        raise CliError(4, "stress_account_model_invalid", "帳戶壓力模型欄位不完整")
    initial_equity = float(capital.get("amount", 0))
    point_value = float(accounting.get("point_value_twd", 0))
    fee_per_side = float(accounting.get("paper_fee_twd_per_contract_side", -1))
    estimated_margin = float(
        accounting.get("exchange_initial_margin_reference_twd", 0)
    )
    max_planned_loss = float(
        risk_limits.get("maximum_planned_loss_per_trade", {}).get(
            "reference_amount_twd",
            0,
        )
    )
    if run.get("engine_id") == "tx-foreign-positioning-global-intraday" and (
        overlay.get("maximum_contracts") != 1
        or overlay.get("maximum_planned_loss_twd") != max_planned_loss
    ):
        raise CliError(
            4,
            "stress_day_profile_limits_invalid",
            "外資定位日盤壓力測試必須固定最多一口且Profile單筆損失上限須與Mandate一致",
        )
    max_daily_loss = float(
        risk_limits.get("maximum_daily_loss", {}).get("reference_amount_twd", 0)
    )
    max_drawdown = float(
        risk_limits.get("maximum_peak_to_trough_drawdown", {}).get(
            "reference_amount_twd",
            0,
        )
    )
    max_margin = float(
        risk_limits.get("maximum_margin_utilization", {}).get(
            "reference_amount_twd",
            0,
        )
    )
    layered_mandate = str(mandate.get("version")) in {
        "1.2.0",
        "2.0.0",
        "2.0.1",
    }
    daily_policy = risk_limits.get("maximum_daily_loss", {})
    drawdown_policy = risk_limits.get("maximum_peak_to_trough_drawdown", {})
    stress_policy = mandate.get("stress_qualification", {})
    daily_new_risk_stop = float(
        daily_policy.get("new_risk_stop_amount_twd", 0)
    )
    daily_major_anomaly = float(
        daily_policy.get("major_anomaly_amount_twd", 0)
    )
    drawdown_de_risk = float(drawdown_policy.get("de_risk_amount_twd", 0))
    buffer_multiplier = float(
        stress_policy.get("historical_worst_loss_buffer_multiplier", 0)
    )
    if min(
        initial_equity,
        point_value,
        estimated_margin,
        max_planned_loss,
        max_daily_loss,
        max_drawdown,
        max_margin,
    ) <= 0 or fee_per_side < 0:
        raise CliError(4, "stress_account_model_invalid", "帳戶壓力模型數值無效")
    if layered_mandate and not (
        0 < daily_new_risk_stop < max_daily_loss < daily_major_anomaly
        and 0 < drawdown_de_risk < max_drawdown
        and buffer_multiplier >= 1
        and stress_policy.get("buffered_loss_must_not_exceed_daily_forced_pause")
        is True
    ):
        raise CliError(4, "stress_layered_policy_invalid", "分層風險與隔夜緩衝政策無效")
    stop_budget = max_planned_loss - 2 * fee_per_side
    if stop_budget <= 0:
        raise CliError(4, "stress_stop_budget_invalid", "成本已耗盡單筆預定損失額度")
    stop_distance_points = math.floor(stop_budget / point_value)
    if stop_distance_points <= 0:
        raise CliError(4, "stress_stop_budget_invalid", "保護性停損距離不足一點")

    stress_market_session = (
        "after_market"
        if run.get("engine_id") == "tx-day-price-shock-night-reversal"
        else "position"
    )
    rows_by_contract_date: dict[tuple[str, str], dict[str, Any]] = {}
    minute_rows_by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    market_evidence: list[dict[str, Any]] = []
    for item in run.get("evidence", []):
        if not isinstance(item, dict):
            continue
        expected = str(item.get("sha256", "")).lower()
        source = item.get("data_path") or item.get("path")
        if not isinstance(source, str) or len(expected) != 64:
            continue
        path = Path(source).resolve()
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise CliError(4, "stress_evidence_integrity_failed", "Backtest Evidence SHA-256 無法驗證")
        if item.get("type") == "market_manifest":
            market_evidence.append(
                {"type": "market_data", "path": str(path), "sha256": expected}
            )
            for line in path.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                if row.get("trading_session") != stress_market_session:
                    continue
                contract = str(row.get("contract_date", ""))
                trading_day = str(row.get("date", ""))
                if not contract or not trading_day:
                    continue
                rows_by_contract_date[(contract, trading_day)] = row
        elif item.get("type") == "shioaji_futures_kbars_1m_manifest":
            market_evidence.append(
                {
                    "type": "minute_market_data",
                    "path": str(path),
                    "sha256": expected,
                }
            )
            for line in path.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                if (
                    row.get("source") != "shioaji"
                    or row.get("dataset") != "FuturesKbars1m"
                    or str(row.get("product", "")).upper() != "TMF"
                    or row.get("session") != "day"
                    or row.get("research_role") != "signal_source"
                    or row.get("signal_eligible") is not True
                    or row.get("contract") != "TMFR1"
                ):
                    continue
                trading_day = str(row.get("trading_date", ""))
                if trading_day:
                    minute_rows_by_date[trading_day].append(row)

    daily_pnl: dict[str, float] = defaultdict(float)
    trade_results: list[dict[str, Any]] = []
    stop_count = 0
    gap_overrun_count = 0
    for trade in run["result"]["round_trip_log"]:
        contract = str(
            trade.get("near_contract")
            or trade.get("held_contract")
            or trade.get("contract")
            or ""
        )
        if run.get("engine_id") == "tx-foreign-positioning-global-intraday":
            entry_date = str(trade.get("signal_date", ""))
            exit_date = entry_date
        else:
            entry_date = str(trade.get("entry_date", ""))
            exit_date = str(trade.get("exit_date", ""))
        entry_price = float(trade.get("entry_price"))
        original_exit = float(trade.get("exit_price"))
        direction = 1 if trade.get("direction") == "long" else -1
        stop_price = entry_price - stop_distance_points if direction == 1 else entry_price + stop_distance_points
        daily_pnl[entry_date] -= fee_per_side
        previous_settlement = entry_price
        stopped = False
        exit_price = original_exit
        effective_exit_date = exit_date
        same_day_intraday = (
            entry_date == exit_date
            and run.get("result", {})
            .get("metrics", {})
            .get("overnight_exposure_observations")
            == 0
        )
        if same_day_intraday:
            if run.get("engine_id") == "tx-foreign-positioning-global-intraday":
                bars = sorted(
                    minute_rows_by_date.get(entry_date, []),
                    key=lambda item: str(item.get("timestamp", "")),
                )
                try:
                    trading_day = date.fromisoformat(entry_date)
                except ValueError as exc:
                    raise CliError(
                        4,
                        "stress_minute_market_invalid",
                        "外資定位壓力測試交易日無效",
                    ) from exc
                expected_start = datetime.combine(
                    trading_day,
                    datetime.min.time(),
                    tzinfo=TAIPEI,
                ).replace(hour=8, minute=46)
                if (
                    len(bars) != 300
                    or trade.get("entry_market_contract") != "TMFR1"
                    or str(trade.get("entry_market_delivery_month")) != contract
                    or trade.get("entry_observation_at")
                    != expected_start.isoformat()
                    or trade.get("entry_price_source")
                    != "completed_08_46_close"
                ):
                    raise CliError(
                        4,
                        "stress_minute_market_invalid",
                        "外資定位壓力測試缺少完整08:46至13:45執行證據",
                    )
                for index, bar in enumerate(bars):
                    expected_timestamp = (
                        expected_start + timedelta(minutes=index)
                    ).isoformat()
                    values = [
                        bar.get(field) for field in ("open", "high", "low", "close")
                    ]
                    if (
                        bar.get("timestamp") != expected_timestamp
                        or not all(
                            isinstance(value, (int, float))
                            and not isinstance(value, bool)
                            for value in values
                        )
                        or float(values[1]) < max(float(values[0]), float(values[3]))
                        or float(values[2]) > min(float(values[0]), float(values[3]))
                        or float(values[1]) < float(values[2])
                    ):
                        raise CliError(
                            4,
                            "stress_minute_market_invalid",
                            "外資定位壓力測試分鐘行情不完整或價格無效",
                        )
                if float(bars[0]["close"]) != entry_price:
                    raise CliError(
                        4,
                        "stress_intraday_price_mismatch",
                        "外資定位Run進場價與08:46證據不一致",
                    )
                historical_exit_reason = trade.get("exit_reason")
                if historical_exit_reason == "day_close":
                    historical_exit_matches = (
                        float(bars[-1]["close"]) == original_exit
                    )
                elif historical_exit_reason == "volatility_stop":
                    historical_stop_distance = trade.get("stop_distance_points")
                    historical_exit_matches = (
                        isinstance(historical_stop_distance, (int, float))
                        and not isinstance(historical_stop_distance, bool)
                        and float(historical_stop_distance) > 0
                    )
                    if historical_exit_matches:
                        historical_stop_price = (
                            entry_price - float(historical_stop_distance)
                            if direction == 1
                            else entry_price + float(historical_stop_distance)
                        )
                        historical_exit_matches = False
                        for bar in bars[1:]:
                            historical_stop_touched = (
                                float(bar["low"]) <= historical_stop_price
                                if direction == 1
                                else float(bar["high"]) >= historical_stop_price
                            )
                            if not historical_stop_touched:
                                continue
                            historical_expected_exit = (
                                min(historical_stop_price, float(bar["open"]))
                                if direction == 1
                                else max(historical_stop_price, float(bar["open"]))
                            )
                            historical_exit_matches = (
                                historical_expected_exit == original_exit
                            )
                            break
                else:
                    historical_exit_matches = False
                if not historical_exit_matches:
                    raise CliError(
                        4,
                        "stress_intraday_price_mismatch",
                        "外資定位Run出場價與盤中停損／13:45證據不一致",
                    )
                for bar in bars[1:]:
                    touched = (
                        float(bar["low"]) <= stop_price
                        if direction == 1
                        else float(bar["high"]) >= stop_price
                    )
                    if not touched:
                        continue
                    exit_price = (
                        min(stop_price, float(bar["open"]))
                        if direction == 1
                        else max(stop_price, float(bar["open"]))
                    )
                    stopped = True
                    stop_count += 1
                    break
                daily_pnl[exit_date] += (
                    (exit_price - entry_price) * direction * point_value
                    - fee_per_side
                )
                row = None
            else:
                row = rows_by_contract_date.get((contract, entry_date))
            if (
                run.get("engine_id") != "tx-foreign-positioning-global-intraday"
                and not isinstance(row, dict)
            ):
                raise CliError(4, "stress_market_ohlc_missing", "日內停損壓力測試缺少執行日明確契約行情")
            if isinstance(row, dict):
                open_price = row.get("open")
                high_price = row.get("max", row.get("high"))
                low_price = row.get("min", row.get("low"))
                close_price = row.get("close")
                if not all(
                    isinstance(value, (int, float)) and not isinstance(value, bool)
                    for value in (open_price, high_price, low_price, close_price)
                ):
                    raise CliError(4, "stress_market_ohlc_missing", "日內停損壓力測試缺少明確契約OHLC")
                if float(open_price) != entry_price or float(close_price) != original_exit:
                    raise CliError(4, "stress_intraday_price_mismatch", "日內Run進出價與Market Evidence不一致")
                touched = (
                    float(low_price) <= stop_price
                    if direction == 1
                    else float(high_price) >= stop_price
                )
                if touched:
                    exit_price = (
                        min(stop_price, float(open_price))
                        if direction == 1
                        else max(stop_price, float(open_price))
                    )
                    stopped = True
                    stop_count += 1
                daily_pnl[exit_date] += (
                    (exit_price - entry_price) * direction * point_value
                    - fee_per_side
                )
        for (row_contract, trading_day), row in sorted(rows_by_contract_date.items(), key=lambda item: item[0][1]):
            if same_day_intraday:
                break
            if row_contract != contract or not entry_date < trading_day <= exit_date:
                continue
            open_price = row.get("open")
            high_price = row.get("max", row.get("high"))
            low_price = row.get("min", row.get("low"))
            settlement = row.get("settlement_price")
            if not all(
                isinstance(value, (int, float)) and not isinstance(value, bool)
                for value in (open_price, high_price, low_price, settlement)
            ):
                raise CliError(4, "stress_market_ohlc_missing", "停損壓力測試缺少明確契約 OHLC 或結算價")
            touched = (
                float(low_price) <= stop_price
                if direction == 1
                else float(high_price) >= stop_price
            )
            if touched:
                exit_price = (
                    min(stop_price, float(open_price))
                    if direction == 1
                    else max(stop_price, float(open_price))
                )
                effective_exit_date = trading_day
                daily_pnl[trading_day] += (
                    (exit_price - previous_settlement) * direction * point_value
                    - fee_per_side
                )
                stopped = True
                stop_count += 1
                break
            daily_pnl[trading_day] += (
                (float(settlement) - previous_settlement) * direction * point_value
            )
            previous_settlement = float(settlement)
        if not stopped and not same_day_intraday:
            daily_pnl[exit_date] -= fee_per_side
        pnl_twd = (
            (exit_price - entry_price) * direction * point_value
            - 2 * fee_per_side
        )
        planned_loss_overrun = max(0.0, -pnl_twd - max_planned_loss)
        if planned_loss_overrun > 0:
            gap_overrun_count += 1
        trade_results.append(
            {
                "direction": trade.get("direction"),
                "contract": contract,
                "entry_date": entry_date,
                "original_exit_date": exit_date,
                "effective_exit_date": effective_exit_date,
                "entry_price": entry_price,
                "stop_price": stop_price,
                "exit_price": exit_price,
                "protective_stop_triggered": stopped,
                "pnl_twd": pnl_twd,
                "planned_loss_overrun_twd": planned_loss_overrun,
            }
        )

    equity = initial_equity
    high_water = initial_equity
    maximum_drawdown_twd = 0.0
    worst_daily_pnl = 0.0
    equity_log: list[dict[str, Any]] = []
    for trading_day, pnl in sorted(daily_pnl.items()):
        equity += pnl
        high_water = max(high_water, equity)
        drawdown_twd = high_water - equity
        maximum_drawdown_twd = max(maximum_drawdown_twd, drawdown_twd)
        worst_daily_pnl = min(worst_daily_pnl, pnl)
        equity_log.append(
            {
                "date": trading_day,
                "pnl_twd": pnl,
                "equity_twd": equity,
                "high_water_mark_twd": high_water,
                "drawdown_twd": drawdown_twd,
            }
        )
    minimum_equity = min(
        [initial_equity, *[item["equity_twd"] for item in equity_log]]
    )
    maximum_margin_utilization = estimated_margin / minimum_equity
    worst_trade_loss = min(
        [0.0, *[float(item["pnl_twd"]) for item in trade_results]]
    )
    checks = [
        {
            "rule": "maximum_peak_to_trough_drawdown",
            "actual": maximum_drawdown_twd,
            "limit": max_drawdown,
            "passed": maximum_drawdown_twd <= max_drawdown,
        },
        {
            "rule": "maximum_daily_loss",
            "actual": worst_daily_pnl,
            "limit": -max_daily_loss,
            "passed": worst_daily_pnl >= -max_daily_loss,
        },
        {
            "rule": "maximum_margin_amount",
            "actual": estimated_margin,
            "limit": max_margin,
            "passed": estimated_margin <= max_margin,
        },
        {
            "rule": "maximum_planned_loss_pre_gap",
            "actual": stop_distance_points * point_value + 2 * fee_per_side,
            "limit": max_planned_loss,
            "passed": stop_distance_points * point_value + 2 * fee_per_side
            <= max_planned_loss,
        },
    ]
    zero_overnight_strategy = (
        run.get("result", {})
        .get("metrics", {})
        .get("overnight_exposure_observations")
        == 0
    )
    buffered_worst_loss = (
        0.0
        if zero_overnight_strategy
        else abs(worst_daily_pnl) * buffer_multiplier
    )
    if layered_mandate:
        checks.extend(
            [
                {
                    "rule": "daily_new_risk_stop_observed",
                    "actual": worst_daily_pnl,
                    "limit": -daily_new_risk_stop,
                    "passed": True,
                    "advisory": abs(worst_daily_pnl) >= daily_new_risk_stop,
                },
                {
                    "rule": "daily_major_anomaly",
                    "actual": worst_daily_pnl,
                    "limit": -daily_major_anomaly,
                    "passed": worst_daily_pnl >= -daily_major_anomaly,
                },
                {
                    "rule": "maximum_drawdown_before_de_risk",
                    "actual": maximum_drawdown_twd,
                    "limit": drawdown_de_risk,
                    "passed": maximum_drawdown_twd <= drawdown_de_risk,
                },
                {
                    "rule": "buffered_overnight_worst_loss",
                    "actual": buffered_worst_loss,
                    "limit": max_daily_loss,
                    "passed": buffered_worst_loss <= max_daily_loss,
                    "not_applicable_zero_overnight": zero_overnight_strategy,
                },
            ]
        )
    passed = all(item["passed"] for item in checks)
    artifact = {
        "schema_version": "1",
        "stress_id": "stress-"
        + hashlib.sha256(
            "|".join([run_hash, profile_hash, mandate_hash]).encode("utf-8")
        ).hexdigest()[:20],
        "created_at": now_iso(),
        "source_tool": "risk",
        "decision": "account_limits_passed" if passed else "account_limits_failed",
        "strategy_id": run.get("strategy_id"),
        "strategy_version": run.get("strategy_version"),
        "signal_product": run.get("data_product"),
        "execution_product": profile.get("execution_product"),
        "account_model": {
            "initial_equity_twd": initial_equity,
            "ending_equity_twd": equity,
            "total_return": equity / initial_equity - 1,
            "minimum_equity_twd": minimum_equity,
            "maximum_drawdown_twd": maximum_drawdown_twd,
            "maximum_drawdown_ratio": maximum_drawdown_twd / high_water,
            "worst_daily_pnl_twd": worst_daily_pnl,
            "worst_trade_pnl_twd": worst_trade_loss,
            "estimated_margin_twd": estimated_margin,
            "maximum_margin_utilization": maximum_margin_utilization,
            "point_value_twd": point_value,
            "fee_twd_per_side": fee_per_side,
        },
        "protective_stop_model": {
            "maximum_planned_loss_twd": max_planned_loss,
            "stop_distance_points": stop_distance_points,
            "stop_triggered_trades": stop_count,
            "gap_overrun_trades": gap_overrun_count,
            "conservative_gap_fill": True,
            "cooldown_until_original_strategy_exit": True,
            "market_session": (
                "night" if stress_market_session == "after_market" else "day"
            ),
        },
        "stress_qualification": {
            "policy_version": mandate.get("version"),
            "historical_worst_loss_buffer_multiplier": buffer_multiplier,
            "buffered_worst_daily_loss_twd": buffered_worst_loss,
            "daily_new_risk_stop_twd": (
                daily_new_risk_stop if layered_mandate else None
            ),
            "daily_forced_pause_twd": max_daily_loss,
            "daily_major_anomaly_twd": (
                daily_major_anomaly if layered_mandate else None
            ),
            "drawdown_de_risk_twd": (
                drawdown_de_risk if layered_mandate else None
            ),
        },
        "activity": {
            "round_trips": len(trade_results),
            "source_sample_start": run.get("result", {}).get("sample", {}).get("start"),
            "source_sample_end": run.get("result", {}).get("sample", {}).get("end"),
        },
        "checks": checks,
        "trade_results": trade_results,
        "equity_log": equity_log,
        "lifecycle_effect": "none",
        "paper_approved": False,
        "live_approved": False,
        "evidence": [
            {"type": "backtest_run", "path": str(run_path), "sha256": run_hash},
            {"type": "execution_profile", "path": str(profile_path), "sha256": profile_hash},
            {"type": "investment_mandate", "path": str(mandate_path), "sha256": mandate_hash},
            *market_evidence,
        ],
    }
    output_path = restricted_json_output(
        args.output,
        STRESS_ROOT,
        "Risk Stress",
    )
    artifact_hash = None if args.dry_run else write_immutable_json(output_path, artifact)
    return (
        envelope(
            "stress-backtest",
            status="ok" if passed else "rejected",
            data={
                "stress_id": artifact["stress_id"],
                "decision": artifact["decision"],
                "checks": checks,
                "account_summary": artifact["account_model"],
                "protective_stop_summary": artifact["protective_stop_model"],
                "dry_run": args.dry_run,
                "artifact": None if args.dry_run else str(output_path),
                "sha256": artifact_hash,
                "lifecycle_effect": "none",
                "paper_approved": False,
                "live_approved": False,
            },
            evidence=artifact["evidence"],
            warnings=[
                "此壓力測試假設停損後持有現金至原策略退出日；不構成 TMF 真實成交品質或 Paper 批准",
                "跳空可能使實際損失超過事前預定損失，結果另列 gap_overrun_trades",
            ],
        ),
        0 if passed else 5,
    )


def command_authorize_execution(
    args: argparse.Namespace,
) -> tuple[dict[str, Any], int]:
    proposal, proposal_path, proposal_hash = load_yaml(args.proposal, "Proposal")
    context, context_path, context_hash = load_yaml(args.context, "Context")
    decision_path = resolve_decision_path(args.decision)
    decision, decision_path, decision_hash = load_json(decision_path, "Risk Decision")
    policy, policy_path, policy_hash = load_policy(context)
    output_path = authorization_output_path(args.output)
    gate_valid, gate_actual, gate_path, gate_hash = automation_gate_requirement(
        context,
        proposal,
        getattr(args, "automation_gate", None),
    )

    snapshot_path = resolve_snapshot(proposal_path, proposal.get("account_snapshot"))
    snapshot = None
    snapshot_hash = None
    if snapshot_path and snapshot_path.is_file():
        snapshot, snapshot_path, snapshot_hash = load_yaml(
            snapshot_path,
            "Broker Snapshot",
        )
    capital_path = resolve_snapshot(
        proposal_path,
        proposal.get("simulation_capital_ledger"),
    )
    simulation_capital_hash = None
    if capital_path and capital_path.is_file():
        _, capital_path, simulation_capital_hash = load_json(
            capital_path,
            "Simulation Capital Ledger",
        )

    checks: list[dict[str, Any]] = []
    check(
        checks,
        "risk_decision_approved",
        decision.get("decision") == "approved"
        and decision.get("overridable") is False,
        actual={
            "decision": decision.get("decision"),
            "overridable": decision.get("overridable"),
        },
        limit={"decision": "approved", "overridable": False},
        message="只有不可覆寫的核准 Risk Decision 可以發行 Execution Authorization",
    )
    decision_checks = decision.get("checks")
    check(
        checks,
        "risk_checks_all_passed",
        isinstance(decision_checks, list)
        and bool(decision_checks)
        and all(
            isinstance(item, dict) and item.get("status") == "passed"
            for item in decision_checks
        ),
        actual="all_passed"
        if isinstance(decision_checks, list)
        and bool(decision_checks)
        and all(
            isinstance(item, dict) and item.get("status") == "passed"
            for item in decision_checks
        )
        else "failed_or_missing",
        limit="all_passed",
        message="Risk Decision 的每一項檢查都必須通過",
    )
    check(
        checks,
        "task_and_proposal_match",
        decision.get("task_id") == context.get("task_id") == proposal.get("task_id")
        and decision.get("proposal_id") == proposal.get("proposal_id"),
        actual={
            "decision_task": decision.get("task_id"),
            "context_task": context.get("task_id"),
            "proposal_task": proposal.get("task_id"),
            "decision_proposal": decision.get("proposal_id"),
            "proposal": proposal.get("proposal_id"),
        },
        limit="完全一致",
        message="Risk Decision、Context 與 Proposal 必須屬於同一任務",
    )
    mode = context.get("mode")
    check(
        checks,
        "execution_mode_supported",
        mode in {"paper", "simulation"} and proposal.get("mode") == mode,
        actual={"context": mode, "proposal": proposal.get("mode")},
        limit=["paper", "simulation"],
        message="目前只發行 Paper 或 Simulation Execution Authorization",
    )
    check(
        checks,
        "context_active",
        context.get("status", "active") == "active",
        actual=context.get("status", "active"),
        limit="active",
        message="只有進行中的任務可以發行 Execution Authorization",
    )
    check(
        checks,
        "execution_not_forbidden",
        proposal.get("execution_forbidden") is not True,
        actual=proposal.get("execution_forbidden"),
        limit=False,
        message="Proposal 明確禁止 Execution 時不得發行授權",
    )
    check(
        checks,
        "test_scope_match",
        proposal.get("test_only") is not True or context.get("test_only") is True,
        actual={
            "proposal_test_only": proposal.get("test_only"),
            "context_test_only": context.get("test_only"),
        },
        limit="test_only Proposal 只能用於 test_only Context",
        message="測試 Proposal 與任務範圍必須一致",
    )
    check(
        checks,
        "proposal_evidence_hash",
        evidence_hash(decision, "proposal") == proposal_hash,
        actual=evidence_hash(decision, "proposal"),
        limit=proposal_hash,
        message="Proposal 必須與 Risk Decision 綁定的雜湊一致",
    )
    check(
        checks,
        "context_evidence_hash",
        evidence_hash(decision, "task_context") == context_hash,
        actual=evidence_hash(decision, "task_context"),
        limit=context_hash,
        message="Context 必須與 Risk Decision 綁定的雜湊一致",
    )
    check(
        checks,
        "policy_evidence_hash",
        evidence_hash(decision, "risk_policy") == policy_hash,
        actual=evidence_hash(decision, "risk_policy"),
        limit=policy_hash,
        message="Risk Policy 必須與 Risk Decision 綁定的雜湊一致",
    )
    check(
        checks,
        "automation_gate_still_valid_and_bound",
        gate_valid
        and (
            gate_hash is None
            or evidence_hash(decision, "automation_gate") == gate_hash
        ),
        actual={
            **gate_actual,
            "decision_sha256": evidence_hash(decision, "automation_gate"),
        },
        limit="同一有效Automation Gate必須由Risk Decision綁定",
        message="Execution Authorization不得脫離Risk核准時的Automation Gate",
    )
    check(
        checks,
        "snapshot_evidence_hash",
        snapshot_hash is not None
        and evidence_hash(decision, "broker_snapshot") == snapshot_hash,
        actual=evidence_hash(decision, "broker_snapshot"),
        limit=snapshot_hash,
        message="Broker Snapshot 必須與 Risk Decision 綁定的雜湊一致",
    )
    if proposal.get("simulation_capital_ledger") is not None:
        check(
            checks,
            "simulation_capital_evidence_hash",
            simulation_capital_hash is not None
            and evidence_hash(decision, "simulation_capital_ledger")
            == simulation_capital_hash,
            actual=evidence_hash(decision, "simulation_capital_ledger"),
            limit=simulation_capital_hash,
            message="Simulation Capital Ledger 必須與 Risk Decision 綁定",
        )

    ttl = context.get("execution_authorization_ttl_minutes")
    check(
        checks,
        "authorization_ttl_valid",
        isinstance(ttl, int) and not isinstance(ttl, bool) and 1 <= ttl <= 15,
        actual=ttl,
        limit="1 至 15 分鐘",
        message="Context 必須設定短效 Execution Authorization TTL",
    )
    snapshot_as_of = parse_timestamp(snapshot.get("as_of")) if snapshot else None
    max_age = (
        context.get("risk", {}).get("max_snapshot_age_minutes")
        if isinstance(context.get("risk"), dict)
        else None
    )
    current = datetime.now(TAIPEI)
    snapshot_age = (
        (current - snapshot_as_of.astimezone(TAIPEI)).total_seconds() / 60
        if snapshot_as_of
        else None
    )
    check(
        checks,
        "snapshot_still_current",
        finite_number(snapshot_age)
        and finite_number(max_age)
        and 0 <= snapshot_age <= max_age,
        actual=snapshot_age,
        limit=max_age,
        message="發行授權時 Broker Snapshot 仍必須有效",
    )

    authorized = all(item["status"] == "passed" for item in checks)
    if not authorized:
        return (
            envelope(
                "authorize-execution",
                status="rejected",
                data={
                    "authorized": False,
                    "overridable": False,
                    "dry_run": args.dry_run,
                    "checks": checks,
                },
                evidence=[
                    {
                        "type": "proposal",
                        "path": str(proposal_path),
                        "sha256": proposal_hash,
                    },
                    {
                        "type": "risk_decision",
                        "path": str(decision_path),
                        "sha256": decision_hash,
                    },
                    {
                        "type": "task_context",
                        "path": str(context_path),
                        "sha256": context_hash,
                    },
                ],
            ),
            5,
        )

    authorization_id = (
        "exec-auth-"
        + hashlib.sha256(
            "|".join(
                [
                    proposal_hash,
                    decision_hash,
                    context_hash,
                    policy_hash,
                    snapshot_hash or "",
                    simulation_capital_hash or "",
                    gate_hash or "not_required",
                ]
            ).encode("utf-8")
        ).hexdigest()[:20]
    )
    expires_at = current + timedelta(minutes=ttl)
    authorization = {
        "schema_version": 1,
        "authorization_id": authorization_id,
        "source_tool": "risk",
        "authorized": True,
        "overridable": False,
        "issued_at": current.isoformat(),
        "expires_at": expires_at.isoformat(),
        "task_id": context.get("task_id"),
        "mode": mode,
        "proposal_id": proposal.get("proposal_id"),
        "risk_decision_id": decision.get("decision_id"),
        "strategy": proposal.get("strategy"),
        "order": proposal.get("order"),
        "bindings": {
            "proposal": {"path": str(proposal_path), "sha256": proposal_hash},
            "risk_decision": {
                "path": str(decision_path),
                "sha256": decision_hash,
            },
            "task_context": {"path": str(context_path), "sha256": context_hash},
            "risk_policy": {"path": str(policy_path), "sha256": policy_hash},
            "broker_snapshot": {
                "path": str(snapshot_path),
                "sha256": snapshot_hash,
            },
            "simulation_capital_ledger": {
                "path": str(capital_path) if capital_path else None,
                "sha256": simulation_capital_hash,
            },
            "automation_gate": {
                "path": str(gate_path) if gate_path else None,
                "sha256": gate_hash,
            },
        },
    }
    if args.dry_run:
        digest = hashlib.sha256(
            json.dumps(
                authorization,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        artifact = None
    else:
        digest = write_immutable_json(output_path, authorization)
        artifact = str(output_path)
    return (
        envelope(
            "authorize-execution",
            data={
                "authorized": True,
                "overridable": False,
                "authorization_id": authorization_id,
                "mode": mode,
                "expires_at": expires_at.isoformat(),
                "dry_run": args.dry_run,
                "artifact": artifact,
                "sha256": digest,
                "order": proposal.get("order"),
                "checks": checks,
            },
            evidence=[
                {
                    "type": "proposal",
                    "path": str(proposal_path),
                    "sha256": proposal_hash,
                },
                {
                    "type": "risk_decision",
                    "path": str(decision_path),
                    "sha256": decision_hash,
                },
                {
                    "type": "task_context",
                    "path": str(context_path),
                    "sha256": context_hash,
                },
            ],
        ),
        0,
    )


def command_simulation_capital(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    context, context_path, context_hash = load_yaml(args.context, "Context")
    snapshot, snapshot_path, snapshot_hash = load_json(
        args.snapshot,
        "Simulation Broker Snapshot",
    )
    output_path = restricted_json_output(
        args.output,
        SIMULATION_CAPITAL_ROOT,
        "Simulation Capital Ledger",
    )
    config = (
        context.get("simulation_capital")
        if isinstance(context.get("simulation_capital"), dict)
        else {}
    )
    initial = config.get("initial_equity")
    valid = (
        context.get("mode") == "simulation"
        and context.get("test_only") is True
        and context.get("status") == "active"
        and snapshot.get("source_tool") == "broker"
        and snapshot.get("verified") is True
        and snapshot.get("simulation") is True
        and snapshot.get("production_accessed") is False
        and finite_number(initial)
        and 100000 <= initial <= 10000000
    )
    if not valid:
        raise CliError(
            5,
            "simulation_capital_not_authorized",
            "Simulation Capital Ledger 治理條件不成立",
        )
    ledger = {
        "schema_version": 1,
        "ledger_id": "sim-cap-"
        + hashlib.sha256(
            "|".join([context_hash, snapshot_hash, str(initial)]).encode("utf-8")
        ).hexdigest()[:20],
        "source_tool": "risk",
        "mode": "simulation",
        "test_only": True,
        "task_id": context.get("task_id"),
        "created_at": now_iso(),
        "currency": "TWD",
        "initial_equity": float(initial),
        "available_capital": float(initial),
        "current_total_contracts": 0,
        "broker_snapshot": {
            "path": str(snapshot_path),
            "sha256": snapshot_hash,
            "reported_equity": snapshot.get("equity"),
            "reported_available_margin": snapshot.get("available_margin"),
        },
        "live_usable": False,
        "paper_usable": False,
    }
    if args.dry_run:
        artifact = None
        digest = hashlib.sha256(
            json.dumps(ledger, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
    else:
        artifact = str(output_path)
        digest = write_immutable_json(output_path, ledger)
    return (
        envelope(
            "simulation-capital",
            data={
                "ledger_id": ledger["ledger_id"],
                "initial_equity": ledger["initial_equity"],
                "available_capital": ledger["available_capital"],
                "dry_run": args.dry_run,
                "artifact": artifact,
                "sha256": digest,
                "test_only": True,
                "live_usable": False,
            },
            evidence=[
                {
                    "type": "task_context",
                    "path": str(context_path),
                    "sha256": context_hash,
                },
                {
                    "type": "broker_snapshot",
                    "path": str(snapshot_path),
                    "sha256": snapshot_hash,
                },
            ],
        ),
        0,
    )


def common(parser: argparse.ArgumentParser, *, dry_run: bool = False) -> None:
    parser.add_argument("--format", choices=("json", "text"), default="json")
    if dry_run:
        parser.add_argument("--dry-run", action="store_true")


def build_parser() -> argparse.ArgumentParser:
    parser = RiskArgumentParser(
        prog="risk",
        description="Risk Tool：確定性風險關卡，預設拒絕",
    )
    commands = parser.add_subparsers(dest="command_name", required=True)
    health = commands.add_parser("health")
    common(health)
    health.set_defaults(handler=command_health, command_label="health")
    evaluate = commands.add_parser("evaluate")
    evaluate.add_argument("--proposal", required=True)
    evaluate.add_argument("--context", required=True)
    evaluate.add_argument("--automation-gate")
    common(evaluate, dry_run=True)
    evaluate.set_defaults(handler=command_evaluate, command_label="evaluate")
    monitor = commands.add_parser("monitor")
    monitor.add_argument("--positions", required=True)
    monitor.add_argument("--context", required=True)
    common(monitor, dry_run=True)
    monitor.set_defaults(handler=command_monitor, command_label="monitor")
    explain = commands.add_parser("explain")
    explain.add_argument("--decision", required=True)
    common(explain)
    explain.set_defaults(handler=command_explain, command_label="explain")
    stress = commands.add_parser("stress-backtest")
    stress.add_argument("--run", required=True)
    stress.add_argument("--execution-profile", required=True)
    stress.add_argument("--mandate", required=True)
    stress.add_argument("--output", required=True)
    common(stress, dry_run=True)
    stress.set_defaults(
        handler=command_stress_backtest,
        command_label="stress-backtest",
    )
    export_stress = commands.add_parser("export-stress")
    export_stress.add_argument("--stress", required=True)
    export_stress.add_argument("--chunk", required=True, type=int)
    common(export_stress)
    export_stress.set_defaults(
        handler=command_export_stress,
        command_label="export-stress",
    )
    authorize = commands.add_parser("authorize-execution")
    authorize.add_argument("--proposal", required=True)
    authorize.add_argument("--decision", required=True)
    authorize.add_argument("--context", required=True)
    authorize.add_argument("--output", required=True)
    authorize.add_argument("--automation-gate")
    common(authorize, dry_run=True)
    authorize.set_defaults(
        handler=command_authorize_execution,
        command_label="authorize-execution",
    )
    simulation_capital = commands.add_parser("simulation-capital")
    simulation_capital.add_argument("--context", required=True)
    simulation_capital.add_argument("--snapshot", required=True)
    simulation_capital.add_argument("--output", required=True)
    common(simulation_capital, dry_run=True)
    simulation_capital.set_defaults(
        handler=command_simulation_capital,
        command_label="simulation-capital",
    )
    return parser


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            reconfigure(encoding="utf-8")
    parser = build_parser()
    try:
        args = parser.parse_args()
    except CliError as exc:
        emit(
            envelope(
                "parse",
                status="error",
                error={"code": exc.error_code, "message": exc.message, "details": exc.details},
            ),
            "json",
        )
        return exc.exit_code
    try:
        payload, exit_code = args.handler(args)
    except CliError as exc:
        payload = envelope(
            getattr(args, "command_label", "unknown"),
            status="error",
            error={"code": exc.error_code, "message": exc.message, "details": exc.details},
        )
        exit_code = exc.exit_code
    except Exception:
        payload = envelope(
            getattr(args, "command_label", "unknown"),
            status="error",
            error={
                "code": "internal_error",
                "message": "Risk Tool 發生未預期錯誤",
                "details": {},
            },
        )
        exit_code = 6
    emit(payload, getattr(args, "format", "json"))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
