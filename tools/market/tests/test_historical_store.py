"""Research DuckDB contracts for market history."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path

from tools.market.lib.historical_store import HistoricalStore, HistoricalStoreError


class MarginMaintenanceHistoricalStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.store = HistoricalStore(Path(self.temporary.name) / "research-history.duckdb")
        self.contract = {
            "request_scope": "trading_dates_all_available_margin_securities",
            "stock_id_pattern": "^[1-9][0-9]{3}$",
            "stress_threshold_percent": 130.0,
            "decision_usable_from": "next_trading_day_only",
            "immutable": True,
            "read_only": True,
            "qualification_eligible": False,
            "account_queries": False,
            "order_effect": "none",
            "paper_effect": "none",
            "live_effect": "none",
        }

    def tearDown(self) -> None:
        self.temporary.cleanup()

    @staticmethod
    def rows(day: str, *, maintenance: float = 128.0) -> list[dict[str, object]]:
        return [
            {
                "date": day,
                "stock_id": "2330",
                "margin_balance": 100.0,
                "margin_cost": 500.0,
                "margin_ratio": 0.6,
                "margin_maintenance": maintenance,
            },
            {
                "date": day,
                "stock_id": "2317",
                "margin_balance": 200.0,
                "margin_cost": 100.0,
                "margin_ratio": 0.6,
                "margin_maintenance": 180.0,
            },
        ]

    def test_margin_rows_are_hash_verified_and_bounded(self) -> None:
        stored = self.store.ingest_margin_maintenance(
            batch_id="margin-202501",
            source="finmind",
            dataset="TaiwanStockMarginMaintenance",
            product="TAIWAN-MARGIN-MAINTENANCE-ALL",
            requested_start=date(2025, 1, 2),
            requested_end=date(2025, 1, 3),
            fetched_at="2026-08-26T08:00:00+08:00",
            rows=[*self.rows("2025-01-02"), *self.rows("2025-01-03", maintenance=127.0)],
            safety_contract=self.contract,
        )

        self.assertEqual(stored.record_count, 4)
        self.assertEqual(stored.inserted_record_count, 4)
        status = self.store.margin_maintenance_status(
            dataset="TaiwanStockMarginMaintenance",
            product="TAIWAN-MARGIN-MAINTENANCE-ALL",
        )
        self.assertEqual(status["record_count"], 4)
        self.assertEqual(status["observation_date_count"], 2)
        rows, evidence = self.store.load_margin_maintenance(
            dataset="TaiwanStockMarginMaintenance",
            product="TAIWAN-MARGIN-MAINTENANCE-ALL",
            start=date(2025, 1, 2),
            end=date(2025, 1, 3),
        )
        self.assertEqual(len(rows), 4)
        self.assertEqual(len(evidence), 1)
        self.assertEqual(evidence[0]["sha256"], stored.data_sha256)

    def test_conflicting_existing_margin_row_is_rejected(self) -> None:
        self.store.ingest_margin_maintenance(
            batch_id="margin-first",
            source="finmind",
            dataset="TaiwanStockMarginMaintenance",
            product="TAIWAN-MARGIN-MAINTENANCE-ALL",
            requested_start=date(2025, 1, 2),
            requested_end=date(2025, 1, 2),
            fetched_at="2026-08-26T08:00:00+08:00",
            rows=self.rows("2025-01-02"),
            safety_contract=self.contract,
        )
        conflicting = self.rows("2025-01-02")
        conflicting[0]["margin_maintenance"] = 129.0

        with self.assertRaisesRegex(HistoricalStoreError, "different values"):
            self.store.ingest_margin_maintenance(
                batch_id="margin-conflict",
                source="finmind",
                dataset="TaiwanStockMarginMaintenance",
                product="TAIWAN-MARGIN-MAINTENANCE-ALL",
                requested_start=date(2025, 1, 2),
                requested_end=date(2025, 1, 2),
                fetched_at="2026-08-26T08:01:00+08:00",
                rows=conflicting,
                safety_contract=self.contract,
            )


class SecuritiesLendingHistoricalStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.store = HistoricalStore(Path(self.temporary.name) / "research-history.duckdb")
        self.contract = {
            "request_scope": "trading_dates_all_securities_lending_transactions",
            "stock_id_pattern": "^[1-9][0-9]{3}$",
            "per_stock_fee_aggregation": "volume_weighted_mean",
            "daily_market_fee_aggregation": "cross_sectional_median",
            "decision_usable_from": "next_trading_day_only",
            "immutable": True,
            "read_only": True,
            "qualification_eligible": False,
            "account_queries": False,
            "order_effect": "none",
            "paper_effect": "none",
            "live_effect": "none",
        }

    def tearDown(self) -> None:
        self.temporary.cleanup()

    @staticmethod
    def rows(day: str, *, second_fee: float = 1.5) -> list[dict[str, object]]:
        return [
            {
                "date": day,
                "stock_id": "2330",
                "transaction_type": "議借",
                "volume": 100,
                "fee_rate": 0.5,
                "close": 1000.0,
                "original_return_date": "2025-07-03",
                "original_lending_period": 182,
            },
            {
                "date": day,
                "stock_id": "2330",
                "transaction_type": "競價",
                "volume": 100,
                "fee_rate": second_fee,
                "close": 1000.0,
                "original_return_date": "2025-07-03",
                "original_lending_period": 182,
            },
            {
                "date": day,
                "stock_id": "2317",
                "transaction_type": "議借",
                "volume": 200,
                "fee_rate": 2.0,
                "close": 200.0,
                "original_return_date": "2025-07-03",
                "original_lending_period": 182,
            },
        ]

    def test_securities_lending_rows_are_hash_verified_and_aggregated(self) -> None:
        stored = self.store.ingest_securities_lending(
            batch_id="lending-202501",
            source="finmind",
            dataset="TaiwanStockSecuritiesLending",
            product="TAIWAN-SECURITIES-LENDING-ALL",
            requested_start=date(2025, 1, 2),
            requested_end=date(2025, 1, 3),
            fetched_at="2026-08-26T08:30:00+08:00",
            rows=[*self.rows("2025-01-02"), *self.rows("2025-01-03", second_fee=3.5)],
            safety_contract=self.contract,
        )

        self.assertEqual(stored.record_count, 6)
        status = self.store.securities_lending_status(
            dataset="TaiwanStockSecuritiesLending",
            product="TAIWAN-SECURITIES-LENDING-ALL",
        )
        self.assertEqual(status["record_count"], 6)
        self.assertEqual(status["observation_date_count"], 2)
        rows, evidence = self.store.load_securities_lending_fee_crowding(
            dataset="TaiwanStockSecuritiesLending",
            product="TAIWAN-SECURITIES-LENDING-ALL",
            start=date(2025, 1, 2),
            end=date(2025, 1, 3),
            stock_id_pattern="^[1-9][0-9]{3}$",
        )
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["unique_security_count"], 2)
        self.assertAlmostEqual(rows[0]["median_stock_fee_rate"], 1.5)
        self.assertAlmostEqual(rows[1]["median_stock_fee_rate"], 2.0)
        self.assertEqual(evidence[0]["sha256"], stored.data_sha256)


class DealerVolumeHistoricalStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.store = HistoricalStore(Path(self.temporary.name) / "research-history.duckdb")
        self.contract = {
            "request_scope": "paired_tx_txo_dealer_volume_range",
            "signal_session": "day_only",
            "metric": "dealer_volume_hhi",
            "directional_information": "none",
            "decision_usable_from": "next_trading_day_only",
            "immutable": True,
            "read_only": True,
            "qualification_eligible": False,
            "account_queries": False,
            "order_effect": "none",
            "paper_effect": "none",
            "live_effect": "none",
        }

    def tearDown(self) -> None:
        self.temporary.cleanup()

    @staticmethod
    def rows(day: str) -> list[dict[str, object]]:
        return [
            {"date": day, "dealer_code": "F001", "dealer_name": "A", "instrument_type": "futures", "instrument_id": "TX", "volume": 100, "is_after_hour": False},
            {"date": day, "dealer_code": "F002", "dealer_name": "B", "instrument_type": "futures", "instrument_id": "TX", "volume": 300, "is_after_hour": False},
            {"date": day, "dealer_code": "F001", "dealer_name": "A", "instrument_type": "options", "instrument_id": "TXO", "volume": 200, "is_after_hour": False},
            {"date": day, "dealer_code": "F002", "dealer_name": "B", "instrument_type": "options", "instrument_id": "TXO", "volume": 200, "is_after_hour": False},
        ]

    def test_dealer_rows_produce_paired_daily_hhi(self) -> None:
        stored = self.store.ingest_dealer_volume(
            batch_id="dealer-202501",
            source="finmind",
            dataset="TaiwanDealerTradingVolumePair",
            product="TX-TXO-DEALER-VOLUME",
            requested_start=date(2025, 1, 2),
            requested_end=date(2025, 1, 2),
            fetched_at="2026-08-26T16:10:00+08:00",
            rows=self.rows("2025-01-02"),
            safety_contract=self.contract,
        )
        metrics, evidence = self.store.load_dealer_volume_concentration(
            dataset="TaiwanDealerTradingVolumePair",
            product="TX-TXO-DEALER-VOLUME",
            start=date(2025, 1, 2),
            end=date(2025, 1, 2),
        )
        self.assertEqual(stored.record_count, 4)
        self.assertEqual(metrics[0]["tx_positive_dealer_count"], 2)
        self.assertAlmostEqual(metrics[0]["tx_hhi"], 0.625)
        self.assertAlmostEqual(metrics[0]["txo_hhi"], 0.5)
        self.assertEqual(evidence[0]["sha256"], stored.data_sha256)


if __name__ == "__main__":
    unittest.main()
