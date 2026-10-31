"""Synthetic SDK transport for the real Broker CLI; never imports Shioaji.

Only tests invoke this executable. All state belongs to their temporary tree;
the normal Context, Risk Authorization and execution-chain validators run.
"""
import contextlib
from datetime import datetime, timedelta
import json
from pathlib import Path
import socket
import sys
from types import SimpleNamespace as NS
from unittest.mock import patch

from tools.broker.bin import broker


def namespace(value):
    if isinstance(value, dict):
        return NS(**{key: namespace(item) for key, item in value.items()})
    if isinstance(value, list):
        return [namespace(item) for item in value]
    return value


class Order:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


class SyntheticSDK:
    def __init__(self, state, at, command):
        self.state, self.at, self.command = state, at, command
        self.futopt_account = NS(account_type="F", signed=False)
        # The fixture's front month defaults to October 2026; a test may move it
        # with the state key delivery_month (YYYYMM). The TAIFEX month code is
        # A..L and the year digit is the last digit of the year.
        delivery = str(state.get("delivery_month", "202610"))
        year, month = int(delivery[:4]), int(delivery[4:])
        first = datetime(year, month, 1)
        third_wednesday = first + timedelta(days=(2 - first.weekday()) % 7 + 14)
        code = "TMF" + "ABCDEFGHIJKL"[month - 1] + delivery[3]
        self.contract = NS(code="TMFR1", symbol="TMFR1", category="TMF", delivery_month=delivery, delivery_date=third_wednesday.strftime("%Y/%m/%d"), reference=45000, limit_up=49500, limit_down=40500, unit=10, security_type="FUT", exchange="TAIFEX")
        self.Contracts = NS(Futures={"TMFR1": self.contract})
        self.contracts = NS(get=lambda value: NS(code=value, security_type="FUT", exchange="TAIFEX") if value == code else None,
                            info=lambda _: NS(code=code, symbol="TMF" + delivery, category="TMF", delivery_month=delivery))
        self.position_code = code

    def raw_trade(self, value):
        filled = value["status"] == "Filled"
        return NS(contract=self.contract,
                  order=NS(id=value["id"], custom_field=value["custom_field"], action=value["action"], price=value["price"], quantity=1, account=self.futopt_account),
                  status=NS(status="Cancelled" if filled and self.state.get("contradictory_fill") else value["status"], status_code="00", order_quantity=1, deal_quantity=1 if filled else 0, cancel_quantity=1 if value["status"] == "Cancelled" else 0,
                            deals=[NS(price=value["price"], quantity=1, ts=datetime.fromisoformat(value["filled_at"]).timestamp())] if filled else []))

    def place_order(self, *, contract, order, timeout):
        assert contract.code == "TMFR1" and order.quantity == 1
        trades = self.state.setdefault("trades", [])
        price = float(order.price or self.state.get("mark", 45000))
        value = {"id": f"fixture-{len(trades)+1}", "custom_field": order.custom_field, "action": order.action, "price": price, "filled_at": self.at, "status": "Filled"}
        trades.append(value)
        change = 1 if order.action == "Buy" else -1
        old = self.state.get("net", 0)
        if old * change < 0 and self.state.get("defer_close_count", 0):
            self.state["defer_close_count"] -= 1
            value["status"] = "Submitted"
            self.state["submit_count"] = self.state.get("submit_count", 0) + 1
            return self.raw_trade(value)
        if old * change < 0 and self.state.get("cancel_close_count", 0):
            self.state["cancel_close_count"] -= 1
            value["status"] = "Cancelled"
            self.state["submit_count"] = self.state.get("submit_count", 0) + 1
            return self.raw_trade(value)
        if old and old * change < 0:
            self.state["realized"] = self.state.get("realized", 0) + (price - self.state["entry"]) * old * 10
        else:
            self.state["entry"] = price
        self.state["net"] = old + change
        self.state["submit_count"] = self.state.get("submit_count", 0) + 1
        if self.state.get("lose_entry_ack") and len(trades) == 1:
            self.state["lose_entry_ack"] = False
            raise TimeoutError("synthetic lost acknowledgement after accepted fill")
        return self.raw_trade(value)

    def update_status(self, *, account=None, trade=None, timeout):
        self.state["refresh_count"] = self.state.get("refresh_count", 0) + 1
        if self.command == "simulation-snapshot" and self.state.get("snapshot_failures", 0):
            self.state["snapshot_failures"] -= 1
            fault = type("ShioajiTimeoutError", (TimeoutError,), {"__module__": "shioaji"})
            raise fault("synthetic read timeout")

    def list_trades(self):
        return [self.raw_trade(value) for value in self.state.get("trades", [])]

    def list_positions(self, **_):
        net = self.state.get("net", 0)
        if not net:
            return []
        return [NS(code=self.state.get("position_code", self.position_code), direction="Buy" if net > 0 else "Sell", quantity=abs(net), price=self.state["entry"], last_price=self.state.get("mark", 45000), pnl=self.unrealized())]

    def unrealized(self):
        return (self.state.get("mark", 45000) - self.state.get("entry", 45000)) * self.state.get("net", 0) * 10

    def margin(self, **_):
        equity = 200000 + self.state.get("realized", 0) + self.unrealized()
        return NS(equity=equity, equity_amount=equity, available_margin=equity - abs(self.state.get("net", 0))*31800, future_settle_profitloss=self.state.get("realized", 0))

    def cancel_order(self, trade, timeout):
        value = next(value for value in self.state["trades"] if value["id"] == trade.order.id)
        if value["status"] != "Filled":
            value["status"] = "Cancelled"
        self.state["cancel_count"] = self.state.get("cancel_count", 0) + 1


def main():
    state_path, at, *arguments = sys.argv[1:]
    state_file = Path(state_path)
    state = json.loads(state_file.read_text())
    api = SyntheticSDK(state, at, arguments[0])
    constants = namespace({"Action": {"Buy": "Buy", "Sell": "Sell"}, "FuturesPriceType": {"LMT": "LMT", "MKT": "MKT"}, "OrderType": {"ROD": "ROD", "IOC": "IOC", "FOK": "FOK"}, "FuturesOCType": {"Auto": "Auto"}})
    sdk = NS(FuturesOrder=Order, Action=constants.Action, FuturesPriceType=constants.FuturesPriceType, OrderType=constants.OrderType, FuturesOCType=constants.FuturesOCType)

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            value = cls.fromisoformat(at)
            return value.astimezone(tz) if tz else value.replace(tzinfo=None)

    @contextlib.contextmanager
    def simulation(**_):
        yield api, sdk, [api.futopt_account], "1.7.3"

    # JSON Contexts remain fully validated without an optional YAML dependency.
    broker.yaml = NS(safe_load=json.loads, YAMLError=json.JSONDecodeError)
    try:
        snapshot_at = datetime.fromisoformat(at) - timedelta(seconds=state.get("snapshot_age_seconds", 0) if arguments[0] == "simulation-snapshot" else 0)
        captured = []
        with patch.object(broker, "simulation_session", simulation), patch.object(broker, "datetime", FrozenDatetime), patch.object(broker, "now_iso", return_value=snapshot_at.isoformat()), patch.object(socket, "socket", side_effect=AssertionError("network forbidden in lifecycle fixture")), patch.object(sys, "argv", [broker.__file__, *arguments]), patch.object(broker, "emit", side_effect=lambda envelope, _: captured.append(envelope)):
            code = broker.main()
        envelope = captured[0]
    finally:
        state_file.write_text(json.dumps(state), encoding="utf-8")
    print(json.dumps(envelope, ensure_ascii=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
