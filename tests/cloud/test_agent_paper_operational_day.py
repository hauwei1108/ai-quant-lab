import pathlib
import unittest

import yaml


ROOT = pathlib.Path(__file__).resolve().parents[2]


def paper_runtime_source() -> str:
    return (
        (ROOT / "deploy/aws/template.yaml").read_text(encoding="utf-8")
        + "\n"
        + (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
    )


class AgentPaperOperationalDayContractTests(unittest.TestCase):
    def test_bounded_regime_roster_has_a_separate_paper_fast_path(self):
        fast_path = (ROOT / "rules/experimental-paper-fast-path.md").read_text(encoding="utf-8")
        decision = (
            ROOT / "workspace/decisions/2026-08-21-regime-routed-paper-strategy-roster.md"
        ).read_text(encoding="utf-8")

        for boundary in (
            "名單內每個策略都已單獨完成至少一個完整 Experimental Paper 交易日",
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

        current_scope = yaml.safe_load(
            (
                ROOT
                / "workspace/governance/operating-scope/tmf-foreign-positioning-agent-paper-daily-1.0.0.yaml"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual(current_scope["strategy"]["selection_mode"], "fixed")
        self.assertEqual(current_scope["strategy"]["id"], "tmf-foreign-options-agreement-only")
        self.assertEqual(current_scope["authority"]["maximum_switches_per_day"], 0)
        self.assertIn("agent_strategy_selection", current_scope["out_of_scope"])

        for path in (
            "AGENTS.md",
            "skills/run-investment-team/SKILL.md",
            "rules/README.md",
            "rules/authority.md",
            "rules/architecture-and-operational-release-gates.md",
            "rules/operational-release-freeze.md",
            "rules/platform-development-verification-stages.md",
            "workflows/governance/operational-release-preflight.md",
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
        template = paper_runtime_source()

        for boundary in (
            "Live 與真實資金保持關閉",
            "硬口數與損失上限可強制執行",
            "停止新委託、歸零與對帳可執行",
            "活動 Context 與唯一策略可驗證",
            "SQLite 與 Runtime log 可事後追查",
        ):
            self.assertIn(boundary, rule)
        self.assertEqual(contract["activation"]["entry_gate"], "lightweight_experimental_paper")
        self.assertTrue(contract["activation"]["cloud_zero_order_rehearsal_required"])
        self.assertNotIn("independent_canary_entry_qa_required", contract["activation"])
        self.assertIn("release activate-experimental-paper", template)
        self.assertNotIn("release activate-canary", template)

    def test_aws_agent_has_bounded_local_snapshot_and_decision_bridge(self):
        template = paper_runtime_source()
        self.assertFalse((ROOT / ".github/workflows/agent-paper-decisions.yml").exists())
        self.assertIn("create_agent_paper_decision()", template)
        self.assertIn("prepare_input()", template)
        self.assertIn("run_decision_container()", template)
        self.assertIn("isolated official Codex", template)
        self.assertIn("--cap-drop ALL", template)
        self.assertIn("--mount", template)
        self.assertIn("readonly", template)
        self.assertNotIn("paper-decisions/$trading_date/$phase.json", template)
        self.assertNotIn("paper-inputs/$trading_date/$phase/input.json", template)

    def test_isolated_codex_home_tmpfs_is_writable_by_runtime_user(self):
        template = paper_runtime_source()
        self.assertIn(
            "--tmpfs /home/aiql:rw,noexec,nosuid,nodev,uid=10001,gid=10001,mode=0700,size=32m",
            template,
        )

    def test_isolated_codex_uses_the_outer_container_as_its_sandbox(self):
        decision_script = (ROOT / "internal/paperday/worker.go").read_text(
            encoding="utf-8"
        )
        template = paper_runtime_source()
        self.assertIn('"--sandbox", "danger-full-access"', decision_script)
        self.assertNotIn('"--sandbox", "workspace-write"', decision_script)
        self.assertIn("--cap-drop ALL --security-opt no-new-privileges:true", template)
        self.assertNotIn(
            "--mount type=bind,source=/run/aiql-broker,target=/run/aiql-broker",
            template[template.index("run_decision_container()") :],
        )

    def test_decision_proxy_return_trap_is_cleared_after_its_own_cleanup(self):
        template = paper_runtime_source()
        decision_start = template.index("run_decision_container() {")
        decision_end = template.index(
            "create_agent_paper_decision() {", decision_start
        )
        self.assertIn("trap - RETURN", template[decision_start:decision_end])

    def test_intraday_requires_same_day_premarket_and_position_snapshot(self):
        source = paper_runtime_source()
        self.assertIn('src=$premarket_host,dst=/opt/aiql/.paper-inputs/premarket.json,readonly', source)
        self.assertIn("paper_position", (ROOT / "internal/agentpaper/input.go").read_text(encoding="utf-8"))
        prepare_start = source.index("prepare_input() {")
        prepare_end = source.index("rehearse_agent_paper_decision() {", prepare_start)
        prepare_source = source[prepare_start:prepare_end]
        self.assertIn('premarket_decision_container="/opt/aiql/workspace/automation/agent-paper-inbox/$trading_date/premarket.json"', prepare_source)
        self.assertNotIn("stage_decision premarket", prepare_source)
        self.assertIn('if test "$phase" = intraday; then\n    capture_args+=(--preserve-broker-context)', prepare_source)

    def test_notification_delivery_does_not_fail_a_completed_paper_action(self):
        source = paper_runtime_source()
        decision_start = source.index("create_agent_paper_decision() {")
        decision_end = source.index("notify_agent_paper() {", decision_start)
        decision_source = source[decision_start:decision_end]
        self.assertIn('notify_agent_paper "$phase" ready || true', decision_source)
        self.assertIn('notify_agent_paper "$phase" "$decision_mode" || true', decision_source)

        action_cases = source.index('case "$action" in', source.index('CONTROL_OBJECT_KEY=""'))
        eod_start = source.index("  eod-safety)\n", action_cases)
        eod_end = source.index("  failure-safety)\n", eod_start)
        eod_source = source[eod_start:eod_end]
        self.assertIn("notify_agent_paper eod safe || true", eod_source)
        self.assertLess(eod_source.index("notify_agent_paper eod safe || true"), eod_source.index("cleanup_agent_paper_day"))

    def test_structured_operation_log_is_forwarded_without_controlling_paper(self):
        source = paper_runtime_source()
        self.assertIn("agent-paper-operation-log", source)
        self.assertIn("sed -n 's/^AIQL_OPERATION_LOG //p'", source)
        self.assertIn('aws logs put-log-events', source)
        put_start = source.index('aws logs put-log-events')
        self.assertIn('|| true', source[put_start:put_start + 350])

    def test_cloudwatch_diagnostic_retention_is_ninety_days(self):
        template = (ROOT / "deploy/aws/template.yaml").read_text(encoding="utf-8")
        start = template.index("  RuntimeLogGroup:")
        end = template.index("\n  AlertTopic:", start)
        self.assertIn("RetentionInDays: 90", template[start:end])

    def test_formal_control_plane_exposes_one_day_paper_timeline(self):
        source = paper_runtime_source()
        workflow = (ROOT / ".github/workflows/cloud-operations.yml").read_text(encoding="utf-8")
        self.assertIn("agent-paper-timeline", workflow)
        self.assertIn("agent-paper-timeline", source)
        self.assertIn("paper-day timeline", source)
        self.assertIn("operation-log.sqlite3", source)

    def test_replay_is_manual_isolated_simulation_and_requires_safe_pause(self):
        source = paper_runtime_source()
        workflow = (ROOT / ".github/workflows/cloud-operations.yml").read_text(encoding="utf-8")
        self.assertIn("agent-paper-replay-entry", workflow)
        self.assertIn("agent-paper-replay-entry", source)
        self.assertIn("load_control replay", source)
        self.assertIn("--confirm-simulation", source)
        self.assertIn("agent-paper-replay-", source)
        self.assertIn("require_agent_paper_runtime_safe_paused", source)
        self.assertNotIn('test "$current_hhmm" -ge 1400', source)
        self.assertIn("/replays/$replay_id.sqlite3", source)

    def test_each_replay_attempt_gets_a_unique_broker_identity(self):
        source = paper_runtime_source()
        replay_start = source.index("  replay-entry)\n")
        replay_end = source.index("  alert)\n", replay_start)
        replay_source = source[replay_start:replay_end]
        self.assertIn("/proc/sys/kernel/random/uuid", replay_source)
        self.assertIn('${decision_sha:0:6}${replay_nonce:0:12}', replay_source)
        self.assertNotIn('${decision_sha:0:12}"', replay_source)

    def test_aws_stages_and_revalidates_the_exact_input_with_each_decision(self):
        template = paper_runtime_source()
        self.assertIn('input_target="$INBOX_ROOT/$trading_date/$phase.input.json"', template)
        self.assertIn('--input-snapshot "/opt/aiql/workspace/automation/agent-paper-inbox/$trading_date/$phase.input.json.pending"', template)
        self.assertIn('--input-snapshot "/opt/aiql/workspace/automation/agent-paper-inbox/$trading_date/$phase.input.json"', template)
        self.assertEqual(template.count("--require-runtime-image"), 1)
        self.assertGreaterEqual(template.count('accept_decision "$phase"'), 2)
        self.assertIn('--intraday-input-snapshot "/opt/aiql/workspace/automation/agent-paper-inbox/$trading_date/intraday.input.json"', template)

    def test_pre_activation_rehearsal_stays_outside_operational_inboxes(self):
        template = paper_runtime_source()
        self.assertIn('qa_root="/srv/aiql/operational/exports/agent-paper-inputs/qa/$release_id"', template)
        self.assertIn('rehearse_agent_paper_decision "$2" "$CONTROL_CONTEXT" "$release_id"', template)
        self.assertNotIn('rehearse_agent_paper_decision "$2" "$CONTROL_CONTEXT" "$release_id"\n                  stage_decision', template)
        self.assertIn("agent-paper-rehearse-premarket-input", template)
        self.assertIn("agent-paper-rehearse-intraday-input", template)
        self.assertIn("agent-paper-prepare-release", template)
        self.assertIn('load_control prepare "$1"', template)
        self.assertIn("Experimental Paper release create failed:", template)
        self.assertIn("release_not_found", template)
        self.assertIn('release_probe=$(run_ops release diff --release-id "$release_id"', template)
        self.assertIn('test "$(printf \'%s\' "$release_probe" | jq -er \'.data.state\')" = draft', template)
        self.assertIn('rm -f "$manifest_host_path"', template)
        self.assertIn("Experimental Paper release verification failed:", template)
        self.assertIn("release amend-draft-bindings", template)
        self.assertIn("mapfile -t amendment_bindings", template)
        self.assertIn("--allow-runtime-image", template)
        self.assertIn('--previous-manifest "$manifest_path.previous"', template)
        self.assertIn('tool.ops|tool_registry)', template)
        self.assertIn('amendment_args+=(--allow-binding "$binding_name")', template)
        self.assertIn("Experimental Paper draft contains non-amendable drift", template)
        self.assertNotIn("--allow-binding tool.ops --allow-binding tool_registry", template)
        self.assertIn('mv "$manifest_backup" "$manifest_host_path"', template)
        self.assertIn("Experimental Paper draft manifest amendment failed:", template)
        self.assertIn("Experimental Paper entry activation failed:", template)
        self.assertIn("Experimental Paper context installation failed:", template)
        self.assertIn("Experimental Paper activation failed at:", template)
        self.assertIn("release retire", template)
        self.assertIn("require_draft_release", template)
        self.assertIn("require_agent_paper_runtime_safe_paused", template)
        self.assertIn("disable_agent_paper_runtime", template)
        self.assertIn('systemctl is-enabled "$unit"', template)
        self.assertIn('systemctl is-active "$unit"', template)
        self.assertIn('test ! -e "$CONTROL_ROOT/agent-paper-runtime-context.json"', template)
        self.assertGreaterEqual(template.count("disable_agent_paper_runtime"), 4)
        self.assertIn("safety failure pause could not prove safe-paused state", template)
        self.assertNotIn("release pause-canary", template)
        activate_start = template.index("  activate)\n")
        activate_case = template[activate_start:template.index("  deactivate)\n", activate_start)]
        self.assertIn("require_draft_release", activate_case)
        self.assertNotIn("prepare_experimental_paper_release", activate_case)

    def test_runtime_control_artifacts_use_the_existing_automation_mount(self):
        template = paper_runtime_source()
        self.assertIn(
            "workspace/automation/runtime-control/releases/", template
        )
        self.assertIn(
            "workspace/automation/runtime-control/experimental-paper-entries/",
            template,
        )
        self.assertNotIn(
            'test("^workspace/releases/[A-Za-z0-9._-]+[.]yaml$")', template
        )
        self.assertNotIn(
            'test("^workspace/experimental-paper/entries/[A-Za-z0-9._-]+[.]json$")',
            template,
        )

    def test_release_binds_runtime_image_not_go_sources_absent_from_final_image(self):
        ops_source = (ROOT / "tools/ops/bin/ops.py").read_text(encoding="utf-8")
        hybrid_start = ops_source.index(
            'control_plane.get("kind") == "experimental_paper_hybrid"'
        )
        hybrid_end = ops_source.index("\n    def require(", hybrid_start)
        hybrid_gate = ops_source[hybrid_start:hybrid_end]
        for unavailable_source in (
            "cmd/quant-cloud-runtime/main.go",
            "internal/agentpaper/context.go",
            "internal/agentpaper/session.go",
            "internal/agentpaperexecution/agent_runner.go",
            "internal/agentpaperexecution/agent_executor.go",
            "internal/opsruntime/agent_paper.go",
        ):
            self.assertNotIn(unavailable_source, hybrid_gate)
        self.assertIn('manifest.get("runtime", {}).get("exact_image_digest"', hybrid_gate)
        self.assertIn("@sha256:", hybrid_gate)

    def test_eod_safety_reduces_risk_before_context_or_sqlite_evidence(self):
        source = (ROOT / "internal/agentpaperexecution/agent_runner.go").read_text(encoding="utf-8")
        safety_source = source[source.index("func RunAgentEODSafety"):]
        self.assertLess(safety_source.index("NewShioajiBroker"), safety_source.index("LoadRuntimeContext"))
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

    def test_session_failure_has_independent_flatten_and_one_daily_alert(self):
        template = paper_runtime_source()
        self.assertIn("OnFailure=aiql-agent-paper-failure-safety.service", template)
        self.assertIn("ExecStopPost=", template)
        self.assertIn("aiql-agent-paper-service eod failure-safety", template)
        self.assertIn("--failure-triggered", template)
        self.assertIn('flock -x 7', template)
        self.assertIn('SAFETY_LOCK=', template)
        self.assertIn("quant-cloud-runtime paper-day notification", template)
        self.assertIn("agent-paper-notification.lock", template)
        failure_start = template.index("  failure-safety)\n")
        failure_case = template[failure_start:template.index("esac", failure_start)]
        action_cases = template.index('case "$action" in', template.index('CONTROL_OBJECT_KEY=""'))
        eod_start = template.index("  eod-safety)\n", action_cases)
        eod_case = template[eod_start:failure_start]
        self.assertIn("if ! run_safety true", failure_case)
        self.assertIn("disable_agent_paper_runtime", failure_case)
        self.assertIn("safety failure pause could not prove safe-paused state", failure_case)
        self.assertIn("if ! run_safety false; then", eod_case)
        self.assertIn("disable_agent_paper_runtime || true", eod_case)
        self.assertNotIn("run_safety false\n                  if ! disable_agent_paper_runtime", eod_case)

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
