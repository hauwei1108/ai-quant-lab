"""Market source boundary tests with fake external transports。"""

from __future__ import annotations

import json
import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from tools.market.lib import sources


class FakeResponse:
    def __init__(self, content: bytes) -> None:
        self.content = content

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        return None

    def read(self) -> bytes:
        return self.content


class MarketSourceAdapterTests(unittest.TestCase):
    def test_finmind_adapter_keeps_transport_outside_market_domain(self) -> None:
        rows = [{"date": "2026-07-31", "close": 22000}]
        with patch.object(
            sources.urllib.request,
            "urlopen",
            return_value=FakeResponse(json.dumps({"data": rows}).encode("utf-8")),
        ) as urlopen:
            result = sources.fetch_finmind_futures_daily(
                "test-token",
                "TX",
                date(2026, 7, 1),
                date(2026, 7, 31),
                expected_fields={"date"},
            )

        self.assertEqual(result, rows)
        request = urlopen.call_args.args[0]
        self.assertIn("dataset=TaiwanFuturesDaily", request.full_url)
        self.assertEqual(request.headers["Authorization"], "Bearer test-token")

    def test_shioaji_adapter_separates_readonly_sdk_lifecycle(self) -> None:
        calls: list[object] = []

        class Api:
            def __init__(self, *, simulation: bool) -> None:
                calls.append(("construct", simulation))

            def login(self, **kwargs: object) -> None:
                calls.append(("login", kwargs))

            def logout(self) -> None:
                calls.append("logout")

        sdk = SimpleNamespace(__version__="1.2.8", Shioaji=Api)
        with sources.realtime_session(sdk, "api", "secret") as result:
            self.assertEqual(result[1], "1.2.8")
        self.assertEqual(calls[0], ("construct", False))
        self.assertEqual(calls[1][1]["subscribe_trade"], False)
        self.assertEqual(calls[-1], "logout")

    def test_shioaji_1_7_login_omits_removed_contract_argument(self) -> None:
        calls: list[object] = []

        class Api:
            def __init__(self, *, simulation: bool) -> None:
                calls.append(("construct", simulation))

            def login(self, **kwargs: object) -> None:
                calls.append(("login", kwargs))

            def logout(self) -> None:
                calls.append("logout")

        sdk = SimpleNamespace(__version__="1.7.2", Shioaji=Api)
        with sources.realtime_session(sdk, "api", "secret") as result:
            self.assertEqual(result[1], "1.7.2")

        login = calls[1][1]
        self.assertNotIn("fetch_contract", login)
        self.assertIs(login["subscribe_trade"], False)
        self.assertEqual(login["receive_window"], 30000)


if __name__ == "__main__":
    unittest.main()
