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
        cls.workflow_path = ROOT / ".github/workflows/paper-decision.yml"
        cls.template_path = ROOT / "deploy/aws/template.yaml"
        cls.ops_path = ROOT / "tools/ops/bin/ops.py"

    def test_github_oidc_transports_decision_without_aws_sso_or_long_lived_key(self):
        workflow = yaml.safe_load(self.workflow_path.read_text(encoding="utf-8"))
        source = self.workflow_path.read_text(encoding="utf-8")
        permissions = workflow["permissions"]
        self.assertEqual(permissions["contents"], "read")
        self.assertEqual(permissions["id-token"], "write")
        job = workflow["jobs"]["publish-paper-decision"]
        self.assertEqual(job["environment"], "paper")
        self.assertIn("AWS_PAPER_DECISION_ROLE_ARN", source)
        self.assertIn("s3api put-object", source)
        self.assertIn("--if-none-match '*'", source)
        self.assertNotIn("AWS_ACCESS_KEY_ID", source)
        self.assertNotIn("aws sso", source.lower())

    def test_oidc_role_can_only_put_daily_decision_objects(self):
        template = yaml.load(self.template_path.read_text(encoding="utf-8"), Loader=CloudFormationLoader)
        role = template["Resources"]["GitHubPaperDecisionRole"]
        trust = str(role["Properties"]["AssumeRolePolicyDocument"])
        policies = str(role["Properties"]["Policies"])
        self.assertIn("environment:paper", trust)
        self.assertIn("s3:PutObject", policies)
        self.assertIn("paper-decisions/*", policies)
        for forbidden in ("ssm:SendCommand", "ec2:", "ecr:", "s3:GetObject", "s3:DeleteObject"):
            self.assertNotIn(forbidden, policies)

    def test_registered_ops_publish_path_uses_github_not_aws_cli(self):
        source = self.ops_path.read_text(encoding="utf-8")
        self.assertIn('commands.add_parser("paper-decision")', source)
        self.assertIn("api.github.com/repos/hauwei1108/ai-quant-lab/actions/workflows/paper-decision.yml/dispatches", source)
        self.assertIn('["git", "credential", "fill"]', source)
        self.assertNotIn('"gh", "workflow", "run"', source)
        self.assertNotIn('"aws", "s3"', source)
        self.assertNotIn("aws sso", source.lower())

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
        for key in ("agent-paper-premarket", "agent-paper-intraday", "agent-paper-aws-runtime"):
            entry = registry["automations"][key]
            definition = ROOT / entry["definition"]
            self.assertEqual(
                hashlib.sha256(definition.read_bytes()).hexdigest(),
                entry["definition_sha256"],
            )
            self.assertEqual(
                entry["contract"],
                "workspace/automation/contracts/tmf-foreign-positioning-agent-paper-canary-1.1.7.yaml",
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
        self.assertTrue(
            (ROOT / "workspace/decisions/2026-08-15-foreign-positioning-paper-canary-rollout.md").exists()
        )


if __name__ == "__main__":
    unittest.main()
