package opsruntime

import (
	"bytes"
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"reflect"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
)

const dailyDecisionEvent = "paper.daily_decision.accepted"
const dailySourceEvent = "paper.daily_selection.requested"
const dailyRegimeShadowEvent = "paper.regime_shadow.observed"

var ErrPaperObservationRequired = errors.New("completed Paper observation is required")

// AcceptedDailyDecision keeps the exact input/decision bytes in the existing
// append-only journal. Restart can restore transport files without asking the
// chooser again or altering the original hashes.
type AcceptedDailyDecision struct {
	DecisionBytes    []byte                               `json:"decision_bytes"`
	InputBytes       []byte                               `json:"input_bytes"`
	ProposalBytes    []byte                               `json:"proposal_bytes,omitempty"`
	ReviewPlan       agentpaper.DailyReviewPlan           `json:"review_plan"`
	SignalEvaluation *agentpaper.SignalEvaluationEvidence `json:"signal_evaluation,omitempty"`
}

type DailyRegimeShadowObservation struct {
	SchemaVersion        int    `json:"regime_shadow_observation_schema_version"`
	Status               string `json:"status"`
	Reason               string `json:"reason,omitempty"`
	TradingDate          string `json:"trading_date"`
	SourceProduct        string `json:"source_product"`
	SourceAsOf           string `json:"source_as_of,omitempty"`
	SpecID               string `json:"spec_id"`
	SpecVersion          string `json:"spec_version"`
	SpecSHA256           string `json:"spec_sha256"`
	Direction            string `json:"direction,omitempty"`
	Volatility           string `json:"volatility,omitempty"`
	EvidenceSHA256       string `json:"evidence_sha256,omitempty"`
	ActiveRegimeObserved bool   `json:"active_regime_observed"`
	ActiveDirection      string `json:"active_direction,omitempty"`
	ActiveVolatility     string `json:"active_volatility,omitempty"`
	DirectionMatch       *bool  `json:"direction_match,omitempty"`
	VolatilityMatch      *bool  `json:"volatility_match,omitempty"`
	SelectorEffect       string `json:"selector_effect"`
	PaperEffect          string `json:"paper_effect"`
	LiveEffect           string `json:"live_effect"`
}

func (s *Store) RecordDailyRegimeShadow(ctx context.Context, day string, proposalBytes, observationBytes []byte, at time.Time) (bool, error) {
	decisionKey, err := dailyPhaseKey(day, agentpaper.PhasePremarket)
	if s == nil || s.db == nil || err != nil || at.IsZero() || len(proposalBytes) == 0 || len(proposalBytes) > 32*1024 || len(observationBytes) == 0 || len(observationBytes) > 32*1024 {
		return false, ErrConflict
	}
	var proposal agentpaper.DailyProposal
	if json.Unmarshal(proposalBytes, &proposal) != nil || proposal.SchemaVersion != 1 || proposal.TradingDate != day || proposal.Phase != agentpaper.PhasePremarket {
		return false, ErrConflict
	}
	var observation DailyRegimeShadowObservation
	decoder := json.NewDecoder(bytes.NewReader(observationBytes))
	decoder.DisallowUnknownFields()
	var trailing any
	if decoder.Decode(&observation) != nil || decoder.Decode(&trailing) != io.EOF || observation.SchemaVersion != 1 || observation.TradingDate != day || observation.Status != "observed" && observation.Status != "not_observed" || observation.SourceProduct != "TX" || observation.SelectorEffect != "none" || observation.PaperEffect != "none" || observation.LiveEffect != "none" {
		return false, ErrConflict
	}
	if observation.Status == "observed" && (observation.SpecID != "tmf-daily-tx-source-two-dimensional" || observation.SpecVersion != "3.0.0" || !sha256Pattern.MatchString(observation.SpecSHA256) || !validShadowDate(observation.SourceAsOf) || observation.Direction != "Bull" && observation.Direction != "Bear" && observation.Direction != "Sideway" || observation.Volatility != "Low" && observation.Volatility != "Normal" && observation.Volatility != "High" || !sha256Pattern.MatchString(observation.EvidenceSHA256)) || observation.Status == "not_observed" && (observation.Reason == "" || observation.SpecID != "" && observation.SpecID != "tmf-daily-tx-source-two-dimensional" || observation.SpecVersion != "" && observation.SpecVersion != "3.0.0" || observation.SpecSHA256 != "" && !sha256Pattern.MatchString(observation.SpecSHA256)) {
		return false, ErrConflict
	}
	payload := map[string]any{"proposal_sha256": digestBytes(proposalBytes), "observation": observation}
	payloadJSON, err := canonicalJSON(payload)
	if err != nil {
		return false, err
	}
	tx, err := s.begin(ctx)
	if err != nil {
		return false, err
	}
	defer rollback(tx)
	var releaseID, acceptedRaw string
	if err = tx.QueryRowContext(ctx, "SELECT release_id,payload_json FROM runtime_events WHERE event_type=? AND schedule_id=? ORDER BY event_sequence LIMIT 1", dailyDecisionEvent, decisionKey).Scan(&releaseID, &acceptedRaw); err != nil || !validIdentifier(releaseID) {
		return false, ErrConflict
	}
	if err = requireAgentPaperRelease(ctx, tx, releaseID, false); err != nil {
		return false, err
	}
	var accepted AcceptedDailyDecision
	if json.Unmarshal([]byte(acceptedRaw), &accepted) != nil || !bytes.Equal(accepted.ProposalBytes, proposalBytes) {
		return false, ErrConflict
	}
	shadowKey := "paper-regime-shadow-" + day
	var existing string
	err = tx.QueryRowContext(ctx, "SELECT payload_json FROM runtime_events WHERE event_type=? AND schedule_id=? ORDER BY event_sequence LIMIT 1", dailyRegimeShadowEvent, shadowKey).Scan(&existing)
	if err == nil {
		if existing != string(payloadJSON) {
			return false, ErrConflict
		}
		return true, tx.Commit()
	}
	if !errors.Is(err, sql.ErrNoRows) {
		return false, err
	}
	cycleID := "agent-paper-" + day[0:4] + day[5:7] + day[8:10]
	if err = s.recordEvent(ctx, tx, dailyRegimeShadowEvent, releaseID, cycleID, shadowKey, payload, at); err != nil {
		return false, err
	}
	return false, tx.Commit()
}

func validShadowDate(value string) bool {
	parsed, err := time.Parse(time.DateOnly, value)
	return err == nil && parsed.Format(time.DateOnly) == value
}

func (s *Store) DailyRegimeShadow(ctx context.Context, day string, proposalBytes []byte) (DailyRegimeShadowObservation, bool, error) {
	if s == nil || s.db == nil || len(proposalBytes) == 0 {
		return DailyRegimeShadowObservation{}, false, ErrConflict
	}
	var raw string
	err := s.db.QueryRowContext(ctx, "SELECT payload_json FROM runtime_events WHERE event_type=? AND schedule_id=? ORDER BY event_sequence LIMIT 1", dailyRegimeShadowEvent, "paper-regime-shadow-"+day).Scan(&raw)
	if errors.Is(err, sql.ErrNoRows) {
		return DailyRegimeShadowObservation{}, false, nil
	}
	if err != nil {
		return DailyRegimeShadowObservation{}, false, err
	}
	var payload struct {
		ProposalSHA256 string                       `json:"proposal_sha256"`
		Observation    DailyRegimeShadowObservation `json:"observation"`
	}
	if json.Unmarshal([]byte(raw), &payload) != nil || payload.ProposalSHA256 != digestBytes(proposalBytes) {
		return DailyRegimeShadowObservation{}, false, ErrConflict
	}
	return payload.Observation, true, nil
}

func dailyPhaseKey(day string, phase agentpaper.Phase) (string, error) {
	parsed, err := time.Parse(time.DateOnly, day)
	if err != nil || parsed.Format(time.DateOnly) != day || phase != agentpaper.PhasePremarket && phase != agentpaper.PhaseIntraday {
		return "", fmt.Errorf("invalid daily selection identity")
	}
	return "paper-decision-" + day + "-" + string(phase), nil
}

func (s *Store) AcceptedDailyDecision(ctx context.Context, day string, phase agentpaper.Phase) (AcceptedDailyDecision, bool, error) {
	key, err := dailyPhaseKey(day, phase)
	if s == nil || s.db == nil || err != nil {
		return AcceptedDailyDecision{}, false, ErrConflict
	}
	var raw string
	err = s.db.QueryRowContext(ctx, "SELECT payload_json FROM runtime_events WHERE event_type=? AND schedule_id=? ORDER BY event_sequence LIMIT 1", dailyDecisionEvent, key).Scan(&raw)
	if errors.Is(err, sql.ErrNoRows) {
		return AcceptedDailyDecision{}, false, nil
	}
	if err != nil {
		return AcceptedDailyDecision{}, false, err
	}
	var value AcceptedDailyDecision
	if json.Unmarshal([]byte(raw), &value) != nil || len(value.DecisionBytes) == 0 || len(value.InputBytes) == 0 {
		return AcceptedDailyDecision{}, false, ErrConflict
	}
	return value, true, nil
}

func (s *Store) AcceptDailyDecision(ctx context.Context, releaseID string, decision agentpaper.Decision, value AcceptedDailyDecision, at time.Time) (bool, error) {
	key, err := dailyPhaseKey(decision.TradingDate, decision.Phase)
	if err != nil || !validIdentifier(releaseID) || at.IsZero() || len(value.DecisionBytes) == 0 || len(value.DecisionBytes) > 32*1024 || len(value.InputBytes) == 0 || len(value.InputBytes) > 128*1024 {
		return false, ErrConflict
	}
	var actual agentpaper.Decision
	var input agentpaper.InputSnapshot
	if json.Unmarshal(value.DecisionBytes, &actual) != nil || json.Unmarshal(value.InputBytes, &input) != nil || input.SchemaVersion != 3 || input.TradingDate != decision.TradingDate || input.Phase != decision.Phase || input.OperationalReleaseID != releaseID || decision.Binding.OperationalReleaseID != releaseID {
		return false, ErrConflict
	}
	// time.Time's == also compares location pointers, which JSON cannot retain.
	expectedJSON, marshalErr := json.Marshal(decision)
	actualJSON, actualErr := json.Marshal(actual)
	if marshalErr != nil || actualErr != nil || !bytes.Equal(expectedJSON, actualJSON) {
		return false, ErrConflict
	}
	if value.SignalEvaluation != nil {
		var proposal agentpaper.DailyProposal
		if json.Unmarshal(value.ProposalBytes, &proposal) != nil || proposal.TradingDate != decision.TradingDate || proposal.Phase != decision.Phase || value.SignalEvaluation.Validate(proposal) != nil {
			return false, ErrConflict
		}
	}
	tx, err := s.begin(ctx)
	if err != nil {
		return false, err
	}
	defer rollback(tx)
	if err = requireAgentPaperRelease(ctx, tx, releaseID, false); err != nil {
		return false, err
	}
	var existing string
	err = tx.QueryRowContext(ctx, "SELECT payload_json FROM runtime_events WHERE event_type=? AND schedule_id=? ORDER BY event_sequence LIMIT 1", dailyDecisionEvent, key).Scan(&existing)
	if err == nil {
		var original AcceptedDailyDecision
		if json.Unmarshal([]byte(existing), &original) != nil || !bytes.Equal(original.DecisionBytes, value.DecisionBytes) || !bytes.Equal(original.InputBytes, value.InputBytes) || !bytes.Equal(original.ProposalBytes, value.ProposalBytes) || !reflect.DeepEqual(original.ReviewPlan, value.ReviewPlan) || !reflect.DeepEqual(original.SignalEvaluation, value.SignalEvaluation) {
			return false, ErrConflict
		}
		return true, tx.Commit()
	}
	if !errors.Is(err, sql.ErrNoRows) {
		return false, err
	}
	payload := map[string]any{"decision_bytes": value.DecisionBytes, "input_bytes": value.InputBytes, "proposal_bytes": value.ProposalBytes, "review_plan": value.ReviewPlan}
	if value.SignalEvaluation != nil {
		payload["signal_evaluation"] = value.SignalEvaluation
	}
	if err = s.recordEvent(ctx, tx, dailyDecisionEvent, releaseID, decision.CycleID, key, payload, at); err != nil {
		return false, err
	}
	return false, tx.Commit()
}

// VerifyDailyStrategyEligibility keeps admission separate from observed fills.
// A frozen provisional admission can enter its first experiment. An explicit
// claim of a completed cycle must still be verified against canonical events.
func (s *Store) VerifyDailyStrategyEligibility(ctx context.Context, root string, profile agentpaper.DailyStrategy, tradingDate string) error {
	if s == nil || s.db == nil || ctx == nil {
		return ErrConflict
	}
	if day, err := time.Parse(time.DateOnly, tradingDate); err != nil || day.Format(time.DateOnly) != tradingDate {
		return ErrConflict
	}
	// An auto-suspended strategy version is never eligible, whatever the
	// snapshot claims; only the Owner's resume record lifts this.
	if _, suspended, err := s.ActiveStrategySuspension(ctx, profile.Strategy.ID, profile.Strategy.Version); err != nil {
		return err
	} else if suspended {
		return ErrStrategySuspended
	}
	if profile.PaperObservation == (agentpaper.PaperObservation{}) {
		if agentpaper.ValidateProvisionalDailyAdmission(root, profile) != nil {
			return ErrPaperObservationRequired
		}
		return nil
	}
	return s.VerifyDailyStrategyObservation(ctx, profile, tradingDate)
}

// VerifyDailyStrategyObservation proves a completed, attributable Paper round
// trip from canonical events. Merely naming a prior date or presenting a cash
// day cannot admit a strategy to the automatic roster.
func (s *Store) VerifyDailyStrategyObservation(ctx context.Context, profile agentpaper.DailyStrategy, tradingDate string) error {
	proof := profile.PaperObservation
	if s == nil || s.db == nil {
		return ErrConflict
	}
	if proof.TradingDate >= tradingDate {
		return ErrPaperObservationRequired
	}
	rows, err := s.db.QueryContext(ctx, "SELECT event_type,payload_json FROM runtime_events WHERE release_id=? AND cycle_id=? AND event_type IN (?,?) ORDER BY event_sequence", proof.ReleaseID, proof.CycleID, agentPaperStateEventType, agentPaperDayResultEventType)
	if err != nil {
		return err
	}
	defer rows.Close()
	identity, entry, exit, flat := false, false, false, false
	for rows.Next() {
		var event, raw string
		if err = rows.Scan(&event, &raw); err != nil {
			return err
		}
		if event == agentPaperDayResultEventType {
			var value struct {
				Result agentpaper.DayResult `json:"result"`
			}
			if json.Unmarshal([]byte(raw), &value) != nil {
				return ErrConflict
			}
			flat = flat || value.Result.TradingDate == proof.TradingDate && value.Result.FillCount > 0 && value.Result.EndOfDayFlat && value.Result.Reconciled
			continue
		}
		var value struct {
			State   string         `json:"state"`
			Details map[string]any `json:"details"`
		}
		if json.Unmarshal([]byte(raw), &value) != nil {
			return ErrConflict
		}
		details := value.Details
		if value.State == "premarket_decision_accepted" {
			if details["action"] != "enter" || details["strategy_id"] != profile.Strategy.ID || details["strategy_version"] != profile.Strategy.Version {
				return ErrConflict
			}
			identity = true
		}
		filled := details["state"] == "filled" && details["external_verified"] == true
		entry = entry || (value.State == "agent_entry_reconciled" || value.State == "agent_entry_fill_observed") && filled
		exit = exit || value.State == "agent_exit_reconciled" && filled
	}
	if err = rows.Err(); err != nil {
		return err
	}
	if !identity || !entry || !exit || !flat {
		return fmt.Errorf("%w: %s@%s", ErrPaperObservationRequired, profile.Strategy.ID, profile.Strategy.Version)
	}
	return nil
}

func (s *Store) FindDailyStrategyObservation(ctx context.Context, binding agentpaper.StrategyBinding, beforeDate string) (agentpaper.PaperObservation, error) {
	rows, err := s.db.QueryContext(ctx, "SELECT release_id,cycle_id,payload_json FROM runtime_events WHERE event_type=? ORDER BY event_sequence DESC", agentPaperDayResultEventType)
	if err != nil {
		return agentpaper.PaperObservation{}, err
	}
	proofs := []agentpaper.PaperObservation{}
	for rows.Next() {
		var release, cycle, raw string
		if err = rows.Scan(&release, &cycle, &raw); err != nil {
			rows.Close()
			return agentpaper.PaperObservation{}, err
		}
		var payload struct {
			Result agentpaper.DayResult `json:"result"`
		}
		if json.Unmarshal([]byte(raw), &payload) != nil {
			rows.Close()
			return agentpaper.PaperObservation{}, ErrConflict
		}
		if payload.Result.TradingDate < beforeDate && payload.Result.FillCount > 0 && payload.Result.EndOfDayFlat && payload.Result.Reconciled {
			proofs = append(proofs, agentpaper.PaperObservation{ReleaseID: release, CycleID: cycle, TradingDate: payload.Result.TradingDate})
		}
	}
	if err = rows.Err(); err != nil {
		rows.Close()
		return agentpaper.PaperObservation{}, err
	}
	rows.Close()
	for _, proof := range proofs {
		if err = s.VerifyDailyStrategyObservation(ctx, agentpaper.DailyStrategy{Strategy: binding, PaperObservation: proof}, beforeDate); err == nil {
			return proof, nil
		}
	}
	return agentpaper.PaperObservation{}, ErrPaperObservationRequired
}

func (s *Store) DailySelectionSource(ctx context.Context, day string) (agentpaper.DailySelectionSource, error) {
	key, err := dailyPhaseKey(day, agentpaper.PhasePremarket)
	if err != nil {
		return agentpaper.DailySelectionSource{}, err
	}
	var raw string
	err = s.db.QueryRowContext(ctx, "SELECT payload_json FROM runtime_events WHERE event_type=? AND schedule_id=? ORDER BY event_sequence DESC LIMIT 1", dailySourceEvent, key).Scan(&raw)
	if errors.Is(err, sql.ErrNoRows) {
		return agentpaper.DailySelectionSource{Mode: "ai"}, nil
	}
	if err != nil {
		return agentpaper.DailySelectionSource{}, err
	}
	var value struct {
		Source agentpaper.DailySelectionSource `json:"source"`
	}
	if json.Unmarshal([]byte(raw), &value) != nil {
		return agentpaper.DailySelectionSource{}, ErrConflict
	}
	return value.Source, nil
}

func (s *Store) RequestDailySelection(ctx context.Context, releaseID, day string, source agentpaper.DailySelectionSource, profiles []agentpaper.DailyStrategy, at time.Time) (bool, error) {
	key, err := dailyPhaseKey(day, agentpaper.PhasePremarket)
	date, dateErr := time.ParseInLocation(time.DateOnly, day, time.FixedZone("Asia/Taipei", 8*60*60))
	if err != nil || dateErr != nil || source.Validate(profiles) != nil || !at.Before(date.Add(8*time.Hour+15*time.Minute)) {
		return false, ErrConflict
	}
	tx, err := s.begin(ctx)
	if err != nil {
		return false, err
	}
	defer rollback(tx)
	if err = requireAgentPaperRelease(ctx, tx, releaseID, false); err != nil {
		return false, err
	}
	var count int
	if err = tx.QueryRowContext(ctx, "SELECT count(*) FROM runtime_events WHERE event_type=? AND schedule_id=?", dailyDecisionEvent, key).Scan(&count); err != nil || count != 0 {
		return false, ErrConflict
	}
	var raw string
	err = tx.QueryRowContext(ctx, "SELECT payload_json FROM runtime_events WHERE event_type=? AND schedule_id=? ORDER BY event_sequence DESC LIMIT 1", dailySourceEvent, key).Scan(&raw)
	if err == nil {
		var prior struct {
			Source agentpaper.DailySelectionSource `json:"source"`
		}
		if json.Unmarshal([]byte(raw), &prior) != nil {
			return false, ErrConflict
		}
		if prior.Source == source {
			return true, tx.Commit()
		}
	} else if !errors.Is(err, sql.ErrNoRows) {
		return false, err
	}
	if err = s.recordEvent(ctx, tx, dailySourceEvent, releaseID, "", key, map[string]any{"source": source, "trading_date": day}, at); err != nil {
		return false, err
	}
	return false, tx.Commit()
}
