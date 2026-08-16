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
    "AWS::EC2::EIP": {"Tags"},
    "AWS::EC2::InternetGateway": {"Tags"},
    "AWS::EC2::RouteTable": {"Tags"},
    "AWS::EC2::Subnet": {"Tags"},
    "AWS::EC2::VPC": {"EnableDnsHostnames", "EnableDnsSupport", "Tags"},
    "AWS::EC2::Volume": {"Iops", "Size", "Tags", "Throughput", "VolumeType"},
    "AWS::ECR::Repository": {"ImageScanningConfiguration", "ImageTagMutability", "Tags"},
    "AWS::Logs::LogGroup": {"Tags"},
    "AWS::S3::Bucket": {"Tags"},
    "AWS::SNS::Subscription": {"FilterPolicy", "FilterPolicyScope", "RawMessageDelivery"},
    "AWS::SNS::Topic": {"DisplayName", "Tags", "TracingConfig"},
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

def _property_names(resource_change: dict) -> list[str]:
    names: list[str] = []
    for detail in resource_change.get("Details") or []:
        target = detail.get("Target") or {}
        name = target.get("Name")
        if isinstance(name, str) and name:
            names.append(name)
    return names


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

        property_names = _property_names(resource_change)
        if not property_names:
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
