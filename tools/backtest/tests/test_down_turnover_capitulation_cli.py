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
SPEC = importlib.util.spec_from_file_location("down_turnover_capitulation_backtest_cli", MODULE_PATH)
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


class DownTurnoverCapitulationCliTests(unittest.TestCase):
    def test_public_run_uses_prior_down_turnover_only_for_bear_reversal_long(self) -> None:
        days = business_days(date(2015, 1, 2), 420)
        signal_index = 398
        tx_rows = []
        turnover_rows = []
        for index, trading_day in enumerate(days):
            base = 1200.0 * (0.999 ** index)
            tx_open = base + 1.0
            tx_close = base
            down_money = 50
            up_money = 50
            if index == signal_index:
                tx_open = base + 10.0
                down_money = 90
                up_money = 10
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
            turnover_rows.append(
                {
                    "date": trading_day.isoformat(),
                    "market": "TAIWAN_MIXED",
                    "scope": "numeric_four_digit_directional_turnover",
                    "up_turnover_money_twd": up_money,
                    "down_turnover_money_twd": down_money,
                    "flat_turnover_money_twd": 20,
                    "up_security_count": 50,
                    "down_security_count": 50,
                    "flat_security_count": 10,
                    "directional_security_count": 100,
                    "down_turnover_share": down_money / (up_money + down_money),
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
                        "hypothesis_id": "taiwan-down-turnover-capitulation-bear-reversal",
                        "version": "0.1.0",
                        "status": "frozen",
                        "mode": "research",
                        "engine_id": "tx-taiwan-down-turnover-capitulation-intraday",
                        "market": {"product": "TX", "execution_session": "day", "frequency": "daily"},
                        "parameters": {
                            "source_dataset": "TaiwanStockPrice",
                            "stock_id_pattern": "^[1-9][0-9]{3}$",
                            "signal_field": "down_turnover_share",
                            "denominator": "up_turnover_money_twd + down_turnover_money_twd",
                            "flat_turnover_treatment": "excluded",
                            "minimum_directional_security_count": 100,
                            "reference_observations": 252,
                            "minimum_prior_observations": 126,
                            "upper_percentile": 0.8,
                            "require_negative_tx_signal_day_return": True,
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
            turnover_root = root / "turnover"
            turnover_root.mkdir()
            data_path = turnover_root / "turnover.jsonl"
            data_path.write_text(
                "\n".join(json.dumps(row, sort_keys=True, separators=(",", ":")) for row in turnover_rows)
                + "\n",
                encoding="utf-8",
            )
            data_sha = hashlib.sha256(data_path.read_bytes()).hexdigest()
            manifest_path = turnover_root / "turnover.manifest.json"
            manifest = {
                "source": "finmind",
                "dataset": "TaiwanStockPriceDirectionalTurnover",
                "product": "TAIWAN-DOWN-TURNOVER-SHARE",
                "provider_dataset": "TaiwanStockPrice",
                "turnover_scope": "numeric_four_digit_directional_turnover",
                "market_scope": "twse_tpex_emerging_and_tdr_mixed",
                "stock_id_pattern": "^[1-9][0-9]{3}$",
                "signal_field": "down_turnover_share",
                "directional_denominator": "up_turnover_money_twd + down_turnover_money_twd",
                "flat_turnover_treatment": "excluded",
                "minimum_directional_security_count": 100,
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
            (turnover_root / "latest-index.json").write_text(
                json.dumps(
                    {
                        "source": "finmind",
                        "dataset": "TaiwanStockPriceDirectionalTurnover",
                        "product": "TAIWAN-DOWN-TURNOVER-SHARE",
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
            original_turnover_root = getattr(BACKTEST, "TAIWAN_DOWN_TURNOVER_SHARE_ROOT", None)
            BACKTEST.RUN_ROOT = root / "runs"
            BACKTEST.TAIWAN_DOWN_TURNOVER_SHARE_ROOT = turnover_root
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
                if original_turnover_root is None:
                    delattr(BACKTEST, "TAIWAN_DOWN_TURNOVER_SHARE_ROOT")
                else:
                    BACKTEST.TAIWAN_DOWN_TURNOVER_SHARE_ROOT = original_turnover_root

        self.assertEqual(exit_code, 0)
        self.assertEqual(artifact["result"]["metrics"]["round_trips"], 1)
        trade = artifact["result"]["round_trip_log"][0]
        self.assertEqual(trade["direction"], "long")
        self.assertEqual(trade["signal_date"], days[signal_index].isoformat())
        self.assertEqual(trade["entry_date"], days[signal_index + 1].isoformat())
        self.assertEqual(trade["net_pnl_points"], 8.0)
        self.assertEqual(artifact["result"]["integrity"]["future_breadth_observations_used"], 0)
        self.assertEqual(artifact["paper_effect"], "none")
        self.assertEqual(artifact["live_effect"], "none")


if __name__ == "__main__":
    unittest.main()
