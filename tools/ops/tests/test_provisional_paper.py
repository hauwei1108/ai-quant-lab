import unittest
import json
from pathlib import Path
import yaml
from datetime import datetime, timezone

from tools.ops.lib.provisional_paper import (
    ProvisionalPaperError,
    advance_observation,
    assess_provisional_admission,
    fill_roster_capacity,
    next_provisional_observation,
    revalidation_due,
)


def candidate(strategy_id: str = "candidate-a", **overrides):
    value = {
        "strategy_id": strategy_id,
        "version": "0.1.0",
        "admitted_at": "2026-08-30T09:00:00+08:00",
        "product": "TMF",
        "session": "day",
        "simulation": True,
        "live_effect": "none",
        "maximum_contracts": 1,
        "end_of_day_flat_required": True,
        "frozen_planned_loss_twd": 4000,
        "complete_round_trips": 9,
        "normal_cost_net_twd": 1000,
        "stress_cost_net_twd": 600,
        "net_without_largest_winner_twd": 100,
        "data_integrity_passed": True,
        "evidence_environment": "aws_development",
        "aws_development_evidence_reference": {"path": "workspace/validation/evidence.yaml", "sha256": "b" * 64},
        "data_contract_reference": {"path": "workspace/data/contracts/frozen.yaml", "sha256": "c" * 64},
        "paper_signal_config_reference": {"path": "workspace/research/configs/paper.yaml", "sha256": "d" * 64},
        "evidence_gaps": ["complete_round_trips_8_to_11"],
        "failure_classes": [],
        "frozen_contract": {
            "hypothesis": "frozen",
            "direction": "long",
            "regime": "Bull",
            "signal": "frozen",
            "entry": "open",
            "exit": "close",
            "holding": "day",
            "cost": "stress",
            "risk": "fixed",
        },
        "frozen_contract_sha256": "a" * 64,
    }
    value.update(overrides)
    return value


def admitted(strategy_id: str = "candidate-a", **overrides):
    return assess_provisional_admission(candidate(strategy_id, **overrides))


def observation(outcome: str = "complete_round_trip", **overrides):
    value = {
        "outcome": outcome,
        "observed_at": "2026-09-01T13:46:00+08:00",
        "risk_trace": True,
        "exit_trace": True,
        "flat_confirmed": True,
        "reconciliation_confirmed": True,
        "decision_trace": True,
        "pnl_twd": -1200,
    }
    value.update(overrides)
    return value



def multi_day_candidate(**overrides):
    value = candidate(
        "candidate-multi",
        lane="multi_day",
        end_of_day_flat_required=False,
        maximum_holding_trading_days=4,
        overnight_stress_twd=17130,
        weekend_holding=True,
        weekend_stress_loss_twd=17130,
        frozen_planned_loss_twd=3960,
        complete_round_trips=27,
        evidence_gaps=[],
    )
    value.update(overrides)
    return value


class MultiDayLaneAdmissionTests(unittest.TestCase):
    def test_multi_day_candidate_with_declared_exposure_is_pending(self):
        result = assess_provisional_admission(multi_day_candidate())
        self.assertEqual(result["status"], "pending")
        self.assertEqual(result["lane"], "multi_day")
        self.assertFalse(result["qualification_authority"])

    def test_day_lane_candidate_is_unchanged(self):
        self.assertEqual(admitted()["status"], "pending")
        self.assertNotIn("lane", admitted())

    def test_multi_day_candidate_must_not_claim_end_of_day_flat(self):
        result = assess_provisional_admission(multi_day_candidate(end_of_day_flat_required=True))
        self.assertEqual(result["status"], "ineligible")
        self.assertIn("unsupported_exposure_scope", result["reasons"])

    def test_day_lane_candidate_cannot_carry_multi_day_fields(self):
        result = assess_provisional_admission(candidate(maximum_holding_trading_days=4))
        self.assertEqual(result["status"], "ineligible")
        self.assertIn("unsupported_exposure_scope", result["reasons"])

    def test_holding_longer_than_twenty_trading_days_is_rejected(self):
        for holding in (0, 21, "4", True, None):
            result = assess_provisional_admission(multi_day_candidate(maximum_holding_trading_days=holding))
            self.assertEqual(result["status"], "ineligible", holding)
            self.assertIn("multi_day_holding_invalid", result["reasons"], holding)

    def test_weekend_holding_needs_stress_at_least_planned_loss(self):
        result = assess_provisional_admission(multi_day_candidate(weekend_stress_loss_twd=3000))
        self.assertEqual(result["status"], "ineligible")
        self.assertIn("weekend_declaration_invalid", result["reasons"])
        result = assess_provisional_admission(multi_day_candidate(weekend_holding="yes"))
        self.assertIn("weekend_declaration_invalid", result["reasons"])
        result = assess_provisional_admission(multi_day_candidate(weekend_holding=False, weekend_stress_loss_twd=5000))
        self.assertIn("weekend_declaration_invalid", result["reasons"])
        self.assertEqual(
            assess_provisional_admission(multi_day_candidate(weekend_holding=False, weekend_stress_loss_twd=0))["status"],
            "pending",
        )

    def test_overnight_stress_must_be_declared(self):
        for value in (None, -1, "17130", True):
            result = assess_provisional_admission(multi_day_candidate(overnight_stress_twd=value))
            self.assertIn("overnight_stress_undeclared", result["reasons"], value)

    def test_unknown_lane_is_rejected(self):
        result = assess_provisional_admission(multi_day_candidate(lane="night"))
        self.assertIn("unsupported_exposure_scope", result["reasons"])

class ProvisionalPaperTests(unittest.TestCase):
    def test_active_b_admission_keeps_its_existing_exact_assessment(self):
        root = Path(__file__).resolve().parents[3]
        artifact = json.loads((root / "workspace/validation/provisional-paper/tmf-sector-relative-sideway-reversal-provisional-0.1.1.json").read_bytes())
        source = yaml.safe_load((root / artifact["candidate_source"]["path"]).read_bytes())
        self.assertEqual(assess_provisional_admission(source),artifact["assessment"])

    def test_eight_to_eleven_trades_with_one_declared_gap_is_provisional(self):
        result = admitted()
        self.assertEqual(result["status"], "pending")
        self.assertEqual(result["admission_class"], "provisional")
        self.assertEqual(result["qualification_decision"], "eligible_for_provisional_paper_observation")
        self.assertFalse(result["qualification_authority"])
        self.assertFalse(result["new_risk"])

    def test_no_gap_candidate_still_receives_no_formal_qualification_authority(self):
        result = admitted(complete_round_trips=12, evidence_gaps=[])
        self.assertEqual(result["admission_class"], "provisional")
        self.assertEqual(result["qualification_decision"], "eligible_for_provisional_paper_observation")
        self.assertFalse(result["qualification_authority"])

    def test_small_or_losing_sample_is_disclosed_without_becoming_a_paper_gate(self):
        result = admitted(
            complete_round_trips=7,
            stress_cost_net_twd=-1,
            evidence_gaps=["fewer_than_8_complete_round_trips", "recent_window_duration_insufficient"],
        )
        self.assertEqual(result["status"], "pending")
        self.assertIn("historical_trade_sample_insufficient", result["research_limitations"])
        self.assertIn("stress_cost_net_twd_not_positive", result["research_limitations"])
        self.assertFalse(result["qualification_authority"])
        self.assertFalse(result["new_risk"])

    def test_zero_events_are_not_invented_and_bad_data_still_rejects(self):
        fields = dict(complete_round_trips=0,normal_cost_net_twd=0,stress_cost_net_twd=0,net_without_largest_winner_twd=None,evidence_gaps=[])
        result = admitted(**fields)
        self.assertEqual(result["status"],"pending")
        self.assertIn("historical_trade_execution_not_observed",result["research_limitations"])
        missing = candidate(**fields)
        del missing["net_without_largest_winner_twd"]
        self.assertIn("net_without_largest_winner_twd_invalid",assess_provisional_admission(missing)["reasons"])
        fields["data_integrity_passed"] = False
        self.assertIn("data_integrity_failed",admitted(**fields)["reasons"])
        fields["data_integrity_passed"],fields["normal_cost_net_twd"] = True,100
        self.assertIn("zero_trade_result_has_pnl",admitted(**fields)["reasons"])

    def test_nonfinite_performance_is_invalid_not_a_disclosed_loss(self):
        for value in (float("nan"),float("inf"),float("-inf"),True):
            self.assertIn("stress_cost_net_twd_invalid",admitted(stress_cost_net_twd=value)["reasons"])

    def test_default_cap_matches_current_four_thousand_mandate(self):
        result = assess_provisional_admission(candidate(frozen_planned_loss_twd=5000))
        self.assertEqual(result["status"], "ineligible")
        self.assertIn("planned_loss_invalid_or_over_cap", result["reasons"])

    def test_rejects_non_provisional_failure_or_incomplete_frozen_contract(self):
        result = admitted(failure_classes=["data_quality"], frozen_contract={})
        self.assertEqual(result["status"], "ineligible")
        self.assertIn("candidate_has_non_provisional_failure", result["reasons"])
        self.assertIn("frozen_contract_incomplete", result["reasons"])

    def test_rejects_local_only_or_untraceable_formal_evidence(self):
        source = candidate()
        source.pop("aws_development_evidence_reference")
        source["evidence_environment"] = "local_exploration"
        result = assess_provisional_admission(source)
        self.assertEqual(result["status"], "ineligible")
        self.assertIn("formal_evidence_not_from_development", result["reasons"])
        self.assertIn("development_evidence_reference_invalid", result["reasons"])

    def test_admits_the_paper_host_development_rerun_and_keeps_aws_evidence(self):
        # Since 2026-10-22 the frozen rerun runs in the Paper host's
        # Development environment; evidence frozen in the retired AWS
        # Development environment keeps its own reference and still passes.
        source = candidate()
        source["development_evidence_reference"] = source.pop("aws_development_evidence_reference")
        source["evidence_environment"] = "development"
        result = assess_provisional_admission(source)
        self.assertEqual(result["status"], "pending", result)
        self.assertEqual(result["development_evidence_reference"], source["development_evidence_reference"])
        self.assertEqual(assess_provisional_admission(candidate())["status"], "pending")
        # Neither environment may carry the other's reference or none at all.
        for environment, references in (
            ("development", {"development_evidence_reference", "aws_development_evidence_reference"}),
            ("development", {"aws_development_evidence_reference"}),
            ("aws_development", {"development_evidence_reference"}),
            ("aws_development", {"development_evidence_reference", "aws_development_evidence_reference"}),
        ):
            mixed = candidate()
            reference = mixed.pop("aws_development_evidence_reference")
            mixed["evidence_environment"] = environment
            for name in references:
                mixed[name] = reference
            self.assertEqual(assess_provisional_admission(mixed)["status"], "ineligible", (environment, references))

    def test_fifo_uses_admitted_time_and_never_activates_current_paper(self):
        later = admitted("later", admitted_at="2026-08-30T10:00:00+08:00")
        first = admitted("first", admitted_at="2026-08-29T10:00:00+08:00")
        result = next_provisional_observation([later, first])
        self.assertEqual(result["strategy_id"], "first")
        self.assertEqual(result["status"], "reserved_for_observation")
        self.assertEqual(result["current_fixed_paper_effect"], "none_until_separate_activation")
        self.assertFalse(result["new_risk"])

    def test_cash_automatically_requeues_without_changing_fifo_timestamp(self):
        reservation = next_provisional_observation([admitted()])
        result = advance_observation(reservation, {"outcome": "cash"}, [])
        self.assertEqual(result["admission"]["status"], "pending")
        self.assertEqual(result["admission"]["admitted_at"], "2026-08-30T09:00:00+08:00")
        self.assertEqual(result["admission"]["observation_attempts"], 1)

    def test_complete_safe_round_trip_enters_roster_even_when_trade_loses(self):
        reservation = next_provisional_observation([admitted()])
        result = advance_observation(reservation, observation(pnl_twd=-3000), [])
        self.assertEqual(result["admission"]["status"], "active_roster")
        self.assertEqual(len(result["active_roster"]), 1)
        self.assertEqual(result["pnl_effect"], "observation_only")

    def test_incomplete_terminal_evidence_cannot_complete_observation(self):
        reservation = next_provisional_observation([admitted()])
        with self.assertRaises(ProvisionalPaperError):
            advance_observation(reservation, observation(flat_confirmed=False), [])

    def test_full_roster_waits_without_ranking_eviction_then_fills_fifo(self):
        roster = []
        for index in range(5):
            entry = admitted(f"active-{index}", complete_round_trips=12, evidence_gaps=[])
            entry.update(status="active_roster", roster_entered_at="2026-08-01T09:00:00+08:00", complete_paper_trades=0)
            roster.append(entry)
        waiting_later = advance_observation(
            next_provisional_observation([admitted("waiting-later", admitted_at="2026-08-30T10:00:00+08:00")]),
            observation(observed_at="2026-09-02T13:46:00+08:00"), roster,
        )["admission"]
        waiting_first = advance_observation(
            next_provisional_observation([admitted("waiting-first", admitted_at="2026-08-29T10:00:00+08:00")]),
            observation(observed_at="2026-09-01T13:46:00+08:00"), roster,
        )["admission"]
        self.assertEqual(waiting_first["status"], "waiting_for_roster_capacity")
        filled = fill_roster_capacity([waiting_later, waiting_first], roster[:-1])
        self.assertEqual(filled["active_roster"][-1]["strategy_id"], "waiting-first")
        self.assertEqual(filled["waiting"][0]["strategy_id"], "waiting-later")

    def test_revalidation_is_due_at_ten_trades_or_ninety_days_without_auto_eviction(self):
        entry = admitted(complete_round_trips=12, evidence_gaps=[])
        entry.update(status="active_roster", roster_entered_at="2026-08-01T09:00:00+08:00", complete_paper_trades=10)
        due = revalidation_due(entry, as_of=datetime(2026, 8, 20, tzinfo=timezone.utc))
        self.assertTrue(due["due"])
        self.assertIn("ten_complete_paper_trades", due["reasons"])
        self.assertFalse(due["automatic_eviction"])

if __name__ == "__main__":
    unittest.main()
