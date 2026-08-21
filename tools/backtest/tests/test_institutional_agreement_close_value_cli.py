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
SPEC = importlib.util.spec_from_file_location("agreement_close_value_backtest_cli", MODULE_PATH)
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


class InstitutionalAgreementCloseValueCliTests(unittest.TestCase):
    def test_public_run_uses_prior_joint_close_value_only_in_bull(self) -> None:
        days = business_days(date(2015, 1, 2), 420)
        signal_index = 398
        tx_rows = []
        value_rows = []
        for index, trading_day in enumerate(days):
            base = 1000.0 * (1.0011 ** index)
            tx_open = base - 1.0
            tx_close = base
            signed_value = 100_000_000.0 + index * 1_000_000.0
            if index == signal_index:
                tx_open = base - 10.0
                signed_value = 2_000_000_000.0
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
            value_rows.append(
                {
                    "date": trading_day.isoformat(),
                    "market": "TAIWAN_MIXED",
                    "scope": "numeric_four_digit_foreign_trust_agreement_close_value",
                    "investor_names": ["Foreign_Investor", "Investment_Trust"],
                    "joint_buy_close_value_twd": signed_value,
                    "joint_sell_close_value_twd": 0.0,
                    "signed_close_value_twd": signed_value,
                    "agreed_stock_count": 10,
                    "valuation_price": "same_day_close",
                    "interpretation": "closing_price_equivalent_not_execution_money",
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
                        "hypothesis_id": "taiwan-foreign-trust-agreement-close-value-regime-continuation",
                        "version": "0.1.0",
                        "status": "frozen",
                        "mode": "research",
                        "engine_id": "tx-taiwan-foreign-trust-agreement-close-value-intraday",
                        "market": {"product": "TX", "execution_session": "day", "frequency": "daily"},
                        "parameters": {
                            "signal_scope": "taiwan_numeric_four_digit_foreign_trust_agreement_close_value",
                            "stock_id_pattern": "^[1-9][0-9]{3}$",
                            "investor_names": ["Foreign_Investor", "Investment_Trust"],
                            "valuation_price": "same_day_close",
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
                    "load_taiwan_foreign_trust_agreement_close_value",
                    return_value=(value_rows, [{"type": "market_manifest", "sha256": "b" * 64}]),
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
        self.assertEqual(artifact["result"]["metrics"]["round_trips"], 1)
        trade = artifact["result"]["round_trip_log"][0]
        self.assertEqual(trade["direction"], "long")
        self.assertEqual(trade["signal_date"], days[signal_index].isoformat())
        self.assertEqual(trade["entry_date"], days[signal_index + 1].isoformat())
        self.assertEqual(artifact["result"]["integrity"]["future_breadth_observations_used"], 0)
        self.assertEqual(artifact["paper_effect"], "none")
        self.assertEqual(artifact["live_effect"], "none")


if __name__ == "__main__":
    unittest.main()
