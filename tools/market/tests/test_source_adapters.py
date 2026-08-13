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
    def test_taifex_put_call_adapter_uses_official_totals_and_computes_ratios(self) -> None:
        payload = (
            "日期,賣權成交量,買權成交量,買賣權成交量比率%,賣權未平倉量,買權未平倉量,買賣權未平倉量比率%\r\n"
            "2022/12/01,200,100,200.00,300,200,150.00,\r\n"
        ).encode("cp950")

        with patch.object(
            sources.urllib.request,
            "urlopen",
            return_value=FakeResponse(payload),
        ) as urlopen:
            result = sources.fetch_taifex_put_call_ratio(
                date(2022, 12, 1),
                date(2022, 12, 1),
            )

        self.assertEqual(
            result,
            [
                {
                    "date": "2022-12-01",
                    "product": "TXO",
                    "contract_scope": "monthly_and_weekly_combined",
                    "put_volume": 200,
                    "call_volume": 100,
                    "put_call_volume_ratio": 2.0,
                    "put_open_interest": 300,
                    "call_open_interest": 200,
                    "put_call_open_interest_ratio": 1.5,
                    "official_volume_ratio_percent": 200.0,
                    "official_open_interest_ratio_percent": 150.0,
                    "publication_at": None,
                    "publication_time_status": "UNKNOWN",
                    "qualification_eligible": False,
                    "observation_status": "complete",
                }
            ],
        )
        request = urlopen.call_args.args[0]
        self.assertTrue(request.full_url.endswith("/cht/3/dlPcRatioDown"))
        body = request.data.decode("ascii")
        self.assertIn("queryStartDate=2022%2F12%2F01", body)
        self.assertIn("queryEndDate=2022%2F12%2F01", body)

    def test_taifex_put_call_adapter_rejects_conflicting_duplicate_date(self) -> None:
        payload = (
            "日期,賣權成交量,買權成交量,買賣權成交量比率%,賣權未平倉量,買權未平倉量,買賣權未平倉量比率%\r\n"
            "2022/12/01,200,100,200.00,300,200,150.00,\r\n"
            "2022/12/01,201,100,201.00,300,200,150.00,\r\n"
        ).encode("cp950")

        with patch.object(
            sources.urllib.request,
            "urlopen",
            return_value=FakeResponse(payload),
        ):
            with self.assertRaises(sources.MarketSourceError) as raised:
                sources.fetch_taifex_put_call_ratio(
                    date(2022, 12, 1),
                    date(2022, 12, 1),
                )

        self.assertEqual(raised.exception.error_code, "taifex_put_call_conflict")

    def test_taifex_put_call_adapter_rejects_zero_call_denominator(self) -> None:
        payload = (
            "日期,賣權成交量,買權成交量,買賣權成交量比率%,賣權未平倉量,買權未平倉量,買賣權未平倉量比率%\r\n"
            "2022/12/01,200,0,0.00,300,200,150.00,\r\n"
        ).encode("cp950")

        with patch.object(
            sources.urllib.request,
            "urlopen",
            return_value=FakeResponse(payload),
        ):
            with self.assertRaises(sources.MarketSourceError) as raised:
                sources.fetch_taifex_put_call_ratio(
                    date(2022, 12, 1),
                    date(2022, 12, 1),
                )

        self.assertEqual(raised.exception.error_code, "taifex_put_call_invalid")

    def test_taifex_large_trader_adapter_normalizes_complete_tx_futures_and_options(self) -> None:
        futures_csv = (
            "日期,商品(契約),商品名稱(契約名稱),到期月份(週別),交易人類別,"
            "前五大交易人買方,前五大交易人賣方,前十大交易人買方,"
            "前十大交易人賣方,全市場未沖銷部位數\r\n"
            "2022/12/01,TX,臺股期貨(TX+MTX/4+TMF/20),999999,0,37354,38416,49320,50399,101717\r\n"
            "2022/12/01,TX,臺股期貨(TX+MTX/4+TMF/20),999999,1,34264,33281,41472,42725,101717\r\n"
        ).encode("cp950")
        options_csv = (
            "日期,商品(契約),商品名稱(契約名稱),買賣權,到期月份(週別),交易人類別,"
            "前五大交易人買方,前五大交易人賣方,前十大交易人買方,"
            "前十大交易人賣方,全市場未沖銷部位數\r\n"
            "2022/12/01,TXO,臺指選擇權,買權,999999,0,100,110,120,130,500\r\n"
            "2022/12/01,TXO,臺指選擇權,買權,999999,1,80,90,95,105,500\r\n"
            "2022/12/01,TXO,臺指選擇權,賣權,999999,0,140,150,160,170,600\r\n"
            "2022/12/01,TXO,臺指選擇權,賣權,999999,1,115,125,135,145,600\r\n"
        ).encode("cp950")

        with patch.object(
            sources.urllib.request,
            "urlopen",
            side_effect=[FakeResponse(futures_csv), FakeResponse(options_csv)],
        ) as urlopen:
            result = sources.fetch_taifex_large_trader_open_interest(
                date(2022, 12, 1),
                date(2022, 12, 1),
            )

        self.assertEqual(len(result), 6)
        self.assertEqual(
            result[0],
            {
                "date": "2022-12-01",
                "market": "futures",
                "product": "TX",
                "option_type": None,
                "trader_scope": "all_large_traders",
                "contract_scope": "all_contracts",
                "top5_long_open_interest": 37354,
                "top5_short_open_interest": 38416,
                "top10_long_open_interest": 49320,
                "top10_short_open_interest": 50399,
                "market_open_interest": 101717,
                "observation_status": "complete",
            },
        )
        self.assertEqual(
            {
                (row["market"], row["option_type"], row["trader_scope"])
                for row in result
            },
            {
                ("futures", None, "all_large_traders"),
                ("futures", None, "specific_legal_entities"),
                ("options", "call", "all_large_traders"),
                ("options", "call", "specific_legal_entities"),
                ("options", "put", "all_large_traders"),
                ("options", "put", "specific_legal_entities"),
            },
        )
        requests = [call.args[0] for call in urlopen.call_args_list]
        self.assertTrue(requests[0].full_url.endswith("/cht/3/largeTraderFutDown"))
        self.assertTrue(requests[1].full_url.endswith("/cht/3/largeTraderOptDown"))
        for request in requests:
            body = request.data.decode("ascii")
            self.assertIn("queryStartDate=2022%2F12%2F01", body)
            self.assertIn("queryEndDate=2022%2F12%2F01", body)

    def test_taifex_large_trader_adapter_rejects_incomplete_daily_identity(self) -> None:
        futures_csv = (
            "日期,商品(契約),商品名稱(契約名稱),到期月份(週別),交易人類別,"
            "前五大交易人買方,前五大交易人賣方,前十大交易人買方,"
            "前十大交易人賣方,全市場未沖銷部位數\r\n"
            "2022/12/01,TX,臺股期貨,999999,0,1,2,3,4,10\r\n"
            "2022/12/01,TX,臺股期貨,999999,1,1,2,3,4,10\r\n"
        ).encode("cp950")
        options_csv = (
            "日期,商品(契約),商品名稱(契約名稱),買賣權,到期月份(週別),交易人類別,"
            "前五大交易人買方,前五大交易人賣方,前十大交易人買方,"
            "前十大交易人賣方,全市場未沖銷部位數\r\n"
            "2022/12/01,TXO,臺指選擇權,買權,999999,0,1,2,3,4,10\r\n"
            "2022/12/01,TXO,臺指選擇權,買權,999999,1,1,2,3,4,10\r\n"
        ).encode("cp950")

        with patch.object(
            sources.urllib.request,
            "urlopen",
            side_effect=[FakeResponse(futures_csv), FakeResponse(options_csv)],
        ):
            with self.assertRaises(sources.MarketSourceError) as raised:
                sources.fetch_taifex_large_trader_open_interest(
                    date(2022, 12, 1),
                    date(2022, 12, 1),
                )

        self.assertEqual(raised.exception.error_code, "taifex_large_trader_incomplete")

    def test_taifex_large_trader_adapter_deduplicates_identical_provider_rows(self) -> None:
        futures_rows = (
            "2022/12/01,TX,臺股期貨,999999,0,1,2,3,4,10\r\n"
            "2022/12/01,TX,臺股期貨,999999,1,1,2,3,4,10\r\n"
        )
        options_rows = (
            "2022/12/01,TXO,臺指選擇權,買權,999999,0,1,2,3,4,10\r\n"
            "2022/12/01,TXO,臺指選擇權,買權,999999,1,1,2,3,4,10\r\n"
            "2022/12/01,TXO,臺指選擇權,賣權,999999,0,1,2,3,4,10\r\n"
            "2022/12/01,TXO,臺指選擇權,賣權,999999,1,1,2,3,4,10\r\n"
        )
        futures_csv = (
            "日期,商品(契約),商品名稱(契約名稱),到期月份(週別),交易人類別,"
            "前五大交易人買方,前五大交易人賣方,前十大交易人買方,"
            "前十大交易人賣方,全市場未沖銷部位數\r\n"
            + futures_rows
            + futures_rows
        ).encode("cp950")
        options_csv = (
            "日期,商品(契約),商品名稱(契約名稱),買賣權,到期月份(週別),交易人類別,"
            "前五大交易人買方,前五大交易人賣方,前十大交易人買方,"
            "前十大交易人賣方,全市場未沖銷部位數\r\n"
            + options_rows
            + options_rows
        ).encode("cp950")

        with patch.object(
            sources.urllib.request,
            "urlopen",
            side_effect=[FakeResponse(futures_csv), FakeResponse(options_csv)],
        ):
            result = sources.fetch_taifex_large_trader_open_interest(
                date(2022, 12, 1),
                date(2022, 12, 1),
            )

        self.assertEqual(len(result), 6)

    def test_official_us_close_adapter_intersects_complete_daily_closes(self) -> None:
        sp500 = b"observation_date,SP500\n2026-07-30,6350.00\n2026-07-31,6400.00\n"
        nasdaq = b"observation_date,NASDAQCOM\n2026-07-30,21200.00\n2026-07-31,21400.00\n"
        vix = (
            b"DATE,OPEN,HIGH,LOW,CLOSE\n"
            b"07/30/2026,17.0,17.5,16.0,16.4\n"
            b"07/31/2026,16.2,16.5,15.5,15.8\n"
        )
        with patch.object(
            sources.urllib.request,
            "urlopen",
            side_effect=[FakeResponse(sp500), FakeResponse(nasdaq), FakeResponse(vix)],
        ) as urlopen:
            result = sources.fetch_official_us_risk_daily(
                date(2026, 7, 30),
                date(2026, 7, 31),
            )

        self.assertEqual(
            result,
            [
                {
                    "date": "2026-07-30",
                    "sp500_close": 6350.0,
                    "nasdaq_close": 21200.0,
                    "vix_close": 16.4,
                    "observation_status": "complete",
                },
                {
                    "date": "2026-07-31",
                    "sp500_close": 6400.0,
                    "nasdaq_close": 21400.0,
                    "vix_close": 15.8,
                    "observation_status": "complete",
                },
            ],
        )
        requested_urls = [call.args[0].full_url for call in urlopen.call_args_list]
        self.assertIn("fredgraph.csv", requested_urls[0])
        self.assertIn("id=SP500", requested_urls[0])
        self.assertIn("id=NASDAQCOM", requested_urls[1])
        self.assertIn("VIX_History.csv", requested_urls[2])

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

    def test_finmind_foreign_derivatives_adapter_normalizes_futures_and_options(self) -> None:
        futures_rows = [
            {
                "futures_id": "TX",
                "date": "2026-07-30",
                "institutional_investors": "外資",
                "long_deal_volume": 12000,
                "short_deal_volume": 10000,
                "long_open_interest_balance_volume": 32000,
                "short_open_interest_balance_volume": 28000,
            },
            {
                "futures_id": "TX",
                "date": "2026-07-30",
                "institutional_investors": "投信",
                "long_deal_volume": 1,
                "short_deal_volume": 2,
                "long_open_interest_balance_volume": 3,
                "short_open_interest_balance_volume": 4,
            },
        ]
        options_rows = [
            {
                "option_id": "TXO",
                "date": "2026-07-30",
                "call_put": "買權",
                "institutional_investors": "外資",
                "long_deal_volume": 80000,
                "short_deal_volume": 70000,
                "long_open_interest_balance_volume": 76000,
                "short_open_interest_balance_volume": 56000,
            },
            {
                "option_id": "TXO",
                "date": "2026-07-30",
                "call_put": "賣權",
                "institutional_investors": "外資",
                "long_deal_volume": 60000,
                "short_deal_volume": 65000,
                "long_open_interest_balance_volume": 50000,
                "short_open_interest_balance_volume": 62000,
            },
        ]
        with patch.object(
            sources.urllib.request,
            "urlopen",
            side_effect=[
                FakeResponse(json.dumps({"data": futures_rows}).encode("utf-8")),
                FakeResponse(json.dumps({"data": options_rows}).encode("utf-8")),
            ],
        ) as urlopen:
            result = sources.fetch_finmind_foreign_derivatives_positioning(
                "test-token",
                date(2026, 7, 30),
                date(2026, 7, 30),
            )

        self.assertEqual(
            result,
            [
                {
                    "date": "2026-07-30",
                    "market": "futures",
                    "product": "TX",
                    "option_type": None,
                    "investor": "foreign",
                    "long_deal_volume": 12000,
                    "short_deal_volume": 10000,
                    "long_open_interest": 32000,
                    "short_open_interest": 28000,
                    "observation_status": "complete",
                },
                {
                    "date": "2026-07-30",
                    "market": "options",
                    "product": "TXO",
                    "option_type": "call",
                    "investor": "foreign",
                    "long_deal_volume": 80000,
                    "short_deal_volume": 70000,
                    "long_open_interest": 76000,
                    "short_open_interest": 56000,
                    "observation_status": "complete",
                },
                {
                    "date": "2026-07-30",
                    "market": "options",
                    "product": "TXO",
                    "option_type": "put",
                    "investor": "foreign",
                    "long_deal_volume": 60000,
                    "short_deal_volume": 65000,
                    "long_open_interest": 50000,
                    "short_open_interest": 62000,
                    "observation_status": "complete",
                },
            ],
        )
        urls = [call.args[0].full_url for call in urlopen.call_args_list]
        self.assertIn("dataset=TaiwanFuturesInstitutionalInvestors", urls[0])
        self.assertIn("data_id=TX", urls[0])
        self.assertIn("dataset=TaiwanOptionInstitutionalInvestors", urls[1])
        self.assertIn("data_id=TXO", urls[1])

    def test_finmind_foreign_derivatives_adapter_rejects_incomplete_date(self) -> None:
        futures_rows = [
            {
                "futures_id": "TX",
                "date": "2026-07-30",
                "institutional_investors": "外資",
                "long_deal_volume": 12,
                "short_deal_volume": 10,
                "long_open_interest_balance_volume": 32,
                "short_open_interest_balance_volume": 28,
            }
        ]
        options_rows = [
            {
                "option_id": "TXO",
                "date": "2026-07-30",
                "call_put": "買權",
                "institutional_investors": "外資",
                "long_deal_volume": 8,
                "short_deal_volume": 7,
                "long_open_interest_balance_volume": 76,
                "short_open_interest_balance_volume": 56,
            }
        ]
        with patch.object(
            sources.urllib.request,
            "urlopen",
            side_effect=[
                FakeResponse(json.dumps({"data": futures_rows}).encode("utf-8")),
                FakeResponse(json.dumps({"data": options_rows}).encode("utf-8")),
            ],
        ):
            with self.assertRaises(sources.MarketSourceError) as raised:
                sources.fetch_finmind_foreign_derivatives_positioning(
                    "test-token",
                    date(2026, 7, 30),
                    date(2026, 7, 30),
                )

        self.assertEqual(raised.exception.error_code, "institutional_dataset_incomplete")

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
