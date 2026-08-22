import importlib.util
import tempfile
import unittest
from argparse import Namespace
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import yaml


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "backtest.py"
SPEC = importlib.util.spec_from_file_location("gap_rejection_performance_cli", MODULE_PATH)
BACKTEST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BACKTEST)


def business_days(start: date, count: int) -> list[date]:
    values = []
    current = start
    while len(values) < count:
        if current.weekday() < 5:
            values.append(current)
        current += timedelta(days=1)
    return values


class GapRejectionPerformanceCliTests(unittest.TestCase):
    def _hypothesis(self, *, direction: str) -> dict:
        bull = direction == "long"
        return {
            "hypothesis_id": (
                "taiwan-bull-down-gap-rejection-recovery"
                if bull
                else "taiwan-bear-up-gap-rejection-fade"
            ),
            "parameters": {
                "source_product": "TAIWAN-FOUR-DIGIT-GAP-REJECTION-BREADTH",
                "signal_field": (
                    "down_gap_rejection_share" if bull else "up_gap_rejection_share"
                ),
                "gap_count_field": (
                    "down_gap_security_count" if bull else "up_gap_security_count"
                ),
                "significant_gap_fraction": 0.005,
                "minimum_gap_security_count": 50,
                "reference_observations": 252,
                "minimum_prior_observations": 126,
                "upper_percentile": 0.8,
                "direction": direction,
                "regime_gate_enabled": True,
                "regime_attribution_lag": "prior_completed_day",
                "minimum_trading_days_to_expiry": 3,
                "maximum_round_trips_per_day": 1,
                "end_of_day_flat": True,
            },
            "regime_eligibility": {
                "applicable": [
                    {
                        "direction": "Bull" if bull else "Bear",
                        "volatility": ["Low", "Normal", "High"],
                        "allowed_positions": [direction],
                    }
                ]
            },
        }

    def test_direct_evaluator_trades_only_the_predeclared_regime_direction(self) -> None:
        days = business_days(date(2015, 1, 2), 128)
        series = [
            {
                "date": trading_day.isoformat(),
                "contract": "201612",
                "open": 1000.0,
                "close": 1020.0 if index == 127 else 1000.0,
                "verified_last_trading_day": "2016-12-21",
                "trading_days_to_last_trading_day": 300,
            }
            for index, trading_day in enumerate(days)
        ]
        rows = [
            {
                "date": trading_day.isoformat(),
                "down_gap_security_count": 50,
                "down_gap_rejection_share": 0.9 if index == 126 else 0.5,
                "up_gap_security_count": 50,
                "up_gap_rejection_share": 0.5,
            }
            for index, trading_day in enumerate(days)
        ]
        tags = [
            {
                "date": trading_day.isoformat(),
                "direction": "Bull" if index == 125 else "Bear",
                "volatility": "Normal",
            }
            for index, trading_day in enumerate(days)
        ]
        config = {
            "start_date": days[0].isoformat(),
            "end_date": days[-1].isoformat(),
            "evaluation_start_date": days[126].isoformat(),
            "evaluation_end_date": days[-1].isoformat(),
            "significant_gap_fraction": 0.005,
            "minimum_gap_security_count": 50,
            "reference_observations": 252,
            "minimum_prior_observations": 126,
            "upper_percentile": 0.8,
            "minimum_trading_days_to_expiry": 3,
            "cost_points_per_side": 6,
            "annualization_periods": 252,
            "point_value_twd": 200,
        }

        result = BACKTEST.evaluate_gap_rejection_intraday(
            series,
            rows,
            config,
            self._hypothesis(direction="long"),
            regime_tags=tags,
        )

        self.assertEqual(result["metrics"]["round_trips"], 1)
        self.assertEqual(result["round_trip_log"][0]["direction"], "long")
        self.assertEqual(result["round_trip_log"][0]["gross_pnl_points"], 20.0)
        self.assertEqual(result["round_trip_log"][0]["net_pnl_points"], 8.0)
        self.assertEqual(
            result["round_trip_log"][0]["regime_information_date"],
            days[125].isoformat(),
        )
        self.assertEqual(result["integrity"]["future_breadth_observations_used"], 0)
        self.assertEqual(result["integrity"]["overnight_exposure_observations"], 0)

    def test_public_run_loads_gap_snapshot_and_costs_bear_short_trade(self) -> None:
        days = business_days(date(2016, 1, 4), 260)
        hypothesis = self._hypothesis(direction="short")
        hypothesis.update(
            {
                "research_hypothesis_schema_version": 1,
                "version": "0.1.0",
                "status": "frozen",
                "mode": "research",
                "engine_id": "tx-taiwan-gap-rejection-breadth-intraday",
                "market": {"product": "TX", "execution_session": "day", "frequency": "daily"},
                "regime_spec": {
                    "id": "tx-daily-two-dimensional",
                    "version": "1.0.0",
                    "path": "rules/market-regime/tx-daily-1.0.0.yaml",
                },
                "product_spec": {
                    "id": "taifex-tx-monthly-contract",
                    "version": "1.0.0",
                    "path": "rules/product-specs/tx-1.0.0.json",
                },
                "signal_effect": "none",
                "paper_effect": "none",
                "risk_effect": "none",
                "broker_effect": "none",
                "live_effect": "none",
            }
        )
        config = {
            "start_date": days[0].isoformat(),
            "end_date": days[-1].isoformat(),
            "evaluation_start_date": days[126].isoformat(),
            "evaluation_end_date": days[127].isoformat(),
            "session": "day",
            "significant_gap_fraction": 0.005,
            "minimum_gap_security_count": 50,
            "reference_observations": 252,
            "minimum_prior_observations": 126,
            "upper_percentile": 0.8,
            "minimum_trading_days_to_expiry": 3,
            "cost_points_per_side": 6,
            "annualization_periods": 252,
            "point_value_twd": 200,
        }
        tx_rows = []
        gap_rows = []
        tags = []
        for index, trading_day in enumerate(days):
            open_price = 1000.0
            close_price = 980.0 if index == 127 else 1000.0
            tx_rows.append(
                {
                    "date": trading_day.isoformat(),
                    "contract_date": "201612",
                    "trading_session": "position",
                    "open": open_price,
                    "max": max(open_price, close_price),
                    "min": min(open_price, close_price),
                    "close": close_price,
                    "volume": 1000,
                }
            )
            gap_rows.append(
                {
                    "date": trading_day.isoformat(),
                    "up_gap_security_count": 50,
                    "up_gap_rejection_share": 0.9 if index == 126 else 0.5,
                }
            )
            tags.append(
                {
                    "date": trading_day.isoformat(),
                    "direction": "Bear" if index == 125 else "Bull",
                    "volatility": "Normal",
                }
            )

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            hypothesis_path = root / "hypothesis.yaml"
            config_path = root / "config.yaml"
            hypothesis_path.write_text(yaml.safe_dump(hypothesis, sort_keys=False), encoding="utf-8")
            config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
            original_run_root = BACKTEST.RUN_ROOT
            BACKTEST.RUN_ROOT = root / "runs"
            try:
                with (
                    patch.object(
                        BACKTEST,
                        "load_market",
                        return_value=(tx_rows, [{"type": "market_manifest", "sha256": "a" * 64}]),
                    ),
                    patch.object(
                        BACKTEST,
                        "load_taiwan_gap_rejection_breadth",
                        return_value=(gap_rows, [{"type": "market_manifest", "sha256": "b" * 64}]),
                    ) as gap_loader,
                    patch.object(BACKTEST, "tag_regimes", return_value=tags),
                ):
                    payload, exit_code = BACKTEST.command_run(
                        Namespace(
                            strategy=None,
                            version=None,
                            hypothesis_file=str(hypothesis_path),
                            data="TX",
                            config=str(config_path),
                        )
                    )
                artifact_path = Path(payload["data"]["artifact"])
                artifact = __import__("json").loads(artifact_path.read_text(encoding="utf-8"))
                required_dates = gap_loader.call_args.kwargs["required_dates"]
            finally:
                BACKTEST.RUN_ROOT = original_run_root

        self.assertEqual(exit_code, 0)
        self.assertIn(days[0], required_dates)
        self.assertIn(days[126], required_dates)
        self.assertIn(days[127], required_dates)
        self.assertEqual(len(required_dates), 128)
        self.assertEqual(
            artifact["result"]["metrics"]["round_trips"],
            1,
            artifact["result"],
        )
        trade = artifact["result"]["round_trip_log"][0]
        self.assertEqual(trade["direction"], "short")
        self.assertEqual(trade["gross_pnl_points"], 20.0)
        self.assertEqual(trade["net_pnl_points"], 8.0)
        self.assertEqual(trade["regime_direction"], "Bear")
        self.assertEqual(trade["regime_information_date"], days[125].isoformat())


if __name__ == "__main__":
    unittest.main()
