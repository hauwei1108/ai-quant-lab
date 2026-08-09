package paperruntime_test

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
	"github.com/hauwei1108/ai-quant-lab/internal/paperruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
)

func TestJournaledTMFLedgerFailsClosedAfterJournalFailure(t *testing.T) {
	ledger, err := paperruntime.NewJournaledTMFLedger(paperbroker.NewLocalLedger(), failingTMFJournal{})
	if err != nil {
		t.Fatal(err)
	}
	_, err = ledger.Submit(context.Background(), paperbroker.TMFSubmitRequest{CommandID: "journal-down", CycleID: "journal-down-cycle", Session: paperbroker.TMFSessionDay, Side: paperbroker.TMFBuy, Quantity: 1, LimitPrice: 45_000, ProtectiveStopTWD: 44_608, EstimatedMarginTWD: paperbroker.TMFEstimatedMarginTWD, RiskAuthorization: journalDecision(t), EventAt: journalAt(9, 0)})
	if err == nil || !ledger.GovernancePending() {
		t.Fatalf("first submit err=%v pending=%v", err, ledger.GovernancePending())
	}
	_, err = ledger.Submit(context.Background(), paperbroker.TMFSubmitRequest{CommandID: "blocked-after-journal", CycleID: "journal-down-cycle", Session: paperbroker.TMFSessionDay, Side: paperbroker.TMFBuy, Quantity: 1, LimitPrice: 45_000, ProtectiveStopTWD: 44_608, EstimatedMarginTWD: paperbroker.TMFEstimatedMarginTWD, RiskAuthorization: journalDecision(t), EventAt: journalAt(10, 0)})
	if !errors.Is(err, paperruntime.ErrTMFJournalUnavailable) {
		t.Fatalf("subsequent submit err=%v", err)
	}
}

type failingTMFJournal struct{}

func (failingTMFJournal) JournalTMFAudit(context.Context, runtime.TMFJournalInput) error {
	return errors.New("store unavailable")
}
func journalDecision(t *testing.T) paperrisk.Decision {
	t.Helper()
	e, err := paperrisk.NewEvidenceIdentity("risk_decision", "memory://journal", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
	if err != nil {
		t.Fatal(err)
	}
	d, err := paperrisk.Evaluate(context.Background(), paperrisk.Request{Context: "context", Policy: "policy", Snapshot: "snapshot", AutomationGate: "gate", SessionEvidence: "session", DecisionEvidence: e, Approved: true, ReasonCode: "approved"})
	if err != nil {
		t.Fatal(err)
	}
	return d
}
func journalAt(hour, minute int) time.Time {
	return time.Date(2026, time.July, 27, hour, minute, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
}
