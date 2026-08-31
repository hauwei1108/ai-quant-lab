from __future__ import annotations

import unittest
from datetime import date

from tools.backtest.lib.institutional_global_intraday import (
    InstitutionalGlobalIntradayError,
    build_selected_contract_opening_gap_history,
    build_institutional_coverage_signals,
    evaluate_institutional_global_intraday,
    evaluate_institutional_signal,
)


def institutional_day(
    day: str,
    futures_net: int,
    option_direction: int,
    *,
    futures_flow: int = 0,
    option_flow: int = 0,
) -> list[dict]:
    futures_base = 100
    option_base = 100
    return [
        {
            "date": day,
            "market": "futures",
            "product": "TX",
            "option_type": None,
            "investor": "foreign",
            "long_deal_volume": 100 + max(futures_flow, 0),
            "short_deal_volume": 100 + max(-futures_flow, 0),
            "long_open_interest": futures_base + max(futures_net, 0),
            "short_open_interest": futures_base + max(-futures_net, 0),
            "observation_status": "complete",
        },
        {
            "date": day,
            "market": "options",
            "product": "TXO",
            "option_type": "call",
            "investor": "foreign",
            "long_deal_volume": 100 + max(option_flow, 0),
            "short_deal_volume": 100 + max(-option_flow, 0),
            "long_open_interest": option_base + max(option_direction, 0),
            "short_open_interest": option_base + max(-option_direction, 0),
            "observation_status": "complete",
        },
        {
            "date": day,
            "market": "options",
            "product": "TXO",
            "option_type": "put",
            "investor": "foreign",
            "long_deal_volume": 100 + max(-option_flow, 0),
            "short_deal_volume": 100 + max(option_flow, 0),
            "long_open_interest": option_base + max(-option_direction, 0),
            "short_open_interest": option_base + max(option_direction, 0),
            "observation_status": "complete",
        },
    ]


class InstitutionalGlobalIntradayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.institutional_rows = [
            row
            for day, futures_net in (
                ("2026-07-27", 10),
                ("2026-07-28", 20),
                ("2026-07-29", 30),
                ("2026-07-30", 60),
            )
            for row in institutional_day(day, futures_net, 20)
        ]
        self.us_rows = [
            {"date": "2026-07-27", "sp500_close": 100.0, "nasdaq_close": 200.0, "vix_close": 20.0},
            {"date": "2026-07-28", "sp500_close": 101.0, "nasdaq_close": 202.0, "vix_close": 19.0},
            {"date": "2026-07-29", "sp500_close": 102.0, "nasdaq_close": 204.0, "vix_close": 18.0},
            {"date": "2026-07-30", "sp500_close": 98.0, "nasdaq_close": 196.0, "vix_close": 22.0},
        ]
        self.day_rows = [
            {"date": "2026-07-28", "contract": "202608", "open": 100.0, "high": 110.0, "low": 90.0, "close": 100.0},
            {"date": "2026-07-29", "contract": "202608", "open": 100.0, "high": 110.0, "low": 90.0, "close": 100.0},
            {"date": "2026-07-30", "contract": "202608", "open": 100.0, "high": 110.0, "low": 90.0, "close": 100.0},
            {"date": "2026-07-31", "contract": "202608", "open": 100.0, "high": 112.0, "low": 99.0, "close": 110.0},
        ]
        self.night_rows = [
            {"date": day, "contract": "202608", "open": 100.0, "close": 100.0}
            for day in ("2026-07-27", "2026-07-28", "2026-07-29", "2026-07-30")
        ]
        self.config = {
            "evaluation_start_date": "2026-07-31",
            "evaluation_end_date": "2026-07-31",
            "cost_points_per_side": 1,
            "annualization_periods": 252,
            "point_value_twd": 200,
        }
        self.hypothesis = {
            "parameters": {
                "mechanism": "foreign_overrides_us_with_options_confirmation",
                "minimum_prior_position_observations": 2,
                "position_lookback_observations": 3,
                "position_strength_percentile": 0.50,
                "minimum_prior_us_observations": 2,
                "strong_move_lookback_observations": 3,
                "strong_move_percentile": 0.50,
                "minimum_prior_gap_observations": 2,
                "gap_lookback_observations": 3,
                "maximum_directional_gap_percentile": 0.70,
                "stop_range_lookback_days": 2,
                "stop_range_multiple": 1.0,
                "maximum_calendar_gap_days": 4,
                "require_futures_position_and_change_agreement": True,
                "end_of_day_flat": True,
                "maximum_round_trips_per_day": 1,
            }
        }

    def test_opening_gap_history_follows_selected_contract_across_rolls(self) -> None:
        day_rows = [
            {"date": "2026-07-20", "contract": "202608", "open": 100.0, "close": 100.0},
            {"date": "2026-07-21", "contract": "202608", "open": 101.0, "close": 101.0},
            {"date": "2026-07-22", "contract": "202609", "open": 200.0, "close": 200.0},
            {"date": "2026-07-23", "contract": "202609", "open": 202.0, "close": 202.0},
        ]
        night_rows = [
            {"date": "2026-07-20", "contract": "202608"},
            {"date": "2026-07-22", "contract": "202609"},
        ]

        history = build_selected_contract_opening_gap_history(
            day_rows,
            night_rows,
            maximum_calendar_gap_days=4,
        )

        self.assertEqual([item["date"] for item in history], ["2026-07-21", "2026-07-23"])
        self.assertAlmostEqual(history[0]["absolute_gap"], 0.01)
        self.assertAlmostEqual(history[1]["absolute_gap"], 0.01)

    def test_batch_coverage_signal_matches_single_day_parent_signal(self) -> None:
        hypothesis = {
            **self.hypothesis,
            "parameters": {
                **self.hypothesis["parameters"],
                "mechanism": "foreign_options_agreement_only",
            },
        }
        expected = evaluate_institutional_signal(
            self.day_rows,
            self.night_rows,
            self.institutional_rows,
            [],
            self.config,
            hypothesis,
            "2026-07-31",
        )
        batch = build_institutional_coverage_signals(
            self.day_rows,
            self.night_rows,
            self.institutional_rows,
            self.config,
            hypothesis,
            [date(2026, 7, 31)],
        )
        self.assertEqual(batch["2026-07-31"], expected)

    def test_foreign_direction_can_override_us_when_foreign_options_confirm(self) -> None:
        result = evaluate_institutional_global_intraday(
            self.day_rows,
            self.night_rows,
            self.institutional_rows,
            self.us_rows,
            self.config,
            self.hypothesis,
            minute_days=None,
        )

        self.assertEqual(result["metrics"]["round_trips"], 1)
        self.assertEqual(result["metrics"]["total_gross_pnl_points"], 10.0)
        self.assertEqual(result["metrics"]["total_pnl_points"], 8.0)
        self.assertEqual(result["trade_log"][0]["direction"], "long")
        self.assertEqual(result["trade_log"][0]["us_direction"], -1)
        self.assertEqual(result["trade_log"][0]["foreign_options_direction"], 1)
        self.assertEqual(result["trade_log"][0]["exit_reason"], "day_close")
        self.assertEqual(result["period_log"][0]["end_of_day_position"], 0)

    def test_regime_attribution_uses_only_the_prior_completed_day(self) -> None:
        regime_tags = [
            {
                "date": "2026-07-30",
                "direction": "Bear",
                "volatility": "High",
                "evidence": {},
            },
            {
                "date": "2026-07-31",
                "direction": "Bull",
                "volatility": "Low",
                "evidence": {},
            },
        ]

        result = evaluate_institutional_global_intraday(
            self.day_rows,
            self.night_rows,
            self.institutional_rows,
            self.us_rows,
            self.config,
            self.hypothesis,
            minute_days=None,
            regime_tags=regime_tags,
        )

        self.assertEqual(result["period_log"][0]["regime_date"], "2026-07-30")
        self.assertEqual(result["period_log"][0]["regime_direction"], "Bear")
        self.assertEqual(result["period_log"][0]["regime_volatility"], "High")
        self.assertEqual(result["trade_log"][0]["regime_date"], "2026-07-30")
        self.assertEqual(result["regime_evidence"]["attribution_lag"], "prior_completed_day")
        self.assertFalse(result["regime_evidence"]["uses_execution_day_regime"])
        self.assertTrue(result["regime_evidence"]["attribution_only"])
        self.assertEqual(
            result["regime_evidence"]["by_regime"]["Bear|High"]["round_trips"],
            1,
        )
        self.assertEqual(
            result["regime_evidence"]["by_regime"]["Bear|High"]["net_pnl_points"],
            8.0,
        )
        self.assertEqual(
            result["regime_evidence"]["by_regime"]["Bear|High"]["long_net_pnl_points"],
            8.0,
        )
        self.assertEqual(
            result["regime_evidence"]["by_regime"]["Bear|High"]["short_net_pnl_points"],
            0.0,
        )
        self.assertNotIn("Bull|Low", result["regime_evidence"]["by_regime"])

    def test_explicit_regime_gate_allows_only_bull_high_short_without_changing_ungated_rules(
        self,
    ) -> None:
        institutional_rows = [
            row
            for day, futures_net in (
                ("2026-07-27", -10),
                ("2026-07-28", -20),
                ("2026-07-29", -30),
                ("2026-07-30", -60),
            )
            for row in institutional_day(day, futures_net, -20)
        ]
        gated_hypothesis = {
            **self.hypothesis,
            "regime_eligibility": {
                "applicable": [
                    {
                        "direction": "Bull",
                        "volatility": ["High"],
                        "allowed_positions": ["short"],
                    }
                ],
                "no_matching_regime_result": "cash",
            },
            "parameters": {
                **self.hypothesis["parameters"],
                "mechanism": "foreign_options_agreement_only",
                "regime_gate_enabled": True,
            },
        }
        allowed_tags = [
            {"date": "2026-07-30", "direction": "Bull", "volatility": "High"},
            {"date": "2026-07-31", "direction": "Bear", "volatility": "Low"},
        ]
        blocked_tags = [
            {"date": "2026-07-30", "direction": "Bull", "volatility": "Normal"},
            {"date": "2026-07-31", "direction": "Bull", "volatility": "High"},
        ]

        allowed = evaluate_institutional_global_intraday(
            self.day_rows,
            self.night_rows,
            institutional_rows,
            self.us_rows,
            self.config,
            gated_hypothesis,
            minute_days=None,
            regime_tags=allowed_tags,
        )
        blocked = evaluate_institutional_global_intraday(
            self.day_rows,
            self.night_rows,
            institutional_rows,
            self.us_rows,
            self.config,
            gated_hypothesis,
            minute_days=None,
            regime_tags=blocked_tags,
        )
        long_signal_blocked = evaluate_institutional_global_intraday(
            self.day_rows,
            self.night_rows,
            self.institutional_rows,
            self.us_rows,
            self.config,
            gated_hypothesis,
            minute_days=None,
            regime_tags=allowed_tags,
        )
        unchanged_ungated = evaluate_institutional_global_intraday(
            self.day_rows,
            self.night_rows,
            institutional_rows,
            self.us_rows,
            self.config,
            {
                **self.hypothesis,
                "parameters": {
                    **self.hypothesis["parameters"],
                    "mechanism": "foreign_options_agreement_only",
                },
            },
            minute_days=None,
            regime_tags=blocked_tags,
        )

        self.assertEqual(allowed["metrics"]["round_trips"], 1)
        self.assertEqual(allowed["trade_log"][0]["direction"], "short")
        self.assertEqual(blocked["metrics"]["round_trips"], 0)
        self.assertTrue(blocked["period_log"][0]["regime_gate_blocked"])
        self.assertEqual(
            blocked["regime_evidence"]["blocked_candidate_signals"],
            1,
        )
        self.assertEqual(
            blocked["regime_evidence"]["by_regime"]["Bull|Normal"][
                "blocked_candidate_signals"
            ],
            1,
        )
        self.assertFalse(blocked["regime_evidence"]["attribution_only"])
        self.assertEqual(long_signal_blocked["metrics"]["round_trips"], 0)
        self.assertTrue(long_signal_blocked["period_log"][0]["regime_gate_blocked"])
        self.assertEqual(unchanged_ungated["metrics"]["round_trips"], 1)
        self.assertTrue(unchanged_ungated["regime_evidence"]["attribution_only"])

    def test_transaction_flow_agreement_uses_prior_completed_observation_and_flats_at_close(self) -> None:
        institutional_rows = [
            row
            for day, futures_flow, option_flow in (
                ("2026-07-27", 5, 5),
                ("2026-07-28", -10, -10),
                ("2026-07-29", 15, 15),
                ("2026-07-30", 60, 40),
                ("2026-07-31", -100, -100),
            )
            for row in institutional_day(
                day,
                10,
                0,
                futures_flow=futures_flow,
                option_flow=option_flow,
            )
        ]
        hypothesis = {
            "parameters": {
                **self.hypothesis["parameters"],
                "mechanism": "foreign_transaction_flow_agreement",
                "minimum_prior_flow_observations": 2,
                "flow_lookback_observations": 3,
                "flow_strength_percentile": 0.50,
                "require_futures_position_and_change_agreement": False,
                "require_futures_and_options_flow_agreement": True,
            }
        }

        result = evaluate_institutional_global_intraday(
            self.day_rows,
            self.night_rows,
            institutional_rows,
            self.us_rows,
            self.config,
            hypothesis,
            minute_days=None,
        )

        self.assertEqual(result["metrics"]["round_trips"], 1)
        self.assertEqual(result["trade_log"][0]["institutional_date"], "2026-07-30")
        self.assertEqual(result["trade_log"][0]["direction"], "long")
        self.assertEqual(result["trade_log"][0]["futures_flow_direction"], 1)
        self.assertEqual(result["trade_log"][0]["foreign_options_flow_direction"], 1)
        self.assertEqual(result["metrics"]["maximum_daily_round_trips_observed"], 1)
        self.assertEqual(result["period_log"][0]["end_of_day_position"], 0)

    def test_position_unwind_follows_confirmed_exit_flow_and_flats_at_close(self) -> None:
        institutional_rows = [
            row
            for day, futures_net, option_flow in (
                ("2026-07-27", 20, 5),
                ("2026-07-28", 40, 5),
                ("2026-07-29", 80, 5),
                ("2026-07-30", 50, -40),
                ("2026-07-31", 150, 100),
            )
            for row in institutional_day(
                day,
                futures_net,
                0,
                option_flow=option_flow,
            )
        ]
        hypothesis = {
            "parameters": {
                **self.hypothesis["parameters"],
                "mechanism": "foreign_position_unwind_with_options_flow",
                "require_futures_position_and_change_agreement": False,
                "require_futures_and_options_flow_agreement": True,
            }
        }
        falling_day = [dict(row) for row in self.day_rows]
        falling_day[-1].update({"high": 101.0, "low": 88.0, "close": 90.0})

        result = evaluate_institutional_global_intraday(
            falling_day,
            self.night_rows,
            institutional_rows,
            self.us_rows,
            self.config,
            hypothesis,
            minute_days=None,
        )

        self.assertEqual(result["metrics"]["round_trips"], 1)
        self.assertEqual(result["trade_log"][0]["institutional_date"], "2026-07-30")
        self.assertEqual(result["trade_log"][0]["direction"], "short")
        self.assertEqual(result["trade_log"][0]["foreign_options_flow_direction"], -1)
        self.assertEqual(result["metrics"]["maximum_daily_round_trips_observed"], 1)
        self.assertEqual(result["period_log"][0]["end_of_day_position"], 0)

    def test_flow_against_large_position_follows_confirmed_flow_and_flats_at_close(self) -> None:
        institutional_rows = [
            row
            for day, futures_net, futures_flow, option_flow in (
                ("2026-07-27", 20, 5, 5),
                ("2026-07-28", 40, 10, 5),
                ("2026-07-29", 80, 15, 5),
                ("2026-07-30", 70, -60, -40),
                ("2026-07-31", 150, 100, 100),
            )
            for row in institutional_day(
                day,
                futures_net,
                0,
                futures_flow=futures_flow,
                option_flow=option_flow,
            )
        ]
        hypothesis = {
            "parameters": {
                **self.hypothesis["parameters"],
                "mechanism": "foreign_flow_position_disagreement",
                "minimum_prior_flow_observations": 2,
                "flow_lookback_observations": 3,
                "flow_strength_percentile": 0.50,
                "require_futures_position_and_change_agreement": False,
                "require_futures_and_options_flow_agreement": True,
            }
        }
        falling_day = [dict(row) for row in self.day_rows]
        falling_day[-1].update({"high": 101.0, "low": 88.0, "close": 90.0})

        result = evaluate_institutional_global_intraday(
            falling_day,
            self.night_rows,
            institutional_rows,
            self.us_rows,
            self.config,
            hypothesis,
            minute_days=None,
        )

        self.assertEqual(result["metrics"]["round_trips"], 1)
        self.assertEqual(result["trade_log"][0]["institutional_date"], "2026-07-30")
        self.assertEqual(result["trade_log"][0]["direction"], "short")
        self.assertEqual(result["trade_log"][0]["futures_direction"], 1)
        self.assertEqual(result["trade_log"][0]["futures_flow_direction"], -1)
        self.assertEqual(result["trade_log"][0]["foreign_options_flow_direction"], -1)
        self.assertEqual(result["metrics"]["maximum_daily_round_trips_observed"], 1)
        self.assertEqual(result["period_log"][0]["end_of_day_position"], 0)

    def test_unusually_large_opening_move_in_signal_direction_stays_cash(self) -> None:
        gapped = [dict(row) for row in self.day_rows]
        gapped[-1].update({"open": 120.0, "high": 125.0, "low": 119.0, "close": 124.0})

        result = evaluate_institutional_global_intraday(
            gapped,
            self.night_rows,
            self.institutional_rows,
            self.us_rows,
            self.config,
            self.hypothesis,
            minute_days=None,
        )

        self.assertEqual(result["metrics"]["round_trips"], 0)
        self.assertEqual(result["metrics"]["opening_gap_blocks"], 1)

    def test_missing_opening_gap_history_stays_cash(self) -> None:
        hypothesis = {
            "parameters": {
                **self.hypothesis["parameters"],
                "minimum_prior_gap_observations": 3,
            }
        }

        result = evaluate_institutional_global_intraday(
            self.day_rows,
            self.night_rows,
            self.institutional_rows,
            self.us_rows,
            self.config,
            hypothesis,
            minute_days=None,
        )

        self.assertEqual(result["metrics"]["round_trips"], 0)
        self.assertEqual(result["metrics"]["missing_gap_history_cash_observations"], 1)

    def test_stale_us_close_cannot_confirm_foreign_direction(self) -> None:
        stale_us = [
            {"date": "2026-07-17", "sp500_close": 100.0, "nasdaq_close": 200.0, "vix_close": 20.0},
            {"date": "2026-07-18", "sp500_close": 101.0, "nasdaq_close": 202.0, "vix_close": 19.0},
            {"date": "2026-07-19", "sp500_close": 102.0, "nasdaq_close": 204.0, "vix_close": 18.0},
            {"date": "2026-07-20", "sp500_close": 106.0, "nasdaq_close": 212.0, "vix_close": 15.0},
        ]
        hypothesis = {
            "parameters": {
                **self.hypothesis["parameters"],
                "mechanism": "foreign_us_agreement_only",
            }
        }

        result = evaluate_institutional_global_intraday(
            self.day_rows,
            self.night_rows,
            self.institutional_rows,
            stale_us,
            self.config,
            hypothesis,
            minute_days=None,
        )

        self.assertEqual(result["metrics"]["round_trips"], 0)
        self.assertEqual(result["metrics"]["stale_us_observations"], 1)

    def test_expired_execution_contract_stays_cash(self) -> None:
        expired_days = [{**row, "contract": "202607"} for row in self.day_rows]
        expired_nights = [{**row, "contract": "202607"} for row in self.night_rows]

        result = evaluate_institutional_global_intraday(
            expired_days,
            expired_nights,
            self.institutional_rows,
            self.us_rows,
            self.config,
            self.hypothesis,
            minute_days=None,
        )

        self.assertEqual(result["metrics"]["round_trips"], 0)
        self.assertEqual(result["metrics"]["unsafe_expiry_cash_observations"], 1)

    def test_volatility_stop_exits_and_forbids_reentry(self) -> None:
        stopped = [dict(row) for row in self.day_rows]
        stopped[-1].update({"high": 105.0, "low": 70.0, "close": 105.0})

        result = evaluate_institutional_global_intraday(
            stopped,
            self.night_rows,
            self.institutional_rows,
            self.us_rows,
            self.config,
            self.hypothesis,
            minute_days=None,
        )

        self.assertEqual(result["metrics"]["round_trips"], 1)
        self.assertEqual(result["trade_log"][0]["exit_reason"], "volatility_stop")
        self.assertEqual(result["trade_log"][0]["exit_price"], 80.0)
        self.assertEqual(result["metrics"]["total_pnl_points"], -22.0)
        self.assertEqual(result["metrics"]["maximum_daily_round_trips_observed"], 1)

    def test_rejects_rules_that_can_leave_an_overnight_position(self) -> None:
        unsafe = {"parameters": {**self.hypothesis["parameters"], "end_of_day_flat": False}}
        with self.assertRaises(InstitutionalGlobalIntradayError):
            evaluate_institutional_global_intraday(
                self.day_rows,
                self.night_rows,
                self.institutional_rows,
                self.us_rows,
                self.config,
                unsafe,
                minute_days=None,
            )

    def test_signal_uses_prior_complete_context_without_execution_day_prices(self) -> None:
        hypothesis = {
            "parameters": {
                **self.hypothesis["parameters"],
                "mechanism": "foreign_options_agreement_only",
            }
        }

        signal = evaluate_institutional_signal(
            self.day_rows[:-1],
            self.night_rows,
            self.institutional_rows,
            self.us_rows,
            self.config,
            hypothesis,
            "2026-07-31",
        )

        self.assertEqual(signal["as_of"], "2026-07-31")
        self.assertEqual(signal["raw_signal"], "long")
        self.assertEqual(signal["effective_session"], "day")
        self.assertEqual(signal["selected_contract"], "202608")
        self.assertEqual(signal["opening_gap_guard"]["execution_date"], "2026-07-31")
        self.assertEqual(signal["opening_gap_guard"]["contract"], "202608")
        self.assertEqual(signal["opening_gap_guard"]["prior_close"], 100.0)
        self.assertGreaterEqual(
            signal["opening_gap_guard"]["maximum_directional_gap_return"],
            0.0,
        )
        self.assertEqual(signal["maximum_round_trips_per_day"], 1)
        self.assertTrue(signal["end_of_day_flat"])

    def test_signal_stays_cash_when_positioning_is_stale(self) -> None:
        hypothesis = {
            "parameters": {
                **self.hypothesis["parameters"],
                "mechanism": "foreign_options_agreement_only",
            }
        }

        signal = evaluate_institutional_signal(
            self.day_rows,
            self.night_rows,
            self.institutional_rows,
            self.us_rows,
            self.config,
            hypothesis,
            "2026-08-10",
        )

        self.assertEqual(signal["raw_signal"], "flat")
        self.assertEqual(signal["decision_reason"], "positioning_or_night_context_stale")
        self.assertIsNone(signal["opening_gap_guard"])

    def test_signal_preserves_the_frozen_short_direction(self) -> None:
        institutional_rows = [
            row
            for day, futures_net in (
                ("2026-07-27", -10),
                ("2026-07-28", -20),
                ("2026-07-29", -30),
                ("2026-07-30", -60),
            )
            for row in institutional_day(day, futures_net, -20)
        ]
        hypothesis = {
            "parameters": {
                **self.hypothesis["parameters"],
                "mechanism": "foreign_options_agreement_only",
            }
        }

        signal = evaluate_institutional_signal(
            self.day_rows[:-1],
            self.night_rows,
            institutional_rows,
            self.us_rows,
            self.config,
            hypothesis,
            "2026-07-31",
        )

        self.assertEqual(signal["raw_signal"], "short")
        self.assertEqual(signal["opening_gap_guard"]["contract"], "202608")

    def test_signal_refuses_the_research_only_regime_gate(self) -> None:
        hypothesis = {
            **self.hypothesis,
            "regime_eligibility": {
                "applicable": [
                    {
                        "direction": "Bull",
                        "volatility": ["High"],
                        "allowed_positions": ["short"],
                    }
                ],
                "no_matching_regime_result": "cash",
            },
            "parameters": {
                **self.hypothesis["parameters"],
                "regime_gate_enabled": True,
            },
        }

        with self.assertRaises(InstitutionalGlobalIntradayError) as error:
            evaluate_institutional_signal(
                self.day_rows[:-1],
                self.night_rows,
                self.institutional_rows,
                self.us_rows,
                self.config,
                hypothesis,
                "2026-07-31",
            )

        self.assertEqual(
            error.exception.code,
            "institutional_signal_regime_gate_unsupported",
        )


if __name__ == "__main__":
    unittest.main()
