import pathlib
import unittest

import yaml


ROOT = pathlib.Path(__file__).resolve().parents[2]


class AgentPaperOperationalDayContractTests(unittest.TestCase):
    def test_github_agent_has_bounded_aws_snapshot_and_decision_bridge(self):
        workflow_path = ROOT / ".github/workflows/agent-paper-decisions.yml"
        workflow = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
        jobs = workflow["jobs"]

        self.assertIn("materialize-paper-inputs", jobs)
        self.assertIn("publish-paper-decision", jobs)

        materialize = jobs["materialize-paper-inputs"]
        publish = jobs["publish-paper-decision"]
        codex = jobs["run-codex-decision"]

        self.assertEqual(materialize["permissions"], {"contents": "read", "id-token": "write"})
        self.assertEqual(publish["permissions"], {"contents": "read", "id-token": "write"})
        self.assertNotIn("id-token", codex.get("permissions", {}))
        self.assertNotIn("OPENAI_API_KEY", str(materialize))
        self.assertNotIn("OPENAI_API_KEY", str(publish))

        self.assertIn("materialize-paper-inputs", codex["needs"])
        self.assertIn("validate-agent-decision", publish["needs"])
        self.assertIn("paper-inputs/", workflow_path.read_text(encoding="utf-8"))
        self.assertIn("paper-decisions/", workflow_path.read_text(encoding="utf-8"))
        self.assertIn("--if-none-match", workflow_path.read_text(encoding="utf-8"))

    def test_intraday_requires_same_day_premarket_and_position_snapshot(self):
        source = (ROOT / ".github/workflows/agent-paper-decisions.yml").read_text(encoding="utf-8")
        self.assertIn("premarket.json", source)
        self.assertIn("paper_position", (ROOT / "internal/agentpaper/input.go").read_text(encoding="utf-8"))
        self.assertNotIn('"premarket_decision":"missing"', source)
        self.assertNotIn('"paper_position_snapshot":"missing"', source)


if __name__ == "__main__":
    unittest.main()
