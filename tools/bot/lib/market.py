"""行情：bot 只讀行情，不查帳、不下單。

bot 向主機上的行情服務（`market serve`）要報價。那個服務持有一條永豐的唯讀
行情連線，所有 bot 共用，登入次數與查詢頻率也由它自己限制；bot 不碰金鑰、
不登入永豐，也碰不到舊 Paper 的 broker 通道。bot 能問的只有三件事：某商品
某交割月份現在的報價、開盤前預約當天的開盤區間，以及開盤後取回那個區間。
開盤區間的 K 棒是行情服務從開盤那一刻起用逐筆成交組出來的，所以要先預約；
沒預約到的那一天就沒有開盤區間。
"""
from __future__ import annotations

import json
import os
import re
import socket
from dataclasses import dataclass
from datetime import date
from typing import Any, Protocol

# 回應超過這個大小就不是行情服務的回應（開盤區間三十根 K 棒不到十 KB）。
MAX_RESPONSE_BYTES = 1024 * 1024
_CODE = re.compile(r"[a-z][a-z0-9_]{1,63}")
_CONTRACT = re.compile(r"[A-Z0-9]{2,20}")
_ROOTS = {"TX": "TXF", "TMF": "TMF"}


class MarketUnavailable(Exception):
    """行情這一次讀不到。對 bot 來說只是「這一分鐘沒有新價」，不是要上鎖的事。"""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Quote:
    contract: str  # 永豐的明確契約代碼，例如 TMFL6
    delivery_month: str
    last: float
    bid: float | None
    ask: float | None
    # 當盤到這一刻為止的最高與最低；拿不到或和成交價矛盾時是 None。
    high: float | None
    low: float | None
    observed_at: str
    # 當盤的開盤價；拿不到或落在當盤最高最低之外時是 None。
    open: float | None = None


class Market(Protocol):
    def quote(self, product: str, delivery_month: str, max_age_seconds: int) -> Quote: ...

    def watch_opening_window(self, product: str, delivery_month: str, day: date, through: str) -> None:
        """開盤前預約當天的開盤區間；已經預約過再問一次也算成功。"""

    def opening_window(self, product: str, delivery_month: str, day: date, through: str) -> dict[str, Any]:
        """回傳 Market Tool 的 opening-window envelope（整份，給訊號程式當證據）。"""


def _positive(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        return None
    return float(value)


class ServiceMarket:
    def __init__(self, *, socket_path: str | None = None, timeout_seconds: float = 40.0) -> None:
        self.socket_path = socket_path or os.environ.get("AIQL_BOT_MARKET_SOCKET", "/run/aiql-market/market.sock")
        self.timeout = timeout_seconds

    def _ask(self, request: dict[str, Any]) -> dict[str, Any]:
        """送一個請求，回傳狀態是 ok 的 envelope；其餘一律是 MarketUnavailable。"""
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.settimeout(self.timeout)
                client.connect(self.socket_path)
                client.sendall(json.dumps({"schema_version": 1, **request}, separators=(",", ":")).encode("utf-8") + b"\n")
                chunks, size = [], 0
                while True:
                    chunk = client.recv(65536)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > MAX_RESPONSE_BYTES:
                        raise MarketUnavailable("market_service_response_invalid")
                    chunks.append(chunk)
        except socket.timeout as exc:
            raise MarketUnavailable("market_service_timeout") from exc
        except OSError as exc:
            raise MarketUnavailable("market_service_unreachable") from exc
        try:
            envelope = json.loads(b"".join(chunks).decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise MarketUnavailable("market_service_response_invalid") from exc
        if not isinstance(envelope, dict) or envelope.get("tool") != "market":
            raise MarketUnavailable("market_service_response_invalid")
        status = envelope.get("status")
        if status == "stale":
            raise MarketUnavailable("quote_stale")
        if status != "ok":
            error = envelope.get("error") if isinstance(envelope.get("error"), dict) else {}
            code = error.get("code")
            raise MarketUnavailable(code if isinstance(code, str) and _CODE.fullmatch(code) else "market_service_failed")
        data = envelope.get("data")
        if envelope.get("command") != request["command"] or not isinstance(data, dict) or data.get("read_only") is not True or data.get("order_effect") != "none":
            raise MarketUnavailable("market_service_response_invalid")
        return envelope

    def quote(self, product: str, delivery_month: str, max_age_seconds: int) -> Quote:
        envelope = self._ask({"command": "quote", "product": product, "delivery_month": delivery_month, "max_age_seconds": max_age_seconds})
        observation = envelope["data"].get("observation")
        if (
            not isinstance(observation, dict)
            or observation.get("product") != product
            or observation.get("delivery_month") != delivery_month
            or observation.get("fresh") is not True
            or not isinstance(observation.get("contract"), str)
            or not _CONTRACT.fullmatch(observation["contract"])
        ):
            raise MarketUnavailable("quote_invalid")
        last = _positive(observation.get("last"))
        if last is None:
            raise MarketUnavailable("quote_price_invalid")
        high, low = _positive(observation.get("high")), _positive(observation.get("low"))
        opening = _positive(observation.get("open"))
        if opening is not None and ((high is not None and opening > high) or (low is not None and opening < low)):
            opening = None
        return Quote(
            contract=observation["contract"],
            delivery_month=delivery_month,
            last=last,
            bid=_positive(observation.get("bid_price")),
            ask=_positive(observation.get("ask_price")),
            high=high if high is not None and high >= last else None,
            low=low if low is not None and low <= last else None,
            observed_at=str(observation.get("observed_at", "")),
            open=opening,
        )

    def watch_opening_window(self, product: str, delivery_month: str, day: date, through: str) -> None:
        asked = {"product": product, "delivery_month": delivery_month, "date": day.isoformat(), "through": through}
        data = self._ask({"command": "opening-window-watch", **asked})["data"]
        if any(data.get(name) != value for name, value in asked.items()) or data.get("watching") is not True or data.get("account_queries") is not False:
            raise MarketUnavailable("opening_window_watch_invalid")

    def opening_window(self, product: str, delivery_month: str, day: date, through: str) -> dict[str, Any]:
        envelope = self._ask(
            {"command": "opening-window", "product": product, "delivery_month": delivery_month, "date": day.isoformat(), "through": through}
        )
        data = envelope["data"]
        if (
            data.get("product") != product
            or data.get("delivery_month") != delivery_month
            or data.get("canonical_contract") != _ROOTS.get(product, "") + delivery_month
            or data.get("date") != day.isoformat()
            or data.get("through") != through
            or data.get("completed") is not True
            or data.get("account_queries") is not False
        ):
            raise MarketUnavailable("opening_window_invalid")
        return envelope
