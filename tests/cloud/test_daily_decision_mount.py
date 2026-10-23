"""Exercise the Host's actual generated-roster mount builder without Docker."""
import hashlib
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
class DecisionWorkerMountTests(unittest.TestCase):
    def test_daily_worker_can_start_with_a_missing_market_directory(self):
        self.check_worker(market_present=False, daily=True)

    def test_existing_market_directory_remains_readonly(self):
        self.check_worker(market_present=True, daily=True)

    def test_legacy_context_cannot_use_daily_missing_data_behavior(self):
        self.check_worker(market_present=False, daily=False)

    def test_failed_source_with_stale_directory_is_hidden_from_worker(self):
        self.check_worker(market_present=True, daily=True, failed=True)

    def test_codex_proxy_is_detached_and_stopped_when_the_worker_returns(self):
        self.check_worker(market_present=True, daily=True, codex=True)

    def check_worker(self, *, market_present, daily, failed=False, codex=False):
        source = (ROOT / "deploy/host/aiql-paper-tools").read_text(encoding="utf-8")
        helper = source[source.index("add_daily_roster_mount() {"):source.index("\ncase ")]
        availability = source[source.index("agent_market_root_available() {"):source.index("rehearse_agent_paper_decision() {")]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            paper = root / "paper"
            market = paper / "workspace/data/market/twse/TwseSectorTotalReturn/TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN"
            if market_present:
                market.mkdir(parents=True)
            (root / "deployments").mkdir()
            (root / "deployments/paper.current").write_bytes(b"test-image\n")
            ref = "workspace/automation/runtime-control/rosters/generated.json"
            roster = paper / ref
            roster.parent.mkdir(parents=True)
            roster.write_bytes(b'{"paper_roster_schema_version":1,"strategies":[]}')
            context = root / "context.json"
            context.write_text(json.dumps({"daily_context_schema_version": 1, "roster_reference": {"path": ref, "sha256": hashlib.sha256(roster.read_bytes()).hexdigest()}} if daily else {"context_schema_version": 3}))
            (root / "input.json").write_bytes(b'{"data_status":"missing"}')
            script = r'''set -euo pipefail
ROOT="$1"
DECISION_ROOT="$ROOT/decisions"; INBOX_ROOT="$ROOT/inbox"
SECRETS_DIR="$ROOT/secrets"; AIQL_PAPER_OPERATION=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa; AIQL_PAPER_INVOCATION=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
read_agent_market_roots() { AGENT_MARKET_ROOTS=(workspace/data/market/twse/TwseSectorTotalReturn/TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN); AGENT_MARKET_AVAILABLE_ROOTS=("${AGENT_MARKET_ROOTS[@]}"); }
host_configuration() { :; }
install() { mkdir -p "$ROOT/output"; }
timeout() { shift; "$@"; }
docker() {
  if test "$1" != run; then return 0; fi
  printf '%s\n' "$@" >"$ROOT/docker-args.txt"
  local argument mount_source
  for argument in "$@"; do
    case "$argument" in
      type=bind,*)
        mount_source="${argument#*,}"; mount_source="${mount_source#*=}"; mount_source="${mount_source%%,*}"
        if ! test -e "$mount_source"; then
          echo 'invalid mount config for type "bind": bind source path does not exist' >&2
          return 125
        fi ;;
    esac
  done
  printf '{"action":"cash"}' >"$ROOT/output/paper-decision.json"
}
'''
            if os.name == "nt":
                script += 'jq() { command jq "$@" | tr -d "\\r"; }\n'
            if failed:
                script += 'read_agent_market_roots() { AGENT_MARKET_ROOTS=(workspace/data/market/twse/TwseSectorTotalReturn/TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN); AGENT_MARKET_AVAILABLE_ROOTS=(); }\n'
            script += (availability + helper).replace("/srv/aiql/", root.as_posix() + "/").replace("/usr/local/bin/aiql-host configuration-mounts", "host_configuration")
            if codex:
                # The proxy client keeps running (and writing) until it is
                # removed; it must neither hold the tool's pipes nor outlive it.
                script += r'''
mkdir -p "$SECRETS_DIR" && printf 'synthetic-test-only\n' >"$SECRETS_DIR/OPENAI_API_KEY"
sleep() { :; }
decision_docker() {
  case "$1" in
    inspect) echo true; return 0 ;;
    rm) printf '%s\n' "$*" >>"$ROOT/docker-rm.txt"; touch "$ROOT/proxy-removed"; return 0 ;;
  esac
  local argument
  for argument in "$@"; do
    if test "$argument" = codex-responses-api-proxy; then
      cat >/dev/null
      local attempt
      for attempt in $(seq 1 300); do
        test ! -e "$ROOT/proxy-removed" || return 0
        echo proxy-output; echo proxy-error >&2
        command sleep 0.1
      done
      return 0
    fi
  done
  fallback_docker "$@"
}
eval "fallback_$(declare -f docker)"
docker() { decision_docker "$@"; }
'''
            mode = "codex" if codex else "fallback"
            script += '\nrun_decision_container premarket ' + mode + ' "$ROOT/input.json" "$ROOT/output" "$ROOT/unused.json" "$ROOT/context.json"\n'
            script_path = root / "worker.sh"
            script_path.write_text(script, encoding="utf-8", newline="\n")
            result = subprocess.run([BASH, script_path.as_posix(), root.as_posix()], capture_output=True, text=True, timeout=20)
            if codex:
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("proxy-output", result.stdout)
                self.assertNotIn("proxy-error", result.stderr)
                self.assertEqual((root / "docker-rm.txt").read_text().split(), ["rm", "-f", "aiql-paper-proxy-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"])
            if not daily and not market_present:
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((root / "output/paper-decision.json").exists())
                return
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads((root / "output/paper-decision.json").read_bytes())["action"], "cash")
            arguments = (root / "docker-args.txt").read_text()
            if market_present and not failed:
                self.assertIn(f"type=bind,src={market.as_posix()},dst=/opt/aiql/{market.relative_to(paper).as_posix()},readonly", arguments)
            else:
                self.assertIn(f"--tmpfs\n/opt/aiql/{market.relative_to(paper).as_posix()}:ro,noexec,nosuid,nodev,size=1m", arguments)
                self.assertEqual(market.exists(), market_present, "Source files must not be fabricated or removed during a decision")


@unittest.skipIf(os.name == "nt", "the production Host uses Linux Bash and jq")
class DailyDecisionMountTests(unittest.TestCase):
    def test_exact_generated_roster_is_readonly_and_drift_is_rejected(self):
        source = (ROOT / "deploy/host/aiql-paper-tools").read_text(encoding="utf-8")
        helper = source[source.index("add_daily_roster_mount() {"):source.index("run_decision_container() {")]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ref = "workspace/automation/runtime-control/rosters/generated.json"
            roster = root / ref
            roster.parent.mkdir(parents=True)
            roster.write_bytes(b'{"paper_roster_schema_version":1,"strategies":[]}')
            context = root / "context.json"
            context.write_text(json.dumps({"daily_context_schema_version": 1, "roster_reference": {"path": ref, "sha256": hashlib.sha256(roster.read_bytes()).hexdigest()}}))
            script = helper.replace('/srv/aiql/paper/', temporary + '/')
            script += '\nargs=(); add_daily_roster_mount "$1" args || exit $?; printf "%s\\n" "${args[@]}"\n'
            run = lambda: subprocess.run(["bash", "-c", script, "test", str(context)], capture_output=True, text=True, timeout=5)
            first = run()
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual(first.stdout.splitlines(), ["--mount", f"type=bind,source={roster},target=/opt/aiql/{ref},readonly"])
            roster.write_bytes(b'changed')
            self.assertNotEqual(run().returncode, 0)
            roster.unlink()
            self.assertNotEqual(run().returncode, 0)
