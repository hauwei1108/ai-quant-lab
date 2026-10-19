from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import select
import shutil
import signal
import stat
import sys
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
LINUX_ROOT = sys.platform.startswith("linux") and os.geteuid() == 0


@unittest.skipUnless(LINUX_ROOT, "requires Linux and root for an isolated UID permission test")
class HostBrokerGatePermissionsTest(unittest.TestCase):
    def test_traverse_only_broker_can_observe_gate_without_reading_private_state(self) -> None:
        # Numeric credentials exist only in forked children. No user/group
        # account, production directory, SDK session or network call is created.
        broker_uid, broker_gid = 61338, 61337
        with tempfile.TemporaryDirectory(prefix="aiql-broker-gate-permission-") as temporary:
            base = pathlib.Path(temporary)
            base.chmod(0o755)
            modules = base / "modules"
            modules.mkdir(mode=0o755)
            modules.chmod(0o755)
            for name in ("gateway.py", "snapshot_worker.py"):
                shutil.copyfile(ROOT / "deploy/host-broker" / name, modules / name)
                (modules / name).chmod(0o644)
            spec = importlib.util.spec_from_file_location("permission_gateway", modules / "gateway.py")
            assert spec and spec.loader
            gateway_module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(gateway_module)

            release = base / "release"
            release.mkdir(mode=0o755)
            release.chmod(0o755)
            paper = base / "paper"
            paper.mkdir(mode=0o755)
            paper.chmod(0o755)
            for relative in (
                "workspace",
                "workspace/automation",
                "workspace/execution",
                "workspace/execution/authorizations",
            ):
                (paper / relative).mkdir(mode=0o755)
                (paper / relative).chmod(0o755)
            state = base / "state"
            state.mkdir()
            os.chown(state, 0, broker_gid)
            state.chmod(0o710)
            private = state / "root-private"
            private.write_text("synthetic private bytes", encoding="utf-8")
            private.chmod(0o600)
            gate = state / "RECOVERY_REQUIRES_RECONCILIATION"
            state_info = state.stat()
            self.assertEqual((state_info.st_uid, state_info.st_gid), (0, broker_gid))
            self.assertEqual(stat.S_IMODE(state_info.st_mode), 0o710)

            def check(
                name: str,
                blocked: bool,
                *,
                target: pathlib.Path = gate,
                visible: bool = False,
            ) -> None:
                with self.subTest(case=name):
                    self._run_as_broker(
                        name,
                        broker_uid,
                        broker_gid,
                        lambda: self._check_permissions(
                            gateway_module, release, paper, state, private, target, blocked, visible
                        ),
                    )

            check("absent Gate with traverse only", False)
            gate.touch(mode=0o600)
            gate.chmod(0o600)
            check("empty root0600 Gate", True, visible=True)
            gate.unlink()
            gate.mkdir(mode=0o700)
            check("root0700 Gate directory", True, visible=True)
            gate.rmdir()
            gate.symlink_to(state / "absent-target")
            check("dangling Gate symlink", True, visible=True)
            gate.unlink()
            state.chmod(0o700)
            check("parent search denied", True)
            state.chmod(0o710)
            os.chown(state, 0, broker_gid + 1)
            check("wrong group search denied", True)
            os.chown(state, 0, broker_gid)
            check("missing control root", True, target=base / "missing-state" / gate.name)
            self.assertFalse((state / "broker-created").exists())

    @staticmethod
    def _check_permissions(module, release, paper, state, private, gate, blocked, visible) -> None:
        calls = []

        def runner(tool, arguments):
            calls.append((tool, arguments))
            return 0, '{"status":"ok"}', ""

        gateway = module.Gateway(
            release, paper, state.parent / "secrets", runner=runner, recovery_gate=gate
        )
        try:
            client = "agent-paper-20261013-entry"
            response = gateway.execute(
                {
                    "schema_version": 1,
                    "tool": "broker",
                    "arguments": [
                        "execution-submit",
                        "--context",
                        module.AGENT_PAPER_CONTEXT,
                        "--authorization",
                        "/opt/aiql/workspace/execution/authorizations/" + client + ".json",
                        "--client-order-id",
                        client,
                        "--confirm-simulation",
                        "--format",
                        "json",
                    ],
                }
            )
            if response["exit_code"] != (2 if blocked else 0):
                raise AssertionError("wrong admission result")
            if len(calls) != (0 if blocked else 1):
                raise AssertionError("wrong downstream call count")

            for action in (
                lambda: os.listdir(state),
                private.read_bytes,
                lambda: (state / "broker-created").write_text("denied", encoding="utf-8"),
            ):
                try:
                    action()
                except PermissionError:
                    pass
                else:
                    raise AssertionError("broker gained private state read/list/write access")
            if visible:
                leaf = gate.lstat()
                if leaf.st_uid != 0:
                    raise AssertionError("fixture Gate is not root owned")
                if stat.S_ISREG(leaf.st_mode):
                    try:
                        gate.read_bytes()
                    except PermissionError:
                        pass
                    else:
                        raise AssertionError("broker can read root0600 Gate contents")
        finally:
            gateway.close()

    def _run_as_broker(self, name, uid, gid, action) -> None:
        reader, writer = os.pipe()
        child = os.fork()
        if child == 0:
            os.close(reader)
            try:
                os.setgroups([gid])
                os.setgid(gid)
                os.setuid(uid)
                if os.geteuid() != uid or os.getegid() != gid or os.getgroups() != [gid]:
                    raise AssertionError("child credentials did not drop")
                action()
                result, code = {"passed": True}, 0
            except BaseException as error:
                result = {
                    "passed": False,
                    "error_type": type(error).__name__,
                    "reason": str(error),
                }
                code = 1
            os.write(writer, json.dumps(result).encode("utf-8"))
            os.close(writer)
            os._exit(code)

        os.close(writer)
        output = bytearray()
        deadline = time.monotonic() + 10
        try:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not select.select([reader], [], [], max(0, remaining))[0]:
                    raise AssertionError("isolated permission child timed out")
                chunk = os.read(reader, 4096)
                if not chunk:
                    break
                output.extend(chunk)
                if len(output) > 16384:
                    raise AssertionError("isolated permission child output exceeded its bound")
        except BaseException:
            os.kill(child, signal.SIGKILL)
            os.waitpid(child, 0)
            raise
        finally:
            os.close(reader)
        _, status = os.waitpid(child, 0)
        self.assertEqual(os.waitstatus_to_exitcode(status), 0, (name, json.loads(output)))
        self.assertEqual(json.loads(output), {"passed": True})


if __name__ == "__main__":
    unittest.main()
