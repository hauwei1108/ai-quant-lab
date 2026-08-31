from datetime import date, timedelta
from argparse import Namespace
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import yaml

from tools.backtest.lib.txo_oi_center_migration import (
    evaluate_txo_oi_center_migration_coverage,
    evaluate_txo_oi_center_migration_intraday,
)


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "backtest.py"
SPEC = importlib.util.spec_from_file_location("txo_center_migration_backtest_cli", MODULE_PATH)
BACKTEST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BACKTEST)


def option_chain(day: date, contract: str, center: int) -> list[dict]:
    rows = []
    for offset in range(-5, 5):
        strike = center + offset * 50
        weight = 100 - abs(offset) * 5
        rows.extend(
            [
                {"date": day.isoformat(), "contract_date": contract, "strike_price": strike, "call_put": "call", "open_interest": weight},
                {"date": day.isoformat(), "contract_date": contract, "strike_price": strike, "call_put": "put", "open_interest": weight},
            ]
        )
    return rows


def market_day(day: date, contract: str = "202609") -> dict:
    return {
        "date": day.isoformat(), "contract": contract, "open": 20000,
        "high": 20200, "low": 19900, "close": 20100,
        "trading_days_to_last_trading_day": 10,
    }


def parameters() -> dict:
    return {
        "expiry_calendar_days": {"minimum": 5, "maximum": 60},
        "minimum_distinct_paired_strikes": 10,
        "minimum_absolute_migration_fraction": 0.0025,
        "maximum_center_observation_calendar_gap_days": 4,
        "minimum_trading_days_to_expiry": 3,
        "maximum_execution_calendar_gap_days": 4,
    }


class TxoOiCenterMigrationTests(unittest.TestCase):
    def test_original_pending_hypothesis_cannot_bypass_reassessment_wrapper(self):
        root = Path(__file__).resolve().parents[3]
        candidate_path = root / "workspace/research/cycles/research-20260831-txo-oi-center-migration/candidates/txo-oi-center-migration-regime-continuation-0.1.0.yaml"
        candidate, _, _ = BACKTEST.load_yaml(str(candidate_path), "Research Candidate")
        profile = BACKTEST.research_coverage_profile(candidate)
        self.assertEqual(
            profile["engine_id"],
            "txo-oi-center-migration-regime-continuation-intraday",
        )
        self.assertEqual(profile["parameters"]["minimum_absolute_migration_fraction"], 0.0025)

        original_hypothesis = root / "workspace/research/cycles/research-20260831-txo-oi-center-migration/hypotheses/txo-oi-center-migration-regime-continuation-0.1.0.yaml"
        with self.assertRaises(BACKTEST.CliError) as error:
            BACKTEST.command_run(
                Namespace(
                    strategy=None,
                    version=None,
                    hypothesis_file=str(original_hypothesis),
                    data="TX",
                    config="never-loaded.yaml",
                )
            )
        self.assertEqual(error.exception.error_code, "research_hypothesis_invalid")

    def test_reassessment_binding_accepts_only_original_97_event_coverage(self):
        root = Path(__file__).resolve().parents[3]
        cycle = root / "workspace/research/cycles/research-20260831-rejected-strategy-reassessment"
        hypothesis, hypothesis_path, hypothesis_hash = BACKTEST.load_yaml(
            str(cycle / "hypotheses/txo-oi-center-migration-exploratory-reassessment-0.1.0.yaml"),
            "Research Hypothesis",
        )
        config, _, _ = BACKTEST.load_yaml(
            str(cycle / "configs/txo-oi-center-baseline.yaml"),
            "Backtest Config",
        )

        binding, evidence = BACKTEST.load_txo_oi_center_migration_coverage_binding(
            hypothesis,
            hypothesis_path,
            hypothesis_hash,
            config,
        )

        self.assertEqual(binding["decision"], "coverage_insufficient")
        self.assertEqual(binding["evidence_use"], "exploratory_performance_screen_only")
        self.assertEqual(binding["eligible_total_events"], 97)
        self.assertEqual(binding["eligible_long_events"], 66)
        self.assertEqual(binding["eligible_short_events"], 31)
        self.assertEqual(len(evidence), 4)

    def test_exploratory_performance_applies_frozen_stop_and_cost(self):
        root = Path(__file__).resolve().parents[3]
        cycle = root / "workspace/research/cycles/research-20260831-rejected-strategy-reassessment"
        hypothesis, _, _ = BACKTEST.load_yaml(
            str(cycle / "hypotheses/txo-oi-center-migration-exploratory-reassessment-0.1.0.yaml"),
            "Research Hypothesis",
        )
        config, _, _ = BACKTEST.load_yaml(
            str(cycle / "configs/txo-oi-center-baseline.yaml"),
            "Backtest Config",
        )
        events = []
        for index in range(97):
            long_trade = index < 66
            entry_date = "2020-01-02" if index < 57 else "2024-01-03"
            events.append(
                {
                    "signal_date": "2020-01-01" if index < 57 else "2024-01-02",
                    "entry_date": entry_date,
                    "exit_date": entry_date,
                    "contract": "202401",
                    "direction": "long" if long_trade else "short",
                    "regime_direction": "Bull" if long_trade else "Bear",
                    "regime_volatility": "Normal",
                    "option_contract": "202401",
                    "previous_weighted_center": 20000.0,
                    "current_weighted_center": 20100.0 if long_trade else 19900.0,
                    "normalized_migration": 0.005 if long_trade else -0.005,
                    "entry_price": 20000.0,
                    "execution_high": 20100.0,
                    "execution_low": 19500.0 if index == 0 else 19900.0,
                    "execution_close": 20000.0,
                }
            )
        reproduced_coverage = {
            "eligible_regime_observations": 97,
            "eligible_long_events": 66,
            "eligible_short_events": 31,
            "recent_window_event_counts": {"recent_oos_1": 57, "recent_oos_2": 40},
            "_eligible_events": events,
        }
        with patch(
            "tools.backtest.lib.txo_oi_center_migration.evaluate_txo_oi_center_migration_coverage",
            return_value=reproduced_coverage,
        ):
            result = evaluate_txo_oi_center_migration_intraday(
                [],
                [],
                [],
                [],
                config,
                hypothesis,
            )

        self.assertEqual(result["metrics"]["round_trips"], 97)
        self.assertEqual(result["metrics"]["long_round_trips"], 66)
        self.assertEqual(result["metrics"]["short_round_trips"], 31)
        self.assertEqual(result["metrics"]["protective_stop_triggers"], 1)
        self.assertEqual(result["metrics"]["gross_pnl_points"], -380.0)
        self.assertEqual(result["metrics"]["net_pnl_points"], -1544.0)
        self.assertEqual(result["integrity"]["post_sealed_history_observations_used"], 0)

    def test_bull_up_center_counts_long_without_performance(self):
        days = [date(2026, 8, 3) + timedelta(days=index) for index in range(3)]
        series = [market_day(day) for day in days]
        tags = [
            {"direction": "Bear", "volatility": "Normal"},
            {"direction": "Bull", "volatility": "Normal"},
            {"direction": "Bear", "volatility": "Normal"},
        ]
        curve = [
            {"date": day.isoformat(), "settlement_by_contract": {"202609": 20000}}
            for day in days
        ]
        options = option_chain(days[0], "202609", 20000) + option_chain(days[1], "202609", 20100)
        result = evaluate_txo_oi_center_migration_coverage(
            series=series, regime_tags=tags, futures_curve=curve, option_rows=options,
            parameters=parameters(), evaluation_start=days[0], evaluation_end=days[-1],
            recent_windows=[], minimum_recent_window_events={},
        )
        self.assertEqual(result["eligible_long_events"], 1)
        self.assertEqual(result["eligible_short_events"], 0)
        self.assertFalse(result["performance_metrics_calculated"])
        self.assertFalse(result["signal_generated"])

    def test_final_holdout_access_is_rejected_before_market_loading(self):
        root = Path(__file__).resolve().parents[3]
        candidate_path = root / "workspace/research/cycles/research-20260831-txo-oi-center-migration/candidates/txo-oi-center-migration-regime-continuation-0.1.0.yaml"
        config_path = root / "workspace/research/cycles/research-20260831-txo-oi-center-migration/configs/pre-holdout-coverage.yaml"
        config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        config["end_date"] = "2025-08-20"
        config["evaluation_end_date"] = "2025-08-20"
        with tempfile.TemporaryDirectory() as temporary:
            modified = Path(temporary) / "config.yaml"
            modified.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
            with self.assertRaises(BACKTEST.CliError) as error:
                BACKTEST.command_coverage(
                    Namespace(
                        candidate=str(candidate_path),
                        data="TX",
                        config=str(modified),
                        output=str(Path(temporary) / "coverage.json"),
                    )
                )
        self.assertEqual(error.exception.error_code, "research_coverage_holdout_forbidden")

    def test_bear_down_center_counts_short(self):
        days = [date(2026, 8, 3) + timedelta(days=index) for index in range(3)]
        series = [market_day(day) for day in days]
        tags = [{"direction": "Bear", "volatility": "High"} for _ in days]
        curve = [{"date": day.isoformat(), "close_by_contract": {"202609": 20000}} for day in days]
        options = option_chain(days[0], "202609", 20100) + option_chain(days[1], "202609", 20000)
        result = evaluate_txo_oi_center_migration_coverage(
            series=series, regime_tags=tags, futures_curve=curve, option_rows=options,
            parameters=parameters(), evaluation_start=days[0], evaluation_end=days[-1],
            recent_windows=[], minimum_recent_window_events={},
        )
        self.assertEqual(result["eligible_short_events"], 1)

    def test_sideway_or_opposite_regime_is_cash(self):
        days = [date(2026, 8, 3) + timedelta(days=index) for index in range(3)]
        series = [market_day(day) for day in days]
        tags = [{"direction": "Sideway", "volatility": "Normal"} for _ in days]
        curve = [{"date": day.isoformat(), "settlement_by_contract": {"202609": 20000}} for day in days]
        options = option_chain(days[0], "202609", 20000) + option_chain(days[1], "202609", 20100)
        result = evaluate_txo_oi_center_migration_coverage(
            series=series, regime_tags=tags, futures_curve=curve, option_rows=options,
            parameters=parameters(), evaluation_start=days[0], evaluation_end=days[-1],
            recent_windows=[], minimum_recent_window_events={},
        )
        self.assertEqual(result["eligible_regime_observations"], 0)
        self.assertEqual(result["regime_mismatch_cash_observations"], 1)

    def test_contract_change_cannot_form_migration(self):
        days = [date(2026, 8, 3) + timedelta(days=index) for index in range(3)]
        series = [market_day(days[0], "202609"), market_day(days[1], "202610"), market_day(days[2], "202610")]
        tags = [{"direction": "Bull", "volatility": "Normal"} for _ in days]
        curve = [
            {"date": days[0].isoformat(), "settlement_by_contract": {"202609": 20000}},
            {"date": days[1].isoformat(), "settlement_by_contract": {"202610": 20000}},
            {"date": days[2].isoformat(), "settlement_by_contract": {"202610": 20000}},
        ]
        options = option_chain(days[0], "202609", 20000) + option_chain(days[1], "202610", 20100)
        result = evaluate_txo_oi_center_migration_coverage(
            series=series, regime_tags=tags, futures_curve=curve, option_rows=options,
            parameters=parameters(), evaluation_start=days[0], evaluation_end=days[-1],
            recent_windows=[], minimum_recent_window_events={},
        )
        self.assertEqual(result["same_contract_migration_ready_observations"], 0)
        self.assertEqual(result["eligible_regime_observations"], 0)


if __name__ == "__main__":
    unittest.main()
