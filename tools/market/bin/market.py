#!/usr/bin/env python3
"""Market Tool CLI：提供資料與指標，不做投資決策。"""

from __future__ import annotations

import argparse
import contextlib
import csv
import hashlib
import io
import json
import math
import os
import re
import statistics
import sys
import time as time_module
import uuid
import zipfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

try:
    import yaml
except ImportError:
    yaml = None


TOOL_NAME = "market"
SCHEMA_VERSION = "1"
TAIPEI = ZoneInfo("Asia/Taipei")
UTC = timezone.utc
SHIOAJI_TAIPEI_WALL_CLOCK_OFFSET_SECONDS = 8 * 60 * 60
TIMESTAMP_REPAIR_TOLERANCE_SECONDS = 5
REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))
from tools.common.cli_contract import make_envelope as common_make_envelope
from tools.common.evidence import resolve_relocated_artifact_path
from tools.market.lib import historical_store
from tools.market.lib import fee_projection
from tools.market.lib import sources as market_sources
from tools.market.lib import taifex_backup
from tools.market.lib import resilient_store
from tools.market.lib import service as market_service

_runtime_root_value = os.environ.get("AIQL_MARKET_RUNTIME_ROOT")
if _runtime_root_value:
    _runtime_root_path = Path(_runtime_root_value)
    if not _runtime_root_path.is_absolute():
        raise RuntimeError("AIQL_MARKET_RUNTIME_ROOT must be absolute")
    MARKET_RUNTIME_ROOT = _runtime_root_path.resolve()
else:
    MARKET_RUNTIME_ROOT = REPOSITORY_ROOT
DATA_ROOT = MARKET_RUNTIME_ROOT / "workspace" / "data" / "market"
REALTIME_ROOT = DATA_ROOT / "realtime"
TAIFEX_MARGIN_ROOT = DATA_ROOT / "taifex" / "margins"
PRODUCT_SPEC_PATHS = {
    "TX": REPOSITORY_ROOT / "rules" / "product-specs" / "tx-1.0.0.json",
    "TMF": REPOSITORY_ROOT / "rules" / "product-specs" / "tmf-1.0.0.json",
}
FINMIND_API = market_sources.FINMIND_API
FINMIND_MEMBERSHIP_BY_HOURLY_LIMIT = {
    600: "free",
    1600: "backer",
    6000: "sponsor",
    20000: "sponsor_pro",
}
FINMIND_GOVERNMENT_BANK_KNOWN_MISSING_DATES = [
    "2023-01-11",
    "2023-03-16",
    "2023-04-06",
    "2023-10-25",
    "2025-03-26",
]
TAIFEX_INDEX_MARGIN_URL = market_sources.TAIFEX_INDEX_MARGIN_URL
EXPECTED_FIELDS = {
    "date",
    "futures_id",
    "contract_date",
    "open",
    "max",
    "min",
    "close",
    "volume",
    "settlement_price",
    "open_interest",
    "trading_session",
}
OPTION_DAILY_EXPECTED_FIELDS = {
    "date",
    "option_id",
    "contract_date",
    "strike_price",
    "call_put",
    "open",
    "max",
    "min",
    "close",
    "volume",
    "settlement_price",
    "open_interest",
    "trading_session",
}
MARGIN_MAINTENANCE_EXPECTED_FIELDS = {
    "date",
    "stock_id",
    "margin_balance",
    "margin_cost",
    "margin_ratio",
    "margin_maintenance",
}
SECURITIES_LENDING_EXPECTED_FIELDS = {
    "date",
    "stock_id",
    "transaction_type",
    "volume",
    "fee_rate",
    "close",
    "original_return_date",
    "original_lending_period",
}
FUTURES_DEALER_VOLUME_EXPECTED_FIELDS = {
    "date", "dealer_code", "dealer_name", "futures_id", "volume", "is_after_hour",
}
OPTION_DEALER_VOLUME_EXPECTED_FIELDS = {
    "date", "dealer_code", "dealer_name", "option_id", "volume", "is_after_hour",
}
FUTURES_TICK_EXPECTED_FIELDS = {"date", "futures_id", "contract_date", "price", "volume"}
LOAN_COLLATERAL_COMPONENTS = ("MarginCurrentDayBalance","SecuritiesFirmLoanCurrentDayBalance","UnrestrictedLoanCurrentDayBalance","SecuritiesFinanceSecuredLoanCurrentDayBalance","SettlementMarginCurrentDayBalance")
SESSION_MAP = {"day": "position", "night": "after_market", "all": "all"}
OUTRIGHT_CONTRACT_PATTERN = re.compile(r"^\d{6}$")
SUPPORTED_INDICATORS = {
    "sma20",
    "sma60",
    "sma120",
    "return1",
    "return60",
    "volatility20",
    "volatility20_p30_252",
    "volatility20_p70_252",
    "atr14",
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


class MarketArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        if message.startswith("the following arguments are required:"):
            reason = "缺少必要參數"
        elif "invalid choice" in message:
            reason = "命令或選項值不在允許清單"
        else:
            reason = "參數格式或選項不正確"
        raise CliError(
            2,
            "invalid_input",
            "命令參數無效",
            {"reason": reason},
        )


class HtmlTableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self.current_row: list[str] | None = None
        self.current_cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "tr":
            self.current_row = []
        elif tag.lower() in ("td", "th") and self.current_row is not None:
            self.current_cell = []

    def handle_data(self, data: str) -> None:
        if self.current_cell is not None:
            self.current_cell.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in ("td", "th") and self.current_cell is not None:
            text = " ".join("".join(self.current_cell).split())
            if self.current_row is not None:
                self.current_row.append(text)
            self.current_cell = None
        elif tag.lower() == "tr" and self.current_row is not None:
            if self.current_row:
                self.rows.append(self.current_row)
            self.current_row = None


def now_iso() -> str:
    return datetime.now(TAIPEI).isoformat()


def current_time() -> datetime:
    """提供可測試的台北現在時間；投資判斷不得覆寫此時鐘。"""
    return datetime.now(TAIPEI)


def session_completed_at(trading_date: str, session: str) -> datetime:
    """回傳FinMind交易日所代表Session的完整收盤時間。"""
    try:
        day = date.fromisoformat(trading_date)
    except ValueError as exc:
        raise CliError(4, "market_date_invalid", "市場資料日期格式無效") from exc
    if session == "day":
        return datetime.combine(day, time(13, 45), tzinfo=TAIPEI)
    if session == "night":
        # FinMind dates after_market rows by the following exchange trading
        # date. A Monday row normally ends on Saturday, not Tuesday morning.
        calendars: dict[int, set[str]] = {}

        def closed_dates(year: int) -> set[str]:
            if year not in calendars:
                try:
                    calendar = json.loads((REPOSITORY_ROOT / "rules" / "calendars" / f"taifex-{year}.json").read_text(encoding="utf-8"))
                    if calendar["calendar_id"] != "taifex-futures-market-calendar" or calendar["year"] != year or calendar["market"] != "TAIFEX" or calendar["runtime_policy"]["weekends_are_non_trading"] is not True:
                        raise ValueError("invalid calendar identity")
                    calendars[year] = set(calendar["scheduled_non_trading_dates"]) | {item["date"] for item in calendar["extraordinary_non_trading_dates"]}
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    raise CliError(4, "market_calendar_unavailable", "夜盤實際收盤時間需要完整的版本化交易日曆") from exc
            return calendars[year]

        if day.weekday() >= 5 or day.isoformat() in closed_dates(day.year):
            raise CliError(4, "market_date_invalid", "夜盤資料必須標示有效的交易所交易日")
        cursor = day - timedelta(days=1)
        while True:
            if cursor.weekday() < 5 and cursor.isoformat() not in closed_dates(cursor.year):
                return datetime.combine(cursor + timedelta(days=1), time(5, 0), tzinfo=TAIPEI)
            cursor -= timedelta(days=1)
    raise CliError(2, "session_invalid", "無法判定交易時段完整性")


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


def emit(envelope: dict[str, Any], output_format: str, output: str | None) -> None:
    if output_format == "json":
        rendered = json.dumps(envelope, ensure_ascii=False, separators=(",", ":"))
    else:
        rendered = json.dumps(envelope, ensure_ascii=False, indent=2)
    if output:
        target = Path(output).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


def validate_context(context: str | None) -> list[dict[str, Any]]:
    if not context:
        return []
    path = Path(context).resolve()
    if not path.is_file():
        raise CliError(2, "invalid_context", "指定的任務 Context 不存在")
    return [
        {
            "type": "task_context",
            "path": str(path),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
    ]


def allowed_context_roots() -> tuple[Path, ...]:
    roots = [REPOSITORY_ROOT.resolve()]
    runtime_root = MARKET_RUNTIME_ROOT.resolve()
    if runtime_root != roots[0]:
        roots.append((runtime_root / "runtime").resolve())
        roots.append((runtime_root / "workspace" / "automation").resolve())
    return tuple(roots)


def load_context(context: str) -> tuple[dict[str, Any], Path, str]:
    if yaml is None:
        raise CliError(3, "yaml_unavailable", "YAML能力不可用")
    path = Path(context)
    if not path.is_absolute():
        path = REPOSITORY_ROOT / path
    path = path.resolve()
    if not any(path == root or root in path.parents for root in allowed_context_roots()):
        raise CliError(4, "invalid_context", "任務Context必須位於核准的 Root")
    if not path.is_file():
        raise CliError(2, "invalid_context", "指定的任務Context不存在")
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise CliError(4, "invalid_context", "指定的任務Context格式無效") from exc
    if not isinstance(value, dict):
        raise CliError(4, "invalid_context", "指定的任務Context必須是物件")
    return value, path, hashlib.sha256(path.read_bytes()).hexdigest()


def require_shioaji_secrets() -> tuple[str, str]:
    try:
        return market_sources.read_shioaji_secrets()
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def quiet_import_shioaji():
    try:
        return market_sources.import_shioaji()
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


@contextmanager
def realtime_market_session():
    api_key, secret_key = require_shioaji_secrets()
    sj = quiet_import_shioaji()
    try:
        with market_sources.realtime_session(sj, api_key, secret_key) as session:
            yield session
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def object_value(value: Any, field: str) -> Any:
    if isinstance(value, dict):
        return value.get(field)
    return getattr(value, field, None)


def snapshot_epoch_seconds(value: Any) -> tuple[float, str] | None:
    """回傳數值 Snapshot 時間戳的秒數與來源精度。"""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    seconds = float(value)
    if seconds > 1e16:
        return seconds / 1_000_000_000, "nanoseconds"
    if seconds > 1e13:
        return seconds / 1_000_000, "microseconds"
    if seconds > 1e11:
        return seconds / 1_000, "milliseconds"
    return seconds, "seconds"


def normalize_snapshot_time(value: Any) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif (epoch := snapshot_epoch_seconds(value)) is not None:
        seconds, _ = epoch
        parsed = datetime.fromtimestamp(seconds, tz=TAIPEI)
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError as exc:
            raise CliError(4, "quote_timestamp_invalid", "即時行情時間格式無效") from exc
    else:
        raise CliError(4, "quote_timestamp_missing", "即時行情缺少時間")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=TAIPEI)
    return parsed.astimezone(TAIPEI)


def normalize_snapshot_observation(
    value: Any,
    *,
    received_at: datetime,
    max_age_seconds: int,
) -> tuple[datetime, dict[str, Any]]:
    """正規化報價時間，並只修復已驗證的台北牆上時間 Epoch 相容性問題。

    Shioaji 文件定義數值 ts 為 Unix timestamp，因此標準 Unix 轉換永遠優先。
    現場 SDK 若將台北牆上時間錯當 UTC 編為 Epoch，標準轉換會恰好快八小時。
    僅在偏移恰為八小時且牆上時間重解後仍符合既有新鮮度門檻時才接受修正；
    其他未來時間或過期時間一律維持 fail closed。
    """
    observed_at = normalize_snapshot_time(value)
    epoch = snapshot_epoch_seconds(value)
    timestamp_audit: dict[str, Any] = {
        "raw": str(value),
        "source_format": "numeric_epoch" if epoch is not None else type(value).__name__,
        "unit": epoch[1] if epoch is not None else None,
        "normalization": "unix_epoch",
        "compatibility_repair_applied": False,
    }
    if epoch is None:
        return observed_at, timestamp_audit

    seconds, _ = epoch
    wall_clock_observed_at = datetime.fromtimestamp(seconds, tz=UTC).replace(
        tzinfo=TAIPEI
    )
    standard_age_seconds = (received_at - observed_at).total_seconds()
    repaired_age_seconds = (received_at - wall_clock_observed_at).total_seconds()
    offset_seconds = (observed_at - wall_clock_observed_at).total_seconds()
    if (
        abs(offset_seconds - SHIOAJI_TAIPEI_WALL_CLOCK_OFFSET_SECONDS)
        <= TIMESTAMP_REPAIR_TOLERANCE_SECONDS
        and abs(
            standard_age_seconds + SHIOAJI_TAIPEI_WALL_CLOCK_OFFSET_SECONDS
        )
        <= TIMESTAMP_REPAIR_TOLERANCE_SECONDS
        and -TIMESTAMP_REPAIR_TOLERANCE_SECONDS
        <= repaired_age_seconds
        <= max_age_seconds
    ):
        timestamp_audit.update(
            {
                "normalization": "taipei_wall_clock_epoch_repaired",
                "compatibility_repair_applied": True,
                "standard_unix_observed_at": observed_at.isoformat(),
                "offset_seconds": round(offset_seconds, 6),
            }
        )
        return wall_clock_observed_at, timestamp_audit
    return observed_at, timestamp_audit


def resolve_futures_contract(api: Any, product: str, contract_code: str) -> Any:
    canonical = re.fullmatch(rf"{re.escape(product)}(\d{{6}})", contract_code)
    if canonical:
        matches = []
        for candidate in futures_contracts(api, product):
            try:
                info = futures_contract_info(api, candidate)
            except CliError:
                continue
            if str(object_value(info, "delivery_month") or "") == canonical.group(1):
                matches.append(candidate)
        if len(matches) != 1:
            raise CliError(4, "contract_not_found", "找不到唯一的指定月份期貨契約")
        return matches[0]
    query = getattr(getattr(api, "contracts", None), "get", None)
    if callable(query):
        try:
            contract = query(contract_code)
        except Exception as exc:
            raise CliError(4, "contract_not_found", "找不到指定的明確期貨契約") from exc
    else:
        group = legacy_futures_contract_group(api, product)
        contract = getattr(group, contract_code, None)
        if contract is None:
            try:
                contract = group[contract_code]
            except Exception:
                contract = None
    if contract is None or str(object_value(contract, "code")) != contract_code:
        raise CliError(4, "contract_not_found", "找不到指定的明確期貨契約")
    return contract


def futures_contract_info(api: Any, contract: Any) -> Any:
    """Return metadata for both legacy and Shioaji 1.7 lightweight contracts."""
    delivery_month = str(object_value(contract, "delivery_month") or "")
    if re.fullmatch(r"\d{6}", delivery_month):
        return contract

    query = getattr(getattr(api, "contracts", None), "info", None)
    if not callable(query):
        raise CliError(4, "contract_delivery_month_invalid", "明確契約缺少有效交割月份")
    try:
        info = query(contract)
    except Exception as exc:
        raise CliError(4, "contract_delivery_month_invalid", "明確契約缺少有效交割月份") from exc
    if (
        info is None
        or str(object_value(info, "code") or "")
        != str(object_value(contract, "code") or "")
        or not re.fullmatch(
            r"\d{6}", str(object_value(info, "delivery_month") or "")
        )
    ):
        raise CliError(4, "contract_delivery_month_invalid", "明確契約缺少有效交割月份")
    return info


def legacy_futures_contract_group(api: Any, product: str) -> Any:
    futures = getattr(getattr(api, "Contracts", None), "Futures", None)
    root = {"TX": "TXF", "TMF": "TMF"}.get(product, product)
    for group_name in dict.fromkeys((root, product)):
        group = getattr(futures, group_name, None)
        if group is None:
            try:
                group = futures[group_name]
            except Exception:
                group = None
        if group is not None:
            return group
    raise CliError(4, "product_contracts_not_found", "找不到指定商品的期貨契約群組")


def futures_contracts(api: Any, product: str) -> list[Any]:
    root = {"TX": "TXF", "TMF": "TMF"}.get(product, product)
    query = getattr(getattr(api, "contracts", None), "futures", None)
    if callable(query):
        return list(query(root))

    return list(legacy_futures_contract_group(api, product))


def realtime_output_path(value: str) -> Path:
    path = Path(value)
    if not path.is_absolute():
        path = REPOSITORY_ROOT / path
    path = path.resolve()
    try:
        path.relative_to(REALTIME_ROOT.resolve())
    except ValueError as exc:
        raise CliError(4, "quote_output_not_allowed", "即時行情只能保存於受治理的realtime目錄") from exc
    if path.suffix.lower() != ".json":
        raise CliError(2, "quote_output_format_invalid", "即時行情輸出必須是JSON")
    if path.exists():
        raise CliError(7, "quote_output_exists", "即時行情Artifact不可覆寫")
    return path


def governed_market_json_output_path(
    value: str,
    *,
    root: Path,
    error_prefix: str,
) -> Path:
    path = Path(value)
    if not path.is_absolute():
        path = REPOSITORY_ROOT / path
    path = path.resolve()
    try:
        path.relative_to(root.resolve())
    except ValueError as exc:
        raise CliError(
            4,
            f"{error_prefix}_output_not_allowed",
            "Market Artifact必須保存於指定治理目錄",
        ) from exc
    if path.suffix.lower() != ".json":
        raise CliError(
            2,
            f"{error_prefix}_output_format_invalid",
            "Market Artifact輸出必須是JSON",
        )
    if path.exists():
        raise CliError(
            7,
            f"{error_prefix}_output_exists",
            "Market Artifact不可覆寫",
        )
    return path


def session_evidence_root() -> Path:
    return DATA_ROOT / "session-evidence"


def reconciliation_root() -> Path:
    return DATA_ROOT / "reconciliations"


def require_read_only_shioaji_context(
    context_path_value: str,
) -> tuple[dict[str, Any], Path, str]:
    context, context_path, context_hash = load_context(context_path_value)
    permission = context.get("realtime_market_data")
    permission = permission if isinstance(permission, dict) else {}
    if (
        context.get("status") != "active"
        or permission.get("source") != "sinopac_shioaji"
        or permission.get("environment") != "production_market_data"
        or permission.get("read_only_login_approved") is not True
        or permission.get("account_queries") is not False
        or permission.get("trading") is not False
        or permission.get("subscribe_trade", False) is not False
    ):
        raise CliError(
            5,
            "realtime_market_context_not_approved",
            "Context未批准永豐正式行情唯讀登入",
        )
    return context, context_path, context_hash


def product_root(product: str) -> Path:
    if product.upper() == fee_projection.PRODUCT:
        return DATA_ROOT / "finmind" / fee_projection.DATASET / fee_projection.PRODUCT
    if product.upper() == "TXO-OPTION-DAILY":
        return DATA_ROOT / "finmind" / "TaiwanOptionDaily" / "TXO-OPTION-DAILY"
    if product.upper() == "TAIWAN-MARGIN-MAINTENANCE-ALL":
        return (
            DATA_ROOT
            / "finmind"
            / "TaiwanStockMarginMaintenance"
            / "TAIWAN-MARGIN-MAINTENANCE-ALL"
        )
    if product.upper() == "TAIWAN-MARKET-CAP-NARROW-LEADERSHIP":
        return (
            DATA_ROOT
            / "finmind"
            / "TaiwanStockMarketCapLeadership"
            / "TAIWAN-MARKET-CAP-NARROW-LEADERSHIP"
        )
    if product.upper() == "TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT":
        return (
            DATA_ROOT
            / "finmind"
            / "TaiwanStockGovernmentBankBuySellSupport"
            / "TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT"
        )
    if product.upper() == "TAIEX-PRICE-INDEX":
        return DATA_ROOT / "finmind" / "TaiwanStockPrice" / "TAIEX-PRICE-INDEX"
    if product.upper() == "TAIWAN-TAIEX-TPEX-TOTAL-RETURN-RELATIVE":
        return (
            DATA_ROOT
            / "finmind"
            / "TaiwanStockTotalReturnIndex"
            / "TAIWAN-TAIEX-TPEX-TOTAL-RETURN-RELATIVE"
        )
    if product.upper() == "TAIWAN-LEVERAGED-INVERSE-ETF-ATTENTION":
        return (
            DATA_ROOT
            / "finmind"
            / "TaiwanStockPriceLeveragedInverseEtfAttention"
            / "TAIWAN-LEVERAGED-INVERSE-ETF-ATTENTION"
        )
    if product.upper() == "TAIWAN-FOUR-DIGIT-LARGE-HOLDER-SHARE":
        return (
            DATA_ROOT
            / "finmind"
            / "TaiwanStockHoldingSharesPerLargeHolderShare"
            / "TAIWAN-FOUR-DIGIT-LARGE-HOLDER-SHARE"
        )
    if product.upper() == "TAIWAN-FOUR-DIGIT-GAP-REJECTION-BREADTH":
        return (
            DATA_ROOT
            / "finmind"
            / "TaiwanStockPriceGapRejectionBreadth"
            / "TAIWAN-FOUR-DIGIT-GAP-REJECTION-BREADTH"
        )
    if product.upper() == "TAIWAN-FOUR-DIGIT-WEAK-CLOSE-BREADTH":
        return (
            DATA_ROOT
            / "finmind"
            / "TaiwanStockPriceWeakCloseBreadth"
            / "TAIWAN-FOUR-DIGIT-WEAK-CLOSE-BREADTH"
        )
    if product.upper() == "TAIWAN-FOUR-DIGIT-INTRADAY-RETURN-DISPERSION":
        return (
            DATA_ROOT
            / "finmind"
            / "TaiwanStockPriceIntradayReturnDispersion"
            / "TAIWAN-FOUR-DIGIT-INTRADAY-RETURN-DISPERSION"
        )
    if product.upper() == "TAIWAN-DAY-TRADING-BREADTH":
        return (
            DATA_ROOT
            / "finmind"
            / "TaiwanStockDayTradingBreadth"
            / "TAIWAN-DAY-TRADING-BREADTH"
        )
    if product.upper() == "TAIWAN-SBL-SHORT-PRESSURE":
        return (
            DATA_ROOT
            / "finmind"
            / "TaiwanDailyShortSaleBalances"
            / "TAIWAN-SBL-SHORT-PRESSURE"
        )
    if product.upper() == "TAIWAN-MARGIN-SHORT-COVERING-BREADTH":
        return (
            DATA_ROOT
            / "finmind"
            / "TaiwanDailyShortSaleBalances"
            / "TAIWAN-MARGIN-SHORT-COVERING-BREADTH"
        )
    if product.upper() == "TAIWAN-TOTAL-MARGIN-PURCHASE-MONEY":
        return (
            DATA_ROOT
            / "finmind"
            / "TaiwanStockTotalMarginPurchaseShortSale"
            / "TAIWAN-TOTAL-MARGIN-PURCHASE-MONEY"
        )
    if product.upper() == "TAIWAN-FOREIGN-TRUST-AGREEMENT-CLOSE-VALUE":
        return (
            DATA_ROOT
            / "finmind"
            / "TaiwanStockInstitutionalAgreementCloseValue"
            / "TAIWAN-FOREIGN-TRUST-AGREEMENT-CLOSE-VALUE"
        )
    if product.upper() == "TAIWAN-FOREIGN-TRUST-AGREEMENT-BREADTH":
        return (
            DATA_ROOT
            / "finmind"
            / "TaiwanStockInstitutionalAgreementBreadth"
            / "TAIWAN-FOREIGN-TRUST-AGREEMENT-BREADTH"
        )
    if product.upper() == "TAIWAN-FOREIGN-TRUST-DISAGREEMENT-BREADTH":
        return (
            DATA_ROOT
            / "finmind"
            / "TaiwanStockInstitutionalDisagreementBreadth"
            / "TAIWAN-FOREIGN-TRUST-DISAGREEMENT-BREADTH"
        )
    if product.upper() == "TAIWAN-FOREIGN-BUY-BREADTH":
        return (
            DATA_ROOT
            / "finmind"
            / "TaiwanStockInstitutionalInvestorsBuySellBreadth"
            / "TAIWAN-FOREIGN-BUY-BREADTH"
        )
    if product.upper() == "TAIWAN-FOUR-DIGIT-BREADTH":
        return (
            DATA_ROOT
            / "finmind"
            / "TaiwanStockPriceBreadth"
            / "TAIWAN-FOUR-DIGIT-BREADTH"
        )
    if product.upper() == "TAIWAN-DOWN-TURNOVER-SHARE":
        return (
            DATA_ROOT
            / "finmind"
            / "TaiwanStockPriceDirectionalTurnover"
            / "TAIWAN-DOWN-TURNOVER-SHARE"
        )
    if product.upper() == "TAIWAN-TOP10-TURNOVER-CONCENTRATION":
        return (
            DATA_ROOT
            / "finmind"
            / "TaiwanStockPriceTurnoverConcentration"
            / "TAIWAN-TOP10-TURNOVER-CONCENTRATION"
        )
    if product.upper() == "TAIWAN-STOCK-DAILY-ALL":
        return (
            DATA_ROOT
            / "finmind"
            / "TaiwanStockPrice"
            / "TAIWAN-STOCK-DAILY-ALL"
        )
    if product.upper() == "TWSE-BREADTH":
        return DATA_ROOT / "twse" / "MarketBreadth" / "TWSE-BREADTH"
    if product.upper() == "TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN":
        return (
            DATA_ROOT
            / "twse"
            / "TwseSectorTotalReturn"
            / "TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN"
        )
    if product.upper() == "US-RISK":
        return DATA_ROOT / "official" / "GlobalDailyClose" / "US-RISK"
    if product.upper() == "TX-INSTITUTIONAL":
        return DATA_ROOT / "finmind" / "InstitutionalDerivatives" / "TX-INSTITUTIONAL"
    if product.upper() == "TX-DEALER-HEDGING":
        return DATA_ROOT / "finmind" / "InstitutionalDerivatives" / "TX-DEALER-HEDGING"
    if product.upper() == "TX-LARGE-TRADER":
        return DATA_ROOT / "taifex" / "LargeTraderOpenInterest" / "TX-LARGE-TRADER"
    if product.upper() == "TXO-PUT-CALL":
        return DATA_ROOT / "taifex" / "PutCallRatio" / "TXO-PUT-CALL"
    if product.upper() == "TAIFEX-TX-CLOSING-BID-ASK":
        return DATA_ROOT / "taifex" / "DailyMarketReportFut" / "TAIFEX-TX-CLOSING-BID-ASK"
    return DATA_ROOT / "finmind" / "TaiwanFuturesDaily" / product.upper()


def parse_date(value: str, label: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise CliError(2, "invalid_date", f"{label}必須使用 YYYY-MM-DD") from exc


def numeric(value: Any) -> float | None:
    if value is None or value == "" or value == "-":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def canonical_rows(rows: list[dict[str, Any]]) -> bytes:
    lines = [
        json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        for row in rows
    ]
    return (("\n".join(lines) + "\n") if lines else "").encode("utf-8")


def persist_immutable_snapshot(
    *,
    run_id: str,
    source: str,
    dataset: str,
    product: str,
    start_date: date,
    end_date: date,
    rows: list[dict[str, Any]],
    evidence: list[dict[str, Any]],
    manifest_extra: dict[str, Any] | None = None,
    allow_empty: bool = False,
) -> dict[str, Any]:
    target_root = product_root(product)
    snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
    data_path = target_root / f"{snapshot_name}.jsonl"
    manifest_path = target_root / f"{snapshot_name}.manifest.json"
    index_path = target_root / "latest-index.json"
    raw = canonical_rows(rows)
    digest = hashlib.sha256(raw).hexdigest()
    dates = sorted({str(row["date"]) for row in rows})
    if not dates and not allow_empty:
        raise CliError(4, "data_unavailable", f"{dataset} returned no dated observations")
    data_start = dates[0] if dates else None
    data_end = dates[-1] if dates else None

    target_root.mkdir(parents=True, exist_ok=True)
    temporary_path = target_root / f".{snapshot_name}.jsonl.tmp"
    temporary_path.write_bytes(raw)
    temporary_path.replace(data_path)
    fetched_at = now_iso()
    manifest = {
        "schema_version": "1",
        "snapshot_id": run_id,
        "run_id": run_id,
        "source": source,
        "dataset": dataset,
        "product": product,
        "requested_start": start_date.isoformat(),
        "requested_end": end_date.isoformat(),
        "data_start": data_start,
        "data_end": data_end,
        "fetched_at": fetched_at,
        "record_count": len(rows),
        "data_path": str(data_path),
        "sha256": digest,
        "immutable": True,
        "read_only": True,
        "order_effect": "none",
        "paper_effect": "none",
        "live_effect": "none",
        **(manifest_extra or {}),
    }
    manifest_bytes = (
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    ).encode("utf-8")
    manifest_temporary_path = target_root / f".{snapshot_name}.manifest.json.tmp"
    manifest_temporary_path.write_bytes(manifest_bytes)
    manifest_temporary_path.replace(manifest_path)
    manifest_hash = hashlib.sha256(manifest_bytes).hexdigest()

    existing_snapshots: list[dict[str, Any]] = []
    if index_path.is_file():
        try:
            existing_index = json.loads(index_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "snapshot_index_invalid", f"{dataset} Snapshot Index is invalid") from exc
        if (
            not isinstance(existing_index, dict)
            or existing_index.get("source") != source
            or existing_index.get("dataset") != dataset
            or existing_index.get("product") != product
            or not isinstance(existing_index.get("snapshots"), list)
        ):
            raise CliError(
                4,
                "snapshot_index_invalid",
                f"{dataset} Snapshot Index identity is inconsistent",
            )
        existing_snapshots = list(existing_index["snapshots"])
    index = {
        "schema_version": "1",
        "source": source,
        "dataset": dataset,
        "product": product,
        "updated_at": fetched_at,
        "snapshots": [
            *existing_snapshots,
            {
                "snapshot_id": run_id,
                "requested_start": start_date.isoformat(),
                "requested_end": end_date.isoformat(),
                "data_start": data_start,
                "data_end": data_end,
                "fetched_at": fetched_at,
                "manifest_path": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "data_path": str(data_path),
                "data_sha256": digest,
            },
        ],
    }
    index_bytes = (json.dumps(index, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    index_temporary_path = target_root / f".latest-index.{run_id}.json.tmp"
    index_temporary_path.write_bytes(index_bytes)
    index_temporary_path.replace(index_path)
    index_hash = hashlib.sha256(index_bytes).hexdigest()
    evidence.extend(
        [
            {"type": "dataset", "path": str(data_path), "sha256": digest},
            {"type": "manifest", "path": str(manifest_path), "sha256": manifest_hash},
            {
                "type": "snapshot_index",
                "path": str(index_path),
                "sha256": index_hash,
                "mutable_selector_only": True,
            },
        ]
    )
    return {
        "source": source,
        "dataset": dataset,
        "product": product,
        "record_count": len(rows),
        "data_start": data_start,
        "data_end": data_end,
        "artifact": str(data_path),
        "manifest": str(manifest_path),
        "manifest_sha256": manifest_hash,
        "snapshot_index": str(index_path),
        "snapshot_index_sha256": index_hash,
        "immutable_snapshot": True,
        "sha256": digest,
        "read_only": True,
        "order_effect": "none",
        "paper_effect": "none",
        "live_effect": "none",
    }


def request_finmind_futures_daily(
    token: str,
    product: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_futures_daily(
            token,
            product,
            start_date,
            end_date,
            expected_fields=EXPECTED_FIELDS,
        )
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_option_daily(
    token: str,
    product: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_option_daily(
            token,
            product,
            start_date,
            end_date,
            expected_fields=OPTION_DAILY_EXPECTED_FIELDS,
        )
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_margin_maintenance_all(
    token: str,
    trading_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_margin_maintenance_all(
            token,
            trading_date,
            expected_fields=MARGIN_MAINTENANCE_EXPECTED_FIELDS,
        )
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_securities_lending_all(
    token: str,
    trading_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_securities_lending_all(
            token,
            trading_date,
            expected_fields=SECURITIES_LENDING_EXPECTED_FIELDS,
        )
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_dealer_trading_volume(
    token: str,
    *,
    dataset: str,
    product_id: str,
    start_date: date,
    end_date: date,
    expected_fields: set[str],
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_dealer_trading_volume(
            token,
            dataset=dataset,
            product_id=product_id,
            start_date=start_date,
            end_date=end_date,
            expected_fields=expected_fields,
        )
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_futures_tick(token: str, futures_id: str, trading_date: date) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_futures_tick(token, futures_id, trading_date, FUTURES_TICK_EXPECTED_FIELDS)
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_loan_collateral_all(token: str, trading_date: date) -> list[dict[str, Any]]:
    try: return market_sources.fetch_finmind_loan_collateral_all(token, trading_date)
    except market_sources.MarketSourceError as exc: raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def normalize_finmind_margin_maintenance_rows(
    rows: list[dict[str, Any]],
    *,
    trading_date: date,
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in rows:
        missing = MARGIN_MAINTENANCE_EXPECTED_FIELDS - set(row)
        if missing:
            raise CliError(
                4,
                "margin_maintenance_schema_mismatch",
                "融資維持率資料欄位與契約不符",
                {"missing_fields": sorted(missing)},
            )
        if str(row.get("date")) != trading_date.isoformat():
            raise CliError(4, "margin_maintenance_date_mismatch", "融資維持率資料包含非指定日期")
        stock_id = str(row.get("stock_id", "")).strip()
        if not stock_id or stock_id in seen:
            raise CliError(4, "margin_maintenance_identity_invalid", "融資維持率股票代碼空白或重複")
        seen.add(stock_id)
        values: dict[str, float] = {}
        for field in (
            "margin_balance",
            "margin_cost",
            "margin_ratio",
            "margin_maintenance",
        ):
            value = numeric(row[field])
            if value is None or not math.isfinite(value):
                raise CliError(4, "margin_maintenance_numeric_invalid", f"{field}不是有效有限數值")
            values[field] = value
        if (
            values["margin_balance"] < 0
            or values["margin_cost"] <= 0
            or values["margin_ratio"] <= 0
            or values["margin_maintenance"] <= 0
        ):
            raise CliError(4, "margin_maintenance_numeric_invalid", "融資維持率數值超出允許範圍")
        normalized.append(
            {
                "date": trading_date.isoformat(),
                "stock_id": stock_id,
                "margin_balance": values["margin_balance"],
                "margin_cost": values["margin_cost"],
                "margin_ratio": values["margin_ratio"],
                "margin_maintenance": values["margin_maintenance"],
            }
        )
    if not normalized:
        raise CliError(4, "margin_maintenance_data_unavailable", "沒有完整融資維持率資料")
    return sorted(normalized, key=lambda item: item["stock_id"])


def normalize_finmind_securities_lending_rows(
    rows: list[dict[str, Any]],
    *,
    trading_date: date,
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for row in rows:
        missing = SECURITIES_LENDING_EXPECTED_FIELDS - set(row)
        if missing:
            raise CliError(
                4,
                "securities_lending_schema_mismatch",
                "借券成交資料欄位與契約不符",
                {"missing_fields": sorted(missing)},
            )
        if str(row.get("date")) != trading_date.isoformat():
            raise CliError(4, "securities_lending_date_mismatch", "借券成交資料包含非指定日期")
        stock_id = str(row.get("stock_id", "")).strip()
        transaction_type = str(row.get("transaction_type", "")).strip()
        return_date = row.get("original_return_date")
        volume = numeric(row.get("volume"))
        fee_rate = numeric(row.get("fee_rate"))
        close = numeric(row.get("close"))
        lending_period = numeric(row.get("original_lending_period"))
        if not stock_id or not transaction_type:
            raise CliError(4, "securities_lending_identity_invalid", "借券成交股票或交易類型空白")
        invalid_fields: list[str] = []
        if volume is None or not math.isfinite(volume) or volume <= 0 or not volume.is_integer():
            invalid_fields.append("volume")
        if fee_rate is None or not math.isfinite(fee_rate) or fee_rate < 0:
            invalid_fields.append("fee_rate")
        if close is None or not math.isfinite(close) or close <= 0:
            invalid_fields.append("close")
        if (
            lending_period is None
            or not math.isfinite(lending_period)
            or lending_period < 0
            or not lending_period.is_integer()
        ):
            invalid_fields.append("original_lending_period")
        if invalid_fields:
            raise CliError(
                4,
                "securities_lending_numeric_invalid",
                "借券成交數值或約定日期不合理",
                {
                    "date": trading_date.isoformat(),
                    "stock_id": stock_id,
                    "invalid_fields": invalid_fields,
                    "values": {
                        "volume": row.get("volume"),
                        "fee_rate": row.get("fee_rate"),
                        "close": row.get("close"),
                        "original_return_date": return_date,
                        "original_lending_period": row.get("original_lending_period"),
                    },
                },
            )
        normalized.append(
            {
                "date": trading_date.isoformat(),
                "stock_id": stock_id,
                "transaction_type": transaction_type,
                "volume": int(volume),
                "fee_rate": fee_rate,
                "close": close,
                "original_return_date": return_date,
                "original_lending_period": int(lending_period),
            }
        )
    if not normalized:
        raise CliError(4, "securities_lending_data_unavailable", "沒有完整借券成交資料")
    return sorted(
        normalized,
        key=lambda item: (
            item["stock_id"],
            item["transaction_type"],
            item["fee_rate"],
            item["volume"],
            item["original_return_date"],
            item["original_lending_period"],
        ),
    )


def normalize_finmind_dealer_volume_rows(
    rows: list[dict[str, Any]],
    *,
    trading_date: date,
    instrument_type: str,
    instrument_id: str,
) -> list[dict[str, Any]]:
    id_field = "futures_id" if instrument_type == "futures" else "option_id"
    expected = FUTURES_DEALER_VOLUME_EXPECTED_FIELDS if instrument_type == "futures" else OPTION_DEALER_VOLUME_EXPECTED_FIELDS
    normalized: list[dict[str, Any]] = []
    seen: set[tuple[str, bool]] = set()
    for row in rows:
        missing = expected - set(row)
        if missing:
            raise CliError(4, "dealer_volume_schema_mismatch", "券商成交量欄位與契約不符", {"missing_fields": sorted(missing)})
        if str(row.get("date")) != trading_date.isoformat() or str(row.get(id_field)) != instrument_id:
            raise CliError(4, "dealer_volume_identity_invalid", "券商成交量日期或商品不符")
        dealer_code = str(row.get("dealer_code", "")).strip()
        dealer_name = str(row.get("dealer_name", "")).strip()
        raw_after_hour = row.get("is_after_hour")
        if raw_after_hour not in (False, True, 0, 1):
            raise CliError(4, "dealer_volume_session_invalid", "券商成交量日夜盤欄位無效")
        after_hour = bool(raw_after_hour)
        volume = numeric(row.get("volume"))
        key = (dealer_code, after_hour)
        if (
            not dealer_code
            or not dealer_name
            or key in seen
            or volume is None
            or not math.isfinite(volume)
            or volume < 0
            or not volume.is_integer()
        ):
            raise CliError(4, "dealer_volume_row_invalid", "券商成交量資料列無效或重複")
        seen.add(key)
        normalized.append(
            {
                "date": trading_date.isoformat(),
                "dealer_code": dealer_code,
                "dealer_name": dealer_name,
                "instrument_type": instrument_type,
                "instrument_id": instrument_id,
                "volume": int(volume),
                "is_after_hour": after_hour,
            }
        )
    if not normalized:
        raise CliError(4, "dealer_volume_data_unavailable", "沒有完整券商成交量資料")
    return sorted(normalized, key=lambda item: (item["instrument_id"], item["is_after_hour"], item["dealer_code"]))


def dealer_volume_summary(rows: list[dict[str, Any]], instrument_id: str) -> dict[str, Any]:
    positive = [
        int(row["volume"])
        for row in rows
        if row["instrument_id"] == instrument_id
        and row["is_after_hour"] is False
        and int(row["volume"]) > 0
    ]
    total = sum(positive)
    if total <= 0:
        raise CliError(4, "dealer_volume_day_session_unavailable", f"{instrument_id}日盤沒有正成交量")
    return {
        "positive_dealer_count": len(positive),
        "total_volume": total,
        "hhi": sum((volume / total) ** 2 for volume in positive),
    }


def select_expiry_safe_tick_contract(contracts: set[str], trading_date: date) -> str:
    """Select the earliest listed monthly TX contract with >3 verified trading days left."""
    tx_rows, _ = load_rows("TX")
    trading_dates = sorted({parse_date(str(row["date"]), "TX交易日期") for row in tx_rows if row.get("trading_session") == "position"})
    candidates: list[tuple[date, str]] = []
    for contract in sorted(contracts):
        if not re.fullmatch(r"\d{6}", contract):
            continue
        nominal = third_wednesday(int(contract[:4]), int(contract[4:]))
        adjusted = next((day for day in trading_dates if day >= nominal), None)
        if adjusted is None:
            continue
        remaining = sum(trading_date < day <= adjusted for day in trading_dates)
        if remaining > 3:
            candidates.append((adjusted, contract))
    if not candidates:
        raise CliError(4, "futures_tick_expiry_safe_contract_unavailable", "沒有到期安全的近月TX Tick契約")
    return min(candidates)[1]


def summarize_tick_time_burst(raw_rows: list[dict[str, Any]], trading_date: date) -> dict[str, Any]:
    normalized: list[tuple[datetime, str, float]] = []
    for row in raw_rows:
        try:
            timestamp = datetime.fromisoformat(str(row["date"])); price = float(row["price"]); volume = float(row["volume"])
        except (KeyError, TypeError, ValueError):
            raise CliError(4, "futures_tick_value_invalid", "Tick時間或數值無效")
        contract = str(row.get("contract_date", ""))
        if timestamp.date() != trading_date or not re.fullmatch(r"\d{6}", contract):
            continue
        if not math.isfinite(price) or price <= 0 or not math.isfinite(volume) or volume <= 0 or not volume.is_integer():
            continue
        if time(8, 45) <= timestamp.time() <= time(13, 44, 59): normalized.append((timestamp, contract, price))
    if not normalized: raise CliError(4, "futures_tick_day_session_empty", "指定日期沒有可用日盤TX單腿Tick")
    selected = select_expiry_safe_tick_contract({contract for _, contract, _ in normalized}, trading_date)
    selected_ticks = sorted((timestamp, price) for timestamp, contract, price in normalized if contract == selected)
    early = [(timestamp, price) for timestamp, price in selected_ticks if time(8,45) <= timestamp.time() < time(9,15)]
    if not early: raise CliError(4, "futures_tick_early_session_empty", "近月契約早盤30分鐘沒有Tick")
    minute_counts: dict[str, int] = defaultdict(int)
    for timestamp, _ in early: minute_counts[timestamp.strftime("%H:%M")] += 1
    entry = next((price for timestamp, price in selected_ticks if timestamp.time() >= time(9,15)), None)
    exit_price = next((price for timestamp, price in reversed(selected_ticks) if timestamp.time() <= time(13,44,59)), None)
    return {"date": trading_date.isoformat(), "contract_date": selected, "early_tick_count": len(early), "max_minute_tick_count": max(minute_counts.values()), "burst_share": max(minute_counts.values()) / len(early), "early_open": early[0][1], "early_close": early[-1][1], "early_absolute_return": abs(early[-1][1] / early[0][1] - 1.0), "post_0915_entry_price": entry, "day_exit_price": exit_price, "observation_status": "complete", "decision_usable_from": "same_day_after_09_15"}


def taiwan_research_request_dates(start_date: date, end_date: date) -> list[date]:
    """Use the verified TX history as the bounded Taiwan trading-day calendar."""

    rows, _ = load_rows("TX")
    dates = sorted(
        {
            parse_date(str(row.get("date")), "TX交易日期")
            for row in rows
            if str(row.get("futures_id", "")).upper() == "TX"
            and start_date <= parse_date(str(row.get("date")), "TX交易日期") <= end_date
        }
    )
    if not dates:
        raise CliError(4, "margin_maintenance_trading_dates_unavailable", "指定期間沒有可驗證的TX交易日")
    return dates


def normalize_finmind_option_daily_rows(
    rows: list[dict[str, Any]],
    *,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    seen: set[tuple[str, str, float, str, str]] = set()
    numeric_fields = (
        "strike_price",
        "open",
        "max",
        "min",
        "close",
        "volume",
        "settlement_price",
        "open_interest",
    )
    for row in rows:
        missing = OPTION_DAILY_EXPECTED_FIELDS - set(row)
        if missing:
            raise CliError(
                4,
                "option_daily_schema_mismatch",
                "FinMind 選擇權資料欄位與契約不符",
                {"missing_fields": sorted(missing)},
            )
        try:
            observed_date = date.fromisoformat(str(row["date"]))
        except ValueError as exc:
            raise CliError(4, "option_daily_date_invalid", "選擇權日期格式無效") from exc
        if not start_date <= observed_date <= end_date:
            raise CliError(4, "option_daily_date_mismatch", "選擇權資料超出請求日期範圍")
        if str(row["option_id"]).upper() != "TXO":
            raise CliError(4, "option_daily_product_invalid", "選擇權資料包含非 TXO 商品")
        contract = str(row["contract_date"])
        if not re.fullmatch(r"\d{6}(?:W[1-5]|F[1-5])?", contract):
            raise CliError(
                4,
                "option_daily_contract_invalid",
                "選擇權契約代碼無效",
                {"contract_date": contract},
            )
        call_put = str(row["call_put"]).lower()
        if call_put not in {"call", "put"}:
            raise CliError(4, "option_daily_call_put_invalid", "選擇權買賣權識別無效")
        session = str(row["trading_session"])
        if session not in {"position", "after_market"}:
            raise CliError(4, "option_daily_session_invalid", "選擇權交易時段無效")
        values: dict[str, float] = {}
        for field in numeric_fields:
            value = numeric(row[field])
            if value is None or not math.isfinite(value) or value < 0:
                raise CliError(4, "option_daily_numeric_invalid", "選擇權數值無效")
            values[field] = value
        if values["strike_price"] <= 0 or values["max"] < values["min"]:
            raise CliError(4, "option_daily_price_invalid", "選擇權價格關係無效")
        identity = (
            observed_date.isoformat(),
            contract,
            values["strike_price"],
            call_put,
            session,
        )
        if identity in seen:
            raise CliError(
                4,
                "option_daily_duplicate_identity",
                "選擇權資料包含重複契約識別",
            )
        seen.add(identity)
        if session != "position":
            continue
        normalized.append(
            {
                "date": observed_date.isoformat(),
                "option_id": "TXO",
                "contract_date": contract,
                "strike_price": values["strike_price"],
                "call_put": call_put,
                "open": values["open"],
                "max": values["max"],
                "min": values["min"],
                "close": values["close"],
                "volume": values["volume"],
                "settlement_price": values["settlement_price"],
                "open_interest": values["open_interest"],
                "trading_session": "position",
            }
        )
    if not normalized:
        raise CliError(4, "option_daily_data_unavailable", "沒有完整 TXO 日盤選擇權資料")
    return normalized


def request_official_us_risk_daily(
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_official_us_risk_daily(start_date, end_date)
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_foreign_derivatives_positioning(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_foreign_derivatives_positioning(
            token,
            start_date,
            end_date,
        )
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_dealer_derivatives_positioning(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_dealer_derivatives_positioning(
            token,
            start_date,
            end_date,
        )
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_entitlement(token: str) -> dict[str, int]:
    try:
        return market_sources.fetch_finmind_entitlement(token)
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_all_stock_daily(
    token: str,
    trading_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_all_stock_daily(token, trading_date)
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_four_digit_breadth(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_four_digit_breadth(
            token,
            start_date,
            end_date,
        )
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_four_digit_intraday_return_dispersion(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_four_digit_intraday_return_dispersion(
            token,
            start_date,
            end_date,
        )
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_four_digit_gap_rejection_breadth(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_four_digit_gap_rejection_breadth(
            token,
            start_date,
            end_date,
        )
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_four_digit_weak_close_breadth(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_four_digit_weak_close_breadth(
            token,
            start_date,
            end_date,
        )
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_four_digit_down_turnover_share(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_four_digit_down_turnover_share(
            token,
            start_date,
            end_date,
        )
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_four_digit_top10_turnover_concentration(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_four_digit_top10_turnover_concentration(
            token,
            start_date,
            end_date,
        )
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_four_digit_day_trading_counts(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_four_digit_day_trading_counts(
            token,
            start_date,
            end_date,
        )
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_four_digit_large_holder_share(
    token: str,
    observation_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_four_digit_large_holder_share(
            token,
            observation_date,
        )
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def load_turnover_denominator_counts(
    start_date: date,
    end_date: date,
) -> tuple[dict[str, int], list[dict[str, Any]]]:
    """Load verified positive-turnover counts from immutable concentration snapshots."""

    root = product_root("TAIWAN-TOP10-TURNOVER-CONCENTRATION")
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "day_trading_denominator_missing", "Turnover denominator index is unavailable")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "day_trading_denominator_invalid", "Turnover denominator index is invalid") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "finmind"
        or index.get("dataset") != "TaiwanStockPriceTurnoverConcentration"
        or index.get("product") != "TAIWAN-TOP10-TURNOVER-CONCENTRATION"
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "day_trading_denominator_invalid", "Turnover denominator identity is invalid")
    counts: dict[str, int] = {}
    evidence: list[dict[str, Any]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "day_trading_denominator_invalid", "Turnover denominator entry is invalid")
        try:
            requested_start = parse_date(snapshot.get("requested_start"), "denominator start date")
            requested_end = parse_date(snapshot.get("requested_end"), "denominator end date")
        except (TypeError, AttributeError) as exc:
            raise CliError(4, "day_trading_denominator_invalid", "Turnover denominator range is invalid") from exc
        if requested_end < start_date or requested_start > end_date:
            continue
        manifest_path = resolve_relocated_artifact_path(root, snapshot.get("manifest_path", ""))
        data_path = resolve_relocated_artifact_path(root, snapshot.get("data_path", ""))
        if not manifest_path.is_file() or not data_path.is_file():
            raise CliError(4, "day_trading_denominator_missing", "Turnover denominator files are missing")
        manifest_hash = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
        data_hash = hashlib.sha256(data_path.read_bytes()).hexdigest()
        if manifest_hash != snapshot.get("manifest_sha256") or data_hash != snapshot.get("data_sha256"):
            raise CliError(4, "day_trading_denominator_integrity_failed", "Turnover denominator hash check failed")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "day_trading_denominator_invalid", "Turnover denominator manifest is invalid") from exc
        if (
            manifest.get("source") != "finmind"
            or manifest.get("dataset") != "TaiwanStockPriceTurnoverConcentration"
            or manifest.get("product") != "TAIWAN-TOP10-TURNOVER-CONCENTRATION"
            or manifest.get("sha256") != data_hash
            or manifest.get("immutable") is not True
        ):
            raise CliError(4, "day_trading_denominator_invalid", "Turnover denominator contract is invalid")
        for line in data_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                row_date = parse_date(row.get("date"), "denominator date")
                count = int(row["positive_turnover_security_count"])
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise CliError(4, "day_trading_denominator_invalid", "Turnover denominator row is invalid") from exc
            if start_date <= row_date <= end_date:
                if count < 100:
                    raise CliError(4, "day_trading_denominator_invalid", "Turnover denominator coverage is invalid")
                counts[row_date.isoformat()] = count
        evidence.append(
            {
                "type": "denominator_manifest",
                "path": str(manifest_path),
                "sha256": manifest_hash,
                "data_path": str(data_path),
                "data_sha256": data_hash,
            }
        )
    if not counts:
        raise CliError(4, "day_trading_denominator_missing", "Turnover denominator has no matching observations")
    return counts, evidence


def request_finmind_foreign_buy_breadth(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_foreign_buy_breadth(
            token,
            start_date,
            end_date,
        )
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_foreign_trust_agreement_breadth(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_foreign_trust_agreement_breadth(
            token,
            start_date,
            end_date,
        )
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_foreign_trust_disagreement_breadth(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_foreign_trust_disagreement_breadth(
            token,
            start_date,
            end_date,
        )
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_foreign_trust_agreement_close_value(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_foreign_trust_agreement_close_value(
            token,
            start_date,
            end_date,
        )
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_total_margin_purchase_money(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_total_margin_purchase_money(
            token,
            start_date,
            end_date,
        )
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_sbl_short_pressure(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_sbl_short_pressure(
            token,
            start_date,
            end_date,
        )
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_margin_short_covering_breadth(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_margin_short_covering_breadth(
            token,
            start_date,
            end_date,
        )
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_leveraged_inverse_etf_attention(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_leveraged_inverse_etf_attention(
            token,
            start_date,
            end_date,
        )
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_taifex_large_trader_open_interest(
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_taifex_large_trader_open_interest(start_date, end_date)
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_taifex_put_call_ratio(
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_taifex_put_call_ratio(start_date, end_date)
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_taifex_daily_futures_report(trading_date: date) -> str:
    try:
        return market_sources.fetch_taifex_daily_futures_report(trading_date)
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def parse_taifex_tx_closing_bid_ask(document: str, trading_date: date) -> list[dict[str, Any]]:
    """Parse official day-session TX rows and reject an ambiguous report schema."""

    date_variants = {
        trading_date.strftime("%Y/%m/%d"),
        f"{trading_date.year}/{trading_date.month}/{trading_date.day}",
        trading_date.isoformat(),
    }
    if not any(date_text in document for date_text in date_variants):
        raise CliError(4, "taifex_closing_bid_ask_date_mismatch", "TAIFEX report date does not match request")
    parser = HtmlTableParser()
    parser.feed(document)
    headers: list[str] | None = None
    for row in parser.rows:
        normalized = [cell.replace("*", "").replace(" ", "") for cell in row]
        if "契約" in normalized and "最後最佳買價" in normalized and "最後最佳賣價" in normalized:
            headers = normalized
            break
    if headers is None:
        raise CliError(4, "taifex_closing_bid_ask_schema_mismatch", "TAIFEX report lacks final best bid/ask columns")
    contract_index = headers.index("契約")
    month_index = next((index for index, cell in enumerate(headers) if "到期月份" in cell), None)
    bid_index = headers.index("最後最佳買價")
    ask_index = headers.index("最後最佳賣價")
    if month_index is None:
        raise CliError(4, "taifex_closing_bid_ask_schema_mismatch", "TAIFEX report lacks contract month")
    rows: list[dict[str, Any]] = []
    header_seen = False
    for row in parser.rows:
        normalized = [cell.replace("*", "").replace(" ", "") for cell in row]
        if normalized == headers:
            header_seen = True
            continue
        if not header_seen or len(row) <= max(contract_index, month_index, bid_index, ask_index):
            continue
        if str(row[contract_index]).strip().upper() != "TX":
            continue
        contract = re.sub(r"\s+", "", str(row[month_index]))
        bid = numeric(row[bid_index])
        ask = numeric(row[ask_index])
        if not re.fullmatch(r"\d{6}", contract):
            # The official report also labels calendar-spread rows as TX.  They are
            # not explicit monthly contracts and are outside this data contract.
            continue
        if bid is None or ask is None:
            # Far-month contracts can legitimately have no final two-sided quote.
            # They are not executable observations for this product.
            continue
        if not all(math.isfinite(value) and value > 0 for value in (bid, ask)) or ask < bid:
            raise CliError(4, "taifex_closing_bid_ask_value_invalid", "TAIFEX final best bid/ask is invalid")
        rows.append(
            {
                "date": trading_date.isoformat(),
                "futures_id": "TX",
                "contract_date": contract,
                "trading_session": "position",
                "best_bid": bid,
                "best_ask": ask,
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            }
        )
    if not rows:
        raise CliError(4, "taifex_closing_bid_ask_unavailable", "TAIFEX report has no complete TX day-session bid/ask row")
    if len({row["contract_date"] for row in rows}) != len(rows):
        raise CliError(4, "taifex_closing_bid_ask_duplicate", "TAIFEX report has duplicate TX contract rows")
    return rows


def normalize_taifex_archive_column(value: Any) -> str:
    """Normalize official CSV headers without guessing their meaning."""

    return re.sub(r"\s+", "", str(value).lstrip("\ufeff").replace("*", ""))


def parse_taifex_archive_date(value: Any) -> date:
    """Parse Gregorian or ROC dates used by official TAIFEX annual CSV exports."""

    text = str(value).strip().lstrip("\ufeff")
    normalized = text.replace("/", "-")
    try:
        return date.fromisoformat(normalized)
    except ValueError:
        pass
    match = re.fullmatch(r"(\d{1,3})-(\d{1,2})-(\d{1,2})", normalized)
    if match is None:
        raise CliError(4, "taifex_annual_zip_date_invalid", "TAIFEX annual ZIP has an invalid trading date")
    year, month, day = (int(component) for component in match.groups())
    if year < 1911:
        year += 1911
    try:
        return date(year, month, day)
    except ValueError as exc:
        raise CliError(4, "taifex_annual_zip_date_invalid", "TAIFEX annual ZIP has an invalid trading date") from exc


def taifex_annual_archive_header_indexes(header: list[str]) -> dict[str, int]:
    normalized = [normalize_taifex_archive_column(value) for value in header]
    if len(set(normalized)) != len(normalized):
        raise CliError(4, "taifex_annual_zip_schema_mismatch", "TAIFEX annual ZIP has duplicate headers")

    def exact(*names: str) -> int | None:
        return next((index for index, value in enumerate(normalized) if value in names), None)

    indexes = {
        "date": exact("交易日期", "日期", "date"),
        "contract": exact("契約", "商品代號", "contract"),
        "month": next((index for index, value in enumerate(normalized) if "到期月份" in value), None),
        "best_bid": exact("最後最佳買價", "finalbestbid", "bestbid"),
        "best_ask": exact("最後最佳賣價", "finalbestask", "bestask"),
        "session": exact("交易時段", "交易時間", "tradingsession"),
    }
    if any(value is None for value in indexes.values()):
        raise CliError(
            4,
            "taifex_annual_zip_schema_mismatch",
            "TAIFEX annual ZIP lacks date, contract, month, final bid/ask, or session columns",
        )
    return {key: int(value) for key, value in indexes.items()}


def is_taifex_day_session(value: Any) -> bool:
    normalized = normalize_taifex_archive_column(value).lower()
    if normalized in {"一般", "一般交易時段", "日盤", "position", "day"}:
        return True
    if normalized in {"盤後", "盤後交易時段", "夜盤", "after_market", "aftermarket", "night"}:
        return False
    raise CliError(
        4,
        "taifex_annual_zip_session_invalid",
        "TAIFEX annual ZIP has an unknown trading session",
        {"observed_session": str(value).strip()},
    )


def parse_taifex_tx_closing_bid_ask_annual_zip(
    archive_path: Path,
    *,
    start_date: date,
    end_date: date,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Read one owner-provided official annual export into the day-session contract."""

    if not archive_path.is_file() or archive_path.suffix.lower() != ".zip":
        raise CliError(2, "taifex_annual_zip_invalid", "TAIFEX annual input must be an existing .zip file")
    archive_digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    archive_year = start_date.year
    if end_date.year != archive_year or start_date != date(archive_year, 1, 1) or end_date != date(archive_year, 12, 31):
        raise CliError(
            2,
            "taifex_annual_zip_range_invalid",
            "TAIFEX annual ZIP import requires exactly one complete calendar year",
        )
    expected_member = f"{archive_year}_fut.csv"
    try:
        with zipfile.ZipFile(archive_path) as archive:
            members = [member for member in archive.infolist() if not member.is_dir()]
            if len(members) != 1 or members[0].filename != expected_member:
                raise CliError(
                    4,
                    "taifex_annual_zip_member_invalid",
                    "TAIFEX annual ZIP must contain exactly its expected annual futures CSV",
                )
            member = members[0]
            if member.flag_bits & 0x1 or member.file_size <= 0 or member.file_size > 256 * 1024 * 1024:
                raise CliError(4, "taifex_annual_zip_member_invalid", "TAIFEX annual ZIP member is unsafe or invalid")
            rows: list[dict[str, Any]] | None = None
            detected_encoding: str | None = None
            for encoding in ("utf-8-sig", "cp950"):
                try:
                    with archive.open(member, "r") as binary:
                        reader = csv.reader(io.TextIOWrapper(binary, encoding=encoding, newline=""))
                        indexes: dict[str, int] | None = None
                        parsed_rows: list[dict[str, Any]] = []
                        excluded_missing_bid_ask_contracts = 0
                        for source_row in reader:
                            if not source_row or not any(str(value).strip() for value in source_row):
                                continue
                            if indexes is None:
                                normalized = [normalize_taifex_archive_column(value) for value in source_row]
                                if "最後最佳買價" not in normalized or "最後最佳賣價" not in normalized:
                                    continue
                                indexes = taifex_annual_archive_header_indexes(source_row)
                                continue
                            maximum_index = max(indexes.values())
                            if len(source_row) <= maximum_index:
                                contract_index = indexes["contract"]
                                if len(source_row) > contract_index and str(source_row[contract_index]).strip().upper() == "TX":
                                    raise CliError(4, "taifex_annual_zip_row_invalid", "TAIFEX annual ZIP has a truncated TX data row")
                                # Official CSV exports have non-data footnotes after
                                # the table.  They have no TX contract and are not
                                # observations in this product's scope.
                                continue
                            trading_date = parse_taifex_archive_date(source_row[indexes["date"]])
                            if not start_date <= trading_date <= end_date:
                                continue
                            if str(source_row[indexes["contract"]]).strip().upper() != "TX":
                                continue
                            if not is_taifex_day_session(source_row[indexes["session"]]):
                                continue
                            contract = re.sub(r"\s+", "", str(source_row[indexes["month"]]))
                            bid = numeric(str(source_row[indexes["best_bid"]]).replace(",", ""))
                            ask = numeric(str(source_row[indexes["best_ask"]]).replace(",", ""))
                            if not re.fullmatch(r"\d{6}", contract):
                                # Calendar-spread rows are reported under TX but are
                                # outside the explicit monthly-contract scope.
                                continue
                            if bid is None or ask is None:
                                excluded_missing_bid_ask_contracts += 1
                                continue
                            if not all(math.isfinite(number) and number > 0 for number in (bid, ask)) or ask < bid:
                                raise CliError(4, "taifex_annual_zip_value_invalid", "TAIFEX annual ZIP has an invalid final best bid/ask")
                            parsed_rows.append(
                                {
                                    "date": trading_date.isoformat(),
                                    "futures_id": "TX",
                                    "contract_date": contract,
                                    "trading_session": "position",
                                    "best_bid": bid,
                                    "best_ask": ask,
                                    "observation_status": "complete",
                                    "decision_usable_from": "next_trading_day_only",
                                }
                            )
                        if indexes is None:
                            raise CliError(4, "taifex_annual_zip_schema_mismatch", "TAIFEX annual ZIP lacks final best bid/ask headers")
                        rows = parsed_rows
                        detected_encoding = encoding
                        archive_metadata = {
                            "excluded_missing_bid_ask_contracts": excluded_missing_bid_ask_contracts,
                        }
                        break
                except UnicodeDecodeError:
                    continue
    except zipfile.BadZipFile as exc:
        raise CliError(4, "taifex_annual_zip_invalid", "TAIFEX annual input is not a readable ZIP archive") from exc
    if rows is None or detected_encoding is None:
        raise CliError(4, "taifex_annual_zip_encoding_invalid", "TAIFEX annual ZIP cannot be decoded as official CSV")
    if not rows:
        raise CliError(4, "taifex_annual_zip_unavailable", "TAIFEX annual ZIP has no complete TX day-session bid/ask rows")
    rows.sort(key=lambda row: (str(row["date"]), str(row["contract_date"])))
    keys = [(str(row["date"]), str(row["contract_date"])) for row in rows]
    if len(set(keys)) != len(keys):
        raise CliError(4, "taifex_annual_zip_duplicate", "TAIFEX annual ZIP has duplicate TX day-session contracts")
    return rows, {
        "archive_filename": archive_path.name,
        "archive_sha256": archive_digest,
        "archive_member": expected_member,
        "archive_encoding": detected_encoding,
        **archive_metadata,
    }


def request_twse_market_breadth(
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_twse_market_breadth(start_date, end_date)
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_twse_sector_total_return(
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_twse_sector_total_return(start_date, end_date)
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_taiex_price_index(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_taiex_price_index(token, start_date, end_date)
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_taiex_tpex_total_return(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    try:
        return market_sources.fetch_finmind_taiex_tpex_total_return(
            token,
            start_date,
            end_date,
        )
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_government_bank_buy_sell_support(
    token: str,
    observation_date: date,
) -> dict[str, Any] | None:
    try:
        return market_sources.fetch_finmind_government_bank_buy_sell_support(
            token,
            observation_date,
        )
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def request_finmind_market_cap_narrow_leadership(
    token: str,
    observation_date: date,
) -> dict[str, Any] | None:
    try:
        return market_sources.fetch_finmind_market_cap_narrow_leadership(
            token,
            observation_date,
        )
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def twse_breadth_date_ranges(
    start_date: date,
    end_date: date,
) -> list[tuple[date, date]]:
    ranges: list[tuple[date, date]] = []
    current = start_date
    while current <= end_date:
        next_month = (
            date(current.year + 1, 1, 1)
            if current.month == 12
            else date(current.year, current.month + 1, 1)
        )
        chunk_end = min(
            end_date,
            current + timedelta(days=6),
            next_month - timedelta(days=1),
        )
        ranges.append((current, chunk_end))
        current = chunk_end + timedelta(days=1)
    return ranges


def sbl_short_pressure_date_ranges(
    start_date: date,
    end_date: date,
) -> list[tuple[date, date]]:
    ranges: list[tuple[date, date]] = []
    current = start_date
    while current <= end_date:
        next_month = (
            date(current.year + 1, 1, 1)
            if current.month == 12
            else date(current.year, current.month + 1, 1)
        )
        chunk_end = min(end_date, next_month - timedelta(days=1))
        ranges.append((current, chunk_end))
        current = chunk_end + timedelta(days=1)
    return ranges


def existing_twse_breadth_chunk(
    root: Path,
    start_date: date,
    end_date: date,
) -> dict[str, Any] | None:
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        return None
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "snapshot_index_invalid", "MarketBreadth Snapshot Index is invalid") from exc
    if (
        index.get("source") != "twse"
        or index.get("dataset") != "MarketBreadth"
        or index.get("product") != "TWSE-BREADTH"
        or not isinstance(index.get("snapshots"), list)
    ):
        raise CliError(4, "snapshot_index_invalid", "MarketBreadth Snapshot Index identity is inconsistent")
    candidates = [
        item
        for item in index["snapshots"]
        if isinstance(item, dict)
        and item.get("requested_start") == start_date.isoformat()
        and item.get("requested_end") == end_date.isoformat()
    ]
    if not candidates:
        return None
    selected = candidates[-1]
    manifest_path = resolve_relocated_artifact_path(root, selected.get("manifest_path", ""))
    data_path = resolve_relocated_artifact_path(root, selected.get("data_path", ""))
    if not manifest_path.is_file() or not data_path.is_file():
        raise CliError(4, "market_data_integrity_failed", "Cached TWSE breadth chunk is missing")
    if (
        hashlib.sha256(manifest_path.read_bytes()).hexdigest() != selected.get("manifest_sha256")
        or hashlib.sha256(data_path.read_bytes()).hexdigest() != selected.get("data_sha256")
    ):
        raise CliError(4, "market_data_integrity_failed", "Cached TWSE breadth chunk hash check failed")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "market_manifest_invalid", "Cached TWSE breadth manifest is invalid") from exc
    if (
        manifest.get("source") != "twse"
        or manifest.get("dataset") != "MarketBreadth"
        or manifest.get("product") != "TWSE-BREADTH"
        or manifest.get("requested_start") != start_date.isoformat()
        or manifest.get("requested_end") != end_date.isoformat()
        or manifest.get("breadth_scope") != "stocks"
        or manifest.get("decision_usable_from") != "next_trading_day_only"
        or manifest.get("research_only") is not True
        or manifest.get("qualification_eligible") is not False
        or manifest.get("immutable") is not True
        or manifest.get("sha256") != selected.get("data_sha256")
    ):
        raise CliError(4, "market_manifest_invalid", "Cached TWSE breadth manifest contract is invalid")
    return {
        "record_count": int(manifest.get("record_count", 0)),
        "data_start": manifest.get("data_start"),
        "data_end": manifest.get("data_end"),
        "data_path": str(data_path),
        "data_sha256": selected.get("data_sha256"),
        "manifest_path": str(manifest_path),
        "manifest_sha256": selected.get("manifest_sha256"),
        "reused": True,
    }


def existing_sbl_short_pressure_chunk(
    root: Path,
    start_date: date,
    end_date: date,
    contract: dict[str, Any],
) -> dict[str, Any] | None:
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        return None
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "snapshot_index_invalid", "SBL Snapshot Index is invalid") from exc
    if (
        index.get("source") != "finmind"
        or index.get("dataset") != "TaiwanDailyShortSaleBalances"
        or index.get("product") != "TAIWAN-SBL-SHORT-PRESSURE"
        or not isinstance(index.get("snapshots"), list)
    ):
        raise CliError(4, "snapshot_index_invalid", "SBL Snapshot Index identity is inconsistent")
    candidates = [
        item
        for item in index["snapshots"]
        if isinstance(item, dict)
        and item.get("requested_start") == start_date.isoformat()
        and item.get("requested_end") == end_date.isoformat()
    ]
    if not candidates:
        return None
    selected = candidates[-1]
    manifest_path = resolve_relocated_artifact_path(root, selected.get("manifest_path", ""))
    data_path = resolve_relocated_artifact_path(root, selected.get("data_path", ""))
    if not manifest_path.is_file() or not data_path.is_file():
        raise CliError(4, "market_data_integrity_failed", "Cached SBL chunk is missing")
    if (
        hashlib.sha256(manifest_path.read_bytes()).hexdigest() != selected.get("manifest_sha256")
        or hashlib.sha256(data_path.read_bytes()).hexdigest() != selected.get("data_sha256")
    ):
        raise CliError(4, "market_data_integrity_failed", "Cached SBL chunk hash check failed")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "market_manifest_invalid", "Cached SBL manifest is invalid") from exc
    if (
        manifest.get("source") != "finmind"
        or manifest.get("dataset") != "TaiwanDailyShortSaleBalances"
        or manifest.get("product") != "TAIWAN-SBL-SHORT-PRESSURE"
        or manifest.get("requested_start") != start_date.isoformat()
        or manifest.get("requested_end") != end_date.isoformat()
        or any(manifest.get(field) != value for field, value in contract.items())
        or manifest.get("empty_requested_window") != (int(manifest.get("record_count", -1)) == 0)
        or manifest.get("immutable") is not True
        or manifest.get("sha256") != selected.get("data_sha256")
    ):
        raise CliError(4, "market_manifest_invalid", "Cached SBL manifest contract is invalid")
    return {
        "record_count": int(manifest.get("record_count", 0)),
        "data_start": manifest.get("data_start"),
        "data_end": manifest.get("data_end"),
        "data_path": str(data_path),
        "data_sha256": selected.get("data_sha256"),
        "manifest_path": str(manifest_path),
        "manifest_sha256": selected.get("manifest_sha256"),
        "reused": True,
    }


def existing_margin_short_covering_breadth_chunk(
    root: Path,
    start_date: date,
    end_date: date,
    contract: dict[str, Any],
) -> dict[str, Any] | None:
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        return None
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "snapshot_index_invalid", "Margin-short Snapshot Index is invalid") from exc
    if (
        index.get("source") != "finmind"
        or index.get("dataset") != "TaiwanDailyShortSaleBalances"
        or index.get("product") != "TAIWAN-MARGIN-SHORT-COVERING-BREADTH"
        or not isinstance(index.get("snapshots"), list)
    ):
        raise CliError(
            4,
            "snapshot_index_invalid",
            "Margin-short Snapshot Index identity is inconsistent",
        )
    candidates = [
        item
        for item in index["snapshots"]
        if isinstance(item, dict)
        and item.get("requested_start") == start_date.isoformat()
        and item.get("requested_end") == end_date.isoformat()
    ]
    if not candidates:
        return None
    selected = candidates[-1]
    manifest_path = resolve_relocated_artifact_path(root, selected.get("manifest_path", ""))
    data_path = resolve_relocated_artifact_path(root, selected.get("data_path", ""))
    if not manifest_path.is_file() or not data_path.is_file():
        raise CliError(4, "market_data_integrity_failed", "Cached margin-short chunk is missing")
    if (
        hashlib.sha256(manifest_path.read_bytes()).hexdigest() != selected.get("manifest_sha256")
        or hashlib.sha256(data_path.read_bytes()).hexdigest() != selected.get("data_sha256")
    ):
        raise CliError(
            4,
            "market_data_integrity_failed",
            "Cached margin-short chunk hash check failed",
        )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "market_manifest_invalid", "Cached margin-short manifest is invalid") from exc
    if (
        manifest.get("source") != "finmind"
        or manifest.get("dataset") != "TaiwanDailyShortSaleBalances"
        or manifest.get("product") != "TAIWAN-MARGIN-SHORT-COVERING-BREADTH"
        or manifest.get("requested_start") != start_date.isoformat()
        or manifest.get("requested_end") != end_date.isoformat()
        or any(manifest.get(field) != value for field, value in contract.items())
        or manifest.get("empty_requested_window") != (int(manifest.get("record_count", -1)) == 0)
        or manifest.get("immutable") is not True
        or manifest.get("sha256") != selected.get("data_sha256")
    ):
        raise CliError(
            4,
            "market_manifest_invalid",
            "Cached margin-short manifest contract is invalid",
        )
    return {
        "record_count": int(manifest.get("record_count", 0)),
        "data_start": manifest.get("data_start"),
        "data_end": manifest.get("data_end"),
        "data_path": str(data_path),
        "data_sha256": selected.get("data_sha256"),
        "manifest_path": str(manifest_path),
        "manifest_sha256": selected.get("manifest_sha256"),
        "reused": True,
    }


def existing_leveraged_inverse_etf_attention_chunk(
    root: Path,
    start_date: date,
    end_date: date,
    contract: dict[str, Any],
) -> dict[str, Any] | None:
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        return None
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "snapshot_index_invalid", "ETF attention Snapshot Index is invalid") from exc
    if (
        index.get("source") != "finmind"
        or index.get("dataset") != "TaiwanStockPriceLeveragedInverseEtfAttention"
        or index.get("product") != "TAIWAN-LEVERAGED-INVERSE-ETF-ATTENTION"
        or not isinstance(index.get("snapshots"), list)
    ):
        raise CliError(4, "snapshot_index_invalid", "ETF attention Snapshot Index identity is inconsistent")
    candidates = [
        item
        for item in index["snapshots"]
        if isinstance(item, dict)
        and item.get("requested_start") == start_date.isoformat()
        and item.get("requested_end") == end_date.isoformat()
    ]
    if not candidates:
        return None
    selected = candidates[-1]
    manifest_path = resolve_relocated_artifact_path(root, selected.get("manifest_path", ""))
    data_path = resolve_relocated_artifact_path(root, selected.get("data_path", ""))
    if not manifest_path.is_file() or not data_path.is_file():
        raise CliError(4, "market_data_integrity_failed", "Cached ETF attention chunk is missing")
    if (
        hashlib.sha256(manifest_path.read_bytes()).hexdigest() != selected.get("manifest_sha256")
        or hashlib.sha256(data_path.read_bytes()).hexdigest() != selected.get("data_sha256")
    ):
        raise CliError(4, "market_data_integrity_failed", "Cached ETF attention chunk hash check failed")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "market_manifest_invalid", "Cached ETF attention manifest is invalid") from exc
    if (
        manifest.get("source") != "finmind"
        or manifest.get("dataset") != "TaiwanStockPriceLeveragedInverseEtfAttention"
        or manifest.get("product") != "TAIWAN-LEVERAGED-INVERSE-ETF-ATTENTION"
        or manifest.get("requested_start") != start_date.isoformat()
        or manifest.get("requested_end") != end_date.isoformat()
        or any(manifest.get(field) != value for field, value in contract.items())
        or manifest.get("empty_requested_window") != (int(manifest.get("record_count", -1)) == 0)
        or manifest.get("immutable") is not True
        or manifest.get("sha256") != selected.get("data_sha256")
    ):
        raise CliError(4, "market_manifest_invalid", "Cached ETF attention manifest contract is invalid")
    return {
        "record_count": int(manifest.get("record_count", 0)),
        "data_start": manifest.get("data_start"),
        "data_end": manifest.get("data_end"),
        "data_path": str(data_path),
        "data_sha256": selected.get("data_sha256"),
        "manifest_path": str(manifest_path),
        "manifest_sha256": selected.get("manifest_sha256"),
        "reused": True,
    }


def request_taifex_index_margin() -> str:
    try:
        return market_sources.fetch_taifex_index_margin()
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc


def parse_taifex_tmf_margin(document: str) -> dict[str, Any]:
    parser = HtmlTableParser()
    parser.feed(document)
    matched = next(
        (
            row
            for row in parser.rows
            if row and "微型臺指期貨" in row[0]
        ),
        None,
    )
    if matched is None or len(matched) < 4:
        raise CliError(4, "taifex_margin_schema_mismatch", "官方TMF保證金資料欄位不符")

    def amount(value: str) -> int:
        cleaned = re.sub(r"[^\d]", "", value)
        if not cleaned:
            raise CliError(4, "taifex_margin_value_invalid", "官方TMF保證金金額無效")
        return int(cleaned)

    plain_text = " ".join(" ".join(row) for row in parser.rows)
    updated_match = re.search(r"更新日期[：:]?\s*(\d{4})/(\d{2})/(\d{2})", document)
    if updated_match is None:
        updated_match = re.search(
            r"更新日期[：:]?\s*(\d{4})/(\d{2})/(\d{2})",
            plain_text,
        )
    if updated_match is None:
        raise CliError(4, "taifex_margin_date_missing", "官方保證金資料缺少更新日期")
    updated_date = "-".join(updated_match.groups())
    return {
        "product": "TMF",
        "name": matched[0],
        "clearing_margin_twd": amount(matched[1]),
        "maintenance_margin_twd": amount(matched[2]),
        "initial_margin_twd": amount(matched[3]),
        "source_updated_date": updated_date,
    }


def taifex_margin_output_path(value: str) -> Path:
    path = Path(value)
    if not path.is_absolute():
        path = REPOSITORY_ROOT / path
    path = path.resolve()
    try:
        path.relative_to(TAIFEX_MARGIN_ROOT.resolve())
    except ValueError as exc:
        raise CliError(4, "margin_output_not_allowed", "保證金Artifact只能保存於taifex/margins目錄") from exc
    if path.suffix.lower() != ".json":
        raise CliError(2, "margin_output_format_invalid", "保證金輸出必須是JSON")
    if path.exists():
        raise CliError(7, "margin_output_exists", "保證金Artifact不可覆寫")
    return path


def command_data_project(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    evidence = validate_context(args.context)
    start, end = parse_date(args.start,"start date"),parse_date(args.end,"end date")
    if args.dataset != "securities-lending-fee-crowding" or end < start:
        raise CliError(2,"fee_projection_request_invalid","借券費率投影的資料集或日期無效")
    try:
        rows, source = historical_store.HistoricalStore(historical_store.database_path(DATA_ROOT)).load_securities_lending_fee_crowding(dataset="TaiwanStockSecuritiesLending",product="TAIWAN-SECURITIES-LENDING-ALL",start=start,end=end,stock_id_pattern="^[1-9][0-9]{3}$")
    except historical_store.HistoricalStoreError as exc:
        raise CliError(4,"fee_projection_source_invalid",str(exc)) from exc
    evidence=[*evidence,*source]
    run_id=uuid.uuid4().hex
    data=persist_immutable_snapshot(run_id=run_id,source="finmind",dataset=fee_projection.DATASET,product=fee_projection.PRODUCT,start_date=start,end_date=end,rows=rows,evidence=evidence,manifest_extra={**fee_projection.CONTRACT,"source_batches":source})
    return make_envelope("data project",run_id=run_id,data=data,evidence=evidence),0


def command_data_compare_projections(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    evidence = validate_context(args.context)
    if args.dataset != "securities-lending-fee-crowding":
        raise CliError(2, "fee_projection_comparison_invalid", "unsupported projection comparison dataset")
    try:
        data, sources = fee_projection.compare(product_root(fee_projection.PRODUCT),
                                               left_sha256=args.left_sha256, right_sha256=args.right_sha256)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise CliError(4, "fee_projection_comparison_invalid", str(exc)) from exc
    return make_envelope("data compare-projections", data=data, evidence=[*evidence, *sources]), 0


def command_health(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    evidence = validate_context(args.context)
    token_available = bool(os.environ.get("FINMIND_TOKEN"))
    shioaji_secrets_available = bool(
        os.environ.get("SHIOAJI_API_KEY") and os.environ.get("SHIOAJI_SECRET_KEY")
    )
    warnings = []
    if not token_available:
        warnings.append("FINMIND_TOKEN 不可用，資料同步命令將被拒絕")
    if not shioaji_secrets_available:
        warnings.append("Shioaji必要秘密不可用，即時行情命令將被拒絕")
    envelope = make_envelope(
        "health",
        data={
            "finmind_token": "可用" if token_available else "不可用",
            "data_root": str(DATA_ROOT),
            "data_root_exists": DATA_ROOT.exists(),
            "capabilities": {
                "data_sync": True,
                "securities_lending_fee_projection": True,
                "data_reconcile": True,
                "data_status": True,
                "historical_futures_kbars": ["TX", "TMF"],
                "historical_futures_kbars_sessions": ["day", "night"],
                "historical_night_date_kind": "session_open_calendar_date",
                "historical_global_daily": ["US-RISK"],
                "historical_institutional_derivatives": [
                    "TX-INSTITUTIONAL",
                    "TX-DEALER-HEDGING",
                ],
                "historical_large_trader_open_interest": ["TX-LARGE-TRADER"],
                "historical_txo_put_call_ratio": ["TXO-PUT-CALL"],
                "historical_twse_market_breadth": ["TWSE-BREADTH"],
                "historical_twse_sector_total_return": [
                    "TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN"
                ],
                "historical_finmind_taiex_price_index": ["TAIEX-PRICE-INDEX"],
                "historical_finmind_taiex_tpex_total_return": [
                    "TAIWAN-TAIEX-TPEX-TOTAL-RETURN-RELATIVE"
                ],
                "historical_finmind_government_bank_buy_sell_support": [
                    "TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT"
                ],
                "historical_finmind_market_cap_narrow_leadership": [
                    "TAIWAN-MARKET-CAP-NARROW-LEADERSHIP"
                ],
                "historical_finmind_all_stock_daily": [
                    "TAIWAN-STOCK-DAILY-ALL"
                ],
                "historical_finmind_four_digit_breadth": [
                    "TAIWAN-FOUR-DIGIT-BREADTH"
                ],
                "historical_finmind_four_digit_intraday_return_dispersion": [
                    "TAIWAN-FOUR-DIGIT-INTRADAY-RETURN-DISPERSION"
                ],
                "historical_finmind_four_digit_gap_rejection_breadth": [
                    "TAIWAN-FOUR-DIGIT-GAP-REJECTION-BREADTH"
                ],
                "historical_finmind_four_digit_weak_close_breadth": [
                    "TAIWAN-FOUR-DIGIT-WEAK-CLOSE-BREADTH"
                ],
                "historical_finmind_foreign_buy_breadth": [
                    "TAIWAN-FOREIGN-BUY-BREADTH"
                ],
                "historical_finmind_foreign_trust_agreement_breadth": [
                    "TAIWAN-FOREIGN-TRUST-AGREEMENT-BREADTH"
                ],
                "historical_finmind_foreign_trust_disagreement_breadth": [
                    "TAIWAN-FOREIGN-TRUST-DISAGREEMENT-BREADTH"
                ],
                "historical_finmind_foreign_trust_agreement_close_value": [
                    "TAIWAN-FOREIGN-TRUST-AGREEMENT-CLOSE-VALUE"
                ],
                "historical_finmind_total_margin_purchase_money": [
                    "TAIWAN-TOTAL-MARGIN-PURCHASE-MONEY"
                ],
                "historical_finmind_down_turnover_share": [
                    "TAIWAN-DOWN-TURNOVER-SHARE"
                ],
                "historical_finmind_top10_turnover_concentration": [
                    "TAIWAN-TOP10-TURNOVER-CONCENTRATION"
                ],
                "historical_finmind_day_trading_breadth": [
                    "TAIWAN-DAY-TRADING-BREADTH"
                ],
                "historical_finmind_sbl_short_pressure": [
                    "TAIWAN-SBL-SHORT-PRESSURE"
                ],
                "historical_finmind_margin_short_covering_breadth": [
                    "TAIWAN-MARGIN-SHORT-COVERING-BREADTH"
                ],
                "historical_finmind_leveraged_inverse_etf_attention": [
                    "TAIWAN-LEVERAGED-INVERSE-ETF-ATTENTION"
                ],
                "historical_finmind_four_digit_large_holder_share": [
                    "TAIWAN-FOUR-DIGIT-LARGE-HOLDER-SHARE"
                ],
                "summary": True,
                "indicators": sorted(SUPPORTED_INDICATORS),
                "curve": True,
                "curve_history": True,
                "contract_calendar": sorted(PRODUCT_SPEC_PATHS),
                "realtime_quote": shioaji_secrets_available,
                "complete_day_session_evidence": shioaji_secrets_available,
                "official_margin": ["TMF"],
                "news": False,
                "market_regime": False,
            },
        },
        evidence=evidence,
        warnings=warnings,
    )
    return envelope, 0


def command_finmind_entitlement(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    evidence = validate_context(args.context)
    token = os.environ.get("FINMIND_TOKEN")
    if not token:
        raise CliError(3, "secret_unavailable", "FINMIND_TOKEN 不可用")
    entitlement = request_finmind_entitlement(token)
    hourly_limit = entitlement["api_request_limit"]
    membership_level = FINMIND_MEMBERSHIP_BY_HOURLY_LIMIT.get(hourly_limit)
    if membership_level is None:
        raise CliError(
            4,
            "finmind_entitlement_unrecognized",
            "FinMind 會員額度不符合已登錄方案",
            {"api_request_limit_per_hour": hourly_limit},
        )
    used = entitlement["user_count"]
    return make_envelope(
        "entitlement",
        data={
            "provider": "finmind",
            "membership_level": membership_level,
            "api_request_limit_per_hour": hourly_limit,
            "api_requests_used": used,
            "api_requests_remaining": max(hourly_limit - used, 0),
            "read_only": True,
            "account_identity_exposed": False,
            "order_effect": "none",
            "paper_effect": "none",
            "live_effect": "none",
        },
        evidence=evidence,
    ), 0


def command_data_source_check(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    """Validate a backup without installing it in any strategy's data selector."""
    evidence = validate_context(args.context)
    trading_date = parse_date(args.date, "source comparison date").isoformat()
    product = args.product.upper()
    if (args.dataset == "futures-daily" and product not in {"TX", "TMF"}
        or args.dataset == "institutional-derivatives" and product != "TX-INSTITUTIONAL"):
        raise CliError(2,"backup_contract_invalid","Dataset/product pair is not registered")
    data = {"source_check_schema_version":1,"source":"taifex","dataset":args.dataset,"product":product,
            "requested_date":trading_date,"source_activation":False,"paper_effect":"none",
            "transaction_authority":False,"live_effect":"none"}
    if args.dry_run:
        return make_envelope("data source-check",data={**data,"dry_run":True},evidence=evidence),0
    try:
        alternative = taifex_backup.fetch(args.dataset,product,trading_date)
        data.update(backup_record_count=len(alternative),data_start=min(r["date"] for r in alternative),
                    data_end=max(r["date"] for r in alternative),status="parsed_unverified",
                    incomplete_quote_count=sum(bool(r.get("unavailable_price_fields")) for r in alternative),
                    normalized_sha256=hashlib.sha256(canonical_rows(alternative)).hexdigest())
        if args.compare_primary:
            token=os.environ.get("FINMIND_TOKEN")
            if not token: raise CliError(3,"secret_unavailable","FINMIND_TOKEN 不可用")
            day=date.fromisoformat(trading_date)
            primary=(request_finmind_futures_daily(token,product,day,day) if args.dataset=="futures-daily"
                     else request_finmind_foreign_derivatives_positioning(token,day,day))
            comparison=taifex_backup.compare(primary,alternative,args.dataset,product,trading_date)
            data.update(status="matched" if comparison["matched"] else "mismatched",comparison=comparison)
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code,exc.error_code,exc.message,exc.details) from exc
    return make_envelope("data source-check",data=data,evidence=evidence),0 if data["status"]!="mismatched" else 4


def resilient_required_day(end_date):
    current=end_date
    for _ in range(16):
        path=REPOSITORY_ROOT/"rules"/"calendars"/f"taifex-{current.year}.json"
        try:
            calendar=json.loads(path.read_bytes())
            closed=set(calendar["scheduled_non_trading_dates"]) | {row["date"] for row in calendar["extraordinary_non_trading_dates"]}
        except (OSError,ValueError,KeyError,TypeError) as exc:
            raise CliError(4,"resilient_calendar_unavailable","Verified trading calendar is unavailable") from exc
        if current.weekday()<5 and current.isoformat() not in closed:return current
        current-=timedelta(days=1)
    raise CliError(4,"resilient_calendar_unavailable","No bounded prior trading date")


def resilient_date_complete(rows,product,day):
    selected=[r for r in rows if r.get("date")==day]
    if product=="TX-INSTITUTIONAL":
        identities={(r.get("market"),r.get("option_type")) for r in selected}
        def valid(row):
            expected="TX" if row.get("market")=="futures" else "TXO"
            if row.get("product")!=expected or row.get("investor")!="foreign" or row.get("observation_status")!="complete":return False
            for field in ("long_deal_volume","short_deal_volume","long_open_interest","short_open_interest"):
                value=numeric(row.get(field))
                if isinstance(row.get(field),bool) or value is None or not math.isfinite(value) or value<0 or not float(value).is_integer():return False
            return True
        return len(selected)==3 and identities=={("futures",None),("options","call"),("options","put")} and all(valid(r) for r in selected)
    for session in (("position","after_market") if product=="TMF" else ("position",)):
        candidates=[r for r in selected if r.get("trading_session")==session and re.fullmatch(r"\d{6}",str(r.get("contract_date",""))) and str(r["contract_date"])>=day[:7].replace("-","") and (numeric(r.get("volume")) or 0)>0]
        if not candidates:return False
        # The existing readers select either nearest or most liquid contracts.
        required=[min(candidates,key=lambda r:r["contract_date"]),max(candidates,key=lambda r:(numeric(r["volume"]),r["contract_date"]))]
        for row in required:
            prices=[numeric(row.get(f)) for f in ("open","max","min","close")]
            if any(v is None or not math.isfinite(v) or v<=0 for v in prices):return False
            opening,high,low,close=prices
            if high<max(opening,close) or low>min(opening,close):return False
    return True


def resilient_history_start_covered(rows,start):
    # The caller's frozen history boundary must actually be present. This is
    # not a substitute for each unchanged Signal engine's history sufficiency.
    first=start
    while first.weekday()>=5:first+=timedelta(days=1)
    path=REPOSITORY_ROOT/"rules"/"calendars"/f"taifex-{first.year}.json"
    if path.is_file():
        calendar=json.loads(path.read_bytes())
        closed=set(calendar["scheduled_non_trading_dates"]) | {r["date"] for r in calendar["extraordinary_non_trading_dates"]}
        while first.weekday()>=5 or first.isoformat() in closed:first+=timedelta(days=1)
    return bool(rows) and min(r["date"] for r in rows)<=first.isoformat()


def command_data_ensure(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    """Verified immutable cache first; primary network before backup network."""
    evidence=validate_context(args.context)
    product=args.product.upper()
    expected={"TX":"futures-daily","TMF":"futures-daily","TX-INSTITUTIONAL":"institutional-derivatives"}
    if expected.get(product)!=args.dataset:raise CliError(2,"resilient_product_invalid","Unsupported resilient dataset/product")
    start=parse_date(args.start,"start date");end=parse_date(args.end,"end date")
    if start>end:raise CliError(2,"invalid_date_range","End date cannot precede start date")
    required=resilient_required_day(end);prior=resilient_required_day(required-timedelta(days=1))
    day=required.isoformat();root=product_root(product)
    receipt={"source":"resilient","dataset":args.dataset,"product":product,"required_date":day,"order_effect":"none","live_effect":"none"}
    if args.dry_run:return make_envelope("data ensure",data={**receipt,"dry_run":True,"backup_source":"taifex"},evidence=evidence),0
    def read():
        if product in {"TX","TMF"}:
            try:
                indexed,_=resilient_store.read_index(root,product,start=start,end=end,prefer_covering_snapshot=True)
                primary,refs=load_rows(product,include_backup=False,strict_primary=True)
            except CliError as exc:
                if exc.error_code!="data_unavailable":raise
                primary,refs=[],[]
        else:
            primary,refs=resilient_store.read_index(root,product,start=start,end=end)
            indexed=primary
        all_rows,backup_refs=resilient_store.overlay(root,product,primary)
        indexed_rows,_=resilient_store.overlay(root,product,indexed,start,end)
        return primary,all_rows,[*refs,*backup_refs],indexed_rows
    def date_ready(left,right,required_day):
        canonical=lambda rows:sorted(json.dumps(row,sort_keys=True) for row in rows if row.get("date")==required_day)
        return resilient_date_complete(left,product,required_day) and resilient_date_complete(right,product,required_day) and canonical(left)==canonical(right)
    def prefix_ready(left,right):
        return resilient_history_start_covered(left,start) and resilient_history_start_covered(right,start) and (prior<start or date_ready(left,right,prior.isoformat()))
    try:
        primary,rows,refs,indexed_rows=read()
        if prefix_ready(rows,indexed_rows) and date_ready(rows,indexed_rows,day):
            provider="finmind" if resilient_date_complete(primary,product,day) else "taifex"
            return make_envelope("data ensure",data={**receipt,"selected_provider":provider,"used_verified_cache":True},evidence=[*evidence,*refs]),0
        primary_error=""
        try:
            from argparse import Namespace
            primary_args=Namespace(**{**vars(args),"source":"finmind","session":"day","archive":None})
            command_data_sync(primary_args)
        except CliError as exc:
            allowed={"finmind_http_error","finmind_unavailable","empty_dataset","finmind_data_unavailable","institutional_dataset_empty","institutional_data_unavailable","secret_unavailable"}
            if exc.error_code not in allowed:raise
            primary_error=exc.error_code
        primary,rows,refs,indexed_rows=read()
        if resilient_date_complete(primary,product,day) and prefix_ready(rows,indexed_rows) and date_ready(rows,indexed_rows,day):
            return make_envelope("data ensure",data={**receipt,"selected_provider":"finmind","used_verified_cache":False},evidence=[*evidence,*refs]),0
        if any(row.get("date")==day for row in primary):
            raise CliError(4,"resilient_primary_incomplete","Partial primary data cannot be silently replaced or mixed")
        if not prefix_ready(rows,indexed_rows):
            raise CliError(4,"resilient_prefix_incomplete","Backup cannot invent missing historical observations")
        alternative=taifex_backup.fetch(args.dataset,product,day)
        if not resilient_date_complete(alternative,product,day):
            raise CliError(4,"resilient_backup_incomplete","Backup lacks the required contract/session observations")
        resilient_store.publish_backup(root,product,day,alternative,primary_error or "primary_required_date_unavailable")
        _,rows,refs,indexed_rows=read()
        if not date_ready(rows,indexed_rows,day):raise CliError(4,"resilient_backup_incomplete","Published backup did not reach the data readers consistently")
        return make_envelope("data ensure",data={**receipt,"selected_provider":"taifex","used_verified_cache":False,"primary_error":primary_error or "primary_required_date_unavailable"},evidence=[*evidence,*refs]),0
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code,exc.error_code,exc.message,exc.details) from exc



FINMIND_TICK_KBARS_DATASET = "FuturesKbars1mFromTick"
FINMIND_TICK_REQUEST_INTERVAL_SECONDS = 1.0
FINMIND_TICK_RETRY_WAIT_SECONDS = 60.0
FINMIND_TICK_MAX_ATTEMPTS = 3
FINMIND_TICK_MAX_CALENDAR_DAYS = 13
DAY_SESSION_BAR_COUNT = 300
MINUTE_SNAPSHOT_SAFETY_FIELDS = {
    "immutable": True,
    "read_only": True,
    "account_queries": False,
    "subscribe_trade": False,
    "order_effect": "none",
    "paper_effect": "none",
    "live_effect": "none",
}
FINMIND_TICK_VOLUME_DIVISOR = 2  # FinMind tick volume counts both sides; Shioaji FuturesKbars1m counts one (verified 2026-10-01..10-28)
EXPIRY_DAY_LAST_EXPIRING_BAR = time(13, 30)  # expiring month trades to 13:30 on its third Wednesday; Shioaji R1/R2 switch at the 13:31 bar
FINMIND_TICK_DERIVATION = {
    "provider_dataset": "TaiwanFuturesTick",
    "request_scope": "one_futures_id_one_trading_date_all_contracts",
    "contract_rule": "near_month_is_smallest_six_digit_contract_date_whose_third_wednesday_is_not_before_trading_date_next_month_follows",
    "expiry_day_rule": "on_the_nominal_third_wednesday_r1_uses_the_expiring_month_for_bars_labelled_through_13:30_and_the_next_month_from_13:31_r2_shifts_the_same_way_matching_shioaji_r1_r2",
    "spread_contracts": "excluded",
    "session": "08:45:00_to_13:45:00_day_session_ticks_only",
    "bar_label": "minute_end",
    "closing_match_rule": "ticks_timestamped_13:45:00_join_the_13:45_bar",
    "ohlc_basis": "first_max_min_last_tick_price_per_minute",
    "volume_basis": "finmind_tick_volume_sum_divided_by_2_double_sided_equals_shioaji_volume",
    "amount_basis": "sum_price_times_volume_divided_by_2",
    "missing_minutes": "day_excluded_not_filled",
    "raw_ticks_retained": False,
}


NIGHT_SESSION_BAR_COUNT = 840
NIGHT_MAX_FILLED_MINUTES = 60  # Owner 2026-10-31: quiet night minutes without trades are filled (10 at 11:27, raised to 60 at 17:11 for TX), larger gaps still exclude the night
FINMIND_TICK_NIGHT_MAX_CALENDAR_DAYS = 91  # nights stream one request date at a time, so a quarter fits the run-tool limits
FINMIND_TICK_NIGHT_DERIVATION = {
    **{key: value for key, value in FINMIND_TICK_DERIVATION.items() if key not in {"expiry_day_rule", "session", "closing_match_rule", "contract_rule"}},
    "request_scope": "one_futures_id_per_request_date_ticks_assigned_to_a_night_by_timestamp_not_by_provider_date",
    "contract_rule": "near_month_is_smallest_six_digit_contract_date_whose_third_wednesday_is_after_the_session_open_date_next_month_follows",
    "session": "15:00:00_on_the_open_date_to_05:00:00_next_calendar_day",
    "date_kind": "session_open_calendar_date",
    "closing_match_rule": "ticks_timestamped_05:00:00_join_the_05:00_bar",
    "validation": "near_month_ohlc_must_equal_finmind_taiwan_futures_daily_after_market_row_dated_the_open_date_or_the_next_trading_date",
    "missing_minutes": "up_to_60_minutes_per_night_without_trades_are_filled_with_the_previous_close_volume_0_and_marked_filled_a_missing_15:01_bar_or_more_gaps_exclude_the_night",
}


def load_minute_snapshot_index(index_path: Path, *, source: str, dataset: str, product: str, session: str) -> list[dict[str, Any]]:
    """Return the existing selector entries; refuse an index with a different identity."""
    if not index_path.is_file():
        return []
    try:
        existing_index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "snapshot_index_invalid", f"{source} 分鐘 Snapshot Index 格式無效") from exc
    if (
        not isinstance(existing_index, dict)
        or existing_index.get("source") != source
        or existing_index.get("dataset") != dataset
        or existing_index.get("product") != product
        or (session == "night" and (existing_index.get("session") != "night" or existing_index.get("date_kind") != "session_open_calendar_date"))
        or not isinstance(existing_index.get("snapshots"), list)
    ):
        raise CliError(4, "snapshot_index_invalid", f"{source} 分鐘 Snapshot Index 識別不一致")
    return list(existing_index["snapshots"])


def write_minute_kbars_snapshot(
    *,
    target_root: Path,
    snapshot_name: str,
    run_id: str,
    source: str,
    dataset: str,
    product: str,
    session: str,
    start_date: date,
    end_date: date,
    trading_dates: list[str],
    rows: list[dict[str, Any]],
    contract_codes: list[str],
    contract_coverage: dict[str, Any],
    excluded_signal_dates: dict[str, Any],
    existing_snapshots: list[dict[str, Any]],
    manifest_extra: dict[str, Any],
    evidence: list[dict[str, Any]],
) -> dict[str, Any]:
    """Write one immutable minute-bar partition, its manifest and the mutable selector index."""
    data_path = target_root / f"{snapshot_name}.jsonl"
    manifest_path = target_root / f"{snapshot_name}.manifest.json"
    index_path = target_root / "latest-index.json"
    raw = canonical_rows(rows)
    digest = hashlib.sha256(raw).hexdigest()
    target_root.mkdir(parents=True, exist_ok=True)
    temporary_path = target_root / f".{snapshot_name}.jsonl.tmp"
    temporary_path.write_bytes(raw)
    temporary_path.replace(data_path)
    fetched_at = now_iso()
    manifest = {
        "schema_version": "1",
        "snapshot_id": run_id,
        "run_id": run_id,
        "source": source,
        **manifest_extra,
        "dataset": dataset,
        "product": product,
        "requested_start": start_date.isoformat(),
        "requested_end": end_date.isoformat(),
        "data_start": trading_dates[0],
        "data_end": trading_dates[-1],
        "fetched_at": fetched_at,
        "record_count": len(rows),
        "sessions": [session],
        "contracts": list(contract_codes),
        "contract_coverage": contract_coverage,
        "excluded_signal_dates": excluded_signal_dates,
        "data_path": str(data_path),
        "sha256": digest,
        **MINUTE_SNAPSHOT_SAFETY_FIELDS,
    }
    if session == "night":
        manifest.update(session="night", date_kind="session_open_calendar_date", requested_physical_end=(end_date + timedelta(days=1)).isoformat())
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    manifest_temporary_path = target_root / f".{snapshot_name}.manifest.json.tmp"
    manifest_temporary_path.write_bytes(manifest_bytes)
    manifest_temporary_path.replace(manifest_path)
    manifest_hash = hashlib.sha256(manifest_bytes).hexdigest()
    index: dict[str, Any] = {
        "schema_version": "1",
        "source": source,
        "dataset": dataset,
        "product": product,
        "updated_at": fetched_at,
        "snapshots": existing_snapshots,
    }
    if session == "night":
        index.update(session="night", date_kind="session_open_calendar_date")
    index["snapshots"].append(
        {
            "snapshot_id": run_id,
            "requested_start": start_date.isoformat(),
            "requested_end": end_date.isoformat(),
            "data_start": trading_dates[0],
            "data_end": trading_dates[-1],
            "fetched_at": fetched_at,
            "manifest_path": str(manifest_path),
            "manifest_sha256": manifest_hash,
            "data_path": str(data_path),
            "data_sha256": digest,
        }
    )
    index_bytes = (json.dumps(index, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    index_temporary_path = target_root / f".latest-index.{run_id}.json.tmp"
    index_temporary_path.write_bytes(index_bytes)
    index_temporary_path.replace(index_path)
    index_hash = hashlib.sha256(index_bytes).hexdigest()
    evidence.extend(
        [
            {"type": "dataset", "path": str(data_path), "sha256": digest},
            {"type": "manifest", "path": str(manifest_path), "sha256": manifest_hash},
            {"type": "snapshot_index", "path": str(index_path), "sha256": index_hash, "mutable_selector_only": True},
        ]
    )
    return {"data_path": data_path, "sha256": digest, "manifest_path": manifest_path, "manifest_sha256": manifest_hash, "index_path": index_path, "index_sha256": index_hash}


def select_tick_continuous_contracts(contracts: set[str], trading_date: date) -> tuple[str | None, str | None, str | None, bool]:
    """Return (near, next, third, expiry_day): the three live months and whether the near month expires today.

    Near month = smallest listed month whose third Wednesday is not before the trading date.
    On that third Wednesday the expiring month trades only until 13:30; Shioaji R1 keeps it for
    the bars labelled through 13:30 and switches to the next month from the 13:31 bar (R2 shifts
    the same way; verified against FuturesKbars1m on 2026-10-21), so the caller splices the day.
    """
    listed = sorted(contract for contract in contracts if re.fullmatch(r"\d{6}", contract) and 1 <= int(contract[4:]) <= 12)
    live = [contract for contract in listed if third_wednesday(int(contract[:4]), int(contract[4:])) >= trading_date]
    if not live:
        return None, None, None, False
    live += [None, None]
    expiry_day = third_wednesday(int(live[0][:4]), int(live[0][4:])) == trading_date
    return live[0], live[1], live[2], expiry_day


def bucket_tick_minute_bars(raw_rows: list[dict[str, Any]], *, futures_id: str, session_open: datetime, closing_match: datetime) -> dict[str, dict[datetime, dict[str, Any]]]:
    """Group outright-contract ticks in [session_open, closing_match] into minute-end labelled bars.

    Ticks stamped at the closing match second join the last bar; volume and amount are halved
    because FinMind tick volume counts both sides.
    """
    buckets: dict[str, dict[datetime, dict[str, Any]]] = defaultdict(dict)
    tick_counts: dict[str, int] = defaultdict(int)
    for row in raw_rows:
        if str(row.get("futures_id")) != futures_id:
            raise CliError(4, "futures_tick_schema_invalid", "Tick商品不符", {"futures_id": row.get("futures_id")})
        contract = str(row.get("contract_date", ""))
        if not re.fullmatch(r"\d{6}", contract):
            continue
        try:
            observed_at = datetime.fromisoformat(str(row["date"]))
            price = float(row["price"])
            volume = float(row["volume"])
        except (KeyError, TypeError, ValueError) as exc:
            raise CliError(4, "futures_tick_value_invalid", "Tick時間或數值無效") from exc
        if observed_at.tzinfo is None:
            observed_at = observed_at.replace(tzinfo=TAIPEI)
        if observed_at < session_open or observed_at >= closing_match + timedelta(seconds=1):
            continue
        if not math.isfinite(price) or price <= 0 or not math.isfinite(volume) or volume <= 0 or not volume.is_integer():
            raise CliError(4, "futures_tick_value_invalid", "Tick價格或數量無效", {"contract_date": contract, "price": row.get("price"), "volume": row.get("volume")})
        label = closing_match if observed_at >= closing_match else observed_at.replace(second=0, microsecond=0) + timedelta(minutes=1)
        bar = buckets[contract].get(label)
        tick_counts[contract] += 1
        if bar is None:
            buckets[contract][label] = {"timestamp": label.isoformat(), "open": price, "high": price, "low": price, "close": price, "volume": int(volume), "amount": price * volume, "tick_count": 1, "contract_date": contract, "timestamp_normalization": "finmind_tick_minute_end_label"}
            continue
        bar["high"] = max(bar["high"], price)
        bar["low"] = min(bar["low"], price)
        bar["close"] = price
        bar["volume"] += int(volume)
        bar["amount"] += price * volume
        bar["tick_count"] += 1
    for contract_bars in buckets.values():
        for bar in contract_bars.values():
            halved = bar["volume"] / FINMIND_TICK_VOLUME_DIVISOR
            bar["volume"] = int(halved) if halved.is_integer() else halved
            bar["amount"] = bar["amount"] / FINMIND_TICK_VOLUME_DIVISOR
    return buckets


def aggregate_tick_day_session_bars(raw_rows: list[dict[str, Any]], *, futures_id: str, trading_date: date) -> dict[str, Any]:
    """Build minute-end labelled day-session bars per outright contract from one day of FinMind ticks."""
    buckets = bucket_tick_minute_bars(raw_rows, futures_id=futures_id, session_open=datetime.combine(trading_date, time(8, 45), tzinfo=TAIPEI), closing_match=datetime.combine(trading_date, time(13, 45), tzinfo=TAIPEI))
    near, following, third, expiry_day = select_tick_continuous_contracts(set(buckets), trading_date)
    expected_times = [(datetime.combine(trading_date, time(8, 46), tzinfo=TAIPEI) + timedelta(minutes=index)) for index in range(DAY_SESSION_BAR_COUNT)]
    roll_boundary = datetime.combine(trading_date, EXPIRY_DAY_LAST_EXPIRING_BAR, tzinfo=TAIPEI)
    def ordered(contract: str | None, *, through: datetime | None = None, after: datetime | None = None) -> list[dict[str, Any]]:
        if not contract:
            return []
        labels = sorted(label for label in buckets[contract] if (through is None or label <= through) and (after is None or label > after))
        return [buckets[contract][label] for label in labels]
    def continuous_bars(first: str | None, second: str | None) -> list[dict[str, Any]]:
        if not expiry_day or second is None:
            return ordered(first)
        return ordered(first, through=roll_boundary) + ordered(second, after=roll_boundary)
    near_bars = continuous_bars(near, following)
    next_bars = continuous_bars(following, third)
    complete = near is not None and [datetime.fromisoformat(bar["timestamp"]) for bar in near_bars] == expected_times
    return {
        "trading_date": trading_date.isoformat(),
        "near_contract": near,
        "next_contract": following,
        "expiry_day_roll": {"last_expiring_bar": EXPIRY_DAY_LAST_EXPIRING_BAR.strftime("%H:%M"), "near_after_roll": following, "next_after_roll": third} if expiry_day and following else None,
        "near_bars": near_bars,
        "next_bars": next_bars,
        "near_tick_count": sum(bar["tick_count"] for bar in near_bars),
        "next_tick_count": sum(bar["tick_count"] for bar in next_bars),
        "complete": complete,
        "exclusion_reason": None if complete else ("no_outright_ticks" if near is None else "incomplete_day"),
    }


def aggregate_tick_night_session_bars(raw_rows: list[dict[str, Any]], *, futures_id: str, session_date: date) -> dict[str, Any]:
    """Build the 840 minute-end labelled bars of the night session opening at 15:00 on session_date.

    The expiring month stops at 13:30 on its third Wednesday, so a night's near month is the
    first month expiring after the open date; there is no intra-session roll.
    """
    session_open = datetime.combine(session_date, time(15, 0), tzinfo=TAIPEI)
    closing_match = datetime.combine(session_date + timedelta(days=1), time(5, 0), tzinfo=TAIPEI)
    buckets = bucket_tick_minute_bars(raw_rows, futures_id=futures_id, session_open=session_open, closing_match=closing_match)
    live = [contract for contract in sorted(buckets) if 1 <= int(contract[4:]) <= 12 and third_wednesday(int(contract[:4]), int(contract[4:])) > session_date] + [None, None]
    near, following = live[0], live[1]
    next_bars = [buckets[following][label] for label in sorted(buckets[following])] if following else []
    expected_times = [session_open + timedelta(minutes=index + 1) for index in range(NIGHT_SESSION_BAR_COUNT)]
    observed = buckets[near] if near else {}
    missing = [label for label in expected_times if label not in observed]
    complete = near is not None and expected_times[0] in observed and len(missing) <= NIGHT_MAX_FILLED_MINUTES
    near_bars: list[dict[str, Any]] = []
    if complete:
        # A minute without trades keeps the previous close; the first bar has none to carry, so it is never filled.
        for label in expected_times:
            bar = observed.get(label)
            if bar is None:
                close = near_bars[-1]["close"]
                bar = {"timestamp": label.isoformat(), "open": close, "high": close, "low": close, "close": close, "volume": 0, "amount": 0.0, "tick_count": 0, "contract_date": near, "timestamp_normalization": "finmind_tick_minute_end_label", "filled_from_previous_close": True}
            near_bars.append(bar)
    elif near:
        near_bars = [observed[label] for label in sorted(observed)]
    return {
        "session_date": session_date.isoformat(),
        "near_contract": near,
        "next_contract": following,
        "near_bars": near_bars,
        "next_bars": next_bars,
        "near_tick_count": sum(bar["tick_count"] for bar in near_bars),
        "next_tick_count": sum(bar["tick_count"] for bar in next_bars),
        "filled_minutes": [label.strftime("%H:%M") for label in missing] if complete else [],
        "complete": complete,
        "exclusion_reason": None if complete else ("no_outright_ticks" if near is None else "incomplete_session"),
    }


def night_ticks_in_window(raw_rows: list[dict[str, Any]], session_date: date) -> list[dict[str, Any]]:
    """Return the rows whose timestamp falls inside the night session opened on session_date."""
    session_open = datetime.combine(session_date, time(15, 0))
    closing_end = datetime.combine(session_date + timedelta(days=1), time(5, 0, 1))
    selected = []
    for row in raw_rows:
        try:
            observed_at = datetime.fromisoformat(str(row["date"])).replace(tzinfo=None)
        except (KeyError, TypeError, ValueError) as exc:
            raise CliError(4, "futures_tick_value_invalid", "Tick時間無效") from exc
        if session_open <= observed_at < closing_end:
            selected.append(row)
    return selected


def merge_night_tick_sources(sources: dict[date, list[dict[str, Any]]], *, session_date: date) -> list[dict[str, Any]]:
    """Combine one night's ticks returned under several request dates.

    A provider may split a night across calendar-date requests (before and after midnight) or
    repeat it. Ticks inside the time span covered by two requests must be identical there and are
    kept once; anything else is rejected rather than guessed.
    """
    if len(sources) == 1:
        return next(iter(sources.values()))
    def identity(row: dict[str, Any]) -> tuple[str, str, str, str]:
        return (str(row.get("date")), str(row.get("contract_date")), str(row.get("price")), str(row.get("volume")))
    spans = {day: (min(str(row["date"]) for row in rows), max(str(row["date"]) for row in rows)) for day, rows in sources.items()}
    ordered = sorted(sources)
    for index, left in enumerate(ordered):
        for right in ordered[index + 1:]:
            low, high = max(spans[left][0], spans[right][0]), min(spans[left][1], spans[right][1])
            if low > high:
                continue
            left_overlap = Counter(identity(row) for row in sources[left] if low <= str(row["date"]) <= high)
            right_overlap = Counter(identity(row) for row in sources[right] if low <= str(row["date"]) <= high)
            if left_overlap != right_overlap:
                raise CliError(4, "night_tick_source_ambiguous", "同一夜盤在多個請求日期的重疊時段逐筆不一致", {"session_date": session_date.isoformat(), "request_dates": [left.isoformat(), right.isoformat()], "overlap_start": low, "overlap_end": high})
    kept: Counter[tuple[str, str, str, str]] = Counter()
    merged: list[dict[str, Any]] = []
    for day in ordered:
        seen: Counter[tuple[str, str, str, str]] = Counter()
        for row in sources[day]:
            key = identity(row)
            seen[key] += 1
            if seen[key] > kept[key]:
                kept[key] = seen[key]
                merged.append(row)
    return sorted(merged, key=lambda row: str(row["date"]))


def validate_night_bars_against_daily(near_bars: list[dict[str, Any]], *, contract: str, candidate_dates: list[str], daily_rows: dict[tuple[str, str], dict[str, Any]]) -> dict[str, Any]:
    """Compare a night's near-month OHLC with FinMind TaiwanFuturesDaily after_market rows."""
    bars_ohlc = (near_bars[0]["open"], max(bar["high"] for bar in near_bars), min(bar["low"] for bar in near_bars), near_bars[-1]["close"])
    bars_volume = sum(bar["volume"] for bar in near_bars)
    observed = []
    for day_text in candidate_dates:
        row = daily_rows.get((day_text, contract))
        if row is None:
            continue
        daily_ohlc = tuple(numeric(row.get(field)) for field in ("open", "max", "min", "close"))
        daily_volume = numeric(row.get("volume"))
        if daily_ohlc == bars_ohlc:
            return {"status": "matched", "daily_date": day_text, "daily_volume": daily_volume, "bars_volume": bars_volume, "volume_match": daily_volume == bars_volume}
        observed.append({"daily_date": day_text, "daily_ohlc": list(daily_ohlc)})
    return {"status": "daily_mismatch" if observed else "validation_unavailable", "bars_ohlc": list(bars_ohlc), "daily_rows": observed}


def sync_finmind_tick_night_minute_bars(args: argparse.Namespace, evidence: list[dict[str, Any]]) -> tuple[dict[str, Any], int]:
    product = args.product.upper()
    start_date = parse_date(args.start, "開始日期")
    end_date = parse_date(args.end, "結束日期")
    if end_date < start_date:
        raise CliError(2, "invalid_date_range", "結束日期不可早於開始日期")
    if (end_date - start_date).days > FINMIND_TICK_NIGHT_MAX_CALENDAR_DAYS:
        raise CliError(2, "finmind_tick_kbars_range_too_large", f"FinMind 逐筆夜盤分鐘棒每批最多{FINMIND_TICK_NIGHT_MAX_CALENDAR_DAYS + 1}個日曆日")
    session_dates = taiwan_research_request_dates(start_date, end_date)
    later_trading_dates = [day for day in taiwan_research_request_dates(start_date, end_date + timedelta(days=14)) if day > start_date]
    next_trading = {day: next((later for later in later_trading_dates if later > day), None) for day in session_dates}
    request_dates = sorted({day for session in session_dates for day in (session, session + timedelta(days=1), next_trading[session]) if day is not None})
    run_id = uuid.uuid4().hex
    signal_contract = ("TXF" if product == "TX" else product) + "R1"
    roll_contract = ("TXF" if product == "TX" else product) + "R2"
    target_root = DATA_ROOT / "finmind" / FINMIND_TICK_KBARS_DATASET / "night" / product
    snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
    if args.dry_run:
        return make_envelope("data sync", run_id=run_id, data={"dry_run": True, "source": "finmind", "dataset": FINMIND_TICK_KBARS_DATASET, "provider_dataset": "TaiwanFuturesTick", "product": product, "session": "night", "contracts": [signal_contract, roll_contract], "session_dates": [day.isoformat() for day in session_dates], "request_dates": [day.isoformat() for day in request_dates], "target": str(target_root / f"{snapshot_name}.jsonl"), "finmind_token": "可用" if os.environ.get("FINMIND_TOKEN") else "不可用", "research_only": True, "qualification_eligible": False, **MINUTE_SNAPSHOT_SAFETY_FIELDS}, evidence=evidence), 0
    token = os.environ.get("FINMIND_TOKEN")
    if not token:
        raise CliError(3, "secret_unavailable", "FINMIND_TOKEN不可用")
    existing_snapshots = load_minute_snapshot_index(target_root / "latest-index.json", source="finmind", dataset=FINMIND_TICK_KBARS_DATASET, product=product, session="night")
    daily_source_rows, daily_evidence = load_rows(product)
    evidence.extend(daily_evidence)
    daily_rows = {(str(row.get("date")), str(row.get("contract_date"))): row for row in daily_source_rows if row.get("trading_session") == "after_market" and re.fullmatch(r"\d{6}", str(row.get("contract_date", "")))}
    needed = {session: sorted({session, session + timedelta(days=1)} | ({next_trading[session]} if next_trading[session] else set())) for session in session_dates}
    pending: dict[date, dict[date, list[dict[str, Any]]]] = {session: {} for session in session_dates}
    rows: list[dict[str, Any]] = []
    excluded_signal_dates: dict[str, dict[str, Any]] = {}
    coverage_dates: dict[str, dict[str, dict[str, Any]]] = {signal_contract: {}, roll_contract: {}}
    contract_dates: dict[str, dict[str, Any]] = {}
    # Fetch request dates in order and keep only the night-window ticks of nights that still need
    # them; a night is built as soon as its last request date arrives, so memory stays a few days.
    for index, day in enumerate(request_dates):
        if index:
            time_module.sleep(FINMIND_TICK_REQUEST_INTERVAL_SECONDS)
        try:
            raw_rows = request_finmind_futures_tick_with_backoff(token, product, day)
        except CliError as exc:
            if exc.error_code != "empty_dataset":
                raise
            raw_rows = []
        for session in session_dates:
            if session in pending and day in needed[session]:
                ticks = night_ticks_in_window(raw_rows, session)
                if ticks:
                    pending[session][day] = ticks
        del raw_rows
        ready = [session for session in session_dates if session in pending and needed[session][-1] <= day]
        for session in ready:
            by_request = pending.pop(session)
            session_text = session.isoformat()
            sources = sorted(by_request)
            if not sources:
                excluded_signal_dates[session_text] = {"reason": "no_session", "contract": None}
                continue
            night_ticks = merge_night_tick_sources({day: by_request[day] for day in sources}, session_date=session)
            aggregate = aggregate_tick_night_session_bars(night_ticks, futures_id=product, session_date=session)
            if not aggregate["complete"]:
                excluded_signal_dates[session_text] = {"reason": aggregate["exclusion_reason"], "contract": aggregate["near_contract"], "observed_bar_count": len(aggregate["near_bars"]), "expected_bar_count": NIGHT_SESSION_BAR_COUNT, "max_filled_minutes": NIGHT_MAX_FILLED_MINUTES, "tick_request_dates": [day.isoformat() for day in sources]}
                continue
            candidates = [session_text] + ([next_trading[session].isoformat()] if next_trading[session] else [])
            validation = validate_night_bars_against_daily(aggregate["near_bars"], contract=aggregate["near_contract"], candidate_dates=candidates, daily_rows=daily_rows)
            if validation["status"] != "matched":
                excluded_signal_dates[session_text] = {"reason": validation["status"], "contract": aggregate["near_contract"], "tick_request_dates": [day.isoformat() for day in sources], **{key: value for key, value in validation.items() if key != "status"}}
                continue
            contract_dates[session_text] = {"near": aggregate["near_contract"], "next": aggregate["next_contract"], "tick_request_dates": [day.isoformat() for day in sources], "filled_minutes": aggregate["filled_minutes"], "validation": validation}
            for contract_code, bars, tick_count, role in ((signal_contract, aggregate["near_bars"], aggregate["near_tick_count"], "signal_source"), (roll_contract, aggregate["next_bars"], aggregate["next_tick_count"], "roll_observation_only")):
                if contract_code == roll_contract and not bars:
                    coverage_dates[roll_contract][session_text] = {"status": "no_trades", "expected_bar_count": NIGHT_SESSION_BAR_COUNT, "observed_bar_count": 0, "missing_bar_count": NIGHT_SESSION_BAR_COUNT, "contract_date": aggregate["next_contract"], "tick_count": 0}
                    continue
                coverage_dates[contract_code][session_text] = {"status": "complete" if len(bars) == NIGHT_SESSION_BAR_COUNT else "partial", "expected_bar_count": NIGHT_SESSION_BAR_COUNT, "observed_bar_count": len(bars), "missing_bar_count": NIGHT_SESSION_BAR_COUNT - len(bars), "contract_date": bars[0]["contract_date"], "tick_count": tick_count}
                if role == "signal_source":
                    coverage_dates[contract_code][session_text]["filled_bar_count"] = len(aggregate["filled_minutes"])
                rows.extend({"source": "finmind", "dataset": FINMIND_TICK_KBARS_DATASET, "product": product, "contract": contract_code, "continuous_contract": True, "research_role": role, "signal_eligible": contract_code == signal_contract, "trading_date": session_text, "session": "night", **bar} for bar in bars)
    trading_dates = sorted(contract_dates)
    if not rows:
        raise CliError(4, "finmind_tick_kbars_data_unavailable", "本批沒有任何完整且核對通過的FinMind逐筆夜盤分鐘棒", {"excluded_signal_dates": excluded_signal_dates})
    contract_coverage = {
        signal_contract: {"role": "signal_source", "signal_eligible": True, "requires_complete_session": True, "request_status": "ok", "request_error_type": None, "dates": coverage_dates[signal_contract]},
        roll_contract: {"role": "roll_observation_only", "signal_eligible": False, "requires_complete_session": False, "request_status": "ok", "request_error_type": None, "dates": coverage_dates[roll_contract]},
    }
    written = write_minute_kbars_snapshot(target_root=target_root, snapshot_name=snapshot_name, run_id=run_id, source="finmind", dataset=FINMIND_TICK_KBARS_DATASET, product=product, session="night", start_date=start_date, end_date=end_date, trading_dates=trading_dates, rows=rows, contract_codes=[signal_contract, roll_contract], contract_coverage=contract_coverage, excluded_signal_dates=excluded_signal_dates, existing_snapshots=existing_snapshots, manifest_extra={"provider_dataset": "TaiwanFuturesTick", "derivation": FINMIND_TICK_NIGHT_DERIVATION, "contract_dates": contract_dates, "request_dates": [day.isoformat() for day in request_dates], "research_only": True, "qualification_eligible": False}, evidence=evidence)
    volume_mismatches = sorted(day for day, item in contract_dates.items() if not item["validation"]["volume_match"])
    return make_envelope("data sync", run_id=run_id, data={"source": "finmind", "dataset": FINMIND_TICK_KBARS_DATASET, "provider_dataset": "TaiwanFuturesTick", "product": product, "session": "night", "record_count": len(rows), "data_start": trading_dates[0], "data_end": trading_dates[-1], "trading_date_count": len(trading_dates), "requested_session_dates": [day.isoformat() for day in session_dates], "request_dates": [day.isoformat() for day in request_dates], "tick_request_dates": {day: item["tick_request_dates"] for day, item in contract_dates.items()}, "daily_dates": {day: item["validation"]["daily_date"] for day, item in contract_dates.items()}, "volume_mismatch_dates": volume_mismatches, "volume_checks": {day: {"daily_volume": item["validation"]["daily_volume"], "bars_volume": item["validation"]["bars_volume"]} for day, item in contract_dates.items()}, "filled_minutes": {day: item["filled_minutes"] for day, item in contract_dates.items() if item["filled_minutes"]}, "sessions": ["night"], "contracts": [signal_contract, roll_contract], "excluded_signal_dates": excluded_signal_dates, "derivation": FINMIND_TICK_NIGHT_DERIVATION, "artifact": str(written["data_path"]), "manifest": str(written["manifest_path"]), "manifest_sha256": written["manifest_sha256"], "snapshot_index": str(written["index_path"]), "snapshot_index_sha256": written["index_sha256"], "immutable_snapshot": True, "sha256": written["sha256"], "research_only": True, "qualification_eligible": False, **MINUTE_SNAPSHOT_SAFETY_FIELDS}, evidence=evidence), 0


def request_finmind_futures_tick_with_backoff(token: str, futures_id: str, trading_date: date) -> list[dict[str, Any]]:
    """Retry provider throttling or outages a bounded number of times; never retry data errors."""
    for attempt in range(1, FINMIND_TICK_MAX_ATTEMPTS + 1):
        try:
            return request_finmind_futures_tick(token, futures_id, trading_date)
        except CliError as exc:
            retryable = exc.error_code == "finmind_unavailable" or (exc.error_code == "finmind_http_error" and exc.details.get("http_status") in {429, 500, 502, 503, 504})
            if not retryable or attempt == FINMIND_TICK_MAX_ATTEMPTS:
                raise
            time_module.sleep(FINMIND_TICK_RETRY_WAIT_SECONDS * attempt)
    raise AssertionError("unreachable")


def sync_finmind_tick_minute_bars(args: argparse.Namespace, evidence: list[dict[str, Any]]) -> tuple[dict[str, Any], int]:
    product = args.product.upper()
    if product not in {"TX", "TMF"}:
        raise CliError(2, "finmind_tick_kbars_product_unsupported", "FinMind 逐筆分鐘棒只接受TX或TMF")
    if getattr(args, "session", "day") == "night":
        return sync_finmind_tick_night_minute_bars(args, evidence)
    start_date = parse_date(args.start, "開始日期")
    end_date = parse_date(args.end, "結束日期")
    if end_date < start_date:
        raise CliError(2, "invalid_date_range", "結束日期不可早於開始日期")
    if (end_date - start_date).days > FINMIND_TICK_MAX_CALENDAR_DAYS:
        raise CliError(2, "finmind_tick_kbars_range_too_large", f"FinMind 逐筆分鐘棒每批最多{FINMIND_TICK_MAX_CALENDAR_DAYS + 1}個日曆日")
    dates = taiwan_research_request_dates(start_date, end_date)
    run_id = uuid.uuid4().hex
    signal_contract = ("TXF" if product == "TX" else product) + "R1"
    roll_contract = ("TXF" if product == "TX" else product) + "R2"
    target_root = DATA_ROOT / "finmind" / FINMIND_TICK_KBARS_DATASET / product
    snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
    if args.dry_run:
        return make_envelope("data sync", run_id=run_id, data={"dry_run": True, "source": "finmind", "dataset": FINMIND_TICK_KBARS_DATASET, "provider_dataset": "TaiwanFuturesTick", "product": product, "contracts": [signal_contract, roll_contract], "trading_dates": [day.isoformat() for day in dates], "target": str(target_root / f"{snapshot_name}.jsonl"), "finmind_token": "可用" if os.environ.get("FINMIND_TOKEN") else "不可用", "research_only": True, "qualification_eligible": False, **MINUTE_SNAPSHOT_SAFETY_FIELDS}, evidence=evidence), 0
    token = os.environ.get("FINMIND_TOKEN")
    if not token:
        raise CliError(3, "secret_unavailable", "FINMIND_TOKEN不可用")
    existing_snapshots = load_minute_snapshot_index(target_root / "latest-index.json", source="finmind", dataset=FINMIND_TICK_KBARS_DATASET, product=product, session="day")
    rows: list[dict[str, Any]] = []
    excluded_signal_dates: dict[str, dict[str, Any]] = {}
    coverage_dates: dict[str, dict[str, dict[str, Any]]] = {signal_contract: {}, roll_contract: {}}
    contract_dates: dict[str, dict[str, Any]] = {}
    for index, day in enumerate(dates):
        if index:
            time_module.sleep(FINMIND_TICK_REQUEST_INTERVAL_SECONDS)
        try:
            raw_rows = request_finmind_futures_tick_with_backoff(token, product, day)
        except CliError as exc:
            if exc.error_code == "empty_dataset":
                excluded_signal_dates[day.isoformat()] = {"reason": "no_ticks", "contract": None}
                continue
            raise
        aggregate = aggregate_tick_day_session_bars(raw_rows, futures_id=product, trading_date=day)
        del raw_rows
        day_text = day.isoformat()
        if not aggregate["complete"]:
            excluded_signal_dates[day_text] = {"reason": aggregate["exclusion_reason"], "contract": aggregate["near_contract"], "observed_bar_count": len(aggregate["near_bars"]), "expected_bar_count": DAY_SESSION_BAR_COUNT}
            continue
        contract_dates[day_text] = {"near": aggregate["near_contract"], "next": aggregate["next_contract"], **({"expiry_day_roll": aggregate["expiry_day_roll"]} if aggregate["expiry_day_roll"] else {})}
        for contract_code, bars, tick_count, role in ((signal_contract, aggregate["near_bars"], aggregate["near_tick_count"], "signal_source"), (roll_contract, aggregate["next_bars"], aggregate["next_tick_count"], "roll_observation_only")):
            if contract_code == roll_contract and not bars:
                coverage_dates[roll_contract][day_text] = {"status": "no_trades", "expected_bar_count": DAY_SESSION_BAR_COUNT, "observed_bar_count": 0, "missing_bar_count": DAY_SESSION_BAR_COUNT, "contract_date": aggregate["next_contract"], "tick_count": 0}
                continue
            coverage_dates[contract_code][day_text] = {"status": "complete" if len(bars) == DAY_SESSION_BAR_COUNT else "partial", "expected_bar_count": DAY_SESSION_BAR_COUNT, "observed_bar_count": len(bars), "missing_bar_count": DAY_SESSION_BAR_COUNT - len(bars), "contract_date": bars[0]["contract_date"], "tick_count": tick_count, **({"contract_date_after_roll": bars[-1]["contract_date"], "last_bar_before_roll": aggregate["expiry_day_roll"]["last_expiring_bar"]} if aggregate["expiry_day_roll"] else {})}
            rows.extend({"source": "finmind", "dataset": FINMIND_TICK_KBARS_DATASET, "product": product, "contract": contract_code, "continuous_contract": True, "research_role": role, "signal_eligible": contract_code == signal_contract, "trading_date": day_text, "session": "day", **bar} for bar in bars)
    trading_dates = sorted(contract_dates)
    if not rows:
        raise CliError(4, "finmind_tick_kbars_data_unavailable", "本批沒有任何完整日盤的FinMind逐筆分鐘棒", {"excluded_signal_dates": excluded_signal_dates})
    contract_coverage = {
        signal_contract: {"role": "signal_source", "signal_eligible": True, "requires_complete_day": True, "request_status": "ok", "request_error_type": None, "dates": coverage_dates[signal_contract]},
        roll_contract: {"role": "roll_observation_only", "signal_eligible": False, "requires_complete_day": False, "request_status": "ok", "request_error_type": None, "dates": coverage_dates[roll_contract]},
    }
    written = write_minute_kbars_snapshot(target_root=target_root, snapshot_name=snapshot_name, run_id=run_id, source="finmind", dataset=FINMIND_TICK_KBARS_DATASET, product=product, session="day", start_date=start_date, end_date=end_date, trading_dates=trading_dates, rows=rows, contract_codes=[signal_contract, roll_contract], contract_coverage=contract_coverage, excluded_signal_dates=excluded_signal_dates, existing_snapshots=existing_snapshots, manifest_extra={"provider_dataset": "TaiwanFuturesTick", "derivation": FINMIND_TICK_DERIVATION, "contract_dates": contract_dates, "research_only": True, "qualification_eligible": False}, evidence=evidence)
    return make_envelope("data sync", run_id=run_id, data={"source": "finmind", "dataset": FINMIND_TICK_KBARS_DATASET, "provider_dataset": "TaiwanFuturesTick", "product": product, "record_count": len(rows), "data_start": trading_dates[0], "data_end": trading_dates[-1], "trading_date_count": len(trading_dates), "requested_trading_dates": [day.isoformat() for day in dates], "sessions": ["day"], "contracts": [signal_contract, roll_contract], "contract_dates": contract_dates, "excluded_signal_dates": excluded_signal_dates, "derivation": FINMIND_TICK_DERIVATION, "artifact": str(written["data_path"]), "manifest": str(written["manifest_path"]), "manifest_sha256": written["manifest_sha256"], "snapshot_index": str(written["index_path"]), "snapshot_index_sha256": written["index_sha256"], "immutable_snapshot": True, "sha256": written["sha256"], "research_only": True, "qualification_eligible": False, **MINUTE_SNAPSHOT_SAFETY_FIELDS}, evidence=evidence), 0


def minute_kbars_status(root: Path, *, source: str, dataset: str, product: str, session: str = "day") -> dict[str, Any]:
    """Summarize one minute-bar dataset from its selector index and manifests."""
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "data_unavailable", f"找不到 {product} 的 {dataset} 分鐘資料")
    snapshots = load_minute_snapshot_index(index_path, source=source, dataset=dataset, product=product, session=session)
    complete_dates: set[str] = set()
    excluded: dict[str, Any] = {}
    record_count = 0
    signal_contract = ("TXF" if product == "TX" else product) + "R1"
    for snapshot in snapshots:
        manifest_path = resolve_relocated_artifact_path(root, str(snapshot.get("manifest_path", "")))
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "market_manifest_invalid", "分鐘 Manifest 無效", {"path": str(manifest_path)}) from exc
        record_count += int(manifest.get("record_count", 0))
        coverage = manifest.get("contract_coverage", {}).get(signal_contract, {}).get("dates", {})
        complete_dates.update(day for day, status in coverage.items() if isinstance(status, dict) and status.get("status") == "complete")
        excluded.update(manifest.get("excluded_signal_dates", {}))
    if not complete_dates:
        raise CliError(4, "data_unavailable", f"{product} 的 {dataset} 沒有完整{'夜盤' if session == 'night' else '日盤'}")
    return {"product": product, "source": source, "dataset": dataset, "partition_count": len(snapshots), "record_count": record_count, "complete_day_count": len(complete_dates), "data_start": min(complete_dates), "data_end": max(complete_dates), "excluded_signal_dates": dict(sorted(excluded.items())), "sessions": [session], "artifact_root": str(root)}


def command_data_sync(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    if getattr(args, "session", "day") != "day" and (args.source, args.dataset) not in {("shioaji", "futures-kbars"), ("finmind", "futures-kbars-from-tick")}:
        raise CliError(2, "session_unsupported", "Night history is supported only by Shioaji futures-kbars and FinMind futures-kbars-from-tick")
    evidence = validate_context(args.context)
    if args.source == "finmind" and args.dataset == "futures-kbars-from-tick":
        return sync_finmind_tick_minute_bars(args, evidence)
    if args.source == "finmind" and args.dataset == "market-cap-narrow-leadership":
        product = args.product.upper()
        if product != "TAIWAN-MARKET-CAP-NARROW-LEADERSHIP":
            raise CliError(
                2,
                "finmind_market_cap_leadership_product_unsupported",
                "Market-cap leadership contract only accepts "
                "TAIWAN-MARKET-CAP-NARROW-LEADERSHIP",
            )
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "End date cannot precede start date")
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        contract = {
            "provider_datasets": ["TaiwanStockPrice", "TaiwanStockMarketValue"],
            "scope": "numeric_four_digit_same_day_join",
            "stock_id_pattern": "^[1-9][0-9]{3}$",
            "minimum_joined_security_count": 500,
            "per_security_return": "close_divided_by_open_minus_one",
            "market_cap_weighted_return": "signal_day_market_value_weighted",
            "cross_sectional_return": "median",
            "current_membership_join": "forbidden",
            "decision_usable_from": "next_trading_day_only",
            "historical_revision_risk": "provider_history_may_include_later_corrections",
            "research_only": True,
            "qualification_eligible": False,
        }
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "finmind",
                    "dataset": "TaiwanStockMarketCapLeadership",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    **contract,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token:
            raise CliError(3, "secret_unavailable", "FINMIND_TOKEN 不可用")
        requested_weekdays: list[date] = []
        requested_day = start_date
        while requested_day <= end_date:
            if requested_day.weekday() < 5:
                requested_weekdays.append(requested_day)
            requested_day += timedelta(days=1)
        rows: list[dict[str, Any]] = []
        empty_requested_weekdays: list[str] = []
        if requested_weekdays:
            with ThreadPoolExecutor(max_workers=min(8, len(requested_weekdays))) as executor:
                futures = {
                    executor.submit(
                        request_finmind_market_cap_narrow_leadership,
                        token,
                        requested_day,
                    ): requested_day
                    for requested_day in requested_weekdays
                }
                for future in as_completed(futures):
                    requested_day = futures[future]
                    observation = future.result()
                    if observation is None:
                        empty_requested_weekdays.append(requested_day.isoformat())
                    else:
                        rows.append(observation)
        rows.sort(key=lambda row: str(row["date"]))
        empty_requested_weekdays.sort()
        data = persist_immutable_snapshot(
            run_id=run_id,
            source="finmind",
            dataset="TaiwanStockMarketCapLeadership",
            product=product,
            start_date=start_date,
            end_date=end_date,
            rows=rows,
            evidence=evidence,
            allow_empty=True,
            manifest_extra={
                "api_endpoint": FINMIND_API,
                "empty_requested_weekdays": empty_requested_weekdays,
                **contract,
            },
        )
        data.update(contract)
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if (
        args.source == "finmind"
        and args.dataset == "government-bank-buy-sell-support"
    ):
        product = args.product.upper()
        if product != "TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT":
            raise CliError(
                2,
                "finmind_government_bank_product_unsupported",
                "Government-bank contract only accepts "
                "TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT",
            )
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "End date cannot precede start date")
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        contract = {
            "provider_dataset": "TaiwanStockGovernmentBankBuySell",
            "scope": "government_bank_all_provider_rows",
            "aggregation": "sum_all_provider_rows",
            "current_membership_join": "forbidden",
            "decision_usable_from": "next_trading_day_only",
            "provider_request_granularity": "one_calendar_day",
            "known_provider_missing_dates": FINMIND_GOVERNMENT_BANK_KNOWN_MISSING_DATES,
            "historical_revision_risk": "provider_history_may_include_later_corrections",
            "research_only": True,
            "qualification_eligible": False,
        }
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "finmind",
                    "dataset": "TaiwanStockGovernmentBankBuySellSupport",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    **contract,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token:
            raise CliError(3, "secret_unavailable", "FINMIND_TOKEN 不可用")
        rows: list[dict[str, Any]] = []
        empty_requested_weekdays: list[str] = []
        requested_day = start_date
        while requested_day <= end_date:
            if requested_day.weekday() < 5:
                observation = request_finmind_government_bank_buy_sell_support(
                    token,
                    requested_day,
                )
                if observation is None:
                    empty_requested_weekdays.append(requested_day.isoformat())
                else:
                    rows.append(observation)
            requested_day += timedelta(days=1)
        data = persist_immutable_snapshot(
            run_id=run_id,
            source="finmind",
            dataset="TaiwanStockGovernmentBankBuySellSupport",
            product=product,
            start_date=start_date,
            end_date=end_date,
            rows=rows,
            evidence=evidence,
            allow_empty=True,
            manifest_extra={
                "api_endpoint": FINMIND_API,
                "empty_requested_weekdays": empty_requested_weekdays,
                **contract,
            },
        )
        data.update(contract)
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if args.source == "finmind" and args.dataset == "taiex-price-index":
        product = args.product.upper()
        if product != "TAIEX-PRICE-INDEX":
            raise CliError(
                2,
                "finmind_taiex_price_index_product_unsupported",
                "TAIEX price index contract only accepts TAIEX-PRICE-INDEX",
            )
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "End date cannot precede start date")
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        contract = {
            "provider_dataset": "TaiwanStockPrice",
            "series": ["TAIEX"],
            "scope": "taiex_price_index",
            "fields": ["open", "high", "low", "close"],
            "index_type": "price_index_not_total_return",
            "close_time_taipei": "13:30",
            "decision_usable_from": "same_day_after_close",
            "historical_revision_risk": "provider_history_may_include_later_corrections",
            "research_only": True,
            "qualification_eligible": False,
        }
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "finmind",
                    "dataset": "TaiwanStockPrice",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    **contract,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token:
            raise CliError(3, "secret_unavailable", "FINMIND_TOKEN 不可用")
        rows = request_finmind_taiex_price_index(token, start_date, end_date)
        data = persist_immutable_snapshot(
            run_id=run_id,
            source="finmind",
            dataset="TaiwanStockPrice",
            product=product,
            start_date=start_date,
            end_date=end_date,
            rows=rows,
            evidence=evidence,
            manifest_extra={"api_endpoint": FINMIND_API, **contract},
        )
        data.update(contract)
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if (
        args.source == "finmind"
        and args.dataset == "taiex-tpex-total-return-relative"
    ):
        product = args.product.upper()
        if product != "TAIWAN-TAIEX-TPEX-TOTAL-RETURN-RELATIVE":
            raise CliError(
                2,
                "finmind_taiex_tpex_total_return_product_unsupported",
                "TAIEX/TPEx total-return contract only accepts "
                "TAIWAN-TAIEX-TPEX-TOTAL-RETURN-RELATIVE",
            )
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "End date cannot precede start date")
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        contract = {
            "provider_dataset": "TaiwanStockTotalReturnIndex",
            "series": ["TAIEX", "TPEx"],
            "scope": "taiex_tpex_total_return_indices",
            "fields": [
                "taiex_total_return_index",
                "tpex_total_return_index",
            ],
            "pairing": "exact_same_date_required",
            "decision_usable_from": "next_trading_day_only",
            "historical_revision_risk": "provider_history_may_include_later_corrections",
            "research_only": True,
            "qualification_eligible": False,
        }
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "finmind",
                    "dataset": "TaiwanStockTotalReturnIndex",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    **contract,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token:
            raise CliError(3, "secret_unavailable", "FINMIND_TOKEN 不可用")
        rows = request_finmind_taiex_tpex_total_return(token, start_date, end_date)
        data = persist_immutable_snapshot(
            run_id=run_id,
            source="finmind",
            dataset="TaiwanStockTotalReturnIndex",
            product=product,
            start_date=start_date,
            end_date=end_date,
            rows=rows,
            evidence=evidence,
            manifest_extra={"api_endpoint": FINMIND_API, **contract},
        )
        data.update(contract)
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if args.source == "finmind" and args.dataset == "large-holder-share-four-digit":
        product = args.product.upper()
        if product != "TAIWAN-FOUR-DIGIT-LARGE-HOLDER-SHARE":
            raise CliError(
                2,
                "finmind_large_holder_share_product_unsupported",
                "Large-holder share contract only accepts TAIWAN-FOUR-DIGIT-LARGE-HOLDER-SHARE",
            )
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date != start_date:
            raise CliError(
                2,
                "finmind_large_holder_share_single_date_required",
                "Large-holder share sync accepts one exact observation date per request",
            )
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        contract = {
            "signal_scope": "numeric_four_digit_large_holder_share",
            "market_scope": "twse_tpex_emerging_and_tdr_mixed",
            "stock_id_pattern": "^[1-9][0-9]{3}$",
            "provider_dataset": "TaiwanStockHoldingSharesPer",
            "large_holder_threshold_shares": 400000,
            "included_category_rule": "normalized_lower_bound_greater_than_400000",
            "minimum_eligible_security_count": 100,
            "historical_market_membership_join": "forbidden",
            "decision_usable_from": (
                "after_two_calendar_days_then_next_complete_tx_observation"
            ),
            "exact_provider_update_time": "unknown",
            "provider_revision_risk": "historical_current_snapshot",
            "research_only": True,
            "qualification_eligible": False,
        }
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "finmind",
                    "dataset": "TaiwanStockHoldingSharesPerLargeHolderShare",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    **contract,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token:
            raise CliError(3, "secret_unavailable", "FINMIND_TOKEN 不可用")
        rows = request_finmind_four_digit_large_holder_share(token, start_date)
        data = persist_immutable_snapshot(
            run_id=run_id,
            source="finmind",
            dataset="TaiwanStockHoldingSharesPerLargeHolderShare",
            product=product,
            start_date=start_date,
            end_date=end_date,
            rows=rows,
            evidence=evidence,
            manifest_extra={
                "api_endpoint": FINMIND_API,
                **contract,
            },
        )
        data.update(contract)
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if args.source == "finmind" and args.dataset == "leveraged-inverse-etf-attention":
        product = args.product.upper()
        if product != "TAIWAN-LEVERAGED-INVERSE-ETF-ATTENTION":
            raise CliError(
                2,
                "finmind_leveraged_inverse_etf_attention_product_unsupported",
                "ETF attention contract only accepts TAIWAN-LEVERAGED-INVERSE-ETF-ATTENTION",
            )
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "End date cannot precede start date")
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        contract = {
            "signal_scope": "leveraged_inverse_etf_trading_attention",
            "market_scope": "exact_etf_pair",
            "provider_dataset": "TaiwanStockPrice",
            "leveraged_etf": "00631L",
            "inverse_etf": "00632R",
            "included_field": "Trading_money",
            "measurement": "trading_attention_not_fund_flow",
            "both_etfs_positive_required": True,
            "snapshot_partitioning": "calendar_month_resumable",
            "decision_usable_from": "next_trading_day_only",
            "exact_daily_finalization_time": "unknown",
            "provider_revision_risk": "historical_current_snapshot",
            "research_only": True,
            "qualification_eligible": False,
        }
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "finmind",
                    "dataset": "TaiwanStockPriceLeveragedInverseEtfAttention",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    **contract,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token:
            raise CliError(3, "secret_unavailable", "FINMIND_TOKEN 不可用")
        chunks: list[dict[str, Any]] = []
        for chunk_start, chunk_end in sbl_short_pressure_date_ranges(start_date, end_date):
            existing = existing_leveraged_inverse_etf_attention_chunk(
                target_root,
                chunk_start,
                chunk_end,
                contract,
            )
            if existing is not None:
                chunks.append(existing)
                continue
            rows = request_finmind_leveraged_inverse_etf_attention(
                token,
                chunk_start,
                chunk_end,
            )
            chunk_id = uuid.uuid4().hex
            chunk_evidence: list[dict[str, Any]] = []
            persisted = persist_immutable_snapshot(
                run_id=chunk_id,
                source="finmind",
                dataset="TaiwanStockPriceLeveragedInverseEtfAttention",
                product=product,
                start_date=chunk_start,
                end_date=chunk_end,
                rows=rows,
                evidence=chunk_evidence,
                allow_empty=True,
                manifest_extra={
                    "api_endpoint": FINMIND_API,
                    "provider_datasets": ["TaiwanStockPrice"],
                    "empty_requested_window": not rows,
                    **contract,
                },
            )
            chunks.append(
                {
                    "record_count": persisted["record_count"],
                    "data_start": persisted["data_start"],
                    "data_end": persisted["data_end"],
                    "data_path": persisted["artifact"],
                    "data_sha256": persisted["sha256"],
                    "manifest_path": persisted["manifest"],
                    "manifest_sha256": persisted["manifest_sha256"],
                    "reused": False,
                }
            )
        index_path = target_root / "latest-index.json"
        evidence.extend(
            [
                {"type": "dataset", "path": chunk["data_path"], "sha256": chunk["data_sha256"]}
                for chunk in chunks
            ]
            + [
                {"type": "manifest", "path": chunk["manifest_path"], "sha256": chunk["manifest_sha256"]}
                for chunk in chunks
            ]
            + [
                {
                    "type": "snapshot_index",
                    "path": str(index_path),
                    "sha256": hashlib.sha256(index_path.read_bytes()).hexdigest(),
                    "mutable_selector_only": True,
                }
            ]
        )
        observed_starts = [str(chunk["data_start"]) for chunk in chunks if chunk["data_start"]]
        observed_ends = [str(chunk["data_end"]) for chunk in chunks if chunk["data_end"]]
        data = {
            "source": "finmind",
            "dataset": "TaiwanStockPriceLeveragedInverseEtfAttention",
            "product": product,
            "record_count": sum(int(chunk["record_count"]) for chunk in chunks),
            "data_start": min(observed_starts) if observed_starts else None,
            "data_end": max(observed_ends) if observed_ends else None,
            "snapshot_count": len(chunks),
            "reused_snapshot_count": sum(bool(chunk["reused"]) for chunk in chunks),
            "empty_snapshot_count": sum(int(chunk["record_count"]) == 0 for chunk in chunks),
            "snapshot_index": str(index_path),
            "snapshot_index_sha256": hashlib.sha256(index_path.read_bytes()).hexdigest(),
            "immutable_snapshot": True,
            "artifact": chunks[0]["data_path"] if len(chunks) == 1 else None,
            "manifest": chunks[0]["manifest_path"] if len(chunks) == 1 else None,
            "sha256": chunks[0]["data_sha256"] if len(chunks) == 1 else None,
            **contract,
            "read_only": True,
            "order_effect": "none",
            "paper_effect": "none",
            "live_effect": "none",
        }
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if (
        args.source == "finmind"
        and args.dataset == "margin-short-covering-breadth-four-digit"
    ):
        product = args.product.upper()
        if product != "TAIWAN-MARGIN-SHORT-COVERING-BREADTH":
            raise CliError(
                2,
                "finmind_margin_short_covering_product_unsupported",
                "Margin-short covering contract only accepts TAIWAN-MARGIN-SHORT-COVERING-BREADTH",
            )
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "End date cannot precede start date")
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        contract = {
            "signal_scope": "numeric_four_digit_margin_short_covering_breadth",
            "market_scope": "twse_tpex_emerging_and_tdr_mixed",
            "stock_id_pattern": "^[1-9][0-9]{3}$",
            "provider_dataset": "TaiwanDailyShortSaleBalances",
            "included_fields": [
                "MarginShortSalesShortSales",
                "MarginShortSalesShortCovering",
            ],
            "sbl_fields_used": False,
            "active_security_definition": "short_sales_not_equal_to_short_covering",
            "minimum_active_security_count": 100,
            "signal_measure": "covering_security_count / active_security_count",
            "snapshot_partitioning": "calendar_month_resumable",
            "decision_usable_from": "next_trading_day_only",
            "exact_daily_finalization_time": "unknown",
            "provider_revision_risk": "historical_current_snapshot",
            "research_only": True,
            "qualification_eligible": False,
        }
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "finmind",
                    "dataset": "TaiwanDailyShortSaleBalances",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    **contract,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token:
            raise CliError(3, "secret_unavailable", "FINMIND_TOKEN 不可用")
        chunks: list[dict[str, Any]] = []
        for chunk_start, chunk_end in sbl_short_pressure_date_ranges(start_date, end_date):
            existing = existing_margin_short_covering_breadth_chunk(
                target_root,
                chunk_start,
                chunk_end,
                contract,
            )
            if existing is not None:
                chunks.append(existing)
                continue
            rows = request_finmind_margin_short_covering_breadth(
                token,
                chunk_start,
                chunk_end,
            )
            chunk_id = uuid.uuid4().hex
            chunk_evidence: list[dict[str, Any]] = []
            persisted = persist_immutable_snapshot(
                run_id=chunk_id,
                source="finmind",
                dataset="TaiwanDailyShortSaleBalances",
                product=product,
                start_date=chunk_start,
                end_date=chunk_end,
                rows=rows,
                evidence=chunk_evidence,
                allow_empty=True,
                manifest_extra={
                    "api_endpoint": FINMIND_API,
                    "provider_datasets": ["TaiwanDailyShortSaleBalances"],
                    "empty_requested_window": not rows,
                    **contract,
                },
            )
            chunks.append(
                {
                    "record_count": persisted["record_count"],
                    "data_start": persisted["data_start"],
                    "data_end": persisted["data_end"],
                    "data_path": persisted["artifact"],
                    "data_sha256": persisted["sha256"],
                    "manifest_path": persisted["manifest"],
                    "manifest_sha256": persisted["manifest_sha256"],
                    "reused": False,
                }
            )
        index_path = target_root / "latest-index.json"
        evidence.extend(
            [
                {"type": "dataset", "path": chunk["data_path"], "sha256": chunk["data_sha256"]}
                for chunk in chunks
            ]
            + [
                {"type": "manifest", "path": chunk["manifest_path"], "sha256": chunk["manifest_sha256"]}
                for chunk in chunks
            ]
            + [
                {
                    "type": "snapshot_index",
                    "path": str(index_path),
                    "sha256": hashlib.sha256(index_path.read_bytes()).hexdigest(),
                    "mutable_selector_only": True,
                }
            ]
        )
        observed_starts = [str(chunk["data_start"]) for chunk in chunks if chunk["data_start"]]
        observed_ends = [str(chunk["data_end"]) for chunk in chunks if chunk["data_end"]]
        data = {
            "source": "finmind",
            "dataset": "TaiwanDailyShortSaleBalances",
            "product": product,
            "record_count": sum(int(chunk["record_count"]) for chunk in chunks),
            "data_start": min(observed_starts) if observed_starts else None,
            "data_end": max(observed_ends) if observed_ends else None,
            "snapshot_count": len(chunks),
            "reused_snapshot_count": sum(bool(chunk["reused"]) for chunk in chunks),
            "empty_snapshot_count": sum(int(chunk["record_count"]) == 0 for chunk in chunks),
            "snapshot_index": str(index_path),
            "snapshot_index_sha256": hashlib.sha256(index_path.read_bytes()).hexdigest(),
            "immutable_snapshot": True,
            "artifact": chunks[0]["data_path"] if len(chunks) == 1 else None,
            "manifest": chunks[0]["manifest_path"] if len(chunks) == 1 else None,
            "sha256": chunks[0]["data_sha256"] if len(chunks) == 1 else None,
            **contract,
            "read_only": True,
            "order_effect": "none",
            "paper_effect": "none",
            "live_effect": "none",
        }
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if args.source == "finmind" and args.dataset == "sbl-short-pressure-four-digit":
        product = args.product.upper()
        if product != "TAIWAN-SBL-SHORT-PRESSURE":
            raise CliError(
                2,
                "finmind_sbl_short_pressure_product_unsupported",
                "SBL short-pressure contract only accepts TAIWAN-SBL-SHORT-PRESSURE",
            )
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "End date cannot precede start date")
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        contract = {
            "signal_scope": "numeric_four_digit_sbl_short_pressure",
            "market_scope": "twse_tpex_emerging_and_tdr_mixed",
            "stock_id_pattern": "^[1-9][0-9]{3}$",
            "provider_dataset": "TaiwanDailyShortSaleBalances",
            "included_field_prefix": "SBLShortSales",
            "margin_short_fields_used": False,
            "previous_balance_used": False,
            "minimum_eligible_security_count": 100,
            "signal_measure": "sum(net_sbl_flow_shares) / sum(sbl_current_balance_shares)",
            "zero_current_balance_day_policy": "preserve_diagnostic_no_signal",
            "snapshot_partitioning": "calendar_month_resumable",
            "decision_usable_from": "next_trading_day_only",
            "provider_update_time": "weekdays approximately 21:00 Asia/Taipei",
            "provider_revision_risk": "historical_current_snapshot",
            "research_only": True,
            "qualification_eligible": False,
        }
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "finmind",
                    "dataset": "TaiwanDailyShortSaleBalances",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    **contract,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token:
            raise CliError(3, "secret_unavailable", "FINMIND_TOKEN 不可用")
        chunks: list[dict[str, Any]] = []
        for chunk_start, chunk_end in sbl_short_pressure_date_ranges(start_date, end_date):
            existing = existing_sbl_short_pressure_chunk(
                target_root,
                chunk_start,
                chunk_end,
                contract,
            )
            if existing is not None:
                chunks.append(existing)
                continue
            rows = request_finmind_sbl_short_pressure(token, chunk_start, chunk_end)
            chunk_id = uuid.uuid4().hex
            chunk_evidence: list[dict[str, Any]] = []
            persisted = persist_immutable_snapshot(
                run_id=chunk_id,
                source="finmind",
                dataset="TaiwanDailyShortSaleBalances",
                product=product,
                start_date=chunk_start,
                end_date=chunk_end,
                rows=rows,
                evidence=chunk_evidence,
                allow_empty=True,
                manifest_extra={
                    "api_endpoint": FINMIND_API,
                    "provider_datasets": ["TaiwanDailyShortSaleBalances"],
                    "empty_requested_window": not rows,
                    **contract,
                },
            )
            chunks.append(
                {
                    "record_count": persisted["record_count"],
                    "data_start": persisted["data_start"],
                    "data_end": persisted["data_end"],
                    "data_path": persisted["artifact"],
                    "data_sha256": persisted["sha256"],
                    "manifest_path": persisted["manifest"],
                    "manifest_sha256": persisted["manifest_sha256"],
                    "reused": False,
                }
            )
        index_path = target_root / "latest-index.json"
        evidence.extend(
            [
                {"type": "dataset", "path": chunk["data_path"], "sha256": chunk["data_sha256"]}
                for chunk in chunks
            ]
            + [
                {"type": "manifest", "path": chunk["manifest_path"], "sha256": chunk["manifest_sha256"]}
                for chunk in chunks
            ]
            + [
                {
                    "type": "snapshot_index",
                    "path": str(index_path),
                    "sha256": hashlib.sha256(index_path.read_bytes()).hexdigest(),
                    "mutable_selector_only": True,
                }
            ]
        )
        observed_starts = [str(chunk["data_start"]) for chunk in chunks if chunk["data_start"]]
        observed_ends = [str(chunk["data_end"]) for chunk in chunks if chunk["data_end"]]
        data = {
            "source": "finmind",
            "dataset": "TaiwanDailyShortSaleBalances",
            "product": product,
            "record_count": sum(int(chunk["record_count"]) for chunk in chunks),
            "data_start": min(observed_starts) if observed_starts else None,
            "data_end": max(observed_ends) if observed_ends else None,
            "snapshot_count": len(chunks),
            "reused_snapshot_count": sum(bool(chunk["reused"]) for chunk in chunks),
            "empty_snapshot_count": sum(int(chunk["record_count"]) == 0 for chunk in chunks),
            "snapshot_index": str(index_path),
            "snapshot_index_sha256": hashlib.sha256(index_path.read_bytes()).hexdigest(),
            "immutable_snapshot": True,
            "artifact": chunks[0]["data_path"] if len(chunks) == 1 else None,
            "manifest": chunks[0]["manifest_path"] if len(chunks) == 1 else None,
            "sha256": chunks[0]["data_sha256"] if len(chunks) == 1 else None,
            **contract,
            "read_only": True,
            "order_effect": "none",
            "paper_effect": "none",
            "live_effect": "none",
        }
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if args.source == "finmind" and args.dataset == "total-margin-purchase-money":
        product = args.product.upper()
        if product != "TAIWAN-TOTAL-MARGIN-PURCHASE-MONEY":
            raise CliError(
                2,
                "finmind_total_margin_product_unsupported",
                "Total-margin contract only accepts TAIWAN-TOTAL-MARGIN-PURCHASE-MONEY",
            )
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "End date cannot precede start date")
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        contract = {
            "signal_scope": "total_margin_purchase_money",
            "market_scope": "taiwan_total_market_provider_aggregate",
            "provider_name": "MarginPurchaseMoney",
            "amount_unit": "provider_reported_twd",
            "accounting_identity": "TodayBalance == YesBalance + buy - sell - Return",
            "accounting_identity_tolerance_twd": (
                market_sources.TOTAL_MARGIN_ACCOUNTING_IDENTITY_TOLERANCE_TWD
            ),
            "invalid_yesterday_balance": "reject_whole_day",
            "decision_usable_from": "next_trading_day_only",
            "provider_revision_risk": "historical_current_snapshot",
            "exact_daily_finalization_time": "unknown",
            "research_only": True,
            "qualification_eligible": False,
        }
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "finmind",
                    "dataset": "TaiwanStockTotalMarginPurchaseShortSale",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    **contract,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token:
            raise CliError(3, "secret_unavailable", "FINMIND_TOKEN 不可用")
        rows = request_finmind_total_margin_purchase_money(token, start_date, end_date)
        data = persist_immutable_snapshot(
            run_id=run_id,
            source="finmind",
            dataset="TaiwanStockTotalMarginPurchaseShortSale",
            product=product,
            start_date=start_date,
            end_date=end_date,
            rows=rows,
            evidence=evidence,
            manifest_extra={
                "api_endpoint": FINMIND_API,
                "provider_datasets": ["TaiwanStockTotalMarginPurchaseShortSale"],
                **contract,
            },
        )
        data.update(contract)
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if args.source == "finmind" and args.dataset == "foreign-trust-agreement-close-value-four-digit":
        product = args.product.upper()
        if product != "TAIWAN-FOREIGN-TRUST-AGREEMENT-CLOSE-VALUE":
            raise CliError(
                2,
                "finmind_foreign_trust_agreement_close_value_product_unsupported",
                "Agreement close-value contract only accepts TAIWAN-FOREIGN-TRUST-AGREEMENT-CLOSE-VALUE",
            )
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "End date cannot precede start date")
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        contract = {
            "signal_scope": "numeric_four_digit_foreign_trust_agreement_close_value",
            "market_scope": "twse_tpex_emerging_and_tdr_mixed",
            "stock_id_pattern": "^[1-9][0-9]{3}$",
            "investor_names": ["Foreign_Investor", "Investment_Trust"],
            "institutional_unit": "shares",
            "valuation_price": "same_day_close",
            "interpretation": "closing_price_equivalent_not_execution_money",
            "missing_close_for_agreed_stock": "reject_whole_day",
            "historical_market_membership_join": "forbidden",
            "decision_usable_from": "next_trading_day_only",
            "provider_revision_risk": "historical_current_snapshot",
            "exact_daily_finalization_time": "unknown",
            "research_only": True,
            "qualification_eligible": False,
        }
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "finmind",
                    "dataset": "TaiwanStockInstitutionalAgreementCloseValue",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    **contract,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token:
            raise CliError(3, "secret_unavailable", "FINMIND_TOKEN 不可用")
        rows = request_finmind_foreign_trust_agreement_close_value(token, start_date, end_date)
        data = persist_immutable_snapshot(
            run_id=run_id,
            source="finmind",
            dataset="TaiwanStockInstitutionalAgreementCloseValue",
            product=product,
            start_date=start_date,
            end_date=end_date,
            rows=rows,
            evidence=evidence,
            manifest_extra={
                "api_endpoint": FINMIND_API,
                "provider_datasets": [
                    "TaiwanStockInstitutionalInvestorsBuySell",
                    "TaiwanStockPrice",
                ],
                **contract,
            },
        )
        data.update(contract)
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if args.source == "finmind" and args.dataset == "foreign-trust-disagreement-breadth-four-digit":
        product = args.product.upper()
        if product != "TAIWAN-FOREIGN-TRUST-DISAGREEMENT-BREADTH":
            raise CliError(
                2,
                "finmind_foreign_trust_disagreement_product_unsupported",
                "Disagreement breadth contract only accepts TAIWAN-FOREIGN-TRUST-DISAGREEMENT-BREADTH",
            )
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "End date cannot precede start date")
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        contract = {
            "breadth_scope": "numeric_four_digit_foreign_trust_disagreement_flow",
            "market_scope": "twse_tpex_emerging_and_tdr_mixed",
            "stock_id_pattern": "^[1-9][0-9]{3}$",
            "investor_names": ["Foreign_Investor", "Investment_Trust"],
            "eligible_stock": "both_investors_nonzero_daily_net",
            "disagreement_state": "disagreement_stocks_greater_than_agreement_stocks",
            "historical_market_membership_join": "forbidden",
            "decision_usable_from": "next_trading_day_only",
            "provider_revision_risk": "historical_current_snapshot",
            "exact_daily_finalization_time": "unknown",
            "research_only": True,
            "qualification_eligible": False,
        }
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "finmind",
                    "dataset": "TaiwanStockInstitutionalDisagreementBreadth",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    **contract,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token:
            raise CliError(3, "secret_unavailable", "FINMIND_TOKEN 不可用")
        rows = request_finmind_foreign_trust_disagreement_breadth(token, start_date, end_date)
        data = persist_immutable_snapshot(
            run_id=run_id,
            source="finmind",
            dataset="TaiwanStockInstitutionalDisagreementBreadth",
            product=product,
            start_date=start_date,
            end_date=end_date,
            rows=rows,
            evidence=evidence,
            manifest_extra={
                "api_endpoint": FINMIND_API,
                "provider_dataset": "TaiwanStockInstitutionalInvestorsBuySell",
                **contract,
            },
        )
        data.update(contract)
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if args.source == "finmind" and args.dataset == "foreign-trust-agreement-breadth-four-digit":
        product = args.product.upper()
        if product != "TAIWAN-FOREIGN-TRUST-AGREEMENT-BREADTH":
            raise CliError(
                2,
                "finmind_foreign_trust_agreement_product_unsupported",
                "Agreement breadth contract only accepts TAIWAN-FOREIGN-TRUST-AGREEMENT-BREADTH",
            )
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "End date cannot precede start date")
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        contract = {
            "breadth_scope": "numeric_four_digit_foreign_trust_agreement_flow",
            "market_scope": "twse_tpex_emerging_and_tdr_mixed",
            "stock_id_pattern": "^[1-9][0-9]{3}$",
            "investor_names": ["Foreign_Investor", "Investment_Trust"],
            "zero_denominator_day": "omitted_as_unusable_observation",
            "historical_market_membership_join": "forbidden",
            "decision_usable_from": "next_trading_day_only",
            "provider_revision_risk": "historical_current_snapshot",
            "exact_daily_finalization_time": "unknown",
            "research_only": True,
            "qualification_eligible": False,
        }
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "finmind",
                    "dataset": "TaiwanStockInstitutionalAgreementBreadth",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    **contract,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token:
            raise CliError(3, "secret_unavailable", "FINMIND_TOKEN 不可用")
        rows = request_finmind_foreign_trust_agreement_breadth(token, start_date, end_date)
        data = persist_immutable_snapshot(
            run_id=run_id,
            source="finmind",
            dataset="TaiwanStockInstitutionalAgreementBreadth",
            product=product,
            start_date=start_date,
            end_date=end_date,
            rows=rows,
            evidence=evidence,
            manifest_extra={
                "api_endpoint": FINMIND_API,
                "provider_dataset": "TaiwanStockInstitutionalInvestorsBuySell",
                **contract,
            },
        )
        data.update(contract)
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if args.source == "finmind" and args.dataset == "foreign-buy-breadth-four-digit":
        product = args.product.upper()
        if product != "TAIWAN-FOREIGN-BUY-BREADTH":
            raise CliError(
                2,
                "finmind_foreign_buy_breadth_product_unsupported",
                "FinMind foreign breadth contract only accepts TAIWAN-FOREIGN-BUY-BREADTH",
            )
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "End date cannot precede start date")
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        contract = {
            "breadth_scope": "numeric_four_digit_foreign_investor_flow",
            "market_scope": "twse_tpex_emerging_and_tdr_mixed",
            "stock_id_pattern": "^[1-9][0-9]{3}$",
            "investor_name": "Foreign_Investor",
            "excluded_investor_names": [
                "Foreign_Dealer_Self",
                "Investment_Trust",
                "Dealer_self",
                "Dealer_Hedging",
            ],
            "historical_market_membership_join": "forbidden",
            "decision_usable_from": "next_trading_day_only",
            "provider_revision_risk": "historical_current_snapshot",
            "exact_daily_finalization_time": "unknown",
            "research_only": True,
            "qualification_eligible": False,
        }
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "finmind",
                    "dataset": "TaiwanStockInstitutionalInvestorsBuySellBreadth",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    **contract,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token:
            raise CliError(3, "secret_unavailable", "FINMIND_TOKEN 不可用")
        rows = request_finmind_foreign_buy_breadth(token, start_date, end_date)
        data = persist_immutable_snapshot(
            run_id=run_id,
            source="finmind",
            dataset="TaiwanStockInstitutionalInvestorsBuySellBreadth",
            product=product,
            start_date=start_date,
            end_date=end_date,
            rows=rows,
            evidence=evidence,
            manifest_extra={
                "api_endpoint": FINMIND_API,
                "provider_dataset": "TaiwanStockInstitutionalInvestorsBuySell",
                **contract,
            },
        )
        data.update(contract)
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if args.source == "finmind" and args.dataset == "day-trading-breadth-four-digit":
        product = args.product.upper()
        if product != "TAIWAN-DAY-TRADING-BREADTH":
            raise CliError(
                2,
                "finmind_day_trading_breadth_product_unsupported",
                "FinMind day-trading breadth contract only accepts TAIWAN-DAY-TRADING-BREADTH",
            )
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "End date cannot precede start date")
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        contract = {
            "breadth_scope": "numeric_four_digit_day_trading_participation_breadth",
            "market_scope": "twse_tpex_emerging_and_tdr_mixed",
            "stock_id_pattern": "^[1-9][0-9]{3}$",
            "signal_field": "day_trading_participation_breadth",
            "numerator": "positive_day_trading_four_digit_security_count",
            "denominator_product": "TAIWAN-TOP10-TURNOVER-CONCENTRATION",
            "denominator_field": "positive_turnover_security_count",
            "minimum_day_trading_security_count": 100,
            "minimum_positive_turnover_security_count": 500,
            "historical_market_membership_join": "forbidden",
            "decision_usable_from": "next_trading_day_only",
            "exact_daily_finalization_time": "unknown",
            "finalized_history_use": "exploratory_screening_only",
            "research_only": True,
            "qualification_eligible": False,
        }
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "finmind",
                    "dataset": "TaiwanStockDayTradingBreadth",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    **contract,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token:
            raise CliError(3, "secret_unavailable", "FINMIND_TOKEN 不可用")
        numerator_rows = request_finmind_four_digit_day_trading_counts(
            token,
            start_date,
            end_date,
        )
        denominator_counts, denominator_evidence = load_turnover_denominator_counts(
            start_date,
            end_date,
        )
        evidence.extend(denominator_evidence)
        rows: list[dict[str, Any]] = []
        for numerator_row in numerator_rows:
            day_text = str(numerator_row["date"])
            numerator = int(numerator_row["day_trading_security_count"])
            denominator = denominator_counts.get(day_text)
            if denominator is None:
                raise CliError(
                    4,
                    "day_trading_denominator_missing",
                    "Day-trading date has no matching positive-turnover denominator",
                    {"date": day_text},
                )
            if numerator < 100 or denominator < 500 or numerator > denominator:
                raise CliError(
                    4,
                    "day_trading_breadth_invalid",
                    "Day-trading breadth violates its frozen coverage contract",
                    {"date": day_text},
                )
            rows.append(
                {
                    "date": day_text,
                    "market": "TAIWAN_MIXED",
                    "scope": "numeric_four_digit_day_trading_participation_breadth",
                    "day_trading_security_count": numerator,
                    "positive_turnover_security_count": denominator,
                    "day_trading_participation_breadth": numerator / denominator,
                    "observation_status": "complete",
                    "decision_usable_from": "next_trading_day_only",
                }
            )
        data = persist_immutable_snapshot(
            run_id=run_id,
            source="finmind",
            dataset="TaiwanStockDayTradingBreadth",
            product=product,
            start_date=start_date,
            end_date=end_date,
            rows=rows,
            evidence=evidence,
            manifest_extra={
                "api_endpoint": FINMIND_API,
                "provider_dataset": "TaiwanStockDayTrading",
                **contract,
            },
        )
        data.update(contract)
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if args.source == "finmind" and args.dataset == "top10-turnover-concentration-four-digit":
        product = args.product.upper()
        if product != "TAIWAN-TOP10-TURNOVER-CONCENTRATION":
            raise CliError(
                2,
                "finmind_turnover_concentration_product_unsupported",
                "FinMind turnover-concentration contract only accepts TAIWAN-TOP10-TURNOVER-CONCENTRATION",
            )
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "End date cannot precede start date")
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        contract = {
            "turnover_scope": "numeric_four_digit_turnover_concentration",
            "market_scope": "twse_tpex_emerging_and_tdr_mixed",
            "stock_id_pattern": "^[1-9][0-9]{3}$",
            "signal_field": "top_10_turnover_share",
            "diagnostic_field": "turnover_hhi",
            "top_security_count": 10,
            "minimum_positive_turnover_security_count": 100,
            "historical_market_membership_join": "forbidden",
            "decision_usable_from": "next_trading_day_only",
            "exact_daily_finalization_time": "unknown",
            "research_only": True,
            "qualification_eligible": False,
        }
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "finmind",
                    "dataset": "TaiwanStockPriceTurnoverConcentration",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    **contract,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token:
            raise CliError(3, "secret_unavailable", "FINMIND_TOKEN 不可用")
        rows = request_finmind_four_digit_top10_turnover_concentration(
            token,
            start_date,
            end_date,
        )
        data = persist_immutable_snapshot(
            run_id=run_id,
            source="finmind",
            dataset="TaiwanStockPriceTurnoverConcentration",
            product=product,
            start_date=start_date,
            end_date=end_date,
            rows=rows,
            evidence=evidence,
            manifest_extra={
                "api_endpoint": FINMIND_API,
                "provider_dataset": "TaiwanStockPrice",
                **contract,
            },
        )
        data.update(contract)
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if args.source == "finmind" and args.dataset == "down-turnover-share-four-digit":
        product = args.product.upper()
        if product != "TAIWAN-DOWN-TURNOVER-SHARE":
            raise CliError(
                2,
                "finmind_down_turnover_product_unsupported",
                "FinMind down-turnover contract only accepts TAIWAN-DOWN-TURNOVER-SHARE",
            )
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "End date cannot precede start date")
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        contract = {
            "turnover_scope": "numeric_four_digit_directional_turnover",
            "market_scope": "twse_tpex_emerging_and_tdr_mixed",
            "stock_id_pattern": "^[1-9][0-9]{3}$",
            "signal_field": "down_turnover_share",
            "directional_denominator": "up_turnover_money_twd + down_turnover_money_twd",
            "flat_turnover_treatment": "excluded",
            "minimum_directional_security_count": 100,
            "historical_market_membership_join": "forbidden",
            "decision_usable_from": "next_trading_day_only",
            "exact_daily_finalization_time": "unknown",
            "research_only": True,
            "qualification_eligible": False,
        }
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "finmind",
                    "dataset": "TaiwanStockPriceDirectionalTurnover",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    **contract,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token:
            raise CliError(3, "secret_unavailable", "FINMIND_TOKEN 不可用")
        rows = request_finmind_four_digit_down_turnover_share(token, start_date, end_date)
        data = persist_immutable_snapshot(
            run_id=run_id,
            source="finmind",
            dataset="TaiwanStockPriceDirectionalTurnover",
            product=product,
            start_date=start_date,
            end_date=end_date,
            rows=rows,
            evidence=evidence,
            manifest_extra={
                "api_endpoint": FINMIND_API,
                "provider_dataset": "TaiwanStockPrice",
                **contract,
            },
        )
        data.update(contract)
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if args.source == "finmind" and args.dataset == "intraday-return-dispersion-four-digit":
        product = args.product.upper()
        if product != "TAIWAN-FOUR-DIGIT-INTRADAY-RETURN-DISPERSION":
            raise CliError(
                2,
                "finmind_intraday_return_dispersion_product_unsupported",
                "FinMind intraday-return dispersion contract only accepts TAIWAN-FOUR-DIGIT-INTRADAY-RETURN-DISPERSION",
            )
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "End date cannot precede start date")
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        contract = {
            "provider_dataset": "TaiwanStockPrice",
            "dispersion_scope": "numeric_four_digit_intraday_return_dispersion",
            "market_scope": "twse_tpex_emerging_and_tdr_mixed",
            "stock_id_pattern": "^[1-9][0-9]{3}$",
            "security_return": "close / open - 1",
            "center_method": "cross_sectional_median",
            "dispersion_method": "median_absolute_deviation",
            "signal_field": "intraday_return_mad",
            "minimum_eligible_security_count": 500,
            "historical_market_membership_join": "forbidden",
            "decision_usable_from": "next_trading_day_only",
            "exact_daily_finalization_time": "unknown",
            "finalized_history_use": "exploratory_screening_only",
            "research_only": True,
            "qualification_eligible": False,
        }
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "finmind",
                    "dataset": "TaiwanStockPriceIntradayReturnDispersion",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    **contract,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token:
            raise CliError(3, "secret_unavailable", "FINMIND_TOKEN 不可用")
        rows = request_finmind_four_digit_intraday_return_dispersion(
            token,
            start_date,
            end_date,
        )
        data = persist_immutable_snapshot(
            run_id=run_id,
            source="finmind",
            dataset="TaiwanStockPriceIntradayReturnDispersion",
            product=product,
            start_date=start_date,
            end_date=end_date,
            rows=rows,
            evidence=evidence,
            manifest_extra={
                "api_endpoint": FINMIND_API,
                **contract,
            },
        )
        data.update(contract)
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if args.source == "finmind" and args.dataset == "gap-rejection-breadth-four-digit":
        product = args.product.upper()
        if product != "TAIWAN-FOUR-DIGIT-GAP-REJECTION-BREADTH":
            raise CliError(
                2,
                "finmind_gap_rejection_product_unsupported",
                "FinMind gap-rejection contract only accepts TAIWAN-FOUR-DIGIT-GAP-REJECTION-BREADTH",
            )
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "End date cannot precede start date")
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        contract = {
            "provider_dataset": "TaiwanStockPrice",
            "breadth_scope": "numeric_four_digit_gap_rejection_breadth",
            "market_scope": "twse_tpex_emerging_and_tdr_mixed",
            "stock_id_pattern": "^[1-9][0-9]{3}$",
            "previous_close_formula": "close - spread",
            "significant_gap_fraction": 0.005,
            "signal_fields": ["down_gap_rejection_share", "up_gap_rejection_share"],
            "minimum_eligible_security_count": 500,
            "historical_market_membership_join": "forbidden",
            "decision_usable_from": "next_trading_day_only",
            "exact_daily_finalization_time": "unknown",
            "finalized_history_use": "exploratory_screening_only",
            "research_only": True,
            "qualification_eligible": False,
        }
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "finmind",
                    "dataset": "TaiwanStockPriceGapRejectionBreadth",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    **contract,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token:
            raise CliError(3, "secret_unavailable", "FINMIND_TOKEN 不可用")
        rows = request_finmind_four_digit_gap_rejection_breadth(
            token,
            start_date,
            end_date,
        )
        data = persist_immutable_snapshot(
            run_id=run_id,
            source="finmind",
            dataset="TaiwanStockPriceGapRejectionBreadth",
            product=product,
            start_date=start_date,
            end_date=end_date,
            rows=rows,
            evidence=evidence,
            manifest_extra={"api_endpoint": FINMIND_API, **contract},
        )
        data.update(contract)
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if args.source == "finmind" and args.dataset == "weak-close-breadth-four-digit":
        product = args.product.upper()
        if product != "TAIWAN-FOUR-DIGIT-WEAK-CLOSE-BREADTH":
            raise CliError(
                2,
                "finmind_weak_close_product_unsupported",
                "FinMind weak-close contract only accepts TAIWAN-FOUR-DIGIT-WEAK-CLOSE-BREADTH",
            )
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "End date cannot precede start date")
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        contract = {
            "provider_dataset": "TaiwanStockPrice",
            "breadth_scope": "numeric_four_digit_weak_close_breadth",
            "market_scope": "twse_tpex_emerging_and_tdr_mixed",
            "stock_id_pattern": "^[1-9][0-9]{3}$",
            "close_location_formula": "(close - low) / (high - low)",
            "close_location_threshold": 0.20,
            "signal_field": "weak_close_share",
            "minimum_eligible_security_count": 500,
            "historical_market_membership_join": "forbidden",
            "decision_usable_from": "next_trading_day_only",
            "exact_daily_finalization_time": "unknown",
            "finalized_history_use": "exploratory_screening_only",
            "research_only": True,
            "qualification_eligible": False,
        }
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "finmind",
                    "dataset": "TaiwanStockPriceWeakCloseBreadth",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    **contract,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token:
            raise CliError(3, "secret_unavailable", "FINMIND_TOKEN 不可用")
        rows = request_finmind_four_digit_weak_close_breadth(
            token,
            start_date,
            end_date,
        )
        data = persist_immutable_snapshot(
            run_id=run_id,
            source="finmind",
            dataset="TaiwanStockPriceWeakCloseBreadth",
            product=product,
            start_date=start_date,
            end_date=end_date,
            rows=rows,
            evidence=evidence,
            manifest_extra={"api_endpoint": FINMIND_API, **contract},
        )
        data.update(contract)
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if args.source == "finmind" and args.dataset == "stock-breadth-four-digit":
        product = args.product.upper()
        if product != "TAIWAN-FOUR-DIGIT-BREADTH":
            raise CliError(
                2,
                "finmind_four_digit_breadth_product_unsupported",
                "FinMind four-digit breadth contract only accepts TAIWAN-FOUR-DIGIT-BREADTH",
            )
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "End date cannot precede start date")
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "finmind",
                    "dataset": "TaiwanStockPriceBreadth",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    "breadth_scope": "numeric_four_digit_equity_like",
                    "market_scope": "twse_tpex_emerging_and_tdr_mixed",
                    "stock_id_pattern": "^[1-9][0-9]{3}$",
                    "research_only": True,
                    "qualification_eligible": False,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token:
            raise CliError(3, "secret_unavailable", "FINMIND_TOKEN 不可用")
        rows = request_finmind_four_digit_breadth(token, start_date, end_date)
        data = persist_immutable_snapshot(
            run_id=run_id,
            source="finmind",
            dataset="TaiwanStockPriceBreadth",
            product=product,
            start_date=start_date,
            end_date=end_date,
            rows=rows,
            evidence=evidence,
            manifest_extra={
                "api_endpoint": FINMIND_API,
                "provider_dataset": "TaiwanStockPrice",
                "breadth_scope": "numeric_four_digit_equity_like",
                "market_scope": "twse_tpex_emerging_and_tdr_mixed",
                "stock_id_pattern": "^[1-9][0-9]{3}$",
                "historical_market_membership_join": "forbidden",
                "decision_usable_from": "next_trading_day_only",
                "research_only": True,
                "qualification_eligible": False,
            },
        )
        data.update(
            {
                "breadth_scope": "numeric_four_digit_equity_like",
                "market_scope": "twse_tpex_emerging_and_tdr_mixed",
                "stock_id_pattern": "^[1-9][0-9]{3}$",
                "decision_usable_from": "next_trading_day_only",
                "research_only": True,
                "qualification_eligible": False,
            }
        )
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if args.source == "finmind" and args.dataset == "stock-daily-all":
        product = args.product.upper()
        if product != "TAIWAN-STOCK-DAILY-ALL":
            raise CliError(
                2,
                "finmind_all_stock_product_unsupported",
                "FinMind all-stock daily research contract only accepts TAIWAN-STOCK-DAILY-ALL",
            )
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date != start_date:
            raise CliError(
                2,
                "finmind_all_stock_single_date_required",
                "FinMind all-stock daily sync requires the same start and end date",
            )
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "finmind",
                    "dataset": "TaiwanStockPrice",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    "market_scope": "twse_tpex_emerging_mixed",
                    "historical_market_membership": "unavailable",
                    "research_only": True,
                    "qualification_eligible": False,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token:
            raise CliError(3, "secret_unavailable", "FINMIND_TOKEN 不可用")
        rows = request_finmind_all_stock_daily(token, start_date)
        data = persist_immutable_snapshot(
            run_id=run_id,
            source="finmind",
            dataset="TaiwanStockPrice",
            product=product,
            start_date=start_date,
            end_date=end_date,
            rows=rows,
            evidence=evidence,
            manifest_extra={
                "api_endpoint": FINMIND_API,
                "market_scope": "twse_tpex_emerging_mixed",
                "historical_market_membership": "unavailable",
                "survivorship_bias_if_joined_to_current_stock_info": "known",
                "research_only": True,
                "qualification_eligible": False,
            },
        )
        data.update(
            {
                "market_scope": "twse_tpex_emerging_mixed",
                "historical_market_membership": "unavailable",
                "research_only": True,
                "qualification_eligible": False,
            }
        )
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if args.source == "twse" and args.dataset == "sector-total-return":
        product = args.product.upper()
        if product != "TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN":
            raise CliError(
                2,
                "twse_sector_total_return_product_unsupported",
                "TWSE sector total-return research contract only accepts "
                "TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN",
            )
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "End date cannot precede start date")
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "twse",
                    "dataset": "TwseSectorTotalReturn",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    "scope": "sector_total_return_indices",
                    "decision_usable_from": "next_trading_day_only",
                    "research_only": True,
                    "qualification_eligible": False,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        rows = request_twse_sector_total_return(start_date, end_date)
        data = persist_immutable_snapshot(
            run_id=run_id,
            source="twse",
            dataset="TwseSectorTotalReturn",
            product=product,
            start_date=start_date,
            end_date=end_date,
            rows=rows,
            evidence=evidence,
            manifest_extra={
                "source_url": market_sources.TWSE_SECTOR_TOTAL_RETURN_URL,
                "source_report": "EFTRI",
                "scope": "sector_total_return_indices",
                "fields": [
                    "electronic_total_return_index",
                    "financial_insurance_total_return_index",
                ],
                "decision_usable_from": "next_trading_day_only",
                "research_only": True,
                "qualification_eligible": False,
                "read_only": True,
                "order_effect": "none",
                "paper_effect": "none",
                "live_effect": "none",
            },
        )
        data.update(
            {
                "scope": "sector_total_return_indices",
                "decision_usable_from": "next_trading_day_only",
                "research_only": True,
                "qualification_eligible": False,
                "read_only": True,
                "order_effect": "none",
                "paper_effect": "none",
                "live_effect": "none",
            }
        )
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if args.source == "twse" and args.dataset == "market-breadth":
        product = args.product.upper()
        if product != "TWSE-BREADTH":
            raise CliError(
                2,
                "twse_market_breadth_product_unsupported",
                "TWSE market-breadth research contract only accepts TWSE-BREADTH",
            )
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "End date cannot precede start date")
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "twse",
                    "dataset": "MarketBreadth",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    "research_only": True,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        chunks: list[dict[str, Any]] = []
        for chunk_start, chunk_end in twse_breadth_date_ranges(start_date, end_date):
            existing = existing_twse_breadth_chunk(target_root, chunk_start, chunk_end)
            if existing is not None:
                chunks.append(existing)
                continue
            rows = request_twse_market_breadth(chunk_start, chunk_end)
            chunk_id = uuid.uuid4().hex
            chunk_evidence: list[dict[str, Any]] = []
            persisted = persist_immutable_snapshot(
                run_id=chunk_id,
                source="twse",
                dataset="MarketBreadth",
                product=product,
                start_date=chunk_start,
                end_date=chunk_end,
                rows=rows,
                evidence=chunk_evidence,
                manifest_extra={
                    "source_url": market_sources.TWSE_MI_INDEX_URL,
                    "breadth_scope": "stocks",
                    "decision_usable_from": "next_trading_day_only",
                    "research_only": True,
                    "qualification_eligible": False,
                },
            )
            chunks.append(
                {
                    "record_count": persisted["record_count"],
                    "data_start": persisted["data_start"],
                    "data_end": persisted["data_end"],
                    "data_path": persisted["artifact"],
                    "data_sha256": persisted["sha256"],
                    "manifest_path": persisted["manifest"],
                    "manifest_sha256": persisted["manifest_sha256"],
                    "reused": False,
                }
            )
        index_path = target_root / "latest-index.json"
        evidence.extend(
            [
                {
                    "type": "dataset",
                    "path": chunk["data_path"],
                    "sha256": chunk["data_sha256"],
                }
                for chunk in chunks
            ]
            + [
                {
                    "type": "manifest",
                    "path": chunk["manifest_path"],
                    "sha256": chunk["manifest_sha256"],
                }
                for chunk in chunks
            ]
            + [
                {
                    "type": "snapshot_index",
                    "path": str(index_path),
                    "sha256": hashlib.sha256(index_path.read_bytes()).hexdigest(),
                    "mutable_selector_only": True,
                }
            ]
        )
        data = {
            "source": "twse",
            "dataset": "MarketBreadth",
            "product": product,
            "record_count": sum(int(chunk["record_count"]) for chunk in chunks),
            "data_start": min(str(chunk["data_start"]) for chunk in chunks),
            "data_end": max(str(chunk["data_end"]) for chunk in chunks),
            "snapshot_count": len(chunks),
            "reused_snapshot_count": sum(bool(chunk["reused"]) for chunk in chunks),
            "snapshot_index": str(index_path),
            "snapshot_index_sha256": hashlib.sha256(index_path.read_bytes()).hexdigest(),
            "immutable_snapshot": True,
            "breadth_scope": "stocks",
            "decision_usable_from": "next_trading_day_only",
            "research_only": True,
            "qualification_eligible": False,
            "read_only": True,
            "order_effect": "none",
            "paper_effect": "none",
            "live_effect": "none",
        }
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if args.source == "taifex" and args.dataset == "closing-bid-ask":
        product = args.product.upper()
        if product != "TAIFEX-TX-CLOSING-BID-ASK":
            raise CliError(2, "taifex_closing_bid_ask_product_invalid", "TAIFEX closing bid/ask only accepts TAIFEX-TX-CLOSING-BID-ASK")
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        archive_value = getattr(args, "archive", None)
        if archive_value:
            if end_date < start_date:
                raise CliError(2, "taifex_closing_bid_ask_range_invalid", "TAIFEX closing bid/ask end date cannot precede start date")
        elif end_date < start_date or (end_date - start_date).days > 62:
            raise CliError(2, "taifex_closing_bid_ask_range_invalid", "TAIFEX closing bid/ask each batch is limited to 63 calendar days")
        dates = [] if archive_value else taiwan_research_request_dates(start_date, end_date)
        run_id = uuid.uuid4().hex
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "taifex",
                    "dataset": "DailyMarketReportFutClosingBidAsk",
                    "product": product,
                    "trading_date_count": len(dates),
                    "archive_import": bool(archive_value),
                    "research_only": True,
                    "qualification_eligible": False,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        archive_metadata: dict[str, Any] = {}
        if archive_value:
            rows, archive_metadata = parse_taifex_tx_closing_bid_ask_annual_zip(
                Path(archive_value).resolve(),
                start_date=start_date,
                end_date=end_date,
            )
            dates = sorted({date.fromisoformat(str(row["date"])) for row in rows})
        else:
            rows = []
            for trading_date in dates:
                rows.extend(
                    parse_taifex_tx_closing_bid_ask(
                        request_taifex_daily_futures_report(trading_date),
                        trading_date,
                    )
                )
        data = persist_immutable_snapshot(
            run_id=run_id,
            source="taifex",
            dataset="DailyMarketReportFutClosingBidAsk",
            product=product,
            start_date=start_date,
            end_date=end_date,
            rows=rows,
            evidence=evidence,
            manifest_extra={
                "source_url": market_sources.TAIFEX_DAILY_FUTURES_REPORT_URL,
                "product_scope": "TX_explicit_monthly_contracts",
                "session": "day",
                "fields": ["best_bid", "best_ask"],
                "spread_definition": "(best_ask-best_bid)/((best_ask+best_bid)/2)",
                "decision_usable_from": "next_trading_day_only",
                "historical_publication_time": "UNKNOWN",
                "research_only": True,
                "qualification_eligible": False,
                **(
                    {
                        "acquisition_method": "owner_provided_official_annual_zip",
                        **archive_metadata,
                    }
                    if archive_value
                    else {}
                ),
            },
        )
        data.update(
            {
                "source": "taifex",
                "dataset": "DailyMarketReportFutClosingBidAsk",
                "product": product,
                "trading_date_count": len(dates),
                "row_count": len(rows),
                "archive_import": bool(archive_value),
                "decision_usable_from": "next_trading_day_only",
                "historical_publication_time": "UNKNOWN",
                "research_only": True,
                "qualification_eligible": False,
            }
        )
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if args.source == "taifex" and args.dataset == "put-call-ratio":
        product = args.product.upper()
        if product != "TXO-PUT-CALL":
            raise CliError(
                2,
                "taifex_put_call_product_unsupported",
                "TAIFEX Put/Call research contract only accepts TXO-PUT-CALL",
            )
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "End date cannot precede start date")
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "taifex",
                    "dataset": "PutCallRatio",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    "research_only": True,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        rows = request_taifex_put_call_ratio(start_date, end_date)
        data = persist_immutable_snapshot(
            run_id=run_id,
            source="taifex",
            dataset="PutCallRatio",
            product=product,
            start_date=start_date,
            end_date=end_date,
            rows=rows,
            evidence=evidence,
            manifest_extra={
                "source_url": market_sources.TAIFEX_PUT_CALL_RATIO_URL,
                "market": "options",
                "contract_scope": "monthly_and_weekly_combined",
                "ratio_definition": "put_total_divided_by_call_total",
                "publication_at": None,
                "publication_time_status": "UNKNOWN",
                "exploratory_next_trading_day_assumption": True,
                "qualification_eligible": False,
                "research_only": True,
            },
        )
        data.update(
            {
                "publication_time_status": "UNKNOWN",
                "qualification_eligible": False,
                "research_only": True,
            }
        )
        return make_envelope(
            "data sync",
            run_id=run_id,
            data=data,
            evidence=evidence,
            warnings=[
                "Historical publication time is UNKNOWN; this snapshot is exploratory and cannot qualify a strategy or authorize Paper"
            ],
        ), 0
    if args.source == "taifex" and args.dataset == "large-trader-open-interest":
        product = args.product.upper()
        if product != "TX-LARGE-TRADER":
            raise CliError(
                2,
                "taifex_large_trader_product_unsupported",
                "TAIFEX large-trader research contract only accepts TX-LARGE-TRADER",
            )
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "End date cannot precede start date")
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "taifex",
                    "dataset": "LargeTraderOpenInterest",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        rows = request_taifex_large_trader_open_interest(start_date, end_date)
        if not rows:
            raise CliError(
                4,
                "taifex_large_trader_unavailable",
                "TAIFEX returned no complete TX/TXO large-trader observations",
            )
        data = persist_immutable_snapshot(
            run_id=run_id,
            source="taifex",
            dataset="LargeTraderOpenInterest",
            product=product,
            start_date=start_date,
            end_date=end_date,
            rows=rows,
            evidence=evidence,
            manifest_extra={
                "source_urls": {
                    "futures": market_sources.TAIFEX_LARGE_TRADER_FUTURES_URL,
                    "options": market_sources.TAIFEX_LARGE_TRADER_OPTIONS_URL,
                },
                "markets": ["futures", "options"],
                "contract_scope": "all_contracts",
                "trader_scopes": [
                    "all_large_traders",
                    "specific_legal_entities",
                ],
                "sessions": ["post_close_open_interest"],
                "decision_usable_from": "next_trading_day_only",
                "operational_availability_before_taiwan_open": "UNKNOWN",
            },
        )
        data["decision_usable_from"] = "next_trading_day_only"
        data["operational_availability_before_taiwan_open"] = "UNKNOWN"
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if args.source == "finmind" and args.dataset == "institutional-derivatives":
        product = args.product.upper()
        supported_products = {
            "TX-INSTITUTIONAL": (
                "foreign",
                request_finmind_foreign_derivatives_positioning,
            ),
            "TX-DEALER-HEDGING": (
                "dealer",
                request_finmind_dealer_derivatives_positioning,
            ),
        }
        if product not in supported_products:
            raise CliError(
                2,
                "institutional_product_unsupported",
                "Institutional derivatives research contract only accepts registered products",
            )
        investor, positioning_request = supported_products[product]
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "End date cannot precede start date")
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        manifest_path = target_root / f"{snapshot_name}.manifest.json"
        index_path = target_root / "latest-index.json"
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "finmind",
                    "dataset": "InstitutionalDerivatives",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token:
            raise CliError(3, "secret_unavailable", "FINMIND_TOKEN 不可用")
        rows = positioning_request(
            token,
            start_date,
            end_date,
        )
        if not rows:
            raise CliError(
                4,
                "institutional_data_unavailable",
                f"FinMind returned no complete {investor} derivatives observations",
            )
        raw = canonical_rows(rows)
        digest = hashlib.sha256(raw).hexdigest()
        target_root.mkdir(parents=True, exist_ok=True)
        temporary_path = target_root / f".{snapshot_name}.jsonl.tmp"
        temporary_path.write_bytes(raw)
        temporary_path.replace(data_path)
        fetched_at = now_iso()
        dates = sorted({str(row["date"]) for row in rows})
        manifest = {
            "schema_version": "1",
            "snapshot_id": run_id,
            "run_id": run_id,
            "source": "finmind",
            "api_endpoint": FINMIND_API,
            "provider_datasets": [
                "TaiwanFuturesInstitutionalInvestors",
                "TaiwanOptionInstitutionalInvestors",
            ],
            "dataset": "InstitutionalDerivatives",
            "product": product,
            "investor": investor,
            "markets": ["futures", "options"],
            "requested_start": start_date.isoformat(),
            "requested_end": end_date.isoformat(),
            "data_start": dates[0],
            "data_end": dates[-1],
            "fetched_at": fetched_at,
            "record_count": len(rows),
            "sessions": ["day"],
            "data_path": str(data_path),
            "sha256": digest,
            "immutable": True,
            "read_only": True,
            "order_effect": "none",
            "paper_effect": "none",
            "live_effect": "none",
        }
        manifest_bytes = (
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
        ).encode("utf-8")
        manifest_temporary_path = target_root / f".{snapshot_name}.manifest.json.tmp"
        manifest_temporary_path.write_bytes(manifest_bytes)
        manifest_temporary_path.replace(manifest_path)
        manifest_hash = hashlib.sha256(manifest_bytes).hexdigest()
        existing_snapshots: list[dict[str, Any]] = []
        if index_path.is_file():
            try:
                existing_index = json.loads(index_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise CliError(4, "snapshot_index_invalid", "Institutional Snapshot Index is invalid") from exc
            if (
                not isinstance(existing_index, dict)
                or existing_index.get("source") != "finmind"
                or existing_index.get("dataset") != "InstitutionalDerivatives"
                or existing_index.get("product") != product
                or not isinstance(existing_index.get("snapshots"), list)
            ):
                raise CliError(4, "snapshot_index_invalid", "Institutional Snapshot Index identity is inconsistent")
            existing_snapshots = list(existing_index["snapshots"])
        index = {
            "schema_version": "1",
            "source": "finmind",
            "dataset": "InstitutionalDerivatives",
            "product": product,
            "updated_at": fetched_at,
            "snapshots": [
                *existing_snapshots,
                {
                    "snapshot_id": run_id,
                    "requested_start": start_date.isoformat(),
                    "requested_end": end_date.isoformat(),
                    "data_start": dates[0],
                    "data_end": dates[-1],
                    "fetched_at": fetched_at,
                    "manifest_path": str(manifest_path),
                    "manifest_sha256": manifest_hash,
                    "data_path": str(data_path),
                    "data_sha256": digest,
                },
            ],
        }
        index_bytes = (
            json.dumps(index, ensure_ascii=False, indent=2) + "\n"
        ).encode("utf-8")
        index_temporary_path = target_root / f".latest-index.{run_id}.json.tmp"
        index_temporary_path.write_bytes(index_bytes)
        index_temporary_path.replace(index_path)
        index_hash = hashlib.sha256(index_bytes).hexdigest()
        evidence.extend(
            [
                {"type": "dataset", "path": str(data_path), "sha256": digest},
                {"type": "manifest", "path": str(manifest_path), "sha256": manifest_hash},
                {
                    "type": "snapshot_index",
                    "path": str(index_path),
                    "sha256": index_hash,
                    "mutable_selector_only": True,
                },
            ]
        )
        return make_envelope(
            "data sync",
            run_id=run_id,
            data={
                "source": "finmind",
                "dataset": "InstitutionalDerivatives",
                "product": product,
                "record_count": len(rows),
                "data_start": dates[0],
                "data_end": dates[-1],
                "artifact": str(data_path),
                "manifest": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "snapshot_index": str(index_path),
                "snapshot_index_sha256": index_hash,
                "immutable_snapshot": True,
                "sha256": digest,
                "read_only": True,
                "order_effect": "none",
                "paper_effect": "none",
                "live_effect": "none",
            },
            evidence=evidence,
        ), 0
    if args.source == "official-us-close" and args.dataset == "global-daily":
        product = args.product.upper()
        if product != "US-RISK":
            raise CliError(
                2,
                "official_us_product_unsupported",
                "Official US close research contract only accepts US-RISK",
            )
        start_date = parse_date(args.start, "start date")
        end_date = parse_date(args.end, "end date")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "End date cannot precede start date")
        run_id = uuid.uuid4().hex
        target_root = product_root(product)
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        manifest_path = target_root / f"{snapshot_name}.manifest.json"
        index_path = target_root / "latest-index.json"
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "official-us-close",
                    "dataset": "GlobalDailyClose",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        rows = request_official_us_risk_daily(start_date, end_date)
        if not rows:
            raise CliError(
                4,
                "official_us_data_unavailable",
                "Official US close sources returned no complete observations",
            )
        raw = canonical_rows(rows)
        digest = hashlib.sha256(raw).hexdigest()
        target_root.mkdir(parents=True, exist_ok=True)
        temporary_path = target_root / f".{snapshot_name}.jsonl.tmp"
        temporary_path.write_bytes(raw)
        temporary_path.replace(data_path)
        fetched_at = now_iso()
        dates = [str(row["date"]) for row in rows]
        manifest = {
            "schema_version": "1",
            "snapshot_id": run_id,
            "run_id": run_id,
            "source": "official-us-close",
            "dataset": "GlobalDailyClose",
            "product": product,
            "series": ["SP500", "NASDAQCOM", "VIX"],
            "source_urls": {
                "SP500": market_sources.FRED_GRAPH_CSV_URL,
                "NASDAQCOM": market_sources.FRED_GRAPH_CSV_URL,
                "VIX": market_sources.CBOE_VIX_HISTORY_URL,
            },
            "requested_start": start_date.isoformat(),
            "requested_end": end_date.isoformat(),
            "data_start": min(dates),
            "data_end": max(dates),
            "fetched_at": fetched_at,
            "record_count": len(rows),
            "sessions": ["us_cash_close"],
            "data_path": str(data_path),
            "sha256": digest,
            "immutable": True,
            "read_only": True,
            "operational_availability_before_taiwan_open": "UNKNOWN",
            "order_effect": "none",
            "paper_effect": "none",
            "live_effect": "none",
        }
        manifest_bytes = (
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
        ).encode("utf-8")
        manifest_temporary_path = target_root / f".{snapshot_name}.manifest.json.tmp"
        manifest_temporary_path.write_bytes(manifest_bytes)
        manifest_temporary_path.replace(manifest_path)
        manifest_hash = hashlib.sha256(manifest_bytes).hexdigest()
        existing_snapshots: list[dict[str, Any]] = []
        if index_path.is_file():
            try:
                existing_index = json.loads(index_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise CliError(
                    4,
                    "snapshot_index_invalid",
                    "Official US close Snapshot Index is invalid",
                ) from exc
            if (
                not isinstance(existing_index, dict)
                or existing_index.get("source") != "official-us-close"
                or existing_index.get("dataset") != "GlobalDailyClose"
                or existing_index.get("product") != product
                or not isinstance(existing_index.get("snapshots"), list)
            ):
                raise CliError(
                    4,
                    "snapshot_index_invalid",
                    "Official US close Snapshot Index identity is inconsistent",
                )
            existing_snapshots = list(existing_index["snapshots"])
        index = {
            "schema_version": "1",
            "source": "official-us-close",
            "dataset": "GlobalDailyClose",
            "product": product,
            "updated_at": fetched_at,
            "snapshots": [
                *existing_snapshots,
                {
                    "snapshot_id": run_id,
                    "requested_start": start_date.isoformat(),
                    "requested_end": end_date.isoformat(),
                    "data_start": min(dates),
                    "data_end": max(dates),
                    "fetched_at": fetched_at,
                    "manifest_path": str(manifest_path),
                    "manifest_sha256": manifest_hash,
                    "data_path": str(data_path),
                    "data_sha256": digest,
                },
            ],
        }
        index_bytes = (
            json.dumps(index, ensure_ascii=False, indent=2) + "\n"
        ).encode("utf-8")
        index_temporary_path = target_root / f".latest-index.{run_id}.json.tmp"
        index_temporary_path.write_bytes(index_bytes)
        index_temporary_path.replace(index_path)
        index_hash = hashlib.sha256(index_bytes).hexdigest()
        evidence.extend(
            [
                {"type": "dataset", "path": str(data_path), "sha256": digest},
                {"type": "manifest", "path": str(manifest_path), "sha256": manifest_hash},
                {
                    "type": "snapshot_index",
                    "path": str(index_path),
                    "sha256": index_hash,
                    "mutable_selector_only": True,
                },
            ]
        )
        return make_envelope(
            "data sync",
            run_id=run_id,
            data={
                "source": "official-us-close",
                "dataset": "GlobalDailyClose",
                "product": product,
                "record_count": len(rows),
                "data_start": min(dates),
                "data_end": max(dates),
                "artifact": str(data_path),
                "manifest": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "snapshot_index": str(index_path),
                "snapshot_index_sha256": index_hash,
                "immutable_snapshot": True,
                "sha256": digest,
                "read_only": True,
                "operational_availability_before_taiwan_open": "UNKNOWN",
                "order_effect": "none",
                "paper_effect": "none",
                "live_effect": "none",
            },
            evidence=evidence,
        ), 0
    if args.source == "shioaji" and args.dataset == "futures-kbars":
        requested_session = getattr(args, "session", "day")
        expected_bar_count = 300 if requested_session == "day" else 840
        product = args.product.upper()
        if product not in {"TX", "TMF"}:
            raise CliError(
                2,
                "shioaji_kbars_product_unsupported",
                "Shioaji歷史分鐘K棒研究契約只接受TX或TMF",
            )
        contract_prefix = "TXF" if product == "TX" else "TMF"
        signal_contract = f"{contract_prefix}R1"
        roll_contract = f"{contract_prefix}R2"
        contract_codes = (signal_contract, roll_contract)
        start_date = parse_date(args.start, "開始日期")
        end_date = parse_date(args.end, "結束日期")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "結束日期不可早於開始日期")
        if (end_date - start_date).days > (29 if requested_session == "day" else 28):
            raise CliError(
                2,
                "shioaji_kbars_range_too_large",
                "日盤最多30日；夜盤最多29個起始日期（包含次日05:00）",
            )
        run_id = uuid.uuid4().hex
        target_root = DATA_ROOT / "shioaji" / "FuturesKbars1m"
        if requested_session == "night":
            target_root /= "night"
        target_root /= product
        snapshot_name = f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
        data_path = target_root / f"{snapshot_name}.jsonl"
        index_path = target_root / "latest-index.json"
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "shioaji",
                    "dataset": "FuturesKbars1m",
                    "product": product,
                    "contracts": list(contract_codes),
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "target": str(data_path),
                    "shioaji_secrets": (
                        "可用"
                        if bool(os.environ.get("SHIOAJI_API_KEY"))
                        and bool(os.environ.get("SHIOAJI_SECRET_KEY"))
                        else "不可用"
                    ),
                    "read_only": True,
                    "account_queries": False,
                    "subscribe_trade": False,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        existing_snapshots = load_minute_snapshot_index(index_path, source="shioaji", dataset="FuturesKbars1m", product=product, session=requested_session)
        rows: list[dict[str, Any]] = []
        contract_dates: dict[str, list[str]] = {}
        contract_coverage: dict[str, dict[str, Any]] = {}
        excluded_signal_dates: dict[str, dict[str, Any]] = {}
        verified_timestamp_normalization: str | None = None
        with realtime_market_session() as (api, sdk_version):
            for contract_code in contract_codes:
                contract = resolve_futures_contract(api, product, contract_code)
                output = io.StringIO()
                request_error_type: str | None = None
                try:
                    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                        raw_kbars = api.kbars(
                            contract,
                            start=start_date.isoformat(),
                            end=(end_date + timedelta(days=1) if requested_session == "night" else end_date).isoformat(),
                            timeout=30000,
                        )
                except Exception as exc:
                    if contract_code == signal_contract:
                        raise CliError(
                            6,
                            "shioaji_kbars_request_failed",
                            f"Shioaji {signal_contract} 歷史 K 棒請求失敗",
                            {"contract": contract_code, "exception_type": type(exc).__name__},
                        ) from exc
                    request_error_type = type(exc).__name__
                    aggregates = []
                else:
                    try:
                        aggregates, excluded_dates = aggregate_historical_session_kbars(
                            raw_kbars,
                            session=requested_session,
                            start_date=start_date,
                            end_date=end_date,
                            require_complete=contract_code == signal_contract,
                            allow_partial_complete_days=(
                                start_date != end_date
                            ),
                            required_normalization=(
                                verified_timestamp_normalization
                                if contract_code == roll_contract
                                else None
                            ),
                        )
                    except CliError as exc:
                        if requested_session == "night" and contract_code == roll_contract:
                            # R2 is diagnostic only; unusable R2 bars must not
                            # discard the independently complete R1 session.
                            request_error_type = exc.error_code
                            aggregates, excluded_dates = [], {}
                        else:
                            raise CliError(
                                exc.exit_code,
                                exc.error_code,
                                exc.message,
                                {"contract": contract_code, **exc.details},
                            ) from exc
                if contract_code == signal_contract:
                    excluded_signal_dates.update(excluded_dates)
                    normalizations = {
                        aggregate["timestamp_normalization"]
                        for aggregate in aggregates
                    }
                    if len(normalizations) != 1:
                        raise CliError(
                            4,
                            "historical_day_session_timestamp_mapping_invalid",
                            f"{signal_contract} 歷史日盤時間正規化不一致",
                        )
                    verified_timestamp_normalization = next(iter(normalizations))
                else:
                    aggregates = [
                        aggregate
                        for aggregate in aggregates
                        if aggregate["trading_date"] in contract_dates[signal_contract]
                    ]
                contract_dates[contract_code] = [
                    aggregate["trading_date"] for aggregate in aggregates
                ]
                role = (
                    "signal_source"
                    if contract_code == signal_contract
                    else "roll_observation_only"
                )
                contract_coverage[contract_code] = {
                    "role": role,
                    "signal_eligible": contract_code == signal_contract,
                    ("requires_complete_day" if requested_session == "day" else "requires_complete_session"): contract_code == signal_contract,
                    "request_status": "failed" if request_error_type else "ok",
                    "request_error_type": request_error_type,
                    "dates": {
                        aggregate["trading_date"]: {
                            "status": aggregate["coverage_status"],
                            "expected_bar_count": aggregate["expected_bar_count"],
                            "observed_bar_count": aggregate["bar_count"],
                            "missing_bar_count": aggregate["missing_bar_count"],
                        }
                        for aggregate in aggregates
                    },
                }
                for aggregate in aggregates:
                    rows.extend(
                        {
                            "source": "shioaji",
                            "dataset": "FuturesKbars1m",
                            "product": product,
                            "contract": contract_code,
                            "continuous_contract": True,
                            "research_role": role,
                            "signal_eligible": contract_code == signal_contract,
                            "trading_date": aggregate["trading_date"],
                            "session": requested_session,
                            **bar,
                        }
                        for bar in aggregate["bars"]
                    )

        if not set(contract_dates[roll_contract]).issubset(
            contract_dates[signal_contract]
        ):
            raise CliError(
                4,
                "shioaji_kbars_contract_coverage_mismatch",
                f"{signal_contract} 與 {roll_contract} 的完整交易日不一致",
                {"contract_dates": contract_dates},
            )
        if not rows:
            raise CliError(
                4,
                "shioaji_kbars_data_unavailable",
                "Shioaji 未回傳指定範圍的完整日盤分鐘 K 棒",
            )

        trading_dates = contract_dates[signal_contract]
        for trading_date in trading_dates:
            contract_coverage[roll_contract]["dates"].setdefault(
                trading_date,
                {
                    "status": (
                        "request_failed"
                        if contract_coverage[roll_contract]["request_status"] == "failed"
                        else "no_trades"
                    ),
                    "expected_bar_count": expected_bar_count,
                    "observed_bar_count": 0,
                    "missing_bar_count": expected_bar_count,
                },
            )

        written = write_minute_kbars_snapshot(
            target_root=target_root,
            snapshot_name=snapshot_name,
            run_id=run_id,
            source="shioaji",
            dataset="FuturesKbars1m",
            product=product,
            session=requested_session,
            start_date=start_date,
            end_date=end_date,
            trading_dates=trading_dates,
            rows=rows,
            contract_codes=list(contract_codes),
            contract_coverage=contract_coverage,
            excluded_signal_dates=excluded_signal_dates,
            existing_snapshots=existing_snapshots,
            manifest_extra={"sdk_version": sdk_version},
            evidence=evidence,
        )
        digest, manifest_path, manifest_hash, index_path, index_hash = (written["sha256"], written["manifest_path"], written["manifest_sha256"], written["index_path"], written["index_sha256"])
        return make_envelope(
            "data sync",
            run_id=run_id,
            data={
                "source": "shioaji",
                "dataset": "FuturesKbars1m",
                "product": product,
                "record_count": len(rows),
                "data_start": trading_dates[0],
                "data_end": trading_dates[-1],
                "sessions": [requested_session],
                "contracts": list(contract_codes),
                "contract_coverage": contract_coverage,
                "excluded_signal_dates": excluded_signal_dates,
                "artifact": str(data_path),
                "manifest": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "snapshot_index": str(index_path),
                "snapshot_index_sha256": index_hash,
                "immutable_snapshot": True,
                "sha256": digest,
                "read_only": True,
                "account_queries": False,
                "subscribe_trade": False,
                "order_effect": "none",
                "paper_effect": "none",
                "live_effect": "none",
            },
            evidence=evidence,
        ), 0
    if args.source == "finmind" and args.dataset == "loan-collateral-breadth":
        if args.product.upper() != "TAIWAN-LOAN-COLLATERAL-BREADTH": raise CliError(2,"loan_collateral_product_invalid","擔保品廣度只接受TAIWAN-LOAN-COLLATERAL-BREADTH")
        start_date=parse_date(args.start,"開始日期"); end_date=parse_date(args.end,"結束日期")
        if end_date<start_date or (end_date-start_date).days>62: raise CliError(2,"loan_collateral_range_invalid","擔保品廣度每批最多63個日曆日")
        dates=taiwan_research_request_dates(start_date,end_date); run_id=uuid.uuid4().hex
        if args.dry_run: return make_envelope("data sync",run_id=run_id,data={"dry_run":True,"dataset":"TaiwanStockLoanCollateralBalance","product":"TAIWAN-LOAN-COLLATERAL-BREADTH","trading_date_count":len(dates),"research_only":True,"qualification_eligible":False},evidence=evidence),0
        token=os.environ.get("FINMIND_TOKEN")
        if not token: raise CliError(3,"secret_unavailable","FINMIND_TOKEN不可用")
        previous=None; summaries=[]; missing=[]
        for day in dates:
            try: raw=request_finmind_loan_collateral_all(token,day)
            except CliError as exc:
                if exc.error_code=="empty_dataset": missing.append(day.isoformat()); previous=None; continue
                raise
            totals={}
            for row in raw:
                if str(row.get("date"))!=day.isoformat(): raise CliError(4,"loan_collateral_date_mismatch","擔保品資料日期混入")
                stock=str(row.get("stock_id","")).strip()
                if not re.fullmatch(r"[1-9][0-9]{3}",stock): continue
                values=[numeric(row.get(field)) for field in LOAN_COLLATERAL_COMPONENTS]
                if any(value is None or not math.isfinite(value) or value<0 for value in values): raise CliError(4,"loan_collateral_value_invalid","擔保品餘額欄位無效")
                totals[stock]=sum(values)
            if previous is not None:
                common=set(previous)&set(totals)
                if len(common)<100: missing.append(day.isoformat())
                else: summaries.append({"date":day.isoformat(),"common_stock_count":len(common),"deleveraging_stock_count":sum(totals[s]<previous[s] for s in common),"deleveraging_breadth":sum(totals[s]<previous[s] for s in common)/len(common),"observation_status":"complete","decision_usable_from":"next_trading_day_only"})
            previous=totals
        if not summaries: raise CliError(4,"loan_collateral_summary_unavailable","本批沒有可用擔保品廣度摘要")
        contract={"components":list(LOAN_COLLATERAL_COMPONENTS),"universe":"numeric_four_digit_common_stock","metric":"daily_deleveraging_breadth","immutable":True,"read_only":True,"qualification_eligible":False,"account_queries":False,"order_effect":"none","paper_effect":"none","live_effect":"none"}
        try: stored=historical_store.HistoricalStore(historical_store.database_path(DATA_ROOT)).ingest_loan_collateral_summaries(batch_id=run_id,source="finmind",dataset="TaiwanStockLoanCollateralBalance",product="TAIWAN-LOAN-COLLATERAL-BREADTH",requested_start=start_date,requested_end=end_date,fetched_at=now_iso(),rows=summaries,safety_contract=contract)
        except historical_store.HistoricalStoreError as exc: raise CliError(4,"loan_collateral_store_invalid",str(exc)) from exc
        return make_envelope("data sync",run_id=run_id,data={"dataset":"TaiwanStockLoanCollateralBalance","product":"TAIWAN-LOAN-COLLATERAL-BREADTH","record_count":stored.record_count,"data_start":stored.data_start,"data_end":stored.data_end,"missing_dates":missing,"artifact":str(stored.database_path),"storage_format":"duckdb","sha256":stored.data_sha256,"research_only":True,"qualification_eligible":False},evidence=evidence),0
    if args.source == "finmind" and args.dataset == "loan-collateral-all-probe":
        if args.product.upper() != "TAIWAN-LOAN-COLLATERAL-PROBE": raise CliError(2,"loan_collateral_product_invalid","擔保品探針只接受TAIWAN-LOAN-COLLATERAL-PROBE")
        start_date=parse_date(args.start,"開始日期"); end_date=parse_date(args.end,"結束日期")
        if start_date != end_date: raise CliError(2,"loan_collateral_probe_range_invalid","擔保品探針每次只接受一個日期")
        run_id=uuid.uuid4().hex
        if args.dry_run: return make_envelope("data sync",run_id=run_id,data={"dry_run":True,"dataset":"TaiwanStockLoanCollateralBalance","product":"TAIWAN-LOAN-COLLATERAL-PROBE","date":start_date.isoformat(),"request_scope":"all_market_without_stock_id","research_only":True,"qualification_eligible":False},evidence=evidence),0
        token=os.environ.get("FINMIND_TOKEN")
        if not token: raise CliError(3,"secret_unavailable","FINMIND_TOKEN不可用")
        raw=request_finmind_loan_collateral_all(token,start_date)
        if any(str(row.get("date")) != start_date.isoformat() for row in raw): raise CliError(4,"loan_collateral_date_mismatch","擔保品資料日期混入")
        if not all(str(row.get("stock_id","")).strip() for row in raw): raise CliError(4,"loan_collateral_stock_id_missing","擔保品資料缺少股票代碼")
        data=persist_immutable_snapshot(run_id=run_id,source="finmind",dataset="TaiwanStockLoanCollateralBalance",product="TAIWAN-LOAN-COLLATERAL-PROBE",start_date=start_date,end_date=end_date,rows=raw,evidence=evidence,manifest_extra={"request_scope":"all_market_without_stock_id","schema_unverified_probe":True,"decision_usable_from":"next_trading_day_only","research_only":True,"qualification_eligible":False})
        data.update({"field_names":sorted(raw[0]),"unique_stock_count":len({str(row["stock_id"]) for row in raw}),"research_only":True,"qualification_eligible":False})
        return make_envelope("data sync",run_id=run_id,data=data,evidence=evidence),0
    if args.source == "finmind" and args.dataset == "futures-tick-time-burst":
        if args.product.upper() != "TX-TICK-TIME-BURST": raise CliError(2, "futures_tick_product_invalid", "Tick時間擠壓只接受TX-TICK-TIME-BURST")
        start_date = parse_date(args.start, "開始日期"); end_date = parse_date(args.end, "結束日期")
        if end_date < start_date or (end_date-start_date).days > 62: raise CliError(2, "futures_tick_range_invalid", "Tick時間擠壓每批最多63個日曆日")
        dates = taiwan_research_request_dates(start_date, end_date); run_id = uuid.uuid4().hex
        if args.dry_run: return make_envelope("data sync", run_id=run_id, data={"dry_run": True, "dataset": "TaiwanFuturesTick", "product": "TX-TICK-TIME-BURST", "trading_date_count": len(dates), "research_only": True, "qualification_eligible": False}, evidence=evidence), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token: raise CliError(3, "secret_unavailable", "FINMIND_TOKEN不可用")
        summaries=[]; missing=[]
        for day in dates:
            try: summaries.append(summarize_tick_time_burst(request_finmind_futures_tick(token, "TX", day), day))
            except CliError as exc:
                if exc.error_code in {"empty_dataset", "futures_tick_day_session_empty", "futures_tick_early_session_empty", "futures_tick_expiry_safe_contract_unavailable"}: missing.append(day.isoformat()); continue
                raise
        if not summaries: raise CliError(4, "futures_tick_data_unavailable", "本批沒有可用Tick時間擠壓摘要")
        contract={"request_scope":"selected_near_month_tick_time_burst", "contract_rule":"verified_expiry_safe_more_than_3_trading_days", "session":"08:45_to_13:44:59", "burst_metric":"max_one_minute_tick_count_divided_by_early_tick_count", "tick_volume_basis":"double_sided_not_used", "immutable":True,"read_only":True,"qualification_eligible":False,"account_queries":False,"order_effect":"none","paper_effect":"none","live_effect":"none"}
        try: stored=historical_store.HistoricalStore(historical_store.database_path(DATA_ROOT)).ingest_tick_time_burst(batch_id=run_id, source="finmind", dataset="TaiwanFuturesTickTimeBurst", product="TX-TICK-TIME-BURST", requested_start=start_date, requested_end=end_date, fetched_at=now_iso(), rows=summaries, safety_contract=contract)
        except historical_store.HistoricalStoreError as exc: raise CliError(4, "futures_tick_store_invalid", str(exc)) from exc
        return make_envelope("data sync", run_id=run_id, data={"dataset":"TaiwanFuturesTickTimeBurst","product":"TX-TICK-TIME-BURST","record_count":stored.record_count,"data_start":stored.data_start,"data_end":stored.data_end,"missing_dates":missing,"artifact":str(stored.database_path),"storage_format":"duckdb","sha256":stored.data_sha256,"research_only":True,"qualification_eligible":False,"order_effect":"none"}, evidence=evidence),0
    if args.source == "finmind" and args.dataset == "futures-tick-early-probe":
        if args.product.upper() != "TX-TICK-EARLY-PROBE":
            raise CliError(2, "futures_tick_product_invalid", "Tick探針只接受TX-TICK-EARLY-PROBE")
        start_date = parse_date(args.start, "開始日期"); end_date = parse_date(args.end, "結束日期")
        if start_date != end_date:
            raise CliError(2, "futures_tick_probe_range_invalid", "Tick探針每次只接受一個日期")
        run_id = uuid.uuid4().hex
        if args.dry_run:
            return make_envelope("data sync", run_id=run_id, data={"dry_run": True, "source": "finmind", "dataset": "TaiwanFuturesTick", "product": "TX-TICK-EARLY-PROBE", "date": start_date.isoformat(), "session": "08:45_to_09:15", "research_only": True, "qualification_eligible": False, "order_effect": "none"}, evidence=evidence), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token: raise CliError(3, "secret_unavailable", "FINMIND_TOKEN不可用")
        raw_rows = request_finmind_futures_tick(token, "TX", start_date)
        rows=[]
        for row in raw_rows:
            if FUTURES_TICK_EXPECTED_FIELDS - set(row) or str(row.get("futures_id")) != "TX":
                raise CliError(4, "futures_tick_schema_invalid", "Tick欄位或商品不符")
            try:
                timestamp = datetime.fromisoformat(str(row["date"])); price=float(row["price"]); volume=float(row["volume"])
            except (ValueError, TypeError):
                raise CliError(4, "futures_tick_value_invalid", "Tick時間或數值無效")
            if timestamp.date() != start_date or not (time(8,45) <= timestamp.time() < time(9,15)):
                continue
            if not re.fullmatch(r"\d{6}", str(row["contract_date"])):
                continue
            if not math.isfinite(price) or price <= 0 or not math.isfinite(volume) or volume <= 0 or not volume.is_integer():
                raise CliError(4, "futures_tick_value_invalid", "Tick價格、數量或契約無效", {"contract_date": str(row.get("contract_date")), "price": row.get("price"), "volume": row.get("volume")})
            rows.append({"date": timestamp.isoformat(sep=" "), "futures_id": "TX", "contract_date": str(row["contract_date"]), "price": price, "volume": int(volume)})
        if not rows: raise CliError(4, "futures_tick_early_session_empty", "早盤30分鐘沒有可用TX Tick")
        selected_contract = select_expiry_safe_tick_contract({str(row["contract_date"]) for row in rows}, start_date)
        rows = [row for row in rows if row["contract_date"] == selected_contract]
        rows.sort(key=lambda item: (item["date"], item["price"], item["volume"]))
        data = persist_immutable_snapshot(run_id=run_id, source="finmind", dataset="TaiwanFuturesTick", product="TX-TICK-EARLY-PROBE", start_date=start_date, end_date=end_date, rows=rows, evidence=evidence, manifest_extra={"futures_id": "TX", "session": "08:45_to_09:15", "tick_volume_basis": "double_sided", "directional_information": "none", "research_only": True, "qualification_eligible": False})
        data.update({"tick_count": len(rows), "selected_contract": selected_contract, "first_timestamp": rows[0]["date"], "last_timestamp": rows[-1]["date"], "tick_volume_basis": "double_sided", "directional_information": "none", "research_only": True, "qualification_eligible": False})
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if args.source == "finmind" and args.dataset == "tx-txo-dealer-volume":
        product = args.product.upper()
        if product != "TX-TXO-DEALER-VOLUME":
            raise CliError(2, "dealer_volume_product_invalid", "券商成交量契約只接受TX-TXO-DEALER-VOLUME")
        start_date = parse_date(args.start, "開始日期")
        end_date = parse_date(args.end, "結束日期")
        if end_date < start_date or (end_date - start_date).days > 366:
            raise CliError(2, "dealer_volume_range_invalid", "券商成交量每批必須是正向且不超過367個日曆日")
        request_dates = taiwan_research_request_dates(start_date, end_date)
        run_id = uuid.uuid4().hex
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "finmind",
                    "datasets": ["TaiwanFuturesDealerTradingVolumeDaily", "TaiwanOptionDealerTradingVolumeDaily"],
                    "product": product,
                    "requested_start": start_date.isoformat(),
                    "requested_end": end_date.isoformat(),
                    "trading_date_count": len(request_dates),
                    "directional_information": "none",
                    "research_only": True,
                    "qualification_eligible": False,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token:
            raise CliError(3, "secret_unavailable", "FINMIND_TOKEN不可用")
        futures_rows = request_finmind_dealer_trading_volume(
            token,
            dataset="TaiwanFuturesDealerTradingVolumeDaily",
            product_id="TX",
            start_date=start_date, end_date=end_date,
            expected_fields=FUTURES_DEALER_VOLUME_EXPECTED_FIELDS,
        )
        option_rows = request_finmind_dealer_trading_volume(
            token,
            dataset="TaiwanOptionDealerTradingVolumeDaily",
            product_id="TXO",
            start_date=start_date, end_date=end_date,
            expected_fields=OPTION_DEALER_VOLUME_EXPECTED_FIELDS,
        )
        futures_by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
        options_by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in futures_rows:
            futures_by_date[str(row.get("date"))].append(row)
        for row in option_rows:
            options_by_date[str(row.get("date"))].append(row)
        rows: list[dict[str, Any]] = []
        missing_provider_dates: list[str] = []
        for trading_date in request_dates:
            day_text = trading_date.isoformat()
            if not futures_by_date.get(day_text) or not options_by_date.get(day_text):
                missing_provider_dates.append(day_text)
                continue
            rows.extend(normalize_finmind_dealer_volume_rows(futures_by_date[day_text], trading_date=trading_date, instrument_type="futures", instrument_id="TX"))
            rows.extend(normalize_finmind_dealer_volume_rows(options_by_date[day_text], trading_date=trading_date, instrument_type="options", instrument_id="TXO"))
        if not rows:
            raise CliError(4, "dealer_volume_data_unavailable", "沒有完整的TX與TXO券商成交量配對日期")
        safety_contract = {
            "request_scope": "paired_tx_txo_dealer_volume_range", "signal_session": "day_only",
            "metric": "dealer_volume_hhi", "directional_information": "none",
            "decision_usable_from": "next_trading_day_only", "immutable": True, "read_only": True,
            "research_only": True, "qualification_eligible": False, "account_queries": False,
            "order_effect": "none", "paper_effect": "none", "live_effect": "none",
            "missing_provider_dates": missing_provider_dates,
        }
        path = historical_store.database_path(DATA_ROOT)
        try:
            stored = historical_store.HistoricalStore(path).ingest_dealer_volume(
                batch_id=run_id, source="finmind", dataset="TaiwanDealerTradingVolumePair", product=product,
                requested_start=start_date, requested_end=end_date, fetched_at=now_iso(), rows=rows, safety_contract=safety_contract)
        except historical_store.HistoricalStoreError as exc:
            raise CliError(4, "dealer_volume_store_invalid", str(exc)) from exc
        latest_rows = [row for row in rows if row["date"] == stored.data_end]
        data = {"source": "finmind", "dataset": "TaiwanDealerTradingVolumePair", "product": product,
                "requested_start": stored.requested_start, "requested_end": stored.requested_end,
                "data_start": stored.data_start, "data_end": stored.data_end, "record_count": stored.record_count,
                "inserted_record_count": stored.inserted_record_count, "sha256": stored.data_sha256,
                "artifact": str(stored.database_path), "storage_format": "duckdb", "trading_date_count": len(request_dates),
                "missing_provider_dates": missing_provider_dates, "day_session": {"TX": dealer_volume_summary(latest_rows, "TX"), "TXO": dealer_volume_summary(latest_rows, "TXO")},
                "directional_information": "none", "research_only": True, "qualification_eligible": False,
                "order_effect": "none", "paper_effect": "none", "live_effect": "none"}
        evidence.append({"type": "research_database_batch", "path": str(stored.database_path), "batch_id": run_id, "sha256": stored.data_sha256, "qualification_eligible": False})
        return make_envelope("data sync", run_id=run_id, data=data, evidence=evidence), 0
    if args.source == "finmind" and args.dataset == "securities-lending-all":
        product = args.product.upper()
        if product != "TAIWAN-SECURITIES-LENDING-ALL":
            raise CliError(
                2,
                "securities_lending_product_invalid",
                "FinMind securities-lending-all只接受TAIWAN-SECURITIES-LENDING-ALL",
            )
        start_date = parse_date(args.start, "開始日期")
        end_date = parse_date(args.end, "結束日期")
        if end_date < start_date or (end_date - start_date).days > 366:
            raise CliError(2, "securities_lending_date_range_invalid", "借券成交每批必須是正向且不超過367個日曆日")
        request_dates = taiwan_research_request_dates(start_date, end_date)
        run_id = uuid.uuid4().hex
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "finmind",
                    "dataset": "TaiwanStockSecuritiesLending",
                    "product": product,
                    "requested_start": start_date.isoformat(),
                    "requested_end": end_date.isoformat(),
                    "trading_date_count": len(request_dates),
                    "request_scope": "trading_dates_all_securities_lending_transactions",
                    "finmind_token": "可用" if bool(os.environ.get("FINMIND_TOKEN")) else "不可用",
                    "research_only": True,
                    "qualification_eligible": False,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token:
            raise CliError(3, "secret_unavailable", "FINMIND_TOKEN不可用")
        rows: list[dict[str, Any]] = []
        missing_provider_dates: list[str] = []
        for trading_date in request_dates:
            try:
                raw_rows = request_finmind_securities_lending_all(token, trading_date)
            except CliError as exc:
                if exc.error_code != "empty_dataset":
                    raise
                missing_provider_dates.append(trading_date.isoformat())
                continue
            rows.extend(normalize_finmind_securities_lending_rows(raw_rows, trading_date=trading_date))
        safety_contract = {
            "request_scope": "trading_dates_all_securities_lending_transactions",
            "stock_id_pattern": "^[1-9][0-9]{3}$",
            "per_stock_fee_aggregation": "volume_weighted_mean",
            "daily_market_fee_aggregation": "cross_sectional_median",
            "transaction_type_filter": "none",
            "provider_update_time": "Monday_to_Friday_15_00_actual_API_data_controls",
            "decision_usable_from": "next_trading_day_only",
            "duplicates_may_be_distinct_transactions": True,
            "missing_provider_dates": missing_provider_dates,
            "immutable": True,
            "read_only": True,
            "research_only": True,
            "qualification_eligible": False,
            "account_queries": False,
            "order_effect": "none",
            "paper_effect": "none",
            "live_effect": "none",
        }
        path = historical_store.database_path(DATA_ROOT)
        store = historical_store.HistoricalStore(path)
        try:
            stored = store.ingest_securities_lending(
                batch_id=run_id,
                source="finmind",
                dataset="TaiwanStockSecuritiesLending",
                product=product,
                requested_start=start_date,
                requested_end=end_date,
                fetched_at=now_iso(),
                rows=rows,
                safety_contract=safety_contract,
            )
        except historical_store.HistoricalStoreError as exc:
            raise CliError(4, "securities_lending_store_invalid", str(exc)) from exc
        fee_rates = [float(row["fee_rate"]) for row in rows]
        data = {
            "source": "finmind",
            "dataset": "TaiwanStockSecuritiesLending",
            "product": product,
            "requested_start": stored.requested_start,
            "requested_end": stored.requested_end,
            "data_start": stored.data_start,
            "data_end": stored.data_end,
            "trading_date_count": len(request_dates),
            "observed_trading_date_count": len(request_dates) - len(missing_provider_dates),
            "missing_provider_dates": missing_provider_dates,
            "record_count": stored.record_count,
            "inserted_record_count": stored.inserted_record_count,
            "sha256": stored.data_sha256,
            "artifact": str(stored.database_path),
            "storage_format": "duckdb",
            "request_scope": safety_contract["request_scope"],
            "unique_stock_count": len({str(row["stock_id"]) for row in rows}),
            "transaction_types": sorted({str(row["transaction_type"]) for row in rows}),
            "fee_rate_min": min(fee_rates) if fee_rates else None,
            "fee_rate_max": max(fee_rates) if fee_rates else None,
            "research_only": True,
            "qualification_eligible": False,
            "account_queries": False,
            "order_effect": "none",
            "paper_effect": "none",
            "live_effect": "none",
        }
        evidence.append(
            {
                "type": "research_database_batch",
                "path": str(stored.database_path),
                "batch_id": run_id,
                "sha256": stored.data_sha256,
                "qualification_eligible": False,
            }
        )
        return make_envelope(
            "data sync",
            run_id=run_id,
            data=data,
            evidence=evidence,
        ), 0
    if args.source == "finmind" and args.dataset == "margin-maintenance-all":
        product = args.product.upper()
        if product != "TAIWAN-MARGIN-MAINTENANCE-ALL":
            raise CliError(
                2,
                "margin_maintenance_product_invalid",
                "FinMind margin-maintenance-all只接受TAIWAN-MARGIN-MAINTENANCE-ALL",
            )
        start_date = parse_date(args.start, "開始日期")
        end_date = parse_date(args.end, "結束日期")
        if end_date < start_date or (end_date - start_date).days > 366:
            raise CliError(2, "margin_maintenance_date_range_invalid", "融資維持率每批必須是正向且不超過367個日曆日")
        request_dates = taiwan_research_request_dates(start_date, end_date)
        run_id = uuid.uuid4().hex
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "finmind",
                    "dataset": "TaiwanStockMarginMaintenance",
                    "product": product,
                    "requested_start": start_date.isoformat(),
                    "requested_end": end_date.isoformat(),
                    "trading_date_count": len(request_dates),
                    "request_scope": "trading_dates_all_available_margin_securities",
                    "finmind_token": "可用" if bool(os.environ.get("FINMIND_TOKEN")) else "不可用",
                    "research_only": True,
                    "qualification_eligible": False,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token:
            raise CliError(3, "secret_unavailable", "FINMIND_TOKEN不可用")
        rows: list[dict[str, Any]] = []
        missing_provider_dates: list[str] = []
        for trading_date in request_dates:
            try:
                raw_rows = request_finmind_margin_maintenance_all(token, trading_date)
            except CliError as exc:
                if exc.error_code != "empty_dataset":
                    raise
                missing_provider_dates.append(trading_date.isoformat())
                continue
            rows.extend(
                normalize_finmind_margin_maintenance_rows(
                    raw_rows,
                    trading_date=trading_date,
                )
            )
        safety_contract = {
            "request_scope": "trading_dates_all_available_margin_securities",
            "stock_id_pattern": "^[1-9][0-9]{3}$",
            "stress_threshold_percent": 130.0,
            "provider_update_time": "Monday_to_Saturday_22_30_actual_API_data_controls",
            "decision_usable_from": "next_trading_day_only",
            "universe": "positive_margin_balance_and_traded_TWSE_TPEx_mixed_instruments",
            "historical_market_membership": "unavailable",
            "immutable": True,
            "read_only": True,
            "research_only": True,
            "qualification_eligible": False,
            "account_queries": False,
            "order_effect": "none",
            "paper_effect": "none",
            "live_effect": "none",
            "missing_provider_dates": missing_provider_dates,
        }
        path = historical_store.database_path(DATA_ROOT)
        store = historical_store.HistoricalStore(path)
        try:
            stored = store.ingest_margin_maintenance(
                batch_id=run_id,
                source="finmind",
                dataset="TaiwanStockMarginMaintenance",
                product=product,
                requested_start=start_date,
                requested_end=end_date,
                fetched_at=now_iso(),
                rows=rows,
                safety_contract=safety_contract,
            )
        except historical_store.HistoricalStoreError as exc:
            raise CliError(4, "margin_maintenance_store_invalid", str(exc)) from exc
        data = {
            "source": "finmind",
            "dataset": "TaiwanStockMarginMaintenance",
            "product": product,
            "requested_start": stored.requested_start,
            "requested_end": stored.requested_end,
            "data_start": stored.data_start,
            "data_end": stored.data_end,
            "trading_date_count": len(request_dates),
            "observed_trading_date_count": len(request_dates) - len(missing_provider_dates),
            "missing_provider_dates": missing_provider_dates,
            "record_count": stored.record_count,
            "inserted_record_count": stored.inserted_record_count,
            "sha256": stored.data_sha256,
            "artifact": str(stored.database_path),
            "storage_format": "duckdb",
            "request_scope": safety_contract["request_scope"],
            "research_only": True,
            "qualification_eligible": False,
            "account_queries": False,
            "order_effect": "none",
            "paper_effect": "none",
            "live_effect": "none",
        }
        evidence.append(
            {
                "type": "research_database_batch",
                "path": str(stored.database_path),
                "batch_id": run_id,
                "sha256": stored.data_sha256,
                "qualification_eligible": False,
            }
        )
        return make_envelope(
            "data sync",
            run_id=run_id,
            data=data,
            evidence=evidence,
        ), 0

    if args.source == "finmind" and args.dataset == "option-daily":
        product = args.product.upper()
        if product != "TXO-OPTION-DAILY":
            raise CliError(
                2,
                "option_daily_product_invalid",
                "FinMind option-daily 只接受 TXO-OPTION-DAILY",
            )
        start_date = parse_date(args.start, "開始日期")
        end_date = parse_date(args.end, "結束日期")
        if end_date < start_date:
            raise CliError(2, "invalid_date_range", "結束日期不可早於開始日期")
        run_id = uuid.uuid4().hex
        if args.dry_run:
            return make_envelope(
                "data sync",
                run_id=run_id,
                data={
                    "dry_run": True,
                    "source": "finmind",
                    "dataset": "TaiwanOptionDaily",
                    "product": product,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "finmind_token": "可用" if bool(os.environ.get("FINMIND_TOKEN")) else "不可用",
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                },
                evidence=evidence,
            ), 0
        token = os.environ.get("FINMIND_TOKEN")
        if not token:
            raise CliError(3, "secret_unavailable", "FINMIND_TOKEN 不可用")
        raw_rows = request_finmind_option_daily(token, "TXO", start_date, end_date)
        rows = normalize_finmind_option_daily_rows(
            raw_rows,
            start_date=start_date,
            end_date=end_date,
        )
        safety_contract = {
                "provider_product": "TXO",
                "sessions": ["position"],
                "contracts": sorted({row["contract_date"] for row in rows}),
                "call_put": sorted({row["call_put"] for row in rows}),
                "immutable": True,
                "read_only": True,
                "account_queries": False,
                "qualification_eligible": False,
                "order_effect": "none",
                "paper_effect": "none",
                "live_effect": "none",
        }
        store = historical_store.HistoricalStore(
            historical_store.database_path(DATA_ROOT)
        )
        try:
            batch = store.ingest_option_daily(
                batch_id=run_id,
                source="finmind",
                dataset="TaiwanOptionDaily",
                product=product,
                requested_start=start_date,
                requested_end=end_date,
                fetched_at=now_iso(),
                rows=rows,
                safety_contract=safety_contract,
            )
        except historical_store.HistoricalStoreError as exc:
            raise CliError(4, "historical_store_invalid", str(exc)) from exc
        except Exception as exc:
            raise CliError(
                4,
                "historical_store_error",
                "DuckDB 研究資料庫寫入失敗",
                {"exception_type": type(exc).__name__},
            ) from exc
        evidence.append(
            {
                "type": "research_database_batch",
                "path": str(batch.database_path),
                "batch_id": batch.batch_id,
                "sha256": batch.data_sha256,
                "batch_immutable": True,
                "database_mutable_container": True,
                "qualification_eligible": False,
            }
        )
        data = {
            "source": "finmind",
            "dataset": "TaiwanOptionDaily",
            "product": product,
            "record_count": batch.record_count,
            "inserted_record_count": batch.inserted_record_count,
            "data_start": batch.data_start,
            "data_end": batch.data_end,
            "artifact": str(batch.database_path),
            "batch_id": batch.batch_id,
            "sha256": batch.data_sha256,
            "storage_format": "duckdb",
            "immutable_batch": True,
            "read_only": True,
            **safety_contract,
        }
        return make_envelope(
            "data sync",
            run_id=run_id,
            data=data,
            evidence=evidence,
        ), 0

    if args.source != "finmind" or args.dataset != "futures-daily":
        raise CliError(3, "capability_unavailable", "目前只支援 FinMind futures-daily")

    product = args.product.upper()
    start_date = parse_date(args.start, "開始日期")
    end_date = parse_date(args.end, "結束日期")
    if end_date < start_date:
        raise CliError(2, "invalid_date_range", "結束日期不可早於開始日期")

    run_id = uuid.uuid4().hex
    target_root = product_root(product)
    snapshot_name = (
        f"{start_date.isoformat()}_{end_date.isoformat()}.{run_id}"
    )
    data_path = target_root / f"{snapshot_name}.jsonl"
    manifest_path = target_root / f"{snapshot_name}.manifest.json"
    index_path = target_root / "latest-index.json"

    if args.dry_run:
        envelope = make_envelope(
            "data sync",
            run_id=run_id,
            data={
                "dry_run": True,
                "source": "finmind",
                "dataset": "TaiwanFuturesDaily",
                "product": product,
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
                "target": str(data_path),
                "finmind_token": "可用" if bool(os.environ.get("FINMIND_TOKEN")) else "不可用",
            },
            evidence=evidence,
        )
        return envelope, 0

    token = os.environ.get("FINMIND_TOKEN")
    if not token:
        raise CliError(3, "secret_unavailable", "FINMIND_TOKEN 不可用")

    rows = request_finmind_futures_daily(token, product, start_date, end_date)
    if not rows:
        raise CliError(
            4,
            "finmind_data_unavailable",
            "FinMind未回傳指定範圍資料，不建立空白Snapshot",
        )
    raw = canonical_rows(rows)
    digest = hashlib.sha256(raw).hexdigest()
    target_root.mkdir(parents=True, exist_ok=True)
    temporary_path = target_root / f".{snapshot_name}.jsonl.tmp"
    temporary_path.write_bytes(raw)
    temporary_path.replace(data_path)

    dates = sorted({str(row.get("date")) for row in rows if row.get("date")})
    sessions = sorted({str(row.get("trading_session")) for row in rows})
    contracts = sorted({str(row.get("contract_date")) for row in rows})
    manifest = {
        "schema_version": "2",
        "snapshot_id": run_id,
        "run_id": run_id,
        "source": "finmind",
        "api_endpoint": FINMIND_API,
        "dataset": "TaiwanFuturesDaily",
        "product": product,
        "requested_start": start_date.isoformat(),
        "requested_end": end_date.isoformat(),
        "data_start": dates[0],
        "data_end": dates[-1],
        "fetched_at": now_iso(),
        "record_count": len(rows),
        "sessions": sessions,
        "contracts": contracts,
        "data_path": str(data_path),
        "sha256": digest,
        "immutable": True,
    }
    manifest_bytes = (
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    ).encode("utf-8")
    manifest_temporary_path = target_root / f".{snapshot_name}.manifest.json.tmp"
    manifest_temporary_path.write_bytes(manifest_bytes)
    manifest_temporary_path.replace(manifest_path)
    manifest_hash = hashlib.sha256(manifest_bytes).hexdigest()

    index: dict[str, Any] = {
        "schema_version": "1",
        "source": "finmind",
        "dataset": "TaiwanFuturesDaily",
        "product": product,
        "updated_at": now_iso(),
        "snapshots": [],
    }
    if index_path.is_file():
        try:
            existing_index = json.loads(index_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(
                4,
                "snapshot_index_invalid",
                "FinMind Snapshot Index格式無效",
            ) from exc
        if (
            not isinstance(existing_index, dict)
            or existing_index.get("product") != product
            or not isinstance(existing_index.get("snapshots"), list)
        ):
            raise CliError(
                4,
                "snapshot_index_invalid",
                "FinMind Snapshot Index識別不一致",
            )
        index["snapshots"] = list(existing_index["snapshots"])
    index["snapshots"].append(
        {
            "snapshot_id": run_id,
            "requested_start": start_date.isoformat(),
            "requested_end": end_date.isoformat(),
            "fetched_at": manifest["fetched_at"],
            "manifest_path": str(manifest_path),
            "manifest_sha256": manifest_hash,
            "data_path": str(data_path),
            "data_sha256": digest,
        }
    )
    index_bytes = (
        json.dumps(index, ensure_ascii=False, indent=2) + "\n"
    ).encode("utf-8")
    index_temporary_path = target_root / f".latest-index.{run_id}.json.tmp"
    index_temporary_path.write_bytes(index_bytes)
    index_temporary_path.replace(index_path)
    index_hash = hashlib.sha256(index_bytes).hexdigest()
    evidence.extend(
        [
            {"type": "dataset", "path": str(data_path), "sha256": digest},
            {
                "type": "manifest",
                "path": str(manifest_path),
                "sha256": manifest_hash,
            },
            {
                "type": "snapshot_index",
                "path": str(index_path),
                "sha256": index_hash,
                "mutable_selector_only": True,
            },
        ]
    )
    envelope = make_envelope(
        "data sync",
        run_id=run_id,
        data={
            "source": "finmind",
            "dataset": "TaiwanFuturesDaily",
            "product": product,
            "record_count": len(rows),
            "data_start": dates[0],
            "data_end": dates[-1],
            "sessions": sessions,
            "contracts": contracts,
            "artifact": str(data_path),
            "manifest": str(manifest_path),
            "manifest_sha256": manifest_hash,
            "snapshot_index": str(index_path),
            "snapshot_index_sha256": index_hash,
            "immutable_snapshot": True,
            "sha256": digest,
        },
        evidence=evidence,
    )
    return envelope, 0


def load_manifests(product: str, *, strict=False) -> list[dict[str, Any]]:
    root = product_root(product)
    indexed_order: dict[str, int] = {}
    index_path = root / "latest-index.json"
    if index_path.is_file():
        try:
            index_value = json.loads(index_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(
                4,
                "snapshot_index_invalid",
                "FinMind Snapshot Index格式無效",
            ) from exc
        snapshots = (
            index_value.get("snapshots")
            if isinstance(index_value, dict)
            else None
        )
        if not isinstance(snapshots, list):
            raise CliError(
                4,
                "snapshot_index_invalid",
                "FinMind Snapshot Index缺少Snapshot順序",
            )
        for index, item in enumerate(snapshots):
            if isinstance(item, dict) and item.get("manifest_path"):
                indexed_order[
                    str(
                        resolve_relocated_artifact_path(
                            root,
                            item["manifest_path"],
                        )
                    )
                ] = index
    manifests: list[dict[str, Any]] = []
    for path in sorted(root.glob("*.manifest.json")):
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            if strict:raise CliError(4,"market_manifest_invalid","Primary market manifest cannot be read") from exc
            continue
        if strict and not isinstance(value,dict):raise CliError(4,"market_manifest_invalid","Primary market manifest must be an object")
        if isinstance(value, dict):
            value["_manifest_path"] = str(path)
            value["_snapshot_order"] = indexed_order.get(
                str(path.resolve())
            )
            manifests.append(value)
    manifests.sort(
        key=lambda item: (
            0 if item.get("_snapshot_order") is None else 1,
            int(item.get("_snapshot_order") or 0),
            str(item.get("fetched_at", "")),
            str(item.get("_manifest_path", "")),
        )
    )
    if not manifests:
        raise CliError(4, "data_unavailable", f"找不到 {product.upper()} 的本地資料")
    return manifests


def command_data_status(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    evidence = validate_context(args.context)
    product = args.product.upper()
    minute_dataset = getattr(args, "dataset", None)
    if minute_dataset is not None:
        if product not in {"TX", "TMF"}:
            raise CliError(2, "minute_status_product_unsupported", "分鐘資料狀態只接受TX或TMF")
        minute_session = getattr(args, "session", None) or "day"
        session_parts = ("night", product) if minute_session == "night" else (product,)
        if minute_dataset == "futures-kbars":
            status = minute_kbars_status(DATA_ROOT.joinpath("shioaji", "FuturesKbars1m", *session_parts), source="shioaji", dataset="FuturesKbars1m", product=product, session=minute_session)
        else:
            status = minute_kbars_status(DATA_ROOT.joinpath("finmind", FINMIND_TICK_KBARS_DATASET, *session_parts), source="finmind", dataset=FINMIND_TICK_KBARS_DATASET, product=product, session=minute_session)
        evidence.append({"type": "snapshot_index", "path": str(Path(status["artifact_root"]) / "latest-index.json"), "mutable_selector_only": True})
        days_old = (datetime.now(TAIPEI).date() - date.fromisoformat(status["data_end"])).days
        return make_envelope("data status", data={**status, "days_old": days_old, "qualification_eligible": minute_dataset == "futures-kbars"}, evidence=evidence, warnings=["最新資料距今天超過五個日曆日，使用前需確認交易日"] if days_old > 5 else []), 0
    if product == "TXO-OPTION-DAILY":
        path = historical_store.database_path(DATA_ROOT)
        store = historical_store.HistoricalStore(path)
        try:
            status = store.option_daily_status(
                dataset="TaiwanOptionDaily",
                product=product,
            )
        except historical_store.HistoricalStoreError as exc:
            raise CliError(4, "data_unavailable", str(exc)) from exc
        latest = date.fromisoformat(status["data_end"])
        days_old = (datetime.now(TAIPEI).date() - latest).days
        warnings = []
        if days_old > 5:
            warnings.append("最新資料距今天超過五個日曆日，使用前需確認交易日")
        evidence.append(
            {
                "type": "research_database",
                "path": str(path),
                "storage_format": "duckdb",
                "qualification_eligible": False,
            }
        )
        return make_envelope(
            "data status",
            data={
                "product": product,
                **status,
                "partition_count": status["batch_count"],
                "days_old": days_old,
                "sessions": ["position"],
                "storage_format": "duckdb",
                "artifact": str(path),
                "qualification_eligible": False,
            },
            evidence=evidence,
            warnings=warnings,
        ), 0
    if product == "TAIWAN-MARGIN-MAINTENANCE-ALL":
        path = historical_store.database_path(DATA_ROOT)
        store = historical_store.HistoricalStore(path)
        try:
            status = store.margin_maintenance_status(
                dataset="TaiwanStockMarginMaintenance",
                product=product,
            )
        except historical_store.HistoricalStoreError as exc:
            raise CliError(4, "data_unavailable", str(exc)) from exc
        latest = date.fromisoformat(status["data_end"])
        days_old = (datetime.now(TAIPEI).date() - latest).days
        warnings = []
        if days_old > 5:
            warnings.append("最新資料距今天超過五個日曆日，使用前需確認交易日")
        evidence.append(
            {
                "type": "research_database",
                "path": str(path),
                "storage_format": "duckdb",
                "qualification_eligible": False,
            }
        )
        return make_envelope(
            "data status",
            data={
                "product": product,
                **status,
                "partition_count": status["batch_count"],
                "days_old": days_old,
                "sessions": [],
                "storage_format": "duckdb",
                "artifact": str(path),
                "qualification_eligible": False,
            },
            evidence=evidence,
            warnings=warnings,
        ), 0
    if product == "TAIWAN-SECURITIES-LENDING-ALL":
        path = historical_store.database_path(DATA_ROOT)
        store = historical_store.HistoricalStore(path)
        try:
            status = store.securities_lending_status(
                dataset="TaiwanStockSecuritiesLending",
                product=product,
            )
        except historical_store.HistoricalStoreError as exc:
            raise CliError(4, "data_unavailable", str(exc)) from exc
        latest = date.fromisoformat(status["data_end"])
        days_old = (datetime.now(TAIPEI).date() - latest).days
        warnings = []
        if days_old > 5:
            warnings.append("最新資料距今天超過五個日曆日，使用前需確認交易日")
        evidence.append(
            {
                "type": "research_database",
                "path": str(path),
                "storage_format": "duckdb",
                "qualification_eligible": False,
            }
        )
        return make_envelope(
            "data status",
            data={
                "product": product,
                **status,
                "partition_count": status["batch_count"],
                "days_old": days_old,
                "sessions": [],
                "storage_format": "duckdb",
                "artifact": str(path),
                "qualification_eligible": False,
            },
            evidence=evidence,
            warnings=warnings,
        ), 0
    if product == "TX-TXO-DEALER-VOLUME":
        path = historical_store.database_path(DATA_ROOT)
        try:
            status = historical_store.HistoricalStore(path).dealer_volume_status(
                dataset="TaiwanDealerTradingVolumePair", product=product
            )
        except historical_store.HistoricalStoreError as exc:
            raise CliError(4, "data_unavailable", str(exc)) from exc
        latest = date.fromisoformat(status["data_end"])
        evidence.append({"type": "research_database", "path": str(path), "storage_format": "duckdb", "qualification_eligible": False})
        return make_envelope("data status", data={"product": product, **status, "partition_count": status["batch_count"],
            "days_old": (datetime.now(TAIPEI).date() - latest).days, "sessions": ["day", "after_hour"],
            "storage_format": "duckdb", "artifact": str(path), "qualification_eligible": False}, evidence=evidence), 0
    manifests = load_manifests(product)
    observed_manifests = [
        item
        for item in manifests
        if item.get("data_start") is not None and item.get("data_end") is not None
    ]
    if not observed_manifests:
        raise CliError(4, "data_unavailable", f"找不到 {product} 的有效資料列")
    latest_date = max(str(item["data_end"]) for item in observed_manifests)
    latest = date.fromisoformat(latest_date)
    days_old = (datetime.now(TAIPEI).date() - latest).days
    warnings: list[str] = []
    if days_old > 5:
        warnings.append("最新資料距今天超過五個日曆日，使用前需確認交易日")
    evidence.extend(
        {"type": "manifest", "path": item["_manifest_path"]} for item in manifests
    )
    envelope = make_envelope(
        "data status",
        data={
            "product": product,
            "partition_count": len(manifests),
            "record_count": sum(int(item.get("record_count", 0)) for item in manifests),
            "data_start": min(str(item["data_start"]) for item in observed_manifests),
            "data_end": latest_date,
            "days_old": days_old,
            "sources": sorted({str(item.get("source")) for item in manifests}),
            "sessions": sorted(
                {str(session) for item in manifests for session in item.get("sessions", [])}
            ),
        },
        evidence=evidence,
        warnings=warnings,
    )
    if product in resilient_store.DATASETS and (product_root(product)/"providers/taifex/latest-index.json").is_file():
        try:
            if product in {"TX","TMF"}:primary,_=load_rows(product,include_backup=False)
            else:primary,_=resilient_store.read_index(product_root(product),product)
            rows,backup_refs=resilient_store.overlay(product_root(product),product,primary)
        except market_sources.MarketSourceError as exc:
            raise CliError(exc.exit_code,exc.error_code,exc.message,exc.details) from exc
        if backup_refs:
            latest_date=max(row["date"] for row in rows)
            days_old=(datetime.now(TAIPEI).date()-date.fromisoformat(latest_date)).days
            envelope["data"].update(data_start=min(row["date"] for row in rows),data_end=latest_date,
                days_old=days_old,record_count=len(rows),sources=["finmind","taifex"],
                partition_count=len(manifests)+sum(ref["type"]=="manifest" for ref in backup_refs))
            envelope["evidence"].extend(backup_refs)
            envelope["warnings"]=["最新資料距今天超過五個日曆日，使用前需確認交易日"] if days_old>5 else []
    return envelope, 0


def command_data_migrate(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    """Migrate the one retired TXO JSONL layout into the local research DB."""

    product = args.product.upper()
    if product != "TXO-OPTION-DAILY":
        raise CliError(2, "migration_product_invalid", "目前只支援 TXO-OPTION-DAILY 的本機資料搬家")
    if not args.delete_legacy:
        raise CliError(2, "migration_delete_confirmation_required", "搬家完成後必須刪除舊資料，請加 --delete-legacy")
    legacy_root = Path(args.legacy_root).resolve() if args.legacy_root else product_root(product).resolve()
    if not legacy_root.is_dir() or not legacy_root.is_relative_to(DATA_ROOT.resolve()):
        raise CliError(2, "migration_root_invalid", "舊資料路徑必須位於本機 Market data 目錄內")
    index_path = legacy_root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "migration_source_missing", "找不到舊 TXO latest-index.json")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "migration_source_invalid", "舊 TXO latest-index.json 無法讀取") from exc
    snapshots = index.get("snapshots") if isinstance(index, dict) else None
    if (
        index.get("source") != "finmind"
        or index.get("dataset") != "TaiwanOptionDaily"
        or index.get("product") != product
        or not isinstance(snapshots, list)
        or not snapshots
    ):
        raise CliError(4, "migration_source_invalid", "舊 TXO latest-index 身分不正確")
    store = historical_store.HistoricalStore(historical_store.database_path(DATA_ROOT))
    expected_hashes: dict[tuple[str, str, float, str], str] = {}
    migrated = []
    try:
        for snapshot in snapshots:
            if not isinstance(snapshot, dict):
                raise CliError(4, "migration_source_invalid", "舊 TXO snapshot entry 無效")
            manifest_path = resolve_relocated_artifact_path(legacy_root, snapshot.get("manifest_path", ""))
            data_path = resolve_relocated_artifact_path(legacy_root, snapshot.get("data_path", ""))
            if not manifest_path.is_file() or not data_path.is_file():
                raise CliError(4, "migration_source_missing", "舊 TXO snapshot 檔案缺失")
            if hashlib.sha256(manifest_path.read_bytes()).hexdigest() != snapshot.get("manifest_sha256"):
                raise CliError(4, "migration_integrity_failed", "舊 TXO manifest 雜湊不一致")
            data_hash = hashlib.sha256(data_path.read_bytes()).hexdigest()
            if data_hash != snapshot.get("data_sha256"):
                raise CliError(4, "migration_integrity_failed", "舊 TXO 資料雜湊不一致")
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                rows = [json.loads(line) for line in data_path.read_text(encoding="utf-8").splitlines() if line]
            except (OSError, json.JSONDecodeError) as exc:
                raise CliError(4, "migration_source_invalid", "舊 TXO manifest 或資料不是有效 JSON") from exc
            if (
                manifest.get("source") != "finmind"
                or manifest.get("dataset") != "TaiwanOptionDaily"
                or manifest.get("product") != product
                or manifest.get("provider_product") != "TXO"
                or manifest.get("sessions") != ["position"]
                or manifest.get("immutable") is not True
                or manifest.get("read_only") is not True
                or manifest.get("qualification_eligible") is not False
                or manifest.get("account_queries") is not False
                or manifest.get("order_effect") != "none"
                or manifest.get("paper_effect") != "none"
                or manifest.get("live_effect") != "none"
                or manifest.get("sha256") != data_hash
            ):
                raise CliError(4, "migration_source_invalid", "舊 TXO safety contract 無效")
            requested_start = parse_date(snapshot.get("requested_start"), "舊 TXO requested start")
            requested_end = parse_date(snapshot.get("requested_end"), "舊 TXO requested end")
            if requested_end < requested_start:
                raise CliError(4, "migration_source_invalid", "舊 TXO 日期範圍無效")
            for row in rows:
                key = (str(row["date"]), str(row["contract_date"]), float(row["strike_price"]), str(row["call_put"]))
                row_hash = hashlib.sha256(
                    json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
                ).hexdigest()
                existing = expected_hashes.get(key)
                if existing is not None and existing != row_hash:
                    raise CliError(4, "migration_conflict", "舊 TXO 重疊資料內容不一致")
                expected_hashes[key] = row_hash
            safety_contract = {
                "provider_product": "TXO",
                "sessions": ["position"],
                "contracts": sorted({str(row["contract_date"]) for row in rows}),
                "call_put": sorted({str(row["call_put"]) for row in rows}),
                "immutable": True,
                "read_only": True,
                "account_queries": False,
                "qualification_eligible": False,
                "order_effect": "none",
                "paper_effect": "none",
                "live_effect": "none",
                "source_data_sha256": data_hash,
            }
            batch = store.ingest_option_daily(
                batch_id=str(snapshot.get("snapshot_id") or manifest.get("snapshot_id")),
                source="finmind",
                dataset="TaiwanOptionDaily",
                product=product,
                requested_start=requested_start,
                requested_end=requested_end,
                fetched_at=str(manifest.get("fetched_at") or now_iso()),
                rows=rows,
                safety_contract=safety_contract,
            )
            migrated.append(batch)
        status = store.option_daily_status(dataset="TaiwanOptionDaily", product=product)
        if status["record_count"] != len(expected_hashes):
            raise CliError(4, "migration_parity_failed", "DuckDB 與舊 TXO 資料內容不完全一致")
    except historical_store.HistoricalStoreError as exc:
        raise CliError(4, "migration_failed", str(exc)) from exc
    if not legacy_root.resolve().is_relative_to(DATA_ROOT.resolve()):
        raise CliError(2, "migration_root_invalid", "刪除目標超出 Market data 目錄")
    removed = []
    for path in sorted(legacy_root.iterdir()):
        if path.suffix.lower() in {".jsonl", ".json"} and path.resolve().is_relative_to(legacy_root.resolve()):
            path.unlink()
            removed.append(str(path))
    return make_envelope(
        "data migrate",
        data={
            "source": "finmind",
            "dataset": "TaiwanOptionDaily",
            "product": product,
            "storage_format": "duckdb",
            "artifact": str(store.path),
            "batch_count": len(migrated),
            "record_count": len(expected_hashes),
            "legacy_root": str(legacy_root),
            "removed_legacy_files": len(removed),
            "qualification_eligible": False,
            "order_effect": "none",
            "paper_effect": "none",
            "live_effect": "none",
        },
        evidence=[
            {
                "type": "research_database_migration",
                "path": str(store.path),
                "batch_ids": [batch.batch_id for batch in migrated],
                "record_count": len(expected_hashes),
            }
        ],
    ), 0


def load_rows(product: str, *, include_backup=True, strict_primary=False) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    manifests = load_manifests(product,strict=strict_primary)
    deduplicated: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    evidence: list[dict[str, Any]] = []
    for manifest in manifests:
        manifest_path = Path(str(manifest["_manifest_path"]))
        manifest_hash = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
        evidence.append(
            {
                "type": "manifest",
                "path": str(manifest_path),
                "sha256": manifest_hash,
            }
        )
        data_path = resolve_relocated_artifact_path(
            manifest_path.parent,
            manifest["data_path"],
        )
        if not data_path.is_file():
            if strict_primary:raise CliError(4,"artifact_missing","Primary market snapshot file is missing")
            continue
        actual_hash = hashlib.sha256(data_path.read_bytes()).hexdigest()
        expected_hash = str(manifest.get("sha256"))
        if actual_hash != expected_hash:
            raise CliError(
                4,
                "artifact_hash_mismatch",
                "市場資料雜湊與 Manifest 不一致",
                {"path": str(data_path)},
            )
        evidence.append({"type": "dataset", "path": str(data_path), "sha256": actual_hash})
        for line in data_path.read_text(encoding="utf-8").splitlines():
            if not line:
                continue
            row = json.loads(line)
            key = (
                str(row.get("date")),
                str(row.get("futures_id")),
                str(row.get("contract_date")),
                str(row.get("trading_session")),
            )
            deduplicated[key] = row
    rows = list(deduplicated.values())
    try:
        rows,backup_evidence=resilient_store.overlay(product_root(product),product.upper(),rows) if include_backup else (rows,[])
        evidence.extend(backup_evidence)
    except market_sources.MarketSourceError as exc:
        raise CliError(exc.exit_code,exc.error_code,exc.message,exc.details) from exc
    if not rows:
        raise CliError(4, "data_unavailable", f"找不到 {product.upper()} 的有效資料列")
    return rows, evidence


def choose_front_contract(rows: list[dict[str, Any]]) -> str:
    volume_by_contract: dict[str, float] = defaultdict(float)
    for row in rows:
        volume_by_contract[str(row.get("contract_date"))] += numeric(row.get("volume")) or 0.0
    if not volume_by_contract:
        raise CliError(4, "invalid_dataset", "資料沒有可識別的契約月份")
    return max(volume_by_contract, key=lambda contract: (volume_by_contract[contract], contract))


def percentile(sample: list[float], fraction: float) -> float | None:
    if not sample:
        return None
    ordered = sorted(sample)
    position = (len(ordered) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def contract_month_index(value: str) -> int | None:
    if not OUTRIGHT_CONTRACT_PATTERN.fullmatch(value):
        return None
    year = int(value[:4])
    month = int(value[4:])
    if year < 1900 or month < 1 or month > 12:
        return None
    return year * 12 + month - 1


def third_wednesday(year: int, month: int) -> date:
    first = date(year, month, 1)
    offset = (2 - first.weekday()) % 7
    return first + timedelta(days=offset + 14)


def load_product_spec(product: str) -> tuple[dict[str, Any], Path, str]:
    normalized = product.upper()
    path = PRODUCT_SPEC_PATHS.get(normalized)
    if path is None:
        raise CliError(3, "capability_unavailable", "契約日曆尚未支援指定商品")
    if not path.is_file():
        raise CliError(4, "product_spec_unavailable", f"找不到 {normalized} 版本化契約規格")
    raw = path.read_bytes()
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CliError(4, "product_spec_invalid", f"{normalized} 契約規格不是有效 JSON") from exc
    if (
        not isinstance(value, dict)
        or str(value.get("version")) != "1.0.0"
        or value.get("product") != normalized
        or not isinstance(value.get("product_spec_id"), str)
        or not value["product_spec_id"].startswith("taifex-")
    ):
        raise CliError(4, "product_spec_invalid", f"{normalized} 契約規格 ID 或版本無效")
    return value, path, hashlib.sha256(raw).hexdigest()


def build_curve_observation(
    rows: list[dict[str, Any]],
    trading_date: str,
    session: str,
) -> dict[str, Any]:
    trade_date = parse_date(trading_date, "交易日期")
    trade_month_index = trade_date.year * 12 + trade_date.month - 1
    mapped_session = SESSION_MAP[session]
    excluded = {
        "spread_or_invalid_contract": 0,
        "expired_contract_month": 0,
        "non_positive_volume": 0,
        "invalid_price": 0,
    }
    contracts: list[dict[str, Any]] = []

    for row in rows:
        contract = str(row.get("contract_date", ""))
        month_index = contract_month_index(contract)
        if month_index is None:
            excluded["spread_or_invalid_contract"] += 1
            continue
        if month_index < trade_month_index:
            excluded["expired_contract_month"] += 1
            continue
        volume = numeric(row.get("volume"))
        if volume is None or volume <= 0:
            excluded["non_positive_volume"] += 1
            continue
        settlement = numeric(row.get("settlement_price"))
        close = numeric(row.get("close"))
        if mapped_session == "position" and settlement is not None and settlement > 0:
            price = settlement
            price_field = "settlement_price"
        else:
            price = close
            price_field = "close"
        if price is None or price <= 0:
            excluded["invalid_price"] += 1
            continue
        contracts.append(
            {
                "contract_date": contract,
                "month_index": month_index,
                "price": price,
                "price_field": price_field,
                "close": close,
                "settlement_price": settlement,
                "volume": volume,
                "open_interest": numeric(row.get("open_interest")),
            }
        )

    contracts.sort(key=lambda item: (item["month_index"], item["contract_date"]))
    public_contracts = [
        {key: value for key, value in item.items() if key != "month_index"}
        for item in contracts
    ]
    observation: dict[str, Any] = {
        "date": trading_date,
        "session": session,
        "complete": False,
        "incomplete_reason": None,
        "eligible_contract_count": len(contracts),
        "contracts": public_contracts,
        "excluded_rows": excluded,
        "near_contract": None,
        "next_contract": None,
        "month_gap": None,
        "spread_points": None,
        "price_ratio": None,
        "monthly_slope": None,
    }
    if len(contracts) < 2:
        observation["incomplete_reason"] = "insufficient_eligible_contracts"
        return observation

    near_contract, next_contract = contracts[:2]
    month_gap = int(next_contract["month_index"] - near_contract["month_index"])
    observation["near_contract"] = {
        key: value for key, value in near_contract.items() if key != "month_index"
    }
    observation["next_contract"] = {
        key: value for key, value in next_contract.items() if key != "month_index"
    }
    observation["month_gap"] = month_gap
    if month_gap != 1:
        observation["incomplete_reason"] = "non_adjacent_contract_months"
        return observation

    near_price = float(near_contract["price"])
    next_price = float(next_contract["price"])
    observation["complete"] = True
    observation["spread_points"] = next_price - near_price
    observation["price_ratio"] = next_price / near_price
    observation["monthly_slope"] = (next_price / near_price - 1.0) / month_gap
    return observation


def command_summary(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    evidence = validate_context(args.context)
    product = args.product.upper()
    rows, data_evidence = load_rows(product)
    evidence.extend(data_evidence)
    session_evidence_used = False
    session_evidence_value = getattr(args, "session_evidence", None)
    if session_evidence_value:
        session_artifact, session_path, session_hash = load_session_evidence_artifact(
            session_evidence_value,
            product=product,
        )
        session_date = str(session_artifact["data"]["date"])
        rows = [
            row
            for row in rows
            if not (
                str(row.get("date")) == session_date
                and row.get("trading_session") == "position"
            )
        ]
        rows.append(session_evidence_near_row(session_artifact))
        evidence.append(
            {
                "type": "operational_session_evidence",
                "path": str(session_path),
                "sha256": session_hash,
            }
        )
        session_evidence_used = True
    session = SESSION_MAP[args.session]
    if session != "all":
        rows = [row for row in rows if row.get("trading_session") == session]
    if not rows:
        raise CliError(4, "data_unavailable", "指定交易時段沒有資料")

    source_latest_date = max(str(row.get("date")) for row in rows)
    now_value = current_time()
    requested_session = args.session
    if requested_session in ("day", "night"):
        complete_dates = sorted(
            {
                str(row.get("date"))
                for row in rows
                if session_completed_at(str(row.get("date")), requested_session)
                <= now_value
            }
        )
        if not complete_dates:
            raise CliError(
                4,
                "complete_session_unavailable",
                "指定交易時段尚無已完整收盤的資料",
                {
                    "requested_session": requested_session,
                    "source_latest_date": source_latest_date,
                },
            )
        latest_date = complete_dates[-1]
        completed_at = session_completed_at(latest_date, requested_session)
    else:
        latest_date = source_latest_date
        latest_source_sessions = {
            str(row.get("trading_session"))
            for row in rows
            if str(row.get("date")) == latest_date
        }
        completion_session = (
            "night" if "after_market" in latest_source_sessions else "day"
        )
        completed_at = session_completed_at(latest_date, completion_session)
        if completed_at > now_value:
            raise CliError(
                4,
                "complete_session_unavailable",
                "最新交易日仍含尚未完整收盤的時段；請明確指定day或night",
                {
                    "requested_session": requested_session,
                    "source_latest_date": source_latest_date,
                    "incomplete_session": completion_session,
                },
            )
    latest_rows = [row for row in rows if str(row.get("date")) == latest_date]
    front_contract = choose_front_contract(latest_rows)
    front_rows = [
        row for row in latest_rows if str(row.get("contract_date")) == front_contract
    ]
    session_rows = {
        str(row.get("trading_session")): {
            "open": numeric(row.get("open")),
            "high": numeric(row.get("max")),
            "low": numeric(row.get("min")),
            "close": numeric(row.get("close")),
            "volume": numeric(row.get("volume")),
            "settlement_price": numeric(row.get("settlement_price")),
            "open_interest": numeric(row.get("open_interest")),
        }
        for row in front_rows
    }
    envelope = make_envelope(
        "summary",
        data={
            "product": product,
            "date": latest_date,
            "requested_session": args.session,
            "source_latest_date": source_latest_date,
            "latest_incomplete_session_skipped": latest_date != source_latest_date,
            "session_complete": True,
            "session_completed_at": completed_at.isoformat(),
            "timezone": "Asia/Taipei",
            "front_contract": front_contract,
            "front_contract_selection": "指定日期各契約成交量最大者",
            "sessions": session_rows,
            "operational_session_evidence_used": session_evidence_used,
        },
        evidence=evidence,
    )
    return envelope, 0


def build_front_series(
    rows: list[dict[str, Any]],
    session: str,
) -> list[dict[str, Any]]:
    mapped_session = SESSION_MAP[session]
    filtered = [
        row
        for row in rows
        if mapped_session == "all" or row.get("trading_session") == mapped_session
    ]
    by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in filtered:
        by_date[str(row.get("date"))].append(row)

    series: list[dict[str, Any]] = []
    for trading_date in sorted(by_date):
        date_rows = by_date[trading_date]
        front_contract = choose_front_contract(date_rows)
        contract_rows = [
            row for row in date_rows if str(row.get("contract_date")) == front_contract
        ]
        if mapped_session == "all" and len(contract_rows) > 1:
            preferred = next(
                (
                    row
                    for row in contract_rows
                    if row.get("trading_session") == "position"
                ),
                contract_rows[0],
            )
        else:
            preferred = contract_rows[0]
        close = numeric(preferred.get("close"))
        high = numeric(preferred.get("max"))
        low = numeric(preferred.get("min"))
        if close is None or high is None or low is None or close <= 0:
            continue
        series.append(
            {
                "date": trading_date,
                "contract_date": front_contract,
                "close": close,
                "high": high,
                "low": low,
            }
        )
    return series


def calculate_indicators(
    series: list[dict[str, Any]],
    requested: list[str],
) -> tuple[dict[str, float | None], list[str]]:
    closes = [float(row["close"]) for row in series]
    warnings: list[str] = []
    values: dict[str, float | None] = {}
    daily_returns: list[float | None] = [None]
    for index in range(1, len(closes)):
        daily_returns.append(
            closes[index] / closes[index - 1] - 1
            if closes[index - 1]
            else None
        )
    realized_volatility20: list[float | None] = []
    for index in range(len(closes)):
        window = daily_returns[index - 19 : index + 1]
        if (
            index < 20
            or len(window) != 20
            or any(value is None for value in window)
        ):
            realized_volatility20.append(None)
        else:
            realized_volatility20.append(
                statistics.stdev(
                    value for value in window if value is not None
                )
                * math.sqrt(252)
            )
    prior_reference = [
        value
        for value in realized_volatility20[
            max(0, len(realized_volatility20) - 253) : -1
        ]
        if value is not None
    ]

    for indicator in requested:
        if indicator == "sma20":
            values[indicator] = sum(closes[-20:]) / 20 if len(closes) >= 20 else None
        elif indicator == "sma60":
            values[indicator] = sum(closes[-60:]) / 60 if len(closes) >= 60 else None
        elif indicator == "sma120":
            values[indicator] = (
                sum(closes[-120:]) / 120 if len(closes) >= 120 else None
            )
        elif indicator == "return1":
            values[indicator] = (
                closes[-1] / closes[-2] - 1 if len(closes) >= 2 and closes[-2] else None
            )
        elif indicator == "return60":
            values[indicator] = (
                closes[-1] / closes[-61] - 1
                if len(closes) >= 61 and closes[-61]
                else None
            )
        elif indicator == "volatility20":
            values[indicator] = realized_volatility20[-1]
        elif indicator == "volatility20_p30_252":
            values[indicator] = (
                percentile(prior_reference, 0.30)
                if len(prior_reference) == 252
                else None
            )
        elif indicator == "volatility20_p70_252":
            values[indicator] = (
                percentile(prior_reference, 0.70)
                if len(prior_reference) == 252
                else None
            )
        elif indicator == "atr14":
            true_ranges: list[float] = []
            for index in range(1, len(series)):
                high = float(series[index]["high"])
                low = float(series[index]["low"])
                previous_close = float(series[index - 1]["close"])
                true_ranges.append(
                    max(high - low, abs(high - previous_close), abs(low - previous_close))
                )
            values[indicator] = (
                sum(true_ranges[-14:]) / 14 if len(true_ranges) >= 14 else None
            )
        if values.get(indicator) is None:
            warnings.append(f"{indicator} 的有效資料不足")
    return values, warnings


def command_indicators(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    evidence = validate_context(args.context)
    product = args.product.upper()
    requested = [item.strip().lower() for item in args.indicators.split(",") if item.strip()]
    if not requested:
        raise CliError(2, "invalid_indicators", "至少指定一個指標")
    unsupported = sorted(set(requested) - SUPPORTED_INDICATORS)
    if unsupported:
        raise CliError(
            3,
            "capability_unavailable",
            "包含尚未支援的指標",
            {"unsupported": unsupported, "supported": sorted(SUPPORTED_INDICATORS)},
        )
    rows, data_evidence = load_rows(product)
    evidence.extend(data_evidence)
    session_evidence_used = False
    session_evidence_value = getattr(args, "session_evidence", None)
    if session_evidence_value:
        session_artifact, session_path, session_hash = load_session_evidence_artifact(
            session_evidence_value,
            product=product,
        )
        session_date = str(session_artifact["data"]["date"])
        rows = [
            row
            for row in rows
            if not (
                str(row.get("date")) == session_date
                and row.get("trading_session") == "position"
            )
        ]
        rows.append(session_evidence_near_row(session_artifact))
        evidence.append(
            {
                "type": "operational_session_evidence",
                "path": str(session_path),
                "sha256": session_hash,
            }
        )
        session_evidence_used = True
    series = build_front_series(rows, args.session)
    if not series:
        raise CliError(4, "data_unavailable", "沒有足夠資料建立指標序列")
    values, warnings = calculate_indicators(series, requested)
    envelope = make_envelope(
        "indicators",
        data={
            "product": product,
            "session": args.session,
            "series_method": "每個交易日選擇成交量最大契約",
            "observation_count": len(series),
            "data_start": series[0]["date"],
            "data_end": series[-1]["date"],
            "latest_contract": series[-1]["contract_date"],
            "latest_close": series[-1]["close"],
            "indicators": values,
            "operational_session_evidence_used": session_evidence_used,
        },
        evidence=evidence,
        warnings=warnings,
    )
    return envelope, 0


def curve_quality_warnings(observation: dict[str, Any]) -> list[str]:
    warnings: list[str] = []
    if not observation["complete"]:
        reason = observation["incomplete_reason"]
        if reason == "insufficient_eligible_contracts":
            warnings.append("可用單一契約不足兩個，無法建立完整期限結構")
        elif reason == "non_adjacent_contract_months":
            warnings.append("近月與次近月不相鄰，不產生期限結構斜率")
        return warnings

    near = observation["near_contract"]
    next_contract = observation["next_contract"]
    near_volume = float(near["volume"])
    next_volume = float(next_contract["volume"])
    if near_volume > 0 and next_volume / near_volume < 0.01:
        warnings.append("次近月成交量低於近月的 1%，研究時須納入流動性限制")
    if (near.get("open_interest") or 0) <= 0 or (
        next_contract.get("open_interest") or 0
    ) <= 0:
        warnings.append("近月或次近月未平倉量不是正值")
    return warnings


def command_curve(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    evidence = validate_context(args.context)
    product = args.product.upper()
    rows, data_evidence = load_rows(product)
    evidence.extend(data_evidence)
    mapped_session = SESSION_MAP[args.session]
    session_rows = [
        row for row in rows if row.get("trading_session") == mapped_session
    ]
    if not session_rows:
        raise CliError(4, "data_unavailable", "指定交易時段沒有資料")

    if args.date:
        requested_date = parse_date(args.date, "交易日期").isoformat()
    else:
        requested_date = max(str(row.get("date")) for row in session_rows)
    date_rows = [
        row for row in session_rows if str(row.get("date")) == requested_date
    ]
    if not date_rows:
        raise CliError(4, "data_unavailable", "指定交易日期與時段沒有資料")

    observation = build_curve_observation(date_rows, requested_date, args.session)
    envelope = make_envelope(
        "curve",
        data={
            "product": product,
            "source": "finmind",
            "dataset": "TaiwanFuturesDaily",
            "selection_rule": (
                "排除價差、過期月份、非正成交量與無效價格後，"
                "依契約月份取最接近的兩個相鄰月份"
            ),
            "price_rule": (
                "日盤優先 settlement_price、無效時使用 close；夜盤使用 close"
            ),
            "observation": observation,
        },
        evidence=evidence,
        warnings=curve_quality_warnings(observation),
    )
    return envelope, 0


def command_curve_history(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    evidence = validate_context(args.context)
    product = args.product.upper()
    start_date = parse_date(args.start, "開始日期")
    end_date = parse_date(args.end, "結束日期")
    if end_date < start_date:
        raise CliError(2, "invalid_date_range", "結束日期不可早於開始日期")

    rows, data_evidence = load_rows(product)
    evidence.extend(data_evidence)
    mapped_session = SESSION_MAP[args.session]
    by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        row_date = str(row.get("date"))
        if row.get("trading_session") != mapped_session:
            continue
        try:
            parsed = date.fromisoformat(row_date)
        except ValueError:
            continue
        if start_date <= parsed <= end_date:
            by_date[row_date].append(row)
    if not by_date:
        raise CliError(4, "data_unavailable", "指定期間與交易時段沒有資料")

    observations = [
        build_curve_observation(by_date[trading_date], trading_date, args.session)
        for trading_date in sorted(by_date)
    ]
    complete = [item for item in observations if item["complete"]]
    if not complete:
        raise CliError(4, "curve_unavailable", "指定期間沒有完整相鄰月份曲線")

    slopes = [float(item["monthly_slope"]) for item in complete]
    incomplete_reasons: dict[str, int] = defaultdict(int)
    excluded_rows: dict[str, int] = defaultdict(int)
    low_liquidity_days = 0
    non_positive_open_interest_days = 0
    for observation in observations:
        if not observation["complete"]:
            incomplete_reasons[str(observation["incomplete_reason"])] += 1
        for reason, count in observation["excluded_rows"].items():
            excluded_rows[reason] += int(count)
        if observation["complete"]:
            near = observation["near_contract"]
            next_contract = observation["next_contract"]
            if float(next_contract["volume"]) / float(near["volume"]) < 0.01:
                low_liquidity_days += 1
            if (near.get("open_interest") or 0) <= 0 or (
                next_contract.get("open_interest") or 0
            ) <= 0:
                non_positive_open_interest_days += 1

    warnings: list[str] = []
    coverage_ratio = len(complete) / len(observations)
    if coverage_ratio < 0.90:
        warnings.append("完整相鄰月份曲線覆蓋率低於 90%")
    if low_liquidity_days:
        warnings.append("部分日期次近月成交量低於近月的 1%")
    if non_positive_open_interest_days:
        warnings.append("部分日期近月或次近月未平倉量不是正值")

    envelope = make_envelope(
        "curve-history",
        data={
            "product": product,
            "source": "finmind",
            "dataset": "TaiwanFuturesDaily",
            "session": args.session,
            "requested_start": start_date.isoformat(),
            "requested_end": end_date.isoformat(),
            "data_start": observations[0]["date"],
            "data_end": observations[-1]["date"],
            "trading_day_count": len(observations),
            "complete_curve_days": len(complete),
            "coverage_ratio": coverage_ratio,
            "incomplete_reason_counts": dict(sorted(incomplete_reasons.items())),
            "excluded_row_counts": dict(sorted(excluded_rows.items())),
            "quality_counts": {
                "next_volume_below_one_percent_days": low_liquidity_days,
                "non_positive_open_interest_days": non_positive_open_interest_days,
            },
            "monthly_slope_distribution": {
                "minimum": min(slopes),
                "p10": percentile(slopes, 0.10),
                "p30": percentile(slopes, 0.30),
                "p50": percentile(slopes, 0.50),
                "p70": percentile(slopes, 0.70),
                "p90": percentile(slopes, 0.90),
                "maximum": max(slopes),
            },
            "latest_complete_observation": complete[-1],
            "selection_rule": (
                "排除價差、過期月份、非正成交量與無效價格後，"
                "依契約月份取最接近的兩個相鄰月份"
            ),
            "distribution_usage_warning": (
                "期間分布只供研究描述；Backtest 的決策日分位必須排除當日與未來資料"
            ),
        },
        evidence=evidence,
        warnings=warnings,
    )
    return envelope, 0


def command_contract_calendar(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    evidence = validate_context(args.context)
    product = args.product.upper()
    contract = args.contract
    month_index = contract_month_index(contract)
    if month_index is None:
        raise CliError(2, "contract_invalid", "contract 必須是有效 YYYYMM 月份契約")
    year = int(contract[:4])
    month = int(contract[4:])
    nominal = third_wednesday(year, month)
    spec, spec_path, spec_hash = load_product_spec(product)
    evidence.append(
        {
            "type": "product_spec",
            "path": str(spec_path),
            "sha256": spec_hash,
        }
    )

    rows, data_evidence = load_rows(product)
    evidence.extend(data_evidence)
    trading_dates = sorted(
        {
            parse_date(str(row.get("date")), "資料日期")
            for row in rows
            if row.get("trading_session") == "position"
        }
    )
    if not trading_dates:
        raise CliError(4, "trading_calendar_unavailable", f"找不到 {product} 日盤交易日期")
    trading_date_set = set(trading_dates)
    data_start = trading_dates[0]
    data_end = trading_dates[-1]

    adjusted: date | None = None
    adjustment_status: str
    if nominal > data_end:
        adjustment_status = "future_unverified"
    elif nominal in trading_date_set:
        adjusted = nominal
        adjustment_status = "nominal_trading_day"
    else:
        candidates = [
            trading_day
            for trading_day in trading_dates
            if nominal < trading_day <= nominal + timedelta(days=14)
        ]
        if not candidates:
            raise CliError(
                4,
                "trading_calendar_incomplete",
                "本地交易日期不足以確認假日順延",
            )
        adjusted = candidates[0]
        adjustment_status = "adjusted_to_next_local_trading_day"

    as_of = parse_date(args.as_of, "as-of 日期") if args.as_of else None
    trading_days_to_expiry: int | None = None
    if as_of is not None:
        if as_of < data_start or as_of > data_end:
            raise CliError(
                4,
                "as_of_outside_verified_calendar",
                "as-of 日期超出已驗證本地交易日曆",
            )
        if as_of not in trading_date_set:
            raise CliError(2, "as_of_not_trading_day", f"as-of 必須是 {product} 日盤交易日")
        if adjusted is not None:
            if as_of <= adjusted:
                trading_days_to_expiry = sum(
                    as_of < trading_day <= adjusted
                    for trading_day in trading_dates
                )
            else:
                trading_days_to_expiry = -sum(
                    adjusted < trading_day <= as_of
                    for trading_day in trading_dates
                )

    warnings: list[str] = []
    if adjusted is None:
        warnings.append("最後交易日晚於本地資料截止日，假日順延尚未驗證")
    envelope = make_envelope(
        "contract-calendar",
        data={
            "product": product,
            "contract": contract,
            "product_spec_id": spec["product_spec_id"],
            "product_spec_version": str(spec["version"]),
            "official_source": spec["source"],
            "last_trading_day_rule": spec["last_trading_day_rule"],
            "nominal_last_trading_day": nominal.isoformat(),
            "verified_last_trading_day": (
                adjusted.isoformat() if adjusted is not None else None
            ),
            "adjustment_status": adjustment_status,
            "as_of": as_of.isoformat() if as_of is not None else None,
            "trading_days_to_last_trading_day": trading_days_to_expiry,
            "trading_calendar_data_start": data_start.isoformat(),
            "trading_calendar_data_end": data_end.isoformat(),
            "strategy_decision": None,
        },
        evidence=evidence,
        warnings=warnings,
    )
    return envelope, 0


def historical_bar_time_candidates(value: Any) -> dict[str, datetime]:
    epoch = snapshot_epoch_seconds(value)
    if epoch is None:
        return {"iso_or_datetime": normalize_snapshot_time(value)}
    seconds, _ = epoch
    return {
        "unix_epoch": datetime.fromtimestamp(seconds, tz=TAIPEI),
        "taipei_wall_clock_epoch_repaired": datetime.fromtimestamp(
            seconds,
            tz=UTC,
        ).replace(tzinfo=TAIPEI),
    }


def kbars_dict(value: Any) -> dict[str, list[Any]]:
    try:
        raw = value.dict() if hasattr(value, "dict") else dict(value)
    except Exception as exc:
        raise CliError(4, "session_kbars_invalid", "Shioaji K棒輸出格式無效") from exc
    if not isinstance(raw, dict):
        raise CliError(4, "session_kbars_invalid", "Shioaji K棒輸出必須是物件")
    result: dict[str, list[Any]] = {}
    for field in ("ts", "Open", "High", "Low", "Close", "Volume", "Amount"):
        values = raw.get(field)
        if values is None and field == "ts":
            values = raw.get("datetime")
        try:
            result[field] = list(values)
        except Exception as exc:
            raise CliError(
                4,
                "session_kbars_invalid",
                f"Shioaji K棒缺少{field}",
            ) from exc
    lengths = {len(values) for values in result.values()}
    if len(lengths) != 1:
        raise CliError(4, "session_kbars_invalid", "Shioaji K棒欄位長度不一致")
    return result


def aggregate_complete_day_kbars(
    value: Any,
    *,
    trading_date: date,
    require_complete: bool = True,
    required_normalization: str | None = None,
    maximum_missing_bars: int = 0,
) -> dict[str, Any]:
    if maximum_missing_bars not in {0, 1} or (
        not require_complete and maximum_missing_bars != 0
    ):
        raise ValueError("maximum_missing_bars must be zero or one for complete-day evidence")
    raw = kbars_dict(value)
    expected = [
        datetime.combine(trading_date, time(8, 45), tzinfo=TAIPEI)
        + timedelta(minutes=index)
        for index in range(300)
    ]
    expected_set = set(expected)
    candidate_rows: dict[str, dict[datetime, dict[str, Any]]] = defaultdict(dict)
    adjacent_rows: dict[str, dict[str, bool]] = defaultdict(
        lambda: {"before_window": False, "after_window": False}
    )
    duplicate_modes: set[str] = set()
    for index, source_timestamp in enumerate(raw["ts"]):
        numeric_values = {
            field.lower(): numeric(raw[field][index])
            for field in ("Open", "High", "Low", "Close", "Volume", "Amount")
        }
        if any(
            numeric_values[field] is None or numeric_values[field] <= 0
            for field in ("open", "high", "low", "close")
        ) or numeric_values["volume"] is None or numeric_values["volume"] < 0:
            raise CliError(4, "session_bar_value_invalid", "完整日盤K棒含有無效OHLCV")
        for base_normalization, provider_at in historical_bar_time_candidates(
            source_timestamp
        ).items():
            variants = [(base_normalization, provider_at)]
            bar_end_normalization = f"{base_normalization}_bar_end"
            if require_complete or required_normalization == bar_end_normalization:
                variants.append(
                    (bar_end_normalization, provider_at - timedelta(minutes=1))
                )
            for normalization, observed_at in variants:
                if required_normalization is not None and normalization != required_normalization:
                    continue
                if observed_at == expected[0] - timedelta(minutes=1):
                    adjacent_rows[normalization]["before_window"] = True
                if observed_at == expected[-1] + timedelta(minutes=1):
                    adjacent_rows[normalization]["after_window"] = True
                if not (
                    observed_at.date() == trading_date
                    and time(8, 45) <= observed_at.time() <= time(13, 44)
                ):
                    continue
                if observed_at in candidate_rows[normalization]:
                    duplicate_modes.add(normalization)
                    continue
                candidate_rows[normalization][observed_at] = {
                    "timestamp": observed_at.isoformat(),
                    "open": numeric_values["open"],
                    "high": numeric_values["high"],
                    "low": numeric_values["low"],
                    "close": numeric_values["close"],
                    "volume": numeric_values["volume"],
                    "amount": numeric_values["amount"],
                    "source_timestamp_raw": str(source_timestamp),
                    "timestamp_normalization": normalization,
                }
    valid_modes = []
    for mode, rows in candidate_rows.items():
        if mode in duplicate_modes:
            continue
        observed = set(rows)
        missing_count = len(expected_set - observed)
        if (
            require_complete
            and observed.issubset(expected_set)
            and missing_count <= maximum_missing_bars
            and expected[0] in observed
            and expected[-1] in observed
        ):
            valid_modes.append(mode)
        elif not require_complete and observed and observed.issubset(expected_set):
            valid_modes.append(mode)
    if len(valid_modes) != 1:
        coverage = {
            mode: {
                "bar_count": len(rows),
                "missing_count": len(expected_set - set(rows)),
                "unexpected_count": len(set(rows) - expected_set),
                "duplicate": mode in duplicate_modes,
                "missing_index": (
                    [index for index, item in enumerate(expected) if item not in rows][0]
                    if len(expected_set - set(rows)) == 1
                    else None
                ),
                **adjacent_rows[mode],
            }
            for mode, rows in candidate_rows.items()
        }
        raise CliError(
            4,
            "day_session_timestamp_mapping_invalid",
            "無法唯一驗證Shioaji日盤K棒時間正規化",
            {"candidate_coverage": coverage},
        )
    normalization = valid_modes[0]
    selected = candidate_rows[normalization]
    missing = [item.isoformat() for item in expected if item not in selected]
    unexpected = [
        item.isoformat()
        for item in selected
        if item not in expected_set
    ]
    if require_complete and (
        len(missing) > maximum_missing_bars
        or unexpected
        or expected[0] not in selected
        or expected[-1] not in selected
    ):
        raise CliError(
            4,
            "day_session_incomplete",
            "Shioaji當日日盤一分鐘K棒不完整",
            {
                "expected_bar_count": 300,
                "actual_bar_count": len(selected),
                "missing_count": len(missing),
                "missing_first": missing[:5],
                "unexpected_count": len(unexpected),
            },
        )
    bars = [selected[item] for item in expected if item in selected]
    bars_hash = hashlib.sha256(
        json.dumps(
            bars,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()
    return {
        "bar_count": len(bars),
        "bar_coverage": (
            "complete"
            if require_complete and not missing
            else "bounded_sparse"
            if require_complete
            else "traded_bars"
        ),
        "first_bar_at": bars[0]["timestamp"],
        "last_bar_at": bars[-1]["timestamp"],
        "open": bars[0]["open"],
        "high": max(float(item["high"]) for item in bars),
        "low": min(float(item["low"]) for item in bars),
        "close": bars[-1]["close"],
        "volume": sum(float(item["volume"]) for item in bars),
        "amount": sum(
            float(item["amount"])
            for item in bars
            if item["amount"] is not None
        ),
        "timestamp_normalizations": [normalization],
        "bars_sha256": bars_hash,
        "bars": bars,
    }


def completed_opening_observation(
    value: Any,
    *,
    trading_date: date,
    evaluated_at: datetime,
    required_normalization: str | None = None,
) -> dict[str, Any]:
    """Return only the completed 08:46 bar; later session data is irrelevant."""
    raw = kbars_dict(value)
    expected = datetime.combine(trading_date, time(8, 46), tzinfo=TAIPEI)
    candidates: list[dict[str, Any]] = []
    for index, source_timestamp in enumerate(raw["ts"]):
        for normalization, observed_at in historical_bar_time_candidates(source_timestamp).items():
            if required_normalization is not None and normalization != required_normalization:
                continue
            if observed_at != expected:
                continue
            values = {
                field.lower(): numeric(raw[field][index])
                for field in ("Open", "High", "Low", "Close", "Volume", "Amount")
            }
            if any(values[field] is None or values[field] <= 0 for field in ("open", "high", "low", "close")) or values["volume"] is None or values["volume"] < 0:
                raise CliError(4, "opening_observation_value_invalid", "08:46 開盤觀察含有無效 OHLCV")
            if not (values["high"] >= max(values["open"], values["close"]) and values["low"] <= min(values["open"], values["close"]) and values["high"] >= values["low"]):
                raise CliError(4, "opening_observation_ohlc_invalid", "08:46 開盤觀察 OHLC 關係無效")
            candidates.append(
                {
                    "observed_at": observed_at.isoformat(),
                    "completed_at": (observed_at + timedelta(minutes=1)).isoformat(),
                    "open": values["open"],
                    "high": values["high"],
                    "low": values["low"],
                    "close": values["close"],
                    "volume": values["volume"],
                    "amount": values["amount"],
                    "source_timestamp_raw": str(source_timestamp),
                    "timestamp_normalization": normalization,
                }
            )
    unique: dict[str, dict[str, Any]] = {}
    for candidate in candidates:
        identity = {
            key: value
            for key, value in candidate.items()
            if key not in {"source_timestamp_raw", "timestamp_normalization"}
        }
        identity_key = json.dumps(
            identity,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        grouped = unique.setdefault(
            identity_key,
            {
                "observation": identity,
                "source_timestamps_raw": set(),
                "timestamp_normalizations": set(),
            },
        )
        grouped["source_timestamps_raw"].add(candidate["source_timestamp_raw"])
        grouped["timestamp_normalizations"].add(candidate["timestamp_normalization"])
    if len(unique) != 1:
        raise CliError(4, "opening_observation_not_unique", "無法唯一驗證已完成的 08:46 開盤觀察")
    grouped = next(iter(unique.values()))
    observation = dict(grouped["observation"])
    observation["source_timestamps_raw"] = sorted(grouped["source_timestamps_raw"])
    observation["timestamp_normalizations"] = sorted(grouped["timestamp_normalizations"])
    if evaluated_at.astimezone(TAIPEI) < expected + timedelta(minutes=1):
        raise CliError(4, "opening_observation_incomplete", "08:46 一分鐘 K 棒尚未完成")
    return observation


def command_opening_observation(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    if not args.context:
        raise CliError(2, "context_required", "開盤觀察必須提供活動任務 Context")
    _, context_path, context_hash = require_read_only_shioaji_context(args.context)
    output_path = realtime_output_path(args.output)
    product = args.product.upper()
    contract_code = args.contract.upper()
    trading_date = parse_date(args.date, "交易日期")
    evaluated_at = current_time()
    if trading_date != evaluated_at.date():
        raise CliError(2, "opening_observation_date_not_current", "開盤觀察只接受當前台北交易日")
    with realtime_market_session() as (api, sdk_version):
        contract = resolve_futures_contract(api, product, contract_code)
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            kbars = api.kbars(contract, start=trading_date.isoformat(), end=trading_date.isoformat(), timeout=30000)
        contract_info = futures_contract_info(api, contract)
    observation = completed_opening_observation(
        kbars,
        trading_date=trading_date,
        evaluated_at=evaluated_at,
        required_normalization="taipei_wall_clock_epoch_repaired",
    )
    delivery_month = str(object_value(contract_info, "delivery_month") or "")
    return (
        make_envelope(
            "opening-observation",
            data={
                "source": "sinopac_shioaji",
                "source_environment": "production_market_data",
                "sdk_version": sdk_version,
                "product": product,
                "contract": contract_code,
                "delivery_month": delivery_month,
                "canonical_contract": f"TMF{delivery_month}" if product == "TMF" else f"TXF{delivery_month}",
                "date": trading_date.isoformat(),
                "session": "day",
                "timezone": "Asia/Taipei",
                "completed": True,
                "evaluated_at": evaluated_at.isoformat(),
                "artifact": str(output_path),
                "read_only": True,
                "account_queries": False,
                "subscribe_trade": False,
                "order_effect": "none",
                **observation,
            },
            evidence=[{"type": "task_context", "path": str(context_path), "sha256": context_hash}],
        ),
        0,
    )


OPENING_WINDOW_FIRST_BAR = time(8, 46)
OPENING_WINDOW_LATEST_THROUGH = time(9, 15)


def completed_opening_window(
    value: Any,
    *,
    trading_date: date,
    evaluated_at: datetime,
    through: time,
    required_normalization: str = "taipei_wall_clock_epoch_repaired",
) -> dict[str, Any]:
    """Return every completed day-session bar from 08:46 through ``through``.

    Shioaji labels a minute bar by its end (08:46 is the session's first bar,
    [08:45, 08:46)), the convention of the minute history the research engines
    read. Later bars of the session are ignored. Every bar of the window must be
    present exactly once and the window is complete only one minute after its
    last label, the same margin as the 08:46 opening observation.
    """
    if not OPENING_WINDOW_FIRST_BAR <= through <= OPENING_WINDOW_LATEST_THROUGH:
        raise CliError(2, "opening_window_through_invalid", "開盤區間只能讀到 08:46 至 09:15 之間")
    raw = kbars_dict(value)
    first = datetime.combine(trading_date, OPENING_WINDOW_FIRST_BAR, tzinfo=TAIPEI)
    last = datetime.combine(trading_date, through, tzinfo=TAIPEI)
    expected = [first + timedelta(minutes=index) for index in range(int((last - first).total_seconds() // 60) + 1)]
    if evaluated_at.astimezone(TAIPEI) < last + timedelta(minutes=1):
        raise CliError(4, "opening_window_incomplete", "開盤區間最後一根一分鐘 K 棒尚未完成")
    rows: dict[datetime, dict[str, Any]] = {}
    for index, source_timestamp in enumerate(raw["ts"]):
        observed_at = historical_bar_time_candidates(source_timestamp).get(required_normalization)
        if observed_at is None or not first <= observed_at <= last:
            continue
        values = {
            field.lower(): numeric(raw[field][index])
            for field in ("Open", "High", "Low", "Close", "Volume", "Amount")
        }
        if any(values[field] is None or values[field] <= 0 for field in ("open", "high", "low", "close")) or values["volume"] is None or values["volume"] < 0:
            raise CliError(4, "opening_window_value_invalid", "開盤區間含有無效 OHLCV")
        if not (values["high"] >= max(values["open"], values["close"]) and values["low"] <= min(values["open"], values["close"])):
            raise CliError(4, "opening_window_ohlc_invalid", "開盤區間 OHLC 關係無效")
        row = {
            "timestamp": observed_at.isoformat(),
            "open": values["open"],
            "high": values["high"],
            "low": values["low"],
            "close": values["close"],
            "volume": values["volume"],
            "amount": values["amount"],
        }
        if observed_at in rows and rows[observed_at] != row:
            raise CliError(4, "opening_window_not_unique", "開盤區間同一分鐘有兩根不同的 K 棒")
        rows[observed_at] = row
    missing = [stamp.strftime("%H:%M") for stamp in expected if stamp not in rows]
    if missing:
        raise CliError(4, "opening_window_bar_missing", "開盤區間缺少一分鐘 K 棒", {"missing_bars": missing})
    bars = [rows[stamp] for stamp in expected]
    return {
        "first_bar_at": bars[0]["timestamp"],
        "last_bar_at": bars[-1]["timestamp"],
        "bar_label": "minute_end",
        "bar_count": len(bars),
        "timestamp_normalization": required_normalization,
        "bars": bars,
        "bars_sha256": hashlib.sha256(
            json.dumps(bars, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
        ).hexdigest(),
    }


def command_opening_window(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    # The CLI's own read: one login and one kbars query. The market service
    # does not come here; it answers a window from the trades it collected
    # (serve_handlers). 2026-11-12 and 11-13: the first live reads ended as a bare internal_error.
    # An unexpected failure now names the step and the exception class only;
    # the SDK message, the request and the traceback stay out.
    stage = "context"
    try:
        if not args.context:
            raise CliError(2, "context_required", "開盤區間必須提供活動任務 Context")
        _, context_path, context_hash = require_read_only_shioaji_context(args.context)
        output_path = realtime_output_path(args.output) if args.output is not None else None
        product = args.product.upper()
        contract_code = args.contract.upper()
        trading_date = parse_date(args.date, "交易日期")
        try:
            through = datetime.strptime(str(args.through), "%H:%M").time()
        except ValueError as exc:
            raise CliError(2, "opening_window_through_invalid", "開盤區間結束時間必須是 HH:MM") from exc
        evaluated_at = current_time()
        if trading_date != evaluated_at.date():
            raise CliError(2, "opening_window_date_not_current", "開盤區間只接受當前台北交易日")
        stage = "session_login"
        with realtime_market_session() as (api, sdk_version):
            stage = "contract_lookup"
            contract = resolve_futures_contract(api, product, contract_code)
            stage = "kbars_request"
            output = io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                kbars = api.kbars(contract, start=trading_date.isoformat(), end=trading_date.isoformat(), timeout=30000)
            stage = "contract_info"
            contract_info = futures_contract_info(api, contract)
        stage = "window_build"
        window = completed_opening_window(kbars, trading_date=trading_date, evaluated_at=evaluated_at, through=through)
        delivery_month = str(object_value(contract_info, "delivery_month") or "")
        return (
            make_envelope(
                "opening-window",
                data={
                    "source": "sinopac_shioaji",
                    "source_environment": "production_market_data",
                    "sdk_version": sdk_version,
                    "product": product,
                    "contract": contract_code,
                    "delivery_month": delivery_month,
                    "canonical_contract": f"TMF{delivery_month}" if product == "TMF" else f"TXF{delivery_month}",
                    "date": trading_date.isoformat(),
                    "session": "day",
                    "through": through.strftime("%H:%M"),
                    "timezone": "Asia/Taipei",
                    "completed": True,
                    "evaluated_at": evaluated_at.isoformat(),
                    "artifact": str(output_path) if output_path is not None else None,
                    "read_only": True,
                    "account_queries": False,
                    "subscribe_trade": False,
                    "order_effect": "none",
                    **window,
                },
                evidence=[{"type": "task_context", "path": str(context_path), "sha256": context_hash}],
            ),
            0,
        )
    except CliError:
        raise
    except Exception as exc:
        name = type(exc).__name__
        raise CliError(
            6,
            "internal_error",
            "開盤區間讀取發生未預期錯誤",
            {
                "failure_stage": stage,
                "exception_type": name if re.fullmatch(r"_?[A-Za-z][A-Za-z_]{0,40}(Error|Exception|Timeout)", name) else "OtherError",
            },
        ) from exc


def aggregate_historical_session_kbars(
    value: Any,
    *,
    start_date: date,
    end_date: date,
    require_complete: bool = True,
    allow_partial_complete_days: bool = False,
    required_normalization: str | None = None,
    session: str = "day",
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    if session not in {"day", "night"}:
        raise CliError(2, "session_invalid", "Historical bars require a declared day or night session")
    opening = time(8, 46) if session == "day" else time(15, 1)
    expected_count = 300 if session == "day" else 840
    raw = kbars_dict(value)
    candidates: dict[str, dict[date, dict[datetime, dict[str, Any]]]] = defaultdict(
        lambda: defaultdict(dict)
    )
    duplicate_dates: dict[str, set[date]] = defaultdict(set)
    for index, source_timestamp in enumerate(raw["ts"]):
        numeric_values = {
            field.lower(): numeric(raw[field][index])
            for field in ("Open", "High", "Low", "Close", "Volume", "Amount")
        }
        for normalization, observed_at in historical_bar_time_candidates(
            source_timestamp
        ).items():
            anchor_date = observed_at.date()
            if session == "night" and observed_at.time() <= time(5, 0):
                anchor_date -= timedelta(days=1)
            first_at = datetime.combine(anchor_date, opening, tzinfo=TAIPEI)
            if not (start_date <= anchor_date <= end_date and first_at <= observed_at < first_at + timedelta(minutes=expected_count)):
                continue
            day_rows = candidates[normalization][anchor_date]
            candidate_row = {
                "timestamp": observed_at.isoformat(),
                "open": numeric_values["open"],
                "high": numeric_values["high"],
                "low": numeric_values["low"],
                "close": numeric_values["close"],
                "volume": numeric_values["volume"],
                "amount": numeric_values["amount"],
                "source_timestamp_raw": str(source_timestamp),
                "timestamp_normalization": normalization,
            }
            if observed_at in day_rows:
                if day_rows[observed_at] != candidate_row:
                    duplicate_dates[normalization].add(anchor_date)
                continue
            day_rows[observed_at] = candidate_row

    expected_times = [
        (datetime.combine(date.min, opening) + timedelta(minutes=index)).time()
        for index in range(expected_count)
    ]
    if required_normalization is not None:
        candidates = {
            required_normalization: candidates.get(required_normalization, {})
        }
        duplicate_dates = {
            required_normalization: duplicate_dates.get(required_normalization, set())
        }
    if not require_complete and not any(candidates.values()):
        return [], {}
    valid_modes: list[str] = []
    complete_counts: dict[str, int] = {}
    for normalization, sessions in candidates.items():
        mode_duplicate_dates = duplicate_dates.get(normalization, set())
        if (
            not sessions
            or mode_duplicate_dates
            and not allow_partial_complete_days
        ):
            continue
        complete_counts[normalization] = sum(
            1
            for trading_date, rows in sessions.items()
            if trading_date not in mode_duplicate_dates
            if len(rows) == expected_count
            and {observed_at.time() for observed_at in rows} == set(expected_times)
        )
        if require_complete and allow_partial_complete_days:
            continue
        if require_complete and all(
            len(rows) == expected_count
            and {observed_at.time() for observed_at in rows} == set(expected_times)
            for rows in sessions.values()
        ):
            valid_modes.append(normalization)
        elif not require_complete and all(
            rows
            and {observed_at.time() for observed_at in rows}.issubset(
                set(expected_times)
            )
            for rows in sessions.values()
        ):
            valid_modes.append(normalization)
    if require_complete and allow_partial_complete_days and complete_counts:
        maximum_complete_days = max(complete_counts.values())
        if maximum_complete_days > 0:
            valid_modes = [
                normalization
                for normalization, count in complete_counts.items()
                if count == maximum_complete_days
            ]
    if len(valid_modes) != 1:
        if not require_complete and not candidates:
            return [], {}
        if len(candidates) == 1:
            normalization, sessions = next(iter(candidates.items()))
            if duplicate_dates.get(normalization):
                raise CliError(
                    4,
                    "historical_day_session_duplicate",
                    "Shioaji 歷史日盤一分鐘 K 棒含有重複時間",
                )
            elif require_complete:
                raise CliError(
                    4,
                    "historical_day_session_incomplete",
                    "Shioaji 歷史日盤一分鐘 K 棒不完整",
                    {
                        "session_coverage": {
                            day.isoformat(): {
                                "expected_bar_count": expected_count,
                                "actual_bar_count": len(rows),
                                "first_at": min(rows).isoformat() if rows else None,
                                "last_at": max(rows).isoformat() if rows else None,
                            }
                            for day, rows in sorted(sessions.items())
                        }
                    },
                )
        raise CliError(
            4,
            "historical_day_session_timestamp_mapping_invalid",
            "無法唯一驗證 Shioaji 歷史日盤 K 棒時間正規化",
            {
                "candidate_coverage": {
                    normalization: {
                        day.isoformat(): len(rows)
                        for day, rows in sorted(sessions.items())
                    }
                    for normalization, sessions in candidates.items()
                }
            },
        )

    normalization = valid_modes[0]
    aggregates: list[dict[str, Any]] = []
    excluded_dates: dict[str, dict[str, Any]] = {}
    for trading_date, selected in sorted(candidates[normalization].items()):
        if trading_date in duplicate_dates.get(normalization, set()):
            excluded_dates[trading_date.isoformat()] = {
                "reason": "duplicate_txfr1_timestamp",
                "expected_bar_count": expected_count,
                "observed_bar_count": len(selected),
            }
            continue
        expected = [
            datetime.combine(trading_date, opening, tzinfo=TAIPEI) + timedelta(minutes=index)
            for index in range(expected_count)
        ]
        bars = [selected[observed_at] for observed_at in expected if observed_at in selected]
        if require_complete and len(bars) != expected_count:
            excluded_dates[trading_date.isoformat()] = {
                "reason": "incomplete_txfr1_day",
                "expected_bar_count": expected_count,
                "observed_bar_count": len(bars),
            }
            continue
        for bar in bars:
            if any(
                bar[field] is None or float(bar[field]) <= 0
                for field in ("open", "high", "low", "close")
            ) or bar["volume"] is None or float(bar["volume"]) < 0:
                raise CliError(
                    4,
                    "historical_bar_value_invalid",
                    "Shioaji 歷史日盤 K 棒含有無效 OHLCV",
                )
            if not (
                float(bar["high"]) >= max(float(bar["open"]), float(bar["close"]))
                and float(bar["low"]) <= min(float(bar["open"]), float(bar["close"]))
                and float(bar["high"]) >= float(bar["low"])
            ):
                raise CliError(
                    4,
                    "historical_bar_ohlc_invalid",
                    "Shioaji 歷史日盤 K 棒 OHLC 關係無效",
                )
        aggregates.append(
            {
                "trading_date": trading_date.isoformat(),
                "bar_count": len(bars),
                "expected_bar_count": expected_count,
                "missing_bar_count": expected_count - len(bars),
                "coverage_status": "complete" if len(bars) == expected_count else "sparse",
                "timestamp_normalization": normalization,
                "bars": bars,
            }
        )
    return aggregates, excluded_dates


def session_evidence_boundary(stage: str, call: Callable[[], Any]) -> Any:
    """Keep transport retries and safe diagnostics separate from data rejection."""
    try:
        return call()
    except CliError:
        raise
    except Exception as exc:
        # Never expose the SDK message, request, account, locals or traceback.
        kinds = {kind: kind.__name__ for kind in (
            TimeoutError, ConnectionError, ConnectionResetError, ConnectionAbortedError,
            BrokenPipeError, OSError, TypeError, ValueError, KeyError, IndexError,
            AttributeError, RuntimeError, OverflowError,
        )}
        retryable = stage == "kbars_request" and isinstance(exc, (TimeoutError, ConnectionError))
        raise CliError(
            6, "market_data_service_error" if retryable else "internal_error",
            "唯讀日盤資料呼叫失敗",
            {"failure_stage": stage, "exception_type": kinds.get(type(exc), "OtherError")},
        ) from exc


def session_request_timeout(deadline: float) -> int:
    remaining_ms = int((deadline - time_module.monotonic()) * 1000)
    if remaining_ms <= 0:
        raise CliError(6, "market_data_service_error", "日盤資料查核已達總時間上限",
                       {"failure_stage": "session_deadline", "exception_type": "TimeoutError"})
    return min(30000, remaining_ms)


def fetch_complete_day_session(
    api: Any,
    *,
    product: str,
    contract_code: str,
    trading_date: date,
    require_complete: bool = True,
    required_normalization: str | None = None,
    maximum_missing_bars: int = 0,
    timeout_ms: int = 30000,
) -> tuple[Any, dict[str, Any]]:
    contract = session_evidence_boundary("contract_lookup", lambda: resolve_futures_contract(api, product, contract_code))
    output = io.StringIO()
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
        kbars = session_evidence_boundary("kbars_request", lambda: api.kbars(
            contract,
            start=trading_date.isoformat(),
            end=trading_date.isoformat(),
            timeout=timeout_ms,
        ))
    contract_info = session_evidence_boundary("contract_metadata", lambda: futures_contract_info(api, contract))
    aggregate = session_evidence_boundary("kbars_validation", lambda: aggregate_complete_day_kbars(
        kbars,
        trading_date=trading_date,
        require_complete=require_complete,
        required_normalization=required_normalization,
        maximum_missing_bars=maximum_missing_bars,
    ))
    delivery_month = str(object_value(contract_info, "delivery_month") or "")
    return contract, {
        "code": contract_code,
        "delivery_month": delivery_month,
        "canonical_contract": (
            f"TXF{delivery_month}"
            if product == "TX"
            else f"TMF{delivery_month}"
        ),
        "delivery_date": str(object_value(contract_info, "delivery_date") or ""),
        **aggregate,
    }


def session_evidence_historical_scope(
    trading_date: date,
    now_value: datetime,
    allow_historical_rehearsal: bool,
) -> bool:
    age_days = (now_value.date() - trading_date).days
    if allow_historical_rehearsal:
        if age_days < 0 or age_days > 7:
            raise CliError(
                2,
                "session_evidence_rehearsal_date_invalid",
                "歷史Session Evidence演練只接受最近七日內已完成的台北交易日",
            )
        return True
    if trading_date != now_value.date():
        raise CliError(
            2,
            "session_evidence_date_not_current",
            "營運Session Evidence只接受當前台北交易日",
        )
    return False


def command_session_evidence(args: argparse.Namespace, *, session_provider=None) -> tuple[dict[str, Any], int]:
    # ``session_provider`` and a missing ``--output``: see command_quote.
    if not args.context:
        raise CliError(2, "context_required", "Session Evidence必須提供活動任務Context")
    _, context_path, context_hash = require_read_only_shioaji_context(args.context)
    output_path = (
        governed_market_json_output_path(
            args.output,
            root=session_evidence_root(),
            error_prefix="session_evidence",
        )
        if args.output is not None
        else None
    )
    product = args.product.upper()
    trading_date = parse_date(args.date, "交易日期")
    now_value = current_time()
    historical_rehearsal = session_evidence_historical_scope(
        trading_date,
        now_value,
        bool(getattr(args, "allow_historical_rehearsal", False)),
    )
    completed_at = session_completed_at(trading_date.isoformat(), "day")
    if now_value < completed_at:
        raise CliError(4, "day_session_not_closed", "日盤尚未完整收盤")
    near_code = args.near_contract.upper()
    next_code = args.next_contract.upper()
    if near_code == next_code:
        raise CliError(2, "contract_pair_invalid", "近月與次近月契約不可相同")
    if args.max_attempts < 1 or args.max_attempts > 3:
        raise CliError(2, "max_attempts_invalid", "資料相依性重試次數必須介於1至3")
    if args.retry_interval_seconds < 0 or args.retry_interval_seconds > 10:
        raise CliError(2, "retry_interval_invalid", "資料重試間隔必須介於0至10秒")

    attempts: list[dict[str, Any]] = []
    contract_rows: list[dict[str, Any]] | None = None
    sdk_version = "unknown"
    last_error: CliError | None = None
    # The Host Gateway has a 150s outer timeout. Leave room for login/logout and
    # serialization; near + next calls and every retry share this one budget.
    deadline = time_module.monotonic() + 100.0
    with (session_provider or realtime_market_session)() as (api, sdk_version):
        for attempt in range(1, args.max_attempts + 1):
            attempted_at = now_iso()
            try:
                _, near = fetch_complete_day_session(
                    api,
                    product=product,
                    contract_code=near_code,
                    trading_date=trading_date,
                    maximum_missing_bars=1,
                    timeout_ms=session_request_timeout(deadline),
                )
                _, next_contract = fetch_complete_day_session(
                    api,
                    product=product,
                    contract_code=next_code,
                    trading_date=trading_date,
                    require_complete=False,
                    required_normalization=near["timestamp_normalizations"][0],
                    timeout_ms=session_request_timeout(deadline),
                )
                near_index = contract_month_index(near["delivery_month"])
                next_index = contract_month_index(next_contract["delivery_month"])
                if (
                    near_index is None
                    or next_index is None
                    or next_index - near_index != 1
                ):
                    raise CliError(
                        4,
                        "contract_pair_not_adjacent",
                        "Session Evidence近月與次近月不是相鄰月份",
                    )
                if int(next_contract["bar_count"]) < 300 and float(near["volume"]) < float(next_contract["volume"]):
                    raise CliError(
                        4,
                        "front_contract_volume_mismatch",
                        "Session Evidence明確近月成交量未高於次月",
                    )
                contract_rows = [near, next_contract]
                attempts.append(
                    {
                        "attempt": attempt,
                        "attempted_at": attempted_at,
                        "result": "complete",
                    }
                )
                break
            except CliError as exc:
                last_error = exc
                retryable = exc.error_code in {
                    "day_session_incomplete",
                    "day_session_timestamp_mapping_invalid",
                    "market_data_service_error",
                    "session_kbars_invalid",
                }
                attempts.append(
                    {
                        "attempt": attempt,
                        "attempted_at": attempted_at,
                        "result": (
                            "retryable_failure"
                            if retryable
                            else "non_retryable_failure"
                        ),
                        "error_code": exc.error_code,
                    }
                )
                if not retryable:
                    raise
                if time_module.monotonic() >= deadline:
                    break
                if attempt < args.max_attempts and args.retry_interval_seconds:
                    time_module.sleep(min(args.retry_interval_seconds, max(0.0, deadline - time_module.monotonic())))
    if contract_rows is None:
        raise CliError(
            last_error.exit_code if last_error is not None else 4,
            "day_session_evidence_unavailable",
            "有界資料相依性重試後仍無完整日盤證據",
            {
                "attempts": attempts,
                "last_error_code": (
                    last_error.error_code if last_error is not None else "unknown"
                ),
                "last_error_details": (
                    last_error.details
                    if last_error is not None
                    and last_error.error_code in {"day_session_timestamp_mapping_invalid", "market_data_service_error"}
                    else {}
                ),
            },
        )

    pair_material = [
        {
            key: item[key]
            for key in (
                "code",
                "delivery_month",
                "canonical_contract",
                "bar_count",
                "bar_coverage",
                "first_bar_at",
                "last_bar_at",
                "open",
                "high",
                "low",
                "close",
                "volume",
                "bars_sha256",
            )
        }
        for item in contract_rows
    ]
    session_hash = hashlib.sha256(
        json.dumps(
            pair_material,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()
    envelope = make_envelope(
        "session-evidence",
        data={
            "source": "sinopac_shioaji",
            "source_environment": "production_market_data",
            "sdk_version": sdk_version,
            "product": product,
            "date": trading_date.isoformat(),
            "session": "day",
            "session_start": f"{trading_date.isoformat()}T08:45:00+08:00",
            "session_end": completed_at.isoformat(),
            "session_complete": True,
            "historical_rehearsal": historical_rehearsal,
            "timezone": "Asia/Taipei",
            "contract_pair_role": ["near", "next"],
            "contracts": contract_rows,
            "session_sha256": session_hash,
            "attempts": attempts,
            "maximum_attempts": args.max_attempts,
            "artifact": str(output_path) if output_path is not None else None,
            "read_only": True,
            "account_queries": False,
            "subscribe_trade": False,
            "order_effect": "none",
            "portfolio_decision": False,
            "risk_approval": False,
        },
        evidence=[
            {
                "type": "task_context",
                "path": str(context_path),
                "sha256": context_hash,
            }
        ],
    )
    return envelope, 0


def load_session_evidence_artifact(
    path_value: str,
    *,
    product: str,
    trading_date: str | None = None,
) -> tuple[dict[str, Any], Path, str]:
    path = Path(path_value)
    if not path.is_absolute():
        path = REPOSITORY_ROOT / path
    path = path.resolve()
    try:
        path.relative_to(session_evidence_root().resolve())
    except ValueError as exc:
        raise CliError(
            4,
            "session_evidence_path_not_allowed",
            "Session Evidence必須位於受治理目錄",
        ) from exc
    if not path.is_file():
        raise CliError(2, "session_evidence_not_found", "Session Evidence不存在")
    try:
        envelope = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "session_evidence_invalid", "Session Evidence格式無效") from exc
    data = envelope.get("data") if isinstance(envelope, dict) else None
    contracts = data.get("contracts") if isinstance(data, dict) else None
    if (
        envelope.get("tool") != "market"
        or envelope.get("command") != "session-evidence"
        or envelope.get("status") != "ok"
        or not isinstance(data, dict)
        or data.get("source") != "sinopac_shioaji"
        or data.get("source_environment") != "production_market_data"
        or data.get("product") != product.upper()
        or data.get("session") != "day"
        or data.get("session_complete") is not True
        or data.get("read_only") is not True
        or data.get("account_queries") is not False
        or data.get("subscribe_trade") is not False
        or data.get("order_effect") != "none"
        or not isinstance(contracts, list)
        or len(contracts) != 2
    ):
        raise CliError(4, "session_evidence_invalid", "Session Evidence契約不完整")
    if trading_date is not None and data.get("date") != trading_date:
        raise CliError(4, "session_evidence_date_mismatch", "Session Evidence交易日不一致")
    try:
        evidence_day = date.fromisoformat(str(data.get("date", "")))
    except ValueError as exc:
        raise CliError(4, "session_evidence_date_invalid", "Session Evidence交易日無效") from exc
    pair_material: list[dict[str, Any]] = []
    month_indices: list[int] = []
    expected_timestamps = {
        (datetime.combine(evidence_day, time(8, 45), tzinfo=TAIPEI) + timedelta(minutes=index)).isoformat()
        for index in range(300)
    }
    for contract_index, item in enumerate(contracts):
        if not isinstance(item, dict):
            raise CliError(4, "session_evidence_invalid", "Session Evidence契約資料無效")
        bars = item.get("bars")
        complete = contract_index == 0
        valid_bars = isinstance(bars, list) and all(isinstance(bar, dict) and isinstance(bar.get("timestamp"), str) for bar in bars)
        timestamps = [bar["timestamp"] for bar in bars] if valid_bars else []
        near_coverage_valid = (
            item.get("bar_coverage") == "complete"
            and len(timestamps) == 300
            and set(timestamps) == expected_timestamps
        ) or (
            item.get("bar_coverage") == "bounded_sparse"
            and len(timestamps) == 299
            and set(timestamps).issubset(expected_timestamps)
            and timestamps[0] == min(expected_timestamps)
            and timestamps[-1] == max(expected_timestamps)
        )
        if (not isinstance(bars, list) or not bars or not valid_bars or not timestamps or item.get("bar_count") != len(bars)
                or complete and not near_coverage_valid
                or not complete and item.get("bar_coverage") != "traded_bars"
                or item.get("first_bar_at") != (timestamps[0] if timestamps else None)
                or item.get("last_bar_at") != (timestamps[-1] if timestamps else None)
                or len(timestamps) != len(set(timestamps)) or timestamps != sorted(timestamps)
                or not set(timestamps).issubset(expected_timestamps)
        ):
            raise CliError(4, "session_evidence_incomplete", "Session Evidence日盤K棒不完整")
        bars_hash = hashlib.sha256(
            json.dumps(
                bars,
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()
        if bars_hash != item.get("bars_sha256"):
            raise CliError(4, "session_evidence_hash_mismatch", "Session Evidence K棒雜湊不一致")
        month_index = contract_month_index(str(item.get("delivery_month", "")))
        if month_index is None:
            raise CliError(4, "session_evidence_contract_invalid", "Session Evidence交割月份無效")
        month_indices.append(month_index)
        pair_material.append(
            {
                key: item[key]
                for key in (
                    "code",
                    "delivery_month",
                    "canonical_contract",
                    "bar_count",
                    "bar_coverage",
                    "first_bar_at",
                    "last_bar_at",
                    "open",
                    "high",
                    "low",
                    "close",
                    "volume",
                    "bars_sha256",
                )
            }
        )
    if month_indices[1] - month_indices[0] != 1:
        raise CliError(4, "session_evidence_contract_pair_invalid", "Session Evidence契約月份不相鄰")
    if int(contracts[1].get("bar_count", 0)) < 300 and float(contracts[0].get("volume", 0)) < float(contracts[1].get("volume", 0)):
        raise CliError(4, "session_evidence_front_contract_invalid", "Session Evidence明確近月成交量未高於次月")
    session_hash = hashlib.sha256(
        json.dumps(
            pair_material,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()
    if session_hash != data.get("session_sha256"):
        raise CliError(4, "session_evidence_hash_mismatch", "Session Evidence整體雜湊不一致")
    return envelope, path, hashlib.sha256(path.read_bytes()).hexdigest()


def session_evidence_near_row(envelope: dict[str, Any]) -> dict[str, Any]:
    data = envelope["data"]
    near = data["contracts"][0]
    return {
        "date": data["date"],
        "futures_id": data["product"],
        "contract_date": near["delivery_month"],
        "open": near["open"],
        "max": near["high"],
        "min": near["low"],
        "close": near["close"],
        "volume": near["volume"],
        "settlement_price": None,
        "open_interest": None,
        "trading_session": "position",
        "operational_session_evidence": True,
        "source_contract_code": near["code"],
    }


def command_data_reconcile(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    if args.source != "finmind":
        raise CliError(3, "capability_unavailable", "延遲對帳目前只支援FinMind")
    output_path = governed_market_json_output_path(
        args.output,
        root=reconciliation_root(),
        error_prefix="data_reconcile",
    )
    product = args.product.upper()
    trading_date = parse_date(args.date, "交易日期").isoformat()
    primary, primary_path, primary_hash = load_session_evidence_artifact(
        args.primary,
        product=product,
        trading_date=trading_date,
    )
    rows, market_evidence = load_rows(product)
    secondary_rows = {
        str(row.get("contract_date")): row
        for row in rows
        if str(row.get("date")) == trading_date
        and row.get("trading_session") == "position"
    }
    comparisons: list[dict[str, Any]] = []
    missing_contracts: list[str] = []
    for contract in primary["data"]["contracts"]:
        delivery_month = str(contract["delivery_month"])
        secondary = secondary_rows.get(delivery_month)
        if secondary is None:
            missing_contracts.append(delivery_month)
            continue
        fields = {
            "open": ("open", "open", "decision_critical", "exact"),
            "high": ("high", "max", "decision_critical", "exact"),
            "low": ("low", "min", "decision_critical", "exact"),
            "close": ("close", "close", "decision_critical", "exact"),
            "volume": (
                "volume",
                "volume",
                "diagnostic",
                "not_guaranteed_cross_source",
            ),
        }
        field_results = []
        for label, (
            primary_field,
            secondary_field,
            comparison_role,
            comparability,
        ) in fields.items():
            primary_value = numeric(contract.get(primary_field))
            secondary_value = numeric(secondary.get(secondary_field))
            tolerance = 0.0
            difference = (
                abs(float(primary_value) - float(secondary_value))
                if primary_value is not None and secondary_value is not None
                else None
            )
            field_results.append(
                {
                    "field": label,
                    "primary": primary_value,
                    "secondary": secondary_value,
                    "absolute_difference": difference,
                    "relative_difference_to_secondary": (
                        difference / abs(float(secondary_value))
                        if difference is not None
                        and secondary_value is not None
                        and float(secondary_value) != 0.0
                        else None
                    ),
                    "tolerance": tolerance,
                    "comparison_role": comparison_role,
                    "cross_source_comparability": comparability,
                    "matched": difference is not None and difference <= tolerance,
                }
            )
        critical_fields = [
            item
            for item in field_results
            if item["comparison_role"] == "decision_critical"
        ]
        diagnostic_fields = [
            item
            for item in field_results
            if item["comparison_role"] == "diagnostic"
        ]
        comparisons.append(
            {
                "delivery_month": delivery_month,
                "primary_contract_code": contract["code"],
                "fields": field_results,
                "critical_fields_matched": all(
                    item["matched"] for item in critical_fields
                ),
                "diagnostic_fields_matched": all(
                    item["matched"] for item in diagnostic_fields
                ),
                "matched": all(item["matched"] for item in field_results),
            }
        )
    critical_fields_matched = (
        not missing_contracts
        and bool(comparisons)
        and all(item["critical_fields_matched"] for item in comparisons)
    )
    diagnostic_fields_matched = (
        not missing_contracts
        and bool(comparisons)
        and all(item["diagnostic_fields_matched"] for item in comparisons)
    )
    if not critical_fields_matched:
        source_consistency = "critical_mismatch"
        future_new_risk_effect = "stop_future_new_risk_and_alert"
        warning = "Shioaji與FinMind的決策關鍵價格、契約或完整性不一致；後續新增風險必須停止並告警"
        exit_code = 4
    elif not diagnostic_fields_matched:
        source_consistency = "matched_with_noncritical_volume_difference"
        future_new_risk_effect = "none_from_this_check"
        warning = "決策關鍵欄位完全一致；跨來源成交量口徑不保證相同，差異已保留為診斷觀測"
        exit_code = 0
    else:
        source_consistency = "matched"
        future_new_risk_effect = "none_from_this_check"
        warning = None
        exit_code = 0
    envelope = make_envelope(
        "data reconcile",
        status="ok" if exit_code == 0 else "mismatch",
        data={
            "product": product,
            "date": trading_date,
            "session": "day",
            "primary_source": "sinopac_shioaji",
            "secondary_source": "finmind",
            "policy": {
                "id": "market-source-reconciliation",
                "version": "1.0.0",
                "decision_critical_fields": [
                    "trade_date",
                    "session",
                    "product",
                    "delivery_month",
                    "open",
                    "high",
                    "low",
                    "close",
                ],
                "diagnostic_fields": ["volume"],
                "arbitrary_percentage_tolerance": "forbidden",
            },
            "identity_checks": {
                "trade_date": True,
                "session": True,
                "product": True,
                "missing_secondary_contracts": missing_contracts,
            },
            "critical_fields_matched": critical_fields_matched,
            "diagnostic_fields_matched": diagnostic_fields_matched,
            "source_consistency": source_consistency,
            "comparisons": comparisons,
            "future_new_risk_effect": future_new_risk_effect,
            "completed_transaction_rewrite": False,
            "artifact": str(output_path),
            "portfolio_decision": False,
            "risk_approval": False,
            "order_effect": "none",
        },
        evidence=[
            {
                "type": "primary_session_evidence",
                "path": str(primary_path),
                "sha256": primary_hash,
            },
            *market_evidence,
        ],
        warnings=[] if warning is None else [warning],
    )
    return envelope, exit_code


def command_quote(args: argparse.Namespace, *, session_provider=None) -> tuple[dict[str, Any], int]:
    # ``session_provider`` is the market service's shared session; the CLI
    # leaves it out and logs in for this one call. Only the service passes no
    # ``--output``: its answer goes to the caller and leaves no Artifact.
    if not args.context:
        raise CliError(2, "context_required", "即時行情必須提供活動任務Context")
    context, context_path, context_hash = require_read_only_shioaji_context(
        args.context
    )
    realtime_permission = context["realtime_market_data"]
    evidence = [
        {
            "type": "task_context",
            "path": str(context_path),
            "sha256": context_hash,
        }
    ]
    product = args.product.upper()
    contract_code = args.contract.upper()
    if product not in ("TX", "TMF"):
        raise CliError(2, "product_invalid", "即時行情只支援TX或TMF")
    if not re.fullmatch(r"[A-Z0-9]{2,20}", contract_code):
        raise CliError(2, "contract_invalid", "必須提供明確期貨契約代碼")
    if args.max_age_seconds < 1 or args.max_age_seconds > 300:
        raise CliError(2, "max_age_invalid", "最大資料年齡必須介於1至300秒")
    output_path = realtime_output_path(args.output) if args.output is not None else None
    with (session_provider or realtime_market_session)() as (api, sdk_version):
        contract = resolve_futures_contract(api, product, contract_code)
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            snapshots = api.snapshots([contract], timeout=30000)
        contract_info = futures_contract_info(api, contract)
    received_at = datetime.now(TAIPEI)
    if not snapshots or len(snapshots) != 1:
        raise CliError(4, "quote_unavailable", "指定契約沒有即時行情Snapshot")
    snapshot = snapshots[0]
    snapshot_code = str(object_value(snapshot, "code") or "")
    if snapshot_code != contract_code:
        raise CliError(4, "quote_contract_mismatch", "即時行情契約與要求不一致")
    source_timestamp = object_value(snapshot, "ts")
    observed_at, timestamp_audit = normalize_snapshot_observation(
        source_timestamp,
        received_at=received_at,
        max_age_seconds=args.max_age_seconds,
    )
    age_seconds = (received_at - observed_at).total_seconds()
    close = numeric(object_value(snapshot, "close"))
    if close is None or close <= 0:
        raise CliError(4, "quote_price_invalid", "即時行情缺少有效成交價")
    delivery_month = str(object_value(contract_info, "delivery_month") or "")
    fresh = -5 <= age_seconds <= args.max_age_seconds
    warnings: list[str] = []
    if age_seconds < -5:
        warnings.append("行情時間晚於本機接收時間，請檢查時鐘同步")
    elif not fresh:
        warnings.append("行情資料已超過允許的新鮮度")
    observation = {
        "product": product,
        "contract": contract_code,
        "delivery_month": delivery_month,
        "canonical_contract": (
            f"TXF{delivery_month}"
            if product == "TX"
            else f"TMF{delivery_month}"
        ),
        "observed_at": observed_at.isoformat(),
        "received_at": received_at.isoformat(),
        "timezone": "Asia/Taipei",
        "source_timestamp": timestamp_audit,
        "age_seconds": round(age_seconds, 6),
        "maximum_age_seconds": args.max_age_seconds,
        "fresh": fresh,
        "open": numeric(object_value(snapshot, "open")),
        "high": numeric(object_value(snapshot, "high")),
        "low": numeric(object_value(snapshot, "low")),
        "last": close,
        "average_price": numeric(object_value(snapshot, "average_price")),
        "bid_price": numeric(object_value(snapshot, "buy_price")),
        "bid_volume": numeric(object_value(snapshot, "buy_volume")),
        "ask_price": numeric(object_value(snapshot, "sell_price")),
        "ask_volume": numeric(object_value(snapshot, "sell_volume")),
        "last_volume": numeric(object_value(snapshot, "volume")),
        "total_volume": numeric(object_value(snapshot, "total_volume")),
    }
    envelope = make_envelope(
        "quote",
        status="ok" if fresh else "stale",
        data={
            "source": "sinopac_shioaji",
            "source_environment": "production_market_data",
            "sdk_version": sdk_version,
            "observation": observation,
            "artifact": str(output_path) if output_path is not None else None,
            "read_only": True,
            "subscribe_trade": False,
            "order_effect": "none",
            "portfolio_decision": False,
            "risk_approval": False,
        },
        evidence=evidence,
        warnings=warnings,
    )
    return envelope, 0 if fresh else 4


def command_contracts(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    if not args.context:
        raise CliError(2, "context_required", "即時契約清單必須提供活動任務Context")
    _, context_path, context_hash = require_read_only_shioaji_context(args.context)
    product = args.product.upper()
    output_path = realtime_output_path(args.output)
    with realtime_market_session() as (api, sdk_version):
        try:
            contracts = futures_contracts(api, product)
        except Exception as exc:
            raise CliError(4, "contracts_unavailable", "無法列出指定商品契約") from exc
    rows = []
    for contract in contracts:
        code = str(object_value(contract, "code") or "")
        if not code or re.search(r"R[12]$", code):
            continue
        delivery_month = str(object_value(contract, "delivery_month") or "")
        if not re.fullmatch(r"\d{6}", delivery_month):
            continue
        rows.append(
            {
                "code": code,
                "delivery_month": delivery_month,
                "canonical_contract": (
                    f"TXF{delivery_month}"
                    if product == "TX"
                    else f"TMF{delivery_month}"
                ),
                "delivery_date": str(object_value(contract, "delivery_date") or ""),
                "last_trading_date": str(object_value(contract, "last_trading_date") or ""),
            }
        )
    rows.sort(key=lambda item: (item["delivery_month"], item["code"]))
    if not rows:
        raise CliError(4, "contracts_unavailable", "指定商品沒有明確到期契約")
    return make_envelope(
        "contracts",
        data={
            "source": "sinopac_shioaji",
            "source_environment": "production_market_data",
            "sdk_version": sdk_version,
            "product": product,
            "contracts": rows,
            "artifact": str(output_path),
            "read_only": True,
            "account_queries": False,
            "order_effect": "none",
            "strategy_decision": False,
        },
        evidence=[
            {
                "type": "task_context",
                "path": str(context_path),
                "sha256": context_hash,
            }
        ],
    ), 0


# A Tool error that names the data service itself means the shared session is
# no longer usable; every other Tool error keeps it.
SERVE_SESSION_FAILURE_CODES = frozenset({"market_data_service_error"})


def explicit_month_contract_code(api: Any, product: str, delivery_month: str) -> str:
    """Return the code of the one dated contract of a delivery month.

    The R1/R2 aliases carry the same delivery month as the contract they
    follow, so they are skipped, the way ``contracts`` lists a product.
    """
    matches = []
    for candidate in futures_contracts(api, product):
        code = str(object_value(candidate, "code") or "")
        if not re.fullmatch(r"[A-Z0-9]{2,20}", code) or re.search(r"R[12]$", code):
            continue
        try:
            info = futures_contract_info(api, candidate)
        except CliError:
            continue
        if str(object_value(info, "delivery_month") or "") == delivery_month:
            matches.append(code)
    if len(matches) != 1:
        raise CliError(4, "contract_not_found", "找不到唯一的指定月份期貨契約")
    return matches[0]


def serve_handlers(context: str) -> dict[str, Callable[[dict[str, Any], Callable[[], Any]], tuple[dict[str, Any], int]]]:
    """What the service does with the session, each through the Tool's own code.

    A request names a product and a delivery month (the day session's bars: a
    near and a next month); the dated contract is looked up once a day.
    ``quote`` and ``session-evidence`` run the real CLI command, which
    revalidates everything exactly as it does for the CLI. ``opening-window-watch``
    subscribes the contract's trades and hands them to the service's collector;
    ``opening-window`` wraps the bars the collector built as the command's own
    answer. Nothing is written: the answer is the envelope.
    """
    parser = build_parser()
    codes: dict[tuple[str, str, str], str] = {}
    # The windows being collected, by contract code: the SDK pushes every
    # subscribed trade to one callback.
    sinks: dict[str, Any] = {}

    def on_trade(*pushed: Any) -> None:
        # Runs on the SDK's thread and must not raise. A push that cannot be
        # read may have been any window's trade, so none of them can be trusted.
        try:
            trade = pushed[-1]
            sink = sinks.get(str(object_value(trade, "code") or ""))
            if sink is not None:
                sink.add(
                    object_value(trade, "datetime"), object_value(trade, "close"), object_value(trade, "volume"),
                    object_value(trade, "amount"), simulated=object_value(trade, "simtrade"),
                )
        except Exception:  # noqa: BLE001
            for sink in list(sinks.values()):
                sink.lose("tick_invalid", current_time())

    def on_down(*_: Any) -> None:
        for sink in list(sinks.values()):
            sink.lose("stream_down", current_time())

    def tool_session(provider: Callable[[], Any]) -> Callable[[], Any]:
        # The service refuses a login in its own error type (limit reached,
        # pause after a failure). The commands pass a CliError through as it
        # is and would report anything else as an unexpected failure.
        @contextmanager
        def session():
            with contextlib.ExitStack() as stack:
                try:
                    held = stack.enter_context(provider())
                except market_service.ServiceError as exc:
                    raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc
                yield held

        return session

    def month_code(product: str, delivery_month: str, session: Callable[[], Any]) -> str:
        key = (current_time().date().isoformat(), product, delivery_month)
        if key not in codes:
            with session() as (api, _):
                found = explicit_month_contract_code(api, product, delivery_month)
            for stale in [item for item in codes if item[0] != key[0]]:
                del codes[stale]
            codes[key] = found
        return codes[key]

    def quote(request: dict[str, Any], provider: Callable[[], Any]) -> tuple[dict[str, Any], int]:
        session = tool_session(provider)
        code = month_code(request["product"], request["delivery_month"], session)
        args = parser.parse_args(
            ["quote", "--product", request["product"], "--contract", code, "--max-age-seconds", str(request["max_age_seconds"]),
             "--context", context, "--format", "json", "--output", "unused"]
        )
        args.output = None
        return command_quote(args, session_provider=session)

    def opening_window_watch(request: dict[str, Any], provider: Callable[[], Any], collector: Any) -> dict[str, Any]:
        # Market data only: the contract's trades, never the account's own
        # fills (``subscribe_trade`` stays off at login).
        require_read_only_shioaji_context(context)
        session = tool_session(provider)
        product, month = request["product"], request["delivery_month"]
        code = month_code(product, month, session)
        sdk = quiet_import_shioaji()
        with session() as (api, sdk_version):
            contract = resolve_futures_contract(api, product, code)
            if str(object_value(futures_contract_info(api, contract), "delivery_month") or "") != month:
                raise CliError(4, "contract_delivery_month_invalid", "契約的交割月份與要求不一致")
            for stale in [name for name, sink in sinks.items() if sink.opens.date() != collector.opens.date()]:
                del sinks[stale]
            sinks[code] = collector
            try:
                unsubscribe = market_sources.subscribe_futures_trades(sdk, api, contract, on_trade, on_down)
            except market_sources.MarketSourceError as exc:
                sinks.pop(code, None)
                raise CliError(exc.exit_code, exc.error_code, exc.message, exc.details) from exc

        def release() -> None:
            if sinks.get(code) is collector:
                del sinks[code]
            unsubscribe()

        return {"contract": code, "delivery_month": month, "sdk_version": sdk_version, "release": release}

    def opening_window(request: dict[str, Any], watched: dict[str, Any], window: dict[str, Any], evaluated_at: datetime) -> dict[str, Any]:
        # The same answer as the CLI's ``opening-window``; ``bars_basis`` says
        # these bars were built from pushed trades, not read as minute bars.
        _, context_path, context_hash = require_read_only_shioaji_context(context)
        product, month = request["product"], watched["delivery_month"]
        return make_envelope(
            "opening-window",
            data={
                "source": "sinopac_shioaji",
                "source_environment": "production_market_data",
                "sdk_version": watched["sdk_version"],
                "product": product,
                "contract": watched["contract"],
                "delivery_month": month,
                "canonical_contract": f"TMF{month}" if product == "TMF" else f"TXF{month}",
                "date": request["date"],
                "session": "day",
                "through": request["through"],
                "timezone": "Asia/Taipei",
                "completed": True,
                "evaluated_at": evaluated_at.isoformat(),
                "artifact": None,
                "read_only": True,
                "account_queries": False,
                "subscribe_trade": False,
                "order_effect": "none",
                **window,
            },
            evidence=[{"type": "task_context", "path": str(context_path), "sha256": context_hash}],
        )

    def session_evidence(request: dict[str, Any], provider: Callable[[], Any]) -> tuple[dict[str, Any], int]:
        # One attempt and no wait: the caller holds the single session meanwhile,
        # and the service counts how often a day this may be asked.
        session = tool_session(provider)
        near = month_code(request["product"], request["near_month"], session)
        following = month_code(request["product"], request["next_month"], session)
        args = parser.parse_args(
            ["session-evidence", "--product", request["product"], "--near-contract", near, "--next-contract", following, "--date", request["date"],
             "--max-attempts", "1", "--retry-interval-seconds", "0", "--context", context, "--format", "json", "--output", "unused"]
        )
        args.output = None
        with session():
            try:
                return command_session_evidence(args, session_provider=session)
            except CliError as exc:
                # The command reports a broker call that timed out or broke under
                # its own code, once its session block has ended, so the session
                # would be kept. Here that is the one session every bot shares:
                # say it was the data service, which lets the session go, and the
                # next request logs in afresh.
                if exc.error_code == "day_session_evidence_unavailable" and exc.details.get("last_error_code") == "market_data_service_error":
                    where = exc.details.get("last_error_details")
                    raise CliError(6, "market_data_service_error", "唯讀日盤資料呼叫失敗", where if isinstance(where, dict) else {}) from exc
                raise

    return {"quote": quote, "opening-window": opening_window, "opening-window-watch": opening_window_watch, "session-evidence": session_evidence}


# The broker allows one person five connections, one per api.login(), shared
# with everything else the Owner runs. On the Paper host the Host Broker can
# hold two at once (a command's own login and the snapshot worker's session);
# the market service holds one.
SHIOAJI_CONNECTIONS_PER_PERSON = 5
HOST_BROKER_CONNECTIONS = 2
MARKET_SERVICE_CONNECTIONS = 1


def shioaji_connection_budget(context: dict[str, Any]) -> dict[str, Any]:
    """Whether the Context records that the Owner's other programs leave the service a connection.

    The service may log in only when the Context carries the number of
    connections the Owner's programs outside this host hold, names the
    Decision that records the Owner saying so, and that number plus this
    host's own stays within the broker's limit. Anything else (absent, not a
    whole number, too many) is not approved: the service then runs, answers
    its status and refuses every login.
    """
    declared = context.get("shioaji_connection_budget")
    declared = declared if isinstance(declared, dict) else {}
    others = declared.get("owner_other_programs")
    confirmation = declared.get("owner_confirmation")
    counted = isinstance(others, int) and not isinstance(others, bool) and others >= 0
    recorded = (
        isinstance(confirmation, str)
        and re.fullmatch(r"workspace/decisions/[A-Za-z0-9][A-Za-z0-9._-]{0,120}\.md", confirmation) is not None
    )
    return {
        "limit_per_person": SHIOAJI_CONNECTIONS_PER_PERSON,
        "host_broker": HOST_BROKER_CONNECTIONS,
        "market_service": MARKET_SERVICE_CONNECTIONS,
        "owner_other_programs": others if counted else None,
        "owner_confirmation": confirmation if recorded else None,
        "login_approved": bool(
            counted
            and recorded
            and others + HOST_BROKER_CONNECTIONS + MARKET_SERVICE_CONNECTIONS <= SHIOAJI_CONNECTIONS_PER_PERSON
        ),
    }


def command_serve(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    """Run the read-only market service until it is stopped.

    One production market-data session is shared by every caller of the Unix
    socket. No account query, no order, no Artifact; the only subscription is
    to a watched contract's market trades, never to the account's fills; the only file it writes
    is its own count of today's logins.
    """
    if not args.context:
        raise CliError(2, "context_required", "行情服務必須提供活動任務 Context")
    context, context_path, context_hash = require_read_only_shioaji_context(args.context)
    connections = shioaji_connection_budget(context)
    socket_path = Path(args.socket)
    state_dir = Path(args.state_dir)
    watched = Path(args.restart_when_changed) if args.restart_when_changed else None
    if not socket_path.is_absolute() or not state_dir.is_absolute() or (watched is not None and not watched.is_absolute()):
        raise CliError(2, "serve_path_invalid", "行情服務的 socket、狀態目錄與監看路徑必須是絕對路徑")
    if not 1 <= args.daily_login_limit <= 200:
        raise CliError(2, "serve_login_limit_invalid", "每日登入上限必須介於 1 至 200")
    if not 60 <= args.idle_seconds <= 3600:
        raise CliError(2, "serve_idle_invalid", "閒置登出秒數必須介於 60 至 3600")
    if args.socket_gid is not None and not 0 <= args.socket_gid <= 2_000_000:
        raise CliError(2, "serve_socket_gid_invalid", "socket 群組無效")
    data = {
        "source": "sinopac_shioaji",
        "source_environment": "production_market_data",
        "socket": str(socket_path),
        "state_dir": str(state_dir),
        "daily_login_limit": args.daily_login_limit,
        "idle_seconds": args.idle_seconds,
        "requests": sorted(market_service.REQUEST_FIELDS),
        "login_approved": connections["login_approved"],
        "shioaji_connections": connections,
        "read_only": True,
        "account_queries": False,
        "subscribe_trade": False,
        "order_effect": "none",
    }
    evidence = [{"type": "task_context", "path": str(context_path), "sha256": context_hash}]
    if args.check:
        return make_envelope("serve", data={**data, "checked": True, "started": False}, evidence=evidence), 0
    # Fail at start, not at the first request, when the host cannot log in at all.
    require_shioaji_secrets()
    quiet_import_shioaji()
    budget = market_service.LoginBudget(state_dir / "logins.json", args.daily_login_limit)
    session = market_service.MarketSession(
        realtime_market_session,
        budget,
        keeps_session=lambda exc: isinstance(exc, (CliError, market_service.ServiceError)) and exc.error_code not in SERVE_SESSION_FAILURE_CODES,
        login_approved=connections["login_approved"],
        idle_seconds=float(args.idle_seconds),
    )
    handlers = serve_handlers(str(context_path))
    service = market_service.MarketService(
        session, budget, {name: handlers[name] for name in market_service.BROKER_QUERIES},
        watch=handlers["opening-window-watch"], window_envelope=handlers["opening-window"], envelope=make_envelope, tool_errors=(CliError,),
        check_path=state_dir / "opening-window-check.json",
    )
    # The link is compared with the release this code runs from, not with where
    # it points by now: it may already have moved while this process started.
    stopped = market_service.serve(
        service, session, socket_path, socket_gid=args.socket_gid, watched_link=watched,
        started_from=REPOSITORY_ROOT if watched is not None else None,
    )
    return make_envelope("serve", data={**data, "started": True, "stopped": stopped}, evidence=evidence), 0


def command_margin(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    evidence = validate_context(args.context)
    if args.product.upper() != "TMF":
        raise CliError(3, "capability_unavailable", "官方保證金命令目前只支援TMF")
    output_path = taifex_margin_output_path(args.output)
    margin = parse_taifex_tmf_margin(request_taifex_index_margin())
    if not (
        0
        < margin["clearing_margin_twd"]
        <= margin["maintenance_margin_twd"]
        <= margin["initial_margin_twd"]
    ):
        raise CliError(4, "taifex_margin_order_invalid", "官方保證金金額順序無效")
    return make_envelope(
        "margin",
        data={
            **margin,
            "source": "taifex",
            "source_url": TAIFEX_INDEX_MARGIN_URL,
            "retrieved_at": now_iso(),
            "artifact": str(output_path),
            "currency": "TWD",
            "account_specific_broker_add_on_included": False,
            "runtime_rule": "Paper與Live使用官方值、券商值與人類確認值中的較高者",
            "strategy_decision": False,
            "risk_approval": False,
        },
        evidence=evidence,
    ), 0


def command_news(_: argparse.Namespace) -> tuple[dict[str, Any], int]:
    raise CliError(3, "capability_unavailable", "Market News Tool 尚未建立")


def add_common_options(parser: argparse.ArgumentParser, *, dry_run: bool = False) -> None:
    parser.add_argument("--context", help="本次任務 Context 路徑")
    parser.add_argument("--format", choices=("json", "text"), default="json")
    parser.add_argument("--output", help="另外保存命令回應的路徑")
    if dry_run:
        parser.add_argument("--dry-run", action="store_true")


def localize_parser(parser: argparse.ArgumentParser) -> None:
    parser._positionals.title = "位置參數"
    parser._optionals.title = "選項"
    for action in parser._actions:
        if isinstance(action, argparse._HelpAction):
            action.help = "顯示說明並結束"


def build_parser() -> argparse.ArgumentParser:
    parser = MarketArgumentParser(
        prog="market",
        description="Market Tool：提供市場資料與指標，不做投資決策",
    )
    commands = parser.add_subparsers(dest="command_name", required=True)

    health = commands.add_parser("health", help="檢查 Market Tool 能力")
    add_common_options(health)
    health.set_defaults(handler=command_health, command_label="health")

    entitlement = commands.add_parser(
        "entitlement",
        help="唯讀檢查 FinMind 會員層級與 API 額度",
    )
    add_common_options(entitlement)
    entitlement.set_defaults(
        handler=command_finmind_entitlement,
        command_label="entitlement",
    )

    data = commands.add_parser("data", help="管理市場資料")
    data_commands = data.add_subparsers(dest="data_command", required=True)

    source_check = data_commands.add_parser("source-check", help="唯讀核對官方備援資料；不啟用或改寫來源")
    source_check.add_argument("--source", choices=["taifex"], required=True)
    source_check.add_argument("--dataset", choices=["futures-daily","institutional-derivatives"], required=True)
    source_check.add_argument("--product", choices=["TX","TMF","TX-INSTITUTIONAL"], required=True)
    source_check.add_argument("--date", required=True)
    source_check.add_argument("--compare-primary", action="store_true")
    add_common_options(source_check, dry_run=True)
    source_check.set_defaults(handler=command_data_source_check, command_label="data source-check")

    ensure = data_commands.add_parser("ensure",help="驗證既有快照，主來源失敗才使用精確日期備援")
    ensure.add_argument("--dataset",choices=["futures-daily","institutional-derivatives"],required=True)
    ensure.add_argument("--product",choices=["TX","TMF","TX-INSTITUTIONAL"],required=True)
    ensure.add_argument("--start",required=True)
    ensure.add_argument("--end",required=True)
    add_common_options(ensure,dry_run=True)
    ensure.set_defaults(handler=command_data_ensure,command_label="data ensure")

    sync = data_commands.add_parser("sync", help="同步唯讀歷史市場資料")
    sync.add_argument("--source", default="finmind")
    sync.add_argument("--dataset", default="futures-daily")
    sync.add_argument("--product", required=True)
    sync.add_argument("--start", required=True)
    sync.add_argument("--end", required=True)
    sync.add_argument("--session", choices=("day", "night"), default="day", help="Shioaji futures-kbars and FinMind futures-kbars-from-tick only; night dates refer to the 15:00 session start date")
    sync.add_argument(
        "--archive",
        help="TAIFEX closing-bid-ask only: owner-provided official YYYY_fut.zip; requires the full calendar year",
    )
    add_common_options(sync, dry_run=True)
    sync.set_defaults(handler=command_data_sync, command_label="data sync")

    project = data_commands.add_parser("project",help="由已驗證原始資料產生不可變每日特徵")
    project.add_argument("--dataset",choices=("securities-lending-fee-crowding",),required=True)
    project.add_argument("--start",required=True)
    project.add_argument("--end",required=True)
    add_common_options(project)
    project.set_defaults(handler=command_data_project,command_label="data project")

    compare = data_commands.add_parser("compare-projections", help="唯讀比對兩份已驗證借券投影與原費率門檻")
    compare.add_argument("--dataset", choices=("securities-lending-fee-crowding",), required=True)
    compare.add_argument("--left-sha256", required=True)
    compare.add_argument("--right-sha256", required=True)
    add_common_options(compare)
    compare.set_defaults(handler=command_data_compare_projections, command_label="data compare-projections")

    status = data_commands.add_parser("status", help="檢查本地資料狀態")
    status.add_argument("--product", required=True)
    status.add_argument("--dataset", choices=("futures-kbars", "futures-kbars-from-tick"), help="TX|TMF 分鐘棒資料集的覆蓋狀態")
    status.add_argument("--session", choices=("day", "night"), help="分鐘棒資料集的日盤或夜盤，預設日盤")
    add_common_options(status)
    status.set_defaults(handler=command_data_status, command_label="data status")

    migrate = data_commands.add_parser(
        "migrate",
        help="把舊 TXO JSONL 搬到本機研究 DuckDB 並刪除舊檔",
    )
    migrate.add_argument("--product", required=True)
    migrate.add_argument("--legacy-root", help="舊 TXO 資料目錄；省略時使用預設目錄")
    migrate.add_argument(
        "--delete-legacy",
        action="store_true",
        help="確認 parity 後刪除被取代的 JSONL、Manifest 與索引",
    )
    add_common_options(migrate)
    migrate.set_defaults(handler=command_data_migrate, command_label="data migrate")

    reconcile = data_commands.add_parser(
        "reconcile",
        help="對帳Shioaji日盤Session Evidence與FinMind延遲資料",
    )
    reconcile.add_argument("--source", default="finmind")
    reconcile.add_argument("--product", choices=("TX", "TMF"), required=True)
    reconcile.add_argument("--date", required=True)
    reconcile.add_argument("--primary", required=True, help="Shioaji Session Evidence路徑")
    reconcile.add_argument("--format", choices=("json", "text"), default="json")
    reconcile.add_argument("--output", required=True, help="不可變對帳Artifact路徑")
    reconcile.set_defaults(handler=command_data_reconcile, command_label="data reconcile")

    summary = commands.add_parser("summary", help="輸出最新市場摘要")
    summary.add_argument("--product", required=True)
    summary.add_argument("--session", choices=("day", "night", "all"), default="all")
    summary.add_argument("--session-evidence", help="已驗證Shioaji完整日盤Session Evidence")
    add_common_options(summary)
    summary.set_defaults(handler=command_summary, command_label="summary")

    indicators = commands.add_parser("indicators", help="計算市場指標")
    indicators.add_argument("--product", required=True)
    indicators.add_argument("--session", choices=("day", "night", "all"), default="day")
    indicators.add_argument("--indicators", required=True, help="逗號分隔的指標名稱")
    indicators.add_argument("--session-evidence", help="已驗證Shioaji完整日盤Session Evidence")
    add_common_options(indicators)
    indicators.set_defaults(handler=command_indicators, command_label="indicators")

    curve = commands.add_parser("curve", help="輸出指定日期的多契約期限結構")
    curve.add_argument("--product", required=True)
    curve.add_argument("--session", choices=("day", "night"), default="day")
    curve.add_argument("--date", help="交易日期 YYYY-MM-DD；省略時使用最新日期")
    add_common_options(curve)
    curve.set_defaults(handler=command_curve, command_label="curve")

    curve_history = commands.add_parser(
        "curve-history",
        help="摘要指定期間的期限結構覆蓋與斜率分布",
    )
    curve_history.add_argument("--product", required=True)
    curve_history.add_argument("--session", choices=("day", "night"), default="day")
    curve_history.add_argument("--start", required=True)
    curve_history.add_argument("--end", required=True)
    add_common_options(curve_history)
    curve_history.set_defaults(
        handler=command_curve_history,
        command_label="curve-history",
    )

    contract_calendar = commands.add_parser(
        "contract-calendar",
        help="輸出 TX 月份契約最後交易日與交易日距離",
    )
    contract_calendar.add_argument("--product", required=True)
    contract_calendar.add_argument("--contract", required=True)
    contract_calendar.add_argument("--as-of", help="交易日期 YYYY-MM-DD")
    add_common_options(contract_calendar)
    contract_calendar.set_defaults(
        handler=command_contract_calendar,
        command_label="contract-calendar",
    )

    quote = commands.add_parser("quote", help="取得明確期貨契約的即時唯讀行情")
    quote.add_argument("--product", choices=("TX", "TMF"), required=True)
    quote.add_argument("--contract", required=True)
    quote.add_argument("--max-age-seconds", type=int, default=15)
    quote.add_argument("--context", required=True, help="活動任務Context路徑")
    quote.add_argument("--format", choices=("json", "text"), default="json")
    quote.add_argument("--output", required=True, help="不可變即時行情Artifact路徑")
    quote.set_defaults(handler=command_quote, command_label="quote")

    opening_observation = commands.add_parser(
        "opening-observation",
        help="取得當前交易日已完成的 08:46 一分鐘開盤觀察",
    )
    opening_observation.add_argument("--product", choices=("TX", "TMF"), required=True)
    opening_observation.add_argument("--contract", required=True)
    opening_observation.add_argument("--date", required=True)
    opening_observation.add_argument("--context", required=True, help="活動任務Context路徑")
    opening_observation.add_argument("--format", choices=("json", "text"), default="json")
    opening_observation.add_argument("--output", required=True, help="不可變開盤觀察 Artifact 路徑")
    opening_observation.set_defaults(handler=command_opening_observation, command_label="opening-observation")

    opening_window = commands.add_parser(
        "opening-window",
        help="取得當前交易日 08:46 起到指定分鐘為止的已完成一分鐘 K 棒",
    )
    opening_window.add_argument("--product", choices=("TX", "TMF"), required=True)
    opening_window.add_argument("--contract", required=True)
    opening_window.add_argument("--date", required=True)
    opening_window.add_argument("--through", required=True, help="最後一根 K 棒的結束時間 HH:MM（08:46～09:15）")
    opening_window.add_argument("--context", required=True, help="活動任務Context路徑")
    opening_window.add_argument("--format", choices=("json", "text"), default="json")
    opening_window.add_argument("--output", required=True, help="不可變開盤區間 Artifact 路徑")
    opening_window.set_defaults(handler=command_opening_window, command_label="opening-window")

    serve = commands.add_parser("serve", help="常駐的唯讀行情服務：一個永豐行情連線供策略 bot 共用")
    serve.add_argument("--context", required=True, help="活動任務Context路徑")
    serve.add_argument("--socket", required=True, help="服務監聽的 Unix socket 絕對路徑")
    serve.add_argument("--socket-gid", type=int, help="socket 的群組；省略則不變更")
    serve.add_argument("--state-dir", required=True, help="保存每日登入次數的目錄")
    serve.add_argument("--daily-login-limit", type=int, default=40)
    serve.add_argument("--idle-seconds", type=int, default=600)
    serve.add_argument("--restart-when-changed", help="這個連結指向的不是這份程式所在的 release 時結束，讓 supervisor 以新版重啟")
    serve.add_argument("--check", action="store_true", help="只驗證 Context 與參數，不登入、不開 socket")
    serve.add_argument("--format", choices=("json", "text"), default="json")
    serve.set_defaults(handler=command_serve, command_label="serve")

    contracts = commands.add_parser("contracts", help="列出商品的明確到期期貨契約")
    contracts.add_argument("--product", choices=("TX", "TMF"), required=True)
    contracts.add_argument("--context", required=True, help="活動任務Context路徑")
    contracts.add_argument("--format", choices=("json", "text"), default="json")
    contracts.add_argument("--output", required=True, help="不可變契約清單Artifact路徑")
    contracts.set_defaults(handler=command_contracts, command_label="contracts")

    session_evidence = commands.add_parser(
        "session-evidence",
        help="取得明確相鄰契約的完整日盤一分鐘K棒證據",
    )
    session_evidence.add_argument("--product", choices=("TX", "TMF"), required=True)
    session_evidence.add_argument("--near-contract", required=True)
    session_evidence.add_argument("--next-contract", required=True)
    session_evidence.add_argument("--date", required=True)
    session_evidence.add_argument("--max-attempts", type=int, default=3)
    session_evidence.add_argument("--retry-interval-seconds", type=int, default=5)
    session_evidence.add_argument(
        "--allow-historical-rehearsal",
        action="store_true",
        help="只供安全暫停中的最近七日唯讀演練",
    )
    session_evidence.add_argument("--context", required=True, help="活動任務Context路徑")
    session_evidence.add_argument("--format", choices=("json", "text"), default="json")
    session_evidence.add_argument("--output", required=True, help="不可變Session Evidence路徑")
    session_evidence.set_defaults(
        handler=command_session_evidence,
        command_label="session-evidence",
    )

    margin = commands.add_parser("margin", help="取得期交所TMF最新保證金")
    margin.add_argument("--product", choices=("TMF",), required=True)
    margin.add_argument("--context", required=True, help="活動任務Context路徑")
    margin.add_argument("--format", choices=("json", "text"), default="json")
    margin.add_argument("--output", required=True, help="不可變官方保證金Artifact路徑")
    margin.set_defaults(handler=command_margin, command_label="margin")

    news = commands.add_parser("news", help="市場新聞能力")
    news.add_argument("--market", default="taiwan-futures")
    add_common_options(news)
    news.set_defaults(handler=command_news, command_label="news")
    for current_parser in (
        parser,
        health,
        data,
        sync,
        project,
        status,
        migrate,
        reconcile,
        summary,
        indicators,
        curve,
        curve_history,
        contract_calendar,
        quote,
        opening_observation,
        contracts,
        session_evidence,
        margin,
        news,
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
        envelope = make_envelope(
            "parse",
            status="error",
            error={
                "code": exc.error_code,
                "message": exc.message,
                "details": exc.details,
            },
        )
        emit(envelope, "json", None)
        return exc.exit_code
    try:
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
                "message": "Market Tool 發生未預期錯誤",
                "details": {},
            },
        )
        exit_code = 6
    emit(envelope, getattr(args, "format", "json"), getattr(args, "output", None))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
