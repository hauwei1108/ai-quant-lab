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
        "date": day.isoformat(), "contract": contract, "open": 20000, "close": 20100,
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
    def test_frozen_candidate_profile_is_registered_but_run_is_forbidden(self):
        root = Path(__file__).resolve().parents[3]
        candidate_path = root / "workspace/research/cycles/research-20260831-txo-oi-center-migration/candidates/txo-oi-center-migration-regime-continuation-0.1.0.yaml"
        candidate, _, _ = BACKTEST.load_yaml(str(candidate_path), "Research Candidate")
        profile = BACKTEST.research_coverage_profile(candidate)
        self.assertEqual(
            profile["engine_id"],
            "txo-oi-center-migration-regime-continuation-intraday",
        )
        self.assertEqual(profile["parameters"]["minimum_absolute_migration_fraction"], 0.0025)

        with patch.object(
            BACKTEST,
            "load_run_subject",
            return_value=(candidate, candidate_path, "candidate-hash", candidate["strategy_id"], candidate["version"], "research_hypothesis"),
        ):
            with self.assertRaises(BACKTEST.CliError) as error:
                BACKTEST.command_run(
                    Namespace(
                        strategy=None,
                        version=None,
                        hypothesis_file="candidate.yaml",
                        data="TX",
                        config="never-loaded.yaml",
                    )
                )
        self.assertEqual(error.exception.error_code, "strategy_unsupported")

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
