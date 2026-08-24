import importlib.util
import hashlib
import json
import tempfile
import unittest
from argparse import Namespace
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "backtest.py"
SPEC = importlib.util.spec_from_file_location(
    "large_holder_exit_diffusion_backtest_cli",
    MODULE_PATH,
)
BACKTEST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BACKTEST)


def frozen_candidate() -> dict:
    return {
        "candidate_schema_version": 5,
        "stage": "idea",
        "engine_id": "tx-taiwan-large-holder-exit-diffusion-multiday",
        "market": {"product": "TX"},
        "parameters": {
            "source_product": "TAIWAN-FOUR-DIGIT-LARGE-HOLDER-SHARE",
            "large_holder_threshold_shares": 400000,
            "per_stock_exit_threshold_percentage_points": 0.5,
            "minimum_cross_sectional_security_count": 500,
            "minimum_report_gap_calendar_days": 5,
            "maximum_report_gap_calendar_days": 10,
            "reference_observations": 52,
            "minimum_prior_observations": 26,
            "upper_percentile": 0.8,
            "availability_embargo_calendar_days": 2,
            "maximum_holding_trading_days": 10,
            "minimum_trading_days_to_expiry": 11,
        },
        "regime_spec": {
            "id": "tx-daily-two-dimensional",
            "version": "1.0.0",
            "path": "rules/market-regime/tx-daily-1.0.0.yaml",
        },
        "regime_eligibility": {
            "applicable": [
                {
                    "direction": "Bear",
                    "volatility": ["Low", "Normal", "High"],
                    "allowed_positions": ["short"],
                }
            ]
        },
        "research_coverage": {
            "minimum_eligible_regime_observations": 30,
            "minimum_recent_oos_2_round_trips": 8,
        },
    }


def frozen_config() -> dict:
    return {
        "product": "TX",
        "session": "cross_session_multi_day",
        "start_date": "2010-01-29",
        "end_date": "2025-08-08",
        "evaluation_start_date": "2010-01-29",
        "evaluation_end_date": "2025-08-08",
        "recent_oos_windows": [
            {"name": "recent_oos_2", "start": "2022-01-07", "end": "2025-08-08"}
        ],
        "large_holder_drop_percentage_points": 0.5,
        "minimum_cross_sectional_security_count": 500,
        "minimum_report_gap_calendar_days": 5,
        "maximum_report_gap_calendar_days": 10,
        "reference_observations": 52,
        "minimum_prior_observations": 26,
        "upper_percentile": 0.8,
        "availability_embargo_calendar_days": 2,
        "maximum_holding_trading_days": 10,
        "minimum_trading_days_to_expiry": 11,
    }


class LargeHolderExitDiffusionCoverageCliTests(unittest.TestCase):
    def test_public_run_is_fail_closed_after_coverage_gate_failure(self) -> None:
        subject = {"engine_id": "tx-taiwan-large-holder-exit-diffusion-multiday"}
        with patch.object(
            BACKTEST,
            "load_run_subject",
            return_value=(
                subject,
                Path("hypothesis.yaml"),
                "hypothesis-hash",
                "large-holder-exit-diffusion",
                "0.1.0",
                "research_hypothesis",
            ),
        ):
            with self.assertRaises(BACKTEST.CliError) as error:
                BACKTEST.command_run(
                    Namespace(
                        strategy=None,
                        version=None,
                        hypothesis_file="hypothesis.yaml",
                        data="TX",
                        config="unused-after-coverage-gate.yaml",
                    )
                )
        self.assertEqual(error.exception.error_code, "strategy_unsupported")

    def test_public_coverage_routes_to_large_holder_research_engine(self) -> None:
        candidate = {
            "candidate_schema_version": 5,
            "stage": "idea",
            "engine_id": "tx-taiwan-large-holder-exit-diffusion-multiday",
            "market": {"product": "TX"},
            "parameters": {
                "source_product": "TAIWAN-FOUR-DIGIT-LARGE-HOLDER-SHARE",
                "large_holder_threshold_shares": 400000,
                "per_stock_exit_threshold_percentage_points": 0.5,
                "minimum_cross_sectional_security_count": 500,
                "minimum_report_gap_calendar_days": 5,
                "maximum_report_gap_calendar_days": 10,
                "reference_observations": 52,
                "minimum_prior_observations": 26,
                "upper_percentile": 0.8,
                "availability_embargo_calendar_days": 2,
                "maximum_holding_trading_days": 10,
                "minimum_trading_days_to_expiry": 11,
            },
            "regime_spec": {
                "id": "tx-daily-two-dimensional",
                "version": "1.0.0",
                "path": "rules/market-regime/tx-daily-1.0.0.yaml",
            },
            "regime_eligibility": {
                "applicable": [
                    {
                        "direction": "Bear",
                        "volatility": ["Low", "Normal", "High"],
                        "allowed_positions": ["short"],
                    }
                ]
            },
            "research_coverage": {
                "minimum_eligible_regime_observations": 30,
                "minimum_recent_oos_2_round_trips": 8,
            },
        }
        config = {
            "product": "TX",
            "session": "cross_session_multi_day",
            "start_date": "2010-01-29",
            "end_date": "2025-08-08",
            "evaluation_start_date": "2010-01-29",
            "evaluation_end_date": "2025-08-08",
            "recent_oos_windows": [
                {
                    "name": "recent_oos_2",
                    "start": "2022-01-07",
                    "end": "2025-08-08",
                }
            ],
            "large_holder_drop_percentage_points": 0.5,
            "minimum_cross_sectional_security_count": 500,
            "minimum_report_gap_calendar_days": 5,
            "maximum_report_gap_calendar_days": 10,
            "reference_observations": 52,
            "minimum_prior_observations": 26,
            "upper_percentile": 0.8,
            "availability_embargo_calendar_days": 2,
            "maximum_holding_trading_days": 10,
            "minimum_trading_days_to_expiry": 11,
        }

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            candidate_path = root / "candidate.yaml"
            config_path = root / "config.yaml"
            large_holder_root = root / "large-holder"
            large_holder_root.mkdir()

            def fake_load_yaml(path, _label):
                if path == "candidate.yaml":
                    return candidate, candidate_path, "candidate-hash"
                return config, config_path, "config-hash"

            with (
                patch.object(BACKTEST, "load_yaml", side_effect=fake_load_yaml),
                patch.object(
                    BACKTEST,
                    "load_regime_spec",
                    return_value=(
                        {"regime_spec_id": "tx-daily-two-dimensional", "version": "1.0.0"},
                        root / "regime.yaml",
                        "regime-hash",
                    ),
                ),
                patch.object(
                    BACKTEST,
                    "load_product_spec",
                    return_value=(
                        {"product": "TX", "point_value_twd": 200},
                        root / "product.json",
                        "product-hash",
                    ),
                ),
                patch.object(BACKTEST, "validate_product_alignment", return_value=None),
                patch.object(
                    BACKTEST,
                    "load_market",
                    return_value=([], [{"type": "market_manifest", "sha256": "a" * 64}]),
                ),
                patch.object(BACKTEST, "front_series", return_value=[]),
                patch.object(
                    BACKTEST,
                    "TAIWAN_LARGE_HOLDER_SHARE_ROOT",
                    large_holder_root,
                    create=True,
                ),
            ):
                with self.assertRaises(BACKTEST.CliError) as error:
                    BACKTEST.command_coverage(
                        Namespace(
                            candidate="candidate.yaml",
                            data="TX",
                            config="config.yaml",
                            output="workspace/research/cycles/test/coverage.json",
                        )
                    )

        self.assertEqual(error.exception.error_code, "large_holder_market_missing")

    def test_public_coverage_binds_verified_immutable_large_holder_snapshot(self) -> None:
        candidate = frozen_candidate()
        config = frozen_config()
        config.update(
            {
                "start_date": "2024-01-05",
                "end_date": "2024-01-05",
                "evaluation_start_date": "2024-01-05",
                "evaluation_end_date": "2024-01-05",
            }
        )

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            market_root = root / "large-holder"
            market_root.mkdir()
            data_path = market_root / "2024-01-05.jsonl"
            rows = [
                {
                    "date": "2024-01-05",
                    "decision_usable_from": "after_two_calendar_days_then_next_complete_tx_observation",
                    "distribution_adjustment_percent": 0.0,
                    "holding_category_count": 15,
                    "large_holder_percent": 60.0,
                    "large_holder_threshold_shares": 400000,
                    "market": "TAIWAN_MIXED",
                    "observation_status": "complete",
                    "scope": "numeric_four_digit_large_holder_share",
                    "stock_id": "1101",
                }
            ]
            data_path.write_text(
                "\n".join(json.dumps(row, sort_keys=True) for row in rows) + "\n",
                encoding="utf-8",
            )
            data_hash = hashlib.sha256(data_path.read_bytes()).hexdigest()
            manifest_path = market_root / "2024-01-05.manifest.json"
            manifest = {
                "source": "finmind",
                "dataset": "TaiwanStockHoldingSharesPerLargeHolderShare",
                "product": "TAIWAN-FOUR-DIGIT-LARGE-HOLDER-SHARE",
                "requested_start": "2024-01-05",
                "requested_end": "2024-01-05",
                "record_count": 1,
                "data_path": str(data_path),
                "sha256": data_hash,
                "immutable": True,
                "read_only": True,
                "order_effect": "none",
                "paper_effect": "none",
                "live_effect": "none",
                "signal_scope": "numeric_four_digit_large_holder_share",
                "market_scope": "twse_tpex_emerging_and_tdr_mixed",
                "stock_id_pattern": "^[1-9][0-9]{3}$",
                "provider_dataset": "TaiwanStockHoldingSharesPer",
                "large_holder_threshold_shares": 400000,
                "included_category_rule": "normalized_lower_bound_greater_than_400000",
                "minimum_eligible_security_count": 100,
                "historical_market_membership_join": "forbidden",
                "decision_usable_from": "after_two_calendar_days_then_next_complete_tx_observation",
                "research_only": True,
                "qualification_eligible": False,
            }
            manifest_path.write_text(
                json.dumps(manifest, sort_keys=True),
                encoding="utf-8",
            )
            manifest_hash = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
            (market_root / "latest-index.json").write_text(
                json.dumps(
                    {
                        "source": "finmind",
                        "dataset": "TaiwanStockHoldingSharesPerLargeHolderShare",
                        "product": "TAIWAN-FOUR-DIGIT-LARGE-HOLDER-SHARE",
                        "snapshots": [
                            {
                                "requested_start": "2024-01-05",
                                "requested_end": "2024-01-05",
                                "manifest_path": str(manifest_path),
                                "manifest_sha256": manifest_hash,
                                "data_path": str(data_path),
                                "data_sha256": data_hash,
                            }
                        ],
                    },
                    sort_keys=True,
                ),
                encoding="utf-8",
            )

            def fake_load_yaml(path, _label):
                if path == "candidate.yaml":
                    return candidate, root / "candidate.yaml", "candidate-hash"
                return config, root / "config.yaml", "config-hash"

            with (
                patch.object(BACKTEST, "ROOT", root),
                patch.object(BACKTEST, "TAIWAN_LARGE_HOLDER_SHARE_ROOT", market_root),
                patch.object(BACKTEST, "load_yaml", side_effect=fake_load_yaml),
                patch.object(
                    BACKTEST,
                    "load_regime_spec",
                    return_value=(
                        {"regime_spec_id": "tx-daily-two-dimensional", "version": "1.0.0"},
                        root / "regime.yaml",
                        "regime-hash",
                    ),
                ),
                patch.object(
                    BACKTEST,
                    "load_product_spec",
                    return_value=(
                        {"product": "TX", "point_value_twd": 200},
                        root / "product.json",
                        "product-hash",
                    ),
                ),
                patch.object(BACKTEST, "validate_product_alignment", return_value=None),
                patch.object(
                    BACKTEST,
                    "load_market",
                    return_value=([], [{"type": "market_manifest", "sha256": "a" * 64}]),
                ),
                patch.object(BACKTEST, "front_series", return_value=[]),
                patch.object(BACKTEST, "term_structure_series", return_value=[]),
                patch.object(BACKTEST, "tag_regimes", return_value=[]),
                patch.object(BACKTEST, "apply_contract_expiry_calendar", return_value=None),
            ):
                payload, exit_code = BACKTEST.command_coverage(
                    Namespace(
                        candidate="candidate.yaml",
                        data="TX",
                        config="config.yaml",
                        output="workspace/research/cycles/test/coverage.json",
                    )
                )
                data_path.write_text(
                    data_path.read_text(encoding="utf-8") + "{}\n",
                    encoding="utf-8",
                )
                with self.assertRaises(BACKTEST.CliError) as error:
                    BACKTEST.command_coverage(
                        Namespace(
                            candidate="candidate.yaml",
                            data="TX",
                            config="config.yaml",
                            output="workspace/research/cycles/test/tampered.json",
                        )
                    )
                self.assertEqual(error.exception.error_code, "large_holder_integrity_failed")

        self.assertEqual(exit_code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_insufficient")
        self.assertIn(data_hash, {item["sha256"] for item in payload["evidence"]})
        self.assertFalse(payload["data"]["backtest_executed"])

    def test_public_coverage_counts_complete_nonoverlapping_bear_round_trips(self) -> None:
        candidate = frozen_candidate()
        config = frozen_config()
        report_dates = [date(2021, 1, 8) + timedelta(days=7 * index) for index in range(100)]
        config.update(
            {
                "start_date": report_dates[0].isoformat(),
                "end_date": report_dates[-1].isoformat(),
                "evaluation_start_date": report_dates[0].isoformat(),
                "evaluation_end_date": report_dates[-1].isoformat(),
                "recent_oos_windows": [
                    {
                        "name": "recent_oos_2",
                        "start": report_dates[0].isoformat(),
                        "end": report_dates[-1].isoformat(),
                    }
                ],
            }
        )
        weekly_rows = []
        for report_index, report_day in enumerate(report_dates):
            for security_index in range(500):
                weekly_rows.append(
                    {
                        "date": report_day.isoformat(),
                        "stock_id": f"{1000 + security_index:04d}",
                        "large_holder_percent": (
                            79.0 if report_index % 2 == 1 and security_index < 250 else 80.0
                        ),
                    }
                )
        daily_dates = []
        current = report_dates[0]
        while current <= report_dates[-1]:
            if current.weekday() < 5:
                daily_dates.append(current)
            current += timedelta(days=1)
        daily_series = [
            {
                "date": trading_day.isoformat(),
                "contract": "202612",
                "near_contract": "202612",
                "close": 100.0,
                "close_by_contract": {"202612": 100.0},
                "trading_days_to_last_trading_day": 100,
            }
            for trading_day in daily_dates
        ]
        bear_tags = [
            {"direction": "Bear", "volatility": "Normal"}
            for _ in daily_dates
        ]

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)

            def fake_load_yaml(path, _label):
                if path == "candidate.yaml":
                    return candidate, root / "candidate.yaml", "candidate-hash"
                return config, root / "config.yaml", "config-hash"

            with (
                patch.object(BACKTEST, "ROOT", root),
                patch.object(BACKTEST, "load_yaml", side_effect=fake_load_yaml),
                patch.object(
                    BACKTEST,
                    "load_regime_spec",
                    return_value=(
                        {"regime_spec_id": "tx-daily-two-dimensional", "version": "1.0.0"},
                        root / "regime.yaml",
                        "regime-hash",
                    ),
                ),
                patch.object(
                    BACKTEST,
                    "load_product_spec",
                    return_value=(
                        {"product": "TX", "point_value_twd": 200},
                        root / "product.json",
                        "product-hash",
                    ),
                ),
                patch.object(BACKTEST, "validate_product_alignment", return_value=None),
                patch.object(
                    BACKTEST,
                    "load_market",
                    return_value=([], [{"type": "market_manifest", "sha256": "a" * 64}]),
                ),
                patch.object(BACKTEST, "front_series", return_value=daily_series),
                patch.object(BACKTEST, "term_structure_series", return_value=daily_series),
                patch.object(BACKTEST, "tag_regimes", return_value=bear_tags),
                patch.object(BACKTEST, "apply_contract_expiry_calendar", return_value=None),
                patch.object(
                    BACKTEST,
                    "load_taiwan_large_holder_share",
                    return_value=(
                        weekly_rows,
                        [{"type": "market_manifest", "sha256": "b" * 64}],
                    ),
                ),
            ):
                payload, exit_code = BACKTEST.command_coverage(
                    Namespace(
                        candidate="candidate.yaml",
                        data="TX",
                        config="config.yaml",
                        output="workspace/research/cycles/test/coverage.json",
                    )
                )

        coverage = payload["data"]["coverage"]
        self.assertEqual(exit_code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        self.assertEqual(coverage["complete_round_trips"], 36)
        self.assertEqual(coverage["recent_oos_2_round_trips"], 36)
        self.assertEqual(coverage["eligible_short_events"], 36)
        self.assertEqual(coverage["eligible_long_events"], 0)
        self.assertEqual(coverage["overlapping_entry_attempts"], 0)
        self.assertEqual(coverage["failed_gates"], [])
        self.assertFalse(payload["data"]["backtest_executed"])


if __name__ == "__main__":
    unittest.main()
