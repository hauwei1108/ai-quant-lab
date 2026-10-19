"""End-to-end operational completion keeps its canonical home.

Moved from tests/cloud/test_deployment_contract.py when AGENTS.md was retired.
The glossary term lives in CONTEXT.md; the affected-chain checklist, the
not_observed rule and the completion fields live in the paper-ops skill.
"""

from __future__ import annotations

import pathlib
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[2]
PAPER_OPS = ROOT / ".claude" / "skills" / "paper-ops"
END_TO_END_CHAIN = PAPER_OPS / "references" / "end-to-end-chain.md"


class OperationalCompletionTest(unittest.TestCase):
    def test_operational_completion_covers_the_full_affected_chain(self) -> None:
        context = (ROOT / "CONTEXT.md").read_text(encoding="utf-8")
        policy = END_TO_END_CHAIN.read_text(encoding="utf-8")
        self.assertIn("端到端營運完成（End-to-end Operational Completion）", context)
        for boundary in (
            "Scheduler／Trigger",
            "service 最終 Result 與 exit code",
            "Agent／Decision",
            "Risk／Broker／Order／Fill／Position",
            "取消／停損／歸零／Reconciliation",
            "SQLite／Operation Log／Alert／Dashboard",
            "Rollback／Recovery／後續排程",
            "Live 隔離",
            "不得宣稱主目標完成",
            "not_observed",
        ):
            self.assertIn(boundary, policy)
        self.assertIn("只驗證受影響鏈", policy)

    def test_completion_report_keeps_the_four_status_fields(self) -> None:
        policy = END_TO_END_CHAIN.read_text(encoding="utf-8")
        for field in ("code_fixed", "control_plane_verified", "runtime_started", "full_cycle_completed"):
            self.assertIn(f"`{field}`", policy)

    def test_paper_ops_skill_points_to_the_chain_reference(self) -> None:
        skill = (PAPER_OPS / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("references/end-to-end-chain.md", skill)


if __name__ == "__main__":
    unittest.main()
