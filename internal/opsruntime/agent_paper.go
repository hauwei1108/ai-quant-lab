package opsruntime

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
)

const agentPaperStateEventType = "paper.agent_session.state"
const agentPaperDayResultEventType = "paper.agent_session.day_result"
const agentPaperNotificationEventType = "paper.operating_day.notification_delivered"

type AgentPaperStateInput struct {
	ReleaseID string
	CycleID   string
	State     string
	Details   map[string]any
	At        time.Time
}

type AgentPaperDayResultInput struct {
	ReleaseID string
	CycleID   string
	Result    agentpaper.DayResult
	At        time.Time
}

type AgentPaperControlStatus struct {
	ReleaseID          string          `json:"release_id"`
	ReleaseState       string          `json:"release_state"`
	DayResultCount     int             `json:"day_result_count"`
	IntegrityValid     bool            `json:"integrity_valid"`
	EventCount         int             `json:"event_count"`
	PendingArtifacts   int             `json:"pending_artifacts"`
	ControlChecks      map[string]bool `json:"control_checks,omitempty"`
	ControlTraceSHA256 string          `json:"control_trace_sha256,omitempty"`
}

type AgentPaperStateRecord struct {
	State   string         `json:"state"`
	At      time.Time      `json:"at"`
	Details map[string]any `json:"details,omitempty"`
}

func (s *Store) AgentPaperNotificationDelivered(ctx context.Context, key string) (bool, error) {
	if s == nil || s.db == nil || !validIdentifier(key) {
		return false, fmt.Errorf("agent Paper notification key is invalid")
	}
	var count int
	if err := s.db.QueryRowContext(ctx, `SELECT COUNT(1) FROM runtime_events WHERE event_type=? AND schedule_id=?`, agentPaperNotificationEventType, key).Scan(&count); err != nil {
		return false, err
	}
	return count > 0, nil
}

func (s *Store) RecordAgentPaperNotificationDelivered(ctx context.Context, key string, at time.Time) (bool, error) {
	if s == nil || s.db == nil || !validIdentifier(key) || at.IsZero() {
		return false, fmt.Errorf("agent Paper notification delivery is invalid")
	}
	tx, err := s.begin(ctx)
	if err != nil {
		return false, err
	}
	defer rollback(tx)
	var count int
	if err = tx.QueryRowContext(ctx, `SELECT COUNT(1) FROM runtime_events WHERE event_type=? AND schedule_id=?`, agentPaperNotificationEventType, key).Scan(&count); err != nil {
		return false, err
	}
	if count > 0 {
		return true, tx.Commit()
	}
	if err = s.recordEvent(ctx, tx, agentPaperNotificationEventType, "", "", key, map[string]any{"agent_paper_notification_schema_version": 1, "delivery": "local_recorded"}, at); err != nil {
		return false, err
	}
	return false, tx.Commit()
}

func (s *Store) AgentPaperStates(ctx context.Context, releaseID, tradingDate string) ([]AgentPaperStateRecord, error) {
	if s == nil || s.db == nil || !validIdentifier(releaseID) {
		return nil, fmt.Errorf("agent Paper release is invalid")
	}
	parsedDate, err := time.Parse(time.DateOnly, tradingDate)
	if err != nil || parsedDate.Format(time.DateOnly) != tradingDate {
		return nil, fmt.Errorf("agent Paper trading date is invalid")
	}
	rows, err := s.db.QueryContext(ctx, `SELECT payload_json,created_at FROM runtime_events WHERE event_type=? AND release_id=? AND created_at LIKE ? ORDER BY event_sequence`, agentPaperStateEventType, releaseID, tradingDate+"%")
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	states := []AgentPaperStateRecord{}
	for rows.Next() {
		var raw, created string
		if err = rows.Scan(&raw, &created); err != nil {
			return nil, err
		}
		var payload struct {
			SchemaVersion int            `json:"agent_paper_state_schema_version"`
			State         string         `json:"state"`
			Details       map[string]any `json:"details"`
		}
		at, timeErr := time.Parse("2006-01-02T15:04:05.999999Z07:00", created)
		if json.Unmarshal([]byte(raw), &payload) != nil || payload.SchemaVersion != 1 || !validIdentifier(payload.State) || timeErr != nil {
			return nil, ErrConflict
		}
		states = append(states, AgentPaperStateRecord{State: payload.State, At: at, Details: payload.Details})
	}
	return states, rows.Err()
}

// OpenAgentPaperCycle creates the formal schedule container only after
// independent QA admitted the exact release to canary (or later).
func (s *Store) OpenAgentPaperCycle(ctx context.Context, input CycleInput) (Cycle, error) {
	if err := validCycleInput(input); err != nil {
		return Cycle{}, err
	}
	cycleID := input.ReleaseID + ":" + input.TradingDate
	tx, err := s.begin(ctx)
	if err != nil {
		return Cycle{}, err
	}
	defer rollback(tx)
	if err = requireAgentPaperRelease(ctx, tx, input.ReleaseID, false); err != nil {
		return Cycle{}, err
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
		return Cycle{}, fmt.Errorf("create Agent Paper cycle: %w", err)
	}
	snapshot, err := rowSnapshot(ctx, tx, "SELECT * FROM cycles WHERE cycle_id=?", cycleID)
	if err != nil {
		return Cycle{}, err
	}
	if err = s.recordEvent(ctx, tx, "cycle.opened", input.ReleaseID, cycleID, "", map[string]any{"snapshot": map[string]any{"cycle": snapshot}, "purpose": "agent_directed_daily_paper"}, input.At); err != nil {
		return Cycle{}, err
	}
	if err = tx.Commit(); err != nil {
		return Cycle{}, err
	}
	return Cycle{CycleID: cycleID, ReleaseID: input.ReleaseID, State: "running"}, nil
}

func (s *Store) RecordAgentPaperState(ctx context.Context, input AgentPaperStateInput) error {
	if s == nil || s.db == nil || !validIdentifier(input.ReleaseID) || !validIdentifier(input.CycleID) || !validIdentifier(input.State) || input.At.IsZero() || input.Details == nil {
		return fmt.Errorf("agent Paper state is invalid")
	}
	tx, err := s.begin(ctx)
	if err != nil {
		return err
	}
	defer rollback(tx)
	if err = requireAgentPaperRelease(ctx, tx, input.ReleaseID, false); err != nil {
		return err
	}
	payload := map[string]any{"agent_paper_state_schema_version": 1, "state": input.State, "details": input.Details}
	if err = s.recordEvent(ctx, tx, agentPaperStateEventType, input.ReleaseID, input.CycleID, "", payload, input.At); err != nil {
		return err
	}
	return tx.Commit()
}

func (s *Store) RecordAgentPaperDayResult(ctx context.Context, input AgentPaperDayResultInput) error {
	if s == nil || s.db == nil || !validIdentifier(input.ReleaseID) || !validIdentifier(input.CycleID) || input.At.IsZero() || input.Result.TradingDate == "" || input.Result.FillCount < 0 {
		return fmt.Errorf("agent Paper day result is invalid")
	}
	tx, err := s.begin(ctx)
	if err != nil {
		return err
	}
	defer rollback(tx)
	if err = requireAgentPaperRelease(ctx, tx, input.ReleaseID, false); err != nil {
		return err
	}
	payload := map[string]any{"agent_paper_day_result_schema_version": 1, "result": input.Result}
	raw, err := canonicalJSON(payload)
	if err != nil {
		return err
	}
	var existing string
	err = tx.QueryRowContext(ctx, `SELECT payload_json FROM runtime_events WHERE event_type=? AND release_id=? AND cycle_id=? ORDER BY event_sequence DESC LIMIT 1`, agentPaperDayResultEventType, input.ReleaseID, input.CycleID).Scan(&existing)
	if err == nil {
		if existing == string(raw) {
			return tx.Commit()
		}
		return ErrConflict
	}
	if !errors.Is(err, sql.ErrNoRows) {
		return err
	}
	if err = s.recordEvent(ctx, tx, agentPaperDayResultEventType, input.ReleaseID, input.CycleID, "", payload, input.At); err != nil {
		return err
	}
	return tx.Commit()
}

func (s *Store) AgentPaperDayResults(ctx context.Context, releaseID string) ([]agentpaper.DayResult, error) {
	if s == nil || s.db == nil || !validIdentifier(releaseID) {
		return nil, fmt.Errorf("agent Paper release is invalid")
	}
	rows, err := s.db.QueryContext(ctx, `SELECT payload_json FROM runtime_events WHERE event_type=? AND release_id=? ORDER BY event_sequence`, agentPaperDayResultEventType, releaseID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	results := []agentpaper.DayResult{}
	for rows.Next() {
		var raw string
		if err = rows.Scan(&raw); err != nil {
			return nil, err
		}
		var payload struct {
			SchemaVersion int                  `json:"agent_paper_day_result_schema_version"`
			Result        agentpaper.DayResult `json:"result"`
		}
		if json.Unmarshal([]byte(raw), &payload) != nil || payload.SchemaVersion != 1 {
			return nil, ErrConflict
		}
		results = append(results, payload.Result)
	}
	return results, rows.Err()
}

func (s *Store) AgentPaperControlStatus(ctx context.Context, releaseID string) (AgentPaperControlStatus, error) {
	if s == nil || s.db == nil || !validIdentifier(releaseID) {
		return AgentPaperControlStatus{}, fmt.Errorf("agent Paper release is invalid")
	}
	var state string
	if err := s.db.QueryRowContext(ctx, "SELECT state FROM releases WHERE release_id=?", releaseID).Scan(&state); err != nil {
		return AgentPaperControlStatus{}, fmt.Errorf("%w: agent Paper release unavailable", ErrConflict)
	}
	if state != "frozen" && state != "canary" && state != "operational_ready" {
		return AgentPaperControlStatus{}, fmt.Errorf("%w: agent Paper release is not control eligible", ErrConflict)
	}
	var dayResults int
	if err := s.db.QueryRowContext(ctx, "SELECT COUNT(1) FROM runtime_events WHERE event_type=? AND release_id=?", agentPaperDayResultEventType, releaseID).Scan(&dayResults); err != nil {
		return AgentPaperControlStatus{}, err
	}
	recovery, err := s.Recover(ctx)
	if err != nil {
		return AgentPaperControlStatus{}, err
	}
	return AgentPaperControlStatus{ReleaseID: releaseID, ReleaseState: state, DayResultCount: dayResults, IntegrityValid: recovery.IntegrityVerified, EventCount: recovery.EventCount, PendingArtifacts: recovery.PendingArtifacts}, nil
}

func (s *Store) RecordAgentPaperControlSmoke(ctx context.Context, releaseID, contextSHA string, at time.Time) (AgentPaperControlStatus, error) {
	if s == nil || s.db == nil || !validIdentifier(releaseID) || !sha256Pattern.MatchString(contextSHA) || at.IsZero() {
		return AgentPaperControlStatus{}, fmt.Errorf("agent Paper control smoke is invalid")
	}
	existing, err := s.Recover(ctx)
	if err != nil {
		return AgentPaperControlStatus{}, err
	}
	if !existing.IntegrityVerified {
		return AgentPaperControlStatus{}, fmt.Errorf("%w: canonical event chain invalid", ErrConflict)
	}
	exercise, err := s.exerciseAgentControl(ctx, at)
	if err != nil {
		return AgentPaperControlStatus{}, fmt.Errorf("isolated control lifecycle: %w", err)
	}
	tx, err := s.begin(ctx)
	if err != nil {
		return AgentPaperControlStatus{}, err
	}
	defer rollback(tx)
	eventReleaseID := releaseID
	releaseState := ""
	if err = tx.QueryRowContext(ctx, "SELECT state FROM releases WHERE release_id=?", releaseID).Scan(&releaseState); errors.Is(err, sql.ErrNoRows) {
		releaseState = "unreleased"
		eventReleaseID = ""
	} else if err != nil {
		return AgentPaperControlStatus{}, err
	} else if releaseState != "draft" && releaseState != "frozen" && releaseState != "canary" && releaseState != "operational_ready" {
		return AgentPaperControlStatus{}, fmt.Errorf("%w: release is not Agent Paper control eligible", ErrConflict)
	}
	if err = s.recordEvent(ctx, tx, "paper.agent_control_smoke", eventReleaseID, "", "agent-paper-control-smoke", map[string]any{
		"agent_paper_control_smoke_schema_version": 2,
		"control_checks":             exercise.Checks,
		"control_trace":              exercise.Trace,
		"control_trace_sha256":       exercise.TraceSHA256,
		"execution_scope":            "isolated_control_lifecycle",
		"candidate_release_id":       releaseID,
		"task_context_sha256":        contextSHA,
		"zero_transaction_authority": true,
		"market_access":              false,
		"portfolio_access":           false,
		"risk_access":                false,
		"broker_access":              false,
		"simulation_access":          false,
		"live_effect":                "none",
	}, at); err != nil {
		return AgentPaperControlStatus{}, err
	}
	if err = tx.Commit(); err != nil {
		return AgentPaperControlStatus{}, err
	}
	if releaseState == "unreleased" || releaseState == "draft" {
		recovery, recoverErr := s.Recover(ctx)
		if recoverErr != nil {
			return AgentPaperControlStatus{}, recoverErr
		}
		if !recovery.IntegrityVerified {
			return AgentPaperControlStatus{}, ErrConflict
		}
		return AgentPaperControlStatus{ReleaseID: releaseID, ReleaseState: releaseState, IntegrityValid: recovery.IntegrityVerified, EventCount: recovery.EventCount, PendingArtifacts: recovery.PendingArtifacts, ControlChecks: exercise.Checks, ControlTraceSHA256: exercise.TraceSHA256}, nil
	}
	status, err := s.AgentPaperControlStatus(ctx, releaseID)
	if err == nil && !status.IntegrityValid {
		err = ErrConflict
	}
	status.ControlChecks, status.ControlTraceSHA256 = exercise.Checks, exercise.TraceSHA256
	return status, err
}

func requireAgentPaperRelease(ctx context.Context, tx *sql.Tx, releaseID string, allowFrozen bool) error {
	var state string
	if err := tx.QueryRowContext(ctx, "SELECT state FROM releases WHERE release_id=?", releaseID).Scan(&state); err != nil {
		return fmt.Errorf("%w: operational release unavailable", ErrConflict)
	}
	if state != "canary" && state != "operational_ready" && !(allowFrozen && state == "frozen") {
		return fmt.Errorf("%w: release is not Agent Paper eligible", ErrConflict)
	}
	return nil
}
