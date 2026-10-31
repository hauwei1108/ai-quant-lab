import importlib.util
import unittest
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "backtest.py"
SPEC = importlib.util.spec_from_file_location("backtest_cli_expiry_estimate", MODULE_PATH)
BACKTEST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BACKTEST)

TMF_SPEC = {"product_spec_id": "taifex-tmf-monthly-contract", "version": "1.0.0", "product": "TMF"}


def series(dates, contract):
    return [{"date": day, "near_contract": contract, "close": 20000.0} for day in dates]


class NominalExpiryEstimateTests(unittest.TestCase):
    def test_contract_expiring_after_data_end_gets_weekday_estimate(self):
        # 2025-04 contract expires nominally on Wednesday 2025-04-16; data ends 2025-04-08.
        rows = series(["2025-03-31", "2025-04-01", "2025-04-02", "2025-04-07", "2025-04-08"], "202504")
        BACKTEST.apply_contract_expiry_calendar(rows, TMF_SPEC)
        self.assertEqual({row["expiry_calendar_status"] for row in rows}, {"future_unverified"})
        self.assertEqual({row["trading_days_to_last_trading_day"] for row in rows}, {None})
        self.assertEqual(BACKTEST.estimate_nominal_expiry_beyond_data_end(rows), 5)
        self.assertEqual({row["expiry_calendar_status"] for row in rows}, {"future_nominal_weekday_estimate"})
        # weekdays strictly after 2025-03-31 up to and including 2025-04-16
        self.assertEqual(rows[0]["trading_days_to_last_trading_day"], 12)
        self.assertEqual(rows[-1]["trading_days_to_last_trading_day"], 6)
        self.assertIsNone(rows[0]["verified_last_trading_day"])

    def test_verified_rows_and_expired_contracts_are_left_alone(self):
        # Data covers the nominal expiry 2025-03-19, so the calendar verifies it.
        rows = series(["2025-03-17", "2025-03-18", "2025-03-19", "2025-03-20"], "202503")
        BACKTEST.apply_contract_expiry_calendar(rows, TMF_SPEC)
        before = [dict(row) for row in rows]
        self.assertEqual(BACKTEST.estimate_nominal_expiry_beyond_data_end(rows), 0)
        self.assertEqual(rows, before)
        self.assertEqual(rows[0]["trading_days_to_last_trading_day"], 2)
        self.assertEqual(rows[0]["expiry_calendar_status"], "nominal_trading_day")

    def test_unknown_contract_is_not_estimated(self):
        rows = [{"date": "2025-04-01", "near_contract": "TMFR1", "close": 1.0}]
        BACKTEST.apply_contract_expiry_calendar(rows, TMF_SPEC)
        self.assertEqual(rows[0]["expiry_calendar_status"], "near_contract_unavailable")
        self.assertEqual(BACKTEST.estimate_nominal_expiry_beyond_data_end(rows), 0)
        self.assertIsNone(rows[0]["trading_days_to_last_trading_day"])


if __name__ == "__main__":
    unittest.main()
