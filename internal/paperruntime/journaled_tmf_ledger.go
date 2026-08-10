package paperruntime

import (
	"context"
	"errors"
	"sync"

	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
)

var ErrTMFJournalUnavailable = errors.New("TMF Journal 不可用")

// JournaledTMFLedger owns the local TMF ledger and its narrow runtime journal.
type JournaledTMFLedger struct {
	mu                sync.Mutex
	ledger            *paperbroker.LocalLedger
	journal           runtime.TMFJournalPort
	cursor            int
	governancePending bool
}

func NewJournaledTMFLedger(ledger *paperbroker.LocalLedger, journal runtime.TMFJournalPort) (*JournaledTMFLedger, error) {
	if ledger == nil || journal == nil {
		return nil, ErrTMFJournalUnavailable
	}
	return &JournaledTMFLedger{ledger: ledger, journal: journal}, nil
}
func (l *JournaledTMFLedger) GovernancePending() bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.governancePending
}

func (l *JournaledTMFLedger) Position() int { return l.ledger.TMFPosition() }

func (l *JournaledTMFLedger) AuditEvents() []paperbroker.TMFAuditEvent {
	return l.ledger.TMFAuditEvents()
}

func (l *JournaledTMFLedger) Submit(ctx context.Context, r paperbroker.TMFSubmitRequest) (paperbroker.TMFReceipt, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.governancePending {
		return paperbroker.TMFReceipt{}, ErrTMFJournalUnavailable
	}
	receipt, err := l.ledger.SubmitTMF(ctx, r)
	if err != nil {
		return receipt, err
	}
	return receipt, l.flush(ctx)
}
func (l *JournaledTMFLedger) Settle(ctx context.Context, r paperbroker.TMFSettleRequest) (paperbroker.TMFReceipt, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	receipt, err := l.ledger.SettleTMF(ctx, r)
	if err != nil {
		return receipt, err
	}
	return receipt, l.flush(ctx)
}
func (l *JournaledTMFLedger) MonitorStop(ctx context.Context, r paperbroker.TMFStopRequest) (paperbroker.TMFStopReceipt, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	receipt, err := l.ledger.MonitorTMFStop(ctx, r)
	if err != nil {
		return receipt, err
	}
	return receipt, l.flush(ctx)
}
func (l *JournaledTMFLedger) ForceFlat(ctx context.Context, r paperbroker.TMFForceFlatRequest) (paperbroker.TMFForceFlatReceipt, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	receipt, err := l.ledger.ForceFlatTMF(ctx, r)
	if err != nil {
		return receipt, err
	}
	return receipt, l.flush(ctx)
}
func (l *JournaledTMFLedger) Snapshot(ctx context.Context, r paperbroker.TMFSnapshotRequest) (paperbroker.TMFAccountSnapshot, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	snapshot, err := l.ledger.SnapshotTMF(ctx, r)
	if err != nil {
		return snapshot, err
	}
	return snapshot, l.flush(ctx)
}
func (l *JournaledTMFLedger) flush(ctx context.Context) error {
	events := l.ledger.TMFAuditEvents()
	for l.cursor < len(events) {
		event := events[l.cursor]
		if err := l.journal.JournalTMFAudit(ctx, runtime.TMFJournalInput{CycleID: event.CycleID(), Event: event}); err != nil {
			l.governancePending = true
			return err
		}
		l.cursor++
	}
	l.governancePending = false
	return nil
}
