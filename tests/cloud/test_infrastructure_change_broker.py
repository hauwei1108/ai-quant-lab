from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import pathlib
import sys
import unittest
from unittest import mock


ROOT = pathlib.Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "deploy/aws/infrastructure_change_broker.py"


def load_broker_module():
    sys.path.insert(0, str(MODULE_PATH.parent))
    spec = importlib.util.spec_from_file_location("infrastructure_change_broker", MODULE_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError("broker module cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(MODULE_PATH.parent))
    return module


class FakeS3:
    def __init__(self, body: bytes) -> None:
        self.body = body
        self.deleted: list[dict] = []

    def get_object(self, **kwargs):
        return {"Body": io.BytesIO(self.body)}

    def generate_presigned_url(self, _operation, Params, ExpiresIn):
        self.presigned = {"Params": Params, "ExpiresIn": ExpiresIn}
        return "https://example.invalid/exact-template"

    def delete_object(self, **kwargs):
        self.deleted.append(kwargs)


class FakeCloudFormation:
    def __init__(self, changes: list[dict]) -> None:
        self.changes = changes
        self.executed: list[dict] = []
        self.deleted: list[dict] = []

    def describe_stacks(self, **_kwargs):
        return {
            "Stacks": [
                {
                    "StackId": "stack-id",
                    "StackStatus": "UPDATE_COMPLETE",
                    "Parameters": [{"ParameterKey": "ProjectName", "ParameterValue": "ai-quant-lab"}],
                }
            ]
        }

    def create_change_set(self, **kwargs):
        self.created = kwargs
        return {"Id": "change-set-id"}

    def get_waiter(self, name):
        self.waiter_name = name
        waiter = mock.Mock()
        waiter.wait.return_value = None
        return waiter

    def describe_change_set(self, **_kwargs):
        return {
            "ChangeSetId": "change-set-id",
            "StackId": "stack-id",
            "Description": "broker",
            "Changes": self.changes,
            "Status": "CREATE_COMPLETE",
            "ExecutionStatus": "EXECUTE_COMPLETE",
        }

    def detect_stack_drift(self, **kwargs):
        self.drift_request = kwargs
        return {"StackDriftDetectionId": "drift-id"}

    def describe_stack_drift_detection_status(self, **_kwargs):
        return {"DetectionStatus": "DETECTION_COMPLETE", "StackDriftStatus": "IN_SYNC"}

    def execute_change_set(self, **kwargs):
        self.executed.append(kwargs)

    def delete_change_set(self, **kwargs):
        self.deleted.append(kwargs)


def safe_change() -> dict:
    return {
        "ResourceChange": {
            "Action": "Modify",
            "LogicalResourceId": "RuntimeLogs",
            "ResourceType": "AWS::Logs::LogGroup",
            "Replacement": "False",
            "Scope": ["Tags"],
            "Details": [
                {
                    "Target": {"Attribute": "Tags", "RequiresRecreation": "Never"},
                    "Evaluation": "Static",
                    "ChangeSource": "DirectModification",
                }
            ],
        }
    }


class InfrastructureChangeBrokerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.broker = load_broker_module()

    def setUp(self) -> None:
        self.template = b"AWSTemplateFormatVersion: '2010-09-09'\nResources: {}\n"
        self.sha = hashlib.sha256(self.template).hexdigest()
        self.event = {
            "action": "preview",
            "bucket": "artifact-bucket",
            "key": "cloudformation/infrastructure-change/" + "a" * 40 + "/12-1/preview-template.yaml",
            "version_id": "exact-version",
            "template_sha256": self.sha,
            "commit": "a" * 40,
            "run_id": "12",
            "run_attempt": "1",
        }
        self.environment = mock.patch.dict(
            os.environ,
            {
                "BROKER_MODE": "preview",
                "MAIN_STACK_NAME": "ai-quant-lab",
                "ARTIFACT_BUCKET": "artifact-bucket",
                "ARTIFACT_PREFIX": "cloudformation/infrastructure-change/",
            },
            clear=False,
        )
        self.environment.start()

    def tearDown(self) -> None:
        self.environment.stop()

    def test_preview_validates_exact_version_classifies_and_cleans(self) -> None:
        s3 = FakeS3(self.template)
        cloudformation = FakeCloudFormation([safe_change()])
        result = self.broker.handle(self.event, s3=s3, cloudformation=cloudformation)
        self.assertEqual(result["classification"], "automatic_safe")
        self.assertTrue(result["auto_apply"])
        self.assertRegex(result["plan_digest"], r"^[0-9a-f]{64}$")
        self.assertEqual(cloudformation.executed, [])
        self.assertEqual(len(cloudformation.deleted), 1)
        self.assertEqual(
            s3.deleted,
            [{"Bucket": "artifact-bucket", "Key": self.event["key"], "VersionId": "exact-version"}],
        )
        self.assertEqual(s3.presigned["Params"]["VersionId"], "exact-version")
        self.assertNotIn("RoleARN", cloudformation.created)

    def test_apply_requires_aws_reclassification_and_matching_preview_digest(self) -> None:
        cloudformation = FakeCloudFormation([safe_change()])
        digest = self.broker._plan_digest(cloudformation.changes)
        apply_event = dict(self.event, action="apply", expected_plan_digest=digest)
        apply_event["key"] = apply_event["key"].replace("preview-template", "apply-template")
        with mock.patch.dict(os.environ, {"BROKER_MODE": "apply"}, clear=False):
            result = self.broker.handle(apply_event, s3=FakeS3(self.template), cloudformation=cloudformation)
        self.assertEqual(result["state"], "execution_started")
        self.assertEqual(len(cloudformation.executed), 1)
        self.assertEqual(cloudformation.drift_request["LogicalResourceIds"], ["RuntimeLogs"])

    def test_apply_rejects_digest_mismatch_sensitive_and_destructive_changes(self) -> None:
        candidates = (
            ([safe_change()], "0" * 64),
            (
                [
                    {
                        "ResourceChange": {
                            "Action": "Add",
                            "LogicalResourceId": "Role",
                            "ResourceType": "AWS::IAM::Role",
                            "Replacement": None,
                            "Details": [],
                            "Scope": [],
                            "AfterContext": json.dumps({"Properties": {}}),
                        }
                    }
                ],
                None,
            ),
            (
                [
                    {
                        "ResourceChange": {
                            "Action": "Remove",
                            "LogicalResourceId": "Logs",
                            "ResourceType": "AWS::Logs::LogGroup",
                            "Replacement": None,
                            "Details": [],
                            "Scope": [],
                        }
                    }
                ],
                None,
            ),
        )
        for changes, forced_digest in candidates:
            with self.subTest(changes=changes):
                cloudformation = FakeCloudFormation(changes)
                expected = forced_digest or self.broker._plan_digest(changes)
                event = dict(self.event, action="apply", expected_plan_digest=expected)
                event["key"] = event["key"].replace("preview-template", "apply-template")
                with mock.patch.dict(os.environ, {"BROKER_MODE": "apply"}, clear=False):
                    with self.assertRaises(self.broker.BrokerRejected):
                        self.broker.handle(event, s3=FakeS3(self.template), cloudformation=cloudformation)
                self.assertEqual(cloudformation.executed, [])

    def test_mode_key_hash_and_persistent_stack_role_fail_closed(self) -> None:
        cloudformation = FakeCloudFormation([safe_change()])
        with self.assertRaises(self.broker.BrokerRejected):
            self.broker.handle(dict(self.event, action="apply"), s3=FakeS3(self.template), cloudformation=cloudformation)
        with self.assertRaises(self.broker.BrokerRejected):
            self.broker.handle(dict(self.event, key="wrong"), s3=FakeS3(self.template), cloudformation=cloudformation)
        with self.assertRaises(self.broker.BrokerRejected):
            self.broker.handle(dict(self.event, template_sha256="0" * 64), s3=FakeS3(self.template), cloudformation=cloudformation)
        cloudformation.describe_stacks = mock.Mock(
            return_value={"Stacks": [{"RoleARN": "arn:aws:iam::1:role/persistent", "Parameters": []}]}
        )
        with self.assertRaises(self.broker.BrokerRejected):
            self.broker.handle(self.event, s3=FakeS3(self.template), cloudformation=cloudformation)

    def test_status_is_read_only_and_apply_mode_only(self) -> None:
        cloudformation = FakeCloudFormation([])
        with mock.patch.dict(os.environ, {"BROKER_MODE": "apply"}, clear=False):
            result = self.broker.handle(
                {"action": "status", "operation_id": "change-set-id"},
                s3=mock.Mock(),
                cloudformation=cloudformation,
            )
        self.assertEqual(result["stack_status"], "UPDATE_COMPLETE")
        self.assertTrue(result["terminal"])
        self.assertTrue(result["success"])
        self.assertFalse(result["transaction_authority"])
        self.assertEqual(result["live_effect"], "none")


if __name__ == "__main__":
    unittest.main()
