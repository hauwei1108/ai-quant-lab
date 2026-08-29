import unittest

from tools.ops.lib.paper_trial_queue import PaperTrialQueueError, next_trial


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

    def test_rejects_duplicate_identity(self):
        with self.assertRaises(PaperTrialQueueError):
            next_trial([
                admission("same", "2026-08-29T10:00:00+08:00", 3000),
                admission("same", "2026-08-30T10:00:00+08:00", 3000),
            ])
