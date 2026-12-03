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


class CloudDeploymentContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.host_control_script = "\n".join((ROOT / "deploy/host" / name).read_text(encoding="utf-8") for name in ("aiql-watchdog","install-control"))
        cls.dockerfile = (ROOT / "deploy/container/Dockerfile").read_text(encoding="utf-8")
        cls.entrypoint = (ROOT / "deploy/container/entrypoint.sh").read_text(encoding="utf-8")
        cls.host_gateway = (ROOT / "deploy/host-broker/gateway.py").read_text(encoding="utf-8")
        cls.host_requirements = (ROOT / "deploy/host-broker/requirements.txt").read_text(encoding="utf-8")
        cls.wheelhouse_script = (ROOT / "deploy/host-broker/build-wheelhouse.sh").read_text(encoding="utf-8")
        cls.wheelhouse_locks = {arch: (ROOT / f"deploy/host-broker/wheelhouse-{arch}.sha256").read_text(encoding="utf-8") for arch in ("amd64", "arm64")}
        cls.container = (ROOT / "internal/papercontrol/container.go").read_text(encoding="utf-8")
        cls.agent_runtime_definition = yaml.safe_load(
            (ROOT / "workspace/automation/definitions/paper-day-plan-4.0.0.yaml").read_bytes()
        )


    def test_windows_runtime_service_stays_retired(self) -> None:
        self.assertFalse((ROOT / "scripts/cloud.ps1").exists())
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


    def test_host_control_requires_exact_digest_and_isolates_development(self) -> None:
        # The Go control plane owns the host actions the bash script used to.
        container = (ROOT / "internal/papercontrol/container.go").read_text(encoding="utf-8")
        actions = (ROOT / "internal/papercontrol/host_actions.go").read_text(encoding="utf-8")
        status = (ROOT / "internal/papercontrol/host_status.go").read_text(encoding="utf-8")
        helpers = (ROOT / "internal/papercontrol/recovery_helpers.go").read_text(encoding="utf-8")
        self.assertIn("^sha256:[a-f0-9]{64}$", helpers)
        self.assertIn('"operational", "unless-stopped", "768m"', container)
        self.assertIn('containerEnvironment, restart, memory := environment, "no", "1200m"', container)
        self.assertIn('"exec", developmentContainer, containerRepository + "/bin/entrypoint", "quant-cloud-tool", "--request", request', actions)
        self.assertIn('"python3", "-B", hostToolWorker, "--route", request', actions)
        self.assertIn("{{else}}stopped{{end}}", status)
        self.assertNotIn("target=/run/secrets/SHIOAJI_API_KEY", container)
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

    def test_watchdog_heals_through_go_and_alerts_in_the_journal(self) -> None:
        self.assertIn("aiql-watchdog.timer", (ROOT / "internal/papercontrol/install.go").read_text(encoding="utf-8"))
        watchdog = (ROOT / "deploy/host/aiql-watchdog").read_text(encoding="utf-8")
        self.assertIn("/usr/local/bin/aiql-agent-paper heal", watchdog)
        self.assertNotIn("/usr/local/bin/aiql-host", watchdog)
        self.assertNotIn("deploy paper", watchdog)
        # The failed unit and an err-priority journal line are the alert; no cloud metric.
        self.assertNotIn("aws ", watchdog)
        self.assertIn("systemd-cat -t aiql-alert -p err", watchdog)
        self.assertIn("for attempt in $(seq 1 18)", self.host_control_script)
        # /srv/aiql is a plain directory on a local host unless the Owner mounts
        # a volume there; the release pointer alone decides whether to heal.
        self.assertNotIn("mountpoint -q /srv/aiql", self.host_control_script)
        self.assertIn("! test -e \"$recovery_gate\"", self.host_control_script)
        # A Paper the Owner stopped is neither healed nor reported (the record
        # stop paper writes, in the host state directory).
        self.assertIn('owner_stopped=/var/lib/aiql-host/paper.stopped-by-owner', self.host_control_script)
        # The record counts only while it names the same exited container at
        # the same finish time; tests/cloud/test_watchdog.py runs the cases.
        self.assertIn("dk inspect --format '{{.Id}} {{.State.Status}} {{.State.FinishedAt}}' \"$paper_container\"", self.host_control_script)
        # Every docker call is bounded, and the unit backstops a run that hangs.
        self.assertIn('timeout "$docker_timeout" docker "$@"', watchdog)
        self.assertIn("TimeoutStartSec=45min", (ROOT / "deploy/host/aiql-watchdog.service").read_text(encoding="utf-8"))
        self.assertIn('"paper_stopped_by_owner":%s', self.host_control_script)
        # A Live skeleton with a process is stopped; one that started is recorded.
        self.assertIn('created|exited|dead) ;;', self.host_control_script)
        self.assertIn('live_ran=/var/lib/aiql-host/live.ran', self.host_control_script)
        self.assertIn('const ownerStoppedMarker = "paper.stopped-by-owner"', (ROOT / "internal/papercontrol/host_actions.go").read_text(encoding="utf-8"))
        self.assertIn('if ! test -e "$recovery_gate"; then', self.host_control_script)
        self.assertIn('test -e "$host_broker_required"', self.host_control_script)


    def test_line_notification_is_a_separate_push_only_unit(self) -> None:
        service = (ROOT / "deploy/host/aiql-line-notify.service").read_text(encoding="utf-8")
        timer = (ROOT / "deploy/host/aiql-line-notify.timer").read_text(encoding="utf-8")
        for line in ("Type=oneshot", "ExecStart=/usr/local/bin/aiql-agent-paper line-notify run", "TimeoutStartSec=90s", "Nice=10", "IOSchedulingClass=idle"):
            self.assertIn(line + "\n", service)
        # Second 40 of every minute, away from the trading tick at second 0.
        for line in ("OnCalendar=*:*:40", "AccuracySec=1s", "WantedBy=timers.target"):
            self.assertIn(line + "\n", timer)
        # Nothing hangs off the notifier and it hangs off nothing: no unit waits
        # for it, restarts with it or runs because it failed, and systemd hands
        # it no secret (the program reads the Owner's two files itself).
        for relation in ("OnFailure=", "OnSuccess=", "Requires=", "BindsTo=", "PartOf=", "Before=", "Conflicts=",
                         "ExecStartPre=", "ExecStartPost=", "ExecStopPost=", "Restart=", "Environment", "LoadCredential"):
            self.assertNotIn(relation, service + timer, relation)
        for path in sorted((ROOT / "deploy/host").iterdir()):
            if path.is_file() and not path.name.startswith("aiql-line-notify"):
                self.assertNotIn("line-notify", path.read_text(encoding="utf-8"), path.name)
        # The trading units are written by Go. Only line_notify.go spells the
        # unit names and the two secret file names: no generated unit names the
        # notifier, the files are never copied to the tmpfs the containers
        # mount, and nothing passes them to a container or to the Host Broker.
        sources = {path.name: path.read_text(encoding="utf-8") for path in sorted((ROOT / "internal/papercontrol").glob("*.go")) if not path.name.endswith("_test.go")}
        for literal in ("aiql-line-notify", "LINE_CHANNEL_TOKEN", "LINE_OWNER_ID"):
            self.assertEqual([name for name, text in sources.items() if literal in text], ["line_notify.go"], literal)
        for path in (ROOT / "deploy/container/Dockerfile", ROOT / "deploy/container/entrypoint.sh", ROOT / "deploy/host-broker/gateway.py",
                     ROOT / "deploy/host/aiql-agent-deploy", ROOT / "deploy/aws-host/template.yaml"):
            text = path.read_text(encoding="utf-8")
            for literal in ("LINE_CHANNEL_TOKEN", "LINE_OWNER_ID", "line-notify"):
                self.assertNotIn(literal, text, f"{path.name}: {literal}")
        # The bundle ships both units and only the timer is ever started, in
        # two places: a plain install after its commit, and a paired upgrade
        # as the last step of its normal path. A paired install by itself, a
        # rollback and the paths that finish an interrupted upgrade (which
        # change no scheduler) never start it.
        build = (ROOT / "scripts/build-host-control.py").read_text(encoding="utf-8")
        self.assertIn('"aiql-line-notify.service", "aiql-line-notify.timer"', build)
        install = sources["install.go"]
        self.assertIn('lineNotifyService: "/etc/systemd/system/" + lineNotifyService, lineNotifyTimer: "/etc/systemd/system/" + lineNotifyTimer', install)
        self.assertIn('if intent.PairedRequest == "" && intent.Scope == "bundle" {\n\t\ti.startLineNotify(ctx)\n', install)
        self.assertLess(install.index('intent.Phase = "committed"'), install.index("i.startLineNotify(ctx)"))
        upgrade = sources["deployment_upgrade.go"]
        self.assertLess(upgrade.index("err = d.clearPending()"), upgrade.index("installer.startLineNotify(ctx)"))
        self.assertEqual({name: text.count("startLineNotify(ctx)") for name, text in sources.items() if "startLineNotify(ctx)" in text},
                         {"install.go": 1, "deployment_upgrade.go": 1})
        self.assertIn('case "line-notify":', (ROOT / "internal/papercontrol/execute.go").read_text(encoding="utf-8"))

    def test_bot_data_sync_is_a_timed_data_only_unit_that_only_the_bot_actions_switch(self) -> None:
        # workspace/decisions/2026-11-17-bot-data-sync.md, section 二.
        service = (ROOT / "deploy/host/aiql-bot-data.service").read_text(encoding="utf-8")
        timer = (ROOT / "deploy/host/aiql-bot-data.timer").read_text(encoding="utf-8")
        for line in ("Type=oneshot", "ExecStart=/usr/local/bin/aiql-agent-paper bot-data run", "TimeoutStartSec=35min", "Nice=10", "IOSchedulingClass=idle",
                     # A run that was killed leaves no container fetching into the folder the old Paper syncs at 08:15.
                     "ExecStopPost=-/usr/bin/docker rm -f aiql-market-data-sync",
                     "After=network-online.target docker.service", "Wants=network-online.target"):
            self.assertIn(line + "\n", service, line)
        # The Owner approved these eight runs on weekdays, Taipei time; another
        # time or one more run is a new decision.
        self.assertEqual([line for line in timer.splitlines() if line.startswith("On")],
                         [f"OnCalendar=Mon..Fri *-*-* {clock}:00 Asia/Taipei" for clock in
                          ("07:40", "07:50", "08:00", "14:02", "14:12", "14:22", "14:32", "15:12")])
        for line in ("AccuracySec=1s", "[Install]", "WantedBy=timers.target"):
            self.assertIn(line + "\n", timer, line)
        # Only the timer starts the service, a missed run is not made up after
        # a boot, and nothing hangs off the job: no unit waits for it, restarts
        # with it or runs because it failed, and systemd hands it no secret.
        self.assertNotIn("[Install]", service)
        for relation in ("OnFailure=", "OnSuccess=", "Requires=", "BindsTo=", "PartOf=", "Before=", "Conflicts=", "Persistent", "OnBootSec", "OnStartupSec",
                         "OnUnitActiveSec", "ExecStartPre=", "ExecStartPost=", "Restart=", "Environment", "LoadCredential", "User=", "SHIOAJI", "FINMIND"):
            self.assertNotIn(relation, service + timer, relation)
        for path in sorted((ROOT / "deploy/host").iterdir()):
            if path.is_file() and not path.name.startswith("aiql-bot-data"):
                for literal in ("bot-data", "aiql-market-data-sync"):
                    self.assertNotIn(literal, path.read_text(encoding="utf-8"), f"{path.name}: {literal}")
        # Each run falls in the window of the step it is for, and the bars are
        # asked only while the market data service takes that request.
        sources = {path.name: path.read_text(encoding="utf-8") for path in sorted((ROOT / "internal/papercontrol").glob("*.go")) if not path.name.endswith("_test.go")}
        job = sources["bot_data.go"]

        def clock(name: str) -> str:
            found = re.findall(r"^\t" + name + r'\s*= "([0-9]{2}:[0-9]{2})"$', job, re.M)
            self.assertEqual(len(found), 1, name)
            return found[0]

        windows = {step: (clock(f"botData{step}From"), clock(f"botData{step}Until")) for step in ("Public", "Bars", "Compare")}
        self.assertEqual(windows, {"Public": ("07:40", "08:10"), "Bars": ("14:00", "14:50"), "Compare": ("15:05", "16:00")})
        runs = re.findall(r"^OnCalendar=Mon\.\.Fri \*-\*-\* ([0-9]{2}:[0-9]{2}):00 Asia/Taipei$", timer, re.M)
        self.assertEqual([[step for step, (opens, closes) in windows.items() if opens <= run < closes] for run in runs],
                         [["Public"]] * 3 + [["Bars"]] * 4 + [["Compare"]])
        market = (ROOT / "tools/market/lib/service.py").read_text(encoding="utf-8")
        self.assertIn('SESSION_EVIDENCE_OPENS = "13:45"\nSESSION_EVIDENCE_CLOSES = "14:55"\n', market)
        self.assertTrue("13:45" <= windows["Bars"][0] < windows["Bars"][1] <= "14:55")
        # The old Paper syncs the same folder at 08:15 and captures TX itself
        # from 14:00 with ten minutes to do it: the job is out of the folder
        # before the first and writes the TX file only after the second.
        self.assertLess(windows["Public"][1], "08:15")
        self.assertEqual(clock("botDataBasisOwnFrom"), "14:20")
        # Only bot_data.go spells the unit names and the container's name. The
        # timer is switched in bots.go alone: on by `bot-start`, off with the
        # last bot. No install, upgrade, heal or Paper path starts or stops it,
        # and the Agent's command document cannot run the job by hand.
        for literal in ("aiql-bot-data", "aiql-market-data-sync"):
            self.assertEqual([name for name, text in sources.items() if literal in text], ["bot_data.go"], literal)
        self.assertEqual({name: text.count("botDataTimer") for name, text in sources.items() if "botDataTimer" in text},
                         {"bot_data.go": 1, "bots.go": 4, "install.go": 2})
        bots = sources["bots.go"]
        self.assertEqual(bots.count('"systemctl", verb, botDataTimer)'), 1)
        self.assertIn('for _, verb := range []string{"enable", "restart"} {\n', bots)
        self.assertEqual(bots.count('"systemctl", "disable", "--now", botDataTimer)'), 1)
        self.assertEqual([name for name, text in sources.items() if "botDataService" in text], ["bot_data.go", "bots.go", "install.go"])
        self.assertNotIn('"start", botDataService', "".join(sources.values()))
        self.assertIn('botDataService: "/etc/systemd/system/" + botDataService, botDataTimer: "/etc/systemd/system/" + botDataTimer', sources["install.go"])
        self.assertIn('"aiql-bot-data.service", "aiql-bot-data.timer"', (ROOT / "scripts/build-host-control.py").read_text(encoding="utf-8"))
        self.assertIn('\tcase "bot-data":\n', sources["execute.go"])
        for path in (ROOT / "deploy/aws-host/template.yaml", ROOT / "deploy/host/aiql-agent-deploy", ROOT / ".github/workflows/host-command.yml"):
            self.assertNotIn("bot-data", path.read_text(encoding="utf-8"), path.name)
        # The job's container is the second reader of the FinMind token file,
        # mounted read only the way the Paper container gets it. A third
        # reader would show up here.
        self.assertEqual([name for name, text in sources.items() if "FINMIND_TOKEN" in text], ["bot_data.go", "container.go", "deployment.go", "secrets.go"])
        self.assertEqual(job.count("FINMIND_TOKEN"), 2)
        self.assertIn('token := filepath.Join(secretsRuntimeDirectory(cfg), "FINMIND_TOKEN")\n', job)
        self.assertIn('"type=bind,source="+token+",target=/run/secrets/FINMIND_TOKEN,readonly"', job)
        for literal in ("SHIOAJI", "os.ReadFile", "os.Open(token", "readBounded(token", "broker.sock", "aiql-broker", "hostBrokerUnit"):
            self.assertNotIn(literal, job, literal)
        # The job has no alert of its own and raises none.
        self.assertNotIn("Alert(", job)
        self.assertNotIn("Notify(", job)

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
        self.assertIn("--only-binary=:all: --no-index --find-links=/wheelhouse", self.dockerfile)
        self.assertIn("quant-host-tool", self.dockerfile)
        self.assertIn("sed -i 's/\\r$//'", self.dockerfile)
        self.assertIn("shioaji==1.7.7", self.host_requirements)
        self.assertNotIn('"shioaji==', self.dockerfile)
        self.assertNotIn("FINMIND_TOKEN=", self.dockerfile)
        self.assertNotIn("SHIOAJI_API_KEY=", self.dockerfile)
        self.assertIn('/run/secrets/$secret_name', self.entrypoint)
        # The Paper container gets the Broker socket read-only and only the FinMind
        # token from the tmpfs copies; the Shioaji keys never enter it.
        self.assertIn('target=/run/aiql-broker,readonly"', self.container)
        self.assertIn("target=/run/secrets/FINMIND_TOKEN,readonly", self.container)
        self.assertNotIn("target=/run/secrets/SHIOAJI_API_KEY", self.container)
        self.assertNotIn("target=/run/secrets/SHIOAJI_SECRET_KEY", self.container)
        self.assertNotIn("/srv/aiql/secrets", self.container)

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

    def test_dashboard_is_not_a_dependency_of_the_runtime_build(self) -> None:
        stages, current = {}, None
        for line in self.dockerfile.splitlines():
            if line.startswith("FROM "):
                current = line.rsplit(" AS ", 1)[-1]
                stages[current] = []
            if current:
                stages[current].append(line)
        self.assertIn("runtime", stages)
        self.assertIn("dashboard", stages)
        self.assertNotIn("dashboard", "\n".join(stages["runtime-go-build"]))
        self.assertNotIn("--from=dashboard", "\n".join(stages["runtime"]))
        dashboard = "\n".join(stages["dashboard"])
        self.assertNotIn("COPY --chown=aiql:aiql tools", dashboard)
        self.assertNotIn("codex", dashboard)

    def test_runtime_excludes_node_and_the_retired_codex(self) -> None:
        runtime = self.dockerfile.split("FROM runtime-python-base AS runtime\n", 1)[1]
        self.assertNotIn("node_modules", runtime)
        self.assertNotIn("/usr/local/bin/node", runtime)
        self.assertIn("! command -v node", runtime)
        # The Codex worker and its OpenAI proxy were retired with the Trial.
        self.assertNotIn("codex", self.dockerfile.lower())
        self.assertNotIn("openai", self.dockerfile.lower())


    def test_aws_deployment_stays_retired(self) -> None:
        # The project left AWS on 2026-10-22: the stack, its workflows and the
        # cloud operations document are gone, and the Owner runs the Go control
        # plane on the local Paper host.
        self.assertTrue((ROOT / "workspace/decisions/2026-10-22-aws-decommission-and-local-paper.md").is_file())
        self.assertFalse((ROOT / "deploy/aws").exists())
        for retired_path in (
            ".github/workflows/cloud-deploy.yml",
            ".github/workflows/cloud-operations.yml",
            ".github/workflows/cloud-runtime.yml",
            ".github/workflows/paper-release.yml",
            ".github/workflows/dashboard-release.yml",
            ".github/workflows/infrastructure-change-set.yml",
            ".github/workflows/live-runtime-promotion.yml",
            ".github/workflows/runtime-security-probe.yml",
            ".github/workflows/infrastructure-change.yml",
            "docs/operations/aws-cloud-runtime.md",
            "workspace/decisions/2026-08-14-cloud-only-automatic-runtime.md",
            "workspace/decisions/2026-08-16-automatic-safe-infrastructure-change.md",
            "workspace/decisions/2026-08-20-on-demand-cloud-deployment.md",
        ):
            self.assertFalse((ROOT / retired_path).exists(), retired_path)
        self.assertTrue((ROOT / "docs/operations/paper-host.md").is_file())

    def test_aws_paper_host_template_is_machine_only(self) -> None:
        # Since 2026-10-27 the Paper host is a dedicated EC2, but the stack only
        # provides the machine: the control plane stays on the host. Since
        # 2026-10-28 the agent's only host entry is one allowlisted command
        # document (workspace/decisions/2026-10-28-agent-host-commands.md).
        self.assertTrue((ROOT / "workspace/decisions/2026-10-27-aws-paper-host.md").is_file())
        self.assertTrue((ROOT / "workspace/decisions/2026-10-28-agent-host-commands.md").is_file())
        template = (ROOT / "deploy/aws-host/template.yaml").read_text(encoding="utf-8")
        for retired in ("AWS::ECR::", "AWS::SSM::Association", "AWS::Logs::",
                        "AWS::SNS::", "AWS::SecretsManager::", "AWS::S3::", "AWS::IAM::OIDCProvider",
                        "SecurityGroupIngress", "/etc/aiql/secrets", "AWS-RunShellScript"):
            self.assertNotIn(retired, template, retired)
        self.assertEqual(template.count("AWS::SSM::Document"), 1)
        self.assertIn("AmazonSSMManagedInstanceCore", template)
        self.assertIn("HttpTokens: required", template)
        self.assertIn("RequiresMountsFor=/srv/aiql", template)
        self.assertIn("Assert: !Equals [!Ref \"AWS::Region\", ap-east-2]", template)

    def test_agent_host_commands_are_an_allowlist_without_secrets_or_live(self) -> None:
        template = (ROOT / "deploy/aws-host/template.yaml").read_text(encoding="utf-8")
        start = template.index("            allowedValues:\n")
        end = template.index("          argument:", start)
        allowed = [line.strip()[2:] for line in template[start:end].splitlines()[1:]]
        self.assertEqual(allowed, ["status", "recovery-status", "complete-recovery", "timeline", "verify-runtime", "run-tool",
                                   "dashboard-read", "research-export", "research-import", "deactivate", "safe-close", "heal", "acknowledge-alerts", "prepare-daily",
                                   "migrate-daily", "release",
                                   "import-release", "import-dashboard", "install-control", "upgrade-paired", "upgrade-paired-recover",
                                   "release-development", "logs", "stop", "install", "recover-stale-context",
                                   "recovery-order", "select-strategy", "prepare-input", "rehearse",
                                   "portfolio-rehearse", "replay-entry", "night-probe",
                                   "bot-start", "bot-stop", "bot-status"])
        # SSM compiles allowedPattern as a Go regexp, which rejects repeat counts over 1000.
        self.assertIn('allowedPattern: "^[A-Za-z0-9_.:/=-]*$"', template)
        self.assertIsNone(re.search(r"allowedPattern: [^\n]*\{\d*,?\d{4,}\}", template))
        self.assertIn("exec /usr/local/bin/aiql-agent-paper", template)
        # dashboard-read is a GET on the Dashboard read API and always names its route.
        self.assertIn("|run-tool|dashboard-read|", template)
        # research-export/-import move research material through one presigned URL of the project bucket.
        self.assertIn("|dashboard-read|research-export|research-import|", template)
        # Acknowledging every pending alert at once would hide anomalies from the Owner: one named file only.
        self.assertIn("|acknowledge-alerts) test -n \"$argument\" || { echo argument_required", template)
        # Build imports and control installs go through one fixed script, which imports only
        # research-host builds of commits on origin/main, installs only the bundles it imported
        # and never touches secrets.
        self.assertIn('import-release|import-dashboard|install-control|upgrade-paired|upgrade-paired-recover) test -n "$argument"', template)
        self.assertIn("exec /usr/local/bin/aiql-agent-deploy", template)
        # 2026-10-30 widening: every remaining Owner host action except the never-list below. Each one
        # keeps its own Go checks (see the decision for the ones without a pause or lock); `logs` takes `<environment>:<lines>`.
        # 2026-11-02 (issue #245): one Broker night probe, an IOC buy at limit-down that cannot fill.
        self.assertIn("  install|recover-stale-context|night-probe) test -z \"$argument\"", template)
        self.assertIn("  release-development|stop|recovery-order|select-strategy|prepare-input|rehearse|portfolio-rehearse|replay-entry) test -n \"$argument\"", template)
        self.assertIn('exec /usr/local/bin/aiql-agent-paper logs "${argument%%:*}" "${argument#*:}"', template)
        # 2026-11-13 (workspace/decisions/2026-11-13-bot-host-actions-and-market-service.md): the three
        # actions for the simulation bots. Start and stop always name one bot; status takes nothing.
        self.assertIn('  bot-status) test -z "$argument" || { echo argument_not_allowed >&2; exit 2; }; exec /usr/local/bin/aiql-agent-paper bot-status ;;', template)
        self.assertIn('  bot-start|bot-stop) test -n "$argument" || { echo argument_required >&2; exit 2; }; exec /usr/local/bin/aiql-agent-paper "$action" "$argument" ;;', template)
        # Every dispatch line names its actions: no line gained an action beside the two above.
        dispatch = [line for line in template.splitlines() if line.startswith("                - '  ") and ") " in line]
        self.assertEqual(len(dispatch), 9)
        self.assertEqual(sorted(name for line in dispatch[:-1] for name in line.split("'  ", 1)[1].split(")", 1)[0].split("|")), sorted(allowed))
        deploy = (ROOT / "deploy/host/aiql-agent-deploy").read_text(encoding="utf-8")
        self.assertIn('merge-base --is-ancestor "$commit" origin/main || fail commit_not_on_main', deploy)
        self.assertIn("fail image_archive_mismatch", deploy)
        self.assertIn("reject_image image_layers_mismatch", deploy)
        self.assertIn("reject_image image_id_mismatch", deploy)
        # The AWS Paper host never builds (the research host does) and no host has a build window
        # any more. The home host builds for itself with build-release
        # (workspace/plans/2026-12-03-home-host-migration.md): only commits on origin/main, never
        # older than the last build, for this machine's own platform, at low priority.
        for retired in ("build_window_closed", "build-host-control.py"):
            self.assertNotIn(retired, deploy, retired)
        self.assertNotIn("build-release", template)
        self.assertEqual(deploy.count('merge-base --is-ancestor "$commit" origin/main || fail commit_not_on_main'), 3)
        self.assertEqual(deploy.count('|| fail commit_older_than_last_build'), 2)
        self.assertIn('nice -n 19 ionice -c 3 bash scripts/build-runtime-image.sh --platform "$platform"', deploy)
        self.assertIn('test "$(sha256sum "$dir/host-control.tar.gz" | cut -d\' \' -f1)" = "$1" || fail bundle_sha256_mismatch', deploy)
        for never in ("/etc/aiql/secrets", "/run/aiql-secrets", "refresh-secrets", "stage-live"):
            self.assertNotIn(never, deploy, never)
        # The only Paper control action it runs is release-dashboard, on the image it just imported.
        self.assertEqual(re.findall(r"aiql-agent-paper [^\n]*", deploy), ['aiql-agent-paper release-dashboard "$local_id" 9>&- || exit $?'])
        for never in ("stage-live", "refresh-secrets", "install-host-broker", "bootstrap",
                      "portfolio-recover", "recover-release", "switch-paper", "run-host-tool", "start paper",
                      "validate-shioaji"):
            self.assertNotIn(never, template, never)
        # complete-recovery takes no argument; the Go side still requires a flat, reconciled Broker
        # (Owner decision 2026-10-31, workspace/decisions/2026-10-28-agent-host-commands.md item 6).
        self.assertIn("status|recovery-status|complete-recovery|deactivate|safe-close|heal)", template)
        # The agent's IAM boundary allows ssm:SendCommand only for this document on the Paper host and
        # still denies sessions, document changes and every other host control.
        access = (ROOT / "deploy/aws-access/codex-development-access.yaml").read_text(encoding="utf-8")
        host_control = access[access.index("Sid: F1HostControl"):access.index("Sid: F1HostCommands")]
        for denied in ("ssm:*Session", "ssm:Start*", "ssm:UpdateDocument*", "ssm:DeleteDocument", "ec2-instance-connect:*"):
            self.assertIn("- " + denied + "\n", host_control, denied)
        self.assertNotIn("ssm:SendCommand", host_control)
        allowlist = access[access.index("Sid: F1HostCommands"):access.index("# Floor 2:")]
        self.assertIn("Action: ssm:SendCommand\n            NotResource:", allowlist)
        self.assertIn("document/${ProjectName}-agent-paper-ops\n", allowlist)
        self.assertIn("instance/${PaperHostInstanceId}\n", allowlist)
        self.assertIn("document/${ProjectName}-research\n", allowlist)
        self.assertIn("instance/${ResearchHostInstanceId}\n", allowlist)
        # 2026-10-30 (identity-center-agent-login): crypto-quant-lab's fixed-action document on its host.
        self.assertIn("document/${CryptoResearchDocumentName}\n", allowlist)
        self.assertIn("instance/${CryptoHostInstanceId}\n", allowlist)
        self.assertEqual(allowlist.count("\n              - "), 9)
        # Nobody but the Paper host stack may create the allowlist document, and that stack stays read-only.
        self.assertIn("Sid: F1DocCreate\n            Effect: Deny\n            Action: ssm:CreateDocument", allowlist)
        self.assertIn("stack/${ProjectName}-paper-host/*", access[access.index("Sid: F2AccessStacks"):])
        self.assertIn("Name: !Sub ${ProjectName}-agent-paper-ops", template)
        self.assertNotIn("AWS::IAM::ManagedPolicy", template)


    def test_paper_and_live_are_separate_services_and_live_is_inert(self) -> None:
        # bootstrap-host lays out a separate runtime tree for each environment.
        bootstrap = (ROOT / "internal/papercontrol/bootstrap.go").read_text(encoding="utf-8")
        self.assertIn('for _, environment := range []string{"paper", "live", "development"}', bootstrap)
        container = (ROOT / "internal/papercontrol/container.go").read_text(encoding="utf-8")
        actions = (ROOT / "internal/papercontrol/host_actions.go").read_text(encoding="utf-8")
        status = (ROOT / "internal/papercontrol/host_status.go").read_text(encoding="utf-8")
        self.assertIn('case "paper":\n\t\treturn cfg.Paper, nil', container)
        self.assertIn('return "aiql-" + environment, nil', container)
        self.assertIn('for _, environment := range []string{"paper", "live", "development"}', status)
        # The running Paper is stopped before its replacement starts.
        self.assertLess(container.index('"docker", "stop", "-t", "20", name'), container.index('"docker", "start", name'))
        self.assertIn('containerEnvironment, restart, memory = "operational", "unless-stopped", "768m"', container)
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
        self.assertIn('docker stop -t 20 "$live_container"', self.host_control_script)

    def test_paper_dashboard_is_local_read_only_and_reads_access_settings_from_stdin(self) -> None:
        actions = (ROOT / "internal/papercontrol/host_actions.go").read_text(encoding="utf-8")
        status = (ROOT / "internal/papercontrol/host_status.go").read_text(encoding="utf-8")
        runner = (ROOT / "deploy/host/aiql-dashboard-paper-run").read_text(encoding="utf-8")
        unit = (ROOT / "deploy/host/aiql-dashboard.service").read_text(encoding="utf-8")
        self.assertIn('dashboardUnit        = "aiql-dashboard.service"', actions)
        self.assertIn('dashboardRunnerPath  = "/usr/local/bin/aiql-dashboard-paper-run"', actions)
        self.assertIn("aiql-dashboard.service", self.dockerfile)
        self.assertIn("deploy/host/aiql-dashboard-paper-run", self.dockerfile)
        self.assertIn('ACCESS_FILE="${SECRETS_DIR:-/etc/aiql/secrets}/DASHBOARD_CLOUDFLARE_ACCESS"', runner)
        self.assertNotIn("aws ", runner)
        self.assertIn('printf \'%s\' "$settings" |', runner)
        self.assertIn("--env AIQL_DASHBOARD_MODE=paper", runner)
        # Bridge networking keeps the IMDS hop limit effective for the internet-facing
        # Dashboard; only loopback 8088 is published on the Host for cloudflared.
        self.assertIn("--env AIQL_DASHBOARD_LISTEN=0.0.0.0:8088", runner)
        self.assertIn("--network bridge", runner)
        self.assertIn("--publish 127.0.0.1:8088:8088", runner)
        self.assertNotIn("GOOGLE", runner)
        # The Paper container owns the Runtime store; the Dashboard mounts only
        # the read API socket directory, never the database.
        self.assertIn("--env AIQL_DASHBOARD_READ_API_SOCKET=/run/aiql-read-api/dashboard.sock", runner)
        self.assertIn('--mount "type=bind,source=$READ_API_DIR,target=/run/aiql-read-api,readonly"', runner)
        self.assertIn("readonly READ_API_DIR=/srv/aiql/paper/read-api", runner)
        self.assertNotIn("/srv/aiql/paper/runtime", runner)
        self.assertNotIn("sqlite3.connect", runner)
        self.assertNotIn("configuration-mounts", runner)
        # The read model runs in Paper; the Dashboard only forwards, so its
        # heap stays under a smaller limit.
        self.assertIn("--memory 128m", runner)
        self.assertIn("--env GOMEMLIMIT=96MiB", runner)
        self.assertNotIn('aiql-host ', runner)
        self.assertNotIn("--network host", runner)
        self.assertNotIn("0.0.0.0:8088:8088", runner)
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
        # The Go status keeps the Dashboard rows: health endpoint, files and free
        # space, the classified journal and the read-only schema probe.
        self.assertIn('dashboardHealthURL   = "http://127.0.0.1:8088/healthz"', actions)
        self.assertIn('"root_avail_kib"', status)
        self.assertIn('"data_avail_kib"', status)
        self.assertIn('"journalctl", "-u", dashboardUnit, "-n", "20", "--no-pager", "-o", "cat"', status)
        self.assertIn('"/opt/venv/bin/python", "-c", dashboardSchemaProbe', status)
        self.assertIn('?mode=ro', status)

    def test_live_skeleton_follows_the_exact_paper_image_and_never_starts(self) -> None:
        # The Owner runs `aiql-agent-paper stage-live` on the host; nothing else
        # creates the Live skeleton and nothing starts it.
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
        self.assertIn('var hostStatusUnits = []string{dashboardUnit,', status)
        for source in (status, wake, observe):
            for verb in ("enable", "disable", "start", "stop", "restart"):
                self.assertNotIn(f'"systemctl", "{verb}"', source)
                self.assertNotIn(f'{{"{verb}"', source)

    def test_status_reports_agent_paper_service_last_result(self) -> None:
        status = (ROOT / "internal/papercontrol/host_status.go").read_text(encoding="utf-8")
        self.assertIn('"--property=Id,LoadState,UnitFileState,ActiveState,Result,ExecMainStatus,ActiveEnterTimestamp,InactiveEnterTimestamp"', status)
        # A unit systemd did not answer is unknown, never invented.
        self.assertIn('units[name] = map[string]any{"LoadState": "unknown"}', status)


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


    def test_data_model_adapter_keeps_broker_and_secret_isolation(self) -> None:
        # The Go owners of the data and model capabilities never reach the
        # Development Tool, the Broker keys or a cloud login.
        for name in ("capability_model.go", "capability_input.go", "capability_market.go", "capability_rehearsal.go"):
            script = (ROOT / "internal/papercontrol" / name).read_text(encoding="utf-8")
            self.assertNotIn('quant-cloud-tool', script, name)
            self.assertNotIn('SHIOAJI_API_KEY', script, name)
            self.assertNotIn('SHIOAJI_SECRET_KEY', script, name)
            self.assertNotIn('aws sso login', script, name)
        broker_unit = (ROOT / "deploy/host/aiql-host-broker.service").read_text(encoding="utf-8")
        self.assertIn('User=aiql-broker', broker_unit)
        self.assertIn('Group=aiql-runtime', broker_unit)
        self.assertIn('SupplementaryGroups=aiql-broker', broker_unit)
        self.assertIn('RuntimeDirectoryPreserve=yes', broker_unit)

    def test_agent_control_is_owned_by_the_host_bundle(self) -> None:
        execute = (ROOT / "internal/papercontrol/execute.go").read_text(encoding="utf-8")
        self.assertIn('case "install":', execute)
        self.assertIn("c.installUnits(ctx)", execute)
        bundle = (ROOT / "scripts/build-host-control.py").read_text(encoding="utf-8")
        self.assertIn("aiql-agent-paper", bundle)
        self.assertNotIn('"aiql-host"', bundle)

    def test_agent_paper_has_bounded_release_gated_control_actions(self) -> None:
        execute = (ROOT / "internal/papercontrol/execute.go").read_text(encoding="utf-8")
        for command in ("status", "recovery-status", "rehearse", "portfolio-rehearse", "deactivate",
                        "safe-close", "replay-entry", "recovery-order", "recover-release"):
            self.assertRegex(execute, r'case [^\n]*"%s"' % re.escape(command))
        for retired in ("prepare-release", "agent-paper-activate", "rehearse-premarket-input", "rehearse-intraday-input", "trial-deactivate", "switch-paper", "trial-run-session"):
            self.assertNotIn('"%s"' % retired, execute)
        portfolio = (ROOT / 'internal/papercontrol/capability_portfolio.go').read_text(encoding='utf-8')
        for guard in ('"paper-portfolio", "rehearse-open"','"--initialize-if-missing"','value["broker_order_created"] != false','value["transaction_authority"] != false','value["pending_order"] != false'):
            self.assertIn(guard,portfolio)
        self.assertFalse((ROOT / 'deploy/host/aiql-paper-tools').exists())

    def test_stale_context_cleanup_is_bound_to_go_recovery(self) -> None:
        self.assertIn('case "recover-stale-context":',(ROOT / "internal/papercontrol/execute.go").read_text(encoding="utf-8"))

    def test_agent_paper_definition_declares_daily_activation_target(self) -> None:
        definition = self.agent_runtime_definition
        self.assertEqual(definition["paper_day_plan_schema_version"], 2)
        self.assertEqual(definition["timezone"], "Asia/Taipei")
        self.assertEqual(definition["phases"]["session"]["start_at"], "08:35")
        self.assertNotIn("recovery_override", definition)
        self.assertEqual(definition["phases"]["signal"]["due_at"], "08:15")
        self.assertNotIn("intraday_decision", definition["phases"])
        self.assertEqual(definition["phases"]["close"]["primary_flatten_at"], "13:43")
        self.assertEqual(definition["phases"]["close"]["independent_safety_at"], "13:44")
        self.assertEqual(definition["limits"]["maximum_total_contracts"], 1)
        self.assertEqual(definition["limits"]["maximum_switches_per_day"], 0)
        self.assertEqual(definition["operation"]["session_timeout_grace_minutes"], 5)
        self.assertTrue(definition["simulation"])
        self.assertEqual(definition["live_effect"], "none")


if __name__ == "__main__":
    unittest.main()
