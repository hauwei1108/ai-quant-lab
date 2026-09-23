import pathlib
import hashlib
import importlib
import unittest

import yaml


ROOT = pathlib.Path(__file__).resolve().parents[2]


class CloudFormationLoader(yaml.SafeLoader):
    pass


def _construct_intrinsic(loader, _suffix, node):
    if isinstance(node, yaml.ScalarNode):
        return loader.construct_scalar(node)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node)
    return loader.construct_mapping(node)


CloudFormationLoader.add_multi_constructor("!", _construct_intrinsic)


class AgentPaperHandoffContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template_path = ROOT / "deploy/aws/template.yaml"
        cls.runner_path = ROOT / "internal/paperday/worker.go"
        cls.ops_path = ROOT / "tools/ops/bin/ops.py"

    def test_aws_secret_is_scoped_to_the_isolated_decision_container(self):
        template = yaml.load(self.template_path.read_text(encoding="utf-8"), Loader=CloudFormationLoader)
        resources = template["Resources"]
        self.assertIn("OpenAIPaperDecisionSecret", resources)
        self.assertNotIn("GitHubPaperDecisionRole", resources)
        self.assertNotIn("GitHubPaperQARole", resources)
        installer = resources["AgentPaperHostAssociation"]["Properties"]["Parameters"]["commands"][0]
        script = installer + "\n" + (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        self.assertIn("aws secretsmanager get-secret-value", script)
        self.assertIn("codex-responses-api-proxy --port 8080", script)
        self.assertIn('--network "container:$proxy_name"', script)
        self.assertNotIn('--env "OPENAI_API_KEY=', script)
        self.assertIn("--cap-drop ALL", script)
        self.assertIn("--security-opt no-new-privileges:true", script)
        self.assertNotIn("/run/aiql-broker", script[script.index("run_decision_container() {"):script.index("create_agent_paper_decision() {")])

    def test_aws_schedule_runs_pinned_official_codex_with_one_retry_and_fallback(self):
        template = (
            self.template_path.read_text(encoding="utf-8")
            + "\n"
            + (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        )
        runner = self.runner_path.read_text(encoding="utf-8")
        dockerfile = (ROOT / "deploy/container/Dockerfile").read_text(encoding="utf-8")
        self.assertFalse((ROOT / ".github/workflows/agent-paper-decisions.yml").exists())
        self.assertIn("@openai/codex@${CODEX_VERSION}", dockerfile)
        self.assertIn("@openai/codex-responses-api-proxy@${CODEX_VERSION}", dockerfile)
        self.assertIn("ARG CODEX_VERSION=0.149.1", dockerfile)
        self.assertIn("HOME=/home/aiql", dockerfile)
        self.assertIn('exec.CommandContext(ctx, "codex"', runner)
        self.assertIn('"--model", model', runner)
        selector = __import__("json").loads((ROOT / "workspace/automation/selector/paper-selector-2.0.0.json").read_bytes())
        self.assertEqual(selector["model"], "gpt-5.6-sol")
        self.assertEqual(selector["version"], "2.0.0")
        self.assertIn("tmf-daily-2.1.0.yaml", selector["premarket_prompt"])
        self.assertNotIn("tmf-daily-1.0.0.yaml", selector["premarket_prompt"])
        self.assertIn("前一個已完成 TX 日盤", selector["premarket_prompt"])
        self.assertIn("自身凍結 Regime 硬條件", selector["premarket_prompt"])
        self.assertIn("model_reasoning_effort", runner)
        self.assertIn("[shell_environment_policy]", runner)
        self.assertIn(
            'set = { PATH = "/opt/venv/bin:/opt/aiql/bin:/usr/local/bin:/usr/bin:/bin" }',
            runner,
        )
        self.assertIn("OPENAI_API_KEY", runner)
        self.assertIn("validateCodexLastMessage", runner)
        self.assertIn("decision.Phase != phase", runner)
        self.assertIn("quant-cloud-runtime paper-day propose", template)
        self.assertIn("for attempt in 1 2", template)
        self.assertIn('run_decision_container "$phase" fallback', template)
        self.assertIn("quant-cloud-runtime paper-day plan", template)
        self.assertIn('--phase "$phase"', template)
        self.assertIn("--phase timer-specs", template)
        self.assertNotIn("OnCalendar=Mon..Fri *-*-* 08:15:00 Asia/Taipei", template)
        self.assertNotIn("OnCalendar=Mon..Fri *-*-* 11:00:00 Asia/Taipei", template)
        self.assertIn("After=docker.service network-online.target aiql-watchdog.service aiql-agent-paper-decision-premarket.service", template)
        for timer_unit in (
            "aiql-agent-paper-decision-premarket.service",
            "aiql-agent-paper-decision-intraday.service",
            "aiql-qualified-paper-trial-decision-premarket.service",
            "aiql-qualified-paper-trial-decision-intraday.service",
        ):
            self.assertIn(f"Persistent=true\nUnit={timer_unit}", template)

        premarket_prompt = (ROOT / "workspace/automation/prompts/agent-paper-premarket-1.3.0.md").read_text(encoding="utf-8")
        intraday_prompt = (ROOT / "workspace/automation/prompts/agent-paper-intraday-1.3.0.md").read_text(encoding="utf-8")
        self.assertIn("--action enter", premarket_prompt)
        self.assertIn("--action cash", premarket_prompt)
        self.assertIn("--action flatten", intraday_prompt)
        self.assertIn("--action hold", intraday_prompt)

    def test_registered_ops_only_writes_local_runner_output(self):
        source = self.ops_path.read_text(encoding="utf-8")
        self.assertIn('commands.add_parser("paper-decision")', source)
        self.assertNotIn('add_parser("publish")', source)
        self.assertIn("paper_output_required", source)
        self.assertNotIn("api.github.com/repos/hauwei1108/ai-quant-lab/actions", source)
        self.assertNotIn('"aws", "s3"', source)
        self.assertNotIn("aws sso", source.lower())
        registry_source = (ROOT / "tools/REGISTRY.yaml").read_text(encoding="utf-8")
        attributes = (ROOT / ".gitattributes").read_text(encoding="utf-8")
        self.assertIn("paper-decision submit", registry_source)
        self.assertNotIn("paper-decision submit|publish", registry_source)
        self.assertNotIn(".github/workflows/paper-decision.yml", attributes)

    def test_old_one_time_diagnostic_control_plane_is_removed(self):
        self.assertFalse((ROOT / "workspace/automation/definitions/one-time-aws-diagnostic-paper.yaml").exists())
        self.assertFalse((ROOT / "workspace/decisions/2026-08-13-unattended-one-time-aws-diagnostic-paper-cycle.md").exists())
        for path in (
            ROOT / "deploy/aws/template.yaml",
            ROOT / "cmd/quant-cloud-runtime/main.go",
            ROOT / "tools/REGISTRY.yaml",
        ):
            source = path.read_text(encoding="utf-8")
            self.assertNotIn("one-time-aws-diagnostic-paper", source)
            self.assertNotIn("aiql-diagnostic-paper", source)

    def test_project_context_needed_by_cloud_is_versioned_in_repository(self):
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("Project 必要 Context", agents)
        self.assertIn("不得依賴本機 Codex Memory", agents)
        self.assertTrue((ROOT / ".agents/skills/manage-ai-quant-lab-schedules/SKILL.md").exists())
        self.assertTrue((ROOT / ".agents/skills/use-ai-quant-lab-github-connector/SKILL.md").exists())

    def test_agent_paper_registry_hashes_match_single_strategy_definitions(self):
        registry = yaml.safe_load((ROOT / "tools/REGISTRY.yaml").read_text(encoding="utf-8"))
        for key in ("agent-paper-premarket", "agent-paper-intraday", "agent-paper-day-plan"):
            entry = registry["automations"][key]
            definition = ROOT / entry["definition"]
            self.assertEqual(
                hashlib.sha256(definition.read_bytes()).hexdigest(),
                entry["definition_sha256"],
            )
            self.assertEqual(
                entry["contract"],
                "workspace/automation/contracts/tmf-foreign-positioning-agent-paper-daily-1.0.0.yaml",
            )
            self.assertEqual(
                entry["eligible_strategy"],
                "tmf-foreign-options-agreement-only@0.1.0",
            )
            self.assertEqual(entry["maximum_switches_per_day"], 0)

    def test_automation_validation_declares_only_importable_current_e2e_targets(self):
        registry = yaml.safe_load((ROOT / "tools/REGISTRY.yaml").read_text(encoding="utf-8"))
        validation = registry["tools"]["report"]["automation_validation"]
        e2e = validation["exact_active_contract_e2e"]
        targets = e2e["test_targets"]
        go_packages = e2e["go_packages"]
        workflow = (
            ROOT / "workflows/governance/automation-validation.md"
        ).read_text(encoding="utf-8")

        self.assertGreaterEqual(len(targets), 3)
        for target in targets:
            module_name, attribute_name = target.rsplit(".", 1)
            module = importlib.import_module(module_name)
            self.assertTrue(hasattr(module, attribute_name), target)
            self.assertIn(target, workflow)
        self.assertEqual(
            go_packages,
            [
                "./internal/agentpaper",
                "./internal/agentpaperexecution",
                "./internal/opsruntime",
                "./internal/paperrisk",
            ],
        )
        for package in go_packages:
            self.assertIn(package, workflow)
        self.assertIn("exact_active_contract_e2e.go_packages", workflow)
        self.assertNotIn("test_operational_cycle_e2e", workflow)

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
