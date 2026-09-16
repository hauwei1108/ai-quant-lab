"""A bounded historical reader must not wait for the full Paper session."""
import base64
import json
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout
import io
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / "deploy/host/aiql-host").read_text(encoding="utf-8")
HELPERS = SOURCE[SOURCE.index("acquire_control_lock() {"):SOURCE.index("install -d -o root -g aiql-broker")]
WORKER_PATH = ROOT / "deploy/host/historical_market.py"
SPEC = importlib.util.spec_from_file_location("historical_market", WORKER_PATH)
WORKER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(WORKER)
HELPERS = HELPERS.replace("/usr/local/bin/historical_market.py", str(WORKER_PATH))


def request(tool="market", args=None):
    args = args if args is not None else ["data", "sync", "--source", "shioaji", "--dataset", "futures-kbars", "--product", "TX", "--start", "2025-04-10", "--end", "2025-04-10"]
    return base64.urlsafe_b64encode(json.dumps({"schema_version": 1, "tool": tool, "arguments": args}).encode()).decode().rstrip("=")


class HistoricalMarketReadTests(unittest.TestCase):
    def test_worker_uses_only_the_bound_market_cli_and_a_clean_environment(self):
        digest = "a" * 64
        image = "681311246911.dkr.ecr.ap-east-2.amazonaws.com/ai-quant-lab-runtime@sha256:" + digest
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            release = root / "releases" / digest
            for name in ("venv/bin/python", "tools/market/bin/market.py"):
                target = release / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("fixture", encoding="utf-8")
            current = SimpleNamespace(path=release)
            secrets = root / "secrets"
            secrets.mkdir()
            for name in ("SHIOAJI_API_KEY", "SHIOAJI_SECRET_KEY"):
                (secrets / name).write_text("fixture-only")
            output = json.dumps({"tool": "market", "command": "data sync", "data": {"order_effect": "none"}})
            read_text = Path.read_text
            def unprivileged_read(path,*args,**kwargs):
                if path.as_posix() == "/srv/aiql/deployments/paper.current": raise PermissionError("root-only deployment metadata")
                return read_text(path,*args,**kwargs)
            with patch.multiple(WORKER, RELEASES=root/"releases", CURRENT=SimpleNamespace(resolve=lambda:current.path), SECRET_ROOT=secrets, WORK_ROOT=root/"private"), patch.object(Path,"read_text",unprivileged_read), patch.object(WORKER.subprocess, "run", return_value=SimpleNamespace(returncode=0,stdout=output,stderr="")) as execute, redirect_stdout(io.StringIO()):
                self.assertEqual(WORKER.run(request(),image),0)
                argv = execute.call_args.args[0]
                self.assertEqual(argv[:3],[str(release/"venv/bin/python"),"-B",str(release/"tools/market/bin/market.py")])
                env = execute.call_args.kwargs["env"]
                self.assertEqual({key for key in env if key.startswith("SHIOAJI_")},{"SHIOAJI_API_KEY","SHIOAJI_SECRET_KEY"})
                self.assertFalse(any(key.startswith("AWS_") or key.startswith("OPENAI_") for key in env))
                self.assertEqual(env["HOME"],str(root/"private"))
                self.assertEqual(env["AIQL_MARKET_RUNTIME_ROOT"],"/srv/aiql/development")
                self.assertEqual(execute.call_args.kwargs["timeout"],150)
                current.path = root / "different-release"
                with self.assertRaises(ValueError): WORKER.run(request(),image)
                self.assertEqual(execute.call_count,1)

    def test_broker_or_oversized_input_is_rejected_before_payload_or_secret_access(self):
        with patch.object(WORKER,"bound_release",side_effect=AssertionError("payload access")):
            for value in (request("broker",["execution-submit"]),"x"*65537):
                with self.assertRaises(ValueError): WORKER.run(value,"unused")

    def test_native_sdk_noise_is_not_forwarded_and_python_errors_are_bounded(self):
        envelope={"tool":"market","command":"data sync","status":"ok","data":{"record_count":30}}
        value=WORKER.market_envelope("private SDK diagnostic\n"+json.dumps(envelope,indent=2)+"\nprivate trailing diagnostic", "",0)
        self.assertEqual(value,envelope)
        self.assertNotIn("private",json.dumps(value))
        with self.assertRaises(WORKER.HistoricalMarketError) as caught:
            WORKER.market_envelope("", "PermissionError: private path or content",1)
        self.assertEqual(caught.exception.code,"filesystem_denied")
        with self.assertRaises(WORKER.HistoricalMarketError):
            WORKER.market_envelope(json.dumps(envelope)+"\n"+json.dumps(envelope),"",0)

    def test_history_dispatch_precedes_secret_refresh_and_broker_install(self):
        branch = SOURCE[SOURCE.index('  run-host-tool)\n    test "$#" -eq 1 || { echo "usage:'):]
        self.assertLess(branch.index('run_read_only_historical_market_tool "$1"'),branch.index('fetch_secret SHIOAJI_API_KEY'))
        self.assertLess(branch.index('exit "$?"'),branch.index('/usr/local/bin/aiql-install-host-broker'))
        worker = SOURCE[SOURCE.index('run_read_only_historical_market_tool() {'):SOURCE.index('install -d -o root -g aiql-broker')]
        self.assertNotIn('quant-host-tool',worker)
        self.assertNotIn('aiql-install-host-broker',worker)
        self.assertIn('RestrictAddressFamilies=AF_INET AF_INET6',worker)
        self.assertIn('MemoryMax=512M',worker)

    def test_saved_route_does_not_fall_back_when_the_historical_worker_rejects(self):
        # Exercise the actual dispatch under Bash; all external effects are stubs.
        bash = r"C:\Program Files\Git\bin\bash.exe" if os.name == "nt" else "bash"
        begin = SOURCE.index('  run-host-tool)\n    test "$#" -eq 1 || { echo "usage:')
        body = SOURCE[begin:SOURCE.index('\n  sync-data)',begin)]
        script = '''set -euo pipefail
HOST_TOOL_ROUTE=historical
run_read_only_historical_market_tool() { echo historical-rejected; return 2; }
fetch_secret() { echo unexpected-secret-access; return 90; }
case run-host-tool in
''' + body + '\nesac\n'
        result = subprocess.run([bash,"-c",script,"test",request()],capture_output=True,text=True,timeout=3)
        self.assertEqual(result.returncode,2,result.stderr)
        self.assertEqual(result.stdout.strip(),"historical-rejected")
        self.assertNotIn('is_read_only_historical_market_request',body)

    def test_invalid_historical_request_never_becomes_a_legacy_request(self):
        base=json.loads(base64.urlsafe_b64decode(request()+"="*(-len(request())%4)))["arguments"]
        with self.assertRaises(ValueError): WORKER.route_request(request(args=base+["--source","finmind"]))
        self.assertEqual(WORKER.route_request(request("broker",["snapshot"])),"legacy")

    def test_only_the_bounded_read_command_can_use_the_independent_lock(self):
        allowed = request()
        decoded = json.loads(base64.urlsafe_b64decode(allowed + "=" * (-len(allowed) % 4)))
        base = decoded["arguments"]
        rejected = [ request(args=base + ["--source", "finmind"]), request(args=base + ["--output", "/etc/anything"]), request(args=base + ["--session", "live"]), "not-base64"]
        for value in [allowed, *rejected]:
            result = subprocess.run([sys.executable, "-B", str(WORKER_PATH), "--route", value], env={**os.environ, "PYTHONOPTIMIZE": "1"}, capture_output=True, text=True)
            self.assertEqual(result.returncode == 0, value == allowed, result.stderr)

    @unittest.skipIf(os.name == "nt", "actual POSIX flock is verified in Linux CI")
    def test_market_runs_while_paper_is_locked_and_broker_fails_promptly(self):
        with tempfile.TemporaryDirectory() as temporary:
            script = 'set -euo pipefail\nCONTROL_LOCK="$1/paper.lock"\n' + HELPERS + '\nexec 8>"$CONTROL_LOCK"\nflock -x 8\nroute=$(python3 -B "' + str(WORKER_PATH) + '" --route "$2")\nacquire_host_tool_lock "$route"\n'
            for value, code in [(request(), 0), (request("broker", ["snapshot"]), 75)]:
                result = subprocess.run(["bash", "-c", script, "test", temporary, value], capture_output=True, text=True, timeout=3)
                self.assertEqual(result.returncode, code, result.stderr)

    @unittest.skipIf(os.name == "nt", "actual POSIX flock is verified in Linux CI")
    def test_second_market_reader_fails_promptly_instead_of_killing_the_first(self):
        with tempfile.TemporaryDirectory() as temporary:
            script = 'set -euo pipefail\nCONTROL_LOCK="$1/paper.lock"\n' + HELPERS + '\nexec 8>"$1/market-read-control.lock"\nflock -x 8\nroute=$(python3 -B "' + str(WORKER_PATH) + '" --route "$2")\nacquire_host_tool_lock "$route"\n'
            result = subprocess.run(["bash", "-c", script, "test", temporary, request()], capture_output=True, text=True, timeout=3)
            self.assertEqual(result.returncode, 75, result.stderr)


if __name__ == "__main__":
    unittest.main()
