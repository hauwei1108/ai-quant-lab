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
        cls.workflow_path = ROOT / ".github/workflows/agent-paper-decisions.yml"
        cls.schedule_workflow_path = ROOT / ".github/workflows/agent-paper-decisions.yml"
        cls.template_path = ROOT / "deploy/aws/template.yaml"
        cls.ops_path = ROOT / "tools/ops/bin/ops.py"

    def test_github_oidc_transports_decision_without_aws_sso_or_long_lived_key(self):
        workflow = yaml.safe_load(self.workflow_path.read_text(encoding="utf-8"))
        source = self.workflow_path.read_text(encoding="utf-8")
        permissions = workflow["permissions"]
        self.assertEqual(permissions, {"contents": "read"})
        job = workflow["jobs"]["publish-paper-decision"]
        self.assertEqual(job["environment"], "paper")
        self.assertEqual(job["permissions"], {"contents": "read", "id-token": "write"})
        self.assertIn("AWS_PAPER_DECISION_ROLE_ARN", source)
        self.assertIn("s3api put-object", source)
        self.assertIn("--if-none-match '*'", source)
        self.assertNotIn("AWS_ACCESS_KEY_ID", source)
        self.assertNotIn("aws sso", source.lower())

    def test_oidc_roles_separate_operational_publication_from_qa_inputs(self):
        template = yaml.load(self.template_path.read_text(encoding="utf-8"), Loader=CloudFormationLoader)
        decision_role = template["Resources"]["GitHubPaperDecisionRole"]
        qa_role = template["Resources"]["GitHubPaperQARole"]
        decision_policies = str(decision_role["Properties"]["Policies"])
        qa_policies = str(qa_role["Properties"]["Policies"])
        for role in (decision_role, qa_role):
            trust = str(role["Properties"]["AssumeRolePolicyDocument"])
            self.assertIn("environment:paper", trust)
        self.assertIn("s3:PutObject", decision_policies)
        self.assertIn("paper-decisions/*", decision_policies)
        self.assertNotIn("paper-inputs/qa/*", decision_policies)
        self.assertIn("paper-inputs/*", decision_policies)
        self.assertIn("s3:PutObject", qa_policies)
        self.assertIn("paper-inputs/qa/*", qa_policies)
        self.assertNotIn("paper-decisions/*", qa_policies)
        for forbidden in ("ssm:SendCommand", "ec2:", "ecr:", "s3:DeleteObject"):
            self.assertNotIn(forbidden, decision_policies)
            self.assertNotIn(forbidden, qa_policies)

        workflow = self.workflow_path.read_text(encoding="utf-8")
        self.assertIn("vars.AWS_PAPER_QA_ROLE_ARN", workflow)
        self.assertIn("vars.AWS_PAPER_DECISION_ROLE_ARN", workflow)

    def test_cloud_schedule_runs_official_codex_with_separated_aws_jobs(self):
        source = self.schedule_workflow_path.read_text(encoding="utf-8")
        workflow = yaml.safe_load(source)
        jobs = workflow["jobs"]

        for cron in (
            "15 0 * * 1-5",
            "20 0 * * 1-5",
            "25 0 * * 1-5",
            "0 3 * * 1-5",
            "5 3 * * 1-5",
            "10 3 * * 1-5",
        ):
            self.assertIn(cron, source)
        self.assertIn('"25 0 * * 1-5") phase=premarket; attempt=2; earliest=0825; deadline=0835', source)
        self.assertIn('"10 3 * * 1-5") phase=intraday; attempt=2; earliest=1110; deadline=1120', source)
        self.assertIn("vars.AGENT_PAPER_SCHEDULE_ENABLED == 'true'", source)
        self.assertIn("openai/codex-action@", source)
        self.assertIn("secrets.OPENAI_API_KEY", source)
        self.assertIn("skills/run-investment-team/SKILL.md", source)
        self.assertIn("gpt-5.6-sol", source)
        self.assertIn("effort: high", source)
        self.assertIn("agent-paper-premarket-1.2.0.md", source)
        self.assertNotIn("danger-full-access", source)

        codex_job = str(jobs["run-codex-decision"])
        self.assertIn(
            "actions/setup-go@924ae3a1cded613372ab5595356fb5720e22ba16",
            codex_job,
        )
        self.assertIn("go-version-file", codex_job)
        self.assertLess(codex_job.index("actions/setup-go@"), codex_job.index("openai/codex-action@"))

        self.assertIn("resolve-schedule", jobs)
        self.assertIn("run-codex-decision", jobs)
        self.assertIn("validate-agent-decision", jobs)
        self.assertIn("materialize-paper-inputs", jobs)
        self.assertIn("publish-paper-decision", jobs)
        self.assertNotIn("environment", jobs["run-codex-decision"])
        self.assertNotIn("id-token", str(jobs["run-codex-decision"].get("permissions", {})))
        self.assertIn("configure-aws-credentials", source)
        self.assertNotIn("configure-aws-credentials", str(jobs["run-codex-decision"]))
        self.assertIn("already_published", source)
        self.assertIn("--if-none-match", source)
        self.assertIn('group: agent-paper-decisions-${{ github.ref }}', source)

        premarket_prompt = (ROOT / "workspace/automation/prompts/agent-paper-premarket-1.2.0.md").read_text(encoding="utf-8")
        intraday_prompt = (ROOT / "workspace/automation/prompts/agent-paper-intraday-1.2.0.md").read_text(encoding="utf-8")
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
        for key in ("agent-paper-premarket", "agent-paper-intraday", "agent-paper-aws-runtime"):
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
        self.assertTrue(
            (ROOT / "workspace/decisions/2026-08-21-daily-agent-paper-operations.md").exists()
        )
        self.assertFalse(
            (ROOT / "workspace/decisions/2026-08-21-agent-paper-retry-after-missed-schedule.md").exists()
        )


if __name__ == "__main__":
    unittest.main()
