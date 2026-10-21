package agentpaperexecution

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
)

// PortfolioLedgerStore is the narrow persistent boundary used by the
// portfolio caller. The production implementation is opsruntime.Store.
type PortfolioLedgerStore interface {
	PortfolioLedger(context.Context) (opsruntime.PortfolioLedger, bool, error)
	RecordPortfolioLedger(context.Context, opsruntime.PortfolioLedgerUpdate) (opsruntime.PortfolioLedger, error)
}

type portfolioCloseRecoveryVerifier interface {
	VerifyCancelledClose(context.Context, string, Side) error
}

type PortfolioCallerConfig struct {
	ReleaseID           string
	CycleID             string
	SourceSHA256        string
	Broker              Broker
	Store               PortfolioLedgerStore
	Now                 func() time.Time
	ObserveSnapshotRead SnapshotReadObserver
}

// PortfolioEvaluation freezes the exact Book and Broker account observation
// used by Risk. A later fill can only be recorded while ownership is unchanged;
// harmless account-high-water observations may advance the ledger revision.
type PortfolioEvaluation struct {
	Decision paperrisk.Decision
	Ledger   opsruntime.PortfolioLedger
	Request  paperrisk.TMFPortfolioRequest
}

type PortfolioExecutionResult struct {
	Decision paperrisk.Decision
	State    string
	Ledger   opsruntime.PortfolioLedger
}

// PortfolioCaller joins existing Broker, portfolio Risk, and append-only
// ledger boundaries. It executes an already-specified order but never selects
// a strategy or changes a Risk decision.
type PortfolioCaller struct {
	config PortfolioCallerConfig
}

func NewPortfolioCaller(config PortfolioCallerConfig) (*PortfolioCaller, error) {
	if config.ReleaseID == "" || config.CycleID == "" || !sha256Pattern.MatchString(config.SourceSHA256) || config.Broker == nil || config.Store == nil {
		return nil, ErrInvalidRequest
	}
	if config.Now == nil {
		config.Now = time.Now
	}
	return &PortfolioCaller{config: config}, nil
}

// Evaluate replaces all caller-supplied account and Book fields with current
// Broker and SQLite facts before invoking the existing portfolio Risk policy.
func (c *PortfolioCaller) Evaluate(ctx context.Context, request paperrisk.TMFPortfolioRequest) (PortfolioEvaluation, error) {
	if c == nil || request.Risk.Order.PositionEffect != paperrisk.PositionEffectOpen && request.Risk.Order.PositionEffect != paperrisk.PositionEffectClose {
		return PortfolioEvaluation{}, ErrInvalidRequest
	}
	ledger, broker, account, at, err := c.sync(ctx, true)
	if err != nil {
		return PortfolioEvaluation{}, err
	}
	request.Book = ledger.State.Book()
	request.Account = account
	request.Risk.EvaluatedAt = at
	request.Risk.Snapshot = paperrisk.TMFAccountSnapshot{
		SourceTool:            "broker",
		Verified:              true,
		AsOf:                  account.CapturedAt,
		EquityTWD:             float64(account.VerifiedEquityTWD),
		AccountHighWaterTWD:   float64(ledger.State.AccountHighWaterTWD),
		AvailableMarginTWD:    math.Floor(broker.AvailableMarginTWD),
		CurrentTotalContracts: broker.CurrentTotalContracts,
		DailyRealizedPNLTWD:   broker.DailyRealizedPNLTWD,
		DailyUnrealizedPNLTWD: broker.DailyUnrealizedPNLTWD,
		ActiveStopConditions:  append([]string(nil), account.ActiveStopConditions...),
	}
	if request.Risk.Order.PositionEffect == paperrisk.PositionEffectOpen {
		request.Opening.OpenedAt = at
	}
	decision, err := paperrisk.EvaluateTMFPortfolio(ctx, request)
	if err != nil {
		return PortfolioEvaluation{}, err
	}
	return PortfolioEvaluation{Decision: decision, Ledger: ledger, Request: request}, nil
}

// ReconcileAccount verifies the complete Broker net against strategy ownership
// and appends the verified account observation without authorizing an order.
func (c *PortfolioCaller) ReconcileAccount(ctx context.Context) (opsruntime.PortfolioLedger, error) {
	ledger, _, err := c.ObserveAccount(ctx)
	return ledger, err
}

func (c *PortfolioCaller) ObserveAccount(ctx context.Context) (opsruntime.PortfolioLedger, multidaypaper.AccountSnapshot, error) {
	if c == nil {
		return opsruntime.PortfolioLedger{}, multidaypaper.AccountSnapshot{}, ErrInvalidRequest
	}
	ledger, _, account, _, err := c.sync(ctx, true)
	return ledger, account, err
}

// Authorize writes the exact Risk-approved intent before any Broker submit.
// A restart can therefore finish reconciliation without recreating a decision.
func (c *PortfolioCaller) Authorize(ctx context.Context, clientOrderID, closeReason string, request paperrisk.TMFPortfolioRequest) (PortfolioEvaluation, error) {
	if c == nil || clientOrderID == "" {
		return PortfolioEvaluation{}, ErrInvalidRequest
	}
	evaluated, err := c.Evaluate(ctx, request)
	if err != nil || !evaluated.Decision.Allowed() {
		return evaluated, err
	}
	risk := evaluated.Request.Risk
	if risk.Order.PositionEffect == paperrisk.PositionEffectOpen && closeReason != "" || risk.Order.PositionEffect == paperrisk.PositionEffectClose && closeReason == "" {
		return PortfolioEvaluation{}, ErrInvalidRequest
	}
	order, err := portfolioAuthorizedOrder(c.config.CycleID, clientOrderID, evaluated)
	if err != nil {
		return PortfolioEvaluation{}, err
	}
	preparer, ok := c.config.Broker.(preparedOrderBroker)
	if !ok {
		return PortfolioEvaluation{}, ErrInvalidRequest
	}
	prepared, err := preparer.PrepareOrder(order)
	if err != nil {
		return PortfolioEvaluation{}, err
	}
	intent := opsruntime.PortfolioOrderIntent{
		ClientOrderID: clientOrderID, CycleID: c.config.CycleID, TaskID: string(risk.Context.TaskID), PositionEffect: string(risk.Order.PositionEffect),
		Lane: evaluated.Request.Opening.Lane, AuthorizedAt: risk.EvaluatedAt, Before: evaluated.Request.Account,
		Opening: evaluated.Request.Opening, RuleSHA256: risk.Evidence.SHA256(), AuthorizationSHA256: prepared.AuthorizationSHA256, CostsTWD: risk.Order.CostsTWD,
	}
	if risk.Order.PositionEffect == paperrisk.PositionEffectOpen {
		intent.StopPricePoints = risk.Order.ProtectiveStopTWD
	} else {
		intent.Lane = evaluated.Request.CloseLane
		intent.Opening = multidaypaper.OpenRequest{}
		intent.CloseReason = closeReason
	}
	updated, err := c.config.Store.RecordPortfolioLedger(ctx, opsruntime.PortfolioLedgerUpdate{
		ReleaseID: c.config.ReleaseID, CycleID: c.config.CycleID, ExpectedRevision: evaluated.Ledger.Revision, Reason: "authorized_order_intent", SourceSHA256: c.config.SourceSHA256, At: risk.EvaluatedAt, Intent: &intent,
	})
	if err != nil {
		return PortfolioEvaluation{}, err
	}
	evaluated.Ledger = updated
	return evaluated, nil
}

// Execute persists Risk authorization before the first Broker submit and can
// resume the same prepared order after a process restart.
func (c *PortfolioCaller) Execute(ctx context.Context, clientOrderID, closeReason string, request paperrisk.TMFPortfolioRequest) (PortfolioExecutionResult, error) {
	if c == nil || clientOrderID == "" {
		return PortfolioExecutionResult{}, ErrInvalidRequest
	}
	ledger, found, err := c.config.Store.PortfolioLedger(ctx)
	if err != nil {
		return PortfolioExecutionResult{}, err
	}
	var decision paperrisk.Decision
	if !found || ledger.Pending == nil {
		if request.Risk.Order.PositionEffect == paperrisk.PositionEffectClose {
			clientOrderID, err = c.closeClientOrderID(ctx, clientOrderID, request)
			if err != nil {
				return PortfolioExecutionResult{State: "recovery_required", Ledger: ledger}, err
			}
		}
		evaluated, authorizeErr := c.Authorize(ctx, clientOrderID, closeReason, request)
		if authorizeErr != nil || !evaluated.Decision.Allowed() {
			return PortfolioExecutionResult{Decision: evaluated.Decision, State: "rejected", Ledger: evaluated.Ledger}, authorizeErr
		}
		decision, ledger = evaluated.Decision, evaluated.Ledger
	} else if ledger.Pending.ClientOrderID != clientOrderID {
		return PortfolioExecutionResult{}, fmt.Errorf("%w: another portfolio order is pending", opsruntime.ErrConflict)
	}
	state, updated, err := c.executePending(ctx, ledger)
	return PortfolioExecutionResult{Decision: decision, State: state, Ledger: updated}, err
}

// One recovery slot is shared by the cycle. A known slot is never adopted
// without its existing durable pending intent; Execute handles that above.
// The primary's terminal state and immutable order identity must be proven
// before Authorize obtains a fresh account snapshot and a new Risk decision.
func (c *PortfolioCaller) closeClientOrderID(ctx context.Context, primary string, request paperrisk.TMFPortfolioRequest) (string, error) {
	if !c.config.Broker.KnownOrder(primary) {
		return primary, nil
	}
	expected := c.config.CycleID + "-day-exit"
	if request.CloseLane == multidaypaper.MultiDayLane {
		expected = c.config.CycleID + "-multi-day-exit"
	} else if request.CloseLane != multidaypaper.DayLane {
		return "", ErrInvalidRequest
	} else if request.Risk.Order.Session == "night" {
		expected = c.config.CycleID + "-exit"
	}
	if primary != expected {
		return "", ErrBrokerStateUnknown
	}
	recovery := c.config.CycleID + "-recovery-exit"
	if c.config.Broker.KnownOrder(recovery) {
		return "", ErrBrokerStateUnknown
	}
	verifier, ok := c.config.Broker.(portfolioCloseRecoveryVerifier)
	if !ok {
		return "", ErrBrokerStateUnknown
	}
	if err := verifier.VerifyCancelledClose(ctx, primary, Side(request.Risk.Order.Side)); err != nil {
		return "", errors.Join(ErrBrokerStateUnknown, err)
	}
	return recovery, nil
}

// ConfirmOpen records strategy ownership only after the Broker reports a
// verified fill and a later account snapshot matches the expected net.
func (c *PortfolioCaller) ConfirmOpen(ctx context.Context, clientOrderID string) (opsruntime.PortfolioLedger, error) {
	if c == nil || clientOrderID == "" {
		return opsruntime.PortfolioLedger{}, ErrInvalidRequest
	}
	current, intent, err := c.pending(ctx, clientOrderID, "Open")
	if err != nil {
		return opsruntime.PortfolioLedger{}, err
	}
	status, err := verifiedOrder(ctx, c.config.Broker, clientOrderID)
	if err != nil || !validPortfolioFill(status, clientOrderID) {
		return opsruntime.PortfolioLedger{}, errors.Join(ErrBrokerStateUnknown, err)
	}
	afterRaw, err := snapshotForNewRisk(ctx, c.config.Broker, c.config.CycleID, c.config.ObserveSnapshotRead)
	if err != nil {
		return opsruntime.PortfolioLedger{}, errors.Join(ErrBrokerStateUnknown, err)
	}
	at := c.config.Now()
	latest, found, err := c.config.Store.PortfolioLedger(ctx)
	if err != nil || !found || latest.Pending == nil || latest.Pending.ClientOrderID != clientOrderID || !samePortfolioBook(latest.State.Book(), current.State.Book()) {
		return opsruntime.PortfolioLedger{}, fmt.Errorf("%w: portfolio changed after risk evaluation", opsruntime.ErrConflict)
	}
	fill := multidaypaper.FilledPosition{
		OwnerTaskID:      intent.TaskID,
		EntryCycleID:     intent.CycleID,
		EntryOrderID:     clientOrderID,
		FillEvidenceSHA:  status.LastEventSHA256,
		RuleSHA:          intent.RuleSHA256,
		EntryPricePoints: status.FillPriceTWD,
		StopPricePoints:  intent.StopPricePoints,
		CostsTWD:         intent.CostsTWD,
	}
	preliminaryRaw, err := portfolioPaperCapital(afterRaw, current.State)
	if err != nil {
		return opsruntime.PortfolioLedger{}, err
	}
	preliminaryAfter, err := portfolioAccountSnapshot(preliminaryRaw, at)
	if err != nil || preliminaryAfter.CapturedAt.Before(status.FilledAt) {
		return opsruntime.PortfolioLedger{}, ErrBrokerStateUnknown
	}
	projected, err := current.State.WithConfirmedOpen(intent.Before, intent.Opening, preliminaryAfter, fill)
	if err != nil {
		return opsruntime.PortfolioLedger{}, err
	}
	afterRaw, err = portfolioPaperCapital(afterRaw, projected)
	if err != nil {
		return opsruntime.PortfolioLedger{}, err
	}
	after, err := portfolioAccountSnapshot(afterRaw, at)
	if err != nil || after.CapturedAt.Before(status.FilledAt) {
		return opsruntime.PortfolioLedger{}, ErrBrokerStateUnknown
	}
	return c.config.Store.RecordPortfolioLedger(ctx, opsruntime.PortfolioLedgerUpdate{
		ReleaseID: c.config.ReleaseID, CycleID: c.config.CycleID, ExpectedRevision: latest.Revision, Reason: "confirmed_open", SourceSHA256: c.config.SourceSHA256, At: at,
		Open: &opsruntime.PortfolioOpenConfirmation{Before: intent.Before, Request: intent.Opening, After: after, Fill: fill},
	})
}

// ConfirmClose removes only the Risk-authorized lane after a verified fill and
// a matching post-trade account snapshot. Other lane ownership is preserved.
func (c *PortfolioCaller) ConfirmClose(ctx context.Context, clientOrderID string) (opsruntime.PortfolioLedger, error) {
	if c == nil || clientOrderID == "" {
		return opsruntime.PortfolioLedger{}, ErrInvalidRequest
	}
	current, intent, err := c.pending(ctx, clientOrderID, "Close")
	if err != nil {
		return opsruntime.PortfolioLedger{}, err
	}
	status, err := verifiedOrder(ctx, c.config.Broker, clientOrderID)
	if err != nil || !validPortfolioFill(status, clientOrderID) {
		return opsruntime.PortfolioLedger{}, errors.Join(ErrBrokerStateUnknown, err)
	}
	afterRaw, err := snapshotForNewRisk(ctx, c.config.Broker, c.config.CycleID, c.config.ObserveSnapshotRead)
	if err != nil {
		return opsruntime.PortfolioLedger{}, errors.Join(ErrBrokerStateUnknown, err)
	}
	at := c.config.Now()
	latest, found, err := c.config.Store.PortfolioLedger(ctx)
	if err != nil || !found || latest.Pending == nil || latest.Pending.ClientOrderID != clientOrderID || !samePortfolioBook(latest.State.Book(), current.State.Book()) {
		return opsruntime.PortfolioLedger{}, fmt.Errorf("%w: portfolio changed after risk evaluation", opsruntime.ErrConflict)
	}
	held := current.State.Book().Day
	if intent.Lane == multidaypaper.MultiDayLane {
		held = current.State.Book().MultiDay
	}
	if held == nil {
		return opsruntime.PortfolioLedger{}, ErrInvalidRequest
	}
	var entryOrderID string
	for _, position := range current.State.Positions {
		if position.Risk.PositionID == held.PositionID && position.Risk.Lane == held.Lane {
			entryOrderID = position.EntryOrderID
		}
	}
	if entryOrderID == "" {
		return opsruntime.PortfolioLedger{}, ErrBrokerStateUnknown
	}
	placeholderAfter := multidaypaper.AccountSnapshot{
		SnapshotID: afterRaw.SnapshotID, CapturedAt: afterRaw.AsOf, VerifiedEquityTWD: 1, EquityVerified: true, Reconciled: true,
		NetByContract: copyContractNet(afterRaw.NetByContract), ActiveStopConditions: append([]string(nil), afterRaw.ActiveStopConditions...),
	}
	projectedClose := multidaypaper.CloseConfirmation{
		Lane: intent.Lane, PositionID: held.PositionID, EntryOrderID: entryOrderID,
		CloseOrderID: clientOrderID, FillEvidenceSHA: status.LastEventSHA256, FilledQuantity: status.FilledQuantity,
		FilledAt: status.FilledAt, ExitPricePoints: status.FillPriceTWD, Reason: intent.CloseReason, After: placeholderAfter,
	}
	projected, err := current.State.WithConfirmedClose(projectedClose)
	if err != nil {
		return opsruntime.PortfolioLedger{}, err
	}
	afterRaw, err = portfolioPaperCapital(afterRaw, projected)
	if err != nil {
		return opsruntime.PortfolioLedger{}, err
	}
	after, err := portfolioAccountSnapshot(afterRaw, at)
	if err != nil || after.CapturedAt.Before(status.FilledAt) {
		return opsruntime.PortfolioLedger{}, ErrBrokerStateUnknown
	}
	close := projectedClose
	close.After = after
	return c.config.Store.RecordPortfolioLedger(ctx, opsruntime.PortfolioLedgerUpdate{
		ReleaseID: c.config.ReleaseID, CycleID: c.config.CycleID, ExpectedRevision: latest.Revision, Reason: "confirmed_close", SourceSHA256: c.config.SourceSHA256, At: at, Close: &close,
	})
}

func (c *PortfolioCaller) executePending(ctx context.Context, ledger opsruntime.PortfolioLedger) (string, opsruntime.PortfolioLedger, error) {
	if ledger.Pending == nil {
		return "", opsruntime.PortfolioLedger{}, ErrInvalidRequest
	}
	intent := *ledger.Pending
	if !c.config.Broker.KnownOrder(intent.ClientOrderID) {
		preparer, ok := c.config.Broker.(preparedOrderBroker)
		if !ok {
			return "", ledger, ErrInvalidRequest
		}
		prepared := PreparedOrder{ClientOrderID: intent.ClientOrderID, AuthorizationSHA256: intent.AuthorizationSHA256}
		if status, err := preparer.SubmitPrepared(ctx, prepared); err != nil || !validOrderIdentity(status, intent.ClientOrderID) {
			if _, verifyErr := verifiedOrderState(ctx, c.config.Broker, intent.ClientOrderID); verifyErr != nil {
				return "unknown", ledger, errors.Join(ErrBrokerStateUnknown, err, verifyErr)
			}
		}
	}
	status, err := verifiedOrderState(ctx, c.config.Broker, intent.ClientOrderID)
	if err != nil {
		return "unknown", ledger, err
	}
	switch status.State {
	case "submitted":
		return "submitted", ledger, nil
	case "cancelled":
		updated, confirmErr := c.ConfirmCancelled(ctx, intent.ClientOrderID)
		return "cancelled", updated, confirmErr
	case "filled":
		if intent.PositionEffect == "Open" {
			updated, confirmErr := c.ConfirmOpen(ctx, intent.ClientOrderID)
			return "filled", updated, confirmErr
		}
		updated, confirmErr := c.ConfirmClose(ctx, intent.ClientOrderID)
		return "filled", updated, confirmErr
	default:
		return "unknown", ledger, ErrBrokerStateUnknown
	}
}

// ConfirmCancelled clears a persisted intent only after the Broker proves the
// order is terminal and unfilled.
func (c *PortfolioCaller) ConfirmCancelled(ctx context.Context, clientOrderID string) (opsruntime.PortfolioLedger, error) {
	if c == nil || clientOrderID == "" {
		return opsruntime.PortfolioLedger{}, ErrInvalidRequest
	}
	current, _, err := c.pending(ctx, clientOrderID, "")
	if err != nil {
		return opsruntime.PortfolioLedger{}, err
	}
	status, err := verifiedOrderState(ctx, c.config.Broker, clientOrderID)
	if err != nil || status.State != "cancelled" || status.Filled || status.FilledQuantity != 0 || status.FillPriceTWD != 0 || !status.FilledAt.IsZero() || !status.ExternalVerified {
		return opsruntime.PortfolioLedger{}, errors.Join(ErrBrokerStateUnknown, err)
	}
	return c.config.Store.RecordPortfolioLedger(ctx, opsruntime.PortfolioLedgerUpdate{ReleaseID: c.config.ReleaseID, CycleID: c.config.CycleID, ExpectedRevision: current.Revision, Reason: "cancelled_order_intent", SourceSHA256: c.config.SourceSHA256, At: c.config.Now(), CancelClientOrderID: clientOrderID})
}

// CancelPending reduces risk without evaluating new strategy input. A fill
// racing the cancellation is reconciled into the ledger instead of being
// mistaken for a cancelled order.
func (c *PortfolioCaller) CancelPending(ctx context.Context) (opsruntime.PortfolioLedger, error) {
	if c == nil {
		return opsruntime.PortfolioLedger{}, ErrInvalidRequest
	}
	ledger, found, err := c.config.Store.PortfolioLedger(ctx)
	if err != nil {
		return opsruntime.PortfolioLedger{}, err
	}
	if !found {
		initialized, _, _, _, syncErr := c.sync(ctx, true)
		return initialized, syncErr
	}
	if ledger.Pending == nil {
		return ledger, nil
	}
	intent := *ledger.Pending
	status, cancelErr := c.config.Broker.Cancel(ctx, intent.ClientOrderID)
	if cancelErr != nil || !validOrderIdentity(status, intent.ClientOrderID) {
		status, err = verifiedOrderState(ctx, c.config.Broker, intent.ClientOrderID)
		if err != nil {
			return opsruntime.PortfolioLedger{}, errors.Join(ErrBrokerStateUnknown, cancelErr, err)
		}
	} else {
		status, err = verifiedOrderState(ctx, c.config.Broker, intent.ClientOrderID)
		if err != nil {
			return opsruntime.PortfolioLedger{}, err
		}
	}
	switch status.State {
	case "cancelled":
		return c.ConfirmCancelled(ctx, intent.ClientOrderID)
	case "filled":
		if intent.PositionEffect == "Open" {
			return c.ConfirmOpen(ctx, intent.ClientOrderID)
		}
		return c.ConfirmClose(ctx, intent.ClientOrderID)
	default:
		return opsruntime.PortfolioLedger{}, ErrBrokerStateUnknown
	}
}

// AbandonUnsubmitted clears an intent only when no Broker request exists and
// the complete account still reconciles to the pre-submit Book.
func (c *PortfolioCaller) AbandonUnsubmitted(ctx context.Context) (opsruntime.PortfolioLedger, error) {
	if c == nil {
		return opsruntime.PortfolioLedger{}, ErrInvalidRequest
	}
	ledger, found, err := c.config.Store.PortfolioLedger(ctx)
	if err != nil || !found || ledger.Pending == nil {
		return opsruntime.PortfolioLedger{}, fmt.Errorf("%w: no unsubmitted intent", opsruntime.ErrConflict)
	}
	intent := *ledger.Pending
	if c.config.Broker.KnownOrder(intent.ClientOrderID) {
		return opsruntime.PortfolioLedger{}, ErrBrokerStateUnknown
	}
	ledger, _, err = c.ObserveAccount(ctx)
	if err != nil || ledger.Pending == nil || ledger.Pending.ClientOrderID != intent.ClientOrderID {
		return opsruntime.PortfolioLedger{}, errors.Join(ErrBrokerStateUnknown, err)
	}
	updated, err := c.config.Store.RecordPortfolioLedger(ctx, opsruntime.PortfolioLedgerUpdate{
		ReleaseID: c.config.ReleaseID, CycleID: c.config.CycleID, ExpectedRevision: ledger.Revision, Reason: "abandoned_unsubmitted_intent", SourceSHA256: c.config.SourceSHA256,
		At: c.config.Now(), CancelClientOrderID: intent.ClientOrderID,
	})
	if err != nil {
		return opsruntime.PortfolioLedger{}, err
	}
	preparer, ok := c.config.Broker.(preparedOrderBroker)
	if !ok {
		return updated, ErrInvalidRequest
	}
	prepared := PreparedOrder{ClientOrderID: intent.ClientOrderID, AuthorizationSHA256: intent.AuthorizationSHA256}
	if err = preparer.DiscardPrepared(prepared); err != nil {
		return updated, err
	}
	return updated, nil
}

func (c *PortfolioCaller) pending(ctx context.Context, clientOrderID, effect string) (opsruntime.PortfolioLedger, opsruntime.PortfolioOrderIntent, error) {
	ledger, found, err := c.config.Store.PortfolioLedger(ctx)
	if err != nil || !found || ledger.Pending == nil || ledger.Pending.ClientOrderID != clientOrderID || effect != "" && ledger.Pending.PositionEffect != effect {
		return opsruntime.PortfolioLedger{}, opsruntime.PortfolioOrderIntent{}, fmt.Errorf("%w: portfolio order intent is unavailable", opsruntime.ErrConflict)
	}
	return ledger, *ledger.Pending, nil
}

// sync reads the Broker, validates the verified account against the ledger and
// returns the current facts. recordAlways appends the verified account snapshot
// unconditionally (orders, explicit reconciliation, first observation); a
// routine risk poll passes false so an unchanged account within the heartbeat
// is validated but not written to the append-only chain again.
func (c *PortfolioCaller) sync(ctx context.Context, recordAlways bool) (opsruntime.PortfolioLedger, AccountSnapshot, multidaypaper.AccountSnapshot, time.Time, error) {
	broker, err := snapshotForNewRisk(ctx, c.config.Broker, c.config.CycleID, c.config.ObserveSnapshotRead)
	if err != nil {
		return opsruntime.PortfolioLedger{}, AccountSnapshot{}, multidaypaper.AccountSnapshot{}, time.Time{}, errors.Join(ErrBrokerStateUnknown, err)
	}
	at := c.config.Now()
	ledger, found, err := c.config.Store.PortfolioLedger(ctx)
	if err != nil {
		return opsruntime.PortfolioLedger{}, AccountSnapshot{}, multidaypaper.AccountSnapshot{}, time.Time{}, err
	}
	if !found {
		if broker.CurrentTotalContracts != 0 || len(broker.NetByContract) != 0 {
			return opsruntime.PortfolioLedger{}, AccountSnapshot{}, multidaypaper.AccountSnapshot{}, time.Time{}, ErrBrokerStateUnknown
		}
		initial := multidaypaper.Ledger{}
		ledger, err = c.config.Store.RecordPortfolioLedger(ctx, opsruntime.PortfolioLedgerUpdate{ReleaseID: c.config.ReleaseID, CycleID: c.config.CycleID, Reason: "initial_reconciliation", SourceSHA256: c.config.SourceSHA256, At: at, InitialState: &initial})
		if err != nil {
			return opsruntime.PortfolioLedger{}, AccountSnapshot{}, multidaypaper.AccountSnapshot{}, time.Time{}, err
		}
	}
	broker, err = portfolioPaperCapital(broker, ledger.State)
	if err != nil {
		return opsruntime.PortfolioLedger{}, AccountSnapshot{}, multidaypaper.AccountSnapshot{}, time.Time{}, err
	}
	account, err := portfolioAccountSnapshot(broker, at)
	if err != nil {
		return opsruntime.PortfolioLedger{}, AccountSnapshot{}, multidaypaper.AccountSnapshot{}, time.Time{}, err
	}
	if _, err = ledger.State.ObserveVerifiedAccount(account, at); err != nil {
		return opsruntime.PortfolioLedger{}, AccountSnapshot{}, multidaypaper.AccountSnapshot{}, time.Time{}, ErrBrokerStateUnknown
	}
	if !recordAlways && !ledger.State.VerifiedSnapshotDue(account, at, multidaypaper.VerifiedSnapshotHeartbeat) {
		return ledger, broker, account, at, nil
	}
	ledger, err = c.recordVerifiedAccount(ctx, ledger, account, at)
	if err != nil {
		return opsruntime.PortfolioLedger{}, AccountSnapshot{}, multidaypaper.AccountSnapshot{}, time.Time{}, err
	}
	return ledger, broker, account, at, nil
}

// recordVerifiedAccount appends the verified account observation to the ledger
// chain. The returned ledger carries it as LastVerifiedAccount at LastVerifiedAt.
func (c *PortfolioCaller) recordVerifiedAccount(ctx context.Context, ledger opsruntime.PortfolioLedger, account multidaypaper.AccountSnapshot, at time.Time) (opsruntime.PortfolioLedger, error) {
	return c.config.Store.RecordPortfolioLedger(ctx, opsruntime.PortfolioLedgerUpdate{ReleaseID: c.config.ReleaseID, CycleID: c.config.CycleID, ExpectedRevision: ledger.Revision, Reason: "verified_account_snapshot", SourceSHA256: c.config.SourceSHA256, At: at, Account: &account})
}

func validPortfolioFill(status OrderStatus, clientOrderID string) bool {
	return validFilled(status, clientOrderID) && status.FilledQuantity == 1 && status.FillPriceTWD > 0 && !math.IsNaN(status.FillPriceTWD) && !math.IsInf(status.FillPriceTWD, 0) && !status.FilledAt.IsZero() && sha256Pattern.MatchString(status.RequestSHA256) && sha256Pattern.MatchString(status.LastEventSHA256)
}

func portfolioAuthorizedOrder(cycleID, clientOrderID string, evaluated PortfolioEvaluation) (AuthorizedOrder, error) {
	risk := evaluated.Request.Risk
	side := Side(risk.Order.Side)
	effect := PositionEffect(risk.Order.PositionEffect)
	order := AuthorizedOrder{ClientOrderID: clientOrderID, CycleID: cycleID, Contract: "TMFR1", Side: side, PositionEffect: effect, Quantity: 1, RiskDecision: evaluated.Decision}
	switch effect {
	case Open:
		order.PriceType, order.TimeInForce, order.LimitPrice = "LMT", "ROD", risk.Order.EntryPriceTWD
	case Close:
		order.PriceType, order.TimeInForce = "MKT", "IOC"
	default:
		return AuthorizedOrder{}, ErrInvalidRequest
	}
	if side != Buy && side != Sell || !evaluated.Decision.Allowed() {
		return AuthorizedOrder{}, ErrInvalidRequest
	}
	return order, nil
}

func samePortfolioBook(left, right multidaypaper.Book) bool {
	leftRaw, leftErr := json.Marshal(left)
	rightRaw, rightErr := json.Marshal(right)
	return leftErr == nil && rightErr == nil && bytes.Equal(leftRaw, rightRaw)
}

var _ PortfolioLedgerStore = (*opsruntime.Store)(nil)
