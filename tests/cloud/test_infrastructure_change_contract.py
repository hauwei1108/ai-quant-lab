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


def policy_statements(role: dict) -> list[dict]:
    found: list[dict] = []

    def walk(value) -> None:
        if isinstance(value, dict):
            if "Effect" in value and "Action" in value:
                found.append(value)
            else:
                for child in value.values():
                    walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(role["Properties"]["Policies"])
    return found


def actions(role: dict, effect: str = "Allow") -> set[str]:
    return {
        action
        for statement in policy_statements(role)
        if statement["Effect"] == effect
        for action in (statement["Action"] if isinstance(statement["Action"], list) else [statement["Action"]])
    }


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

    def test_control_stack_has_two_github_callers_and_four_protected_brokers(self) -> None:
        self.assertSetEqual(
            set(self.resources),
            {
                "InfrastructureBrokerCodeBucket",
                "InfrastructureBrokerCodeBucketPolicy",
                "GitHubInfrastructurePlanRole",
                "GitHubInfrastructureApplyRole",
                "InfrastructurePreviewBrokerRole",
                "InfrastructureApplyBrokerRole",
                "InfrastructureStatusBrokerRole",
                "InfrastructureFailureBrokerRole",
                "InfrastructureApplyFailureQueue",
                "InfrastructureApplyFailureAlarm",
                "InfrastructurePreviewBrokerFunction",
                "InfrastructureApplyBrokerFunction",
                "InfrastructureStatusBrokerFunction",
                "InfrastructureFailureBrokerFunction",
                "InfrastructureFailureEventSource",
            },
        )
        self.assertSetEqual(
            set(self.template["Outputs"]),
            {
                "InfrastructureBrokerCodeBucketName",
                "InfrastructurePlanRoleArn",
                "InfrastructureApplyRoleArn",
                "InfrastructurePreviewFunctionName",
                "InfrastructureApplyFunctionName",
                "InfrastructureStatusFunctionName",
                "InfrastructureFailureFunctionName",
            },
        )

    def test_github_roles_can_only_upload_and_invoke_their_exact_broker(self) -> None:
        plan = self.resources["GitHubInfrastructurePlanRole"]
        apply = self.resources["GitHubInfrastructureApplyRole"]
        plan_trust = str(plan["Properties"]["AssumeRolePolicyDocument"])
        apply_trust = str(apply["Properties"]["AssumeRolePolicyDocument"])
        self.assertIn("environment:infrastructure-plan", plan_trust)
        self.assertNotIn("environment:infrastructure-release", plan_trust)
        self.assertIn("environment:infrastructure-release", apply_trust)
        self.assertNotIn("environment:infrastructure-plan", apply_trust)
        for trust in (plan_trust, apply_trust):
            self.assertIn("token.actions.githubusercontent.com:aud", trust)
            self.assertIn("GitHubOwnerId", trust)
            self.assertIn("GitHubRepositoryId", trust)
        for role in (plan, apply):
            self.assertSetEqual(actions(role), {"s3:PutObject", "lambda:InvokeFunction"})
            policy = str(role["Properties"]["Policies"])
            self.assertNotIn("cloudformation:", policy)
            self.assertNotIn("iam:PassRole", policy)
            self.assertNotIn("ec2:", policy)
            self.assertNotIn("ssm:", policy)
            self.assertNotIn("AWS_ACCESS_KEY_ID", policy)
            self.assertNotIn("AWS_SECRET_ACCESS_KEY", policy)
        self.assertIn("InfrastructurePreviewBrokerFunction.Arn", str(plan["Properties"]["Policies"]))
        self.assertIn("InfrastructureApplyBrokerFunction.Arn", str(apply["Properties"]["Policies"]))
        self.assertIn("InfrastructureStatusBrokerFunction.Arn", str(apply["Properties"]["Policies"]))

    def test_only_lambda_can_assume_protected_roles_and_status_is_read_only(self) -> None:
        for name in (
            "InfrastructurePreviewBrokerRole",
            "InfrastructureApplyBrokerRole",
            "InfrastructureStatusBrokerRole",
            "InfrastructureFailureBrokerRole",
        ):
            trust = str(self.resources[name]["Properties"]["AssumeRolePolicyDocument"])
            self.assertIn("lambda.amazonaws.com", trust)
            self.assertNotIn("token.actions.githubusercontent.com", trust)
            self.assertNotIn("AWS", trust)
        preview_actions = actions(self.resources["InfrastructurePreviewBrokerRole"])
        self.assertNotIn("cloudformation:ExecuteChangeSet", preview_actions)
        apply_actions = actions(self.resources["InfrastructureApplyBrokerRole"])
        self.assertIn("cloudformation:ExecuteChangeSet", apply_actions)
        self.assertNotIn("iam:PassRole", apply_actions)
        self.assertNotIn("lambda:UpdateFunctionCode", apply_actions)
        self.assertSetEqual(
            actions(self.resources["InfrastructureStatusBrokerRole"]),
            {
                "logs:CreateLogGroup",
                "logs:CreateLogStream",
                "logs:PutLogEvents",
                "s3:GetObject",
                "cloudformation:DescribeChangeSet",
                "cloudformation:DescribeStacks",
            },
        )
        self.assertSetEqual(
            actions(self.resources["InfrastructureFailureBrokerRole"]),
            {
                "logs:CreateLogGroup",
                "logs:CreateLogStream",
                "logs:PutLogEvents",
                "s3:GetObject",
                "s3:PutObject",
                "sqs:ReceiveMessage",
                "sqs:DeleteMessage",
                "sqs:GetQueueAttributes",
                "sns:Publish",
            },
        )

    def test_apply_broker_uses_positive_service_allowlist_and_preserves_rollback(self) -> None:
        role = self.resources["InfrastructureApplyBrokerRole"]
        allow_actions = actions(role)
        for wildcard in ("cloudwatch:*", "ec2:*", "ec2:Describe*", "ecr:*", "logs:*", "s3:*", "sns:*", "iam:*", "kms:*"):
            self.assertNotIn(wildcard, allow_actions)
        for action in (
            "cloudwatch:PutMetricAlarm",
            "ec2:CreateVolume",
            "ec2:ModifyVolume",
            "ecr:CreateRepository",
            "logs:CreateLogGroup",
            "s3:CreateBucket",
            "s3:PutBucketTagging",
            "sns:TagResource",
        ):
            self.assertIn(action, allow_actions)
        for rollback_action in (
            "cloudwatch:DeleteAlarms",
            "ec2:DeleteVolume",
            "ecr:DeleteRepository",
            "logs:DeleteLogGroup",
            "s3:DeleteBucket",
            "sns:DeleteTopic",
        ):
            self.assertIn(rollback_action, allow_actions)
        ordinary = next(
            item for item in policy_statements(role) if item["Sid"] == "ChangeAndRollbackSupportedOrdinaryInfrastructure"
        )
        ordinary_actions = set(ordinary["Action"])
        for forbidden in (
            "ec2:RunInstances",
            "ec2:AuthorizeSecurityGroupIngress",
            "s3:PutObject",
            "s3:PutBucketPolicy",
            "sns:Publish",
            "logs:PutSubscriptionFilter",
            "iam:CreateRole",
            "ssm:CreateAssociation",
        ):
            self.assertNotIn(forbidden, ordinary_actions)
        operation = next(item for item in policy_statements(role) if item["Sid"] == "WriteDurableOperationState")
        self.assertEqual(operation["Action"], "s3:PutObject")
        self.assertIn("cloudformation/infrastructure-operation", str(operation["Resource"]))
        read_state = next(item for item in policy_statements(role) if item["Sid"] == "ReadAWSPreviewAndDurableOperationState")
        self.assertEqual(read_state["Action"], "s3:GetObject")
        self.assertNotIn("Condition", read_state)
        self.assertIn("cloudformation/infrastructure-preview", str(read_state["Resource"]))
        self.assertIn("aws:CalledVia", str(ordinary["Condition"]))
        self.assertIn("cloudformation.amazonaws.com", str(ordinary["Condition"]))

    def test_drift_permissions_are_apply_only_and_complete(self) -> None:
        preview_actions = actions(self.resources["InfrastructurePreviewBrokerRole"])
        apply_actions = actions(self.resources["InfrastructureApplyBrokerRole"])
        for action in (
            "cloudformation:DetectStackDrift",
            "cloudformation:DetectStackResourceDrift",
            "cloudformation:BatchDescribeTypeConfigurations",
            "cloudformation:DescribeStackDriftDetectionStatus",
        ):
            self.assertNotIn(action, preview_actions)
            self.assertIn(action, apply_actions)
        for action in (
            "s3:GetEncryptionConfiguration",
            "s3:GetLifecycleConfiguration",
            "s3:GetBucketPublicAccessBlock",
            "s3:GetBucketVersioning",
            "s3:GetBucketOwnershipControls",
        ):
            self.assertIn(action, apply_actions)

    def test_broker_package_bucket_is_versioned_retained_and_has_no_expiration(self) -> None:
        bucket = self.resources["InfrastructureBrokerCodeBucket"]
        self.assertEqual(bucket["DeletionPolicy"], "Retain")
        self.assertEqual(bucket["UpdateReplacePolicy"], "Retain")
        self.assertEqual(bucket["Properties"]["VersioningConfiguration"]["Status"], "Enabled")
        self.assertNotIn("LifecycleConfiguration", bucket["Properties"])
        self.assertIn("DenyInsecureTransport", str(self.resources["InfrastructureBrokerCodeBucketPolicy"]))
        self.assertIn("BrokerDeploymentPhase", self.template["Parameters"])

    def test_broker_code_is_exact_versioned_package_and_not_github_mutable(self) -> None:
        self.assertIn("BrokerCodeKey", self.template["Parameters"])
        self.assertIn("BrokerCodeObjectVersion", self.template["Parameters"])
        for name, mode, concurrency in (
            ("InfrastructurePreviewBrokerFunction", "preview", 1),
            ("InfrastructureApplyBrokerFunction", "apply", 1),
            ("InfrastructureStatusBrokerFunction", "status", 2),
            ("InfrastructureFailureBrokerFunction", "failure", 1),
        ):
            function = self.resources[name]["Properties"]
            self.assertEqual(function["Code"]["S3Bucket"], "InfrastructureBrokerCodeBucket")
            self.assertEqual(function["Code"]["S3Key"], "BrokerCodeKey")
            self.assertEqual(function["Code"]["S3ObjectVersion"], "BrokerCodeObjectVersion")
            self.assertEqual(function["Environment"]["Variables"]["BROKER_MODE"], mode)
            self.assertEqual(function["ReservedConcurrentExecutions"], concurrency)
            self.assertEqual(function["Handler"], "infrastructure_change_broker.lambda_handler")
        apply_function = self.resources["InfrastructureApplyBrokerFunction"]["Properties"]
        self.assertEqual(apply_function["DeadLetterConfig"]["TargetArn"], "InfrastructureApplyFailureQueue.Arn")
        self.assertEqual(self.resources["InfrastructureApplyFailureQueue"]["Properties"]["SqsManagedSseEnabled"], True)
        mapping = self.resources["InfrastructureFailureEventSource"]["Properties"]
        self.assertEqual(mapping["EventSourceArn"], "InfrastructureApplyFailureQueue.Arn")
        self.assertEqual(mapping["FunctionName"], "InfrastructureFailureBrokerFunction.Arn")
        failure_environment = self.resources["InfrastructureFailureBrokerFunction"]["Properties"]["Environment"][
            "Variables"
        ]
        self.assertEqual(failure_environment["ALERT_TOPIC_ARN"], "AlertTopicArn")
        publish = next(
            item
            for item in policy_statements(self.resources["InfrastructureFailureBrokerRole"])
            if item["Sid"] == "PublishExactTerminalFailureAlert"
        )
        self.assertEqual(publish["Action"], "sns:Publish")
        self.assertEqual(publish["Resource"], "AlertTopicArn")

    def test_failure_queue_has_visible_alarm_to_exact_alert_topic(self) -> None:
        self.assertIn("AlertTopicArn", self.template["Parameters"])
        alarm = self.resources["InfrastructureApplyFailureAlarm"]["Properties"]
        self.assertEqual(alarm["Namespace"], "AWS/SQS")
        self.assertEqual(alarm["MetricName"], "ApproximateNumberOfMessagesVisible")
        self.assertEqual(alarm["Threshold"], 1)
        self.assertEqual(alarm["AlarmActions"], ["AlertTopicArn"])

    def test_workflow_auto_applies_only_safe_main_pushes_through_lambda(self) -> None:
        self.assertIn("\n  push:\n", self.workflow_text)
        self.assertIn("branches:\n      - main", self.workflow_text)
        self.assertIn("paths:\n      - deploy/aws/template.yaml", self.workflow_text)
        self.assertIn("workflow_dispatch:", self.workflow_text)
        self.assertIn('test "$GITHUB_REF" = "refs/heads/main"', self.workflow_text)
        self.assertIn("environment: infrastructure-plan", self.workflow_text)
        self.assertIn("environment: infrastructure-release", self.workflow_text)
        self.assertIn("github.event_name == 'push'", self.workflow_text)
        self.assertIn("needs.plan.outputs.auto_apply == 'true'", self.workflow_text)
        for variable in (
            "AWS_INFRASTRUCTURE_PREVIEW_FUNCTION",
            "AWS_INFRASTRUCTURE_APPLY_FUNCTION",
            "AWS_INFRASTRUCTURE_STATUS_FUNCTION",
        ):
            self.assertIn(variable, self.workflow_text)
        self.assertGreaterEqual(self.workflow_text.count("aws lambda invoke"), 3)
        self.assertNotIn("aws cloudformation", self.workflow_text)
        self.assertNotIn("classify_infrastructure_change.py", self.workflow_text)
        self.assertNotIn("inputs.mode", self.workflow_text)
        self.assertNotIn("aws login", self.workflow_text.lower())

    def test_workflow_binds_version_hash_digest_time_and_durable_operation(self) -> None:
        for value in ("VersionId", "template_sha256", "expected_plan_digest", "operation_id"):
            self.assertIn(value, self.workflow_text)
        self.assertNotIn("previewed_at_epoch", self.workflow_text)
        self.assertEqual(self.workflow_text.count("--server-side-encryption AES256"), 2)
        self.assertIn("--invocation-type Event", self.workflow_text)
        self.assertIn("--cli-read-timeout 390", self.workflow_text)
        self.assertIn("bounded-change-preview.json", self.workflow_text)
        self.assertIn("actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02", self.workflow_text)
        self.assertIn("retention-days: 7", self.workflow_text)
        self.assertIn("manual_approval_required", self.workflow_text)
        self.assertIn("transaction_authority", self.workflow_text)
        self.assertIn("live_effect", self.workflow_text)

    def test_current_decision_records_automatic_safe_contract(self) -> None:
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

    def test_documentation_describes_aws_owned_broker_and_manual_boundaries(self) -> None:
        for phrase in ("AWS", "Broker", "main", "自動", "IAM", "刪除", "替換"):
            self.assertIn(phrase, self.operations_doc)


if __name__ == "__main__":
    unittest.main()
