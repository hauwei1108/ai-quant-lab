import json
import pathlib
import unittest
from types import ModuleType
from unittest.mock import patch

import yaml

# Re-export the source helper for the night and market diagnostic tests.
from tests.cloud.paper_log_uploader_fixture import (
    agent_paper_log_uploader_source,
    run_log_uploader,
)


ROOT = pathlib.Path(__file__).resolve().parents[2]
TEST_INNER_EVENTS = {
    "succeeded": '{"operation_log_schema_version":1,"component":"decision","stage":"agent.decision","status":"succeeded"}',
    "failed": '{"operation_log_schema_version":1,"component":"broker","stage":"broker.snapshot","status":"failed","error_code":"broker_timeout"}',
    "sensitive": '{"operation_log_schema_version":1,"component":"decision","stage":"agent.decision","status":"succeeded","details":{"secret_value":"must-not-reach-cloudwatch"},"unknown_top_level":"must-not-reach-cloudwatch"}',
    "decision_details": '{"operation_log_schema_version":1,"component":"decision","stage":"agent.decision","status":"succeeded","details":{"exit_code":0,"phase":"premarket","action":"enter","side":"Buy","strategy_id":"tmf-foreign-positioning","strategy_version":"1.0.0","rationale":"foreign positioning supports the bounded entry","model":"gpt-5.6-sol","prompt_version":"1.2.0","prompt_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","decision_sha256":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","input_sha256":"cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc","secret_value":"must-not-reach-cloudwatch","unknown_detail":"must-not-reach-cloudwatch","nested":{"action":"enter"}}}',
    "execution_details": '{"operation_log_schema_version":1,"component":"execution","stage":"entry.result","status":"succeeded","details":{"contract":"TMFR1","delivery_month":"202609","observed_at":"2026-08-28T08:46:00+08:00","evaluated_at":"2026-08-28T08:46:01+08:00","reason":"protective_stop","reason_code":"approved","position":1,"verified":true,"maximum_contracts":1,"maximum_planned_loss_twd":4000,"client_order_id":"agent-paper-20260828-entry","quantity":1,"position_effect":"Open","price_type":"LMT","state":"filled","filled":true,"order_state":"filled","loss_exceeded":false,"threshold_twd":3920,"external_verified":true,"request_sha256":"dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd","last_event_sha256":"eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee","unknown_detail":"must-not-reach-cloudwatch","nested":{"position":1}}}',
}


def paper_tools_source() -> str:
    return (ROOT / "deploy/host/aiql-paper-tools").read_text(encoding="utf-8")


class AgentPaperOperationalDayContractTests(unittest.TestCase):
    def test_snapshot_retry_projection_keeps_diagnostics_but_rejects_arbitrary_content(self):
        namespace = {"__name__": "snapshot_diagnostic_test"}
        with patch.dict("sys.modules", {"fcntl": ModuleType("fcntl")}):
            exec(compile(agent_paper_log_uploader_source(), "uploader", "exec"), namespace)
        details = {"failure_stage": "orders_refresh", "exception_type": "ShioajiTimeoutError", "failure_kind": "timeout", "elapsed_ms": 5001, "read_attempt": 1, "message": "PRIVATE_SECRET"}
        source = {"operation_log_schema_version": 1, "component": "broker", "stage": "broker.snapshot_read", "status": "failed", "details": details}
        safe = namespace["sanitize_operation"](source)["details"]
        self.assertEqual(safe, {key: value for key, value in details.items() if key != "message"})
        for key, value in (("failure_kind", {"secret": "PRIVATE"}), ("elapsed_ms", True), ("provider_code", "PRIVATE"), ("read_attempt", 3)):
            changed = {**source, "details": {**details, key: value}}
            self.assertNotIn(key, namespace["sanitize_operation"](changed)["details"])

    def test_cloudwatch_preserves_only_allowlisted_snapshot_classification(self):
        namespace = {"__name__": "snapshot_diagnostic_test"}
        # This test exercises the projection, not the Linux spool lock.
        with patch.dict("sys.modules", {"fcntl": ModuleType("fcntl")}):
            exec(compile(agent_paper_log_uploader_source(), "uploader", "exec"), namespace)
        source = {
            "operation_log_schema_version": 1, "component": "runtime",
            "stage": "paper-portfolio.poll-risk", "status": "failed", "error_code": "action_failed",
            "details": {"exit_code": 1, "failure_stage": "margin", "exception_type": "TimeoutError", "message": "PRIVATE_ACCOUNT"},
        }
        observed = namespace["sanitize_operation"](source)
        self.assertEqual(observed["details"], {"exit_code": 1, "failure_stage": "margin", "exception_type": "TimeoutError"})
        self.assertNotIn("PRIVATE", json.dumps(observed))
        for key, value in (("failure_stage", "PRIVATE_ACCOUNT"), ("exception_type", "PRIVATE_SECRET"), ("exception_type", {})):
            changed = {**source, "details": {**source["details"], key: value}}
            self.assertEqual(namespace["sanitize_operation"](changed)["details"], {"exit_code": 1})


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
        self.assertIn("capture_inputs()", source)
        self.assertIn("run_decision_container()", source)
        self.assertIn("--cap-drop ALL", source)
        self.assertIn("--mount", source)
        self.assertIn("readonly", source)
        self.assertNotIn("paper-decisions/$trading_date/$phase.json", source)
        self.assertNotIn("paper-inputs/$trading_date/$phase/input.json", source)

    def test_isolated_codex_home_tmpfs_is_writable_by_runtime_user(self):
        template = paper_tools_source()
        self.assertIn(
            "--tmpfs /home/aiql:rw,noexec,nosuid,nodev,uid=10001,gid=10001,mode=0700,size=32m",
            template,
        )

    def test_isolated_codex_uses_the_outer_container_as_its_sandbox(self):
        decision_script = (ROOT / "internal/paperday/worker.go").read_text(
            encoding="utf-8"
        )
        template = paper_tools_source()
        self.assertIn('"--sandbox", "danger-full-access"', decision_script)
        self.assertNotIn('"--sandbox", "workspace-write"', decision_script)
        self.assertIn("--cap-drop ALL --security-opt no-new-privileges:true", template)
        self.assertNotIn(
            "--mount type=bind,source=/run/aiql-broker,target=/run/aiql-broker",
            template[template.index("run_decision_container()") :],
        )


    def test_decision_containers_bind_host_context_paths(self):
        source = paper_tools_source()
        model = source[source.index("run_decision_container() {"):source.index('capability="${1:-}"')]
        for mount in (
            'src=$input_host,dst=/opt/aiql/.paper-inputs/input.json,readonly',
            'src=$output_root,dst=/opt/aiql/.codex-output',
            'src=$premarket_host,dst=/opt/aiql/.paper-inputs/premarket.json,readonly',
            'src=$runtime_context_host,dst=/opt/aiql/.paper-inputs/trial-context.json,readonly',
        ):
            self.assertIn(mount, model)
        rehearsal = source[source.index("rehearse_agent_paper_decision() {"):source.index("rehearse_offsession_daily_selection() {")]
        for mode in ("codex", "fallback"):
            self.assertIn('/usr/local/bin/aiql-agent-paper run-model "$phase" ' + mode + ' "$input_host" "$output_root" "$premarket_host" "$context_host_path"', rehearsal)

    def test_intraday_adapter_preserves_premarket_and_position_snapshot(self):
        source = paper_tools_source()
        self.assertIn('src=$premarket_host,dst=/opt/aiql/.paper-inputs/premarket.json,readonly', source)
        self.assertIn("paper_position", (ROOT / "internal/agentpaper/input.go").read_text(encoding="utf-8"))
        capture = source[source.index("capture_inputs() {"):source.index("rehearse_agent_paper_decision() {")]
        self.assertIn('premarket_decision_container="/opt/aiql/workspace/automation/agent-paper-inbox/$trading_date/premarket.json"', capture)
        self.assertIn('capture_args+=(--preserve-broker-context)', capture)
        self.assertIn('capture_args+=(--decision "$premarket_decision_container")', capture)
        self.assertNotIn("stage_decision", capture)


    def test_structured_operation_log_uses_the_independent_collector(self):
        collector = (ROOT / "internal/papercontrol/service_result.go").read_text(encoding="utf-8")
        renderer = (ROOT / "internal/papercontrol/install_units.go").read_text(encoding="utf-8")
        uploader = agent_paper_log_uploader_source()
        self.assertIn('"systemd-run"', collector)
        self.assertIn('"--no-block"', collector)
        self.assertIn('"collect-service"', collector)
        self.assertNotIn('"aws"', collector)
        self.assertIn('finish-service ', renderer)
        self.assertNotIn("aiql-agent-paper-service", renderer)
        self.assertIn("agent-paper-operation-log", uploader)
        self.assertIn('"put-log-events"', uploader)
        self.assertIn("sanitize_operation", uploader)

    def test_uploader_completion_is_separate_from_same_day_sqlite_mirror(self):
        cases = (
            (0, "succeeded", "wrapped_command_succeeded", "succeeded"),
            (23, "succeeded", "wrapped_command_failed", "failed"),
            (23, "failed", "wrapped_command_failed", "failed"),
            (23, "none", "wrapped_command_failed", "failed"),
            (23, "sensitive", "wrapped_command_failed", "failed"),
        )
        for command_status, inner_status, reason, status in cases:
            with self.subTest(reason=reason):
                inner_event = TEST_INNER_EVENTS.get(inner_status)
                result = run_log_uploader(command_status, json.loads(inner_event) if inner_event else None)
                self.assertEqual(result.capture.returncode, 0, result.capture.stderr)
                self.assertEqual(result.upload.returncode, 0, result.upload.stderr)
                self.assertEqual(result.capture.stdout + result.capture.stderr, "")
                self.assertTrue(result.database_unchanged)
                self.assertEqual(len(result.batches), 1)
                capture = json.dumps(result.batches[0])
                messages = [json.loads(event["message"]) for event in result.batches[0]]
                mirrored = [message for message in messages if message.get("operation_log_schema_version") == 1]
                self.assertEqual([message["event_id"] for message in mirrored], [] if inner_status == "none" else ["event-1"])
                self.assertNotIn("event-older", capture)
                wrapper_events = [
                    message
                    for message in messages
                    if message.get("event_type") == "agent_paper_service_completed"
                ]
                self.assertEqual(len(wrapper_events), 1)
                event = wrapper_events[0]
                self.assertEqual(event["wrapper_log_schema_version"], 1)
                self.assertEqual(event["batch_id"], "agent-paper-log-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
                self.assertEqual(event["component"], "premarket")
                self.assertEqual(event["status"], status)
                self.assertEqual(event["service_status"], command_status)
                self.assertEqual(event["reason"], reason)
                self.assertRegex(event["occurred_at"], r"^\d{4}-\d{2}-\d{2}T")
                diagnostics = event["diagnostics"]
                self.assertEqual(diagnostics["mirrored_event_count"], 0 if inner_status == "none" else 1)
                self.assertFalse(any(key.startswith("last_inner") for key in diagnostics))
                self.assertNotIn("sensitive raw stderr", capture)
                self.assertNotIn("second diagnostic line", capture)
                self.assertNotIn("must-not-reach-cloudwatch", capture)

        replay = run_log_uploader(23, json.loads(TEST_INNER_EVENTS["succeeded"]), component="replay")
        self.assertEqual(replay.capture.returncode, 0, replay.capture.stderr)
        self.assertEqual(replay.upload.returncode, 0, replay.upload.stderr)
        self.assertTrue(replay.database_unchanged)
        self.assertEqual(len(replay.batches), 1)
        replay_messages = [json.loads(event["message"]) for event in replay.batches[0]]
        self.assertFalse(any(message.get("operation_log_schema_version") == 1 for message in replay_messages))
        replay_completion = next(message for message in replay_messages if message.get("event_type") == "agent_paper_service_completed")
        self.assertEqual(replay_completion["diagnostics"]["mirrored_event_count"], 0)

    def test_cloudwatch_details_keep_safe_decision_and_execution_diagnostics_only(self):
        expected_details = {
            "decision_details": {
                "exit_code": 0,
                "phase": "premarket",
                "action": "enter",
                "side": "Buy",
                "strategy_id": "tmf-foreign-positioning",
                "strategy_version": "1.0.0",
                "rationale": "foreign positioning supports the bounded entry",
                "model": "gpt-5.6-sol",
                "prompt_version": "1.2.0",
                "prompt_sha256": "a" * 64,
                "decision_sha256": "b" * 64,
                "input_sha256": "c" * 64,
            },
            "execution_details": {
                "contract": "TMFR1",
                "delivery_month": "202609",
                "observed_at": "2026-08-28T08:46:00+08:00",
                "evaluated_at": "2026-08-28T08:46:01+08:00",
                "reason": "protective_stop",
                "reason_code": "approved",
                "position": 1,
                "verified": True,
                "maximum_contracts": 1,
                "maximum_planned_loss_twd": 4000,
                "client_order_id": "agent-paper-20260828-entry",
                "quantity": 1,
                "position_effect": "Open",
                "price_type": "LMT",
                "state": "filled",
                "filled": True,
                "order_state": "filled",
                "loss_exceeded": False,
                "threshold_twd": 3920,
                "external_verified": True,
                "request_sha256": "d" * 64,
                "last_event_sha256": "e" * 64,
            },
        }
        for inner_status, expected in expected_details.items():
            with self.subTest(inner_status=inner_status):
                result = run_log_uploader(0, json.loads(TEST_INNER_EVENTS[inner_status]))
                self.assertEqual(result.capture.returncode, 0, result.capture.stderr)
                self.assertEqual(result.upload.returncode, 0, result.upload.stderr)
                self.assertTrue(result.database_unchanged)
                self.assertEqual(len(result.batches), 1)
                capture = json.dumps(result.batches[0])
                messages = [json.loads(event["message"]) for event in result.batches[0]]
                operation_event = next(message for message in messages if message.get("operation_log_schema_version") == 1)
                self.assertEqual(operation_event["details"], expected)
                self.assertNotIn("must-not-reach-cloudwatch", capture)
                self.assertNotIn("unknown_detail", operation_event["details"])
                self.assertNotIn("nested", operation_event["details"])

    def test_failed_upload_retains_the_original_service_result(self):
        # Actual service exit preservation is covered by the Go collector and
        # native systemd lifecycle tests. Here only the uploader is executed.
        for status in (0, 23):
            with self.subTest(service_status=status):
                result = run_log_uploader(status, aws_status=19)
                self.assertEqual(result.capture.returncode, 0, result.capture.stderr)
                self.assertEqual(result.upload.returncode, 1, result.upload.stderr)
                self.assertEqual(result.spool_count, 1)
                messages = [json.loads(event["message"]) for event in result.spool[0]]
                completed = next(message for message in messages if message.get("event_type") == "agent_paper_service_completed")
                self.assertEqual(completed["service_status"], status)
                self.assertEqual(completed["status"], "succeeded" if status == 0 else "failed")
                self.assertTrue(result.database_unchanged)

    def test_capture_is_local_and_upload_retries_only_sanitized_spool(self):
        for status in (0, 23):
            with self.subTest(service_status=status):
                captured = run_log_uploader(status, run_upload=False)
                self.assertEqual(captured.capture.returncode, 0, captured.capture.stderr)
                self.assertEqual(captured.capture.stdout + captured.capture.stderr, "")
                self.assertEqual(captured.aws_calls, 0)
                self.assertEqual(captured.spool_count, 1)
                self.assertIsNone(captured.upload)

        retained = run_log_uploader(23, json.loads(TEST_INNER_EVENTS["sensitive"]), aws_status=19)
        self.assertEqual(retained.capture.returncode, 0, retained.capture.stderr)
        self.assertEqual(retained.upload.returncode, 1, retained.upload.stderr)
        self.assertEqual(retained.upload.stdout + retained.upload.stderr, "")
        self.assertEqual(retained.spool_count, 1)
        safe_spool = json.dumps(retained.spool)
        self.assertNotIn("sensitive raw stderr", safe_spool)
        self.assertNotIn("must-not-reach-cloudwatch", safe_spool)
        self.assertTrue(retained.database_unchanged)

    def test_capture_is_idempotent_for_an_existing_safe_target(self):
        preexisting = run_log_uploader(23, preexisting_target=True)
        self.assertEqual(preexisting.capture.returncode, 0, preexisting.capture.stderr)
        self.assertEqual(preexisting.upload.returncode, 0, preexisting.upload.stderr)
        self.assertTrue(preexisting.preexisting_preserved)
        self.assertEqual(len(preexisting.batches), 1)

    def test_renderer_keeps_one_global_retrying_uploader(self):
        renderer = (ROOT / "internal/papercontrol/install_units.go").read_text(encoding="utf-8")
        source = agent_paper_log_uploader_source()
        for contract in (
            "Restart=on-failure", "RestartSec=60s", "StartLimitIntervalSec=0",
            "PathChanged=/var/lib/aiql-host/agent-paper-log-spool",
            "PathExistsGlob=/var/lib/aiql-host/agent-paper-log-spool/*.json",
        ):
            self.assertIn(contract, renderer)
        for contract in (
            "fcntl.LOCK_EX | fcntl.LOCK_NB", "except BlockingIOError",
            "sqlite3.connect(uri, uri=True", "?mode=ro",
            "AIQL_AGENT_PAPER_OPERATION_DB", "AIQL_AGENT_PAPER_TRADING_DATE",
            'ZoneInfo("Asia/Taipei")',
            'events = [] if component == "replay" else sqlite_events()',
            'glob("*.pending")', '"batch_id": batch_id', "PENDING_TTL_SECONDS",
        ):
            self.assertIn(contract, source)
        for raw_log_reader in ("last_inner_", "journalctl", "/run/aiql-agent-paper-log-raw"):
            self.assertNotIn(raw_log_reader, source)

    def test_spool_lock_contention_is_retryable(self):
        result = run_log_uploader(23, lock_contention=True)
        self.assertEqual(result.capture.returncode, 1, result.capture.stderr)
        self.assertEqual(result.upload.returncode, 1, result.upload.stderr)
        self.assertEqual(result.spool_count, 0)
        self.assertEqual(result.aws_calls, 0)
        self.assertTrue(result.database_unchanged)

    def test_safe_spool_backlog_is_bounded_when_cloudwatch_is_unavailable(self):
        result = run_log_uploader(0, aws_status=19, backlog_files=24)
        self.assertEqual(result.capture.returncode, 0, result.capture.stderr)
        self.assertEqual(result.upload.returncode, 1, result.upload.stderr)
        self.assertGreater(result.spool_count, 0)
        self.assertLessEqual(result.spool_count, 16)
        self.assertLessEqual(result.spool_bytes, 4 * 1024 * 1024)
        self.assertTrue(result.database_unchanged)

        draining = run_log_uploader(0, backlog_files=6)
        self.assertEqual(draining.capture.returncode, 0, draining.capture.stderr)
        self.assertEqual(draining.upload.returncode, 1, draining.upload.stderr)
        self.assertGreater(draining.spool_count, 0)
        self.assertEqual(len(draining.batches), 4)


    def test_cloudwatch_diagnostic_retention_is_ninety_days(self):
        template = (ROOT / "deploy/aws/template.yaml").read_text(encoding="utf-8")
        start = template.index("  RuntimeLogGroup:")
        end = template.index("\n  AlertTopic:", start)
        self.assertIn("RetentionInDays: 90", template[start:end])

    def test_formal_control_plane_exposes_one_day_paper_timeline(self):
        template = (ROOT / "deploy/aws/template.yaml").read_text(encoding="utf-8")
        workflow = (ROOT / ".github/workflows/cloud-operations.yml").read_text(encoding="utf-8")
        dispatcher = (ROOT / "internal/papercontrol/execute.go").read_text(encoding="utf-8")
        self.assertIn("agent-paper-timeline", workflow)
        self.assertIn("agent-paper-timeline", template)
        self.assertIn('"paper-day", "timeline"', dispatcher)
        self.assertIn("operation-log.sqlite3", dispatcher)


    def test_rehearsal_adapter_stays_outside_operational_inboxes(self):
        source = paper_tools_source()
        rehearsal = source[source.index("rehearse_agent_paper_decision() {"):source.index("rehearse_offsession_daily_selection() {")]
        for contract in (
            "handoff_args=(paper-day accept-decision --environment development",
            '--operation-log-db "/opt/aiql/workspace/exports/agent-paper-inputs/qa/$qa_id/capture-trace.sqlite3"',
            '--decision "/opt/aiql/workspace/exports/agent-paper-inputs/qa/$qa_id/$phase-output/paper-decision.json"',
            'handoff_args+=(--premarket-decision "$premarket_container")',
            'quant-cloud-runtime "${handoff_args[@]}"',
            "--tmpfs /opt/aiql/workspace/automation/agent-paper-inbox",
            'qa_root="/srv/aiql/paper/exports/agent-paper-inputs/qa/$qa_id"',
            'source=$qa_root/accepted,target=/run/aiql-accepted,readonly',
        ):
            self.assertIn(contract, rehearsal)
        self.assertNotIn("stage_decision", rehearsal)
        self.assertNotIn("source=/srv/aiql/paper/workspace/automation/agent-paper-inbox", rehearsal)

    def test_runtime_control_artifacts_use_the_existing_automation_mount(self):
        daily = (ROOT / "tools/ops/lib/daily_release.py").read_text(encoding="utf-8")
        trial = (ROOT / "tools/ops/lib/paper_trial_candidate.py").read_text(encoding="utf-8")
        for source in (daily, trial):
            self.assertIn("workspace/automation/runtime-control/releases/", source)
            self.assertNotIn('"workspace/releases/', source)
        self.assertIn("workspace/automation/runtime-control/experimental-paper-entries/", daily)
        self.assertNotIn('"workspace/experimental-paper/entries/', daily)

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
        adapter = paper_tools_source()
        self.assertIn('service("aiql-agent-paper-regime-shadow", "regime-shadow", "5m", "", dailySHA)', renderer)
        self.assertNotIn("regime-shadow.timer", renderer)
        self.assertIn('"start", "--no-block", "aiql-agent-paper-regime-shadow.service"', decision)
        accepted = runtime[runtime.index('case "accept-selection":'):runtime.index('case "accept-decision":')]
        self.assertNotIn("ObserveRegimeShadow", accepted)
        self.assertIn("RecordDailyRegimeShadow", runtime)
        self.assertIn('case "regime-shadow":', runtime)
        for contract in ("isolated_active_selection_and_acceptance", "Active selector rehearsal evidence", '(.status=="observed" or .status=="not_observed")', "Regime shadow rehearsal evidence"):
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
