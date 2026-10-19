"""Context budget for the interactive Claude Code harness.

CLAUDE.md is loaded into every session, and model-invoked skill descriptions
are listed in every session. These checks keep that always-loaded text small,
keep the retired Codex routing ritual from coming back, and keep CLAUDE.md
pointing only at paths that exist. Reasons and owners:
workspace/decisions/2026-10-18-claude-code-harness.md.
"""

from __future__ import annotations

import json
import pathlib
import re
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[2]
CLAUDE_MD = ROOT / "CLAUDE.md"
SKILLS = ROOT / ".claude" / "skills"
AGENTS = ROOT / ".claude" / "agents"
RULES = ROOT / ".claude" / "rules"

MAX_CLAUDE_MD_CHARS = 3000
MAX_CLAUDE_MD_LINES = 80
MAX_MODEL_INVOKED_DESCRIPTION_CHARS = 3000

_NOT_ASCII_WORD_BEFORE = r"(?<![A-Za-z0-9_])"
_NOT_ASCII_WORD_AFTER = r"(?![A-Za-z0-9_])"

# Python's \b treats CJK characters as word characters, so ASCII-only
# lookarounds are used to catch tokens written directly next to Chinese text.
BANNED_TOKENS = {
    "Model Recommendation": re.compile(r"Model\s+Recommendation"),
    "LUNA": re.compile(_NOT_ASCII_WORD_BEFORE + "LUNA" + _NOT_ASCII_WORD_AFTER),
    "TERRA": re.compile(_NOT_ASCII_WORD_BEFORE + "TERRA" + _NOT_ASCII_WORD_AFTER),
    "SOL / (routing)": re.compile(_NOT_ASCII_WORD_BEFORE + r"SOL\s*/"),
    "Lean/Standard/Deep": re.compile(r"Lean\s*[/／|｜]\s*Standard\s*[/／|｜]\s*Deep"),
    "鐵律": re.compile("鐵律"),
    "Codex Thread": re.compile(r"Codex\s+Thread"),
    "codex_app.": re.compile(r"codex_app\."),
}

KNOWN_REPO_ROOTS = (
    "tools/", "rules/", "internal/", "cmd/", "deploy/", "scripts/", "workspace/",
    "tests/", ".claude/", "docs/", "frontend/", "strategies/",
)
PLACEHOLDER_MARKERS = ("<", ">", "*", "{", "}", "...")
TRAILING_PUNCTUATION = "，。；：、,.;:)）」"

BUILTIN_SLASH_COMMANDS = frozenset({
    "goal", "code-review", "security-review", "simplify", "plan", "effort",
    "memory", "hooks", "doctor", "skills", "status", "agents",
})
OWNER_ONLY_SKILLS = ("deploy", "live-readiness", "standards-spec-review")

RETIRED_PATHS = (
    "AGENTS.md",
    "skills",
    "agents",
    "workflows",
    ".agents",
    # Renamed project skills; the old names must not come back, because a
    # project skill named code-review shadows the built-in /code-review.
    ".claude/skills/code-review",
    ".claude/skills/check-ai-quant-lab-aws-status",
    ".claude/skills/deploy-ai-quant-lab-cloud-runtime",
)


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] == '"':
        return json.loads(value)
    if len(value) >= 2 and value[0] == value[-1] == "'":
        return value[1:-1].replace("''", "'")
    return value


def read_frontmatter(path: pathlib.Path) -> dict[str, object] | None:
    """Read the top-level keys of a YAML frontmatter block, stdlib only.

    Supports what the harness files use: scalars (plain or quoted), folded or
    literal block scalars, and lists of scalars. Nested maps such as hooks are
    skipped. Returns None when the file has no frontmatter.
    """
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return None
    end = text.find("\n---", 4)
    if end < 0:
        return None
    lines = text[4:end].split("\n")
    result: dict[str, object] = {}
    index = 0
    while index < len(lines):
        line = lines[index]
        index += 1
        match = re.match(r"^([A-Za-z0-9_-]+):(.*)$", line)
        if not match:
            continue
        key, rest = match.group(1), match.group(2).strip()
        block: list[str] = []
        while index < len(lines) and (lines[index].startswith((" ", "\t")) or not lines[index].strip()):
            block.append(lines[index])
            index += 1
        if rest in ("|", ">", "|-", ">-", "|+", ">+"):
            parts = [item.strip() for item in block if item.strip()]
            result[key] = (" " if rest.startswith(">") else "\n").join(parts)
        elif rest == "":
            items = [item.strip() for item in block if item.strip()]
            if items and all(item.startswith("- ") for item in items):
                result[key] = [_unquote(item[2:]) for item in items]
            else:
                result[key] = {} if items else ""
        elif rest.startswith("[") and rest.endswith("]"):
            result[key] = [_unquote(item) for item in rest[1:-1].split(",") if item.strip()]
        else:
            continuation = [item.strip() for item in block if item.strip()]
            if continuation:
                rest = " ".join([rest, *continuation])
            value = _unquote(rest)
            if isinstance(value, str) and value.lower() in ("true", "false"):
                result[key] = value.lower() == "true"
            else:
                result[key] = value
    return result


def project_skills() -> dict[str, dict[str, object]]:
    skills: dict[str, dict[str, object]] = {}
    for skill_file in sorted(SKILLS.glob("*/SKILL.md")):
        skills[skill_file.parent.name] = read_frontmatter(skill_file) or {}
    return skills


def project_agents() -> dict[str, dict[str, object]]:
    return {path.stem: read_frontmatter(path) or {} for path in sorted(AGENTS.glob("*.md"))}


def harness_text_files() -> list[pathlib.Path]:
    files = [CLAUDE_MD]
    for base in (SKILLS, AGENTS, RULES):
        files.extend(path for path in sorted(base.rglob("*")) if path.is_file())
    return files


def backticked_spans(text: str) -> list[str]:
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    return re.findall(r"`([^`\n]+)`", text)


class ClaudeMdBudgetTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = CLAUDE_MD.read_text(encoding="utf-8")

    def test_claude_md_stays_within_character_and_line_caps(self) -> None:
        self.assertLessEqual(len(self.text), MAX_CLAUDE_MD_CHARS, "CLAUDE.md characters")
        self.assertLessEqual(len(self.text.splitlines()), MAX_CLAUDE_MD_LINES, "CLAUDE.md lines")

    def test_claude_md_imports_nothing(self) -> None:
        for number, line in enumerate(self.text.splitlines(), start=1):
            self.assertIsNone(re.match(r"^\s*@\S", line), f"CLAUDE.md:{number} is an @import")

    def test_backticked_repo_paths_in_claude_md_exist(self) -> None:
        checked = []
        for span in backticked_spans(self.text):
            for token in span.split():
                token = token.rstrip(TRAILING_PUNCTUATION)
                if token.startswith("./"):
                    token = token[2:]
                if "/" not in token or not token.startswith(KNOWN_REPO_ROOTS):
                    continue
                if any(marker in token for marker in PLACEHOLDER_MARKERS):
                    continue
                checked.append(token)
                self.assertTrue((ROOT / token.rstrip("/")).exists(), f"CLAUDE.md points to missing path {token}")
        self.assertTrue(checked, "expected CLAUDE.md to name at least one repo path")

    def test_skills_agents_and_commands_named_in_claude_md_exist(self) -> None:
        skills = project_skills()
        agents = project_agents()
        for span in backticked_spans(self.text):
            if not re.fullmatch(r"/?[a-z][a-z0-9]*(?:-[a-z0-9]+)*", span):
                continue
            if span.startswith("/"):
                name = span[1:]
                self.assertTrue(
                    name in skills or name in BUILTIN_SLASH_COMMANDS,
                    f"CLAUDE.md names unknown command {span}",
                )
            elif "-" in span:
                self.assertTrue(
                    span in skills or span in agents,
                    f"CLAUDE.md names unknown skill or agent {span}",
                )

    def test_owner_commands_are_not_model_invoked(self) -> None:
        skills = project_skills()
        for name in OWNER_ONLY_SKILLS:
            self.assertIn(name, skills, name)
            self.assertIs(skills[name].get("disable-model-invocation"), True, name)
            self.assertIn(f"`/{name}`", self.text, name)


class BannedTokenTest(unittest.TestCase):
    def test_retired_routing_and_codex_tokens_do_not_return(self) -> None:
        offenders = []
        for path in harness_text_files():
            data = path.read_bytes()
            if b"\x00" in data:
                continue
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                continue
            for label, pattern in BANNED_TOKENS.items():
                for match in pattern.finditer(text):
                    line = text.count("\n", 0, match.start()) + 1
                    offenders.append(f"{path.relative_to(ROOT).as_posix()}:{line} {label}")
        self.assertEqual(offenders, [])


class OnDemandContextTest(unittest.TestCase):
    def test_every_path_rule_is_scoped(self) -> None:
        rule_files = sorted(RULES.glob("*.md"))
        self.assertTrue(rule_files, "expected path-scoped rules under .claude/rules")
        for path in rule_files:
            frontmatter = read_frontmatter(path)
            self.assertIsNotNone(frontmatter, f"{path.name} has no frontmatter")
            paths = frontmatter.get("paths")
            if isinstance(paths, str):
                paths = [paths]
            self.assertIsInstance(paths, list, f"{path.name} must declare paths:")
            self.assertTrue(paths, f"{path.name} must declare at least one path")
            for item in paths:
                self.assertTrue(isinstance(item, str) and item.strip(), f"{path.name} has an empty path entry")

    def test_skill_frontmatter_names_match_directories(self) -> None:
        for name, frontmatter in project_skills().items():
            self.assertTrue(frontmatter.get("description"), f"{name} has no description")
            if "name" in frontmatter:
                self.assertEqual(frontmatter["name"], name)

    def test_agent_frontmatter_names_match_files(self) -> None:
        for name, frontmatter in project_agents().items():
            self.assertEqual(frontmatter.get("name"), name)
            self.assertTrue(frontmatter.get("description"), f"{name} has no description")

    def test_model_invoked_skill_descriptions_fit_the_listing_budget(self) -> None:
        sizes = {}
        for name, frontmatter in project_skills().items():
            if frontmatter.get("disable-model-invocation") is True:
                continue
            text = str(frontmatter.get("description", "")) + str(frontmatter.get("when_to_use", ""))
            sizes[name] = len(text)
        total = sum(sizes.values())
        self.assertLessEqual(
            total,
            MAX_MODEL_INVOKED_DESCRIPTION_CHARS,
            f"model-invoked skill descriptions total {total}: {sorted(sizes.items(), key=lambda item: -item[1])}",
        )

    def test_retired_charter_paths_stay_deleted(self) -> None:
        present = [relative for relative in RETIRED_PATHS if (ROOT / relative).exists()]
        self.assertEqual(present, [])


if __name__ == "__main__":
    unittest.main()
