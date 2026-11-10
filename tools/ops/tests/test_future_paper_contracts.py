from __future__ import annotations

import pathlib
import unittest

import yaml


ROOT = pathlib.Path(__file__).resolve().parents[3]


def load(relative: str):
    return yaml.safe_load((ROOT / relative).read_text(encoding="utf-8"))


class FuturePaperContractsTest(unittest.TestCase):
    def test_provisional_admission_is_bounded_and_cannot_activate_live(self):
        policy = load("rules/provisional-paper-admission-1.1.0.yaml")
        contract = load("workspace/automation/contracts/provisional-paper-roster-1.0.0.yaml")

        self.assertEqual(policy["status"], "active_for_candidate_admission_runtime_release_pending")
        self.assertEqual(
            policy["historical_entry"]["complete_round_trips"],
            "nonnegative_observation_count_required",
        )
        self.assertEqual(policy["absolute_maximum_planned_loss_twd"], 4000)
        self.assertEqual(policy["historical_entry"]["formal_evidence_environment"], "development")
        self.assertEqual(policy["historical_entry"]["historical_evidence_environment"], "aws_development")
        self.assertEqual(
            policy["historical_entry"]["stress_cost_net_effect"],
            "disclose_nonpositive_research_limitation_only",
        )
        self.assertEqual(
            set(policy["historical_entry"]["allowed_evidence_gaps"]),
            {
                "complete_round_trips_8_to_11",
                "recent_window_duration_insufficient",
                "fewer_than_8_complete_round_trips",
                "no_qualifying_historical_trades",
            },
        )
        self.assertEqual(policy["paper_observation"]["cash_effect"], "record_and_automatic_fifo_requeue")
        self.assertEqual(policy["version"], "1.1.0")
        self.assertEqual(set(policy["lanes"]), {"day", "multi_day"})
        self.assertEqual(policy["lanes"]["multi_day"]["maximum_holding_trading_days"], 20)
        self.assertTrue(policy["lanes"]["day"]["end_of_day_flat_required"])
        self.assertFalse(policy["lanes"]["multi_day"]["end_of_day_flat_required"])
        self.assertEqual(policy["roster"]["maximum_strategies"], 7)
        self.assertEqual(contract["roster"]["maximum_strategies"], 7)
        self.assertEqual(policy["roster"]["revalidation_complete_trades"], 10)
        self.assertEqual(policy["roster"]["revalidation_calendar_days"], 90)
        self.assertFalse(policy["live_transition"]["automatic_live_activation"])
        self.assertFalse(policy["authority"]["qualification"])
        self.assertEqual(policy["live_transition"]["terminal_without_human_approval"], "live_ready_candidate_only")
        self.assertEqual(contract["selection"]["provisional_queue_order"], "admitted_at_then_strategy_id_then_version")
        self.assertEqual(contract["absolute_maximum_planned_loss_twd"], 4000)
        self.assertEqual(contract["implementation"], "tools/ops/lib/provisional_paper.py")
        self.assertEqual(contract["cli_binding"], "ops_provisional_paper_assess")
        self.assertFalse(contract["authority"]["automatic_activation"])
        rehearsal = contract["portfolio_runtime_rehearsal"]
        self.assertEqual(rehearsal["status"], "completed_no_order")
        self.assertEqual(rehearsal["context"], "workspace/context/tmf-sector-relative-portfolio-runtime-rehearsal-0.1.0.json")
        self.assertEqual(rehearsal["command"], "quant-cloud-runtime paper-portfolio rehearse-open")
        self.assertEqual(rehearsal["cloud_operation"], "paper-portfolio-rehearse")
        self.assertFalse(rehearsal["broker_orders"])
        self.assertEqual(rehearsal["automation_initial_state"], "PAUSED")
        self.assertEqual(rehearsal["current_paper_effect"], "none_until_operational_release")

    def test_multi_day_contract_is_implemented_and_uses_aggregate_risk(self):
        policy = load("rules/tmf-multi-day-paper-1.8.0.yaml")
        contract = load("workspace/automation/contracts/tmf-multi-day-paper-1.0.0.yaml")
        scope = load("workspace/governance/operating-scope/tmf-multi-day-paper-1.0.0.yaml")

        self.assertEqual(policy["status"], "implementation_complete_operational_release_pending")
        # The lane and account totals live only in the roster's derivation;
        # the policy keeps the per-strategy and per-order bounds.
        self.assertEqual(policy["roster"], "rules/paper-roster.yaml")
        self.assertEqual(policy["lanes"]["lane_totals"], "derived_from_roster")
        self.assertEqual(policy["lanes"]["multi_day_strategies"], "derived_from_roster")
        self.assertNotIn("maximum_day_contracts", policy["lanes"])
        self.assertNotIn("maximum_account_contracts", policy["lanes"])
        self.assertEqual(policy["lanes"]["maximum_day_contracts_per_strategy"], 1)
        self.assertEqual(policy["lanes"]["maximum_multi_day_contracts_per_strategy"], 1)
        self.assertEqual(policy["lanes"]["maximum_contracts_per_order"], 1)
        self.assertEqual(policy["limits_decision"], "workspace/decisions/2026-10-29-independent-strategy-contract-cap.md")
        self.assertEqual(policy["aggregate_decision"], "workspace/decisions/2026-11-01-paper-caps-scale-with-strategy-count.md")
        self.assertEqual(policy["overnight_stress_decision"], "workspace/decisions/2026-10-31-multi-day-lane-overnight-stress-cap-20000.md")
        self.assertEqual(policy["aggregate_risk"]["equity_fraction"], 0.1125)
        self.assertEqual(policy["aggregate_risk"]["planned_loss_per_contract_twd"], 4000)
        self.assertEqual(policy["aggregate_risk"]["absolute_cap_twd"], "derived_from_roster")
        self.assertEqual(policy["aggregate_risk"]["absolute_cap_ceiling_twd"], 36000)
        self.assertEqual(policy["holding"]["multi_day_overnight_stress_cap_twd"], 20000)
        self.assertEqual(policy["holding"]["day_lane_overnight_stress_cap_twd"], 15000)
        from tools.ops.lib.daily_release import load_roster
        declared = load_roster(ROOT)
        self.assertEqual(declared["ceilings"]["equity_fraction"], policy["aggregate_risk"]["equity_fraction"])
        self.assertEqual(declared["ceilings"]["maximum_total_planned_loss_twd"], policy["aggregate_risk"]["absolute_cap_ceiling_twd"])
        self.assertEqual(declared["ceilings"]["multi_day_overnight_stress_cap_twd"], policy["holding"]["multi_day_overnight_stress_cap_twd"])
        self.assertEqual(declared["limits"], {"maximum_day_contracts": 4, "maximum_multi_day_contracts": 3, "maximum_account_contracts": 7, "maximum_total_planned_loss_twd": 28000})
        self.assertEqual(policy["holding"]["maximum_trading_days"], 20)
        self.assertEqual(policy["monitoring"]["open_session_interval_seconds"], 60)
        self.assertEqual(policy["cross_horizon_hedge"]["restore_not_before"], "night_open_15_00")
        self.assertFalse(policy["cross_horizon_hedge"]["agent_may_change_direction_or_size"])
        self.assertEqual(contract["runtime"]["initial_state"], "exact_program_controlled")
        self.assertEqual(contract["runtime"]["schedule_effect"], "single_portfolio_tick_after_release")
        self.assertEqual(contract["portfolio_risk_implementation"], "internal/multidaypaper")
        self.assertEqual(contract["advanced_holding_implementation"], "internal/multidaypaper/advanced.go")
        self.assertEqual(contract["runtime_binding"], "quant-cloud-runtime paper-portfolio")
        self.assertFalse(contract["authority"]["automatic_activation"])
        self.assertEqual(scope["authority"]["aggregate_planned_loss"], "min_verified_equity_11_25_percent_and_twd_28000")
        self.assertTrue(scope["authority"]["human_live_approval_required"])


if __name__ == "__main__":
    unittest.main()
