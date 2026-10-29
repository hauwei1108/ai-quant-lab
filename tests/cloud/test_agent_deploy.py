"""Runs deploy/host/aiql-agent-deploy and the SSM document's command script
against stubs.

The deploy script's host paths are rewritten into a temporary directory and
its PATH gets a stub directory first (date, git, flock stay real unless
stubbed). Each case checks that bad arguments, the build window, downgrades,
a busy lock and a changed bundle are refused before anything runs, and that a
verified bundle reaches install-control with fd 9 closed.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "deploy/host/aiql-agent-deploy"
TEMPLATE = ROOT / "deploy/aws-host/template.yaml"
COMMIT = "a" * 40
OLDER = "b" * 40

# date: AIQL_FAKE_DATE is "<weekday> <HH> <MM>"; +%u, +%H and +%M answer from it.
DATE = r'''#!/bin/bash
read -r u h m <<< "$AIQL_FAKE_DATE"
case "$*" in *%u*) echo "$u" ;; *%H*) echo "$h" ;; *%M*) echo "$m" ;; *) /bin/date "$@" ;; esac
'''
# git: records calls; merge-base answers from AIQL_FAKE_ANCESTORS ("x..y" pairs).
GIT = r'''#!/bin/bash
echo "git $*" >> "$AIQL_CALLS"
args=("$@"); test "${args[0]}" = -C && args=("${args[@]:2}")
case "${args[0]}" in
  fetch|cat-file) exit 0 ;;
  merge-base) case " $AIQL_FAKE_ANCESTORS " in *" ${args[2]}..${args[3]} "*) exit 0 ;; *) exit 1 ;; esac ;;
  worktree) exit 9 ;;
esac
exit 0
'''


class AgentDeployTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="aiql-agent-deploy-"))
        self.addCleanup(subprocess.run, ["rm", "-rf", str(self.tmp)])
        self.stubs = self.tmp / "stubs"
        self.stubs.mkdir()
        for name, body in (("date", DATE), ("git", GIT)):
            (self.stubs / name).write_text(body)
            (self.stubs / name).chmod(0o755)
        for name in ("opt", "state", "lock", "log"):
            (self.tmp / name).mkdir()
        text = SCRIPT.read_text(encoding="utf-8")
        for old, new in (("export PATH=", f"export PATH={self.stubs}:"),
                         ("/opt/", f"{self.tmp}/opt/"),
                         ("/var/lib/aiql-host/", f"{self.tmp}/state/"),
                         ("/run/lock", f"{self.tmp}/lock"),
                         ("/var/log/", f"{self.tmp}/log/")):
            self.assertIn(old, text)
            text = text.replace(old, new)
        self.script = self.tmp / "aiql-agent-deploy"
        self.script.write_text(text)
        self.calls = self.tmp / "calls"
        self.calls.touch()

    def run_deploy(self, action: str, argument: str, *, date: str = "6 10 00", ancestors: str = "",
                   extra: list[str] | None = None) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ, AIQL_FAKE_DATE=date, AIQL_FAKE_ANCESTORS=ancestors, AIQL_CALLS=str(self.calls))
        return subprocess.run(["bash", str(self.script), action, argument, *(extra or [])],
                              capture_output=True, text=True, env=env, timeout=30)

    def error(self, result: subprocess.CompletedProcess[str]) -> str:
        self.assertEqual(result.returncode, 2, result.stderr)
        return json.loads(result.stderr.strip().splitlines()[-1])["error_code"]

    def make_bundle(self, content: bytes = b"bundle") -> str:
        sha = hashlib.sha256(content).hexdigest()
        bundle = self.tmp / "opt" / f"aiql-host-control-{sha[:8]}"
        bundle.mkdir()
        (bundle / "host-control.tar.gz").write_bytes(content)
        (bundle / "host-control.conf").write_text(f"PROJECT_NAME='ai-quant-lab'\nCONTROL_BUNDLE_SHA256='{sha}'\n")
        # The stub installer records its arguments and whether fd 9 (the lock) leaked into it.
        (bundle / "install-control").write_text(
            f'#!/bin/bash\necho "$*" > {self.tmp}/installed\nif test -e /proc/self/fd/9; then echo leaked >> {self.tmp}/installed; fi\n')
        return sha

    def test_arguments_are_checked_before_anything_runs(self) -> None:
        cases = [
            ("status", "", "argument_invalid"),
            ("status", "x", "action_not_allowed"),
            ("build-release", COMMIT[:39], "commit_invalid"),
            ("build-release", COMMIT.upper(), "commit_invalid"),
            ("build-release", COMMIT + ";id", "argument_invalid"),
            ("install-control", "c" * 63, "bundle_sha256_invalid"),
            ("upgrade-paired", "/".join(["r", "c", "p", "sha256:i", "t", "sha256:j"]), "argument_invalid"),
            ("upgrade-paired", "/".join(["r", "c", "p", "sha256:i", "t", "sha256:j", "d" * 64, "x"]), "argument_invalid"),
            ("upgrade-paired", "/".join(["-r", "c", "p", "sha256:i", "t", "sha256:j", "d" * 64]), "argument_invalid"),
            ("upgrade-paired", "/".join(["r", "c", "p", "sha256:i", "..", "sha256:j", "d" * 64]), "argument_invalid"),
            ("upgrade-paired-recover", "d" * 64 + "/../x.json", "argument_invalid"),
            ("upgrade-paired-recover", "d" * 64 + "/.x.json", "request_name_invalid"),
        ]
        for action, argument, expected in cases:
            with self.subTest(action=action, argument=argument):
                self.assertEqual(self.error(self.run_deploy(action, argument)), expected)
        self.assertEqual(self.error(self.run_deploy("build-release", COMMIT, extra=["more"])), "usage_invalid")
        self.assertEqual(self.calls.read_text(), "")

    def test_builds_only_outside_the_day_session_and_never_downgrade(self) -> None:
        for date in ("1 06 00", "3 10 00", "5 14 29"):
            with self.subTest(date=date):
                self.assertEqual(self.error(self.run_deploy("build-release", COMMIT, date=date)), "build_window_closed")
        self.assertEqual(self.calls.read_text(), "")
        self.assertEqual(self.error(self.run_deploy("build-release", COMMIT, date="2 14 30")), "commit_not_on_main")
        self.assertEqual(self.error(self.run_deploy("build-release", COMMIT, date="6 10 00")), "commit_not_on_main")
        (self.tmp / "state" / "agent-last-build").write_text(OLDER + "\n")
        on_main = f"{COMMIT}..origin/main"
        self.assertEqual(self.error(self.run_deploy("build-release", COMMIT, ancestors=on_main)),
                         "commit_older_than_last_build")
        # A commit that contains the last build reaches the build (the stub worktree then fails).
        result = self.run_deploy("build-release", COMMIT, ancestors=f"{on_main} {OLDER}..{COMMIT}")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"worktree add --quiet --detach {self.tmp}/opt/aiql-paper-build-{COMMIT[:12]} {COMMIT}",
                      self.calls.read_text())

    def test_only_a_verified_bundle_is_installed_and_the_lock_does_not_leak(self) -> None:
        self.assertEqual(self.error(self.run_deploy("install-control", "e" * 64)), "bundle_not_built")
        sha = self.make_bundle()
        lock = self.tmp / "lock" / "aiql-agent-deploy.lock"
        # flock hands the lock to sleep, so the whole process group is killed afterwards.
        busy = subprocess.Popen(["flock", str(lock), "sleep", "5"], start_new_session=True)
        self.addCleanup(lambda: busy.poll() is None and os.killpg(busy.pid, 9))
        for _ in range(50):
            if lock.exists() and subprocess.run(["flock", "-n", str(lock), "true"]).returncode != 0:
                break
            subprocess.run(["sleep", "0.1"])
        self.assertEqual(self.error(self.run_deploy("install-control", sha)), "deploy_busy")
        os.killpg(busy.pid, 9)
        busy.wait()
        result = self.run_deploy("install-control", sha)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.tmp / "installed").read_text(), "host-control.conf\n")
        bundle = self.tmp / "opt" / f"aiql-host-control-{sha[:8]}"
        (bundle / "host-control.tar.gz").write_bytes(b"changed")
        self.assertEqual(self.error(self.run_deploy("install-control", sha)), "bundle_sha256_mismatch")
        (bundle / "host-control.tar.gz").write_bytes(b"bundle")
        (bundle / "host-control.conf").write_text("CONTROL_BUNDLE_SHA256='" + "f" * 64 + "'\n")
        self.assertEqual(self.error(self.run_deploy("install-control", sha)), "bundle_configuration_mismatch")
        bundle.rename(self.tmp / "real")
        bundle.symlink_to(self.tmp / "real")
        self.assertEqual(self.error(self.run_deploy("install-control", sha)), "bundle_not_built")


class DocumentCommandTests(unittest.TestCase):
    def run_document(self, action: str, argument: str) -> subprocess.CompletedProcess[str]:
        text = TEMPLATE.read_text(encoding="utf-8")
        block = text[text.index("              runCommand:\n") + len("              runCommand:\n"):text.index("      Tags:", text.index("runCommand:"))]
        lines = yaml.safe_load(block)
        with tempfile.TemporaryDirectory() as directory:
            stub = Path(directory)
            for name in ("aiql-agent-paper", "aiql-agent-deploy"):
                (stub / name).write_text(f'#!/bin/bash\necho "{name} $*"\n')
                (stub / name).chmod(0o755)
            script = "\n".join(lines).replace("{{ action }}", action).replace("{{ argument }}", argument)
            script = script.replace("/usr/local/bin/", f"{stub}/")
            return subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=10)

    def test_resume_strategy_takes_exactly_one_strategy_and_version(self) -> None:
        result = self.run_document("resume-strategy", "tmf_breakout/1.2.0")
        self.assertEqual(result.stdout, "aiql-agent-paper resume-strategy tmf_breakout 1.2.0\n", result.stderr)
        for argument in ("tmf_breakout", "tmf_breakout/1/2", "/1.2.0", "tmf_breakout/", ""):
            with self.subTest(argument=argument):
                result = self.run_document("resume-strategy", argument)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")

    def test_deploy_actions_go_to_the_deploy_script_and_others_are_refused(self) -> None:
        self.assertEqual(self.run_document("build-release", COMMIT).stdout, f"aiql-agent-deploy build-release {COMMIT}\n")
        self.assertEqual(self.run_document("review-enable", "rel-1").stdout, "aiql-agent-paper review-enable rel-1\n")
        self.assertEqual(self.run_document("install-control", "").returncode, 2)
        refused = self.run_document("complete-recovery", "")
        self.assertEqual((refused.returncode, refused.stdout), (2, ""))


if __name__ == "__main__":
    unittest.main()
