"""Offline SDK boundary for the Go Portfolio snapshot integration regression."""
import json
import sys
from types import SimpleNamespace
from unittest.mock import patch

from tools.broker.tests.test_broker_cli import broker_cli, FakeSimulationApi, fake_simulation_session


def main():
    context, output, observed_at, held = sys.argv[1:]
    # Go emits JSON contexts. Keep their full production validation while the
    # offline bridge uses only stdlib parsing, including the minimal Go builder.
    broker_cli.yaml = SimpleNamespace(safe_load=json.loads, YAMLError=json.JSONDecodeError)
    account = SimpleNamespace(account_type="F", signed=False)
    api = FakeSimulationApi(account)
    contract = SimpleNamespace(code="TMFJ6", security_type="FUT", exchange="TAIFEX")
    info = SimpleNamespace(code="TMFJ6", symbol="TMF202610", category="TMF", delivery_month="202610")
    api.contracts = SimpleNamespace(get=lambda code: contract if code == "TMFJ6" else None,
                                   info=lambda value: info if value is contract else None)
    if held == "held":
        api.list_positions = lambda **_: [SimpleNamespace(code="TMFJ6", direction="Sell", quantity=1,
                                                          price=49066.0, last_price=49293.0, pnl=-2270.0)]
    args = SimpleNamespace(context=context, output=output, dry_run=False, check_orders=True)
    with patch.object(broker_cli, "simulation_session", side_effect=lambda **_: fake_simulation_session(account, api)), \
            patch.object(broker_cli, "now_iso", return_value=observed_at):
        envelope, code = broker_cli.command_simulation_snapshot(args)
    assert api.place_order_calls == 0 and api.cancel_order_calls == 0
    print(json.dumps(envelope))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
