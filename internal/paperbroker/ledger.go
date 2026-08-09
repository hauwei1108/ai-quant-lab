// Package paperbroker 提供不連接正式券商的本地、可重播 Paper Broker lifecycle seam。
package paperbroker

import (
	"context"
	"errors"
	"fmt"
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
)

type orderState uint8

var ErrPartialFillUnsupported = errors.New("paper broker TMF partial fill unsupported")
var ErrTMFOpenOrderPending = errors.New("paper broker TMF open order pending")

const (
	stateSubmitted orderState = iota + 1
	stateSettled
	stateClosed
)

// Event 是以 CanonicalJSON SHA-256 串接的不可變本地 Paper 事件。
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

type SubmitRequest struct {
	CommandID string
	CycleID   string
	Target    int
	At        time.Time
}

type SettleRequest struct {
	OrderID string
	At      time.Time
}

type StopRequest struct {
	CommandID  string
	CycleID    string
	At         time.Time
	Triggered  bool
	ReasonCode string
}

type CloseRequest struct {
	CommandID  string
	CycleID    string
	At         time.Time
	ReasonCode string
}

type SnapshotRequest struct {
	CycleID string
	At      time.Time
}

type ReconcileRequest struct {
	CycleID          string
	ExpectedPosition int
	At               time.Time
}

type Receipt struct {
	orderID  string
	target   int
	replayed bool
	event    Event
}

func (r Receipt) OrderID() string { return r.orderID }
func (r Receipt) Target() int     { return r.target }
func (r Receipt) Replayed() bool  { return r.replayed }
func (r Receipt) Event() Event    { return r.event }

type Reconciliation struct {
	actualPosition int
	replayed       bool
	event          Event
}

func (r Reconciliation) ActualPosition() int { return r.actualPosition }
func (r Reconciliation) Replayed() bool      { return r.replayed }
func (r Reconciliation) Event() Event        { return r.event }

type Snapshot struct {
	position int
	replayed bool
	event    Event
}

func (s Snapshot) Position() int  { return s.position }
func (s Snapshot) Replayed() bool { return s.replayed }
func (s Snapshot) Event() Event   { return s.event }

type order struct {
	cycleID string
	target  int
	state   orderState
	settle  Receipt
}

// tmfLedgerState keeps the TMF-specific lifecycle isolated from the generic
// Phase 3a1 ledger. Generic state remains intentionally unchanged.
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

// LocalLedger 是唯一 Phase 3a1 paper broker adapter：只保存記憶體中的本地 Paper 狀態，
// 不含網路、憑證、正式券商 endpoint 或 Live 權限。
type LocalLedger struct {
	mu                     sync.Mutex
	position               int
	reconciliationRequired bool
	orders                 map[string]order
	submits                map[string]SubmitRequest
	submitReceipts         map[string]Receipt
	stopRequests           map[string]StopRequest
	closes                 map[string]Receipt
	closeRequests          map[string]CloseRequest
	stops                  map[string]Receipt
	reconciliations        map[string]Reconciliation
	snapshots              map[string]Snapshot
	tmf                    tmfLedgerState
	events                 []Event
}

func NewLocalLedger() *LocalLedger {
	return &LocalLedger{
		orders:          make(map[string]order),
		submits:         make(map[string]SubmitRequest),
		submitReceipts:  make(map[string]Receipt),
		stopRequests:    make(map[string]StopRequest),
		closes:          make(map[string]Receipt),
		closeRequests:   make(map[string]CloseRequest),
		stops:           make(map[string]Receipt),
		reconciliations: make(map[string]Reconciliation),
		snapshots:       make(map[string]Snapshot),
		tmf: tmfLedgerState{
			orders: make(map[string]tmfOrder), submits: make(map[string]TMFSubmitRequest), submitReceipts: make(map[string]TMFReceipt), snapshots: make(map[string]TMFAccountSnapshot),
			stopReceipts: make(map[string]TMFStopReceipt), forceRequests: make(map[string]TMFForceFlatRequest), forceReceipts: make(map[string]TMFForceFlatReceipt), highWaterTWD: TMFInitialEquityTWD,
		},
	}
}

// MayConnectFormalBroker 固定為 false；此 adapter 沒有正式 Broker 出口。
func (*LocalLedger) MayConnectFormalBroker() bool { return false }

func (l *LocalLedger) Submit(ctx context.Context, request SubmitRequest) (Receipt, error) {
	if err := ctx.Err(); err != nil {
		return Receipt{}, err
	}
	if !validCommand(request.CommandID) || !validID(request.CycleID) || request.Target == 0 || request.At.IsZero() {
		return Receipt{}, ErrInvalidLifecycleRequest
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	if prior, found := l.submits[request.CommandID]; found {
		if prior != request {
			return Receipt{}, ErrCommandConflict
		}
		receipt := l.submitReceipts[request.CommandID]
		receipt.replayed = true
		return receipt, nil
	}
	if l.reconciliationRequired {
		return Receipt{}, ErrReconciliationRequired
	}
	orderID := "paper-" + request.CommandID
	event, err := l.appendEvent("submitted", request.CycleID, orderID, request.Target, request.At)
	if err != nil {
		return Receipt{}, err
	}
	receipt := Receipt{orderID: orderID, target: request.Target, event: event}
	l.submits[request.CommandID], l.submitReceipts[request.CommandID] = request, receipt
	l.orders[orderID] = order{cycleID: request.CycleID, target: request.Target, state: stateSubmitted}
	return receipt, nil
}

func (l *LocalLedger) Settle(ctx context.Context, request SettleRequest) (Receipt, error) {
	if err := ctx.Err(); err != nil {
		return Receipt{}, err
	}
	if !validID(request.OrderID) || request.At.IsZero() {
		return Receipt{}, ErrInvalidLifecycleRequest
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	current, found := l.orders[request.OrderID]
	if !found {
		return Receipt{}, ErrUnknownOrder
	}
	if current.state == stateSettled {
		receipt := current.settle
		receipt.replayed = true
		return receipt, nil
	}
	if current.state != stateSubmitted {
		return Receipt{}, ErrInvalidLifecycleRequest
	}
	event, err := l.appendEvent("settled", current.cycleID, request.OrderID, current.target, request.At)
	if err != nil {
		return Receipt{}, err
	}
	receipt := Receipt{orderID: request.OrderID, target: current.target, event: event}
	current.state, current.settle, l.position = stateSettled, receipt, current.target
	l.orders[request.OrderID] = current
	return receipt, nil
}

func (l *LocalLedger) MonitorStop(ctx context.Context, request StopRequest) (Receipt, error) {
	if err := ctx.Err(); err != nil {
		return Receipt{}, err
	}
	if !validCommand(request.CommandID) || !validID(request.CycleID) || request.At.IsZero() || !validID(request.ReasonCode) {
		return Receipt{}, ErrInvalidLifecycleRequest
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	if prior, found := l.stopRequests[request.CommandID]; found {
		if prior != request {
			return Receipt{}, ErrCommandConflict
		}
		receipt := l.stops[request.CommandID]
		receipt.replayed = true
		return receipt, nil
	}
	target := l.position
	if request.Triggered {
		l.position = 0
	}
	eventType := "stop_checked"
	if request.Triggered {
		eventType = "stop_triggered"
	}
	event, err := l.appendEvent(eventType, request.CycleID, "", target, request.At)
	if err != nil {
		return Receipt{}, err
	}
	receipt := Receipt{orderID: request.CommandID, target: target, event: event}
	l.stopRequests[request.CommandID], l.stops[request.CommandID] = request, receipt
	return receipt, nil
}

func (l *LocalLedger) Close(ctx context.Context, request CloseRequest) (Receipt, error) {
	if err := ctx.Err(); err != nil {
		return Receipt{}, err
	}
	if !validCommand(request.CommandID) || !validID(request.CycleID) || request.At.IsZero() || !validID(request.ReasonCode) {
		return Receipt{}, ErrInvalidLifecycleRequest
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	if prior, found := l.closeRequests[request.CommandID]; found {
		if prior != request {
			return Receipt{}, ErrCommandConflict
		}
		receipt := l.closes[request.CommandID]
		receipt.replayed = true
		return receipt, nil
	}
	target := l.position
	l.position = 0
	for orderID, current := range l.orders {
		current.state = stateClosed
		l.orders[orderID] = current
	}
	event, err := l.appendEvent("closed", request.CycleID, "", target, request.At)
	if err != nil {
		return Receipt{}, err
	}
	receipt := Receipt{orderID: request.CommandID, target: target, event: event}
	l.closeRequests[request.CommandID], l.closes[request.CommandID] = request, receipt
	return receipt, nil
}

func (l *LocalLedger) Snapshot(ctx context.Context, request SnapshotRequest) (Snapshot, error) {
	if err := ctx.Err(); err != nil {
		return Snapshot{}, err
	}
	if !validID(request.CycleID) || request.At.IsZero() {
		return Snapshot{}, ErrInvalidLifecycleRequest
	}
	key := request.CycleID + "\x00" + request.At.Format(time.RFC3339Nano)
	l.mu.Lock()
	defer l.mu.Unlock()
	if prior, found := l.snapshots[key]; found {
		prior.replayed = true
		return prior, nil
	}
	event, err := l.appendEvent("snapshotted", request.CycleID, "", l.position, request.At)
	if err != nil {
		return Snapshot{}, err
	}
	result := Snapshot{position: l.position, event: event}
	l.snapshots[key] = result
	return result, nil
}

func (l *LocalLedger) Reconcile(ctx context.Context, request ReconcileRequest) (Reconciliation, error) {
	if err := ctx.Err(); err != nil {
		return Reconciliation{}, err
	}
	if !validID(request.CycleID) || request.At.IsZero() {
		return Reconciliation{}, ErrInvalidLifecycleRequest
	}
	key := fmt.Sprintf("%s\x00%d\x00%s", request.CycleID, request.ExpectedPosition, request.At.Format(time.RFC3339Nano))
	l.mu.Lock()
	defer l.mu.Unlock()
	if prior, found := l.reconciliations[key]; found {
		prior.replayed = true
		return prior, nil
	}
	if l.position != request.ExpectedPosition {
		return Reconciliation{}, ErrReconciliationRequired
	}
	event, err := l.appendEvent("reconciled", request.CycleID, "", l.position, request.At)
	if err != nil {
		return Reconciliation{}, err
	}
	result := Reconciliation{actualPosition: l.position, event: event}
	l.reconciliations[key], l.reconciliationRequired = result, false
	return result, nil
}

// MarkUnknownForReconciliation 是保守安全訊號；下一個新 submit 必須先成功 reconcile。
func (l *LocalLedger) MarkUnknownForReconciliation() {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.reconciliationRequired = true
}

// RequireZeroExposureAfter0500 檢查跨午夜 05:00 後的零曝險終態。
func (l *LocalLedger) RequireZeroExposureAfter0500(at time.Time) error {
	if at.IsZero() || at.Hour() < 5 {
		return nil
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.position != 0 {
		return ErrZeroExposureRequired
	}
	return nil
}

// RequireZeroExposureAtDayEnd 檢查日盤終態；若仍有本地 Paper 曝險則 fail closed。
func (l *LocalLedger) RequireZeroExposureAtDayEnd() error {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.position != 0 {
		return ErrZeroExposureRequired
	}
	return nil
}

// Events 回傳防禦性副本，確保呼叫端不能改寫 ledger 的 Event Chain。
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
