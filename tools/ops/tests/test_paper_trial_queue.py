import unittest
from datetime import date, datetime, timezone

from tools.ops.lib.paper_trial_queue import PaperTrialQueueError, next_trial, prepare_trial_context, prepare_trial_rehearsal_context


def admission(strategy_id: str, qualified_at: str, loss: int, **overrides):
    value = {
        "strategy_id": strategy_id,
        "version": "0.1.0",
        "status": "pending",
        "qualification_decision": "eligible_for_experimental_paper",
        "qualified_at": qualified_at,
        "product": "TMF",
        "session": "day",
        "simulation": True,
        "live_effect": "none",
        "maximum_contracts": 1,
        "end_of_day_flat_required": True,
        "frozen_planned_loss_twd": loss,
        "qualification_reference": "workspace/validation/example.yaml",
        "market_evidence_roots": ["workspace/data/market/finmind/TaiwanFuturesDaily/TMF"],
        "paper_signal_config_reference": {"path": "workspace/research/configs/paper.yaml", "sha256": "c" * 64},
    }
    value.update(overrides)
    return value


class PaperTrialQueueTests(unittest.TestCase):
    def test_selects_oldest_eligible_single_strategy(self):
        result = next_trial([
            admission("later", "2026-08-30T10:00:00+08:00", 6000),
            admission("first", "2026-08-29T10:00:00+08:00", 3800),
        ])
        self.assertEqual(result["status"], "reserved_next_eligible_day")
        self.assertEqual(result["strategy_id"], "first")
        self.assertEqual(result["frozen_planned_loss_twd"], 3800)
        self.assertFalse(result["new_risk"])

    def test_excludes_nonconforming_or_over_cap_admissions(self):
        result = next_trial([
            admission("too-much-risk", "2026-08-29T10:00:00+08:00", 6001),
            admission("night", "2026-08-29T10:00:00+08:00", 3000, session="night"),
            admission("not-qualified", "2026-08-29T10:00:00+08:00", 3000, qualification_decision="rejected"),
        ])
        self.assertEqual(result, {"status": "empty", "new_risk": False, "live_effect": "none"})

    def test_accepts_provisional_observation_without_qualification_authority(self):
        provisional = admission(
            "provisional", "2026-09-01T15:00:00+08:00", 3960,
            qualification_decision="eligible_for_provisional_paper_observation",
            admitted_at="2026-09-01T15:00:00+08:00",
            admission_class="provisional", qualification_authority=False,
            qualification_reference={"path": "workspace/validation/provisional-paper/example.json", "sha256": "a" * 64},
        )
        result = next_trial([provisional])
        self.assertEqual(result["strategy_id"], "provisional")
        self.assertEqual(result["qualification_decision"], "eligible_for_provisional_paper_observation")
        context = prepare_trial_context(
            result, trial_date=date(2026, 9, 2), release_id="trial-release-1",
            image_digest="example.invalid/runtime@sha256:" + "b" * 64,
            decision_sha256="c" * 64, queue_contract_sha256="d" * 64,
            now=datetime(2026, 9, 1, tzinfo=timezone.utc),
        )
        self.assertEqual(context["eligible_strategy_stage"], "provisional_paper")
        provisional["qualification_authority"] = True
        self.assertEqual(next_trial([provisional])["status"], "empty")

    def test_rejects_duplicate_identity(self):
        with self.assertRaises(PaperTrialQueueError):
            next_trial([
                admission("same", "2026-08-29T10:00:00+08:00", 3000),
                admission("same", "2026-08-30T10:00:00+08:00", 3000),
            ])

    def test_context_is_bound_to_the_reserved_strategy_and_one_trial_day(self):
        reservation = next_trial([admission("first", "2026-08-29T10:00:00+08:00", 3800, qualification_reference={"path": "workspace/validation/example.yaml", "sha256": "a" * 64})])
        context = prepare_trial_context(
            reservation, trial_date=date(2026, 9, 1), release_id="trial-release-1",
            image_digest="example.invalid/runtime@sha256:" + "b" * 64,
            decision_sha256="c" * 64, queue_contract_sha256="d" * 64,
            now=datetime(2026, 8, 29, tzinfo=timezone.utc),
        )
        self.assertEqual(context["eligible_strategy_id"], "first")
        self.assertEqual(context["eligible_strategy_stage"], "experimental_paper")
        self.assertEqual(context["maximum_planned_loss_twd"], 3800)
        self.assertEqual(context["trial_date"], "2026-09-01")
        self.assertEqual(context["paper_signal_config_reference"]["path"], "workspace/research/configs/paper.yaml")
        self.assertEqual(context["automation_initial_state"], "PAUSED")

    def test_context_rejects_market_data_not_mounted_by_trial_runtime(self):
        reservation = next_trial([admission("first", "2026-08-29T10:00:00+08:00", 3800, qualification_reference={"path": "workspace/validation/example.yaml", "sha256": "a" * 64})])
        reservation["market_evidence_roots"] = ["workspace/data/market/finmind/Unsupported/Series"]
        with self.assertRaises(PaperTrialQueueError):
            prepare_trial_context(
                reservation, trial_date=date(2026, 9, 1), release_id="trial-release-1",
                image_digest="example.invalid/runtime@sha256:" + "b" * 64,
                decision_sha256="c" * 64, queue_contract_sha256="d" * 64,
                now=datetime(2026, 8, 29, tzinfo=timezone.utc),
            )

    def test_rehearsal_context_is_never_an_active_trial(self):
        reservation = next_trial([admission("first", "2026-08-29T10:00:00+08:00", 3800, qualification_reference={"path": "workspace/validation/example.yaml", "sha256": "a" * 64})])
        context = prepare_trial_rehearsal_context(
            reservation, trial_date=date(2026, 9, 1), release_id="trial-release-1",
            image_digest="example.invalid/runtime@sha256:" + "b" * 64,
            decision_sha256="c" * 64, queue_contract_sha256="d" * 64,
            now=datetime(2026, 8, 29, tzinfo=timezone.utc),
        )
        self.assertEqual(context["status"], "rehearsal")
        self.assertIn("-rehearsal-", context["task_id"])
        self.assertEqual(context["automation_initial_state"], "PAUSED")
