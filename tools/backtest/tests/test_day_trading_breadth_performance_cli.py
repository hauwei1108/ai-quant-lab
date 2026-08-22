import importlib.util
import json
import tempfile
import unittest
from argparse import Namespace
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import yaml


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "backtest.py"
SPEC = importlib.util.spec_from_file_location("day_trading_breadth_performance_cli", MODULE_PATH)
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


class DayTradingBreadthPerformanceCliTests(unittest.TestCase):
    def test_execution_day_unsafe_expiry_stays_cash(self) -> None:
        days = business_days(date(2015, 1, 2), 130)
        signal_index = 127
        series = []
        breadth_rows = []
        regime_tags = []
        for index, trading_day in enumerate(days):
            series.append(
                {
                    "date": trading_day.isoformat(),
                    "contract": "201512",
                    "open": 1001.0 if index == signal_index else 1000.0,
                    "close": 999.0 if index == signal_index else 1001.0,
                    "verified_last_trading_day": "2015-12-16",
                    "trading_days_to_last_trading_day": 4 if index == signal_index else 10,
                }
            )
            breadth_rows.append(
                {
                    "date": trading_day.isoformat(),
                    "market": "TAIWAN_MIXED",
                    "scope": "numeric_four_digit_day_trading_participation_breadth",
                    "day_trading_security_count": 450 if index == signal_index else 100,
                    "positive_turnover_security_count": 500,
                    "day_trading_participation_breadth": 0.9 if index == signal_index else 0.2,
                    "observation_status": "complete",
                    "decision_usable_from": "next_trading_day_only",
                }
            )
            regime_tags.append(
                {"date": trading_day.isoformat(), "direction": "Bear", "volatility": "Normal"}
            )
        series[signal_index + 1]["trading_days_to_last_trading_day"] = 3
        hypothesis = {
            "hypothesis_id": "taiwan-day-trading-breadth-overheat-recent-replication",
            "parameters": {
                "source_product": "TAIWAN-DAY-TRADING-BREADTH",
                "signal_field": "day_trading_participation_breadth",
                "numerator": "positive_day_trading_four_digit_security_count",
                "denominator": "positive_turnover_four_digit_security_count",
                "reference_observations": 252,
                "minimum_prior_observations": 126,
                "upper_percentile": 0.8,
                "require_regime_aligned_tx_signal_day_return": True,
                "regime_gate_enabled": True,
                "regime_attribution_lag": "prior_completed_day",
                "maximum_round_trips_per_day": 1,
                "end_of_day_flat": True,
                "minimum_trading_days_to_expiry": 3,
            },
        }
        config = {
            "start_date": days[0].isoformat(),
            "end_date": days[-1].isoformat(),
            "evaluation_start_date": days[signal_index].isoformat(),
            "evaluation_end_date": days[signal_index + 1].isoformat(),
            "reference_observations": 252,
            "minimum_prior_observations": 126,
            "upper_percentile": 0.8,
            "minimum_trading_days_to_expiry": 3,
            "cost_points_per_side": 6,
            "annualization_periods": 252,
            "point_value_twd": 200,
        }

        result = BACKTEST.evaluate_twse_breadth_intraday(
            series,
            breadth_rows,
            config,
            hypothesis,
            regime_tags=regime_tags,
        )

        self.assertEqual(result["metrics"]["round_trips"], 0)
        self.assertEqual(result["metrics"]["expiry_cash_observations"], 1)

    def test_public_run_costs_bear_long_and_bull_short_round_trips(self) -> None:
        days = business_days(date(2015, 1, 2), 520)
        bear_signal_index = 280
        bull_signal_index = 498
        tx_rows = []
        breadth_rows = []
        for index, trading_day in enumerate(days):
            base = (
                1200.0 * (0.999 ** index)
                if index <= 310
                else 1200.0 * (0.999 ** 310) * (1.0015 ** (index - 310))
            )
            tx_open = base + 1.0
            tx_close = base
            day_trading_count = 100
            if index == bear_signal_index:
                tx_open = base + 10.0
                day_trading_count = 450
            if index == bear_signal_index + 1:
                tx_open = base
                tx_close = base + 20.0
            if index == bull_signal_index:
                tx_open = base - 10.0
                day_trading_count = 450
            if index == bull_signal_index + 1:
                tx_open = base
                tx_close = base - 20.0
            tx_rows.append(
                {
                    "date": trading_day.isoformat(),
                    "contract_date": "201612",
                    "trading_session": "position",
                    "open": tx_open,
                    "max": max(tx_open, tx_close),
                    "min": min(tx_open, tx_close),
                    "close": tx_close,
                    "volume": 1000,
                }
            )
            breadth_rows.append(
                {
                    "date": trading_day.isoformat(),
                    "market": "TAIWAN_MIXED",
                    "scope": "numeric_four_digit_day_trading_participation_breadth",
                    "day_trading_security_count": day_trading_count,
                    "positive_turnover_security_count": 500,
                    "day_trading_participation_breadth": day_trading_count / 500,
                    "observation_status": "complete",
                    "decision_usable_from": "next_trading_day_only",
                }
            )

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            hypothesis_path = root / "hypothesis.yaml"
            hypothesis_path.write_text(
                yaml.safe_dump(
                    {
                        "research_hypothesis_schema_version": 1,
                        "hypothesis_id": "taiwan-day-trading-breadth-overheat-recent-replication",
                        "version": "0.1.0",
                        "status": "frozen",
                        "mode": "research",
                        "engine_id": "tx-taiwan-day-trading-breadth-overheat-reversal-intraday",
                        "market": {"product": "TX", "execution_session": "day", "frequency": "daily"},
                        "parameters": {
                            "source_product": "TAIWAN-DAY-TRADING-BREADTH",
                            "signal_field": "day_trading_participation_breadth",
                            "numerator": "positive_day_trading_four_digit_security_count",
                            "denominator": "positive_turnover_four_digit_security_count",
                            "reference_observations": 252,
                            "minimum_prior_observations": 126,
                            "upper_percentile": 0.8,
                            "require_regime_aligned_tx_signal_day_return": True,
                            "regime_gate_enabled": True,
                            "regime_attribution_lag": "prior_completed_day",
                            "maximum_round_trips_per_day": 1,
                            "end_of_day_flat": True,
                            "minimum_trading_days_to_expiry": 3,
                        },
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
                    },
                    sort_keys=False,
                ),
                encoding="utf-8",
            )
            config_path = root / "config.yaml"
            config_path.write_text(
                yaml.safe_dump(
                    {
                        "start_date": days[0].isoformat(),
                        "end_date": days[-1].isoformat(),
                        "evaluation_start_date": days[bear_signal_index].isoformat(),
                        "evaluation_end_date": days[bull_signal_index + 1].isoformat(),
                        "session": "day",
                        "reference_observations": 252,
                        "minimum_prior_observations": 126,
                        "upper_percentile": 0.8,
                        "minimum_trading_days_to_expiry": 3,
                        "cost_points_per_side": 6,
                        "annualization_periods": 252,
                        "point_value_twd": 200,
                    },
                    sort_keys=False,
                ),
                encoding="utf-8",
            )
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
                        "load_taiwan_day_trading_breadth",
                        return_value=(breadth_rows, [{"type": "market_manifest", "sha256": "b" * 64}]),
                    ) as breadth_loader,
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
                artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
                required_dates = breadth_loader.call_args.kwargs["required_dates"]
            finally:
                BACKTEST.RUN_ROOT = original_run_root

        self.assertEqual(exit_code, 0)
        self.assertIn(days[bear_signal_index], required_dates)
        self.assertIn(days[bull_signal_index], required_dates)
        trades = artifact["result"]["round_trip_log"]
        bear_trade = next(item for item in trades if item["signal_date"] == days[bear_signal_index].isoformat())
        bull_trade = next(item for item in trades if item["signal_date"] == days[bull_signal_index].isoformat())
        self.assertEqual(bear_trade["direction"], "long")
        self.assertEqual(bear_trade["entry_date"], days[bear_signal_index + 1].isoformat())
        self.assertEqual(bear_trade["gross_pnl_points"], 20.0)
        self.assertEqual(bear_trade["net_pnl_points"], 8.0)
        self.assertEqual(bear_trade["regime_direction"], "Bear")
        self.assertEqual(bear_trade["regime_information_date"], days[bear_signal_index - 1].isoformat())
        self.assertEqual(bull_trade["direction"], "short")
        self.assertEqual(bull_trade["entry_date"], days[bull_signal_index + 1].isoformat())
        self.assertEqual(bull_trade["gross_pnl_points"], 20.0)
        self.assertEqual(bull_trade["net_pnl_points"], 8.0)
        self.assertEqual(bull_trade["regime_direction"], "Bull")
        self.assertEqual(bull_trade["regime_information_date"], days[bull_signal_index - 1].isoformat())
        self.assertGreater(artifact["result"]["metrics"]["long_round_trips"], 0)
        self.assertGreater(artifact["result"]["metrics"]["short_round_trips"], 0)
        self.assertEqual(artifact["result"]["integrity"]["future_breadth_observations_used"], 0)
        self.assertEqual(artifact["result"]["integrity"]["overnight_exposure_observations"], 0)
        bear_key = f"{bear_trade['regime_direction']}|{bear_trade['regime_volatility']}"
        bull_key = f"{bull_trade['regime_direction']}|{bull_trade['regime_volatility']}"
        self.assertGreater(artifact["result"]["regime_evidence"]["by_regime"][bear_key]["long_round_trips"], 0)
        self.assertGreater(artifact["result"]["regime_evidence"]["by_regime"][bull_key]["short_round_trips"], 0)
        self.assertEqual(artifact["paper_effect"], "none")
        self.assertEqual(artifact["live_effect"], "none")


if __name__ == "__main__":
    unittest.main()
