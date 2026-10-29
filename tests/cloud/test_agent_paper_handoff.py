import pathlib
import importlib
import unittest

import yaml


ROOT = pathlib.Path(__file__).resolve().parents[2]


class AgentPaperHandoffContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runner_path = ROOT / "internal/paperday/worker.go"
        cls.ops_path = ROOT / "tools/ops/bin/ops.py"

    def test_decision_worker_has_no_model_key_proxy_or_network(self):
        worker = (ROOT / "internal/papercontrol/capability_model.go").read_text(encoding="utf-8")
        # The model worker and its OpenAI proxy are retired: the decision
        # container reads no key, starts no proxy and has no network.
        self.assertNotIn("OPENAI_API_KEY", worker)
        self.assertNotIn("proxy", worker)
        self.assertIn('run = append(run, "--network", "none")', worker)
        self.assertIn('"--cap-drop", "ALL", "--security-opt", "no-new-privileges:true"', worker)
        self.assertNotIn("/run/aiql-broker", worker)
        self.assertFalse((ROOT / "deploy/host/aiql-paper-tools").exists())

    def test_daily_roster_is_judged_by_the_runtime_and_codex_is_retired(self):
        template = (ROOT / "internal/papercontrol/capability_model.go").read_text(encoding="utf-8")
        runner = self.runner_path.read_text(encoding="utf-8")
        dockerfile = (ROOT / "deploy/container/Dockerfile").read_text(encoding="utf-8")
        decision = (ROOT / "internal/papercontrol/decision.go").read_text(encoding="utf-8")
        daily_worker = (ROOT / "internal/paperday/daily_worker.go").read_text(encoding="utf-8")
        regime = (ROOT / "rules/market-regime/tmf-daily-3.0.0.yaml").read_text(encoding="utf-8")
        self.assertFalse((ROOT / ".github/workflows/agent-paper-decisions.yml").exists())
        self.assertFalse((ROOT / "rules/market-regime/tmf-daily-2.1.0.yaml").exists())
        self.assertFalse((ROOT / "workspace/automation/schemas/daily-paper-proposal-1.0.0.json").exists())
        # The scheduled daily decision never starts a model: the Runtime judges
        # every frozen strategy against the deterministic v3 Regime.
        self.assertIn('proposal, mode, fallbackReason := "", "runtime", "chooser_unavailable"', decision)
        self.assertNotIn('runModel("codex"', decision)
        self.assertIn("ComputeStrategyIntents", daily_worker)
        self.assertIn("evaluator: deterministic_runtime", regime)
        self.assertIn("final_decider: Runtime", regime)
        self.assertNotIn("market_agent", regime)
        self.assertIn("proposals require the daily roster Context", runner)
        # Codex, its proxy, prompts and result schema are gone with the Trial.
        for source in (template, runner, dockerfile):
            self.assertNotIn("codex", source.lower())
        self.assertFalse((ROOT / "workspace/automation/prompts").exists())
        self.assertFalse((ROOT / "workspace/automation/schemas/agent-paper-codex-result-2.0.0.json").exists())
        self.assertIn('"quant-cloud-runtime", "paper-day", "propose"', template)
        self.assertIn('"--phase", phase, "--proposal-mode", mode', template)

    def test_registered_ops_only_writes_local_runner_output(self):
        source = self.ops_path.read_text(encoding="utf-8")
        self.assertNotIn('commands.add_parser("paper-decision")', source)
        self.assertNotIn('commands.add_parser("paper-trial")', source)
        self.assertNotIn('add_parser("publish")', source)
        self.assertNotIn("api.github.com/repos/hauwei1108/ai-quant-lab/actions", source)
        self.assertNotIn('"aws", "s3"', source)
        self.assertNotIn("aws sso", source.lower())
        registry_source = (ROOT / "tools/REGISTRY.yaml").read_text(encoding="utf-8")
        attributes = (ROOT / ".gitattributes").read_text(encoding="utf-8")
        self.assertNotIn("paper-decision", registry_source)
        self.assertNotIn("paper-trial", registry_source)
        self.assertNotIn(".github/workflows/paper-decision.yml", attributes)

    def test_old_one_time_diagnostic_control_plane_is_removed(self):
        self.assertFalse((ROOT / "workspace/automation/definitions/one-time-aws-diagnostic-paper.yaml").exists())
        self.assertFalse((ROOT / "workspace/decisions/2026-08-13-unattended-one-time-aws-diagnostic-paper-cycle.md").exists())
        for path in (
            ROOT / "cmd/quant-cloud-runtime/main.go",
            ROOT / "tools/REGISTRY.yaml",
        ):
            source = path.read_text(encoding="utf-8")
            self.assertNotIn("one-time-aws-diagnostic-paper", source)
            self.assertNotIn("aiql-diagnostic-paper", source)

    def test_automation_validation_declares_only_importable_current_e2e_targets(self):
        registry = yaml.safe_load((ROOT / "tools/REGISTRY.yaml").read_text(encoding="utf-8"))
        validation = registry["tools"]["report"]["automation_validation"]
        e2e = validation["exact_active_contract_e2e"]
        targets = e2e["test_targets"]
        go_packages = e2e["go_packages"]

        self.assertGreaterEqual(len(targets), 3)
        for target in targets:
            module_name, attribute_name = target.rsplit(".", 1)
            module = importlib.import_module(module_name)
            self.assertTrue(hasattr(module, attribute_name), target)
            self.assertNotIn("test_operational_cycle_e2e", target)
        self.assertEqual(
            go_packages,
            [
                "./internal/agentpaper",
                "./internal/agentpaperexecution",
                "./internal/opsruntime",
                "./internal/paperrisk",
            ],
        )

    def test_replaced_generic_paper_decision_is_not_a_second_current_truth(self):
        self.assertFalse(
            (ROOT / "workspace/decisions/2026-08-14-agent-directed-daily-paper.md").exists()
        )
        self.assertFalse(
            (ROOT / "workspace/decisions/2026-08-15-foreign-positioning-paper-canary-rollout.md").exists()
        )
        self.assertTrue((ROOT / "workspace/decisions/2026-08-24-aws-codex-agent-paper-schedule.md").exists())
        self.assertFalse((ROOT / "workspace/decisions/2026-08-16-agent-paper-timer-status-observability.md").exists())
        self.assertFalse((ROOT / "workspace/decisions/2026-08-21-daily-agent-paper-operations.md").exists())
        self.assertFalse(
            (ROOT / "workspace/decisions/2026-08-21-agent-paper-retry-after-missed-schedule.md").exists()
        )


if __name__ == "__main__":
    unittest.main()
