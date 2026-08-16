#!/usr/bin/env python3
"""Classify CloudFormation change-set output for unattended deployment.

The automatic lane is deliberately conservative. Unknown resource types,
destructive actions, replacements, security/identity resources, host-command
resources, and runtime/permission properties require the separate human path.
"""

from __future__ import annotations

import argparse
import json
import pathlib
from collections.abc import Iterable


SUPPORTED_RESOURCE_PROPERTIES = {
    "AWS::CloudWatch::Alarm": {
        "ActionsEnabled",
        "AlarmDescription",
        "ComparisonOperator",
        "DatapointsToAlarm",
        "Dimensions",
        "EvaluateLowSampleCountPercentile",
        "EvaluationPeriods",
        "ExtendedStatistic",
        "MetricName",
        "Metrics",
        "Namespace",
        "Period",
        "Statistic",
        "Tags",
        "Threshold",
        "ThresholdMetricId",
        "TreatMissingData",
        "Unit",
    },
    "AWS::EC2::EIP": {"Domain", "Tags"},
    "AWS::EC2::InternetGateway": {"Tags"},
    "AWS::EC2::RouteTable": {"Tags", "VpcId"},
    "AWS::EC2::Subnet": {"AvailabilityZone", "CidrBlock", "Tags", "VpcId"},
    "AWS::EC2::VPC": {"CidrBlock", "EnableDnsHostnames", "EnableDnsSupport", "Tags"},
    "AWS::EC2::Volume": {"AvailabilityZone", "Encrypted", "Iops", "Size", "Tags", "Throughput", "VolumeType"},
    "AWS::ECR::Repository": {"ImageScanningConfiguration", "ImageTagMutability", "RepositoryName", "Tags"},
    "AWS::Logs::LogGroup": {"LogGroupName", "RetentionInDays", "Tags"},
    "AWS::S3::Bucket": {"BucketName", "Tags"},
    "AWS::SNS::Subscription": {"FilterPolicy", "FilterPolicyScope", "RawMessageDelivery"},
    "AWS::SNS::Topic": {"DisplayName", "Tags", "TracingConfig"},
}

SUPPORTED_EMPTY_ADD_RESOURCE_TYPES = {
    "AWS::EC2::EIP",
    "AWS::EC2::InternetGateway",
    "AWS::ECR::Repository",
    "AWS::Logs::LogGroup",
    "AWS::S3::Bucket",
    "AWS::SNS::Topic",
}

SENSITIVE_RESOURCE_PREFIXES = (
    "AWS::IAM::",
    "AWS::KMS::",
    "AWS::SecretsManager::",
    "AWS::SSM::",
)

SENSITIVE_RESOURCE_TYPES = {
    "AWS::EC2::Instance",
    "AWS::EC2::SecurityGroup",
    "AWS::EC2::SecurityGroupEgress",
    "AWS::EC2::SecurityGroupIngress",
    "AWS::ECR::RepositoryPolicy",
    "AWS::S3::BucketPolicy",
    "AWS::SNS::TopicPolicy",
}

def _add_property_names(resource_change: dict) -> tuple[list[str], list[str]]:
    reasons: list[str] = []
    encoded_context = resource_change.get("AfterContext")
    if not isinstance(encoded_context, str) or not encoded_context:
        return [], ["add AfterContext is missing"]
    try:
        context = json.loads(encoded_context)
    except (TypeError, ValueError):
        return [], ["add AfterContext is invalid JSON"]
    if not isinstance(context, dict):
        return [], ["add AfterContext is not an object"]
    unexpected_attributes = sorted(set(context) - {"Properties"})
    if unexpected_attributes:
        reasons.append(f"unsupported add attributes {unexpected_attributes}")
    properties = context.get("Properties", {})
    if not isinstance(properties, dict):
        reasons.append("add Properties is not an object")
        return [], reasons
    return sorted(str(name) for name in properties), reasons


def _modify_property_names(resource_change: dict) -> tuple[list[str], list[str]]:
    reasons: list[str] = []
    details = resource_change.get("Details")
    scope = resource_change.get("Scope")
    if not isinstance(details, list) or not details:
        return [], ["modify property-level details are missing"]
    if not isinstance(scope, list) or not scope:
        reasons.append("modify scope is missing")
    else:
        unsupported_scope = sorted({str(attribute) for attribute in scope} - {"Properties", "Tags"})
        if unsupported_scope:
            reasons.append(f"unsupported modify scope {unsupported_scope}")

    names: list[str] = []
    observed_attributes: set[str] = set()
    for detail in details:
        if not isinstance(detail, dict):
            reasons.append("modify detail is not an object")
            continue
        target = detail.get("Target")
        if not isinstance(target, dict):
            reasons.append("modify detail target is missing")
            continue
        attribute = target.get("Attribute")
        if attribute not in {"Properties", "Tags"}:
            reasons.append(f"unsupported modify attribute {attribute!r}")
            continue
        observed_attributes.add(str(attribute))
        if attribute == "Tags":
            if target.get("Name") not in {None, ""}:
                reasons.append("tag detail unexpectedly contains a property name")
            names.append("Tags")
            continue
        name = target.get("Name")
        if not isinstance(name, str) or not name:
            reasons.append("property detail name is missing")
            continue
        names.append(name)

    if isinstance(scope, list):
        declared_attributes = {str(attribute) for attribute in scope}
        if observed_attributes != declared_attributes.intersection({"Properties", "Tags"}):
            reasons.append("modify scope does not exactly match detail attributes")
    return names, reasons


def _reason(logical_id: str, reason: str) -> str:
    return f"{logical_id}: {reason}"


def classify_changes(changes: Iterable[dict]) -> dict:
    change_list = list(changes)
    if not change_list:
        return {
            "schema_version": "1",
            "classification": "no_changes",
            "has_changes": False,
            "auto_apply": False,
            "modified_logical_ids": [],
            "reasons": [],
        }

    reasons: list[str] = []
    modified_logical_ids: list[str] = []

    for entry in change_list:
        resource_change = entry.get("ResourceChange") or {}
        logical_id = str(resource_change.get("LogicalResourceId") or "UNKNOWN")
        resource_type = str(resource_change.get("ResourceType") or "UNKNOWN")
        action = resource_change.get("Action")
        replacement = resource_change.get("Replacement")

        if action not in {"Add", "Modify"}:
            reasons.append(_reason(logical_id, f"destructive action {action!r}"))
            continue

        if action == "Modify":
            modified_logical_ids.append(logical_id)
            if replacement not in {"False", False}:
                reasons.append(_reason(logical_id, f"replacement is {replacement!r}"))

        if resource_type.startswith(SENSITIVE_RESOURCE_PREFIXES) or resource_type in SENSITIVE_RESOURCE_TYPES:
            reasons.append(_reason(logical_id, f"sensitive resource type {resource_type}"))
            continue

        allowed_properties = SUPPORTED_RESOURCE_PROPERTIES.get(resource_type)
        if allowed_properties is None:
            reasons.append(_reason(logical_id, f"unsupported resource type {resource_type}"))
            continue

        if action == "Add":
            property_names, detail_reasons = _add_property_names(resource_change)
        else:
            property_names, detail_reasons = _modify_property_names(resource_change)
        reasons.extend(_reason(logical_id, reason) for reason in detail_reasons)
        if not property_names and not detail_reasons and not (
            action == "Add" and resource_type in SUPPORTED_EMPTY_ADD_RESOURCE_TYPES
        ):
            reasons.append(_reason(logical_id, "property-level details are missing"))
            continue
        for property_name in property_names:
            if property_name not in allowed_properties:
                reasons.append(_reason(logical_id, f"unsupported or sensitive property {property_name}"))

    unique_reasons = sorted(set(reasons))
    return {
        "schema_version": "1",
        "classification": "manual_approval_required" if unique_reasons else "automatic_safe",
        "has_changes": True,
        "auto_apply": not unique_reasons,
        "modified_logical_ids": sorted(set(modified_logical_ids)),
        "reasons": unique_reasons,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, type=pathlib.Path)
    parser.add_argument("--output", required=True, type=pathlib.Path)
    args = parser.parse_args()

    document = json.loads(args.input.read_text(encoding="utf-8"))
    result = classify_changes(document.get("Changes") or [])
    args.output.write_text(json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
