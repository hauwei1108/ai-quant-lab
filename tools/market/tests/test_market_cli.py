"""Market CLI 的離線契約測試。"""

from __future__ import annotations

import importlib.util
import contextlib
import copy
import csv
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from datetime import date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "market.py"
SPEC = importlib.util.spec_from_file_location("market_cli", MODULE_PATH)
assert SPEC and SPEC.loader
market_cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(market_cli)


SAMPLE_ROWS = [
    {
        "date": f"2026-06-{day:02d}",
        "futures_id": "TX",
        "contract_date": "202607",
        "open": 22000 + day,
        "max": 22100 + day,
        "min": 21900 + day,
        "close": 22050 + day,
        "spread": 0,
        "spread_per": 0,
        "volume": 10000 + day,
        "settlement_price": 22040 + day,
        "open_interest": 50000 + day,
        "trading_session": "position",
    }
    for day in range(1, 29)
]

OPTION_SAMPLE_ROWS = [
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
    },
    {
        "date": "2024-01-02",
        "option_id": "TXO",
        "contract_date": "202402",
        "strike_price": 19000,
        "call_put": "call",
        "open": 9.0,
        "max": 11.0,
        "min": 7.0,
        "close": 10.0,
        "volume": 18,
        "settlement_price": 9.5,
        "open_interest": 90,
        "trading_session": "position",
    },
    {
        "date": "2024-01-02",
        "option_id": "TXO",
        "contract_date": "202402",
        "strike_price": 17000,
        "call_put": "put",
        "open": 8.0,
        "max": 9.0,
        "min": 7.0,
        "close": 8.5,
        "volume": 4,
        "settlement_price": 0.0,
        "open_interest": 0,
        "trading_session": "after_market",
    },
]

MARGIN_MAINTENANCE_SAMPLE_ROWS = [
    {
        "date": "2026-08-19",
        "stock_id": "2330",
        "margin_balance": 12000,
        "margin_cost": 1010.5,
        "margin_ratio": 0.6,
        "margin_maintenance": 145.2,
    },
    {
        "date": "2026-08-19",
        "stock_id": "2317",
        "margin_balance": 8000,
        "margin_cost": 210.0,
        "margin_ratio": 0.6,
        "margin_maintenance": 128.4,
    },
]

SECURITIES_LENDING_SAMPLE_ROWS = [
    {
        "date": "2025-08-19",
        "stock_id": "2330",
        "transaction_type": "議借",
        "volume": 1000,
        "fee_rate": 0.25,
        "close": 1180.0,
        "original_return_date": "2026-02-17",
        "original_lending_period": 182,
    },
    {
        "date": "2025-08-19",
        "stock_id": "2317",
        "transaction_type": "競價",
        "volume": 2000,
        "fee_rate": 1.05,
        "close": 210.0,
        "original_return_date": "2026-02-17",
        "original_lending_period": 182,
    },
]

FUTURES_DEALER_SAMPLE_ROWS = [
    {"date": "2025-08-19", "dealer_code": "F001000", "dealer_name": "甲期貨", "futures_id": "TX", "volume": 100, "is_after_hour": False},
    {"date": "2025-08-19", "dealer_code": "F002000", "dealer_name": "乙期貨", "futures_id": "TX", "volume": 300, "is_after_hour": False},
    {"date": "2025-08-19", "dealer_code": "F001000", "dealer_name": "甲期貨", "futures_id": "TX", "volume": 50, "is_after_hour": True},
]

OPTION_DEALER_SAMPLE_ROWS = [
    {"date": "2025-08-19", "dealer_code": "F001000", "dealer_name": "甲期貨", "option_id": "TXO", "volume": 200, "is_after_hour": False},
    {"date": "2025-08-19", "dealer_code": "F002000", "dealer_name": "乙期貨", "option_id": "TXO", "volume": 200, "is_after_hour": False},
]


class FakeHttpResponse:
    def __init__(self, payload: bytes) -> None:
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        return None

    def read(self) -> bytes:
        return self.payload


def complete_day_kbars(
    trading_date: date,
    *,
    close_offset: float = 0.0,
    start_minute: int = 46,
) -> dict[str, list[float | int]]:
    timestamps = []
    opens = []
    highs = []
    lows = []
    closes = []
    volumes = []
    amounts = []
    start = datetime.combine(
        trading_date,
        datetime.min.time(),
        tzinfo=market_cli.TAIPEI,
    ).replace(hour=8, minute=start_minute)
    for index in range(300):
        observed_at = start + timedelta(minutes=index)
        timestamps.append(
            int(
                observed_at.replace(tzinfo=market_cli.UTC).timestamp()
                * 1_000_000_000
            )
        )
        open_value = 22000.0 + close_offset + index / 100
        opens.append(open_value)
        highs.append(open_value + 2)
        lows.append(open_value - 2)
        closes.append(open_value + 1)
        volumes.append(10 + index)
        amounts.append(1000 + index)
    return {
        "ts": timestamps,
        "Open": opens,
        "High": highs,
        "Low": lows,
        "Close": closes,
        "Volume": volumes,
        "Amount": amounts,
    }


def combined_kbars(*datasets: dict[str, list[float | int]]) -> dict[str, list[float | int]]:
    return {
        field: [value for dataset in datasets for value in dataset[field]]
        for field in datasets[0]
    }


def refresh_session_evidence_hashes(envelope: dict) -> None:
    contracts = envelope["data"]["contracts"]
    for contract in contracts:
        bars = contract["bars"]
        contract["bar_count"] = len(bars)
        contract["first_bar_at"] = bars[0]["timestamp"] if bars else None
        contract["last_bar_at"] = bars[-1]["timestamp"] if bars else None
        contract["bars_sha256"] = hashlib.sha256(
            json.dumps(
                bars,
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            ).encode()
        ).hexdigest()
        if bars:
            contract.update(
                open=bars[0]["open"],
                high=max(item["high"] for item in bars),
                low=min(item["low"] for item in bars),
                close=bars[-1]["close"],
                volume=sum(item["volume"] for item in bars),
            )
    pair = [
        {
            key: item[key]
            for key in (
                "code",
                "delivery_month",
                "canonical_contract",
                "bar_count",
                "bar_coverage",
                "first_bar_at",
                "last_bar_at",
                "open",
                "high",
                "low",
                "close",
                "volume",
                "bars_sha256",
            )
        }
        for item in contracts
    ]
    envelope["data"]["session_sha256"] = hashlib.sha256(
        json.dumps(
            pair,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode()
    ).hexdigest()


class MarketCliTest(unittest.TestCase):
    def test_market_health_advertises_large_holder_share_capability(self) -> None:
        envelope, exit_code = market_cli.command_health(SimpleNamespace(context=None))

        self.assertEqual(exit_code, 0)
        self.assertEqual(
            envelope["data"]["capabilities"][
                "historical_finmind_four_digit_large_holder_share"
            ],
            ["TAIWAN-FOUR-DIGIT-LARGE-HOLDER-SHARE"],
        )

    def test_finmind_large_holder_share_public_sync_uses_registered_dataset_path(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                envelope, exit_code = market_cli.command_data_sync(
                    SimpleNamespace(
                        context=None,
                        source="finmind",
                        dataset="large-holder-share-four-digit",
                        product="TAIWAN-FOUR-DIGIT-LARGE-HOLDER-SHARE",
                        start="2024-01-05",
                        end="2024-01-05",
                        dry_run=True,
                    )
                )
            finally:
                market_cli.DATA_ROOT = original_root

        self.assertEqual(exit_code, 0)
        self.assertIn(
            str(
                Path("finmind")
                / "TaiwanStockHoldingSharesPerLargeHolderShare"
                / "TAIWAN-FOUR-DIGIT-LARGE-HOLDER-SHARE"
            ),
            envelope["data"]["target"],
        )

    def test_finmind_large_holder_share_public_sync_persists_four_digit_rows(self) -> None:
        provider_rows = []
        for stock_id in range(1000, 1100):
            provider_rows.extend(
                [
                    {
                        "date": "2024-01-05",
                        "stock_id": str(stock_id),
                        "HoldingSharesLevel": "200001-400000",
                        "people": 20,
                        "percent": 61.67,
                        "unit": 600000,
                    },
                    {
                        "date": "2024-01-05",
                        "stock_id": str(stock_id),
                        "HoldingSharesLevel": "400001-600000",
                        "people": 5,
                        "percent": 25.0,
                        "unit": 250000,
                    },
                    {
                        "date": "2024-01-05",
                        "stock_id": str(stock_id),
                        "HoldingSharesLevel": "more than 1,000,001",
                        "people": 2,
                        "percent": 15.0,
                        "unit": 150000,
                    },
                    {
                        "date": "2024-01-05",
                        "stock_id": str(stock_id),
                        "HoldingSharesLevel": "差異數調整（說明4）",
                        "people": 0,
                        "percent": -1.67,
                        "unit": -1,
                    },
                    {
                        "date": "2024-01-05",
                        "stock_id": str(stock_id),
                        "HoldingSharesLevel": "total",
                        "people": 27,
                        "percent": 100.0,
                        "unit": 1000000,
                    },
                ]
            )
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli.market_sources.urllib.request,
                        "urlopen",
                        return_value=FakeHttpResponse(
                            json.dumps({"status": 200, "data": provider_rows}).encode("utf-8")
                        ),
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="large-holder-share-four-digit",
                            product="TAIWAN-FOUR-DIGIT-LARGE-HOLDER-SHARE",
                            start="2024-01-05",
                            end="2024-01-05",
                            dry_run=False,
                        )
                    )
                    artifact = Path(envelope["data"]["artifact"])
                    rows = [
                        json.loads(line)
                        for line in artifact.read_text(encoding="utf-8").splitlines()
                    ]
            finally:
                market_cli.DATA_ROOT = original_root

        self.assertEqual(exit_code, 0)
        self.assertEqual(envelope["data"]["record_count"], 100)
        self.assertEqual(envelope["data"]["large_holder_threshold_shares"], 400000)
        self.assertEqual(rows[0]["stock_id"], "1000")
        self.assertEqual(rows[0]["large_holder_percent"], 40.0)
        self.assertEqual(rows[0]["distribution_adjustment_percent"], -1.67)
        self.assertEqual(
            rows[0]["decision_usable_from"],
            "after_two_calendar_days_then_next_complete_tx_observation",
        )
        self.assertNotIn("secret", json.dumps(envelope))

    def test_futures_contracts_prefers_shioaji_1_7_query_api(self) -> None:
        contracts = [SimpleNamespace(code="TXFH6")]

        class ContractQuery:
            def __init__(self) -> None:
                self.roots: list[str] = []

            def futures(self, root: str) -> list[SimpleNamespace]:
                self.roots.append(root)
                return contracts

        query = ContractQuery()
        api = SimpleNamespace(contracts=query)

        self.assertEqual(market_cli.futures_contracts(api, "TX"), contracts)
        self.assertEqual(query.roots, ["TXF"])

    def test_futures_contract_info_loads_shioaji_1_7_details(self) -> None:
        contract = SimpleNamespace(code="TMFR1", target_code="TMFU6")
        details = SimpleNamespace(
            code="TMFR1",
            delivery_month="202609",
            delivery_date="2026-09-16",
        )
        seen: list[SimpleNamespace] = []
        api = SimpleNamespace(
            contracts=SimpleNamespace(
                info=lambda value: seen.append(value) or details,
            )
        )

        self.assertIs(market_cli.futures_contract_info(api, contract), details)
        self.assertEqual(seen, [contract])

    def test_futures_contract_info_rejects_mismatched_details(self) -> None:
        contract = SimpleNamespace(code="TMFR1", target_code="TMFU6")
        api = SimpleNamespace(
            contracts=SimpleNamespace(
                info=lambda _value: SimpleNamespace(
                    code="TXFR1",
                    delivery_month="202609",
                ),
            )
        )

        with self.assertRaises(market_cli.CliError) as raised:
            market_cli.futures_contract_info(api, contract)
        self.assertEqual(
            raised.exception.error_code,
            "contract_delivery_month_invalid",
        )

    def test_resolve_futures_contract_accepts_unique_canonical_delivery_month(self) -> None:
        near = SimpleNamespace(code="TMFJ6", delivery_month="202610")
        following = SimpleNamespace(code="TMFK6", delivery_month="202611")
        api = SimpleNamespace(contracts=SimpleNamespace(futures=lambda _root: [near, following]))
        self.assertIs(market_cli.resolve_futures_contract(api, "TMF", "TMF202610"), near)
        with self.assertRaises(market_cli.CliError) as raised:
            market_cli.resolve_futures_contract(api, "TMF", "TMF202612")
        self.assertEqual(raised.exception.error_code, "contract_not_found")

    def test_load_context_accepts_only_repository_or_explicit_gateway_root(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            repository = root / "repository"
            runtime_root = root / "operational"
            gateway_root = runtime_root / "runtime"
            automation_root = runtime_root / "workspace" / "automation"
            denied_root = root / "denied"
            repository.mkdir()
            gateway_root.mkdir(parents=True)
            automation_root.mkdir(parents=True)
            denied_root.mkdir()
            allowed = gateway_root / "market.yaml"
            operational_automation = automation_root / "agent-paper-market-context.json"
            denied = denied_root / "market.yaml"
            denied_operational_data = runtime_root / "workspace" / "data" / "market-context.yaml"
            denied_operational_data.parent.mkdir(parents=True)
            allowed.write_text("status: active\n", encoding="utf-8")
            operational_automation.write_text("status: active\n", encoding="utf-8")
            denied.write_text("status: active\n", encoding="utf-8")
            denied_operational_data.write_text("status: active\n", encoding="utf-8")
            original_repository = market_cli.REPOSITORY_ROOT
            original_runtime = market_cli.MARKET_RUNTIME_ROOT
            market_cli.REPOSITORY_ROOT = repository
            market_cli.MARKET_RUNTIME_ROOT = runtime_root
            try:
                context, context_path, _ = market_cli.load_context(str(allowed))
                self.assertEqual(context["status"], "active")
                self.assertEqual(context_path, allowed.resolve())
                context, context_path, _ = market_cli.load_context(
                    str(operational_automation)
                )
                self.assertEqual(context["status"], "active")
                self.assertEqual(context_path, operational_automation.resolve())
                with self.assertRaises(market_cli.CliError):
                    market_cli.load_context(str(denied))
                with self.assertRaises(market_cli.CliError):
                    market_cli.load_context(str(denied_operational_data))
            finally:
                market_cli.REPOSITORY_ROOT = original_repository
                market_cli.MARKET_RUNTIME_ROOT = original_runtime

    def test_invalid_input_returns_json_and_exit_two(self) -> None:
        result = subprocess.run(
            [sys.executable, "-B", str(MODULE_PATH), "summary"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

        payload = json.loads(result.stdout)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(payload["error"]["code"], "invalid_input")

    def test_process_exit_code_follows_cli_protocol(self) -> None:
        environment = dict(os.environ)
        environment.pop("FINMIND_TOKEN", None)
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                str(MODULE_PATH),
                "data",
                "sync",
                "--product",
                "TX",
                "--start",
                "2026-01-01",
                "--end",
                "2026-01-31",
                "--format",
                "json",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=environment,
            check=False,
        )

        payload = json.loads(result.stdout)
        self.assertEqual(result.returncode, 3)
        self.assertEqual(payload["error"]["code"], "secret_unavailable")

    def test_shioaji_kbars_sync_rejects_more_than_thirty_days_before_login(self) -> None:
        environment = dict(os.environ)
        environment.pop("SHIOAJI_API_KEY", None)
        environment.pop("SHIOAJI_SECRET_KEY", None)
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                str(MODULE_PATH),
                "data",
                "sync",
                "--source",
                "shioaji",
                "--dataset",
                "futures-kbars",
                "--product",
                "TX",
                "--start",
                "2026-01-01",
                "--end",
                "2026-02-01",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=environment,
            check=False,
        )

        payload = json.loads(result.stdout)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(payload["error"]["code"], "shioaji_kbars_range_too_large")

    def test_shioaji_kbars_sync_dry_run_accepts_tmf_continuous_contracts(self) -> None:
        environment = dict(os.environ)
        environment.pop("SHIOAJI_API_KEY", None)
        environment.pop("SHIOAJI_SECRET_KEY", None)
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                str(MODULE_PATH),
                "data",
                "sync",
                "--source",
                "shioaji",
                "--dataset",
                "futures-kbars",
                "--product",
                "TMF",
                "--start",
                "2026-01-01",
                "--end",
                "2026-01-30",
                "--dry-run",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=environment,
            check=False,
        )

        payload = json.loads(result.stdout)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(payload["data"]["product"], "TMF")
        self.assertEqual(payload["data"]["contracts"], ["TMFR1", "TMFR2"])
        self.assertTrue(payload["data"]["read_only"])
        self.assertFalse(payload["data"]["account_queries"])
        self.assertEqual(payload["data"]["order_effect"], "none")

    def test_health_never_returns_secret(self) -> None:
        args = type("Args", (), {"context": None})()
        with patch.dict(os.environ, {"FINMIND_TOKEN": "super-secret-token"}, clear=False):
            envelope, exit_code = market_cli.command_health(args)

        rendered = json.dumps(envelope, ensure_ascii=False)
        self.assertEqual(exit_code, 0)
        self.assertIn("可用", rendered)
        self.assertNotIn("super-secret-token", rendered)
        self.assertEqual(
            envelope["data"]["capabilities"]["historical_futures_kbars"],
            ["TX", "TMF"],
        )
        self.assertEqual(
            envelope["data"]["capabilities"]["historical_global_daily"],
            ["US-RISK"],
        )
        self.assertEqual(
            envelope["data"]["capabilities"]["historical_institutional_derivatives"],
            ["TX-INSTITUTIONAL", "TX-DEALER-HEDGING"],
        )
        self.assertEqual(
            envelope["data"]["capabilities"]["historical_twse_market_breadth"],
            ["TWSE-BREADTH"],
        )
        self.assertEqual(
            envelope["data"]["capabilities"]["historical_finmind_all_stock_daily"],
            ["TAIWAN-STOCK-DAILY-ALL"],
        )
        self.assertEqual(
            envelope["data"]["capabilities"]["historical_finmind_four_digit_breadth"],
            ["TAIWAN-FOUR-DIGIT-BREADTH"],
        )
        self.assertEqual(
            envelope["data"]["capabilities"]["historical_finmind_foreign_buy_breadth"],
            ["TAIWAN-FOREIGN-BUY-BREADTH"],
        )
        self.assertEqual(
            envelope["data"]["capabilities"]["historical_finmind_foreign_trust_agreement_breadth"],
            ["TAIWAN-FOREIGN-TRUST-AGREEMENT-BREADTH"],
        )
        self.assertEqual(
            envelope["data"]["capabilities"]["historical_finmind_foreign_trust_disagreement_breadth"],
            ["TAIWAN-FOREIGN-TRUST-DISAGREEMENT-BREADTH"],
        )
        self.assertEqual(
            envelope["data"]["capabilities"]["historical_finmind_foreign_trust_agreement_close_value"],
            ["TAIWAN-FOREIGN-TRUST-AGREEMENT-CLOSE-VALUE"],
        )

    def test_finmind_entitlement_reports_sponsor_without_secret(self) -> None:
        args = SimpleNamespace(context=None)
        with (
            patch.dict(
                os.environ,
                {"FINMIND_TOKEN": "super-secret-token"},
                clear=False,
            ),
            patch.object(
                market_cli,
                "request_finmind_entitlement",
                return_value={"user_count": 14, "api_request_limit": 6000},
            ),
        ):
            envelope, exit_code = market_cli.command_finmind_entitlement(args)

        rendered = json.dumps(envelope, ensure_ascii=False)
        self.assertEqual(exit_code, 0)
        self.assertEqual(envelope["data"]["membership_level"], "sponsor")
        self.assertEqual(envelope["data"]["api_request_limit_per_hour"], 6000)
        self.assertEqual(envelope["data"]["api_requests_used"], 14)
        self.assertTrue(envelope["data"]["read_only"])
        self.assertEqual(envelope["data"]["paper_effect"], "none")
        self.assertEqual(envelope["data"]["live_effect"], "none")
        self.assertNotIn("super-secret-token", rendered)

    def test_finmind_entitlement_cli_requires_configured_secret(self) -> None:
        environment = dict(os.environ)
        environment.pop("FINMIND_TOKEN", None)
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                str(MODULE_PATH),
                "entitlement",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=environment,
            check=False,
        )

        payload = json.loads(result.stdout)
        self.assertEqual(result.returncode, 3)
        self.assertEqual(payload["command"], "entitlement")
        self.assertEqual(payload["error"]["code"], "secret_unavailable")

    def test_front_series_selects_highest_volume_contract(self) -> None:
        rows = list(SAMPLE_ROWS)
        rows.append(
            {
                **SAMPLE_ROWS[-1],
                "contract_date": "202608",
                "volume": 99999,
                "close": 23000,
            }
        )

        series = market_cli.build_front_series(rows, "day")

        self.assertEqual(series[-1]["contract_date"], "202608")
        self.assertEqual(series[-1]["close"], 23000)

    def test_supported_indicators_do_not_decide_regime(self) -> None:
        series = market_cli.build_front_series(SAMPLE_ROWS, "day")
        values, warnings = market_cli.calculate_indicators(
            series,
            ["sma20", "return1", "volatility20", "atr14"],
        )

        self.assertFalse(warnings)
        self.assertIsNotNone(values["sma20"])
        self.assertNotIn("regime", values)

    def test_curve_selects_adjacent_outright_contracts_and_excludes_spreads(self) -> None:
        rows = [
            {
                **SAMPLE_ROWS[0],
                "date": "2026-06-15",
                "contract_date": "202606",
                "settlement_price": 22000,
                "close": 21990,
                "volume": 5000,
                "open_interest": 20000,
            },
            {
                **SAMPLE_ROWS[0],
                "date": "2026-06-15",
                "contract_date": "202607",
                "settlement_price": 22110,
                "close": 22100,
                "volume": 600,
                "open_interest": 4000,
            },
            {
                **SAMPLE_ROWS[0],
                "date": "2026-06-15",
                "contract_date": "202606/202607",
                "settlement_price": 110,
                "close": 110,
                "volume": 10000,
            },
            {
                **SAMPLE_ROWS[0],
                "date": "2026-06-15",
                "contract_date": "202608",
                "settlement_price": 22200,
                "close": 22190,
                "volume": 0,
            },
        ]

        observation = market_cli.build_curve_observation(
            rows,
            "2026-06-15",
            "day",
        )

        self.assertTrue(observation["complete"])
        self.assertEqual(observation["near_contract"]["contract_date"], "202606")
        self.assertEqual(observation["next_contract"]["contract_date"], "202607")
        self.assertEqual(observation["near_contract"]["price_field"], "settlement_price")
        self.assertEqual(observation["spread_points"], 110)
        self.assertAlmostEqual(observation["monthly_slope"], 22110 / 22000 - 1)
        self.assertEqual(observation["excluded_rows"]["spread_or_invalid_contract"], 1)
        self.assertEqual(observation["excluded_rows"]["non_positive_volume"], 1)

    def test_curve_rejects_non_adjacent_contract_months(self) -> None:
        rows = [
            {
                **SAMPLE_ROWS[0],
                "date": "2026-06-15",
                "contract_date": contract,
                "settlement_price": price,
                "volume": 100,
            }
            for contract, price in (("202606", 22000), ("202608", 22200))
        ]

        observation = market_cli.build_curve_observation(
            rows,
            "2026-06-15",
            "day",
        )

        self.assertFalse(observation["complete"])
        self.assertEqual(observation["incomplete_reason"], "non_adjacent_contract_months")
        self.assertIsNone(observation["monthly_slope"])

    def test_curve_history_summarizes_coverage_without_strategy_decision(self) -> None:
        rows = []
        for day, near_price, next_price in (
            (15, 22000, 22100),
            (16, 22100, 22050),
            (17, 22200, 22300),
        ):
            for contract, price, volume in (
                ("202606", near_price, 5000),
                ("202607", next_price, 500),
            ):
                rows.append(
                    {
                        **SAMPLE_ROWS[0],
                        "date": f"2026-06-{day:02d}",
                        "contract_date": contract,
                        "settlement_price": price,
                        "close": price,
                        "volume": volume,
                        "open_interest": 1000,
                    }
                )
        args = SimpleNamespace(
            context=None,
            product="TX",
            session="day",
            start="2026-06-15",
            end="2026-06-17",
        )

        with patch.object(market_cli, "load_rows", return_value=(rows, [])):
            envelope, exit_code = market_cli.command_curve_history(args)

        self.assertEqual(exit_code, 0)
        self.assertEqual(envelope["data"]["complete_curve_days"], 3)
        self.assertEqual(envelope["data"]["coverage_ratio"], 1)
        self.assertIn("p30", envelope["data"]["monthly_slope_distribution"])
        self.assertNotIn("signal", json.dumps(envelope, ensure_ascii=False).lower())
        self.assertNotIn("long", json.dumps(envelope, ensure_ascii=False).lower())
        self.assertNotIn("short", json.dumps(envelope, ensure_ascii=False).lower())

    def test_contract_calendar_uses_third_wednesday_and_trading_day_distance(self):
        rows = [
            {
                "date": trading_day,
                "trading_session": "position",
            }
            for trading_day in (
                "2012-02-13",
                "2012-02-14",
                "2012-02-15",
                "2012-02-16",
            )
        ]
        args = SimpleNamespace(
            context=None,
            product="TX",
            contract="201202",
            as_of="2012-02-14",
        )

        with patch.object(market_cli, "load_rows", return_value=(rows, [])):
            envelope, exit_code = market_cli.command_contract_calendar(args)

        self.assertEqual(exit_code, 0)
        self.assertEqual(
            envelope["data"]["nominal_last_trading_day"],
            "2012-02-15",
        )
        self.assertEqual(
            envelope["data"]["verified_last_trading_day"],
            "2012-02-15",
        )
        self.assertEqual(
            envelope["data"]["trading_days_to_last_trading_day"],
            1,
        )
        self.assertIsNone(envelope["data"]["strategy_decision"])

    def test_contract_calendar_holiday_adjusts_to_next_local_trading_day(self):
        rows = [
            {
                "date": trading_day,
                "trading_session": "position",
            }
            for trading_day in (
                "2012-02-14",
                "2012-02-16",
                "2012-02-17",
            )
        ]
        args = SimpleNamespace(
            context=None,
            product="TX",
            contract="201202",
            as_of="2012-02-14",
        )

        with patch.object(market_cli, "load_rows", return_value=(rows, [])):
            envelope, exit_code = market_cli.command_contract_calendar(args)

        self.assertEqual(exit_code, 0)
        self.assertEqual(
            envelope["data"]["verified_last_trading_day"],
            "2012-02-16",
        )
        self.assertEqual(
            envelope["data"]["adjustment_status"],
            "adjusted_to_next_local_trading_day",
        )
        self.assertEqual(
            envelope["data"]["trading_days_to_last_trading_day"],
            1,
        )

    def test_tmf_contract_calendar_uses_versioned_product_spec(self):
        rows = [
            {
                "date": trading_day,
                "trading_session": "position",
            }
            for trading_day in (
                "2026-08-17",
                "2026-08-18",
                "2026-08-19",
                "2026-08-20",
            )
        ]
        args = SimpleNamespace(
            context=None,
            product="TMF",
            contract="202608",
            as_of="2026-08-18",
        )

        with patch.object(market_cli, "load_rows", return_value=(rows, [])):
            envelope, exit_code = market_cli.command_contract_calendar(args)

        self.assertEqual(exit_code, 0)
        self.assertEqual(envelope["data"]["product"], "TMF")
        self.assertEqual(
            envelope["data"]["product_spec_id"],
            "taifex-tmf-monthly-contract",
        )
        self.assertEqual(
            envelope["data"]["verified_last_trading_day"],
            "2026-08-19",
        )
        self.assertEqual(
            envelope["data"]["trading_days_to_last_trading_day"],
            1,
        )

    def test_regime_evidence_indicators_are_available_without_deciding_regime(self) -> None:
        start = date(2024, 1, 1)
        series = [
            {
                "date": (start + timedelta(days=index)).isoformat(),
                "contract_date": "202601",
                "close": 20000 + index * 3 + (index % 11) * 7,
                "high": 20030 + index * 3 + (index % 11) * 7,
                "low": 19970 + index * 3 + (index % 11) * 7,
            }
            for index in range(420)
        ]
        values, warnings = market_cli.calculate_indicators(
            series,
            [
                "sma120",
                "return60",
                "volatility20",
                "volatility20_p30_252",
                "volatility20_p70_252",
            ],
        )
        self.assertFalse(warnings)
        self.assertTrue(all(value is not None for value in values.values()))
        self.assertLess(
            values["volatility20_p30_252"],
            values["volatility20_p70_252"],
        )
        self.assertNotIn("regime", values)

    def test_volatility_reference_percentiles_exclude_current_day(self) -> None:
        start = date(2024, 1, 1)
        series = [
            {
                "date": (start + timedelta(days=index)).isoformat(),
                "contract_date": "202601",
                "close": 20000 + index * 2 + (index % 13) * 9,
                "high": 20040 + index * 2 + (index % 13) * 9,
                "low": 19960 + index * 2 + (index % 13) * 9,
            }
            for index in range(420)
        ]
        requested = ["volatility20_p30_252", "volatility20_p70_252"]
        original, _ = market_cli.calculate_indicators(series, requested)
        changed = [dict(row) for row in series]
        changed[-1]["close"] *= 2
        changed[-1]["high"] *= 2
        changed[-1]["low"] *= 2
        recalculated, _ = market_cli.calculate_indicators(changed, requested)
        self.assertEqual(original, recalculated)

    def test_sync_dry_run_does_not_write_or_require_token(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            args = type(
                "Args",
                (),
                {
                    "context": None,
                    "source": "finmind",
                    "dataset": "futures-daily",
                    "product": "TX",
                    "start": "2026-01-01",
                    "end": "2026-01-31",
                    "dry_run": True,
                },
            )()
            try:
                with patch.dict(os.environ, {}, clear=True):
                    envelope, exit_code = market_cli.command_data_sync(args)
                self.assertEqual(exit_code, 0)
                self.assertTrue(envelope["data"]["dry_run"])
                self.assertEqual(list(Path(temp_dir).rglob("*")), [])
            finally:
                market_cli.DATA_ROOT = original_root

    def test_shioaji_kbars_sync_dry_run_is_read_only_and_writes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            args = SimpleNamespace(
                context=None,
                source="shioaji",
                dataset="futures-kbars",
                product="TX",
                start="2026-01-01",
                end="2026-01-30",
                dry_run=True,
            )
            try:
                with patch.dict(os.environ, {}, clear=True):
                    envelope, exit_code = market_cli.command_data_sync(args)
                self.assertEqual(exit_code, 0)
                self.assertTrue(envelope["data"]["dry_run"])
                self.assertEqual(envelope["data"]["source"], "shioaji")
                self.assertEqual(envelope["data"]["dataset"], "FuturesKbars1m")
                self.assertEqual(envelope["data"]["contracts"], ["TXFR1", "TXFR2"])
                self.assertTrue(envelope["data"]["read_only"])
                self.assertFalse(envelope["data"]["account_queries"])
                self.assertEqual(envelope["data"]["order_effect"], "none")
                self.assertEqual(list(Path(temp_dir).rglob("*")), [])
            finally:
                market_cli.DATA_ROOT = original_root

    def test_shioaji_kbars_sync_requires_secrets_before_writing(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            args = SimpleNamespace(
                context=None,
                source="shioaji",
                dataset="futures-kbars",
                product="TX",
                start="2026-01-01",
                end="2026-01-30",
                dry_run=False,
            )
            try:
                with patch.dict(os.environ, {}, clear=True):
                    with self.assertRaises(market_cli.CliError) as raised:
                        market_cli.command_data_sync(args)
                self.assertEqual(raised.exception.exit_code, 3)
                self.assertEqual(raised.exception.error_code, "secret_unavailable")
                self.assertEqual(list(Path(temp_dir).rglob("*")), [])
            finally:
                market_cli.DATA_ROOT = original_root

    def test_shioaji_kbars_sync_resolves_tx_from_legacy_txf_group(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            trading_date = date(2026, 1, 5)
            txfr1 = SimpleNamespace(code="TXFR1")
            txfr2 = SimpleNamespace(code="TXFR2")
            api = SimpleNamespace(
                Contracts=SimpleNamespace(
                    Futures=SimpleNamespace(
                        TXF=SimpleNamespace(TXFR1=txfr1, TXFR2=txfr2)
                    )
                ),
                kbars=lambda contract, **_: complete_day_kbars(
                    trading_date,
                    close_offset=0 if contract.code == "TXFR1" else 100,
                ),
            )

            @contextlib.contextmanager
            def session():
                yield api, "1.2.8"

            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with patch.object(
                    market_cli,
                    "realtime_market_session",
                    side_effect=session,
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="shioaji",
                            dataset="futures-kbars",
                            product="TX",
                            start=trading_date.isoformat(),
                            end=trading_date.isoformat(),
                            dry_run=False,
                        )
                    )

                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["record_count"], 600)
                self.assertEqual(envelope["data"]["contracts"], ["TXFR1", "TXFR2"])
                self.assertTrue(envelope["data"]["read_only"])
                self.assertFalse(envelope["data"]["account_queries"])
                self.assertEqual(envelope["data"]["order_effect"], "none")
                self.assertTrue(envelope["data"]["immutable_snapshot"])

                artifact = Path(envelope["data"]["artifact"])
                manifest_path = Path(envelope["data"]["manifest"])
                index_path = Path(envelope["data"]["snapshot_index"])
                self.assertTrue(artifact.is_file())
                self.assertTrue(manifest_path.is_file())
                self.assertTrue(index_path.is_file())
                rows = [
                    json.loads(line)
                    for line in artifact.read_text(encoding="utf-8").splitlines()
                ]
                self.assertEqual(rows[0]["contract"], "TXFR1")
                self.assertEqual(rows[0]["session"], "day")
                self.assertEqual(rows[0]["trading_date"], "2026-01-05")
                self.assertEqual(rows[-1]["contract"], "TXFR2")
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                self.assertEqual(manifest["source"], "shioaji")
                self.assertEqual(manifest["dataset"], "FuturesKbars1m")
                self.assertEqual(manifest["record_count"], 600)
                self.assertTrue(manifest["immutable"])
                self.assertTrue(manifest["read_only"])
                self.assertFalse(manifest["account_queries"])
                self.assertEqual(manifest["order_effect"], "none")
                index = json.loads(index_path.read_text(encoding="utf-8"))
                self.assertEqual(index["source"], "shioaji")
                self.assertEqual(index["dataset"], "FuturesKbars1m")
                self.assertEqual(len(index["snapshots"]), 1)
            finally:
                market_cli.DATA_ROOT = original_root

    def test_shioaji_kbars_sync_accepts_complete_trading_days_and_skips_weekend(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            friday = date(2026, 1, 2)
            monday = date(2026, 1, 5)
            txfr1 = SimpleNamespace(code="TXFR1")
            txfr2 = SimpleNamespace(code="TXFR2")
            api = SimpleNamespace(
                Contracts=SimpleNamespace(
                    Futures=SimpleNamespace(
                        TX=SimpleNamespace(TXFR1=txfr1, TXFR2=txfr2)
                    )
                ),
                kbars=lambda contract, **_: combined_kbars(
                    complete_day_kbars(
                        friday,
                        close_offset=0 if contract.code == "TXFR1" else 100,
                    ),
                    complete_day_kbars(
                        monday,
                        close_offset=10 if contract.code == "TXFR1" else 110,
                    ),
                ),
            )

            @contextlib.contextmanager
            def session():
                yield api, "1.2.8"

            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with patch.object(
                    market_cli,
                    "realtime_market_session",
                    side_effect=session,
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="shioaji",
                            dataset="futures-kbars",
                            product="TX",
                            start="2026-01-02",
                            end="2026-01-05",
                            dry_run=False,
                        )
                    )

                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["record_count"], 1200)
                self.assertEqual(envelope["data"]["data_start"], "2026-01-02")
                self.assertEqual(envelope["data"]["data_end"], "2026-01-05")
                rows = [
                    json.loads(line)
                    for line in Path(envelope["data"]["artifact"])
                    .read_text(encoding="utf-8")
                    .splitlines()
                ]
                self.assertEqual(
                    sorted({row["trading_date"] for row in rows}),
                    ["2026-01-02", "2026-01-05"],
                )
            finally:
                market_cli.DATA_ROOT = original_root

    def test_shioaji_kbars_sync_rejects_incomplete_day_without_writing(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            trading_date = date(2026, 1, 5)
            txfr1 = SimpleNamespace(code="TXFR1")
            txfr2 = SimpleNamespace(code="TXFR2")
            incomplete = complete_day_kbars(trading_date)
            incomplete = {field: values[:-1] for field, values in incomplete.items()}
            api = SimpleNamespace(
                Contracts=SimpleNamespace(
                    Futures=SimpleNamespace(
                        TX=SimpleNamespace(TXFR1=txfr1, TXFR2=txfr2)
                    )
                ),
                kbars=lambda contract, **_: (
                    incomplete
                    if contract.code == "TXFR1"
                    else complete_day_kbars(trading_date, close_offset=100)
                ),
            )

            @contextlib.contextmanager
            def session():
                yield api, "1.2.8"

            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with patch.object(
                    market_cli,
                    "realtime_market_session",
                    side_effect=session,
                ):
                    with self.assertRaises(market_cli.CliError) as raised:
                        market_cli.command_data_sync(
                            SimpleNamespace(
                                context=None,
                                source="shioaji",
                                dataset="futures-kbars",
                                product="TX",
                                start=trading_date.isoformat(),
                                end=trading_date.isoformat(),
                                dry_run=False,
                            )
                        )
                self.assertEqual(
                    raised.exception.error_code,
                    "historical_day_session_incomplete",
                )
                self.assertEqual(raised.exception.details["contract"], "TXFR1")
                coverage = raised.exception.details["session_coverage"][
                    trading_date.isoformat()
                ]
                self.assertEqual(coverage["first_at"], "2026-01-05T08:46:00+08:00")
                self.assertEqual(coverage["last_at"], "2026-01-05T13:44:00+08:00")
                self.assertEqual(list(Path(temp_dir).rglob("*")), [])
            finally:
                market_cli.DATA_ROOT = original_root

    def test_shioaji_kbars_sync_excludes_incomplete_txfr1_date_from_multi_day_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            friday = date(2026, 1, 2)
            monday = date(2026, 1, 5)
            txfr1 = SimpleNamespace(code="TXFR1")
            txfr2 = SimpleNamespace(code="TXFR2")
            incomplete_monday = complete_day_kbars(monday, close_offset=10)
            incomplete_monday = {
                field: values[:-1]
                for field, values in incomplete_monday.items()
            }
            r1 = combined_kbars(
                complete_day_kbars(friday),
                incomplete_monday,
            )
            r2 = combined_kbars(
                complete_day_kbars(friday, close_offset=100),
                complete_day_kbars(monday, close_offset=110),
            )
            api = SimpleNamespace(
                Contracts=SimpleNamespace(
                    Futures=SimpleNamespace(
                        TX=SimpleNamespace(TXFR1=txfr1, TXFR2=txfr2)
                    )
                ),
                kbars=lambda contract, **_: r1 if contract.code == "TXFR1" else r2,
            )

            @contextlib.contextmanager
            def session():
                yield api, "1.7.2"

            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with patch.object(
                    market_cli,
                    "realtime_market_session",
                    side_effect=session,
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="shioaji",
                            dataset="futures-kbars",
                            product="TX",
                            start=friday.isoformat(),
                            end=monday.isoformat(),
                            dry_run=False,
                        )
                    )

                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["record_count"], 600)
                self.assertEqual(envelope["data"]["data_start"], friday.isoformat())
                self.assertEqual(envelope["data"]["data_end"], friday.isoformat())
                self.assertEqual(
                    envelope["data"]["excluded_signal_dates"],
                    {
                        monday.isoformat(): {
                            "reason": "incomplete_txfr1_day",
                            "expected_bar_count": 300,
                            "observed_bar_count": 299,
                        }
                    },
                )
                rows = [
                    json.loads(line)
                    for line in Path(envelope["data"]["artifact"])
                    .read_text(encoding="utf-8")
                    .splitlines()
                ]
                self.assertEqual(
                    {row["trading_date"] for row in rows},
                    {friday.isoformat()},
                )
            finally:
                market_cli.DATA_ROOT = original_root

    def test_shioaji_kbars_sync_excludes_duplicate_date_from_multi_day_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            friday = date(2026, 1, 2)
            monday = date(2026, 1, 5)
            txfr1 = SimpleNamespace(code="TXFR1")
            txfr2 = SimpleNamespace(code="TXFR2")
            duplicate_monday = complete_day_kbars(monday, close_offset=10)
            duplicate_monday = {
                field: values + [values[0]]
                for field, values in duplicate_monday.items()
            }
            duplicate_monday["Close"][-1] = float(duplicate_monday["Close"][-1]) + 1
            r1 = combined_kbars(
                complete_day_kbars(friday),
                duplicate_monday,
            )
            r2 = combined_kbars(
                complete_day_kbars(friday, close_offset=100),
                complete_day_kbars(monday, close_offset=110),
            )
            api = SimpleNamespace(
                Contracts=SimpleNamespace(
                    Futures=SimpleNamespace(
                        TX=SimpleNamespace(TXFR1=txfr1, TXFR2=txfr2)
                    )
                ),
                kbars=lambda contract, **_: r1 if contract.code == "TXFR1" else r2,
            )

            @contextlib.contextmanager
            def session():
                yield api, "1.7.2"

            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with patch.object(
                    market_cli,
                    "realtime_market_session",
                    side_effect=session,
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="shioaji",
                            dataset="futures-kbars",
                            product="TX",
                            start=friday.isoformat(),
                            end=monday.isoformat(),
                            dry_run=False,
                        )
                    )

                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["record_count"], 600)
                self.assertEqual(
                    envelope["data"]["excluded_signal_dates"],
                    {
                        monday.isoformat(): {
                            "reason": "duplicate_txfr1_timestamp",
                            "expected_bar_count": 300,
                            "observed_bar_count": 300,
                        }
                    },
                )
                rows = [
                    json.loads(line)
                    for line in Path(envelope["data"]["artifact"])
                    .read_text(encoding="utf-8")
                    .splitlines()
                ]
                self.assertEqual(
                    {row["trading_date"] for row in rows},
                    {friday.isoformat()},
                )
            finally:
                market_cli.DATA_ROOT = original_root

    def test_shioaji_kbars_sync_excludes_duplicate_txfr2_date_without_blocking_txfr1(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            friday = date(2026, 1, 2)
            monday = date(2026, 1, 5)
            txfr1 = SimpleNamespace(code="TXFR1")
            txfr2 = SimpleNamespace(code="TXFR2")
            duplicated_r2_monday = complete_day_kbars(monday, close_offset=110)
            duplicated_r2_monday = {
                field: values + [values[0]]
                for field, values in duplicated_r2_monday.items()
            }
            duplicated_r2_monday["Close"][-1] = (
                float(duplicated_r2_monday["Close"][-1]) + 1
            )
            r1 = combined_kbars(
                complete_day_kbars(friday),
                complete_day_kbars(monday, close_offset=10),
            )
            r2 = combined_kbars(
                complete_day_kbars(friday, close_offset=100),
                duplicated_r2_monday,
            )
            api = SimpleNamespace(
                Contracts=SimpleNamespace(
                    Futures=SimpleNamespace(
                        TX=SimpleNamespace(TXFR1=txfr1, TXFR2=txfr2)
                    )
                ),
                kbars=lambda contract, **_: r1 if contract.code == "TXFR1" else r2,
            )

            @contextlib.contextmanager
            def session():
                yield api, "1.7.2"

            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with patch.object(
                    market_cli,
                    "realtime_market_session",
                    side_effect=session,
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="shioaji",
                            dataset="futures-kbars",
                            product="TX",
                            start=friday.isoformat(),
                            end=monday.isoformat(),
                            dry_run=False,
                        )
                    )

                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["record_count"], 900)
                self.assertEqual(
                    set(envelope["data"]["contract_coverage"]["TXFR1"]["dates"]),
                    {friday.isoformat(), monday.isoformat()},
                )
                self.assertEqual(
                    set(envelope["data"]["contract_coverage"]["TXFR2"]["dates"]),
                    {friday.isoformat(), monday.isoformat()},
                )
                self.assertEqual(
                    envelope["data"]["contract_coverage"]["TXFR2"]["dates"][
                        monday.isoformat()
                    ]["status"],
                    "no_trades",
                )
                rows = [
                    json.loads(line)
                    for line in Path(envelope["data"]["artifact"])
                    .read_text(encoding="utf-8")
                    .splitlines()
                ]
                self.assertEqual(
                    {
                        (row["contract"], row["trading_date"])
                        for row in rows
                        if row["contract"] == "TXFR2"
                    },
                    {("TXFR2", friday.isoformat())},
                )
            finally:
                market_cli.DATA_ROOT = original_root

    def test_shioaji_kbars_sync_keeps_sparse_txfr2_out_of_signal_scope(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            trading_date = date(2026, 1, 5)
            txfr1 = SimpleNamespace(code="TXFR1")
            txfr2 = SimpleNamespace(code="TXFR2")
            complete_r2 = complete_day_kbars(trading_date, close_offset=100)
            sparse_r2 = {
                field: values[::2] for field, values in complete_r2.items()
            }
            alternate_unix_rows = {
                field: (
                    [
                        int(value) - 8 * 60 * 60 * 1_000_000_000
                        for value in values[:10]
                    ]
                    if field == "ts"
                    else values[:10]
                )
                for field, values in complete_r2.items()
            }
            mixed_sparse_r2 = combined_kbars(sparse_r2, alternate_unix_rows)
            api = SimpleNamespace(
                Contracts=SimpleNamespace(
                    Futures=SimpleNamespace(
                        TX=SimpleNamespace(TXFR1=txfr1, TXFR2=txfr2)
                    )
                ),
                kbars=lambda contract, **_: (
                    complete_day_kbars(trading_date)
                    if contract.code == "TXFR1"
                    else mixed_sparse_r2
                ),
            )

            @contextlib.contextmanager
            def session():
                yield api, "1.7.2"

            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with patch.object(
                    market_cli,
                    "realtime_market_session",
                    side_effect=session,
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="shioaji",
                            dataset="futures-kbars",
                            product="TX",
                            start=trading_date.isoformat(),
                            end=trading_date.isoformat(),
                            dry_run=False,
                        )
                    )

                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["record_count"], 450)
                coverage = envelope["data"]["contract_coverage"]
                self.assertEqual(coverage["TXFR1"]["role"], "signal_source")
                self.assertEqual(
                    coverage["TXFR1"]["dates"][trading_date.isoformat()]["status"],
                    "complete",
                )
                self.assertEqual(
                    coverage["TXFR2"]["role"],
                    "roll_observation_only",
                )
                self.assertEqual(
                    coverage["TXFR2"]["dates"][trading_date.isoformat()][
                        "observed_bar_count"
                    ],
                    150,
                )
                self.assertEqual(
                    coverage["TXFR2"]["dates"][trading_date.isoformat()][
                        "missing_bar_count"
                    ],
                    150,
                )
                rows = [
                    json.loads(line)
                    for line in Path(envelope["data"]["artifact"])
                    .read_text(encoding="utf-8")
                    .splitlines()
                ]
                self.assertTrue(
                    all(
                        row["signal_eligible"]
                        for row in rows
                        if row["contract"] == "TXFR1"
                    )
                )
                self.assertTrue(
                    all(
                        not row["signal_eligible"]
                        for row in rows
                        if row["contract"] == "TXFR2"
                    )
                )
            finally:
                market_cli.DATA_ROOT = original_root

    def test_shioaji_kbars_sync_keeps_complete_txfr1_when_txfr2_request_fails(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            trading_date = date(2026, 1, 5)
            txfr1 = SimpleNamespace(code="TXFR1")
            txfr2 = SimpleNamespace(code="TXFR2")

            def kbars(contract, **_):
                if contract.code == "TXFR2":
                    raise RuntimeError("provider detail must not escape")
                return complete_day_kbars(trading_date)

            api = SimpleNamespace(
                Contracts=SimpleNamespace(
                    Futures=SimpleNamespace(
                        TX=SimpleNamespace(TXFR1=txfr1, TXFR2=txfr2)
                    )
                ),
                kbars=kbars,
            )

            @contextlib.contextmanager
            def session():
                yield api, "1.7.2"

            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with patch.object(
                    market_cli,
                    "realtime_market_session",
                    side_effect=session,
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="shioaji",
                            dataset="futures-kbars",
                            product="TX",
                            start=trading_date.isoformat(),
                            end=trading_date.isoformat(),
                            dry_run=False,
                        )
                    )

                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["record_count"], 300)
                txfr2_coverage = envelope["data"]["contract_coverage"]["TXFR2"]
                self.assertEqual(txfr2_coverage["role"], "roll_observation_only")
                self.assertEqual(txfr2_coverage["request_status"], "failed")
                self.assertEqual(
                    txfr2_coverage["dates"][trading_date.isoformat()]["status"],
                    "request_failed",
                )
                self.assertNotIn(
                    "provider detail must not escape",
                    json.dumps(envelope, ensure_ascii=False),
                )
            finally:
                market_cli.DATA_ROOT = original_root

    def test_shioaji_kbars_sync_keeps_complete_txfr1_when_txfr2_has_no_trades(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            trading_date = date(2026, 1, 5)
            txfr1 = SimpleNamespace(code="TXFR1")
            txfr2 = SimpleNamespace(code="TXFR2")
            empty_kbars = {
                field: []
                for field in ("ts", "Open", "High", "Low", "Close", "Volume", "Amount")
            }

            api = SimpleNamespace(
                Contracts=SimpleNamespace(
                    Futures=SimpleNamespace(
                        TX=SimpleNamespace(TXFR1=txfr1, TXFR2=txfr2)
                    )
                ),
                kbars=lambda contract, **_: (
                    complete_day_kbars(trading_date)
                    if contract.code == "TXFR1"
                    else empty_kbars
                ),
            )

            @contextlib.contextmanager
            def session():
                yield api, "1.7.2"

            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with patch.object(
                    market_cli,
                    "realtime_market_session",
                    side_effect=session,
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="shioaji",
                            dataset="futures-kbars",
                            product="TX",
                            start=trading_date.isoformat(),
                            end=trading_date.isoformat(),
                            dry_run=False,
                        )
                    )

                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["record_count"], 300)
                txfr2_date = envelope["data"]["contract_coverage"]["TXFR2"][
                    "dates"
                ][trading_date.isoformat()]
                self.assertEqual(txfr2_date["status"], "no_trades")
                self.assertEqual(txfr2_date["observed_bar_count"], 0)
            finally:
                market_cli.DATA_ROOT = original_root

    def test_shioaji_kbars_sync_rejects_invalid_index_without_leaving_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            trading_date = date(2026, 1, 5)
            target_root = (
                Path(temp_dir) / "shioaji" / "FuturesKbars1m" / "TX"
            )
            target_root.mkdir(parents=True)
            (target_root / "latest-index.json").write_text(
                "not-json",
                encoding="utf-8",
            )

            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with patch.object(
                    market_cli,
                    "realtime_market_session",
                    side_effect=AssertionError("invalid index must fail before login"),
                ):
                    with self.assertRaises(market_cli.CliError) as captured:
                        market_cli.command_data_sync(
                            SimpleNamespace(
                                context=None,
                                source="shioaji",
                                dataset="futures-kbars",
                                product="TX",
                                start=trading_date.isoformat(),
                                end=trading_date.isoformat(),
                                dry_run=False,
                            )
                        )

                self.assertEqual(captured.exception.error_code, "snapshot_index_invalid")
                self.assertEqual(
                    [path.name for path in target_root.iterdir()],
                    ["latest-index.json"],
                )
            finally:
                market_cli.DATA_ROOT = original_root

    def test_shioaji_session_does_not_hide_kbar_validation_error(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            trading_date = date(2026, 1, 5)
            txfr1 = SimpleNamespace(code="TXFR1")
            txfr2 = SimpleNamespace(code="TXFR2")
            incomplete = complete_day_kbars(trading_date)
            incomplete = {field: values[:-1] for field, values in incomplete.items()}
            api = SimpleNamespace(
                Contracts=SimpleNamespace(
                    Futures=SimpleNamespace(
                        TX=SimpleNamespace(TXFR1=txfr1, TXFR2=txfr2)
                    )
                ),
                login=lambda **_: None,
                logout=lambda: None,
                kbars=lambda *_args, **_kwargs: incomplete,
            )
            sdk = SimpleNamespace(
                __version__="1.2.8",
                Shioaji=lambda simulation: api,
            )
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(
                        os.environ,
                        {
                            "SHIOAJI_API_KEY": "test-key",
                            "SHIOAJI_SECRET_KEY": "test-secret",
                        },
                        clear=False,
                    ),
                    patch.object(
                        market_cli,
                        "quiet_import_shioaji",
                        return_value=sdk,
                    ),
                ):
                    with self.assertRaises(market_cli.CliError) as raised:
                        market_cli.command_data_sync(
                            SimpleNamespace(
                                context=None,
                                source="shioaji",
                                dataset="futures-kbars",
                                product="TX",
                                start=trading_date.isoformat(),
                                end=trading_date.isoformat(),
                                dry_run=False,
                            )
                        )
                self.assertEqual(
                    raised.exception.error_code,
                    "historical_day_session_incomplete",
                )
            finally:
                market_cli.DATA_ROOT = original_root

    def test_shioaji_kbars_sync_rejects_duplicate_timestamp_without_writing(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            trading_date = date(2026, 1, 5)
            txfr1 = SimpleNamespace(code="TXFR1")
            txfr2 = SimpleNamespace(code="TXFR2")
            duplicated = complete_day_kbars(trading_date)
            duplicated = {
                field: values + [values[0]] for field, values in duplicated.items()
            }
            duplicated["Close"][-1] = float(duplicated["Close"][-1]) + 1
            api = SimpleNamespace(
                Contracts=SimpleNamespace(
                    Futures=SimpleNamespace(
                        TX=SimpleNamespace(TXFR1=txfr1, TXFR2=txfr2)
                    )
                ),
                kbars=lambda contract, **_: (
                    duplicated
                    if contract.code == "TXFR1"
                    else complete_day_kbars(trading_date, close_offset=100)
                ),
            )

            @contextlib.contextmanager
            def session():
                yield api, "1.2.8"

            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with patch.object(
                    market_cli,
                    "realtime_market_session",
                    side_effect=session,
                ):
                    with self.assertRaises(market_cli.CliError) as raised:
                        market_cli.command_data_sync(
                            SimpleNamespace(
                                context=None,
                                source="shioaji",
                                dataset="futures-kbars",
                                product="TX",
                                start=trading_date.isoformat(),
                                end=trading_date.isoformat(),
                                dry_run=False,
                            )
                        )
                self.assertEqual(
                    raised.exception.error_code,
                    "historical_day_session_duplicate",
                )
                self.assertEqual(list(Path(temp_dir).rglob("*")), [])
            finally:
                market_cli.DATA_ROOT = original_root

    def test_shioaji_kbars_sync_coalesces_identical_provider_retry_row(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            trading_date = date(2026, 1, 5)
            txfr1 = SimpleNamespace(code="TXFR1")
            txfr2 = SimpleNamespace(code="TXFR2")
            duplicated = complete_day_kbars(trading_date)
            duplicated = {
                field: values + [values[0]] for field, values in duplicated.items()
            }
            api = SimpleNamespace(
                Contracts=SimpleNamespace(
                    Futures=SimpleNamespace(
                        TX=SimpleNamespace(TXFR1=txfr1, TXFR2=txfr2)
                    )
                ),
                kbars=lambda contract, **_: (
                    duplicated
                    if contract.code == "TXFR1"
                    else complete_day_kbars(trading_date, close_offset=100)
                ),
            )

            @contextlib.contextmanager
            def session():
                yield api, "1.7.2"

            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with patch.object(
                    market_cli,
                    "realtime_market_session",
                    side_effect=session,
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="shioaji",
                            dataset="futures-kbars",
                            product="TX",
                            start=trading_date.isoformat(),
                            end=trading_date.isoformat(),
                            dry_run=False,
                        )
                    )

                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["record_count"], 600)
                self.assertEqual(
                    envelope["data"]["contract_coverage"]["TXFR1"]["dates"][
                        trading_date.isoformat()
                    ]["observed_bar_count"],
                    300,
                )
            finally:
                market_cli.DATA_ROOT = original_root

    def test_sync_status_summary_and_indicators_vertical_slice(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            sync_args = SimpleNamespace(
                context=None,
                source="finmind",
                dataset="futures-daily",
                product="TX",
                start="2026-06-01",
                end="2026-06-30",
                dry_run=False,
            )
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "test-token"}, clear=False),
                    patch.object(
                        market_cli,
                        "request_finmind_futures_daily",
                        return_value=SAMPLE_ROWS,
                    ),
                ):
                    sync_envelope, sync_exit = market_cli.command_data_sync(sync_args)

                self.assertEqual(sync_exit, 0)
                self.assertNotIn(
                    "test-token",
                    json.dumps(sync_envelope, ensure_ascii=False),
                )
                self.assertTrue(Path(sync_envelope["data"]["artifact"]).is_file())

                status_envelope, status_exit = market_cli.command_data_status(
                    SimpleNamespace(context=None, product="TX")
                )
                self.assertEqual(status_exit, 0)
                self.assertEqual(status_envelope["data"]["record_count"], len(SAMPLE_ROWS))

                summary_envelope, summary_exit = market_cli.command_summary(
                    SimpleNamespace(context=None, product="TX", session="day")
                )
                self.assertEqual(summary_exit, 0)
                self.assertEqual(summary_envelope["data"]["front_contract"], "202607")

                indicator_envelope, indicator_exit = market_cli.command_indicators(
                    SimpleNamespace(
                        context=None,
                        product="TX",
                        session="day",
                        indicators="sma20,return1,volatility20,atr14",
                    )
                )
                self.assertEqual(indicator_exit, 0)
                self.assertEqual(indicator_envelope["data"]["observation_count"], 28)
            finally:
                market_cli.DATA_ROOT = original_root

    def test_taifex_closing_bid_ask_parser_accepts_only_complete_tx_day_rows(self) -> None:
        document = """
        <table><tr><th>契約</th><th>到期月份(週別)</th><th>最後最佳買價</th><th>最後最佳賣價</th></tr>
        <tr><td>TX</td><td>202609</td><td>45000</td><td>45002</td></tr>
        <tr><td>MTX</td><td>202609</td><td>45001</td><td>45003</td></tr></table>
        2026/8/25
        """
        rows = market_cli.parse_taifex_tx_closing_bid_ask(
            document, date(2026, 8, 25)
        )
        self.assertEqual(
            rows,
            [
                {
                    "date": "2026-08-25",
                    "futures_id": "TX",
                    "contract_date": "202609",
                    "trading_session": "position",
                    "best_bid": 45000.0,
                    "best_ask": 45002.0,
                    "observation_status": "complete",
                    "decision_usable_from": "next_trading_day_only",
                }
            ],
        )

    def test_taifex_closing_bid_ask_sync_is_read_only(self) -> None:
        document = """
        <table><tr><th>契約</th><th>到期月份(週別)</th><th>最後最佳買價</th><th>最後最佳賣價</th></tr>
        <tr><td>TX</td><td>202609</td><td>45000</td><td>45002</td></tr></table>
        2026/08/25
        """
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with patch.object(
                    market_cli,
                    "taiwan_research_request_dates",
                    return_value=[date(2026, 8, 25)],
                ), patch.object(
                    market_cli,
                    "request_taifex_daily_futures_report",
                    return_value=document,
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="taifex",
                            dataset="closing-bid-ask",
                            product="TAIFEX-TX-CLOSING-BID-ASK",
                            start="2026-08-25",
                            end="2026-08-25",
                            dry_run=False,
                        )
                    )
                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["row_count"], 1)
                self.assertTrue(envelope["data"]["research_only"])
                self.assertFalse(envelope["data"]["qualification_eligible"])
                self.assertEqual(envelope["data"]["order_effect"], "none")
                self.assertEqual(envelope["data"]["paper_effect"], "none")
            finally:
                market_cli.DATA_ROOT = original_root

    def test_taifex_closing_bid_ask_annual_zip_sync_is_read_only(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            archive_path = Path(temp_dir) / "2024_fut.zip"
            with zipfile.ZipFile(archive_path, "w") as archive:
                output = io.StringIO()
                writer = csv.writer(output)
                writer.writerow(["交易日期", "契約", "到期月份(週別)", "最後最佳買價", "最後最佳賣價", "交易時段"])
                writer.writerow(["2024/01/02", "TX", "202401", "17,500", "17,502", "一般"])
                writer.writerow(["2024/01/02", "TX", "202401/202402", "3", "5", "一般"])
                writer.writerow(["2024/01/02", "TX", "202402", "-", "-", "一般"])
                writer.writerow(["2024/01/02", "TX", "202401", "17,490", "17,495", "盤後交易時段"])
                writer.writerow(["2024/01/02", "MTX", "202401", "17,500", "17,502", "一般交易時段"])
                writer.writerow(["註：官方匯出附註"])
                archive.writestr("2024_fut.csv", output.getvalue().encode("cp950"))
            archive_sha = hashlib.sha256(archive_path.read_bytes()).hexdigest()
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir) / "market-data"
            try:
                envelope, exit_code = market_cli.command_data_sync(
                    SimpleNamespace(
                        context=None,
                        source="taifex",
                        dataset="closing-bid-ask",
                        product="TAIFEX-TX-CLOSING-BID-ASK",
                        start="2024-01-01",
                        end="2024-12-31",
                        archive=str(archive_path),
                        dry_run=False,
                    )
                )
                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["row_count"], 1)
                self.assertTrue(envelope["data"]["archive_import"])
                self.assertTrue(envelope["data"]["research_only"])
                self.assertFalse(envelope["data"]["qualification_eligible"])
                self.assertEqual(hashlib.sha256(archive_path.read_bytes()).hexdigest(), archive_sha)
                manifest = json.loads(Path(envelope["data"]["manifest"]).read_text(encoding="utf-8"))
                self.assertEqual(manifest["acquisition_method"], "owner_provided_official_annual_zip")
                self.assertEqual(manifest["archive_sha256"], archive_sha)
                self.assertEqual(manifest["excluded_missing_bid_ask_contracts"], 1)
            finally:
                market_cli.DATA_ROOT = original_root

    def test_official_us_risk_daily_sync_is_read_only_and_visible_through_status(self) -> None:
        rows = [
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
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with patch.object(
                    market_cli,
                    "request_official_us_risk_daily",
                    return_value=rows,
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="official-us-close",
                            dataset="global-daily",
                            product="US-RISK",
                            start="2026-07-30",
                            end="2026-07-31",
                            dry_run=False,
                        )
                    )

                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["dataset"], "GlobalDailyClose")
                self.assertEqual(envelope["data"]["record_count"], 2)
                self.assertTrue(envelope["data"]["read_only"])
                self.assertEqual(envelope["data"]["order_effect"], "none")
                self.assertEqual(envelope["data"]["paper_effect"], "none")
                self.assertEqual(envelope["data"]["live_effect"], "none")

                status, status_exit = market_cli.command_data_status(
                    SimpleNamespace(context=None, product="US-RISK")
                )
                self.assertEqual(status_exit, 0)
                self.assertEqual(status["data"]["record_count"], 2)
                self.assertEqual(status["data"]["sources"], ["official-us-close"])
            finally:
                market_cli.DATA_ROOT = original_root

    def test_foreign_derivatives_positioning_sync_is_read_only_and_visible_through_status(self) -> None:
        rows = [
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
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with patch.object(
                    market_cli,
                    "request_finmind_foreign_derivatives_positioning",
                    return_value=rows,
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="institutional-derivatives",
                            product="TX-INSTITUTIONAL",
                            start="2026-07-30",
                            end="2026-07-30",
                            dry_run=False,
                        )
                    )

                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["dataset"], "InstitutionalDerivatives")
                self.assertEqual(envelope["data"]["record_count"], 3)
                self.assertTrue(envelope["data"]["read_only"])
                self.assertEqual(envelope["data"]["order_effect"], "none")
                self.assertEqual(envelope["data"]["paper_effect"], "none")
                self.assertEqual(envelope["data"]["live_effect"], "none")

                status, status_exit = market_cli.command_data_status(
                    SimpleNamespace(context=None, product="TX-INSTITUTIONAL")
                )
                self.assertEqual(status_exit, 0)
                self.assertEqual(status["data"]["record_count"], 3)
                self.assertEqual(status["data"]["sources"], ["finmind"])
            finally:
                market_cli.DATA_ROOT = original_root

    def test_finmind_option_daily_sync_persists_only_valid_txo_day_rows(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            args = SimpleNamespace(
                context=None,
                source="finmind",
                dataset="option-daily",
                product="TXO-OPTION-DAILY",
                start="2024-01-02",
                end="2024-01-02",
                dry_run=False,
            )
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "test-token"}, clear=False),
                    patch.object(
                        market_cli,
                        "request_finmind_option_daily",
                        return_value=OPTION_SAMPLE_ROWS,
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(args)

                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["dataset"], "TaiwanOptionDaily")
                self.assertEqual(envelope["data"]["product"], "TXO-OPTION-DAILY")
                self.assertEqual(envelope["data"]["record_count"], 2)
                self.assertEqual(envelope["data"]["sessions"], ["position"])
                self.assertNotIn("test-token", json.dumps(envelope))
                self.assertEqual(envelope["data"]["storage_format"], "duckdb")
                self.assertTrue(Path(envelope["data"]["artifact"]).is_file())
            finally:
                market_cli.DATA_ROOT = original_root

    def test_finmind_option_daily_sync_uses_one_local_duckdb_and_status_deduplicates_rows(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            args = SimpleNamespace(
                context=None,
                source="finmind",
                dataset="option-daily",
                product="TXO-OPTION-DAILY",
                start="2024-01-02",
                end="2024-01-02",
                dry_run=False,
            )
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "test-token"}, clear=False),
                    patch.object(
                        market_cli,
                        "request_finmind_option_daily",
                        return_value=OPTION_SAMPLE_ROWS,
                    ),
                ):
                    first, first_exit = market_cli.command_data_sync(args)
                    second, second_exit = market_cli.command_data_sync(args)

                self.assertEqual((first_exit, second_exit), (0, 0))
                self.assertEqual(first["data"]["storage_format"], "duckdb")
                self.assertEqual(first["data"]["artifact"], second["data"]["artifact"])
                database_path = Path(first["data"]["artifact"])
                self.assertEqual(database_path.suffix, ".duckdb")
                self.assertTrue(database_path.is_file())
                self.assertEqual(list(Path(temp_dir).rglob("*.jsonl")), [])

                status, status_exit = market_cli.command_data_status(
                    SimpleNamespace(context=None, product="TXO-OPTION-DAILY")
                )
                self.assertEqual(status_exit, 0)
                self.assertEqual(status["data"]["storage_format"], "duckdb")
                self.assertEqual(status["data"]["batch_count"], 2)
                self.assertEqual(status["data"]["record_count"], 2)
                self.assertEqual(status["data"]["data_start"], "2024-01-02")
                self.assertEqual(status["data"]["data_end"], "2024-01-02")
            finally:
                market_cli.DATA_ROOT = original_root

    def test_finmind_option_daily_migrate_verifies_and_removes_legacy_layout(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                market_cli.persist_immutable_snapshot(
                    run_id="legacy-batch",
                    source="finmind",
                    dataset="TaiwanOptionDaily",
                    product="TXO-OPTION-DAILY",
                    start_date=date(2024, 1, 2),
                    end_date=date(2024, 1, 2),
                    rows=OPTION_SAMPLE_ROWS[:2],
                    evidence=[],
                    manifest_extra={
                        "provider_product": "TXO",
                        "sessions": ["position"],
                        "contracts": ["202402"],
                        "call_put": ["call", "put"],
                        "account_queries": False,
                        "qualification_eligible": False,
                    },
                )
                envelope, exit_code = market_cli.command_data_migrate(
                    SimpleNamespace(
                        context=None,
                        product="TXO-OPTION-DAILY",
                        legacy_root=None,
                        delete_legacy=True,
                    )
                )
                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["record_count"], 2)
                self.assertEqual(envelope["data"]["removed_legacy_files"], 3)
                self.assertFalse(list(Path(temp_dir).rglob("*.jsonl")))
                self.assertTrue(Path(envelope["data"]["artifact"]).is_file())
            finally:
                market_cli.DATA_ROOT = original_root

    def test_finmind_option_daily_sync_rejects_duplicate_identity(self) -> None:
        args = SimpleNamespace(
            context=None,
            source="finmind",
            dataset="option-daily",
            product="TXO-OPTION-DAILY",
            start="2024-01-02",
            end="2024-01-02",
            dry_run=False,
        )
        with (
            patch.dict(os.environ, {"FINMIND_TOKEN": "test-token"}, clear=False),
            patch.object(
                market_cli,
                "request_finmind_option_daily",
                return_value=[OPTION_SAMPLE_ROWS[0], dict(OPTION_SAMPLE_ROWS[0])],
            ),
        ):
            with self.assertRaises(market_cli.CliError) as raised:
                market_cli.command_data_sync(args)
        self.assertEqual(raised.exception.error_code, "option_daily_duplicate_identity")

    def test_finmind_margin_maintenance_all_sync_persists_bounded_range_in_duckdb(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            args = SimpleNamespace(
                context=None,
                source="finmind",
                dataset="margin-maintenance-all",
                product="TAIWAN-MARGIN-MAINTENANCE-ALL",
                start="2026-08-18",
                end="2026-08-20",
                dry_run=False,
            )
            try:
                first_day = [
                    {**row, "date": "2026-08-18"}
                    for row in MARGIN_MAINTENANCE_SAMPLE_ROWS
                ]
                second_day = [
                    {**row, "date": "2026-08-20"}
                    for row in MARGIN_MAINTENANCE_SAMPLE_ROWS
                ]
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "test-token"}, clear=False),
                    patch.object(
                        market_cli,
                        "taiwan_research_request_dates",
                        return_value=[date(2026, 8, 18), date(2026, 8, 19), date(2026, 8, 20)],
                    ),
                    patch.object(
                        market_cli,
                        "request_finmind_margin_maintenance_all",
                        side_effect=[
                            first_day,
                            market_cli.CliError(4, "empty_dataset", "沒有資料"),
                            second_day,
                        ],
                        create=True,
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(args)

                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["dataset"], "TaiwanStockMarginMaintenance")
                self.assertEqual(envelope["data"]["record_count"], 4)
                self.assertEqual(envelope["data"]["data_start"], "2026-08-18")
                self.assertEqual(envelope["data"]["data_end"], "2026-08-20")
                self.assertEqual(envelope["data"]["missing_provider_dates"], ["2026-08-19"])
                self.assertFalse(envelope["data"]["qualification_eligible"])
                self.assertNotIn("test-token", json.dumps(envelope))
                self.assertEqual(envelope["data"]["storage_format"], "duckdb")
                self.assertTrue(Path(envelope["data"]["artifact"]).is_file())
                self.assertFalse(list(Path(temp_dir).rglob("*.jsonl")))
                status, status_exit = market_cli.command_data_status(
                    SimpleNamespace(
                        context=None,
                        product="TAIWAN-MARGIN-MAINTENANCE-ALL",
                    )
                )
                self.assertEqual(status_exit, 0)
                self.assertEqual(status["data"]["record_count"], 4)
                self.assertEqual(status["data"]["observation_date_count"], 2)
            finally:
                market_cli.DATA_ROOT = original_root

    def test_finmind_securities_lending_all_sync_persists_bounded_range_in_duckdb(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            args = SimpleNamespace(
                context=None,
                source="finmind",
                dataset="securities-lending-all",
                product="TAIWAN-SECURITIES-LENDING-ALL",
                start="2025-08-18",
                end="2025-08-19",
                dry_run=False,
            )
            try:
                first_day = [{**row, "date": "2025-08-18"} for row in SECURITIES_LENDING_SAMPLE_ROWS]
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "test-token"}, clear=False),
                    patch.object(
                        market_cli,
                        "taiwan_research_request_dates",
                        return_value=[date(2025, 8, 18), date(2025, 8, 19)],
                    ),
                    patch.object(
                        market_cli,
                        "request_finmind_securities_lending_all",
                        side_effect=[first_day, SECURITIES_LENDING_SAMPLE_ROWS],
                        create=True,
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(args)

                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["dataset"], "TaiwanStockSecuritiesLending")
                self.assertEqual(envelope["data"]["record_count"], 4)
                self.assertEqual(envelope["data"]["unique_stock_count"], 2)
                self.assertEqual(envelope["data"]["transaction_types"], ["競價", "議借"])
                self.assertEqual(envelope["data"]["fee_rate_min"], 0.25)
                self.assertEqual(envelope["data"]["fee_rate_max"], 1.05)
                self.assertFalse(envelope["data"]["qualification_eligible"])
                self.assertNotIn("test-token", json.dumps(envelope))
                self.assertEqual(envelope["data"]["storage_format"], "duckdb")
                self.assertTrue(Path(envelope["data"]["artifact"]).is_file())
                self.assertFalse(list(Path(temp_dir).rglob("*.jsonl")))
                status, status_exit = market_cli.command_data_status(
                    SimpleNamespace(context=None, product="TAIWAN-SECURITIES-LENDING-ALL")
                )
                self.assertEqual(status_exit, 0)
                self.assertEqual(status["data"]["record_count"], 4)
                self.assertEqual(status["data"]["observation_date_count"], 2)
            finally:
                market_cli.DATA_ROOT = original_root

    def test_finmind_tx_txo_dealer_volume_sync_persists_range_in_duckdb(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            args = SimpleNamespace(
                context=None,
                source="finmind",
                dataset="tx-txo-dealer-volume",
                product="TX-TXO-DEALER-VOLUME",
                start="2025-08-18",
                end="2025-08-19",
                dry_run=False,
            )
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "test-token"}, clear=False),
                    patch.object(
                        market_cli,
                        "taiwan_research_request_dates",
                        return_value=[date(2025, 8, 18), date(2025, 8, 19)],
                    ),
                    patch.object(
                        market_cli,
                        "request_finmind_dealer_trading_volume",
                        side_effect=[FUTURES_DEALER_SAMPLE_ROWS, OPTION_DEALER_SAMPLE_ROWS],
                        create=True,
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(args)

                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["record_count"], 5)
                self.assertEqual(envelope["data"]["day_session"]["TX"]["positive_dealer_count"], 2)
                self.assertAlmostEqual(envelope["data"]["day_session"]["TX"]["hhi"], 0.625)
                self.assertAlmostEqual(envelope["data"]["day_session"]["TXO"]["hhi"], 0.5)
                self.assertEqual(envelope["data"]["directional_information"], "none")
                self.assertEqual(envelope["data"]["storage_format"], "duckdb")
                self.assertFalse(envelope["data"]["qualification_eligible"])
                self.assertNotIn("test-token", json.dumps(envelope))
            finally:
                market_cli.DATA_ROOT = original_root

    def test_securities_lending_preserves_past_original_return_date_as_unused_provider_field(self) -> None:
        row = dict(SECURITIES_LENDING_SAMPLE_ROWS[0])
        row["original_return_date"] = ""
        row["original_lending_period"] = 0

        normalized = market_cli.normalize_finmind_securities_lending_rows(
            [row],
            trading_date=date(2025, 8, 19),
        )

        self.assertEqual(normalized[0]["original_return_date"], "")
        self.assertEqual(normalized[0]["original_lending_period"], 0)

    def test_finmind_option_daily_accepts_official_friday_weekly_contract_code(self) -> None:
        row = dict(OPTION_SAMPLE_ROWS[0])
        row["date"] = "2025-07-01"
        row["contract_date"] = "202507F2"

        normalized = market_cli.normalize_finmind_option_daily_rows(
            [row],
            start_date=date(2025, 7, 1),
            end_date=date(2025, 7, 1),
        )

        self.assertEqual(normalized[0]["contract_date"], "202507F2")

    def test_dealer_derivatives_positioning_sync_is_read_only_and_visible_through_status(self) -> None:
        rows = [
            {
                "date": "2026-07-30",
                "market": "futures",
                "product": "TX",
                "option_type": None,
                "investor": "dealer",
                "long_deal_volume": 10000,
                "short_deal_volume": 12000,
                "long_open_interest": 28000,
                "short_open_interest": 32000,
                "observation_status": "complete",
            },
            {
                "date": "2026-07-30",
                "market": "options",
                "product": "TXO",
                "option_type": "call",
                "investor": "dealer",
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
                "investor": "dealer",
                "long_deal_volume": 60000,
                "short_deal_volume": 65000,
                "long_open_interest": 50000,
                "short_open_interest": 62000,
                "observation_status": "complete",
            },
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with patch.object(
                    market_cli,
                    "request_finmind_dealer_derivatives_positioning",
                    return_value=rows,
                    create=True,
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="institutional-derivatives",
                            product="TX-DEALER-HEDGING",
                            start="2026-07-30",
                            end="2026-07-30",
                            dry_run=False,
                        )
                    )

                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["dataset"], "InstitutionalDerivatives")
                self.assertEqual(envelope["data"]["record_count"], 3)
                self.assertTrue(envelope["data"]["read_only"])
                manifest = json.loads(Path(envelope["data"]["manifest"]).read_text(encoding="utf-8"))
                self.assertEqual(manifest["investor"], "dealer")
                self.assertEqual(manifest["product"], "TX-DEALER-HEDGING")
                self.assertEqual(envelope["data"]["paper_effect"], "none")
                self.assertEqual(envelope["data"]["live_effect"], "none")

                status, status_exit = market_cli.command_data_status(
                    SimpleNamespace(context=None, product="TX-DEALER-HEDGING")
                )
                self.assertEqual(status_exit, 0)
                self.assertEqual(status["data"]["record_count"], 3)
                self.assertEqual(status["data"]["sources"], ["finmind"])
            finally:
                market_cli.DATA_ROOT = original_root

    def test_twse_market_breadth_sync_is_immutable_research_only_and_visible_through_status(self) -> None:
        rows = [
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
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with patch.object(
                    market_cli,
                    "request_twse_market_breadth",
                    return_value=rows,
                    create=True,
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="twse",
                            dataset="market-breadth",
                            product="TWSE-BREADTH",
                            start="2016-01-04",
                            end="2016-01-04",
                            dry_run=False,
                        )
                    )

                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["dataset"], "MarketBreadth")
                self.assertEqual(envelope["data"]["record_count"], 1)
                self.assertTrue(envelope["data"]["immutable_snapshot"])
                self.assertTrue(envelope["data"]["research_only"])
                self.assertEqual(envelope["data"]["breadth_scope"], "stocks")
                self.assertEqual(envelope["data"]["decision_usable_from"], "next_trading_day_only")
                self.assertEqual(envelope["data"]["order_effect"], "none")
                self.assertEqual(envelope["data"]["paper_effect"], "none")
                self.assertEqual(envelope["data"]["live_effect"], "none")

                status, status_exit = market_cli.command_data_status(
                    SimpleNamespace(context=None, product="TWSE-BREADTH")
                )
                self.assertEqual(status_exit, 0)
                self.assertEqual(status["data"]["record_count"], 1)
                self.assertEqual(status["data"]["sources"], ["twse"])
            finally:
                market_cli.DATA_ROOT = original_root

    def test_finmind_all_stock_daily_sync_is_single_day_mixed_market_and_research_only(self) -> None:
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

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(
                        os.environ,
                        {"FINMIND_TOKEN": "super-secret-token"},
                        clear=False,
                    ),
                    patch.object(
                        market_cli,
                        "request_finmind_all_stock_daily",
                        return_value=rows,
                        create=True,
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="stock-daily-all",
                            product="TAIWAN-STOCK-DAILY-ALL",
                            start="2016-01-04",
                            end="2016-01-04",
                            dry_run=False,
                        )
                    )

                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["dataset"], "TaiwanStockPrice")
                self.assertEqual(envelope["data"]["record_count"], 1)
                self.assertTrue(envelope["data"]["immutable_snapshot"])
                self.assertEqual(
                    envelope["data"]["market_scope"],
                    "twse_tpex_emerging_mixed",
                )
                self.assertEqual(
                    envelope["data"]["historical_market_membership"],
                    "unavailable",
                )
                self.assertTrue(envelope["data"]["research_only"])
                self.assertFalse(envelope["data"]["qualification_eligible"])
                self.assertEqual(envelope["data"]["order_effect"], "none")
                self.assertEqual(envelope["data"]["paper_effect"], "none")
                self.assertEqual(envelope["data"]["live_effect"], "none")
                self.assertNotIn("super-secret-token", json.dumps(envelope))

                artifact = Path(envelope["data"]["artifact"])
                manifest = json.loads(
                    Path(envelope["data"]["manifest"]).read_text(encoding="utf-8")
                )
                self.assertTrue(artifact.is_file())
                self.assertIn(
                    str(
                        Path(temp_dir)
                        / "finmind"
                        / "TaiwanStockPrice"
                        / "TAIWAN-STOCK-DAILY-ALL"
                    ),
                    str(artifact),
                )
                self.assertEqual(
                    manifest["survivorship_bias_if_joined_to_current_stock_info"],
                    "known",
                )
            finally:
                market_cli.DATA_ROOT = original_root

    def test_finmind_all_stock_daily_sync_rejects_multi_day_range_before_request(self) -> None:
        with patch.object(
            market_cli,
            "request_finmind_all_stock_daily",
            side_effect=AssertionError("invalid range must fail before request"),
            create=True,
        ):
            with self.assertRaises(market_cli.CliError) as raised:
                market_cli.command_data_sync(
                    SimpleNamespace(
                        context=None,
                        source="finmind",
                        dataset="stock-daily-all",
                        product="TAIWAN-STOCK-DAILY-ALL",
                        start="2016-01-04",
                        end="2016-01-05",
                        dry_run=False,
                    )
                )

        self.assertEqual(
            raised.exception.error_code,
            "finmind_all_stock_single_date_required",
        )

    def test_finmind_four_digit_breadth_sync_persists_explicit_mixed_universe(self) -> None:
        rows = [
            {
                "date": "2016-01-04",
                "market": "TAIWAN_MIXED",
                "scope": "numeric_four_digit_equity_like",
                "advances": 298,
                "declines": 1402,
                "unchanged": 165,
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            }
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli,
                        "request_finmind_four_digit_breadth",
                        return_value=rows,
                        create=True,
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="stock-breadth-four-digit",
                            product="TAIWAN-FOUR-DIGIT-BREADTH",
                            start="2016-01-04",
                            end="2016-01-04",
                            dry_run=False,
                        )
                    )

                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["record_count"], 1)
                self.assertEqual(
                    envelope["data"]["breadth_scope"],
                    "numeric_four_digit_equity_like",
                )
                self.assertEqual(
                    envelope["data"]["market_scope"],
                    "twse_tpex_emerging_and_tdr_mixed",
                )
                self.assertEqual(
                    envelope["data"]["stock_id_pattern"],
                    "^[1-9][0-9]{3}$",
                )
                self.assertTrue(envelope["data"]["research_only"])
                self.assertFalse(envelope["data"]["qualification_eligible"])
                self.assertEqual(envelope["data"]["paper_effect"], "none")
                self.assertEqual(envelope["data"]["live_effect"], "none")
            finally:
                market_cli.DATA_ROOT = original_root

    def test_finmind_four_digit_down_turnover_share_public_sync_uses_directional_money(self) -> None:
        def provider_row(stock_id: str, spread: float, trading_money: int) -> dict[str, object]:
            return {
                "date": "2016-01-04",
                "stock_id": stock_id,
                "Trading_Volume": 100,
                "Trading_money": trading_money,
                "open": 10.0,
                "max": 10.5,
                "min": 9.5,
                "close": 10.0,
                "spread": spread,
                "Trading_turnover": 10,
            }

        provider_rows = [
            *(provider_row(str(1000 + index), 1.0, 2) for index in range(50)),
            *(provider_row(str(2000 + index), -1.0, 6) for index in range(50)),
            provider_row("3000", 0.0, 1000),
            provider_row("0050", -1.0, 10000),
            provider_row("720001", -1.0, 10000),
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli.market_sources.urllib.request,
                        "urlopen",
                        return_value=FakeHttpResponse(
                            json.dumps({"data": provider_rows}).encode("utf-8")
                        ),
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="down-turnover-share-four-digit",
                            product="TAIWAN-DOWN-TURNOVER-SHARE",
                            start="2016-01-04",
                            end="2016-01-04",
                            dry_run=False,
                        )
                    )
                artifact_row = json.loads(
                    Path(envelope["data"]["artifact"]).read_text(encoding="utf-8")
                )
            finally:
                market_cli.DATA_ROOT = original_root

        self.assertEqual(exit_code, 0)
        self.assertEqual(
            artifact_row,
            {
                "date": "2016-01-04",
                "market": "TAIWAN_MIXED",
                "scope": "numeric_four_digit_directional_turnover",
                "up_turnover_money_twd": 100,
                "down_turnover_money_twd": 300,
                "flat_turnover_money_twd": 1000,
                "up_security_count": 50,
                "down_security_count": 50,
                "flat_security_count": 1,
                "directional_security_count": 100,
                "down_turnover_share": 0.75,
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            },
        )
        self.assertEqual(envelope["data"]["flat_turnover_treatment"], "excluded")
        self.assertEqual(envelope["data"]["minimum_directional_security_count"], 100)
        self.assertTrue(envelope["data"]["research_only"])
        self.assertFalse(envelope["data"]["qualification_eligible"])
        self.assertEqual(envelope["data"]["paper_effect"], "none")
        self.assertEqual(envelope["data"]["live_effect"], "none")

    def test_finmind_four_digit_top10_turnover_concentration_public_sync_ranks_money(self) -> None:
        def provider_row(stock_id: str, trading_money: int) -> dict[str, object]:
            return {
                "date": "2016-01-04",
                "stock_id": stock_id,
                "Trading_Volume": 100,
                "Trading_money": trading_money,
                "open": 10.0,
                "max": 10.5,
                "min": 9.5,
                "close": 10.0,
                "spread": 0.0,
                "Trading_turnover": 10,
            }

        provider_rows = [
            *(provider_row(str(1000 + index), 10) for index in range(10)),
            *(provider_row(str(2000 + index), 1) for index in range(90)),
            provider_row("3000", 0),
            provider_row("0050", 10000),
            provider_row("720001", 10000),
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli.market_sources.urllib.request,
                        "urlopen",
                        return_value=FakeHttpResponse(
                            json.dumps({"data": provider_rows}).encode("utf-8")
                        ),
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="top10-turnover-concentration-four-digit",
                            product="TAIWAN-TOP10-TURNOVER-CONCENTRATION",
                            start="2016-01-04",
                            end="2016-01-04",
                            dry_run=False,
                        )
                    )
                artifact_row = json.loads(
                    Path(envelope["data"]["artifact"]).read_text(encoding="utf-8")
                )
            finally:
                market_cli.DATA_ROOT = original_root

        self.assertEqual(exit_code, 0)
        self.assertEqual(
            artifact_row,
            {
                "date": "2016-01-04",
                "market": "TAIWAN_MIXED",
                "scope": "numeric_four_digit_turnover_concentration",
                "total_turnover_money_twd": 190,
                "top_10_turnover_money_twd": 100,
                "top_security_count": 10,
                "positive_turnover_security_count": 100,
                "valid_four_digit_security_count": 101,
                "top_10_turnover_share": 0.5263157894736842,
                "turnover_hhi": 0.030193905817174515,
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            },
        )
        self.assertEqual(envelope["data"]["top_security_count"], 10)
        self.assertEqual(envelope["data"]["minimum_positive_turnover_security_count"], 100)
        self.assertTrue(envelope["data"]["research_only"])
        self.assertFalse(envelope["data"]["qualification_eligible"])
        self.assertEqual(envelope["data"]["paper_effect"], "none")
        self.assertEqual(envelope["data"]["live_effect"], "none")

    def test_finmind_day_trading_breadth_public_sync_counts_participating_stocks(self) -> None:
        provider_rows = [
            {
                "date": "2016-01-04",
                "stock_id": str(1000 + index),
                "Volume": 10,
                "BuyAmount": 100,
                "SellAmount": 100,
            }
            for index in range(100)
        ]
        provider_rows.extend(
            [
                {
                    "date": "2016-01-04",
                    "stock_id": "3000",
                    "Volume": 0,
                    "BuyAmount": 0,
                    "SellAmount": 0,
                },
                {
                    "date": "2016-01-04",
                    "stock_id": "0050",
                    "Volume": 1000,
                    "BuyAmount": 10000,
                    "SellAmount": 10000,
                },
            ]
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                market_cli.persist_immutable_snapshot(
                    run_id="denominator",
                    source="finmind",
                    dataset="TaiwanStockPriceTurnoverConcentration",
                    product="TAIWAN-TOP10-TURNOVER-CONCENTRATION",
                    start_date=date(2016, 1, 4),
                    end_date=date(2016, 1, 4),
                    rows=[
                        {
                            "date": "2016-01-04",
                            "positive_turnover_security_count": 500,
                        }
                    ],
                    evidence=[],
                )
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli.market_sources.urllib.request,
                        "urlopen",
                        return_value=FakeHttpResponse(
                            json.dumps({"data": provider_rows}).encode("utf-8")
                        ),
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="day-trading-breadth-four-digit",
                            product="TAIWAN-DAY-TRADING-BREADTH",
                            start="2016-01-04",
                            end="2016-01-04",
                            dry_run=False,
                        )
                    )
                artifact_row = json.loads(
                    Path(envelope["data"]["artifact"]).read_text(encoding="utf-8")
                )
            finally:
                market_cli.DATA_ROOT = original_root

        self.assertEqual(exit_code, 0)
        self.assertEqual(
            artifact_row,
            {
                "date": "2016-01-04",
                "market": "TAIWAN_MIXED",
                "scope": "numeric_four_digit_day_trading_participation_breadth",
                "day_trading_security_count": 100,
                "positive_turnover_security_count": 500,
                "day_trading_participation_breadth": 0.2,
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            },
        )
        self.assertTrue(envelope["data"]["research_only"])
        self.assertFalse(envelope["data"]["qualification_eligible"])
        self.assertEqual(envelope["data"]["paper_effect"], "none")
        self.assertEqual(envelope["data"]["live_effect"], "none")

    def test_twse_sector_total_return_sync_is_immutable_research_only_and_visible_through_status(self) -> None:
        rows = [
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
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with patch.object(
                    market_cli,
                    "request_twse_sector_total_return",
                    return_value=rows,
                    create=True,
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="twse",
                            dataset="sector-total-return",
                            product="TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN",
                            start="2024-01-02",
                            end="2024-01-03",
                            dry_run=False,
                        )
                    )

                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["dataset"], "TwseSectorTotalReturn")
                self.assertEqual(envelope["data"]["record_count"], 2)
                self.assertTrue(envelope["data"]["immutable_snapshot"])
                self.assertTrue(envelope["data"]["research_only"])
                self.assertFalse(envelope["data"]["qualification_eligible"])
                self.assertEqual(
                    envelope["data"]["scope"], "sector_total_return_indices"
                )
                self.assertEqual(
                    envelope["data"]["decision_usable_from"], "next_trading_day_only"
                )
                self.assertEqual(envelope["data"]["order_effect"], "none")
                self.assertEqual(envelope["data"]["paper_effect"], "none")
                self.assertEqual(envelope["data"]["live_effect"], "none")

                status, status_exit = market_cli.command_data_status(
                    SimpleNamespace(
                        context=None,
                        product="TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN",
                    )
                )
                self.assertEqual(status_exit, 0)
                self.assertEqual(status["data"]["record_count"], 2)
                self.assertEqual(status["data"]["sources"], ["twse"])
            finally:
                market_cli.DATA_ROOT = original_root

    def test_finmind_taiex_price_index_sync_is_research_only_and_visible_through_status(self) -> None:
        rows = [
            {"date": "2024-01-02", "series": "TAIEX", "scope": "taiex_price_index", "open": 17900.0, "high": 17950.0, "low": 17800.0, "close": 17850.0, "observation_status": "complete"},
            {"date": "2024-01-03", "series": "TAIEX", "scope": "taiex_price_index", "open": 17800.0, "high": 17820.0, "low": 17600.0, "close": 17650.0, "observation_status": "complete"},
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(market_cli, "request_finmind_taiex_price_index", return_value=rows),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="taiex-price-index",
                            product="TAIEX-PRICE-INDEX",
                            start="2024-01-02",
                            end="2024-01-03",
                            dry_run=False,
                        )
                    )
                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["dataset"], "TaiwanStockPrice")
                self.assertEqual(envelope["data"]["record_count"], 2)
                self.assertEqual(envelope["data"]["index_type"], "price_index_not_total_return")
                self.assertEqual(envelope["data"]["close_time_taipei"], "13:30")
                self.assertTrue(envelope["data"]["research_only"])
                self.assertFalse(envelope["data"]["qualification_eligible"])
                self.assertEqual(envelope["data"]["live_effect"], "none")
                status, status_exit = market_cli.command_data_status(
                    SimpleNamespace(context=None, product="TAIEX-PRICE-INDEX")
                )
                self.assertEqual(status_exit, 0)
                self.assertEqual(status["data"]["record_count"], 2)
            finally:
                market_cli.DATA_ROOT = original_root

    def test_finmind_taiex_price_index_rejects_other_products(self) -> None:
        with self.assertRaises(market_cli.CliError) as raised:
            market_cli.command_data_sync(
                SimpleNamespace(context=None, source="finmind", dataset="taiex-price-index", product="TX", start="2024-01-02", end="2024-01-03", dry_run=True)
            )
        self.assertEqual(raised.exception.error_code, "finmind_taiex_price_index_product_unsupported")

    def test_fetch_finmind_taiex_price_index_maps_provider_fields(self) -> None:
        payload = {"status": 200, "msg": "success", "data": [
            {"date": "2024-01-03", "stock_id": "TAIEX", "open": 17800.0, "max": 17820.0, "min": 17600.0, "close": 17650.0},
            {"date": "2024-01-02", "stock_id": "TAIEX", "open": 17900.0, "max": 17950.0, "min": 17800.0, "close": 17850.0},
        ]}

        class Response:
            def __enter__(self):
                return self
            def __exit__(self, *_):
                return False
            def read(self):
                return json.dumps(payload).encode("utf-8")

        with patch.object(market_cli.market_sources.urllib.request, "urlopen", return_value=Response()):
            rows = market_cli.market_sources.fetch_finmind_taiex_price_index("token", date(2024, 1, 2), date(2024, 1, 3))
        self.assertEqual([row["date"] for row in rows], ["2024-01-02", "2024-01-03"])
        self.assertEqual(rows[0]["high"], 17950.0)
        self.assertEqual(rows[0]["low"], 17800.0)
        payload["data"][0]["stock_id"] = "TPEx"
        with patch.object(market_cli.market_sources.urllib.request, "urlopen", return_value=Response()):
            with self.assertRaises(market_cli.market_sources.MarketSourceError) as raised:
                market_cli.market_sources.fetch_finmind_taiex_price_index("token", date(2024, 1, 2), date(2024, 1, 3))
        self.assertEqual(raised.exception.error_code, "finmind_taiex_price_invalid")

    def test_finmind_taiex_tpex_total_return_sync_is_paired_research_only_and_visible_through_status(self) -> None:
        rows = [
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
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli,
                        "request_finmind_taiex_tpex_total_return",
                        return_value=rows,
                        create=True,
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="taiex-tpex-total-return-relative",
                            product="TAIWAN-TAIEX-TPEX-TOTAL-RETURN-RELATIVE",
                            start="2024-01-02",
                            end="2024-01-03",
                            dry_run=False,
                        )
                    )

                self.assertEqual(exit_code, 0)
                self.assertEqual(
                    envelope["data"]["dataset"],
                    "TaiwanStockTotalReturnIndex",
                )
                self.assertEqual(envelope["data"]["record_count"], 2)
                self.assertTrue(envelope["data"]["immutable_snapshot"])
                self.assertTrue(envelope["data"]["research_only"])
                self.assertFalse(envelope["data"]["qualification_eligible"])
                self.assertEqual(
                    envelope["data"]["scope"],
                    "taiex_tpex_total_return_indices",
                )
                self.assertEqual(
                    envelope["data"]["decision_usable_from"],
                    "next_trading_day_only",
                )
                self.assertEqual(envelope["data"]["paper_effect"], "none")
                self.assertEqual(envelope["data"]["live_effect"], "none")

                status, status_exit = market_cli.command_data_status(
                    SimpleNamespace(
                        context=None,
                        product="TAIWAN-TAIEX-TPEX-TOTAL-RETURN-RELATIVE",
                    )
                )
                self.assertEqual(status_exit, 0)
                self.assertEqual(status["data"]["record_count"], 2)
                self.assertEqual(status["data"]["sources"], ["finmind"])
            finally:
                market_cli.DATA_ROOT = original_root

    def test_finmind_government_bank_support_sync_aggregates_all_provider_rows(self) -> None:
        provider_rows = [
            {
                "date": "2024-01-05",
                "stock_id": "2330",
                "buy_amount": 100,
                "sell_amount": 40,
                "buy": 10,
                "sell": 4,
                "bank_name": "Bank A",
            },
            {
                "date": "2024-01-05",
                "stock_id": "2330",
                "buy_amount": 50,
                "sell_amount": 60,
                "buy": 5,
                "sell": 6,
                "bank_name": "Bank B",
            },
            {
                "date": "2024-01-05",
                "stock_id": "0050",
                "buy_amount": 200,
                "sell_amount": 100,
                "buy": 20,
                "sell": 10,
                "bank_name": "Bank A",
            },
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli.market_sources.urllib.request,
                        "urlopen",
                        return_value=FakeHttpResponse(
                            json.dumps(
                                {"status": 200, "msg": "success", "data": provider_rows}
                            ).encode("utf-8")
                        ),
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="government-bank-buy-sell-support",
                            product="TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT",
                            start="2024-01-05",
                            end="2024-01-05",
                            dry_run=False,
                        )
                    )
                self.assertEqual(exit_code, 0)
                self.assertEqual(
                    envelope["data"]["dataset"],
                    "TaiwanStockGovernmentBankBuySellSupport",
                )
                self.assertEqual(envelope["data"]["record_count"], 1)
                row = json.loads(
                    Path(envelope["data"]["artifact"])
                    .read_text(encoding="utf-8")
                    .strip()
                )
                self.assertEqual(row["total_buy_amount_twd"], 350.0)
                self.assertEqual(row["total_sell_amount_twd"], 200.0)
                self.assertEqual(row["net_buy_amount_twd"], 150.0)
                self.assertEqual(row["total_buy_shares"], 35.0)
                self.assertEqual(row["total_sell_shares"], 20.0)
                self.assertEqual(row["provider_row_count"], 3)
                self.assertEqual(row["distinct_security_count"], 2)
                self.assertEqual(row["distinct_bank_count"], 2)
                self.assertEqual(row["scope"], "government_bank_all_provider_rows")
                self.assertEqual(
                    row["decision_usable_from"], "next_trading_day_only"
                )
                self.assertTrue(envelope["data"]["research_only"])
                self.assertFalse(envelope["data"]["qualification_eligible"])
                self.assertEqual(envelope["data"]["paper_effect"], "none")
                self.assertEqual(envelope["data"]["live_effect"], "none")
            finally:
                market_cli.DATA_ROOT = original_root

    def test_finmind_government_bank_support_sync_rejects_duplicate_provider_identity(self) -> None:
        duplicate = {
            "date": "2024-01-05",
            "stock_id": "2330",
            "buy_amount": 100,
            "sell_amount": 40,
            "buy": 10,
            "sell": 4,
            "bank_name": "Bank A",
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli.market_sources.urllib.request,
                        "urlopen",
                        return_value=FakeHttpResponse(
                            json.dumps(
                                {
                                    "status": 200,
                                    "msg": "success",
                                    "data": [duplicate, dict(duplicate)],
                                }
                            ).encode("utf-8")
                        ),
                    ),
                ):
                    with self.assertRaises(market_cli.CliError) as raised:
                        market_cli.command_data_sync(
                            SimpleNamespace(
                                context=None,
                                source="finmind",
                                dataset="government-bank-buy-sell-support",
                                product="TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT",
                                start="2024-01-05",
                                end="2024-01-05",
                                dry_run=False,
                            )
                        )
                self.assertEqual(
                    raised.exception.error_code,
                    "finmind_government_bank_duplicate",
                )
            finally:
                market_cli.DATA_ROOT = original_root

    def test_finmind_government_bank_support_sync_requests_weekdays_and_records_empty_dates(self) -> None:
        def observation(_token: str, day: date) -> dict[str, object] | None:
            if day == date(2024, 1, 8):
                return None
            return {
                "date": day.isoformat(),
                "market": "TAIWAN_MIXED",
                "scope": "government_bank_all_provider_rows",
                "total_buy_amount_twd": 100.0,
                "total_sell_amount_twd": 60.0,
                "net_buy_amount_twd": 40.0,
                "total_buy_shares": 10.0,
                "total_sell_shares": 6.0,
                "net_buy_shares": 4.0,
                "provider_row_count": 1,
                "distinct_security_count": 1,
                "distinct_bank_count": 1,
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            }

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli,
                        "request_finmind_government_bank_buy_sell_support",
                        side_effect=observation,
                    ) as requested,
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="government-bank-buy-sell-support",
                            product="TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT",
                            start="2024-01-05",
                            end="2024-01-09",
                            dry_run=False,
                        )
                    )
                self.assertEqual(exit_code, 0)
                self.assertEqual(
                    [call.args[1] for call in requested.call_args_list],
                    [date(2024, 1, 5), date(2024, 1, 8), date(2024, 1, 9)],
                )
                self.assertEqual(envelope["data"]["record_count"], 2)
                manifest = json.loads(
                    Path(envelope["data"]["manifest"]).read_text(encoding="utf-8")
                )
                self.assertEqual(
                    manifest["empty_requested_weekdays"],
                    ["2024-01-08"],
                )
                self.assertEqual(
                    manifest["known_provider_missing_dates"],
                    [
                        "2023-01-11",
                        "2023-03-16",
                        "2023-04-06",
                        "2023-10-25",
                        "2025-03-26",
                    ],
                )
            finally:
                market_cli.DATA_ROOT = original_root

    def test_finmind_market_cap_narrow_leadership_sync_joins_four_digit_rows(self) -> None:
        price_rows = []
        market_value_rows = []
        for index in range(500):
            stock_id = str(1000 + index)
            close = 110.0 if index == 0 else 99.0
            price_rows.append(
                {
                    "date": "2024-01-05",
                    "stock_id": stock_id,
                    "Trading_Volume": 100,
                    "Trading_money": 1000,
                    "open": 100.0,
                    "max": max(100.0, close),
                    "min": min(100.0, close),
                    "close": close,
                    "spread": close - 100.0,
                    "Trading_turnover": 10,
                }
            )
            market_value_rows.append(
                {
                    "date": "2024-01-05",
                    "stock_id": stock_id,
                    "market_value": 1000 if index == 0 else 1,
                }
            )
        market_value_rows.extend(
            [
                {"date": "2024-01-05", "stock_id": "00643K", "market_value": 10},
                {"date": "2024-01-05", "stock_id": "00643K", "market_value": 20},
                {"date": "2024-01-05", "stock_id": "9999", "market_value": 0},
            ]
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli.market_sources.urllib.request,
                        "urlopen",
                        side_effect=[
                            FakeHttpResponse(
                                json.dumps({"data": price_rows}).encode("utf-8")
                            ),
                            FakeHttpResponse(
                                json.dumps(
                                    {
                                        "status": 200,
                                        "msg": "success",
                                        "data": market_value_rows,
                                    }
                                ).encode("utf-8")
                            ),
                        ],
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="market-cap-narrow-leadership",
                            product="TAIWAN-MARKET-CAP-NARROW-LEADERSHIP",
                            start="2024-01-05",
                            end="2024-01-05",
                            dry_run=False,
                        )
                    )
                self.assertEqual(exit_code, 0)
                self.assertEqual(
                    envelope["data"]["dataset"],
                    "TaiwanStockMarketCapLeadership",
                )
                row = json.loads(
                    Path(envelope["data"]["artifact"])
                    .read_text(encoding="utf-8")
                    .strip()
                )
                self.assertAlmostEqual(
                    row["market_cap_weighted_intraday_return"],
                    0.0633822548365577,
                )
                self.assertAlmostEqual(
                    row["cross_sectional_median_intraday_return"],
                    -0.01,
                )
                self.assertEqual(row["joined_security_count"], 500)
                self.assertAlmostEqual(row["largest_security_weight"], 0.6671114076050701)
                self.assertEqual(row["scope"], "numeric_four_digit_same_day_join")
                self.assertTrue(envelope["data"]["research_only"])
                self.assertFalse(envelope["data"]["qualification_eligible"])
                self.assertEqual(envelope["data"]["paper_effect"], "none")
                self.assertEqual(envelope["data"]["live_effect"], "none")
            finally:
                market_cli.DATA_ROOT = original_root

    def test_finmind_market_cap_narrow_leadership_sync_requests_weekdays_and_records_empty_dates(self) -> None:
        def observation(_token: str, day: date) -> dict[str, object] | None:
            if day == date(2024, 1, 8):
                return None
            return {
                "date": day.isoformat(),
                "market": "TAIWAN_MIXED",
                "scope": "numeric_four_digit_same_day_join",
                "market_cap_weighted_intraday_return": 0.01,
                "cross_sectional_median_intraday_return": -0.005,
                "joined_security_count": 500,
                "total_market_value_twd": 1000000.0,
                "largest_security_weight": 0.2,
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            }

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli,
                        "request_finmind_market_cap_narrow_leadership",
                        side_effect=observation,
                    ) as requested,
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="market-cap-narrow-leadership",
                            product="TAIWAN-MARKET-CAP-NARROW-LEADERSHIP",
                            start="2024-01-05",
                            end="2024-01-09",
                            dry_run=False,
                        )
                    )
                self.assertEqual(exit_code, 0)
                self.assertEqual(
                    sorted(call.args[1] for call in requested.call_args_list),
                    [date(2024, 1, 5), date(2024, 1, 8), date(2024, 1, 9)],
                )
                self.assertEqual(envelope["data"]["record_count"], 2)
                manifest = json.loads(
                    Path(envelope["data"]["manifest"]).read_text(encoding="utf-8")
                )
                self.assertEqual(
                    manifest["empty_requested_weekdays"],
                    ["2024-01-08"],
                )
                rows = [
                    json.loads(line)
                    for line in Path(envelope["data"]["artifact"])
                    .read_text(encoding="utf-8")
                    .splitlines()
                ]
                self.assertEqual(
                    [row["date"] for row in rows],
                    ["2024-01-05", "2024-01-09"],
                )
            finally:
                market_cli.DATA_ROOT = original_root

    def test_finmind_market_cap_narrow_leadership_sync_records_provider_empty_day(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli.market_sources.urllib.request,
                        "urlopen",
                        return_value=FakeHttpResponse(
                            json.dumps({"data": []}).encode("utf-8")
                        ),
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="market-cap-narrow-leadership",
                            product="TAIWAN-MARKET-CAP-NARROW-LEADERSHIP",
                            start="2024-02-08",
                            end="2024-02-08",
                            dry_run=False,
                        )
                    )
                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["record_count"], 0)
                manifest = json.loads(
                    Path(envelope["data"]["manifest"]).read_text(encoding="utf-8")
                )
                self.assertEqual(manifest["empty_requested_weekdays"], ["2024-02-08"])
            finally:
                market_cli.DATA_ROOT = original_root

    def test_finmind_four_digit_intraday_return_dispersion_public_sync_uses_robust_mad(self) -> None:
        def provider_row(stock_id: str, close: float) -> dict[str, object]:
            return {
                "date": "2016-01-04",
                "stock_id": stock_id,
                "Trading_Volume": 100,
                "Trading_money": 1000,
                "open": 100.0,
                "max": max(100.0, close),
                "min": min(100.0, close),
                "close": close,
                "spread": close - 100.0,
                "Trading_turnover": 10,
            }

        provider_rows = [
            *(
                provider_row(str(1000 + index), 100.0 if index < 250 else 102.0)
                for index in range(500)
            ),
            provider_row("0050", 200.0),
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli.market_sources.urllib.request,
                        "urlopen",
                        return_value=FakeHttpResponse(
                            json.dumps({"data": provider_rows}).encode("utf-8")
                        ),
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="intraday-return-dispersion-four-digit",
                            product="TAIWAN-FOUR-DIGIT-INTRADAY-RETURN-DISPERSION",
                            start="2016-01-04",
                            end="2016-01-04",
                            dry_run=False,
                        )
                    )
                artifact_row = json.loads(
                    Path(envelope["data"]["artifact"]).read_text(encoding="utf-8")
                )
                status, status_exit = market_cli.command_data_status(
                    SimpleNamespace(
                        context=None,
                        product="TAIWAN-FOUR-DIGIT-INTRADAY-RETURN-DISPERSION",
                    )
                )
            finally:
                market_cli.DATA_ROOT = original_root

        self.assertEqual(exit_code, 0)
        self.assertEqual(status_exit, 0)
        self.assertEqual(status["data"]["record_count"], 1)
        self.assertEqual(artifact_row["date"], "2016-01-04")
        self.assertEqual(
            artifact_row["scope"],
            "numeric_four_digit_intraday_return_dispersion",
        )
        self.assertEqual(artifact_row["eligible_security_count"], 500)
        self.assertAlmostEqual(artifact_row["cross_sectional_median_return"], 0.01)
        self.assertAlmostEqual(artifact_row["intraday_return_mad"], 0.01)
        self.assertEqual(artifact_row["observation_status"], "complete")
        self.assertEqual(artifact_row["decision_usable_from"], "next_trading_day_only")
        self.assertTrue(envelope["data"]["research_only"])
        self.assertFalse(envelope["data"]["qualification_eligible"])
        self.assertEqual(envelope["data"]["paper_effect"], "none")
        self.assertEqual(envelope["data"]["live_effect"], "none")

    def test_finmind_four_digit_gap_rejection_public_sync_counts_broad_reversals(self) -> None:
        def provider_row(
            stock_id: str,
            *,
            previous_close: float,
            open_price: float,
            close_price: float,
        ) -> dict[str, object]:
            return {
                "date": "2018-03-31",
                "stock_id": stock_id,
                "Trading_Volume": 100,
                "Trading_money": 1000,
                "open": open_price,
                "max": max(previous_close, open_price, close_price),
                "min": min(previous_close, open_price, close_price),
                "close": close_price,
                "spread": close_price - previous_close,
                "Trading_turnover": 10,
            }

        provider_rows = [
            *(
                provider_row(
                    str(1000 + index),
                    previous_close=100.0,
                    open_price=99.0,
                    close_price=100.5,
                )
                for index in range(20)
            ),
            *(
                provider_row(
                    str(1100 + index),
                    previous_close=100.0,
                    open_price=99.0,
                    close_price=98.5,
                )
                for index in range(5)
            ),
            *(
                provider_row(
                    str(1200 + index),
                    previous_close=100.0,
                    open_price=101.0,
                    close_price=99.5,
                )
                for index in range(15)
            ),
            *(
                provider_row(
                    str(1300 + index),
                    previous_close=100.0,
                    open_price=101.0,
                    close_price=101.5,
                )
                for index in range(10)
            ),
            *(
                provider_row(
                    str(2000 + index),
                    previous_close=100.0,
                    open_price=100.0,
                    close_price=100.0,
                )
                for index in range(450)
            ),
            provider_row(
                "0050",
                previous_close=100.0,
                open_price=90.0,
                close_price=110.0,
            ),
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli.market_sources.urllib.request,
                        "urlopen",
                        return_value=FakeHttpResponse(
                            json.dumps({"data": provider_rows}).encode("utf-8")
                        ),
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="gap-rejection-breadth-four-digit",
                            product="TAIWAN-FOUR-DIGIT-GAP-REJECTION-BREADTH",
                            start="2018-03-31",
                            end="2018-03-31",
                            dry_run=False,
                        )
                    )
                artifact_row = json.loads(
                    Path(envelope["data"]["artifact"]).read_text(encoding="utf-8")
                )
            finally:
                market_cli.DATA_ROOT = original_root

        self.assertEqual(exit_code, 0)
        self.assertEqual(
            artifact_row,
            {
                "date": "2018-03-31",
                "market": "TAIWAN_MIXED",
                "scope": "numeric_four_digit_gap_rejection_breadth",
                "eligible_security_count": 500,
                "down_gap_security_count": 25,
                "down_gap_rejected_security_count": 20,
                "down_gap_rejection_share": 0.8,
                "up_gap_security_count": 25,
                "up_gap_rejected_security_count": 15,
                "up_gap_rejection_share": 0.6,
                "significant_gap_fraction": 0.005,
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            },
        )
        self.assertTrue(envelope["data"]["research_only"])
        self.assertFalse(envelope["data"]["qualification_eligible"])
        self.assertEqual(envelope["data"]["paper_effect"], "none")
        self.assertEqual(envelope["data"]["live_effect"], "none")

    def test_finmind_four_digit_weak_close_public_sync_counts_completed_ranges(self) -> None:
        def provider_row(stock_id: str, close_price: float) -> dict[str, object]:
            return {
                "date": "2018-03-31",
                "stock_id": stock_id,
                "Trading_Volume": 100,
                "Trading_money": 1000,
                "open": 100.0,
                "max": 110.0,
                "min": 90.0,
                "close": close_price,
                "spread": 0.0,
                "Trading_turnover": 10,
            }

        provider_rows = [
            *(provider_row(str(1000 + index), 92.0) for index in range(100)),
            *(provider_row(str(1100 + index), 100.0) for index in range(400)),
            provider_row("0050", 90.0),
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli.market_sources.urllib.request,
                        "urlopen",
                        return_value=FakeHttpResponse(
                            json.dumps({"data": provider_rows}).encode("utf-8")
                        ),
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="weak-close-breadth-four-digit",
                            product="TAIWAN-FOUR-DIGIT-WEAK-CLOSE-BREADTH",
                            start="2018-03-31",
                            end="2018-03-31",
                            dry_run=False,
                        )
                    )
                artifact_row = json.loads(
                    Path(envelope["data"]["artifact"]).read_text(encoding="utf-8")
                )
                status, status_exit = market_cli.command_data_status(
                    SimpleNamespace(
                        context=None,
                        product="TAIWAN-FOUR-DIGIT-WEAK-CLOSE-BREADTH",
                    )
                )
            finally:
                market_cli.DATA_ROOT = original_root

        self.assertEqual(exit_code, 0)
        self.assertEqual(status_exit, 0)
        self.assertEqual(status["data"]["record_count"], 1)
        self.assertEqual(
            artifact_row,
            {
                "date": "2018-03-31",
                "market": "TAIWAN_MIXED",
                "scope": "numeric_four_digit_weak_close_breadth",
                "eligible_security_count": 500,
                "weak_close_security_count": 100,
                "weak_close_share": 0.2,
                "close_location_threshold": 0.2,
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            },
        )
        self.assertTrue(envelope["data"]["research_only"])
        self.assertFalse(envelope["data"]["qualification_eligible"])
        self.assertEqual(envelope["data"]["paper_effect"], "none")
        self.assertEqual(envelope["data"]["live_effect"], "none")

    def test_finmind_foreign_buy_breadth_sync_persists_research_only_contract(self) -> None:
        rows = [
            {
                "date": "2016-01-04",
                "market": "TAIWAN_MIXED",
                "scope": "numeric_four_digit_foreign_investor_flow",
                "investor_name": "Foreign_Investor",
                "advances": 900,
                "declines": 700,
                "unchanged": 80,
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            }
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli,
                        "request_finmind_foreign_buy_breadth",
                        return_value=rows,
                        create=True,
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="foreign-buy-breadth-four-digit",
                            product="TAIWAN-FOREIGN-BUY-BREADTH",
                            start="2016-01-04",
                            end="2016-01-04",
                            dry_run=False,
                        )
                    )

                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["record_count"], 1)
                self.assertEqual(
                    envelope["data"]["breadth_scope"],
                    "numeric_four_digit_foreign_investor_flow",
                )
                self.assertEqual(envelope["data"]["investor_name"], "Foreign_Investor")
                self.assertEqual(
                    envelope["data"]["excluded_investor_names"],
                    [
                        "Foreign_Dealer_Self",
                        "Investment_Trust",
                        "Dealer_self",
                        "Dealer_Hedging",
                    ],
                )
                self.assertTrue(envelope["data"]["research_only"])
                self.assertFalse(envelope["data"]["qualification_eligible"])
                self.assertEqual(envelope["data"]["paper_effect"], "none")
                self.assertEqual(envelope["data"]["live_effect"], "none")
            finally:
                market_cli.DATA_ROOT = original_root

    def test_finmind_foreign_trust_agreement_breadth_public_sync_counts_joint_direction(self) -> None:
        provider_rows = [
            {"date": "2016-01-04", "stock_id": "2330", "name": "Foreign_Investor", "buy": 12, "sell": 7},
            {"date": "2016-01-04", "stock_id": "2330", "name": "Investment_Trust", "buy": 8, "sell": 3},
            {"date": "2016-01-04", "stock_id": "6488", "name": "Foreign_Investor", "buy": 3, "sell": 10},
            {"date": "2016-01-04", "stock_id": "6488", "name": "Investment_Trust", "buy": 1, "sell": 6},
            {"date": "2016-01-04", "stock_id": "1101", "name": "Foreign_Investor", "buy": 9, "sell": 2},
            {"date": "2016-01-04", "stock_id": "1101", "name": "Investment_Trust", "buy": 1, "sell": 5},
            {"date": "2016-01-04", "stock_id": "0050", "name": "Foreign_Investor", "buy": 100, "sell": 0},
            {"date": "2016-01-04", "stock_id": "0050", "name": "Investment_Trust", "buy": 100, "sell": 0},
        ]
        payload = json.dumps({"data": provider_rows}).encode("utf-8")
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli.market_sources.urllib.request,
                        "urlopen",
                        return_value=FakeHttpResponse(payload),
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="foreign-trust-agreement-breadth-four-digit",
                            product="TAIWAN-FOREIGN-TRUST-AGREEMENT-BREADTH",
                            start="2016-01-04",
                            end="2016-01-04",
                            dry_run=False,
                        )
                    )
                artifact_row = json.loads(
                    Path(envelope["data"]["artifact"]).read_text(encoding="utf-8")
                )
            finally:
                market_cli.DATA_ROOT = original_root

        self.assertEqual(exit_code, 0)
        self.assertEqual(
            artifact_row,
            {
                "date": "2016-01-04",
                "market": "TAIWAN_MIXED",
                "scope": "numeric_four_digit_foreign_trust_agreement_flow",
                "investor_names": ["Foreign_Investor", "Investment_Trust"],
                "advances": 1,
                "declines": 1,
                "unchanged": 1,
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            },
        )
        self.assertTrue(envelope["data"]["research_only"])
        self.assertFalse(envelope["data"]["qualification_eligible"])
        self.assertEqual(envelope["data"]["paper_effect"], "none")
        self.assertEqual(envelope["data"]["live_effect"], "none")

    def test_finmind_foreign_trust_disagreement_public_sync_counts_opposed_and_agreed_stocks(self) -> None:
        provider_rows = [
            {"date": "2025-01-02", "stock_id": "2330", "name": "Foreign_Investor", "buy": 12, "sell": 7},
            {"date": "2025-01-02", "stock_id": "2330", "name": "Investment_Trust", "buy": 8, "sell": 3},
            {"date": "2025-01-02", "stock_id": "6488", "name": "Foreign_Investor", "buy": 3, "sell": 10},
            {"date": "2025-01-02", "stock_id": "6488", "name": "Investment_Trust", "buy": 1, "sell": 6},
            {"date": "2025-01-02", "stock_id": "1101", "name": "Foreign_Investor", "buy": 9, "sell": 2},
            {"date": "2025-01-02", "stock_id": "1101", "name": "Investment_Trust", "buy": 1, "sell": 5},
            {"date": "2025-01-02", "stock_id": "2603", "name": "Foreign_Investor", "buy": 1, "sell": 7},
            {"date": "2025-01-02", "stock_id": "2603", "name": "Investment_Trust", "buy": 8, "sell": 2},
            {"date": "2025-01-02", "stock_id": "3008", "name": "Foreign_Investor", "buy": 10, "sell": 2},
            {"date": "2025-01-02", "stock_id": "3008", "name": "Investment_Trust", "buy": 1, "sell": 4},
            {"date": "2025-01-02", "stock_id": "0050", "name": "Foreign_Investor", "buy": 100, "sell": 0},
            {"date": "2025-01-02", "stock_id": "0050", "name": "Investment_Trust", "buy": 0, "sell": 100},
        ]
        payload = json.dumps({"data": provider_rows}).encode("utf-8")
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli.market_sources.urllib.request,
                        "urlopen",
                        return_value=FakeHttpResponse(payload),
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="foreign-trust-disagreement-breadth-four-digit",
                            product="TAIWAN-FOREIGN-TRUST-DISAGREEMENT-BREADTH",
                            start="2025-01-02",
                            end="2025-01-02",
                            dry_run=False,
                        )
                    )
                artifact_row = json.loads(
                    Path(envelope["data"]["artifact"]).read_text(encoding="utf-8")
                )
            finally:
                market_cli.DATA_ROOT = original_root

        self.assertEqual(exit_code, 0)
        self.assertEqual(
            Path(envelope["data"]["artifact"]).parent.name,
            "TAIWAN-FOREIGN-TRUST-DISAGREEMENT-BREADTH",
        )
        self.assertEqual(
            Path(envelope["data"]["artifact"]).parent.parent.name,
            "TaiwanStockInstitutionalDisagreementBreadth",
        )
        self.assertEqual(
            artifact_row,
            {
                "date": "2025-01-02",
                "market": "TAIWAN_MIXED",
                "scope": "numeric_four_digit_foreign_trust_disagreement_flow",
                "investor_names": ["Foreign_Investor", "Investment_Trust"],
                "agreement_stocks": 2,
                "disagreement_stocks": 3,
                "eligible_stocks": 5,
                "disagreement_state": True,
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            },
        )
        self.assertTrue(envelope["data"]["research_only"])
        self.assertFalse(envelope["data"]["qualification_eligible"])
        self.assertEqual(envelope["data"]["paper_effect"], "none")
        self.assertEqual(envelope["data"]["live_effect"], "none")

    def test_finmind_foreign_trust_disagreement_public_sync_rejects_duplicate_identity(self) -> None:
        provider_rows = [
            {"date": "2025-01-02", "stock_id": "2330", "name": "Foreign_Investor", "buy": 12, "sell": 7},
            {"date": "2025-01-02", "stock_id": "2330", "name": "Foreign_Investor", "buy": 13, "sell": 7},
            {"date": "2025-01-02", "stock_id": "2330", "name": "Investment_Trust", "buy": 1, "sell": 5},
        ]
        payload = json.dumps({"data": provider_rows}).encode("utf-8")
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli.market_sources.urllib.request,
                        "urlopen",
                        return_value=FakeHttpResponse(payload),
                    ),
                    self.assertRaises(market_cli.CliError) as raised,
                ):
                    market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="foreign-trust-disagreement-breadth-four-digit",
                            product="TAIWAN-FOREIGN-TRUST-DISAGREEMENT-BREADTH",
                            start="2025-01-02",
                            end="2025-01-02",
                            dry_run=False,
                        )
                    )
            finally:
                market_cli.DATA_ROOT = original_root

        self.assertEqual(
            raised.exception.error_code,
            "institutional_identity_invalid",
        )

    def test_finmind_foreign_trust_agreement_breadth_public_sync_skips_zero_denominator_day(self) -> None:
        complete_rows = [
            {"date": "2012-02-28", "stock_id": "2330", "name": "Foreign_Investor", "buy": 12, "sell": 7},
            {"date": "2012-02-28", "stock_id": "2330", "name": "Investment_Trust", "buy": 8, "sell": 3},
        ]
        zero_denominator_rows = [
            {"date": "2012-02-29", "stock_id": "2330", "name": "Foreign_Investor", "buy": 12, "sell": 7},
            {"date": "2012-02-29", "stock_id": "2330", "name": "Investment_Trust", "buy": 1, "sell": 6},
        ]

        def provider_response(request, **_kwargs):
            rows = zero_denominator_rows if "2012-02-29" in request.full_url else complete_rows
            return FakeHttpResponse(json.dumps({"data": rows}).encode("utf-8"))

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli.market_sources.urllib.request,
                        "urlopen",
                        side_effect=provider_response,
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="foreign-trust-agreement-breadth-four-digit",
                            product="TAIWAN-FOREIGN-TRUST-AGREEMENT-BREADTH",
                            start="2012-02-28",
                            end="2012-02-29",
                            dry_run=False,
                        )
                    )
            finally:
                market_cli.DATA_ROOT = original_root

        self.assertEqual(exit_code, 0)
        self.assertEqual(envelope["data"]["record_count"], 1)
        self.assertEqual(envelope["data"]["data_start"], "2012-02-28")
        self.assertEqual(envelope["data"]["data_end"], "2012-02-28")
        self.assertEqual(
            envelope["data"]["zero_denominator_day"],
            "omitted_as_unusable_observation",
        )

    def test_finmind_foreign_trust_agreement_close_value_public_sync_values_joint_flow(self) -> None:
        institutional_rows = [
            {"date": "2016-01-04", "stock_id": "2330", "name": "Foreign_Investor", "buy": 12, "sell": 7},
            {"date": "2016-01-04", "stock_id": "2330", "name": "Investment_Trust", "buy": 8, "sell": 3},
            {"date": "2016-01-04", "stock_id": "6488", "name": "Foreign_Investor", "buy": 3, "sell": 10},
            {"date": "2016-01-04", "stock_id": "6488", "name": "Investment_Trust", "buy": 1, "sell": 6},
            {"date": "2016-01-04", "stock_id": "1101", "name": "Foreign_Investor", "buy": 9, "sell": 2},
            {"date": "2016-01-04", "stock_id": "1101", "name": "Investment_Trust", "buy": 1, "sell": 5},
        ]
        price_rows = [
            {
                "date": "2016-01-04", "stock_id": stock_id, "Trading_Volume": 1000,
                "Trading_money": 100000, "open": close, "max": close, "min": close,
                "close": close, "spread": 0, "Trading_turnover": 10,
            }
            for stock_id, close in (("2330", 100), ("6488", 50), ("1101", 40))
        ]

        def provider_response(request, **_kwargs):
            rows = price_rows if "dataset=TaiwanStockPrice" in request.full_url else institutional_rows
            return FakeHttpResponse(json.dumps({"data": rows}).encode("utf-8"))

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli.market_sources.urllib.request,
                        "urlopen",
                        side_effect=provider_response,
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="foreign-trust-agreement-close-value-four-digit",
                            product="TAIWAN-FOREIGN-TRUST-AGREEMENT-CLOSE-VALUE",
                            start="2016-01-04",
                            end="2016-01-04",
                            dry_run=False,
                        )
                    )
                artifact_row = json.loads(
                    Path(envelope["data"]["artifact"]).read_text(encoding="utf-8")
                )
            finally:
                market_cli.DATA_ROOT = original_root

        self.assertEqual(exit_code, 0)
        self.assertEqual(
            artifact_row,
            {
                "date": "2016-01-04",
                "market": "TAIWAN_MIXED",
                "scope": "numeric_four_digit_foreign_trust_agreement_close_value",
                "investor_names": ["Foreign_Investor", "Investment_Trust"],
                "joint_buy_close_value_twd": 1000.0,
                "joint_sell_close_value_twd": 600.0,
                "signed_close_value_twd": 400.0,
                "agreed_stock_count": 2,
                "valuation_price": "same_day_close",
                "interpretation": "closing_price_equivalent_not_execution_money",
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            },
        )
        self.assertTrue(envelope["data"]["research_only"])
        self.assertFalse(envelope["data"]["qualification_eligible"])
        self.assertEqual(envelope["data"]["paper_effect"], "none")
        self.assertEqual(envelope["data"]["live_effect"], "none")

    def test_finmind_total_margin_money_public_sync_preserves_accounting_identity(self) -> None:
        provider_rows = [
            {
                "date": "2010-01-04",
                "name": "MarginPurchase",
                "TodayBalance": 115,
                "YesBalance": 100,
                "buy": 30,
                "sell": 10,
                "Return": 5,
            },
            {
                "date": "2010-01-04",
                "name": "MarginPurchaseMoney",
                "TodayBalance": 1150,
                "YesBalance": 1000,
                "buy": 300,
                "sell": 100,
                "Return": 50,
            },
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli.market_sources.urllib.request,
                        "urlopen",
                        return_value=FakeHttpResponse(
                            json.dumps({"data": provider_rows}).encode("utf-8")
                        ),
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="total-margin-purchase-money",
                            product="TAIWAN-TOTAL-MARGIN-PURCHASE-MONEY",
                            start="2010-01-04",
                            end="2010-01-04",
                            dry_run=False,
                        )
                    )
                artifact_row = json.loads(
                    Path(envelope["data"]["artifact"]).read_text(encoding="utf-8")
                )
            finally:
                market_cli.DATA_ROOT = original_root

        self.assertEqual(exit_code, 0)
        self.assertEqual(
            artifact_row,
            {
                "date": "2010-01-04",
                "market": "TAIWAN_TOTAL",
                "scope": "total_margin_purchase_money",
                "name": "MarginPurchaseMoney",
                "today_balance_twd": 1150,
                "yesterday_balance_twd": 1000,
                "buy_twd": 300,
                "sell_twd": 100,
                "cash_repayment_twd": 50,
                "accounting_difference_twd": 0,
                "daily_margin_growth": 0.15,
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            },
        )
        self.assertTrue(envelope["data"]["research_only"])
        self.assertFalse(envelope["data"]["qualification_eligible"])
        self.assertEqual(envelope["data"]["paper_effect"], "none")
        self.assertEqual(envelope["data"]["live_effect"], "none")

    def test_finmind_leveraged_inverse_etf_attention_public_sync_uses_only_exact_pair_trading_money(self) -> None:
        provider_rows = [
            {
                "date": "2019-01-02",
                "stock_id": "00631L",
                "Trading_money": 600,
                "Trading_Volume": 999999,
                "close": 999,
            },
            {
                "date": "2019-01-02",
                "stock_id": "00632R",
                "Trading_money": 400,
                "Trading_Volume": 1,
                "close": 1,
            },
            {
                "date": "2019-01-02",
                "stock_id": "0050",
                "Trading_money": 999999999,
            },
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli.market_sources.urllib.request,
                        "urlopen",
                        return_value=FakeHttpResponse(
                            json.dumps({"data": provider_rows}).encode("utf-8")
                        ),
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="leveraged-inverse-etf-attention",
                            product="TAIWAN-LEVERAGED-INVERSE-ETF-ATTENTION",
                            start="2019-01-02",
                            end="2019-01-02",
                            dry_run=False,
                        )
                    )
                artifact_row = json.loads(
                    Path(envelope["data"]["artifact"]).read_text(encoding="utf-8")
                )
            finally:
                market_cli.DATA_ROOT = original_root

        self.assertEqual(exit_code, 0)
        self.assertEqual(
            artifact_row,
            {
                "date": "2019-01-02",
                "market": "TAIWAN_ETF_PAIR",
                "scope": "leveraged_inverse_etf_trading_attention",
                "leveraged_etf": "00631L",
                "inverse_etf": "00632R",
                "leveraged_trading_money": 600,
                "inverse_trading_money": 400,
                "pair_trading_money": 1000,
                "leveraged_attention_share": 0.6,
                "inverse_attention_share": 0.4,
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            },
        )
        self.assertEqual(envelope["data"]["provider_dataset"], "TaiwanStockPrice")
        self.assertEqual(envelope["data"]["measurement"], "trading_attention_not_fund_flow")
        self.assertTrue(envelope["data"]["research_only"])
        self.assertFalse(envelope["data"]["qualification_eligible"])
        self.assertEqual(envelope["data"]["paper_effect"], "none")
        self.assertEqual(envelope["data"]["live_effect"], "none")

    def test_finmind_leveraged_inverse_etf_attention_sync_reuses_completed_month_chunks(self) -> None:
        def rows_for(_token, chunk_start, _chunk_end):
            return [
                {
                    "date": chunk_start.isoformat(),
                    "market": "TAIWAN_ETF_PAIR",
                    "scope": "leveraged_inverse_etf_trading_attention",
                    "leveraged_etf": "00631L",
                    "inverse_etf": "00632R",
                    "leveraged_trading_money": 600,
                    "inverse_trading_money": 400,
                    "pair_trading_money": 1000,
                    "leveraged_attention_share": 0.6,
                    "inverse_attention_share": 0.4,
                    "observation_status": "complete",
                    "decision_usable_from": "next_trading_day_only",
                }
            ]

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            args = SimpleNamespace(
                context=None,
                source="finmind",
                dataset="leveraged-inverse-etf-attention",
                product="TAIWAN-LEVERAGED-INVERSE-ETF-ATTENTION",
                start="2019-01-02",
                end="2019-02-04",
                dry_run=False,
            )
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli,
                        "request_finmind_leveraged_inverse_etf_attention",
                        side_effect=rows_for,
                    ) as request,
                ):
                    first, first_exit = market_cli.command_data_sync(args)
                self.assertEqual(first_exit, 0)
                self.assertEqual(request.call_count, 2)
                self.assertEqual(first["data"]["snapshot_count"], 2)
                self.assertEqual(first["data"]["reused_snapshot_count"], 0)

                with patch.object(
                    market_cli,
                    "request_finmind_leveraged_inverse_etf_attention",
                    side_effect=AssertionError("completed ETF attention chunk must be reused"),
                ):
                    second, second_exit = market_cli.command_data_sync(args)
            finally:
                market_cli.DATA_ROOT = original_root

        self.assertEqual(second_exit, 0)
        self.assertEqual(second["data"]["snapshot_count"], 2)
        self.assertEqual(second["data"]["reused_snapshot_count"], 2)

    def test_finmind_margin_short_covering_breadth_public_sync_uses_only_margin_short_fields(self) -> None:
        provider_rows = []
        for stock_id in range(1000, 1100):
            covering = stock_id < 1060
            provider_rows.append(
                {
                    "date": "2019-01-02",
                    "stock_id": str(stock_id),
                    "MarginShortSalesShortSales": 10 if covering else 20,
                    "MarginShortSalesShortCovering": 20 if covering else 10,
                    "SBLShortSalesShortSales": 999999,
                    "SBLShortSalesShortCovering": -999999,
                }
            )

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli.market_sources.urllib.request,
                        "urlopen",
                        return_value=FakeHttpResponse(
                            json.dumps({"data": provider_rows}).encode("utf-8")
                        ),
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="margin-short-covering-breadth-four-digit",
                            product="TAIWAN-MARGIN-SHORT-COVERING-BREADTH",
                            start="2019-01-02",
                            end="2019-01-02",
                            dry_run=False,
                        )
                    )
                artifact_row = json.loads(
                    Path(envelope["data"]["artifact"]).read_text(encoding="utf-8")
                )
            finally:
                market_cli.DATA_ROOT = original_root

        self.assertEqual(exit_code, 0)
        self.assertEqual(
            artifact_row,
            {
                "date": "2019-01-02",
                "market": "TAIWAN_MIXED",
                "scope": "numeric_four_digit_margin_short_covering_breadth",
                "eligible_security_count": 100,
                "active_security_count": 100,
                "covering_security_count": 60,
                "new_shorting_security_count": 40,
                "equal_security_count": 0,
                "margin_short_sales_shares": 1400,
                "margin_short_covering_shares": 1600,
                "net_margin_short_covering_shares": 200,
                "margin_short_covering_breadth": 0.6,
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            },
        )
        self.assertEqual(envelope["data"]["provider_dataset"], "TaiwanDailyShortSaleBalances")
        self.assertTrue(envelope["data"]["research_only"])
        self.assertFalse(envelope["data"]["qualification_eligible"])
        self.assertEqual(envelope["data"]["paper_effect"], "none")
        self.assertEqual(envelope["data"]["live_effect"], "none")

    def test_finmind_sbl_short_pressure_public_sync_uses_only_sbl_fields(self) -> None:
        provider_rows = [
            {
                "date": "2010-01-04",
                "stock_id": str(stock_id),
                "MarginShortSalesShortSales": 999999,
                "MarginShortSalesShortCovering": 999999,
                "MarginShortSalesCurrentDayBalance": 999999,
                "SBLShortSalesPreviousDayBalance": -2107339478,
                "SBLShortSalesShortSales": 30,
                "SBLShortSalesReturns": 5,
                "SBLShortSalesAdjustments": -2,
                "SBLShortSalesCurrentDayBalance": 100,
                "SBLShortSalesQuota": 500,
                "SBLShortSalesShortCovering": -3,
            }
            for stock_id in range(1000, 1100)
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli.market_sources.urllib.request,
                        "urlopen",
                        return_value=FakeHttpResponse(
                            json.dumps({"data": provider_rows}).encode("utf-8")
                        ),
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="sbl-short-pressure-four-digit",
                            product="TAIWAN-SBL-SHORT-PRESSURE",
                            start="2010-01-04",
                            end="2010-01-04",
                            dry_run=False,
                        )
                    )
                artifact_row = json.loads(
                    Path(envelope["data"]["artifact"]).read_text(encoding="utf-8")
                )
            finally:
                market_cli.DATA_ROOT = original_root

        self.assertEqual(exit_code, 0)
        self.assertEqual(
            artifact_row,
            {
                "date": "2010-01-04",
                "market": "TAIWAN_MIXED",
                "scope": "numeric_four_digit_sbl_short_pressure",
                "eligible_security_count": 100,
                "sbl_short_sales_shares": 3000,
                "sbl_returns_shares": 500,
                "sbl_adjustments_shares": -200,
                "sbl_inventory_change_shares": -300,
                "sbl_current_balance_shares": 10000,
                "net_sbl_flow_shares": 2000,
                "sbl_short_pressure_ratio": 0.2,
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            },
        )
        self.assertEqual(envelope["data"]["provider_dataset"], "TaiwanDailyShortSaleBalances")
        self.assertTrue(envelope["data"]["research_only"])
        self.assertFalse(envelope["data"]["qualification_eligible"])
        self.assertEqual(envelope["data"]["paper_effect"], "none")
        self.assertEqual(envelope["data"]["live_effect"], "none")

    def test_finmind_sbl_short_pressure_public_sync_requests_each_day_separately(self) -> None:
        requested_dates: list[str] = []

        def response_for(request, timeout=30):
            del timeout
            from urllib.parse import parse_qs, urlparse

            query = parse_qs(urlparse(request.full_url).query)
            requested_date = query["start_date"][0]
            requested_dates.append(requested_date)
            rows = [
                {
                    "date": requested_date,
                    "stock_id": str(stock_id),
                    "SBLShortSalesShortSales": 10,
                    "SBLShortSalesReturns": 0,
                    "SBLShortSalesAdjustments": 0,
                    "SBLShortSalesCurrentDayBalance": 100,
                    "SBLShortSalesShortCovering": 0,
                }
                for stock_id in range(1000, 1100)
            ]
            return FakeHttpResponse(json.dumps({"data": rows}).encode("utf-8"))

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli.market_sources.urllib.request,
                        "urlopen",
                        side_effect=response_for,
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="sbl-short-pressure-four-digit",
                            product="TAIWAN-SBL-SHORT-PRESSURE",
                            start="2010-01-04",
                            end="2010-01-05",
                            dry_run=False,
                        )
                    )
            finally:
                market_cli.DATA_ROOT = original_root

        self.assertEqual(exit_code, 0)
        self.assertEqual(sorted(requested_dates), ["2010-01-04", "2010-01-05"])
        self.assertEqual(envelope["data"]["record_count"], 2)

    def test_finmind_sbl_short_pressure_public_sync_rejects_provider_error_payload(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli.market_sources.urllib.request,
                        "urlopen",
                        return_value=FakeHttpResponse(
                            json.dumps({"status": 500, "msg": "failed", "data": []}).encode("utf-8")
                        ),
                    ),
                ):
                    with self.assertRaises(market_cli.CliError) as caught:
                        market_cli.command_data_sync(
                            SimpleNamespace(
                                context=None,
                                source="finmind",
                                dataset="sbl-short-pressure-four-digit",
                                product="TAIWAN-SBL-SHORT-PRESSURE",
                                start="2010-01-04",
                                end="2010-01-04",
                                dry_run=False,
                            )
                        )
            finally:
                market_cli.DATA_ROOT = original_root

        self.assertEqual(caught.exception.error_code, "finmind_provider_error")

    def test_finmind_sbl_short_pressure_public_sync_marks_zero_balance_day_unusable(self) -> None:
        provider_rows = [
            {
                "date": "2005-08-04",
                "stock_id": str(stock_id),
                "SBLShortSalesShortSales": 0,
                "SBLShortSalesReturns": 0,
                "SBLShortSalesAdjustments": 0,
                "SBLShortSalesCurrentDayBalance": 0,
                "SBLShortSalesShortCovering": 0,
            }
            for stock_id in range(1000, 1100)
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli.market_sources.urllib.request,
                        "urlopen",
                        return_value=FakeHttpResponse(
                            json.dumps({"status": 200, "data": provider_rows}).encode("utf-8")
                        ),
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="sbl-short-pressure-four-digit",
                            product="TAIWAN-SBL-SHORT-PRESSURE",
                            start="2005-08-04",
                            end="2005-08-04",
                            dry_run=False,
                        )
                    )
                    artifact = Path(envelope["data"]["artifact"])
                    rows = [json.loads(line) for line in artifact.read_text(encoding="utf-8").splitlines()]
            finally:
                market_cli.DATA_ROOT = original_root

        self.assertEqual(exit_code, 0)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["observation_status"], "unavailable_zero_balance")
        self.assertEqual(rows[0]["decision_usable_from"], "not_usable")
        self.assertIsNone(rows[0]["sbl_short_pressure_ratio"])

    def test_finmind_sbl_short_pressure_public_sync_retries_transient_network_error(self) -> None:
        provider_rows = [
            {
                "date": "2010-01-04",
                "stock_id": str(stock_id),
                "SBLShortSalesShortSales": 10,
                "SBLShortSalesReturns": 0,
                "SBLShortSalesAdjustments": 0,
                "SBLShortSalesCurrentDayBalance": 100,
                "SBLShortSalesShortCovering": 0,
            }
            for stock_id in range(1000, 1100)
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli.market_sources.urllib.request,
                        "urlopen",
                        side_effect=[
                            market_cli.market_sources.urllib.error.URLError("temporary"),
                            market_cli.market_sources.urllib.error.URLError("temporary"),
                            FakeHttpResponse(json.dumps({"status": 200, "data": provider_rows}).encode("utf-8")),
                        ],
                    ) as request,
                    patch.object(market_cli.market_sources.time, "sleep", return_value=None),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="sbl-short-pressure-four-digit",
                            product="TAIWAN-SBL-SHORT-PRESSURE",
                            start="2010-01-04",
                            end="2010-01-04",
                            dry_run=False,
                        )
                    )
            finally:
                market_cli.DATA_ROOT = original_root

        self.assertEqual(exit_code, 0)
        self.assertEqual(envelope["data"]["record_count"], 1)
        self.assertEqual(request.call_count, 3)

    def test_finmind_sbl_short_pressure_public_sync_reuses_completed_month_chunks(self) -> None:
        def rows_for(_token, chunk_start, _chunk_end):
            return [
                {
                    "date": chunk_start.isoformat(),
                    "market": "TAIWAN_MIXED",
                    "scope": "numeric_four_digit_sbl_short_pressure",
                    "eligible_security_count": 100,
                    "sbl_short_sales_shares": 100,
                    "sbl_returns_shares": 0,
                    "sbl_adjustments_shares": 0,
                    "sbl_inventory_change_shares": 0,
                    "sbl_current_balance_shares": 1000,
                    "net_sbl_flow_shares": 100,
                    "sbl_short_pressure_ratio": 0.1,
                    "observation_status": "complete",
                    "decision_usable_from": "next_trading_day_only",
                }
            ]

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            args = SimpleNamespace(
                context=None,
                source="finmind",
                dataset="sbl-short-pressure-four-digit",
                product="TAIWAN-SBL-SHORT-PRESSURE",
                start="2010-01-04",
                end="2010-02-02",
                dry_run=False,
            )
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli,
                        "request_finmind_sbl_short_pressure",
                        side_effect=rows_for,
                    ) as request,
                ):
                    first, first_exit = market_cli.command_data_sync(args)
                self.assertEqual(first_exit, 0)
                self.assertEqual(request.call_count, 2)
                self.assertEqual(first["data"]["snapshot_count"], 2)
                self.assertEqual(first["data"]["reused_snapshot_count"], 0)

                with patch.object(
                    market_cli,
                    "request_finmind_sbl_short_pressure",
                    side_effect=AssertionError("completed SBL chunk must be reused"),
                ):
                    second, second_exit = market_cli.command_data_sync(args)
            finally:
                market_cli.DATA_ROOT = original_root

        self.assertEqual(second_exit, 0)
        self.assertEqual(second["data"]["snapshot_count"], 2)
        self.assertEqual(second["data"]["reused_snapshot_count"], 2)

    def test_finmind_sbl_short_pressure_public_sync_records_empty_holiday_chunk(self) -> None:
        def rows_for(_token, chunk_start, _chunk_end):
            if chunk_start == date(2010, 1, 4):
                return []
            return [
                {
                    "date": chunk_start.isoformat(),
                    "market": "TAIWAN_MIXED",
                    "scope": "numeric_four_digit_sbl_short_pressure",
                    "eligible_security_count": 100,
                    "sbl_short_sales_shares": 100,
                    "sbl_returns_shares": 0,
                    "sbl_adjustments_shares": 0,
                    "sbl_inventory_change_shares": 0,
                    "sbl_current_balance_shares": 1000,
                    "net_sbl_flow_shares": 100,
                    "sbl_short_pressure_ratio": 0.1,
                    "observation_status": "complete",
                    "decision_usable_from": "next_trading_day_only",
                }
            ]

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            args = SimpleNamespace(
                context=None,
                source="finmind",
                dataset="sbl-short-pressure-four-digit",
                product="TAIWAN-SBL-SHORT-PRESSURE",
                start="2010-01-04",
                end="2010-02-02",
                dry_run=False,
            )
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli,
                        "request_finmind_sbl_short_pressure",
                        side_effect=rows_for,
                    ),
                ):
                    first, first_exit = market_cli.command_data_sync(args)
                status, status_exit = market_cli.command_data_status(
                    SimpleNamespace(
                        context=None,
                        product="TAIWAN-SBL-SHORT-PRESSURE",
                    )
                )
                with patch.object(
                    market_cli,
                    "request_finmind_sbl_short_pressure",
                    side_effect=AssertionError("holiday marker must be reused"),
                ):
                    second, second_exit = market_cli.command_data_sync(args)
            finally:
                market_cli.DATA_ROOT = original_root

        self.assertEqual(first_exit, 0)
        self.assertEqual(first["data"]["record_count"], 1)
        self.assertEqual(first["data"]["snapshot_count"], 2)
        self.assertEqual(status_exit, 0)
        self.assertEqual(status["data"]["data_start"], "2010-02-01")
        self.assertEqual(status["data"]["data_end"], "2010-02-01")
        self.assertEqual(second_exit, 0)
        self.assertEqual(second["data"]["reused_snapshot_count"], 2)

    def test_finmind_total_margin_money_public_sync_records_two_thousand_twd_rounding_difference(self) -> None:
        provider_rows = [
            {
                "date": "2005-05-16",
                "name": "MarginPurchaseMoney",
                "TodayBalance": 1148000,
                "YesBalance": 1000000,
                "buy": 300000,
                "sell": 100000,
                "Return": 50000,
            },
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli.market_sources.urllib.request,
                        "urlopen",
                        return_value=FakeHttpResponse(
                            json.dumps({"data": provider_rows}).encode("utf-8")
                        ),
                    ),
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="total-margin-purchase-money",
                            product="TAIWAN-TOTAL-MARGIN-PURCHASE-MONEY",
                            start="2005-05-16",
                            end="2005-05-16",
                            dry_run=False,
                        )
                    )
                artifact_row = json.loads(
                    Path(envelope["data"]["artifact"]).read_text(encoding="utf-8")
                )
            finally:
                market_cli.DATA_ROOT = original_root

        self.assertEqual(exit_code, 0)
        self.assertEqual(artifact_row["accounting_difference_twd"], -2000)
        self.assertEqual(artifact_row["daily_margin_growth"], 0.148)
        self.assertEqual(envelope["data"]["accounting_identity_tolerance_twd"], 2000)
        self.assertTrue(envelope["data"]["research_only"])
        self.assertFalse(envelope["data"]["qualification_eligible"])
        self.assertEqual(envelope["data"]["paper_effect"], "none")
        self.assertEqual(envelope["data"]["live_effect"], "none")

    def test_finmind_total_margin_money_public_sync_rejects_difference_above_two_thousand_twd(self) -> None:
        provider_rows = [
            {
                "date": "2005-05-16",
                "name": "MarginPurchaseMoney",
                "TodayBalance": 1147999,
                "YesBalance": 1000000,
                "buy": 300000,
                "sell": 100000,
                "Return": 50000,
            },
            {
                "date": "2005-05-17",
                "name": "MarginPurchaseMoney",
                "TodayBalance": 1145000,
                "YesBalance": 1000000,
                "buy": 300000,
                "sell": 100000,
                "Return": 50000,
            },
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with (
                    patch.dict(os.environ, {"FINMIND_TOKEN": "secret"}, clear=False),
                    patch.object(
                        market_cli.market_sources.urllib.request,
                        "urlopen",
                        return_value=FakeHttpResponse(
                            json.dumps({"data": provider_rows}).encode("utf-8")
                        ),
                    ),
                    self.assertRaises(market_cli.CliError) as raised,
                ):
                    market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="finmind",
                            dataset="total-margin-purchase-money",
                            product="TAIWAN-TOTAL-MARGIN-PURCHASE-MONEY",
                            start="2005-05-16",
                            end="2005-05-17",
                            dry_run=False,
                        )
                    )
            finally:
                market_cli.DATA_ROOT = original_root

        self.assertEqual(raised.exception.error_code, "total_margin_accounting_identity_invalid")
        self.assertEqual(raised.exception.details["violation_count"], 2)
        self.assertEqual(raised.exception.details["maximum_absolute_difference_twd"], 5000)
        self.assertEqual(raised.exception.details["tolerance_twd"], 2000)

    def test_twse_market_breadth_sync_reuses_completed_monthly_chunks(self) -> None:
        def rows_for(start_date, _end_date):
            return [
                {
                    "date": start_date.isoformat(),
                    "market": "TWSE",
                    "scope": "stocks",
                    "advances": 500,
                    "advance_limits": 0,
                    "declines": 500,
                    "decline_limits": 0,
                    "unchanged": 0,
                    "no_trade": 0,
                    "no_comparison": 0,
                    "observation_status": "complete",
                    "decision_usable_from": "next_trading_day_only",
                }
            ]

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            args = SimpleNamespace(
                context=None,
                source="twse",
                dataset="market-breadth",
                product="TWSE-BREADTH",
                start="2016-01-31",
                end="2016-02-01",
                dry_run=False,
            )
            try:
                with patch.object(
                    market_cli,
                    "request_twse_market_breadth",
                    side_effect=rows_for,
                ) as request:
                    first, first_exit = market_cli.command_data_sync(args)
                self.assertEqual(first_exit, 0)
                self.assertEqual(request.call_count, 2)
                self.assertEqual(first["data"]["snapshot_count"], 2)
                self.assertEqual(first["data"]["reused_snapshot_count"], 0)

                with patch.object(
                    market_cli,
                    "request_twse_market_breadth",
                    side_effect=AssertionError("completed chunk must be reused"),
                ):
                    second, second_exit = market_cli.command_data_sync(args)
                self.assertEqual(second_exit, 0)
                self.assertEqual(second["data"]["snapshot_count"], 2)
                self.assertEqual(second["data"]["reused_snapshot_count"], 2)
            finally:
                market_cli.DATA_ROOT = original_root

    def test_twse_market_breadth_chunks_preserve_progress_at_seven_day_boundaries(self) -> None:
        ranges = market_cli.twse_breadth_date_ranges(
            date(2016, 3, 1),
            date(2016, 3, 31),
        )

        self.assertEqual(ranges[0], (date(2016, 3, 1), date(2016, 3, 7)))
        self.assertEqual(ranges[-1], (date(2016, 3, 29), date(2016, 3, 31)))
        self.assertEqual(len(ranges), 5)
        self.assertTrue(all((end - start).days <= 6 for start, end in ranges))

    def test_taifex_large_trader_sync_is_read_only_and_visible_through_status(self) -> None:
        rows = []
        for market, product, option_type in (
            ("futures", "TX", None),
            ("options", "TXO", "call"),
            ("options", "TXO", "put"),
        ):
            for trader_scope in ("all_large_traders", "specific_legal_entities"):
                rows.append(
                    {
                        "date": "2022-12-01",
                        "market": market,
                        "product": product,
                        "option_type": option_type,
                        "trader_scope": trader_scope,
                        "contract_scope": "all_contracts",
                        "top5_long_open_interest": 100,
                        "top5_short_open_interest": 90,
                        "top10_long_open_interest": 130,
                        "top10_short_open_interest": 120,
                        "market_open_interest": 500,
                        "observation_status": "complete",
                    }
                )

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with patch.object(
                    market_cli,
                    "request_taifex_large_trader_open_interest",
                    return_value=rows,
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="taifex",
                            dataset="large-trader-open-interest",
                            product="TX-LARGE-TRADER",
                            start="2022-12-01",
                            end="2022-12-01",
                            dry_run=False,
                        )
                    )

                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["dataset"], "LargeTraderOpenInterest")
                self.assertEqual(envelope["data"]["record_count"], 6)
                self.assertTrue(envelope["data"]["read_only"])
                self.assertEqual(envelope["data"]["order_effect"], "none")
                self.assertEqual(envelope["data"]["paper_effect"], "none")
                self.assertEqual(envelope["data"]["live_effect"], "none")

                status, status_exit = market_cli.command_data_status(
                    SimpleNamespace(context=None, product="TX-LARGE-TRADER")
                )
                self.assertEqual(status_exit, 0)
                self.assertEqual(status["data"]["record_count"], 6)
                self.assertEqual(status["data"]["sources"], ["taifex"])
            finally:
                market_cli.DATA_ROOT = original_root

    def test_taifex_put_call_sync_is_immutable_research_only_and_unknown_publication(self) -> None:
        rows = [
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
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            original_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = Path(temp_dir)
            try:
                with patch.object(
                    market_cli,
                    "request_taifex_put_call_ratio",
                    return_value=rows,
                ):
                    envelope, exit_code = market_cli.command_data_sync(
                        SimpleNamespace(
                            context=None,
                            source="taifex",
                            dataset="put-call-ratio",
                            product="TXO-PUT-CALL",
                            start="2022-12-01",
                            end="2022-12-01",
                            dry_run=False,
                        )
                    )

                self.assertEqual(exit_code, 0)
                self.assertEqual(envelope["data"]["dataset"], "PutCallRatio")
                self.assertTrue(envelope["data"]["immutable_snapshot"])
                self.assertTrue(envelope["data"]["research_only"])
                self.assertEqual(envelope["data"]["publication_time_status"], "UNKNOWN")
                self.assertFalse(envelope["data"]["qualification_eligible"])
                self.assertEqual(envelope["data"]["order_effect"], "none")
                self.assertEqual(envelope["data"]["paper_effect"], "none")
                self.assertEqual(envelope["data"]["live_effect"], "none")

                manifest = json.loads(Path(envelope["data"]["manifest"]).read_text(encoding="utf-8"))
                self.assertEqual(manifest["contract_scope"], "monthly_and_weekly_combined")
                self.assertEqual(manifest["publication_time_status"], "UNKNOWN")
                self.assertFalse(manifest["qualification_eligible"])

                status, status_exit = market_cli.command_data_status(
                    SimpleNamespace(context=None, product="TXO-PUT-CALL")
                )
                self.assertEqual(status_exit, 0)
                self.assertEqual(status["data"]["record_count"], 1)
                self.assertEqual(status["data"]["sources"], ["taifex"])
            finally:
                market_cli.DATA_ROOT = original_root

    def test_night_summary_skips_current_incomplete_session(self) -> None:
        rows = [
            {
                "date": trading_day,
                "futures_id": "TMF",
                "contract_date": "202608",
                "open": 43000,
                "max": 43100,
                "min": 42900,
                "close": 43050,
                "volume": 100,
                "settlement_price": 43050,
                "open_interest": 10,
                "trading_session": "after_market",
            }
            for trading_day in ("2026-07-24", "2026-07-27")
        ]
        with (
            patch.object(market_cli, "load_rows", return_value=(rows, [])),
            patch.object(
                market_cli,
                "current_time",
                return_value=datetime(
                    2026,
                    7,
                    24,
                    22,
                    0,
                    tzinfo=market_cli.TAIPEI,
                ),
            ),
        ):
            envelope, exit_code = market_cli.command_summary(
                SimpleNamespace(context=None, product="TMF", session="night")
            )
        self.assertEqual(exit_code, 0)
        self.assertEqual(envelope["data"]["date"], "2026-07-24")
        self.assertEqual(envelope["data"]["source_latest_date"], "2026-07-27")
        self.assertTrue(envelope["data"]["latest_incomplete_session_skipped"])
        self.assertTrue(envelope["data"]["session_complete"])
        self.assertEqual(
            envelope["data"]["session_completed_at"],
            "2026-07-24T05:00:00+08:00",
        )

    def test_night_summary_accepts_monday_exchange_date_on_saturday_morning(self) -> None:
        rows = [
            {
                "date": "2026-07-27",
                "futures_id": "TMF",
                "contract_date": "202608",
                "open": 43000,
                "max": 43100,
                "min": 42900,
                "close": 43050,
                "volume": 100,
                "settlement_price": 43050,
                "open_interest": 10,
                "trading_session": "after_market",
            }
        ]
        with (
            patch.object(market_cli, "load_rows", return_value=(rows, [])),
            patch.object(
                market_cli,
                "current_time",
                return_value=datetime(
                    2026,
                    7,
                    25,
                    5,
                    1,
                    tzinfo=market_cli.TAIPEI,
                ),
            ),
        ):
            envelope, exit_code = market_cli.command_summary(
                SimpleNamespace(context=None, product="TMF", session="night")
            )
        self.assertEqual(exit_code, 0)
        self.assertEqual(envelope["data"]["date"], "2026-07-27")
        self.assertFalse(envelope["data"]["latest_incomplete_session_skipped"])
        self.assertEqual(envelope["data"]["session_completed_at"], "2026-07-25T05:00:00+08:00")

    def test_realtime_quote_is_fresh_read_only_and_contract_explicit(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context = root / "workspace" / "context.yaml"
            context.parent.mkdir(parents=True)
            context.write_text(
                "\n".join(
                    [
                        "mode: paper",
                        "status: active",
                        "realtime_market_data:",
                        "  source: sinopac_shioaji",
                        "  environment: production_market_data",
                        "  read_only_login_approved: true",
                        "  account_queries: false",
                        "  trading: false",
                        "",
                    ]
                ),
                encoding="utf-8",
            )
            output = (
                root
                / "workspace"
                / "data"
                / "market"
                / "realtime"
                / "quote.json"
            )
            contract = SimpleNamespace(code="TMFR1", delivery_month="202608")
            api = SimpleNamespace(
                Contracts=SimpleNamespace(
                    Futures=SimpleNamespace(
                        TMF=SimpleNamespace(TMFR1=contract)
                    )
                ),
                snapshots=lambda contracts, timeout: [
                    SimpleNamespace(
                        code="TMFR1",
                        ts=int(
                            market_cli.datetime.now(market_cli.TAIPEI).timestamp()
                            * 1_000_000_000
                        ),
                        open=22000,
                        high=22020,
                        low=21980,
                        close=22010,
                        average_price=22005,
                        buy_price=22009,
                        buy_volume=3,
                        sell_price=22011,
                        sell_volume=4,
                        volume=1,
                        total_volume=100,
                    )
                ],
            )

            @contextlib.contextmanager
            def session():
                yield api, "1.2.8"

            original_repository = market_cli.REPOSITORY_ROOT
            original_realtime = market_cli.REALTIME_ROOT
            market_cli.REPOSITORY_ROOT = root
            market_cli.REALTIME_ROOT = (
                root / "workspace" / "data" / "market" / "realtime"
            )
            try:
                with patch.object(
                    market_cli,
                    "realtime_market_session",
                    side_effect=session,
                ):
                    envelope, exit_code = market_cli.command_quote(
                        SimpleNamespace(
                            context=str(context),
                            product="TMF",
                            contract="TMFR1",
                            max_age_seconds=15,
                            output=str(output),
                        )
                    )
            finally:
                market_cli.REPOSITORY_ROOT = original_repository
                market_cli.REALTIME_ROOT = original_realtime
        self.assertEqual(exit_code, 0)
        self.assertTrue(envelope["data"]["observation"]["fresh"])
        self.assertEqual(
            envelope["data"]["observation"]["source_timestamp"]["normalization"],
            "unix_epoch",
        )
        self.assertFalse(
            envelope["data"]["observation"]["source_timestamp"][
                "compatibility_repair_applied"
            ]
        )
        self.assertEqual(envelope["data"]["observation"]["contract"], "TMFR1")
        self.assertTrue(envelope["data"]["read_only"])
        self.assertEqual(envelope["data"]["order_effect"], "none")
        self.assertFalse(envelope["data"]["portfolio_decision"])
        self.assertRegex(envelope["evidence"][0]["sha256"], r"^[a-f0-9]{64}$")

    def test_session_evidence_historical_rehearsal_is_bounded_to_seven_days(self) -> None:
        now_value = datetime(2026,7,30,14,15,tzinfo=market_cli.TAIPEI)
        self.assertTrue(
            market_cli.session_evidence_historical_scope(
                date(2026,7,23), now_value, True
            )
        )
        with self.assertRaises(market_cli.CliError) as raised:
            market_cli.session_evidence_historical_scope(
                date(2026,7,22), now_value, True
            )
        self.assertEqual(
            raised.exception.error_code,
            "session_evidence_rehearsal_date_invalid",
        )
        with self.assertRaises(market_cli.CliError) as current_only:
            market_cli.session_evidence_historical_scope(
                date(2026,7,29), now_value, False
            )
        self.assertEqual(
            current_only.exception.error_code,
            "session_evidence_date_not_current",
        )

    def test_realtime_quote_returns_stale_artifact_status(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context = root / "workspace" / "context.yaml"
            context.parent.mkdir(parents=True)
            context.write_text(
                "\n".join(
                    [
                        "mode: paper",
                        "status: active",
                        "realtime_market_data:",
                        "  source: sinopac_shioaji",
                        "  environment: production_market_data",
                        "  read_only_login_approved: true",
                        "  account_queries: false",
                        "  trading: false",
                        "",
                    ]
                ),
                encoding="utf-8",
            )
            output = (
                root
                / "workspace"
                / "data"
                / "market"
                / "realtime"
                / "stale.json"
            )
            contract = SimpleNamespace(code="TMFR1", delivery_month="202608")
            stale_time = market_cli.datetime.now(market_cli.TAIPEI) - timedelta(minutes=5)
            api = SimpleNamespace(
                Contracts=SimpleNamespace(
                    Futures=SimpleNamespace(
                        TMF=SimpleNamespace(TMFR1=contract)
                    )
                ),
                snapshots=lambda contracts, timeout: [
                    SimpleNamespace(
                        code="TMFR1",
                        ts=int(stale_time.timestamp() * 1_000_000_000),
                        close=22010,
                    )
                ],
            )

            @contextlib.contextmanager
            def session():
                yield api, "1.2.8"

            original_repository = market_cli.REPOSITORY_ROOT
            original_realtime = market_cli.REALTIME_ROOT
            market_cli.REPOSITORY_ROOT = root
            market_cli.REALTIME_ROOT = (
                root / "workspace" / "data" / "market" / "realtime"
            )
            try:
                with patch.object(
                    market_cli,
                    "realtime_market_session",
                    side_effect=session,
                ):
                    envelope, exit_code = market_cli.command_quote(
                        SimpleNamespace(
                            context=str(context),
                            product="TMF",
                            contract="TMFR1",
                            max_age_seconds=15,
                            output=str(output),
                        )
                    )
            finally:
                market_cli.REPOSITORY_ROOT = original_repository
                market_cli.REALTIME_ROOT = original_realtime
        self.assertEqual(exit_code, 4)
        self.assertEqual(envelope["status"], "stale")
        self.assertFalse(envelope["data"]["observation"]["fresh"])
        self.assertTrue(envelope["warnings"])

    def test_snapshot_timestamp_repairs_only_fresh_taipei_wall_clock_epoch(self) -> None:
        received_at = datetime(2026, 7, 29, 8, 52, 45, tzinfo=market_cli.TAIPEI)
        wall_clock_epoch = int(
            received_at.replace(tzinfo=market_cli.UTC).timestamp() * 1_000_000_000
        )
        observed_at, audit = market_cli.normalize_snapshot_observation(
            wall_clock_epoch,
            received_at=received_at,
            max_age_seconds=15,
        )
        self.assertEqual(observed_at, received_at)
        self.assertEqual(audit["normalization"], "taipei_wall_clock_epoch_repaired")
        self.assertTrue(audit["compatibility_repair_applied"])
        self.assertEqual(audit["offset_seconds"], 28800.0)

        stale_wall_clock_epoch = int(
            (received_at - timedelta(minutes=5))
            .replace(tzinfo=market_cli.UTC)
            .timestamp()
            * 1_000_000_000
        )
        stale_observed_at, stale_audit = market_cli.normalize_snapshot_observation(
            stale_wall_clock_epoch,
            received_at=received_at,
            max_age_seconds=15,
        )
        self.assertEqual(
            stale_observed_at,
            received_at + timedelta(hours=8, minutes=-5),
        )
        self.assertEqual(stale_audit["normalization"], "unix_epoch")
        self.assertFalse(stale_audit["compatibility_repair_applied"])

    def test_realtime_contracts_excludes_rolling_alias_and_maps_canonical_code(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context = root / "workspace" / "context.yaml"
            context.parent.mkdir(parents=True)
            context.write_text(
                "\n".join(
                    [
                        "status: active",
                        "realtime_market_data:",
                        "  source: sinopac_shioaji",
                        "  environment: production_market_data",
                        "  read_only_login_approved: true",
                        "  account_queries: false",
                        "  trading: false",
                        "",
                    ]
                ),
                encoding="utf-8",
            )
            group = [
                SimpleNamespace(
                    code="TMFR1",
                    delivery_month="202608",
                    delivery_date="2026/08/19",
                ),
                SimpleNamespace(
                    code="TMFH6",
                    delivery_month="202608",
                    delivery_date="2026/08/19",
                ),
            ]
            api = SimpleNamespace(
                Contracts=SimpleNamespace(
                    Futures=SimpleNamespace(TMF=group)
                )
            )

            @contextlib.contextmanager
            def session():
                yield api, "1.2.8"

            original_repository = market_cli.REPOSITORY_ROOT
            original_realtime = market_cli.REALTIME_ROOT
            market_cli.REPOSITORY_ROOT = root
            market_cli.REALTIME_ROOT = (
                root / "workspace" / "data" / "market" / "realtime"
            )
            try:
                with patch.object(
                    market_cli,
                    "realtime_market_session",
                    side_effect=session,
                ):
                    envelope, exit_code = market_cli.command_contracts(
                        SimpleNamespace(
                            context=str(context),
                            product="TMF",
                            output=str(
                                market_cli.REALTIME_ROOT / "contracts.json"
                            ),
                        )
                    )
            finally:
                market_cli.REPOSITORY_ROOT = original_repository
                market_cli.REALTIME_ROOT = original_realtime
        self.assertEqual(exit_code, 0)
        self.assertEqual(len(envelope["data"]["contracts"]), 1)
        self.assertEqual(envelope["data"]["contracts"][0]["code"], "TMFH6")
        self.assertEqual(
            envelope["data"]["contracts"][0]["canonical_contract"],
            "TMF202608",
        )

    def test_official_tmf_margin_parses_ordered_amounts_without_strategy_decision(self) -> None:
        document = """
        <html><body>
        <table>
          <tr><th>商品別</th><th>結算保證金</th><th>維持保證金</th><th>原始保證金</th></tr>
          <tr><td>微型臺指期貨</td><td>23,550</td><td>24,400</td><td>31,800</td></tr>
        </table>
        <div>更新日期：2026/07/06</div>
        </body></html>
        """
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context = root / "workspace" / "context.yaml"
            context.parent.mkdir(parents=True)
            context.write_text("status: active\n", encoding="utf-8")
            output = (
                root
                / "workspace"
                / "data"
                / "market"
                / "taifex"
                / "margins"
                / "tmf.json"
            )
            originals = (
                market_cli.REPOSITORY_ROOT,
                market_cli.TAIFEX_MARGIN_ROOT,
            )
            market_cli.REPOSITORY_ROOT = root
            market_cli.TAIFEX_MARGIN_ROOT = (
                root / "workspace" / "data" / "market" / "taifex" / "margins"
            )
            try:
                with patch.object(
                    market_cli,
                    "request_taifex_index_margin",
                    return_value=document,
                ):
                    envelope, exit_code = market_cli.command_margin(
                        SimpleNamespace(
                            context=str(context),
                            product="TMF",
                            output=str(output),
                        )
                    )
            finally:
                (
                    market_cli.REPOSITORY_ROOT,
                    market_cli.TAIFEX_MARGIN_ROOT,
                ) = originals
        self.assertEqual(exit_code, 0)
        self.assertEqual(envelope["data"]["initial_margin_twd"], 31800)
        self.assertEqual(envelope["data"]["maintenance_margin_twd"], 24400)
        self.assertEqual(envelope["data"]["clearing_margin_twd"], 23550)
        self.assertEqual(envelope["data"]["source_updated_date"], "2026-07-06")
        self.assertFalse(envelope["data"]["strategy_decision"])
        self.assertFalse(envelope["data"]["account_specific_broker_add_on_included"])

    def test_complete_day_kbars_uniquely_repairs_taipei_wall_clock_epoch(self) -> None:
        trading_date = date(2026, 7, 30)

        aggregate = market_cli.aggregate_complete_day_kbars(
            complete_day_kbars(trading_date, start_minute=45),
            trading_date=trading_date,
        )

        self.assertEqual(aggregate["bar_count"], 300)
        self.assertEqual(aggregate["bar_coverage"], "complete")
        self.assertEqual(
            aggregate["first_bar_at"],
            "2026-07-30T08:45:00+08:00",
        )
        self.assertEqual(
            aggregate["last_bar_at"],
            "2026-07-30T13:44:00+08:00",
        )
        self.assertEqual(
            aggregate["timestamp_normalizations"],
            ["taipei_wall_clock_epoch_repaired"],
        )
        self.assertRegex(aggregate["bars_sha256"], r"^[a-f0-9]{64}$")

        end_labeled = market_cli.aggregate_complete_day_kbars(
            complete_day_kbars(trading_date),
            trading_date=trading_date,
        )
        self.assertEqual(end_labeled["bar_count"], 300)
        self.assertEqual(end_labeled["first_bar_at"], "2026-07-30T08:45:00+08:00")
        self.assertEqual(end_labeled["last_bar_at"], "2026-07-30T13:44:00+08:00")
        self.assertEqual(
            end_labeled["timestamp_normalizations"],
            ["taipei_wall_clock_epoch_repaired_bar_end"],
        )

        ambiguous = complete_day_kbars(trading_date, start_minute=45)
        end_tail = complete_day_kbars(trading_date)
        for field in ambiguous:
            ambiguous[field].append(end_tail[field][-1])
        with self.assertRaises(market_cli.CliError) as ambiguous_error:
            market_cli.aggregate_complete_day_kbars(
                ambiguous,
                trading_date=trading_date,
            )
        self.assertEqual(
            ambiguous_error.exception.error_code,
            "day_session_timestamp_mapping_invalid",
        )

        with self.assertRaises(market_cli.CliError) as shifted:
            market_cli.aggregate_complete_day_kbars(
                complete_day_kbars(trading_date, start_minute=47),
                trading_date=trading_date,
            )
        self.assertEqual(
            shifted.exception.error_code,
            "day_session_timestamp_mapping_invalid",
        )
        shifted_coverage = shifted.exception.details["candidate_coverage"][
            "taipei_wall_clock_epoch_repaired_bar_end"
        ]
        self.assertEqual(shifted_coverage["missing_index"], 0)
        self.assertFalse(shifted_coverage["before_window"])
        self.assertTrue(shifted_coverage["after_window"])

        one_missing = complete_day_kbars(trading_date, start_minute=45)
        for values in one_missing.values():
            values.pop(120)
        bounded = market_cli.aggregate_complete_day_kbars(
            one_missing,
            trading_date=trading_date,
            maximum_missing_bars=1,
        )
        self.assertEqual(bounded["bar_count"], 299)
        self.assertEqual(bounded["bar_coverage"], "bounded_sparse")
        self.assertEqual(bounded["first_bar_at"], "2026-07-30T08:45:00+08:00")
        self.assertEqual(bounded["last_bar_at"], "2026-07-30T13:44:00+08:00")

        end_one_missing = complete_day_kbars(trading_date)
        for values in end_one_missing.values():
            values.pop(120)
        end_bounded = market_cli.aggregate_complete_day_kbars(
            end_one_missing,
            trading_date=trading_date,
            maximum_missing_bars=1,
        )
        self.assertEqual(end_bounded["bar_count"], 299)
        self.assertEqual(end_bounded["bar_coverage"], "bounded_sparse")
        self.assertEqual(
            end_bounded["timestamp_normalizations"],
            ["taipei_wall_clock_epoch_repaired_bar_end"],
        )

        two_missing = complete_day_kbars(trading_date, start_minute=45)
        for values in two_missing.values():
            values.pop(121)
            values.pop(120)
        with self.assertRaises(market_cli.CliError):
            market_cli.aggregate_complete_day_kbars(
                two_missing,
                trading_date=trading_date,
                maximum_missing_bars=1,
            )

        boundary_missing = complete_day_kbars(trading_date, start_minute=45)
        for values in boundary_missing.values():
            values.pop(0)
        with self.assertRaises(market_cli.CliError):
            market_cli.aggregate_complete_day_kbars(
                boundary_missing,
                trading_date=trading_date,
                maximum_missing_bars=1,
            )

        close_boundary_missing = complete_day_kbars(trading_date, start_minute=45)
        for values in close_boundary_missing.values():
            values.pop()
        with self.assertRaises(market_cli.CliError):
            market_cli.aggregate_complete_day_kbars(
                close_boundary_missing,
                trading_date=trading_date,
                maximum_missing_bars=1,
            )

        incomplete = complete_day_kbars(trading_date, start_minute=45)
        for values in incomplete.values():
            values.pop()
        with self.assertRaises(market_cli.CliError) as raised:
            market_cli.aggregate_complete_day_kbars(
                incomplete,
                trading_date=trading_date,
            )
        self.assertEqual(
            raised.exception.error_code,
            "day_session_timestamp_mapping_invalid",
        )

        sparse = complete_day_kbars(trading_date, start_minute=45)
        sparse = {key: values[::10] for key, values in sparse.items()}
        traded = market_cli.aggregate_complete_day_kbars(
            sparse,
            trading_date=trading_date,
            require_complete=False,
        )
        self.assertEqual(traded["bar_count"], 30)
        self.assertEqual(traded["bar_coverage"], "traded_bars")
        self.assertEqual(traded["first_bar_at"], "2026-07-30T08:45:00+08:00")
        self.assertEqual(traded["last_bar_at"], "2026-07-30T13:35:00+08:00")
        night_at=datetime.combine(trading_date,datetime.min.time(),tzinfo=market_cli.TAIPEI).replace(hour=1)
        night_raw={"ts":[int(night_at.replace(tzinfo=market_cli.UTC).timestamp()*1_000_000_000)],
                   "Open":[21900.0],"High":[21902.0],"Low":[21898.0],"Close":[21901.0],"Volume":[1],"Amount":[1]}
        mixed=combined_kbars(sparse,night_raw)
        with self.assertRaises(market_cli.CliError):
            market_cli.aggregate_complete_day_kbars(mixed,trading_date=trading_date,require_complete=False)
        inherited=market_cli.aggregate_complete_day_kbars(mixed,trading_date=trading_date,require_complete=False,
                                                          required_normalization="taipei_wall_clock_epoch_repaired")
        self.assertEqual(inherited["bar_count"],30)
        self.assertEqual(inherited["first_bar_at"], "2026-07-30T08:45:00+08:00")
        end_sparse = complete_day_kbars(trading_date)
        end_sparse = {key: values[::10] for key, values in end_sparse.items()}
        end_inherited = market_cli.aggregate_complete_day_kbars(
            combined_kbars(end_sparse, night_raw),
            trading_date=trading_date,
            require_complete=False,
            required_normalization="taipei_wall_clock_epoch_repaired_bar_end",
        )
        self.assertEqual(end_inherited["bar_count"], 30)
        self.assertEqual(end_inherited["first_bar_at"], "2026-07-30T08:45:00+08:00")
        self.assertEqual(
            end_inherited["timestamp_normalizations"],
            ["taipei_wall_clock_epoch_repaired_bar_end"],
        )

    def test_finmind_sync_preserves_same_range_snapshots_and_latest_wins(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            data_root = root / "workspace" / "data" / "market"
            first_rows = [{**SAMPLE_ROWS[0], "close": 22001}]
            second_rows = [{**SAMPLE_ROWS[0], "close": 22999}]
            args = SimpleNamespace(
                context=None,
                source="finmind",
                dataset="futures-daily",
                product="TX",
                start="2026-06-01",
                end="2026-06-01",
                dry_run=False,
            )
            original_repository = market_cli.REPOSITORY_ROOT
            original_data_root = market_cli.DATA_ROOT
            market_cli.REPOSITORY_ROOT = root
            market_cli.DATA_ROOT = data_root
            try:
                with patch.dict(
                    os.environ,
                    {"FINMIND_TOKEN": "test-only"},
                    clear=False,
                ), patch.object(
                    market_cli,
                    "request_finmind_futures_daily",
                    side_effect=[first_rows, second_rows],
                ):
                    first, _ = market_cli.command_data_sync(args)
                    second, _ = market_cli.command_data_sync(args)
                loaded_rows, evidence = market_cli.load_rows("TX")
            finally:
                market_cli.REPOSITORY_ROOT = original_repository
                market_cli.DATA_ROOT = original_data_root

        self.assertNotEqual(first["data"]["artifact"], second["data"]["artifact"])
        self.assertNotEqual(first["data"]["manifest"], second["data"]["manifest"])
        self.assertEqual(loaded_rows[0]["close"], 22999)
        self.assertEqual(
            len([item for item in evidence if item["type"] == "manifest"]),
            2,
        )
        self.assertEqual(
            len([item for item in evidence if item["type"] == "dataset"]),
            2,
        )

    def test_load_rows_relocates_cross_platform_snapshot_paths(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            data_root = Path(temp_dir) / "workspace" / "data" / "market"
            product_root = (
                data_root / "finmind" / "TaiwanFuturesDaily" / "TX"
            )
            product_root.mkdir(parents=True)
            data_path = product_root / "snapshot.jsonl"
            data_path.write_text(
                json.dumps(SAMPLE_ROWS[0], sort_keys=True) + "\n",
                encoding="utf-8",
            )
            data_hash = hashlib.sha256(data_path.read_bytes()).hexdigest()
            manifest_path = product_root / "snapshot.manifest.json"
            manifest_path.write_text(
                json.dumps(
                    {
                        "data_start": SAMPLE_ROWS[0]["date"],
                        "data_end": SAMPLE_ROWS[0]["date"],
                        "record_count": 1,
                        "sessions": ["position"],
                        "data_path": r"C:\source\workspace\data\snapshot.jsonl",
                        "sha256": data_hash,
                    }
                ),
                encoding="utf-8",
            )
            (product_root / "latest-index.json").write_text(
                json.dumps(
                    {
                        "snapshots": [
                            {
                                "manifest_path": r"C:\source\workspace\data\snapshot.manifest.json"
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            original_data_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = data_root
            try:
                loaded_rows, evidence = market_cli.load_rows("TX")
            finally:
                market_cli.DATA_ROOT = original_data_root

        self.assertEqual(loaded_rows, [SAMPLE_ROWS[0]])
        self.assertEqual(
            len([item for item in evidence if item["type"] == "dataset"]),
            1,
        )

    def test_session_evidence_retries_only_bounded_data_dependency(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            data_root = root / "workspace" / "data" / "market"
            context = root / "workspace" / "context.yaml"
            context.parent.mkdir(parents=True)
            context.write_text(
                "\n".join(
                    [
                        "status: active",
                        "realtime_market_data:",
                        "  source: sinopac_shioaji",
                        "  environment: production_market_data",
                        "  read_only_login_approved: true",
                        "  account_queries: false",
                        "  trading: false",
                        "  subscribe_trade: false",
                        "",
                    ]
                ),
                encoding="utf-8",
            )
            near = SimpleNamespace(
                code="TMFH6",
                delivery_month="202608",
                delivery_date="2026/08/19",
            )
            next_contract = SimpleNamespace(
                code="TMFI6",
                delivery_month="202609",
                delivery_date="2026/09/16",
            )
            group = SimpleNamespace(TMFH6=near, TMFI6=next_contract)
            sparse_next = complete_day_kbars(date(2026, 7, 30), close_offset=10)
            sparse_next = {key: values[::10] for key, values in sparse_next.items()}
            night_at=datetime(2026,7,30,1,0,tzinfo=market_cli.TAIPEI)
            sparse_next=combined_kbars(sparse_next,{"ts":[int(night_at.replace(tzinfo=market_cli.UTC).timestamp()*1_000_000_000)],
                "Open":[21900.0],"High":[21902.0],"Low":[21898.0],"Close":[21901.0],"Volume":[1],"Amount":[1]})
            kbars_calls = [
                {key: values[:-1] for key, values in complete_day_kbars(date(2026, 7, 30), start_minute=45).items()},
                complete_day_kbars(date(2026, 7, 30)),
                sparse_next,
            ]
            api = SimpleNamespace(
                Contracts=SimpleNamespace(
                    Futures=SimpleNamespace(TMF=group)
                ),
                kbars=lambda *args, **kwargs: kbars_calls.pop(0),
            )

            @contextlib.contextmanager
            def session():
                yield api, "1.2.8"

            originals = (market_cli.REPOSITORY_ROOT, market_cli.DATA_ROOT)
            market_cli.REPOSITORY_ROOT = root
            market_cli.DATA_ROOT = data_root
            try:
                with patch.object(
                    market_cli,
                    "realtime_market_session",
                    side_effect=session,
                ), patch.object(
                    market_cli,
                    "current_time",
                    return_value=datetime(
                        2026,
                        7,
                        30,
                        14,
                        15,
                        tzinfo=market_cli.TAIPEI,
                    ),
                ):
                    envelope, exit_code = market_cli.command_session_evidence(
                        SimpleNamespace(
                            context=str(context),
                            product="TMF",
                            date="2026-07-30",
                            near_contract="TMFH6",
                            next_contract="TMFI6",
                            max_attempts=3,
                            retry_interval_seconds=0,
                            output=str(
                                data_root
                                / "session-evidence"
                                / "test.json"
                            ),
                        )
                    )
                    artifact = data_root / "session-evidence" / "test.json"
                    artifact.parent.mkdir(parents=True, exist_ok=True)
                    artifact.write_text(json.dumps(envelope), encoding="utf-8")
                    loaded, loaded_path, loaded_hash = market_cli.load_session_evidence_artifact(
                        str(artifact),
                        product="TMF",
                        trading_date="2026-07-30",
                    )
                    self.assertEqual(loaded["data"]["contracts"][0]["first_bar_at"], "2026-07-30T08:45:00+08:00")
                    self.assertEqual(loaded["data"]["contracts"][0]["last_bar_at"], "2026-07-30T13:44:00+08:00")
                    self.assertEqual(loaded["data"]["contracts"][0]["bar_count"], 300)
                    self.assertEqual(loaded["data"]["contracts"][0]["bar_coverage"], "complete")
                    self.assertEqual(
                        loaded["data"]["contracts"][0]["timestamp_normalizations"],
                        ["taipei_wall_clock_epoch_repaired_bar_end"],
                    )
                    self.assertEqual(loaded["data"]["contracts"][1]["bar_count"], 30)
                    self.assertEqual(loaded["data"]["contracts"][1]["bar_coverage"], "traded_bars")
                    self.assertEqual(loaded_path, artifact.resolve())
                    self.assertRegex(loaded_hash, r"^[a-f0-9]{64}$")
                    complete_near = market_cli.aggregate_complete_day_kbars(
                        complete_day_kbars(date(2026, 7, 30), start_minute=45),
                        trading_date=date(2026, 7, 30),
                    )

                    def two_gaps(value):
                        bars = value["data"]["contracts"][0]["bars"]
                        bars.pop(121)
                        bars.pop(120)

                    def missing_open(value):
                        value["data"]["contracts"][0]["bars"].pop(0)

                    def missing_close(value):
                        value["data"]["contracts"][0]["bars"].pop()

                    def duplicate(value):
                        bars = value["data"]["contracts"][0]["bars"]
                        bars.pop(200)
                        bars[121]["timestamp"] = bars[120]["timestamp"]

                    def reverse(value):
                        bars = value["data"]["contracts"][0]["bars"]
                        bars.pop(200)
                        bars[120], bars[121] = bars[121], bars[120]

                    def outside_grid(value):
                        bars = value["data"]["contracts"][0]["bars"]
                        bars.pop(200)
                        bars[120]["timestamp"] = "2026-07-30T13:45:00+08:00"

                    for name, mutate in (
                        ("two_gaps", two_gaps),
                        ("missing_open", missing_open),
                        ("missing_close", missing_close),
                        ("duplicate", duplicate),
                        ("reverse", reverse),
                        ("outside_grid", outside_grid),
                    ):
                        with self.subTest(name=name):
                            invalid_near = copy.deepcopy(envelope)
                            invalid_near["data"]["contracts"][0].update(
                                copy.deepcopy(complete_near)
                            )
                            invalid_near["data"]["contracts"][0]["bar_coverage"] = (
                                "bounded_sparse"
                            )
                            mutate(invalid_near)
                            refresh_session_evidence_hashes(invalid_near)
                            artifact.write_text(json.dumps(invalid_near), encoding="utf-8")
                            with self.assertRaises(market_cli.CliError):
                                market_cli.load_session_evidence_artifact(
                                    str(artifact),
                                    product="TMF",
                                    trading_date="2026-07-30",
                                )
                    invalid=json.loads(json.dumps(envelope));next_item=invalid["data"]["contracts"][1]
                    next_item.update(bars=[{}],bar_count=1,first_bar_at=None,last_bar_at=None)
                    next_item["bars_sha256"]=hashlib.sha256(json.dumps(next_item["bars"],ensure_ascii=False,separators=(",",":"),sort_keys=True).encode()).hexdigest()
                    pair=[{key:item[key] for key in ("code","delivery_month","canonical_contract","bar_count","bar_coverage","first_bar_at","last_bar_at","open","high","low","close","volume","bars_sha256")} for item in invalid["data"]["contracts"]]
                    invalid["data"]["session_sha256"]=hashlib.sha256(json.dumps(pair,ensure_ascii=False,separators=(",",":"),sort_keys=True).encode()).hexdigest()
                    artifact.write_text(json.dumps(invalid),encoding="utf-8")
                    with self.assertRaises(market_cli.CliError):
                        market_cli.load_session_evidence_artifact(str(artifact),product="TMF",trading_date="2026-07-30")
            finally:
                (
                    market_cli.REPOSITORY_ROOT,
                    market_cli.DATA_ROOT,
                ) = originals

        self.assertEqual(exit_code, 0)
        self.assertEqual(envelope["data"]["attempts"][0]["result"], "retryable_failure")
        self.assertEqual(envelope["data"]["attempts"][1]["result"], "complete")
        self.assertEqual(envelope["data"]["maximum_attempts"], 3)
        self.assertTrue(envelope["data"]["read_only"])
        self.assertEqual(envelope["data"]["order_effect"], "none")

    def test_opening_observation_uses_only_completed_0846_bar(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            data_root = root / "workspace" / "data" / "market"
            context = root / "workspace" / "context.yaml"
            context.parent.mkdir(parents=True)
            context.write_text(
                "status: active\nrealtime_market_data:\n  source: sinopac_shioaji\n  environment: production_market_data\n  read_only_login_approved: true\n  account_queries: false\n  trading: false\n  subscribe_trade: false\n",
                encoding="utf-8",
            )
            contract = SimpleNamespace(code="TMFR1", delivery_month="202608", delivery_date="2026/08/19")
            api = SimpleNamespace(
                Contracts=SimpleNamespace(Futures=SimpleNamespace(TMF=SimpleNamespace(TMFR1=contract))),
                kbars=lambda *_args, **_kwargs: complete_day_kbars(date(2026, 7, 30), close_offset=3),
            )

            @contextlib.contextmanager
            def session():
                yield api, "1.2.8"

            originals = (
                market_cli.REPOSITORY_ROOT,
                market_cli.DATA_ROOT,
                market_cli.REALTIME_ROOT,
            )
            market_cli.REPOSITORY_ROOT = root
            market_cli.DATA_ROOT = data_root
            market_cli.REALTIME_ROOT = data_root / "realtime"
            try:
                with patch.object(market_cli, "realtime_market_session", side_effect=session), patch.object(
                    market_cli,
                    "current_time",
                    return_value=datetime(2026, 7, 30, 8, 47, tzinfo=market_cli.TAIPEI),
                ):
                    envelope, exit_code = market_cli.command_opening_observation(
                        SimpleNamespace(
                            context=str(context), product="TMF", contract="TMFR1", date="2026-07-30",
                            output=str(data_root / "realtime" / "agent-paper-opening.json"),
                        )
                    )
            finally:
                (
                    market_cli.REPOSITORY_ROOT,
                    market_cli.DATA_ROOT,
                    market_cli.REALTIME_ROOT,
                ) = originals

        self.assertEqual(exit_code, 0)
        self.assertEqual(envelope["data"]["observed_at"], "2026-07-30T08:46:00+08:00")
        self.assertEqual(envelope["data"]["delivery_month"], "202608")
        self.assertEqual(envelope["data"]["close"], 22004.0)
        self.assertTrue(envelope["data"]["completed"])
        self.assertTrue(envelope["data"]["read_only"])
        self.assertEqual(envelope["data"]["order_effect"], "none")

    def test_opening_window_returns_only_bars_through_0900(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            data_root = root / "workspace" / "data" / "market"
            context = root / "workspace" / "context.yaml"
            context.parent.mkdir(parents=True)
            context.write_text(
                "status: active\nrealtime_market_data:\n  source: sinopac_shioaji\n  environment: production_market_data\n  read_only_login_approved: true\n  account_queries: false\n  trading: false\n  subscribe_trade: false\n",
                encoding="utf-8",
            )
            contract = SimpleNamespace(code="TXFK6", delivery_month="202611", delivery_date="2026/11/18")
            api = SimpleNamespace(
                Contracts=SimpleNamespace(Futures=SimpleNamespace(TXF=SimpleNamespace(TXFK6=contract))),
                kbars=lambda *_args, **_kwargs: complete_day_kbars(date(2026, 11, 5)),
            )

            @contextlib.contextmanager
            def session():
                yield api, "1.2.8"

            originals = (market_cli.REPOSITORY_ROOT, market_cli.DATA_ROOT, market_cli.REALTIME_ROOT)
            market_cli.REPOSITORY_ROOT = root
            market_cli.DATA_ROOT = data_root
            market_cli.REALTIME_ROOT = data_root / "realtime"
            try:
                with patch.object(market_cli, "realtime_market_session", side_effect=session), patch.object(
                    market_cli, "current_time", return_value=datetime(2026, 11, 5, 9, 1, 2, tzinfo=market_cli.TAIPEI)
                ), patch.object(market_cli, "resolve_futures_contract", return_value=contract):
                    envelope, exit_code = market_cli.command_opening_window(
                        SimpleNamespace(
                            context=str(context), product="TX", contract="TXFK6", date="2026-11-05", through="09:00",
                            output=str(data_root / "realtime" / "tx-opening-window-2026-11-05.json"),
                        )
                    )
            finally:
                market_cli.REPOSITORY_ROOT, market_cli.DATA_ROOT, market_cli.REALTIME_ROOT = originals

        self.assertEqual(exit_code, 0)
        data = envelope["data"]
        self.assertEqual(envelope["command"], "opening-window")
        self.assertEqual(data["bar_count"], 15)
        self.assertEqual(data["first_bar_at"], "2026-11-05T08:46:00+08:00")
        self.assertEqual(data["last_bar_at"], "2026-11-05T09:00:00+08:00")
        self.assertEqual(data["bars"][0]["open"], 22000.0)
        self.assertEqual(data["bars"][-1]["close"], 22000.0 + 14 / 100 + 1)
        self.assertEqual(data["canonical_contract"], "TXF202611")
        self.assertEqual(data["bar_label"], "minute_end")
        self.assertTrue(data["read_only"])
        self.assertFalse(data["account_queries"])
        self.assertEqual(data["order_effect"], "none")

    def test_opening_window_names_the_step_and_class_of_an_unexpected_failure(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            data_root = root / "workspace" / "data" / "market"
            context = root / "workspace" / "context.yaml"
            context.parent.mkdir(parents=True)
            context.write_text(
                "status: active\nrealtime_market_data:\n  source: sinopac_shioaji\n  environment: production_market_data\n  read_only_login_approved: true\n  account_queries: false\n  trading: false\n  subscribe_trade: false\n",
                encoding="utf-8",
            )
            contract = SimpleNamespace(code="TXFK6", delivery_month="202611", delivery_date="2026/11/18")

            def kbars(*_args, **_kwargs):
                raise AttributeError("PRIVATE sdk message")

            @contextlib.contextmanager
            def session():
                yield SimpleNamespace(kbars=kbars), "1.2.8"

            originals = (market_cli.REPOSITORY_ROOT, market_cli.DATA_ROOT, market_cli.REALTIME_ROOT)
            market_cli.REPOSITORY_ROOT = root
            market_cli.DATA_ROOT = data_root
            market_cli.REALTIME_ROOT = data_root / "realtime"
            try:
                with patch.object(market_cli, "realtime_market_session", side_effect=session), patch.object(
                    market_cli, "current_time", return_value=datetime(2026, 11, 5, 9, 1, 2, tzinfo=market_cli.TAIPEI)
                ), patch.object(market_cli, "resolve_futures_contract", return_value=contract):
                    with self.assertRaises(market_cli.CliError) as raised:
                        market_cli.command_opening_window(
                            SimpleNamespace(
                                context=str(context), product="TX", contract="TXFK6", date="2026-11-05", through="09:00",
                                output=str(data_root / "realtime" / "tx-opening-window-2026-11-05.json"),
                            )
                        )
            finally:
                market_cli.REPOSITORY_ROOT, market_cli.DATA_ROOT, market_cli.REALTIME_ROOT = originals

        error = raised.exception
        self.assertEqual((error.exit_code, error.error_code), (6, "internal_error"))
        self.assertEqual(error.details, {"failure_stage": "kbars_request", "exception_type": "AttributeError"})
        self.assertNotIn("PRIVATE", error.message)

    def test_opening_window_waits_one_minute_after_the_last_bar(self) -> None:
        values = complete_day_kbars(date(2026, 11, 5))
        with self.assertRaises(market_cli.CliError) as raised:
            market_cli.completed_opening_window(
                values, trading_date=date(2026, 11, 5), evaluated_at=datetime(2026, 11, 5, 9, 0, 59, tzinfo=market_cli.TAIPEI), through=time(9, 0)
            )
        self.assertEqual(raised.exception.error_code, "opening_window_incomplete")

    def test_opening_window_rejects_a_missing_bar(self) -> None:
        values = complete_day_kbars(date(2026, 11, 5))
        for field in values:
            del values[field][5]
        with self.assertRaises(market_cli.CliError) as raised:
            market_cli.completed_opening_window(
                values, trading_date=date(2026, 11, 5), evaluated_at=datetime(2026, 11, 5, 9, 1, tzinfo=market_cli.TAIPEI), through=time(9, 0)
            )
        self.assertEqual(raised.exception.error_code, "opening_window_bar_missing")
        self.assertEqual(raised.exception.details["missing_bars"], ["08:51"])

    def test_opening_window_rejects_a_late_through(self) -> None:
        values = complete_day_kbars(date(2026, 11, 5))
        with self.assertRaises(market_cli.CliError) as raised:
            market_cli.completed_opening_window(
                values, trading_date=date(2026, 11, 5), evaluated_at=datetime(2026, 11, 5, 13, 0, tzinfo=market_cli.TAIPEI), through=time(9, 16)
            )
        self.assertEqual(raised.exception.error_code, "opening_window_through_invalid")

    def test_opening_observation_rejects_bar_before_0847(self) -> None:
        values = complete_day_kbars(date(2026, 7, 30))
        with self.assertRaises(market_cli.CliError) as raised:
            market_cli.completed_opening_observation(
                values,
                trading_date=date(2026, 7, 30),
                evaluated_at=datetime(2026, 7, 30, 8, 46, 59, tzinfo=market_cli.TAIPEI),
            )
        self.assertEqual(raised.exception.error_code, "opening_observation_incomplete")

    def test_opening_observation_deduplicates_the_same_bar_across_timestamp_normalizations(self) -> None:
        trading_date = date(2026, 7, 30)
        unix_source = datetime(2026, 7, 30, 0, 46, tzinfo=market_cli.UTC).timestamp()
        wall_clock_source = datetime(2026, 7, 30, 8, 46, tzinfo=market_cli.UTC).timestamp()
        values = {
            "ts": [unix_source, wall_clock_source],
            "Open": [22000, 22000],
            "High": [22010, 22010],
            "Low": [21990, 21990],
            "Close": [22004, 22004],
            "Volume": [100, 100],
            "Amount": [2200400, 2200400],
        }
        observation = market_cli.completed_opening_observation(
            values,
            trading_date=trading_date,
            evaluated_at=datetime(2026, 7, 30, 8, 47, tzinfo=market_cli.TAIPEI),
        )
        self.assertEqual(observation["observed_at"], "2026-07-30T08:46:00+08:00")
        self.assertEqual(observation["close"], 22004.0)
        self.assertEqual(
            observation["timestamp_normalizations"],
            ["taipei_wall_clock_epoch_repaired", "unix_epoch"],
        )

    def test_opening_observation_rejects_conflicting_bars_across_timestamp_normalizations(self) -> None:
        trading_date = date(2026, 7, 30)
        values = {
            "ts": [
                datetime(2026, 7, 30, 0, 46, tzinfo=market_cli.UTC).timestamp(),
                datetime(2026, 7, 30, 8, 46, tzinfo=market_cli.UTC).timestamp(),
            ],
            "Open": [22000, 22001],
            "High": [22010, 22011],
            "Low": [21990, 21991],
            "Close": [22004, 22005],
            "Volume": [100, 101],
            "Amount": [2200400, 2222505],
        }
        with self.assertRaises(market_cli.CliError) as raised:
            market_cli.completed_opening_observation(
                values,
                trading_date=trading_date,
                evaluated_at=datetime(2026, 7, 30, 8, 47, tzinfo=market_cli.TAIPEI),
            )
        self.assertEqual(raised.exception.error_code, "opening_observation_not_unique")

    def test_opening_observation_uses_authoritative_shioaji_taipei_wall_clock(self) -> None:
        trading_date = date(2026, 7, 30)
        values = {
            "ts": [
                datetime(2026, 7, 30, 0, 46, tzinfo=market_cli.UTC).timestamp(),
                datetime(2026, 7, 30, 8, 46, tzinfo=market_cli.UTC).timestamp(),
            ],
            "Open": [11000, 22000],
            "High": [11010, 22010],
            "Low": [10990, 21990],
            "Close": [11004, 22004],
            "Volume": [50, 100],
            "Amount": [550200, 2200400],
        }
        observation = market_cli.completed_opening_observation(
            values,
            trading_date=trading_date,
            evaluated_at=datetime(2026, 7, 30, 8, 47, tzinfo=market_cli.TAIPEI),
            required_normalization="taipei_wall_clock_epoch_repaired",
        )
        self.assertEqual(observation["open"], 22000.0)
        self.assertEqual(observation["close"], 22004.0)
        self.assertEqual(
            observation["timestamp_normalizations"],
            ["taipei_wall_clock_epoch_repaired"],
        )

    def test_reconciliation_critical_price_mismatch_stops_future_new_risk(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            data_root = root / "workspace" / "data" / "market"
            primary_path = (
                data_root / "session-evidence" / "primary.json"
            )
            primary = {
                "data": {
                    "contracts": [
                        {
                            "code": "TMFH6",
                            "delivery_month": "202608",
                            "open": 22000,
                            "high": 22100,
                            "low": 21900,
                            "close": 22050,
                            "volume": 1000,
                        },
                        {
                            "code": "TMFI6",
                            "delivery_month": "202609",
                            "open": 22100,
                            "high": 22200,
                            "low": 22000,
                            "close": 22150,
                            "volume": 100,
                        },
                    ]
                }
            }
            secondary_rows = [
                {
                    "date": "2026-07-30",
                    "contract_date": delivery_month,
                    "trading_session": "position",
                    "open": values[0],
                    "max": values[1],
                    "min": values[2],
                    "close": values[3],
                    "volume": values[4],
                }
                for delivery_month, values in (
                    ("202608", (22000, 22100, 21900, 22051, 1000)),
                    ("202609", (22100, 22200, 22000, 22150, 100)),
                )
            ]
            original_data_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = data_root
            try:
                with patch.object(
                    market_cli,
                    "load_session_evidence_artifact",
                    return_value=(primary, primary_path, "a" * 64),
                ), patch.object(
                    market_cli,
                    "load_rows",
                    return_value=(secondary_rows, []),
                ):
                    envelope, exit_code = market_cli.command_data_reconcile(
                        SimpleNamespace(
                            source="finmind",
                            product="TMF",
                            date="2026-07-30",
                            primary=str(primary_path),
                            output=str(
                                data_root
                                / "reconciliations"
                                / "mismatch.json"
                            ),
                        )
                    )
            finally:
                market_cli.DATA_ROOT = original_data_root

        self.assertEqual(exit_code, 4)
        self.assertEqual(envelope["status"], "mismatch")
        self.assertEqual(
            envelope["data"]["source_consistency"],
            "critical_mismatch",
        )
        self.assertFalse(envelope["data"]["critical_fields_matched"])
        self.assertEqual(
            envelope["data"]["future_new_risk_effect"],
            "stop_future_new_risk_and_alert",
        )

    def test_reconciliation_volume_only_difference_is_diagnostic(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            data_root = root / "workspace" / "data" / "market"
            primary_path = data_root / "session-evidence" / "primary.json"
            primary = {
                "data": {
                    "contracts": [
                        {
                            "code": "TMFH6",
                            "delivery_month": "202608",
                            "open": 22000,
                            "high": 22100,
                            "low": 21900,
                            "close": 22050,
                            "volume": 1000,
                        },
                        {
                            "code": "TMFI6",
                            "delivery_month": "202609",
                            "open": 22100,
                            "high": 22200,
                            "low": 22000,
                            "close": 22150,
                            "volume": 100,
                        },
                    ]
                }
            }
            secondary_rows = [
                {
                    "date": "2026-07-30",
                    "contract_date": delivery_month,
                    "trading_session": "position",
                    "open": values[0],
                    "max": values[1],
                    "min": values[2],
                    "close": values[3],
                    "volume": values[4],
                }
                for delivery_month, values in (
                    ("202608", (22000, 22100, 21900, 22050, 1010)),
                    ("202609", (22100, 22200, 22000, 22150, 101)),
                )
            ]
            original_data_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = data_root
            try:
                with patch.object(
                    market_cli,
                    "load_session_evidence_artifact",
                    return_value=(primary, primary_path, "a" * 64),
                ), patch.object(
                    market_cli,
                    "load_rows",
                    return_value=(secondary_rows, []),
                ):
                    envelope, exit_code = market_cli.command_data_reconcile(
                        SimpleNamespace(
                            source="finmind",
                            product="TMF",
                            date="2026-07-30",
                            primary=str(primary_path),
                            output=str(
                                data_root
                                / "reconciliations"
                                / "volume-diagnostic.json"
                            ),
                        )
                    )
            finally:
                market_cli.DATA_ROOT = original_data_root

        self.assertEqual(exit_code, 0)
        self.assertEqual(envelope["status"], "ok")
        self.assertEqual(
            envelope["data"]["source_consistency"],
            "matched_with_noncritical_volume_difference",
        )
        self.assertTrue(envelope["data"]["critical_fields_matched"])
        self.assertFalse(envelope["data"]["diagnostic_fields_matched"])
        self.assertEqual(
            envelope["data"]["future_new_risk_effect"],
            "none_from_this_check",
        )
        volume = next(
            field
            for field in envelope["data"]["comparisons"][0]["fields"]
            if field["field"] == "volume"
        )
        self.assertEqual(volume["comparison_role"], "diagnostic")
        self.assertEqual(
            volume["cross_source_comparability"],
            "not_guaranteed_cross_source",
        )
        self.assertEqual(volume["absolute_difference"], 10)
        self.assertAlmostEqual(
            volume["relative_difference_to_secondary"],
            10 / 1010,
        )

    def test_reconciliation_missing_secondary_contract_is_critical(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            data_root = root / "workspace" / "data" / "market"
            primary_path = data_root / "session-evidence" / "primary.json"
            primary = {
                "data": {
                    "contracts": [
                        {
                            "code": "TMFH6",
                            "delivery_month": "202608",
                            "open": 22000,
                            "high": 22100,
                            "low": 21900,
                            "close": 22050,
                            "volume": 1000,
                        },
                        {
                            "code": "TMFI6",
                            "delivery_month": "202609",
                            "open": 22100,
                            "high": 22200,
                            "low": 22000,
                            "close": 22150,
                            "volume": 100,
                        },
                    ]
                }
            }
            secondary_rows = [
                {
                    "date": "2026-07-30",
                    "contract_date": "202608",
                    "trading_session": "position",
                    "open": 22000,
                    "max": 22100,
                    "min": 21900,
                    "close": 22050,
                    "volume": 1000,
                }
            ]
            original_data_root = market_cli.DATA_ROOT
            market_cli.DATA_ROOT = data_root
            try:
                with patch.object(
                    market_cli,
                    "load_session_evidence_artifact",
                    return_value=(primary, primary_path, "a" * 64),
                ), patch.object(
                    market_cli,
                    "load_rows",
                    return_value=(secondary_rows, []),
                ):
                    envelope, exit_code = market_cli.command_data_reconcile(
                        SimpleNamespace(
                            source="finmind",
                            product="TMF",
                            date="2026-07-30",
                            primary=str(primary_path),
                            output=str(
                                data_root
                                / "reconciliations"
                                / "missing-contract.json"
                            ),
                        )
                    )
            finally:
                market_cli.DATA_ROOT = original_data_root

        self.assertEqual(exit_code, 4)
        self.assertEqual(
            envelope["data"]["source_consistency"],
            "critical_mismatch",
        )
        self.assertEqual(
            envelope["data"]["identity_checks"]["missing_secondary_contracts"],
            ["202609"],
        )
        self.assertEqual(
            envelope["data"]["future_new_risk_effect"],
            "stop_future_new_risk_and_alert",
        )


if __name__ == "__main__":
    unittest.main()
