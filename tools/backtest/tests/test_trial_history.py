import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from contextlib import closing

from tools.backtest.lib import trial_history as history


def run(run_id="bt-one", version="0.1.0", created="2026-08-01T10:00:00+08:00"):
    return {"run_id":run_id,"strategy_id":"strategy-one","strategy_version":version,"created_at":created,"data_product":"TMF","config":{"cost_points_per_side":6},"result":{"sample":{"start":"2025-01-01","end":"2025-08-19"},"metrics":{"sharpe_zero_rate":0.5,"round_trips":30,"total_pnl_points":20}}}


class TrialHistoryTests(unittest.TestCase):
    def test_inventory_survives_run_cleanup_and_includes_other_versions(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            database=root/"research-trials.sqlite3"
            candidate={"research_lineage":{"family_id":"same-mechanism"}}
            source=root/"run.json"
            original=run()
            source.write_text(json.dumps(original))
            first=history.summary(original,candidate,"a"*64)
            history.record(database,first)
            history.record(database,history.summary(run("bt-two","0.2.0"),candidate,"b"*64))
            history.record(database,history.summary(run("bt-future","0.3.0","2026-09-10T00:00:00+08:00"),candidate,"c"*64))
            source.unlink()
            result=history.inventory(database,"same-mechanism","2026-09-07T00:00:00+08:00",first)
            self.assertEqual([row["strategy_version"] for row in result["comparable_runs"]],["0.1.0","0.2.0"])
            self.assertEqual(result["project_recorded_run_count"],2)
            self.assertFalse(result["historical_coverage_complete"])
            self.assertIsNone(result["independent_trial_count"])

    def test_history_is_idempotent_append_only_and_cost_specific(self):
        with tempfile.TemporaryDirectory() as directory:
            database=Path(directory)/"research-trials.sqlite3"
            first=history.summary(run(),{},"a"*64)
            history.record(database,first)
            self.assertTrue(history.record(database,first)["replayed"])
            with self.assertRaises(history.TrialHistoryError): history.record(database,{**first,"sharpe_zero_rate":99})
            history.record(database,{**first,"run_id":"bt-stress","cost_points_per_side":10})
            result=history.inventory(database,first["family_id"],"2026-09-07T00:00:00+08:00",first)
            self.assertEqual(len(result["comparable_runs"]),1)
            with closing(sqlite3.connect(database)) as connection, connection:
                with self.assertRaises(sqlite3.IntegrityError): connection.execute("DELETE FROM research_trials")
                with self.assertRaises(sqlite3.IntegrityError): connection.execute("UPDATE research_trials SET family_id='different'")

    def test_rejects_trading_database_and_unknown_time(self):
        with tempfile.TemporaryDirectory() as directory:
            database=Path(directory)/"runtime.sqlite3"
            with closing(sqlite3.connect(database)) as connection, connection: connection.execute("CREATE TABLE positions (quantity INTEGER)")
            with self.assertRaises(history.TrialHistoryError): history.record(database,history.summary(run(),{},"a"*64))
        with self.assertRaises(history.TrialHistoryError): history.summary(run(created="2026-09-07"),{},"a"*64)

    def test_same_trial_after_run_cleanup_preserves_first_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            database=Path(directory)/"research-trials.sqlite3"
            first=history.summary(run(),{},"a"*64)
            receipt=history.record(database,first)
            replay=history.summary(run(created="2026-09-07T10:00:00+08:00"),{},"b"*64)
            repeated=history.record(database,replay)
            self.assertTrue(repeated["replayed"])
            self.assertEqual(repeated["sha256"],receipt["sha256"])
            self.assertEqual(history.lookup(database,first["run_id"]),first)
            with self.assertRaises(history.TrialHistoryError): history.record(database,{**replay,"result_sha256":"c"*64})
