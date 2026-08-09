package opsruntime

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"time"

	traderuntime "github.com/hauwei1108/ai-quant-lab/internal/runtime"
)

var ErrCandidateSessionIncomplete = errors.New("Candidate Session 缺少 terminal Event")

// CandidateSession 是 Candidate Runtime coverage 的 allowlisted tag；它不是 Broker Policy session。
type CandidateSession uint8

const (
	CandidateSessionDay CandidateSession = iota + 1
	CandidateSessionNight
	CandidateSessionCrossMidnight
)

func (s CandidateSession) String() string {
	switch s {
	case CandidateSessionDay:
		return "day"
	case CandidateSessionNight:
		return "night"
	case CandidateSessionCrossMidnight:
		return "cross_midnight"
	default:
		return "invalid"
	}
}

// CandidateEventIdentity 為同一 Candidate Domain Event 的不可變重播鍵。
type CandidateEventIdentity string

// CandidateOutcome 僅描述 Candidate Cash 與 Risk-Rejected 終態。
type CandidateOutcome uint8

const (
	CandidateOutcomeCash CandidateOutcome = iota + 1
	CandidateOutcomeRiskRejected
)

func (o CandidateOutcome) String() string {
	switch o {
	case CandidateOutcomeCash:
		return "cash"
	case CandidateOutcomeRiskRejected:
		return "risk_rejected"
	default:
		return "invalid"
	}
}

type CandidatePortfolioCashInput struct {
	Identity CandidateEventIdentity
	CycleID  string
	Session  CandidateSession
	At       time.Time
}

type CandidateRiskRejectedInput struct {
	Identity CandidateEventIdentity
	CycleID  string
	Session  CandidateSession
	At       time.Time
}

type CandidateRuntimeTerminalInput struct {
	Identity CandidateEventIdentity
	CycleID  string
	Session  CandidateSession
	Outcome  CandidateOutcome
	At       time.Time
}

type CandidateProjectionInput struct {
	CycleID string
	Session CandidateSession
}

// CandidateCycleProjection 僅由已驗證 event chain 重建，呼叫端不能自行宣告其中任何欄位。
type CandidateCycleProjection struct {
	Session          CandidateSession
	Terminal         bool
	Outcome          CandidateOutcome
	BrokerEventCount int
	Position         int
}

type CandidateReadinessInput struct{ CycleID string }

// CandidateReadiness 永遠不會在本 Batch 提升 Candidate；Operational QA 仍是唯一放行來源。
type CandidateReadiness struct {
	Ready               bool
	ReasonCode          string
	AllSessionsTerminal bool
}

type candidateEventKind uint8

const (
	candidatePortfolioCash candidateEventKind = iota + 1
	candidateRiskRejected
	candidateRuntimeTerminal
)

func (k candidateEventKind) eventType() string {
	switch k {
	case candidatePortfolioCash:
		return "candidate.portfolio_cash"
	case candidateRiskRejected:
		return "candidate.risk_rejected"
	case candidateRuntimeTerminal:
		return "candidate.runtime_terminal"
	default:
		return ""
	}
}

type candidateEventPayload struct {
	SchemaVersion    int    `json:"candidate_event_schema_version"`
	Identity         string `json:"identity"`
	Session          string `json:"session"`
	Outcome          string `json:"outcome"`
	BrokerEventCount int    `json:"broker_event_count"`
	Position         int    `json:"position"`
}

type candidateEvent struct {
	identity CandidateEventIdentity
	cycleID  string
	session  CandidateSession
	kind     candidateEventKind
	outcome  CandidateOutcome
	at       time.Time
}

func (s *Store) AppendCandidatePortfolioCash(ctx context.Context, input CandidatePortfolioCashInput) (bool, error) {
	return s.appendCandidateEvent(ctx, candidateEvent{identity: input.Identity, cycleID: input.CycleID, session: input.Session, kind: candidatePortfolioCash, outcome: CandidateOutcomeCash, at: input.At})
}

func (s *Store) AppendCandidateRiskRejected(ctx context.Context, input CandidateRiskRejectedInput) (bool, error) {
	return s.appendCandidateEvent(ctx, candidateEvent{identity: input.Identity, cycleID: input.CycleID, session: input.Session, kind: candidateRiskRejected, outcome: CandidateOutcomeRiskRejected, at: input.At})
}

func (s *Store) AppendCandidateRuntimeTerminal(ctx context.Context, input CandidateRuntimeTerminalInput) (bool, error) {
	return s.appendCandidateEvent(ctx, candidateEvent{identity: input.Identity, cycleID: input.CycleID, session: input.Session, kind: candidateRuntimeTerminal, outcome: input.Outcome, at: input.At})
}

// JournalCandidate 將一個已完成的 Candidate cycle 轉成固定的 pre-terminal 與 terminal Event。
// 呼叫端只提供 typed outcome，Event identity、順序與 payload 均由 Store 擁有。
func (s *Store) JournalCandidate(ctx context.Context, input traderuntime.CandidateJournalInput) error {
	session, err := candidateJournalSession(input.Session)
	if err != nil {
		return err
	}
	outcome, kind, err := candidateJournalOutcome(input.Outcome)
	if err != nil {
		return err
	}
	preTerminalIdentity := CandidateEventIdentity("journal-" + digest(input.CycleID + "|" + session.String() + "|" + kind.eventType())[:32])
	terminalIdentity := CandidateEventIdentity("journal-" + digest(input.CycleID + "|" + session.String() + "|candidate.runtime_terminal|" + outcome.String())[:32])
	if _, err = s.appendCandidateEvent(ctx, candidateEvent{
		identity: preTerminalIdentity,
		cycleID:  input.CycleID,
		session:  session,
		kind:     kind,
		outcome:  outcome,
		at:       input.At,
	}); err != nil {
		return fmt.Errorf("寫入 Candidate pre-terminal Event 失敗：%w", err)
	}
	_, err = s.appendCandidateEvent(ctx, candidateEvent{
		identity: terminalIdentity,
		cycleID:  input.CycleID,
		session:  session,
		kind:     candidateRuntimeTerminal,
		outcome:  outcome,
		at:       input.At,
	})
	if err != nil {
		return fmt.Errorf("寫入 Candidate terminal Event 失敗：%w", err)
	}
	return nil
}

func candidateJournalSession(value traderuntime.CandidateJournalSession) (CandidateSession, error) {
	switch value {
	case traderuntime.CandidateJournalSessionDay:
		return CandidateSessionDay, nil
	case traderuntime.CandidateJournalSessionNight:
		return CandidateSessionNight, nil
	case traderuntime.CandidateJournalSessionCrossMidnight:
		return CandidateSessionCrossMidnight, nil
	default:
		return 0, fmt.Errorf("Candidate Journal Session 無效")
	}
}

func candidateJournalOutcome(value traderuntime.CandidateJournalOutcome) (CandidateOutcome, candidateEventKind, error) {
	switch value {
	case traderuntime.CandidateJournalOutcomeCash:
		return CandidateOutcomeCash, candidatePortfolioCash, nil
	case traderuntime.CandidateJournalOutcomeRiskRejected:
		return CandidateOutcomeRiskRejected, candidateRiskRejected, nil
	default:
		return 0, 0, fmt.Errorf("Candidate Journal outcome 無效")
	}
}

func (s *Store) appendCandidateEvent(ctx context.Context, event candidateEvent) (bool, error) {
	if err := validCandidateEvent(event); err != nil {
		return false, err
	}
	tx, err := s.begin(ctx)
	if err != nil {
		return false, fmt.Errorf("開始 Candidate Event transaction 失敗：%w", err)
	}
	defer rollback(tx)
	var releaseID string
	if err = tx.QueryRowContext(ctx, "SELECT release_id FROM cycles WHERE cycle_id=?", event.cycleID).Scan(&releaseID); err != nil {
		if err == sql.ErrNoRows {
			return false, fmt.Errorf("%w：Candidate Cycle 不存在", ErrConflict)
		}
		return false, fmt.Errorf("讀取 Candidate Cycle 失敗：%w", err)
	}
	payload := candidateEventPayload{SchemaVersion: 1, Identity: string(event.identity), Session: event.session.String(), Outcome: event.outcome.String(), BrokerEventCount: 0, Position: 0}
	payloadJSON, err := canonicalJSON(payload)
	if err != nil {
		return false, fmt.Errorf("編碼 Candidate Event payload 失敗：%w", err)
	}
	eventID := "candidate-event-" + digest(event.cycleID + "|" + string(event.identity))[:32]
	created := stamp(event.at)
	if replayed, found, replayErr := candidateReplay(ctx, tx, eventID, event.kind.eventType(), releaseID, event.cycleID, payloadJSON, created); found {
		if replayErr != nil {
			return false, replayErr
		}
		if err = tx.Commit(); err != nil {
			return false, fmt.Errorf("提交 Candidate Event replay 失敗：%w", err)
		}
		return replayed, nil
	}
	if err = validateCandidateTransition(ctx, tx, event); err != nil {
		return false, err
	}
	var previous sql.NullString
	if err = tx.QueryRowContext(ctx, "SELECT event_hash FROM runtime_events ORDER BY event_sequence DESC LIMIT 1").Scan(&previous); err != nil && err != sql.ErrNoRows {
		return false, fmt.Errorf("讀取前一個 Runtime Event hash 失敗：%w", err)
	}
	previousHash := previous.String
	eventHash := eventDigest(eventID, event.kind.eventType(), releaseID, event.cycleID, "", payloadJSON, previousHash, created)
	result, err := tx.ExecContext(ctx, `INSERT INTO runtime_events(event_id,event_type,release_id,cycle_id,schedule_id,payload_json,previous_event_hash,event_hash,created_at) VALUES(?,?,?,?,?,?,?,?,?)`, eventID, event.kind.eventType(), releaseID, event.cycleID, nil, payloadJSON, nullString(previousHash), eventHash, created)
	if err != nil {
		return false, fmt.Errorf("寫入 Candidate Runtime Event 失敗：%w", err)
	}
	sequence, err := result.LastInsertId()
	if err != nil {
		return false, fmt.Errorf("讀取 Candidate Runtime Event sequence 失敗：%w", err)
	}
	encoded, err := canonicalJSON(candidateEnvelope(sequence, eventID, event.kind.eventType(), releaseID, event.cycleID, payload, previousHash, eventHash, created))
	if err != nil {
		return false, fmt.Errorf("編碼 Candidate outbox envelope 失敗：%w", err)
	}
	_, err = tx.ExecContext(ctx, `INSERT INTO artifact_outbox(outbox_id,idempotency_key,event_id,artifact_kind,payload_json,status,created_at) VALUES(?,?,?,?,?,'pending',?)`, "candidate-outbox-"+digest(eventID)[:20], "candidate_event:"+eventID, eventID, "runtime_event", encoded, created)
	if err != nil {
		return false, fmt.Errorf("寫入 Candidate artifact_outbox 失敗：%w", err)
	}
	if err = tx.Commit(); err != nil {
		return false, fmt.Errorf("提交 Candidate Event transaction 失敗：%w", err)
	}
	return false, nil
}

type candidateOutboxPayload struct {
	RuntimeEventSchemaVersion int                   `json:"runtime_event_schema_version"`
	EventSequence             int64                 `json:"event_sequence"`
	EventID                   string                `json:"event_id"`
	EventType                 string                `json:"event_type"`
	ReleaseID                 string                `json:"release_id"`
	CycleID                   string                `json:"cycle_id"`
	ScheduleID                *string               `json:"schedule_id"`
	Payload                   candidateEventPayload `json:"payload"`
	PreviousEventHash         *string               `json:"previous_event_hash"`
	EventHash                 string                `json:"event_hash"`
	CreatedAt                 string                `json:"created_at"`
}

func candidateEnvelope(sequence int64, eventID, eventType, releaseID, cycleID string, payload candidateEventPayload, previousHash, eventHash, created string) candidateOutboxPayload {
	return candidateOutboxPayload{RuntimeEventSchemaVersion: 1, EventSequence: sequence, EventID: eventID, EventType: eventType, ReleaseID: releaseID, CycleID: cycleID, ScheduleID: nil, Payload: payload, PreviousEventHash: optionalCandidateString(previousHash), EventHash: eventHash, CreatedAt: created}
}

func optionalCandidateString(value string) *string {
	if value == "" {
		return nil
	}
	return &value
}

func candidateReplay(ctx context.Context, tx *sql.Tx, eventID, eventType, releaseID, cycleID, payloadJSON, created string) (bool, bool, error) {
	var sequence int64
	var existingType, existingRelease, existingCycle, existingPayload, existingCreated, existingHash string
	var existingSchedule, existingPrevious sql.NullString
	err := tx.QueryRowContext(ctx, "SELECT event_sequence,event_type,COALESCE(release_id,''),COALESCE(cycle_id,''),schedule_id,payload_json,previous_event_hash,event_hash,created_at FROM runtime_events WHERE event_id=?", eventID).Scan(&sequence, &existingType, &existingRelease, &existingCycle, &existingSchedule, &existingPayload, &existingPrevious, &existingHash, &existingCreated)
	if err == sql.ErrNoRows {
		return false, false, nil
	}
	if err != nil {
		return false, true, fmt.Errorf("查詢 Candidate Event replay 失敗：%w", err)
	}
	if existingType != eventType || existingRelease != releaseID || existingCycle != cycleID || existingSchedule.Valid || existingPayload != payloadJSON || existingCreated != created {
		return false, true, fmt.Errorf("%w：Candidate Event identity 的內容不同", ErrConflict)
	}
	var outboxCount int
	if err = tx.QueryRowContext(ctx, "SELECT COUNT(1) FROM artifact_outbox WHERE event_id=?", eventID).Scan(&outboxCount); err != nil {
		return false, true, fmt.Errorf("計算 Candidate Event outbox 數量失敗：%w", err)
	}
	if outboxCount != 1 {
		return false, true, fmt.Errorf("%w：Candidate Event outbox 數量無效", ErrConflict)
	}
	payload, err := decodeCandidatePayload(existingPayload)
	if err != nil {
		return false, true, err
	}
	expectedPayload, err := canonicalJSON(candidateEnvelope(sequence, eventID, existingType, existingRelease, existingCycle, payload, existingPrevious.String, existingHash, existingCreated))
	if err != nil {
		return false, true, fmt.Errorf("編碼 Candidate replay outbox envelope 失敗：%w", err)
	}
	var outboxID, outboxEventID, artifactKind, idempotencyKey, outboxPayload, status, outboxCreated string
	err = tx.QueryRowContext(ctx, "SELECT outbox_id,event_id,artifact_kind,idempotency_key,payload_json,status,created_at FROM artifact_outbox WHERE event_id=?", eventID).Scan(&outboxID, &outboxEventID, &artifactKind, &idempotencyKey, &outboxPayload, &status, &outboxCreated)
	if err == sql.ErrNoRows {
		return false, true, fmt.Errorf("%w：Candidate Event outbox 不完整", ErrConflict)
	}
	if err != nil {
		return false, true, fmt.Errorf("讀取 Candidate Event outbox 失敗：%w", err)
	}
	if outboxID != "candidate-outbox-"+digest(eventID)[:20] || outboxEventID != eventID || artifactKind != "runtime_event" || idempotencyKey != "candidate_event:"+eventID || !validCandidateOutboxStatus(status) || outboxPayload != expectedPayload || outboxCreated != existingCreated {
		return false, true, fmt.Errorf("%w：Candidate Event outbox 與 Event 不一致", ErrConflict)
	}
	return true, true, nil
}

func validCandidateOutboxStatus(status string) bool {
	return status == "pending" || status == "exported" || status == "failed"
}

type candidateSessionState struct {
	stage    candidateEventKind
	outcome  CandidateOutcome
	terminal bool
	lastAt   time.Time
}

type candidateEventQueryer interface {
	QueryContext(context.Context, string, ...any) (*sql.Rows, error)
}

func validateCandidateTransition(ctx context.Context, tx *sql.Tx, event candidateEvent) error {
	state, err := candidateState(ctx, tx, event.cycleID, event.session)
	if err != nil {
		return err
	}
	if !state.lastAt.IsZero() && event.at.Before(state.lastAt) {
		return fmt.Errorf("%w：Candidate Event 時間早於同 Session 的前一個 Event", ErrConflict)
	}
	if state.terminal {
		return fmt.Errorf("%w：Candidate Session 已進入 terminal", ErrConflict)
	}
	switch event.kind {
	case candidatePortfolioCash, candidateRiskRejected:
		if state.stage != 0 {
			return fmt.Errorf("%w：Candidate pre-terminal Event 已存在", ErrConflict)
		}
	case candidateRuntimeTerminal:
		if state.stage == 0 || state.outcome != event.outcome {
			return fmt.Errorf("%w：Candidate terminal 與前一個 Event 不一致", ErrConflict)
		}
	default:
		return fmt.Errorf("%w：Candidate Event kind 無效", ErrConflict)
	}
	return nil
}

func candidateState(ctx context.Context, tx *sql.Tx, cycleID string, session CandidateSession) (candidateSessionState, error) {
	return foldCandidateSession(ctx, tx, cycleID, session)
}

func foldCandidateSession(ctx context.Context, queryer candidateEventQueryer, cycleID string, session CandidateSession) (candidateSessionState, error) {
	rows, err := queryer.QueryContext(ctx, "SELECT event_type,payload_json,created_at FROM runtime_events WHERE cycle_id=? ORDER BY event_sequence", cycleID)
	if err != nil {
		return candidateSessionState{}, fmt.Errorf("查詢 Candidate Event 失敗：%w", err)
	}
	defer rows.Close()
	state := candidateSessionState{}
	for rows.Next() {
		var eventType, payloadJSON, created string
		if err = rows.Scan(&eventType, &payloadJSON, &created); err != nil {
			return candidateSessionState{}, fmt.Errorf("讀取 Candidate Event 失敗：%w", err)
		}
		kind, candidate := candidateKindForEventType(eventType)
		if !candidate {
			continue
		}
		payload, decodeErr := decodeCandidatePayload(payloadJSON)
		if decodeErr != nil {
			return candidateSessionState{}, decodeErr
		}
		if payload.Session != session.String() {
			continue
		}
		outcome, _ := candidateOutcome(payload.Outcome)
		at, parseErr := parseDBTime("Candidate Event created_at", created)
		if parseErr != nil {
			return candidateSessionState{}, parseErr
		}
		if !state.lastAt.IsZero() && at.Before(state.lastAt) {
			return candidateSessionState{}, fmt.Errorf("%w：已儲存的 Candidate Event 順序無效", ErrConflict)
		}
		if state.terminal ||
			(kind != candidateRuntimeTerminal && (state.stage != 0 || !candidateKindMatchesOutcome(kind, outcome))) ||
			(kind == candidateRuntimeTerminal && (state.stage == 0 || state.outcome != outcome)) {
			return candidateSessionState{}, fmt.Errorf("%w：已儲存的 Candidate transition 無效", ErrConflict)
		}
		state.lastAt = at
		if kind == candidateRuntimeTerminal {
			state.terminal = true
		} else {
			state.stage, state.outcome = kind, outcome
		}
	}
	if err = rows.Err(); err != nil {
		return candidateSessionState{}, fmt.Errorf("巡覽 Candidate Event 失敗：%w", err)
	}
	return state, nil
}

func (s *Store) CandidateProjection(ctx context.Context, input CandidateProjectionInput) (CandidateCycleProjection, error) {
	if ctx.Err() != nil || !validIdentifier(input.CycleID) || !validCandidateSession(input.Session) {
		return CandidateCycleProjection{}, fmt.Errorf("Candidate projection 輸入無效")
	}
	chain, err := s.verifyEventChain(ctx)
	if err != nil {
		return CandidateCycleProjection{}, fmt.Errorf("驗證 Runtime Event chain 失敗：%w", err)
	}
	if !chain.Valid {
		return CandidateCycleProjection{}, fmt.Errorf("%w：Runtime Event chain 無效", ErrConflict)
	}
	state, err := foldCandidateSession(ctx, s.db, input.CycleID, input.Session)
	if err != nil {
		return CandidateCycleProjection{}, err
	}
	if !state.terminal {
		return CandidateCycleProjection{}, fmt.Errorf("%w：Candidate Session 尚未完成", ErrCandidateSessionIncomplete)
	}
	return CandidateCycleProjection{Session: input.Session, Terminal: true, Outcome: state.outcome}, nil
}

func (s *Store) CandidateReadiness(ctx context.Context, input CandidateReadinessInput) (CandidateReadiness, error) {
	if ctx.Err() != nil || !validIdentifier(input.CycleID) {
		return CandidateReadiness{}, fmt.Errorf("Candidate readiness 輸入無效")
	}
	allTerminal := true
	for _, session := range []CandidateSession{CandidateSessionDay, CandidateSessionNight, CandidateSessionCrossMidnight} {
		projection, err := s.CandidateProjection(ctx, CandidateProjectionInput{CycleID: input.CycleID, Session: session})
		if err != nil {
			if errors.Is(err, ErrCandidateSessionIncomplete) {
				allTerminal = false
				continue
			}
			return CandidateReadiness{}, err
		}
		if !projection.Terminal || projection.BrokerEventCount != 0 || projection.Position != 0 {
			allTerminal = false
		}
	}
	if !allTerminal {
		return CandidateReadiness{Ready: false, ReasonCode: "session_coverage_incomplete", AllSessionsTerminal: false}, nil
	}
	return CandidateReadiness{Ready: false, ReasonCode: "operational_qa_required", AllSessionsTerminal: true}, nil
}

func validCandidateEvent(event candidateEvent) error {
	if !validIdentifier(string(event.identity)) || !validIdentifier(event.cycleID) || !validCandidateSession(event.session) || !validCandidateOutcome(event.outcome) || event.at.IsZero() {
		return fmt.Errorf("Candidate Event 輸入無效")
	}
	if event.kind.eventType() == "" || (event.kind != candidateRuntimeTerminal && !candidateKindMatchesOutcome(event.kind, event.outcome)) {
		return fmt.Errorf("Candidate Event kind 無效")
	}
	return nil
}

func validCandidateSession(value CandidateSession) bool {
	return value == CandidateSessionDay || value == CandidateSessionNight || value == CandidateSessionCrossMidnight
}

func validCandidateOutcome(value CandidateOutcome) bool {
	return value == CandidateOutcomeCash || value == CandidateOutcomeRiskRejected
}

func candidateKindMatchesOutcome(kind candidateEventKind, outcome CandidateOutcome) bool {
	return (kind == candidatePortfolioCash && outcome == CandidateOutcomeCash) || (kind == candidateRiskRejected && outcome == CandidateOutcomeRiskRejected)
}

func candidateKindForEventType(eventType string) (candidateEventKind, bool) {
	switch eventType {
	case "candidate.portfolio_cash":
		return candidatePortfolioCash, true
	case "candidate.risk_rejected":
		return candidateRiskRejected, true
	case "candidate.runtime_terminal":
		return candidateRuntimeTerminal, true
	default:
		return 0, false
	}
}

func decodeCandidatePayload(value string) (candidateEventPayload, error) {
	var payload candidateEventPayload
	if err := json.Unmarshal([]byte(value), &payload); err != nil {
		return candidateEventPayload{}, fmt.Errorf("解碼 Candidate Event payload 失敗：%w", err)
	}
	if payload.SchemaVersion != 1 || !validIdentifier(payload.Identity) || payload.BrokerEventCount != 0 || payload.Position != 0 {
		return candidateEventPayload{}, fmt.Errorf("%w：Candidate Event payload 無效", ErrConflict)
	}
	session, ok := candidateSession(payload.Session)
	outcome, outcomeOK := candidateOutcome(payload.Outcome)
	if !ok || !outcomeOK || !validCandidateSession(session) || !validCandidateOutcome(outcome) {
		return candidateEventPayload{}, fmt.Errorf("%w：Candidate Event payload 值無效", ErrConflict)
	}
	return payload, nil
}

func candidateSession(value string) (CandidateSession, bool) {
	switch value {
	case "day":
		return CandidateSessionDay, true
	case "night":
		return CandidateSessionNight, true
	case "cross_midnight":
		return CandidateSessionCrossMidnight, true
	default:
		return 0, false
	}
}

func candidateOutcome(value string) (CandidateOutcome, bool) {
	switch value {
	case "cash":
		return CandidateOutcomeCash, true
	case "risk_rejected":
		return CandidateOutcomeRiskRejected, true
	default:
		return 0, false
	}
}
