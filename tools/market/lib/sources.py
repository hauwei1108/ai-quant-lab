"""Market Tool 的外部資料來源與 SDK 生命週期適配器。

這個模組只處理外部邊界：HTTP 傳輸、來源回應的最低限度契約，以及
Shioaji SDK 的唯讀登入／登出生命週期。市場日期、Session、商品與證據
語意仍由 CLI 的 domain layer 負責；來源錯誤以可轉譯的結構離開本模組。
"""

from __future__ import annotations

import contextlib
import csv
import io
import json
import math
import os
import re
import ssl
import statistics
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from typing import Any, Iterable


FINMIND_API = "https://api.finmindtrade.com/api/v4/data"
FINMIND_USER_INFO_API = "https://api.web.finmindtrade.com/v2/user_info"
TAIFEX_INDEX_MARGIN_URL = "https://www.taifex.com.tw/cht/5/indexMargingDetail"
TAIFEX_LARGE_TRADER_FUTURES_URL = (
    "https://www.taifex.com.tw/cht/3/largeTraderFutDown"
)
TAIFEX_LARGE_TRADER_OPTIONS_URL = (
    "https://www.taifex.com.tw/cht/3/largeTraderOptDown"
)
TAIFEX_PUT_CALL_RATIO_URL = "https://www.taifex.com.tw/cht/3/dlPcRatioDown"
TAIFEX_DAILY_FUTURES_REPORT_URL = "https://www.taifex.com.tw/cht/3/futDailyMarketReport"
TAIFEX_DAILY_FUTURES_REQUEST_INTERVAL_SECONDS = 0.75
TAIFEX_DAILY_FUTURES_MAX_ATTEMPTS = 5
_last_taifex_daily_futures_request_at = 0.0
TWSE_MI_INDEX_URL = "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX"
TWSE_SECTOR_TOTAL_RETURN_URL = "https://www.twse.com.tw/indicesReport/EFTRI"
TWSE_REQUEST_INTERVAL_SECONDS = 1.0
TWSE_RETRY_INTERVAL_SECONDS = 30.0
TWSE_MAX_ATTEMPTS = 25
FRED_GRAPH_CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"
CBOE_VIX_HISTORY_URL = (
    "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
)


class MarketSourceError(Exception):
    """可由 CLI 邊界轉成既有錯誤 envelope 的來源錯誤。"""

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


def fetch_taifex_daily_futures_report(trading_date: date) -> str:
    """Fetch one official regular-session futures daily report by its trading date."""

    payload = urllib.parse.urlencode(
        {
            "queryType": "2",
            "marketCode": "0",
            "dateaddcnt": "",
            "commodity_id": "TX",
            "commodity_id2": "",
            "queryDate": trading_date.strftime("%Y/%m/%d"),
            "MarketCode": "0",
            "commodity_idt": "TX",
            "commodity_id2t": "",
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        TAIFEX_DAILY_FUTURES_REPORT_URL,
        data=payload,
        headers={
            "Accept": "text/html",
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "AI-Quant-Lab-Market-Tool/1",
        },
    )
    global _last_taifex_daily_futures_request_at
    document: str | None = None
    for attempt in range(TAIFEX_DAILY_FUTURES_MAX_ATTEMPTS):
        wait_seconds = TAIFEX_DAILY_FUTURES_REQUEST_INTERVAL_SECONDS - (
            time.monotonic() - _last_taifex_daily_futures_request_at
        )
        if wait_seconds > 0:
            time.sleep(wait_seconds)
        try:
            _last_taifex_daily_futures_request_at = time.monotonic()
            with urllib.request.urlopen(request, timeout=20) as response:
                document = response.read().decode("utf-8")
            break
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt + 1 < TAIFEX_DAILY_FUTURES_MAX_ATTEMPTS:
                time.sleep(min(30.0, 5.0 * (attempt + 1)))
                continue
            raise MarketSourceError(
                6,
                "taifex_daily_futures_http_error",
                "TAIFEX daily futures report rejected the request",
                {"http_status": exc.code},
            ) from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise MarketSourceError(
                6,
                "taifex_daily_futures_unavailable",
                "TAIFEX daily futures report is unavailable",
            ) from exc
        except UnicodeDecodeError as exc:
            raise MarketSourceError(
                6,
                "taifex_daily_futures_invalid_response",
                "TAIFEX daily futures report is not valid UTF-8",
            ) from exc
    if document is None or not document.strip():
        raise MarketSourceError(
            4,
            "taifex_daily_futures_empty",
            "TAIFEX daily futures report is empty",
        )
    return document


def fetch_finmind_entitlement(token: str) -> dict[str, int]:
    """Read the current FinMind usage allowance without exposing account identity."""

    request = urllib.request.Request(
        FINMIND_USER_INFO_API,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "User-Agent": "AI-Quant-Lab-Market-Tool/1",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in {400, 401, 403}:
            raise MarketSourceError(
                3,
                "finmind_entitlement_unauthorized",
                "FinMind Token 無法驗證會員權限",
                {"http_status": exc.code},
            ) from exc
        raise MarketSourceError(
            6,
            "finmind_entitlement_http_error",
            "FinMind 會員權限服務拒絕請求",
            {"http_status": exc.code},
        ) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise MarketSourceError(
            6,
            "finmind_entitlement_unavailable",
            "無法連線 FinMind 會員權限服務",
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MarketSourceError(
            6,
            "finmind_entitlement_invalid_response",
            "FinMind 會員權限回應不是有效 JSON",
        ) from exc

    if not isinstance(payload, dict):
        raise MarketSourceError(
            4,
            "finmind_entitlement_schema_mismatch",
            "FinMind 會員權限回應格式不符",
        )
    used = payload.get("user_count")
    hourly_limit = payload.get("api_request_limit")
    if (
        not isinstance(used, int)
        or isinstance(used, bool)
        or used < 0
        or not isinstance(hourly_limit, int)
        or isinstance(hourly_limit, bool)
        or hourly_limit <= 0
    ):
        raise MarketSourceError(
            4,
            "finmind_entitlement_schema_mismatch",
            "FinMind 會員權限欄位不符",
        )
    return {"user_count": used, "api_request_limit": hourly_limit}


def _twse_breadth_count(value: Any) -> tuple[int, int]:
    match = re.fullmatch(r"\s*([\d,]+)(?:\(([\d,]+)\))?\s*", str(value))
    if match is None:
        raise MarketSourceError(
            4,
            "twse_market_breadth_schema_mismatch",
            "TWSE market-breadth count does not match the official table contract",
        )
    total = int(match.group(1).replace(",", ""))
    limit = int((match.group(2) or "0").replace(",", ""))
    if total < 0 or limit < 0 or limit > total:
        raise MarketSourceError(
            4,
            "twse_market_breadth_invalid",
            "TWSE market-breadth count is invalid",
        )
    return total, limit


def _fetch_twse_json(
    request: urllib.request.Request,
    trading_day: date,
    tls_context: ssl.SSLContext,
) -> dict[str, Any]:
    for attempt in range(1, TWSE_MAX_ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(
                request,
                timeout=30,
                context=tls_context,
            ) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if not isinstance(payload, dict):
                raise MarketSourceError(
                    4,
                    "twse_market_breadth_schema_mismatch",
                    "TWSE market-breadth response is not an object",
                    {"date": trading_day.isoformat()},
                )
            return payload
        except urllib.error.HTTPError as exc:
            if exc.code in {307, 429, 502, 503, 504} and attempt < TWSE_MAX_ATTEMPTS:
                time.sleep(TWSE_RETRY_INTERVAL_SECONDS)
                continue
            raise MarketSourceError(
                6,
                "twse_market_breadth_http_error",
                "TWSE rejected the market-breadth request",
                {"date": trading_day.isoformat(), "http_status": exc.code},
            ) from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise MarketSourceError(
                6,
                "twse_market_breadth_unavailable",
                "TWSE market-breadth data is unavailable",
                {"date": trading_day.isoformat()},
            ) from exc
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MarketSourceError(
                6,
                "twse_market_breadth_invalid_response",
                "TWSE market-breadth response is not valid UTF-8 JSON",
                {"date": trading_day.isoformat()},
            ) from exc
    raise AssertionError("unreachable")


def fetch_twse_market_breadth(
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Fetch official TWSE stock advance/decline counts for completed dates."""

    if end_date < start_date:
        raise MarketSourceError(2, "invalid_date_range", "End date cannot precede start date")
    request_days = []
    current = start_date
    while current <= end_date:
        if current.weekday() < 5:
            request_days.append(current)
        current += timedelta(days=1)

    normalized: list[dict[str, Any]] = []
    tls_context = ssl.create_default_context()
    # Python 3.13 enables OpenSSL strict mode, while the otherwise trusted TWSE
    # certificate chain lacks a legacy Subject Key Identifier. Keep hostname and
    # CA verification enabled, relaxing only that strict-chain extension check.
    tls_context.verify_flags &= ~ssl.VERIFY_X509_STRICT
    expected_fields = ["類型", "整體市場", "股票"]
    expected_labels = {"上漲(漲停)", "下跌(跌停)", "持平", "未成交", "無比價"}
    for request_index, trading_day in enumerate(request_days):
        if request_index:
            time.sleep(TWSE_REQUEST_INTERVAL_SECONDS)
        query = urllib.parse.urlencode(
            {
                "date": trading_day.strftime("%Y%m%d"),
                "type": "MS",
                "response": "json",
            }
        )
        request = urllib.request.Request(
            f"{TWSE_MI_INDEX_URL}?{query}",
            headers={
                "Accept": "application/json",
                "User-Agent": "AI-Quant-Lab-Market-Tool/1",
            },
            method="GET",
        )
        payload = _fetch_twse_json(request, trading_day, tls_context)
        if payload.get("stat") != "OK":
            continue
        if str(payload.get("date")) != trading_day.strftime("%Y%m%d"):
            raise MarketSourceError(
                4,
                "twse_market_breadth_date_mismatch",
                "TWSE market-breadth response date does not match the request",
                {"date": trading_day.isoformat()},
            )
        tables = payload.get("tables")
        breadth_tables = [
            table
            for table in tables if isinstance(table, dict) and table.get("title") == "漲跌證券數合計"
        ] if isinstance(tables, list) else []
        if len(breadth_tables) != 1 or breadth_tables[0].get("fields") != expected_fields:
            raise MarketSourceError(
                4,
                "twse_market_breadth_schema_mismatch",
                "TWSE response is missing the exact stock market-breadth table",
                {"date": trading_day.isoformat()},
            )
        raw_rows = breadth_tables[0].get("data")
        if not isinstance(raw_rows, list):
            raise MarketSourceError(
                4,
                "twse_market_breadth_schema_mismatch",
                "TWSE market-breadth table has no rows",
                {"date": trading_day.isoformat()},
            )
        rows_by_label: dict[str, list[Any]] = {}
        for raw_row in raw_rows:
            if not isinstance(raw_row, list) or len(raw_row) != 3:
                raise MarketSourceError(
                    4,
                    "twse_market_breadth_schema_mismatch",
                    "TWSE market-breadth row does not match the official table",
                    {"date": trading_day.isoformat()},
                )
            label = str(raw_row[0]).strip()
            if label in rows_by_label:
                raise MarketSourceError(
                    4,
                    "twse_market_breadth_duplicate",
                    "TWSE market-breadth table contains a duplicate label",
                    {"date": trading_day.isoformat(), "label": label},
                )
            rows_by_label[label] = raw_row
        if set(rows_by_label) != expected_labels:
            raise MarketSourceError(
                4,
                "twse_market_breadth_schema_mismatch",
                "TWSE market-breadth labels do not match the official contract",
                {"date": trading_day.isoformat()},
            )
        advances, advance_limits = _twse_breadth_count(rows_by_label["上漲(漲停)"][2])
        declines, decline_limits = _twse_breadth_count(rows_by_label["下跌(跌停)"][2])
        unchanged, _ = _twse_breadth_count(rows_by_label["持平"][2])
        no_trade, _ = _twse_breadth_count(rows_by_label["未成交"][2])
        no_comparison, _ = _twse_breadth_count(rows_by_label["無比價"][2])
        if advances + declines == 0:
            raise MarketSourceError(
                4,
                "twse_market_breadth_invalid",
                "TWSE stock breadth has no advancing or declining denominator",
                {"date": trading_day.isoformat()},
            )
        normalized.append(
            {
                "date": trading_day.isoformat(),
                "market": "TWSE",
                "scope": "stocks",
                "advances": advances,
                "advance_limits": advance_limits,
                "declines": declines,
                "decline_limits": decline_limits,
                "unchanged": unchanged,
                "no_trade": no_trade,
                "no_comparison": no_comparison,
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            }
        )
    if not normalized:
        raise MarketSourceError(
            4,
            "twse_market_breadth_empty",
            "TWSE returned no complete stock market-breadth observations",
        )
    return normalized


def _add_months(value: date, months: int) -> date:
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    month_days = (
        31,
        29 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 28,
        31,
        30,
        31,
        30,
        31,
        31,
        30,
        31,
        30,
        31,
    )
    return date(year, month, min(value.day, month_days[month - 1]))


def _taifex_large_trader_chunks(
    start_date: date,
    end_date: date,
) -> Iterable[tuple[date, date]]:
    current = start_date
    while current <= end_date:
        chunk_end = min(end_date, _add_months(current, 3) - timedelta(days=1))
        yield current, chunk_end
        current = chunk_end + timedelta(days=1)


def _taifex_put_call_chunks(
    start_date: date,
    end_date: date,
) -> Iterable[tuple[date, date]]:
    current = start_date
    while current <= end_date:
        chunk_end = min(end_date, current + timedelta(days=30))
        yield current, chunk_end
        current = chunk_end + timedelta(days=1)


def _fetch_taifex_large_trader_csv(
    endpoint: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, str]]:
    body = urllib.parse.urlencode(
        {
            "queryStartDate": start_date.strftime("%Y/%m/%d"),
            "queryEndDate": end_date.strftime("%Y/%m/%d"),
        }
    ).encode("ascii")
    request = urllib.request.Request(
        endpoint,
        data=body,
        headers={
            "Accept": "text/csv",
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "AI-Quant-Lab-Market-Tool/1",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            content = response.read()
    except urllib.error.HTTPError as exc:
        raise MarketSourceError(
            6,
            "taifex_large_trader_http_error",
            "TAIFEX rejected the large-trader data request",
            {"endpoint": endpoint, "http_status": exc.code},
        ) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise MarketSourceError(
            6,
            "taifex_large_trader_unavailable",
            "TAIFEX large-trader data is unavailable",
            {"endpoint": endpoint},
        ) from exc

    document: str | None = None
    for encoding in ("utf-8-sig", "cp950"):
        try:
            document = content.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if document is None:
        raise MarketSourceError(
            6,
            "taifex_large_trader_invalid_response",
            "TAIFEX large-trader response has an unsupported encoding",
            {"endpoint": endpoint},
        )
    try:
        reader = csv.DictReader(io.StringIO(document))
        rows = [
            {str(key).strip(): str(value).strip() for key, value in row.items()}
            for row in reader
            if row and any(str(value).strip() for value in row.values())
        ]
    except (csv.Error, AttributeError) as exc:
        raise MarketSourceError(
            6,
            "taifex_large_trader_invalid_response",
            "TAIFEX large-trader response is not valid CSV",
            {"endpoint": endpoint},
        ) from exc
    if not rows:
        raise MarketSourceError(
            4,
            "taifex_large_trader_empty",
            "TAIFEX large-trader request returned no observations",
            {"endpoint": endpoint},
        )
    return rows


def _fetch_taifex_put_call_csv(
    start_date: date,
    end_date: date,
) -> list[dict[str, str]]:
    body = urllib.parse.urlencode(
        {
            "queryStartDate": start_date.strftime("%Y/%m/%d"),
            "queryEndDate": end_date.strftime("%Y/%m/%d"),
        }
    ).encode("ascii")
    request = urllib.request.Request(
        TAIFEX_PUT_CALL_RATIO_URL,
        data=body,
        headers={
            "Accept": "text/csv",
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "AI-Quant-Lab-Market-Tool/1",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            content = response.read()
    except urllib.error.HTTPError as exc:
        raise MarketSourceError(
            6,
            "taifex_put_call_http_error",
            "TAIFEX rejected the Put/Call ratio request",
            {"http_status": exc.code},
        ) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise MarketSourceError(
            6,
            "taifex_put_call_unavailable",
            "TAIFEX Put/Call ratio data is unavailable",
        ) from exc

    document: str | None = None
    for encoding in ("utf-8-sig", "cp950"):
        try:
            document = content.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if document is None:
        raise MarketSourceError(
            6,
            "taifex_put_call_invalid_response",
            "TAIFEX Put/Call response has an unsupported encoding",
        )
    try:
        reader = csv.DictReader(io.StringIO(document))
        rows = [
            {
                str(key).strip(): str(value).strip()
                for key, value in row.items()
                if key is not None and value is not None
            }
            for row in reader
            if row and any(str(value).strip() for value in row.values() if value is not None)
        ]
    except (csv.Error, AttributeError) as exc:
        raise MarketSourceError(
            6,
            "taifex_put_call_invalid_response",
            "TAIFEX Put/Call response is not valid CSV",
        ) from exc
    if not rows:
        raise MarketSourceError(
            4,
            "taifex_put_call_empty",
            "TAIFEX Put/Call request returned no observations",
        )
    return rows


def fetch_taifex_put_call_ratio(
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Fetch official market-wide TXO Put/Call totals without trading effects."""

    if end_date < start_date:
        raise MarketSourceError(2, "invalid_date_range", "End date cannot precede start date")
    raw_rows: list[dict[str, str]] = []
    for chunk_start, chunk_end in _taifex_put_call_chunks(start_date, end_date):
        raw_rows.extend(_fetch_taifex_put_call_csv(chunk_start, chunk_end))

    normalized_by_date: dict[str, dict[str, Any]] = {}
    for raw in raw_rows:
        try:
            day = datetime.strptime(raw["日期"], "%Y/%m/%d").date()
            put_volume = int(raw["賣權成交量"].replace(",", ""))
            call_volume = int(raw["買權成交量"].replace(",", ""))
            official_volume_percent = float(raw["買賣權成交量比率%"].replace(",", ""))
            put_open_interest = int(raw["賣權未平倉量"].replace(",", ""))
            call_open_interest = int(raw["買權未平倉量"].replace(",", ""))
            official_oi_percent = float(raw["買賣權未平倉量比率%"].replace(",", ""))
        except (KeyError, TypeError, ValueError) as exc:
            raise MarketSourceError(
                4,
                "taifex_put_call_schema_mismatch",
                "TAIFEX Put/Call row does not match the official total-market contract",
            ) from exc
        if (
            day < start_date
            or day > end_date
            or min(put_volume, call_volume, put_open_interest, call_open_interest) < 0
            or call_volume == 0
            or call_open_interest == 0
        ):
            raise MarketSourceError(
                4,
                "taifex_put_call_invalid",
                "TAIFEX Put/Call row contains an invalid date or denominator",
            )
        volume_ratio = put_volume / call_volume
        oi_ratio = put_open_interest / call_open_interest
        if (
            abs(volume_ratio * 100 - official_volume_percent) > 0.011
            or abs(oi_ratio * 100 - official_oi_percent) > 0.011
        ):
            raise MarketSourceError(
                4,
                "taifex_put_call_ratio_mismatch",
                "TAIFEX Put/Call totals do not reproduce the official rounded ratios",
            )
        row = {
            "date": day.isoformat(),
            "product": "TXO",
            "contract_scope": "monthly_and_weekly_combined",
            "put_volume": put_volume,
            "call_volume": call_volume,
            "put_call_volume_ratio": volume_ratio,
            "put_open_interest": put_open_interest,
            "call_open_interest": call_open_interest,
            "put_call_open_interest_ratio": oi_ratio,
            "official_volume_ratio_percent": official_volume_percent,
            "official_open_interest_ratio_percent": official_oi_percent,
            "publication_at": None,
            "publication_time_status": "UNKNOWN",
            "qualification_eligible": False,
            "observation_status": "complete",
        }
        existing = normalized_by_date.get(row["date"])
        if existing is not None and existing != row:
            raise MarketSourceError(
                4,
                "taifex_put_call_conflict",
                "TAIFEX Put/Call data contains conflicting rows for one date",
                {"date": row["date"]},
            )
        normalized_by_date[row["date"]] = row
    if not normalized_by_date:
        raise MarketSourceError(
            4,
            "taifex_put_call_empty",
            "TAIFEX returned no market-wide TXO Put/Call observations",
        )
    return [normalized_by_date[key] for key in sorted(normalized_by_date)]


def fetch_taifex_large_trader_open_interest(
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Fetch complete TX/TXO all-contract large-trader open interest."""

    if end_date < start_date:
        raise MarketSourceError(2, "invalid_date_range", "End date cannot precede start date")

    raw_futures: list[dict[str, str]] = []
    raw_options: list[dict[str, str]] = []
    for chunk_start, chunk_end in _taifex_large_trader_chunks(start_date, end_date):
        raw_futures.extend(
            _fetch_taifex_large_trader_csv(
                TAIFEX_LARGE_TRADER_FUTURES_URL,
                chunk_start,
                chunk_end,
            )
        )
        raw_options.extend(
            _fetch_taifex_large_trader_csv(
                TAIFEX_LARGE_TRADER_OPTIONS_URL,
                chunk_start,
                chunk_end,
            )
        )

    trader_scopes = {
        "0": "all_large_traders",
        "1": "specific_legal_entities",
    }
    option_types = {
        "買權": "call",
        "CALL": "call",
        "call": "call",
        "賣權": "put",
        "PUT": "put",
        "put": "put",
    }

    def normalize(
        row: dict[str, str],
        *,
        market: str,
        product: str,
    ) -> dict[str, Any] | None:
        row_product = str(row.get("商品(契約)") or row.get("契約") or "").strip()
        contract_scope = str(row.get("到期月份(週別)") or "").strip()
        if row_product != product or contract_scope != "999999":
            return None
        trader_scope = trader_scopes.get(str(row.get("交易人類別") or "").strip())
        option_type = None
        if market == "options":
            option_type = option_types.get(str(row.get("買賣權") or "").strip())
        if trader_scope is None or (market == "options" and option_type is None):
            raise MarketSourceError(
                4,
                "taifex_large_trader_schema_mismatch",
                "TAIFEX large-trader identity fields do not match the contract",
                {"market": market},
            )
        try:
            row_date = datetime.strptime(str(row["日期"]).strip(), "%Y/%m/%d").date()
            values = {
                "top5_long_open_interest": int(str(row["前五大交易人買方"]).replace(",", "")),
                "top5_short_open_interest": int(str(row["前五大交易人賣方"]).replace(",", "")),
                "top10_long_open_interest": int(str(row["前十大交易人買方"]).replace(",", "")),
                "top10_short_open_interest": int(str(row["前十大交易人賣方"]).replace(",", "")),
                "market_open_interest": int(str(row["全市場未沖銷部位數"]).replace(",", "")),
            }
        except (KeyError, TypeError, ValueError) as exc:
            raise MarketSourceError(
                4,
                "taifex_large_trader_schema_mismatch",
                "TAIFEX large-trader values do not match the contract",
                {"market": market},
            ) from exc
        if not start_date <= row_date <= end_date or any(value < 0 for value in values.values()):
            raise MarketSourceError(
                4,
                "taifex_large_trader_invalid",
                "TAIFEX large-trader row is outside the requested contract",
                {"market": market},
            )
        return {
            "date": row_date.isoformat(),
            "market": market,
            "product": product,
            "option_type": option_type,
            "trader_scope": trader_scope,
            "contract_scope": "all_contracts",
            **values,
            "observation_status": "complete",
        }

    normalized = [
        item
        for row in raw_futures
        if (item := normalize(row, market="futures", product="TX")) is not None
    ]
    normalized.extend(
        item
        for row in raw_options
        if (item := normalize(row, market="options", product="TXO")) is not None
    )
    if not normalized:
        raise MarketSourceError(
            4,
            "taifex_large_trader_empty",
            "TAIFEX returned no TX/TXO all-contract observations",
        )

    expected_identities = {
        ("futures", None, "all_large_traders"),
        ("futures", None, "specific_legal_entities"),
        ("options", "call", "all_large_traders"),
        ("options", "call", "specific_legal_entities"),
        ("options", "put", "all_large_traders"),
        ("options", "put", "specific_legal_entities"),
    }
    deduplicated: dict[tuple[str, str, str | None, str], dict[str, Any]] = {}
    conflicting_dates: set[str] = set()
    for row in normalized:
        key = (
            row["date"],
            row["market"],
            row["option_type"],
            row["trader_scope"],
        )
        existing = deduplicated.get(key)
        if existing is None:
            deduplicated[key] = row
        elif existing != row:
            conflicting_dates.add(row["date"])
    normalized = list(deduplicated.values())
    identities_by_date: dict[str, set[tuple[str, str | None, str]]] = {}
    for row in normalized:
        identities_by_date.setdefault(row["date"], set()).add(
            (row["market"], row["option_type"], row["trader_scope"])
        )
    incomplete_dates = sorted(
        {
            *conflicting_dates,
            *(
                day
                for day, identities in identities_by_date.items()
                if identities != expected_identities
            ),
        }
    )
    if incomplete_dates:
        raise MarketSourceError(
            4,
            "taifex_large_trader_incomplete",
            "TAIFEX large-trader data is incomplete or ambiguous",
            {"dates": incomplete_dates},
        )
    market_order = {"futures": 0, "options": 1}
    scope_order = {"all_large_traders": 0, "specific_legal_entities": 1}
    return sorted(
        normalized,
        key=lambda row: (
            row["date"],
            market_order[row["market"]],
            row["option_type"] or "",
            scope_order[row["trader_scope"]],
        ),
    )


def _fetch_csv(request: urllib.request.Request, source: str) -> list[dict[str, str]]:
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            document = response.read().decode("utf-8-sig")
    except urllib.error.HTTPError as exc:
        raise MarketSourceError(
            6,
            "official_us_http_error",
            "Official US close source rejected the request",
            {"source": source, "http_status": exc.code},
        ) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise MarketSourceError(
            6,
            "official_us_unavailable",
            "Official US close source is unavailable",
            {"source": source},
        ) from exc
    except UnicodeDecodeError as exc:
        raise MarketSourceError(
            6,
            "official_us_invalid_response",
            "Official US close source returned invalid text",
            {"source": source},
        ) from exc
    try:
        rows = list(csv.DictReader(io.StringIO(document)))
    except csv.Error as exc:
        raise MarketSourceError(
            6,
            "official_us_invalid_response",
            "Official US close source returned invalid CSV",
            {"source": source},
        ) from exc
    if not rows:
        raise MarketSourceError(
            4,
            "official_us_empty_dataset",
            "Official US close source returned no observations",
            {"source": source},
        )
    return rows


def fetch_official_us_risk_daily(
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Fetch complete S&P 500, Nasdaq Composite, and VIX daily closes."""

    if end_date < start_date:
        raise MarketSourceError(
            2,
            "invalid_date_range",
            "End date cannot precede start date",
        )

    def fred_series(series_id: str) -> dict[str, float]:
        query = urllib.parse.urlencode(
            {
                "id": series_id,
                "cosd": start_date.isoformat(),
                "coed": end_date.isoformat(),
            }
        )
        request = urllib.request.Request(
            f"{FRED_GRAPH_CSV_URL}?{query}",
            headers={
                "Accept": "text/csv",
                "User-Agent": "AI-Quant-Lab-Market-Tool/1",
            },
        )
        values: dict[str, float] = {}
        for row in _fetch_csv(request, f"fred:{series_id}"):
            day_text = str(
                row.get("observation_date") or row.get("DATE") or ""
            ).strip()
            raw_value = str(row.get(series_id, "")).strip()
            try:
                day = date.fromisoformat(day_text)
                value = float(raw_value)
            except (ValueError, TypeError):
                continue
            if start_date <= day <= end_date and value > 0:
                values[day.isoformat()] = value
        return values

    sp500_values = fred_series("SP500")
    nasdaq_values = fred_series("NASDAQCOM")

    vix_request = urllib.request.Request(
        CBOE_VIX_HISTORY_URL,
        headers={
            "Accept": "text/csv",
            "User-Agent": "AI-Quant-Lab-Market-Tool/1",
        },
    )
    vix_values: dict[str, float] = {}
    for raw_row in _fetch_csv(vix_request, "cboe:VIX"):
        row = {str(key).strip(): value for key, value in raw_row.items()}
        try:
            day = datetime.strptime(str(row.get("DATE", "")).strip(), "%m/%d/%Y").date()
            value = float(str(row.get("CLOSE", "")).strip())
        except (ValueError, TypeError):
            continue
        if start_date <= day <= end_date and value > 0:
            vix_values[day.isoformat()] = value

    complete_dates = sorted(set(sp500_values) & set(nasdaq_values) & set(vix_values))
    if not complete_dates:
        raise MarketSourceError(
            4,
            "official_us_complete_intersection_empty",
            "Official US close sources have no complete intersecting observations",
        )
    return [
        {
            "date": day_text,
            "sp500_close": sp500_values[day_text],
            "nasdaq_close": nasdaq_values[day_text],
            "vix_close": vix_values[day_text],
            "observation_status": "complete",
        }
        for day_text in complete_dates
    ]


def fetch_finmind_futures_daily(
    token: str,
    product: str,
    start_date: date,
    end_date: date,
    *,
    expected_fields: Iterable[str],
) -> list[dict[str, Any]]:
    """取得並驗證 FinMind futures daily 的來源回應。"""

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
        raise MarketSourceError(
            6,
            "finmind_http_error",
            "FinMind 服務拒絕請求",
            {"http_status": exc.code},
        ) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise MarketSourceError(6, "finmind_unavailable", "無法連線 FinMind 服務") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MarketSourceError(
            6,
            "finmind_invalid_response",
            "FinMind 回應不是有效 JSON",
        ) from exc

    if not isinstance(payload, dict):
        raise MarketSourceError(6, "finmind_invalid_response", "FinMind 回應格式不是物件")
    rows = payload.get("data")
    if not isinstance(rows, list):
        raise MarketSourceError(
            6,
            "finmind_invalid_response",
            "FinMind 未回傳 data 陣列",
        )
    if not rows:
        raise MarketSourceError(4, "empty_dataset", "FinMind 查詢結果沒有資料")
    if not all(isinstance(row, dict) for row in rows):
        raise MarketSourceError(4, "invalid_dataset", "FinMind 資料列格式錯誤")

    missing = set(expected_fields) - set(rows[0])
    if missing:
        raise MarketSourceError(
            4,
            "schema_mismatch",
            "FinMind 資料欄位與契約不符",
            {"missing_fields": sorted(missing)},
        )
    return rows


def fetch_finmind_all_stock_daily(
    token: str,
    trading_date: date,
) -> list[dict[str, Any]]:
    """Fetch one Sponsor all-stock daily snapshot without current-list joins."""

    query = urllib.parse.urlencode(
        {
            "dataset": "TaiwanStockPrice",
            "start_date": trading_date.isoformat(),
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
    payload: Any = None
    for attempt in range(1, 4):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                payload = json.loads(response.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as exc:
            raise MarketSourceError(
                6,
                "finmind_http_error",
                "FinMind 服務拒絕全市場日資料請求",
                {"http_status": exc.code},
            ) from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            if attempt < 3:
                time.sleep(0.5 * attempt)
                continue
            raise MarketSourceError(
                6,
                "finmind_unavailable",
                "無法連線 FinMind 全市場日資料服務",
                {"date": trading_date.isoformat(), "attempts": attempt},
            ) from exc
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MarketSourceError(
                6,
                "finmind_invalid_response",
                "FinMind 全市場日資料回應不是有效 JSON",
            ) from exc

    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise MarketSourceError(
            6,
            "finmind_invalid_response",
            "FinMind 全市場日資料未回傳 data 陣列",
        )
    if not rows:
        raise MarketSourceError(
            4,
            "empty_dataset",
            "FinMind 指定日期沒有全市場股票資料",
        )
    required_fields = {
        "date",
        "stock_id",
        "Trading_Volume",
        "Trading_money",
        "open",
        "max",
        "min",
        "close",
        "spread",
        "Trading_turnover",
    }
    numeric_fields = required_fields - {"date", "stock_id"}
    seen_stock_ids: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            raise MarketSourceError(4, "invalid_dataset", "FinMind 資料列格式錯誤")
        missing = required_fields - set(row)
        if missing:
            raise MarketSourceError(
                4,
                "schema_mismatch",
                "FinMind 全市場日資料欄位與契約不符",
                {"missing_fields": sorted(missing)},
            )
        if row["date"] != trading_date.isoformat():
            raise MarketSourceError(
                4,
                "date_mismatch",
                "FinMind 全市場日資料包含非指定日期",
            )
        stock_id = str(row["stock_id"]).strip()
        if not stock_id or stock_id in seen_stock_ids:
            raise MarketSourceError(
                4,
                "stock_identity_invalid",
                "FinMind 全市場日資料的股票代碼空白或重複",
            )
        seen_stock_ids.add(stock_id)
        for field in numeric_fields:
            value = row[field]
            if isinstance(value, bool):
                raise MarketSourceError(4, "numeric_value_invalid", f"{field} 不是有效數值")
            try:
                number = float(value)
            except (TypeError, ValueError) as exc:
                raise MarketSourceError(
                    4,
                    "numeric_value_invalid",
                    f"{field} 不是有效數值",
                ) from exc
            if not math.isfinite(number):
                raise MarketSourceError(4, "numeric_value_invalid", f"{field} 不是有限數值")
            if field in {"Trading_Volume", "Trading_money", "Trading_turnover"} and number < 0:
                raise MarketSourceError(4, "numeric_value_invalid", f"{field} 不得為負數")
    return rows


def fetch_finmind_option_daily(
    token: str,
    product: str,
    start_date: date,
    end_date: date,
    *,
    expected_fields: Iterable[str],
) -> list[dict[str, Any]]:
    """取得 FinMind option daily 原始來源回應；領域驗證留在 Market CLI。"""

    query = urllib.parse.urlencode(
        {
            "dataset": "TaiwanOptionDaily",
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
        raise MarketSourceError(
            6,
            "finmind_http_error",
            "FinMind 服務拒絕選擇權日資料請求",
            {"http_status": exc.code},
        ) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise MarketSourceError(
            6,
            "finmind_unavailable",
            "無法連線 FinMind 選擇權日資料服務",
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MarketSourceError(
            6,
            "finmind_invalid_response",
            "FinMind 選擇權日資料回應不是有效 JSON",
        ) from exc

    if not isinstance(payload, dict):
        raise MarketSourceError(6, "finmind_invalid_response", "FinMind 回應格式不是物件")
    rows = payload.get("data")
    if not isinstance(rows, list):
        raise MarketSourceError(6, "finmind_invalid_response", "FinMind 未回傳 data 陣列")
    if not rows:
        raise MarketSourceError(4, "empty_dataset", "FinMind 查詢結果沒有選擇權資料")
    if not all(isinstance(row, dict) for row in rows):
        raise MarketSourceError(4, "invalid_dataset", "FinMind 選擇權資料列格式錯誤")
    missing = set(expected_fields) - set(rows[0])
    if missing:
        raise MarketSourceError(
            4,
            "schema_mismatch",
            "FinMind 選擇權資料欄位與契約不符",
            {"missing_fields": sorted(missing)},
        )
    return rows


def fetch_finmind_margin_maintenance_all(
    token: str,
    trading_date: date,
    *,
    expected_fields: Iterable[str],
) -> list[dict[str, Any]]:
    """Fetch one Sponsor all-market margin-maintenance observation day."""

    query = urllib.parse.urlencode(
        {
            "dataset": "TaiwanStockMarginMaintenance",
            "start_date": trading_date.isoformat(),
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
        raise MarketSourceError(
            6,
            "finmind_http_error",
            "FinMind rejected the all-market margin-maintenance request",
            {"http_status": exc.code},
        ) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise MarketSourceError(
            6,
            "finmind_unavailable",
            "FinMind margin-maintenance data is unavailable",
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MarketSourceError(
            6,
            "finmind_invalid_response",
            "FinMind margin-maintenance response is not valid JSON",
        ) from exc
    if not isinstance(payload, dict):
        raise MarketSourceError(6, "finmind_invalid_response", "FinMind response is not an object")
    rows = payload.get("data")
    if not isinstance(rows, list):
        raise MarketSourceError(6, "finmind_invalid_response", "FinMind did not return a data array")
    if not rows:
        raise MarketSourceError(4, "empty_dataset", "FinMind returned no margin-maintenance rows")
    if not all(isinstance(row, dict) for row in rows):
        raise MarketSourceError(4, "invalid_dataset", "FinMind margin-maintenance rows are invalid")
    missing = set(expected_fields) - set(rows[0])
    if missing:
        raise MarketSourceError(
            4,
            "schema_mismatch",
            "FinMind margin-maintenance fields do not match the contract",
            {"missing_fields": sorted(missing)},
        )
    return rows


def fetch_finmind_securities_lending_all(
    token: str,
    trading_date: date,
    *,
    expected_fields: Iterable[str],
) -> list[dict[str, Any]]:
    """Fetch one all-market securities-lending transaction day."""

    query = urllib.parse.urlencode(
        {
            "dataset": "TaiwanStockSecuritiesLending",
            "start_date": trading_date.isoformat(),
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
        raise MarketSourceError(
            6,
            "finmind_http_error",
            "FinMind rejected the all-market securities-lending request",
            {"http_status": exc.code},
        ) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise MarketSourceError(
            6,
            "finmind_unavailable",
            "FinMind securities-lending data is unavailable",
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MarketSourceError(
            6,
            "finmind_invalid_response",
            "FinMind securities-lending response is not valid JSON",
        ) from exc
    if not isinstance(payload, dict):
        raise MarketSourceError(6, "finmind_invalid_response", "FinMind response is not an object")
    rows = payload.get("data")
    if not isinstance(rows, list):
        raise MarketSourceError(6, "finmind_invalid_response", "FinMind did not return a data array")
    if not rows:
        raise MarketSourceError(4, "empty_dataset", "FinMind returned no securities-lending rows")
    if not all(isinstance(row, dict) for row in rows):
        raise MarketSourceError(4, "invalid_dataset", "FinMind securities-lending rows are invalid")
    missing = set(expected_fields) - set(rows[0])
    if missing:
        raise MarketSourceError(
            4,
            "schema_mismatch",
            "FinMind securities-lending fields do not match the contract",
            {"missing_fields": sorted(missing)},
        )
    return rows


def fetch_finmind_dealer_trading_volume(
    token: str,
    *,
    dataset: str,
    product_id: str,
    start_date: date,
    end_date: date,
    expected_fields: Iterable[str],
) -> list[dict[str, Any]]:
    """Fetch dealer-level futures or options volume for one exact product."""

    allowed = {
        "TaiwanFuturesDealerTradingVolumeDaily": "TX",
        "TaiwanOptionDealerTradingVolumeDaily": "TXO",
    }
    if allowed.get(dataset) != product_id or end_date < start_date:
        raise MarketSourceError(2, "dealer_volume_request_invalid", "Dealer-volume request is invalid")
    query = urllib.parse.urlencode(
        {
            "dataset": dataset,
            "data_id": product_id,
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
        raise MarketSourceError(6, "finmind_http_error", "FinMind rejected dealer-volume request", {"http_status": exc.code}) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise MarketSourceError(6, "finmind_unavailable", "FinMind dealer-volume data is unavailable") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MarketSourceError(6, "finmind_invalid_response", "FinMind dealer-volume response is not valid JSON") from exc
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise MarketSourceError(6, "finmind_invalid_response", "FinMind did not return a data array")
    if not rows:
        raise MarketSourceError(4, "empty_dataset", "FinMind returned no dealer-volume rows")
    if not all(isinstance(row, dict) for row in rows):
        raise MarketSourceError(4, "invalid_dataset", "FinMind dealer-volume rows are invalid")
    missing = set(expected_fields) - set(rows[0])
    if missing:
        raise MarketSourceError(4, "schema_mismatch", "FinMind dealer-volume fields do not match contract", {"missing_fields": sorted(missing)})
    return rows


def fetch_finmind_futures_tick(token: str, futures_id: str, trading_date: date, expected_fields: Iterable[str]) -> list[dict[str, Any]]:
    query = urllib.parse.urlencode({"dataset": "TaiwanFuturesTick", "data_id": futures_id, "start_date": trading_date.isoformat()})
    request = urllib.request.Request(f"{FINMIND_API}?{query}", headers={"Authorization": f"Bearer {token}", "Accept": "application/json", "User-Agent": "AI-Quant-Lab-Market-Tool/1"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise MarketSourceError(6, "finmind_http_error", "FinMind rejected futures-tick request", {"http_status": exc.code}) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise MarketSourceError(6, "finmind_unavailable", "FinMind futures-tick data is unavailable") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MarketSourceError(6, "finmind_invalid_response", "FinMind futures-tick response is not valid JSON") from exc
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not rows:
        raise MarketSourceError(4, "empty_dataset", "FinMind returned no futures-tick rows")
    if not all(isinstance(row, dict) for row in rows):
        raise MarketSourceError(4, "invalid_dataset", "FinMind futures-tick rows are invalid")
    missing = set(expected_fields) - set(rows[0])
    if missing:
        raise MarketSourceError(4, "schema_mismatch", "FinMind futures-tick fields do not match contract", {"missing_fields": sorted(missing)})
    return rows


def fetch_finmind_loan_collateral_all(token: str, trading_date: date) -> list[dict[str, Any]]:
    query = urllib.parse.urlencode({"dataset": "TaiwanStockLoanCollateralBalance", "start_date": trading_date.isoformat()})
    request = urllib.request.Request(f"{FINMIND_API}?{query}", headers={"Authorization": f"Bearer {token}", "Accept": "application/json", "User-Agent": "AI-Quant-Lab-Market-Tool/1"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response: payload=json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc: raise MarketSourceError(6,"finmind_http_error","FinMind rejected loan-collateral request",{"http_status":exc.code}) from exc
    except (urllib.error.URLError, TimeoutError) as exc: raise MarketSourceError(6,"finmind_unavailable","FinMind loan-collateral data is unavailable") from exc
    except (UnicodeDecodeError,json.JSONDecodeError) as exc: raise MarketSourceError(6,"finmind_invalid_response","FinMind loan-collateral response is invalid") from exc
    rows=payload.get("data") if isinstance(payload,dict) else None
    if not isinstance(rows,list) or not rows: raise MarketSourceError(4,"empty_dataset","FinMind returned no loan-collateral rows")
    if not all(isinstance(row,dict) for row in rows): raise MarketSourceError(4,"invalid_dataset","FinMind loan-collateral rows are invalid")
    return rows


def fetch_finmind_taiex_price_index(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Fetch the TAIEX price index daily OHLC (not the total-return index)."""

    if end_date < start_date:
        raise MarketSourceError(2, "invalid_date_range", "End date cannot precede start date")
    query = urllib.parse.urlencode(
        {
            "dataset": "TaiwanStockPrice",
            "data_id": "TAIEX",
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
        with urllib.request.urlopen(request, timeout=60) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise MarketSourceError(
            6, "finmind_http_error", "FinMind rejected the TAIEX price index request", {"http_status": exc.code}
        ) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise MarketSourceError(6, "finmind_unavailable", "FinMind TAIEX price index data is unavailable") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MarketSourceError(6, "finmind_invalid_response", "FinMind TAIEX price index response is not valid JSON") from exc
    if not isinstance(payload, dict) or payload.get("status") != 200 or payload.get("msg") != "success":
        raise MarketSourceError(4, "finmind_taiex_price_provider_error", "FinMind TAIEX price index request did not succeed")
    rows = payload.get("data")
    if not isinstance(rows, list) or not rows:
        raise MarketSourceError(4, "finmind_taiex_price_empty", "FinMind returned no TAIEX price index observations")
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        try:
            row_date = date.fromisoformat(str(row["date"]))
            series = str(row["stock_id"])
            values = {key: float(row[source]) for key, source in (("open", "open"), ("high", "max"), ("low", "min"), ("close", "close"))}
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise MarketSourceError(
                4, "finmind_taiex_price_schema_mismatch", "FinMind TAIEX price index row violates its contract"
            ) from exc
        if (
            series != "TAIEX"
            or not all(math.isfinite(value) and value > 0 for value in values.values())
            or values["low"] > min(values["open"], values["close"])
            or values["high"] < max(values["open"], values["close"])
        ):
            raise MarketSourceError(
                4, "finmind_taiex_price_invalid", "FinMind TAIEX price index row is invalid", {"date": row_date.isoformat()}
            )
        if not start_date <= row_date <= end_date:
            raise MarketSourceError(
                4, "finmind_taiex_price_date_out_of_range", "FinMind TAIEX price index date is outside the request", {"date": row_date.isoformat()}
            )
        day_text = row_date.isoformat()
        if day_text in result:
            raise MarketSourceError(
                4, "finmind_taiex_price_duplicate", "FinMind TAIEX price index contains a duplicate date", {"date": day_text}
            )
        result[day_text] = {
            "date": day_text,
            "series": "TAIEX",
            "scope": "taiex_price_index",
            **values,
            "observation_status": "complete",
        }
    return [result[key] for key in sorted(result)]


def fetch_finmind_taiex_tpex_total_return(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Fetch exact paired TAIEX and TPEx total-return index observations."""

    if end_date < start_date:
        raise MarketSourceError(2, "invalid_date_range", "End date cannot precede start date")

    series_by_id: dict[str, dict[str, float]] = {}
    for series_id in ("TAIEX", "TPEx"):
        query = urllib.parse.urlencode(
            {
                "dataset": "TaiwanStockTotalReturnIndex",
                "data_id": series_id,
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
            raise MarketSourceError(
                6,
                "finmind_http_error",
                "FinMind rejected the total-return index request",
                {"http_status": exc.code, "series": series_id},
            ) from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise MarketSourceError(
                6,
                "finmind_unavailable",
                "FinMind total-return index data is unavailable",
                {"series": series_id},
            ) from exc
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MarketSourceError(
                6,
                "finmind_invalid_response",
                "FinMind total-return index response is not valid JSON",
                {"series": series_id},
            ) from exc

        if (
            not isinstance(payload, dict)
            or payload.get("status") != 200
            or payload.get("msg") != "success"
        ):
            raise MarketSourceError(
                4,
                "finmind_total_return_provider_error",
                "FinMind total-return index request did not succeed",
                {"series": series_id},
            )
        rows = payload.get("data")
        if not isinstance(rows, list) or not rows:
            raise MarketSourceError(
                4,
                "finmind_total_return_empty",
                "FinMind returned no total-return index observations",
                {"series": series_id},
            )
        values: dict[str, float] = {}
        for row in rows:
            if not isinstance(row, dict):
                raise MarketSourceError(
                    4,
                    "finmind_total_return_schema_mismatch",
                    "FinMind total-return index row is invalid",
                    {"series": series_id},
                )
            try:
                row_date = date.fromisoformat(str(row["date"]))
                row_series = str(row["stock_id"])
                value = float(row["price"])
            except (KeyError, TypeError, ValueError) as exc:
                raise MarketSourceError(
                    4,
                    "finmind_total_return_schema_mismatch",
                    "FinMind total-return index row violates its contract",
                    {"series": series_id},
                ) from exc
            if row_series != series_id or not math.isfinite(value) or value <= 0:
                raise MarketSourceError(
                    4,
                    "finmind_total_return_invalid",
                    "FinMind total-return index identity and price must be valid",
                    {"series": series_id, "date": row_date.isoformat()},
                )
            if not start_date <= row_date <= end_date:
                raise MarketSourceError(
                    4,
                    "finmind_total_return_date_out_of_range",
                    "FinMind total-return index date is outside the request",
                    {"series": series_id, "date": row_date.isoformat()},
                )
            day_text = row_date.isoformat()
            if day_text in values:
                raise MarketSourceError(
                    4,
                    "finmind_total_return_duplicate",
                    "FinMind total-return index contains a duplicate date",
                    {"series": series_id, "date": day_text},
                )
            values[day_text] = value
        series_by_id[series_id] = values

    taiex_dates = set(series_by_id["TAIEX"])
    tpex_dates = set(series_by_id["TPEx"])
    if taiex_dates != tpex_dates:
        raise MarketSourceError(
            4,
            "finmind_total_return_pair_incomplete",
            "TAIEX and TPEx total-return dates do not match exactly",
            {
                "taiex_only": sorted(taiex_dates - tpex_dates),
                "tpex_only": sorted(tpex_dates - taiex_dates),
            },
        )
    return [
        {
            "date": day_text,
            "market": "TAIWAN",
            "scope": "taiex_tpex_total_return_indices",
            "taiex_total_return_index": series_by_id["TAIEX"][day_text],
            "tpex_total_return_index": series_by_id["TPEx"][day_text],
            "observation_status": "complete",
            "decision_usable_from": "next_trading_day_only",
        }
        for day_text in sorted(taiex_dates)
    ]


def fetch_finmind_government_bank_buy_sell_support(
    token: str,
    observation_date: date,
) -> dict[str, Any] | None:
    """Fetch and aggregate one exact government-bank market observation."""

    query = urllib.parse.urlencode(
        {
            "dataset": "TaiwanStockGovernmentBankBuySell",
            "start_date": observation_date.isoformat(),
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
        raise MarketSourceError(
            6,
            "finmind_http_error",
            "FinMind rejected the government-bank request",
            {"http_status": exc.code, "date": observation_date.isoformat()},
        ) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise MarketSourceError(
            6,
            "finmind_unavailable",
            "FinMind government-bank data is unavailable",
            {"date": observation_date.isoformat()},
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MarketSourceError(
            6,
            "finmind_invalid_response",
            "FinMind government-bank response is not valid JSON",
            {"date": observation_date.isoformat()},
        ) from exc
    if (
        not isinstance(payload, dict)
        or payload.get("status") != 200
        or payload.get("msg") != "success"
        or not isinstance(payload.get("data"), list)
    ):
        raise MarketSourceError(
            4,
            "finmind_government_bank_provider_error",
            "FinMind government-bank request did not succeed",
            {"date": observation_date.isoformat()},
        )
    rows = payload["data"]
    if not rows:
        return None

    total_buy_amount = 0.0
    total_sell_amount = 0.0
    total_buy_shares = 0.0
    total_sell_shares = 0.0
    securities: set[str] = set()
    banks: set[str] = set()
    seen_identities: set[tuple[str, str, str]] = set()
    for row in rows:
        try:
            row_date = date.fromisoformat(str(row["date"]))
            stock_id = str(row["stock_id"]).strip()
            bank_name = str(row["bank_name"]).strip()
            buy_amount = float(row["buy_amount"])
            sell_amount = float(row["sell_amount"])
            buy_shares = float(row["buy"])
            sell_shares = float(row["sell"])
        except (KeyError, TypeError, ValueError) as exc:
            raise MarketSourceError(
                4,
                "finmind_government_bank_schema_mismatch",
                "FinMind government-bank row violates its contract",
                {"date": observation_date.isoformat()},
            ) from exc
        numeric_values = (buy_amount, sell_amount, buy_shares, sell_shares)
        if (
            row_date != observation_date
            or not stock_id
            or not bank_name
            or any(not math.isfinite(value) or value < 0 for value in numeric_values)
        ):
            raise MarketSourceError(
                4,
                "finmind_government_bank_row_invalid",
                "FinMind government-bank row identity and values must be valid",
                {"date": observation_date.isoformat()},
            )
        identity = (row_date.isoformat(), stock_id, bank_name)
        if identity in seen_identities:
            raise MarketSourceError(
                4,
                "finmind_government_bank_duplicate",
                "FinMind government-bank data contains a duplicate identity",
                {
                    "date": observation_date.isoformat(),
                    "stock_id": stock_id,
                    "bank_name": bank_name,
                },
            )
        seen_identities.add(identity)
        securities.add(stock_id)
        banks.add(bank_name)
        total_buy_amount += buy_amount
        total_sell_amount += sell_amount
        total_buy_shares += buy_shares
        total_sell_shares += sell_shares

    return {
        "date": observation_date.isoformat(),
        "market": "TAIWAN_MIXED",
        "scope": "government_bank_all_provider_rows",
        "total_buy_amount_twd": total_buy_amount,
        "total_sell_amount_twd": total_sell_amount,
        "net_buy_amount_twd": total_buy_amount - total_sell_amount,
        "total_buy_shares": total_buy_shares,
        "total_sell_shares": total_sell_shares,
        "net_buy_shares": total_buy_shares - total_sell_shares,
        "provider_row_count": len(rows),
        "distinct_security_count": len(securities),
        "distinct_bank_count": len(banks),
        "observation_status": "complete",
        "decision_usable_from": "next_trading_day_only",
    }


def fetch_finmind_all_stock_market_value(
    token: str,
    observation_date: date,
) -> list[dict[str, Any]]:
    """Fetch one Sponsor all-market market-value snapshot."""

    query = urllib.parse.urlencode(
        {
            "dataset": "TaiwanStockMarketValue",
            "start_date": observation_date.isoformat(),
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
        raise MarketSourceError(
            6,
            "finmind_http_error",
            "FinMind rejected the all-market market-value request",
            {"http_status": exc.code, "date": observation_date.isoformat()},
        ) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise MarketSourceError(
            6,
            "finmind_unavailable",
            "FinMind all-market market-value data is unavailable",
            {"date": observation_date.isoformat()},
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MarketSourceError(
            6,
            "finmind_invalid_response",
            "FinMind all-market market-value response is not valid JSON",
            {"date": observation_date.isoformat()},
        ) from exc
    if (
        not isinstance(payload, dict)
        or payload.get("status") != 200
        or payload.get("msg") != "success"
        or not isinstance(payload.get("data"), list)
    ):
        raise MarketSourceError(
            4,
            "finmind_market_value_provider_error",
            "FinMind all-market market-value request did not succeed",
            {"date": observation_date.isoformat()},
        )
    rows = payload["data"]
    seen_stock_ids: set[str] = set()
    validated_rows: list[dict[str, Any]] = []
    for row in rows:
        try:
            row_date = date.fromisoformat(str(row["date"]))
            stock_id = str(row["stock_id"]).strip()
        except (KeyError, TypeError, ValueError) as exc:
            raise MarketSourceError(
                4,
                "finmind_market_value_schema_mismatch",
                "FinMind all-market market-value row violates its contract",
                {"date": observation_date.isoformat()},
            ) from exc
        if row_date != observation_date or not stock_id:
            raise MarketSourceError(
                4,
                "finmind_market_value_row_invalid",
                "FinMind all-market market-value identity and value must be valid",
                {"date": observation_date.isoformat(), "stock_id": stock_id},
            )
        if not re.fullmatch(r"[1-9][0-9]{3}", stock_id):
            continue
        try:
            market_value = float(row["market_value"])
        except (KeyError, TypeError, ValueError) as exc:
            raise MarketSourceError(
                4,
                "finmind_market_value_schema_mismatch",
                "FinMind all-market market-value row violates its contract",
                {"date": observation_date.isoformat(), "stock_id": stock_id},
            ) from exc
        if stock_id in seen_stock_ids:
            raise MarketSourceError(
                4,
                "finmind_market_value_row_invalid",
                "FinMind all-market market-value identity and value must be valid",
                {
                    "date": observation_date.isoformat(),
                    "stock_id": stock_id,
                    "reason": "duplicate_four_digit_stock_id",
                },
            )
        seen_stock_ids.add(stock_id)
        if not math.isfinite(market_value):
            raise MarketSourceError(
                4,
                "finmind_market_value_row_invalid",
                "FinMind all-market market-value identity and value must be valid",
                {
                    "date": observation_date.isoformat(),
                    "stock_id": stock_id,
                    "reason": "nonfinite_market_value",
                },
            )
        if market_value <= 0:
            continue
        validated_rows.append(row)
    return validated_rows


def fetch_finmind_market_cap_narrow_leadership(
    token: str,
    observation_date: date,
    *,
    minimum_joined_security_count: int = 500,
) -> dict[str, Any] | None:
    """Aggregate same-day four-digit price and market-value leadership."""

    try:
        price_rows = fetch_finmind_all_stock_daily(token, observation_date)
    except MarketSourceError as exc:
        if exc.error_code == "empty_dataset":
            return None
        raise
    market_value_rows = fetch_finmind_all_stock_market_value(token, observation_date)
    if not market_value_rows:
        return None
    price_by_id = {
        str(row["stock_id"]): row
        for row in price_rows
        if re.fullmatch(r"[1-9][0-9]{3}", str(row["stock_id"]))
    }
    market_value_by_id = {
        str(row["stock_id"]): float(row["market_value"])
        for row in market_value_rows
        if re.fullmatch(r"[1-9][0-9]{3}", str(row["stock_id"]))
    }
    joined_returns: list[tuple[float, float]] = []
    for stock_id in sorted(set(price_by_id) & set(market_value_by_id)):
        row = price_by_id[stock_id]
        open_price = float(row["open"])
        close_price = float(row["close"])
        if open_price <= 0 or close_price <= 0:
            continue
        joined_returns.append(
            (close_price / open_price - 1.0, market_value_by_id[stock_id])
        )
    if len(joined_returns) < minimum_joined_security_count:
        raise MarketSourceError(
            4,
            "finmind_market_cap_join_insufficient",
            "FinMind market-cap leadership join has too few eligible securities",
            {
                "date": observation_date.isoformat(),
                "joined_security_count": len(joined_returns),
                "minimum_joined_security_count": minimum_joined_security_count,
            },
        )
    total_market_value = sum(value for _, value in joined_returns)
    weighted_return = sum(
        security_return * market_value
        for security_return, market_value in joined_returns
    ) / total_market_value
    return {
        "date": observation_date.isoformat(),
        "market": "TAIWAN_MIXED",
        "scope": "numeric_four_digit_same_day_join",
        "market_cap_weighted_intraday_return": weighted_return,
        "cross_sectional_median_intraday_return": statistics.median(
            security_return for security_return, _ in joined_returns
        ),
        "joined_security_count": len(joined_returns),
        "total_market_value_twd": total_market_value,
        "largest_security_weight": max(
            market_value for _, market_value in joined_returns
        ) / total_market_value,
        "observation_status": "complete",
        "decision_usable_from": "next_trading_day_only",
    }


def fetch_finmind_all_stock_holding_shares(
    token: str,
    observation_date: date,
) -> list[dict[str, Any]]:
    """Fetch one Sponsor all-market shareholder-distribution snapshot."""

    query = urllib.parse.urlencode(
        {
            "dataset": "TaiwanStockHoldingSharesPer",
            "start_date": observation_date.isoformat(),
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
        raise MarketSourceError(
            6,
            "finmind_http_error",
            "FinMind rejected the all-market holding-distribution request",
            {"http_status": exc.code},
        ) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise MarketSourceError(
            6,
            "finmind_unavailable",
            "FinMind all-market holding-distribution service is unavailable",
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MarketSourceError(
            6,
            "finmind_invalid_response",
            "FinMind holding-distribution response is not valid JSON",
        ) from exc

    provider_status = payload.get("status") if isinstance(payload, dict) else None
    if provider_status not in (None, 200, "200"):
        raise MarketSourceError(
            6,
            "finmind_provider_error",
            "FinMind reported an unsuccessful holding-distribution response",
            {"provider_status": provider_status},
        )
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise MarketSourceError(
            6,
            "finmind_invalid_response",
            "FinMind holding-distribution response has no data array",
        )
    if not rows:
        raise MarketSourceError(
            4,
            "empty_dataset",
            "FinMind returned no holding-distribution rows for the requested date",
        )
    return rows


def fetch_finmind_four_digit_large_holder_share(
    token: str,
    observation_date: date,
) -> list[dict[str, Any]]:
    """Aggregate unambiguous greater-than-400k shareholder bands per security."""

    rows = fetch_finmind_all_stock_holding_shares(token, observation_date)
    required_fields = {
        "date",
        "stock_id",
        "HoldingSharesLevel",
        "people",
        "percent",
        "unit",
    }
    by_stock: dict[str, dict[str, Any]] = {}
    seen: set[tuple[str, str]] = set()

    def exact_nonnegative_integer(
        value: Any,
        field: str,
        stock_id: str,
        *,
        allow_negative: bool = False,
    ) -> int:
        if isinstance(value, bool):
            raise MarketSourceError(4, "numeric_value_invalid", f"{field} is invalid")
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise MarketSourceError(4, "numeric_value_invalid", f"{field} is invalid") from exc
        if (
            not math.isfinite(number)
            or (number < 0 and not allow_negative)
            or not number.is_integer()
        ):
            raise MarketSourceError(
                4,
                "numeric_value_invalid",
                f"{field} is not a nonnegative integer",
                {"stock_id": stock_id},
            )
        return int(number)

    def category_lower_bound(category: str) -> int | None:
        normalized = category.replace(",", "").replace(" ", "")
        if normalized.lower() == "total":
            return None
        if normalized == "差異數調整（說明4）":
            return -1
        range_match = re.fullmatch(r"([0-9]+)-([0-9]+)", normalized)
        if range_match:
            lower = int(range_match.group(1))
            upper = int(range_match.group(2))
            if lower <= 0 or upper < lower:
                raise MarketSourceError(
                    4,
                    "holding_level_invalid",
                    "FinMind holding-share level has an invalid range",
                    {"holding_level": category},
                )
            return lower
        open_match = re.fullmatch(r"([0-9]+)(?:以上|\+)", normalized)
        if open_match:
            lower = int(open_match.group(1))
            if lower <= 0:
                raise MarketSourceError(
                    4,
                    "holding_level_invalid",
                    "FinMind holding-share level has an invalid lower bound",
                    {"holding_level": category},
                )
            return lower
        english_open_match = re.fullmatch(r"morethan([0-9]+)", normalized.lower())
        if english_open_match:
            lower = int(english_open_match.group(1))
            if lower <= 0:
                raise MarketSourceError(
                    4,
                    "holding_level_invalid",
                    "FinMind holding-share level has an invalid lower bound",
                    {"holding_level": category},
                )
            return lower
        raise MarketSourceError(
            4,
            "holding_level_unknown",
            "FinMind holding-share level is outside the frozen contract",
            {"holding_level": category},
        )

    for row in rows:
        if not isinstance(row, dict):
            raise MarketSourceError(4, "invalid_dataset", "FinMind row is not an object")
        missing = required_fields - set(row)
        if missing:
            raise MarketSourceError(
                4,
                "schema_mismatch",
                "FinMind holding-distribution fields do not match the contract",
                {"missing_fields": sorted(missing)},
            )
        if str(row["date"]).strip() != observation_date.isoformat():
            raise MarketSourceError(
                4,
                "date_mismatch",
                "FinMind holding-distribution row is outside the requested date",
            )
        stock_id = str(row["stock_id"]).strip()
        if re.fullmatch(r"[1-9][0-9]{3}", stock_id) is None:
            continue
        category = str(row["HoldingSharesLevel"]).strip()
        identity = (stock_id, category)
        if not category or identity in seen:
            raise MarketSourceError(
                4,
                "holding_level_identity_invalid",
                "FinMind returned an empty or duplicate holding-share level",
                {"stock_id": stock_id, "holding_level": category},
            )
        seen.add(identity)
        lower_bound = category_lower_bound(category)
        aggregate = by_stock.setdefault(
            stock_id,
            {
                "category_percent_total": 0.0,
                "distribution_adjustment_percent": 0.0,
                "adjustment_count": 0,
                "large_holder_percent": 0.0,
                "category_count": 0,
                "total_count": 0,
                "reported_total_percent": None,
            },
        )
        if lower_bound == -1:
            exact_nonnegative_integer(
                row["people"],
                "people",
                stock_id,
                allow_negative=True,
            )
            exact_nonnegative_integer(
                row["unit"],
                "unit",
                stock_id,
                allow_negative=True,
            )
            if isinstance(row["percent"], bool):
                raise MarketSourceError(4, "numeric_value_invalid", "percent is invalid")
            try:
                adjustment_percent = float(row["percent"])
            except (TypeError, ValueError) as exc:
                raise MarketSourceError(4, "numeric_value_invalid", "percent is invalid") from exc
            if not math.isfinite(adjustment_percent) or abs(adjustment_percent) > 100:
                raise MarketSourceError(
                    4,
                    "numeric_value_invalid",
                    "distribution adjustment percent is invalid",
                    {"stock_id": stock_id},
                )
            aggregate["adjustment_count"] += 1
            aggregate["distribution_adjustment_percent"] = adjustment_percent
            continue
        exact_nonnegative_integer(row["people"], "people", stock_id)
        exact_nonnegative_integer(row["unit"], "unit", stock_id)
        if isinstance(row["percent"], bool):
            raise MarketSourceError(4, "numeric_value_invalid", "percent is invalid")
        try:
            percent = float(row["percent"])
        except (TypeError, ValueError) as exc:
            raise MarketSourceError(4, "numeric_value_invalid", "percent is invalid") from exc
        if not math.isfinite(percent) or percent < 0 or percent > 100:
            raise MarketSourceError(
                4,
                "numeric_value_invalid",
                "percent is outside zero through one hundred",
                {"stock_id": stock_id},
            )
        if lower_bound is None:
            aggregate["total_count"] += 1
            aggregate["reported_total_percent"] = percent
            continue
        aggregate["category_count"] += 1
        aggregate["category_percent_total"] += percent
        if lower_bound > 400000:
            aggregate["large_holder_percent"] += percent

    normalized: list[dict[str, Any]] = []
    for stock_id, aggregate in sorted(by_stock.items()):
        category_total = float(aggregate["category_percent_total"])
        adjustment_percent = float(aggregate["distribution_adjustment_percent"])
        reconciled_total = category_total + adjustment_percent
        reported_total = aggregate["reported_total_percent"]
        if (
            aggregate["total_count"] != 1
            or aggregate["adjustment_count"] > 1
            or reported_total is None
            or not math.isclose(float(reported_total), 100.0, abs_tol=0.01)
            or not math.isclose(reconciled_total, 100.0, abs_tol=0.5)
            or not 0 <= float(aggregate["large_holder_percent"]) <= 100.5
        ):
            raise MarketSourceError(
                4,
                "holding_distribution_incomplete",
                "FinMind holding-share categories do not form one complete distribution",
                {
                    "stock_id": stock_id,
                    "category_percent_total": category_total,
                    "distribution_adjustment_percent": adjustment_percent,
                    "reconciled_percent_total": reconciled_total,
                },
            )
        normalized.append(
            {
                "date": observation_date.isoformat(),
                "market": "TAIWAN_MIXED",
                "scope": "numeric_four_digit_large_holder_share",
                "stock_id": stock_id,
                "large_holder_threshold_shares": 400000,
                "large_holder_percent": round(float(aggregate["large_holder_percent"]), 10),
                "distribution_adjustment_percent": round(adjustment_percent, 10),
                "holding_category_count": int(aggregate["category_count"]),
                "observation_status": "complete",
                "decision_usable_from": (
                    "after_two_calendar_days_then_next_complete_tx_observation"
                ),
            }
        )
    if len(normalized) < 100:
        raise MarketSourceError(
            4,
            "large_holder_universe_too_small",
            "FinMind holding-distribution date has fewer than 100 eligible securities",
            {"eligible_security_count": len(normalized)},
        )
    return normalized


def _twse_roc_date(value: Any) -> date:
    match = re.fullmatch(r"\s*(\d{2,3})/(\d{2})/(\d{2})\s*", str(value))
    if match is None:
        raise MarketSourceError(
            4,
            "twse_sector_total_return_schema_mismatch",
            "TWSE sector total-return date does not match the official contract",
        )
    try:
        return date(int(match.group(1)) + 1911, int(match.group(2)), int(match.group(3)))
    except ValueError as exc:
        raise MarketSourceError(
            4,
            "twse_sector_total_return_schema_mismatch",
            "TWSE sector total-return date is invalid",
        ) from exc


def _twse_positive_index(value: Any, field: str) -> float:
    try:
        result = float(str(value).replace(",", "").strip())
    except (TypeError, ValueError) as exc:
        raise MarketSourceError(
            4,
            "twse_sector_total_return_schema_mismatch",
            "TWSE sector total-return index is not numeric",
            {"field": field},
        ) from exc
    if not math.isfinite(result) or result <= 0:
        raise MarketSourceError(
            4,
            "twse_sector_total_return_invalid",
            "TWSE sector total-return index must be positive",
            {"field": field},
        )
    return result


def fetch_twse_sector_total_return(
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Fetch official monthly TWSE electronics and financial total-return indices."""

    if end_date < start_date:
        raise MarketSourceError(2, "invalid_date_range", "End date cannot precede start date")
    expected_fields = [
        "日　期",
        "電子類報酬指數",
        "半導體類報酬指數",
        "電腦及週邊設備類報酬指數",
        "光電類報酬指數",
        "通信網路類報酬指數",
        "電子零組件類報酬指數",
        "電子通路類報酬指數",
        "資訊服務類報酬指數",
        "其他電子類報酬指數",
        "金融保險類報酬指數",
    ]
    tls_context = ssl.create_default_context()
    tls_context.verify_flags &= ~ssl.VERIFY_X509_STRICT
    normalized_by_date: dict[date, dict[str, Any]] = {}
    month_cursor = date(start_date.year, start_date.month, 1)
    last_month = date(end_date.year, end_date.month, 1)
    request_index = 0
    while month_cursor <= last_month:
        if request_index:
            time.sleep(TWSE_REQUEST_INTERVAL_SECONDS)
        query = urllib.parse.urlencode(
            {"date": month_cursor.strftime("%Y%m%d"), "response": "json"}
        )
        request = urllib.request.Request(
            f"{TWSE_SECTOR_TOTAL_RETURN_URL}?{query}",
            headers={
                "Accept": "application/json",
                "User-Agent": "AI-Quant-Lab-Market-Tool/1",
            },
            method="GET",
        )
        payload = _fetch_twse_json(request, month_cursor, tls_context)
        if payload.get("stat") != "OK":
            month_cursor = _add_months(month_cursor, 1)
            request_index += 1
            continue
        if payload.get("fields") != expected_fields or not isinstance(payload.get("data"), list):
            raise MarketSourceError(
                4,
                "twse_sector_total_return_schema_mismatch",
                "TWSE response is missing the exact sector total-return table",
                {"month": month_cursor.strftime("%Y-%m")},
            )
        for raw_row in payload["data"]:
            if not isinstance(raw_row, list) or len(raw_row) != len(expected_fields):
                raise MarketSourceError(
                    4,
                    "twse_sector_total_return_schema_mismatch",
                    "TWSE sector total-return row does not match the official table",
                    {"month": month_cursor.strftime("%Y-%m")},
                )
            row_day = _twse_roc_date(raw_row[0])
            if row_day < start_date or row_day > end_date:
                continue
            if row_day in normalized_by_date:
                raise MarketSourceError(
                    4,
                    "twse_sector_total_return_duplicate",
                    "TWSE sector total-return response contains a duplicate date",
                    {"date": row_day.isoformat()},
                )
            normalized_by_date[row_day] = {
                "date": row_day.isoformat(),
                "market": "TWSE",
                "scope": "sector_total_return_indices",
                "electronic_total_return_index": _twse_positive_index(
                    raw_row[1], "電子類報酬指數"
                ),
                "financial_insurance_total_return_index": _twse_positive_index(
                    raw_row[10], "金融保險類報酬指數"
                ),
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            }
        month_cursor = _add_months(month_cursor, 1)
        request_index += 1
    if not normalized_by_date:
        raise MarketSourceError(
            4,
            "twse_sector_total_return_empty",
            "TWSE returned no complete sector total-return observations",
        )
    return [normalized_by_date[key] for key in sorted(normalized_by_date)]


def fetch_finmind_all_stock_institutional_daily(
    token: str,
    trading_date: date,
) -> list[dict[str, Any]]:
    """Fetch one Sponsor all-market institutional buy/sell snapshot."""

    query = urllib.parse.urlencode(
        {
            "dataset": "TaiwanStockInstitutionalInvestorsBuySell",
            "start_date": trading_date.isoformat(),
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
        raise MarketSourceError(
            6,
            "finmind_http_error",
            "FinMind rejected the all-market institutional request",
            {"http_status": exc.code},
        ) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise MarketSourceError(
            6,
            "finmind_unavailable",
            "FinMind all-market institutional service is unavailable",
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MarketSourceError(
            6,
            "finmind_invalid_response",
            "FinMind all-market institutional response is not valid JSON",
        ) from exc

    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise MarketSourceError(
            6,
            "finmind_invalid_response",
            "FinMind all-market institutional response has no data array",
        )
    if not rows:
        raise MarketSourceError(
            4,
            "empty_dataset",
            "FinMind returned no all-market institutional data for the date",
        )
    required_fields = {"date", "stock_id", "buy", "name", "sell"}
    seen: set[tuple[str, str]] = set()
    for row in rows:
        if not isinstance(row, dict):
            raise MarketSourceError(4, "invalid_dataset", "FinMind row is not an object")
        missing = required_fields - set(row)
        if missing:
            raise MarketSourceError(
                4,
                "schema_mismatch",
                "FinMind institutional fields do not match the contract",
                {"missing_fields": sorted(missing)},
            )
        if row["date"] != trading_date.isoformat():
            raise MarketSourceError(
                4,
                "date_mismatch",
                "FinMind institutional data contains a different date",
            )
        stock_id = str(row["stock_id"]).strip()
        investor_name = str(row["name"]).strip()
        identity = (stock_id, investor_name)
        if not stock_id or not investor_name or identity in seen:
            raise MarketSourceError(
                4,
                "institutional_identity_invalid",
                "FinMind stock and investor identity is blank or duplicated",
            )
        seen.add(identity)
        for field in ("buy", "sell"):
            value = row[field]
            if isinstance(value, bool):
                raise MarketSourceError(4, "numeric_value_invalid", f"{field} is invalid")
            try:
                number = float(value)
            except (TypeError, ValueError) as exc:
                raise MarketSourceError(4, "numeric_value_invalid", f"{field} is invalid") from exc
            if not math.isfinite(number) or number < 0:
                raise MarketSourceError(4, "numeric_value_invalid", f"{field} is invalid")
    return rows


def fetch_finmind_all_stock_day_trading(
    token: str,
    trading_date: date,
) -> list[dict[str, Any]]:
    """Fetch one Sponsor all-market day-trading snapshot."""

    query = urllib.parse.urlencode(
        {
            "dataset": "TaiwanStockDayTrading",
            "start_date": trading_date.isoformat(),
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
        raise MarketSourceError(
            6,
            "finmind_http_error",
            "FinMind rejected the all-market day-trading request",
            {"http_status": exc.code},
        ) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise MarketSourceError(
            6,
            "finmind_unavailable",
            "FinMind all-market day-trading service is unavailable",
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MarketSourceError(
            6,
            "finmind_invalid_response",
            "FinMind all-market day-trading response is not valid JSON",
        ) from exc

    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise MarketSourceError(
            6,
            "finmind_invalid_response",
            "FinMind all-market day-trading response has no data array",
        )
    if not rows:
        raise MarketSourceError(
            4,
            "empty_dataset",
            "FinMind returned no all-market day-trading data for the date",
        )
    required_fields = {
        "date",
        "stock_id",
        "Volume",
        "BuyAmount",
        "SellAmount",
    }
    seen_stock_ids: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            raise MarketSourceError(4, "invalid_dataset", "FinMind day-trading row is not an object")
        missing = required_fields - set(row)
        if missing:
            raise MarketSourceError(
                4,
                "schema_mismatch",
                "FinMind day-trading fields do not match the contract",
                {"missing_fields": sorted(missing)},
            )
        if row["date"] != trading_date.isoformat():
            raise MarketSourceError(4, "date_mismatch", "FinMind day-trading data contains a different date")
        stock_id = str(row["stock_id"]).strip()
        if not stock_id or stock_id in seen_stock_ids:
            raise MarketSourceError(4, "stock_identity_invalid", "FinMind day-trading stock identity is invalid")
        seen_stock_ids.add(stock_id)
        for field in ("Volume", "BuyAmount", "SellAmount"):
            value = row[field]
            if isinstance(value, bool):
                raise MarketSourceError(4, "numeric_value_invalid", f"{field} is invalid")
            try:
                number = float(value)
            except (TypeError, ValueError) as exc:
                raise MarketSourceError(4, "numeric_value_invalid", f"{field} is invalid") from exc
            if not math.isfinite(number) or number < 0 or not number.is_integer():
                raise MarketSourceError(4, "numeric_value_invalid", f"{field} is invalid")
    return rows


def fetch_finmind_four_digit_day_trading_counts(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Count four-digit securities with positive completed day-trading activity."""

    if end_date < start_date:
        raise MarketSourceError(2, "invalid_date_range", "End date cannot precede start date")
    request_days: list[date] = []
    current = start_date
    while current <= end_date:
        if current.weekday() < 5:
            request_days.append(current)
        current += timedelta(days=1)

    def one_day(trading_day: date) -> dict[str, Any] | None:
        try:
            rows = fetch_finmind_all_stock_day_trading(token, trading_day)
        except MarketSourceError as exc:
            if exc.error_code == "empty_dataset":
                return None
            raise
        participating = 0
        for row in rows:
            stock_id = str(row["stock_id"]).strip()
            if re.fullmatch(r"[1-9][0-9]{3}", stock_id) is None:
                continue
            volume = int(float(row["Volume"]))
            buy_amount = int(float(row["BuyAmount"]))
            sell_amount = int(float(row["SellAmount"]))
            activity_values = (volume, buy_amount, sell_amount)
            if any(value > 0 for value in activity_values) and min(activity_values) <= 0:
                raise MarketSourceError(
                    4,
                    "finmind_day_trading_value_invalid",
                    "FinMind day-trading activity has inconsistent positive Volume/BuyAmount/SellAmount",
                    {"date": trading_day.isoformat(), "stock_id": stock_id},
                )
            if volume > 0:
                participating += 1
        if participating < 100:
            raise MarketSourceError(
                4,
                "finmind_day_trading_coverage_invalid",
                "FinMind day-trading observation has insufficient four-digit coverage",
                {
                    "date": trading_day.isoformat(),
                    "day_trading_security_count": participating,
                },
            )
        return {
            "date": trading_day.isoformat(),
            "day_trading_security_count": participating,
        }

    if not request_days:
        raise MarketSourceError(4, "empty_dataset", "Requested range has no weekdays")
    normalized: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=min(8, len(request_days))) as executor:
        futures = {executor.submit(one_day, day): day for day in request_days}
        for future in as_completed(futures):
            row = future.result()
            if row is not None:
                normalized.append(row)
    normalized.sort(key=lambda row: row["date"])
    if not normalized:
        raise MarketSourceError(4, "empty_dataset", "FinMind returned no complete day-trading observations")
    return normalized


def fetch_finmind_four_digit_breadth(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Aggregate Sponsor all-security snapshots into a stable mixed-market breadth."""

    if end_date < start_date:
        raise MarketSourceError(2, "invalid_date_range", "End date cannot precede start date")
    request_days: list[date] = []
    current = start_date
    while current <= end_date:
        if current.weekday() < 5:
            request_days.append(current)
        current += timedelta(days=1)

    def one_day(trading_day: date) -> dict[str, Any] | None:
        try:
            rows = fetch_finmind_all_stock_daily(token, trading_day)
        except MarketSourceError as exc:
            if exc.error_code == "empty_dataset":
                return None
            raise
        advances = declines = unchanged = 0
        for row in rows:
            stock_id = str(row.get("stock_id", "")).strip()
            if re.fullmatch(r"[1-9][0-9]{3}", stock_id) is None:
                continue
            try:
                spread = float(row.get("spread"))
                close = float(row.get("close"))
            except (TypeError, ValueError) as exc:
                raise MarketSourceError(
                    4,
                    "finmind_four_digit_breadth_value_invalid",
                    "FinMind four-digit breadth contains an invalid price value",
                    {"date": trading_day.isoformat(), "stock_id": stock_id},
                ) from exc
            if not math.isfinite(spread) or not math.isfinite(close):
                raise MarketSourceError(
                    4,
                    "finmind_four_digit_breadth_value_invalid",
                    "FinMind four-digit breadth contains a non-finite price value",
                    {"date": trading_day.isoformat(), "stock_id": stock_id},
                )
            if spread > 0:
                advances += 1
            elif spread < 0:
                declines += 1
            elif close > 0:
                unchanged += 1
        if advances + declines <= 0:
            raise MarketSourceError(
                4,
                "finmind_four_digit_breadth_denominator_invalid",
                "FinMind four-digit breadth has no advancing or declining securities",
                {"date": trading_day.isoformat()},
            )
        return {
            "date": trading_day.isoformat(),
            "market": "TAIWAN_MIXED",
            "scope": "numeric_four_digit_equity_like",
            "advances": advances,
            "declines": declines,
            "unchanged": unchanged,
            "observation_status": "complete",
            "decision_usable_from": "next_trading_day_only",
        }

    if not request_days:
        raise MarketSourceError(4, "empty_dataset", "Requested range has no weekdays")
    normalized: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=min(8, len(request_days))) as executor:
        futures = {executor.submit(one_day, day): day for day in request_days}
        for future in as_completed(futures):
            row = future.result()
            if row is not None:
                normalized.append(row)
    normalized.sort(key=lambda row: row["date"])
    if not normalized:
        raise MarketSourceError(
            4,
            "empty_dataset",
            "FinMind returned no complete four-digit breadth observations",
        )
    return normalized


def fetch_finmind_four_digit_intraday_return_dispersion(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Aggregate robust open-to-close return dispersion for numeric four-digit securities."""

    if end_date < start_date:
        raise MarketSourceError(2, "invalid_date_range", "End date cannot precede start date")
    request_days: list[date] = []
    current = start_date
    while current <= end_date:
        if current.weekday() < 5:
            request_days.append(current)
        current += timedelta(days=1)

    def one_day(trading_day: date) -> dict[str, Any] | None:
        try:
            rows = fetch_finmind_all_stock_daily(token, trading_day)
        except MarketSourceError as exc:
            if exc.error_code == "empty_dataset":
                return None
            raise
        returns: list[float] = []
        for row in rows:
            stock_id = str(row.get("stock_id", "")).strip()
            if re.fullmatch(r"[1-9][0-9]{3}", stock_id) is None:
                continue
            try:
                open_price = float(row.get("open"))
                close_price = float(row.get("close"))
            except (TypeError, ValueError) as exc:
                raise MarketSourceError(
                    4,
                    "finmind_intraday_return_dispersion_value_invalid",
                    "FinMind intraday-return dispersion contains an invalid price",
                    {"date": trading_day.isoformat(), "stock_id": stock_id},
                ) from exc
            if not math.isfinite(open_price) or not math.isfinite(close_price):
                raise MarketSourceError(
                    4,
                    "finmind_intraday_return_dispersion_value_invalid",
                    "FinMind intraday-return dispersion contains a non-finite price",
                    {"date": trading_day.isoformat(), "stock_id": stock_id},
                )
            if open_price < 0 or close_price < 0:
                raise MarketSourceError(
                    4,
                    "finmind_intraday_return_dispersion_value_invalid",
                    "FinMind intraday-return dispersion contains a negative price",
                    {"date": trading_day.isoformat(), "stock_id": stock_id},
                )
            if open_price == 0 or close_price == 0:
                continue
            returns.append(close_price / open_price - 1.0)
        if len(returns) < 500:
            raise MarketSourceError(
                4,
                "finmind_intraday_return_dispersion_coverage_invalid",
                "FinMind intraday-return dispersion has insufficient four-digit coverage",
                {
                    "date": trading_day.isoformat(),
                    "eligible_security_count": len(returns),
                },
            )
        center = statistics.median(returns)
        mad = statistics.median(abs(value - center) for value in returns)
        return {
            "date": trading_day.isoformat(),
            "market": "TAIWAN_MIXED",
            "scope": "numeric_four_digit_intraday_return_dispersion",
            "eligible_security_count": len(returns),
            "cross_sectional_median_return": center,
            "intraday_return_mad": mad,
            "observation_status": "complete",
            "decision_usable_from": "next_trading_day_only",
        }

    if not request_days:
        raise MarketSourceError(4, "empty_dataset", "Requested range has no weekdays")
    normalized: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=min(24, len(request_days))) as executor:
        futures = {executor.submit(one_day, day): day for day in request_days}
        for future in as_completed(futures):
            row = future.result()
            if row is not None:
                normalized.append(row)
    normalized.sort(key=lambda row: row["date"])
    if not normalized:
        raise MarketSourceError(
            4,
            "empty_dataset",
            "FinMind returned no complete intraday-return dispersion observations",
        )
    return normalized


def fetch_finmind_four_digit_gap_rejection_breadth(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Aggregate broad rejection of significant overnight gaps for four-digit securities."""

    if end_date < start_date:
        raise MarketSourceError(2, "invalid_date_range", "End date cannot precede start date")
    request_days: list[date] = []
    current = start_date
    while current <= end_date:
        # Taiwan exchanges can hold make-up trading sessions on Saturdays.
        # Query every calendar date and let an empty provider response mark a
        # true non-trading day instead of assuming all weekends are closed.
        request_days.append(current)
        current += timedelta(days=1)

    significant_gap_fraction = 0.005

    def one_day(trading_day: date) -> dict[str, Any] | None:
        try:
            rows = fetch_finmind_all_stock_daily(token, trading_day)
        except MarketSourceError as exc:
            if exc.error_code == "empty_dataset":
                return None
            raise
        eligible = 0
        down_gap = down_rejected = 0
        up_gap = up_rejected = 0
        for row in rows:
            stock_id = str(row.get("stock_id", "")).strip()
            if re.fullmatch(r"[1-9][0-9]{3}", stock_id) is None:
                continue
            try:
                open_price = float(row.get("open"))
                close_price = float(row.get("close"))
                spread = float(row.get("spread"))
            except (TypeError, ValueError) as exc:
                raise MarketSourceError(
                    4,
                    "finmind_gap_rejection_value_invalid",
                    "FinMind gap-rejection breadth contains an invalid price",
                    {"date": trading_day.isoformat(), "stock_id": stock_id},
                ) from exc
            if not all(math.isfinite(value) for value in (open_price, close_price, spread)):
                raise MarketSourceError(
                    4,
                    "finmind_gap_rejection_value_invalid",
                    "FinMind gap-rejection breadth contains a non-finite price",
                    {"date": trading_day.isoformat(), "stock_id": stock_id},
                )
            if open_price < 0 or close_price < 0:
                raise MarketSourceError(
                    4,
                    "finmind_gap_rejection_value_invalid",
                    "FinMind gap-rejection breadth contains a negative price",
                    {"date": trading_day.isoformat(), "stock_id": stock_id},
                )
            previous_close = close_price - spread
            if open_price == 0 or close_price == 0 or previous_close <= 0:
                continue
            eligible += 1
            gap_return = open_price / previous_close - 1.0
            if gap_return <= -significant_gap_fraction:
                down_gap += 1
                if close_price > open_price:
                    down_rejected += 1
            elif gap_return >= significant_gap_fraction:
                up_gap += 1
                if close_price < open_price:
                    up_rejected += 1
        if eligible < 500:
            raise MarketSourceError(
                4,
                "finmind_gap_rejection_coverage_invalid",
                "FinMind gap-rejection breadth has insufficient four-digit coverage",
                {"date": trading_day.isoformat(), "eligible_security_count": eligible},
            )
        return {
            "date": trading_day.isoformat(),
            "market": "TAIWAN_MIXED",
            "scope": "numeric_four_digit_gap_rejection_breadth",
            "eligible_security_count": eligible,
            "down_gap_security_count": down_gap,
            "down_gap_rejected_security_count": down_rejected,
            "down_gap_rejection_share": down_rejected / down_gap if down_gap else 0.0,
            "up_gap_security_count": up_gap,
            "up_gap_rejected_security_count": up_rejected,
            "up_gap_rejection_share": up_rejected / up_gap if up_gap else 0.0,
            "significant_gap_fraction": significant_gap_fraction,
            "observation_status": "complete",
            "decision_usable_from": "next_trading_day_only",
        }

    if not request_days:
        raise MarketSourceError(4, "empty_dataset", "Requested range has no calendar dates")
    normalized: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=min(8, len(request_days))) as executor:
        futures = {executor.submit(one_day, day): day for day in request_days}
        for future in as_completed(futures):
            row = future.result()
            if row is not None:
                normalized.append(row)
    normalized.sort(key=lambda row: row["date"])
    if not normalized:
        raise MarketSourceError(
            4,
            "empty_dataset",
            "FinMind returned no complete gap-rejection breadth observations",
        )
    return normalized


def fetch_finmind_four_digit_weak_close_breadth(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Aggregate four-digit securities closing near their completed daily lows."""

    if end_date < start_date:
        raise MarketSourceError(2, "invalid_date_range", "End date cannot precede start date")
    request_days: list[date] = []
    current = start_date
    while current <= end_date:
        # Taiwan exchanges can hold make-up trading sessions on Saturdays, so
        # query every calendar date and let an empty response mark a closed day.
        request_days.append(current)
        current += timedelta(days=1)

    close_location_threshold = 0.20

    def one_day(trading_day: date) -> dict[str, Any] | None:
        try:
            rows = fetch_finmind_all_stock_daily(token, trading_day)
        except MarketSourceError as exc:
            if exc.error_code == "empty_dataset":
                return None
            raise
        eligible = 0
        weak_close = 0
        for row in rows:
            stock_id = str(row.get("stock_id", "")).strip()
            if re.fullmatch(r"[1-9][0-9]{3}", stock_id) is None:
                continue
            try:
                high_price = float(row.get("max"))
                low_price = float(row.get("min"))
                close_price = float(row.get("close"))
            except (TypeError, ValueError) as exc:
                raise MarketSourceError(
                    4,
                    "finmind_weak_close_value_invalid",
                    "FinMind weak-close breadth contains an invalid price",
                    {"date": trading_day.isoformat(), "stock_id": stock_id},
                ) from exc
            if not all(math.isfinite(value) for value in (high_price, low_price, close_price)):
                raise MarketSourceError(
                    4,
                    "finmind_weak_close_value_invalid",
                    "FinMind weak-close breadth contains a non-finite price",
                    {"date": trading_day.isoformat(), "stock_id": stock_id},
                )
            if min(high_price, low_price, close_price) < 0:
                raise MarketSourceError(
                    4,
                    "finmind_weak_close_value_invalid",
                    "FinMind weak-close breadth contains a negative price",
                    {"date": trading_day.isoformat(), "stock_id": stock_id},
                )
            if high_price == 0 or low_price == 0 or close_price == 0 or high_price <= low_price:
                continue
            if not low_price <= close_price <= high_price:
                raise MarketSourceError(
                    4,
                    "finmind_weak_close_value_invalid",
                    "FinMind weak-close breadth close lies outside its daily range",
                    {"date": trading_day.isoformat(), "stock_id": stock_id},
                )
            eligible += 1
            close_location = (close_price - low_price) / (high_price - low_price)
            if close_location <= close_location_threshold:
                weak_close += 1
        if eligible < 500:
            raise MarketSourceError(
                4,
                "finmind_weak_close_coverage_invalid",
                "FinMind weak-close breadth has insufficient four-digit coverage",
                {"date": trading_day.isoformat(), "eligible_security_count": eligible},
            )
        return {
            "date": trading_day.isoformat(),
            "market": "TAIWAN_MIXED",
            "scope": "numeric_four_digit_weak_close_breadth",
            "eligible_security_count": eligible,
            "weak_close_security_count": weak_close,
            "weak_close_share": weak_close / eligible,
            "close_location_threshold": close_location_threshold,
            "observation_status": "complete",
            "decision_usable_from": "next_trading_day_only",
        }

    if not request_days:
        raise MarketSourceError(4, "empty_dataset", "Requested range has no calendar dates")
    normalized: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=min(8, len(request_days))) as executor:
        futures = {executor.submit(one_day, day): day for day in request_days}
        for future in as_completed(futures):
            row = future.result()
            if row is not None:
                normalized.append(row)
    normalized.sort(key=lambda row: row["date"])
    if not normalized:
        raise MarketSourceError(
            4,
            "empty_dataset",
            "FinMind returned no complete weak-close breadth observations",
        )
    return normalized


def fetch_finmind_four_digit_down_turnover_share(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Aggregate directional trading money for a stable four-digit mixed universe."""

    if end_date < start_date:
        raise MarketSourceError(2, "invalid_date_range", "End date cannot precede start date")
    request_days: list[date] = []
    current = start_date
    while current <= end_date:
        if current.weekday() < 5:
            request_days.append(current)
        current += timedelta(days=1)

    def one_day(trading_day: date) -> dict[str, Any] | None:
        try:
            rows = fetch_finmind_all_stock_daily(token, trading_day)
        except MarketSourceError as exc:
            if exc.error_code == "empty_dataset":
                return None
            raise
        up_money = down_money = flat_money = 0
        up_count = down_count = flat_count = 0
        for row in rows:
            stock_id = str(row.get("stock_id", "")).strip()
            if re.fullmatch(r"[1-9][0-9]{3}", stock_id) is None:
                continue
            try:
                spread = float(row.get("spread"))
                trading_money_number = float(row.get("Trading_money"))
            except (TypeError, ValueError) as exc:
                raise MarketSourceError(
                    4,
                    "finmind_down_turnover_value_invalid",
                    "FinMind down-turnover input contains an invalid value",
                    {"date": trading_day.isoformat(), "stock_id": stock_id},
                ) from exc
            if (
                not math.isfinite(spread)
                or not math.isfinite(trading_money_number)
                or trading_money_number < 0
                or not trading_money_number.is_integer()
            ):
                raise MarketSourceError(
                    4,
                    "finmind_down_turnover_value_invalid",
                    "FinMind down-turnover input contains a non-finite or non-integer value",
                    {"date": trading_day.isoformat(), "stock_id": stock_id},
                )
            trading_money = int(trading_money_number)
            if spread > 0:
                up_money += trading_money
                up_count += 1
            elif spread < 0:
                down_money += trading_money
                down_count += 1
            else:
                flat_money += trading_money
                flat_count += 1
        directional_count = up_count + down_count
        directional_money = up_money + down_money
        if directional_count < 100 or directional_money <= 0:
            raise MarketSourceError(
                4,
                "finmind_down_turnover_denominator_invalid",
                "FinMind down-turnover observation has insufficient directional coverage",
                {
                    "date": trading_day.isoformat(),
                    "directional_security_count": directional_count,
                },
            )
        return {
            "date": trading_day.isoformat(),
            "market": "TAIWAN_MIXED",
            "scope": "numeric_four_digit_directional_turnover",
            "up_turnover_money_twd": up_money,
            "down_turnover_money_twd": down_money,
            "flat_turnover_money_twd": flat_money,
            "up_security_count": up_count,
            "down_security_count": down_count,
            "flat_security_count": flat_count,
            "directional_security_count": directional_count,
            "down_turnover_share": down_money / directional_money,
            "observation_status": "complete",
            "decision_usable_from": "next_trading_day_only",
        }

    if not request_days:
        raise MarketSourceError(4, "empty_dataset", "Requested range has no weekdays")
    normalized: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=min(8, len(request_days))) as executor:
        futures = {executor.submit(one_day, day): day for day in request_days}
        for future in as_completed(futures):
            row = future.result()
            if row is not None:
                normalized.append(row)
    normalized.sort(key=lambda row: row["date"])
    if not normalized:
        raise MarketSourceError(
            4,
            "empty_dataset",
            "FinMind returned no complete down-turnover observations",
        )
    return normalized


def fetch_finmind_four_digit_top10_turnover_concentration(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Aggregate top-ten cash-equity turnover concentration for a four-digit universe."""

    if end_date < start_date:
        raise MarketSourceError(2, "invalid_date_range", "End date cannot precede start date")
    request_days: list[date] = []
    current = start_date
    while current <= end_date:
        if current.weekday() < 5:
            request_days.append(current)
        current += timedelta(days=1)

    def one_day(trading_day: date) -> dict[str, Any] | None:
        try:
            rows = fetch_finmind_all_stock_daily(token, trading_day)
        except MarketSourceError as exc:
            if exc.error_code == "empty_dataset":
                return None
            raise
        turnover_values: list[int] = []
        positive_values: list[int] = []
        for row in rows:
            stock_id = str(row.get("stock_id", "")).strip()
            if re.fullmatch(r"[1-9][0-9]{3}", stock_id) is None:
                continue
            try:
                trading_money_number = float(row.get("Trading_money"))
            except (TypeError, ValueError) as exc:
                raise MarketSourceError(
                    4,
                    "finmind_turnover_concentration_value_invalid",
                    "FinMind turnover-concentration input contains an invalid value",
                    {"date": trading_day.isoformat(), "stock_id": stock_id},
                ) from exc
            if (
                not math.isfinite(trading_money_number)
                or trading_money_number < 0
                or not trading_money_number.is_integer()
            ):
                raise MarketSourceError(
                    4,
                    "finmind_turnover_concentration_value_invalid",
                    "FinMind turnover-concentration input contains a non-finite or non-integer value",
                    {"date": trading_day.isoformat(), "stock_id": stock_id},
                )
            trading_money = int(trading_money_number)
            turnover_values.append(trading_money)
            if trading_money > 0:
                positive_values.append(trading_money)
        if len(positive_values) < 100:
            raise MarketSourceError(
                4,
                "finmind_turnover_concentration_coverage_invalid",
                "FinMind turnover-concentration observation has insufficient positive-turnover coverage",
                {
                    "date": trading_day.isoformat(),
                    "positive_turnover_security_count": len(positive_values),
                },
            )
        total_turnover = sum(turnover_values)
        top_values = sorted(positive_values, reverse=True)[:10]
        if total_turnover <= 0 or len(top_values) != 10:
            raise MarketSourceError(
                4,
                "finmind_turnover_concentration_denominator_invalid",
                "FinMind turnover-concentration observation has no valid denominator",
                {"date": trading_day.isoformat()},
            )
        top_turnover = sum(top_values)
        return {
            "date": trading_day.isoformat(),
            "market": "TAIWAN_MIXED",
            "scope": "numeric_four_digit_turnover_concentration",
            "total_turnover_money_twd": total_turnover,
            "top_10_turnover_money_twd": top_turnover,
            "top_security_count": 10,
            "positive_turnover_security_count": len(positive_values),
            "valid_four_digit_security_count": len(turnover_values),
            "top_10_turnover_share": top_turnover / total_turnover,
            "turnover_hhi": sum(value * value for value in positive_values)
            / (total_turnover * total_turnover),
            "observation_status": "complete",
            "decision_usable_from": "next_trading_day_only",
        }

    if not request_days:
        raise MarketSourceError(4, "empty_dataset", "Requested range has no weekdays")
    normalized: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=min(8, len(request_days))) as executor:
        futures = {executor.submit(one_day, day): day for day in request_days}
        for future in as_completed(futures):
            row = future.result()
            if row is not None:
                normalized.append(row)
    normalized.sort(key=lambda row: row["date"])
    if not normalized:
        raise MarketSourceError(
            4,
            "empty_dataset",
            "FinMind returned no complete top-ten turnover-concentration observations",
        )
    return normalized


def fetch_finmind_foreign_buy_breadth(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Aggregate foreign-investor net buying signs across four-digit securities."""

    if end_date < start_date:
        raise MarketSourceError(2, "invalid_date_range", "End date cannot precede start date")
    request_days: list[date] = []
    current = start_date
    while current <= end_date:
        if current.weekday() < 5:
            request_days.append(current)
        current += timedelta(days=1)

    def one_day(trading_day: date) -> dict[str, Any] | None:
        try:
            rows = fetch_finmind_all_stock_institutional_daily(token, trading_day)
        except MarketSourceError as exc:
            if exc.error_code == "empty_dataset":
                return None
            raise
        advances = declines = unchanged = 0
        for row in rows:
            stock_id = str(row.get("stock_id", "")).strip()
            if (
                re.fullmatch(r"[1-9][0-9]{3}", stock_id) is None
                or str(row.get("name", "")).strip() != "Foreign_Investor"
            ):
                continue
            try:
                buy = float(row.get("buy"))
                sell = float(row.get("sell"))
            except (TypeError, ValueError) as exc:
                raise MarketSourceError(
                    4,
                    "finmind_foreign_buy_breadth_value_invalid",
                    "FinMind foreign breadth contains an invalid buy or sell value",
                    {"date": trading_day.isoformat(), "stock_id": stock_id},
                ) from exc
            if not math.isfinite(buy) or not math.isfinite(sell) or buy < 0 or sell < 0:
                raise MarketSourceError(
                    4,
                    "finmind_foreign_buy_breadth_value_invalid",
                    "FinMind foreign breadth contains an invalid buy or sell value",
                    {"date": trading_day.isoformat(), "stock_id": stock_id},
                )
            net = buy - sell
            if net > 0:
                advances += 1
            elif net < 0:
                declines += 1
            else:
                unchanged += 1
        if advances + declines <= 0:
            raise MarketSourceError(
                4,
                "finmind_foreign_buy_breadth_denominator_invalid",
                "FinMind foreign breadth has no net-buying or net-selling securities",
                {"date": trading_day.isoformat()},
            )
        return {
            "date": trading_day.isoformat(),
            "market": "TAIWAN_MIXED",
            "scope": "numeric_four_digit_foreign_investor_flow",
            "investor_name": "Foreign_Investor",
            "advances": advances,
            "declines": declines,
            "unchanged": unchanged,
            "observation_status": "complete",
            "decision_usable_from": "next_trading_day_only",
        }

    if not request_days:
        raise MarketSourceError(4, "empty_dataset", "Requested range has no weekdays")
    normalized: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=min(8, len(request_days))) as executor:
        futures = {executor.submit(one_day, day): day for day in request_days}
        for future in as_completed(futures):
            row = future.result()
            if row is not None:
                normalized.append(row)
    normalized.sort(key=lambda row: row["date"])
    if not normalized:
        raise MarketSourceError(
            4,
            "empty_dataset",
            "FinMind returned no complete foreign breadth observations",
        )
    return normalized


def fetch_finmind_foreign_trust_agreement_breadth(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Count stocks where foreign investors and investment trusts agree in sign."""

    if end_date < start_date:
        raise MarketSourceError(2, "invalid_date_range", "End date cannot precede start date")
    request_days: list[date] = []
    current = start_date
    while current <= end_date:
        if current.weekday() < 5:
            request_days.append(current)
        current += timedelta(days=1)

    def one_day(trading_day: date) -> dict[str, Any] | None:
        try:
            rows = fetch_finmind_all_stock_institutional_daily(token, trading_day)
        except MarketSourceError as exc:
            if exc.error_code == "empty_dataset":
                return None
            raise
        by_stock: dict[str, dict[str, float]] = {}
        for row in rows:
            stock_id = str(row.get("stock_id", "")).strip()
            investor_name = str(row.get("name", "")).strip()
            if (
                re.fullmatch(r"[1-9][0-9]{3}", stock_id) is None
                or investor_name not in {"Foreign_Investor", "Investment_Trust"}
            ):
                continue
            try:
                buy = float(row.get("buy"))
                sell = float(row.get("sell"))
            except (TypeError, ValueError) as exc:
                raise MarketSourceError(
                    4,
                    "finmind_foreign_trust_agreement_value_invalid",
                    "FinMind agreement breadth contains an invalid buy or sell value",
                    {"date": trading_day.isoformat(), "stock_id": stock_id},
                ) from exc
            if not math.isfinite(buy) or not math.isfinite(sell) or buy < 0 or sell < 0:
                raise MarketSourceError(
                    4,
                    "finmind_foreign_trust_agreement_value_invalid",
                    "FinMind agreement breadth contains an invalid buy or sell value",
                    {"date": trading_day.isoformat(), "stock_id": stock_id},
                )
            by_stock.setdefault(stock_id, {})[investor_name] = buy - sell

        advances = declines = unchanged = 0
        for investor_values in by_stock.values():
            if set(investor_values) != {"Foreign_Investor", "Investment_Trust"}:
                continue
            foreign_net = investor_values["Foreign_Investor"]
            trust_net = investor_values["Investment_Trust"]
            if foreign_net > 0 and trust_net > 0:
                advances += 1
            elif foreign_net < 0 and trust_net < 0:
                declines += 1
            else:
                unchanged += 1
        if advances + declines <= 0:
            return None
        return {
            "date": trading_day.isoformat(),
            "market": "TAIWAN_MIXED",
            "scope": "numeric_four_digit_foreign_trust_agreement_flow",
            "investor_names": ["Foreign_Investor", "Investment_Trust"],
            "advances": advances,
            "declines": declines,
            "unchanged": unchanged,
            "observation_status": "complete",
            "decision_usable_from": "next_trading_day_only",
        }

    if not request_days:
        raise MarketSourceError(4, "empty_dataset", "Requested range has no weekdays")
    normalized: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=min(8, len(request_days))) as executor:
        futures = {executor.submit(one_day, day): day for day in request_days}
        for future in as_completed(futures):
            row = future.result()
            if row is not None:
                normalized.append(row)
    normalized.sort(key=lambda row: row["date"])
    if not normalized:
        raise MarketSourceError(4, "empty_dataset", "FinMind returned no agreement breadth observations")
    return normalized


def fetch_finmind_foreign_trust_disagreement_breadth(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Count four-digit stocks where foreign and trust daily flows agree or disagree."""

    if end_date < start_date:
        raise MarketSourceError(2, "invalid_date_range", "End date cannot precede start date")
    request_days: list[date] = []
    current = start_date
    while current <= end_date:
        if current.weekday() < 5:
            request_days.append(current)
        current += timedelta(days=1)

    def one_day(trading_day: date) -> dict[str, Any] | None:
        try:
            rows = fetch_finmind_all_stock_institutional_daily(token, trading_day)
        except MarketSourceError as exc:
            if exc.error_code == "empty_dataset":
                return None
            raise
        by_stock: dict[str, dict[str, float]] = {}
        for row in rows:
            stock_id = str(row.get("stock_id", "")).strip()
            investor_name = str(row.get("name", "")).strip()
            if (
                re.fullmatch(r"[1-9][0-9]{3}", stock_id) is None
                or investor_name not in {"Foreign_Investor", "Investment_Trust"}
            ):
                continue
            try:
                buy = float(row.get("buy"))
                sell = float(row.get("sell"))
            except (TypeError, ValueError) as exc:
                raise MarketSourceError(
                    4,
                    "finmind_foreign_trust_disagreement_value_invalid",
                    "FinMind disagreement breadth contains an invalid buy or sell value",
                    {"date": trading_day.isoformat(), "stock_id": stock_id},
                ) from exc
            if not math.isfinite(buy) or not math.isfinite(sell) or buy < 0 or sell < 0:
                raise MarketSourceError(
                    4,
                    "finmind_foreign_trust_disagreement_value_invalid",
                    "FinMind disagreement breadth contains an invalid buy or sell value",
                    {"date": trading_day.isoformat(), "stock_id": stock_id},
                )
            by_stock.setdefault(stock_id, {})[investor_name] = buy - sell

        agreement_stocks = disagreement_stocks = 0
        for investor_values in by_stock.values():
            if set(investor_values) != {"Foreign_Investor", "Investment_Trust"}:
                continue
            foreign_net = investor_values["Foreign_Investor"]
            trust_net = investor_values["Investment_Trust"]
            if foreign_net == 0 or trust_net == 0:
                continue
            if (foreign_net > 0) == (trust_net > 0):
                agreement_stocks += 1
            else:
                disagreement_stocks += 1
        eligible_stocks = agreement_stocks + disagreement_stocks
        if eligible_stocks <= 0:
            return None
        return {
            "date": trading_day.isoformat(),
            "market": "TAIWAN_MIXED",
            "scope": "numeric_four_digit_foreign_trust_disagreement_flow",
            "investor_names": ["Foreign_Investor", "Investment_Trust"],
            "agreement_stocks": agreement_stocks,
            "disagreement_stocks": disagreement_stocks,
            "eligible_stocks": eligible_stocks,
            "disagreement_state": disagreement_stocks > agreement_stocks,
            "observation_status": "complete",
            "decision_usable_from": "next_trading_day_only",
        }

    if not request_days:
        raise MarketSourceError(4, "empty_dataset", "Requested range has no weekdays")
    normalized: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=min(8, len(request_days))) as executor:
        futures = {executor.submit(one_day, day): day for day in request_days}
        for future in as_completed(futures):
            row = future.result()
            if row is not None:
                normalized.append(row)
    normalized.sort(key=lambda row: row["date"])
    if not normalized:
        raise MarketSourceError(4, "empty_dataset", "FinMind returned no disagreement breadth observations")
    return normalized


def fetch_finmind_foreign_trust_agreement_close_value(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Value same-direction foreign/trust net shares at the same-day close."""

    if end_date < start_date:
        raise MarketSourceError(2, "invalid_date_range", "End date cannot precede start date")
    request_days: list[date] = []
    current = start_date
    while current <= end_date:
        if current.weekday() < 5:
            request_days.append(current)
        current += timedelta(days=1)

    def one_day(trading_day: date) -> dict[str, Any] | None:
        try:
            institutional_rows = fetch_finmind_all_stock_institutional_daily(token, trading_day)
        except MarketSourceError as exc:
            if exc.error_code == "empty_dataset":
                return None
            raise
        price_rows = fetch_finmind_all_stock_daily(token, trading_day)
        close_by_stock = {
            str(row["stock_id"]).strip(): float(row["close"])
            for row in price_rows
        }
        by_stock: dict[str, dict[str, float]] = {}
        for row in institutional_rows:
            stock_id = str(row.get("stock_id", "")).strip()
            investor_name = str(row.get("name", "")).strip()
            if (
                re.fullmatch(r"[1-9][0-9]{3}", stock_id) is None
                or investor_name not in {"Foreign_Investor", "Investment_Trust"}
            ):
                continue
            buy = float(row["buy"])
            sell = float(row["sell"])
            by_stock.setdefault(stock_id, {})[investor_name] = buy - sell

        joint_buy_value = 0.0
        joint_sell_value = 0.0
        agreed_stock_count = 0
        for stock_id, investor_values in by_stock.items():
            if set(investor_values) != {"Foreign_Investor", "Investment_Trust"}:
                continue
            foreign_net = investor_values["Foreign_Investor"]
            trust_net = investor_values["Investment_Trust"]
            if not ((foreign_net > 0 and trust_net > 0) or (foreign_net < 0 and trust_net < 0)):
                continue
            close = close_by_stock.get(stock_id)
            if close is None or not math.isfinite(close) or close <= 0:
                raise MarketSourceError(
                    4,
                    "finmind_agreement_close_value_price_missing",
                    "An agreed stock has no valid same-day close",
                    {"date": trading_day.isoformat(), "stock_id": stock_id},
                )
            close_value = (foreign_net + trust_net) * close
            if close_value > 0:
                joint_buy_value += close_value
            else:
                joint_sell_value += abs(close_value)
            agreed_stock_count += 1
        if agreed_stock_count == 0:
            return None
        return {
            "date": trading_day.isoformat(),
            "market": "TAIWAN_MIXED",
            "scope": "numeric_four_digit_foreign_trust_agreement_close_value",
            "investor_names": ["Foreign_Investor", "Investment_Trust"],
            "joint_buy_close_value_twd": joint_buy_value,
            "joint_sell_close_value_twd": joint_sell_value,
            "signed_close_value_twd": joint_buy_value - joint_sell_value,
            "agreed_stock_count": agreed_stock_count,
            "valuation_price": "same_day_close",
            "interpretation": "closing_price_equivalent_not_execution_money",
            "observation_status": "complete",
            "decision_usable_from": "next_trading_day_only",
        }

    if not request_days:
        raise MarketSourceError(4, "empty_dataset", "Requested range has no weekdays")
    normalized: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=min(8, len(request_days))) as executor:
        futures = {executor.submit(one_day, day): day for day in request_days}
        for future in as_completed(futures):
            row = future.result()
            if row is not None:
                normalized.append(row)
    normalized.sort(key=lambda row: row["date"])
    if not normalized:
        raise MarketSourceError(4, "empty_dataset", "FinMind returned no agreement close-value observations")
    return normalized


TOTAL_MARGIN_ACCOUNTING_IDENTITY_TOLERANCE_TWD = 2000


def fetch_finmind_total_margin_purchase_money(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Fetch total-market margin-purchase money with a bounded accounting-identity tolerance."""

    if end_date < start_date:
        raise MarketSourceError(2, "invalid_date_range", "End date cannot precede start date")
    query = urllib.parse.urlencode(
        {
            "dataset": "TaiwanStockTotalMarginPurchaseShortSale",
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
        raise MarketSourceError(
            6,
            "finmind_http_error",
            "FinMind rejected the total-margin request",
            {"http_status": exc.code},
        ) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise MarketSourceError(
            6,
            "finmind_unavailable",
            "FinMind total-margin service is unavailable",
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MarketSourceError(
            6,
            "finmind_invalid_response",
            "FinMind total-margin response is not valid JSON",
        ) from exc

    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise MarketSourceError(
            6,
            "finmind_invalid_response",
            "FinMind total-margin response has no data array",
        )
    required_fields = {"date", "name", "TodayBalance", "YesBalance", "buy", "sell", "Return"}
    normalized: list[dict[str, Any]] = []
    seen_dates: set[str] = set()
    identity_violations: list[dict[str, Any]] = []

    def exact_nonnegative_integer(value: Any, field: str, row_date: str) -> int:
        if isinstance(value, bool):
            raise MarketSourceError(4, "numeric_value_invalid", f"{field} is invalid")
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise MarketSourceError(4, "numeric_value_invalid", f"{field} is invalid") from exc
        if not math.isfinite(number) or number < 0 or not number.is_integer():
            raise MarketSourceError(
                4,
                "numeric_value_invalid",
                f"{field} is not a non-negative integer",
                {"date": row_date},
            )
        return int(number)

    for row in rows:
        if not isinstance(row, dict):
            raise MarketSourceError(4, "invalid_dataset", "FinMind row is not an object")
        if str(row.get("name", "")).strip() != "MarginPurchaseMoney":
            continue
        missing = required_fields - set(row)
        if missing:
            raise MarketSourceError(
                4,
                "schema_mismatch",
                "FinMind total-margin fields do not match the contract",
                {"missing_fields": sorted(missing)},
            )
        row_date = str(row["date"]).strip()
        try:
            parsed_date = date.fromisoformat(row_date)
        except ValueError as exc:
            raise MarketSourceError(4, "date_invalid", "FinMind total-margin date is invalid") from exc
        if parsed_date < start_date or parsed_date > end_date:
            raise MarketSourceError(4, "date_mismatch", "FinMind total-margin date is outside request")
        if row_date in seen_dates:
            raise MarketSourceError(
                4,
                "total_margin_identity_duplicated",
                "FinMind returned duplicate MarginPurchaseMoney rows",
                {"date": row_date},
            )
        seen_dates.add(row_date)
        today = exact_nonnegative_integer(row["TodayBalance"], "TodayBalance", row_date)
        yesterday = exact_nonnegative_integer(row["YesBalance"], "YesBalance", row_date)
        buy = exact_nonnegative_integer(row["buy"], "buy", row_date)
        sell = exact_nonnegative_integer(row["sell"], "sell", row_date)
        cash_repayment = exact_nonnegative_integer(row["Return"], "Return", row_date)
        if yesterday <= 0:
            raise MarketSourceError(
                4,
                "total_margin_yesterday_balance_invalid",
                "MarginPurchaseMoney yesterday balance must be positive",
                {"date": row_date},
            )
        expected_today = yesterday + buy - sell - cash_repayment
        accounting_difference = today - expected_today
        if abs(accounting_difference) > TOTAL_MARGIN_ACCOUNTING_IDENTITY_TOLERANCE_TWD:
            identity_violations.append(
                {
                    "date": row_date,
                    "today_balance_twd": today,
                    "expected_today_balance_twd": expected_today,
                    "difference_twd": accounting_difference,
                }
            )
            continue
        normalized.append(
            {
                "date": row_date,
                "market": "TAIWAN_TOTAL",
                "scope": "total_margin_purchase_money",
                "name": "MarginPurchaseMoney",
                "today_balance_twd": today,
                "yesterday_balance_twd": yesterday,
                "buy_twd": buy,
                "sell_twd": sell,
                "cash_repayment_twd": cash_repayment,
                "accounting_difference_twd": accounting_difference,
                "daily_margin_growth": (today - yesterday) / yesterday,
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            }
        )
    normalized.sort(key=lambda row: row["date"])
    if identity_violations:
        maximum_absolute_difference = max(
            abs(item["difference_twd"]) for item in identity_violations
        )
        raise MarketSourceError(
            4,
            "total_margin_accounting_identity_invalid",
            "MarginPurchaseMoney accounting identity does not balance",
            {
                "violation_count": len(identity_violations),
                "maximum_absolute_difference_twd": maximum_absolute_difference,
                "tolerance_twd": TOTAL_MARGIN_ACCOUNTING_IDENTITY_TOLERANCE_TWD,
                "examples": identity_violations[:10],
            },
        )
    if not normalized:
        raise MarketSourceError(4, "empty_dataset", "FinMind returned no total-margin money data")
    return normalized


def fetch_finmind_sbl_short_pressure(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Fetch numeric-four-digit SBL short pressure without using margin-short fields."""

    if end_date < start_date:
        raise MarketSourceError(2, "invalid_date_range", "End date cannot precede start date")
    request_days = [
        start_date + timedelta(days=offset)
        for offset in range((end_date - start_date).days + 1)
        if (start_date + timedelta(days=offset)).weekday() < 5
    ]

    def fetch_one_day(trading_day: date) -> list[dict[str, Any]]:
        query = urllib.parse.urlencode(
            {
                "dataset": "TaiwanDailyShortSaleBalances",
                "start_date": trading_day.isoformat(),
                "end_date": trading_day.isoformat(),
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
        payload: Any = None
        for attempt in range(1, 4):
            try:
                with urllib.request.urlopen(request, timeout=30) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                break
            except urllib.error.HTTPError as exc:
                raise MarketSourceError(
                    6,
                    "finmind_http_error",
                    "FinMind rejected the SBL short-pressure request",
                    {"http_status": exc.code, "date": trading_day.isoformat()},
                ) from exc
            except (urllib.error.URLError, TimeoutError) as exc:
                if attempt < 3:
                    time.sleep(0.5 * attempt)
                    continue
                raise MarketSourceError(
                    6,
                    "finmind_unavailable",
                    "FinMind SBL short-pressure service is unavailable after three attempts",
                    {"date": trading_day.isoformat(), "attempts": attempt},
                ) from exc
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise MarketSourceError(
                    6,
                    "finmind_invalid_response",
                    "FinMind SBL short-pressure response is not valid JSON",
                    {"date": trading_day.isoformat()},
                ) from exc
        provider_status = payload.get("status") if isinstance(payload, dict) else None
        if provider_status not in (None, 200, "200"):
            raise MarketSourceError(
                6,
                "finmind_provider_error",
                "FinMind reported an unsuccessful SBL short-pressure response",
                {"date": trading_day.isoformat(), "provider_status": provider_status},
            )
        day_rows = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(day_rows, list):
            raise MarketSourceError(
                6,
                "finmind_invalid_response",
                "FinMind SBL short-pressure response has no data array",
                {"date": trading_day.isoformat()},
            )
        return day_rows

    rows: list[dict[str, Any]] = []
    if request_days:
        with ThreadPoolExecutor(max_workers=min(24, len(request_days))) as executor:
            futures = [executor.submit(fetch_one_day, day) for day in request_days]
            for future in as_completed(futures):
                rows.extend(future.result())
    required_fields = {
        "date",
        "stock_id",
        "SBLShortSalesShortSales",
        "SBLShortSalesReturns",
        "SBLShortSalesAdjustments",
        "SBLShortSalesCurrentDayBalance",
        "SBLShortSalesShortCovering",
    }
    by_date: dict[str, list[dict[str, int]]] = {}
    seen: set[tuple[str, str]] = set()

    def exact_integer(
        value: Any,
        field: str,
        row_date: str,
        stock_id: str,
        *,
        allow_negative: bool = False,
    ) -> int:
        if isinstance(value, bool):
            raise MarketSourceError(4, "numeric_value_invalid", f"{field} is invalid")
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise MarketSourceError(4, "numeric_value_invalid", f"{field} is invalid") from exc
        if (
            not math.isfinite(number)
            or not number.is_integer()
            or (number < 0 and not allow_negative)
        ):
            raise MarketSourceError(
                4,
                "numeric_value_invalid",
                f"{field} is not a valid integer quantity",
                {"date": row_date, "stock_id": stock_id},
            )
        return int(number)

    for row in rows:
        if not isinstance(row, dict):
            raise MarketSourceError(4, "invalid_dataset", "FinMind row is not an object")
        row_date = str(row.get("date", "")).strip()
        stock_id = str(row.get("stock_id", "")).strip()
        try:
            parsed_date = date.fromisoformat(row_date)
        except ValueError as exc:
            raise MarketSourceError(4, "date_invalid", "FinMind SBL date is invalid") from exc
        if parsed_date < start_date or parsed_date > end_date:
            raise MarketSourceError(4, "date_mismatch", "FinMind SBL date is outside request")
        if re.fullmatch(r"[1-9][0-9]{3}", stock_id) is None:
            continue
        missing = required_fields - set(row)
        if missing:
            raise MarketSourceError(
                4,
                "schema_mismatch",
                "FinMind SBL fields do not match the contract",
                {"date": row_date, "stock_id": stock_id, "missing_fields": sorted(missing)},
            )
        identity = (row_date, stock_id)
        if identity in seen:
            raise MarketSourceError(
                4,
                "sbl_stock_date_duplicated",
                "FinMind returned duplicate SBL stock-date rows",
                {"date": row_date, "stock_id": stock_id},
            )
        seen.add(identity)
        by_date.setdefault(row_date, []).append(
            {
                "sales": exact_integer(
                    row["SBLShortSalesShortSales"],
                    "SBLShortSalesShortSales",
                    row_date,
                    stock_id,
                ),
                "returns": exact_integer(
                    row["SBLShortSalesReturns"],
                    "SBLShortSalesReturns",
                    row_date,
                    stock_id,
                ),
                "adjustments": exact_integer(
                    row["SBLShortSalesAdjustments"],
                    "SBLShortSalesAdjustments",
                    row_date,
                    stock_id,
                    allow_negative=True,
                ),
                "current_balance": exact_integer(
                    row["SBLShortSalesCurrentDayBalance"],
                    "SBLShortSalesCurrentDayBalance",
                    row_date,
                    stock_id,
                ),
                "short_covering": exact_integer(
                    row["SBLShortSalesShortCovering"],
                    "SBLShortSalesShortCovering",
                    row_date,
                    stock_id,
                    allow_negative=True,
                ),
            }
        )

    normalized: list[dict[str, Any]] = []
    for row_date, eligible_rows in sorted(by_date.items()):
        if len(eligible_rows) < 100:
            raise MarketSourceError(
                4,
                "sbl_universe_too_small",
                "FinMind SBL day has fewer than 100 eligible securities",
                {"date": row_date, "eligible_security_count": len(eligible_rows)},
            )
        sales = sum(row["sales"] for row in eligible_rows)
        returns = sum(row["returns"] for row in eligible_rows)
        adjustments = sum(row["adjustments"] for row in eligible_rows)
        current_balance = sum(row["current_balance"] for row in eligible_rows)
        inventory_change = sum(row["short_covering"] for row in eligible_rows)
        net_flow = sales - returns + adjustments + inventory_change
        if current_balance == 0:
            normalized.append(
                {
                    "date": row_date,
                    "market": "TAIWAN_MIXED",
                    "scope": "numeric_four_digit_sbl_short_pressure",
                    "eligible_security_count": len(eligible_rows),
                    "sbl_short_sales_shares": sales,
                    "sbl_returns_shares": returns,
                    "sbl_adjustments_shares": adjustments,
                    "sbl_inventory_change_shares": inventory_change,
                    "sbl_current_balance_shares": current_balance,
                    "net_sbl_flow_shares": net_flow,
                    "sbl_short_pressure_ratio": None,
                    "observation_status": "unavailable_zero_balance",
                    "decision_usable_from": "not_usable",
                }
            )
            continue
        normalized.append(
            {
                "date": row_date,
                "market": "TAIWAN_MIXED",
                "scope": "numeric_four_digit_sbl_short_pressure",
                "eligible_security_count": len(eligible_rows),
                "sbl_short_sales_shares": sales,
                "sbl_returns_shares": returns,
                "sbl_adjustments_shares": adjustments,
                "sbl_inventory_change_shares": inventory_change,
                "sbl_current_balance_shares": current_balance,
                "net_sbl_flow_shares": net_flow,
                "sbl_short_pressure_ratio": net_flow / current_balance,
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            }
        )
    return normalized


def fetch_finmind_leveraged_inverse_etf_attention(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Fetch the exact 00631L/00632R trading-money attention pair."""

    if end_date < start_date:
        raise MarketSourceError(2, "invalid_date_range", "End date cannot precede start date")
    request_days = [
        start_date + timedelta(days=offset)
        for offset in range((end_date - start_date).days + 1)
        if (start_date + timedelta(days=offset)).weekday() < 5
    ]

    def fetch_one_day(trading_day: date) -> list[dict[str, Any]]:
        query = urllib.parse.urlencode(
            {
                "dataset": "TaiwanStockPrice",
                "start_date": trading_day.isoformat(),
                "end_date": trading_day.isoformat(),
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
        payload: Any = None
        for attempt in range(1, 4):
            try:
                with urllib.request.urlopen(request, timeout=30) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                break
            except urllib.error.HTTPError as exc:
                raise MarketSourceError(
                    6,
                    "finmind_http_error",
                    "FinMind rejected the leveraged/inverse ETF attention request",
                    {"http_status": exc.code, "date": trading_day.isoformat()},
                ) from exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                if attempt < 3:
                    time.sleep(0.5 * attempt)
                    continue
                raise MarketSourceError(
                    6,
                    "finmind_unavailable",
                    "FinMind ETF attention service is unavailable after three attempts",
                    {"date": trading_day.isoformat(), "attempts": attempt},
                ) from exc
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise MarketSourceError(
                    6,
                    "finmind_invalid_response",
                    "FinMind ETF attention response is not valid JSON",
                    {"date": trading_day.isoformat()},
                ) from exc
        provider_status = payload.get("status") if isinstance(payload, dict) else None
        if provider_status not in (None, 200, "200"):
            raise MarketSourceError(
                6,
                "finmind_provider_error",
                "FinMind reported an unsuccessful ETF attention response",
                {"date": trading_day.isoformat(), "provider_status": provider_status},
            )
        day_rows = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(day_rows, list):
            raise MarketSourceError(
                6,
                "finmind_invalid_response",
                "FinMind ETF attention response has no data array",
                {"date": trading_day.isoformat()},
            )
        return day_rows

    rows: list[dict[str, Any]] = []
    if request_days:
        with ThreadPoolExecutor(max_workers=min(24, len(request_days))) as executor:
            futures = [executor.submit(fetch_one_day, day) for day in request_days]
            for future in as_completed(futures):
                rows.extend(future.result())

    exact_pair = {"00631L", "00632R"}
    provider_dates: set[str] = set()
    by_date: dict[str, dict[str, int]] = {}
    seen: set[tuple[str, str]] = set()
    for row in rows:
        if not isinstance(row, dict):
            raise MarketSourceError(4, "invalid_dataset", "FinMind row is not an object")
        row_date = str(row.get("date", "")).strip()
        try:
            parsed_date = date.fromisoformat(row_date)
        except ValueError as exc:
            raise MarketSourceError(4, "date_invalid", "FinMind ETF attention date is invalid") from exc
        if parsed_date < start_date or parsed_date > end_date:
            raise MarketSourceError(4, "date_mismatch", "FinMind ETF attention date is outside request")
        provider_dates.add(row_date)
        stock_id = str(row.get("stock_id", "")).strip()
        if stock_id not in exact_pair:
            continue
        missing = {"date", "stock_id", "Trading_money"} - set(row)
        if missing:
            raise MarketSourceError(
                4,
                "schema_mismatch",
                "FinMind ETF attention fields do not match the contract",
                {"date": row_date, "stock_id": stock_id, "missing_fields": sorted(missing)},
            )
        identity = (row_date, stock_id)
        if identity in seen:
            raise MarketSourceError(
                4,
                "etf_attention_stock_date_duplicated",
                "FinMind returned duplicate ETF attention stock-date rows",
                {"date": row_date, "stock_id": stock_id},
            )
        seen.add(identity)
        value = row["Trading_money"]
        if isinstance(value, bool):
            raise MarketSourceError(4, "numeric_value_invalid", "Trading_money is invalid")
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise MarketSourceError(4, "numeric_value_invalid", "Trading_money is invalid") from exc
        if not math.isfinite(number) or not number.is_integer() or number <= 0:
            raise MarketSourceError(
                4,
                "numeric_value_invalid",
                "Trading_money must be a positive integer",
                {"date": row_date, "stock_id": stock_id},
            )
        by_date.setdefault(row_date, {})[stock_id] = int(number)

    normalized: list[dict[str, Any]] = []
    for row_date in sorted(provider_dates):
        pair = by_date.get(row_date, {})
        if set(pair) != exact_pair:
            continue
        leveraged_money = pair["00631L"]
        inverse_money = pair["00632R"]
        pair_money = leveraged_money + inverse_money
        leveraged_share = leveraged_money / pair_money
        normalized.append(
            {
                "date": row_date,
                "market": "TAIWAN_ETF_PAIR",
                "scope": "leveraged_inverse_etf_trading_attention",
                "leveraged_etf": "00631L",
                "inverse_etf": "00632R",
                "leveraged_trading_money": leveraged_money,
                "inverse_trading_money": inverse_money,
                "pair_trading_money": pair_money,
                "leveraged_attention_share": leveraged_share,
                "inverse_attention_share": 1.0 - leveraged_share,
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            }
        )
    return normalized


def fetch_finmind_margin_short_covering_breadth(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Fetch numeric-four-digit margin-short covering breadth."""

    if end_date < start_date:
        raise MarketSourceError(2, "invalid_date_range", "End date cannot precede start date")
    request_days = [
        start_date + timedelta(days=offset)
        for offset in range((end_date - start_date).days + 1)
        if (start_date + timedelta(days=offset)).weekday() < 5
    ]

    def fetch_one_day(trading_day: date) -> list[dict[str, Any]]:
        query = urllib.parse.urlencode(
            {
                "dataset": "TaiwanDailyShortSaleBalances",
                "start_date": trading_day.isoformat(),
                "end_date": trading_day.isoformat(),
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
        payload: Any = None
        for attempt in range(1, 4):
            try:
                with urllib.request.urlopen(request, timeout=30) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                break
            except urllib.error.HTTPError as exc:
                raise MarketSourceError(
                    6,
                    "finmind_http_error",
                    "FinMind rejected the margin-short covering request",
                    {"http_status": exc.code, "date": trading_day.isoformat()},
                ) from exc
            except (urllib.error.URLError, TimeoutError) as exc:
                if attempt < 3:
                    time.sleep(0.5 * attempt)
                    continue
                raise MarketSourceError(
                    6,
                    "finmind_unavailable",
                    "FinMind margin-short covering service is unavailable after three attempts",
                    {"date": trading_day.isoformat(), "attempts": attempt},
                ) from exc
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise MarketSourceError(
                    6,
                    "finmind_invalid_response",
                    "FinMind margin-short covering response is not valid JSON",
                    {"date": trading_day.isoformat()},
                ) from exc
        provider_status = payload.get("status") if isinstance(payload, dict) else None
        if provider_status not in (None, 200, "200"):
            raise MarketSourceError(
                6,
                "finmind_provider_error",
                "FinMind reported an unsuccessful margin-short covering response",
                {"date": trading_day.isoformat(), "provider_status": provider_status},
            )
        day_rows = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(day_rows, list):
            raise MarketSourceError(
                6,
                "finmind_invalid_response",
                "FinMind margin-short covering response has no data array",
                {"date": trading_day.isoformat()},
            )
        return day_rows

    rows: list[dict[str, Any]] = []
    if request_days:
        with ThreadPoolExecutor(max_workers=min(24, len(request_days))) as executor:
            futures = [executor.submit(fetch_one_day, day) for day in request_days]
            for future in as_completed(futures):
                rows.extend(future.result())

    required_fields = {
        "date",
        "stock_id",
        "MarginShortSalesShortSales",
        "MarginShortSalesShortCovering",
    }
    by_date: dict[str, list[dict[str, int]]] = {}
    seen: set[tuple[str, str]] = set()

    def exact_nonnegative_integer(value: Any, field: str, row_date: str, stock_id: str) -> int:
        if isinstance(value, bool):
            raise MarketSourceError(4, "numeric_value_invalid", f"{field} is invalid")
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise MarketSourceError(4, "numeric_value_invalid", f"{field} is invalid") from exc
        if not math.isfinite(number) or not number.is_integer() or number < 0:
            raise MarketSourceError(
                4,
                "numeric_value_invalid",
                f"{field} is not a valid nonnegative integer quantity",
                {"date": row_date, "stock_id": stock_id},
            )
        return int(number)

    for row in rows:
        if not isinstance(row, dict):
            raise MarketSourceError(4, "invalid_dataset", "FinMind row is not an object")
        row_date = str(row.get("date", "")).strip()
        stock_id = str(row.get("stock_id", "")).strip()
        try:
            parsed_date = date.fromisoformat(row_date)
        except ValueError as exc:
            raise MarketSourceError(4, "date_invalid", "FinMind margin-short date is invalid") from exc
        if parsed_date < start_date or parsed_date > end_date:
            raise MarketSourceError(4, "date_mismatch", "FinMind margin-short date is outside request")
        if re.fullmatch(r"[1-9][0-9]{3}", stock_id) is None:
            continue
        missing = required_fields - set(row)
        if missing:
            raise MarketSourceError(
                4,
                "schema_mismatch",
                "FinMind margin-short fields do not match the contract",
                {"date": row_date, "stock_id": stock_id, "missing_fields": sorted(missing)},
            )
        identity = (row_date, stock_id)
        if identity in seen:
            raise MarketSourceError(
                4,
                "margin_short_stock_date_duplicated",
                "FinMind returned duplicate margin-short stock-date rows",
                {"date": row_date, "stock_id": stock_id},
            )
        seen.add(identity)
        by_date.setdefault(row_date, []).append(
            {
                "short_sales": exact_nonnegative_integer(
                    row["MarginShortSalesShortSales"],
                    "MarginShortSalesShortSales",
                    row_date,
                    stock_id,
                ),
                "short_covering": exact_nonnegative_integer(
                    row["MarginShortSalesShortCovering"],
                    "MarginShortSalesShortCovering",
                    row_date,
                    stock_id,
                ),
            }
        )

    normalized: list[dict[str, Any]] = []
    for row_date, eligible_rows in sorted(by_date.items()):
        covering_count = sum(
            row["short_covering"] > row["short_sales"] for row in eligible_rows
        )
        new_shorting_count = sum(
            row["short_sales"] > row["short_covering"] for row in eligible_rows
        )
        equal_count = len(eligible_rows) - covering_count - new_shorting_count
        active_count = covering_count + new_shorting_count
        if active_count < 100:
            raise MarketSourceError(
                4,
                "margin_short_active_universe_too_small",
                "FinMind margin-short day has fewer than 100 active securities",
                {
                    "date": row_date,
                    "eligible_security_count": len(eligible_rows),
                    "active_security_count": active_count,
                },
            )
        short_sales = sum(row["short_sales"] for row in eligible_rows)
        short_covering = sum(row["short_covering"] for row in eligible_rows)
        normalized.append(
            {
                "date": row_date,
                "market": "TAIWAN_MIXED",
                "scope": "numeric_four_digit_margin_short_covering_breadth",
                "eligible_security_count": len(eligible_rows),
                "active_security_count": active_count,
                "covering_security_count": covering_count,
                "new_shorting_security_count": new_shorting_count,
                "equal_security_count": equal_count,
                "margin_short_sales_shares": short_sales,
                "margin_short_covering_shares": short_covering,
                "net_margin_short_covering_shares": short_covering - short_sales,
                "margin_short_covering_breadth": covering_count / active_count,
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            }
        )
    return normalized


def _fetch_finmind_derivatives_positioning(
    token: str,
    start_date: date,
    end_date: date,
    *,
    participant_label: str,
    normalized_investor: str,
) -> list[dict[str, Any]]:
    """Fetch and normalize one exact TX/TXO institutional participant."""

    if end_date < start_date:
        raise MarketSourceError(2, "invalid_date_range", "End date cannot precede start date")

    required_fields = {
        "date",
        "institutional_investors",
        "long_deal_volume",
        "short_deal_volume",
        "long_open_interest_balance_volume",
        "short_open_interest_balance_volume",
    }

    def provider_rows(dataset: str, data_id: str) -> list[dict[str, Any]]:
        query = urllib.parse.urlencode(
            {
                "dataset": dataset,
                "data_id": data_id,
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
            raise MarketSourceError(
                6,
                "finmind_http_error",
                "FinMind rejected the institutional data request",
                {"dataset": dataset, "http_status": exc.code},
            ) from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise MarketSourceError(
                6,
                "finmind_unavailable",
                "FinMind institutional data is unavailable",
                {"dataset": dataset},
            ) from exc
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MarketSourceError(
                6,
                "finmind_invalid_response",
                "FinMind institutional response is invalid JSON",
                {"dataset": dataset},
            ) from exc
        rows = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(rows, list) or not rows:
            raise MarketSourceError(
                4,
                "institutional_dataset_empty",
                "FinMind institutional dataset returned no observations",
                {"dataset": dataset},
            )
        if not all(isinstance(row, dict) for row in rows):
            raise MarketSourceError(
                4,
                "institutional_dataset_invalid",
                "FinMind institutional dataset contains invalid rows",
                {"dataset": dataset},
            )
        missing = required_fields - set(rows[0])
        if missing:
            raise MarketSourceError(
                4,
                "institutional_schema_mismatch",
                "FinMind institutional fields do not match the contract",
                {"dataset": dataset, "missing_fields": sorted(missing)},
            )
        return rows

    normalized: list[dict[str, Any]] = []
    for market, data_id, dataset in (
        ("futures", "TX", "TaiwanFuturesInstitutionalInvestors"),
        ("options", "TXO", "TaiwanOptionInstitutionalInvestors"),
    ):
        identifier_fields = ("name", "futures_id", "option_id")
        participant_rows = [
            row
            for row in provider_rows(dataset, data_id)
            if str(row.get("institutional_investors", "")).strip()
            == participant_label
            and any(str(row.get(field, "")).strip() == data_id for field in identifier_fields)
        ]
        for row in participant_rows:
            option_type = None
            if market == "options":
                option_type_map = {
                    "買權": "call",
                    "CALL": "call",
                    "call": "call",
                    "賣權": "put",
                    "PUT": "put",
                    "put": "put",
                }
                option_type = option_type_map.get(str(row.get("call_put", "")).strip())
                if option_type is None:
                    raise MarketSourceError(
                        4,
                        "institutional_schema_mismatch",
                        "FinMind option institutional row is missing call/put identity",
                        {"dataset": dataset},
                    )
            try:
                row_date = date.fromisoformat(str(row["date"]))
                values = {
                    "long_deal_volume": int(row["long_deal_volume"]),
                    "short_deal_volume": int(row["short_deal_volume"]),
                    "long_open_interest": int(row["long_open_interest_balance_volume"]),
                    "short_open_interest": int(row["short_open_interest_balance_volume"]),
                }
            except (KeyError, TypeError, ValueError) as exc:
                raise MarketSourceError(
                    4,
                    "institutional_dataset_invalid",
                    "FinMind institutional row contains invalid values",
                    {"dataset": dataset},
                ) from exc
            if not start_date <= row_date <= end_date or any(value < 0 for value in values.values()):
                raise MarketSourceError(
                    4,
                    "institutional_dataset_invalid",
                    "FinMind institutional row is outside the requested contract",
                    {"dataset": dataset},
                )
            normalized.append(
                {
                    "date": row_date.isoformat(),
                    "market": market,
                    "product": data_id,
                    "option_type": option_type,
                    "investor": normalized_investor,
                    **values,
                    "observation_status": "complete",
                }
            )
    if not normalized:
        raise MarketSourceError(
            4,
            "institutional_dataset_empty",
            f"FinMind returned no {normalized_investor} derivatives observations",
        )
    identities = [
        (row["date"], row["market"], row["option_type"])
        for row in normalized
    ]
    if len(identities) != len(set(identities)):
        raise MarketSourceError(
            4,
            "institutional_dataset_ambiguous",
            "FinMind institutional data contains duplicate directional identities",
        )
    identities_by_date: dict[str, set[tuple[str, str | None]]] = {}
    for row in normalized:
        identities_by_date.setdefault(row["date"], set()).add(
            (row["market"], row["option_type"])
        )
    required_identities = {
        ("futures", None),
        ("options", "call"),
        ("options", "put"),
    }
    incomplete_dates = sorted(
        day_text
        for day_text, date_identities in identities_by_date.items()
        if date_identities != required_identities
    )
    if incomplete_dates:
        raise MarketSourceError(
            4,
            "institutional_dataset_incomplete",
            "FinMind institutional date is missing a directional identity",
            {"dates": incomplete_dates},
        )
    return sorted(
        normalized,
        key=lambda row: (row["date"], row["market"], str(row["option_type"])),
    )


def fetch_finmind_foreign_derivatives_positioning(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Fetch and normalize foreign TX futures and TXO options positioning."""

    return _fetch_finmind_derivatives_positioning(
        token,
        start_date,
        end_date,
        participant_label="外資",
        normalized_investor="foreign",
    )


def fetch_finmind_dealer_derivatives_positioning(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Fetch and normalize dealer TX futures and TXO options positioning."""

    return _fetch_finmind_derivatives_positioning(
        token,
        start_date,
        end_date,
        participant_label="自營商",
        normalized_investor="dealer",
    )


def fetch_taifex_index_margin() -> str:
    """取得 TAIFEX 保證金頁面的原始 HTML。"""

    request = urllib.request.Request(
        TAIFEX_INDEX_MARGIN_URL,
        headers={"User-Agent": "AI-Quant-Lab-Market-Tool/1.0"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.read().decode("utf-8")
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
        raise MarketSourceError(
            6,
            "taifex_margin_unavailable",
            "臺灣期貨交易所保證金資料暫時不可用",
        ) from exc
    except UnicodeDecodeError as exc:
        raise MarketSourceError(
            6,
            "taifex_margin_unavailable",
            "臺灣期貨交易所保證金資料編碼無法解析",
        ) from exc


def read_shioaji_secrets() -> tuple[str, str]:
    """只讀取允許注入的 Shioaji secrets，不輸出其內容。"""

    api_key = os.environ.get("SHIOAJI_API_KEY")
    secret_key = os.environ.get("SHIOAJI_SECRET_KEY")
    if not api_key or not secret_key:
        raise MarketSourceError(3, "secret_unavailable", "Shioaji 即時行情必要秘密不可用")
    return api_key, secret_key


def import_shioaji() -> Any:
    """靜默載入 SDK，避免第三方套件污染 CLI 輸出。"""

    output = io.StringIO()
    try:
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            import shioaji as sj
    except Exception as exc:
        raise MarketSourceError(3, "sdk_unavailable", "Shioaji SDK 不可用") from exc
    return sj


def shioaji_login_arguments(
    sdk: Any,
    api_key: str,
    secret_key: str,
) -> dict[str, object]:
    """Build read-only login kwargs across Shioaji 1.2 and 1.7."""

    arguments: dict[str, object] = {
        "api_key": api_key,
        "secret_key": secret_key,
        "subscribe_trade": False,
        "receive_window": 30000,
    }
    match = re.match(r"^(\d+)\.(\d+)", str(getattr(sdk, "__version__", "")))
    if match is None or (int(match.group(1)), int(match.group(2))) < (1, 7):
        arguments["fetch_contract"] = True
    return arguments


@contextmanager
def realtime_session(
    sdk: Any,
    api_key: str,
    secret_key: str,
):
    """建立嚴格唯讀的 Shioaji session，並保證離開時登出。"""

    api = None
    output = io.StringIO()
    try:
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            api = sdk.Shioaji(simulation=False)
            api.login(**shioaji_login_arguments(sdk, api_key, secret_key))
    except MarketSourceError:
        raise
    except Exception as exc:
        raise MarketSourceError(
            6,
            "market_data_service_error",
            "永豐即時行情服務呼叫失敗",
            {"exception_type": type(exc).__name__},
        ) from exc
    try:
        yield api, str(getattr(sdk, "__version__", "unknown"))
    finally:
        if api is not None:
            with contextlib.suppress(Exception):
                with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                    api.logout()


# Solace session events as Shioaji passes them on (response code, event code,
# info, event text): 1 and 2 are a session that went down, 12 one that is
# reconnecting and 13 one that reconnected. 0 (up) and 16 (subscribed or
# unsubscribed) are the ordinary ones. An event that cannot be read, or whose
# text speaks of a reconnect or a session going down, counts as a break.
STREAM_BREAK_EVENT_CODES = frozenset({1, 2, 12, 13})


def session_event_breaks_stream(event: Any) -> bool:
    try:
        code = event[1]
        words = " ".join(str(item) for item in event[2:]).lower()
    except Exception:  # noqa: BLE001
        return True
    return code in STREAM_BREAK_EVENT_CODES or "reconnect" in words or "down" in words or "disconnect" in words


def subscribe_futures_trades(sdk: Any, api: Any, contract: Any, on_trade: Any, on_down: Any):
    """Subscribe one futures contract's market trades on a logged-in session.

    Market data only: this is the quote stream of the contract (every trade the
    exchange reports, trial matches flagged), not ``subscribe_trade``, the
    account's own order and fill reports, which stays off. A subscription is
    not another connection; it rides the session's login. ``on_trade`` gets
    each pushed trade and ``on_down`` is told when the SDK reports the session
    down, reconnecting or reconnected (trades sent meanwhile are not sent
    again); both run on the SDK's thread. Returns a callable that ends the
    subscription and never raises.
    """

    stream = api if callable(getattr(api, "subscribe", None)) else getattr(api, "quote", None)
    owner = api if callable(getattr(api, "set_on_tick_fop_v1_callback", None)) else stream
    kinds = getattr(sdk, "QuoteType", None) or getattr(getattr(sdk, "constant", None), "QuoteType", None)
    versions = getattr(sdk, "QuoteVersion", None) or getattr(getattr(sdk, "constant", None), "QuoteVersion", None)
    output = io.StringIO()
    try:
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            owner.set_on_tick_fop_v1_callback(on_trade)
            down = getattr(api, "set_session_down_callback", None)
            if callable(down):
                down(on_down)
            events = getattr(api, "set_event_callback", None)
            if callable(events):
                events(lambda *event: on_down() if session_event_breaks_stream(event) else None)
            stream.subscribe(contract, quote_type=kinds.Tick, version=versions.v1)
    except Exception as exc:
        raise MarketSourceError(
            6,
            "market_data_service_error",
            "永豐即時行情訂閱失敗",
            {"exception_type": type(exc).__name__},
        ) from exc

    def unsubscribe() -> None:
        with contextlib.suppress(Exception):
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                stream.unsubscribe(contract, quote_type=kinds.Tick, version=versions.v1)

    return unsubscribe
