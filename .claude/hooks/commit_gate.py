#!/usr/bin/env python3
"""AI Quant Lab commit/push gate for the interactive Claude Code agent.

Registered in .claude/settings.json as a PreToolUse command hook on
Bash|PowerShell|Monitor and the Desktop terminal tool (mcp__terminal__run_in_terminal,
whose shell is unknown, so its command is tokenized under both dialects as the guard
does) with onFailure: continue, through a runpy launcher that
exits 0 when this file is missing or cannot load (a plain `python <missing
file>` exits 2, which the hook protocol would read as a deny of every shell
command). It fails open on its own errors: a crash here must never block a
shell command, least of all a de-risking one. For any command that is not
`git commit` or `git push` it exits 0 within milliseconds, before parsing
anything.

On `git commit`: runs `go test ./tests/repositoryhygiene/...` (the single
source of the forbidden-path rules) and the G5 content scan of the staged diff
(plus unstaged tracked changes for `commit -a`).
On `git push`: runs the G5 content scan over the outgoing commits.

A real finding exits 2 with at most 20 grep-friendly `ERROR commit-gate:` lines.
The scanner is shared with guard.py (loaded by file path, so `python -I` is fine).
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys

MAX_ERROR_LINES = 20
GO_TIMEOUT_SECONDS = 240
GIT_TIMEOUT_SECONDS = 60
MAX_PUSH_COMMITS = 200
# Tools that run shell commands, and the names of the guard's tokenizer dialects for each. The terminal tool
# types into the user's PowerShell or login shell, so its command is read under both.
SHELL_DIALECTS = {
    "Bash": ("BASH",),
    "Monitor": ("BASH",),
    "PowerShell": ("PWSH",),
    "mcp__terminal__run_in_terminal": ("BASH", "PWSH"),
}


def _out(text: str) -> None:
    sys.stdout.buffer.write((text + "\n").encode("utf-8", "replace"))
    sys.stdout.buffer.flush()


def _err(lines: list) -> None:
    body = "\n".join(lines[:MAX_ERROR_LINES]) + "\n"
    sys.stderr.buffer.write(body.encode("utf-8", "replace"))
    sys.stderr.buffer.flush()


def _notice(message: str) -> int:
    """Fail open with a user-visible notice."""
    _out(json.dumps({"systemMessage": "commit gate: " + message}))
    return 0


def _load_guard():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "guard.py")
    spec = importlib.util.spec_from_file_location("aiql_guard_for_commit_gate", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(args: list, cwd: str, timeout: int):
    return subprocess.run(
        args,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def git_actions(guard, command: str, dialect=None) -> list:
    """Return [(subcommand, args, git_dir_option)] for git commit/push segments.

    The guard's command_tokens() skips what can stand in front of git: assignments
    (FOO=1, and PowerShell `$r = ` heads), shell keywords (if/then/do/while/until/!),
    wrappers with their options (time -p, nice, timeout, env ...) and a separate
    cmd /c switch.
    """
    found = []
    strip = getattr(guard, "command_tokens", None)
    for backtick_separates in (False, True):
        for segment in guard.tokenize(command, backtick_separates, dialect):
            tokens = list(segment.tokens)
            if strip is not None:
                tokens = strip(tokens)
            while tokens and guard._ASSIGN_RE.match(tokens[0]):
                tokens = tokens[1:]
            if not tokens or guard.progname(tokens[0]) != "git":
                continue
            directory = None
            j = 1
            while j < len(tokens):
                token = tokens[j]
                if token == "-C" and j + 1 < len(tokens):
                    directory = tokens[j + 1]
                    j += 2
                elif token in guard._GIT_GLOBAL_WITH_VALUE:
                    j += 2
                elif token.startswith("-"):
                    j += 1
                else:
                    break
            if j < len(tokens) and tokens[j].lower() in ("commit", "push"):
                item = (tokens[j].lower(), tokens[j + 1:], directory)
                if item not in found:
                    found.append(item)
    return found


def scan_diff(guard, diff_text: str, secrets: list) -> list:
    """Scan added lines of a unified diff, per file, with guard.content_findings."""
    added = {}
    current = None
    for line in diff_text.splitlines():
        if line.startswith("+++ "):
            target = line[4:].strip()
            current = None if target == "/dev/null" else (target[2:] if target.startswith("b/") else target)
            continue
        if line.startswith("+") and current is not None:
            added.setdefault(current, []).append(line[1:])
    errors = []
    for path in sorted(added):
        for group, rule in guard.content_findings(path, "\n".join(added[path]), secrets):
            if group in ("G5",):
                errors.append("ERROR commit-gate: %s: %s %s" % (path, group, rule))
    return errors


def hygiene(top: str) -> tuple:
    """Return (errors, notice)."""
    if not os.path.isdir(os.path.join(top, "tests", "repositoryhygiene")):
        return [], "tests/repositoryhygiene not found; hygiene check skipped"
    try:
        result = _run(["go", "test", "./tests/repositoryhygiene/..."], top, GO_TIMEOUT_SECONDS)
    except FileNotFoundError:
        return [], "go is not on PATH; hygiene check skipped"
    except subprocess.TimeoutExpired:
        return [], "hygiene check timed out; skipped"
    if result.returncode == 0:
        return [], None
    errors = []
    for line in (result.stdout + "\n" + result.stderr).splitlines():
        text = line.strip()
        if not text or text.startswith(("ok ", "FAIL\t", "FAIL ", "=== RUN", "--- FAIL", "exit status")):
            continue
        errors.append("ERROR commit-gate: hygiene: " + text)
    return errors or ["ERROR commit-gate: hygiene: go test ./tests/repositoryhygiene/... failed"], None


def check_commit(guard, args: list, top: str, secrets: list) -> tuple:
    errors, notice = hygiene(top)
    diffs = []
    staged = _run(["git", "diff", "--cached", "--no-color", "--no-ext-diff", "--unified=0"], top, GIT_TIMEOUT_SECONDS)
    diffs.append(staged.stdout)
    shorts = [a for a in args if a.startswith("-") and not a.startswith("--")]
    if "--all" in args or any("a" in a[1:] for a in shorts if a[1:].isalpha()):
        unstaged = _run(["git", "diff", "--no-color", "--no-ext-diff", "--unified=0"], top, GIT_TIMEOUT_SECONDS)
        diffs.append(unstaged.stdout)
    errors += scan_diff(guard, "\n".join(diffs), secrets)
    return errors, notice


def check_push(guard, args: list, top: str, secrets: list) -> tuple:
    positional = [a for a in args if not a.startswith("-")]
    sources = []
    for spec in positional[1:]:
        source = spec.lstrip("+").split(":", 1)[0]
        if source:
            sources.append(source)
    if not sources:
        sources = ["HEAD"]
    errors = []
    for source in sources:
        verify = _run(["git", "rev-parse", "--verify", "--quiet", source + "^{commit}"], top, GIT_TIMEOUT_SECONDS)
        if verify.returncode != 0:
            continue
        log = _run(
            ["git", "log", "-p", "--no-color", "--no-ext-diff", "--unified=0", "--format=", "--max-count=%d" % MAX_PUSH_COMMITS,
             source, "--not", "--remotes"],
            top,
            GIT_TIMEOUT_SECONDS,
        )
        errors += scan_diff(guard, log.stdout, secrets)
    return errors, None


def gate(raw: bytes) -> int:
    payload = json.loads(raw.decode("utf-8", "surrogateescape").lstrip("﻿"))
    tool = payload.get("tool_name") if isinstance(payload, dict) else None
    if tool not in SHELL_DIALECTS:
        return 0
    tool_input = payload.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if not isinstance(command, str):
        return 0
    guard = _load_guard()
    if len(command) > guard.MAX_COMMAND_CHARS:
        return 0  # the guard denies commands this long; do not spend minutes tokenizing them here
    actions = []
    for name in SHELL_DIALECTS[tool]:
        for item in git_actions(guard, command, getattr(guard, name, None)):
            if item not in actions:
                actions.append(item)
    if not actions:
        return 0
    base = payload.get("cwd") if isinstance(payload.get("cwd"), str) and payload.get("cwd") else (
        os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    )
    tool_cwd = tool_input.get("cwd")
    if isinstance(tool_cwd, str) and tool_cwd.strip():
        base = os.path.join(base, os.path.expanduser(tool_cwd))  # the terminal tool may name its own directory
    secrets = [os.environ.get(name, "") for name in guard.SECRET_ENV_NAMES]
    secrets = [value for value in secrets if len(value) >= 8]
    errors = []
    notices = []
    for sub, args, directory in actions:
        where = os.path.join(base, directory) if directory else base
        try:
            top_result = _run(["git", "rev-parse", "--show-toplevel"], where, GIT_TIMEOUT_SECONDS)
        except (FileNotFoundError, NotADirectoryError, OSError):
            notices.append("git or the working directory is unavailable; gate skipped")
            continue
        if top_result.returncode != 0:
            notices.append("not inside a git work tree; gate skipped")
            continue
        top = top_result.stdout.strip()
        found, notice = (check_commit if sub == "commit" else check_push)(guard, args, top, secrets)
        errors += found
        if notice:
            notices.append(notice)
    if errors:
        unique = []
        for line in errors:
            if line not in unique:
                unique.append(line)
        if len(unique) > MAX_ERROR_LINES:
            unique = unique[: MAX_ERROR_LINES - 1] + ["ERROR commit-gate: %d more findings not shown" % (len(unique) - MAX_ERROR_LINES + 1)]
        _err(unique)
        return 2
    if notices:
        return _notice("; ".join(notices))
    return 0


def main() -> int:
    try:
        raw = sys.stdin.buffer.read()
    except BaseException:
        return 0
    if b"git" not in raw or (b"commit" not in raw and b"push" not in raw):
        return 0
    try:
        return gate(raw)
    except BaseException as exc:  # fail open: never block a shell command on a gate crash
        try:
            return _notice("skipped after an internal error (%s)" % type(exc).__name__)
        except BaseException:
            return 0


if __name__ == "__main__":
    sys.exit(main())
