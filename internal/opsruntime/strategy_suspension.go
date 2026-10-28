package opsruntime

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"sort"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
)

// Per-strategy auto-disable: when a roster strategy's Paper ledger (its
// actual result on days it was selected and traded, otherwise its shadow
// fill) breaches the frozen thresholds derived from its own backtest, that
// one strategy is recorded as suspended and the roster marks it ineligible.
// Nothing here orders, cancels or changes Risk; the only effect is that the
// selector cannot pick the strategy until the Owner resumes it.
const strategySuspensionEvent = "paper.strategy_suspension.recorded"

const (
	StrategySuspended = "suspended"
	StrategyResumed   = "resumed"
)

// ErrStrategySuspended is the eligibility verdict for an auto-suspended
// strategy version: the roster records it as ineligible instead of failing.
var ErrStrategySuspended = errors.New("strategy is auto-suspended")

type StrategyLedgerEntry struct {
	TradingDate string  `json:"trading_date"`
	Source      string  `json:"source"`
	NetPNLTWD   float64 `json:"net_pnl_twd"`
}

// StrategyLedger is the merged actual-or-shadow daily PnL series one
// suspension decision is based on, with the statistics the rules compare.
type StrategyLedger struct {
	StrategyID          string                `json:"strategy_id"`
	StrategyVersion     string                `json:"strategy_version"`
	SinceExclusive      string                `json:"since_exclusive,omitempty"`
	ThroughDate         string                `json:"through_date"`
	Entries             []StrategyLedgerEntry `json:"entries"`
	Days                int                   `json:"days"`
	ActualDays          int                   `json:"actual_days"`
	NetPNLTWD           float64               `json:"net_pnl_twd"`
	MaxDrawdownTWD      float64               `json:"max_drawdown_twd"`
	ConsecutiveLosses   int                   `json:"consecutive_losses"`
	LongestLosingStreak int                   `json:"longest_losing_streak"`
	LedgerSHA256        string                `json:"ledger_sha256"`
}

type StrategySuspension struct {
	SchemaVersion   int     `json:"strategy_suspension_schema_version"`
	Status          string  `json:"status"`
	StrategyID      string  `json:"strategy_id"`
	StrategyVersion string  `json:"strategy_version"`
	TradingDate     string  `json:"trading_date"`
	Rule            string  `json:"rule,omitempty"`
	Reason          string  `json:"reason"`
	ObservedValue   float64 `json:"observed_value,omitempty"`
	Threshold       float64 `json:"threshold,omitempty"`
	BaselineValue   float64 `json:"baseline_value,omitempty"`
	PolicyPath      string  `json:"policy_path,omitempty"`
	PolicySHA256    string  `json:"policy_sha256,omitempty"`
	LedgerSHA256    string  `json:"ledger_sha256,omitempty"`
	LedgerDays      int     `json:"ledger_days,omitempty"`
	LedgerSince     string  `json:"ledger_since_exclusive,omitempty"`
	ResumedBy       string  `json:"resumed_by,omitempty"`
	ReleaseID       string  `json:"release_id"`
	Revision        int     `json:"revision"`
	SelectorEffect  string  `json:"selector_effect"`
	PaperEffect     string  `json:"paper_effect"`
	RiskEffect      string  `json:"risk_effect"`
	BrokerEffect    string  `json:"broker_effect"`
	LiveEffect      string  `json:"live_effect"`
}

func (s StrategySuspension) Key() string { return s.StrategyID + "@" + s.StrategyVersion }

func strategySuspensionKey(strategyID, version string) string {
	return "paper-strategy-suspension-" + strategyID + "@" + version
}

func validStrategySuspension(value StrategySuspension) bool {
	if value.SchemaVersion != 1 || !strategyIdentityPattern.MatchString(value.StrategyID) || !strategyIdentityPattern.MatchString(value.StrategyVersion) || !validShadowDate(value.TradingDate) || value.Reason == "" {
		return false
	}
	if value.PaperEffect != "none" || value.RiskEffect != "none" || value.BrokerEffect != "none" || value.LiveEffect != "none" {
		return false
	}
	switch value.Status {
	case StrategySuspended:
		return value.SelectorEffect == "roster_ineligible" && (value.Rule == "max_drawdown" || value.Rule == "losing_streak") && value.Threshold > 0 && value.ObservedValue >= value.Threshold && sha256Pattern.MatchString(value.PolicySHA256) && sha256Pattern.MatchString(value.LedgerSHA256) && value.LedgerDays > 0
	case StrategyResumed:
		return value.SelectorEffect == "none" && value.ResumedBy == "owner"
	}
	return false
}

// StrategyLedger merges the recorded shadow days after sinceExclusive through
// throughDate: a day the strategy was selected and actually entered counts its
// realized result, any other filled shadow day counts the shadow fill, and
// days without either are not invented.
func (s *Store) StrategyLedger(ctx context.Context, strategyID, version, sinceExclusive, throughDate string) (StrategyLedger, error) {
	if s == nil || s.db == nil || !strategyIdentityPattern.MatchString(strategyID) || !strategyIdentityPattern.MatchString(version) || !validShadowDate(throughDate) || sinceExclusive != "" && !validShadowDate(sinceExclusive) {
		return StrategyLedger{}, ErrConflict
	}
	records, err := s.latestStrategyShadows(ctx, "paper-strategy-shadow-%-"+strategyID+"@"+version)
	if err != nil {
		return StrategyLedger{}, err
	}
	sort.SliceStable(records, func(i, j int) bool { return records[i].TradingDate < records[j].TradingDate })
	ledger := StrategyLedger{StrategyID: strategyID, StrategyVersion: version, SinceExclusive: sinceExclusive, ThroughDate: throughDate, Entries: []StrategyLedgerEntry{}}
	peak, streak := 0.0, 0
	for _, record := range records {
		if record.StrategyID != strategyID || record.StrategyVersion != version || record.TradingDate <= sinceExclusive || record.TradingDate > throughDate {
			continue
		}
		var entry StrategyLedgerEntry
		switch {
		case record.Selected && record.Actual != nil && record.Actual.Action == string(agentpaper.ActionEnter) && record.Actual.RealizedNetPNLTWD != nil:
			entry = StrategyLedgerEntry{TradingDate: record.TradingDate, Source: "actual", NetPNLTWD: *record.Actual.RealizedNetPNLTWD}
			ledger.ActualDays++
		case record.Fill.Status == "filled" && record.Fill.NetPNLTWD != nil:
			entry = StrategyLedgerEntry{TradingDate: record.TradingDate, Source: "shadow", NetPNLTWD: *record.Fill.NetPNLTWD}
		default:
			continue
		}
		ledger.Entries = append(ledger.Entries, entry)
		ledger.NetPNLTWD += entry.NetPNLTWD
		if ledger.NetPNLTWD > peak {
			peak = ledger.NetPNLTWD
		}
		if drawdown := peak - ledger.NetPNLTWD; drawdown > ledger.MaxDrawdownTWD {
			ledger.MaxDrawdownTWD = drawdown
		}
		if entry.NetPNLTWD < 0 {
			streak++
		} else {
			streak = 0
		}
		if streak > ledger.LongestLosingStreak {
			ledger.LongestLosingStreak = streak
		}
	}
	ledger.Days, ledger.ConsecutiveLosses = len(ledger.Entries), streak
	raw, err := json.Marshal(ledger.Entries)
	if err != nil {
		return StrategyLedger{}, err
	}
	sum := sha256.Sum256(raw)
	ledger.LedgerSHA256 = hex.EncodeToString(sum[:])
	return ledger, nil
}

func (s *Store) latestStrategySuspension(ctx context.Context, q interface {
	QueryRowContext(context.Context, string, ...any) *sql.Row
}, key string) (StrategySuspension, bool, error) {
	var raw string
	err := q.QueryRowContext(ctx, "SELECT payload_json FROM runtime_events WHERE event_type=? AND schedule_id=? ORDER BY event_sequence DESC LIMIT 1", strategySuspensionEvent, key).Scan(&raw)
	if errors.Is(err, sql.ErrNoRows) {
		return StrategySuspension{}, false, nil
	}
	if err != nil {
		return StrategySuspension{}, false, err
	}
	var payload struct {
		Suspension StrategySuspension `json:"suspension"`
	}
	if json.Unmarshal([]byte(raw), &payload) != nil || !validStrategySuspension(payload.Suspension) || payload.Suspension.Revision < 1 {
		return StrategySuspension{}, false, fmt.Errorf("%w: strategy suspension record", ErrConflict)
	}
	return payload.Suspension, true, nil
}

// LatestStrategySuspension returns the newest suspension or resume record of
// one strategy version, whichever it is.
func (s *Store) LatestStrategySuspension(ctx context.Context, strategyID, version string) (StrategySuspension, bool, error) {
	if s == nil || s.db == nil || !strategyIdentityPattern.MatchString(strategyID) || !strategyIdentityPattern.MatchString(version) {
		return StrategySuspension{}, false, ErrConflict
	}
	return s.latestStrategySuspension(ctx, s.db, strategySuspensionKey(strategyID, version))
}

// ActiveStrategySuspension says whether the roster must treat the strategy
// version as ineligible right now.
func (s *Store) ActiveStrategySuspension(ctx context.Context, strategyID, version string) (StrategySuspension, bool, error) {
	latest, found, err := s.LatestStrategySuspension(ctx, strategyID, version)
	if err != nil || !found || latest.Status != StrategySuspended {
		return StrategySuspension{}, false, err
	}
	return latest, true, nil
}

// StrategySuspensions lists the newest record of every strategy version that
// was ever suspended, active or resumed.
func (s *Store) StrategySuspensions(ctx context.Context) ([]StrategySuspension, error) {
	if s == nil || s.db == nil {
		return nil, ErrConflict
	}
	rows, err := s.db.QueryContext(ctx, `SELECT e.payload_json FROM runtime_events e JOIN (SELECT schedule_id,MAX(event_sequence) AS sequence FROM runtime_events WHERE event_type=? GROUP BY schedule_id) latest ON e.event_sequence=latest.sequence ORDER BY e.schedule_id`, strategySuspensionEvent)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []StrategySuspension{}
	for rows.Next() {
		var raw string
		if err := rows.Scan(&raw); err != nil {
			return nil, err
		}
		var payload struct {
			Suspension StrategySuspension `json:"suspension"`
		}
		if json.Unmarshal([]byte(raw), &payload) != nil || !validStrategySuspension(payload.Suspension) || payload.Suspension.Revision < 1 {
			return nil, fmt.Errorf("%w: strategy suspension record", ErrConflict)
		}
		result = append(result, payload.Suspension)
	}
	return result, rows.Err()
}

// RecordStrategySuspension appends a suspension bound to the accepted
// premarket decision of the ledger's last day.  An already active suspension
// is replayed, never duplicated.
func (s *Store) RecordStrategySuspension(ctx context.Context, value StrategySuspension, at time.Time) (StrategySuspension, bool, error) {
	if s == nil || s.db == nil {
		return StrategySuspension{}, false, ErrConflict
	}
	value.SchemaVersion, value.Status, value.SelectorEffect, value.PaperEffect, value.RiskEffect, value.BrokerEffect, value.LiveEffect, value.ResumedBy = 1, StrategySuspended, "roster_ineligible", "none", "none", "none", "none", ""
	value.Revision, value.ReleaseID = 1, ""
	if !validStrategySuspension(value) {
		return StrategySuspension{}, false, fmt.Errorf("%w: strategy suspension is invalid", ErrConflict)
	}
	decisionKey, err := dailyPhaseKey(value.TradingDate, agentpaper.PhasePremarket)
	if err != nil {
		return StrategySuspension{}, false, ErrConflict
	}
	tx, err := s.begin(ctx)
	if err != nil {
		return StrategySuspension{}, false, err
	}
	defer rollback(tx)
	key := strategySuspensionKey(value.StrategyID, value.StrategyVersion)
	latest, found, err := s.latestStrategySuspension(ctx, tx, key)
	if err != nil {
		return StrategySuspension{}, false, err
	}
	if found && latest.Status == StrategySuspended {
		return latest, true, nil
	}
	var releaseID string
	if err = tx.QueryRowContext(ctx, "SELECT release_id FROM runtime_events WHERE event_type=? AND schedule_id=? ORDER BY event_sequence LIMIT 1", dailyDecisionEvent, decisionKey).Scan(&releaseID); err != nil || !validIdentifier(releaseID) {
		return StrategySuspension{}, false, fmt.Errorf("%w: accepted premarket decision unavailable", ErrConflict)
	}
	if err = requireAgentPaperRelease(ctx, tx, releaseID, true); err != nil {
		return StrategySuspension{}, false, err
	}
	value.ReleaseID, value.Revision = releaseID, latest.Revision+1
	if err = s.recordEvent(ctx, tx, strategySuspensionEvent, releaseID, "agent-paper-"+timeDateCompact(value.TradingDate), key, map[string]any{"suspension": value}, at); err != nil {
		return StrategySuspension{}, false, err
	}
	return value, false, tx.Commit()
}

// ResumeStrategySuspension is the Owner's explicit lift of an active
// suspension; the next ledger starts after the resume day so the same losses
// cannot re-suspend the strategy immediately.
func (s *Store) ResumeStrategySuspension(ctx context.Context, strategyID, version, day string, at time.Time) (StrategySuspension, error) {
	if s == nil || s.db == nil || !strategyIdentityPattern.MatchString(strategyID) || !strategyIdentityPattern.MatchString(version) || !validShadowDate(day) {
		return StrategySuspension{}, ErrConflict
	}
	tx, err := s.begin(ctx)
	if err != nil {
		return StrategySuspension{}, err
	}
	defer rollback(tx)
	key := strategySuspensionKey(strategyID, version)
	latest, found, err := s.latestStrategySuspension(ctx, tx, key)
	if err != nil {
		return StrategySuspension{}, err
	}
	if !found || latest.Status != StrategySuspended {
		return StrategySuspension{}, fmt.Errorf("%w: strategy is not suspended", ErrConflict)
	}
	if day < latest.TradingDate {
		return StrategySuspension{}, fmt.Errorf("%w: resume day precedes the suspension", ErrConflict)
	}
	value := StrategySuspension{SchemaVersion: 1, Status: StrategyResumed, StrategyID: strategyID, StrategyVersion: version, TradingDate: day, Reason: "owner_resume", Rule: latest.Rule, PolicyPath: latest.PolicyPath, PolicySHA256: latest.PolicySHA256, LedgerSince: day, ResumedBy: "owner", ReleaseID: latest.ReleaseID, Revision: latest.Revision + 1, SelectorEffect: "none", PaperEffect: "none", RiskEffect: "none", BrokerEffect: "none", LiveEffect: "none"}
	if !validStrategySuspension(value) {
		return StrategySuspension{}, ErrConflict
	}
	if err = s.recordEvent(ctx, tx, strategySuspensionEvent, latest.ReleaseID, "agent-paper-"+timeDateCompact(day), key, map[string]any{"suspension": value}, at); err != nil {
		return StrategySuspension{}, err
	}
	return value, tx.Commit()
}
