package paperbroker

import (
	"context"
	"errors"
	"math"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
)

var ErrStopMonitorRequired = errors.New("paper broker TMF stop monitor receipt required")

type TMFStopRequest struct {
	OrderID string
	Market  TMFMarketSummary
	EventAt time.Time
}
type TMFForceFlatRequest struct {
	CommandID string
	OrderID   string
	Market    TMFMarketSummary
	EventAt   time.Time
}
type TMFStopReceipt struct {
	orderID    string
	evidenceID string
	triggered  bool
	fillPrice  float64
	replayed   bool
	event      Event
}
type TMFForceFlatReceipt struct {
	orderID   string
	flattened bool
	replayed  bool
	event     Event
}

func (r TMFStopReceipt) Triggered() bool      { return r.triggered }
func (r TMFStopReceipt) FillPrice() float64   { return r.fillPrice }
func (r TMFStopReceipt) Replayed() bool       { return r.replayed }
func (r TMFStopReceipt) Event() Event         { return r.event }
func (r TMFForceFlatReceipt) Flattened() bool { return r.flattened }
func (r TMFForceFlatReceipt) Replayed() bool  { return r.replayed }
func (r TMFForceFlatReceipt) Event() Event    { return r.event }

// MonitorTMFStop records the immutable receipt for the exact market evidence.
func (l *LocalLedger) MonitorTMFStop(ctx context.Context, request TMFStopRequest) (TMFStopReceipt, error) {
	if err := ctx.Err(); err != nil {
		return TMFStopReceipt{}, err
	}
	if !validID(request.OrderID) || !validID(request.Market.EvidenceID) || request.EventAt.IsZero() || !validTMFMarketAt(request.Market, request.EventAt) {
		return TMFStopReceipt{}, ErrInvalidLifecycleRequest
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	order, ok := l.tmf.orders[request.OrderID]
	if !ok || order.state != TMFOrderFilled || order.request.Session != request.Market.Session {
		return TMFStopReceipt{}, ErrInvalidLifecycleRequest
	}
	key := request.OrderID + "\x00" + request.Market.EvidenceID
	if prior, ok := l.tmf.stopReceipts[key]; ok {
		prior.replayed = true
		return prior, nil
	}
	touched := (order.request.Side == TMFBuy && request.Market.Low <= order.request.ProtectiveStopTWD) || (order.request.Side == TMFSell && request.Market.High >= order.request.ProtectiveStopTWD)
	receipt := TMFStopReceipt{orderID: request.OrderID, evidenceID: request.Market.EvidenceID}
	if !touched {
		event, err := l.appendEvent("tmf_stop_checked", order.request.CycleID, request.OrderID, l.tmf.position, request.EventAt)
		if err != nil {
			return TMFStopReceipt{}, err
		}
		if _, err := l.appendTMFAudit(tmfAuditMutation{kind: TMFAuditStopChecked, cycleID: order.request.CycleID, orderID: request.OrderID, session: request.Market.Session, side: order.request.Side, quantity: order.request.Quantity, positionAfter: l.tmf.position, marketEvidenceID: request.Market.EvidenceID, riskEvidence: tmfAuditEvidenceFromRisk(order.request.RiskAuthorization), observedAt: request.Market.ObservedAt, eventAt: request.EventAt}); err != nil {
			return TMFStopReceipt{}, err
		}
		receipt.event = event
		l.tmf.stopReceipts[key] = receipt
		return receipt, nil
	}
	if !finitePrice(request.Market.Open) {
		return TMFStopReceipt{}, ErrInvalidLifecycleRequest
	}
	price := math.Min(request.Market.Open, order.request.ProtectiveStopTWD)
	if order.request.Side == TMFSell {
		price = math.Max(request.Market.Open, order.request.ProtectiveStopTWD)
	}
	event, err := l.appendEvent("tmf_protective_stop_filled", order.request.CycleID, request.OrderID, l.tmf.position, request.EventAt)
	if err != nil {
		return TMFStopReceipt{}, err
	}
	realizedDelta := float64(l.tmf.position) * (price - l.tmf.entryPrice) * TMFContractMultiplier
	if _, err := l.appendTMFAudit(tmfAuditMutation{kind: TMFAuditStopFilled, cycleID: order.request.CycleID, orderID: request.OrderID, session: request.Market.Session, side: order.request.Side, quantity: order.request.Quantity, positionAfter: 0, fillPriceTWD: price, feeDeltaTWD: TMFFeePerContractSide, realizedPNLDeltaTWD: realizedDelta, marketEvidenceID: request.Market.EvidenceID, riskEvidence: tmfAuditEvidenceFromRisk(order.request.RiskAuthorization), observedAt: request.Market.ObservedAt, eventAt: request.EventAt}); err != nil {
		return TMFStopReceipt{}, err
	}
	l.closeTMFPosition(price)
	receipt.triggered, receipt.fillPrice, receipt.event = true, price, event
	l.tmf.stopReceipts[key] = receipt
	return receipt, nil
}

// ForceFlatTMF only flattens after a stop monitor has consumed the same evidence.
// A fresh 04:55 night quote is intentionally accepted even when incomplete:
// closing exposure is a risk-reducing safety action, while session, observed-time,
// and exact stop-monitor evidence checks still fail closed.
func (l *LocalLedger) ForceFlatTMF(ctx context.Context, request TMFForceFlatRequest) (TMFForceFlatReceipt, error) {
	if err := ctx.Err(); err != nil {
		return TMFForceFlatReceipt{}, err
	}
	if !validCommand(request.CommandID) || !validID(request.OrderID) || !validID(request.Market.EvidenceID) || request.EventAt.IsZero() || !validTMFMarketAt(request.Market, request.EventAt) {
		return TMFForceFlatReceipt{}, ErrInvalidLifecycleRequest
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	if prior, ok := l.tmf.forceRequests[request.CommandID]; ok {
		if prior != request {
			return TMFForceFlatReceipt{}, ErrCommandConflict
		}
		receipt := l.tmf.forceReceipts[request.CommandID]
		receipt.replayed = true
		return receipt, nil
	}
	order, ok := l.tmf.orders[request.OrderID]
	if !ok || order.request.Session != request.Market.Session {
		return TMFForceFlatReceipt{}, ErrInvalidLifecycleRequest
	}
	if err := validTMFForceTime(request.Market, request.EventAt); err != nil {
		return TMFForceFlatReceipt{}, err
	}
	if _, ok := l.tmf.stopReceipts[request.OrderID+"\x00"+request.Market.EvidenceID]; !ok {
		return TMFForceFlatReceipt{}, ErrStopMonitorRequired
	}
	receipt := TMFForceFlatReceipt{orderID: request.OrderID}
	positionAfter, feeDelta, realizedDelta := l.tmf.position, 0.0, 0.0
	if l.tmf.position != 0 {
		positionAfter, feeDelta = 0, TMFFeePerContractSide
		realizedDelta = float64(l.tmf.position) * (request.Market.Close - l.tmf.entryPrice) * TMFContractMultiplier
		event, err := l.appendEvent("tmf_session_flattened", order.request.CycleID, request.OrderID, l.tmf.position, request.EventAt)
		if err != nil {
			return TMFForceFlatReceipt{}, err
		}
		l.closeTMFPosition(request.Market.Close)
		receipt.flattened, receipt.event = true, event
	}
	if _, err := l.appendTMFAudit(tmfAuditMutation{kind: TMFAuditForceFlat, cycleID: order.request.CycleID, orderID: request.OrderID, session: request.Market.Session, side: order.request.Side, quantity: order.request.Quantity, positionAfter: positionAfter, fillPriceTWD: request.Market.Close, feeDeltaTWD: feeDelta, realizedPNLDeltaTWD: realizedDelta, marketEvidenceID: request.Market.EvidenceID, riskEvidence: tmfAuditEvidenceFromRisk(order.request.RiskAuthorization), observedAt: request.Market.ObservedAt, eventAt: request.EventAt}); err != nil {
		return TMFForceFlatReceipt{}, err
	}
	l.tmf.forceRequests[request.CommandID], l.tmf.forceReceipts[request.CommandID] = request, receipt
	return receipt, nil
}

func (l *LocalLedger) closeTMFPosition(price float64) {
	l.tmf.realizedPNLTWD += float64(l.tmf.position) * (price - l.tmf.entryPrice) * TMFContractMultiplier
	l.tmf.position = 0
	l.tmf.entryPrice = 0
	l.tmf.feesTWD += TMFFeePerContractSide
}
func validTMFForceTime(m TMFMarketSummary, at time.Time) error {
	if m.ObservedAt.IsZero() || at.Before(m.ObservedAt) {
		return ErrInvalidLifecycleRequest
	}
	local := m.ObservedAt.In(taipeiLocation)
	minutes := local.Hour()*60 + local.Minute()
	if m.Session == TMFSessionDay && m.Completed && minutes == 13*60+45 {
		return nil
	}
	if m.Session == TMFSessionNight && minutes >= 4*60+45 && minutes <= 5*60 {
		return nil
	}
	return ErrInvalidLifecycleRequest
}

type TMFTaskSnapshot struct {
	TaskID            string
	Session           TMFSession
	TradingDate       string
	Verified          bool
	AsOf              time.Time
	InitialEquityTWD  float64
	EquityTWD         float64
	RealizedPNLTWD    float64
	UnrealizedPNLTWD  float64
	Contracts         int
	ReservedMarginTWD float64
	FeesTWD           float64
}
type TMFAggregateRequest struct {
	ExpectedTaskIDs   []string
	Snapshots         []TMFTaskSnapshot
	PriorHighWaterTWD float64
	EvaluatedAt       time.Time
}
type TMFAggregate struct {
	equityTWD         float64
	realizedPNLTWD    float64
	unrealizedPNLTWD  float64
	contracts         int
	reservedMarginTWD float64
	feesTWD           float64
	highWaterTWD      float64
	drawdownTWD       float64
}

func (a TMFAggregate) EquityTWD() float64           { return a.equityTWD }
func (a TMFAggregate) RealizedPNLTWD() float64      { return a.realizedPNLTWD }
func (a TMFAggregate) UnrealizedPNLTWD() float64    { return a.unrealizedPNLTWD }
func (a TMFAggregate) Contracts() int               { return a.contracts }
func (a TMFAggregate) ReservedMarginTWD() float64   { return a.reservedMarginTWD }
func (a TMFAggregate) FeesTWD() float64             { return a.feesTWD }
func (a TMFAggregate) AccountHighWaterTWD() float64 { return a.highWaterTWD }
func (a TMFAggregate) DrawdownTWD() float64         { return a.drawdownTWD }
func AggregateTMFAccount(request TMFAggregateRequest) (TMFAggregate, error) {
	if len(request.ExpectedTaskIDs) != len(request.Snapshots) || len(request.Snapshots) < 2 || request.EvaluatedAt.IsZero() || !finite(request.PriorHighWaterTWD) || request.PriorHighWaterTWD < TMFInitialEquityTWD {
		return TMFAggregate{}, ErrInvalidLifecycleRequest
	}
	seen := map[string]bool{}
	expected := map[string]bool{}
	aggregate := TMFAggregate{}
	initial := 0.0
	tradingDate := ""
	for _, task := range request.ExpectedTaskIDs {
		if !validID(task) || expected[task] {
			return TMFAggregate{}, ErrInvalidLifecycleRequest
		}
		expected[task] = true
	}
	for _, snapshot := range request.Snapshots {
		if !expected[snapshot.TaskID] || seen[snapshot.TaskID] || !snapshot.Verified || snapshot.AsOf.IsZero() || snapshot.AsOf.After(request.EvaluatedAt) || request.EvaluatedAt.Sub(snapshot.AsOf) > TMFMaxSnapshotAge || snapshot.TradingDate == "" || (snapshot.Session != TMFSessionDay && snapshot.Session != TMFSessionNight) || snapshot.Contracts < 0 || !finitePrice(snapshot.InitialEquityTWD) || !finite(snapshot.EquityTWD) || !finite(snapshot.RealizedPNLTWD) || !finite(snapshot.UnrealizedPNLTWD) || !finiteNonNegativeFloat(snapshot.ReservedMarginTWD) || !finiteNonNegativeFloat(snapshot.FeesTWD) {
			return TMFAggregate{}, ErrInvalidLifecycleRequest
		}
		if snapshot.Session == TMFSessionDay && snapshot.Contracts != 0 {
			return TMFAggregate{}, ErrZeroExposureRequired
		}
		if tradingDate == "" {
			tradingDate = snapshot.TradingDate
		} else if tradingDate != snapshot.TradingDate {
			return TMFAggregate{}, ErrInvalidLifecycleRequest
		}
		if initial == 0 {
			initial = snapshot.InitialEquityTWD
		} else if initial != snapshot.InitialEquityTWD {
			return TMFAggregate{}, ErrInvalidLifecycleRequest
		}
		seen[snapshot.TaskID] = true
		aggregate.equityTWD += snapshot.EquityTWD - snapshot.InitialEquityTWD
		aggregate.realizedPNLTWD += snapshot.RealizedPNLTWD
		aggregate.unrealizedPNLTWD += snapshot.UnrealizedPNLTWD
		aggregate.contracts += snapshot.Contracts
		aggregate.reservedMarginTWD += snapshot.ReservedMarginTWD
		aggregate.feesTWD += snapshot.FeesTWD
	}
	if len(seen) != len(expected) {
		return TMFAggregate{}, ErrInvalidLifecycleRequest
	}
	aggregate.equityTWD += initial
	if aggregate.contracts > paperrisk.TMFMaxContracts || aggregate.reservedMarginTWD > aggregate.equityTWD*paperrisk.TMFMaxMarginUtilization {
		return TMFAggregate{}, ErrInvalidLifecycleRequest
	}
	aggregate.highWaterTWD = math.Max(request.PriorHighWaterTWD, aggregate.equityTWD)
	aggregate.drawdownTWD = aggregate.highWaterTWD - aggregate.equityTWD
	return aggregate, nil
}
func finite(value float64) bool                 { return !math.IsNaN(value) && !math.IsInf(value, 0) }
func finiteNonNegativeFloat(value float64) bool { return finite(value) && value >= 0 }
