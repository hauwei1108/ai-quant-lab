"""Actual Go control event transport into the existing atomic diagnostic spool."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "deploy/host/market_input_diagnostics.py"


@unittest.skipUnless(os.name == "posix", "Production diagnostic spool uses Linux flock")
class HostControlDiagnosticTests(unittest.TestCase):
    def emit(self, spool, event):
        environment = {key: value for key, value in os.environ.items() if not key.startswith(("AWS_", "SHIOAJI_", "FINMIND_", "OPENAI_"))}
        environment["AIQL_AGENT_PAPER_LOG_SPOOL_DIR"] = str(spool)
        return subprocess.run([sys.executable, "-B", str(SOURCE), "record-control"], input=event,
                              capture_output=True, text=True, env=environment, timeout=2)

    def event(self):
        return {"stage": "portfolio.runtime.reconcile", "status": "failed", "error_code": "broker_snapshot_failed",
                "occurred_at": "2026-10-18T12:00:00+08:00", "details": {"failure_stage": "orders_refresh",
                "failure_kind": "maintenance", "exception_type": "SystemMaintenance", "elapsed_ms": 5000,
                "provider_code": 503, "tool_exit_code": 6, "account": "PRIVATE_ACCOUNT", "message": "PRIVATE_TRACE",
                "rationale": "PRIVATE_MODEL"}}

    def test_finite_cause_reaches_real_spool_without_private_fields(self):
        with tempfile.TemporaryDirectory() as folder:
            spool = Path(folder) / "spool"
            result = self.emit(spool, json.dumps(self.event()))
            self.assertEqual(result.returncode, 0, result.stderr)
            files = list(spool.glob("*.json"))
            self.assertEqual(len(files), 1)
            self.assertEqual(list(spool.glob("*.pending")), [])
            self.assertEqual(files[0].stat().st_mode & 0o777, 0o600)
            raw = files[0].read_text()
            self.assertNotIn("PRIVATE_", raw + result.stdout + result.stderr)
            event = json.loads(json.loads(raw)[0]["message"])
            self.assertEqual(event["details"]["exception_type"], "SystemMaintenance")
            self.assertEqual(event["details"]["failure_stage"], "orders_refresh")
            self.assertEqual(event["details"]["provider_code"], 503)

    def test_busy_or_full_sink_is_bounded_and_never_replaces_existing_records(self):
        import fcntl
        for mode in ("busy", "full", "symlink"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as folder:
                root = Path(folder); spool = root / "spool"; spool.mkdir()
                with (spool / "upload.lock").open("a+") as lock:
                    if mode == "busy": fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    elif mode == "full":
                        for index in range(16): (spool / f"existing-{index}.json").write_text("retain")
                    else:
                        linked = root / "linked"; linked.symlink_to(spool, target_is_directory=True); spool = linked
                    before = {p.name:p.read_bytes() for p in spool.glob("*.json")}
                    started = time.monotonic(); result = self.emit(spool, json.dumps(self.event()))
                    self.assertLess(time.monotonic() - started, 1)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual({p.name:p.read_bytes() for p in spool.glob("*.json")}, before)
                    self.assertEqual(list(spool.glob("*.pending")), [])

    def test_invalid_control_payload_cannot_become_spool_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            spool=Path(folder)/"spool"
            for raw in ("PRIVATE_RAW", "x"*4097, "{}", json.dumps({**self.event(), "stage":"PRIVATE_TRACE"}), json.dumps({**self.event(), "occurred_at":"2026-10-18T12:00:00"})):
                self.assertNotEqual(self.emit(spool, raw).returncode, 0)
            self.assertFalse(spool.exists())


if __name__ == "__main__": unittest.main()
