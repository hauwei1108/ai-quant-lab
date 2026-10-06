from datetime import date, timedelta
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid

from tools.market.bin import market
from tools.market.lib import fee_projection


class FeeProjectionCompareTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.data_root = Path(self.temporary.name)
        self.patch = patch.object(market, "DATA_ROOT", self.data_root)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.rows = [{
            "date": (date(2025, 1, 1) + timedelta(days=i)).isoformat(),
            "unique_security_count": 100, "median_stock_fee_rate": 1.0,
            "observation_status": "complete", "decision_usable_from": "next_trading_day_only",
        } for i in range(140)]
        self.source = [{"batch_id": "frozen-fixture", "sha256": "a" * 64,
                        "requested_start": "2025-01-01", "requested_end": self.rows[-1]["date"]}]

    def publish(self, rows=None, source=None):
        return market.persist_immutable_snapshot(
            run_id=uuid.uuid4().hex, source="finmind", dataset=fee_projection.DATASET,
            product=fee_projection.PRODUCT, start_date=date(2025, 1, 1),
            end_date=date.fromisoformat(self.rows[-1]["date"]), rows=rows or self.rows, evidence=[],
            manifest_extra={**fee_projection.CONTRACT, "source_batches": source or self.source},
        )

    def compare(self, left, right):
        return market.command_data_compare_projections(SimpleNamespace(
            dataset="securities-lending-fee-crowding", left_sha256=left["sha256"],
            right_sha256=right["sha256"], context=None,
        ))

    def test_one_ulp_difference_can_change_frozen_fee_trigger(self):
        left = self.publish()
        changed = [dict(row) for row in self.rows]
        changed[-1]["median_stock_fee_rate"] = 0.9999999999999999
        right = self.publish(changed)
        before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.data_root.rglob("*") if p.is_file()}
        result, code = self.compare(left, right)
        self.assertEqual(code, 0)
        self.assertEqual(result["data"]["differing_row_count"], 1)
        self.assertEqual(result["data"]["fee_threshold_changed_count"], 1)
        self.assertEqual(result["data"]["fee_threshold_changes"], [{
            "date": self.rows[-1]["date"], "left": True, "right": False,
        }])
        self.assertEqual(before, {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.data_root.rglob("*") if p.is_file()})

    def test_numeric_difference_is_distinct_from_signal_difference(self):
        left = self.publish()
        changed = [dict(row) for row in self.rows]
        changed[-1]["median_stock_fee_rate"] = 1.0000000000000002
        right = self.publish(changed)
        result, _ = self.compare(left, right)
        self.assertFalse(result["data"]["content_identical"])
        self.assertEqual(result["data"]["differing_row_count"], 1)
        self.assertEqual(result["data"]["fee_threshold_changed_count"], 0)
        self.assertFalse(result["data"]["full_entry_signal_compared"])
        self.assertEqual(result["data"]["live_effect"], "none")

    def test_identical_content_and_invalid_hash_are_explicit(self):
        left = self.publish()
        result, _ = self.compare(left, left)
        self.assertTrue(result["data"]["content_identical"])
        self.assertEqual(result["data"]["differing_row_count"], 0)
        with self.assertRaises(market.CliError):
            self.compare({"sha256": "../outside"}, left)

    def test_comparison_rejects_changed_source_or_file(self):
        left = self.publish()
        changed = [dict(row) for row in self.rows]
        changed[-1]["median_stock_fee_rate"] = 2.0
        right = self.publish(changed, [{**self.source[0], "sha256": "b" * 64}])
        with self.assertRaisesRegex(market.CliError, "source batches differ"):
            self.compare(left, right)
        Path(right["artifact"]).write_text("{}\n", encoding="utf-8")
        with self.assertRaisesRegex(market.CliError, "hash differs"):
            self.compare(left, right)

    def test_public_parser_accepts_only_bounded_projection_identity(self):
        left = self.publish()
        args = market.build_parser().parse_args([
            "data", "compare-projections", "--dataset", "securities-lending-fee-crowding",
            "--left-sha256", left["sha256"], "--right-sha256", left["sha256"],
        ])
        result, code = args.handler(args)
        self.assertEqual(code, 0)
        self.assertEqual(result["command"], "data compare-projections")

    def test_examples_are_bounded_without_truncating_difference_counts(self):
        left = self.publish()
        right = self.publish([{**row, "median_stock_fee_rate": 2.0} for row in self.rows])
        result, _ = self.compare(left, right)
        self.assertEqual(result["data"]["differing_row_count"], 140)
        self.assertEqual(len(result["data"]["differences"]), 20)
        self.assertTrue(result["data"]["differences_truncated"])

    def test_oversized_artifact_is_rejected_before_reading(self):
        left = self.publish()
        with patch.object(Path, "stat", return_value=SimpleNamespace(st_size=8 * 1024 * 1024 + 1)), \
             patch.object(Path, "is_file", return_value=True), \
             patch.object(Path, "is_symlink", return_value=False):
            with self.assertRaisesRegex(market.CliError, "byte limit"):
                self.compare(left, left)

    def test_artifact_symlink_is_rejected(self):
        left = self.publish()
        original = Path.is_symlink
        with patch.object(Path, "is_symlink", lambda path: path == Path(left["artifact"]) or original(path)):
            with self.assertRaises(market.CliError):
                self.compare(left, left)


if __name__ == "__main__":
    unittest.main()
