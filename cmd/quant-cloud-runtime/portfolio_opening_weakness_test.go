package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

// withOpeningWeakness appends D1 as a day-lane strategy to the fixture's
// program, the way the Release lists it after the other day strategies.
func (f *lifecycleFixture) withOpeningWeakness(t *testing.T, mutate func(*agentpaperexecution.PortfolioRuntimeContext)) {
	t.Helper()
	var program agentpaperexecution.PortfolioProgramContext
	raw, err := os.ReadFile(f.config.ProgramContextPath)
	if err != nil || json.Unmarshal(raw, &program) != nil {
		t.Fatal("program fixture")
	}
	var strategy agentpaperexecution.PortfolioRuntimeContext
	raw, err = os.ReadFile(filepath.Join(f.root, program.StrategyContexts[0].Path))
	if err != nil || json.Unmarshal(raw, &strategy) != nil {
		t.Fatal("strategy fixture")
	}
	publish := func(path string, value any) agentpaperexecution.PortfolioEvidenceRef {
		target := filepath.Join(f.root, path)
		if err := os.MkdirAll(filepath.Dir(target), 0750); err != nil {
			t.Fatal(err)
		}
		writeCommandJSON(t, target, value)
		raw, _ := os.ReadFile(target)
		sha := sha256.Sum256(raw)
		return agentpaperexecution.PortfolioEvidenceRef{Path: path, SHA256: hex.EncodeToString(sha[:])}
	}
	strategy.StrategyID, strategy.StrategyVersion, strategy.TaskID, strategy.StrategyStage = openingWeaknessStrategyID, "0.1.0", "fixture-d1-paper", "provisional_paper"
	strategy.Lane, strategy.ExecutionSession, strategy.MaximumHoldingDays = multidaypaper.DayLane, multidaypaper.DaySession, 1
	strategy.PlannedLossTWD, strategy.RoundTripCostsTWD, strategy.StopDistancePoints = 3960, 160, 380
	strategy.HeldRegimes, strategy.RegimeThreshold, strategy.RegimePolicy = []string{"Bull", "Bear", "Sideway"}, .6, multidaypaper.IgnoreRegimeAfterEntry
	strategy.OvernightStressTWD, strategy.WeekendHolding, strategy.RollAllowed = 0, false, false
	if mutate != nil {
		mutate(&strategy)
	}
	strategy.StrategyStateReference = publish("strategies/state/"+strategy.StrategyID+"/0.1.0.json", map[string]any{"strategy_id": strategy.StrategyID, "version": "0.1.0", "stage": "provisional_paper"})
	program.StrategyContexts = append(program.StrategyContexts, publish("workspace/automation/runtime-control/contexts/strategy-d1.json", strategy))
	program.NotBefore, program.ExpiresAt = f.at.Add(-48*time.Hour), f.at.Add(48*time.Hour)
	writeCommandJSON(t, f.config.ProgramContextPath, program)
}

func (f *lifecycleFixture) openingWeaknessSignal(t *testing.T, contract string, side agentpaperexecution.Side) {
	t.Helper()
	writeCommandJSON(t, f.config.SignalPath, agentpaperexecution.PortfolioSignal{SchemaVersion: 1, StrategyID: openingWeaknessStrategyID, StrategyVersion: "0.1.0", TradingDate: f.config.TradingDate, ContractID: contract, Side: side, ObservedAt: f.at.Add(-10 * time.Second), Regime: "Sideway", RegimeConfidence: .8, Simulation: true, LiveEffect: "none"})
}

func openingWeaknessCash(t *testing.T, f *lifecycleFixture, want string) {
	t.Helper()
	result, err := openingWeaknessReady(context.Background(), f.config)
	if err != nil || result["status"] != "cash" || result["reason"] != want || result["broker_order_created"] != false || result["transaction_authority"] != false || result["simulation"] != true || result["live_effect"] != "none" {
		t.Fatalf("want cash %s, got %v err=%v", want, result, err)
	}
}

func (f *lifecycleFixture) dayLot(t *testing.T, strategyID string) (agentpaperexecution.PortfolioRuntimeContext, bool) {
	t.Helper()
	for _, lot := range f.ledger(t).State.Book().Day {
		if lot.StrategyID == strategyID {
			return agentpaperexecution.PortfolioRuntimeContext{StrategyID: lot.StrategyID}, true
		}
	}
	return agentpaperexecution.PortfolioRuntimeContext{}, false
}

func (f *lifecycleFixture) bookNet(t *testing.T) int {
	t.Helper()
	book := f.ledger(t).State.Book()
	net := 0
	for _, lot := range append(append([]multidaypaper.Position{}, book.Day...), book.MultiDay...) {
		net += lot.Exposure()
	}
	return net
}

func closeOpeningWeaknessAt(t *testing.T, f *lifecycleFixture, hour, minute int) map[string]any {
	t.Helper()
	f.clock(hour, minute)
	result, err := closePortfolioOpeningWeaknessWithBroker(context.Background(), f.config, f.factory)
	if err != nil {
		t.Fatalf("D1 close at %02d:%02d: %v", hour, minute, err)
	}
	if result["strategy_id"] != openingWeaknessStrategyID || result["close_reason"] != "strategy_exit" || result["simulation"] != true || result["live_effect"] != "none" {
		t.Fatalf("D1 close answer %v", result)
	}
	return result
}

func TestOpeningWeaknessShortsAt0901AndClosesItsOwnLotAt1340(t *testing.T) {
	f := newLifecycleFixture(t, agentpaperexecution.Sell)
	f.config.TradingDate = "2026-10-13"
	f.clock(9, 1)
	f.withOpeningWeakness(t, nil)
	openingWeaknessCash(t, f, "regime_unavailable")
	f.acceptRegime(t, "Bull", .8)
	ready, err := openingWeaknessReady(context.Background(), f.config)
	if err != nil || ready["status"] != "ready" || ready["contract_id"] != "TMF202610" || ready["strategy_id"] != openingWeaknessStrategyID || ready["side"] != nil || ready["broker_order_created"] != false {
		t.Fatalf("09:01 not ready: %v err=%v", ready, err)
	}
	f.openingWeaknessSignal(t, "TMF202610", agentpaperexecution.Sell)
	f.open(t, false)
	if _, held := f.dayLot(t, openingWeaknessStrategyID); !held || f.submissions() != 1 {
		t.Fatalf("D1 short not opened: submissions=%d", f.submissions())
	}
	openingWeaknessCash(t, f, "opening_weakness_held")
	// Before its exit minute nothing calls for the close; at 13:40 it closes
	// only its own lot, and a repeat answers not_held without a Broker call.
	closed := closeOpeningWeaknessAt(t, f, 13, 40)
	if closed["status"] != "strategy_closed" || f.submissions() != 2 {
		t.Fatalf("D1 13:40 close: %v submissions=%d", closed, f.submissions())
	}
	if _, held := f.dayLot(t, openingWeaknessStrategyID); held {
		t.Fatal("D1 lot still held after its exit")
	}
	if again := closeOpeningWeaknessAt(t, f, 13, 41); again["status"] != "not_held" || f.submissions() != 2 {
		t.Fatalf("repeat close: %v submissions=%d", again, f.submissions())
	}
	f.clock(9, 1)
	openingWeaknessCash(t, f, "closed_today")
	f.finish(t)
}

func TestOpeningWeaknessReadyAnswersOnlyInsideItsEntryMinute(t *testing.T) {
	for _, minute := range []int{0, 3} {
		f := newLifecycleFixture(t, agentpaperexecution.Sell)
		f.config.TradingDate = "2026-10-13"
		f.clock(9, minute)
		f.withOpeningWeakness(t, nil)
		f.acceptRegime(t, "Bull", .8)
		openingWeaknessCash(t, f, "outside_entry_minute")
	}
}

// The Runtime refuses a D1 signal it cannot derive itself: a long side, a
// contract other than the front month, or an entry after its minute.
func TestOpenRefusesAnOpeningWeaknessSignalThatContradictsTheFrozenRule(t *testing.T) {
	for _, tc := range []struct {
		name     string
		contract string
		side     agentpaperexecution.Side
		minute   int
	}{{"long_side", "TMF202610", agentpaperexecution.Buy, 1}, {"wrong_contract", "TMF202611", agentpaperexecution.Sell, 1}, {"late", "TMF202610", agentpaperexecution.Sell, 4}} {
		t.Run(tc.name, func(t *testing.T) {
			f := newLifecycleFixture(t, agentpaperexecution.Sell)
			f.config.TradingDate = "2026-10-13"
			f.clock(9, 1)
			f.withOpeningWeakness(t, nil)
			f.acceptRegime(t, "Bull", .8)
			f.clock(9, tc.minute)
			f.openingWeaknessSignal(t, tc.contract, tc.side)
			_, err := openPortfolioWithBroker(context.Background(), f.config, func(agentpaperexecution.ShioajiBrokerConfig) (agentpaperexecution.Broker, error) {
				t.Fatal("refused signal reached the Broker")
				return nil, nil
			})
			var notSubmitted *portfolioNotSubmittedError
			if !errors.As(err, &notSubmitted) || notSubmitted.code != "day_entry_not_eligible" {
				t.Fatalf("want day_entry_not_eligible, got %v", err)
			}
			if f.submissions() != 0 {
				t.Fatal("refused signal sent an order")
			}
		})
	}
}

// A roster without D1 has nothing for D1's exit minute to close: the Runtime
// answers without a Broker call so the Host's tick continues.
func TestOpeningWeaknessCloseWithoutD1InTheRosterIsNotConfigured(t *testing.T) {
	f := newLifecycleFixture(t, agentpaperexecution.Buy)
	f.config.TradingDate = "2026-10-13"
	f.clock(13, 40)
	result, err := closePortfolioOpeningWeaknessWithBroker(context.Background(), f.config, func(agentpaperexecution.ShioajiBrokerConfig) (agentpaperexecution.Broker, error) {
		t.Fatal("not configured close reached the Broker")
		return nil, nil
	})
	if err != nil || result["status"] != "not_configured" || result["strategy_id"] != openingWeaknessStrategyID || result["live_effect"] != "none" {
		t.Fatalf("want not_configured, got %v err=%v", result, err)
	}
}

// D1 shorts on a day E1 holds its multi-day long in the study (about 11 to
// 17 of its 71 TMF trades fell on E1 or B1 holding days). Risk never lets an
// opening order net against another strategy's position, so D1 stays out on
// such a day with its own named reason, and E1's long is untouched.
func TestOpeningWeaknessStaysOutOnADayAnotherStrategyIsLong(t *testing.T) {
	f := turnOfMonthFixture(t, "2026-10-30", nil)
	f.withOpeningWeakness(t, nil)
	f.acceptRegime(t, "Bull", .8)
	if result, err := strategyReady(context.Background(), f.config, turnOfMonthStrategyID); err != nil || result["status"] != "signal" {
		t.Fatalf("E1 not ready: %v err=%v", result, err)
	}
	f.open(t, false)
	if !f.multiDayHeld(t) || f.bookNet(t) != 1 {
		t.Fatal("E1 long not opened")
	}
	afterE1 := f.submissions()
	f.clock(9, 1)
	openingWeaknessCash(t, f, "opposite_position_held")
	// A signal file written anyway still never nets the account: Risk
	// rejects the opening order before the Broker sees it.
	f.openingWeaknessSignal(t, "TMF202611", agentpaperexecution.Sell)
	opened := f.step(t, "open", func() (map[string]any, error) { return openPortfolioWithBroker(f.ctx, f.config, f.factory) }, false)
	if opened["status"] != "rejected" || f.submissions() != afterE1 || f.bookNet(t) != 1 {
		t.Fatalf("D1 netted E1: %v submissions=%d", opened, f.submissions())
	}
	if _, held := f.dayLot(t, openingWeaknessStrategyID); held || !f.multiDayHeld(t) {
		t.Fatal("book changed")
	}
	if closed := closeOpeningWeaknessAt(t, f, 13, 40); closed["status"] != "not_held" || !f.multiDayHeld(t) {
		t.Fatalf("D1 exit touched E1: %v", closed)
	}
}
