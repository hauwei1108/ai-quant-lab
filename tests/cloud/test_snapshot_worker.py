"""Real snapshot command plus the private, bounded Linux worker transport."""
import contextlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools.broker.tests.test_broker_cli import broker_cli, FakeSimulationApi, fake_simulation_session, write_context

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("snapshot_worker_test_subject", ROOT / "deploy/host-broker/snapshot_worker.py")
worker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(worker)


class SnapshotSessionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.context = write_context(self.temp.name, mode="simulation")
        self.account = SimpleNamespace(account_type="F", signed=False)
        self.api = FakeSimulationApi(self.account)
        self.logins = self.logouts = self.sequence = 0
        self.clock, self.day = 0, "2026-10-14"
        @contextlib.contextmanager
        def factory(**_):
            self.logins += 1
            try:
                with fake_simulation_session(self.account, self.api) as session:
                    yield session
            finally:
                self.logouts += 1
        self.session = worker.SimulationReadSession(factory, lambda: self.clock, lambda: self.day)
        self.addCleanup(self.session.close)

    def read(self, command="simulation-snapshot"):
        self.sequence += 1
        output = self.root / f"workspace/risk/snapshots/read-{self.sequence}.json"
        result = worker.execute_snapshot(broker_cli, self.session, [command, "--context", str(self.context), "--output", str(output), "--check-orders", "--format", "json"])
        return result, output

    def test_two_real_snapshots_share_login_but_refresh_each_time(self):
        with patch.object(self.api, "update_status", wraps=self.api.update_status) as orders, patch.object(self.api, "list_positions", wraps=self.api.list_positions) as positions:
            first, first_path = self.read()
            second, second_path = self.read()
        self.assertEqual((first[0], second[0]), (0, 0))
        self.assertEqual((self.logins, self.logouts, orders.call_count, positions.call_count), (1, 0, 2, 2))
        self.assertNotEqual(json.loads(first_path.read_text())["snapshot_id"], json.loads(second_path.read_text())["snapshot_id"])
        self.assertEqual(self.api.place_order_calls + self.api.cancel_order_calls, 0)

    def test_context_is_revalidated_and_revocation_closes_existing_session(self):
        self.assertEqual(self.read()[0][0], 0)
        self.context.write_text('{"mode":"simulation","status":"inactive"}')
        result, output = self.read()
        self.assertNotEqual(result[0], 0)
        self.assertFalse(output.exists())
        self.assertEqual((self.logins, self.logouts), (1, 1))

    def test_failure_invalidates_session_without_resubmitting_or_retrying(self):
        self.assertEqual(self.read()[0][0], 0)
        with patch.object(self.api, "update_status", side_effect=TimeoutError("PRIVATE_SECRET")) as read:
            result, output = self.read()
        self.assertEqual(read.call_count, 1)
        self.assertFalse(output.exists())
        self.assertEqual(json.loads(result[1])["error"]["details"]["failure_kind"], "timeout")
        self.assertNotIn("PRIVATE", result[1])
        self.assertEqual((self.logins, self.logouts), (1, 1))
        self.assertEqual(self.read()[0][0], 0)
        self.assertEqual(self.logins, 2)

    def test_context_changed_during_read_cannot_publish_snapshot(self):
        def revoke(**_):
            self.context.write_text('task_id: broker-test\nmode: simulation\nstatus: inactive\n')
            return []
        with patch.object(self.api, "list_positions", side_effect=revoke):
            result, output = self.read()
        self.assertNotEqual(result[0], 0)
        self.assertFalse(output.exists())
        self.assertEqual((self.logins, self.logouts), (1, 1))

    def test_age_and_taipei_date_rotate_session(self):
        self.assertEqual(self.read()[0][0], 0)
        self.clock = worker.SESSION_MAX_AGE
        self.assertEqual(self.read()[0][0], 0)
        self.day = "2026-10-15"
        self.assertEqual(self.read()[0][0], 0)
        self.assertEqual((self.logins, self.logouts), (3, 2))

    def test_worker_rejects_orders_dry_run_and_duplicate_bindings(self):
        for command in ("execution-submit", "execution-cancel", "simulation-test-futures-order", "health"):
            self.assertNotEqual(self.read(command)[0][0], 0)
        args = ["simulation-snapshot", "--context", str(self.context), "--output", str(self.root / "workspace/risk/snapshots/test.json")]
        for extra in (["--dry-run"], ["--confirm-simulation"], ["--context", str(self.context)], ["--format", "text"]):
            self.assertNotEqual(worker.execute_snapshot(broker_cli, self.session, args + extra)[0], 0)
        self.assertEqual(self.logins, 0)


FAKE_SDK = '''
from pathlib import Path
from types import SimpleNamespace
import os, time
__version__ = "1.7.3"
ROOT = Path(__file__).parent
class ShioajiTimeoutError(TimeoutError): pass
class Shioaji:
    def __init__(self, *, simulation):
        assert simulation is True
        self.futopt_account=SimpleNamespace(account_type="F", signed=False)
    def login(self, **kwargs):
        with (ROOT / "logins").open("a") as f: f.write("1")
        return [self.futopt_account]
    def logout(self): pass
    def update_status(self, **kwargs):
        mode=(ROOT / "mode").read_text()
        os.write(1,b"PRIVATE_NATIVE_OUTPUT")
        if mode=="timeout": raise ShioajiTimeoutError("PRIVATE_SECRET")
        if mode=="slow": time.sleep(10)
    def list_trades(self): return []
    def list_positions(self, **kwargs): return []
    def margin(self, **kwargs):
        if (ROOT / "mode").read_text()=="post_write_slow":
            from tools.broker.bin import broker
            original=broker.write_json_artifact
            def delayed_write(path, payload):
                result=original(path,payload)
                time.sleep(10)
                return result
            broker.write_json_artifact=delayed_write
        return SimpleNamespace(available_margin=200000,equity=250000,equity_amount=250000,future_settle_profitloss=0)
'''


@unittest.skipUnless(os.name == "posix", "inherited private socket runs on the Linux Host")
class SnapshotProcessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name in ("tools/broker/bin/broker.py", "tools/broker/lib/session.py", "tools/broker/lib/snapshot_failures.py", "tools/common/cli_contract.py"):
            destination = self.root / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, destination)
        shutil.copyfile(ROOT / "deploy/host-broker/snapshot_worker.py", self.root / "snapshot_worker.py")
        (self.root / "venv/bin").mkdir(parents=True)
        (self.root / "venv/bin/python").symlink_to(sys.executable)
        (self.root / "shioaji.py").write_text(FAKE_SDK)
        (self.root / "yaml.py").write_text("import json\nsafe_load=json.loads\nYAMLError=json.JSONDecodeError\n")
        (self.root / "mode").write_text("ok")
        self.context = write_context(self.temp.name, mode="simulation")
        self.sequence = 0
        self.context.write_text(json.dumps({"task_id": "broker-test", "mode": "simulation", "status": "active"}))
        self.environment = {"PATH": os.environ.get("PATH", ""), "SHIOAJI_API_KEY": "fixture", "SHIOAJI_SECRET_KEY": "fixture", "PYTHONUTF8": "1"}
        self.reader = worker.SnapshotReader(self.root)
        self.addCleanup(self.reader.close)

    def read(self, **kwargs):
        self.sequence += 1
        self.output = self.root / f"workspace/risk/snapshots/process-{self.sequence}.json"
        return self.reader.read(["simulation-snapshot", "--context", str(self.context), "--output", str(self.output), "--check-orders", "--format", "json"], self.environment, **kwargs)

    def test_real_child_reuses_login_and_native_output_cannot_corrupt_protocol(self):
        for _ in range(2):
            result = self.read()
            self.assertEqual(result[0], 0, result)
            self.assertNotIn("PRIVATE", repr(result))
        self.assertEqual((self.root / "logins").read_text(), "1")
        process = self.reader.process
        self.reader.close()
        self.assertIsNotNone(process.poll())

    def test_timeout_kills_worker_and_next_read_starts_cleanly(self):
        self.assertEqual(self.read()[0], 0)
        self.reader.timeout = .2
        (self.root / "mode").write_text("slow")
        before = time.monotonic()
        failed = self.read()
        self.assertLess(time.monotonic() - before, 2)
        self.assertNotEqual(failed[0], 0)
        self.assertIsNone(self.reader.process)
        self.assertFalse(self.output.exists())
        (self.root / "mode").write_text("ok")
        self.reader.timeout = 5
        self.assertEqual(self.read()[0], 0)
        self.assertEqual((self.root / "logins").read_text(), "11")

    def test_disconnected_read_releases_worker_for_safety(self):
        self.assertEqual(self.read()[0], 0)
        (self.root / "mode").write_text("slow")
        before = time.monotonic()
        result = self.read(cancelled=lambda: time.monotonic() - before > .1)
        self.assertNotEqual(result[0], 0)
        self.assertLess(time.monotonic() - before, 2)
        self.assertIsNone(self.reader.process)
        self.assertFalse(self.output.exists())

    def test_secret_rotation_replaces_child_without_exporting_secret(self):
        self.assertEqual(self.read()[0], 0)
        first = self.reader.process
        self.environment["SHIOAJI_API_KEY"] = "different-fixture"
        result = self.read()
        self.assertEqual(result[0], 0, result)
        self.assertNotIn("different-fixture", repr(result))
        self.assertIsNotNone(first.poll())
        self.assertEqual((self.root / "logins").read_text(), "11")

    def test_cancellation_after_artifact_write_removes_only_its_own_output(self):
        (self.root / "mode").write_text("post_write_slow")
        retained = self.root / "workspace/risk/snapshots/existing.json"
        retained.parent.mkdir(parents=True, exist_ok=True)
        retained.write_text("existing snapshot")
        result = self.read(cancelled=lambda: hasattr(self, "output") and self.output.exists())
        self.assertNotEqual(result[0], 0)
        self.assertIsNone(self.reader.process)
        self.assertFalse(self.output.exists())
        self.assertFalse(self.output.with_suffix(".json.tmp").exists())
        self.assertEqual(retained.read_text(), "existing snapshot")


if __name__ == "__main__":
    unittest.main()
