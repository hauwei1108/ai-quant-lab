"""Market CLI 的離線契約測試。"""

from __future__ import annotations

import importlib.util
import contextlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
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


def complete_day_kbars(
    trading_date: date,
    *,
    close_offset: float = 0.0,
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
    ).replace(hour=8, minute=46)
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


class MarketCliTest(unittest.TestCase):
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

    def test_load_context_accepts_only_repository_or_explicit_gateway_root(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            repository = root / "repository"
            runtime_root = root / "operational"
            gateway_root = runtime_root / "runtime"
            denied_root = root / "denied"
            repository.mkdir()
            gateway_root.mkdir(parents=True)
            denied_root.mkdir()
            allowed = gateway_root / "market.yaml"
            denied = denied_root / "market.yaml"
            allowed.write_text("status: active\n", encoding="utf-8")
            denied.write_text("status: active\n", encoding="utf-8")
            original_repository = market_cli.REPOSITORY_ROOT
            original_runtime = market_cli.MARKET_RUNTIME_ROOT
            market_cli.REPOSITORY_ROOT = repository
            market_cli.MARKET_RUNTIME_ROOT = runtime_root
            try:
                context, context_path, _ = market_cli.load_context(str(allowed))
                self.assertEqual(context["status"], "active")
                self.assertEqual(context_path, allowed.resolve())
                with self.assertRaises(market_cli.CliError):
                    market_cli.load_context(str(denied))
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

    def test_health_never_returns_secret(self) -> None:
        args = type("Args", (), {"context": None})()
        with patch.dict(os.environ, {"FINMIND_TOKEN": "super-secret-token"}, clear=False):
            envelope, exit_code = market_cli.command_health(args)

        rendered = json.dumps(envelope, ensure_ascii=False)
        self.assertEqual(exit_code, 0)
        self.assertIn("可用", rendered)
        self.assertNotIn("super-secret-token", rendered)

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
                    27,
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
            "2026-07-25T05:00:00+08:00",
        )

    def test_night_summary_accepts_session_after_next_day_close(self) -> None:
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
                    28,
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
            complete_day_kbars(trading_date),
            trading_date=trading_date,
        )

        self.assertEqual(aggregate["bar_count"], 300)
        self.assertEqual(
            aggregate["first_bar_at"],
            "2026-07-30T08:46:00+08:00",
        )
        self.assertEqual(
            aggregate["last_bar_at"],
            "2026-07-30T13:45:00+08:00",
        )
        self.assertEqual(
            aggregate["timestamp_normalizations"],
            ["taipei_wall_clock_epoch_repaired"],
        )
        self.assertRegex(aggregate["bars_sha256"], r"^[a-f0-9]{64}$")

        incomplete = complete_day_kbars(trading_date)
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
            kbars_calls = [
                {key: values[:-1] for key, values in complete_day_kbars(date(2026, 7, 30)).items()},
                complete_day_kbars(date(2026, 7, 30)),
                complete_day_kbars(date(2026, 7, 30), close_offset=10),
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
