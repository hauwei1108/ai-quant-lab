package opsruntime

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

const portfolioLedgerEvent = "paper.portfolio_ledger"
const portfolioLedgerKey = "tmf-paper-portfolio"

type PortfolioLedger struct {
	Revision uint64               `json:"revision"`
	State    multidaypaper.Ledger `json:"state"`
}

type PortfolioLedgerUpdate struct {
	ReleaseID            string
	ExpectedRevision     uint64
	Reason               string
	SourceSHA256         string
	At                   time.Time
	InitialState         *multidaypaper.Ledger
	Open                 *PortfolioOpenConfirmation
	Close                *multidaypaper.CloseConfirmation
	TradingDate          string
	SessionClosedAt      time.Time
	ResetStrategyID      string
	ResetStrategyVersion string
	ResetObservedAt      time.Time
	Account              *multidaypaper.AccountSnapshot
}

type PortfolioOpenConfirmation struct {
	Before  multidaypaper.AccountSnapshot
	Request multidaypaper.OpenRequest
	After   multidaypaper.AccountSnapshot
	Fill    multidaypaper.FilledPosition
}

func applyPortfolioTransition(previous multidaypaper.Ledger, input PortfolioLedgerUpdate) (multidaypaper.Ledger, error) {
	// Each event carries only its own facts. Callers cannot replace the ledger
	// with an arbitrary valid projection under an unrelated event reason.
	if (input.InitialState != nil) != (input.Reason == "initial_reconciliation") ||
		(input.Open != nil) != (input.Reason == "confirmed_open") ||
		(input.Close != nil) != (input.Reason == "confirmed_close") ||
		(input.TradingDate != "" || !input.SessionClosedAt.IsZero()) != (input.Reason == "completed_trading_date") ||
		(input.ResetStrategyID != "" || input.ResetStrategyVersion != "" || !input.ResetObservedAt.IsZero()) != (input.Reason == "completed_trend_reset") ||
		(input.Account != nil) != (input.Reason == "verified_account_snapshot") {
		return previous, ErrConflict
	}
	switch input.Reason {
	case "initial_reconciliation":
		if len(input.InitialState.Positions) != 0 || input.InitialState.AccountHighWaterTWD != 0 || input.InitialState.Validate() != nil {
			return previous, ErrConflict
		}
		return *input.InitialState, nil
	case "confirmed_open":
		if input.Open.Request.OpenedAt.After(input.At) || input.Open.After.CapturedAt.After(input.At) {
			return previous, ErrConflict
		}
		return previous.WithConfirmedOpen(input.Open.Before, input.Open.Request, input.Open.After, input.Open.Fill)
	case "confirmed_close":
		if input.Close.FilledAt.After(input.At) || input.Close.After.CapturedAt.After(input.At) {
			return previous, ErrConflict
		}
		return previous.WithConfirmedClose(*input.Close)
	case "completed_trading_date":
		if input.SessionClosedAt.After(input.At) {
			return previous, ErrConflict
		}
		return previous.CountCompletedTradingDate(input.TradingDate, input.SessionClosedAt)
	case "completed_trend_reset":
		if input.ResetStrategyID == "" || input.ResetStrategyVersion == "" || input.ResetObservedAt.IsZero() || input.ResetObservedAt.After(input.At) {
			return previous, ErrConflict
		}
		return previous.ObserveTrendReset(input.ResetStrategyID, input.ResetStrategyVersion, input.ResetObservedAt, true), nil
	case "verified_account_snapshot":
		return previous.ObserveVerifiedAccount(*input.Account, input.At)
	default:
		return previous, ErrConflict
	}
}

func (s *Store) PortfolioLedger(ctx context.Context) (PortfolioLedger, bool, error) {
	return readPortfolioLedger(ctx, s.db)
}

type ledgerReader interface {
	QueryRowContext(context.Context, string, ...any) *sql.Row
}

func readPortfolioLedger(ctx context.Context, reader ledgerReader) (PortfolioLedger, bool, error) {
	var raw string
	err := reader.QueryRowContext(ctx, "SELECT payload_json FROM runtime_events WHERE event_type=? AND schedule_id=? ORDER BY event_sequence DESC LIMIT 1", portfolioLedgerEvent, portfolioLedgerKey).Scan(&raw)
	if errors.Is(err, sql.ErrNoRows) {
		return PortfolioLedger{}, false, nil
	}
	if err != nil {
		return PortfolioLedger{}, false, err
	}
	var value struct {
		Schema int             `json:"portfolio_ledger_schema_version"`
		Ledger PortfolioLedger `json:"ledger"`
	}
	if json.Unmarshal([]byte(raw), &value) != nil || value.Schema != 1 || value.Ledger.Revision == 0 || value.Ledger.State.Validate() != nil {
		return PortfolioLedger{}, false, fmt.Errorf("%w: portfolio ledger is invalid", ErrConflict)
	}
	return value.Ledger, true, nil
}

// RecordPortfolioLedger appends a confirmed domain transition. The expected
// revision prevents a session, safety worker or restarted process from silently
// overwriting another transition; an original event is never updated or deleted.
func (s *Store) RecordPortfolioLedger(ctx context.Context, input PortfolioLedgerUpdate) (PortfolioLedger, error) {
	if input.At.IsZero() || !validIdentifier(input.ReleaseID) || !sha256Pattern.MatchString(input.SourceSHA256) {
		return PortfolioLedger{}, ErrConflict
	}
	switch input.Reason {
	case "initial_reconciliation", "confirmed_open", "confirmed_close", "completed_trading_date", "completed_trend_reset", "verified_account_snapshot":
	default:
		return PortfolioLedger{}, ErrConflict
	}
	tx, err := s.begin(ctx)
	if err != nil {
		return PortfolioLedger{}, err
	}
	defer tx.Rollback()
	var releaseState string
	if err := tx.QueryRowContext(ctx, "SELECT state FROM releases WHERE release_id=?", input.ReleaseID).Scan(&releaseState); err != nil || releaseState != "canary" {
		return PortfolioLedger{}, fmt.Errorf("%w: an active Paper release is required", ErrConflict)
	}
	previous, found, err := readPortfolioLedger(ctx, tx)
	if err != nil || previous.Revision != input.ExpectedRevision || found == (input.Reason == "initial_reconciliation") {
		return PortfolioLedger{}, fmt.Errorf("%w: portfolio revision or initialization differs", ErrConflict)
	}
	state, err := applyPortfolioTransition(previous.State, input)
	if err != nil || state.Validate() != nil {
		return PortfolioLedger{}, fmt.Errorf("%w: invalid portfolio transition", ErrConflict)
	}
	updated := PortfolioLedger{Revision: previous.Revision + 1, State: state}
	if err := s.recordEvent(ctx, tx, portfolioLedgerEvent, input.ReleaseID, "", portfolioLedgerKey, map[string]any{"portfolio_ledger_schema_version": 1, "ledger": updated, "reason": input.Reason, "source_sha256": input.SourceSHA256, "transition": input}, input.At); err != nil {
		return PortfolioLedger{}, err
	}
	if err := tx.Commit(); err != nil {
		return PortfolioLedger{}, err
	}
	return updated, nil
}
