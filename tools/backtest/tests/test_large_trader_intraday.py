from __future__ import annotations

import unittest
import hashlib
import importlib.util
import json
import tempfile
from datetime import date
from pathlib import Path

from tools.backtest.lib.large_trader_intraday import evaluate_large_trader_intraday


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "backtest.py"
SPEC = importlib.util.spec_from_file_location("large_trader_backtest_cli", MODULE_PATH)
BACKTEST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BACKTEST)


def large_trader_day(day: str, futures_score: float, options_score: float):
    rows = []
    for scope in ("all_large_traders", "specific_legal_entities"):
        scale = 1.0 if scope == "specific_legal_entities" else 0.8
        futures_long = int(50000 + futures_score * 100000 * scale / 2)
        futures_short = int(50000 - futures_score * 100000 * scale / 2)
        call_long = int(50000 + options_score * 100000 * scale / 2)
        call_short = int(50000 - options_score * 100000 * scale / 2)
        put_long = int(50000 - options_score * 100000 * scale / 2)
        put_short = int(50000 + options_score * 100000 * scale / 2)
        for market, product, option_type, long_value, short_value in (
            ("futures", "TX", None, futures_long, futures_short),
            ("options", "TXO", "call", call_long, call_short),
            ("options", "TXO", "put", put_long, put_short),
        ):
            rows.append(
                {
                    "date": day,
                    "market": market,
                    "product": product,
                    "option_type": option_type,
                    "trader_scope": scope,
                    "contract_scope": "all_contracts",
                    "top5_long_open_interest": long_value,
                    "top5_short_open_interest": short_value,
                    "top10_long_open_interest": long_value,
                    "top10_short_open_interest": short_value,
                    "market_open_interest": 100000,
                    "observation_status": "complete",
                }
            )
    return rows


def hypothesis(mechanism: str):
    return {
        "parameters": {
            "mechanism": mechanism,
            "trader_scope": "specific_legal_entities",
            "minimum_prior_signal_observations": 2,
            "signal_lookback_observations": 3,
            "signal_strength_percentile": 0.5,
            "minimum_prior_night_observations": 2,
            "night_lookback_observations": 3,
            "night_strength_percentile": 0.5,
            "stop_range_lookback_days": 2,
            "stop_range_multiple": 2.0,
            "maximum_calendar_gap_days": 4,
            "maximum_round_trips_per_day": 1,
            "end_of_day_flat": True,
        }
    }


class LargeTraderIntradayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.large_trader_rows = [
            *large_trader_day("2021-12-31", 0.00, 0.00),
            *large_trader_day("2022-01-03", 0.01, 0.01),
            *large_trader_day("2022-01-04", 0.02, 0.02),
            *large_trader_day("2022-01-05", 0.08, 0.08),
            *large_trader_day("2022-01-06", -0.50, -0.50),
        ]
        self.night_rows = [
            {"date": "2021-12-31", "contract": "202201", "open": 100, "close": 100.2},
            {"date": "2022-01-03", "contract": "202201", "open": 100, "close": 100.5},
            {"date": "2022-01-04", "contract": "202201", "open": 100, "close": 101},
            {"date": "2022-01-05", "contract": "202201", "open": 100, "close": 103},
        ]
        self.day_rows = [
            {"date": "2021-12-31", "contract": "202201", "open": 99, "high": 102, "low": 97, "close": 100},
            {"date": "2022-01-03", "contract": "202201", "open": 100, "high": 103, "low": 98, "close": 101},
            {"date": "2022-01-04", "contract": "202201", "open": 101, "high": 104, "low": 99, "close": 102},
            {"date": "2022-01-05", "contract": "202201", "open": 102, "high": 105, "low": 100, "close": 103},
            {"date": "2022-01-06", "contract": "202201", "open": 104, "high": 112, "low": 103, "close": 110},
        ]
        self.config = {
            "evaluation_start_date": "2022-01-06",
            "evaluation_end_date": "2022-01-06",
            "cost_points_per_side": 1,
            "annualization_periods": 252,
            "point_value_twd": 200,
        }

    def test_current_day_report_cannot_change_current_day_trade(self) -> None:
        result = evaluate_large_trader_intraday(
            self.day_rows,
            self.night_rows,
            self.large_trader_rows,
            self.config,
            hypothesis("futures_level_continuation"),
        )

        self.assertEqual(result["trade_log"][0]["direction"], "long")
        self.assertEqual(result["trade_log"][0]["large_trader_date"], "2022-01-05")
        self.assertEqual(result["trade_log"][0]["signal_date"], "2022-01-06")

    def test_night_confirmation_is_information_only_and_day_closes_flat(self) -> None:
        result = evaluate_large_trader_intraday(
            self.day_rows,
            self.night_rows,
            self.large_trader_rows,
            self.config,
            hypothesis("combined_change_night_agreement"),
        )

        self.assertEqual(result["metrics"]["round_trips"], 1)
        self.assertEqual(result["metrics"]["maximum_daily_round_trips_observed"], 1)
        self.assertEqual(result["metrics"]["overnight_exposure_observations"], 0)
        self.assertEqual(result["metrics"]["end_of_day_open_position_observations"], 0)
        self.assertEqual(result["period_log"][0]["end_of_day_position"], 0)
        self.assertEqual(result["trade_log"][0]["night_context_date"], "2022-01-05")

    def test_non_night_mechanism_selects_contract_from_prior_completed_day(self) -> None:
        result = evaluate_large_trader_intraday(
            self.day_rows,
            [],
            self.large_trader_rows,
            self.config,
            hypothesis("futures_level_continuation"),
        )

        self.assertEqual(result["metrics"]["round_trips"], 1)
        self.assertEqual(result["trade_log"][0]["contract"], "202201")
        self.assertIsNone(result["trade_log"][0]["night_context_date"])

    def test_cli_loader_verifies_manifest_and_never_returns_after_requested_end(self) -> None:
        rows = [
            *large_trader_day("2022-12-30", 0.05, 0.04),
            *large_trader_day("2023-01-03", -0.50, -0.50),
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            data_path = root / "broad.jsonl"
            data_path.write_text(
                "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
                encoding="utf-8",
            )
            data_hash = hashlib.sha256(data_path.read_bytes()).hexdigest()
            manifest = {
                "source": "taifex",
                "dataset": "LargeTraderOpenInterest",
                "product": "TX-LARGE-TRADER",
                "markets": ["futures", "options"],
                "contract_scope": "all_contracts",
                "trader_scopes": ["all_large_traders", "specific_legal_entities"],
                "decision_usable_from": "next_trading_day_only",
                "immutable": True,
                "read_only": True,
                "order_effect": "none",
                "paper_effect": "none",
                "live_effect": "none",
                "data_path": str(data_path),
                "sha256": data_hash,
            }
            manifest_path = root / "broad.manifest.json"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            manifest_hash = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
            bounded_rows = large_trader_day("2022-12-30", 0.05, 0.04)
            bounded_data_path = root / "bounded.jsonl"
            bounded_data_path.write_text(
                "".join(json.dumps(row, sort_keys=True) + "\n" for row in bounded_rows),
                encoding="utf-8",
            )
            bounded_data_hash = hashlib.sha256(bounded_data_path.read_bytes()).hexdigest()
            bounded_manifest = {
                **manifest,
                "data_path": str(bounded_data_path),
                "sha256": bounded_data_hash,
            }
            bounded_manifest_path = root / "bounded.manifest.json"
            bounded_manifest_path.write_text(json.dumps(bounded_manifest), encoding="utf-8")
            bounded_manifest_hash = hashlib.sha256(bounded_manifest_path.read_bytes()).hexdigest()
            index = {
                "source": "taifex",
                "dataset": "LargeTraderOpenInterest",
                "product": "TX-LARGE-TRADER",
                "snapshots": [
                    {
                        "requested_start": "2022-12-30",
                        "requested_end": "2023-01-03",
                        "manifest_path": str(manifest_path),
                        "manifest_sha256": manifest_hash,
                        "data_path": str(data_path),
                        "data_sha256": data_hash,
                    },
                    {
                        "requested_start": "2022-12-30",
                        "requested_end": "2022-12-31",
                        "manifest_path": str(bounded_manifest_path),
                        "manifest_sha256": bounded_manifest_hash,
                        "data_path": str(bounded_data_path),
                        "data_sha256": bounded_data_hash,
                    }
                ],
            }
            (root / "latest-index.json").write_text(json.dumps(index), encoding="utf-8")
            original = getattr(BACKTEST, "LARGE_TRADER_OPEN_INTEREST_ROOT", None)
            BACKTEST.LARGE_TRADER_OPEN_INTEREST_ROOT = root
            try:
                loaded, evidence = BACKTEST.load_large_trader_open_interest_market(
                    date(2022, 12, 30),
                    date(2022, 12, 31),
                )
            finally:
                if original is None:
                    delattr(BACKTEST, "LARGE_TRADER_OPEN_INTEREST_ROOT")
                else:
                    BACKTEST.LARGE_TRADER_OPEN_INTEREST_ROOT = original

        self.assertEqual(len(loaded), 6)
        self.assertEqual({row["date"] for row in loaded}, {"2022-12-30"})
        self.assertEqual(len(evidence), 1)
        self.assertEqual(evidence[0]["type"], "large_trader_market_manifest")
        self.assertIn("bounded.manifest.json", evidence[0]["path"])

    def test_bounded_price_loader_opens_only_snapshot_inside_research_window(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            market_root = Path(temp_dir)
            root = market_root / "TX"
            root.mkdir()
            snapshots = []
            for name, requested_end, rows in (
                (
                    "broad",
                    "2023-01-03",
                    [
                        {"date": "2022-12-30", "contract_date": "202301", "trading_session": "position", "close": 100},
                        {"date": "2023-01-03", "contract_date": "202301", "trading_session": "position", "close": 50},
                    ],
                ),
                (
                    "bounded",
                    "2022-12-31",
                    [{"date": "2022-12-30", "contract_date": "202301", "trading_session": "position", "close": 100}],
                ),
            ):
                data_path = root / f"{name}.jsonl"
                data_path.write_text(
                    "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
                    encoding="utf-8",
                )
                data_hash = hashlib.sha256(data_path.read_bytes()).hexdigest()
                manifest = {
                    "source": "finmind",
                    "dataset": "TaiwanFuturesDaily",
                    "product": "TX",
                    "requested_start": "2022-12-30",
                    "requested_end": requested_end,
                    "data_path": str(data_path),
                    "sha256": data_hash,
                    "immutable": True,
                }
                manifest_path = root / f"{name}.manifest.json"
                manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
                snapshots.append(
                    {
                        "requested_start": "2022-12-30",
                        "requested_end": requested_end,
                        "manifest_path": str(manifest_path),
                        "manifest_sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
                        "data_path": str(data_path),
                        "data_sha256": data_hash,
                    }
                )
            (root / "latest-index.json").write_text(
                json.dumps(
                    {
                        "source": "finmind",
                        "dataset": "TaiwanFuturesDaily",
                        "product": "TX",
                        "snapshots": snapshots,
                    }
                ),
                encoding="utf-8",
            )
            original = BACKTEST.MARKET_ROOT
            BACKTEST.MARKET_ROOT = market_root
            try:
                loaded, evidence = BACKTEST.load_bounded_market_snapshot(
                    "TX",
                    date(2022, 12, 30),
                    date(2022, 12, 31),
                )
            finally:
                BACKTEST.MARKET_ROOT = original

        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0]["date"], "2022-12-30")
        self.assertEqual(len(evidence), 1)
        self.assertIn("bounded.manifest.json", evidence[0]["path"])


if __name__ == "__main__":
    unittest.main()
