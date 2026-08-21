import hashlib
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
SPEC = importlib.util.spec_from_file_location("top10_turnover_concentration_backtest_cli", MODULE_PATH)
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


class Top10TurnoverConcentrationCliTests(unittest.TestCase):
    def test_public_run_uses_prior_concentration_for_bull_long_and_bear_short(self) -> None:
        days = business_days(date(2015, 1, 2), 520)
        bear_signal_index = 280
        bull_signal_index = 498
        tx_rows = []
        concentration_rows = []
        for index, trading_day in enumerate(days):
            base = (
                1200.0 * (0.999 ** index)
                if index <= 310
                else 1200.0 * (0.999 ** 310) * (1.0015 ** (index - 310))
            )
            tx_open = base + 1.0
            tx_close = base
            top_money = 500
            hhi = 0.03
            if index == bear_signal_index:
                tx_open = base + 10.0
                top_money = 900
                hhi = 0.10
            if index == bear_signal_index + 1:
                tx_open = base
                tx_close = base - 20.0
            if index == bull_signal_index:
                tx_open = base - 10.0
                top_money = 900
                hhi = 0.10
            if index == bull_signal_index + 1:
                tx_open = base
                tx_close = base + 20.0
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
            concentration_rows.append(
                {
                    "date": trading_day.isoformat(),
                    "market": "TAIWAN_MIXED",
                    "scope": "numeric_four_digit_turnover_concentration",
                    "total_turnover_money_twd": 1000,
                    "top_10_turnover_money_twd": top_money,
                    "top_security_count": 10,
                    "positive_turnover_security_count": 100,
                    "valid_four_digit_security_count": 100,
                    "top_10_turnover_share": top_money / 1000,
                    "turnover_hhi": hhi,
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
                        "hypothesis_id": "taiwan-top10-turnover-concentration-regime-continuation",
                        "version": "0.1.0",
                        "status": "frozen",
                        "mode": "research",
                        "engine_id": "tx-taiwan-top10-turnover-concentration-intraday",
                        "market": {"product": "TX", "execution_session": "day", "frequency": "daily"},
                        "parameters": {
                            "source_dataset": "TaiwanStockPrice",
                            "stock_id_pattern": "^[1-9][0-9]{3}$",
                            "signal_field": "top_10_turnover_share",
                            "diagnostic_field": "turnover_hhi",
                            "top_security_count": 10,
                            "minimum_positive_turnover_security_count": 100,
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
                        "top_security_count": 10,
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
            concentration_root = root / "concentration"
            concentration_root.mkdir()
            data_path = concentration_root / "concentration.jsonl"
            data_path.write_text(
                "\n".join(json.dumps(row, sort_keys=True, separators=(",", ":")) for row in concentration_rows)
                + "\n",
                encoding="utf-8",
            )
            data_sha = hashlib.sha256(data_path.read_bytes()).hexdigest()
            manifest_path = concentration_root / "concentration.manifest.json"
            manifest = {
                "source": "finmind",
                "dataset": "TaiwanStockPriceTurnoverConcentration",
                "product": "TAIWAN-TOP10-TURNOVER-CONCENTRATION",
                "provider_dataset": "TaiwanStockPrice",
                "turnover_scope": "numeric_four_digit_turnover_concentration",
                "market_scope": "twse_tpex_emerging_and_tdr_mixed",
                "stock_id_pattern": "^[1-9][0-9]{3}$",
                "signal_field": "top_10_turnover_share",
                "diagnostic_field": "turnover_hhi",
                "top_security_count": 10,
                "minimum_positive_turnover_security_count": 100,
                "historical_market_membership_join": "forbidden",
                "decision_usable_from": "next_trading_day_only",
                "exact_daily_finalization_time": "unknown",
                "qualification_eligible": False,
                "research_only": True,
                "immutable": True,
                "read_only": True,
                "order_effect": "none",
                "paper_effect": "none",
                "live_effect": "none",
                "data_path": str(data_path),
                "sha256": data_sha,
            }
            manifest_path.write_text(
                json.dumps(manifest, sort_keys=True, separators=(",", ":")),
                encoding="utf-8",
            )
            manifest_sha = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
            (concentration_root / "latest-index.json").write_text(
                json.dumps(
                    {
                        "source": "finmind",
                        "dataset": "TaiwanStockPriceTurnoverConcentration",
                        "product": "TAIWAN-TOP10-TURNOVER-CONCENTRATION",
                        "snapshots": [
                            {
                                "requested_start": days[0].isoformat(),
                                "requested_end": days[-1].isoformat(),
                                "manifest_path": str(manifest_path),
                                "manifest_sha256": manifest_sha,
                                "data_path": str(data_path),
                                "data_sha256": data_sha,
                            }
                        ],
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                encoding="utf-8",
            )
            original_run_root = BACKTEST.RUN_ROOT
            original_concentration_root = getattr(BACKTEST, "TAIWAN_TOP10_TURNOVER_CONCENTRATION_ROOT", None)
            BACKTEST.RUN_ROOT = root / "runs"
            BACKTEST.TAIWAN_TOP10_TURNOVER_CONCENTRATION_ROOT = concentration_root
            try:
                with patch.object(
                    BACKTEST,
                    "load_bounded_market_snapshot",
                    return_value=(tx_rows, [{"type": "market_manifest", "sha256": "a" * 64}]),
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
                if original_concentration_root is None:
                    delattr(BACKTEST, "TAIWAN_TOP10_TURNOVER_CONCENTRATION_ROOT")
                else:
                    BACKTEST.TAIWAN_TOP10_TURNOVER_CONCENTRATION_ROOT = original_concentration_root

        self.assertEqual(exit_code, 0)
        self.assertGreaterEqual(
            artifact["result"]["metrics"]["round_trips"],
            2,
            msg=json.dumps(
                {
                    "metrics": artifact["result"]["metrics"],
                    "target_periods": [
                        item
                        for item in artifact["result"]["period_log"]
                        if item["signal_date"]
                        in {
                            days[bear_signal_index].isoformat(),
                            days[bull_signal_index].isoformat(),
                        }
                    ],
                },
                sort_keys=True,
            ),
        )
        self.assertGreater(artifact["result"]["metrics"]["long_round_trips"], 0)
        self.assertGreater(artifact["result"]["metrics"]["short_round_trips"], 0)
        trades = artifact["result"]["round_trip_log"]
        bear_trade = next(item for item in trades if item["signal_date"] == days[bear_signal_index].isoformat())
        bull_trade = next(item for item in trades if item["signal_date"] == days[bull_signal_index].isoformat())
        self.assertEqual(bear_trade["direction"], "short")
        self.assertEqual(bear_trade["entry_date"], days[bear_signal_index + 1].isoformat())
        self.assertEqual(bear_trade["net_pnl_points"], 8.0)
        self.assertEqual(bull_trade["direction"], "long")
        self.assertEqual(bull_trade["entry_date"], days[bull_signal_index + 1].isoformat())
        self.assertEqual(bull_trade["net_pnl_points"], 8.0)
        self.assertEqual(artifact["result"]["integrity"]["future_breadth_observations_used"], 0)
        self.assertEqual(artifact["paper_effect"], "none")
        self.assertEqual(artifact["live_effect"], "none")


if __name__ == "__main__":
    unittest.main()
