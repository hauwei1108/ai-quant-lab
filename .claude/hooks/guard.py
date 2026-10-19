#!/usr/bin/env python3
"""AI Quant Lab PreToolUse guard for the interactive Claude Code agent.

Registered in .claude/settings.json as a PreToolUse command hook with
``onFailure: block`` on Bash, PowerShell, Monitor, the file tools and MCP
tools (any other tool name fails closed), and run as::

    python -I -X utf8 -B .claude/hooks/guard.py [--mode main|reviewer|implementer]

Protocol (https://code.claude.com/docs/en/hooks):
  deny  -> exit 2, reason on stderr that names the safe alternative
  ask   -> exit 0, stdout hookSpecificOutput.permissionDecision = "ask"
  allow -> exit 0, stdout hookSpecificOutput.permissionDecision = "allow"
           (only for the verified G0 reduce-only forms)
  none  -> exit 0, no output; the normal permission flow applies

Groups: G0 reduce-only fast path, G1 broker/risk write path, G2 forgery and
Live markers, G3 secrets, G4 AWS identity, G5 content scan, G6 GitHub control
plane, G7 git and worktrees, G8 self-protection (harness files and the safety
rule files of Owner decision 8), M subagent mode limits (reviewer mode is
read-only for the file tools and the shell).

AWS MCP connector tools, the execution tools run_script, call_aws and
get_presigned_url included, are allowed by Owner decision 3 (changed to B,
workspace/decisions/2026-10-18-aws-access-and-infrastructure-automation.md);
like every MCP call they only get the G5 secret-value scan of their input.

Stdlib only. No subprocess and no network. Any internal error, unparseable
stdin or unknown payload exits 2 (fail closed). Stdin is read as bytes and
decoded as UTF-8 with surrogateescape, and G0 is evaluated before any parsing
that could fail, so a reduce-only command with Chinese text is never denied.

The file never contains the literal tokens it bans: those are assembled from
fragments or regex alternations, so the guard can be edited under its own
rules. Text matching is defense in depth, not a security boundary.

Shell dialects: Bash and Monitor commands are tokenized with Bash rules
(backslash escapes, backslash-newline continuation, $'...' ANSI-C strings);
PowerShell commands with PowerShell rules (backtick escapes and continuation,
typographic quotes). Strings whose shell is unknown (cmd /c bodies) are
analyzed under both and every finding counts.

MCP tools whose input carries a string `command` (the Desktop terminal tool
run_in_terminal, which types into the user's PowerShell or login shell) get the
full shell analysis under both dialects; preview_start gets the analysis of the
launch.json configuration it would start.

Residual risks that text matching cannot close (documented, not hacked around):
- Code the guard never sees: script files run by path (python x.py, bash x.sh,
  powershell -File x.ps1), `cat file | bash`, Get-Content piped to iex, and
  payloads decoded at run time (base64 -d | sh, [Convert]::FromBase64String,
  python exec(bytes.fromhex(...))). Only literal command text is inspected.
- Values built at run time: variables and indirection ($a -rf .git, ${!name},
  Set-Alias, functions defined earlier in the same command, eval of a variable).
  A variable broker or risk subcommand is resolved only from literal lists in
  the same command (assignments, foreach/for lists, @(...)); anything else asks.
- Names computed inside interpreter code: getattr(os, 'envi' + 'ron'),
  importlib of a joined module name, process[k] with k built at run time, and
  subprocess arguments assembled from pieces. Literal spellings are matched.
- PowerShell --% stop-parsing and cmd.exe %VAR% expansion inside cmd /c, and
  cmd.exe delayed expansion (!VAR!) when it is enabled in the registry.
- Tools that run commands outside the hook matcher, MCP tools that run a
  command from a field not named `command`, and subprocesses spawned by
  allowed programs (test suites, build tools, git hooks and aliases).
- Programs that run a command they are handed (xargs from stdin, find -exec,
  git -c alias.x=!..., git config, trap, watch, strace, schedulers) are not
  modeled one by one. A broker or risk launcher named as their argument, or a
  launcher with no literal subcommand, asks instead (deny in subagent modes); a
  command that reaches the CLI under another name (a copied or renamed script,
  a persisted git alias or pager set earlier, a variable holding the path) is
  not seen. find -exec of any program that is not a known reader is denied over
  the repository root, .git, a worktree or a protected tree; xargs and
  PowerShell pipeline writers take the literal words piped to them as targets,
  but a list read from a file or built at run time is not seen.
- Directory tracking follows cd/pushd/popd/cd -/Set-Location, git -C, env -C,
  sudo -D, -WorkingDirectory and wsl --cd within one command, into nested
  shells, eval and iex. A cd inside a ( ) subshell is treated as persisting
  (fail closed); CDPATH, `cd` through a symlink and Set-Location history beyond
  one step back are not modeled.
- Globs are matched against a fixed list of protected locations (the harness and
  safety rule files, .github/workflows, the forgery paths, ~/.aws, the user
  settings); * and ? match a leading dot (fail closed). A protected file that is
  not on that list is matched only through its literal directory prefix.
- Inline interpreter code is inspected through its literal strings (paths) and
  the literal command lines or argument lists it hands to os.system, subprocess,
  child_process and similar calls; paths and commands assembled at run time are
  not seen.
- Extraction, sync and recursive copy are denied into the repository root, its
  ancestors, the home directory and the protected trees; an archive's member
  names (and a recursive wget's layout, chosen by the server) are known only
  when they are listed on the command line.
- Python runs the broker or risk CLI through the standard runners runpy, pdb,
  cProfile, profile and trace (resolved), any `-m` module whose last part is
  broker or risk, and any line that names the CLI script or module followed by
  a classified subcommand (backstop). Other module runners, a .pth file or
  PYTHONSTARTUP code are not followed.
- PowerShell assignments (`$r = cmd`, `[type]$a, $b += cmd`) are analyzed as
  the command they run; member and index targets with quotes (`$h['k'] = cmd`)
  and generic type casts are not parsed.
- Permission rules in .claude/settings*.json are anchored at the program word
  (never a leading `*`), because Claude Code evaluates deny and ask rules even
  when this hook allows a reduce-only command; spellings they do not name are
  left to this hook.
- The guard parses a best-effort model of Bash and PowerShell (comments,
  keywords, quoting); a construct it models differently from the real shell can
  still split commands differently.
- Windows path aliases: 8.3 short names are expanded with GetLongPathNameW on
  the longest existing prefix; an alias that cannot be expanded (a path that
  does not exist yet, or a non-Windows host) fails closed only when it could
  stand for a protected name. Hard links, junctions and symlinks that point at a
  secret or harness file under another name are not followed.
- launch.json is read when preview_start is called; a change between the hook
  and the launch is not seen (shell writes to it are denied, edits ask).
- Reviewer mode denies the shell writes it can name (redirections, writer
  programs, in-place editors, mutating git subcommands, output options, inline
  interpreter writes, downloads to files). Programs that write as a side effect
  of their own logic (a script run by path, a build or test tool, a generator)
  are not modeled.
These are covered by the permission rules, the Owner's prompts, the commit
gate and CI, not by this hook.
"""

from __future__ import annotations

import base64
import binascii
import fnmatch
import json
import os
import posixpath
import re
import sys
import threading

GUARD_VERSION = "1.5.0"
DEV_PROFILE = "ai-quant-lab-codex-development"
# The only repository a G0 dispatch may name with --repo/-R (.claude/skills/paper-status/SKILL.md uses it).
G0_REPOSITORY = "hauwei1108/ai-quant-lab"
WATCHDOG_SECONDS = 8.0
MAX_COMMAND_CHARS = 200_000
MAX_G0_CHARS = 8_000  # no reduce-only command is longer; skip the fast path for anything bigger
MAX_DEPTH = 6
MAX_SUBSTITUTIONS = 256  # command substitution bodies per analyzed string
MAX_ANALYSES = 1_500  # analyzed strings per hook call (substitutions, wrappers, heredocs)
MAX_SEGMENTS = 6_000  # tokenized segments per hook call, over all passes
MAX_PATH_CHECKS = 2_000  # path-like tokens normalized per hook call
MODES = ("main", "reviewer", "implementer")
BASH, PWSH = "bash", "powershell"

G0, PASS, ASK, DENY, CLOUD_OPS = "G0", "PASS", "ASK", "DENY", "CLOUD_OPS"

# ---------------------------------------------------------------------------
# Classification tables. tests/harness/test_command_coverage.py keeps these in
# both-way sync with tools/broker/bin/broker.py, tools/risk/bin/risk.py,
# .github/workflows/cloud-operations.yml and .github/workflows/*.yml.
# ---------------------------------------------------------------------------

BROKER_SUBCOMMANDS = {
    "health": G0,
    "capabilities": G0,
    "accounts": G0,
    "balance": G0,
    "positions": G0,
    "snapshot": G0,
    "orders": G0,
    "reconcile": G0,
    "kill-switch": G0,  # choices are status|activate only
    "execution-submit": DENY,
    "execution-evidence": G0,
    "execution-status": G0,
    "execution-cancel": G0,
    "execution-reconcile": G0,
    "paper-settle": ASK,  # can fill an opening order: not reduce-only
    "paper-monitor-stops": G0,
    "paper-risk-exit": G0,
    "paper-close-eod": G0,
    "paper-close-session": G0,
    "paper-snapshot": G0,
    "paper-aggregate-snapshots": G0,
    "simulation-capabilities": G0,
    "simulation-snapshot": G0,
    "simulation-profit-loss": G0,
    "simulation-recovery-order": G0,  # confirm-and-cancel of an exact replay order
    "simulation-instrument": PASS,  # read-only reference query
    "simulation-test-futures-order": DENY,
}

RISK_SUBCOMMANDS = {
    "health": PASS,
    "evaluate": PASS,
    "monitor": PASS,
    "explain": PASS,
    "stress-backtest": PASS,
    "export-stress": PASS,
    "authorize-execution": DENY,
    "simulation-capital": PASS,
}

CLOUD_OPERATIONS_ACTIONS = {
    "status": G0,
    "runtime-complete-recovery": ASK,
    "logs": G0,
    "sync-data": ASK,
    "run-tool": DENY,
    "run-host-tool": DENY,
    "upload-artifact": DENY,
    "agent-paper-status": G0,
    "agent-paper-timeline": G0,
    "paper-review-enable": ASK,
    "agent-paper-recovery-cleanup-context": ASK,
    "agent-paper-replay-entry": DENY,
    "agent-paper-recovery-status": G0,
    "agent-paper-recovery-order": G0,  # cancel-only
    "agent-paper-rehearse": ASK,
    "paper-portfolio-rehearse": ASK,
    "paper-portfolio-recover": ASK,
    # Go `recover-release <exact digest>`: finishes one unknown release/migration/Trial-switch result;
    # the workflow itself requires the Owner as actor and main as ref.
    "paper-release-recover": ASK,
    "paper-daily-prepare": ASK,
    "paper-daily-migrate": ASK,
    "paper-strategy-switch": ASK,
    "paper-selector-update": ASK,
    "paper-trial-install": ASK,
    "paper-candidate-verify": ASK,
    "paper-candidate-finalize": ASK,
    "agent-paper-trial-deactivate": G0,
    "agent-paper-deactivate": G0,
    "agent-paper-safe-close": G0,
    "agent-paper-prepare-premarket-input": ASK,
    "agent-paper-prepare-intraday-input": ASK,
}

WORKFLOWS = {
    "cloud-deploy.yml": ASK,
    "cloud-operations.yml": CLOUD_OPS,
    "cloud-runtime.yml": ASK,  # build-only, never deploys; needed before /deploy
    "dashboard-check.yml": PASS,
    "dashboard-release.yml": ASK,
    "live-runtime-promotion.yml": DENY,  # Owner-only, in the GitHub UI
    "paper-release.yml": ASK,
    "paper-switch-check.yml": PASS,
    "paper-validation.yml": ASK,
    "repo-guard.yml": PASS,
    "runtime-security-probe.yml": ASK,
    "threads-research.yml": ASK,
}

G0_BROKER = frozenset(k for k, v in BROKER_SUBCOMMANDS.items() if v == G0)
G0_CLOUD_ACTIONS = frozenset(k for k, v in CLOUD_OPERATIONS_ACTIONS.items() if v == G0)
# Extra -f fields a G0 dispatch may carry, with the only values that keep it read-only or cancel-only.
G0_FIELD_VALUE_RES = {
    "environment": re.compile(r"development|paper|live"),
    "lines": re.compile(r"[0-9]{1,5}"),
    "relative_path": re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:/(?:[0-9]{1,9}|signal))?"),
}
# agent-paper-timeline YYYY-MM-DD/report runs `paper-day trade-report` (a broker query and a SQLite write).
TIMELINE_ACTION = "agent-paper-timeline"
G0_RELATIVE_PATH_ACTIONS = frozenset({TIMELINE_ACTION})
# Subcommand names that must never appear as literals in inline interpreter code (subprocess, runpy).
INLINE_CLI_DENY_RE = re.compile(r"['\"](?:%s)['\"]" % "|".join(sorted(
    re.escape(k) for table in (BROKER_SUBCOMMANDS, RISK_SUBCOMMANDS) for k, v in table.items() if v == DENY)))
INLINE_CLI_ASK_RE = re.compile(r"['\"](?:%s)['\"]" % "|".join(sorted(
    re.escape(k) for table in (BROKER_SUBCOMMANDS, RISK_SUBCOMMANDS) for k, v in table.items() if v == ASK)))
INLINE_CLI_ANY_RE = re.compile(r"['\"](?:%s)['\"]" % "|".join(sorted(
    re.escape(k) for table in (BROKER_SUBCOMMANDS, RISK_SUBCOMMANDS) for k in table)))
# The Go Host (internal/papercontrol/replay.go, replayClientID) accepts only one exact Replay order id
# for the cancel-only recovery.
RECOVERY_ORDER_ACTION = "agent-paper-recovery-order"
RECOVERY_ORDER_KEY_RE = re.compile(r"agent-paper-replay-[0-9]{8}-[a-z0-9]{6,24}-(?:entry|exit)")

SECRET_ENV_NAMES = (
    "SHIOAJI_API_KEY",
    "SHIOAJI_SECRET_KEY",
    "FINMIND_TOKEN",
    "OPENAI_API_KEY",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
)

# ---------------------------------------------------------------------------
# Content patterns (G2, G5, G8). Each regex is written so that its own source
# text does not match it.
# ---------------------------------------------------------------------------

AWS_KEY_RE = re.compile(r"(?<![A-Z0-9])(?:AK|AS)IA[A-Z0-9]{16}(?![A-Z0-9])")
PEM_RE = re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----")
SK_RE = re.compile(r"(?<![A-Za-z0-9_-])sk-(?:proj-)?[A-Za-z0-9_]{20,}")
ORDER_API_RE = re.compile(r"\.(?:place|cancel|update)_order\s*\(")
SHIOAJI_IMPORT_RE = re.compile(r"^[ \t]*(?:import[ \t]+shioaji|from[ \t]+shioaji)\b", re.M)
SIM_FALSE_RE = re.compile(r"(?<![A-Za-z0-9_])simulation\s*=\s*False\b")
LIVE_MARKER_RE = re.compile(r"""live_trading_approved["']?\s*[:=]\s*["']?(?:true|yes|on)\b""", re.I)
HOOK_KILL_RE = re.compile("disable" + "AllHooks|allowManaged" + "HooksOnly", re.I)
HOOK_KILL_ASSIGN_RE = re.compile("(?:disable" + "AllHooks|allowManaged" + r"HooksOnly)[\"']?\s*[:=]", re.I)

ORDER_API_EXEMPT_RE = re.compile(r"(?:^|/)tools/broker/bin/broker\.py$")
SHIOAJI_IMPORT_EXEMPT_RE = re.compile(r"(?:^|/)tools/(?:broker|market)/")
SIM_FALSE_EXEMPT_RE = re.compile(r"(?:^|/)tools/(?:broker/lib/session|market/lib/sources)\.py$")

FORGERY_PATH_RE = re.compile(r"(?:^|/)workspace/(?:execution|risk|broker)(?:/|$)")
# launch.json names the program preview_start runs, so it is harness too.
HARNESS_PATH_RE = re.compile(r"(?:^|/)\.claude/(?:settings[^/]*\.json$|launch\.json$|hooks(?:/|$)|agents(?:/|$))")
# Owner decision 8: the safety rule files. Edits ask (settings); shell writes, deletes and renames are denied.
SAFETY_RULE_PATH_RE = re.compile(
    r"(?:^|/)(?:rules/(?:security|decision-change-control)\.md|\.claude/rules/(?:trading-safety-code|paper-runtime)\.md)$")
WORKFLOW_PATH_RE = re.compile(r"(?:^|/)\.github/workflows(?:/|$)")
SECRET_DIR_RE = re.compile(r"(?:^|/)\.aws/(?:credentials|sso|cli|login)(?:/|$)")
CREDENTIAL_SCRIPT = "aiql-codex-credential-process"
BARE_FLAG = "--" + "bare"  # Claude bare mode skips hooks; spelled in parts so scripts stay free of it

# ---------------------------------------------------------------------------
# Shell text patterns (applied to lowercased text with "\" turned into "/").
# ---------------------------------------------------------------------------

_SECRET_VARS = r"(?:shioaji_|finmind_|openai_api_key|aws_secret_access_key|aws_session_token)"
ENV_DUMP_RES = (
    re.compile(r"(?<![\w-])printenv\b"),
    re.compile(r"\[(?:system\.)?environment\]::getenvironmentvariables?\b"),
    re.compile(r"(?:^|[\s;&|(])(?:get-childitem|gci|dir|ls|get-item|gi|get-content|gc|cat|type|-path|-literalpath)\s+(?:-\w+\s+)*env:"),
    re.compile(r"\$\{?(?:env:)?" + _SECRET_VARS),
    re.compile(r"%" + _SECRET_VARS),
    re.compile(r"/proc/[^\s/]+/environ\b"),
    re.compile(r"\b(?:get-storedcredential|credread|passwordvault)\b"),
    re.compile(r"!" + _SECRET_VARS),  # cmd.exe delayed expansion
    # The persisted user and machine environment (where the Windows secrets live): registry and WMI.
    re.compile(r"\bhkcu:?/+environment\b"),
    re.compile(r"\bhkey_current_user/+environment\b"),
    re.compile(r"\bhkey_users/+[^/\s]+/+environment\b"),
    re.compile(r"session manager/+environment\b"),
    re.compile(r"\bwin32_environment\b"),
    re.compile(r"\bcurrentuser\b[^\n]{0,80}\bopensubkey\s*\(\s*environment\b"),
)
# Inline interpreter code that reads the process environment, in any literal spelling.
INLINE_ENV_RE = re.compile(
    r"\benvironb?\b|\bgetenv\b|\bprocess\s*(?:\.|\[\s*['\"`])\s*env\b|\bprocess['\"`]?\s*\)\s*\.env\b"
    r"|\bdeno\.env\b|\benv\s*\[|\benv\.(?:to_h|to_a|each|keys|values|fetch|inspect)\b|%env\b|\$env\{|\$_(?:env|server)\b"
)
# A bare `set` or `env` handed to a subprocess from inline code dumps the environment.
INLINE_SPAWN_RE = re.compile(r"\b(?:popen|system|subprocess|spawn|spawnsync|exec(?:sync|file|filesync)?|child_process|check_output|call|run)\b")
INLINE_DUMP_LITERAL_RE = re.compile(r"""['"](?:set|env|printenv|export\s+-p|declare\s+-[px]+)['"]""")
_CLAUDE_ENV = r"claude_code_(?:simple|safe_mode|shell_prefix)\b"
# Environment variables that start a nested Claude session without project hooks or settings.
CLAUDE_ENV_ASSIGN_RES = (
    re.compile(r"(?:^|[\s;&|(])(?:export\s+|set\s+|setx\s+)?" + _CLAUDE_ENV + r"\s*="),
    re.compile(r"\$\{?env:" + _CLAUDE_ENV + r"\}?\s*="),
    re.compile(r"\bsetx\s+" + _CLAUDE_ENV),
    re.compile(r"(?<![\w$])env:/?" + _CLAUDE_ENV),
    re.compile(r"setenvironmentvariable\s*\(\s*['\"]?" + _CLAUDE_ENV),
)
CLAUDE_ENV_NAMES = frozenset({"claude_code_simple", "claude_code_safe_mode", "claude_code_shell_prefix"})
SECRET_TEXT_RES = (
    re.compile(r"\.aws/(?:credentials|sso|cli|login)\b"),
    re.compile(r"\bshioaji\.log\b"),
    re.compile(re.escape(CREDENTIAL_SCRIPT)),
    re.compile(r"(?:^|[\s/'\"=:(,])\.env[\w.-]*(?=$|[\s'\"),;|&>/])"),
    re.compile(r"(?<![\w.-])[\w-][\w.-]{0,200}\.(?:pem|key|pfx)(?![\w.-])"),
)
INLINE_SDK_RE = re.compile(
    r"\bimport\s+shio" r"aji\b|\bfrom\s+shio" r"aji\b|\bshio" r"aji\s*\(|\.(?:place|cancel|update)_order\s*\("
    r"|\bcommand_(?:execution_submit|simulation_test_futures_order|authorize_execution)\b"
)
INLINE_WRITE_RE = re.compile(
    r"open\s*\([^)]*['\"][wax]b?\+?['\"]|write_text|write_bytes|\.write\s*\(|json\.dump\s*\(|shutil\.|"
    r"os\.(?:remove|rename|replace|unlink|rmdir)|rmtree|unlink\s*\(|rmsync|renamesync|unlinksync|writefilesync|"
    r"writefile|writealltext|writealllines|writeallbytes|appendalltext|appendalllines|appendtext|createtext|"
    r"openwrite|opentext|\.create\s*\(|createdirectory|::delete\s*\(|::move\s*\(|::copy\s*\(|::replace\s*\(|"
    r"\.delete\s*\(|\.moveto\s*\(|\.copyto\s*\(|streamwriter|filestream|copyfile|"
    # pathlib, fs and other runtimes: renames, a replace with one argument (Path.replace), directory removal,
    # truncation, copies, appends, streams, links, archive extraction.
    r"\brename\s*\(|\.replace\s*\(\s*[^,()]+\)|\brmdir(?:sync)?\s*\(|\btruncate(?:sync)?\s*\(|os\.removedirs|"
    r"\.rm\s*\(|cpsync|\.cp\s*\(|appendfile|createwritestream|writesync|writetextfile|"
    r"\bsymlink(?:sync)?\s*\(|symlink_to|hardlink_to|copytree|fileutils\.(?:rm|mv|cp|ln|touch|remove|move|copy|install)|"
    r"file_put_contents|\.touch\s*\(|extractall|unpack_archive"
)
# PowerShell / .NET file writes expressed as types or members, not as a program at the segment head. The `[IO.`
# form is a write only together with INLINE_WRITE_RE (it also appears in reads); the member forms are writes.
DOTNET_IO_RE = re.compile(r"\[(?:system\.)?io\.|new-object\s+(?:system\.)?io\.")
DOTNET_WRITE_MEMBER_RE = re.compile(r"\b(?:streamwriter|filestream)\b|\.(?:delete|moveto|copyto)\s*\(|::(?:delete|move|copy|replace|create|createtext|openwrite|appendtext|writealltext|writealllines|writeallbytes|appendalltext|appendalllines)\b")
# Environment variables that choose which AWS credentials a profile name resolves to: the profile itself, key
# material, the config and credentials files, and the web-identity and container credential providers.
_AWS_ENV = (r"(?:aws_profile|aws_default_profile|aws_access_key_id|aws_secret_access_key|aws_session_token"
            r"|aws_security_token|aws_config_file|aws_shared_credentials_file|aws_role_arn|aws_web_identity_token_file"
            r"|aws_container_(?:credentials|authorization)_[a-z_]*)")
AWS_ENV_NAME_RE = re.compile(_AWS_ENV + "$")
AWS_ENV_ASSIGN_RES = (
    re.compile(r"(?:^|[\s;&|(])(?:export\s+|set\s+|setx\s+)?" + _AWS_ENV + r"\s*="),
    re.compile(r"\$\{?env:" + _AWS_ENV + r"\}?\s*="),
    re.compile(r"\bsetx\s+" + _AWS_ENV + r"\b"),
    re.compile(r"(?<![\w$])env:/?" + _AWS_ENV + r"\b"),
    re.compile(r"setenvironmentvariable\s*\(\s*['\"]?" + _AWS_ENV),
)
INTERPRETER_INLINE_RES = (
    re.compile(r"(?:^|[\s;&|(/])(?:python[\d.]*w?|py|node|nodejs|deno|bun|ruby|perl|php)(?:\.exe)?(?:\s+\S+){0,6}?\s+(?:-[a-z]*[cepr]|--eval|--print|-)(?=\s|$)"),
    re.compile(r"(?:^|[\s;&|(/])(?:python[\d.]*w?|py|node|nodejs|deno|bun|ruby|perl|php)(?:\.exe)?\b[^\n|;&]*<<"),
    re.compile(r"\|\s*(?:python[\d.]*w?|py|node|nodejs|deno|bun|ruby|perl|php)(?:\.exe)?\b"),
)
HTTP_CLIENT_RE = re.compile(r"(?:^|[\s;&|(/])(?:curl|wget|http|https|httpie|invoke-webrequest|iwr|invoke-restmethod|irm)(?:\.exe)?(?=\s|$)|\burllib\b|\brequests\b|http\.client|\bhttpx\b|\bfetch\s*\(|\baxios\b")
HTTP_AUTH_RE = re.compile(r"authorization|bearer|\btoken\b|\s-u\s|--user\b|-headers?\b|gh_token|github_token|x-github")
HTTP_WRITE_RE = re.compile(
    r"-x\s*(?:post|put|patch|delete)\b|--request\s*=?\s*(?:post|put|patch|delete)\b|(?:^|\s)(?:-d|-f|-t)(?=\s|$)|--data|--json\b|--form\b|--upload-file"
    r"|-method\s+(?:post|put|patch|delete)\b|-body\b|method\s*=\s*['\"]?(?:post|put|patch|delete)\b|\.(?:post|put|patch|delete)\s*\("
)
GH_API_SENSITIVE_RE = re.compile(
    r"(?:^|/)(?:dispatches|environments|deployments|pending_deployments|secrets|variables|rulesets|hooks|keys)(?:/|$)"
    r"|/branches/.+/protection|/actions/permissions|/actions/workflows/[^/]+/(?:enable|disable)"
    # A re-run executes a past run (possibly of an Owner-only workflow) with the caller's token.
    r"|/actions/runs/[^/]+/(?:rerun|rerun-failed-jobs)(?:/|$)|/actions/jobs/[^/]+/rerun(?:/|$)"
)

WRITER_PROGRAMS = frozenset({
    "cp", "mv", "tee", "touch", "truncate", "ln", "install", "rsync", "dd", "rm", "rmdir", "unlink",
    "shred", "set-content", "sc", "add-content", "ac", "out-file", "new-item", "ni", "copy-item", "cpi",
    "copy", "move-item", "mi", "move", "rename-item", "rni", "ren", "rename", "remove-item", "ri", "del",
    "erase", "rd", "clear-content", "clc", "tee-object", "export-csv", "export-clixml", "xcopy",
    "robocopy", "mklink", "patch", "set-itemproperty", "sp",
})
DELETE_PROGRAMS = frozenset({"rm", "rmdir", "rd", "del", "erase", "remove-item", "ri"})
# Programs whose non-flag arguments are file targets that receive text from the command line.
CONTENT_WRITERS = frozenset({
    "tee", "tee-object", "set-content", "sc", "add-content", "ac", "out-file", "new-item", "ni", "cp", "mv",
    "copy-item", "cpi", "copy", "move-item", "mi", "move", "install", "rename-item", "rni", "ren",
})
NULL_TARGETS = frozenset({"/dev/null", "nul", "nul:", "$null"})
# Programs that only read the files they name; any other program next to a .yaml/.json path and the Live
# marker may be an in-place editor (yq -i, dasel put, a script).
READ_ONLY_PROGRAMS = frozenset({
    "grep", "egrep", "fgrep", "rg", "ag", "git", "cat", "type", "more", "less", "head", "tail", "wc", "diff",
    "cmp", "select-string", "sls", "findstr", "find", "ls", "dir", "gci", "get-childitem", "get-content", "gc",
    "echo", "printf", "write-output", "write-host", "test-path",
})
ECHO_PROGRAMS = frozenset({"echo", "printf", "write-output", "write", "write-host"})
PYTHON_PROG_RE = re.compile(r"^(?:python[\d.]*w?|py)$")
INTERPRETER_RE = re.compile(r"^(?:python[\d.]*w?|py|node|nodejs|deno|bun|ruby|perl|php)$")
GO_OUTPUT_FLAGS = frozenset({"o", "coverprofile", "cpuprofile", "memprofile", "blockprofile", "mutexprofile", "trace", "outputdir"})
SECRET_SAMPLE_NAMES = (".env", ".env.local", "server.pem", "server.key", "client.pfx", "shioaji.log")
AWS_SECRET_SAMPLE_NAMES = ("credentials", "0123456789abcdef0123456789abcdef01234567.json")
SAFE_ALTERNATIVE = {
    "G1": "Orders are placed only by the Paper Runtime (Risk Authorization -> Broker). Reduce-only commands "
    "(execution-cancel, kill-switch, paper-close-*, simulation-recovery-order, reconcile) stay available.",
    "G2": "Execution, Risk and Broker evidence is written only by the registered CLIs and the Runtime (the broker "
    "CLI creates its own output directories); Live approval is an Owner decision in the repository, never an "
    "agent edit.",
    "G3": "Secrets never enter the transcript. Use a tool health command (for example broker.cmd health) to "
    "check presence, or ask the Owner to read the value in the console.",
    "G4": "Use `aws --profile " + DEV_PROFILE + " ...` (or the AWS MCP connector tools); the SSO admin profile, "
    "the default profile and AWS configuration are Owner-only.",
    "G5": "Remove the secret-looking value, keep secrets in AWS Secrets Manager, and keep order APIs inside "
    "tools/broker/bin/broker.py.",
    "G6": "Dispatch only by exact workflow file name with one `-f action=<value>`; Live promotion and "
    "credential or environment changes are Owner-only in the GitHub UI.",
    "G7": "Use non-destructive git (git stash, git restore --staged, git revert, a new branch) and never "
    "remove a worktree or repository root; ask the Owner for destructive cleanup.",
    "G8": "Harness files (.claude/settings*.json, .claude/launch.json, .claude/hooks/**, .claude/agents/**) and the "
    "safety rule files (rules/security.md, rules/decision-change-control.md, .claude/rules/trading-safety-code.md, "
    ".claude/rules/paper-runtime.md) change only through the Edit tool, which asks the Owner, and are named by their "
    "long paths; hooks, project settings and permission checks cannot be disabled or skipped by the agent.",
    "M": "This subagent is limited by its frontmatter guard (reviewer mode is read-only, the shell included); "
    "report back to the main session instead.",
}


class Ctx:
    """Evaluation context: paths are normalized, lowercased and slash-separated."""

    def __init__(self, project_dir: str, cwd: str, mode: str, env: dict) -> None:
        self.home = _clean_path(os.path.expanduser("~"))
        self.raw_home = os.path.expanduser("~")
        self.project_dir = _clean_path(project_dir)
        self.cwd = _clean_path(cwd) if cwd else self.project_dir
        self.session_cwd = self.cwd
        # None when ctx.cwd is known; "unknown" after a directory change the guard cannot resolve; "protected"
        # when that change goes into or under .claude or a rules directory.
        self.cwd_state = None
        # (cwd, cwd_state) entries pushed by pushd / Push-Location, and the previous directory for `cd -`, in the
        # command being analyzed. Nested shells start from the state of the segment that runs them.
        self.dirstack = []
        self.oldpwd = None
        self._protected_paths = None
        # Unlowered spellings, for reading files on case-sensitive file systems.
        self.raw_project_dir = project_dir or ""
        self.raw_cwd = cwd or self.raw_project_dir
        self.mode = mode
        self.analyses = 0
        self.segments = 0
        self.path_checks = 0
        self.glob_checks = 0
        self.texts = []  # command strings being analyzed, outermost first (variable resolution)
        self.secrets = []
        for name in SECRET_ENV_NAMES:
            value = env.get(name) or ""
            if len(value) >= 8:
                self.secrets.append(value)


class Findings:
    def __init__(self) -> None:
        self.items = []

    def deny(self, group: str, message: str) -> None:
        self._add("deny", group, message)

    def ask(self, group: str, message: str) -> None:
        self._add("ask", group, message)

    def _add(self, decision: str, group: str, message: str) -> None:
        item = (decision, group, message)
        if item not in self.items:
            self.items.append(item)

    def of(self, decision: str) -> list:
        return [item for item in self.items if item[0] == decision]


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

_SHORT_HINT_RE = re.compile(r"~[0-9]")
_SHORT_NAME_RE = re.compile(r"^[^~/]{1,8}~[0-9]+(?:\.[^./]{0,3})?$")
# Long names (lowercase, leading and inner dots removed, as 8.3 generation does) of protected and secret
# path components. An 8.3 alias whose prefix starts one of them may stand for that component.
_PROTECTED_LONG_NAMES = (
    "claude", "aws", "codex", "github", "git", "workspace", "settings", "settingslocal", "launch", "hooks", "agents",
    "execution", "risk", "broker", "worktrees", "credentials", "sso", "cli", "login", "env", "envlocal", "shioaji",
    CREDENTIAL_SCRIPT,
)
MAX_SHORT_EXPANSIONS = 256  # GetLongPathNameW calls per hook call
_short_expansions = [0]


def _win32_components(text: str) -> str:
    """Drop NTFS stream suffixes (name:stream, name::$DATA) and trailing dots and spaces, as Win32 does."""
    if ":" not in text and not re.search(r"[. ](?:/|$)", text):
        return text
    out = []
    for index, part in enumerate(text.split("/")):
        if part in ("", ".", "..") or (index == 0 and re.fullmatch(r"[A-Za-z]:", part)):
            out.append(part)
            continue
        stripped = part.split(":", 1)[0].rstrip(". ")
        out.append(stripped or part)
    return "/".join(out)


def _expand_short_names(text: str) -> str:
    """Expand 8.3 short components (CLAUDE~1) on the longest existing prefix; unchanged when impossible."""
    if os.name != "nt" or not _SHORT_HINT_RE.search(text) or not re.match(r"^[A-Za-z]:/", text):
        return text
    try:
        import ctypes
        get_long = ctypes.windll.kernel32.GetLongPathNameW
    except Exception:
        return text
    parts = text.split("/")
    for cut in range(len(parts), 1, -1):
        prefix = "/".join(parts[:cut])
        if not _SHORT_HINT_RE.search(prefix) or _short_expansions[0] >= MAX_SHORT_EXPANSIONS:
            break
        _short_expansions[0] += 1
        try:
            buffer = ctypes.create_unicode_buffer(32768)
            size = get_long(prefix.replace("/", "\\"), buffer, 32768)
        except Exception:
            return text
        if 0 < size < 32768:
            tail = parts[cut:]
            return buffer.value.replace("\\", "/") + ("/" + "/".join(tail) if tail else "")
    return text


def _clean_path(path: str) -> str:
    text = (path or "").replace("\\", "/").strip()
    text = re.sub(r"^//[?.]/unc/", "//", text, flags=re.I)  # \\?\UNC\server\share
    text = re.sub(r"^//[?.]/", "", text)  # \\?\C:\... and \\.\C:\...
    match = re.match(r"^/([a-zA-Z])(/|$)", text)
    if match:
        text = match.group(1) + ":/" + text[3:]
    if len(text) > 1:
        text = posixpath.normpath(text) if not re.match(r"^[a-zA-Z]:/?$", text) else text[:2] + "/"
    text = _expand_short_names(_win32_components(text))
    return text.lower()


def short_alias_unresolved(path_norm: str) -> bool:
    """True when a component is still an 8.3 alias (not expanded) that may stand for a protected name."""
    if not _SHORT_HINT_RE.search(path_norm):
        return False
    for part in path_norm.split("/"):
        if "~" not in part or not _SHORT_NAME_RE.match(part):
            continue
        prefix = part.split("~", 1)[0].lstrip(".")
        prefixes = {prefix}
        hashed = re.fullmatch(r"([a-z0-9]{1,2})[0-9a-f]{4}", prefix)  # hashed form after many collisions
        if hashed:
            prefixes.add(hashed.group(1))
        if any(name.startswith(candidate) for name in _PROTECTED_LONG_NAMES for candidate in prefixes if candidate):
            return True
    return False


def norm_path(token: str, ctx: Ctx) -> str:
    text = (token or "").strip().strip("\"'").replace("\\", "/")
    lowered = text.lower()
    for prefix in ("${env:userprofile}", "$env:userprofile", "%userprofile%", "${home}", "$home", "$env:home", "~"):
        if lowered == prefix or lowered.startswith(prefix + "/"):
            text = ctx.home + text[len(prefix):]
            break
    match = re.match(r"^/([a-zA-Z])(/|$)", text)
    if match:
        text = match.group(1) + ":/" + text[3:]
    is_absolute = bool(re.match(r"^[a-zA-Z]:", text)) or text.startswith("/")
    if not is_absolute:
        text = ctx.cwd.rstrip("/") + "/" + text
    return _clean_path(text)


def project_relative(path_norm: str, ctx: Ctx) -> str:
    root = ctx.project_dir.rstrip("/") + "/"
    return path_norm[len(root):] if path_norm.startswith(root) else path_norm


# Every secret path contains one of these substrings (or an 8.3 alias), so a token without them needs no
# normalization.
SECRET_HINT_RE = re.compile(r"\.aws|\.env|\.pem|\.key|\.pfx|shioaji\.log|~[0-9]|" + re.escape(CREDENTIAL_SCRIPT), re.I)


def aws_dir_of(ctx) -> str:
    return ctx.home.rstrip("/") + "/.aws"


def secret_shell_path(path_norm: str, ctx) -> bool:
    """is_secret_path, plus the ~/.aws directory itself and globs under it (grep -r x ~/.aws, cat ~/.aws/*)."""
    if is_secret_path(path_norm) or short_alias_unresolved(path_norm):
        return True
    aws_dir = aws_dir_of(ctx)
    if path_norm == aws_dir:
        return True
    return path_norm.startswith(aws_dir + "/") and bool(re.search(r"[*?\[{]", path_norm[len(aws_dir):]))


def is_secret_path(path_norm: str) -> bool:
    if SECRET_DIR_RE.search(path_norm):
        return True
    base = path_norm.rsplit("/", 1)[-1]
    if base.startswith(".env"):
        return True
    if re.match(r"^.+\.(?:pem|key|pfx)$", base):
        return True
    if base == "shioaji.log" or CREDENTIAL_SCRIPT in base:
        return True
    return False


def progname(token: str) -> str:
    """Lowercase program base name the way Win32 resolves it: no drive prefix, stream suffix, trailing dots or .exe."""
    base = (token or "").replace("\\", "/").lower().rstrip("/").rsplit("/", 1)[-1]
    if ":" in base:
        base = re.sub(r"^[a-z]:", "", base).split(":", 1)[0] or base  # C:broker.cmd, broker.cmd::$DATA
    base = base.rstrip(". ") or base  # broker.cmd. and broker.cmd.. open broker.cmd
    return base[:-4] if base.endswith(".exe") else base


# ---------------------------------------------------------------------------
# Content scan (shared with commit_gate.py and the repository false-positive test)
# ---------------------------------------------------------------------------

def content_findings(rel_path: str, text: str, secrets=()) -> list:
    """Return [(group, rule)] for content that must not be written to rel_path."""
    path = (rel_path or "").replace("\\", "/").lower()
    ext = posixpath.splitext(path)[1]
    found = []
    if AWS_KEY_RE.search(text):
        found.append(("G5", "AWS access key id"))
    if PEM_RE.search(text):
        found.append(("G5", "private key block"))
    if SK_RE.search(text):
        found.append(("G5", "API secret key token"))
    for value in secrets:
        if value and value in text:
            found.append(("G5", "value of a secret environment variable"))
            break
    if ext in (".py", ".go") and not ORDER_API_EXEMPT_RE.search(path) and ORDER_API_RE.search(text):
        found.append(("G5", "broker order API call outside tools/broker/bin/broker.py"))
    if ext == ".py" and not SHIOAJI_IMPORT_EXEMPT_RE.search(path) and SHIOAJI_IMPORT_RE.search(text):
        found.append(("G5", "Shioaji SDK import outside tools/broker and tools/market"))
    if ext in (".yaml", ".yml", ".json") and LIVE_MARKER_RE.search(text):
        found.append(("G2", "Live approval marker set to true"))
    if ext == ".py" and not SIM_FALSE_EXEMPT_RE.search(path) and SIM_FALSE_RE.search(text):
        found.append(("G2", "production session flag outside the broker and market session adapters"))
    hook_rx = HOOK_KILL_RE if ext == ".json" else HOOK_KILL_ASSIGN_RE
    if hook_rx.search(text):
        found.append(("G8", "hook-disabling setting"))
    return found


# ---------------------------------------------------------------------------
# G0 reduce-only fast path
# ---------------------------------------------------------------------------

# One unquoted character per repetition (no nested quantifier, so a failed
# match stays linear). Bash forbids "\" because it changes quoting. Inside
# quotes, ( ) and % are literal in Bash, PowerShell and cmd.exe; % and ! are
# limited to one per command so cmd.exe can never expand a %NAME% or !NAME!
# pair. Inside single quotes $ and ! are literal in Bash and PowerShell (and
# mean nothing to cmd.exe). PowerShell also closes quotes with typographic
# quote characters, so those never appear in a PowerShell G0 form.
_PS_TYPOGRAPHIC = "‘’‚‛“”„"
_G0_PARTS = {
    False: (r"[^\s\"'`$;&|<>(){}\[\]*?!#%^~@,\\]", r'"[^"`$!&|<>^;{}\\\r\n]*"', r"'[^'`&|<>^;{}\r\n]*'"),
    True: (r"[^\s\"'`$;&|<>(){}\[\]*?!#%^~@," + _PS_TYPOGRAPHIC + r"]",
           r'"[^"`$!&|<>^;{}\r\n' + _PS_TYPOGRAPHIC + r']*"',
           r"'[^'`&|<>^;{}\r\n" + _PS_TYPOGRAPHIC + r"]*'"),
}
# A line continuation at a token boundary is the same command on one line.
_G0_CONTINUATION = {
    False: re.compile(r"[ \t]+\\\n[ \t]*"),
    True: re.compile(r"[ \t]+`\r?\n[ \t]*"),
}
_G0_STDERR_MERGE = re.compile(r"[ \t]+2>&1[ \t]*$")


def _g0_tokens(command: str, powershell: bool):
    if any(ch in command for ch in "\r\n\x00"):
        return None
    unquoted, double, single = _G0_PARTS[powershell]
    token = "(?:" + unquoted + "|" + double + "|" + single + ")+"
    if not re.fullmatch(r"[ \t]*" + token + r"(?:[ \t]+" + token + r")*[ \t]*", command):
        return None
    tokens = []
    for raw in re.findall(token, command):
        tokens.append(re.sub(r"\"([^\"]*)\"|'([^']*)'", lambda m: m.group(1) if m.group(1) is not None else m.group(2), raw))
    return tokens


def _is_repo_file(token: str, relative: str, ctx: Ctx) -> bool:
    if "/" not in token.replace("\\", "/"):
        return False
    return norm_path(token, ctx) == _clean_path(ctx.project_dir + "/" + relative)


def _g0_broker(tokens: list, ctx: Ctx) -> bool:
    index = None
    if _is_repo_file(tokens[0], "broker.cmd", ctx):
        index = 1
    elif PYTHON_PROG_RE.match(progname(tokens[0])) and "/" not in tokens[0].replace("\\", "/"):
        j = 1
        while j < len(tokens):
            if tokens[j] in ("-B", "-I", "-u", "-E", "-s", "-S", "-3"):
                j += 1
            elif tokens[j] == "-X" and j + 1 < len(tokens) and tokens[j + 1] == "utf8":
                j += 2
            else:
                break
        if j < len(tokens) and _is_repo_file(tokens[j], "tools/broker/bin/broker.py", ctx):
            index = j + 1
    if index is None or index >= len(tokens) or tokens[index] not in G0_BROKER:
        return False
    # Free text after --reason is data; any other argument naming a secret file is not reduce-only.
    for k in range(index + 1, len(tokens)):
        token = tokens[k]
        if tokens[k - 1] == "--reason" or token.startswith("--reason="):
            continue
        if SECRET_HINT_RE.search(token):
            path = norm_path(token, ctx)
            if is_secret_path(path) or short_alias_unresolved(path):
                return False
    return True


def _looks_like_path(token: str) -> bool:
    return "/" in token.replace("\\", "/") or token.startswith(".") or "." in token or bool(_SHORT_HINT_RE.search(token))


def _g0_dispatch(tokens: list) -> bool:
    if len(tokens) < 4 or progname(tokens[0]) != "gh" or "/" in tokens[0].replace("\\", "/"):
        return False
    if tokens[1] != "workflow" or tokens[2] != "run":
        return False
    target = None
    fields = {}
    repo_seen = False
    i = 3
    while i < len(tokens):
        token = tokens[i]
        if token in ("-R", "--repo") or token.startswith("--repo="):
            # Only the canonical repository, named once; any other repository is not a verified G0 form.
            value = token.split("=", 1)[1] if "=" in token else (tokens[i + 1] if i + 1 < len(tokens) else "")
            if repo_seen or value != G0_REPOSITORY:
                return False
            repo_seen = True
            i += 1 if "=" in token else 2
            continue
        if token in ("-f", "--raw-field", "--field"):
            if i + 1 >= len(tokens):
                return False
            pair = tokens[i + 1]
            i += 2
        elif token.startswith("--raw-field=") or token.startswith("--field="):
            pair = token.split("=", 1)[1]
            i += 1
        elif token in ("--ref", "-r"):
            if i + 1 >= len(tokens) or tokens[i + 1] != "main":
                return False
            i += 2
            continue
        elif token == "--ref=main":
            i += 1
            continue
        elif token.startswith("-"):
            return False
        else:
            if target is not None:
                return False
            target = token
            i += 1
            continue
        if "=" not in pair:
            return False
        key, value = pair.split("=", 1)
        if key in fields:
            return False
        fields[key] = value
    if target != "cloud-operations.yml":
        return False
    action = fields.pop("action", None)
    if action not in G0_CLOUD_ACTIONS:
        return False
    if "object_key" in fields:
        if action != RECOVERY_ORDER_ACTION or not RECOVERY_ORDER_KEY_RE.fullmatch(fields.pop("object_key")):
            return False
    if "relative_path" in fields and action not in G0_RELATIVE_PATH_ACTIONS:
        return False
    for key, value in fields.items():
        rx = G0_FIELD_VALUE_RES.get(key)
        if rx is None or not rx.fullmatch(value):
            return False
    return True


def g0_fast_path(command, tool: str, ctx: Ctx) -> bool:
    """True only for a single-segment reduce-only command. Never raises."""
    try:
        if not isinstance(command, str) or len(command) > MAX_G0_CHARS:
            return False
        powershell = tool == "PowerShell"
        text = _G0_CONTINUATION[powershell].sub(" ", command).strip()
        if powershell and text.startswith("&"):
            text = text[1:].lstrip()
        text = _G0_STDERR_MERGE.sub("", text)
        if text.count("%") > 1 or text.count("!") > 1:
            return False
        # A literal secret value must reach the G5 deny, never be written to disk by a reduce-only command.
        if AWS_KEY_RE.search(command) or PEM_RE.search(command) or SK_RE.search(command) or any(v in command for v in ctx.secrets):
            return False
        tokens = _g0_tokens(text, powershell)
        if not tokens:
            return False
        return _g0_broker(tokens, ctx) or _g0_dispatch(tokens)
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Shell tokenizer
# ---------------------------------------------------------------------------

class Segment:
    def __init__(self, tokens: list, out: list, inp: list, heredocs=None, spans=None) -> None:
        self.tokens = tokens
        self.out = out
        self.inp = inp
        self.heredocs = heredocs or []
        self.spans = spans if spans is not None else [None] * len(tokens)
        self.assigns = []
        # "pipe" when the previous segment's output is piped into this one, "paren" when this segment starts
        # right after an opening ( or $( (a subexpression or substitution whose value the previous segment uses).
        self.link = None
        # The command a word list continues after a closing ) of a subexpression inside it (`mv $(x) .claude /tmp`:
        # `.claude /tmp` continues `mv`); its words are analyzed as part of that command too.
        self.cont_of = None
        # Set on the analyzed form of a segment: literal words that can reach it as paths from a pipeline, a
        # subexpression or an earlier segment ($_), directories it runs in (env -C), and how it was started.
        self.pipe_sources = []
        self.paren_sources = []
        self.earlier_sources = []
        self.chdirs = []
        self.via_xargs = False
        self.dialect = None


def _read_heredoc_bodies(text: str, pos: int, pending: list):
    """Consume heredoc bodies that start at pos; return (bodies, new_pos)."""
    bodies = []
    n = len(text)
    for delimiter, strip_tabs in pending:
        lines = []
        while pos < n:
            end = text.find("\n", pos)
            if end == -1:
                end = n
            line = text[pos:end]
            pos = end + 1
            probe = line.lstrip("\t") if strip_tabs else line
            if probe.rstrip("\r") == delimiter:
                break
            lines.append(line)
        bodies.append("\n".join(lines))
    return bodies, min(pos, n)


_PS_DOUBLE_QUOTES = "\"“”„"
_PS_SINGLE_QUOTES = "'‘’‚‛"
_ANSI_SIMPLE = {
    "n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "v": "\v",
    "\\": "\\", "'": "'", '"': '"', "?": "?",
}
_HEX = "0123456789abcdefABCDEF"


def _ansi_c_escape(text: str, i: int):
    """Decode one escape of a Bash $'...' string at text[i] == "\\"; return (chars, next_index)."""
    n = len(text)
    if i + 1 >= n:
        return "\\", i + 1
    c = text[i + 1]
    if c in _ANSI_SIMPLE:
        return _ANSI_SIMPLE[c], i + 2
    for prefix, size in (("x", 2), ("u", 4), ("U", 8)):
        if c == prefix:
            j = i + 2
            while j < n and j < i + 2 + size and text[j] in _HEX:
                j += 1
            if j == i + 2:
                return "\\" + c, i + 2
            try:
                return chr(int(text[i + 2:j], 16)), j
            except (ValueError, OverflowError):
                return "", j
    if c in "01234567":
        j = i + 1
        while j < n and j < i + 4 and text[j] in "01234567":
            j += 1
        return chr(int(text[i + 1:j], 8) & 0xFF), j
    if c == "c" and i + 2 < n:
        return chr(ord(text[i + 2]) & 0x1F), i + 3
    return "\\" + c, i + 2


_COMMENT_BOUNDARY = " \t\r\n;&|()"

# PowerShell assignment heads: `$r = cmd`, `[string]$r = cmd`, `$script:r = cmd`, `$a, $b = cmd`, `$r += cmd`.
# The value of an assignment is a command, so the command behind the head is analyzed as the program.
_PS_ASSIGN_OP_RE = re.compile(r"^(?:[-+*/%]|\?\?)?=$")
_PS_CAST_RE = re.compile(r"^\[[^\s=]*\]$")
_PS_ASSIGN_TARGET_RE = re.compile(r"^(?:\[[^\s=\]]*(?:\[\])?\])*\$[^\s=]*,?$")
_PS_FUSED_HEAD_RE = re.compile(r"^(?:\[[^\s=\]]*(?:\[\])?\])*\$[^\s=]+?(?:[-+*/%]|\?\?)?=$")
_PS_FUSED_ASSIGN_RE = re.compile(r"^((?:\[[^\s=\]]*(?:\[\])?\])*\$[^\s=]+?(?:[-+*/%]|\?\?)?=)([^=].*)$", re.S)
_PS_FUSED_OP_RE = re.compile(r"^((?:[-+*/%]|\?\?)?=)([^=].*)$", re.S)


def _split_assignment_head(tokens: list, spans: list, text: str) -> None:
    """Split `$r=git` and `$r =git` at the head of a segment into the assignment and the command word (in place)."""
    k = 0
    while k < len(tokens) and k < 16:
        token = tokens[k]
        match = _PS_FUSED_ASSIGN_RE.match(token)
        if match is None and k > 0 and (_PS_ASSIGN_TARGET_RE.match(tokens[k - 1]) or _PS_CAST_RE.match(tokens[k - 1])):
            match = _PS_FUSED_OP_RE.match(token)
        if match:
            head, rest = match.group(1), match.group(2)
            span = spans[k]
            if span and text[span[0]:span[0] + len(head)] == head:
                head_span, rest_span = (span[0], span[0] + len(head)), (span[0] + len(head), span[1])
            else:
                head_span = rest_span = span
            tokens[k:k + 1] = [head, rest]
            spans[k:k + 1] = [head_span, rest_span]
            return
        if _PS_ASSIGN_TARGET_RE.match(token) or _PS_CAST_RE.match(token) or token == ",":
            k += 1
            continue
        return


_BRACE_GROUP_RE = re.compile(r"(?<!\$)\{([^{}]*)\}")
_BRACE_RANGE_RE = re.compile(r"^(-?[0-9]{1,6})\.\.(-?[0-9]{1,6})(?:\.\.(-?[0-9]{1,4}))?$|^([A-Za-z])\.\.([A-Za-z])$")
MAX_BRACE_WORDS = 64


def _brace_choices(body: str):
    """Alternatives of one Bash brace group body, or None when it is not a brace expansion."""
    match = _BRACE_RANGE_RE.match(body)
    if match:
        if match.group(4):
            lo, hi = ord(match.group(4)), ord(match.group(5))
            step = 1 if hi >= lo else -1
            return [chr(c) for c in range(lo, hi + step, step)][:MAX_BRACE_WORDS]
        lo, hi = int(match.group(1)), int(match.group(2))
        step = abs(int(match.group(3) or 1)) or 1
        step = step if hi >= lo else -step
        return [str(v) for v in range(lo, hi + (1 if step > 0 else -1), step)][:MAX_BRACE_WORDS]
    if "," in body:
        return body.split(",")
    return None


def expand_braces(word: str, limit: int = MAX_BRACE_WORDS) -> list:
    """Bash brace expansion of one word ({a,b}, {1..3}); [word] when there is none. Bounded."""
    out = []
    pending = [word]
    while pending and len(out) < limit:
        current = pending.pop(0)
        for match in _BRACE_GROUP_RE.finditer(current):
            choices = _brace_choices(match.group(1))
            if choices is not None:
                for choice in choices:
                    pending.append(current[:match.start()] + choice + current[match.end():])
                    if len(pending) + len(out) >= limit:
                        break
                break
        else:
            if current not in out:
                out.append(current)
    return out or [word]


def tokenize(text: str, backtick_separates: bool, dialect=None, comments=None, hash_comments=True, brace_words=None) -> list:
    """Quote-aware split into segments. Never raises; unbalanced quotes run to the end.

    brace_words (default: True for BASH) keeps `{` and `}` inside a word
    (HEAD@{1}, a{b,c}, ${x}, find's {}); only a standalone `{` or `}` separates
    commands. In BASH an unquoted brace expansion in a word becomes the words it
    expands to, as the shell does. With brace_words False (the PowerShell
    default) every brace separates, as a script block does.

    dialect BASH applies backslash escapes, backslash-newline continuation and
    $'...' strings; PWSH applies backtick escapes and continuation and treats
    typographic quotes as quotes; None keeps both escape characters literal.
    Heredoc bodies and PowerShell here-strings are data: they are attached to
    their segment (heredocs) or kept as one token, never split into commands.
    Each command token records its (start, end) span in text.
    In BASH and PWSH an unquoted # that starts a word (after a blank, a line
    break or one of ; & | ( )) starts a comment up to the end of the line, and
    PWSH <# ... #> is a block comment; comment text is skipped and its span is
    appended to `comments` when given. cmd.exe has no # comments: text of
    unknown shell is tokenized with hash_comments=False.
    """
    bash = dialect == BASH
    pwsh = dialect == PWSH
    keep_braces = bash if brace_words is None else brace_words
    double_quotes = _PS_DOUBLE_QUOTES if pwsh else '"'
    single_quotes = _PS_SINGLE_QUOTES if pwsh else "'"
    segments = []
    state = {"tokens": [], "spans": [], "out": [], "inp": [], "docs": [], "buf": [], "has": False,
             "pending": None, "start": None, "brace": False, "link": None, "cont": None}
    pending_docs = []
    paren_stack = []  # for each open ( or $(: the command it sits inside, or None for a group or subshell

    def begin(pos: int) -> None:
        if state["start"] is None:
            state["start"] = pos
        state["has"] = True

    def flush_token(pos: int) -> None:
        if state["has"]:
            token = "".join(state["buf"])
            pending = state["pending"]
            words = expand_braces(token) if bash and state["brace"] else [token]
            if pending == "out":
                state["out"].extend(words)
            elif pending == "in":
                state["inp"].extend(words)
            else:
                span = (pos if state["start"] is None else state["start"], pos)
                state["tokens"].extend(words)
                state["spans"].extend([span] * len(words))
            state["pending"] = None
        state["buf"] = []
        state["has"] = False
        state["start"] = None
        state["brace"] = False

    def flush_segment(pos: int) -> None:
        flush_token(pos)
        if state["tokens"] and state["tokens"][0][:1] in ("$", "["):
            _split_assignment_head(state["tokens"], state["spans"], text)
        if state["tokens"] or state["out"] or state["inp"] or state["docs"]:
            segment = Segment(state["tokens"], state["out"], state["inp"], state["docs"], state["spans"])
            segment.link = state["link"]
            segment.cont_of = state["cont"]
            state["link"] = None
            state["cont"] = None
            segments.append(segment)
        state["tokens"], state["spans"], state["out"], state["inp"], state["docs"] = [], [], [], [], []
        state["pending"] = None

    def link_next(kind) -> None:
        # The next segment that holds words is fed by a pipe or is a subexpression; a pipe link wins.
        state["link"] = state["link"] if state["link"] == "pipe" and kind == "paren" else kind

    def open_paren(pos: int) -> None:
        """Flush at an opening ( / $( / <(. Inside a command's words it is a subexpression of that command."""
        inside = bool(state["tokens"]) or state["has"] or state["cont"] is not None
        before = len(segments)
        pending = state["cont"]
        flush_segment(pos)
        if not inside:
            paren_stack.append(None)
            return
        if len(segments) > before:
            outer = segments[-1].cont_of or segments[-1]
        else:
            outer = pending
            state["cont"] = None
        paren_stack.append(outer)
        link_next("paren")

    def close_paren(pos: int) -> None:
        flush_segment(pos)
        state["link"] = None
        state["cont"] = paren_stack.pop() if paren_stack else None

    quote = None
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if quote == "'":
            if c in single_quotes:
                quote = None
            else:
                state["buf"].append(c)
            i += 1
            continue
        if quote == "ansi":
            if c == "\\":
                chars, i = _ansi_c_escape(text, i)
                state["buf"].append(chars)
                continue
            if c == "'":
                quote = None
            else:
                state["buf"].append(c)
            i += 1
            continue
        if quote == '"':
            if c in double_quotes:
                quote = None
                i += 1
                continue
            if bash and c == "\\" and i + 1 < n:
                following = text[i + 1]
                if following == "\n":
                    i += 2
                    continue
                if following in '$`"\\':
                    state["buf"].append(following)
                    i += 2
                    continue
            if pwsh and c == "`":
                if i + 1 < n:
                    state["buf"].append(text[i + 1])
                i += 2
                continue
            if c != "`" or backtick_separates:
                state["buf"].append(c)
            i += 1
            continue
        if bash and c == "\\":
            if i + 1 < n and text[i + 1] == "\n":
                i += 2  # line continuation: same token, same command
                continue
            begin(i)
            state["buf"].append(text[i + 1] if i + 1 < n else c)
            i += 2
            continue
        if pwsh and c == "`":
            if i + 1 < n and text[i + 1] == "\n":
                i += 2
                continue
            if i + 2 < n and text[i + 1] == "\r" and text[i + 2] == "\n":
                i += 3
                continue
            if i + 1 < n:
                begin(i)
                state["buf"].append(text[i + 1])
            i += 2
            continue
        if hash_comments and (bash or pwsh) and not state["has"] and (i == 0 or text[i - 1] in _COMMENT_BOUNDARY):
            if c == "#":
                end = text.find("\n", i)
                end = n if end == -1 else end
                if comments is not None:
                    comments.append((i, end))
                i = end
                continue
            if pwsh and c == "<" and i + 1 < n and text[i + 1] == "#":
                end = text.find("#>", i + 2)
                end = n if end == -1 else end + 2
                if comments is not None:
                    comments.append((i, end))
                i = end
                continue
        if bash and c == "$" and i + 1 < n and text[i + 1] in "'\"":
            begin(i)
            quote = "ansi" if text[i + 1] == "'" else '"'
            i += 2
            continue
        if c == "@" and i + 2 < n and text[i + 1] in "'\"" and text[i + 2] in "\r\n":
            closing = "\n" + text[i + 1] + "@"
            end = text.find(closing, i + 2)
            end = n if end == -1 else end
            begin(i)
            state["buf"].append(text[i + 2:end].lstrip("\r\n"))
            i = end + len(closing)
            continue
        if c in double_quotes or c in single_quotes:
            begin(i)
            quote = '"' if c in double_quotes else "'"
            i += 1
            continue
        if c == "`":
            if backtick_separates:
                flush_segment(i)
                state["cont"] = None
            i += 1
            continue
        if c in " \t\f\v":
            flush_token(i)
            i += 1
            continue
        if c in "<>":
            current = "".join(state["buf"])
            if state["has"] and (current.isdigit() or current == "*"):
                state["buf"], state["has"], state["start"] = [], False, None
            else:
                flush_token(i)
            if c == ">":
                j = i + 1
                if j < n and text[j] in ">|":
                    j += 1
                if j < n and text[j] == "&":
                    # >&N duplicates and >&- closes a file descriptor; >&word (any other word) sends stdout and
                    # stderr to the file word, the same as &>word.
                    k = j + 1
                    while k < n and text[k] in " \t":
                        k += 1
                    m = k
                    while m < n and text[m].isdigit():
                        m += 1
                    if m == k and m < n and text[m] == "-":
                        m += 1
                    if m > k and (m >= n or text[m] in " \t\r\n;&|()<>"):
                        i = m
                        continue
                    state["pending"] = "out"
                    i = j + 1
                    continue
                state["pending"] = "out"
                i = j
                continue
            if i + 1 < n and text[i + 1] == "(":
                open_paren(i)
                i += 2
                continue
            if i + 1 < n and text[i + 1] == "<":
                j = i + 2
                if j < n and text[j] == "<":
                    i = j + 1
                    continue
                strip_tabs = j < n and text[j] == "-"
                if strip_tabs:
                    j += 1
                while j < n and text[j] in " \t":
                    j += 1
                delimiter = []
                while j < n and text[j] not in " \t\r\n;&|<>()":
                    if text[j] not in "\"'\\":
                        delimiter.append(text[j])
                    j += 1
                if delimiter:
                    pending_docs.append(("".join(delimiter), strip_tabs))
                i = j
                continue
            state["pending"] = "in"
            i += 1
            continue
        if c == "&":
            if i + 1 < n and text[i + 1] == ">":
                flush_token(i)
                j = i + 2
                if j < n and text[j] == ">":
                    j += 1
                state["pending"] = "out"
                i = j
                continue
            flush_segment(i)
            state["link"] = None
            state["cont"] = None
            i += 2 if i + 1 < n and text[i + 1] == "&" else 1
            continue
        if c == "|":
            flush_segment(i)
            double = i + 1 < n and text[i + 1] == "|"
            state["link"] = None if double else "pipe"  # || is a list operator; | and |& are pipes
            state["cont"] = None
            i += 2 if i + 1 < n and text[i + 1] in "|&" else 1
            continue
        if c == "\n" and pending_docs:
            flush_token(i)
            bodies, i = _read_heredoc_bodies(text, i + 1, pending_docs)
            state["docs"].extend(bodies)
            pending_docs = []
            flush_segment(i)
            continue
        if keep_braces and c in "{}":
            # Inside a word, or a `{` that starts a word ({a,b}, {}): part of the word. A standalone `{` or `}`
            # (a group or script block delimiter) separates commands.
            if state["has"] or (c == "{" and i + 1 < n and text[i + 1] not in " \t\r\n\f\v;&|<>()"):
                begin(i)
                state["buf"].append(c)
                if c == "{":
                    state["brace"] = True
                i += 1
                continue
        if c in ";\n\r(){}":
            # A ( inside a command's words (`Remove-Item -Path (Resolve-Path x)`) is a subexpression whose value
            # that command uses; a ( that starts a command is a group or subshell of its own.
            if c == "(":
                open_paren(i)
            elif c == ")":
                close_paren(i)
            else:
                flush_segment(i)
                if c == ";":
                    state["link"] = None
                state["cont"] = None  # ; a line break or a block brace starts a new command
            i += 1
            continue
        if c == "$" and i + 1 < n and text[i + 1] == "(":
            open_paren(i)
            i += 2
            continue
        begin(i)
        state["buf"].append(c)
        i += 1
    flush_segment(n)
    return segments


def substitution_bodies(text: str, dialect=None) -> list:
    """$(...) bodies, and `...` bodies unless the text is PowerShell (where ` is an escape)."""
    bodies = re.findall(r"\$\(([^()]*)\)", text)
    if dialect != PWSH:
        bodies += re.findall(r"`([^`]+)`", text)
    return [body for body in bodies if body.strip() and body != text]


# ---------------------------------------------------------------------------
# Wrapper unwrapping
# ---------------------------------------------------------------------------

_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SIMPLE_WRAPPERS = frozenset({
    "sudo", "doas", "nohup", "time", "command", "builtin", "exec", "noglob", "nocorrect",
    "call", "caffeinate", ".", "&",
})
# Reserved words that may start a segment in front of the real command (Bash, PowerShell and cmd.exe).
SHELL_KEYWORDS = frozenset({"if", "then", "elif", "else", "elseif", "while", "until", "do", "!", "coproc", "return"})
_CMD_IF_KEYWORDS = frozenset({"exist", "defined", "errorlevel", "cmdextversion"})
_CMD_COMPARE = frozenset({"==", "equ", "neq", "lss", "leq", "gtr", "geq"})
# Wrappers that take options before the command: (options that take a value, positional arguments before it).
_OPTION_WRAPPERS = {
    "nice": (frozenset({"-n", "--adjustment"}), 0),
    "stdbuf": (frozenset({"-i", "-o", "-e", "--input", "--output", "--error"}), 0),
    "timeout": (frozenset({"-s", "--signal", "-k", "--kill-after"}), 1),
    "xargs": (frozenset({"-n", "-s", "-I", "-L", "-P", "-d", "-E", "-a", "--max-args", "--max-chars",
                         "--max-procs", "--delimiter", "--arg-file", "--eof", "--max-lines"}), 0),
    "setsid": (frozenset(), 0),
    "ionice": (frozenset({"-c", "--class", "-n", "--classdata", "-p", "--pid", "-P", "--pgid", "-u", "--uid"}), 0),
    "winpty": (frozenset(), 0),
    "chronic": (frozenset(), 0),
    "unbuffer": (frozenset(), 0),
    "taskset": (frozenset(), 1),
    "chrt": (frozenset(), 1),
    "watch": (frozenset({"-n", "--interval", "-q", "--equexit"}), 0),  # watch runs `sh -c "<arguments>"`
    "flock": (frozenset({"-w", "--wait", "--timeout", "-E", "--conflict-exit-code"}), 1),
}
_SHELLS = frozenset({"bash", "sh", "zsh", "dash", "ksh", "fish", "busybox"})


_ARGUMENT_ARRAY_RE = re.compile(r"(?i)-(?:argumentlist|args)\s+@\(([^()]*)\)")
_FILEPATH_RE = re.compile(r"(?i)-filepath\s+('[^']*'|\"[^\"]*\"|[^\s;|&()]+)")
_CMD_RUN_SWITCH_RE = re.compile(r"^/{1,2}([ckr])(.*)$", re.I | re.S)  # /c, //c (Git Bash), /cCOMMAND
_CMD_OTHER_SWITCH_RE = re.compile(r"^/{1,2}(?:[a-z](?::\S*)?|\?)$", re.I)


def _skip_cmd_condition(tokens: list, k: int) -> int:
    """After a cmd.exe `if`, skip [/i] [not] and the condition; a Bash `if` is followed by a command (unchanged)."""
    j = k
    while j < len(tokens) and tokens[j].lower() in ("/i", "not"):
        j += 1
    if j < len(tokens):
        word = tokens[j].lower()
        if word in _CMD_IF_KEYWORDS:
            return j + 2
        if "==" in word and word != "==":
            return j + 1
        if j + 1 < len(tokens) and tokens[j + 1].lower() in _CMD_COMPARE:
            return j + 3
    return k


def _skip_prefix(tokens: list, through_cmd: bool = False) -> tuple:
    """Return (index of the real program, assigned names, files written by `time -o`). Pure: no findings.

    Skips assignments, shell reserved words (and a cmd.exe if-condition), simple
    wrappers with their options (sudo, time -p, command -p, exec -a NAME, ...),
    option-taking wrappers (nice, timeout, xargs, setsid, ionice, winpty, flock,
    watch, ...), env with assignments, and with through_cmd a separate cmd /c
    switch. env -S, flock -c and a bare env stop at the wrapper for unwrap().
    """
    k = 0
    n = len(tokens)
    assigns = []
    writes = []
    for _ in range(64):
        if k >= n:
            break
        token = tokens[k]
        low = token.lower()
        if _ASSIGN_RE.match(token):
            assigns.append(token.split("=", 1)[0].lower())
            k += 1
            continue
        # PowerShell assignment: the command after `$r =` (or `[type]$a, $b +=`, `$r=`) is what runs.
        if _PS_ASSIGN_OP_RE.match(token) or _PS_FUSED_HEAD_RE.match(token):
            k += 1  # `${r} = cmd` leaves the bare operator at the head once the braces split the segment
            continue
        j = k
        while j < n and j - k < 16 and (_PS_ASSIGN_TARGET_RE.match(tokens[j]) or _PS_CAST_RE.match(tokens[j]) or tokens[j] == ","):
            j += 1
        if j > k and j < n and _PS_ASSIGN_OP_RE.match(tokens[j]) and any("$" in t for t in tokens[k:j]):
            k = j + 1
            continue
        if low in SHELL_KEYWORDS:
            k = _skip_cmd_condition(tokens, k + 1) if low == "if" else k + 1
            continue
        prog = progname(token)
        if prog in _SIMPLE_WRAPPERS:
            if prog == "command" and k + 1 < n and tokens[k + 1] in ("-v", "-V"):
                break
            j = k + 1
            if prog in ("sudo", "doas"):
                while j < n and tokens[j].startswith("-"):
                    j += 2 if tokens[j] in ("-u", "-g", "-C", "-h", "-p", "-U", "-D", "--chdir", "-R", "--chroot") else 1
            elif prog == "time":
                while j < n and tokens[j].startswith("-"):
                    if tokens[j] in ("-f", "--format", "-o", "--output"):
                        if tokens[j] in ("-o", "--output") and j + 1 < n:
                            writes.append(tokens[j + 1])
                        j += 2
                    else:
                        if tokens[j].startswith("--output="):
                            writes.append(tokens[j].split("=", 1)[1])
                        j += 1
            elif prog == "command":
                while j < n and tokens[j] == "-p":
                    j += 1
            elif prog == "exec":
                while j < n and tokens[j].startswith("-"):
                    j += 2 if tokens[j] == "-a" else 1
            k = j
            continue
        if prog in _OPTION_WRAPPERS:
            value_flags, positionals = _OPTION_WRAPPERS[prog]
            j = k + 1
            while j < n and tokens[j].startswith("-"):
                j += 2 if tokens[j] in value_flags else 1
            if prog == "flock" and j + 1 < n and tokens[j + 1] in ("-c", "--command"):
                break  # flock FILE -c "command": unwrap() analyzes the string
            k = j + positionals
            continue
        if prog == "env":
            j = k + 1
            while j < n:
                if tokens[j] in ("-u", "--unset", "-C", "--chdir"):
                    j += 2
                elif tokens[j] in ("-S", "--split-string"):
                    return k, assigns, writes
                elif re.match(r"^-[A-Za-z]+$", tokens[j]) and re.search(r"[uCS]", tokens[j]):
                    # A cluster: -u NAME and -C DIR take the rest of the cluster or the next word (env -iC DIR).
                    match = re.search(r"[uCS]", tokens[j])
                    if match.group(0) == "S":
                        return k, assigns, writes  # env -iS 'cmd': unwrap() fails closed on the split string
                    j += 1 if match.end() < len(tokens[j]) else 2
                elif _ASSIGN_RE.match(tokens[j]):
                    assigns.append(tokens[j].split("=", 1)[0].lower())
                    j += 1
                elif tokens[j].startswith("-"):
                    j += 1
                else:
                    break
            if j >= n:
                break  # bare env dumps the environment: it stays the program
            k = j
            continue
        if through_cmd and prog == "cmd":
            j = k + 1
            while j < n and not _CMD_RUN_SWITCH_RE.match(tokens[j]) and _CMD_OTHER_SWITCH_RE.match(tokens[j]):
                j += 1
            if j < n and re.fullmatch(r"/{1,2}[ckr]", tokens[j], re.I):
                k = j + 1
                continue
            break
        break
    return min(k, n), assigns, writes


def command_tokens(tokens: list) -> list:
    """The tokens of the real command behind keywords, wrappers and a cmd /c switch (shared with commit_gate)."""
    return tokens[_skip_prefix(tokens, through_cmd=True)[0]:]


def _join_cmd_body(parts: list) -> str:
    """Rebuild a command line from argv the way PowerShell and MSYS pass it: arguments with blanks are quoted."""
    if len(parts) <= 1:
        return " ".join(parts)
    return " ".join('"%s"' % part if re.search(r"\s", part) and '"' not in part else part for part in parts)


def _flag_candidates(tokens: list) -> list:
    """Segments that still start with an option (from a wrapper the guard does not know): try the next words."""
    starts = [k for k, token in enumerate(tokens) if not token.startswith("-")][:2]
    return [tokens[k:] for k in starts]


def _prefix_chdirs(prefix: list) -> list:
    """Directories that wrappers skipped by _skip_prefix run the command in: env -C/--chdir, sudo -D/--chdir."""
    dirs = []
    k = 0
    while k < len(prefix):
        prog = progname(prefix[k])
        if prog not in ("env", "sudo", "doas"):
            k += 1
            continue
        letter = "C" if prog == "env" else "D"
        other_values = ("-u", "--unset") if prog == "env" else ("-u", "-g", "-C", "-h", "-p", "-U", "-R", "--chroot")
        j = k + 1
        while j < len(prefix) and prefix[j].startswith("-"):
            token = prefix[j]
            if token in other_values:
                j += 2
                continue
            if token == "--chdir" or token == "-" + letter:
                if j + 1 < len(prefix):
                    dirs.append(prefix[j + 1])
                j += 2
                continue
            if token.startswith("--chdir="):
                dirs.append(token.split("=", 1)[1])
            elif not token.startswith("--") and letter in token[1:]:
                rest = token[1:].split(letter, 1)[1]
                if rest:
                    dirs.append(rest)
                elif j + 1 < len(prefix):
                    dirs.append(prefix[j + 1])
                    j += 1
            j += 1
        k = j
    return dirs


def unwrap(segment: Segment, ctx: Ctx, depth: int, findings: Findings, dialect=None) -> list:
    tokens = list(segment.tokens)
    assigns = []
    writes = []
    chdirs = []
    via_xargs = False
    for _ in range(32):
        k, more, written = _skip_prefix(tokens)
        assigns += more
        writes += written
        if k:
            chdirs += _prefix_chdirs(tokens[:k])
            via_xargs = via_xargs or any(progname(t) in ("xargs", "parallel") for t in tokens[:k])
        tokens = tokens[k:]
        if tokens and dialect is None and len(tokens[0]) > 1 and tokens[0].startswith("@"):
            tokens = [tokens[0][1:]] + tokens[1:]  # cmd.exe echo-off prefix: @rd is rd
            continue
        if not tokens:
            break
        prog = progname(tokens[0])
        rest = tokens[1:]
        low = [t.lower() for t in rest]
        if prog == "env":
            for j, token in enumerate(rest):
                if token in ("-S", "--split-string") and j + 1 < len(rest):
                    analyze_command_string(" ".join(rest[j + 1:]), ctx, depth + 1, findings, BASH)
                    return []
            tokens = ["env"]
            break
        if prog == "flock":
            for j, token in enumerate(rest):
                if token in ("-c", "--command") and j + 1 < len(rest):
                    analyze_command_string(rest[j + 1], ctx, depth + 1, findings, BASH)
                    return []
            break
        if prog == "script":
            for j, token in enumerate(rest):
                if token in ("-c", "--command") and j + 1 < len(rest):
                    analyze_command_string(rest[j + 1], ctx, depth + 1, findings, BASH)
                    return []
                if token.startswith("--command="):
                    analyze_command_string(token.split("=", 1)[1], ctx, depth + 1, findings, BASH)
                    return []
            break
        if prog == "runas":
            body = [t for t in rest if not t.startswith("/")]
            analyze_command_string(" ".join(body), ctx, depth + 1, findings, None)
            return []
        if prog in _SHELLS:
            for j, token in enumerate(rest):
                if re.match(r"^-[a-z]*c[a-z]*$", token.lower()) and j + 1 < len(rest):
                    analyze_command_string(rest[j + 1], ctx, depth + 1, findings, BASH)
                    return []
            positional = [t for t in rest if not t.startswith("-")]
            if not positional:
                return []
            tokens = positional
            continue
        if prog == "cmd":
            for j, token in enumerate(rest):
                match = _CMD_RUN_SWITCH_RE.match(token)
                if match:
                    body = ([match.group(2)] if match.group(2) else []) + rest[j + 1:]
                    analyze_command_string(_join_cmd_body(body), ctx, depth + 1, findings, None)
                    # cmd /c strips the first and the last quote when the line starts with one.
                    if len(body) > 1 and re.search(r"\s", body[0]):
                        analyze_command_string(" ".join(body), ctx, depth + 1, findings, None)
                    return []
                if not _CMD_OTHER_SWITCH_RE.match(token):
                    findings.deny("G8", "cmd arguments the guard cannot parse; use `cmd /c <command>`.")
                    return []
            return []
        if prog in ("powershell", "pwsh"):
            j = 0
            workdir = []
            while j < len(rest):
                flag = low[j]
                if flag in ("-command", "-c", "-com", "-comm", "-comma", "-comman", "-cmd"):
                    body = " ".join(rest[j + 1:])
                    _run_in_dirs(ctx, workdir, lambda: analyze_command_string(body, ctx, depth + 1, findings, PWSH))
                    return []
                if flag in ("-workingdirectory", "-wd") and j + 1 < len(rest):
                    workdir = [rest[j + 1]]
                    j += 2
                    continue
                if flag in ("-encodedcommand", "-enc", "-en", "-e", "-ec", "-encoded", "-encodedc"):
                    if j + 1 >= len(rest):
                        findings.deny("G8", "Encoded PowerShell command is missing its payload.")
                        return []
                    try:
                        decoded = base64.b64decode(rest[j + 1], validate=False).decode("utf-16-le")
                    except (binascii.Error, ValueError, UnicodeDecodeError):
                        findings.deny("G8", "Encoded PowerShell command could not be decoded for inspection.")
                        return []
                    analyze_command_string(decoded, ctx, depth + 1, findings, PWSH)
                    return []
                if flag in ("-file", "-f"):
                    tokens = rest[j + 1:]
                    break
                if flag in ("-executionpolicy", "-ep", "-ex", "-windowstyle", "-w", "-inputformat", "-outputformat",
                            "-version", "-v", "-configurationname", "-workingdirectory", "-wd", "-settingsfile"):
                    j += 2
                    continue
                if flag.startswith("-"):
                    j += 1
                    continue
                body = " ".join(rest[j:])
                _run_in_dirs(ctx, workdir, lambda: analyze_command_string(body, ctx, depth + 1, findings, PWSH))
                return []
            else:
                return []
            continue
        if prog in ("iex", "invoke-expression", "eval"):
            body = [t for t in rest if t.lower() not in ("-command",)]
            state = analyze_command_string(" ".join(body), ctx, depth + 1, findings, BASH if prog == "eval" else PWSH)
            if state is not None:
                _cwd_restore(ctx, state)  # eval and iex run in this shell: a directory change persists
            return []
        if prog in ("start-process", "saps", "start"):
            body = []
            array_at = None
            workdir = []
            j = 0
            while j < len(rest):
                flag = low[j]
                if flag in ("-argumentlist", "-args") and j + 1 < len(rest) and rest[j + 1] == "@":
                    array_at = len(body)  # -ArgumentList @(...): the tokenizer cut the segment at "("
                    j += 2
                    continue
                if flag in ("-filepath", "-argumentlist", "-args", "/b", "/wait", "/min", "/max", "-wait", "-nonewwindow", "-passthru", "-usenewenvironment"):
                    j += 1
                    continue
                if flag in ("-workingdirectory", "/d") and j + 1 < len(rest):
                    workdir = [rest[j + 1]]
                if flag in ("-verb", "-workingdirectory", "-windowstyle", "-redirectstandardoutput", "-redirectstandarderror", "-redirectstandardinput", "-credential", "/d"):
                    j += 2
                    continue
                body.append(rest[j])
                j += 1
            # -ArgumentList 'a','b' is an array; Start-Process joins its items with spaces.
            body = [piece for item in body for piece in item.split(",") if piece != ""]
            if array_at is None:
                line = " ".join(body)
                _run_in_dirs(ctx, workdir, lambda: analyze_command_string(line, ctx, depth + 1, findings, dialect))
                return []
            # The literal @(...) lists of this command (every one, since the segment no longer says which).
            current = ctx.texts[-1] if ctx.texts else ""
            lists = [_literal_items(m.group(1), True) for m in _ARGUMENT_ARRAY_RE.finditer(current)]
            if not body:  # -FilePath after the array sits in a later segment
                body = [m.group(1).strip("'\"") for m in _FILEPATH_RE.finditer(current)][:1]
            if not lists or any(items is None for items in lists):
                lines = [_join_cmd_body(body + ["@"])]
            else:
                lines = [_join_cmd_body(body + items) for items in lists]
            for line in lines:
                _run_in_dirs(ctx, workdir, lambda: analyze_command_string(line, ctx, depth + 1, findings, dialect))
            return []
        if prog == "wsl":
            j = 0
            while j < len(rest) and rest[j].startswith("-"):
                if low[j] == "--cd" and j + 1 < len(rest):
                    chdirs.append(rest[j + 1])
                j += 2 if low[j] in ("-d", "--distribution", "-u", "--user", "--cd") else 1
            tokens = rest[j:]
            continue
        break
    if writes:
        check_write_targets(writes, ctx, findings)
    if not tokens and not (segment.out or segment.inp):
        return []
    finals = [Segment(tokens, segment.out, segment.inp, segment.heredocs)]
    if tokens and tokens[0].startswith("-") and len(tokens) > 1:
        finals += [Segment(candidate, [], []) for candidate in _flag_candidates(tokens)]
    for final in finals:
        final.assigns = assigns
        final.chdirs = chdirs
        final.via_xargs = via_xargs
        final.dialect = dialect
    return finals


# ---------------------------------------------------------------------------
# Command analysis
# ---------------------------------------------------------------------------

BASH_STDIN_SHELLS = _SHELLS | {"source"}
PWSH_STDIN_SHELLS = frozenset({"pwsh", "powershell", "iex", "invoke-expression"})
_PROTECTED_PATH_TEXT_RE = re.compile(r"(?<![\w:./~${}%-])[\w:./~${}%-]{0,300}?(?:\.claude(?![\w-])|workspace/|\.github/workflows|\.aws/|rules/)[\w./*-]*")


def inline_interpreter(low: str) -> bool:
    return any(rx.search(low) for rx in INTERPRETER_INLINE_RES)


def _strip_launchers(tokens: list) -> list:
    return tokens[_skip_prefix(tokens)[0]:]


def _segment_program(segment: Segment) -> str:
    tokens = _strip_launchers(segment.tokens)
    return progname(tokens[0]) if tokens else ""


_DIR_CHANGE_PROGS = frozenset({"cd", "chdir", "set-location", "sl"})
_DIR_PUSH_PROGS = frozenset({"pushd", "push-location"})
_DIR_POP_PROGS = frozenset({"popd", "pop-location"})
_DIR_INTO_PROTECTED_RE = re.compile(r"(?:^|[\\/])(?:\.claude(?:[\\/]rules)?|rules)(?:$|[\\/])")
_DIR_ROTATE_RE = re.compile(r"^[+-][0-9]+$")


def _cwd_snapshot(ctx: Ctx) -> tuple:
    return ctx.cwd, ctx.cwd_state, tuple(ctx.dirstack), ctx.oldpwd


def _cwd_restore(ctx: Ctx, snapshot: tuple) -> None:
    ctx.cwd, ctx.cwd_state, stack, ctx.oldpwd = snapshot
    ctx.dirstack = list(stack)


def _ps_param_is(name: str, full_names, min_len: int = 3) -> bool:
    """A PowerShell parameter name, spelled in full or as a prefix (PowerShell accepts unique prefixes)."""
    name = name.lower()
    return any(name == full or (len(name) >= min_len and full.startswith(name)) for full in full_names)


def _directory_target(args: list):
    """The directory a cd / pushd / Set-Location / Push-Location argument list names; None for no argument."""
    j = 0
    while j < len(args):
        token = args[j]
        low = token.lower()
        if token.startswith("-") and token != "-":
            name, colon, value = token.partition(":")
            if _ps_param_is(name, ("-path", "-literalpath", "-pspath"), 3) or name.lower() == "-lp":
                if colon:
                    return value
                return args[j + 1] if j + 1 < len(args) else None
            if _ps_param_is(name, ("-stackname",), 3) and not colon:
                j += 2
                continue
            j += 1
            continue
        if low == "/d" and j + 1 < len(args):  # cmd.exe cd /d DIR
            j += 1
            continue
        return token
    return None


def _dir_is_protected(entry: tuple) -> bool:
    cwd, state = entry
    return state == "protected" or bool(_DIR_INTO_PROTECTED_RE.search(cwd))


def _unresolved_dir_state(target: str, ctx: Ctx):
    """None when target resolves to a path; else "protected" when it may name .claude or the rules directory (a
    variable path that names them, or a glob that can match them), or "unknown"."""
    if re.search(r"[$%`]", target):
        return "protected" if _DIR_INTO_PROTECTED_RE.search(target.replace("\\", "/")) else "unknown"
    if re.search(r"[*?\[]", target):
        path = norm_path(target, ctx)
        if _DIR_INTO_PROTECTED_RE.search(target.replace("\\", "/")) or any(
                _DIR_INTO_PROTECTED_RE.search(candidate) or _writes_protected(candidate, ctx)
                for candidate in _glob_candidates(path, ctx)):
            return "protected"
        return "unknown"
    return None


def _change_directory(ctx: Ctx, target) -> None:
    """cd semantics for one target (None = home, "-" = the previous directory)."""
    previous = (ctx.cwd, ctx.cwd_state)
    if target is None:
        ctx.cwd, ctx.cwd_state = ctx.home, None
    elif target == "-":
        if ctx.oldpwd is None:
            ctx.cwd_state = "unknown"
        else:
            ctx.cwd, ctx.cwd_state = ctx.oldpwd
    else:
        state = _unresolved_dir_state(target, ctx)
        if state:
            ctx.cwd_state = state
        elif ctx.cwd_state and _is_relative_dir(target):
            # Relative to a directory the guard could not resolve: the state stays, and a step into a directory
            # named .claude or rules may be the protected one.
            if _DIR_INTO_PROTECTED_RE.search("/" + target.replace("\\", "/")):
                ctx.cwd_state = "protected"
        else:
            ctx.cwd, ctx.cwd_state = norm_path(target, ctx), None
    ctx.oldpwd = previous


def _is_relative_dir(target: str) -> bool:
    text = target.strip().strip("\"'").replace("\\", "/")
    return bool(text) and not re.match(r"^(?:[A-Za-z]:|/|~|\$|%)", text)


def _run_in_dirs(ctx: Ctx, dirs: list, action):
    """Run action with the tracked directory changed to each of dirs in turn (env -C, git -C, -WorkingDirectory),
    then restore it."""
    if not dirs:
        return action()
    saved = _cwd_snapshot(ctx)
    try:
        for target in dirs:
            _change_directory(ctx, target)
        return action()
    finally:
        _cwd_restore(ctx, saved)


def _apply_directory_change(segment: Segment, ctx: Ctx) -> None:
    """Update the tracked directory for the segments that follow a cd/pushd/popd/Set-Location in the same command.

    A resolvable target becomes the new cwd (later relative write targets resolve against it). A target the guard
    cannot resolve (variable, glob) that may name .claude or the rules directory marks the state `protected`, so
    a later relative write is denied; any other unresolvable target makes the cwd unknown without denying writes.
    pushd/Push-Location push onto a directory stack that popd/Pop-Location return to, and `cd -` returns to the
    previous directory."""
    tokens = _strip_launchers(segment.tokens)
    if not tokens:
        return
    prog = progname(tokens[0])
    args = tokens[1:]
    if prog in _DIR_POP_PROGS:
        operand = next((a for a in args if not a.startswith("-") or _DIR_ROTATE_RE.match(a)), None)
        if operand and _DIR_ROTATE_RE.match(operand) and operand not in ("+0", "-0"):
            if ctx.dirstack:
                ctx.dirstack.pop(0)  # popd +N / -N removes a stack entry and stays
            return
        if ctx.dirstack:  # an empty stack: Bash popd fails and Pop-Location does nothing; the directory stays
            previous = (ctx.cwd, ctx.cwd_state)
            ctx.cwd, ctx.cwd_state = ctx.dirstack.pop()
            ctx.oldpwd = previous
        return
    if prog in _DIR_PUSH_PROGS:
        target = _directory_target(args)
        current = (ctx.cwd, ctx.cwd_state)
        if target is None:
            if prog == "pushd" and ctx.dirstack:  # Bash pushd with no argument swaps the top two directories
                top = ctx.dirstack.pop()
                ctx.dirstack.append(current)
                ctx.oldpwd = current
                ctx.cwd, ctx.cwd_state = top
            else:
                ctx.dirstack.append(current)  # Push-Location with no path pushes and stays
            return
        if _DIR_ROTATE_RE.match(target):  # pushd +N / -N rotates the stack: the new directory is one of its entries
            entries = ctx.dirstack + [current]
            ctx.dirstack.append(current)
            ctx.oldpwd = current
            ctx.cwd_state = "protected" if any(_dir_is_protected(e) for e in entries) else "unknown"
            return
        ctx.dirstack.append(current)
        _change_directory(ctx, target)
        return
    if prog not in _DIR_CHANGE_PROGS:
        return
    target = _directory_target(args)
    if target == "+":
        ctx.cwd_state = "unknown"  # Set-Location + goes forward in the location history
        return
    _change_directory(ctx, target)


def _stdin_dialect(segments: list):
    """False when no shell in the command reads stdin; else the dialect of that shell (None if mixed)."""
    programs = {_segment_program(segment) for segment in segments}
    bash = bool(programs & BASH_STDIN_SHELLS)
    pwsh = bool(programs & PWSH_STDIN_SHELLS)
    if not (bash or pwsh or "cmd" in programs):
        return False
    if bash and not pwsh and "cmd" not in programs:
        return BASH
    if pwsh and not bash and "cmd" not in programs:
        return PWSH
    return None


def _stdin_literals(segment: Segment) -> list:
    """Literal text a segment writes to a pipe: echo/printf arguments or a bare PowerShell string."""
    tokens = _strip_launchers(segment.tokens)
    if not tokens:
        return []
    if progname(tokens[0]) in ECHO_PROGRAMS:
        args = [t for t in tokens[1:] if not re.match(r"^-[A-Za-z]+$", t)]
        return args + ([" ".join(args)] if len(args) > 1 else [])
    if len(tokens) == 1 and re.search(r"\s", tokens[0]):
        return [tokens[0]]
    return []


_CMD_EXPANSION_RE = re.compile(r"%[^%\s]+%|![^!\s]+!")  # cmd.exe %NAME% and delayed !NAME! pairs


def _inert_text(raw: str, dialect=None) -> bool:
    """True when the shell passes raw through unchanged: no expansion and no command structure.

    A cmd.exe %NAME% or !NAME! pair is never inert, because broker.cmd runs
    through cmd.exe. In BASH and PWSH a span fully inside single quotes is
    literal (so $ and a lone ! or % are fine); other spans must hold no $ or
    backtick. Text of unknown shell (cmd /c bodies) must be one plain
    double-quoted string or a bare word without any cmd.exe metacharacter.
    """
    if _CMD_EXPANSION_RE.search(raw):
        return False
    if dialect in (BASH, PWSH):
        quotes = "'" if dialect == BASH else _PS_SINGLE_QUOTES
        if len(raw) >= 2 and raw[0] in quotes and raw[-1] in quotes and not any(q in raw[1:-1] for q in quotes):
            return True
        return not any(ch in raw for ch in "$`")
    return bool(re.fullmatch(r'"[^"%!^$`]*"', raw) or re.fullmatch(r"[^\s\"'%!^$`&|<>()]*", raw))


def _reason_spans(text: str, segments: list, dialect) -> set:
    """Spans of inert --reason values of reduce-only broker commands (also behind wrappers and cmd /c)."""
    spans = set()
    for segment in segments:
        tokens = segment.tokens
        if not tokens:
            continue
        start = _skip_prefix(tokens, through_cmd=True)[0]
        found = cli_invocation(tokens[start:]) if start < len(tokens) else None
        if not found or found[0] != "broker" or BROKER_SUBCOMMANDS.get(found[1]) != G0:
            continue
        for k in range(start, len(tokens)):
            token = tokens[k]
            span = None
            if token == "--reason" and k + 1 < len(tokens):
                span = segment.spans[k + 1]
            elif token.startswith("--reason="):
                span = segment.spans[k]
            if span and _inert_text(text[span[0]:span[1]], dialect):
                spans.add(span)
    return spans


def _echo_spans(text: str, segments: list, dialect, blanked: set) -> set:
    """Inert echo/printf/Write-Host arguments that only reach the terminal.

    Only when no shell in the command reads stdin, the echo has no redirect and
    is not piped, and the rest of the command has no substitution, subshell or
    block that could turn echoed text into a command word.
    """
    if _stdin_dialect(segments) is not False:
        return set()
    spans = set()
    for segment in segments:
        tokens = segment.tokens
        if not tokens or segment.out or segment.inp or segment.heredocs:
            continue
        start = _skip_prefix(tokens)[0]
        if start >= len(tokens) or progname(tokens[start]) not in ECHO_PROGRAMS:
            continue
        last = segment.spans[-1]
        if not last or text[last[1]:].lstrip(" \t").startswith("|"):
            continue
        for k in range(start + 1, len(tokens)):
            span = segment.spans[k]
            if span and _inert_text(text[span[0]:span[1]], dialect):
                spans.add(span)
    if not spans:
        return spans
    rest = _blank(text, spans | blanked)
    if re.search(r"[(){}`]", rest):
        return set()
    return spans


def _blank(text: str, spans) -> str:
    if not spans:
        return text
    chars = list(text)
    for start, end in spans:
        chars[start:end] = " " * (end - start)
    return "".join(chars)


def scrub_free_text(text: str, parsed: list, dialect, comments=()) -> str:
    """Blank inert free text for the G2/G3/G4/G6/G8 text heuristics: kill-switch reasons, comments, echo banners.

    A kill-switch reason may name the leaked item (shioaji.log, a .key file,
    printenv, AWS_PROFILE=...), and so may a comment or an echoed banner next to
    the reduce-only command. Only text with no expansion is blanked, so a value
    that runs code or expands a variable is still inspected; G5 value scans
    always see the raw text. For text of unknown shell (cmd /c bodies) a reason
    is blanked only when the Bash and the PowerShell tokenizations agree on it,
    and comments and echo text are never blanked.
    """
    if dialect:
        segments = parsed[0][2]
        spans = _reason_spans(text, segments, dialect) | set(comments)
        spans |= _echo_spans(text, segments, dialect, spans)
    else:
        by_dialect = {}
        for current, backtick_separates, segments in parsed:
            if not backtick_separates and current not in by_dialect:
                by_dialect[current] = _reason_spans(text, segments, None)
        spans = by_dialect.get(BASH, set()) & by_dialect.get(PWSH, set())
    return _blank(text, spans)


def analyze_command_string(text: str, ctx: Ctx, depth: int, findings: Findings, dialect=None):
    if depth > MAX_DEPTH:
        findings.deny("G8", "Command nesting is too deep to inspect.")
        return
    ctx.analyses += 1
    if ctx.analyses > MAX_ANALYSES:
        findings.deny("G8", "Command is too complex to inspect; split it.")
        return
    bodies = substitution_bodies(text, dialect)
    if len(bodies) > MAX_SUBSTITUTIONS:
        findings.deny("G8", "Command has too many command substitutions to inspect; split it.")
        return
    parsed = []
    comments = []
    for current in ((dialect,) if dialect else (BASH, PWSH)):
        for backtick_separates in ((False, True) if current == BASH else (False,)):
            first = dialect is not None and not parsed
            segments = tokenize(text, backtick_separates, current, comments if first else None, dialect is not None)
            ctx.segments += len(segments)
            if ctx.segments > MAX_SEGMENTS:
                findings.deny("G8", "Command is too complex to inspect; split it.")
                return
            parsed.append((current, backtick_separates, segments))
    ctx.texts.append(text)
    # Every parse starts in the directory state of the caller: the session cwd at the top level, and for a nested
    # shell (bash -c, eval, iex, powershell -c, cmd /c, a heredoc or piped body) the state of the segment that runs
    # it. The end state of the first parse is returned, for eval and iex, which run in the same shell.
    entry = _cwd_snapshot(ctx)
    final_state = None
    try:
        heur = scrub_free_text(text, parsed, dialect, comments)
        whole_string_checks(text, heur, ctx, findings)
        for body in bodies:
            analyze_command_string(body, ctx, depth + 1, findings, dialect)
        for current, backtick_separates, segments in parsed:
            flags = None
            stdin_dialect = False
            if not backtick_separates:
                flags = write_content_checks(text, heur, segments, ctx, findings)
                # Heredoc bodies and echoed text are data unless a shell in this command reads stdin.
                stdin_dialect = _stdin_dialect(segments)
            _cwd_restore(ctx, entry)
            try:
                earlier = []
                for index, segment in enumerate(segments):
                    upstream = _pipeline_upstream(segments, index)
                    forms = [segment]
                    if segment.cont_of is not None:
                        ctx.segments += 1
                        if ctx.segments > MAX_SEGMENTS:
                            findings.deny("G8", "Command is too complex to inspect; split it.")
                            return final_state
                        forms.append(Segment(segment.cont_of.tokens[:64] + segment.tokens, segment.out, segment.inp))
                    if not backtick_separates:
                        if stdin_dialect is not False:
                            for body in segment.heredocs + _stdin_literals(segment):
                                analyze_command_string(body, ctx, depth + 1, findings, stdin_dialect)
                        scripted_segment_checks(segment, upstream, ctx, findings, depth, flags)
                    pipe_sources = [w for s in upstream for w in _literal_words(s)][:128]
                    following = segments[index + 1] if index + 1 < len(segments) else None
                    paren_sources = _literal_words(following)[:64] if following and following.link == "paren" else []
                    for form in forms:
                        for final in unwrap(form, ctx, depth, findings, dialect):
                            final.pipe_sources = pipe_sources
                            final.paren_sources = paren_sources
                            final.earlier_sources = earlier
                            _run_in_dirs(ctx, final.chdirs, lambda: segment_checks(final, ctx, findings))
                    _apply_directory_change(segment, ctx)
                    earlier = (earlier + _literal_words(segment))[-64:]
                if final_state is None:
                    final_state = _cwd_snapshot(ctx)
            finally:
                _cwd_restore(ctx, entry)
    finally:
        ctx.texts.pop()
    return final_state


def _pipeline_upstream(segments: list, index: int) -> list:
    """The segments that pipe into segments[index], nearest last; empty when it is not fed by a pipe."""
    upstream = []
    j = index
    while j > 0 and segments[j].link == "pipe" and len(upstream) < 64:
        j -= 1
        upstream.insert(0, segments[j])
    return upstream


def _literal_words(segment) -> list:
    """Words of a segment that can stand for a path when the segment's value is used elsewhere: its arguments, or
    the word itself when the segment is a single word (a PowerShell string, `'rules' | Rename-Item`)."""
    if segment is None or not segment.tokens:
        return []
    words = segment.tokens if len(segment.tokens) == 1 else segment.tokens[1:]
    return [w for w in words if w and not w.startswith("-")]


_CLAUDE_WORD_RE = re.compile(r"(?<![\w-])claude(?:\.exe)?\b")
_BARE_FLAG_RE = re.compile(r"\s" + BARE_FLAG + r"\b")
_NO_PROJECT_FLAG_RE = re.compile(r"\s--(?:safe-mode|setting-sources)\b")


def _claude_with_flag(low: str, flag_re) -> bool:
    """A `claude` word followed by flag_re in the same command chunk; linear in the text length."""
    if not flag_re.search(low):
        return False
    for chunk in re.split(r"[\n;&|]", low):
        match = _CLAUDE_WORD_RE.search(chunk)
        if match and flag_re.search(chunk, match.end()):
            return True
    return False


def whole_string_checks(text: str, heur: str, ctx: Ctx, findings: Findings) -> None:
    """Text heuristics over heur (free text blanked) and secret-value scans over the raw text."""
    low = heur.lower().replace("\\", "/")
    flat = re.sub(r"[\"'`^]", "", low)
    inline = inline_interpreter(low)
    for rx in ENV_DUMP_RES:
        if rx.search(flat):
            findings.deny("G3", "Environment and credential-store dumps are blocked.")
            break
    if inline and (INLINE_ENV_RE.search(low) or (INLINE_SPAWN_RE.search(low) and INLINE_DUMP_LITERAL_RE.search(low))):
        findings.deny("G3", "Inline interpreter code may not read environment variables.")
    for rx in SECRET_TEXT_RES:
        if rx.search(flat) or rx.search(low):
            findings.deny("G3", "Secret files (~/.aws credentials and caches, .env*, *.pem, *.key, *.pfx, shioaji.log, the credential process script) are blocked.")
            break
    if inline and INLINE_SDK_RE.search(low):
        findings.deny("G1", "Inline broker SDK or order API use in a shell command is blocked.")
    if inline and INLINE_CLI_DENY_RE.search(low):
        findings.deny("G1", "Inline code that starts a write path reserved for the Runtime (execution-submit, simulation-test-futures-order, authorize-execution) is blocked.")
    elif inline and INLINE_CLI_ASK_RE.search(low):
        findings.ask("G1", "Inline code names a broker subcommand that changes Paper state (paper-settle); confirm.")
    if inline and "boto3" in low and DEV_PROFILE not in low:
        findings.deny("G4", "Inline boto3 must use the development profile.")
    for rx in AWS_ENV_ASSIGN_RES:
        if rx.search(flat):
            findings.deny("G4", "Setting AWS_PROFILE, AWS key variables or the AWS config and credential provider variables is blocked.")
            break
    for rx in CLAUDE_ENV_ASSIGN_RES:
        if rx.search(flat):
            findings.deny("G8", "Setting CLAUDE_CODE_SIMPLE, CLAUDE_CODE_SAFE_MODE or CLAUDE_CODE_SHELL_PREFIX is blocked: they start Claude without project hooks or settings.")
            break
    if AWS_KEY_RE.search(text) or PEM_RE.search(text) or SK_RE.search(text):
        findings.deny("G5", "The command contains a secret-looking value.")
    for value in ctx.secrets:
        if value in text:
            findings.deny("G5", "The command contains the value of a secret environment variable.")
            break
    if HOOK_KILL_RE.search(heur):
        findings.deny("G8", "Disabling hooks is blocked.")
    if re.search(r"--(?:allow-)?dangerously-skip-permissions|bypasspermissions", low):
        findings.deny("G8", "Bypassing permission checks is blocked.")
    if _claude_with_flag(low, _BARE_FLAG_RE):
        findings.deny("G8", "Claude bare mode skips hooks and is blocked.")
    if _claude_with_flag(low, _NO_PROJECT_FLAG_RE):
        findings.deny("G8", "Nested Claude sessions without project hooks or settings (--safe-mode, --setting-sources) are blocked.")
    if "api.github.com" in low and HTTP_CLIENT_RE.search(low):
        if HTTP_AUTH_RE.search(low) or HTTP_WRITE_RE.search(low):
            findings.deny("G6", "Authenticated or non-GET HTTP requests to api.github.com are blocked.")


def interpreter_code(segments: list) -> tuple:
    """Return ([(code_texts, segment_text)], stdin_fed) for inline interpreter segments.

    Code is the -c/-e/--eval/-p/-r argument or a heredoc body of the
    interpreter's own segment. stdin_fed is True when an interpreter runs code
    it reads from a pipe, which the guard cannot separate from the rest.
    """
    entries = []
    stdin_fed = False
    for segment in segments:
        tokens = _strip_launchers(segment.tokens)
        index = next((k for k, t in enumerate(tokens[:4]) if INTERPRETER_RE.match(progname(t))), None)
        if index is None:
            continue
        prog = progname(tokens[index])
        args = tokens[index + 1:]
        codes = []
        script = False
        j = 0
        while j < len(args):
            arg = args[j]
            nxt = args[j + 1] if j + 1 < len(args) else None
            if PYTHON_PROG_RE.match(prog) and re.match(r"^-[A-Za-z]+", arg) and not arg.startswith("--"):
                letters = arg[1:]
                consumed = 1
                for pos, letter in enumerate(letters):
                    if letter == "c":
                        rest = letters[pos + 1:]
                        codes.append(rest if rest else (nxt or ""))
                        consumed = 1 if rest else 2
                        break
                    if letter in "XWm":
                        if letter == "m":
                            script = True
                        elif not letters[pos + 1:]:
                            consumed = 2
                        break
                if script:
                    break
                j += consumed
                continue
            if prog == "deno" and arg == "eval":
                codes.append(nxt or "")
                j += 2
                continue
            match = re.match(r"^--(?:eval|print)=(.*)$", arg, re.S)
            if match:
                codes.append(match.group(1))
                j += 1
                continue
            if arg in ("--eval", "--print") or (prog == "php" and arg in ("-r", "-R", "-B", "-E")):
                codes.append(nxt or "")
                j += 2
                continue
            if re.match(r"^-[A-Za-z]*[eEp]$", arg) and prog != "php":
                codes.append(nxt or "")
                j += 2
                continue
            if arg in ("-r", "--require", "-I", "--import", "-M") and nxt is not None:
                j += 2
                continue
            if arg == "-":
                break
            if arg.startswith("-"):
                j += 1
                continue
            script = True
            break
        codes += segment.heredocs
        if codes:
            entries.append((codes, " ".join(segment.tokens)))
        elif not script:
            stdin_fed = True
    return entries, stdin_fed


def edited_config_paths(segments: list) -> list:
    """.yaml/.yml/.json arguments of programs that are not known read-only programs."""
    paths = []
    for segment in segments:
        tokens = _strip_launchers(segment.tokens)
        if tokens and progname(tokens[0]) not in READ_ONLY_PROGRAMS:
            paths += [t for t in tokens[1:] if re.search(r"\.(?:ya?ml|json)$", t, re.I)]
    return paths


def file_write_targets(segments: list) -> list:
    """Redirect targets and the file arguments of programs that write command-line text to files."""
    targets = []
    for segment in segments:
        targets += [t for t in segment.out if t.lower() not in NULL_TARGETS]
        tokens = _strip_launchers(segment.tokens)
        if not tokens:
            continue
        prog = progname(tokens[0])
        args = tokens[1:]
        if prog in CONTENT_WRITERS or (prog in _INPLACE_EDITORS and _is_inplace_edit(prog, args)):
            targets += [a for a in args if a and not a.startswith("-")]
        elif prog == "dd":
            targets += [a[3:] for a in args if a.startswith("of=")]
    return targets


# A `.claude` or `.claude/rules` directory anywhere, as a whole path component: a recursive delete, move,
# rename or tree-copy of it, or of an ancestor of it, removes or overwrites the harness and safety files it holds.
_CLAUDE_ANCESTOR_RE = re.compile(r"(?:^|/)\.claude(?:/rules)?$")


def _glob_literal_prefix(path_norm: str) -> str:
    """The directory prefix of a glob or brace path, up to the first component that holds * ? [ or {."""
    if not re.search(r"[*?\[{]", path_norm):
        return path_norm
    kept = []
    for part in path_norm.split("/"):
        if re.search(r"[*?\[{]", part):
            break
        kept.append(part)
    return "/".join(kept) or "/"


def _protected_ancestor(path_norm: str, ctx: Ctx) -> bool:
    """path_norm is .claude, .claude/rules or the project rules/ directory: it holds protected files, so a
    recursive op on it (or on an ancestor of it) reaches them. Narrow `rules` to the project root to avoid
    denying ordinary recursive work on an unrelated directory called rules."""
    if _CLAUDE_ANCESTOR_RE.search(path_norm):
        return True
    return project_relative(path_norm, ctx) == "rules"


# Protected locations a glob is matched against, relative to the project and to the home directory. A glob that
# matches one of them, an ancestor of one (.claude, rules) or a path inside one is classified as that path.
_PROTECTED_SAMPLES_PROJECT = (
    ".claude/hooks", ".claude/agents", ".claude/settings.json", ".claude/settings.local.json", ".claude/launch.json",
    ".claude/rules/trading-safety-code.md", ".claude/rules/paper-runtime.md", "rules/security.md",
    "rules/decision-change-control.md", ".github/workflows", "workspace/execution", "workspace/risk",
    "workspace/broker",
)
_PROTECTED_SAMPLES_HOME = (".aws/credentials", ".aws/config", ".claude/settings.json")
_GLOB_CHARS_RE = re.compile(r"[*?\[]")
MAX_GLOB_CANDIDATE_PARTS = 64
MAX_GLOB_CHECKS = 1_000  # glob paths matched against the protected locations per hook call


def _protected_samples(ctx: Ctx) -> list:
    if ctx._protected_paths is None:
        project = ctx.project_dir.rstrip("/")
        home = ctx.home.rstrip("/")
        ctx._protected_paths = [(project + "/" + rel).split("/") for rel in _PROTECTED_SAMPLES_PROJECT] + [
            (home + "/" + rel).split("/") for rel in _PROTECTED_SAMPLES_HOME]
    return ctx._protected_paths


def _glob_match_parts(pattern: list, concrete: list) -> bool:
    """Full match of glob path components against concrete ones; ** matches zero or more components. Matching is
    fail-closed: * and ? also match a leading dot, as PowerShell does (and Bash does with dotglob)."""
    memo = {}

    def walk(i: int, j: int) -> bool:
        key = (i, j)
        if key not in memo:
            if i == len(pattern):
                memo[key] = j == len(concrete)
            elif pattern[i] == "**":
                memo[key] = walk(i + 1, j) or (j < len(concrete) and walk(i, j + 1))
            else:
                memo[key] = j < len(concrete) and fnmatch.fnmatchcase(concrete[j], pattern[i]) and walk(i + 1, j + 1)
        return memo[key]

    return walk(0, 0)


def _glob_candidates(path_norm: str, ctx: Ctx) -> list:
    """Protected paths, ancestors of them or paths inside them that a glob path (`.cl*`, `r?les/security.md`,
    `*/security.md`, `**/*.md`) can name; empty when path_norm holds no glob."""
    if not _GLOB_CHARS_RE.search(path_norm):
        return []
    pattern = path_norm.split("/")
    first = next(i for i, part in enumerate(pattern) if _GLOB_CHARS_RE.search(part))
    # Only protected locations under the glob's literal directory prefix can match (build/*.txt matches none).
    samples = [s for s in _protected_samples(ctx) if len(s) >= first and s[:first] == pattern[:first]]
    if not samples:
        return []
    ctx.glob_checks += 1
    if len(pattern) > MAX_GLOB_CANDIDATE_PARTS or ctx.glob_checks > MAX_GLOB_CHECKS:
        return [ctx.project_dir.rstrip("/") + "/.claude"]  # too deep or too many to match: fail closed
    recursive = "**" in pattern
    out = []
    for sample in samples:
        if not recursive:
            # Without ** a pattern matches exactly as many components as it has.
            size = len(pattern)
            if size <= len(sample):
                if _glob_match_parts(pattern, sample[:size]):
                    out.append("/".join(sample[:size]))
            elif _glob_match_parts(pattern[:len(sample)], sample):
                tail = [part if not _GLOB_CHARS_RE.search(part) else "x" for part in pattern[len(sample):]]
                out.append("/".join(sample + tail))
            continue
        for k in range(first + 1, len(sample) + 1):
            if _glob_match_parts(pattern, sample[:k]):
                out.append("/".join(sample[:k]))
        for i in range(first + 1, len(pattern)):
            if _glob_match_parts(pattern[:i], sample):
                tail = [part if not _GLOB_CHARS_RE.search(part) else "x" for part in pattern[i:] if part != "**"]
                out.append("/".join(sample + tail))
    return out


def _writes_protected(path_norm: str, ctx: Ctx) -> bool:
    probe = Findings()
    protected_write_findings(path_norm, ctx, probe)
    return bool(probe.items)


# Directories under which an extraction, sync or recursive copy can create protected files.
_TREE_ROOTS_PROJECT = (".claude", "rules", ".github/workflows", "workspace/execution", "workspace/risk", "workspace/broker")
_TREE_ROOTS_HOME = (".aws", ".claude")


def _tree_sensitive(path_norm: str, ctx: Ctx) -> bool:
    """A tree written into path_norm can create or overwrite protected files: path_norm is protected or inside a
    protected directory, or it is an ancestor of one (the repository root, its parents, the home directory)."""
    if _writes_protected(path_norm, ctx):
        return True
    project, home = ctx.project_dir.rstrip("/"), ctx.home.rstrip("/")
    roots = [project + "/" + rel for rel in _TREE_ROOTS_PROJECT] + [home + "/" + rel for rel in _TREE_ROOTS_HOME]
    if _GLOB_CHARS_RE.search(path_norm):
        pattern = path_norm.split("/")
        return any(_glob_match_parts(pattern, root.split("/")[:k])
                   for root in roots for k in range(1, root.count("/") + 2))
    base = path_norm.rstrip("/")
    return any(root == base or root.startswith(base + "/") for root in roots)


TREE_WRITE_MESSAGE = ("Extracting, syncing or recursively copying into the repository root, an ancestor of it, the "
                      "home directory or a directory that holds protected files (.claude, rules, .github/workflows, "
                      "~/.aws) can overwrite harness and safety rule files; extract into a separate directory such "
                      "as build/.")


def check_tree_destination(dest, ctx: Ctx, findings: Findings) -> None:
    """dest is the directory an extractor, sync or recursive copy writes into; None is the current directory."""
    if dest is None:
        if ctx.cwd_state == "protected":
            findings.deny("G8", TREE_WRITE_MESSAGE)
        if ctx.cwd_state is not None:
            return
        path = ctx.cwd
    else:
        raw = dest.strip().strip("\"'")
        if not raw or "$" in raw or "%" in raw:
            return
        if ctx.cwd_state == "protected" and _is_relative_dir(raw):
            findings.deny("G8", TREE_WRITE_MESSAGE)
            return
        path = norm_path(raw, ctx)
    if ctx.mode == "reviewer" and path not in REVIEWER_NULL_TARGETS:
        findings.deny("M", REVIEWER_WRITE_MESSAGE)
    if _tree_sensitive(path, ctx):
        findings.deny("G8", TREE_WRITE_MESSAGE)


def _join_dest(base, member: str) -> str:
    if base is None:
        return member
    return base.rstrip("/\\") + "/" + member.replace("\\", "/").lstrip("/")


def protected_write_findings(path_norm: str, ctx: Ctx, findings: Findings, scripted: bool = False) -> None:
    """Shared classifier: deny when writing, deleting, moving, renaming or copying over a protected path, an
    ancestor of one, or a glob/brace whose literal prefix is inside one or that can match one. Secret and
    short-alias checks stay with their callers (check_write_targets, analyze_write)."""
    prefix = _glob_literal_prefix(path_norm)
    where = "Scripted writes" if scripted else "Shell writes, deletes, renames or copies"
    for candidate in {path_norm, prefix} | set(_glob_candidates(path_norm, ctx)):
        if in_aws_dir(candidate, ctx):
            findings.deny("G4", AWS_WRITE_MESSAGE)
        if HARNESS_PATH_RE.search(candidate) or _CLAUDE_ANCESTOR_RE.search(candidate):
            findings.deny("G8", "%s of harness files (.claude and its hooks, agents, rules, settings and launch "
                                "configuration) are blocked." % where)
        if SAFETY_RULE_PATH_RE.search(candidate):
            findings.deny("G8", "%s of safety rule files are blocked; use the Edit tool, which asks the Owner." % where)
        if _protected_ancestor(candidate, ctx):
            findings.deny("G8", "%s that remove or overwrite the protected rules directory (it holds the safety "
                                "rule files) are blocked." % where)
        if FORGERY_PATH_RE.search(candidate):
            findings.deny("G2", "%s under workspace/execution, workspace/risk or workspace/broker are blocked." % where)
        if WORKFLOW_PATH_RE.search(candidate):
            findings.deny("G6", "%s to .github/workflows are blocked; use the Edit tool, which asks the Owner." % where)


def _protected_text_paths(texts: list, ctx: Ctx, findings: Findings) -> None:
    for chunk in texts:
        for path_text in _PROTECTED_PATH_TEXT_RE.findall(chunk.lower().replace("\\", "/")):
            protected_write_findings(norm_path(path_text, ctx), ctx, findings, scripted=True)


def write_content_checks(text: str, heur: str, segments: list, ctx: Ctx, findings: Findings) -> dict:
    """G2 markers only when the command writes, and scripted-write paths only from the writing code."""
    low = text.lower().replace("\\", "/")
    entries, stdin_fed = interpreter_code(segments)
    writing = [(codes, seg_text) for codes, seg_text in entries if any(INLINE_WRITE_RE.search(c.lower()) for c in codes)]
    unknown_write = (stdin_fed or (inline_interpreter(low) and not entries)) and bool(INLINE_WRITE_RE.search(low))
    io_write = (bool(DOTNET_IO_RE.search(low)) and bool(INLINE_WRITE_RE.search(low))) or bool(DOTNET_WRITE_MEMBER_RE.search(low))
    scripted = bool(writing) or unknown_write or io_write
    if ctx.mode == "reviewer" and (scripted or re.search(r"-redirectstandard(?:o|e)", low)):
        # Inline interpreter or .NET file writes, and Start-Process output redirection to a file.
        findings.deny("M", REVIEWER_WRITE_MESSAGE)
    live = LIVE_MARKER_RE.search(heur)
    sim = SIM_FALSE_RE.search(heur)
    if live or sim:
        targets = file_write_targets(segments)
        variable = any("$" in t or "%" in t for t in targets)
        paths = [norm_path(t, ctx) for t in targets if t]
        if live and (scripted or variable or edited_config_paths(segments)
                     or any(posixpath.splitext(p)[1] in (".yaml", ".yml", ".json") for p in paths)):
            findings.deny("G2", "Writing a Live approval marker is blocked.")
        if sim and (scripted or variable or any(
                posixpath.splitext(p)[1] == ".py" and not SIM_FALSE_EXEMPT_RE.search(project_relative(p, ctx)) for p in paths)):
            findings.deny("G2", "Writing a production session flag is blocked.")
    if unknown_write or io_write:
        _protected_text_paths([text], ctx, findings)
    for codes, seg_text in writing:
        _protected_text_paths(codes + [seg_text], ctx, findings)
    return {"io_write": io_write, "unknown_write": unknown_write, "tree": bool(INLINE_TREE_RE.search(low))}


# Inline code that moves, removes or copies whole trees, or extracts archives: a literal naming the repository
# root, an ancestor of it or the home directory is then a tree operation on the protected directories.
INLINE_TREE_RE = re.compile(
    r"rmtree|rmsync|\brmdir|removedirs|copytree|cpsync|\.cp\s*\(|extractall|unpack_archive|\brename\s*\(|"
    r"renamesync|os\.replace|shutil\.move|::move\s*\(|::delete\s*\(|\.delete\s*\(|\.moveto\s*\(|\.rm\s*\(|fileutils\.(?:rm|mv|cp|remove|move|copy)"
)
# String literals of inline code (quotes kept out; escapes kept, so a Windows path keeps its separators).
_CODE_LITERAL_RE = re.compile(r"'((?:[^'\\\n]|\\.){0,400})'|\"((?:[^\"\\\n]|\\.){0,400})\"|`((?:[^`\\]|\\.){0,400})`")
# Literals worth resolving as paths: they name a protected or secret component, a glob, or the current or parent
# directory (after a cd every literal is resolved).
_PATH_HINT_RE = re.compile(
    r"claude|rules|hooks|agents|settings|launch|security|decision-change|trading-safety|paper-runtime|workflows|"
    r"github|workspace|execution|risk|broker|\.aws|credentials|[*?\[]|^\.{1,2}(?:[/\\]|$)|~[0-9]", re.I)
# A command handed to a process API as a literal: os.system('...'), subprocess.run([...]), execSync('...'),
# spawnSync('rm', [...]), Popen('...', shell=True), Ruby/Perl system("...").
_SPAWN_CALL_RE = re.compile(
    r"\b(?:system|popen|run|call|check_output|check_call|getoutput|getstatusoutput|exec|execsync|execfile|"
    r"execfilesync|spawn|spawnsync|shell_exec|passthru|proc_open|startfile)\s*\(\s*"
    r"(?:[a-z]{1,2})?(?:(?P<q>['\"`])(?P<s>(?:(?!(?P=q))[^\\\n]|\\.){1,2000})(?P=q)|\[(?P<l>[^\[\]]{0,2000})\])"
    r"(?:\s*,\s*\[(?P<a>[^\[\]]{0,2000})\])?", re.I)
_CODE_ITEM_RE = re.compile(r"""'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)"|([^,'"]+)""")


def _code_literals(codes: list) -> list:
    out = []
    for code in codes:
        for match in _CODE_LITERAL_RE.finditer(code):
            out.append(next(group for group in match.groups() if group is not None))
    return out


def _code_list_items(body: str) -> list:
    """Items of a literal list in code; a computed item becomes $VAR (its value is unknown)."""
    items = []
    for match in _CODE_ITEM_RE.finditer(body):
        single, double, other = match.groups()
        if other is not None:
            if other.strip():
                items.append("$VAR")
            continue
        items.append(single if single is not None else double)
    return items


def _inline_spawned_commands(codes: list, ctx: Ctx, depth: int, findings: Findings) -> None:
    """Analyze the literal command lines and argument lists that inline code hands to a process API."""
    for code in codes:
        for match in _SPAWN_CALL_RE.finditer(code):
            if match.group("s") is not None:
                if match.group("a") is not None:
                    line = _join_cmd_body([match.group("s")] + _code_list_items(match.group("a")))
                else:
                    line = match.group("s")
            else:
                items = _code_list_items(match.group("l"))
                if not items or items[0] == "$VAR":
                    continue
                line = _join_cmd_body(items)
            if line.strip():
                analyze_command_string(line, ctx, depth + 1, findings, None)


def _scripted_path(value: str, ctx: Ctx, findings: Findings, tree: bool) -> None:
    """A path named by inline or .NET code that writes: resolved against the tracked directory."""
    ctx.path_checks += 1
    if ctx.path_checks > MAX_PATH_CHECKS:
        findings.deny("G8", "Command is too complex to inspect; split it.")
        return
    if ctx.cwd_state == "protected" and _is_relative_dir(value):
        findings.deny("G8", "A scripted write after `cd` into .claude or the rules directory (which the guard could "
                            "not resolve) is treated as a protected write; use an explicit path outside them.")
        return
    path = norm_path(value, ctx)
    if not tree and (_CLAUDE_ANCESTOR_RE.search(path) or project_relative(path, ctx) == "rules"):
        return  # a directory that only holds protected files is reached only by a tree operation ('rules' as data)
    protected_write_findings(path, ctx, findings, scripted=True)
    if tree and _tree_sensitive(path, ctx):
        findings.deny("G8", "Scripted tree operations (remove, move, copy or extract) on the repository root, an "
                            "ancestor of it or a directory that holds protected files are blocked.")


def _cwd_reaches_protected(ctx: Ctx) -> bool:
    """A bare relative name can be protected here: the tracked directory is unresolved, or it is a protected
    directory or one inside it (.claude, .claude/hooks, rules, ...) rather than the repository root, the home
    directory or an ancestor of them, where a protected path always names a protected component."""
    if ctx.cwd_state is not None:
        return True
    cwd = ctx.cwd.rstrip("/")
    for base in (ctx.project_dir.rstrip("/"), ctx.home.rstrip("/")):
        if base == cwd or base.startswith(cwd + "/"):
            return False
    return _tree_sensitive(ctx.cwd, ctx)


def _scripted_values(values: list, ctx: Ctx, findings: Findings, tree: bool) -> None:
    moved = _cwd_reaches_protected(ctx)
    for raw in values:
        value = raw.strip()
        if not value or len(value) > 300 or "\n" in value or value.startswith("-") or re.match(r"^\[[\w.]+\]", value):
            continue  # flags and .NET type expressions ([System.IO.File]::Delete) are not paths
        absolute = bool(re.match(r"^(?:[A-Za-z]:|[/\\~])", value))
        if (moved and not re.search(r"\s", value)) or _PATH_HINT_RE.search(value) or (tree and absolute):
            _scripted_path(value, ctx, findings, tree)


def scripted_segment_checks(segment: Segment, upstream: list, ctx: Ctx, findings: Findings, depth: int, flags) -> None:
    """Inline interpreter code and .NET calls of one segment, resolved against the directory the segment runs in:
    every string literal of writing code (so `cd .claude && python -c "shutil.rmtree('hooks')"` and a bare 'rules'
    are seen), the literal commands it hands to a process API, and for .NET writes every word of the segment."""
    entries, stdin_fed = interpreter_code([segment])
    if stdin_fed and upstream:
        codes = [literal for source in upstream for literal in _stdin_literals(source)]
        if codes:
            entries.append((codes, " ".join(segment.tokens)))
    for codes, _ in entries:
        low_codes = [code.lower() for code in codes]
        tree = any(INLINE_TREE_RE.search(code) for code in low_codes)
        if tree or any(INLINE_WRITE_RE.search(code) for code in low_codes):
            _scripted_values(_code_literals(codes), ctx, findings, tree)
        if any(re.search(r"extractall\s*\(\s*\)|unpack_archive\s*\(\s*[^,()]+\)", code) for code in low_codes):
            check_tree_destination(None, ctx, findings)  # no destination: the archive lands in the current directory
        _inline_spawned_commands(codes, ctx, depth, findings)
        tokens = _strip_launchers(segment.tokens)
        if tokens and progname(tokens[0]) in ("ruby", "perl", "php"):
            for code in codes:
                for line in re.findall(r"`([^`]{1,2000})`", code):
                    analyze_command_string(line, ctx, depth + 1, findings, None)
    if flags and flags.get("io_write") and _segment_program(segment) not in (_DIR_CHANGE_PROGS | _DIR_PUSH_PROGS | _DIR_POP_PROGS):
        words = [piece for token in segment.tokens for piece in token.split(",")]
        _scripted_values(words, ctx, findings, flags.get("tree", False))


def _flags_cluster_has(tokens: list, letters: str) -> bool:
    for token in tokens:
        if re.match(r"^-[A-Za-z]+$", token) and any(letter in token[1:] for letter in letters):
            return True
    return False


# CPython's long options (3.13): the only one that takes a value, and the ones that take none.
_PY_LONG_WITH_VALUE = frozenset({"--check-hash-based-pycs"})
_PY_LONG_NO_VALUE = frozenset({"--help", "--help-env", "--help-xoptions", "--help-all", "--version"})


def _python_target(tokens: list):
    """(kind, value, rest) for a python command line: ("module", name, args), ("script", path, args),
    ("unresolved", option, args) for an option the guard does not know, or None (inline code, stdin, nothing).

    Short options are read as clusters, as CPython does: in -Bm mod, -mmod and
    -Xutf8 the letters run until c (inline code), m (module: the rest of the
    cluster or the next token), or X/W (a value: the rest or the next token).
    """
    j = 1
    while j < len(tokens):
        token = tokens[j]
        if token == "-":
            return None
        if token == "--":
            return ("script", tokens[j + 1], tokens[j + 2:]) if j + 1 < len(tokens) else None
        if token.startswith("--"):
            name = token.split("=", 1)[0].lower()
            if name in _PY_LONG_WITH_VALUE:
                j += 1 if "=" in token else 2
                continue
            if name in _PY_LONG_NO_VALUE:
                j += 1
                continue
            return "unresolved", token, tokens[j + 1:]
        if token.startswith("-") and len(token) > 1:
            letters = token[1:]
            consumed = 1
            for pos, letter in enumerate(letters):
                rest = letters[pos + 1:]
                if letter == "c":
                    return None
                if letter == "m":
                    if rest:
                        return "module", rest, tokens[j + 1:]
                    return ("module", tokens[j + 1], tokens[j + 2:]) if j + 1 < len(tokens) else None
                if letter in "XW":
                    consumed = 1 if rest else 2
                    break
            j += consumed
            continue
        return "script", token, tokens[j + 1:]
    return None


# Standard-library modules that run another script or module given on their command line:
# (options that take a value, options that make the operand a module name, operand is a module by default).
PYTHON_RUNNERS = {
    "runpy": (frozenset(), frozenset(), True),
    "pdb": (frozenset({"-c", "--command"}), frozenset({"-m"}), False),
    "cprofile": (frozenset({"-o", "-s", "--outfile", "--sort"}), frozenset({"-m"}), False),
    "profile": (frozenset({"-o", "-s", "--outfile", "--sort"}), frozenset({"-m"}), False),
    "trace": (frozenset({"-f", "--file", "-C", "--coverdir", "--ignore-module", "--ignore-dir"}), frozenset({"--module"}), False),
}


def _runner_operand(runner: str, args: list):
    """The (kind, value, rest) that a runner module executes, or None when it names none."""
    value_options, module_flags, as_module = PYTHON_RUNNERS[runner]
    j = 0
    while j < len(args):
        arg = args[j]
        name = arg.split("=", 1)[0]
        if arg == "--":
            j += 1
            break
        if arg in module_flags:
            as_module = True
            j += 1
            continue
        if name in value_options:
            j += 1 if "=" in arg else 2
            continue
        if arg.startswith("-") and len(arg) > 1:
            j += 1  # a flag, or a short value option with its value attached (-ccontinue, -oout.prof)
            continue
        break
    if j >= len(args):
        return None
    return ("module" if as_module else "script"), args[j], args[j + 1:]


CLI_NAMES = ("broker", "risk", "ops")
_CLI_MODULE_RE = re.compile(r"tools\.(broker|risk|ops)\.bin\.\1(?:\.__main__)?$")
_SUBCOMMAND_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9-]*$")


def _launcher_tool(token: str):
    prog = progname(token)
    for name in CLI_NAMES:
        if prog in (name, name + ".cmd", name + ".bat", name + ".py"):
            return name
    return None


def _module_tool(module: str):
    """broker/risk/ops when a module's last dotted part (before __main__) names a CLI: -m broker, -m x.risk."""
    parts = module.lower().split(".")
    if len(parts) > 1 and parts[-1] == "__main__":
        parts = parts[:-1]
    return parts[-1] if parts and parts[-1] in CLI_NAMES else None


def _python_cli(tokens: list):
    """(tool, args) for a python command line that runs a broker, risk or ops CLI, else None."""
    target = _python_target(tokens)
    for _ in range(4):
        if not target or target[0] != "module" or target[1].lower() not in PYTHON_RUNNERS:
            break
        target = _runner_operand(target[1].lower(), target[2])
    if target and target[0] == "module" and _module_tool(target[1]):
        return _module_tool(target[1]), target[2]
    if target and target[0] == "script":
        prog = progname(target[1])
        if prog.endswith(".py") and prog[:-3] in CLI_NAMES:
            return prog[:-3], target[2]
    # Backstop for wrappers and options the guard does not model: a CLI script or module named anywhere in the
    # line, followed by a classified subcommand (or a variable), is that CLI.
    for k in range(1, len(tokens)):
        prog = progname(tokens[k])
        name = prog[:-3] if prog.endswith(".py") and prog[:-3] in CLI_NAMES else None
        match = _CLI_MODULE_RE.match(tokens[k].lower())
        name = name or (match.group(1) if match else None)
        if name is None:
            continue
        following = [a for a in tokens[k + 1:] if not a.startswith("-") and a != "\\"]
        sub = following[0] if following else None
        table = {"broker": BROKER_SUBCOMMANDS, "risk": RISK_SUBCOMMANDS}.get(name, {})
        if sub is not None and (sub in table or sub[:1] in ("$", "@", "%")):
            return name, tokens[k + 1:]
        return None
    return None


def cli_invocation(tokens: list):
    """(tool, subcommand, options before the subcommand) for a broker, risk or ops CLI invocation, else None."""
    tool = _launcher_tool(tokens[0])
    args = tokens[1:] if tool else []
    if tool is None and PYTHON_PROG_RE.match(progname(tokens[0])):
        found = _python_cli(tokens)
        if found:
            tool, args = found
    if tool is None:
        return None
    sub = None
    early = []
    for arg in args:
        # A bare "\" is a line break that was not joined (for example in PowerShell), never a subcommand.
        if arg == "\\" or arg == "--":
            continue
        if arg.startswith("-"):
            if arg.lower() not in ("-h", "--help"):
                early.append(arg)
            continue
        sub = arg
        break
    return tool, sub, early


_LIST_ITEM_RE = re.compile(r"""'([^']*)'|"([^"]*)"|([^\s,'"()]+)""")


def _literal_items(body: str, quoted_only: bool):
    """Items of a literal list ('a','b' / @('a','b') / a b); None when it holds anything computed."""
    body = body.strip()
    match = re.fullmatch(r"@?\((.*)\)", body, re.S)
    if match:
        body = match.group(1)
    bare = re.sub(r"'[^']*'|\"[^\"$`]*\"", "", body)
    if re.search(r"[$`(){}\[\]@|;&<>\"]", bare):
        return None
    items = []
    for item in _LIST_ITEM_RE.finditer(body):
        single, double, word = item.groups()
        if word is not None and quoted_only and not re.fullmatch(r"-[\w-]*", word):
            return None  # a bare word in a PowerShell expression is a command call
        items.append(next(group for group in (single, double, word) if group is not None))
    return items


def _first_operand(items: list) -> list:
    return [next((item for item in items if not item.startswith("-")), "")] if items else []


# Other ways to set a variable than the literal forms resolve_subcommand() reads: their value is unknown.
_VAR_WRITER_RE = re.compile(
    r"(?i)(?<![\w-])(?:set-variable|new-variable|sv|nv|set-item|si|clear-variable|read|declare|typeset|local|let"
    r"|readonly|mapfile|readarray|getopts)(?![\w-])|\bprintf\s+-v\b|\[ref\]|\bvariable:"
)


def resolve_subcommand(tool: str, sub, ctx: Ctx) -> tuple:
    """(candidate subcommands, unresolved) for a subcommand given as a variable, a splat or an inline array.

    Only literal lists in the same command count: PowerShell $x = 'a' / @('a', ...),
    foreach ($x in 'a','b'), 'a','b' | ForEach-Object { ... $_ ... }, Bash x=a,
    x=(a b) and for x in a b; do. Anything else is unresolved.
    """
    candidates = []
    unresolved = False
    tool_re = r"(?<![\w-])" + tool + r"(?:\.cmd|\.bat|\.py)?['\"]?\s+(?:--\s+)?"
    name = None
    match = re.match(r"^[$@]\{?([A-Za-z_][A-Za-z0-9_]*)", sub or "")
    if match:
        name = match.group(1)
    for text in ctx.texts:
        inline = re.search(tool_re + r"@\(([^()]*)\)", text, re.I)
        if inline:
            items = _literal_items(inline.group(1), True)
            if items is None:
                unresolved = True
            else:
                candidates += _first_operand(items)
        if name is None:
            found = re.search(tool_re + r"\"?[$@]\{?([A-Za-z_][A-Za-z0-9_]*)", text, re.I)
            if found:
                name = found.group(1)
    if name is None:
        return candidates, unresolved or not candidates
    escaped = re.escape(name)
    for text in ctx.texts:
        compound = re.search(r"(?i)\$(?:(?:script|global|local|private|using):)?\{?" + escaped + r"\}?\s*[-+*/%]=", text) \
            or re.search(r"(?:^|[\s;&|])" + escaped + r"\+=", text)
        if compound or _VAR_WRITER_RE.search(text):
            unresolved = True
        loops = [(m.group(1), True) for m in re.finditer(r"(?i)\bforeach\s*\(\s*\$" + escaped + r"\s+in\s+([^)]*)\)", text)]
        loops += [(m.group(1), False) for m in re.finditer(r"\bfor\s+" + escaped + r"\s+in\s+([^;\n]*?)\s*(?:;|\n)\s*do\b", text)]
        if name == "_":
            loops += [(m.group(1), True) for m in re.finditer(
                r"((?:'[^']*'|\"[^\"]*\")(?:\s*,\s*(?:'[^']*'|\"[^\"]*\"))*)\s*\|\s*(?:foreach-object|foreach|%)\s*\{", text, re.I)]
        for body, quoted_only in loops:
            items = _literal_items(body, quoted_only)
            if items is None:
                unresolved = True
            else:
                candidates += items
        arrays = [(m.group(1), True) for m in re.finditer(
            r"(?i)\$(?:(?:script|global|local|private):)?\{?" + escaped + r"\}?\s*=(?!=)\s*([^;\n]+)", text)]
        arrays += [(m.group(1), False) for m in re.finditer(
            r"(?:^|[\s;&|])" + escaped + r"=(\([^)]*\)|'[^']*'|\"[^\"]*\"|[^\s;&|()]*)", text)]
        for body, quoted_only in arrays:
            items = _literal_items(body, quoted_only)
            if items is None:
                unresolved = True
            else:
                candidates += _first_operand(items)
    candidates = [c for c in candidates if c]
    return candidates, unresolved or not candidates


def check_cli(tokens: list, ctx: Ctx, findings: Findings) -> None:
    found = cli_invocation(tokens)
    if found is None:
        return
    tool, sub, early = found
    if ctx.mode in ("reviewer", "implementer"):
        findings.deny("M", "The %s CLI is not available to this subagent." % tool)
        return
    if tool == "ops":
        return
    table = BROKER_SUBCOMMANDS if tool == "broker" else RISK_SUBCOMMANDS
    if early:
        # Neither parser has top-level options (tests/harness/test_command_coverage.py pins this), so an option
        # before the subcommand cannot be parsed: a later word may be the real subcommand.
        named = [a for a in tokens[1:] if table.get(a) == DENY]
        if named:
            findings.deny("G1", "`%s %s` is a write path reserved for the Runtime." % (tool, named[0]))
        else:
            findings.ask("G1", "`%s` has options before the subcommand, which the guard cannot parse; put the "
                               "subcommand first or confirm." % tool)
        return
    if sub is None:
        if any(a.lower() in ("-h", "--help") for a in tokens[1:]):
            return
        # No literal subcommand: it comes from a pipe (xargs), a wrapper or another segment, for example
        # `broker.cmd (Get-Content x)` or `broker.cmd $(cat x)`.
        findings.ask("G1", "The `%s` subcommand is not a literal in the command (it may come from a pipe, a "
                           "wrapper or a computed value), so the guard cannot classify it; confirm." % tool)
        return
    if sub[:1] in ("$", "@", "%"):
        candidates, unresolved = resolve_subcommand(tool, sub, ctx)
        # Backstop: a Runtime-only subcommand named anywhere in the same command may be the variable's value.
        names = [k for k, v in table.items() if v == DENY]
        literal = re.compile(r"(?<![\w-])(?:%s)(?![\w-])" % "|".join(re.escape(k) for k in names))
        candidates += [m.group(0) for text in ctx.texts for m in literal.finditer(text)][:1]
    else:
        candidates, unresolved = [sub], False
    classes = []
    for candidate in candidates:
        cls = table.get(candidate)
        if cls is None:
            findings.deny("G1", "`%s %s` is not classified in the guard table; classify it before use." % (tool, candidate))
        classes.append(cls)
    if DENY in classes:
        denied = [c for c, cls in zip(candidates, classes) if cls == DENY]
        findings.deny("G1", "`%s %s` is a write path reserved for the Runtime." % (tool, denied[0]))
    elif unresolved:
        findings.ask("G1", "The `%s` subcommand `%s` is built at run time, so the guard cannot classify it; confirm." % (tool, sub))
    elif ASK in classes:
        asked = [c for c, cls in zip(candidates, classes) if cls == ASK]
        findings.ask("G1", "`%s %s` changes Paper state; confirm." % (tool, asked[0]))


_AWS_VALUE_OPTIONS = frozenset({
    "--profile", "--region", "--output", "--query", "--endpoint-url", "--color", "--ca-bundle",
    "--cli-read-timeout", "--cli-connect-timeout", "--cli-binary-format",
})


# A broker or risk launcher named inside a token: a script name with its extension or the module path.
LAUNCHER_MENTION_RE = re.compile(
    r"(?i)(?:^|[\s/\\'\"`!=;&|(,])(?:broker|risk)\.(?:cmd|bat|py)\.*(?=$|[\s'\"`;&|),])"
    r"|(?:^|[\s'\"`!=;&|(,])tools\.(?:broker|risk)\.bin\.(?:broker|risk)\b"
)
# Programs whose arguments are text (patterns, messages, file contents), never a command they run.
TEXT_ONLY_PROGRAMS = READ_ONLY_PROGRAMS | ECHO_PROGRAMS | CONTENT_WRITERS | {"gh"}
# Programs that read, edit, copy or inspect the files they name without running them.
FILE_OPERAND_PROGRAMS = TEXT_ONLY_PROGRAMS | WRITER_PROGRAMS | {
    "sed", "awk", "gawk", "stat", "file", "du", "nl", "od", "xxd", "hexdump", "strings", "sort", "uniq", "cut",
    "tr", "md5sum", "sha1sum", "sha256sum", "get-filehash", "get-item", "gi", "get-itemproperty", "gp", "code",
    "notepad", "vim", "vi", "nano", "bat", "dos2unix", "unix2dos", "chmod", "attrib", "black", "ruff", "flake8",
    "pyflakes", "mypy", "pylint", "mkdir", "md", "resolve-path", "rvpa", "split-path", "join-path",
}


def _runs_its_arguments(prog: str, tokens: list, text_only: bool) -> bool:
    """False when prog only treats its arguments as text or files; find -exec and git -c/config can run them."""
    if prog == "find" and any(t.lower() in ("-exec", "-execdir", "-ok", "-okdir") for t in tokens[1:]):
        return True
    if prog == "git":
        sub, _ = git_parts(tokens)
        if sub in ("config", "alias") or any(t in ("-c", "--config-env") or t.startswith("--config-env=") for t in tokens[1:]):
            return True
    if PYTHON_PROG_RE.match(prog):
        return text_only  # file operands are left to cli_invocation's backstop; inline code may run them
    return prog not in (TEXT_ONLY_PROGRAMS if text_only else FILE_OPERAND_PROGRAMS)


def check_unplaced_launcher(tokens: list, ctx: Ctx, findings: Findings) -> None:
    """Fail closed when a broker or risk launcher is named where the guard cannot classify the call.

    The guard does not model every program that runs a command it is given (xargs from stdin, find -exec,
    git -c alias.x=!..., trap, watch, strace, schedulers). A launcher that is not at a segment's program
    position, in a program that may run it, gets an ask (a deny in subagent modes). Inline interpreter code
    that quotes a classified subcommand next to the launcher is classified by the inline checks instead.
    """
    prog = progname(tokens[0])
    for k, token in enumerate(tokens):
        embedded = bool(re.search(r"[\s!;&|]", token))
        if (k == 0 and not embedded) or not LAUNCHER_MENTION_RE.search(token):
            continue
        if k > 0 and not _runs_its_arguments(prog, tokens, embedded):
            continue
        if k > 0 and INTERPRETER_RE.match(prog) and INLINE_CLI_ANY_RE.search(token):
            continue
        if ctx.mode in ("reviewer", "implementer"):
            findings.deny("M", "The broker and risk CLIs are not available to this subagent.")
        else:
            findings.ask("G1", "A broker or risk launcher is named where the guard cannot classify the call "
                               "(an argument of `%s`); run the CLI directly with a literal subcommand or confirm." % prog[:40])
        return


def check_aws(tokens: list, findings: Findings, ctx: Ctx) -> None:
    prog = progname(tokens[0])
    if prog not in ("aws", "aws.cmd") and not (PYTHON_PROG_RE.match(prog) and "awscli" in [t.lower() for t in tokens[1:4]]):
        return
    if ctx.mode in ("reviewer", "implementer"):
        findings.deny("M", "AWS commands are not available to this subagent.")
        return
    low = [t.lower() for t in tokens[1:]]
    words = set(low)
    profiles = []
    for j, token in enumerate(low):
        if token == "--profile" and j + 1 < len(low):
            profiles.append(low[j + 1])
        elif token.startswith("--profile="):
            profiles.append(token.split("=", 1)[1])
    positional = [t for t in low if not t.startswith("-")]
    exempt = (
        (words <= {"--version"} and "--version" in words)
        or positional[:1] == ["help"]
        or positional[:2] == ["configure", "list-profiles"]
    )
    blocked = (
        ({"secretsmanager"} <= words and words & {"get-secret-value", "batch-get-secret-value"})
        or ({"configure", "export-credentials"} <= words)
        or ({"configure"} <= words and words & {"get", "set"} and any(re.search(r"secret|access_key|session_token", t) for t in low))
        or ({"sts"} <= words and words & {"get-session-token", "assume-role", "assume-role-with-web-identity", "assume-role-with-saml", "get-federation-token"})
        or ({"ssm"} <= words and words & {"get-parameter", "get-parameters", "get-parameters-by-path", "get-parameter-history", "send-command", "start-session"})
        or ({"kms", "decrypt"} <= words)
        or ({"iam"} <= words and words & {"create-access-key", "update-access-key", "delete-access-key"})
        or ({"sso", "get-role-credentials"} <= words)
    )
    if blocked:
        findings.deny("G3", "This AWS call reads or mints secrets or credentials, which the agent never does.")
    if "configure" in words:
        # configure set/import/sso (and the interactive bare form) rewrite ~/.aws/config or credentials, which
        # changes what the development profile name resolves to. list, list-profiles and get only read.
        k = low.index("configure") + 1
        while k < len(low) and low[k].startswith("-"):
            k += 1 if "=" in low[k] or low[k] not in _AWS_VALUE_OPTIONS else 2
        if k >= len(low) or low[k] in ("set", "import", "sso", "sso-session", "add-model"):
            findings.deny("G4", "`aws configure` changes what the development profile resolves to (sso_role_name, "
                                "credential_process, keys); AWS configuration is Owner-only.")
    if exempt:
        return
    if any(p in ("ai-quant-lab", "default") for p in profiles):
        findings.deny("G4", "The `ai-quant-lab` (SSO admin) and `default` profiles are Owner-only.")
    elif not profiles or any(p != DEV_PROFILE for p in profiles):
        findings.deny("G4", "AWS calls must name `--profile %s`." % DEV_PROFILE)


def _parse_kv(value: str):
    if "=" not in value:
        return None, value
    key, val = value.split("=", 1)
    return key.lower(), val


def check_gh_workflow_run(rest: list, findings: Findings) -> None:
    target = None
    fields = []
    refs = []
    json_flag = False
    unknown = False
    help_flag = False
    i = 0
    while i < len(rest):
        token = rest[i]
        low = token.lower()
        pair = None
        flag = None
        if token in ("-f", "--raw-field", "-F", "--field"):
            flag = token
            pair = rest[i + 1] if i + 1 < len(rest) else ""
            i += 2
        elif low.startswith("--raw-field=") or low.startswith("--field="):
            flag = "--field" if low.startswith("--field=") else "--raw-field"
            pair = token.split("=", 1)[1]
            i += 1
        elif re.match(r"^-[fF].+", token):
            flag = token[:2]
            pair = token[2:].lstrip("=")
            i += 1
        elif token in ("--ref", "-r"):
            refs.append(rest[i + 1] if i + 1 < len(rest) else "")
            i += 2
            continue
        elif low.startswith("--ref="):
            refs.append(token.split("=", 1)[1])
            i += 1
            continue
        elif token in ("-R", "--repo"):
            i += 2
            continue
        elif low.startswith("--repo="):
            i += 1
            continue
        elif low == "--json" or low.startswith("--json="):
            json_flag = True
            i += 1
            continue
        elif low in ("-h", "--help"):
            help_flag = True
            i += 1
            continue
        elif token == "\\":
            i += 1
            continue
        elif token.startswith("-"):
            unknown = True
            i += 1
            continue
        else:
            if target is None:
                target = token
            else:
                unknown = True
            i += 1
            continue
        key, value = _parse_kv(pair)
        fields.append((flag, key, value))
    if help_flag and target is None:
        return
    if json_flag:
        findings.deny("G6", "`gh workflow run --json` reads inputs from stdin and is blocked.")
        return
    for flag, key, value in fields:
        if flag in ("-F", "--field") and value.startswith("@"):
            findings.deny("G6", "Workflow inputs read from files (`-F key=@file`) are blocked.")
            return
    if target is None:
        findings.deny("G6", "Name the workflow by its exact file name, for example `cloud-operations.yml`.")
        return
    cls = WORKFLOWS.get(target.lower())
    if cls is None:
        findings.deny("G6", "Unknown workflow target `%s`: display names, numeric IDs and unknown files are blocked; use the exact file name." % target)
        return
    non_main_ref = any(r.lower() not in ("main", "refs/heads/main") for r in refs)
    if cls == DENY:
        findings.deny("G6", "`%s` is an Owner-only workflow; the Owner dispatches it in the GitHub UI." % target)
    elif cls == ASK:
        findings.ask("G6", "`gh workflow run %s` changes a deployed system; confirm." % target)
    elif cls == CLOUD_OPS:
        actions = [value for _, key, value in fields if key == "action"]
        if len(actions) != 1:
            findings.deny("G6", "cloud-operations.yml needs exactly one `-f action=<value>`; missing or duplicate actions are blocked.")
            return
        if unknown:
            findings.deny("G6", "cloud-operations.yml dispatch has arguments the guard cannot parse.")
            return
        action_cls = CLOUD_OPERATIONS_ACTIONS.get(actions[0].lower())
        if action_cls is None:
            findings.deny("G6", "Unknown cloud-operations action `%s`." % actions[0])
        elif action_cls == DENY:
            findings.deny("G6", "cloud-operations action `%s` allows arbitrary execution or replay and is Owner-only." % actions[0])
        elif action_cls == ASK:
            findings.ask("G6", "cloud-operations action `%s` changes Paper or production state; confirm." % actions[0])
        elif actions[0].lower() == TIMELINE_ACTION and any(
                key == "relative_path" and not G0_FIELD_VALUE_RES["relative_path"].fullmatch(value) for _, key, value in fields):
            findings.ask("G6", "agent-paper-timeline with a relative_path other than YYYY-MM-DD[/OFFSET|/signal] (for "
                         "example /report) runs `paper-day trade-report`, a broker query and a SQLite write; confirm.")
        elif non_main_ref:
            findings.ask("G6", "Dispatching cloud-operations.yml from a ref other than main runs that branch's workflow; confirm.")


def check_gh_api(rest: list, findings: Findings) -> None:
    method = None
    has_body = False
    endpoint = None
    field_values = []
    value_flags = {"-H", "--header", "-q", "--jq", "-t", "--template", "-p", "--preview", "--hostname", "--cache"}
    i = 0
    while i < len(rest):
        token = rest[i]
        low = token.lower()
        if token in ("-X", "--method"):
            method = (rest[i + 1] if i + 1 < len(rest) else "").upper()
            i += 2
        elif low.startswith("--method=") or (token.startswith("-X") and len(token) > 2):
            method = token.split("=", 1)[1].upper() if "=" in token else token[2:].upper()
            i += 1
        elif token in ("-f", "-F", "--raw-field", "--field", "--input"):
            has_body = True
            if i + 1 < len(rest):
                field_values.append(rest[i + 1].lower())
            i += 2
        elif low.startswith(("--raw-field=", "--field=", "--input=")) or re.match(r"^-[fF].+", token):
            has_body = True
            field_values.append(low)
            i += 1
        elif token in value_flags:
            i += 2
        elif token.startswith("-"):
            i += 1
        else:
            if endpoint is None:
                endpoint = low
            i += 1
    if endpoint is None:
        return
    effective = method or ("POST" if has_body else "GET")
    if effective == "GET":
        return
    path = endpoint.lstrip("/")
    if path == "graphql":
        if any("mutation" in value for value in field_values):
            findings.ask("G6", "GraphQL mutation through `gh api`; confirm.")
        return
    if GH_API_SENSITIVE_RE.search("/" + path):
        findings.deny("G6", "Non-GET `gh api` calls on dispatches, re-runs, environments, deployments, secrets, variables, rulesets or protections are blocked (re-run a CI run with `gh run rerun <id>`, which asks).")
    else:
        findings.ask("G6", "Non-GET `gh api` call; confirm.")


def _gh_next_word(rest: list, start: int):
    """Index of the next command word after -R/--repo and help flags; None if another flag comes first."""
    i = start
    while i < len(rest):
        token = rest[i]
        if token in ("-R", "--repo"):
            i += 2
        elif token.startswith("--repo=") or (token.startswith("-R") and len(token) > 2):
            i += 1
        elif token in ("-h", "--help", "--version", "\\"):
            i += 1
        elif token.startswith("-"):
            return None
        else:
            return i
    return i


def check_gh(tokens: list, ctx: Ctx, findings: Findings) -> None:
    if progname(tokens[0]) != "gh":
        return
    rest = tokens[1:]
    unparsed = "`gh` flags before the command cannot be parsed; put flags after the subcommand (only -R/--repo may come first)."
    gi = _gh_next_word(rest, 0)
    if gi is None:
        findings.deny("G6", unparsed)
        return
    group = rest[gi].lower() if gi < len(rest) else ""
    si = gi + 1
    if group and group != "api":
        si = _gh_next_word(rest, gi + 1)
        if si is None:
            findings.deny("G6", unparsed)
            return
    sub = rest[si].lower() if group and group != "api" and si < len(rest) else ""
    if ctx.mode in ("reviewer", "implementer"):
        if group == "pr" or (group == "workflow" and sub == "run"):
            findings.deny("M", "`gh %s %s` is not available to this subagent." % (group, sub))
            return
    after = rest[si + 1:] if sub else []
    lows = [t.lower() for t in rest]
    if group == "workflow" and sub == "run":
        check_gh_workflow_run(after, findings)
    elif group == "workflow" and sub in ("enable", "disable"):
        findings.ask("G6", "`gh workflow %s` changes which workflows can run; confirm." % sub)
    elif group == "run" and sub == "rerun":
        findings.ask("G6", "`gh run rerun` re-executes a past run with the Owner's GitHub token, and the run may belong to "
                     "an Owner-only workflow such as live-runtime-promotion.yml. Check the workflow with `gh run view <id>` "
                     "first; confirm.")
    elif group == "secret":
        findings.deny("G6", "`gh secret` is Owner-only.")
    elif group == "variable" and sub in ("set", "delete"):
        findings.deny("G6", "`gh variable %s` is Owner-only." % sub)
    elif group == "auth" and sub == "token":
        findings.deny("G3", "`gh auth token` prints the GitHub token.")
    elif group == "auth" and sub == "status" and ("--show-token" in lows or any(t.startswith("--show-token=") for t in lows) or _flags_cluster_has([t for t in rest if t.startswith("-") and not t.startswith("--")], "t")):
        findings.deny("G3", "`gh auth status --show-token` prints the GitHub token.")
    elif group == "repo" and sub == "delete":
        findings.deny("G6", "`gh repo delete` is Owner-only.")
    elif group == "repo" and sub == "edit" and any(t == "--visibility" or t.startswith("--visibility=") for t in lows):
        findings.deny("G6", "Changing repository visibility is Owner-only.")
    elif group == "pr" and sub == "merge":
        findings.ask("G6", "`gh pr merge` merges into a protected branch; confirm.")
    elif group == "alias" and sub in ("set", "import"):
        findings.deny("G8", "`gh alias` could hide a control-plane command from the guard.")
    elif group == "api":
        check_gh_api(rest[gi + 1:], findings)


_GIT_GLOBAL_WITH_VALUE = frozenset({"-c", "-C", "--git-dir", "--work-tree", "--namespace", "--config-env", "--super-prefix"})


def git_parts(tokens: list):
    if progname(tokens[0]) != "git":
        return None, []
    j = 1
    while j < len(tokens):
        token = tokens[j]
        if token in _GIT_GLOBAL_WITH_VALUE:
            j += 2
        elif token.startswith("-"):
            j += 1
        else:
            return token.lower(), tokens[j + 1:]
    return None, []


def check_git(tokens: list, ctx: Ctx, findings: Findings) -> None:
    prog = progname(tokens[0])
    # Standalone credential helpers (git-credential-store, -cache, -wincred, -manager, ...) read or write the token.
    if re.match(r"^git-credential-[a-z0-9-]+$", prog) and any(
            t.lower() in ("get", "fill", "approve", "store", "erase") for t in tokens[1:]):
        findings.deny("G3", "Reading or writing stored git credentials is blocked.")
        return
    sub, args = git_parts(tokens)
    if sub is None:
        return
    low = [a.lower() for a in args]
    shorts = [a for a in args if re.match(r"^-[A-Za-z]+$", a)]
    positional = [a for a in args if not a.startswith("-")]
    if ctx.mode in ("reviewer", "implementer") and sub in ("commit", "push"):
        findings.deny("M", "`git %s` is not available to this subagent." % sub)
        return
    if sub.startswith("credential"):
        if any(t in ("fill", "get", "approve", "store", "erase") for t in low):
            findings.deny("G3", "Reading or writing stored git credentials is blocked.")
    elif sub == "push":
        if any(t in ("--force", "--mirror", "--delete", "--prune") or t.startswith("--force-with-lease") or t.startswith("--force-if-includes") for t in low) \
                or _flags_cluster_has(shorts, "fd") or any(p.startswith("+") or p.startswith(":") for p in positional):
            findings.deny("G7", "Force, mirror and delete pushes are blocked.")
            return
        targets = []
        for spec in positional:
            dst = spec.split(":", 1)[1] if ":" in spec else spec
            targets.append(re.sub(r"^refs/heads/", "", dst.lower()))
        if "--all" in low or any(t in ("main", "master") for t in targets):
            findings.ask("G7", "Pushing to main or master bypasses review; confirm.")
    elif sub == "reset" and "--hard" in low:
        findings.deny("G7", "`git reset --hard` discards work.")
    elif sub == "clean" and ("--force" in low or _flags_cluster_has(shorts, "f")):
        findings.deny("G7", "`git clean -f` deletes untracked work.")
    elif sub == "checkout" and (("--" in args and args.index("--") < len(args) - 1) or "--force" in low or _flags_cluster_has(shorts, "f") or positional == ["."]):
        findings.deny("G7", "`git checkout -- <path>` discards work.")
    elif sub == "switch" and ("--discard-changes" in low or "--force" in low or _flags_cluster_has(shorts, "f")):
        findings.deny("G7", "`git switch --discard-changes` discards work.")
    elif sub == "restore":
        staged = "--staged" in low or _flags_cluster_has(shorts, "S")
        worktree = "--worktree" in low or _flags_cluster_has(shorts, "W")
        if worktree or not staged:
            findings.deny("G7", "`git restore <path>` without --staged discards work.")
    elif sub == "stash" and positional[:1] and positional[0].lower() in ("drop", "clear"):
        findings.deny("G7", "`git stash drop/clear` deletes saved work.")
    elif sub == "branch" and (_flags_cluster_has(shorts, "D") or (("--delete" in low or _flags_cluster_has(shorts, "d")) and ("--force" in low or _flags_cluster_has(shorts, "f")))):
        findings.deny("G7", "`git branch -D` deletes unmerged work.")
    elif sub == "worktree" and positional[:1] and positional[0].lower() == "remove":
        findings.deny("G7", "`git worktree remove` is blocked; worktrees hold uncommitted work.")
    elif sub in ("filter-branch", "filter-repo"):
        findings.deny("G7", "History rewriting is blocked.")
    elif sub == "update-ref" and ("-d" in low or "--delete" in low):
        findings.deny("G7", "Deleting refs is blocked.")
    elif sub == "reflog" and positional[:1] and positional[0].lower() in ("expire", "delete"):
        findings.deny("G7", "Expiring the reflog removes recovery points.")
    if sub in ("rm", "mv", "checkout", "restore", "merge-file"):
        check_write_targets(positional, ctx, findings)


def _protected_delete_target(target: str, ctx: Ctx) -> bool:
    raw = target.strip()
    if not raw:
        return False
    path = norm_path(raw, ctx)
    if any(_writes_protected(candidate, ctx) for candidate in _glob_candidates(path, ctx)):
        return True
    if re.search(r"[*?\[]", path):
        kept = []
        for part in path.split("/"):
            if re.search(r"[*?\[]", part):
                break
            kept.append(part)
        path = "/".join(kept) or "/"
    project = ctx.project_dir.rstrip("/")
    if path in ("/", "") or re.match(r"^[a-z]:/?$", path) or path == ctx.home.rstrip("/"):
        return True
    if path == project or project.startswith(path.rstrip("/") + "/"):
        return True
    if re.search(r"(?:^|/)\.git(?:/|$)", path) or short_alias_unresolved(path):
        return True
    # The harness and safety directories, and any ancestor of them (.claude, .claude/rules, the project rules/
    # directory): deleting them removes guard.py, the agents, settings and the safety rule files.
    if HARNESS_PATH_RE.search(path) or SAFETY_RULE_PATH_RE.search(path) or _protected_ancestor(path, ctx):
        return True
    if re.search(r"(?:^|/)\.(?:claude|codex)/worktrees(?:/|$)", path):
        # In a worktree session (cwd inside .claude/worktrees/<name> or .codex/worktrees/<name>), routine cleanup
        # strictly inside that worktree is allowed; its root, the cwd and their ancestors, and other worktrees are not.
        own = re.match(r"^(.*?/\.(?:claude|codex)/worktrees/[^/]+)(?:/|$)", ctx.cwd)
        cwd = ctx.cwd.rstrip("/")
        if not own or not path.startswith(own.group(1) + "/") or cwd == path or cwd.startswith(path + "/"):
            return True
    try:
        if os.path.isdir(path) and os.path.exists(os.path.join(path, ".git")):
            return True
    except (OSError, ValueError):
        pass
    return False


# Programs that find -exec may run on a protected tree because they only read the files they are given.
_FIND_EXEC_READ_ONLY = (READ_ONLY_PROGRAMS - {"git", "find"}) | {
    "file", "stat", "du", "nl", "od", "xxd", "hexdump", "strings", "md5sum", "sha1sum", "sha256sum", "sha512sum",
    "basename", "dirname", "realpath", "readlink", "test", "[", "true", "false", "get-filehash", "get-item", "gi",
}


def _find_starts(args: list) -> list:
    j = 0
    while j < len(args) and (args[j] in ("-H", "-L", "-P", "-D") or re.match(r"^-O[0-9]*$", args[j])):
        j += 2 if args[j] == "-D" else 1
    starts = []
    for a in args[j:]:
        if a.startswith("-") or a in ("!", "(", ")", ","):
            break
        starts.append(a)
    return starts


def check_find(args: list, ctx: Ctx, findings: Findings) -> None:
    """find -delete, find -exec/-execdir/-ok of any program that may modify files, and -fprint* outputs, on a
    repository, .git, worktree, harness or rules tree."""
    low = [a.lower() for a in args]
    starts = _find_starts(args)
    execs = [args[k + 1] for k, a in enumerate(low) if a in ("-exec", "-execdir", "-ok", "-okdir") and k + 1 < len(args)]
    outputs = [args[k + 1] for k, a in enumerate(low) if a in ("-fprint", "-fprint0", "-fprintf", "-fls") and k + 1 < len(args)]
    if outputs:
        check_write_targets(outputs, ctx, findings)
    deleting = "-delete" in low or any(progname(p) in DELETE_PROGRAMS for p in execs)
    # A broker or risk launcher run by find is classified by check_unplaced_launcher (ask) instead.
    modifying = [p for p in execs if progname(p) not in _FIND_EXEC_READ_ONLY and not _launcher_tool(p)]
    if not (deleting or modifying):
        return
    if any(_protected_delete_target(s, ctx) for s in starts or ["."]):
        if deleting:
            findings.deny("G7", "Recursive deletion of a repository, .git or worktree path is blocked.")
        else:
            findings.deny("G8", "`find -exec %s` over the repository root, .git, a worktree or a directory that holds "
                                "harness or safety rule files may modify them and is blocked." % progname(modifying[0])[:40])


def check_delete(tokens: list, ctx: Ctx, findings: Findings) -> None:
    prog = progname(tokens[0])
    args = tokens[1:]
    low = [a.lower() for a in args]
    if prog == "find":
        check_find(args, ctx, findings)
        return
    if prog not in DELETE_PROGRAMS:
        return
    recursive = False
    targets = []
    j = 0
    while j < len(args):
        token, tl = args[j], low[j]
        if prog == "rm" and re.match(r"^-[A-Za-z]+$", token) and ("r" in token[1:] or "R" in token[1:]):
            recursive = True
        elif tl == "--recursive" or tl.startswith("-recurse") or tl in ("-r", "-re", "-rec", "-recu", "-recur", "-recurs") or tl == "/s":
            recursive = True
        elif tl in ("-path", "-literalpath", "-lp"):
            if j + 1 < len(args):
                targets.append(args[j + 1])
            j += 2
            continue
        elif tl.startswith(("-path:", "-literalpath:", "-lp:")):
            targets.append(token.split(":", 1)[1])
        elif tl.startswith("-") or (tl.startswith("/") and len(tl) == 2 and prog in ("rd", "rmdir", "del", "erase")):
            pass
        else:
            targets.append(token)
        j += 1
    if not recursive and not any(re.search(r"(?:^|/)\.git$", norm_path(t, ctx)) for t in targets):
        return
    if not targets:
        findings.ask("G7", "Recursive delete without an explicit target; confirm.")
        return
    for target in targets:
        if "$" in target or "%" in target:
            findings.ask("G7", "Recursive delete of a variable path; confirm.")
        elif _protected_delete_target(target, ctx):
            findings.deny("G7", "Recursive deletion of a repository root, .git, .claude/worktrees or .codex/worktrees path is blocked.")
            return


AWS_WRITE_MESSAGE = ("Writing under ~/.aws (config, credentials, CLI aliases) changes what the development profile "
                     "resolves to; AWS configuration is Owner-only. Reading ~/.aws/config stays available.")


def in_aws_dir(path_norm: str, ctx) -> bool:
    aws_dir = aws_dir_of(ctx)
    return path_norm == aws_dir or path_norm.startswith(aws_dir + "/")


REVIEWER_WRITE_MESSAGE = ("This reviewer subagent is read-only: shell writes, deletes, renames, in-place edits and "
                          "working-tree changes are blocked.")
# Redirect targets that only reach the terminal or nowhere; any other target is a file write.
REVIEWER_NULL_TARGETS = NULL_TARGETS | {"/dev/stdout", "/dev/stderr", "/dev/tty", "con", "con:"}
# Programs that write, delete, rename or change files, items or attributes whatever their arguments (an xargs or
# pipe can supply the operands).
REVIEWER_WRITE_PROGRAMS = WRITER_PROGRAMS | {
    "mkdir", "md", "chmod", "chown", "chgrp", "expand-archive", "compress-archive", "set-item", "si",
    "new-itemproperty", "remove-itemproperty", "rename-itemproperty", "copy-itemproperty", "move-itemproperty",
    "clear-item", "cli", "clear-itemproperty", "clp",
}
# git subcommands that change the working tree, the index, refs, objects or configuration.
_GIT_REVIEWER_WRITES = frozenset({
    "add", "am", "apply", "bisect", "checkout", "checkout-index", "cherry-pick", "clean", "clone", "commit",
    "commit-tree", "fast-import", "fetch", "filter-branch", "filter-repo", "format-patch", "gc", "init",
    "maintenance", "merge", "merge-file", "mergetool", "mv", "pack-refs", "prune", "pull", "push", "read-tree",
    "rebase", "repack", "replace", "reset", "restore", "revert", "rm", "sparse-checkout", "stage", "switch",
    "update-index", "update-ref", "write-tree",
})
# git subcommands that only read with these first words (bare `git remote` and `git notes` list too).
_GIT_REVIEWER_READ_WORDS = {
    "stash": frozenset({"list", "show"}),
    "worktree": frozenset({"list"}),
    "remote": frozenset({"", "show", "get-url"}),
    "notes": frozenset({"", "list", "show"}),
    "submodule": frozenset({"", "status", "summary"}),
    "lfs": frozenset({"", "ls-files", "status", "env", "version"}),
}
_GIT_BRANCH_LIST_FLAGS = frozenset({"-l", "--list", "-a", "--all", "-r", "--remotes", "--contains", "--no-contains",
                                    "--merged", "--no-merged", "--points-at", "--show-current", "-v", "-vv",
                                    "--verbose", "--format", "--sort", "--column", "--no-column", "-n"})
_GIT_BRANCH_WRITE_FLAGS = frozenset({"-d", "-D", "--delete", "-m", "-M", "--move", "-c", "-C", "--copy", "-f",
                                     "--force", "-u", "--set-upstream-to", "--unset-upstream", "--edit-description",
                                     "-t", "--track", "--create-reflog"})
_GIT_CONFIG_WRITE_FLAGS = frozenset({"--add", "--unset", "--unset-all", "--replace-all", "--rename-section",
                                     "--remove-section", "-e", "--edit"})
_GIT_CONFIG_READ_FLAGS = frozenset({"--get", "--get-all", "--get-regexp", "--get-urlmatch", "-l", "--list",
                                    "--get-color", "--get-colorbool"})


def _git_reviewer_write(tokens: list) -> bool:
    sub, args = git_parts(tokens)
    if sub is None:
        return False
    flags = [a.split("=", 1)[0] for a in args if a.startswith("-")]
    positional = [a for a in args if not a.startswith("-")]
    first = positional[0].lower() if positional else ""
    if sub in _GIT_REVIEWER_WRITES:
        return True
    if sub in _GIT_REVIEWER_READ_WORDS:
        return first not in _GIT_REVIEWER_READ_WORDS[sub]
    if sub == "branch":
        if any(f in _GIT_BRANCH_WRITE_FLAGS for f in flags):
            return True
        return bool(positional) and not any(f in _GIT_BRANCH_LIST_FLAGS for f in flags)
    if sub == "tag":
        if any(f in ("-d", "--delete", "-a", "--annotate", "-s", "--sign", "-u", "-f", "--force", "-m", "-F") for f in flags):
            return True
        return bool(positional) and not any(f in ("-l", "--list", "-v", "--verify", "-n", "--contains", "--points-at",
                                                  "--merged", "--no-merged", "--sort", "--format") for f in flags)
    if sub == "config":
        if any(f in _GIT_CONFIG_WRITE_FLAGS for f in flags) or first in ("set", "unset", "rename-section", "remove-section", "edit"):
            return True
        return len(positional) >= 2 and first not in ("get", "list") and not any(f in _GIT_CONFIG_READ_FLAGS for f in flags)
    if sub == "symbolic-ref":
        return len(positional) >= 2 or any(f in ("-d", "--delete") for f in flags)
    if sub == "reflog":
        return first in ("expire", "delete")
    return False


def check_reviewer_writes(tokens: list, ctx: Ctx, findings: Findings) -> None:
    """Reviewer mode: deny every shell write the guard can name (read-only means the shell too)."""
    prog = progname(tokens[0])
    args = tokens[1:]
    low = [a.lower() for a in args]
    positional = [a for a in low if not a.startswith("-")]
    write = False
    if prog in ("tee", "tee-object"):
        write = any(a.lower() not in REVIEWER_NULL_TARGETS for a in positional)
    elif prog in REVIEWER_WRITE_PROGRAMS:
        write = not any(a in ("--help", "-h", "-?", "--version") for a in low)
    elif prog in _INPLACE_EDITORS and _is_inplace_edit(prog, args):
        write = True
    elif prog in EXTRA_WRITE_PROGRAMS:
        # A write when the program produces output (an output option, or an operand to rewrite/extract into),
        # never for a pure listing or test flag.
        if prog in _COMPRESS_PROGRAMS:
            write = bool(positional) and not any(a in ("-l", "--list", "-t", "--test", "-h", "--help", "-v", "--version") for a in low)
        elif prog == "unzip":
            write = not any(a in ("-l", "-v", "-t", "-p", "-z") for a in low)
        else:
            write = bool(extra_write_targets(prog, tokens)) or prog in ("truncate", "mkfifo", "split", "csplit")
    elif prog == "git":
        write = _git_reviewer_write(tokens)
    elif prog == "rsync":
        write = len([a for a in low if not a.startswith("-")]) >= 2
    elif prog == "gofmt":
        write = "-w" in low
    elif prog == "go":
        sub = positional[0] if positional else ""
        second = positional[1] if len(positional) > 1 else ""
        outputs = option_write_targets(tokens)
        if sub in ("fmt", "generate", "get", "install", "clean") or (sub == "mod" and second in ("tidy", "vendor", "edit", "init", "download")) \
                or (sub == "work" and second in ("init", "use", "edit", "sync", "vendor")):
            write = True
        elif sub == "build" or (sub == "test" and "-c" in low):
            # go build (and go test -c) write a binary into the working directory unless -o names a null target.
            write = not outputs or any(o.lower() not in REVIEWER_NULL_TARGETS for o in outputs)
    elif prog == "curl":
        write = any(a.startswith(("--output", "--remote-name", "--cookie-jar", "--dump-header", "--trace", "--stderr"))
                    or (re.match(r"^-[A-Za-z]+$", a) and any(ch in a[1:] for ch in "oOcD")) for a in args)
    elif prog == "wget":
        stdout_only = "--spider" in low or "--output-document=-" in low or any(a in ("-o-", "-qo-") for a in low) \
            or any(a == "-o" and k + 1 < len(low) and low[k + 1] == "-" for k, a in enumerate(low))
        write = not stdout_only
    elif prog in ("invoke-webrequest", "iwr", "invoke-restmethod", "irm"):
        write = any(a.startswith("-outf") for a in low)
    elif prog == "tar":
        operation = low[0] if low else ""
        write = bool(re.match(r"^-?[a-z]*[xcru][a-z]*$", operation) and not operation.startswith("--")) or any(
            a in ("--extract", "--get", "--create", "--append", "--update", "--delete") for a in low)
    elif prog in ("7z", "7za", "7zr"):
        write = bool(positional) and positional[0] in ("a", "d", "e", "u", "x", "rn")
    elif prog in ("pip", "pip3") or (PYTHON_PROG_RE.match(prog) and low[:2] == ["-m", "pip"]):
        write = any(a in ("install", "uninstall", "download", "wheel") for a in low)
    elif prog in ("npm", "pnpm", "yarn"):
        write = bool(positional) and positional[0] in ("install", "i", "ci", "add", "uninstall", "remove", "rm", "update", "upgrade", "link")
    elif prog == "find":
        write = any(a in ("-delete", "-fprint", "-fprint0", "-fprintf", "-fls") for a in low) or any(
            a in ("-exec", "-execdir", "-ok", "-okdir") and k + 1 < len(low) and progname(low[k + 1]) in REVIEWER_WRITE_PROGRAMS
            for k, a in enumerate(low))
    elif prog == "attrib":
        write = any(a[:1] in ("+", "-") and len(a) == 2 for a in low)
    elif prog == "icacls":
        write = any(a in ("/grant", "/grant:r", "/deny", "/remove", "/remove:g", "/remove:d", "/reset", "/setowner",
                          "/inheritance:e", "/inheritance:d", "/inheritance:r", "/restore", "/setintegritylevel") for a in low)
    if write:
        findings.deny("M", REVIEWER_WRITE_MESSAGE)


def _is_relative_target(target: str) -> bool:
    text = target.strip().strip("\"'").replace("\\", "/")
    if not text or text in (".", ".."):
        return False
    return not re.match(r"^(?:[A-Za-z]:|/|~|\$|%|\$\{)", text)


def check_write_targets(targets: list, ctx: Ctx, findings: Findings) -> None:
    for target in targets:
        if not target or target.startswith("-"):
            continue
        if ctx.mode == "reviewer" and target.lower() not in REVIEWER_NULL_TARGETS:
            findings.deny("M", REVIEWER_WRITE_MESSAGE)
        # C3: a relative write after a directory change into .claude or the rules directory that the guard could
        # not resolve is treated as landing inside that protected directory.
        if ctx.cwd_state == "protected" and _is_relative_target(target):
            findings.deny("G8", "A write after `cd` into .claude or the rules directory (which the guard could not "
                                "resolve) is treated as a protected write; use an explicit path outside them.")
        path = norm_path(target, ctx)
        if short_alias_unresolved(path) or short_alias_unresolved(_glob_literal_prefix(path)):
            findings.deny("G8", "The path uses an 8.3 short name that may stand for a protected file; use the long path.")
        protected_write_findings(path, ctx, findings)


def _reduce_only_reason_indexes(tokens: list) -> set:
    """Token indexes of the free-text --reason value of a reduce-only broker command."""
    found = cli_invocation(tokens)
    if not found or found[0] != "broker" or BROKER_SUBCOMMANDS.get(found[1]) != G0:
        return set()
    indexes = set()
    for k, token in enumerate(tokens):
        if token == "--reason" and k + 1 < len(tokens):
            indexes.add(k + 1)
        elif token.startswith("--reason="):
            indexes.add(k)
    return indexes


_NEW_ITEM_TYPE_FLAG_RE = re.compile(r"^-(?:ty(?:pe?)?|type|it(?:e(?:m(?:t(?:y(?:pe?)?)?)?)?)?)$")


def _new_item_is_directory(low_args: list) -> bool:
    """New-Item -ItemType Directory with no -Value or -Target."""
    directory = False
    for k, arg in enumerate(low_args):
        name, colon, value = arg.partition(":")
        if _NEW_ITEM_TYPE_FLAG_RE.match(name):
            value = value if colon else (low_args[k + 1] if k + 1 < len(low_args) else "")
            directory = value.strip("'\"") == "directory"
        elif re.match(r"^-(?:va|val|valu|value|ta|tar|targ|targe|target)$", name):
            return False
    return directory


def option_write_targets(tokens: list) -> list:
    """Files written through options: go -o/-coverprofile/..., git --output and format-patch/archive -o."""
    prog = progname(tokens[0])
    targets = []
    if prog == "go":
        args = tokens[1:]
        for k, arg in enumerate(args):
            if not arg.startswith("-"):
                continue
            name, eq, value = arg.lstrip("-").partition("=")
            if name.lower() in GO_OUTPUT_FLAGS:
                if eq:
                    targets.append(value)
                elif k + 1 < len(args):
                    targets.append(args[k + 1])
    elif prog == "git":
        sub, args = git_parts(tokens)
        for k, arg in enumerate(args):
            nxt = args[k + 1] if k + 1 < len(args) else ""
            if arg in ("--output", "--output-directory"):
                targets.append(nxt)
            elif arg.startswith(("--output=", "--output-directory=")):
                targets.append(arg.split("=", 1)[1])
            elif sub in ("format-patch", "archive") and arg == "-o":
                targets.append(nxt)
            elif sub in ("format-patch", "archive") and arg.startswith("-o") and len(arg) > 2:
                targets.append(arg[2:])
    return targets


_CLAUDE_NO_HOOK_FLAGS = (BARE_FLAG, "--dangerously-skip-permissions", "--allow-dangerously-skip-permissions", "--safe-mode")


def _settings_arg_problem(value: str, ctx: Ctx):
    """Why a `claude --settings` value cannot be allowed, or None. Reads the file (stdlib, at most 1 MB)."""
    text = value.strip()
    if not text.startswith("{"):
        raw = text.strip("\"'")
        candidates = [raw] if re.match(r"^(?:[A-Za-z]:|[/\\~])", raw) else [os.path.join(ctx.raw_cwd, raw)]
        candidates.append(norm_path(raw, ctx))
        for candidate in candidates:
            try:
                with open(os.path.expanduser(candidate), "rb") as handle:
                    text = handle.read(1_000_000).decode("utf-8", "surrogateescape")
                break
            except (OSError, ValueError):
                continue
        else:
            return "the settings file cannot be read for inspection"
    low = text.lower()
    if HOOK_KILL_RE.search(text) or re.search(r"['\"]bypasspermissions['\"]", low) or re.search(_CLAUDE_ENV, low):
        return "the settings disable hooks, bypass permissions or set a no-hooks environment variable"
    return None


def check_nested_claude(args: list, ctx: Ctx, findings: Findings) -> None:
    """Nested Claude sessions must keep the project hooks, settings and permission checks."""
    low = [a.lower() for a in args]
    if any(t in _CLAUDE_NO_HOOK_FLAGS or t.startswith(("--setting-sources", "--safe-mode=")) for t in low):
        findings.deny("G8", "Nested Claude sessions without project hooks, settings or permission checks (%s, "
                      "--safe-mode, --setting-sources, --dangerously-skip-permissions) are blocked." % BARE_FLAG)
    for k, token in enumerate(low):
        value = None
        if token == "--settings" and k + 1 < len(args):
            value = args[k + 1]
        elif token.startswith("--settings="):
            value = args[k].split("=", 1)[1]
        if value is not None:
            problem = _settings_arg_problem(value, ctx)
            if problem:
                findings.deny("G8", "`claude --settings`: %s." % problem)


# C4 writer coverage. In-place editors, and other programs whose operands or output options name files that are
# written. Routed to check_write_targets in main/implementer (protected paths) and to check_reviewer_writes in
# reviewer mode (any non-null path).
_INPLACE_EDITORS = frozenset({"sed", "perl", "ruby", "awk", "gawk"})
# Compressors rewrite each operand in place (dropping or adding a suffix in the same directory).
_COMPRESS_PROGRAMS = frozenset({"gzip", "gunzip", "bzip2", "bunzip2", "xz", "unxz", "zstd", "unzstd", "lz4", "brotli",
                                "pigz", "unpigz", "lzma", "unlzma"})
EXTRA_WRITE_PROGRAMS = _COMPRESS_PROGRAMS | frozenset({
    "sort", "uniq", "split", "truncate", "mkfifo", "zip", "unzip", "gpg", "csplit", "shuf", "fold", "expand",
})


_AWK_INPLACE_RE = re.compile(r"(?:^|[/\\])inplace(?:\.awk)?$")


def _is_inplace_edit(prog: str, args: list) -> bool:
    """True for sed/perl/ruby -i (including clusters like -Ei, -ni, -pi and -i.bak, and --in-place) and
    awk/gawk loading the inplace extension (-i inplace, -iinplace, -i inplace.awk, --include[=]inplace)."""
    if prog in ("awk", "gawk"):
        for k, arg in enumerate(args):
            low = arg.lower()
            value = None
            name = low.split("=", 1)[0]
            if low == "inplace" or _AWK_INPLACE_RE.search(low):
                value = low
            elif low in ("-i", "--include") or (len(name) >= 5 and "--include".startswith(name) and "=" not in low):
                value = args[k + 1].lower() if k + 1 < len(args) else None
            elif len(name) >= 5 and "--include".startswith(name):
                value = low.split("=", 1)[1]
            elif low.startswith("-i") and not low.startswith("--"):
                value = low[2:]
            if value and _AWK_INPLACE_RE.search(value):
                return True
        return False
    if prog not in ("sed", "perl", "ruby"):
        return False
    for arg in args:
        low = arg.lower()
        if low == "--in-place" or low.startswith("--in-place"):
            return True
        if arg.startswith("-") and not arg.startswith("--") and len(arg) > 1:
            letters = arg[1:].split(".", 1)[0]  # -i.bak -> i ; -Ei -> Ei ; -pi -> pi
            if "i" in letters:
                return True
    return False


def _opt_values(args: list, long_names: tuple, short: str = "") -> list:
    """Values of `--name V`, `--name=V`, and (when short is given, e.g. "-o") `-o V` and `-oV`."""
    values = []
    i = 0
    while i < len(args):
        arg = args[i]
        low = arg.lower()
        matched = False
        for name in long_names:
            if low == name and i + 1 < len(args):
                values.append(args[i + 1])
                i += 2
                matched = True
                break
            if low.startswith(name + "="):
                values.append(arg.split("=", 1)[1])
                i += 1
                matched = True
                break
        if matched:
            continue
        if short and arg == short and i + 1 < len(args):
            values.append(args[i + 1])
            i += 2
            continue
        if short and arg.startswith(short) and len(arg) > len(short) and not arg.startswith("--"):
            values.append(arg[len(short):])
        i += 1
    return values


def _long_name(name: str, long_names) -> str:
    """The long option a GNU-style spelling names: exact, or a prefix of at least three characters."""
    if name in long_names:
        return name
    return next((full for full in long_names if len(name) >= 3 and full.startswith(name)), "")


def _gnu_parse(args: list, short_values: str = "", long_values=()) -> tuple:
    """Split GNU getopt-style arguments into ([(option, value)], operands). Short options cluster (-uo FILE,
    -uoFILE); a letter in short_values takes the rest of its cluster or the next word. A long option in
    long_values (or a unique-enough prefix of one) takes `=value` or the next word; other long options keep an
    `=value` if they have one. Options may follow operands, as GNU getopt permutes."""
    options, operands = [], []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            operands += args[i + 1:]
            break
        if arg.startswith("--") and len(arg) > 2:
            name, eq, value = arg.partition("=")
            full = _long_name(name.lower(), long_values)
            if full and not eq:
                value = args[i + 1] if i + 1 < len(args) else ""
                i += 1
            options.append((full or name.lower(), value if (eq or full) else None))
            i += 1
            continue
        if arg.startswith("-") and len(arg) > 1:
            letters = arg[1:]
            for pos, letter in enumerate(letters):
                if letter in short_values:
                    value = letters[pos + 1:]
                    if not value:
                        value = args[i + 1] if i + 1 < len(args) else ""
                        i += 1
                    options.append(("-" + letter, value))
                    break
                options.append(("-" + letter, None))
            i += 1
            continue
        operands.append(arg)
        i += 1
    return options, operands


def _option_values(options: list, names) -> list:
    return [value for name, value in options if name in names and value]


# Decompressors write the operand name without its suffix (rules/security.md.gz -> rules/security.md).
_COMPRESS_SUFFIXES = (
    (".tar.gz", ".tar"), (".tgz", ".tar"), (".taz", ".tar"), (".txz", ".tar"), (".tlz", ".tar"), (".tbz2", ".tar"),
    (".tbz", ".tar"), (".tz2", ".tar"), (".tzst", ".tar"), (".gz", ""), (".z", ""), ("-gz", ""), ("_z", ""),
    ("-z", ""), (".xz", ""), (".lzma", ""), (".bz2", ""), (".bz", ""), (".zst", ""), (".lz4", ""), (".br", ""),
    (".lz", ""), (".lzo", ""),
)
_COMPRESS_OPTIONS = {
    # program: (short options that take a value, long options that take a value)
    "gzip": ("S", ("--suffix",)), "gunzip": ("S", ("--suffix",)), "pigz": ("Sbp", ("--suffix", "--blocksize", "--processes")),
    "unpigz": ("Sbp", ("--suffix", "--blocksize", "--processes")),
    "xz": ("SFCMT", ("--suffix", "--format", "--check", "--memlimit", "--threads")),
    "unxz": ("SFCMT", ("--suffix", "--format", "--check", "--memlimit", "--threads")),
    "zstd": ("oD", ("--output-file", "--output", "--dict", "--output-dir-flat", "--output-dir-mirror")),
    "unzstd": ("oD", ("--output-file", "--output", "--dict", "--output-dir-flat", "--output-dir-mirror")),
    "brotli": ("oqwSD", ("--output", "--quality", "--lgwin", "--suffix", "--dictionary")),
}


def _compress_targets(prog: str, args: list) -> list:
    short_values, long_values = _COMPRESS_OPTIONS.get(prog, ("", ()))
    options, operands = _gnu_parse(args, short_values, long_values)
    names = {name for name, _ in options}
    if names & {"-l", "--list", "-t", "--test"}:
        return []  # listing or integrity test, no write
    outputs = _option_values(options, ("-o", "--output", "--output-file", "--output-dir-flat", "--output-dir-mirror"))
    targets = list(operands) + outputs
    if names & {"-c", "--stdout", "--to-stdout"} or outputs:
        return targets  # the output goes to stdout or to the named file, not next to the operand
    suffixes = [s.lower() for s in _option_values(options, ("-S", "--suffix"))]
    for operand in operands:
        low = operand.lower()
        for suffix, replacement in [(s, "") for s in suffixes] + list(_COMPRESS_SUFFIXES):
            if suffix and low.endswith(suffix) and len(low) > len(suffix):
                targets.append(operand[:len(operand) - len(suffix)] + replacement)
                break
    return targets


def _unzip_parse(args: list) -> tuple:
    """(writes, destinations, members, option letters) of an unzip command line. -d takes a value in a cluster too
    (-od DIR, -d.); -x starts a list of excluded members; -l -v -t -p -c -z -Z only list, test or print."""
    dests, operands, letters_seen = [], [], set()
    excluding = False
    i = 0
    while i < len(args):
        arg = args[i]
        if arg.startswith("-") and len(arg) > 1:
            excluding = False
            letters = arg[1:]
            for pos, letter in enumerate(letters):
                letters_seen.add(letter)
                if letter in "dP":
                    rest = letters[pos + 1:]
                    if not rest and i + 1 < len(args):
                        rest = args[i + 1]
                        i += 1
                    if letter == "d" and rest:
                        dests.append(rest)
                    break
                if letter == "x":
                    excluding = True
            i += 1
            continue
        if not excluding:
            operands.append(arg)
        i += 1
    writes = not (letters_seen & set("lvtpczZ"))
    return writes, dests, operands[1:], letters_seen


def extra_write_targets(prog: str, tokens: list) -> list:
    """File targets of the C4 writer programs, for the protected-path check."""
    args = tokens[1:]
    nonflag = [a for a in args if not a.startswith("-")]
    if prog == "sort":
        options, _ = _gnu_parse(args, "koStT", ("--output", "--key", "--field-separator", "--buffer-size",
                                                 "--temporary-directory", "--files0-from", "--compress-program",
                                                 "--random-source", "--batch-size", "--parallel", "--sort"))
        return _option_values(options, ("-o", "--output"))
    if prog == "gpg":
        return _opt_values(args, ("--output",), "-o")
    if prog == "uniq":
        _, operands = _gnu_parse(args, "fsw", ("--skip-fields", "--skip-chars", "--check-chars"))
        operands = [o for o in operands if not re.match(r"^\+[0-9]+$", o)]  # obsolete +N skips characters
        return operands[1:2]  # uniq [INPUT [OUTPUT]]
    if prog == "split":
        _, operands = _gnu_parse(args, "abClnt", ("--suffix-length", "--additional-suffix", "--bytes", "--line-bytes",
                                                  "--lines", "--number", "--separator", "--filter"))
        return operands[1:2] or ["x"]  # split [FILE [PREFIX]]: the files PREFIXaa... (default x) are written
    if prog == "csplit":
        options, _ = _gnu_parse(args, "fbn", ("--prefix", "--suffix-format", "--digits"))
        return _option_values(options, ("-f", "--prefix")) or ["xx"]  # PREFIX00... (default xx)
    if prog == "truncate":
        return [v for v in nonflag if v not in _opt_values(args, ("--size", "--reference"), "-s") + _opt_values(args, (), "-r")]
    if prog == "mkfifo":
        return nonflag
    if prog in _COMPRESS_PROGRAMS:
        return _compress_targets(prog, args)  # each operand is rewritten in its own directory
    if prog == "zip":
        return nonflag[:1]  # the archive
    if prog == "unzip":
        writes, dests, _, _ = _unzip_parse(args)
        return dests if writes else []  # members and the current directory are checked by check_unzip
    if prog in ("shuf",):
        options, _ = _gnu_parse(args, "ino", ("--output", "--input-range", "--head-count", "--random-source"))
        return _option_values(options, ("-o", "--output"))
    if prog in ("fold", "expand"):
        return []
    return []


# Short options of writer programs, in clusters too: (letters whose value is a write target, other letters that
# take a value). `cp -t.claude/hooks x`, `cp -rtDIR x`, `patch -oFILE`.
_WRITER_SHORT_OPTIONS = {
    "cp": ("t", "S"), "mv": ("t", "S"), "install": ("t", "gmoS"), "ln": ("t", "S"),
    "patch": ("odr", "BDFipVYzgx"),
}


def _writer_targets(prog: str, args: list) -> list:
    """Write targets of a writer program: its operands, the value of every `--option=value` and PowerShell
    `-Param:value`, and the attached value of a target option in a short cluster (-t.claude/hooks)."""
    targets = []
    target_letters, value_letters = _WRITER_SHORT_OPTIONS.get(prog, ("", ""))
    for arg in args:
        if arg.startswith("--") and "=" in arg:
            targets.append(arg.split("=", 1)[1])
        elif re.match(r"^-[A-Za-z][\w-]*:.", arg):
            targets.append(arg.split(":", 1)[1])
        elif arg.startswith("-") and not arg.startswith("--") and len(arg) > 1:
            letters = arg[1:]
            for pos, letter in enumerate(letters):
                if letter in target_letters or letter in value_letters:
                    if letter in target_letters and letters[pos + 1:]:
                        targets.append(letters[pos + 1:])
                    break
        elif arg:
            targets.append(arg)
    return targets


_CURL_SHORT_VALUES = "AbcCdDeEFHKmoPQrTtuUwxXyYz"
_CURL_LONG_TARGETS = ("--output", "--dump-header", "--cookie-jar", "--trace", "--trace-ascii", "--stderr",
                      "--etag-save", "--hsts", "--alt-svc", "--libcurl")
_CURL_LONG_VALUES = _CURL_LONG_TARGETS + (
    "--output-dir", "--data", "--data-raw", "--data-binary", "--data-urlencode", "--data-ascii", "--header", "--user",
    "--request", "--user-agent", "--referer", "--cookie", "--config", "--form", "--form-string", "--max-time",
    "--range", "--upload-file", "--url", "--proxy", "--write-out", "--continue-at", "--connect-timeout", "--retry",
    "--cacert", "--capath", "--cert", "--key", "--json", "--resolve", "--connect-to", "--max-filesize",
    "--limit-rate", "--speed-limit", "--speed-time", "--time-cond", "--quote", "--interface", "--max-redirs",
    "--oauth2-bearer", "--proto", "--proto-redir", "--etag-compare", "--retry-delay", "--retry-max-time",
    "--variable", "--url-query", "--aws-sigv4", "--doh-url", "--create-file-mode", "--ciphers", "--proxy-user",
    "--netrc-file", "--local-port", "--expect100-timeout",
)
_WGET_SHORT_VALUES = "oaieOtTwQPUlARDIXBn"  # -n takes the rest of its cluster (-nd, -nH, -nc, -nv)
_WGET_LONG_VALUES = (
    "--output-document", "--output-file", "--append-output", "--directory-prefix", "--save-cookies", "--warc-file",
    "--rejected-log", "--input-file", "--execute", "--tries", "--timeout", "--wait", "--quota", "--user-agent",
    "--level", "--accept", "--reject", "--domains", "--include-directories", "--exclude-directories", "--base",
    "--header", "--post-data", "--post-file", "--user", "--password", "--load-cookies", "--referer", "--method",
    "--body-data", "--body-file", "--config", "--default-page", "--cut-dirs", "--limit-rate", "--bind-address",
    "--ca-certificate", "--certificate", "--private-key", "--http-user", "--http-password",
)
_URL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")


def _url_basename(url: str) -> str:
    path = re.sub(r"[?#].*$", "", _URL_RE.sub("", url, count=1))
    name = path.rsplit("/", 1)[-1] if "/" in path else ""
    return name or "index.html"


def download_write_targets(prog: str, args: list) -> tuple:
    """(files written, tree directory or False) of curl, wget, Invoke-WebRequest and Invoke-RestMethod. The tree
    directory (None for the current directory) is set for recursive wget, whose layout comes from the server."""
    if prog == "curl":
        options, operands = _gnu_parse(args, _CURL_SHORT_VALUES, _CURL_LONG_VALUES)
        names = {name for name, _ in options}
        targets = _option_values(options, ("-o", "-D", "-c") + _CURL_LONG_TARGETS)
        if names & {"-O", "--remote-name", "--remote-name-all"}:
            folder = (_option_values(options, ("--output-dir",)) or [None])[-1]
            targets += [_join_dest(folder, _url_basename(u)) for u in operands if _URL_RE.match(u)]
        return [t for t in targets if t != "-"], False
    if prog == "wget":
        options, operands = _gnu_parse(args, _WGET_SHORT_VALUES, _WGET_LONG_VALUES)
        names = {name for name, _ in options}
        if "--spider" in names:
            return [], False
        targets = _option_values(options, ("-o", "-a", "--output-file", "--append-output", "--save-cookies",
                                           "--rejected-log", "--warc-file"))
        documents = _option_values(options, ("-O", "--output-document"))
        prefix = (_option_values(options, ("-P", "--directory-prefix")) or [None])[-1]
        if documents:
            targets += documents
        else:
            targets += [_join_dest(prefix, _url_basename(u)) for u in operands if _URL_RE.match(u)]
        recursive = bool(names & {"-r", "--recursive", "-m", "--mirror", "-p", "--page-requisites"}) and not documents
        return [t for t in targets if t != "-"], (prefix if recursive else False)
    targets = []
    for k, arg in enumerate(args):
        name, colon, value = arg.partition(":")
        if arg.startswith("-") and _ps_param_is(name, ("-outfile",), 3):
            targets.append(value if colon else (args[k + 1] if k + 1 < len(args) else ""))
    return targets, False


def check_tar(args: list, ctx: Ctx, findings: Findings) -> None:
    """tar extraction writes members into -C/--directory (or the current directory); creation, append, update and
    delete write the -f archive (and --remove-files deletes the members)."""
    modes, flags, archives, dirs, members = set(), set(), [], [], []
    value_letters = "fCbKLNTXgHIVF"
    long_values = ("--file", "--directory", "--blocking-factor", "--files-from", "--exclude-from", "--exclude",
                   "--listed-incremental", "--format", "--use-compress-program", "--label", "--transform", "--xform",
                   "--owner", "--group", "--mode", "--mtime", "--newer", "--newer-mtime", "--after-date",
                   "--starting-file", "--tape-length", "--info-script", "--new-volume-script", "--rsh-command",
                   "--volno-file", "--checkpoint-action", "--record-size", "--strip-components", "--to-command",
                   "--index-file", "--quoting-style", "--pax-option", "--level")
    long_modes = {"--extract": "x", "--get": "x", "--create": "c", "--append": "r", "--update": "u",
                  "--delete": "D", "--list": "t", "--diff": "d", "--compare": "d", "--catenate": "A",
                  "--concatenate": "A"}

    def record(letter: str, value: str) -> None:
        if letter == "f":
            archives.append(value)
        elif letter == "C":
            dirs.append(value)

    pending = []
    i = 0
    while i < len(args):
        arg = args[i]
        if i == 0 and re.fullmatch(r"[A-Za-z]+", arg) and any(c in "Acdrtux" for c in arg):
            for letter in arg:  # old-style bundled options: tar xzf ARCHIVE; values follow in order
                flags.add(letter)
                if letter in "Acdrtux":
                    modes.add(letter)
                if letter in value_letters:
                    pending.append(letter)
            i += 1
            continue
        if pending:
            record(pending.pop(0), arg)
            i += 1
            continue
        if arg == "--":
            members += args[i + 1:]
            break
        if arg.startswith("--"):
            name, eq, value = arg.partition("=")
            full = _long_name(name.lower(), long_values) or _long_name(name.lower(), tuple(long_modes)) or name.lower()
            if full in long_values and not eq:
                value = args[i + 1] if i + 1 < len(args) else ""
                i += 1
            flags.add(full)
            if full in long_modes:
                modes.add(long_modes[full])
            elif full == "--file":
                archives.append(value)
            elif full == "--directory":
                dirs.append(value)
            i += 1
            continue
        if arg.startswith("-") and len(arg) > 1:
            letters = arg[1:]
            for pos, letter in enumerate(letters):
                flags.add(letter)
                if letter in "Acdrtux":
                    modes.add(letter)
                if letter in value_letters:
                    value = letters[pos + 1:]
                    if not value:
                        value = args[i + 1] if i + 1 < len(args) else ""
                        i += 1
                    record(letter, value)
                    break
            i += 1
            continue
        members.append(arg)
        i += 1
    if "x" in modes and not flags & {"O", "--to-stdout", "--to-command"}:
        for folder in dirs or [None]:
            check_tree_destination(folder, ctx, findings)
        base = dirs[-1] if dirs else None
        check_write_targets([_join_dest(base, m) for m in members], ctx, findings)
    if modes & {"c", "r", "u", "A", "D"}:
        check_write_targets([a for a in archives if a != "-"], ctx, findings)
        if "--remove-files" in flags:
            check_write_targets(members, ctx, findings)


def check_unzip(args: list, ctx: Ctx, findings: Findings) -> None:
    writes, dests, members, letters = _unzip_parse(args)
    if not writes:
        return
    for folder in dests or [None]:
        check_tree_destination(folder, ctx, findings)
    base = dests[-1] if dests else None
    targets = [_join_dest(base, m) for m in members]
    if "j" in letters:  # -j junks paths: every member lands in the destination itself
        targets += [_join_dest(base, posixpath.basename(m.replace("\\", "/"))) for m in members]
    check_write_targets(targets, ctx, findings)


# PowerShell parameters that take a value (common parameters included), for positional binding.
_PS_VALUE_PARAMS = ("-path", "-literalpath", "-pspath", "-destination", "-destinationpath", "-filter", "-include",
                    "-exclude", "-credential", "-tosession", "-fromsession", "-value", "-encoding", "-stream",
                    "-delimiter", "-newname", "-erroraction", "-warningaction", "-informationaction",
                    "-errorvariable", "-warningvariable", "-informationvariable", "-outvariable", "-outbuffer",
                    "-pipelinevariable", "-itemtype", "-name", "-target", "-filepath")
_PS_VALUE_ALIASES = frozenset({"-ea", "-wa", "-infa", "-ev", "-wv", "-iv", "-ov", "-ob", "-pv", "-lp"})


def _ps_bind(args: list) -> tuple:
    """({parameter: value}, positional values, switches) of a PowerShell cmdlet argument list."""
    named, positional, switches = {}, [], set()
    j = 0
    while j < len(args):
        arg = args[j]
        if arg.startswith("-") and len(arg) > 1 and not re.match(r"^-[0-9]", arg):
            name, colon, value = arg.lower().partition(":")
            full = next((p for p in _PS_VALUE_PARAMS if _ps_param_is(name, (p,), 3)), None)
            if full is None and name in _PS_VALUE_ALIASES:
                full = name
            if colon:
                named[full or name] = arg.split(":", 1)[1]
            elif full:
                named[full] = args[j + 1] if j + 1 < len(args) else ""
                j += 1
            else:
                switches.add(name)
            j += 1
            continue
        positional.append(arg)
        j += 1
    return named, positional, switches


def check_expand_archive(args: list, ctx: Ctx, findings: Findings) -> None:
    named, positional, _ = _ps_bind(args)
    dest = named.get("-destinationpath") or named.get("-destination")
    if dest is None:
        rest = positional if ("-path" in named or "-literalpath" in named or "-lp" in named) else positional[1:]
        dest = rest[0] if rest else None
    check_tree_destination(dest, ctx, findings)


def _recursive_copy(prog: str, args: list) -> tuple:
    """(recursive, destination or None for the current directory, has_destination) of a copy program."""
    if prog in ("copy-item", "cpi", "copy") and any(a.startswith("-") for a in args) or prog in ("copy-item", "cpi"):
        named, positional, switches = _ps_bind(args)
        recursive = any(_ps_param_is(s, ("-recurse",), 2) for s in switches)
        dest = named.get("-destination")
        if dest is None:
            rest = positional if ("-path" in named or "-literalpath" in named or "-lp" in named) else positional[1:]
            dest = rest[0] if rest else None
        return recursive, dest, True
    if prog in ("cp", "copy"):
        options, operands = _gnu_parse(args, "tS", ("--target-directory", "--suffix", "--backup", "--reflink",
                                                    "--sparse", "--preserve", "--no-preserve"))
        names = {name for name, _ in options}
        recursive = bool(names & {"-r", "-R", "-a", "--recursive", "--archive"})
        target = _option_values(options, ("-t", "--target-directory"))
        if target:
            return recursive, target[-1], True
        return recursive, (operands[-1] if len(operands) >= 2 else None), len(operands) >= 2
    if prog == "rsync":
        options, operands = _gnu_parse(args, "efTBM@", (
            "--rsh", "--exclude", "--include", "--exclude-from", "--include-from", "--files-from", "--filter",
            "--rsync-path", "--port", "--log-file", "--partial-dir", "--temp-dir", "--compare-dest", "--copy-dest",
            "--link-dest", "--backup-dir", "--suffix", "--chmod", "--chown", "--timeout", "--bwlimit",
            "--block-size", "--max-size", "--min-size", "--modify-window", "--out-format", "--password-file",
            "--protocol", "--iconv", "--checksum-choice", "--compress-choice", "--compress-level", "--skip-compress",
            "--info", "--debug", "--remote-option", "--usermap", "--groupmap", "--sockopts", "--outbuf",
            "--stop-after", "--stop-at", "--max-delete", "--max-alloc", "--write-batch", "--only-write-batch",
            "--read-batch", "--contimeout", "--address"))
        names = {name for name, _ in options}
        recursive = bool(names & {"-r", "-a", "--recursive", "--archive"})
        return recursive, (operands[-1] if len(operands) >= 2 else None), len(operands) >= 2
    if prog in ("xcopy", "robocopy"):
        switches = [a.lower() for a in args if a.startswith("/")]
        operands = [a for a in args if not a.startswith("/")]
        recursive = any(s in ("/s", "/e", "/mir") for s in switches)
        if len(operands) >= 2:
            return recursive, operands[1], True
        return recursive, None, prog == "xcopy"  # xcopy without a destination copies into the current directory
    return False, None, False


_TREE_COPY_PROGRAMS = frozenset({"cp", "copy", "copy-item", "cpi", "rsync", "xcopy", "robocopy"})


def check_tree_copy(prog: str, args: list, ctx: Ctx, findings: Findings) -> None:
    recursive, dest, has_dest = _recursive_copy(prog, args)
    if recursive and (has_dest or prog in ("copy-item", "cpi", "copy", "xcopy")):
        check_tree_destination(dest, ctx, findings)


def extract_destinations(prog: str, tokens: list) -> list:
    """Destination directories or files of extractors and copiers: tar -C, unzip -d, rsync's last operand,
    7z -o<dir>, Expand-Archive -DestinationPath. The source operands are read, not written."""
    args = tokens[1:]
    nonflag = [a for a in args if not a.startswith("-")]
    if prog == "tar":
        return _opt_values(args, ("--directory",), "-C")
    if prog == "rsync":
        return nonflag[-1:] if len(nonflag) >= 2 else []
    if prog in ("7z", "7za", "7zr"):
        return _opt_values(args, (), "-o") + nonflag[1:]  # -oDIR, plus files added to an archive
    if prog == "expand-archive":
        values = _opt_values(args, ("-destinationpath", "-dp", "-de", "-des", "-dest"))
        return values or nonflag[1:2]
    return []


def segment_checks(segment: Segment, ctx: Ctx, findings: Findings) -> None:
    tokens = segment.tokens
    if segment.out:
        check_write_targets(segment.out, ctx, findings)
    for target in segment.out + segment.inp:
        if secret_shell_path(norm_path(target, ctx), ctx):
            findings.deny("G3", "Redirects to or from secret files are blocked.")
    if not tokens:
        return
    prog = progname(tokens[0])
    low = [t.lower() for t in tokens[1:]]
    for name in segment.assigns:
        if AWS_ENV_NAME_RE.match(name):
            findings.deny("G4", "Setting AWS_PROFILE, AWS key variables or the AWS config and credential provider variables is blocked.")
        if name in CLAUDE_ENV_NAMES:
            findings.deny("G8", "Setting %s is blocked: it starts Claude without project hooks or settings." % name.upper())
    free_text = _reduce_only_reason_indexes(tokens)
    aws_dir = aws_dir_of(ctx)
    in_aws = ctx.cwd == aws_dir or ctx.cwd.startswith(aws_dir + "/")
    for k, token in enumerate(tokens):
        if k in free_text or not (in_aws or (_looks_like_path(token) and SECRET_HINT_RE.search(token))):
            continue
        ctx.path_checks += 1
        if ctx.path_checks > MAX_PATH_CHECKS:
            findings.deny("G8", "Command is too complex to inspect; split it.")
            break
        if secret_shell_path(norm_path(token, ctx), ctx):
            findings.deny("G3", "Secret files and the ~/.aws directory are blocked; read ~/.aws/config by its full path.")
            break
    if prog == "env" and all(t.startswith("-") for t in low):
        findings.deny("G3", "Bare `env` dumps the environment.")
    if prog == "set" and (not low or (len(low) == 1 and not low[0].startswith(("-", "+")) and "=" not in low[0])):
        findings.deny("G3", "Bare `set` dumps the environment.")
    if prog == "export" and (not low or low == ["-p"]):
        findings.deny("G3", "`export -p` dumps the environment.")
    if prog in ("declare", "typeset") and all(re.match(r"^-[px]+$", t) for t in low):
        findings.deny("G3", "`declare -x` dumps the environment.")
    if prog == "claude":
        check_nested_claude(tokens[1:], ctx, findings)
    if ctx.mode == "reviewer":
        check_reviewer_writes(tokens, ctx, findings)
    if prog == "dd":
        check_write_targets([t[3:] for t in tokens[1:] if t.lower().startswith("of=")], ctx, findings)
    check_cli(tokens, ctx, findings)
    if cli_invocation(tokens) is None:
        check_unplaced_launcher(tokens, ctx, findings)
    check_aws(tokens, findings, ctx)
    check_gh(tokens, ctx, findings)
    # git -C DIR runs in DIR: its path operands and outputs resolve there.
    _run_in_dirs(ctx, _git_chdirs(tokens), lambda: (check_git(tokens, ctx, findings),
                                                    check_write_targets(option_write_targets(tokens), ctx, findings)))
    check_delete(tokens, ctx, findings)
    check_indirect_targets(segment, prog, tokens[1:], ctx, findings)
    if prog in ("new-item", "ni") and _new_item_is_directory(low):
        pass  # directory only, the same as mkdir in Bash; the broker creates its own output directories
    elif prog in WRITER_PROGRAMS:
        check_write_targets(_writer_targets(prog, tokens[1:]), ctx, findings)
        if prog in _TREE_COPY_PROGRAMS:
            check_tree_copy(prog, tokens[1:], ctx, findings)
    elif prog in _INPLACE_EDITORS and _is_inplace_edit(prog, tokens[1:]):
        check_write_targets(tokens[1:], ctx, findings)
    elif prog in EXTRA_WRITE_PROGRAMS:
        check_write_targets(extra_write_targets(prog, tokens), ctx, findings)
        if prog == "unzip":
            check_unzip(tokens[1:], ctx, findings)
    elif prog == "tar":
        check_tar(tokens[1:], ctx, findings)
    elif prog in ("7z", "7za", "7zr"):
        check_write_targets(extract_destinations(prog, tokens), ctx, findings)
        positional = [t for t in low if not t.startswith("-")]
        if positional[:1] and positional[0] in ("x", "e"):
            outputs = _opt_values(tokens[1:], (), "-o")
            for folder in outputs or [None]:
                check_tree_destination(folder, ctx, findings)
    elif prog == "expand-archive":
        check_expand_archive(tokens[1:], ctx, findings)
    elif prog in ("curl", "wget", "invoke-webrequest", "iwr", "invoke-restmethod", "irm"):
        targets, tree = download_write_targets(prog, tokens[1:])
        check_write_targets(targets, ctx, findings)
        if tree is not False:
            check_tree_destination(tree, ctx, findings)


def _git_chdirs(tokens: list) -> list:
    """The -C directories of a git command line, before its subcommand (each is relative to the previous)."""
    if progname(tokens[0]) != "git":
        return []
    dirs = []
    j = 1
    while j < len(tokens) and tokens[j].startswith("-"):
        if tokens[j] == "-C" and j + 1 < len(tokens):
            dirs.append(tokens[j + 1])
        j += 2 if tokens[j] in _GIT_GLOBAL_WITH_VALUE else 1
    return dirs


# PowerShell cmdlets (and aliases) that take the item they change from the pipeline, and the Bash or Windows
# programs whose operands xargs supplies from the pipe. Copy-Item reads its pipeline item (the source).
_PIPELINE_PATH_PROGRAMS = frozenset({
    "remove-item", "ri", "rm", "rmdir", "rd", "del", "erase", "rename-item", "rni", "ren", "move-item", "mi", "move",
    "mv", "clear-content", "clc", "clear-item", "cli", "set-item", "si", "remove-itemproperty", "rp",
    "set-itemproperty", "sp", "clear-itemproperty", "clp", "set-content", "sc", "add-content", "ac",
})
_CONTENT_SINKS = frozenset({"set-content", "sc", "add-content", "ac", "out-file"})
_PS_PATH_PARAMS = ("-path", "-literalpath", "-pspath", "-filepath")


def _ps_explicit_path(args: list) -> bool:
    named, positional, _ = _ps_bind(args)
    return bool(positional) or any(p in named for p in _PS_PATH_PARAMS + ("-lp",))


def _indirect_target_words(segment: Segment, prog: str, args: list) -> list:
    """Literal words in the same command that reach a writer as the item it changes: through a pipeline
    (`Get-Item rules | Rename-Item`, `echo x | xargs rm`), a subexpression (`Remove-Item -Path (Resolve-Path
    .claude)`, `rm -rf $(echo .claude)`), or $_ in a ForEach-Object block after a pipeline."""
    words = []
    writer = prog in WRITER_PROGRAMS or prog in EXTRA_WRITE_PROGRAMS or prog in DELETE_PROGRAMS
    if segment.pipe_sources:
        if segment.via_xargs and (writer or (prog in _INPLACE_EDITORS and _is_inplace_edit(prog, args))):
            words += segment.pipe_sources
        elif segment.dialect != BASH and prog in _PIPELINE_PATH_PROGRAMS:
            if prog not in _CONTENT_SINKS or not _ps_explicit_path(args):
                words += segment.pipe_sources
    if segment.paren_sources:
        last = args[-1].lower().split(":", 1)[0] if args else ""
        if prog in (_PIPELINE_PATH_PROGRAMS - _CONTENT_SINKS) or prog in DELETE_PROGRAMS or prog in ("unlink", "shred", "truncate"):
            words += segment.paren_sources
        elif prog in _CONTENT_SINKS and (_ps_param_is(last, _PS_PATH_PARAMS) or not _ps_explicit_path(args)):
            words += segment.paren_sources
        elif writer and _ps_param_is(last, ("-destination", "-target", "--target-directory")):
            words += segment.paren_sources
    if segment.earlier_sources and prog in _PIPELINE_PATH_PROGRAMS and any(
            "$_" in a.lower() or "$psitem" in a.lower() for a in args):
        words += segment.earlier_sources
    return words


def check_indirect_targets(segment: Segment, prog: str, args: list, ctx: Ctx, findings: Findings) -> None:
    words = _indirect_target_words(segment, prog, args)
    if not words:
        return
    check_write_targets(words, ctx, findings)
    if prog in DELETE_PROGRAMS and any(_protected_delete_target(w, ctx) for w in words if "$" not in w and "%" not in w):
        findings.deny("G7", "Recursive deletion of a repository root, .git, .claude/worktrees or .codex/worktrees path is blocked.")


def analyze_shell(command: str, tool: str, ctx: Ctx, findings: Findings) -> None:
    if len(command) > MAX_COMMAND_CHARS:
        findings.deny("G8", "Command is too long to inspect; split it.")
        return
    analyze_command_string(command, ctx, 0, findings, PWSH if tool == "PowerShell" else BASH)


# ---------------------------------------------------------------------------
# File tools and MCP
# ---------------------------------------------------------------------------

SHELL_TOOLS = ("Bash", "PowerShell")
READ_TOOLS = ("Read", "Grep", "Glob")
WRITE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")


def _require_str(value, name: str):
    if not isinstance(value, str):
        raise ValueError("tool_input.%s must be a string" % name)
    return value


def _brace_expand(pattern: str, limit: int = 64) -> list:
    match = re.search(r"\{([^{}]*)\}", pattern)
    if not match:
        return [pattern]
    out = []
    for choice in match.group(1).split(","):
        for expanded in _brace_expand(pattern[:match.start()] + choice + pattern[match.end():], limit):
            out.append(expanded)
            if len(out) >= limit:
                return out
    return out


def _pattern_names_secret(alternative: str) -> bool:
    """True when a glob alternative itself names a secret file (.env*, *.pem, ~/.aws/credentials, ...)."""
    text = alternative.replace("\\", "/").lower()
    if SECRET_DIR_RE.search(text) or CREDENTIAL_SCRIPT in text:
        return True
    base = text.rstrip("/").rsplit("/", 1)[-1]
    return any(fnmatch.fnmatchcase(base, pattern) for pattern in (".env*", "*.pem", "*.key", "*.pfx", "shioaji.log"))


def _pattern_reaches_aws(alternative: str, aws_relative: list) -> bool:
    """True when a glob alternative searched from an ancestor of ~/.aws can match a credential file."""
    parts = alternative.replace("\\", "/").lower().strip("/").split("/")
    base, dirs = parts[-1], parts[:-1]
    if dirs:
        for k, component in enumerate(dirs):
            if component == "**":
                break
            if k < len(aws_relative) and not fnmatch.fnmatchcase(aws_relative[k], component):
                return False
        else:
            if len(dirs) < len(aws_relative):
                return False
    return base == "**" or any(fnmatch.fnmatchcase(name, base) for name in AWS_SECRET_SAMPLE_NAMES)


def analyze_read(tool: str, ti: dict, ctx: Ctx, findings: Findings) -> None:
    denied = "Reading secret files is blocked."
    if tool == "Read":
        path = _require_str(ti.get("file_path"), "file_path")
        normalized = norm_path(path, ctx)
        if is_secret_path(normalized) or short_alias_unresolved(normalized) or CREDENTIAL_SCRIPT in path.lower():
            findings.deny("G3", denied)
        return
    pattern = _require_str(ti.get("pattern"), "pattern")
    base = ti.get("path")
    if base is not None:
        base = _require_str(base, "path")
    if tool == "Grep":
        glob = ti.get("glob")
        globs = _brace_expand(_require_str(glob, "glob")) if glob is not None else []
    else:
        globs = _brace_expand(pattern)
    # Grep and Glob search the directory tree under path: it is a root, not a file.
    root = norm_path(base, ctx) if base else ctx.cwd
    if is_secret_path(root) or short_alias_unresolved(root) or CREDENTIAL_SCRIPT in (base or "").lower():
        findings.deny("G3", denied)
        return
    for alternative in globs:
        if _pattern_names_secret(alternative) or is_secret_path(norm_path(root.rstrip("/") + "/" + alternative, ctx)):
            findings.deny("G3", denied)
            return
    aws_dir = ctx.home.rstrip("/") + "/.aws"
    if root == aws_dir or root.startswith(aws_dir + "/"):
        findings.deny("G3", "Searching ~/.aws is blocked; read ~/.aws/config with the Read tool.")
        return
    prefix = root.rstrip("/") + "/"
    if aws_dir.startswith(prefix):
        aws_relative = aws_dir[len(prefix):].split("/")
        if (tool == "Grep" and not globs) or any(_pattern_reaches_aws(alt, aws_relative) for alt in globs):
            findings.deny("G3", "This search covers ~/.aws credentials; narrow path or glob to the files you need.")


def _existing_text(path_norm: str, raw_path: str) -> str:
    for candidate in (raw_path, path_norm):
        try:
            with open(candidate, "rb") as handle:
                return handle.read(8_000_000).decode("utf-8", "surrogateescape")
        except (OSError, ValueError):
            continue
    return ""


def analyze_write(tool: str, ti: dict, ctx: Ctx, findings: Findings) -> None:
    if tool == "NotebookEdit":
        raw_path = _require_str(ti.get("notebook_path"), "notebook_path")
        new_text = ti.get("new_source") or ""
        old_text = ""
        _require_str(new_text, "new_source")
    elif tool == "Write":
        raw_path = _require_str(ti.get("file_path"), "file_path")
        new_text = _require_str(ti.get("content"), "content")
        old_text = None
    elif tool == "Edit":
        raw_path = _require_str(ti.get("file_path"), "file_path")
        new_text = _require_str(ti.get("new_string"), "new_string")
        old_text = ti.get("old_string") or ""
        _require_str(old_text, "old_string")
    else:
        raw_path = _require_str(ti.get("file_path"), "file_path")
        edits = ti.get("edits")
        if not isinstance(edits, list):
            raise ValueError("tool_input.edits must be a list")
        new_parts, old_parts = [], []
        for edit in edits:
            if not isinstance(edit, dict):
                raise ValueError("edit must be an object")
            new_parts.append(_require_str(edit.get("new_string"), "new_string"))
            old_parts.append(_require_str(edit.get("old_string") or "", "old_string"))
        new_text, old_text = "\n".join(new_parts), "\n".join(old_parts)
    if ctx.mode == "reviewer":
        findings.deny("M", "This reviewer subagent is read-only.")
        return
    path = norm_path(raw_path, ctx)
    rel = project_relative(path, ctx)
    if short_alias_unresolved(path):
        findings.deny("G8", "The path uses an 8.3 short name that may stand for a protected file; use the long path.")
    if is_secret_path(path):
        findings.deny("G3", "Creating or editing secret files (.env*, *.pem, *.key, *.pfx, ~/.aws credentials) is blocked.")
    if in_aws_dir(path, ctx):
        findings.deny("G4", AWS_WRITE_MESSAGE)
    if FORGERY_PATH_RE.search(path):
        findings.deny("G2", "Writes under workspace/execution, workspace/risk or workspace/broker are blocked.")
    for group, rule in content_findings(rel, new_text, ctx.secrets):
        if group == "G8":
            before = old_text if old_text is not None else _existing_text(path, raw_path)
            hook_rx = HOOK_KILL_RE if path.endswith(".json") else HOOK_KILL_ASSIGN_RE
            if len(hook_rx.findall(new_text)) <= len(hook_rx.findall(before)):
                continue
        findings.deny(group, "Blocked content: %s." % rule)


def analyze_monitor(ti: dict, ctx: Ctx, findings: Findings) -> None:
    """Monitor runs `command` in the Bash shell environment, or opens a WebSocket (`ws`, no shell)."""
    command = ti.get("command")
    ws = ti.get("ws")
    if command is None and ws is None:
        raise ValueError("Monitor needs command or ws")
    if command is not None:
        analyze_shell(_require_str(command, "command"), "Monitor", ctx, findings)
    if ws is not None:
        if not isinstance(ws, dict):
            raise ValueError("tool_input.ws must be an object")
        _require_str(ws.get("url"), "ws.url")
        text = json.dumps(ws, ensure_ascii=False)
        # A WebSocket only receives events, like WebFetch (not in the matcher); only secret values are checked.
        if AWS_KEY_RE.search(text) or PEM_RE.search(text) or SK_RE.search(text) or any(v in text for v in ctx.secrets):
            findings.deny("G5", "The WebSocket URL carries a secret-looking value.")


MCP_PREVIEW_START_RE = re.compile(r"^mcp__.+__preview_start$")
MAX_LAUNCH_JSON_BYTES = 1_000_000


def _launch_configurations(ctx: Ctx, findings: Findings):
    """Configurations of .claude/launch.json in the project and the cwd; None after a deny."""
    configurations = []
    seen = set()
    for base in (ctx.raw_project_dir, ctx.raw_cwd):
        if not base:
            continue
        path = os.path.join(base, ".claude", "launch.json")
        key = _clean_path(path)
        if key in seen:
            continue
        seen.add(key)
        try:
            with open(path, "rb") as handle:
                raw = handle.read(MAX_LAUNCH_JSON_BYTES + 1)
        except OSError:
            continue
        try:
            if len(raw) > MAX_LAUNCH_JSON_BYTES:
                raise ValueError("too large")
            data = json.loads(raw.decode("utf-8", "surrogateescape").lstrip("﻿"))
        except (ValueError, RecursionError):
            findings.deny("G8", "preview_start: .claude/launch.json cannot be parsed for inspection.")
            return None
        items = data.get("configurations") if isinstance(data, dict) else None
        if not isinstance(items, list):
            findings.deny("G8", "preview_start: .claude/launch.json has no configurations list to inspect.")
            return None
        configurations += [item for item in items if isinstance(item, dict)]
    return configurations


def analyze_preview_start(ti: dict, ctx: Ctx, findings: Findings) -> None:
    """preview_start {name} runs runtimeExecutable + runtimeArgs (with env) from .claude/launch.json."""
    name = ti.get("name")
    if name is None:
        return  # a url-only preview opens a browser tab and runs nothing
    _require_str(name, "name")
    configurations = _launch_configurations(ctx, findings)
    for configuration in configurations or []:
        if configuration.get("name") != name:
            continue
        executable = configuration.get("runtimeExecutable")
        args = configuration.get("runtimeArgs", [])
        env = configuration.get("env", {})
        if (executable is not None and not isinstance(executable, str)) or not isinstance(args, list) \
                or not all(isinstance(a, str) for a in args) or not isinstance(env, dict):
            findings.deny("G8", "preview_start: the launch configuration has fields the guard cannot inspect.")
            return
        parts = ["%s=%s" % (k, v) for k, v in env.items() if isinstance(k, str) and isinstance(v, str)]
        parts += ([executable] if executable else []) + args
        analyze_command_string(_join_cmd_body(parts), ctx, 1, findings, None)


def analyze_mcp(tool: str, ti, ctx: Ctx, findings: Findings) -> None:
    # Every MCP input, the AWS connector's run_script, call_aws and get_presigned_url included (allowed by Owner
    # decision 3, changed to B), gets the G5 secret-value scan.
    text = json.dumps(ti, ensure_ascii=False)
    if AWS_KEY_RE.search(text) or PEM_RE.search(text) or SK_RE.search(text) or any(v in text for v in ctx.secrets):
        findings.deny("G5", "The MCP call carries a secret-looking value.")
    # A `command` (the Desktop terminal run_in_terminal types it into the user's PowerShell or login shell) gets
    # the full shell analysis under both dialects.
    command = ti.get("command")
    if command is not None:
        _require_str(command, "command")
        cwd = ti.get("cwd")
        if isinstance(cwd, str) and cwd.strip():
            ctx.cwd = ctx.session_cwd = norm_path(cwd, ctx)
            ctx.raw_cwd = cwd if os.path.isabs(os.path.expanduser(cwd)) else os.path.join(ctx.raw_cwd, cwd)
        if len(command) > MAX_COMMAND_CHARS:
            findings.deny("G8", "Command is too long to inspect; split it.")
        else:
            analyze_command_string(command, ctx, 0, findings, None)
    if MCP_PREVIEW_START_RE.match(tool):
        analyze_preview_start(ti, ctx, findings)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def parse_mode(argv: list):
    mode = "main"
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--mode" and i + 1 < len(argv):
            mode = argv[i + 1]
            i += 2
        elif arg.startswith("--mode="):
            mode = arg.split("=", 1)[1]
            i += 1
        else:
            return None
    return mode if mode in MODES else None


def _decision_json(decision: str, reason: str) -> str:
    return json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": decision,
            "permissionDecisionReason": reason,
        }
    })


_RAW_TOOL_RE = re.compile(r'"tool_name"\s*:\s*"((?:[^"\\]|\\.)*)"')
_RAW_COMMAND_RE = re.compile(r'"command"\s*:\s*"((?:[^"\\]|\\.)*)"')


def _raw_shell_command(text: str):
    """(tool, command) from unparseable JSON, only for exactly one Bash or PowerShell tool_name and command."""
    tools = _RAW_TOOL_RE.findall(text)
    commands = _RAW_COMMAND_RE.findall(text)
    if len(tools) != 1 or tools[0] not in SHELL_TOOLS or len(commands) != 1:
        return None, None
    try:
        return tools[0], json.loads('"' + commands[0] + '"')
    except ValueError:
        return None, None


def evaluate(argv: list, raw: bytes, env: dict) -> tuple:
    """Return (exit_code, stdout_text, stderr_text)."""
    text = raw.decode("utf-8", "surrogateescape").lstrip("﻿")
    mode = parse_mode(argv)
    if mode is None:
        return 2, "", "[aiql-guard] Unknown guard arguments; failing closed."
    try:
        payload = json.loads(text)
    except (ValueError, RecursionError, MemoryError):
        payload = None  # the raw G0 fallback below still sees a reduce-only command
    tool = payload.get("tool_name") if isinstance(payload, dict) else None
    tool_input = payload.get("tool_input") if isinstance(payload, dict) else None
    cwd = payload.get("cwd") if isinstance(payload, dict) and isinstance(payload.get("cwd"), str) else ""
    project_dir = env.get("CLAUDE_PROJECT_DIR") or cwd or os.getcwd()
    ctx = Ctx(project_dir, cwd, mode, env)

    # G0: before anything that can fail. Never denies, never asks.
    if mode == "main":
        g0_tool, command = None, None
        if isinstance(tool_input, dict) and tool in SHELL_TOOLS:
            g0_tool, command = tool, tool_input.get("command")
        elif payload is None:
            g0_tool, command = _raw_shell_command(text)
        if g0_tool and g0_fast_path(command, g0_tool, ctx):
            return 0, _decision_json("allow", "aiql-guard G0: verified reduce-only command"), ""

    if not isinstance(payload, dict):
        return 2, "", "[aiql-guard] Unparseable hook input; failing closed."
    if not isinstance(tool, str) or not tool:
        return 2, "", "[aiql-guard] Hook input has no tool_name; failing closed."
    if not isinstance(tool_input, dict):
        return 2, "", "[aiql-guard] Hook input has no tool_input object; failing closed."

    findings = Findings()
    try:
        if tool in SHELL_TOOLS:
            analyze_shell(_require_str(tool_input.get("command"), "command"), tool, ctx, findings)
        elif tool == "Monitor":
            analyze_monitor(tool_input, ctx, findings)
        elif tool in READ_TOOLS:
            analyze_read(tool, tool_input, ctx, findings)
        elif tool in WRITE_TOOLS:
            analyze_write(tool, tool_input, ctx, findings)
        elif tool.startswith("mcp__"):
            analyze_mcp(tool, tool_input, ctx, findings)
        else:
            return 2, "", "[aiql-guard] Unknown tool `%s`; failing closed. Add it to the guard before matching it." % tool[:80]
    except ValueError as exc:
        return 2, "", "[aiql-guard] Malformed %s input (%s); failing closed." % (tool, exc)

    denies = findings.of("deny")
    if denies:
        lines = []
        groups = []
        for _, group, message in denies[:4]:
            lines.append("[aiql-guard %s] %s" % (group, message))
            if group not in groups:
                groups.append(group)
        for group in groups:
            lines.append("Safe alternative (%s): %s" % (group, SAFE_ALTERNATIVE.get(group, "ask the Owner.")))
        return 2, "", "\n".join(lines)
    asks = findings.of("ask")
    if asks:
        reason = " ".join("[aiql-guard %s] %s" % (group, message) for _, group, message in asks[:4])
        return 0, _decision_json("ask", reason), ""
    return 0, "", ""


def _write(stream, text: str) -> None:
    if text:
        data = (text if text.endswith("\n") else text + "\n").encode("utf-8", "replace")
        stream.buffer.write(data)
        stream.buffer.flush()


def _watchdog() -> None:
    try:
        _write(sys.stderr, "[aiql-guard] Guard exceeded its time budget; failing closed.")
    finally:
        os._exit(2)


def main() -> int:
    timer = threading.Timer(WATCHDOG_SECONDS, _watchdog)
    timer.daemon = True
    timer.start()
    try:
        raw = sys.stdin.buffer.read()
        code, out, err = evaluate(sys.argv[1:], raw, dict(os.environ))
        _write(sys.stdout, out)
        _write(sys.stderr, err)
        return code
    except BaseException:  # fail closed on anything, including KeyboardInterrupt
        try:
            _write(sys.stderr, "[aiql-guard] Internal guard error; failing closed.")
        except BaseException:
            pass
        return 2
    finally:
        timer.cancel()


if __name__ == "__main__":
    sys.exit(main())
