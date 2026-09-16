from contextlib import contextmanager
from datetime import date
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools.backtest.bin import backtest
from tools.market.bin import market
from tools.market.tests.test_night_kbars import night_bars


class NightMinuteLoaderTests(unittest.TestCase):
    @contextmanager
    def snapshot(self):
        class API:
            def kbars(self, contract, *, start, end, timeout):
                return night_bars()

        @contextmanager
        def source():
            yield API(), "test-sdk"

        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch.object(market, "DATA_ROOT", root), patch.object(market, "realtime_market_session", source), patch.object(market, "resolve_futures_contract", side_effect=lambda api, product, code: SimpleNamespace(code=code)):
                args = SimpleNamespace(source="shioaji", dataset="futures-kbars", product="TMF", start="2026-09-18", end="2026-09-18", session="night", dry_run=False, context=None)
                result, status = market.command_data_sync(args)
                self.assertEqual(status, 0)
            manifest = Path(result["data"]["manifest"])
            with patch.object(backtest, "SHIOAJI_MINUTE_ROOT", manifest.parents[2]):
                yield result["data"]

    def test_real_market_writer_and_reader_agree_across_friday_midnight(self):
        with self.snapshot():
            sessions, evidence = backtest.load_shioaji_minute_market("TMF", date(2026, 9, 18), date(2026, 9, 18), session="night", sealed_end=date(2026, 9, 19))
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0]["date"], "2026-09-18")
        self.assertEqual(len(sessions[0]["bars"]), 840)
        self.assertEqual(sessions[0]["bars"][-1]["timestamp"], "2026-09-19T05:00:00+08:00")
        self.assertTrue(evidence[0]["sealed_research_snapshot"])

    def test_night_cannot_read_the_morning_after_the_sealed_date(self):
        with self.snapshot():
            with self.assertRaises(backtest.CliError) as error:
                backtest.load_shioaji_minute_market("TMF", date(2026, 9, 18), date(2026, 9, 18), session="night", sealed_end=date(2026, 9, 18))
        self.assertEqual(error.exception.error_code, "minute_market_sealed_end_exceeded")

    def test_valid_hash_cannot_disguise_wrong_physical_window(self):
        with self.snapshot() as data:
            manifest_path = Path(data["manifest"])
            manifest = json.loads(manifest_path.read_bytes())
            manifest["requested_physical_end"] = "2026-09-18"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            index_path = Path(data["snapshot_index"])
            index = json.loads(index_path.read_bytes())
            index["snapshots"][0]["manifest_sha256"] = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
            index_path.write_text(json.dumps(index), encoding="utf-8")
            with self.assertRaises(backtest.CliError) as error:
                backtest.load_shioaji_minute_market("TMF", date(2026, 9, 18), date(2026, 9, 18), session="night")
        self.assertEqual(error.exception.error_code, "minute_market_manifest_invalid")


if __name__ == "__main__":
    unittest.main()
