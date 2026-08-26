from __future__ import annotations

import unittest
from datetime import date, timedelta

from tools.backtest.lib.securities_lending_fee_crowding import (
    evaluate_securities_lending_fee_crowding_intraday,
)


class SecuritiesLendingFeeCrowdingTests(unittest.TestCase):
    def test_prior_only_fee_threshold_and_day_flat_costed_long(self) -> None:
        dates = [date(2025, 1, 1) + timedelta(days=index) for index in range(145)]
        series = [
            {
                "date": day.isoformat(),
                "contract": "202512",
                "open": 1000.0,
                "high": 1020.0,
                "low": 990.0,
                "close": 1010.0,
                "trading_days_to_last_trading_day": 200,
            }
            for day in dates
        ]
        regimes = [
            {"date": day.isoformat(), "direction": "Sideway", "volatility": "Normal"}
            for day in dates
        ]
        lending = [
            {
                "date": day.isoformat(),
                "unique_security_count": 120,
                "median_stock_fee_rate": float(index + 1),
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            }
            for index, day in enumerate(dates)
        ]
        parameters = {
            "source_product": "TAIWAN-SECURITIES-LENDING-ALL",
            "stock_id_pattern": "^[1-9][0-9]{3}$",
            "minimum_unique_security_count": 100,
            "per_stock_fee_aggregation": "volume_weighted_mean",
            "daily_market_fee_aggregation": "cross_sectional_median",
            "transaction_type_filter": "none",
            "reference_observations": 252,
            "minimum_prior_observations": 126,
            "upper_percentile": 0.70,
            "percentile_method": "nearest_rank",
            "threshold_comparison": "at_or_above",
            "maximum_execution_calendar_gap_days": 4,
            "protective_stop_points": 380,
        }
        config = {
            **parameters,
            "evaluation_start_date": dates[126].isoformat(),
            "evaluation_end_date": dates[-1].isoformat(),
            "minimum_trading_days_to_expiry": 3,
            "cost_points_per_side": 6,
            "recent_oos_windows": [
                {"name": "recent_oos_1", "start": dates[126].isoformat(), "end": dates[135].isoformat()},
                {"name": "recent_oos_2", "start": dates[135].isoformat(), "end": dates[-1].isoformat()},
            ],
            "final_unseen_history": {"start": "2025-08-20", "end": "2026-08-19", "access": "sealed"},
            "parameter_search": "forbidden",
        }
        strategy = {
            "engine_id": "tx-taiwan-securities-lending-fee-crowding-sideway-rebound-intraday",
            "parameters": parameters,
        }

        result = evaluate_securities_lending_fee_crowding_intraday(
            series, lending, regimes, config, strategy
        )

        self.assertEqual(result["metrics"]["round_trips"], 18)
        self.assertEqual(result["metrics"]["gross_pnl_points"], 180.0)
        self.assertEqual(result["metrics"]["net_pnl_points"], -36.0)
        self.assertEqual(result["metrics"]["end_of_day_open_positions"], 0)
        self.assertEqual(result["integrity"]["future_reference_observations_used"], 0)

        holdout_config = dict(config)
        holdout_config["evaluation_start_date"] = "2025-08-20"
        holdout_config["evaluation_end_date"] = "2026-08-19"
        holdout_config["final_unseen_history"] = {
            "start": "2025-08-20",
            "end": "2026-08-19",
            "access": "opened_once_after_pre_holdout_pass",
        }
        holdout = evaluate_securities_lending_fee_crowding_intraday(
            series, lending, regimes, holdout_config, strategy
        )
        self.assertEqual(holdout["metrics"]["round_trips"], 0)


if __name__ == "__main__":
    unittest.main()
