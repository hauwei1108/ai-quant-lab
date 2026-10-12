"""Exercise paired recovery with real immutable files and a read-only SQLite ledger."""
import base64
import contextlib
import hashlib
import importlib.util
import json
from pathlib import Path
import sqlite3
import types
import unittest
from unittest.mock import patch

from tests.cloud import test_portfolio_recovery as recovery_fixture
from tests.cloud.test_portfolio_recovery import NOW, IMAGE, ROOT

spec = importlib.util.spec_from_file_location("portfolio_repair", ROOT / "deploy/host/portfolio_repair.py")
repair = importlib.util.module_from_spec(spec)
spec.loader.exec_module(repair)
NEW_IMAGE = IMAGE[:-64] + "c"*64


class PairedRepairTests(unittest.TestCase):
    def setUp(self):
        self.base = recovery_fixture.PortfolioRecoveryTests("runTest")
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)
        self.c = self.base.controller
        self.c.runner = self.run_command
        self.calls = []
        self.image = IMAGE
        self.review_enabled = True
        self.fail_at = None
        self.safety_failure = False
        self.foreign_context_during_release = False
        self.close_calls = 0
        self.open_calls = 0
        self.target = "paired-repair"
        self.day_id = "agent-paper-20261001-day-entry"
        self.base.positions = 1
        self.base.pending = True
        self.c.gate.parent.mkdir(parents=True)
        self.c.gate.write_text("original-safety-gate")
        self.before_gate = repair.gate_stamp(self.c)
        self.directory = self.c.root / "daily-candidates" / self.target
        self.artifacts = []
        context = json.loads(self.c.context.read_bytes())
        roster = {"strategies": [{"id": "fixed", "loss": 4000}]}
        old_roster = self.publish("rosters/fixture-release.json", roster, False)
        new_roster = self.publish("rosters/paired-repair.json", roster, True)
        context["roster_reference"] = old_roster
        self.c.context.write_bytes(repair.encoded(context))
        old_strategy = self.publish("contexts/fixture-strategy.json", {"strategy_id": "fixed", "strategy_version": "1", "maximum_contracts": 1, "operational_release_id": "fixture-release"}, False)
        new_strategy = self.publish("contexts/repair-strategy.json", {"strategy_id": "fixed", "strategy_version": "1", "maximum_contracts": 1, "operational_release_id": self.target}, True)
        program = {"task_id": "fixture-portfolio", "operational_release_id": "fixture-release", "exact_image_digest": IMAGE,
                   "strategy_contexts": [old_strategy], "expires_at": context["expires_at"]}
        self.base.program.write_bytes(repair.encoded(program))
        target_program = dict(program, operational_release_id=self.target, exact_image_digest=NEW_IMAGE, strategy_contexts=[new_strategy])
        program_ref = self.publish("contexts/paired-repair-portfolio-program.json", target_program, True)
        target_context = dict(context, operational_release_id=self.target, exact_image_digest=NEW_IMAGE, roster_reference=new_roster)
        context_ref = self.publish("contexts/paired-repair.json", target_context, True)
        authority = {"maximum_total_contracts": 1, "live_effect": "none"}
        self.publish("experimental-paper-entries/fixture-release.json", {"authority": authority}, False)
        entry = {"authority": authority}
        entry_ref = self.publish("experimental-paper-entries/paired-repair.json", entry, True)
        manifest_ref = self.publish("releases/paired-repair.yaml", {"fixture": "manifest"}, True)
        selector = self.c.root / "paper-selector/current.json"
        selector.parent.mkdir()
        selector.write_bytes(b'{"version":"2.0.0"}')
        self.metadata = {"portfolio_candidate_schema_version": 2, "release_id": self.target, "image_digest": NEW_IMAGE,
                         "context_reference": context_ref, "portfolio_program": target_program, "portfolio_program_reference": program_ref,
                         "entry_path": entry_ref["path"], "manifest_path": manifest_ref["path"],
                         "artifacts": self.artifacts, "selector": {"sha256": hashlib.sha256(selector.read_bytes()).hexdigest()}}
        self.save_metadata()
        authorization = self.c.paper / "workspace/execution/authorizations" / (self.day_id + ".json")
        authorization.parent.mkdir(parents=True)
        authorization.write_bytes(b'{"fixture":"immutable authorization"}')
        self.current_ledger = {"revision": 1, "state": {"positions": None}, "pending_order_intent": {
            "client_order_id": self.day_id, "position_effect": "Open", "lane": "day", "cycle_id": "agent-paper-20261001", "task_id": "portfolio-fixed",
            "opening": {"PositionID": "day-position", "Lane": "day", "StrategyID": "fixed", "StrategyVersion": "1", "ContractID": "TMF202610", "Side": "short", "Contracts": 1, "PlannedLossTWD": 4000},
            "rule_sha256": "d"*64, "stop_price_points": 49458, "costs_twd": 80,
            "authorization_sha256": hashlib.sha256(authorization.read_bytes()).hexdigest()}}
        self.db = self.c.paper / "runtime/runtime.sqlite3"
        with contextlib.closing(sqlite3.connect(self.db)) as database:
            database.execute("CREATE TABLE runtime_events (event_sequence INTEGER PRIMARY KEY, event_type TEXT, schedule_id TEXT, payload_json TEXT)")
            database.commit()
        self.append_ledger()
        self.before_context = self.c.context.read_bytes()
        self.before_broker_context = self.c.broker_context.read_bytes()
        self.body = {"portfolio_recovery_schema_version": 1, "mode": "repair", "release_id": "fixture-release",
                     "context_sha256": hashlib.sha256(self.before_context).hexdigest(), "program_sha256": hashlib.sha256(self.base.program.read_bytes()).hexdigest(),
                     "image_digest": IMAGE, "target_release_id": self.target, "target_image_digest": NEW_IMAGE, "client_order_id": self.day_id,
                     "issued_at": (NOW-repair.dt.timedelta(seconds=10)).isoformat(), "expires_at": (NOW+repair.dt.timedelta(minutes=8)).isoformat()}

    def publish(self, relative, value, candidate):
        raw = repair.encoded(value)
        reference = {"path": "workspace/automation/runtime-control/" + relative, "sha256": hashlib.sha256(raw).hexdigest()}
        path = self.directory / "runtime-control" / relative if candidate else self.c.paper / reference["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        if candidate:
            self.artifacts.append(reference)
        return reference

    def save_metadata(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        (self.directory / "prepared.json").write_bytes(repair.encoded(self.metadata))

    def append_ledger(self):
        with contextlib.closing(sqlite3.connect(self.db)) as database:
            database.execute("INSERT INTO runtime_events(event_type,schedule_id,payload_json) VALUES ('paper.portfolio_ledger','tmf-paper-portfolio',?)",
                             (json.dumps({"portfolio_ledger_schema_version": 1, "ledger": self.current_ledger}),))
            database.commit()

    def request(self, **changes):
        return base64.urlsafe_b64encode(json.dumps(self.body | changes).encode()).decode().rstrip("=")

    def run_command(self, command, **kwargs):
        self.calls.append(command)
        text = " ".join(command)
        if self.fail_at and self.fail_at in text:
            self.fail_at = None
            return types.SimpleNamespace(returncode=1, stdout="", stderr="PRIVATE_SECRET")
        if command[:2] == ["/usr/local/bin/aiql-host", "release"]:
            self.image = command[2]
            (self.c.root / "deployments/paper.current").write_text(self.image)
            # The real paused installer disables the old schedule and removes
            # its active Context. The transaction must install the new pair.
            self.c.context.unlink(missing_ok=True)
            if self.foreign_context_during_release:
                self.c.context.write_bytes(b'{"foreign":"context"}')
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        if command[:2] == ["systemctl", "show"] and len(command) == 4 and command[2] in {repair.REVIEW, "aiql-daily-review.service"}:
            unit = command[2]
            active = unit == repair.REVIEW and self.review_enabled
            return types.SimpleNamespace(returncode=0, stdout=f"Id={unit}\nLoadState=loaded\nUnitFileState={'enabled' if active else 'disabled'}\nActiveState={'active' if active else 'inactive'}\nJob=0\nInvocationID=review", stderr="")
        if command[:2] in (["systemctl", "disable"], ["systemctl", "enable"]) and command[-1] == repair.REVIEW:
            self.review_enabled = command[1] == "enable"
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        if "inspect" in command:
            return types.SimpleNamespace(returncode=0, stdout="created" if command[-1] == "aiql-live" else "running|healthy|"+self.image, stderr="")
        if "readlink" in command:
            return types.SimpleNamespace(returncode=0, stdout="/opt/aiql/host-broker/releases/"+self.image.rsplit(":", 1)[1], stderr="")
        if "paper-portfolio status" in text:
            context = json.loads(self.c.context.read_bytes())
            release = context["operational_release_id"]
            program = self.c.paper / ("workspace/automation/runtime-control/contexts/"+release+"-portfolio-program.json")
            result = {"status": "observed", "release_id": release, "program_sha256": hashlib.sha256(program.read_bytes()).hexdigest(),
                      "revision": self.current_ledger["revision"], "pending_order": self.base.pending, "day_lane_flat": not self.base.day_held,
                      "multi_day_held": False, "simulation": True, "live_effect": "none"}
        elif "execution-reconcile" in command:
            result = {"schema_version": "1", "tool": "broker", "command": "execution-reconcile", "status": "ok", "data": {"mode": "simulation", "client_order_id": self.day_id, "matched": True,
                      "state": "filled", "external_state_verified": True, "production_accessed": False}}
        elif "/opt/aiql/tools/ops/bin/ops.py" in command or "rehearse-control" in command:
            if "rehearse-control" in command:
                self.assertEqual(command[command.index("--task-context")+1], "/var/lib/aiql/agent-paper-control-context.pending.json")
            if "activate-experimental-paper" in command:
                self.assertEqual(command[command.index("--task-context")+1], "/var/lib/aiql/agent-paper-control-context.pending.json")
            result = {"status": "ok"}
        elif "paper-day activate" in text:
            requested = command[command.index("--task-context")+1]
            self.assertEqual(requested, "/var/lib/aiql/agent-paper-control-context.pending.json")
            path = self.c.paper / "runtime" / Path(requested).name
            self.c.context.write_bytes(path.read_bytes())
            result = {"status": "active"}
        elif "paper-portfolio close-day" in text:
            self.close_calls += 1
            if self.safety_failure:
                self.safety_failure = False
                return types.SimpleNamespace(returncode=1, stdout="", stderr="PRIVATE_SECRET")
            self.base.positions, self.base.pending, self.base.day_held = 0, False, False
            self.current_ledger = {"revision": self.current_ledger["revision"]+1, "state": {"positions": []}}
            self.append_ledger()
            result = {"status": "day_lane_flat", "pending_order": False, "day_lane_flat": True, "multi_day_held": False, "simulation": True, "live_effect": "none"}
        else:
            return self.base.run_command(command, **kwargs)
        return types.SimpleNamespace(returncode=0, stdout=json.dumps(result), stderr="")

    def execute(self, **changes):
        return repair.repair(self.c, self.request(**changes), self.base.module.RecoveryError)

    def test_paired_repair_confirms_and_flattens_without_enabling_trading_or_clearing_gate(self):
        self.assertFalse({"runtime_context", "entry", "manifest"} & set(self.metadata))
        result = self.execute()
        self.assertEqual(result["status"], "portfolio_repaired_paused")
        self.assertEqual(self.image, NEW_IMAGE)
        self.assertEqual(result["current_total_contracts"], 0)
        self.assertEqual(repair.gate_stamp(self.c), self.before_gate)
        self.assertEqual(self.c.broker_context.read_bytes(), self.before_broker_context)
        self.assertTrue(self.review_enabled)
        self.assertEqual(self.close_calls, 1)
        self.assertFalse((self.c.host / "portfolio-repair.pending.json").exists())
        self.assertFalse((self.c.paper / "runtime/agent-paper-control-context.pending.json").exists())
        for call in self.calls:
            self.assertFalse("open-daily" in call or "execution-submit" in call or "recover" in call)
            if call[:2] == ["systemctl", "enable"]:
                self.assertEqual(call[-1], repair.REVIEW)

    def test_request_and_scope_rejection_precede_release(self):
        for changes in ({"client_order_id": "agent-paper-20260930-day-entry"}, {"expires_at": NOW.isoformat()},
                        {"context_sha256": "f"*64}, {"target_release_id": "../outside"}):
            with self.subTest(changes=changes), self.assertRaises(self.base.module.RecoveryError):
                self.execute(**changes)
        self.assertFalse(any(call[0] == "/usr/local/bin/aiql-host" for call in self.calls))
        self.assertEqual(self.c.context.read_bytes(), self.before_context)

    def test_failed_admission_restores_old_pair_but_never_resumes(self):
        self.fail_at = "rehearse-control"
        with self.assertRaises(self.base.module.RecoveryError):
            self.execute()
        self.assertEqual(self.image, IMAGE)
        self.assertEqual(self.c.context.read_bytes(), self.before_context)
        self.assertTrue(self.review_enabled)
        self.assertEqual(repair.gate_stamp(self.c), self.before_gate)
        self.assertEqual(self.close_calls, 0)

    def test_failed_safety_keeps_new_pair_and_retry_never_releases_or_enters_again(self):
        self.safety_failure = True
        with self.assertRaises(self.base.module.RecoveryError):
            self.execute()
        self.assertEqual(self.image, NEW_IMAGE)
        self.assertEqual(json.loads(self.c.context.read_bytes())["operational_release_id"], self.target)
        self.assertTrue((self.c.host / "portfolio-repair.pending.json").exists())
        releases = sum(call[0] == "/usr/local/bin/aiql-host" for call in self.calls)
        result = self.execute()
        self.assertEqual(result["status"], "portfolio_repaired_paused")
        self.assertEqual(sum(call[0] == "/usr/local/bin/aiql-host" for call in self.calls), releases)

    def test_gate_change_and_candidate_change_block_retry_before_safety(self):
        self.safety_failure = True
        with self.assertRaises(self.base.module.RecoveryError):
            self.execute()
        self.c.gate.write_text("new safety decision")
        with self.assertRaisesRegex(self.base.module.RecoveryError, "pending_binding_changed"):
            self.execute()
        self.assertEqual(self.close_calls, 1)

    def test_program_risk_scope_change_is_rejected(self):
        reference = next(ref for ref in self.artifacts if ref["path"] == self.metadata["entry_path"])
        path = self.directory / "runtime-control" / reference["path"].removeprefix("workspace/automation/runtime-control/")
        entry = json.loads(path.read_bytes())
        entry["authority"]["maximum_total_contracts"] = 2
        raw = repair.encoded(entry)
        path.write_bytes(raw)
        reference["sha256"] = hashlib.sha256(raw).hexdigest()
        self.save_metadata()
        with self.assertRaisesRegex(self.base.module.RecoveryError, "authority_changed"):
            self.execute()
        self.assertEqual(self.image, IMAGE)

    def interrupt_safety(self):
        self.safety_failure = True
        with self.assertRaises(self.base.module.RecoveryError):
            self.execute()
        return json.loads((self.c.host / "portfolio-repair.pending.json").read_bytes())["entry_identity"]

    def test_foreign_pending_and_foreign_held_are_rejected_on_retry(self):
        identity = self.interrupt_safety()
        self.current_ledger["pending_order_intent"]["client_order_id"] = "agent-paper-20261001-unrelated-entry"
        self.append_ledger()
        with self.assertRaisesRegex(self.base.module.RecoveryError, "order_scope_changed"):
            self.execute()
        held = {key: value for key, value in identity.items() if key != "pending_sha256"}
        held["entry_order_id"] = "agent-paper-20261001-unrelated-entry"
        self.current_ledger = {"revision": 2, "state": {"positions": [held]}}
        self.base.pending, self.base.day_held = False, True
        self.append_ledger()
        with self.assertRaisesRegex(self.base.module.RecoveryError, "order_scope_changed"):
            self.execute()
        self.assertEqual(self.close_calls, 1)

    def test_exact_held_pending_close_and_flat_states_can_finish_without_new_entry(self):
        identity = self.interrupt_safety()
        held = {key: value for key, value in identity.items() if key != "pending_sha256"}
        expected_close = {"client_order_id": self.day_id.removesuffix("-entry")+"-exit", "position_effect": "Close", "lane": "day",
                          "task_id": identity["owner_task_id"], "cycle_id": identity["entry_cycle_id"]}
        for pending in (None, expected_close):
            state = {"state": {"positions": [held]}, "pending_order_intent": pending}
            repair.order_scope(state, identity)
        foreign = dict(expected_close, client_order_id="foreign-close")
        with self.assertRaisesRegex(repair.RepairError, "scope_changed"):
            repair.order_scope({"state": {"positions": [held]}, "pending_order_intent": foreign}, identity)
        self.current_ledger = {"revision": 2, "state": {"positions": [held]}, "pending_order_intent": expected_close}
        self.base.day_held = True
        self.append_ledger()
        result = self.execute()
        self.assertEqual(result["status"], "portfolio_repaired_paused")
        repair.order_scope(self.current_ledger, identity)

    def test_unknown_release_terminal_retains_marker_and_never_blindly_rolls_back(self):
        self.fail_at = "/usr/local/bin/aiql-host release"
        with self.assertRaisesRegex(self.base.module.RecoveryError, "release_terminal_unknown"):
            self.execute()
        releases = [call for call in self.calls if call[0] == "/usr/local/bin/aiql-host"]
        self.assertEqual(len(releases), 1)
        with self.assertRaisesRegex(self.base.module.RecoveryError, "release_terminal_unknown"):
            self.execute()
        self.assertEqual(len([call for call in self.calls if call[0] == "/usr/local/bin/aiql-host"]), 1)

    def test_unexpected_active_context_is_not_overwritten_during_pair_switch(self):
        self.foreign_context_during_release = True
        with self.assertRaisesRegex(self.base.module.RecoveryError, "active_context_changed"):
            self.execute()
        self.assertEqual(self.c.context.read_bytes(), b'{"foreign":"context"}')
        self.assertEqual(self.close_calls, 0)
        self.assertTrue((self.c.host / "portfolio-repair.pending.json").exists())
        self.assertEqual(len([call for call in self.calls if call[0] == "/usr/local/bin/aiql-host"]), 1)


if __name__ == "__main__":
    unittest.main()
