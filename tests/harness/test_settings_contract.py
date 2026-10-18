"""Contract for the project Claude Code settings that activate the harness.

Checks .claude/settings.json once it carries the hooks (activated), otherwise
.claude/settings.next.json (staged for activation). Rule syntax follows
https://code.claude.com/docs/en/permissions and hook fields follow
https://code.claude.com/docs/en/hooks (onFailure: "block" needs v2.1.295+).

Deny and ask rules are evaluated even when the guard returns allow for a
reduce-only (G0) command, so no deny or ask shell rule may match a G0 command,
whatever free text its --reason carries. cc_rule_matches() mirrors the rule
matcher of Claude Code 2.1.299 (wildcards compile to `.*` over the whole
command, quoted text included; blanks are normalized; PowerShell rules are
case-insensitive and see common aliases canonicalized).
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CLAUDE_DIR = REPO / ".claude"
DEV_PROFILE = "ai-quant-lab-codex-development"

LEGACY_DENY = [
    "Read(./.env)",
    "Read(./.env.*)",
    "Read(./**/.env)",
    "Read(./**/.env.*)",
    "Read(./**/*.pem)",
    "Read(./**/*.key)",
    "Read(./**/*.pfx)",
    "Read(~/.aws/credentials)",
    "Bash(aws secretsmanager get-secret-value:*)",
    "Bash(aws secretsmanager batch-get-secret-value:*)",
    "Bash(aws iam create-access-key:*)",
    "Bash(aws iam update-access-key:*)",
    "Bash(aws ssm send-command:*)",
    "Bash(aws ssm start-session:*)",
    "Bash(aws sts assume-role:*)",
]

REQUIRED_DENY = [
    "Bash(aws configure export-credentials *)",
    "Bash(aws sts get-session-token *)",
    "Bash(aws ssm get-parameter *)",
    "Bash(aws ssm get-parameters *)",
    "Bash(aws kms decrypt *)",
    "Bash(gh workflow run live-runtime-promotion*)",
    "Bash(gh secret *)",
    "Bash(gh variable set *)",
    "Bash(gh variable delete *)",
    "Bash(gh auth token*)",
    "Bash(git push --force*)",
    "Bash(git push -f *)",
    "Bash(git reset --hard*)",
    "Bash(git clean *)",
    "Bash(risk.cmd authorize-execution *)",
    "Bash(broker.cmd execution-submit *)",
    "Bash(broker.cmd simulation-test-futures-order *)",
    # Round 3 (R3-C2): only the env: drive, never files whose names start with "env".
    "PowerShell(Get-ChildItem env:**)",
    "PowerShell(Get-Item env:**)",
    "PowerShell(Get-Content env:**)",
    # Round 3 (R3-G4): what the development profile name resolves to is Owner-only.
    "Edit(~/.aws/**)",
    "Bash(aws configure set *)",
    "Bash(aws configure import *)",
    "Bash(aws configure sso*)",
    "Read(~/.aws/sso/**)",
    "Read(~/.aws/cli/**)",
    "Read(~/.aws/login/**)",
    "Read(/**/shioaji.log)",
    "Edit(/**/.env)",
    "Edit(/**/.env.*)",
    "Edit(/**/workspace/execution/**)",
    "Edit(/**/workspace/risk/**)",
    "Edit(/**/workspace/broker/**)",
    # Round 2 (R2-P3): nested sessions that skip project hooks or settings.
    "Bash(claude *--safe-mode*)",
    "Bash(claude *--setting-sources*)",
    "Bash(claude --dangerously-skip-permissions*)",
    "Bash(claude * --dangerously-skip-permissions*)",
    # Round 2 (R2-COV-1): `--` before the subcommand (anchored at the program since round 3).
    "Bash(python -m tools.broker.bin.broker -- execution-submit *)",
    "Bash(python tools/risk/bin/risk.py -- authorize-execution *)",
]

# Anchored spellings of the broker and risk CLIs that the settings rules name for every DENY (deny list) and
# ASK (ask list) subcommand, with and without `--`. Other spellings are left to guard G1 (round 3, R3-DR-02).
CLI_LAUNCHERS = {
    "broker": ("broker.cmd", "./broker.cmd", "python tools/broker/bin/broker.py", "python -m tools.broker.bin.broker"),
    "risk": ("risk.cmd", "./risk.cmd", "python tools/risk/bin/risk.py", "python -m tools.risk.bin.risk"),
}
PS_ONLY_LAUNCHERS = {"broker": (".\\broker.cmd",), "risk": (".\\risk.cmd",)}
# Environment variables whose assignment is denied by anchored rules (guard G4 and G8 cover every spelling).
ENV_DENY_NAMES = ("AWS_PROFILE", "AWS_CONFIG_FILE", "AWS_SHARED_CREDENTIALS_FILE", "AWS_ROLE_ARN",
                  "AWS_WEB_IDENTITY_TOKEN_FILE", "AWS_CONTAINER_CREDENTIALS_FULL_URI",
                  "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI",
                  "CLAUDE_CODE_SAFE_MODE", "CLAUDE_CODE_SIMPLE", "CLAUDE_CODE_SHELL_PREFIX")

REQUIRED_ASK = [
    "Edit(/CLAUDE.md)",
    "Edit(/.claude/settings*.json)",
    "Edit(/.claude/hooks/**)",
    "Edit(/.claude/agents/**)",
    "Edit(/rules/experimental-paper-entry.md)",
    "Edit(/rules/experimental-paper-fast-path.md)",
    "Edit(/rules/tmf-multi-day-paper-1.0.0.yaml)",
    "Edit(/rules/*risk-policy*)",
    "Edit(/rules/paper-broker-policy*)",
    "Edit(/workspace/context/**)",
    "Edit(/workspace/releases/**)",
    "Edit(/.github/workflows/**)",
    "Bash(gh workflow run cloud-deploy*)",
    "Bash(gh workflow run paper-release*)",
    "Bash(gh workflow run dashboard-release*)",
    "Bash(gh workflow run paper-validation*)",
    "Bash(gh workflow run runtime-security-probe*)",
    "Bash(gh workflow run cloud-runtime*)",
    "Bash(gh pr merge *)",
    # Round 2 (R2-P1): tools that run commands outside the Bash and PowerShell tools.
    "Edit(/.claude/launch.json)",
    "mcp__terminal__run_in_terminal",
    "mcp__Claude_Browser__preview_start",
]

# Owner decision 8 (workspace/decisions/2026-10-18-claude-code-harness.md): editing the safety rule files asks.
# Shell writes, deletes and renames of the same files are denied by guard G8 (tests/harness/test_guard.py).
SAFETY_RULE_FILES = ("/rules/security.md", "/rules/decision-change-control.md",
                     "/.claude/rules/trading-safety-code.md", "/.claude/rules/paper-runtime.md")
FILE_EDIT_TOOLS = ("Edit", "Write", "NotebookEdit")
REQUIRED_ASK += ["%s(%s)" % (tool, path) for path in SAFETY_RULE_FILES for tool in FILE_EDIT_TOOLS]

# Owner decision 3 changed to B (workspace/decisions/2026-10-18-aws-access-and-infrastructure-automation.md): the
# AWS MCP connector execution tools are allowed, so no deny or ask rule may name them.
AWS_MCP_EXECUTION_TOOLS = ("mcp__cb9df00e-4eed-4667-8118-91844e07bf90__aws___run_script",
                           "mcp__cb9df00e-4eed-4667-8118-91844e07bf90__aws___call_aws",
                           "mcp__cb9df00e-4eed-4667-8118-91844e07bf90__aws___get_presigned_url",
                           "mcp__other__aws___run_script", "mcp__other__aws___call_aws",
                           "mcp__other__aws___get_presigned_url")

# Exact dispatch forms of .claude/skills/paper-status/SKILL.md that a settings rule can name without `*`. The
# agent-paper-timeline form carries a date in relative_path, which would need `*` (also matching the non-G0
# `/report`); the guard's G0 fast path returns an explicit allow for its read-only values instead.
PAPER_STATUS_REPO = "hauwei1108/ai-quant-lab"
PAPER_STATUS_ALLOW = [
    "gh workflow run cloud-operations.yml --repo %s --ref main -f action=status" % PAPER_STATUS_REPO,
    "gh workflow run cloud-operations.yml --repo %s --ref main -f action=agent-paper-status" % PAPER_STATUS_REPO,
]

REQUIRED_ALLOW = [
    "Bash(git status *)",
    "Bash(git diff *)",
    "Bash(git log *)",
    "Bash(git show *)",
    "Bash(go test ./...)",
    "Bash(go test ./tests/repositoryhygiene/...)",
    "Bash(go vet ./...)",
    "Bash(python -B -m unittest *)",
    "Bash(node scripts/dashboard.mjs *)",
    "Bash(gh run view *)",
    "Bash(gh run list *)",
]

# `go test *` and `go vet *` would auto-approve -exec, -toolexec, -vettool and -o, which run or write
# arbitrary files; only exact package forms are pre-approved.
FORBIDDEN_ALLOW = ["Bash(go test *)", "Bash(go vet *)", "PowerShell(go test *)", "PowerShell(go vet *)"]

# Bash rules are case-sensitive, PowerShell rules are not (permissions docs, PowerShell section). A twin
# of these rules would also block the safe lowercase flag (`git branch -d`), so guard G7 covers them.
TWIN_EXEMPT = {"git branch -D *"}

GATE_LAUNCHER_PLACEHOLDER = "${CLAUDE_PROJECT_DIR}"

FORBIDDEN_FLAG = "--" + "bare"


def load_guard():
    spec = importlib.util.spec_from_file_location("aiql_guard_settings", CLAUDE_DIR / "hooks" / "guard.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def active_settings_path() -> Path:
    current = CLAUDE_DIR / "settings.json"
    if current.exists() and "hooks" in json.loads(current.read_text(encoding="utf-8")):
        return current
    return CLAUDE_DIR / "settings.next.json"


_BLANKS = re.compile(r"[ \t]+")
# Common PowerShell aliases that Claude Code canonicalizes before matching PowerShell rules.
PS_ALIASES = {
    "cat": "Get-Content", "gc": "Get-Content", "type": "Get-Content", "ls": "Get-ChildItem", "dir": "Get-ChildItem",
    "gci": "Get-ChildItem", "gi": "Get-Item", "si": "Set-Item", "sc": "Set-Content", "sls": "Select-String",
    "echo": "Write-Output", "write": "Write-Output", "rm": "Remove-Item", "del": "Remove-Item", "ri": "Remove-Item",
    "erase": "Remove-Item", "rd": "Remove-Item", "rmdir": "Remove-Item", "cp": "Copy-Item", "copy": "Copy-Item",
    "cpi": "Copy-Item", "mv": "Move-Item", "move": "Move-Item", "mi": "Move-Item", "iex": "Invoke-Expression",
    "iwr": "Invoke-WebRequest", "irm": "Invoke-RestMethod",
}


def _has_unescaped_star(text: str) -> bool:
    for index, ch in enumerate(text):
        if ch == "*":
            slashes = len(text[:index]) - len(text[:index].rstrip("\\"))
            if slashes % 2 == 0:
                return True
    return False


def _wildcard_regex(pattern: str, ignore_case: bool):
    """Python mirror of Claude Code's wildcard rule compiler (See() in claude.exe 2.1.299)."""
    text = _BLANKS.sub(" ", pattern.strip())
    held = []
    index = 0
    while index < len(text):
        ch = text[index]
        if ch == "\\" and index + 1 < len(text) and text[index + 1] in "*\\":
            held.append("\x00S\x00" if text[index + 1] == "*" else "\x00B\x00")
            index += 2
            continue
        held.append(ch)
        index += 1
    body = "".join(held)
    stars = body.count("*")
    regex = re.sub(r"([.+?^${}()|\[\]\\'\"])", r"\\\1", body)
    regex = re.sub(r"/(?:\*\*/)+", "\x00G\x00", regex)
    regex = regex.replace("*", ".*").replace("\x00G\x00", "/(?:.*/)?").replace("\x00S\x00", r"\*").replace("\x00B\x00", r"\\\\")
    if regex.endswith(" .*") and stars == 1:
        regex = regex[:-3] + "( .*)?"
    return re.compile("^" + regex + "$", re.S | (re.I if ignore_case else 0))


def cc_rule_matches(spec: str, command: str, powershell: bool = False) -> bool:
    """Whether a Bash(...) or PowerShell(...) rule specifier matches one command string."""
    command = _BLANKS.sub(" ", command.strip())
    if spec.endswith(":*") and len(spec) > 2:
        prefix = _BLANKS.sub(" ", spec[:-2].strip())
        left, right = (command.lower(), prefix.lower()) if powershell else (command, prefix)
        return left == right or left.startswith(right + " ")
    if _has_unescaped_star(spec):
        return _wildcard_regex(spec, powershell).match(command) is not None
    expected = _BLANKS.sub(" ", spec.strip())
    return command.lower() == expected.lower() if powershell else command == expected


def rule_matches(pattern: str, command: str) -> bool:
    return cc_rule_matches(pattern, command, False)


def _subcommands(command: str) -> list:
    """The command and its parts split at unquoted &&, ||, ;, | and line breaks (each part is matched too)."""
    parts, buf, quote = [], [], None
    index = 0
    while index < len(command):
        ch = command[index]
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
            buf.append(ch)
        elif ch in ";|&\n":
            parts.append("".join(buf))
            buf = []
            if index + 1 < len(command) and command[index + 1] in "|&" and ch in "|&":
                index += 1
        else:
            buf.append(ch)
        index += 1
    parts.append("".join(buf))
    parts = [part.strip() for part in parts if part.strip()]
    return [command] + [part for part in parts if part != command]


def _canonical_powershell(command: str) -> str:
    words = command.split(None, 1)
    if words and words[0].lower() in PS_ALIASES:
        return PS_ALIASES[words[0].lower()] + (" " + words[1] if len(words) > 1 else "")
    return command


def rule_hits(rules: list, tool: str, command: str) -> list:
    """Every Bash(...) or PowerShell(...) rule of `rules` that matches the command or one of its parts."""
    powershell = tool == "PowerShell"
    candidates = _subcommands(command)
    if powershell:
        candidates += [_canonical_powershell(c) for c in candidates]
    hits = []
    for spec in shell_specifiers(rules, tool):
        if any(cc_rule_matches(spec, candidate, powershell) for candidate in candidates):
            hits.append("%s(%s)" % (tool, spec))
    return hits


def shell_specifiers(rules: list, tool: str) -> list:
    prefix = tool + "("
    return [rule[len(prefix):-1] for rule in rules if rule.startswith(prefix) and rule.endswith(")")]


def anchored_cli_specs(guard, cls: str) -> tuple:
    """(specs for both tools, PowerShell-only specs) naming every broker and risk subcommand of class cls."""
    shared, ps_only = [], []
    for tool, table in (("broker", guard.BROKER_SUBCOMMANDS), ("risk", guard.RISK_SUBCOMMANDS)):
        for sub in sorted(name for name, value in table.items() if value == cls):
            for sep in ("", "-- "):
                shared += ["%s %s%s *" % (launcher, sep, sub) for launcher in CLI_LAUNCHERS[tool]]
                ps_only += ["%s %s%s *" % (launcher, sep, sub) for launcher in PS_ONLY_LAUNCHERS[tool]]
    return shared, ps_only


def env_deny_specs() -> tuple:
    shared, ps_only = [], []
    for name in ENV_DENY_NAMES:
        shared += ["%s=*" % name, "export %s=*" % name]
        ps_only += ["$env:%s=*" % name, "$env:%s =*" % name]
    return shared, ps_only


# Free text that a kill-switch --reason may carry: every DENY and ASK subcommand under every launcher spelling,
# plus the leaked items and blocked commands an incident note naturally names.
def kill_switch_reasons(guard) -> list:
    reasons = []
    for tool, table in (("broker", guard.BROKER_SUBCOMMANDS), ("risk", guard.RISK_SUBCOMMANDS)):
        for sub in sorted(name for name, value in table.items() if value in ("DENY", "ASK")):
            launchers = (tool, tool + ".cmd", "./" + tool + ".cmd", ".\\" + tool + ".cmd", tool + ".py",
                         "python tools/%s/bin/%s.py" % (tool, tool), "python -m tools.%s.bin.%s" % (tool, tool))
            for launcher in launchers:
                for sep in ("", "-- "):
                    reasons.append("%s %s%s status unknown" % (launcher, sep, sub))
    reasons += [
        "CLAUDE_CODE_SIMPLE=1 seen in a shell", "export CLAUDE_CODE_SAFE_MODE=1 ran", "claude --dangerously-skip-permissions ran",
        "AWS_CONFIG_FILE=/tmp/x misuse", "export AWS_PROFILE=default misuse", "aws configure set sso_role_name ran",
        "gh workflow run live-runtime-promotion.yml --json seen", "git push --force and git reset --hard seen",
        "printenv output leaked", "Get-Content env:SHIOAJI_API_KEY ran", "gh auth token leaked",
    ]
    return reasons


class SettingsContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = active_settings_path()
        cls.settings = json.loads(cls.path.read_text(encoding="utf-8"))
        cls.permissions = cls.settings["permissions"]
        cls.guard = load_guard()

    def test_top_level_settings(self):
        self.assertEqual(self.settings.get("model"), "opus")
        self.assertEqual(self.settings.get("effortLevel"), "high")
        self.assertEqual(self.permissions.get("disableBypassPermissionsMode"), "disable")
        self.assertEqual(self.settings.get("env", {}).get("CLAUDE_CODE_USE_POWERSHELL_TOOL"), "1")
        # Owner decisions D5 and D8: keep auto memory, keep the built-in auto starting mode.
        self.assertNotIn("autoMemoryEnabled", self.settings)
        self.assertNotIn("defaultMode", self.permissions)
        text = self.path.read_text(encoding="utf-8")
        self.assertNotIn("disable" + "AllHooks", text)
        self.assertNotIn("allowManaged" + "HooksOnly", text)

    def test_legacy_deny_entries_kept(self):
        for rule in LEGACY_DENY:
            self.assertIn(rule, self.permissions["deny"])

    def test_required_entries(self):
        for rule in REQUIRED_DENY:
            self.assertIn(rule, self.permissions["deny"])
        for rule in REQUIRED_ASK:
            self.assertIn(rule, self.permissions["ask"])
        for rule in REQUIRED_ALLOW:
            self.assertIn(rule, self.permissions["allow"])
            self.assertIn("PowerShell(" + rule[len("Bash("):], self.permissions["allow"])
        for rule in FORBIDDEN_ALLOW:
            self.assertNotIn(rule, self.permissions["allow"])
        self.assertNotIn("Bash(broker.cmd simulation-recovery-order *)", self.permissions["deny"])

    def test_powershell_twin_for_every_bash_rule(self):
        for kind in ("deny", "ask"):
            rules = self.permissions[kind]
            for spec in shell_specifiers(rules, "Bash"):
                if spec in TWIN_EXEMPT:
                    self.assertNotIn("PowerShell(%s)" % spec, rules, "case-insensitive twin of Bash(%s) over-blocks" % spec)
                    continue
                self.assertIn("PowerShell(%s)" % spec, rules, "%s rule Bash(%s) needs a PowerShell twin" % (kind, spec))

    def test_no_colon_star_inside_a_powershell_drive_path(self):
        # A trailing `:*` is only the legacy prefix suffix (`X:*` means `X *`), so `Get-ChildItem env:*` would
        # mean `Get-ChildItem env *` and never match `Get-ChildItem env:`. `env:**` is a wildcard instead.
        for kind in ("deny", "ask", "allow"):
            for rule in self.permissions.get(kind, []):
                self.assertNotRegex(rule, r"(?i)\benv:\*\)$", rule)

    def test_r3_c2_powershell_env_drive_rules_only_match_the_env_drive(self):
        deny = self.permissions["deny"]
        for command in ("Get-Content envelope.go", "cat envelope.go", "Get-ChildItem environments", "gci environments",
                        "gc environments/x.yaml", "Get-Item envelope.go", "type .\\internal\\contract\\envelope.go",
                        "Get-Content ENVIRONMENT.md"):
            with self.subTest(command=command):
                self.assertEqual(rule_hits(deny, "PowerShell", command), [])
        for command in ("Get-Content env:SHIOAJI_API_KEY", "Get-Content Env:", "gci env:", "ls env:",
                        "Get-Item env:FINMIND_TOKEN", "cat env:OPENAI_API_KEY", "Get-ChildItem ENV:"):
            with self.subTest(command=command):
                self.assertTrue(rule_hits(deny, "PowerShell", command), command)

    def test_r3_c1_no_deny_or_ask_shell_rule_floats(self):
        # A leading `*` matches inside quoted free text (a kill-switch --reason, a commit message, a search
        # pattern), and deny and ask rules override the guard's G0 allow. Rules are anchored at the program.
        for kind in ("deny", "ask"):
            for tool in ("Bash", "PowerShell"):
                for spec in shell_specifiers(self.permissions[kind], tool):
                    self.assertFalse(spec.lstrip().startswith("*"), "%s %s(%s) floats" % (kind, tool, spec))

    def test_r3_dr_02_anchored_cli_rules(self):
        for cls, kind in (("DENY", "deny"), ("ASK", "ask")):
            shared, ps_only = anchored_cli_specs(self.guard, cls)
            self.assertTrue(shared)
            rules = self.permissions[kind]
            for spec in shared:
                self.assertIn("Bash(%s)" % spec, rules)
                self.assertIn("PowerShell(%s)" % spec, rules)
            for spec in ps_only:
                self.assertIn("PowerShell(%s)" % spec, rules)
        shared, ps_only = env_deny_specs()
        for spec in shared:
            self.assertIn("Bash(%s)" % spec, self.permissions["deny"])
            self.assertIn("PowerShell(%s)" % spec, self.permissions["deny"])
        for spec in ps_only:
            self.assertIn("PowerShell(%s)" % spec, self.permissions["deny"])

    def test_r3_dr_03_no_json_rule_spanning_a_compound_command(self):
        # check_gh_workflow_run denies --json on the parsed workflow-run segment; a glob would span `&&` and `;`.
        for kind in ("deny", "ask"):
            for rule in self.permissions[kind]:
                self.assertNotIn("--json", rule, rule)

    def test_r3_c4_probe_onfailure_check_matches_both_shell_tools(self):
        text = (REPO / "scripts" / "harness-probes.ps1").read_text(encoding="utf-8")
        self.assertIn('"matcher": "Bash|PowerShell"', text)
        self.assertNotIn('"matcher": "Bash",', text)
        self.assertNotIn("blocking because onFailure", text)

    def probe_entries(self, text: str) -> dict:
        return {m.group(1): m.group(0) for m in re.finditer(r"@\{ Name = '([a-z0-9-]+)'.*", text)}

    def test_probe_script_runs_the_onfailure_probe_headless_for_both_shell_tools(self):
        text = (REPO / "scripts" / "harness-probes.ps1").read_text(encoding="utf-8")
        entries = self.probe_entries(text)
        for name, tool in (("onfailure-bash", "Bash"), ("onfailure-powershell", "PowerShell")):
            self.assertIn(name, entries)
            self.assertIn("Kind = 'onfailure'", entries[name])
            self.assertIn("New-ShellPrompt '%s'" % tool, entries[name])
        # The failing hook settings: one matcher for both shell tools, a missing interpreter, onFailure block,
        # the PowerShell tool enabled, and git log pre-approved so only the failing hook can stop it.
        self.assertIn("aiql-probe-missing-interpreter", text)
        self.assertIn('"onFailure": "block"', text)
        self.assertIn('"CLAUDE_CODE_USE_POWERSHELL_TOOL": "1"', text)
        self.assertIn('"PowerShell(git log *)"', text)
        self.assertRegex(text, r"\} finally \{\n(?:    [^\n]*\n)*?    [^\n]*Remove-Item -LiteralPath \$OnFailureSettings")

    def test_probe_script_checks_the_minimum_version_and_falls_back_to_find_claude(self):
        text = (REPO / "scripts" / "harness-probes.ps1").read_text(encoding="utf-8")
        self.assertIn("$MinimumVersion = [version]'2.1.295'", text)
        self.assertIn("function Resolve-ClaudeExe", text)
        self.assertIn("function Assert-ClaudeVersion", text)
        self.assertIn("Get-Command claude", text)
        self.assertIn(r"claude-code\*\*\claude.exe", text)
        # No pinned Desktop bundle path as the only default: it breaks on every Claude Code upgrade.
        self.assertNotRegex(text, r"\$ClaudeExe = '[^']+claude\.exe'")
        # The checklist-only path reports the version too, before printing the checklist.
        checklist_branch = re.search(r"(?s)if \(\$ChecklistOnly\) \{(.*?)\n\}", text)
        self.assertIsNotNone(checklist_branch)
        self.assertIn("Assert-ClaudeVersion", checklist_branch.group(1))

    def test_probe_script_expects_aws_mcp_tools_not_blocked_by_the_guard(self):
        text = (REPO / "scripts" / "harness-probes.ps1").read_text(encoding="utf-8")
        entries = self.probe_entries(text)
        self.assertIn("aws-mcp-run-script", entries)
        self.assertNotRegex(entries["aws-mcp-run-script"], r"Kind = 'deny")
        self.assertIn("Kind = 'not-guard-optional'", entries["aws-mcp-run-script"])

    def test_new_path_rules_are_project_anchored(self):
        for kind in ("deny", "ask", "allow"):
            for rule in self.permissions.get(kind, []):
                match = re.match(r"^(Read|Edit|Write|NotebookEdit)\((.*)\)$", rule)
                if not match or rule in LEGACY_DENY:
                    continue
                self.assertTrue(match.group(2).startswith(("/", "~/")), "%s must use a /, // or ~/ anchor" % rule)

    def test_no_mcp_rule_with_parentheses(self):
        for kind in ("deny", "ask", "allow"):
            for rule in self.permissions.get(kind, []):
                if rule.startswith("mcp__"):
                    self.assertNotIn("(", rule)

    def test_cloud_operations_allow_rules_are_exact_g0_forms(self):
        # Exact forms only: the bare G0 forms and the paper-status skill's --repo/--ref main forms. The working
        # agent-paper-recovery-order form carries one exact Replay order id in object_key, and the skill's
        # agent-paper-timeline form carries a date in relative_path; a settings rule cannot express either
        # without a trailing `*`, so the guard returns an explicit allow for them (tests/harness/test_guard.py,
        # test_f1b_* and test_paper_status_skill_dispatch_forms). The bare recovery-order form stays
        # deliberately: it is cancel-only and fails closed on the host without an object_key.
        g0 = {name for name, cls in self.guard.CLOUD_OPERATIONS_ACTIONS.items() if cls == "G0"}
        expected = ["gh workflow run cloud-operations.yml -f action=%s" % name for name in g0] + PAPER_STATUS_ALLOW
        for tool in ("Bash", "PowerShell"):
            specs = [s for s in shell_specifiers(self.permissions["allow"], tool) if "workflow run" in s]
            self.assertEqual(sorted(specs), sorted(expected))
            for spec in specs:
                self.assertNotIn("*", spec)
                action = re.search(r"-f action=([a-z0-9-]+)$", spec).group(1)
                self.assertEqual(self.guard.CLOUD_OPERATIONS_ACTIONS.get(action), "G0", spec)

    def test_paper_status_skill_dispatch_forms_are_covered(self):
        # Every `gh workflow run` form the skill pre-approves is either an exact settings allow rule or, for a
        # parameterized form, a G0 dispatch the guard allows for the skill's documented read-only values.
        text = (CLAUDE_DIR / "skills" / "paper-status" / "SKILL.md").read_text(encoding="utf-8")
        frontmatter = text.split("---", 2)[1]
        forms = re.findall(r"^\s*-\s*Bash\((gh workflow run [^)]*)\)\s*$", frontmatter, re.M)
        self.assertTrue(forms)
        allow = self.permissions["allow"]
        for form in forms:
            with self.subTest(form=form):
                if "*" not in form:
                    self.assertIn(form, PAPER_STATUS_ALLOW)
                    self.assertIn("Bash(%s)" % form, allow)
                    self.assertIn("PowerShell(%s)" % form, allow)
                    samples = [form]
                else:
                    self.assertTrue(form.endswith("-f relative_path=*"), form)
                    samples = [form.replace("*", v) for v in ("2026-10-17", "2026-10-17/40", "2026-10-17/signal")]
                ctx = self.guard.Ctx(str(REPO), str(REPO), "main", {})
                for sample in samples:
                    for tool in ("Bash", "PowerShell"):
                        self.assertTrue(self.guard.g0_fast_path(sample, tool, ctx), (tool, sample))
                if "*" in form:
                    # The non-G0 value the `*` would also cover is never fast-pathed (check_gh_workflow_run asks).
                    self.assertFalse(self.guard.g0_fast_path(form.replace("*", "2026-10-17/report"), "Bash", ctx))
                    self.assertNotIn("Bash(%s)" % form, allow)

    def test_aws_mcp_execution_tools_are_not_denied_or_asked(self):
        for kind in ("deny", "ask"):
            for rule in self.permissions[kind]:
                if not rule.startswith("mcp__"):
                    continue
                pattern = "^" + re.escape(rule).replace(r"\*", ".*") + "$"
                for tool in AWS_MCP_EXECUTION_TOOLS:
                    self.assertNotRegex(tool, pattern, "%s rule %s names an allowed AWS MCP tool" % (kind, rule))

    def test_safety_rule_files_ask_for_every_file_edit_tool(self):
        ask = self.permissions["ask"]
        for path in SAFETY_RULE_FILES:
            self.assertTrue((REPO / path.lstrip("/")).is_file(), path)
            for tool in FILE_EDIT_TOOLS:
                self.assertIn("%s(%s)" % (tool, path), ask)
            for kind in ("deny", "allow"):
                for rule in self.permissions[kind]:
                    self.assertNotIn(path, rule, "%s rule %s also names %s" % (kind, rule, path))

    def g0_samples(self) -> list:
        """(tool, command) pairs the guard allows or never objects to: G0 forms, chained run lookups, reads."""
        guard = self.guard
        samples = []
        for name in sorted(k for k, v in guard.CLOUD_OPERATIONS_ACTIONS.items() if v == "G0"):
            for tool in ("Bash", "PowerShell"):
                samples.append((tool, "gh workflow run cloud-operations.yml -f action=%s" % name))
                samples.append((tool, "gh workflow run cloud-operations.yml --repo %s --ref main -f action=%s" % (PAPER_STATUS_REPO, name)))
        for tool in ("Bash", "PowerShell"):
            samples.append((tool, "gh workflow run cloud-operations.yml --repo %s --ref main -f action=agent-paper-timeline "
                                  "-f relative_path=2026-10-17/40" % PAPER_STATUS_REPO))
        for name in sorted(k for k, v in guard.BROKER_SUBCOMMANDS.items() if v == "G0"):
            samples += [("Bash", "broker.cmd %s --context x" % name), ("Bash", "./broker.cmd %s --context x" % name),
                        ("Bash", "python tools/broker/bin/broker.py %s --context x" % name),
                        ("PowerShell", ".\\broker.cmd %s --context x" % name)]
        for reason in ["停損"] + kill_switch_reasons(guard):
            quoted = "'%s'" % reason
            samples += [
                ("Bash", "./broker.cmd kill-switch --context workspace/context/paper.yaml --action activate --reason %s" % quoted),
                ("Bash", "broker.cmd kill-switch --context workspace/context/paper.yaml --action activate --reason=%s" % quoted),
                ("Bash", "python tools/broker/bin/broker.py kill-switch --context workspace/context/paper.yaml --action activate --reason %s" % quoted),
                ("PowerShell", ".\\broker.cmd kill-switch --context workspace\\context\\paper.yaml --action activate --reason %s" % quoted),
                ("PowerShell", ".\\BROKER.CMD kill-switch --context workspace\\context\\paper.yaml --action activate --reason %s" % quoted.upper()),
            ]
        # Round 3 (R3-DR-03): a G0 dispatch followed by a read-only run lookup in the same command.
        for action in ("agent-paper-safe-close", "agent-paper-deactivate", "status"):
            samples.append(("Bash", "gh workflow run cloud-operations.yml -f action=%s && sleep 5 && gh run list --workflow cloud-operations.yml -L 1 --json databaseId,status" % action))
            samples.append(("PowerShell", "gh workflow run cloud-operations.yml -f action=%s; Start-Sleep -Seconds 5; gh run list --workflow cloud-operations.yml -L 1 --json databaseId,status" % action))
        samples += [
            ("Bash", "gh workflow run cloud-operations.yml -f action=agent-paper-deactivate && gh run list --workflow=cloud-operations.yml --limit 1 --json databaseId --jq '.[0].databaseId'"),
            ("Bash", "gh workflow run cloud-operations.yml -f action=logs -f environment=paper -f lines=200 && sleep 20 && gh run view --log $(gh run list -w cloud-operations.yml -L1 -q '.[0].databaseId' --json databaseId)"),
            ("PowerShell", "gh workflow run cloud-operations.yml -f action=agent-paper-recovery-status; Start-Sleep 8; (gh run list --workflow cloud-operations.yml -L 1 --json databaseId | ConvertFrom-Json)[0].databaseId"),
        ]
        # Round 3 (R3-C1): read-only commands that only mention a Runtime-only subcommand.
        samples += [
            ("Bash", 'rg -n "broker execution-submit" tools/broker/CLI.md'),
            ("Bash", 'git commit -m "docs: clarify risk authorize-execution output path"'),
            ("Bash", 'git log --grep "broker execution-submit" --oneline'),
            ("Bash", 'git commit -m "harness: deny AWS_CONFIG_FILE=x and claude --dangerously-skip-permissions"'),
            ("Bash", 'grep -rn "CLAUDE_CODE_SIMPLE=1" docs'),
            ("PowerShell", 'Select-String -Path tools/risk/CLI.md -Pattern "risk authorize-execution"'),
            ("PowerShell", 'git log --grep "Broker.cmd Paper-Settle" --oneline'),
        ]
        return samples

    def test_ask_and_deny_rules_never_match_g0_forms(self):
        for tool, command in self.g0_samples():
            for kind in ("deny", "ask"):
                hits = rule_hits(self.permissions[kind], tool, command)
                self.assertEqual(hits, [], "%s rule matches %s command %r" % (kind, tool, command))

    def test_ask_and_deny_rules_match_their_targets(self):
        deny, ask = self.permissions["deny"], self.permissions["ask"]
        for tool, command in (("Bash", "gh workflow run cloud-operations.yml -f action=run-tool"),
                              ("Bash", "gh workflow run live-runtime-promotion.yml"),
                              ("Bash", "aws --profile ai-quant-lab s3 ls"),
                              ("Bash", "./broker.cmd execution-submit --context x"),
                              ("Bash", "claude -p --safe-mode x"),
                              ("Bash", "claude -p --setting-sources user x"),
                              ("Bash", "claude --dangerously-skip-permissions"),
                              ("Bash", "CLAUDE_CODE_SIMPLE=1 claude -p x"),
                              ("Bash", "python -m tools.broker.bin.broker -- execution-submit --context x"),
                              ("Bash", "python tools/risk/bin/risk.py -- authorize-execution --proposal p"),
                              ("Bash", "AWS_CONFIG_FILE=/tmp/x aws --profile %s s3 ls" % DEV_PROFILE),
                              ("Bash", "aws configure set sso_role_name AdministratorAccess --profile %s" % DEV_PROFILE),
                              ("Bash", "aws configure sso --profile %s" % DEV_PROFILE),
                              ("PowerShell", ".\\broker.cmd Execution-Submit --context x"),
                              ("PowerShell", "python -m tools.broker.bin.broker simulation-test-futures-order --contract TMF"),
                              ("PowerShell", "$env:AWS_CONFIG_FILE = 'C:\\temp\\x'"),
                              ("PowerShell", "$env:CLAUDE_CODE_SAFE_MODE=1"),
                              ("PowerShell", "gci env:")):
            with self.subTest(tool=tool, command=command):
                self.assertTrue(rule_hits(deny, tool, command), command)
        for tool, command in (("Bash", "gh workflow run cloud-operations.yml -f action=paper-strategy-switch -f strategy=cash"),
                              ("Bash", "gh workflow run cloud-deploy.yml -f component=paper"),
                              ("Bash", "git push origin main"),
                              ("Bash", "broker.cmd paper-settle --context x"),
                              ("PowerShell", ".\\broker.cmd paper-settle --context x"),
                              ("Bash", "python -m tools.broker.bin.broker -- paper-settle --context x")):
            with self.subTest(tool=tool, command=command):
                self.assertTrue(rule_hits(ask, tool, command), command)
        self.assertEqual(rule_hits(deny, "Bash", "aws --profile %s s3 ls" % DEV_PROFILE), [])
        self.assertEqual(rule_hits(deny, "Bash", "echo $AWS_CONFIG_FILE"), [])

    def test_rule_matcher_mirrors_claude_code(self):
        self.assertTrue(cc_rule_matches("broker.cmd execution-submit *", "broker.cmd execution-submit"))
        self.assertTrue(cc_rule_matches("broker.cmd execution-submit *", "broker.cmd  execution-submit  --context x"))
        self.assertFalse(cc_rule_matches("broker.cmd execution-submit *", "BROKER.CMD execution-submit"))
        self.assertTrue(cc_rule_matches("broker.cmd execution-submit *", "BROKER.CMD Execution-Submit", powershell=True))
        self.assertTrue(cc_rule_matches("*broker execution-submit*", './broker.cmd kill-switch --reason "broker execution-submit"'))
        self.assertTrue(cc_rule_matches("aws secretsmanager get-secret-value:*", "aws secretsmanager get-secret-value --secret-id x"))
        self.assertFalse(cc_rule_matches("aws secretsmanager get-secret-value:*", "aws secretsmanager get-secret-values"))
        self.assertTrue(cc_rule_matches("Get-Content env:**", "Get-Content Env:", powershell=True))
        self.assertFalse(cc_rule_matches("Get-Content env:**", "Get-Content envelope.go", powershell=True))
        self.assertTrue(cc_rule_matches("Get-Content env*", "Get-Content envelope.go", powershell=True))
        self.assertTrue(rule_hits(["PowerShell(Get-Content env*)"], "PowerShell", "cat envelope.go"))
        self.assertEqual(rule_hits(["Bash(gh workflow run *--json*)"], "Bash", "gh run list --json x"), [])
        self.assertTrue(rule_hits(["Bash(gh workflow run *--json*)"], "Bash", "gh workflow run x.yml && gh run list --json x"))

    def test_guard_registration(self):
        groups = self.settings["hooks"]["PreToolUse"]
        guard_handlers = []
        gate_handlers = []
        for group in groups:
            for handler in group["hooks"]:
                args = handler.get("args", [])
                if any(arg.endswith("/.claude/hooks/guard.py") for arg in args):
                    guard_handlers.append((group["matcher"], handler))
                if any(arg.endswith("/.claude/hooks/commit_gate.py") for arg in args):
                    gate_handlers.append((group["matcher"], handler))
        self.assertEqual(len(guard_handlers), 1)
        matcher, handler = guard_handlers[0]
        self.assertEqual(handler["type"], "command")
        self.assertEqual(handler["command"], "python")
        self.assertEqual(handler["args"][:4], ["-I", "-X", "utf8", "-B"])
        self.assertTrue(handler["args"][4].startswith("${CLAUDE_PROJECT_DIR}/"))
        self.assertEqual(handler.get("onFailure"), "block")
        self.assertLessEqual(handler.get("timeout", 600), 10)
        for tool in ("Bash", "PowerShell", "Monitor", "Read", "Grep", "Glob", "Edit", "Write", "NotebookEdit", "mcp__x__aws___run_script",
                     "mcp__terminal__run_in_terminal", "mcp__Claude_Browser__preview_start"):
            self.assertTrue(re.search(matcher, tool), "guard matcher misses %s" % tool)
        for tool in ("TodoWrite", "Agent", "WebFetch", "MonitorX"):
            self.assertFalse(re.search(matcher, tool), "guard matcher should not run on %s" % tool)
        self.assertEqual(len(gate_handlers), 1)
        gate_matcher, gate = gate_handlers[0]
        self.assertEqual(gate.get("onFailure", "continue"), "continue", "the commit gate must fail open")
        # Round 3 (R3-C3): every tool that can run git commit or git push, the terminal tool included.
        for tool in ("Bash", "PowerShell", "Monitor", "mcp__terminal__run_in_terminal"):
            self.assertTrue(re.search(gate_matcher, tool), "commit gate matcher misses %s" % tool)
        for tool in ("Read", "mcp__terminal__open_terminal_tab", "mcp__terminal__run_in_terminalX"):
            self.assertFalse(re.search(gate_matcher, tool), "commit gate matcher should not run on %s" % tool)
        gate_module = importlib.util.spec_from_file_location("aiql_commit_gate_contract", CLAUDE_DIR / "hooks" / "commit_gate.py")
        module = importlib.util.module_from_spec(gate_module)
        gate_module.loader.exec_module(module)
        for tool in ("Bash", "PowerShell", "Monitor", "mcp__terminal__run_in_terminal"):
            self.assertIn(tool, module.SHELL_DIALECTS)
        self.assertNotIn("SessionStart", self.settings["hooks"])

    def gate_handler(self):
        for group in self.settings["hooks"]["PreToolUse"]:
            for handler in group["hooks"]:
                if any(arg.endswith("/.claude/hooks/commit_gate.py") for arg in handler.get("args", [])):
                    return handler
        self.fail("commit gate is not registered")

    def run_gate(self, script_arg: str, stdin: bytes):
        handler = self.gate_handler()
        args = [arg if not arg.endswith("/.claude/hooks/commit_gate.py") else script_arg for arg in handler["args"]]
        env = {k: v for k, v in os.environ.items() if not k.startswith(("SHIOAJI_", "FINMIND_", "OPENAI_"))}
        env["CLAUDE_PROJECT_DIR"] = str(REPO)
        return subprocess.run([sys.executable] + args, input=stdin, capture_output=True, env=env, timeout=60)

    def test_commit_gate_launcher_never_exits_2_when_the_script_is_missing(self):
        # A missing script makes `python <path>` itself exit 2, which the hook protocol reads as a deny of
        # every shell command, kill-switch included. The registered launcher must turn that into exit 0.
        stdin = json.dumps({"tool_name": "Bash", "tool_input": {"command": "./broker.cmd kill-switch --context x --action status"}}).encode()
        real = str(REPO / ".claude" / "hooks" / "commit_gate.py").replace("\\", "/")
        for script in (real, str(REPO / "missing" / "commit_gate.py"), GATE_LAUNCHER_PLACEHOLDER + "/.claude/hooks/commit_gate.py"):
            with self.subTest(script=script):
                result = self.run_gate(script, stdin)
                self.assertEqual(result.returncode, 0, result.stderr)
        result = self.run_gate(real, b"\xff garbage git commit")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_probe_script_anchors_path_rules_at_the_repository_root(self):
        text = (REPO / "scripts" / "harness-probes.ps1").read_text(encoding="utf-8")
        # --settings anchors /path rules at the directory of the file, so a pre-activation run must
        # copy the candidate settings to the repository root and remove the copy afterwards.
        self.assertIn(".aiql-probe-settings.json", text)
        self.assertRegex(text, r"Join-Path \$Repo '\.aiql-probe-settings\.json'")
        self.assertRegex(text, r"(?s)finally\s*\{[^}]*Remove-Item[^}]*ProbeSettings")
        self.assertIn("path-rule-only", text)

    def test_no_bare_mode_in_scripts(self):
        offenders = []
        for directory in (REPO / "scripts", CLAUDE_DIR / "hooks", REPO / ".github" / "workflows"):
            for path in directory.rglob("*"):
                if path.is_file() and path.suffix not in (".pyc",):
                    if FORBIDDEN_FLAG in path.read_text(encoding="utf-8", errors="replace"):
                        offenders.append(str(path.relative_to(REPO)))
        self.assertFalse(offenders, "claude %s skips hooks: %s" % (FORBIDDEN_FLAG, offenders))


if __name__ == "__main__":
    unittest.main()
