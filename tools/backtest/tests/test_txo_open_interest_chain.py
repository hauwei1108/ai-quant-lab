from datetime import date
import unittest

from tools.backtest.lib.txo_open_interest_chain import (
    TxoOpenInterestChainError,
    build_paired_open_interest_chain,
    select_monthly_option_contract,
)


def leg(strike: float, call_put: str, oi: float) -> dict:
    return {"strike_price": strike, "call_put": call_put, "open_interest": oi}


class TxoOpenInterestChainTests(unittest.TestCase):
    def test_builds_combined_chain_unique_maximum_and_weighted_center(self):
        chain = build_paired_open_interest_chain(
            [
                leg(100, "call", 10), leg(100, "put", 10),
                leg(110, "call", 20), leg(110, "put", 20),
            ],
            minimum_distinct_strikes=2,
        )
        self.assertIsNotNone(chain)
        self.assertEqual(chain.unique_maximum_strike, 110)
        self.assertAlmostEqual(chain.weighted_center, (100 * 20 + 110 * 40) / 60)

    def test_requires_paired_strikes_and_positive_total_open_interest(self):
        self.assertIsNone(
            build_paired_open_interest_chain(
                [leg(100, "call", 10), leg(110, "call", 10)],
                minimum_distinct_strikes=2,
            )
        )
        self.assertIsNone(
            build_paired_open_interest_chain(
                [leg(100, "call", 0), leg(100, "put", 0)],
                minimum_distinct_strikes=1,
            )
        )

    def test_duplicate_leg_fails_closed(self):
        with self.assertRaises(TxoOpenInterestChainError):
            build_paired_open_interest_chain(
                [leg(100, "call", 1), leg(100, "call", 2), leg(100, "put", 1)],
                minimum_distinct_strikes=1,
            )

    def test_selects_nearest_monthly_contract_in_frozen_band(self):
        selected = select_monthly_option_contract(
            date(2026, 8, 1), {"202608", "202609", "bad"}, 5, 60
        )
        self.assertEqual(selected, "202608")


if __name__ == "__main__":
    unittest.main()
