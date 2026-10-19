"""The retained paper_configuration data/materialization contract."""
import base64
import copy
from datetime import date, datetime, timezone
from pathlib import Path
import tempfile
import unittest

from tools.ops.lib.paper_trial_candidate import prepare
from tests.cloud.paper_configuration_fixture import (
    ROOT, IMAGE, configuration_request, configuration, encoded,
)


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
