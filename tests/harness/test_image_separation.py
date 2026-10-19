"""The interactive harness stays out of the Runtime image.

The Runtime image and the tests that run inside its build must never read
CLAUDE.md, .claude/ or the retired Codex charter paths. Reasons:
workspace/decisions/2026-10-18-claude-code-harness.md.
"""

from __future__ import annotations

import importlib.util
import pathlib
import re
import shlex
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[2]
DOCKERFILE = ROOT / "deploy" / "container" / "Dockerfile"
DOCKERIGNORE = ROOT / ".dockerignore"
RELEASE_SCOPE = ROOT / "scripts" / "release-scope.py"

HARNESS_ONLY_ROOTS = frozenset({"AGENTS.md", "CLAUDE.md", "skills", "agents", "workflows", ".claude", ".agents"})
HARNESS_PATH_IN_SOURCE = re.compile(
    r"\.claude/|CLAUDE\.md|AGENTS\.md|[\"'](?:\./)?(?:skills|agents|workflows)/"
)


def dockerfile_instructions() -> list[str]:
    """Return Dockerfile instructions with line continuations joined."""
    instructions: list[str] = []
    current = ""
    for raw in DOCKERFILE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not current and (not line or line.startswith("#")):
            continue
        if line.endswith("\\"):
            current += line[:-1] + " "
            continue
        instructions.append(current + line)
        current = ""
    if current:
        instructions.append(current)
    return instructions


def first_component(source: str) -> str:
    source = source.strip()
    while source.startswith("./"):
        source = source[2:]
    return source.strip("/").split("/", 1)[0]


def copy_sources() -> list[str]:
    sources: list[str] = []
    for instruction in dockerfile_instructions():
        words = instruction.split()
        keyword = words[0].upper() if words else ""
        if keyword in ("COPY", "ADD"):
            arguments = [word for word in words[1:] if not word.startswith("--")]
            sources.extend(arguments[:-1])
        if keyword == "RUN":
            sources.extend(re.findall(r"--mount=[^\s]*?source=([^,\s]+)", instruction))
    return sources


def python_modules_run_in_build() -> list[pathlib.Path]:
    """Resolve the Python test files the image build executes after COPY . ."""
    files: set[pathlib.Path] = set()
    for instruction in dockerfile_instructions():
        if not instruction.upper().startswith("RUN"):
            continue
        for script in re.findall(r"\bpython3?\s+(?:-\S+\s+)*((?:tests|tools)/\S+\.py)\b", instruction):
            files.add(ROOT / script)
        for group in re.findall(r"-m\s+unittest\s+([^&;|]+)", instruction):
            for name in shlex.split(group):
                if name.startswith("-"):
                    continue
                parts = name.split(".")
                for size in range(len(parts), 0, -1):
                    candidate = ROOT.joinpath(*parts[:size]).with_suffix(".py")
                    if candidate.is_file():
                        files.add(candidate)
                        break
    return sorted(files)


def go_packages_tested_in_build() -> list[pathlib.Path]:
    packages: set[pathlib.Path] = set()
    for instruction in dockerfile_instructions():
        if not instruction.upper().startswith("RUN"):
            continue
        for group in re.findall(r"\bgo\s+test\s+([^&;|]+)", instruction):
            for word in group.split():
                if word.startswith("./") and "$" not in word:
                    packages.add(ROOT / word[2:].rstrip("/"))
    return sorted(packages)


def load_release_scope():
    spec = importlib.util.spec_from_file_location("release_scope_under_test", RELEASE_SCOPE)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class ImageSeparationTest(unittest.TestCase):
    def test_dockerfile_never_copies_harness_or_retired_charter_paths(self) -> None:
        sources = copy_sources()
        self.assertTrue(sources, "expected COPY instructions in the Dockerfile")
        offenders = [source for source in sources if first_component(source) in HARNESS_ONLY_ROOTS]
        self.assertEqual(offenders, [])

    def test_dockerignore_excludes_the_claude_directory(self) -> None:
        entries = {
            line.strip().rstrip("/")
            for line in DOCKERIGNORE.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        }
        self.assertTrue(entries & {".claude", ".claude/**", "/.claude"}, ".dockerignore must exclude .claude")
        self.assertNotIn("!.claude", entries)

    def test_tests_run_inside_the_image_build_never_read_harness_paths(self) -> None:
        files = python_modules_run_in_build()
        self.assertIn(ROOT / "tests" / "cloud" / "test_agent_paper_operational_day.py", files)
        for path in files:
            text = path.read_text(encoding="utf-8")
            match = HARNESS_PATH_IN_SOURCE.search(text)
            self.assertIsNone(
                match,
                f"{path.relative_to(ROOT).as_posix()} runs in the image build but names {match.group(0) if match else ''}",
            )

    def test_go_packages_tested_inside_the_image_build_never_read_harness_paths(self) -> None:
        packages = go_packages_tested_in_build()
        self.assertIn(ROOT / "internal" / "paperday", packages)
        for package in packages:
            self.assertTrue(package.is_dir(), package)
            for path in sorted(package.glob("*.go")):
                match = HARNESS_PATH_IN_SOURCE.search(path.read_text(encoding="utf-8"))
                self.assertIsNone(
                    match,
                    f"{path.relative_to(ROOT).as_posix()} is tested in the image build but names {match.group(0) if match else ''}",
                )

    def test_release_scope_keeps_the_harness_as_documentation_or_test(self) -> None:
        text = RELEASE_SCOPE.read_text(encoding="utf-8")
        self.assertIn('".claude/"', text)
        self.assertNotIn(".agents/", text)
        release_scope = load_release_scope()
        for path in (
            "CLAUDE.md",
            ".claude/skills/paper-ops/SKILL.md",
            ".claude/agents/safety-reviewer.md",
            ".claude/rules/paper-runtime.md",
            ".claude/hooks/guard.py",
            ".claude/settings.json",
        ):
            self.assertEqual(release_scope.classify(path), {"documentation_or_test"}, path)


if __name__ == "__main__":
    unittest.main()
