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
SPEC = importlib.util.spec_from_file_location(
    "institutional_disagreement_performance_cli", MODULE_PATH
)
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


class InstitutionalDisagreementPerformanceCliTests(unittest.TestCase):
    def test_public_run_reverses_signal_day_move_on_next_sideway_day_after_costs(self) -> None:
        days = business_days(date(2015, 1, 2), 520)
        positive_signal_index = 450
        negative_signal_index = 480
        tx_rows = []
        disagreement_rows = []
        for index, trading_day in enumerate(days):
            tx_open = tx_close = 1000.0
            if index == positive_signal_index:
                tx_open = 990.0
            elif index == positive_signal_index + 1:
                tx_close = 980.0
            elif index == negative_signal_index:
                tx_open = 1010.0
            elif index == negative_signal_index + 1:
                tx_close = 1020.0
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
            disagreement = index in {positive_signal_index, negative_signal_index}
            disagreement_rows.append(
                {
                    "date": trading_day.isoformat(),
                    "market": "TAIWAN_MIXED",
                    "scope": "numeric_four_digit_foreign_trust_disagreement_flow",
                    "investor_names": ["Foreign_Investor", "Investment_Trust"],
                    "agreement_stocks": 40 if disagreement else 60,
                    "disagreement_stocks": 60 if disagreement else 40,
                    "eligible_stocks": 100,
                    "disagreement_state": disagreement,
                    "observation_status": "complete",
                    "decision_usable_from": "next_trading_day_only",
                }
            )

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            library = root / "library"
            strategy_id = "tx-taiwan-foreign-trust-disagreement-sideway-reversal"
            strategy_path = library / strategy_id / "0.1.0.yaml"
            strategy_path.parent.mkdir(parents=True)
            strategy_path.write_text(
                yaml.safe_dump(
                    {
                        "candidate": {
                            "candidate_schema_version": 5,
                            "strategy_id": strategy_id,
                            "version": "0.1.0",
                            "stage": "idea",
                            "engine_id": "tx-taiwan-foreign-trust-disagreement-sideway-reversal-intraday",
                            "market": {"product": "TX", "session": "day"},
                            "parameters": {
                                "institutional_product": "TAIWAN-FOREIGN-TRUST-DISAGREEMENT-BREADTH",
                                "investor_names": ["Foreign_Investor", "Investment_Trust"],
                                "stock_id_pattern": "^[1-9][0-9]{3}$",
                                "eligible_stock": "both investor daily net values are nonzero",
                                "disagreement_condition": "disagreement_stock_count > agreement_stock_count",
                                "signal_day_tx_return": "nonzero",
                                "percentile_threshold": "none",
                                "minimum_trading_days_to_expiry": 3,
                            },
                            "regime_attribution_lag": "prior_completed_day",
                            "regime_spec": {
                                "id": "tx-daily-two-dimensional",
                                "version": "1.0.0",
                                "path": "rules/market-regime/tx-daily-1.0.0.yaml",
                            },
                            "regime_eligibility": {
                                "applicable": [
                                    {
                                        "direction": "Sideway",
                                        "volatility": ["Low", "Normal", "High"],
                                        "allowed_positions": ["long", "short"],
                                    }
                                ]
                            },
                            "product_spec": {
                                "id": "taifex-tx-monthly-contract",
                                "version": "1.0.0",
                                "path": "rules/product-specs/tx-1.0.0.json",
                            },
                            "research_coverage": {
                                "event_filter": {
                                    "institutional_product": "TAIWAN-FOREIGN-TRUST-DISAGREEMENT-BREADTH",
                                    "disagreement_condition": "disagreement_stock_count > agreement_stock_count",
                                    "signal_day_tx_return": "nonzero",
                                    "direction_alignment": "Sideway_reverse_signal_day_return",
                                }
                            },
                        }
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
                        "evaluation_start_date": days[440].isoformat(),
                        "evaluation_end_date": days[490].isoformat(),
                        "session": "day",
                        "minimum_trading_days_to_expiry": 3,
                        "cost_points_per_side": 6,
                        "annualization_periods": 252,
                        "point_value_twd": 200,
                    },
                    sort_keys=False,
                ),
                encoding="utf-8",
            )
            original_library = BACKTEST.LIBRARY
            original_run_root = BACKTEST.RUN_ROOT
            BACKTEST.LIBRARY = library
            BACKTEST.RUN_ROOT = root / "runs"
            try:
                with (
                    patch.object(
                        BACKTEST,
                        "load_bounded_market_snapshot",
                        return_value=(tx_rows, [{"type": "market_manifest", "sha256": "a" * 64}]),
                    ),
                    patch.object(
                        BACKTEST,
                        "load_taiwan_foreign_trust_disagreement_breadth",
                        return_value=(
                            disagreement_rows,
                            [{"type": "market_manifest", "sha256": "b" * 64}],
                        ),
                    ),
                ):
                    payload, exit_code = BACKTEST.command_run(
                        Namespace(
                            strategy=strategy_id,
                            version="0.1.0",
                            hypothesis_file=None,
                            data="TX",
                            config=str(config_path),
                        )
                    )
                artifact = json.loads(
                    Path(payload["data"]["artifact"]).read_text(encoding="utf-8")
                )
            finally:
                BACKTEST.LIBRARY = original_library
                BACKTEST.RUN_ROOT = original_run_root

        self.assertEqual(exit_code, 0)
        trades = artifact["result"]["round_trip_log"]
        self.assertEqual(
            len(trades),
            2,
            [
                item
                for item in artifact["result"]["period_log"]
                if item["signal_date"]
                in {
                    days[positive_signal_index].isoformat(),
                    days[negative_signal_index].isoformat(),
                }
            ],
        )
        self.assertEqual(
            [(trade["direction"], trade["gross_pnl_points"], trade["net_pnl_points"]) for trade in trades],
            [("short", 20.0, 8.0), ("long", 20.0, 8.0)],
        )
        self.assertEqual(artifact["result"]["metrics"]["net_pnl_points"], 16.0)
        self.assertEqual(artifact["result"]["metrics"]["total_cost_points"], 24.0)
        self.assertEqual(
            trades[0]["regime_information_date"],
            days[positive_signal_index - 1].isoformat(),
        )
        self.assertEqual(artifact["result"]["integrity"]["future_institutional_observations_used"], 0)
        self.assertEqual(artifact["result"]["integrity"]["overnight_exposure_observations"], 0)
        self.assertEqual(artifact["paper_effect"], "none")
        self.assertEqual(artifact["live_effect"], "none")


if __name__ == "__main__":
    unittest.main()
