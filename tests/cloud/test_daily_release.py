"""The production migration with isolated Docker/systemd and real recovery files."""
import importlib.util
import contextlib
import hashlib
import io
import json
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

from tests.cloud import test_paper_switch_host as host_fixture
from tests.cloud.test_paper_switch import ROOT, IMAGE, switcher

sys.modules["paper_switch"] = switcher
spec = importlib.util.spec_from_file_location("daily_platform_release", ROOT / "deploy/host/daily_release.py")
daily = importlib.util.module_from_spec(spec)
spec.loader.exec_module(daily)
NEW_IMAGE = IMAGE[:-64] + "b" * 64


def active_selector_evidence():
    return "Active selector rehearsal evidence " + json.dumps({
        "status": "passed", "execution_scope": "isolated_active_selection_and_acceptance",
        "selector_version": "2.0.0", "regime_spec_version": "2.1.0",
        "active_regime_verified": True, "strategy_eligibility_verified": True, "decision_action": "enter",
        "proposal_sha256": "b" * 64, "broker_access": False, "orders_submitted": 0,
        "canonical_decision_changed": False, "simulation": True, "live_effect": "none",
    })


class DailyMigrationTests(unittest.TestCase):
    def test_activation_failure_returns_only_known_step_and_safe_code(self):
        stdout = json.dumps({"tool":"ops","error":{"code":"daily_roster_admission_invalid","message":"PRIVATE_ACCOUNT_AND_CREDENTIAL"},"data":{"account":"PRIVATE_ACCOUNT_AND_CREDENTIAL"}})
        stderr = "PRIVATE_ACCOUNT_AND_CREDENTIAL\nAIQL_PAPER_STAGE=control_rehearsal\nAIQL_PAPER_STAGE=admit_release\nAIQL_PAPER_STAGE=private_credential\n"
        self.assertEqual(daily.safe_activation_failure(stdout,stderr),{"stage":"admit_release","error_code":"daily_roster_admission_invalid"})
        self.assertNotIn("PRIVATE",json.dumps(daily.safe_activation_failure(stdout,stderr)))
        self.assertEqual(daily.safe_activation_failure(json.dumps({"tool":"ops","error":{"code":"a"*64}}),""),{"stage":"unknown","error_code":"unavailable"})

    def test_child_failure_reaches_operator_without_provider_output(self):
        child = Mock(returncode=1)
        child.communicate.return_value = (json.dumps({"tool":"ops","error":{"code":"daily_context_mismatch","message":"PRIVATE_VALUE"}}),"AIQL_PAPER_STAGE=admit_release\nPRIVATE_VALUE")
        output = io.StringIO()
        with patch.object(daily.subprocess,"Popen",return_value=child), contextlib.redirect_stdout(output):
            with self.assertRaisesRegex(RuntimeError,"exited 1"):
                daily.DailyHost.call(object(),"/usr/local/bin/aiql-agent-paper","activate-daily","candidate")
        result = json.loads(output.getvalue())
        self.assertEqual(result["stage"],"admit_release")
        self.assertEqual(result["error_code"],"daily_context_mismatch")
        self.assertNotIn("PRIVATE_VALUE",output.getvalue())

    def test_child_success_forwards_only_validated_regime_shadow_evidence(self):
        shadow = {
            "status": "not_observed",
            "observation": {
                "regime_shadow_observation_schema_version": 1,
                "status": "not_observed", "reason": "shadow_summary_unavailable",
                "trading_date": "2026-09-23", "source_product": "TX",
                "spec_id": "tmf-daily-tx-source-two-dimensional", "spec_version": "2.1.0",
                "spec_sha256": "4ec3edd75f651af90de90c9ba859f20ff8a0a790346be84312e8b14456c78efa",
                "active_regime_observed": False,
                "selector_effect": "none", "paper_effect": "none", "live_effect": "none",
                "private": "PRIVATE_ACCOUNT_AND_CREDENTIAL",
            },
            "transaction_authority": False, "live_effect": "none",
            "private": "PRIVATE_ACCOUNT_AND_CREDENTIAL",
        }
        child = Mock(returncode=0)
        child.communicate.return_value = ("private child output\n" + active_selector_evidence() + "\nRegime shadow rehearsal evidence " + json.dumps(shadow), "")
        output = io.StringIO()
        with patch.object(daily.subprocess, "Popen", return_value=child), contextlib.redirect_stdout(output):
            daily.DailyHost.call(object(), "/usr/local/bin/aiql-agent-paper", "activate-daily", "candidate")
        evidence = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(evidence[0]["status"], "active_selector_rehearsal_recorded")
        self.assertEqual(evidence[1]["status"], "regime_shadow_rehearsal_recorded")
        self.assertEqual(evidence[1]["observation"]["status"], "not_observed")
        self.assertEqual(evidence[1]["observation"]["reason"], "shadow_summary_unavailable")
        self.assertFalse(evidence[1]["transaction_authority"])
        self.assertNotIn("PRIVATE", output.getvalue())

        shadow["observation"]["reason"] = "PRIVATE_ACCOUNT_AND_CREDENTIAL"
        self.assertIsNone(daily.safe_regime_shadow_rehearsal("Regime shadow rehearsal evidence " + json.dumps(shadow)))
        shadow["status"] = shadow["observation"]["status"] = "observed"
        shadow["observation"]["reason"] = ""
        self.assertIsNone(daily.safe_regime_shadow_rehearsal("Regime shadow rehearsal evidence " + json.dumps(shadow)))

        observed = {
            "status": "observed", "transaction_authority": False, "live_effect": "none",
            "observation": {
                "regime_shadow_observation_schema_version": 1, "status": "observed",
                "trading_date": "2026-09-23", "source_product": "TX", "source_as_of": "2026-09-22",
                "spec_id": "tmf-daily-tx-source-two-dimensional", "spec_version": "2.1.0",
                "spec_sha256": "4ec3edd75f651af90de90c9ba859f20ff8a0a790346be84312e8b14456c78efa",
                "direction": "Bull", "volatility": "Normal", "evidence_sha256": "a" * 64,
                "active_regime_observed": True, "active_direction": "Bull", "active_volatility": "High",
                "direction_match": True, "volatility_match": False,
                "selector_effect": "none", "paper_effect": "none", "live_effect": "none",
            },
        }
        observed_line = "Regime shadow rehearsal evidence " + json.dumps(observed)
        self.assertIsNotNone(daily.safe_regime_shadow_rehearsal(observed_line))
        observed["observation"]["direction_match"] = False
        self.assertIsNone(daily.safe_regime_shadow_rehearsal("Regime shadow rehearsal evidence " + json.dumps(observed)))

    def test_child_success_without_valid_shadow_evidence_fails_closed(self):
        child = Mock(returncode=0)
        child.communicate.return_value = ("Daily selection zero-order worker rehearsal passed", "")
        with patch.object(daily.subprocess, "Popen", return_value=child):
            with self.assertRaisesRegex(RuntimeError, "omitted validated active selector rehearsal evidence"):
                daily.DailyHost.call(object(), "/usr/local/bin/aiql-agent-paper", "activate-daily", "candidate")

    def test_active_selector_evidence_is_strict_and_redacted(self):
        self.assertIsNotNone(daily.safe_active_selector_rehearsal(active_selector_evidence()))
        value = json.loads(active_selector_evidence().split(" ", 4)[4])
        value["proposal_sha256"] = "PRIVATE_ACCOUNT_AND_CREDENTIAL"
        self.assertIsNone(daily.safe_active_selector_rehearsal("Active selector rehearsal evidence " + json.dumps(value)))
        value = json.loads(active_selector_evidence().split(" ", 4)[4])
        value["strategy_eligibility_verified"] = False
        self.assertIsNone(daily.safe_active_selector_rehearsal("Active selector rehearsal evidence " + json.dumps(value)))

    def test_docker_startup_failures_keep_only_a_fixed_error_code(self):
        for message, code in (
            ('bind source path does not exist: /private/account', 'decision_mount_source_missing'),
            ('Duplicate mount point: /private/account', 'decision_mount_destination_duplicate'),
            ('Cannot connect to the Docker daemon at private-endpoint', 'docker_daemon_unavailable'),
        ):
            with self.subTest(code=code):
                result = daily.safe_activation_failure('', message)
                self.assertEqual(result['error_code'], code)
                self.assertNotIn('private', json.dumps(result))

    def setUp(self):
        host_fixture.HostAdapterTests.setUp(self)
        self.host.__class__ = daily.DailyHost
        self.host.selector = self.root / "paper-selector/current.json"
        self.host.daily_candidates = self.root / "daily-candidates"
        self.host.selector.parent.mkdir(parents=True)
        self.old_selector = b'{"paper_selector_schema_version":1,"version":"1.0.0"}'
        self.host.selector.write_bytes(self.old_selector)
        selector = b'{"paper_selector_schema_version":1,"version":"2.0.0"}'
        selector_path = self.host.daily_candidates / "daily-test/selector.json"
        selector_path.parent.mkdir(parents=True)
        selector_path.write_bytes(selector)
        self.metadata = {"daily_candidate_schema_version": 2, "release_id": "daily-test", "image_digest": NEW_IMAGE, "selector": {"path": "selector.json", "sha256": hashlib.sha256(selector).hexdigest()}, "roster": {"strategies": [{}]}}
        self.migration_failure = None
        self.crash = False

    def call(self, *command, input=None):
        if command[:2] == ("/usr/local/bin/aiql-host", "release"):
            self.calls.append(command)
            (self.host.deployments / "paper.current").write_text(command[2])
            self.container["Config"]["Image"] = command[2]
            self.fail("release")
            return ""
        if command[:2] == ("/usr/local/bin/aiql-agent-paper", "activate-daily"):
            self.calls.append(command)
            raw = json.dumps({"daily_context_schema_version": 1, "operational_release_id": command[2]}).encode()
            (self.host.runtime / switcher.CONTEXTS[0]).write_bytes(raw)
            for unit in switcher.FIXED:
                self.timers[unit] = {"UnitFileState": "enabled", "ActiveState": "active"}
                self.fail("activate")
            self.fail("all_timers")
            return ""
        if command[:2] == ("/usr/local/bin/aiql-agent-paper", "recovery-status"):
            self.assertTrue(all(value == {"UnitFileState": "disabled", "ActiveState": "inactive"} for value in self.timers.values()), "real recovery-status requires every timer paused")
        return host_fixture.HostAdapterTests.call(self, *command, input=input)

    def fail(self, phase):
        if self.migration_failure == phase:
            self.migration_failure = None
            if self.crash:
                raise KeyboardInterrupt("process interrupted after mutation")
            raise RuntimeError("injected " + phase)

    def test_migrate_and_retry_install_once_and_restore_four_timers(self):
        self.assertFalse(daily.migrate(self.metadata, self.host)["idempotent_replay"])
        self.assertTrue(daily.migrate(self.metadata, self.host)["idempotent_replay"])
        self.assertEqual(json.loads(self.host.selector.read_bytes())["version"], "2.0.0")
        self.assertEqual(sum(command[1] == "release" for command in self.calls), 1)
        self.assertIsNone(self.host.pending())
        self.assertTrue(daily.matches(self.host, self.metadata, self.host.snapshot()))

    def test_invalid_selector_is_rejected_before_paper_pause(self):
        before = self.host.snapshot()
        self.metadata["selector"]["sha256"] = "f" * 64
        with self.assertRaisesRegex(ValueError, "selector differs"):
            daily.migrate(self.metadata, self.host)
        self.assertEqual(self.host.snapshot(), before)
        self.assertFalse(any(command[:2] == ("systemctl", "disable") for command in self.calls))

    def test_failure_after_image_or_partial_activation_restores_original(self):
        for phase in ("release", "activate"):
            with self.subTest(phase=phase):
                before = self.host.snapshot()
                self.migration_failure = phase
                with self.assertRaises(RuntimeError):
                    daily.migrate(self.metadata, self.host)
                self.assertEqual(self.host.snapshot(), before)
                self.assertEqual(self.host.selector.read_bytes(), self.old_selector)
                self.assertIsNone(self.host.pending())

    def test_interruption_after_image_or_partial_activation_recovers_on_same_entry(self):
        self.migration_failure, self.crash = "release", True
        with self.assertRaises(KeyboardInterrupt):
            daily.migrate(self.metadata, self.host)
        self.assertIsNotNone(self.host.pending())
        self.assertFalse(daily.migrate(self.metadata, self.host)["idempotent_replay"])
        self.assertTrue(daily.matches(self.host, self.metadata, self.host.snapshot()))
        self.assertIsNone(self.host.pending())

    def test_interruption_with_partial_timers_restores_then_completes(self):
        self.migration_failure, self.crash = "activate", True
        with self.assertRaises(KeyboardInterrupt):
            daily.migrate(self.metadata, self.host)
        self.assertFalse(daily.migrate(self.metadata, self.host)["idempotent_replay"])
        self.assertTrue(daily.matches(self.host, self.metadata, self.host.snapshot()))

    def test_interruption_after_all_timers_completes_without_redeploying(self):
        self.migration_failure, self.crash = "all_timers", True
        with self.assertRaises(KeyboardInterrupt):
            daily.migrate(self.metadata, self.host)
        self.assertTrue(daily.migrate(self.metadata, self.host)["idempotent_replay"])
        self.assertEqual(sum(command[1] == "release" for command in self.calls), 1)
        self.assertIsNone(self.host.pending())

    def test_unknown_broker_never_restores_even_if_next_probe_would_be_flat(self):
        original = self.old_context
        self.flat = False
        with self.assertRaises(switcher.UnsafeState):
            daily.migrate(self.metadata, self.host)
        self.flat = True
        with self.assertRaises(switcher.UnsafeState):
            daily.migrate(self.metadata, self.host)
        self.assertTrue(self.host.gate.exists())
        self.assertEqual((self.host.runtime / switcher.CONTEXTS[0]).read_bytes(), original)
        self.assertFalse(any(value["ActiveState"] == "active" for value in self.timers.values()))
        self.assertFalse(any("release" in command for command in self.calls))

    def test_release_timeout_terminates_group_and_cannot_enter_rollback(self):
        child = Mock(pid=12345, returncode=-15)
        child.communicate.side_effect = [subprocess.TimeoutExpired("release", 900), ("", "")]
        with patch.object(daily.subprocess, "Popen", return_value=child), patch.object(daily.os, "killpg", create=True) as kill, patch.object(daily.signal, "SIGKILL", 9, create=True):
            with self.assertRaises(switcher.UnsafeState):
                daily.DailyHost().call("/usr/local/bin/aiql-host", "release", NEW_IMAGE)
            kill.assert_called_once_with(12345, daily.signal.SIGTERM)
        original_call = self.host.call
        def timeout(*args, **kwargs):
            if args[:2] == ("/usr/local/bin/aiql-host", "release"):
                raise switcher.UnsafeState("unknown release terminal state")
            return original_call(*args, **kwargs)
        self.host.call = timeout
        with self.assertRaises(switcher.UnsafeState):
            daily.migrate(self.metadata, self.host)
        self.assertTrue(self.host.gate.exists())
        self.assertIsNotNone(self.host.pending())
