"""Real Host adapter and filesystem with isolated Docker/systemd/Broker processes."""
import base64
import copy
from datetime import datetime
import json
import os
import shlex
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests.cloud.test_paper_switch import ROOT, IMAGE, REQUEST, configuration_request, configuration, encoded, switcher


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 9, 10, 14, 5, tzinfo=tz)


class HostAdapterTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.host = switcher.Host()
        for name in ("candidates", "deployments", "runtime", "mirror", "paper", "pending_path", "gate", "pointer"):
            setattr(self.host, name, self.root / str(getattr(self.host, name)).replace(":", "").lstrip("/\\"))
        self.host.broker_socket = SimpleNamespace(is_socket=lambda: True)
        self.host.deployments.mkdir(parents=True)
        self.host.runtime.mkdir(parents=True)
        self.host.mirror.mkdir(parents=True)
        (self.host.deployments / "paper.current").write_text(IMAGE + "\n")
        self.old_context = b'{"strategy":"A","simulation":true}'
        (self.host.runtime / switcher.CONTEXTS[0]).write_bytes(self.old_context)
        request = configuration_request()
        release = "paper-test"
        self.candidate = self.host.candidates / release / ("1" * 32)
        self.candidate.mkdir(parents=True)
        context = request["runtime_context"]
        context.update(operational_release_id=release, trial_date=REQUEST["trial_date"], exact_image_digest=IMAGE)
        (self.candidate / "request.json").write_bytes(encoded(request))
        configuration.mounts(self.candidate, complete=True, materialize=True)
        active_path = "workspace/automation/runtime-control/contexts/" + release + ".json"
        context_target = self.candidate / "runtime-control/contexts" / (release + ".json")
        context_target.parent.mkdir(parents=True)
        context_target.write_bytes(encoded(context))
        receipt = {"configuration_sha256": configuration.checksum(encoded(request)), "active_context": {"path": active_path, "sha256": configuration.checksum(encoded(context))}, "image": {"bound_digest": IMAGE}}
        receipt_path = self.candidate / "qa/evidence/native-trial" / release / ("1" * 32) / "receipt.json"
        receipt_path.parent.mkdir(parents=True)
        receipt_path.write_bytes(encoded(receipt))
        acceptance = {"state": "candidate_verified", "release_id": release, "timers_activated": False, "receipt_sha256": configuration.checksum(encoded(receipt)), "qa_decision": "workspace/qa/decisions/test.json"}
        (self.candidate / "attestation").mkdir()
        (self.candidate / "attestation/finalized.json").write_bytes(encoded(acceptance))
        for folder in ("finalize-results", "finalize-decisions"):
            (self.candidate / folder).mkdir()
            (self.candidate / folder / "test.json").write_bytes(b'{}')
        self.timers = {name: {"UnitFileState": "enabled" if name in switcher.FIXED else "disabled", "ActiveState": "active" if name in switcher.FIXED else "inactive"} for name in (*switcher.ALL_FIXED, *switcher.TRIAL)}
        self.finmind = {"Source": "/run/aiql-secrets/FINMIND_TOKEN", "Destination": "/run/secrets/FINMIND_TOKEN", "RW": False}
        self.container = {"Config": {"Image": IMAGE}, "State": {"Status": "running", "Health": {"Status": "healthy"}}, "Mounts": [self.finmind]}
        self.live = {"State": {"Status": "exited"}}
        self.calls = []
        self.failure = None
        self.flat = True
        self.unknown_orders = 0
        self.host.call = self.call
        self.clock = patch.object(switcher, "datetime", Clock)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        # The test runner is not the production root installer.
        if hasattr(os, "chown"):
            ownership = patch.object(switcher.os, "chown")
            ownership.start()
            self.addCleanup(ownership.stop)

    def call(self, *command, input=None):
        self.calls.append(command)
        if command[:2] == ("systemctl", "show"):
            name = command[2]
            state = self.timers[name.removesuffix(".timer")] if name.endswith(".timer") else {"ActiveState": "active" if name == "aiql-host-broker.service" else "inactive"}
            return "\n".join(key + "=" + value for key, value in state.items())
        if command[:2] in (("systemctl", "enable"), ("systemctl", "disable")):
            enabled = command[1] == "enable"
            for unit in command[3:]:
                self.timers[unit.removesuffix(".timer")] = {"UnitFileState": "enabled" if enabled else "disabled", "ActiveState": "active" if enabled else "inactive"}
            return ""
        if command[:2] == ("docker", "inspect"):
            if command[2:] == ("aiql-live",):
                return json.dumps([self.live])
            if self.container is None:
                raise RuntimeError("container missing after create failure")
            return json.dumps([self.container, self.live] if "aiql-live" in command else [self.container])
        if command[:2] == ("/usr/local/bin/aiql-agent-paper", "recovery-status"):
            if self.container is None:
                raise RuntimeError("recovery-status requires healthy Paper")
            self.assertFalse((self.host.runtime / switcher.CONTEXTS[0]).exists())
            if (self.host.paper / "workspace/automation/agent-paper-broker-context.json").exists():
                raise RuntimeError("Agent Paper recovery context unexpectedly exists")
            return json.dumps({"status": "verified", "simulation": True, "production_accessed": False, "orders_verified": True, "current_total_contracts": 0 if self.flat else 1, "position_count": 0 if self.flat else 1, "active_order_count": 0, "unknown_order_count": 0})
        if command[:2] == ("/usr/local/bin/aiql-host", "recover-agent-paper-context"):
            self.assertFalse((self.host.runtime / switcher.CONTEXTS[0]).exists())
            self.assertTrue(all(value["ActiveState"] == "inactive" for value in self.timers.values()))
            if not self.flat or self.unknown_orders:
                raise RuntimeError("position/order state is not safely flat")
            (self.host.paper / "workspace/automation/agent-paper-broker-context.json").unlink()
            return '{"status":"stale_context_removed"}'
        if command[:2] == ("/usr/local/bin/aiql-host", "apply-paper-configuration"):
            if self.failure == "create":
                self.failure = None
                self.container = None
                raise RuntimeError("injected create failure after old container removal")
            self.container = {"Config": {"Image": IMAGE}, "State": {"Status": "running", "Health": {"Status": "healthy"}}, "Mounts": []}
            if self.host.pointer.exists():
                directory = self.host.candidates / json.loads(self.host.pointer.read_bytes())["candidate"]
                self.container["Mounts"] = [{"Source": str(source), "Destination": target, "RW": False} for source, target in configuration.mounts(directory, complete=True)]
            if self.host.pending()["finmind_mounted"]:
                self.container["Mounts"].append(self.finmind)
            return ""
        if command[:2] == ("/usr/local/bin/aiql-agent-paper", "install-trial-context"):
            raw = (self.host.paper / "workspace/automation/runtime-control/contexts" / (command[2] + ".json")).read_bytes()
            for directory in (self.host.runtime, self.host.mirror):
                (directory / switcher.CONTEXTS[1]).write_bytes(raw)
            for index, unit in enumerate(switcher.TRIAL):
                self.timers[unit] = {"UnitFileState": "enabled", "ActiveState": "active"}
                if self.failure == "timer" and index == 1:
                    self.failure = None
                    raise RuntimeError("injected partial timer enable")
            return ""
        if command[:2] == ("docker", "exec"):
            if "rehearse-control" in command:
                return '{"status":"passed"}'
            if "switch-capability" in command:
                data = {"configuration_switch_version": 1, "configuration_files": 5, "image_digest": IMAGE}
            else:
                data = {"state": "canary", "event_id": "isolated-event"}
            return json.dumps({"status": "ok", "data": data})
        raise AssertionError("unexpected command: " + repr(command))

    def test_real_filesystem_adapter_switches_and_retries_without_reapplying(self):
        result = switcher.switch(REQUEST, self.host)
        self.assertTrue(result["configured"])
        self.assertEqual(len(self.container["Mounts"]), 6)
        before = len([call for call in self.calls if "apply-paper-configuration" in call])
        self.assertTrue(switcher.switch(REQUEST, self.host)["idempotent_replay"])
        self.assertEqual(len([call for call in self.calls if "apply-paper-configuration" in call]), before)
        self.assertFalse(self.host.pending_path.exists())
        self.assertEqual(self.container["Config"]["Image"], IMAGE)
        self.assertFalse(any("build" in call or "pull" in call or "aiql-install-host-broker" in call for call in self.calls))

    def test_real_adapter_restores_a_after_container_loss_and_partial_timers(self):
        for failure in ("create", "timer"):
            with self.subTest(failure=failure):
                before = self.host.snapshot()
                self.failure = failure
                with self.assertRaises(switcher.SwitchFailed) as caught:
                    switcher.switch(REQUEST, self.host)
                self.assertTrue(caught.exception.result["original_restored"])
                self.assertEqual(self.host.snapshot(), before)
                self.assertFalse(self.host.pending_path.exists())

    def test_unknown_broker_preserves_original_exit_context(self):
        self.flat = False
        with self.assertRaises(switcher.SwitchFailed):
            switcher.switch(REQUEST, self.host)
        self.assertEqual((self.host.runtime / switcher.CONTEXTS[0]).read_bytes(), self.old_context)
        self.assertTrue(self.host.gate.exists())
        self.assertFalse(any(state["ActiveState"] == "active" for state in self.timers.values()))

    def test_interrupted_probe_is_restored_and_removed(self):
        before = self.host.snapshot()
        self.host.save_pending(before)
        self.host.pause()
        path = self.host.runtime / switcher.CONTEXTS[0]
        path.replace(path.with_name(path.name + ".switch-probe"))
        self.host.restore(before)
        self.assertEqual(self.host.snapshot(), before)
        self.assertEqual(list(self.host.runtime.glob("*.switch-probe")), [])

    def test_versioned_paper_alias_can_snapshot_and_restore_without_accepting_other_links(self):
        original = self.host.snapshot()
        alias = self.host.paper
        canonical = alias.with_name("operational")
        # Both locations are inside this test's temporary root.
        self.assertTrue(alias.resolve().is_relative_to(self.root.resolve()))
        self.assertTrue(canonical.resolve().is_relative_to(self.root.resolve()))
        alias.rename(canonical)
        try:
            alias.symlink_to(canonical, target_is_directory=True)
        except OSError as error:
            self.skipTest("directory symlinks unavailable: " + str(error))
        before = self.host.snapshot()
        self.assertEqual(self.host.paper, canonical)
        self.assertEqual(self.host.runtime, canonical / "runtime")
        self.host.save_pending(before)
        self.host.pause()
        self.host.restore(before)
        self.assertEqual(self.host.snapshot(), before)
        self.assertEqual(before["image"], original["image"])
        nested = canonical / "runtime" / switcher.CONTEXTS[0]
        raw = nested.read_bytes()
        nested.unlink()
        alternate = canonical / "other.json"
        alternate.write_bytes(raw)
        nested.symlink_to(alternate)
        with self.assertRaises(ValueError):
            self.host.snapshot()

    def test_paper_alias_metadata_reaches_the_real_snapshot_reader(self):
        alias = self.host.paper
        canonical = alias.with_name("operational")
        shutil.copytree(alias, canonical)
        is_link, readlink = Path.is_symlink, Path.readlink
        with patch.object(Path, "is_symlink", lambda p: p == alias or is_link(p)), patch.object(Path, "readlink", lambda p: canonical if p == alias else readlink(p)):
            before = self.host.snapshot()
            self.assertEqual(self.host.paper, canonical)
            self.host.save_pending(before)
            self.host.restore(before)
            self.assertEqual(self.host.snapshot(), before)

    def test_paper_alias_cannot_redirect_to_another_directory(self):
        alias = self.host.paper
        alternate = alias.with_name("unexpected")
        alternate.mkdir()
        is_link, readlink = Path.is_symlink, Path.readlink
        with patch.object(Path, "is_symlink", lambda p: p == alias or is_link(p)), patch.object(Path, "readlink", lambda p: alternate if p == alias else readlink(p)):
            with self.assertRaises(switcher.UnsafeState):
                self.host.snapshot()
        self.assertFalse(self.calls)

    def test_zero_probe_handles_completed_day_context_but_keeps_unknown_state(self):
        stale = self.host.paper / "workspace/automation/agent-paper-broker-context.json"
        stale.parent.mkdir(parents=True)
        raw = b'{"task_id":"old-paper","mode":"simulation","status":"active","test_only":true,"products":["TMF"],"trading":true,"execution_authorization_ttl_minutes":15}'
        stale.write_bytes(raw)
        self.host.pause()
        self.host.verify_flat()
        self.assertFalse(stale.exists())
        self.assertEqual((self.host.runtime / switcher.CONTEXTS[0]).read_bytes(), self.old_context)
        stale.write_bytes(raw)
        self.unknown_orders = 1
        with self.assertRaises(switcher.UnsafeState):
            self.host.verify_flat()
        self.assertEqual(stale.read_bytes(), raw)
        self.assertEqual((self.host.runtime / switcher.CONTEXTS[0]).read_bytes(), self.old_context)


@unittest.skipIf(os.name == "nt", "uses Linux inherited flock descriptors")
class ControlLockTests(unittest.TestCase):
    def test_inherited_lock_is_reused_and_competing_switch_fails_immediately(self):
        source = (ROOT / "deploy/host/aiql-host").read_text(encoding="utf-8")
        helper = source[source.index("acquire_control_lock() {"):source.index("install -d -o root")]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            child = root / "child.sh"
            child.write_text("set -eu\nCONTROL_LOCK=" + str(root / "control.lock") + "\n" + helper + "\nacquire_control_lock try\n")
            script = "set -eu\nexec 9>" + str(root / "control.lock") + "\nflock -x 9\nbash " + str(child) + "\nif ( exec 9>&-; bash " + str(child) + " ); then exit 19; fi\n"
            result = subprocess.run([shutil.which("bash"), "-s"], input=script, text=True, capture_output=True, timeout=3)
            self.assertEqual(result.returncode, 0, result.stderr)


class ContainerConfigurationTests(unittest.TestCase):
    def test_actual_container_recreation_preserves_finmind_without_a_previous_container(self):
        source = (ROOT / "deploy/host/aiql-host").read_text(encoding="utf-8")
        start = source.index("deploy_container() {")
        helper = source[start:source.index("\n}\n", start) + 3]
        bash = r"C:\Program Files\Git\bin\bash.exe" if os.name == "nt" else shutil.which("bash")
        for had_finmind in (False, True):
            with self.subTest(had_finmind=had_finmind), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                for path in ("srv/aiql/deployments", "srv/aiql/paper/runtime", "run/aiql-secrets", "var/lib/aiql-host"):
                    (root / path).mkdir(parents=True)
                (root / "srv/aiql/deployments/paper.current").write_text(IMAGE + "\n")
                (root / "srv/aiql/paper/runtime/runtime.sqlite3").touch()
                (root / "var/lib/aiql-host/paper-switch.pending.json").write_text(json.dumps({"finmind_mounted": had_finmind}))
                (root / "run/aiql-secrets/FINMIND_TOKEN").write_text("synthetic-test-only")
                rewritten = helper
                for prefix in ("/srv/aiql", "/run/aiql-secrets", "/var/lib/aiql-host"):
                    rewritten = rewritten.replace(prefix, (root / prefix.lstrip("/")).as_posix())
                capture = root / "create-args"
                calls = root / "calls"
                script = "set -euo pipefail\n" + rewritten + "\n" + f'''
REGION=test
LOG_GROUP=test
RECOVERY_GATE={shlex.quote((root / 'gate').as_posix())}
CONTROL_LOCK={shlex.quote((root / 'lock').as_posix())}
HOST_BROKER_REQUIRED={shlex.quote((root / 'broker-required').as_posix())}
recovery_release=false
require_environment() {{ return 0; }}
require_image_digest() {{ return 0; }}
container_name() {{ printf aiql-operational; }}
paper_configuration_mounts() {{ return 0; }}
seed_workspace_state() {{ echo unexpected-seed >&2; return 91; }}
fetch_secret() {{ echo unexpected-secret-fetch >&2; return 92; }}
systemctl() {{ return 0; }}
test() {{ if builtin test "$1" = -S; then return 0; fi; builtin test "$@"; }}
jq() {{ command jq "$@" | tr -d '\\r'; }}
docker() {{
  printf '%s\\n' "$1" >>{shlex.quote(calls.as_posix())}
  case "$1" in
    inspect) return 1 ;;
    create) printf '%s\\n' "$@" >{shlex.quote(capture.as_posix())} ;;
    pull) return 93 ;;
  esac
  return 0
}}
deploy_container paper {shlex.quote(IMAGE)} true
'''
                result = subprocess.run([bash, "-s"], input=script, text=True, capture_output=True, env={**os.environ, "MSYS2_ARG_CONV_EXCL": "*"}, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
                args = capture.read_text()
                self.assertEqual("target=/run/secrets/FINMIND_TOKEN,readonly" in args, had_finmind)
                self.assertNotIn("inspect", calls.read_text())
                self.assertNotIn("pull", calls.read_text())


if __name__ == "__main__":
    unittest.main()
