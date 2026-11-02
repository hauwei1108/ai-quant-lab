from datetime import datetime
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools.broker.bin import broker as broker_cli
from tools.broker.tests.test_broker_cli import FakeSimulationApi, fake_simulation_session

AT = datetime(2026, 11, 2, 20, 31, 20, tzinfo=broker_cli.TAIPEI)
CONTEXT = {"task_id": "agent-paper-night-probe", "mode": "simulation", "status": "active", "trading": True}


class ProbeApi(FakeSimulationApi):
    """IOC that cannot fill: the refresh after the order shows it cancelled
    unless the test keeps it working or makes the refresh fail."""

    def __init__(self, account, *, last=45000.0, ioc_terminal=True, positions=(), trades=(), refresh_error=False):
        super().__init__(account)
        self.last, self.ioc_terminal, self.positions, self.refresh_error = last, ioc_terminal, list(positions), refresh_error
        self.trades.extend(trades)

    def snapshots(self, contracts):
        return [SimpleNamespace(close=self.last)]

    def list_positions(self, *, account, timeout):
        return self.positions

    def update_status(self, account=None, *, trade=None, timeout):
        super().update_status(account, trade=trade, timeout=timeout)
        if trade is not None:
            if self.refresh_error:
                raise TimeoutError("refresh lost")
            if self.ioc_terminal:
                trade.status.status, trade.status.cancel_quantity = "Cancelled", 1


class NightProbeTests(unittest.TestCase):
    def test_window_is_a_weekday_night_after_twenty_and_before_four_thirty(self):
        taipei = broker_cli.TAIPEI
        for value in (datetime(2026, 11, 2, 20, 0, tzinfo=taipei), datetime(2026, 11, 2, 23, 31, tzinfo=taipei),
                      datetime(2026, 11, 3, 4, 29, tzinfo=taipei), datetime(2026, 11, 7, 2, 0, tzinfo=taipei)):
            broker_cli.validate_night_probe_window(value)
        for value in (datetime(2026, 11, 2, 19, 59, tzinfo=taipei), datetime(2026, 11, 3, 4, 30, tzinfo=taipei),
                      datetime(2026, 11, 7, 20, 30, tzinfo=taipei), datetime(2026, 11, 2, 2, 0, tzinfo=taipei),
                      datetime(2026, 11, 3, 13, 0, tzinfo=taipei)):
            with self.assertRaises(broker_cli.CliError) as raised:
                broker_cli.validate_night_probe_window(value)
            self.assertEqual(raised.exception.error_code, "night_probe_window_closed")

    def probe(self, root, *, context=CONTEXT, name="agent-paper-night-probe-" + "a" * 24 + ".json", client="night-probe-202611022031", at=AT, **api_options):
        account = SimpleNamespace(account_type="F", signed=True)
        api = ProbeApi(account, **api_options)
        path = Path(root) / "workspace" / "automation" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        args = SimpleNamespace(context=str(path), client_order_id=client, confirm_simulation=True)
        with patch.object(broker_cli, "validate_context", return_value=(dict(context), [])), \
                patch.object(broker_cli, "simulation_session", lambda **_: fake_simulation_session(account, api)), \
                patch.object(broker_cli, "default_futures_account", return_value=account), \
                patch.object(broker_cli, "validate_night_probe_window", return_value=at):
            try:
                return api, broker_cli.command_simulation_night_probe(args), None
            except broker_cli.CliError as exc:
                return api, None, exc

    def audits(self, root):
        directory = Path(root) / "workspace" / "broker" / "simulation-tests"
        return {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in directory.glob("*.json")} if directory.is_dir() else {}

    def test_sends_one_ioc_buy_at_limit_down_and_reports_the_terminal_state(self):
        with tempfile.TemporaryDirectory() as root:
            api, (envelope, code), error = self.probe(root)
            self.assertIsNone(error)
            self.assertEqual(code, 0)
            order = api.trades[0].order
            self.assertEqual((order.action, order.price, order.quantity, order.price_type, order.order_type), ("Buy", 40500.0, 1, "LMT", "IOC"))
            data = envelope["data"]
            self.assertEqual((data["state"], data["cancel_sent"], data["accepted_by_simulation"], data["filled"]), ("cancelled", False, True, False))
            self.assertEqual(self.audits(root)["night-probe-202611022031"]["state"], "completed")
            self.assertEqual(api.cancel_order_calls, 0)
            again_api, _, again = self.probe(root, client="night-probe-202611022031")
            self.assertEqual((again.error_code, again_api.place_order_calls), ("night_probe_exists", 0))

    def test_a_working_order_is_cancelled_and_verified(self):
        with tempfile.TemporaryDirectory() as root:
            api, (envelope, _), error = self.probe(root, ioc_terminal=False)
            self.assertIsNone(error)
            self.assertEqual((api.cancel_order_calls, envelope["data"]["state"], envelope["data"]["cancel_sent"]), (1, "cancelled", True))

    def test_no_order_unless_flat_without_open_orders_and_well_above_limit_down(self):
        held = SimpleNamespace(code="TMFR1", direction="Sell", quantity=1)
        working = SimpleNamespace(order=SimpleNamespace(account=SimpleNamespace(account_type="F")), contract=None,
                                  status=SimpleNamespace(status="Submitted", status_code="00", order_quantity=1, deal_quantity=0, cancel_quantity=0))
        for options, code in (({"positions": [held]}, "night_probe_account_not_flat"),
                              ({"trades": [working]}, "night_probe_account_not_flat"),
                              ({"last": 41000.0}, "night_probe_market_near_limit_down"),
                              ({"last": None}, "night_probe_market_near_limit_down")):
            with tempfile.TemporaryDirectory() as root:
                api, result, error = self.probe(root, **options)
                self.assertEqual((result, error.error_code), (None, code), options)
                self.assertEqual(api.place_order_calls, 0)
                self.assertEqual(self.audits(root), {})

    def test_an_unknown_outcome_after_sending_blocks_every_later_probe(self):
        with tempfile.TemporaryDirectory() as root:
            api, result, error = self.probe(root, refresh_error=True)
            self.assertEqual((result, error.error_code, api.place_order_calls), (None, "night_probe_state_unknown", 1))
            self.assertEqual(self.audits(root)["night-probe-202611022031"]["state"], "failed_or_unknown")
            api, result, error = self.probe(root, client="night-probe-202611022032", at=AT.replace(minute=32))
            self.assertEqual((error.error_code, api.place_order_calls), ("night_probe_unresolved", 0))

    def test_refuses_another_minute_another_context_or_a_paper_id(self):
        with tempfile.TemporaryDirectory() as root:
            for kwargs, code in (({"client": "night-probe-202611022030"}, "night_probe_order_id_invalid"),
                                 ({"client": "agent-paper-20261103-entry"}, "night_probe_order_id_invalid"),
                                 ({"name": "agent-paper-broker-context.json"}, "night_probe_context_forbidden"),
                                 ({"context": {**CONTEXT, "status": "closed"}}, "night_probe_context_forbidden"),
                                 ({"context": {**CONTEXT, "risk_reducing_only": True}}, "night_probe_context_forbidden"),
                                 ({"context": {**CONTEXT, "trading": False}}, "night_probe_context_forbidden")):
                api, result, error = self.probe(root, **kwargs)
                self.assertEqual((result, error.error_code, api.place_order_calls), (None, code, 0), kwargs)


if __name__ == "__main__":
    unittest.main()
