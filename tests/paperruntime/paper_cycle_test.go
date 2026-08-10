package paperruntime_test

import (
	"context"
	"encoding/json"
	"errors"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
	"github.com/hauwei1108/ai-quant-lab/internal/paperruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/policylease"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
)

func TestPaperCycleRunsNonzeroThenFlattensAndReviewsEdgeUnknown(t *testing.T) {
	journal := &paperJournal{}
	cycle, err := paperruntime.NewPaperCycle(journal)
	if err != nil {
		t.Fatal(err)
	}
	result, err := cycle.Run(context.Background(), paperRequest(t, "paper-cycle"))
	if err != nil {
		t.Fatal(err)
	}
	if result.Runtime.Target != 1 || result.Runtime.Receipt == nil || result.Runtime.Reconciliation == nil || result.Runtime.Reconciliation.ActualPosition != 1 || result.FinalPosition != 0 || !result.FinalReconciled {
		t.Fatalf("result=%#v", result)
	}
	if result.Review.ExecutionIntegrity != runtime.PaperReviewPassed || result.Review.EdgeQualification != runtime.PaperEdgeUnknown || result.SQLiteEvidence.Path == "" {
		t.Fatalf("review/evidence=%#v", result)
	}
	if len(journal.input.BrokerEvents) != 6 || journal.input.BrokerEvents[0].Kind() != paperbroker.TMFAuditSubmitted || journal.input.BrokerEvents[4].Kind() != paperbroker.TMFAuditForceFlat || journal.input.BrokerEvents[5].PositionAfter() != 0 {
		t.Fatalf("broker events=%#v", journal.input.BrokerEvents)
	}
	if err := paperbroker.ValidateTMFAuditChain(journal.input.BrokerEvents); err != nil {
		t.Fatal(err)
	}
}

func TestPaperCycleFlattensBeforeReportingJournalFailure(t *testing.T) {
	journal := &paperJournal{paperErr: errors.New("sqlite unavailable")}
	cycle, _ := paperruntime.NewPaperCycle(journal)
	result, err := cycle.Run(context.Background(), paperRequest(t, "paper-journal-failure"))
	if !errors.Is(err, paperruntime.ErrPaperJournalFailure) || result.FinalPosition != 0 || !result.FinalReconciled || !result.Runtime.GovernancePending {
		t.Fatalf("result=%#v err=%v", result, err)
	}
}

type paperJournal struct {
	input    runtime.PaperCycleJournalInput
	paperErr error
}

func (j *paperJournal) JournalPaperCycle(_ context.Context, input runtime.PaperCycleJournalInput) (runtime.EvidenceReference, error) {
	j.input = input
	if j.paperErr != nil {
		return runtime.EvidenceReference{}, j.paperErr
	}
	return runtime.EvidenceReference{Path: "sqlite://runtime_events/paper-cycle", SHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}, nil
}

func (*paperJournal) JournalTMFAudit(context.Context, runtime.TMFJournalInput) error { return nil }

type paperMarket struct{}

func (paperMarket) Snapshot(context.Context, policylease.Lease) (runtime.MarketFrame, error) {
	return runtime.MarketFrame{FrameID: "controlled-day", Session: "day"}, nil
}

type paperSignals struct{}

func (paperSignals) Calculate(context.Context, runtime.MarketFrame, []policylease.StrategyAllocation) ([]runtime.StrategySignal, error) {
	return []runtime.StrategySignal{{StrategyID: "controlled", StrategyVersion: "1", Direction: 1}}, nil
}

func paperRequest(t *testing.T, cycleID string) paperruntime.PaperCycleRequest {
	t.Helper()
	evidence, err := paperrisk.NewEvidenceIdentity("risk_decision", "memory://controlled-risk", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
	if err != nil {
		t.Fatal(err)
	}
	lease, err := json.Marshal(map[string]any{"schema_version": 1, "lease_id": "controlled-lease", "lease_version": "1", "issued_at": "2026-08-11T08:00:00+08:00", "expires_at": "2026-08-11T14:00:00+08:00", "session": "day", "strategy_allocations": []map[string]any{{"strategy_id": "controlled", "strategy_version": "1", "weight_bps": 10000}}, "risk_budget": map[string]any{"max_contracts": 1}, "no_trade": false, "invalidation_conditions": []map[string]any{{"code": "controlled", "description": "test"}}})
	if err != nil {
		t.Fatal(err)
	}
	at := time.Date(2026, 8, 11, 9, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	exitAt := time.Date(2026, 8, 11, 13, 45, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	entry := paperbroker.TMFMarketSummary{EvidenceID: "controlled-entry", Session: paperbroker.TMFSessionDay, ObservedAt: at, Open: 45_000, Low: 44_900, High: 45_100, Close: 45_000, Completed: true}
	exit := paperbroker.TMFMarketSummary{EvidenceID: "controlled-exit", Session: paperbroker.TMFSessionDay, ObservedAt: exitAt, Open: 45_020, Low: 44_900, High: 45_100, Close: 45_020, Completed: true}
	identity := paperrisk.TMFProposalIdentity{TaskID: paperrisk.TMFTaskID(cycleID), Mode: "paper", Product: "TMF", StrategyID: "controlled", StrategyVersion: "1", StrategyStatus: "experimental_paper"}
	risk := paperrisk.TMFPolicy13Request{Context: identity, Proposal: identity, Snapshot: paperrisk.TMFAccountSnapshot{SourceTool: "broker", Verified: true, AsOf: at.Add(-time.Minute), EquityTWD: 200_000, AccountHighWaterTWD: 200_000, AvailableMarginTWD: 200_000}, Order: paperrisk.TMFOrder{Session: paperrisk.TMFTradingSessionDay, Quantity: 1, Side: paperrisk.OrderSideBuy, PositionEffect: paperrisk.PositionEffectOpen, PlannedLossTWD: 4_000, EntryPriceTWD: 45_000, ProtectiveStopTWD: 44_608, PointValueTWD: 10, CostsTWD: 80, EstimatedMarginTWD: 31_800}, EvaluatedAt: at, Evidence: evidence}
	return paperruntime.PaperCycleRequest{CycleID: cycleID, At: at, LeaseJSON: lease, Market: paperMarket{}, Signals: paperSignals{}, Risk: risk, EntryMarket: entry, ExitMarket: exit, ProtectiveStopTWD: 44_608}
}
