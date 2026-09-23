from __future__ import annotations

import pathlib
import unittest

import yaml


ROOT = pathlib.Path(__file__).resolve().parents[3]


def load(relative: str):
    return yaml.safe_load((ROOT / relative).read_text(encoding="utf-8"))


class FuturePaperContractsTest(unittest.TestCase):
    def test_provisional_admission_is_bounded_and_cannot_activate_live(self):
        policy = load("rules/provisional-paper-admission-1.0.0.yaml")
        contract = load("workspace/automation/contracts/provisional-paper-roster-1.0.0.yaml")

        self.assertEqual(policy["status"], "active_for_candidate_admission_runtime_release_pending")
        self.assertEqual(
            policy["historical_entry"]["complete_round_trips"],
            "nonnegative_observation_count_required",
        )
        self.assertEqual(policy["absolute_maximum_planned_loss_twd"], 4000)
        self.assertEqual(policy["historical_entry"]["formal_evidence_environment"], "aws_development")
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
        policy = load("rules/tmf-multi-day-paper-1.0.0.yaml")
        contract = load("workspace/automation/contracts/tmf-multi-day-paper-1.0.0.yaml")
        scope = load("workspace/governance/operating-scope/tmf-multi-day-paper-1.0.0.yaml")

        self.assertEqual(policy["status"], "implementation_complete_operational_release_pending")
        self.assertEqual(policy["lanes"]["maximum_account_contracts"], 2)
        self.assertEqual(policy["aggregate_risk"]["equity_fraction"], 0.05)
        self.assertEqual(policy["aggregate_risk"]["absolute_cap_twd"], 12000)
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
        self.assertEqual(scope["authority"]["aggregate_planned_loss"], "min_verified_equity_5_percent_and_twd_12000")
        self.assertTrue(scope["authority"]["human_live_approval_required"])

    def test_current_fixed_daily_paper_remains_unchanged(self):
        contract = load("workspace/automation/contracts/tmf-foreign-positioning-agent-paper-daily-1.0.0.yaml")
        context = load("workspace/context/tmf-agent-paper-daily-1.0.0.yaml")
        premarket = load("workspace/automation/definitions/agent-paper-premarket.yaml")

        self.assertEqual(contract["runtime"]["eligible_strategy"], "tmf-foreign-options-agreement-only@0.1.0")
        self.assertEqual(contract["runtime"]["strategy_selection_mode"], "fixed")
        self.assertEqual(contract["runtime"]["maximum_contracts"], 1)
        self.assertEqual(contract["runtime"]["maximum_planned_loss_twd"], 4000)
        self.assertEqual(context["strategy_selection_mode"], "fixed")
        self.assertEqual(context["maximum_total_contracts"], 1)
        self.assertEqual(context["maximum_planned_loss_twd"], 4000)
        self.assertEqual(premarket["authority"]["eligible_strategy_id"], "tmf-foreign-options-agreement-only")
        self.assertEqual(premarket["authority"]["maximum_planned_loss_twd"], 4000)
        self.assertNotIn("tmf-multi-day-paper", str(contract))


if __name__ == "__main__":
    unittest.main()
