"""Retained container recreation and inherited Host lock adapters."""
import json
import os
import shlex
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tests.cloud.paper_configuration_fixture import ROOT, IMAGE


@unittest.skipIf(os.name == "nt", "uses Linux inherited flock descriptors")
class ControlLockTests(unittest.TestCase):
    def test_inherited_lock_is_reused_and_competing_switch_fails_immediately(self):
        source = (ROOT / "deploy/host/aiql-host").read_text(encoding="utf-8")
        helper = source[source.index("acquire_control_lock() {"):source.index("install -d -o root")]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            child = root / "child.sh"
            child.write_text("set -eu\nCONTROL_LOCK=" + str(root / "control.lock") + "\n" + helper + "\nacquire_control_lock try\n")
            script = "set -eu\nexec 9>" + str(root / "control.lock") + "\nflock -x 9\nbash " + str(child) + "\nif ( exec 9>&-; bash " + str(child) + " ); then exit 19; fi\n"
            result = subprocess.run([shutil.which("bash"), "-s"], input=script, text=True, capture_output=True, timeout=3)
            self.assertEqual(result.returncode, 0, result.stderr)



class ContainerConfigurationTests(unittest.TestCase):
    def test_actual_container_recreation_preserves_finmind_without_a_previous_container(self):
        source = (ROOT / "deploy/host/aiql-host").read_text(encoding="utf-8")
        start = source.index("deploy_container() {")
        helper = source[start:source.index("\n}\n", start) + 3]
        bash = r"C:\Program Files\Git\bin\bash.exe" if os.name == "nt" else shutil.which("bash")
        for had_finmind, authorize_status in ((False, 0), (True, 0), (False, 9)):
            with self.subTest(had_finmind=had_finmind, authorize_status=authorize_status), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                for path in ("srv/aiql/deployments", "srv/aiql/paper/runtime", "run/aiql-secrets", "var/lib/aiql-host"):
                    (root / path).mkdir(parents=True)
                (root / "srv/aiql/deployments/paper.current").write_text(IMAGE + "\n")
                (root / "srv/aiql/paper/runtime/runtime.sqlite3").touch()
                (root / "var/lib/aiql-host/paper-switch.pending.json").write_text(json.dumps({"finmind_mounted": had_finmind}))
                (root / "run/aiql-secrets/FINMIND_TOKEN").write_text("synthetic-test-only")
                rewritten = helper.replace("/usr/local/bin/aiql-agent-paper", "fixture_control")
                for prefix in ("/srv/aiql", "/run/aiql-secrets", "/var/lib/aiql-host"):
                    rewritten = rewritten.replace(prefix, (root / prefix.lstrip("/")).as_posix())
                capture = root / "create-args"
                calls = root / "calls"
                script = "set -euo pipefail\n" + rewritten + "\n" + f'''
REGION=test
LOG_GROUP=test
RECOVERY_GATE={shlex.quote((root / 'gate').as_posix())}
CONTROL_LOCK={shlex.quote((root / 'lock').as_posix())}
HOST_BROKER_REQUIRED={shlex.quote((root / 'broker-required').as_posix())}
recovery_release=false
fixture_control() {{
  test "$#" -eq 2 && test "$1" = authorize-paper-image && test "$2" = {shlex.quote(IMAGE)} || return 99
  printf 'authorize\n' >>{shlex.quote(calls.as_posix())}
  return {authorize_status}
}}
require_environment() {{ return 0; }}
require_image_digest() {{ return 0; }}
container_name() {{ printf aiql-operational; }}
paper_configuration_mounts() {{ return 0; }}
seed_workspace_state() {{ echo unexpected-seed >&2; return 91; }}
fetch_secret() {{ echo unexpected-secret-fetch >&2; return 92; }}
systemctl() {{ return 0; }}
test() {{ if builtin test "$1" = -S; then return 0; fi; builtin test "$@"; }}
jq() {{ command jq "$@" | tr -d '\\r'; }}
docker() {{
  printf '%s\\n' "$1" >>{shlex.quote(calls.as_posix())}
  case "$1" in
    inspect) return 1 ;;
    create) printf '%s\\n' "$@" >{shlex.quote(capture.as_posix())} ;;
    pull) return 93 ;;
  esac
  return 0
}}
deploy_container paper {shlex.quote(IMAGE)} true
'''
                result = subprocess.run([bash, "-s"], input=script, text=True, capture_output=True, env={**os.environ, "MSYS2_ARG_CONV_EXCL": "*"}, timeout=5)
                if authorize_status:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse(capture.exists())
                    self.assertEqual(calls.read_text().splitlines(), ["authorize"])
                    continue
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(calls.read_text().splitlines()[0], "authorize")
                args = capture.read_text()
                self.assertEqual("target=/run/secrets/FINMIND_TOKEN,readonly" in args, had_finmind)
                self.assertNotIn("inspect", calls.read_text())
                self.assertNotIn("pull", calls.read_text())



if __name__ == "__main__":
    unittest.main()
