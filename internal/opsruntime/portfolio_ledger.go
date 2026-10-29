package opsruntime

import (
	"bytes"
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
	Revision uint64                `json:"revision"`
	State    multidaypaper.Ledger  `json:"state"`
	Pending  *PortfolioOrderIntent `json:"pending_order_intent,omitempty"`
}

type PortfolioLedgerUpdate struct {
	ReleaseID            string
	CycleID              string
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
	Intent               *PortfolioOrderIntent
	CancelClientOrderID  string
	VirtualOpen          *PortfolioVirtualOpen
	VirtualClose         *multidaypaper.VirtualCloseConfirmation
}

// PortfolioVirtualOpen records day lots whose exposures offset each other, so
// no Broker order carries them. The account observation must be current and
// unchanged by the batch.
type PortfolioVirtualOpen struct {
	Account  multidaypaper.AccountSnapshot  `json:"account"`
	Requests []multidaypaper.OpenRequest    `json:"requests"`
	Fills    []multidaypaper.FilledPosition `json:"fills"`
}

type PortfolioOrderIntent struct {
	ClientOrderID       string                        `json:"client_order_id"`
	CycleID             string                        `json:"cycle_id"`
	TaskID              string                        `json:"task_id"`
	PositionEffect      string                        `json:"position_effect"`
	Lane                multidaypaper.Lane            `json:"lane"`
	PositionID          string                        `json:"position_id,omitempty"`
	AuthorizedAt        time.Time                     `json:"authorized_at"`
	Before              multidaypaper.AccountSnapshot `json:"before"`
	Opening             multidaypaper.OpenRequest     `json:"opening,omitempty"`
	RuleSHA256          string                        `json:"rule_sha256"`
	AuthorizationSHA256 string                        `json:"authorization_sha256"`
	StopPricePoints     float64                       `json:"stop_price_points,omitempty"`
	CostsTWD            float64                       `json:"costs_twd"`
	CloseReason         string                        `json:"close_reason,omitempty"`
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
		(input.Account != nil) != (input.Reason == "verified_account_snapshot") ||
		(input.Intent != nil) != (input.Reason == "authorized_order_intent") ||
		(input.CancelClientOrderID != "") != (input.Reason == "cancelled_order_intent" || input.Reason == "abandoned_unsubmitted_intent") ||
		(input.VirtualOpen != nil) != (input.Reason == "virtual_open") ||
		(input.VirtualClose != nil) != (input.Reason == "virtual_close") {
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
	case "virtual_open":
		if input.VirtualOpen.Account.CapturedAt.After(input.At) {
			return previous, ErrConflict
		}
		for _, request := range input.VirtualOpen.Requests {
			if request.OpenedAt.After(input.At) {
				return previous, ErrConflict
			}
		}
		return previous.WithVirtualOpen(input.VirtualOpen.Account, input.VirtualOpen.Requests, input.VirtualOpen.Fills)
	case "virtual_close":
		if input.VirtualClose.ObservedAt.After(input.At) || input.VirtualClose.After.CapturedAt.After(input.At) {
			return previous, ErrConflict
		}
		return previous.WithVirtualClose(*input.VirtualClose)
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
	case "authorized_order_intent", "cancelled_order_intent", "abandoned_unsubmitted_intent":
		return previous, nil
	default:
		return previous, ErrConflict
	}
}

func (s *Store) PortfolioLedger(ctx context.Context) (PortfolioLedger, bool, error) {
	return readPortfolioLedger(ctx, s.db)
}

// PortfolioLedgerOwner names the Release and the program SHA that wrote the
// latest ledger revision. Safety uses it to find the risk-reducing program
// that owns held lots when the Host's daily Context cannot be read.
func (s *Store) PortfolioLedgerOwner(ctx context.Context) (releaseID, programSHA256 string, found bool, err error) {
	if s == nil {
		return "", "", false, ErrConflict
	}
	var raw string
	err = s.db.QueryRowContext(ctx, "SELECT release_id, payload_json FROM runtime_events WHERE event_type=? AND schedule_id=? ORDER BY event_sequence DESC LIMIT 1", portfolioLedgerEvent, portfolioLedgerKey).Scan(&releaseID, &raw)
	if errors.Is(err, sql.ErrNoRows) {
		return "", "", false, nil
	}
	if err != nil {
		return "", "", false, err
	}
	var payload struct {
		SourceSHA256 string `json:"source_sha256"`
	}
	if json.Unmarshal([]byte(raw), &payload) != nil || !validIdentifier(releaseID) || !sha256Pattern.MatchString(payload.SourceSHA256) {
		return "", "", false, ErrConflict
	}
	return releaseID, payload.SourceSHA256, true, nil
}

// VerifyPortfolioRelease prevents a command from creating Broker capability
// before the canonical control plane has activated the exact release ID.
func (s *Store) VerifyPortfolioRelease(ctx context.Context, releaseID string) error {
	if s == nil || !validIdentifier(releaseID) {
		return ErrConflict
	}
	var state string
	if err := s.db.QueryRowContext(ctx, "SELECT state FROM releases WHERE release_id=?", releaseID).Scan(&state); err != nil || state != "canary" {
		return fmt.Errorf("%w: an active Paper release is required", ErrConflict)
	}
	return nil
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
	if json.Unmarshal([]byte(raw), &value) != nil || value.Schema != 1 || value.Ledger.Revision == 0 || value.Ledger.State.Validate() != nil || !validPortfolioPending(value.Ledger) {
		return PortfolioLedger{}, false, fmt.Errorf("%w: portfolio ledger is invalid", ErrConflict)
	}
	return value.Ledger, true, nil
}

// RecordPortfolioLedger appends a confirmed domain transition. The expected
// revision prevents a session, safety worker or restarted process from silently
// overwriting another transition; an original event is never updated or deleted.
func (s *Store) RecordPortfolioLedger(ctx context.Context, input PortfolioLedgerUpdate) (PortfolioLedger, error) {
	if input.At.IsZero() || !validIdentifier(input.ReleaseID) || !validIdentifier(input.CycleID) || !sha256Pattern.MatchString(input.SourceSHA256) {
		return PortfolioLedger{}, ErrConflict
	}
	switch input.Reason {
	case "initial_reconciliation", "confirmed_open", "confirmed_close", "completed_trading_date", "completed_trend_reset", "verified_account_snapshot", "authorized_order_intent", "cancelled_order_intent", "abandoned_unsubmitted_intent", "virtual_open", "virtual_close":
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
	updated := PortfolioLedger{Revision: previous.Revision + 1, State: state, Pending: previous.Pending}
	switch input.Reason {
	case "authorized_order_intent":
		if previous.Pending != nil || !validPortfolioIntent(previous.State, *input.Intent, input.At) {
			return PortfolioLedger{}, fmt.Errorf("%w: invalid portfolio order intent", ErrConflict)
		}
		copy := *input.Intent
		updated.Pending = &copy
	case "confirmed_open":
		if !pendingMatchesOpen(previous.Pending, input.Open) {
			return PortfolioLedger{}, fmt.Errorf("%w: confirmed open lacks its authorized intent", ErrConflict)
		}
		updated.Pending = nil
	case "confirmed_close":
		if !pendingMatchesClose(previous.Pending, input.Close) {
			return PortfolioLedger{}, fmt.Errorf("%w: confirmed close lacks its authorized intent", ErrConflict)
		}
		updated.Pending = nil
	case "cancelled_order_intent", "abandoned_unsubmitted_intent":
		if previous.Pending == nil || previous.Pending.ClientOrderID != input.CancelClientOrderID {
			return PortfolioLedger{}, fmt.Errorf("%w: cancelled intent identity differs", ErrConflict)
		}
		updated.Pending = nil
	default:
		if previous.Pending != nil && input.Reason != "verified_account_snapshot" {
			return PortfolioLedger{}, fmt.Errorf("%w: portfolio order intent is pending", ErrConflict)
		}
	}
	if err := s.recordEvent(ctx, tx, portfolioLedgerEvent, input.ReleaseID, input.CycleID, portfolioLedgerKey, map[string]any{"portfolio_ledger_schema_version": 1, "ledger": updated, "reason": input.Reason, "source_sha256": input.SourceSHA256, "transition": input}, input.At); err != nil {
		return PortfolioLedger{}, err
	}
	if err := tx.Commit(); err != nil {
		return PortfolioLedger{}, err
	}
	return updated, nil
}

func validPortfolioPending(ledger PortfolioLedger) bool {
	return ledger.Pending == nil || validPortfolioIntent(ledger.State, *ledger.Pending, ledger.Pending.AuthorizedAt)
}

func validPortfolioIntent(state multidaypaper.Ledger, intent PortfolioOrderIntent, at time.Time) bool {
	if !validIdentifier(intent.ClientOrderID) || !validIdentifier(intent.CycleID) || !validIdentifier(intent.TaskID) || !sha256Pattern.MatchString(intent.RuleSHA256) || !sha256Pattern.MatchString(intent.AuthorizationSHA256) || intent.AuthorizedAt.IsZero() || intent.AuthorizedAt.After(at) || intent.CostsTWD < 80 {
		return false
	}
	if _, err := state.ObserveVerifiedAccount(intent.Before, intent.AuthorizedAt); err != nil {
		return false
	}
	switch intent.PositionEffect {
	case "Open":
		if intent.Lane != intent.Opening.Lane || intent.StopPricePoints <= 0 || intent.CloseReason != "" {
			return false
		}
		return multidaypaper.GateNewRisk(state.Book(), intent.Before, intent.Opening).Allowed
	case "Close":
		if intent.StopPricePoints != 0 || intent.Opening.PositionID != "" || intent.CloseReason == "" {
			return false
		}
		// A Close order retires one lot. A multi-day lot must be on the
		// account's net side; a day lot may also be an offset lot leaving by
		// its own order (a Risk-authorized offset exit).
		book := state.Book()
		held, ok := book.Position(intent.PositionID)
		return ok && held.Lane == intent.Lane && (held.Lane == multidaypaper.DayLane || book.NetByContract()[held.ContractID]*held.Exposure() > 0)
	default:
		return false
	}
}

func pendingMatchesOpen(intent *PortfolioOrderIntent, confirmation *PortfolioOpenConfirmation) bool {
	return intent != nil && confirmation != nil && intent.PositionEffect == "Open" && intent.ClientOrderID == confirmation.Fill.EntryOrderID && intent.CycleID == confirmation.Fill.EntryCycleID && intent.TaskID == confirmation.Fill.OwnerTaskID && intent.RuleSHA256 == confirmation.Fill.RuleSHA && intent.StopPricePoints == confirmation.Fill.StopPricePoints && intent.CostsTWD == confirmation.Fill.CostsTWD && samePortfolioFact(intent.Before, confirmation.Before) && samePortfolioFact(intent.Opening, confirmation.Request)
}

func pendingMatchesClose(intent *PortfolioOrderIntent, confirmation *multidaypaper.CloseConfirmation) bool {
	return intent != nil && confirmation != nil && intent.PositionEffect == "Close" && intent.ClientOrderID == confirmation.CloseOrderID && intent.Lane == confirmation.Lane && intent.PositionID == confirmation.PositionID
}

func samePortfolioFact(left, right any) bool {
	leftRaw, leftErr := json.Marshal(left)
	rightRaw, rightErr := json.Marshal(right)
	return leftErr == nil && rightErr == nil && bytes.Equal(leftRaw, rightRaw)
}
