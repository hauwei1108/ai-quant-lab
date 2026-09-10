"""The mechanical preparation output is consumed by the real manifest validator."""
from argparse import Namespace
from datetime import date, datetime, timezone
import json
import io
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import yaml

from tools.ops.tests.test_paper_trial_release_semantic import OPS, REPOSITORY_ROOT
from tools.ops.lib.paper_trial_candidate import TRIAL_BINDING_PATHS, encoded, prepare
from tools.ops.lib.paper_configuration import checksum, files


class CandidatePreparationTests(unittest.TestCase):
    def test_response_loss_reuses_the_canonical_switch_event(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = Namespace(db=str(Path(temporary) / "runtime.sqlite3"))
            OPS.command_db_init(args)
            result = {"status": "configured_for_one_trial_day", "configured": True, "strategy_id": "sector", "strategy_version": "0.1.1", "trial_date": "2026-09-11", "image_digest": "example/runtime@sha256:" + "a" * 64, "configuration_sha256": "b" * 64, "runtime_started": "not_observed", "full_cycle_completed": "not_observed", "idempotent_replay": False, "live_effect": "none"}
            with patch.object(OPS.sys, "stdin", io.StringIO(json.dumps(result))):
                first = OPS.command_paper_trial_switch_event(args)
            result["idempotent_replay"] = True
            with patch.object(OPS.sys, "stdin", io.StringIO(json.dumps(result))):
                second = OPS.command_paper_trial_switch_event(args)
            self.assertEqual(first["event_id"], second["event_id"])
            with OPS.connect(Path(args.db)) as connection:
                self.assertEqual(connection.execute("SELECT count(*) FROM runtime_events WHERE event_type='paper.configuration_switch'").fetchone()[0], 1)
            self.assertTrue(OPS.command_db_verify(args)["passed"])

    def test_prepared_configuration_satisfies_the_real_release_contract(self):
        strategy_id = "tmf-sector-relative-sideway-reversal-provisional"
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            definition = f"strategies/library/{strategy_id}/0.1.0.yaml"
            state_path = f"strategies/state/{strategy_id}/0.1.0.json"
            admission_path = f"workspace/validation/provisional-paper/{strategy_id}-0.1.0.json"
            admission = json.loads((REPOSITORY_ROOT / admission_path).read_bytes())
            assessment = admission["assessment"]
            contract_path = assessment["data_contract_reference"]["path"]
            signal_path = assessment["paper_signal_config_reference"]["path"]
            paths = [*TRIAL_BINDING_PATHS.values(), definition, state_path, admission_path, contract_path, signal_path, "workspace/decisions/2026-09-01-provisional-paper-opportunity-activation.md", "workspace/automation/contracts/provisional-paper-roster-1.0.0.yaml"]
            for path in paths:
                destination = root / path
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(REPOSITORY_ROOT / path, destination)
            # Synthetic fixture completion only; no production admission changes.
            contract = yaml.safe_load((root / contract_path).read_bytes())
            contract["market_evidence_roots"] = ["workspace/data/market/finmind/TaiwanFuturesDaily/TMF"]
            (root / contract_path).write_bytes(encoded(contract))
            assessment["data_contract_reference"]["sha256"] = checksum((root / contract_path).read_bytes())
            assessment["paper_signal_config_reference"]["sha256"] = checksum((root / signal_path).read_bytes())
            (root / admission_path).write_bytes(encoded(admission))
            state = json.loads((root / state_path).read_bytes())
            state["provisional_paper_admission"]["sha256"] = checksum(encoded(admission))
            (root / state_path).write_bytes(encoded(state))
            image = "example/runtime@sha256:" + "a" * 64
            request = prepare(root, strategy_id + "@0.1.0", date(2026, 9, 11), image, "builder", "independent", datetime.now(timezone.utc))
            self.assertEqual(len(files(request, complete=True)), 5)
            context_path = next(binding["path"] for binding in request["manifest"]["bindings"] if binding["name"] == "runtime_context")
            for path, value in ((context_path, request["runtime_context"]), (request["manifest_path"], request["manifest"])):
                destination = root / path
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(encoded(value))
            with patch.object(OPS, "ROOT", root):
                manifest, bindings, _ = OPS.validate_release_manifest(root / request["manifest_path"])
                self.assertTrue(OPS.validate_trial_release_files(manifest, bindings)["passed"])
                output = root / "prepared.json"
                result = OPS.command_paper_trial_prepare(Namespace(strategy=strategy_id + "@0.1.0", trial_date="2026-09-11", image_digest=image, builder="builder", qa_owner="independent", output=str(output)))
                self.assertEqual(result["release_id"], request["release_id"])
                self.assertEqual(result["sha256"], checksum(output.read_bytes()))
                self.assertFalse(result["timers_activated"])


if __name__ == "__main__":
    unittest.main()
