#!/usr/bin/env python3
"""AWS-owned broker for bounded automatic CloudFormation changes."""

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
OPERATION_ID = re.compile(r"^[0-9a-f]{40}-[1-9][0-9]*-[1-9][0-9]*$")
SUCCESS_STACK_STATUSES = {"UPDATE_COMPLETE"}
FAILED_OPERATION_STATES = {"rejected", "failed"}


class BrokerRejected(RuntimeError):
    """A request failed the broker's immutable safety contract."""


def _required_environment(name: str) -> str:
    value = os.environ.get(name, "")
    if not value:
        raise BrokerRejected(f"missing broker environment {name}")
    return value


def _canonical_changes(changes: list[dict]) -> list[dict]:
    return sorted(
        changes,
        key=lambda change: json.dumps(change.get("ResourceChange") or {}, sort_keys=True, separators=(",", ":")),
    )


def _plan_digest(changes: list[dict]) -> str:
    canonical = json.dumps(
        [change.get("ResourceChange") or {} for change in _canonical_changes(changes)],
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _operation_id(commit: str, run_id: str, run_attempt: str) -> str:
    return f"{commit}-{run_id}-{run_attempt}"


def _operation_key(operation_id: str) -> str:
    if not OPERATION_ID.fullmatch(operation_id):
        raise BrokerRejected("operation identity is invalid")
    return f"cloudformation/infrastructure-operation/{operation_id}.json"


def _change_set_name(request: dict[str, str]) -> str:
    return (
        f"aiql-infrastructure-{request['commit'][:12]}-"
        f"{request['run_id']}-{request['run_attempt']}-{os.environ['BROKER_MODE']}"
    )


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
    request = {
        "bucket": bucket,
        "key": expected_key,
        "version_id": version_id,
        "template_sha256": template_sha256,
        "commit": commit,
        "run_id": run_id,
        "run_attempt": run_attempt,
    }
    if mode == "apply":
        operation_id = _operation_id(commit, run_id, run_attempt)
        if event.get("operation_id") != operation_id:
            raise BrokerRejected("apply operation identity does not match the exact run")
        previewed_at_epoch = event.get("previewed_at_epoch")
        if not isinstance(previewed_at_epoch, int):
            raise BrokerRejected("AWS preview time is missing")
        now = int(time.time())
        if previewed_at_epoch > now or now - previewed_at_epoch > 7200:
            raise BrokerRejected("AWS preview is stale or from the future")
        request["operation_id"] = operation_id
        request["previewed_at_epoch"] = str(previewed_at_epoch)
    return request


def _write_operation(s3, operation_id: str, document: dict[str, Any], *, claim: bool = False) -> bool:
    body = json.dumps(document, sort_keys=True, separators=(",", ":")).encode("utf-8")
    request = {
        "Bucket": _required_environment("ARTIFACT_BUCKET"),
        "Key": _operation_key(operation_id),
        "Body": body,
        "ContentType": "application/json",
        "ServerSideEncryption": "AES256",
    }
    if claim:
        request["IfNoneMatch"] = "*"
    try:
        s3.put_object(**request)
    except Exception as error:
        code = str(getattr(error, "response", {}).get("Error", {}).get("Code", ""))
        if claim and code in {"PreconditionFailed", "ConditionalRequestConflict", "412", "409"}:
            return False
        raise
    return True


def _read_operation(s3, operation_id: str) -> dict[str, Any] | None:
    try:
        response = s3.get_object(
            Bucket=_required_environment("ARTIFACT_BUCKET"),
            Key=_operation_key(operation_id),
        )
    except Exception as error:
        code = str(getattr(error, "response", {}).get("Error", {}).get("Code", ""))
        if code in {"NoSuchKey", "NoSuchObject", "404"}:
            return None
        raise
    document = json.loads(response["Body"].read())
    if not isinstance(document, dict) or document.get("operation_id") != operation_id:
        raise BrokerRejected("operation state is invalid")
    return document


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
        Params={"Bucket": request["bucket"], "Key": request["key"], "VersionId": request["version_id"]},
        ExpiresIn=900,
    )


def _stack_snapshot(cloudformation) -> dict:
    response = cloudformation.describe_stacks(StackName=_required_environment("MAIN_STACK_NAME"))
    stacks = response.get("Stacks") or []
    if len(stacks) != 1:
        raise BrokerRejected("main stack identity is ambiguous")
    stack = stacks[0]
    if stack.get("RoleARN"):
        raise BrokerRejected("main stack has a persistent CloudFormation service role")
    return stack


def _describe_all_change_set(cloudformation, change_set_id: str) -> dict:
    stack_name = _required_environment("MAIN_STACK_NAME")
    changes: list[dict] = []
    token: str | None = None
    seen_tokens: set[str] = set()
    first_page: dict | None = None
    for _page_number in range(100):
        request: dict[str, Any] = {
            "StackName": stack_name,
            "ChangeSetName": change_set_id,
            "IncludePropertyValues": True,
        }
        if token:
            request["NextToken"] = token
        page = cloudformation.describe_change_set(**request)
        if first_page is None:
            first_page = dict(page)
        changes.extend(page.get("Changes") or [])
        next_token = page.get("NextToken")
        if not next_token:
            result = first_page or {}
            result.pop("NextToken", None)
            result["Changes"] = _canonical_changes(changes)
            return result
        token = str(next_token)
        if token in seen_tokens:
            raise BrokerRejected("change set pagination token repeated")
        seen_tokens.add(token)
    raise BrokerRejected("change set has too many pages")


def _create_change_set(cloudformation, request: dict[str, str], template_url: str) -> tuple[str, dict]:
    stack_name = _required_environment("MAIN_STACK_NAME")
    stack = _stack_snapshot(cloudformation)
    parameters = [
        {"ParameterKey": parameter["ParameterKey"], "UsePreviousValue": True}
        for parameter in stack.get("Parameters") or []
    ]
    name = _change_set_name(request)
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
    return change_set_id, _describe_all_change_set(cloudformation, change_set_id)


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


def _status(s3, cloudformation, event: dict[str, Any]) -> dict:
    operation_id = str(event.get("operation_id") or "")
    _operation_key(operation_id)
    operation = _read_operation(s3, operation_id)
    base = {
        "schema_version": "1",
        "operation_id": operation_id,
        "transaction_authority": False,
        "live_effect": "none",
    }
    if operation is None:
        return {**base, "state": "not_created", "terminal": False, "success": False}
    if operation.get("state") in FAILED_OPERATION_STATES:
        return {
            **base,
            "state": operation["state"],
            "terminal": True,
            "success": False,
            "reason": operation.get("reason", "broker failed closed"),
        }

    stack = _stack_snapshot(cloudformation)
    try:
        change_set = cloudformation.describe_change_set(
            StackName=_required_environment("MAIN_STACK_NAME"),
            ChangeSetName=str(operation["change_set_name"]),
        )
    except Exception as error:
        response = getattr(error, "response", {})
        code = str(response.get("Error", {}).get("Code", ""))
        message = str(response.get("Error", {}).get("Message", error))
        if code == "ValidationError" and "does not exist" in message:
            return {**base, "state": str(operation.get("state") or "accepted"), "terminal": False, "success": False}
        raise
    if change_set.get("StackId") != stack.get("StackId"):
        raise BrokerRejected("operation does not belong to the main stack")
    stack_status = str(stack.get("StackStatus") or "UNKNOWN")
    execution_status = str(change_set.get("ExecutionStatus") or "UNKNOWN")
    if execution_status == "OBSOLETE":
        return {
            **base,
            "state": "obsolete",
            "stack_status": stack_status,
            "execution_status": execution_status,
            "terminal": True,
            "success": False,
        }
    terminal = execution_status == "EXECUTE_COMPLETE" and not stack_status.endswith("_IN_PROGRESS")
    success = terminal and stack_status in SUCCESS_STACK_STATUSES
    return {
        **base,
        "state": "complete" if terminal else "execution_pending",
        "stack_status": stack_status,
        "execution_status": execution_status,
        "terminal": terminal,
        "success": success,
    }


def _preview(request: dict[str, str], s3, cloudformation) -> dict:
    change_set_id: str | None = None
    try:
        template_url = _load_exact_template(s3, request)
        change_set_id, plan = _create_change_set(cloudformation, request, template_url)
        changes = plan.get("Changes") or []
        classification = classify_changes(changes)
        return {
            "schema_version": "1",
            "state": "preview_complete",
            "classification": classification["classification"],
            "has_changes": classification["has_changes"],
            "auto_apply": classification["auto_apply"],
            "modified_logical_ids": classification["modified_logical_ids"],
            "reasons": classification["reasons"],
            "plan_digest": _plan_digest(changes),
            "changes": _canonical_changes(changes),
            "previewed_at_epoch": int(time.time()),
            "transaction_authority": False,
            "live_effect": "none",
        }
    finally:
        try:
            s3.delete_object(Bucket=request["bucket"], Key=request["key"], VersionId=request["version_id"])
        finally:
            if change_set_id:
                try:
                    cloudformation.delete_change_set(
                        StackName=_required_environment("MAIN_STACK_NAME"),
                        ChangeSetName=change_set_id,
                    )
                except Exception:
                    pass


def _apply(event: dict[str, Any], request: dict[str, str], s3, cloudformation) -> dict:
    operation_id = request["operation_id"]
    expected_digest = str(event.get("expected_plan_digest") or "")
    accepted = {
        "schema_version": "1",
        "operation_id": operation_id,
        "state": "accepted",
        "change_set_name": _change_set_name(request),
        "expected_plan_digest": expected_digest,
        "commit": request["commit"],
        "created_at_epoch": int(time.time()),
    }
    if not _write_operation(s3, operation_id, accepted, claim=True):
        existing = _read_operation(s3, operation_id)
        if not existing or existing.get("commit") != request["commit"] or existing.get("expected_plan_digest") != expected_digest:
            raise BrokerRejected("operation identity was already claimed by a different request")
        return {**existing, "transaction_authority": False, "live_effect": "none"}
    change_set_id: str | None = None
    executed = False
    execution_requested = False
    try:
        template_url = _load_exact_template(s3, request)
        change_set_id, plan = _create_change_set(cloudformation, request, template_url)
        changes = plan.get("Changes") or []
        classification = classify_changes(changes)
        digest = _plan_digest(changes)
        if not classification["auto_apply"]:
            raise BrokerRejected("AWS broker rejected a non-automatic change set")
        if not HEX_SHA256.fullmatch(expected_digest) or digest != expected_digest:
            raise BrokerRejected("apply change set does not match the AWS preview")
        _require_in_sync(cloudformation, classification["modified_logical_ids"])
        requested = {**accepted, "state": "execution_requested", "change_set_id": change_set_id, "plan_digest": digest}
        _write_operation(s3, operation_id, requested)
        execution_requested = True
        cloudformation.execute_change_set(
            StackName=_required_environment("MAIN_STACK_NAME"),
            ChangeSetName=change_set_id,
            ClientRequestToken=f"infra-{request['run_id']}-{request['run_attempt']}",
        )
        executed = True
        started = {**accepted, "state": "execution_started", "change_set_id": change_set_id, "plan_digest": digest}
        try:
            _write_operation(s3, operation_id, started)
        except Exception:
            pass
        return {**started, "transaction_authority": False, "live_effect": "none"}
    except Exception as error:
        state = "execution_unknown" if execution_requested else ("rejected" if isinstance(error, BrokerRejected) else "failed")
        failed = {**accepted, "state": state, "reason": str(error) or type(error).__name__}
        _write_operation(s3, operation_id, failed)
        return {**failed, "terminal": True, "success": False, "transaction_authority": False, "live_effect": "none"}
    finally:
        try:
            s3.delete_object(Bucket=request["bucket"], Key=request["key"], VersionId=request["version_id"])
        except Exception:
            pass
        if change_set_id and not executed and not execution_requested:
            try:
                cloudformation.delete_change_set(
                    StackName=_required_environment("MAIN_STACK_NAME"),
                    ChangeSetName=change_set_id,
                )
            except Exception:
                pass


def handle(event: dict[str, Any], *, s3=None, cloudformation=None) -> dict:
    if not isinstance(event, dict):
        raise BrokerRejected("event must be an object")
    mode = _required_environment("BROKER_MODE")
    if mode not in {"preview", "apply", "status"}:
        raise BrokerRejected("broker mode is invalid")
    if s3 is None or cloudformation is None:
        import boto3

        s3 = s3 or boto3.client("s3")
        cloudformation = cloudformation or boto3.client("cloudformation")
    if mode == "status":
        if event.get("action") != "status":
            raise BrokerRejected("status broker is read only")
        return _status(s3, cloudformation, event)
    request = _validate_template_request(event, mode)
    if mode == "preview":
        return _preview(request, s3, cloudformation)
    return _apply(event, request, s3, cloudformation)


def lambda_handler(event, _context):
    return handle(event)
