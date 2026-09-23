import copy
import math
import unittest
from datetime import date, timedelta

from tools.backtest.lib.regime_selection_policy import (
    build_regime_observations,
    evaluate_regime_selection_source,
    frozen_policy_features,
)


SPEC = {
    "dimensions": {
        "direction": {
            "close_sma_window": 120,
            "return_lookback": 60,
            "bull": {"minimum_return": 0.05},
            "bear": {"maximum_return": -0.05},
        },
        "volatility": {
            "realized_window": 20,
            "annualization_periods": 252,
            "trailing_reference_window": 252,
            "reference_includes_current": False,
            "low_percentile": 0.30,
            "high_percentile": 0.70,
        },
    }
}


def market(start: date, count: int, offset: int = 0):
    rows = []
    for index in range(count):
        day = start + timedelta(days=index)
        level = 100 + 0.04 * (index + offset) + 2 * math.sin((index + offset) / 11)
        opening = level - math.sin((index + offset) / 5)
        rows.append(
            {
                "date": day.isoformat(),
                "open": opening,
                "high": max(opening, level) + 1,
                "low": min(opening, level) - 1,
                "close": level,
            }
        )
    return rows


CONFIG = {
    "mode": "research",
    "parameter_search": "forbidden",
    "tmf_overlap_start": "2024-01-01",
    "evaluation_end": "2025-03-15",
    "recent_windows": [
        {"name": "one", "start": "2024-01-01", "end": "2024-08-01"},
        {"name": "two", "start": "2024-08-02", "end": "2025-03-15"},
    ],
    "minimum_paired_next_day_outcomes": 100,
    "minimum_both_sources_determinate": 50,
    "minimum_tmf_uncertain_tx_determinate_reduction": 50,
    "minimum_direction_agreement_when_both_determinate": 0.90,
    "minimum_full_key_agreement_when_both_determinate": 0.80,
    "bull_minus_bear_median_next_day_return": 0.001,
    "high_divided_by_low_median_normalized_range": 1.10,
    "directional_minus_sideway_median_efficiency": 0.05,
    "effect_direction_must_repeat_each_window": True,
}


class RegimeSelectionPolicyTests(unittest.TestCase):
    def test_frozen_policy_features_distinguish_bear_and_sideway_fit(self):
        evidence = {
            "hard_regime_eligible": 1.0,
            "trailing_return_60": -0.06,
            "sma120_distance_fraction": -0.04,
            "volatility_percentile": 0.75,
        }
        contract = {
            "direction_fit": {
                "trend_continuation": {
                    "operator": "minimum_clamped_negative_ratio",
                    "inputs": ["trailing_return_60", "sma120_distance_fraction"],
                    "scale": 0.05,
                },
                "sideway_reversal": {
                    "operator": "one_minus_max_clamped_absolute_ratio",
                    "inputs": ["trailing_return_60", "sma120_distance_fraction"],
                    "scale": 0.05,
                },
            }
        }
        trend = frozen_policy_features(evidence, contract, "trend_continuation", True)
        sideway = frozen_policy_features(evidence, contract, "sideway_reversal", False)
        self.assertAlmostEqual(trend["continuous_direction_fit"], 0.8)
        self.assertEqual(sideway["continuous_direction_fit"], 0.0)
        self.assertEqual(sideway["volatility_percentile"], 0.75)
        self.assertEqual(trend["hard_regime_eligible"], 1.0)
        self.assertEqual(sideway["hard_regime_eligible"], 0.0)

    def test_tx_history_removes_tmf_warmup_without_label_drift(self):
        tx = market(date(2023, 1, 1), 900)
        tmf = copy.deepcopy(tx[250:])
        result = evaluate_regime_selection_source(tx, tmf, SPEC, CONFIG)
        self.assertGreater(result["coverage"]["tmf_uncertain_tx_determinate"], 50)
        self.assertGreaterEqual(result["agreement_when_both_determinate"]["direction"], 0.99)
        self.assertGreaterEqual(result["agreement_when_both_determinate"]["full_key"], 0.90)
        self.assertFalse(result["strategy_performance_metrics_calculated"])
        self.assertFalse(result["strategy_signal_generated"])

    def test_regime_features_do_not_change_when_a_future_close_changes(self):
        rows = market(date(2023, 1, 1), 600)
        original = build_regime_observations(rows, SPEC)
        changed = copy.deepcopy(rows)
        changed[-1]["close"] *= 1.5
        replay = build_regime_observations(changed, SPEC)
        self.assertEqual(original[-2], replay[-2])
        self.assertNotEqual(original[-1], replay[-1])

    def test_next_day_outcomes_require_complete_positive_ohlc(self):
        tx = market(date(2023, 1, 1), 900)
        tmf = copy.deepcopy(tx[250:])
        baseline = evaluate_regime_selection_source(tx, tmf, SPEC, CONFIG)
        last_evaluated = max(
            index
            for index, row in enumerate(tmf)
            if row["date"] <= CONFIG["evaluation_end"]
        )
        tmf[last_evaluated]["open"] = None
        missing = evaluate_regime_selection_source(tx, tmf, SPEC, CONFIG)
        self.assertEqual(
            baseline["coverage"]["paired_next_day_outcomes"] - 1,
            missing["coverage"]["paired_next_day_outcomes"],
        )


if __name__ == "__main__":
    unittest.main()
