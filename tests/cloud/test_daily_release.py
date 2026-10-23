"""Current CloudOps receipt and isolated rehearsal-adapter contracts."""
import json
import shutil
import subprocess
import unittest

from tests.cloud.paper_configuration_fixture import ROOT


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



if __name__ == "__main__":
    unittest.main()
