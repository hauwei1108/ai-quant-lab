import importlib.util
import json
import tempfile
import unittest
from argparse import Namespace
from datetime import date, timedelta
from pathlib import Path

import yaml


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "backtest.py"
SPEC = importlib.util.spec_from_file_location("bull_pullback_backtest_cli", MODULE_PATH)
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


class BullPullbackRecoveryCliTests(unittest.TestCase):
    def test_cli_rejects_formal_strategy_subject_for_research_only_engine(self):
        original_library = BACKTEST.LIBRARY
        with tempfile.TemporaryDirectory() as temporary:
            library = Path(temporary) / "library"
            strategy_root = library / "tx-bull-pullback-recovery-formal-test"
            strategy_root.mkdir(parents=True)
            (strategy_root / "0.1.0.yaml").write_text(
                yaml.safe_dump(
                    {
                        "candidate": {
                            "stage": "idea",
                            "engine_id": "tx-bull-pullback-recovery",
                        }
                    }
                ),
                encoding="utf-8",
            )
            BACKTEST.LIBRARY = library
            try:
                with self.assertRaises(BACKTEST.CliError) as raised:
                    BACKTEST.command_run(
                        Namespace(
                            strategy="tx-bull-pullback-recovery-formal-test",
                            version="0.1.0",
                            hypothesis_file=None,
                            data="TX",
                            config="unused.yaml",
                        )
                    )
            finally:
                BACKTEST.LIBRARY = original_library

        self.assertEqual(raised.exception.error_code, "research_engine_subject_invalid")

    def run_fixture(self):
        originals = {
            "MARKET_ROOT": BACKTEST.MARKET_ROOT,
            "RUN_ROOT": BACKTEST.RUN_ROOT,
        }
        temporary = tempfile.TemporaryDirectory()
        root = Path(temporary.name)
        market_root = root / "market"
        product_root = market_root / "TX"
        product_root.mkdir(parents=True)
        trading_days = business_days(date(2025, 1, 2), 350)
        closes = [1000.0 + index * 2.0 + (index % 3) * 0.2 for index in range(350)]
        closes[325:330] = [1650.0, 1620.0, 1626.0, 1644.0, 1646.0]
        rows = []
        previous_close = closes[0] - 2.0
        for trading_day, close in zip(trading_days, closes):
            rows.append(
                {
                    "date": trading_day.isoformat(),
                    "contract_date": "202604",
                    "trading_session": "position",
                    "open": previous_close,
                    "max": max(previous_close, close) + 2.0,
                    "min": min(previous_close, close) - 2.0,
                    "close": close,
                    "volume": 1000,
                }
            )
            previous_close = close
        data_path = product_root / "snapshot.jsonl"
        data_path.write_text(
            "\n".join(json.dumps(item, sort_keys=True) for item in rows) + "\n",
            encoding="utf-8",
        )
        (product_root / "snapshot.manifest.json").write_text(
            json.dumps(
                {
                    "data_path": str(data_path),
                    "sha256": BACKTEST.file_hash(data_path),
                },
                sort_keys=True,
            ),
            encoding="utf-8",
        )
        hypothesis_path = root / "hypothesis.yaml"
        hypothesis_path.write_text(
            yaml.safe_dump(
                {
                    "research_hypothesis_schema_version": 1,
                    "hypothesis_id": "tx-bull-confirmed-pullback-recovery-test",
                    "version": "0.1.0",
                    "status": "frozen",
                    "mode": "research",
                    "engine_id": "tx-bull-pullback-recovery",
                    "market": {"product": "TX", "session": "day", "frequency": "daily"},
                    "parameters": {
                        "fast_window": 20,
                        "slow_window": 120,
                        "atr_lookback": 14,
                        "arm_atr_multiple": 1.0,
                        "confirmation_atr_multiple": 0.5,
                        "arm_expiry_days": 5,
                        "stop_atr_multiple": 2.0,
                        "max_holding_days": 10,
                        "minimum_trading_days_to_expiry": 3,
                    },
                    "parameter_space": {
                        "fast_window": [20],
                        "slow_window": [120],
                        "atr_lookback": [14],
                        "arm_atr_multiple": [1.0],
                        "confirmation_atr_multiple": [0.5],
                        "arm_expiry_days": [5],
                        "stop_atr_multiple": [2.0],
                        "max_holding_days": [10],
                        "minimum_trading_days_to_expiry": [3],
                    },
                    "regime_spec": {
                        "id": "tx-daily-two-dimensional",
                        "version": "1.0.0",
                        "path": "rules/market-regime/tx-daily-1.0.0.yaml",
                    },
                    "regime_eligibility": {
                        "applicable": [
                            {
                                "direction": "Bull",
                                "volatility": ["Low", "Normal", "High"],
                                "allowed_positions": ["long"],
                            }
                        ],
                        "prohibited": {
                            "direction": ["Bear", "Sideway", "uncertain"],
                            "volatility": ["uncertain"],
                        },
                        "signal_conflict_result": "cash",
                        "no_matching_regime_result": "cash",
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
                    "start_date": trading_days[0].isoformat(),
                    "end_date": trading_days[-1].isoformat(),
                    "evaluation_start_date": trading_days[320].isoformat(),
                    "evaluation_end_date": trading_days[329].isoformat(),
                    "session": "day",
                    "fast_window": 20,
                    "slow_window": 120,
                    "atr_lookback": 14,
                    "arm_atr_multiple": 1.0,
                    "confirmation_atr_multiple": 0.5,
                    "arm_expiry_days": 5,
                    "stop_atr_multiple": 2.0,
                    "max_holding_days": 10,
                    "minimum_trading_days_to_expiry": 3,
                    "cost_points_per_side": 6,
                    "annualization_periods": 252,
                    "point_value_twd": 200,
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        BACKTEST.MARKET_ROOT = market_root
        BACKTEST.RUN_ROOT = root / "runs"
        try:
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
            return payload, exit_code, artifact, trading_days
        finally:
            BACKTEST.MARKET_ROOT = originals["MARKET_ROOT"]
            BACKTEST.RUN_ROOT = originals["RUN_ROOT"]
            temporary.cleanup()

    def test_cli_waits_for_recovery_confirmation_and_exits_at_sma_target(self):
        payload, exit_code, artifact, trading_days = self.run_fixture()

        self.assertEqual(exit_code, 0)
        self.assertTrue(payload["data"]["formal_strategy_state_unchanged"])
        result = artifact["result"]
        self.assertEqual(result["metrics"]["round_trips"], 1)
        trade = result["round_trip_log"][0]
        self.assertEqual(trade["direction"], "long")
        self.assertEqual(trade["entry_date"], trading_days[327].isoformat())
        self.assertEqual(trade["exit_date"], trading_days[328].isoformat())
        self.assertEqual(trade["entry_reason"], "recovery_confirmed_entry")
        self.assertEqual(trade["exit_reason"], "target_exit")
        self.assertEqual(trade["total_cost_points"], 12.0)
        self.assertEqual(result["integrity"]["forbidden_regime_exposure_observations"], 0)
        self.assertEqual(artifact["signal_effect"], "none")
        self.assertEqual(artifact["paper_effect"], "none")
        self.assertEqual(artifact["risk_effect"], "none")
        self.assertEqual(artifact["broker_effect"], "none")
        self.assertEqual(artifact["live_effect"], "none")


if __name__ == "__main__":
    unittest.main()
