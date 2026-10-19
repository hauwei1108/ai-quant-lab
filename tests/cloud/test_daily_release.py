"""Current CloudOps receipt and isolated rehearsal-adapter contracts."""
import json
import shutil
import subprocess
import unittest

from tests.cloud.paper_configuration_fixture import ROOT


def cash_selector_evidence():
    return "Active selector rehearsal evidence " + json.dumps({
        "status": "passed", "execution_scope": "isolated_active_selection_and_acceptance",
        "selector_version": "2.0.0", "regime_spec_version": "2.1.0",
        "proposal_action": "cash", "decision_action": "cash",
        "active_regime_verified": False, "strategy_eligibility_verified": False,
        "cash_path_verified": True, "proposal_sha256": "c" * 64,
        "broker_access": False, "orders_submitted": 0,
        "canonical_decision_changed": False, "simulation": True, "live_effect": "none",
    })



class DailyReleasePublicContractTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("jq"), "jq required")
    def test_paused_validation_requires_a_strict_cloud_receipt(self):
        source=(ROOT/".github/workflows/cloud-operations.yml").read_text(encoding="utf-8")
        marker="jq -e --arg release"
        start=source.index(marker)
        start=source.index("'",start)+1
        expression=source[start:source.index("' <<<",start)]
        value={"status":"portfolio_paper_configured_paused","release_id":"probe","timers_enabled_active":False,"safe_paused":True,"paper_was_active":False,"runtime_started":"not_observed","full_cycle_completed":"not_observed","live_effect":"none"}
        for mutate,passed in (({},True),({"timers_enabled_active":True},False),({"paper_was_active":True},False),({"safe_paused":False},False)):
            payload={"stdout":json.dumps({**value,**mutate})}
            process=subprocess.run(["jq","-e","--arg","release","probe","--arg","key","probe/paused-validation-2026-10-14",expression],input=json.dumps(payload),text=True,capture_output=True,timeout=5)
            self.assertEqual(process.returncode==0,passed,process.stderr)


    @unittest.skipUnless(shutil.which("jq"), "jq required")
    def test_host_accepts_only_the_verified_cash_receipt(self):
        host = (ROOT / "deploy/host/aiql-paper-tools").read_text(encoding="utf-8")
        marker = "printf '%s' \"$acceptance\" | jq -e '"
        start = host.index(marker + '.status=="passed" and .execution_scope=="isolated_active_selection_and_acceptance"') + len(marker)
        expression = host[start:host.index("' >/dev/null || return 1", start)]
        value = json.loads(cash_selector_evidence().split(" ", 4)[4])
        result = subprocess.run(["jq", "-e", expression], input=json.dumps(value), text=True, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        value["orders_submitted"] = 1
        rejected = subprocess.run(["jq", "-e", expression], input=json.dumps(value), text=True, capture_output=True, timeout=5)
        self.assertNotEqual(rejected.returncode, 0)



if __name__ == "__main__":
    unittest.main()
