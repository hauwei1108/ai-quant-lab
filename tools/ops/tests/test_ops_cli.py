from __future__ import annotations

import importlib.util
import json
import shutil
import sqlite3
import tempfile
import threading
import unittest
from argparse import Namespace
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import yaml


REPOSITORY_ROOT = Path(__file__).resolve().parents[3]


def load_ops_module():
    spec = importlib.util.spec_from_file_location(
        "ai_quant_lab_ops", REPOSITORY_ROOT / "tools" / "ops" / "bin" / "ops.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


OPS = load_ops_module()


class OpsCliTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.db = self.root / "runtime.sqlite3"
        self.migrations = self.root / "migrations"
        self.migrations.mkdir()
        shutil.copy2(
            REPOSITORY_ROOT / "tools" / "ops" / "migrations" / "001_initial.sql",
            self.migrations / "001_initial.sql",
        )
        self.originals = {
            "ROOT": OPS.ROOT,
            "DEFAULT_DB": OPS.DEFAULT_DB,
            "MIGRATIONS_ROOT": OPS.MIGRATIONS_ROOT,
            "DEFAULT_EVIDENCE_ROOT": OPS.DEFAULT_EVIDENCE_ROOT,
            "AUTOMATION_ROOT": OPS.AUTOMATION_ROOT,
        }
        OPS.ROOT = self.root
        OPS.DEFAULT_DB = self.db
        OPS.MIGRATIONS_ROOT = self.migrations
        OPS.DEFAULT_EVIDENCE_ROOT = self.root / "evidence"
        OPS.AUTOMATION_ROOT = self.root / "automations"
        OPS.command_db_init(Namespace(db=str(self.db)))
        self.binding = self.root / "binding.yaml"
        self.binding.write_text("value: 1\n", encoding="utf-8")
        self.manifest = self.root / "release.yaml"
        self.manifest.write_text(
            yaml.safe_dump(
                {
                    "operational_release_manifest_schema_version": 1,
                    "release_id": "test-release",
                    "version": "1.0.0-rc1",
                    "bindings": [
                        {
                            "name": "binding",
                            "path": "binding.yaml",
                            "sha256": OPS.digest(self.binding),
                        }
                    ],
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        OPS.command_release_create(Namespace(db=str(self.db), manifest=str(self.manifest)))
        OPS.command_release_freeze(Namespace(db=str(self.db), release_id="test-release"))
        self.contract = self.root / "contract.yaml"
        self.contract.write_text(
            yaml.safe_dump(
                {
                    "automation_validation_contract_schema_version": 2,
                    "version": "test",
                    "schedules": [
                        self.schedule_definition("day", "day", "08:15", 0),
                        self.schedule_definition("night", "night", "15:00", 0),
                        self.schedule_definition("cross", "night", "05:00", 1),
                    ],
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )

    def tearDown(self):
        for key, value in self.originals.items():
            setattr(OPS, key, value)
        self.temporary.cleanup()

    @staticmethod
    def schedule_definition(schedule_id, session, scheduled_time, offset):
        return {
            "schedule_id": schedule_id,
            "session": session,
            "scheduled_time": scheduled_time,
            "cycle_day_offset": offset,
            "start_deadline_seconds": 60,
            "terminal_deadline_seconds": 600,
            "readiness_success_outcomes": ["completed"],
            "readiness_transaction_states": {"completed": ["safe_cash"]},
            "new_risk_prerequisites": [],
        }

    def open_cycle(self, trading_date="2026-07-30"):
        return OPS.command_cycle_open(
            Namespace(
                db=str(self.db),
                release_id="test-release",
                trading_date=trading_date,
                rehearsal=True,
                at=f"{trading_date}T08:00:00+08:00",
            )
        )

    def claim_and_terminal(self, cycle_id, schedule_id, scheduled_at):
        claim = OPS.command_schedule_claim(
            Namespace(
                db=str(self.db),
                cycle_id=cycle_id,
                schedule_id=schedule_id,
                attempt=1,
                scheduled_at=scheduled_at,
                claimant="test-agent",
                lease_seconds=3600,
                at=scheduled_at,
            )
        )
        terminal_at = (datetime.fromisoformat(scheduled_at) + timedelta(minutes=5)).isoformat()
        return OPS.command_schedule_terminal(
            Namespace(
                db=str(self.db),
                cycle_id=cycle_id,
                schedule_id=schedule_id,
                attempt=1,
                claim_token=claim["claim_token"],
                outcome="completed",
                transaction_state="safe_cash",
                governance_state="async_completed",
                artifact=None,
                at=terminal_at,
            )
        )

    def test_db_pragmas_schema_and_release_drift(self):
        verified = OPS.command_db_verify(Namespace(db=str(self.db)))
        self.assertTrue(verified["passed"])
        self.assertEqual(verified["journal_mode"], "wal")
        release = OPS.command_release_verify(
            Namespace(db=str(self.db), release_id="test-release")
        )
        self.assertTrue(release["passed"])
        self.binding.write_text("value: 2\n", encoding="utf-8")
        with self.assertRaises(OPS.CliError) as raised:
            OPS.command_release_verify(
                Namespace(db=str(self.db), release_id="test-release")
            )
        self.assertEqual(raised.exception.error_code, "release_verification_failed")

    def test_claim_is_atomic_and_duplicate_is_rejected(self):
        cycle_id = self.open_cycle()["cycle_id"]
        arguments = Namespace(
            db=str(self.db),
            cycle_id=cycle_id,
            schedule_id="day",
            attempt=1,
            scheduled_at="2026-07-30T08:15:00+08:00",
            claimant="test-agent",
            lease_seconds=300,
            at="2026-07-30T08:15:00+08:00",
        )
        outcomes = []

        def claim():
            try:
                OPS.command_schedule_claim(arguments)
                outcomes.append("won")
            except OPS.CliError as exc:
                outcomes.append(exc.error_code)

        threads = [threading.Thread(target=claim) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertCountEqual(outcomes, ["won", "schedule_claim_conflict"])

    def test_canary_activation_accepts_verified_report_preflight_schema(self):
        preflight = self.root / "operational-preflight.json"
        preflight.write_text(
            json.dumps(
                {
                    "operational_preflight_result_schema_version": 1,
                    "target": "offline_release",
                    "decision": "offline_release_ready",
                    "offline_verified": True,
                    "manifest": {"release_id": "test-release"},
                    "release_decision": {
                        "path": "workspace/decisions/test.md",
                        "sha256": "a" * 64,
                    },
                }
            ),
            encoding="utf-8",
        )
        configuration = self.root / "configuration.json"
        configuration.write_text(
            json.dumps({"status": "verified"}),
            encoding="utf-8",
        )
        result = OPS.command_release_activate_canary(
            Namespace(
                db=str(self.db),
                release_id="test-release",
                preflight=str(preflight),
                configuration_evidence=[str(configuration)],
            )
        )
        self.assertEqual(result["state"], "canary")
        self.assertEqual(result["live_effect"], "none")

    def test_lease_expiry_is_persisted_and_retry_requires_expired_attempt(self):
        cycle_id = self.open_cycle()["cycle_id"]
        claim = OPS.command_schedule_claim(
            Namespace(
                db=str(self.db),
                cycle_id=cycle_id,
                schedule_id="day",
                attempt=1,
                scheduled_at="2026-07-30T08:15:00+08:00",
                claimant="test-agent",
                lease_seconds=30,
                at="2026-07-30T08:15:00+08:00",
            )
        )
        with self.assertRaises(OPS.CliError) as raised:
            OPS.command_schedule_heartbeat(
                Namespace(
                    db=str(self.db),
                    cycle_id=cycle_id,
                    schedule_id="day",
                    attempt=1,
                    claim_token=claim["claim_token"],
                    lease_seconds=30,
                    at="2026-07-30T08:16:00+08:00",
                )
            )
        self.assertEqual(raised.exception.error_code, "lease_expired")
        status = OPS.command_cycle_status(Namespace(db=str(self.db), cycle_id=cycle_id))
        self.assertEqual(status["schedules"][0]["state"], "expired")
        retry = OPS.command_schedule_claim(
            Namespace(
                db=str(self.db),
                cycle_id=cycle_id,
                schedule_id="day",
                attempt=2,
                scheduled_at="2026-07-30T08:18:00+08:00",
                claimant="test-agent",
                lease_seconds=30,
                at="2026-07-30T08:18:00+08:00",
            )
        )
        self.assertEqual(retry["attempt"], 2)

    def test_complete_rehearsal_cycle_readiness_and_state_machine(self):
        cycle_id = self.open_cycle()["cycle_id"]
        self.claim_and_terminal(cycle_id, "day", "2026-07-30T08:15:00+08:00")
        self.claim_and_terminal(cycle_id, "night", "2026-07-30T15:00:00+08:00")
        self.claim_and_terminal(cycle_id, "cross", "2026-07-31T05:00:00+08:00")
        readiness = OPS.command_cycle_readiness(
            Namespace(
                db=str(self.db),
                cycle_id=cycle_id,
                contract=str(self.contract),
                required=["day", "night", "cross"],
            )
        )
        self.assertEqual(readiness["decision"], "operational_ready")
        self.assertFalse(readiness["canary_eligible"])
        for state in ["transaction_safe", "governance_pending", "completed"]:
            result = OPS.command_cycle_finalize(
                Namespace(
                    db=str(self.db),
                    cycle_id=cycle_id,
                    state=state,
                    reason=None,
                    at="2026-07-31T05:20:00+08:00",
                )
            )
            self.assertEqual(result["state"], state)
        self.assertFalse(result["canary_eligible"])
        self.assertFalse(result["release_promoted"])

    def test_watchdog_detects_without_trading_authority(self):
        cycle_id = self.open_cycle()["cycle_id"]
        result = OPS.command_schedule_watchdog(
            Namespace(
                db=str(self.db),
                release_id="test-release",
                cycle_id=cycle_id,
                contract=str(self.contract),
                at="2026-07-31T06:00:00+08:00",
            )
        )
        self.assertEqual(len(result["new_alerts"]), 3)
        self.assertFalse(result["investment_agent_started"])
        self.assertFalse(result["risk_access"])
        self.assertFalse(result["broker_access"])
        self.assertFalse(result["secret_access"])
        self.assertFalse(result["new_risk"])

    def test_unsupported_partial_fill_state_is_fail_closed_for_readiness(self):
        cycle_id = self.open_cycle()["cycle_id"]
        claim = OPS.command_schedule_claim(
            Namespace(
                db=str(self.db),
                cycle_id=cycle_id,
                schedule_id="day",
                attempt=1,
                scheduled_at="2026-07-30T08:15:00+08:00",
                claimant="test-agent",
                lease_seconds=300,
                at="2026-07-30T08:15:00+08:00",
            )
        )
        OPS.command_schedule_terminal(
            Namespace(
                db=str(self.db),
                cycle_id=cycle_id,
                schedule_id="day",
                attempt=1,
                claim_token=claim["claim_token"],
                outcome="failed_closed",
                transaction_state="unsafe_or_unknown",
                governance_state="async_pending",
                artifact=None,
                at="2026-07-30T08:16:00+08:00",
            )
        )
        with self.assertRaises(OPS.CliError) as raised:
            OPS.command_cycle_readiness(
                Namespace(
                    db=str(self.db),
                    cycle_id=cycle_id,
                    contract=str(self.contract),
                    required=["day"],
                )
            )
        self.assertEqual(raised.exception.error_code, "cycle_not_ready")

    def test_export_verify_and_rebuild_reproduces_state(self):
        cycle_id = self.open_cycle()["cycle_id"]
        self.claim_and_terminal(cycle_id, "day", "2026-07-30T08:15:00+08:00")
        evidence_root = self.root / "export"
        exported = OPS.command_evidence_export(
            Namespace(db=str(self.db), output_root=str(evidence_root))
        )
        self.assertGreater(exported["exported_count"], 0)
        verified = OPS.command_evidence_verify(
            Namespace(evidence_root=str(evidence_root))
        )
        self.assertTrue(verified["passed"])
        rebuilt = self.root / "rebuilt.sqlite3"
        result = OPS.command_evidence_rebuild(
            Namespace(evidence_root=str(evidence_root), target_db=str(rebuilt))
        )
        self.assertTrue(result["passed"])
        source_status = OPS.command_cycle_status(
            Namespace(db=str(self.db), cycle_id=cycle_id)
        )
        rebuilt_status = OPS.command_cycle_status(
            Namespace(db=str(rebuilt), cycle_id=cycle_id)
        )
        self.assertEqual(source_status["cycle"], rebuilt_status["cycle"])
        self.assertEqual(source_status["schedules"], rebuilt_status["schedules"])

    def test_runtime_events_are_append_only(self):
        self.open_cycle()
        with closing(sqlite3.connect(self.db)) as connection:
            with self.assertRaises(sqlite3.DatabaseError):
                connection.execute("DELETE FROM runtime_events")

    def test_ops_preflight_rejects_shared_or_missing_trace(self):
        trace = self.root / "trace.json"
        trace.write_text(
            json.dumps(
                {
                    "runtime_replay_trace_schema_version": 1,
                    "scenario_id": "day-cash",
                    "decision": "passed",
                }
            ),
            encoding="utf-8",
        )
        manifest = self.root / "preflight.yaml"
        manifest.write_text(
            yaml.safe_dump(
                {
                    "ops_preflight_manifest_schema_version": 1,
                    "release_id": "test-release",
                    "required_scenarios": ["day-cash", "night-cash"],
                    "scenarios": [
                        {
                            "scenario_id": "day-cash",
                            "trace_path": "trace.json",
                            "trace_sha256": OPS.digest(trace),
                        },
                        {
                            "scenario_id": "night-cash",
                            "trace_path": "trace.json",
                            "trace_sha256": OPS.digest(trace),
                        },
                    ],
                }
            ),
            encoding="utf-8",
        )
        with self.assertRaises(OPS.CliError) as raised:
            OPS.command_preflight_run(Namespace(manifest=str(manifest)))
        self.assertEqual(raised.exception.error_code, "ops_preflight_blocked")

    def test_replay_rerun_creates_distinct_immutable_trace(self):
        automation = OPS.AUTOMATION_ROOT / "test-automation"
        automation.mkdir(parents=True)
        config = automation / "automation.toml"
        config.write_text(
            'prompt = "先執行 ops schedule claim 再工作"\n',
            encoding="utf-8",
        )
        scenario = self.root / "scenario.yaml"
        scenario.write_text(
            yaml.safe_dump(
                {
                    "runtime_replay_scenario_schema_version": 1,
                    "scenario_id": "rerun-test",
                    "automation_prompt_bindings": [
                        {
                            "automation_id": "test-automation",
                            "config_sha256": OPS.digest(config),
                            "required_prompt_fragment": "ops schedule claim",
                        }
                    ],
                    "steps": [
                        {
                            "id": "exact-test",
                            "type": "unittest",
                            "args": ["tools.example.tests.ExampleTests.test_pass"],
                            "expected_exit": 0,
                            "assert": [{"path": "status", "equals": "passed"}],
                        }
                    ],
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        completed = type(
            "Completed",
            (),
            {"returncode": 0, "stdout": "", "stderr": "OK"},
        )()
        with patch.object(OPS.subprocess, "run", return_value=completed):
            first = OPS.command_replay_cycle(
                Namespace(scenario=str(scenario), trace_output=None)
            )
            second = OPS.command_replay_cycle(
                Namespace(scenario=str(scenario), trace_output=None)
            )
        self.assertNotEqual(first["trace"]["path"], second["trace"]["path"])
        self.assertTrue((self.root / first["trace"]["path"]).is_file())
        self.assertTrue((self.root / second["trace"]["path"]).is_file())
        self.assertFalse(first["idempotent_replay"])
        self.assertFalse(second["idempotent_replay"])

    def test_health_never_reads_secret_environment_variables(self):
        health = OPS.command_health(Namespace(db=str(self.db)))
        self.assertEqual(health["secret_environment_variables_read"], [])
        self.assertFalse(health["risk_access"])
        self.assertFalse(health["broker_access"])


if __name__ == "__main__":
    unittest.main()
