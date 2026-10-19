#!/usr/bin/env python3
"""Summarize a tracked Git diff for human release routing; never deploys."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/^~@{}-]*\Z")
RUNTIME = (
    "cmd/quant-cloud-runtime/", "cmd/quant-cloud-tool/", "cmd/quant-host-tool/",
    "internal/agentpaper/", "internal/agentpaperexecution/", "internal/paperday/",
    "internal/paperrisk/", "internal/paperbroker/", "internal/opsruntime/",
    "internal/runtime/", "internal/runtimehost/", "internal/runtimecycle/",
    "internal/runtimeintegration/", "internal/multidaypaper/", "internal/paperselection/",
    "internal/tradingcalendar/", "tools/market/", "tools/strategy/", "tools/ops/",
    "strategies/", "deploy/host-broker/",
)
HOST = (
    "deploy/host/aiql-host", "cmd/quant-paper-control/", "internal/papercontrol/",
    "deploy/host/aiql-paper-tools", "deploy/host/agent_paper_log_uploader.py",
    "deploy/host/paper_candidate.py",
    "deploy/host/aiql-watchdog", "deploy/host/install-control",
    "deploy/host/historical_market.py", "tools/ops/lib/paper_configuration.py",
    "deploy/aws/prepare-host-control.py", "deploy/host/aiql-daily-review.",
)
DASHBOARD = ("frontend/", "cmd/aiql-dashboard/", "internal/dashboard/",
             "deploy/host/aiql-dashboard")
SELECTOR = ("workspace/automation/selector/",)
DEVELOPMENT = ("tools/backtest/", "tools/research/", "tools/portfolio/",
               "workspace/research/", "workspace/backtests/")


def classify(path: str) -> set[str]:
    """Return routing hints, not a permission or an exhaustive dependency graph."""
    if path == "scripts/release-scope.py":
        return {"documentation_or_test"}
    if path.startswith(".github/workflows/"):
        return {"control_plane_review"}
    if path.startswith(("internal/paperday/", "internal/papercontract/", "internal/opsruntime/")) and not path.endswith("_test.go"):
        return {"host_control_bundle", "runtime_image", "dashboard_image", "shared_dependency_review"}
    if path.startswith(HOST):
        return {"host_control_bundle"}
    if path == "deploy/aws/template.yaml" or path.startswith("deploy/aws/"):
        return {"infrastructure_review"}
    if path in {"go.mod", "go.sum", "deploy/container/Dockerfile"}:
        return {"runtime_image", "dashboard_image", "shared_dependency_review"}
    if path in {"deploy/container/entrypoint.sh", "tools/research-requirements.txt"}:
        return {"runtime_image"}
    if path.startswith(SELECTOR):
        return {"selector_update"}
    if path.startswith(DASHBOARD):
        return {"dashboard_image"}
    if path.endswith((".md", ".txt")) and not path.startswith("workspace/automation/prompts/"):
        if path.startswith(("rules/", "workspace/decisions/", "workspace/context/")):
            return {"binding_review"}
        return {"documentation_or_test"}
    if path.startswith(("tests/", ".agents/")) or path.endswith("_test.go"):
        return {"documentation_or_test"}
    if path.startswith(DEVELOPMENT):
        return {"development_only"}
    if path.startswith(RUNTIME):
        return {"runtime_image"}
    if path.startswith(("rules/", "workspace/context/", "workspace/releases/",
                        "workspace/automation/definitions/", "workspace/automation/prompts/",
                        "workspace/automation/schemas/")):
        return {"binding_review"}
    if path.startswith("docs/") or path in {"README.md", "CONTEXT.md"}:
        return {"documentation_or_test"}
    return {"manual_scope_review"}


def summarize(paths: list[str]) -> dict[str, object]:
    grouped: dict[str, list[str]] = {}
    for path in sorted(set(paths)):
        for hint in classify(path):
            grouped.setdefault(hint, []).append(path)
    return {
        "kind": "advisory_release_scope",
        "tracked_paths": sorted(set(paths)),
        "routing_hints": dict(sorted(grouped.items())),
        "needs_scope_review": bool(set(grouped) & {
            "manual_scope_review", "binding_review", "shared_dependency_review",
            "infrastructure_review", "control_plane_review"}),
        "authorizes_build_or_deployment": False,
    }


def changed_paths(base: str, head: str | None, root: Path = ROOT) -> list[str]:
    for ref in (base, head):
        if ref is not None and (not REF.fullmatch(ref) or ref.startswith("-")):
            raise ValueError("Git ref must be an ordinary commit or branch name")
    command = ["git", "diff", "--no-ext-diff", "--name-only", "-z", base]
    if head is not None:
        command.append(head)
    command.append("--")
    result = subprocess.run(command, cwd=root, capture_output=True, check=False)
    if result.returncode:
        raise ValueError("Git diff could not resolve the requested base or head")
    return [raw.decode("utf-8") for raw in result.stdout.split(b"\0") if raw]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="Git ref before the change")
    parser.add_argument("--head", help="Optional committed target; omitted means current tracked worktree")
    args = parser.parse_args()
    try:
        result = summarize(changed_paths(args.base, args.head))
    except (ValueError, UnicodeDecodeError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
