"""Switch through the public seam with isolated process/state adapters."""
import base64
import copy
from datetime import date, datetime, timezone
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools.ops.lib import paper_configuration as configuration
from tools.ops.lib.paper_trial_candidate import prepare, encoded

ROOT = Path(__file__).resolve().parents[2]
sys.modules["paper_configuration"] = configuration
spec = importlib.util.spec_from_file_location("paper_switch", ROOT / "deploy/host/paper_switch.py")
switcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(switcher)

REQUEST = {"strategy_id": "sector", "strategy_version": "0.1.1", "trial_date": "2026-09-11"}
IMAGE = "111111111111.dkr.ecr.ap-east-2.amazonaws.com/runtime@sha256:" + "a" * 64


class IsolatedHost:
    """No AWS, network, Broker or account capability; failures occur after mutation."""
    validate_request = switcher.Host.validate_request
    result = staticmethod(switcher.Host.result)

    def __init__(self, failure=None, crash=False):
        self.state = {"image": IMAGE, "configuration": "A", "contexts": "A", "timers": [True] * 4 + [False] * 4}
        self.original = copy.deepcopy(self.state)
        self.target = {"candidate": "B", "request_sha256": "b" * 64, "context": {"eligible_strategy_id": "sector", "eligible_strategy_version": "0.1.1", "trial_date": "2026-09-11", "exact_image_digest": IMAGE}}
        self.failure = failure
        self.crash = crash
        self.calls = []
        self.saved = None
        self.records = []

    def step(self, name):
        self.calls.append(name)
        if self.failure == name:
            self.failure = None
            if self.crash:
                raise KeyboardInterrupt("injected process interruption")
            if name == "verify_flat":
                raise switcher.UnsafeState("Broker state unknown")
            raise RuntimeError("injected " + name)

    def resolve(self, request):
        self.step("resolve")
        return self.target

    def snapshot(self):
        self.step("snapshot")
        return copy.deepcopy(self.state)

    def matches(self, state, target):
        return state == {"image": IMAGE, "configuration": "B", "contexts": "B", "timers": [False] * 4 + [True] * 4}

    def precheck(self, target, before):
        self.step("precheck")

    def require_window(self, day):
        self.step("window")

    def pending(self):
        return self.saved

    def save_pending(self, before):
        self.saved = copy.deepcopy(before)

    def clear_pending(self):
        self.saved = None

    def pause(self):
        self.state["timers"] = [False] * 8
        self.step("pause")

    def verify_flat(self):
        self.step("verify_flat")

    def install(self, target):
        self.state["configuration"] = "B"
        self.step("install")

    def admit(self, target):
        self.step("admit")

    def activate(self, target):
        self.state["contexts"] = "B"
        self.state["timers"][4] = True
        self.step("activate")
        self.state["timers"] = [False] * 4 + [True] * 4

    def restore(self, before):
        self.pause()
        self.verify_flat()
        self.step("restore")
        self.state = copy.deepcopy(before)

    def hold_for_recovery(self):
        self.state["timers"] = [False] * 8
        self.step("recovery")

    def record(self, result):
        self.step("record")
        self.records.append(result)


class SwitchTransactionTests(unittest.TestCase):
    def test_same_image_switch_and_retry_have_one_apply_and_one_record(self):
        host = IsolatedHost()
        first = switcher.switch(REQUEST, host)
        state = copy.deepcopy(host.state)
        second = switcher.switch(REQUEST, host)
        self.assertEqual(host.state, state)
        self.assertEqual(host.state["image"], host.original["image"])
        self.assertEqual(host.calls.count("install"), 1)
        self.assertEqual(host.calls.count("activate"), 1)
        self.assertEqual(len(host.records), 1)
        self.assertTrue(first["configured"])
        self.assertTrue(second["idempotent_replay"])
        self.assertEqual(second["runtime_started"], "not_observed")
        self.assertEqual(second["full_cycle_completed"], "not_observed")
        self.assertIsNone(host.pending())

    def test_every_non_safety_failure_restores_all_original_state(self):
        for phase in ("pause", "install", "admit", "activate", "record"):
            with self.subTest(phase=phase):
                host = IsolatedHost(failure=phase)
                with self.assertRaises(switcher.SwitchFailed) as caught:
                    switcher.switch(REQUEST, host)
                self.assertEqual(caught.exception.result["status"], "switch_failed_original_restored")
                self.assertEqual(host.state, host.original)
                self.assertIsNone(host.pending())

    def test_missing_candidate_and_capability_leave_original_untouched(self):
        for phase in ("resolve", "precheck"):
            host = IsolatedHost(failure=phase)
            with self.assertRaises(RuntimeError):
                switcher.switch(REQUEST, host)
            self.assertNotIn("pause", host.calls)
            self.assertEqual(host.state, host.original)
            self.assertIsNone(host.pending())

    def test_unknown_broker_state_never_reenables_risk_and_keeps_exit_context(self):
        host = IsolatedHost(failure="verify_flat")
        with self.assertRaises(switcher.SwitchFailed) as caught:
            switcher.switch(REQUEST, host)
        self.assertEqual(caught.exception.result["status"], "recovery_required")
        self.assertEqual(host.state["contexts"], "A")
        self.assertFalse(any(host.state["timers"]))
        self.assertNotIn("restore", host.calls)
        self.assertIsNotNone(host.pending())

    def test_interruption_recovers_before_retrying_the_requested_switch(self):
        host = IsolatedHost(failure="install", crash=True)
        with self.assertRaises(KeyboardInterrupt):
            switcher.switch(REQUEST, host)
        self.assertIsNotNone(host.pending())
        result = switcher.switch(REQUEST, host)
        self.assertTrue(result["configured"])
        self.assertLess(host.calls.index("restore"), len(host.calls) - 1 - host.calls[::-1].index("resolve"))
        self.assertIsNone(host.pending())

    def test_restore_failure_is_never_reported_as_original_restored(self):
        host = IsolatedHost(failure="activate")
        with patch.object(host, "restore", side_effect=RuntimeError("restore failed")):
            with self.assertRaises(switcher.SwitchFailed) as caught:
                switcher.switch(REQUEST, host)
        self.assertFalse(caught.exception.result["original_restored"])
        self.assertFalse(any(host.state["timers"]))
        self.assertIsNotNone(host.pending())

    def test_response_loss_after_activation_does_not_undo_or_repeat_the_switch(self):
        host = IsolatedHost(failure="record", crash=True)
        with self.assertRaises(KeyboardInterrupt):
            switcher.switch(REQUEST, host)
        self.assertIsNotNone(host.pending())
        result = switcher.switch(REQUEST, host)
        self.assertTrue(result["idempotent_replay"])
        self.assertEqual(host.calls.count("install"), 1)
        self.assertEqual(host.calls.count("activate"), 1)
        self.assertNotIn("restore", host.calls)
        self.assertEqual(len(host.records), 1)


def configuration_request():
    def ref(path, raw):
        return {"path": path, "sha256": configuration.checksum(raw)}
    signal_path = "workspace/research/cycles/fixture/signal.yaml"
    contract_path = "workspace/research/cycles/fixture/contract.yaml"
    signal, contract = b"protective_stop_points: 380\n", b"status: frozen\n"
    assessment = {"strategy_id": "sector", "version": "0.1.1", "paper_signal_config_reference": ref(signal_path, signal), "data_contract_reference": ref(contract_path, contract)}
    admission = encoded({"assessment": assessment})
    contents = {"strategies/library/sector/0.1.1.yaml": b"strategy_id: sector\nversion: 0.1.1\n", "strategies/state/sector/0.1.1.json": encoded({"strategy_id": "sector", "version": "0.1.1"}), "workspace/validation/provisional-paper/sector-0.1.1.json": admission, signal_path: signal, contract_path: contract}
    return {"runtime_context": {"eligible_strategy_id": "sector", "eligible_strategy_version": "0.1.1", "qualification_reference": ref("workspace/validation/provisional-paper/sector-0.1.1.json", admission), "paper_signal_config_reference": ref(signal_path, signal)}, "strategy_assets": [{**ref(path, raw), "content_base64": base64.b64encode(raw).decode()} for path, raw in contents.items()]}


class ConfigurationTests(unittest.TestCase):
    def test_five_files_materialize_once_and_the_same_bytes_drive_all_mounts(self):
        request = configuration_request()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "request.json").write_bytes(encoded(request))
            first = configuration.mounts(root, complete=True, materialize=True)
            second = configuration.mounts(root, complete=True)
            self.assertEqual(first, second)
            self.assertEqual(len(first), 5)
            self.assertEqual(len(list((root / "assets").iterdir())), 5)
            for source, target in first:
                self.assertEqual(configuration.checksum(source.read_bytes()) + ".data", source.name)
                self.assertTrue(target.startswith("/opt/aiql/"))

    def test_changed_bytes_missing_data_code_overlay_and_duplicate_are_rejected(self):
        original = configuration_request()
        changed = copy.deepcopy(original)
        changed["strategy_assets"][0]["content_base64"] = base64.b64encode(b"changed").decode()
        missing = copy.deepcopy(original)
        missing["strategy_assets"] = missing["strategy_assets"][:3]
        code = copy.deepcopy(original)
        code["strategy_assets"][0]["path"] = "tools/ops/bin/ops.py"
        duplicate = copy.deepcopy(original)
        duplicate["strategy_assets"][-1] = duplicate["strategy_assets"][0]
        for request in (changed, missing, code, duplicate):
            with self.subTest(request=request), self.assertRaises(ValueError):
                configuration.files(request, complete=True)

    def test_research_reference_cannot_escape_into_code_or_policy(self):
        for path in ("workspace/research/cycles/../../rules/security.yaml", "rules/security.yaml", "workspace/research//cycles/x.yaml", "workspace/automation/contexts/x.yaml"):
            with self.assertRaises(ValueError):
                configuration.data_path(path)

    def test_prepare_fails_early_for_unfrozen_existing_version(self):
        # This historical version has no explicit market roots. Never pretend a
        # new entry can make it compatible by guessing or changing its contract.
        with self.assertRaises(ValueError):
            prepare(ROOT, "tmf-sector-relative-sideway-reversal-provisional@0.1.0", date(2026, 9, 11), IMAGE, "builder", "independent", datetime.now(timezone.utc))


if __name__ == "__main__":
    unittest.main()
