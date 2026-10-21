import argparse
import copy
import importlib.util
import json
import hashlib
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
    def test_control_rehearsal_rejects_legacy_incomplete_or_tampered_proof(self):
        trace = [{"type": name, "at": "2026-09-08T00:00:00+08:00", "sha256": "b" * 64} for name in ("cycle.opened", "schedule.claimed", "schedule.heartbeat", "schedule.terminal")]
        proof = {"agent_paper_control_smoke_schema_version": 2, "control_trace": trace,
                 "control_checks": {name: True for name in ("cycle_created", "claim_acquired", "duplicate_claim_rejected", "invalid_token_rejected", "heartbeat_recorded", "terminal_recorded", "terminal_replay_idempotent", "terminal_conflict_rejected", "terminal_readback", "event_chain_valid")},
                 "control_trace_sha256": hashlib.sha256(OPS.canonical(trace).encode()).hexdigest()}
        self.assertTrue(OPS.control_rehearsal_checks_valid(proof))
        for fault in ("legacy", "missing_terminal", "false_check", "tampered_hash"):
            broken = copy.deepcopy(proof)
            if fault == "legacy": broken["agent_paper_control_smoke_schema_version"] = 1
            if fault == "missing_terminal": broken["control_trace"].pop()
            if fault == "false_check": broken["control_checks"]["terminal_readback"] = False
            if fault == "tampered_hash": broken["control_trace_sha256"] = "c" * 64
            with self.subTest(fault=fault): self.assertFalse(OPS.control_rehearsal_checks_valid(broken))

    def test_absolute_runtime_context_is_limited_to_the_sqlite_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            runtime = pathlib.Path(temporary)
            database = runtime / "runtime.sqlite3"
            context = runtime / "agent-paper-control-context.pending.json"
            context.write_text('{"context":"bounded"}\n', encoding="utf-8")
            self.assertEqual(
                OPS.experimental_paper_runtime_context_path(str(context), database),
                context.resolve(),
            )
            wrong = runtime / "other-context.json"
            wrong.write_text("{}\n", encoding="utf-8")
            with self.assertRaises(OPS.CliError):
                OPS.experimental_paper_runtime_context_path(str(wrong), database)

    def test_lightweight_entry_activates_after_same_context_zero_order_smoke(self):
        self._assert_lightweight_entry(0)

    def test_next_day_entry_can_be_resumed_without_changing_its_authority(self):
        self._assert_lightweight_entry(1)

    def _assert_lightweight_entry(self, start_offset):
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
                trace = [{"type": name, "at": timestamp, "sha256": "b" * 64} for name in ("cycle.opened", "schedule.claimed", "schedule.heartbeat", "schedule.terminal")]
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
                        "agent_paper_control_smoke_schema_version": 2,
                        "control_checks": {name: True for name in ("cycle_created", "claim_acquired", "duplicate_claim_rejected", "invalid_token_rejected", "heartbeat_recorded", "terminal_recorded", "terminal_replay_idempotent", "terminal_conflict_rejected", "terminal_readback", "event_chain_valid")},
                        "control_trace": trace,
                        "control_trace_sha256": hashlib.sha256(OPS.canonical(trace).encode()).hexdigest(),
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

            trading_day = datetime.now(OPS.TAIPEI).date() + timedelta(days=start_offset)
            while not OPS.is_taifex_trading_date(trading_day):
                trading_day += timedelta(days=1)
            entry = {
                "entry_id": "daily-paper-test",
                "starts_on": trading_day.isoformat(),
                "authorized_at": datetime.now(OPS.TAIPEI).isoformat(),
                "expires_at": datetime.combine(
                    trading_day + timedelta(days=90),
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

                resumed = OPS.command_release_activate_experimental_paper(args)
                self.assertTrue(resumed["idempotent_replay"])
                original_context = context_path.read_bytes()
                context_path.write_bytes(original_context + b" ")
                with self.assertRaises(OPS.CliError):
                    OPS.command_release_activate_experimental_paper(args)
                context_path.write_bytes(original_context)

                next_day = datetime.now(OPS.TAIPEI) + timedelta(days=1)
                class ResumeDate(datetime):
                    @classmethod
                    def now(cls, tz=None):
                        return next_day
                with mock.patch.object(OPS,"datetime",ResumeDate):
                    resumed = OPS.command_release_activate_experimental_paper(args)
                    self.assertTrue(resumed["idempotent_replay"])
                with mock.patch.object(OPS,"validate_experimental_paper_entry",return_value=(entry_path,entry,"f"*64)):
                    with self.assertRaises(OPS.CliError):
                        OPS.command_release_activate_experimental_paper(args)
                next_day += timedelta(days=91)
                with mock.patch.object(OPS,"datetime",ResumeDate):
                    with self.assertRaises(OPS.CliError):
                        OPS.command_release_activate_experimental_paper(args)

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
