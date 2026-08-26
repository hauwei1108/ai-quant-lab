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
    def test_finmind_futures_tick_requests_one_contract_one_day(self) -> None:
        rows = [{"date": "2025-08-19 08:45:01", "futures_id": "TX", "contract_date": "202508", "price": 24000, "volume": 2}]
        with patch.object(sources.urllib.request, "urlopen", return_value=FakeResponse(json.dumps({"data": rows}).encode("utf-8"))) as urlopen:
            result = sources.fetch_finmind_futures_tick("test-token", "TX", date(2025, 8, 19), set(rows[0]))
        self.assertEqual(result, rows)
        self.assertIn("dataset=TaiwanFuturesTick", urlopen.call_args.args[0].full_url)
        self.assertIn("data_id=TX", urlopen.call_args.args[0].full_url)
    def test_finmind_dealer_volume_requests_exact_product_and_range(self) -> None:
        rows = [
            {"date": "2025-08-19", "dealer_code": "F001000", "dealer_name": "甲期貨", "futures_id": "TX", "volume": 100, "is_after_hour": False}
        ]
        with patch.object(
            sources.urllib.request,
            "urlopen",
            return_value=FakeResponse(json.dumps({"data": rows}).encode("utf-8")),
        ) as urlopen:
            result = sources.fetch_finmind_dealer_trading_volume(
                "test-token",
                dataset="TaiwanFuturesDealerTradingVolumeDaily",
                product_id="TX",
                start_date=date(2025, 8, 19),
                end_date=date(2025, 8, 19),
                expected_fields=set(rows[0]),
            )

        self.assertEqual(result, rows)
        request = urlopen.call_args.args[0]
        self.assertIn("dataset=TaiwanFuturesDealerTradingVolumeDaily", request.full_url)
        self.assertIn("data_id=TX", request.full_url)
        self.assertIn("start_date=2025-08-19", request.full_url)
        self.assertIn("end_date=2025-08-19", request.full_url)

    def test_finmind_securities_lending_all_requests_one_exact_date(self) -> None:
        rows = [
            {
                "date": "2025-08-19",
                "stock_id": "2330",
                "transaction_type": "議借",
                "volume": 1000,
                "fee_rate": 0.25,
                "close": 1180.0,
                "original_return_date": "2026-02-17",
                "original_lending_period": 182,
            }
        ]
        with patch.object(
            sources.urllib.request,
            "urlopen",
            return_value=FakeResponse(json.dumps({"data": rows}).encode("utf-8")),
        ) as urlopen:
            result = sources.fetch_finmind_securities_lending_all(
                "test-token",
                date(2025, 8, 19),
                expected_fields=set(rows[0]),
            )

        self.assertEqual(result, rows)
        request = urlopen.call_args.args[0]
        query = request.full_url
        self.assertIn("dataset=TaiwanStockSecuritiesLending", query)
        self.assertIn("start_date=2025-08-19", query)
        self.assertNotIn("data_id=", query)
        self.assertNotIn("end_date=", query)
        self.assertEqual(request.get_header("Authorization"), "Bearer test-token")

    def test_finmind_taiex_tpex_total_return_adapter_returns_exact_paired_dates(self) -> None:
        taiex_payload = {
            "msg": "success",
            "status": 200,
            "data": [
                {"date": "2024-01-02", "stock_id": "TAIEX", "price": 100.0},
                {"date": "2024-01-03", "stock_id": "TAIEX", "price": 101.0},
            ],
        }
        tpex_payload = {
            "msg": "success",
            "status": 200,
            "data": [
                {"date": "2024-01-02", "stock_id": "TPEx", "price": 200.0},
                {"date": "2024-01-03", "stock_id": "TPEx", "price": 198.0},
            ],
        }
        with patch.object(
            sources.urllib.request,
            "urlopen",
            side_effect=[
                FakeResponse(json.dumps(taiex_payload).encode("utf-8")),
                FakeResponse(json.dumps(tpex_payload).encode("utf-8")),
            ],
        ) as urlopen:
            result = sources.fetch_finmind_taiex_tpex_total_return(
                "test-token",
                date(2024, 1, 2),
                date(2024, 1, 3),
            )

        self.assertEqual(
            result,
            [
                {
                    "date": "2024-01-02",
                    "market": "TAIWAN",
                    "scope": "taiex_tpex_total_return_indices",
                    "taiex_total_return_index": 100.0,
                    "tpex_total_return_index": 200.0,
                    "observation_status": "complete",
                    "decision_usable_from": "next_trading_day_only",
                },
                {
                    "date": "2024-01-03",
                    "market": "TAIWAN",
                    "scope": "taiex_tpex_total_return_indices",
                    "taiex_total_return_index": 101.0,
                    "tpex_total_return_index": 198.0,
                    "observation_status": "complete",
                    "decision_usable_from": "next_trading_day_only",
                },
            ],
        )
        self.assertEqual(urlopen.call_count, 2)
        requested_urls = [call.args[0].full_url for call in urlopen.call_args_list]
        self.assertTrue(all("dataset=TaiwanStockTotalReturnIndex" in url for url in requested_urls))
        self.assertIn("data_id=TAIEX", requested_urls[0])
        self.assertIn("data_id=TPEx", requested_urls[1])

    def test_finmind_taiex_tpex_total_return_adapter_rejects_incomplete_pairs(self) -> None:
        payloads = [
            {
                "msg": "success",
                "status": 200,
                "data": [
                    {"date": "2024-01-02", "stock_id": "TAIEX", "price": 100.0},
                    {"date": "2024-01-03", "stock_id": "TAIEX", "price": 101.0},
                ],
            },
            {
                "msg": "success",
                "status": 200,
                "data": [
                    {"date": "2024-01-02", "stock_id": "TPEx", "price": 200.0},
                ],
            },
        ]
        with patch.object(
            sources.urllib.request,
            "urlopen",
            side_effect=[
                FakeResponse(json.dumps(payload).encode("utf-8"))
                for payload in payloads
            ],
        ):
            with self.assertRaises(sources.MarketSourceError) as raised:
                sources.fetch_finmind_taiex_tpex_total_return(
                    "test-token",
                    date(2024, 1, 2),
                    date(2024, 1, 3),
                )

        self.assertEqual(
            raised.exception.error_code,
            "finmind_total_return_pair_incomplete",
        )

    def test_finmind_taiex_tpex_total_return_adapter_rejects_provider_failure_status(self) -> None:
        payload = {
            "msg": "quota exceeded",
            "status": 402,
            "data": [
                {"date": "2024-01-02", "stock_id": "TAIEX", "price": 100.0},
            ],
        }
        with patch.object(
            sources.urllib.request,
            "urlopen",
            return_value=FakeResponse(json.dumps(payload).encode("utf-8")),
        ):
            with self.assertRaises(sources.MarketSourceError) as raised:
                sources.fetch_finmind_taiex_tpex_total_return(
                    "test-token",
                    date(2024, 1, 2),
                    date(2024, 1, 2),
                )

        self.assertEqual(raised.exception.error_code, "finmind_total_return_provider_error")

    def test_finmind_etf_attention_omits_date_when_exact_pair_is_incomplete(self) -> None:
        rows = [
            {
                "date": "2024-12-04",
                "stock_id": "00631L",
                "Trading_money": 600,
            }
        ]
        with patch.object(
            sources.urllib.request,
            "urlopen",
            return_value=FakeResponse(json.dumps({"data": rows}).encode("utf-8")),
        ):
            result = sources.fetch_finmind_leveraged_inverse_etf_attention(
                "test-token",
                date(2024, 12, 4),
                date(2024, 12, 4),
            )

        self.assertEqual(result, [])

    def test_finmind_etf_attention_retries_connection_reset(self) -> None:
        rows = [
            {"date": "2024-12-05", "stock_id": "00631L", "Trading_money": 600},
            {"date": "2024-12-05", "stock_id": "00632R", "Trading_money": 400},
        ]
        with (
            patch.object(
                sources.urllib.request,
                "urlopen",
                side_effect=[
                    ConnectionResetError("temporary"),
                    FakeResponse(json.dumps({"data": rows}).encode("utf-8")),
                ],
            ) as urlopen,
            patch.object(sources.time, "sleep") as sleep,
        ):
            result = sources.fetch_finmind_leveraged_inverse_etf_attention(
                "test-token",
                date(2024, 12, 5),
                date(2024, 12, 5),
            )

        self.assertEqual(len(result), 1)
        self.assertEqual(urlopen.call_count, 2)
        sleep.assert_called_once_with(0.5)

    def test_finmind_entitlement_adapter_returns_only_usage_and_limit(self) -> None:
        payload = json.dumps(
            {
                "user_count": 14,
                "api_request_limit": 6000,
                "email": "must-not-leave-source-boundary@example.com",
            }
        ).encode("utf-8")

        with patch.object(
            sources.urllib.request,
            "urlopen",
            return_value=FakeResponse(payload),
        ) as urlopen:
            result = sources.fetch_finmind_entitlement("super-secret-token")

        self.assertEqual(
            result,
            {"user_count": 14, "api_request_limit": 6000},
        )
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, sources.FINMIND_USER_INFO_API)
        self.assertEqual(
            request.get_header("Authorization"),
            "Bearer super-secret-token",
        )
        self.assertNotIn("email", result)

    def test_twse_market_breadth_adapter_uses_stock_counts_from_official_daily_table(self) -> None:
        payload = json.dumps(
            {
                "stat": "OK",
                "date": "20160104",
                "tables": [
                    {
                        "title": "漲跌證券數合計",
                        "fields": ["類型", "整體市場", "股票"],
                        "data": [
                            ["上漲(漲停)", "1,558(8)", "117(6)"],
                            ["下跌(跌停)", "3,449(63)", "708(1)"],
                            ["持平", "192", "37"],
                            ["未成交", "4,721", "8"],
                            ["無比價", "1,313", "3"],
                        ],
                    }
                ],
            },
            ensure_ascii=False,
        ).encode("utf-8")

        with patch.object(
            sources.urllib.request,
            "urlopen",
            return_value=FakeResponse(payload),
        ) as urlopen:
            result = sources.fetch_twse_market_breadth(
                date(2016, 1, 4),
                date(2016, 1, 4),
            )

        self.assertEqual(
            result,
            [
                {
                    "date": "2016-01-04",
                    "market": "TWSE",
                    "scope": "stocks",
                    "advances": 117,
                    "advance_limits": 6,
                    "declines": 708,
                    "decline_limits": 1,
                    "unchanged": 37,
                    "no_trade": 8,
                    "no_comparison": 3,
                    "observation_status": "complete",
                    "decision_usable_from": "next_trading_day_only",
                }
            ],
        )
        request = urlopen.call_args.args[0]
        tls_context = urlopen.call_args.kwargs["context"]
        self.assertTrue(tls_context.check_hostname)
        self.assertEqual(tls_context.verify_mode, sources.ssl.CERT_REQUIRED)
        self.assertFalse(tls_context.verify_flags & sources.ssl.VERIFY_X509_STRICT)
        self.assertEqual(request.full_url.count("date=20160104"), 1)
        self.assertIn("type=MS", request.full_url)
        self.assertIn("response=json", request.full_url)

    def test_twse_market_breadth_adapter_rejects_response_date_mismatch(self) -> None:
        payload = json.dumps(
            {"stat": "OK", "date": "20160105", "tables": []},
            ensure_ascii=False,
        ).encode("utf-8")
        with patch.object(
            sources.urllib.request,
            "urlopen",
            return_value=FakeResponse(payload),
        ):
            with self.assertRaises(sources.MarketSourceError) as raised:
                sources.fetch_twse_market_breadth(date(2016, 1, 4), date(2016, 1, 4))
        self.assertEqual(raised.exception.error_code, "twse_market_breadth_date_mismatch")

    def test_twse_market_breadth_adapter_rejects_non_stock_table_contract(self) -> None:
        payload = json.dumps(
            {
                "stat": "OK",
                "date": "20160104",
                "tables": [
                    {
                        "title": "漲跌證券數合計",
                        "fields": ["類型", "整體市場"],
                        "data": [],
                    }
                ],
            },
            ensure_ascii=False,
        ).encode("utf-8")
        with patch.object(
            sources.urllib.request,
            "urlopen",
            return_value=FakeResponse(payload),
        ):
            with self.assertRaises(sources.MarketSourceError) as raised:
                sources.fetch_twse_market_breadth(date(2016, 1, 4), date(2016, 1, 4))
        self.assertEqual(raised.exception.error_code, "twse_market_breadth_schema_mismatch")

    def test_twse_sector_total_return_adapter_reads_official_monthly_report(self) -> None:
        payload = json.dumps(
            {
                "stat": "OK",
                "date": "20240101",
                "title": "113年01月 電子類報酬指數及金融保險類報酬指數",
                "fields": [
                    "日　期",
                    "電子類報酬指數",
                    "半導體類報酬指數",
                    "電腦及週邊設備類報酬指數",
                    "光電類報酬指數",
                    "通信網路類報酬指數",
                    "電子零組件類報酬指數",
                    "電子通路類報酬指數",
                    "資訊服務類報酬指數",
                    "其他電子類報酬指數",
                    "金融保險類報酬指數",
                ],
                "data": [
                    [
                        "113/01/02",
                        "1,234.56",
                        "600.00",
                        "200.00",
                        "50.00",
                        "250.00",
                        "300.00",
                        "310.00",
                        "270.00",
                        "160.00",
                        "2,345.67",
                    ],
                    [
                        "113/01/03",
                        "1,240.00",
                        "605.00",
                        "201.00",
                        "51.00",
                        "251.00",
                        "301.00",
                        "311.00",
                        "271.00",
                        "161.00",
                        "2,350.00",
                    ],
                ],
            },
            ensure_ascii=False,
        ).encode("utf-8")

        with patch.object(
            sources.urllib.request,
            "urlopen",
            return_value=FakeResponse(payload),
        ) as urlopen:
            result = sources.fetch_twse_sector_total_return(
                date(2024, 1, 2),
                date(2024, 1, 3),
            )

        self.assertEqual(
            result,
            [
                {
                    "date": "2024-01-02",
                    "market": "TWSE",
                    "scope": "sector_total_return_indices",
                    "electronic_total_return_index": 1234.56,
                    "financial_insurance_total_return_index": 2345.67,
                    "observation_status": "complete",
                    "decision_usable_from": "next_trading_day_only",
                },
                {
                    "date": "2024-01-03",
                    "market": "TWSE",
                    "scope": "sector_total_return_indices",
                    "electronic_total_return_index": 1240.0,
                    "financial_insurance_total_return_index": 2350.0,
                    "observation_status": "complete",
                    "decision_usable_from": "next_trading_day_only",
                },
            ],
        )
        request = urlopen.call_args.args[0]
        self.assertIn("indicesReport/EFTRI", request.full_url)
        self.assertIn("date=20240101", request.full_url)
        self.assertIn("response=json", request.full_url)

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

    def test_finmind_option_daily_adapter_requests_txo_range(self) -> None:
        rows = [
            {
                "date": "2024-01-02",
                "option_id": "TXO",
                "contract_date": "202402",
                "strike_price": 17000,
                "call_put": "put",
                "open": 10.0,
                "max": 12.0,
                "min": 8.0,
                "close": 11.0,
                "volume": 20,
                "settlement_price": 10.5,
                "open_interest": 100,
                "trading_session": "position",
            }
        ]
        with patch.object(
            sources.urllib.request,
            "urlopen",
            return_value=FakeResponse(json.dumps({"data": rows}).encode("utf-8")),
        ) as urlopen:
            result = sources.fetch_finmind_option_daily(
                "test-token",
                "TXO",
                date(2024, 1, 2),
                date(2024, 1, 31),
                expected_fields=set(rows[0]),
            )

        self.assertEqual(result, rows)
        request = urlopen.call_args.args[0]
        query = request.full_url.split("?", 1)[1]
        self.assertIn("dataset=TaiwanOptionDaily", query)
        self.assertIn("data_id=TXO", query)
        self.assertIn("start_date=2024-01-02", query)
        self.assertIn("end_date=2024-01-31", query)
        self.assertEqual(request.get_header("Authorization"), "Bearer test-token")

    def test_finmind_all_stock_daily_adapter_requests_one_date_without_stock_id(self) -> None:
        rows = [
            {
                "date": "2016-01-04",
                "stock_id": "2330",
                "Trading_Volume": 39163000,
                "Trading_money": 5608987000,
                "open": 143.0,
                "max": 144.5,
                "min": 142.0,
                "close": 143.5,
                "spread": 0.5,
                "Trading_turnover": 13134,
            }
        ]
        with patch.object(
            sources.urllib.request,
            "urlopen",
            return_value=FakeResponse(json.dumps({"data": rows}).encode("utf-8")),
        ) as urlopen:
            result = sources.fetch_finmind_all_stock_daily(
                "test-token",
                date(2016, 1, 4),
            )

        self.assertEqual(result, rows)
        request = urlopen.call_args.args[0]
        query = request.full_url.split("?", 1)[1]
        self.assertIn("dataset=TaiwanStockPrice", query)
        self.assertIn("start_date=2016-01-04", query)
        self.assertNotIn("data_id=", query)
        self.assertNotIn("end_date=", query)
        self.assertEqual(request.get_header("Authorization"), "Bearer test-token")

    def test_finmind_all_stock_daily_retries_transient_connection_error(self) -> None:
        rows = [
            {
                "date": "2016-01-04",
                "stock_id": "2330",
                "Trading_Volume": 39163000,
                "Trading_money": 5608987000,
                "open": 143.0,
                "max": 144.5,
                "min": 142.0,
                "close": 143.5,
                "spread": 0.5,
                "Trading_turnover": 13134,
            }
        ]
        with (
            patch.object(
                sources.urllib.request,
                "urlopen",
                side_effect=[
                    sources.urllib.error.URLError("temporary"),
                    FakeResponse(json.dumps({"data": rows}).encode("utf-8")),
                ],
            ) as urlopen,
            patch.object(sources.time, "sleep") as sleep,
        ):
            result = sources.fetch_finmind_all_stock_daily(
                "test-token",
                date(2016, 1, 4),
            )

        self.assertEqual(result, rows)
        self.assertEqual(urlopen.call_count, 2)
        sleep.assert_called_once_with(0.5)

    def test_finmind_all_stock_daily_adapter_rejects_duplicate_stock_identity(self) -> None:
        row = {
            "date": "2016-01-04",
            "stock_id": "2330",
            "Trading_Volume": 39163000,
            "Trading_money": 5608987000,
            "open": 143.0,
            "max": 144.5,
            "min": 142.0,
            "close": 143.5,
            "spread": 0.5,
            "Trading_turnover": 13134,
        }
        payload = json.dumps({"data": [row, dict(row)]}).encode("utf-8")
        with patch.object(
            sources.urllib.request,
            "urlopen",
            return_value=FakeResponse(payload),
        ):
            with self.assertRaises(sources.MarketSourceError) as raised:
                sources.fetch_finmind_all_stock_daily(
                    "test-token",
                    date(2016, 1, 4),
                )

        self.assertEqual(raised.exception.error_code, "stock_identity_invalid")

    def test_finmind_four_digit_breadth_uses_only_stable_numeric_universe(self) -> None:
        rows = [
            {"stock_id": "0050", "spread": 1, "close": 10},
            {"stock_id": "2330", "spread": 1, "close": 100},
            {"stock_id": "6488", "spread": -1, "close": 80},
            {"stock_id": "1101", "spread": 0, "close": 20},
            {"stock_id": "2881A", "spread": 1, "close": 10},
            {"stock_id": "720001", "spread": 1, "close": 0.1},
            {"stock_id": "9999", "spread": 0, "close": 0},
        ]
        with patch.object(
            sources,
            "fetch_finmind_all_stock_daily",
            return_value=rows,
        ):
            result = sources.fetch_finmind_four_digit_breadth(
                "test-token",
                date(2016, 1, 4),
                date(2016, 1, 4),
            )

        self.assertEqual(
            result,
            [
                {
                    "date": "2016-01-04",
                    "market": "TAIWAN_MIXED",
                    "scope": "numeric_four_digit_equity_like",
                    "advances": 1,
                    "declines": 1,
                    "unchanged": 1,
                    "observation_status": "complete",
                    "decision_usable_from": "next_trading_day_only",
                }
            ],
        )

    def test_finmind_all_stock_institutional_daily_uses_sponsor_date_query(self) -> None:
        rows = [
            {
                "date": "2016-01-04",
                "stock_id": "2330",
                "buy": 12000,
                "name": "Foreign_Investor",
                "sell": 7000,
            },
            {
                "date": "2016-01-04",
                "stock_id": "2330",
                "buy": 10,
                "name": "Dealer_Hedging",
                "sell": 20,
            },
        ]
        with patch.object(
            sources.urllib.request,
            "urlopen",
            return_value=FakeResponse(json.dumps({"data": rows}).encode("utf-8")),
        ) as urlopen:
            result = sources.fetch_finmind_all_stock_institutional_daily(
                "test-token",
                date(2016, 1, 4),
            )

        self.assertEqual(result, rows)
        request = urlopen.call_args.args[0]
        query = request.full_url.split("?", 1)[1]
        self.assertIn(
            "dataset=TaiwanStockInstitutionalInvestorsBuySell",
            query,
        )
        self.assertIn("start_date=2016-01-04", query)
        self.assertNotIn("data_id=", query)
        self.assertNotIn("end_date=", query)
        self.assertEqual(request.get_header("Authorization"), "Bearer test-token")

    def test_finmind_foreign_buy_breadth_counts_only_four_digit_foreign_investor(self) -> None:
        rows = [
            {"stock_id": "2330", "name": "Foreign_Investor", "buy": 12, "sell": 7},
            {"stock_id": "6488", "name": "Foreign_Investor", "buy": 3, "sell": 10},
            {"stock_id": "1101", "name": "Foreign_Investor", "buy": 5, "sell": 5},
            {"stock_id": "0050", "name": "Foreign_Investor", "buy": 100, "sell": 0},
            {"stock_id": "2881A", "name": "Foreign_Investor", "buy": 100, "sell": 0},
            {"stock_id": "2330", "name": "Foreign_Dealer_Self", "buy": 0, "sell": 100},
            {"stock_id": "6488", "name": "Investment_Trust", "buy": 100, "sell": 0},
        ]
        with patch.object(
            sources,
            "fetch_finmind_all_stock_institutional_daily",
            return_value=rows,
        ):
            result = sources.fetch_finmind_foreign_buy_breadth(
                "test-token",
                date(2016, 1, 4),
                date(2016, 1, 4),
            )

        self.assertEqual(
            result,
            [
                {
                    "date": "2016-01-04",
                    "market": "TAIWAN_MIXED",
                    "scope": "numeric_four_digit_foreign_investor_flow",
                    "investor_name": "Foreign_Investor",
                    "advances": 1,
                    "declines": 1,
                    "unchanged": 1,
                    "observation_status": "complete",
                    "decision_usable_from": "next_trading_day_only",
                }
            ],
        )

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

    def test_finmind_dealer_derivatives_adapter_selects_exact_participant(self) -> None:
        common = {
            "date": "2026-07-30",
            "institutional_investors": "自營商",
            "long_deal_volume": 12,
            "short_deal_volume": 10,
            "long_open_interest_balance_volume": 32,
            "short_open_interest_balance_volume": 28,
        }
        futures_rows = [{"futures_id": "TX", **common}]
        options_rows = [
            {"option_id": "TXO", "call_put": "買權", **common},
            {"option_id": "TXO", "call_put": "賣權", **common},
        ]
        with patch.object(
            sources.urllib.request,
            "urlopen",
            side_effect=[
                FakeResponse(json.dumps({"data": futures_rows}).encode("utf-8")),
                FakeResponse(json.dumps({"data": options_rows}).encode("utf-8")),
            ],
        ):
            result = sources.fetch_finmind_dealer_derivatives_positioning(
                "test-token", date(2026, 7, 30), date(2026, 7, 30)
            )

        self.assertEqual(len(result), 3)
        self.assertEqual({row["investor"] for row in result}, {"dealer"})
        self.assertEqual(
            {(row["market"], row["option_type"]) for row in result},
            {("futures", None), ("options", "call"), ("options", "put")},
        )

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
