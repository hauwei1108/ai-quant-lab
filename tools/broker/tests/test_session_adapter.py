"""Broker production／simulation lifecycle adapter tests。"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from tools.broker.lib import session


class BrokerSessionAdapterTests(unittest.TestCase):
    def test_production_session_is_read_only_and_logs_out(self) -> None:
        calls: list[object] = []
        account = SimpleNamespace(account_type="F")

        class Api:
            def __init__(self, *, simulation: bool) -> None:
                calls.append(("construct", simulation))

            def login(self, **kwargs: object):
                calls.append(("login", kwargs))
                return [account]

            def logout(self) -> None:
                calls.append("logout")

        sdk = SimpleNamespace(__version__="1.2.8", Shioaji=Api)
        with session.production_session(sdk, "api", "secret") as result:
            self.assertEqual(result[1], [account])
        self.assertEqual(calls[0], ("construct", False))
        self.assertEqual(calls[1][1]["fetch_contract"], False)
        self.assertEqual(calls[-1], "logout")

    def test_simulation_session_cannot_select_production(self) -> None:
        modes: list[bool] = []

        class Api:
            def __init__(self, *, simulation: bool) -> None:
                modes.append(simulation)

            def login(self, **kwargs: object):
                return []

            def logout(self) -> None:
                return None

        sdk = SimpleNamespace(__version__="1.2.8", Shioaji=Api)
        with session.simulation_session(
            sdk,
            "api",
            "secret",
            fetch_contract=False,
        ):
            pass
        self.assertEqual(modes, [True])

    def test_production_session_omits_removed_contract_argument_on_1_7(self) -> None:
        calls: list[dict[str, object]] = []

        class Api:
            def __init__(self, *, simulation: bool) -> None:
                self.simulation = simulation

            def login(self, **kwargs: object):
                calls.append(kwargs)
                return []

            def logout(self) -> None:
                return None

        sdk = SimpleNamespace(__version__="1.7.2", Shioaji=Api)
        with session.production_session(sdk, "api", "secret"):
            pass

        self.assertNotIn("fetch_contract", calls[0])
        self.assertIs(calls[0]["subscribe_trade"], False)
        self.assertEqual(calls[0]["receive_window"], 30000)

    def test_simulation_session_omits_removed_contract_argument_on_1_7(self) -> None:
        calls: list[dict[str, object]] = []

        class Api:
            def __init__(self, *, simulation: bool) -> None:
                self.simulation = simulation

            def login(self, **kwargs: object):
                calls.append(kwargs)
                return []

            def logout(self) -> None:
                return None

        sdk = SimpleNamespace(__version__="1.7.2", Shioaji=Api)
        with session.simulation_session(
            sdk,
            "api",
            "secret",
            fetch_contract=True,
        ):
            pass

        self.assertNotIn("fetch_contract", calls[0])
        self.assertIs(calls[0]["subscribe_trade"], False)

    def test_login_failure_still_attempts_logout(self) -> None:
        calls: list[str] = []

        class Api:
            def __init__(self, *, simulation: bool) -> None:
                calls.append("construct")

            def login(self, **kwargs: object):
                calls.append("login")
                raise RuntimeError("offline")

            def logout(self) -> None:
                calls.append("logout")

        sdk = SimpleNamespace(__version__="1.2.8", Shioaji=Api)
        with self.assertRaises(session.BrokerSessionError):
            with session.production_session(sdk, "api", "secret"):
                pass
        self.assertEqual(calls, ["construct", "login", "logout"])


if __name__ == "__main__":
    unittest.main()
