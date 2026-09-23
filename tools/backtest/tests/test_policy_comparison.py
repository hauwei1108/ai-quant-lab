import unittest
import copy
from tools.backtest.lib.policy_comparison import compare


PLAN={"mode":"research","qualification_authority":False,"policies":["baseline","simple_rule","small_model"],"minimum_paired_observations":2,"round_trip_cost_points":12,"point_value_twd":10}


def rows():
    result = [{"opportunity_id":"one","decision_at":"2025-01-02T08:15:00+08:00","features_as_of":"2025-01-01T13:45:00+08:00","outcome_at":"2025-01-02T13:43:00+08:00","model_training_end":"2024-12-31T13:45:00+08:00","gross_pnl_points":30,"selected":{"baseline":True,"simple_rule":True,"small_model":True}},
            {"opportunity_id":"two","decision_at":"2025-01-03T08:15:00+08:00","features_as_of":"2025-01-02T13:45:00+08:00","outcome_at":"2025-01-03T13:43:00+08:00","model_training_end":"2024-12-31T13:45:00+08:00","gross_pnl_points":-10,"selected":{"baseline":True,"simple_rule":False,"small_model":False}}]
    for index,row in enumerate(result): row["features"]={"score":1 if index==0 else -1}
    return result


def sources(data=None):
    return {"opportunity_universe":copy.deepcopy(rows() if data is None else data),"feature_spec":{"features":["score"]},"simple_rule":{"feature":"score","operator":">=","threshold":0},"small_model":{"kind":"linear_score","coefficients":{"score":1},"intercept":0,"threshold":0,"trained_through":"2024-12-31T13:45:00+08:00"}}



class PolicyComparisonTests(unittest.TestCase):
    def test_same_opportunities_costs_and_drawdown(self):
        plan={**PLAN,"windows":[{"name":"first","start":"2025-01-02T00:00:00+08:00","end":"2025-01-02T23:59:59+08:00"}]}
        result=compare(plan,rows(),sources())
        self.assertEqual(result["comparison"]["baseline"]["net_pnl_twd"],-40)
        self.assertEqual(result["comparison"]["baseline"]["maximum_drawdown_twd"],-220)
        self.assertEqual(result["comparison"]["small_model"]["incremental_net_pnl_twd"],220)
        self.assertEqual(result["comparison"]["small_model"]["incremental_vs_current_hard_regime_twd"],0)
        self.assertEqual(result["windows"]["first"]["comparison"]["baseline"]["net_pnl_twd"],180)
        self.assertFalse(result["qualification_authority"])
    def test_missing_prediction_is_not_silently_dropped(self):
        data=rows();del data[1]["selected"]["small_model"]
        result=compare(PLAN,data,sources())
        self.assertEqual(result["status"],"not_measurable")
        self.assertIsNone(result["comparison"])
    def test_leakage_and_duplicate_opportunities_are_rejected(self):
        data=rows();data[0]["model_training_end"]=data[0]["decision_at"]
        with self.assertRaises(ValueError):compare(PLAN,data,sources())
        data=rows();data[0]["features_as_of"]=data[0]["outcome_at"]
        with self.assertRaises(ValueError):compare(PLAN,data,sources())
        with self.assertRaises(ValueError):compare(PLAN,[rows()[0],rows()[0]],sources())

    def test_source_binding_is_required_and_opportunities_cannot_be_dropped(self):
        self.assertEqual(compare(PLAN,rows())["reason"],"missing_frozen_sources")
        with self.assertRaises(ValueError):compare(PLAN,rows()[:1],sources())
        data=rows();data[1]["selected"]["small_model"]=True
        with self.assertRaises(ValueError):compare(PLAN,data,sources())

    def test_windows_must_be_ordered_and_disjoint(self):
        plan={**PLAN,"windows":[{"name":"later","start":"2025-01-03T00:00:00+08:00","end":"2025-01-04T00:00:00+08:00"},{"name":"overlap","start":"2025-01-03T12:00:00+08:00","end":"2025-01-05T00:00:00+08:00"}]}
        with self.assertRaises(ValueError):compare(plan,rows(),sources())
