from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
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
        cls.host_bootstrap_script = cls.resources["HostControlAssociation"]["Properties"]["Parameters"]["commands"][0]
        cls.host_control_script = "\n".join((ROOT / "deploy/host" / name).read_text(encoding="utf-8") for name in ("aiql-watchdog","install-control"))
        cls.validation_script = cls.resources["ShioajiValidationAssociation"]["Properties"]["Parameters"]["commands"][0]
        cls.budget_template_text = (ROOT / "deploy/aws/budget-template.yaml").read_text(encoding="utf-8")
        cls.budget_template = yaml.load(cls.budget_template_text, Loader=CloudFormationLoader)
        cls.codex_access_template_path = ROOT / "deploy/aws/codex-development-access.yaml"
        cls.codex_access_template_text = cls.codex_access_template_path.read_text(encoding="utf-8")
        cls.codex_access_template = yaml.load(
            cls.codex_access_template_text,
            Loader=CloudFormationLoader,
        )
        cls.dockerfile = (ROOT / "deploy/container/Dockerfile").read_text(encoding="utf-8")
        cls.entrypoint = (ROOT / "deploy/container/entrypoint.sh").read_text(encoding="utf-8")
        cls.host_gateway = (ROOT / "deploy/host-broker/gateway.py").read_text(encoding="utf-8")
        cls.host_requirements = (ROOT / "deploy/host-broker/requirements.txt").read_text(encoding="utf-8")
        cls.wheelhouse_script = (ROOT / "deploy/host-broker/build-wheelhouse.sh").read_text(encoding="utf-8")
        cls.wheelhouse_locks = {arch: (ROOT / f"deploy/host-broker/wheelhouse-{arch}.sha256").read_text(encoding="utf-8") for arch in ("amd64", "arm64")}
        cls.workflow = (ROOT / ".github/workflows/cloud-runtime.yml").read_text(encoding="utf-8")
        cls.deploy_workflow = (ROOT / ".github/workflows/cloud-deploy.yml").read_text(encoding="utf-8")
        cls.live_promotion_workflow_path = ROOT / ".github/workflows/live-runtime-promotion.yml"
        cls.operations_workflow_path = ROOT / ".github/workflows/cloud-operations.yml"
        cls.agent_runtime_definition = yaml.safe_load(
            (ROOT / "workspace/automation/definitions/paper-day-plan-3.0.0.yaml").read_bytes()
        )
        cls.agent_paper_installer = cls.resources["AgentPaperHostAssociation"]["Properties"]["Parameters"]["commands"][0]

    def test_instance_is_arm_cost_first_and_has_no_inbound_access(self) -> None:
        ami = self.template["Parameters"]["LatestAmiId"]
        self.assertEqual(ami["Type"], "AWS::EC2::Image::Id")
        self.assertRegex(ami["Default"], re.compile(r"^ami-[0-9a-f]+$"))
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

    def test_runtime_control_has_no_local_entrypoint(self) -> None:
        self.assertFalse((ROOT / "scripts/cloud.ps1").exists())
        self.assertTrue(self.operations_workflow_path.exists())
        for retired_path in (
            "cmd/quant-runtime-service",
            "cmd/quant-runtime-deploy",
            "internal/windowsscm",
            "internal/windowscredential",
            "internal/serviceruntime",
            "internal/runtimedeploy",
        ):
            path = ROOT / retired_path
            self.assertFalse(path.exists() and any(item.is_file() for item in path.rglob("*")), retired_path)
        self.assertNotIn("quant-runtime-service", self.dockerfile)

    def test_disabled_multi_day_core_is_tested_in_the_release_image_build(self) -> None:
        self.assertIn("./internal/multidaypaper", self.dockerfile)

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
            "OpenAIPaperDecisionSecret",
            "RuntimeDataVolume",
        ):
            self.assertEqual(
                self.resources[logical_id]["DeletionPolicy"],
                "RetainExceptOnCreate",
            )

    def test_only_four_empty_secret_containers_are_declared(self) -> None:
        secrets = [resource for resource in self.resources.values() if resource["Type"] == "AWS::SecretsManager::Secret"]
        self.assertEqual(len(secrets), 4)
        for secret in secrets:
            self.assertNotIn("SecretString", secret["Properties"])
            self.assertNotIn("GenerateSecretString", secret["Properties"])

    def test_budget_is_kept_in_a_separate_global_stack(self) -> None:
        self.assertFalse(any(resource["Type"] == "AWS::Budgets::Budget" for resource in self.resources.values()))
        budget_resources = self.budget_template["Resources"]
        self.assertEqual(budget_resources["MonthlyCostBudget"]["Type"], "AWS::Budgets::Budget")

    def test_host_control_requires_exact_digest_and_isolates_development(self) -> None:
        user_data = self.resources["RuntimeInstance"]["Properties"]["UserData"]["Fn::Base64"]
        # The Go control plane owns the host actions the bash script used to.
        container = (ROOT / "internal/papercontrol/container.go").read_text(encoding="utf-8")
        actions = (ROOT / "internal/papercontrol/host_actions.go").read_text(encoding="utf-8")
        status = (ROOT / "internal/papercontrol/host_status.go").read_text(encoding="utf-8")
        helpers = (ROOT / "internal/papercontrol/recovery_helpers.go").read_text(encoding="utf-8")
        self.assertIn("^sha256:[a-f0-9]{64}$", helpers)
        self.assertIn("amazon-ecr-credential-helper", user_data)
        self.assertIn("credHelpers", user_data)
        self.assertNotIn("get-login-password", user_data)
        self.assertNotIn("docker login", user_data)
        self.assertIn('"operational", "unless-stopped", "512m"', container)
        self.assertIn('containerEnvironment, restart, memory := environment, "no", "1200m"', container)
        self.assertIn('"exec", developmentContainer, containerRepository + "/bin/entrypoint", "quant-cloud-tool", "--request", request', actions)
        self.assertIn('"python3", "-B", hostToolWorker, "--route", request', actions)
        self.assertIn("{{else}}stopped{{end}}", status)
        self.assertNotIn("target=/run/secrets/SHIOAJI_API_KEY", container)
        association = self.resources["HostControlAssociation"]
        self.assertEqual(association["Type"], "AWS::SSM::Association")
        self.assertEqual(association["Properties"]["WaitForSuccessTimeoutSeconds"], 3600)
        self.assertSetEqual(
            set(association["DependsOn"]),
            {"RuntimeLayoutAssociation", "ShioajiValidationAssociation"},
        )
        self.assertNotIn("cat >/usr/local/bin/aiql-host", user_data)
        self.assertIn("paper.host-broker-required", self.host_control_script)
        # The tmpfs secret directory is root-owned and traversable by the Broker
        # group only (internal/papercontrol/secrets.go).
        secrets = (ROOT / "internal/papercontrol/secrets.go").read_text(encoding="utf-8")
        self.assertIn("os.MkdirAll(runtimeDir, 0o710)", secrets)
        self.assertIn("secretsChown(runtimeDir, 0, brokerGID)", secrets)

    def test_boot_secrets_unit_restores_the_broker_keys_before_docker(self) -> None:
        unit = (ROOT / "deploy/host/aiql-boot-secrets.service").read_text(encoding="utf-8")
        for line in ("RequiresMountsFor=/srv/aiql", "Before=docker.service aiql-host-broker.service", "Type=oneshot", "RemainAfterExit=yes", "ExecStart=/usr/local/bin/aiql-agent-paper refresh-secrets", "WantedBy=multi-user.target"):
            self.assertIn(line + "\n", unit)
        # The copies come from the Owner's root-only files on the host; no network is involved.
        self.assertNotIn("network-online", unit)
        self.assertFalse((ROOT / "deploy/host/aiql-host").exists())
        # Go owns the copy (internal/papercontrol/secrets.go): the Shioaji keys are
        # required for Status, Reconcile and a safety close; FinMind is optional.
        secrets = (ROOT / "internal/papercontrol/secrets.go").read_text(encoding="utf-8")
        self.assertLess(secrets.index('"SHIOAJI_API_KEY"'), secrets.index('"FINMIND_TOKEN"'))
        self.assertIn('"/run/aiql-secrets"', secrets)
        self.assertIn('case "refresh-secrets":', (ROOT / "internal/papercontrol/execute.go").read_text(encoding="utf-8"))
        # A release never fetches a secret: it fails closed when the tmpfs copies
        # are missing, and the Broker keys are checked before the Paper container
        # is created (internal/papercontrol/container.go).
        container = (ROOT / "internal/papercontrol/container.go").read_text(encoding="utf-8")
        self.assertIn("requireShioajiCopies(d.cfg)", container)
        self.assertIn('filepath.Join(secretsDir, "FINMIND_TOKEN")', container)
        self.assertLess(container.index("requireShioajiCopies(d.cfg)"), container.index('"docker", args...'))
        validation = (ROOT / "internal/papercontrol/shioaji_validation.go").read_text(encoding="utf-8")
        self.assertIn('for _, name := range []string{"SHIOAJI_API_KEY", "SHIOAJI_SECRET_KEY"}', validation)

    def test_runtime_data_is_on_retained_ebs_and_container_failure_alarms(self) -> None:
        data_volume = self.resources["RuntimeDataVolume"]
        self.assertEqual(data_volume["Type"], "AWS::EC2::Volume")
        self.assertEqual(data_volume["DeletionPolicy"], "RetainExceptOnCreate")
        self.assertEqual(data_volume["UpdateReplacePolicy"], "Retain")
        self.assertIn("SnapshotId", data_volume["Properties"])
        user_data = self.resources["RuntimeInstance"]["Properties"]["UserData"]["Fn::Base64"]
        self.assertIn("mountpoint -q /srv/aiql", user_data)
        self.assertIn("aiql-watchdog.timer", (ROOT / "internal/papercontrol/install.go").read_text(encoding="utf-8"))
        watchdog = (ROOT / "deploy/host/aiql-watchdog").read_text(encoding="utf-8")
        self.assertIn("/usr/local/bin/aiql-agent-paper heal", watchdog)
        self.assertNotIn("/usr/local/bin/aiql-host", watchdog)
        self.assertNotIn("deploy paper", watchdog)
        # The failed unit and an err-priority journal line are the alert; no cloud metric.
        self.assertNotIn("aws ", watchdog)
        self.assertIn("systemd-cat -t aiql-alert -p err", watchdog)
        self.assertIn("for attempt in $(seq 1 18)", self.host_control_script)
        self.assertIn("if mountpoint -q /srv/aiql", self.host_control_script)
        self.assertIn("! test -e \"$recovery_gate\"", self.host_control_script)
        self.assertNotIn('if mountpoint -q /srv/aiql && ! test -e "$recovery_gate"', self.host_control_script)
        self.assertIn('if mountpoint -q /srv/aiql && test -s /srv/aiql/deployments/paper.current; then', self.host_control_script)
        self.assertIn('if ! test -e "$recovery_gate"; then', self.host_control_script)
        self.assertIn('test -e "$host_broker_required"', self.host_control_script)
        alarm = self.resources["PaperContainerAlarm"]["Properties"]
        self.assertEqual(alarm["MetricName"], "PaperContainerHealthy")
        self.assertEqual(alarm["TreatMissingData"], "breaching")
        live_alarm = self.resources["LiveSkeletonAlarm"]["Properties"]
        self.assertEqual(live_alarm["MetricName"], "LiveSkeletonStopped")
        self.assertEqual(live_alarm["TreatMissingData"], "notBreaching")

    def test_host_broker_release_is_traversable_by_service_user(self) -> None:
        make_release_traversable = self.validation_script.index(
            'chmod 0755 "$release_dir"'
        )
        restart_service = self.validation_script.index(
            "systemctl restart aiql-host-broker.service"
        )
        self.assertLess(make_release_traversable, restart_service)

    def test_image_is_non_root_multi_arch_ready_and_never_embeds_secret_values(self) -> None:
        self.assertIn("GOARCH=$TARGETARCH", self.dockerfile)
        self.assertIn("USER 10001:10001", self.dockerfile)
        self.assertIn("python:3.14.7-alpine3.23@sha256:", self.dockerfile)
        self.assertIn("apk upgrade --no-cache", self.dockerfile)
        self.assertIn("python:3.9.25-slim-bookworm@sha256:", self.dockerfile)
        self.assertIn("AS host-python-deps", self.dockerfile)
        # No private registry anywhere in the build: the Host Broker wheelhouse
        # comes from PyPI for the target CPU and must match the committed lock.
        self.assertNotIn("amazonaws.com", self.dockerfile)
        self.assertIn('bash /host-broker/build-wheelhouse.sh "$TARGETARCH" /wheelhouse /requirements.txt /host-broker', self.dockerfile)
        self.assertIn("sha256sum --check --strict", self.wheelhouse_script)
        self.assertIn("--only-binary=:all:", self.wheelhouse_script)
        for arch, wheel_platform in (("amd64", "x86_64"), ("arm64", "aarch64")):
            lines = self.wheelhouse_locks[arch].splitlines()
            self.assertEqual(len(lines), 6, arch)
            for line in lines:
                self.assertRegex(line, r"^[a-f0-9]{64}  [A-Za-z0-9._-]+\.whl$")
                self.assertIn(wheel_platform, line)
            self.assertEqual(sum("shioaji-1.7.7-cp37-abi3-" in line for line in lines), 1, arch)
            self.assertEqual(sum("PyYAML-6.0.2-cp3" in line for line in lines), 5, arch)
        # Codex native binaries are resolved for the target CPU, never pinned to one.
        self.assertIn("codex-linux-x64", self.dockerfile)
        self.assertIn("codex-linux-arm64", self.dockerfile)
        self.assertIn("--only-binary=:all: --no-index --find-links=/wheelhouse", self.dockerfile)
        self.assertIn("quant-host-tool", self.dockerfile)
        self.assertIn("sed -i 's/\\r$//'", self.dockerfile)
        self.assertIn("shioaji==1.7.7", self.host_requirements)
        self.assertNotIn('"shioaji==', self.dockerfile)
        self.assertNotIn("FINMIND_TOKEN=", self.dockerfile)
        self.assertNotIn("SHIOAJI_API_KEY=", self.dockerfile)
        self.assertIn('/run/secrets/$secret_name', self.entrypoint)
        self.assertIn("/run/aiql-secrets", self.template_text)
        self.assertNotIn("/srv/aiql/secrets", self.template_text)
        self.assertIn("/run/aiql-broker,target=/run/aiql-broker,readonly", self.template_text)
        self.assertNotIn("target=/run/secrets/SHIOAJI_API_KEY", self.template_text)
        self.assertNotIn("target=/run/secrets/SHIOAJI_SECRET_KEY", self.template_text)

    def test_runtime_base_builds_and_exercises_the_upstream_zlib_fix(self) -> None:
        patch = (ROOT / "deploy/container/zlib/zlib-1.3.2-cve-2026-85091.patch").read_text(encoding="utf-8")
        spec = (ROOT / "deploy/container/zlib/zlib.spec").read_text(encoding="utf-8")
        self.assertIn("ubi9/python-314-minimal@sha256:638914ba", self.dockerfile)
        self.assertIn("bb329a0a2cd0274d05519d61c667c062e06990d72e125ee2dfa8de64f0119d16", self.dockerfile)
        self.assertIn("df84af25dc1942490e1d1c899a07619152a46148", patch)
        self.assertIn("state->strm.avail_in = 0", patch)
        self.assertIn("CVE-2026-85091", spec)
        self.assertIn("%{_libdir}/libz.so", spec)
        self.assertIn("%{_libdir}/pkgconfig", spec)
        self.assertIn("rpm -Uvh --replacepkgs /tmp/zlib-patched.rpm", self.dockerfile)
        self.assertIn("verify_zlib_error_state.py", self.dockerfile)
        self.assertIn("runtime-os-base,zlib-rpm-build,runtime-python-base", self.workflow)

    def test_runtime_excludes_node_and_preserves_official_codex_resources(self) -> None:
        runtime = self.dockerfile.split("FROM runtime-python-base AS runtime\n", 1)[1]
        self.assertNotIn("node_modules", runtime)
        self.assertNotIn("/usr/local/bin/node", runtime)
        self.assertIn("! command -v node", runtime)
        self.assertIn("COPY --from=codex-deps /out/codex/ /opt/codex/", runtime)
        self.assertIn("codex --version && codex-responses-api-proxy --help", runtime)
        for asset in ("bin/codex-code-mode-host", "codex-resources/bwrap", "codex-resources/zsh/bin/zsh", "codex-path/rg"):
            self.assertIn("test -x /out/codex/" + asset, self.dockerfile)
        self.assertIn("test -f /out/codex/codex-package.json", self.dockerfile)

    def test_github_oidc_releases_exact_digest_only_when_explicitly_dispatched(self) -> None:
        self.assertIn("workflow_dispatch:", self.workflow)
        self.assertNotIn("\n  push:\n", self.workflow)
        self.assertIn("id-token: write", self.workflow)
        self.assertIn("platforms: linux/arm64", self.workflow)
        self.assertIn("steps.build.outputs.digest", self.workflow)
        self.assertIn("start-image-scan", self.workflow)
        self.assertIn("image-scan-complete", self.workflow)
        self.assertIn("COMPLETE|IN_PROGRESS", self.workflow)
        self.assertIn("reusing existing ECR scan", self.workflow)
        self.assertNotIn("ssm send-command", self.workflow)
        self.assertIn("AWS_RELEASE_DOCUMENT_NAME", self.deploy_workflow)
        self.assertIn("environment: runtime-release", self.workflow)
        self.assertNotIn("AWS-RunShellScript", self.workflow)

    def test_runtime_release_waits_for_the_full_bounded_ssm_operation(self) -> None:
        self.assertNotIn("aws ssm wait command-executed", self.deploy_workflow)
        self.assertIn("for attempt in $(seq 1 380)", self.deploy_workflow)
        self.assertIn('case "$state" in', self.deploy_workflow)
        self.assertIn("Success|Cancelled|Failed|TimedOut) break", self.deploy_workflow)
        self.assertIn('.response_code == 0', self.deploy_workflow)

    def test_cloud_operations_waits_for_terminal_status_without_redispatch(self) -> None:
        workflow = yaml.safe_load((ROOT / ".github/workflows/cloud-operations.yml").read_text(encoding="utf-8"))
        script = next(step["run"] for step in workflow["jobs"]["run-bounded-operation"]["steps"] if step.get("name") == "Run fixed SSM operation")
        bash = str(pathlib.Path(r"C:\Program Files\Git\bin\bash.exe")) if os.name == "nt" else shutil.which("bash")
        if not bash or not pathlib.Path(bash).exists():
            self.skipTest("bash is required for the operations wait contract")
        # Drive the actual workflow shell beyond the old 100-second wait,
        # through a terminal failure, and through its complete bounded timeout.
        harness = r'''
set -euo pipefail
aws() {
  if test "$2" = send-command; then
    echo dispatch >>dispatches
    echo test-command-id
  elif test "$2" = wait; then
    echo 'old waiter expired' >&2
    return 1
  elif [[ "$*" == *"--query Status"* ]]; then
    count=$(cat polls)
    count=$((count + 1))
    echo "$count" >polls
    if test "$count" -le "$FAKE_PENDING_POLLS"; then echo "${FAKE_PENDING_STATUS:-InProgress}"; else echo "$FAKE_TERMINAL"; fi
  else
    count=$(cat polls)
    state="$FAKE_TERMINAL"
    if test "$count" -le "$FAKE_PENDING_POLLS"; then state=InProgress; fi
    printf '{"status":"%s","response_code":%s,"stdout":"result","stderr":""}\n' "$state" "$FAKE_RESPONSE_CODE"
  fi
}
sleep() { return 0; }
''' + script
        for pending, terminal, response_code, success, intermediate in ((12, "Success", 0, True, "InProgress"), (2, "Failed", 1, False, "InProgress"), (2, "Success", 1, False, "InProgress"), (1000, "Success", 0, False, "InProgress"), (3, "Cancelled", -1, False, "Cancelling")):
            with self.subTest(pending=pending, terminal=terminal, response_code=response_code), tempfile.TemporaryDirectory() as directory:
                path = pathlib.Path(directory)
                (path / "polls").write_text("0", encoding="utf-8")
                env = dict(os.environ, FAKE_PENDING_POLLS=str(pending), FAKE_TERMINAL=terminal, FAKE_RESPONSE_CODE=str(response_code), FAKE_PENDING_STATUS=intermediate)
                env.update({name: "test" for name in ("ACTION", "REQUEST", "RUNTIME_ENVIRONMENT", "LINES", "RELATIVE_PATH", "OBJECT_KEY", "INSTANCE_ID", "DOCUMENT_NAME")})
                result = subprocess.run([bash, "-s"], input=harness, text=True, capture_output=True, cwd=directory, env=env, timeout=30)
                self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
                self.assertEqual((path / "dispatches").read_text().splitlines(), ["dispatch"])
                self.assertEqual(int((path / "polls").read_text()), min(pending + 1, 200))

    def test_portfolio_operations_require_exact_host_and_terminal_receipts(self) -> None:
        workflow = yaml.safe_load((ROOT / ".github/workflows/cloud-operations.yml").read_text(encoding="utf-8"))
        script = next(step["run"] for step in workflow["jobs"]["run-bounded-operation"]["steps"] if step.get("name") == "Run fixed SSM operation")
        bash = str(pathlib.Path(r"C:\Program Files\Git\bin\bash.exe")) if os.name == "nt" else shutil.which("bash")
        if not bash or not pathlib.Path(bash).exists():
            self.skipTest("bash is required for the bounded operation receipt contract")
        host_sha = "a" * 64
        image = "sha256:" + "b" * 64
        prepared = {"status":"portfolio_candidate_prepared","release_id":"release-1","image_digest":image,"paper_changed":False}
        migrated = {"status":"portfolio_paper_configured","release_id":"release-1","image_digest":image,
                    "timers_enabled_active":True,"runtime_started":"not_observed","full_cycle_completed":"not_observed","live_effect":"none"}
        cases = (
            ("status",f"host-control bundle_sha256={host_sha} script_sha256={'c'*64}\n",host_sha,True),
            ("status",f"host-control bundle_sha256={'d'*64} script_sha256={'c'*64}\n",host_sha,False),
            ("status","host-control unavailable\n",host_sha,False),
            ("paper-daily-prepare",json.dumps(prepared)+"\n","",True),
            ("paper-daily-prepare",json.dumps(dict(prepared,paper_changed=True))+"\n","",False),
            ("paper-daily-migrate",json.dumps(migrated)+"\n","",True),
            ("paper-daily-migrate",json.dumps(dict(migrated,release_id="another"))+"\n","",False),
            ("paper-daily-migrate",json.dumps(dict(migrated,runtime_started=True))+"\n","",False),
        )
        harness = r'''
set -euo pipefail
aws() {
  if test "$2" = send-command; then echo test-command-id
  elif [[ "$*" == *"--query Status"* ]]; then echo Success
  else printf '%s\n' "$FAKE_SSM_RESULT"
  fi
}
sleep() { return 0; }
''' + script
        for action, stdout, expected_host, accepted in cases:
            with self.subTest(action=action,stdout=stdout[:70],accepted=accepted), tempfile.TemporaryDirectory() as directory:
                result_value={"status":"Success","response_code":0,"stdout":stdout,"stderr":""}
                env=dict(os.environ, ACTION=action, REQUEST="_", RUNTIME_ENVIRONMENT="development", LINES="200",
                         RELATIVE_PATH="result.json", OBJECT_KEY="release-1", INSTANCE_ID="test", DOCUMENT_NAME="test",
                         EXPECTED_HOST_BUNDLE_SHA256=expected_host, FAKE_SSM_RESULT=json.dumps(result_value),
                         GITHUB_STEP_SUMMARY=str(pathlib.Path(directory)/"summary.md"))
                result=subprocess.run([bash,"-s"],input=harness,text=True,capture_output=True,cwd=directory,env=env,timeout=20)
                self.assertEqual(result.returncode==0,accepted,result.stdout+result.stderr)

    def test_infrastructure_changes_are_on_demand_and_broker_is_retired(self) -> None:
        for retired_path in (
            ".github/workflows/infrastructure-change.yml",
            "deploy/aws/infrastructure-change-template.yaml",
            "deploy/aws/infrastructure_change_broker.py",
            "deploy/aws/classify_infrastructure_change.py",
            "deploy/aws/build_infrastructure_change_broker.py",
            "workspace/decisions/2026-08-14-cloud-only-automatic-runtime.md",
            "workspace/decisions/2026-08-16-automatic-safe-infrastructure-change.md",
            "workspace/decisions/2026-08-20-on-demand-cloud-deployment.md",
        ):
            self.assertFalse((ROOT / retired_path).exists(), retired_path)

        decision = (
            ROOT / "workspace/decisions/2026-10-18-aws-access-and-infrastructure-automation.md"
        ).read_text(encoding="utf-8")
        for statement in (
            "本決定取代 `workspace/decisions/2026-08-24-bounded-codex-development-aws-access.md`",
            "IAM User `ai-quant-lab-codex-development` 及其唯一一把長期 Access Key 繼續有效",
            "`credential_process` 在程序記憶體中取用",
            "互動式開發 Agent 只能使用 `--profile ai-quant-lab-codex-development`",
            "Runtime Release 仍然是明確 dispatch、GitHub OIDC 短期身分與 exact digest",
            "本決定不授予 Paper、Live、Risk、Broker 或 Execution 權限",
            "`transaction_authority=false`、`live_effect=none`",
            "## Owner 憑證交付例外：廢除",
        ):
            self.assertIn(statement, decision)

    def test_codex_development_access_is_long_lived_but_hard_bounded(self) -> None:
        template = self.codex_access_template
        self.assertNotIn("TargetStackName", template.get("Parameters", {}))
        resources = template["Resources"]
        user = resources["CodexDevelopmentUser"]
        boundary = resources["CodexDevelopmentBoundary"]

        self.assertEqual(boundary["Type"], "AWS::IAM::ManagedPolicy")
        self.assertEqual(user["Type"], "AWS::IAM::User")
        self.assertEqual(user["Properties"]["UserName"], "ai-quant-lab-codex-development")
        self.assertEqual(
            user["Properties"]["PermissionsBoundary"],
            {"Ref": "CodexDevelopmentBoundary"},
        )
        self.assertEqual(user["Properties"]["ManagedPolicyArns"], [{"Ref": "CodexDevelopmentBoundary"}])
        self.assertFalse(any(resource["Type"] == "AWS::IAM::AccessKey" for resource in resources.values()))

        def as_list(value: object) -> list[str]:
            if value is None:
                return []
            return [value] if isinstance(value, str) else list(value)

        statements = boundary["Properties"]["PolicyDocument"]["Statement"]
        by_sid = {statement["Sid"]: statement for statement in statements}
        self.assertEqual(len(by_sid), len(statements))

        allow = [statement for statement in statements if statement["Effect"] == "Allow"]
        self.assertEqual(
            allow,
            [{"Sid": "AllowByDefault", "Effect": "Allow", "Action": "*", "Resource": "*"}],
        )

        def denied(*sids: str) -> set[str]:
            actions: set[str] = set()
            for sid in sids:
                statement = by_sid[sid]
                self.assertEqual(statement["Effect"], "Deny", sid)
                self.assertNotIn("NotAction", statement, sid)
                actions.update(as_list(statement.get("Action")))
            return actions

        floor1 = denied("Floor1DenySecretValues", "Floor1DenyDirectKeyUse", "Floor1DenyHostControl")
        for action in (
            "secretsmanager:*GetSecretValue",
            "secretsmanager:PutSecretValue",
            "ssm:GetParameter*",
            "kms:Decrypt",
            "kms:GenerateDataKey*",
            "ssm:SendCommand",
            "ssm:*Session",
            "ssm:Start*",
            "ec2-instance-connect:*",
        ):
            self.assertIn(action, floor1)
        self.assertEqual(
            by_sid["Floor1DenyDirectKeyUse"]["Condition"],
            {"StringNotEquals": {"kms:ViaService": "ec2.${AWS::Region}.amazonaws.com"}},
        )

        floor2 = denied("Floor2DenyIdentityAndEscalation")
        for action in (
            "iam:Create*",
            "iam:Attach*",
            "iam:Put*",
            "iam:PassRole",
            "iam:Update*",
            "sts:AssumeRole",
            "sts:GetFederationToken",
            "sts:GetSessionToken",
            "organizations:*",
            "cloudtrail:StopLogging",
        ):
            self.assertIn(action, floor2)

        access_stack = by_sid["Floor2DenyAccessStackChanges"]
        self.assertEqual(access_stack["Effect"], "Deny")
        self.assertNotIn("Action", access_stack)
        self.assertEqual(
            sorted(as_list(access_stack["NotAction"])),
            ["cloudformation:Describe*", "cloudformation:Get*", "cloudformation:List*"],
        )
        self.assertEqual(
            as_list(access_stack["Resource"]),
            [
                "arn:${AWS::Partition}:cloudformation:${AWS::Region}:${AWS::AccountId}"
                ":stack/${AWS::StackName}/*"
            ],
        )

        live = by_sid["Floor3DenyLiveStaging"]
        self.assertEqual(live["Effect"], "Deny")
        self.assertEqual(as_list(live["Action"]), ["ssm:*"])
        self.assertEqual(
            as_list(live["Resource"]),
            [
                "arn:${AWS::Partition}:ssm:${AWS::Region}:${AWS::AccountId}"
                ":document/${ProjectName}-stage-live-runtime"
            ],
        )

        floor4 = denied(
            "Floor4DenyIrreversibleDeletion",
            "Floor4DenyExternalExposure",
            "Floor4DenyProductionComputeChanges",
        )
        for action in (
            "cloudformation:DeleteStack",
            "cloudformation:SetStackPolicy",
            "cloudformation:UpdateTerminationProtection",
            "cloudwatch:DeleteAlarms",
            "ecr:BatchDeleteImage",
            "logs:DeleteLogGroup",
            "s3:PutBucketPolicy",
            "s3:PutBucketPublicAccessBlock",
            "ec2:TerminateInstances",
            "ec2:StopInstances",
        ):
            self.assertIn(action, floor4)
        self.assertEqual(
            by_sid["Floor4DenyProductionComputeChanges"]["Condition"],
            {"StringNotEquals": {"aws:ResourceTag/aiql-agent-scratch": "true"}},
        )
        for sid in (
            "Floor4DenyBucketLifecycleOutsideScratch",
            "Floor4DenyObjectDeletionOutsideDevelopment",
        ):
            self.assertEqual(by_sid[sid]["Effect"], "Deny", sid)
            self.assertIn("NotResource", by_sid[sid], sid)
        self.assertEqual(by_sid["Floor4DenyScratchTagForgery"]["Effect"], "Deny")

    def test_paper_and_live_are_separate_services_and_live_is_inert(self) -> None:
        layout = self.resources["RuntimeLayoutAssociation"]["Properties"]["Parameters"]["commands"][0]
        self.assertIn("/srv/aiql/paper/runtime", layout)
        self.assertIn("/srv/aiql/live/runtime", layout)
        container = (ROOT / "internal/papercontrol/container.go").read_text(encoding="utf-8")
        actions = (ROOT / "internal/papercontrol/host_actions.go").read_text(encoding="utf-8")
        status = (ROOT / "internal/papercontrol/host_status.go").read_text(encoding="utf-8")
        self.assertIn('case "paper":\n\t\treturn cfg.Paper, nil', container)
        self.assertIn('return "aiql-" + environment, nil', container)
        self.assertIn('for _, environment := range []string{"paper", "live", "development"}', status)
        # The running Paper is stopped before its replacement starts.
        self.assertLess(container.index('"docker", "stop", "-t", "20", name'), container.index('"docker", "start", name'))
        self.assertIn('containerEnvironment, restart, memory = "operational", "unless-stopped", "512m"', container)
        self.assertIn('"--env", "AIQL_ENVIRONMENT=" + containerEnvironment', container)
        self.assertIn('case "live":\n\t\trestart, memory = "no", "512m"', container)
        self.assertIn("AIQL_TRANSACTION_AUTHORITY=false", container)
        self.assertIn("AIQL_LIVE_EFFECT=none", container)
        # Only the Paper branch installs the Broker and mounts its socket; the
        # Live skeleton gets no Shioaji copy and no Broker.
        paper_branch = container.split('case "paper":', 2)[2].split('case "live":', 1)[0]
        live_branch = container.split('case "live":', 1)[1].split("}", 1)[0]
        self.assertIn("requireShioajiCopies", paper_branch)
        self.assertIn("/run/aiql-broker", paper_branch)
        self.assertNotIn("SHIOAJI", live_branch)
        self.assertNotIn("aiql-broker", live_branch)
        self.assertIn('return nil, fail("live_start_forbidden")', actions)
        self.assertIn('host["live_skeleton_stopped"] = !liveRunning', status)
        self.assertIn('"live_skeleton_stopped":%s', self.host_control_script)
        self.assertIn("docker stop -t 20 aiql-live", self.host_control_script)

    def test_paper_dashboard_is_local_read_only_and_uses_runtime_secret_stdin(self) -> None:
        actions = (ROOT / "internal/papercontrol/host_actions.go").read_text(encoding="utf-8")
        status = (ROOT / "internal/papercontrol/host_status.go").read_text(encoding="utf-8")
        runner = (ROOT / "deploy/host/aiql-dashboard-paper-run").read_text(encoding="utf-8")
        unit = (ROOT / "deploy/host/aiql-dashboard.service").read_text(encoding="utf-8")
        self.assertIn('dashboardUnit        = "aiql-dashboard.service"', actions)
        self.assertIn('dashboardRunnerPath  = "/usr/local/bin/aiql-dashboard-paper-run"', actions)
        self.assertIn("aiql-dashboard.service", self.dockerfile)
        self.assertIn("deploy/host/aiql-dashboard-paper-run", self.dockerfile)
        self.assertIn('SECRET_FILE="${SECRETS_DIR:-/etc/aiql/secrets}/DASHBOARD_GOOGLE_OAUTH"', runner)
        self.assertNotIn("aws ", runner)
        self.assertIn("--env AIQL_DASHBOARD_GOOGLE_OAUTH_FROM_STDIN=true", runner)
        self.assertIn("--env AIQL_DASHBOARD_MODE=paper", runner)
        # Bridge networking keeps the IMDS hop limit effective for the internet-facing
        # Dashboard; only loopback 8088 is published on the Host for cloudflared.
        self.assertIn("--env AIQL_DASHBOARD_LISTEN=0.0.0.0:8088", runner)
        self.assertIn("--network bridge", runner)
        self.assertIn("--publish 127.0.0.1:8088:8088", runner)
        self.assertIn("--env AIQL_DASHBOARD_PUBLIC_URL=https://paper.aiquantstack.com", runner)
        self.assertIn("--env AIQL_DASHBOARD_RUNTIME_DB=/var/lib/aiql/runtime.sqlite3", runner)
        self.assertIn("--env AIQL_DASHBOARD_OPERATION_LOG_DB=/var/lib/aiql/operation-log.sqlite3", runner)
        # The Go heap is held under the 256 MiB container limit, leaving room for
        # SQLite and runtime memory outside it, so GC tightens before an OOM kill.
        self.assertIn("--memory 256m", runner)
        self.assertIn("--env GOMEMLIMIT=192MiB", runner)
        self.assertIn("--mount type=bind,source=/srv/aiql/paper/runtime,target=/var/lib/aiql,readonly", runner)
        self.assertIn('readonly PAPER_CONTAINER=aiql-operational', runner)
        self.assertIn('/usr/local/bin/aiql-agent-paper configuration-mounts | tail -n 1', runner)
        self.assertNotIn('aiql-host ', runner)
        self.assertIn('sqlite3.connect("file:"+sys.argv[1]+"?mode=ro",uri=True)', runner)
        self.assertLess(runner.index('sqlite3.connect'), runner.index('cat "$SECRET_FILE"'))
        self.assertNotIn("--network host", runner)
        self.assertNotIn("0.0.0.0:8088:8088", runner)
        self.assertNotIn("google_client_secret", runner)
        self.assertIn("ExecStart=/usr/local/bin/aiql-dashboard-paper-run", unit)
        self.assertIn("After=docker.service network-online.target cloudflared.service", unit)
        self.assertNotIn("0.0.0.0:8088", unit)
        # Issue #102: keep the sandbox, bound restarts in [Unit], never pull at run time,
        # and keep the image referenced across Host image prunes.
        unit_section, service_section = unit.split("[Service]", 1)
        self.assertIn("ProtectHome=true", service_section)
        self.assertIn("StartLimitIntervalSec=0", unit_section)
        self.assertNotIn("StartLimit", service_section)
        self.assertIn("RestartSec=30s", service_section)
        self.assertNotIn("docker pull", runner)
        self.assertIn("docker image inspect", runner)
        self.assertIn("aiql-dashboard-image-pin", runner)
        self.assertIn("AIQL_DASHBOARD_CONFIGURATION=", runner)
        # The Go status keeps the Dashboard rows: health endpoint, files and free
        # space, the classified journal and the read-only schema probe.
        self.assertIn('dashboardHealthURL   = "http://127.0.0.1:8088/healthz"', actions)
        self.assertIn('"root_avail_kib"', status)
        self.assertIn('"data_avail_kib"', status)
        self.assertIn('"journalctl", "-u", dashboardUnit, "-n", "20", "--no-pager", "-o", "cat"', status)
        self.assertIn('"/opt/venv/bin/python", "-c", dashboardSchemaProbe', status)
        self.assertIn('?mode=ro', status)

    def test_live_promotion_is_manual_and_reuses_the_exact_paper_digest(self) -> None:
        self.assertTrue(self.live_promotion_workflow_path.exists())
        workflow = self.live_promotion_workflow_path.read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("environment: live-release", workflow)
        self.assertIn("github.actor == github.repository_owner", workflow)
        self.assertIn("github.triggering_actor == github.repository_owner", workflow)
        self.assertIn("inputs.approval == 'stage-stopped-live'", workflow)
        self.assertIn("AWS_LIVE_PROMOTION_ROLE_ARN", workflow)
        self.assertIn("AWS_LIVE_PROMOTION_DOCUMENT_NAME", workflow)
        self.assertNotIn("docker/build-push-action", workflow)
        self.assertNotIn("amazon-ecr-login", workflow)
        self.assertNotIn("IMAGE", workflow)

        actions = (ROOT / "internal/papercontrol/host_actions.go").read_text(encoding="utf-8")
        stage = actions.split("func (d *Deployment) StageLive(", 1)[1].split("\n}\n", 1)[0]
        self.assertIn('deploymentPointer(d.cfg, "paper")', stage)
        self.assertIn('d.createContainer(ctx, "live", image, false)', stage)
        self.assertIn('string(state) != "running healthy"', stage)
        self.assertIn('string(running) != image', stage)
        self.assertIn('"docker", "inspect"', stage)
        self.assertIn('"aiql-live"', stage)
        self.assertIn('"exited"', stage)
        self.assertNotIn('"start"', stage)

        document = self.resources["LivePromotionDocument"]
        self.assertIn("stage-live", str(document))
        role = self.resources["GitHubLivePromotionRole"]
        self.assertIn("environment:live-release", str(role["Properties"]["AssumeRolePolicyDocument"]))
        self.assertIn("LivePromotionDocument", str(role["Properties"]["Policies"]))
        self.assertNotIn("RuntimeReleaseDocument", str(role["Properties"]["Policies"]))

    def test_remote_operations_are_oidc_bounded_and_keep_data_in_aws(self) -> None:
        source = self.operations_workflow_path.read_text(encoding="utf-8")
        self.assertIn("id-token: write", source)
        self.assertIn("AWS_OPERATIONS_DOCUMENT_NAME", source)
        self.assertIn("environment: cloud-operations", source)
        self.assertIn("sync-data", source)
        self.assertIn("run-tool", source)
        self.assertIn("run-host-tool", source)
        self.assertIn("status", source)
        self.assertNotIn("AWS-RunShellScript", source)
        self.assertNotIn("aws sso", source.lower())
        self.assertNotIn("AWS_ACCESS_KEY_ID", source)
        operations_document = self.resources["CloudOperationsDocument"]
        self.assertEqual(operations_document["Properties"]["UpdateMethod"], "NewVersion")
        self.assertIn("allowedValues", str(operations_document))
        self.assertIn("sync-data", str(operations_document))
        self.assertIn("run-tool", str(operations_document))
        self.assertIn("run-host-tool", str(operations_document))
        self.assertIn("status", str(operations_document))
        self.assertNotIn("s3://", self.host_control_script)
        self.assertIn("sync-data) exit 2 ;;", str(operations_document))
        for environment in ("development", "paper", "live"):
            self.assertIn(environment, source)
            self.assertIn(environment, str(operations_document))
        self.assertNotIn("\n          - operational\n", source)

    def test_status_reports_all_agent_paper_timers_without_mutating_them(self) -> None:
        # The Go status observes the whole trading timer and service set
        # (recovery_wake.go through recovery_helpers.go) and the host units
        # (host_status.go); none of those files mutates a unit.
        helpers = (ROOT / "internal/papercontrol/recovery_helpers.go").read_text(encoding="utf-8")
        status = (ROOT / "internal/papercontrol/host_status.go").read_text(encoding="utf-8")
        wake = (ROOT / "internal/papercontrol/recovery_wake.go").read_text(encoding="utf-8")
        observe = (ROOT / "internal/papercontrol/observe.go").read_text(encoding="utf-8")
        for unit in (
            "aiql-agent-paper-session.timer",
            "aiql-agent-paper-decision-premarket.timer",
            "aiql-agent-paper-decision-intraday.timer",
            "aiql-agent-paper-eod.timer",
            "aiql-portfolio-paper-tick.timer",
            "aiql-agent-paper-session.service",
            "aiql-agent-paper-failure-safety.service",
            "aiql-agent-paper-eod.service",
        ):
            self.assertIn(f'"{unit}"', helpers)
        self.assertIn('"--property=Id,LoadState,UnitFileState,ActiveState,Job,InvocationID,Result,ExecMainStatus"', helpers)
        self.assertIn('"safe_for_resume"', wake)
        self.assertIn('"aiql-daily-review.timer", "aiql-daily-review.service", dashboardUnit', status)
        for source in (status, wake, observe):
            for verb in ("enable", "disable", "start", "stop", "restart"):
                self.assertNotIn(f'"systemctl", "{verb}"', source)
                self.assertNotIn(f'{{"{verb}"', source)

    def test_status_reports_agent_paper_service_last_result(self) -> None:
        status = (ROOT / "internal/papercontrol/host_status.go").read_text(encoding="utf-8")
        self.assertIn('"--property=Id,LoadState,UnitFileState,ActiveState,Result,ExecMainStatus,ActiveEnterTimestamp,InactiveEnterTimestamp"', status)
        # A unit systemd did not answer is unknown, never invented.
        self.assertIn('units[name] = map[string]any{"LoadState": "unknown"}', status)

    def test_host_control_has_no_unescaped_bash_defaults_inside_fn_sub(self) -> None:
        for expression in (
            "${load_state:-unknown}",
            "${unit_file_state:-unknown}",
            "${active_state:-unknown}",
        ):
            self.assertNotIn(expression, self.host_bootstrap_script)
        # Fn::Sub must resolve real references; escaped Bash expressions are
        # literals and may evolve without a second variable-name registry.
        self.assertLessEqual(
            {value for value in re.findall(r"\$\{([^}]+)\}", self.host_bootstrap_script) if not value.startswith("!")},
            set(self.template["Parameters"]) | set(self.resources) | {"AWS::Region"},
        )

    def test_risk_and_broker_workspace_state_is_persistent_and_recovery_gated(self) -> None:
        container = (ROOT / "internal/papercontrol/container.go").read_text(encoding="utf-8")
        actions = (ROOT / "internal/papercontrol/host_actions.go").read_text(encoding="utf-8")
        execute = (ROOT / "internal/papercontrol/execute.go").read_text(encoding="utf-8")
        self.assertIn('var containerWorkspaceMounts = []string{"data", "risk", "execution", "broker", "automation", "qa"}', container)
        self.assertIn('",target=/opt/aiql/workspace/"+dir', container)
        self.assertIn('for _, dir := range []string{"automation", "qa"}', container)
        self.assertIn('seed+":/opt/aiql/workspace/"+dir+"/."', container)
        # A Recovery Gate refuses to start or stop Paper and closes the legacy
        # Host Tool route; only the recovery entry removes it.
        self.assertEqual(actions.count('fail("recovery_gate_present")'), 4)
        self.assertIn('c.recovery.lock(ctx, "control.lock")', actions)
        self.assertIn('case "complete-recovery":', execute)
        self.assertNotIn("Remove(c.recovery.gate)", actions)
        self.assertNotIn("Remove(d.gate)", actions)
        self.assertNotIn('rm -f "$recovery_gate"', self.host_control_script)


    def test_paper_image_adapter_is_only_reachable_through_go_authorization(self) -> None:
        # The image apply, the Shioaji validation and the host actions have one
        # Go owner; no bash copy and no separate image authorization remain.
        self.assertFalse((ROOT / "deploy/host/aiql-host").exists())
        execute = (ROOT / "internal/papercontrol/execute.go").read_text(encoding="utf-8")
        self.assertNotIn("authorize-paper-image", execute)
        self.assertFalse((ROOT / "internal/papercontrol/deployment_adapter.go").exists())
        actions = (ROOT / "internal/papercontrol/host_actions.go").read_text(encoding="utf-8")
        for retired in ("apply_paper_image", "apply-paper-image", "validate_shioaji_candidate", "aiql-validate-shioaji", "reclaim_unused_docker_images", "aiql-install-host-broker"):
            self.assertNotIn(retired, actions)
        self.assertIn('"python3", "-B", hostToolWorker, "--route", request', actions)
        self.assertIn('"market-read-control.lock"), 0)', actions)
        self.assertLess(actions.index('if environment == "live" {\n\t\treturn nil, fail("live_start_forbidden")'), actions.index('fail("recovery_gate_present")'))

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
        self.assertIn('rm -f "$agent_paper_context"', self.validation_script)
        self.assertIn(
            "agent-paper-candidate-validation-context.yaml",
            self.validation_script,
        )
        self.assertNotIn(
            "agent-paper-broker-context.json",
            self.validation_script,
        )
        self.assertNotIn(
            "Agent Paper context already exists; candidate validation fails closed",
            self.validation_script,
        )
        self.assertNotIn("activate_ca", self.validation_script)
        self.assertNotIn("place_order", self.validation_script)
        self.assertIn('"execution-submit"', self.host_gateway)
        self.assertIn("AGENT_PAPER_CONTEXT", self.host_gateway)
        self.assertIn("AGENT_PAPER_ORDER_ID", self.host_gateway)
        self.assertIn('"--confirm-simulation"', self.host_gateway)
        self.assertIn('"execution-cancel"', self.host_gateway)
        self.assertIn('"--confirm-taiwan-ip" in options', self.host_gateway)
        self.assertIn('"broker": {', self.host_gateway)
        self.assertIn('"market": {"quote", "contracts", "opening-observation", "session-evidence"}', self.host_gateway)

    def test_data_model_adapter_keeps_broker_and_secret_isolation(self) -> None:
        # The Go owners of the data and model capabilities never reach the
        # Development Tool, the Broker keys or a cloud login.
        for name in ("capability_model.go", "capability_input.go", "capability_market.go", "capability_rehearsal.go"):
            script = (ROOT / "internal/papercontrol" / name).read_text(encoding="utf-8")
            self.assertNotIn('quant-cloud-tool', script, name)
            self.assertNotIn('SHIOAJI_API_KEY', script, name)
            self.assertNotIn('SHIOAJI_SECRET_KEY', script, name)
            self.assertNotIn('aws sso login', script, name)
        self.assertIn('User=aiql-broker', self.validation_script)
        self.assertIn('Group=aiql-runtime', self.validation_script)
        self.assertIn('SupplementaryGroups=aiql-broker', self.validation_script)
        self.assertIn('RuntimeDirectoryPreserve=yes', self.validation_script)

    def test_agent_control_is_owned_by_the_host_bundle(self) -> None:
        execute = (ROOT / "internal/papercontrol/execute.go").read_text(encoding="utf-8")
        self.assertIn('case "install":', execute)
        self.assertIn("c.installUnits(ctx)", execute)
        bundle = (ROOT / "scripts/build-host-control.py").read_text(encoding="utf-8")
        self.assertIn("aiql-agent-paper", bundle)
        self.assertNotIn('"aiql-host"', bundle)

    def test_agent_paper_has_bounded_release_gated_control_actions(self) -> None:
        operations = self.resources['CloudOperationsDocument']['Properties']['Content']
        allowed = operations['parameters']['Action']['allowedValues']
        workflow = self.operations_workflow_path.read_text(encoding='utf-8')
        for action,command in {
            'agent-paper-status':'status', 'agent-paper-recovery-status':'recovery-status',
            'agent-paper-rehearse':'rehearse', 'paper-portfolio-rehearse':'portfolio-rehearse',
            'agent-paper-trial-deactivate':'trial-deactivate', 'agent-paper-deactivate':'deactivate',
            'agent-paper-safe-close':'safe-close', 'agent-paper-replay-entry':'replay-entry',
            'agent-paper-recovery-order':'recovery-order', 'paper-release-recover':'recover-release',
        }.items():
            self.assertIn(action, allowed)
            self.assertIn(action, workflow)
            self.assertIn(f'{action}) sudo /usr/local/bin/aiql-agent-paper {command}', str(operations))
        for retired in ('agent-paper-prepare-release','agent-paper-activate','agent-paper-rehearse-premarket-input','agent-paper-rehearse-intraday-input'):
            self.assertNotIn(retired,allowed)
            self.assertNotIn(retired,workflow)
        portfolio = (ROOT / 'internal/papercontrol/capability_portfolio.go').read_text(encoding='utf-8')
        for guard in ('"paper-portfolio", "rehearse-open"','"--initialize-if-missing"','value["broker_order_created"] != false','value["transaction_authority"] != false','value["pending_order"] != false'):
            self.assertIn(guard,portfolio)
        self.assertFalse((ROOT / 'deploy/host/aiql-paper-tools').exists())
        self.assertIn('paper-release-recover',workflow)
        self.assertIn('test "$WORKFLOW_REF" = refs/heads/main',workflow)

    def test_stale_context_cleanup_is_bound_to_go_recovery(self) -> None:
        operations = self.resources['CloudOperationsDocument']['Properties']['Content']
        self.assertIn('agent-paper-recovery-cleanup-context', operations['parameters']['Action']['allowedValues'])
        self.assertIn('agent-paper-recovery-cleanup-context) sudo /usr/local/bin/aiql-agent-paper recover-stale-context',str(operations))
        self.assertIn('case "recover-stale-context":',(ROOT / "internal/papercontrol/execute.go").read_text(encoding="utf-8"))

    def test_agent_paper_definition_declares_daily_activation_target(self) -> None:
        definition = self.agent_runtime_definition
        self.assertEqual(definition["paper_day_plan_schema_version"], 2)
        self.assertEqual(definition["timezone"], "Asia/Taipei")
        self.assertEqual(definition["phases"]["session"]["start_at"], "08:35")
        self.assertNotIn("recovery_override", definition)
        self.assertEqual(definition["phases"]["intraday_decision"]["apply_at"], "11:20")
        self.assertEqual(definition["phases"]["close"]["primary_flatten_at"], "13:43")
        self.assertEqual(definition["phases"]["close"]["independent_safety_at"], "13:44")
        self.assertEqual(definition["limits"]["maximum_total_contracts"], 1)
        self.assertEqual(definition["limits"]["maximum_switches_per_day"], 0)
        self.assertEqual(definition["operation"]["session_timeout_grace_minutes"], 5)
        self.assertTrue(definition["simulation"])
        self.assertEqual(definition["live_effect"], "none")

    def test_bootstrap_retries_until_fixed_egress_ip_is_ready(self) -> None:
        user_data = self.resources["RuntimeInstance"]["Properties"]["UserData"]["Fn::Base64"]
        self.assertIn("dnf install -y docker jq awscli amazon-ecr-credential-helper && break", user_data)
        self.assertIn("rpm -q docker jq awscli amazon-ecr-credential-helper", user_data)

    def test_ec2_user_data_stays_within_aws_limit(self) -> None:
        user_data = self.resources["RuntimeInstance"]["Properties"]["UserData"]["Fn::Base64"]
        self.assertLessEqual(len(user_data.encode("utf-8")), 16_384)


if __name__ == "__main__":
    unittest.main()
