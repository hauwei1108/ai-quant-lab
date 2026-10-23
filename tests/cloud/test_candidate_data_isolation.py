"""Exercise the production producer with one denied candidate-only dataset."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
BASH = shutil.which("bash") if os.name != "nt" else r"C:\Program Files\Git\bin\bash.exe"


@unittest.skipUnless(shutil.which("jq"), "Host jq required")
class CandidateDataIsolationTests(unittest.TestCase):
    def test_denied_government_data_does_not_stop_other_candidate_producers(self):
        source = (ROOT / "deploy/host/aiql-paper-tools").read_text(encoding="utf-8")
        helper = source[source.index("sync_agent_market_roots() {"):source.index("rehearse_agent_paper_decision() {")]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = r'''set -euo pipefail
PAPER_CONTAINER=isolated
AGENT_MARKET_ROOTS=(
 workspace/data/market/finmind/TaiwanFuturesDaily/TX
 workspace/data/market/finmind/TaiwanStockGovernmentBankBuySellSupport/TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT
 workspace/data/market/finmind/TaiwanSecuritiesLendingFeeCrowding/TAIWAN-SECURITIES-LENDING-FEE-CROWDING)
jq() { command jq "$@" | tr -d '\r'; }
paper_market_stage() { :; }
paper_market_command() {
 printf '%s:%s\n' "$1" "$2" >>"$TRACE"
 case "$1:$2" in
  sync:TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT) printf '{"error":{"code":"finmind_http_error","details":{"http_status":400}}}'; return 6;;
  summary:TX) printf '{"data":{"date":"2026-10-06"}}';;
  status:*) printf '{"data":{"continuous_start":"2021-01-04","continuous_end":"2026-10-06"}}';;
  *) printf '{}';;
 esac
}
''' + helper + '\nsync_agent_market_roots 2026-10-06 candidate-isolated\n'
            path = root / "probe.sh"
            path.write_text(script, encoding="utf-8", newline="\n")
            result = subprocess.run([BASH, path.as_posix()], env=dict(os.environ, TRACE=str(root / "trace")), capture_output=True, text=True, timeout=10)
            trace = (root / "trace").read_text()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("projection:TAIWAN-SECURITIES-LENDING-FEE-CROWDING", trace)


if __name__ == "__main__":
    unittest.main()
