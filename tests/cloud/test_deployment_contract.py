from __future__ import annotations

import hashlib
import pathlib
import re
import unittest

import yaml


ROOT = pathlib.Path(__file__).resolve().parents[2]


class CloudFormationLoader(yaml.SafeLoader):
    pass


def _construct_intrinsic(loader: CloudFormationLoader, _suffix: str, node: yaml.Node):
    if isinstance(node, yaml.ScalarNode):
        return loader.construct_scalar(node)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node)
    return loader.construct_mapping(node)


CloudFormationLoader.add_multi_constructor("!", _construct_intrinsic)


class CloudDeploymentContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.template_text = (ROOT / "deploy/aws/template.yaml").read_text(encoding="utf-8")
        cls.template = yaml.load(cls.template_text, Loader=CloudFormationLoader)
        cls.resources = cls.template["Resources"]
        cls.host_control_script = cls.resources["HostControlAssociation"]["Properties"]["Parameters"]["commands"][0]
        cls.validation_script = cls.resources["ShioajiValidationAssociation"]["Properties"]["Parameters"]["commands"][0]
        cls.budget_template_text = (ROOT / "deploy/aws/budget-template.yaml").read_text(encoding="utf-8")
        cls.budget_template = yaml.load(cls.budget_template_text, Loader=CloudFormationLoader)
        cls.dockerfile = (ROOT / "deploy/container/Dockerfile").read_text(encoding="utf-8")
        cls.entrypoint = (ROOT / "deploy/container/entrypoint.sh").read_text(encoding="utf-8")
        cls.host_gateway = (ROOT / "deploy/host-broker/gateway.py").read_text(encoding="utf-8")
        cls.host_requirements = (ROOT / "deploy/host-broker/requirements.txt").read_text(encoding="utf-8")
        cls.workflow = (ROOT / ".github/workflows/cloud-runtime.yml").read_text(encoding="utf-8")
        cls.local_control = (ROOT / "scripts/cloud.ps1").read_text(encoding="utf-8")
        cls.diagnostic_definition_path = ROOT / "workspace/automation/definitions/one-time-aws-diagnostic-paper.yaml"
        cls.diagnostic_definition_bytes = cls.diagnostic_definition_path.read_bytes()
        cls.diagnostic_definition = yaml.safe_load(cls.diagnostic_definition_bytes)

    def test_instance_is_arm_cost_first_and_has_no_inbound_access(self) -> None:
        self.assertEqual(self.template["Parameters"]["InstanceType"]["Default"], "t4g.small")
        instance = self.resources["RuntimeInstance"]["Properties"]
        self.assertEqual(instance["MetadataOptions"]["HttpTokens"], "required")
        self.assertEqual(instance["MetadataOptions"]["HttpPutResponseHopLimit"], 1)
        self.assertFalse(instance["NetworkInterfaces"][0]["AssociatePublicIpAddress"])
        security_group = self.resources["RuntimeSecurityGroup"]["Properties"]
        self.assertNotIn("SecurityGroupIngress", security_group)
        resource_types = {resource["Type"] for resource in self.resources.values()}
        self.assertIn("AWS::EC2::EIP", resource_types)
        self.assertIn("AWS::EC2::EIPAssociation", resource_types)
        self.assertNotIn("AWS::EC2::NatGateway", resource_types)
        self.assertFalse(any(value.startswith("AWS::RDS::") for value in resource_types))
        self.assertFalse(any(value.startswith("AWS::ElasticLoadBalancing") for value in resource_types))

    def test_dlm_description_uses_only_aws_supported_characters(self) -> None:
        description = self.resources["DailySnapshotPolicy"]["Properties"]["Description"]
        self.assertRegex(description, re.compile(r"^[0-9A-Za-z _-]+$"))

    def test_stateful_resources_are_removed_if_initial_stack_creation_fails(self) -> None:
        for logical_id in (
            "ArtifactBucket",
            "RuntimeLogGroup",
            "FinMindSecret",
            "ShioajiApiKeySecret",
            "ShioajiSecretKeySecret",
            "RuntimeDataVolume",
        ):
            self.assertEqual(
                self.resources[logical_id]["DeletionPolicy"],
                "RetainExceptOnCreate",
            )

    def test_only_three_empty_secret_containers_are_declared(self) -> None:
        secrets = [resource for resource in self.resources.values() if resource["Type"] == "AWS::SecretsManager::Secret"]
        self.assertEqual(len(secrets), 3)
        for secret in secrets:
            self.assertNotIn("SecretString", secret["Properties"])
            self.assertNotIn("GenerateSecretString", secret["Properties"])

    def test_budget_is_kept_in_a_separate_global_stack(self) -> None:
        self.assertFalse(any(resource["Type"] == "AWS::Budgets::Budget" for resource in self.resources.values()))
        budget_resources = self.budget_template["Resources"]
        self.assertEqual(budget_resources["MonthlyCostBudget"]["Type"], "AWS::Budgets::Budget")
        self.assertIn("Invoke-AwsInRegion -TargetRegion 'us-east-1'", self.local_control)

    def test_host_control_requires_exact_digest_and_isolates_development(self) -> None:
        user_data = self.resources["RuntimeInstance"]["Properties"]["UserData"]["Fn::Base64"]
        host_control = self.host_control_script
        self.assertIn("@sha256:[a-f0-9]{64}", host_control)
        self.assertIn("amazon-ecr-credential-helper", user_data)
        self.assertIn("credHelpers", user_data)
        self.assertNotIn("get-login-password", user_data)
        self.assertNotIn("docker login", user_data)
        self.assertIn("memory=512m", host_control)
        self.assertIn("memory=1200m", host_control)
        self.assertIn("run-tool REQUEST_BASE64URL", host_control)
        self.assertIn("run-host-tool REQUEST_BASE64URL", host_control)
        self.assertIn(
            "docker exec aiql-development /opt/aiql/bin/entrypoint quant-cloud-tool",
            host_control,
        )
        self.assertNotIn("docker exec aiql-development quant-cloud-tool", host_control)
        self.assertIn("{{else}}stopped{{end}}", host_control)
        self.assertIn("operational rollback requires the approved exact digest", host_control)
        self.assertNotIn("target=/run/secrets/SHIOAJI_API_KEY", host_control)
        association = self.resources["HostControlAssociation"]
        self.assertEqual(association["Type"], "AWS::SSM::Association")
        self.assertEqual(association["Properties"]["WaitForSuccessTimeoutSeconds"], 600)
        self.assertEqual(association["DependsOn"], "ShioajiValidationAssociation")
        self.assertNotIn("cat >/usr/local/bin/aiql-host", user_data)
        self.assertIn("operational.host-broker-required", host_control)
        self.assertIn(
            "install -d -o root -g aiql-broker -m 0710 /run/aiql-secrets",
            host_control,
        )
        self.assertNotIn("install -d -m 0700 /run/aiql-secrets", host_control)

    def test_runtime_data_is_on_retained_ebs_and_container_failure_alarms(self) -> None:
        data_volume = self.resources["RuntimeDataVolume"]
        self.assertEqual(data_volume["Type"], "AWS::EC2::Volume")
        self.assertEqual(data_volume["DeletionPolicy"], "RetainExceptOnCreate")
        self.assertEqual(data_volume["UpdateReplacePolicy"], "Retain")
        self.assertIn("SnapshotId", data_volume["Properties"])
        user_data = self.resources["RuntimeInstance"]["Properties"]["UserData"]["Fn::Base64"]
        self.assertIn("mountpoint -q /srv/aiql", user_data)
        self.assertIn("aiql-watchdog.timer", self.host_control_script)
        self.assertIn("aiql-host deploy operational", self.host_control_script)
        self.assertIn('test "$(cat "$current")" != "$image"', self.host_control_script)
        self.assertIn("for attempt in $(seq 1 18)", self.host_control_script)
        self.assertIn("if mountpoint -q /srv/aiql", self.host_control_script)
        self.assertIn("! test -e \"$recovery_gate\"", self.host_control_script)
        self.assertIn('test -e "$host_broker_required"', self.host_control_script)
        alarm = self.resources["OperationalContainerAlarm"]["Properties"]
        self.assertEqual(alarm["MetricName"], "OperationalContainerHealthy")
        self.assertEqual(alarm["TreatMissingData"], "breaching")

    def test_host_broker_release_is_traversable_by_service_user(self) -> None:
        make_release_traversable = self.validation_script.index(
            'chmod 0755 "$release_dir"'
        )
        restart_service = self.validation_script.index(
            "systemctl restart aiql-host-broker.service"
        )
        self.assertLess(make_release_traversable, restart_service)

    def test_image_is_non_root_arm64_ready_and_never_embeds_secret_values(self) -> None:
        self.assertIn("GOARCH=$TARGETARCH", self.dockerfile)
        self.assertIn("USER 10001:10001", self.dockerfile)
        self.assertIn("cgr.dev/chainguard/python:latest-dev@sha256:", self.dockerfile)
        self.assertIn("python:3.9.25-slim-bookworm@sha256:", self.dockerfile)
        self.assertIn("AS host-python-deps", self.dockerfile)
        self.assertIn("quant-host-tool", self.dockerfile)
        self.assertIn("sed -i 's/\\r$//'", self.dockerfile)
        self.assertIn("shioaji==1.7.2", self.host_requirements)
        self.assertNotIn('"shioaji==', self.dockerfile)
        self.assertNotIn("FINMIND_TOKEN=", self.dockerfile)
        self.assertNotIn("SHIOAJI_API_KEY=", self.dockerfile)
        self.assertIn('/run/secrets/$secret_name', self.entrypoint)
        self.assertIn("/run/aiql-secrets", self.template_text)
        self.assertNotIn("/srv/aiql/secrets", self.template_text)
        self.assertIn("/run/aiql-broker,target=/run/aiql-broker,readonly", self.template_text)
        self.assertNotIn("target=/run/secrets/SHIOAJI_API_KEY", self.template_text)
        self.assertNotIn("target=/run/secrets/SHIOAJI_SECRET_KEY", self.template_text)

    def test_github_oidc_is_development_only_and_cannot_run_arbitrary_shell(self) -> None:
        self.assertIn("id-token: write", self.workflow)
        self.assertIn("platforms: linux/arm64", self.workflow)
        self.assertIn("steps.build.outputs.digest", self.workflow)
        self.assertIn("AWS_DEVELOPMENT_DOCUMENT_NAME", self.workflow)
        self.assertNotIn("deploy-operational", self.workflow)
        self.assertNotIn("AWS-RunShellScript", self.workflow)
        self.assertNotIn("AWS_ACCESS_KEY_ID", self.workflow)
        self.assertNotIn("AWS_SECRET_ACCESS_KEY", self.workflow)
        trust = self.resources["GitHubDeployRole"]["Properties"]["AssumeRolePolicyDocument"]
        self.assertIn("environment:development", str(trust))
        self.assertIn("GitHubOwnerId", str(trust))
        self.assertIn("GitHubRepositoryId", str(trust))
        role_policy = str(self.resources["GitHubDeployRole"]["Properties"]["Policies"])
        self.assertNotIn("AWS-RunShellScript", role_policy)
        self.assertIn("ecr:BatchGetImage", role_policy)
        document = self.resources["DevelopmentDeployDocument"]
        self.assertIn("deploy development", str(document))
        self.assertNotIn("deploy operational", str(document))

    def test_local_control_uses_sso_profile_and_ssm_not_ssh(self) -> None:
        self.assertIn("[string]$Profile = 'ai-quant-lab'", self.local_control)
        self.assertIn("$env:PYTHONUTF8 = '1'", self.local_control)
        self.assertIn("$env:AWS_CLI_FILE_ENCODING = 'UTF-8'", self.local_control)
        self.assertIn("ssm send-command", self.local_control)
        self.assertIn('$parameters = "commands=$Command"', self.local_control)
        self.assertNotIn("ssh ", self.local_control.lower())
        self.assertNotIn("aws configure", self.local_control.lower())
        self.assertNotIn("$($Arguments -join ' ')", self.local_control)
        self.assertNotIn("@{ commands = @($Command) } | ConvertTo-Json", self.local_control)
        self.assertIn("rollback operational $ImageDigest", self.local_control)
        self.assertIn("validate-shioaji $ImageDigest", self.local_control)
        self.assertIn("run-host-tool $encoded", self.local_control)
        self.assertIn("$waitExitCode = $LASTEXITCODE", self.local_control)
        self.assertIn("get-command-invocation", self.local_control)
        self.assertIn("--network none --memory 128m", self.template_text)

    def test_snapshot_restore_unmounts_before_replacement_and_leaves_reconcile_gate(self) -> None:
        self.assertIn("'restore-data'", self.local_control)
        self.assertIn("-ApproveDataRestore is required", self.local_control)
        unmount = self.local_control.index("umount /srv/aiql")
        replacement = self.local_control.index('"DataSnapshotId=$SnapshotId"')
        remount = self.local_control.index("mountpoint -q /srv/aiql || sudo mount /srv/aiql")
        self.assertLess(unmount, replacement)
        self.assertLess(replacement, remount)
        self.assertIn("RECOVERY_REQUIRES_RECONCILIATION", self.local_control)
        self.assertIn("/var/lib/aiql-host/RECOVERY_REQUIRES_RECONCILIATION", self.local_control)
        gate = self.local_control.index("sudo install -m 0600 /dev/null /var/lib/aiql-host/RECOVERY_REQUIRES_RECONCILIATION")
        stop_watchdog = self.local_control.index("sudo systemctl stop aiql-watchdog.timer")
        lock = self.local_control.index("sudo flock -x /var/lib/aiql-host/control.lock")
        inner_fail_closed = self.local_control.index("set -euo pipefail", lock)
        self.assertLess(gate, stop_watchdog)
        self.assertLess(stop_watchdog, lock)
        self.assertLess(lock, inner_fail_closed)
        self.assertLess(inner_fail_closed, unmount)
        self.assertIn("--entrypoint quant-cloud-runtime", self.local_control)
        self.assertIn("complete-recovery", self.local_control)
        self.assertIn("-ApproveReconciliation confirms Broker Status/Reconcile", self.local_control)

    def test_risk_and_broker_workspace_state_is_persistent_and_recovery_gated(self) -> None:
        user_data = self.host_control_script
        for state_dir in ("risk", "execution", "broker", "automation"):
            self.assertIn(f"target=/opt/aiql/workspace/{state_dir}", user_data)
        self.assertIn("seed_workspace_state", user_data)
        self.assertIn("operational recovery requires approved Broker reconciliation", user_data)
        self.assertIn('CONTROL_LOCK="/var/lib/aiql-host/control.lock"', user_data)
        self.assertIn("flock -x 9", user_data)
        self.assertIn(
            "recovery in progress; only status, logs, and complete-recovery are allowed",
            user_data,
        )
        start_watchdog = user_data.index("systemctl start aiql-watchdog.timer")
        clear_gate = user_data.index('rm -f "$RECOVERY_GATE"')
        self.assertLess(start_watchdog, clear_gate)

    def test_images_needed_for_exact_digest_rollback_are_not_expired(self) -> None:
        repository = self.resources["RuntimeRepository"]["Properties"]
        self.assertEqual(repository["ImageTagMutability"], "IMMUTABLE")
        self.assertNotIn("LifecyclePolicy", repository)

    def test_shioaji_candidate_validation_is_fixed_read_only_and_ephemeral(self) -> None:
        user_data = self.host_control_script
        association = self.resources["ShioajiValidationAssociation"]
        self.assertEqual(association["Type"], "AWS::SSM::Association")
        self.assertEqual(association["Properties"]["Name"], "AWS-RunShellScript")
        self.assertEqual(association["Properties"]["WaitForSuccessTimeoutSeconds"], 600)
        self.assertIn("/usr/local/bin/aiql-validate-shioaji", self.validation_script)
        self.assertIn("mode: production_read_only", self.validation_script)
        self.assertIn("read_only_login_approved: true", self.validation_script)
        self.assertIn("subscribe_trade: false", self.validation_script)
        self.assertIn("transaction_authority=false live_effect=none", self.validation_script)
        self.assertIn("--read-only --security-opt no-new-privileges:true --cap-drop ALL", self.validation_script)
        self.assertIn("quant-host-tool broker capabilities", self.validation_script)
        self.assertIn("quant-host-tool market contracts", self.validation_script)
        self.assertIn(
            "--output /opt/aiql/workspace/data/market/realtime/cloud-release-shioaji-candidate-validation-contracts.json",
            self.validation_script,
        )
        self.assertIn('rm -f "$market_artifact"', self.validation_script)
        self.assertIn("aiql-install-host-broker", self.validation_script)
        self.assertIn("aiql-host-broker.service", self.validation_script)
        self.assertIn(
            "rm -f /run/aiql-secrets/SHIOAJI_API_KEY /run/aiql-secrets/SHIOAJI_SECRET_KEY",
            self.validation_script,
        )
        self.assertIn("only-binary=:all:", self.dockerfile)
        self.assertIn("%s_validation=failed code=%s exception_type=%s", self.validation_script)
        self.assertEqual(self.validation_script.count("sed -n '/^{/,$p'"), 3)
        self.assertIn(
            "select(.schema_version == \"1\" and .status == \"ok\" and .data.fetch_contract == false",
            self.validation_script,
        )
        self.assertIn(
            "select(.schema_version == \"1\" and .status == \"ok\" and .data.sdk_version == $version",
            self.validation_script,
        )
        self.assertIn("quant-host-tool broker simulation-instrument", self.validation_script)
        self.assertIn(".data.production_accessed == false", self.validation_script)
        self.assertIn('rm -f "$diagnostic_context"', self.validation_script)
        self.assertIn("start_container development", user_data)
        self.assertNotIn("activate_ca", self.validation_script)
        self.assertNotIn("place_order", self.validation_script)
        self.assertIn('"execution-submit"', self.host_gateway)
        self.assertIn("DIAGNOSTIC_CONTEXT", self.host_gateway)
        self.assertIn("DIAGNOSTIC_ORDER_ID", self.host_gateway)
        self.assertIn('"--confirm-simulation"', self.host_gateway)
        self.assertNotIn('"execution-cancel"', self.host_gateway)
        self.assertIn('"--confirm-taiwan-ip" in options', self.host_gateway)
        self.assertIn('"broker": {', self.host_gateway)
        self.assertIn('"market": {"quote", "contracts", "session-evidence"}', self.host_gateway)

    def test_diagnostic_paper_host_path_is_operational_bounded_and_shared_non_root(self) -> None:
        association = self.resources["DiagnosticPaperHostAssociation"]
        script = association["Properties"]["Parameters"]["commands"][0]
        self.assertIn("require_healthy_operational", script)
        self.assertIn("RECOVERY_REQUIRES_RECONCILIATION", script)
        self.assertIn("quant-cloud-runtime schedule-diagnostic-paper", script)
        self.assertIn("quant-cloud-runtime diagnostic-paper-status", script)
        self.assertNotIn("quant-cloud-runtime observe-diagnostic-paper", script)
        self.assertNotIn("quant-cloud-runtime submit-diagnostic-paper", script)
        self.assertNotIn("quant-cloud-tool", script)
        self.assertIn("User=aiql-broker", self.validation_script)
        self.assertIn("Group=aiql-runtime", self.validation_script)
        self.assertIn("SupplementaryGroups=aiql-broker", self.validation_script)

    def test_one_time_diagnostic_runs_inside_aws_without_interactive_login(self) -> None:
        association = self.resources["DiagnosticPaperHostAssociation"]
        script = association["Properties"]["Parameters"]["commands"][0]
        self.assertIn("aiql-diagnostic-paper.service", script)
        self.assertIn("aiql-diagnostic-paper.timer", script)
        self.assertIn("OnCalendar=Mon..Fri *-*-* 08:45:00 Asia/Taipei", script)
        self.assertIn("Persistent=true", script)
        self.assertIn("ExecStartPre=/usr/local/bin/aiql-watchdog", script)
        self.assertIn("ExecStart=/usr/local/bin/aiql-diagnostic-paper scheduled-run", script)
        self.assertIn("systemctl disable --now aiql-diagnostic-paper.timer", script)
        self.assertIn("diagnostic-paper-notification-attempted", script)
        self.assertIn("diagnostic-paper-notifications", script)
        self.assertIn(".details.review_present == true", script)
        self.assertNotIn("queue-result OUTCOME SUMMARY", script)
        self.assertNotIn("aws sso login", script)
        self.assertNotIn("--profile ai-quant-lab", script)

    def test_one_time_diagnostic_emails_every_outcome_and_stops_after_flat_completion(self) -> None:
        role_policy = str(self.resources["RuntimeInstanceRole"]["Properties"]["Policies"])
        self.assertIn("sns:Publish", role_policy)
        association = self.resources["DiagnosticPaperHostAssociation"]
        script = association["Properties"]["Parameters"]["commands"][0]
        self.assertIn("quant-cloud-runtime schedule-diagnostic-paper", script)
        self.assertIn("quant-cloud-runtime diagnostic-paper-status", script)
        self.assertIn("aws sns publish", script)
        self.assertIn("AI Quant Lab 診斷 Paper 結果", script)
        self.assertIn("cash_no_submission", script)
        self.assertIn("failed_closed", script)
        self.assertIn("completed_transaction_safe_edge_unknown", script)
        self.assertIn("systemctl disable --now aiql-diagnostic-paper.timer", script)
        self.assertNotIn("SHIOAJI_API_KEY", script)
        self.assertNotIn("SHIOAJI_SECRET_KEY", script)

    def test_one_time_diagnostic_definition_is_unattended_mock_first_and_not_active(self) -> None:
        definition = self.diagnostic_definition
        self.assertEqual(
            hashlib.sha256(self.diagnostic_definition_bytes).hexdigest(),
            "307760c0a2e8d81ce22eb46d8bdc60242bc26df74cfacfc683c37495cb2fe6df",
        )
        self.assertEqual(definition["scheduler"]["owner"], "aws_systemd")
        self.assertEqual(definition["scheduler"]["desired_status"], "PENDING_OPERATIONAL_RELEASE")
        self.assertEqual(definition["scheduler"]["weekdays_at"], "08:45")
        self.assertEqual(definition["authority"]["local_aws_login_dependency"], "forbidden")
        self.assertEqual(definition["authority"]["strategy_signal"], "forbidden")
        self.assertEqual(definition["rehearsal"]["data"], "mock")
        self.assertEqual(definition["rehearsal"]["broker_effect"], "none")
        self.assertTrue(definition["rehearsal"]["runs_before_every_attempt"])
        self.assertEqual(definition["runtime"]["entry_side"], "Buy")
        self.assertEqual(definition["runtime"]["exit_side"], "Sell")
        self.assertEqual(definition["runtime"]["quantity"], 1)
        self.assertTrue(definition["notifications"]["every_attempt"])
        self.assertEqual(definition["notifications"]["ambiguous_delivery_retry"], "forbidden")

    def test_bootstrap_retries_until_fixed_egress_ip_is_ready(self) -> None:
        user_data = self.resources["RuntimeInstance"]["Properties"]["UserData"]["Fn::Base64"]
        self.assertIn("dnf install -y docker jq awscli amazon-ecr-credential-helper && break", user_data)
        self.assertIn("rpm -q docker jq awscli amazon-ecr-credential-helper", user_data)

    def test_ec2_user_data_stays_within_aws_limit(self) -> None:
        user_data = self.resources["RuntimeInstance"]["Properties"]["UserData"]["Fn::Base64"]
        self.assertLessEqual(len(user_data.encode("utf-8")), 16_384)


if __name__ == "__main__":
    unittest.main()
