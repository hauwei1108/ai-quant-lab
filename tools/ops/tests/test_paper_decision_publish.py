import argparse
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


class PaperDecisionOutputTests(unittest.TestCase):
    def test_submit_writes_local_envelope_and_has_no_transport(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = pathlib.Path(temporary) / "paper-decision.json"
            args = argparse.Namespace(
                phase="premarket", action="cash", rationale="Incomplete evidence; remain cash.",
                strategy_id=None, strategy_version=None, side=None, signal_artifact=None,
                input_snapshot=None, premarket_decision=None,
                at="2026-08-21T08:15:00+08:00", output=str(output),
            )
            result = OPS.command_paper_decision_submit(args)
            payload = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(payload["action"], "cash")
            self.assertEqual(result["transport"], "local_validated_file")
            self.assertNotIn("input_binding", payload)

    def test_submit_without_runner_output_fails_closed(self):
        args = argparse.Namespace(
            phase="premarket", action="cash", rationale="Remain cash.",
            strategy_id=None, strategy_version=None, side=None, signal_artifact=None,
            input_snapshot=None, premarket_decision=None,
            at="2026-08-21T08:15:00+08:00", output=None,
        )
        with self.assertRaises(OPS.CliError) as raised:
            OPS.command_paper_decision_submit(args)
        self.assertEqual(raised.exception.error_code, "paper_output_required")

    def test_submit_binds_formal_signal_and_input_snapshot(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = pathlib.Path(temporary)
            strategy_id, version = "tmf-foreign-options-agreement-only", "0.1.0"
            definition = root / "strategies/library" / strategy_id / f"{version}.yaml"
            state = root / "strategies/state" / strategy_id / f"{version}.json"
            signal = root / "workspace/signals/2026-08-21/sig-paper-test.json"
            snapshot = root / ".paper-inputs/input.json"
            output = root / ".codex-output/paper-decision.json"
            for path in (definition, state, signal, snapshot, output):
                path.parent.mkdir(parents=True, exist_ok=True)
            definition.write_text(f"strategy_id: {strategy_id}\nversion: {version}\n", encoding="utf-8")
            state.write_text(json.dumps({"strategy_id": strategy_id, "version": version, "stage": "experimental_paper"}), encoding="utf-8")
            signal.write_text(json.dumps({
                "schema_version": "1", "signal_id": "sig-paper-test", "strategy_id": strategy_id,
                "strategy_version": version, "strategy_stage": "experimental_paper", "purpose": "paper",
                "as_of": "2026-08-21", "data_product": "TMF", "raw_signal": "short", "effective_signal": "short",
                "portfolio_eligible": True, "portfolio_decision": False, "risk_approved": False, "execution_authorized": False,
                "signal_detail": {"opening_gap_guard": {"execution_date": "2026-08-21", "contract": "202608", "prior_close": 45000, "maximum_directional_gap_return": 0.02}, "protective_stop_distance_points": 500.0},
            }), encoding="utf-8")
            snapshot.write_text(json.dumps({
                "agent_paper_input_schema_version": 2, "trading_date": "2026-08-21", "phase": "premarket",
                "operational_release_id": "agent-paper-release-1", "task_context_sha256": "a" * 64,
                "simulation": True, "live_effect": "none",
            }), encoding="utf-8")
            args = argparse.Namespace(
                phase="premarket", action="enter", rationale="Frozen signal remains eligible.",
                strategy_id=strategy_id, strategy_version=version, side="Sell", signal_artifact=str(signal),
                input_snapshot=str(snapshot), premarket_decision=None,
                at="2026-08-21T08:15:00+08:00", output=str(output),
            )
            with mock.patch.object(OPS, "ROOT", root):
                OPS.command_paper_decision_submit(args)
            payload = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(payload["strategy"]["strategy_id"], strategy_id)
            self.assertEqual(payload["signal"]["protective_stop_distance_points"], 392.0)
            self.assertEqual(payload["input_binding"]["input_snapshot_sha256"], OPS.digest(snapshot))
            self.assertEqual(payload["side"], "Sell")

    def test_intraday_hold_inherits_exact_same_day_premarket_decision(self):
        self._assert_enter_and_hold("experimental_paper")

    def test_provisional_enter_and_hold_use_only_the_bound_trial_strategy(self):
        self._assert_enter_and_hold("provisional_paper")

    def _assert_enter_and_hold(self, stage):
        with tempfile.TemporaryDirectory() as temporary:
            root = pathlib.Path(temporary)
            strategy_id, version = "tmf-foreign-options-agreement-only", "0.1.0"
            definition = root / "strategies/library" / strategy_id / f"{version}.yaml"
            state = root / "strategies/state" / strategy_id / f"{version}.json"
            signal = root / "workspace/signals/2026-08-21/sig-paper-test.json"
            premarket_input = root / ".paper-inputs/premarket.json"
            premarket_output = root / ".codex-output/premarket.json"
            intraday_input = root / ".paper-inputs/intraday.json"
            intraday_output = root / ".codex-output/intraday.json"
            for path in (definition, state, signal, premarket_input, premarket_output, intraday_input, intraday_output):
                path.parent.mkdir(parents=True, exist_ok=True)
            definition.write_text(f"strategy_id: {strategy_id}\nversion: {version}\n", encoding="utf-8")
            state.write_text(json.dumps({"strategy_id": strategy_id, "version": version, "stage": stage}), encoding="utf-8")
            signal.write_text(json.dumps({
                "schema_version": "1", "signal_id": "sig-paper-test", "strategy_id": strategy_id,
                "strategy_version": version, "strategy_stage": stage, "purpose": "paper",
                "as_of": "2026-08-21", "data_product": "TMF", "raw_signal": "short", "effective_signal": "short",
                "portfolio_eligible": True, "portfolio_decision": False, "risk_approved": False, "execution_authorized": False,
                "signal_detail": {"opening_gap_guard": {"execution_date": "2026-08-21", "contract": "202608", "prior_close": 45000, "maximum_directional_gap_return": 0.02}, "protective_stop_distance_points": 500.0},
            }), encoding="utf-8")
            base_input = {
                "agent_paper_input_schema_version": 2, "trading_date": "2026-08-21",
                "operational_release_id": "agent-paper-release-1", "task_context_sha256": "a" * 64,
                "simulation": True, "live_effect": "none",
            }
            trial_path = None
            if stage == "provisional_paper":
                trial_path = root / ".paper-inputs/trial-context.json"
                trial_path.write_text(json.dumps({
                    "trial_context_schema_version":1,"context_id":"qualified-single-day-paper-trial",
                    "version":"1.0.0","status":"active","mode":"paper","product":"TMF",
                    "execution_session":"day","trial_date":"2026-08-21","maximum_total_contracts":1,
                    "maximum_planned_loss_twd":3960,"eligible_strategy_id":strategy_id,
                    "eligible_strategy_version":version,"eligible_strategy_stage":stage,
                }), encoding="utf-8")
                base_input["task_context_sha256"] = OPS.digest(trial_path)
            premarket_input.write_text(json.dumps({**base_input, "phase": "premarket"}), encoding="utf-8")
            premarket_args = argparse.Namespace(
                phase="premarket", action="enter", rationale="Frozen signal remains eligible.",
                strategy_id=strategy_id, strategy_version=version, side="Sell", signal_artifact=str(signal),
                input_snapshot=str(premarket_input), premarket_decision=None, task_context=str(trial_path) if trial_path else None,
                at="2026-08-21T08:15:00+08:00", output=str(premarket_output),
            )
            with mock.patch.object(OPS, "ROOT", root):
                OPS.command_paper_decision_submit(premarket_args)
            premarket_sha = OPS.digest(premarket_output)
            intraday_input.write_text(json.dumps({
                **base_input, "phase": "intraday", "premarket_decision_sha256": premarket_sha,
            }), encoding="utf-8")
            intraday_args = argparse.Namespace(
                phase="intraday", action="hold", rationale="Position remains within the frozen plan.",
                strategy_id=None, strategy_version=None, side=None, signal_artifact=None,
                input_snapshot=str(intraday_input), premarket_decision=str(premarket_output), task_context=str(trial_path) if trial_path else None,
                at="2026-08-21T11:00:00+08:00", output=str(intraday_output),
            )
            with mock.patch.object(OPS, "ROOT", root):
                OPS.command_paper_decision_submit(intraday_args)
            held = json.loads(intraday_output.read_text(encoding="utf-8"))
            entered = json.loads(premarket_output.read_text(encoding="utf-8"))
            self.assertEqual(held["action"], "hold")
            self.assertEqual(held["strategy"], entered["strategy"])
            self.assertEqual(held["signal"], entered["signal"])
            self.assertEqual(held["side"], entered["side"])
            self.assertEqual(held["strategy"]["stage"], stage)
            self.assertEqual(held["limits"]["maximum_planned_loss_twd"],3960 if trial_path else 4000)

    def test_intraday_hold_without_premarket_decision_fails_closed(self):
        args = argparse.Namespace(
            phase="intraday", action="hold", rationale="Hold.", strategy_id=None,
            strategy_version=None, side=None, signal_artifact=None, input_snapshot=None,
            premarket_decision=None, at="2026-08-21T11:00:00+08:00", output="unused.json",
        )
        with self.assertRaises(OPS.CliError) as raised:
            OPS.command_paper_decision_submit(args)
        self.assertEqual(raised.exception.error_code, "paper_premarket_decision_required")


if __name__ == "__main__":
    unittest.main()
