package opsruntime

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

const portfolioRiskRejectionEvent = "paper.portfolio_risk_rejected"

// PortfolioRiskRejection records the existing Risk decision, not a ledger
// transition or an Agent decision. It never grants submission authority.
type PortfolioRiskRejection struct {
	SchemaVersion   int       `json:"portfolio_risk_schema_version"`
	ReleaseID       string    `json:"release_id"`
	CycleID         string    `json:"cycle_id"`
	TradingDate     string    `json:"trading_date"`
	Session         string    `json:"session"`
	ProgramSHA256   string    `json:"program_sha256"`
	StrategyID      string    `json:"strategy_id"`
	StrategyVersion string    `json:"strategy_version"`
	Lane            string    `json:"lane"`
	LedgerRevision  uint64    `json:"ledger_revision"`
	EvidenceSHA256  string    `json:"evidence_sha256"`
	ReasonCode      string    `json:"reason_code"`
	State           string    `json:"risk_state"`
	ObservedAt      time.Time `json:"observed_at"`
}

type PortfolioRiskObservation struct {
	Status     string    `json:"status"`
	Allowed    bool      `json:"allowed"`
	ReasonCode string    `json:"reason_code"`
	State      string    `json:"state"`
	ObservedAt time.Time `json:"observed_at"`
}

// ValidPortfolioRiskRejection is only a public diagnostic allowlist. The Risk
// evaluators own every decision and threshold; unknown text is not forwarded.
func ValidPortfolioRiskRejection(reason, state string) bool {
	switch state {
	case "normal", "warning", "new_risk_blocked", "forced_pause", "de_risk", "human_restart", "major_anomaly":
	default:
		return false
	}
	for _, code := range strings.Fields(`snapshot_unverified active_stop invalid_identity invalid_strategy invalid_session invalid_overnight_stress invalid_position_effect invalid_quantity close_exposure_missing order_limit_exceeded planned_loss_exceeded margin_exceeded daily_new_risk_blocked daily_forced_pause major_anomaly drawdown_de_risk human_restart_required
	portfolio_opposite_contract_unsupported portfolio_new_risk_rejected portfolio_book_invalid portfolio_verified_equity_unknown portfolio_account_state_unknown_or_unreconciled portfolio_account_stop_active portfolio_account_snapshot_not_current_for_open portfolio_broker_position_mismatch portfolio_lane_invalid portfolio_lane_already_occupied portfolio_multi_day_entry_would_net_existing_intraday_position portfolio_request_identity_incomplete portfolio_request_side_invalid portfolio_request_must_be_exactly_one_contract portfolio_request_risk_or_open_time_invalid portfolio_intraday_planned_loss_over_limit portfolio_day_lane_must_flatten_same_trading_day portfolio_multi_day_holding_limit_invalid portfolio_day_lane_cannot_declare_weekend_or_roll portfolio_regime_contract_invalid portfolio_held_regimes_missing portfolio_weekend_stress_contract_invalid portfolio_undeclared_weekend_contract_present portfolio_roll_contract_invalid portfolio_undeclared_roll_contract_present portfolio_cross_horizon_joint_backtest_missing portfolio_cross_horizon_contract_without_opposite_held_position portfolio_aggregate_planned_loss_over_limit portfolio_account_contract_limit_exceeded portfolio_day_lane_full portfolio_position_identity_duplicated portfolio_strategy_already_holds_day_lot portfolio_limits_invalid portfolio_virtual_open_batch_inconsistent portfolio_virtual_open_must_net_to_zero portfolio_virtual_open_requires_day_lane`) {
		if reason == code {
			return true
		}
	}
	return false
}

func validPortfolioRiskRejection(v PortfolioRiskRejection) bool {
	return v.SchemaVersion == 1 && validIdentifier(v.ReleaseID) && validReviewDate(v.TradingDate) && v.CycleID == "agent-paper-"+timeDateCompact(v.TradingDate) && (v.Session == "day" || v.Session == "night") && sha256Pattern.MatchString(v.ProgramSHA256) && validIdentifier(v.StrategyID) && validIdentifier(v.StrategyVersion) && (v.Lane == "day" || v.Lane == "multi_day") && v.LedgerRevision > 0 && sha256Pattern.MatchString(v.EvidenceSHA256) && !v.ObservedAt.IsZero() && ValidPortfolioRiskRejection(v.ReasonCode, v.State)
}

func (s *Store) RecordPortfolioRiskRejection(ctx context.Context, value PortfolioRiskRejection) error {
	if s == nil || s.db == nil || ctx == nil || !validPortfolioRiskRejection(value) {
		return ErrConflict
	}
	tx, err := s.begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	if err = requireAgentPaperRelease(ctx, tx, value.ReleaseID, false); err != nil {
		return err
	}
	ledger, found, err := readPortfolioLedger(ctx, tx)
	if err != nil || !found || ledger.Revision != value.LedgerRevision || ledger.Pending != nil {
		return ErrConflict
	}
	if err = s.recordEvent(ctx, tx, portfolioRiskRejectionEvent, value.ReleaseID, value.CycleID, "", map[string]any{"observation": value}, value.ObservedAt); err != nil {
		return err
	}
	return tx.Commit()
}

func (s *Store) observePortfolioRisk(ctx context.Context, q PortfolioSessionQuery, window tradingcalendar.SessionWindow, e *PortfolioSessionEvidence) error {
	// A later repeated open may be refused because a lane is already held.
	// That refusal is retained, but cannot rewrite the actual entry or exit.
	if e.SelectionAction != "enter" || e.EntryFillCount != 0 {
		return nil
	}
	rows, err := s.db.QueryContext(ctx, `SELECT payload_json,event_hash,created_at FROM runtime_events WHERE event_type=? AND release_id=? AND cycle_id=? ORDER BY event_sequence`, portfolioRiskRejectionEvent, q.Binding.ReleaseID, "agent-paper-"+timeDateCompact(q.TradingDate))
	if err != nil {
		return err
	}
	defer rows.Close()
	for rows.Next() {
		var raw, hash, created string
		if err = rows.Scan(&raw, &hash, &created); err != nil {
			return err
		}
		var record struct {
			Observation PortfolioRiskRejection `json:"observation"`
		}
		decoder := json.NewDecoder(bytes.NewBufferString(raw))
		decoder.DisallowUnknownFields()
		var tail any
		if decoder.Decode(&record) != nil || decoder.Decode(&tail) != io.EOF || !validPortfolioRiskRejection(record.Observation) {
			e.unknown("risk_evidence_invalid")
			continue
		}
		v := record.Observation
		at, parseErr := parseDBTime("created_at", created)
		if parseErr != nil || !at.Equal(v.ObservedAt) {
			e.unknown("risk_evidence_invalid")
			continue
		}
		if v.Session != q.Session || v.Lane != "day" || at.After(q.Now) || at.Before(window.OpenAt) || !at.Before(window.CloseAt) {
			continue
		}
		// Every leg records its own rejection; this summary names only the
		// representative leg, so another leg's record is not this one's.
		if q.Session == "day" && (v.StrategyID != e.StrategyID || v.StrategyVersion != e.StrategyVersion) && e.dayLegs[v.StrategyID+"@"+v.StrategyVersion] {
			continue
		}
		if v.ReleaseID != q.Binding.ReleaseID || v.CycleID != "agent-paper-"+timeDateCompact(q.TradingDate) || v.TradingDate != q.TradingDate || v.ProgramSHA256 != q.Binding.ProgramSHA256 || !q.Binding.Strategies[v.StrategyID+"@"+v.StrategyVersion] || v.StrategyID != e.StrategyID || v.StrategyVersion != e.StrategyVersion || v.LedgerRevision > e.LedgerRevision {
			e.unknown("risk_binding")
			continue
		}
		if q.Session == "day" {
			matched := false
			for _, source := range e.SourceHashes {
				matched = matched || source == v.EvidenceSHA256
			}
			if !matched {
				e.unknown("risk_signal_binding")
				continue
			}
		}
		e.Risk = &PortfolioRiskObservation{Status: "rejected", ReasonCode: v.ReasonCode, State: v.State, ObservedAt: at}
		e.SourceHashes = append(e.SourceHashes, hash)
	}
	if err = rows.Err(); err != nil {
		return err
	}
	if e.Risk == nil && e.SessionClosed && !e.PendingOrder {
		e.unknown("entry_execution_outcome")
	}
	return nil
}
