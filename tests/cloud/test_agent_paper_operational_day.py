import json
import pathlib
import unittest
from unittest.mock import patch

import yaml


ROOT = pathlib.Path(__file__).resolve().parents[2]


def paper_tools_source() -> str:
    return (ROOT / "deploy/host/aiql-paper-tools").read_text(encoding="utf-8")


class AgentPaperOperationalDayContractTests(unittest.TestCase):



    def test_renderer_retires_delayed_recovery_units(self):
        source = (ROOT / "internal/papercontrol/install_units.go").read_text(encoding="utf-8")
        for unit in (
            "aiql-agent-paper-recovery-activate.timer",
            "aiql-agent-paper-recovery-premarket.timer",
            "aiql-agent-paper-recovery-session.timer",
            "aiql-agent-paper-normal-schedule-restore.timer",
        ):
            self.assertIn(unit, source, unit)
        self.assertNotIn("OnCalendar=Fri 2026-09-04", source)
        self.assertNotIn("paper-controls/r24/activate.json", source)

    def test_bounded_regime_roster_has_a_separate_paper_fast_path(self):
        fast_path = (ROOT / "rules/experimental-paper-fast-path.md").read_text(encoding="utf-8")
        decision = (
            ROOT / "workspace/decisions/2026-08-21-regime-routed-paper-strategy-roster.md"
        ).read_text(encoding="utf-8")

        for boundary in (
            "身分相符的 AWS Development 研究准入",
            "每個交易日開盤前最多選一個",
            "盤中不得換策略",
            "當日一律 cash",
            "下一個交易日照常再試",
            "最多一口",
            "最大計畫損失 TWD 4,000",
            "Simulation only",
            "Live 關閉",
        ):
            self.assertIn(boundary, fast_path)
        self.assertIn("不授予目前 Agent 多策略選擇權", decision)

        # Runtime policy lives in rules/; the development harness (.claude,
        # dockerignored from the image) is never the source for these checks.
        for path in (
            "rules/README.md",
            "rules/experimental-paper-entry.md",
        ):
            self.assertIn(
                "experimental-paper-fast-path.md",
                (ROOT / path).read_text(encoding="utf-8"),
                path,
            )

    def test_experimental_paper_uses_lightweight_entry_gate_not_operational_qa(self):
        rule = (ROOT / "rules/experimental-paper-entry.md").read_text(encoding="utf-8")
        contract = yaml.safe_load(
            (ROOT / "workspace/automation/contracts/tmf-foreign-positioning-agent-paper-daily-1.0.0.yaml").read_text(encoding="utf-8")
        )
        template = (ROOT / "internal/papercontrol/deployment_activation.go").read_text(encoding="utf-8")

        for boundary in (
            "Live 與真實資金保持關閉",
            "硬口數與損失上限可強制執行",
            "停止新委託、歸零與對帳可執行",
            "活動 Context 與其唯一策略或有界 Strategy Program 可驗證",
            "SQLite 與 Runtime log 可事後追查",
        ):
            self.assertIn(boundary, rule)
        self.assertEqual(contract["activation"]["entry_gate"], "lightweight_experimental_paper")
        self.assertTrue(contract["activation"]["cloud_zero_order_rehearsal_required"])
        self.assertNotIn("independent_canary_entry_qa_required", contract["activation"])
        self.assertIn('"release", "activate-experimental-paper"', template)
        self.assertNotIn('"release", "activate-canary"', template)

    def test_aws_agent_has_bounded_local_snapshot_and_decision_bridge(self):
        source = paper_tools_source()
        self.assertFalse((ROOT / ".github/workflows/agent-paper-decisions.yml").exists())
        self.assertNotIn("capture_inputs()", source)
        self.assertNotIn("run_decision_container()", source)
        self.assertIn("func (c *Controller) captureInputs(", (ROOT / "internal/papercontrol/capability_input.go").read_text(encoding="utf-8"))
        worker = (ROOT / "internal/papercontrol/capability_model.go").read_text(encoding="utf-8")
        self.assertIn("func (c *Controller) runDecisionContainer(", worker)
        self.assertIn('"--cap-drop", "ALL"', worker)
        self.assertIn(",readonly", worker)
        self.assertNotIn("paper-decisions/$trading_date/$phase.json", worker)
        self.assertNotIn("paper-inputs/$trading_date/$phase/input.json", worker)

    def test_isolated_codex_home_tmpfs_is_writable_by_runtime_user(self):
        template = (ROOT / "internal/papercontrol/capability_model.go").read_text(encoding="utf-8")
        self.assertIn(
            '"--tmpfs", "/home/aiql:rw,noexec,nosuid,nodev,uid=10001,gid=10001,mode=0700,size=32m"',
            template,
        )

    def test_isolated_codex_uses_the_outer_container_as_its_sandbox(self):
        decision_script = (ROOT / "internal/paperday/worker.go").read_text(
            encoding="utf-8"
        )
        template = (ROOT / "internal/papercontrol/capability_model.go").read_text(encoding="utf-8")
        self.assertIn('"--sandbox", "danger-full-access"', decision_script)
        self.assertNotIn('"--sandbox", "workspace-write"', decision_script)
        self.assertIn('"--cap-drop", "ALL", "--security-opt", "no-new-privileges:true"', template)
        self.assertNotIn("/run/aiql-broker", template)


    def test_decision_containers_bind_host_context_paths(self):
        model = (ROOT / "internal/papercontrol/capability_model.go").read_text(encoding="utf-8")
        for mount in (
            '"type=bind,src="+inputHost+",dst="+modelInputMount+",readonly"',
            '"type=bind,src="+outputRoot+",dst="+modelOutputMount',
            '"type=bind,src="+premarketHost+",dst="+modelPremarketMount+",readonly"',
            '"type=bind,src="+contextHost+",dst="+modelContextMount+",readonly"',
        ):
            self.assertIn(mount, model)
        rehearsal = (ROOT / "internal/papercontrol/capability_rehearsal.go").read_text(encoding="utf-8")
        for mode in ("codex", "fallback"):
            self.assertIn('c.runModelAs(ctx, invocation, 8*time.Minute, phase, "' + mode + '", inputHost, outputRoot, premarketHost, contextHost)', rehearsal)

    def test_intraday_adapter_preserves_premarket_and_position_snapshot(self):
        source = (ROOT / "internal/papercontrol/capability_model.go").read_text(encoding="utf-8")
        self.assertIn('"type=bind,src="+premarketHost+",dst="+modelPremarketMount+",readonly"', source)
        self.assertIn("paper_position", (ROOT / "internal/agentpaper/input.go").read_text(encoding="utf-8"))
        capture = (ROOT / "internal/papercontrol/capability_input.go").read_text(encoding="utf-8")
        self.assertIn('premarketDecision = containerInbox + "/premarket.json"', capture)
        self.assertIn('args = append(args, "--preserve-broker-context", "--decision", premarketDecision)', capture)
        self.assertNotIn("stage_decision", capture)


    def test_structured_operation_log_uses_the_independent_collector(self):
        collector = (ROOT / "internal/papercontrol/service_result.go").read_text(encoding="utf-8")
        renderer = (ROOT / "internal/papercontrol/install_units.go").read_text(encoding="utf-8")
        self.assertIn('"systemd-run"', collector)
        self.assertIn('"--no-block"', collector)
        self.assertIn('"collect-service"', collector)
        self.assertNotIn('"aws"', collector)
        self.assertIn('finish-service ', renderer)
        self.assertNotIn("aiql-agent-paper-service", renderer)
        # The collector's observation is its output (the journal under systemd);
        # the CloudWatch uploader and its units are retired.
        self.assertNotIn("aiql-agent-paper-log-uploader", collector)
        self.assertIn('var retiredRecoveryUnits = []string{"aiql-agent-paper-log-uploader.path", "aiql-agent-paper-log-uploader.service", ', renderer)
        self.assertNotIn("Description=Upload sanitized", renderer)
        self.assertFalse((ROOT / "deploy/host/agent_paper_log_uploader.py").exists())











    def test_formal_control_plane_exposes_one_day_paper_timeline(self):
        template = (ROOT / "deploy/aws/template.yaml").read_text(encoding="utf-8")
        workflow = (ROOT / ".github/workflows/cloud-operations.yml").read_text(encoding="utf-8")
        dispatcher = (ROOT / "internal/papercontrol/execute.go").read_text(encoding="utf-8")
        self.assertIn("agent-paper-timeline", workflow)
        self.assertIn("agent-paper-timeline", template)
        self.assertIn('"paper-day", "timeline"', dispatcher)
        self.assertIn("operation-log.sqlite3", dispatcher)


    def test_rehearsal_adapter_stays_outside_operational_inboxes(self):
        rehearsal = (ROOT / "internal/papercontrol/capability_rehearsal.go").read_text(encoding="utf-8")
        for contract in (
            '"paper-day", "accept-decision", "--environment", "development"',
            '"--operation-log-db", qaContainer + "/capture-trace.sqlite3"',
            '"--decision", qaContainer + "/" + phase + "-output/paper-decision.json"',
            'handoff = append(handoff, "--premarket-decision", premarketContainer)',
            '"--tmpfs", containerWorkspace + "/automation/agent-paper-inbox:',
            'qaRoot := filepath.Join(paper, "exports", "agent-paper-inputs", "qa", qaID)',
            '"type=bind,source="+filepath.Join(qaRoot, "accepted")+",target=/run/aiql-accepted,readonly"',
        ):
            self.assertIn(contract, rehearsal)
        self.assertNotIn("stage_decision", rehearsal)
        self.assertNotIn("source=/srv/aiql/paper/workspace/automation/agent-paper-inbox", rehearsal)
        self.assertNotIn("automation/agent-paper-inbox,", rehearsal)

    def test_runtime_control_artifacts_use_the_existing_automation_mount(self):
        daily = (ROOT / "tools/ops/lib/daily_release.py").read_text(encoding="utf-8")
        trial = (ROOT / "tools/ops/lib/paper_trial_candidate.py").read_text(encoding="utf-8")
        for source in (daily, trial):
            self.assertIn("workspace/automation/runtime-control/releases/", source)
            self.assertNotIn('"workspace/releases/', source)
        self.assertIn("workspace/automation/runtime-control/experimental-paper-entries/", daily)
        self.assertNotIn('"workspace/experimental-paper/entries/', daily)

    def test_eod_safety_reduces_risk_before_context_or_sqlite_evidence(self):
        source = (ROOT / "internal/agentpaperexecution/agent_runner.go").read_text(encoding="utf-8")
        safety_source = source[source.index("func RunAgentEODSafety"):]
        risk_first_source = source[
            source.index("func performBoundAgentEODSafetyActions"):
            source.index("func RunAgentEODSafety")
        ]
        # Context may supply identity, but its absence must retain the bounded
        # failure-safety path. The Go stale-position regression executes that path.
        self.assertIn("BindExecutionOwner", risk_first_source)
        self.assertIn("if !config.FailureTriggered", risk_first_source)
        self.assertNotIn("Resolve(paperday.ActionFailureSafety", risk_first_source)
        self.assertLess(safety_source.index("executor.Close"), safety_source.index("opsruntime.Open"))
        self.assertIn("deferredAgentJournal", safety_source)
        self.assertIn("plan.Schedules.EndOfDaySafetyID", safety_source)
        self.assertIn("plan.Schedules.FailureSafetyID", safety_source)
        self.assertIn("plan.Schedules.RuntimeID", safety_source)
        self.assertIn("store.Claim", safety_source)
        self.assertIn("store.Terminal", safety_source)

        contract = yaml.safe_load((ROOT / "workspace/automation/contracts/tmf-foreign-positioning-agent-paper-daily-1.0.0.yaml").read_text(encoding="utf-8"))
        schedules = {item["schedule_id"]: item for item in contract["schedules"]}
        self.assertIn("agent-paper-failure-safety", schedules)
        self.assertIn("agent-paper-eod-safety", schedules)
        self.assertIn("safe_cash", schedules["agent-paper-eod-safety"]["allowed_outcomes"])


    def test_regime_shadow_is_an_independent_readonly_worker(self):
        renderer = (ROOT / "internal/papercontrol/install_units.go").read_text(encoding="utf-8")
        decision = (ROOT / "internal/papercontrol/decision.go").read_text(encoding="utf-8")
        runtime = (ROOT / "cmd/quant-cloud-runtime/main.go").read_text(encoding="utf-8")
        adapter = (ROOT / "internal/papercontrol/capability_rehearsal.go").read_text(encoding="utf-8")
        self.assertIn('service("aiql-agent-paper-regime-shadow", "regime-shadow", "5m", "", dailySHA)', renderer)
        self.assertNotIn("regime-shadow.timer", renderer)
        self.assertIn('"start", "--no-block", "aiql-agent-paper-regime-shadow.service"', decision)
        accepted = runtime[runtime.index('case "accept-selection":'):runtime.index('case "accept-decision":')]
        self.assertNotIn("ObserveRegimeShadow", accepted)
        self.assertIn("RecordDailyRegimeShadow", runtime)
        self.assertIn('case "regime-shadow":', runtime)
        for contract in ("isolated_active_selection_and_acceptance", "func activeAcceptanceValid(", 'recoveryHas([]string{"observed", "not_observed"}, recoveryString(value, "status"))', "func regimeShadowValid("):
            self.assertIn(contract, adapter)

    def test_daily_paper_contract_keeps_safe_and_cash_days_active(self):
        contract = yaml.safe_load(
            (ROOT / "workspace/automation/contracts/tmf-foreign-positioning-agent-paper-daily-1.0.0.yaml").read_text(encoding="utf-8")
        )
        self.assertEqual(contract["operation_mode"], "daily_until_human_pause_or_safety_failure")
        self.assertTrue(contract["daily_acceptance"]["cash_only_day_counts_as_completion"])
        self.assertTrue(contract["daily_acceptance"]["safe_day_keeps_future_schedules_active"])
        self.assertTrue(contract["daily_acceptance"]["minor_transport_failure_retries_next_trading_day"])
        self.assertTrue(contract["daily_acceptance"]["safety_failure_pauses_future_schedules"])


if __name__ == "__main__":
    unittest.main()
