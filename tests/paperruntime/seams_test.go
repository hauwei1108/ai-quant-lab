package paperruntime_test

import (
	"context"
	"errors"
	"os/exec"
	"path/filepath"
	goruntime "runtime"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
	"github.com/hauwei1108/ai-quant-lab/internal/paperruntime"
)

func TestPaperCandidateModeHasNoOperationalEffectOrNewRisk(t *testing.T) {
	t.Parallel()

	offline := paperruntime.OfflineRehearsal()
	candidate := paperruntime.PaperCandidate()

	if offline.Name() != "offline_rehearsal" || candidate.Name() != "paper_candidate" {
		t.Fatalf("modes = %q, %q", offline.Name(), candidate.Name())
	}
	if candidate.OperationalEffect() != paperruntime.OperationalEffectNone || candidate.AllowsNewRisk() || candidate.CanaryEligible() {
		t.Fatalf("paper candidate authority leaked: %#v", candidate)
	}
	result, err := paperruntime.Run(context.Background(), paperruntime.RunRequest{Mode: candidate})
	if err != nil {
		t.Fatal(err)
	}
	if result.Mode().Name() != candidate.Name() || result.OperationalEffect() != paperruntime.OperationalEffectNone || result.AllowsNewRisk() || result.CanaryEligible() {
		t.Fatalf("paper candidate run = %#v", result)
	}
}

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
			if err != nil {
				t.Fatalf("Evaluate missing prerequisites: %v", err)
			}
			if rejected.Allowed() || rejected.ReasonCode() != test.want || rejected.Evidence().Present() {
				t.Fatalf("missing prerequisites decision = %#v", rejected)
			}
		})
	}

	evidence, err := paperrisk.NewEvidenceIdentity("risk_decision", "memory://risk/cycle-1", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
	if err != nil {
		t.Fatal(err)
	}
	request := paperrisk.Request{
		Context:          "context-1",
		Policy:           "risk-policy-1.3.0",
		Snapshot:         "snapshot-1",
		AutomationGate:   "gate-1",
		SessionEvidence:  "session-1",
		DecisionEvidence: evidence,
		Approved:         true,
		ReasonCode:       "within_policy",
	}
	approved, err := paperrisk.Evaluate(context.Background(), request)
	if err != nil {
		t.Fatal(err)
	}
	if !approved.Allowed() || approved.Evidence() != evidence {
		t.Fatalf("approved decision = %#v", approved)
	}
	request.Approved, request.ReasonCode = false, "mutated_after_evaluate"
	if !approved.Allowed() || approved.ReasonCode() != "within_policy" || approved.Evidence() != evidence {
		t.Fatalf("decision was mutable through request: %#v", approved)
	}
}

func TestPaperBrokerLifecycleIsLocalIdempotentAndFailsClosed(t *testing.T) {
	t.Parallel()

	clock := time.Date(2026, 8, 10, 4, 55, 0, 0, time.FixedZone("CST", 8*60*60))
	broker := paperbroker.NewLocalLedger()
	if broker.MayConnectFormalBroker() {
		t.Fatal("local paper broker must never expose a formal broker connection")
	}

	request := paperbroker.SubmitRequest{CommandID: "submit-1", CycleID: "cycle-1", Target: 1, At: clock}
	first, err := broker.Submit(context.Background(), request)
	if err != nil {
		t.Fatal(err)
	}
	second, err := broker.Submit(context.Background(), request)
	if err != nil {
		t.Fatal(err)
	}
	if first.OrderID() != second.OrderID() || !second.Replayed() {
		t.Fatalf("idempotent submit = %#v, %#v", first, second)
	}
	if _, err := broker.Submit(context.Background(), paperbroker.SubmitRequest{CommandID: "submit-1", CycleID: "cycle-1", Target: -1, At: clock}); !errors.Is(err, paperbroker.ErrCommandConflict) {
		t.Fatalf("conflicting replay error = %v", err)
	}
	if _, err := broker.Settle(context.Background(), paperbroker.SettleRequest{OrderID: first.OrderID(), At: clock}); err != nil {
		t.Fatal(err)
	}
	stopRequest := paperbroker.StopRequest{CommandID: "stop-1", CycleID: "cycle-1", At: clock.Add(time.Minute), Triggered: false, ReasonCode: "stop_checked"}
	stop, err := broker.MonitorStop(context.Background(), stopRequest)
	if err != nil {
		t.Fatal(err)
	}
	replayedStop, err := broker.MonitorStop(context.Background(), stopRequest)
	if err != nil || !replayedStop.Replayed() || replayedStop.Event().SHA256() != stop.Event().SHA256() {
		t.Fatalf("stop replay = %#v, %#v, %v", stop, replayedStop, err)
	}
	if err := broker.RequireZeroExposureAfter0500(clock.Add(10 * time.Minute)); !errors.Is(err, paperbroker.ErrZeroExposureRequired) {
		t.Fatalf("05:00 exposure error = %v", err)
	}
	if err := broker.RequireZeroExposureAtDayEnd(); !errors.Is(err, paperbroker.ErrZeroExposureRequired) {
		t.Fatalf("day-end exposure error = %v", err)
	}
	if _, err := broker.Close(context.Background(), paperbroker.CloseRequest{CommandID: "close-1", CycleID: "cycle-1", At: clock.Add(10 * time.Minute), ReasonCode: "session_close"}); err != nil {
		t.Fatal(err)
	}
	if err := broker.RequireZeroExposureAfter0500(clock.Add(10 * time.Minute)); err != nil {
		t.Fatal(err)
	}
	if err := broker.RequireZeroExposureAtDayEnd(); err != nil {
		t.Fatal(err)
	}

	broker.MarkUnknownForReconciliation()
	if _, err := broker.Submit(context.Background(), paperbroker.SubmitRequest{CommandID: "submit-2", CycleID: "cycle-2", Target: 1, At: clock}); !errors.Is(err, paperbroker.ErrReconciliationRequired) {
		t.Fatalf("unknown state must require reconcile: %v", err)
	}
	if _, err := broker.Reconcile(context.Background(), paperbroker.ReconcileRequest{CycleID: "cycle-2", ExpectedPosition: 0, At: clock}); err != nil {
		t.Fatal(err)
	}
	if _, err := broker.Snapshot(context.Background(), paperbroker.SnapshotRequest{CycleID: "cycle-2", At: clock}); err != nil {
		t.Fatal(err)
	}
	events := broker.Events()
	if len(events) < 6 {
		t.Fatalf("event chain too short: %#v", events)
	}
	for index, event := range events {
		if event.Sequence() != uint64(index+1) || event.SHA256() == "" {
			t.Fatalf("event[%d] = %#v", index, event)
		}
		if index > 0 && event.PreviousSHA256() != events[index-1].SHA256() {
			t.Fatalf("event chain broken at %d: %#v", index, event)
		}
	}
}

func TestPaperCandidateDependencyGraphHasNoProcessOrPythonRuntime(t *testing.T) {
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
			t.Fatalf("paper candidate has forbidden dependency %q", strings.TrimSpace(forbidden))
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
