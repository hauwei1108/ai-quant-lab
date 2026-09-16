from datetime import date, datetime, timedelta
from contextlib import contextmanager
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools.market.bin import market


def night_bars():
    first = datetime(2026, 9, 18, 15, 1, tzinfo=market.TAIPEI)
    return {"ts": [int((first + timedelta(minutes=i)).timestamp()) * 1_000_000_000 for i in range(840)], "Open": [20000.0] * 840, "High": [20002.0] * 840, "Low": [19998.0] * 840, "Close": [20001.0] * 840, "Volume": [1] * 840, "Amount": [20000.0] * 840}


class NightKbarsTests(unittest.TestCase):
    def test_public_night_sync_records_physical_window_and_separate_readonly_dataset(self):
        calls = []
        mode = {"invalid_roll": False}

        class API:
            def kbars(self, contract, *, start, end, timeout):
                calls.append((contract.code, start, end))
                raw = night_bars()
                if mode["invalid_roll"] and contract.code == "TMFR2":
                    raw["Low"][0] = -1
                return raw

        @contextmanager
        def source():
            yield API(), "test-sdk"

        with TemporaryDirectory() as temporary, patch.object(market, "DATA_ROOT", Path(temporary)), patch.object(market, "realtime_market_session", source), patch.object(market, "resolve_futures_contract", side_effect=lambda api, product, code: SimpleNamespace(code=code)):
            args = SimpleNamespace(source="shioaji", dataset="futures-kbars", product="TMF", start="2026-09-18", end="2026-09-18", session="night", dry_run=False, context=None)
            result, status = market.command_data_sync(args)
            self.assertEqual(status, 0)
            self.assertEqual(calls, [("TMFR1", "2026-09-18", "2026-09-19"), ("TMFR2", "2026-09-18", "2026-09-19")])
            manifest = json.loads(Path(result["data"]["manifest"]).read_bytes())
            self.assertEqual(manifest["session"], "night")
            self.assertEqual(manifest["date_kind"], "session_open_calendar_date")
            self.assertEqual(manifest["sessions"], ["night"])
            self.assertEqual(manifest["requested_physical_end"], "2026-09-19")
            self.assertTrue(manifest["read_only"])
            self.assertFalse(manifest["account_queries"])
            self.assertEqual(manifest["order_effect"], "none")
            self.assertIn("/night/TMF/", Path(result["data"]["artifact"]).as_posix())
            mode["invalid_roll"] = True
            result, status = market.command_data_sync(args)
            self.assertEqual(status, 0)
            manifest = json.loads(Path(result["data"]["manifest"]).read_bytes())
            self.assertEqual(manifest["record_count"], 840)
            self.assertEqual(manifest["contract_coverage"]["TMFR1"]["request_status"], "ok")
            self.assertEqual(manifest["contract_coverage"]["TMFR2"]["request_status"], "failed")

    def test_friday_night_is_one_physical_session_through_saturday(self):
        sessions, excluded = market.aggregate_historical_session_kbars(night_bars(), start_date=date(2026, 9, 18), end_date=date(2026, 9, 18), session="night")
        self.assertEqual(excluded, {})
        self.assertEqual(len(sessions), 1)
        session = sessions[0]
        self.assertEqual(session["trading_date"], "2026-09-18")
        self.assertEqual(session["bar_count"], 840)
        self.assertEqual(session["bars"][0]["timestamp"], "2026-09-18T15:01:00+08:00")
        self.assertEqual(session["bars"][-1]["timestamp"], "2026-09-19T05:00:00+08:00")

    def test_incomplete_night_cannot_be_labelled_complete(self):
        raw = night_bars()
        for values in raw.values():
            values.pop()
        with self.assertRaises(market.CliError):
            market.aggregate_historical_session_kbars(raw, start_date=date(2026, 9, 18), end_date=date(2026, 9, 18), session="night")

    def test_night_sync_bounds_include_the_final_physical_morning(self):
        args = SimpleNamespace(source="shioaji", dataset="futures-kbars", product="TMF", start="2026-09-18", end="2026-10-17", session="night", dry_run=True, context=None)
        with self.assertRaises(market.CliError) as error:
            market.command_data_sync(args)
        self.assertEqual(error.exception.error_code, "shioaji_kbars_range_too_large")

    def test_night_flag_is_not_silently_ignored_by_other_datasets(self):
        with self.assertRaises(market.CliError) as error:
            market.command_data_sync(SimpleNamespace(source="finmind", dataset="futures-daily", session="night"))
        self.assertEqual(error.exception.error_code, "session_unsupported")


if __name__ == "__main__":
    unittest.main()
