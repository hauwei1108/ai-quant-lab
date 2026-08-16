from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import pathlib
import sys
import time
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


class FakeMissingObject(RuntimeError):
    response = {"Error": {"Code": "NoSuchKey"}}


class FakePreconditionFailed(RuntimeError):
    response = {"Error": {"Code": "PreconditionFailed"}}


class FakeS3:
    def __init__(self, template: bytes, *, cleanup_fails: bool = False) -> None:
        self.template = template
        self.cleanup_fails = cleanup_fails
        self.operations: dict[str, bytes] = {}
        self.deleted: list[dict] = []

    def get_object(self, **kwargs):
        if "VersionId" in kwargs:
            return {"Body": io.BytesIO(self.template)}
        key = kwargs["Key"]
        if key not in self.operations:
            raise FakeMissingObject()
        return {"Body": io.BytesIO(self.operations[key])}

    def put_object(self, **kwargs):
        if kwargs.get("IfNoneMatch") == "*" and kwargs["Key"] in self.operations:
            raise FakePreconditionFailed()
        self.operations[kwargs["Key"]] = kwargs["Body"]
        self.last_put = kwargs

    def generate_presigned_url(self, _operation, Params, ExpiresIn):
        self.presigned = {"Params": Params, "ExpiresIn": ExpiresIn}
        return "https://example.invalid/exact-template"

    def delete_object(self, **kwargs):
        if self.cleanup_fails:
            raise RuntimeError("temporary cleanup failed")
        self.deleted.append(kwargs)


class FakeCloudFormation:
    def __init__(self, pages: list[list[dict]], *, execute_raises: bool = False) -> None:
        self.pages = pages
        self.executed: list[dict] = []
        self.deleted: list[dict] = []
        self.describe_calls = 0
        self.execution_status = "EXECUTE_COMPLETE"
        self.stack_status = "UPDATE_COMPLETE"
        self.execute_raises = execute_raises

    def describe_stacks(self, **_kwargs):
        return {
            "Stacks": [
                {
                    "StackId": "stack-id",
                    "StackStatus": self.stack_status,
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

    def describe_change_set(self, **kwargs):
        self.describe_calls += 1
        index = int(kwargs.get("NextToken", "page-0").split("-")[-1])
        response = {
            "ChangeSetId": "change-set-id",
            "StackId": "stack-id",
            "Description": "broker",
            "Changes": self.pages[index],
            "Status": "CREATE_COMPLETE",
            "ExecutionStatus": self.execution_status,
        }
        if index + 1 < len(self.pages):
            response["NextToken"] = f"page-{index + 1}"
        return response

    def detect_stack_drift(self, **kwargs):
        self.drift_request = kwargs
        return {"StackDriftDetectionId": "drift-id"}

    def describe_stack_drift_detection_status(self, **_kwargs):
        return {"DetectionStatus": "DETECTION_COMPLETE", "StackDriftStatus": "IN_SYNC"}

    def execute_change_set(self, **kwargs):
        self.executed.append(kwargs)
        if self.execute_raises:
            raise RuntimeError("execute response was lost")

    def delete_change_set(self, **kwargs):
        self.deleted.append(kwargs)


def safe_change(logical_id: str = "RuntimeLogs") -> dict:
    return {
        "ResourceChange": {
            "Action": "Modify",
            "LogicalResourceId": logical_id,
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


def sensitive_change() -> dict:
    return {
        "ResourceChange": {
            "Action": "Add",
            "LogicalResourceId": "NewRole",
            "ResourceType": "AWS::IAM::Role",
            "Replacement": None,
            "Details": [],
            "Scope": [],
            "AfterContext": json.dumps({"Properties": {}}),
        }
    }


class InfrastructureChangeBrokerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.broker = load_broker_module()

    def setUp(self) -> None:
        self.template = b"AWSTemplateFormatVersion: '2010-09-09'\nResources: {}\n"
        self.sha = hashlib.sha256(self.template).hexdigest()
        self.commit = "a" * 40
        self.operation_id = f"{self.commit}-12-1"
        self.event = {
            "action": "preview",
            "bucket": "artifact-bucket",
            "key": f"cloudformation/infrastructure-change/{self.commit}/12-1/preview-template.yaml",
            "version_id": "exact-version",
            "template_sha256": self.sha,
            "commit": self.commit,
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

    def apply_event(self, changes: list[dict]) -> dict:
        event = dict(
            self.event,
            action="apply",
            operation_id=self.operation_id,
            expected_plan_digest=self.broker._plan_digest(changes),
            previewed_at_epoch=int(time.time()),
        )
        event["key"] = event["key"].replace("preview-template", "apply-template")
        return event

    def test_preview_reads_every_page_before_classification_and_digest(self) -> None:
        s3 = FakeS3(self.template)
        cloudformation = FakeCloudFormation([[safe_change()], [sensitive_change()]])
        result = self.broker.handle(self.event, s3=s3, cloudformation=cloudformation)
        self.assertEqual(result["classification"], "manual_approval_required")
        self.assertFalse(result["auto_apply"])
        self.assertEqual(cloudformation.describe_calls, 2)
        self.assertEqual(len(result["changes"]), 2)
        self.assertEqual(len(cloudformation.deleted), 1)
        self.assertEqual(len(s3.deleted), 1)

    def test_apply_writes_durable_state_reclassifies_and_executes_asynchronously(self) -> None:
        changes = [safe_change()]
        s3 = FakeS3(self.template)
        cloudformation = FakeCloudFormation([changes])
        with mock.patch.dict(os.environ, {"BROKER_MODE": "apply"}, clear=False):
            result = self.broker.handle(self.apply_event(changes), s3=s3, cloudformation=cloudformation)
        self.assertEqual(result["state"], "execution_started")
        self.assertEqual(len(cloudformation.executed), 1)
        self.assertEqual(cloudformation.drift_request["LogicalResourceIds"], ["RuntimeLogs"])
        state = json.loads(next(iter(s3.operations.values())))
        self.assertEqual(state["operation_id"], self.operation_id)
        self.assertEqual(state["state"], "execution_started")
        self.assertEqual(s3.last_put["ServerSideEncryption"], "AES256")

    def test_cleanup_failure_after_execute_never_hides_operation_identity(self) -> None:
        changes = [safe_change()]
        s3 = FakeS3(self.template, cleanup_fails=True)
        cloudformation = FakeCloudFormation([changes])
        with mock.patch.dict(os.environ, {"BROKER_MODE": "apply"}, clear=False):
            result = self.broker.handle(self.apply_event(changes), s3=s3, cloudformation=cloudformation)
        self.assertEqual(result["state"], "execution_started")
        self.assertEqual(len(cloudformation.executed), 1)
        self.assertEqual(json.loads(next(iter(s3.operations.values())))["state"], "execution_started")

    def test_duplicate_async_delivery_does_not_execute_twice_or_overwrite_state(self) -> None:
        changes = [safe_change()]
        s3 = FakeS3(self.template)
        cloudformation = FakeCloudFormation([changes])
        event = self.apply_event(changes)
        with mock.patch.dict(os.environ, {"BROKER_MODE": "apply"}, clear=False):
            first = self.broker.handle(event, s3=s3, cloudformation=cloudformation)
            second = self.broker.handle(event, s3=s3, cloudformation=cloudformation)
        self.assertEqual(first["state"], "execution_started")
        self.assertEqual(second["state"], "execution_started")
        self.assertEqual(len(cloudformation.executed), 1)

    def test_ambiguous_execute_response_keeps_queryable_unknown_identity(self) -> None:
        changes = [safe_change()]
        s3 = FakeS3(self.template)
        cloudformation = FakeCloudFormation([changes], execute_raises=True)
        cloudformation.execution_status = "EXECUTE_IN_PROGRESS"
        cloudformation.stack_status = "UPDATE_IN_PROGRESS"
        with mock.patch.dict(os.environ, {"BROKER_MODE": "apply"}, clear=False):
            result = self.broker.handle(self.apply_event(changes), s3=s3, cloudformation=cloudformation)
        self.assertEqual(result["state"], "execution_unknown")
        self.assertEqual(json.loads(next(iter(s3.operations.values())))["state"], "execution_unknown")
        self.assertEqual(cloudformation.deleted, [])
        with mock.patch.dict(os.environ, {"BROKER_MODE": "status"}, clear=False):
            status = self.broker.handle(
                {"action": "status", "operation_id": self.operation_id}, s3=s3, cloudformation=cloudformation
            )
        self.assertFalse(status["terminal"])
        self.assertFalse(status["success"])

    def test_apply_records_rejection_for_digest_sensitive_or_destructive_change(self) -> None:
        destructive = dict(safe_change("OldLogs"))
        destructive["ResourceChange"] = dict(destructive["ResourceChange"], Action="Remove", Replacement=None)
        for changes, override_digest in (
            ([safe_change()], "0" * 64),
            ([sensitive_change()], None),
            ([destructive], None),
        ):
            with self.subTest(changes=changes):
                s3 = FakeS3(self.template)
                cloudformation = FakeCloudFormation([changes])
                event = self.apply_event(changes)
                if override_digest:
                    event["expected_plan_digest"] = override_digest
                with mock.patch.dict(os.environ, {"BROKER_MODE": "apply"}, clear=False):
                    result = self.broker.handle(event, s3=s3, cloudformation=cloudformation)
                self.assertEqual(result["state"], "rejected")
                self.assertEqual(cloudformation.executed, [])
                self.assertEqual(json.loads(next(iter(s3.operations.values())))["state"], "rejected")

    def test_mode_key_hash_stale_preview_and_persistent_stack_role_fail_closed(self) -> None:
        cloudformation = FakeCloudFormation([[safe_change()]])
        with self.assertRaises(self.broker.BrokerRejected):
            self.broker.handle(dict(self.event, action="apply"), s3=FakeS3(self.template), cloudformation=cloudformation)
        with self.assertRaises(self.broker.BrokerRejected):
            self.broker.handle(dict(self.event, key="wrong"), s3=FakeS3(self.template), cloudformation=cloudformation)
        with self.assertRaises(self.broker.BrokerRejected):
            self.broker.handle(dict(self.event, template_sha256="0" * 64), s3=FakeS3(self.template), cloudformation=cloudformation)
        event = self.apply_event([safe_change()])
        event["previewed_at_epoch"] = int(time.time()) - 7201
        with mock.patch.dict(os.environ, {"BROKER_MODE": "apply"}, clear=False):
            with self.assertRaises(self.broker.BrokerRejected):
                self.broker.handle(event, s3=FakeS3(self.template), cloudformation=cloudformation)
        cloudformation.describe_stacks = mock.Mock(
            return_value={"Stacks": [{"RoleARN": "arn:aws:iam::1:role/persistent", "Parameters": []}]}
        )
        with self.assertRaises(self.broker.BrokerRejected):
            self.broker.handle(self.event, s3=FakeS3(self.template), cloudformation=cloudformation)

    def test_status_function_is_read_only_and_obsolete_is_failure(self) -> None:
        changes = [safe_change()]
        s3 = FakeS3(self.template)
        cloudformation = FakeCloudFormation([changes])
        with mock.patch.dict(os.environ, {"BROKER_MODE": "apply"}, clear=False):
            self.broker.handle(self.apply_event(changes), s3=s3, cloudformation=cloudformation)
        status_event = {"action": "status", "operation_id": self.operation_id}
        with mock.patch.dict(os.environ, {"BROKER_MODE": "status"}, clear=False):
            success = self.broker.handle(status_event, s3=s3, cloudformation=cloudformation)
            self.assertTrue(success["terminal"])
            self.assertTrue(success["success"])
            cloudformation.execution_status = "OBSOLETE"
            obsolete = self.broker.handle(status_event, s3=s3, cloudformation=cloudformation)
            self.assertTrue(obsolete["terminal"])
            self.assertFalse(obsolete["success"])
            with self.assertRaises(self.broker.BrokerRejected):
                self.broker.handle({"action": "apply"}, s3=s3, cloudformation=cloudformation)

    def test_status_before_operation_is_not_success(self) -> None:
        with mock.patch.dict(os.environ, {"BROKER_MODE": "status"}, clear=False):
            result = self.broker.handle(
                {"action": "status", "operation_id": self.operation_id},
                s3=FakeS3(self.template),
                cloudformation=FakeCloudFormation([[safe_change()]]),
            )
        self.assertEqual(result["state"], "not_created")
        self.assertFalse(result["terminal"])
        self.assertFalse(result["success"])


if __name__ == "__main__":
    unittest.main()
