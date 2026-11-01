"""Broker CLI 的離線安全與契約測試。"""

from __future__ import annotations

import importlib.util
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "broker.py"
SPEC = importlib.util.spec_from_file_location("broker_cli", MODULE_PATH)
assert SPEC and SPEC.loader
broker_cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(broker_cli)


class SimulationFillEvidenceTests(unittest.TestCase):
    def test_cancelled_requires_complete_zero_fill_proof(self):
        valid = {"status": "Cancelled", "order_quantity": 1, "deal_quantity": 0, "cancel_quantity": 1}
        self.assertEqual(broker_cli.safe_execution_state(valid), "cancelled")
        for changed in ({"deal_quantity": 1}, {"deal_quantity": None}, {"deal_quantity": False},
                        {"cancel_quantity": 0}, {"order_quantity": None}, {"filled_quantity": 1}):
            with self.subTest(changed=changed), self.assertRaises(broker_cli.CliError) as failure:
                broker_cli.safe_execution_state({**valid, **changed})
            self.assertEqual(failure.exception.error_code, "simulation_order_status_inconsistent")

    def test_cancelled_label_cannot_hide_sdk_deals_when_quantity_says_zero(self):
        trade = SimpleNamespace(status=SimpleNamespace(status="Cancelled", status_code="00",
            order_quantity=1, deal_quantity=0, cancel_quantity=1,
            deals=[SimpleNamespace(price=45000, quantity=1, ts=1)]))
        with self.assertRaises(broker_cli.CliError) as failure:
            broker_cli.simulation_order_status(trade)
        self.assertEqual(failure.exception.error_code, "simulation_order_status_inconsistent")

    def test_profit_loss_recovers_exact_cycle_fills_and_filters_ledger_dates(self):
        at=datetime.now(broker_cli.TAIPEI).replace(hour=10,minute=10,second=0,microsecond=0)
        day=at.date().isoformat()
        account=SimpleNamespace(account_type="F",signed=True)
        api=FakeApi(account)
        cycle="agent-paper-"+at.strftime("%Y%m%d")
        def trade(suffix,action,effect,price):
            return SimpleNamespace(contract=SimpleNamespace(code="TMFI6",security_type="FUT"),
                order=SimpleNamespace(account=account,custom_field=hashlib.sha256((cycle+"-"+suffix).encode()).hexdigest()[:6].upper(),action=action,octype=effect,quantity=1),
                status=SimpleNamespace(status="Filled",status_code="00",order_quantity=1,deal_quantity=1,cancel_quantity=0,order_datetime=at,deals=[SimpleNamespace(price=price,quantity=1,ts=at.timestamp())]))
        api.trades=[trade("entry","Sell","New",47153),trade("exit","Buy","Cover",47555)]
        old=SimpleNamespace(code="TMFI6",date=(at.date()-timedelta(days=1)).isoformat())
        current=SimpleNamespace(code="TMFI6",date=at.strftime("%Y%m%d"),quantity=1,entry_price=47153,cover_price=47555,direction="Sell",pnl=-4020,fee=40,tax=18)
        api.list_profit_loss=lambda **kwargs:[old,current]
        @contextmanager
        def simulation(**kwargs): yield api,None,[account],"1.7.3"
        with patch.object(broker_cli,"validate_context",return_value=({"mode":"simulation"},[])),patch.object(broker_cli,"simulation_session",simulation):
            payload,code=broker_cli.command_simulation_profit_loss(SimpleNamespace(context="unused",trading_date=day))
        self.assertEqual(code,0)
        report=payload["data"]
        self.assertEqual(len(report["fills"]),2)
        self.assertEqual(report["round_trip"]["exit_price_twd"],47555)
        self.assertEqual(report["round_trip"]["gross_pnl_twd"],-4020)
        self.assertEqual(report["round_trip"]["net_pnl_twd"],-4078)
        self.assertEqual(report["outside_date_row_count"],1)
        api.list_profit_loss=lambda **kwargs:[]
        with patch.object(broker_cli,"validate_context",return_value=({"mode":"simulation"},[])),patch.object(broker_cli,"simulation_session",simulation):
            payload,_=broker_cli.command_simulation_profit_loss(SimpleNamespace(context="unused",trading_date=day))
        self.assertEqual(payload["data"]["round_trip"]["gross_pnl_twd"],-4020)
        self.assertIsNone(payload["data"]["round_trip"]["net_pnl_twd"])
        api.trades.append(api.trades[-1])
        with patch.object(broker_cli,"validate_context",return_value=({"mode":"simulation"},[])),patch.object(broker_cli,"simulation_session",simulation):
            payload,_=broker_cli.command_simulation_profit_loss(SimpleNamespace(context="unused",trading_date=day))
        self.assertIsNone(payload["data"]["round_trip"])
        api.trades.append(trade("recovery-exit","Buy","Cover",47556))
        with patch.object(broker_cli,"validate_context",return_value=({"mode":"simulation"},[])),patch.object(broker_cli,"simulation_session",simulation):
            payload,_=broker_cli.command_simulation_profit_loss(SimpleNamespace(context="unused",trading_date=day))
        self.assertEqual(len(payload["data"]["fills"]),2)
        self.assertTrue(payload["data"]["ambiguous_cycle_tags"])
        self.assertIsNone(payload["data"]["round_trip"])

    def test_profit_loss_rejects_production_before_login(self):
        with patch.object(broker_cli,"validate_context",return_value=({"mode":"production_read_only"},[])), patch.object(broker_cli,"simulation_session") as session:
            with self.assertRaises(broker_cli.CliError):
                broker_cli.command_simulation_profit_loss(SimpleNamespace(context="unused",trading_date="2026-09-09"))
            session.assert_not_called()

    def test_realized_profit_loss_reads_simulation_and_redacts_identifiers(self):
        today = datetime.now(broker_cli.TAIPEI).date().isoformat()
        account = SimpleNamespace(account_type="F", signed=True)
        row = SimpleNamespace(code="TMFI6", date=today, quantity=1, entry_price=47153,
                              cover_price=47550, direction="Sell", pnl=-3970,
                              fee=40, tax=18, id="PRIVATE", dseq="PRIVATE")
        api = FakeApi(account)
        api.list_profit_loss = lambda **kwargs: [row]
        @contextmanager
        def simulation(**kwargs):
            yield api, None, [account], "1.7.3"
        with patch.object(broker_cli,"validate_context",return_value=({"mode":"simulation"},[])), patch.object(broker_cli,"simulation_session",simulation):
            payload, code = broker_cli.command_simulation_profit_loss(SimpleNamespace(context="unused",trading_date=today))
        self.assertEqual(code,0)
        record=payload["data"]["records"][0]
        self.assertEqual(record["net_pnl_twd"],-4028)
        self.assertNotIn("PRIVATE",json.dumps(payload))

    def test_status_keeps_actual_deals_without_broker_identifiers(self):
        first_fill = datetime(2026, 9, 23, 15, 1, 1, tzinfo=ZoneInfo("Asia/Taipei"))
        last_fill = first_fill + timedelta(seconds=1)
        trade = SimpleNamespace(status=SimpleNamespace(
            status="Filled", status_code="00", order_quantity=3,
            deal_quantity=3, cancel_quantity=0,
            deals=[SimpleNamespace(price=47550, quantity=1, ts=first_fill.timestamp(), seq="PRIVATE"),
                   SimpleNamespace(price=47553, quantity=2, ts=last_fill.timestamp(), seq="PRIVATE")],
        ))
        actual = broker_cli.simulation_order_status(trade)
        self.assertEqual(actual.get("fill_price"), 47552)
        self.assertEqual(actual.get("filled_quantity"), 3)
        self.assertEqual(actual.get("filled_at"), last_fill.isoformat())
        self.assertNotIn("PRIVATE", json.dumps(actual))

    def test_missing_or_incomplete_deals_do_not_invent_a_fill_price(self):
        for deals in ([], [SimpleNamespace(price=47550, quantity=1)],
                      [SimpleNamespace(price=float("nan"), quantity=2)],
                      [SimpleNamespace(price=0, quantity=2)]):
            with self.subTest(deals=deals):
                trade = SimpleNamespace(order=SimpleNamespace(price=47000), status=SimpleNamespace(
                    status="Filled", status_code="00", order_quantity=2,
                    deal_quantity=2, cancel_quantity=0, deals=deals,
                ))
                actual = broker_cli.simulation_order_status(trade)
                self.assertNotIn("fill_price", actual)
                self.assertEqual(actual["deal_quantity"], 2)


class FakeApi:
    def __init__(self, account: SimpleNamespace) -> None:
        self.futopt_account = account
        self.margin_calls = 0
        self.position_calls = 0
        self.update_status_calls = 0
        self.list_trades_calls = 0
        self.trades = [
            SimpleNamespace(
                contract=SimpleNamespace(
                    code="TXF202608",
                    security_type="FUT",
                ),
                order=SimpleNamespace(
                    account=account,
                    action="Buy",
                    price=44900.0,
                    quantity=1,
                    price_type="LMT",
                    order_type="ROD",
                    octype="Auto",
                    id="ORDER-ID-MUST-NOT-APPEAR",
                    custom_field="CUSTOM-MUST-NOT-APPEAR",
                ),
                status=SimpleNamespace(
                    id="STATUS-ID-MUST-NOT-APPEAR",
                    status="Submitted",
                    status_code="00",
                    order_quantity=1,
                    deal_quantity=0,
                    cancel_quantity=0,
                    order_datetime="2026-07-24T15:00:00+08:00",
                ),
            )
        ]

    def margin(self, *, account: object, timeout: int) -> SimpleNamespace:
        self.margin_calls += 1
        return SimpleNamespace(
            today_balance=500000.0,
            equity=510000.0,
            available_margin=480000.0,
            initial_margin=30000.0,
            maintenance_margin=23000.0,
            risk_indicator=999.0,
        )

    def list_positions(self, *, account: object, timeout: int) -> list[SimpleNamespace]:
        self.position_calls += 1
        return [
            SimpleNamespace(
                id=123,
                code="TXF202608",
                direction="Buy",
                quantity=1,
                price=44900.0,
                last_price=45000.0,
                pnl=20000.0,
            )
        ]

    def update_status(self, *, account: object, timeout: int) -> None:
        self.update_status_calls += 1

    def list_trades(self) -> list[SimpleNamespace]:
        self.list_trades_calls += 1
        return self.trades


class FakeSimulationApi:
    def __init__(self, account: SimpleNamespace) -> None:
        self.futopt_account = account
        self.place_order_calls = 0
        self.update_status_calls = 0
        self.cancel_order_calls = 0
        self.update_order_calls = 0
        self.last_update_qty: int | None = None
        self.trades: list[SimpleNamespace] = []
        contract = SimpleNamespace(
            code="TXFR1",
            symbol="TXFR1",
            name="臺股期貨近月",
            category="TXF",
            delivery_month="202608",
            delivery_date="2026/08/19",
            reference=45000.0,
            limit_up=49500.0,
            limit_down=40500.0,
            unit=200,
        )
        tmf_contract = SimpleNamespace(
            code="TMFR1",
            symbol="TMFR1",
            name="微型臺指期貨近月",
            category="TMF",
            delivery_month="202608",
            delivery_date="2026/08/19",
            reference=45000.0,
            limit_up=49500.0,
            limit_down=40500.0,
            unit=10,
        )
        self.Contracts = SimpleNamespace(
            Futures={"TXFR1": contract, "TMFR1": tmf_contract}
        )

    def place_order(
        self,
        *,
        contract: object,
        order: object,
        timeout: int,
    ) -> SimpleNamespace:
        self.place_order_calls += 1
        trade = SimpleNamespace(
            order=order,
            status=SimpleNamespace(
                status="PendingSubmit",
                status_code="00",
                order_quantity=1,
                deal_quantity=0,
                cancel_quantity=0,
            )
        )
        self.trades.append(trade)
        return trade

    def update_status(
        self,
        account: object | None = None,
        *,
        trade: object | None = None,
        timeout: int,
    ) -> None:
        if account is not None and trade is not None:
            raise RuntimeError("Shioaji accepts either account or trade for one refresh")
        self.update_status_calls += 1

    def list_trades(self) -> list[SimpleNamespace]:
        return self.trades

    def margin(self, *, account: object, timeout: int) -> SimpleNamespace:
        return SimpleNamespace(
            equity=1000000.0,
            equity_amount=1000000.0,
            available_margin=800000.0,
            future_settle_profitloss=0.0,
        )

    def list_positions(
        self,
        *,
        account: object,
        timeout: int,
    ) -> list[SimpleNamespace]:
        return []

    def cancel_order(self, trade: SimpleNamespace, timeout: int) -> None:
        self.cancel_order_calls += 1
        trade.status.status = "Cancelled"
        trade.status.cancel_quantity = 1

    def update_order(self, *, trade: SimpleNamespace, qty: int, timeout: int) -> None:
        self.update_order_calls += 1
        self.last_update_qty = qty
        trade.status.status = "Cancelled"
        trade.status.cancel_quantity = trade.status.order_quantity


class FakeFuturesOrder:
    def __init__(self, **kwargs: object) -> None:
        self.values = kwargs

    def __getattr__(self, name: str) -> object:
        return self.values.get(name)


# Shioaji 1.7.x exports the order types and constants at the package top level.
FAKE_SIMULATION_SJ = SimpleNamespace(
    FuturesOrder=FakeFuturesOrder,
    Action=SimpleNamespace(Buy="Buy", Sell="Sell"),
    FuturesPriceType=SimpleNamespace(LMT="LMT", MKT="MKT"),
    OrderType=SimpleNamespace(ROD="ROD", IOC="IOC", FOK="FOK"),
    FuturesOCType=SimpleNamespace(Auto="Auto", New="New", Cover="Cover"),
)


def write_context(root: str, mode: str = "read_only_research") -> Path:
    context_dir = Path(root) / "workspace" / "context"
    context_dir.mkdir(parents=True, exist_ok=True)
    path = context_dir / "current-task.yaml"
    path.write_text(
        f"task_id: broker-test\nmode: {mode}\nstatus: active\n",
        encoding="utf-8",
    )
    return path


@contextmanager
def fake_session(
    account: SimpleNamespace,
    api: FakeApi,
):
    yield api, [account], "1.2.8-test"


@contextmanager
def fake_simulation_session(
    account: SimpleNamespace,
    api: FakeSimulationApi,
):
    yield api, FAKE_SIMULATION_SJ, [account], "1.2.8-test"


def simulation_args(context: Path, client_order_id: str) -> SimpleNamespace:
    return SimpleNamespace(
        context=str(context),
        contract="TXFR1",
        quantity=1,
        client_order_id=client_order_id,
        dry_run=False,
        confirm_simulation=True,
        confirm_taiwan_ip=False,
    )


def snapshot_args(context: Path, output: Path, *, dry_run: bool) -> SimpleNamespace:
    return SimpleNamespace(
        context=str(context),
        output=str(output),
        dry_run=dry_run,
    )


def write_verified_snapshot(root: str, *, contracts: int = 1) -> Path:
    output = (
        Path(root)
        / "workspace"
        / "risk"
        / "snapshots"
        / "broker-source.json"
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "snapshot_id": "broker-snapshot-test",
                "source_tool": "broker",
                "verified": True,
                "as_of": broker_cli.now_iso(),
                "available_margin": 480000.0,
                "equity": 510000.0,
                "current_total_contracts": contracts,
                "position_count": 1,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return output


def write_execution_authorization(
    root: str,
    *,
    mode: str,
    expired: bool = False,
    product: str = "TX",
) -> Path:
    path = (
        Path(root)
        / "workspace"
        / "execution"
        / "authorizations"
        / "authorization.json"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    expires = datetime.now(ZoneInfo("Asia/Taipei")) + timedelta(
        minutes=-1 if expired else 5
    )
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "authorization_id": "exec-auth-test",
                "source_tool": "risk",
                "authorized": True,
                "overridable": False,
                "task_id": "broker-test",
                "mode": mode,
                "expires_at": expires.isoformat(),
                "order": {
                    "product": product,
                    "contract": "TXFR1" if product == "TX" else "TMFR1",
                    "action": "Buy",
                    "position_effect": "Open",
                    "quantity": 1,
                    "price_type": "LMT",
                    "price": 45000,
                    "time_in_force": "ROD",
                    "estimated_margin": 300000 if product == "TX" else 31800,
                    **(
                        {
                            "planned_loss_twd": 2080,
                            "protective_stop_price": 44800,
                        }
                        if product == "TMF"
                        else {}
                    ),
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return path


def write_paper_market_evidence(
    root: str,
    *,
    low: float = 44900.0,
    high: float = 45100.0,
    product: str = "TX",
    filename: str = "paper-market.json",
    open_price: float = 45010.0,
    session: str = "day",
) -> Path:
    path = Path(root) / "workspace" / "runs" / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    evidence_date = datetime.now(ZoneInfo("Asia/Taipei")).date().isoformat()
    path.write_text(
        json.dumps(
            {
                "schema_version": "1",
                "tool": "market",
                "command": "summary",
                "run_id": "market-paper-test",
                "timestamp": datetime.now(ZoneInfo("Asia/Taipei")).isoformat(),
                "status": "ok",
                "data": {
                    "product": product,
                    "date": evidence_date,
                    "requested_session": session,
                    "session_complete": True,
                    "front_contract": "202608",
                    "sessions": {
                        ("position" if session == "day" else "after_market"): {
                            "open": open_price,
                            "high": high,
                            "low": low,
                            "close": 45020.0,
                            "settlement_price": 45000.0,
                        }
                    },
                },
                "evidence": [],
                "warnings": [],
                "error": None,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return path


def write_realtime_quote_evidence(
    root: str,
    *,
    fresh: bool = True,
    age_seconds: float = 1.0,
    last: float = 45010.0,
    filename: str = "quote.json",
    observed_at: str | None = None,
) -> Path:
    path = Path(root) / "workspace" / "data" / "market" / "realtime" / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "schema_version": "1",
                "tool": "market",
                "command": "quote",
                "run_id": "market-realtime-test",
                "timestamp": datetime.now(ZoneInfo("Asia/Taipei")).isoformat(),
                "status": "ok" if fresh else "stale",
                "data": {
                    "source": "sinopac_shioaji",
                    "source_environment": "production_market_data",
                    "read_only": True,
                    "order_effect": "none",
                    "observation": {
                        "product": "TMF",
                        "contract": "TMFH6",
                        "canonical_contract": "TMF202608",
                        "delivery_month": "202608",
                        "observed_at": observed_at
                        or datetime.combine(
                            datetime.now(ZoneInfo("Asia/Taipei")).date(),
                            datetime.min.time().replace(hour=10),
                            tzinfo=ZoneInfo("Asia/Taipei"),
                        ).isoformat(),
                        "timezone": "Asia/Taipei",
                        "age_seconds": age_seconds,
                        "maximum_age_seconds": 15,
                        "fresh": fresh,
                        "last": last,
                    },
                },
                "evidence": [],
                "warnings": [],
                "error": None,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return path


def write_paper_account_snapshot(
    root: str,
    *,
    task_id: str,
    equity: float,
    daily_realized_pnl: float,
    current_total_contracts: int = 0,
    filename: str,
) -> Path:
    path = Path(root) / "workspace" / "risk" / "snapshots" / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    positions = (
        [
            {
                "contract": "TMF202608",
                "direction": "Buy",
                "quantity": current_total_contracts,
                "average_price": 45000,
                "mark_price": 45010,
                "unrealized_pnl": 100,
                "reserved_margin": 31800,
            }
        ]
        if current_total_contracts
        else []
    )
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "snapshot_id": f"snapshot-{task_id}",
                "source_tool": "broker",
                "verified": True,
                "environment": "paper",
                "paper": True,
                "simulation": False,
                "production_accessed": False,
                "test_fixture": False,
                "task_id": task_id,
                "product": "TMF",
                "as_of": datetime.now(ZoneInfo("Asia/Taipei")).isoformat(),
                "market_date": "2026-07-28",
                "initial_equity": 200000,
                "equity": equity,
                "account_high_water_mark": max(200000, equity),
                "peak_to_trough_drawdown_twd": max(0, 200000 - equity),
                "peak_to_trough_drawdown_ratio": max(0, 200000 - equity)
                / 200000,
                "available_margin": equity
                - (31800 if current_total_contracts else 0),
                "reserved_margin": 31800 if current_total_contracts else 0,
                "current_total_contracts": current_total_contracts,
                "position_count": len(positions),
                "daily_realized_pnl": daily_realized_pnl,
                "daily_unrealized_pnl": 100 if current_total_contracts else 0,
                "cumulative_fees": 80,
                "active_stop_conditions": [],
                "positions": positions,
                "identifiers_redacted": True,
                "evidence": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return path


class BrokerCliTest(unittest.TestCase):
    def test_execution_evidence_recovers_verified_owner_without_login(self):
        with tempfile.TemporaryDirectory() as directory:
            normal=write_context(directory,mode="simulation")
            authorization_path=write_execution_authorization(directory,mode="simulation",product="TMF")
            authorization=json.loads(authorization_path.read_text())
            cycle="agent-paper-20260907"
            client_id=cycle+"-entry"
            execution_dir,request_path=broker_cli.execution_paths(str(normal),client_id)
            request={"client_order_id":client_id,"task_id":"broker-test","mode":"simulation","authorization_path":str(authorization_path),"authorization_id":authorization["authorization_id"],"authorization_sha256":hashlib.sha256(authorization_path.read_bytes()).hexdigest(),"order":authorization["order"]}
            request_sha=broker_cli.write_json_artifact(request_path,request)
            broker_cli.append_execution_event(execution_dir,request_sha,[],[],event_type="submitted",state="submitted")
            lane_client_id=cycle+"-multi-day-exit-1"
            lane_execution_dir,lane_request_path=broker_cli.execution_paths(str(normal),lane_client_id)
            lane_request={**request,"client_order_id":lane_client_id}
            lane_request_sha=broker_cli.write_json_artifact(lane_request_path,lane_request)
            broker_cli.append_execution_event(lane_execution_dir,lane_request_sha,[],[],event_type="submitted",state="submitted")
            safety=normal.parent/"safety.yaml"
            safety.write_text("task_id: recovery-only\nmode: simulation\nstatus: active\ntest_only: true\ntrading: true\nrisk_reducing_only: true\nexecution_cycle_id: "+cycle+"\n",encoding="utf-8")
            with patch.object(broker_cli,"simulation_session") as session:
                payload,code=broker_cli.command_execution_evidence(SimpleNamespace(context=str(safety),cycle_id=cycle))
            self.assertEqual(code,0)
            self.assertEqual(payload["data"]["task_id"],"broker-test")
            self.assertEqual(len(payload["data"]["records"]),2)
            session.assert_not_called()
            safety.write_text(safety.read_text().replace("recovery-only","broker-test"),encoding="utf-8")
            status,code=broker_cli.command_execution_status(SimpleNamespace(context=str(safety),client_order_id=client_id,refresh=False))
            self.assertEqual(code,0)
            self.assertEqual(status["data"]["state"],"submitted")
            authorization["task_id"]="different-owner"
            authorization_path.write_text(json.dumps(authorization),encoding="utf-8")
            with self.assertRaises(broker_cli.CliError):
                broker_cli.command_execution_evidence(SimpleNamespace(context=str(safety),cycle_id=cycle))

    def test_workspace_root_resolves_context_archive_subdirectory(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            context = workspace / "context" / "tasks" / "archived.yaml"
            context.parent.mkdir(parents=True)
            context.write_text("task_id: test\nmode: paper\nstatus: active\n", encoding="utf-8")
            self.assertEqual(
                broker_cli.workspace_path_from_context(str(context)),
                workspace.resolve(),
            )

    def test_invalid_input_returns_json_and_exit_two(self) -> None:
        result = subprocess.run(
            [sys.executable, "-B", str(MODULE_PATH), "balance"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        payload = json.loads(result.stdout)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(payload["error"]["code"], "invalid_input")

    def test_paper_realtime_quote_can_mark_fresh_explicit_contract(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="paper")
            quote = write_realtime_quote_evidence(temp_dir)
            _, _, _, prices = broker_cli.load_paper_market_evidence(
                str(context),
                str(quote),
                {
                    "product": "TMF",
                    "contract": "TMF202608",
                },
                allow_realtime=True,
            )
        self.assertEqual(prices["close"], 45010.0)
        self.assertEqual(prices["high"], 45010.0)
        self.assertEqual(prices["low"], 45010.0)

    def test_paper_realtime_quote_rejects_stale_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="paper")
            quote = write_realtime_quote_evidence(
                temp_dir,
                fresh=False,
                age_seconds=300,
            )
            with self.assertRaises(broker_cli.CliError) as error:
                broker_cli.load_paper_market_evidence(
                    str(context),
                    str(quote),
                    {
                        "product": "TMF",
                        "contract": "TMF202608",
                    },
                    allow_realtime=True,
                )
        self.assertEqual(error.exception.error_code, "paper_realtime_quote_invalid")

    def test_paper_stop_monitor_does_not_require_stale_quote_when_zero_open_positions(self) -> None:
        """零曝險強制歸零不應因無關報價過期而升級成重大異常。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="paper")
            stale_quote = write_realtime_quote_evidence(temp_dir, fresh=False)
            payload, exit_code = broker_cli.command_paper_monitor_stops(
                SimpleNamespace(
                    context=str(context),
                    market_evidence=str(stale_quote),
                    dry_run=False,
                )
            )
        self.assertEqual(exit_code, 0)
        self.assertEqual(payload["data"]["inspected_open_positions"], 0)
        self.assertFalse(payload["data"]["market_evidence_required"])
        self.assertEqual(payload["data"]["reason"], "verified_zero_open_paper_positions")
        self.assertFalse(payload["data"]["production_accessed"])

    def test_paper_day_context_rejects_night_realtime_quote(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="paper")
            quote = write_realtime_quote_evidence(
                temp_dir,
                observed_at="2026-07-28T02:00:00+08:00",
            )
            with self.assertRaises(broker_cli.CliError) as error:
                broker_cli.load_paper_market_evidence(
                    str(context),
                    str(quote),
                    {"product": "TMF", "contract": "TMF202608"},
                    allow_realtime=True,
                )
        self.assertEqual(
            error.exception.error_code,
            "paper_realtime_quote_outside_session",
        )

    def test_paper_night_quote_after_midnight_maps_to_prior_trading_date(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="paper")
            with context.open("a", encoding="utf-8") as stream:
                stream.write("sessions:\n  - night\n")
            quote = write_realtime_quote_evidence(
                temp_dir,
                observed_at="2026-07-28T02:00:00+08:00",
            )
            market, _, _, _ = broker_cli.load_paper_market_evidence(
                str(context),
                str(quote),
                {"product": "TMF", "contract": "TMF202608"},
                allow_realtime=True,
            )
            _, trading_date, _ = broker_cli.paper_market_identity(market)
        self.assertEqual(trading_date, "2026-07-27")
        self.assertEqual(
            market["data"]["observation"]["paper_session"],
            "night",
        )

    def test_paper_aggregate_snapshots_combines_day_and_night_account_risk(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="paper")
            with context.open("a", encoding="utf-8") as stream:
                stream.write(
                    "paper_account:\n"
                    "  initial_equity: 200000\n"
                    "  aggregate_task_ids:\n"
                    "    - experimental-paper-tmf-intraday\n"
                    "    - broker-test\n"
                )
            day = write_paper_account_snapshot(
                temp_dir,
                task_id="experimental-paper-tmf-intraday",
                equity=198000,
                daily_realized_pnl=-2000,
                filename="day.json",
            )
            night = write_paper_account_snapshot(
                temp_dir,
                task_id="broker-test",
                equity=199000,
                daily_realized_pnl=-1000,
                current_total_contracts=1,
                filename="night.json",
            )
            output = (
                Path(temp_dir)
                / "workspace"
                / "risk"
                / "snapshots"
                / "aggregate.json"
            )
            envelope, exit_code = broker_cli.command_paper_aggregate_snapshots(
                SimpleNamespace(
                    context=str(context),
                    snapshot=[str(day), str(night)],
                    output=str(output),
                    dry_run=False,
                )
            )
            aggregate = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(exit_code, 0)
        self.assertEqual(envelope["data"]["equity"], 197000)
        self.assertEqual(aggregate["daily_realized_pnl"], -3000)
        self.assertEqual(aggregate["daily_unrealized_pnl"], 100)
        self.assertEqual(aggregate["current_total_contracts"], 1)
        self.assertEqual(
            aggregate["contributing_task_ids"],
            ["broker-test", "experimental-paper-tmf-intraday"],
        )

    def test_paper_aggregate_rejects_open_position_from_day_context(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="paper")
            with context.open("a", encoding="utf-8") as stream:
                stream.write(
                    "paper_account:\n"
                    "  initial_equity: 200000\n"
                    "  aggregate_task_ids:\n"
                    "    - experimental-paper-tmf-intraday\n"
                    "    - broker-test\n"
                )
            day = write_paper_account_snapshot(
                temp_dir,
                task_id="experimental-paper-tmf-intraday",
                equity=200000,
                daily_realized_pnl=0,
                current_total_contracts=1,
                filename="day-open.json",
            )
            night = write_paper_account_snapshot(
                temp_dir,
                task_id="broker-test",
                equity=200000,
                daily_realized_pnl=0,
                filename="night-flat.json",
            )
            with self.assertRaises(broker_cli.CliError) as error:
                broker_cli.command_paper_aggregate_snapshots(
                    SimpleNamespace(
                        context=str(context),
                        snapshot=[str(day), str(night)],
                        output=str(
                            Path(temp_dir)
                            / "workspace"
                            / "risk"
                            / "snapshots"
                            / "aggregate-reject.json"
                        ),
                        dry_run=True,
                    )
                )
        self.assertEqual(
            error.exception.error_code,
            "paper_cross_context_exposure_forbidden",
        )

    def test_realtime_paper_limit_rests_until_touched_then_fills(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="paper")
            authorization = write_execution_authorization(
                temp_dir,
                mode="paper",
                product="TMF",
            )
            authorization_value = json.loads(
                authorization.read_text(encoding="utf-8")
            )
            authorization_value["order"]["contract"] = "TMF202608"
            authorization.write_text(
                json.dumps(authorization_value, ensure_ascii=False),
                encoding="utf-8",
            )
            broker_cli.command_execution_submit(
                SimpleNamespace(
                    context=str(context),
                    authorization=str(authorization),
                    client_order_id="exec-paper-realtime-fill-001",
                    dry_run=False,
                    confirm_simulation=False,
                    confirm_taiwan_ip=False,
                )
            )
            resting_quote = write_realtime_quote_evidence(
                temp_dir,
                last=45010,
                filename="resting.json",
            )
            resting, resting_code = broker_cli.command_paper_settle(
                SimpleNamespace(
                    context=str(context),
                    client_order_id="exec-paper-realtime-fill-001",
                    market_evidence=str(resting_quote),
                    dry_run=False,
                )
            )
            touched_quote = write_realtime_quote_evidence(
                temp_dir,
                last=44990,
                filename="touched.json",
            )
            filled, filled_code = broker_cli.command_paper_settle(
                SimpleNamespace(
                    context=str(context),
                    client_order_id="exec-paper-realtime-fill-001",
                    market_evidence=str(touched_quote),
                    dry_run=False,
                )
            )
        self.assertEqual((resting_code, filled_code), (0, 0))
        self.assertEqual(resting["data"]["state"], "submitted")
        self.assertFalse(resting["data"]["event_appended"])
        self.assertEqual(filled["data"]["state"], "filled")
        self.assertEqual(filled["data"]["fill_price"], 45000.0)

    def test_paper_snapshot_accepts_fresh_realtime_quote_without_production_access(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="paper")
            with context.open("a", encoding="utf-8") as stream:
                stream.write("paper_account:\n  initial_equity: 200000\n")
            quote = write_realtime_quote_evidence(temp_dir)
            output = (
                Path(temp_dir)
                / "workspace"
                / "risk"
                / "snapshots"
                / "realtime-paper.json"
            )
            payload, exit_code = broker_cli.command_paper_snapshot(
                SimpleNamespace(
                    context=str(context),
                    market_evidence=str(quote),
                    output=str(output),
                    dry_run=False,
                )
            )
            snapshot = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(exit_code, 0)
        self.assertEqual(payload["data"]["current_total_contracts"], 0)
        self.assertTrue(snapshot["verified"])
        self.assertTrue(snapshot["paper"])
        self.assertFalse(snapshot["production_accessed"])
        self.assertEqual(snapshot["market_date"], datetime.now(ZoneInfo("Asia/Taipei")).date().isoformat())

    def test_trading_commands_are_not_exposed(self) -> None:
        result = subprocess.run(
            [sys.executable, "-B", str(MODULE_PATH), "buy"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        payload = json.loads(result.stdout)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(payload["error"]["code"], "invalid_input")

    def test_health_never_returns_secret_values(self) -> None:
        args = SimpleNamespace(context=None)
        secrets = {
            "SHIOAJI_API_KEY": "api-key-must-not-appear",
            "SHIOAJI_SECRET_KEY": "secret-key-must-not-appear",
        }
        with (
            patch.dict(os.environ, secrets, clear=False),
            patch.object(broker_cli, "sdk_version", return_value="1.2.8"),
        ):
            envelope, exit_code = broker_cli.command_health(args)
        rendered = json.dumps(envelope, ensure_ascii=False)
        self.assertEqual(exit_code, 0)
        self.assertNotIn(secrets["SHIOAJI_API_KEY"], rendered)
        self.assertNotIn(secrets["SHIOAJI_SECRET_KEY"], rendered)
        self.assertIn("可用", rendered)

    def test_missing_secrets_use_exit_three(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(broker_cli.CliError) as raised:
                broker_cli.require_secrets()
        self.assertEqual(raised.exception.exit_code, 3)

    def test_external_error_is_classified_without_raw_message(self) -> None:
        raw_message = "401 unauthorized for ACCOUNT-MUST-NOT-APPEAR"
        code, message = broker_cli.classify_broker_exception(Exception(raw_message))
        self.assertEqual(code, "authentication_rejected")
        self.assertNotIn(raw_message, message)
        self.assertNotIn("ACCOUNT-MUST-NOT-APPEAR", message)

    def test_accounts_are_redacted_and_use_opaque_reference(self) -> None:
        account = SimpleNamespace(
            account_type="F",
            person_id="PERSON-ID-MUST-NOT-APPEAR",
            broker_id="BROKER-MUST-NOT-APPEAR",
            account_id="ACCOUNT-MUST-NOT-APPEAR",
            username="USERNAME-MUST-NOT-APPEAR",
            signed=True,
        )
        api = FakeApi(account)
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir)
            secrets = {
                "SHIOAJI_API_KEY": "test-api",
                "SHIOAJI_SECRET_KEY": "test-secret",
            }
            with (
                patch.dict(os.environ, secrets, clear=False),
                patch.object(
                    broker_cli,
                    "broker_session",
                    side_effect=lambda: fake_session(account, api),
                ),
            ):
                envelope, exit_code = broker_cli.command_accounts(
                    SimpleNamespace(context=str(context))
                )
        rendered = json.dumps(envelope, ensure_ascii=False)
        self.assertEqual(exit_code, 0)
        self.assertIn("fut-", rendered)
        for forbidden in (
            account.person_id,
            account.broker_id,
            account.account_id,
            account.username,
            secrets["SHIOAJI_SECRET_KEY"],
        ):
            self.assertNotIn(forbidden, rendered)

    def test_futures_balance_uses_margin_and_safe_fields(self) -> None:
        account = SimpleNamespace(
            account_type="F",
            broker_id="F002000",
            account_id="1234567",
            signed=True,
        )
        api = FakeApi(account)
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir)
            with (
                patch.dict(
                    os.environ,
                    {
                        "SHIOAJI_API_KEY": "test-api",
                        "SHIOAJI_SECRET_KEY": "test-secret",
                    },
                    clear=False,
                ),
                patch.object(
                    broker_cli,
                    "broker_session",
                    side_effect=lambda: fake_session(account, api),
                ),
            ):
                envelope, exit_code = broker_cli.command_balance(
                    SimpleNamespace(context=str(context))
                )
        self.assertEqual(exit_code, 0)
        self.assertEqual(api.margin_calls, 1)
        self.assertEqual(envelope["data"]["source_operation"], "margin")
        self.assertEqual(envelope["data"]["margin"]["equity"], 510000.0)
        self.assertNotIn(account.account_id, json.dumps(envelope))

    def test_unsigned_futures_account_stops_before_balance_query(self) -> None:
        account = SimpleNamespace(
            account_type="F",
            broker_id="F002000",
            account_id="1234567",
            signed=False,
        )
        api = FakeApi(account)
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir)
            with (
                patch.dict(
                    os.environ,
                    {
                        "SHIOAJI_API_KEY": "test-api",
                        "SHIOAJI_SECRET_KEY": "test-secret",
                    },
                    clear=False,
                ),
                patch.object(
                    broker_cli,
                    "broker_session",
                    side_effect=lambda: fake_session(account, api),
                ),
            ):
                with self.assertRaises(broker_cli.CliError) as raised:
                    broker_cli.command_balance(SimpleNamespace(context=str(context)))
        self.assertEqual(raised.exception.exit_code, 4)
        self.assertEqual(raised.exception.error_code, "futures_account_not_signed")
        self.assertEqual(api.margin_calls, 0)

    def test_positions_only_return_trading_fields(self) -> None:
        account = SimpleNamespace(
            account_type="F",
            broker_id="F002000",
            account_id="1234567",
            signed=True,
        )
        api = FakeApi(account)
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir)
            with (
                patch.dict(
                    os.environ,
                    {
                        "SHIOAJI_API_KEY": "test-api",
                        "SHIOAJI_SECRET_KEY": "test-secret",
                    },
                    clear=False,
                ),
                patch.object(
                    broker_cli,
                    "broker_session",
                    side_effect=lambda: fake_session(account, api),
                ),
            ):
                envelope, exit_code = broker_cli.command_positions(
                    SimpleNamespace(context=str(context))
                )
        self.assertEqual(exit_code, 0)
        self.assertEqual(api.position_calls, 1)
        self.assertEqual(envelope["data"]["position_count"], 1)
        self.assertEqual(envelope["data"]["total_unrealized_pnl"], 20000.0)
        self.assertNotIn("id", envelope["data"]["positions"][0])
        self.assertNotIn(account.account_id, json.dumps(envelope))

    def test_simulation_session_is_hardcoded_true(self) -> None:
        account = SimpleNamespace(
            account_type="F",
            broker_id="F002000",
            account_id="1234567",
            signed=False,
        )
        calls: list[bool] = []

        class SessionApi:
            def __init__(self, simulation: bool) -> None:
                calls.append(simulation)
                self.futopt_account = account

            def login(self, **kwargs: object) -> list[SimpleNamespace]:
                self.login_kwargs = kwargs
                return [account]

            def logout(self) -> None:
                return None

        fake_sdk = SimpleNamespace(__version__="1.2.8", Shioaji=SessionApi)
        with (
            patch.dict(
                os.environ,
                {
                    "SHIOAJI_API_KEY": "test-api",
                    "SHIOAJI_SECRET_KEY": "test-secret",
                },
                clear=False,
            ),
            patch.object(broker_cli, "quiet_import_shioaji", return_value=fake_sdk),
        ):
            with broker_cli.simulation_session(fetch_contract=False) as result:
                self.assertEqual(result[2], [account])
        self.assertEqual(calls, [True])

    def test_simulation_command_rejects_non_simulation_context(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir)
            args = simulation_args(context, "sim-wrong-mode-001")
            with self.assertRaises(broker_cli.CliError) as raised:
                broker_cli.command_simulation_test_futures_order(args)
        self.assertEqual(
            raised.exception.error_code,
            "simulation_context_required",
        )

    def test_simulation_dry_run_has_no_login_or_order(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="simulation")
            args = simulation_args(context, "sim-dry-run-001")
            args.dry_run = True
            with (
                patch.object(
                    broker_cli,
                    "validate_simulation_test_window",
                    return_value=datetime(
                        2026,
                        7,
                        24,
                        15,
                        0,
                        tzinfo=ZoneInfo("Asia/Taipei"),
                    ),
                ),
                patch.object(broker_cli, "simulation_session") as session_mock,
            ):
                envelope, exit_code = (
                    broker_cli.command_simulation_test_futures_order(args)
                )
        self.assertEqual(exit_code, 0)
        self.assertTrue(envelope["data"]["dry_run"])
        self.assertFalse(envelope["data"]["login_performed"])
        self.assertFalse(envelope["data"]["order_sent"])
        session_mock.assert_not_called()

    def test_simulation_order_is_one_lot_and_idempotent(self) -> None:
        account = SimpleNamespace(
            account_type="F",
            broker_id="F002000",
            account_id="1234567",
            signed=False,
        )
        api = FakeSimulationApi(account)
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="simulation")
            args = simulation_args(context, "sim-order-idempotent-001")
            with (
                patch.dict(
                    os.environ,
                    {
                        "SHIOAJI_API_KEY": "test-api",
                        "SHIOAJI_SECRET_KEY": "test-secret",
                    },
                    clear=False,
                ),
                patch.object(
                    broker_cli,
                    "validate_simulation_test_window",
                    return_value=datetime(
                        2026,
                        7,
                        24,
                        15,
                        0,
                        tzinfo=ZoneInfo("Asia/Taipei"),
                    ),
                ),
                patch.object(
                    broker_cli,
                    "simulation_session",
                    side_effect=lambda **_: fake_simulation_session(account, api),
                ),
            ):
                first, first_exit = (
                    broker_cli.command_simulation_test_futures_order(args)
                )
                second, second_exit = (
                    broker_cli.command_simulation_test_futures_order(args)
                )
                audit_evidence = first["evidence"][-1]
                audit_path = Path(audit_evidence["path"])
                actual_audit_sha256 = hashlib.sha256(audit_path.read_bytes()).hexdigest()
        self.assertEqual(first_exit, 0)
        self.assertEqual(second_exit, 0)
        self.assertTrue(first["data"]["accepted_by_simulation"])
        self.assertTrue(second["data"]["idempotent_replay"])
        self.assertFalse(second["data"]["order_resent"])
        self.assertEqual(api.place_order_calls, 1)
        self.assertEqual(api.update_status_calls, 1)
        self.assertEqual(first["data"]["quantity"], 1)
        self.assertTrue(first["data"]["simulation"])
        self.assertFalse(first["data"]["production_accessed"])
        self.assertEqual(audit_evidence["sha256"], actual_audit_sha256)

    def test_simulation_order_restricts_contract_and_quantity(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="simulation")
            wrong_contract = simulation_args(context, "sim-wrong-contract-001")
            wrong_contract.contract = "MXFR1"
            with self.assertRaises(broker_cli.CliError) as contract_error:
                broker_cli.command_simulation_test_futures_order(wrong_contract)
            wrong_quantity = simulation_args(context, "sim-wrong-quantity-001")
            wrong_quantity.quantity = 2
            with self.assertRaises(broker_cli.CliError) as quantity_error:
                broker_cli.command_simulation_test_futures_order(wrong_quantity)
        self.assertEqual(
            contract_error.exception.error_code,
            "simulation_contract_not_allowed",
        )
        self.assertEqual(
            quantity_error.exception.error_code,
            "simulation_quantity_not_allowed",
        )

    def test_snapshot_dry_run_does_not_login_or_write(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="production_read_only")
            output = (
                Path(temp_dir)
                / "workspace"
                / "risk"
                / "snapshots"
                / "dry-run.json"
            )
            with patch.object(broker_cli, "broker_session") as session_mock:
                envelope, exit_code = broker_cli.command_snapshot(
                    snapshot_args(context, output, dry_run=True)
                )
            self.assertFalse(output.exists())
        self.assertEqual(exit_code, 0)
        self.assertTrue(envelope["data"]["dry_run"])
        self.assertFalse(envelope["data"]["login_performed"])
        session_mock.assert_not_called()

    def test_snapshot_writes_risk_artifact_without_identifiers(self) -> None:
        account = SimpleNamespace(
            account_type="F",
            person_id="PERSON-ID-MUST-NOT-APPEAR",
            broker_id="BROKER-MUST-NOT-APPEAR",
            account_id="ACCOUNT-MUST-NOT-APPEAR",
            username="USERNAME-MUST-NOT-APPEAR",
            signed=True,
        )
        api = FakeApi(account)
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="production_read_only")
            output = (
                Path(temp_dir)
                / "workspace"
                / "risk"
                / "snapshots"
                / "broker.json"
            )
            with patch.object(
                broker_cli,
                "broker_session",
                side_effect=lambda: fake_session(account, api),
            ):
                envelope, exit_code = broker_cli.command_snapshot(
                    snapshot_args(context, output, dry_run=False)
                )
            snapshot = json.loads(output.read_text(encoding="utf-8"))
            actual_sha256 = hashlib.sha256(output.read_bytes()).hexdigest()
        self.assertEqual(exit_code, 0)
        self.assertTrue(snapshot["verified"])
        self.assertEqual(snapshot["source_tool"], "broker")
        self.assertEqual(snapshot["available_margin"], 480000.0)
        self.assertEqual(snapshot["equity"], 510000.0)
        self.assertEqual(snapshot["current_total_contracts"], 1)
        self.assertEqual(snapshot["daily_unrealized_pnl"], 20000.0)
        self.assertIsInstance(snapshot["as_of"], str)
        self.assertEqual(envelope["data"]["sha256"], actual_sha256)
        rendered = json.dumps(snapshot, ensure_ascii=False)
        for forbidden in (
            account.person_id,
            account.broker_id,
            account.account_id,
            account.username,
        ):
            self.assertNotIn(forbidden, rendered)

    def test_snapshot_rejects_output_outside_workspace_risk_snapshots(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="production_read_only")
            outside = Path(temp_dir) / "outside.json"
            with self.assertRaises(broker_cli.CliError) as raised:
                broker_cli.command_snapshot(
                    snapshot_args(context, outside, dry_run=True)
                )
        self.assertEqual(
            raised.exception.error_code,
            "snapshot_output_not_allowed",
        )

    def test_snapshot_never_overwrites_existing_artifact(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="production_read_only")
            output = (
                Path(temp_dir)
                / "workspace"
                / "risk"
                / "snapshots"
                / "existing.json"
            )
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text('{"existing": true}\n', encoding="utf-8")
            with self.assertRaises(broker_cli.CliError) as raised:
                broker_cli.command_snapshot(
                    snapshot_args(context, output, dry_run=True)
                )
        self.assertEqual(raised.exception.error_code, "snapshot_output_exists")

    def test_simulation_snapshot_uses_simulation_accounting_only(self) -> None:
        account = SimpleNamespace(
            account_type="F",
            broker_id="F002000",
            account_id="1234567",
            signed=False,
        )
        api = FakeSimulationApi(account)
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="simulation")
            output = (
                Path(temp_dir)
                / "workspace"
                / "risk"
                / "snapshots"
                / "simulation.json"
            )
            args = snapshot_args(context, output, dry_run=False)
            with patch.object(
                broker_cli,
                "simulation_session",
                side_effect=lambda **_: fake_simulation_session(account, api),
            ):
                envelope, exit_code = broker_cli.command_simulation_snapshot(args)
            snapshot = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(exit_code, 0)
        self.assertTrue(snapshot["verified"])
        self.assertTrue(snapshot["simulation"])
        self.assertFalse(snapshot["production_accessed"])
        self.assertFalse(snapshot["test_fixture"])
        self.assertEqual(snapshot["available_margin"], 800000.0)
        self.assertEqual(snapshot["equity"], 1000000.0)
        self.assertEqual(snapshot["equity_amount"], 1000000.0)
        self.assertEqual(envelope["data"]["position_count"], 0)
        self.assertNotIn("orders_verified", snapshot)

    def test_snapshot_resolves_only_the_held_contract_using_verified_metadata(self) -> None:
        for mode in ("modern", "modern_without_legacy_fields", "legacy", "canonical", "next_month"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temp_dir:
                account = SimpleNamespace(account_type="F", signed=False)
                api = FakeSimulationApi(account)
                code, month = ("TMFK6", "202611") if mode == "next_month" else ("TMFJ6", "202610")
                canonical = "TMF" + month
                info = SimpleNamespace(code=code, category="TMF", symbol=canonical, delivery_month=month)
                light = SimpleNamespace(code=code, security_type="FUT", exchange="TAIFEX")
                looked_up = []
                def lookup(value):
                    looked_up.append(value)
                    return light
                api.contracts = SimpleNamespace(get=lookup, info=lambda contract: info)
                if mode == "legacy":
                    del api.contracts
                    api.Contracts.Futures[code] = info
                if mode == "modern_without_legacy_fields":
                    info.category, info.symbol = None, None
                original = {"code": canonical if mode == "canonical" else code, "direction": "Sell", "quantity": 1,
                            "price": 49066.0, "last_price": 49293.0, "pnl": -2270.0}
                api.list_positions = lambda **_: [SimpleNamespace(**original)]
                context = write_context(temp_dir, mode="simulation")
                output = Path(temp_dir) / "workspace/risk/snapshots/position.json"
                args = snapshot_args(context, output, dry_run=False)
                args.check_orders = True
                with patch.object(broker_cli, "simulation_session", side_effect=lambda **_: fake_simulation_session(account, api)):
                    _, result = broker_cli.command_simulation_snapshot(args)
                snapshot = json.loads(output.read_text(encoding="utf-8"))
                self.assertEqual(result, 0)
                self.assertEqual(snapshot["positions"], [{**original, "code": canonical}])
                self.assertEqual(looked_up, [] if mode in {"canonical", "legacy"} else [code])
                self.assertEqual(api.place_order_calls + api.cancel_order_calls, 0)

    def test_snapshot_rejects_unknown_or_inconsistent_position_contract_without_artifact(self) -> None:
        cases = (
            ("unknown_code", "TMFUNKNOWN", {}, {}), ("rolling_alias", "TMFR1", {}, {}),
            ("other_product", "TXFJ6", {}, {}), ("bad_canonical_month", "TMF202613", {}, {}),
            ("wrong_lookup_code", "TMFJ6", {"code": "TMFK6"}, {}),
            ("wrong_lookup_symbol", "TMFJ6", {"symbol": "TMF202611"}, {}),
            ("wrong_metadata_code", "TMFJ6", {}, {"code": "TMFK6"}),
            ("wrong_category", "TMFJ6", {}, {"category": "TXF"}),
            ("wrong_symbol", "TMFJ6", {}, {"symbol": "TMF202611"}),
            ("wrong_security", "TMFJ6", {"security_type": "OPT"}, {}),
            ("wrong_exchange", "TMFJ6", {"exchange": "TSE"}, {}),
            ("missing_month", "TMFJ6", {}, {"delivery_month": None}),
            ("invalid_month", "TMFJ6", {}, {"delivery_month": "202613"}),
            ("conflicting_month", "TMFJ6", {}, {"delivery_month": "202611", "symbol": "TMF202611"}),
            ("conflicting_year", "TMFJ6", {}, {"delivery_month": "202710", "symbol": "TMF202710"}),
        )
        for name, code, contract_changes, info_changes in cases:
            with self.subTest(case=name), tempfile.TemporaryDirectory() as temp_dir:
                account = SimpleNamespace(account_type="F", signed=False)
                api = FakeSimulationApi(account)
                contract = SimpleNamespace(**({"code": "TMFJ6", "security_type": "FUT", "exchange": "TAIFEX"} | contract_changes))
                info = SimpleNamespace(**({"code": "TMFJ6", "symbol": "TMF202610", "category": "TMF", "delivery_month": "202610"} | info_changes))
                api.contracts = SimpleNamespace(get=lambda _: contract, info=lambda _: info)
                api.list_positions = lambda **_: [SimpleNamespace(code=code, direction="Sell", quantity=1, price=49066, last_price=49293, pnl=-2270)]
                context = write_context(temp_dir, mode="simulation")
                output = Path(temp_dir) / "workspace/risk/snapshots/rejected.json"
                with patch.object(broker_cli, "simulation_session", side_effect=lambda **_: fake_simulation_session(account, api)):
                    with self.assertRaises(broker_cli.CliError) as error:
                        broker_cli.command_simulation_snapshot(snapshot_args(context, output, dry_run=False))
                self.assertEqual(error.exception.error_code, "simulation_snapshot_invalid")
                self.assertEqual(error.exception.details["failure_stage"], "positions_normalize")
                self.assertFalse(output.exists())
                self.assertEqual(api.place_order_calls + api.cancel_order_calls, 0)

    def test_snapshot_failure_keeps_stage_and_safe_exception_without_retry(self) -> None:
        cases = (
            ("context", "validate_context", ValueError),
            ("session_login", "simulation_session", TimeoutError),
            ("account", "default_futures_account", ValueError),
            ("orders_refresh", "update_status", TimeoutError),
            ("orders_read", "list_trades", ConnectionError),
            ("orders_normalize", "futures_trades", TypeError),
            ("margin", "margin", TimeoutError),
            ("positions_read", "list_positions", ValueError),
            ("positions_normalize", "plain_value", AttributeError),
            ("snapshot_build", "numeric_or_zero", ValueError),
            ("artifact_write", "write_json_artifact", PermissionError),
        )
        for stage, method, error_type in cases:
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as temp_dir:
                account = SimpleNamespace(account_type="F", signed=False)
                api = FakeSimulationApi(account)
                if stage == "positions_normalize":
                    api.list_positions = lambda **_: [SimpleNamespace()]
                context = write_context(temp_dir, mode="simulation")
                output = Path(temp_dir) / "workspace/risk/snapshots/failure.json"
                args = snapshot_args(context, output, dry_run=False)
                args.check_orders = True
                args.command_label = "simulation-snapshot"
                args.handler = broker_cli.command_simulation_snapshot
                args.format = "json"
                captured = []
                target = api if hasattr(api, method) else broker_cli
                with patch.object(broker_cli, "simulation_session", side_effect=lambda **_: fake_simulation_session(account, api)), patch.object(target, method, side_effect=error_type("PRIVATE_ACCOUNT PRIVATE_SECRET")) as failing, patch.object(broker_cli, "build_parser", return_value=SimpleNamespace(parse_args=lambda: args)), patch.object(broker_cli, "emit", side_effect=lambda envelope, _: captured.append(envelope)):
                    code = broker_cli.main()
                self.assertEqual(code, 6)
                expected_code = "broker_timeout" if error_type is TimeoutError else "broker_unreachable" if error_type is ConnectionError else "internal_error"
                self.assertEqual(captured[0]["error"]["code"], expected_code)
                self.assertEqual({k: captured[0]["error"]["details"][k] for k in ("failure_stage", "exception_type")}, {"failure_stage": stage, "exception_type": error_type.__name__})
                self.assertEqual(failing.call_count, 1)
                self.assertEqual(api.place_order_calls, 0)
                self.assertFalse(output.exists())
                self.assertNotIn("PRIVATE", json.dumps(captured))

    def test_snapshot_expected_failure_preserves_code_and_exit_status(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="simulation")
            args = snapshot_args(context, Path(temp_dir) / "workspace/risk/snapshots/failure.json", dry_run=False)
            original = broker_cli.CliError(6, "authentication_rejected", "safe message", {})
            with patch.object(broker_cli, "simulation_session", side_effect=original):
                with self.assertRaises(broker_cli.CliError) as raised:
                    broker_cli.command_simulation_snapshot(args)
            self.assertEqual(raised.exception.error_code, "authentication_rejected")
            self.assertEqual(raised.exception.exit_code, 6)
            self.assertEqual({k: raised.exception.details[k] for k in ("failure_stage", "exception_type")}, {"failure_stage": "session_login", "exception_type": "CliError"})

    def test_snapshot_unknown_exception_name_is_not_exported(self) -> None:
        private_error = type("PRIVATE_ACCOUNT_ERROR", (Exception,), {})
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="simulation")
            args = snapshot_args(context, Path(temp_dir) / "workspace/risk/snapshots/failure.json", dry_run=False)
            with patch.object(broker_cli, "simulation_session", side_effect=private_error("PRIVATE_SECRET")):
                with self.assertRaises(broker_cli.CliError) as raised:
                    broker_cli.command_simulation_snapshot(args)
            self.assertEqual({k: raised.exception.details[k] for k in ("failure_stage", "exception_type")}, {"failure_stage": "session_login", "exception_type": "OtherError"})
            self.assertNotIn("PRIVATE", str(raised.exception.details))

    def test_recovery_snapshot_refreshes_orders_and_exposes_unknown_state(self) -> None:
        account = SimpleNamespace(account_type="F", broker_id="F002000", account_id="1234567", signed=False)
        for status, active, unknown in (("Submitted", 1, 0), ("Filled", 0, 0), ("Unexpected", 0, 1)):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as temp_dir:
                api = FakeSimulationApi(account)
                api.trades = [SimpleNamespace(order=SimpleNamespace(account=account), status=SimpleNamespace(status=status, order_quantity=1, deal_quantity=0, cancel_quantity=0))]
                context = write_context(temp_dir, mode="simulation")
                output = Path(temp_dir) / "workspace/risk/snapshots/recovery.json"
                args = snapshot_args(context, output, dry_run=False)
                args.check_orders = True
                original_positions = api.list_positions
                def latest_positions(**kwargs):
                    self.assertEqual(api.update_status_calls, 1)
                    return original_positions(**kwargs)
                with patch.object(broker_cli, "simulation_session", side_effect=lambda **_: fake_simulation_session(account, api)), patch.object(api, "list_positions", side_effect=latest_positions):
                    envelope, code = broker_cli.command_simulation_snapshot(args)
                self.assertEqual(code, 0)
                self.assertEqual(api.update_status_calls, 1)
                self.assertEqual(api.place_order_calls, 0)
                self.assertEqual(envelope["data"]["active_order_count"], active)
                self.assertEqual(envelope["data"]["unknown_order_count"], unknown)
                self.assertTrue(envelope["data"]["orders_verified"])

    def test_simulation_instrument_returns_reference_without_production(self) -> None:
        account = SimpleNamespace(
            account_type="F",
            broker_id="F002000",
            account_id="1234567",
            signed=False,
        )
        api = FakeSimulationApi(account)
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="simulation")
            with patch.object(
                broker_cli,
                "simulation_session",
                side_effect=lambda **_: fake_simulation_session(account, api),
            ):
                envelope, exit_code = broker_cli.command_simulation_instrument(
                    SimpleNamespace(
                        context=str(context),
                        contract="TXFR1",
                    )
                )
        self.assertEqual(exit_code, 0)
        self.assertEqual(envelope["data"]["instrument"]["reference"], 45000.0)
        self.assertTrue(envelope["data"]["simulation"])
        self.assertFalse(envelope["data"]["production_accessed"])
        self.assertTrue(envelope["data"]["read_only"])

    def test_simulation_instrument_supports_tmf_read_only(self) -> None:
        account = SimpleNamespace(
            account_type="F",
            broker_id="F002000",
            account_id="1234567",
            signed=False,
        )
        api = FakeSimulationApi(account)
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="simulation")
            with patch.object(
                broker_cli,
                "simulation_session",
                side_effect=lambda **_: fake_simulation_session(account, api),
            ):
                envelope, exit_code = broker_cli.command_simulation_instrument(
                    SimpleNamespace(
                        context=str(context),
                        contract="TMFR1",
                    )
                )
        self.assertEqual(exit_code, 0)
        self.assertEqual(envelope["data"]["product"], "TMF")
        self.assertEqual(envelope["data"]["instrument"]["unit"], 10)
        self.assertTrue(envelope["data"]["read_only"])
        self.assertFalse(envelope["data"]["production_accessed"])

    def test_orders_are_read_only_and_redact_identifiers(self) -> None:
        account = SimpleNamespace(
            account_type="F",
            broker_id="BROKER-MUST-NOT-APPEAR",
            account_id="ACCOUNT-MUST-NOT-APPEAR",
            signed=True,
        )
        api = FakeApi(account)
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="production_read_only")
            with patch.object(
                broker_cli,
                "broker_session",
                side_effect=lambda: fake_session(account, api),
            ):
                envelope, exit_code = broker_cli.command_orders(
                    SimpleNamespace(context=str(context))
                )
        rendered = json.dumps(envelope, ensure_ascii=False)
        self.assertEqual(exit_code, 0)
        self.assertEqual(envelope["data"]["order_count"], 1)
        self.assertEqual(envelope["data"]["active_order_count"], 1)
        self.assertTrue(envelope["data"]["read_only"])
        self.assertEqual(api.update_status_calls, 1)
        self.assertEqual(api.list_trades_calls, 1)
        for forbidden in (
            account.broker_id,
            account.account_id,
            "ORDER-ID-MUST-NOT-APPEAR",
            "STATUS-ID-MUST-NOT-APPEAR",
            "CUSTOM-MUST-NOT-APPEAR",
        ):
            self.assertNotIn(forbidden, rendered)

    def test_reconcile_dry_run_does_not_login_or_write(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="production_read_only")
            snapshot = write_verified_snapshot(temp_dir)
            output = (
                Path(temp_dir)
                / "workspace"
                / "broker"
                / "reconciliations"
                / "dry-run.json"
            )
            args = SimpleNamespace(
                context=str(context),
                snapshot=str(snapshot),
                output=str(output),
                dry_run=True,
            )
            with patch.object(broker_cli, "broker_session") as session_mock:
                envelope, exit_code = broker_cli.command_reconcile(args)
            self.assertFalse(output.exists())
        self.assertEqual(exit_code, 0)
        self.assertTrue(envelope["data"]["dry_run"])
        self.assertFalse(envelope["data"]["login_performed"])
        session_mock.assert_not_called()

    def test_reconcile_matches_and_writes_redacted_artifact(self) -> None:
        account = SimpleNamespace(
            account_type="F",
            broker_id="BROKER-MUST-NOT-APPEAR",
            account_id="ACCOUNT-MUST-NOT-APPEAR",
            signed=True,
        )
        api = FakeApi(account)
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="production_read_only")
            snapshot = write_verified_snapshot(temp_dir)
            output = (
                Path(temp_dir)
                / "workspace"
                / "broker"
                / "reconciliations"
                / "matched.json"
            )
            args = SimpleNamespace(
                context=str(context),
                snapshot=str(snapshot),
                output=str(output),
                dry_run=False,
            )
            with patch.object(
                broker_cli,
                "broker_session",
                side_effect=lambda: fake_session(account, api),
            ):
                envelope, exit_code = broker_cli.command_reconcile(args)
            artifact = json.loads(output.read_text(encoding="utf-8"))
            actual_sha256 = hashlib.sha256(output.read_bytes()).hexdigest()
        rendered = json.dumps(artifact, ensure_ascii=False)
        self.assertEqual(exit_code, 0)
        self.assertTrue(envelope["data"]["matched"])
        self.assertTrue(artifact["matched"])
        self.assertEqual(artifact["orders"]["active_order_count"], 1)
        self.assertEqual(envelope["data"]["sha256"], actual_sha256)
        for forbidden in (
            account.broker_id,
            account.account_id,
            "ORDER-ID-MUST-NOT-APPEAR",
            "STATUS-ID-MUST-NOT-APPEAR",
            "CUSTOM-MUST-NOT-APPEAR",
        ):
            self.assertNotIn(forbidden, rendered)

    def test_reconcile_mismatch_returns_exit_seven(self) -> None:
        account = SimpleNamespace(
            account_type="F",
            broker_id="F002000",
            account_id="1234567",
            signed=True,
        )
        api = FakeApi(account)
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="production_read_only")
            snapshot = write_verified_snapshot(temp_dir, contracts=0)
            output = (
                Path(temp_dir)
                / "workspace"
                / "broker"
                / "reconciliations"
                / "mismatch.json"
            )
            args = SimpleNamespace(
                context=str(context),
                snapshot=str(snapshot),
                output=str(output),
                dry_run=False,
            )
            with patch.object(
                broker_cli,
                "broker_session",
                side_effect=lambda: fake_session(account, api),
            ):
                envelope, exit_code = broker_cli.command_reconcile(args)
            self.assertTrue(output.is_file())
        self.assertEqual(exit_code, 7)
        self.assertEqual(envelope["status"], "mismatch")
        self.assertFalse(envelope["data"]["matched"])

    def test_kill_switch_is_fail_closed_and_activation_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="safety_control")
            status_args = SimpleNamespace(
                context=str(context),
                action="status",
                reason=None,
                dry_run=False,
            )
            initial, initial_exit = broker_cli.command_kill_switch(status_args)
            activate_args = SimpleNamespace(
                context=str(context),
                action="activate",
                reason="測試安全閉環維持停用狀態",
                dry_run=True,
            )
            dry_run, dry_exit = broker_cli.command_kill_switch(activate_args)
            state_path = broker_cli.kill_switch_path(str(context))
            self.assertFalse(state_path.exists())
            activate_args.dry_run = False
            activated, activate_exit = broker_cli.command_kill_switch(activate_args)
            replayed, replay_exit = broker_cli.command_kill_switch(activate_args)
            state = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual(
            (initial_exit, dry_exit, activate_exit, replay_exit),
            (0, 0, 0, 0),
        )
        self.assertTrue(initial["data"]["active"])
        self.assertFalse(initial["data"]["persisted"])
        self.assertTrue(dry_run["data"]["dry_run"])
        self.assertTrue(activated["data"]["state_changed"])
        self.assertTrue(replayed["data"]["idempotent_replay"])
        self.assertTrue(state["active"])
        self.assertFalse(activated["data"]["deactivation_supported"])

    def test_execution_simulation_dry_run_has_no_login_or_artifact(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="simulation")
            authorization = write_execution_authorization(
                temp_dir,
                mode="simulation",
            )
            args = SimpleNamespace(
                context=str(context),
                authorization=str(authorization),
                client_order_id="exec-sim-dry-001",
                dry_run=True,
                confirm_simulation=False,
                confirm_taiwan_ip=False,
            )
            with patch.object(broker_cli, "simulation_session") as session_mock:
                envelope, exit_code = broker_cli.command_execution_submit(args)
            execution_dir, _ = broker_cli.execution_paths(
                str(context),
                args.client_order_id,
            )
            self.assertFalse(execution_dir.exists())
        self.assertEqual(exit_code, 0)
        self.assertTrue(envelope["data"]["dry_run"])
        self.assertFalse(envelope["data"]["order_sent"])
        self.assertTrue(envelope["data"]["would_use_simulation"])
        session_mock.assert_not_called()

    def test_safety_only_context_cannot_submit_open_even_with_risk_authorization(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="simulation")
            with context.open("a", encoding="utf-8") as stream:
                stream.write("\nrisk_reducing_only: true\n")
            authorization = write_execution_authorization(temp_dir, mode="simulation", product="TMF")
            args = SimpleNamespace(context=str(context), authorization=str(authorization), client_order_id="safety-open-test", dry_run=True, confirm_simulation=False, confirm_taiwan_ip=False)
            with patch.object(broker_cli, "simulation_session") as session_mock:
                with self.assertRaises(broker_cli.CliError) as error:
                    broker_cli.command_execution_submit(args)
            self.assertEqual(error.exception.error_code, "risk_reducing_context_open_forbidden")
            session_mock.assert_not_called()

    def test_safety_only_context_cannot_use_simulation_test_order(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="simulation")
            with context.open("a", encoding="utf-8") as stream:
                stream.write("\nrisk_reducing_only: true\n")
            args = simulation_args(context, "safety-test-order")
            args.dry_run = True
            with patch.object(broker_cli, "validate_simulation_test_window", return_value=datetime.now(ZoneInfo("Asia/Taipei"))):
                with self.assertRaises(broker_cli.CliError) as error:
                    broker_cli.command_simulation_test_futures_order(args)
            self.assertEqual(error.exception.error_code, "risk_reducing_context_open_forbidden")

    def test_paper_execution_lifecycle_is_authorized_and_reconciled(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="paper")
            authorization = write_execution_authorization(temp_dir, mode="paper")
            submit_args = SimpleNamespace(
                context=str(context),
                authorization=str(authorization),
                client_order_id="exec-paper-001",
                dry_run=False,
                confirm_simulation=False,
                confirm_taiwan_ip=False,
            )
            submitted, submit_exit = broker_cli.command_execution_submit(submit_args)
            status_args = SimpleNamespace(
                context=str(context),
                client_order_id=submit_args.client_order_id,
                refresh=False,
            )
            status, status_exit = broker_cli.command_execution_status(status_args)
            cancel_args = SimpleNamespace(
                context=str(context),
                client_order_id=submit_args.client_order_id,
                dry_run=True,
                confirm_simulation=False,
                confirm_taiwan_ip=False,
            )
            preview, preview_exit = broker_cli.command_execution_cancel(cancel_args)
            cancel_args.dry_run = False
            cancelled, cancel_exit = broker_cli.command_execution_cancel(cancel_args)
            replayed, replay_exit = broker_cli.command_execution_cancel(cancel_args)
            reconciled, reconcile_exit = broker_cli.command_execution_reconcile(
                status_args
            )
        self.assertEqual(
            (
                submit_exit,
                status_exit,
                preview_exit,
                cancel_exit,
                replay_exit,
                reconcile_exit,
            ),
            (0, 0, 0, 0, 0, 0),
        )
        self.assertEqual(submitted["data"]["state"], "submitted")
        self.assertFalse(submitted["data"]["order_sent"])
        self.assertEqual(status["data"]["state"], "submitted")
        self.assertTrue(preview["data"]["eligible"])
        self.assertEqual(cancelled["data"]["state"], "cancelled")
        self.assertTrue(replayed["data"]["idempotent_replay"])
        self.assertTrue(reconciled["data"]["matched"])
        self.assertTrue(reconciled["data"]["external_state_verified"])

    def test_paper_settle_fills_touched_limit_from_market_cli_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="paper")
            authorization = write_execution_authorization(temp_dir, mode="paper")
            submitted, submit_exit = broker_cli.command_execution_submit(
                SimpleNamespace(
                    context=str(context),
                    authorization=str(authorization),
                    client_order_id="exec-paper-fill-001",
                    dry_run=False,
                    confirm_simulation=False,
                    confirm_taiwan_ip=False,
                )
            )
            market = write_paper_market_evidence(temp_dir)
            settled, settle_exit = broker_cli.command_paper_settle(
                SimpleNamespace(
                    context=str(context),
                    client_order_id="exec-paper-fill-001",
                    market_evidence=str(market),
                    dry_run=False,
                )
            )
            replay, replay_exit = broker_cli.command_paper_settle(
                SimpleNamespace(
                    context=str(context),
                    client_order_id="exec-paper-fill-001",
                    market_evidence=str(market),
                    dry_run=False,
                )
            )
        self.assertEqual((submit_exit, settle_exit, replay_exit), (0, 0, 0))
        self.assertEqual(submitted["data"]["state"], "submitted")
        self.assertEqual(settled["data"]["state"], "filled")
        self.assertEqual(settled["data"]["fill_price"], 45000.0)
        self.assertTrue(replay["data"]["idempotent_replay"])
        self.assertFalse(settled["data"]["production_accessed"])

    def test_paper_settle_expires_untouched_rod_limit(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="paper")
            authorization = write_execution_authorization(temp_dir, mode="paper")
            broker_cli.command_execution_submit(
                SimpleNamespace(
                    context=str(context),
                    authorization=str(authorization),
                    client_order_id="exec-paper-expire-001",
                    dry_run=False,
                    confirm_simulation=False,
                    confirm_taiwan_ip=False,
                )
            )
            market = write_paper_market_evidence(temp_dir, low=45001.0)
            settled, exit_code = broker_cli.command_paper_settle(
                SimpleNamespace(
                    context=str(context),
                    client_order_id="exec-paper-expire-001",
                    market_evidence=str(market),
                    dry_run=False,
                )
            )
        self.assertEqual(exit_code, 0)
        self.assertEqual(settled["data"]["state"], "expired")
        self.assertIsNone(settled["data"]["fill_price"])

    def test_paper_snapshot_rebuilds_margin_position_and_equity(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="paper")
            with context.open("a", encoding="utf-8") as stream:
                stream.write("paper_account:\n  initial_equity: 1000000\n")
            authorization = write_execution_authorization(temp_dir, mode="paper")
            broker_cli.command_execution_submit(
                SimpleNamespace(
                    context=str(context),
                    authorization=str(authorization),
                    client_order_id="exec-paper-snapshot-001",
                    dry_run=False,
                    confirm_simulation=False,
                    confirm_taiwan_ip=False,
                )
            )
            market = write_paper_market_evidence(temp_dir)
            broker_cli.command_paper_settle(
                SimpleNamespace(
                    context=str(context),
                    client_order_id="exec-paper-snapshot-001",
                    market_evidence=str(market),
                    dry_run=False,
                )
            )
            output = (
                Path(temp_dir)
                / "workspace"
                / "risk"
                / "snapshots"
                / "paper-snapshot.json"
            )
            payload, exit_code = broker_cli.command_paper_snapshot(
                SimpleNamespace(
                    context=str(context),
                    market_evidence=str(market),
                    output=str(output),
                    dry_run=False,
                )
            )
            snapshot = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(exit_code, 0)
        self.assertEqual(snapshot["current_total_contracts"], 1)
        self.assertEqual(snapshot["reserved_margin"], 300000.0)
        self.assertEqual(snapshot["cumulative_fees"], 100.0)
        self.assertEqual(snapshot["equity"], 999900.0)
        self.assertEqual(snapshot["available_margin"], 699900.0)
        self.assertTrue(snapshot["verified"])
        self.assertTrue(payload["data"]["paper"])
        self.assertFalse(payload["data"]["production_accessed"])

    def test_tmf_paper_snapshot_uses_ten_twd_multiplier_and_high_water(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="paper")
            with context.open("a", encoding="utf-8") as stream:
                stream.write("paper_account:\n  initial_equity: 200000\n")
            authorization = write_execution_authorization(
                temp_dir,
                mode="paper",
                product="TMF",
            )
            broker_cli.command_execution_submit(
                SimpleNamespace(
                    context=str(context),
                    authorization=str(authorization),
                    client_order_id="exec-paper-tmf-001",
                    dry_run=False,
                    confirm_simulation=False,
                    confirm_taiwan_ip=False,
                )
            )
            market = write_paper_market_evidence(temp_dir, product="TMF")
            broker_cli.command_paper_settle(
                SimpleNamespace(
                    context=str(context),
                    client_order_id="exec-paper-tmf-001",
                    market_evidence=str(market),
                    dry_run=False,
                )
            )
            output = (
                Path(temp_dir)
                / "workspace"
                / "risk"
                / "snapshots"
                / "paper-tmf-snapshot.json"
            )
            payload, exit_code = broker_cli.command_paper_snapshot(
                SimpleNamespace(
                    context=str(context),
                    market_evidence=str(market),
                    output=str(output),
                    dry_run=False,
                )
            )
            snapshot = json.loads(output.read_text(encoding="utf-8"))

        self.assertEqual(exit_code, 0)
        self.assertEqual(snapshot["product"], "TMF")
        self.assertEqual(snapshot["reserved_margin"], 31800.0)
        self.assertEqual(snapshot["cumulative_fees"], 40.0)
        self.assertEqual(snapshot["equity"], 199960.0)
        self.assertEqual(snapshot["account_high_water_mark"], 200000.0)
        self.assertEqual(snapshot["peak_to_trough_drawdown_twd"], 40.0)
        self.assertTrue(payload["data"]["paper"])

    def test_tmf_paper_protective_stop_closes_with_conservative_gap_price(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="paper")
            with context.open("a", encoding="utf-8") as stream:
                stream.write("paper_account:\n  initial_equity: 200000\n")
            authorization = write_execution_authorization(
                temp_dir,
                mode="paper",
                product="TMF",
            )
            broker_cli.command_execution_submit(
                SimpleNamespace(
                    context=str(context),
                    authorization=str(authorization),
                    client_order_id="exec-paper-tmf-stop-001",
                    dry_run=False,
                    confirm_simulation=False,
                    confirm_taiwan_ip=False,
                )
            )
            entry_market = write_paper_market_evidence(
                temp_dir,
                product="TMF",
                filename="entry-market.json",
                low=44900,
            )
            broker_cli.command_paper_settle(
                SimpleNamespace(
                    context=str(context),
                    client_order_id="exec-paper-tmf-stop-001",
                    market_evidence=str(entry_market),
                    dry_run=False,
                )
            )
            stop_market = write_paper_market_evidence(
                temp_dir,
                product="TMF",
                filename="stop-market.json",
                low=44700,
                high=44900,
                open_price=44750,
            )
            monitored, monitor_exit = broker_cli.command_paper_monitor_stops(
                SimpleNamespace(
                    context=str(context),
                    market_evidence=str(stop_market),
                    dry_run=False,
                )
            )
            output = (
                Path(temp_dir)
                / "workspace"
                / "risk"
                / "snapshots"
                / "paper-tmf-stop-snapshot.json"
            )
            _, snapshot_exit = broker_cli.command_paper_snapshot(
                SimpleNamespace(
                    context=str(context),
                    market_evidence=str(stop_market),
                    output=str(output),
                    dry_run=False,
                )
            )
            snapshot = json.loads(output.read_text(encoding="utf-8"))

        self.assertEqual((monitor_exit, snapshot_exit), (0, 0))
        self.assertEqual(monitored["data"]["triggered_count"], 1)
        self.assertEqual(monitored["data"]["triggered"][0]["fill_price"], 44750.0)
        self.assertEqual(snapshot["current_total_contracts"], 0)
        self.assertEqual(snapshot["reserved_margin"], 0.0)
        self.assertEqual(snapshot["cumulative_fees"], 80.0)
        self.assertEqual(snapshot["equity"], 197420.0)

    def test_rejected_risk_monitor_can_only_flatten_existing_paper_position(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context = write_context(temp_dir, mode="paper")
            with context.open("a", encoding="utf-8") as stream:
                stream.write(
                    "paper_account:\n"
                    "  initial_equity: 200000\n"
                    "risk:\n"
                    "  max_snapshot_age_minutes: 15\n"
                )
            authorization = write_execution_authorization(
                temp_dir,
                mode="paper",
                product="TMF",
            )
            authorization_value = json.loads(
                authorization.read_text(encoding="utf-8")
            )
            authorization_value["order"]["contract"] = "TMF202608"
            authorization.write_text(
                json.dumps(authorization_value, ensure_ascii=False),
                encoding="utf-8",
            )
            broker_cli.command_execution_submit(
                SimpleNamespace(
                    context=str(context),
                    authorization=str(authorization),
                    client_order_id="exec-paper-risk-exit-001",
                    dry_run=False,
                    confirm_simulation=False,
                    confirm_taiwan_ip=False,
                )
            )
            entry_market = write_paper_market_evidence(
                temp_dir,
                product="TMF",
                filename="risk-exit-entry.json",
                low=44900,
            )
            broker_cli.command_paper_settle(
                SimpleNamespace(
                    context=str(context),
                    client_order_id="exec-paper-risk-exit-001",
                    market_evidence=str(entry_market),
                    dry_run=False,
                )
            )
            quote = write_realtime_quote_evidence(temp_dir)
            snapshot_before = (
                root / "workspace" / "risk" / "snapshots" / "before-risk-exit.json"
            )
            broker_cli.command_paper_snapshot(
                SimpleNamespace(
                    context=str(context),
                    market_evidence=str(quote),
                    output=str(snapshot_before),
                    dry_run=False,
                )
            )
            policy = root / "rules" / "risk-policy.json"
            policy.parent.mkdir(parents=True)
            policy.write_text('{"version":"test"}\n', encoding="utf-8")
            decision_path = (
                root / "workspace" / "risk" / "decisions" / "risk-rejected.json"
            )
            decision_path.parent.mkdir(parents=True)
            decision_path.write_text(
                json.dumps(
                    {
                        "decision_id": "risk-rejected",
                        "decision": "rejected",
                        "overridable": False,
                        "created_at": datetime.now(
                            ZoneInfo("Asia/Taipei")
                        ).isoformat(),
                        "task_id": "broker-test",
                        "checks": [
                            {
                                "rule": "max_daily_loss",
                                "status": "failed",
                            }
                        ],
                        "evidence": [
                            {
                                "type": "task_context",
                                "path": str(context),
                                "sha256": hashlib.sha256(
                                    context.read_bytes()
                                ).hexdigest(),
                            },
                            {
                                "type": "positions_snapshot",
                                "path": str(snapshot_before),
                                "sha256": hashlib.sha256(
                                    snapshot_before.read_bytes()
                                ).hexdigest(),
                            },
                            {
                                "type": "risk_policy",
                                "path": str(policy),
                                "sha256": hashlib.sha256(
                                    policy.read_bytes()
                                ).hexdigest(),
                            },
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            exited, exit_code = broker_cli.command_paper_risk_exit(
                SimpleNamespace(
                    context=str(context),
                    market_evidence=str(quote),
                    decision=str(decision_path),
                    dry_run=False,
                )
            )
            snapshot_after = (
                root / "workspace" / "risk" / "snapshots" / "after-risk-exit.json"
            )
            broker_cli.command_paper_snapshot(
                SimpleNamespace(
                    context=str(context),
                    market_evidence=str(quote),
                    output=str(snapshot_after),
                    dry_run=False,
                )
            )
            after = json.loads(snapshot_after.read_text(encoding="utf-8"))
        self.assertEqual(exit_code, 0)
        self.assertEqual(exited["data"]["exited_count"], 1)
        self.assertEqual(after["current_total_contracts"], 0)
        self.assertEqual(after["reserved_margin"], 0.0)
        self.assertFalse(exited["data"]["production_accessed"])

    def test_tmf_paper_end_of_day_flat_closes_at_session_close_idempotently(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="paper")
            with context.open("a", encoding="utf-8") as stream:
                stream.write(
                    "paper_account:\n"
                    "  initial_equity: 200000\n"
                    "strategy:\n"
                    "  end_of_day_flat_required: true\n"
                )
            authorization = write_execution_authorization(
                temp_dir,
                mode="paper",
                product="TMF",
            )
            broker_cli.command_execution_submit(
                SimpleNamespace(
                    context=str(context),
                    authorization=str(authorization),
                    client_order_id="exec-paper-tmf-eod-001",
                    dry_run=False,
                    confirm_simulation=False,
                    confirm_taiwan_ip=False,
                )
            )
            market = write_paper_market_evidence(
                temp_dir,
                product="TMF",
                low=44900,
            )
            broker_cli.command_paper_settle(
                SimpleNamespace(
                    context=str(context),
                    client_order_id="exec-paper-tmf-eod-001",
                    market_evidence=str(market),
                    dry_run=False,
                )
            )
            args = SimpleNamespace(
                context=str(context),
                market_evidence=str(market),
                dry_run=False,
            )
            closed, close_exit = broker_cli.command_paper_close_eod(args)
            replayed, replay_exit = broker_cli.command_paper_close_eod(args)
            output = (
                Path(temp_dir)
                / "workspace"
                / "risk"
                / "snapshots"
                / "paper-tmf-eod-snapshot.json"
            )
            _, snapshot_exit = broker_cli.command_paper_snapshot(
                SimpleNamespace(
                    context=str(context),
                    market_evidence=str(market),
                    output=str(output),
                    dry_run=False,
                )
            )
            snapshot = json.loads(output.read_text(encoding="utf-8"))

        self.assertEqual((close_exit, replay_exit, snapshot_exit), (0, 0, 0))
        self.assertEqual(closed["data"]["flattened_count"], 1)
        self.assertEqual(closed["data"]["flattened"][0]["fill_price"], 45020.0)
        self.assertEqual(replayed["data"]["flattened_count"], 0)
        self.assertEqual(replayed["data"]["already_flat_count"], 1)
        self.assertEqual(snapshot["current_total_contracts"], 0)
        self.assertEqual(snapshot["reserved_margin"], 0.0)
        self.assertEqual(snapshot["cumulative_fees"], 80.0)
        self.assertEqual(snapshot["equity"], 200120.0)
        self.assertFalse(closed["data"]["production_accessed"])

    def test_tmf_paper_end_of_day_flat_requires_stop_monitor_first(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="paper")
            with context.open("a", encoding="utf-8") as stream:
                stream.write(
                    "strategy:\n"
                    "  end_of_day_flat_required: true\n"
                )
            authorization = write_execution_authorization(
                temp_dir,
                mode="paper",
                product="TMF",
            )
            broker_cli.command_execution_submit(
                SimpleNamespace(
                    context=str(context),
                    authorization=str(authorization),
                    client_order_id="exec-paper-tmf-eod-stop-001",
                    dry_run=False,
                    confirm_simulation=False,
                    confirm_taiwan_ip=False,
                )
            )
            market = write_paper_market_evidence(
                temp_dir,
                product="TMF",
                low=44700,
                high=45100,
            )
            broker_cli.command_paper_settle(
                SimpleNamespace(
                    context=str(context),
                    client_order_id="exec-paper-tmf-eod-stop-001",
                    market_evidence=str(market),
                    dry_run=False,
                )
            )
            with self.assertRaises(broker_cli.CliError) as raised:
                broker_cli.command_paper_close_eod(
                    SimpleNamespace(
                        context=str(context),
                        market_evidence=str(market),
                        dry_run=False,
                    )
                )

        self.assertEqual(raised.exception.error_code, "paper_stop_monitor_required")

    def test_tmf_paper_night_session_closes_at_0500_with_explicit_context(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="paper")
            policy_path = (
                Path(__file__).resolve().parents[3]
                / "rules"
                / "paper-broker-policy-tmf-1.2.0.yaml"
            )
            policy_hash = hashlib.sha256(policy_path.read_bytes()).hexdigest()
            with context.open("a", encoding="utf-8") as stream:
                stream.write(
                    "sessions:\n"
                    "  - night\n"
                    "paper_account:\n"
                    "  initial_equity: 200000\n"
                    "strategy:\n"
                    "  end_of_session_flat_required: true\n"
                    "paper_broker_policy:\n"
                    "  id: taiwan-futures-paper-broker-tmf\n"
                    "  version: 1.2.0\n"
                    "  path: rules/paper-broker-policy-tmf-1.2.0.yaml\n"
                    f"  sha256: {policy_hash}\n"
                )
            authorization = write_execution_authorization(
                temp_dir,
                mode="paper",
                product="TMF",
            )
            broker_cli.command_execution_submit(
                SimpleNamespace(
                    context=str(context),
                    authorization=str(authorization),
                    client_order_id="exec-paper-tmf-night-001",
                    dry_run=False,
                    confirm_simulation=False,
                    confirm_taiwan_ip=False,
                )
            )
            market = write_paper_market_evidence(
                temp_dir,
                product="TMF",
                low=44900,
                session="night",
            )
            broker_cli.command_paper_settle(
                SimpleNamespace(
                    context=str(context),
                    client_order_id="exec-paper-tmf-night-001",
                    market_evidence=str(market),
                    dry_run=False,
                )
            )
            closed, close_exit = broker_cli.command_paper_close_eod(
                SimpleNamespace(
                    context=str(context),
                    market_evidence=str(market),
                    dry_run=False,
                    command_label="paper-close-session",
                )
            )
            output = (
                Path(temp_dir)
                / "workspace"
                / "risk"
                / "snapshots"
                / "paper-tmf-night-snapshot.json"
            )
            broker_cli.command_paper_snapshot(
                SimpleNamespace(
                    context=str(context),
                    market_evidence=str(market),
                    output=str(output),
                    dry_run=False,
                )
            )
            snapshot = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(close_exit, 0)
        self.assertEqual(closed["command"], "paper-close-session")
        self.assertEqual(closed["data"]["session"], "night")
        self.assertEqual(closed["data"]["flattened_count"], 1)
        self.assertEqual(snapshot["current_total_contracts"], 0)

    def test_tmf_night_force_flat_accepts_fresh_0455_quote(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="paper")
            policy_path = (
                Path(__file__).resolve().parents[3]
                / "rules"
                / "paper-broker-policy-tmf-1.2.0.yaml"
            )
            policy_hash = hashlib.sha256(policy_path.read_bytes()).hexdigest()
            with context.open("a", encoding="utf-8") as stream:
                stream.write(
                    "sessions:\n"
                    "  - night\n"
                    "strategy:\n"
                    "  end_of_session_flat_required: true\n"
                    "paper_broker_policy:\n"
                    "  id: taiwan-futures-paper-broker-tmf\n"
                    "  version: 1.2.0\n"
                    "  path: rules/paper-broker-policy-tmf-1.2.0.yaml\n"
                    f"  sha256: {policy_hash}\n"
                )
            authorization = write_execution_authorization(
                temp_dir,
                mode="paper",
                product="TMF",
            )
            authorization_value = json.loads(
                authorization.read_text(encoding="utf-8")
            )
            authorization_value["order"]["contract"] = "TMF202608"
            authorization.write_text(
                json.dumps(authorization_value, ensure_ascii=False),
                encoding="utf-8",
            )
            with patch.object(
                broker_cli,
                "now_iso",
                return_value="2026-07-27T15:00:00+08:00",
            ):
                broker_cli.command_execution_submit(
                    SimpleNamespace(
                        context=str(context),
                        authorization=str(authorization),
                        client_order_id="exec-paper-tmf-night-quote-close-001",
                        dry_run=False,
                        confirm_simulation=False,
                        confirm_taiwan_ip=False,
                    )
                )
            quote = write_realtime_quote_evidence(
                temp_dir,
                last=44990,
                observed_at="2026-07-28T04:55:00+08:00",
            )
            broker_cli.command_paper_settle(
                SimpleNamespace(
                    context=str(context),
                    client_order_id="exec-paper-tmf-night-quote-close-001",
                    market_evidence=str(quote),
                    dry_run=False,
                )
            )
            closed, close_exit = broker_cli.command_paper_close_eod(
                SimpleNamespace(
                    context=str(context),
                    market_evidence=str(quote),
                    dry_run=False,
                    command_label="paper-close-session",
                )
            )
        self.assertEqual(close_exit, 0)
        self.assertEqual(closed["data"]["market_date"], "2026-07-27")
        self.assertEqual(closed["data"]["flattened_count"], 1)

    def test_execution_submit_rejects_expired_authorization(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="paper")
            authorization = write_execution_authorization(
                temp_dir,
                mode="paper",
                expired=True,
            )
            args = SimpleNamespace(
                context=str(context),
                authorization=str(authorization),
                client_order_id="exec-expired-001",
                dry_run=True,
                confirm_simulation=False,
                confirm_taiwan_ip=False,
            )
            with self.assertRaises(broker_cli.CliError) as raised:
                broker_cli.command_execution_submit(args)
        self.assertEqual(
            raised.exception.error_code,
            "execution_authorization_expired",
        )

    def test_authorized_simulation_submit_and_cancel_use_simulation_only(self) -> None:
        account = SimpleNamespace(
            account_type="F",
            broker_id="F002000",
            account_id="1234567",
            signed=False,
        )
        api = FakeSimulationApi(account)
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="simulation")
            authorization = write_execution_authorization(
                temp_dir,
                mode="simulation",
            )
            submit_args = SimpleNamespace(
                context=str(context),
                authorization=str(authorization),
                client_order_id="exec-sim-order-001",
                dry_run=False,
                confirm_simulation=True,
                confirm_taiwan_ip=False,
            )
            cancel_args = SimpleNamespace(
                context=str(context),
                client_order_id=submit_args.client_order_id,
                dry_run=False,
                confirm_simulation=True,
                confirm_taiwan_ip=False,
            )
            status_args = SimpleNamespace(
                context=str(context),
                client_order_id=submit_args.client_order_id,
                refresh=True,
            )
            with (
                patch.object(
                    broker_cli,
                    "validate_simulation_test_window",
                    return_value=datetime(
                        2026,
                        7,
                        24,
                        15,
                        0,
                        tzinfo=ZoneInfo("Asia/Taipei"),
                    ),
                ),
                patch.object(
                    broker_cli,
                    "simulation_session",
                    side_effect=lambda **_: fake_simulation_session(account, api),
                ),
            ):
                submitted, submit_exit = broker_cli.command_execution_submit(
                    submit_args
                )
                refreshed, refresh_exit = broker_cli.command_execution_status(
                    status_args
                )
                cancelled, cancel_exit = broker_cli.command_execution_cancel(
                    cancel_args
                )
                reconciled, reconcile_exit = broker_cli.command_execution_reconcile(
                    status_args
                )
        self.assertEqual(
            (submit_exit, refresh_exit, cancel_exit, reconcile_exit),
            (0, 0, 0, 0),
        )
        self.assertTrue(submitted["data"]["simulation"])
        self.assertFalse(submitted["data"]["production_accessed"])
        self.assertTrue(refreshed["data"]["external_state_verified"])
        self.assertEqual(api.place_order_calls, 1)
        self.assertEqual(api.trades[0].order.octype, "Auto")
        self.assertEqual(api.cancel_order_calls, 1)
        self.assertTrue(cancelled["data"]["cancel_sent"])
        self.assertFalse(cancelled["data"]["production_accessed"])
        self.assertTrue(reconciled["data"]["matched"])
        self.assertTrue(reconciled["data"]["external_state_verified"])

    def test_simulation_cancel_fails_closed_when_broker_keeps_order_active(self) -> None:
        account = SimpleNamespace(
            account_type="F",
            broker_id="F002000",
            account_id="1234567",
            signed=False,
        )
        api = FakeSimulationApi(account)

        def ignore_cancel(_trade: SimpleNamespace, timeout: int) -> None:
            self.assertEqual(timeout, 5000)
            api.cancel_order_calls += 1

        def ignore_update(*, trade: SimpleNamespace, qty: int, timeout: int) -> None:
            self.assertEqual((trade.status.order_quantity, qty, timeout), (1, 0, 5000))
            api.update_order_calls += 1

        api.cancel_order = ignore_cancel  # type: ignore[method-assign]
        api.update_order = ignore_update  # type: ignore[method-assign]
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="simulation")
            authorization = write_execution_authorization(temp_dir, mode="simulation")
            submit_args = SimpleNamespace(
                context=str(context),
                authorization=str(authorization),
                client_order_id="exec-sim-active-after-cancel",
                dry_run=False,
                confirm_simulation=True,
                confirm_taiwan_ip=False,
            )
            cancel_args = SimpleNamespace(
                context=str(context),
                client_order_id=submit_args.client_order_id,
                dry_run=False,
                confirm_simulation=True,
                confirm_taiwan_ip=False,
            )
            with (
                patch.object(
                    broker_cli,
                    "validate_simulation_test_window",
                    return_value=datetime(2026, 9, 3, 15, 10, tzinfo=ZoneInfo("Asia/Taipei")),
                ),
                patch.object(
                    broker_cli,
                    "simulation_session",
                    side_effect=lambda **_: fake_simulation_session(account, api),
                ),
            ):
                broker_cli.command_execution_submit(submit_args)
                with self.assertRaises(broker_cli.CliError) as raised:
                    broker_cli.command_execution_cancel(cancel_args)
        self.assertEqual(raised.exception.error_code, "execution_cancel_unconfirmed")
        self.assertEqual(api.cancel_order_calls, 1)

    def test_simulation_cancel_reduces_remaining_quantity_when_cancel_stays_active(self) -> None:
        account = SimpleNamespace(
            account_type="F",
            broker_id="F002000",
            account_id="1234567",
            signed=False,
        )
        api = FakeSimulationApi(account)

        def ignore_cancel(_trade: SimpleNamespace, timeout: int) -> None:
            self.assertEqual(timeout, 5000)
            api.cancel_order_calls += 1

        api.cancel_order = ignore_cancel  # type: ignore[method-assign]
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="simulation")
            authorization = write_execution_authorization(temp_dir, mode="simulation")
            submit_args = SimpleNamespace(
                context=str(context),
                authorization=str(authorization),
                client_order_id="exec-sim-reduce-cancel",
                dry_run=False,
                confirm_simulation=True,
                confirm_taiwan_ip=False,
            )
            cancel_args = SimpleNamespace(
                context=str(context),
                client_order_id=submit_args.client_order_id,
                dry_run=False,
                confirm_simulation=True,
                confirm_taiwan_ip=False,
            )
            with (
                patch.object(
                    broker_cli,
                    "validate_simulation_test_window",
                    return_value=datetime(2026, 9, 3, 16, 40, tzinfo=ZoneInfo("Asia/Taipei")),
                ),
                patch.object(
                    broker_cli,
                    "simulation_session",
                    side_effect=lambda **_: fake_simulation_session(account, api),
                ),
            ):
                broker_cli.command_execution_submit(submit_args)
                result, exit_code = broker_cli.command_execution_cancel(cancel_args)
        self.assertEqual(exit_code, 0)
        self.assertEqual(result["data"]["state"], "cancelled")
        self.assertEqual(api.cancel_order_calls, 1)
        self.assertEqual(api.update_order_calls, 1)
        self.assertEqual(api.last_update_qty, 0)

    def test_simulation_recovery_cancels_one_exact_active_replay_order_without_local_artifacts(self) -> None:
        account = SimpleNamespace(account_type="F", broker_id="F002000", account_id="1234567", signed=False)
        api = FakeSimulationApi(account)
        client_order_id = "agent-paper-replay-20260826-0322015021bb45cd39-entry"
        custom_field = hashlib.sha256(client_order_id.encode("utf-8")).hexdigest()[:6].upper()
        trade = SimpleNamespace(
            order=SimpleNamespace(custom_field=custom_field),
            status=SimpleNamespace(status="Submitted", status_code="00", order_quantity=1, deal_quantity=0, cancel_quantity=0),
        )
        api.trades.append(trade)
        with tempfile.TemporaryDirectory() as temp_dir:
            context = write_context(temp_dir, mode="simulation")
            args = SimpleNamespace(
                context=str(context),
                client_order_id=client_order_id,
                confirm_simulation=True,
                confirm_taiwan_ip=False,
            )
            with (
                patch.object(broker_cli, "validate_simulation_test_window", return_value=datetime(2026, 8, 26, 14, 15, tzinfo=ZoneInfo("Asia/Taipei"))),
                patch.object(broker_cli, "simulation_session", side_effect=lambda **_: fake_simulation_session(account, api)),
            ):
                result, exit_code = broker_cli.command_simulation_recovery_order(args)
        self.assertEqual(exit_code, 0)
        self.assertEqual(api.cancel_order_calls, 1)
        self.assertEqual(result["data"]["state_before"], "submitted")
        self.assertEqual(result["data"]["state"], "cancelled")
        self.assertTrue(result["data"]["cancel_sent"])
        self.assertFalse(result["data"]["active"])
        self.assertFalse(result["data"]["production_accessed"])


class PaperPolicyDefaultTests(unittest.TestCase):
    def test_tmf_default_policy_is_the_release_bound_version(self):
        # A Context without a policy reference must get the same TMF policy the
        # active Paper Release binds, never an older fill or session model.
        path = broker_cli.PAPER_POLICY_PATHS["TMF"]
        self.assertEqual(path.name, "paper-broker-policy-tmf-1.2.0.yaml")
        policy, loaded_path, digest = broker_cli.load_paper_policy("TMF", None)
        self.assertEqual(loaded_path, path)
        self.assertEqual(str(policy["version"]), "1.2.0")
        self.assertEqual(policy["status"], "active_for_experimental_paper")
        self.assertEqual(policy["supersedes"]["path"], "rules/paper-broker-policy-tmf-1.1.0.yaml")
        self.assertEqual(digest, hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertEqual(policy["supported"]["sessions"], ["day", "night"])


if __name__ == "__main__":
    unittest.main()
