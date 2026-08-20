import argparse
import importlib.util
import json
import pathlib
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock


ROOT = pathlib.Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location(
    "ops_cli_experimental_paper", ROOT / "tools/ops/bin/ops.py"
)
OPS = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(OPS)


class ExperimentalPaperEntryTests(unittest.TestCase):
    def test_lightweight_entry_activates_after_same_context_zero_order_smoke(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = pathlib.Path(temporary)
            db = root / "runtime.sqlite3"
            context_path = root / "workspace/context/runtime.json"
            entry_path = root / "workspace/experimental-paper/entries/entry.json"
            context_path.parent.mkdir(parents=True)
            entry_path.parent.mkdir(parents=True)
            context_path.write_text('{"context":"bounded"}\n', encoding="utf-8")
            entry_path.write_text("{}\n", encoding="utf-8")
            OPS.command_db_init(argparse.Namespace(db=str(db)))

            release_id = "experimental-paper-test-release"
            manifest_path = "workspace/releases/experimental-paper.yaml"
            manifest_hash = "a" * 64
            context_hash = OPS.digest(context_path)
            with OPS.connect(db) as connection, OPS.immediate(connection):
                timestamp = OPS.now()
                connection.execute(
                    """INSERT INTO releases(
                    release_id,version,state,manifest_path,manifest_sha256,
                    fingerprint,created_at,updated_at
                    ) VALUES(?,?,'draft',?,?,?,?,?)""",
                    (release_id, "1", manifest_path, manifest_hash, "b" * 64, timestamp, timestamp),
                )
                OPS.record_event(
                    connection,
                    event_type="paper.agent_control_smoke",
                    payload={
                        "candidate_release_id": release_id,
                        "task_context_sha256": context_hash,
                        "zero_transaction_authority": True,
                        "market_access": False,
                        "portfolio_access": False,
                        "risk_access": False,
                        "broker_access": False,
                        "simulation_access": False,
                        "live_effect": "none",
                    },
                    created_at=timestamp,
                )

            trading_day = datetime.now(OPS.TAIPEI).date()
            if OPS.is_taifex_trading_date(trading_day):
                trading_day += timedelta(days=1)
            while not OPS.is_taifex_trading_date(trading_day):
                trading_day += timedelta(days=1)
            entry = {
                "entry_id": "one-day-paper-test",
                "trading_date": trading_day.isoformat(),
                "authorized_at": datetime.now(OPS.TAIPEI).isoformat(),
                "expires_at": datetime.combine(
                    trading_day + timedelta(days=1),
                    datetime.min.time(),
                    tzinfo=OPS.TAIPEI,
                ).isoformat(),
                "release": {
                    "release_id": release_id,
                    "manifest_path": manifest_path,
                    "manifest_sha256": manifest_hash,
                },
            }
            args = argparse.Namespace(
                db=str(db),
                release_id=release_id,
                entry="workspace/experimental-paper/entries/entry.json",
                task_context="workspace/context/runtime.json",
            )
            with (
                mock.patch.object(OPS, "ROOT", root),
                mock.patch.object(
                    OPS,
                    "validate_experimental_paper_entry",
                    return_value=(entry_path, entry, OPS.digest(entry_path)),
                ),
                mock.patch.object(OPS, "release_drift", return_value=[]),
                mock.patch.object(
                    OPS,
                    "validate_release_semantic_cross_bindings",
                    return_value={"passed": True},
                ),
                mock.patch.object(OPS, "is_taifex_trading_date", return_value=True),
            ):
                result = OPS.command_release_activate_experimental_paper(args)

            self.assertEqual(result["state"], "canary")
            self.assertEqual(result["live_effect"], "none")
            with OPS.connect(db) as connection:
                state = connection.execute(
                    "SELECT state FROM releases WHERE release_id=?", (release_id,)
                ).fetchone()["state"]
                qa_plans = connection.execute(
                    "SELECT COUNT(*) AS count FROM release_qa_plans WHERE release_id=?",
                    (release_id,),
                ).fetchone()["count"]
                event = connection.execute(
                    "SELECT payload_json FROM runtime_events WHERE release_id=? AND event_type='release.experimental_paper_activated'",
                    (release_id,),
                ).fetchone()
            self.assertEqual(state, "canary")
            self.assertEqual(qa_plans, 0)
            self.assertIsNotNone(event)
            self.assertFalse(json.loads(event["payload_json"])["strict_operational_qa_required"])


if __name__ == "__main__":
    unittest.main()
