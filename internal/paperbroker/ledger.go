// Package paperbroker provides the single local, replayable TMF Paper broker.
// It contains no network, credential, formal broker endpoint, or Live switch.
package paperbroker

import (
	"errors"
	"strings"
	"sync"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/evidence"
)

var (
	ErrCommandConflict         = errors.New("paper broker command id 衝突")
	ErrReconciliationRequired  = errors.New("paper broker 未知狀態必須先 reconcile")
	ErrZeroExposureRequired    = errors.New("paper broker 交易日結束或 05:00 後必須零曝險")
	ErrUnknownOrder            = errors.New("paper broker order 不存在")
	ErrInvalidLifecycleRequest = errors.New("paper broker lifecycle request 無效")
	ErrPartialFillUnsupported  = errors.New("paper broker TMF partial fill unsupported")
	ErrTMFOpenOrderPending     = errors.New("paper broker TMF open order pending")
)

// Event is the hash-linked internal mutation record used by TMF receipts.
type Event struct {
	sequence uint64
	typeName string
	cycleID  string
	orderID  string
	target   int
	at       time.Time
	previous string
	sha256   string
}

func (e Event) Sequence() uint64       { return e.sequence }
func (e Event) Type() string           { return e.typeName }
func (e Event) CycleID() string        { return e.cycleID }
func (e Event) OrderID() string        { return e.orderID }
func (e Event) Target() int            { return e.target }
func (e Event) At() time.Time          { return e.at }
func (e Event) PreviousSHA256() string { return e.previous }
func (e Event) SHA256() string         { return e.sha256 }

type tmfLedgerState struct {
	orders           map[string]tmfOrder
	submits          map[string]TMFSubmitRequest
	submitReceipts   map[string]TMFReceipt
	snapshots        map[string]TMFAccountSnapshot
	position         int
	entryPrice       float64
	realizedPNLTWD   float64
	feesTWD          float64
	highWaterTWD     float64
	stopReceipts     map[string]TMFStopReceipt
	forceRequests    map[string]TMFForceFlatRequest
	forceReceipts    map[string]TMFForceFlatReceipt
	auditEvents      []TMFAuditEvent
	lastOrderID      string
	lastSide         TMFSide
	lastQuantity     int
	lastRiskEvidence tmfAuditEvidence
}

type LocalLedger struct {
	mu                     sync.Mutex
	reconciliationRequired bool
	tmf                    tmfLedgerState
	events                 []Event
}

func NewLocalLedger() *LocalLedger {
	return &LocalLedger{tmf: tmfLedgerState{
		orders: make(map[string]tmfOrder), submits: make(map[string]TMFSubmitRequest), submitReceipts: make(map[string]TMFReceipt), snapshots: make(map[string]TMFAccountSnapshot),
		stopReceipts: make(map[string]TMFStopReceipt), forceRequests: make(map[string]TMFForceFlatRequest), forceReceipts: make(map[string]TMFForceFlatReceipt), highWaterTWD: TMFInitialEquityTWD,
	}}
}

func (*LocalLedger) MayConnectFormalBroker() bool { return false }

func (l *LocalLedger) TMFPosition() int {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.tmf.position
}

// MarkUnknownForReconciliation prevents any new submit after an ambiguous
// broker outcome. Risk-reducing controls remain available.
func (l *LocalLedger) MarkUnknownForReconciliation() {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.reconciliationRequired = true
}

func (l *LocalLedger) RequireZeroExposureAfter0500(at time.Time) error {
	if at.IsZero() || at.Hour() < 5 {
		return nil
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.tmf.position != 0 {
		return ErrZeroExposureRequired
	}
	return nil
}

func (l *LocalLedger) RequireZeroExposureAtDayEnd() error {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.tmf.position != 0 {
		return ErrZeroExposureRequired
	}
	return nil
}

func (l *LocalLedger) Events() []Event {
	l.mu.Lock()
	defer l.mu.Unlock()
	return append([]Event(nil), l.events...)
}

func (l *LocalLedger) appendEvent(typeName, cycleID, orderID string, target int, at time.Time) (Event, error) {
	previous := ""
	if count := len(l.events); count > 0 {
		previous = l.events[count-1].sha256
	}
	sequence := uint64(len(l.events) + 1)
	content, err := evidence.CanonicalJSON(map[string]any{
		"sequence": sequence, "type": typeName, "cycle_id": cycleID, "order_id": orderID,
		"target": target, "at": at.Format(time.RFC3339Nano), "previous_sha256": previous,
	})
	if err != nil {
		return Event{}, err
	}
	event := Event{sequence: sequence, typeName: typeName, cycleID: cycleID, orderID: orderID, target: target, at: at, previous: previous, sha256: evidence.DigestBytes(content)}
	l.events = append(l.events, event)
	return event, nil
}

func validID(value string) bool {
	return strings.TrimSpace(value) != "" && strings.TrimSpace(value) == value
}
func validCommand(value string) bool { return validID(value) }
