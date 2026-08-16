#!/usr/bin/env python3
"""AWS-owned broker for bounded automatic CloudFormation changes.

GitHub may upload a versioned template and invoke one exact broker function. It
never receives CloudFormation execution or ordinary service permissions. The
broker independently verifies, recreates, classifies, and (in apply mode only)
executes the exact safe change set.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from typing import Any

from classify_infrastructure_change import classify_changes


HEX_SHA256 = re.compile(r"^[0-9a-f]{64}$")
HEX_COMMIT = re.compile(r"^[0-9a-f]{40}$")
POSITIVE_INTEGER = re.compile(r"^[1-9][0-9]*$")
SUCCESS_STACK_STATUSES = {"UPDATE_COMPLETE"}
TERMINAL_FAILURE_SUFFIXES = ("_FAILED", "ROLLBACK_COMPLETE", "ROLLBACK_FAILED")


class BrokerRejected(RuntimeError):
    """A request failed the broker's immutable safety contract."""


def _required_environment(name: str) -> str:
    value = os.environ.get(name, "")
    if not value:
        raise BrokerRejected(f"missing broker environment {name}")
    return value


def _plan_digest(changes: list[dict]) -> str:
    canonical = json.dumps(
        [change.get("ResourceChange") or {} for change in changes],
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _validate_template_request(event: dict[str, Any], mode: str) -> dict[str, str]:
    bucket = _required_environment("ARTIFACT_BUCKET")
    prefix = _required_environment("ARTIFACT_PREFIX")
    expected_action = "preview" if mode == "preview" else "apply"
    if event.get("action") != expected_action:
        raise BrokerRejected(f"{mode} broker cannot perform {event.get('action')!r}")

    commit = str(event.get("commit") or "")
    run_id = str(event.get("run_id") or "")
    run_attempt = str(event.get("run_attempt") or "")
    if not HEX_COMMIT.fullmatch(commit):
        raise BrokerRejected("commit must be an exact 40-character Git SHA")
    if not POSITIVE_INTEGER.fullmatch(run_id) or not POSITIVE_INTEGER.fullmatch(run_attempt):
        raise BrokerRejected("run identity is invalid")
    expected_key = f"{prefix}{commit}/{run_id}-{run_attempt}/{expected_action}-template.yaml"
    if event.get("bucket") != bucket or event.get("key") != expected_key:
        raise BrokerRejected("artifact bucket or key is outside the broker boundary")
    version_id = str(event.get("version_id") or "")
    template_sha256 = str(event.get("template_sha256") or "")
    if not version_id or version_id == "null":
        raise BrokerRejected("an exact S3 object version is required")
    if not HEX_SHA256.fullmatch(template_sha256):
        raise BrokerRejected("template SHA-256 is invalid")
    return {
        "bucket": bucket,
        "key": expected_key,
        "version_id": version_id,
        "template_sha256": template_sha256,
        "commit": commit,
        "run_id": run_id,
        "run_attempt": run_attempt,
    }


def _load_exact_template(s3, request: dict[str, str]) -> str:
    response = s3.get_object(
        Bucket=request["bucket"],
        Key=request["key"],
        VersionId=request["version_id"],
    )
    body = response["Body"].read()
    if hashlib.sha256(body).hexdigest() != request["template_sha256"]:
        raise BrokerRejected("uploaded template SHA-256 does not match the request")
    return s3.generate_presigned_url(
        "get_object",
        Params={
            "Bucket": request["bucket"],
            "Key": request["key"],
            "VersionId": request["version_id"],
        },
        ExpiresIn=900,
    )


def _stack_snapshot(cloudformation) -> dict:
    stack_name = _required_environment("MAIN_STACK_NAME")
    response = cloudformation.describe_stacks(StackName=stack_name)
    stacks = response.get("Stacks") or []
    if len(stacks) != 1:
        raise BrokerRejected("main stack identity is ambiguous")
    stack = stacks[0]
    if stack.get("RoleARN"):
        raise BrokerRejected("main stack has a persistent CloudFormation service role")
    return stack


def _create_change_set(cloudformation, request: dict[str, str], template_url: str) -> tuple[str, dict]:
    stack_name = _required_environment("MAIN_STACK_NAME")
    stack = _stack_snapshot(cloudformation)
    parameters = [
        {"ParameterKey": parameter["ParameterKey"], "UsePreviousValue": True}
        for parameter in stack.get("Parameters") or []
    ]
    name = (
        f"aiql-infrastructure-{request['commit'][:12]}-"
        f"{request['run_id']}-{request['run_attempt']}-{os.environ['BROKER_MODE']}"
    )
    description = (
        f"broker commit={request['commit']} run={request['run_id']} "
        f"attempt={request['run_attempt']} mode={os.environ['BROKER_MODE']}"
    )
    response = cloudformation.create_change_set(
        StackName=stack_name,
        ChangeSetName=name,
        ChangeSetType="UPDATE",
        Description=description,
        TemplateURL=template_url,
        Parameters=parameters,
        Capabilities=["CAPABILITY_NAMED_IAM"],
        IncludeNestedStacks=False,
    )
    change_set_id = response["Id"]
    try:
        cloudformation.get_waiter("change_set_create_complete").wait(
            StackName=stack_name,
            ChangeSetName=change_set_id,
            WaiterConfig={"Delay": 5, "MaxAttempts": 60},
        )
    except Exception as error:
        failed = cloudformation.describe_change_set(StackName=stack_name, ChangeSetName=change_set_id)
        reason = str(failed.get("StatusReason") or "")
        if failed.get("Status") == "FAILED" and (
            "didn't contain changes" in reason or "No updates are to be performed" in reason
        ):
            return change_set_id, {"Changes": [], "Status": "NO_CHANGES"}
        raise BrokerRejected(f"change set creation failed: {reason or type(error).__name__}") from error
    plan = cloudformation.describe_change_set(
        StackName=stack_name,
        ChangeSetName=change_set_id,
        IncludePropertyValues=True,
    )
    return change_set_id, plan


def _require_in_sync(cloudformation, logical_ids: list[str]) -> None:
    if not logical_ids:
        return
    detection = cloudformation.detect_stack_drift(
        StackName=_required_environment("MAIN_STACK_NAME"),
        LogicalResourceIds=logical_ids,
    )
    detection_id = detection["StackDriftDetectionId"]
    for _attempt in range(60):
        state = cloudformation.describe_stack_drift_detection_status(StackDriftDetectionId=detection_id)
        status = state.get("DetectionStatus")
        if status == "DETECTION_COMPLETE":
            if state.get("StackDriftStatus") != "IN_SYNC":
                raise BrokerRejected("modified resources are not IN_SYNC")
            return
        if status != "DETECTION_IN_PROGRESS":
            raise BrokerRejected("drift detection failed closed")
        time.sleep(5)
    raise BrokerRejected("drift detection timed out")


def _status(cloudformation, event: dict[str, Any]) -> dict:
    stack = _stack_snapshot(cloudformation)
    operation_id = str(event.get("operation_id") or "")
    if not operation_id:
        raise BrokerRejected("status requires the exact broker operation identity")
    change_set = cloudformation.describe_change_set(
        StackName=_required_environment("MAIN_STACK_NAME"),
        ChangeSetName=operation_id,
    )
    if change_set.get("StackId") != stack.get("StackId"):
        raise BrokerRejected("operation does not belong to the main stack")
    status = str(stack.get("StackStatus") or "UNKNOWN")
    execution_status = str(change_set.get("ExecutionStatus") or "UNKNOWN")
    terminal = (
        execution_status in {"EXECUTE_COMPLETE", "OBSOLETE"}
        and not status.endswith("_IN_PROGRESS")
        and status not in {"REVIEW_IN_PROGRESS"}
    )
    success = terminal and status in SUCCESS_STACK_STATUSES
    if terminal and not success and not status.endswith(TERMINAL_FAILURE_SUFFIXES):
        success = False
    return {
        "schema_version": "1",
        "state": "stack_status",
        "stack_status": status,
        "execution_status": execution_status,
        "terminal": terminal,
        "success": success,
        "transaction_authority": False,
        "live_effect": "none",
    }


def handle(event: dict[str, Any], *, s3=None, cloudformation=None) -> dict:
    if not isinstance(event, dict):
        raise BrokerRejected("event must be an object")
    mode = _required_environment("BROKER_MODE")
    if mode not in {"preview", "apply"}:
        raise BrokerRejected("broker mode is invalid")
    if s3 is None or cloudformation is None:
        import boto3

        s3 = s3 or boto3.client("s3")
        cloudformation = cloudformation or boto3.client("cloudformation")
    if event.get("action") == "status":
        if mode != "apply":
            raise BrokerRejected("status is available only through the apply broker")
        return _status(cloudformation, event)

    request = _validate_template_request(event, mode)
    change_set_id: str | None = None
    executed = False
    try:
        template_url = _load_exact_template(s3, request)
        change_set_id, plan = _create_change_set(cloudformation, request, template_url)
        changes = plan.get("Changes") or []
        classification = classify_changes(changes)
        digest = _plan_digest(changes)
        result = {
            "schema_version": "1",
            "state": "preview_complete",
            "classification": classification["classification"],
            "has_changes": classification["has_changes"],
            "auto_apply": classification["auto_apply"],
            "modified_logical_ids": classification["modified_logical_ids"],
            "reasons": classification["reasons"],
            "plan_digest": digest,
            "changes": changes,
            "transaction_authority": False,
            "live_effect": "none",
        }
        if mode == "preview":
            return result
        if not classification["auto_apply"]:
            raise BrokerRejected("AWS broker rejected a non-automatic change set")
        expected_digest = str(event.get("expected_plan_digest") or "")
        if not HEX_SHA256.fullmatch(expected_digest) or digest != expected_digest:
            raise BrokerRejected("apply change set does not match the AWS preview")
        _require_in_sync(cloudformation, classification["modified_logical_ids"])
        cloudformation.execute_change_set(
            StackName=_required_environment("MAIN_STACK_NAME"),
            ChangeSetName=change_set_id,
            ClientRequestToken=f"infra-{request['run_id']}-{request['run_attempt']}",
        )
        executed = True
        result.update({"state": "execution_started", "change_set_id": change_set_id})
        return result
    finally:
        try:
            s3.delete_object(
                Bucket=request["bucket"],
                Key=request["key"],
                VersionId=request["version_id"],
            )
        finally:
            if change_set_id and not executed:
                try:
                    cloudformation.delete_change_set(
                        StackName=_required_environment("MAIN_STACK_NAME"),
                        ChangeSetName=change_set_id,
                    )
                except Exception:
                    pass


def lambda_handler(event, _context):
    return handle(event)
