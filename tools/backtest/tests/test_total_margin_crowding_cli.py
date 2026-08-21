import importlib.util
import hashlib
import json
import tempfile
import unittest
from argparse import Namespace
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import yaml


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "backtest.py"
SPEC = importlib.util.spec_from_file_location("total_margin_crowding_backtest_cli", MODULE_PATH)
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


class TotalMarginCrowdingCliTests(unittest.TestCase):
    def test_public_run_uses_prior_margin_growth_only_for_bear_short(self) -> None:
        days = business_days(date(2015, 1, 2), 420)
        signal_index = 398
        tx_rows = []
        margin_rows = []
        for index, trading_day in enumerate(days):
            base = 1200.0 * (0.999 ** index)
            tx_open = base + 1.0
            tx_close = base
            delta = (index % 21) - 10
            if index == signal_index:
                tx_open = base + 10.0
                delta = 100_000
            if index == signal_index + 1:
                tx_open = base
                tx_close = base - 20.0
                delta = 0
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
            yesterday = 1_000_000
            accounting_difference = -2000 if index == signal_index else 0
            today = yesterday + delta + accounting_difference
            margin_rows.append(
                {
                    "date": trading_day.isoformat(),
                    "market": "TAIWAN_TOTAL",
                    "scope": "total_margin_purchase_money",
                    "name": "MarginPurchaseMoney",
                    "today_balance_twd": today,
                    "yesterday_balance_twd": yesterday,
                    "buy_twd": max(delta, 0),
                    "sell_twd": max(-delta, 0),
                    "cash_repayment_twd": 0,
                    "accounting_difference_twd": accounting_difference,
                    "daily_margin_growth": (today - yesterday) / yesterday,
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
                        "hypothesis_id": "taiwan-total-margin-countertrend-crowding-bear-continuation",
                        "version": "0.1.0",
                        "status": "frozen",
                        "mode": "research",
                        "engine_id": "tx-taiwan-total-margin-countertrend-crowding-intraday",
                        "market": {"product": "TX", "execution_session": "day", "frequency": "daily"},
                        "parameters": {
                            "source_dataset": "TaiwanStockTotalMarginPurchaseShortSale",
                            "source_name": "MarginPurchaseMoney",
                            "accounting_identity_tolerance_twd": 2000,
                            "signal_field": "daily_margin_growth",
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
            margin_root = root / "margin"
            margin_root.mkdir()
            margin_data_path = margin_root / "margin.jsonl"
            margin_data_path.write_text(
                "\n".join(json.dumps(row, sort_keys=True, separators=(",", ":")) for row in margin_rows)
                + "\n",
                encoding="utf-8",
            )
            margin_data_sha = hashlib.sha256(margin_data_path.read_bytes()).hexdigest()
            margin_manifest_path = margin_root / "margin.manifest.json"
            margin_manifest = {
                "source": "finmind",
                "dataset": "TaiwanStockTotalMarginPurchaseShortSale",
                "product": "TAIWAN-TOTAL-MARGIN-PURCHASE-MONEY",
                "provider_datasets": ["TaiwanStockTotalMarginPurchaseShortSale"],
                "signal_scope": "total_margin_purchase_money",
                "market_scope": "taiwan_total_market_provider_aggregate",
                "provider_name": "MarginPurchaseMoney",
                "amount_unit": "provider_reported_twd",
                "accounting_identity": "TodayBalance == YesBalance + buy - sell - Return",
                "accounting_identity_tolerance_twd": 2000,
                "invalid_yesterday_balance": "reject_whole_day",
                "decision_usable_from": "next_trading_day_only",
                "provider_revision_risk": "historical_current_snapshot",
                "exact_daily_finalization_time": "unknown",
                "qualification_eligible": False,
                "research_only": True,
                "immutable": True,
                "read_only": True,
                "order_effect": "none",
                "paper_effect": "none",
                "live_effect": "none",
                "data_path": str(margin_data_path),
                "sha256": margin_data_sha,
            }
            margin_manifest_path.write_text(
                json.dumps(margin_manifest, sort_keys=True, separators=(",", ":")),
                encoding="utf-8",
            )
            margin_manifest_sha = hashlib.sha256(margin_manifest_path.read_bytes()).hexdigest()
            (margin_root / "latest-index.json").write_text(
                json.dumps(
                    {
                        "source": "finmind",
                        "dataset": "TaiwanStockTotalMarginPurchaseShortSale",
                        "product": "TAIWAN-TOTAL-MARGIN-PURCHASE-MONEY",
                        "snapshots": [
                            {
                                "requested_start": days[0].isoformat(),
                                "requested_end": days[-1].isoformat(),
                                "manifest_path": str(margin_manifest_path),
                                "manifest_sha256": margin_manifest_sha,
                                "data_path": str(margin_data_path),
                                "data_sha256": margin_data_sha,
                            }
                        ],
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                encoding="utf-8",
            )
            original_run_root = BACKTEST.RUN_ROOT
            original_margin_root = BACKTEST.TAIWAN_TOTAL_MARGIN_PURCHASE_MONEY_ROOT
            BACKTEST.RUN_ROOT = root / "runs"
            BACKTEST.TAIWAN_TOTAL_MARGIN_PURCHASE_MONEY_ROOT = margin_root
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
                BACKTEST.TAIWAN_TOTAL_MARGIN_PURCHASE_MONEY_ROOT = original_margin_root

        self.assertEqual(exit_code, 0)
        self.assertEqual(
            artifact["result"]["metrics"]["round_trips"],
            1,
            artifact["result"]["period_log"][-3:],
        )
        trade = artifact["result"]["round_trip_log"][0]
        self.assertEqual(trade["direction"], "short")
        self.assertEqual(trade["signal_date"], days[signal_index].isoformat())
        self.assertEqual(trade["entry_date"], days[signal_index + 1].isoformat())
        self.assertEqual(trade["net_pnl_points"], 8.0)
        self.assertEqual(artifact["result"]["integrity"]["future_breadth_observations_used"], 0)
        self.assertEqual(artifact["paper_effect"], "none")
        self.assertEqual(artifact["live_effect"], "none")


if __name__ == "__main__":
    unittest.main()
