"""Main-stack change sets: preflight and row analysis, the automation identities, and the workflow contract."""
from __future__ import annotations

import importlib.util
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import re
import tempfile
import unittest

import yaml
from tests.cloud.test_deployment_contract import CloudFormationLoader

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("infrastructure_change_set", ROOT / "deploy/aws/infrastructure-change-set.py")
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)

OLD = "1" * 64
NEW = "2" * 64
EXECUTION_ROLE = "arn:aws:iam::681311246911:role/ai-quant-lab-cloudformation-execution"
PREFIX = "repo:hauwei1108@56538181/ai-quant-lab@1313810062"
PROVIDER = "arn:aws:iam::681311246911:oidc-provider/token.actions.githubusercontent.com"
NAME = "gh-infra-123456-1"
CHANGE_SET_ID = "arn:aws:cloudformation:ap-east-2:681311246911:changeSet/%s/f22d6b10-d94f-4593-84c0-dee63254f118" % NAME


def values(**changes):
    current = {"AlertEmail": "owner@example.com", "HostControlBundleSHA256": OLD, "InstanceType": "t4g.small",
               "PairedPaperUpgradeMode": "apply", "PairedPaperUpgradeRequestKey": "",
               "PairedPaperUpgradeRequestSHA256": "", "ProjectName": "ai-quant-lab"}
    current.update(changes)
    return current


def listed(mapping):
    return [{"ParameterKey": key, "ParameterValue": value} for key, value in mapping.items()]


def stack(status="UPDATE_COMPLETE", role=None, **changes):
    value = {"StackName": "ai-quant-lab", "StackStatus": status, "Parameters": listed(values(**changes))}
    if role:
        value["RoleARN"] = role
    return {"Stacks": [value]}


def summary(**extra):
    parameters = [{"ParameterKey": key, "DefaultValue": None} for key in values()]
    parameters += [{"ParameterKey": key, "DefaultValue": default} for key, default in extra.items()]
    return {"Parameters": parameters}


def github_trust(environment="runtime-release", **condition):
    exact = {"token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
             "token.actions.githubusercontent.com:sub": "%s:environment:%s" % (PREFIX, environment)}
    statement = {"Effect": "Allow", "Principal": {"Federated": PROVIDER}, "Action": "sts:AssumeRoleWithWebIdentity",
                 "Condition": {"StringEquals": exact}}
    statement["Condition"].update(condition)
    return {"Version": "2012-10-17", "Statement": [statement]}


def row(logical, kind, action="Modify", replacement="False", before=None, after=None):
    value = {"Action": action, "LogicalResourceId": logical, "ResourceType": kind, "Scope": ["Properties"], "Details": []}
    if action != "Add":
        value["Replacement"] = replacement
    if before is not None:
        value["BeforeContext"] = json.dumps(before)
    if after is not None:
        value["AfterContext"] = json.dumps(after)
    return {"Type": "Resource", "ResourceChange": value}


def change_set(*rows, **parameters):
    return {"ChangeSetName": NAME, "ChangeSetId": CHANGE_SET_ID, "StackName": "ai-quant-lab", "Status": "CREATE_COMPLETE",
            "ExecutionStatus": "AVAILABLE", "Capabilities": ["CAPABILITY_IAM", "CAPABILITY_NAMED_IAM"],
            "NotificationARNs": [], "IncludeNestedStacks": False, "ParentChangeSetId": None, "RootChangeSetId": None,
            "ImportExistingResources": None, "DeploymentMode": None, "Parameters": listed(values(**parameters)),
            "Changes": list(rows) or [row("HostControlAssociation", "AWS::SSM::Association")]}


class PreflightTest(unittest.TestCase):
    def test_previous_template_reuses_every_value_but_the_overrides(self):
        result, parameters, expected = checker.preflight(stack(), None, {"HostControlBundleSHA256": NEW}, NEW, "execute", EXECUTION_ROLE)
        self.assertEqual(result["template"], "previous")
        self.assertEqual(result["bundle"], NEW)
        self.assertIn({"ParameterKey": "HostControlBundleSHA256", "ParameterValue": NEW}, parameters)
        self.assertIn({"ParameterKey": "InstanceType", "UsePreviousValue": True}, parameters)
        self.assertEqual(expected, values(HostControlBundleSHA256=NEW))

    def test_main_template_uses_defaults_for_new_parameters_only(self):
        _, parameters, expected = checker.preflight(stack(), summary(NewSetting="on"), {}, NEW, "dry-run", EXECUTION_ROLE)
        self.assertNotIn("NewSetting", [item["ParameterKey"] for item in parameters])
        self.assertEqual(expected["NewSetting"], "on")
        with self.assertRaises(checker.Rejected):
            checker.preflight(stack(), summary(Required=None), {}, NEW, "dry-run", EXECUTION_ROLE)
        _, _, expected = checker.preflight(stack(), summary(Required=None), {"Required": "x"}, NEW, "dry-run", EXECUTION_ROLE)
        self.assertEqual(expected["Required"], "x")

    def test_execute_installs_only_the_bundle_built_from_this_commit(self):
        checker.preflight(stack(), None, {"HostControlBundleSHA256": NEW}, "3" * 64, "dry-run", EXECUTION_ROLE)
        with self.assertRaises(checker.Rejected):
            checker.preflight(stack(), None, {"HostControlBundleSHA256": NEW}, "3" * 64, "execute", EXECUTION_ROLE)

    def test_accepts_every_settled_state_and_the_execution_role(self):
        for status in ("CREATE_COMPLETE", "UPDATE_COMPLETE", "UPDATE_ROLLBACK_COMPLETE", "UPDATE_FAILED"):
            with self.subTest(status):
                checker.preflight(stack(status), None, {}, NEW, "dry-run", EXECUTION_ROLE)
        checker.preflight(stack(role=EXECUTION_ROLE), None, {}, NEW, "execute", EXECUTION_ROLE)

    def test_rejects_requests_the_workflow_must_not_apply(self):
        cases = {
            "in progress": (stack("UPDATE_IN_PROGRESS"), None, {}),
            "rolling back": (stack("UPDATE_ROLLBACK_IN_PROGRESS"), None, {}),
            "other service role": (stack(role="arn:aws:iam::681311246911:role/admin"), None, {}),
            "unknown parameter": (stack(), None, {"Nope": "x"}),
            "not a string": (stack(), None, {"InstanceType": 3}),
            "multi-line": (stack(), None, {"InstanceType": "a\nb"}),
            "not a sha": (stack(), None, {"HostControlBundleSHA256": "ABC"}),
            "stale paired request": (stack(PairedPaperUpgradeRequestKey="paper-controls/x.json"), None, {}),
            "stale recover mode": (stack(PairedPaperUpgradeMode="recover"), None, {}),
            "noecho": (stack(), {"Parameters": [{"ParameterKey": "AlertEmail", "NoEcho": True}]}, {}),
            "too many": (stack(), None, {"K%d" % index: "x" for index in range(21)}),
        }
        for label, (described, template, overrides) in cases.items():
            with self.subTest(label), self.assertRaises(checker.Rejected):
                checker.preflight(described, template, overrides, NEW, "execute", EXECUTION_ROLE)
        with self.assertRaises(checker.Rejected):
            checker.preflight(stack(), None, {}, NEW, "apply", EXECUTION_ROLE)

    def test_an_explicit_paired_request_is_the_requesters_choice(self):
        overrides = {"PairedPaperUpgradeRequestKey": "", "PairedPaperUpgradeRequestSHA256": "", "PairedPaperUpgradeMode": "apply"}
        checker.preflight(stack(PairedPaperUpgradeRequestKey="paper-controls/x.json"), None, overrides, NEW, "dry-run", EXECUTION_ROLE)


class AnalyzeTest(unittest.TestCase):
    def analyze(self, value, **parameters):
        return checker.analyze(value, values(**parameters), NAME, CHANGE_SET_ID, PREFIX)

    def rejects(self, value):
        with self.assertRaises(checker.Rejected):
            self.analyze(value)

    def test_summarizes_destructive_and_paper_host_rows(self):
        result = self.analyze(change_set(
            row("HostControlAssociation", "AWS::SSM::Association"),
            row("RuntimeInstance", "AWS::EC2::Instance", replacement="True"),
            row("RuntimeDataVolume", "AWS::EC2::Volume", action="Remove"),
            row("AlertTopic", "AWS::SNS::Topic", replacement="Conditional"),
            row("GitHubDeployRole", "AWS::IAM::Role", after={"AssumeRolePolicyDocument": github_trust()}),
            row("BackupRole", "AWS::IAM::Role", after={"AssumeRolePolicyDocument": {
                "Statement": {"Effect": "Allow", "Principal": {"Service": "dlm.amazonaws.com"}, "Action": "sts:AssumeRole"}}}),
            row("OldRole", "AWS::IAM::Role", action="Remove"),
        ))
        self.assertEqual(result["row_count"], 7)
        self.assertEqual(result["destructive"], ["AlertTopic", "OldRole", "RuntimeDataVolume", "RuntimeInstance"])
        self.assertEqual(result["paper_host"], ["HostControlAssociation", "RuntimeDataVolume", "RuntimeInstance"])
        self.assertNotIn("example.com", json.dumps(result))

    def test_live_stays_owner_only(self):
        for logical in ("LivePromotionDocument", "GitHubLivePromotionRole", "LiveSkeletonAlarm"):
            with self.subTest(logical):
                self.rejects(change_set(row(logical, "AWS::SSM::Document")))
        self.rejects(change_set(row("NewDocument", "AWS::SSM::Document", action="Add",
                                    after={"Content": "sudo /usr/local/bin/aiql-agent-paper stage-live"})))
        self.rejects(change_set(row("NewRole", "AWS::IAM::Role", action="Add",
                                    after={"AssumeRolePolicyDocument": github_trust("live-release")})))

    def test_github_trust_must_stay_on_main_only_environments(self):
        def role(document):
            return change_set(row("NewRole", "AWS::IAM::Role", action="Add", after={"AssumeRolePolicyDocument": document}))

        self.analyze(role(github_trust("cloud-operations")))
        widened = github_trust()
        widened["Statement"][0]["Condition"]["StringLike"] = {"token.actions.githubusercontent.com:sub": PREFIX + ":*"}
        branch = github_trust()
        branch["Statement"][0]["Condition"]["StringEquals"]["token.actions.githubusercontent.com:sub"] = PREFIX + ":ref:refs/heads/x"
        audience = github_trust()
        audience["Statement"][0]["Condition"]["StringEquals"]["token.actions.githubusercontent.com:aud"] = "other"
        provider = github_trust()
        provider["Statement"][0]["Principal"]["Federated"] = "arn:aws:iam::681311246911:oidc-provider/example.com"
        actions = github_trust()
        actions["Statement"][0]["Action"] = ["sts:AssumeRoleWithWebIdentity", "sts:TagSession"]
        cases = {
            "infrastructure environment": github_trust("infrastructure-change-set"),
            "wildcard sub": widened,
            "branch sub": branch,
            "other audience": audience,
            "other provider": provider,
            "extra actions": actions,
            "any account": {"Statement": [{"Effect": "Allow", "Principal": {"AWS": "*"}, "Action": "sts:AssumeRole"}]},
            "account root": {"Statement": [{"Effect": "Allow", "Principal": {"AWS": "arn:aws:iam::111122223333:root"},
                                            "Action": "sts:AssumeRole"}]},
            "star principal": {"Statement": [{"Effect": "Allow", "Principal": "*", "Action": "sts:AssumeRole"}]},
            "lambda service": {"Statement": [{"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"},
                                              "Action": "sts:AssumeRole"}]},
            "not principal": {"Statement": [{"Effect": "Allow", "NotPrincipal": {"Service": "ec2.amazonaws.com"},
                                             "Principal": {"Service": "ec2.amazonaws.com"}, "Action": "sts:AssumeRole"}]},
            "no statements": {"Statement": []},
        }
        for label, document in cases.items():
            with self.subTest(label):
                self.rejects(role(document))
        self.rejects(change_set(row("NewRole", "AWS::IAM::Role", action="Add")))

    def test_identities_cannot_be_granted_admin_identity_secret_or_host_control_power(self):
        ec2_trust = {"Statement": [{"Effect": "Allow", "Principal": {"Service": "ec2.amazonaws.com"}, "Action": "sts:AssumeRole"}]}

        def role(logical="NewRole", action="Add", **properties):
            after = {"AssumeRolePolicyDocument": ec2_trust}
            after.update(properties)
            return change_set(row(logical, "AWS::IAM::Role", action=action, after=after))

        def inline(*actions, effect="Allow", key="Action"):
            return [{"PolicyName": "Inline", "PolicyDocument": {"Statement": [{"Effect": effect, key: list(actions), "Resource": "*"}]}}]

        self.analyze(role(Policies=inline("s3:GetObject", "logs:PutLogEvents", "ec2:DescribeInstances")))
        self.analyze(role(ManagedPolicyArns=["arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore",
                                             "arn:aws:iam::681311246911:policy/ai-quant-lab-Workload-ABC"]))
        self.analyze(role("RuntimeInstanceRole", "Modify", Policies=inline("secretsmanager:GetSecretValue", "s3:PutObject")))
        self.analyze(role("GitHubDeployRole", "Modify", AssumeRolePolicyDocument=github_trust(),
                          Policies=inline("ssm:SendCommand", "ssm:GetCommandInvocation")))
        self.analyze(role(Policies=inline("iam:*", effect="Deny")))
        cases = {
            "every action": role(Policies=inline("*")),
            "every service": role(Policies=inline("*:Get*")),
            "administrator": role(ManagedPolicyArns=["arn:aws:iam::aws:policy/AdministratorAccess"]),
            "guard policy": role(ManagedPolicyArns=["arn:aws:iam::681311246911:policy/ai-quant-lab-codex-development-boundary"]),
            "pass role": role(Policies=inline("ec2:RunInstances", "iam:PassRole")),
            "assume role": role(Policies=inline("sts:AssumeRole")),
            "stack writes": role(Policies=inline("cloudformation:UpdateStack")),
            "secret reader": role(Policies=inline("secretsmanager:GetSecretValue")),
            "secret wildcard": role(Policies=inline("secretsmanager:Get*")),
            "secret writer": role("RuntimeInstanceRole", "Modify", Policies=inline("secretsmanager:PutSecretValue")),
            "host command": role(Policies=inline("ssm:SendCommand")),
            "ssm wildcard": role("GitHubOperationsRole", "Modify", AssumeRolePolicyDocument=github_trust("cloud-operations"),
                                 Policies=inline("ssm:*")),
            "parameter values": role(Policies=inline("ssm:GetParametersByPath")),
            "key use": role(Policies=inline("kms:Decrypt")),
            "bucket policy": role(Policies=inline("s3:*")),
            "allow by exclusion": role(Policies=inline("iam:*", key="NotAction")),
            "boundary change": role(PermissionsBoundary="arn:aws:iam::aws:policy/AdministratorAccess"),
            "policy resource": change_set(row("Extra", "AWS::IAM::Policy", action="Add", after={
                "Roles": ["ai-quant-lab-BackupRole-x"], "PolicyDocument": {"Statement": {"Effect": "Allow", "Action": "kms:*", "Resource": "*"}}})),
            "policy for users": change_set(row("Extra", "AWS::IAM::ManagedPolicy", action="Add", after={
                "Users": ["ai-quant-lab-codex-development"], "PolicyDocument": {"Statement": []}})),
            "policy without context": change_set(row("Extra", "AWS::IAM::RolePolicy", action="Modify")),
        }
        for label, value in cases.items():
            with self.subTest(label):
                self.rejects(value)

    def test_permanent_identities_and_federation_entries_are_refused(self):
        for kind in ("AWS::IAM::User", "AWS::IAM::AccessKey", "AWS::IAM::Group", "AWS::IAM::UserPolicy", "AWS::IAM::SAMLProvider"):
            with self.subTest(kind):
                self.rejects(change_set(row("Identity", kind, action="Add")))
        self.rejects(change_set(row("GitHubOidcProvider", "AWS::IAM::OIDCProvider")))
        self.analyze(change_set(row("GitHubOidcProvider", "AWS::IAM::OIDCProvider", action="Remove")))

    def test_rejects_change_sets_outside_the_reviewed_shape(self):
        def mutated(**fields):
            value = change_set()
            value.update(fields)
            return value

        nested = change_set()
        nested["Changes"][0]["ResourceChange"]["ChangeSetId"] = "arn:aws:cloudformation:x"
        cases = {
            "other id": mutated(ChangeSetId=CHANGE_SET_ID.replace("f22d6b10", "00000000")),
            "other name": mutated(ChangeSetName="gh-infra-9-1"),
            "other stack": mutated(StackName="ai-quant-lab-infrastructure-automation"),
            "not ready": mutated(ExecutionStatus="UNAVAILABLE"),
            "partial read": mutated(NextToken="next"),
            "nested stacks": mutated(IncludeNestedStacks=True),
            "import": mutated(ImportExistingResources=True),
            "drift revert": mutated(DeploymentMode="REVERT_DRIFT"),
            "notifications": mutated(NotificationARNs=["arn:aws:sns:x"]),
            "auto expand": mutated(Capabilities=["CAPABILITY_AUTO_EXPAND"]),
            "other parameters": mutated(Parameters=listed(values(InstanceType="t4g.medium"))),
            "no rows": mutated(Changes=[]),
            "import row": change_set(row("Imported", "AWS::S3::Bucket", action="Import")),
            "drift row": change_set(row("Synced", "AWS::S3::Bucket", action="SyncWithActual")),
            "nested row": nested,
        }
        for label, value in cases.items():
            with self.subTest(label):
                self.rejects(value)
        with self.assertRaises(checker.Rejected):
            checker.analyze(change_set(), values(), "go-host-artifact-fix-20261019", CHANGE_SET_ID, PREFIX)


class CommandLineTest(unittest.TestCase):
    def run_main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = checker.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_outputs_carry_names_and_actions_only(self):
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw)
            (directory / "stack.json").write_text(json.dumps(stack()), encoding="utf-8")
            (directory / "overrides.json").write_text(json.dumps({"HostControlBundleSHA256": NEW}), encoding="utf-8")
            (directory / "change-set.json").write_text(json.dumps(change_set(HostControlBundleSHA256=NEW)), encoding="utf-8")
            code, out, _ = self.run_main("preflight", "--stack", str(directory / "stack.json"),
                                         "--overrides", str(directory / "overrides.json"), "--built-bundle", NEW,
                                         "--mode", "execute", "--execution-role", EXECUTION_ROLE,
                                         "--parameters-out", str(directory / "parameters.json"),
                                         "--expected-out", str(directory / "expected.json"))
            self.assertEqual(code, 0)
            self.assertNotIn("example.com", out)
            arguments = ["analyze", "--change-set", str(directory / "change-set.json"), "--expected",
                         str(directory / "expected.json"), "--change-set-name", NAME, "--change-set-id", CHANGE_SET_ID,
                         "--github-prefix", PREFIX]
            code, out, _ = self.run_main(*arguments)
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out)["status"], "change_set_analyzed")
            self.assertNotIn("example.com", out)
            arguments[2] = str(directory / "stack.json")
            code, out, err = self.run_main(*arguments)
            self.assertEqual((code, out), (1, ""))
            self.assertEqual(json.loads(err)["status"], "rejected")


class IdentityAndWorkflowContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = yaml.load((ROOT / "deploy/aws/infrastructure-automation.yaml").read_text(encoding="utf-8"),
                                 Loader=CloudFormationLoader)
        cls.defaults = {key: spec.get("Default") for key, spec in cls.template["Parameters"].items()}
        cls.resources = cls.template["Resources"]
        cls.workflow_text = (ROOT / ".github/workflows/infrastructure-change-set.yml").read_text(encoding="utf-8")
        cls.workflow = yaml.safe_load(cls.workflow_text)

    def expand(self, value):
        return re.sub(r"\$\{(\w+)\}", lambda match: self.defaults[match.group(1)], value)

    def statements(self, logical):
        properties = self.resources[logical]["Properties"]
        if "PolicyDocument" in properties:
            return properties["PolicyDocument"]["Statement"]
        self.assertEqual(len(properties["Policies"]), 1)
        return properties["Policies"][0]["PolicyDocument"]["Statement"]

    def test_only_owner_dispatches_of_this_main_workflow_assume_the_oidc_role(self):
        self.assertEqual(sorted(self.resources), ["CloudFormationExecutionRole", "DevelopmentMainStackDeny", "GitHubInfrastructureRole"])
        properties = self.resources["GitHubInfrastructureRole"]["Properties"]
        (trust,) = properties["AssumeRolePolicyDocument"]["Statement"]
        self.assertEqual((trust["Effect"], trust["Action"]), ("Allow", "sts:AssumeRoleWithWebIdentity"))
        self.assertTrue(trust["Principal"]["Federated"].endswith(":oidc-provider/token.actions.githubusercontent.com"))
        self.assertEqual(list(trust["Condition"]), ["StringEquals"])
        claims = {key.split(":", 1)[1]: self.expand(value) for key, value in trust["Condition"]["StringEquals"].items()}
        self.assertEqual(claims, {
            "aud": "sts.amazonaws.com",
            "sub": PREFIX + ":environment:infrastructure-change-set",
            "environment": "infrastructure-change-set",
            "ref": "refs/heads/main",
            "job_workflow_ref": "hauwei1108/ai-quant-lab/.github/workflows/infrastructure-change-set.yml@refs/heads/main",
            "repository_id": "GitHubRepositoryId",
            "repository_owner_id": "GitHubOwnerId",
            "actor_id": "OwnerActorId",
        })
        self.assertEqual((self.defaults["GitHubRepositoryId"], self.defaults["GitHubOwnerId"], self.defaults["OwnerActorId"]),
                         ("1313810062", "56538181", "56538181"))
        self.assertIn("EXPECTED_JOB_WORKFLOW_REF: " + claims["job_workflow_ref"], self.workflow_text)
        self.assertEqual(self.workflow["env"]["GITHUB_PREFIX"], PREFIX)

    def test_the_oidc_role_only_runs_change_sets_as_the_execution_role(self):
        allowed, denied = {}, {}
        for statement in self.statements("GitHubInfrastructureRole"):
            actions = statement["Action"] if isinstance(statement["Action"], list) else [statement["Action"]]
            self.assertNotIn("NotAction", statement)
            for action in actions:
                self.assertNotIn("*", action)
                (allowed if statement["Effect"] == "Allow" else denied).setdefault(action, []).append(statement)
        self.assertEqual(sorted(allowed), sorted([
            "cloudformation:CreateChangeSet", "cloudformation:DeleteChangeSet", "cloudformation:DescribeChangeSet",
            "cloudformation:DescribeStackEvents", "cloudformation:DescribeStackResources", "cloudformation:DescribeStacks",
            "cloudformation:ExecuteChangeSet", "cloudformation:GetTemplate", "cloudformation:GetTemplateSummary",
            "cloudformation:ListChangeSets", "cloudformation:ListStackResources", "cloudformation:ValidateTemplate",
            "iam:PassRole", "s3:GetObject", "s3:PutObject",
        ]))
        stack_arn = "arn:${AWS::Partition}:cloudformation:${AWS::Region}:${AWS::AccountId}:stack/${MainStackName}/*"
        for action in ("cloudformation:CreateChangeSet", "cloudformation:ExecuteChangeSet", "cloudformation:DescribeStacks",
                       "cloudformation:DescribeChangeSet"):
            self.assertEqual(allowed[action][0]["Resource"], stack_arn, action)
        # Only the writes are name-bound: a describe request carries no ChangeSetName (run 39358265394).
        for action in ("cloudformation:CreateChangeSet", "cloudformation:DeleteChangeSet", "cloudformation:ExecuteChangeSet"):
            self.assertEqual(allowed[action][0]["Condition"]["StringLike"]["cloudformation:ChangeSetName"][0], "gh-infra-*", action)
        self.assertNotIn("Condition", allowed["cloudformation:DescribeChangeSet"][0])
        (pass_role,) = allowed["iam:PassRole"]
        self.assertEqual(pass_role["Resource"], "CloudFormationExecutionRole.Arn")
        self.assertEqual(pass_role["Condition"], {"StringEquals": {"iam:PassedToService": "cloudformation.amazonaws.com"}})
        self.assertEqual(sorted(allowed["s3:PutObject"][0]["Resource"]), [
            "arn:${AWS::Partition}:s3:::${ArtifactBucketName}/infrastructure/host-control/*",
            "arn:${AWS::Partition}:s3:::${ArtifactBucketName}/infrastructure/templates/*",
        ])
        conditions = [statement["Condition"] for statement in denied["cloudformation:CreateChangeSet"]]
        # These two denies are the only place the execution role is enforced: DescribeChangeSet cannot show it.
        by_sid = {statement.get("Sid"): statement for statement in denied["cloudformation:CreateChangeSet"]}
        for sid, condition in (("DenyChangeSetWithoutExecutionRole", {"Null": {"cloudformation:RoleArn": "true"}}),
                               ("DenyOtherServiceRole",
                                {"StringNotEquals": {"cloudformation:RoleArn": "CloudFormationExecutionRole.Arn"}})):
            self.assertEqual((by_sid[sid]["Effect"], by_sid[sid]["Action"], by_sid[sid]["Resource"], by_sid[sid]["Condition"]),
                             ("Deny", "cloudformation:CreateChangeSet", "*", condition), sid)
        self.assertIn({"Null": {"cloudformation:ImportResourceTypes": "false"}}, conditions)
        template_url = next(condition for condition in conditions if "StringNotLike" in condition)
        self.assertEqual(template_url["Null"], {"cloudformation:TemplateUrl": "false"})
        self.assertTrue(template_url["StringNotLike"]["cloudformation:TemplateUrl"].endswith("/infrastructure/templates/*"))
        self.assertEqual(self.workflow["env"]["INFRASTRUCTURE_ROLE"],
                         "arn:aws:iam::681311246911:role/" + self.expand(self.resources["GitHubInfrastructureRole"]["Properties"]["RoleName"]))

    def test_execution_role_keeps_the_floors(self):
        properties = self.resources["CloudFormationExecutionRole"]["Properties"]
        (trust,) = properties["AssumeRolePolicyDocument"]["Statement"]
        self.assertEqual(trust["Principal"], {"Service": "cloudformation.amazonaws.com"})
        self.assertEqual(self.workflow["env"]["EXECUTION_ROLE"],
                         "arn:aws:iam::681311246911:role/" + self.expand(properties["RoleName"]))
        by_sid = {statement["Sid"]: statement for statement in self.statements("CloudFormationExecutionRole")}

        def denied(*sids):
            return {action for sid in sids for action in
                    (by_sid[sid]["Action"] if isinstance(by_sid[sid]["Action"], list) else [by_sid[sid]["Action"]])}

        for sid, statement in by_sid.items():
            self.assertEqual(statement["Effect"], "Allow" if sid == "AllowByDefault" else "Deny", sid)
        for action in ("secretsmanager:GetSecretValue", "secretsmanager:BatchGetSecretValue", "secretsmanager:PutSecretValue",
                       "ssm:GetParameter*", "ssm:SendCommand", "ssm:*Session", "ec2-instance-connect:*"):
            self.assertIn(action, denied("Floor1DenySecretValues", "Floor1DenyDirectHostControl"))
        self.assertIn("kms:Decrypt", denied("Floor1DenyDirectKeyUse"))
        for action in ("iam:CreateUser", "iam:*AccessKey*", "iam:*LoginProfile*", "iam:CreateOpenIDConnectProvider",
                       "organizations:*", "account:*", "sts:AssumeRole*", "cloudtrail:StopLogging"):
            self.assertIn(action, denied("Floor2DenyPermanentIdentities"))
        passing = by_sid["Floor2DenyPassingRolesToOtherServices"]
        self.assertEqual((passing["Action"], passing["Resource"]), ("iam:PassRole", "*"))
        self.assertEqual(passing["Condition"], {"StringNotEquals": {"iam:PassedToService": ["ec2.amazonaws.com", "dlm.amazonaws.com"]}})
        self.assertEqual(sorted(checker.TRUSTED_SERVICES), ["dlm.amazonaws.com", "ec2.amazonaws.com"])
        managed = by_sid["Floor2DenyUnlistedManagedPolicies"]
        self.assertEqual(managed["Action"], "iam:AttachRolePolicy")
        listed_policies = [self.expand(arn).replace("${AWS::Partition}", "aws") for arn in managed["Condition"]["ArnNotLike"]["iam:PolicyARN"]]
        self.assertEqual(set(listed_policies[:2]), checker.MANAGED_POLICIES)
        outside = by_sid["Floor2DenyIdentitiesOutsideMainStack"]
        self.assertIn("iam:PassRole", outside["Action"])
        self.assertIn("arn:${AWS::Partition}:iam::${AWS::AccountId}:role/${MainStackName}-*", outside["NotResource"])
        guards = by_sid["Floor2DenyGuardIdentities"]["Resource"]
        for name in ("role/${ProjectName}-github-infrastructure", "role/${ProjectName}-cloudformation-execution",
                     "user/${DevelopmentUserName}", "policy/${ProjectName}-codex-development-boundary",
                     "policy/${ProjectName}-codex-development-main-stack-deny"):
            self.assertIn("arn:${AWS::Partition}:iam::${AWS::AccountId}:" + name, guards)
        live = by_sid["Floor3DenyLive"]["Resource"]
        self.assertIn("arn:${AWS::Partition}:ssm:${AWS::Region}:${AWS::AccountId}:document/${ProjectName}-stage-live-runtime", live)
        self.assertIn("arn:${AWS::Partition}:iam::${AWS::AccountId}:role/${MainStackName}-GitHubLivePromotionRole-*", live)
        for action in ("s3:PutBucketPolicy", "s3:PutBucketAcl", "ecr:SetRepositoryPolicy", "ec2:ModifySnapshotAttribute"):
            self.assertIn(action, denied("DenyExternalExposure"))
        self.assertEqual(by_sid["DenyMainStackDeletion"]["Action"], "cloudformation:DeleteStack")

    def test_development_user_may_only_read_the_main_and_automation_stacks(self):
        properties = self.resources["DevelopmentMainStackDeny"]["Properties"]
        self.assertEqual(properties["Users"], ["DevelopmentUserName"])
        self.assertEqual(self.defaults["DevelopmentUserName"], "ai-quant-lab-codex-development")
        (statement,) = properties["PolicyDocument"]["Statement"]
        self.assertEqual(statement["Effect"], "Deny")
        self.assertEqual(sorted(statement["NotAction"]), ["cloudformation:Describe*", "cloudformation:Get*", "cloudformation:List*"])
        self.assertEqual(statement["Resource"], [
            "arn:${AWS::Partition}:cloudformation:${AWS::Region}:${AWS::AccountId}:stack/${MainStackName}/*",
            "arn:${AWS::Partition}:cloudformation:${AWS::Region}:${AWS::AccountId}:stack/${AWS::StackName}/*",
        ])

    def test_workflow_is_an_owner_dispatch_that_builds_without_aws_identity(self):
        self.assertEqual(list(self.workflow[True]), ["workflow_dispatch"])
        self.assertEqual(self.workflow["permissions"], {"contents": "read"})
        jobs = self.workflow["jobs"]
        self.assertEqual(sorted(jobs), ["build", "change_set", "observe"])
        self.assertNotIn("permissions", jobs["build"])
        self.assertNotIn("environment", jobs["build"])
        self.assertEqual(jobs["change_set"]["permissions"], {"contents": "read", "id-token": "write"})
        self.assertEqual(jobs["change_set"]["environment"], "infrastructure-change-set")
        self.assertEqual((jobs["observe"]["uses"], jobs["observe"]["with"]["action"]), ("./.github/workflows/cloud-operations.yml", "status"))
        aws_steps = " ".join(step.get("uses", "") for step in jobs["change_set"]["steps"])
        self.assertNotIn("setup-go", aws_steps)
        self.assertNotIn("pip install", json.dumps(jobs["change_set"]))
        self.assertEqual(self.workflow["env"]["STACK_NAME"], self.defaults["MainStackName"])
        self.assertEqual(self.workflow["env"]["ARTIFACT_BUCKET"], self.defaults["ArtifactBucketName"])
        text = self.workflow_text
        for check in ('test "$EVENT_NAME" = workflow_dispatch', 'test "$WORKFLOW_REF" = refs/heads/main',
                      'test "$ORIGINAL_ACTOR" = "$REPOSITORY_OWNER"', 'test "$TRIGGERING_ACTOR" = "$REPOSITORY_OWNER"',
                      'test "$GITHUB_SHA" = "$EXPECTED_SHA"', 'test "$head" = "$EXPECTED_SHA"',
                      '--role-arn "$EXECUTION_ROLE"', "--disable-rollback", "--include-property-values",
                      "infrastructure-change-set.py preflight", "infrastructure-change-set.py analyze",
                      "printf 'name=gh-infra-%s-%s\\n'", "--if-none-match '*'", '--change-set-id "$ID"',
                      '''test "$(jq -r '.[0]' <<<"$current")" = "$ID"''',
                      '''test "$(jq -r '.[1]' <<<"$current")" = AVAILABLE''',
                      'execute-change-set --stack-name "$STACK_NAME" --change-set-name "$NAME" --disable-rollback'):
            self.assertIn(check, text)
        # Under errexit only the last command of an && list stops the step, so a guard written as `test a && test b`
        # would let execute run on a wrong ID.
        self.assertIsNone(re.search(r"^\s*test [^\n]*&&", text, re.M))
        # The name-bound writes need cloudformation:ChangeSetName, which IAM sees only when a call names the change set
        # (observed in run 39346243278), so no change set call may address it by ARN alone.
        self.assertIsNone(re.search(r'--change-set-name "\$(?:ID|id)"', text))
        calls = re.findall(r"aws cloudformation (?:wait change-set-create-complete|(?:describe|delete|execute)-change-set)[^\n]*", text)
        self.assertGreaterEqual(len(calls), 7)
        for call in calls:
            self.assertIn('--stack-name "$STACK_NAME"', call)
        for forbidden in ("secrets.", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "--template-body", "update-stack",
                          "delete-stack", "continue-update-rollback", "rollback-stack", "cancel-update-stack",
                          "set-stack-policy", "update-termination-protection", "send-command", "pull_request", "workflow_call"):
            self.assertNotIn(forbidden, text)
        for action in re.findall(r"uses:\s*([^\s#]+)", text):
            if not action.startswith("./"):
                self.assertRegex(action, r"@[0-9a-f]{40}$")
        steps = {step.get("name", step.get("uses")): step for step in jobs["change_set"]["steps"]}
        self.assertEqual(steps["Delete the dry-run change set"]["if"], "inputs.mode == 'dry-run' && steps.create.outputs.no_changes != 'true'")
        self.assertEqual(steps["Execute without rollback and wait for the stack"]["if"],
                         "inputs.mode == 'execute' && steps.create.outputs.no_changes != 'true'")
        self.assertTrue(checker.re.fullmatch(r"gh-infra-[0-9]{1,20}-[0-9]{1,5}", "gh-infra-1-1"))


if __name__ == "__main__":
    unittest.main()
