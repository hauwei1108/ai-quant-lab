"""The off-session selector rehearsal adapter, run in isolation without Docker."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
BASH = shutil.which("bash") if os.name != "nt" else r"C:\Program Files\Git\bin\bash.exe"


@unittest.skipUnless(shutil.which("jq"), "Host jq required")
class OffsessionSelectorRehearsalTests(unittest.TestCase):
    def test_offsession_selector_rehearsal_has_no_network_broker_or_order_capability(self):
        source=(ROOT/"deploy/host/aiql-paper-tools").read_text(encoding="utf-8")
        function=source[source.index("rehearse_offsession_daily_selection() {"):source.index("add_daily_roster_mount() {")]
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/"deployments").mkdir()
            (root/"deployments/paper.current").write_text("sha256:"+"a"*64)
            market_root=root/"paper/workspace/data/market/fixture";market_root.mkdir(parents=True)
            context=root/"context.json";context.write_text("{}")
            payload={
                "status":"passed","execution_scope":"isolated_selection_and_acceptance",
                "selector_version":"2.0.0","regime_binding_version":"2.1.0",
                "strategy_eligibility_verified":True,
                "decision_action":"cash","proposal_sha256":"b"*64,"broker_access":False,
                "orders_submitted":0,"canonical_decision_changed":False,
                "trading_date":"2026-09-23","replay_anchor":"2026-09-24","replay_age_days":1,
                "historical_regime_binding_verified":True,"canonical_shadow_reused":False,
                "transaction_authority":False,"simulation":True,"live_effect":"none",
            }
            function=function.replace("/srv/aiql/",root.as_posix()+"/").replace("/usr/local/bin/aiql-host","aiql_host")
            script=r'''set -euo pipefail
PAPER_CONTAINER=isolated
read_agent_market_roots() { AGENT_MARKET_ROOTS=(workspace/data/market/fixture); }
aiql_host() { :; }
add_daily_roster_mount() { :; }
docker() { printf 'docker:%s\n' "$*" >>"$TRACE"; printf '%s' "$PAYLOAD"; }
''' + function + '\nrehearse_offsession_daily_selection "$CONTEXT" release-r5 2026-09-24\n'
            scenario=root/"offsession.sh";scenario.write_text(script,encoding="utf-8",newline="\n")
            completed=subprocess.run([BASH,scenario.as_posix()],env=dict(os.environ,TRACE=str(root/"trace"),PAYLOAD=json.dumps(payload),CONTEXT=str(context)),capture_output=True,text=True,timeout=5)
            trace=(root/"trace").read_text()
            self.assertEqual(completed.returncode,0,completed.stderr+trace)
            self.assertIn("Off-session selector replay evidence",completed.stdout)
            self.assertIn("--network none",trace)
            self.assertIn("--tmpfs /opt/aiql/workspace/signals:",trace)
            self.assertIn("--tmpfs /opt/aiql/workspace/automation/agent-paper-inbox:",trace)
            self.assertIn("dst=/opt/aiql/workspace/data/market/fixture,readonly",trace)
            self.assertIn("rehearse-offsession-selection",trace)
            self.assertNotIn("quant-host-tool",trace)
            self.assertNotIn("order",trace.lower())
            unavailable=dict(payload,status="not_observed",reason="historical_control_incompatible")
            for key in ("selector_version","regime_binding_version","strategy_eligibility_verified","decision_action","historical_regime_binding_verified","canonical_shadow_reused"):
                unavailable.pop(key)
            retried=subprocess.run([BASH,scenario.as_posix()],env=dict(os.environ,TRACE=str(root/"trace2"),PAYLOAD=json.dumps(unavailable),CONTEXT=str(context)),capture_output=True,text=True,timeout=5)
            self.assertEqual(retried.returncode,0,retried.stderr)
            self.assertIn("Off-session selector replay evidence",retried.stdout)
