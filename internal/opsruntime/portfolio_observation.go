package opsruntime

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

const portfolioNightInputCashEvent = "paper.portfolio_night_input_cash"

// PortfolioNightInputCash records a failed producer only after existing
// recovery proved the ledger flat. It is never a replacement signal.
type PortfolioNightInputCash struct {
	TradingDate    string    `json:"trading_date"`
	ReleaseID      string    `json:"release_id"`
	ProgramSHA256  string    `json:"program_sha256"`
	LedgerRevision uint64    `json:"ledger_revision"`
	FailureStage   string    `json:"failure_stage"`
	ErrorCode      string    `json:"error_code"`
	ObservedAt     time.Time `json:"observed_at"`
}

func (s *Store) RecordPortfolioNightInputCash(ctx context.Context, value PortfolioNightInputCash) error {
	if s == nil || s.db == nil || !validReviewDate(value.TradingDate) || !validIdentifier(value.ReleaseID) || !sha256Pattern.MatchString(value.ProgramSHA256) || value.ObservedAt.IsZero() || value.LedgerRevision == 0 || !validNightFailureStage(value.FailureStage) || !validNightFailureCode(value.ErrorCode) {
		return ErrConflict
	}
	if err := s.VerifyPortfolioRelease(ctx, value.ReleaseID); err != nil {
		return err
	}
	ledger, found, err := s.PortfolioLedger(ctx)
	if err != nil || !found || ledger.Revision != value.LedgerRevision || ledger.Pending != nil || len(ledger.State.Positions) != 0 {
		return ErrConflict
	}
	// An empty local ledger is not fresh Broker reconciliation evidence.
	var raw string
	if err = s.db.QueryRowContext(ctx, "SELECT payload_json FROM runtime_events WHERE event_type=? ORDER BY event_sequence DESC LIMIT 1", portfolioLedgerEvent).Scan(&raw); err != nil {
		return err
	}
	var proof struct {
		Transition PortfolioLedgerUpdate `json:"transition"`
	}
	if json.Unmarshal([]byte(raw), &proof) != nil || proof.Transition.ReleaseID != value.ReleaseID {
		return ErrConflict
	}
	account := proof.Transition.Account
	if account == nil && proof.Transition.Close != nil {
		account = &proof.Transition.Close.After
	}
	if account == nil || !account.Reconciled || !account.EquityVerified || account.CapturedAt.IsZero() || account.CapturedAt.After(value.ObservedAt) || value.ObservedAt.Sub(account.CapturedAt) > time.Minute {
		return ErrConflict
	}
	for _, quantity := range account.NetByContract {
		if quantity != 0 {
			return ErrConflict
		}
	}
	return s.recordUniquePortfolioObservation(ctx, portfolioNightInputCashEvent, value.ReleaseID, value.TradingDate, value, value.ObservedAt)
}

func validNightFailureStage(value string) bool {
	switch value {
	case "night_instrument", "night_contracts", "night_session_evidence", "night_signal", "night_validation":
		return true
	}
	return false
}
func validNightFailureCode(value string) bool {
	switch value {
	case "tool_failed", "tool_timeout", "tool_unavailable", "invalid_response", "data_unavailable", "operational_session_evidence_invalid", "operational_session_evidence_incomplete", "operational_session_evidence_hash_mismatch", "operational_session_evidence_aggregate_mismatch":
		return true
	}
	return false
}

type PortfolioSessionQuery struct {
	TradingDate string
	Session     string
	Now         time.Time
	Calendar    tradingcalendar.Calendar
	Binding     PortfolioReviewBinding
}

// PortfolioSessionEvidence is a read model of existing append-only facts.
// No raw model text, envelope bytes, order identity or account identity is public.
type PortfolioSessionEvidence struct {
	TradingDate             string                         `json:"trading_date"`
	Session                 string                         `json:"session"`
	ReleaseID               string                         `json:"release_id"`
	ProgramSHA256           string                         `json:"program_sha256"`
	ObservedAt              time.Time                      `json:"observed_at"`
	OpenAt                  time.Time                      `json:"open_at"`
	CloseAt                 time.Time                      `json:"close_at"`
	IntegrityVerified       bool                           `json:"integrity_verified"`
	LedgerObserved          bool                           `json:"ledger_observed"`
	LedgerRevision          uint64                         `json:"ledger_revision"`
	PendingOrder            bool                           `json:"pending_order"`
	SessionLaneFlat         bool                           `json:"session_lane_flat"`
	PortfolioGrossContracts int                            `json:"portfolio_gross_contracts"`
	MultiDayHeld            bool                           `json:"multi_day_held"`
	SelectionAction         string                         `json:"selection_action"`
	SelectionSide           string                         `json:"selection_side,omitempty"`
	StrategyID              string                         `json:"strategy_id,omitempty"`
	StrategyVersion         string                         `json:"strategy_version,omitempty"`
	CashCategory            string                         `json:"cash_category"`
	DecisionReason          string                         `json:"decision_reason"`
	Risk                    *PortfolioRiskObservation      `json:"risk,omitempty"`
	NightSignal             *agentpaper.NightSignalSummary `json:"night_signal,omitempty"`
	FailureStage            string                         `json:"failure_stage,omitempty"`
	ErrorCode               string                         `json:"error_code,omitempty"`
	EntryFillCount          int                            `json:"entry_fill_count"`
	ExitFillCount           int                            `json:"exit_fill_count"`
	MatchedRoundTrip        bool                           `json:"matched_round_trip"`
	SessionClosed           bool                           `json:"session_closed"`
	Unknowns                []string                       `json:"unknowns"`
	SourceHashes            []string                       `json:"source_hashes"`
	TransactionAuthority    bool                           `json:"transaction_authority"`
	LiveEffect              string                         `json:"live_effect"`
	// dayLegs names every strategy leg of the accepted daily Decision. It is
	// derived on read and never serialized.
	dayLegs map[string]bool
}

func (e *PortfolioSessionEvidence) unknown(code string) {
	for _, old := range e.Unknowns {
		if old == code {
			return
		}
	}
	e.Unknowns = append(e.Unknowns, code)
}

func (s *Store) ObservePortfolioSession(ctx context.Context, q PortfolioSessionQuery) (PortfolioSessionEvidence, error) {
	e := PortfolioSessionEvidence{TradingDate: q.TradingDate, Session: q.Session, ReleaseID: q.Binding.ReleaseID, ProgramSHA256: q.Binding.ProgramSHA256, ObservedAt: q.Now, SelectionAction: "not_observed", CashCategory: "unknown", DecisionReason: "not_observed", Unknowns: []string{}, SourceHashes: []string{}, LiveEffect: "none"}
	if s == nil || s.db == nil || ctx == nil || q.Now.IsZero() || !validReviewDate(q.TradingDate) || !validIdentifier(q.Binding.ReleaseID) || !sha256Pattern.MatchString(q.Binding.ProgramSHA256) || len(q.Binding.Strategies) == 0 {
		return e, ErrConflict
	}
	taipei := time.FixedZone("Asia/Taipei", 8*60*60)
	day, _ := time.ParseInLocation(time.DateOnly, q.TradingDate, taipei)
	window, err := q.Calendar.Window(day, q.Session)
	if err != nil {
		return e, err
	}
	e.OpenAt, e.CloseAt = window.OpenAt, window.CloseAt
	before, err := s.Recover(ctx)
	if err != nil {
		return e, err
	}
	e.IntegrityVerified = before.IntegrityVerified
	if !before.IntegrityVerified {
		e.unknown("sqlite_integrity")
		return e, nil
	}
	sources, err := s.portfolioReviewSources(ctx, q.Now, q.Now, q.TradingDate)
	if err != nil {
		return e, err
	}
	e.LedgerObserved, e.LedgerRevision, e.PendingOrder = sources.FoundLedger, sources.Latest.Revision, sources.Latest.Pending != nil
	e.SessionLaneFlat = sources.FoundLedger && len(sources.Latest.State.Book().Day) == 0 && !e.PendingOrder
	e.MultiDayHeld = len(sources.Latest.State.Book().MultiDay) > 0
	for _, held := range sources.Latest.State.Positions {
		e.PortfolioGrossContracts += held.Risk.Contracts
	}
	if !sources.FoundLedger {
		e.unknown("portfolio_ledger")
	}
	if e.PendingOrder {
		e.unknown("pending_order")
	}
	if q.Session == "day" {
		if err = s.observePortfolioDaySelection(ctx, q, &e); err != nil {
			return e, err
		}
	} else {
		if err = s.observePortfolioNightSelection(ctx, q, window, sources, &e); err != nil {
			return e, err
		}
	}
	var opens []multidaypaper.FilledPosition
	var closes []reviewedPortfolioClose
	var previous PortfolioLedger
	for _, event := range sources.Transitions {
		inSession := event.CycleID == "agent-paper-"+timeDateCompact(q.TradingDate) && !event.CreatedAt.Before(window.OpenAt) && event.CreatedAt.Before(window.CloseAt.Add(75*time.Minute))
		if !inSession {
			previous = event.Ledger
			continue
		}
		if event.ReleaseID != q.Binding.ReleaseID {
			e.unknown("ledger_release_mismatch")
			previous = event.Ledger
			continue
		}
		e.SourceHashes = append(e.SourceHashes, event.SourceHash)
		switch event.Reason {
		case "confirmed_open":
			if event.Update.Open != nil && event.Update.Open.Request.Lane == multidaypaper.DayLane {
				if held, ok := portfolioOpenedLot(event); ok {
					opens = append(opens, held)
				} else {
					e.unknown("open_lot_identity")
				}
			}
		case "confirmed_close":
			if event.Update.Close != nil && event.Update.Close.Lane == multidaypaper.DayLane {
				held, ok := reviewClosedLot(previous, event.Update.Close)
				if !ok {
					e.unknown("close_lot_identity")
				} else {
					closes = append(closes, reviewedPortfolioClose{Held: held})
				}
			}
		case "completed_trading_date":
			if q.Session == "day" && event.Update.TradingDate == q.TradingDate && event.Update.SessionClosedAt.Equal(window.CloseAt) && !event.CreatedAt.Before(window.CloseAt) && event.Ledger.Pending == nil && len(event.Ledger.State.Book().Day) == 0 {
				e.SessionClosed = true
			}
		}
		previous = event.Ledger
	}
	e.EntryFillCount, e.ExitFillCount = len(opens), len(closes)
	if len(opens) > 1 || len(closes) > 1 || len(closes) > len(opens) {
		e.unknown("session_lot_conflict")
	}
	if len(opens) == 1 {
		lot := opens[0].Risk
		if !q.Binding.Strategies[lot.StrategyID+"@"+lot.StrategyVersion] || e.StrategyID != "" && (lot.StrategyID != e.StrategyID || lot.StrategyVersion != e.StrategyVersion) || e.SelectionAction == "cash" || e.SelectionSide != "" && e.SelectionSide != string(lot.Side) {
			e.unknown("session_selection_mismatch")
		}
	}
	e.MatchedRoundTrip = len(opens) == 1 && len(closes) == 1 && sameReviewedLot(opens[0], closes[0])
	if len(closes) == 1 && !e.MatchedRoundTrip {
		e.unknown("session_lot_pairing")
	}
	if !e.SessionClosed && !q.Now.Before(window.CloseAt) {
		e.unknown("session_completion")
	}
	if err = s.observePortfolioRisk(ctx, q, window, &e); err != nil {
		return e, err
	}
	after, err := s.Recover(ctx)
	if err != nil {
		return e, err
	}
	if !after.IntegrityVerified || before.EventCount != after.EventCount {
		e.IntegrityVerified = false
		e.unknown("observation_changed")
	}
	return e, nil
}

func (s *Store) observePortfolioDaySelection(ctx context.Context, q PortfolioSessionQuery, e *PortfolioSessionEvidence) error {
	key, err := dailyPhaseKey(q.TradingDate, agentpaper.PhasePremarket)
	if err != nil {
		return err
	}
	var raw string
	err = s.db.QueryRowContext(ctx, "SELECT payload_json FROM runtime_events WHERE event_type=? AND schedule_id=? AND created_at<=? ORDER BY event_sequence LIMIT 1", dailyDecisionEvent, key, stamp(q.Now)).Scan(&raw)
	if errors.Is(err, sql.ErrNoRows) {
		e.unknown("accepted_day_decision")
		return nil
	}
	if err != nil {
		return err
	}
	var accepted AcceptedDailyDecision
	if json.Unmarshal([]byte(raw), &accepted) != nil {
		return ErrConflict
	}
	var decision agentpaper.Decision
	var proposal agentpaper.DailyProposal
	if json.Unmarshal(accepted.DecisionBytes, &decision) != nil || decision.SchemaVersion != 3 || decision.Phase != agentpaper.PhasePremarket || decision.Action != agentpaper.ActionCash && decision.Action != agentpaper.ActionEnter || decision.Binding.OperationalReleaseID != q.Binding.ReleaseID || decision.TradingDate != q.TradingDate || decision.IssuedAt.After(q.Now) || !decision.Simulation || decision.LiveEffect != "none" {
		e.unknown("day_decision_binding")
		return nil
	}
	// The observation names the representative leg; every leg must belong
	// to the bound program.
	e.SelectionAction = string(decision.Action)
	if leg, ok := representativeLeg(decision.Legs); ok {
		e.StrategyID, e.StrategyVersion = leg.Strategy.ID, leg.Strategy.Version
		switch leg.Side {
		case agentpaper.SideBuy:
			e.SelectionSide = "long"
		case agentpaper.SideSell:
			e.SelectionSide = "short"
		default:
			e.unknown("day_side")
		}
	} else if decision.Action == agentpaper.ActionEnter {
		e.unknown("day_side")
	}
	e.dayLegs = map[string]bool{}
	for _, leg := range decision.Legs {
		e.dayLegs[leg.Strategy.ID+"@"+leg.Strategy.Version] = true
		if !q.Binding.Strategies[leg.Strategy.ID+"@"+leg.Strategy.Version] {
			e.unknown("day_strategy_binding")
		}
	}
	e.SourceHashes = append(e.SourceHashes, digestBytes(accepted.DecisionBytes))
	if json.Unmarshal(accepted.ProposalBytes, &proposal) != nil {
		e.unknown("day_reason")
		return nil
	}
	if decision.Action != agentpaper.ActionCash {
		e.DecisionReason = "accepted_enter"
		e.CashCategory = "not_cash"
		return nil
	}
	if proposal.Action == "cash" {
		switch {
		case proposal.FallbackReason == "":
			e.CashCategory, e.DecisionReason = "normal_cash", "selector_cash"
		case proposal.FallbackReason == "chooser_unavailable":
			e.CashCategory, e.DecisionReason = "tool_failure_cash", proposal.FallbackReason
		case proposal.FallbackReason == "input_unavailable":
			e.CashCategory, e.DecisionReason = "data_insufficient_cash", proposal.FallbackReason
		case agentpaper.ValidFallbackReason(proposal.FallbackReason):
			e.CashCategory, e.DecisionReason = "fallback_cash", proposal.FallbackReason
		default:
			e.unknown("day_reason")
		}
		return nil
	}
	if accepted.SignalEvaluation == nil {
		e.DecisionReason = "legacy_reason_unavailable"
		e.unknown("day_reason")
		return nil
	}
	observation, err := accepted.SignalEvaluation.Observation(proposal)
	if err != nil {
		e.unknown("day_signal_evidence")
		return nil
	}
	if passed, ok := observation.RegimeGate["passed"].(bool); ok && !passed {
		e.CashCategory, e.DecisionReason = "normal_cash", "regime_gate_rejected"
		return nil
	}
	// Read only explicitly supported fixed codes, never arbitrary model text.
	reason, _ := observation.Detail["decision_reason"].(string)
	switch reason {
	case "signal_ohlc_incomplete_cash", "reference_warmup_cash", "insufficient_history_cash", "insufficient_data_cash",
		"positioning_or_night_context_stale", "us_context_stale", "selected_contract_history_missing", "opening_gap_history_missing", "stop_history_missing",
		"tmf_history_missing", "tmf_signal_stale", "tmf_contract_evidence_missing", "sector_row_invalid", "sector_reference_not_ready", "prior_tx_regime_missing",
		"signal_history_missing", "signal_calendar_gap", "regime_data_missing", "regime_data_invalid", "opening_window_not_complete", "opening_window_incomplete", "opening_window_invalid", "zero_opening_volume", "auxiliary_data_missing", "auxiliary_data_invalid", "auxiliary_history_insufficient", "previous_completed_session_missing":
		e.CashCategory = "data_insufficient_cash"
		e.DecisionReason = reason
	case "cash", "regime_cash", "shock_below_threshold_cash", "true_range_filter_cash", "zero_return_cash", "signal_contract_ineligible_cash",
		"foreign_signal_not_confirmed", "execution_contract_unsafe", "tmf_contract_unsafe", "sector_relative_not_extreme", "prior_tx_regime_not_applicable",
		"signal_not_triggered", "prior_regime_not_applicable", "fee_day_below_coverage_threshold", "execution_contract_or_expiry_ineligible":
		e.CashCategory = "normal_cash"
		e.DecisionReason = reason
	default:
		e.DecisionReason = "unknown_reason"
		e.unknown("day_reason")
	}
	return nil
}

func (s *Store) observePortfolioNightSelection(ctx context.Context, q PortfolioSessionQuery, w tradingcalendar.SessionWindow, sources portfolioReviewSources, e *PortfolioSessionEvidence) error {
	if signal := sources.NightSignal; signal != nil {
		if signal.ReleaseID != q.Binding.ReleaseID || signal.ProgramSHA256 != q.Binding.ProgramSHA256 || !q.Binding.Strategies[signal.StrategyID+"@"+signal.StrategyVersion] || signal.SignalDate != w.OpenAt.Format(time.DateOnly) || signal.ObservedAt.Before(w.OpenAt) || signal.ObservedAt.After(q.Now) {
			e.unknown("night_signal_binding")
		} else {
			e.SelectionAction = "enter"
			if signal.RawSignal == "flat" {
				e.SelectionAction = "cash"
			}
			e.StrategyID, e.StrategyVersion = signal.StrategyID, signal.StrategyVersion
			if signal.RawSignal != "flat" {
				e.SelectionSide = signal.RawSignal
			}
			e.SourceHashes = append(e.SourceHashes, sources.NightSignalHash)
			if signal.SignalEvidence == nil {
				e.DecisionReason = "legacy_reason_unavailable"
				e.unknown("night_reason")
			} else {
				value, err := signal.SignalEvidence.Observation(agentpaper.NightSignalBinding{StrategyID: signal.StrategyID, StrategyVersion: signal.StrategyVersion, SignalDate: signal.SignalDate})
				if err != nil || value.RawSignal != signal.RawSignal || signal.SourceSHA256 != signal.SignalEvidence.EnvelopeSHA256 {
					e.unknown("night_signal_evidence")
				} else {
					e.NightSignal = &value
					e.CashCategory, e.DecisionReason = value.Category, value.DecisionReason
					if value.OHLCComplete == nil {
						e.unknown("night_data_flags")
					}
					if value.Category == "unknown" {
						e.unknown("night_reason")
					}
				}
			}
		}
	} else {
		rows, err := s.db.QueryContext(ctx, "SELECT payload_json,event_hash FROM runtime_events WHERE event_type=? AND schedule_id=? AND created_at<=? ORDER BY event_sequence", portfolioNightInputCashEvent, portfolioNightInputCashEvent+":"+q.TradingDate, stamp(q.Now))
		if err != nil {
			return err
		}
		defer rows.Close()
		found := false
		for rows.Next() {
			var raw, hash string
			if err = rows.Scan(&raw, &hash); err != nil {
				return err
			}
			var envelope struct {
				Observation PortfolioNightInputCash `json:"observation"`
			}
			if json.Unmarshal([]byte(raw), &envelope) != nil {
				return ErrConflict
			}
			value := envelope.Observation
			if value.ReleaseID == q.Binding.ReleaseID && value.ProgramSHA256 == q.Binding.ProgramSHA256 && value.TradingDate == q.TradingDate && !value.ObservedAt.Before(w.OpenAt) && value.LedgerRevision <= e.LedgerRevision && validNightFailureStage(value.FailureStage) && validNightFailureCode(value.ErrorCode) {
				found = true
				e.SelectionAction, e.CashCategory, e.DecisionReason = "cash", "tool_failure_cash", "night_input_failed"
				e.FailureStage, e.ErrorCode = value.FailureStage, value.ErrorCode
				e.SourceHashes = append(e.SourceHashes, hash)
			}
		}
		if err = rows.Err(); err != nil {
			return err
		}
		if !found {
			e.unknown("night_signal")
		}
	}
	if sources.NightSignalInvalidated {
		e.unknown("night_signal_invalidated")
	}
	if closed := sources.NightClosed; closed != nil {
		if closed.ReleaseID == q.Binding.ReleaseID && closed.ProgramSHA256 == q.Binding.ProgramSHA256 && closed.LedgerRevision <= e.LedgerRevision && !closed.CompletedAt.Before(w.CloseAt.Add(-5*time.Minute)) && !closed.CompletedAt.After(q.Now) {
			e.SessionClosed = true
			e.SourceHashes = append(e.SourceHashes, sources.NightClosedHash)
		} else {
			e.unknown("night_close_binding")
		}
	}
	if sources.NightClosedInvalidated {
		e.unknown("night_close_invalidated")
	}
	return nil
}

// representativeLeg is the first leg on the legs' net side, or the first leg
// when they offset exactly.
func representativeLeg(legs []agentpaper.DecisionLeg) (agentpaper.DecisionLeg, bool) {
	net := 0
	for _, leg := range legs {
		if leg.Side == agentpaper.SideBuy {
			net++
		} else if leg.Side == agentpaper.SideSell {
			net--
		}
	}
	for _, leg := range legs {
		if net > 0 && leg.Side == agentpaper.SideBuy || net < 0 && leg.Side == agentpaper.SideSell {
			return leg, true
		}
	}
	if len(legs) == 0 {
		return agentpaper.DecisionLeg{}, false
	}
	return legs[0], true
}
