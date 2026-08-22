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
SPEC = importlib.util.spec_from_file_location("twse_breadth_backtest_cli", MODULE_PATH)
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


class TwseBreadthCliTests(unittest.TestCase):
    def test_bounded_snapshot_selection_allows_only_non_trading_calendar_gaps(self) -> None:
        before_holiday = {"id": "before-holiday"}
        after_holiday = {"id": "after-holiday"}

        selected = BACKTEST.select_bounded_snapshot_ranges(
            [
                (date(2018, 1, 2), date(2018, 12, 28), before_holiday),
                (date(2019, 1, 2), date(2021, 12, 30), after_holiday),
            ],
            date(2018, 1, 2),
            date(2021, 12, 30),
            required_dates={date(2018, 12, 28), date(2019, 1, 2)},
        )

        self.assertEqual(
            [item[2]["id"] for item in selected],
            ["before-holiday", "after-holiday"],
        )

    def test_bounded_snapshot_selection_rejects_missing_required_trading_date(self) -> None:
        selected = BACKTEST.select_bounded_snapshot_ranges(
            [
                (date(2018, 1, 2), date(2018, 12, 28), {"id": "before-gap"}),
                (date(2019, 1, 2), date(2021, 12, 30), {"id": "after-gap"}),
            ],
            date(2018, 1, 2),
            date(2021, 12, 30),
            required_dates={
                date(2018, 12, 28),
                date(2018, 12, 31),
                date(2019, 1, 2),
            },
        )

        self.assertEqual(selected, [])

    def test_day_trading_breadth_loader_rejects_missing_required_trading_row(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data_path = root / "breadth.jsonl"
            data_path.write_text(
                json.dumps(
                    {
                        "date": "2019-01-02",
                        "market": "TAIWAN_MIXED",
                        "scope": "numeric_four_digit_day_trading_participation_breadth",
                        "day_trading_security_count": 100,
                        "positive_turnover_security_count": 500,
                        "day_trading_participation_breadth": 0.2,
                        "observation_status": "complete",
                        "decision_usable_from": "next_trading_day_only",
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            data_hash = BACKTEST.file_hash(data_path)
            manifest_path = root / "breadth.manifest.json"
            manifest_path.write_text(
                json.dumps(
                    {
                        "source": "finmind",
                        "dataset": "TaiwanStockDayTradingBreadth",
                        "product": "TAIWAN-DAY-TRADING-BREADTH",
                        "provider_dataset": "TaiwanStockDayTrading",
                        "breadth_scope": "numeric_four_digit_day_trading_participation_breadth",
                        "market_scope": "twse_tpex_emerging_and_tdr_mixed",
                        "stock_id_pattern": "^[1-9][0-9]{3}$",
                        "signal_field": "day_trading_participation_breadth",
                        "numerator": "positive_day_trading_four_digit_security_count",
                        "denominator_product": "TAIWAN-TOP10-TURNOVER-CONCENTRATION",
                        "denominator_field": "positive_turnover_security_count",
                        "minimum_day_trading_security_count": 100,
                        "minimum_positive_turnover_security_count": 500,
                        "historical_market_membership_join": "forbidden",
                        "decision_usable_from": "next_trading_day_only",
                        "exact_daily_finalization_time": "unknown",
                        "finalized_history_use": "exploratory_screening_only",
                        "qualification_eligible": False,
                        "research_only": True,
                        "immutable": True,
                        "read_only": True,
                        "order_effect": "none",
                        "paper_effect": "none",
                        "live_effect": "none",
                        "data_path": str(data_path),
                        "sha256": data_hash,
                    }
                ),
                encoding="utf-8",
            )
            snapshot = {
                "requested_start": "2019-01-02",
                "requested_end": "2019-01-03",
                "manifest_path": str(manifest_path),
                "manifest_sha256": BACKTEST.file_hash(manifest_path),
                "data_path": str(data_path),
                "data_sha256": data_hash,
            }
            (root / "latest-index.json").write_text(
                json.dumps(
                    {
                        "source": "finmind",
                        "dataset": "TaiwanStockDayTradingBreadth",
                        "product": "TAIWAN-DAY-TRADING-BREADTH",
                        "snapshots": [snapshot],
                    }
                ),
                encoding="utf-8",
            )
            original_root = BACKTEST.TAIWAN_DAY_TRADING_BREADTH_ROOT
            BACKTEST.TAIWAN_DAY_TRADING_BREADTH_ROOT = root
            try:
                with self.assertRaises(BACKTEST.CliError) as error:
                    BACKTEST.load_taiwan_day_trading_breadth(
                        date(2019, 1, 2),
                        date(2019, 1, 3),
                        required_dates={date(2019, 1, 2), date(2019, 1, 3)},
                    )
            finally:
                BACKTEST.TAIWAN_DAY_TRADING_BREADTH_ROOT = original_root

        self.assertEqual(
            error.exception.error_code,
            "day_trading_breadth_required_date_missing",
        )

    def test_intraday_return_dispersion_loader_combines_partitioned_trading_dates(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            snapshots = []
            for index, trading_day in enumerate((date(2019, 12, 31), date(2020, 1, 2))):
                data_path = root / f"dispersion-{index}.jsonl"
                data_path.write_text(
                    json.dumps(
                        {
                            "date": trading_day.isoformat(),
                            "market": "TAIWAN_MIXED",
                            "scope": "numeric_four_digit_intraday_return_dispersion",
                            "eligible_security_count": 500,
                            "cross_sectional_median_return": 0.001,
                            "intraday_return_mad": 0.01,
                            "observation_status": "complete",
                            "decision_usable_from": "next_trading_day_only",
                        }
                    )
                    + "\n",
                    encoding="utf-8",
                )
                data_hash = BACKTEST.file_hash(data_path)
                manifest_path = root / f"dispersion-{index}.manifest.json"
                manifest_path.write_text(
                    json.dumps(
                        {
                            "source": "finmind",
                            "dataset": "TaiwanStockPriceIntradayReturnDispersion",
                            "product": "TAIWAN-FOUR-DIGIT-INTRADAY-RETURN-DISPERSION",
                            "provider_dataset": "TaiwanStockPrice",
                            "dispersion_scope": "numeric_four_digit_intraday_return_dispersion",
                            "market_scope": "twse_tpex_emerging_and_tdr_mixed",
                            "stock_id_pattern": "^[1-9][0-9]{3}$",
                            "security_return": "close / open - 1",
                            "center_method": "cross_sectional_median",
                            "dispersion_method": "median_absolute_deviation",
                            "signal_field": "intraday_return_mad",
                            "minimum_eligible_security_count": 500,
                            "historical_market_membership_join": "forbidden",
                            "decision_usable_from": "next_trading_day_only",
                            "exact_daily_finalization_time": "unknown",
                            "finalized_history_use": "exploratory_screening_only",
                            "qualification_eligible": False,
                            "research_only": True,
                            "immutable": True,
                            "read_only": True,
                            "order_effect": "none",
                            "paper_effect": "none",
                            "live_effect": "none",
                            "data_path": str(data_path),
                            "sha256": data_hash,
                        }
                    ),
                    encoding="utf-8",
                )
                snapshots.append(
                    {
                        "requested_start": trading_day.isoformat(),
                        "requested_end": trading_day.isoformat(),
                        "manifest_path": str(manifest_path),
                        "manifest_sha256": BACKTEST.file_hash(manifest_path),
                        "data_path": str(data_path),
                        "data_sha256": data_hash,
                    }
                )
            (root / "latest-index.json").write_text(
                json.dumps(
                    {
                        "source": "finmind",
                        "dataset": "TaiwanStockPriceIntradayReturnDispersion",
                        "product": "TAIWAN-FOUR-DIGIT-INTRADAY-RETURN-DISPERSION",
                        "snapshots": snapshots,
                    }
                ),
                encoding="utf-8",
            )
            original_root = BACKTEST.TAIWAN_INTRADAY_RETURN_DISPERSION_ROOT
            BACKTEST.TAIWAN_INTRADAY_RETURN_DISPERSION_ROOT = root
            try:
                rows, evidence = BACKTEST.load_taiwan_intraday_return_dispersion(
                    date(2019, 12, 31),
                    date(2020, 1, 2),
                    required_dates={date(2019, 12, 31), date(2020, 1, 2)},
                )
            finally:
                BACKTEST.TAIWAN_INTRADAY_RETURN_DISPERSION_ROOT = original_root

        self.assertEqual([row["date"] for row in rows], ["2019-12-31", "2020-01-02"])
        self.assertEqual(len(evidence), 2)

    def test_bounded_snapshot_selection_ignores_nested_probe_ranges(self) -> None:
        annual_2015 = {"id": "2015"}
        annual_2016 = {"id": "2016"}
        nested_probe = {"id": "probe"}
        selected = BACKTEST.select_bounded_snapshot_ranges(
            [
                (date(2015, 1, 1), date(2015, 12, 31), annual_2015),
                (date(2016, 1, 1), date(2016, 12, 31), annual_2016),
                (date(2016, 1, 4), date(2016, 1, 4), nested_probe),
            ],
            date(2015, 1, 1),
            date(2016, 12, 31),
        )

        self.assertEqual([item[2]["id"] for item in selected], ["2015", "2016"])

    def test_loader_combines_contiguous_immutable_monthly_chunks(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            snapshots = []
            for index, (start_text, end_text) in enumerate(
                (("2016-01-31", "2016-01-31"), ("2016-02-01", "2016-02-01"))
            ):
                data_path = root / f"chunk-{index}.jsonl"
                row = {
                    "date": start_text,
                    "market": "TWSE",
                    "scope": "stocks",
                    "advances": 500,
                    "declines": 500,
                    "observation_status": "complete",
                    "decision_usable_from": "next_trading_day_only",
                }
                data_path.write_text(json.dumps(row) + "\n", encoding="utf-8")
                data_hash = BACKTEST.file_hash(data_path)
                manifest_path = root / f"chunk-{index}.manifest.json"
                manifest_path.write_text(
                    json.dumps(
                        {
                            "source": "twse",
                            "dataset": "MarketBreadth",
                            "product": "TWSE-BREADTH",
                            "breadth_scope": "stocks",
                            "decision_usable_from": "next_trading_day_only",
                            "qualification_eligible": False,
                            "research_only": True,
                            "immutable": True,
                            "read_only": True,
                            "order_effect": "none",
                            "paper_effect": "none",
                            "live_effect": "none",
                            "data_path": str(data_path),
                            "sha256": data_hash,
                        }
                    ),
                    encoding="utf-8",
                )
                snapshots.append(
                    {
                        "requested_start": start_text,
                        "requested_end": end_text,
                        "manifest_path": str(manifest_path),
                        "manifest_sha256": BACKTEST.file_hash(manifest_path),
                        "data_path": str(data_path),
                        "data_sha256": data_hash,
                    }
                )
            (root / "latest-index.json").write_text(
                json.dumps(
                    {
                        "source": "twse",
                        "dataset": "MarketBreadth",
                        "product": "TWSE-BREADTH",
                        "snapshots": snapshots,
                    }
                ),
                encoding="utf-8",
            )
            original_root = BACKTEST.TWSE_MARKET_BREADTH_ROOT
            BACKTEST.TWSE_MARKET_BREADTH_ROOT = root
            try:
                rows, evidence = BACKTEST.load_twse_market_breadth(
                    date(2016, 1, 31), date(2016, 2, 1)
                )
            finally:
                BACKTEST.TWSE_MARKET_BREADTH_ROOT = original_root

        self.assertEqual([row["date"] for row in rows], ["2016-01-31", "2016-02-01"])
        self.assertEqual(len(evidence), 2)

    def test_loader_accepts_only_explicit_finmind_four_digit_breadth_contract(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data_path = root / "breadth.jsonl"
            data_path.write_text(
                json.dumps(
                    {
                        "date": "2016-01-04",
                        "market": "TAIWAN_MIXED",
                        "scope": "numeric_four_digit_equity_like",
                        "advances": 298,
                        "declines": 1402,
                        "unchanged": 93,
                        "observation_status": "complete",
                        "decision_usable_from": "next_trading_day_only",
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            data_hash = BACKTEST.file_hash(data_path)
            manifest_path = root / "breadth.manifest.json"
            manifest_path.write_text(
                json.dumps(
                    {
                        "source": "finmind",
                        "dataset": "TaiwanStockPriceBreadth",
                        "product": "TAIWAN-FOUR-DIGIT-BREADTH",
                        "breadth_scope": "numeric_four_digit_equity_like",
                        "market_scope": "twse_tpex_emerging_and_tdr_mixed",
                        "stock_id_pattern": "^[1-9][0-9]{3}$",
                        "historical_market_membership_join": "forbidden",
                        "decision_usable_from": "next_trading_day_only",
                        "qualification_eligible": False,
                        "research_only": True,
                        "immutable": True,
                        "read_only": True,
                        "order_effect": "none",
                        "paper_effect": "none",
                        "live_effect": "none",
                        "data_path": str(data_path),
                        "sha256": data_hash,
                    }
                ),
                encoding="utf-8",
            )
            (root / "latest-index.json").write_text(
                json.dumps(
                    {
                        "source": "finmind",
                        "dataset": "TaiwanStockPriceBreadth",
                        "product": "TAIWAN-FOUR-DIGIT-BREADTH",
                        "snapshots": [
                            {
                                "requested_start": "2016-01-04",
                                "requested_end": "2016-01-04",
                                "manifest_path": str(manifest_path),
                                "manifest_sha256": BACKTEST.file_hash(manifest_path),
                                "data_path": str(data_path),
                                "data_sha256": data_hash,
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            original_root = BACKTEST.TAIWAN_FOUR_DIGIT_BREADTH_ROOT
            BACKTEST.TAIWAN_FOUR_DIGIT_BREADTH_ROOT = root
            try:
                rows, evidence = BACKTEST.load_taiwan_four_digit_breadth(
                    date(2016, 1, 4),
                    date(2016, 1, 4),
                )
            finally:
                BACKTEST.TAIWAN_FOUR_DIGIT_BREADTH_ROOT = original_root

        self.assertEqual(rows[0]["advances"], 298)
        self.assertEqual(len(evidence), 1)

    def test_frozen_divergence_reverses_weak_breadth_positive_tx_day(self) -> None:
        days = business_days(date(2016, 1, 4), 128)
        series = []
        breadth = []
        for index, trading_day in enumerate(days):
            close = 1010.0 if index == 126 else 980.0 if index == 127 else 1001.0
            series.append(
                {
                    "date": trading_day.isoformat(),
                    "contract": "201612",
                    "open": 1000.0,
                    "close": close,
                    "verified_last_trading_day": "2016-12-21",
                    "trading_days_to_last_trading_day": 100,
                }
            )
            breadth.append(
                {
                    "date": trading_day.isoformat(),
                    "market": "TWSE",
                    "scope": "stocks",
                    "advances": 100 if index == 126 else 500,
                    "declines": 900 if index == 126 else 500,
                    "observation_status": "complete",
                    "decision_usable_from": "next_trading_day_only",
                }
            )
        frozen = {
            "hypothesis_id": "twse-breadth-index-divergence-reversal",
            "parameters": {
                "breadth_scope": "stocks",
                "reference_observations": 252,
                "minimum_prior_observations": 126,
                "lower_percentile": 0.2,
                "upper_percentile": 0.8,
                "maximum_round_trips_per_day": 1,
                "end_of_day_flat": True,
                "minimum_trading_days_to_expiry": 3,
            },
        }
        config = {
            **frozen["parameters"],
            "evaluation_start_date": days[126].isoformat(),
            "evaluation_end_date": days[127].isoformat(),
            "cost_points_per_side": 6,
            "annualization_periods": 252,
            "point_value_twd": 200,
        }
        result = BACKTEST.evaluate_twse_breadth_intraday(series, breadth, config, frozen)

        self.assertEqual(result["metrics"]["round_trips"], 1)
        self.assertEqual(result["metrics"]["net_pnl_points"], 8.0)
        self.assertEqual(result["round_trip_log"][0]["direction"], "short")

    def test_mixed_four_digit_continuation_trades_only_regime_aligned_signal(self) -> None:
        days = business_days(date(2016, 1, 4), 128)
        series = []
        breadth = []
        regimes = []
        for index, trading_day in enumerate(days):
            close = 1010.0 if index == 126 else 1020.0 if index == 127 else 1001.0
            series.append(
                {
                    "date": trading_day.isoformat(),
                    "contract": "201612",
                    "open": 1000.0,
                    "close": close,
                    "verified_last_trading_day": "2016-12-21",
                    "trading_days_to_last_trading_day": 100,
                }
            )
            breadth.append(
                {
                    "date": trading_day.isoformat(),
                    "market": "TAIWAN_MIXED",
                    "scope": "numeric_four_digit_equity_like",
                    "advances": 900 if index == 126 else 500,
                    "declines": 100 if index == 126 else 500,
                    "observation_status": "complete",
                    "decision_usable_from": "next_trading_day_only",
                }
            )
            regimes.append(
                {
                    "date": trading_day.isoformat(),
                    "direction": "Bull" if index == 126 else "Sideway",
                    "volatility": "Normal",
                }
            )
        frozen = {
            "hypothesis_id": "taiwan-four-digit-breadth-regime-continuation",
            "parameters": {
                "breadth_scope": "taiwan_numeric_four_digit_equity_like",
                "stock_id_pattern": "^[1-9][0-9]{3}$",
                "reference_observations": 252,
                "minimum_prior_observations": 126,
                "lower_percentile": 0.2,
                "upper_percentile": 0.8,
                "regime_gate_enabled": True,
                "regime_attribution_lag": "prior_completed_day",
                "maximum_round_trips_per_day": 1,
                "end_of_day_flat": True,
                "minimum_trading_days_to_expiry": 3,
            },
        }
        config = {
            **frozen["parameters"],
            "evaluation_start_date": days[126].isoformat(),
            "evaluation_end_date": days[127].isoformat(),
            "cost_points_per_side": 6,
            "annualization_periods": 252,
            "point_value_twd": 200,
        }

        result = BACKTEST.evaluate_twse_breadth_intraday(
            series,
            breadth,
            config,
            frozen,
            regime_tags=regimes,
        )

        self.assertEqual(result["metrics"]["round_trips"], 1)
        self.assertEqual(result["metrics"]["net_pnl_points"], 8.0)
        self.assertEqual(result["round_trip_log"][0]["direction"], "long")
        self.assertEqual(result["integrity"]["forbidden_regime_exposures"], 0)

    def test_mixed_four_digit_divergence_reverses_only_sideway_low_normal(self) -> None:
        days = business_days(date(2016, 1, 4), 128)
        series = []
        breadth = []
        regimes = []
        for index, trading_day in enumerate(days):
            close = 1010.0 if index == 126 else 980.0 if index == 127 else 1001.0
            series.append(
                {
                    "date": trading_day.isoformat(),
                    "contract": "201612",
                    "open": 1000.0,
                    "close": close,
                    "verified_last_trading_day": "2016-12-21",
                    "trading_days_to_last_trading_day": 100,
                }
            )
            breadth.append(
                {
                    "date": trading_day.isoformat(),
                    "market": "TAIWAN_MIXED",
                    "scope": "numeric_four_digit_equity_like",
                    "advances": 100 if index == 126 else 500,
                    "declines": 900 if index == 126 else 500,
                    "observation_status": "complete",
                    "decision_usable_from": "next_trading_day_only",
                }
            )
            regimes.append(
                {
                    "date": trading_day.isoformat(),
                    "direction": "Sideway",
                    "volatility": "Normal",
                }
            )
        frozen = {
            "hypothesis_id": "taiwan-four-digit-breadth-sideway-divergence-reversal",
            "parameters": {
                "breadth_scope": "taiwan_numeric_four_digit_equity_like",
                "stock_id_pattern": "^[1-9][0-9]{3}$",
                "reference_observations": 252,
                "minimum_prior_observations": 126,
                "lower_percentile": 0.2,
                "upper_percentile": 0.8,
                "regime_gate_enabled": True,
                "regime_attribution_lag": "prior_completed_day",
                "maximum_round_trips_per_day": 1,
                "end_of_day_flat": True,
                "minimum_trading_days_to_expiry": 3,
            },
        }
        config = {
            **frozen["parameters"],
            "evaluation_start_date": days[126].isoformat(),
            "evaluation_end_date": days[127].isoformat(),
            "cost_points_per_side": 6,
            "annualization_periods": 252,
            "point_value_twd": 200,
        }

        result = BACKTEST.evaluate_twse_breadth_intraday(
            series,
            breadth,
            config,
            frozen,
            regime_tags=regimes,
        )

        self.assertEqual(result["metrics"]["round_trips"], 1)
        self.assertEqual(result["round_trip_log"][0]["direction"], "short")
        self.assertEqual(result["metrics"]["net_pnl_points"], 8.0)

    def test_frozen_thrust_uses_prior_breadth_and_next_day_open_to_close(self) -> None:
        days = business_days(date(2015, 6, 1), 150)
        signal_index = 130
        tx_rows = []
        breadth_rows = []
        for index, trading_day in enumerate(days):
            tx_open = 1000.0
            tx_close = 1001.0
            advances, declines = 500, 500
            if index == signal_index:
                tx_close = 1010.0
                advances, declines = 900, 100
            if index == signal_index + 1:
                tx_close = 1020.0
            tx_rows.append(
                {
                    "date": trading_day.isoformat(),
                    "contract_date": "201512",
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
                    "market": "TWSE",
                    "scope": "stocks",
                    "advances": advances,
                    "declines": declines,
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
                        "hypothesis_id": "twse-breadth-thrust-continuation",
                        "version": "0.1.0",
                        "status": "frozen",
                        "mode": "research",
                        "engine_id": "tx-twse-market-breadth-intraday",
                        "market": {"product": "TX", "execution_session": "day", "frequency": "daily"},
                        "parameters": {
                            "breadth_scope": "stocks",
                            "reference_observations": 252,
                            "minimum_prior_observations": 126,
                            "lower_percentile": 0.2,
                            "upper_percentile": 0.8,
                            "maximum_round_trips_per_day": 1,
                            "end_of_day_flat": True,
                            "minimum_trading_days_to_expiry": 3,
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
                        "evaluation_start_date": days[signal_index].isoformat(),
                        "evaluation_end_date": days[signal_index + 1].isoformat(),
                        "session": "day",
                        "reference_observations": 252,
                        "minimum_prior_observations": 126,
                        "lower_percentile": 0.2,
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
                with patch.object(
                    BACKTEST,
                    "load_bounded_market_snapshot",
                    return_value=(tx_rows, [{"type": "market_manifest", "sha256": "a" * 64}]),
                ), patch.object(
                    BACKTEST,
                    "load_twse_market_breadth",
                    return_value=(breadth_rows, [{"type": "market_manifest", "sha256": "b" * 64}]),
                    create=True,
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
            finally:
                BACKTEST.RUN_ROOT = original_run_root

        self.assertEqual(exit_code, 0)
        result = artifact["result"]
        self.assertEqual(result["metrics"]["round_trips"], 1)
        self.assertEqual(result["metrics"]["net_pnl_points"], 8.0)
        trade = result["round_trip_log"][0]
        self.assertEqual(trade["direction"], "long")
        self.assertEqual(trade["signal_date"], days[signal_index].isoformat())
        self.assertEqual(trade["entry_date"], days[signal_index + 1].isoformat())
        self.assertEqual(trade["exit_date"], days[signal_index + 1].isoformat())
        self.assertEqual(result["integrity"]["end_of_day_open_positions"], 0)
        self.assertEqual(artifact["paper_effect"], "none")
        self.assertEqual(artifact["live_effect"], "none")

    def test_foreign_buy_breadth_public_run_uses_next_day_and_bull_gate(self) -> None:
        days = business_days(date(2015, 1, 2), 420)
        signal_index = 398
        tx_rows = []
        breadth_rows = []
        for index, trading_day in enumerate(days):
            base = 1000.0 * (1.0011 ** index)
            tx_open = base - 1.0
            tx_close = base
            advances, declines = 500, 500
            if index == signal_index:
                tx_open = base - 10.0
                advances, declines = 900, 100
            if index == signal_index + 1:
                tx_open = base
                tx_close = base + 20.0
            tx_rows.append(
                {
                    "date": trading_day.isoformat(),
                    "contract_date": "201607",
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
                    "scope": "numeric_four_digit_foreign_investor_flow",
                    "investor_name": "Foreign_Investor",
                    "advances": advances,
                    "declines": declines,
                    "unchanged": 0,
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
                        "hypothesis_id": "taiwan-foreign-buy-breadth-regime-continuation",
                        "version": "0.1.0",
                        "status": "frozen",
                        "mode": "research",
                        "engine_id": "tx-taiwan-foreign-buy-breadth-intraday",
                        "market": {"product": "TX", "execution_session": "day", "frequency": "daily"},
                        "parameters": {
                            "breadth_scope": "taiwan_numeric_four_digit_foreign_investor_flow",
                            "stock_id_pattern": "^[1-9][0-9]{3}$",
                            "investor_name": "Foreign_Investor",
                            "reference_observations": 252,
                            "minimum_prior_observations": 126,
                            "lower_percentile": 0.2,
                            "upper_percentile": 0.8,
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
                        "evaluation_start_date": days[signal_index].isoformat(),
                        "evaluation_end_date": days[signal_index + 1].isoformat(),
                        "session": "day",
                        "reference_observations": 252,
                        "minimum_prior_observations": 126,
                        "lower_percentile": 0.2,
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
                with patch.object(
                    BACKTEST,
                    "load_bounded_market_snapshot",
                    return_value=(tx_rows, [{"type": "market_manifest", "sha256": "a" * 64}]),
                ), patch.object(
                    BACKTEST,
                    "load_taiwan_foreign_buy_breadth",
                    return_value=(breadth_rows, [{"type": "market_manifest", "sha256": "b" * 64}]),
                    create=True,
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
            finally:
                BACKTEST.RUN_ROOT = original_run_root

        self.assertEqual(exit_code, 0)
        result = artifact["result"]
        self.assertEqual(result["metrics"]["round_trips"], 1)
        self.assertEqual(result["round_trip_log"][0]["direction"], "long")
        self.assertEqual(result["round_trip_log"][0]["signal_date"], days[signal_index].isoformat())
        self.assertEqual(result["round_trip_log"][0]["entry_date"], days[signal_index + 1].isoformat())
        self.assertEqual(result["integrity"]["forbidden_regime_exposures"], 0)
        self.assertEqual(artifact["paper_effect"], "none")
        self.assertEqual(artifact["live_effect"], "none")


if __name__ == "__main__":
    unittest.main()
