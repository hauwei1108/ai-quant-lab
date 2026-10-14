package opsruntime

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
)

// RecordDailyRehearsalInput saves receiver-validated bytes only in an empty
// rehearsal database. It creates no release, cycle, Risk or execution authority.
// The subsequent input capture can use the normal AcceptedPremarketInput reader.
func (s *Store) RecordDailyRehearsalInput(ctx context.Context, source *Store, value AcceptedDailyDecision, at time.Time) error {
	var decision agentpaper.Decision
	var input agentpaper.InputSnapshot
	var proposal agentpaper.DailyProposal
	if s == nil || source == nil || s.db == nil || source.db == nil || s == source || s.path == source.path || at.IsZero() || len(value.DecisionBytes) > 32*1024 || len(value.InputBytes) > 128*1024 || len(value.ProposalBytes) > 32*1024 || json.Unmarshal(value.DecisionBytes, &decision) != nil || json.Unmarshal(value.InputBytes, &input) != nil ||
		input.SchemaVersion != 3 || input.Phase != agentpaper.PhasePremarket || decision.Phase != input.Phase ||
		decision.TradingDate != input.TradingDate || decision.Binding.OperationalReleaseID != input.OperationalReleaseID ||
		!validIdentifier(input.OperationalReleaseID) || !input.Simulation || !decision.Simulation || input.LiveEffect != "none" || decision.LiveEffect != "none" {
		return ErrConflict
	}
	digest := sha256.Sum256(value.InputBytes)
	if decision.Binding.InputSnapshotSHA256 != hex.EncodeToString(digest[:]) || decision.Binding.TaskContextSHA256 != input.TaskContextSHA256 ||
		json.Unmarshal(value.ProposalBytes, &proposal) != nil || proposal.Validate(input, hex.EncodeToString(digest[:])) != nil {
		return ErrConflict
	}
	key, err := dailyPhaseKey(input.TradingDate, input.Phase)
	if err != nil {
		return err
	}
	tx, err := s.begin(ctx)
	if err != nil {
		return err
	}
	defer rollback(tx)
	for _, table := range []string{"releases", "runtime_events", "cycles", "schedule_runs"} {
		var count int
		if err = tx.QueryRowContext(ctx, "SELECT count(*) FROM "+table).Scan(&count); err != nil || count != 0 {
			return ErrConflict
		}
	}
	// Capture also reads the choice source and referenced observation proofs.
	// Copy only those read models; never copy releases or execution authority.
	choice, err := source.DailySelectionSource(ctx, input.TradingDate)
	if err != nil || choice != input.Selection {
		return ErrConflict
	}
	if err = s.recordEvent(ctx, tx, dailySourceEvent, input.OperationalReleaseID, "", key, map[string]any{"source": choice, "trading_date": input.TradingDate}, at); err != nil {
		return err
	}
	seen := map[agentpaper.PaperObservation]bool{}
	for _, candidate := range input.Candidates {
		proof := candidate.PaperObservation
		if proof == (agentpaper.PaperObservation{}) || seen[proof] {
			continue
		}
		seen[proof] = true
		rows, readErr := source.db.QueryContext(ctx, "SELECT event_type,payload_json,created_at FROM runtime_events WHERE release_id=? AND cycle_id=? AND event_type IN (?,?) ORDER BY event_sequence", proof.ReleaseID, proof.CycleID, agentPaperStateEventType, agentPaperDayResultEventType)
		if readErr != nil {
			return readErr
		}
		for rows.Next() {
			var kind, raw, stamp string
			var payload map[string]any
			if readErr = rows.Scan(&kind, &raw, &stamp); readErr == nil {
				readErr = json.Unmarshal([]byte(raw), &payload)
			}
			when, timeErr := time.Parse(time.RFC3339Nano, stamp)
			if readErr != nil || timeErr != nil {
				rows.Close()
				return ErrConflict
			}
			if readErr = s.recordEvent(ctx, tx, kind, proof.ReleaseID, proof.CycleID, "", payload, when); readErr != nil {
				rows.Close()
				return readErr
			}
		}
		readErr = rows.Err()
		rows.Close()
		if readErr != nil {
			return readErr
		}
	}
	payload := map[string]any{"input_bytes": value.InputBytes, "decision_bytes": value.DecisionBytes, "proposal_bytes": value.ProposalBytes}
	if err = s.recordEvent(ctx, tx, dailyDecisionEvent, input.OperationalReleaseID, decision.CycleID, key, payload, at); err != nil {
		return err
	}
	return tx.Commit()
}
