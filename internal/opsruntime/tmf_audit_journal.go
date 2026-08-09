package opsruntime

import (
	"context"
	"database/sql"
	"encoding/json"
	"fmt"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
	traderuntime "github.com/hauwei1108/ai-quant-lab/internal/runtime"
)

const tmfAuditEventType = "tmf.audit"

type tmfAuditPayload struct {
	SchemaVersion int                        `json:"tmf_audit_schema_version"`
	Identity      string                     `json:"identity"`
	Record        paperbroker.TMFAuditRecord `json:"record"`
}

// JournalTMFAudit persists exactly one verified source audit event and its outbox envelope.
func (s *Store) JournalTMFAudit(ctx context.Context, input traderuntime.TMFJournalInput) error {
	if ctx.Err() != nil || !validIdentifier(input.CycleID) || input.CycleID != input.Event.CycleID() {
		return fmt.Errorf("TMF journal input 無效")
	}
	tx, err := s.begin(ctx)
	if err != nil {
		return err
	}
	defer rollback(tx)
	var release string
	if err = tx.QueryRowContext(ctx, "SELECT release_id FROM cycles WHERE cycle_id=?", input.CycleID).Scan(&release); err != nil {
		return fmt.Errorf("%w：TMF Cycle 不存在", ErrConflict)
	}
	rows, err := tx.QueryContext(ctx, "SELECT payload_json FROM runtime_events WHERE cycle_id=? AND event_type=? ORDER BY event_sequence", input.CycleID, tmfAuditEventType)
	if err != nil {
		return err
	}
	var chain []paperbroker.TMFAuditEvent
	for rows.Next() {
		var raw string
		if err = rows.Scan(&raw); err != nil {
			rows.Close()
			return err
		}
		var p tmfAuditPayload
		if err = json.Unmarshal([]byte(raw), &p); err != nil {
			rows.Close()
			return fmt.Errorf("%w：TMF payload 無效", ErrConflict)
		}
		e, parseErr := paperbroker.ParseTMFAuditRecord(p.Record)
		if parseErr != nil {
			rows.Close()
			return fmt.Errorf("%w：TMF source audit 無效", ErrConflict)
		}
		chain = append(chain, e)
	}
	if err = rows.Err(); err != nil {
		rows.Close()
		return err
	}
	rows.Close()
	if len(chain) > 0 && paperbroker.ValidateTMFAuditChain(chain) != nil {
		return fmt.Errorf("%w：TMF source audit chain 無效", ErrConflict)
	}
	identity := input.CycleID + "|" + input.Event.CurrentSHA256()
	payload := tmfAuditPayload{SchemaVersion: 1, Identity: identity, Record: input.Event.Record()}
	raw, err := canonicalJSON(payload)
	if err != nil {
		return err
	}
	eventID := "tmf-audit-" + digest(identity)[:32]
	created := stamp(input.Event.EventAt())
	for _, existing := range chain {
		if existing.Sequence() != input.Event.Sequence() {
			continue
		}
		if existing.CurrentSHA256() != input.Event.CurrentSHA256() {
			return fmt.Errorf("%w：TMF source sequence 衝突", ErrConflict)
		}
		if err = s.verifyTMFAuditReplay(ctx, tx, release, input.CycleID, eventID, raw, payload, created); err != nil {
			return err
		}
		return tx.Commit()
	}
	chain = append(chain, input.Event)
	if err = paperbroker.ValidateTMFAuditChain(chain); err != nil {
		return fmt.Errorf("%w：TMF source audit chain 無效", ErrConflict)
	}
	var previous sql.NullString
	if err = tx.QueryRowContext(ctx, "SELECT event_hash FROM runtime_events ORDER BY event_sequence DESC LIMIT 1").Scan(&previous); err != nil && err != sql.ErrNoRows {
		return err
	}
	hash := eventDigest(eventID, tmfAuditEventType, release, input.CycleID, "", raw, previous.String, created)
	result, err := tx.ExecContext(ctx, `INSERT INTO runtime_events(event_id,event_type,release_id,cycle_id,schedule_id,payload_json,previous_event_hash,event_hash,created_at) VALUES(?,?,?,?,?,?,?,?,?)`, eventID, tmfAuditEventType, release, input.CycleID, nil, raw, nullString(previous.String), hash, created)
	if err != nil {
		return err
	}
	seq, err := result.LastInsertId()
	if err != nil {
		return err
	}
	envelope, err := canonicalJSON(map[string]any{"runtime_event_schema_version": 1, "event_sequence": seq, "event_id": eventID, "event_type": tmfAuditEventType, "release_id": release, "cycle_id": input.CycleID, "schedule_id": nil, "payload": payload, "previous_event_hash": nullValue(previous.String), "event_hash": hash, "created_at": created})
	if err != nil {
		return err
	}
	if _, err = tx.ExecContext(ctx, `INSERT INTO artifact_outbox(outbox_id,idempotency_key,event_id,artifact_kind,payload_json,status,created_at) VALUES(?,?,?,?,?,'pending',?)`, "tmf-audit-outbox-"+digest(eventID)[:20], "tmf_audit:"+eventID, eventID, "runtime_event", envelope, created); err != nil {
		return err
	}
	return tx.Commit()
}

func (s *Store) verifyTMFAuditReplay(ctx context.Context, tx *sql.Tx, release, cycleID, eventID, raw string, payload tmfAuditPayload, created string) error {
	var sequence int64
	var eventType, existingRelease, existingCycle, existingPayload, existingCreated, existingHash string
	var scheduleID, existingPrevious sql.NullString
	err := tx.QueryRowContext(ctx, "SELECT event_sequence,event_type,COALESCE(release_id,''),COALESCE(cycle_id,''),schedule_id,payload_json,previous_event_hash,event_hash,created_at FROM runtime_events WHERE event_id=?", eventID).Scan(&sequence, &eventType, &existingRelease, &existingCycle, &scheduleID, &existingPayload, &existingPrevious, &existingHash, &existingCreated)
	if err == sql.ErrNoRows {
		return fmt.Errorf("%w：TMF source event 缺少 Runtime Event", ErrConflict)
	}
	if err != nil {
		return err
	}
	if eventType != tmfAuditEventType || existingRelease != release || existingCycle != cycleID || scheduleID.Valid || existingPayload != raw || existingCreated != created || existingHash != eventDigest(eventID, tmfAuditEventType, release, cycleID, "", raw, existingPrevious.String, existingCreated) {
		return fmt.Errorf("%w：TMF audit identity payload 衝突", ErrConflict)
	}
	var outboxCount int
	if err = tx.QueryRowContext(ctx, "SELECT COUNT(1) FROM artifact_outbox WHERE event_id=?", eventID).Scan(&outboxCount); err != nil {
		return err
	}
	if outboxCount != 1 {
		return fmt.Errorf("%w：TMF audit outbox 數量無效", ErrConflict)
	}
	expectedOutbox, err := canonicalJSON(map[string]any{
		"runtime_event_schema_version": 1,
		"event_sequence":               sequence,
		"event_id":                     eventID,
		"event_type":                   tmfAuditEventType,
		"release_id":                   release,
		"cycle_id":                     cycleID,
		"schedule_id":                  nil,
		"payload":                      payload,
		"previous_event_hash":          nullValue(existingPrevious.String),
		"event_hash":                   existingHash,
		"created_at":                   existingCreated,
	})
	if err != nil {
		return err
	}
	var outboxID, outboxEventID, artifactKind, idempotencyKey, outboxPayload, status, outboxCreated string
	if err = tx.QueryRowContext(ctx, "SELECT outbox_id,event_id,artifact_kind,idempotency_key,payload_json,status,created_at FROM artifact_outbox WHERE event_id=?", eventID).Scan(&outboxID, &outboxEventID, &artifactKind, &idempotencyKey, &outboxPayload, &status, &outboxCreated); err != nil {
		return fmt.Errorf("%w：TMF audit outbox 不完整", ErrConflict)
	}
	if outboxID != "tmf-audit-outbox-"+digest(eventID)[:20] || outboxEventID != eventID || artifactKind != "runtime_event" || idempotencyKey != "tmf_audit:"+eventID || (status != "pending" && status != "exported" && status != "failed") || outboxPayload != expectedOutbox || outboxCreated != existingCreated {
		return fmt.Errorf("%w：TMF audit outbox 衝突", ErrConflict)
	}
	return nil
}

type TMFCoverage string

const (
	TMFCoverageDay           TMFCoverage = "day"
	TMFCoverageNight         TMFCoverage = "night"
	TMFCoverageCrossMidnight TMFCoverage = "cross_midnight"
)

type TMFProjection struct {
	TradingDates              []string
	BrokerSessions            []paperbroker.TMFSession
	RuntimeCoverage           []TMFCoverage
	Position                  int
	FeesTWD                   float64
	RealizedPNLTWD            float64
	EquityTWD                 float64
	HighWaterTWD              float64
	DrawdownTWD               float64
	DayTerminalZero           bool
	NightCovered              bool
	CrossMidnightTerminalZero bool
}

func (s *Store) TMFProjection(ctx context.Context, cycleID string) (TMFProjection, error) {
	if !validIdentifier(cycleID) {
		return TMFProjection{}, fmt.Errorf("TMF projection input 無效")
	}
	chain, err := s.verifyEventChain(ctx)
	if err != nil || !chain.Valid {
		return TMFProjection{}, fmt.Errorf("%w：Runtime Event chain 無效", ErrConflict)
	}
	rows, err := s.db.QueryContext(ctx, "SELECT payload_json FROM runtime_events WHERE cycle_id=? AND event_type=? ORDER BY event_sequence", cycleID, tmfAuditEventType)
	if err != nil {
		return TMFProjection{}, err
	}
	defer rows.Close()
	var events []paperbroker.TMFAuditEvent
	var night, snapshotMarked bool
	var lastDay, lastNightLifecycle *paperbroker.TMFAuditEvent
	var tradingDates []string
	var brokerSessions []paperbroker.TMFSession
	var runtimeCoverage []TMFCoverage
	seenDate := map[string]bool{}
	seenSession := map[paperbroker.TMFSession]bool{}
	seenCoverage := map[TMFCoverage]bool{}
	mark := 0.0
	for rows.Next() {
		var raw string
		if err = rows.Scan(&raw); err != nil {
			return TMFProjection{}, err
		}
		var p tmfAuditPayload
		if err = json.Unmarshal([]byte(raw), &p); err != nil {
			return TMFProjection{}, ErrConflict
		}
		e, err := paperbroker.ParseTMFAuditRecord(p.Record)
		if err != nil {
			return TMFProjection{}, ErrConflict
		}
		events = append(events, e)
		coverageValue := tmfCoverage(e)
		if !seenDate[e.TradingDate()] {
			seenDate[e.TradingDate()] = true
			tradingDates = append(tradingDates, e.TradingDate())
		}
		if !seenSession[e.Session()] {
			seenSession[e.Session()] = true
			brokerSessions = append(brokerSessions, e.Session())
		}
		if !seenCoverage[coverageValue] {
			seenCoverage[coverageValue] = true
			runtimeCoverage = append(runtimeCoverage, coverageValue)
		}
		if coverageValue == TMFCoverageNight {
			night = true
		}
		if coverageValue == TMFCoverageDay {
			last := e
			lastDay = &last
		}
		if coverageValue == TMFCoverageNight || coverageValue == TMFCoverageCrossMidnight {
			last := e
			lastNightLifecycle = &last
		}
		if e.Kind() == paperbroker.TMFAuditSnapshot && e.FillPriceTWD() > 0 {
			mark, snapshotMarked = e.FillPriceTWD(), true
		}
	}
	if err = rows.Err(); err != nil {
		return TMFProjection{}, err
	}
	if err = paperbroker.ValidateTMFAuditChain(events); err != nil {
		return TMFProjection{}, ErrConflict
	}
	if len(events) == 0 {
		return TMFProjection{}, ErrConflict
	}
	if !snapshotMarked {
		return TMFProjection{}, fmt.Errorf("%w：缺少可驗證 TMF snapshot mark", ErrConflict)
	}
	p, err := paperbroker.ProjectTMFAuditEvents(events, mark, paperbroker.TMFInitialEquityTWD)
	if err != nil {
		return TMFProjection{}, err
	}
	dayTerminalZero := terminalZeroSnapshot(lastDay)
	crossMidnightTerminalZero := lastNightLifecycle != nil && tmfCoverage(*lastNightLifecycle) == TMFCoverageCrossMidnight && terminalZeroSnapshot(lastNightLifecycle)
	return TMFProjection{
		TradingDates:              append([]string(nil), tradingDates...),
		BrokerSessions:            append([]paperbroker.TMFSession(nil), brokerSessions...),
		RuntimeCoverage:           append([]TMFCoverage(nil), runtimeCoverage...),
		Position:                  p.Position(),
		FeesTWD:                   p.CumulativeFeesTWD(),
		RealizedPNLTWD:            p.RealizedPNLTWD(),
		EquityTWD:                 p.EquityTWD(),
		HighWaterTWD:              p.AccountHighWaterTWD(),
		DrawdownTWD:               p.DrawdownTWD(),
		DayTerminalZero:           dayTerminalZero,
		NightCovered:              night,
		CrossMidnightTerminalZero: crossMidnightTerminalZero,
	}, nil
}

func terminalZeroSnapshot(event *paperbroker.TMFAuditEvent) bool {
	return event != nil && event.Kind() == paperbroker.TMFAuditSnapshot && event.PositionAfter() == 0
}
func tmfCoverage(e paperbroker.TMFAuditEvent) TMFCoverage {
	if e.Session() == paperbroker.TMFSessionDay {
		return TMFCoverageDay
	}
	hour := e.ObservedAt().In(time.FixedZone("Asia/Taipei", 8*60*60)).Hour()
	if hour >= 15 {
		return TMFCoverageNight
	}
	return TMFCoverageCrossMidnight
}

type TMFReadiness struct {
	Ready      bool
	ReasonCode string
}

func (s *Store) TMFReadiness(ctx context.Context, cycleID string) (TMFReadiness, error) {
	p, err := s.TMFProjection(ctx, cycleID)
	if err != nil {
		return TMFReadiness{}, err
	}
	if len(p.TradingDates) != 1 || p.TradingDates[0] == "" {
		return TMFReadiness{Ready: false, ReasonCode: "trading_date_incomplete"}, nil
	}
	if !p.DayTerminalZero || !p.NightCovered || !p.CrossMidnightTerminalZero {
		return TMFReadiness{Ready: false, ReasonCode: "session_coverage_incomplete"}, nil
	}
	return TMFReadiness{Ready: false, ReasonCode: "operational_qa_required"}, nil
}
