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
    def __init__(self, template: bytes, *, cleanup_fails: bool = False, cleanup_crashes: bool = False) -> None:
        self.template = template
        self.cleanup_fails = cleanup_fails
        self.cleanup_crashes = cleanup_crashes
        self.objects: dict[str, bytes] = {}
        self.deleted: list[dict] = []

    def get_object(self, **kwargs):
        if "VersionId" in kwargs:
            return {"Body": io.BytesIO(self.template)}
        key = kwargs["Key"]
        if key not in self.objects:
            raise FakeMissingObject()
        return {"Body": io.BytesIO(self.objects[key])}

    def put_object(self, **kwargs):
        if kwargs.get("IfNoneMatch") == "*" and kwargs["Key"] in self.objects:
            raise FakePreconditionFailed()
        self.objects[kwargs["Key"]] = kwargs["Body"]
        self.last_put = kwargs

    def generate_presigned_url(self, _operation, Params, ExpiresIn):
        self.presigned = {"Params": Params, "ExpiresIn": ExpiresIn}
        return "https://example.invalid/exact-template"

    def delete_object(self, **kwargs):
        if self.cleanup_crashes:
            raise SystemExit("simulated Lambda termination before cleanup")
        if self.cleanup_fails:
            raise RuntimeError("temporary cleanup failed")
        self.deleted.append(kwargs)

    def seed_preview(
        self,
        operation_id: str,
        commit: str,
        template_sha256: str,
        plan_digest: str,
        *,
        epoch: int | None = None,
    ) -> None:
        document = {
            "schema_version": "1",
            "operation_id": operation_id,
            "commit": commit,
            "template_sha256": template_sha256,
            "plan_digest": plan_digest,
            "classification": "automatic_safe",
            "auto_apply": True,
            "previewed_at_epoch": int(time.time()) if epoch is None else epoch,
        }
        self.objects[f"cloudformation/infrastructure-preview/{operation_id}.json"] = json.dumps(document).encode()

    def operation_state(self, operation_id: str) -> dict:
        return json.loads(self.objects[f"cloudformation/infrastructure-operation/{operation_id}.json"])


class FakeAlreadyExists(RuntimeError):
    response = {"Error": {"Code": "AlreadyExistsException"}}


class FakeCloudFormation:
    def __init__(self, pages: list[list[dict]], *, execute_raises: bool = False) -> None:
        self.pages = pages
        self.executed: list[dict] = []
        self.deleted: list[dict] = []
        self.describe_calls = 0
        self.execution_status = "AVAILABLE"
        self.stack_status = "UPDATE_COMPLETE"
        self.execute_raises = execute_raises
        self.created: dict | None = None
        self.create_calls = 0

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
        self.create_calls += 1
        if self.created is not None:
            raise FakeAlreadyExists()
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
        description = self.created["Description"] if self.created else ""
        response = {
            "ChangeSetId": "change-set-id",
            "StackId": "stack-id",
            "Description": description,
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
        self.execution_status = "EXECUTE_IN_PROGRESS"
        self.stack_status = "UPDATE_IN_PROGRESS"

    def delete_change_set(self, **kwargs):
        self.deleted.append(kwargs)


class FakeSNS:
    def __init__(self, s3: FakeS3, operation_id: str) -> None:
        self.s3 = s3
        self.operation_id = operation_id
        self.published: list[dict] = []

    def publish(self, **kwargs):
        self.asserted_state = self.s3.operation_state(self.operation_id)
        self.published.append(kwargs)
        return {"MessageId": "message-id"}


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
                "ALERT_TOPIC_ARN": "arn:aws:sns:ap-east-2:123456789012:ai-quant-lab-alerts",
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
        )
        event["key"] = event["key"].replace("preview-template", "apply-template")
        return event

    def ready_s3(self, changes: list[dict], **kwargs) -> FakeS3:
        s3 = FakeS3(self.template, **kwargs)
        s3.seed_preview(self.operation_id, self.commit, self.sha, self.broker._plan_digest(changes))
        return s3

    def test_preview_reads_every_page_and_writes_aws_verified_record(self) -> None:
        s3 = FakeS3(self.template)
        cloudformation = FakeCloudFormation([[safe_change()], [sensitive_change()]])
        result = self.broker.handle(self.event, s3=s3, cloudformation=cloudformation)
        self.assertEqual(result["classification"], "manual_approval_required")
        self.assertFalse(result["auto_apply"])
        self.assertEqual(cloudformation.describe_calls, 2)
        preview = json.loads(s3.objects[f"cloudformation/infrastructure-preview/{self.operation_id}.json"])
        self.assertEqual(preview["plan_digest"], result["plan_digest"])
        self.assertEqual(preview["previewed_at_epoch"], result["previewed_at_epoch"])

    def test_apply_requires_aws_preview_reclassifies_and_executes(self) -> None:
        changes = [safe_change()]
        s3 = self.ready_s3(changes)
        cloudformation = FakeCloudFormation([changes])
        with mock.patch.dict(os.environ, {"BROKER_MODE": "apply"}, clear=False):
            result = self.broker.handle(self.apply_event(changes), s3=s3, cloudformation=cloudformation)
        self.assertEqual(result["state"], "execution_started")
        self.assertEqual(len(cloudformation.executed), 1)
        self.assertEqual(cloudformation.drift_request["LogicalResourceIds"], ["RuntimeLogs"])
        self.assertEqual(s3.operation_state(self.operation_id)["state"], "execution_started")

    def test_accepted_claim_resumes_after_crash_and_existing_change_set(self) -> None:
        changes = [safe_change()]
        s3 = self.ready_s3(changes)
        cloudformation = FakeCloudFormation([changes])
        event = self.apply_event(changes)
        with mock.patch.dict(os.environ, {"BROKER_MODE": "apply"}, clear=False):
            request = self.broker._validate_template_request(event, "apply")
            accepted = {
                "schema_version": "1",
                "operation_id": self.operation_id,
                "state": "accepted",
                "change_set_name": self.broker._change_set_name(request),
                "expected_plan_digest": event["expected_plan_digest"],
                "template_key": request["key"],
                "template_version_id": request["version_id"],
                "template_sha256": request["template_sha256"],
                "commit": self.commit,
                "created_at_epoch": int(time.time()),
            }
            self.broker._write_operation(s3, self.operation_id, accepted, claim=True)
            cloudformation.create_change_set(
                StackName="ai-quant-lab", ChangeSetName=accepted["change_set_name"], Description="placeholder"
            )
            cloudformation.created["Description"] = (
                f"broker commit={self.commit} run=12 attempt=1 mode=apply"
            )
            result = self.broker.handle(event, s3=s3, cloudformation=cloudformation)
        self.assertEqual(result["state"], "execution_started")
        self.assertEqual(cloudformation.create_calls, 2)
        self.assertEqual(len(cloudformation.executed), 1)

    def test_duplicate_delivery_does_not_execute_twice(self) -> None:
        changes = [safe_change()]
        s3 = self.ready_s3(changes)
        cloudformation = FakeCloudFormation([changes])
        event = self.apply_event(changes)
        with mock.patch.dict(os.environ, {"BROKER_MODE": "apply"}, clear=False):
            first = self.broker.handle(event, s3=s3, cloudformation=cloudformation)
            second = self.broker.handle(event, s3=s3, cloudformation=cloudformation)
        self.assertEqual(first["state"], "execution_started")
        self.assertEqual(second["state"], "execution_started")
        self.assertEqual(len(cloudformation.executed), 1)

    def test_ambiguous_execute_response_is_retried_by_same_identity(self) -> None:
        changes = [safe_change()]
        s3 = self.ready_s3(changes)
        cloudformation = FakeCloudFormation([changes], execute_raises=True)
        event = self.apply_event(changes)
        with mock.patch.dict(os.environ, {"BROKER_MODE": "apply"}, clear=False):
            with self.assertRaises(self.broker.ExecutionUnknown):
                self.broker.handle(event, s3=s3, cloudformation=cloudformation)
        self.assertEqual(s3.operation_state(self.operation_id)["state"], "execution_unknown")
        cloudformation.execute_raises = False
        with mock.patch.dict(os.environ, {"BROKER_MODE": "apply"}, clear=False):
            resumed = self.broker.handle(event, s3=s3, cloudformation=cloudformation)
        self.assertEqual(resumed["state"], "execution_started")
        self.assertEqual(len(cloudformation.executed), 2)

    def test_cleanup_failure_is_persisted_and_retried(self) -> None:
        changes = [safe_change()]
        s3 = self.ready_s3(changes, cleanup_fails=True)
        cloudformation = FakeCloudFormation([changes])
        event = self.apply_event(changes)
        with mock.patch.dict(os.environ, {"BROKER_MODE": "apply"}, clear=False):
            with self.assertRaises(self.broker.CleanupPending):
                self.broker.handle(event, s3=s3, cloudformation=cloudformation)
        self.assertTrue(s3.operation_state(self.operation_id)["cleanup_pending"])
        s3.cleanup_fails = False
        with mock.patch.dict(os.environ, {"BROKER_MODE": "apply"}, clear=False):
            resumed = self.broker.handle(event, s3=s3, cloudformation=cloudformation)
        self.assertNotIn("cleanup_pending", s3.operation_state(self.operation_id))
        self.assertEqual(resumed["state"], "execution_started")

    def test_crash_before_cleanup_is_retried_before_any_execution(self) -> None:
        changes = [safe_change()]
        s3 = self.ready_s3(changes, cleanup_crashes=True)
        cloudformation = FakeCloudFormation([changes])
        event = self.apply_event(changes)
        with mock.patch.dict(os.environ, {"BROKER_MODE": "apply"}, clear=False):
            with self.assertRaises(SystemExit):
                self.broker.handle(event, s3=s3, cloudformation=cloudformation)
        crashed = s3.operation_state(self.operation_id)
        self.assertEqual(crashed["state"], "ready_to_execute")
        self.assertTrue(crashed["cleanup_pending"])
        self.assertEqual(cloudformation.executed, [])

        s3.cleanup_crashes = False
        with mock.patch.dict(os.environ, {"BROKER_MODE": "apply"}, clear=False):
            resumed = self.broker.handle(event, s3=s3, cloudformation=cloudformation)
        self.assertEqual(resumed["state"], "execution_started")
        self.assertEqual(len(cloudformation.executed), 1)
        self.assertNotIn("cleanup_pending", s3.operation_state(self.operation_id))

    def test_dead_letter_marks_operation_and_status_never_reports_success(self) -> None:
        changes = [safe_change()]
        s3 = self.ready_s3(changes)
        cloudformation = FakeCloudFormation([changes])
        event = self.apply_event(changes)
        accepted = {
            "schema_version": "1",
            "operation_id": self.operation_id,
            "state": "accepted",
            "change_set_name": "aiql-infrastructure-test",
            "commit": self.commit,
        }
        self.broker._write_operation(s3, self.operation_id, accepted, claim=True)
        dead_letter = {"Records": [{"eventSource": "aws:sqs", "body": json.dumps(event)}]}
        sns = FakeSNS(s3, self.operation_id)
        with mock.patch.dict(os.environ, {"BROKER_MODE": "failure"}, clear=False):
            failed = self.broker.handle(dead_letter, s3=s3, cloudformation=cloudformation, sns=sns)
        self.assertEqual(failed["state"], "failure_recorded")
        self.assertTrue(s3.operation_state(self.operation_id)["async_retries_exhausted"])
        self.assertTrue(sns.asserted_state["async_retries_exhausted"])
        self.assertEqual(len(sns.published), 1)
        self.assertEqual(sns.published[0]["TopicArn"], os.environ["ALERT_TOPIC_ARN"])
        self.assertIn(self.operation_id, sns.published[0]["Message"])

        cloudformation.execution_status = "EXECUTE_COMPLETE"
        cloudformation.stack_status = "UPDATE_COMPLETE"
        with mock.patch.dict(os.environ, {"BROKER_MODE": "status"}, clear=False):
            status = self.broker.handle(
                {"action": "status", "operation_id": self.operation_id}, s3=s3, cloudformation=cloudformation
            )
        self.assertTrue(status["terminal"])
        self.assertFalse(status["success"])
        self.assertEqual(status["state"], "async_retries_exhausted")
        self.assertTrue(status["async_retries_exhausted"])

    def test_every_exhausted_terminal_status_uses_one_public_state(self) -> None:
        s3 = FakeS3(self.template)
        cloudformation = FakeCloudFormation([[safe_change()]])
        status_event = {"action": "status", "operation_id": self.operation_id}
        base = {
            "schema_version": "1",
            "operation_id": self.operation_id,
            "change_set_name": "aiql-infrastructure-test",
            "async_retries_exhausted": True,
        }
        with mock.patch.dict(os.environ, {"BROKER_MODE": "status"}, clear=False):
            for prior_state in ("failed", "rejected"):
                with self.subTest(prior_state=prior_state):
                    self.broker._write_operation(s3, self.operation_id, {**base, "state": prior_state})
                    result = self.broker.handle(status_event, s3=s3, cloudformation=cloudformation)
                    self.assertEqual(result["state"], "async_retries_exhausted")
                    self.assertEqual(result["prior_state"], prior_state)
                    self.assertTrue(result["terminal"])
                    self.assertFalse(result["success"])

            self.broker._write_operation(s3, self.operation_id, {**base, "state": "accepted"})
            cloudformation.execution_status = "OBSOLETE"
            obsolete = self.broker.handle(status_event, s3=s3, cloudformation=cloudformation)
        self.assertEqual(obsolete["state"], "async_retries_exhausted")
        self.assertEqual(obsolete["prior_state"], "obsolete")
        self.assertTrue(obsolete["terminal"])
        self.assertFalse(obsolete["success"])

    def test_stale_or_mismatched_aws_preview_and_sensitive_change_are_rejected(self) -> None:
        changes = [safe_change()]
        for mutation in ("stale", "digest", "sensitive"):
            with self.subTest(mutation=mutation):
                candidate = [sensitive_change()] if mutation == "sensitive" else changes
                s3 = self.ready_s3(candidate)
                if mutation == "stale":
                    s3.seed_preview(
                        self.operation_id,
                        self.commit,
                        self.sha,
                        self.broker._plan_digest(candidate),
                        epoch=int(time.time()) - 7201,
                    )
                event = self.apply_event(candidate)
                if mutation == "digest":
                    event["expected_plan_digest"] = "0" * 64
                cloudformation = FakeCloudFormation([candidate])
                with mock.patch.dict(os.environ, {"BROKER_MODE": "apply"}, clear=False):
                    result = self.broker.handle(event, s3=s3, cloudformation=cloudformation)
                self.assertEqual(result["state"], "rejected")
                self.assertEqual(cloudformation.executed, [])

    def test_status_success_cleanup_and_obsolete_are_distinct(self) -> None:
        changes = [safe_change()]
        s3 = self.ready_s3(changes)
        cloudformation = FakeCloudFormation([changes])
        with mock.patch.dict(os.environ, {"BROKER_MODE": "apply"}, clear=False):
            self.broker.handle(self.apply_event(changes), s3=s3, cloudformation=cloudformation)
        cloudformation.execution_status = "EXECUTE_COMPLETE"
        cloudformation.stack_status = "UPDATE_COMPLETE"
        status_event = {"action": "status", "operation_id": self.operation_id}
        with mock.patch.dict(os.environ, {"BROKER_MODE": "status"}, clear=False):
            success = self.broker.handle(status_event, s3=s3, cloudformation=cloudformation)
            self.assertTrue(success["success"])
            cloudformation.execution_status = "OBSOLETE"
            obsolete = self.broker.handle(status_event, s3=s3, cloudformation=cloudformation)
            self.assertTrue(obsolete["terminal"])
            self.assertFalse(obsolete["success"])

    def test_mode_key_hash_and_persistent_stack_role_fail_closed(self) -> None:
        cloudformation = FakeCloudFormation([[safe_change()]])
        for event in (
            dict(self.event, action="apply"),
            dict(self.event, key="wrong"),
            dict(self.event, template_sha256="0" * 64),
        ):
            with self.assertRaises(self.broker.BrokerRejected):
                self.broker.handle(event, s3=FakeS3(self.template), cloudformation=cloudformation)
        cloudformation.describe_stacks = mock.Mock(
            return_value={"Stacks": [{"RoleARN": "arn:aws:iam::1:role/persistent", "Parameters": []}]}
        )
        with self.assertRaises(self.broker.BrokerRejected):
            self.broker.handle(self.event, s3=FakeS3(self.template), cloudformation=cloudformation)


if __name__ == "__main__":
    unittest.main()
