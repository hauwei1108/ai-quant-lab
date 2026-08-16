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


class ExecutionUnknown(RuntimeError):
    """ExecuteChangeSet response was ambiguous and must be retried by identity."""


class CleanupPending(RuntimeError):
    """The exact temporary template still needs deletion."""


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


def _preview_key(operation_id: str) -> str:
    if not OPERATION_ID.fullmatch(operation_id):
        raise BrokerRejected("preview identity is invalid")
    return f"cloudformation/infrastructure-preview/{operation_id}.json"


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
        request["operation_id"] = operation_id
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


def _write_preview(s3, operation_id: str, document: dict[str, Any]) -> None:
    s3.put_object(
        Bucket=_required_environment("ARTIFACT_BUCKET"),
        Key=_preview_key(operation_id),
        Body=json.dumps(document, sort_keys=True, separators=(",", ":")).encode("utf-8"),
        ContentType="application/json",
        ServerSideEncryption="AES256",
    )


def _read_preview(s3, operation_id: str) -> dict[str, Any]:
    response = s3.get_object(
        Bucket=_required_environment("ARTIFACT_BUCKET"),
        Key=_preview_key(operation_id),
    )
    document = json.loads(response["Body"].read())
    if not isinstance(document, dict) or document.get("operation_id") != operation_id:
        raise BrokerRejected("AWS preview record is invalid")
    previewed_at = document.get("previewed_at_epoch")
    now = int(time.time())
    if not isinstance(previewed_at, int) or previewed_at > now or now - previewed_at > 7200:
        raise BrokerRejected("AWS preview record is stale or from the future")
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
    try:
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
    except Exception as error:
        code = str(getattr(error, "response", {}).get("Error", {}).get("Code", ""))
        if code not in {"AlreadyExistsException", "AlreadyExists"}:
            raise
        change_set_id = name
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
    plan = _describe_all_change_set(cloudformation, change_set_id)
    if plan.get("Description") != description:
        raise BrokerRejected("existing change set does not match the exact broker operation")
    return str(plan.get("ChangeSetId") or change_set_id), plan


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
    retries_exhausted = bool(operation.get("async_retries_exhausted"))
    if operation.get("state") in FAILED_OPERATION_STATES:
        prior_state = str(operation["state"])
        return {
            **base,
            "state": "async_retries_exhausted" if retries_exhausted else prior_state,
            "terminal": True,
            "success": False,
            "reason": operation.get("reason", "broker failed closed"),
            "cleanup_pending": bool(operation.get("cleanup_pending")),
            "async_retries_exhausted": retries_exhausted,
            **({"prior_state": prior_state} if retries_exhausted else {}),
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
            if operation.get("async_retries_exhausted"):
                return {
                    **base,
                    "state": "async_retries_exhausted",
                    "terminal": True,
                    "success": False,
                    "reason": operation.get("failure_reason", "asynchronous retries were exhausted"),
                    "async_retries_exhausted": True,
                    "prior_state": str(operation.get("state") or "accepted"),
                }
            return {**base, "state": str(operation.get("state") or "accepted"), "terminal": False, "success": False}
        raise
    if change_set.get("StackId") != stack.get("StackId"):
        raise BrokerRejected("operation does not belong to the main stack")
    stack_status = str(stack.get("StackStatus") or "UNKNOWN")
    execution_status = str(change_set.get("ExecutionStatus") or "UNKNOWN")
    if execution_status == "OBSOLETE":
        return {
            **base,
            "state": "async_retries_exhausted" if retries_exhausted else "obsolete",
            "stack_status": stack_status,
            "execution_status": execution_status,
            "terminal": True,
            "success": False,
            "async_retries_exhausted": retries_exhausted,
            **({"prior_state": "obsolete"} if retries_exhausted else {}),
        }
    terminal = execution_status == "EXECUTE_COMPLETE" and not stack_status.endswith("_IN_PROGRESS")
    cleanup_pending = bool(operation.get("cleanup_pending"))
    if retries_exhausted and execution_status not in {"EXECUTE_IN_PROGRESS", "EXECUTE_COMPLETE"}:
        terminal = True
    success = terminal and stack_status in SUCCESS_STACK_STATUSES and not cleanup_pending and not retries_exhausted
    result_state = "async_retries_exhausted" if retries_exhausted and terminal else (
        "complete" if terminal else "execution_pending"
    )
    return {
        **base,
        "state": result_state,
        "stack_status": stack_status,
        "execution_status": execution_status,
        "terminal": terminal,
        "success": success,
        "cleanup_pending": cleanup_pending,
        "async_retries_exhausted": retries_exhausted,
        **(
            {
                "prior_state": "complete"
                if execution_status == "EXECUTE_COMPLETE"
                else str(operation.get("state") or "accepted")
            }
            if retries_exhausted and terminal
            else {}
        ),
    }


def _preview(request: dict[str, str], s3, cloudformation) -> dict:
    change_set_id: str | None = None
    try:
        template_url = _load_exact_template(s3, request)
        change_set_id, plan = _create_change_set(cloudformation, request, template_url)
        changes = plan.get("Changes") or []
        classification = classify_changes(changes)
        result = {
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
        operation_id = _operation_id(request["commit"], request["run_id"], request["run_attempt"])
        _write_preview(
            s3,
            operation_id,
            {
                "schema_version": "1",
                "operation_id": operation_id,
                "commit": request["commit"],
                "template_sha256": request["template_sha256"],
                "plan_digest": result["plan_digest"],
                "classification": result["classification"],
                "auto_apply": result["auto_apply"],
                "previewed_at_epoch": result["previewed_at_epoch"],
            },
        )
        return result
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


def _with_common_result(state: dict[str, Any]) -> dict[str, Any]:
    return {**state, "transaction_authority": False, "live_effect": "none"}


def _cleanup_template(s3, request: dict[str, str], state: dict[str, Any]) -> dict[str, Any]:
    if not state.get("cleanup_pending"):
        raise BrokerRejected("template cleanup must be durably requested before deletion")
    try:
        s3.delete_object(Bucket=request["bucket"], Key=request["key"], VersionId=request["version_id"])
    except Exception as error:
        pending = {**state, "cleanup_pending": True, "cleanup_error": str(error) or type(error).__name__}
        _write_operation(s3, request["operation_id"], pending)
        raise CleanupPending(str(error) or type(error).__name__) from error
    state = {key: value for key, value in state.items() if key not in {"cleanup_pending", "cleanup_error"}}
    _write_operation(s3, request["operation_id"], state)
    return state


def _execute_or_resume(
    request: dict[str, str], state: dict[str, Any], s3, cloudformation, execution_status: str = "AVAILABLE"
) -> dict[str, Any]:
    if state.get("cleanup_pending"):
        raise BrokerRejected("execution is forbidden while template cleanup is pending")
    operation_id = request["operation_id"]
    change_set_id = str(state.get("change_set_id") or state["change_set_name"])
    if execution_status == "OBSOLETE":
        rejected = {**state, "state": "rejected", "reason": "change set became OBSOLETE before execution"}
        _write_operation(s3, operation_id, rejected)
        return rejected
    if execution_status in {"EXECUTE_IN_PROGRESS", "EXECUTE_COMPLETE"}:
        started = {**state, "state": "execution_started"}
        _write_operation(s3, operation_id, started)
        return started
    if execution_status != "AVAILABLE":
        raise BrokerRejected(f"change set execution status is {execution_status!r}")

    requested = {**state, "state": "execution_requested", "change_set_id": change_set_id}
    _write_operation(s3, operation_id, requested)
    try:
        cloudformation.execute_change_set(
            StackName=_required_environment("MAIN_STACK_NAME"),
            ChangeSetName=change_set_id,
            ClientRequestToken=f"infra-{request['run_id']}-{request['run_attempt']}",
        )
    except Exception as error:
        unknown = {**requested, "state": "execution_unknown", "reason": str(error) or type(error).__name__}
        _write_operation(s3, operation_id, unknown)
        raise ExecutionUnknown(str(error) or type(error).__name__) from error
    started = {**requested, "state": "execution_started"}
    _write_operation(s3, operation_id, started)
    return started


def _resume_claimed_operation(
    request: dict[str, str], existing: dict[str, Any], s3, cloudformation
) -> dict[str, Any] | None:
    state = str(existing.get("state") or "")
    if existing.get("cleanup_pending"):
        existing = _cleanup_template(s3, request, existing)
        state = str(existing.get("state") or "")
    if state in {"rejected", "failed", "execution_started"}:
        return existing
    if state not in {"ready_to_execute", "execution_requested", "execution_unknown"}:
        return None
    change_set = cloudformation.describe_change_set(
        StackName=_required_environment("MAIN_STACK_NAME"),
        ChangeSetName=str(existing["change_set_name"]),
    )
    return _execute_or_resume(request, existing, s3, cloudformation, str(change_set.get("ExecutionStatus") or "UNKNOWN"))


def _apply(event: dict[str, Any], request: dict[str, str], s3, cloudformation) -> dict:
    operation_id = request["operation_id"]
    expected_digest = str(event.get("expected_plan_digest") or "")
    accepted = {
        "schema_version": "1",
        "operation_id": operation_id,
        "state": "accepted",
        "change_set_name": _change_set_name(request),
        "expected_plan_digest": expected_digest,
        "template_key": request["key"],
        "template_version_id": request["version_id"],
        "template_sha256": request["template_sha256"],
        "commit": request["commit"],
        "created_at_epoch": int(time.time()),
    }
    claimed = _write_operation(s3, operation_id, accepted, claim=True)
    current = accepted
    if not claimed:
        existing = _read_operation(s3, operation_id)
        identity_fields = ("commit", "expected_plan_digest", "template_key", "template_version_id", "template_sha256")
        if not existing or any(existing.get(field) != accepted[field] for field in identity_fields):
            raise BrokerRejected("operation identity was already claimed by a different request")
        current = existing
        resumed = _resume_claimed_operation(request, existing, s3, cloudformation)
        if resumed is not None:
            return _with_common_result(resumed)

    change_set_id: str | None = None
    try:
        preview = _read_preview(s3, operation_id)
        if (
            preview.get("commit") != request["commit"]
            or preview.get("template_sha256") != request["template_sha256"]
            or preview.get("plan_digest") != expected_digest
            or preview.get("classification") != "automatic_safe"
            or preview.get("auto_apply") is not True
        ):
            raise BrokerRejected("AWS preview record does not match this apply request")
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
        ready = {
            **current,
            "state": "ready_to_execute",
            "change_set_id": change_set_id,
            "plan_digest": digest,
            "cleanup_pending": True,
        }
        _write_operation(s3, operation_id, ready)
        ready = _cleanup_template(s3, request, ready)
        return _with_common_result(
            _execute_or_resume(request, ready, s3, cloudformation, str(plan.get("ExecutionStatus") or "AVAILABLE"))
        )
    except (ExecutionUnknown, CleanupPending):
        raise
    except BrokerRejected as error:
        rejected = {**current, "state": "rejected", "reason": str(error), "cleanup_pending": True}
        _write_operation(s3, operation_id, rejected)
        if change_set_id:
            try:
                cloudformation.delete_change_set(
                    StackName=_required_environment("MAIN_STACK_NAME"), ChangeSetName=change_set_id
                )
            except Exception:
                pass
        return _with_common_result(_cleanup_template(s3, request, rejected))
    except Exception as error:
        retryable = {**current, "state": "accepted", "last_error": str(error) or type(error).__name__}
        _write_operation(s3, operation_id, retryable)
        raise


def _record_async_failure(s3, event: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(event, dict) or event.get("action") != "apply":
        raise BrokerRejected("dead-letter body is not an apply request")
    commit = str(event.get("commit") or "")
    run_id = str(event.get("run_id") or "")
    run_attempt = str(event.get("run_attempt") or "")
    if (
        not HEX_COMMIT.fullmatch(commit)
        or not POSITIVE_INTEGER.fullmatch(run_id)
        or not POSITIVE_INTEGER.fullmatch(run_attempt)
    ):
        raise BrokerRejected("dead-letter operation identity is invalid")
    operation_id = _operation_id(commit, run_id, run_attempt)
    if event.get("operation_id") != operation_id:
        raise BrokerRejected("dead-letter operation identity does not match the request")
    current = _read_operation(s3, operation_id)
    failure = {
        **(current or {"schema_version": "1", "operation_id": operation_id, "state": "failed"}),
        "async_retries_exhausted": True,
        "failure_reason": "asynchronous apply retries were exhausted",
    }
    if current is None:
        failure["reason"] = failure["failure_reason"]
        if not _write_operation(s3, operation_id, failure, claim=True):
            current = _read_operation(s3, operation_id)
            failure = {
                **(current or failure),
                "async_retries_exhausted": True,
                "failure_reason": failure["failure_reason"],
            }
            _write_operation(s3, operation_id, failure)
    else:
        _write_operation(s3, operation_id, failure)
    return failure


def _failure(event: dict[str, Any], s3, sns) -> dict[str, Any]:
    records = event.get("Records")
    if not isinstance(records, list) or not records:
        raise BrokerRejected("dead-letter event has no records")
    operations = []
    for record in records:
        if not isinstance(record, dict) or record.get("eventSource") != "aws:sqs":
            raise BrokerRejected("dead-letter event source is invalid")
        try:
            body = json.loads(str(record.get("body") or ""))
        except json.JSONDecodeError as error:
            raise BrokerRejected("dead-letter body is invalid JSON") from error
        operation_id = _record_async_failure(s3, body)["operation_id"]
        response = sns.publish(
            TopicArn=_required_environment("ALERT_TOPIC_ARN"),
            Subject="AI Quant Lab infrastructure apply failed",
            Message=json.dumps(
                {
                    "schema_version": "1",
                    "operation_id": operation_id,
                    "state": "async_retries_exhausted",
                    "main_stack_name": _required_environment("MAIN_STACK_NAME"),
                    "transaction_authority": False,
                    "live_effect": "none",
                },
                sort_keys=True,
                separators=(",", ":"),
            ),
        )
        if not response.get("MessageId"):
            raise BrokerRejected("terminal failure alert was not accepted by SNS")
        operations.append(operation_id)
    return {
        "schema_version": "1",
        "state": "failure_recorded",
        "operations": operations,
        "transaction_authority": False,
        "live_effect": "none",
    }


def handle(event: dict[str, Any], *, s3=None, cloudformation=None, sns=None) -> dict:
    if not isinstance(event, dict):
        raise BrokerRejected("event must be an object")
    mode = _required_environment("BROKER_MODE")
    if mode not in {"preview", "apply", "status", "failure"}:
        raise BrokerRejected("broker mode is invalid")
    if s3 is None or cloudformation is None or (mode == "failure" and sns is None):
        import boto3

        s3 = s3 or boto3.client("s3")
        cloudformation = cloudformation or boto3.client("cloudformation")
        if mode == "failure":
            sns = sns or boto3.client("sns")
    if mode == "status":
        if event.get("action") != "status":
            raise BrokerRejected("status broker is read only")
        return _status(s3, cloudformation, event)
    if mode == "failure":
        return _failure(event, s3, sns)
    request = _validate_template_request(event, mode)
    if mode == "preview":
        return _preview(request, s3, cloudformation)
    return _apply(event, request, s3, cloudformation)


def lambda_handler(event, _context):
    return handle(event)
