package paperbroker

import (
	"math"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/evidence"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
)

// TMFAuditKind identifies an immutable TMF lifecycle transition.
type TMFAuditKind string

const (
	TMFAuditSubmitted   TMFAuditKind = "submitted"
	TMFAuditFilled      TMFAuditKind = "filled"
	TMFAuditExpired     TMFAuditKind = "expired"
	TMFAuditStopChecked TMFAuditKind = "stop_checked"
	TMFAuditStopFilled  TMFAuditKind = "stop_filled"
	TMFAuditForceFlat   TMFAuditKind = "force_flat"
	TMFAuditSnapshot    TMFAuditKind = "snapshot"
)

// TMFAuditEvent is a value-only, hash-linked TMF lifecycle record. Its fields
// are private so callers can observe but cannot modify ledger-owned evidence.
type TMFAuditEvent struct {
	sequence            uint64
	kind                TMFAuditKind
	cycleID             string
	orderID             string
	session             TMFSession
	tradingDate         string
	side                TMFSide
	quantity            int
	positionAfter       int
	fillPriceTWD        float64
	feeDeltaTWD         float64
	realizedPNLDeltaTWD float64
	marketEvidenceID    string
	riskEvidenceKind    string
	riskEvidencePath    string
	riskEvidenceSHA256  string
	observedAt          time.Time
	eventAt             time.Time
	previousSHA256      string
	currentSHA256       string
}

// TMFAuditRecord is the serializable, hash-verifiable representation of an audit event.
type TMFAuditRecord struct {
	Sequence            uint64
	Kind                TMFAuditKind
	CycleID             string
	OrderID             string
	Session             TMFSession
	TradingDate         string
	Side                TMFSide
	Quantity            int
	PositionAfter       int
	FillPriceTWD        float64
	FeeDeltaTWD         float64
	RealizedPNLDeltaTWD float64
	MarketEvidenceID    string
	RiskEvidenceKind    string
	RiskEvidencePath    string
	RiskEvidenceSHA256  string
	ObservedAt          string
	EventAt             string
	PreviousSHA256      string
	CurrentSHA256       string
}

func (e TMFAuditEvent) Record() TMFAuditRecord {
	return TMFAuditRecord{
		Sequence:            e.sequence,
		Kind:                e.kind,
		CycleID:             e.cycleID,
		OrderID:             e.orderID,
		Session:             e.session,
		TradingDate:         e.tradingDate,
		Side:                e.side,
		Quantity:            e.quantity,
		PositionAfter:       e.positionAfter,
		FillPriceTWD:        e.fillPriceTWD,
		FeeDeltaTWD:         e.feeDeltaTWD,
		RealizedPNLDeltaTWD: e.realizedPNLDeltaTWD,
		MarketEvidenceID:    e.marketEvidenceID,
		RiskEvidenceKind:    e.riskEvidenceKind,
		RiskEvidencePath:    e.riskEvidencePath,
		RiskEvidenceSHA256:  e.riskEvidenceSHA256,
		ObservedAt:          e.observedAt.Format(time.RFC3339Nano),
		EventAt:             e.eventAt.Format(time.RFC3339Nano),
		PreviousSHA256:      e.previousSHA256,
		CurrentSHA256:       e.currentSHA256,
	}
}
func ParseTMFAuditRecord(r TMFAuditRecord) (TMFAuditEvent, error) {
	observed, err := time.Parse(time.RFC3339Nano, r.ObservedAt)
	if err != nil {
		return TMFAuditEvent{}, ErrInvalidLifecycleRequest
	}
	at, err := time.Parse(time.RFC3339Nano, r.EventAt)
	if err != nil {
		return TMFAuditEvent{}, ErrInvalidLifecycleRequest
	}
	e := TMFAuditEvent{sequence: r.Sequence, kind: r.Kind, cycleID: r.CycleID, orderID: r.OrderID, session: r.Session, tradingDate: r.TradingDate, side: r.Side, quantity: r.Quantity, positionAfter: r.PositionAfter, fillPriceTWD: r.FillPriceTWD, feeDeltaTWD: r.FeeDeltaTWD, realizedPNLDeltaTWD: r.RealizedPNLDeltaTWD, marketEvidenceID: r.MarketEvidenceID, riskEvidenceKind: r.RiskEvidenceKind, riskEvidencePath: r.RiskEvidencePath, riskEvidenceSHA256: r.RiskEvidenceSHA256, observedAt: observed, eventAt: at, previousSHA256: r.PreviousSHA256, currentSHA256: r.CurrentSHA256}
	if err = validateTMFAuditEvent(e, r.Sequence, r.PreviousSHA256); err != nil {
		return TMFAuditEvent{}, err
	}
	d, err := tmfAuditDigest(e)
	if err != nil || d != e.currentSHA256 {
		return TMFAuditEvent{}, ErrInvalidLifecycleRequest
	}
	return e, nil
}
func ValidateTMFAuditChain(events []TMFAuditEvent) error {
	previous := ""
	cycleID := ""
	var previousEventAt time.Time
	for i, e := range events {
		if err := validateTMFAuditEvent(e, uint64(i+1), previous); err != nil {
			return err
		}
		if i == 0 {
			cycleID = e.cycleID
		} else if e.cycleID != cycleID || e.eventAt.Before(previousEventAt) {
			return ErrInvalidLifecycleRequest
		}
		d, err := tmfAuditDigest(e)
		if err != nil || d != e.currentSHA256 {
			return ErrInvalidLifecycleRequest
		}
		previous = e.currentSHA256
		previousEventAt = e.eventAt
	}
	return nil
}

func (e TMFAuditEvent) Sequence() uint64             { return e.sequence }
func (e TMFAuditEvent) Kind() TMFAuditKind           { return e.kind }
func (e TMFAuditEvent) CycleID() string              { return e.cycleID }
func (e TMFAuditEvent) OrderID() string              { return e.orderID }
func (e TMFAuditEvent) Session() TMFSession          { return e.session }
func (e TMFAuditEvent) TradingDate() string          { return e.tradingDate }
func (e TMFAuditEvent) Side() TMFSide                { return e.side }
func (e TMFAuditEvent) Quantity() int                { return e.quantity }
func (e TMFAuditEvent) PositionAfter() int           { return e.positionAfter }
func (e TMFAuditEvent) FillPriceTWD() float64        { return e.fillPriceTWD }
func (e TMFAuditEvent) FeeDeltaTWD() float64         { return e.feeDeltaTWD }
func (e TMFAuditEvent) RealizedPNLDeltaTWD() float64 { return e.realizedPNLDeltaTWD }
func (e TMFAuditEvent) MarketEvidenceID() string     { return e.marketEvidenceID }
func (e TMFAuditEvent) RiskEvidenceKind() string     { return e.riskEvidenceKind }
func (e TMFAuditEvent) RiskEvidencePath() string     { return e.riskEvidencePath }
func (e TMFAuditEvent) RiskEvidenceSHA256() string   { return e.riskEvidenceSHA256 }
func (e TMFAuditEvent) ObservedAt() time.Time        { return e.observedAt }
func (e TMFAuditEvent) EventAt() time.Time           { return e.eventAt }
func (e TMFAuditEvent) PreviousSHA256() string       { return e.previousSHA256 }
func (e TMFAuditEvent) CurrentSHA256() string        { return e.currentSHA256 }

type tmfAuditEvidence struct {
	kind   string
	path   string
	sha256 string
}

func tmfAuditEvidenceFromRisk(decision paperrisk.Decision) tmfAuditEvidence {
	evidence := decision.Evidence()
	return tmfAuditEvidence{kind: evidence.Kind(), path: evidence.Path(), sha256: evidence.SHA256()}
}

func (e tmfAuditEvidence) present() bool {
	return validID(e.kind) && validID(e.path) && validSHA256(e.sha256)
}

type tmfAuditMutation struct {
	kind                TMFAuditKind
	cycleID             string
	orderID             string
	session             TMFSession
	side                TMFSide
	quantity            int
	positionAfter       int
	fillPriceTWD        float64
	feeDeltaTWD         float64
	realizedPNLDeltaTWD float64
	marketEvidenceID    string
	riskEvidence        tmfAuditEvidence
	observedAt          time.Time
	eventAt             time.Time
}

func (l *LocalLedger) appendTMFAudit(m tmfAuditMutation) (TMFAuditEvent, error) {
	if !validTMFAuditMutation(m) {
		return TMFAuditEvent{}, ErrInvalidLifecycleRequest
	}
	tradingDate, err := TMFTradingDate(m.session, m.observedAt)
	if err != nil {
		return TMFAuditEvent{}, ErrInvalidLifecycleRequest
	}
	previous := ""
	if count := len(l.tmf.auditEvents); count > 0 {
		previous = l.tmf.auditEvents[count-1].currentSHA256
	}
	event := TMFAuditEvent{
		sequence:            uint64(len(l.tmf.auditEvents) + 1),
		kind:                m.kind,
		cycleID:             m.cycleID,
		orderID:             m.orderID,
		session:             m.session,
		tradingDate:         tradingDate.Format("2006-01-02"),
		side:                m.side,
		quantity:            m.quantity,
		positionAfter:       m.positionAfter,
		fillPriceTWD:        m.fillPriceTWD,
		feeDeltaTWD:         m.feeDeltaTWD,
		realizedPNLDeltaTWD: m.realizedPNLDeltaTWD,
		marketEvidenceID:    m.marketEvidenceID,
		riskEvidenceKind:    m.riskEvidence.kind,
		riskEvidencePath:    m.riskEvidence.path,
		riskEvidenceSHA256:  m.riskEvidence.sha256,
		observedAt:          m.observedAt,
		eventAt:             m.eventAt,
		previousSHA256:      previous,
	}
	digest, err := tmfAuditDigest(event)
	if err != nil {
		return TMFAuditEvent{}, err
	}
	event.currentSHA256 = digest
	l.tmf.auditEvents = append(l.tmf.auditEvents, event)
	return event, nil
}

func validTMFAuditMutation(m tmfAuditMutation) bool {
	if !validID(m.cycleID) || !validID(m.orderID) || (m.session != TMFSessionDay && m.session != TMFSessionNight) || (m.side != TMFBuy && m.side != TMFSell) || m.quantity != 1 || !m.riskEvidence.present() || m.observedAt.IsZero() || m.eventAt.IsZero() || m.eventAt.Before(m.observedAt) || !finite(m.fillPriceTWD) || !finite(m.feeDeltaTWD) || !finite(m.realizedPNLDeltaTWD) {
		return false
	}
	if m.kind == TMFAuditSubmitted {
		return m.marketEvidenceID == ""
	}
	return validID(m.marketEvidenceID)
}

func tmfAuditDigest(event TMFAuditEvent) (string, error) {
	content, err := evidence.CanonicalJSON(map[string]any{
		"sequence":               event.sequence,
		"kind":                   event.kind,
		"cycle_id":               event.cycleID,
		"order_id":               event.orderID,
		"session":                event.session,
		"trading_date":           event.tradingDate,
		"side":                   event.side,
		"quantity":               event.quantity,
		"position_after":         event.positionAfter,
		"fill_price_twd":         event.fillPriceTWD,
		"fee_delta_twd":          event.feeDeltaTWD,
		"realized_pnl_delta_twd": event.realizedPNLDeltaTWD,
		"market_evidence_id":     event.marketEvidenceID,
		"risk_evidence_kind":     event.riskEvidenceKind,
		"risk_evidence_path":     event.riskEvidencePath,
		"risk_evidence_sha256":   event.riskEvidenceSHA256,
		"observed_at":            event.observedAt.Format(time.RFC3339Nano),
		"event_at":               event.eventAt.Format(time.RFC3339Nano),
		"previous_sha256":        event.previousSHA256,
	})
	if err != nil {
		return "", err
	}
	return evidence.DigestBytes(content), nil
}

// TMFAuditEvents returns a defensive value copy of the TMF-only audit chain.
func (l *LocalLedger) TMFAuditEvents() []TMFAuditEvent {
	l.mu.Lock()
	defer l.mu.Unlock()
	return append([]TMFAuditEvent(nil), l.tmf.auditEvents...)
}

// TMFAuditProjection is the deterministic account reconstruction produced by
// a verified TMF audit chain; it cannot authorize a trade.
type TMFAuditProjection struct {
	position          int
	cumulativeFeesTWD float64
	realizedPNLTWD    float64
	equityTWD         float64
	highWaterTWD      float64
	drawdownTWD       float64
}

func (p TMFAuditProjection) Position() int                { return p.position }
func (p TMFAuditProjection) CumulativeFeesTWD() float64   { return p.cumulativeFeesTWD }
func (p TMFAuditProjection) RealizedPNLTWD() float64      { return p.realizedPNLTWD }
func (p TMFAuditProjection) EquityTWD() float64           { return p.equityTWD }
func (p TMFAuditProjection) AccountHighWaterTWD() float64 { return p.highWaterTWD }
func (p TMFAuditProjection) DrawdownTWD() float64         { return p.drawdownTWD }

// ProjectTMFAuditEvents first verifies every chain link, then reconstructs TMF
// account state from the fixed multiplier and fee rules. markPriceTWD is used
// only when the chain has no later snapshot mark.
func ProjectTMFAuditEvents(events []TMFAuditEvent, markPriceTWD, initialEquityTWD float64) (TMFAuditProjection, error) {
	if len(events) == 0 || !finitePrice(markPriceTWD) || !finitePrice(initialEquityTWD) {
		return TMFAuditProjection{}, ErrInvalidLifecycleRequest
	}
	position := 0
	entryPrice := 0.0
	fees := 0.0
	realized := 0.0
	highWater := initialEquityTWD
	mark := markPriceTWD
	previous := ""
	for index, event := range events {
		if err := validateTMFAuditEvent(event, uint64(index+1), previous); err != nil {
			return TMFAuditProjection{}, err
		}
		digest, err := tmfAuditDigest(event)
		if err != nil || digest != event.currentSHA256 {
			return TMFAuditProjection{}, ErrInvalidLifecycleRequest
		}
		if err := projectTMFAuditEvent(event, &position, &entryPrice, &fees, &realized, &mark); err != nil {
			return TMFAuditProjection{}, err
		}
		if event.kind == TMFAuditSnapshot {
			equity := initialEquityTWD + realized + float64(position)*(mark-entryPrice)*TMFContractMultiplier - fees
			if equity > highWater {
				highWater = equity
			}
		}
		previous = event.currentSHA256
	}
	equity := initialEquityTWD + realized + float64(position)*(mark-entryPrice)*TMFContractMultiplier - fees
	if highWater < equity {
		highWater = equity
	}
	return TMFAuditProjection{position: position, cumulativeFeesTWD: fees, realizedPNLTWD: realized, equityTWD: equity, highWaterTWD: highWater, drawdownTWD: highWater - equity}, nil
}

func validateTMFAuditEvent(event TMFAuditEvent, sequence uint64, previous string) error {
	if event.sequence != sequence || event.previousSHA256 != previous || !validID(event.cycleID) || !validID(event.orderID) || (event.session != TMFSessionDay && event.session != TMFSessionNight) || (event.side != TMFBuy && event.side != TMFSell) || event.quantity != 1 || !validID(event.riskEvidenceKind) || !validID(event.riskEvidencePath) || !validSHA256(event.riskEvidenceSHA256) || event.observedAt.IsZero() || event.eventAt.IsZero() || event.eventAt.Before(event.observedAt) || !finite(event.fillPriceTWD) || !finite(event.feeDeltaTWD) || !finite(event.realizedPNLDeltaTWD) {
		return ErrInvalidLifecycleRequest
	}
	tradingDate, err := TMFTradingDate(event.session, event.observedAt)
	if err != nil || event.tradingDate != tradingDate.Format("2006-01-02") {
		return ErrInvalidLifecycleRequest
	}
	if event.kind == TMFAuditSubmitted {
		if event.marketEvidenceID != "" {
			return ErrInvalidLifecycleRequest
		}
		return nil
	}
	if !validID(event.marketEvidenceID) {
		return ErrInvalidLifecycleRequest
	}
	return nil
}

func projectTMFAuditEvent(event TMFAuditEvent, position *int, entryPrice, fees, realized, mark *float64) error {
	if event.positionAfter < -1 || event.positionAfter > 1 {
		return ErrInvalidLifecycleRequest
	}
	signedQuantity := signedTMFQuantity(event.side, event.quantity)
	switch event.kind {
	case TMFAuditSubmitted, TMFAuditExpired, TMFAuditStopChecked:
		if event.positionAfter != *position || event.feeDeltaTWD != 0 || event.realizedPNLDeltaTWD != 0 || event.fillPriceTWD != 0 {
			return ErrInvalidLifecycleRequest
		}
	case TMFAuditFilled:
		if *position != 0 || event.positionAfter != signedQuantity || !finitePrice(event.fillPriceTWD) || event.feeDeltaTWD != TMFFeePerContractSide || event.realizedPNLDeltaTWD != 0 {
			return ErrInvalidLifecycleRequest
		}
		*position, *entryPrice, *fees, *mark = signedQuantity, event.fillPriceTWD, *fees+event.feeDeltaTWD, event.fillPriceTWD
	case TMFAuditStopFilled, TMFAuditForceFlat:
		if event.positionAfter != 0 || !finitePrice(event.fillPriceTWD) {
			return ErrInvalidLifecycleRequest
		}
		if *position == 0 {
			if event.feeDeltaTWD != 0 || event.realizedPNLDeltaTWD != 0 {
				return ErrInvalidLifecycleRequest
			}
		} else {
			expected := float64(*position) * (event.fillPriceTWD - *entryPrice) * TMFContractMultiplier
			if event.feeDeltaTWD != TMFFeePerContractSide || !sameTMFMoney(event.realizedPNLDeltaTWD, expected) {
				return ErrInvalidLifecycleRequest
			}
			*fees += event.feeDeltaTWD
			*realized += event.realizedPNLDeltaTWD
			*position, *entryPrice = 0, 0
		}
		*mark = event.fillPriceTWD
	case TMFAuditSnapshot:
		if event.positionAfter != *position || event.feeDeltaTWD != 0 || event.realizedPNLDeltaTWD != 0 || !finitePrice(event.fillPriceTWD) {
			return ErrInvalidLifecycleRequest
		}
		*mark = event.fillPriceTWD
	default:
		return ErrInvalidLifecycleRequest
	}
	return nil
}

func validSHA256(value string) bool {
	if len(value) != 64 {
		return false
	}
	for _, character := range value {
		if !(character >= '0' && character <= '9' || character >= 'a' && character <= 'f') {
			return false
		}
	}
	return true
}

func sameTMFMoney(actual, expected float64) bool {
	return math.Abs(actual-expected) <= 0.000001
}
