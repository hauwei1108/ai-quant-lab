package paperruntime_test

import (
	"context"
	"os/exec"
	"path/filepath"
	goruntime "runtime"
	"strings"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
)

func TestRiskDecisionFailsClosedAndCannotBeOverridden(t *testing.T) {
	t.Parallel()

	missing := []struct {
		name    string
		request paperrisk.Request
		want    string
	}{
		{name: "context", want: paperrisk.ReasonContextMissing},
		{name: "policy", request: paperrisk.Request{Context: "context-1"}, want: paperrisk.ReasonPolicyMissing},
		{name: "snapshot", request: paperrisk.Request{Context: "context-1", Policy: "risk-policy-1.3.0"}, want: paperrisk.ReasonSnapshotMissing},
		{name: "automation gate", request: paperrisk.Request{Context: "context-1", Policy: "risk-policy-1.3.0", Snapshot: "snapshot-1"}, want: paperrisk.ReasonAutomationGateMissing},
		{name: "session evidence", request: paperrisk.Request{Context: "context-1", Policy: "risk-policy-1.3.0", Snapshot: "snapshot-1", AutomationGate: "gate-1"}, want: paperrisk.ReasonSessionEvidenceMissing},
		{name: "decision evidence", request: paperrisk.Request{Context: "context-1", Policy: "risk-policy-1.3.0", Snapshot: "snapshot-1", AutomationGate: "gate-1", SessionEvidence: "session-1"}, want: paperrisk.ReasonDecisionEvidenceMissing},
	}
	for _, test := range missing {
		test := test
		t.Run(test.name, func(t *testing.T) {
			t.Parallel()
			rejected, err := paperrisk.Evaluate(context.Background(), test.request)
			if err != nil || rejected.Allowed() || rejected.ReasonCode() != test.want || rejected.Evidence().Present() {
				t.Fatalf("decision=%#v err=%v", rejected, err)
			}
		})
	}

	evidence, err := paperrisk.NewEvidenceIdentity("risk_decision", "memory://risk/cycle-1", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
	if err != nil {
		t.Fatal(err)
	}
	request := paperrisk.Request{Context: "context-1", Policy: "risk-policy-1.3.0", Snapshot: "snapshot-1", AutomationGate: "gate-1", SessionEvidence: "session-1", DecisionEvidence: evidence, Approved: true, ReasonCode: "within_policy"}
	approved, err := paperrisk.Evaluate(context.Background(), request)
	if err != nil {
		t.Fatal(err)
	}
	request.Approved, request.ReasonCode = false, "mutated_after_evaluate"
	if !approved.Allowed() || approved.ReasonCode() != "within_policy" || approved.Evidence() != evidence {
		t.Fatalf("decision was mutable: %#v", approved)
	}
	if paperbroker.NewLocalLedger().MayConnectFormalBroker() {
		t.Fatal("local Paper broker exposed a formal broker connection")
	}
}

func TestPaperCycleDependencyGraphHasNoProcessOrPythonRuntime(t *testing.T) {
	t.Parallel()
	goExecutable := filepath.Join(goruntime.GOROOT(), "bin", "go.exe")
	command := exec.Command(goExecutable, "list", "-deps", "./internal/paperruntime", "./internal/paperrisk", "./internal/paperbroker")
	command.Dir = repoRoot(t)
	output, err := command.CombinedOutput()
	if err != nil {
		t.Fatalf("go list dependencies: %v\n%s", err, output)
	}
	dependencies := "\n" + strings.ReplaceAll(string(output), "\r\n", "\n")
	for _, forbidden := range []string{"\nos/exec\n", "\ngithub.com/hauwei1108/ai-quant-lab/internal/strategyeval\n"} {
		if strings.Contains(dependencies, forbidden) {
			t.Fatalf("paper cycle has forbidden dependency %q", strings.TrimSpace(forbidden))
		}
	}
}

func repoRoot(t *testing.T) string {
	t.Helper()
	root, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	return root
}
