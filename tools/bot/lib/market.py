"""行情：bot 只讀行情，不查帳、不下單。

正式環境走主機上既有的 Host Broker gateway（Unix socket），由它帶著永豐金鑰
去跑 Market Tool 的唯讀命令；bot 自己不碰金鑰，也不直接呼叫 Shioaji。
"""
from __future__ import annotations

import json
import os
import socket
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Protocol


class MarketUnavailable(Exception):
    """行情這一次讀不到。對 bot 來說只是「這一分鐘沒有新價」，不是要上鎖的事。"""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Quote:
    contract: str
    last: float
    bid: float | None
    ask: float | None
    observed_at: str


@dataclass(frozen=True)
class Contract:
    code: str
    delivery_month: str
    last_trading_date: str


class Market(Protocol):
    def contracts(self, product: str, day: date) -> list[Contract]: ...
    def quote(self, product: str, contract: str, max_age_seconds: int) -> Quote: ...
    def opening_window(self, contract: str, day: date, through: str, name: str) -> Path: ...


def front_contract(contracts: list[Contract], day: date) -> Contract:
    """最近月：最後交易日不早於今天的那些裡面，交割月最小的一個。"""
    live = [item for item in contracts if item.last_trading_date and item.last_trading_date.replace("/", "-") >= day.isoformat()]
    if not live:
        raise MarketUnavailable("front_contract_unavailable")
    return min(live, key=lambda item: (item.delivery_month, item.code))


def _positive(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        return None
    return float(value)


class GatewayMarket:
    def __init__(
        self,
        *,
        socket_path: str | None = None,
        context: str | None = None,
        gateway_realtime_dir: str | None = None,
        local_realtime_dir: str | None = None,
        timeout_seconds: float = 45.0,
    ) -> None:
        env = os.environ
        self.socket_path = socket_path or env.get("AIQL_BOT_GATEWAY_SOCKET", "/run/aiql-broker/broker.sock")
        self.context = context or env.get("AIQL_BOT_MARKET_CONTEXT", "/opt/aiql/workspace/automation/agent-paper-market-context.json")
        # gateway 認的路徑與 bot 自己看到的路徑可以不同（bot 不在 Paper 容器裡時）。
        self.gateway_dir = (gateway_realtime_dir or env.get("AIQL_BOT_REALTIME_DIR_GATEWAY", "/opt/aiql/workspace/data/market/realtime")).rstrip("/")
        self.local_dir = Path(local_realtime_dir or env.get("AIQL_BOT_REALTIME_DIR_LOCAL", self.gateway_dir))
        self.timeout = timeout_seconds

    def _call(self, command: str, arguments: list[str], output_name: str) -> dict[str, Any]:
        request = {
            "schema_version": 1,
            "tool": "market",
            "arguments": [command, *arguments, "--context", self.context, "--format", "json", "--output", f"{self.gateway_dir}/{output_name}"],
        }
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.settimeout(self.timeout)
                client.connect(self.socket_path)
                client.sendall(json.dumps(request, ensure_ascii=False).encode("utf-8") + b"\n")
                chunks = []
                while True:
                    chunk = client.recv(65536)
                    if not chunk:
                        break
                    chunks.append(chunk)
            response = json.loads(b"".join(chunks).decode("utf-8"))
        except socket.timeout as exc:
            raise MarketUnavailable(f"market_{command.replace('-', '_')}_timeout") from exc
        except (OSError, ValueError) as exc:
            raise MarketUnavailable("market_gateway_unreachable") from exc
        envelope: dict[str, Any] | None = None
        for line in reversed(str(response.get("stdout", "")).strip().splitlines()):
            try:
                candidate = json.loads(line)
            except ValueError:
                continue
            if isinstance(candidate, dict):
                envelope = candidate
                break
        if envelope is None:
            raise MarketUnavailable(f"market_{command.replace('-', '_')}_failed")
        if response.get("exit_code") != 0 or envelope.get("status") != "ok":
            error = envelope.get("error") if isinstance(envelope.get("error"), dict) else {}
            code = error.get("code") if isinstance(error.get("code"), str) else None
            if envelope.get("status") == "stale":
                code = "quote_stale"
            raise MarketUnavailable(code or f"market_{command.replace('-', '_')}_failed")
        data = envelope.get("data")
        if not isinstance(data, dict) or data.get("read_only") is not True or data.get("order_effect") != "none":
            raise MarketUnavailable(f"market_{command.replace('-', '_')}_invalid")
        return data

    def contracts(self, product: str, day: date) -> list[Contract]:
        data = self._call("contracts", ["--product", product], f"bot-{product.lower()}-contracts-{day.isoformat()}.json")
        rows = data.get("contracts")
        if data.get("product") != product or not isinstance(rows, list):
            raise MarketUnavailable("market_contracts_invalid")
        return [
            Contract(code=str(row.get("code", "")), delivery_month=str(row.get("delivery_month", "")), last_trading_date=str(row.get("last_trading_date", "")))
            for row in rows
            if isinstance(row, dict)
        ]

    def quote(self, product: str, contract: str, max_age_seconds: int) -> Quote:
        data = self._call(
            "quote",
            ["--product", product, "--contract", contract, "--max-age-seconds", str(max_age_seconds)],
            f"bot-quote-{contract.lower()}.json",
        )
        observation = data.get("observation")
        if not isinstance(observation, dict) or observation.get("contract") != contract or observation.get("fresh") is not True:
            raise MarketUnavailable("quote_invalid")
        last = _positive(observation.get("last"))
        if last is None:
            raise MarketUnavailable("quote_price_invalid")
        return Quote(
            contract=contract,
            last=last,
            bid=_positive(observation.get("bid_price")),
            ask=_positive(observation.get("ask_price")),
            observed_at=str(observation.get("observed_at", "")),
        )

    def opening_window(self, contract: str, day: date, through: str, name: str) -> Path:
        data = self._call(
            "opening-window",
            ["--product", "TX", "--contract", contract, "--date", day.isoformat(), "--through", through],
            name,
        )
        if data.get("completed") is not True or data.get("date") != day.isoformat() or data.get("contract") != contract:
            raise MarketUnavailable("opening_window_invalid")
        return self.local_dir / name
