from __future__ import annotations

import pathlib
import unittest

import yaml


ROOT = pathlib.Path(__file__).resolve().parents[2]


class CloudFormationLoader(yaml.SafeLoader):
    pass


def _construct_intrinsic(loader: CloudFormationLoader, _suffix: str, node: yaml.Node):
    if isinstance(node, yaml.ScalarNode):
        return loader.construct_scalar(node)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node)
    return loader.construct_mapping(node)


CloudFormationLoader.add_multi_constructor("!", _construct_intrinsic)


class InfrastructureChangeContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.template_path = ROOT / "deploy/aws/infrastructure-change-template.yaml"
        cls.workflow_path = ROOT / ".github/workflows/infrastructure-change.yml"
        cls.template_text = cls.template_path.read_text(encoding="utf-8")
        cls.template = yaml.load(cls.template_text, Loader=CloudFormationLoader)
        cls.resources = cls.template["Resources"]
        cls.workflow_text = cls.workflow_path.read_text(encoding="utf-8")
        cls.workflow = yaml.safe_load(cls.workflow_text)
        cls.decision_path = ROOT / "workspace/decisions/2026-08-16-automatic-safe-infrastructure-change.md"
        cls.operations_doc = (ROOT / "docs/operations/aws-cloud-runtime.md").read_text(encoding="utf-8")

    def test_control_stack_contains_only_plan_and_apply_roles(self) -> None:
        self.assertSetEqual(
            set(self.resources),
            {"GitHubInfrastructurePlanRole", "GitHubInfrastructureApplyRole"},
        )
        self.assertSetEqual(
            set(self.template["Outputs"]),
            {"InfrastructurePlanRoleArn", "InfrastructureApplyRoleArn"},
        )

    def test_plan_and_apply_roles_are_separate_and_oidc_bounded(self) -> None:
        plan_role = self.resources["GitHubInfrastructurePlanRole"]
        apply_role = self.resources["GitHubInfrastructureApplyRole"]
        plan_trust = str(plan_role["Properties"]["AssumeRolePolicyDocument"])
        apply_trust = str(apply_role["Properties"]["AssumeRolePolicyDocument"])
        self.assertIn("environment:infrastructure-plan", plan_trust)
        self.assertNotIn("environment:infrastructure-release", plan_trust)
        self.assertIn("environment:infrastructure-release", apply_trust)
        self.assertNotIn("environment:infrastructure-plan", apply_trust)
        for trust in (plan_trust, apply_trust):
            self.assertIn("token.actions.githubusercontent.com:aud", trust)
            self.assertIn("GitHubOwnerId", trust)
            self.assertIn("GitHubRepositoryId", trust)

        plan_policy = str(plan_role["Properties"]["Policies"])
        apply_policy = str(apply_role["Properties"]["Policies"])
        self.assertIn("cloudformation:CreateChangeSet", plan_policy)
        self.assertNotIn("cloudformation:ExecuteChangeSet", plan_policy)
        self.assertIn("cloudformation:ExecuteChangeSet", apply_policy)
        self.assertIn("cloudformation:CreateChangeSet", apply_policy)
        self.assertIn("cloudformation:RoleArn", plan_policy)
        self.assertIn("cloudformation:RoleArn", apply_policy)
        self.assertNotIn("iam:PassRole", apply_policy)
        for policy in (plan_policy, apply_policy):
            self.assertNotIn("cloudformation:CreateStack", policy)
            self.assertNotIn("cloudformation:UpdateStack", policy)
            self.assertNotIn("cloudformation:DeleteStack", policy)
            self.assertNotIn("AWS_ACCESS_KEY_ID", policy)
            self.assertNotIn("AWS_SECRET_ACCESS_KEY", policy)

    def test_apply_role_is_cloudformation_only_and_denies_sensitive_or_destructive_calls(self) -> None:
        statements = self.resources["GitHubInfrastructureApplyRole"]["Properties"]["Policies"][0]["PolicyDocument"]["Statement"]
        allow_actions = {
            action
            for statement in statements
            if statement["Effect"] == "Allow"
            for action in (statement["Action"] if isinstance(statement["Action"], list) else [statement["Action"]])
        }
        deny_actions = {
            action
            for statement in statements
            if statement["Effect"] == "Deny"
            for action in (statement["Action"] if isinstance(statement["Action"], list) else [statement["Action"]])
        }
        for allowed_prefix in ("cloudwatch:*", "ec2:*", "ecr:*", "logs:*", "s3:*", "sns:*"):
            self.assertIn(allowed_prefix, allow_actions)
        self.assertNotIn("*", allow_actions)
        for denied_prefix in ("iam:*", "kms:*", "secretsmanager:*", "ssm:*"):
            self.assertIn(denied_prefix, deny_actions)
        for destructive_action in (
            "cloudwatch:DeleteAlarms",
            "ec2:DeleteVolume",
            "ec2:StopInstances",
            "ec2:TerminateInstances",
            "ecr:DeleteRepository",
            "logs:DeleteLogGroup",
            "s3:DeleteBucket",
            "s3:DeleteObject",
            "sns:DeleteTopic",
        ):
            self.assertIn(destructive_action, deny_actions)
        ordinary_statement = next(
            statement for statement in statements if statement["Sid"] == "ChangeSupportedOrdinaryInfrastructure"
        )
        self.assertIn("aws:CalledVia", str(ordinary_statement["Condition"]))
        self.assertIn("cloudformation.amazonaws.com", str(ordinary_statement["Condition"]))

    def test_workflow_auto_applies_safe_main_template_pushes_only(self) -> None:
        self.assertIn("\n  push:\n", self.workflow_text)
        self.assertIn("branches:\n      - main", self.workflow_text)
        self.assertIn("paths:\n      - deploy/aws/template.yaml", self.workflow_text)
        self.assertIn("workflow_dispatch:", self.workflow_text)
        self.assertIn('test "$GITHUB_REF" = "refs/heads/main"', self.workflow_text)
        self.assertIn("environment: infrastructure-plan", self.workflow_text)
        self.assertIn("environment: infrastructure-release", self.workflow_text)
        self.assertIn("github.event_name == 'push'", self.workflow_text)
        self.assertIn("needs.plan.outputs.auto_apply == 'true'", self.workflow_text)
        self.assertIn("id-token: write", self.workflow_text)
        self.assertNotIn("inputs.mode", self.workflow_text)
        self.assertNotIn("aws login", self.workflow_text.lower())
        self.assertEqual(self.workflow_text.count("current_stack_role_arn"), 4)
        self.assertEqual(self.workflow_text.count('test "$current_stack_role_arn" = "None"'), 2)

    def test_workflow_classifies_twice_and_rejects_sensitive_or_destructive_changes(self) -> None:
        self.assertEqual(self.workflow_text.count("classify_infrastructure_change.py"), 2)
        self.assertIn("manual_approval_required", self.workflow_text)
        self.assertIn("destructive or sensitive", self.workflow_text)
        self.assertIn("does not match the preview", self.workflow_text)
        self.assertIn("approved_plan_digest", self.workflow_text)
        self.assertIn("--include-property-values", self.workflow_text)

    def test_preview_and_apply_fail_closed_on_changed_resource_drift(self) -> None:
        plan_policy = str(self.resources["GitHubInfrastructurePlanRole"]["Properties"]["Policies"])
        apply_policy = str(self.resources["GitHubInfrastructureApplyRole"]["Properties"]["Policies"])
        for policy in (plan_policy, apply_policy):
            self.assertIn("cloudformation:DetectStackDrift", policy)
            self.assertIn("cloudformation:DetectStackResourceDrift", policy)
            self.assertIn("cloudformation:BatchDescribeTypeConfigurations", policy)
            self.assertIn("cloudformation:DescribeStackDriftDetectionStatus", policy)
        self.assertEqual(self.workflow_text.count("aws cloudformation detect-stack-drift"), 2)
        self.assertEqual(self.workflow_text.count('test "$stack_drift_status" = "IN_SYNC"'), 2)
        self.assertIn("modified_logical_ids", self.workflow_text)
        self.assertIn("drift detection did not complete", self.workflow_text)

    def test_plan_is_commit_bound_encrypted_and_cleans_temporary_artifacts(self) -> None:
        self.assertIn("deploy/aws/template.yaml", self.workflow_text)
        self.assertIn("$GITHUB_SHA", self.workflow_text)
        self.assertIn("$GITHUB_RUN_ID", self.workflow_text)
        self.assertIn("$GITHUB_RUN_ATTEMPT", self.workflow_text)
        self.assertIn("--sse AES256", self.workflow_text)
        self.assertIn("aws s3 rm", self.workflow_text)
        self.assertIn("aws cloudformation delete-change-set", self.workflow_text)
        self.assertIn("bounded-change-preview.json", self.workflow_text)
        self.assertIn("actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02", self.workflow_text)
        self.assertIn("retention-days: 7", self.workflow_text)
        self.assertIn("No updates are to be performed", self.workflow_text)

    def test_new_decision_replaces_manual_association_only_decision(self) -> None:
        self.assertTrue(self.decision_path.exists())
        decision_text = self.decision_path.read_text(encoding="utf-8")
        decision = yaml.safe_load(decision_text.split("---", 2)[1])
        self.assertEqual(decision["authority_effect"], "automatic_safe_infrastructure_change_only")
        self.assertEqual(decision["trigger"], "main_template_push")
        self.assertEqual(decision["sensitive_changes"], "manual_approval_required")
        self.assertEqual(decision["delete_or_replace"], "manual_approval_required")
        self.assertFalse(decision["risk_approval"])
        self.assertFalse(decision["execution_authorization"])
        self.assertFalse(decision["paper_expansion_permitted"])
        self.assertEqual(decision["live_effect"], "none")

    def test_documentation_describes_automatic_and_manual_boundaries(self) -> None:
        self.assertIn("main", self.operations_doc)
        self.assertIn("自動", self.operations_doc)
        self.assertIn("IAM", self.operations_doc)
        self.assertIn("刪除", self.operations_doc)
        self.assertIn("替換", self.operations_doc)


if __name__ == "__main__":
    unittest.main()
