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
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from datetime import date, datetime
from typing import Any, Iterable


FINMIND_API = "https://api.finmindtrade.com/api/v4/data"
TAIFEX_INDEX_MARGIN_URL = "https://www.taifex.com.tw/cht/5/indexMargingDetail"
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


def fetch_finmind_foreign_derivatives_positioning(
    token: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Fetch and normalize foreign TX futures and TXO options positioning."""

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
        foreign_rows = [
            row
            for row in provider_rows(dataset, data_id)
            if str(row.get("institutional_investors", "")).strip() == "外資"
            and any(str(row.get(field, "")).strip() == data_id for field in identifier_fields)
        ]
        for row in foreign_rows:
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
                    "investor": "foreign",
                    **values,
                    "observation_status": "complete",
                }
            )
    if not normalized:
        raise MarketSourceError(
            4,
            "institutional_dataset_empty",
            "FinMind returned no foreign derivatives observations",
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
