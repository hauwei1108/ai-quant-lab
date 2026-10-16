"""Exercise recovery guards and the real nonce-only Broker command surface."""
import base64
import contextlib
import datetime as dt
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import os
import subprocess
import sys
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
NOW = dt.datetime(2026, 10, 1, 19, 20, tzinfo=dt.timezone(dt.timedelta(hours=8)))
IMAGE = "681311246911.dkr.ecr.ap-east-2.amazonaws.com/runtime@sha256:" + "a" * 64


class PortfolioRecoveryTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("portfolio_recovery", ROOT / "deploy/host/portfolio_recovery.py")
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.paper = self.root / "paper"
        (self.paper / "runtime").mkdir(parents=True)
        (self.paper / "workspace/automation/runtime-control/contexts").mkdir(parents=True)
        (self.root / "deployments").mkdir()
        (self.root / "deployments/paper.current").write_text(IMAGE)
        self.context = self.paper / "runtime/agent-paper-runtime-context.json"
        self.context.write_text(json.dumps({"daily_context_schema_version": 1, "mode": "paper", "status": "active", "operational_release_id": "fixture-release", "exact_image_digest": IMAGE,
            "not_before": (NOW-dt.timedelta(days=1)).isoformat(), "expires_at": (NOW+dt.timedelta(days=1)).isoformat()}))
        self.program = self.paper / "workspace/automation/runtime-control/contexts/fixture-release-portfolio-program.json"
        self.program.write_text('{"task_id":"fixture-portfolio"}')
        self.broker_context = self.paper / "workspace/automation/agent-paper-broker-context.json"
        self.broker_context.write_text('{"task_id":"fixture-portfolio","trading":true}')
        self.calls = []
        self.live = "created"
        self.positions = 0
        self.position_rows = None
        self.unknown_orders = 0
        self.active_orders = 0
        self.pending = False
        self.day_held = False
        self.multi_day_held = False
        self.reconcile_failure = False
        self.enable_failure = False
        self.invocation_changed = False
        self.mode = "paused"
        self.snapshot_failure = False
        self.change_during_snapshot = False
        self.touch_gate_during_enable = False
        self.change_during_enable = False
        self.trial_active = False
        self.trial_queued = False
        self.controller = self.module.PortfolioRecovery(
            self.root, runner=self.run_command, now=lambda: NOW,
            locks=lambda *args: contextlib.nullcontext(), share_file=lambda p: None,
            emit=lambda *args: None,
        )

    def run_command(self, command, **kwargs):
        self.calls.append(command)
        text = " ".join(command)
        code, output = 0, ""
        if command[:2] == ["systemctl", "show"]:
            blocks = []
            for unit in command[2:-1]:
                if unit.endswith(".timer"):
                    active = (self.mode == "active" and unit in self.module.PORTFOLIO_TIMERS) or (self.trial_active and unit in self.module.TRIAL_TIMERS)
                    state = "LoadState=loaded\nUnitFileState=" + ("enabled" if active else "disabled") + "\nActiveState=" + ("active" if active else "inactive")
                else:
                    job = "123/start" if self.trial_queued and "qualified-paper-trial" in unit else "0"
                    state = "LoadState=loaded\nActiveState=inactive\nJob=" + job + "\nInvocationID=" + ("changed" if self.invocation_changed else "original")
                blocks.append("Id=" + unit + "\n" + state)
            output = "\n\n".join(blocks)
        elif command[:2] == ["systemctl", "is-active"]:
            output = "active"
        elif command[:2] == ["systemctl", "enable"]:
            self.mode = "active"
            if self.change_during_enable: self.invocation_changed = True
            if self.touch_gate_during_enable:
                gate = self.root / "host/RECOVERY_REQUIRES_RECONCILIATION"
                stamp = gate.stat().st_mtime_ns + 1_000_000_000
                os.utime(gate, ns=(stamp, stamp))
            code = 1 if self.enable_failure else 0
        elif command[:2] == ["systemctl", "disable"]:
            self.mode = "paused"
        elif "inspect" in command:
            output = self.live if command[-1] == "aiql-live" else "running|healthy|" + IMAGE
        elif "readlink" in command:
            output = "/opt/aiql/host-broker/releases/" + "a" * 64
        elif "test" in command:
            pass
        elif "paper-portfolio status" in text:
            output = json.dumps({"status": "observed", "release_id": "fixture-release", "program_sha256": "b" * 64,
                "day_lane_flat": not self.day_held, "multi_day_held": self.multi_day_held, "pending_order": self.pending, "simulation": True, "live_effect": "none"})
        elif "simulation-snapshot" in text:
            if self.snapshot_failure:
                code, output = 6, '{"status":"error","error":{"code":"sdk_unavailable","message":"PRIVATE_SECRET"}}'
            else:
                output_path = command[command.index("--output") + 1]
                host_path = self.paper / output_path.removeprefix("/opt/aiql/")
                snapshot = {"schema_version": 1, "snapshot_id": "snapshot-fixture", "source_tool": "broker", "verified": True,
                    "environment": "simulation", "simulation": True, "production_accessed": False, "test_fixture": False,
                    "identifiers_redacted": True, "as_of": NOW.isoformat(), "current_total_contracts": self.positions,
                    "positions": self.position_rows if self.position_rows is not None else ([] if self.positions == 0 else [{"quantity": self.positions}]),
                    "position_count": self.positions, "orders_verified": True, "order_count": self.unknown_orders,
                    "active_order_count": self.active_orders, "unknown_order_count": self.unknown_orders}
                raw = json.dumps(snapshot).encode()
                host_path.parent.mkdir(parents=True, exist_ok=True)
                host_path.write_bytes(raw)
                output = json.dumps({"schema_version": "1", "tool": "broker", "command": "simulation-snapshot", "status": "ok",
                    "data": {**snapshot, "artifact": str(host_path), "sha256": hashlib.sha256(raw).hexdigest()}})
                if self.change_during_snapshot: self.invocation_changed = True
        elif "paper-portfolio exchange-date" in text:
            output = '{"status":"resolved","trading_date":"2026-10-02"}'
        elif "paper-portfolio reconcile" in text:
            code = 1 if self.reconcile_failure else 0
            output = '{"status":"reconciled","day_lane_flat":true,"multi_day_held":false,"pending_order":false,"simulation":true,"live_effect":"none"}'
        else:
            self.fail("Unexpected command: " + text)
        return types.SimpleNamespace(returncode=code, stdout=output, stderr="PRIVATE_SECRET" if code else "")

    def request(self, mode="verify", **changes):
        body = {"portfolio_recovery_schema_version": 1, "mode": mode, "release_id": "fixture-release",
            "context_sha256": hashlib.sha256(self.context.read_bytes()).hexdigest(), "program_sha256": "b" * 64,
            "image_digest": IMAGE, "issued_at": (NOW - dt.timedelta(seconds=10)).isoformat(),
            "expires_at": (NOW + dt.timedelta(minutes=5)).isoformat()}
        body.update(changes)
        return base64.urlsafe_b64encode(json.dumps(body).encode()).decode().rstrip("=")

    def test_paused_portfolio_with_retained_context_can_query_without_overwriting_it(self):
        before = self.context.read_bytes(), self.broker_context.read_bytes()
        result = self.controller.execute("inspect")
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["context_not_before"], (NOW-dt.timedelta(days=1)).isoformat())
        self.assertEqual(result["context_expires_at"], (NOW+dt.timedelta(days=1)).isoformat())
        self.assertTrue(result["safe_for_resume"])
        self.assertEqual(before, (self.context.read_bytes(), self.broker_context.read_bytes()))
        snapshot_call = next(c for c in self.calls if "simulation-snapshot" in c)
        self.assertIn("--check-orders", snapshot_call)
        self.assertIn("agent-paper-observation-", snapshot_call[snapshot_call.index("--context") + 1])
        self.assertFalse(list((self.paper / "workspace/automation").glob("agent-paper-observation-*.json")))
        self.assertFalse(list((self.paper / "workspace/risk/snapshots").glob("*.json")))
        self.assertFalse(any(c[:2] == ["systemctl", "enable"] for c in self.calls))

    def test_verify_reconciles_without_enabling_timers(self):
        result = self.controller.execute("verify", self.request())
        self.assertEqual(result["status"], "verified_not_resumed")
        self.assertTrue(any("reconcile" in c for c in self.calls))
        self.assertFalse(any(c[:2] == ["systemctl", "enable"] for c in self.calls))

    def test_inspect_exposes_bounded_position_facts_without_account_fields(self):
        self.positions = 1
        self.pending = True
        self.position_rows = [{"code": "TMFJ6", "direction": "Sell", "quantity": 1,
                               "price": 49066, "last_price": 49070, "pnl": -40,
                               "account_id": "PRIVATE_ACCOUNT", "message": "PRIVATE_SECRET"}]
        before = self.context.read_bytes(), self.broker_context.read_bytes()
        result = self.controller.execute("inspect")
        self.assertEqual(result["position_observation"], [{"code": "TMFJ6", "direction": "Sell",
                         "quantity": 1, "price": 49066, "last_price": 49070, "pnl": -40}])
        self.assertFalse(result["safe_for_resume"])
        self.assertNotIn("PRIVATE", json.dumps(result))
        self.assertEqual(before, (self.context.read_bytes(), self.broker_context.read_bytes()))
        self.assertFalse(any("execution-submit" in c or "execution-cancel" in c or "reconcile" in c for c in self.calls))

    def test_position_observation_redacts_unknown_strings_and_nonfinite_numbers(self):
        self.positions = 1
        self.position_rows = [{"code": "PRIVATE_ACCOUNT", "direction": "PRIVATE_SECRET",
                               "quantity": True, "price": float("nan"), "last_price": float("inf"), "pnl": {"secret": "PRIVATE"}}]
        result = self.controller.execute("inspect")
        self.assertEqual(result["position_observation"], [{"code": None, "direction": None,
                         "quantity": None, "price": None, "last_price": None, "pnl": None}])
        self.assertNotIn("PRIVATE", json.dumps(result))

    def test_position_observation_is_bounded_and_cannot_break_recovery_on_large_integers(self):
        for value in (10**309, -(10**309), 1e13, True, {}, []):
            with self.subTest(value_type=type(value).__name__):
                result = self.module.position_observation([{"quantity": value, "price": value,
                                                          "last_price": value, "pnl": value}])
                self.assertEqual(result, [{"code": None, "direction": None, "quantity": None,
                                           "price": None, "last_price": None, "pnl": None}])
        for rows in (None, {}, [{}] * 3, [None]):
            self.assertIsNone(self.module.position_observation(rows))

    def test_verify_reconciles_under_safety_gate_without_mutating_it(self):
        gate = self.controller.gate
        gate.parent.mkdir(parents=True, exist_ok=True)
        for contents in (b"", b"existing-safety-gate"):
            with self.subTest(contents=contents):
                gate.write_bytes(contents)
                before = gate.read_bytes(), gate.stat().st_mtime_ns
                context_before = self.context.read_bytes(), self.broker_context.read_bytes()
                self.calls.clear()
                result = self.controller.execute("verify", self.request())
                self.assertEqual(result["status"], "verified_not_resumed")
                self.assertTrue(result["gate_present"])
                self.assertTrue(result["reconciled"])
                self.assertFalse(result["safe_for_resume"])
                self.assertEqual(before, (gate.read_bytes(), gate.stat().st_mtime_ns))
                self.assertEqual(context_before, (self.context.read_bytes(), self.broker_context.read_bytes()))
                self.assertTrue(any("reconcile" in c for c in self.calls))
                self.assertFalse(any(c[:2] in (["systemctl", "enable"], ["systemctl", "disable"]) for c in self.calls))

    def test_verify_retains_gate_on_failed_or_unsafe_reconciliation(self):
        gate = self.controller.gate
        gate.parent.mkdir(parents=True, exist_ok=True)
        gate.write_bytes(b"")
        for key, value in (("positions", 1), ("unknown_orders", 1), ("active_orders", 1), ("reconcile_failure", True), ("snapshot_failure", True), ("live", "running"), ("pending", True), ("change_during_snapshot", True)):
            with self.subTest(key=key):
                original = getattr(self, key)
                setattr(self, key, value)
                self.calls.clear()
                with self.assertRaises(self.module.RecoveryError):
                    self.controller.execute("verify", self.request())
                self.assertEqual(gate.read_bytes(), b"")
                self.assertEqual(self.mode, "paused")
                self.assertFalse(any(c[:2] == ["systemctl", "enable"] for c in self.calls))
                setattr(self, key, original)
                self.invocation_changed = False

    def test_verify_rejects_gate_changes_during_network_observation(self):
        gate = self.controller.gate
        gate.parent.mkdir(parents=True, exist_ok=True)
        original_runner = self.controller.runner
        for change in ("create", "remove", "replace", "touch"):
            with self.subTest(change=change):
                gate.unlink(missing_ok=True)
                if change != "create": gate.write_bytes(b"")
                def runner(command, **kwargs):
                    result = original_runner(command, **kwargs)
                    if "simulation-snapshot" in command:
                        if change == "remove": gate.unlink()
                        elif change == "touch":
                            stamp = gate.stat().st_mtime_ns + 1_000_000_000
                            os.utime(gate, ns=(stamp, stamp))
                        else: gate.write_bytes(b"new-safety-gate")
                    return result
                self.controller.runner = runner
                with self.assertRaisesRegex(self.module.RecoveryError, "safety_gate_changed"):
                    self.controller.execute("verify", self.request())
                self.assertEqual(self.mode, "paused")
                if change != "remove": self.assertTrue(gate.exists())
        self.controller.runner = original_runner

    def test_verify_does_not_hold_safety_lock_during_snapshot_or_reconcile(self):
        held = []
        @contextlib.contextmanager
        def lock(path, inherited=None):
            held.append(path.name)
            try: yield
            finally: held.remove(path.name)
        original_runner = self.controller.runner
        def runner(command, **kwargs):
            if "simulation-snapshot" in command or "reconcile" in command:
                self.assertNotIn("agent-paper-safety.lock", held)
            return original_runner(command, **kwargs)
        self.controller.locks, self.controller.runner = lock, runner
        self.assertEqual(self.controller.execute("verify", self.request())["status"], "verified_not_resumed")
        self.assertEqual(held, [])

    def test_verify_rejects_stale_snapshot_after_reconcile(self):
        original_runner = self.controller.runner
        def runner(command, **kwargs):
            result = original_runner(command, **kwargs)
            if "reconcile" in command:
                self.controller.now = lambda: NOW + dt.timedelta(seconds=91)
            return result
        self.controller.runner = runner
        with self.assertRaisesRegex(self.module.RecoveryError, "broker_snapshot_not_fresh"):
            self.controller.execute("verify", self.request())
        self.assertEqual(self.mode, "paused")

    def test_verify_rechecks_request_expiry_after_the_final_gate_observation(self):
        original_observation = self.controller.gate_observation
        observations = 0
        def observe():
            nonlocal observations
            result = original_observation()
            observations += 1
            if observations == 2:
                self.controller.now = lambda: NOW + dt.timedelta(seconds=2)
            return result
        self.controller.gate_observation = observe
        with self.assertRaises(self.module.RecoveryError):
            self.controller.execute("verify", self.request(expires_at=(NOW + dt.timedelta(seconds=1)).isoformat()))
        self.assertEqual(self.mode, "paused")

    def test_verify_rejects_unreadable_marker_shapes_before_broker_access(self):
        gate = self.controller.gate
        gate.parent.mkdir(parents=True, exist_ok=True)
        gate.write_bytes(b"x" * 4097)
        with self.assertRaisesRegex(self.module.RecoveryError, "safety_gate_unreadable"):
            self.controller.execute("verify", self.request())
        gate.unlink()
        gate.mkdir()
        with self.assertRaisesRegex(self.module.RecoveryError, "safety_gate_unreadable"):
            self.controller.execute("verify", self.request())
        self.assertFalse(any("simulation-snapshot" in c for c in self.calls))

    def test_failed_night_input_is_cash_without_stopping_future_timers(self):
        self.mode = "active"
        before = self.context.read_bytes(), self.broker_context.read_bytes()
        result = self.controller.night_input_cash("2026-10-02")
        self.assertEqual(result["status"], "cash")
        self.assertEqual(result["cash_only_reason"], "night_market_input_unavailable")
        self.assertEqual(before, (self.context.read_bytes(), self.broker_context.read_bytes()))
        self.assertTrue(any("paper-portfolio reconcile" in " ".join(c) for c in self.calls))
        self.assertTrue(any("--check-orders" in c for c in self.calls))
        self.assertFalse(any(c[:2] in (["systemctl", "enable"], ["systemctl", "disable"]) for c in self.calls))
        self.assertFalse(any("open" in c or "execution-submit" in c for c in self.calls))

    def test_data_cash_rejects_unsafe_accounts_and_stale_bindings(self):
        self.mode = "active"
        for key,value in (("positions",1),("active_orders",1),("unknown_orders",1),("pending",True),("day_held",True),("multi_day_held",True),("live","running"),("reconcile_failure",True),("snapshot_failure",True),("change_during_snapshot",True),("trial_active",True),("trial_queued",True)):
            with self.subTest(key=key):
                original=getattr(self,key)
                setattr(self,key,value)
                with self.assertRaises(self.module.RecoveryError): self.controller.night_input_cash("2026-10-02")
                setattr(self,key,original)
                self.invocation_changed=False
        gate=self.root/"host/RECOVERY_REQUIRES_RECONCILIATION"
        gate.parent.mkdir(exist_ok=True)
        gate.write_text("safety")
        with self.assertRaises(self.module.RecoveryError): self.controller.night_input_cash("2026-10-02")
        self.assertEqual(gate.read_text(),"safety")
        gate.unlink()
        with self.assertRaises(self.module.RecoveryError): self.controller.night_input_cash("2026-10-03")

    def test_cash_network_and_runtime_reads_do_not_hold_safety_mutex(self):
        self.mode="active"
        held=[]
        @contextlib.contextmanager
        def lock(path,inherited=None):
            held.append(path.name)
            try: yield None
            finally: held.remove(path.name)
        def run(command,**kwargs):
            if "simulation-snapshot" in command or "paper-portfolio status" in " ".join(command) or "reconcile" in command:
                self.assertNotIn("agent-paper-safety.lock",held)
            return self.run_command(command,**kwargs)
        self.controller.locks=lock
        self.controller.runner=run
        result=self.controller.night_input_cash("2026-10-02")
        self.assertEqual(result["status"],"cash")
        self.assertEqual(held,[])

    def test_cash_binding_or_gate_changes_during_snapshot_cannot_succeed(self):
        self.mode="active"
        original_runner=self.controller.runner
        original_context=self.context.read_bytes()
        for mutation in ("context","gate"):
            def run(command,**kwargs):
                result=original_runner(command,**kwargs)
                if "simulation-snapshot" in command:
                    if mutation=="context": self.context.write_text(original_context.decode()+"\n")
                    else:
                        self.controller.gate.parent.mkdir(exist_ok=True)
                        self.controller.gate.write_text("safety")
                return result
            self.controller.runner=run
            with self.assertRaises(self.module.RecoveryError): self.controller.night_input_cash("2026-10-02")
            self.context.write_bytes(original_context)
            self.controller.gate.unlink(missing_ok=True)
        self.controller.runner=original_runner

    def test_resume_enables_only_original_timers_after_real_snapshot_and_reconcile(self):
        result = self.controller.execute("resume", self.request("resume"))
        self.assertEqual(result["status"], "portfolio_resumed")
        enables = [c for c in self.calls if c[:2] == ["systemctl", "enable"]]
        self.assertEqual(enables, [["systemctl", "enable", "--now", *self.module.PORTFOLIO_TIMERS]])
        self.assertFalse(any("execution-submit" in c or " open " in " ".join(c) for c in self.calls))
        self.assertFalse((self.root / "host/RECOVERY_REQUIRES_RECONCILIATION").exists())

    def test_unknown_orders_positions_bad_live_or_drift_cannot_resume(self):
        scenarios = (("positions", 1), ("unknown_orders", 1), ("live", "running"), ("reconcile_failure", True))
        for key, value in scenarios:
            with self.subTest(key=key):
                original = getattr(self, key)
                setattr(self, key, value)
                self.calls.clear()
                with self.assertRaises(self.module.RecoveryError): self.controller.execute("resume", self.request("resume"))
                self.assertFalse(any(c[:2] == ["systemctl", "enable"] for c in self.calls))
                setattr(self, key, original)
        with self.assertRaises(self.module.RecoveryError): self.controller.execute("resume", self.request("resume", context_sha256="c" * 64))

    def test_preexisting_safety_gate_is_never_cleared(self):
        gate = self.root / "host/RECOVERY_REQUIRES_RECONCILIATION"
        gate.parent.mkdir(parents=True, exist_ok=True)
        gate.write_text("existing-safety-gate")
        with self.assertRaises(self.module.RecoveryError): self.controller.execute("resume", self.request("resume"))
        self.assertEqual(gate.read_text(), "existing-safety-gate")

    def test_partial_enable_failure_returns_to_paused(self):
        self.enable_failure = True
        with self.assertRaises(self.module.RecoveryError): self.controller.execute("resume", self.request("resume"))
        self.assertEqual(self.mode, "paused")
        self.assertTrue(any(c[:2] == ["systemctl", "disable"] for c in self.calls))

    def test_trial_timer_job_or_context_blocks_portfolio_recovery(self):
        for flag in ("trial_active", "trial_queued"):
            setattr(self, flag, True)
            with self.assertRaises(self.module.RecoveryError): self.controller.execute("resume", self.request("resume"))
            setattr(self, flag, False)
        trial = self.paper / "runtime/qualified-single-day-paper-trial-runtime-context.json"
        trial.write_text("{}")
        with self.assertRaisesRegex(self.module.RecoveryError, "trial_context_present"):
            self.controller.execute("resume", self.request("resume"))
        self.assertFalse(any(c[:2] == ["systemctl", "enable"] for c in self.calls))

    def test_service_queued_after_enable_preserves_gate_and_rolls_back(self):
        self.change_during_enable = True
        with self.assertRaisesRegex(self.module.RecoveryError, "portfolio_service_changed"):
            self.controller.execute("resume", self.request("resume"))
        self.assertEqual(self.mode, "paused")
        self.assertTrue((self.root / "host/RECOVERY_REQUIRES_RECONCILIATION").exists())

    def test_expiry_and_entry_minute_are_rechecked_at_commit(self):
        original = self.controller.enabled
        for time, code in ((NOW+dt.timedelta(days=2), "portfolio_context_expired"),
                           (NOW.replace(hour=8, minute=47), "entry_minute_restore_forbidden")):
            self.controller.now = lambda: NOW
            self.controller.enabled = lambda: (original(), setattr(self.controller, "now", lambda: time))
            with self.assertRaisesRegex(self.module.RecoveryError, code):
                self.controller.execute("resume", self.request("resume"))
            self.assertEqual(self.mode, "paused")
            self.controller.now = lambda: NOW
        self.controller.enabled = original

    def test_runtime_diagnostic_keeps_success_json_separate_from_warning(self):
        arguments = ["close-session", "night", "2026-10-02", "/opt/aiql/workspace/automation/runtime-control/contexts/fixture-release-portfolio-program.json"]
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            result = self.module.runtime_call(arguments, runner=lambda *a, **k: types.SimpleNamespace(returncode=0, stdout='{"status":"session_closed"}\n', stderr="warning\n"))
        self.assertEqual(result, 0)
        self.assertEqual(json.loads(stdout.getvalue())["status"], "session_closed")
        self.assertEqual(stderr.getvalue(), "warning\n")
        emitted = []
        self.module.emit = lambda *a: emitted.append(a)
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            result = self.module.runtime_call(arguments, runner=lambda *a, **k: types.SimpleNamespace(returncode=6, stdout="PRIVATE_SECRET", stderr="broker simulation-snapshot failed: sdk_unavailable PRIVATE_SECRET"))
        self.assertEqual(result, 6)
        self.assertEqual(stdout.getvalue() + stderr.getvalue(), "")
        self.assertEqual(emitted, [("portfolio.runtime.close-session", "sdk_unavailable", 6)])

    def test_error_output_contains_only_safe_code_and_no_original_secret(self):
        self.snapshot_failure = True
        try: self.controller.execute("inspect")
        except self.module.RecoveryError as error:
            self.assertEqual(error.code, "sdk_unavailable")
            self.assertNotIn("PRIVATE_SECRET", str(error))
        else: self.fail("Failed Broker envelope was accepted")

    def test_registered_snapshot_failure_codes_remain_visible_without_retry_or_enable(self):
        codes = ("broker_timeout", "broker_unreachable", "authentication_rejected",
                 "access_restricted", "broker_service_error")
        for code in (*codes, "PRIVATE_SECRET", None, []):
            with self.subTest(code=code):
                self.calls.clear()
                emitted = []
                expected = code if isinstance(code, str) and code in codes else "broker_snapshot_failed"
                def runner(command, **kwargs):
                    if "simulation-snapshot" in command:
                        self.calls.append(command)
                        return types.SimpleNamespace(returncode=6, stdout=json.dumps({"status":"error", "error":{
                            "code":code, "message":"PRIVATE_SECRET", "details":{"raw_account":"PRIVATE_SECRET"}}}), stderr="PRIVATE_SECRET")
                    return self.run_command(command, **kwargs)
                self.controller.runner = runner
                self.controller.emit = lambda *args: emitted.append(args)
                with self.assertRaises(self.module.RecoveryError) as caught:
                    self.controller.execute("inspect")
                self.assertEqual(caught.exception.code, expected)
                self.assertEqual(emitted, [("broker_snapshot_failed", expected, 6)])
                self.assertNotIn("PRIVATE_SECRET", str(caught.exception) + str(emitted))
                self.assertEqual(sum("simulation-snapshot" in call for call in self.calls), 1)
                self.assertFalse(any(call[:2] == ["systemctl", "enable"] for call in self.calls))
                self.assertEqual(self.mode, "paused")
                self.assertEqual(list((self.paper / "workspace/automation").glob("agent-paper-observation-*")), [])

    def test_runtime_diagnostic_preserves_registered_snapshot_failure_classification(self):
        for code in ("broker_timeout", "broker_unreachable", "authentication_rejected", "access_restricted", "broker_service_error"):
            with self.subTest(code=code):
                emitted = []
                self.module.emit = lambda *args: emitted.append(args)
                self.module.runtime_error("poll-risk", "broker simulation-snapshot failed: " + code + " PRIVATE_SECRET", 6)
                self.assertEqual(emitted, [("portfolio.runtime.poll-risk", code, 6)])

    def test_snapshot_failure_cause_survives_the_real_inspect_response_without_private_fields(self):
        safe = {"failure_stage":"orders_refresh", "exception_type":"SystemMaintenance",
                "failure_kind":"maintenance", "elapsed_ms":5000, "provider_code":503}
        raw = dict(safe, raw_account="PRIVATE_SECRET", message="PRIVATE_SECRET", nested={"secret":"PRIVATE_SECRET"})
        emitted = []
        def runner(command, **kwargs):
            if "simulation-snapshot" in command:
                self.calls.append(command)
                return types.SimpleNamespace(returncode=6, stdout=json.dumps({"schema_version":"1", "tool":"broker",
                    "command":"simulation-snapshot", "status":"error", "error":{"code":"broker_service_error",
                    "message":"PRIVATE_SECRET", "details":raw}}), stderr="PRIVATE_SECRET")
            return self.run_command(command, **kwargs)
        self.controller.runner = runner
        self.controller.emit = lambda *args: emitted.append(args)
        output = io.StringIO()
        with patch.object(self.module, "PortfolioRecovery", return_value=self.controller), patch.object(sys, "argv", ["recovery", "inspect"]), patch.object(self.module.signal, "signal"), contextlib.redirect_stdout(output):
            code = self.module.main()
        result = json.loads(output.getvalue())
        self.assertEqual(code, 1)
        self.assertEqual(result["status"], "attention")
        self.assertEqual(result["error"], {"code":"broker_service_error", "details":safe})
        self.assertFalse(result["new_risk"])
        self.assertEqual(emitted, [("broker_snapshot_failed", "broker_service_error", 6, safe),
                                   ("portfolio.recovery.inspect", "broker_service_error", 1, safe)])
        self.assertNotIn("PRIVATE_SECRET", output.getvalue()+str(emitted))
        self.assertEqual(sum("simulation-snapshot" in call for call in self.calls), 1)
        self.assertFalse(any(call[:2] == ["systemctl", "enable"] for call in self.calls))

    def test_snapshot_failure_projection_rejects_malformed_or_unregistered_details(self):
        for value in (None, [], "PRIVATE_SECRET", {"failure_stage":[], "failure_kind":{}, "exception_type":"PRIVATE_SECRET", "elapsed_ms":True, "provider_code":True},
                      {"failure_stage":"PRIVATE_SECRET", "failure_kind":"PRIVATE_SECRET", "exception_type":{}, "elapsed_ms":-1, "provider_code":200},
                      {"elapsed_ms":150001, "provider_code":999, "secret":"PRIVATE_SECRET"}):
            self.assertEqual(self.module.snapshot_failure_details(value), {})
        from tools.broker.lib import snapshot_failures
        for stage in snapshot_failures.FAILURE_STAGES:
            self.assertEqual(self.module.snapshot_failure_details({"failure_stage":stage}), {"failure_stage":stage})
        for name in snapshot_failures.EXCEPTION_TYPES:
            self.assertEqual(self.module.snapshot_failure_details({"exception_type":name}), {"exception_type":name})
        for kind, code in snapshot_failures.SDK_ERRORS.values():
            self.assertEqual(self.module.snapshot_failure_details({"failure_kind":kind}), {"failure_kind":kind})
            if code is not None:
                self.assertEqual(self.module.snapshot_failure_details({"provider_code":code}), {"provider_code":code})

    def test_snapshot_cause_reaches_existing_spool_and_sink_failure_is_nonblocking(self):
        events = []
        sink = types.SimpleNamespace(queue_event=lambda event, path: events.append(event))
        with patch.dict(sys.modules, {"market_input_diagnostics":sink}):
            self.module.emit("broker_snapshot_failed", "broker_timeout", 6,
                             {"failure_stage":"orders_refresh", "elapsed_ms":5001, "message":"PRIVATE_SECRET"})
        self.assertEqual(events[0]["details"], {"tool_exit_code":6, "failure_stage":"orders_refresh", "elapsed_ms":5001})
        self.assertNotIn("PRIVATE_SECRET", str(events))
        def unavailable(*args):
            raise OSError("PRIVATE_SECRET")
        with patch.dict(sys.modules, {"market_input_diagnostics":types.SimpleNamespace(queue_event=unavailable)}):
            self.module.emit("broker_snapshot_failed", "broker_timeout", 6, {"failure_stage":"orders_refresh"})

    def test_expired_request_and_new_safety_invocation_abort_before_enable(self):
        with self.assertRaises(self.module.RecoveryError):
            self.controller.execute("resume", self.request("resume", expires_at=(NOW-dt.timedelta(seconds=1)).isoformat()))
        self.change_during_snapshot = True
        with self.assertRaisesRegex(self.module.RecoveryError, "portfolio_service_changed"):
            self.controller.execute("resume", self.request("resume"))
        self.assertFalse(any(c[:2] == ["systemctl", "enable"] for c in self.calls))

    def test_safety_touch_of_owned_gate_is_preserved_and_timers_are_rolled_back(self):
        self.touch_gate_during_enable = True
        with self.assertRaisesRegex(self.module.RecoveryError, "safety_gate_changed"):
            self.controller.execute("resume", self.request("resume"))
        self.assertEqual(self.mode, "paused")
        self.assertTrue((self.root / "host/RECOVERY_REQUIRES_RECONCILIATION").exists())

    def test_untouched_owned_interruption_can_only_be_recovered_with_new_real_proof(self):
        binding, _ = self.controller.bindings()
        self.controller.create_gate(binding)
        self.controller.owned_gate = None
        self.mode = "active"  # An interrupted partial/all enable remains protected by the Gate.
        result = self.controller.execute("resume", self.request("resume"))
        self.assertEqual(result["status"], "portfolio_resumed")
        self.assertEqual(self.mode, "active")
        self.assertFalse((self.root / "host/RECOVERY_REQUIRES_RECONCILIATION").exists())
        self.assertTrue(any("simulation-snapshot" in c for c in self.calls))
        self.assertTrue(any("reconcile" in c for c in self.calls))

    def test_verify_keeps_even_an_owned_gate_and_never_pauses_active_timers(self):
        binding, _ = self.controller.bindings()
        self.controller.create_gate(binding)
        self.controller.owned_gate = None
        before = self.controller.gate.read_bytes(), self.controller.gate.stat().st_mtime_ns
        result = self.controller.execute("verify", self.request())
        self.assertTrue(result["gate_present"])
        self.assertFalse(result["safe_for_resume"])
        self.assertEqual(before, (self.controller.gate.read_bytes(), self.controller.gate.stat().st_mtime_ns))
        self.mode = "active"
        self.calls.clear()
        with self.assertRaisesRegex(self.module.RecoveryError, "portfolio_timers_not_paused"):
            self.controller.execute("verify", self.request())
        self.assertFalse(any(c[:2] == ["systemctl", "disable"] for c in self.calls))

    def test_process_kill_leaves_owned_gate_and_does_not_make_future_tick_eligible(self):
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / "kill-test.py"
            script.write_text('''import importlib.util,json,pathlib,sys,time
s=importlib.util.spec_from_file_location("recovery",sys.argv[1]); m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
c=m.PortfolioRecovery(pathlib.Path(sys.argv[2]),runner=lambda *a,**k:None)
c.create_gate({"release_id":"fixture-release","context_sha256":"c"*64,"program_sha256":"b"*64,"image_digest":sys.argv[3]})
print("gate-created",flush=True)
time.sleep(30)
''')
            child = subprocess.Popen([sys.executable, "-B", str(script), str(ROOT / "deploy/host/portfolio_recovery.py"), folder, IMAGE], stdout=subprocess.PIPE, text=True)
            try:
                self.assertEqual(child.stdout.readline().strip(), "gate-created")
                child.kill()
                child.wait(timeout=5)
                gate = Path(folder) / "host/RECOVERY_REQUIRES_RECONCILIATION"
                self.assertTrue(gate.exists())
                self.assertEqual(json.loads(gate.read_text())["purpose"], "portfolio_resume_intent")
                source = (ROOT / "deploy/host/aiql-agent-paper").read_text()
                self.assertIn('test ! -e "$RECOVERY_GATE" || { echo "Paper recovery requires Broker reconciliation"', source)
            finally:
                if child.poll() is None: child.kill(); child.wait(timeout=5)
                child.stdout.close()

    def test_formal_control_requires_owner_main_and_preserves_legacy_guard(self):
        workflow = (ROOT / ".github/workflows/cloud-operations.yml").read_text()
        for expected in ('test "$ORIGINAL_ACTOR" = "$REPOSITORY_OWNER"', 'test "$TRIGGERING_ACTOR" = "$REPOSITORY_OWNER"', 'test "$WORKFLOW_REF" = refs/heads/main'):
            self.assertIn(expected, workflow)
        source = (ROOT / "deploy/host/aiql-agent-paper").read_text()
        guard = source[source.index("require_agent_paper_runtime_safe_paused() {"):source.index("require_trial_paper_runtime_safe_paused() {")]
        self.assertIn('test ! -e "$CONTROL_ROOT/agent-paper-runtime-context.json"', guard)


if __name__ == "__main__": unittest.main()
