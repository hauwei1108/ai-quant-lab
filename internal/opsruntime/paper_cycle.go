package opsruntime

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
	traderuntime "github.com/hauwei1108/ai-quant-lab/internal/runtime"
)

const paperCycleEventType = "paper.cycle"
const paperAgentDecisionEventType = "paper.agent_decision"

type paperCyclePayload struct {
	SchemaVersion   int                          `json:"paper_cycle_schema_version"`
	Runtime         traderuntime.RunResult       `json:"runtime"`
	BrokerEvents    []paperbroker.TMFAuditRecord `json:"broker_events"`
	FinalPosition   int                          `json:"final_position"`
	FinalReconciled bool                         `json:"final_reconciled"`
	Review          traderuntime.PaperReview     `json:"review"`
}

type agentDecisionPayload struct {
	SchemaVersion    int                            `json:"agent_decision_schema_version"`
	CycleID          string                         `json:"cycle_id"`
	RequestID        string                         `json:"request_id"`
	AssessmentDigest string                         `json:"assessment_digest"`
	ContextDigest    string                         `json:"context_digest"`
	Decision         traderuntime.PortfolioDecision `json:"decision"`
}

type AgentDecisionEvidence struct {
	CycleID          string                         `json:"cycle_id"`
	RequestID        string                         `json:"request_id"`
	AssessmentDigest string                         `json:"assessment_digest"`
	ContextDigest    string                         `json:"context_digest"`
	Decision         traderuntime.PortfolioDecision `json:"decision"`
	SHA256           string                         `json:"sha256"`
	CreatedAt        time.Time                      `json:"created_at"`
}

type PaperCycleEvidence struct {
	CycleID          string                   `json:"cycle_id"`
	Runtime          traderuntime.RunResult   `json:"runtime"`
	BrokerEventCount int                      `json:"broker_event_count"`
	FinalPosition    int                      `json:"final_position"`
	FinalReconciled  bool                     `json:"final_reconciled"`
	Review           traderuntime.PaperReview `json:"review"`
	SHA256           string                   `json:"sha256"`
	CreatedAt        time.Time                `json:"created_at"`
}

// LocalPaperJournal is a cycle-bound capability. It permits unreleased TMF
// audit events only for one local Paper cycle while Store.JournalTMFAudit keeps
// the existing formal Release/Cycle requirement.
type LocalPaperJournal struct {
	store   *Store
	cycleID string
}

func NewLocalPaperJournal(store *Store, cycleID string) (*LocalPaperJournal, error) {
	if store == nil || !validIdentifier(cycleID) {
		return nil, fmt.Errorf("local Paper journal is invalid")
	}
	return &LocalPaperJournal{store: store, cycleID: cycleID}, nil
}

func (j *LocalPaperJournal) JournalTMFAudit(ctx context.Context, input traderuntime.TMFJournalInput) error {
	if j == nil || j.store == nil || input.CycleID != j.cycleID {
		return fmt.Errorf("%w: local Paper cycle identity mismatch", ErrConflict)
	}
	return j.store.journalTMFAudit(ctx, input, true)
}

func (j *LocalPaperJournal) JournalPaperCycle(ctx context.Context, input traderuntime.PaperCycleJournalInput) (traderuntime.EvidenceReference, error) {
	if j == nil || j.store == nil || input.CycleID != j.cycleID {
		return traderuntime.EvidenceReference{}, fmt.Errorf("%w: local Paper cycle identity mismatch", ErrConflict)
	}
	return j.store.JournalPaperCycle(ctx, input)
}

func (j *LocalPaperJournal) JournalAgentDecision(ctx context.Context, input traderuntime.AgentDecisionJournalInput) (traderuntime.EvidenceReference, error) {
	if j == nil || j.store == nil || input.CycleID != j.cycleID {
		return traderuntime.EvidenceReference{}, fmt.Errorf("%w: local Paper decision identity mismatch", ErrConflict)
	}
	return j.store.JournalAgentDecision(ctx, input)
}

func (s *Store) JournalAgentDecision(ctx context.Context, input traderuntime.AgentDecisionJournalInput) (traderuntime.EvidenceReference, error) {
	if !validIdentifier(input.CycleID) || !validIdentifier(input.RequestID) || input.At.IsZero() || input.AssessmentDigest == "" || input.ContextDigest == "" {
		return traderuntime.EvidenceReference{}, fmt.Errorf("agent decision evidence 不完整")
	}
	payload := agentDecisionPayload{SchemaVersion: 1, CycleID: input.CycleID, RequestID: input.RequestID, AssessmentDigest: input.AssessmentDigest, ContextDigest: input.ContextDigest, Decision: input.Decision}
	raw, err := canonicalJSON(payload)
	if err != nil {
		return traderuntime.EvidenceReference{}, err
	}
	eventID := "paper-agent-decision-" + digest(input.RequestID)[:32]
	created := stamp(input.At)
	tx, err := s.begin(ctx)
	if err != nil {
		return traderuntime.EvidenceReference{}, err
	}
	defer rollback(tx)
	if reference, found, replayErr := agentDecisionReplay(ctx, tx, eventID, input.CycleID, raw, created); found {
		if replayErr != nil {
			return traderuntime.EvidenceReference{}, replayErr
		}
		if err = tx.Commit(); err != nil {
			return traderuntime.EvidenceReference{}, err
		}
		reference.Replayed = true
		return reference, nil
	}
	var previous sql.NullString
	if err = tx.QueryRowContext(ctx, "SELECT event_hash FROM runtime_events ORDER BY event_sequence DESC LIMIT 1").Scan(&previous); err != nil && !errors.Is(err, sql.ErrNoRows) {
		return traderuntime.EvidenceReference{}, err
	}
	hash := eventDigest(eventID, paperAgentDecisionEventType, "", input.CycleID, "", raw, previous.String, created)
	result, err := tx.ExecContext(ctx, `INSERT INTO runtime_events(event_id,event_type,release_id,cycle_id,schedule_id,payload_json,previous_event_hash,event_hash,created_at) VALUES(?,?,?,?,?,?,?,?,?)`, eventID, paperAgentDecisionEventType, nil, input.CycleID, nil, raw, nullString(previous.String), hash, created)
	if err != nil {
		return traderuntime.EvidenceReference{}, err
	}
	sequence, err := result.LastInsertId()
	if err != nil {
		return traderuntime.EvidenceReference{}, err
	}
	envelope, err := canonicalJSON(map[string]any{"runtime_event_schema_version": 1, "event_sequence": sequence, "event_id": eventID, "event_type": paperAgentDecisionEventType, "release_id": nil, "cycle_id": input.CycleID, "schedule_id": nil, "payload": payload, "previous_event_hash": nullValue(previous.String), "event_hash": hash, "created_at": created})
	if err != nil {
		return traderuntime.EvidenceReference{}, err
	}
	if _, err = tx.ExecContext(ctx, `INSERT INTO artifact_outbox(outbox_id,idempotency_key,event_id,artifact_kind,payload_json,status,created_at) VALUES(?,?,?,?,?,'pending',?)`, "paper-agent-decision-outbox-"+digest(eventID)[:20], "paper_agent_decision:"+eventID, eventID, "runtime_event", envelope, created); err != nil {
		return traderuntime.EvidenceReference{}, err
	}
	if err = tx.Commit(); err != nil {
		return traderuntime.EvidenceReference{}, err
	}
	return traderuntime.EvidenceReference{Path: "sqlite://runtime_events/" + eventID, SHA256: hash}, nil
}

func (s *Store) AgentDecisionEvidence(ctx context.Context, cycleID string) (AgentDecisionEvidence, error) {
	if !validIdentifier(cycleID) {
		return AgentDecisionEvidence{}, fmt.Errorf("agent decision cycle id 無效")
	}
	var raw, hash, created string
	if err := s.db.QueryRowContext(ctx, "SELECT payload_json,event_hash,created_at FROM runtime_events WHERE event_type=? AND cycle_id=?", paperAgentDecisionEventType, cycleID).Scan(&raw, &hash, &created); err != nil {
		return AgentDecisionEvidence{}, err
	}
	var payload agentDecisionPayload
	if err := json.Unmarshal([]byte(raw), &payload); err != nil || payload.SchemaVersion != 1 {
		return AgentDecisionEvidence{}, fmt.Errorf("%w: agent decision payload 無效", ErrConflict)
	}
	at, err := parseDBTime("created_at", created)
	if err != nil {
		return AgentDecisionEvidence{}, err
	}
	return AgentDecisionEvidence{CycleID: payload.CycleID, RequestID: payload.RequestID, AssessmentDigest: payload.AssessmentDigest, ContextDigest: payload.ContextDigest, Decision: payload.Decision, SHA256: hash, CreatedAt: at}, nil
}

func (s *Store) JournalPaperCycle(ctx context.Context, input traderuntime.PaperCycleJournalInput) (traderuntime.EvidenceReference, error) {
	if err := validatePaperCycle(input); err != nil {
		return traderuntime.EvidenceReference{}, err
	}
	payload := paperCyclePayload{SchemaVersion: 1, Runtime: input.Runtime, BrokerEvents: tmfAuditRecords(input.BrokerEvents), FinalPosition: input.FinalPosition, FinalReconciled: input.FinalReconciled, Review: input.Review}
	raw, err := canonicalJSON(payload)
	if err != nil {
		return traderuntime.EvidenceReference{}, err
	}
	eventID := "paper-cycle-" + digest(input.CycleID)[:32]
	created := stamp(input.CompletedAt)
	tx, err := s.begin(ctx)
	if err != nil {
		return traderuntime.EvidenceReference{}, err
	}
	defer rollback(tx)
	if reference, found, replayErr := paperCycleReplay(ctx, tx, eventID, input.CycleID, raw, created); found {
		if replayErr != nil {
			return traderuntime.EvidenceReference{}, replayErr
		}
		if err = tx.Commit(); err != nil {
			return traderuntime.EvidenceReference{}, err
		}
		reference.Replayed = true
		return reference, nil
	}
	var previous sql.NullString
	if err = tx.QueryRowContext(ctx, "SELECT event_hash FROM runtime_events ORDER BY event_sequence DESC LIMIT 1").Scan(&previous); err != nil && !errors.Is(err, sql.ErrNoRows) {
		return traderuntime.EvidenceReference{}, err
	}
	hash := eventDigest(eventID, paperCycleEventType, "", input.CycleID, "", raw, previous.String, created)
	result, err := tx.ExecContext(ctx, `INSERT INTO runtime_events(event_id,event_type,release_id,cycle_id,schedule_id,payload_json,previous_event_hash,event_hash,created_at) VALUES(?,?,?,?,?,?,?,?,?)`, eventID, paperCycleEventType, nil, input.CycleID, nil, raw, nullString(previous.String), hash, created)
	if err != nil {
		return traderuntime.EvidenceReference{}, err
	}
	sequence, err := result.LastInsertId()
	if err != nil {
		return traderuntime.EvidenceReference{}, err
	}
	envelope, err := canonicalJSON(map[string]any{"runtime_event_schema_version": 1, "event_sequence": sequence, "event_id": eventID, "event_type": paperCycleEventType, "release_id": nil, "cycle_id": input.CycleID, "schedule_id": nil, "payload": payload, "previous_event_hash": nullValue(previous.String), "event_hash": hash, "created_at": created})
	if err != nil {
		return traderuntime.EvidenceReference{}, err
	}
	if _, err = tx.ExecContext(ctx, `INSERT INTO artifact_outbox(outbox_id,idempotency_key,event_id,artifact_kind,payload_json,status,created_at) VALUES(?,?,?,?,?,'pending',?)`, "paper-cycle-outbox-"+digest(eventID)[:20], "paper_cycle:"+eventID, eventID, "runtime_event", envelope, created); err != nil {
		return traderuntime.EvidenceReference{}, err
	}
	if err = tx.Commit(); err != nil {
		return traderuntime.EvidenceReference{}, err
	}
	return traderuntime.EvidenceReference{Path: "sqlite://runtime_events/" + eventID, SHA256: hash}, nil
}

func (s *Store) PaperCycleEvidence(ctx context.Context, cycleID string) (PaperCycleEvidence, error) {
	if !validIdentifier(cycleID) {
		return PaperCycleEvidence{}, fmt.Errorf("paper cycle id 無效")
	}
	var raw, hash, created string
	err := s.db.QueryRowContext(ctx, "SELECT payload_json,event_hash,created_at FROM runtime_events WHERE event_type=? AND cycle_id=?", paperCycleEventType, cycleID).Scan(&raw, &hash, &created)
	if err != nil {
		return PaperCycleEvidence{}, err
	}
	var payload paperCyclePayload
	if err = json.Unmarshal([]byte(raw), &payload); err != nil || payload.SchemaVersion != 1 {
		return PaperCycleEvidence{}, fmt.Errorf("%w: paper cycle payload 無效", ErrConflict)
	}
	at, err := parseDBTime("created_at", created)
	if err != nil {
		return PaperCycleEvidence{}, err
	}
	return PaperCycleEvidence{CycleID: cycleID, Runtime: payload.Runtime, BrokerEventCount: len(payload.BrokerEvents), FinalPosition: payload.FinalPosition, FinalReconciled: payload.FinalReconciled, Review: payload.Review, SHA256: hash, CreatedAt: at}, nil
}

func validatePaperCycle(input traderuntime.PaperCycleJournalInput) error {
	if !validIdentifier(input.CycleID) || input.CompletedAt.IsZero() || input.Runtime.Cycle.CycleID != input.CycleID || input.Runtime.RuntimeMode != traderuntime.RuntimeModeLocalPaper || input.Runtime.OperationalEffect != traderuntime.OperationalEffectLocalPaper || input.Runtime.Cycle.State != "completed" || !input.Runtime.RiskAccess || !input.Runtime.BrokerAccess || input.Runtime.CanaryEligible || input.Runtime.Reconciliation == nil || !input.Runtime.Reconciliation.Reconciled || input.FinalPosition != 0 || !input.FinalReconciled || input.Review.ExecutionIntegrity != traderuntime.PaperReviewPassed || input.Review.EdgeQualification != traderuntime.PaperEdgeUnknown || input.Review.ReasonCode == "" {
		return fmt.Errorf("paper cycle evidence 不完整")
	}
	if err := paperbroker.ValidateTMFAuditChain(input.BrokerEvents); err != nil {
		return fmt.Errorf("paper broker event chain 無效: %w", err)
	}
	var want []paperbroker.TMFAuditKind
	switch input.Runtime.Outcome {
	case "no_trade":
		if input.Runtime.Target != 0 || input.Runtime.NewRisk || input.Runtime.Risk != nil || input.Runtime.Receipt != nil || input.Runtime.Reconciliation.ActualPosition != 0 {
			return fmt.Errorf("paper cycle no-trade evidence 不完整")
		}
		want = []paperbroker.TMFAuditKind{}
	case "reconciled":
		if input.Runtime.Target == 0 || input.Runtime.Risk == nil || !input.Runtime.NewRisk || !input.Runtime.Risk.Allowed || input.Runtime.Receipt == nil || input.Runtime.Reconciliation.ActualPosition != input.Runtime.Target {
			return fmt.Errorf("paper cycle execution evidence 不完整")
		}
		want = []paperbroker.TMFAuditKind{paperbroker.TMFAuditSubmitted, paperbroker.TMFAuditFilled, paperbroker.TMFAuditSnapshot, paperbroker.TMFAuditStopChecked, paperbroker.TMFAuditForceFlat, paperbroker.TMFAuditSnapshot}
	case "risk_rejected":
		if input.Runtime.Target == 0 || input.Runtime.Risk == nil || input.Runtime.NewRisk || input.Runtime.Risk.Allowed || input.Runtime.Receipt != nil || input.Runtime.Reconciliation.ActualPosition != 0 {
			return fmt.Errorf("paper cycle rejection evidence 不完整")
		}
		want = []paperbroker.TMFAuditKind{}
	default:
		return fmt.Errorf("paper cycle outcome 無效")
	}
	if len(input.BrokerEvents) != len(want) {
		return fmt.Errorf("paper broker lifecycle 不完整")
	}
	for index, event := range input.BrokerEvents {
		if event.CycleID() != input.CycleID || event.Kind() != want[index] {
			return fmt.Errorf("paper broker lifecycle 順序錯誤")
		}
	}
	return nil
}

func tmfAuditRecords(events []paperbroker.TMFAuditEvent) []paperbroker.TMFAuditRecord {
	result := make([]paperbroker.TMFAuditRecord, 0, len(events))
	for _, event := range events {
		result = append(result, event.Record())
	}
	return result
}

func paperCycleReplay(ctx context.Context, tx *sql.Tx, eventID, cycleID, raw, created string) (traderuntime.EvidenceReference, bool, error) {
	var eventType, existingCycle, existingRaw, existingHash, existingCreated string
	var release, schedule sql.NullString
	err := tx.QueryRowContext(ctx, "SELECT event_type,COALESCE(cycle_id,''),release_id,schedule_id,payload_json,event_hash,created_at FROM runtime_events WHERE event_id=?", eventID).Scan(&eventType, &existingCycle, &release, &schedule, &existingRaw, &existingHash, &existingCreated)
	if errors.Is(err, sql.ErrNoRows) {
		return traderuntime.EvidenceReference{}, false, nil
	}
	if err != nil {
		return traderuntime.EvidenceReference{}, true, err
	}
	if eventType != paperCycleEventType || existingCycle != cycleID || release.Valid || schedule.Valid || existingRaw != raw || existingCreated != created {
		return traderuntime.EvidenceReference{}, true, fmt.Errorf("%w: paper cycle replay 衝突", ErrConflict)
	}
	var count int
	if err = tx.QueryRowContext(ctx, "SELECT COUNT(1) FROM artifact_outbox WHERE event_id=? AND idempotency_key=?", eventID, "paper_cycle:"+eventID).Scan(&count); err != nil || count != 1 {
		return traderuntime.EvidenceReference{}, true, fmt.Errorf("%w: paper cycle outbox 不完整", ErrConflict)
	}
	return traderuntime.EvidenceReference{Path: "sqlite://runtime_events/" + eventID, SHA256: existingHash}, true, nil
}

func agentDecisionReplay(ctx context.Context, tx *sql.Tx, eventID, cycleID, raw, created string) (traderuntime.EvidenceReference, bool, error) {
	var eventType, existingCycle, existingRaw, existingHash, existingCreated string
	var release, schedule sql.NullString
	err := tx.QueryRowContext(ctx, "SELECT event_type,COALESCE(cycle_id,''),release_id,schedule_id,payload_json,event_hash,created_at FROM runtime_events WHERE event_id=?", eventID).Scan(&eventType, &existingCycle, &release, &schedule, &existingRaw, &existingHash, &existingCreated)
	if errors.Is(err, sql.ErrNoRows) {
		return traderuntime.EvidenceReference{}, false, nil
	}
	if err != nil {
		return traderuntime.EvidenceReference{}, true, err
	}
	if eventType != paperAgentDecisionEventType || existingCycle != cycleID || release.Valid || schedule.Valid || existingRaw != raw || existingCreated != created {
		return traderuntime.EvidenceReference{}, true, fmt.Errorf("%w: agent decision replay conflict", ErrConflict)
	}
	var count int
	if err = tx.QueryRowContext(ctx, "SELECT COUNT(1) FROM artifact_outbox WHERE event_id=? AND idempotency_key=?", eventID, "paper_agent_decision:"+eventID).Scan(&count); err != nil || count != 1 {
		return traderuntime.EvidenceReference{}, true, fmt.Errorf("%w: agent decision outbox incomplete", ErrConflict)
	}
	return traderuntime.EvidenceReference{Path: "sqlite://runtime_events/" + eventID, SHA256: existingHash}, true, nil
}
