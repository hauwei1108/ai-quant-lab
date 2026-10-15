"""Exercise the installed Host dispatch and failure-safety functions, isolated."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")


def function(name):
    start = SOURCE.index(name + "() {")
    return SOURCE[start:SOURCE.index("\n}\n", start)+3]


@unittest.skipUnless(os.name == "posix", "Host dispatch runs on Linux")
class PortfolioHostBatchTests(unittest.TestCase):
    def test_safety_preserves_authorized_future_timers_only_after_verified_recovery(self):
        for initial, failure, expected, gate_expected in (
            ("enabled", "", "enabled", False),
            ("disabled", "", "disabled", False),
            ("enabled", "reconcile", "disabled", True),
            ("enabled", "close-day", "disabled", True),
            ("enabled", "exchange", "disabled", True),
            ("enabled", "clock", "disabled", True),
            ("enabled", "clock_bad", "disabled", True),
            ("enabled", "existing_gate", "disabled", True),
            ("enabled", "gate_symlink", "disabled", True),
            ("enabled", "gate_write", "disabled", False),
            ("enabled", "disable", "enabled", True),
        ):
            with self.subTest(initial=initial, failure=failure), tempfile.TemporaryDirectory() as temporary:
                gate = Path(temporary) / "gate"
                trace = Path(temporary) / "trace"
                if failure == "existing_gate":
                    gate.touch()
                if failure == "gate_symlink":
                    gate.symlink_to(Path(temporary) / "absent-target")
                script = f'''set -euo pipefail
RECOVERY_GATE={shlex.quote(str(gate))}
TRACE={shlex.quote(str(trace))}
FAIL={shlex.quote(failure or '_')}
PORTFOLIO_PAPER_TIMER_UNITS=(aiql-agent-paper-decision-premarket.timer aiql-agent-paper-decision-intraday.timer aiql-portfolio-paper-tick.timer)
timer_enabled={initial}
timer_active={'active' if initial == 'enabled' else 'inactive'}
date() {{ test "$FAIL" != clock || return 71; if test "$FAIL" = clock_bad; then printf invalid; else printf '11:35'; fi; }}
portfolio_exchange_date() {{ test "$FAIL" != exchange || return 72; printf '2026-10-13'; }}
portfolio_runtime_call() {{
  printf '%s\\n' "$1" >>"$TRACE"
  test "$1" != "$FAIL" || return 1
  if test "$1" = reconcile; then case "$FAIL" in gate_write|disable) return 1;; esac; fi
}}
touch() {{ test "$FAIL" != gate_write || return 73; command touch "$@"; }}
systemctl() {{
  printf 'systemctl %s\\n' "$1" >>"$TRACE"
  case "$1" in
    is-enabled) printf '%s\\n' "$timer_enabled"; test "$timer_enabled" = enabled ;;
    is-active) printf '%s\\n' "$timer_active"; test "$timer_active" = active ;;
    disable) test "$FAIL" != disable || return 74; timer_enabled=disabled; timer_active=inactive ;;
    enable) timer_enabled=enabled; timer_active=active ;;
    *) return 79 ;;
  esac
}}
{function('portfolio_failure_safety')}
set +e
portfolio_failure_safety
result=$?
printf '%s %s\\n' "$timer_enabled" "$timer_active"
exit "$result"
'''
                result = subprocess.run(["bash", "-s"], input=script, text=True, capture_output=True, check=False)
                self.assertEqual(result.returncode, 1 if failure else 0, result.stderr)
                self.assertEqual(gate.exists() or gate.is_symlink(), gate_expected)
                self.assertEqual(result.stdout.strip(), expected + (" active" if expected == "enabled" else " inactive"))
                calls = trace.read_text() if trace.exists() else ""
                self.assertNotIn("systemctl enable", calls)
                if failure not in ("clock", "clock_bad", "exchange"):
                    self.assertIn("close-day\nreconcile\n", calls)
                if failure:
                    self.assertIn("systemctl disable", calls)
                if failure == "gate_symlink":
                    self.assertFalse((Path(temporary) / "absent-target").exists())

    def run_host(self, action, clock, *, fail="", after_call=""):
        with tempfile.TemporaryDirectory() as temporary:
            gate = Path(temporary)/"gate"
            trace = Path(temporary)/"calls"
            trace.touch()
            clock_path = Path(temporary)/"clock"
            clock_path.write_text(clock)
            script = "\n".join(function(name) for name in ("portfolio_tick", "portfolio_finish_day_if_due", "portfolio_poll_once", "portfolio_close_day", "portfolio_failure_safety"))
            script = f'''set -euo pipefail
RECOVERY_GATE={shlex.quote(str(gate))}
TRACE={shlex.quote(str(trace))}
PORTFOLIO_PAPER_TIMER_UNITS=(aiql-agent-paper-decision-premarket.timer aiql-agent-paper-decision-intraday.timer aiql-portfolio-paper-tick.timer)
date() {{ cat {shlex.quote(str(clock_path))}; }}
portfolio_exchange_date() {{ printf '2026-10-13'; }}
portfolio_runtime_call() {{ printf 'runtime %s\\n' "$*" >>"$TRACE"; if test -n {shlex.quote(after_call)}; then printf '%s' {shlex.quote(after_call)} >{shlex.quote(str(clock_path))}; fi; test "$1" != {shlex.quote(fail or '_')}; }}
portfolio_day_open() {{ printf 'runtime open-daily\\n' >>"$TRACE"; }}
portfolio_night_open() {{ printf 'runtime night-open\\n' >>"$TRACE"; }}
portfolio_finalize_session() {{ printf 'runtime close-session %s\\n' "$1" >>"$TRACE"; test close-session != {shlex.quote(fail or '_')}; }}
systemctl() {{ printf 'systemctl %s\\n' "$*" >>"$TRACE"; }}
{script}
{action}
'''
            result = subprocess.run(["bash","-s"],input=script,text=True,capture_output=True,check=False)
            return result, gate.exists(), trace.read_text()

    def test_entire_day_dispatch_and_session_boundaries(self):
        expected = {
            "08:47":"open-daily", "08:48":"poll-risk day 2026-10-13", "11:00":"poll-risk day 2026-10-13",
            "13:43":"close-day day 2026-10-13 --close-reason session_end",
            "13:44":"close-day day 2026-10-13 --close-reason safety_flatten",
            "13:45":"close-session day", "14:00":"close-session day", "15:00":"night-open",
            "23:59":"poll-risk night 2026-10-13", "00:01":"poll-risk night 2026-10-13",
            "04:50":"close-day night 2026-10-13 --close-reason session_end",
            "04:52":"close-day night 2026-10-13 --close-reason session_end",
            "04:55":"close-session night", "05:00":"",
        }
        for clock, command in expected.items():
            with self.subTest(clock=clock):
                result, gate, trace = self.run_host("portfolio_tick",clock)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertEqual(trace.strip(),"runtime "+command if command else "")
                self.assertFalse(gate)

    def test_safety_attempts_both_close_and_reconcile_and_stops_only_when_unknown(self):
        for failure in ("", "close-day", "reconcile"):
            with self.subTest(failure=failure):
                result,gate,trace = self.run_host("portfolio_failure_safety","11:35",fail=failure)
                self.assertEqual(result.returncode,0 if not failure else 1)
                self.assertEqual(gate,bool(failure))
                self.assertIn("runtime close-day day 2026-10-13 --close-reason safety_flatten",trace)
                self.assertIn("runtime reconcile day 2026-10-13",trace)
                disable = "systemctl disable --now aiql-agent-paper-decision-premarket.timer aiql-agent-paper-decision-intraday.timer aiql-portfolio-paper-tick.timer"
                if failure:
                    self.assertIn(disable, trace)
                else:
                    self.assertNotIn("systemctl", trace)

    def test_delayed_dispatch_and_poll_catch_up_to_day_close(self):
        for clock, after_call, expected in (
            ("13:46", "", "runtime close-session day"),
            ("14:00", "", "runtime close-session day"),
            ("13:42", "13:44", "runtime close-day day 2026-10-13 --close-reason safety_flatten"),
            ("13:42", "13:46", "runtime close-session day"),
            ("13:43", "13:46", "runtime close-session day"),
        ):
            with self.subTest(clock=clock, after_call=after_call):
                result, gate, trace = self.run_host("portfolio_tick", clock, after_call=after_call)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(expected, trace)
                self.assertFalse(gate)

    def test_failed_poll_is_not_hidden_by_catchup(self):
        result, _, trace = self.run_host("portfolio_tick", "13:42", fail="poll-risk", after_call="13:46")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("close-session", trace)
        result, _, trace = self.run_host("portfolio_tick", "13:46", fail="close-session")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("close-session", trace)
        result, _, trace = self.run_host("portfolio_tick", "13:43", fail="close-day", after_call="13:46")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("close-session", trace)

    def test_day_tick_lock_contention_fails_before_the_close_window_is_lost(self):
        import fcntl
        start = SOURCE.index("  portfolio-tick|portfolio-day-open|portfolio-night-open|portfolio-poll|portfolio-close|portfolio-finalize)")
        guard = SOURCE[start:].split("\n    ;;", 1)[0].split("\n", 1)[1]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            lock = root/"runtime.lock"
            trace = root/"trace"
            with lock.open("w") as held:
                fcntl.flock(held, fcntl.LOCK_EX)
                script = f'''set -euo pipefail
action=portfolio-tick
PORTFOLIO_RUNTIME_LOCK={shlex.quote(str(lock))}
RECOVERY_GATE={shlex.quote(str(root/"absent-gate"))}
date() {{ printf '13:42'; }}
require_healthy_paper() {{ printf 'called' >{shlex.quote(str(trace))}; }}
{guard}
'''
                started = time.monotonic()
                result = subprocess.run(["bash", "-s"], input=script, text=True, capture_output=True, timeout=15)
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertGreaterEqual(time.monotonic()-started, 9)
                self.assertFalse(trace.exists(), "timed-out tick continued toward Runtime")

    def test_watchdog_deadline_is_limited_to_the_existing_day_window(self):
        service = SOURCE.split("cat >/etc/systemd/system/aiql-portfolio-paper-tick.service <<'UNIT'", 1)[1].split("\nUNIT", 1)[0]
        precheck = next(line.split("=", 1)[1] for line in service.splitlines() if line.startswith("ExecStartPre="))
        command = shlex.split(precheck)
        # systemd expands these escapes before passing the single script arg.
        script = command[2].replace("$$", "$").replace("%%", "%")
        for clock, bounded in (("08:47", True), ("13:44", True), ("13:45", False), ("15:00", False), ("04:50", False)):
            with self.subTest(clock=clock), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                trace = root/"trace"
                for name, body in {
                    "date": f"printf '%s' {shlex.quote(clock)}",
                    "timeout": 'printf "timeout %s\\n" "$*" >>"$TRACE"; shift 3; exec "$@"',
                    "watchdog": 'printf "healthy\\n" >>"$TRACE"',
                }.items():
                    path = root/name
                    path.write_text("#!/bin/bash\nset -euo pipefail\n"+body+"\n")
                    path.chmod(0o700)
                result = subprocess.run([command[0], command[1], script.replace("/usr/local/bin/aiql-watchdog", shlex.quote(str(root/"watchdog")))], env={"PATH": str(root)+":/usr/bin:/bin", "TRACE": str(trace)}, text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                output = trace.read_text()
                self.assertEqual("timeout --signal=TERM --kill-after=2s 30s" in output, bounded)
                self.assertEqual(output.count("healthy"), 1)


if __name__=="__main__":
    unittest.main()
