from datetime import date, timedelta
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools.market.bin import market
from tools.market.lib import fee_projection
from tools.market.tests import test_historical_store as fixtures


class FeeProjectionTests(unittest.TestCase):
    def setUp(self):
        fixture=fixtures.SecuritiesLendingHistoricalStoreTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        self.root=Path(fixture.temporary.name)
        self.store=fixture.store
        self.contract=fixture.contract
        self.stored=self.store.ingest_securities_lending(batch_id="projection-source",source="finmind",dataset="TaiwanStockSecuritiesLending",product="TAIWAN-SECURITIES-LENDING-ALL",requested_start=date(2025,1,2),requested_end=date(2025,1,3),fetched_at="2025-01-03T16:00:00+08:00",rows=[*fixture.rows("2025-01-02"),*fixture.rows("2025-01-03",second_fee=3.5)],safety_contract=fixture.contract)

    def publish(self):
        with patch.object(market,"DATA_ROOT",self.root):
            value,code=market.command_data_project(SimpleNamespace(dataset="securities-lending-fee-crowding",start="2025-01-02",end="2025-01-03",context=None))
            self.assertEqual(code,0)
            return market.product_root(fee_projection.PRODUCT),value["data"]

    def test_public_projection_preserves_the_research_sql_and_source_hashes(self):
        root,data=self.publish()
        projected,evidence=fee_projection.load(root,cutoff=date(2025,1,3),required_date=date(2025,1,3),history_start=date(2025,1,2))
        original,_=self.store.load_securities_lending_fee_crowding(dataset="TaiwanStockSecuritiesLending",product="TAIWAN-SECURITIES-LENDING-ALL",start=date(2025,1,2),end=date(2025,1,3),stock_id_pattern="^[1-9][0-9]{3}$")
        self.assertEqual(projected,original)
        self.assertEqual(projected[0]["median_stock_fee_rate"],1.5)
        manifest=json.loads(Path(data["manifest"]).read_bytes())
        self.assertEqual(manifest["source_batches"][0]["sha256"],self.stored.data_sha256)
        self.assertEqual(evidence[0]["data_sha256"],data["sha256"])

    def test_shorter_later_projection_cannot_replace_the_frozen_history(self):
        root, _ = self.publish()
        with patch.object(market, "DATA_ROOT", self.root):
            market.command_data_project(SimpleNamespace(
                dataset="securities-lending-fee-crowding", start="2025-01-03",
                end="2025-01-03", context=None,
            ))
        rows, _ = fee_projection.load(root, cutoff=date(2025, 1, 3), required_date=date(2025, 1, 3), history_start=date(2025, 1, 2))
        self.assertEqual(len(rows), 2)

    def test_weekend_sync_advances_requested_coverage_without_inventing_rows(self):
        args = SimpleNamespace(source="finmind", dataset="securities-lending-all",
                               product="TAIWAN-SECURITIES-LENDING-ALL",
                               start="2025-01-04", end="2025-01-05", dry_run=False, context=None)
        with patch.object(market, "DATA_ROOT", self.root), \
             patch.object(market, "taiwan_research_request_dates", return_value=[]), \
             patch.dict(os.environ, {"FINMIND_TOKEN": "fixture-only"}), \
             patch.object(market, "request_finmind_securities_lending_all") as provider:
            response, code = market.command_data_sync(args)
        self.assertEqual(code, 0)
        self.assertEqual(response["data"]["record_count"], 0)
        self.assertIsNone(response["data"]["fee_rate_min"])
        provider.assert_not_called()
        status = self.store.securities_lending_status(dataset="TaiwanStockSecuritiesLending",
                                                     product="TAIWAN-SECURITIES-LENDING-ALL")
        self.assertEqual(status["requested_end"], "2025-01-05")
        self.assertEqual(status["data_end"], "2025-01-03")

    def test_resume_watermark_stops_at_the_first_calendar_gap(self):
        self.store.ingest_securities_lending(
            batch_id="later-source", source="finmind", dataset="TaiwanStockSecuritiesLending",
            product="TAIWAN-SECURITIES-LENDING-ALL", requested_start=date(2025, 1, 10),
            requested_end=date(2025, 1, 10), fetched_at="2025-01-10T16:00:00+08:00",
            rows=fixtures.SecuritiesLendingHistoricalStoreTests.rows("2025-01-10"),
            safety_contract=self.contract,
        )
        status = self.store.securities_lending_status(dataset="TaiwanStockSecuritiesLending",
                                                     product="TAIWAN-SECURITIES-LENDING-ALL")
        self.assertEqual(status["requested_end"], "2025-01-10")
        self.assertEqual(status["continuous_end"], "2025-01-03")
        self.assertEqual(status["continuous_start"], "2025-01-02")


    def test_reader_ignores_future_snapshots_and_rejects_changed_feature_values(self):
        root,data=self.publish()
        path=root/"latest-index.json"
        index=json.loads(path.read_bytes())
        index["snapshots"].append({"requested_start":"2025-01-02","requested_end":"2025-01-04","manifest_path":"must-not-open","data_path":"must-not-open"})
        path.write_text(json.dumps(index),encoding="utf-8")
        rows,_=fee_projection.load(root,cutoff=date(2025,1,3),required_date=date(2025,1,3),history_start=date(2025,1,2))
        self.assertEqual(len(rows),2)
        Path(data["artifact"]).write_text('{"date":"2025-01-03","median_stock_fee_rate":999}\n',encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"hash differs"):
            fee_projection.load(root,cutoff=date(2025,1,3),required_date=date(2025,1,3),history_start=date(2025,1,2))

    def test_projection_preserves_daily_weighting_across_months_and_all_source_hashes(self):
        start, end = date(2025, 1, 4), date(2025, 3, 10)
        raw = []
        expected = []
        day = start
        while day <= end:
            fee = 0.5 + (day - start).days / 8
            rows = fixtures.SecuritiesLendingHistoricalStoreTests.rows(day.isoformat(), second_fee=fee)
            # Separate identical transactions must retain their volume weight.
            rows.append(dict(rows[0]))
            raw.extend(rows)
            expected.append({
                "date": day.isoformat(), "unique_security_count": 2,
                "median_stock_fee_rate": ((1 + fee) / 3 + 2) / 2,
                "observation_status": "complete", "decision_usable_from": "next_trading_day_only",
            })
            day += timedelta(days=1)
        stored = self.store.ingest_securities_lending(
            batch_id="cross-window-source", source="finmind", dataset="TaiwanStockSecuritiesLending",
            product="TAIWAN-SECURITIES-LENDING-ALL", requested_start=start, requested_end=end,
            fetched_at="2025-03-10T16:00:00+08:00", rows=list(reversed(raw)), safety_contract=self.contract,
        )
        projected, evidence = self.store.load_securities_lending_fee_crowding(
            dataset="TaiwanStockSecuritiesLending", product="TAIWAN-SECURITIES-LENDING-ALL",
            start=date(2025, 1, 2), end=end, stock_id_pattern="^[1-9][0-9]{3}$",
        )
        self.assertEqual(projected[2:], expected)
        self.assertEqual([item["sha256"] for item in evidence], [self.stored.data_sha256, stored.data_sha256])
        self.assertEqual(list(self.root.glob(".fee-projection-*")), [])

    def test_streamed_verification_rejects_changed_rows_and_cleans_spill_files(self):
        connection = self.store._connect()
        try:
            connection.execute("""
                UPDATE securities_lending_observations
                SET row_json = replace(row_json, '"fee_rate":0.5', '"fee_rate":9.5')
                WHERE fee_rate = 0.5
            """)
        finally:
            connection.close()
        with self.assertRaisesRegex(market.CliError, "hash check failed"):
            self.publish()
        self.assertEqual(list(self.root.glob(".fee-projection-*")), [])


if __name__ == "__main__":
    unittest.main()
