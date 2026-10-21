from argparse import Namespace
from datetime import date, timedelta
import importlib.util
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.backtest.lib.implied_realized_regime import (
    evaluate_implied_realized_regime_coverage,
    evaluate_implied_realized_regime_diagnostic,
)


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "backtest.py"
SPEC = importlib.util.spec_from_file_location("implied_realized_backtest_cli", MODULE_PATH)
BACKTEST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BACKTEST)


def third_wednesday(year: int, month: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(2 - first.weekday()) % 7 + 14)


def add_months(day: date, offset: int) -> tuple[int, int]:
    value = day.year * 12 + day.month - 1 + offset
    return value // 12, value % 12 + 1


def eligible_contract(day: date) -> str:
    for offset in range(3):
        year, month = add_months(day, offset)
        days = (third_wednesday(year, month) - day).days
        if 15 <= days <= 45:
            return f"{year:04d}{month:02d}"
    raise AssertionError("test contract unavailable")


def frozen_parameters() -> dict:
    return {
        "option_expiry_calendar_days": {"minimum": 15, "maximum": 45},
        "maximum_absolute_atm_moneyness_error": 0.005,
        "minimum_option_open_interest_each_leg": 1,
        "realized_volatility_lookback_returns": 20,
        "realized_volatility_annualization_periods": 252,
        "tenor_scaling_calendar_basis_days": 365,
        "ratio_reference_observations": 252,
        "minimum_prior_ratio_observations": 126,
        "ratio_percentiles": {"low": 0.20, "high": 0.80},
        "percentile_method": "linear_interpolation",
        "maximum_outcome_calendar_gap_days": 4,
        "minimum_trading_days_to_expiry": 3,
    }


def synthetic_inputs() -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    days = []
    cursor = date(2024, 1, 2)
    while len(days) < 300:
        try:
            eligible_contract(cursor)
        except AssertionError:
            pass
        else:
            days.append(cursor)
        cursor += timedelta(days=1)
    series = []
    curves = []
    options = []
    for index, day in enumerate(days):
        prior_bucket = (index - 1) % 10
        if prior_bucket >= 8:
            day_open, day_high, day_low, day_close = 100.0, 106.0, 99.0, 105.0
        elif prior_bucket <= 1:
            day_open, day_high, day_low, day_close = 100.0, 101.5, 98.5, 100.1
        else:
            day_open, day_high, day_low, day_close = 100.0, 103.0, 98.0, 101.0 + math.sin(index) * 0.2
        contract = eligible_contract(day)
        series.append(
            {
                "date": day.isoformat(),
                "contract": contract,
                "open": day_open,
                "high": day_high,
                "low": day_low,
                "close": day_close,
                "trading_days_to_last_trading_day": 10,
            }
        )
        curves.append(
            {"date": day.isoformat(), "settlement_by_contract": {contract: 100.0}}
        )
        bucket = index % 10
        total_premium = 5.0 if bucket >= 8 else 1.0 if bucket <= 1 else 3.0
        for call_put in ("call", "put"):
            options.append(
                {
                    "date": day.isoformat(),
                    "contract_date": contract,
                    "strike_price": 100.0,
                    "call_put": call_put,
                    "settlement_price": total_premium / 2.0,
                    "open_interest": 100,
                }
            )
    windows = [
        {"name": "recent_oos_1", "start": days[0].isoformat(), "end": days[199].isoformat()},
        {"name": "recent_oos_2", "start": days[200].isoformat(), "end": days[-1].isoformat()},
    ]
    return series, curves, options, windows


class ImpliedRealizedRegimeTests(unittest.TestCase):
    def test_health_exposes_no_pnl_regime_research(self):
        payload, code = BACKTEST.command_health(Namespace())
        capability = payload["data"]["market_regime_research"]
        self.assertEqual(code, 0)
        self.assertTrue(capability["regime_coverage"])
        self.assertTrue(capability["regime_diagnostic"])
        self.assertFalse(capability["strategy_performance_metrics_calculated"])
        self.assertFalse(capability["strategy_signal_generated"])

    def test_parser_routes_new_no_pnl_commands(self):
        coverage = BACKTEST.build_parser().parse_args(
            ["regime-coverage", "--plan", "plan.yaml", "--output", "coverage.json"]
        )
        diagnostic = BACKTEST.build_parser().parse_args(
            ["regime-diagnostic", "--plan", "plan.yaml", "--coverage", "coverage.json", "--output", "diagnostic.json"]
        )
        self.assertIs(coverage.handler, BACKTEST.command_regime_coverage)
        self.assertIs(diagnostic.handler, BACKTEST.command_regime_diagnostic)

    def test_module_builds_dense_states_without_strategy_metrics(self):
        series, curves, options, windows = synthetic_inputs()
        coverage = evaluate_implied_realized_regime_coverage(
            series=series,
            futures_curve=curves,
            option_rows=options,
            parameters=frozen_parameters(),
            evaluation_start=date.fromisoformat(windows[0]["start"]),
            evaluation_end=date.fromisoformat(windows[-1]["end"]),
            recent_windows=windows,
        )
        self.assertGreater(coverage["ratio_ready_outcomes"], 100)
        self.assertGreater(coverage["state_outcome_counts"]["high"], 10)
        self.assertGreater(coverage["state_outcome_counts"]["low"], 10)
        self.assertFalse(coverage["outcome_metrics_calculated"])
        self.assertFalse(coverage["strategy_performance_metrics_calculated"])
        self.assertFalse(coverage["strategy_signal_generated"])

    def test_diagnostic_reports_market_behavior_without_pnl(self):
        series, curves, options, windows = synthetic_inputs()
        diagnostic = evaluate_implied_realized_regime_diagnostic(
            series=series,
            futures_curve=curves,
            option_rows=options,
            parameters=frozen_parameters(),
            evaluation_start=date.fromisoformat(windows[0]["start"]),
            evaluation_end=date.fromisoformat(windows[-1]["end"]),
            recent_windows=windows,
        )
        self.assertGreater(
            diagnostic["overall"]["high_minus_low_directional_efficiency"], 0
        )
        self.assertGreater(
            diagnostic["overall"]["high_divided_by_low_normalized_range"], 1
        )
        serialized = json.dumps(diagnostic, sort_keys=True).lower()
        self.assertNotIn("pnl", serialized)
        self.assertNotIn("win_rate", serialized)
        self.assertNotIn("sharpe", serialized)

    def test_actual_frozen_plan_loads_with_no_authority(self):
        root = Path(__file__).resolve().parents[3]
        plan = root / "workspace/research/cycles/research-20260831-txo-implied-realized-regime/research-plan.yaml"
        binding = BACKTEST.load_implied_realized_regime_plan(str(plan))
        self.assertEqual(binding["gates"]["minimum_ratio_ready_outcomes"], 1000)
        self.assertEqual(binding["parameters"]["ratio_percentiles"], {"low": 0.20, "high": 0.80})

    def test_diagnostic_rejects_insufficient_coverage_before_data_load(self):
        root = Path(__file__).resolve().parents[3]
        plan = root / "workspace/research/cycles/research-20260831-txo-implied-realized-regime/research-plan.yaml"
        binding = BACKTEST.load_implied_realized_regime_plan(str(plan))
        with tempfile.TemporaryDirectory() as temporary:
            temporary_root = Path(temporary)
            coverage_path = temporary_root / "workspace/research/cycles/test/coverage.json"
            coverage_path.parent.mkdir(parents=True)
            coverage_path.write_text(
                json.dumps(
                    {
                        "implied_realized_regime_coverage_schema_version": 1,
                        "decision": "coverage_insufficient",
                        "plan": {"sha256": binding["plan_hash"]},
                        "hypothesis": {"sha256": binding["hypothesis_hash"]},
                        "config": {"sha256": binding["config_hash"]},
                        "outcome_metrics_calculated": False,
                        "strategy_performance_metrics_calculated": False,
                        "strategy_signal_generated": False,
                    }
                ),
                encoding="utf-8",
            )
            with (
                patch.object(BACKTEST, "ROOT", temporary_root),
                patch.object(BACKTEST, "load_implied_realized_regime_data") as data_loader,
                self.assertRaises(BACKTEST.CliError) as error,
            ):
                BACKTEST.command_regime_diagnostic(
                    Namespace(
                        plan=str(plan),
                        coverage="workspace/research/cycles/test/coverage.json",
                        output="workspace/research/cycles/test/diagnostic.json",
                    )
                )
            self.assertEqual(error.exception.error_code, "implied_realized_regime_coverage_invalid")
            data_loader.assert_not_called()


if __name__ == "__main__":
    unittest.main()
