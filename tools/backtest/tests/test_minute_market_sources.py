"""Declared minute sources: Shioaji FuturesKbars1m versus FinMind tick-derived bars."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location("backtest_minute_sources", ROOT / "tools" / "backtest" / "bin" / "backtest.py")
assert SPEC is not None and SPEC.loader is not None
BACKTEST = importlib.util.module_from_spec(SPEC)
sys.modules["backtest_minute_sources"] = BACKTEST
SPEC.loader.exec_module(BACKTEST)


def write_snapshot(root: Path, *, source: str, dataset: str, product: str, trading_day: date, manifest_extra: dict) -> None:
    contract = ("TXF" if product == "TX" else product) + "R1"
    start_at = datetime.combine(trading_day, time(8, 46), tzinfo=BACKTEST.TAIPEI)
    rows = [
        {"source": source, "dataset": dataset, "product": product, "contract": contract, "continuous_contract": True, "research_role": "signal_source", "signal_eligible": True, "trading_date": trading_day.isoformat(), "session": "day", "timestamp": (start_at + timedelta(minutes=index)).isoformat(), "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.5, "volume": 3, "amount": 300.0}
        for index in range(300)
    ]
    raw = ("\n".join(json.dumps(row, sort_keys=True, separators=(",", ":")) for row in rows) + "\n").encode("utf-8")
    root.mkdir(parents=True, exist_ok=True)
    data_path = root / "day.jsonl"
    data_path.write_bytes(raw)
    manifest = {
        "source": source, "dataset": dataset, "product": product, "requested_start": trading_day.isoformat(), "requested_end": trading_day.isoformat(),
        "sha256": hashlib.sha256(raw).hexdigest(), "data_path": str(data_path), "immutable": True, "read_only": True, "account_queries": False,
        "subscribe_trade": False, "order_effect": "none", "paper_effect": "none", "live_effect": "none",
        "contract_coverage": {contract: {"role": "signal_source", "signal_eligible": True, "requires_complete_day": True, "dates": {trading_day.isoformat(): {"status": "complete", "expected_bar_count": 300, "observed_bar_count": 300, "missing_bar_count": 0}}}},
        **manifest_extra,
    }
    manifest_bytes = json.dumps(manifest).encode("utf-8")
    manifest_path = root / "day.manifest.json"
    manifest_path.write_bytes(manifest_bytes)
    index = {"source": source, "dataset": dataset, "product": product, "snapshots": [{"requested_start": trading_day.isoformat(), "requested_end": trading_day.isoformat(), "manifest_path": str(manifest_path), "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(), "data_path": str(data_path), "data_sha256": hashlib.sha256(raw).hexdigest()}]}
    (root / "latest-index.json").write_text(json.dumps(index), encoding="utf-8")


def write_night_snapshot(root: Path, *, trading_day: date) -> None:
    start_at = datetime.combine(trading_day, time(15, 1), tzinfo=BACKTEST.TAIPEI)
    rows = [
        {"source": "finmind", "dataset": "FuturesKbars1mFromTick", "product": "TMF", "contract": "TMFR1", "continuous_contract": True, "research_role": "signal_source", "signal_eligible": True, "trading_date": trading_day.isoformat(), "session": "night", "timestamp": (start_at + timedelta(minutes=index)).isoformat(), "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.5, "volume": 3, "amount": 300.0}
        for index in range(840)
    ]
    raw = ("\n".join(json.dumps(row, sort_keys=True, separators=(",", ":")) for row in rows) + "\n").encode("utf-8")
    root.mkdir(parents=True, exist_ok=True)
    data_path = root / "night.jsonl"
    data_path.write_bytes(raw)
    manifest = {
        "source": "finmind", "dataset": "FuturesKbars1mFromTick", "product": "TMF", "session": "night", "date_kind": "session_open_calendar_date",
        "requested_start": trading_day.isoformat(), "requested_end": trading_day.isoformat(), "requested_physical_end": (trading_day + timedelta(days=1)).isoformat(),
        "sha256": hashlib.sha256(raw).hexdigest(), "data_path": str(data_path), "immutable": True, "read_only": True, "account_queries": False,
        "subscribe_trade": False, "order_effect": "none", "paper_effect": "none", "live_effect": "none",
        "derivation": {"bar_label": "minute_end"}, "qualification_eligible": False, "research_only": True,
        "contract_coverage": {"TMFR1": {"role": "signal_source", "signal_eligible": True, "requires_complete_session": True, "dates": {trading_day.isoformat(): {"status": "complete", "expected_bar_count": 840, "observed_bar_count": 840, "missing_bar_count": 0}}}},
    }
    manifest_bytes = json.dumps(manifest).encode("utf-8")
    manifest_path = root / "night.manifest.json"
    manifest_path.write_bytes(manifest_bytes)
    index = {"source": "finmind", "dataset": "FuturesKbars1mFromTick", "product": "TMF", "session": "night", "date_kind": "session_open_calendar_date", "snapshots": [{"requested_start": trading_day.isoformat(), "requested_end": trading_day.isoformat(), "manifest_path": str(manifest_path), "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(), "data_path": str(data_path), "data_sha256": hashlib.sha256(raw).hexdigest()}]}
    (root / "latest-index.json").write_text(json.dumps(index), encoding="utf-8")


class MinuteSourceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.day = date(2026, 1, 5)
        patches = [
            patch.object(BACKTEST, "SHIOAJI_MINUTE_ROOT", base / "shioaji" / "FuturesKbars1m"),
            patch.object(BACKTEST, "FINMIND_TICK_MINUTE_ROOT", base / "finmind" / "FuturesKbars1mFromTick"),
        ]
        for item in patches:
            item.start(); self.addCleanup(item.stop)
        write_snapshot(base / "shioaji" / "FuturesKbars1m" / "TMF", source="shioaji", dataset="FuturesKbars1m", product="TMF", trading_day=self.day, manifest_extra={})
        write_snapshot(base / "finmind" / "FuturesKbars1mFromTick" / "TMF", source="finmind", dataset="FuturesKbars1mFromTick", product="TMF", trading_day=self.day, manifest_extra={"derivation": {"bar_label": "minute_end"}, "qualification_eligible": False, "research_only": True})
        write_snapshot(base / "finmind" / "FuturesKbars1mFromTick" / "TX", source="finmind", dataset="FuturesKbars1mFromTick", product="TX", trading_day=self.day, manifest_extra={"qualification_eligible": False, "research_only": True})

    def test_default_source_reads_shioaji_and_tags_evidence(self) -> None:
        days, evidence = BACKTEST.load_minute_market("TMF", self.day, self.day)
        self.assertEqual([item["contract"] for item in days], ["TMFR1"])
        self.assertEqual(evidence[0]["type"], "shioaji_futures_kbars_1m_manifest")
        self.assertEqual((evidence[0]["minute_market_source"], evidence[0]["qualification_eligible"]), ("shioaji", True))

    def test_finmind_tick_source_reads_its_own_root_and_never_the_shioaji_one(self) -> None:
        days, evidence = BACKTEST.load_minute_market("TMF", self.day, self.day, source="finmind-tick")
        self.assertEqual(len(days[0]["bars"]), 300)
        self.assertEqual(evidence[0]["type"], "finmind_tick_minute_kbars_manifest")
        self.assertEqual((evidence[0]["minute_market_source"], evidence[0]["qualification_eligible"]), ("finmind-tick", False))
        with self.assertRaises(BACKTEST.CliError) as raised:
            BACKTEST.load_minute_market("TX", self.day, self.day)  # no Shioaji TX snapshot exists
        self.assertEqual(raised.exception.error_code, "minute_market_data_missing")

    def test_finmind_tick_manifest_without_derivation_is_rejected(self) -> None:
        with self.assertRaises(BACKTEST.CliError) as raised:
            BACKTEST.load_minute_market("TX", self.day, self.day, source="finmind-tick")
        self.assertEqual(raised.exception.error_code, "minute_market_manifest_invalid")

    def test_unknown_source_is_rejected(self) -> None:
        with self.assertRaises(BACKTEST.CliError) as raised:
            BACKTEST.load_minute_market("TMF", self.day, self.day, source="csv")
        self.assertEqual(raised.exception.error_code, "minute_market_source_invalid")

    def test_finmind_tick_night_reads_the_night_root(self) -> None:
        with self.assertRaises(BACKTEST.CliError) as raised:
            BACKTEST.load_minute_market("TMF", self.day, self.day, source="finmind-tick", session="night")
        self.assertEqual(raised.exception.error_code, "minute_market_data_missing")
        write_night_snapshot(Path(self.temp.name) / "finmind" / "FuturesKbars1mFromTick" / "night" / "TMF", trading_day=self.day)
        days, evidence = BACKTEST.load_minute_market("TMF", self.day, self.day, source="finmind-tick", session="night")
        self.assertEqual(len(days[0]["bars"]), 840)
        self.assertEqual((evidence[0]["minute_market_source"], evidence[0]["qualification_eligible"]), ("finmind-tick", False))


class RunMinuteSourceArgumentTest(unittest.TestCase):
    def test_strategy_library_runs_cannot_use_finmind_tick_bars(self) -> None:
        subject = ({"engine_id": "tx-prior-day-carry-intraday"}, Path("strategy.yaml"), "hash", "tx-prior-day-carry", "0.1.0", "strategy_version")
        with patch.object(BACKTEST, "load_run_subject", return_value=subject), patch.object(BACKTEST, "strategy_engine_id", return_value="tx-prior-day-carry-intraday"), patch.object(BACKTEST, "SUPPORTED_STRATEGIES", {"tx-prior-day-carry-intraday"}):
            with self.assertRaises(BACKTEST.CliError) as raised:
                BACKTEST.command_run(SimpleNamespace(strategy="tx-prior-day-carry", version="0.1.0", data="TX", config="config.yaml", minute_source="finmind-tick"))
        self.assertEqual(raised.exception.error_code, "minute_source_requires_research_hypothesis")

    def test_parser_defaults_to_shioaji(self) -> None:
        parser = BACKTEST.build_parser() if hasattr(BACKTEST, "build_parser") else None
        if parser is None:
            self.skipTest("parser factory not exposed")
        args = parser.parse_args(["run", "--hypothesis-file", "h.yaml", "--data", "TMF", "--config", "c.yaml"])
        self.assertEqual(args.minute_source, "shioaji")
        args = parser.parse_args(["run", "--hypothesis-file", "h.yaml", "--data", "TMF", "--config", "c.yaml", "--minute-source", "finmind-tick"])
        self.assertEqual(args.minute_source, "finmind-tick")


if __name__ == "__main__":
    unittest.main()
