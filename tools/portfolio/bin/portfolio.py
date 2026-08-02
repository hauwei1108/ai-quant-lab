#!/usr/bin/env python3
"""Portfolio Tool CLI：驗證並封存 Portfolio Agent 決策，不做投資判斷。"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

try:
    import yaml
except ImportError:
    yaml = None


TOOL_NAME = "portfolio"
TAIPEI = ZoneInfo("Asia/Taipei")
ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.common.cli_contract import make_envelope as common_make_envelope

DECISION_ROOT = ROOT / "workspace" / "portfolio" / "decisions"
ALIGNMENT_ROOT = ROOT / "workspace" / "portfolio" / "alignments"
RISK_PROPOSAL_ROOT = ROOT / "workspace" / "risk" / "proposals"
IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,95}$")
ALLOWED_MODES = {"paper", "simulation", "live"}
ALLOWED_DIRECTIONS = {"Bull", "Bear", "Sideway", "uncertain"}
ALLOWED_VOLATILITIES = {"Low", "Normal", "High", "uncertain"}


class CliError(Exception):
    def __init__(self, exit_code: int, error_code: str, message: str) -> None:
        super().__init__(message)
        self.exit_code = exit_code
        self.error_code = error_code
        self.message = message


class Parser(argparse.ArgumentParser):
    def error(self, _: str) -> None:
        raise CliError(2, "invalid_input", "命令參數無效")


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


def load_object(path_value: str | Path, label: str) -> tuple[dict[str, Any], Path, str]:
    path = Path(path_value).resolve()
    if not path.is_file():
        raise CliError(2, "artifact_not_found", f"{label}不存在")
    raw = path.read_bytes()
    try:
        if path.suffix.lower() == ".json":
            value = json.loads(raw.decode("utf-8"))
        else:
            if yaml is None:
                raise CliError(3, "yaml_unavailable", "YAML 解析能力不可用")
            value = yaml.safe_load(raw.decode("utf-8"))
    except CliError:
        raise
    except Exception as exc:
        raise CliError(2, "artifact_invalid", f"{label}格式無效") from exc
    if not isinstance(value, dict):
        raise CliError(2, "artifact_invalid", f"{label}必須是物件")
    return value, path, hashlib.sha256(raw).hexdigest()


def require_hash(reference: dict[str, Any], label: str) -> tuple[dict[str, Any], Path, str]:
    path_value = reference.get("artifact")
    expected_hash = str(reference.get("sha256", "")).lower()
    if not isinstance(path_value, str) or len(expected_hash) != 64:
        raise CliError(4, "evidence_reference_invalid", f"{label}缺少 artifact 或 SHA-256")
    value, path, actual_hash = load_object(path_value, label)
    if actual_hash.lower() != expected_hash:
        raise CliError(4, "evidence_hash_mismatch", f"{label} SHA-256 不符")
    return value, path, actual_hash


def validate_execution_profile(
    reference: dict[str, Any],
    *,
    strategy_id: str,
    strategy_version: str,
    signal_product: str,
    execution_product: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    profile, path, digest = require_hash(reference, "Execution Profile")
    eligible = profile.get("eligible_strategies")
    if (
        profile.get("execution_profile_id") != reference.get("id")
        or str(profile.get("version")) != str(reference.get("version"))
        or profile.get("status") != "validated_for_paper_planning"
        or str(profile.get("signal_product", "")).upper() != signal_product
        or str(profile.get("execution_product", "")).upper() != execution_product
        or not isinstance(eligible, list)
        or not any(
            isinstance(item, dict)
            and item.get("strategy_id") == strategy_id
            and str(item.get("version")) == strategy_version
            for item in eligible
        )
    ):
        raise CliError(4, "execution_profile_mismatch", "Execution Profile 與商品或策略版本不一致")
    governance = profile.get("governance")
    if (
        not isinstance(governance, dict)
        or governance.get("execution_validation_required") is not True
        or governance.get("paper_use_requires_human_approval") is not True
    ):
        raise CliError(4, "execution_profile_governance_invalid", "Execution Profile 缺少 Paper 治理邊界")
    return profile, {"type": "execution_profile", "path": str(path), "sha256": digest}


def context_prohibits_orders(context: dict[str, Any]) -> bool:
    permissions = context.get("permissions", {})
    prohibited = permissions.get("prohibited_actions", []) if isinstance(permissions, dict) else []
    phrases = ("建立投資提案", "任何委託", "不得交易", "禁止交易")
    return any(
        isinstance(item, str) and any(phrase in item for phrase in phrases)
        for item in prohibited
    )


def intraday_holding_period_qualification(
    context: dict[str, Any],
    signal: dict[str, Any],
    order: dict[str, Any],
) -> dict[str, Any] | None:
    """Only declare no cross-session/weekend exposure when Context proves it.

    Portfolio does not decide whether a strategy may carry risk across a
    session.  It may only pass a deterministic day-flat or night-session-flat
    qualification to Risk when both the active Context and the exact selected
    strategy say so.
    All other cases deliberately omit the qualification so that Risk remains
    fail-closed.
    """
    if order.get("position_effect") != "Open":
        return None
    execution = context.get("execution")
    if not isinstance(execution, dict):
        return None
    if execution.get("same_day_close_required") is True:
        strategies = context.get("strategies")
        if not isinstance(strategies, list):
            return None
        matched = [
            item
            for item in strategies
            if isinstance(item, dict)
            and item.get("id") == signal.get("strategy_id")
            and str(item.get("version")) == str(signal.get("strategy_version"))
        ]
        if len(matched) != 1 or matched[0].get("end_of_day_flat_required") is not True:
            return None
        return {
            "overnight_position": False,
            "weekend_position": False,
            "basis": {
                "context_same_day_close_required": True,
                "strategy_end_of_day_flat_required": True,
            },
        }
    if execution.get("same_session_close_required") is not True:
        return None
    sessions = context.get("sessions")
    session_definition = context.get("session_definition")
    strategy = context.get("strategy")
    if (
        sessions != ["night"]
        or not isinstance(session_definition, dict)
        or session_definition.get("mandatory_flat_start") != "04:55"
        or session_definition.get("session_close") != "05:00"
        or session_definition.get("post_session_position_allowed") is not False
        or session_definition.get("weekend_position_allowed") is not False
        or not isinstance(strategy, dict)
        or strategy.get("id") != signal.get("strategy_id")
        or str(strategy.get("version")) != str(signal.get("strategy_version"))
        or strategy.get("end_of_session_flat_required") is not True
        or strategy.get("mandatory_flat_time") != "05:00"
        or strategy.get("post_session_position_allowed") is not False
        or strategy.get("weekend_position_allowed") is not False
    ):
        return None
    return {
        "overnight_position": False,
        "weekend_position": False,
        "basis": {
            "context_same_session_close_required": True,
            "context_mandatory_flat_time": "05:00",
            "strategy_end_of_session_flat_required": True,
            "strategy_mandatory_flat_time": "05:00",
        },
    }


def validate_regime(
    reference: dict[str, Any],
    *,
    as_of: str,
    product: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    regime, path, digest = require_hash(reference, "Market Agent Regime Artifact")
    if (
        str(regime.get("as_of")) != as_of
        or str(regime.get("product", "")).upper() != product
        or regime.get("direction") not in ALLOWED_DIRECTIONS
        or regime.get("volatility") not in ALLOWED_VOLATILITIES
        or not isinstance(regime.get("confidence"), (int, float))
        or not 0 <= float(regime["confidence"]) <= 1
        or regime.get("final_decider") != "Market Agent"
    ):
        raise CliError(4, "market_regime_invalid", "Market Agent Regime Artifact 內容無效")
    return regime, {
        "type": "market_agent_regime",
        "path": str(path),
        "sha256": digest,
    }


def validate_signal(
    reference: dict[str, Any],
    *,
    as_of: str,
    product: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    signal, path, digest = require_hash(reference, "Signal Artifact")
    if (
        str(signal.get("as_of")) != as_of
        or str(signal.get("data_product", "")).upper() != product
        or not isinstance(signal.get("signal_id"), str)
        or signal.get("effective_signal") not in ("long", "short", "flat")
        or signal.get("portfolio_decision") is not False
        or signal.get("risk_approved") is not False
        or signal.get("execution_authorized") is not False
    ):
        raise CliError(4, "signal_invalid", "Signal Artifact 內容或權限標記無效")
    return signal, {"type": "signal", "path": str(path), "sha256": digest}


def validate_order(
    order: dict[str, Any],
    signal: dict[str, Any],
    product: str,
    *,
    require_loss_bound: bool = False,
    account_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    required = (
        "signal_id",
        "contract",
        "action",
        "position_effect",
        "quantity",
        "price_type",
        "time_in_force",
        "estimated_margin",
        "invalidation_conditions",
    )
    if any(key not in order for key in required):
        raise CliError(2, "order_incomplete", "委託提案缺少必要欄位")
    if require_loss_bound and order.get("position_effect") == "Open" and any(
        key not in order for key in ("planned_loss_twd", "protective_stop_price")
    ):
        raise CliError(2, "order_loss_bound_incomplete", "映射委託必須聲明預定損失與保護性停損價")
    if order["signal_id"] != signal["signal_id"]:
        raise CliError(4, "order_signal_mismatch", "委託引用的 Signal ID 不符")
    position_effect = order.get("position_effect")
    expected_action = "Buy" if signal["effective_signal"] == "long" else "Sell"
    if (
        position_effect not in ("Open", "Close")
        or not isinstance(order.get("quantity"), int)
        or isinstance(order.get("quantity"), bool)
        or order["quantity"] <= 0
        or order.get("price_type") not in ("LMT", "MKT")
        or order.get("time_in_force") not in ("ROD", "IOC", "FOK")
        or not isinstance(order.get("estimated_margin"), (int, float))
        or order["estimated_margin"] < 0
        or not isinstance(order.get("invalidation_conditions"), list)
        or not order["invalidation_conditions"]
    ):
        raise CliError(4, "order_invalid", "委託方向、口數、類型或失效條件無效")
    if position_effect == "Open" and order.get("action") != expected_action:
        raise CliError(4, "order_signal_direction_invalid", "開倉方向與 Signal 不一致")
    if order["price_type"] == "LMT" and (
        not isinstance(order.get("price"), (int, float)) or order["price"] <= 0
    ):
        raise CliError(4, "order_price_invalid", "限價委託必須提供正數價格")
    if require_loss_bound and position_effect == "Open":
        planned_loss = order.get("planned_loss_twd")
        stop_price = order.get("protective_stop_price")
        reference_price = order.get("price")
        if (
            not isinstance(planned_loss, (int, float))
            or isinstance(planned_loss, bool)
            or planned_loss <= 0
            or not isinstance(stop_price, (int, float))
            or isinstance(stop_price, bool)
            or stop_price <= 0
            or not isinstance(reference_price, (int, float))
            or (order["action"] == "Buy" and stop_price >= reference_price)
            or (order["action"] == "Sell" and stop_price <= reference_price)
        ):
            raise CliError(4, "order_loss_bound_invalid", "預定損失或保護性停損價無效")
    contract = str(order.get("contract", ""))
    if not contract or not contract.upper().startswith(product):
        raise CliError(4, "order_contract_invalid", "委託契約與商品不符")
    if position_effect == "Close":
        positions = (
            account_snapshot.get("positions")
            if isinstance(account_snapshot, dict)
            else None
        )
        position = next(
            (
                item
                for item in positions or []
                if isinstance(item, dict)
                and str(item.get("contract", "")).upper() == contract.upper()
            ),
            None,
        )
        expected_close_action = (
            "Sell"
            if isinstance(position, dict) and position.get("direction") == "Buy"
            else "Buy"
            if isinstance(position, dict) and position.get("direction") == "Sell"
            else None
        )
        if (
            expected_close_action is None
            or order.get("action") != expected_close_action
            or not isinstance(position.get("quantity"), int)
            or order["quantity"] > position["quantity"]
            or (
                signal.get("effective_signal") != "flat"
                and order.get("action") != expected_action
            )
        ):
            raise CliError(4, "close_order_position_mismatch", "平倉方向、口數、持倉或 Signal 不一致")
    return {
        "product": product,
        "contract": contract,
        "action": order["action"],
        "position_effect": order["position_effect"],
        "quantity": order["quantity"],
        "price_type": order["price_type"],
        "price": order.get("price"),
        "time_in_force": order["time_in_force"],
        "estimated_margin": order["estimated_margin"],
        **(
            {
                "planned_loss_twd": order["planned_loss_twd"],
                "protective_stop_price": order["protective_stop_price"],
            }
            if require_loss_bound and position_effect == "Open"
            else {}
        ),
    }


def immutable_write(path: Path, value: dict[str, Any], conflict_code: str) -> str:
    rendered = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8"))
        compare = dict(value)
        compare["created_at"] = existing.get("created_at")
        if existing != compare:
            raise CliError(7, conflict_code, "既有不可變 Artifact 內容衝突")
        return hashlib.sha256(path.read_bytes()).hexdigest()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(rendered, encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def command_health(_: argparse.Namespace) -> tuple[dict[str, Any], int]:
    return envelope(
        "health",
        data={
            "ready": yaml is not None,
            "agent_final_decider": "Portfolio Agent",
            "tool_selects_strategy": False,
            "tool_allocates_capital": False,
            "tool_approves_risk": False,
            "tool_executes_orders": False,
            "immutable_artifacts": True,
            "multi_strategy_alignment": True,
        },
    ), 0


def command_align(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    """驗證Portfolio Agent已完成的多策略對齊，不選策略、不產生Risk Proposal。"""
    decision, decision_path, decision_hash = load_object(
        args.decision,
        "Portfolio Alignment Decision",
    )
    context, context_path, context_hash = load_object(args.context, "任務 Context")
    if int(decision.get("alignment_schema_version", 0)) != 1:
        raise CliError(2, "alignment_schema_invalid", "alignment_schema_version 必須是1")
    task_id = str(decision.get("task_id", ""))
    mode = str(decision.get("mode", ""))
    execution_product = str(decision.get("execution_product", "")).upper()
    if (
        task_id != str(context.get("task_id", ""))
        or mode != str(context.get("mode", ""))
        or context.get("status") != "active"
        or execution_product
        not in {str(item).upper() for item in context.get("products", [])}
    ):
        raise CliError(2, "context_mismatch", "多策略對齊與有效Context不一致")
    try:
        as_of = date.fromisoformat(str(decision.get("as_of", ""))).isoformat()
    except ValueError as exc:
        raise CliError(2, "decision_date_invalid", "as_of必須是YYYY-MM-DD") from exc
    purpose = decision.get("purpose")
    if purpose not in ("research_rehearsal", "paper_planning"):
        raise CliError(2, "alignment_purpose_invalid", "對齊用途必須是research_rehearsal或paper_planning")

    evidence = [
        {
            "type": "portfolio_alignment_input",
            "path": str(decision_path),
            "sha256": decision_hash,
        },
        {"type": "task_context", "path": str(context_path), "sha256": context_hash},
    ]
    regime_by_product: dict[str, dict[str, Any]] = {}
    for reference in decision.get("market_regimes", []):
        if not isinstance(reference, dict):
            raise CliError(2, "regime_reference_invalid", "Market Regime引用必須是物件")
        product = str(reference.get("product", "")).upper()
        if not product or product in regime_by_product:
            raise CliError(2, "regime_reference_duplicate", "每個Signal商品只能有一份Regime")
        regime, regime_evidence = validate_regime(
            reference,
            as_of=as_of,
            product=product,
        )
        regime_by_product[product] = regime
        evidence.append(regime_evidence)

    signal_values: dict[str, dict[str, Any]] = {}
    signal_products: dict[str, str] = {}
    references = decision.get("signals")
    if not isinstance(references, list) or len(references) < 2:
        raise CliError(2, "multi_strategy_signals_insufficient", "多策略對齊至少需要兩個Signal")
    for reference in references:
        if not isinstance(reference, dict):
            raise CliError(2, "signal_reference_invalid", "Signal引用必須是物件")
        product = str(reference.get("signal_product", "")).upper()
        if product not in regime_by_product:
            raise CliError(4, "signal_regime_missing", "Signal缺少同商品Market Regime")
        signal, signal_evidence = validate_signal(
            reference,
            as_of=as_of,
            product=product,
        )
        signal_id = str(signal["signal_id"])
        if signal_id in signal_values:
            raise CliError(2, "signal_duplicate", "Signal不得重複引用")
        signal_values[signal_id] = signal
        signal_products[signal_id] = product
        evidence.append(signal_evidence)

    allocations = decision.get("allocations")
    if not isinstance(allocations, list) or len(allocations) != len(signal_values):
        raise CliError(2, "allocations_incomplete", "每個Signal必須有一份Agent配置判斷")
    normalized_allocations: list[dict[str, Any]] = []
    seen_allocations: set[str] = set()
    for item in allocations:
        if not isinstance(item, dict):
            raise CliError(2, "allocation_invalid", "配置判斷必須是物件")
        signal_id = str(item.get("signal_id", ""))
        signal = signal_values.get(signal_id)
        disposition = item.get("disposition")
        risk_budget = item.get("planned_risk_budget_twd")
        capital_weight = item.get("capital_weight")
        target_contracts = item.get("target_contracts")
        reason_codes = item.get("reason_codes")
        if (
            signal is None
            or signal_id in seen_allocations
            or disposition not in ("selected", "excluded", "cash")
            or not isinstance(risk_budget, (int, float))
            or isinstance(risk_budget, bool)
            or risk_budget < 0
            or not isinstance(capital_weight, (int, float))
            or isinstance(capital_weight, bool)
            or not 0 <= float(capital_weight) <= 1
            or not isinstance(target_contracts, int)
            or isinstance(target_contracts, bool)
            or target_contracts < 0
            or not isinstance(reason_codes, list)
            or not reason_codes
        ):
            raise CliError(2, "allocation_invalid", "配置的Signal、權重、風險預算、口數或理由無效")
        if disposition == "selected" and (
            signal.get("effective_signal") == "flat"
            or (
                purpose == "paper_planning"
                and signal.get("portfolio_eligible") is not True
            )
            or risk_budget <= 0
            or capital_weight <= 0
            or target_contracts <= 0
        ):
            raise CliError(5, "selected_signal_ineligible", "入選Signal不具本用途資格或配置為零")
        if disposition != "selected" and (
            risk_budget != 0 or capital_weight != 0 or target_contracts != 0
        ):
            raise CliError(2, "excluded_allocation_nonzero", "未入選Signal的配置必須為零")
        seen_allocations.add(signal_id)
        normalized_allocations.append(
            {
                "signal_id": signal_id,
                "strategy_id": signal.get("strategy_id"),
                "strategy_version": signal.get("strategy_version"),
                "signal_product": signal_products[signal_id],
                "effective_signal": signal.get("effective_signal"),
                "disposition": disposition,
                "planned_risk_budget_twd": float(risk_budget),
                "capital_weight": float(capital_weight),
                "target_contracts": target_contracts,
                "reason_codes": [str(value) for value in reason_codes],
            }
        )

    nonflat_directions = {
        signal.get("effective_signal")
        for signal in signal_values.values()
        if signal.get("effective_signal") in ("long", "short")
    }
    conflict_detected = len(nonflat_directions) > 1
    conflict = decision.get("conflict_resolution")
    if not isinstance(conflict, dict) or conflict.get("detected") is not conflict_detected:
        raise CliError(4, "signal_conflict_declaration_invalid", "Signal衝突聲明與證據不一致")
    selected = [
        item for item in normalized_allocations if item["disposition"] == "selected"
    ]
    if conflict_detected:
        result = conflict.get("result")
        if result == "cash":
            if selected or conflict.get("selected_signal_id") is not None:
                raise CliError(4, "conflict_cash_invalid", "衝突選擇cash時不得保留入選Signal")
        elif result == "selected_signal":
            selected_id = str(conflict.get("selected_signal_id", ""))
            if len(selected) != 1 or selected[0]["signal_id"] != selected_id:
                raise CliError(4, "conflict_selection_invalid", "衝突解決必須唯一對應Agent入選Signal")
        else:
            raise CliError(2, "conflict_result_invalid", "衝突結果必須是cash或selected_signal")
        if not conflict.get("rationale"):
            raise CliError(2, "conflict_rationale_missing", "Signal衝突必須有Agent理由")
    elif conflict.get("result") not in ("no_conflict", "cash"):
        raise CliError(2, "conflict_result_invalid", "無衝突時結果必須是no_conflict或cash")

    limits = context.get("portfolio_constraints")
    if not isinstance(limits, dict):
        raise CliError(2, "portfolio_constraints_missing", "Context缺少多策略配置上限")
    max_risk = limits.get("maximum_total_planned_risk_twd")
    max_contracts = limits.get("maximum_total_contracts")
    if (
        not isinstance(max_risk, (int, float))
        or max_risk <= 0
        or not isinstance(max_contracts, int)
        or isinstance(max_contracts, bool)
        or max_contracts <= 0
    ):
        raise CliError(2, "portfolio_constraints_invalid", "Context多策略上限無效")
    total_risk = sum(item["planned_risk_budget_twd"] for item in selected)
    total_weight = sum(item["capital_weight"] for item in selected)
    total_contracts = sum(item["target_contracts"] for item in selected)
    if total_risk > float(max_risk) or total_weight > 1 or total_contracts > max_contracts:
        raise CliError(5, "portfolio_allocation_limit_exceeded", "Agent配置超過Context上限")

    stable = {
        "decision_sha256": decision_hash,
        "context_sha256": context_hash,
        "signal_sha256": sorted(
            item["sha256"] for item in evidence if item["type"] == "signal"
        ),
        "regime_sha256": sorted(
            item["sha256"] for item in evidence if item["type"] == "market_agent_regime"
        ),
    }
    alignment_id = "alignment-" + hashlib.sha256(
        json.dumps(stable, sort_keys=True).encode("utf-8")
    ).hexdigest()[:20]
    target = ALIGNMENT_ROOT / as_of / f"{alignment_id}.json"
    artifact = {
        "schema_version": "1",
        "alignment_id": alignment_id,
        "created_at": now_iso(),
        "task_id": task_id,
        "as_of": as_of,
        "mode": mode,
        "purpose": purpose,
        "execution_product": execution_product,
        "allocations": normalized_allocations,
        "conflict_resolution": conflict,
        "totals": {
            "selected_strategies": len(selected),
            "planned_risk_budget_twd": total_risk,
            "capital_weight": total_weight,
            "target_contracts": total_contracts,
        },
        "portfolio_constraints": {
            "maximum_total_planned_risk_twd": max_risk,
            "maximum_total_contracts": max_contracts,
        },
        "portfolio_agent_decision": True,
        "risk_proposals_created": 0,
        "risk_approved": False,
        "execution_authorized": False,
        "evidence": evidence,
    }
    digest = None if args.dry_run else immutable_write(
        target,
        artifact,
        "portfolio_alignment_conflict",
    )
    return envelope(
        "align",
        data={
            "alignment_id": alignment_id,
            "selected_strategies": len(selected),
            "conflict_detected": conflict_detected,
            "risk_proposals_created": 0,
            "risk_approved": False,
            "execution_authorized": False,
            "dry_run": args.dry_run,
            "artifact": None if args.dry_run else str(target),
            "sha256": digest,
        },
        evidence=evidence,
        warnings=["Portfolio Alignment只驗證Agent配置，不選策略、不建立Risk Proposal或委託"],
    ), 0


def command_record(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    decision, decision_path, decision_hash = load_object(args.decision, "Portfolio Agent Decision")
    context, context_path, context_hash = load_object(args.context, "任務 Context")
    decision_schema_version = int(decision.get("decision_schema_version", 0))
    if decision_schema_version not in (1, 2):
        raise CliError(2, "decision_schema_invalid", "decision_schema_version 必須是 1 或 2")
    task_id = str(decision.get("task_id", ""))
    mode = str(decision.get("mode", ""))
    product = str(decision.get("product", "")).upper()
    signal_product = (
        str(decision.get("signal_product", "")).upper()
        if decision_schema_version == 2
        else product
    )
    if (
        task_id != str(context.get("task_id", ""))
        or mode != str(context.get("mode", ""))
        or product not in [str(item).upper() for item in context.get("products", [])]
        or context.get("status") != "active"
    ):
        raise CliError(2, "context_mismatch", "Portfolio 決策與有效 Context 不一致")
    try:
        as_of = date.fromisoformat(str(decision.get("as_of", ""))).isoformat()
    except ValueError as exc:
        raise CliError(2, "decision_date_invalid", "as_of 必須是 YYYY-MM-DD") from exc
    choice = decision.get("decision")
    if choice not in ("cash", "orders"):
        raise CliError(2, "decision_invalid", "decision 必須是 cash 或 orders")
    reasons = decision.get("reason_codes")
    reassessment = decision.get("reassessment_conditions")
    if not isinstance(reasons, list) or not reasons or not isinstance(reassessment, list) or not reassessment:
        raise CliError(2, "decision_explanation_incomplete", "決策必須包含原因與重新評估條件")

    if decision_schema_version == 2 and not signal_product:
        raise CliError(2, "signal_product_missing", "Schema v2 必須指定 signal_product")
    regime, regime_evidence = validate_regime(
        decision.get("market_regime", {}),
        as_of=as_of,
        product=signal_product,
    )
    evidence = [
        {"type": "agent_decision_input", "path": str(decision_path), "sha256": decision_hash},
        {"type": "task_context", "path": str(context_path), "sha256": context_hash},
        regime_evidence,
    ]
    signal_values: dict[str, dict[str, Any]] = {}
    for reference in decision.get("signals", []):
        if not isinstance(reference, dict):
            raise CliError(2, "signal_reference_invalid", "Signal 引用必須是物件")
        signal, signal_evidence = validate_signal(
            reference,
            as_of=as_of,
            product=signal_product,
        )
        if signal["signal_id"] in signal_values:
            raise CliError(2, "signal_duplicate", "Signal 不得重複引用")
        signal_values[signal["signal_id"]] = signal
        evidence.append(signal_evidence)

    orders = decision.get("orders", [])
    if not isinstance(orders, list):
        raise CliError(2, "orders_invalid", "orders 必須是清單")
    risk_proposals: list[dict[str, Any]] = []
    if choice == "cash":
        if orders:
            raise CliError(4, "cash_with_orders", "持有現金決策不得包含委託")
    else:
        if mode not in ALLOWED_MODES or context_prohibits_orders(context):
            raise CliError(5, "orders_forbidden_by_context", "本次 Context 不允許建立委託提案")
        if mode == "live" and context.get("live_trading_approved") is not True:
            raise CliError(5, "live_not_approved", "Live Context 尚未取得人類明確批准")
        if not orders:
            raise CliError(2, "orders_empty", "orders 決策至少需要一筆委託")
        account_snapshot_path = decision.get("account_snapshot")
        if not isinstance(account_snapshot_path, str) or not Path(account_snapshot_path).resolve().is_file():
            raise CliError(4, "account_snapshot_invalid", "委託提案缺少有效帳戶快照")
        account_snapshot, snapshot_path, snapshot_hash = load_object(
            account_snapshot_path,
            "Broker Snapshot",
        )
        evidence.append(
            {
                "type": "broker_snapshot",
                "path": str(snapshot_path),
                "sha256": snapshot_hash,
            }
        )
        for index, order in enumerate(orders, start=1):
            if not isinstance(order, dict):
                raise CliError(2, "order_invalid", "委託必須是物件")
            signal = signal_values.get(str(order.get("signal_id", "")))
            if signal is None:
                raise CliError(4, "order_signal_missing", "委託未引用有效 Signal")
            required_purpose = "live" if mode == "live" else "paper"
            if (
                signal.get("portfolio_eligible") is not True
                or signal.get("purpose") != required_purpose
                or (
                    order.get("position_effect") == "Open"
                    and signal.get("effective_signal") == "flat"
                )
            ):
                raise CliError(5, "signal_not_portfolio_eligible", "Signal 不具本模式 Portfolio 資格")
            execution_profile = None
            execution_profile_evidence = None
            if decision_schema_version == 2 and signal_product != product:
                profile_reference = decision.get("execution_profile")
                if not isinstance(profile_reference, dict):
                    raise CliError(2, "execution_profile_missing", "跨商品委託必須引用 Execution Profile")
                execution_profile, execution_profile_evidence = validate_execution_profile(
                    profile_reference,
                    strategy_id=str(signal.get("strategy_id", "")),
                    strategy_version=str(signal.get("strategy_version", "")),
                    signal_product=signal_product,
                    execution_product=product,
                )
                approved_profiles = context.get("approved_execution_profiles")
                profile_identity = (
                    f"{execution_profile.get('execution_profile_id')}:"
                    f"{execution_profile.get('version')}"
                )
                if (
                    not isinstance(approved_profiles, list)
                    or profile_identity not in approved_profiles
                ):
                    raise CliError(5, "execution_profile_not_human_approved", "本次 Context 尚未批准此 Execution Profile")
                if not any(
                    item.get("type") == "execution_profile"
                    and item.get("sha256") == execution_profile_evidence["sha256"]
                    for item in evidence
                ):
                    evidence.append(execution_profile_evidence)
            normalized_order = validate_order(
                order,
                signal,
                product,
                require_loss_bound=decision_schema_version == 2,
                account_snapshot=account_snapshot,
            )
            risk_qualification = intraday_holding_period_qualification(
                context,
                signal,
                normalized_order,
            )
            proposal_id = "proposal-" + hashlib.sha256(
                json.dumps(
                    {
                        "task_id": task_id,
                        "as_of": as_of,
                        "mode": mode,
                        "signal_id": signal["signal_id"],
                        "order": normalized_order,
                        "risk_qualification": risk_qualification,
                        "index": index,
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                ).encode("utf-8")
            ).hexdigest()[:20]
            risk_proposals.append(
                {
                    "proposal_id": proposal_id,
                    "task_id": task_id,
                    "as_of": as_of,
                    "mode": mode,
                    "test_only": context.get("test_only") is True,
                    "strategy": {
                        "strategy_id": signal["strategy_id"],
                        "version": signal["strategy_version"],
                        "lifecycle_status": signal["strategy_stage"],
                    },
                    "order": normalized_order,
                    "account_snapshot": account_snapshot_path,
                    "source_portfolio_decision": None,
                    "source_signal_id": signal["signal_id"],
                    "signal_product": signal_product,
                    "execution_profile": (
                        {
                            "id": execution_profile.get("execution_profile_id"),
                            "version": execution_profile.get("version"),
                            "sha256": execution_profile_evidence["sha256"],
                        }
                        if execution_profile is not None
                        else None
                    ),
                    **(
                        {"risk_qualification": risk_qualification}
                        if risk_qualification is not None
                        else {}
                    ),
                    "risk_approved": False,
                    "execution_authorized": False,
                }
            )

    stable = {
        "agent_decision_sha256": decision_hash,
        "context_sha256": context_hash,
        "regime_sha256": regime_evidence["sha256"],
        "signal_sha256": [item["sha256"] for item in evidence if item["type"] == "signal"],
        "execution_profile_sha256": [
            item["sha256"] for item in evidence if item["type"] == "execution_profile"
        ],
        "choice": choice,
    }
    portfolio_id = "portfolio-" + hashlib.sha256(
        json.dumps(stable, sort_keys=True).encode("utf-8")
    ).hexdigest()[:20]
    target = DECISION_ROOT / as_of / f"{portfolio_id}.json"
    for proposal in risk_proposals:
        proposal["source_portfolio_decision"] = str(target)
    artifact = {
        "schema_version": "1",
        "portfolio_id": portfolio_id,
        "created_at": now_iso(),
        "task_id": task_id,
        "as_of": as_of,
        "mode": mode,
        "product": product,
        "signal_product": signal_product,
        "decision": choice,
        "market_regime": regime,
        "reason_codes": reasons,
        "rationale": str(decision.get("rationale", "")),
        "reassessment_conditions": reassessment,
        "signals": [
            {
                "signal_id": value["signal_id"],
                "strategy_id": value["strategy_id"],
                "strategy_version": value["strategy_version"],
                "effective_signal": value["effective_signal"],
                "portfolio_eligible": value["portfolio_eligible"],
            }
            for value in signal_values.values()
        ],
        "orders": orders if choice == "orders" else [],
        "risk_proposal_ids": [item["proposal_id"] for item in risk_proposals],
        "portfolio_agent_decision": True,
        "risk_approved": False,
        "execution_authorized": False,
        "evidence": evidence,
    }
    proposal_outputs = []
    if not args.dry_run:
        artifact_hash = immutable_write(target, artifact, "portfolio_artifact_conflict")
        for proposal in risk_proposals:
            proposal_path = RISK_PROPOSAL_ROOT / f"{proposal['proposal_id']}.json"
            proposal_hash = immutable_write(
                proposal_path,
                {**proposal, "created_at": now_iso()},
                "risk_proposal_conflict",
            )
            proposal_outputs.append(
                {"proposal_id": proposal["proposal_id"], "path": str(proposal_path), "sha256": proposal_hash}
            )
    else:
        artifact_hash = None
    return envelope(
        "record",
        data={
            "portfolio_id": portfolio_id,
            "decision": choice,
            "as_of": as_of,
            "risk_ready_proposal_count": len(risk_proposals),
            "risk_approved": False,
            "execution_authorized": False,
            "dry_run": args.dry_run,
            "artifact": None if args.dry_run else str(target),
            "sha256": artifact_hash,
            "risk_proposals": proposal_outputs,
        },
        evidence=evidence,
        warnings=["Portfolio CLI 成功不等於 Risk Approval 或 Execution Authorization"],
    ), 0


def build_parser() -> argparse.ArgumentParser:
    parser = Parser(prog="portfolio", description="驗證並封存 Portfolio Agent 決策")
    commands = parser.add_subparsers(dest="command", required=True)
    health = commands.add_parser("health")
    health.set_defaults(handler=command_health)
    align = commands.add_parser("align")
    align.add_argument("--decision", required=True)
    align.add_argument("--context", required=True)
    align.add_argument("--dry-run", action="store_true")
    align.set_defaults(handler=command_align)
    record = commands.add_parser("record")
    record.add_argument("--decision", required=True)
    record.add_argument("--context", required=True)
    record.add_argument("--dry-run", action="store_true")
    record.set_defaults(handler=command_record)
    return parser


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            reconfigure(encoding="utf-8")
    try:
        args = build_parser().parse_args()
        payload, code = args.handler(args)
    except CliError as exc:
        payload = envelope(
            "error",
            status="error",
            error={"code": exc.error_code, "message": exc.message},
        )
        code = exc.exit_code
    except Exception:
        payload = envelope(
            "error",
            status="error",
            error={"code": "unexpected_error", "message": "未預期錯誤"},
        )
        code = 6
    print(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
