import unittest
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from tools.backtest.lib.lead_lag_intraday import (
    LeadLagIntradayError,
    evaluate_lead_lag_hypothesis,
)


TAIPEI = ZoneInfo("Asia/Taipei")


def minute_day(
    product: str,
    *,
    tx_impulse: bool = False,
    trading_day: date = date(2026, 7, 30),
) -> dict:
    start = datetime.combine(
        trading_day,
        datetime.min.time(),
        tzinfo=TAIPEI,
    ).replace(hour=8, minute=46)
    base = 22000.0
    bars = []
    for index in range(300):
        close = base
        if tx_impulse and index >= 30:
            close += 100.0
        elif not tx_impulse and index >= 30:
            close += 20.0
        open_value = close
        if not tx_impulse and index == 31:
            open_value = 22030.0
            close = 22035.0
        bars.append(
            {
                "timestamp": (start + timedelta(minutes=index)).isoformat(),
                "open": open_value,
                "high": max(open_value, close) + 2.0,
                "low": min(open_value, close) - 2.0,
                "close": close,
                "volume": 100.0,
            }
        )
    return {
        "date": trading_day.isoformat(),
        "contract": "TXFR1" if product == "TX" else "TMFR1",
        "bars": bars,
    }


def hypothesis() -> dict:
    return {
        "parameters": {
            "mechanism": "tx_leads_tmf_catch_up",
            "mechanism_parameters": {
                "return_lookback_minutes": 5,
                "minimum_tx_absolute_return": 0.002,
                "minimum_tx_directional_efficiency": 0.60,
                "maximum_tmf_to_tx_return_ratio": 0.50,
                "minimum_same_direction_return_gap": 0.001,
                "require_tmf_same_direction_or_flat": True,
            },
            "common": {
                "atr_lookback_minutes": 30,
                "initial_stop_atr_multiple": 1.50,
                "maximum_holding_minutes": 2,
                "final_entry_time": "12:45",
                "maximum_round_trips_per_day": 2,
                "signal_reset_bars": 10,
                "entry_confirmation": "completed_aligned_minute_bars",
                "entry_execution": "next_tmf_bar_open",
                "end_of_day_flat": True,
            },
        }
    }


def config() -> dict:
    return {
        "cost_points_per_side": 6,
        "annualization_periods": 252,
        "point_value_twd": 10,
    }


class LeadLagIntradayTest(unittest.TestCase):
    def test_signal_uses_completed_pair_and_enters_next_tmf_open(self):
        result = evaluate_lead_lag_hypothesis(
            [minute_day("TX", tx_impulse=True)],
            [minute_day("TMF")],
            config(),
            hypothesis(),
        )

        trade = result["trade_log"][0]
        self.assertEqual(trade["information_cutoff"], "2026-07-30T09:16:00+08:00")
        self.assertEqual(trade["entry_timestamp"], "2026-07-30T09:17:00+08:00")
        self.assertEqual(trade["entry_price"], 22030.0)
        self.assertEqual(trade["leader_contract"], "TXFR1")
        self.assertEqual(trade["target_contract"], "TMFR1")

    def test_rejects_misaligned_timestamps(self):
        tx_day = minute_day("TX", tx_impulse=True)
        tmf_day = minute_day("TMF")
        tmf_day["bars"][42]["timestamp"] = "2026-07-30T09:29:30+08:00"

        with self.assertRaises(LeadLagIntradayError) as raised:
            evaluate_lead_lag_hypothesis(
                [tx_day],
                [tmf_day],
                config(),
                hypothesis(),
            )

        self.assertEqual(raised.exception.code, "lead_lag_market_alignment_invalid")

    def test_missing_leader_day_is_recorded_as_cash(self):
        second_day = date(2026, 7, 31)
        result = evaluate_lead_lag_hypothesis(
            [minute_day("TX", tx_impulse=True)],
            [
                minute_day("TMF"),
                minute_day("TMF", trading_day=second_day),
            ],
            config(),
            hypothesis(),
        )

        self.assertEqual(result["sample"]["observations"], 2)
        self.assertEqual(result["metrics"]["missing_leader_cash_days"], 1)
        self.assertEqual(result["period_log"][1]["signal_date"], "2026-07-31")
        self.assertEqual(result["period_log"][1]["round_trips"], 0)
        self.assertEqual(result["period_log"][1]["net_pnl_points"], 0.0)

    def test_is_bounded_and_day_flat(self):
        result = evaluate_lead_lag_hypothesis(
            [minute_day("TX", tx_impulse=True)],
            [minute_day("TMF")],
            config(),
            hypothesis(),
        )

        self.assertLessEqual(result["metrics"]["maximum_daily_round_trips_observed"], 2)
        self.assertEqual(result["metrics"]["overnight_exposure_observations"], 0)
        self.assertEqual(result["metrics"]["end_of_day_open_position_observations"], 0)
        self.assertEqual(result["minute_integrity_evidence"]["leader_contract"], "TXFR1")
        self.assertEqual(result["minute_integrity_evidence"]["target_contract"], "TMFR1")
        self.assertTrue(result["minute_integrity_evidence"]["paired_timestamp_alignment"])
        self.assertTrue(result["minute_integrity_evidence"]["entry_uses_next_bar_open"])
        self.assertFalse(result["minute_integrity_evidence"]["future_bar_signal_use"])


if __name__ == "__main__":
    unittest.main()
