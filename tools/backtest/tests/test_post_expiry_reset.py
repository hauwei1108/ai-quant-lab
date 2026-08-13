from __future__ import annotations

import unittest
import json
import tempfile
from argparse import Namespace
from pathlib import Path

from tools.backtest.lib.post_expiry_reset import (
    PostExpiryResetError,
    evaluate_post_expiry_reset,
)
from tools.backtest.tests.test_backtest_cli import BACKTEST


CONTINUATION = "tx-post-expiry-directional-continuation"
REVERSAL = "tx-post-expiry-directional-reversal"


def hypothesis(hypothesis_id: str = CONTINUATION) -> dict:
    return {
        "hypothesis_id": hypothesis_id,
        "parameters": {
            "event": "official_monthly_last_trading_day",
            "signal_price_change": "expiry_contract_close_minus_open",
            "response": "reversal" if hypothesis_id == REVERSAL else "continuation",
            "execution_day": "next_complete_trading_day",
            "execution_contract": "newly_active_explicit_r1_month",
            "entry": "day_session_open",
            "exit": "day_session_close",
            "maximum_round_trips_per_day": 1,
            "end_of_day_flat": True,
        },
    }


def config() -> dict:
    return {
        "start_date": "2020-01-01",
        "end_date": "2020-01-31",
        "evaluation_start_date": "2020-01-01",
        "evaluation_end_date": "2020-01-31",
        "cost_points_per_side": 6,
        "annualization_periods": 252,
        "point_value_twd": 200,
    }


class PostExpiryResetTests(unittest.TestCase):
    def test_continuation_uses_completed_expiry_direction_and_next_month_contract(self) -> None:
        result = evaluate_post_expiry_reset(
            [
                {"date": "2020-01-14", "contract": "202001", "open": 100, "close": 100, "volume": 10},
                {"date": "2020-01-15", "contract": "202001", "open": 100, "close": 110, "volume": 10},
                {"date": "2020-01-16", "contract": "202002", "open": 200, "close": 220, "volume": 10},
            ],
            config(),
            hypothesis(),
        )

        trade = result["round_trip_log"][0]
        self.assertEqual(trade["signal_date"], "2020-01-15")
        self.assertEqual(trade["execution_date"], "2020-01-16")
        self.assertEqual(trade["signal_contract"], "202001")
        self.assertEqual(trade["execution_contract"], "202002")
        self.assertEqual(trade["direction"], "long")
        self.assertEqual(trade["gross_pnl_points"], 20.0)
        self.assertEqual(trade["net_pnl_points"], 8.0)
        self.assertEqual(trade["end_of_day_position"], 0)

    def test_reversal_uses_the_opposite_expiry_direction(self) -> None:
        result = evaluate_post_expiry_reset(
            [
                {"date": "2020-01-14", "contract": "202001", "open": 100, "close": 100, "volume": 10},
                {"date": "2020-01-15", "contract": "202001", "open": 100, "close": 110, "volume": 10},
                {"date": "2020-01-16", "contract": "202002", "open": 200, "close": 180, "volume": 10},
            ],
            config(),
            hypothesis(REVERSAL),
        )

        trade = result["round_trip_log"][0]
        self.assertEqual(trade["direction"], "short")
        self.assertEqual(trade["net_pnl_points"], 8.0)

    def test_holiday_adjusted_expiry_uses_next_verified_trading_day(self) -> None:
        changed_config = {**config(), "evaluation_start_date": "2020-02-01", "evaluation_end_date": "2020-02-29"}
        result = evaluate_post_expiry_reset(
            [
                {"date": "2020-02-18", "contract": "202002", "open": 100, "close": 100, "volume": 10},
                {"date": "2020-02-20", "contract": "202002", "open": 100, "close": 90, "volume": 10},
                {"date": "2020-02-21", "contract": "202003", "open": 200, "close": 180, "volume": 10},
            ],
            changed_config,
            hypothesis(),
        )

        trade = result["round_trip_log"][0]
        self.assertEqual(trade["signal_date"], "2020-02-20")
        self.assertEqual(trade["execution_date"], "2020-02-21")
        self.assertEqual(trade["direction"], "short")
        self.assertEqual(trade["net_pnl_points"], 8.0)

    def test_missing_new_month_contract_stays_cash(self) -> None:
        result = evaluate_post_expiry_reset(
            [
                {"date": "2020-01-15", "contract": "202001", "open": 100, "close": 110, "volume": 10},
                {"date": "2020-01-16", "contract": "202003", "open": 200, "close": 220, "volume": 10},
            ],
            config(),
            hypothesis(),
        )

        self.assertEqual(result["metrics"]["round_trips"], 0)
        self.assertEqual(result["metrics"]["contract_mismatch_cash_observations"], 1)

    def test_future_execution_close_cannot_change_signal_or_entry(self) -> None:
        rows = [
            {"date": "2020-01-15", "contract": "202001", "open": 100, "close": 110, "volume": 10},
            {"date": "2020-01-16", "contract": "202002", "open": 200, "close": 220, "volume": 10},
        ]
        baseline = evaluate_post_expiry_reset(rows, config(), hypothesis())
        rows[1]["close"] = 150
        changed = evaluate_post_expiry_reset(rows, config(), hypothesis())

        for key in ("signal_date", "execution_date", "signal_contract", "execution_contract", "direction", "entry_price"):
            self.assertEqual(
                baseline["round_trip_log"][0][key],
                changed["round_trip_log"][0][key],
            )
        self.assertNotEqual(
            baseline["round_trip_log"][0]["net_pnl_points"],
            changed["round_trip_log"][0]["net_pnl_points"],
        )

    def test_changed_frozen_parameter_is_rejected(self) -> None:
        changed = hypothesis()
        changed["parameters"]["execution_day"] = "same_day"

        with self.assertRaises(PostExpiryResetError) as raised:
            evaluate_post_expiry_reset([], config(), changed)

        self.assertEqual(raised.exception.code, "post_expiry_parameters_invalid")


class PostExpiryResetCliTests(unittest.TestCase):
    def test_backtest_run_routes_frozen_hypothesis_through_post_expiry_module(self) -> None:
        names = (
            "load_run_subject",
            "strategy_engine_id",
            "load_yaml",
            "load_regime_spec",
            "load_product_spec",
            "validate_product_alignment",
            "load_market",
            "RUN_ROOT",
        )
        originals = {name: getattr(BACKTEST, name) for name in names}
        temporary = tempfile.TemporaryDirectory()
        fake_path = Path(temporary.name) / "input.yaml"
        fake_path.write_text("test: true\n", encoding="utf-8")
        BACKTEST.load_run_subject = lambda _args: (
            hypothesis(),
            fake_path,
            "subject-hash",
            CONTINUATION,
            "0.1.0",
            "research_hypothesis",
        )
        BACKTEST.strategy_engine_id = lambda *_args: "tx-post-expiry-reset-intraday"
        BACKTEST.load_yaml = lambda *_args: (config(), fake_path, "config-hash")
        BACKTEST.load_regime_spec = lambda *_args: (None, None, None)
        BACKTEST.load_product_spec = lambda *_args: ({"product": "TX"}, None, None)
        BACKTEST.validate_product_alignment = lambda *_args: None
        raw_rows = [
            {"date": "2020-01-15", "contract_date": "202001", "trading_session": "position", "open": 100, "max": 110, "min": 100, "close": 110, "volume": 10},
            {"date": "2020-01-16", "contract_date": "202002", "trading_session": "position", "open": 200, "max": 220, "min": 200, "close": 220, "volume": 10},
        ]
        BACKTEST.load_market = lambda *_args: (
            raw_rows,
            [{"type": "market_manifest", "path": str(fake_path), "sha256": "market-hash"}],
        )
        BACKTEST.RUN_ROOT = Path(temporary.name) / "runs"
        try:
            payload, code = BACKTEST.command_run(
                Namespace(
                    strategy=None,
                    version=None,
                    hypothesis_file=str(fake_path),
                    data="TX",
                    config=str(fake_path),
                )
            )
            artifact = json.loads(
                Path(payload["data"]["artifact"]).read_text(encoding="utf-8")
            )
        finally:
            for name, value in originals.items():
                setattr(BACKTEST, name, value)
            temporary.cleanup()

        self.assertEqual(code, 0)
        self.assertEqual(artifact["result"]["metrics"]["round_trips"], 1)
        self.assertEqual(
            artifact["data_method"],
            "completed_monthly_expiry_direction_next_day_explicit_r1_open_to_close",
        )


if __name__ == "__main__":
    unittest.main()
