package agentpaperexecution

import (
	"context"
	"errors"
	"fmt"
	"math"
	"reflect"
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

type PortfolioCallerConfig struct {
	ReleaseID    string
	CycleID      string
	SourceSHA256 string
	Broker       Broker
	Store        PortfolioLedgerStore
	Now          func() time.Time
}

// PortfolioEvaluation freezes the exact Book and Broker account observation
// used by Risk. A later fill can only be recorded while ownership is unchanged;
// harmless account-high-water observations may advance the ledger revision.
type PortfolioEvaluation struct {
	Decision paperrisk.Decision
	Ledger   opsruntime.PortfolioLedger
	Request  paperrisk.TMFPortfolioRequest
}

// PortfolioCaller joins existing Broker, portfolio Risk, and append-only
// ledger boundaries. It does not select a strategy or submit an order.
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
	ledger, broker, account, at, err := c.sync(ctx)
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
		AvailableMarginTWD:    math.Floor(broker.BrokerAvailableTWD),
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

// ConfirmOpen records strategy ownership only after the Broker reports a
// verified fill and a later account snapshot matches the expected net.
func (c *PortfolioCaller) ConfirmOpen(ctx context.Context, evaluated PortfolioEvaluation, clientOrderID string) (opsruntime.PortfolioLedger, error) {
	if c == nil || !evaluated.Decision.Allowed() || evaluated.Request.Risk.Order.PositionEffect != paperrisk.PositionEffectOpen || evaluated.Ledger.Revision == 0 || clientOrderID == "" {
		return opsruntime.PortfolioLedger{}, ErrInvalidRequest
	}
	status, err := verifiedOrder(ctx, c.config.Broker, clientOrderID)
	if err != nil || !validPortfolioFill(status, clientOrderID) {
		return opsruntime.PortfolioLedger{}, errors.Join(ErrBrokerStateUnknown, err)
	}
	afterRaw, err := snapshotForNewRisk(ctx, c.config.Broker, c.config.CycleID)
	if err != nil {
		return opsruntime.PortfolioLedger{}, errors.Join(ErrBrokerStateUnknown, err)
	}
	at := c.config.Now()
	after, err := portfolioAccountSnapshot(afterRaw, at)
	if err != nil || after.CapturedAt.Before(status.FilledAt) {
		return opsruntime.PortfolioLedger{}, ErrBrokerStateUnknown
	}
	current, found, err := c.config.Store.PortfolioLedger(ctx)
	if err != nil || !found || !reflect.DeepEqual(current.State.Book(), evaluated.Request.Book) {
		return opsruntime.PortfolioLedger{}, fmt.Errorf("%w: portfolio changed after risk evaluation", opsruntime.ErrConflict)
	}
	risk := evaluated.Request.Risk
	fill := multidaypaper.FilledPosition{
		OwnerTaskID:      string(risk.Context.TaskID),
		EntryCycleID:     c.config.CycleID,
		EntryOrderID:     clientOrderID,
		FillEvidenceSHA:  status.LastEventSHA256,
		RuleSHA:          risk.Evidence.SHA256(),
		EntryPricePoints: status.FillPriceTWD,
		StopPricePoints:  risk.Order.ProtectiveStopTWD,
		CostsTWD:         risk.Order.CostsTWD,
	}
	return c.config.Store.RecordPortfolioLedger(ctx, opsruntime.PortfolioLedgerUpdate{
		ReleaseID: c.config.ReleaseID, ExpectedRevision: current.Revision, Reason: "confirmed_open", SourceSHA256: c.config.SourceSHA256, At: at,
		Open: &opsruntime.PortfolioOpenConfirmation{Before: evaluated.Request.Account, Request: evaluated.Request.Opening, After: after, Fill: fill},
	})
}

// ConfirmClose removes only the Risk-authorized lane after a verified fill and
// a matching post-trade account snapshot. Other lane ownership is preserved.
func (c *PortfolioCaller) ConfirmClose(ctx context.Context, evaluated PortfolioEvaluation, clientOrderID, reason string) (opsruntime.PortfolioLedger, error) {
	if c == nil || !evaluated.Decision.Allowed() || evaluated.Request.Risk.Order.PositionEffect != paperrisk.PositionEffectClose || evaluated.Ledger.Revision == 0 || clientOrderID == "" || reason == "" {
		return opsruntime.PortfolioLedger{}, ErrInvalidRequest
	}
	status, err := verifiedOrder(ctx, c.config.Broker, clientOrderID)
	if err != nil || !validPortfolioFill(status, clientOrderID) {
		return opsruntime.PortfolioLedger{}, errors.Join(ErrBrokerStateUnknown, err)
	}
	afterRaw, err := snapshotForNewRisk(ctx, c.config.Broker, c.config.CycleID)
	if err != nil {
		return opsruntime.PortfolioLedger{}, errors.Join(ErrBrokerStateUnknown, err)
	}
	at := c.config.Now()
	after, err := portfolioAccountSnapshot(afterRaw, at)
	if err != nil || after.CapturedAt.Before(status.FilledAt) {
		return opsruntime.PortfolioLedger{}, ErrBrokerStateUnknown
	}
	current, found, err := c.config.Store.PortfolioLedger(ctx)
	if err != nil || !found || !reflect.DeepEqual(current.State.Book(), evaluated.Request.Book) {
		return opsruntime.PortfolioLedger{}, fmt.Errorf("%w: portfolio changed after risk evaluation", opsruntime.ErrConflict)
	}
	held := evaluated.Request.Book.Day
	if evaluated.Request.CloseLane == multidaypaper.MultiDayLane {
		held = evaluated.Request.Book.MultiDay
	}
	if held == nil {
		return opsruntime.PortfolioLedger{}, ErrInvalidRequest
	}
	var entryOrderID string
	for _, position := range evaluated.Ledger.State.Positions {
		if position.Risk.PositionID == held.PositionID && position.Risk.Lane == held.Lane {
			entryOrderID = position.EntryOrderID
		}
	}
	close := multidaypaper.CloseConfirmation{
		Lane: evaluated.Request.CloseLane, PositionID: held.PositionID, EntryOrderID: entryOrderID,
		CloseOrderID: clientOrderID, FillEvidenceSHA: status.LastEventSHA256, FilledQuantity: status.FilledQuantity,
		FilledAt: status.FilledAt, ExitPricePoints: status.FillPriceTWD, Reason: reason, After: after,
	}
	return c.config.Store.RecordPortfolioLedger(ctx, opsruntime.PortfolioLedgerUpdate{
		ReleaseID: c.config.ReleaseID, ExpectedRevision: current.Revision, Reason: "confirmed_close", SourceSHA256: c.config.SourceSHA256, At: at, Close: &close,
	})
}

func (c *PortfolioCaller) sync(ctx context.Context) (opsruntime.PortfolioLedger, AccountSnapshot, multidaypaper.AccountSnapshot, time.Time, error) {
	broker, err := snapshotForNewRisk(ctx, c.config.Broker, c.config.CycleID)
	if err != nil {
		return opsruntime.PortfolioLedger{}, AccountSnapshot{}, multidaypaper.AccountSnapshot{}, time.Time{}, errors.Join(ErrBrokerStateUnknown, err)
	}
	at := c.config.Now()
	account, err := portfolioAccountSnapshot(broker, at)
	if err != nil {
		return opsruntime.PortfolioLedger{}, AccountSnapshot{}, multidaypaper.AccountSnapshot{}, time.Time{}, err
	}
	ledger, found, err := c.config.Store.PortfolioLedger(ctx)
	if err != nil {
		return opsruntime.PortfolioLedger{}, AccountSnapshot{}, multidaypaper.AccountSnapshot{}, time.Time{}, err
	}
	if !found {
		if broker.CurrentTotalContracts != 0 || len(account.NetByContract) != 0 {
			return opsruntime.PortfolioLedger{}, AccountSnapshot{}, multidaypaper.AccountSnapshot{}, time.Time{}, ErrBrokerStateUnknown
		}
		initial := multidaypaper.Ledger{}
		ledger, err = c.config.Store.RecordPortfolioLedger(ctx, opsruntime.PortfolioLedgerUpdate{ReleaseID: c.config.ReleaseID, Reason: "initial_reconciliation", SourceSHA256: c.config.SourceSHA256, At: at, InitialState: &initial})
		if err != nil {
			return opsruntime.PortfolioLedger{}, AccountSnapshot{}, multidaypaper.AccountSnapshot{}, time.Time{}, err
		}
	}
	if _, err = ledger.State.ObserveVerifiedAccount(account, at); err != nil {
		return opsruntime.PortfolioLedger{}, AccountSnapshot{}, multidaypaper.AccountSnapshot{}, time.Time{}, ErrBrokerStateUnknown
	}
	ledger, err = c.config.Store.RecordPortfolioLedger(ctx, opsruntime.PortfolioLedgerUpdate{ReleaseID: c.config.ReleaseID, ExpectedRevision: ledger.Revision, Reason: "verified_account_snapshot", SourceSHA256: c.config.SourceSHA256, At: at, Account: &account})
	if err != nil {
		return opsruntime.PortfolioLedger{}, AccountSnapshot{}, multidaypaper.AccountSnapshot{}, time.Time{}, err
	}
	return ledger, broker, account, at, nil
}

func validPortfolioFill(status OrderStatus, clientOrderID string) bool {
	return validFilled(status, clientOrderID) && status.FilledQuantity == 1 && status.FillPriceTWD > 0 && !math.IsNaN(status.FillPriceTWD) && !math.IsInf(status.FillPriceTWD, 0) && !status.FilledAt.IsZero() && sha256Pattern.MatchString(status.RequestSHA256) && sha256Pattern.MatchString(status.LastEventSHA256)
}

var _ PortfolioLedgerStore = (*opsruntime.Store)(nil)
