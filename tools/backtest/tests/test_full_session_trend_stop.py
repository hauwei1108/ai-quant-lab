from argparse import Namespace
from datetime import date, timedelta
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.backtest.lib.full_session_trend_stop import (
    evaluate_full_session_trend_stop_coverage,
    evaluate_tmf_bull_trend_paper,
)


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "backtest.py"
SPEC = importlib.util.spec_from_file_location("full_session_trend_stop_cli", MODULE_PATH)
BACKTEST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BACKTEST)


def frozen_parameters() -> dict:
    return {
        "fast_window": 20,
        "slow_window": 120,
        "maximum_holding_trading_days": 20,
        "minimum_trading_days_to_expiry": 3,
        "fixed_stop_points": 1200,
        "entry_timing": "next_tradable_session_open_after_completed_day_signal",
        "stop_active_sessions": ["day", "night"],
        "closed_gap_fill": "next_tradable_session_open",
        "trailing_stop": "forbidden",
        "take_profit": "forbidden",
        "stop_rearm": "reset_required_before_new_entry",
        "reset_condition": "completed_Regime_not_Bull_or_fast_not_above_slow",
    }


def synthetic_inputs():
    days = [date(2025, 1, 1) + timedelta(days=index) for index in range(160)]
    series = []
    day_rows = []
    night_rows = []
    tags = []
    for index, trading_day in enumerate(days):
        close = 20000.0 if index < 120 else 20000.0 + (index - 119) * 100.0
        series.append(
            {
                "date": trading_day.isoformat(),
                "contract": "202512",
                "open": close - 20,
                "high": close + 100,
                "low": close - 100,
                "close": close,
                "trading_days_to_last_trading_day": 10,
            }
        )
        common = {
            "date": trading_day.isoformat(),
            "contract": "202512",
            "open": close,
            "high": close + 200,
            "low": close - 200,
            "close": close + 50,
        }
        day_rows.append(dict(common))
        night = dict(common)
        if index == 125:
            night["open"] = 20000.0
            night["high"] = 20100.0
            night["low"] = 18000.0
            night["close"] = 19000.0
        night_rows.append(night)
        direction = (
            "Bull"
            if 120 <= index <= 129 or 131 <= index <= 144
            else "Sideway"
        )
        tags.append({"direction": direction, "volatility": "Normal"})
    return days, series, tags, day_rows, night_rows


class FullSessionTrendStopTests(unittest.TestCase):
    def test_public_paper_study_rejects_contract_changes_before_reading_data(self):
        root = Path(__file__).resolve().parents[3]
        study = root / "workspace/research/cycles/research-20260915-bull-trend-paper-stop"
        hypothesis, path, sha, name, version = BACKTEST.load_research_hypothesis(str(study / "hypothesis-0.3.0.yaml"))
        config, config_path, config_sha = BACKTEST.load_yaml(str(study / "baseline-0.3.0.yaml"), "config")
        for field, invalid in (("planned_loss_twd_per_contract", 12000), ("fixed_stop_points", 1200), ("end_date", "2026-08-19"), ("product", "TX"), ("engine_id", "different-engine")):
            with self.subTest(field=field):
                changed = dict(config, **{field:invalid})
                with patch.object(BACKTEST, "load_run_subject", return_value=(hypothesis,path,sha,name,version,"research_hypothesis")), patch.object(BACKTEST,"load_yaml",return_value=(changed,config_path,config_sha)), patch.object(BACKTEST,"load_bounded_market_snapshot") as market:
                    with self.assertRaises(BACKTEST.CliError) as error:
                        BACKTEST.command_run(Namespace(hypothesis_file=str(path),strategy=None,version=None,data="TMF",config=str(config_path)))
                    self.assertEqual(error.exception.error_code,"paper_trend_contract_invalid")
                    market.assert_not_called()

    def paper_inputs(self):
        days, series, tags, day_rows, night_rows = synthetic_inputs()
        parameters = frozen_parameters()
        parameters["fixed_stop_points"] = 584
        return days, {"day_series": series, "regime_tags": tags, "day_contract_rows": day_rows, "night_contract_rows": night_rows, "parameters": parameters, "evaluation_start": days[120], "evaluation_end": days[-1], "coverage_windows": [{"name": "sample", "start": days[120].isoformat(), "end": days[-1].isoformat()}]}

    def test_paper_stop_includes_stress_cost_and_preserves_rearm(self):
        days, inputs = self.paper_inputs()
        baseline = evaluate_tmf_bull_trend_paper(**inputs, cost_points_per_side=6)
        stress = evaluate_tmf_bull_trend_paper(**inputs, cost_points_per_side=8)
        self.assertEqual(stress["metrics"]["round_trips"], 2)
        self.assertEqual(stress["round_trip_log"][0]["net_pnl_points"] * 10, -6000)
        self.assertEqual(stress["round_trip_log"][0]["exit_session"], "night")
        self.assertEqual(stress["round_trip_log"][0]["signal_date"], days[120].isoformat())
        self.assertEqual(stress["round_trip_log"][0]["entry_date"], days[121].isoformat())
        self.assertEqual(baseline["metrics"]["net_pnl_points"] - stress["metrics"]["net_pnl_points"], 8)
        self.assertEqual(stress["rearmed_entries"], 1)
        self.assertFalse(stress["signal_generated"])

    def test_gap_loss_is_not_clipped_to_the_planned_stop(self):
        _, inputs = self.paper_inputs()
        inputs["night_contract_rows"][125]["open"] = 19000
        result = evaluate_tmf_bull_trend_paper(**inputs, cost_points_per_side=8)
        trade = result["round_trip_log"][0]
        self.assertEqual(trade["exit_price"], 19000)
        self.assertEqual(trade["net_pnl_points"] * 10, -12160)
        self.assertEqual(trade["gap_loss_overrun_points"], 616)
        self.assertEqual(result["planned_loss_overrun_observations"], 1)

    def test_unknown_regime_does_not_rearm_a_stopped_strategy(self):
        days, inputs = self.paper_inputs()
        # After the stop, the only apparent reset is unavailable/unknown
        # classification. Once Bull returns, the original stop must stay latched.
        inputs["evaluation_end"] = days[140]
        for uncertain in ({}, {"direction": "uncertain", "volatility": "Normal"},
                          {"direction": "Bull", "volatility": "uncertain"}):
            with self.subTest(uncertain=uncertain):
                inputs["regime_tags"][130] = uncertain
                result = evaluate_tmf_bull_trend_paper(**inputs, cost_points_per_side=8)
                self.assertEqual(result["metrics"]["round_trips"], 1)
                self.assertEqual(result["reset_observations"], 0)
                self.assertEqual(result["rearmed_entries"], 0)
                self.assertEqual(result["incomplete_open_positions"], 0)

    def test_performance_does_not_close_positions_using_after_cutoff_prices(self):
        days, inputs = self.paper_inputs()
        inputs["evaluation_end"] = days[124]
        result = evaluate_tmf_bull_trend_paper(**inputs, cost_points_per_side=8)
        self.assertEqual(result["metrics"]["round_trips"], 0)
        self.assertEqual(result["incomplete_open_positions"], 1)
        self.assertEqual(result["round_trip_log"], [])

    def test_stop_latches_until_reset_then_rearms(self):
        days, series, tags, day_rows, night_rows = synthetic_inputs()
        result = evaluate_full_session_trend_stop_coverage(
            day_series=series,
            regime_tags=tags,
            day_contract_rows=day_rows,
            night_contract_rows=night_rows,
            parameters=frozen_parameters(),
            evaluation_start=days[120],
            evaluation_end=days[-1],
            coverage_windows=[{"name": "recent", "start": days[120].isoformat(), "end": days[-1].isoformat()}],
        )
        self.assertEqual(result["complete_round_trips"], 2)
        self.assertEqual(result["stop_exits"], 1)
        self.assertEqual(result["reset_observations"], 1)
        self.assertEqual(result["rearmed_entries"], 1)
        self.assertGreater(result["blocked_immediate_reentries"], 0)
        self.assertEqual(result["incomplete_open_positions"], 0)
        self.assertFalse(result["performance_metrics_calculated"])
        self.assertFalse(result["signal_generated"])

    def test_frozen_candidate_is_coverage_only(self):
        root = Path(__file__).resolve().parents[3]
        candidate_path = root / "workspace/research/cycles/research-20260831-bull-slow-trend-fixed-stop/candidates/tx-bull-slow-dual-moving-average-regime-specialist-0.2.0.yaml"
        candidate, _, _ = BACKTEST.load_yaml(str(candidate_path), "Research Candidate")
        profile = BACKTEST.research_coverage_profile(candidate)
        self.assertEqual(profile["engine_id"], "tx-trend-following-full-session-fixed-stop")
        self.assertEqual(profile["parameters"]["fixed_stop_points"], 1200)
        self.assertIn(profile["engine_id"], BACKTEST.COVERAGE_ONLY_ENGINES)
        self.assertNotIn(profile["engine_id"], BACKTEST.SUPPORTED_STRATEGIES)

        with patch.object(
            BACKTEST,
            "load_run_subject",
            return_value=(candidate, candidate_path, "candidate-hash", candidate["strategy_id"], candidate["version"], "research_hypothesis"),
        ):
            with self.assertRaises(BACKTEST.CliError) as error:
                BACKTEST.command_run(Namespace(strategy=None, version=None, hypothesis_file=str(candidate_path), data="TX", config="never-loaded.yaml"))
        self.assertEqual(error.exception.error_code, "strategy_unsupported")

    def test_public_coverage_cli_has_no_performance(self):
        repository = Path(__file__).resolve().parents[3]
        candidate_path = repository / "workspace/research/cycles/research-20260831-bull-slow-trend-fixed-stop/candidates/tx-bull-slow-dual-moving-average-regime-specialist-0.2.0.yaml"
        config_path = repository / "workspace/research/cycles/research-20260831-bull-slow-trend-fixed-stop/configs/tx-coverage.yaml"
        candidate, _, _ = BACKTEST.load_yaml(str(candidate_path), "Research Candidate")
        config, _, _ = BACKTEST.load_yaml(str(config_path), "Backtest Config")
        days, series, tags, day_rows, night_rows = synthetic_inputs()
        with tempfile.TemporaryDirectory() as temporary:
            temporary_root = Path(temporary)
            output_path = "workspace/research/cycles/test/coverage.json"
            with (
                patch.object(BACKTEST, "ROOT", temporary_root),
                patch.object(BACKTEST, "load_yaml", side_effect=lambda _path, label: ((candidate, temporary_root / "candidate.yaml", "candidate-hash") if label == "Research Candidate" else (config, temporary_root / "config.yaml", "config-hash"))),
                patch.object(BACKTEST, "load_regime_spec", return_value=({"regime_spec_id": "tx-daily-two-dimensional", "version": "1.0.0"}, temporary_root / "regime.yaml", "regime-hash")),
                patch.object(BACKTEST, "load_product_spec", return_value=({"product": "TX", "point_value_twd": 200}, temporary_root / "product.json", "product-hash")),
                patch.object(BACKTEST, "validate_product_alignment", return_value=None),
                patch.object(BACKTEST, "load_bounded_market_snapshot", return_value=([], [{"type": "market_manifest", "sha256": "market-hash"}])),
                patch.object(BACKTEST, "front_series", return_value=series),
                patch.object(BACKTEST, "contract_series", side_effect=lambda _rows, session: day_rows if session == "day" else night_rows),
                patch.object(BACKTEST, "apply_contract_expiry_calendar", return_value=None),
                patch.object(BACKTEST, "tag_regimes", return_value=tags),
            ):
                payload, code = BACKTEST.command_coverage(Namespace(candidate="candidate.yaml", data="TX", config="config.yaml", output=output_path))
            artifact = json.loads((temporary_root / output_path).read_text(encoding="utf-8"))
            self.assertEqual(code, 0)
            self.assertEqual(payload["data"]["coverage"]["complete_round_trips"], 2)
            self.assertFalse(artifact["performance_metrics_calculated"])
            self.assertFalse(artifact["signal_generated"])
            serialized = json.dumps(artifact, sort_keys=True).lower()
            self.assertNotIn("net_pnl", serialized)
            self.assertNotIn("sharpe", serialized)

    def test_health_exposes_coverage_only_state_machine(self):
        payload, code = BACKTEST.command_health(Namespace())
        self.assertEqual(code, 0)
        self.assertTrue(payload["data"]["research_regime_coverage_precheck"]["full_session_trend_stop_exact_episode_count"])
        self.assertIn("tx-trend-following-full-session-fixed-stop", payload["data"]["coverage_only_engines"])
        self.assertNotIn("tx-trend-following-full-session-fixed-stop", payload["data"]["supported_strategies"])


if __name__ == "__main__":
    unittest.main()
