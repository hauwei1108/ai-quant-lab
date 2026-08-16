from __future__ import annotations

import hashlib
import importlib.util
import pathlib
import tempfile
import unittest
import zipfile


ROOT = pathlib.Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "deploy/aws/build_infrastructure_change_broker.py"


def load_builder():
    spec = importlib.util.spec_from_file_location("build_infrastructure_change_broker", MODULE_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError("broker package builder cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class InfrastructureChangeBrokerPackageTest(unittest.TestCase):
    def test_package_is_deterministic_and_contains_only_fixed_runtime_sources(self) -> None:
        builder = load_builder()
        with tempfile.TemporaryDirectory() as directory:
            first = pathlib.Path(directory) / "first.zip"
            second = pathlib.Path(directory) / "second.zip"
            builder.build(first)
            builder.build(second)
            self.assertEqual(hashlib.sha256(first.read_bytes()).digest(), hashlib.sha256(second.read_bytes()).digest())
            with zipfile.ZipFile(first) as archive:
                self.assertEqual(sorted(archive.namelist()), sorted(builder.SOURCE_NAMES))
                for item in archive.infolist():
                    self.assertEqual(item.date_time, (2020, 1, 1, 0, 0, 0))
                    self.assertNotIn("__pycache__", item.filename)


if __name__ == "__main__":
    unittest.main()
