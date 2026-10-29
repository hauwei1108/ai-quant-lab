package opsruntime

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"sort"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
)

// The per-strategy shadow ledger: one record per trading day and roster
// strategy saying what the frozen strategy would have done, selected or not.
// It is research evidence only; nothing here can create an order, a Risk
// authorization or a selection.
const strategyShadowEvent = "paper.strategy_shadow.recorded"

var strategyIdentityPattern = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`)

type StrategyShadowRegime struct {
	Status         string `json:"status"`
	Reason         string `json:"reason,omitempty"`
	Source         string `json:"source,omitempty"`
	SpecSHA256     string `json:"spec_sha256,omitempty"`
	Direction      string `json:"direction,omitempty"`
	Volatility     string `json:"volatility,omitempty"`
	EvidenceSHA256 string `json:"evidence_sha256,omitempty"`
}

type StrategyShadowSignal struct {
	Status                       string  `json:"status"`
	Reason                       string  `json:"reason,omitempty"`
	SignalID                     string  `json:"signal_id,omitempty"`
	ArtifactPath                 string  `json:"artifact_path,omitempty"`
	ArtifactSHA256               string  `json:"artifact_sha256,omitempty"`
	Raw                          string  `json:"raw_signal,omitempty"`
	Effective                    string  `json:"effective_signal,omitempty"`
	DecisionReason               string  `json:"decision_reason,omitempty"`
	RegimeGatePassed             *bool   `json:"regime_gate_passed,omitempty"`
	RegimeGateReason             string  `json:"regime_gate_reason,omitempty"`
	ProtectiveStopDistancePoints float64 `json:"protective_stop_distance_points,omitempty"`
	ExecutionContract            string  `json:"execution_contract,omitempty"`
}

type StrategyShadowFill struct {
	Status                string   `json:"status"`
	Reason                string   `json:"reason,omitempty"`
	FillProgram           string   `json:"fill_program,omitempty"`
	LabelConvention       string   `json:"label_convention,omitempty"`
	EntryAssumption       string   `json:"entry_assumption,omitempty"`
	Direction             string   `json:"direction,omitempty"`
	EntryPrice            *float64 `json:"entry_price,omitempty"`
	ExitPrice             *float64 `json:"exit_price,omitempty"`
	EntrySourceBarLabel   string   `json:"entry_source_bar_label,omitempty"`
	ExitSourceBarLabel    string   `json:"exit_source_bar_label,omitempty"`
	ExitReason            string   `json:"exit_reason,omitempty"`
	GrossPNLPoints        *float64 `json:"gross_pnl_points,omitempty"`
	CostPoints            *float64 `json:"cost_points,omitempty"`
	NetPNLPoints          *float64 `json:"net_pnl_points,omitempty"`
	NetPNLTWD             *float64 `json:"net_pnl_twd,omitempty"`
	SessionEvidencePath   string   `json:"session_evidence_path,omitempty"`
	SessionEvidenceSHA256 string   `json:"session_evidence_sha256,omitempty"`
	NearContract          string   `json:"near_contract,omitempty"`
}

// StrategyShadowActual places the selected strategy's real Paper result next
// to its shadow so the shadow program's accuracy can be checked.
type StrategyShadowActual struct {
	Action               string   `json:"action"`
	Side                 string   `json:"side,omitempty"`
	RealizedNetPNLTWD    *float64 `json:"realized_net_pnl_twd"`
	ShadowMinusActualTWD *float64 `json:"shadow_minus_actual_twd,omitempty"`
}

// StrategyShadowIntent is the strategy's own premarket judgement the Runtime
// recorded in the accepted proposal: the side it wanted, the contract it was
// allowed, and why it stayed flat when it did.
type StrategyShadowIntent struct {
	Side      string `json:"side"`
	Contracts int    `json:"contracts"`
	Reason    string `json:"reason,omitempty"`
}

type StrategyShadowRecord struct {
	SchemaVersion     int                   `json:"strategy_shadow_schema_version"`
	TradingDate       string                `json:"trading_date"`
	StrategyID        string                `json:"strategy_id"`
	StrategyVersion   string                `json:"strategy_version"`
	Session           string                `json:"session"`
	ReleaseID         string                `json:"release_id,omitempty"`
	CandidateEligible bool                  `json:"candidate_eligible"`
	CandidateReason   string                `json:"candidate_reason,omitempty"`
	Selected          bool                  `json:"selected"`
	Intent            *StrategyShadowIntent `json:"intent,omitempty"`
	Regime            StrategyShadowRegime  `json:"regime"`
	Signal            StrategyShadowSignal  `json:"signal"`
	Fill              StrategyShadowFill    `json:"fill"`
	Actual            *StrategyShadowActual `json:"actual,omitempty"`
	Revision          int                   `json:"revision,omitempty"`
	SelectorEffect    string                `json:"selector_effect"`
	PaperEffect       string                `json:"paper_effect"`
	RiskEffect        string                `json:"risk_effect"`
	BrokerEffect      string                `json:"broker_effect"`
	LiveEffect        string                `json:"live_effect"`
}

// Key identifies the record within one trading day.
func (r StrategyShadowRecord) Key() string { return r.StrategyID + "@" + r.StrategyVersion }

func strategyShadowKey(day, strategyID, version string) string {
	return "paper-strategy-shadow-" + day + "-" + strategyID + "@" + version
}

func validStrategyShadowRecord(record StrategyShadowRecord) bool {
	statuses := map[string]bool{"observed": true, "not_observed": true}
	fills := map[string]bool{"no_entry": true, "filled": true, "blocked": true, "not_observed": true, "not_supported": true}
	if record.SchemaVersion != 1 || !validShadowDate(record.TradingDate) || !strategyIdentityPattern.MatchString(record.StrategyID) || !strategyIdentityPattern.MatchString(record.StrategyVersion) || record.Session != "day" {
		return false
	}
	if !statuses[record.Regime.Status] || !statuses[record.Signal.Status] || !fills[record.Fill.Status] {
		return false
	}
	if record.Regime.Status == "not_observed" && record.Regime.Reason == "" || record.Signal.Status == "not_observed" && record.Signal.Reason == "" {
		return false
	}
	if record.Signal.Status == "observed" && (record.Signal.Raw != "long" && record.Signal.Raw != "short" && record.Signal.Raw != "flat" || record.Signal.Effective != "long" && record.Signal.Effective != "short" && record.Signal.Effective != "flat" || !sha256Pattern.MatchString(record.Signal.ArtifactSHA256)) {
		return false
	}
	if record.Fill.Status == "filled" && (record.Fill.NetPNLTWD == nil || record.Fill.EntryPrice == nil || record.Fill.ExitPrice == nil) {
		return false
	}
	if intent := record.Intent; intent != nil && (intent.Side != "long" && intent.Side != "short" && intent.Side != "flat" || intent.Side == "flat" && intent.Contracts != 0 || intent.Side != "flat" && intent.Contracts != 1) {
		return false
	}
	return record.SelectorEffect == "none" && record.PaperEffect == "none" && record.RiskEffect == "none" && record.BrokerEffect == "none" && record.LiveEffect == "none"
}

// RecordStrategyShadow appends one shadow record for a day whose premarket
// decision was accepted, binding it to that decision's release.  An identical
// recomputation replays; a different result becomes the next revision, so a
// later Session Evidence can complete a record that was `not_observed`.
func (s *Store) RecordStrategyShadow(ctx context.Context, record StrategyShadowRecord, at time.Time) (StrategyShadowRecord, bool, error) {
	if s == nil || s.db == nil || at.IsZero() || !validStrategyShadowRecord(record) {
		return StrategyShadowRecord{}, false, ErrConflict
	}
	decisionKey, err := dailyPhaseKey(record.TradingDate, agentpaper.PhasePremarket)
	if err != nil {
		return StrategyShadowRecord{}, false, ErrConflict
	}
	tx, err := s.begin(ctx)
	if err != nil {
		return StrategyShadowRecord{}, false, err
	}
	defer rollback(tx)
	var releaseID string
	if err = tx.QueryRowContext(ctx, "SELECT release_id FROM runtime_events WHERE event_type=? AND schedule_id=? ORDER BY event_sequence LIMIT 1", dailyDecisionEvent, decisionKey).Scan(&releaseID); err != nil || !validIdentifier(releaseID) {
		return StrategyShadowRecord{}, false, ErrConflict
	}
	// The shadow describes a finished day; its decision's release may already
	// have been frozen by an evening migration, and the record grants nothing,
	// so a frozen release is still an acceptable binding.
	if err = requireAgentPaperRelease(ctx, tx, releaseID, true); err != nil {
		return StrategyShadowRecord{}, false, err
	}
	record.ReleaseID = releaseID
	record.Revision = 0
	key := strategyShadowKey(record.TradingDate, record.StrategyID, record.StrategyVersion)
	var existing string
	err = tx.QueryRowContext(ctx, "SELECT payload_json FROM runtime_events WHERE event_type=? AND schedule_id=? ORDER BY event_sequence DESC LIMIT 1", strategyShadowEvent, key).Scan(&existing)
	if err == nil {
		var prior struct {
			Record StrategyShadowRecord `json:"record"`
		}
		if json.Unmarshal([]byte(existing), &prior) != nil || prior.Record.Revision < 1 {
			return StrategyShadowRecord{}, false, ErrConflict
		}
		previous := prior.Record
		previous.Revision = 0
		previousJSON, previousErr := canonicalJSON(previous)
		currentJSON, currentErr := canonicalJSON(record)
		if previousErr != nil || currentErr != nil {
			return StrategyShadowRecord{}, false, ErrConflict
		}
		if previousJSON == currentJSON {
			return prior.Record, true, tx.Commit()
		}
		record.Revision = prior.Record.Revision + 1
	} else if errors.Is(err, sql.ErrNoRows) {
		record.Revision = 1
	} else {
		return StrategyShadowRecord{}, false, err
	}
	cycleID := "agent-paper-" + timeDateCompact(record.TradingDate)
	if err = s.recordEvent(ctx, tx, strategyShadowEvent, releaseID, cycleID, key, map[string]any{"record": record}, at); err != nil {
		return StrategyShadowRecord{}, false, err
	}
	return record, false, tx.Commit()
}

// StrategyShadows returns the latest revision of every shadow record for one
// trading day, ordered by strategy key.
func (s *Store) StrategyShadows(ctx context.Context, day string) ([]StrategyShadowRecord, error) {
	if s == nil || s.db == nil || !validShadowDate(day) {
		return nil, ErrConflict
	}
	return s.latestStrategyShadows(ctx, "paper-strategy-shadow-"+day+"-%")
}

func (s *Store) latestStrategyShadows(ctx context.Context, pattern string) ([]StrategyShadowRecord, error) {
	rows, err := s.db.QueryContext(ctx, `SELECT e.payload_json FROM runtime_events e JOIN (SELECT schedule_id,MAX(event_sequence) AS sequence FROM runtime_events WHERE event_type=? AND schedule_id LIKE ? GROUP BY schedule_id) latest ON e.event_sequence=latest.sequence ORDER BY e.schedule_id`, strategyShadowEvent, pattern)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []StrategyShadowRecord{}
	for rows.Next() {
		var raw string
		if err := rows.Scan(&raw); err != nil {
			return nil, err
		}
		var payload struct {
			Record StrategyShadowRecord `json:"record"`
		}
		if json.Unmarshal([]byte(raw), &payload) != nil || !validStrategyShadowRecord(payload.Record) || payload.Record.Revision < 1 {
			return nil, fmt.Errorf("%w: strategy shadow record", ErrConflict)
		}
		result = append(result, payload.Record)
	}
	return result, rows.Err()
}

// StrategyShadowSummary accumulates every recorded shadow day up to and
// including throughDay per strategy: filled days, wins, net TWD and the
// maximum drawdown of the cumulative shadow net.  Days whose signal or fill
// is `not_observed` are counted separately and never filled in.
type StrategyShadowSummary struct {
	StrategyID        string   `json:"strategy_id"`
	StrategyVersion   string   `json:"strategy_version"`
	FirstTradingDate  string   `json:"first_trading_date"`
	LastTradingDate   string   `json:"last_trading_date"`
	RecordedDays      int      `json:"recorded_days"`
	SelectedDays      int      `json:"selected_days"`
	FilledDays        int      `json:"filled_days"`
	WinningDays       int      `json:"winning_days"`
	BlockedDays       int      `json:"blocked_days"`
	NoEntryDays       int      `json:"no_entry_days"`
	UnobservedDays    int      `json:"unobserved_days"`
	ConsecutiveLosses int      `json:"consecutive_losses"`
	NetPNLTWD         float64  `json:"net_pnl_twd"`
	MaxDrawdownTWD    float64  `json:"max_drawdown_twd"`
	WinRate           *float64 `json:"win_rate"`
}

func (s *Store) StrategyShadowSummary(ctx context.Context, throughDay string) ([]StrategyShadowSummary, error) {
	if s == nil || s.db == nil || !validShadowDate(throughDay) {
		return nil, ErrConflict
	}
	records, err := s.latestStrategyShadows(ctx, "paper-strategy-shadow-%")
	if err != nil {
		return nil, err
	}
	sort.SliceStable(records, func(i, j int) bool { return records[i].TradingDate < records[j].TradingDate })
	summaries := map[string]*StrategyShadowSummary{}
	peaks := map[string]float64{}
	order := []string{}
	for _, record := range records {
		if record.TradingDate > throughDay {
			continue
		}
		key := record.Key()
		summary, ok := summaries[key]
		if !ok {
			summary = &StrategyShadowSummary{StrategyID: record.StrategyID, StrategyVersion: record.StrategyVersion, FirstTradingDate: record.TradingDate}
			summaries[key] = summary
			order = append(order, key)
		}
		summary.LastTradingDate = record.TradingDate
		summary.RecordedDays++
		if record.Selected {
			summary.SelectedDays++
		}
		switch {
		case record.Signal.Status != "observed" || record.Fill.Status == "not_observed" || record.Fill.Status == "not_supported":
			summary.UnobservedDays++
		case record.Fill.Status == "blocked":
			summary.BlockedDays++
		case record.Fill.Status == "no_entry":
			summary.NoEntryDays++
		case record.Fill.Status == "filled" && record.Fill.NetPNLTWD != nil:
			net := *record.Fill.NetPNLTWD
			summary.FilledDays++
			summary.NetPNLTWD += net
			if net > 0 {
				summary.WinningDays++
				summary.ConsecutiveLosses = 0
			} else {
				summary.ConsecutiveLosses++
			}
			if summary.NetPNLTWD > peaks[key] {
				peaks[key] = summary.NetPNLTWD
			}
			if drawdown := peaks[key] - summary.NetPNLTWD; drawdown > summary.MaxDrawdownTWD {
				summary.MaxDrawdownTWD = drawdown
			}
		}
	}
	result := make([]StrategyShadowSummary, 0, len(order))
	sort.Strings(order)
	for _, key := range order {
		summary := summaries[key]
		if summary.FilledDays > 0 {
			rate := float64(summary.WinningDays) / float64(summary.FilledDays)
			summary.WinRate = &rate
		}
		result = append(result, *summary)
	}
	return result, nil
}
