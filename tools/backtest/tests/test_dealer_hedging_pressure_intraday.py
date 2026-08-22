from __future__ import annotations

import unittest
from datetime import date, timedelta

from tools.backtest.lib.dealer_hedging_pressure_intraday import (
    DealerHedgingPressureError,
    evaluate_dealer_hedging_pressure_intraday,
)


def trading_days(count: int, start: date = date(2021, 1, 4)) -> list[date]:
    values: list[date] = []
    current = start
    while len(values) < count:
        if current.weekday() < 5:
            values.append(current)
        current += timedelta(days=1)
    return values


def price_rows(days: list[date]) -> list[dict]:
    rows = []
    for index, value in enumerate(days):
        opening = 10000.0 + index * 5
        closing = opening + 3
        if index == len(days) - 2:
            closing = opening - 20
        if index == len(days) - 1:
            closing = opening + 20
        rows.append(
            {
                "date": value.isoformat(),
                "contract": "203012",
                "open": opening,
                "high": max(opening, closing) + 5,
                "low": min(opening, closing) - 5,
                "close": closing,
                "volume": 1000,
                "verified_last_trading_day": "2030-12-18",
                "trading_days_to_last_trading_day": 1000,
            }
        )
    return rows


def dealer_rows(days: list[date]) -> list[dict]:
    rows = []
    for index, value in enumerate(days):
        futures_long, futures_short = 1010, 1000
        call_long, call_short = 1000, 1000
        put_long, put_short = 1000, 1000
        if index == len(days) - 2:
            futures_long, futures_short = 1000, 1200
            call_long, call_short = 1200, 1000
        for market, product, option_type, long_volume, short_volume in (
            ("futures", "TX", None, futures_long, futures_short),
            ("options", "TXO", "call", call_long, call_short),
            ("options", "TXO", "put", put_long, put_short),
        ):
            rows.append(
                {
                    "date": value.isoformat(),
                    "market": market,
                    "product": product,
                    "option_type": option_type,
                    "investor": "dealer",
                    "long_deal_volume": long_volume,
                    "short_deal_volume": short_volume,
                    "long_open_interest": 1000,
                    "short_open_interest": 1000,
                    "observation_status": "complete",
                }
            )
    return rows


def hypothesis() -> dict:
    return {
        "hypothesis_id": "tx-dealer-hedging-pressure-unwind",
        "parameters": {
            "participant": "dealer",
            "source_datasets": [
                "TaiwanFuturesInstitutionalInvestors",
                "TaiwanOptionInstitutionalInvestors",
            ],
            "futures_product": "TX",
            "options_product": "TXO",
            "futures_net_flow_formula": "long_deal_volume - short_deal_volume",
            "options_directional_flow_formula": "(call_long_deal_volume - call_short_deal_volume) - (put_long_deal_volume - put_short_deal_volume)",
            "reference_observations": 252,
            "minimum_prior_observations": 126,
            "absolute_futures_flow_percentile": 0.70,
            "require_opposite_nonzero_futures_options_signs": True,
            "require_signal_day_tx_return_opposite_regime": True,
            "maximum_calendar_gap_days": 4,
            "maximum_round_trips_per_day": 1,
            "end_of_day_flat": True,
            "minimum_trading_days_to_expiry": 3,
        },
    }


class DealerHedgingPressureIntradayTests(unittest.TestCase):
    def config(self, days: list[date]) -> dict:
        return {
            "evaluation_start_date": days[-1].isoformat(),
            "evaluation_end_date": days[-1].isoformat(),
            "reference_observations": 252,
            "minimum_prior_observations": 126,
            "absolute_futures_flow_percentile": 0.70,
            "maximum_calendar_gap_days": 4,
            "minimum_trading_days_to_expiry": 3,
            "cost_points_per_side": 6,
            "annualization_periods": 252,
            "point_value_twd": 200,
        }

    def test_bull_negative_dealer_futures_hedge_unwinds_long_next_day(self) -> None:
        days = trading_days(130)
        regimes = [
            {"direction": "Bull", "volatility": "Normal"} for _ in days
        ]

        result = evaluate_dealer_hedging_pressure_intraday(
            price_rows(days), dealer_rows(days), regimes, self.config(days), hypothesis()
        )

        self.assertEqual(result["metrics"]["round_trips"], 1)
        self.assertEqual(result["metrics"]["long_round_trips"], 1)
        self.assertEqual(result["metrics"]["short_round_trips"], 0)
        self.assertEqual(result["metrics"]["total_gross_pnl_points"], 20.0)
        self.assertEqual(result["metrics"]["total_pnl_points"], 8.0)
        self.assertEqual(result["trade_log"][0]["signal_date"], days[-2].isoformat())
        self.assertEqual(result["period_log"][0]["end_of_day_position"], 0)

    def test_wrong_investor_is_rejected(self) -> None:
        days = trading_days(130)
        rows = dealer_rows(days)
        rows[0]["investor"] = "foreign"
        with self.assertRaises(DealerHedgingPressureError) as raised:
            evaluate_dealer_hedging_pressure_intraday(
                price_rows(days),
                rows,
                [{"direction": "Bull", "volatility": "Normal"} for _ in days],
                self.config(days),
                hypothesis(),
            )
        self.assertEqual(raised.exception.code, "dealer_hedging_market_invalid")

    def test_bear_positive_futures_hedge_unwinds_short_next_day(self) -> None:
        days = trading_days(130)
        prices = price_rows(days)
        prices[-2]["close"] = prices[-2]["open"] + 20
        prices[-1]["close"] = prices[-1]["open"] - 20
        rows = dealer_rows(days)
        signal_date = days[-2].isoformat()
        for row in rows:
            if row["date"] != signal_date:
                continue
            if row["market"] == "futures":
                row["long_deal_volume"], row["short_deal_volume"] = 1200, 1000
            elif row["option_type"] == "call":
                row["long_deal_volume"], row["short_deal_volume"] = 1000, 1200

        result = evaluate_dealer_hedging_pressure_intraday(
            prices,
            rows,
            [{"direction": "Bear", "volatility": "High"} for _ in days],
            self.config(days),
            hypothesis(),
        )

        self.assertEqual(result["metrics"]["short_round_trips"], 1)
        self.assertEqual(result["metrics"]["total_pnl_points"], 8.0)

    def test_future_dealer_observation_cannot_change_prior_signal(self) -> None:
        days = trading_days(130)
        rows = dealer_rows(days)
        regimes = [{"direction": "Bull", "volatility": "Normal"} for _ in days]
        baseline = evaluate_dealer_hedging_pressure_intraday(
            price_rows(days), rows, regimes, self.config(days), hypothesis()
        )
        for row in rows:
            if row["date"] == days[-1].isoformat():
                row["long_deal_volume"] = 999999
                row["short_deal_volume"] = 1
        changed = evaluate_dealer_hedging_pressure_intraday(
            price_rows(days), rows, regimes, self.config(days), hypothesis()
        )

        self.assertEqual(baseline["trade_log"], changed["trade_log"])

    def test_contract_change_keeps_cash(self) -> None:
        days = trading_days(130)
        prices = price_rows(days)
        prices[-1]["contract"] = "203103"
        result = evaluate_dealer_hedging_pressure_intraday(
            prices,
            dealer_rows(days),
            [{"direction": "Bull", "volatility": "Normal"} for _ in days],
            self.config(days),
            hypothesis(),
        )

        self.assertEqual(result["metrics"]["round_trips"], 0)
        self.assertEqual(result["metrics"]["contract_change_cash_observations"], 1)


if __name__ == "__main__":
    unittest.main()
