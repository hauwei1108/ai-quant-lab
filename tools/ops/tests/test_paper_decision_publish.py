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
    def test_submit_can_write_validated_envelope_without_dispatching(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = pathlib.Path(temporary) / "paper-decision.json"
            args = argparse.Namespace(
                phase="premarket", action="cash",
                rationale="Cloud runner lacks a complete verified signal; remain cash.",
                strategy_id=None, strategy_version=None, side=None,
                signal_artifact=None,
                at="2026-08-21T08:15:00+08:00",
                workflow="paper-decision.yml", ref="main", output=str(output),
            )
            with mock.patch.object(OPS, "_dispatch_github_workflow") as dispatcher:
                result = OPS.command_paper_decision_submit(args)

            dispatcher.assert_not_called()
            payload = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(payload["phase"], "premarket")
            self.assertEqual(payload["action"], "cash")
            self.assertEqual(result["transport"], "local_validated_file")
            self.assertEqual(result["decision"], str(output.resolve()))
            self.assertFalse(result["risk_approval"])
            self.assertEqual(result["live_effect"], "none")

    def test_submit_builds_cash_envelope_in_memory_and_dispatches_once(self):
        args = argparse.Namespace(
            phase="premarket", action="cash", rationale="No eligible Paper strategy; remain cash.",
            strategy_id=None, strategy_version=None, side=None,
            signal_artifact=None,
            at="2026-08-14T08:15:00+08:00", workflow="paper-decision.yml", ref="main", output=None,
        )
        with mock.patch.object(OPS, "_dispatch_github_workflow") as dispatcher:
            result = OPS.command_paper_decision_submit(args)
        encoded = dispatcher.call_args.args[0]
        payload = json.loads(base64.b64decode(encoded))
        self.assertEqual(payload["cycle_id"], "agent-paper-20260814")
        self.assertEqual(payload["automation_id"], "ai-quant-lab-paper-premarket")
        self.assertEqual(payload["action"], "cash")
        self.assertNotIn("strategy", payload)
        self.assertEqual(result["transport"], "github_actions_oidc")

    def test_submit_binds_formal_paper_signal_and_frozen_risk_fields(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = pathlib.Path(temporary)
            strategy_id = "tmf-foreign-options-agreement-only"
            version = "0.1.0"
            definition = root / "strategies/library" / strategy_id / f"{version}.yaml"
            state = root / "strategies/state" / strategy_id / f"{version}.json"
            signal = root / "workspace/signals/2026-08-14/sig-paper-test.json"
            definition.parent.mkdir(parents=True)
            state.parent.mkdir(parents=True)
            signal.parent.mkdir(parents=True)
            definition.write_text(
                f"strategy_id: {strategy_id}\nversion: {version}\n", encoding="utf-8"
            )
            state.write_text(
                json.dumps(
                    {
                        "strategy_id": strategy_id,
                        "version": version,
                        "stage": "experimental_paper",
                    }
                ),
                encoding="utf-8",
            )
            signal.write_text(
                json.dumps(
                    {
                        "schema_version": "1",
                        "signal_id": "sig-paper-test",
                        "strategy_id": strategy_id,
                        "strategy_version": version,
                        "strategy_stage": "experimental_paper",
                        "purpose": "paper",
                        "as_of": "2026-08-14",
                        "data_product": "TMF",
                        "raw_signal": "short",
                        "effective_signal": "short",
                        "portfolio_eligible": True,
                        "portfolio_decision": False,
                        "risk_approved": False,
                        "execution_authorized": False,
                        "signal_detail": {
                            "opening_gap_guard": {
                                "execution_date": "2026-08-14",
                                "contract": "202608",
                                "prior_close": 45000,
                                "maximum_directional_gap_return": 0.02,
                            },
                            "protective_stop_distance_points": 500.0,
                        },
                    }
                ),
                encoding="utf-8",
            )
            args = argparse.Namespace(
                phase="premarket",
                action="enter",
                rationale="Frozen foreign positioning signal remains eligible.",
                strategy_id=strategy_id,
                strategy_version=version,
                side="Sell",
                signal_artifact=str(signal),
                at="2026-08-14T08:15:00+08:00",
                workflow="paper-decision.yml",
                ref="main", output=None,
            )
            with mock.patch.object(OPS, "ROOT", root), mock.patch.object(
                OPS, "_dispatch_github_workflow"
            ) as dispatcher:
                OPS.command_paper_decision_submit(args)

            payload = json.loads(base64.b64decode(dispatcher.call_args.args[0]))
            self.assertEqual(payload["strategy"]["strategy_id"], strategy_id)
            self.assertEqual(payload["signal"]["artifact_sha256"], OPS.digest(signal))
            self.assertEqual(payload["signal"]["opening_gap_guard"]["contract"], "202608")
            self.assertEqual(payload["signal"]["strategy_stop_distance_points"], 500.0)
            self.assertEqual(payload["signal"]["protective_stop_distance_points"], 392.0)
            self.assertEqual(payload["side"], "Sell")

    def test_publish_uses_fixed_github_workflow_and_never_aws_cli(self):
        with tempfile.TemporaryDirectory() as temporary:
            decision = pathlib.Path(temporary) / "decision.json"
            payload = {
                "agent_paper_decision_schema_version": 2,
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
            with mock.patch.object(OPS, "_dispatch_github_workflow") as dispatcher:
                result = OPS.command_paper_decision_publish(args)

            encoded = dispatcher.call_args.args[0]
            self.assertEqual(json.loads(base64.b64decode(encoded)), payload)
            self.assertEqual(result["transport"], "github_actions_oidc")
            self.assertFalse(result["aws_sso_required"])
            self.assertFalse(result["live_effect"] != "none")

    def test_publish_rejects_live_or_non_simulation_envelope_before_dispatch(self):
        with tempfile.TemporaryDirectory() as temporary:
            decision = pathlib.Path(temporary) / "decision.json"
            decision.write_text(json.dumps({"agent_paper_decision_schema_version": 2, "simulation": False, "live_effect": "live"}), encoding="utf-8")
            args = argparse.Namespace(decision=str(decision), workflow="paper-decision.yml", ref="main")
            with mock.patch.object(OPS.subprocess, "run") as runner:
                with self.assertRaises(OPS.CliError):
                    OPS.command_paper_decision_publish(args)
            runner.assert_not_called()

    def test_dispatch_uses_existing_git_credential_without_exposing_it(self):
        credential = mock.Mock(returncode=0, stdout="protocol=https\nhost=github.com\npassword=secret-token\n", stderr="")
        response = mock.MagicMock()
        response.__enter__.return_value.status = 204
        with mock.patch.dict(OPS.os.environ, {}, clear=True), mock.patch.object(
            OPS.subprocess, "run", return_value=credential
        ) as runner, mock.patch.object(OPS.urllib.request, "urlopen", return_value=response) as opener:
            OPS._dispatch_github_workflow("ZW52ZWxvcGU=", "main")
        self.assertEqual(runner.call_args.args[0], ["git", "credential", "fill"])
        request = opener.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.github.com/repos/hauwei1108/ai-quant-lab/actions/workflows/paper-decision.yml/dispatches")
        self.assertNotIn("secret-token", request.data.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
