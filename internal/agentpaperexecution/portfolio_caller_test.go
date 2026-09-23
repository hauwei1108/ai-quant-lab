package agentpaperexecution

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
)

type portfolioStoreFixture struct {
	ledger opsruntime.PortfolioLedger
	found  bool
}

func (s *portfolioStoreFixture) PortfolioLedger(context.Context) (opsruntime.PortfolioLedger, bool, error) {
	return s.ledger, s.found, nil
}

func (s *portfolioStoreFixture) RecordPortfolioLedger(_ context.Context, update opsruntime.PortfolioLedgerUpdate) (opsruntime.PortfolioLedger, error) {
	if s.found != (update.Reason != "initial_reconciliation") || update.ExpectedRevision != s.ledger.Revision {
		return opsruntime.PortfolioLedger{}, opsruntime.ErrConflict
	}
	state := s.ledger.State
	var err error
	switch update.Reason {
	case "initial_reconciliation":
		state = *update.InitialState
	case "verified_account_snapshot":
		state, err = state.ObserveVerifiedAccount(*update.Account, update.At)
	case "authorized_order_intent":
		if s.ledger.Pending != nil {
			err = errors.New("intent already pending")
		}
	case "confirmed_open":
		if s.ledger.Pending == nil {
			err = errors.New("open intent missing")
			break
		}
		state, err = state.WithConfirmedOpen(update.Open.Before, update.Open.Request, update.Open.After, update.Open.Fill)
	case "confirmed_close":
		if s.ledger.Pending == nil {
			err = errors.New("close intent missing")
			break
		}
		state, err = state.WithConfirmedClose(*update.Close)
	case "completed_trading_date":
		state, err = state.CountCompletedTradingDate(update.TradingDate, update.SessionClosedAt)
	case "cancelled_order_intent":
		if s.ledger.Pending == nil || s.ledger.Pending.ClientOrderID != update.CancelClientOrderID {
			err = errors.New("cancelled intent missing")
		}
	case "abandoned_unsubmitted_intent":
		if s.ledger.Pending == nil || s.ledger.Pending.ClientOrderID != update.CancelClientOrderID {
			err = errors.New("abandoned intent missing")
		}
	default:
		err = errors.New("unexpected portfolio transition")
	}
	if err != nil {
		return opsruntime.PortfolioLedger{}, err
	}
	pending := s.ledger.Pending
	if update.Reason == "authorized_order_intent" {
		copy := *update.Intent
		pending = &copy
	} else if update.Reason == "confirmed_open" || update.Reason == "confirmed_close" || update.Reason == "cancelled_order_intent" || update.Reason == "abandoned_unsubmitted_intent" {
		pending = nil
	}
	s.ledger = opsruntime.PortfolioLedger{Revision: s.ledger.Revision + 1, State: state, Pending: pending}
	s.found = true
	return s.ledger, nil
}

type portfolioBrokerFixture struct {
	recordingBroker
	snapshots  []AccountSnapshot
	status     OrderStatus
	prepared   PreparedOrder
	submitted  bool
	onSnapshot func()
}

func (b *portfolioBrokerFixture) Snapshot(context.Context, string) (AccountSnapshot, error) {
	return b.nextSnapshot()
}

func (b *portfolioBrokerFixture) SnapshotForNewRisk(context.Context, string) (AccountSnapshot, error) {
	return b.nextSnapshot()
}

func (b *portfolioBrokerFixture) nextSnapshot() (AccountSnapshot, error) {
	if b.onSnapshot != nil {
		b.onSnapshot()
	}
	if len(b.snapshots) == 0 {
		return AccountSnapshot{}, ErrBrokerStateUnknown
	}
	result := b.snapshots[0]
	b.snapshots = b.snapshots[1:]
	return result, nil
}

func (b *portfolioBrokerFixture) Status(context.Context, string) (OrderStatus, error) {
	return b.status, nil
}

func (b *portfolioBrokerFixture) Reconcile(context.Context, string) (OrderStatus, error) {
	return b.status, nil
}

func (b *portfolioBrokerFixture) PrepareOrder(order AuthorizedOrder) (PreparedOrder, error) {
	b.prepared = PreparedOrder{ClientOrderID: order.ClientOrderID, AuthorizationSHA256: strings.Repeat("9", 64)}
	return b.prepared, nil
}

func (b *portfolioBrokerFixture) SubmitPrepared(_ context.Context, prepared PreparedOrder) (OrderStatus, error) {
	if prepared != b.prepared {
		return OrderStatus{}, ErrBrokerStateUnknown
	}
	b.submitted = true
	return b.status, nil
}

func (b *portfolioBrokerFixture) DiscardPrepared(prepared PreparedOrder) error {
	if b.submitted || prepared != b.prepared {
		return ErrBrokerStateUnknown
	}
	b.prepared = PreparedOrder{}
	return nil
}

func (b *portfolioBrokerFixture) KnownOrder(string) bool { return b.submitted }

func TestPortfolioCallerUsesBrokerAndLedgerFactsAndRecordsOnlyConfirmedFills(t *testing.T) {
	at := time.Date(2026, 9, 23, 15, 1, 0, 0, taipei())
	now := at
	contract := "TMF202610"
	broker := &portfolioBrokerFixture{snapshots: []AccountSnapshot{portfolioSnapshot(at, 250_000, map[string]int{})}}
	store := &portfolioStoreFixture{}
	caller, err := NewPortfolioCaller(PortfolioCallerConfig{
		ReleaseID: "paper-release", CycleID: "portfolio-cycle", SourceSHA256: strings.Repeat("a", 64), Broker: broker, Store: store, Now: func() time.Time { return now },
	})
	if err != nil {
		t.Fatal(err)
	}
	request := portfolioOpenRequest(t, contract)
	// These forged fields must never become Risk authority.
	request.Account = multidaypaper.AccountSnapshot{SnapshotID: "caller-forged", VerifiedEquityTWD: 9_999_999, EquityVerified: true, Reconciled: true}
	request.Book = multidaypaper.Book{Day: &multidaypaper.Position{PositionID: "caller-forged"}}
	evaluated, err := caller.Authorize(context.Background(), "portfolio-cycle-entry", "", request)
	if err != nil || !evaluated.Decision.Allowed() {
		t.Fatalf("decision=%s err=%v", evaluated.Decision.ReasonCode(), err)
	}
	if evaluated.Ledger.Revision != 3 || evaluated.Ledger.State.AccountHighWaterTWD != 250_000 || evaluated.Ledger.Pending == nil || evaluated.Request.Account.SnapshotID == "caller-forged" || len(evaluated.Request.Book.Positions()) != 0 {
		t.Fatalf("caller facts escaped replacement: %+v", evaluated)
	}

	orderID := "portfolio-cycle-entry"
	concurrentObservation := multidaypaper.AccountSnapshot{SnapshotID: "new-peak", CapturedAt: at.Add(time.Second), VerifiedEquityTWD: 260_000, EquityVerified: true, Reconciled: true, NetByContract: map[string]int{}}
	if _, err = store.RecordPortfolioLedger(context.Background(), opsruntime.PortfolioLedgerUpdate{ExpectedRevision: 3, Reason: "verified_account_snapshot", At: at.Add(time.Second), Account: &concurrentObservation}); err != nil {
		t.Fatal(err)
	}
	now = at.Add(2 * time.Second)
	broker.status = filledPortfolioOrder(orderID, at.Add(time.Second), 45_000)
	broker.snapshots = append(broker.snapshots, portfolioSnapshot(now, 249_920, map[string]int{contract: 1}))
	opened, err := caller.ConfirmOpen(context.Background(), orderID)
	if err != nil || opened.Revision != 5 || opened.Pending != nil || opened.State.Book().Day == nil || opened.State.Book().Day.ContractID != contract || opened.State.AccountHighWaterTWD != 260_000 {
		t.Fatalf("open ledger=%+v err=%v", opened, err)
	}

	now = at.Add(3 * time.Second)
	broker.snapshots = append(broker.snapshots, portfolioSnapshot(now, 249_920, map[string]int{contract: 1}))
	closeRequest := evaluated.Request
	closeRequest.Risk.Order.PositionEffect = paperrisk.PositionEffectClose
	closeRequest.Risk.Order.Side = paperrisk.OrderSideSell
	closeRequest.Risk.Order.PlannedLossTWD = 0
	closeRequest.Risk.Order.EntryPriceTWD = 0
	closeRequest.Risk.Order.ProtectiveStopTWD = 0
	closeRequest.Risk.Order.OvernightPosition = false
	closeRequest.Opening = multidaypaper.OpenRequest{}
	closeRequest.CloseLane = multidaypaper.DayLane
	closeEvaluation, err := caller.Authorize(context.Background(), "portfolio-cycle-exit", "session_end", closeRequest)
	if err != nil || !closeEvaluation.Decision.Allowed() {
		t.Fatalf("close decision=%s err=%v", closeEvaluation.Decision.ReasonCode(), err)
	}

	closeID := "portfolio-cycle-exit"
	now = at.Add(5 * time.Second)
	broker.status = filledPortfolioOrder(closeID, at.Add(4*time.Second), 45_100)
	broker.snapshots = append(broker.snapshots, portfolioSnapshot(now, 250_020, map[string]int{}))
	closed, err := caller.ConfirmClose(context.Background(), closeID)
	if err != nil || closed.Revision != 8 || closed.Pending != nil || len(closed.State.Positions) != 0 || closed.State.RealizedPNLTWD != 920 {
		t.Fatalf("close ledger=%+v err=%v", closed, err)
	}
}

func TestPortfolioExecuteResumesPreparedOrderAfterRestart(t *testing.T) {
	at := time.Date(2026, 9, 23, 15, 1, 0, 0, taipei())
	now := at
	contract := "TMF202610"
	broker := &portfolioBrokerFixture{snapshots: []AccountSnapshot{portfolioSnapshot(at, 250_000, map[string]int{})}}
	store := &portfolioStoreFixture{}
	config := PortfolioCallerConfig{ReleaseID: "paper-release", CycleID: "portfolio-cycle", SourceSHA256: strings.Repeat("a", 64), Broker: broker, Store: store, Now: func() time.Time { return now }}
	caller, err := NewPortfolioCaller(config)
	if err != nil {
		t.Fatal(err)
	}
	request := portfolioOpenRequest(t, contract)
	if _, err = caller.Authorize(context.Background(), "portfolio-cycle-entry", "", request); err != nil || store.ledger.Pending == nil || broker.submitted {
		t.Fatalf("pre-submit intent was not isolated: pending=%+v submitted=%v err=%v", store.ledger.Pending, broker.submitted, err)
	}
	// A new process receives only SQLite plus the immutable prepared Broker
	// authorization and can finish the exact order without recreating Risk.
	restarted, err := NewPortfolioCaller(config)
	if err != nil {
		t.Fatal(err)
	}
	now = at.Add(2 * time.Second)
	broker.status = filledPortfolioOrder("portfolio-cycle-entry", at.Add(time.Second), 45_000)
	broker.snapshots = append(broker.snapshots, portfolioSnapshot(now, 249_920, map[string]int{contract: 1}))
	result, err := restarted.Execute(context.Background(), "portfolio-cycle-entry", "", paperrisk.TMFPortfolioRequest{})
	if err != nil || result.State != "filled" || !broker.submitted || result.Ledger.Pending != nil || result.Ledger.State.Book().Day == nil {
		t.Fatalf("restart result=%+v submitted=%v err=%v", result, broker.submitted, err)
	}
}

func TestPreparedBrokerOrderIsBoundToItsImmutableAuthorization(t *testing.T) {
	at := time.Date(2026, 9, 23, 15, 1, 0, 0, taipei())
	request := portfolioOpenRequest(t, "TMF202610")
	request.Risk.EvaluatedAt = at
	request.Risk.Snapshot = paperrisk.TMFAccountSnapshot{SourceTool: "broker", Verified: true, AsOf: at, EquityTWD: 250_000, AccountHighWaterTWD: 250_000, AvailableMarginTWD: 250_000}
	request.Account = multidaypaper.AccountSnapshot{SnapshotID: "before", CapturedAt: at, VerifiedEquityTWD: 250_000, EquityVerified: true, Reconciled: true, NetByContract: map[string]int{}}
	request.Opening.OpenedAt = at
	decision, err := paperrisk.EvaluateTMFPortfolio(context.Background(), request)
	if err != nil || !decision.Allowed() {
		t.Fatalf("decision=%s err=%v", decision.ReasonCode(), err)
	}
	evaluated := PortfolioEvaluation{Decision: decision, Request: request}
	order, err := portfolioAuthorizedOrder("portfolio-cycle", "portfolio-cycle-entry", evaluated)
	if err != nil {
		t.Fatal(err)
	}
	root := t.TempDir()
	workspace := filepath.Join(root, "workspace")
	broker, err := NewShioajiBroker(ShioajiBrokerConfig{RepositoryRoot: root, WorkspaceRoot: workspace, CycleID: "portfolio-cycle", TaskID: "portfolio-task", Now: func() time.Time { return at }, HostTool: &fakeHostTool{}})
	if err != nil {
		t.Fatal(err)
	}
	prepared, err := broker.PrepareOrder(order)
	if err != nil || !sha256Pattern.MatchString(prepared.AuthorizationSHA256) {
		t.Fatalf("prepared=%+v err=%v", prepared, err)
	}
	path := filepath.Join(workspace, "execution", "authorizations", "portfolio-cycle-entry.json")
	if err = broker.DiscardPrepared(prepared); err != nil {
		t.Fatal(err)
	}
	if _, err = os.Stat(path); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("discarded authorization remains: %v", err)
	}
	prepared, err = broker.PrepareOrder(order)
	if err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(path, []byte("{}\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err = broker.SubmitPrepared(context.Background(), prepared); !errors.Is(err, ErrBrokerStateUnknown) {
		t.Fatalf("tampered authorization was submitted: %v", err)
	}
}

func TestPortfolioCallerRejectsLedgerBrokerMismatchBeforeRisk(t *testing.T) {
	at := time.Date(2026, 9, 23, 15, 1, 0, 0, taipei())
	held := multidaypaper.FilledPosition{
		Risk:        multidaypaper.Position{PositionID: "held", Lane: multidaypaper.DayLane, StrategyID: "strategy", StrategyVersion: "1", ContractID: "TMF202610", Side: multidaypaper.Long, Contracts: 1, PlannedLossTWD: 4000, OpenedAt: at.Add(-time.Hour), MaximumHoldingDays: 1, EntryRegime: "Bull", RegimePolicy: multidaypaper.IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: .7},
		OwnerTaskID: "task", EntryCycleID: "old-cycle", EntryOrderID: "old-entry", FillEvidenceSHA: strings.Repeat("b", 64), RuleSHA: strings.Repeat("c", 64), EntryPricePoints: 45000, StopPricePoints: 44608, CostsTWD: 80,
	}
	store := &portfolioStoreFixture{found: true, ledger: opsruntime.PortfolioLedger{Revision: 7, State: multidaypaper.Ledger{Positions: []multidaypaper.FilledPosition{held}, AccountHighWaterTWD: 250_000}}}
	broker := &portfolioBrokerFixture{snapshots: []AccountSnapshot{portfolioSnapshot(at, 250_000, map[string]int{})}}
	caller, err := NewPortfolioCaller(PortfolioCallerConfig{ReleaseID: "paper-release", CycleID: "portfolio-cycle", SourceSHA256: strings.Repeat("a", 64), Broker: broker, Store: store, Now: func() time.Time { return at }})
	if err != nil {
		t.Fatal(err)
	}
	if _, err = caller.Evaluate(context.Background(), portfolioOpenRequest(t, "TMF202610")); !errors.Is(err, ErrBrokerStateUnknown) || store.ledger.Revision != 7 {
		t.Fatalf("mismatch err=%v ledger=%+v", err, store.ledger)
	}
}

func portfolioOpenRequest(t *testing.T, contract string) paperrisk.TMFPortfolioRequest {
	t.Helper()
	evidence, err := paperrisk.NewEvidenceIdentity("agent_assessment", "sqlite://paper/assessment", strings.Repeat("d", 64))
	if err != nil {
		t.Fatal(err)
	}
	identity := paperrisk.TMFProposalIdentity{TaskID: "portfolio-task", Mode: "simulation", Product: "TMF", StrategyID: "strategy", StrategyVersion: "1", StrategyStatus: "experimental_paper"}
	return paperrisk.TMFPortfolioRequest{
		Risk: paperrisk.TMFPolicy13Request{
			Context: identity, Proposal: identity, Evidence: evidence, MaximumPlannedLossTWD: 4000,
			Order: paperrisk.TMFOrder{ContractID: contract, Session: paperrisk.TMFTradingSessionDay, Quantity: 1, Side: paperrisk.OrderSideBuy, PositionEffect: paperrisk.PositionEffectOpen, PlannedLossTWD: 4000, EntryPriceTWD: 45000, ProtectiveStopTWD: 44608, PointValueTWD: 10, CostsTWD: 80, EstimatedMarginTWD: 31_800},
		},
		Opening: multidaypaper.OpenRequest{PositionID: "day-position", Lane: multidaypaper.DayLane, StrategyID: "strategy", StrategyVersion: "1", ContractID: contract, Side: multidaypaper.Long, Contracts: 1, PlannedLossTWD: 4000, MaximumHoldingDays: 1, EntryRegime: "Bull", RegimePolicy: multidaypaper.IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: .7},
	}
}

func portfolioSnapshot(at time.Time, equity float64, net map[string]int) AccountSnapshot {
	total, signed := 0, 0
	for _, count := range net {
		total += int(mathAbs(float64(count)))
		signed += count
	}
	available := equity - float64(total*31_800)
	return AccountSnapshot{SnapshotID: "snapshot-" + at.Format("150405.000"), Verified: true, AsOf: at, EquityTWD: equity, AvailableMarginTWD: available, BrokerEquityTWD: equity, BrokerAvailableTWD: available, CurrentTotalContracts: total, NetByContract: net, Position: signed, OrdersVerified: true, ActiveStopConditions: []string{}}
}

func filledPortfolioOrder(id string, at time.Time, price float64) OrderStatus {
	return OrderStatus{ClientOrderID: id, State: "filled", Filled: true, ExternalVerified: true, RequestSHA256: strings.Repeat("e", 64), LastEventSHA256: strings.Repeat("f", 64), FillPriceTWD: price, FilledQuantity: 1, FilledAt: at}
}

func mathAbs(value float64) float64 {
	if value < 0 {
		return -value
	}
	return value
}
