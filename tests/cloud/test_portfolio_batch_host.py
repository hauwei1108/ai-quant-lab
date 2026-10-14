"""Exercise the installed Host dispatch and failure-safety functions, isolated."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")


def function(name):
    start = SOURCE.index(name + "() {")
    return SOURCE[start:SOURCE.index("\n}\n", start)+3]


@unittest.skipUnless(os.name == "posix", "Host dispatch runs on Linux")
class PortfolioHostBatchTests(unittest.TestCase):
    def run_host(self, action, clock, *, fail=""):
        with tempfile.TemporaryDirectory() as temporary:
            gate = Path(temporary)/"gate"
            trace = Path(temporary)/"calls"
            trace.touch()
            script = "\n".join(function(name) for name in ("portfolio_tick", "portfolio_poll_once", "portfolio_close_day", "portfolio_failure_safety"))
            script = f'''set -euo pipefail
RECOVERY_GATE={shlex.quote(str(gate))}
TRACE={shlex.quote(str(trace))}
PORTFOLIO_PAPER_TIMER_UNITS=(aiql-agent-paper-decision-premarket.timer aiql-agent-paper-decision-intraday.timer aiql-portfolio-paper-tick.timer)
date() {{ printf '%s' {shlex.quote(clock)}; }}
portfolio_exchange_date() {{ printf '2026-10-13'; }}
portfolio_runtime_call() {{ printf 'runtime %s\\n' "$*" >>"$TRACE"; test "$1" != {shlex.quote(fail or '_')}; }}
portfolio_day_open() {{ printf 'runtime open-daily\\n' >>"$TRACE"; }}
portfolio_night_open() {{ printf 'runtime night-open\\n' >>"$TRACE"; }}
portfolio_finalize_session() {{ printf 'runtime close-session %s\\n' "$1" >>"$TRACE"; }}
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
            "13:45":"close-session day", "14:00":"", "15:00":"night-open",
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

    def test_safety_attempts_both_close_and_reconcile_before_stopping_full_timer_set(self):
        for failure in ("", "close-day", "reconcile"):
            with self.subTest(failure=failure):
                result,gate,trace = self.run_host("portfolio_failure_safety","11:35",fail=failure)
                self.assertEqual(result.returncode,0 if not failure else 1)
                self.assertEqual(gate,bool(failure))
                self.assertIn("runtime close-day day 2026-10-13 --close-reason safety_flatten",trace)
                self.assertIn("runtime reconcile day 2026-10-13",trace)
                self.assertIn("systemctl disable --now aiql-agent-paper-decision-premarket.timer aiql-agent-paper-decision-intraday.timer aiql-portfolio-paper-tick.timer",trace)


if __name__=="__main__":
    unittest.main()
