package papercontrol

import (
	"context"
	"encoding/json"
	"errors"
	"strings"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

// carriedLot is one multi-day lot as the Runtime ledger stores it.
func carriedLot(t *testing.T, f *recoveryFixture, strategyID string, lane multidaypaper.Lane, side multidaypaper.Side) multidaypaper.FilledPosition {
	t.Helper()
	holding := 20
	if lane == multidaypaper.DayLane {
		holding = 1
	}
	return multidaypaper.FilledPosition{
		Risk: multidaypaper.Position{PositionID: "lot-" + strategyID, Lane: lane, StrategyID: strategyID, StrategyVersion: "0.1.0", ContractID: "TMF202610", Side: side, Contracts: 1,
			PlannedLossTWD: 3960, OpenedAt: f.now.AddDate(0, 0, -1), MaximumHoldingDays: holding, EntryRegime: "Bull", RegimePolicy: multidaypaper.IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: .7},
		OwnerTaskID: "portfolio-active", EntryCycleID: "agent-paper-20260930", EntryOrderID: "entry-" + strategyID, FillEvidenceSHA: strings.Repeat("e", 64), RuleSHA: strings.Repeat("f", 64),
		EntryPricePoints: 45000, StopPricePoints: 44700, CostsTWD: 160,
	}
}

// carry makes the fixture account hold exactly the given ledger lots: the
// Broker reports their net as position rows and the Runtime answers the
// ledger, status and reconcile commands from the same lots.
func (f *recoveryFixture) carry(t *testing.T, lots ...multidaypaper.FilledPosition) {
	t.Helper()
	state := multidaypaper.Ledger{Positions: lots}
	if err := state.Validate(); err != nil {
		t.Fatalf("carried ledger fixture: %v", err)
	}
	raw, err := json.Marshal(opsruntime.PortfolioLedger{Revision: 7, State: state})
	if err != nil {
		t.Fatal(err)
	}
	if f.ledger, err = recoveryJSON(raw); err != nil {
		t.Fatal(err)
	}
	book := state.Book()
	f.dayHeld, f.multiHeld = len(book.Day) > 0, len(book.MultiDay) > 0
	rows, total := []any{}, 0
	for contract, net := range book.NetByContract() {
		direction := "Buy"
		if net < 0 {
			direction, net = "Sell", -net
		}
		rows = append(rows, map[string]any{"code": contract, "direction": direction, "quantity": net, "price": 45000, "last_price": 45010, "pnl": 100})
		total += net
	}
	f.rows, f.positions = rows, total
}

// The host rule for a carried account: the Broker must hold exactly the
// ledger's multi-day lots. Everything else stays "not flat".
func TestCarriedMultiDayOnlyAcceptsExactlyTheLedgerMultiDayLane(t *testing.T) {
	long := func(f *recoveryFixture) multidaypaper.FilledPosition {
		return carriedLot(t, f, channelBreakoutRule.strategyID, multidaypaper.MultiDayLane, multidaypaper.Long)
	}
	row := func(direction string, quantity any) []any {
		return []any{map[string]any{"code": "TMF202610", "direction": direction, "quantity": quantity, "price": 45000, "last_price": 45010, "pnl": 100}}
	}
	for name, c := range map[string]struct {
		mutate func(*recoveryFixture)
		want   bool
	}{
		"exactly the carried lot": {func(*recoveryFixture) {}, true},
		"two carried lots": {func(f *recoveryFixture) {
			f.carry(t, long(f), carriedLot(t, f, basisDeviationRule.strategyID, multidaypaper.MultiDayLane, multidaypaper.Long))
		}, true},
		"one lot more":  {func(f *recoveryFixture) { f.rows, f.positions = row("Buy", 2), 2 }, false},
		"opposite side": {func(f *recoveryFixture) { f.rows = row("Sell", 1) }, false},
		"both sides of one month": {func(f *recoveryFixture) {
			f.rows, f.positions = append(row("Buy", 2), row("Sell", 1)...), 3
		}, false},
		"another month": {func(f *recoveryFixture) {
			f.rows = []any{map[string]any{"code": "TMF202611", "direction": "Buy", "quantity": 1}}
		}, false},
		"short month code": {func(f *recoveryFixture) {
			f.rows = []any{map[string]any{"code": "TMFJ6", "direction": "Buy", "quantity": 1}}
		}, false},
		"fractional lot":  {func(f *recoveryFixture) { f.rows = row("Buy", 1.5) }, false},
		"count disagrees": {func(f *recoveryFixture) { f.positions = 2 }, false},
		"active order":    {func(f *recoveryFixture) { f.activeOrders = 1 }, false},
		"unknown order":   {func(f *recoveryFixture) { f.unknown = 1 }, false},
		"pending intent":  {func(f *recoveryFixture) { f.ledger["pending_order_intent"] = map[string]any{"client_order_id": "x"} }, false},
		"day lot beside it": {func(f *recoveryFixture) {
			f.carry(t, long(f), carriedLot(t, f, "day-strategy", multidaypaper.DayLane, multidaypaper.Long))
		}, false},
		"day lot only": {func(f *recoveryFixture) {
			f.carry(t, carriedLot(t, f, "day-strategy", multidaypaper.DayLane, multidaypaper.Long))
		}, false},
		"ledger has no lot": {func(f *recoveryFixture) { f.ledger["state"] = map[string]any{"positions": []any{}} }, false},
		"ledger unreadable": {func(f *recoveryFixture) { f.ledger = nil; f.override = ledgerFailure }, false},
		"ledger invalid": {func(f *recoveryFixture) {
			f.ledger["state"] = map[string]any{"positions": []any{map[string]any{"risk": map[string]any{"Lane": "multi_day"}}}}
		}, false},
		"flat account": {func(f *recoveryFixture) { f.rows, f.positions = nil, 0 }, false},
	} {
		t.Run(name, func(t *testing.T) {
			f := newRecoveryFixture(t)
			f.carry(t, long(f))
			c.mutate(f)
			snapshot, err := f.r.snapshot(context.Background())
			if err != nil {
				if c.want {
					t.Fatal(err)
				}
				return
			}
			if got := f.r.carriedMultiDayOnly(context.Background(), snapshot); got != c.want {
				t.Fatalf("carried=%v want %v (snapshot %v)", got, c.want, snapshot)
			}
		})
	}
}

func ledgerFailure(c Command) (CommandResult, bool) {
	if decisionCommand(c.Args, "paper-portfolio") == "ledger" {
		return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_SECRET")}, true
	}
	return CommandResult{}, false
}

// A release switch with one multi-day lot carried runs to the end: the
// precheck, the post-pause check, the paused terminal and the resume all
// accept exactly that lot, and the timers come back on.
func TestDeploymentMigrationCarriesAMultiDayLot(t *testing.T) {
	p := newDeploymentFixture(t)
	p.f.carry(t, carriedLot(t, p.f, channelBreakoutRule.strategyID, multidaypaper.MultiDayLane, multidaypaper.Long))
	result, err := p.d.Migrate(context.Background(), "daily-test")
	if err != nil {
		t.Fatalf("switch with a carried lot: %v %v", PublicError(err, nil), result)
	}
	if result["status"] != "portfolio_paper_configured" || result["timers_enabled_active"] != true || p.releases != 1 || recoveryExists(p.d.gate) || recoveryExists(p.d.pendingPath) {
		t.Fatal(result, p.releases)
	}
	if !p.timers["aiql-portfolio-paper-tick"] {
		t.Fatal("the tick timer was not re-enabled after the switch")
	}
	for _, c := range p.f.calls {
		text := strings.Join(c.Args, " ")
		if strings.Contains(text, "close-all") || strings.Contains(text, "close-day") {
			t.Fatalf("the switch touched the carried lot: %s", text)
		}
	}
}

// Anything but exactly the carried lot refuses the switch before any timer,
// Gate or pending mutation, as every non-flat account did.
func TestDeploymentMigrationRefusesAnyOtherHolding(t *testing.T) {
	for name, mutate := range map[string]func(*recoveryFixture){
		"one_lot_more":  func(f *recoveryFixture) { f.rows.([]any)[0].(map[string]any)["quantity"] = 2; f.positions = 2 },
		"one_lot_fewer": func(f *recoveryFixture) { f.rows, f.positions = nil, 0 },
		"opposite_side": func(f *recoveryFixture) { f.rows.([]any)[0].(map[string]any)["direction"] = "Sell" },
		"active_order":  func(f *recoveryFixture) { f.activeOrders = 1 },
		"unknown_order": func(f *recoveryFixture) { f.unknown = 1 },
		"day_lot": func(f *recoveryFixture) {
			f.carry(f.t, carriedLot(f.t, f, channelBreakoutRule.strategyID, multidaypaper.MultiDayLane, multidaypaper.Long), carriedLot(f.t, f, "day-strategy", multidaypaper.DayLane, multidaypaper.Long))
		},
		"pending_intent": func(f *recoveryFixture) {
			f.ledger["pending_order_intent"] = map[string]any{"client_order_id": "x"}
			f.pending = true
		},
	} {
		t.Run(name, func(t *testing.T) {
			p := newDeploymentFixture(t)
			p.f.carry(t, carriedLot(t, p.f, channelBreakoutRule.strategyID, multidaypaper.MultiDayLane, multidaypaper.Long))
			mutate(p.f)
			paused := false
			previous := p.f.override
			p.f.override = func(c Command) (CommandResult, bool) {
				if c.Name == "systemctl" && len(c.Args) > 0 && c.Args[0] == "disable" {
					paused = true
				}
				return previous(c)
			}
			result, err := p.d.Migrate(context.Background(), "daily-test")
			if err == nil {
				t.Fatalf("%s switched: %v", name, result)
			}
			if name == "one_lot_fewer" {
				// A flat Broker passes the Broker-only checks; the Runtime ledger
				// still holds the lot, so the paused terminal refuses the new
				// release and keeps the Gate, exactly as before this rule.
				if PublicError(err, nil).Code != "paper_paused_reconcile_terminal_unknown" || !recoveryExists(p.d.gate) || p.timers["aiql-portfolio-paper-tick"] {
					t.Fatalf("a missing lot was not held: %v %v", result, PublicError(err, nil))
				}
				return
			}
			var failure *Failure
			if !errors.As(err, &failure) || failure.Code != "paper_not_flat_before_pause" || paused || p.releases != 0 || recoveryExists(p.d.gate) || recoveryExists(p.d.pendingPath) {
				t.Fatalf("want an untouched refusal, got %v paused=%v releases=%d", PublicError(err, nil), paused, p.releases)
			}
		})
	}
}

// A target Program without the carried lot's strategy could never poll its
// stop: the switch fails as a known failure and the original release returns.
func TestDeploymentMigrationRefusesAProgramThatDoesNotOwnTheCarriedLot(t *testing.T) {
	p := newDeploymentFixture(t)
	p.f.carry(t, carriedLot(t, p.f, "tmf-retired-multi-day", multidaypaper.MultiDayLane, multidaypaper.Long))
	result, err := p.d.Migrate(context.Background(), "daily-test")
	if PublicError(err, nil).Code != "paper_carried_lot_strategy_absent" || result["status"] != "daily_release_failed" || result["original_restored"] != true || recoveryExists(p.d.gate) {
		t.Fatalf("want a restored known failure, got %v %v", PublicError(err, nil), result)
	}
}

// Outside a release switch nothing changed: a resume, a verify and a
// complete-recovery still refuse an account that carries a multi-day lot.
func TestRecoveryStillRequiresAFlatAccountOutsideASwitch(t *testing.T) {
	for _, mode := range []string{"verify", "resume"} {
		t.Run(mode, func(t *testing.T) {
			f := newRecoveryFixture(t)
			f.carry(t, carriedLot(t, f, channelBreakoutRule.strategyID, multidaypaper.MultiDayLane, multidaypaper.Long))
			_, err := f.r.Execute(context.Background(), f.request(mode, nil))
			if code := PublicError(err, nil).Code; code != "broker_not_flat_or_orders_unknown" {
				t.Fatalf("%s with a carried lot: %s", mode, code)
			}
		})
	}
}

// The paired Host and Runtime upgrade is the usual switch route; it carries
// the lot the same way.
func TestDeploymentUpgradeCarriesAMultiDayLot(t *testing.T) {
	p, host, raw := newUpgradeFixture(t)
	p.f.carry(t, carriedLot(t, p.f, channelBreakoutRule.strategyID, multidaypaper.MultiDayLane, multidaypaper.Long))
	result, err := p.d.Upgrade(context.Background(), host.bundle, host.config, raw)
	if err != nil || result["status"] != "paper_upgrade_applied" || result["timers_enabled_active"] != true || recoveryExists(p.d.gate) || recoveryExists(p.d.pendingPath) {
		t.Fatalf("paired upgrade with a carried lot: %v %v", PublicError(err, nil), result)
	}
}
