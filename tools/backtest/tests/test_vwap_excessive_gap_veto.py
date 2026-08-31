from argparse import Namespace
from datetime import date, datetime, timedelta
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.backtest.lib.opening_vwap_observation import (
    evaluate_bull_opening_vwap_observation,
)
from tools.backtest.lib.vwap_excessive_gap_veto import (
    evaluate_vwap_excessive_gap_veto_coverage,
)


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "backtest.py"
SPEC = importlib.util.spec_from_file_location("vwap_gap_veto_backtest_cli", MODULE_PATH)
BACKTEST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BACKTEST)


def market_day(day: date) -> dict:
    return {"date": day.isoformat(), "contract": "202106", "open": 100.0, "close": 100.0}


def minute_day(day: date, first_open: float = 101.0) -> dict:
    start = datetime.combine(day, datetime.min.time(), tzinfo=BACKTEST.TAIPEI).replace(hour=8, minute=46)
    bars = []
    for index in range(300):
        bar_open = first_open if index == 0 else 100.0
        close = 101.0 if index == 29 else 100.0
        bars.append(
            {
                "timestamp": (start + timedelta(minutes=index)).isoformat(),
                "open": bar_open,
                "high": max(bar_open, close),
                "low": min(bar_open, close),
                "close": close,
                "volume": 1.0,
            }
        )
    return {"date": day.isoformat(), "contract": "TXFR1", "bars": bars}


def parameters() -> dict:
    return {
        "base_signal": {
            "specialist": "bull_long",
            "observation_start_timestamp": "08:46",
            "observation_end_timestamp": "09:15",
            "required_complete_bars": 30,
            "bar_price_formula": "typical_price_hlc3",
            "weighting_field": "volume",
            "comparison": "close_strictly_above_vwap",
            "entry_timestamp": "09:16",
            "exit_timestamp": "13:45",
        },
        "gap_veto": {
            "current_open_source": "completed_08_46_bar_open",
            "prior_close_source": "previous_complete_day_same_front_contract_close",
            "maximum_previous_to_execution_calendar_gap_days": 4,
            "require_same_daily_front_contract": True,
            "gap_formula": "current_0846_open_divided_by_prior_same_contract_close_minus_one",
            "history_value": "absolute_gap_return",
            "history_excludes_current_day": True,
            "reference_observations": 252,
            "minimum_prior_observations": 126,
            "upper_percentile": 0.80,
            "percentile_method": "linear_interpolation",
            "veto_comparison": "signed_gap_strictly_greater_than_prior_absolute_gap_threshold",
            "negative_zero_or_non_excessive_gap_result": "retain_base_long",
            "missing_ambiguous_or_contract_change_result": "cash",
        },
    }


def synthetic_inputs() -> tuple[list[dict], list[dict], list[dict], list[date]]:
    days = [date(2021, 1, 1) + timedelta(days=index) for index in range(129)]
    series = [market_day(day) for day in days]
    minutes = [minute_day(day) for day in days]
    minutes[-2] = minute_day(days[-2], 102.0)
    minutes[-1] = minute_day(days[-1], 98.0)
    regimes = [
        {"direction": "uncertain", "volatility": "uncertain"}
        for _ in days
    ]
    regimes[-2:] = [
        {"direction": "Bull", "volatility": "Normal"},
        {"direction": "Bull", "volatility": "Normal"},
    ]
    return series, minutes, regimes, days


class VwapExcessiveGapVetoTests(unittest.TestCase):
    def test_health_exposes_gap_veto_as_coverage_only(self):
        payload, code = BACKTEST.command_health(Namespace())

        self.assertEqual(code, 0)
        self.assertTrue(
            payload["data"]["research_regime_coverage_precheck"][
                "vwap_excessive_gap_veto_exact_event_count"
            ]
        )
        self.assertIn(
            "tx-bull-opening-vwap-excessive-positive-gap-veto-intraday",
            payload["data"]["coverage_only_engines"],
        )
        self.assertNotIn(
            "tx-bull-opening-vwap-excessive-positive-gap-veto-intraday",
            payload["data"]["supported_strategies"],
        )

    def test_shared_opening_observation_exposes_first_open_and_acceptance(self):
        trading_day = date(2021, 1, 4)
        observation = evaluate_bull_opening_vwap_observation(
            trading_day,
            minute_day(trading_day, 102.0),
        )

        self.assertTrue(observation.accepted)
        self.assertEqual(observation.reason, "bull_opening_vwap_acceptance")
        self.assertEqual(observation.first_open, 102.0)
        self.assertGreater(observation.signal_close, observation.opening_vwap)

    def test_positive_excess_gap_vetoes_but_negative_gap_retains(self):
        series, minutes, regimes, days = synthetic_inputs()
        result = evaluate_vwap_excessive_gap_veto_coverage(
            series=series,
            regime_tags=regimes,
            minute_days=minutes,
            parameters=parameters(),
            evaluation_start=days[0],
            evaluation_end=days[-1],
            recent_windows=[{"name": "recent", "start": days[0].isoformat(), "end": days[-1].isoformat()}],
            minimum_recent_window_events={"recent": 1},
        )

        self.assertEqual(result["raw_bull_vwap_opportunities"], 2)
        self.assertEqual(result["threshold_ready_opportunities"], 2)
        self.assertEqual(result["eligible_long_events"], 1)
        self.assertEqual(result["vetoed_conflict_events"], 1)
        self.assertEqual(result["recent_window_event_counts"], {"recent": 1})
        self.assertEqual(result["recent_window_veto_counts"], {"recent": 1})
        self.assertEqual(result["future_gap_observations_used"], 0)
        self.assertFalse(result["performance_metrics_calculated"])
        self.assertFalse(result["signal_generated"])

    def test_frozen_candidate_is_coverage_only(self):
        root = Path(__file__).resolve().parents[3]
        candidate_path = root / "workspace/research/cycles/research-20260831-vwap-excessive-gap-veto/candidates/tx-bull-opening-vwap-excessive-positive-gap-veto-0.1.0.yaml"
        candidate, _, _ = BACKTEST.load_yaml(str(candidate_path), "Research Candidate")
        profile = BACKTEST.research_coverage_profile(candidate)

        self.assertEqual(profile["engine_id"], "tx-bull-opening-vwap-excessive-positive-gap-veto-intraday")
        self.assertEqual(profile["parameters"]["gap_veto"]["upper_percentile"], 0.80)
        self.assertIn(profile["engine_id"], BACKTEST.COVERAGE_ONLY_ENGINES)
        self.assertNotIn(profile["engine_id"], BACKTEST.SUPPORTED_STRATEGIES)
        self.assertNotIn(profile["engine_id"], BACKTEST.RESEARCH_HYPOTHESIS_ENGINES)

        with patch.object(
            BACKTEST,
            "load_run_subject",
            return_value=(candidate, candidate_path, "candidate-hash", candidate["strategy_id"], candidate["version"], "research_hypothesis"),
        ):
            with self.assertRaises(BACKTEST.CliError) as error:
                BACKTEST.command_run(
                    Namespace(strategy=None, version=None, hypothesis_file=str(candidate_path), data="TX", config="never-loaded.yaml")
                )
        self.assertEqual(error.exception.error_code, "strategy_unsupported")

    def test_public_coverage_cli_counts_veto_without_performance(self):
        repository = Path(__file__).resolve().parents[3]
        candidate_path = repository / "workspace/research/cycles/research-20260831-vwap-excessive-gap-veto/candidates/tx-bull-opening-vwap-excessive-positive-gap-veto-0.1.0.yaml"
        config_path = repository / "workspace/research/cycles/research-20260831-vwap-excessive-gap-veto/configs/pre-holdout-coverage.yaml"
        candidate, _, _ = BACKTEST.load_yaml(str(candidate_path), "Research Candidate")
        config, _, _ = BACKTEST.load_yaml(str(config_path), "Coverage Config")
        series, minutes, _, days = synthetic_inputs()
        raw_tags = [{"direction": "uncertain", "volatility": "uncertain"} for _ in days]
        raw_tags[-3:-1] = [
            {"direction": "Bull", "volatility": "Normal"},
            {"direction": "Bull", "volatility": "Normal"},
        ]
        with tempfile.TemporaryDirectory() as temporary:
            temporary_root = Path(temporary)
            output_path = "workspace/research/cycles/vwap-gap-veto/coverage.json"
            with (
                patch.object(BACKTEST, "ROOT", temporary_root),
                patch.object(BACKTEST, "load_yaml", side_effect=lambda _path, label: ((candidate, temporary_root / "candidate.yaml", "candidate-hash") if label == "Research Candidate" else (config, temporary_root / "config.yaml", "config-hash"))),
                patch.object(BACKTEST, "load_regime_spec", return_value=({"regime_spec_id": "tx-daily-two-dimensional", "version": "1.0.0"}, temporary_root / "regime.yaml", "regime-hash")),
                patch.object(BACKTEST, "load_product_spec", return_value=({"product": "TX", "point_value_twd": 200}, temporary_root / "product.json", "product-hash")),
                patch.object(BACKTEST, "validate_product_alignment", return_value=None),
                patch.object(BACKTEST, "load_bounded_market_snapshot", return_value=([], [{"type": "market_manifest", "sha256": "market-hash"}])),
                patch.object(BACKTEST, "front_series", return_value=series),
                patch.object(BACKTEST, "load_shioaji_minute_market", return_value=(minutes, [{"type": "minute_manifest", "sha256": "minute-hash"}])),
                patch.object(BACKTEST, "tag_regimes", return_value=raw_tags),
            ):
                payload, code = BACKTEST.command_coverage(
                    Namespace(candidate="candidate.yaml", data="TX", config="config.yaml", output=output_path)
                )

            artifact = json.loads((temporary_root / output_path).read_text(encoding="utf-8"))
            self.assertEqual(code, 0)
            self.assertEqual(payload["data"]["decision"], "coverage_insufficient")
            self.assertEqual(payload["data"]["coverage"]["eligible_long_events"], 1)
            self.assertEqual(payload["data"]["coverage"]["vetoed_conflict_events"], 1)
            self.assertIn("minimum_vetoed_conflict_events", payload["data"]["coverage"]["failed_gates"])
            self.assertFalse(artifact["performance_metrics_calculated"])
            self.assertFalse(artifact["signal_generated"])
            serialized = json.dumps(artifact, sort_keys=True).lower()
            self.assertNotIn("net_pnl", serialized)
            self.assertNotIn("win_rate", serialized)
            self.assertNotIn("sharpe", serialized)


if __name__ == "__main__":
    unittest.main()
