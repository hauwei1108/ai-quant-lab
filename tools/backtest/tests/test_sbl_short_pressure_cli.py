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
SPEC = importlib.util.spec_from_file_location("sbl_short_pressure_backtest_cli", MODULE_PATH)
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


class SblShortPressureCliTests(unittest.TestCase):
    def test_public_run_uses_prior_sbl_pressure_only_for_bear_high_short(self) -> None:
        days = business_days(date(2015, 1, 2), 420)
        signal_index = 398
        tx_rows = []
        sbl_rows = []
        previous_close = 2200.0
        for index, trading_day in enumerate(days):
            tx_open = previous_close
            tx_close = previous_close - 2.0
            pressure_ratio = ((index % 21) - 10) / 10_000
            if index == signal_index:
                tx_close = tx_open - 150.0
                pressure_ratio = 0.20
            elif index == signal_index + 1:
                tx_close = tx_open - 20.0
                pressure_ratio = 0.0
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
            current_balance = 10_000
            net_flow = int(pressure_ratio * current_balance)
            pressure_ratio = net_flow / current_balance
            sbl_rows.append(
                {
                    "date": trading_day.isoformat(),
                    "market": "TAIWAN_MIXED",
                    "scope": "numeric_four_digit_sbl_short_pressure",
                    "eligible_security_count": 100,
                    "sbl_short_sales_shares": max(net_flow, 0),
                    "sbl_returns_shares": max(-net_flow, 0),
                    "sbl_adjustments_shares": 0,
                    "sbl_inventory_change_shares": 0,
                    "sbl_current_balance_shares": current_balance,
                    "net_sbl_flow_shares": net_flow,
                    "sbl_short_pressure_ratio": pressure_ratio,
                    "observation_status": "complete",
                    "decision_usable_from": "next_trading_day_only",
                }
            )
            previous_close = tx_close

        sbl_rows[0].update(
            {
                "sbl_short_sales_shares": 0,
                "sbl_returns_shares": 0,
                "sbl_adjustments_shares": 0,
                "sbl_inventory_change_shares": 0,
                "sbl_current_balance_shares": 0,
                "net_sbl_flow_shares": 0,
                "sbl_short_pressure_ratio": None,
                "observation_status": "unavailable_zero_balance",
                "decision_usable_from": "not_usable",
            }
        )

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            hypothesis_path = root / "hypothesis.yaml"
            hypothesis_path.write_text(
                yaml.safe_dump(
                    {
                        "research_hypothesis_schema_version": 1,
                        "hypothesis_id": "taiwan-sbl-short-pressure-bear-high-continuation",
                        "version": "0.1.0",
                        "status": "frozen",
                        "mode": "research",
                        "engine_id": "tx-taiwan-sbl-short-pressure-intraday",
                        "market": {"product": "TX", "execution_session": "day", "frequency": "daily"},
                        "parameters": {
                            "source_dataset": "TaiwanDailyShortSaleBalances",
                            "signal_field": "sbl_short_pressure_ratio",
                            "stock_id_pattern": "^[1-9][0-9]{3}$",
                            "minimum_eligible_security_count": 100,
                            "margin_short_fields_used": False,
                            "previous_balance_used": False,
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
                        "regime_eligibility": {
                            "applicable": [
                                {"direction": "Bear", "volatility": ["High"], "allowed_position": "short"}
                            ],
                            "forbidden": ["Bull", "Sideway", "uncertain"],
                            "signal_conflict": "cash",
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
            sbl_root = root / "sbl"
            sbl_root.mkdir()
            sbl_data_path = sbl_root / "sbl.jsonl"
            sbl_data_path.write_text(
                "\n".join(json.dumps(row, sort_keys=True, separators=(",", ":")) for row in sbl_rows)
                + "\n",
                encoding="utf-8",
            )
            sbl_data_sha = hashlib.sha256(sbl_data_path.read_bytes()).hexdigest()
            sbl_manifest_path = sbl_root / "sbl.manifest.json"
            sbl_manifest = {
                "source": "finmind",
                "dataset": "TaiwanDailyShortSaleBalances",
                "product": "TAIWAN-SBL-SHORT-PRESSURE",
                "provider_datasets": ["TaiwanDailyShortSaleBalances"],
                "signal_scope": "numeric_four_digit_sbl_short_pressure",
                "market_scope": "twse_tpex_emerging_and_tdr_mixed",
                "stock_id_pattern": "^[1-9][0-9]{3}$",
                "included_field_prefix": "SBLShortSales",
                "margin_short_fields_used": False,
                "previous_balance_used": False,
                "minimum_eligible_security_count": 100,
                "signal_measure": "sum(net_sbl_flow_shares) / sum(sbl_current_balance_shares)",
                "zero_current_balance_day_policy": "preserve_diagnostic_no_signal",
                "snapshot_partitioning": "calendar_month_resumable",
                "decision_usable_from": "next_trading_day_only",
                "provider_update_time": "weekdays approximately 21:00 Asia/Taipei",
                "provider_revision_risk": "historical_current_snapshot",
                "qualification_eligible": False,
                "research_only": True,
                "empty_requested_window": False,
                "record_count": len(sbl_rows),
                "immutable": True,
                "read_only": True,
                "order_effect": "none",
                "paper_effect": "none",
                "live_effect": "none",
                "data_path": str(sbl_data_path),
                "sha256": sbl_data_sha,
            }
            sbl_manifest_path.write_text(
                json.dumps(sbl_manifest, sort_keys=True, separators=(",", ":")),
                encoding="utf-8",
            )
            sbl_manifest_sha = hashlib.sha256(sbl_manifest_path.read_bytes()).hexdigest()
            (sbl_root / "latest-index.json").write_text(
                json.dumps(
                    {
                        "source": "finmind",
                        "dataset": "TaiwanDailyShortSaleBalances",
                        "product": "TAIWAN-SBL-SHORT-PRESSURE",
                        "snapshots": [
                            {
                                "requested_start": days[0].isoformat(),
                                "requested_end": days[-1].isoformat(),
                                "manifest_path": str(sbl_manifest_path),
                                "manifest_sha256": sbl_manifest_sha,
                                "data_path": str(sbl_data_path),
                                "data_sha256": sbl_data_sha,
                            }
                        ],
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                encoding="utf-8",
            )
            original_run_root = BACKTEST.RUN_ROOT
            had_sbl_root = hasattr(BACKTEST, "TAIWAN_SBL_SHORT_PRESSURE_ROOT")
            original_sbl_root = getattr(BACKTEST, "TAIWAN_SBL_SHORT_PRESSURE_ROOT", None)
            BACKTEST.RUN_ROOT = root / "runs"
            with patch.object(
                BACKTEST,
                "load_bounded_market_snapshot",
                return_value=(tx_rows, [{"type": "market_manifest", "sha256": "a" * 64}]),
            ):
                try:
                    BACKTEST.TAIWAN_SBL_SHORT_PRESSURE_ROOT = sbl_root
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
                    if had_sbl_root:
                        BACKTEST.TAIWAN_SBL_SHORT_PRESSURE_ROOT = original_sbl_root
                    else:
                        delattr(BACKTEST, "TAIWAN_SBL_SHORT_PRESSURE_ROOT")

        self.assertEqual(exit_code, 0)
        self.assertEqual(artifact["result"]["metrics"]["round_trips"], 1)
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
