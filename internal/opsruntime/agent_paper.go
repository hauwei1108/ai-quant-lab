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

// OpenAgentPaperCycle creates the formal schedule container only after
// independent QA promoted the exact release to operational_ready.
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
	if err = requireOperationalRelease(ctx, tx, input.ReleaseID); err != nil {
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
	if err = requireOperationalRelease(ctx, tx, input.ReleaseID); err != nil {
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
	if err = requireOperationalRelease(ctx, tx, input.ReleaseID); err != nil {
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

func requireOperationalRelease(ctx context.Context, tx *sql.Tx, releaseID string) error {
	var state string
	if err := tx.QueryRowContext(ctx, "SELECT state FROM releases WHERE release_id=?", releaseID).Scan(&state); err != nil {
		return fmt.Errorf("%w: operational release unavailable", ErrConflict)
	}
	if state != "operational_ready" {
		return fmt.Errorf("%w: release is not operational ready", ErrConflict)
	}
	return nil
}
