"""Runtime-native data-only checks; Host orchestration is verified by Go Host QA."""
import json
import os
import pathlib
import shlex
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]


class AgentPaperInputAdapterTest(unittest.TestCase):
    def test_context_roots_drive_sync_without_arbitrary_mounts(self):
        if shutil.which("jq") is None:
            self.skipTest("jq is required for the native Host parser")
        source=(ROOT/"deploy/host/aiql-paper-tools").read_text(encoding="utf-8")
        helper=source[source.index("read_agent_market_roots() {"):source.index("rehearse_agent_paper_decision() {")]
        bash=str(pathlib.Path(os.environ.get("ProgramFiles",r"C:\Program Files"))/"Git/bin/bash.exe") if os.name=="nt" else (shutil.which("bash") or "bash")
        roots=["workspace/data/market/finmind/TaiwanFuturesDaily/TMF","workspace/data/market/finmind/TaiwanFuturesDaily/TX","workspace/data/market/twse/TwseSectorTotalReturn/TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN"]
        cases=[({"context_schema_version":3},2),({"trial_context_schema_version":1,"market_evidence_roots":roots},3),({"trial_context_schema_version":1,"market_evidence_roots":[*roots,"/run/aiql-broker"]},0),({"trial_context_schema_version":1,"market_evidence_roots":[roots[0],roots[0]]},0)]
        with tempfile.TemporaryDirectory() as folder:
            path=pathlib.Path(folder)/"context.json"
            for value,count in cases:
                path.write_text(json.dumps(value),encoding="utf-8")
                jq_lines="jq() { command jq \"$@\" | tr -d '\\r'; }\n" if os.name=="nt" else ""
                script="set -euo pipefail\n"+jq_lines+helper+"\nPAPER_CONTAINER=qa\ndocker() { printf 'sync:%s\\n' \"$*\" >&2; }\n"+"read_agent_market_roots "+shlex.quote(path.as_posix())+"\nsync_agent_market_roots 2026-09-09\n"
                result=subprocess.run([bash,"-s"],input=script,text=True,capture_output=True,cwd=ROOT,check=False)
                self.assertEqual(result.returncode==0,count>0,result.stderr)
                self.assertEqual(result.stderr.count("sync:"),count)
                if count==3:
                    self.assertIn("--dataset sector-total-return",result.stderr)
                    self.assertIn("--product TX --start 2021-01-04",result.stderr)


    def test_auxiliary_sync_preserves_completed_day_and_incremental_calendar_coverage(self):
        if shutil.which("jq") is None:
            self.skipTest("jq is required for the native Host parser")
        source = (ROOT / "deploy/host/aiql-paper-tools").read_text(encoding="utf-8")
        helper = source[source.index("read_agent_market_roots() {"):source.index("rehearse_agent_paper_decision() {")]
        bash = str(pathlib.Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git/bin/bash.exe") if os.name == "nt" else (shutil.which("bash") or "bash")
        harness = r'''set -euo pipefail
jq() { command jq "$@" | tr -d '\r'; }
PAPER_CONTAINER=fixture
AGENT_MARKET_ROOTS=(
 workspace/data/market/finmind/TaiwanStockGovernmentBankBuySellSupport/TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT
 workspace/data/market/finmind/TaiwanSecuritiesLendingFeeCrowding/TAIWAN-SECURITIES-LENDING-FEE-CROWDING
 workspace/data/market/finmind/TaiwanFuturesDaily/TX
)
docker() {
  printf 'CALL:%s\n' "$*" >&2
  case "$*" in
    *" summary "*) printf '{"data":{"date":"2026-09-18"}}' ;;
    *" data status "*) printf '{"data":{"continuous_start":"2021-01-04","continuous_end":"%s","requested_end":"2026-09-20"}}' "$PREVIOUS_END" ;;
    *) printf '{"status":"success"}' ;;
  esac
}
'''
        for previous_end, raw_sync_count in [("2026-09-18", 1), ("2026-09-20", 0)]:
            with self.subTest(previous_end=previous_end):
                script = harness + helper + "\nPREVIOUS_END=" + previous_end + "\nsync_agent_market_roots 2026-09-20\n"
                result = subprocess.run([bash, "-s"], input=script, text=True, capture_output=True, cwd=ROOT, check=False)
                self.assertEqual(result.returncode, 0, result.stderr)
                lines = result.stderr.splitlines()
                self.assertIn("--product TX --start 2021-01-04", lines[0])
                self.assertIn("--start 2026-09-18 --end 2026-09-18", lines[2])
                self.assertEqual(result.stderr.count("--dataset securities-lending-all"), raw_sync_count)
                if raw_sync_count:
                    self.assertIn("--start 2026-09-19 --end 2026-09-20", result.stderr)
                self.assertIn("data project --dataset securities-lending-fee-crowding --start 2021-01-04 --end 2026-09-20", lines[-1])
