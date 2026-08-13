package opsruntime

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"time"
)

const diagnosticPaperEventType = "paper.diagnostic.state"
const diagnosticPaperAssessmentEventType = "paper.diagnostic.assessment"

const (
	DiagnosticPaperSubmitted       = "submitted"
	DiagnosticPaperRiskApproved    = "risk_approved"
	DiagnosticPaperEntrySubmitted  = "entry_submitted"
	DiagnosticPaperEntryReconciled = "entry_reconciled"
	DiagnosticPaperExitSubmitted   = "exit_submitted"
	DiagnosticPaperExitReconciled  = "exit_reconciled"
	DiagnosticPaperCompleted       = "completed"
	DiagnosticPaperFailedClosed    = "failed_closed"
)

var (
	ErrNoPendingDiagnosticPaper = errors.New("no pending diagnostic paper cycle")
	ErrDiagnosticPaperExpired   = errors.New("diagnostic paper mode expired")
)

type DiagnosticPaperSubmission struct {
	CycleID     string
	RequestJSON []byte
	At          time.Time
}

type DiagnosticPaperStateChange struct {
	CycleID string
	State   string
	Details map[string]any
	At      time.Time
}

type DiagnosticPaperWork struct {
	CycleID     string
	RequestJSON []byte
	State       string
	Details     map[string]any
	UpdatedAt   time.Time
}

type DiagnosticPaperAssessment struct {
	CycleID string
	SHA256  string
	Payload json.RawMessage
	At      time.Time
}

type diagnosticPaperPayload struct {
	SchemaVersion int             `json:"diagnostic_paper_event_schema_version"`
	State         string          `json:"state"`
	Request       json.RawMessage `json:"request,omitempty"`
	RequestSHA256 string          `json:"request_sha256"`
	Details       map[string]any  `json:"details,omitempty"`
}

// OpenDiagnosticCycle opens the formal schedule-claim container for the
// one-time Paper diagnostic. Unlike a rehearsal Cycle, it requires a release
// that independent QA has already promoted to operational_ready.
func (s *Store) OpenDiagnosticCycle(ctx context.Context, input CycleInput) (Cycle, error) {
	if err := validCycleInput(input); err != nil {
		return Cycle{}, err
	}
	cycleID := input.ReleaseID + ":" + input.TradingDate
	tx, err := s.begin(ctx)
	if err != nil {
		return Cycle{}, err
	}
	defer rollback(tx)
	var releaseState string
	if err = tx.QueryRowContext(ctx, "SELECT state FROM releases WHERE release_id=?", input.ReleaseID).Scan(&releaseState); err != nil {
		if errors.Is(err, sql.ErrNoRows) {
			return Cycle{}, fmt.Errorf("%w: diagnostic release does not exist", ErrConflict)
		}
		return Cycle{}, err
	}
	if releaseState != "operational_ready" {
		return Cycle{}, fmt.Errorf("%w: diagnostic release is not operational ready", ErrConflict)
	}
	var state string
	err = tx.QueryRowContext(ctx, "SELECT state FROM cycles WHERE cycle_id=?", cycleID).Scan(&state)
	if err == nil {
		return Cycle{CycleID: cycleID, ReleaseID: input.ReleaseID, State: state}, tx.Commit()
	}
	if !errors.Is(err, sql.ErrNoRows) {
		return Cycle{}, err
	}
	timestamp := stamp(input.At)
	if _, err = tx.ExecContext(ctx, `INSERT INTO cycles(cycle_id,release_id,trading_date,state,runtime_mode,required_sessions_json,canary_eligible,created_at,updated_at) VALUES(?,?,?,'running','canary','["day"]',0,?,?)`, cycleID, input.ReleaseID, input.TradingDate, timestamp, timestamp); err != nil {
		return Cycle{}, fmt.Errorf("create diagnostic cycle: %w", err)
	}
	snapshot, err := rowSnapshot(ctx, tx, "SELECT * FROM cycles WHERE cycle_id=?", cycleID)
	if err != nil {
		return Cycle{}, err
	}
	if err = s.recordEvent(ctx, tx, "cycle.opened", input.ReleaseID, cycleID, "", map[string]any{"snapshot": map[string]any{"cycle": snapshot}, "purpose": "one_time_diagnostic_paper"}, input.At); err != nil {
		return Cycle{}, err
	}
	if err = tx.Commit(); err != nil {
		return Cycle{}, err
	}
	return Cycle{CycleID: cycleID, ReleaseID: input.ReleaseID, State: "running"}, nil
}

func (s *Store) SubmitDiagnosticPaper(ctx context.Context, input DiagnosticPaperSubmission) error {
	if s == nil || s.db == nil || !validIdentifier(input.CycleID) || input.At.IsZero() || !json.Valid(input.RequestJSON) {
		return fmt.Errorf("diagnostic paper submission is invalid")
	}
	requestHash := diagnosticRequestDigest(input.RequestJSON)
	tx, err := s.begin(ctx)
	if err != nil {
		return err
	}
	defer rollback(tx)
	if completed, checkErr := diagnosticCompletionExists(ctx, tx); checkErr != nil {
		return checkErr
	} else if completed {
		return ErrDiagnosticPaperExpired
	}
	existingCycle, existingHash, exists, lookupErr := activeDiagnosticSubmission(ctx, tx)
	if lookupErr != nil {
		return lookupErr
	}
	if exists {
		if existingCycle == input.CycleID && existingHash == requestHash {
			return tx.Commit()
		}
		return ErrConflict
	}
	payload := map[string]any{
		"diagnostic_paper_event_schema_version": 1,
		"state":                                 DiagnosticPaperSubmitted,
		"request":                               json.RawMessage(append([]byte(nil), input.RequestJSON...)),
		"request_sha256":                        requestHash,
	}
	if err = s.recordEvent(ctx, tx, diagnosticPaperEventType, "", input.CycleID, "", payload, input.At); err != nil {
		return err
	}
	return tx.Commit()
}

func terminalDiagnosticSchedule(ctx context.Context, store *Store, tx *sql.Tx, diagnosticCycleID string, request []byte, at time.Time) error {
	var binding struct {
		SchemaVersion        int    `json:"diagnostic_paper_schema_version"`
		OperationalReleaseID string `json:"operational_release_id"`
	}
	if json.Unmarshal(request, &binding) != nil || binding.SchemaVersion != 2 || !validIdentifier(binding.OperationalReleaseID) || len(diagnosticCycleID) != len("diagnostic-20060102") {
		return nil // historical schema-1 evidence keeps its original semantics
	}
	date, err := time.Parse("20060102", diagnosticCycleID[len("diagnostic-"):])
	if err != nil {
		return ErrConflict
	}
	cycleID := binding.OperationalReleaseID + ":" + date.Format(time.DateOnly)
	const scheduleID = "one-time-aws-diagnostic-paper"
	var state, leaseUntil string
	var attempt int
	if err = tx.QueryRowContext(ctx, `SELECT state,attempt,lease_until FROM schedule_runs WHERE release_id=? AND cycle_id=? AND schedule_id=? ORDER BY attempt DESC LIMIT 1`, binding.OperationalReleaseID, cycleID, scheduleID).Scan(&state, &attempt, &leaseUntil); err != nil {
		return fmt.Errorf("%w: diagnostic schedule claim missing", ErrConflict)
	}
	if state != "claimed" && state != "running" {
		return fmt.Errorf("%w: diagnostic schedule is not active", ErrConflict)
	}
	leaseTime, err := parseDBTime("lease_until", leaseUntil)
	if err != nil {
		return err
	}
	late := leaseTime.Before(at)
	if _, err = tx.ExecContext(ctx, `UPDATE schedule_runs SET state='terminal',terminal_at=?,late=?,outcome='completed_transaction_safe_edge_unknown',transaction_state='flat_reconciled',governance_state='async_completed',updated_at=? WHERE release_id=? AND cycle_id=? AND schedule_id=? AND attempt=?`, stamp(at), boolInt(late), stamp(at), binding.OperationalReleaseID, cycleID, scheduleID, attempt); err != nil {
		return err
	}
	snapshot, err := scheduleSnapshot(ctx, tx, cycleID, scheduleID, attempt)
	if err != nil {
		return err
	}
	return store.recordEvent(ctx, tx, "schedule.terminal", binding.OperationalReleaseID, cycleID, scheduleID, map[string]any{"snapshot": map[string]any{"schedule": snapshot}, "diagnostic_cycle_id": diagnosticCycleID}, at)
}

func (s *Store) DiagnosticPaperExpired(ctx context.Context) (bool, error) {
	if s == nil || s.db == nil {
		return false, fmt.Errorf("diagnostic paper store is unavailable")
	}
	tx, err := s.begin(ctx)
	if err != nil {
		return false, err
	}
	defer rollback(tx)
	return diagnosticCompletionExists(ctx, tx)
}

func (s *Store) RecordDiagnosticPaperAssessment(ctx context.Context, assessment DiagnosticPaperAssessment) error {
	if s == nil || s.db == nil || !validIdentifier(assessment.CycleID) || assessment.At.IsZero() || !json.Valid(assessment.Payload) || assessment.SHA256 != diagnosticRequestDigest(assessment.Payload) {
		return fmt.Errorf("diagnostic paper assessment is invalid")
	}
	tx, err := s.begin(ctx)
	if err != nil {
		return err
	}
	defer rollback(tx)
	if completed, checkErr := diagnosticCompletionExists(ctx, tx); checkErr != nil {
		return checkErr
	} else if completed {
		return ErrDiagnosticPaperExpired
	}
	var prior string
	err = tx.QueryRowContext(ctx, "SELECT payload_json FROM runtime_events WHERE event_type=? AND cycle_id=? ORDER BY event_sequence DESC LIMIT 1", diagnosticPaperAssessmentEventType, assessment.CycleID).Scan(&prior)
	if err == nil {
		var existing map[string]any
		if json.Unmarshal([]byte(prior), &existing) == nil && existing["sha256"] == assessment.SHA256 {
			return tx.Commit()
		}
	} else if !errors.Is(err, sql.ErrNoRows) {
		return err
	}
	payload := map[string]any{"diagnostic_paper_assessment_schema_version": 1, "sha256": assessment.SHA256, "assessment": json.RawMessage(append([]byte(nil), assessment.Payload...))}
	if err = s.recordEvent(ctx, tx, diagnosticPaperAssessmentEventType, "", assessment.CycleID, "", payload, assessment.At); err != nil {
		return err
	}
	return tx.Commit()
}

func (s *Store) LatestDiagnosticPaperAssessment(ctx context.Context, cycleID string) (DiagnosticPaperAssessment, error) {
	if s == nil || s.db == nil || !validIdentifier(cycleID) {
		return DiagnosticPaperAssessment{}, ErrNoPendingDiagnosticPaper
	}
	var raw, created string
	err := s.db.QueryRowContext(ctx, "SELECT payload_json,created_at FROM runtime_events WHERE event_type=? AND cycle_id=? ORDER BY event_sequence DESC LIMIT 1", diagnosticPaperAssessmentEventType, cycleID).Scan(&raw, &created)
	if errors.Is(err, sql.ErrNoRows) {
		return DiagnosticPaperAssessment{}, ErrNoPendingDiagnosticPaper
	}
	if err != nil {
		return DiagnosticPaperAssessment{}, err
	}
	var payload struct {
		SchemaVersion int             `json:"diagnostic_paper_assessment_schema_version"`
		SHA256        string          `json:"sha256"`
		Assessment    json.RawMessage `json:"assessment"`
	}
	if err = json.Unmarshal([]byte(raw), &payload); err != nil || payload.SchemaVersion != 1 || payload.SHA256 != diagnosticRequestDigest(payload.Assessment) {
		return DiagnosticPaperAssessment{}, ErrConflict
	}
	at, err := time.Parse(time.RFC3339Nano, created)
	if err != nil {
		return DiagnosticPaperAssessment{}, err
	}
	return DiagnosticPaperAssessment{CycleID: cycleID, SHA256: payload.SHA256, Payload: payload.Assessment, At: at}, nil
}

func (s *Store) RecordDiagnosticPaperState(ctx context.Context, input DiagnosticPaperStateChange) error {
	if s == nil || s.db == nil || !validIdentifier(input.CycleID) || input.At.IsZero() || !validDiagnosticPaperState(input.State) {
		return fmt.Errorf("diagnostic paper state change is invalid")
	}
	if input.State == DiagnosticPaperCompleted {
		position, positionOK := integerDetail(input.Details, "position")
		reconciled, reconciledOK := input.Details["reconciled"].(bool)
		reviewPresent, reviewOK := input.Details["review_present"].(bool)
		if !positionOK || position != 0 || !reconciledOK || !reconciled || !reviewOK || !reviewPresent || input.Details["execution_integrity"] != "passed" || input.Details["edge_qualification"] != "UNKNOWN" {
			return fmt.Errorf("diagnostic paper completion requires verified flat reconciliation")
		}
	}
	tx, err := s.begin(ctx)
	if err != nil {
		return err
	}
	defer rollback(tx)
	request, requestHash, exists, err := diagnosticSubmission(ctx, tx, input.CycleID)
	if err != nil {
		return err
	}
	if !exists {
		return ErrNoPendingDiagnosticPaper
	}
	latest, err := latestDiagnosticState(ctx, tx, input.CycleID)
	if err != nil {
		return err
	}
	if latest.State == DiagnosticPaperCompleted {
		if input.State == DiagnosticPaperCompleted && equalDiagnosticDetails(latest.Details, input.Details) {
			return tx.Commit()
		}
		return ErrDiagnosticPaperExpired
	}
	if input.State == DiagnosticPaperCompleted {
		verified, verifyErr := diagnosticRoundTripVerified(ctx, tx, input.CycleID)
		if verifyErr != nil {
			return verifyErr
		}
		if !verified {
			return fmt.Errorf("diagnostic paper completion requires verified entry and exit evidence")
		}
	}
	payload := map[string]any{
		"diagnostic_paper_event_schema_version": 1,
		"state":                                 input.State,
		"request":                               json.RawMessage(request),
		"request_sha256":                        requestHash,
		"details":                               input.Details,
	}
	if err = s.recordEvent(ctx, tx, diagnosticPaperEventType, "", input.CycleID, "", payload, input.At); err != nil {
		return err
	}
	if input.State == DiagnosticPaperCompleted {
		if err = terminalDiagnosticSchedule(ctx, s, tx, input.CycleID, request, input.At); err != nil {
			return err
		}
	}
	return tx.Commit()
}

func diagnosticRoundTripVerified(ctx context.Context, tx *sql.Tx, cycleID string) (bool, error) {
	rows, err := tx.QueryContext(ctx, "SELECT payload_json FROM runtime_events WHERE event_type=? AND cycle_id=? ORDER BY event_sequence", diagnosticPaperEventType, cycleID)
	if err != nil {
		return false, err
	}
	defer rows.Close()
	stage := 0
	for rows.Next() {
		var raw string
		if err = rows.Scan(&raw); err != nil {
			return false, err
		}
		var payload diagnosticPaperPayload
		if json.Unmarshal([]byte(raw), &payload) != nil {
			return false, ErrConflict
		}
		switch payload.State {
		case DiagnosticPaperSubmitted:
			if stage == 0 {
				stage = 1
			}
		case DiagnosticPaperRiskApproved:
			if stage == 1 {
				stage = 2
			}
		case DiagnosticPaperEntrySubmitted:
			if stage == 2 && payload.Details["client_order_id"] == cycleID+"-entry" {
				stage = 3
			}
		case DiagnosticPaperEntryReconciled:
			if stage == 3 && verifiedDiagnosticOrderDetails(payload.Details, cycleID+"-entry") {
				stage = 4
			}
		case DiagnosticPaperExitSubmitted:
			if stage == 4 && payload.Details["client_order_id"] == cycleID+"-exit" {
				stage = 5
			}
		case DiagnosticPaperExitReconciled:
			if stage == 5 && verifiedDiagnosticOrderDetails(payload.Details, cycleID+"-exit") {
				stage = 6
			}
		}
	}
	return stage == 6, rows.Err()
}

func verifiedDiagnosticOrderDetails(details map[string]any, expectedID string) bool {
	external, ok := details["external_verified"].(bool)
	requestSHA, requestOK := details["request_sha256"].(string)
	eventSHA, eventOK := details["last_event_sha256"].(string)
	return details["client_order_id"] == expectedID && ok && external && requestOK && sha256Pattern.MatchString(requestSHA) && eventOK && sha256Pattern.MatchString(eventSHA)
}

func (s *Store) PendingDiagnosticPaper(ctx context.Context) (DiagnosticPaperWork, error) {
	if s == nil || s.db == nil {
		return DiagnosticPaperWork{}, ErrNoPendingDiagnosticPaper
	}
	tx, err := s.begin(ctx)
	if err != nil {
		return DiagnosticPaperWork{}, err
	}
	defer rollback(tx)
	cycleID, _, exists, err := activeDiagnosticSubmission(ctx, tx)
	if err != nil {
		return DiagnosticPaperWork{}, err
	}
	if !exists {
		return DiagnosticPaperWork{}, ErrNoPendingDiagnosticPaper
	}
	work, err := latestDiagnosticState(ctx, tx, cycleID)
	if err != nil {
		return DiagnosticPaperWork{}, err
	}
	if work.State == DiagnosticPaperCompleted {
		return DiagnosticPaperWork{}, ErrNoPendingDiagnosticPaper
	}
	return work, nil
}

func (s *Store) DiagnosticPaperStatus(ctx context.Context, cycleID string) (DiagnosticPaperWork, error) {
	if s == nil || s.db == nil || !validIdentifier(cycleID) {
		return DiagnosticPaperWork{}, ErrNoPendingDiagnosticPaper
	}
	tx, err := s.begin(ctx)
	if err != nil {
		return DiagnosticPaperWork{}, err
	}
	defer rollback(tx)
	work, err := latestDiagnosticState(ctx, tx, cycleID)
	if errors.Is(err, sql.ErrNoRows) {
		return DiagnosticPaperWork{}, ErrNoPendingDiagnosticPaper
	}
	return work, err
}

func diagnosticSubmission(ctx context.Context, tx *sql.Tx, cycleID string) ([]byte, string, bool, error) {
	var raw string
	err := tx.QueryRowContext(ctx, "SELECT payload_json FROM runtime_events WHERE event_type=? AND cycle_id=? ORDER BY event_sequence LIMIT 1", diagnosticPaperEventType, cycleID).Scan(&raw)
	if errors.Is(err, sql.ErrNoRows) {
		return nil, "", false, nil
	}
	if err != nil {
		return nil, "", false, err
	}
	var payload diagnosticPaperPayload
	if err = json.Unmarshal([]byte(raw), &payload); err != nil || payload.State != DiagnosticPaperSubmitted || !json.Valid(payload.Request) || payload.RequestSHA256 != diagnosticRequestDigest(payload.Request) {
		return nil, "", false, ErrConflict
	}
	return append([]byte(nil), payload.Request...), payload.RequestSHA256, true, nil
}

func activeDiagnosticSubmission(ctx context.Context, tx *sql.Tx) (string, string, bool, error) {
	rows, err := tx.QueryContext(ctx, "SELECT DISTINCT cycle_id FROM runtime_events WHERE event_type=? AND cycle_id IS NOT NULL", diagnosticPaperEventType)
	if err != nil {
		return "", "", false, err
	}
	var cycleIDs []string
	for rows.Next() {
		var cycleID string
		if err = rows.Scan(&cycleID); err != nil {
			rows.Close()
			return "", "", false, err
		}
		cycleIDs = append(cycleIDs, cycleID)
	}
	if err = rows.Err(); err != nil {
		rows.Close()
		return "", "", false, err
	}
	if err = rows.Close(); err != nil {
		return "", "", false, err
	}
	for _, cycleID := range cycleIDs {
		work, stateErr := latestDiagnosticState(ctx, tx, cycleID)
		if stateErr != nil {
			return "", "", false, stateErr
		}
		if work.State != DiagnosticPaperCompleted {
			return cycleID, diagnosticRequestDigest(work.RequestJSON), true, nil
		}
	}
	return "", "", false, nil
}

func latestDiagnosticState(ctx context.Context, tx *sql.Tx, cycleID string) (DiagnosticPaperWork, error) {
	var raw, created string
	err := tx.QueryRowContext(ctx, "SELECT payload_json,created_at FROM runtime_events WHERE event_type=? AND cycle_id=? ORDER BY event_sequence DESC LIMIT 1", diagnosticPaperEventType, cycleID).Scan(&raw, &created)
	if err != nil {
		return DiagnosticPaperWork{}, err
	}
	var payload diagnosticPaperPayload
	if err = json.Unmarshal([]byte(raw), &payload); err != nil || payload.SchemaVersion != 1 || !json.Valid(payload.Request) || payload.RequestSHA256 != diagnosticRequestDigest(payload.Request) || !validDiagnosticPaperState(payload.State) {
		return DiagnosticPaperWork{}, ErrConflict
	}
	at, err := time.Parse(time.RFC3339Nano, created)
	if err != nil {
		return DiagnosticPaperWork{}, err
	}
	return DiagnosticPaperWork{CycleID: cycleID, RequestJSON: append([]byte(nil), payload.Request...), State: payload.State, Details: payload.Details, UpdatedAt: at}, nil
}

func diagnosticCompletionExists(ctx context.Context, tx *sql.Tx) (bool, error) {
	rows, err := tx.QueryContext(ctx, "SELECT payload_json FROM runtime_events WHERE event_type=? ORDER BY event_sequence", diagnosticPaperEventType)
	if err != nil {
		return false, err
	}
	defer rows.Close()
	for rows.Next() {
		var raw string
		if err = rows.Scan(&raw); err != nil {
			return false, err
		}
		var payload diagnosticPaperPayload
		if json.Unmarshal([]byte(raw), &payload) == nil && payload.State == DiagnosticPaperCompleted {
			return true, nil
		}
	}
	return false, rows.Err()
}

func validDiagnosticPaperState(state string) bool {
	switch state {
	case DiagnosticPaperSubmitted, DiagnosticPaperRiskApproved, DiagnosticPaperEntrySubmitted, DiagnosticPaperEntryReconciled, DiagnosticPaperExitSubmitted, DiagnosticPaperExitReconciled, DiagnosticPaperCompleted, DiagnosticPaperFailedClosed:
		return true
	default:
		return false
	}
}

func diagnosticRequestDigest(raw []byte) string {
	sum := sha256.Sum256(raw)
	return hex.EncodeToString(sum[:])
}

func integerDetail(details map[string]any, key string) (int64, bool) {
	value, ok := details[key]
	if !ok {
		return 0, false
	}
	switch typed := value.(type) {
	case int:
		return int64(typed), true
	case int64:
		return typed, true
	case float64:
		return int64(typed), typed == float64(int64(typed))
	default:
		return 0, false
	}
}

func equalDiagnosticDetails(left, right map[string]any) bool {
	leftJSON, leftErr := canonicalJSON(left)
	rightJSON, rightErr := canonicalJSON(right)
	return leftErr == nil && rightErr == nil && string(leftJSON) == string(rightJSON)
}
