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
        cls.decision_text = (
            ROOT / "workspace/decisions/2026-08-16-bounded-github-oidc-infrastructure-change.md"
        ).read_text(encoding="utf-8")
        cls.decision = yaml.safe_load(cls.decision_text.split("---", 2)[1])
        cls.operations_doc = (ROOT / "docs/operations/aws-cloud-runtime.md").read_text(encoding="utf-8")

    def test_service_role_can_only_update_three_existing_associations(self) -> None:
        role = self.resources["AssociationChangeServiceRole"]
        self.assertEqual(role["Type"], "AWS::IAM::Role")
        self.assertIn("cloudformation.amazonaws.com", str(role["Properties"]["AssumeRolePolicyDocument"]))

        statements = role["Properties"]["Policies"][0]["PolicyDocument"]["Statement"]
        actions = {
            action
            for statement in statements
            for action in (
                statement["Action"]
                if isinstance(statement["Action"], list)
                else [statement["Action"]]
            )
        }
        self.assertSetEqual(
            actions,
            {
                "ssm:DescribeAssociation",
                "ssm:ListAssociations",
                "ssm:UpdateAssociation",
            },
        )
        policy_text = str(statements)
        for parameter in (
            "HostControlAssociationId",
            "ShioajiValidationAssociationId",
            "AgentPaperHostAssociationId",
        ):
            self.assertIn(parameter, policy_text)
        for forbidden_prefix in (
            "ec2:",
            "iam:",
            "secretsmanager:",
            "s3:",
            "cloudformation:",
            "ssm:Create",
            "ssm:Delete",
            "ssm:SendCommand",
        ):
            self.assertNotIn(forbidden_prefix, policy_text)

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
        self.assertIn("cloudformation:DeleteChangeSet", plan_policy)
        self.assertNotIn("cloudformation:ExecuteChangeSet", plan_policy)
        self.assertNotIn("iam:PassRole", plan_policy)
        self.assertIn("cloudformation:ExecuteChangeSet", apply_policy)
        self.assertIn("cloudformation:CreateChangeSet", apply_policy)
        self.assertIn("iam:PassRole", apply_policy)
        self.assertIn("s3:x-amz-server-side-encryption", plan_policy)
        self.assertIn("AES256", plan_policy)
        self.assertIn("cloudformation:RoleArn", plan_policy)
        self.assertIn("cloudformation:TemplateUrl", plan_policy)
        self.assertIn("cloudformation/infrastructure-change/*", plan_policy)
        for policy in (plan_policy, apply_policy):
            self.assertNotIn("cloudformation:CreateStack", policy)
            self.assertNotIn("cloudformation:UpdateStack", policy)
            self.assertNotIn("cloudformation:DeleteStack", policy)
            self.assertNotIn("AWS_ACCESS_KEY_ID", policy)
            self.assertNotIn("AWS_SECRET_ACCESS_KEY", policy)

    def test_workflow_is_manual_main_only_and_requires_release_environment(self) -> None:
        self.assertIn("workflow_dispatch:", self.workflow_text)
        self.assertNotIn("\n  push:", self.workflow_text)
        self.assertIn('test "$GITHUB_REF" = "refs/heads/main"', self.workflow_text)
        self.assertIn("environment: infrastructure-plan", self.workflow_text)
        self.assertIn("environment: infrastructure-release", self.workflow_text)
        self.assertIn("needs: plan", self.workflow_text)
        self.assertIn("inputs.mode == 'apply'", self.workflow_text)
        self.assertIn("id-token: write", self.workflow_text)
        self.assertNotIn("aws login", self.workflow_text.lower())
        self.assertNotIn("AWS_ACCESS_KEY_ID", self.workflow_text)
        self.assertNotIn("AWS_SECRET_ACCESS_KEY", self.workflow_text)

    def test_plan_fails_closed_on_any_change_outside_exact_association_allowlist(self) -> None:
        for logical_id in (
            "HostControlAssociation",
            "ShioajiValidationAssociation",
            "AgentPaperHostAssociation",
        ):
            self.assertIn(logical_id, self.workflow_text)
        self.assertIn('ResourceType == "AWS::SSM::Association"', self.workflow_text)
        self.assertIn('Action == "Modify"', self.workflow_text)
        self.assertIn('Replacement == "False"', self.workflow_text)
        self.assertIn("outside the association-only deployment boundary", self.workflow_text)
        for forbidden_command in (
            "aws cloudformation create-stack",
            "aws cloudformation update-stack",
            "aws cloudformation delete-stack",
            "aws ssm send-command",
        ):
            self.assertNotIn(forbidden_command, self.workflow_text)

    def test_preview_and_apply_both_fail_closed_on_live_stack_drift(self) -> None:
        plan_policy = str(self.resources["GitHubInfrastructurePlanRole"]["Properties"]["Policies"])
        apply_policy = str(self.resources["GitHubInfrastructureApplyRole"]["Properties"]["Policies"])
        for policy in (plan_policy, apply_policy):
            self.assertIn("cloudformation:DetectStackDrift", policy)
            self.assertIn("cloudformation:DetectStackResourceDrift", policy)
            self.assertIn("cloudformation:BatchDescribeTypeConfigurations", policy)
            self.assertIn("cloudformation:DescribeStackDriftDetectionStatus", policy)
            self.assertNotIn("cloudformation:DescribeStackResourceDrifts", policy)
            self.assertIn("ssm:DescribeAssociation", policy)
        self.assertEqual(self.workflow_text.count("aws cloudformation detect-stack-drift"), 2)
        self.assertEqual(self.workflow_text.count("--logical-resource-ids"), 2)
        for logical_id in (
            "HostControlAssociation",
            "ShioajiValidationAssociation",
            "AgentPaperHostAssociation",
        ):
            self.assertGreaterEqual(self.workflow_text.count(logical_id), 4)
        self.assertEqual(self.workflow_text.count('test "$stack_drift_status" = "IN_SYNC"'), 2)
        self.assertIn("drift detection did not complete", self.workflow_text)

    def test_plan_is_commit_bound_encrypted_and_cleans_temporary_artifacts(self) -> None:
        self.assertIn("deploy/aws/template.yaml", self.workflow_text)
        self.assertIn("$GITHUB_SHA", self.workflow_text)
        self.assertIn("$GITHUB_RUN_ID", self.workflow_text)
        self.assertIn("$GITHUB_RUN_ATTEMPT", self.workflow_text)
        self.assertIn("--sse AES256", self.workflow_text)
        self.assertIn("aws s3 rm", self.workflow_text)
        self.assertIn("aws cloudformation delete-change-set", self.workflow_text)
        self.assertIn("--role-arn", self.workflow_text)
        self.assertIn("AWS_INFRASTRUCTURE_SERVICE_ROLE_ARN", self.workflow_text)
        self.assertIn("commit=$GITHUB_SHA", self.workflow_text)
        plan_job, apply_job = self.workflow_text.split("\n  apply:\n", 1)
        self.assertNotIn("--role-arn", plan_job)
        self.assertIn("--role-arn", apply_job)
        self.assertIn("--include-property-values", self.workflow_text)
        self.assertIn("approved_plan_digest", self.workflow_text)
        self.assertIn("does not match the approved preview", self.workflow_text)
        self.assertIn("bounded-change-preview.json", self.workflow_text)
        self.assertIn("actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02", self.workflow_text)
        self.assertIn("retention-days: 7", self.workflow_text)

    def test_documentation_does_not_require_service_role_in_preview_environment(self) -> None:
        plan_line = next(
            line for line in self.operations_doc.splitlines() if line.startswith("- `infrastructure-plan`:")
        )
        self.assertNotIn("AWS_INFRASTRUCTURE_SERVICE_ROLE_ARN", plan_line)
        self.assertIn("AWS_INFRASTRUCTURE_SERVICE_ROLE_ARN", self.operations_doc)

    def test_decision_records_human_approval_without_trade_authority(self) -> None:
        self.assertEqual(self.decision["status"], "approved_for_implementation_pending_operational_release")
        self.assertEqual(self.decision["exact_human_answer"], "A")
        self.assertEqual(self.decision["authority_effect"], "association_change_control_only")
        self.assertFalse(self.decision["risk_approval"])
        self.assertFalse(self.decision["execution_authorization"])
        self.assertFalse(self.decision["paper_expansion_permitted"])
        self.assertEqual(self.decision["live_effect"], "none")


if __name__ == "__main__":
    unittest.main()
