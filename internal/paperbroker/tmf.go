package paperbroker

import (
	"context"
	"math"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
)

const (
	TMFInitialEquityTWD   = 200_000.0
	TMFContractMultiplier = 10.0
	TMFFeePerContractSide = 40.0
	TMFEstimatedMarginTWD = 31_800.0
)

type TMFSession string

const (
	TMFSessionDay   TMFSession = "day"
	TMFSessionNight TMFSession = "night"
)

type TMFSide string

const (
	TMFBuy  TMFSide = "Buy"
	TMFSell TMFSide = "Sell"
)

type TMFOrderState string

const (
	TMFOrderSubmitted TMFOrderState = "submitted"
	TMFOrderFilled    TMFOrderState = "filled"
	TMFOrderExpired   TMFOrderState = "expired"
)

type TMFSubmitRequest struct {
	CommandID          string
	CycleID            string
	Session            TMFSession
	Side               TMFSide
	Quantity           int
	LimitPrice         float64
	ProtectiveStopTWD  float64
	EstimatedMarginTWD float64
	RiskAuthorization  paperrisk.Decision
	At                 time.Time
}
type TMFMarketSummary struct {
	EvidenceID string
	Session    TMFSession
	ObservedAt time.Time
	Open       float64
	Low        float64
	High       float64
	Close      float64
	Completed  bool
}
type TMFSettleRequest struct {
	OrderID           string
	RequestedQuantity int
	Market            TMFMarketSummary
	At                time.Time
}
type TMFSnapshotRequest struct {
	CycleID string
	Market  TMFMarketSummary
	At      time.Time
}

type TMFReceipt struct {
	orderID   string
	state     TMFOrderState
	fillPrice float64
	replayed  bool
	event     Event
}

func (r TMFReceipt) OrderID() string      { return r.orderID }
func (r TMFReceipt) State() TMFOrderState { return r.state }
func (r TMFReceipt) FillPrice() float64   { return r.fillPrice }
func (r TMFReceipt) Replayed() bool       { return r.replayed }
func (r TMFReceipt) Event() Event         { return r.event }

type TMFAccountSnapshot struct {
	verified          bool
	current           bool
	position          int
	reservedMarginTWD float64
	cumulativeFeesTWD float64
	equityTWD         float64
	highWaterTWD      float64
	drawdownTWD       float64
	event             Event
}

func (s TMFAccountSnapshot) Verified() bool               { return s.verified }
func (s TMFAccountSnapshot) Current() bool                { return s.current }
func (s TMFAccountSnapshot) Position() int                { return s.position }
func (s TMFAccountSnapshot) ReservedMarginTWD() float64   { return s.reservedMarginTWD }
func (s TMFAccountSnapshot) CumulativeFeesTWD() float64   { return s.cumulativeFeesTWD }
func (s TMFAccountSnapshot) EquityTWD() float64           { return s.equityTWD }
func (s TMFAccountSnapshot) AccountHighWaterTWD() float64 { return s.highWaterTWD }
func (s TMFAccountSnapshot) DrawdownTWD() float64         { return s.drawdownTWD }
func (s TMFAccountSnapshot) Event() Event                 { return s.event }

type tmfOrder struct {
	request TMFSubmitRequest
	state   TMFOrderState
	submit  TMFReceipt
	settle  TMFReceipt
}

// SubmitTMF records one approved TMF day-session LMT ROD order and never sends it externally.
func (l *LocalLedger) SubmitTMF(ctx context.Context, request TMFSubmitRequest) (TMFReceipt, error) {
	if err := ctx.Err(); err != nil {
		return TMFReceipt{}, err
	}
	if !validTMFSubmit(request) || !request.RiskAuthorization.Allowed() || !request.RiskAuthorization.Evidence().Present() {
		return TMFReceipt{}, ErrInvalidLifecycleRequest
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	if prior, ok := l.tmfSubmits[request.CommandID]; ok {
		if prior != request {
			return TMFReceipt{}, ErrCommandConflict
		}
		receipt := l.tmfSubmitReceipts[request.CommandID]
		receipt.replayed = true
		return receipt, nil
	}
	if _, err := TMFTradingDate(request.Session, request.At); err != nil {
		return TMFReceipt{}, ErrInvalidLifecycleRequest
	}
	if l.reconciliationRequired || l.tmfPosition != 0 {
		return TMFReceipt{}, ErrReconciliationRequired
	}
	for _, existing := range l.tmfOrders {
		if existing.state == TMFOrderSubmitted {
			return TMFReceipt{}, ErrTMFOpenOrderPending
		}
	}
	orderID := "tmf-" + request.CommandID
	target := signedTMFQuantity(request.Side, request.Quantity)
	event, err := l.appendEvent("tmf_submitted", request.CycleID, orderID, target, request.At)
	if err != nil {
		return TMFReceipt{}, err
	}
	riskEvidence := tmfAuditEvidenceFromRisk(request.RiskAuthorization)
	if _, err := l.appendTMFAudit(tmfAuditMutation{kind: TMFAuditSubmitted, cycleID: request.CycleID, orderID: orderID, session: request.Session, side: request.Side, quantity: request.Quantity, positionAfter: l.tmfPosition, riskEvidence: riskEvidence, observedAt: request.At, eventAt: request.At}); err != nil {
		return TMFReceipt{}, err
	}
	receipt := TMFReceipt{orderID: orderID, state: TMFOrderSubmitted, event: event}
	l.tmfSubmits[request.CommandID], l.tmfSubmitReceipts[request.CommandID] = request, receipt
	l.tmfOrders[orderID] = tmfOrder{request: request, state: TMFOrderSubmitted, submit: receipt}
	l.tmfLastOrderID, l.tmfLastSide, l.tmfLastQuantity, l.tmfLastRiskEvidence = orderID, request.Side, request.Quantity, riskEvidence
	return receipt, nil
}

// SettleTMF applies the fixed touch model and expires an untouched completed ROD order.
func (l *LocalLedger) SettleTMF(ctx context.Context, request TMFSettleRequest) (TMFReceipt, error) {
	if err := ctx.Err(); err != nil {
		return TMFReceipt{}, err
	}
	if !validID(request.OrderID) || request.At.IsZero() || !validTMFMarketAt(request.Market, request.At) {
		return TMFReceipt{}, ErrInvalidLifecycleRequest
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	order, ok := l.tmfOrders[request.OrderID]
	if !ok {
		return TMFReceipt{}, ErrUnknownOrder
	}
	if request.RequestedQuantity != order.request.Quantity {
		return TMFReceipt{}, ErrPartialFillUnsupported
	}
	if order.state != TMFOrderSubmitted {
		receipt := order.settle
		receipt.replayed = true
		return receipt, nil
	}
	touched := (order.request.Side == TMFBuy && request.Market.Low <= order.request.LimitPrice) || (order.request.Side == TMFSell && request.Market.High >= order.request.LimitPrice)
	if !touched && !request.Market.Completed {
		receipt := order.submit
		receipt.replayed = true
		return receipt, nil
	}
	state, price, eventType := TMFOrderExpired, 0.0, "tmf_expired"
	if touched {
		state, price, eventType = TMFOrderFilled, order.request.LimitPrice, "tmf_filled"
	}
	target := signedTMFQuantity(order.request.Side, order.request.Quantity)
	event, err := l.appendEvent(eventType, order.request.CycleID, request.OrderID, target, request.At)
	if err != nil {
		return TMFReceipt{}, err
	}
	positionAfter, feeDelta := l.tmfPosition, 0.0
	kind := TMFAuditExpired
	if state == TMFOrderFilled {
		positionAfter, feeDelta, kind = target, float64(order.request.Quantity)*TMFFeePerContractSide, TMFAuditFilled
	}
	if _, err := l.appendTMFAudit(tmfAuditMutation{kind: kind, cycleID: order.request.CycleID, orderID: request.OrderID, session: request.Market.Session, side: order.request.Side, quantity: order.request.Quantity, positionAfter: positionAfter, fillPriceTWD: price, feeDeltaTWD: feeDelta, marketEvidenceID: request.Market.EvidenceID, riskEvidence: tmfAuditEvidenceFromRisk(order.request.RiskAuthorization), observedAt: request.Market.ObservedAt, eventAt: request.At}); err != nil {
		return TMFReceipt{}, err
	}
	receipt := TMFReceipt{orderID: request.OrderID, state: state, fillPrice: price, event: event}
	order.state, order.settle = state, receipt
	l.tmfOrders[request.OrderID] = order
	if state == TMFOrderFilled {
		l.tmfPosition, l.tmfEntryPrice = target, price
		l.tmfFeesTWD += float64(order.request.Quantity) * TMFFeePerContractSide
	}
	return receipt, nil
}

// SnapshotTMF creates a verified current account projection from the immutable local fill chain.
func (l *LocalLedger) SnapshotTMF(ctx context.Context, request TMFSnapshotRequest) (TMFAccountSnapshot, error) {
	if err := ctx.Err(); err != nil {
		return TMFAccountSnapshot{}, err
	}
	if !validID(request.CycleID) || request.At.IsZero() || !request.Market.Completed || request.Market.Close <= 0 || !validID(request.Market.EvidenceID) || request.Market.ObservedAt.IsZero() || request.At.Before(request.Market.ObservedAt) {
		return TMFAccountSnapshot{}, ErrInvalidLifecycleRequest
	}
	if _, err := TMFTradingDate(request.Market.Session, request.Market.ObservedAt); err != nil {
		return TMFAccountSnapshot{}, ErrInvalidLifecycleRequest
	}
	key := request.CycleID + "\x00tmf\x00" + request.At.Format(time.RFC3339Nano)
	l.mu.Lock()
	defer l.mu.Unlock()
	if prior, ok := l.tmfSnapshots[key]; ok {
		return prior, nil
	}
	if !l.tmfLastRiskEvidence.present() || !validID(l.tmfLastOrderID) || l.tmfLastQuantity != 1 {
		return TMFAccountSnapshot{}, ErrInvalidLifecycleRequest
	}
	unrealized := float64(l.tmfPosition) * (request.Market.Close - l.tmfEntryPrice) * TMFContractMultiplier
	equity := TMFInitialEquityTWD + l.tmfRealizedPNLTWD + unrealized - l.tmfFeesTWD
	if equity > l.tmfHighWaterTWD {
		l.tmfHighWaterTWD = equity
	}
	reserved := math.Abs(float64(l.tmfPosition)) * TMFEstimatedMarginTWD
	drawdown := l.tmfHighWaterTWD - equity
	event, err := l.appendEvent("tmf_snapshotted", request.CycleID, "", l.tmfPosition, request.At)
	if err != nil {
		return TMFAccountSnapshot{}, err
	}
	if _, err := l.appendTMFAudit(tmfAuditMutation{kind: TMFAuditSnapshot, cycleID: request.CycleID, orderID: l.tmfLastOrderID, session: request.Market.Session, side: l.tmfLastSide, quantity: l.tmfLastQuantity, positionAfter: l.tmfPosition, fillPriceTWD: request.Market.Close, marketEvidenceID: request.Market.EvidenceID, riskEvidence: l.tmfLastRiskEvidence, observedAt: request.Market.ObservedAt, eventAt: request.At}); err != nil {
		return TMFAccountSnapshot{}, err
	}
	snapshot := TMFAccountSnapshot{verified: true, current: true, position: l.tmfPosition, reservedMarginTWD: reserved, cumulativeFeesTWD: l.tmfFeesTWD, equityTWD: equity, highWaterTWD: l.tmfHighWaterTWD, drawdownTWD: drawdown, event: event}
	l.tmfSnapshots[key] = snapshot
	return snapshot, nil
}

func validTMFSubmit(r TMFSubmitRequest) bool {
	return validCommand(r.CommandID) && validID(r.CycleID) && (r.Session == TMFSessionDay || r.Session == TMFSessionNight) && (r.Side == TMFBuy || r.Side == TMFSell) && r.Quantity == 1 && r.LimitPrice > 0 && r.ProtectiveStopTWD > 0 && r.EstimatedMarginTWD == TMFEstimatedMarginTWD && !r.At.IsZero()
}
func signedTMFQuantity(side TMFSide, quantity int) int {
	if side == TMFSell {
		return -quantity
	}
	return quantity
}
