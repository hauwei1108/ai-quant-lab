#!/usr/bin/env python3
"""Market Tool CLI：提供資料與指標，不做投資決策。"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import math
import os
import re
import statistics
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import defaultdict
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
DATA_ROOT = REPOSITORY_ROOT / "workspace" / "data" / "market"
REALTIME_ROOT = DATA_ROOT / "realtime"
TAIFEX_MARGIN_ROOT = DATA_ROOT / "taifex" / "margins"
PRODUCT_SPEC_PATHS = {
    "TX": REPOSITORY_ROOT / "rules" / "product-specs" / "tx-1.0.0.json",
    "TMF": REPOSITORY_ROOT / "rules" / "product-specs" / "tmf-1.0.0.json",
}
FINMIND_API = "https://api.finmindtrade.com/api/v4/data"
TAIFEX_INDEX_MARGIN_URL = "https://www.taifex.com.tw/cht/5/indexMargingDetail"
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
        return datetime.combine(day + timedelta(days=1), time(5, 0), tzinfo=TAIPEI)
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
    return {
        "schema_version": SCHEMA_VERSION,
        "tool": TOOL_NAME,
        "command": command,
        "run_id": run_id or uuid.uuid4().hex,
        "timestamp": now_iso(),
        "status": status,
        "data": data or {},
        "evidence": evidence or [],
        "warnings": warnings or [],
        "error": error,
    }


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


def load_context(context: str) -> tuple[dict[str, Any], Path, str]:
    if yaml is None:
        raise CliError(3, "yaml_unavailable", "YAML能力不可用")
    path = Path(context)
    if not path.is_absolute():
        path = REPOSITORY_ROOT / path
    path = path.resolve()
    try:
        path.relative_to(REPOSITORY_ROOT.resolve())
    except ValueError as exc:
        raise CliError(4, "invalid_context", "任務Context必須位於Repository") from exc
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
    api_key = os.environ.get("SHIOAJI_API_KEY")
    secret_key = os.environ.get("SHIOAJI_SECRET_KEY")
    if not api_key or not secret_key:
        raise CliError(3, "secret_unavailable", "Shioaji即時行情必要秘密不可用")
    return api_key, secret_key


def quiet_import_shioaji():
    output = io.StringIO()
    try:
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            import shioaji as sj
    except Exception as exc:
        raise CliError(3, "sdk_unavailable", "Shioaji SDK不可用") from exc
    return sj


@contextmanager
def realtime_market_session():
    api_key, secret_key = require_shioaji_secrets()
    sj = quiet_import_shioaji()
    api = None
    output = io.StringIO()
    try:
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            api = sj.Shioaji(simulation=False)
            api.login(
                api_key=api_key,
                secret_key=secret_key,
                fetch_contract=True,
                subscribe_trade=False,
                receive_window=30000,
            )
        yield api, str(getattr(sj, "__version__", "unknown"))
    except CliError:
        raise
    except Exception as exc:
        raise CliError(
            6,
            "market_data_service_error",
            "永豐即時行情服務呼叫失敗",
            {"exception_type": type(exc).__name__},
        ) from exc
    finally:
        if api is not None:
            with contextlib.suppress(Exception):
                with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                    api.logout()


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
    group = futures_contract_group(api, product)
    contract = getattr(group, contract_code, None) if group is not None else None
    if contract is None and group is not None:
        try:
            contract = group[contract_code]
        except Exception:
            contract = None
    if contract is None or str(object_value(contract, "code")) != contract_code:
        raise CliError(4, "contract_not_found", "找不到指定的明確期貨契約")
    return contract


def futures_contract_group(api: Any, product: str) -> Any:
    futures = getattr(getattr(api, "Contracts", None), "Futures", None)
    group = getattr(futures, product, None)
    if group is None:
        try:
            group = futures[product]
        except Exception:
            group = None
    if group is None:
        raise CliError(4, "product_contracts_not_found", "找不到指定商品的期貨契約群組")
    return group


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


def product_root(product: str) -> Path:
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


def request_finmind_futures_daily(
    token: str,
    product: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    query = urllib.parse.urlencode(
        {
            "dataset": "TaiwanFuturesDaily",
            "data_id": product,
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
        }
    )
    request = urllib.request.Request(
        f"{FINMIND_API}?{query}",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "User-Agent": "AI-Quant-Lab-Market-Tool/1",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise CliError(
            6,
            "finmind_http_error",
            "FinMind 服務拒絕請求",
            {"http_status": exc.code},
        ) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise CliError(6, "finmind_unavailable", "無法連線 FinMind 服務") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CliError(6, "finmind_invalid_response", "FinMind 回應不是有效 JSON") from exc

    rows = payload.get("data")
    if not isinstance(rows, list):
        raise CliError(6, "finmind_invalid_response", "FinMind 未回傳 data 陣列")
    if not rows:
        raise CliError(4, "empty_dataset", "FinMind 查詢結果沒有資料")
    if not all(isinstance(row, dict) for row in rows):
        raise CliError(4, "invalid_dataset", "FinMind 資料列格式錯誤")

    missing = EXPECTED_FIELDS - set(rows[0])
    if missing:
        raise CliError(
            4,
            "schema_mismatch",
            "FinMind 資料欄位與契約不符",
            {"missing_fields": sorted(missing)},
        )
    return rows


def request_taifex_index_margin() -> str:
    request = urllib.request.Request(
        TAIFEX_INDEX_MARGIN_URL,
        headers={"User-Agent": "AI-Quant-Lab-Market-Tool/1.0"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.read().decode("utf-8")
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
        raise CliError(
            6,
            "taifex_margin_unavailable",
            "臺灣期貨交易所保證金資料暫時不可用",
        ) from exc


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
                "data_status": True,
                "summary": True,
                "indicators": sorted(SUPPORTED_INDICATORS),
                "curve": True,
                "curve_history": True,
                "contract_calendar": sorted(PRODUCT_SPEC_PATHS),
                "realtime_quote": shioaji_secrets_available,
                "official_margin": ["TMF"],
                "news": False,
                "market_regime": False,
            },
        },
        evidence=evidence,
        warnings=warnings,
    )
    return envelope, 0


def command_data_sync(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    evidence = validate_context(args.context)
    if args.source != "finmind" or args.dataset != "futures-daily":
        raise CliError(3, "capability_unavailable", "目前只支援 FinMind futures-daily")

    product = args.product.upper()
    start_date = parse_date(args.start, "開始日期")
    end_date = parse_date(args.end, "結束日期")
    if end_date < start_date:
        raise CliError(2, "invalid_date_range", "結束日期不可早於開始日期")

    run_id = uuid.uuid4().hex
    target_root = product_root(product)
    data_path = target_root / f"{start_date.isoformat()}_{end_date.isoformat()}.jsonl"
    manifest_path = target_root / f"{start_date.isoformat()}_{end_date.isoformat()}.manifest.json"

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
    raw = canonical_rows(rows)
    digest = hashlib.sha256(raw).hexdigest()
    target_root.mkdir(parents=True, exist_ok=True)
    temporary_path = data_path.with_suffix(".jsonl.tmp")
    temporary_path.write_bytes(raw)
    temporary_path.replace(data_path)

    dates = sorted({str(row.get("date")) for row in rows if row.get("date")})
    sessions = sorted({str(row.get("trading_session")) for row in rows})
    contracts = sorted({str(row.get("contract_date")) for row in rows})
    manifest = {
        "schema_version": "1",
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
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    evidence.extend(
        [
            {"type": "dataset", "path": str(data_path), "sha256": digest},
            {"type": "manifest", "path": str(manifest_path)},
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
            "sha256": digest,
        },
        evidence=evidence,
    )
    return envelope, 0


def load_manifests(product: str) -> list[dict[str, Any]]:
    root = product_root(product)
    manifests: list[dict[str, Any]] = []
    for path in sorted(root.glob("*.manifest.json")):
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(value, dict):
            value["_manifest_path"] = str(path)
            manifests.append(value)
    if not manifests:
        raise CliError(4, "data_unavailable", f"找不到 {product.upper()} 的本地資料")
    return manifests


def command_data_status(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    evidence = validate_context(args.context)
    product = args.product.upper()
    manifests = load_manifests(product)
    latest_date = max(str(item["data_end"]) for item in manifests)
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
            "data_start": min(str(item["data_start"]) for item in manifests),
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
    return envelope, 0


def load_rows(product: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    manifests = load_manifests(product)
    deduplicated: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    evidence: list[dict[str, Any]] = []
    for manifest in manifests:
        data_path = Path(str(manifest["data_path"]))
        if not data_path.is_file():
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


def command_quote(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    if not args.context:
        raise CliError(2, "context_required", "即時行情必須提供活動任務Context")
    context, context_path, context_hash = load_context(args.context)
    realtime_permission = context.get("realtime_market_data")
    realtime_permission = (
        realtime_permission if isinstance(realtime_permission, dict) else {}
    )
    if (
        context.get("status") != "active"
        or realtime_permission.get("source") != "sinopac_shioaji"
        or realtime_permission.get("environment") != "production_market_data"
        or realtime_permission.get("read_only_login_approved") is not True
        or realtime_permission.get("account_queries") is not False
        or realtime_permission.get("trading") is not False
    ):
        raise CliError(
            5,
            "realtime_market_context_not_approved",
            "Context未批准永豐正式行情唯讀登入",
        )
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
    output_path = realtime_output_path(args.output)
    with realtime_market_session() as (api, sdk_version):
        contract = resolve_futures_contract(api, product, contract_code)
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            snapshots = api.snapshots([contract], timeout=30000)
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
    delivery_month = str(object_value(contract, "delivery_month") or "")
    if not re.fullmatch(r"\d{6}", delivery_month):
        raise CliError(4, "contract_delivery_month_invalid", "明確契約缺少有效交割月份")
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
            "artifact": str(output_path),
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
    context, context_path, context_hash = load_context(args.context)
    realtime_permission = context.get("realtime_market_data")
    realtime_permission = (
        realtime_permission if isinstance(realtime_permission, dict) else {}
    )
    if (
        context.get("status") != "active"
        or realtime_permission.get("source") != "sinopac_shioaji"
        or realtime_permission.get("environment") != "production_market_data"
        or realtime_permission.get("read_only_login_approved") is not True
        or realtime_permission.get("account_queries") is not False
        or realtime_permission.get("trading") is not False
    ):
        raise CliError(
            5,
            "realtime_market_context_not_approved",
            "Context未批准永豐正式行情唯讀登入",
        )
    product = args.product.upper()
    output_path = realtime_output_path(args.output)
    with realtime_market_session() as (api, sdk_version):
        group = futures_contract_group(api, product)
        try:
            contracts = list(group)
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

    data = commands.add_parser("data", help="管理市場資料")
    data_commands = data.add_subparsers(dest="data_command", required=True)

    sync = data_commands.add_parser("sync", help="同步 FinMind 期貨日資料")
    sync.add_argument("--source", default="finmind")
    sync.add_argument("--dataset", default="futures-daily")
    sync.add_argument("--product", required=True)
    sync.add_argument("--start", required=True)
    sync.add_argument("--end", required=True)
    add_common_options(sync, dry_run=True)
    sync.set_defaults(handler=command_data_sync, command_label="data sync")

    status = data_commands.add_parser("status", help="檢查本地資料狀態")
    status.add_argument("--product", required=True)
    add_common_options(status)
    status.set_defaults(handler=command_data_status, command_label="data status")

    summary = commands.add_parser("summary", help="輸出最新市場摘要")
    summary.add_argument("--product", required=True)
    summary.add_argument("--session", choices=("day", "night", "all"), default="all")
    add_common_options(summary)
    summary.set_defaults(handler=command_summary, command_label="summary")

    indicators = commands.add_parser("indicators", help="計算市場指標")
    indicators.add_argument("--product", required=True)
    indicators.add_argument("--session", choices=("day", "night", "all"), default="day")
    indicators.add_argument("--indicators", required=True, help="逗號分隔的指標名稱")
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

    contracts = commands.add_parser("contracts", help="列出商品的明確到期期貨契約")
    contracts.add_argument("--product", choices=("TX", "TMF"), required=True)
    contracts.add_argument("--context", required=True, help="活動任務Context路徑")
    contracts.add_argument("--format", choices=("json", "text"), default="json")
    contracts.add_argument("--output", required=True, help="不可變契約清單Artifact路徑")
    contracts.set_defaults(handler=command_contracts, command_label="contracts")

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
        status,
        summary,
        indicators,
        curve,
        curve_history,
        contract_calendar,
        quote,
        contracts,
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
