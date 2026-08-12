// Package paperruntime owns one complete, bounded local Paper cycle.
package paperruntime

import (
	"context"
	"errors"
	"fmt"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
	"github.com/hauwei1108/ai-quant-lab/internal/policylease"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
)

var (
	ErrPaperCycleInvalid   = errors.New("local Paper cycle input 無效")
	ErrPaperCycleNotFlat   = errors.New("local Paper cycle 未歸零")
	ErrPaperJournalFailure = errors.New("local Paper cycle SQLite journal 寫入失敗")
)

type PaperCycleRequest struct {
	CycleID           string
	At                time.Time
	LeaseJSON         []byte
	PortfolioDecision *runtime.PortfolioDecision
	RequestID         string
	AssessmentDigest  string
	ContextDigest     string
	Market            runtime.MarketSnapshotPort
	Signals           runtime.SignalCalculationPort
	Risk              paperrisk.TMFPolicy13Request
	EntryMarket       paperbroker.TMFMarketSummary
	ExitMarket        paperbroker.TMFMarketSummary
	ProtectiveStopTWD float64
}

type PaperCycleResult struct {
	Runtime         runtime.RunResult           `json:"runtime"`
	Calls           runtime.LocalPaperPortCalls `json:"calls"`
	FinalPosition   int                         `json:"final_position"`
	FinalReconciled bool                        `json:"final_reconciled"`
	Review          runtime.PaperReview         `json:"review"`
	SQLiteEvidence  runtime.EvidenceReference   `json:"sqlite_evidence"`
}

// PaperCycle owns Runtime -> Risk -> local Broker -> reconciliation -> flat ->
// durable review. It has no formal broker dependency and no Live mode switch.
type paperCycleJournal interface {
	runtime.PaperCycleJournalPort
	runtime.TMFJournalPort
}

type PaperCycle struct{ journal paperCycleJournal }

func NewPaperCycle(journal paperCycleJournal) (PaperCycle, error) {
	if journal == nil {
		return PaperCycle{}, ErrPaperCycleInvalid
	}
	return PaperCycle{journal: journal}, nil
}

func (c PaperCycle) Run(ctx context.Context, request PaperCycleRequest) (PaperCycleResult, error) {
	if ctx.Err() != nil {
		return PaperCycleResult{}, ctx.Err()
	}
	lease, err := policylease.DecodeStrict(request.LeaseJSON)
	if err != nil {
		return PaperCycleResult{}, ErrPaperCycleInvalid
	}
	noTrade := lease.NoTrade
	if request.CycleID == "" || request.At.IsZero() || len(request.LeaseJSON) == 0 || request.Market == nil || request.Signals == nil ||
		(!noTrade && (request.EntryMarket.Session != paperbroker.TMFSessionDay || request.ExitMarket.Session != paperbroker.TMFSessionDay || request.ProtectiveStopTWD <= 0)) {
		return PaperCycleResult{}, ErrPaperCycleInvalid
	}
	if request.RequestID != "" {
		if request.PortfolioDecision == nil || request.AssessmentDigest == "" || request.ContextDigest == "" {
			return PaperCycleResult{}, ErrPaperCycleInvalid
		}
		decisionReference, journal, ok := request.PortfolioDecision, c.journal, false
		if decisionReference != nil {
			if decisionJournal, exists := journal.(runtime.AgentDecisionJournalPort); exists {
				ok = true
				if _, err := decisionJournal.JournalAgentDecision(ctx, runtime.AgentDecisionJournalInput{CycleID: request.CycleID, At: request.At, RequestID: request.RequestID, AssessmentDigest: request.AssessmentDigest, ContextDigest: request.ContextDigest, Decision: *decisionReference}); err != nil {
					return PaperCycleResult{}, fmt.Errorf("%w: agent decision: %v", ErrPaperJournalFailure, err)
				}
			}
		}
		if !ok {
			return PaperCycleResult{}, ErrPaperCycleInvalid
		}
	}
	rawLedger := paperbroker.NewLocalLedger()
	ledger, err := NewJournaledTMFLedger(rawLedger, c.journal)
	if err != nil {
		return PaperCycleResult{}, err
	}
	ports, err := runtime.NewLocalPaperPorts(runtime.LocalPaperPortsRequest{Market: request.Market, Signals: request.Signals, NoTrade: noTrade, Risk: request.Risk, Ledger: ledger, EntryMarket: request.EntryMarket, ProtectiveStopTWD: request.ProtectiveStopTWD, At: request.At})
	if err != nil {
		return PaperCycleResult{}, err
	}
	result, runErr := runtime.RunLocalPaper(ctx, runtime.RunInput{
		CycleID: request.CycleID, At: request.At, LeaseJSON: append([]byte(nil), request.LeaseJSON...),
		PortfolioDecision: request.PortfolioDecision,
		EvidencePath:      "embedded://paper-cycle/" + request.CycleID + "/runtime", Evidence: runtime.NewMemoryEvidencePublisher(),
	}, ports)
	finalAt := request.ExitMarket.ObservedAt
	if finalAt.IsZero() {
		finalAt = request.At
	}
	if flatErr := flatten(ctx, ledger, request.ExitMarket, finalAt); flatErr != nil {
		return PaperCycleResult{Runtime: result, Calls: ports.Calls()}, fmt.Errorf("%w: %v", ErrPaperCycleNotFlat, flatErr)
	}
	if len(ledger.AuditEvents()) > 0 {
		final, finalErr := ledger.Snapshot(ctx, paperbroker.TMFSnapshotRequest{CycleID: request.CycleID, Market: request.ExitMarket, EventAt: finalAt.Add(time.Microsecond)})
		if finalErr != nil || !final.Verified() || final.Position() != 0 {
			return PaperCycleResult{Runtime: result, Calls: ports.Calls()}, fmt.Errorf("%w: %v", ErrPaperCycleNotFlat, finalErr)
		}
	} else if ledger.Position() != 0 {
		return PaperCycleResult{Runtime: result, Calls: ports.Calls()}, ErrPaperCycleNotFlat
	}
	cycleResult := PaperCycleResult{
		Runtime: result, Calls: ports.Calls(), FinalPosition: 0, FinalReconciled: true,
		Review: runtime.PaperReview{ExecutionIntegrity: runtime.PaperReviewPassed, EdgeQualification: runtime.PaperEdgeUnknown, ReasonCode: "controlled_cycle_cannot_qualify_edge"},
	}
	if runErr != nil {
		return cycleResult, runErr
	}
	reference, err := c.journal.JournalPaperCycle(ctx, runtime.PaperCycleJournalInput{
		CycleID: request.CycleID, Runtime: result, BrokerEvents: ledger.AuditEvents(), FinalPosition: 0,
		FinalReconciled: true, Review: cycleResult.Review, CompletedAt: finalAt.Add(2 * time.Microsecond),
	})
	if err != nil {
		cycleResult.Runtime.GovernancePending = true
		return cycleResult, fmt.Errorf("%w: %v", ErrPaperJournalFailure, err)
	}
	cycleResult.SQLiteEvidence = reference
	return cycleResult, nil
}

func flatten(ctx context.Context, ledger *JournaledTMFLedger, market paperbroker.TMFMarketSummary, at time.Time) error {
	if ledger.Position() == 0 {
		return nil
	}
	events := ledger.AuditEvents()
	if len(events) == 0 {
		return ErrPaperCycleNotFlat
	}
	orderID := events[0].OrderID()
	if _, err := ledger.MonitorStop(ctx, paperbroker.TMFStopRequest{OrderID: orderID, Market: market, EventAt: at}); err != nil {
		return err
	}
	_, err := ledger.ForceFlat(ctx, paperbroker.TMFForceFlatRequest{CommandID: "local-paper-flat-" + events[0].CycleID(), OrderID: orderID, Market: market, EventAt: at})
	return err
}
