#!/usr/bin/env python3
"""Broker Tool CLI：提供永豐期貨正式環境唯讀能力與用途受限的模擬測試。"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import hmac
import io
import json
import math
import os
import re
import sys
import time as monotonic_time
import uuid
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from enum import Enum
from pathlib import Path
from typing import Any, Iterator
from zoneinfo import ZoneInfo

try:
    import yaml
except ImportError:
    yaml = None


TOOL_NAME = "broker"
SCHEMA_VERSION = "1"
TAIPEI = ZoneInfo("Asia/Taipei")
REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))
from tools.common.cli_contract import make_envelope as common_make_envelope
from tools.broker.lib import session as broker_session_adapter
from tools.broker.lib.snapshot_failures import FAILURE_STAGES as SNAPSHOT_FAILURE_STAGES, EXCEPTION_TYPES as SNAPSHOT_EXCEPTION_TYPES, failure_details, error_identity

READ_ONLY_COMMANDS = (
    "health",
    "capabilities",
    "accounts",
    "balance",
    "positions",
    "snapshot",
    "orders",
    "reconcile",
)
SAFETY_COMMANDS = ("kill-switch",)
SIMULATION_TEST_COMMANDS = (
    "simulation-capabilities",
    "simulation-snapshot",
    "simulation-profit-loss",
    "simulation-instrument",
    "simulation-recovery-order",
    "simulation-test-futures-order",
    "simulation-night-probe",
)
AUTHORIZED_EXECUTION_COMMANDS = (
    "execution-evidence",
    "execution-submit",
    "execution-status",
    "execution-cancel",
    "execution-reconcile",
    "paper-settle",
    "paper-monitor-stops",
    "paper-risk-exit",
    "paper-close-eod",
    "paper-close-session",
    "paper-snapshot",
    "paper-aggregate-snapshots",
)
DISABLED_TRADING_COMMANDS = (
    "buy",
    "sell",
    "cancel",
)
MARGIN_FIELDS = (
    "yesterday_balance",
    "today_balance",
    "deposit_withdrawal",
    "fee",
    "tax",
    "initial_margin",
    "maintenance_margin",
    "margin_call",
    "risk_indicator",
    "royalty_revenue_expenditure",
    "equity",
    "equity_amount",
    "option_openbuy_market_value",
    "option_opensell_market_value",
    "option_open_position",
    "option_settle_profitloss",
    "future_open_position",
    "today_future_open_position",
    "future_settle_profitloss",
    "available_margin",
    "plus_margin",
    "plus_margin_indicator",
    "security_collateral_amount",
    "order_margin_premium",
    "collateral_amount",
)
POSITION_FIELDS = ("code", "direction", "quantity", "price", "last_price", "pnl")
ACTIVE_ORDER_STATUSES = {
    "pendingsubmit",
    "presubmitted",
    "submitted",
    "partfilled",
}
PAPER_POLICY_PATH = REPOSITORY_ROOT / "rules" / "paper-broker-policy.yaml"
PAPER_POLICY_PATHS = {
    "TX": PAPER_POLICY_PATH,
    # The default a Context without a policy reference gets: the same version
    # the active Paper Release binds, so a missing reference never selects an
    # older fill or session model than the Release itself.
    "TMF": REPOSITORY_ROOT
    / "rules"
    / "paper-broker-policy-tmf-1.2.0.yaml",
}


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


class BrokerArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        if message.startswith("the following arguments are required:"):
            reason = "缺少必要參數"
        elif "invalid choice" in message:
            reason = "命令或選項值不在允許清單"
        else:
            reason = "參數格式或選項不正確"
        raise CliError(2, "invalid_input", "命令參數無效", {"reason": reason})


def now_iso() -> str:
    return datetime.now(TAIPEI).isoformat()


def make_envelope(
    command: str,
    *,
    status: str = "ok",
    data: dict[str, Any] | list[Any] | None = None,
    evidence: list[dict[str, Any]] | None = None,
    warnings: list[str] | None = None,
    error: dict[str, Any] | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    return common_make_envelope(
        tool=TOOL_NAME,
        command=command,
        run_id=run_id or uuid.uuid4().hex,
        timestamp=now_iso(),
        status=status,
        data=data or {},
        evidence=evidence or [],
        warnings=warnings or [],
        error=error,
    )


def emit(envelope: dict[str, Any], output_format: str) -> None:
    if output_format == "json":
        rendered = json.dumps(envelope, ensure_ascii=False, separators=(",", ":"))
    else:
        rendered = json.dumps(envelope, ensure_ascii=False, indent=2)
    print(rendered)


def validate_context(context: str | None, *, required: bool) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if not context:
        if required:
            raise CliError(2, "context_required", "此命令必須指定任務 Context")
        return {}, []
    path = Path(context).resolve()
    if not path.is_file():
        raise CliError(2, "invalid_context", "指定的任務 Context 不存在")
    try:
        content = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise CliError(2, "invalid_context", "無法讀取任務 Context") from exc
    context_data: dict[str, Any] = {}
    if yaml is not None:
        try:
            parsed = yaml.safe_load(content)
        except yaml.YAMLError as exc:
            raise CliError(2, "invalid_context", "任務 Context 不是有效 YAML") from exc
        if isinstance(parsed, dict):
            context_data = parsed
    if not context_data:
        for field in ("task_id", "mode", "status"):
            match = re.search(rf"(?m)^{field}:\s*(.*?)\s*$", content)
            if match:
                context_data[field] = match.group(1).strip("\"'")
    if required and not context_data.get("mode"):
        raise CliError(2, "invalid_context", "任務 Context 缺少 mode")
    return context_data, [{"type": "task_context", "path": str(path)}]


def load_paper_policy(
    product: str = "TX",
    context_data: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], Path, str]:
    if yaml is None:
        raise CliError(3, "yaml_unavailable", "Paper Broker Policy 需要 YAML 能力")
    normalized_product = product.upper()
    reference = (
        context_data.get("paper_broker_policy")
        if isinstance(context_data, dict)
        and isinstance(context_data.get("paper_broker_policy"), dict)
        else None
    )
    if reference is not None:
        relative_path = reference.get("path")
        if not isinstance(relative_path, str) or not relative_path:
            raise CliError(
                4,
                "paper_policy_reference_invalid",
                "Context的Paper Policy參照無效",
            )
        repository_root = Path(__file__).resolve().parents[3]
        path = (repository_root / relative_path).resolve()
        try:
            path.relative_to(repository_root)
        except ValueError as exc:
            raise CliError(
                4,
                "paper_policy_reference_invalid",
                "Paper Policy必須位於Repository內",
            ) from exc
    else:
        path = PAPER_POLICY_PATHS.get(normalized_product)
    if path is None:
        raise CliError(4, "paper_product_unsupported", "Paper Broker 不支援此商品")
    try:
        raw = path.read_bytes()
        value = yaml.safe_load(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise CliError(3, "paper_policy_unavailable", "Paper Broker Policy 無法讀取") from exc
    if not isinstance(value, dict):
        raise CliError(3, "paper_policy_invalid", "Paper Broker Policy 格式無效")
    digest = hashlib.sha256(raw).hexdigest()
    if reference is not None and (
        value.get("policy_id") != reference.get("id")
        or str(value.get("version")) != str(reference.get("version"))
        or digest != reference.get("sha256")
    ):
        raise CliError(
            4,
            "paper_policy_reference_mismatch",
            "Context的Paper Policy ID、版本或SHA-256不一致",
        )
    supported = value.get("supported", {}).get("products", [])
    if normalized_product not in [str(item).upper() for item in supported]:
        raise CliError(4, "paper_policy_product_mismatch", "Paper Policy 與商品不一致")
    if context_data is not None:
        expected_session = paper_session_from_context(context_data)
        policy_sessions = value.get("supported", {}).get("sessions", [])
        if expected_session not in policy_sessions:
            raise CliError(
                5,
                "paper_policy_session_mismatch",
                "Paper Policy未授權Context指定的交易Session",
            )
    return value, path, digest


def paper_session_from_context(context_data: dict[str, Any]) -> str:
    sessions = context_data.get("sessions")
    if sessions is None:
        return "day"
    if (
        not isinstance(sessions, list)
        or len(sessions) != 1
        or sessions[0] not in {"day", "night"}
    ):
        raise CliError(
            5,
            "paper_session_not_explicit",
            "Paper Context必須明確且只授權day或night其中一個Session",
        )
    return str(sessions[0])


def secret_status() -> dict[str, str]:
    return {
        "SHIOAJI_API_KEY": "可用" if os.environ.get("SHIOAJI_API_KEY") else "不可用",
        "SHIOAJI_SECRET_KEY": "可用" if os.environ.get("SHIOAJI_SECRET_KEY") else "不可用",
    }


def require_secrets() -> tuple[str, str]:
    api_key = os.environ.get("SHIOAJI_API_KEY")
    secret_key = os.environ.get("SHIOAJI_SECRET_KEY")
    if not api_key or not secret_key:
        raise CliError(
            3,
            "secret_unavailable",
            "Shioaji 必要秘密不可用",
            {"availability": secret_status()},
        )
    return api_key, secret_key


def quiet_import_shioaji() -> Any:
    try:
        return broker_session_adapter.import_shioaji()
    except broker_session_adapter.BrokerSessionError as exc:
        raise CliError(3, "sdk_unavailable", "Shioaji SDK 不可用") from exc


def sdk_version() -> str | None:
    try:
        sj = quiet_import_shioaji()
    except CliError:
        return None
    value = getattr(sj, "__version__", None)
    return str(value) if value is not None else "unknown"


def version_at_least_1_2(version: str | None) -> bool:
    if not version:
        return False
    match = re.match(r"^(\d+)\.(\d+)", version)
    if not match:
        return False
    return (int(match.group(1)), int(match.group(2))) >= (1, 2)


def classify_broker_exception(exc: Exception) -> tuple[str, str]:
    """只分類外部錯誤，不回傳可能含帳號或伺服器資訊的原始訊息。"""
    text = str(exc).lower()
    if any(
        marker in text
        for marker in (
            "401",
            "403",
            "unauthorized",
            "forbidden",
            "api key",
            "secret key",
            "token",
            "credential",
            "auth",
            "login failed",
        )
    ):
        return "authentication_rejected", "永豐拒絕登入憑證或權限"
    if any(marker in text for marker in ("timeout", "timed out", "sign data is timeout")):
        return "broker_timeout", "永豐登入或查詢逾時"
    if any(
        marker in text
        for marker in (
            "connection",
            "connect",
            "network",
            "dns",
            "name resolution",
            "unreachable",
        )
    ):
        return "broker_unreachable", "無法連線永豐服務"
    if any(marker in text for marker in ("ip", "permission", "not allowed", "denied")):
        return "access_restricted", "永豐帳戶權限或來源限制拒絕存取"
    return "broker_service_error", "永豐 Shioaji 服務呼叫失敗"


@contextmanager
def broker_session() -> Iterator[tuple[Any, list[Any], str]]:
    api_key, secret_key = require_secrets()
    sj = quiet_import_shioaji()
    try:
        with broker_session_adapter.production_session(sj, api_key, secret_key) as session:
            yield session
    except broker_session_adapter.BrokerSessionError as exc:
        error_code, safe_message = classify_broker_exception(exc.cause)
        raise CliError(
            6,
            error_code,
            safe_message,
            {"exception_type": type(exc.cause).__name__},
        ) from exc


@contextmanager
def simulation_session(*, fetch_contract: bool) -> Iterator[tuple[Any, Any, list[Any], str]]:
    """只建立 simulation=True 的短暫連線；不得加入正式環境切換參數。"""
    api_key, secret_key = require_secrets()
    sj = quiet_import_shioaji()
    version = str(getattr(sj, "__version__", "unknown"))
    if not version_at_least_1_2(version):
        raise CliError(
            3,
            "unsupported_sdk_version",
            "Shioaji SDK 版本不符合永豐模擬測試要求",
            {"minimum_version": "1.2", "installed_version": version},
        )
    try:
        with broker_session_adapter.simulation_session(
            sj,
            api_key,
            secret_key,
            fetch_contract=fetch_contract,
        ) as session:
            yield session
    except broker_session_adapter.BrokerSessionError as exc:
        error_code, safe_message = classify_broker_exception(exc.cause)
        raise CliError(
            6,
            error_code,
            safe_message,
            {
                "exception_type": type(exc.cause).__name__,
                "simulation": True,
                "production_accessed": False,
            },
        ) from exc


def plain_value(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    nested = getattr(value, "value", None)
    if nested is not None and isinstance(nested, (str, int, float, bool)):
        return nested
    return str(value)


def public_fields(value: Any, fields: tuple[str, ...]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for field in fields:
        if hasattr(value, field):
            result[field] = plain_value(getattr(value, field))
    return result


def account_type(account: Any) -> str:
    raw = plain_value(getattr(account, "account_type", None))
    if raw:
        return str(raw).upper()
    name = type(account).__name__.lower()
    return "F" if "future" in name else ("S" if "stock" in name else "UNKNOWN")


def futures_accounts(accounts: list[Any]) -> list[Any]:
    return [account for account in accounts if account_type(account) == "F"]


def same_account(left: Any, right: Any) -> bool:
    if left is right:
        return True
    fields = ("account_type", "broker_id", "account_id")
    return all(
        plain_value(getattr(left, field, None)) == plain_value(getattr(right, field, None))
        for field in fields
    )


def make_account_ref(account: Any) -> str:
    _, secret_key = require_secrets()
    material = "|".join(
        str(plain_value(getattr(account, field, "")))
        for field in ("account_type", "broker_id", "account_id")
    )
    digest = hmac.new(
        secret_key.encode("utf-8"),
        material.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"fut-{digest[:16]}"


def default_futures_account(api: Any, accounts: list[Any]) -> Any:
    account = getattr(api, "futopt_account", None)
    if account is not None:
        return account
    available = futures_accounts(accounts)
    if not available:
        raise CliError(4, "futures_account_unavailable", "沒有可用的期貨帳戶")
    return available[0]


def require_signed_futures_account(account: Any) -> None:
    if not bool(getattr(account, "signed", False)):
        raise CliError(
            4,
            "futures_account_not_signed",
            "期貨帳戶尚未完成 API 文件簽署或測試",
        )


def account_public_view(account: Any, default_account: Any) -> dict[str, Any]:
    return {
        "account_ref": make_account_ref(account),
        "account_type": "F",
        "signed": bool(getattr(account, "signed", False)),
        "default": same_account(account, default_account),
    }


def require_simulation_context(context_data: dict[str, str]) -> None:
    if context_data.get("mode") != "simulation":
        raise CliError(
            2,
            "simulation_context_required",
            "模擬測試命令只接受 mode: simulation 的任務 Context",
        )


def require_production_readonly_context(context_data: dict[str, str]) -> None:
    if context_data.get("mode") != "production_read_only":
        raise CliError(
            2,
            "production_readonly_context_required",
            "正式帳務快照只接受 mode: production_read_only 的任務 Context",
        )


def validate_simulation_test_window(
    current: datetime | None = None,
    *,
    taiwan_ip_confirmed: bool,
) -> datetime:
    checked = current or datetime.now(TAIPEI)
    if checked.weekday() >= 5 or not (8 <= checked.hour < 20):
        raise CliError(
            4,
            "simulation_service_closed",
            "目前不在永豐 API 模擬測試服務時間",
            {
                "service_hours": "週一至週五 08:00-20:00 Asia/Taipei",
                "checked_at": checked.isoformat(),
            },
        )
    if checked.hour >= 18 and not taiwan_ip_confirmed:
        raise CliError(
            2,
            "taiwan_ip_confirmation_required",
            "18:00 後執行模擬測試必須明確確認目前使用台灣 IP",
        )
    return checked


def validate_simulation_order_input(args: argparse.Namespace) -> None:
    if args.contract != "TXFR1":
        raise CliError(
            2,
            "simulation_contract_not_allowed",
            "模擬期貨測試只允許 TXFR1",
        )
    if args.quantity != 1:
        raise CliError(
            2,
            "simulation_quantity_not_allowed",
            "模擬期貨測試只允許一口",
        )
    if not re.fullmatch(r"[A-Za-z0-9._-]{8,64}", args.client_order_id):
        raise CliError(
            2,
            "invalid_client_order_id",
            "client_order_id 必須為 8 至 64 個英數字、點、底線或連字號",
        )


def simulation_audit_path(context: str, client_order_id: str) -> Path:
    context_path = Path(context).resolve()
    workspace_path = context_path.parent.parent
    return (
        workspace_path
        / "broker"
        / "simulation-tests"
        / f"{client_order_id}.json"
    )


def write_json_artifact(path: Path, payload: dict[str, Any]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    rendered = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(rendered, encoding="utf-8")
    temporary.replace(path)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_simulation_artifact(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(
            7,
            "simulation_audit_invalid",
            "既有模擬測試稽核紀錄無法驗證",
            {"artifact": str(path)},
        ) from exc
    if not isinstance(payload, dict):
        raise CliError(
            7,
            "simulation_audit_invalid",
            "既有模擬測試稽核紀錄格式無效",
            {"artifact": str(path)},
        )
    return payload


def risk_snapshot_output_path(context: str, output: str) -> Path:
    context_path = Path(context).resolve()
    workspace_path = context_path.parent.parent
    allowed_root = (workspace_path / "risk" / "snapshots").resolve()
    candidate = Path(output)
    if not candidate.is_absolute():
        candidate = (Path.cwd() / candidate).resolve()
    else:
        candidate = candidate.resolve()
    try:
        candidate.relative_to(allowed_root)
    except ValueError as exc:
        raise CliError(
            2,
            "snapshot_output_not_allowed",
            "Broker Snapshot 只能寫入 workspace/risk/snapshots",
        ) from exc
    if candidate.suffix.lower() != ".json":
        raise CliError(
            2,
            "snapshot_output_format_invalid",
            "Broker Snapshot 輸出必須使用 .json",
        )
    if candidate.exists():
        raise CliError(
            7,
            "snapshot_output_exists",
            "Broker Snapshot 已存在，不得覆寫",
            {"artifact": str(candidate)},
        )
    return candidate


def workspace_path_from_context(context: str) -> Path:
    context_path = Path(context).resolve()
    for parent in context_path.parents:
        if parent.name.lower() == "workspace":
            return parent
    raise CliError(
        2,
        "context_workspace_not_found",
        "任務 Context 必須位於 workspace/ 之下",
    )


def path_within(root: Path, value: str, *, label: str, suffix: str) -> Path:
    root = root.resolve()
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = (Path.cwd() / candidate).resolve()
    else:
        candidate = candidate.resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise CliError(
            2,
            "artifact_path_not_allowed",
            f"{label}不在允許的 Workspace 目錄",
        ) from exc
    if candidate.suffix.lower() != suffix:
        raise CliError(
            2,
            "artifact_format_invalid",
            f"{label}必須使用 {suffix}",
        )
    return candidate


def reconciliation_paths(context: str, snapshot: str, output: str) -> tuple[Path, Path]:
    workspace_path = workspace_path_from_context(context)
    snapshot_path = path_within(
        workspace_path / "risk" / "snapshots",
        snapshot,
        label="Broker Snapshot",
        suffix=".json",
    )
    output_path = path_within(
        workspace_path / "broker" / "reconciliations",
        output,
        label="Reconciliation",
        suffix=".json",
    )
    if not snapshot_path.is_file():
        raise CliError(2, "snapshot_not_found", "指定的 Broker Snapshot 不存在")
    if output_path.exists():
        raise CliError(
            7,
            "reconciliation_output_exists",
            "Reconciliation Artifact 已存在，不得覆寫",
            {"artifact": str(output_path)},
        )
    return snapshot_path, output_path


def load_verified_broker_snapshot(path: Path) -> tuple[dict[str, Any], str]:
    try:
        raw = path.read_bytes()
        snapshot = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CliError(4, "broker_snapshot_invalid", "Broker Snapshot 無法驗證") from exc
    if not isinstance(snapshot, dict):
        raise CliError(4, "broker_snapshot_invalid", "Broker Snapshot 格式無效")
    if snapshot.get("source_tool") != "broker" or snapshot.get("verified") is not True:
        raise CliError(
            4,
            "broker_snapshot_unverified",
            "Broker Snapshot 未通過 Broker Tool 驗證",
        )
    return snapshot, hashlib.sha256(raw).hexdigest()


def kill_switch_path(context: str) -> Path:
    return workspace_path_from_context(context) / "broker" / "kill-switch.json"


def read_kill_switch(context: str) -> tuple[dict[str, Any], str | None]:
    path = kill_switch_path(context)
    if not path.is_file():
        return (
            {
                "schema_version": 1,
                "active": True,
                "reason": "state_missing_fail_closed",
                "persisted": False,
            },
            None,
        )
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(
            7,
            "kill_switch_state_invalid",
            "Kill Switch 狀態無法驗證，依 fail-closed 視為啟用",
            {"active": True},
        ) from exc
    if not isinstance(payload, dict) or payload.get("active") is not True:
        raise CliError(
            7,
            "kill_switch_state_invalid",
            "Kill Switch 狀態無效，依 fail-closed 視為啟用",
            {"active": True},
        )
    return payload, hashlib.sha256(path.read_bytes()).hexdigest()


def numeric_or_zero(value: Any) -> float:
    plain = plain_value(value)
    if isinstance(plain, (int, float)) and not isinstance(plain, bool):
        return float(plain)
    return 0.0


def execution_paths(context: str, client_order_id: str) -> tuple[Path, Path]:
    if not re.fullmatch(r"[A-Za-z0-9._-]{8,64}", client_order_id):
        raise CliError(
            2,
            "invalid_client_order_id",
            "client_order_id 必須為 8 至 64 個英數字、點、底線或連字號",
        )
    root = workspace_path_from_context(context) / "broker" / "executions"
    execution = root / client_order_id
    return execution, execution / "request.json"


def load_json_artifact(path: Path, label: str) -> tuple[dict[str, Any], str]:
    if not path.is_file():
        raise CliError(2, "artifact_not_found", f"{label}不存在")
    raw = path.read_bytes()
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CliError(7, "artifact_invalid", f"{label}無法驗證") from exc
    if not isinstance(payload, dict):
        raise CliError(7, "artifact_invalid", f"{label}格式無效")
    return payload, hashlib.sha256(raw).hexdigest()


def load_execution_authorization(
    context: str,
    value: str,
    context_data: dict[str, Any],
    *,
    require_current: bool,
) -> tuple[dict[str, Any], Path, str]:
    workspace = workspace_path_from_context(context)
    path = path_within(
        workspace / "execution" / "authorizations",
        value,
        label="Execution Authorization",
        suffix=".json",
    )
    authorization, digest = load_json_artifact(path, "Execution Authorization")
    valid = (
        authorization.get("source_tool") == "risk"
        and authorization.get("authorized") is True
        and authorization.get("overridable") is False
        and authorization.get("task_id") == context_data.get("task_id")
        and authorization.get("mode") == context_data.get("mode")
        and isinstance(authorization.get("order"), dict)
    )
    if not valid:
        raise CliError(
            5,
            "execution_authorization_invalid",
            "Execution Authorization 未通過 Broker Tool 驗證",
        )
    if authorization.get("mode") not in {"paper", "simulation"}:
        raise CliError(
            5,
            "execution_mode_not_enabled",
            "目前只允許 Paper 或 Simulation Execution",
        )
    if require_current:
        expires_at = authorization.get("expires_at")
        try:
            expires = datetime.fromisoformat(expires_at)
        except (TypeError, ValueError) as exc:
            raise CliError(
                5,
                "execution_authorization_expiry_invalid",
                "Execution Authorization 到期時間無效",
            ) from exc
        if expires.tzinfo is None or datetime.now(TAIPEI) > expires.astimezone(TAIPEI):
            raise CliError(
                5,
                "execution_authorization_expired",
                "Execution Authorization 已過期",
            )
    return authorization, path, digest


def execution_event_files(execution_dir: Path) -> list[Path]:
    events = execution_dir / "events"
    return sorted(events.glob("*.json")) if events.is_dir() else []


def load_execution_chain(
    context: str,
    client_order_id: str,
) -> tuple[dict[str, Any], str, list[dict[str, Any]], list[str]]:
    execution_dir, request_path = execution_paths(context, client_order_id)
    request, request_hash = load_json_artifact(request_path, "Execution Request")
    events: list[dict[str, Any]] = []
    hashes: list[str] = []
    previous: str | None = None
    for sequence, path in enumerate(execution_event_files(execution_dir), start=1):
        event, digest = load_json_artifact(path, "Execution Event")
        if (
            event.get("sequence") != sequence
            or event.get("previous_event_sha256") != previous
            or event.get("request_sha256") != request_hash
        ):
            raise CliError(
                7,
                "execution_event_chain_invalid",
                "Execution Event Chain 無法驗證",
            )
        events.append(event)
        hashes.append(digest)
        previous = digest
    if not events:
        raise CliError(7, "execution_event_missing", "Execution 缺少狀態事件")
    return request, request_hash, events, hashes


def append_execution_event(
    execution_dir: Path,
    request_hash: str,
    events: list[dict[str, Any]],
    event_hashes: list[str],
    *,
    event_type: str,
    state: str,
    broker_status: dict[str, Any] | None = None,
    evidence: list[dict[str, Any]] | None = None,
) -> tuple[Path, str]:
    sequence = len(events) + 1
    event = {
        "schema_version": 1,
        "sequence": sequence,
        "event_type": event_type,
        "state": state,
        "created_at": now_iso(),
        "request_sha256": request_hash,
        "previous_event_sha256": event_hashes[-1] if event_hashes else None,
        "broker_status": broker_status,
    }
    if evidence:
        event["evidence"] = evidence
    path = execution_dir / "events" / f"{sequence:04d}-{event_type}.json"
    if path.exists():
        raise CliError(7, "execution_event_exists", "Execution Event 不得覆寫")
    return path, write_json_artifact(path, event)


def safe_execution_state(status: dict[str, Any]) -> str:
    name = str(status.get("status") or "").replace("_", "").lower()
    if "cancel" in name:
        ordered = status.get("order_quantity")
        dealt = status.get("deal_quantity")
        cancelled = status.get("cancel_quantity")
        filled = status.get("filled_quantity", 0)
        if (type(ordered) is not int or ordered <= 0
                or type(dealt) is not int or dealt != 0
                or type(cancelled) is not int or cancelled != ordered
                or type(filled) is not int or filled != 0):
            raise CliError(7, "simulation_order_status_inconsistent",
                           "取消終態缺少零成交與完整取消的相符證據")
        return "cancelled"
    if "fill" in name and int(status.get("deal_quantity") or 0) > 0:
        return "filled"
    if "fail" in name or "reject" in name:
        return "rejected"
    return "submitted"


def simulation_trades_by_custom_field(
    trades: list[Any],
    custom_field: str,
) -> list[Any]:
    return [
        trade
        for trade in trades
        if str(
            plain_value(
                getattr(getattr(trade, "order", None), "custom_field", "")
            )
        )
        == custom_field
    ]


def unique_simulation_trade(trades: list[Any], custom_field: str) -> Any:
    matches = simulation_trades_by_custom_field(trades, custom_field)
    if len(matches) != 1:
        raise CliError(
            7,
            "simulation_trade_not_unique",
            "無法唯一對應模擬委託，禁止繼續",
            {"matched_count": len(matches)},
        )
    return matches[0]


def order_status_view(trade: Any) -> dict[str, Any]:
    order = getattr(trade, "order", None)
    status = getattr(trade, "status", None)
    contract = getattr(trade, "contract", None)
    return {
        "contract": plain_value(getattr(contract, "code", None)),
        "security_type": plain_value(getattr(contract, "security_type", None)),
        "action": plain_value(getattr(order, "action", None)),
        "price": plain_value(getattr(order, "price", None)),
        "quantity": plain_value(getattr(order, "quantity", None)),
        "price_type": plain_value(getattr(order, "price_type", None)),
        "order_type": plain_value(getattr(order, "order_type", None)),
        "octype": plain_value(getattr(order, "octype", None)),
        "status": plain_value(getattr(status, "status", None)),
        "status_code": plain_value(getattr(status, "status_code", None)),
        "order_quantity": plain_value(getattr(status, "order_quantity", None)),
        "deal_quantity": plain_value(getattr(status, "deal_quantity", None)),
        "cancel_quantity": plain_value(getattr(status, "cancel_quantity", None)),
        "order_datetime": plain_value(getattr(status, "order_datetime", None)),
    }


def futures_trades(trades: list[Any]) -> list[Any]:
    result: list[Any] = []
    for trade in trades:
        order = getattr(trade, "order", None)
        account = getattr(order, "account", None)
        contract = getattr(trade, "contract", None)
        security_type = str(
            plain_value(getattr(contract, "security_type", "")) or ""
        ).upper()
        if account_type(account) == "F" or security_type in {"FUT", "OPT"}:
            result.append(trade)
    return result


def active_order_count(orders: list[dict[str, Any]]) -> int:
    return sum(
        str(order.get("status") or "").replace("_", "").lower()
        in ACTIVE_ORDER_STATUSES
        for order in orders
    )


def simulation_order_status(trade: Any) -> dict[str, Any]:
    status = getattr(trade, "status", None)
    status_name = plain_value(getattr(status, "status", None))
    status_code = plain_value(getattr(status, "status_code", None))
    result = {
        "status": status_name,
        "status_code": status_code,
        "order_quantity": plain_value(getattr(status, "order_quantity", None)),
        "deal_quantity": plain_value(getattr(status, "deal_quantity", None)),
        "cancel_quantity": plain_value(getattr(status, "cancel_quantity", None)),
    }
    # Only SDK deals establish a fill price. Order/stop prices are not fills.
    deals = getattr(status, "deals", None)
    if "cancel" in str(status_name or "").lower() and deals:
        raise CliError(7, "simulation_order_status_inconsistent",
                       "取消狀態仍包含成交證據，必須重新對帳")
    quantity = result["deal_quantity"]
    if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity <= 0 or not isinstance(deals, (list, tuple)) or not deals:
        return result
    amount = 0.0
    observed_quantity = 0
    timestamps = []
    for deal in deals:
        price = getattr(deal, "price", None)
        count = getattr(deal, "quantity", None)
        if (not isinstance(price, (int, float)) or isinstance(price, bool)
                or not math.isfinite(price) or price <= 0
                or not isinstance(count, int) or isinstance(count, bool) or count <= 0):
            return result
        amount += price * count
        observed_quantity += count
        raw_timestamp = getattr(deal, "ts", None)
        if isinstance(raw_timestamp, (int, float)) and not isinstance(raw_timestamp, bool) and math.isfinite(raw_timestamp):
            try:
                timestamps.append(datetime.fromtimestamp(raw_timestamp, TAIPEI))
            except (ValueError, OverflowError, OSError):
                timestamps = []
    if observed_quantity == quantity and math.isfinite(amount):
        result["fill_price"] = amount / quantity
        result["filled_quantity"] = quantity
        if len(timestamps) == len(deals):
            result["filled_at"] = max(timestamps).isoformat()
    return result


def simulation_order_accepted(status: dict[str, Any]) -> bool:
    name = str(status.get("status") or "").lower()
    code = str(status.get("status_code") or "")
    return code == "00" and "failed" not in name


def simulation_cycle_fills(trades: list[Any], trading_date: date) -> tuple[list[dict[str, Any]], bool]:
    """Read only exact daily tags plus contract, effect, quantity and deal date."""
    cycle = "agent-paper-" + trading_date.strftime("%Y%m%d")
    fills = []
    ambiguous = False
    for suffix in ("entry", "exit", "recovery-exit"):
        client_id = cycle + "-" + suffix
        tag = hashlib.sha256(client_id.encode()).hexdigest()[:6].upper()
        matches = simulation_trades_by_custom_field(futures_trades(trades), tag)
        if len(matches) != 1:
            ambiguous = ambiguous or len(matches) > 1
            continue
        trade = matches[0]
        view, status = order_status_view(trade), simulation_order_status(trade)
        expected_effects = {"New", "NewPosition"} if suffix == "entry" else {"Cover"}
        if (not re.fullmatch(r"TMF[A-Za-z0-9]{1,18}", str(view.get("contract") or ""))
                or view.get("quantity") != 1 or view.get("action") not in {"Buy", "Sell"}
                or view.get("octype") not in expected_effects
                or safe_execution_state(status) != "filled" or status.get("filled_quantity") != 1):
            continue
        timestamps = []
        try:
            for deal in getattr(trade.status, "deals", []):
                raw_ts = getattr(deal, "ts", None)
                if isinstance(raw_ts, bool) or not isinstance(raw_ts, (int, float)) or not math.isfinite(raw_ts):
                    raise ValueError("missing deal timestamp")
                observed = datetime.fromtimestamp(raw_ts, TAIPEI)
                if observed.date() != trading_date:
                    raise ValueError("different deal date")
                timestamps.append(observed)
        except (ValueError, OverflowError, OSError):
            continue
        if timestamps:
            fills.append({"client_order_id":client_id,"effect":"entry" if suffix == "entry" else "exit",
                          "contract":view["contract"],"side":view["action"],"quantity":1,
                          "fill_price_twd":status["fill_price"],"filled_at":max(timestamps).isoformat(),
                          "source":"list_trades.status.deals"})
    return fills, ambiguous


def simulation_round_trip(fills: list[dict[str, Any]], records: list[dict[str, Any]]) -> dict[str, Any] | None:
    entries = [item for item in fills if item["effect"] == "entry"]
    exits = [item for item in fills if item["effect"] == "exit"]
    if len(entries) != 1 or len(exits) != 1:
        return None
    entry, close = entries[0], exits[0]
    if entry["contract"] != close["contract"] or entry["side"] == close["side"] or close["filled_at"] < entry["filled_at"]:
        return None
    gross = (close["fill_price_twd"]-entry["fill_price_twd"]) * 10 * (1 if entry["side"] == "Buy" else -1)
    result = {"contract":entry["contract"],"side":entry["side"],"quantity":1,
              "entry_price_twd":entry["fill_price_twd"],"exit_price_twd":close["fill_price_twd"],
              "gross_pnl_twd":gross,"fees_twd":None,"tax_twd":None,"net_pnl_twd":None}
    matched = [r for r in records if r.get("code") == entry["contract"] and r.get("direction") == entry["side"]
               and r.get("quantity") == 1 and r.get("entry_price") == entry["fill_price_twd"]
               and r.get("cover_price") == close["fill_price_twd"] and r.get("gross_pnl_twd") == gross]
    if len(matched) == 1 and matched[0].get("net_pnl_twd") is not None:
        result.update(fees_twd=matched[0]["fee"],tax_twd=matched[0]["tax"],net_pnl_twd=matched[0]["net_pnl_twd"])
    return result


def command_simulation_profit_loss(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    context_data, evidence = validate_context(args.context, required=True)
    require_simulation_context(context_data)
    try:
        trading_date = date.fromisoformat(args.trading_date)
    except (TypeError, ValueError) as exc:
        raise CliError(2, "trading_date_invalid", "必須指定有效交易日") from exc
    today = datetime.now(TAIPEI).date()
    if trading_date > today or trading_date < today - timedelta(days=31):
        raise CliError(2, "trading_date_invalid", "只讀取最近31天內的模擬成交")
    with simulation_session(fetch_contract=False) as (api, _, accounts, version):
        account = default_futures_account(api, accounts)
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            api.update_status(account=account, timeout=5000)
            trades = list(api.list_trades() or [])
            ledger_available = True
            try:
                rows = list(api.list_profit_loss(account=account, begin_date=args.trading_date, end_date=args.trading_date, timeout=5000) or [])
            except Exception:
                rows, ledger_available = [], False
    if len(rows) > 5000 or len(trades) > 5000:
        raise CliError(4, "profit_loss_too_large", "模擬成交查詢超出單日觀察範圍")
    records = []
    observed_dates = set()
    outside_date_rows = invalid_date_rows = 0
    for row in rows:
        code = plain_value(getattr(row, "code", None))
        if not isinstance(code, str) or not re.fullmatch(r"TMF[A-Za-z0-9]{1,18}", code):
            continue
        raw_date = str(plain_value(getattr(row, "date", "")))
        try:
            row_date = datetime.strptime(raw_date, "%Y%m%d").date() if re.fullmatch(r"[0-9]{8}", raw_date) else date.fromisoformat(raw_date)
        except ValueError:
            invalid_date_rows += 1
            continue
        observed_dates.add(row_date.isoformat())
        if row_date != trading_date:
            outside_date_rows += 1
            continue
        record = public_fields(row, ("code", "date", "quantity", "direction", "entry_price", "cover_price", "fee", "tax", "pnl"))
        record["date"] = row_date.isoformat()
        record["gross_pnl_twd"] = None
        record["net_pnl_twd"] = None
        numeric = lambda value: isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
        entry, close, quantity = record.get("entry_price"), record.get("cover_price"), record.get("quantity")
        if numeric(entry) and entry > 0 and numeric(close) and close > 0 and isinstance(quantity, int) and not isinstance(quantity, bool) and quantity > 0 and record.get("direction") in {"Buy", "Sell"}:
            gross = (close-entry) * quantity * 10 * (1 if record["direction"] == "Buy" else -1)
            record["gross_pnl_twd"] = gross
            fee, tax = record.get("fee"), record.get("tax")
            if numeric(fee) and fee >= 0 and numeric(tax) and tax >= 0:
                net = gross - fee - tax
                provider_pnl = record.get("pnl")
                if numeric(provider_pnl) and (abs(provider_pnl-gross) < 0.01 or abs(provider_pnl-net) < 0.01):
                    record["net_pnl_twd"] = net
        records.append(record)
    fills, ambiguous = simulation_cycle_fills(trades, trading_date)
    return make_envelope("simulation-profit-loss", data={"trading_date":args.trading_date,"records":records,
        "fills":fills,"round_trip":None if ambiguous else simulation_round_trip(fills,records),
        "ambiguous_cycle_tags":ambiguous,"ledger_available":ledger_available,
        "ledger_dates_observed":sorted(observed_dates),"outside_date_row_count":outside_date_rows,"invalid_date_row_count":invalid_date_rows,
        "source_operation":"list_profit_loss_and_list_trades","shioaji_version":version,"simulation":True,"production_accessed":False,
        "read_only":True,"strategy_attribution":"not_inferred"}, evidence=evidence), 0


def command_health(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    _, evidence = validate_context(args.context, required=False)
    version = sdk_version()
    availability = secret_status()
    ready = version is not None and all(value == "可用" for value in availability.values())
    warnings: list[str] = []
    if version is None:
        warnings.append("Shioaji SDK 不可用")
    if not all(value == "可用" for value in availability.values()):
        warnings.append("Shioaji 必要秘密不完整，線上唯讀命令將被拒絕")
    return (
        make_envelope(
            "health",
            data={
                "ready_for_read_only_connection": ready,
                "ready_for_simulation_test": ready and version_at_least_1_2(version),
                "shioaji_sdk": "可用" if version is not None else "不可用",
                "shioaji_version": version,
                "secrets": availability,
                "read_only_enforced": True,
                "production_read_only_enforced": True,
                "simulation_test_order_only": True,
                "ca_activated": False,
                "trade_subscription": False,
            },
            evidence=evidence,
            warnings=warnings,
        ),
        0,
    )


def command_capabilities(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    context_data, evidence = validate_context(args.context, required=True)
    with broker_session() as (api, accounts, version):
        available = futures_accounts(accounts)
        default_account = default_futures_account(api, accounts)
        signed_count = sum(bool(getattr(account, "signed", False)) for account in available)
        data = {
            "context_mode": context_data["mode"],
            "connection": "可用",
            "shioaji_version": version,
            "futures_account_count": len(available),
            "signed_futures_account_count": signed_count,
            "default_futures_account_ref": make_account_ref(default_account),
            "read_only_commands": list(READ_ONLY_COMMANDS),
            "safety_commands": list(SAFETY_COMMANDS),
            "authorized_execution_commands": list(AUTHORIZED_EXECUTION_COMMANDS),
            "disabled_trading_commands": list(DISABLED_TRADING_COMMANDS),
            "fetch_contract": False,
            "subscribe_trade": False,
            "ca_activated": False,
            "order_permission_exposed": False,
        }
    return make_envelope("capabilities", data=data, evidence=evidence), 0


def command_accounts(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    context_data, evidence = validate_context(args.context, required=True)
    with broker_session() as (api, accounts, _):
        available = futures_accounts(accounts)
        default_account = default_futures_account(api, accounts)
        public_accounts = [
            account_public_view(account, default_account) for account in available
        ]
    return (
        make_envelope(
            "accounts",
            data={
                "context_mode": context_data["mode"],
                "account_count": len(public_accounts),
                "accounts": public_accounts,
                "identifiers_redacted": True,
            },
            evidence=evidence,
        ),
        0,
    )


def command_balance(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    context_data, evidence = validate_context(args.context, required=True)
    with broker_session() as (api, accounts, _):
        account = default_futures_account(api, accounts)
        require_signed_futures_account(account)
        margin = api.margin(account=account, timeout=5000)
        result = {
            "context_mode": context_data["mode"],
            "account_ref": make_account_ref(account),
            "account_type": "F",
            "currency": "TWD",
            "source_operation": "margin",
            "margin": public_fields(margin, MARGIN_FIELDS),
        }
    return make_envelope("balance", data=result, evidence=evidence), 0


def command_positions(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    context_data, evidence = validate_context(args.context, required=True)
    with broker_session() as (api, accounts, _):
        account = default_futures_account(api, accounts)
        require_signed_futures_account(account)
        raw_positions = list(api.list_positions(account=account, timeout=5000) or [])
        positions = [public_fields(position, POSITION_FIELDS) for position in raw_positions]
        pnl_values = [
            position.get("pnl")
            for position in positions
            if isinstance(position.get("pnl"), (int, float))
        ]
        result = {
            "context_mode": context_data["mode"],
            "account_ref": make_account_ref(account),
            "account_type": "F",
            "position_count": len(positions),
            "total_unrealized_pnl": sum(pnl_values),
            "positions": positions,
        }
    return make_envelope("positions", data=result, evidence=evidence), 0


def command_snapshot(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    context_data, evidence = validate_context(args.context, required=True)
    require_production_readonly_context(context_data)
    output_path = risk_snapshot_output_path(args.context, args.output)
    if args.dry_run:
        return (
            make_envelope(
                "snapshot",
                data={
                    "context_mode": context_data["mode"],
                    "dry_run": True,
                    "side_effect": False,
                    "login_performed": False,
                    "artifact": str(output_path),
                    "format": "json",
                    "identifiers_redacted": True,
                },
                evidence=evidence,
            ),
            0,
        )

    with broker_session() as (api, accounts, version):
        account = default_futures_account(api, accounts)
        require_signed_futures_account(account)
        margin = api.margin(account=account, timeout=5000)
        raw_positions = list(api.list_positions(account=account, timeout=5000) or [])
        available_margin = plain_value(getattr(margin, "available_margin", None))
        equity = plain_value(getattr(margin, "equity", None))
        if not isinstance(available_margin, (int, float)) or not isinstance(
            equity, (int, float)
        ):
            raise CliError(
                4,
                "broker_snapshot_fields_unavailable",
                "永豐帳務缺少 Risk Snapshot 必要欄位",
            )
        quantities = [
            numeric_or_zero(getattr(position, "quantity", None))
            for position in raw_positions
        ]
        pnl_values = [
            numeric_or_zero(getattr(position, "pnl", None))
            for position in raw_positions
        ]
        snapshot = {
            "snapshot_id": f"broker-snapshot-{uuid.uuid4().hex[:20]}",
            "source_tool": "broker",
            "source_command": "snapshot",
            "verified": True,
            "as_of": now_iso(),
            "environment": "production_read_only",
            "currency": "TWD",
            "available_margin": float(available_margin),
            "equity": float(equity),
            "current_total_contracts": int(sum(abs(value) for value in quantities)),
            "daily_realized_pnl": numeric_or_zero(
                getattr(margin, "future_settle_profitloss", None)
            ),
            "daily_unrealized_pnl": float(sum(pnl_values)),
            "active_stop_conditions": [],
            "position_count": len(raw_positions),
            "risk_indicator": plain_value(getattr(margin, "risk_indicator", None)),
            "shioaji_version": version,
            "identifiers_redacted": True,
            "ca_activated": False,
            "trade_subscription": False,
        }
    artifact_sha256 = write_json_artifact(output_path, snapshot)
    return (
        make_envelope(
            "snapshot",
            data={
                "context_mode": context_data["mode"],
                "dry_run": False,
                "artifact": str(output_path),
                "sha256": artifact_sha256,
                "snapshot_id": snapshot["snapshot_id"],
                "as_of": snapshot["as_of"],
                "available_margin": snapshot["available_margin"],
                "equity": snapshot["equity"],
                "current_total_contracts": snapshot["current_total_contracts"],
                "position_count": snapshot["position_count"],
                "identifiers_redacted": True,
            },
            evidence=evidence
            + [
                {
                    "type": "broker_snapshot",
                    "path": str(output_path),
                    "sha256": artifact_sha256,
                }
            ],
        ),
        0,
    )


def command_orders(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    context_data, evidence = validate_context(args.context, required=True)
    require_production_readonly_context(context_data)
    with broker_session() as (api, accounts, _):
        account = default_futures_account(api, accounts)
        require_signed_futures_account(account)
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            api.update_status(account=account, timeout=5000)
            trades = futures_trades(list(api.list_trades() or []))
        orders = [order_status_view(trade) for trade in trades]
    return (
        make_envelope(
            "orders",
            data={
                "context_mode": context_data["mode"],
                "order_count": len(orders),
                "active_order_count": active_order_count(orders),
                "deal_count": sum(
                    int(order.get("deal_quantity") or 0) for order in orders
                ),
                "orders": orders,
                "identifiers_redacted": True,
                "read_only": True,
            },
            evidence=evidence,
        ),
        0,
    )


def command_reconcile(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    context_data, evidence = validate_context(args.context, required=True)
    require_production_readonly_context(context_data)
    snapshot_path, output_path = reconciliation_paths(
        args.context,
        args.snapshot,
        args.output,
    )
    snapshot, snapshot_sha256 = load_verified_broker_snapshot(snapshot_path)
    if args.dry_run:
        return (
            make_envelope(
                "reconcile",
                data={
                    "context_mode": context_data["mode"],
                    "dry_run": True,
                    "side_effect": False,
                    "login_performed": False,
                    "snapshot": str(snapshot_path),
                    "snapshot_sha256": snapshot_sha256,
                    "artifact": str(output_path),
                },
                evidence=evidence
                + [
                    {
                        "type": "broker_snapshot",
                        "path": str(snapshot_path),
                        "sha256": snapshot_sha256,
                    }
                ],
            ),
            0,
        )

    as_of_raw = snapshot.get("as_of")
    try:
        snapshot_as_of = datetime.fromisoformat(as_of_raw)
    except (TypeError, ValueError) as exc:
        raise CliError(
            4,
            "broker_snapshot_timestamp_invalid",
            "Broker Snapshot 時間戳無效",
        ) from exc
    if snapshot_as_of.tzinfo is None:
        raise CliError(
            4,
            "broker_snapshot_timestamp_invalid",
            "Broker Snapshot 時間戳缺少時區",
        )

    with broker_session() as (api, accounts, version):
        account = default_futures_account(api, accounts)
        require_signed_futures_account(account)
        margin = api.margin(account=account, timeout=5000)
        raw_positions = list(api.list_positions(account=account, timeout=5000) or [])
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            api.update_status(account=account, timeout=5000)
            trades = futures_trades(list(api.list_trades() or []))
        orders = [order_status_view(trade) for trade in trades]
        current = {
            "as_of": now_iso(),
            "available_margin": numeric_or_zero(
                getattr(margin, "available_margin", None)
            ),
            "equity": numeric_or_zero(getattr(margin, "equity", None)),
            "current_total_contracts": int(
                sum(
                    abs(numeric_or_zero(getattr(position, "quantity", None)))
                    for position in raw_positions
                )
            ),
            "position_count": len(raw_positions),
            "daily_realized_pnl": numeric_or_zero(
                getattr(margin, "future_settle_profitloss", None)
            ),
            "daily_unrealized_pnl": float(
                sum(
                    numeric_or_zero(getattr(position, "pnl", None))
                    for position in raw_positions
                )
            ),
        }

    current_time = datetime.fromisoformat(current["as_of"])
    snapshot_age_minutes = (
        current_time - snapshot_as_of.astimezone(TAIPEI)
    ).total_seconds() / 60
    checks = [
        {
            "field": "snapshot_age_minutes",
            "matched": 0 <= snapshot_age_minutes <= 60,
            "snapshot": snapshot_age_minutes,
            "current": "<=60",
        },
        {
            "field": "available_margin",
            "matched": abs(
                numeric_or_zero(snapshot.get("available_margin"))
                - current["available_margin"]
            )
            <= 1.0,
            "snapshot": snapshot.get("available_margin"),
            "current": current["available_margin"],
        },
        {
            "field": "equity",
            "matched": abs(
                numeric_or_zero(snapshot.get("equity")) - current["equity"]
            )
            <= 1.0,
            "snapshot": snapshot.get("equity"),
            "current": current["equity"],
        },
        {
            "field": "current_total_contracts",
            "matched": snapshot.get("current_total_contracts")
            == current["current_total_contracts"],
            "snapshot": snapshot.get("current_total_contracts"),
            "current": current["current_total_contracts"],
        },
        {
            "field": "position_count",
            "matched": snapshot.get("position_count") == current["position_count"],
            "snapshot": snapshot.get("position_count"),
            "current": current["position_count"],
        },
    ]
    matched = all(check["matched"] for check in checks)
    reconciliation = {
        "schema_version": 1,
        "reconciliation_id": f"broker-reconcile-{uuid.uuid4().hex[:20]}",
        "source_tool": "broker",
        "verified": True,
        "created_at": now_iso(),
        "environment": "production_read_only",
        "snapshot": {
            "path": str(snapshot_path),
            "sha256": snapshot_sha256,
            "snapshot_id": snapshot.get("snapshot_id"),
            "as_of": snapshot.get("as_of"),
        },
        "current": current,
        "checks": checks,
        "matched": matched,
        "orders": {
            "order_count": len(orders),
            "active_order_count": active_order_count(orders),
            "deal_count": sum(int(order.get("deal_quantity") or 0) for order in orders),
            "items": orders,
        },
        "shioaji_version": version,
        "identifiers_redacted": True,
        "ca_activated": False,
        "trade_subscription": False,
    }
    reconciliation_sha256 = write_json_artifact(output_path, reconciliation)
    return (
        make_envelope(
            "reconcile",
            status="ok" if matched else "mismatch",
            data={
                "context_mode": context_data["mode"],
                "dry_run": False,
                "matched": matched,
                "checks": checks,
                "order_count": len(orders),
                "active_order_count": active_order_count(orders),
                "artifact": str(output_path),
                "sha256": reconciliation_sha256,
                "identifiers_redacted": True,
            },
            evidence=evidence
            + [
                {
                    "type": "broker_snapshot",
                    "path": str(snapshot_path),
                    "sha256": snapshot_sha256,
                },
                {
                    "type": "broker_reconciliation",
                    "path": str(output_path),
                    "sha256": reconciliation_sha256,
                },
            ],
        ),
        0 if matched else 7,
    )


def command_kill_switch(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    context_data, evidence = validate_context(args.context, required=True)
    path = kill_switch_path(args.context)
    if args.action == "status":
        state, state_sha256 = read_kill_switch(args.context)
        state_evidence = []
        warnings = []
        if state_sha256:
            state_evidence.append(
                {
                    "type": "kill_switch",
                    "path": str(path),
                    "sha256": state_sha256,
                }
            )
        else:
            warnings.append("Kill Switch 狀態檔不存在，依 fail-closed 視為啟用")
        return (
            make_envelope(
                "kill-switch",
                data={
                    "context_mode": context_data.get("mode"),
                    "action": "status",
                    **state,
                    "artifact": str(path) if state_sha256 else None,
                    "sha256": state_sha256,
                    "deactivation_supported": False,
                },
                evidence=evidence + state_evidence,
                warnings=warnings,
            ),
            0,
        )

    reason = (args.reason or "").strip()
    if len(reason) < 8 or len(reason) > 200:
        raise CliError(
            2,
            "kill_switch_reason_invalid",
            "啟用 Kill Switch 必須提供 8 至 200 字元理由",
        )
    existing, existing_sha256 = read_kill_switch(args.context)
    if existing_sha256:
        return (
            make_envelope(
                "kill-switch",
                data={
                    "context_mode": context_data.get("mode"),
                    "action": "activate",
                    **existing,
                    "artifact": str(path),
                    "sha256": existing_sha256,
                    "idempotent_replay": True,
                    "state_changed": False,
                    "deactivation_supported": False,
                },
                evidence=evidence
                + [
                    {
                        "type": "kill_switch",
                        "path": str(path),
                        "sha256": existing_sha256,
                    }
                ],
            ),
            0,
        )
    if args.dry_run:
        return (
            make_envelope(
                "kill-switch",
                data={
                    "context_mode": context_data.get("mode"),
                    "action": "activate",
                    "active": True,
                    "reason": reason,
                    "dry_run": True,
                    "side_effect": False,
                    "artifact": str(path),
                    "deactivation_supported": False,
                },
                evidence=evidence,
            ),
            0,
        )
    state = {
        "schema_version": 1,
        "active": True,
        "reason": reason,
        "persisted": True,
        "activated_at": now_iso(),
        "activation_id": f"kill-{uuid.uuid4().hex[:20]}",
        "source_task_id": context_data.get("task_id"),
    }
    state_sha256 = write_json_artifact(path, state)
    return (
        make_envelope(
            "kill-switch",
            data={
                "context_mode": context_data.get("mode"),
                "action": "activate",
                **state,
                "artifact": str(path),
                "sha256": state_sha256,
                "idempotent_replay": False,
                "state_changed": True,
                "deactivation_supported": False,
            },
            evidence=evidence
            + [
                {
                    "type": "kill_switch",
                    "path": str(path),
                    "sha256": state_sha256,
                }
            ],
        ),
        0,
    )


def command_execution_submit(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    context_data, evidence = validate_context(args.context, required=True)
    authorization, authorization_path, authorization_hash = (
        load_execution_authorization(
            args.context,
            args.authorization,
            context_data,
            require_current=True,
        )
    )
    execution_dir, request_path = execution_paths(
        args.context,
        args.client_order_id,
    )
    mode = authorization["mode"]
    order_spec = authorization["order"]
    if context_data.get("risk_reducing_only") is True and order_spec.get("position_effect") != "Close":
        raise CliError(5, "risk_reducing_context_open_forbidden", "安全處理 Context 只允許平倉，不能建立新部位")
    custom_field = hashlib.sha256(
        args.client_order_id.encode("utf-8")
    ).hexdigest()[:6].upper()
    if request_path.exists():
        request, request_hash, events, hashes = load_execution_chain(
            args.context,
            args.client_order_id,
        )
        if request.get("authorization_sha256") != authorization_hash:
            raise CliError(
                7,
                "client_order_id_conflict",
                "client_order_id 已綁定其他 Execution Authorization",
            )
        return (
            make_envelope(
                "execution-submit",
                data={
                    "mode": mode,
                    "client_order_id": args.client_order_id,
                    "state": events[-1]["state"],
                    "idempotent_replay": True,
                    "order_resent": False,
                    "request_sha256": request_hash,
                    "last_event_sha256": hashes[-1],
                },
                evidence=evidence,
            ),
            0,
        )
    preview = {
        "mode": mode,
        "client_order_id": args.client_order_id,
        "authorization_id": authorization.get("authorization_id"),
        "authorization_sha256": authorization_hash,
        "order": order_spec,
        "production_accessed": False,
    }
    if args.dry_run:
        return (
            make_envelope(
                "execution-submit",
                data={
                    **preview,
                    "dry_run": True,
                    "side_effect": False,
                    "login_performed": False,
                    "order_sent": False,
                    "would_use_simulation": mode == "simulation",
                },
                evidence=evidence
                + [
                    {
                        "type": "execution_authorization",
                        "path": str(authorization_path),
                        "sha256": authorization_hash,
                    }
                ],
            ),
            0,
        )
    if mode == "simulation":
        if not args.confirm_simulation:
            raise CliError(
                2,
                "simulation_confirmation_required",
                "送出授權模擬委託前必須指定 --confirm-simulation",
            )
        validate_simulation_test_window(
            taiwan_ip_confirmed=args.confirm_taiwan_ip,
        )
    request = {
        "schema_version": 1,
        "client_order_id": args.client_order_id,
        "task_id": context_data.get("task_id"),
        "mode": mode,
        "created_at": now_iso(),
        "authorization_id": authorization.get("authorization_id"),
        "authorization_path": str(authorization_path),
        "authorization_sha256": authorization_hash,
        "order": order_spec,
        "custom_field": custom_field,
        "production_accessed": False,
    }
    request_hash = write_json_artifact(request_path, request)
    events: list[dict[str, Any]] = []
    hashes: list[str] = []
    if mode == "paper":
        event_path, event_hash = append_execution_event(
            execution_dir,
            request_hash,
            events,
            hashes,
            event_type="submitted",
            state="submitted",
            broker_status=None,
        )
        return (
            make_envelope(
                "execution-submit",
                data={
                    **preview,
                    "dry_run": False,
                    "state": "submitted",
                    "paper": True,
                    "simulation": False,
                    "login_performed": False,
                    "order_sent": False,
                    "request": str(request_path),
                    "request_sha256": request_hash,
                    "event": str(event_path),
                    "event_sha256": event_hash,
                },
                evidence=evidence,
            ),
            0,
        )
    initiated_path, initiated_hash = append_execution_event(
        execution_dir,
        request_hash,
        events,
        hashes,
        event_type="initiated",
        state="initiated",
    )
    events.append({"state": "initiated"})
    hashes.append(initiated_hash)
    try:
        with simulation_session(fetch_contract=True) as (api, sj, accounts, version):
            account = default_futures_account(api, accounts)
            contract = api.Contracts.Futures[order_spec["contract"]]
            if contract is None:
                raise CliError(
                    4,
                    "simulation_contract_unavailable",
                    "模擬環境找不到授權指定的期貨合約",
                )
            # Shioaji 1.7.x exports these at the package top level; the
            # sj.constant and sj.order modules are deprecation shims.
            action = {
                "Buy": sj.Action.Buy,
                "Sell": sj.Action.Sell,
            }[order_spec["action"]]
            price_type = {
                "LMT": sj.FuturesPriceType.LMT,
                "MKT": sj.FuturesPriceType.MKT,
            }[order_spec["price_type"]]
            order_type = {
                "ROD": sj.OrderType.ROD,
                "IOC": sj.OrderType.IOC,
                "FOK": sj.OrderType.FOK,
            }[order_spec["time_in_force"]]
            # 永豐 API 簽署／模擬測試環境的官方期貨範例要求 Auto。
            # Risk 核准的 position_effect 仍保留於 Authorization 與 Request；
            # 未來正式環境 Adapter 才能映射 New/Cover。
            octype = sj.FuturesOCType.Auto
            order = sj.FuturesOrder(
                action=action,
                price=order_spec.get("price") or 0,
                quantity=order_spec["quantity"],
                price_type=price_type,
                order_type=order_type,
                octype=octype,
                account=account,
                custom_field=custom_field,
            )
            output = io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                trade = api.place_order(contract=contract, order=order, timeout=30000)
                api.update_status(trade=trade, timeout=5000)
            status = simulation_order_status(trade)
            state = safe_execution_state(status)
    except Exception as exc:
        append_execution_event(
            execution_dir,
            request_hash,
            events,
            hashes,
            event_type="external-result-unknown",
            state="external_result_unknown",
        )
        if isinstance(exc, CliError):
            raise
        code, message = classify_broker_exception(exc)
        raise CliError(6, code, message) from exc
    event_path, event_hash = append_execution_event(
        execution_dir,
        request_hash,
        events,
        hashes,
        event_type="broker-status",
        state=state,
        broker_status=status,
    )
    return (
        make_envelope(
            "execution-submit",
            data={
                **preview,
                "dry_run": False,
                "simulation": True,
                "paper": False,
                "order_sent": True,
                "state": state,
                "broker_status": status,
                "shioaji_version": version,
                "request": str(request_path),
                "request_sha256": request_hash,
                "event": str(event_path),
                "event_sha256": event_hash,
                "initiated_event": str(initiated_path),
            },
            evidence=evidence,
        ),
        0,
    )


# Day and multi-day lots carry their strategy's program slot, 1 through 9.
PAPER_EXECUTION_EVIDENCE_SUFFIXES = (
    "entry", "exit", "recovery-exit",
    *(f"{kind}-{slot}" for slot in range(1, 10) for kind in ("day-entry", "day-exit", "recovery-exit", "multi-day-entry", "multi-day-exit")),
)


def command_execution_evidence(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    context_data, evidence = validate_context(args.context, required=True)
    require_simulation_context(context_data)
    cycle = args.cycle_id
    if not re.fullmatch(r"agent-paper-(?:[0-9]{8}|replay-[0-9]{8}-[a-z0-9]{6,24})", cycle):
        raise CliError(2,"execution_cycle_invalid","只允許精確 Paper／Replay Cycle")
    safety = context_data.get("risk_reducing_only") is True
    if safety and context_data.get("execution_cycle_id") != cycle:
        raise CliError(5,"execution_cycle_mismatch","安全 Context 不屬於本 Cycle")
    records=[]
    owners=set()
    for suffix in PAPER_EXECUTION_EVIDENCE_SUFFIXES:
        client_id=cycle+"-"+suffix
        _, path=execution_paths(args.context,client_id)
        if not path.exists(): continue
        request,request_sha,events,hashes=load_execution_chain(args.context,client_id)
        authorization_path=path_within(workspace_path_from_context(args.context)/"execution"/"authorizations",str(request.get("authorization_path","")),label="Execution Authorization",suffix=".json")
        authorization,authorization_sha=load_json_artifact(authorization_path,"Execution Authorization")
        order=request.get("order") or {}
        owner=request.get("task_id")
        if (request.get("client_order_id")!=client_id or request.get("mode")!="simulation" or authorization.get("mode")!="simulation" or not isinstance(owner,str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,127}",owner) or authorization.get("task_id")!=owner or authorization.get("source_tool")!="risk" or authorization.get("authorized") is not True or authorization.get("overridable") is not False or request.get("authorization_sha256")!=authorization_sha or request.get("authorization_id")!=authorization.get("authorization_id") or authorization.get("order")!=order or order.get("product")!="TMF" or order.get("contract")!="TMFR1" or order.get("quantity")!=1 or not safety and owner!=context_data.get("task_id")):
            raise CliError(5,"execution_evidence_invalid","Execution 身分、授權、商品或雜湊不一致")
        owners.add(owner)
        safe_order={key:order.get(key) for key in ("product","contract","action","position_effect","quantity","price_type","price","time_in_force")}
        safe_events=[]
        for event,digest in zip(events,hashes):
            status=event.get("broker_status") or {}
            safe_events.append({"sequence":event.get("sequence"),"state":event.get("state"),"created_at":event.get("created_at"),"sha256":digest,"broker_status":{key:status.get(key) for key in ("status","status_code","order_quantity","deal_quantity","cancel_quantity","fill_price","filled_quantity")}})
        records.append({"client_order_id":client_id,"task_id":owner,"mode":"simulation","order":safe_order,"request_sha256":request_sha,"authorization_sha256":authorization_sha,"authorization_id":authorization.get("authorization_id"),"events":safe_events})
    if len(owners)>1:
        raise CliError(5,"execution_ownership_ambiguous","同一 Cycle 的既有委託屬於不同任務")
    return make_envelope("execution-evidence",data={"cycle_id":cycle,"task_id":next(iter(owners),None),"records":records,"simulation":True,"production_accessed":False,"read_only":True,"external_state_verified":False},evidence=evidence),0


def command_execution_status(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    context_data, evidence = validate_context(args.context, required=True)
    request, request_hash, events, hashes = load_execution_chain(
        args.context,
        args.client_order_id,
    )
    if request.get("task_id") != context_data.get("task_id"):
        raise CliError(5, "execution_task_mismatch", "Execution 不屬於本次任務")
    external_status = None
    external_state_verified = False
    if args.refresh:
        if request.get("mode") != "simulation":
            raise CliError(
                2,
                "refresh_mode_invalid",
                "只有 Simulation Execution 可以刷新外部狀態",
            )
        with simulation_session(fetch_contract=False) as (api, _, accounts, version):
            account = default_futures_account(api, accounts)
            output = io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                api.update_status(account=account, timeout=5000)
                trade = unique_simulation_trade(
                    list(api.list_trades() or []),
                    request["custom_field"],
                )
                api.update_status(trade=trade, timeout=5000)
            external_status = simulation_order_status(trade)
        external_state = safe_execution_state(external_status)
        execution_dir, _ = execution_paths(args.context, args.client_order_id)
        event_path, event_hash = append_execution_event(
            execution_dir,
            request_hash,
            events,
            hashes,
            event_type="external-status",
            state=external_state,
            broker_status=external_status,
        )
        events.append({"state": external_state})
        hashes.append(event_hash)
        external_state_verified = True
    else:
        version = None
        event_path = None
    return (
        make_envelope(
            "execution-status",
            data={
                "mode": request.get("mode"),
                "client_order_id": args.client_order_id,
                "state": events[-1].get("state"),
                "event_count": len(events),
                "request_sha256": request_hash,
                "last_event_sha256": hashes[-1],
                "order": request.get("order"),
                "local_audit_only": not args.refresh,
                "external_state_verified": external_state_verified,
                "external_status": external_status,
                "refresh_event": str(event_path) if event_path else None,
                "shioaji_version": version,
                "production_accessed": False,
            },
            evidence=evidence,
        ),
        0,
    )


def command_execution_cancel(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    context_data, evidence = validate_context(args.context, required=True)
    request, request_hash, events, hashes = load_execution_chain(
        args.context,
        args.client_order_id,
    )
    if request.get("task_id") != context_data.get("task_id"):
        raise CliError(5, "execution_task_mismatch", "Execution 不屬於本次任務")
    state = events[-1].get("state")
    if state in {"cancelled", "filled", "rejected", "blocked"}:
        return (
            make_envelope(
                "execution-cancel",
                data={
                    "mode": request.get("mode"),
                    "client_order_id": args.client_order_id,
                    "state": state,
                    "idempotent_replay": True,
                    "cancel_sent": False,
                },
                evidence=evidence,
            ),
            0,
        )
    if args.dry_run:
        return (
            make_envelope(
                "execution-cancel",
                data={
                    "mode": request.get("mode"),
                    "client_order_id": args.client_order_id,
                    "current_state": state,
                    "dry_run": True,
                    "side_effect": False,
                    "cancel_sent": False,
                    "eligible": state == "submitted",
                },
                evidence=evidence,
            ),
            0 if state == "submitted" else 7,
        )
    execution_dir, _ = execution_paths(args.context, args.client_order_id)
    if request.get("mode") == "paper":
        event_path, event_hash = append_execution_event(
            execution_dir,
            request_hash,
            events,
            hashes,
            event_type="cancelled",
            state="cancelled",
        )
        return (
            make_envelope(
                "execution-cancel",
                data={
                    "mode": "paper",
                    "client_order_id": args.client_order_id,
                    "state": "cancelled",
                    "paper": True,
                    "cancel_sent": False,
                    "event": str(event_path),
                    "event_sha256": event_hash,
                },
                evidence=evidence,
            ),
            0,
        )
    if not args.confirm_simulation:
        raise CliError(
            2,
            "simulation_confirmation_required",
            "取消模擬委託前必須指定 --confirm-simulation",
        )
    validate_simulation_test_window(
        taiwan_ip_confirmed=args.confirm_taiwan_ip,
    )
    quantity_reduction_sent = False
    with simulation_session(fetch_contract=False) as (api, _, accounts, version):
        account = default_futures_account(api, accounts)
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            api.update_status(account=account, timeout=5000)
            trade = unique_simulation_trade(
                list(api.list_trades() or []),
                request["custom_field"],
            )
            api.cancel_order(trade, timeout=5000)
            # Shioaji's futures cancellation flow requires an account refresh
            # after cancel_order before the terminal status is authoritative.
            api.update_status(account=account, timeout=5000)
            trade = unique_simulation_trade(
                list(api.list_trades() or []),
                request["custom_field"],
            )
        status = simulation_order_status(trade)
        external_state = safe_execution_state(status)
        if external_state == "submitted":
            order_quantity = int(status.get("order_quantity") or 0)
            remaining_quantity = order_quantity - int(status.get("deal_quantity") or 0) - int(status.get("cancel_quantity") or 0)
            if remaining_quantity > 0 and remaining_quantity <= order_quantity:
                quantity_reduction_sent = True
                try:
                    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                        api.update_order(trade=trade, qty=0, timeout=5000)
                        api.update_status(account=account, timeout=5000)
                        trade = unique_simulation_trade(
                            list(api.list_trades() or []),
                            request["custom_field"],
                        )
                except Exception:
                    # The final external state below is authoritative. The
                    # fallback is risk-reducing and its provider error is not
                    # allowed to bypass terminal-state verification.
                    pass
                status = simulation_order_status(trade)
                external_state = safe_execution_state(status)
    if external_state not in {"cancelled", "filled", "rejected"}:
        append_execution_event(
            execution_dir,
            request_hash,
            events,
            hashes,
            event_type="cancel-unconfirmed",
            state=external_state,
            broker_status=status,
        )
        raise CliError(
            7,
            "execution_cancel_unconfirmed",
            "Simulation 委託取消後仍為活動狀態",
        )
    event_path, event_hash = append_execution_event(
        execution_dir,
        request_hash,
        events,
        hashes,
        event_type="cancelled" if external_state == "cancelled" else "external-terminal",
        state=external_state,
        broker_status=status,
    )
    return (
        make_envelope(
            "execution-cancel",
            data={
                "mode": "simulation",
                "client_order_id": args.client_order_id,
                "state": external_state,
                "cancel_sent": True,
                "quantity_reduction_sent": quantity_reduction_sent,
                "broker_status": status,
                "shioaji_version": version,
                "event": str(event_path),
                "event_sha256": event_hash,
                "production_accessed": False,
            },
            evidence=evidence,
        ),
        0,
    )


def command_execution_reconcile(
    args: argparse.Namespace,
) -> tuple[dict[str, Any], int]:
    context_data, evidence = validate_context(args.context, required=True)
    request, request_hash, events, hashes = load_execution_chain(
        args.context,
        args.client_order_id,
    )
    authorization, authorization_hash = load_json_artifact(
        Path(request.get("authorization_path", "")),
        "Execution Authorization",
    )
    checks = [
        {
            "field": "task_id",
            "matched": request.get("task_id") == context_data.get("task_id"),
        },
        {
            "field": "authorization_sha256",
            "matched": request.get("authorization_sha256") == authorization_hash,
        },
        {
            "field": "authorization_id",
            "matched": request.get("authorization_id")
            == authorization.get("authorization_id"),
        },
        {
            "field": "order",
            "matched": request.get("order") == authorization.get("order"),
        },
        {"field": "event_chain", "matched": bool(events and hashes)},
    ]
    external_status = None
    external_state_verified = request.get("mode") == "paper"
    if args.refresh:
        if request.get("mode") != "simulation":
            raise CliError(
                2,
                "refresh_mode_invalid",
                "只有 Simulation Execution 可以刷新外部對帳",
            )
        with simulation_session(fetch_contract=False) as (api, _, accounts, version):
            account = default_futures_account(api, accounts)
            output = io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                api.update_status(account=account, timeout=5000)
                trade = unique_simulation_trade(
                    list(api.list_trades() or []),
                    request["custom_field"],
                )
                api.update_status(trade=trade, timeout=5000)
            external_status = simulation_order_status(trade)
        external_state = safe_execution_state(external_status)
        checks.append(
            {
                "field": "external_state",
                "matched": events[-1].get("state") == external_state,
            }
        )
        external_state_verified = True
    else:
        version = None
    matched = all(item["matched"] for item in checks)
    return (
        make_envelope(
            "execution-reconcile",
            status="ok" if matched else "mismatch",
            data={
                "mode": request.get("mode"),
                "client_order_id": args.client_order_id,
                "state": events[-1].get("state"),
                "matched": matched,
                "checks": checks,
                "request_sha256": request_hash,
                "last_event_sha256": hashes[-1],
                "external_state_verified": external_state_verified,
                "external_status": external_status,
                "shioaji_version": version,
                "production_accessed": False,
            },
            evidence=evidence,
        ),
        0 if matched else 7,
    )


def load_paper_market_evidence(
    context: str,
    value: str,
    order: dict[str, Any] | None = None,
    *,
    allow_realtime: bool = False,
) -> tuple[dict[str, Any], Path, str, dict[str, float]]:
    context_data, _ = validate_context(context, required=True)
    expected_session = paper_session_from_context(context_data)
    workspace = workspace_path_from_context(context)
    path = path_within(
        workspace,
        value,
        label="Paper Market Evidence",
        suffix=".json",
    )
    payload, digest = load_json_artifact(path, "Paper Market Evidence")
    data = payload.get("data")
    if (
        allow_realtime
        and payload.get("tool") == "market"
        and payload.get("command") == "quote"
    ):
        observation = data.get("observation") if isinstance(data, dict) else None
        expected_product = (
            str(order.get("product", "")).upper()
            if isinstance(order, dict)
            else str(observation.get("product", "")).upper()
            if isinstance(observation, dict)
            else ""
        )
        if (
            payload.get("status") != "ok"
            or not isinstance(data, dict)
            or data.get("source_environment") != "production_market_data"
            or data.get("read_only") is not True
            or data.get("order_effect") != "none"
            or not isinstance(observation, dict)
            or observation.get("fresh") is not True
            or expected_product not in PAPER_POLICY_PATHS
            or str(observation.get("product", "")).upper() != expected_product
            or observation.get("timezone") != "Asia/Taipei"
        ):
            raise CliError(
                4,
                "paper_realtime_quote_invalid",
                "Paper盤中監控只接受新鮮、唯讀且契約明確的Market Quote",
            )
        observed_at_raw = str(observation.get("observed_at", ""))
        try:
            observed_at = datetime.fromisoformat(observed_at_raw)
        except ValueError as exc:
            raise CliError(
                4,
                "paper_realtime_quote_invalid",
                "Paper盤中行情時間無效",
            ) from exc
        if observed_at.tzinfo is None:
            raise CliError(
                4,
                "paper_realtime_quote_invalid",
                "Paper盤中行情必須包含時區",
            )
        observed_at = observed_at.astimezone(TAIPEI)
        observed_time = observed_at.timetz().replace(tzinfo=None)
        if expected_session == "day":
            inside_session = time(8, 45) <= observed_time <= time(13, 45)
            trading_date = observed_at.date()
        else:
            inside_session = (
                observed_time >= time(15, 0)
                or observed_time <= time(5, 0)
            )
            trading_date = (
                observed_at.date() - timedelta(days=1)
                if observed_time <= time(5, 0)
                else observed_at.date()
            )
        if not inside_session:
            raise CliError(
                4,
                "paper_realtime_quote_outside_session",
                f"Paper即時行情不在Context授權的{expected_session}時段",
            )
        observation["paper_trading_date"] = trading_date.isoformat()
        observation["paper_session"] = expected_session
        last = observation.get("last")
        age = observation.get("age_seconds")
        maximum_age = observation.get("maximum_age_seconds")
        if (
            not isinstance(last, (int, float))
            or isinstance(last, bool)
            or float(last) <= 0
            or not isinstance(age, (int, float))
            or isinstance(age, bool)
            or not isinstance(maximum_age, (int, float))
            or float(age) < -5
            or float(age) > float(maximum_age)
        ):
            raise CliError(4, "paper_realtime_quote_stale", "Paper盤中行情已過期或時間異常")
        if order is not None:
            order_contract = str(order.get("contract", "")).upper()
            vendor_contract = str(observation.get("contract", "")).upper()
            canonical_contract = str(
                observation.get("canonical_contract", "")
            ).upper()
            if order_contract not in {vendor_contract, canonical_contract}:
                raise CliError(
                    4,
                    "paper_market_contract_mismatch",
                    "Paper盤中行情與持倉契約不符",
                )
        last_price = float(last)
        return (
            payload,
            path,
            digest,
            {
                "open": last_price,
                "high": last_price,
                "low": last_price,
                "close": last_price,
                "settlement_price": last_price,
            },
        )
    expected_product = (
        str(order.get("product", "")).upper()
        if isinstance(order, dict)
        else str(data.get("product", "")).upper()
        if isinstance(data, dict)
        else ""
    )
    sessions = data.get("sessions") if isinstance(data, dict) else None
    source_session = "position" if expected_session == "day" else "after_market"
    session = sessions.get(source_session) if isinstance(sessions, dict) else None
    if (
        payload.get("tool") != "market"
        or payload.get("command") != "summary"
        or payload.get("status") != "ok"
        or not isinstance(data, dict)
        or expected_product not in PAPER_POLICY_PATHS
        or str(data.get("product", "")).upper() != expected_product
        or data.get("requested_session") != expected_session
        or data.get("session_complete") is not True
        or not isinstance(session, dict)
    ):
        raise CliError(
            4,
            "paper_market_evidence_invalid",
            "Paper 成交只接受與委託商品一致的完整日盤 Market Summary",
        )
    prices: dict[str, float] = {}
    for field in ("open", "high", "low", "close", "settlement_price"):
        value_raw = session.get(field)
        if not isinstance(value_raw, (int, float)) or isinstance(value_raw, bool):
            raise CliError(4, "paper_market_price_invalid", "Paper 行情價格欄位無效")
        prices[field] = float(value_raw)
    if min(prices["open"], prices["high"], prices["low"], prices["close"]) <= 0:
        raise CliError(4, "paper_market_price_invalid", "Paper 行情價格必須為正數")
    if prices["low"] > prices["high"]:
        raise CliError(4, "paper_market_price_invalid", "Paper 行情高低價矛盾")
    if order is not None:
        contract = str(order.get("contract", "")).upper()
        front = str(data.get("front_contract", ""))
        alias = "TXFR1" if expected_product == "TX" else "TMFR1"
        explicit_pattern = (
            rf"{expected_product}F(\d{{6}})"
            if expected_product == "TX"
            else rf"{expected_product}(\d{{6}})"
        )
        explicit = re.fullmatch(explicit_pattern, contract)
        if contract != alias and (explicit is None or explicit.group(1) != front):
            raise CliError(
                4,
                "paper_market_contract_mismatch",
                "Paper 行情與委託契約月份不符",
            )
    return payload, path, digest, prices


def paper_market_identity(market: dict[str, Any]) -> tuple[str, str, str]:
    data = market.get("data")
    data = data if isinstance(data, dict) else {}
    if market.get("command") == "quote":
        observation = data.get("observation")
        observation = observation if isinstance(observation, dict) else {}
        paper_trading_date = observation.get("paper_trading_date")
        if isinstance(paper_trading_date, str):
            try:
                market_date = date.fromisoformat(paper_trading_date).isoformat()
            except ValueError as exc:
                raise CliError(
                    4,
                    "paper_realtime_quote_invalid",
                    "Paper盤中行情交易日無效",
                ) from exc
            return (
                str(observation.get("product", "")).upper(),
                market_date,
                str(observation.get("delivery_month", "")),
            )
        observed_at = str(observation.get("observed_at", ""))
        try:
            market_date = datetime.fromisoformat(observed_at).date().isoformat()
        except ValueError as exc:
            raise CliError(4, "paper_realtime_quote_invalid", "Paper盤中行情日期無效") from exc
        return (
            str(observation.get("product", "")).upper(),
            market_date,
            str(observation.get("delivery_month", "")),
        )
    return (
        str(data.get("product", "")).upper(),
        str(data.get("date", "")),
        str(data.get("front_contract", "")),
    )


def command_paper_settle(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    context_data, evidence = validate_context(args.context, required=True)
    if context_data.get("mode") != "paper":
        raise CliError(2, "paper_context_required", "Paper 成交只接受 mode: paper")
    request, request_hash, events, hashes = load_execution_chain(
        args.context,
        args.client_order_id,
    )
    if (
        request.get("mode") != "paper"
        or request.get("task_id") != context_data.get("task_id")
    ):
        raise CliError(5, "paper_execution_context_mismatch", "Paper Execution 與 Context 不一致")
    terminal = {
        "filled",
        "expired",
        "cancelled",
        "rejected",
        "blocked",
        "protective_stop_filled",
        "end_of_day_flattened",
        "end_of_session_flattened",
        "risk_exit_filled",
    }
    current_state = events[-1].get("state")
    if current_state in terminal:
        return (
            make_envelope(
                "paper-settle",
                data={
                    "client_order_id": args.client_order_id,
                    "state": current_state,
                    "idempotent_replay": True,
                    "event_appended": False,
                    "production_accessed": False,
                },
                evidence=evidence,
            ),
            0,
        )
    if current_state != "submitted":
        raise CliError(7, "paper_execution_state_invalid", "Paper 委託不在可結算狀態")
    order = request.get("order")
    if not isinstance(order, dict):
        raise CliError(7, "paper_order_invalid", "Paper Execution 缺少精確委託")
    if order.get("time_in_force") != "ROD":
        raise CliError(4, "paper_tif_unsupported", "Paper Broker 目前只支援 ROD")
    market, market_path, market_hash, prices = load_paper_market_evidence(
        args.context,
        args.market_evidence,
        order,
        allow_realtime=True,
    )
    policy, policy_path, policy_hash = load_paper_policy(
        str(order.get("product", "")),
        context_data,
    )
    _, market_date, _ = paper_market_identity(market)
    realtime_quote = market.get("command") == "quote"
    try:
        request_date = datetime.fromisoformat(str(request.get("created_at"))).date()
        evidence_date = date.fromisoformat(market_date)
    except (TypeError, ValueError) as exc:
        raise CliError(4, "paper_settlement_date_invalid", "Paper 委託或行情日期無效") from exc
    if evidence_date < request_date:
        raise CliError(4, "paper_market_precedes_order", "不得使用委託日前行情結算 Paper 委託")
    action = order.get("action")
    price_type = order.get("price_type")
    fill_price: float | None
    reason: str
    if price_type == "LMT":
        limit = order.get("price")
        if not isinstance(limit, (int, float)) or limit <= 0:
            raise CliError(4, "paper_limit_invalid", "Paper 限價無效")
        touched = prices["low"] <= float(limit) if action == "Buy" else prices["high"] >= float(limit)
        if realtime_quote and not touched:
            return (
                make_envelope(
                    "paper-settle",
                    data={
                        "client_order_id": args.client_order_id,
                        "state": "submitted",
                        "idempotent_replay": False,
                        "event_appended": False,
                        "reason": "realtime_limit_not_yet_touched",
                        "paper": True,
                        "production_accessed": False,
                    },
                    evidence=evidence
                    + [
                        {
                            "type": "paper_market_evidence",
                            "path": str(market_path),
                            "sha256": market_hash,
                        },
                        {
                            "type": "paper_broker_policy",
                            "path": str(policy_path),
                            "sha256": policy_hash,
                        },
                    ],
                ),
                0,
            )
        fill_price = float(limit) if touched else None
        reason = (
            "realtime_limit_touched_fill_at_limit"
            if realtime_quote and touched
            else "limit_touched_fill_at_limit"
            if touched
            else "limit_not_touched_expired"
        )
    elif price_type == "MKT":
        if realtime_quote:
            raise CliError(
                4,
                "paper_realtime_market_order_unsupported",
                "盤中即時Paper成交不接受MKT推定開盤成交",
            )
        slippage = float(policy["fill_model"]["market"]["adverse_slippage_points"])
        fill_price = prices["open"] + slippage if action == "Buy" else prices["open"] - slippage
        reason = "market_at_open_with_adverse_slippage"
    else:
        raise CliError(4, "paper_price_type_unsupported", "Paper Broker 不支援此價格類型")
    state = "filled" if fill_price is not None else "expired"
    event_type = "paper-filled" if state == "filled" else "paper-expired"
    paper_status = {
        "paper": True,
        "production_accessed": False,
        "model_policy_id": policy.get("policy_id"),
        "model_policy_version": policy.get("version"),
        "market_date": market_date,
        "market_evidence_path": str(market_path),
        "market_evidence_sha256": market_hash,
        "reason": reason,
        "deal_quantity": order.get("quantity") if state == "filled" else 0,
        "fill_price": fill_price,
    }
    if args.dry_run:
        return (
            make_envelope(
                "paper-settle",
                data={
                    "client_order_id": args.client_order_id,
                    "current_state": current_state,
                    "would_state": state,
                    "would_fill_price": fill_price,
                    "dry_run": True,
                    "event_appended": False,
                    "production_accessed": False,
                },
                evidence=evidence
                + [
                    {"type": "paper_market_evidence", "path": str(market_path), "sha256": market_hash},
                    {"type": "paper_broker_policy", "path": str(policy_path), "sha256": policy_hash},
                ],
            ),
            0,
        )
    execution_dir, _ = execution_paths(args.context, args.client_order_id)
    event_path, event_hash = append_execution_event(
        execution_dir,
        request_hash,
        events,
        hashes,
        event_type=event_type,
        state=state,
        broker_status=paper_status,
        evidence=[
            {"type": "paper_market_evidence", "path": str(market_path), "sha256": market_hash},
            {"type": "paper_broker_policy", "path": str(policy_path), "sha256": policy_hash},
        ],
    )
    return (
        make_envelope(
            "paper-settle",
            data={
                "client_order_id": args.client_order_id,
                "state": state,
                "fill_price": fill_price,
                "filled_quantity": paper_status["deal_quantity"],
                "model_policy_version": policy.get("version"),
                "event": str(event_path),
                "event_sha256": event_hash,
                "paper": True,
                "production_accessed": False,
            },
            evidence=evidence
            + [
                {"type": "paper_market_evidence", "path": str(market_path), "sha256": market_hash},
                {"type": "paper_broker_policy", "path": str(policy_path), "sha256": policy_hash},
            ],
        ),
        0,
    )


def command_paper_monitor_stops(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    context_data, evidence = validate_context(args.context, required=True)
    if context_data.get("mode") != "paper":
        raise CliError(2, "paper_context_required", "Paper 停損監控只接受 mode: paper")
    execution_root = workspace_path_from_context(args.context) / "broker" / "executions"
    candidate_positions: list[tuple[Path, dict[str, str], dict, list[dict], list[str]]] = []
    configured_products = {
        str(item).upper()
        for item in context_data.get("products", [])
        if isinstance(item, str) and item
    }
    if not configured_products and isinstance(context_data.get("product"), str):
        configured_products.add(str(context_data["product"]).upper())
    if execution_root.is_dir():
        for directory in sorted(path for path in execution_root.iterdir() if path.is_dir()):
            request, request_hash, events, hashes = load_execution_chain(
                args.context,
                directory.name,
            )
            order = request.get("order")
            if (
                request.get("mode") != "paper"
                or request.get("task_id") != context_data.get("task_id")
                or not isinstance(order, dict)
                or (
                    bool(configured_products)
                    and str(order.get("product", "")).upper()
                    not in configured_products
                )
                or order.get("position_effect") != "Open"
                or events[-1].get("state") != "filled"
            ):
                continue
            candidate_positions.append((directory, request_hash, request, events, hashes))
    if not candidate_positions:
        product = next(iter(configured_products), None)
        return (
            make_envelope(
                "paper-monitor-stops",
                data={
                    "product": product,
                    "market_date": None,
                    "inspected_open_positions": 0,
                    "triggered_count": 0,
                    "triggered": [],
                    "market_evidence_required": False,
                    "reason": "verified_zero_open_paper_positions",
                    "dry_run": args.dry_run,
                    "paper": True,
                    "production_accessed": False,
                },
                evidence=evidence,
                warnings=["已驗證零開放 Paper 部位；停損監控不需要讀取或驗證即時報價"],
            ),
            0,
        )
    market, market_path, market_hash, prices = load_paper_market_evidence(
        args.context,
        args.market_evidence,
        allow_realtime=True,
    )
    product, market_date, _ = paper_market_identity(market)
    policy, policy_path, policy_hash = load_paper_policy(product, context_data)
    inspected = 0
    triggered: list[dict[str, Any]] = []
    for directory, request_hash, request, events, hashes in candidate_positions:
        order = request["order"]
        if str(order.get("product", "")).upper() != product:
            continue
        stop_price = order.get("protective_stop_price")
        if not isinstance(stop_price, (int, float)) or isinstance(stop_price, bool):
            raise CliError(7, "paper_protective_stop_missing", "Paper 開倉缺少已核准的保護性停損")
        inspected += 1
        action = order.get("action")
        touched = (
            prices["low"] <= float(stop_price)
            if action == "Buy"
            else prices["high"] >= float(stop_price)
        )
        if not touched:
            continue
        fill_price = (
            min(float(stop_price), prices["open"])
            if action == "Buy"
            else max(float(stop_price), prices["open"])
        )
        status = {
            "paper": True,
            "production_accessed": False,
            "model_policy_id": policy.get("policy_id"),
            "model_policy_version": policy.get("version"),
            "market_date": market_date,
            "market_evidence_path": str(market_path),
            "market_evidence_sha256": market_hash,
            "reason": "protective_stop_touched_conservative_gap_fill",
            "deal_quantity": order.get("quantity"),
            "fill_price": fill_price,
            "protective_stop_price": float(stop_price),
            "close_action": "Sell" if action == "Buy" else "Buy",
            "position_effect": "Close",
        }
        item = {
            "client_order_id": directory.name,
            "contract": order.get("contract"),
            "protective_stop_price": float(stop_price),
            "fill_price": fill_price,
            "dry_run": args.dry_run,
        }
        if not args.dry_run:
            event_path, event_hash = append_execution_event(
                directory,
                request_hash,
                events,
                hashes,
                event_type="paper-protective-stop-filled",
                state="protective_stop_filled",
                broker_status=status,
                evidence=[
                    {
                        "type": "paper_market_evidence",
                        "path": str(market_path),
                        "sha256": market_hash,
                    },
                    {
                        "type": "paper_broker_policy",
                        "path": str(policy_path),
                        "sha256": policy_hash,
                    },
                ],
            )
            item.update({"event": str(event_path), "event_sha256": event_hash})
        triggered.append(item)
    return (
        make_envelope(
            "paper-monitor-stops",
            data={
                "product": product,
                "market_date": market_date,
                "inspected_open_positions": inspected,
                "triggered_count": len(triggered),
                "triggered": triggered,
                "dry_run": args.dry_run,
                "paper": True,
                "production_accessed": False,
            },
            evidence=evidence
            + [
                {
                    "type": "paper_market_evidence",
                    "path": str(market_path),
                    "sha256": market_hash,
                },
                {
                    "type": "paper_broker_policy",
                    "path": str(policy_path),
                    "sha256": policy_hash,
                },
            ],
            warnings=[
                "日線同時觸及進場與停損時採保守假設：先成交開倉再停損；跳空以開盤與停損中較不利價格成交"
            ],
        ),
        0,
    )


def command_paper_risk_exit(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    context_data, evidence = validate_context(args.context, required=True)
    if context_data.get("mode") != "paper":
        raise CliError(2, "paper_context_required", "Paper風險退出只接受mode: paper")
    workspace = workspace_path_from_context(args.context)
    decision_path = path_within(
        workspace / "risk" / "decisions",
        args.decision,
        label="Risk Monitor Decision",
        suffix=".json",
    )
    decision, decision_hash = load_json_artifact(
        decision_path,
        "Risk Monitor Decision",
    )
    decision_checks = decision.get("checks")
    decision_checks = decision_checks if isinstance(decision_checks, list) else []
    if (
        decision.get("decision") != "rejected"
        or decision.get("overridable") is not False
        or decision.get("task_id") != context_data.get("task_id")
        or not decision_checks
        or not any(
            isinstance(item, dict) and item.get("status") == "failed"
            for item in decision_checks
        )
    ):
        raise CliError(
            5,
            "paper_risk_exit_not_authorized",
            "只有同一任務不可覆寫的Risk Monitor拒絕可觸發Paper退出",
        )
    decision_evidence = decision.get("evidence")
    decision_evidence = (
        decision_evidence if isinstance(decision_evidence, list) else []
    )
    evidence_types = {
        item.get("type")
        for item in decision_evidence
        if isinstance(item, dict)
    }
    if not {
        "task_context",
        "positions_snapshot",
        "risk_policy",
    }.issubset(evidence_types):
        raise CliError(
            7,
            "risk_decision_evidence_invalid",
            "Risk Monitor拒絕缺少Context、Snapshot或Policy證據",
        )
    try:
        decision_created_at = datetime.fromisoformat(str(decision.get("created_at")))
    except ValueError as exc:
        raise CliError(4, "risk_decision_timestamp_invalid", "Risk Decision時間無效") from exc
    if decision_created_at.tzinfo is None:
        raise CliError(4, "risk_decision_timestamp_invalid", "Risk Decision時間必須含時區")
    maximum_age = context_data.get("risk", {}).get("max_snapshot_age_minutes")
    decision_age = (
        datetime.now(TAIPEI) - decision_created_at.astimezone(TAIPEI)
    ).total_seconds() / 60
    if (
        not isinstance(maximum_age, (int, float))
        or isinstance(maximum_age, bool)
        or decision_age < -1
        or decision_age > float(maximum_age)
    ):
        raise CliError(5, "paper_risk_exit_decision_stale", "Risk Monitor拒絕已過期")
    for item in decision_evidence:
        if not isinstance(item, dict):
            raise CliError(7, "risk_decision_evidence_invalid", "Risk Decision證據格式無效")
        source_path = Path(str(item.get("path", "")))
        if not source_path.is_absolute():
            source_path = workspace.parent / source_path
        source_path = source_path.resolve()
        try:
            source_path.relative_to(workspace.parent.resolve())
        except ValueError as exc:
            raise CliError(7, "risk_decision_evidence_invalid", "Risk Decision證據不在Repository") from exc
        if (
            not source_path.is_file()
            or hashlib.sha256(source_path.read_bytes()).hexdigest()
            != item.get("sha256")
        ):
            raise CliError(7, "risk_decision_evidence_mismatch", "Risk Decision證據雜湊不符")
    market, market_path, market_hash, prices = load_paper_market_evidence(
        args.context,
        args.market_evidence,
        allow_realtime=True,
    )
    product, market_date, _ = paper_market_identity(market)
    policy, policy_path, policy_hash = load_paper_policy(product, context_data)
    execution_root = workspace / "broker" / "executions"
    inspected = 0
    already_flat = 0
    exited: list[dict[str, Any]] = []
    if execution_root.is_dir():
        for directory in sorted(path for path in execution_root.iterdir() if path.is_dir()):
            request, request_hash, events, hashes = load_execution_chain(
                args.context,
                directory.name,
            )
            order = request.get("order")
            if (
                request.get("mode") != "paper"
                or request.get("task_id") != context_data.get("task_id")
                or not isinstance(order, dict)
                or str(order.get("product", "")).upper() != product
                or order.get("position_effect") != "Open"
            ):
                continue
            current_state = events[-1].get("state")
            if current_state in {
                "protective_stop_filled",
                "end_of_day_flattened",
                "end_of_session_flattened",
                "risk_exit_filled",
            }:
                already_flat += 1
                continue
            if current_state != "filled":
                continue
            inspected += 1
            load_paper_market_evidence(
                args.context,
                args.market_evidence,
                order,
                allow_realtime=True,
            )
            action = order.get("action")
            status = {
                "paper": True,
                "production_accessed": False,
                "model_policy_id": policy.get("policy_id"),
                "model_policy_version": policy.get("version"),
                "market_date": market_date,
                "market_evidence_path": str(market_path),
                "market_evidence_sha256": market_hash,
                "risk_decision_path": str(decision_path),
                "risk_decision_sha256": decision_hash,
                "reason": "risk_monitor_rejected_controlled_exit",
                "deal_quantity": order.get("quantity"),
                "fill_price": prices["close"],
                "close_action": "Sell" if action == "Buy" else "Buy",
                "position_effect": "Close",
            }
            result = {
                "client_order_id": directory.name,
                "contract": order.get("contract"),
                "fill_price": prices["close"],
                "dry_run": args.dry_run,
            }
            if not args.dry_run:
                event_path, event_hash = append_execution_event(
                    directory,
                    request_hash,
                    events,
                    hashes,
                    event_type="paper-risk-exit-filled",
                    state="risk_exit_filled",
                    broker_status=status,
                    evidence=[
                        {
                            "type": "paper_market_evidence",
                            "path": str(market_path),
                            "sha256": market_hash,
                        },
                        {
                            "type": "risk_monitor_decision",
                            "path": str(decision_path),
                            "sha256": decision_hash,
                        },
                        {
                            "type": "paper_broker_policy",
                            "path": str(policy_path),
                            "sha256": policy_hash,
                        },
                    ],
                )
                result.update({"event": str(event_path), "event_sha256": event_hash})
            exited.append(result)
    return (
        make_envelope(
            "paper-risk-exit",
            data={
                "product": product,
                "market_date": market_date,
                "risk_decision": decision.get("decision_id"),
                "inspected_open_positions": inspected,
                "exited_count": len(exited),
                "already_flat_count": already_flat,
                "exited": exited,
                "dry_run": args.dry_run,
                "paper": True,
                "production_accessed": False,
            },
            evidence=evidence
            + [
                {
                    "type": "paper_market_evidence",
                    "path": str(market_path),
                    "sha256": market_hash,
                },
                {
                    "type": "risk_monitor_decision",
                    "path": str(decision_path),
                    "sha256": decision_hash,
                },
                {
                    "type": "paper_broker_policy",
                    "path": str(policy_path),
                    "sha256": policy_hash,
                },
            ],
            warnings=["此命令只依Risk Tool拒絕降低既有Paper風險，不可新增或反轉部位"],
        ),
        0,
    )


def command_paper_close_eod(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    context_data, evidence = validate_context(args.context, required=True)
    if context_data.get("mode") != "paper":
        raise CliError(2, "paper_context_required", "Paper 收盤歸零只接受 mode: paper")
    strategy = (
        context_data.get("strategy")
        if isinstance(context_data.get("strategy"), dict)
        else {}
    )
    session = paper_session_from_context(context_data)
    close_command = getattr(args, "command_label", "paper-close-eod")
    flat_required = (
        strategy.get("end_of_day_flat_required") is True
        if session == "day"
        else strategy.get("end_of_session_flat_required") is True
    )
    if not flat_required:
        raise CliError(
            5,
            "paper_end_of_day_flat_not_authorized",
            "Paper Context 未明定日盤收盤後強制歸零",
        )
    if session == "night" and close_command != "paper-close-session":
        raise CliError(
            5,
            "paper_night_close_command_required",
            "夜盤必須使用paper-close-session，不得以paper-close-eod冒充",
        )
    market, market_path, market_hash, prices = load_paper_market_evidence(
        args.context,
        args.market_evidence,
        allow_realtime=True,
    )
    product, market_date, _ = paper_market_identity(market)
    policy, policy_path, policy_hash = load_paper_policy(product, context_data)
    execution_root = workspace_path_from_context(args.context) / "broker" / "executions"
    inspected = 0
    already_flat = 0
    flattened: list[dict[str, Any]] = []
    if execution_root.is_dir():
        for directory in sorted(path for path in execution_root.iterdir() if path.is_dir()):
            request, request_hash, events, hashes = load_execution_chain(
                args.context,
                directory.name,
            )
            order = request.get("order")
            if (
                request.get("mode") != "paper"
                or request.get("task_id") != context_data.get("task_id")
                or not isinstance(order, dict)
                or str(order.get("product", "")).upper() != product
                or order.get("position_effect") != "Open"
            ):
                continue
            current_state = events[-1].get("state")
            if current_state in {
                "protective_stop_filled",
                "end_of_day_flattened",
                "end_of_session_flattened",
            }:
                already_flat += 1
                continue
            if current_state != "filled":
                continue
            inspected += 1
            load_paper_market_evidence(
                args.context,
                args.market_evidence,
                order,
                allow_realtime=True,
            )
            fill_status = events[-1].get("broker_status")
            if (
                not isinstance(fill_status, dict)
                or fill_status.get("paper") is not True
                or fill_status.get("market_date") != market_date
            ):
                raise CliError(
                    7,
                    "paper_end_of_day_market_date_mismatch",
                    "Paper 開倉與收盤歸零必須屬於同一完整日盤",
                )
            stop_price = order.get("protective_stop_price")
            if not isinstance(stop_price, (int, float)) or isinstance(stop_price, bool):
                raise CliError(
                    7,
                    "paper_protective_stop_missing",
                    "Paper 開倉缺少已核准的保護性停損",
                )
            action = order.get("action")
            stop_touched = (
                prices["low"] <= float(stop_price)
                if action == "Buy"
                else prices["high"] >= float(stop_price)
            )
            if stop_touched:
                raise CliError(
                    5,
                    "paper_stop_monitor_required",
                    "行情已觸及保護停損，必須先執行 paper-monitor-stops",
                )
            status = {
                "paper": True,
                "production_accessed": False,
                "model_policy_id": policy.get("policy_id"),
                "model_policy_version": policy.get("version"),
                "market_date": market_date,
                "market_evidence_path": str(market_path),
                "market_evidence_sha256": market_hash,
                "reason": (
                    "mandatory_night_session_flat_at_0500"
                    if session == "night"
                    else "mandatory_end_of_day_flat_at_session_close"
                ),
                "deal_quantity": order.get("quantity"),
                "fill_price": prices["close"],
                "close_action": "Sell" if action == "Buy" else "Buy",
                "position_effect": "Close",
            }
            item = {
                "client_order_id": directory.name,
                "contract": order.get("contract"),
                "fill_price": prices["close"],
                "dry_run": args.dry_run,
            }
            if not args.dry_run:
                event_path, event_hash = append_execution_event(
                    directory,
                    request_hash,
                    events,
                    hashes,
                    event_type=(
                        "paper-night-session-flat-filled"
                        if session == "night"
                        else "paper-end-of-day-flat-filled"
                    ),
                    state=(
                        "end_of_session_flattened"
                        if session == "night"
                        else "end_of_day_flattened"
                    ),
                    broker_status=status,
                    evidence=[
                        {
                            "type": "paper_market_evidence",
                            "path": str(market_path),
                            "sha256": market_hash,
                        },
                        {
                            "type": "paper_broker_policy",
                            "path": str(policy_path),
                            "sha256": policy_hash,
                        },
                    ],
                )
                item.update({"event": str(event_path), "event_sha256": event_hash})
            flattened.append(item)
    return (
        make_envelope(
            close_command,
            data={
                "product": product,
                "session": session,
                "market_date": market_date,
                "inspected_open_positions": inspected,
                "flattened_count": len(flattened),
                "already_flat_count": already_flat,
                "flattened": flattened,
                "dry_run": args.dry_run,
                "paper": True,
                "production_accessed": False,
            },
            evidence=evidence
            + [
                {
                    "type": "paper_market_evidence",
                    "path": str(market_path),
                    "sha256": market_hash,
                },
                {
                    "type": "paper_broker_policy",
                    "path": str(policy_path),
                    "sha256": policy_hash,
                },
            ],
        ),
        0,
    )


def command_paper_snapshot(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    context_data, evidence = validate_context(args.context, required=True)
    if context_data.get("mode") != "paper":
        raise CliError(2, "paper_context_required", "Paper Snapshot 只接受 mode: paper")
    account = context_data.get("paper_account")
    initial_equity = account.get("initial_equity") if isinstance(account, dict) else None
    if (
        not isinstance(initial_equity, (int, float))
        or isinstance(initial_equity, bool)
        or not 100000 <= float(initial_equity) <= 100000000
    ):
        raise CliError(
            5,
            "paper_initial_equity_not_approved",
            "Paper Context 必須明確設定 100,000 至 100,000,000 TWD 初始權益",
        )
    output_path = risk_snapshot_output_path(args.context, args.output)
    market, market_path, market_hash, prices = load_paper_market_evidence(
        args.context,
        args.market_evidence,
        allow_realtime=True,
    )
    product, market_date, front = paper_market_identity(market)
    policy, policy_path, policy_hash = load_paper_policy(product, context_data)
    multiplier = float(policy["accounting"]["contract_multiplier"][product])
    fee_per_side = float(policy["accounting"]["fee_twd_per_contract_side"][product])
    positions: dict[str, dict[str, Any]] = {}
    realized_gross = 0.0
    daily_realized_gross = 0.0
    total_fees = 0.0
    daily_fees = 0.0
    reserved_margin = 0.0
    filled_events: list[dict[str, Any]] = []
    execution_root = workspace_path_from_context(args.context) / "broker" / "executions"
    if execution_root.is_dir():
        for directory in sorted(path for path in execution_root.iterdir() if path.is_dir()):
            try:
                request, request_hash, events, hashes = load_execution_chain(
                    args.context,
                    directory.name,
                )
            except CliError:
                raise
            if (
                request.get("mode") != "paper"
                or request.get("task_id") != context_data.get("task_id")
            ):
                continue
            request_order = request.get("order")
            if (
                not isinstance(request_order, dict)
                or str(request_order.get("product", "")).upper() != product
            ):
                continue
            for event_path, event, event_hash in zip(
                execution_event_files(directory),
                events,
                hashes,
            ):
                if event.get("state") not in (
                    "filled",
                    "protective_stop_filled",
                    "end_of_day_flattened",
                    "end_of_session_flattened",
                    "risk_exit_filled",
                ):
                    continue
                status = event.get("broker_status")
                if not isinstance(status, dict) or status.get("paper") is not True:
                    raise CliError(7, "paper_fill_event_invalid", "Paper Fill Event 格式無效")
                source_path = Path(str(status.get("market_evidence_path", "")))
                expected_source_hash = status.get("market_evidence_sha256")
                if (
                    not source_path.is_file()
                    or hashlib.sha256(source_path.read_bytes()).hexdigest() != expected_source_hash
                ):
                    raise CliError(7, "paper_fill_evidence_mismatch", "Paper Fill 行情證據無法驗證")
                filled_events.append(
                    {
                        "created_at": event.get("created_at"),
                        "request": request,
                        "request_sha256": request_hash,
                        "event_path": event_path,
                        "event_sha256": event_hash,
                        "state": event.get("state"),
                        "status": status,
                    }
                )
    filled_events.sort(key=lambda item: str(item["created_at"]))
    for item in filled_events:
        request = item["request"]
        order = dict(request["order"])
        if item["state"] in (
            "protective_stop_filled",
            "end_of_day_flattened",
            "end_of_session_flattened",
            "risk_exit_filled",
        ):
            order["action"] = item["status"].get("close_action")
            order["position_effect"] = "Close"
            order["estimated_margin"] = 0
        contract = str(order["contract"])
        quantity = int(item["status"]["deal_quantity"])
        fill_price = float(item["status"]["fill_price"])
        signed = quantity if order["action"] == "Buy" else -quantity
        total_fees += fee_per_side * quantity
        event_market_date = str(item["status"].get("market_date", ""))
        if event_market_date == market_date:
            daily_fees += fee_per_side * quantity
        current = positions.get(
            contract,
            {
                "contract": contract,
                "signed_quantity": 0,
                "average_price": 0.0,
                "reserved_margin": 0.0,
            },
        )
        current_signed = int(current["signed_quantity"])
        if order.get("position_effect") == "Open":
            if current_signed and (current_signed > 0) != (signed > 0):
                raise CliError(7, "paper_position_effect_invalid", "Paper 反向部位必須先 Close")
            new_abs = abs(current_signed) + quantity
            current["average_price"] = (
                abs(current_signed) * float(current["average_price"]) + quantity * fill_price
            ) / new_abs
            current["signed_quantity"] = current_signed + signed
            margin = float(order.get("estimated_margin") or 0)
            current["reserved_margin"] += margin
            reserved_margin += margin
        elif order.get("position_effect") == "Close":
            if not current_signed or (current_signed > 0) == (signed > 0) or quantity > abs(current_signed):
                raise CliError(7, "paper_close_invalid", "Paper Close 與既有部位不符")
            direction = 1 if current_signed > 0 else -1
            realized_delta = (
                fill_price - float(current["average_price"])
            ) * direction * multiplier * quantity
            realized_gross += realized_delta
            if event_market_date == market_date:
                daily_realized_gross += realized_delta
            released = float(current["reserved_margin"]) * quantity / abs(current_signed)
            current["reserved_margin"] -= released
            reserved_margin -= released
            current["signed_quantity"] = current_signed + signed
        else:
            raise CliError(7, "paper_position_effect_invalid", "Paper Position Effect 無效")
        if current["signed_quantity"] == 0:
            positions.pop(contract, None)
        else:
            positions[contract] = current
    mark_price = prices["settlement_price"] if prices["settlement_price"] > 0 else prices["close"]
    unrealized = 0.0
    public_positions = []
    for contract, current in sorted(positions.items()):
        alias = "TXFR1" if product == "TX" else "TMFR1"
        explicit_pattern = (
            rf"{product}F(\d{{6}})" if product == "TX" else rf"{product}(\d{{6}})"
        )
        explicit = re.fullmatch(explicit_pattern, contract.upper())
        market_observation = (
            market.get("data", {}).get("observation", {})
            if market.get("command") == "quote"
            else {}
        )
        vendor_contract = str(market_observation.get("contract", "")).upper()
        canonical_contract = str(
            market_observation.get("canonical_contract", "")
        ).upper()
        if market.get("command") == "quote":
            contract_matches = contract.upper() in {
                vendor_contract,
                canonical_contract,
            }
        else:
            contract_matches = contract.upper() == alias or (
                explicit is not None and explicit.group(1) == front
            )
        if not contract_matches:
            raise CliError(4, "paper_mark_contract_mismatch", "Paper Snapshot 缺少持倉契約行情")
        signed_quantity = int(current["signed_quantity"])
        pnl = (
            mark_price - float(current["average_price"])
        ) * (1 if signed_quantity > 0 else -1) * multiplier * abs(signed_quantity)
        unrealized += pnl
        public_positions.append(
            {
                "contract": contract,
                "direction": "Buy" if signed_quantity > 0 else "Sell",
                "quantity": abs(signed_quantity),
                "average_price": current["average_price"],
                "mark_price": mark_price,
                "unrealized_pnl": pnl,
                "reserved_margin": current["reserved_margin"],
            }
        )
    realized_net = realized_gross - total_fees
    daily_realized_net = daily_realized_gross - daily_fees
    equity = float(initial_equity) + realized_net + unrealized
    prior_high_water = float(initial_equity)
    for prior_path in sorted(output_path.parent.glob("*.json")):
        try:
            prior = json.loads(prior_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        if (
            isinstance(prior, dict)
            and prior.get("source_tool") == "broker"
            and prior.get("paper") is True
            and prior.get("task_id") == context_data.get("task_id")
            and str(prior.get("product", "")).upper() == product
        ):
            candidate_high_water = prior.get("account_high_water_mark")
            if isinstance(candidate_high_water, (int, float)) and not isinstance(
                candidate_high_water, bool
            ):
                prior_high_water = max(prior_high_water, float(candidate_high_water))
    high_water = max(prior_high_water, equity)
    drawdown_twd = high_water - equity
    drawdown_ratio = drawdown_twd / high_water if high_water > 0 else 1.0
    active_stops = ["paper_equity_depleted"] if equity <= 0 else []
    snapshot = {
        "schema_version": 1,
        "snapshot_id": "broker-paper-snapshot-" + hashlib.sha256(
            json.dumps(
                {
                    "task_id": context_data.get("task_id"),
                    "market_sha256": market_hash,
                    "event_sha256": [item["event_sha256"] for item in filled_events],
                    "policy_sha256": policy_hash,
                },
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()[:20],
        "source_tool": "broker",
        "verified": True,
        "environment": "paper",
        "paper": True,
        "simulation": False,
        "production_accessed": False,
        "test_fixture": False,
        "task_id": context_data.get("task_id"),
        "product": product,
        "as_of": now_iso(),
        "market_date": market_date,
        "initial_equity": float(initial_equity),
        "equity": equity,
        "account_high_water_mark": high_water,
        "peak_to_trough_drawdown_twd": drawdown_twd,
        "peak_to_trough_drawdown_ratio": drawdown_ratio,
        "available_margin": equity - reserved_margin,
        "reserved_margin": reserved_margin,
        "current_total_contracts": sum(item["quantity"] for item in public_positions),
        "position_count": len(public_positions),
        "daily_realized_pnl": daily_realized_net,
        "daily_unrealized_pnl": unrealized,
        "cumulative_fees": total_fees,
        "active_stop_conditions": active_stops,
        "positions": public_positions,
        "paper_policy_id": policy.get("policy_id"),
        "paper_policy_version": policy.get("version"),
        "identifiers_redacted": True,
        "evidence": [
            {"type": "paper_market_evidence", "path": str(market_path), "sha256": market_hash},
            {"type": "paper_broker_policy", "path": str(policy_path), "sha256": policy_hash},
            *[
                {
                    "type": "paper_fill_event",
                    "path": str(item["event_path"]),
                    "sha256": item["event_sha256"],
                }
                for item in filled_events
            ],
        ],
    }
    if args.dry_run:
        artifact_hash = None
    else:
        artifact_hash = write_json_artifact(output_path, snapshot)
    return (
        make_envelope(
            "paper-snapshot",
            data={
                "dry_run": args.dry_run,
                "artifact": None if args.dry_run else str(output_path),
                "sha256": artifact_hash,
                "snapshot_id": snapshot["snapshot_id"],
                "market_date": snapshot["market_date"],
                "equity": snapshot["equity"],
                "available_margin": snapshot["available_margin"],
                "current_total_contracts": snapshot["current_total_contracts"],
                "position_count": snapshot["position_count"],
                "paper": True,
                "production_accessed": False,
            },
            evidence=evidence + snapshot["evidence"],
            warnings=["Paper 帳務是版本化模擬結果，不是券商或 Live 成交證據"],
        ),
        0,
    )


def command_paper_aggregate_snapshots(
    args: argparse.Namespace,
) -> tuple[dict[str, Any], int]:
    context_data, evidence = validate_context(args.context, required=True)
    if context_data.get("mode") != "paper":
        raise CliError(
            2,
            "paper_context_required",
            "Paper彙總Snapshot只接受mode: paper",
        )
    account = (
        context_data.get("paper_account")
        if isinstance(context_data.get("paper_account"), dict)
        else {}
    )
    initial_equity = account.get("initial_equity")
    aggregate_task_ids = account.get("aggregate_task_ids")
    if (
        not isinstance(initial_equity, (int, float))
        or isinstance(initial_equity, bool)
        or not isinstance(aggregate_task_ids, list)
        or len(aggregate_task_ids) < 2
        or len(set(str(item) for item in aggregate_task_ids))
        != len(aggregate_task_ids)
        or context_data.get("task_id") not in aggregate_task_ids
    ):
        raise CliError(
            5,
            "paper_account_aggregation_not_authorized",
            "Paper Context必須明定初始權益與至少兩個不重複的aggregate_task_ids",
        )
    workspace = workspace_path_from_context(args.context)
    loaded: list[tuple[dict[str, Any], Path, str]] = []
    for value in args.snapshot:
        path = path_within(
            workspace,
            value,
            label="Paper Snapshot",
            suffix=".json",
        )
        snapshot, digest = load_json_artifact(path, "Paper Snapshot")
        loaded.append((snapshot, path, digest))
    if len(loaded) != len(aggregate_task_ids):
        raise CliError(
            4,
            "paper_snapshot_set_incomplete",
            "Paper彙總Snapshot數量必須與Context授權的Task數量一致",
        )
    expected_tasks = {str(item) for item in aggregate_task_ids}
    actual_tasks: set[str] = set()
    products: set[str] = set()
    market_dates: set[str] = set()
    positions: list[dict[str, Any]] = []
    active_stops: set[str] = set()
    total_equity_delta = 0.0
    daily_realized = 0.0
    daily_unrealized = 0.0
    reserved_margin = 0.0
    cumulative_fees = 0.0
    for snapshot, _, _ in loaded:
        task_id = str(snapshot.get("task_id", ""))
        product = str(snapshot.get("product", "")).upper()
        current_contracts = snapshot.get("current_total_contracts")
        snapshot_positions = snapshot.get("positions")
        if (
            snapshot.get("source_tool") != "broker"
            or snapshot.get("verified") is not True
            or snapshot.get("paper") is not True
            or snapshot.get("simulation") is not False
            or snapshot.get("production_accessed") is not False
            or snapshot.get("test_fixture") is not False
            or task_id not in expected_tasks
            or task_id in actual_tasks
            or product not in PAPER_POLICY_PATHS
            or not isinstance(snapshot_positions, list)
            or not isinstance(current_contracts, int)
            or current_contracts < 0
            or not isinstance(snapshot.get("equity"), (int, float))
            or isinstance(snapshot.get("equity"), bool)
            or float(snapshot.get("initial_equity", -1)) != float(initial_equity)
        ):
            raise CliError(
                4,
                "paper_snapshot_aggregate_source_invalid",
                "Paper彙總來源必須是同帳戶、完整且不重複的Broker Paper Snapshot",
            )
        if task_id != context_data.get("task_id") and current_contracts != 0:
            raise CliError(
                5,
                "paper_cross_context_exposure_forbidden",
                "非目前Context的Paper部位必須先歸零，才可建立夜盤新風險",
            )
        actual_tasks.add(task_id)
        products.add(product)
        market_dates.add(str(snapshot.get("market_date", "")))
        positions.extend(snapshot_positions)
        active_stops.update(
            str(item) for item in snapshot.get("active_stop_conditions", [])
        )
        total_equity_delta += float(snapshot["equity"]) - float(initial_equity)
        daily_realized += float(snapshot.get("daily_realized_pnl", 0))
        daily_unrealized += float(snapshot.get("daily_unrealized_pnl", 0))
        reserved_margin += float(snapshot.get("reserved_margin", 0))
        cumulative_fees += float(snapshot.get("cumulative_fees", 0))
    if (
        actual_tasks != expected_tasks
        or len(products) != 1
        or len(market_dates) != 1
        or "" in market_dates
    ):
        raise CliError(
            4,
            "paper_snapshot_set_mismatch",
            "Paper彙總來源的Task、商品或交易日不一致",
        )
    product = next(iter(products))
    market_date = next(iter(market_dates))
    equity = float(initial_equity) + total_equity_delta
    output_path = risk_snapshot_output_path(args.context, args.output)
    prior_high_water = float(initial_equity)
    for prior_path in sorted(output_path.parent.glob("*.json")):
        try:
            prior = json.loads(prior_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        if (
            isinstance(prior, dict)
            and prior.get("source_tool") == "broker"
            and prior.get("paper") is True
            and prior.get("account_scope") == "aggregate_tasks"
            and prior.get("task_id") == context_data.get("task_id")
            and str(prior.get("product", "")).upper() == product
        ):
            candidate = prior.get("account_high_water_mark")
            if isinstance(candidate, (int, float)) and not isinstance(
                candidate,
                bool,
            ):
                prior_high_water = max(prior_high_water, float(candidate))
    high_water = max(prior_high_water, equity)
    drawdown_twd = high_water - equity
    current_total_contracts = sum(
        int(item.get("quantity", 0))
        for item in positions
        if isinstance(item, dict)
    )
    snapshot_hashes = [digest for _, _, digest in loaded]
    aggregate = {
        "schema_version": 1,
        "snapshot_id": "broker-paper-aggregate-" + hashlib.sha256(
            json.dumps(
                {
                    "task_id": context_data.get("task_id"),
                    "snapshot_sha256": snapshot_hashes,
                    "market_date": market_date,
                },
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()[:20],
        "source_tool": "broker",
        "verified": True,
        "environment": "paper",
        "paper": True,
        "simulation": False,
        "production_accessed": False,
        "test_fixture": False,
        "task_id": context_data.get("task_id"),
        "account_scope": "aggregate_tasks",
        "contributing_task_ids": sorted(actual_tasks),
        "product": product,
        "as_of": now_iso(),
        "market_date": market_date,
        "initial_equity": float(initial_equity),
        "equity": equity,
        "account_high_water_mark": high_water,
        "peak_to_trough_drawdown_twd": drawdown_twd,
        "peak_to_trough_drawdown_ratio": (
            drawdown_twd / high_water if high_water > 0 else 1.0
        ),
        "available_margin": equity - reserved_margin,
        "reserved_margin": reserved_margin,
        "current_total_contracts": current_total_contracts,
        "position_count": len(positions),
        "daily_realized_pnl": daily_realized,
        "daily_unrealized_pnl": daily_unrealized,
        "cumulative_fees": cumulative_fees,
        "active_stop_conditions": sorted(active_stops),
        "positions": positions,
        "identifiers_redacted": True,
        "evidence": [
            {
                "type": "paper_source_snapshot",
                "path": str(path),
                "sha256": digest,
                "task_id": snapshot.get("task_id"),
            }
            for snapshot, path, digest in loaded
        ],
    }
    artifact_hash = (
        None
        if args.dry_run
        else write_json_artifact(output_path, aggregate)
    )
    return (
        make_envelope(
            "paper-aggregate-snapshots",
            data={
                "dry_run": args.dry_run,
                "artifact": None if args.dry_run else str(output_path),
                "sha256": artifact_hash,
                "snapshot_id": aggregate["snapshot_id"],
                "market_date": market_date,
                "equity": equity,
                "available_margin": aggregate["available_margin"],
                "current_total_contracts": current_total_contracts,
                "contributing_task_ids": aggregate["contributing_task_ids"],
                "paper": True,
                "production_accessed": False,
            },
            evidence=evidence + aggregate["evidence"],
            warnings=[
                "彙總Snapshot只整合已驗證Paper帳務；Risk Tool仍是唯一風險裁決者"
            ],
        ),
        0,
    )


@contextmanager
def snapshot_failure_stage(stage: str) -> Iterator[None]:
    """Annotate failure only; never retry a read or export provider text."""
    started = monotonic_time.monotonic()
    try:
        yield
    except Exception as exc:
        if isinstance(exc, CliError):
            # A more precise inner boundary already classified this failure.
            prior_stage = exc.details.get("failure_stage")
            prior_type = exc.details.get("exception_type")
            if (isinstance(prior_stage, str) and prior_stage in SNAPSHOT_FAILURE_STAGES
                    and isinstance(prior_type, str) and prior_type in SNAPSHOT_EXCEPTION_TYPES):
                raise
            source = exc.__cause__
            if isinstance(source, broker_session_adapter.BrokerSessionError):
                source = source.cause
            exc.details = failure_details(stage, source if source is not None else exc,
                                          (monotonic_time.monotonic() - started) * 1000)
            if exc.exit_code == 6:
                exc.error_code, exc.message = error_identity(exc.details, exc.error_code, exc.message)
            raise
        details = failure_details(stage, exc, (monotonic_time.monotonic() - started) * 1000)
        code, message = error_identity(details, "internal_error", "Broker Tool 發生未預期錯誤")
        raise CliError(6, code, message, details) from exc


def canonical_simulation_position_code(api: Any, code: Any) -> str:
    """Resolve an explicit TMF position through its own verified contract metadata."""
    def invalid() -> None:
        raise CliError(4, "simulation_snapshot_invalid", "模擬持倉契約無法唯一對應交割月份")

    def field(value: Any, name: str) -> Any:
        return plain_value(value.get(name) if isinstance(value, dict) else getattr(value, name, None))

    if not isinstance(code, str):
        invalid()
    if re.fullmatch(r"TMF[0-9]{6}", code):
        try:
            datetime.strptime(code[3:], "%Y%m")
        except ValueError:
            invalid()
        return code
    if not re.fullmatch(r"TMF[A-L][0-9]", code):
        invalid()
    contracts = getattr(api, "contracts", None)
    query = getattr(contracts, "get", None)
    try:
        if callable(query):
            contract = query(code)
        else:
            futures = api.Contracts.Futures
            try:
                contract = futures[code]
            except (KeyError, AttributeError, TypeError):
                contract = futures.TMF[code]
        if contract is None or field(contract, "code") != code:
            invalid()
        info = contract
        month = field(info, "delivery_month")
        if not isinstance(month, str) or not re.fullmatch(r"[0-9]{6}", month):
            query_info = getattr(contracts, "info", None)
            if not callable(query_info):
                invalid()
            info = query_info(contract)
            month = field(info, "delivery_month")
        if info is None or field(info, "code") != code or not isinstance(month, str) or not re.fullmatch(r"[0-9]{6}", month):
            invalid()
        delivery = datetime.strptime(month, "%Y%m")
        canonical = "TMF" + month
        if code[3] != "ABCDEFGHIJKL"[delivery.month - 1] or code[4] != month[3]:
            invalid()
        # Shioaji 1.7 metadata may omit legacy category/symbol fields. When
        # present they must agree; the exact code + verified month is mandatory.
        for value in (contract, info):
            if field(value, "category") not in (None, "", "TMF") or field(value, "security_type") not in (None, "", "FUT") or field(value, "exchange") not in (None, "", "TAIFEX"):
                invalid()
            if field(value, "symbol") not in (None, "", canonical):
                invalid()
        return canonical
    except CliError:
        raise
    except Exception as exc:
        raise CliError(4, "simulation_snapshot_invalid", "模擬持倉契約查詢失敗") from exc


def command_simulation_snapshot(
    args: argparse.Namespace,
    *, session_provider=None,
) -> tuple[dict[str, Any], int]:
    with snapshot_failure_stage("context"):
        context_path = Path(args.context).resolve()
        try:
            context_bytes = context_path.read_bytes()
        except OSError as exc:
            raise CliError(2, "invalid_context", "無法讀取任務 Context") from exc
        context_data, evidence = validate_context(args.context, required=True)
        require_simulation_context(context_data)
        if context_data.get("status") != "active" or context_path.read_bytes() != context_bytes:
            raise CliError(4, "invalid_context", "Simulation Snapshot requires a stable active Context")
        output_path = risk_snapshot_output_path(args.context, args.output)
    if args.dry_run:
        return (
            make_envelope(
                "simulation-snapshot",
                data={
                    "context_mode": "simulation",
                    "dry_run": True,
                    "side_effect": False,
                    "login_performed": False,
                    "artifact": str(output_path),
                    "production_accessed": False,
                },
                evidence=evidence,
            ),
            0,
        )
    order_check = {}
    with snapshot_failure_stage("session_login"), (session_provider or simulation_session)(fetch_contract=True) as (api, _, accounts, version):
        with snapshot_failure_stage("account"):
            account = default_futures_account(api, accounts)
        if getattr(args, "check_orders", False):
            # Refresh before reading; status is scoped to the simulation futures
            # account. No account identifiers or raw Trade objects are exported.
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                with snapshot_failure_stage("orders_refresh"):
                    api.update_status(account=account, timeout=5000)
                with snapshot_failure_stage("orders_read"):
                    trades = list(api.list_trades() or [])
            with snapshot_failure_stage("orders_normalize"):
                trades = futures_trades(trades)
                statuses = [str(simulation_order_status(trade).get("status") or "").replace("_", "").lower() for trade in trades]
                terminal = {"filled", "cancelled", "canceled", "failed", "rejected"}
                order_check = {
                    "orders_verified": True,
                    "order_count": len(statuses),
                    "active_order_count": sum(value in ACTIVE_ORDER_STATUSES for value in statuses),
                    "unknown_order_count": sum(value not in ACTIVE_ORDER_STATUSES | terminal for value in statuses),
                }
        # Read positions after refreshing orders so a just-filled order cannot
        # be paired with the earlier flat snapshot during recovery.
        with snapshot_failure_stage("margin"):
            margin = api.margin(account=account, timeout=5000)
        with snapshot_failure_stage("positions_read"):
            raw_positions = list(api.list_positions(account=account, timeout=5000) or [])
        with snapshot_failure_stage("positions_normalize"):
            positions = [
                {field: plain_value(getattr(position, field, None)) for field in POSITION_FIELDS}
                for position in raw_positions
            ]
            for position in positions:
                position["code"] = canonical_simulation_position_code(api, position["code"])
    with snapshot_failure_stage("snapshot_build"):
        snapshot = {
            "schema_version": 1,
            "snapshot_id": f"broker-sim-snapshot-{uuid.uuid4().hex[:20]}",
            "source_tool": "broker",
            "verified": True,
            "environment": "simulation",
            "simulation": True,
            "production_accessed": False,
            "test_fixture": False,
            "as_of": now_iso(),
            "available_margin": numeric_or_zero(
                getattr(margin, "available_margin", None)
            ),
            "equity": numeric_or_zero(getattr(margin, "equity", None)),
            "equity_amount": numeric_or_zero(getattr(margin, "equity_amount", None)),
            "current_total_contracts": int(
                sum(
                    abs(numeric_or_zero(getattr(position, "quantity", None)))
                    for position in raw_positions
                )
            ),
            "position_count": len(raw_positions),
            "daily_realized_pnl": numeric_or_zero(
                getattr(margin, "future_settle_profitloss", None)
            ),
            "daily_unrealized_pnl": float(
                sum(
                    numeric_or_zero(getattr(position, "pnl", None))
                    for position in raw_positions
                )
            ),
            "active_stop_conditions": [],
            "positions": positions,
            "shioaji_version": version,
            "identifiers_redacted": True,
            **order_check,
        }
    with snapshot_failure_stage("artifact_write"):
        if context_path.read_bytes() != context_bytes:
            raise CliError(4, "invalid_context", "Simulation Snapshot Context changed during the read")
        digest = write_json_artifact(output_path, snapshot)
    return (
        make_envelope(
            "simulation-snapshot",
            data={
                "context_mode": "simulation",
                "dry_run": False,
                "artifact": str(output_path),
                "sha256": digest,
                "snapshot_id": snapshot["snapshot_id"],
                "as_of": snapshot["as_of"],
                "available_margin": snapshot["available_margin"],
                "equity": snapshot["equity"],
                "equity_amount": snapshot["equity_amount"],
                "current_total_contracts": snapshot["current_total_contracts"],
                "position_count": snapshot["position_count"],
                "simulation": True,
                "production_accessed": False,
                "identifiers_redacted": True,
                **order_check,
            },
            evidence=evidence
            + [
                {
                    "type": "broker_snapshot",
                    "path": str(output_path),
                    "sha256": digest,
                }
            ],
        ),
        0,
    )


def command_simulation_instrument(
    args: argparse.Namespace,
) -> tuple[dict[str, Any], int]:
    context_data, evidence = validate_context(args.context, required=True)
    require_simulation_context(context_data)
    allowed_contracts = {
        "TXFR1": "TX",
        "TMFR1": "TMF",
    }
    product = allowed_contracts.get(args.contract)
    if product is None:
        raise CliError(
            2,
            "simulation_contract_not_allowed",
            "Simulation Instrument 只允許查詢已驗證白名單契約",
        )
    with simulation_session(fetch_contract=True) as (api, _, _, version):
        contract = api.Contracts.Futures[args.contract]
        if contract is None:
            raise CliError(
                4,
                "simulation_contract_unavailable",
                "模擬環境找不到指定期貨合約",
            )
        fields = (
            "code",
            "symbol",
            "name",
            "category",
            "delivery_month",
            "delivery_date",
            "reference",
            "limit_up",
            "limit_down",
            "unit",
        )
        instrument = {
            field: plain_value(getattr(contract, field, None)) for field in fields
        }
    reference = instrument.get("reference")
    if not isinstance(reference, (int, float)) or reference <= 0:
        raise CliError(
            4,
            "simulation_reference_price_unavailable",
            "模擬合約缺少有效參考價",
        )
    return (
        make_envelope(
            "simulation-instrument",
            data={
                "context_mode": "simulation",
                "product": product,
                "instrument": instrument,
                "shioaji_version": version,
                "simulation": True,
                "production_accessed": False,
                "read_only": True,
            },
            evidence=evidence,
        ),
        0,
    )


def command_simulation_recovery_order(
    args: argparse.Namespace,
) -> tuple[dict[str, Any], int]:
    context_data, evidence = validate_context(args.context, required=True)
    require_simulation_context(context_data)
    if not re.fullmatch(
        r"agent-paper-replay-[0-9]{8}-[a-z0-9]{6,24}-(entry|exit)",
        args.client_order_id,
    ):
        raise CliError(
            2,
            "simulation_recovery_order_id_invalid",
            "Simulation Recovery 只接受精確的 Agent Paper Replay 委託",
        )
    if not args.confirm_simulation:
        raise CliError(
            2,
            "simulation_confirmation_required",
            "取消模擬掛單前必須指定 --confirm-simulation",
        )
    validate_simulation_test_window(
        taiwan_ip_confirmed=args.confirm_taiwan_ip,
    )
    custom_field = hashlib.sha256(
        args.client_order_id.encode("utf-8")
    ).hexdigest()[:6].upper()
    with simulation_session(fetch_contract=False) as (api, _, accounts, version):
        account = default_futures_account(api, accounts)
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            api.update_status(account=account, timeout=5000)
            trade = unique_simulation_trade(
                list(api.list_trades() or []),
                custom_field,
            )
            api.update_status(trade=trade, timeout=5000)
            state_before = safe_execution_state(simulation_order_status(trade))
            cancel_sent = state_before == "submitted"
            if cancel_sent:
                api.cancel_order(trade, timeout=5000)
                api.update_status(trade=trade, timeout=5000)
        state = safe_execution_state(simulation_order_status(trade))
    if state not in {"cancelled", "filled", "rejected"}:
        raise CliError(
            7,
            "simulation_recovery_order_state_unknown",
            "Simulation Recovery 無法確認委託已停止建立新風險",
        )
    return (
        make_envelope(
            "simulation-recovery-order",
            data={
                "context_mode": "simulation",
                "state_before": state_before,
                "state": state,
                "active": False,
                "cancel_sent": cancel_sent,
                "external_state_verified": True,
                "simulation": True,
                "production_accessed": False,
                "identifiers_redacted": True,
                "shioaji_version": version,
            },
            evidence=evidence,
        ),
        0,
    )


NIGHT_PROBE_ORDER_ID = re.compile(r"night-probe-[0-9]{12}")


def validate_night_probe_window(current: datetime | None = None) -> datetime:
    """The probe answers one question: does the simulation service take a
    TAIFEX night-session order after the documented 08:00-20:00 test-report
    hours? It runs only on a weekday night between 20:00 and 04:30 Taipei,
    clear of the night open (15:00) and the night flatten (04:50)."""
    checked = (current or datetime.now(TAIPEI)).astimezone(TAIPEI)
    evening = checked.weekday() < 5 and checked.hour >= 20
    early = 1 <= checked.weekday() <= 5 and (checked.hour < 4 or (checked.hour == 4 and checked.minute < 30))
    if not evening and not early:
        raise CliError(
            4,
            "night_probe_window_closed",
            "夜間測試只在平日夜盤 20:00 至 04:30 執行",
            {"checked_at": checked.isoformat()},
        )
    return checked


NIGHT_PROBE_CONTEXT = re.compile(r"agent-paper-night-probe-[a-f0-9]{24}\.json")
NIGHT_PROBE_TERMINAL = {"cancelled", "rejected", "filled"}
# The market must trade at least this far above limit-down, so a buy at
# limit-down cannot meet a resting seller.
NIGHT_PROBE_MINIMUM_DISTANCE = 0.02


def night_probe_unresolved(directory: Path) -> list[str]:
    """Earlier probes whose outcome is not a verified terminal state."""
    unresolved = []
    for path in sorted(directory.glob("night-probe-*.json")) if directory.is_dir() else []:
        record = read_simulation_artifact(path) or {}
        if record.get("state") != "completed" or (record.get("result") or {}).get("state") not in NIGHT_PROBE_TERMINAL:
            unresolved.append(path.stem)
    return unresolved


def command_simulation_night_probe(
    args: argparse.Namespace,
) -> tuple[dict[str, Any], int]:
    """Send one TMF buy at the limit-down price as IOC to the simulation
    service at night, only while the account is flat with no open order and
    the market trades well above limit-down: it cannot fill and cannot rest.
    A non-terminal answer is cancelled and verified; anything unverified is
    an unknown outcome that blocks every later probe. It is never resent."""
    context_data, evidence = validate_context(args.context, required=True)
    require_simulation_context(context_data)
    if (not NIGHT_PROBE_CONTEXT.fullmatch(Path(args.context).name) or context_data.get("status") != "active"
            or context_data.get("task_id") != "agent-paper-night-probe" or context_data.get("trading") is not True
            or context_data.get("risk_reducing_only") is True or context_data.get("rehearsal_only") is True):
        raise CliError(5, "night_probe_context_forbidden", "夜間測試只能使用自己的有效模擬 Context")
    if not NIGHT_PROBE_ORDER_ID.fullmatch(args.client_order_id):
        raise CliError(2, "night_probe_order_id_invalid", "夜間測試委託編號必須是 night-probe-YYYYMMDDHHMM")
    if not args.confirm_simulation:
        raise CliError(2, "simulation_confirmation_required", "送出夜間測試委託前必須指定 --confirm-simulation")
    checked_at = validate_night_probe_window()
    if args.client_order_id != "night-probe-" + checked_at.strftime("%Y%m%d%H%M"):
        raise CliError(2, "night_probe_order_id_invalid", "夜間測試委託編號必須是當下這一分鐘")
    artifact_path = simulation_audit_path(args.context, args.client_order_id)
    if artifact_path.exists():
        raise CliError(7, "night_probe_exists", "相同編號的夜間測試已有紀錄，禁止重送")
    unresolved = night_probe_unresolved(artifact_path.parent)
    if unresolved:
        raise CliError(7, "night_probe_unresolved", "先前的夜間測試結果不明，禁止再送", {"unresolved": unresolved})
    request_view = {
        "context_mode": "simulation",
        "environment": "simulation",
        "simulation": True,
        "production_accessed": False,
        "contract": "TMFR1",
        "action": "Buy",
        "quantity": 1,
        "price_policy": "contract_limit_down",
        "price_type": "LMT",
        "order_type": "IOC",
        "octype": "Auto",
        "client_order_id": args.client_order_id,
        "checked_at": checked_at.isoformat(),
    }
    reservation = {"schema_version": 1, "state": "initiated", "tool_run_id": uuid.uuid4().hex, "created_at": now_iso(), "request": request_view, "result": None}
    order_sent = False
    try:
        with simulation_session(fetch_contract=True) as (api, sj, accounts, version):
            account = default_futures_account(api, accounts)
            contract = api.Contracts.Futures["TMFR1"]
            if contract is None:
                raise CliError(4, "simulation_contract_unavailable", "模擬環境找不到 TMFR1")
            limit_down = plain_value(getattr(contract, "limit_down", None))
            if not isinstance(limit_down, (int, float)) or isinstance(limit_down, bool) or not math.isfinite(limit_down) or limit_down <= 0:
                raise CliError(4, "simulation_limit_down_unavailable", "模擬期貨合約缺少有效跌停價")
            output = io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                # Preconditions read before any order: flat account, no open
                # order, and a last price well above limit-down.
                api.update_status(account=account, timeout=5000)
                trades = futures_trades(list(api.list_trades() or []))
                positions = list(api.list_positions(account=account, timeout=5000) or [])
                snapshots = list(api.snapshots([contract]) or [])
            statuses = [str(simulation_order_status(trade).get("status") or "").replace("_", "").lower() for trade in trades]
            if positions or any(value not in {"filled", "cancelled", "canceled", "failed", "rejected"} for value in statuses):
                raise CliError(5, "night_probe_account_not_flat", "模擬帳戶有部位或未完成委託，不送夜間測試")
            last = plain_value(getattr(snapshots[0], "close", None)) if len(snapshots) == 1 else None
            if not isinstance(last, (int, float)) or isinstance(last, bool) or not math.isfinite(last) or last < limit_down * (1 + NIGHT_PROBE_MINIMUM_DISTANCE):
                raise CliError(5, "night_probe_market_near_limit_down", "最新價不明或太接近跌停價，不送夜間測試")
            write_json_artifact(artifact_path, reservation)
            order = sj.FuturesOrder(
                action=sj.Action.Buy,
                price=limit_down,
                quantity=1,
                price_type=sj.FuturesPriceType.LMT,
                order_type=sj.OrderType.IOC,
                octype=sj.FuturesOCType.Auto,
                account=account,
                custom_field=hashlib.sha256(args.client_order_id.encode("utf-8")).hexdigest()[:6].upper(),
            )
            order_sent = True
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                trade = api.place_order(contract=contract, order=order, timeout=30000)
                api.update_status(trade=trade, timeout=5000)
            status = simulation_order_status(trade)
            first_status = {key: status.get(key) for key in ("status", "status_code", "order_quantity", "deal_quantity", "cancel_quantity")}
            accepted = simulation_order_accepted(status)
            state = safe_execution_state(status)
            cancel_sent = state == "submitted"
            if cancel_sent:
                with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                    api.cancel_order(trade, timeout=5000)
                    api.update_status(trade=trade, timeout=5000)
                status = simulation_order_status(trade)
                state = safe_execution_state(status)
            if state not in NIGHT_PROBE_TERMINAL:
                raise CliError(7, "night_probe_state_unknown", "夜間測試委託未確認終態")
            result = {
                **request_view,
                "order_sent": True,
                "order_resent": False,
                "shioaji_version": version,
                "price": limit_down,
                "first_status": first_status,
                "state": state,
                "cancel_sent": cancel_sent,
                "accepted_by_simulation": accepted,
                "filled": state == "filled",
            }
        artifact_sha256 = write_json_artifact(artifact_path, {**reservation, "state": "completed", "completed_at": now_iso(), "result": result})
    except Exception as exc:
        code, message = (exc.error_code, exc.message) if isinstance(exc, CliError) else classify_broker_exception(exc)
        if not order_sent:
            # Nothing reached the Broker; no audit, a later minute may retry.
            if isinstance(exc, CliError):
                raise
            raise CliError(6, code, message, {"order_sent": False}) from exc
        artifact_sha256 = write_json_artifact(artifact_path, {**reservation, "state": "failed_or_unknown", "completed_at": now_iso(), "safe_error": {"code": code, "message": message}})
        raise CliError(7, "night_probe_state_unknown", "夜間測試委託已送出但結果不明，需人工確認模擬帳戶", {"cause": code, "simulation": True, "production_accessed": False, "order_retry_allowed": False, "audit_artifact": str(artifact_path), "audit_sha256": artifact_sha256}) from exc
    if result["filled"]:
        raise CliError(7, "night_probe_filled", "夜間測試委託意外成交，模擬帳戶出現 Paper 以外的部位", {"audit_artifact": str(artifact_path), "audit_sha256": artifact_sha256})
    return (
        make_envelope(
            "simulation-night-probe",
            data=result,
            evidence=evidence + [{"type": "simulation_test_audit", "path": str(artifact_path), "sha256": artifact_sha256}],
        ),
        0,
    )


def command_simulation_capabilities(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    context_data, evidence = validate_context(args.context, required=True)
    require_simulation_context(context_data)
    with simulation_session(fetch_contract=False) as (api, _, accounts, version):
        available = futures_accounts(accounts)
        default_account = default_futures_account(api, accounts)
        data = {
            "context_mode": context_data["mode"],
            "connection": "可用",
            "environment": "simulation",
            "simulation": True,
            "production_accessed": False,
            "shioaji_version": version,
            "futures_account_count": len(available),
            "default_futures_account_ref": make_account_ref(default_account),
            "allowed_test_commands": list(SIMULATION_TEST_COMMANDS),
            "general_trading_commands_exposed": False,
            "fetch_contract": False,
            "subscribe_trade": False,
            "ca_activated": False,
        }
    return make_envelope("simulation-capabilities", data=data, evidence=evidence), 0


def command_simulation_test_futures_order(
    args: argparse.Namespace,
) -> tuple[dict[str, Any], int]:
    context_data, evidence = validate_context(args.context, required=True)
    require_simulation_context(context_data)
    if context_data.get("risk_reducing_only") is True:
        raise CliError(5, "risk_reducing_context_open_forbidden", "安全處理 Context 不允許測試開倉")
    validate_simulation_order_input(args)
    checked_at = validate_simulation_test_window(
        taiwan_ip_confirmed=args.confirm_taiwan_ip,
    )
    request_view = {
        "context_mode": "simulation",
        "environment": "simulation",
        "simulation": True,
        "production_accessed": False,
        "contract": args.contract,
        "action": "Buy",
        "quantity": 1,
        "price_policy": "contract_reference",
        "price_type": "LMT",
        "order_type": "ROD",
        "octype": "Auto",
        "client_order_id": args.client_order_id,
        "checked_at": checked_at.isoformat(),
    }
    if args.dry_run:
        return (
            make_envelope(
                "simulation-test-futures-order",
                data={
                    **request_view,
                    "dry_run": True,
                    "side_effect": False,
                    "login_performed": False,
                    "order_sent": False,
                },
                evidence=evidence,
            ),
            0,
        )
    if not args.confirm_simulation:
        raise CliError(
            2,
            "simulation_confirmation_required",
            "送出模擬測試委託前必須指定 --confirm-simulation",
        )

    artifact_path = simulation_audit_path(args.context, args.client_order_id)
    existing = read_simulation_artifact(artifact_path)
    if existing is not None:
        if existing.get("state") == "completed":
            artifact_sha256 = hashlib.sha256(
                artifact_path.read_bytes()
            ).hexdigest()
            existing_result = existing.get("result", {})
            if not bool(existing_result.get("accepted_by_simulation")):
                raise CliError(
                    6,
                    "simulation_order_rejected",
                    "既有模擬測試紀錄顯示期貨委託未被接受，禁止重送",
                    {
                        "simulation": True,
                        "production_accessed": False,
                        "order_retry_allowed": False,
                        "audit_artifact": str(artifact_path),
                        "audit_sha256": artifact_sha256,
                    },
                )
            return (
                make_envelope(
                    "simulation-test-futures-order",
                    data={
                        **existing_result,
                        "idempotent_replay": True,
                        "order_resent": False,
                    },
                    evidence=evidence
                    + [
                        {
                            "type": "simulation_test_audit",
                            "path": str(artifact_path),
                            "sha256": artifact_sha256,
                        }
                    ],
                ),
                0,
            )
        raise CliError(
            7,
            "simulation_test_state_uncertain",
            "相同 client_order_id 已有未完成或不確定的稽核紀錄，禁止重送",
            {"artifact": str(artifact_path), "state": existing.get("state")},
        )

    tool_run_id = uuid.uuid4().hex
    reservation = {
        "schema_version": 1,
        "state": "initiated",
        "tool_run_id": tool_run_id,
        "created_at": now_iso(),
        "request": request_view,
        "result": None,
    }
    write_json_artifact(artifact_path, reservation)

    try:
        with simulation_session(fetch_contract=True) as (api, sj, accounts, version):
            account = default_futures_account(api, accounts)
            contract = api.Contracts.Futures[args.contract]
            if contract is None:
                raise CliError(
                    4,
                    "simulation_contract_unavailable",
                    "模擬環境找不到指定期貨合約",
                    {"contract": args.contract},
                )
            reference = plain_value(getattr(contract, "reference", None))
            if not isinstance(reference, (int, float)) or reference <= 0:
                raise CliError(
                    4,
                    "simulation_reference_price_unavailable",
                    "模擬期貨合約缺少有效參考價",
                    {"contract": args.contract},
                )
            custom_field = hashlib.sha256(
                args.client_order_id.encode("utf-8")
            ).hexdigest()[:6].upper()
            order = sj.FuturesOrder(
                action=sj.Action.Buy,
                price=reference,
                quantity=1,
                price_type=sj.FuturesPriceType.LMT,
                order_type=sj.OrderType.ROD,
                octype=sj.FuturesOCType.Auto,
                account=account,
                custom_field=custom_field,
            )
            output = io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                trade = api.place_order(contract=contract, order=order, timeout=30000)
                api.update_status(trade=trade, timeout=5000)
            status = simulation_order_status(trade)
            result = {
                **request_view,
                "dry_run": False,
                "login_performed": True,
                "order_sent": True,
                "order_resent": False,
                "idempotent_replay": False,
                "shioaji_version": version,
                "account_ref": make_account_ref(account),
                "price": reference,
                "status": status,
                "accepted_by_simulation": simulation_order_accepted(status),
                "ca_activated": False,
            }
        completed = {
            **reservation,
            "state": "completed",
            "completed_at": now_iso(),
            "result": result,
        }
        artifact_sha256 = write_json_artifact(artifact_path, completed)
    except CliError as exc:
        failed = {
            **reservation,
            "state": "external_result_unknown",
            "completed_at": now_iso(),
            "safe_error": {
                "code": exc.error_code,
                "message": exc.message,
            },
        }
        artifact_sha256 = write_json_artifact(artifact_path, failed)
        exc.details = {
            **exc.details,
            "simulation": True,
            "production_accessed": False,
            "order_retry_allowed": False,
            "audit_artifact": str(artifact_path),
            "audit_sha256": artifact_sha256,
        }
        raise

    if not result["accepted_by_simulation"]:
        raise CliError(
            6,
            "simulation_order_rejected",
            "永豐模擬環境未接受期貨測試委託",
            {
                "simulation": True,
                "production_accessed": False,
                "status": status,
                "audit_artifact": str(artifact_path),
                "audit_sha256": artifact_sha256,
            },
        )
    return (
        make_envelope(
            "simulation-test-futures-order",
            data=result,
            evidence=evidence
            + [
                {
                    "type": "simulation_test_audit",
                    "path": str(artifact_path),
                    "sha256": artifact_sha256,
                }
            ],
            run_id=tool_run_id,
        ),
        0,
    )


def add_common_options(parser: argparse.ArgumentParser, *, context_required: bool) -> None:
    parser.add_argument(
        "--context",
        required=context_required,
        help="本次任務 Context 路徑",
    )
    parser.add_argument("--format", choices=("json", "text"), default="json")


def localize_parser(parser: argparse.ArgumentParser) -> None:
    parser._positionals.title = "位置參數"
    parser._optionals.title = "選項"
    for action in parser._actions:
        if isinstance(action, argparse._HelpAction):
            action.help = "顯示說明並結束"


def build_parser() -> argparse.ArgumentParser:
    parser = BrokerArgumentParser(
        prog="broker",
        description="Broker Tool：永豐期貨正式環境唯讀介面與用途受限的模擬測試",
    )
    commands = parser.add_subparsers(dest="command_name", required=True)

    health = commands.add_parser("health", help="檢查 SDK 與秘密可用狀態")
    add_common_options(health, context_required=False)
    health.set_defaults(handler=command_health, command_label="health")

    capabilities = commands.add_parser("capabilities", help="驗證期貨帳戶唯讀能力")
    add_common_options(capabilities, context_required=True)
    capabilities.set_defaults(handler=command_capabilities, command_label="capabilities")

    accounts = commands.add_parser("accounts", help="列出遮蔽後的期貨帳戶")
    add_common_options(accounts, context_required=True)
    accounts.set_defaults(handler=command_accounts, command_label="accounts")

    balance = commands.add_parser("balance", help="查詢期貨保證金與權益")
    add_common_options(balance, context_required=True)
    balance.set_defaults(handler=command_balance, command_label="balance")

    positions = commands.add_parser("positions", help="查詢期貨與選擇權未平倉部位")
    add_common_options(positions, context_required=True)
    positions.set_defaults(handler=command_positions, command_label="positions")

    snapshot = commands.add_parser(
        "snapshot",
        help="產生 Risk Tool 可驗證的正式唯讀 Broker Snapshot",
    )
    add_common_options(snapshot, context_required=True)
    snapshot.add_argument("--output", required=True)
    snapshot.add_argument("--dry-run", action="store_true")
    snapshot.set_defaults(handler=command_snapshot, command_label="snapshot")

    orders = commands.add_parser(
        "orders",
        help="查詢已遮蔽識別資訊的期貨委託與成交狀態",
    )
    add_common_options(orders, context_required=True)
    orders.set_defaults(handler=command_orders, command_label="orders")

    reconcile = commands.add_parser(
        "reconcile",
        help="以 Broker Snapshot 對帳目前帳務、部位與委託狀態",
    )
    add_common_options(reconcile, context_required=True)
    reconcile.add_argument("--snapshot", required=True)
    reconcile.add_argument("--output", required=True)
    reconcile.add_argument("--dry-run", action="store_true")
    reconcile.set_defaults(handler=command_reconcile, command_label="reconcile")

    kill_switch = commands.add_parser(
        "kill-switch",
        help="查詢或啟用本地 fail-closed 交易停止閘門",
    )
    add_common_options(kill_switch, context_required=True)
    kill_switch.add_argument(
        "--action",
        required=True,
        choices=("status", "activate"),
    )
    kill_switch.add_argument("--reason")
    kill_switch.add_argument("--dry-run", action="store_true")
    kill_switch.set_defaults(handler=command_kill_switch, command_label="kill-switch")

    execution_submit = commands.add_parser(
        "execution-submit",
        help="依 Risk Execution Authorization 建立 Paper 或 Simulation 委託",
    )
    add_common_options(execution_submit, context_required=True)
    execution_submit.add_argument("--authorization", required=True)
    execution_submit.add_argument("--client-order-id", required=True)
    execution_submit.add_argument("--dry-run", action="store_true")
    execution_submit.add_argument("--confirm-simulation", action="store_true")
    execution_submit.add_argument("--confirm-taiwan-ip", action="store_true")
    execution_submit.set_defaults(
        handler=command_execution_submit,
        command_label="execution-submit",
    )

    execution_evidence = commands.add_parser("execution-evidence", help="唯讀驗證同一 Simulation Cycle 的委託歸屬與可封存紀錄")
    add_common_options(execution_evidence, context_required=True)
    execution_evidence.add_argument("--cycle-id", required=True)
    execution_evidence.set_defaults(handler=command_execution_evidence, command_label="execution-evidence")
    execution_status = commands.add_parser(
        "execution-status",
        help="驗證本地不可覆寫 Execution Event Chain 並查詢狀態",
    )
    add_common_options(execution_status, context_required=True)
    execution_status.add_argument("--client-order-id", required=True)
    execution_status.add_argument("--refresh", action="store_true")
    execution_status.set_defaults(
        handler=command_execution_status,
        command_label="execution-status",
    )

    execution_cancel = commands.add_parser(
        "execution-cancel",
        help="取消 Paper 或可安全對應的 Simulation 委託",
    )
    add_common_options(execution_cancel, context_required=True)
    execution_cancel.add_argument("--client-order-id", required=True)
    execution_cancel.add_argument("--dry-run", action="store_true")
    execution_cancel.add_argument("--confirm-simulation", action="store_true")
    execution_cancel.add_argument("--confirm-taiwan-ip", action="store_true")
    execution_cancel.set_defaults(
        handler=command_execution_cancel,
        command_label="execution-cancel",
    )

    execution_reconcile = commands.add_parser(
        "execution-reconcile",
        help="核對授權、精確委託與 Execution Event Chain",
    )
    add_common_options(execution_reconcile, context_required=True)
    execution_reconcile.add_argument("--client-order-id", required=True)
    execution_reconcile.add_argument("--refresh", action="store_true")
    execution_reconcile.set_defaults(
        handler=command_execution_reconcile,
        command_label="execution-reconcile",
    )

    paper_settle = commands.add_parser(
        "paper-settle",
        help="依不可變完整日盤證據結算 Paper 委託",
    )
    add_common_options(paper_settle, context_required=True)
    paper_settle.add_argument("--client-order-id", required=True)
    paper_settle.add_argument("--market-evidence", required=True)
    paper_settle.add_argument("--dry-run", action="store_true")
    paper_settle.set_defaults(
        handler=command_paper_settle,
        command_label="paper-settle",
    )

    paper_monitor_stops = commands.add_parser(
        "paper-monitor-stops",
        help="依完整日盤證據執行已核准的 Paper 保護性停損",
    )
    add_common_options(paper_monitor_stops, context_required=True)
    paper_monitor_stops.add_argument("--market-evidence", required=True)
    paper_monitor_stops.add_argument("--dry-run", action="store_true")
    paper_monitor_stops.set_defaults(
        handler=command_paper_monitor_stops,
        command_label="paper-monitor-stops",
    )

    paper_risk_exit = commands.add_parser(
        "paper-risk-exit",
        help="依Risk Monitor不可覆寫拒絕，以新鮮即時行情退出Paper部位",
    )
    add_common_options(paper_risk_exit, context_required=True)
    paper_risk_exit.add_argument("--market-evidence", required=True)
    paper_risk_exit.add_argument("--decision", required=True)
    paper_risk_exit.add_argument("--dry-run", action="store_true")
    paper_risk_exit.set_defaults(
        handler=command_paper_risk_exit,
        command_label="paper-risk-exit",
    )

    paper_close_eod = commands.add_parser(
        "paper-close-eod",
        help="依完整日盤收盤價強制歸零已授權的 Paper 日內部位",
    )
    add_common_options(paper_close_eod, context_required=True)
    paper_close_eod.add_argument("--market-evidence", required=True)
    paper_close_eod.add_argument("--dry-run", action="store_true")
    paper_close_eod.set_defaults(
        handler=command_paper_close_eod,
        command_label="paper-close-eod",
    )

    paper_close_session = commands.add_parser(
        "paper-close-session",
        help="依Context指定的完整Session收盤價強制歸零已授權Paper部位",
    )
    add_common_options(paper_close_session, context_required=True)
    paper_close_session.add_argument("--market-evidence", required=True)
    paper_close_session.add_argument("--dry-run", action="store_true")
    paper_close_session.set_defaults(
        handler=command_paper_close_eod,
        command_label="paper-close-session",
    )

    paper_snapshot = commands.add_parser(
        "paper-snapshot",
        help="由 Paper Fill Event 重建 Risk 可用帳務快照",
    )
    add_common_options(paper_snapshot, context_required=True)
    paper_snapshot.add_argument("--market-evidence", required=True)
    paper_snapshot.add_argument("--output", required=True)
    paper_snapshot.add_argument("--dry-run", action="store_true")
    paper_snapshot.set_defaults(
        handler=command_paper_snapshot,
        command_label="paper-snapshot",
    )

    paper_aggregate = commands.add_parser(
        "paper-aggregate-snapshots",
        help="彙總同一Paper帳戶跨日盤與夜盤Task的已驗證Snapshot",
    )
    add_common_options(paper_aggregate, context_required=True)
    paper_aggregate.add_argument(
        "--snapshot",
        action="append",
        required=True,
        help="可重複指定；必須完整覆蓋Context的aggregate_task_ids",
    )
    paper_aggregate.add_argument("--output", required=True)
    paper_aggregate.add_argument("--dry-run", action="store_true")
    paper_aggregate.set_defaults(
        handler=command_paper_aggregate_snapshots,
        command_label="paper-aggregate-snapshots",
    )

    simulation_capabilities = commands.add_parser(
        "simulation-capabilities",
        help="以 simulation=True 驗證期貨模擬帳戶能力",
    )
    add_common_options(simulation_capabilities, context_required=True)
    simulation_capabilities.set_defaults(
        handler=command_simulation_capabilities,
        command_label="simulation-capabilities",
    )

    simulation_snapshot = commands.add_parser(
        "simulation-snapshot",
        help="產生 Risk Tool 可驗證的即時模擬帳務與部位 Snapshot",
    )
    add_common_options(simulation_snapshot, context_required=True)
    simulation_snapshot.add_argument("--output", required=True)
    simulation_snapshot.add_argument("--dry-run", action="store_true")
    simulation_snapshot.add_argument("--check-orders", action="store_true", help="恢復查核另讀取最新模擬期貨委託狀態；未知狀態不當成零掛單")
    simulation_snapshot.set_defaults(
        handler=command_simulation_snapshot,
        command_label="simulation-snapshot",
    )

    simulation_profit_loss = commands.add_parser("simulation-profit-loss", help="唯讀查詢指定單日的 TMF 模擬平倉價格與費稅")
    add_common_options(simulation_profit_loss, context_required=True)
    simulation_profit_loss.add_argument("--trading-date", required=True)
    simulation_profit_loss.set_defaults(handler=command_simulation_profit_loss, command_label="simulation-profit-loss")

    simulation_recovery_order = commands.add_parser(
        "simulation-recovery-order",
        help="確認並取消精確 Agent Paper Replay 模擬掛單",
    )
    add_common_options(simulation_recovery_order, context_required=True)
    simulation_recovery_order.add_argument("--client-order-id", required=True)
    simulation_recovery_order.add_argument("--confirm-simulation", action="store_true")
    simulation_recovery_order.add_argument("--confirm-taiwan-ip", action="store_true")
    simulation_recovery_order.set_defaults(
        handler=command_simulation_recovery_order,
        command_label="simulation-recovery-order",
    )

    simulation_night_probe = commands.add_parser(
        "simulation-night-probe",
        help="夜盤送一口 TMF 跌停價 IOC 模擬買單，只確認模擬環境夜間是否收單",
    )
    add_common_options(simulation_night_probe, context_required=True)
    simulation_night_probe.add_argument("--client-order-id", required=True)
    simulation_night_probe.add_argument("--confirm-simulation", action="store_true")
    simulation_night_probe.set_defaults(
        handler=command_simulation_night_probe,
        command_label="simulation-night-probe",
    )

    simulation_instrument = commands.add_parser(
        "simulation-instrument",
        help="查詢 TXFR1／TMFR1 模擬合約參考資料",
    )
    add_common_options(simulation_instrument, context_required=True)
    simulation_instrument.add_argument("--contract", required=True)
    simulation_instrument.set_defaults(
        handler=command_simulation_instrument,
        command_label="simulation-instrument",
    )

    simulation_test = commands.add_parser(
        "simulation-test-futures-order",
        help="送出用途受限的一口 TXFR1 模擬測試委託",
    )
    add_common_options(simulation_test, context_required=True)
    simulation_test.add_argument("--contract", required=True)
    simulation_test.add_argument("--quantity", required=True, type=int)
    simulation_test.add_argument("--client-order-id", required=True)
    simulation_test.add_argument("--dry-run", action="store_true")
    simulation_test.add_argument("--confirm-simulation", action="store_true")
    simulation_test.add_argument("--confirm-taiwan-ip", action="store_true")
    simulation_test.set_defaults(
        handler=command_simulation_test_futures_order,
        command_label="simulation-test-futures-order",
    )

    for current_parser in (
        parser,
        health,
        capabilities,
        accounts,
        balance,
        positions,
        snapshot,
        orders,
        reconcile,
        kill_switch,
        execution_submit,
        execution_status,
        execution_cancel,
        execution_reconcile,
        paper_settle,
        paper_monitor_stops,
        paper_risk_exit,
        paper_close_eod,
        paper_snapshot,
        simulation_capabilities,
        simulation_snapshot,
        simulation_instrument,
        simulation_test,
    ):
        localize_parser(current_parser)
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
            make_envelope(
                "parse",
                status="error",
                error={
                    "code": exc.error_code,
                    "message": exc.message,
                    "details": exc.details,
                },
            ),
            "json",
        )
        return exc.exit_code
    try:
        handler_output = io.StringIO()
        with (
            contextlib.redirect_stdout(handler_output),
            contextlib.redirect_stderr(handler_output),
        ):
            envelope, exit_code = args.handler(args)
    except CliError as exc:
        envelope = make_envelope(
            getattr(args, "command_label", "unknown"),
            status="error",
            error={
                "code": exc.error_code,
                "message": exc.message,
                "details": exc.details,
            },
        )
        exit_code = exc.exit_code
    except Exception:
        envelope = make_envelope(
            getattr(args, "command_label", "unknown"),
            status="error",
            error={
                "code": "internal_error",
                "message": "Broker Tool 發生未預期錯誤",
                "details": {},
            },
        )
        exit_code = 6
    emit(envelope, getattr(args, "format", "json"))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
