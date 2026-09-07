package opsruntime

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"time"
)

type controlTraceEvent struct {
	At     string `json:"at"`
	SHA256 string `json:"sha256"`
	Type   string `json:"type"`
}

type controlExercise struct {
	Checks      map[string]bool
	Trace       []controlTraceEvent
	TraceSHA256 string
}

// exerciseAgentControl uses the production lifecycle methods in a disposable
// database on the same volume. Its synthetic release never reaches the real
// store, trading schedules, DayResults, or any external Tool.
func (s *Store) exerciseAgentControl(ctx context.Context, at time.Time) (result controlExercise, err error) {
	directory, err := os.MkdirTemp(filepath.Dir(s.path), ".agent-paper-control-")
	if err != nil {
		return result, err
	}
	defer func() { err = errors.Join(err, os.RemoveAll(directory)) }()
	isolate, err := Open(ctx, OpenConfig{Path: filepath.Join(directory, "control.sqlite3")})
	if err != nil {
		return result, err
	}
	defer func() { err = errors.Join(err, isolate.Close()) }()
	const releaseID = "isolated-control-rehearsal"
	identity := digest(releaseID)
	_, err = isolate.db.ExecContext(ctx, `INSERT INTO releases(release_id,version,state,manifest_path,manifest_sha256,fingerprint,created_at,updated_at) VALUES(?,?,'frozen',?,?,?,?,?)`, releaseID, "control-only", "isolated-control-rehearsal", identity, identity, stamp(at), stamp(at))
	if err != nil {
		return result, err
	}
	result.Checks = map[string]bool{}
	cycle, err := isolate.OpenCycle(ctx, CycleInput{ReleaseID: releaseID, TradingDate: at.Format(time.DateOnly), At: at})
	if err != nil {
		return result, err
	}
	result.Checks["cycle_created"] = true
	input := ClaimInput{CycleID: cycle.CycleID, ScheduleID: "control-smoke", Claimant: "control-rehearsal", Attempt: 1, ScheduledAt: at, At: at, Lease: time.Minute}
	claim, err := isolate.Claim(ctx, input)
	if err != nil {
		return result, err
	}
	result.Checks["claim_acquired"] = true
	if _, err = isolate.Claim(ctx, input); !errors.Is(err, ErrConflict) {
		return result, fmt.Errorf("duplicate claim was not rejected: %w", err)
	}
	result.Checks["duplicate_claim_rejected"] = true
	heartbeat := HeartbeatInput{CycleID: cycle.CycleID, ScheduleID: input.ScheduleID, Token: "invalid-control-token", Attempt: 1, At: at, Lease: time.Minute}
	if _, err = isolate.Heartbeat(ctx, heartbeat); !errors.Is(err, ErrToken) {
		return result, fmt.Errorf("invalid heartbeat token was not rejected: %w", err)
	}
	result.Checks["invalid_token_rejected"] = true
	heartbeat.Token = claim.Token
	if _, err = isolate.Heartbeat(ctx, heartbeat); err != nil {
		return result, err
	}
	result.Checks["heartbeat_recorded"] = true
	terminal := TerminalInput{CycleID: cycle.CycleID, ScheduleID: input.ScheduleID, Token: claim.Token, Attempt: 1, Outcome: "control_completed", TransactionState: "no_transaction_authority", GovernanceState: "completed", At: at}
	if _, err = isolate.Terminal(ctx, terminal); err != nil {
		return result, err
	}
	result.Checks["terminal_recorded"] = true
	replayed, err := isolate.Terminal(ctx, terminal)
	if err != nil || !replayed {
		return result, fmt.Errorf("terminal replay was not idempotent: %w", err)
	}
	result.Checks["terminal_replay_idempotent"] = true
	terminal.Outcome = "conflicting_outcome"
	if _, err = isolate.Terminal(ctx, terminal); !errors.Is(err, ErrConflict) {
		return result, fmt.Errorf("conflicting terminal was not rejected: %w", err)
	}
	result.Checks["terminal_conflict_rejected"] = true
	status, err := isolate.ScheduleStatus(ctx, ScheduleStatusInput{CycleID: cycle.CycleID, ScheduleID: input.ScheduleID, At: at})
	if err != nil || status.State != "terminal" {
		return result, fmt.Errorf("terminal readback failed: %w", err)
	}
	result.Checks["terminal_readback"] = true
	recovery, err := isolate.Recover(ctx)
	if err != nil || !recovery.IntegrityVerified {
		return result, fmt.Errorf("control event chain failed: %w", err)
	}
	result.Checks["event_chain_valid"] = true
	rows, err := isolate.db.QueryContext(ctx, "SELECT event_type,created_at,event_hash FROM runtime_events ORDER BY event_sequence")
	if err != nil {
		return result, err
	}
	for rows.Next() {
		var event controlTraceEvent
		if err = rows.Scan(&event.Type, &event.At, &event.SHA256); err != nil {
			_ = rows.Close()
			return result, err
		}
		result.Trace = append(result.Trace, event)
	}
	err = errors.Join(rows.Err(), rows.Close())
	if err != nil {
		return result, err
	}
	if len(result.Trace) != recovery.EventCount || len(result.Trace) != 4 {
		return result, fmt.Errorf("control trace incomplete")
	}
	encoded, err := canonicalJSON(result.Trace)
	if err != nil {
		return result, err
	}
	result.TraceSHA256 = digest(encoded)
	return result, nil
}
