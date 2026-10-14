"""The production migration with isolated Docker/systemd and real recovery files."""
import importlib.util
import contextlib
import hashlib
import io
import json
import shutil
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from datetime import datetime, timezone

from tests.cloud import test_paper_switch_host as host_fixture
from tests.cloud.test_paper_switch import ROOT, IMAGE, switcher

sys.modules["paper_switch"] = switcher
spec = importlib.util.spec_from_file_location("daily_platform_release", ROOT / "deploy/host/daily_release.py")
daily = importlib.util.module_from_spec(spec)
spec.loader.exec_module(daily)
NEW_IMAGE = IMAGE[:-64] + "b" * 64


class MigrationRequestTests(unittest.TestCase):
    def test_normal_migration_keeps_the_taipei_maintenance_window(self):
        for hour, minute, allowed in ((8,14,True),(8,15,False),(9,30,False),(13,59,False),(14,0,True)):
            at = datetime(2026,9,24,hour,minute,tzinfo=daily.TAIPEI)
            with self.subTest(at=at):
                if allowed:
                    self.assertEqual(daily.migration_request("daily-test", at), ("daily-test",None,False))
                else:
                    with self.assertRaisesRegex(ValueError,"maintenance window"):
                        daily.migration_request("daily-test",at)

    def test_paused_repair_is_explicit_and_expires_on_its_taipei_date(self):
        at = datetime(2026,9,24,1,30,tzinfo=timezone.utc)
        self.assertEqual(daily.migration_request("daily-test/paused-repair-2026-09-24",at),("daily-test","2026-09-24",False))
        self.assertEqual(daily.migration_request("daily-test/paused-night-repair-2026-09-24",at),("daily-test","2026-09-24",True))
        for request in ("daily-test/paused-repair-2026-09-23","daily-test/paused-repair-2026-09-25","daily-test/paused-repair-2026-99-24","../daily-test/paused-repair-2026-09-24","daily-test/paused-repair"):
            with self.subTest(request=request), self.assertRaises(ValueError):
                daily.migration_request(request,at)

    def test_paused_night_repair_can_rehearse_a_recent_completed_session(self):
        at = datetime(2026,9,27,1,30,tzinfo=daily.TAIPEI)
        self.assertEqual(
            daily.migration_request("daily-test/paused-night-repair-2026-09-24",at),
            ("daily-test","2026-09-24",True),
        )
        with self.assertRaisesRegex(ValueError,"last seven"):
            daily.migration_request("daily-test/paused-night-repair-2026-09-19",at)



class AuxiliaryMarketSeedTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.source = Path(temporary.name) / "development"
        self.target = Path(temporary.name) / "paper"
        self.source.mkdir()
        self.target.mkdir()
        self.fee = daily.AUXILIARY_ROOTS[1]
        root = self.source / self.fee
        root.mkdir(parents=True)
        (root / "latest-index.json").write_bytes(b'{"snapshots":[]}')
        (root / "facts.jsonl").write_bytes(b'{"date":"2026-09-22"}\n')
        (self.source / "research-history.duckdb").write_bytes(b"market-research-fixture")
        self.metadata = {"roster": {"strategies": [{"market_roots": ["workspace/data/market/" + self.fee]}]}}

    def test_seed_is_bounded_atomic_and_does_not_overwrite_paper_data(self):
        (self.source / "runtime.sqlite3").write_bytes(b"must-not-copy")
        result = daily.seed_market_inputs(self.metadata, self.source, self.target)
        self.assertEqual(result["seeded_datasets"], 2)
        self.assertFalse((self.target / "runtime.sqlite3").exists())
        database = self.target / "research-history.duckdb"
        database.write_bytes(b"existing-paper-cache")
        repeated = daily.seed_market_inputs(self.metadata, self.source, self.target)
        self.assertEqual(repeated["seeded_datasets"], 0)
        self.assertEqual(database.read_bytes(), b"existing-paper-cache")
        self.assertFalse(list(self.target.rglob(".market-seed-*")))

    def test_missing_projection_stops_before_any_target_is_published(self):
        (self.source / self.fee / "latest-index.json").unlink()
        with self.assertRaisesRegex(ValueError, "indexed market facts"):
            daily.seed_market_inputs(self.metadata, self.source, self.target)
        self.assertEqual(list(self.target.iterdir()), [])

    def test_a_changing_source_cannot_publish_a_partial_database(self):
        original = daily.shutil.copyfile
        def changing_copy(source, target):
            original(source, target)
            if source.name == "research-history.duckdb":
                source.write_bytes(b"changed-source")
        with patch.object(daily.shutil, "copyfile", changing_copy):
            with self.assertRaisesRegex(ValueError, "source changed"):
                daily.seed_market_inputs(self.metadata, self.source, self.target)
        self.assertFalse((self.target / "research-history.duckdb").exists())
        self.assertFalse(list(self.target.rglob(".market-seed-*")))

    def test_uncheckpointed_source_is_rejected_without_discarding_wal(self):
        wal = self.source / "research-history.duckdb.wal"
        wal.write_bytes(b"committed-data-not-in-base-file")
        with self.assertRaisesRegex(ValueError, "checkpoint"):
            daily.seed_market_inputs(self.metadata, self.source, self.target)
        self.assertTrue(wal.exists())
        self.assertEqual(list(self.target.iterdir()), [])

    @unittest.skipIf(sys.platform == "win32", "Production lock and symlink layout is Linux")
    def test_formal_alias_and_actual_writer_locks_guard_the_initial_seed(self):
        import fcntl
        with tempfile.TemporaryDirectory() as directory:
            host = Path(directory)
            operational = host / "operational"
            target = operational / "workspace/data/market"
            target.mkdir(parents=True)
            (host / "paper").symlink_to(operational, target_is_directory=True)
            source = host / "development/workspace/data/market"
            daily.shutil.copytree(self.source, source)
            control = operational / "runtime"
            control.mkdir()
            (control / "agent-paper-runtime-context.json").write_text(json.dumps({
                "context_schema_version": 3, "mode": "paper", "status": "active"
            }))
            prepared = host / "daily-candidates/test"
            prepared.mkdir(parents=True)
            (prepared / "prepared.json").write_text(json.dumps({"release_id": "test", **self.metadata}))
            locks = host / "locks"
            locks.mkdir()
            for name in ("development-control.lock", "control.lock"):
                with (locks / name).open("a+b") as held:
                    fcntl.flock(held.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    with self.assertRaisesRegex(ValueError, "runtime operation busy"):
                        daily.seed_prepared_market("test", host, locks)
            with patch.object(daily.subprocess, "check_output", return_value="false\n"):
                result = daily.seed_prepared_market("test", host, locks)
            self.assertEqual(result["seeded_datasets"], 2)
            self.assertTrue((target / self.fee / "latest-index.json").is_file())

    def test_canonical_active_roster_binding_cannot_hide_auxiliary_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            host = Path(directory)
            runtime = host / "operational/runtime"
            runtime.mkdir(parents=True)
            relative = "workspace/automation/runtime-control/rosters/active.json"
            path = host / "operational" / relative
            path.parent.mkdir(parents=True)
            raw = json.dumps(self.metadata["roster"]).encode()
            path.write_bytes(raw)
            context = {"mode": "paper", "status": "active", "daily_context_schema_version": 1,
                       "roster_reference": {"path": relative, "sha256": daily.hashlib.sha256(raw).hexdigest()}}
            (runtime / "agent-paper-runtime-context.json").write_text(json.dumps(context))
            self.assertIn("workspace/data/market/" + self.fee, daily.active_market_roots(host))
            path.write_bytes(b'{"strategies":[]}')
            with self.assertRaisesRegex(ValueError, "binding differs"):
                daily.active_market_roots(host)

def active_selector_evidence():
    return "Active selector rehearsal evidence " + json.dumps({
        "status": "passed", "execution_scope": "isolated_active_selection_and_acceptance",
        "selector_version": "2.0.0", "regime_spec_version": "2.1.0",
        "proposal_action": "select", "active_regime_verified": True, "strategy_eligibility_verified": True,
        "cash_path_verified": False, "decision_action": "enter",
        "proposal_sha256": "b" * 64, "broker_access": False, "orders_submitted": 0,
        "canonical_decision_changed": False, "simulation": True, "live_effect": "none",
    })


def cash_selector_evidence():
    return "Active selector rehearsal evidence " + json.dumps({
        "status": "passed", "execution_scope": "isolated_active_selection_and_acceptance",
        "selector_version": "2.0.0", "regime_spec_version": "2.1.0",
        "proposal_action": "cash", "decision_action": "cash",
        "active_regime_verified": False, "strategy_eligibility_verified": False,
        "cash_path_verified": True, "proposal_sha256": "c" * 64,
        "broker_access": False, "orders_submitted": 0,
        "canonical_decision_changed": False, "simulation": True, "live_effect": "none",
    })


def offsession_selector_evidence():
    return "Off-session selector replay evidence " + json.dumps({
        "status": "passed", "execution_scope": "isolated_selection_and_acceptance",
        "trading_date": "2026-09-23", "replay_anchor": "2026-09-24", "replay_age_days": 1,
        "selector_version": "2.0.0", "regime_binding_version": "2.1.0",
        "historical_regime_binding_verified": True, "canonical_shadow_reused": False,
        "strategy_eligibility_verified": True, "decision_action": "cash",
        "proposal_sha256": "c" * 64, "broker_access": False, "orders_submitted": 0,
        "canonical_decision_changed": False, "transaction_authority": False,
        "simulation": True, "live_effect": "none", "private": "PRIVATE_ACCOUNT",
    })



class DailyMigrationTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("jq"), "jq required")
    def test_paused_validation_has_a_same_day_explicit_request_and_strict_cloud_receipt(self):
        at=datetime(2026,10,14,13,0,tzinfo=daily.TAIPEI)
        self.assertEqual(daily.migration_request("probe/paused-validation-2026-10-14",at),("probe","2026-10-14",False))
        with self.assertRaises(ValueError):daily.migration_request("probe/paused-validation-2026-10-13",at)
        source=(ROOT/".github/workflows/cloud-operations.yml").read_text(encoding="utf-8")
        marker="jq -e --arg release"
        start=source.index(marker)
        start=source.index("'",start)+1
        expression=source[start:source.index("' <<<",start)]
        value={"status":"portfolio_paper_configured_paused","release_id":"probe","timers_enabled_active":False,"safe_paused":True,"paper_was_active":False,"runtime_started":"not_observed","full_cycle_completed":"not_observed","live_effect":"none"}
        for mutate,passed in (({},True),({"timers_enabled_active":True},False),({"paper_was_active":True},False),({"safe_paused":False},False)):
            payload={"stdout":json.dumps({**value,**mutate})}
            process=subprocess.run(["jq","-e","--arg","release","probe","--arg","key","probe/paused-validation-2026-10-14",expression],input=json.dumps(payload),text=True,capture_output=True,timeout=5)
            self.assertEqual(process.returncode==0,passed,process.stderr)

    def test_candidate_data_counts_survive_bounded_rehearsal_projection(self):
        value=json.loads(active_selector_evidence().split(" ",4)[4])
        value.update(available_candidate_count=3,data_unavailable_candidate_count=1,failed_market_root_count=1)
        projected=daily.safe_active_selector_rehearsal("Active selector rehearsal evidence "+json.dumps(value))
        self.assertEqual(projected["available_candidate_count"],3)
        self.assertEqual(projected["data_unavailable_candidate_count"],1)
        for invalid in (True,33,"PRIVATE_SECRET"):
            value["failed_market_root_count"]=invalid
            self.assertIsNone(daily.safe_active_selector_rehearsal("Active selector rehearsal evidence "+json.dumps(value)))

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

    def test_verified_cash_is_a_distinct_zero_order_release_rehearsal(self):
        result = daily.safe_active_selector_rehearsal(cash_selector_evidence())
        self.assertIsNotNone(result)
        self.assertEqual(result["proposal_action"], "cash")
        self.assertEqual(result["decision_action"], "cash")
        self.assertFalse(result["active_regime_verified"])
        self.assertFalse(result["strategy_eligibility_verified"])
        self.assertTrue(result["cash_path_verified"])
        for wrong in ({"cash_path_verified": False}, {"orders_submitted": 1}, {"active_regime_verified": True}, {"strategy_eligibility_verified": True}):
            value = json.loads(cash_selector_evidence().split(" ", 4)[4])
            value.update(wrong)
            self.assertIsNone(daily.safe_active_selector_rehearsal("Active selector rehearsal evidence " + json.dumps(value)))

    @unittest.skipUnless(shutil.which("jq"), "jq required")
    def test_host_accepts_only_the_verified_cash_receipt(self):
        host = (ROOT / "deploy/host/aiql-agent-paper").read_text(encoding="utf-8")
        marker = "printf '%s' \"$acceptance\" | jq -e '"
        start = host.index(marker + '.status=="passed" and .execution_scope=="isolated_active_selection_and_acceptance"') + len(marker)
        expression = host[start:host.index("' >/dev/null || return 1", start)]
        value = json.loads(cash_selector_evidence().split(" ", 4)[4])
        result = subprocess.run(["jq", "-e", expression], input=json.dumps(value), text=True, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        value["orders_submitted"] = 1
        rejected = subprocess.run(["jq", "-e", expression], input=json.dumps(value), text=True, capture_output=True, timeout=5)
        self.assertNotEqual(rejected.returncode, 0)

    def test_offsession_selector_evidence_is_strict_redacted_and_accepted_only_with_night_receipt(self):
        projected = daily.safe_offsession_selector_rehearsal(offsession_selector_evidence())
        self.assertEqual(projected["status"], "offsession_selector_replay_recorded")
        self.assertEqual(projected["replay_date"], "2026-09-23")
        self.assertEqual(projected["replay_anchor"], "2026-09-24")
        self.assertNotIn("PRIVATE", json.dumps(projected))
        value = json.loads(offsession_selector_evidence().split(" ", 4)[4])
        value["replay_age_days"] = 2
        self.assertIsNone(daily.safe_offsession_selector_rehearsal("Off-session selector replay evidence " + json.dumps(value)))
        unavailable = json.loads(offsession_selector_evidence().split(" ", 4)[4])
        unavailable["status"] = "not_observed"
        unavailable["reason"] = "historical_control_incompatible"
        for key in ("selector_version","regime_binding_version","decision_action","strategy_eligibility_verified","historical_regime_binding_verified","canonical_shadow_reused"):
            unavailable.pop(key)
        unavailable_result = daily.safe_offsession_selector_rehearsal("Off-session selector replay evidence " + json.dumps(unavailable))
        self.assertEqual(unavailable_result["status"], "offsession_selector_replay_not_observed")
        night = {
            "status":"night_input_rehearsal_passed","evidence_mode":"historical-rehearsal","image_digest":"example/runtime@sha256:"+"a"*64,
            "trading_date":"2026-09-29","signal_date":"2026-09-24",
            "strategy_id":"tmf-day-price-shock-night-reversal","strategy_version":"0.2.0",
            "signal":"flat","regime_direction":"Sideway","orders_submitted":0,
            "canonical_decision_changed":False,"simulation":True,"live_effect":"none",
        }
        child = Mock(returncode=0)
        child.communicate.return_value = (offsession_selector_evidence()+"\n"+json.dumps(night),"")
        output=io.StringIO()
        with patch.object(daily.subprocess,"Popen",return_value=child),contextlib.redirect_stdout(output):
            daily.DailyHost.call(object(),"/usr/local/bin/aiql-agent-paper","activate-daily","candidate","night-input-2026-09-24")
        evidence=[json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual([item["status"] for item in evidence],["offsession_selector_replay_recorded","night_input_rehearsal_recorded"])

    def test_night_input_evidence_is_strict_and_redacted(self):
        value = {
            "status": "night_input_rehearsal_passed",
            "evidence_mode": "current",
            "image_digest": "example/runtime@sha256:" + "a" * 64,
            "trading_date": "2026-09-29",
            "signal_date": "2026-09-24",
            "strategy_id": "tmf-day-price-shock-night-reversal",
            "strategy_version": "0.2.0",
            "signal": "flat",
            "regime_direction": "Sideway",
            "orders_submitted": 0,
            "canonical_decision_changed": False,
            "simulation": True,
            "live_effect": "none",
        }
        result = daily.safe_night_input_rehearsal(json.dumps(value))
        self.assertEqual(result["status"], "night_input_rehearsal_recorded")
        self.assertEqual(result["orders_submitted"], 0)
        value["private"] = "PRIVATE_ACCOUNT_AND_CREDENTIAL"
        self.assertNotIn("PRIVATE", json.dumps(daily.safe_night_input_rehearsal(json.dumps(value))))
        value["orders_submitted"] = 1
        self.assertIsNone(daily.safe_night_input_rehearsal(json.dumps(value)))
        value = json.loads(active_selector_evidence().split(" ", 4)[4])
        value["strategy_eligibility_verified"] = False
        self.assertIsNone(daily.safe_active_selector_rehearsal("Active selector rehearsal evidence " + json.dumps(value)))

    def test_docker_startup_failures_keep_only_a_fixed_error_code(self):
        for message, code in (
            ('bind source path does not exist: /private/account', 'decision_mount_source_missing'),
            ('Duplicate mount point: /private/account', 'decision_mount_destination_duplicate'),
            ('Cannot connect to the Docker daemon at private-endpoint', 'docker_daemon_unavailable'),
            ('off-session daily selection rehearsal failed: selected strategy lacks canonical eligibility PRIVATE_ACCOUNT', 'offsession_strategy_ineligible'),
            ('off-session daily selection rehearsal failed: historical deterministic Regime shadow did not validate the selector PRIVATE_ACCOUNT', 'offsession_shadow_recomputed_invalid'),
        ):
            with self.subTest(code=code):
                result = daily.safe_activation_failure('', message)
                self.assertEqual(result['error_code'], code)
                self.assertNotIn('private', json.dumps(result))

    def setUp(self):
        host_fixture.HostAdapterTests.setUp(self)
        self.timers["aiql-daily-review"] = {"UnitFileState": "disabled", "ActiveState": "inactive"}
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
        program_path = "workspace/automation/runtime-control/contexts/daily-test-portfolio-program.json"
        program_raw = json.dumps({"operational_release_id": "daily-test", "exact_image_digest": NEW_IMAGE}).encode()
        target = self.host.paper / program_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(program_raw)
        self.metadata = {"portfolio_candidate_schema_version": 2, "release_id": "daily-test", "image_digest": NEW_IMAGE, "selector": {"path": "selector.json", "sha256": hashlib.sha256(selector).hexdigest()}, "roster": {"strategies": [{}]}, "portfolio_program": {"strategy_contexts": [{}, {}]}, "portfolio_program_reference": {"path": program_path, "sha256": daily.hashlib.sha256(program_raw).hexdigest()}}
        self.migration_failure = None
        self.crash = False

    def call(self, *command, input=None):
        if command[:2] == ("docker","exec") and "paper-portfolio" in command and any(action in command for action in ("reconcile","status")):
            self.calls.append(command)
            self.fail("terminal_reconcile")
            return json.dumps({"status":"reconciled" if "reconcile" in command else "observed","release_id":self.metadata["release_id"],"program_sha256":self.metadata["portfolio_program_reference"]["sha256"],"day_lane_flat":True,"multi_day_held":False,"pending_order":False,"simulation":True,"live_effect":"none"})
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
            if command[-1] != "keep-paused":
                for unit in switcher.PORTFOLIO:
                    self.timers[unit] = {"UnitFileState": "enabled", "ActiveState": "active"}
                    self.fail("activate")
            else:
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
        activation=next(command for command in self.calls if command[:2]==("/usr/local/bin/aiql-agent-paper","activate-daily"))
        self.assertEqual(activation,("/usr/local/bin/aiql-agent-paper","activate-daily","daily-test"))

    def test_review_timer_is_paused_for_image_switch_and_restored_on_rollback(self):
        self.timers["aiql-daily-review"] = {"UnitFileState": "enabled", "ActiveState": "active"}
        self.migration_failure = "activate"
        with self.assertRaises(RuntimeError):
            daily.migrate(self.metadata, self.host)
        self.assertEqual(self.timers["aiql-daily-review"], {"UnitFileState": "enabled", "ActiveState": "active"})
        self.assertEqual((self.host.deployments / "paper.current").read_text(), IMAGE)
        self.assertIsNone(self.host.pending())

    def test_successful_new_image_waits_for_explicit_review_enable(self):
        self.timers["aiql-daily-review"] = {"UnitFileState": "enabled", "ActiveState": "active"}
        daily.migrate(self.metadata, self.host)
        self.assertEqual(self.timers["aiql-daily-review"], {"UnitFileState": "disabled", "ActiveState": "inactive"})

    def test_failed_review_timer_restore_is_paused_by_recovery_hold(self):
        self.timers["aiql-daily-review"] = {"UnitFileState": "enabled", "ActiveState": "active"}
        self.migration_failure = "activate"
        def partial_restore(_state):
            self.timers["aiql-daily-review"] = {"UnitFileState": "enabled", "ActiveState": "active"}
            raise RuntimeError("injected review timer restore failure")
        self.host.restore_review_timer = partial_restore
        with self.assertRaises(RuntimeError):
            daily.migrate(self.metadata, self.host)
        self.assertEqual(self.timers["aiql-daily-review"], {"UnitFileState": "disabled", "ActiveState": "inactive"})
        self.assertTrue(self.host.gate.exists())

    def test_explicit_paused_repair_rejects_active_timers_without_changing_state(self):
        before = self.host.snapshot()
        with self.assertRaisesRegex(switcher.UnsafeState, "already paused"):
            daily.migrate(self.metadata,self.host,paused_repair=True)
        self.assertEqual(self.host.snapshot(),before)
        self.assertIsNone(self.host.pending())
        self.assertFalse(any(command[:2]==("systemctl","disable") or command[:2]==("/usr/local/bin/aiql-host","release") for command in self.calls))

    def test_explicit_paused_repair_uses_the_original_flat_probe_and_atomic_release(self):
        for state in self.timers.values(): state.update(UnitFileState="disabled",ActiveState="inactive")
        result = daily.migrate(self.metadata,self.host,paused_repair=True,night_input_date="2026-09-24")
        self.assertFalse(result["paper_was_active"])
        self.assertTrue(daily.matches(self.host,self.metadata,self.host.snapshot()))
        probe=next(i for i,c in enumerate(self.calls) if c[:2]==("/usr/local/bin/aiql-agent-paper","recovery-status"))
        release=next(i for i,c in enumerate(self.calls) if c[:2]==("/usr/local/bin/aiql-host","release"))
        self.assertLess(probe,release)
        activation=next(c for c in self.calls if c[:2]==("/usr/local/bin/aiql-agent-paper","activate-daily"))
        self.assertEqual(activation[-1],"night-input-2026-09-24")
        self.assertTrue(daily.migrate(self.metadata,self.host,paused_repair=True,night_input_date="2026-09-24")["idempotent_replay"])

    def test_paused_validation_keeps_every_trading_timer_off_and_original_review_state(self):
        for state in self.timers.values(): state.update(UnitFileState="disabled",ActiveState="inactive")
        self.timers["aiql-daily-review"] = {"UnitFileState":"enabled","ActiveState":"active"}
        result = daily.migrate(self.metadata,self.host,paused_repair=True,keep_paused=True)
        self.assertEqual(result["status"],"portfolio_paper_configured_paused")
        self.assertFalse(result["timers_enabled_active"])
        self.assertTrue(result["safe_paused"])
        self.assertFalse(result["paper_was_active"])
        self.assertTrue(daily.matches(self.host,self.metadata,self.host.snapshot(),keep_paused=True))
        self.assertEqual(self.timers["aiql-daily-review"],{"UnitFileState":"enabled","ActiveState":"active"})
        self.assertIn(("/usr/local/bin/aiql-agent-paper","activate-daily","daily-test","keep-paused"),self.calls)
        self.assertFalse(any(c[:3]==("systemctl","enable","--now") and any(unit+".timer" in c for unit in switcher.PORTFOLIO) for c in self.calls))
        self.assertTrue(daily.migrate(self.metadata,self.host,paused_repair=True,keep_paused=True)["idempotent_replay"])

    def test_paused_validation_cannot_change_an_active_schedule_or_reuse_normal_pending(self):
        before=self.host.snapshot()
        with self.assertRaises(switcher.UnsafeState):
            daily.migrate(self.metadata,self.host,paused_repair=True,keep_paused=True)
        self.assertEqual(self.host.snapshot(),before)
        for state in self.timers.values(): state.update(UnitFileState="disabled",ActiveState="inactive")
        self.migration_failure,self.crash="release",True
        with self.assertRaises(KeyboardInterrupt): daily.migrate(self.metadata,self.host,paused_repair=True)
        with self.assertRaisesRegex(switcher.UnsafeState,"another Paper operation"):
            daily.migrate(self.metadata,self.host,paused_repair=True,keep_paused=True)

    def test_paused_validation_restores_original_after_failure_and_resumes_interruption(self):
        for failure,crash in (("release",False),("activate",False),("release",True),("all_timers",True)):
            with self.subTest(failure=failure,crash=crash):
                self.setUp()
                for state in self.timers.values(): state.update(UnitFileState="disabled",ActiveState="inactive")
                before=self.host.snapshot()
                self.migration_failure,self.crash=failure,crash
                with self.assertRaises(KeyboardInterrupt if crash else RuntimeError):
                    daily.migrate(self.metadata,self.host,paused_repair=True,keep_paused=True)
                if crash:
                    daily.migrate(self.metadata,self.host,paused_repair=True,keep_paused=True)
                    self.assertTrue(daily.matches(self.host,self.metadata,self.host.snapshot(),keep_paused=True))
                else: self.assertEqual(self.host.snapshot(),before)
                self.assertIsNone(self.host.pending())

    def test_paused_validation_rechecks_partial_context_before_replaying_success(self):
        for state in self.timers.values(): state.update(UnitFileState="disabled",ActiveState="inactive")
        self.migration_failure,self.crash="activate",True
        with self.assertRaises(KeyboardInterrupt):
            daily.migrate(self.metadata,self.host,paused_repair=True,keep_paused=True)
        before=len(self.calls)
        result=daily.migrate(self.metadata,self.host,paused_repair=True,keep_paused=True)
        self.assertTrue(result["idempotent_replay"])
        calls=self.calls[before:]
        self.assertTrue(any(c[:2]==("/usr/local/bin/aiql-agent-paper","recovery-status") for c in calls))
        self.assertTrue(any("paper-portfolio" in c and "reconcile" in c for c in calls))
        self.assertTrue(any("rehearse-control" in c for c in calls))
        self.migration_failure,self.crash="terminal_reconcile",False
        with self.assertRaises(RuntimeError):
            daily.migrate(self.metadata,self.host,paused_repair=True,keep_paused=True)
        self.assertTrue(self.host.gate.exists())
        self.assertFalse(any(state["ActiveState"]=="active" for name,state in self.timers.items() if name != "aiql-daily-review"))

    def test_paused_replay_cannot_claim_success_while_a_service_is_still_running(self):
        for state in self.timers.values(): state.update(UnitFileState="disabled",ActiveState="inactive")
        daily.migrate(self.metadata,self.host,paused_repair=True,keep_paused=True)
        with patch.object(self.host,"idle",side_effect=switcher.UnsafeState("Paper service is still running")):
            with self.assertRaisesRegex(switcher.UnsafeState,"still running"):
                daily.migrate(self.metadata,self.host,paused_repair=True,keep_paused=True)
        self.assertTrue(self.host.gate.exists())

    def test_required_night_input_failure_cannot_enable_timers(self):
        for state in self.timers.values(): state.update(UnitFileState="disabled",ActiveState="inactive")
        original=self.host.call
        def fail_rehearsal(*command,input=None):
            if command[:2]==("/usr/local/bin/aiql-agent-paper","activate-daily") and len(command)==4:
                self.calls.append(command)
                raise RuntimeError("night input rehearsal failed")
            return original(*command,input=input)
        self.host.call=fail_rehearsal
        with self.assertRaisesRegex(RuntimeError,"night input rehearsal failed"):
            daily.migrate(self.metadata,self.host,paused_repair=True,night_input_date="2026-09-24")
        self.assertTrue(all(state=={"UnitFileState":"disabled","ActiveState":"inactive"} for state in self.timers.values()))
        self.assertIsNone(self.host.pending())

    def test_night_repair_cannot_reuse_a_plain_repair_pending_target(self):
        for state in self.timers.values(): state.update(UnitFileState="disabled",ActiveState="inactive")
        self.migration_failure,self.crash="release",True
        with self.assertRaises(KeyboardInterrupt):
            daily.migrate(self.metadata,self.host,paused_repair=True)
        self.assertIsNotNone(self.host.pending())
        with self.assertRaisesRegex(switcher.UnsafeState,"another Paper operation"):
            daily.migrate(self.metadata,self.host,paused_repair=True,night_input_date="2026-09-24")

    def test_paused_repair_never_bypasses_unknown_broker_or_live_isolation(self):
        for state in self.timers.values(): state.update(UnitFileState="disabled",ActiveState="inactive")
        self.live["State"]["Status"]="running"
        with self.assertRaises(switcher.UnsafeState): daily.migrate(self.metadata,self.host,paused_repair=True)
        self.live["State"]["Status"]="exited"
        self.flat=False
        with self.assertRaises(switcher.UnsafeState): daily.migrate(self.metadata,self.host,paused_repair=True)
        self.assertTrue(self.host.gate.exists())
        self.assertFalse(any(c[:2]==("/usr/local/bin/aiql-host","release") for c in self.calls))

    def test_paused_repair_rejects_a_running_service_before_recording_a_migration(self):
        for state in self.timers.values(): state.update(UnitFileState="disabled",ActiveState="inactive")
        original=self.host.unit
        def unit(name,*properties):
            if name=="aiql-portfolio-paper-tick.service": return {"ActiveState":"active"}
            return original(name,*properties)
        self.host.unit=unit
        with self.assertRaisesRegex(switcher.UnsafeState,"still running"):
            daily.migrate(self.metadata,self.host,paused_repair=True)
        self.assertIsNone(self.host.pending())

    def test_paused_repair_cannot_restore_an_active_normal_migration_baseline(self):
        self.migration_failure, self.crash = "release", True
        with self.assertRaises(KeyboardInterrupt): daily.migrate(self.metadata,self.host)
        self.calls.clear()
        with self.assertRaisesRegex(switcher.UnsafeState,"already paused"):
            daily.migrate(self.metadata,self.host,paused_repair=True)
        self.assertIsNotNone(self.host.pending())
        self.assertTrue(self.host.gate.exists())
        self.assertFalse(any(s["ActiveState"]=="active" for s in self.timers.values()))
        self.assertFalse(any(c[:2]==("systemctl","enable") or c[:2]==("/usr/local/bin/aiql-host","release") for c in self.calls))

    def test_interrupted_paused_repair_restores_only_its_paused_baseline(self):
        for state in self.timers.values(): state.update(UnitFileState="disabled",ActiveState="inactive")
        self.migration_failure, self.crash = "activate", True
        with self.assertRaises(KeyboardInterrupt): daily.migrate(self.metadata,self.host,paused_repair=True)
        self.assertFalse(daily.migrate(self.metadata,self.host,paused_repair=True)["idempotent_replay"])
        self.assertTrue(daily.matches(self.host,self.metadata,self.host.snapshot()))
        self.assertIsNone(self.host.pending())

    def test_interrupted_paused_repair_checks_live_before_any_image_recovery(self):
        for state in self.timers.values(): state.update(UnitFileState="disabled",ActiveState="inactive")
        self.migration_failure, self.crash = "release", True
        with self.assertRaises(KeyboardInterrupt): daily.migrate(self.metadata,self.host,paused_repair=True)
        self.live["State"]["Status"]="running"
        self.calls.clear()
        with self.assertRaisesRegex(switcher.UnsafeState,"Live isolation"):
            daily.migrate(self.metadata,self.host,paused_repair=True)
        self.assertTrue(self.host.gate.exists())
        self.assertIsNotNone(self.host.pending())
        self.assertFalse(any(c[:2]==("/usr/local/bin/aiql-host","release") or c[:2]==("systemctl","enable") for c in self.calls))

    def test_invalid_selector_is_rejected_before_paper_pause(self):
        before = self.host.snapshot()
        self.metadata["selector"]["sha256"] = "f" * 64
        with self.assertRaisesRegex(ValueError, "selector differs"):
            daily.migrate(self.metadata, self.host)
        self.assertEqual(self.host.snapshot(), before)
        self.assertFalse(any(command[:2] == ("systemctl", "disable") for command in self.calls))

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

    def test_pending_migration_rejects_early_review_timer_enable(self):
        self.migration_failure, self.crash = "all_timers", True
        with self.assertRaises(KeyboardInterrupt):
            daily.migrate(self.metadata, self.host)
        self.timers["aiql-daily-review"] = {"UnitFileState": "enabled", "ActiveState": "active"}
        with self.assertRaisesRegex(switcher.UnsafeState, "review timer was enabled"):
            daily.migrate(self.metadata, self.host)
        self.assertEqual(self.timers["aiql-daily-review"], {"UnitFileState": "disabled", "ActiveState": "inactive"})
        self.assertTrue(self.host.gate.exists())
        self.assertIsNotNone(self.host.pending())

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
