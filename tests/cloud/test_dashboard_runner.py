"""Behaviour of the Paper Dashboard runner (issue #102), with docker and the Go control plane faked."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
IMAGE = "sha256:" + "b" * 64
OLD_IMAGE = "sha256:" + "a" * 64


class DashboardRunnerBehaviour(unittest.TestCase):
    def run_runner(self, **overrides):
        bash = str(Path(r"C:\Program Files\Git\bin\bash.exe")) if os.name == "nt" else shutil.which("bash")
        self.assertTrue(bash, "bash is required")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for relative in ("srv/aiql/deployments", "srv/aiql/paper/runtime", "usr/local/bin", "bin"):
                (root / relative).mkdir(parents=True, exist_ok=True)
            (root / "srv/aiql/deployments/dashboard.current").write_text(IMAGE + "\n")
            (root / "srv/aiql/paper/runtime/runtime.sqlite3").write_text("fixture")
            secrets_dir = root / "etc/aiql/secrets"
            secrets_dir.mkdir(parents=True)
            if not overrides.pop("secret_missing", False):
                (secrets_dir / "DASHBOARD_GOOGLE_OAUTH").write_text('{"google_client_id":"id","google_client_secret":"fixture-secret","allowed_email":"owner@example.test"}', encoding="utf-8")
            state = {"calls": [], "images": [IMAGE], "containers": {}, "paper_running": True, "run_exit": 0}
            state.update(overrides)
            state_path = root / "state.json"
            state_path.write_text(json.dumps(state))
            runner = (ROOT / "deploy/host/aiql-dashboard-paper-run").read_text(encoding="utf-8")
            for prefix in ("/srv/aiql", "/usr/local/bin"):
                runner = runner.replace(prefix, (root / prefix.lstrip("/")).as_posix())
            binary_path = (root / "bin").as_posix()
            if os.name == "nt":
                binary_path = "/" + binary_path[0].lower() + binary_path[2:]
            runner = runner.replace("set -euo pipefail", 'set -euo pipefail\nexport PATH="' + binary_path + ':$PATH"', 1)
            script = root / "runner.sh"
            script.write_text(runner, encoding="utf-8", newline="\n")
            fake = (ROOT / "tests/cloud/dashboard_runner_fake.py").as_posix()
            for name, directory in (("docker", "bin"), ("aiql-agent-paper", "usr/local/bin")):
                wrapper = root / directory / name
                wrapper.write_text('#!/bin/sh\nexec python "' + fake + '" ' + name + ' "$@"\n', encoding="utf-8", newline="\n")
                wrapper.chmod(0o755)
            env = {**os.environ, "PATH": str(root / "bin") + os.pathsep + os.environ["PATH"], "MSYS2_ARG_CONV_EXCL": "*",
                   "AIQL_RUNNER_FAKE_STATE": str(state_path), "SECRETS_DIR": secrets_dir.as_posix()}
            result = subprocess.run([bash, str(script)], env=env, cwd=root, text=True, capture_output=True, timeout=60)
            observed = json.loads(state_path.read_text())
        return result, observed

    @staticmethod
    def calls(observed, name, action=None):
        return [c for c in observed["calls"] if c["name"] == name and (action is None or c["args"][:1] == [action])]

    def test_starts_when_the_paper_container_is_not_running(self):
        result, observed = self.run_runner(paper_running=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.calls(observed, "docker", "run")), 1)
        self.assertIn("the Paper container is not reachable", result.stderr)
        # The note must not trip a Host journal reason that would mislead the status.
        for token in ("permission denied", "Permission denied", "No such file or directory", "docker: error", "AccessDenied"):
            self.assertNotIn(token, result.stderr)

    def test_missing_image_stops_with_a_classified_reason_and_never_pulls(self):
        result, observed = self.run_runner(images=[])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("No such file or directory", result.stderr)  # the Go status classifies path_missing
        self.assertEqual(self.calls(observed, "docker", "pull"), [])
        self.assertEqual(self.calls(observed, "docker", "run"), [])

    def test_pins_the_image_and_replaces_a_stale_pin(self):
        _, observed = self.run_runner()
        self.assertEqual(observed["containers"]["aiql-dashboard-image-pin"]["image"], IMAGE)
        create = self.calls(observed, "docker", "create")[0]["args"]
        self.assertIn("--network", create)
        self.assertEqual(create[create.index("--network") + 1], "none")
        self.assertNotIn("start", [c["args"][0] for c in self.calls(observed, "docker")])

        _, observed = self.run_runner(containers={"aiql-dashboard-image-pin": {"image": OLD_IMAGE, "state": "created"}})
        self.assertEqual(observed["containers"]["aiql-dashboard-image-pin"]["image"], IMAGE)
        self.assertEqual(len(self.calls(observed, "docker", "rm")), 1)

        _, observed = self.run_runner(containers={"aiql-dashboard-image-pin": {"image": IMAGE, "state": "created"}})
        self.assertEqual(self.calls(observed, "docker", "create"), [])
        self.assertEqual(self.calls(observed, "docker", "rm"), [])

    def test_secret_goes_only_through_stdin_and_every_mount_is_read_only(self):
        result, observed = self.run_runner()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (run,) = self.calls(observed, "docker", "run")
        self.assertIn("fixture-secret", run["stdin"])
        self.assertFalse(any("fixture-secret" in arg for c in observed["calls"] for arg in c["args"]))
        self.assertNotIn("fixture-secret", result.stdout + result.stderr)
        mounts = [run["args"][i + 1] for i, arg in enumerate(run["args"]) if arg == "--mount"]
        self.assertGreaterEqual(len(mounts), 2)
        for mount in mounts:
            self.assertTrue(mount.endswith(",readonly"), mount)
        self.assertIn("AIQL_DASHBOARD_CONFIGURATION=available", run["args"])
        self.assertNotIn("broker", " ".join(run["args"]))

    def test_dashboard_runs_on_a_bridge_network_publishing_only_loopback(self):
        result, observed = self.run_runner()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (run,) = self.calls(observed, "docker", "run")
        args = run["args"]
        # host networking would bypass the instance metadata hop limit and expose
        # the instance role to an internet-facing process.
        self.assertEqual(args[args.index("--network") + 1], "bridge")
        self.assertNotIn("host", [args[i + 1] for i, arg in enumerate(args) if arg == "--network"])
        self.assertEqual([args[i + 1] for i, arg in enumerate(args) if arg in ("--publish", "-p")], ["127.0.0.1:8088:8088"])
        self.assertIn("AIQL_DASHBOARD_LISTEN=0.0.0.0:8088", args)
        source = (ROOT / "deploy/host/aiql-dashboard-paper-run").read_text(encoding="utf-8")
        self.assertNotIn("--network host", source)

    def test_go_memory_limit_stays_below_the_container_memory_limit(self):
        result, observed = self.run_runner()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (run,) = self.calls(observed, "docker", "run")
        args = run["args"]
        memory = args[args.index("--memory") + 1]
        limits = [args[i + 1] for i, arg in enumerate(args) if arg == "--env" and args[i + 1].startswith("GOMEMLIMIT=")]
        self.assertEqual((memory, limits), ("256m", ["GOMEMLIMIT=192MiB"]))
        self.assertLess(int(limits[0].removeprefix("GOMEMLIMIT=").removesuffix("MiB")), int(memory.removesuffix("m")))

    def test_unavailable_configuration_mounts_are_reported_not_fatal(self):
        result, observed = self.run_runner(configuration_fails=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (run,) = self.calls(observed, "docker", "run")
        self.assertIn("AIQL_DASHBOARD_CONFIGURATION=unavailable", run["args"])
        self.assertFalse(any("/opt/aiql/strategies" in arg for arg in run["args"]))

    def test_mount_strings_that_could_carry_options_are_reported_unavailable(self):
        for mounts in ([{"source": "/srv/aiql/paper/configuration/strategies,type=volume", "target": "/opt/aiql/strategies"}],
                       [{"source": "/srv/aiql/paper/configuration/strategies", "target": "relative/strategies"}],
                       [{"source": "/srv/aiql/paper/configuration/strategies", "target": "/opt/aiql/strategies|/etc"}]):
            with self.subTest(mounts=mounts):
                result, observed = self.run_runner(configuration_mounts=mounts)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                (run,) = self.calls(observed, "docker", "run")
                self.assertIn("AIQL_DASHBOARD_CONFIGURATION=unavailable", run["args"])
                self.assertFalse(any("strategies" in arg for arg in run["args"]))

    def test_missing_secret_file_keeps_a_classified_reason_and_never_starts_the_dashboard(self):
        result, observed = self.run_runner(secret_missing=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("No such file or directory", result.stderr)  # the Go status classifies path_missing
        self.assertIn("DASHBOARD_GOOGLE_OAUTH", result.stderr)
        self.assertNotIn("fixture-secret", result.stdout + result.stderr)
        # Starting with empty input would log "authentication configuration is invalid" last and mask it.
        self.assertEqual(self.calls(observed, "docker", "run"), [])

    def test_dashboard_exit_status_is_the_runner_status(self):
        result, _ = self.run_runner(run_exit=1)
        self.assertEqual(result.returncode, 1)


if __name__ == "__main__":
    unittest.main()
