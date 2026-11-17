"""Release scope hints remain advisory and expose uncertain bindings."""

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
SPEC = spec_from_file_location("release_scope", ROOT / "scripts/release-scope.py")
MODULE = module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class ReleaseScopeTests(unittest.TestCase):
    def test_component_changes_select_the_existing_targets(self):
        cases = {
            "internal/agentpaperexecution/portfolio_runtime.go": "runtime_image",
            "internal/papercontrol/controller.go": "host_control_bundle",
            "cmd/quant-paper-control/main.go": "host_control_bundle",
            "deploy/host/paper_candidate.py": "host_control_bundle",
            "deploy/host/aiql-line-notify.timer": "host_control_bundle",
            # The bots run from the Runtime image; their market data service's unit
            # ships in the host control bundle and its launcher in the image.
            "tools/bot/lib/engine.py": "runtime_image",
            "strategies/bots/d1-opening-weakness.yaml": "runtime_image",
            "deploy/host-broker/market_service.py": "runtime_image",
            "deploy/host/aiql-bot-market.service": "host_control_bundle",
            # The bots' data job is part of the host control too: its program and its two units.
            "internal/papercontrol/bot_data.go": "host_control_bundle",
            "deploy/host/aiql-bot-data.service": "host_control_bundle",
            "deploy/host/aiql-bot-data.timer": "host_control_bundle",
            "frontend/src/page.tsx": "dashboard_image",
            "tools/backtest/lib/candidate.py": "development_only",
            ".github/workflows/cloud-operations.yml": "control_plane_review",
            "workspace/context/paper.yaml": "binding_review",
            "some-new-area/unknown.py": "manual_scope_review",
        }
        for path, expected in cases.items():
            with self.subTest(path=path):
                self.assertIn(expected, MODULE.classify(path))

    def test_mixed_scope_does_not_hide_unknown_or_grant_release_authority(self):
        result = MODULE.summarize([
            "docs/operations/paper-host.md",
            "internal/agentpaperexecution/portfolio_runtime.go",
            "unknown/new-contract.bin",
        ])
        self.assertEqual(result["routing_hints"]["runtime_image"],
                         ["internal/agentpaperexecution/portfolio_runtime.go"])
        self.assertIn("unknown/new-contract.bin", result["routing_hints"]["manual_scope_review"])
        self.assertTrue(result["needs_scope_review"])
        self.assertFalse(result["authorizes_build_or_deployment"])

    def test_actual_diff_ignores_untracked_runtime_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            def git(*args):
                return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)
            git("init", "-q")
            git("config", "user.name", "Release Scope Test")
            git("config", "user.email", "test@example.invalid")
            (root / "tracked.txt").write_text("before", encoding="utf-8")
            git("add", "tracked.txt")
            git("commit", "-qm", "baseline")
            (root / "tracked.txt").write_text("after", encoding="utf-8")
            (root / "workspace/backtests/runs").mkdir(parents=True)
            (root / "workspace/backtests/runs/bt-example.json").write_text("{}", encoding="utf-8")
            self.assertEqual(MODULE.changed_paths("HEAD", None, root), ["tracked.txt"])


if __name__ == "__main__":
    unittest.main()
