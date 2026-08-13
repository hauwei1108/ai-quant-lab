import argparse
import base64
import importlib.util
import json
import pathlib
import tempfile
import unittest
from unittest import mock


ROOT = pathlib.Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location("ops_cli_paper", ROOT / "tools/ops/bin/ops.py")
OPS = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(OPS)


class PaperDecisionPublishTests(unittest.TestCase):
    def test_submit_builds_cash_envelope_in_memory_and_dispatches_once(self):
        args = argparse.Namespace(
            phase="premarket", action="cash", rationale="No eligible Paper strategy; remain cash.",
            strategy_id=None, strategy_version=None, side=None,
            at="2026-08-14T08:15:00+08:00", workflow="paper-decision.yml", ref="main",
        )
        completed = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(OPS.subprocess, "run", return_value=completed) as runner:
            result = OPS.command_paper_decision_submit(args)
        command = runner.call_args.args[0]
        encoded = command[command.index("-f") + 1].split("=", 1)[1]
        payload = json.loads(base64.b64decode(encoded))
        self.assertEqual(payload["cycle_id"], "agent-paper-20260814")
        self.assertEqual(payload["automation_id"], "ai-quant-lab-paper-premarket")
        self.assertEqual(payload["action"], "cash")
        self.assertNotIn("strategy", payload)
        self.assertEqual(result["transport"], "github_actions_oidc")

    def test_publish_uses_gh_workflow_and_never_aws_cli(self):
        with tempfile.TemporaryDirectory() as temporary:
            decision = pathlib.Path(temporary) / "decision.json"
            payload = {
                "agent_paper_decision_schema_version": 1,
                "cycle_id": "agent-paper-20260814",
                "trading_date": "2026-08-14",
                "phase": "premarket",
                "issued_at": "2026-08-14T08:14:00+08:00",
                "expires_at": "2026-08-14T08:30:00+08:00",
                "automation_id": "ai-quant-lab-paper-premarket",
                "action": "cash",
                "rationale": "No qualified strategy; remain cash.",
                "limits": {"maximum_contracts": 1, "maximum_planned_loss_twd": 4000},
                "simulation": True,
                "live_effect": "none",
            }
            decision.write_text(json.dumps(payload), encoding="utf-8")
            args = argparse.Namespace(decision=str(decision), workflow="paper-decision.yml", ref="main")
            completed = mock.Mock(returncode=0, stdout="", stderr="")

            with mock.patch.object(OPS.subprocess, "run", return_value=completed) as runner:
                result = OPS.command_paper_decision_publish(args)

            command = runner.call_args.args[0]
            self.assertEqual(command[:3], ["gh", "workflow", "run"])
            self.assertNotIn("aws", command)
            encoded = command[command.index("-f") + 1].split("=", 1)[1]
            self.assertEqual(json.loads(base64.b64decode(encoded)), payload)
            self.assertEqual(result["transport"], "github_actions_oidc")
            self.assertFalse(result["aws_sso_required"])
            self.assertFalse(result["live_effect"] != "none")

    def test_publish_rejects_live_or_non_simulation_envelope_before_dispatch(self):
        with tempfile.TemporaryDirectory() as temporary:
            decision = pathlib.Path(temporary) / "decision.json"
            decision.write_text(json.dumps({"agent_paper_decision_schema_version": 1, "simulation": False, "live_effect": "live"}), encoding="utf-8")
            args = argparse.Namespace(decision=str(decision), workflow="paper-decision.yml", ref="main")
            with mock.patch.object(OPS.subprocess, "run") as runner:
                with self.assertRaises(OPS.CliError):
                    OPS.command_paper_decision_publish(args)
            runner.assert_not_called()


if __name__ == "__main__":
    unittest.main()
