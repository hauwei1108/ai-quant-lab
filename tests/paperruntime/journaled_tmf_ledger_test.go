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

// journalDecision obtains an allowed decision the only way the Risk package
// offers one: through the fixed TMF policy evaluation, never a caller flag.
func journalDecision(t *testing.T) paperrisk.Decision {
	t.Helper()
	e, err := paperrisk.NewEvidenceIdentity("risk_decision", "memory://journal", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
	if err != nil {
		t.Fatal(err)
	}
	at := journalAt(8, 59)
	identity := paperrisk.TMFProposalIdentity{TaskID: "tmf-paper-day", Mode: "paper", Product: "TMF", StrategyID: "price-shock", StrategyVersion: "1.0.0", StrategyStatus: "experimental_paper"}
	d, err := paperrisk.EvaluateTMFPolicy13(context.Background(), paperrisk.TMFPolicy13Request{
		Context: identity, Proposal: identity,
		Snapshot:    paperrisk.TMFAccountSnapshot{SourceTool: "broker", Verified: true, AsOf: at.Add(-time.Minute), EquityTWD: 320_000, AccountHighWaterTWD: 320_000, AvailableMarginTWD: 320_000},
		Order:       paperrisk.TMFOrder{Session: paperrisk.TMFTradingSessionDay, Quantity: 1, Side: paperrisk.OrderSideBuy, PositionEffect: paperrisk.PositionEffectOpen, PlannedLossTWD: 4_000, EntryPriceTWD: 45_000, ProtectiveStopTWD: 44_608, PointValueTWD: 10, CostsTWD: 80, EstimatedMarginTWD: 31_800},
		EvaluatedAt: at, Evidence: e,
	})
	if err != nil || !d.Allowed() {
		t.Fatalf("risk=%+v err=%v", d, err)
	}
	return d
}
func journalAt(hour, minute int) time.Time {
	return time.Date(2026, time.July, 27, hour, minute, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
}
