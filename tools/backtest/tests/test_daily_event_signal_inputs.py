"""TX-side signal inputs of the basis-deviation and option-IV-spread families."""
from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


BACKTEST = load("backtest_daily_event_signal_inputs", ROOT / "tools" / "backtest" / "bin" / "backtest.py")
MARKET = load("market_daily_event_signal_inputs", ROOT / "tools" / "market" / "bin" / "market.py")
ENGINE = BACKTEST.daily_event_multiday


def tx_row(day: str, contract: str, close: float, volume: float) -> dict:
    return {"date": day, "contract_date": contract, "trading_session": "position", "open": close, "max": close + 10, "min": close - 10, "close": close, "volume": volume}


def write_taiex(temp: Path, rows: list[dict]) -> Path:
    original = MARKET.DATA_ROOT
    MARKET.DATA_ROOT = temp
    try:
        with patch.dict(os.environ, {"FINMIND_TOKEN": "unused-test-value"}, clear=False), patch.object(MARKET, "request_finmind_taiex_price_index", return_value=rows):
            _, code = MARKET.command_data_sync(SimpleNamespace(context=None, source="finmind", dataset="taiex-price-index", product="TAIEX-PRICE-INDEX", start=rows[0]["date"], end=rows[-1]["date"], dry_run=False))
        assert code == 0
    finally:
        MARKET.DATA_ROOT = original
    return temp / "finmind" / "TaiwanStockPrice" / "TAIEX-PRICE-INDEX"


def taiex(day: str, close: float) -> dict:
    return {"date": day, "series": "TAIEX", "scope": "taiex_price_index", "open": close, "high": close + 5, "low": close - 5, "close": close, "observation_status": "complete"}


class TaiexPriceIndexLoaderTests(unittest.TestCase):
    def test_reads_closes_written_by_the_market_tool_and_rejects_tampering(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = write_taiex(Path(temp_dir), [taiex("2026-03-02", 20000.0), taiex("2026-03-03", 20100.0)])
            with patch.object(BACKTEST, "FINMIND_TAIEX_PRICE_INDEX_ROOT", root):
                closes, evidence = BACKTEST.load_finmind_taiex_price_index(date(2026, 3, 2), date(2026, 3, 3))
                self.assertEqual(closes, {"2026-03-02": 20000.0, "2026-03-03": 20100.0})
                self.assertEqual(len(evidence), 1)
                data_path = next(root.glob("*.jsonl"))
                data_path.write_text(data_path.read_text(encoding="utf-8").replace("20100.0", "20101.0"), encoding="utf-8")
                with self.assertRaises(BACKTEST.CliError) as caught:
                    BACKTEST.load_finmind_taiex_price_index(date(2026, 3, 2), date(2026, 3, 3))
                self.assertEqual(caught.exception.error_code, "taiex_price_index_integrity_failed")

    def test_single_day_snapshots_alone_do_not_reach_back_and_a_history_snapshot_from_the_start_does(self):
        # The host's index the way B1 found it on 2026-11-18: one snapshot a day.
        # The bots' data job now fetches from the signal's start to the last
        # completed day every day, and that snapshot alone answers.
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            for day, close in (("2026-11-17", 27000.0), ("2026-11-18", 27100.0)):
                root = write_taiex(temp, [taiex(day, close)])
            with patch.object(BACKTEST, "FINMIND_TAIEX_PRICE_INDEX_ROOT", root):
                with self.assertRaises(BACKTEST.CliError) as caught:
                    BACKTEST.load_finmind_taiex_price_index(date(2026, 1, 2), date(2026, 11, 18))
                self.assertEqual(caught.exception.error_code, "taiex_price_index_bounded_snapshot_missing")
                write_taiex(temp, [taiex("2026-01-02", 23000.0), taiex("2026-11-17", 27000.0), taiex("2026-11-18", 27100.0)])
                closes, evidence = BACKTEST.load_finmind_taiex_price_index(date(2026, 1, 2), date(2026, 11, 18))
                self.assertEqual(closes, {"2026-01-02": 23000.0, "2026-11-17": 27000.0, "2026-11-18": 27100.0})
                self.assertEqual(len(evidence), 1)
                # A day the data job missed: yesterday's history snapshot still covers the start; the last day is simply absent.
                closes, _ = BACKTEST.load_finmind_taiex_price_index(date(2026, 1, 2), date(2026, 11, 19))
                self.assertNotIn("2026-11-19", closes)


class SignalInputBuilderTests(unittest.TestCase):
    def test_basis_inputs_pair_the_1330_bar_contract_and_close_with_the_index_close(self):
        rows = [tx_row("2026-03-02", "202603", 20050.0, 900), tx_row("2026-03-02", "202604", 20060.0, 100), tx_row("2026-03-03", "202603", 20150.0, 900)]
        bars = [
            {"timestamp": "2026-03-02T13:29:00+08:00", "close": 20030.0, "contract_date": "202603"},
            {"timestamp": "2026-03-02T13:30:00+08:00", "close": 20040.0, "contract_date": "202603"},
            {"timestamp": "2026-03-02T13:45:00+08:00", "close": 20050.0, "contract_date": "202603"},
        ]
        minutes = [{"date": "2026-03-02", "contract": "TXFR1", "bars": bars}]
        with (
            patch.object(BACKTEST, "load_minute_market", return_value=(minutes, [{"type": "minute"}])) as minute_loader,
            patch.object(BACKTEST, "load_finmind_taiex_price_index", return_value=({"2026-03-02": 20000.0}, [{"type": "taiex"}])),
        ):
            inputs, evidence = BACKTEST.daily_event_signal_inputs(
                family=ENGINE.BASIS_DEVIATION, product="TX", rows=rows, config={}, start=date(2026, 3, 2), end=date(2026, 3, 3), bounded=False, minute_source="finmind-tick"
            )
        self.assertEqual(minute_loader.call_args.args[0], "TX")
        self.assertEqual(minute_loader.call_args.kwargs["source"], "finmind-tick")
        self.assertEqual(
            inputs["basis_inputs"],
            [
                {"date": "2026-03-02", "futures_contract": "202603", "futures_price": 20040.0, "index_close": 20000.0},
                {"date": "2026-03-03", "futures_contract": None, "futures_price": None, "index_close": None},
            ],
        )
        self.assertEqual([item["type"] for item in evidence], ["minute", "taiex"])

    def test_tmf_execution_reads_tx_signal_history_from_the_declared_start(self):
        tx_rows = [tx_row("2026-02-02", "202602", 20000.0, 900)]
        with (
            patch.object(BACKTEST, "load_market", return_value=(tx_rows, [{"type": "tx"}])) as market_loader,
            patch.object(BACKTEST, "load_minute_market", return_value=([], [])),
            patch.object(BACKTEST, "load_finmind_taiex_price_index", return_value=({}, [])),
        ):
            inputs, evidence = BACKTEST.daily_event_signal_inputs(
                family=ENGINE.BASIS_DEVIATION, product="TMF", rows=[], config={"signal_history_start_date": "2026-02-02"}, start=date(2026, 3, 2), end=date(2026, 3, 3), bounded=False, minute_source="finmind-tick"
            )
        self.assertEqual(market_loader.call_args.args, ("TX", date(2026, 2, 2), date(2026, 3, 3)))
        self.assertEqual(inputs["basis_inputs"][0]["date"], "2026-02-02")
        self.assertEqual(evidence[0]["type"], "tx")
        with self.assertRaises(BACKTEST.CliError) as caught:
            BACKTEST.daily_event_signal_inputs(
                family=ENGINE.BASIS_DEVIATION, product="TX", rows=[], config={"signal_history_start_date": "2026-03-04"}, start=date(2026, 3, 2), end=date(2026, 3, 3), bounded=False, minute_source="finmind-tick"
            )
        self.assertEqual(caught.exception.error_code, "config_invalid")

    def test_channel_inputs_are_the_tx_front_series_from_the_declared_start(self):
        tx_rows = [tx_row("2026-02-02", "202602", 20000.0, 900), tx_row("2026-02-02", "202603", 20010.0, 100)]
        with patch.object(BACKTEST, "load_market", return_value=(tx_rows, [{"type": "tx"}])) as market_loader:
            inputs, evidence = BACKTEST.daily_event_signal_inputs(
                family=ENGINE.CHANNEL_BREAKOUT, product="TMF", rows=[], config={"signal_history_start_date": "2026-02-02"}, start=date(2026, 3, 2), end=date(2026, 3, 3), bounded=False, minute_source="shioaji"
            )
        self.assertEqual(market_loader.call_args.args, ("TX", date(2026, 2, 2), date(2026, 3, 3)))
        self.assertEqual([(item["date"], item["contract"], item["close"]) for item in inputs["channel_series"]], [("2026-02-02", "202602", 20000.0)])
        self.assertEqual(evidence, [{"type": "tx"}])

    def test_option_inputs_carry_holiday_adjusted_monthly_expiry_and_all_contract_closes(self):
        # 2026-03-18 (third Wednesday) is absent from the TX calendar → expiry moves to 2026-03-19.
        rows = [tx_row(day, contract, 20000.0, 900) for day in ("2026-03-16", "2026-03-17", "2026-03-19") for contract in ("202603", "202604")]
        rows.append(tx_row("2026-03-16", "202612", 0.0, 0))  # untraded far month
        options = [
            {"date": "2026-03-16", "contract_date": "202603", "strike_price": 20000.0, "call_put": "call", "close": 120.0, "volume": 5, "settlement_price": 120.0, "open_interest": 1},
            {"date": "2026-03-16", "contract_date": "202603W4", "strike_price": 20000.0, "call_put": "call", "close": 80.0, "volume": 5, "settlement_price": 80.0, "open_interest": 1},
        ]
        with patch.object(BACKTEST, "load_txo_option_daily", return_value=(options, [{"type": "txo"}])):
            inputs, _ = BACKTEST.daily_event_signal_inputs(
                family=ENGINE.OPTION_IV_SPREAD, product="TX", rows=rows, config={}, start=date(2026, 3, 16), end=date(2026, 3, 19), bounded=False, minute_source="shioaji"
            )
        monthly, weekly = inputs["option_rows"]
        self.assertEqual(monthly["expiry_date"], "2026-03-19")
        self.assertEqual((monthly["close"], monthly["volume"]), (120.0, 5))
        self.assertIsNone(weekly["expiry_date"])
        self.assertEqual(len(inputs["futures_closes"]), 6)
        self.assertEqual({item["contract"] for item in inputs["futures_closes"]}, {"202603", "202604"})


if __name__ == "__main__":
    unittest.main()
