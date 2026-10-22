"""Recovery contracts that cross the Go Host and registered Python Broker."""
from pathlib import Path
import re
import unittest

from tools.broker.lib import snapshot_failures

ROOT = Path(__file__).resolve().parents[2]


class RecoveryBoundaryContractTests(unittest.TestCase):
    def test_registered_broker_causes_remain_in_the_host_projection(self):
        source = (ROOT / "internal/papercontrol/recovery_helpers.go").read_text(encoding="utf-8")
        projection = source[source.index("func recoveryFailureDetails("):source.index("func (r *Recovery) command(")]
        fields = dict(re.findall(r'"(failure_stage|failure_kind|exception_type)": "([^"\n]+)"', projection))
        for field, values in (
            ("failure_stage", snapshot_failures.FAILURE_STAGES),
            ("exception_type", snapshot_failures.EXCEPTION_TYPES),
            ("failure_kind", {kind for kind, _ in snapshot_failures.SDK_ERRORS.values()}),
        ):
            self.assertTrue(values.issubset(set(fields[field].split())), field)
        # The Runtime's Broker adapter keeps the same exception whitelist.
        adapter = (ROOT / "internal/agentpaperexecution/shioaji_broker.go").read_text(encoding="utf-8")
        case_list = adapter[adapter.index("switch exception {"):]
        case_list = case_list[:case_list.index("default:")]
        self.assertTrue(snapshot_failures.EXCEPTION_TYPES.issubset(set(re.findall(r'"([A-Za-z]+)"', case_list))))

    def test_formal_control_requires_both_owner_actors_and_main(self):
        workflow = (ROOT / ".github/workflows/cloud-operations.yml").read_text(encoding="utf-8")
        for expected in ('test "$ORIGINAL_ACTOR" = "$REPOSITORY_OWNER"', 'test "$TRIGGERING_ACTOR" = "$REPOSITORY_OWNER"', 'test "$WORKFLOW_REF" = refs/heads/main'):
            self.assertIn(expected, workflow)


if __name__ == "__main__":
    unittest.main()
