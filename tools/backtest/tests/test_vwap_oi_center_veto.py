from argparse import Namespace
from datetime import date, datetime, timedelta
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.backtest.lib.vwap_oi_center_veto import (
    evaluate_vwap_oi_center_veto_coverage,
)


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "backtest.py"
SPEC = importlib.util.spec_from_file_location("vwap_oi_center_veto_backtest_cli", MODULE_PATH)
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


def market_day(day: date, contract: str = "202101") -> dict:
    return {
        "date": day.isoformat(),
        "contract": contract,
        "open": 20000,
        "close": 20000,
        "trading_days_to_last_trading_day": 10,
    }


def minute_day(day: date) -> dict:
    start = datetime.combine(day, datetime.min.time(), tzinfo=BACKTEST.TAIPEI).replace(hour=8, minute=46)
    bars = []
    for index in range(300):
        close = 20100.0 if index == 29 else 20000.0
        bars.append(
            {
                "timestamp": (start + timedelta(minutes=index)).isoformat(),
                "open": 20000.0,
                "high": max(20000.0, close),
                "low": min(20000.0, close),
                "close": close,
                "volume": 1.0,
            }
        )
    return {"date": day.isoformat(), "contract": "TXFR1", "bars": bars}


def parameters() -> dict:
    return {
        "base_signal": {
            "specialist": "bull_long",
            "observation_start_timestamp": "08:46",
            "observation_end_timestamp": "09:15",
            "required_complete_bars": 30,
            "bar_price_formula": "typical_price_hlc3",
            "weighting_field": "volume",
            "comparison": "close_strictly_above_vwap",
            "entry_timestamp": "09:16",
            "exit_timestamp": "13:45",
        },
        "oi_veto": {
            "source_day": "prior_complete_day",
            "option_session": "position",
            "monthly_contract_only": True,
            "expiry_calendar_days": {"minimum": 5, "maximum": 20},
            "require_call_and_put_same_strike": True,
            "minimum_distinct_paired_strikes": 10,
            "combined_open_interest_formula": "call_open_interest_plus_put_open_interest",
            "weighted_center_formula": "sum_strike_times_combined_oi_divided_by_sum_combined_oi",
            "center_comparison": "consecutive_complete_same_option_contract",
            "maximum_center_observation_calendar_gap_days": 4,
            "minimum_trading_days_to_expiry": 3,
            "maximum_execution_calendar_gap_days": 4,
            "normalization": "current_center_minus_previous_center_divided_by_current_tx_settlement",
            "veto_when_migration_at_or_below": -0.0025,
            "valid_non_veto_migration_result": "retain_base_long",
            "missing_or_ambiguous_observation_result": "cash",
        },
    }


class VwapOiCenterVetoTests(unittest.TestCase):
    def test_health_exposes_veto_engine_as_coverage_only(self):
        payload, code = BACKTEST.command_health(Namespace())

        self.assertEqual(code, 0)
        self.assertTrue(
            payload["data"]["research_regime_coverage_precheck"][
                "vwap_oi_center_veto_exact_event_count"
            ]
        )
        self.assertIn(
            "tx-bull-opening-vwap-oi-center-downward-veto-intraday",
            payload["data"]["coverage_only_engines"],
        )
        self.assertNotIn(
            "tx-bull-opening-vwap-oi-center-downward-veto-intraday",
            payload["data"]["supported_strategies"],
        )

    def test_frozen_candidate_is_coverage_only(self):
        root = Path(__file__).resolve().parents[3]
        candidate_path = root / "workspace/research/cycles/research-20260831-vwap-oi-center-veto/candidates/tx-bull-opening-vwap-oi-center-downward-veto-0.1.0.yaml"
        candidate, _, _ = BACKTEST.load_yaml(str(candidate_path), "Research Candidate")
        profile = BACKTEST.research_coverage_profile(candidate)

        self.assertEqual(profile["engine_id"], "tx-bull-opening-vwap-oi-center-downward-veto-intraday")
        self.assertEqual(profile["event_filter"]["minimum_vetoed_conflict_events"], 20)
        self.assertIn(profile["engine_id"], BACKTEST.COVERAGE_ONLY_ENGINES)
        self.assertNotIn(profile["engine_id"], BACKTEST.SUPPORTED_STRATEGIES)
        self.assertNotIn(profile["engine_id"], BACKTEST.RESEARCH_HYPOTHESIS_ENGINES)

        with patch.object(
            BACKTEST,
            "load_run_subject",
            return_value=(
                candidate,
                candidate_path,
                "candidate-hash",
                candidate["strategy_id"],
                candidate["version"],
                "research_hypothesis",
            ),
        ):
            with self.assertRaises(BACKTEST.CliError) as error:
                BACKTEST.command_run(
                    Namespace(
                        strategy=None,
                        version=None,
                        hypothesis_file=str(candidate_path),
                        data="TX",
                        config="never-loaded.yaml",
                    )
                )
        self.assertEqual(error.exception.error_code, "strategy_unsupported")

    def test_downward_prior_day_migration_vetoes_only_the_conflicting_long(self):
        days = [date(2021, 1, 4) + timedelta(days=index) for index in range(4)]
        series = [market_day(day) for day in days]
        regimes = [
            {"direction": "uncertain", "volatility": "uncertain"},
            {"direction": "uncertain", "volatility": "uncertain"},
            {"direction": "Bull", "volatility": "Normal"},
            {"direction": "Bull", "volatility": "Normal"},
        ]
        curve = [
            {"date": day.isoformat(), "settlement_by_contract": {"202101": 20000}}
            for day in days
        ]
        options = (
            option_chain(days[0], "202101", 20000)
            + option_chain(days[1], "202101", 20100)
            + option_chain(days[2], "202101", 19900)
        )

        result = evaluate_vwap_oi_center_veto_coverage(
            series=series,
            regime_tags=regimes,
            minute_days=[minute_day(days[2]), minute_day(days[3])],
            futures_curve=curve,
            option_rows=options,
            parameters=parameters(),
            evaluation_start=days[0],
            evaluation_end=days[-1],
            recent_windows=[{"name": "recent", "start": days[0].isoformat(), "end": days[-1].isoformat()}],
            minimum_recent_window_events={"recent": 1},
        )

        self.assertEqual(result["raw_bull_vwap_opportunities"], 2)
        self.assertEqual(result["valid_oi_filter_opportunities"], 2)
        self.assertEqual(result["eligible_long_events"], 1)
        self.assertEqual(result["vetoed_conflict_events"], 1)
        self.assertEqual(result["recent_window_event_counts"], {"recent": 1})
        self.assertEqual(result["recent_window_veto_counts"], {"recent": 1})
        self.assertEqual(result["future_option_observations_used"], 0)
        self.assertFalse(result["performance_metrics_calculated"])
        self.assertFalse(result["signal_generated"])

    def test_missing_filter_data_is_cash_not_an_unfiltered_long(self):
        days = [date(2021, 1, 4) + timedelta(days=index) for index in range(4)]
        result = evaluate_vwap_oi_center_veto_coverage(
            series=[market_day(day) for day in days],
            regime_tags=[
                {"direction": "uncertain", "volatility": "uncertain"},
                {"direction": "uncertain", "volatility": "uncertain"},
                {"direction": "Bull", "volatility": "Normal"},
                {"direction": "Bull", "volatility": "Normal"},
            ],
            minute_days=[minute_day(days[2]), minute_day(days[3])],
            futures_curve=[{"date": day.isoformat(), "settlement_by_contract": {"202101": 20000}} for day in days],
            option_rows=option_chain(days[0], "202101", 20000) + option_chain(days[1], "202101", 20100),
            parameters=parameters(),
            evaluation_start=days[0],
            evaluation_end=days[-1],
            recent_windows=[],
            minimum_recent_window_events={},
        )

        self.assertEqual(result["eligible_long_events"], 1)
        self.assertEqual(result["missing_or_invalid_oi_filter_cash_observations"], 1)
        self.assertEqual(result["vetoed_conflict_events"], 0)

    def test_public_coverage_cli_counts_vetoes_without_pnl_or_signal(self):
        repository = Path(__file__).resolve().parents[3]
        candidate_path = repository / "workspace/research/cycles/research-20260831-vwap-oi-center-veto/candidates/tx-bull-opening-vwap-oi-center-downward-veto-0.1.0.yaml"
        config_path = repository / "workspace/research/cycles/research-20260831-vwap-oi-center-veto/configs/pre-holdout-coverage.yaml"
        candidate, _, _ = BACKTEST.load_yaml(str(candidate_path), "Research Candidate")
        config, _, _ = BACKTEST.load_yaml(str(config_path), "Coverage Config")
        days = [date(2021, 1, 4) + timedelta(days=index) for index in range(4)]
        series = [market_day(day) for day in days]
        curve = [
            {"date": day.isoformat(), "settlement_by_contract": {"202101": 20000}}
            for day in days
        ]
        options = (
            option_chain(days[0], "202101", 20000)
            + option_chain(days[1], "202101", 20100)
            + option_chain(days[2], "202101", 19900)
        )
        with tempfile.TemporaryDirectory() as temporary:
            temporary_root = Path(temporary)
            output_path = "workspace/research/cycles/vwap-oi-veto/coverage.json"
            with (
                patch.object(BACKTEST, "ROOT", temporary_root),
                patch.object(
                    BACKTEST,
                    "load_yaml",
                    side_effect=lambda _path, label: (
                        (candidate, temporary_root / "candidate.yaml", "candidate-hash")
                        if label == "Research Candidate"
                        else (config, temporary_root / "config.yaml", "config-hash")
                    ),
                ),
                patch.object(
                    BACKTEST,
                    "load_regime_spec",
                    return_value=(
                        {"regime_spec_id": "tx-daily-two-dimensional", "version": "1.0.0"},
                        temporary_root / "regime.yaml",
                        "regime-hash",
                    ),
                ),
                patch.object(
                    BACKTEST,
                    "load_product_spec",
                    return_value=(
                        {"product": "TX", "point_value_twd": 200},
                        temporary_root / "product.json",
                        "product-hash",
                    ),
                ),
                patch.object(BACKTEST, "validate_product_alignment", return_value=None),
                patch.object(
                    BACKTEST,
                    "load_bounded_market_snapshot",
                    return_value=([], [{"type": "market_manifest", "sha256": "market-hash"}]),
                ),
                patch.object(BACKTEST, "front_series", return_value=series),
                patch.object(
                    BACKTEST,
                    "load_shioaji_minute_market",
                    return_value=(
                        [minute_day(days[2]), minute_day(days[3])],
                        [{"type": "minute_manifest", "sha256": "minute-hash"}],
                    ),
                ),
                patch.object(BACKTEST, "apply_contract_expiry_calendar", return_value=None),
                patch.object(BACKTEST, "term_structure_series", return_value=curve),
                patch.object(
                    BACKTEST,
                    "load_txo_option_daily",
                    return_value=(options, [{"type": "option_manifest", "sha256": "option-hash"}]),
                ),
                patch.object(
                    BACKTEST,
                    "tag_regimes",
                    return_value=[{"direction": "Bull", "volatility": "Normal"} for _ in days],
                ),
            ):
                payload, code = BACKTEST.command_coverage(
                    Namespace(
                        candidate="candidate.yaml",
                        data="TX",
                        config="config.yaml",
                        output=output_path,
                    )
                )

            artifact = json.loads(
                (temporary_root / output_path).read_text(encoding="utf-8")
            )
            self.assertEqual(code, 0)
            self.assertEqual(payload["data"]["decision"], "coverage_insufficient")
            self.assertEqual(payload["data"]["coverage"]["eligible_long_events"], 1)
            self.assertEqual(payload["data"]["coverage"]["vetoed_conflict_events"], 1)
            self.assertIn(
                "minimum_vetoed_conflict_events",
                payload["data"]["coverage"]["failed_gates"],
            )
            self.assertFalse(artifact["performance_metrics_calculated"])
            self.assertFalse(artifact["signal_generated"])
            serialized = json.dumps(artifact, sort_keys=True).lower()
            self.assertNotIn("net_pnl", serialized)
            self.assertNotIn("win_rate", serialized)
            self.assertNotIn("sharpe", serialized)


if __name__ == "__main__":
    unittest.main()
