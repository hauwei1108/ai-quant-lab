from __future__ import annotations

import importlib.util
import hashlib
import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from tools.backtest.lib.txo_put_call_intraday import (
    TxoPutCallIntradayError,
    evaluate_txo_put_call_intraday,
)


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "backtest.py"
SPEC = importlib.util.spec_from_file_location("txo_put_call_backtest_cli", MODULE_PATH)
BACKTEST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BACKTEST)


OI_HYPOTHESIS = "txo-put-call-open-interest-crowding-reversal"
DISAGREEMENT_HYPOTHESIS = "txo-put-call-volume-open-interest-disagreement-reversal"


def trading_days(count: int, start: date = date(2021, 1, 4)) -> list[date]:
    values: list[date] = []
    current = start
    while len(values) < count:
        if current.weekday() < 5:
            values.append(current)
        current += timedelta(days=1)
    return values


def day_rows(days: list[date], *, contract: str = "202212") -> list[dict]:
    return [
        {
            "date": value.isoformat(),
            "contract": contract,
            "open": 100.0 + index,
            "high": 106.0 + index,
            "low": 99.0 + index,
            "close": 104.0 + index,
            "volume": 1000.0,
        }
        for index, value in enumerate(days)
    ]


def sentiment_rows(days: list[date]) -> list[dict]:
    rows = []
    for index, value in enumerate(days):
        call_volume = 1000
        call_oi = 2000
        put_volume = 1000 + index * 5
        put_oi = 2000 + index * 10
        rows.append(
            {
                "date": value.isoformat(),
                "product": "TXO",
                "contract_scope": "monthly_and_weekly_combined",
                "put_volume": put_volume,
                "call_volume": call_volume,
                "put_call_volume_ratio": put_volume / call_volume,
                "put_open_interest": put_oi,
                "call_open_interest": call_oi,
                "put_call_open_interest_ratio": put_oi / call_oi,
                "publication_at": None,
                "publication_time_status": "UNKNOWN",
                "qualification_eligible": False,
                "observation_status": "complete",
            }
        )
    return rows


def hypothesis(hypothesis_id: str) -> dict:
    return {
        "hypothesis_id": hypothesis_id,
        "parameters": {
            "maximum_round_trips_per_day": 1,
            "end_of_day_flat": True,
        },
    }


class TxoPutCallIntradayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.days = trading_days(129)
        self.config = {
            "evaluation_start_date": self.days[-1].isoformat(),
            "evaluation_end_date": self.days[-1].isoformat(),
            "cost_points_per_side": 6,
            "annualization_periods": 252,
            "point_value_twd": 200,
        }

    def test_open_interest_crowding_uses_only_prior_252_and_goes_long_at_upper_extreme(self) -> None:
        rows = sentiment_rows(self.days)
        rows[-2]["put_open_interest"] = 10000
        rows[-2]["put_call_open_interest_ratio"] = 5.0

        result = evaluate_txo_put_call_intraday(
            day_rows(self.days),
            rows,
            self.config,
            hypothesis(OI_HYPOTHESIS),
        )

        self.assertEqual(result["trade_log"][0]["direction"], "long")
        self.assertEqual(result["trade_log"][0]["sentiment_date"], self.days[-2].isoformat())
        self.assertEqual(result["metrics"]["round_trips"], 1)
        self.assertEqual(result["metrics"]["total_pnl_points"], -8.0)
        self.assertFalse(result["qualification_eligible"])
        self.assertEqual(result["publication_time_status"], "UNKNOWN")

    def test_disagreement_rule_uses_prior_only_ranks_and_exact_point_four_threshold(self) -> None:
        rows = sentiment_rows(self.days)
        rows[-2]["put_volume"] = 5000
        rows[-2]["put_call_volume_ratio"] = 5.0
        rows[-2]["put_open_interest"] = 1000
        rows[-2]["put_call_open_interest_ratio"] = 0.5

        result = evaluate_txo_put_call_intraday(
            day_rows(self.days),
            rows,
            self.config,
            hypothesis(DISAGREEMENT_HYPOTHESIS),
        )

        self.assertEqual(result["trade_log"][0]["direction"], "long")
        self.assertGreaterEqual(result["trade_log"][0]["disagreement_score"], 0.40)

    def test_future_sentiment_cannot_change_prior_day_trade(self) -> None:
        rows = sentiment_rows(self.days)
        rows[-2]["put_open_interest"] = 10000
        rows[-2]["put_call_open_interest_ratio"] = 5.0
        baseline = evaluate_txo_put_call_intraday(
            day_rows(self.days), rows, self.config, hypothesis(OI_HYPOTHESIS)
        )
        rows[-1]["put_open_interest"] = 1
        rows[-1]["put_call_open_interest_ratio"] = 0.0005
        changed = evaluate_txo_put_call_intraday(
            day_rows(self.days), rows, self.config, hypothesis(OI_HYPOTHESIS)
        )

        self.assertEqual(baseline["trade_log"], changed["trade_log"])

    def test_verified_report_published_after_execution_open_stays_cash(self) -> None:
        rows = sentiment_rows(self.days)
        for row in rows:
            row["publication_time_status"] = "verified"
            row["publication_at"] = f"{row['date']}T18:00:00+08:00"
            row["qualification_eligible"] = True
        rows[-2]["put_open_interest"] = 10000
        rows[-2]["put_call_open_interest_ratio"] = 5.0
        rows[-2]["publication_at"] = f"{self.days[-1].isoformat()}T09:00:00+08:00"

        result = evaluate_txo_put_call_intraday(
            day_rows(self.days), rows, self.config, hypothesis(OI_HYPOTHESIS)
        )

        self.assertEqual(result["metrics"]["round_trips"], 0)
        self.assertEqual(result["metrics"]["publication_lag_cash_observations"], 1)

    def test_contract_change_or_expiry_day_stays_cash(self) -> None:
        days = trading_days(129, date(2022, 6, 1))
        prices = day_rows(days, contract="202212")
        prices[-1]["contract"] = "202301"
        rows = sentiment_rows(days)
        rows[-2]["put_open_interest"] = 10000
        rows[-2]["put_call_open_interest_ratio"] = 5.0
        config = {
            **self.config,
            "evaluation_start_date": days[-1].isoformat(),
            "evaluation_end_date": days[-1].isoformat(),
        }

        result = evaluate_txo_put_call_intraday(
            prices, rows, config, hypothesis(OI_HYPOTHESIS)
        )

        self.assertEqual(result["metrics"]["round_trips"], 0)
        self.assertEqual(result["period_log"][0]["end_of_day_position"], 0)

    def test_zero_volume_empty_contract_does_not_block_complete_contract(self) -> None:
        rows = sentiment_rows(self.days)
        rows[-2]["put_open_interest"] = 10000
        rows[-2]["put_call_open_interest_ratio"] = 5.0
        prices = [
            *day_rows(self.days),
            {
                "date": self.days[20].isoformat(),
                "contract": "202506",
                "open": 0.0,
                "high": 0.0,
                "low": 0.0,
                "close": 0.0,
                "volume": 0.0,
            },
        ]

        result = evaluate_txo_put_call_intraday(
            prices, rows, self.config, hypothesis(OI_HYPOTHESIS)
        )

        self.assertEqual(result["metrics"]["round_trips"], 1)

    def test_duplicate_sentiment_conflict_is_rejected(self) -> None:
        rows = sentiment_rows(self.days)
        conflict = {**rows[-2], "put_volume": rows[-2]["put_volume"] + 1}

        with self.assertRaises(TxoPutCallIntradayError) as raised:
            evaluate_txo_put_call_intraday(
                day_rows(self.days),
                [*rows, conflict],
                self.config,
                hypothesis(OI_HYPOTHESIS),
            )

        self.assertEqual(raised.exception.code, "txo_put_call_conflict")

    def test_engine_is_research_only_and_only_accepts_two_frozen_ids(self) -> None:
        self.assertIn("tx-market-wide-options-sentiment-intraday", BACKTEST.SUPPORTED_STRATEGIES)
        self.assertIn("tx-market-wide-options-sentiment-intraday", BACKTEST.RESEARCH_ONLY_ENGINES)
        with self.assertRaises(TxoPutCallIntradayError) as raised:
            evaluate_txo_put_call_intraday(
                day_rows(self.days),
                sentiment_rows(self.days),
                self.config,
                hypothesis("unapproved-formula"),
            )
        self.assertEqual(raised.exception.code, "txo_put_call_hypothesis_unsupported")

    def test_cli_loader_verifies_bounded_immutable_unknown_publication_snapshot(self) -> None:
        rows = sentiment_rows(self.days[:2])
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            data_path = root / "bounded.jsonl"
            data_path.write_text(
                "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
                encoding="utf-8",
            )
            data_hash = hashlib.sha256(data_path.read_bytes()).hexdigest()
            manifest = {
                "source": "taifex",
                "dataset": "PutCallRatio",
                "product": "TXO-PUT-CALL",
                "market": "options",
                "contract_scope": "monthly_and_weekly_combined",
                "ratio_definition": "put_total_divided_by_call_total",
                "publication_at": None,
                "publication_time_status": "UNKNOWN",
                "exploratory_next_trading_day_assumption": True,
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
            manifest_path = root / "bounded.manifest.json"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            manifest_hash = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
            (root / "latest-index.json").write_text(
                json.dumps(
                    {
                        "source": "taifex",
                        "dataset": "PutCallRatio",
                        "product": "TXO-PUT-CALL",
                        "snapshots": [
                            {
                                "requested_start": self.days[0].isoformat(),
                                "requested_end": self.days[1].isoformat(),
                                "manifest_path": str(manifest_path),
                                "manifest_sha256": manifest_hash,
                                "data_path": str(data_path),
                                "data_sha256": data_hash,
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            original = BACKTEST.TXO_PUT_CALL_ROOT
            BACKTEST.TXO_PUT_CALL_ROOT = root
            try:
                loaded, evidence = BACKTEST.load_txo_put_call_market(
                    self.days[0], self.days[1]
                )
            finally:
                BACKTEST.TXO_PUT_CALL_ROOT = original

        self.assertEqual(loaded, rows)
        self.assertEqual(evidence[0]["type"], "txo_put_call_market_manifest")


if __name__ == "__main__":
    unittest.main()
