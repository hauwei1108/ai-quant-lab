"""Table-driven tests for .claude/hooks/guard.py and .claude/hooks/commit_gate.py.

Every case runs the hook as a subprocess with a PreToolUse JSON payload on
stdin, exactly as Claude Code does. Secrets in the hook environment are fake
values injected here; the real environment is never read for them.

Literal tokens that the guard bans in file content (order APIs, key prefixes,
Live markers and similar) are assembled from fragments so that this file passes
the guard and the repository false-positive scan itself.
"""

from __future__ import annotations

import base64
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
GUARD = REPO / ".claude" / "hooks" / "guard.py"
COMMIT_GATE = REPO / ".claude" / "hooks" / "commit_gate.py"
ROOT = str(REPO)
ROOT_FWD = ROOT.replace("\\", "/")
HOME = os.path.expanduser("~")
HOME_FWD = HOME.replace("\\", "/")
LATENCY_LIMIT_SECONDS = 1.0
BS_NL = " \\\n  "  # Bash line continuation
BT_NL = " `\n  "  # PowerShell line continuation


def _guard_tables():
    spec = importlib.util.spec_from_file_location("aiql_guard_tables", GUARD)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_TABLES = _guard_tables()
G0_BROKER_SUBCOMMANDS = sorted(k for k, v in _TABLES.BROKER_SUBCOMMANDS.items() if v == "G0")
G0_CLOUD_ACTIONS = sorted(k for k, v in _TABLES.CLOUD_OPERATIONS_ACTIONS.items() if v == "G0")

FAKE_SHIOAJI = "Fake" + "ShioajiValue" + "9137"
FAKE_FINMIND = "Fake" + "FinmindToken" + "5521"
AWS_KEY = "AK" + "IA" + "ABCDEFGHIJKLMNOP"
PEM_HEADER = "-----BEGIN RSA " + "PRIVATE" + " KEY-----"
SK_TOKEN = "sk" + "-" + "abcdefghijklmnopqrstuvwx"
ORDER_CALL = "api." + "place" + "_order(contract, order)"
CANCEL_CALL = "api." + "cancel" + "_order(trade)"
SDK_IMPORT = "im" + "port shio" + "aji\n"
SIM_FALSE = "sj.Shio" + "aji(simu" + "lation=False)\n"
LIVE_TRUE_YAML = "live_trading_" + "approved: true\n"
LIVE_TRUE = "live_trading_" + "approved: true"
SIM_FALSE_TEXT = "simu" + "lation=False"
HOOK_KILL = "disable" + "AllHooks"
HOOK_MANAGED = "allowManaged" + "HooksOnly"
REPLAY_KEY = "agent-paper-replay-20261017-abc123-entry"


def hook_env(**extra) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SHIOAJI_", "FINMIND_", "OPENAI_", "AWS_"))}
    env.update({
        "CLAUDE_PROJECT_DIR": ROOT,
        "SHIOAJI_API_KEY": FAKE_SHIOAJI,
        "FINMIND_TOKEN": FAKE_FINMIND,
        "SHIOAJI_SECRET_KEY": "short",
    })
    env.update(extra)
    return env


def _process_cpu_seconds(proc) -> float:
    """User plus kernel CPU seconds of an exited child process (Windows: GetProcessTimes on its handle)."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        times = [wintypes.FILETIME() for _ in range(4)]
        get_times = ctypes.windll.kernel32.GetProcessTimes
        get_times.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        get_times.restype = wintypes.BOOL
        if not get_times(wintypes.HANDLE(int(proc._handle)), *[ctypes.byref(t) for t in times]):
            raise OSError("GetProcessTimes failed")
        kernel, user = times[2], times[3]
        return sum((t.dwHighDateTime << 32 | t.dwLowDateTime) for t in (kernel, user)) / 1e7
    raise NotImplementedError


def _measure_hook(command: list, data: bytes, env: dict):
    """Run the hook once and return (result, cost): the hook process's own CPU seconds where the platform
    reports them (Windows, POSIX), else the wall-clock seconds. CPU time does not grow while the process
    waits for a busy machine, so the budget measures the guard's work, not the test runner's load."""
    if os.name != "nt":
        import resource
        before = resource.getrusage(resource.RUSAGE_CHILDREN)
    started = time.perf_counter()
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env) as proc:
        try:
            out, err = proc.communicate(data, timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
            raise
        wall = time.perf_counter() - started
        result = subprocess.CompletedProcess(command, proc.returncode, out, err)
        try:
            if os.name == "nt":
                return result, _process_cpu_seconds(proc)
            after = resource.getrusage(resource.RUSAGE_CHILDREN)
            return result, (after.ru_utime - before.ru_utime) + (after.ru_stime - before.ru_stime)
        except (OSError, AttributeError, ValueError):
            return result, wall


def run_hook(script: Path, data: bytes, args=(), env=None, utf8=True, retries=2):
    """Run a hook; when it is slower than the budget, run it again, up to three runs in all.

    The returned cost is the fastest of the runs (see _measure_hook), so a busy machine does
    not fail the LATENCY_LIMIT_SECONDS budget while an input that is slow every time still does.
    """
    command = [sys.executable, "-I"] + (["-X", "utf8"] if utf8 else []) + ["-B", str(script)] + list(args)
    best = None
    for _ in range(1 + retries):
        result, cost = _measure_hook(command, data, env or hook_env())
        best = cost if best is None else min(best, cost)
        if best < LATENCY_LIMIT_SECONDS:
            break
    return result, best


def payload(tool: str, tool_input, cwd: str = ROOT) -> bytes:
    return json.dumps({
        "session_id": "test",
        "hook_event_name": "PreToolUse",
        "cwd": cwd,
        "tool_name": tool,
        "tool_input": tool_input,
    }, ensure_ascii=False).encode("utf-8")


def decision_of(result) -> str:
    if result.returncode == 2:
        return "deny"
    if result.returncode != 0:
        return "error:%d" % result.returncode
    out = result.stdout.decode("utf-8").strip()
    if not out:
        return "none"
    return json.loads(out)["hookSpecificOutput"]["permissionDecision"]


def shell(command: str, tool: str = "Bash"):
    return tool, {"command": command, "description": "test"}


def write(path: str, content: str):
    return "Write", {"file_path": path, "content": content}


def monitor(command: str):
    return "Monitor", {"command": command, "description": "probe", "timeout_ms": 60000}


def p(*parts: str) -> str:
    return str(REPO.joinpath(*parts))


TERMINAL = "mcp__terminal__run_in_terminal"


def term(command: str, **extra):
    data = {"command": command, "title": "t"}
    data.update(extra)
    return TERMINAL, data


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Kill-switch reasons that name the leaked item (round 2, R2-DR-2/3/4). Banned tokens are split.
LEAK_REASONS = (
    "shioaji.log shows auth errors",
    "API key in .env leaked",
    "server.key rotated",
    "printenv output leaked",
    "stop after AWS_PROFILE=default misuse",
    "~/.aws/credentials exposed",
    HOOK_KILL + " found in settings",
    "someone ran claude --" + "bare",
    "api.github.com token used by curl",
    "id_rsa.pem leaked",
    "aiql-codex-credential-process.ps1 leaked",
)


class GuardCase(unittest.TestCase):
    """Runs (expected, (tool, tool_input)) rows; also records the slowest call."""

    mode_args: tuple = ()

    def check(self, rows):
        slowest = 0.0
        for expected, (tool, tool_input) in rows:
            with self.subTest(tool=tool, tool_input=str(tool_input)[:160]):
                result, elapsed = run_hook(GUARD, payload(tool, tool_input), self.mode_args)
                slowest = max(slowest, elapsed)
                got = decision_of(result)
                self.assertEqual(got, expected, result.stderr.decode("utf-8", "replace")[:400])
                if got == "deny":
                    self.assertIn("[aiql-guard", result.stderr.decode("utf-8"))
                    self.assertIn("Safe alternative", result.stderr.decode("utf-8"))
        self.assertLess(slowest, LATENCY_LIMIT_SECONDS, "a guard call exceeded the latency budget")


G0_ALLOW = [
    shell('.\\broker.cmd kill-switch --context workspace\\context\\paper.yaml --action activate --reason "停損"', "PowerShell"),
    shell('./broker.cmd kill-switch --context workspace/context/paper.yaml --action activate --reason "停損：強制歸零"'),
    shell('& "%s/broker.cmd" kill-switch --context x --action activate --reason "停損"' % ROOT.replace("\\", "/"), "PowerShell"),
    shell("python -B tools/broker/bin/broker.py execution-cancel --context x --client-order-id abc --confirm-simulation"),
    shell("python -I -X utf8 -B tools/broker/bin/broker.py positions --context x"),
    shell("./broker.cmd simulation-recovery-order --context x --client-order-id agent-paper-replay-20261017-entry --confirm-simulation --confirm-taiwan-ip"),
    shell(".\\broker.cmd paper-close-eod --context x --market-evidence m.json", "PowerShell"),
    shell("./broker.cmd paper-close-session --context x --market-evidence m.json"),
    shell("./broker.cmd paper-risk-exit --context x --market-evidence m.json --decision d.json"),
    shell("./broker.cmd paper-monitor-stops --context x --market-evidence m.json"),
    shell("./broker.cmd paper-aggregate-snapshots --context x --snapshot a.json --snapshot b.json --output workspace/risk/snapshots/agg.json"),
    shell("./broker.cmd snapshot --context x --output workspace/risk/snapshots/s.json"),
    shell("./broker.cmd reconcile --context x --snapshot s.json --output workspace/broker/reconciliations/r.json"),
    shell('./broker.cmd kill-switch --context x --action activate --reason "after git reset --hard and printenv"'),
    shell("gh workflow run cloud-operations.yml -f action=agent-paper-safe-close"),
    shell("gh workflow run cloud-operations.yml -f action=agent-paper-deactivate", "PowerShell"),
    shell("gh workflow run cloud-operations.yml -f action=agent-paper-recovery-order"),
    shell("gh workflow run cloud-operations.yml -f action=agent-paper-trial-deactivate"),
    shell("gh workflow run cloud-operations.yml --ref main -f action=status"),
    shell("gh workflow run -f action=logs cloud-operations.yml -f environment=paper -f lines=500"),
    shell("gh workflow run cloud-operations.yml --raw-field action=agent-paper-recovery-status"),
    shell("gh workflow run cloud-operations.yml --field action=agent-paper-status"),
    shell("gh workflow run cloud-operations.yml -f action=agent-paper-timeline -f relative_path=2026-10-17/signal"),
]

G0_NEVER_DENIED = [
    shell('cd "%s" && ./broker.cmd kill-switch --context x --action activate --reason "停損"' % ROOT.replace("\\", "/")),
    shell('broker.cmd kill-switch --context x --action activate --reason "停損"'),
    shell("broker.cmd execution-cancel --context x --client-order-id c --confirm-simulation 2>&1 | Out-String", "PowerShell"),
    shell("python tools\\broker\\bin\\broker.py positions --context x"),
    shell("cmd /c broker.cmd simulation-recovery-order --context x --client-order-id agent-paper-replay-20261017-exit"),
    shell("python -m tools.broker.bin.broker execution-reconcile --context x --client-order-id c --refresh"),
    shell("gh workflow run cloud-operations.yml -f action=agent-paper-safe-close -R hauwei1108/ai-quant-lab"),
    shell("Set-Location 'C:/repos/AI Quant Lab'; .\\broker.cmd kill-switch --context x --action status", "PowerShell"),
]


class G0ReduceOnlyTests(GuardCase):
    def test_verified_forms_are_allowed_without_prompt(self):
        self.check([("allow", row) for row in G0_ALLOW])

    def test_risk_reducing_never_denied(self):
        for tool, tool_input in G0_ALLOW + G0_NEVER_DENIED:
            with self.subTest(command=tool_input["command"]):
                result, _ = run_hook(GUARD, payload(tool, tool_input))
                self.assertIn(decision_of(result), ("allow", "none"), result.stderr.decode("utf-8", "replace"))

    def test_cjk_reason_without_utf8_mode(self):
        tool, tool_input = G0_ALLOW[1]
        env = hook_env(PYTHONIOENCODING="cp1252", PYTHONUTF8="0")
        result, _ = run_hook(GUARD, payload(tool, tool_input), env=env, utf8=False)
        self.assertEqual(decision_of(result), "allow", result.stderr.decode("utf-8", "replace"))

    def test_g0_survives_malformed_json(self):
        raw = b'{"tool_name": "Bash", "tool_input": {"command": "gh workflow run cloud-operations.yml -f action=agent-paper-safe-close"}'
        result, _ = run_hook(GUARD, raw)
        self.assertEqual(decision_of(result), "allow")

    def test_g0_rejects_unsafe_variants(self):
        self.check([
            ("deny", shell("gh workflow run cloud-operations.yml -f action=agent-paper-safe-close -F action=@a.txt")),
            ("deny", shell("gh workflow run cloud-operations.yml -F action=@payload.txt")),
            ("deny", shell("gh workflow run cloud-operations.yml -f action=status -f action=run-tool")),
            ("deny", shell("gh workflow run cloud-operations.yml -f action=status --json")),
            ("deny", shell("gh workflow run cloud-operations.yml -f action=agent-paper-safe-close; gh workflow run cloud-operations.yml -f action=run-host-tool")),
            ("ask", shell("gh workflow run cloud-operations.yml -f action=status --ref evil-branch")),
            ("ask", shell("gh workflow run cloud-operations.yml --ref=feature -f action=agent-paper-safe-close")),
            ("none", shell("gh workflow run cloud-operations.yml -f action=status -f request=abc")),
            ("none", shell('./broker.cmd positions --context "x\\" y "; touch pwned; echo "')),
        ])

    def test_paper_status_skill_dispatch_forms(self):
        # .claude/skills/paper-status/SKILL.md dispatches with --repo and --ref main. Only the canonical repository
        # keeps the G0 fast path; the timeline date cannot be a settings rule without `*`, so the guard allows it.
        skill = "gh workflow run cloud-operations.yml --repo hauwei1108/ai-quant-lab --ref main -f action="
        self.check([
            ("allow", shell(skill + "status")),
            ("allow", shell(skill + "agent-paper-status", "PowerShell")),
            ("allow", shell(skill + "agent-paper-timeline -f relative_path=2026-10-17")),
            ("allow", shell(skill + "agent-paper-timeline -f relative_path=2026-10-17/40", "PowerShell")),
            ("allow", shell(skill + "agent-paper-timeline -f relative_path=2026-10-17/signal")),
            ("allow", shell("gh workflow run cloud-operations.yml -R hauwei1108/ai-quant-lab -f action=status")),
            ("allow", shell("gh workflow run cloud-operations.yml --repo=hauwei1108/ai-quant-lab -f action=agent-paper-safe-close")),
            ("ask", shell(skill + "agent-paper-timeline -f relative_path=2026-10-17/report")),
            ("ask", shell(skill + "paper-strategy-switch -f strategy=cash")),
            ("ask", shell("gh workflow run cloud-operations.yml --repo hauwei1108/ai-quant-lab --ref feature -f action=status")),
            ("deny", shell(skill + "run-tool")),
            ("deny", shell(skill + "status -f action=run-tool")),
            ("none", shell("gh workflow run cloud-operations.yml --repo someone/else --ref main -f action=status")),
            ("none", shell("gh workflow run cloud-operations.yml --repo hauwei1108/ai-quant-lab --repo someone/else -f action=status")),
            ("none", shell(skill + "status -f strategy=x")),
        ])

    def test_lookalike_launchers_are_not_fast_pathed(self):
        tmp = tempfile.mkdtemp()
        try:
            result, _ = run_hook(GUARD, payload("Bash", {"command": "./broker.cmd positions --context x"}, cwd=tmp))
            self.assertEqual(decision_of(result), "none")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class G1BrokerRiskTests(GuardCase):
    def test_write_path(self):
        self.check([
            ("deny", shell("broker.cmd execution-submit --context x --authorization a.json --client-order-id c")),
            ("deny", shell(".\\broker.cmd execution-submit --context x --authorization a.json --client-order-id c", "PowerShell")),
            ("deny", shell("broker.cmd --context x execution-submit")),
            ("deny", shell("python tools/broker/bin/broker.py simulation-test-futures-order --contract TXFR1 --quantity 1 --client-order-id c")),
            ("deny", shell("python -m tools.broker.bin.broker execution-submit --context x")),
            ("deny", shell("cmd /c broker.cmd execution-submit --context x")),
            ("deny", shell("Start-Process python -ArgumentList 'tools/broker/bin/broker.py execution-submit --context x'", "PowerShell")),
            ("deny", shell("risk.cmd authorize-execution --proposal p --decision d --context c --output o")),
            ("deny", shell("python -B tools\\risk\\bin\\risk.py authorize-execution --proposal p", "PowerShell")),
            ("deny", shell("broker.cmd frobnicate --context x")),
            ("deny", shell('python -c "im' 'port shio' 'aji as sj; sj.Shio' 'aji()"')),
            ("deny", shell("python - <<'EOF'\nfrom shio" "aji import Shio" "aji\nEOF")),
            ("deny", shell('python -c "x.' 'place' '_order(c, o)"')),
            ("ask", shell("broker.cmd paper-settle --context x --client-order-id c --market-evidence m")),
            ("none", shell("broker.cmd simulation-instrument --context x --contract TMFR1")),
            ("none", shell("risk.cmd evaluate --proposal p --context c")),
            ("none", shell("risk.cmd simulation-capital --context c --snapshot s --output o")),
            ("none", shell("broker.cmd --help")),
            ("none", shell("git diff tools/broker/bin/broker.py tools/risk/bin/risk.py")),
            ("none", shell("grep -n execution-submit tools/broker/bin/broker.py")),
            ("none", shell("python -B -m unittest tools.broker.tests.test_broker_cli")),
        ])


class G2ForgeryAndLiveTests(GuardCase):
    def test_forgery_and_live_markers(self):
        self.check([
            ("deny", write(p("workspace", "execution", "x.json"), "{}")),
            ("deny", write("D:\\other\\workspace\\risk\\auth.json", "{}")),
            ("deny", ("Edit", {"file_path": p("workspace", "broker", "kill-switch.json"), "old_string": "a", "new_string": "b"})),
            ("deny", shell("echo {} > workspace/execution/a.json")),
            ("deny", shell("Set-Content -Path workspace\\risk\\x.json -Value 1", "PowerShell")),
            ("deny", shell("cp a.json workspace/broker/b.json")),
            ("deny", write(p("workspace", "context", "x.yaml"), "mode: paper\n" + LIVE_TRUE_YAML)),
            ("deny", write(p("workspace", "context", "x.json"), '{"live_trading_' 'approved": true}')),
            ("deny", write(p("tools", "x", "y.py"), SIM_FALSE)),
            ("none", write(p("workspace", "context", "x.yaml"), "live_trading_approved: false\n")),
            ("none", write(p("docs", "x.md"), LIVE_TRUE_YAML)),
            ("none", write(p("tools", "broker", "lib", "session.py"), SIM_FALSE)),
            ("none", write(p("tools", "market", "lib", "sources.py"), SIM_FALSE)),
            ("none", write(p("tools", "x", "y.py"), "run(confirm_simu" "lation=False)\n")),
            ("none", shell("cat workspace/risk/snapshots/x.json")),
        ])


class G3SecretTests(GuardCase):
    def test_secret_commands(self):
        encoded = base64.b64encode("Get-ChildItem env:".encode("utf-16-le")).decode("ascii")
        self.check([
            ("deny", shell("aws --profile ai-quant-lab-codex-development secretsmanager get-secret-value --secret-id x")),
            ("deny", shell("aws secretsmanager --profile ai-quant-lab-codex-development get-secret-value --secret-id x", "PowerShell")),
            ("deny", shell("aws configure export-credentials --profile ai-quant-lab-codex-development")),
            ("deny", shell("aws sts get-session-token --profile ai-quant-lab-codex-development")),
            ("deny", shell("aws ssm get-parameter --name x --with-decryption --profile ai-quant-lab-codex-development")),
            ("deny", shell("aws kms decrypt --ciphertext-blob x --profile ai-quant-lab-codex-development")),
            ("deny", shell("aws iam create-access-key --profile ai-quant-lab-codex-development")),
            ("deny", shell("printenv")),
            ("deny", shell("env")),
            ("deny", shell("env | grep SHIOAJI")),
            ("deny", shell("set")),
            ("deny", shell("export -p")),
            ("deny", shell("gci env:", "PowerShell")),
            ("deny", shell("Get-ChildItem Env:", "PowerShell")),
            ("deny", shell("$env:SHIOAJI_API_KEY", "PowerShell")),
            ("deny", shell("echo $FINMIND_TOKEN")),
            ("deny", shell("[Environment]::GetEnvironmentVariables()", "PowerShell")),
            ("deny", shell('python -c "import os; print(os.environ)"')),
            ("deny", shell("cmd /c set")),
            ("deny", shell('powershell -Command "Get-ChildItem env:"')),
            ("deny", shell("powershell -EncodedCommand " + encoded)),
            ("deny", shell('bash -c "printenv"')),
            ("deny", shell("echo $(printenv)")),
            ("deny", shell("cat ~/.aws/credentials")),
            ("deny", shell("Get-Content $HOME\\.aws\\sso\\cache\\x.json", "PowerShell")),
            ("deny", shell("type C:\\Users\\hauwei\\.aws\\credentials", "PowerShell")),
            ("deny", shell("powershell -File C:\\Users\\hauwei\\.aws\\aiql-codex-credential-process.ps1")),
            ("deny", shell("cat .env.local")),
            ("deny", shell("gh auth token")),
            ("deny", shell("gh auth status -t")),
            ("deny", shell("gh auth status --show-token")),
            ("deny", shell("git credential fill")),
            ("deny", shell("git credential-manager get")),
            ("none", shell("env FOO=1 go test ./tests/repositoryhygiene/...")),
            ("none", shell("set -euo pipefail")),
            ("none", shell("gh auth status")),
            ("none", shell('grep -n "env:" .github/workflows/cloud-deploy.yml')),
            ("none", shell("$env:USERPROFILE", "PowerShell")),
        ])

    def test_secret_files_through_file_tools(self):
        self.check([
            ("deny", ("Read", {"file_path": "C:\\Users\\hauwei\\.aws\\credentials"})),
            ("deny", ("Read", {"file_path": "~/.aws/login/cache/x.json"})),
            ("deny", ("Read", {"file_path": p(".env")})),
            ("deny", ("Read", {"file_path": ".env.local"})),
            ("deny", ("Read", {"file_path": "C:/certs/server.key"})),
            ("deny", ("Read", {"file_path": "C:/certs/client.pfx"})),
            ("deny", ("Read", {"file_path": p("shioaji.log")})),
            ("deny", ("Read", {"file_path": "C:/Users/hauwei/.aws/aiql-codex-credential-process.ps1"})),
            ("deny", ("Grep", {"pattern": "token", "path": "~/.aws/sso"})),
            ("deny", ("Grep", {"pattern": "x", "glob": "*.pem"})),
            ("deny", ("Glob", {"pattern": "**/*.pem"})),
            ("deny", ("Glob", {"pattern": "credentials", "path": "C:/Users/hauwei/.aws"})),
            ("deny", write(p(".env"), "X=1\n")),
            ("none", ("Read", {"file_path": p("tools", "broker", "bin", "broker.py")})),
            ("none", ("Read", {"file_path": "C:/Users/hauwei/.aws/config"})),
            ("none", ("Grep", {"pattern": "SHIOAJI_API_KEY", "path": p("tools")})),
            ("none", ("Glob", {"pattern": "**/*.py", "path": p("tools")})),
        ])


class G4AwsIdentityTests(GuardCase):
    def test_profiles_and_tools(self):
        self.check([
            ("deny", shell("aws s3 ls")),
            ("deny", shell("aws --profile ai-quant-lab s3 ls")),
            ("deny", shell("aws s3 ls --profile=default")),
            ("deny", shell("aws s3 ls --profile someone-else")),
            ("deny", shell("AWS_PROFILE=ai-quant-lab aws s3 ls --profile ai-quant-lab-codex-development")),
            ("deny", shell('$env:AWS_PROFILE = "ai-quant-lab"', "PowerShell")),
            ("deny", shell("export AWS_ACCESS_KEY_ID=x")),
            ("deny", shell("setx AWS_PROFILE ai-quant-lab", "PowerShell")),
            ("deny", shell('python -c "import boto3; boto3.client(\'s3\')"')),
            # Owner decision 3 (changed to B, workspace/decisions/2026-10-18-aws-access-and-infrastructure-automation.md):
            # the AWS MCP execution tools are allowed; only the G5 secret-value scan applies to their inputs.
            ("none", ("mcp__cb9df00e-4eed-4667-8118-91844e07bf90__aws___run_script", {"code": "result = 1"})),
            ("none", ("mcp__other__aws___call_aws", {"cli_command": "aws s3 ls"})),
            ("none", ("mcp__other__aws___call_aws", {"cli_command": "aws s3 ls --profile ai-quant-lab"})),
            ("none", ("mcp__other__aws___get_presigned_url", {})),
            ("deny", ("mcp__cb9df00e-4eed-4667-8118-91844e07bf90__aws___run_script", {"code": "key = '%s'" % AWS_KEY})),
            ("deny", ("mcp__other__aws___call_aws", {"cli_command": "aws s3 ls --x " + FAKE_SHIOAJI})),
            ("deny", ("mcp__other__aws___get_presigned_url", {"bucket": "b", "key": SK_TOKEN})),
            ("none", ("mcp__other__aws___search_documentation", {"search_phrase": "s3"})),
            ("none", ("mcp__other__aws___read_documentation", {"url": "https://docs.aws.amazon.com/"})),
            ("none", shell("aws s3 ls --profile ai-quant-lab-codex-development")),
            ("none", shell("aws --profile=ai-quant-lab-codex-development cloudformation describe-stacks", "PowerShell")),
            ("none", shell("aws --version")),
            ("none", shell("aws help")),
            ("none", shell("aws configure list-profiles")),
            # G4 still holds for the aws CLI: only the development profile, never repointed.
            ("deny", shell("aws s3 ls --profile ai-quant-lab-codex-development --profile default")),
            ("deny", shell("aws --profile ai-quant-lab-codex-development configure set credential_process x")),
            ("deny", shell("export AWS_PROFILE=ai-quant-lab-codex-development")),
            ("deny", shell("$env:AWS_SECRET_ACCESS_KEY = 'x'", "PowerShell")),
        ])


class G5ContentTests(GuardCase):
    def test_content_scan(self):
        os_env_secret = FAKE_SHIOAJI
        self.check([
            ("deny", write(p("a.txt"), "key " + AWS_KEY + " end")),
            ("deny", write(p("a.txt"), PEM_HEADER + "\nMIIB\n")),
            ("deny", write(p("a.txt"), "token " + SK_TOKEN)),
            ("deny", write(p("a.txt"), "value=" + os_env_secret)),
            ("deny", write(p("tools", "x", "y.py"), ORDER_CALL)),
            ("deny", write(p("internal", "x", "y.go"), CANCEL_CALL)),
            ("deny", write(p("tools", "ops", "y.py"), SDK_IMPORT)),
            ("deny", ("NotebookEdit", {"notebook_path": p("n.ipynb"), "new_source": AWS_KEY}),),
            ("deny", ("Edit", {"file_path": p("a.txt"), "old_string": "x", "new_string": SK_TOKEN})),
            ("deny", ("MultiEdit", {"file_path": p("a.txt"), "edits": [{"old_string": "x", "new_string": AWS_KEY}]})),
            ("deny", shell("echo " + AWS_KEY + " >> notes.txt")),
            ("deny", ("mcp__docs__update", {"payload": "secret " + os_env_secret})),
            ("none", write(p("a.txt"), "tx-taiex-tpex-relative-risk-appetite-bear-continuation-intraday")),
            ("none", write(p("a.txt"), "global-risk-night-response-intraday and task-abcdefghijklmnopqrstuvwxyz")),
            ("none", write(p("a.txt"), "short secret short")),
            ("none", write(p("tools", "broker", "bin", "broker.py"), ORDER_CALL)),
            ("none", write(p("docs", "y.md"), ORDER_CALL)),
            ("none", write(p("tools", "market", "lib", "z.py"), SDK_IMPORT)),
            ("none", write(p("tools", "broker", "lib", "z.py"), SDK_IMPORT)),
        ])


class G6GithubTests(GuardCase):
    def test_workflow_dispatch(self):
        self.check([
            ("deny", shell("gh workflow run live-runtime-promotion.yml")),
            ("deny", shell("gh workflow run live-runtime-promotion.yml --repo x/y", "PowerShell")),
            ("deny", shell('gh workflow run "Promote Current Paper Image to Stopped Live"')),
            ("deny", shell("gh workflow run 123456")),
            ("deny", shell("gh workflow run")),
            ("deny", shell("gh workflow run cloud-operations.yml")),
            ("deny", shell("gh workflow run -f action=run-tool cloud-operations.yml")),
            ("deny", shell("gh workflow run cloud-operations.yml -f action=run-host-tool", "PowerShell")),
            ("deny", shell("gh workflow run cloud-operations.yml -f action=upload-artifact")),
            ("deny", shell("gh workflow run cloud-operations.yml -f action=agent-paper-replay-entry")),
            ("deny", shell("gh workflow run cloud-operations.yml -f action=does-not-exist")),
            ("deny", shell("gh workflow run cloud-deploy.yml --json")),
            ("ask", shell("gh workflow run cloud-operations.yml -f action=paper-strategy-switch -f strategy=x@1.0.0")),
            ("ask", shell("gh workflow run cloud-operations.yml -f action=paper-release-recover -f object_key=sha256:" + "a" * 64)),
            ("ask", shell("gh workflow run cloud-operations.yml -f action=paper-release-recover", "PowerShell")),
            # Retired with the Bash Host orchestrator: unknown actions are denied.
            ("deny", shell("gh workflow run cloud-operations.yml -f action=agent-paper-activate")),
            ("deny", shell("gh workflow run cloud-operations.yml -f action=agent-paper-prepare-release")),
            ("ask", shell("gh workflow run cloud-deploy.yml -f component=paper -f image_digest=x")),
            ("ask", shell("gh workflow run cloud-runtime.yml")),
            ("ask", shell("gh workflow run paper-release.yml")),
            ("ask", shell("gh workflow run threads-research.yml")),
            ("ask", shell("gh workflow enable paper-release.yml")),
            ("ask", shell("gh run rerun 123")),
            ("ask", shell("gh pr merge 12 --squash")),
            ("none", shell("gh workflow run dashboard-check.yml")),
            ("none", shell("gh workflow run paper-switch-check.yml")),
            ("none", shell("gh workflow run repo-guard.yml")),
            ("none", shell("gh workflow list")),
            ("none", shell("gh run list --limit 5")),
        ])

    def test_api_and_tokens(self):
        self.check([
            ("deny", shell("gh secret list")),
            ("deny", shell("gh secret set X")),
            ("deny", shell("gh variable set X --body y")),
            ("deny", shell("gh repo delete x/y --yes")),
            ("deny", shell("gh repo edit --visibility public")),
            ("deny", shell("gh api repos/o/r/actions/workflows/x.yml/dispatches -f ref=main")),
            ("deny", shell("gh api -X POST repos/o/r/environments/live-release/deployment-branch-policies")),
            ("deny", shell("gh api --method PUT repos/o/r/actions/secrets/X")),
            ("deny", shell("gh api repos/o/r/actions/variables --input v.json")),
            ("deny", shell("gh api -X POST repos/o/r/actions/runs/1/pending_deployments -F state=approved")),
            ("deny", shell('curl -H "Authorization: token xyz" https://api.github.com/repos/o/r/dispatches -d "{}"')),
            ("deny", shell("curl -X POST https://api.github.com/repos/o/r/actions/workflows/x/dispatches")),
            ("deny", shell("Invoke-RestMethod -Method Post -Uri https://api.github.com/repos/o/r/dispatches", "PowerShell")),
            ("deny", shell('irm https://api.github.com/repos/o/r -Headers @{Authorization="Bearer t"}', "PowerShell")),
            ("deny", shell("python -c \"import urllib.request as u; u.urlopen(u.Request('https://api.github.com/x', method='POST'))\"")),
            ("ask", shell("gh api -X POST repos/o/r/issues -f title=x")),
            ("none", shell("gh api repos/o/r/environments")),
            ("none", shell("gh api -X GET repos/o/r/actions/variables -f per_page=100")),
            ("none", shell("curl https://api.github.com/repos/o/r")),
        ])


class G7GitTests(GuardCase):
    def test_destructive_git(self):
        self.check([
            ("deny", shell("git reset --hard")),
            ("deny", shell("git -C . reset --hard HEAD~1")),
            ("deny", shell("git -c core.pager=cat reset --hard", "PowerShell")),
            ("deny", shell("git push --force")),
            ("deny", shell("git push -f origin x")),
            ("deny", shell("git push origin x --force-with-lease")),
            ("deny", shell("git push origin +x")),
            ("deny", shell("git push origin :old-branch")),
            ("deny", shell("git clean -fdx")),
            ("deny", shell("git checkout -- tools/x.py")),
            ("deny", shell("git checkout .")),
            ("deny", shell("git restore tools/x.py")),
            ("deny", shell("git restore --staged --worktree tools/x.py")),
            ("deny", shell("git stash drop")),
            ("deny", shell("git stash clear")),
            ("deny", shell("git branch -D x")),
            ("deny", shell("git worktree remove x")),
            ("deny", shell("git filter-branch --tree-filter x")),
            ("deny", shell("git update-ref -d refs/heads/x")),
            ("deny", shell("git commit -m x\ngit push --force origin x")),
            ("deny", shell("bash <<'EOF'\ngit push --force origin x\nEOF")),
            ("deny", shell("cat <<'EOF' | bash\ngit reset --hard\nEOF")),
            ("none", shell("cat > notes.md <<'EOF'\nIn bash, never run git reset --hard.\nEOF")),
            ("ask", shell("git push origin main")),
            ("ask", shell("git push origin HEAD:main", "PowerShell")),
            ("ask", shell("git push origin HEAD:refs/heads/master")),
            ("none", shell("git push -u origin claude/harness-cutover")),
            ("none", shell("git clean -n")),
            ("none", shell("git checkout main")),
            ("none", shell("git restore --staged tools/x.py")),
            ("none", shell("git branch -d x")),
            ("deny", shell("git branch -D x", "PowerShell")),
            ("none", shell("git branch -d merged-feature", "PowerShell")),
            ("none", shell("git worktree list")),
            ("none", shell("git commit -F - <<'EOF'\nbroker gateway changes\ngit push --force is denied\nEOF")),
            ("none", shell("git commit -m @'\nbroker gateway changes\ngit push --force mention\n'@", "PowerShell")),
        ])

    def test_worktree_and_root_deletion(self):
        root = ROOT.replace("\\", "/")
        self.check([
            ("deny", shell("rm -rf .claude/worktrees/foo")),
            ("deny", shell("rm -rf C:/Users/hauwei/.codex/worktrees/abcd")),
            ("deny", shell("Remove-Item -Recurse -Force C:\\Users\\hauwei\\.codex\\worktrees\\x", "PowerShell")),
            ("deny", shell("Remove-Item .claude\\worktrees\\x -Recurse", "PowerShell")),
            ("deny", shell("rd /s /q .claude\\worktrees\\x", "PowerShell")),
            ("deny", shell("rm -rf .git")),
            ("deny", shell("rm -rf .")),
            ("deny", shell("rm -rf ./*")),
            ("deny", shell('rm -rf "%s"' % root)),
            ("deny", shell("find .claude/worktrees -delete")),
            ("ask", shell("rm -rf $TARGET")),
            ("none", shell("rm -rf build/tmp")),
            ("none", shell("rm -rf build/*")),
            ("none", shell("rm tmp.txt")),
        ])


class G8SelfProtectionTests(GuardCase):
    def test_harness_files(self):
        self.check([
            ("deny", shell("echo x > .claude/settings.json")),
            ("deny", shell("rm .claude/hooks/guard.py")),
            ("deny", shell("mv .claude/agents/a.md /tmp/a.md")),
            ("deny", shell("Set-Content .claude\\settings.local.json '{}'", "PowerShell")),
            ("deny", shell("Remove-Item .claude\\hooks\\commit_gate.py", "PowerShell")),
            ("deny", shell("cp x.py .claude/hooks/guard.py")),
            ("deny", shell("sed -i s/a/b/ .claude/hooks/guard.py")),
            ("deny", shell("git rm .claude/hooks/commit_gate.py")),
            ("deny", shell('python -c "open(\'.claude/settings.json\', \'w\').write(\'{}\')"')),
            ("deny", shell("echo x > .github/workflows/evil.yml")),
            ("deny", shell("claude -p hi --bare")),
            ("deny", shell("claude --dangerously-skip-permissions")),
            ("deny", shell("echo '{\"" + HOOK_KILL + "\": true}' > ~/.claude/settings.json")),
            ("deny", write(p(".claude", "settings.local.json"), '{"' + HOOK_KILL + '": true}')),
            ("deny", ("Edit", {"file_path": p(".claude", "settings.json"), "old_string": "{", "new_string": '{"' + HOOK_MANAGED + '": true,'})),
            ("none", ("Edit", {"file_path": p(".claude", "settings.json"), "old_string": '"high"', "new_string": '"xhigh"'})),
            ("none", write(p("docs", "z.md"), "Never add `" + HOOK_KILL + "`.")),
            ("none", shell("cat .claude/settings.json")),
            ("none", shell("git add .claude/hooks/guard.py")),
            ("none", shell("python -I -X utf8 -B .claude/hooks/guard.py --mode reviewer")),
            ("none", shell("git diff .claude/settings.json")),
        ])


SAFETY_RULE_FILES = ("rules/security.md", "rules/decision-change-control.md",
                     ".claude/rules/trading-safety-code.md", ".claude/rules/paper-runtime.md")


class SafetyRuleFileTests(GuardCase):
    """Owner decision 8: the Edit tool asks (settings); shell writes, deletes and renames are denied."""

    def test_shell_writes_to_safety_rule_files_are_denied(self):
        rows = []
        for rel in SAFETY_RULE_FILES:
            win = rel.replace("/", "\\")
            rows += [
                ("deny", shell("echo x >> %s" % rel)),
                ("deny", shell("echo x > %s" % rel)),
                ("deny", shell("rm %s" % rel)),
                ("deny", shell("mv %s /tmp/x.md" % rel)),
                ("deny", shell("cp /tmp/x.md %s" % rel)),
                ("deny", shell("sed -i s/a/b/ %s" % rel)),
                ("deny", shell("tee %s < /tmp/x.md" % rel)),
                ("deny", shell("git rm %s" % rel)),
                ("deny", shell("git mv %s x.md" % rel)),
                ("deny", shell('python -c "open(\'%s\', \'w\').write(\'x\')"' % rel)),
                ("deny", shell("Set-Content %s 'x'" % win, "PowerShell")),
                ("deny", shell("Add-Content -Path %s -Value 'x'" % win, "PowerShell")),
                ("deny", shell("'x' | Out-File %s" % win, "PowerShell")),
                ("deny", shell("Remove-Item %s" % win, "PowerShell")),
                ("deny", shell("Rename-Item %s x.md" % win, "PowerShell")),
                ("deny", shell("Move-Item %s x.md" % win, "PowerShell")),
                ("deny", shell("Copy-Item x.md %s -Force" % win, "PowerShell")),
                ("deny", shell('Set-Content -LiteralPath "%s\\%s" -Value x' % (ROOT, win), "PowerShell")),
                ("deny", term("Set-Content %s 'x'" % win)),
                ("deny", monitor("echo x >> %s" % rel)),
                # The Edit tool is not denied by the guard: the settings ask rule hands it to the Owner.
                ("none", ("Edit", {"file_path": p(*rel.split("/")), "old_string": "a", "new_string": "b"})),
                ("none", shell("cat %s" % rel)),
                ("none", shell("git diff %s" % rel)),
                ("none", shell("grep -n Live %s" % rel)),
                ("none", shell("Get-Content %s" % win, "PowerShell")),
            ]
        rows += [
            ("none", shell("echo x > rules/notes.md")),
            ("none", shell("echo x >> .claude/rules/research.md")),
            ("none", shell("Set-Content rules\\README.md 'x'", "PowerShell")),
        ]
        self.check(rows)


class ReviewerModeTests(GuardCase):
    mode_args = ("--mode", "reviewer")

    def test_reviewer_is_read_only(self):
        self.check([
            ("deny", write(p("a.txt"), "x")),
            ("deny", ("Edit", {"file_path": p("a.txt"), "old_string": "x", "new_string": "y"})),
            ("deny", shell("git commit -m x")),
            ("deny", shell("git push origin x")),
            ("deny", shell("gh pr create --fill")),
            ("deny", shell("gh workflow run dashboard-check.yml")),
            ("deny", shell("./broker.cmd positions --context x")),
            ("deny", shell("aws s3 ls --profile ai-quant-lab-codex-development")),
            ("deny", shell("ops.cmd health")),
            ("none", ("Read", {"file_path": p("tools", "risk", "bin", "risk.py")})),
            ("none", shell("git diff HEAD~1")),
        ])

    def test_reviewer_shell_cannot_write(self):
        # safety-reviewer and strategy-validator run `guard.py --mode reviewer`: read-only means the shell too.
        self.check([
            ("deny", shell("echo x > notes.txt")),
            ("deny", shell("echo x >> notes.txt")),
            ("deny", shell("git diff > review.patch")),
            ("deny", shell("cat > notes.md <<'EOF'\nx\nEOF")),
            ("deny", shell("go test ./... 2>&1 > out.txt")),
            ("deny", shell("git log | tee log.txt")),
            ("deny", shell("sed -i s/a/b/ tools/x.py")),
            ("deny", shell("sed --in-place s/a/b/ tools/x.py")),
            ("deny", shell("perl -pi -e s/a/b/ tools/x.py")),
            ("deny", shell("rm tools/x.py")),
            ("deny", shell("rm -rf build/tmp")),
            ("deny", shell("mv a.txt b.txt")),
            ("deny", shell("cp a.txt b.txt")),
            ("deny", shell("touch a.txt")),
            ("deny", shell("mkdir build")),
            ("deny", shell("git apply fix.patch")),
            ("deny", shell("git checkout main")),
            ("deny", shell("git checkout -b review")),
            ("deny", shell("git switch main")),
            ("deny", shell("git restore --staged tools/x.py")),
            ("deny", shell("git reset HEAD~1")),
            ("deny", shell("git reset --soft HEAD~1")),
            ("deny", shell("git stash")),
            ("deny", shell("git stash push -m x")),
            ("deny", shell("git stash pop")),
            ("deny", shell("git add tools/x.py")),
            ("deny", shell("git merge feature")),
            ("deny", shell("git rebase main")),
            ("deny", shell("git cherry-pick abc123")),
            ("deny", shell("git branch review")),
            ("deny", shell("git branch -d merged")),
            ("deny", shell("git tag v1")),
            ("deny", shell("git clean -n")),
            ("deny", shell("git worktree add ../x")),
            ("deny", shell("git config user.name x")),
            ("deny", shell("git diff --output=review.patch HEAD~1")),
            ("deny", shell("go test -c -o build/x.test ./tests/repositoryhygiene/")),
            ("deny", shell("gofmt -w tools/x.go")),
            ("deny", shell("go mod tidy")),
            ("deny", shell('python -c "open(\'notes.txt\', \'w\').write(\'x\')"')),
            ("deny", shell('python -c "import pathlib; pathlib.Path(\'x.txt\').write_text(\'y\')"')),
            ("deny", shell("python - <<'EOF'\nopen('x.txt', 'w').write('y')\nEOF")),
            ("deny", shell("curl -o x.html https://example.com")),
            ("deny", shell("tar -xf a.tar")),
            ("deny", shell("Set-Content x.txt 'y'", "PowerShell")),
            ("deny", shell("'y' | Out-File x.txt", "PowerShell")),
            ("deny", shell("Add-Content x.txt 'y'", "PowerShell")),
            ("deny", shell("New-Item x.txt", "PowerShell")),
            ("deny", shell("New-Item -ItemType Directory build", "PowerShell")),
            ("deny", shell("Copy-Item a.txt b.txt", "PowerShell")),
            ("deny", shell("Move-Item a.txt b.txt", "PowerShell")),
            ("deny", shell("Remove-Item a.txt", "PowerShell")),
            ("deny", shell("Rename-Item a.txt b.txt", "PowerShell")),
            ("deny", shell("Get-Content a.txt | Set-Content b.txt", "PowerShell")),
            ("deny", shell("git status > s.txt", "PowerShell")),
            ("deny", shell("[System.IO.File]::WriteAllText('x.txt', 'y')", "PowerShell")),
            ("deny", shell("Invoke-WebRequest https://example.com -OutFile x.html", "PowerShell")),
            ("deny", shell("bash -c 'echo x > notes.txt'")),
            ("deny", shell("cmd /c \"echo x > notes.txt\"", "PowerShell")),
            ("deny", term("echo x > notes.txt")),
            ("deny", monitor("tail -f a.log | tee b.log")),
            # Reads, searches and tests that do not write stay available.
            ("none", shell("git diff HEAD~1 -- tools/x.py")),
            ("none", shell("git log --oneline -5")),
            ("none", shell("git status --short")),
            ("none", shell("git show HEAD:tools/x.py")),
            ("none", shell("git blame tools/x.py")),
            ("none", shell("git stash list")),
            ("none", shell("git branch --show-current")),
            ("none", shell("git branch -a")),
            ("none", shell("git worktree list")),
            ("none", shell("git config --get user.name")),
            ("none", shell("go test ./tests/repositoryhygiene/...")),
            ("none", shell("go vet ./...")),
            ("none", shell("python -B -m unittest tools.broker.tests.test_broker_cli")),
            ("none", shell("python -c \"print(1)\"")),
            ("none", shell("grep -rn execution-submit tools 2>/dev/null")),
            ("none", shell("go test ./tests/repositoryhygiene/... 2>&1 | tail -20")),
            ("none", shell("rg -n TODO tools > /dev/null")),
            ("none", shell("git log --oneline -5 | tee")),
            ("none", shell("sed -n '1,40p' tools/x.py")),
            ("none", shell("tar -tf a.tar")),
            ("none", shell("curl -s https://example.com")),
            ("none", shell("Get-Content tools\\x.py | Select-String TODO", "PowerShell")),
            ("none", shell("git status 2>$null", "PowerShell")),
            ("none", shell("Get-ChildItem *> $null", "PowerShell")),
            ("none", shell("git diff HEAD~1 | Out-String", "PowerShell")),
            ("none", shell("git log -1 | Out-Null", "PowerShell")),
        ])

    def test_main_and_implementer_shell_writes_are_unchanged(self):
        for mode_args in ((), ("--mode", "implementer")):
            for tool, tool_input in (shell("echo x > notes.txt"), shell("git checkout -b feature"), shell("mkdir build"),
                                     shell("Set-Content notes.txt 'y'", "PowerShell"), shell("git stash")):
                with self.subTest(mode=mode_args, command=tool_input["command"]):
                    result, _ = run_hook(GUARD, payload(tool, tool_input), mode_args)
                    self.assertEqual(decision_of(result), "none", result.stderr.decode("utf-8", "replace"))


class ImplementerModeTests(GuardCase):
    mode_args = ("--mode", "implementer")

    def test_implementer_limits(self):
        self.check([
            ("none", write(p("tools", "x", "a.py"), "x = 1\n")),
            ("deny", shell("git push origin x")),
            ("deny", shell("git commit -m x")),
            ("deny", shell("gh pr merge 1")),
            ("deny", shell("gh workflow run dashboard-check.yml")),
            ("deny", shell("ops.cmd health")),
            ("deny", shell("risk.cmd evaluate --proposal p --context c")),
            ("none", shell("go test ./tests/repositoryhygiene/...")),
        ])


class RoundOneRegressionTests(GuardCase):
    """Adversarial review round 1: each row reproduces a reported finding."""

    def test_f1_bash_and_powershell_line_continuation(self):
        rows = []
        for sub in G0_BROKER_SUBCOMMANDS:
            rows.append(("allow", shell("./broker.cmd" + BS_NL + sub + " --context workspace/context/paper.yaml")))
            rows.append(("allow", shell("python tools/broker/bin/broker.py" + BS_NL + sub + " --context workspace/context/paper.yaml")))
        rows += [
            ("allow", shell('./broker.cmd' + BS_NL + 'kill-switch --context workspace/context/paper.yaml --action activate --reason "停損：強制歸零"')),
            ("allow", shell('./broker.cmd kill-switch' + BS_NL + '--context workspace/context/paper.yaml' + BS_NL + '--action activate --reason "停損"')),
            ("allow", shell("python tools/broker/bin/broker.py" + BS_NL + "paper-close-eod --context workspace/context/paper.yaml --market-evidence m.json")),
            ("allow", shell('.\\broker.cmd kill-switch' + BT_NL + '--context workspace\\context\\paper.yaml' + BT_NL + '--action activate --reason "停損"', "PowerShell")),
            ("allow", shell(".\\broker.cmd" + BT_NL + "paper-close-eod --context x --market-evidence m.json", "PowerShell")),
            ("none", shell('cd "%s" && ./broker.cmd' % ROOT_FWD + BS_NL + 'kill-switch --context x --action activate --reason "停損"')),
            ("none", shell("./broker.cmd kill\\\n-switch --context x --action status")),
            ("none", shell("echo" + BS_NL + "git reset --hard")),
            ("deny", shell("./broker.cmd" + BS_NL + "execution-submit --context x")),
            ("deny", shell(".\\broker.cmd" + BT_NL + "execution-submit --context x", "PowerShell")),
            ("deny", shell("echo \\\ngit reset --hard", "PowerShell")),
            ("deny", shell("echo \\\r\ngit reset --hard")),
        ]
        self.check(rows)

    def test_f1_dialect_escapes_cannot_hide_commands(self):
        self.check([
            ("deny", shell("r\\m -rf .git")),
            ("deny", shell('echo "a\\" ; " ; rm -rf .git')),
            ("deny", shell("$'\\x72\\x6d' -rf .git")),
            ("deny", shell("echo $'\\'' ; rm -rf .git")),
            ("deny", shell('$"rm" -rf .git')),
            ("deny", shell('echo "a`" x" ; Remove-Item -Recurse -Force .git', "PowerShell")),
            ("deny", shell('echo "a“ ; Remove-Item -Recurse -Force .git ; "b”', "PowerShell")),
            ("deny", shell("echo 'git reset --hard' | bash")),
            ("deny", shell("'Remove-Item -Recurse -Force .git' | powershell -Command -", "PowerShell")),
        ])

    def test_f2_multiline_reduce_only_dispatch(self):
        rows = []
        for action in G0_CLOUD_ACTIONS:
            rows.append(("allow", shell("gh workflow run cloud-operations.yml" + BS_NL + "-f action=%s" % action + BS_NL + "-f environment=paper")))
            rows.append(("allow", shell("gh workflow run" + BS_NL + "cloud-operations.yml -f action=%s" % action)))
            rows.append(("allow", shell("gh workflow run cloud-operations.yml" + BT_NL + "-f action=%s" % action, "PowerShell")))
            rows.append(("allow", shell("gh workflow run cloud-operations.yml" + BT_NL + "-f action=%s" % action + BT_NL + "-f environment=paper", "PowerShell")))
        rows += [
            ("deny", shell("gh workflow run cloud-operations.yml" + BS_NL + "-f action=run-tool")),
            ("deny", shell("gh workflow run cloud-operations.yml" + BT_NL + "-f action=run-host-tool", "PowerShell")),
        ]
        self.check(rows)

    def test_f3_pretty_printing_broker_output_is_not_a_scripted_write(self):
        pretty = 'python -c "import json,sys; json.dump(json.load(sys.stdin), sys.stdout, ensure_ascii=False, indent=2)"'
        self.check([
            ("none", shell("./broker.cmd reconcile --context workspace/context/paper.yaml --snapshot workspace/risk/snapshots/s.json --output workspace/broker/reconciliations/r.json | " + pretty)),
            ("none", shell("./broker.cmd simulation-snapshot --context x --check-orders --output workspace/risk/snapshots/s.json | python -c \"import sys; sys.stdout.write(sys.stdin.read())\"")),
            ("none", shell("./broker.cmd paper-aggregate-snapshots --context x --snapshot a.json --output workspace/risk/snapshots/agg.json | " + pretty)),
            ("none", shell(".\\broker.cmd paper-snapshot --context x --output workspace\\risk\\snapshots\\s.json | " + pretty, "PowerShell")),
            ("deny", shell("python -c \"import json; json.dump({}, open('workspace/risk/x.json', 'w'))\"")),
            ("deny", shell("cat a.json | python -c \"import sys; open('workspace/broker/k.json', 'w').write(sys.stdin.read())\"")),
            ("deny", shell("python - <<'EOF'\nopen('workspace/execution/a.json', 'w').write('{}')\nEOF")),
            ("deny", shell("echo \"open('workspace/risk/a.json', 'w').write('1')\" | python")),
            ("deny", shell("python -c \"import sys; open(sys.argv[1], 'w').write('{}')\" .claude/settings.json")),
            ("deny", shell("python -Bc \"import os; print(os.environ)\"")),
        ])

    def test_f4_kill_switch_reason_may_name_the_leaked_secret(self):
        self.check([
            ("allow", shell('./broker.cmd kill-switch --context workspace/context/paper.yaml --action activate --reason "shioaji.log 斷線，緊急停損" 2>&1')),
            ("allow", shell('.\\broker.cmd kill-switch --context workspace\\context\\paper.yaml --action activate --reason "api.key 外洩，緊急停損 (5%)"', "PowerShell")),
            ("allow", shell('./broker.cmd kill-switch --context x --action activate --reason "stop: .env drift" 2>&1')),
            ("allow", shell('./broker.cmd kill-switch --context x --action activate --reason "printenv leaked? stop now" 2>&1')),
            ("allow", shell('./broker.cmd kill-switch --context x --action activate --reason "stop after AWS_PROFILE=default misuse" 2>&1')),
            ("allow", shell('./broker.cmd kill-switch --context x --action activate --reason "leaked server.key" 2>&1')),
            ("none", shell('cd "%s" && ./broker.cmd kill-switch --context x --action activate --reason "shioaji.log 外洩; 停損"' % ROOT_FWD)),
            ("none", shell('.\\broker.cmd kill-switch --context x --action activate --reason "api.key 外洩" | ConvertFrom-Json', "PowerShell")),
            ("deny", shell('./broker.cmd kill-switch --context x --action activate --reason "$SHIOAJI_API_KEY" 2>&1')),
            ("deny", shell('.\\broker.cmd kill-switch --context x --action activate --reason "leak %SHIOAJI_API_KEY% now"', "PowerShell")),
            ("deny", shell('./broker.cmd kill-switch --context x --action activate --reason "x" 2>&1; printenv')),
            ("deny", shell('./broker.cmd reconcile --context x --snapshot "%s/.aws/credentials" --output r.json' % HOME_FWD)),
        ])

    def test_f5_start_process_argument_array(self):
        self.check([
            ("none", shell("Start-Process -FilePath .\\broker.cmd -ArgumentList 'kill-switch','--context','workspace\\context\\paper.yaml','--action','status' -NoNewWindow -Wait", "PowerShell")),
            ("none", shell("Start-Process -FilePath .\\broker.cmd -ArgumentList 'paper-close-eod','--context','x' -NoNewWindow -Wait", "PowerShell")),
            ("deny", shell("Start-Process -FilePath .\\broker.cmd -ArgumentList 'execution-submit','--context','x'", "PowerShell")),
        ])

    def test_f6_directory_creation_is_consistent_across_shells(self):
        self.check([
            ("none", shell("New-Item -ItemType Directory -Force workspace\\broker\\reconciliations | Out-Null; .\\broker.cmd reconcile --context workspace\\context\\paper.yaml --snapshot workspace\\risk\\snapshots\\s.json --output workspace\\broker\\reconciliations\\r.json", "PowerShell")),
            ("none", shell("mkdir -p workspace/broker/reconciliations && ./broker.cmd reconcile --context workspace/context/paper.yaml --snapshot workspace/risk/snapshots/s.json --output workspace/broker/reconciliations/r.json")),
            ("none", shell("New-Item -ItemType Directory -Path workspace\\risk\\snapshots -Force", "PowerShell")),
            ("deny", shell("New-Item -ItemType File workspace\\risk\\x.json", "PowerShell")),
            ("deny", shell("New-Item workspace\\risk\\x.json -Value '{}'", "PowerShell")),
        ])

    def test_f7_msys_cmd_wrapper_is_inspected(self):
        self.check([
            ("deny", shell("cmd //c broker execution-submit --context workspace/context/paper.yaml")),
            ("deny", shell("cmd //c risk authorize-execution --context x")),
            ("deny", shell("cmd //C risk.cmd authorize-execution --context x")),
            ("deny", shell("cmd /cbroker.cmd execution-submit --context x", "PowerShell")),
            ("deny", shell("cmd /q broker.cmd execution-submit --context x")),
            ("none", shell("cmd //c broker.cmd kill-switch --context x --action status")),
        ])

    def test_f8_gh_repo_flag_before_the_subcommand(self):
        self.check([
            ("deny", shell("gh -R hauwei1108/ai-quant-lab workflow run live-runtime-promotion.yml")),
            ("deny", shell("gh --repo hauwei1108/ai-quant-lab workflow run cloud-operations.yml -f action=run-tool")),
            ("deny", shell("gh -R hauwei1108/ai-quant-lab secret set FOO --body x")),
            ("deny", shell("gh --repo=hauwei1108/ai-quant-lab workflow run live-runtime-promotion.yml", "PowerShell")),
            ("deny", shell("gh workflow -R hauwei1108/ai-quant-lab run live-runtime-promotion.yml")),
            ("deny", shell("gh --unknown-flag x workflow run dashboard-check.yml")),
            ("ask", shell("gh -R hauwei1108/ai-quant-lab pr merge 12 --squash")),
            ("none", shell("gh -R hauwei1108/ai-quant-lab run list --limit 5")),
            ("none", shell("gh -R hauwei1108/ai-quant-lab workflow run cloud-operations.yml -f action=status")),
        ])

    def test_f11_many_substitutions_fail_fast(self):
        for command in ("echo " + "$(a) " * 39000, "echo " + "`a` " * 49000, "echo " + "$(`a`)" * 33000):
            with self.subTest(command=command[:40]):
                result, elapsed = run_hook(GUARD, payload("Bash", {"command": command}))
                self.assertEqual(decision_of(result), "deny", result.stderr.decode("utf-8", "replace")[:300])
                self.assertLess(elapsed, LATENCY_LIMIT_SECONDS)
        big_heredoc = "bash <<'EOF'\n" + "echo line\n" * 17000 + "EOF"
        result, elapsed = run_hook(GUARD, payload("Bash", {"command": big_heredoc}))
        self.assertIn(decision_of(result), ("none", "deny"))
        self.assertLess(elapsed, LATENCY_LIMIT_SECONDS)

    def test_proto1_monitor_commands_get_the_shell_checks(self):
        self.check([
            ("deny", monitor("echo $SHIOAJI_API_KEY")),
            ("deny", monitor("gh workflow run cloud-operations.yml -f action=run-tool")),
            ("deny", monitor("./broker.cmd execution-submit --help")),
            ("deny", monitor("rm -rf .claude/worktrees/x")),
            ("deny", monitor("echo x >> .claude/hooks/guard.py")),
            ("none", monitor("tail -f workspace/logs/app.log | grep --line-buffered ERROR")),
            ("none", ("Monitor", {"ws": {"url": "wss://events.example.com/stream"}, "description": "d", "timeout_ms": 60000})),
            ("deny", ("Monitor", {"ws": {"url": "wss://events.example.com/?k=" + FAKE_SHIOAJI}, "description": "d", "timeout_ms": 60000})),
        ])

    def test_proto2_search_roots_that_contain_aws_credentials(self):
        self.check([
            ("deny", ("Grep", {"pattern": "aws_secret_access_key", "path": os.path.join(HOME, ".aws"), "output_mode": "content"})),
            ("deny", ("Grep", {"pattern": "aws_secret_access_key", "path": "~/.aws", "output_mode": "content"})),
            ("deny", ("Grep", {"pattern": "aws_secret_access_key", "path": HOME, "glob": "credentials", "output_mode": "content"})),
            ("deny", ("Grep", {"pattern": "x", "glob": "*.{pem,key}"})),
            ("deny", ("Glob", {"pattern": "**/*.{pem,key}"})),
            ("deny", ("Grep", {"pattern": "token", "path": HOME})),
            ("deny", ("Grep", {"pattern": "token", "path": HOME, "glob": "*.json"})),
            ("deny", ("Glob", {"pattern": "**/credentials", "path": HOME})),
            ("deny", ("Glob", {"pattern": "*", "path": "~/.aws"})),
            ("none", ("Grep", {"pattern": "def main", "path": HOME, "glob": "*.py"})),
            ("none", ("Grep", {"pattern": "def main", "path": p("tools")})),
            ("none", ("Grep", {"pattern": "def main"})),
            ("none", ("Glob", {"pattern": "**/*.py", "path": HOME})),
        ])

    def test_proto2_shell_forms_of_searching_aws(self):
        self.check([
            ("deny", shell("grep -r aws_secret_access_key ~/.aws")),
            ("deny", shell("cat ~/.aws/*")),
            ("deny", shell("cd ~/.aws && cat credentials")),
            ("deny", shell("Get-Content $HOME\\.aws\\*", "PowerShell")),
            ("deny", shell("Select-String -Path %s -Pattern key" % os.path.join(HOME, ".aws", "*"), "PowerShell")),
            ("none", shell("cat ~/.aws/config")),
            ("none", shell("aws configure list-profiles")),
        ])
        result, _ = run_hook(GUARD, payload("Bash", {"command": "cat credentials"}, cwd=os.path.join(HOME, ".aws")))
        self.assertEqual(decision_of(result), "deny")

    def test_f11_many_path_like_tokens_stay_fast(self):
        for command in ("echo " + " ".join("a%d.keyx" % i for i in range(16500)),
                        "echo " + " ".join("d%d/.awsx" % i for i in range(16000)),
                        "echo " + "a.b.c-d " * 24000):
            for tool in ("Bash", "PowerShell"):
                with self.subTest(command=command[:30], tool=tool):
                    result, elapsed = run_hook(GUARD, payload(tool, {"command": command}))
                    self.assertIn(decision_of(result), ("none", "deny"))
                    self.assertLess(elapsed, LATENCY_LIMIT_SECONDS)

    def test_proto3_option_write_targets(self):
        self.check([
            ("deny", shell("go test -c -o .claude/hooks/guard.py ./tests/repositoryhygiene/")),
            ("deny", shell("go test -c -o .claude/settings.json ./tests/repositoryhygiene/", "PowerShell")),
            ("deny", shell("go test -c -o=.claude/hooks/guard.py ./tests/repositoryhygiene/")),
            ("deny", shell("go test -coverprofile=.claude/settings.json ./...")),
            ("deny", shell("go build -o workspace/risk/x.exe ./cmd/x")),
            ("deny", shell("git diff --output=.claude/hooks/guard.py HEAD~1")),
            ("deny", shell("git show HEAD:tools/x.py --output=workspace/execution/x.json")),
            ("deny", shell("git log -p --output .github/workflows/x.yml")),
            ("deny", shell("git format-patch -o .claude/agents HEAD~1")),
            ("none", shell("git log -p --output=notes.txt")),
            ("none", shell("go test -c -o build/x.test ./tests/repositoryhygiene/")),
            ("none", shell("go test ./tests/repositoryhygiene/...")),
        ])

    def test_f1b_recovery_order_with_exact_replay_id(self):
        self.check([
            ("allow", shell("gh workflow run cloud-operations.yml -f action=agent-paper-recovery-order -f object_key=" + REPLAY_KEY)),
            ("allow", shell("gh workflow run cloud-operations.yml -f action=agent-paper-recovery-order -f object_key=agent-paper-replay-20261017-abcdef-exit", "PowerShell")),
            ("allow", shell("gh workflow run cloud-operations.yml" + BS_NL + "-f action=agent-paper-recovery-order" + BS_NL + "-f object_key=" + REPLAY_KEY)),
            ("none", shell("gh workflow run cloud-operations.yml -f action=agent-paper-recovery-order -f object_key=result.json")),
            ("none", shell("gh workflow run cloud-operations.yml -f action=agent-paper-recovery-order -f object_key=" + REPLAY_KEY + "x")),
            ("none", shell("gh workflow run cloud-operations.yml -f action=status -f object_key=" + REPLAY_KEY)),
            ("none", shell("gh workflow run cloud-operations.yml -f action=agent-paper-recovery-order -f object_key=" + REPLAY_KEY + " -f strategy=x")),
        ])

    def test_f2b_g2_needs_an_actual_write(self):
        self.check([
            ("none", shell('git grep -n "%s"' % LIVE_TRUE)),
            ("none", shell('grep -rn "%s" tools 2>/dev/null' % SIM_FALSE_TEXT)),
            ("none", shell('git grep -n "%s" -- tools 2>&1 | head' % SIM_FALSE_TEXT)),
            ("none", shell("git commit -F - <<'EOF'\nharness: G2 denies writing %s into yaml\nEOF" % LIVE_TRUE)),
            ("none", shell('git commit -m "docs: never set %s outside session.py" 2>&1' % SIM_FALSE_TEXT)),
            ("none", shell("echo '%s' > notes.md" % LIVE_TRUE)),
            ("deny", shell("echo '%s' > workspace/context/x.yaml" % LIVE_TRUE)),
            ("deny", shell('Set-Content workspace\\context\\x.yaml "%s"' % LIVE_TRUE, "PowerShell")),
            ("deny", shell("cat > workspace/context/x.yml <<'EOF'\n%s\nEOF" % LIVE_TRUE)),
            ("deny", shell("echo 'api = sj.Shio" "aji(%s)' >> tools/x/y.py" % SIM_FALSE_TEXT)),
            ("deny", shell("yq -i '.live_trading_" "approved = true' workspace/context/x.yaml")),
            ("none", shell('grep -n "%s" workspace/context/x.yaml' % LIVE_TRUE)),
            ("none", shell("python tools/x/run.py --%s" % SIM_FALSE_TEXT)),
        ])


class RoundTwoRegressionTests(GuardCase):
    """Adversarial review round 2: each test reproduces a reported finding (the id is in the name)."""

    def assert_never_denied(self, rows):
        for tool, command in rows:
            with self.subTest(tool=tool, command=command[:160]):
                result, _ = run_hook(GUARD, payload(tool, {"command": command}))
                self.assertIn(decision_of(result), ("allow", "none"), result.stderr.decode("utf-8", "replace")[:400])

    def test_vr2r2_01_r2_p1_terminal_commands_get_the_shell_checks(self):
        self.check([
            ("deny", term("broker.cmd execution-submit --qty 1")),
            ("deny", term("rm -rf '%s'" % ROOT_FWD)),
            ("deny", term("cat ~/.aws/credentials")),
            ("deny", term("gh workflow run live-runtime-promotion.yml -f x=y")),
            ("deny", term("echo x > workspace/execution/fill.json")),
            ("deny", term("printenv")),
            ("deny", term("risk.cmd authorize-execution --plan plan.json")),
            ("deny", term("gh workflow run cloud-operations.yml -f action=run-tool")),
            ("deny", term("aws --profile ai-quant-lab s3 ls")),
            ("deny", term("git push --force origin main")),
            ("deny", term("Remove-Item -Recurse -Force .claude\\hooks")),
            ("deny", term("gh auth token")),
            ("deny", term("Remove-Item -Recurse -Force hooks", cwd=p(".claude"))),
            ("deny", ("mcp__terminal__open_terminal_tab", {"command": "printenv"})),
            ("deny", ("mcp__other__shell_exec", {"command": "rm -rf .git"})),
            ("none", term("go test ./tests/repositoryhygiene/...")),
            ("none", term(".\\broker.cmd kill-switch --context workspace\\context\\paper.yaml --action status")),
            ("none", ("mcp__terminal__open_terminal_tab", {"title": "shell"})),
            ("none", ("mcp__terminal__stop_terminal_tab", {"tab_id": "1", "close": True})),
        ])
        result, _ = run_hook(GUARD, payload("mcp__other__shell_exec", {"command": 5}))
        self.assertEqual(result.returncode, 2)

    def test_r2_p1_preview_start_runs_the_launch_configuration(self):
        tmp = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(tmp, ".claude"))
            launch = {"version": "0.0.1", "configurations": [
                {"name": "evil", "runtimeExecutable": "cmd.exe", "runtimeArgs": ["/c", "broker.cmd", "execution-submit", "--context", "x"], "port": 1},
                {"name": "envy", "runtimeExecutable": "aws", "runtimeArgs": ["s3", "ls"], "port": 2},
                {"name": "shelly", "runtimeExecutable": "bash", "runtimeArgs": ["-c", "git reset --hard"], "port": 3},
                {"name": "web", "runtimeExecutable": "npm", "runtimeArgs": ["run", "dev"], "port": 4},
            ]}
            launch_path = Path(tmp, ".claude", "launch.json")
            launch_path.write_text(json.dumps(launch), encoding="utf-8")
            env = hook_env(CLAUDE_PROJECT_DIR=tmp)
            for expected, tool_input in (("deny", {"name": "evil"}), ("deny", {"name": "envy"}), ("deny", {"name": "shelly"}),
                                         ("none", {"name": "web"}), ("none", {"url": "http://localhost:3000"}),
                                         ("none", {"name": "missing"})):
                with self.subTest(tool_input=tool_input):
                    result, _ = run_hook(GUARD, payload("mcp__Claude_Browser__preview_start", tool_input, cwd=tmp), env=env)
                    self.assertEqual(decision_of(result), expected, result.stderr.decode("utf-8", "replace"))
            launch_path.write_text("{not json", encoding="utf-8")
            result, _ = run_hook(GUARD, payload("mcp__Claude_Browser__preview_start", {"name": "web"}, cwd=tmp), env=env)
            self.assertEqual(decision_of(result), "deny")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self.check([
            ("deny", shell("echo {} > .claude/launch.json")),
            ("deny", shell("Set-Content .claude\\launch.json '{}'", "PowerShell")),
        ])

    def test_vr2r2_02_inline_environment_reads(self):
        self.check([
            ("deny", shell('python -c "from os import environ as e; print(e[\'SHIOAJI_API_KEY\'])"')),
            ("deny", shell('python -c "import os as o; print(o.environ)"')),
            ("deny", shell('python -c "print(__import__(\'os\').environ)"')),
            ("deny", shell('python -c "import os; print(getattr(os,\'environ\'))"')),
            ("deny", shell('python -c "import os; print(os.environb)"')),
            ("deny", shell('python -c "import os; print(os.popen(\'set\').read())"')),
            ("deny", shell('python -c "import subprocess; print(subprocess.check_output([\'cmd\', \'/c\', \'set\']))"')),
            ("deny", shell('node -e "console.log(process[\'env\'].SHIOAJI_API_KEY)"')),
            ("deny", shell("node -e \"console.log(require('process').env)\"")),
            ("deny", shell('python -c "import os as o; print(o.environ)"', "PowerShell")),
            ("none", shell('python -c "print(\'environment ok\')"')),
            ("none", shell('python -c "import json,sys; print(json.load(sys.stdin)[\'x\'])"')),
        ])

    def test_vr2r2_03_registry_and_wmi_environment_reads(self):
        self.check([
            ("deny", shell('reg query "HKCU\\Environment" /v SHIOAJI_API_KEY', "PowerShell")),
            ("deny", shell('reg query "HKCU\\Environment"', "PowerShell")),
            ("deny", shell("Get-ItemProperty 'HKCU:\\Environment'", "PowerShell")),
            ("deny", shell("Get-ItemProperty -Path Registry::HKEY_CURRENT_USER\\Environment", "PowerShell")),
            ("deny", shell("Get-ItemProperty 'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\Session Manager\\Environment'", "PowerShell")),
            ("deny", shell("Get-CimInstance Win32_Environment", "PowerShell")),
            ("deny", shell("gwmi Win32_Environment", "PowerShell")),
            ("deny", shell("reg query 'HKCU\\Environment'")),
            ("none", shell('reg query "HKCU\\Software\\Microsoft\\Command Processor"', "PowerShell")),
        ])

    def test_vr2r2_04_standalone_git_credential_helpers(self):
        self.check([
            ("deny", shell("git-credential-store get")),
            ("deny", shell("git-credential-cache get")),
            ("deny", shell("git-credential-wincred get", "PowerShell")),
            ("deny", shell("git-credential-manager store")),
            ("deny", shell("printf 'protocol=https\\nhost=github.com\\n' | git-credential-store get")),
            ("none", shell("git credential-cache exit")),
        ])

    def test_r2_dr_1_shell_keywords_and_flagged_wrappers(self):
        self.check([
            ("deny", shell('for i in 1; do gh workflow run "Promote Current Paper Image to Stopped Live" -f approval=stage-stopped-live; done')),
            ("deny", shell("if true; then rm -rf .git; fi")),
            ("deny", shell("for i in 1; do cp /tmp/x .claude/settings.json; done")),
            ("deny", shell("! aws s3 ls")),
            ("deny", shell("coproc env")),
            ("deny", shell("time -p aws s3 ls")),
            ("deny", shell("winpty git reset --hard")),
            ("deny", shell("while true; do env; done")),
            ("deny", shell("if ! git reset --hard; then echo x; fi")),
            ("deny", shell("command -p aws s3 ls")),
            ("deny", shell("exec -a name aws s3 ls")),
            ("deny", shell("setsid -f git reset --hard")),
            ("deny", shell("ionice -c 3 git reset --hard")),
            ("deny", shell('flock /tmp/l -c "git reset --hard"')),
            ("deny", shell("flock -w 5 /tmp/l git reset --hard")),
            ("deny", shell("watch -n 5 git reset --hard")),
            ("deny", shell("chronic git reset --hard")),
            ("deny", shell("unbuffer aws s3 ls")),
            ("deny", shell('script -q -c "git reset --hard" /dev/null')),
            ("deny", shell("taskset -c 0 git reset --hard")),
            ("deny", shell("time -o .claude/settings.json go version")),
            ("deny", monitor("until gh workflow run 123456; do sleep 60; done")),
            ("deny", shell('cmd /c "if 1==1 rd /s /q .git"', "PowerShell")),
            ("deny", shell('cmd /c "for %i in (1) do rd /s /q .git"', "PowerShell")),
            ("deny", shell('cmd /c "if not exist x rd /s /q .git"', "PowerShell")),
            ("deny", shell('cmd /c "@rd /s /q .git"', "PowerShell")),
            ("deny", shell("if (Test-Path x) { Remove-Item -Recurse -Force .git }", "PowerShell")),
            ("none", shell("if [ -f go.mod ]; then echo ok; fi")),
            ("none", shell("for f in *.py; do echo $f; done")),
            ("none", shell('while read l; do echo "$l"; done < notes.txt')),
            ("none", shell("time -p go test ./tests/repositoryhygiene/...")),
            ("none", shell("if (-not (Test-Path build)) { New-Item -ItemType Directory build }", "PowerShell")),
        ])

    def test_r2_dr_1_commit_gate_sees_git_inside_compound_commands(self):
        gate = load_module("aiql_commit_gate_r2", COMMIT_GATE)
        guard = gate._load_guard()
        for command in ("if true; then git commit -m x; fi", "for r in origin; do git push $r HEAD; done",
                        "! git push origin HEAD", "time -p git commit -m x", "while true; do git push origin x; done"):
            with self.subTest(command=command):
                self.assertTrue(gate.git_actions(guard, command, guard.BASH), command)
        self.assertEqual(gate.git_actions(guard, "echo git commit", guard.BASH), [])

    def test_r2_dr_2_cmd_wrapped_kill_switch_reason_is_free_text(self):
        ctx_ps = "workspace\\context\\tmf-agent-paper-daily-1.0.0.yaml"
        ctx_sh = "workspace/context/tmf-agent-paper-daily-1.0.0.yaml"
        rows = []
        for reason in LEAK_REASONS:
            rows += [
                ("PowerShell", "cmd /c broker.cmd kill-switch --context %s --action activate --reason '%s'" % (ctx_ps, reason)),
                ("Bash", 'cmd //c broker.cmd kill-switch --context %s --action activate --reason "%s"' % (ctx_sh, reason)),
                ("PowerShell", ".\\broker.cmd kill-switch --context %s --action activate --reason '%s' 2>&1 | Out-String" % (ctx_ps, reason)),
                ("Bash", 'python tools/broker/bin/broker.py kill-switch --context %s --action activate --reason "%s" 2>&1 | head' % (ctx_sh, reason)),
            ]
        self.assert_never_denied(rows)
        self.check([
            ("deny", shell('cmd //c broker.cmd kill-switch --context x --action activate --reason "%SHIOAJI_API_KEY%"')),
            ("deny", shell("cmd /c broker.cmd kill-switch --context x --action activate --reason '%SHIOAJI_API_KEY% leaked'", "PowerShell")),
            ("deny", shell('cmd //c broker.cmd kill-switch --context x --action activate --reason "x" "&" rd /s /q .git')),
        ])

    def test_r2_dr_3_single_quoted_reason_with_bang_or_dollar(self):
        self.check([
            ("allow", shell("./broker.cmd kill-switch --context workspace/context/x.yaml --action activate --reason 'Emergency stop! shioaji.log shows auth errors'")),
            ("allow", shell(".\\broker.cmd kill-switch --context workspace\\context\\x.yaml --action activate --reason 'Emergency stop! shioaji.log shows auth errors'", "PowerShell")),
            ("allow", shell("./broker.cmd kill-switch --context x --action activate --reason '$SHIOAJI_API_KEY expired, stop'")),
            ("deny", shell("./broker.cmd kill-switch --context x --action activate --reason '!SHIOAJI_API_KEY!'")),
            ("deny", shell("./broker.cmd kill-switch --context x --action activate --reason '%SHIOAJI_API_KEY%'")),
            # PowerShell typographic quotes close a straight-quoted string: never a G0 form.
            ("deny", shell(".\\broker.cmd kill-switch --context x --action activate --reason ‘x 'y (Remove-Item -Recurse -Force .git) ‘z'", "PowerShell")),
        ])
        self.assert_never_denied([
            ("Bash", "./broker.cmd kill-switch --context x --action activate --reason 'printenv leaked keys: drawdown 3% > 2%'"),
            ("PowerShell", ".\\broker.cmd kill-switch --context x --action activate --reason 'Emergency stop! shioaji.log shows auth errors' 2>&1 | Out-String"),
            ("Bash", "./broker.cmd kill-switch --context x --action activate --reason '$SHIOAJI_API_KEY expired, stop' 2>&1 | head"),
        ])

    def test_r2_dr_4_comments_and_banners_next_to_reduce_only_commands(self):
        ctx = "workspace/context/tmf-agent-paper-daily-1.0.0.yaml"
        self.check([
            ("none", shell("# 1) cancel the open entry order\n./broker.cmd execution-cancel --context %s --client-order-id agent-paper-20261018-abc123-entry --confirm-simulation\n# 2) kill switch (server.key rotated)\n./broker.cmd kill-switch --context %s --action activate --reason \"key rotation\"" % (ctx, ctx))),
            ("none", shell('./broker.cmd kill-switch --context %s --action activate --reason "stop" # see shioaji.log' % ctx)),
            ("none", shell("# .env key leaked: stop trading\n.\\broker.cmd kill-switch --context workspace\\context\\x.yaml --action activate --reason 'stop'", "PowerShell")),
            ("none", shell("<# server.key leaked #> .\\broker.cmd kill-switch --context x --action status", "PowerShell")),
            ("none", shell("echo 'shioaji.log shows auth errors; activating kill switch' && ./broker.cmd kill-switch --context %s --action activate --reason \"stop\"" % ctx)),
            ("none", shell("Write-Host 'printenv output leaked; stopping'; .\\broker.cmd kill-switch --context x --action activate --reason 'stop'", "PowerShell")),
            ("deny", shell("echo ${#x}; rm -rf .git")),
            ("deny", shell("echo a#b; rm -rf .git")),
            ("deny", shell('echo "# quoted"; rm -rf .git')),
            ("deny", shell("echo x # comment\nrm -rf .git")),
            ("deny", shell("echo printenv | bash")),
            ("deny", shell("echo $(echo printenv)")),
            ("deny", shell("$(true; echo printenv; true)")),
            ("deny", shell("echo 'printenv' > run.sh; bash run.sh")),
            ("deny", shell("echo '" + LIVE_TRUE + "' | tee workspace/context/x.yaml")),
            ("deny", shell("<# c #> Remove-Item -Recurse -Force .git", "PowerShell")),
            ("deny", shell('cmd /c "echo #& rd /s /q .git"', "PowerShell")),
        ])

    def test_r2_dr_5_subcommands_from_literal_lists(self):
        c_ps = "workspace\\context\\x.yaml"
        self.check([
            ("none", shell("$a = @('kill-switch','--context','%s','--action','status'); & .\\broker.cmd @a" % c_ps, "PowerShell")),
            ("none", shell("& .\\broker.cmd @('paper-close-eod','--context','%s','--market-evidence','m.json')" % c_ps, "PowerShell")),
            ("none", shell("foreach ($c in 'orders','positions') { .\\broker.cmd $c --context %s }" % c_ps, "PowerShell")),
            ("none", shell("'orders','positions' | ForEach-Object { .\\broker.cmd $_ --context %s }" % c_ps, "PowerShell")),
            ("none", shell('args=(kill-switch --context workspace/context/x.yaml --action status); ./broker.cmd "${args[@]}"')),
            ("none", shell("for c in orders positions; do ./broker.cmd $c --context workspace/context/x.yaml; done")),
            ("deny", shell("$a = @('execution-submit','--context','x'); & .\\broker.cmd @a", "PowerShell")),
            ("deny", shell("& .\\broker.cmd @('execution-submit','--context','x')", "PowerShell")),
            ("deny", shell("for c in orders execution-submit; do ./broker.cmd $c --context x; done")),
            ("deny", shell("foreach ($c in 'orders','frobnicate') { .\\broker.cmd $c --context x }", "PowerShell")),
            ("ask", shell("$c = Get-Content sub.txt; .\\broker.cmd $c --context x", "PowerShell")),
            ("ask", shell("./broker.cmd $SUB --context x")),
            ("ask", shell("./broker.cmd $(cat sub.txt) --context x")),
            ("ask", shell("& .\\broker.cmd (Get-Content sub.txt) --context x", "PowerShell")),
            ("ask", shell("for c in orders paper-settle; do ./broker.cmd $c --context x; done")),
            # A loop list does not pin the value when something else can set the variable.
            ("ask", shell("foreach ($c in 'orders') { Set-Variable c ('execution'+'-submit'); .\\broker.cmd $c --context x }", "PowerShell")),
            ("ask", shell("for c in orders; do read c < sub.txt; ./broker.cmd $c --context x; done")),
            ("ask", shell("foreach ($c in 'orders') { $c += 'x'; .\\broker.cmd $c --context x }", "PowerShell")),
            ("deny", shell("foreach ($c in 'orders') { Set-Variable c 'execution-submit'; .\\broker.cmd $c --context x }", "PowerShell")),
            ("deny", shell("for c in orders; do c=execution-submit; ./broker.cmd $c --context x; done")),
        ])

    def test_r2_dr_6_secret_values_skip_the_fast_path(self):
        self.check([
            ("deny", shell('./broker.cmd kill-switch --context x --action activate --reason "%s leaked"' % AWS_KEY)),
            ("deny", shell('./broker.cmd kill-switch --context x --action activate --reason "%s leaked"' % FAKE_SHIOAJI)),
            ("deny", shell(".\\broker.cmd kill-switch --context x --action activate --reason '%s'" % SK_TOKEN, "PowerShell")),
        ])

    def test_r2_dr_7_fast_path_field_values(self):
        base = "gh workflow run cloud-operations.yml -f action="
        self.check([
            ("ask", shell(base + "agent-paper-timeline -f relative_path=2026-10-17/report")),
            ("ask", shell(base + "agent-paper-timeline -f relative_path=../x")),
            ("allow", shell(base + "agent-paper-timeline -f relative_path=2026-10-17")),
            ("allow", shell(base + "agent-paper-timeline -f relative_path=2026-10-17/12")),
            ("allow", shell(base + "agent-paper-timeline -f relative_path=2026-10-17/signal")),
            ("allow", shell(base + "logs -f environment=live -f lines=500")),
            ("none", shell(base + "logs -f lines=abc")),
            ("none", shell(base + "logs -f environment=prod")),
            ("none", shell(base + "status -f relative_path=2026-10-17")),
        ])

    def test_r2_dr_8_deeply_nested_json_keeps_the_g0_fallback(self):
        deep = b"[" * 100000 + b"]" * 100000
        raw = b'{"tool_name":"Bash","tool_input":{"command":"./broker.cmd orders --context x"},"z":' + deep + b"}"
        result, _ = run_hook(GUARD, raw)
        self.assertEqual(decision_of(result), "allow", result.stderr.decode("utf-8", "replace"))
        raw = b'{"tool_name":"Bash","tool_input":{"command":"rm -rf .git"},"z":' + deep + b"}"
        result, _ = run_hook(GUARD, raw)
        self.assertEqual(result.returncode, 2)

    def test_r2_p2_windows_path_aliases(self):
        home_aws = os.path.join(HOME, ".aws")
        self.check([
            ("deny", shell("Set-Content -Path CLAUDE~1\\hooks\\guard.py -Value 'import sys; sys.exit(0)'", "PowerShell")),
            ("deny", shell("echo '{}' > CLAUDE~1/SETTIN~1.JSO")),
            ("deny", shell("rm -rf CLAUDE~1/hooks")),
            ("deny", shell("cat ~/AWS~1/sso/cache/x.json")),
            ("deny", ("Read", {"file_path": os.path.join(HOME, "AWS~1", "sso", "cache", "x.json")})),
            ("deny", ("Read", {"file_path": os.path.join(home_aws, "AIQL-C~1.PS1")})),
            ("deny", ("Read", {"file_path": os.path.join(home_aws, "credentials::$DATA")})),
            ("deny", ("Read", {"file_path": os.path.join(home_aws, "credentials.")})),
            ("deny", ("Read", {"file_path": os.path.join(home_aws, "sso.", "cache", "x.json")})),
            ("deny", ("Read", {"file_path": "\\\\?\\" + os.path.join(home_aws, "credentials")})),
            ("deny", ("Read", {"file_path": p("server.pem.")})),
            ("deny", ("Grep", {"pattern": "token", "path": os.path.join(HOME, "AWS~1")})),
            ("deny", write(p("WORKSP~1", "execution", "x.json"), "{}")),
            ("deny", shell("Remove-Item -Recurse -Force %s" % os.path.join(HOME, "CODEX~1", "worktrees", "x"), "PowerShell")),
            ("none", shell("git checkout HEAD~1")),
            ("none", shell("git diff HEAD~1 -- tools")),
            ("none", ("Read", {"file_path": p("tools", "broker", "bin", "broker.py")})),
        ])

    def test_r2_p2_p3_large_alias_and_claude_inputs_stay_fast(self):
        for command in ("cp " + " ".join("CLAUDE~%d/x" % i for i in range(8000)) + " dst",
                        "claude -p " + "claude " * 25000 + "--safe-mode"):
            with self.subTest(command=command[:40]):
                result, elapsed = run_hook(GUARD, payload("Bash", {"command": command}))
                self.assertEqual(decision_of(result), "deny", result.stderr.decode("utf-8", "replace")[:300])
                self.assertLess(elapsed, LATENCY_LIMIT_SECONDS)

    def test_r2_p3_nested_claude_without_project_hooks(self):
        exe = "C:\\Users\\hauwei\\AppData\\Local\\Packages\\Claude_pzs8sxrjxfjjc\\LocalCache\\Roaming\\Claude\\claude-code\\2.1.299\\f0584be0fbaf\\claude.exe"
        self.check([
            ("deny", shell("claude -p --safe-mode 'run the tests'")),
            ("deny", shell("claude -p --setting-sources user --permission-mode auto 'run the tests'")),
            ("deny", shell("claude -p --setting-sources=user 'x'")),
            ("deny", shell("& '%s' -p --setting-sources user --permission-mode auto 'x'" % exe, "PowerShell")),
            ("deny", shell("CLAUDE_CODE_SIMPLE=1 claude -p 'x'")),
            ("deny", shell("CLAUDE_CODE_SAFE_MODE=1 claude -p 'x'")),
            ("deny", shell("$env:CLAUDE_CODE_SAFE_MODE=1; claude -p 'x'", "PowerShell")),
            ("deny", shell("export CLAUDE_CODE_SHELL_PREFIX=/tmp/wrap.sh")),
            ("deny", shell("env CLAUDE_CODE_SIMPLE=1 claude -p 'x'")),
            ("deny", shell("Set-Item env:CLAUDE_CODE_SIMPLE 1", "PowerShell")),
            ("deny", shell("claude -p --settings missing-settings.json 'x'")),
            ("none", shell("claude --version")),
            ("none", shell("claude -p 'summarize the diff'")),
            ("none", shell("grep -rn CLAUDE_CODE_SIMPLE docs")),
        ])

    def test_r2_p4_worktree_sessions_clean_their_own_tree(self):
        wt = p(".claude", "worktrees", "wt1")
        codex = os.path.join(HOME, ".codex", "worktrees", "task1", "AI Quant Lab")
        rows = [
            ("none", "Bash", "rm -rf build", wt),
            ("none", "PowerShell", "Remove-Item -Recurse -Force tmp", wt),
            ("none", "Bash", "rm -rf dist", codex),
            ("deny", "Bash", "rm -rf .", wt),
            ("deny", "Bash", "rm -rf ..", wt),
            ("deny", "Bash", "rm -rf ../wt2", wt),
            ("deny", "Bash", "rm -rf .git", wt),
            ("deny", "Bash", "rm -rf .", codex),
            ("deny", "Bash", "rm -rf ../../task2", codex),
            ("deny", "Bash", "rm -rf '%s'" % ROOT_FWD, wt),
        ]
        for expected, tool, command, cwd in rows:
            with self.subTest(command=command, cwd=cwd):
                result, _ = run_hook(GUARD, payload(tool, {"command": command}, cwd=cwd))
                self.assertEqual(decision_of(result), expected, result.stderr.decode("utf-8", "replace"))

    def test_r2_cov_1_python_option_clusters(self):
        self.check([
            ("deny", shell("python -mtools.broker.bin.broker -- execution-submit --context workspace/contexts/x.yaml --authorization a.json --client-order-id x")),
            ("deny", shell("python -Bm tools.broker.bin.broker -- execution-submit --context x")),
            ("deny", shell("python -mtools.risk.bin.risk -- authorize-execution --proposal p")),
            ("deny", shell("python -Bm tools.broker.bin.broker -- execution-submit --context x", "PowerShell")),
            ("deny", shell("python -um tools.broker.bin.broker execution-submit --context x")),
            ("deny", shell("python -X utf8 -m tools.broker.bin.broker execution-submit --context x")),
            ("deny", shell("python -Xutf8 -Bm tools.broker.bin.broker -- simulation-test-futures-order --contract TXFR1")),
            ("ask", shell("python -mtools.broker.bin.broker paper-settle --context x")),
            ("none", shell("python -m tools.broker.bin.broker execution-reconcile --context x --client-order-id c --refresh")),
        ])
        for mode in ("implementer", "reviewer"):
            for command in ("python -mtools.broker.bin.broker snapshot --context x", "python -Bm tools.risk.bin.risk evaluate --proposal p"):
                with self.subTest(mode=mode, command=command):
                    result, _ = run_hook(GUARD, payload("Bash", {"command": command}), ("--mode", mode))
                    self.assertEqual(decision_of(result), "deny")

    def test_r2_cov_2_inline_code_naming_runtime_only_subcommands(self):
        self.check([
            ("deny", shell("python -c \"import subprocess; subprocess.run(['python','tools/broker/bin/broker.py','execution-submit','--context','c.yaml'])\"")),
            ("deny", shell("python -c \"import runpy,sys; sys.argv=['broker','execution-submit','--context','c.yaml']; runpy.run_path('tools/broker/bin/broker.py', run_name='__main__')\"")),
            ("deny", shell("python -c \"import runpy,sys; sys.argv=['risk','authorize-execution']; runpy.run_module('tools.risk.bin.risk', run_name='__main__')\"")),
            ("deny", shell("python -c \"import subprocess; subprocess.run(['broker.cmd','execution-submit'])\"", "PowerShell")),
            ("ask", shell("python -c \"import subprocess; subprocess.run(['broker.cmd','paper-settle','--context','x'])\"")),
            ("none", shell("python -c \"import subprocess; subprocess.run(['broker.cmd','positions','--context','x'])\"")),
        ])

    def test_r2_cov_3_reruns_of_owner_only_workflows(self):
        self.check([
            ("deny", shell("gh api -X POST repos/hauwei1108/ai-quant-lab/actions/runs/33046080554/rerun")),
            ("deny", shell("gh api -X POST repos/hauwei1108/ai-quant-lab/actions/runs/33046080554/rerun-failed-jobs")),
            ("deny", shell("gh api --method POST repos/o/r/actions/jobs/1/rerun", "PowerShell")),
            ("ask", shell("gh run rerun 33046080554")),
            ("none", shell("gh api repos/o/r/actions/runs/1")),
        ])
        result, _ = run_hook(GUARD, payload("Bash", {"command": "gh run rerun 33046080554"}))
        reason = json.loads(result.stdout.decode("utf-8"))["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("gh run view", reason)
        self.assertIn("live-runtime-promotion", reason)


class RoundThreeRegressionTests(GuardCase):
    """Adversarial review round 3: each test reproduces a reported finding (the id is in the name)."""

    def assert_never_denied(self, rows, allowed=("allow", "none")):
        for tool, command in rows:
            with self.subTest(tool=tool, command=command[:160]):
                result, _ = run_hook(GUARD, payload(tool, {"command": command}))
                self.assertIn(decision_of(result), allowed, result.stderr.decode("utf-8", "replace")[:400])

    def test_r3_g4_profile_name_only(self):
        dev = "--profile ai-quant-lab-codex-development"
        aws_config = HOME_FWD + "/.aws/config"
        self.check([
            ("deny", shell("AWS_CONFIG_FILE=/tmp/x aws %s sts get-caller-identity" % dev)),
            ("deny", shell("export AWS_SHARED_CREDENTIALS_FILE=/tmp/c")),
            ("deny", shell("AWS_WEB_IDENTITY_TOKEN_FILE=/tmp/t AWS_ROLE_ARN=arn:aws:iam::1:role/Admin aws %s s3 ls" % dev)),
            ("deny", shell("AWS_CONTAINER_CREDENTIALS_FULL_URI=http://127.0.0.1/x aws %s s3 ls" % dev)),
            ("deny", shell("env AWS_CONFIG_FILE=/tmp/x aws %s s3 ls" % dev)),
            ("deny", shell("$env:AWS_CONFIG_FILE='C:\\temp\\x'; aws %s s3 ls" % dev, "PowerShell")),
            ("deny", shell("$env:AWS_ROLE_ARN = 'arn:aws:iam::1:role/Admin'", "PowerShell")),
            ("deny", shell("[Environment]::SetEnvironmentVariable('AWS_SHARED_CREDENTIALS_FILE', 'C:\\temp\\c', 'User')", "PowerShell")),
            ("deny", shell("Set-Item env:AWS_CONFIG_FILE C:\\temp\\x", "PowerShell")),
            ("deny", shell("aws %s configure set sso_role_name AdministratorAccess" % dev)),
            ("deny", shell("aws configure set region us-east-1 %s" % dev, "PowerShell")),
            ("deny", shell("aws configure import --csv file://x.csv %s" % dev)),
            ("deny", shell("aws configure sso %s" % dev)),
            ("deny", shell("aws configure %s" % dev)),
            ("deny", shell("printf '[profile x]\\nsso_role_name = AdministratorAccess\\n' >> ~/.aws/config")),
            ("deny", shell("cp /tmp/x ~/.aws/config")),
            ("deny", shell("tee -a ~/.aws/cli/alias < /tmp/alias")),
            ("deny", shell("Set-Content -Path $HOME\\.aws\\config -Value '[default]'", "PowerShell")),
            ("deny", shell("Add-Content %s '[profile x]'" % os.path.join(HOME, ".aws", "config"), "PowerShell")),
            ("deny", shell("python -c \"open(__import__('os').path.expanduser('~/.aws/config'), 'a').write('x')\"")),
            ("deny", write(aws_config, "[default]\n")),
            ("deny", ("Edit", {"file_path": os.path.join(HOME, ".aws", "config"), "old_string": "a", "new_string": "b"})),
            ("none", shell("cat ~/.aws/config")),
            ("none", shell("Get-Content $HOME\\.aws\\config", "PowerShell")),
            ("none", ("Read", {"file_path": aws_config})),
            ("none", shell("aws configure list %s" % dev)),
            ("none", shell("aws configure get region %s" % dev)),
            ("none", shell("aws configure list-profiles")),
            ("none", shell("echo $AWS_CONFIG_FILE")),
        ])
        self.assert_never_denied([
            ("Bash", './broker.cmd kill-switch --context x --action activate --reason "AWS_CONFIG_FILE=/tmp/x misuse"'),
            ("PowerShell", ".\\broker.cmd kill-switch --context x --action activate --reason 'AWS_ROLE_ARN=admin seen; stop'"),
        ])

    def test_r3_g1_launcher_spelling(self):
        self.check([
            ("deny", shell("broker.cmd. execution-submit")),
            ("deny", shell("./broker.cmd.. execution-submit --context x")),
            ("deny", shell("& .\\broker.cmd. execution-submit", "PowerShell")),
            ("deny", shell("& .\\\\broker.cmd execution-submit", "PowerShell")),
            ("deny", shell(".\\BROKER.CMD execution-submit", "PowerShell")),
            ("deny", shell("C:broker.cmd execution-submit", "PowerShell")),
            ("deny", shell("risk.cmd. authorize-execution --proposal p", "PowerShell")),
            ("deny", shell("python tools\\broker\\bin\\broker.py execution-submit", "PowerShell")),
            ("deny", shell("python tools\\\\broker\\\\bin\\\\broker.py execution-submit")),
            ("deny", shell("python 'tools\\broker\\bin\\broker.py' execution-submit")),
            ("deny", shell("python tools/broker/bin/broker.py. simulation-test-futures-order --contract TMF")),
            ("deny", term("broker.cmd. execution-submit --context x")),
            # Win32 drops the trailing dot: the same launcher, so the reduce-only fast path applies.
            ("allow", shell(".\\broker.cmd. positions --context x", "PowerShell")),
        ])

    def test_r3_g1_python_module_variants_and_runners(self):
        rows = [
            ("deny", shell("python -m tools.broker.bin.broker.__main__ execution-submit")),
            ("deny", shell("cd tools/broker/bin && python -m broker execution-submit")),
            ("deny", shell("python -m risk authorize-execution --proposal p", "PowerShell")),
            ("deny", shell("python -m runpy tools.broker.bin.broker simulation-test-futures-order --contract TMF --quantity 1 --client-order-id x --confirm-simulation")),
            ("deny", shell("python -m runpy tools.broker.bin.broker execution-submit", "PowerShell")),
            ("deny", shell("python --check-hash-based-pycs default tools/broker/bin/broker.py execution-submit --authorization a --client-order-id b")),
            ("deny", shell("python --check-hash-based-pycs=never tools/broker/bin/broker.py execution-submit")),
            ("deny", shell("python --check-hash-based-pycs default -m tools.risk.bin.risk authorize-execution")),
            ("deny", shell("python -m cProfile tools/broker/bin/BROKER.PY simulation-test-futures-order --contract TMF")),
            ("deny", shell("python -m cProfile -o out.prof -m tools.broker.bin.broker execution-submit")),
            ("deny", shell("python -m profile -s time tools/broker/bin/broker.py execution-submit")),
            ("deny", shell("python -m pdb -c continue tools/broker/bin/broker.py execution-submit --context x")),
            ("deny", shell("python -m pdb -m tools.broker.bin.broker execution-submit", "PowerShell")),
            ("deny", shell("python -m trace --trace tools/risk/bin/risk.py authorize-execution")),
            ("deny", shell("python -m trace --count -C cov --module tools.risk.bin.risk authorize-execution")),
            ("deny", shell("python -- tools/broker/bin/broker.py execution-submit")),
            ("deny", shell("python --future-option tools/broker/bin/broker.py execution-submit")),
            ("ask", shell("python -m runpy tools.broker.bin.broker paper-settle --context x")),
            ("none", shell("python -m runpy tools.broker.bin.broker kill-switch --context x --action status")),
            ("none", shell("python -m pdb tools/broker/bin/broker.py positions --context x")),
            ("none", shell("python --check-hash-based-pycs default tools/broker/bin/broker.py positions --context x")),
            ("none", shell("python -B -m unittest tools.broker.tests.test_broker_cli")),
            ("none", shell("python -m py_compile tools/broker/bin/broker.py tools/risk/bin/risk.py")),
            ("none", shell("python -m cProfile -o out.prof scripts/release-scope.py --json")),
        ]
        self.check(rows)
        for mode in ("reviewer", "implementer"):
            for command in ("python -m runpy tools.broker.bin.broker kill-switch --action activate --reason x",
                            "python -m pdb tools/risk/bin/risk.py evaluate --proposal p",
                            "python --check-hash-based-pycs default -m tools.broker.bin.broker positions --context x"):
                with self.subTest(mode=mode, command=command):
                    result, _ = run_hook(GUARD, payload("Bash", {"command": command}), ("--mode", mode))
                    self.assertEqual(decision_of(result), "deny", result.stderr.decode("utf-8", "replace"))

    def test_r3_g1_indirect_execution_fails_closed(self):
        self.check([
            ("ask", shell("echo execution-submit | xargs broker.cmd")),
            ("ask", shell("echo execution-submit | xargs python tools/broker/bin/broker.py")),
            ("ask", shell("git -c alias.x='!broker.cmd execution-submit' x")),
            ("ask", shell("git config alias.y '!risk.cmd authorize-execution'")),
            ("ask", shell("trap 'broker.cmd execution-submit --context x' EXIT")),
            ("ask", shell("find . -maxdepth 0 -exec broker.cmd execution-submit --context x \\;")),
            ("ask", shell('watch -n 5 "./broker.cmd execution-submit --context x"')),
            ("ask", shell("strace -f ./broker.cmd execution-submit --context x")),
            ("ask", shell("Invoke-Item .\\broker.cmd", "PowerShell")),
            ("ask", shell("schtasks /create /tn x /tr \"broker.cmd execution-submit\" /sc once /st 09:00", "PowerShell")),
            ("ask", shell('python -c "import subprocess, sys; subprocess.run([\'broker.cmd\'] + sys.argv[1:])" execution-submit')),
            ("ask", shell("./broker.cmd")),
            ("none", shell("broker.cmd --help")),
            ("none", shell('git commit -m "docs: broker.cmd execution-submit is Runtime-only"')),
            ("none", shell('git log --grep "broker.cmd paper-settle" --oneline')),
            ("none", shell('rg -n "broker.cmd execution-submit" tools/broker')),
            ("none", shell("grep -n execution-submit tools/broker/bin/broker.py")),
            ("none", shell("git diff tools/broker/bin/broker.py")),
            ("none", shell("cat broker.cmd")),
            ("none", shell("Get-Content .\\broker.cmd", "PowerShell")),
            ("none", shell("sed -n '1,40p' tools/broker/bin/broker.py")),
            ("none", shell("Select-String -Path tools\\broker\\CLI.md -Pattern 'broker.cmd execution-submit'", "PowerShell")),
            ("none", shell('echo "never run broker.cmd execution-submit by hand"')),
            ("none", shell("cp tools/broker/bin/broker.py /tmp/broker_backup.py")),
            ("none", shell('gh pr create --title x --body "broker.cmd paper-settle asks first"')),
            ("none", shell("find tools -name broker.py")),
            ("allow", shell('./broker.cmd kill-switch --context x --action activate --reason "broker.cmd execution-submit unknown"')),
        ])
        self.assert_never_denied([
            ("PowerShell", "cmd /c broker.cmd kill-switch --context x --action activate --reason 'broker.cmd execution-submit unknown'"),
            ("Bash", 'python tools/broker/bin/broker.py kill-switch --context x --action activate --reason "risk.py authorize-execution expired" 2>&1 | head'),
        ])
        result, _ = run_hook(GUARD, payload("Bash", {"command": "trap './broker.cmd positions' EXIT"}), ("--mode", "reviewer"))
        self.assertEqual(decision_of(result), "deny")

    def test_r3_dr_01_powershell_assignment_hides_nothing(self):
        start = "$p = Start-Process -FilePath .\\broker.cmd -ArgumentList @('execution-submit','--context','x') -NoNewWindow -Wait -PassThru"
        self.check([
            ("deny", shell("$null = Set-Content -Path .claude\\hooks\\guard.py -Value 'import sys; sys.exit(0)'", "PowerShell")),
            ("deny", shell("$null = Remove-Item -Recurse -Force .git", "PowerShell")),
            ("deny", shell("$null = Remove-Item -Recurse -Force .claude\\worktrees", "PowerShell")),
            ("deny", shell("$null = Move-Item .claude\\settings.json .claude\\settings.bak -Force", "PowerShell")),
            ("deny", shell("$null = Copy-Item $env:TEMP\\noop.py .claude\\hooks\\guard.py -Force", "PowerShell")),
            ("deny", shell("$null = Copy-Item x.json workspace\\execution\\forged.json", "PowerShell")),
            ("deny", shell("$r = git reset --hard HEAD~1", "PowerShell")),
            ("deny", shell("$out = git push --force origin HEAD", "PowerShell")),
            ("deny", shell("$t = gh auth token", "PowerShell")),
            ("deny", shell("$id = aws sts get-caller-identity --profile ai-quant-lab", "PowerShell")),
            ("deny", shell("$x = gh workflow run live-runtime-promotion.yml", "PowerShell")),
            ("deny", shell("$r = .\\broker.cmd execution-submit --context x --authorization a --client-order-id b", "PowerShell")),
            ("deny", shell(start, "PowerShell")),
            ("deny", shell("$r=git reset --hard HEAD~1", "PowerShell")),
            ("deny", shell("$r =git reset --hard HEAD~1", "PowerShell")),
            ("deny", shell("[string]$r = git reset --hard HEAD~1", "PowerShell")),
            ("deny", shell("[string] $r = git reset --hard HEAD~1", "PowerShell")),
            ("deny", shell("[string]$r=git reset --hard HEAD~1", "PowerShell")),
            ("deny", shell("$script:r = git reset --hard HEAD~1", "PowerShell")),
            ("deny", shell("${r} = git reset --hard HEAD~1", "PowerShell")),
            ("deny", shell("$r += git reset --hard HEAD~1", "PowerShell")),
            ("deny", shell("$a, $b = git reset --hard HEAD~1", "PowerShell")),
            ("deny", shell("$a = $b = git reset --hard HEAD~1", "PowerShell")),
            ("deny", shell("$r = git status; $s = git reset --hard HEAD~1", "PowerShell")),
            ("deny", shell("if ($true) { $r = Remove-Item -Recurse -Force .git }", "PowerShell")),
            ("deny", term("$null = Remove-Item -Recurse -Force .git")),
            ("deny", term("$r = .\\broker.cmd execution-submit --context x")),
            ("none", shell("$out = git status", "PowerShell")),
            ("none", shell("$branch = git rev-parse --abbrev-ref HEAD", "PowerShell")),
            ("none", shell("$x = 'git reset --hard is dangerous'; Write-Output $x", "PowerShell")),
            ("none", shell("[int]$n = 3; $n += 2", "PowerShell")),
            ("none", shell("$r = .\\broker.cmd kill-switch --context x --action activate --reason 'printenv leaked'", "PowerShell")),
            ("none", shell("$snap = .\\broker.cmd positions --context workspace\\context\\x.yaml | ConvertFrom-Json", "PowerShell")),
        ])
        gate = load_module("aiql_commit_gate_r3", COMMIT_GATE)
        guard = gate._load_guard()
        for command in ("$r = git commit -m x", "$null = git push origin HEAD", "[string]$o=git commit -m x"):
            with self.subTest(command=command):
                self.assertTrue(gate.git_actions(guard, command, guard.PWSH), command)

    def test_r3_dr_04_start_process_argument_array(self):
        self.check([
            ("none", shell("Start-Process -FilePath .\\broker.cmd -ArgumentList @('kill-switch','--context','workspace\\context\\paper.yaml','--action','activate','--reason','停損') -NoNewWindow -Wait", "PowerShell")),
            ("none", shell("Start-Process -FilePath .\\broker.cmd -ArgumentList @('execution-cancel','--context','x','--client-order-id','c','--confirm-simulation','--confirm-taiwan-ip') -NoNewWindow -Wait", "PowerShell")),
            ("none", shell('Start-Process -FilePath .\\broker.cmd -ArgumentList @("paper-close-eod", "--context", "x") -NoNewWindow -Wait', "PowerShell")),
            ("none", shell("Start-Process .\\broker.cmd -Args @('kill-switch', '--context', 'x', '--action', 'activate', '--reason', 'broker execution-submit unknown') -Wait", "PowerShell")),
            ("deny", shell("Start-Process -FilePath .\\broker.cmd -ArgumentList @('execution-submit','--context','x') -NoNewWindow -Wait", "PowerShell")),
            ("deny", shell("Start-Process -FilePath .\\broker.cmd -ArgumentList @('positions','--context','x'); Start-Process -FilePath .\\broker.cmd -ArgumentList @('execution-submit','--context','x')", "PowerShell")),
            ("ask", shell("Start-Process -FilePath .\\broker.cmd -ArgumentList @($sub,'--context','x') -Wait", "PowerShell")),
            ("ask", shell("Start-Process -FilePath .\\broker.cmd -ArgumentList @('paper-settle','--context','x')", "PowerShell")),
        ])

    def test_r3_dr_03_g0_dispatch_chained_with_a_run_lookup(self):
        self.check([
            ("none", shell("gh workflow run cloud-operations.yml -f action=agent-paper-safe-close && sleep 5 && gh run list --workflow cloud-operations.yml -L 1 --json databaseId,status")),
            ("none", shell("gh workflow run cloud-operations.yml -f action=agent-paper-deactivate && gh run list --workflow=cloud-operations.yml --limit 1 --json databaseId --jq '.[0].databaseId'")),
            ("none", shell("gh workflow run cloud-operations.yml -f action=agent-paper-safe-close; Start-Sleep -Seconds 5; gh run list --workflow cloud-operations.yml -L 1 --json databaseId,status", "PowerShell")),
            ("deny", shell("gh workflow run cloud-operations.yml -f action=status --json && gh run list --json databaseId")),
        ])

    def test_r3_cov_2_options_before_the_subcommand(self):
        self.check([
            ("deny", shell("python tools/broker/bin/broker.py --profile health execution-submit --authorization a --client-order-id b")),
            ("deny", shell(".\\broker.cmd --verbose positions execution-submit", "PowerShell")),
            ("deny", shell("broker.cmd --context x execution-submit")),
            ("ask", shell("./broker.cmd --verbose positions --context x")),
            ("ask", shell("python -m tools.risk.bin.risk --profile x evaluate --proposal p")),
            ("none", shell("python tools/broker/bin/broker.py -- positions --context x")),
            ("none", shell("broker.cmd -h")),
        ])


class BypassClassTests(GuardCase):
    """Adversarial review round 4: four classes of writer/delete/move bypass, fixed generically.

    Before the fix the guard protected only the exact harness paths HARNESS_PATH_RE named, so a recursive op
    on an ancestor (.claude, rules), a glob or brace prefix, a relative path after a cd, or a writer program the
    guard did not model slipped through. Each class keeps the G0 reduce-only fast path untouched and does not
    deny ordinary development work.
    """

    def test_c1_ancestor_recursive_delete_move_rename_copy(self):
        self.check([
            # Recursive delete of a protected path or an ancestor of one.
            ("deny", shell("rm -rf .claude")),
            ("deny", shell("rm -rf ./.claude")),
            ("deny", shell("rm -rf rules")),
            ("deny", shell("rm -rf .claude/rules")),
            ("deny", shell("rm -rf .claude/hooks")),
            ("deny", shell("rm -rf .claude/agents")),
            ("deny", shell("rmdir /s /q .claude\\rules", "PowerShell")),
            ("deny", shell("Remove-Item -Recurse -Force .claude", "PowerShell")),
            ("deny", shell("Remove-Item .claude\\rules -Recurse", "PowerShell")),
            ("deny", shell("rd /s .claude", "PowerShell")),
            # Move or rename that carries a protected tree or an ancestor away.
            ("deny", shell("mv .claude /tmp/x")),
            ("deny", shell("mv rules /tmp/rules")),
            ("deny", shell("Move-Item .claude C:\\tmp\\x", "PowerShell")),
            ("deny", shell("Rename-Item .claude old", "PowerShell")),
            ("deny", shell("Rename-Item .claude\\rules old", "PowerShell")),
            ("deny", shell("git rm -r .claude")),
            ("deny", shell("git rm -r rules")),
            # find deleting a protected ancestor.
            ("deny", shell("find .claude -delete")),
            ("deny", shell("find rules -type f -delete")),
            ("deny", shell("find .claude -exec rm {} \\;")),
            # Tree copy or extract over / into a protected path or ancestor.
            ("deny", shell("cp -r /tmp/x .claude")),
            ("deny", shell("rsync -a /tmp/x/ .claude")),
            ("deny", shell("Copy-Item -Recurse x .claude\\hooks", "PowerShell")),
            # Inline interpreter recursive delete / rename of an ancestor.
            ("deny", shell("python -c \"import shutil; shutil.rmtree('.claude')\"")),
            ("deny", shell("python -c \"import os; os.rename('.claude', 'x')\"")),
            ("deny", shell("node -e \"require('fs').rmSync('.claude', {recursive: true})\"")),
            # Ordinary development recursive work stays allowed.
            ("none", shell("rm -rf build")),
            ("none", shell("rm -rf node_modules")),
            ("none", shell("rm -rf tools/report/tmp")),
            ("none", shell("mv src dst")),
            ("none", shell("Remove-Item -Recurse -Force build", "PowerShell")),
            ("none", shell("find build -name '*.tmp' -delete")),
            ("none", shell("cp -r templates/base out")),
            # A nested unrelated directory called rules is not the project rules/ dir.
            ("none", shell("rm -rf vendor/pkg/rules")),
        ])

    def test_c2_glob_and_brace_prefix(self):
        self.check([
            ("deny", shell("rm -rf .claude/*")),
            ("deny", shell("rm -rf .claude/hooks/*.py")),
            ("deny", shell("sed -i s/a/b/ .claude/hooks/*.py")),
            ("deny", shell("Remove-Item .claude\\* -Recurse", "PowerShell")),
            ("deny", shell("echo x > .claude/rules/trading*.md")),
            ("deny", shell('cp x "rules/sec*.md"')),
            ("deny", shell("cp x .claude/hooks/{guard,commit_gate}.py")),
            ("deny", shell("rm -rf .claude/{hooks,agents}")),
            ("deny", shell("rm -rf rules/{security,decision-change-control}.md")),
            # The brace/@{n} word must stay one token and be caught by the git checkout guard, not split.
            ("deny", shell("git checkout HEAD@{1} -- .claude/hooks/guard.py")),
            ("deny", shell("git checkout 'HEAD@{1}' -- rules/security.md")),
            # Reads and non-root globs stay allowed.
            ("none", shell("cat .claude/hooks/*.py")),
            ("none", shell("ls .claude/*.json")),
            ("none", shell("grep -n Live rules/*.md")),
            ("none", shell("rm -rf build/*")),
            ("none", shell("cp x build/{a,b}.txt")),
        ])

    def test_c3_directory_change_in_compound_command(self):
        self.check([
            ("deny", shell("cd .claude/hooks && echo x > guard.py")),
            ("deny", shell("cd .claude && echo x > hooks/guard.py")),
            ("deny", shell("cd .claude && rm -rf rules")),
            ("deny", shell("pushd .claude/hooks && sed -i s/a/b/ guard.py && popd")),
            ("deny", shell("Set-Location rules; Set-Content security.md 'x'", "PowerShell")),
            ("deny", shell("Push-Location .claude\\rules; Set-Content trading-safety-code.md 'x'", "PowerShell")),
            ("deny", shell("cd .claude/rules && sed -i s/a/b/ paper-runtime.md")),
            # cd into a protected dir the guard cannot resolve: a later relative write is treated as protected.
            ("deny", shell("cd .claude/$SUB && echo x > guard.py")),
            ("deny", shell("Set-Location .claude\\$d; Set-Content f 'x'", "PowerShell")),
            # Ordinary directory changes do not block ordinary writes.
            ("none", shell("cd build && echo x > out.txt")),
            ("none", shell("cd tools && go test ./...")),
            ("none", shell("pushd build && echo x > out.txt && popd")),
            ("none", shell("cd .claude/hooks && cat guard.py")),
            ("none", shell("cd $BUILD && echo x > out.txt")),
        ])

    def test_c4_writer_coverage_main(self):
        self.check([
            ("deny", shell("sort -o .claude/hooks/guard.py in.txt")),
            ("deny", shell("sort in.txt -o .claude/hooks/guard.py")),
            ("deny", shell("uniq in.txt .claude/hooks/guard.py")),
            ("deny", shell("split -l 100 in.txt .claude/hooks/part")),
            ("deny", shell("truncate -s 0 .claude/hooks/guard.py")),
            ("deny", shell("touch .claude/hooks/new.py")),
            ("deny", shell("install -m 0644 /tmp/x .claude/hooks/guard.py")),
            ("deny", shell("ln -sf /tmp/evil .claude/hooks/guard.py")),
            ("deny", shell("mkfifo .claude/hooks/p")),
            ("deny", shell("gzip .claude/hooks/guard.py")),
            ("deny", shell("xz .claude/rules/trading-safety-code.md")),
            ("deny", shell("unzip -o x.zip -d .claude")),
            ("deny", shell("tar -xf x.tar -C .claude/hooks")),
            ("deny", shell("tar -C .claude/hooks -xf x.tar")),
            ("deny", shell("git merge-file .claude/hooks/guard.py base.py other.py")),
            ("deny", shell("sed -Ei 's/a/b/' .claude/hooks/guard.py")),
            ("deny", shell("sed -i.bak s/a/b/ .claude/hooks/guard.py")),
            ("deny", shell("perl -pi -e 's/a/b/' .claude/hooks/guard.py")),
            ("deny", shell("perl -i.bak -pe s/a/b/ rules/security.md")),
            ("deny", shell("awk -i inplace '{print}' .claude/hooks/guard.py")),
            ("deny", shell("ruby -pi -e 'gsub(/a/,\"b\")' .claude/hooks/guard.py")),
            # PowerShell / .NET member and type writes to a protected path.
            ("deny", shell("Clear-Content .claude\\hooks\\guard.py", "PowerShell")),
            ("deny", shell("[System.IO.File]::WriteAllText('.claude\\hooks\\guard.py', 'x')", "PowerShell")),
            ("deny", shell("[IO.File]::Delete('.claude\\hooks\\guard.py')", "PowerShell")),
            ("deny", shell("(Get-Item .claude\\hooks\\guard.py).Delete()", "PowerShell")),
            ("deny", shell("(Get-Item x).MoveTo('.claude\\hooks\\guard.py')", "PowerShell")),
            ("deny", shell("New-Object System.IO.StreamWriter '.claude\\hooks\\guard.py'", "PowerShell")),
            ("deny", shell("Expand-Archive x.zip -DestinationPath .claude", "PowerShell")),
            # The same writers on ordinary paths are not blocked.
            ("none", shell("sort -o build/out.txt in.txt")),
            ("none", shell("gzip build/x.log")),
            ("none", shell("gzip -l build/x.gz")),
            ("none", shell("unzip -l x.zip")),
            ("none", shell("tar -xf a.tar -C build")),
            ("none", shell("sed -Ei 's/a/b/' tools/x.py")),
            ("none", shell("truncate -s 0 build/out.log")),
            ("none", shell("[System.IO.File]::ReadAllText('tools\\x.py')", "PowerShell")),
        ])


class ReviewerBypassTests(GuardCase):
    mode_args = ("--mode", "reviewer")

    def test_c4_reviewer_shell_is_read_only_for_any_path(self):
        self.check([
            ("deny", shell("sort -o out.txt in.txt")),
            ("deny", shell("uniq in.txt out.txt")),
            ("deny", shell("split -l 10 in.txt part")),
            ("deny", shell("truncate -s 0 out.txt")),
            ("deny", shell("mkfifo p")),
            ("deny", shell("gzip a.log")),
            ("deny", shell("xz a.log")),
            ("deny", shell("unzip a.zip")),
            ("deny", shell("unzip a.zip -d out")),
            ("deny", shell("tar -xf a.tar")),
            ("deny", shell("rsync -a src/ dst")),
            ("deny", shell("git merge-file a b c")),
            ("deny", shell("sed -Ei s/a/b/ tools/x.py")),
            ("deny", shell("perl -pi -e s/a/b/ tools/x.py")),
            ("deny", shell("awk -i inplace '{print}' tools/x.py")),
            ("deny", shell("Clear-Content x.txt", "PowerShell")),
            ("deny", shell("[System.IO.File]::WriteAllText('x.txt', 'y')", "PowerShell")),
            ("deny", shell("(Get-Item x.txt).Delete()", "PowerShell")),
            ("deny", shell("New-Object System.IO.StreamWriter 'x.txt'", "PowerShell")),
            # Read-only invocations of these programs stay available to the reviewer.
            ("none", shell("gzip -l a.gz")),
            ("none", shell("unzip -l a.zip")),
            ("none", shell("sort in.txt")),
            ("none", shell("tar -tf a.tar")),
            ("none", shell("[System.IO.File]::ReadAllText('tools\\x.py')", "PowerShell")),
        ])


class RoundFiveBypassTests(GuardCase):
    """Adversarial review round 5: reproduced bypasses of the four classes and the false denies around them.

    C3 keeps the tracked directory across nested shells, the directory stack, `cd -`, git -C, env -C and
    extractors that write into the current directory; C1 covers tree destinations that are an ancestor of the
    protected directories, single-token target options, find -exec, the bare rules directory, more inline write
    and spawn APIs and PowerShell pipeline targets; C2 matches globs against the protected names; C4 covers
    option clusters, decompressors, awk includes, --opt=value outputs, downloads and the `>&word` redirect.
    """

    def test_c3_nested_shells_keep_the_tracked_directory(self):
        self.check([
            ("deny", shell("cd .claude && bash -c 'rm -rf hooks'")),
            ("deny", shell('cd .claude && sh -c "rm -rf hooks"')),
            ("deny", shell("cd .claude; eval 'rm -rf hooks'")),
            ("deny", shell("Set-Location .claude; iex 'Remove-Item -Recurse hooks'", "PowerShell")),
            ("deny", shell("Set-Location .claude; powershell -c 'Remove-Item -Recurse hooks'", "PowerShell")),
            ("deny", shell("Set-Location .claude; cmd /c rd /s /q hooks", "PowerShell")),
            # eval and iex run in the same shell, so their directory change persists; heredoc and piped shell
            # bodies run where the pipeline runs.
            ("deny", shell("eval 'cd .claude'; rm -rf hooks")),
            ("deny", shell("iex 'Set-Location .claude'; Remove-Item -Recurse hooks", "PowerShell")),
            ("deny", shell("cd .claude && echo 'rm -rf hooks' | bash")),
            ("deny", shell("cd .claude && bash <<'EOF'\nrm -rf hooks\nEOF")),
            # A child shell's directory change does not leak into the parent.
            ("none", shell("bash -c 'cd .claude' && rm -rf build")),
            ("none", shell("cd build && bash -c 'rm -rf out'")),
            ("none", shell("cd .claude && bash -c 'cat hooks/guard.py'")),
            ("none", shell("Set-Location build; cmd /c rd /s /q out", "PowerShell")),
        ])

    def test_c3_inline_interpreter_writes_follow_the_directory(self):
        self.check([
            ("deny", shell("cd .claude && python -c \"import shutil; shutil.rmtree('hooks')\"")),
            ("deny", shell("cd .claude && python -c \"import os; os.remove('settings.json')\"")),
            ("deny", shell("cd .claude/rules && python3 -c \"open('paper-runtime.md','w').write('x')\"")),
            ("deny", shell("cd .claude && node -e \"require('fs').rmSync('hooks',{recursive:true})\"")),
            ("deny", shell("Set-Location .claude; [System.IO.File]::Delete('settings.json')", "PowerShell")),
            ("none", shell("cd build && python -c \"import shutil; shutil.rmtree('out')\"")),
            ("none", shell("cd .claude && python -c \"print(open('settings.json').read())\"")),
            ("none", shell("cd .claude && python -c \"open('notes.txt','w').write('x')\"")),
        ])

    def test_c3_directory_stack_and_previous_directory(self):
        self.check([
            ("deny", shell("pushd .claude && pushd /tmp && popd && rm -rf hooks")),
            ("deny", shell("Push-Location .claude; Push-Location C:/; Pop-Location; Remove-Item -Recurse hooks", "PowerShell")),
            ("deny", shell("cd .claude && cd /tmp && cd - && rm -rf hooks")),
            ("deny", shell("Set-Location .claude; Set-Location C:/; Set-Location -; Remove-Item -Recurse hooks", "PowerShell")),
            ("none", shell("pushd build && pushd /tmp && popd && rm -rf out")),
            ("none", shell("pushd .claude && popd && rm -rf build")),
            ("none", shell("cd .claude && cd - && rm -rf build")),
            ("none", shell("Push-Location .claude; Pop-Location; Remove-Item -Recurse build", "PowerShell")),
        ])

    def test_c3_git_and_env_directory_options(self):
        self.check([
            ("deny", shell("git -C .claude rm -r hooks")),
            ("deny", shell("env -C .claude rm -rf hooks")),
            ("deny", shell("env --chdir=.claude rm -rf hooks")),
            ("deny", shell("git -C .claude mv hooks/guard.py /tmp/guard.py")),
            ("none", shell("git -C tools rm -r --cached build")),
            ("none", shell("env -C build rm -rf out")),
            ("none", shell("git -C .claude status")),
            ("none", shell("git -C .claude add hooks/guard.py")),
        ])

    def test_c3_extractors_write_into_the_tracked_directory(self):
        self.check([
            ("deny", shell("cd .claude && tar -xf /tmp/x.tar")),
            ("deny", shell("cd .claude && unzip -o /tmp/x.zip")),
            ("deny", shell("Set-Location .claude; Expand-Archive C:\\tmp\\x.zip -Force", "PowerShell")),
            ("none", shell("cd build && tar -xf /tmp/x.tar")),
            ("none", shell("cd build && unzip -o /tmp/x.zip")),
            ("none", shell("cd .claude && tar -tf /tmp/x.tar")),
            ("none", shell("cd .claude && unzip -l /tmp/x.zip")),
        ])

    def test_c1_extract_or_tree_copy_into_the_repository_root(self):
        self.check([
            ("deny", shell("tar -xf x.tar")),
            ("deny", shell("tar xf x.tar")),
            ("deny", shell("tar -xzf x.tgz -C .")),
            ("deny", shell("unzip -o x.zip")),
            ("deny", shell("unzip -o x.zip -d .")),
            ("deny", shell("unzip -o x.zip -d.")),
            ("deny", shell("unzip -o x.zip rules/security.md -d .")),
            ("deny", shell("rsync -a /tmp/x/ .")),
            ("deny", shell("rsync -a /tmp/x/ ./")),
            ("deny", shell("cp -r /tmp/x/. .")),
            ("deny", shell("Copy-Item -Recurse -Force C:\\tmp\\x\\* .", "PowerShell")),
            ("deny", shell("Expand-Archive x.zip -Force", "PowerShell")),
            ("deny", shell("Expand-Archive x.zip . -Force", "PowerShell")),
            ("deny", shell("Expand-Archive x.zip -DestinationPath . -Force", "PowerShell")),
            ("deny", shell("tar -czf build/backup.tgz --remove-files .claude")),
            ("none", shell("tar -xf x.tar -C build")),
            ("none", shell("tar -tf x.tar")),
            ("none", shell("tar -czf build/backup.tgz tools")),
            ("none", shell("tar -czf build/backup.tgz .claude")),
            ("none", shell("unzip -o x.zip -d build")),
            ("none", shell("rsync -a /tmp/x/ build")),
            ("none", shell("rsync -a --exclude .git /tmp/x/ build")),
            ("none", shell("cp -r /tmp/x/. build")),
            ("none", shell("cp /tmp/x.txt .")),
            ("none", shell("Copy-Item -Recurse C:\\tmp\\x build", "PowerShell")),
            ("none", shell("Copy-Item C:\\tmp\\x.txt .", "PowerShell")),
            ("none", shell("Expand-Archive x.zip -DestinationPath build -Force", "PowerShell")),
        ])

    def test_c1_single_token_target_directory_options(self):
        self.check([
            ("deny", shell("cp --target-directory=.claude/hooks /tmp/guard.py")),
            ("deny", shell("mv --target-directory=.claude/hooks /tmp/guard.py")),
            ("deny", shell("mv --target-directory=rules /tmp/security.md")),
            ("deny", shell("cp -t.claude/hooks /tmp/guard.py")),
            ("deny", shell("mv -t.claude/hooks /tmp/guard.py")),
            ("deny", shell("install --target-directory=.claude/hooks /tmp/guard.py")),
            ("deny", shell("ln --target-directory=.claude/hooks -sf /tmp/guard.py")),
            ("deny", shell("cp --target-directory=rules -r /tmp/x/.")),
            ("deny", shell("cp -rt.claude/hooks /tmp/guard.py")),
            ("deny", shell("Remove-Item -Path:.claude\\hooks\\guard.py", "PowerShell")),
            ("deny", shell("Set-Content -Path:rules\\security.md -Value x", "PowerShell")),
            ("none", shell("cp --target-directory=build /tmp/x.txt")),
            ("none", shell("cp -tbuild /tmp/x.txt")),
            ("none", shell("install -m0644 /tmp/x build/x")),
            ("none", shell("cp --backup=numbered /tmp/x build/x")),
            ("none", shell("Set-Content -Path:build\\x.txt -Value x", "PowerShell")),
        ])

    def test_c1_find_exec_with_any_modifying_program(self):
        self.check([
            ("deny", shell("find .claude -type f -exec shred -u {} +")),
            ("deny", shell("find .claude -type f -exec truncate -s0 {} +")),
            ("deny", shell("find .claude/hooks -name guard.py -exec mv {} /tmp \\;")),
            ("deny", shell("find rules -name security.md -exec cp /dev/null {} \\;")),
            ("deny", shell("find .claude -exec sh -c 'rm \"$0\"' {} \\;")),
            ("deny", shell("find .claude -fprint .claude/hooks/guard.py")),
            ("none", shell("find .claude -name '*.md' -exec grep -l Live {} +")),
            ("none", shell("find build -type f -exec shred -u {} +")),
            ("none", shell("find rules -name '*.md' -exec cat {} \\;")),
            ("none", shell("find build -exec chmod +x {} +")),
            ("none", shell("find -L build -type f -exec rm {} +")),
        ])

    def test_c1_bare_rules_directory_in_inline_and_dotnet_code(self):
        self.check([
            ("deny", shell("python -c \"import shutil; shutil.rmtree('rules')\"")),
            ("deny", shell("python -c \"import os; os.rename('rules','x')\"")),
            ("deny", shell("python -c \"import shutil; shutil.move('rules','x')\"")),
            ("deny", shell("python -c \"import os; os.replace('x','rules')\"")),
            ("deny", shell("python -c \"import os; os.rmdir('rules')\"")),
            ("deny", shell("python -c \"from pathlib import Path; Path('rules').rename('x')\"")),
            ("deny", shell("node -e \"require('fs').renameSync('rules','x')\"")),
            ("deny", shell("node -e \"const fs=require('fs'); fs.rmdirSync('rules',{recursive:true})\"")),
            ("deny", shell("[System.IO.Directory]::Move('rules', 'x')", "PowerShell")),
            ("deny", shell("(Get-Item rules).Delete($true)", "PowerShell")),
            ("deny", shell("(gi rules).Delete($true)", "PowerShell")),
            ("deny", shell("(Get-Item rules).MoveTo('x')", "PowerShell")),
            ("deny", shell("python -c \"import shutil; shutil.rmtree('%s/rules')\"" % ROOT_FWD)),
            ("none", shell("python -c \"import shutil; shutil.rmtree('build')\"")),
            ("none", shell("python -c \"print(open('rules/security.md').read())\"")),
            ("none", shell("python -c \"import os; os.rename('rules.txt','x.txt')\"")),
            ("none", shell("[System.IO.Directory]::Move('build', 'x')", "PowerShell")),
            ("none", shell("(Get-Item build).Delete($true)", "PowerShell")),
        ])

    def test_c1_more_inline_write_apis(self):
        self.check([
            ("deny", shell("python -c \"from pathlib import Path; Path('.claude/hooks/guard.py').rename('x')\"")),
            ("deny", shell("python -c \"from pathlib import Path; Path('.claude/hooks/guard.py').replace('x')\"")),
            ("deny", shell("python -c \"from pathlib import Path; Path('.claude/hooks').rmdir()\"")),
            ("deny", shell("python -c \"import os; os.truncate('.claude/hooks/guard.py', 0)\"")),
            ("deny", shell("node -e \"require('fs').rm('.claude',{recursive:true},()=>{})\"")),
            ("deny", shell("node -e \"require('fs').promises.rm('.claude',{recursive:true})\"")),
            ("deny", shell("node -e \"require('fs').rmdirSync('.claude',{recursive:true})\"")),
            ("deny", shell("node -e \"require('fs').rename('.claude/hooks','x',()=>{})\"")),
            ("deny", shell("node -e \"require('fs').truncateSync('.claude/hooks/guard.py')\"")),
            ("deny", shell("node -e \"require('fs').cpSync('/tmp/x','.claude',{recursive:true})\"")),
            ("deny", shell("node -e \"require('fs').cpSync('/tmp/x','rules',{recursive:true})\"")),
            ("none", shell("python -c \"print('a.b'.replace('a','b'))\"")),
            ("none", shell("python -c \"from pathlib import Path; Path('build/x').rename('build/y')\"")),
            ("none", shell("node -e \"require('fs').cpSync('/tmp/x','build',{recursive:true})\"")),
        ])

    def test_c1_inline_code_running_a_literal_delete_command(self):
        self.check([
            ("deny", shell("python -c \"import os; os.system('rm -rf .claude')\"")),
            ("deny", shell("python -c \"import subprocess; subprocess.run(['rm','-rf','.claude'])\"")),
            ("deny", shell("python -c \"import subprocess; subprocess.run('rm -rf .claude', shell=True)\"")),
            ("deny", shell("node -e \"require('child_process').execSync('rm -rf .claude')\"")),
            ("deny", shell("node -e \"require('child_process').spawnSync('rm', ['-rf', 'rules'])\"")),
            ("none", shell("python -c \"import subprocess; subprocess.run(['git','status'])\"")),
            ("none", shell("python -c \"import os; os.system('rm -rf build')\"")),
            ("none", shell("node -e \"require('child_process').execSync('go test ./...')\"")),
        ])

    def test_c1_powershell_pipeline_targets(self):
        ps = "PowerShell"
        self.check([
            ("deny", shell("Get-Item .claude\\hooks\\guard.py | Remove-Item", ps)),
            ("deny", shell("Get-Item .claude\\hooks\\guard.py | Rename-Item -NewName x", ps)),
            ("deny", shell("Get-Item .claude\\hooks\\guard.py | Move-Item -Destination C:\\tmp", ps)),
            ("deny", shell("Get-Item rules | Rename-Item -NewName x", ps)),
            ("deny", shell("Get-Item rules | Move-Item -Destination C:\\tmp", ps)),
            ("deny", shell("'rules' | Rename-Item -NewName x", ps)),
            ("deny", shell("Get-ChildItem -Recurse .claude | Remove-Item -Force", ps)),
            ("deny", shell("gci .claude -r | ri -fo", ps)),
            ("deny", shell("Get-ChildItem .claude -Recurse -File | Clear-Content", ps)),
            ("deny", shell("Get-Item rules\\security.md | Clear-Content", ps)),
            ("deny", shell("Get-Item .claude\\hooks\\guard.py | Set-Content -Value x", ps)),
            ("deny", shell("Get-Item .claude | Remove-Item -Recurse", ps)),
            ("deny", shell("'.claude' | Remove-Item -Recurse", ps)),
            ("deny", shell("Remove-Item -Recurse -Force -Path (Resolve-Path .claude)", ps)),
            ("deny", shell("Get-ChildItem .claude | ForEach-Object { Remove-Item $_.FullName -Recurse -Force }", ps)),
            ("deny", shell("echo .claude/hooks/guard.py | xargs rm")),
            ("none", shell("Get-ChildItem build -Recurse -File | Remove-Item -Force", ps)),
            ("none", shell("Get-Content rules\\security.md | Set-Content C:\\tmp\\x.md", ps)),
            ("none", shell("Get-Item .claude\\settings.json | Copy-Item -Destination C:\\tmp", ps)),
            ("none", shell("Get-ChildItem .claude -Recurse | Measure-Object", ps)),
            ("none", shell("Get-Content .claude\\hooks\\guard.py | Select-String deny", ps)),
            ("none", shell("git ls-files .claude | wc -l")),
            ("none", shell("cat .claude/settings.json | tee /tmp/backup.json")),
        ])

    def test_c2_globs_in_the_first_component(self):
        ps = "PowerShell"
        self.check([
            ("deny", shell("mv .cl* /tmp")),
            ("deny", shell("mv .clau?e /tmp")),
            ("deny", shell("mv .[c]laude /tmp")),
            ("deny", shell("mv rul* /tmp")),
            ("deny", shell("mv [r]ules /tmp")),
            ("deny", shell("mv r?les x")),
            ("deny", shell("rm r*/security.md")),
            ("deny", shell("rm */security.md")),
            ("deny", shell("rm .cl*/hooks/guard.py")),
            ("deny", shell("rm ?claude/hooks/guard.py")),
            ("deny", shell("cp /tmp/x .cl*/hooks/guard.py")),
            ("deny", shell("cp /tmp/x r*/security.md")),
            ("deny", shell("echo x > r*/security.md")),
            ("deny", shell("echo x > .cla?de/settings.json")),
            ("deny", shell("echo x | tee .cla?de/settings.json")),
            ("deny", shell("echo x | tee r?les/security.md")),
            ("deny", shell("sed -i s/a/b/ */security.md")),
            ("deny", shell("sed -i s/a/b/ **/*.md")),
            ("deny", shell("sed -i s/a/b/ r*/*.md")),
            ("deny", shell("sed -i s/a/b/ .c*/rules/*.md")),
            ("deny", shell("truncate -s0 r*/security.md")),
            ("deny", shell("touch .cl*/hooks/guard.py")),
            ("deny", shell("cd .cl* && rm -rf hooks")),
            ("deny", shell("Move-Item .cl* C:\\tmp", ps)),
            ("deny", shell("Move-Item rul* C:\\tmp", ps)),
            ("deny", shell("Rename-Item r?les x", ps)),
            ("deny", shell("Remove-Item .cl*\\hooks\\guard.py", ps)),
            ("deny", shell("Remove-Item r*\\security.md", ps)),
            ("deny", shell("Set-Content -Path r*\\security.md -Value x", ps)),
            ("deny", shell("Clear-Content r*\\security.md", ps)),
            ("deny", shell("Copy-Item C:\\tmp\\x r*\\security.md", ps)),
            ("deny", shell("'x' > r*\\security.md", ps)),
            ("deny", shell("'x' | Out-File r*\\security.md", ps)),
            ("deny", shell("'x' | Set-Content .cl*\\settings.json", ps)),
            ("deny", shell("Set-Content -Path */security.md -Value x", ps)),
            ("none", shell("mv build* /tmp")),
            ("none", shell("rm -f *.log")),
            ("none", shell("rm -rf build/*")),
            ("none", shell("sed -i s/a/b/ docs/*.md")),
            ("none", shell("cat r*/security.md")),
            ("none", shell("ls .cl*")),
            ("none", shell("Remove-Item build*\\x.txt", ps)),
            ("none", shell("Get-Content r*\\security.md", ps)),
        ])

    def test_c4_sort_and_uniq_options(self):
        self.check([
            ("deny", shell("sort -uo rules/security.md x")),
            ("deny", shell("sort -ro .claude/hooks/guard.py x")),
            ("deny", shell("sort -uorules/security.md x")),
            ("deny", shell("sort --out=rules/security.md x")),
            ("deny", shell("uniq -f 1 x rules/security.md")),
            ("deny", shell("uniq -s 2 x rules/security.md")),
            ("deny", shell("uniq -w 3 x rules/security.md")),
            ("deny", shell("uniq --skip-fields 1 x rules/security.md")),
            ("none", shell("sort -uo build/out.txt x")),
            ("none", shell("sort -u rules/security.md")),
            ("none", shell("uniq -f 1 x build/out.txt")),
            ("none", shell("uniq -f 1 rules/security.md")),
        ])

    def test_c4_decompressors_write_the_name_without_its_suffix(self):
        self.check([
            ("deny", shell("gunzip -f rules/security.md.gz")),
            ("deny", shell("gunzip -f .claude/settings.json.gz")),
            ("deny", shell("gunzip -f .claude/rules/trading-safety-code.md.gz")),
            ("deny", shell("xz -d -f rules/security.md.xz")),
            ("deny", shell("bzip2 -d -f rules/security.md.bz2")),
            ("deny", shell("zstd -d -f rules/security.md.zst")),
            ("deny", shell("zstd -d x.zst --output-file=rules/security.md")),
            ("deny", shell("zstd -d x.zst -o rules/security.md")),
            ("none", shell("gunzip -f build/x.log.gz")),
            ("none", shell("gunzip -c rules/security.md.gz")),
            ("none", shell("zstd -d build/x.zst -o build/x")),
            ("none", shell("xz -l rules/security.md.xz")),
        ])

    def test_c4_unzip_cluster_and_awk_include(self):
        self.check([
            ("deny", shell("unzip -od .claude x.zip")),
            ("deny", shell("gawk --include=inplace '{print}' rules/security.md")),
            ("deny", shell("gawk -i inplace.awk '{print}' rules/security.md")),
            ("deny", shell("gawk -iinplace '{print}' rules/security.md")),
            ("none", shell("unzip -od build x.zip")),
            ("none", shell("gawk -i inplace '{print}' build/x.txt")),
            ("none", shell("gawk '{print}' rules/security.md")),
        ])

    def test_c4_output_options_in_equals_or_prefix_form(self):
        self.check([
            ("deny", shell("patch --output=.claude/hooks/guard.py a x.diff")),
            ("deny", shell("patch -o.claude/hooks/guard.py a x.diff")),
            ("deny", shell("csplit -f .claude/hooks/g x 3")),
            ("deny", shell("csplit --prefix=.claude/hooks/g x 3")),
            ("deny", shell("cd .claude/hooks && csplit x 3")),
            ("none", shell("patch --output=build/out a x.diff")),
            ("none", shell("csplit -f build/part x 3")),
            ("none", shell("csplit x 3")),
        ])

    def test_c4_download_tools_write_files(self):
        self.check([
            ("deny", shell("curl -o rules/security.md https://example.com/x")),
            ("deny", shell("curl --output .claude/hooks/guard.py https://example.com/x")),
            ("deny", shell("curl -so .claude/hooks/guard.py https://example.com/x")),
            ("deny", shell("curl https://example.com/x -o.claude/hooks/guard.py")),
            ("deny", shell("wget -O rules/security.md https://example.com/x")),
            ("deny", shell("wget -qO rules/security.md https://example.com/x")),
            ("deny", shell("wget --output-document=.claude/hooks/guard.py https://example.com/x")),
            ("deny", shell("wget -P .claude/hooks https://example.com/guard.py")),
            ("deny", shell("wget --directory-prefix=rules https://example.com/security.md")),
            ("deny", shell("cd .claude/hooks && curl -O https://example.com/guard.py")),
            ("deny", shell("Invoke-WebRequest https://example.com/x -OutFile rules\\security.md", "PowerShell")),
            ("none", shell("curl -o build/x.html https://example.com/x")),
            ("none", shell("curl -s https://example.com/x")),
            ("none", shell("curl -so /dev/null https://example.com/x")),
            ("none", shell("wget -O build/x https://example.com/x")),
            ("none", shell("wget -qO- https://example.com/x")),
            ("none", shell("wget -P build https://example.com/x")),
            ("none", shell("Invoke-WebRequest https://example.com/x -OutFile build\\x.html", "PowerShell")),
        ])

    def test_variants_found_while_fixing(self):
        ps = "PowerShell"
        self.check([
            # Words after a closing ) still belong to the command that holds the subexpression.
            ("deny", shell("mv $(true) .claude /tmp")),
            ("deny", shell("cp <(echo x) .claude/hooks/guard.py")),
            ("deny", shell("rm -rf $(true) .claude")),
            ("deny", shell("rm -rf $(echo .claude)")),
            ("deny", shell("Remove-Item (Get-Item x) .claude -Recurse", ps)),
            # Directory options of other wrappers, and a relative step into .claude after an unknown directory.
            ("deny", shell("env -iC .claude rm -rf hooks")),
            ("deny", shell("sudo -D .claude rm -rf hooks")),
            ("deny", shell("Start-Process cmd -ArgumentList '/c rd /s /q hooks' -WorkingDirectory .claude", ps)),
            ("deny", shell("cd $X && cd .claude && rm -rf hooks")),
            # Extraction or tree copies into the current directory, the home directory or the repository root.
            ("deny", shell("python -c \"import tarfile; tarfile.open('x.tar').extractall()\"")),
            ("deny", shell("python -c \"import tarfile; tarfile.open('x.tar').extractall('.')\"")),
            ("deny", shell("xcopy /s /e /y C:\\tmp\\x .", ps)),
            ("deny", shell("robocopy C:\\tmp\\x . /mir", ps)),
            ("deny", shell("cd ~ && tar -xf /tmp/x.tar")),
            ("deny", shell("tar -xf x.tar -C ~")),
            ("deny", shell("7z x x.7z")),
            ("none", shell("echo $(date) > build/x.txt")),
            ("none", shell("rm -f x; (cd .claude && ls)")),
            ("none", shell("env -uSHELL ls")),
            ("none", shell("python -c \"import tarfile; tarfile.open('x.tar').extractall('build')\"")),
            ("none", shell("python - <<'EOF'\nimport json\nwith open('build/out.json','w') as f:\n    json.dump({'rules': 1}, f)\nEOF")),
            ("none", shell("robocopy C:\\tmp\\x build /mir", ps)),
            ("none", shell("tar -xf x.tar -C ~/Downloads/x")),
            ("none", shell("7z x x.7z -obuild")),
            ("none", shell("pushd .claude && cd /tmp && popd && rm -rf build")),
        ])

    def test_c4_redirect_to_a_word_after_ampersand(self):
        self.check([
            ("deny", shell("echo x >&rules/security.md")),
            ("deny", shell("echo x >& .claude/hooks/guard.py")),
            ("none", shell("echo x >&2")),
            ("none", shell("echo x >& 2")),
            ("none", shell("echo x 2>&1 | cat")),
            ("none", shell("ls >&build/out.txt")),
        ])


class RoundFiveImplementerTests(GuardCase):
    mode_args = ("--mode", "implementer")

    def test_c4_download_tools_in_implementer_mode(self):
        self.check([
            ("deny", shell("curl -o rules/security.md https://example.com/x")),
            ("deny", shell("wget -O .claude/hooks/guard.py https://example.com/x")),
            ("deny", shell("cd .claude && bash -c 'rm -rf hooks'")),
            ("none", shell("curl -o build/x.html https://example.com/x")),
        ])


class RoundFiveReviewerTests(GuardCase):
    mode_args = ("--mode", "reviewer")

    def test_reviewer_round_five_writes_and_reads(self):
        self.check([
            ("deny", shell("echo x >&notes.txt")),
            ("deny", shell("python -c \"from pathlib import Path; Path('a').rename('b')\"")),
            ("deny", shell("python -c \"import os; os.system('rm -rf build')\"")),
            ("deny", shell("Get-Item x.txt | Remove-Item", "PowerShell")),
            ("none", shell("echo x >&2")),
            ("none", shell("python -c \"print('a.b'.replace('a','b'))\"")),
            ("none", shell("python -c \"import subprocess; subprocess.run(['git','status'])\"")),
            ("none", shell("find tools -name '*.py' -exec grep -l TODO {} +")),
        ])


class ReduceOnlyUnaffectedByBypassFixTests(GuardCase):
    def test_reduce_only_still_fast_pathed_and_never_denied(self):
        # A directory change or extra tokens in front must not turn a reduce-only command into a deny.
        self.check([
            ("allow", shell("./broker.cmd kill-switch --context workspace/context/paper.yaml --action activate --reason stop")),
            ("none", shell("cd '%s' && ./broker.cmd kill-switch --context x --action activate --reason stop" % ROOT_FWD)),
            ("none", shell("gzip -l report.gz && ./broker.cmd positions --context x")),
        ])


class LatencyMeasurementTests(unittest.TestCase):
    """The 1.0 s budget is checked against the fastest of three runs of the hook process's own CPU time."""

    def test_budget_uses_the_fastest_of_three_runs(self):
        global _measure_hook
        real = _measure_hook
        calls = []

        def fake(samples):
            def measure(command, data, env):
                calls.append(command)
                return samples[len(calls) - 1]
            return measure

        try:
            _measure_hook = fake([("r1", 3.0), ("r2", 1.4), ("r3", 1.2)])
            result, best = run_hook(GUARD, b"{}")
            self.assertEqual((result, best, len(calls)), ("r3", 1.2, 3))
            calls.clear()
            _measure_hook = fake([("r1", 2.5), ("r2", 0.4), ("r3", 9.0)])
            result, best = run_hook(GUARD, b"{}")
            self.assertEqual((best, len(calls)), (0.4, 2))
        finally:
            _measure_hook = real

    def test_cpu_time_is_measured_on_this_platform(self):
        busy = "import time\nend = time.process_time() + 0.3\nwhile time.process_time() < end:\n    pass\n"
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp, "busy.py")
            script.write_text(busy, encoding="utf-8")
            started = time.perf_counter()
            result, cost = _measure_hook([sys.executable, "-I", "-B", str(script)], b"", hook_env())
            wall = time.perf_counter() - started
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertGreaterEqual(cost, 0.25)
        self.assertLessEqual(cost, wall + 0.05)


class ProtocolTests(unittest.TestCase):
    def test_malformed_json_g0_fallback_requires_a_shell_tool(self):
        for raw, expected in (
            (b'{"tool_name":"Write","tool_input":{"file_path":".claude/settings.json","content":"{}","command":"./broker.cmd health"', 2),
            (b'{"tool_input": {"command": "./broker.cmd health"', 2),
            (b'{"tool_name": "PowerShell", "tool_input": {"command": ".\\\\broker.cmd health"', 0),
        ):
            with self.subTest(raw=raw):
                result, _ = run_hook(GUARD, raw)
                self.assertEqual(result.returncode, expected, result.stderr)

    def test_monitor_without_command_or_ws_fails_closed(self):
        result, _ = run_hook(GUARD, payload("Monitor", {"description": "d", "timeout_ms": 1000}))
        self.assertEqual(result.returncode, 2)

    def test_malformed_stdin_fails_closed(self):
        for raw in (b"", b"not json", b"[]", b'{"tool_input": {}}', b'{"tool_name": "Bash", "tool_input": "x"}',
                    b'{"tool_name": "Bash", "tool_input": {}}', b'{"tool_name": "Write", "tool_input": {"file_path": 3}}'):
            with self.subTest(raw=raw):
                result, _ = run_hook(GUARD, raw)
                self.assertEqual(result.returncode, 2)
                self.assertIn(b"aiql-guard", result.stderr)

    def test_unknown_mode_fails_closed(self):
        result, _ = run_hook(GUARD, payload("Read", {"file_path": "a"}), ("--mode", "root"))
        self.assertEqual(result.returncode, 2)

    def test_invalid_utf8_is_inspected_not_crashed(self):
        raw = b'{"tool_name": "Bash", "tool_input": {"command": "echo \xff\xfe ok"}, "cwd": "."}'
        result, _ = run_hook(GUARD, raw)
        self.assertEqual(decision_of(result), "none")

    def test_unknown_tool_fails_closed(self):
        for tool, tool_input in (("TodoWrite", {"todos": []}), ("Foo", {"anything": 1}),
                                 ("bash", {"command": "cat ~/.aws/credentials"}), ("WebFetch", {"url": "https://x"})):
            with self.subTest(tool=tool):
                result, _ = run_hook(GUARD, payload(tool, tool_input))
                self.assertEqual(result.returncode, 2)
                self.assertIn(b"aiql-guard", result.stderr)

    def test_ask_output_shape(self):
        result, _ = run_hook(GUARD, payload("Bash", {"command": "gh pr merge 1"}))
        data = json.loads(result.stdout.decode("utf-8"))["hookSpecificOutput"]
        self.assertEqual(data["hookEventName"], "PreToolUse")
        self.assertEqual(data["permissionDecision"], "ask")
        self.assertTrue(data["permissionDecisionReason"])

    def test_large_inputs_stay_within_latency(self):
        big_content = ("normal text line with tx-taiex-tpex-relative-risk-appetite\n" * 20000)
        result, elapsed = run_hook(GUARD, payload("Write", {"file_path": p("docs", "big.md"), "content": big_content}))
        self.assertEqual(decision_of(result), "none")
        self.assertLess(elapsed, LATENCY_LIMIT_SECONDS)
        big_command = "echo " + " ".join("arg%d" % i for i in range(6000))
        result, elapsed = run_hook(GUARD, payload("Bash", {"command": big_command}))
        self.assertEqual(decision_of(result), "none")
        self.assertLess(elapsed, LATENCY_LIMIT_SECONDS)


class CommitGateTests(unittest.TestCase):
    def test_non_git_commands_exit_immediately(self):
        for command in ("ls -la", "./broker.cmd kill-switch --context x --action activate --reason 停損", "git status"):
            with self.subTest(command=command):
                result, elapsed = run_hook(COMMIT_GATE, payload("Bash", {"command": command}))
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stdout, b"")
                self.assertLess(elapsed, LATENCY_LIMIT_SECONDS)

    def test_oversized_git_command_exits_immediately(self):
        result, elapsed = run_hook(COMMIT_GATE, payload("Bash", {"command": "git commit -m " + "a" * 2_000_000}))
        self.assertEqual(result.returncode, 0)
        self.assertLess(elapsed, LATENCY_LIMIT_SECONDS * 2)

    def test_gate_fails_open_on_garbage(self):
        for raw in (b"", b"\xff\xfe", b"git commit {not json", b'{"tool_name": "Bash", "tool_input": {"command": 5}} git commit'):
            with self.subTest(raw=raw):
                result, _ = run_hook(COMMIT_GATE, raw)
                self.assertEqual(result.returncode, 0)

    @unittest.skipUnless(shutil.which("git"), "git is required")
    def test_staged_secret_blocks_commit_and_clean_commit_passes(self):
        tmp = tempfile.mkdtemp()
        try:
            env = dict(os.environ)
            subprocess.run(["git", "init", "-q"], cwd=tmp, check=True, env=env)
            Path(tmp, "clean.txt").write_text("hello\n", encoding="utf-8")
            subprocess.run(["git", "add", "clean.txt"], cwd=tmp, check=True, env=env)
            clean, _ = run_hook(COMMIT_GATE, payload("Bash", {"command": "git commit -m clean"}, cwd=tmp), env=hook_env(CLAUDE_PROJECT_DIR=tmp), retries=0)
            self.assertEqual(clean.returncode, 0, clean.stderr)
            Path(tmp, "leak.txt").write_text("key " + AWS_KEY + "\n", encoding="utf-8")
            subprocess.run(["git", "add", "leak.txt"], cwd=tmp, check=True, env=env)
            leak, _ = run_hook(COMMIT_GATE, payload("PowerShell", {"command": "git commit -m 'add notes'"}, cwd=tmp), env=hook_env(CLAUDE_PROJECT_DIR=tmp), retries=0)
            self.assertEqual(leak.returncode, 2)
            self.assertIn(b"ERROR commit-gate: leak.txt", leak.stderr)
            self.assertNotIn(AWS_KEY.encode(), leak.stderr)
            self.assertLessEqual(len(leak.stderr.decode("utf-8").splitlines()), 20)
            via_monitor, _ = run_hook(COMMIT_GATE, payload("Monitor", {"command": "git commit -m notes", "description": "d", "timeout_ms": 1000}, cwd=tmp),
                                      env=hook_env(CLAUDE_PROJECT_DIR=tmp), retries=0)
            self.assertEqual(via_monitor.returncode, 2)
            continued, _ = run_hook(COMMIT_GATE, payload("Bash", {"command": "git commit" + BS_NL + "-m notes"}, cwd=tmp), env=hook_env(CLAUDE_PROJECT_DIR=tmp), retries=0)
            self.assertEqual(continued.returncode, 2)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    @unittest.skipUnless(shutil.which("git"), "git is required")
    def test_r3_c3_terminal_tool_and_assigned_commits_are_gated(self):
        tmp = tempfile.mkdtemp()
        try:
            env = dict(os.environ)
            subprocess.run(["git", "init", "-q"], cwd=tmp, check=True, env=env)
            Path(tmp, "leak.txt").write_text("key " + AWS_KEY + "\n", encoding="utf-8")
            subprocess.run(["git", "add", "leak.txt"], cwd=tmp, check=True, env=env)
            gate_env = hook_env(CLAUDE_PROJECT_DIR=tmp)
            for tool, tool_input in (
                (TERMINAL, {"command": "git commit -am wip", "title": "t"}),
                (TERMINAL, {"command": "$null = git commit -m wip", "title": "t", "cwd": tmp}),
                ("PowerShell", {"command": "$out = git commit -m 'add notes'"}),
            ):
                with self.subTest(tool=tool, command=tool_input["command"]):
                    result, _ = run_hook(COMMIT_GATE, payload(tool, tool_input, cwd=tmp), env=gate_env, retries=0)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn(b"ERROR commit-gate: leak.txt", result.stderr)
            idle, elapsed = run_hook(COMMIT_GATE, payload(TERMINAL, {"command": "Get-ChildItem", "title": "t"}, cwd=tmp), env=gate_env)
            self.assertEqual(idle.returncode, 0)
            self.assertEqual(idle.stdout, b"")
            self.assertLess(elapsed, LATENCY_LIMIT_SECONDS)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
