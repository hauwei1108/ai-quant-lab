"""tools/REGISTRY.yaml lists exactly the subcommands each CLI really parses.

The registry is the only CLI inventory the Agent may use. Each tool section
carries a `commands` list (nested groups written as `group a|b|c`) or an
`implemented_commands` list; this test introspects the real argparse parser
that each CLI's build_parser() returns, in a subprocess so CLI import side
effects never reach the test process, and fails when either side names a
subcommand the other does not. Reasons: the 2026-10-21 architecture review
(workspace/decisions/2026-10-21-architecture-review-remediation.md, B5).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
REGISTRY = REPO / "tools" / "REGISTRY.yaml"

INTROSPECT = r"""
import argparse, importlib.util, json, sys
spec = importlib.util.spec_from_file_location("aiql_registry_introspect", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
parser = module.build_parser()
names = []
def walk(parser, prefix):
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            seen = {}
            for name, sub in action.choices.items():
                if id(sub) in seen:
                    continue
                seen[id(sub)] = name
                names.append((prefix + " " + name).strip())
                walk(sub, (prefix + " " + name).strip())
walk(parser, "")
print(json.dumps(names))
"""

OPTION = re.compile(r"\s*\[[^\]]*\]")


def registry_tools() -> dict[str, dict]:
    document = yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))
    tools = document.get("tools", document)
    return {name: value for name, value in tools.items() if isinstance(value, dict) and (REPO / "tools" / name / "bin" / f"{name}.py").is_file()}


def declared_commands(section: dict) -> set[str]:
    entries = section.get("commands")
    if entries is None:
        entries = section.get("implemented_commands")
    if not isinstance(entries, list):
        return set()
    names: set[str] = set()
    for entry in entries:
        text = OPTION.sub("", str(entry)).strip()
        head, _, rest = text.partition(" ")
        if rest:
            names.add(head)
            for alternative in rest.split("|"):
                names.add(f"{head} {alternative.strip()}")
        else:
            names.add(head)
    return names


def parsed_commands(tool: str) -> set[str]:
    completed = subprocess.run(
        [sys.executable, "-I", "-B", "-c", INTROSPECT, str(REPO / "tools" / tool / "bin" / f"{tool}.py")],
        cwd=REPO, capture_output=True, text=True, timeout=120, check=True,
    )
    return set(json.loads(completed.stdout.strip().splitlines()[-1]))


class RegistryCoverageTest(unittest.TestCase):
    def test_every_cli_declares_its_commands(self) -> None:
        tools = registry_tools()
        self.assertGreaterEqual(len(tools), 9, sorted(tools))
        for tool, section in tools.items():
            with self.subTest(tool=tool):
                self.assertTrue(declared_commands(section), f"{tool} has no commands list in REGISTRY")

    def test_registry_matches_the_real_parser(self) -> None:
        for tool, section in registry_tools().items():
            with self.subTest(tool=tool):
                declared = declared_commands(section)
                parsed = parsed_commands(tool)
                self.assertEqual(sorted(parsed - declared), [], f"{tool}: parser has commands the REGISTRY does not list")
                self.assertEqual(sorted(declared - parsed), [], f"{tool}: REGISTRY lists commands the parser does not have")


if __name__ == "__main__":
    unittest.main()
