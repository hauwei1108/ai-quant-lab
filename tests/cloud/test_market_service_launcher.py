"""The host launcher of the bots' market data service: what it starts and what it never gets."""

from __future__ import annotations

import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


ROOT = pathlib.Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "deploy/host-broker/market_service.py"
SPEC = importlib.util.spec_from_file_location("bot_market_service_launcher", MODULE_PATH)
assert SPEC and SPEC.loader
launcher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(launcher)


class MarketServiceLauncherTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = pathlib.Path(self.temp.name)
        self.release = root / "releases" / ("a" * 64)
        self.secrets = root / "secrets"
        for path in (self.release / "venv/bin/python", self.release / "tools/market/bin/market.py", self.release / launcher.CONTEXT):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("fixture\n", encoding="utf-8")
        self.secrets.mkdir()
        (self.secrets / "SHIOAJI_API_KEY").write_text("fixture-api-key\n", encoding="utf-8")
        (self.secrets / "SHIOAJI_SECRET_KEY").write_text("  fixture-secret-key\n", encoding="utf-8")

    def test_it_starts_the_releases_own_market_serve_with_only_what_a_read_only_login_needs(self) -> None:
        executable, arguments, environment = launcher.command(self.release, self.secrets)
        python = str(self.release / "venv/bin/python")
        self.assertEqual(executable, python)
        self.assertEqual(
            arguments,
            [
                python, "-B", str(self.release / "tools/market/bin/market.py"), "serve",
                "--context", "workspace/context/bot-market-data-1.0.0.json",
                "--socket", "/run/aiql-market/market.sock",
                "--socket-gid", "10001",
                "--state-dir", "/var/lib/aiql-market",
                "--restart-when-changed", "/opt/aiql/host-broker/current",
                "--format", "json",
            ],
        )
        self.assertEqual(
            environment,
            {
                "PATH": "/usr/bin:/bin",
                "HOME": "/var/lib/aiql-market",
                "LANG": "C.UTF-8",
                "PYTHONUTF8": "1",
                "PYTHONIOENCODING": "utf-8",
                "AIQL_REPOSITORY_ROOT": str(self.release),
                "SJ_LOG_PATH": "/run/aiql-market-log/shioaji.log",
                "SHIOAJI_API_KEY": "fixture-api-key",
                "SHIOAJI_SECRET_KEY": "fixture-secret-key",
            },
        )

    def test_the_real_market_tool_accepts_exactly_these_arguments(self) -> None:
        # The launcher and the CLI are two files on the host; a renamed option
        # must fail here, not at 09:01 on the host.
        _, arguments, _ = launcher.command(self.release, self.secrets)
        completed = subprocess.run(
            [sys.executable, "-B", str(ROOT / "tools/market/bin/market.py"), *arguments[3:], "--check"],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        data = json.loads(completed.stdout.strip().splitlines()[-1])["data"]
        self.assertEqual((data["checked"], data["started"], data["socket"], data["state_dir"]), (True, False, launcher.SOCKET, launcher.STATE_DIR))
        self.assertEqual((data["read_only"], data["account_queries"], data["subscribe_trade"], data["order_effect"]), (True, False, False, "none"))
        self.assertEqual(data["requests"], ["opening-window", "opening-window-watch", "quote", "session-evidence", "status"])
        # The service logs in only once the Context records the Owner's count of
        # other broker connections; the check says which of the two this release is.
        budget = json.loads((ROOT / launcher.CONTEXT).read_text(encoding="utf-8"))["shioaji_connection_budget"]
        others = budget["owner_other_programs"]
        self.assertIs(data["login_approved"], others is not None and others + 3 <= 5)
        self.assertEqual(data["shioaji_connections"]["owner_other_programs"], others)

    def test_the_versioned_context_approves_a_read_only_market_login_and_nothing_else(self) -> None:
        context = json.loads((ROOT / launcher.CONTEXT).read_text(encoding="utf-8"))
        self.assertEqual(context["status"], "active")
        self.assertEqual(
            context["realtime_market_data"],
            {"source": "sinopac_shioaji", "environment": "production_market_data", "read_only_login_approved": True,
             "account_queries": False, "trading": False, "subscribe_trade": False},
        )
        self.assertEqual((context["trading"], context["order_effect"], context["live_effect"]), (False, "none", "none"))
        self.assertTrue((ROOT / context["decision"]).is_file())
        # How many connections the Owner's other programs hold is the Owner's to
        # say: a number is only ever there together with the Decision recording it.
        budget = context["shioaji_connection_budget"]
        self.assertEqual(set(budget), {"owner_other_programs", "owner_confirmation"})
        if budget["owner_other_programs"] is None:
            self.assertIsNone(budget["owner_confirmation"])
        else:
            self.assertIs(type(budget["owner_other_programs"]), int)
            self.assertTrue(budget["owner_confirmation"].startswith("workspace/decisions/"))
            self.assertTrue((ROOT / budget["owner_confirmation"]).is_file())
        for key in ("mode", "live_trading_approved", "products", "execution_authorization_ttl_minutes"):
            self.assertNotIn(key, context)

    def test_an_incomplete_release_is_not_started(self) -> None:
        for missing in ("venv/bin/python", "tools/market/bin/market.py", launcher.CONTEXT):
            with self.subTest(missing=missing):
                path = self.release / missing
                content = path.read_text(encoding="utf-8")
                path.unlink()
                with self.assertRaisesRegex(RuntimeError, "release payload is incomplete"):
                    launcher.command(self.release, self.secrets)
                path.write_text(content, encoding="utf-8")

    def test_a_missing_or_empty_key_is_named_without_its_content(self) -> None:
        (self.secrets / "SHIOAJI_SECRET_KEY").write_text("   \n", encoding="utf-8")
        with self.assertRaises(RuntimeError) as raised:
            launcher.command(self.release, self.secrets)
        self.assertEqual(str(raised.exception), "secret SHIOAJI_SECRET_KEY is unavailable")
        (self.secrets / "SHIOAJI_API_KEY").unlink()
        with self.assertRaises(RuntimeError) as raised:
            launcher.command(self.release, self.secrets)
        self.assertEqual(str(raised.exception), "secret SHIOAJI_API_KEY is unavailable")
        self.assertNotIn("fixture", str(raised.exception))

    def test_main_replaces_itself_with_the_service_after_dropping_the_old_sdk_log(self) -> None:
        order: list[str] = []
        with mock.patch.object(launcher, "command", return_value=("python", ["python", "serve"], {"PATH": "/usr/bin:/bin"})) as command, \
                mock.patch.object(launcher.os, "unlink", side_effect=lambda path: order.append(f"unlink {path}")), \
                mock.patch.object(launcher.os, "chdir", side_effect=lambda path: order.append("chdir")), \
                mock.patch.object(launcher.os, "execve", side_effect=lambda *args: order.append("execve")) as execve:
            launcher.main()
        command.assert_called_once_with(MODULE_PATH.resolve().parent)
        execve.assert_called_once_with("python", ["python", "serve"], {"PATH": "/usr/bin:/bin"})
        self.assertEqual(order, ["unlink /run/aiql-market-log/shioaji.log", "chdir", "execve"])

    def test_main_reports_why_it_did_not_start_and_never_execs(self) -> None:
        with mock.patch.object(launcher, "command", side_effect=RuntimeError("secret SHIOAJI_API_KEY is unavailable")), \
                mock.patch.object(launcher.os, "execve") as execve, mock.patch.object(launcher.sys, "stderr") as stderr:
            self.assertEqual(launcher.main(), 1)
        execve.assert_not_called()
        self.assertIn("market service not started: secret SHIOAJI_API_KEY is unavailable", "".join(call.args[0] for call in stderr.write.call_args_list))

    def test_a_log_that_is_not_there_does_not_stop_the_start(self) -> None:
        with mock.patch.object(launcher, "command", return_value=("python", ["python"], {})), \
                mock.patch.object(launcher.os, "unlink", side_effect=FileNotFoundError), \
                mock.patch.object(launcher.os, "chdir"), mock.patch.object(launcher.os, "execve") as execve:
            launcher.main()
        execve.assert_called_once()

    def test_the_launcher_has_nothing_of_paper_or_the_broker(self) -> None:
        source = MODULE_PATH.read_text(encoding="utf-8")
        for forbidden in ("/srv/aiql", "AIQL_MARKET_RUNTIME_ROOT", "broker.sock", "/run/aiql-broker", "execution-", "FINMIND", "subprocess"):
            self.assertNotIn(forbidden, source, forbidden)

    def test_the_unit_runs_as_the_broker_user_with_its_own_directories(self) -> None:
        unit = (ROOT / "deploy/host/aiql-bot-market.service").read_text(encoding="utf-8")
        for line in (
            "User=aiql-broker", "Group=aiql-runtime", "SupplementaryGroups=aiql-broker",
            "ExecStart=/usr/bin/python3 -B /opt/aiql/host-broker/current/market_service.py",
            # /run is empty after a reboot and docker does not create a missing
            # mount source: the socket's directory must exist before docker
            # starts the bot containers again.
            "Type=exec", "Before=docker.service",
            # The bots mount the socket's directory: it must survive a restart.
            "RuntimeDirectory=aiql-market aiql-market-log", "RuntimeDirectoryMode=0750", "RuntimeDirectoryPreserve=yes",
            "StateDirectory=aiql-market", "StateDirectoryMode=0700",
            # The service ends itself on a new release and once a day.
            "Restart=always", "RestartSec=10",
            # Behind Paper and the gateway for processor and memory, and bounded.
            # 20 is below the weight docker gives the Paper container (39 or 100).
            "CPUWeight=20", "OOMScoreAdjust=500", "MemoryMax=768M",
            "After=network-online.target aiql-boot-secrets.service",
            "NoNewPrivileges=true", "ProtectSystem=strict", "UMask=0077", "WantedBy=multi-user.target",
        ):
            self.assertIn(line + "\n", unit, line)
        # Nothing of Paper's is writable to it, and the secrets are only read.
        for forbidden in ("ReadWritePaths", "/srv/aiql", "/run/aiql-broker", "Environment="):
            self.assertNotIn(forbidden, unit, forbidden)
        self.assertEqual(launcher.SOCKET, "/run/aiql-market/market.sock")
        self.assertEqual(launcher.STATE_DIR, "/var/lib/aiql-market")
        self.assertTrue(launcher.SDK_LOG.startswith("/run/aiql-market-log/"))

    def test_the_image_ships_the_launcher_where_the_host_control_looks_for_it(self) -> None:
        # install-host-broker copies /opt/aiql/host-broker out of the image; bot-start
        # refuses unless that copy has the launcher, and mounts the socket's directory.
        dockerfile = (ROOT / "deploy/container/Dockerfile").read_text(encoding="utf-8")
        runtime = dockerfile.split("FROM runtime-python-base AS runtime\n", 1)[1]
        copies = [line.split() for line in runtime.splitlines() if line.startswith("COPY ") and "deploy/host-broker/market_service.py" in line]
        self.assertEqual(len(copies), 1)
        self.assertEqual(copies[0][-1], "/opt/aiql/host-broker/")
        self.assertIn("deploy/host-broker/gateway.py", copies[0])
        control = (ROOT / "internal/papercontrol/bots.go").read_text(encoding="utf-8")
        for line in (
            'botMarketUnit      = "aiql-bot-market.service"',
            'botMarketLauncher  = "' + MODULE_PATH.name + '"',
            'botMarketMount     = "' + str(pathlib.PurePosixPath(launcher.SOCKET).parent) + '"',
            'botMarketSocket = "' + launcher.SOCKET + '"',
        ):
            self.assertIn(line + "\n", control, line)


if __name__ == "__main__":
    unittest.main()
