"""Policy checks for main-stack change sets run by .github/workflows/infrastructure-change-set.yml.

`preflight` runs before the change set exists and writes the create-change-set parameters plus the
values the change set must show. `analyze` runs on the created change set before it is deleted
(dry-run) or executed. Both read AWS CLI JSON from files and never call AWS, so the rules are unit
tested without credentials. Output carries SHAs, names and actions only: parameter values,
properties and association commands stay out of workflow logs.

The Owner allowed IAM, delete and replace changes without approval (2026-10-18, 2026-10-19). What is
refused here is what the hard limits keep out: Live, trust outside main-only environments, permanent
identities, and change sets that escape the reviewed main-stack shape.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
from pathlib import Path
import re
import sys

STACK = "ai-quant-lab"
BUNDLE = "HostControlBundleSHA256"
SHA256 = re.compile(r"[a-f0-9]{64}")
PARAMETER_KEY = re.compile(r"[A-Za-z0-9]{1,255}")
STARTING_STATES = {"CREATE_COMPLETE", "UPDATE_COMPLETE", "UPDATE_ROLLBACK_COMPLETE", "UPDATE_FAILED",
                   "IMPORT_COMPLETE", "IMPORT_ROLLBACK_COMPLETE"}
PAIRED_CLEARED = {"PairedPaperUpgradeRequestKey": "", "PairedPaperUpgradeRequestSHA256": "", "PairedPaperUpgradeMode": "apply"}
LIVE_RESOURCES = {"LivePromotionDocument", "GitHubLivePromotionRole", "LiveSkeletonAlarm"}
LIVE_MARKERS = ("stage-live", ":environment:live-release")
# GitHub may assume main-stack roles only through these main-only environments.
GITHUB_ENVIRONMENTS = ("runtime-release", "cloud-operations")
TRUSTED_SERVICES = {"ec2.amazonaws.com", "dlm.amazonaws.com"}
GITHUB_PROVIDER = ":oidc-provider/token.actions.githubusercontent.com"
PERMANENT_IDENTITIES = {"AWS::IAM::User", "AWS::IAM::AccessKey", "AWS::IAM::Group", "AWS::IAM::UserToGroupAddition",
                        "AWS::IAM::UserPolicy", "AWS::IAM::GroupPolicy", "AWS::IAM::SAMLProvider"}
# What a main-stack identity may be granted. A template could otherwise create an EC2-trusted role with
# administrator rights and an instance that uses it; the execution role cannot inspect inline policies.
MANAGED_POLICIES = {"arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore",
                    "arn:aws:iam::aws:policy/service-role/AWSDataLifecycleManagerServiceRole"}
STACK_POLICY = re.compile(r"arn:aws[a-z-]*:iam::[0-9]{12}:policy/ai-quant-lab-(?!codex-development-)[A-Za-z0-9+=,.@_-]+")
DENIED_SERVICES = {"iam", "sts", "organizations", "account", "sso", "sso-directory", "identitystore", "aws-portal",
                   "billing", "payments", "ram", "cloudformation", "cloudtrail", "ec2-instance-connect"}
# Sensitive actions a wildcard may also cover; None means no main-stack identity may hold it.
SENSITIVE_ACTIONS = {
    "secretsmanager": {"GetSecretValue": {"RuntimeInstanceRole"}, "BatchGetSecretValue": {"RuntimeInstanceRole"},
                       "PutSecretValue": None, "UpdateSecret": None, "PutResourcePolicy": None, "DeleteResourcePolicy": None},
    "ssm": {"SendCommand": {"GitHubDeployRole", "GitHubOperationsRole"}, "StartSession": None, "ResumeSession": None,
            "StartAutomationExecution": None, "GetParameter": None, "GetParameters": None, "GetParametersByPath": None,
            "PutParameter": None},
    "kms": {"Decrypt": None, "GenerateDataKey": None, "CreateGrant": None, "PutKeyPolicy": None, "ReEncryptFrom": None},
    "s3": {"PutBucketPolicy": None, "PutBucketAcl": None, "PutObjectAcl": None},
}
POLICY_TYPES = {"AWS::IAM::Policy", "AWS::IAM::ManagedPolicy", "AWS::IAM::RolePolicy"}
# Rows that can stop, restart or rewrite the Paper host; Paper must be paused and flat first (paper-ops).
PAPER_HOST_TYPES = {"AWS::EC2::Instance", "AWS::EC2::Volume", "AWS::EC2::VolumeAttachment", "AWS::EC2::EIP",
                    "AWS::EC2::EIPAssociation", "AWS::IAM::InstanceProfile", "AWS::SSM::Association", "AWS::SSM::Document"}


class Rejected(Exception):
    pass


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise Rejected(reason)


def parameter_values(items) -> dict[str, str]:
    values = {}
    for item in items or []:
        key = item.get("ParameterKey")
        require(isinstance(key, str) and key not in values, "parameters are malformed")
        require("ResolvedValue" not in item, "resolved (SSM-backed) parameters are not supported")
        values[key] = item.get("ParameterValue")
    return values


def only_stack(described: dict) -> dict:
    stacks = described.get("Stacks")
    require(isinstance(stacks, list) and len(stacks) == 1, "expected exactly one stack")
    stack = stacks[0]
    require(stack.get("StackName") == STACK, "wrong stack")
    return stack


def preflight(described: dict, summary: dict | None, overrides: dict, built_bundle: str, mode: str,
              execution_role: str) -> tuple[dict, list[dict], dict[str, str]]:
    """Validate the request and return (summary, create-change-set parameters, expected values)."""
    require(mode in {"dry-run", "execute"}, "mode must be dry-run or execute")
    stack = only_stack(described)
    status = stack.get("StackStatus")
    require(status in STARTING_STATES, "stack status %s cannot start an update" % status)
    require(stack.get("RoleARN") in (None, "", execution_role), "the stack uses another service role")
    current = parameter_values(stack.get("Parameters"))
    if summary is None:
        declared = {key: None for key in current}
    else:
        declared = {}
        for item in summary.get("Parameters") or []:
            key = item.get("ParameterKey")
            require(isinstance(key, str) and key not in declared, "template parameters are malformed")
            require(not item.get("NoEcho"), "NoEcho parameters cannot be verified")
            declared[key] = item.get("DefaultValue")
    require(isinstance(overrides, dict) and len(overrides) <= 20, "parameters must be a JSON object of at most 20 keys")
    for key, value in overrides.items():
        require(PARAMETER_KEY.fullmatch(key) is not None and key in declared, "unknown parameter %r" % key)
        require(isinstance(value, str) and len(value) <= 4096 and "\n" not in value, "parameter %s must be a one-line string" % key)
    bundle = overrides.get(BUNDLE)
    if bundle is not None:
        require(SHA256.fullmatch(bundle) is not None, "bundle must be a lowercase SHA-256")
        if mode == "execute":
            require(bundle == built_bundle, "execute installs only the Host bundle built from this main commit")
    # A paired upgrade request left in the stack would replay on any association change.
    paired_overridden = any(key in overrides for key in PAIRED_CLEARED)
    if not paired_overridden:
        for key, cleared in PAIRED_CLEARED.items():
            require(key not in current or current[key] == cleared, "%s still holds an earlier paired request" % key)
    parameters, expected = [], {}
    for key in sorted(declared):
        if key in overrides:
            parameters.append({"ParameterKey": key, "ParameterValue": overrides[key]})
            expected[key] = overrides[key]
        elif key in current:
            parameters.append({"ParameterKey": key, "UsePreviousValue": True})
            expected[key] = current[key]
        else:
            require(declared[key] is not None, "new parameter %s needs a value" % key)
            expected[key] = declared[key]
    result = {"status": "preflight_passed", "stack_status": status, "template": "previous" if summary is None else "main",
              "overridden": sorted(overrides), "bundle": bundle or current.get(BUNDLE)}
    return result, parameters, expected


def context(value, what: str):
    require(isinstance(value, str), "%s is missing" % what)
    try:
        return json.loads(value)
    except ValueError:
        raise Rejected("%s is not JSON" % what) from None


def check_trust(document, logical: str, github_prefix: str) -> None:
    if isinstance(document, str):
        document = context(document, "%s trust policy" % logical)
    require(isinstance(document, dict), "%s trust policy is missing" % logical)
    statements = document.get("Statement")
    statements = [statements] if isinstance(statements, dict) else statements
    require(isinstance(statements, list) and statements, "%s trust policy has no statements" % logical)
    allowed_subs = {"%s:environment:%s" % (github_prefix, name) for name in GITHUB_ENVIRONMENTS}
    for statement in statements:
        require(isinstance(statement, dict), "%s trust statement is malformed" % logical)
        if statement.get("Effect") != "Allow":
            continue
        require("NotPrincipal" not in statement, "%s trust uses NotPrincipal" % logical)
        principal = statement.get("Principal")
        require(isinstance(principal, dict) and principal and set(principal) <= {"Service", "Federated"},
                "%s trusts an account or anyone" % logical)
        services = principal.get("Service", [])
        services = [services] if isinstance(services, str) else services
        require(all(service in TRUSTED_SERVICES for service in services), "%s trusts an unexpected service" % logical)
        federated = principal.get("Federated", [])
        federated = [federated] if isinstance(federated, str) else federated
        if not federated:
            continue
        require(len(federated) == 1 and str(federated[0]).endswith(GITHUB_PROVIDER), "%s trusts another identity provider" % logical)
        require(statement.get("Action") in ("sts:AssumeRoleWithWebIdentity", ["sts:AssumeRoleWithWebIdentity"]),
                "%s GitHub trust allows other actions" % logical)
        condition = statement.get("Condition")
        require(isinstance(condition, dict) and set(condition) == {"StringEquals"}, "%s GitHub trust is not exact" % logical)
        exact = condition["StringEquals"]
        require(exact.get("token.actions.githubusercontent.com:aud") == "sts.amazonaws.com", "%s GitHub trust has another audience" % logical)
        require(exact.get("token.actions.githubusercontent.com:sub") in allowed_subs,
                "%s GitHub trust is not bound to a main-only environment" % logical)


def as_list(value) -> list:
    return [value] if isinstance(value, (str, dict)) else list(value or [])


def check_grants(document, logical: str) -> None:
    """Refuse grants that would hand a main-stack identity admin, identity, secret or host-control power."""
    if isinstance(document, str):
        document = context(document, "%s policy" % logical)
    require(isinstance(document, dict), "%s policy is missing" % logical)
    for statement in as_list(document.get("Statement")):
        require(isinstance(statement, dict), "%s policy statement is malformed" % logical)
        if statement.get("Effect") != "Allow":
            continue
        require("NotAction" not in statement and "NotResource" not in statement, "%s allows by exclusion" % logical)
        for action in as_list(statement.get("Action")):
            require(isinstance(action, str), "%s action is malformed" % logical)
            service, _, operation = action.lower().partition(":")
            require(service and operation and not set(service) & set("*?"), "%s grants every service" % logical)
            require(service not in DENIED_SERVICES, "%s grants %s" % (logical, action))
            for sensitive, holders in SENSITIVE_ACTIONS.get(service, {}).items():
                if fnmatch.fnmatchcase(sensitive.lower(), operation):
                    require(holders is not None and logical in holders, "%s may not hold %s:%s" % (logical, service, sensitive))


def check_identity_permissions(after: dict, logical: str, kind: str) -> None:
    documents = []
    if kind == "AWS::IAM::Role":
        documents = [policy.get("PolicyDocument") if isinstance(policy, dict) else None for policy in as_list(after.get("Policies"))]
        for arn in as_list(after.get("ManagedPolicyArns")):
            require(isinstance(arn, str) and (arn in MANAGED_POLICIES or STACK_POLICY.fullmatch(arn) is not None),
                    "%s attaches an unlisted managed policy" % logical)
        require(not after.get("PermissionsBoundary"), "%s changes a permissions boundary" % logical)
    else:
        require(not after.get("Users") and not after.get("Groups"), "%s grants to users or groups" % logical)
        documents = [after.get("PolicyDocument")]
    for document in documents:
        check_grants(document, logical)


def analyze(change_set: dict, expected: dict[str, str], name: str, change_set_id: str, github_prefix: str) -> dict:
    """Reject what the hard limits keep out and summarize every row by action."""
    require(re.fullmatch(r"gh-infra-[0-9]{1,20}-[0-9]{1,5}", name or "") is not None, "unexpected change set name")
    arn = r"arn:aws[a-z-]*:cloudformation:[a-z0-9-]+:[0-9]{12}:changeSet/%s/[0-9a-f-]{36}" % re.escape(name)
    require(re.fullmatch(arn, change_set_id or "") is not None and change_set.get("ChangeSetId") == change_set_id
            and change_set.get("ChangeSetName") == name, "change set is not the one this run created")
    require(change_set.get("StackName") == STACK, "change set targets another stack")
    require(change_set.get("Status") == "CREATE_COMPLETE" and change_set.get("ExecutionStatus") == "AVAILABLE",
            "change set is not ready to execute")
    require(not change_set.get("NextToken"), "change set was read only partially")
    # DescribeChangeSet does not return the service role (run 39360393827). The role is enforced when the change set
    # is created: the OIDC role's IAM denies CreateChangeSet without exactly the execution role, and the ChangeSetId
    # check above binds this analysis to the change set this run created.
    for key in ("IncludeNestedStacks", "ImportExistingResources", "ParentChangeSetId", "RootChangeSetId",
                "DeploymentMode", "NotificationARNs"):
        require(not change_set.get(key), "change set sets %s" % key)
    require(set(change_set.get("Capabilities") or []) <= {"CAPABILITY_IAM", "CAPABILITY_NAMED_IAM"},
            "change set acknowledges unexpected capabilities")
    require(parameter_values(change_set.get("Parameters")) == expected, "change set parameters differ from the request")

    changes = change_set.get("Changes")
    require(isinstance(changes, list) and changes, "change set has no rows")
    rows = []
    for change in changes:
        require(change.get("Type") == "Resource", "change set has a non-resource row")
        row = change.get("ResourceChange") or {}
        logical, kind, action = row.get("LogicalResourceId"), row.get("ResourceType"), row.get("Action")
        require(isinstance(logical, str) and isinstance(kind, str) and action in {"Add", "Modify", "Remove", "Dynamic", "Import"},
                "row is malformed")
        require(action != "Import" and not row.get("ChangeSetId") and not row.get("ModuleInfo"),
                "%s comes from an import, nested stack or module" % logical)
        require(logical not in LIVE_RESOURCES, "%s is a Live resource; Live stays Owner-only" % logical)
        for side in ("BeforeContext", "AfterContext"):
            text = row.get(side) or ""
            require(not any(marker in text for marker in LIVE_MARKERS), "%s refers to Live; Live stays Owner-only" % logical)
        require(kind not in PERMANENT_IDENTITIES, "%s is a permanent identity" % logical)
        if kind == "AWS::IAM::OIDCProvider":
            require(action == "Remove", "%s adds or changes a federation entry" % logical)
        if kind in POLICY_TYPES | {"AWS::IAM::Role"} and action in {"Add", "Modify", "Dynamic"}:
            after = context(row.get("AfterContext"), "%s properties" % logical)
            require(isinstance(after, dict), "%s properties are malformed" % logical)
            if kind == "AWS::IAM::Role":
                check_trust(after.get("AssumeRolePolicyDocument"), logical, github_prefix)
            check_identity_permissions(after, logical, kind)
        replacement = row.get("Replacement")
        rows.append({"resource": logical, "type": kind, "action": action, "replacement": replacement or "None",
                     "destructive": action == "Remove" or replacement in {"True", "Conditional"},
                     "paper_host": kind in PAPER_HOST_TYPES})
    return {"status": "change_set_analyzed", "change_set": name, "rows": rows, "row_count": len(rows),
            "destructive": sorted(row["resource"] for row in rows if row["destructive"]),
            "paper_host": sorted(row["resource"] for row in rows if row["paper_host"])}


def load(path: Path):
    with path.open(encoding="utf-8") as stream:
        return json.load(stream)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    first = commands.add_parser("preflight")
    first.add_argument("--stack", type=Path, required=True)
    first.add_argument("--template-summary", type=Path)
    first.add_argument("--overrides", type=Path, required=True)
    first.add_argument("--built-bundle", required=True)
    first.add_argument("--mode", required=True)
    first.add_argument("--execution-role", required=True)
    first.add_argument("--parameters-out", type=Path, required=True)
    first.add_argument("--expected-out", type=Path, required=True)
    second = commands.add_parser("analyze")
    second.add_argument("--change-set", type=Path, required=True)
    second.add_argument("--expected", type=Path, required=True)
    second.add_argument("--change-set-name", required=True)
    second.add_argument("--change-set-id", required=True)
    second.add_argument("--github-prefix", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "preflight":
            summary = load(args.template_summary) if args.template_summary else None
            result, parameters, expected = preflight(load(args.stack), summary, load(args.overrides), args.built_bundle,
                                                     args.mode, args.execution_role)
            with args.parameters_out.open("x", encoding="utf-8") as stream:
                json.dump(parameters, stream)
            with args.expected_out.open("x", encoding="utf-8") as stream:
                json.dump(expected, stream)
        else:
            result = analyze(load(args.change_set), load(args.expected), args.change_set_name, args.change_set_id,
                             args.github_prefix)
    except (Rejected, ValueError, OSError) as error:
        print(json.dumps({"status": "rejected", "reason": str(error)}), file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())