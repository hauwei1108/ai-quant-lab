"""Runs deploy/host/aiql-watchdog against stub docker, systemctl, systemd-cat
and aiql-agent-paper.

The script's host paths are rewritten into a temporary directory; everything
else (bash, seq, head, date) is the real tool. Each case sets the containers
docker reports and checks what the watchdog did: whether it called heal,
stopped Live, wrote the Live-ran record and raised the journal alert.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
NEVER = "0001-01-01T00:00:00Z"
PAPER_ID = "a" * 64
STOPPED_AT = "2026-10-23T01:00:00.5Z"

DOCKER = r'''#!/usr/bin/env python3
import json, os, sys
state_path = os.environ["WATCHDOG_STATE"]
state = json.load(open(state_path))
with open(os.environ["WATCHDOG_CALLS"], "a") as calls:
    calls.write("docker " + " ".join(sys.argv[1:]) + "\n")
if state.get("docker_down"):
    sys.stderr.write("Cannot connect to the Docker daemon\n")
    sys.exit(1)
args = sys.argv[1:]
containers = state["containers"]
if state.get("docker_hangs") and args[0] != "stop" or state.get("stop_hangs") and args[0] == "stop":
    import time
    time.sleep(10)
if args[0] == "inspect":
    name, form = args[-1], args[args.index("--format") + 1]
    row = containers.get(name)
    if name in state.get("inspect_fails", []):
        sys.stderr.write("Error response from daemon\n")
        sys.exit(1)
    if row is None:
        sys.stderr.write("Error: No such object: " + name + "\n")
        sys.exit(1)
    values = {
        "{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}": row["status"] + " " + row.get("health", "none"),
        "{{.State.Status}} {{.State.StartedAt}}": row["status"] + " " + row.get("started", "0001-01-01T00:00:00Z"),
        "{{.Id}} {{.State.Status}} {{.State.FinishedAt}}": row.get("id", "") + " " + row["status"] + " " + row.get("finished", "0001-01-01T00:00:00Z"),
    }
    print(values[form])
elif args[0] == "ps":
    wanted = args[args.index("--filter") + 1].removeprefix("name=^/").removesuffix("$")
    if wanted in containers:
        print(wanted)
elif args[0] == "stop":
    containers[args[-1]]["status"] = "exited"
    json.dump(state, open(state_path, "w"))
else:
    sys.exit(2)
'''

HEAL = r'''#!/usr/bin/env python3
import json, os, sys
with open(os.environ["WATCHDOG_CALLS"], "a") as calls:
    calls.write("aiql-agent-paper " + " ".join(sys.argv[1:]) + "\n")
state_path = os.environ["WATCHDOG_STATE"]
state = json.load(open(state_path))
if state.get("heal_repairs"):
    state["containers"]["aiql-operational"].update(status="running", health="healthy")
    json.dump(state, open(state_path, "w"))
'''

STUBS = {
    "docker": DOCKER,
    "aiql-agent-paper": HEAL,
    "systemctl": "#!/bin/bash\necho \"systemctl $*\" >> \"$WATCHDOG_CALLS\"\nexit 0\n",
    "systemd-cat": "#!/bin/bash\ncat >> \"$WATCHDOG_ALERTS\"\n",
    "sleep": "#!/bin/bash\nexit 0\n",
}


class WatchdogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="aiql-watchdog-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.bin = self.tmp / "bin"
        self.state_dir = self.tmp / "var/lib/aiql-host"
        self.srv = self.tmp / "srv/aiql"
        for directory in (self.bin, self.state_dir, self.srv / "deployments", self.tmp / "run/aiql-broker"):
            directory.mkdir(parents=True)
        (self.srv / "deployments/paper.current").write_text("sha256:" + "b" * 64 + "\n")
        for name, body in STUBS.items():
            path = self.bin / name
            path.write_text(body)
            path.chmod(0o755)
        self.script = self.tmp / "aiql-watchdog"
        self.rewrite_state_dir()
        self.calls = self.tmp / "calls.log"
        self.alerts = self.tmp / "alerts.log"

    def rewrite_state_dir(self) -> None:
        """Writes the script with its host paths moved under the temporary root."""
        script = (ROOT / "deploy/host/aiql-watchdog").read_text(encoding="utf-8")
        for old, new in (("/usr/local/bin/aiql-agent-paper", str(self.bin / "aiql-agent-paper")),
                         ("/var/lib/aiql-host", str(self.state_dir)),
                         ("/srv/aiql", str(self.srv)),
                         ("/run/aiql-broker", str(self.tmp / "run/aiql-broker"))):
            script = script.replace(old, new)
        # A docker that hangs is cut after one second here, not thirty, and a
        # stop that hangs after two, not sixty.
        script = script.replace("docker_timeout=30", "docker_timeout=1")
        script = script.replace("timeout 60 docker stop", "timeout 2 docker stop")
        self.script.write_text(script)
        self.script.chmod(0o755)

    def run_watchdog(self, containers: dict, **flags) -> tuple[int, list[str], list[dict]]:
        state = self.tmp / "state.json"
        state.write_text(json.dumps({"containers": containers, **flags}))
        self.calls.write_text("")
        self.alerts.write_text("")
        env = {"PATH": f"{self.bin}:{os.environ['PATH']}", "WATCHDOG_STATE": str(state),
               "WATCHDOG_CALLS": str(self.calls), "WATCHDOG_ALERTS": str(self.alerts)}
        result = subprocess.run(["bash", str(self.script)], env=env, capture_output=True, text=True, timeout=60)
        alerts = [json.loads(line) for line in self.alerts.read_text().splitlines() if line]
        return result.returncode, self.calls.read_text().splitlines(), alerts

    def owner_stop(self, finished: str = STOPPED_AT) -> None:
        (self.state_dir / "paper.stopped-by-owner").write_text(f"{PAPER_ID} {finished}\n")

    @staticmethod
    def paper(status: str, health: str = "none", finished: str = NEVER) -> dict:
        return {"status": status, "health": health, "id": PAPER_ID, "finished": finished, "started": "2026-10-22T23:00:00Z"}

    @staticmethod
    def live(status: str = "created", started: str = NEVER) -> dict:
        return {"status": status, "started": started}

    def heals(self, calls: list[str]) -> int:
        return calls.count("aiql-agent-paper heal")

    def test_the_owners_stop_is_honoured_while_the_same_container_is_exited(self) -> None:
        self.owner_stop()
        code, calls, alerts = self.run_watchdog({"aiql-operational": self.paper("exited", finished=STOPPED_AT), "aiql-live": self.live()})
        self.assertEqual((code, self.heals(calls), alerts), (0, 0, []))

    def test_a_running_paper_beside_the_record_is_healed(self) -> None:
        self.owner_stop()
        code, calls, alerts = self.run_watchdog({"aiql-operational": self.paper("running", "unhealthy"), "aiql-live": self.live()}, heal_repairs=True)
        self.assertEqual((code, self.heals(calls), alerts), (0, 1, []))

    def test_a_later_stop_of_the_same_container_is_not_the_owners(self) -> None:
        self.owner_stop()
        code, calls, alerts = self.run_watchdog({"aiql-operational": self.paper("exited", finished="2026-10-23T03:00:00Z"), "aiql-live": self.live()}, heal_repairs=True)
        self.assertEqual((code, self.heals(calls), alerts), (0, 1, []))

    def test_a_recreated_container_is_not_the_one_the_owner_stopped(self) -> None:
        self.owner_stop()
        recreated = {**self.paper("exited", finished=STOPPED_AT), "id": "c" * 64}
        code, calls, _ = self.run_watchdog({"aiql-operational": recreated, "aiql-live": self.live()}, heal_repairs=True)
        self.assertEqual((code, self.heals(calls)), (0, 1))

    def test_a_record_beside_a_recovery_gate_is_alerted_and_not_healed(self) -> None:
        self.owner_stop()
        (self.state_dir / "RECOVERY_REQUIRES_RECONCILIATION").write_text("{}")
        code, calls, alerts = self.run_watchdog({"aiql-operational": self.paper("exited", finished=STOPPED_AT), "aiql-live": self.live()})
        self.assertEqual((code, self.heals(calls)), (1, 0))
        self.assertEqual((alerts[0]["paper_container_healthy"], alerts[0]["paper_stopped_by_owner"], alerts[0]["live_skeleton_stopped"]), (False, False, True))

    def test_a_docker_that_does_not_answer_is_alerted_and_never_reported_stopped(self) -> None:
        self.owner_stop()
        code, calls, alerts = self.run_watchdog({}, docker_down=True)
        self.assertEqual((code, self.heals(calls)), (1, 1))
        self.assertEqual((alerts[0]["paper_container_healthy"], alerts[0]["paper_stopped_by_owner"], alerts[0]["live_skeleton_stopped"]), (False, False, False))
        self.assertFalse((self.state_dir / "live.ran").exists())

    def test_a_paused_live_is_stopped_recorded_and_alerted(self) -> None:
        code, calls, alerts = self.run_watchdog({"aiql-operational": self.paper("running", "healthy"), "aiql-live": self.live("paused", "2026-10-23T02:00:00Z")})
        self.assertEqual(code, 1)
        self.assertIn("docker stop -t 20 aiql-live", calls)
        self.assertEqual((self.state_dir / "live.ran").read_text(), "2026-10-23T02:00:00Z\n")
        self.assertEqual((alerts[0]["paper_container_healthy"], alerts[0]["live_skeleton_stopped"], alerts[0]["live_ran_recorded"]), (True, False, True))
        # Live is handled before any Paper repair.
        self.assertLess(calls.index("docker stop -t 20 aiql-live"), calls.index(next(c for c in calls if "aiql-operational" in c)))

    def test_a_never_started_live_caught_mid_removal_is_alerted_without_a_record(self) -> None:
        code, calls, alerts = self.run_watchdog({"aiql-operational": self.paper("running", "healthy"), "aiql-live": self.live("removing")})
        self.assertEqual(code, 1)
        self.assertIn("docker stop -t 20 aiql-live", calls)
        self.assertFalse((self.state_dir / "live.ran").exists())
        self.assertFalse(alerts[0]["live_skeleton_stopped"])

    def test_an_exited_live_that_once_started_is_recorded_and_alerted_once(self) -> None:
        containers = {"aiql-operational": self.paper("running", "healthy"), "aiql-live": self.live("exited", "2026-10-23T02:00:00Z")}
        code, calls, alerts = self.run_watchdog(containers)
        self.assertEqual(code, 1)
        self.assertNotIn("docker stop -t 20 aiql-live", calls)
        self.assertTrue((self.state_dir / "live.ran").exists())
        self.assertEqual((alerts[0]["live_skeleton_stopped"], alerts[0]["live_ran_detected"], alerts[0]["live_ran_recorded"]), (True, True, True))
        # The record stays; later runs do not alert on it again.
        code, _, alerts = self.run_watchdog(containers)
        self.assertEqual((code, alerts), (0, []))

    def test_a_live_ran_record_that_cannot_be_written_alerts_on_every_run(self) -> None:
        unwritable = self.tmp / "missing-dir/live.ran"
        self.script.write_text(self.script.read_text().replace(f"live_ran={self.state_dir}/live.ran", f"live_ran={unwritable}"))
        containers = {"aiql-operational": self.paper("running", "healthy"), "aiql-live": self.live("exited", "2026-10-23T02:00:00Z")}
        for _ in range(2):
            code, _, alerts = self.run_watchdog(containers)
            self.assertEqual(code, 1)
            self.assertEqual((alerts[0]["live_ran_detected"], alerts[0]["live_ran_recorded"]), (True, False))
        self.assertFalse(unwritable.exists())

    def test_a_live_ran_path_that_is_a_fifo_is_alerted_and_never_opened(self) -> None:
        os.mkfifo(self.state_dir / "live.ran")
        containers = {"aiql-operational": self.paper("running", "healthy"), "aiql-live": self.live("running", "2026-10-23T02:00:00Z")}
        code, calls, alerts = self.run_watchdog(containers)
        self.assertEqual(code, 1)
        self.assertIn("docker stop -t 20 aiql-live", calls)
        self.assertEqual((alerts[0]["live_skeleton_stopped"], alerts[0]["live_ran_detected"], alerts[0]["live_ran_recorded"]), (False, True, False))

    def test_a_live_ran_path_that_is_a_dangling_link_is_alerted_and_not_followed(self) -> None:
        target = self.tmp / "elsewhere/live.ran"
        target.parent.mkdir()
        (self.state_dir / "live.ran").symlink_to(target)
        code, _, alerts = self.run_watchdog({"aiql-operational": self.paper("running", "healthy"), "aiql-live": self.live("exited", "2026-10-23T02:00:00Z")})
        self.assertEqual(code, 1)
        self.assertEqual((alerts[0]["live_ran_detected"], alerts[0]["live_ran_recorded"]), (True, False))
        self.assertFalse(target.exists())

    def test_an_empty_live_ran_record_left_by_a_failed_write_is_written_again(self) -> None:
        (self.state_dir / "live.ran").write_text("")
        code, _, alerts = self.run_watchdog({"aiql-operational": self.paper("running", "healthy"), "aiql-live": self.live("exited", "2026-10-23T02:00:00Z")})
        self.assertEqual(code, 1)
        self.assertEqual((alerts[0]["live_ran_detected"], alerts[0]["live_ran_recorded"]), (True, True))
        self.assertEqual((self.state_dir / "live.ran").read_text(), "2026-10-23T02:00:00Z\n")

    def test_an_absent_live_is_stopped_and_a_healthy_paper_passes(self) -> None:
        code, calls, alerts = self.run_watchdog({"aiql-operational": self.paper("running", "healthy")})
        self.assertEqual((code, self.heals(calls), alerts), (0, 0, []))

    def test_the_owners_stop_of_a_paper_that_never_started_is_honoured(self) -> None:
        self.owner_stop(NEVER)
        code, calls, alerts = self.run_watchdog({"aiql-operational": self.paper("created"), "aiql-live": self.live()})
        self.assertEqual((code, self.heals(calls), alerts), (0, 0, []))

    def test_a_record_changed_by_hand_is_not_honoured(self) -> None:
        (self.state_dir / "paper.stopped-by-owner").write_text(f"{PAPER_ID} {STOPPED_AT} \n")
        code, calls, _ = self.run_watchdog({"aiql-operational": self.paper("exited", finished=STOPPED_AT), "aiql-live": self.live()}, heal_repairs=True)
        self.assertEqual((code, self.heals(calls)), (0, 1))

    def test_a_live_docker_lists_but_cannot_inspect_is_stopped_and_alerted(self) -> None:
        code, calls, alerts = self.run_watchdog({"aiql-operational": self.paper("running", "healthy"), "aiql-live": self.live("running", "2026-10-23T02:00:00Z")}, inspect_fails=["aiql-live"])
        self.assertEqual(code, 1)
        self.assertIn("docker stop -t 20 aiql-live", calls)
        self.assertFalse(alerts[0]["live_skeleton_stopped"])

    def test_a_record_that_is_not_a_small_regular_file_is_not_honoured(self) -> None:
        target = self.tmp / "elsewhere"
        target.write_text(f"{PAPER_ID} {STOPPED_AT}\n")
        makers = {
            "fifo": os.mkfifo,
            "symlink": lambda path: path.symlink_to(target),
            "directory": lambda path: path.mkdir(),
            "oversized": lambda path: path.write_text(f"{PAPER_ID} {STOPPED_AT}" + "\n" * 5000),
        }
        for kind, make in makers.items():
            with self.subTest(kind=kind):
                self.state_dir = self.tmp / kind / "var/lib/aiql-host"
                self.state_dir.mkdir(parents=True)
                self.rewrite_state_dir()
                make(self.state_dir / "paper.stopped-by-owner")
                code, calls, _ = self.run_watchdog({"aiql-operational": self.paper("exited", finished=STOPPED_AT), "aiql-live": self.live()})
                self.assertEqual((code, self.heals(calls)), (1, 1))

    def test_a_live_stop_that_hangs_is_cut_off_and_alerted(self) -> None:
        code, calls, alerts = self.run_watchdog({"aiql-operational": self.paper("running", "healthy"), "aiql-live": self.live("running", "2026-10-23T02:00:00Z")}, stop_hangs=True)
        self.assertEqual(code, 1)
        self.assertIn("docker stop -t 20 aiql-live", calls)
        self.assertFalse(alerts[0]["live_skeleton_stopped"])

    def test_a_docker_that_hangs_is_cut_off_and_alerted(self) -> None:
        self.owner_stop()
        code, _, alerts = self.run_watchdog({"aiql-operational": self.paper("exited", finished=STOPPED_AT), "aiql-live": self.live()}, docker_hangs=True)
        self.assertEqual(code, 1)
        self.assertEqual((alerts[0]["paper_container_healthy"], alerts[0]["paper_stopped_by_owner"], alerts[0]["live_skeleton_stopped"]), (False, False, False))

    def test_an_unhealthy_paper_that_heal_cannot_repair_is_alerted(self) -> None:
        code, calls, alerts = self.run_watchdog({"aiql-operational": self.paper("running", "unhealthy"), "aiql-live": self.live()})
        self.assertEqual((code, self.heals(calls)), (1, 1))
        self.assertEqual((alerts[0]["paper_container_healthy"], alerts[0]["paper_stopped_by_owner"], alerts[0]["live_skeleton_stopped"]), (False, False, True))


if __name__ == "__main__":
    unittest.main()
