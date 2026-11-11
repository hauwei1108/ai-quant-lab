package agentpaperexecution

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
)

func TestVersionedPortfolioContextBuildsOnlyBoundedNoOrderRehearsal(t *testing.T) {
	root := t.TempDir()
	evidencePath := filepath.Join(root, "workspace", "evidence.yaml")
	if err := os.MkdirAll(filepath.Dir(evidencePath), 0o750); err != nil {
		t.Fatal(err)
	}
	evidenceRaw := []byte("status: frozen\n")
	if err := os.WriteFile(evidencePath, evidenceRaw, 0o600); err != nil {
		t.Fatal(err)
	}
	stateRaw, _ := json.Marshal(map[string]any{"strategy_id": "tmf-bull-test", "version": "0.3.0", "stage": "experimental_paper"})
	statePath := filepath.Join(root, "strategies", "state", "tmf-bull-test", "0.3.0.json")
	if err := os.MkdirAll(filepath.Dir(statePath), 0o750); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(statePath, stateRaw, 0o600); err != nil {
		t.Fatal(err)
	}
	contextValue := PortfolioRuntimeContext{
		SchemaVersion: 1, ContextID: "tmf-portfolio-runtime", Version: "1.0.0", TaskID: "bull-multi-day-rehearsal", Mode: "development", Status: "rehearsal", Product: "TMF",
		StrategyID: "tmf-bull-test", StrategyVersion: "0.3.0", StrategyStage: "experimental_paper", Lane: multidaypaper.MultiDayLane, ExecutionSession: multidaypaper.NightSession,
		MaximumContracts: 1, PlannedLossTWD: 6000, RoundTripCostsTWD: 160, StopDistancePoints: 584, MaximumHoldingDays: 20,
		RegimePolicy: multidaypaper.ExitOutsideHeldRegimes, HeldRegimes: []string{"Bull"}, RegimeThreshold: .7, OvernightStressTWD: 6000,
		OperationalReleaseID: "paper-release", StrategyStateReference: PortfolioEvidenceRef{Path: "strategies/state/tmf-bull-test/0.3.0.json", SHA256: digestPortfolioBytes(stateRaw)}, RepositoryEvidence: []PortfolioEvidenceRef{{Path: "workspace/evidence.yaml", SHA256: digestPortfolioBytes(evidenceRaw)}},
		Simulation: true, BrokerOrders: false, AutomationInitialState: "PAUSED", LiveEffect: "none",
	}
	contextPath := filepath.Join(root, "workspace", "context", "portfolio-runtime.json")
	if err := os.MkdirAll(filepath.Dir(contextPath), 0o750); err != nil {
		t.Fatal(err)
	}
	writePortfolioJSON(t, contextPath, contextValue)
	loaded, err := LoadPortfolioRuntimeContext(contextPath, root)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = LoadActivePortfolioRuntimeContext(contextPath, root); err == nil {
		t.Fatal("rehearsal Context obtained active Paper authority")
	}
	now := time.Date(2026, 9, 22, 15, 0, 0, 0, taipei())
	signalPath := filepath.Join(root, "signal.json")
	writePortfolioJSON(t, signalPath, PortfolioSignal{SchemaVersion: 1, StrategyID: contextValue.StrategyID, StrategyVersion: contextValue.StrategyVersion, TradingDate: "2026-09-23", ContractID: "TMF202610", Side: Buy, ObservedAt: now, Regime: "Bull", RegimeConfidence: .8, Simulation: true, LiveEffect: "none"})
	signal, err := LoadPortfolioSignal(signalPath, loaded, now)
	if err != nil {
		t.Fatal(err)
	}
	request, err := loaded.OpenRequest(signal, 45_000, multidaypaper.PortfolioLimits{})
	if err != nil || request.Opening.Lane != multidaypaper.MultiDayLane || request.Opening.MaximumHoldingDays != 20 || request.Risk.Order.PlannedLossTWD != 6000 || request.Risk.Order.ProtectiveStopTWD != 44_416 || !request.Risk.Order.OvernightPosition || !request.Risk.Stress.Passed {
		t.Fatalf("request=%+v err=%v", request, err)
	}
	broker := &portfolioBrokerFixture{snapshots: []AccountSnapshot{portfolioSnapshot(now, 370_000, map[string]int{}), portfolioSnapshot(now, 370_000, map[string]int{})}}
	store := &portfolioStoreFixture{}
	caller, err := NewPortfolioCaller(PortfolioCallerConfig{ReleaseID: loaded.OperationalReleaseID, CycleID: "agent-paper-20260923", SourceSHA256: loaded.sha256, Broker: broker, Store: store, Now: func() time.Time { return now }})
	if err != nil {
		t.Fatal(err)
	}
	runtime, _ := NewPortfolioRuntime(caller)
	calendar := loadAgentCalendar(t)
	result, err := runtime.RehearseOpen(context.Background(), PortfolioOpenCommand{ClientOrderID: "agent-paper-20260923-multi-day-entry-1", TradingDate: signal.TradingDate, Calendar: &calendar, Risk: request})
	if err != nil || result.State != "prepared_no_submit" || result.PendingOrder || broker.submitted || len(store.ledger.State.Positions) != 0 {
		t.Fatalf("result=%+v broker=%+v ledger=%+v err=%v", result, broker, store.ledger, err)
	}

	contextValue.StrategyStage = "backtested"
	writePortfolioJSON(t, contextPath, contextValue)
	if _, err = LoadPortfolioRuntimeContext(contextPath, root); err == nil {
		t.Fatal("a backtested-only strategy obtained Runtime rehearsal authority")
	}

	contextValue.StrategyStage = "experimental_paper"
	contextValue.Mode = "paper"
	contextValue.Status = "active"
	contextValue.BrokerOrders = true
	contextValue.AutomationInitialState = "ACTIVE"
	activePath := filepath.Join(root, "workspace", "automation", "runtime-control", "contexts", "portfolio-runtime.json")
	if err := os.MkdirAll(filepath.Dir(activePath), 0o750); err != nil {
		t.Fatal(err)
	}
	writePortfolioJSON(t, activePath, contextValue)
	active, err := LoadActivePortfolioRuntimeContext(activePath, root)
	if err != nil || !active.BrokerOrders || active.Mode != "paper" || active.Status != "active" {
		t.Fatalf("active Paper Context was not loaded: context=%+v err=%v", active, err)
	}
	if _, err = LoadPortfolioRuntimeContext(activePath, root); err == nil {
		t.Fatal("active Paper Context was accepted by the no-order rehearsal loader")
	}
}

func TestCheckedInSectorPortfolioRehearsalContextBindsFrozenStrategyFacts(t *testing.T) {
	root, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(root, "workspace", "context", "tmf-sector-relative-portfolio-runtime-rehearsal-0.1.0.json")
	value, err := LoadPortfolioRuntimeContext(path, root)
	if err != nil {
		t.Fatal(err)
	}
	if value.StrategyID != "tmf-sector-relative-sideway-reversal-provisional" || value.StrategyVersion != "0.1.0" || value.StrategyStage != "provisional_paper" || value.Lane != multidaypaper.DayLane || value.ExecutionSession != multidaypaper.DaySession || value.PlannedLossTWD != 3960 || value.StopDistancePoints != 380 || value.RoundTripCostsTWD != 160 || value.BrokerOrders || value.AutomationInitialState != "PAUSED" {
		t.Fatalf("checked-in rehearsal context drifted: %+v", value)
	}
}

func writePortfolioJSON(t *testing.T, path string, value any) {
	t.Helper()
	raw, err := json.MarshalIndent(value, "", "  ")
	if err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(path, append(raw, '\n'), 0o600); err != nil {
		t.Fatal(err)
	}
}

func TestMultiDayContextDeclaresOvernightStressUpToTheAggregateCap(t *testing.T) {
	// E1 turn-of-month: 380-point stop, 3,960 planned, worst historical
	// overnight gap 17,130 (2025-04-07). Owner Decision 2026-10-31 lets the
	// multi-day lane declare it; a day-lane night lot still may not.
	base := PortfolioRuntimeContext{
		SchemaVersion: 1, ContextID: "tmf-portfolio-runtime", Version: "1.0.0", TaskID: "turn-of-month-rehearsal", Mode: "development", Status: "rehearsal", Product: "TMF",
		StrategyID: "tmf-turn-of-month-long", StrategyVersion: "0.1.0", StrategyStage: "provisional_paper", Lane: multidaypaper.MultiDayLane, ExecutionSession: multidaypaper.DaySession,
		MaximumContracts: 1, PlannedLossTWD: 3960, RoundTripCostsTWD: 160, StopDistancePoints: 380, MaximumHoldingDays: 4,
		RegimePolicy: multidaypaper.IgnoreRegimeAfterEntry, HeldRegimes: []string{"Bull", "Bear", "Sideway"}, RegimeThreshold: .6, OvernightStressTWD: 17130,
		WeekendHolding: true, WeekendStressLossTWD: 17130, WeekendEvidenceID: "development-evidence-e1",
		OperationalReleaseID: "paper-release", StrategyStateReference: PortfolioEvidenceRef{Path: "strategies/state/x.json", SHA256: strings.Repeat("a", 64)}, RepositoryEvidence: []PortfolioEvidenceRef{{Path: "workspace/evidence.yaml", SHA256: strings.Repeat("b", 64)}},
		Simulation: true, BrokerOrders: false, AutomationInitialState: "PAUSED", LiveEffect: "none",
	}
	if err := base.validate(true); err != nil {
		t.Fatalf("E1-shaped multi-day Context rejected: %v", err)
	}
	over := base
	over.OvernightStressTWD = paperrisk.TMFMultiDayOvernightStressCapTWD + 1
	if over.validate(true) == nil {
		t.Fatal("multi-day Context declared overnight stress above the aggregate cap")
	}
	night := base
	night.Lane, night.ExecutionSession, night.MaximumHoldingDays, night.WeekendHolding, night.WeekendStressLossTWD, night.WeekendEvidenceID = multidaypaper.DayLane, multidaypaper.NightSession, 1, false, 0, ""
	if night.validate(true) == nil {
		t.Fatal("day-lane night Context borrowed the multi-day overnight cap")
	}
	night.OvernightStressTWD = paperrisk.TMFDailyForcedPauseTWD
	if err := night.validate(true); err != nil {
		t.Fatalf("night Context at the forced-pause bound rejected: %v", err)
	}
}

// A Context names its entry kind, its frozen signal config and, for a
// signal_runtime strategy, the generator rule; every part is bounded, the
// entry must sit in its lane, and a generator belongs only to signal_runtime.
func TestContextEntryAndGeneratorRuleAreBoundedToTheLane(t *testing.T) {
	base := PortfolioRuntimeContext{
		SchemaVersion: 1, ContextID: "tmf-portfolio-runtime", Version: "1.0.0", TaskID: "fixture", Mode: "development", Status: "rehearsal", Product: "TMF",
		StrategyID: "tmf-fixture-long", StrategyVersion: "0.1.0", StrategyStage: "provisional_paper", Lane: multidaypaper.MultiDayLane, ExecutionSession: multidaypaper.DaySession,
		MaximumContracts: 1, PlannedLossTWD: 3960, RoundTripCostsTWD: 160, StopDistancePoints: 380, MaximumHoldingDays: 20,
		RegimePolicy: multidaypaper.IgnoreRegimeAfterEntry, HeldRegimes: []string{"Bull"}, RegimeThreshold: .6, OvernightStressTWD: 17130,
		WeekendHolding: true, WeekendStressLossTWD: 17130, WeekendEvidenceID: "evidence",
		OperationalReleaseID: "paper-release", StrategyStateReference: PortfolioEvidenceRef{Path: "strategies/state/x.json", SHA256: strings.Repeat("a", 64)}, RepositoryEvidence: []PortfolioEvidenceRef{{Path: "workspace/evidence.yaml", SHA256: strings.Repeat("b", 64)}},
		Simulation: true, BrokerOrders: false, AutomationInitialState: "PAUSED", LiveEffect: "none",
	}
	config := &PortfolioEvidenceRef{Path: "workspace/research/signal.yaml", SHA256: strings.Repeat("c", 64)}
	rule := &PortfolioGeneratorRule{ExpiryRule: ExpiryRuleClipHolding, FlatReason: "no_breakout", MinimumExpiryTradingDays: 3}
	accepted := []func(*PortfolioRuntimeContext){
		func(c *PortfolioRuntimeContext) {},
		func(c *PortfolioRuntimeContext) {
			c.Entry, c.SignalConfig, c.Generator = EntrySignalRuntime, config, rule
		},
		func(c *PortfolioRuntimeContext) {
			c.Entry, c.SignalConfig, c.Generator = EntrySignalRuntime, config, &PortfolioGeneratorRule{ExpiryRule: ExpiryRuleWindowAfterHolding, FlatReason: "deviation_not_extreme", MinimumExpiryTradingDays: 3, ContractCheck: ContractCheckBasisFrontMonth}
		},
		func(c *PortfolioRuntimeContext) { c.Entry, c.SignalConfig = EntryMonthEndGenerator, config },
	}
	for i, mutate := range accepted {
		value := base
		mutate(&value)
		if err := value.validate(true); err != nil {
			t.Fatalf("accepted shape %d rejected: %v", i, err)
		}
	}
	rejected := map[string]func(*PortfolioRuntimeContext){
		"entry_without_config":    func(c *PortfolioRuntimeContext) { c.Entry = EntryMonthEndGenerator },
		"config_without_entry":    func(c *PortfolioRuntimeContext) { c.SignalConfig = config },
		"generator_without_entry": func(c *PortfolioRuntimeContext) { c.Generator = rule },
		"unknown_entry":           func(c *PortfolioRuntimeContext) { c.Entry, c.SignalConfig = "new_generator", config },
		"day_entry_in_multi_day":  func(c *PortfolioRuntimeContext) { c.Entry, c.SignalConfig = EntryOpeningWeakness, config },
		"signal_runtime_no_rule":  func(c *PortfolioRuntimeContext) { c.Entry, c.SignalConfig = EntrySignalRuntime, config },
		"month_end_with_rule": func(c *PortfolioRuntimeContext) {
			c.Entry, c.SignalConfig, c.Generator = EntryMonthEndGenerator, config, rule
		},
		"bad_expiry_rule": func(c *PortfolioRuntimeContext) {
			c.Entry, c.SignalConfig, c.Generator = EntrySignalRuntime, config, &PortfolioGeneratorRule{ExpiryRule: "someday", FlatReason: "no_breakout", MinimumExpiryTradingDays: 3}
		},
		"bad_flat_reason": func(c *PortfolioRuntimeContext) {
			c.Entry, c.SignalConfig, c.Generator = EntrySignalRuntime, config, &PortfolioGeneratorRule{ExpiryRule: ExpiryRuleClipHolding, FlatReason: "PRIVATE SECRET", MinimumExpiryTradingDays: 3}
		},
		"zero_expiry_days": func(c *PortfolioRuntimeContext) {
			c.Entry, c.SignalConfig, c.Generator = EntrySignalRuntime, config, &PortfolioGeneratorRule{ExpiryRule: ExpiryRuleClipHolding, FlatReason: "no_breakout"}
		},
		"bad_contract_check": func(c *PortfolioRuntimeContext) {
			c.Entry, c.SignalConfig, c.Generator = EntrySignalRuntime, config, &PortfolioGeneratorRule{ExpiryRule: ExpiryRuleClipHolding, FlatReason: "no_breakout", MinimumExpiryTradingDays: 3, ContractCheck: "any"}
		},
		"bad_config_sha": func(c *PortfolioRuntimeContext) {
			c.Entry, c.SignalConfig = EntryMonthEndGenerator, &PortfolioEvidenceRef{Path: "workspace/research/signal.yaml", SHA256: "short"}
		},
	}
	for name, mutate := range rejected {
		value := base
		mutate(&value)
		if value.validate(true) == nil {
			t.Fatalf("%s accepted", name)
		}
	}
}

func TestCheckedInTurnOfMonthRehearsalContextBindsTheFrozenMultiDayAdmission(t *testing.T) {
	root, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(root, "workspace", "context", "tmf-turn-of-month-long-portfolio-runtime-rehearsal-0.1.0.json")
	value, err := LoadPortfolioRuntimeContext(path, root)
	if err != nil {
		t.Fatal(err)
	}
	if value.StrategyID != "tmf-turn-of-month-long" || value.StrategyVersion != "0.1.0" || value.StrategyStage != "provisional_paper" || value.Lane != multidaypaper.MultiDayLane || value.ExecutionSession != multidaypaper.DaySession || value.PlannedLossTWD != 3960 || value.StopDistancePoints != 380 || value.RoundTripCostsTWD != 160 || value.MaximumHoldingDays != 4 || value.OvernightStressTWD != 17130 || !value.WeekendHolding || value.WeekendStressLossTWD != 17130 || value.RollAllowed || value.RegimeThreshold != .6 || value.BrokerOrders || value.AutomationInitialState != "PAUSED" {
		t.Fatalf("checked-in rehearsal context drifted: %+v", value)
	}
	// The same numbers build a Risk request the multi-day gate accepts with an
	// empty book and a verified 320,000 account, and nothing is submitted.
	now := time.Date(2026, 11, 30, 8, 47, 0, 0, taipei())
	signalPath := filepath.Join(t.TempDir(), "signal.json")
	writePortfolioJSON(t, signalPath, PortfolioSignal{SchemaVersion: 1, StrategyID: value.StrategyID, StrategyVersion: value.StrategyVersion, TradingDate: "2026-11-30", ContractID: "TMF202612", Side: Buy, ObservedAt: now, Regime: "Sideway", RegimeConfidence: .6, Simulation: true, LiveEffect: "none"})
	signal, err := LoadPortfolioSignal(signalPath, value, now)
	if err != nil {
		t.Fatal(err)
	}
	limits := multidaypaper.PortfolioLimits{MaximumDayContracts: 4, MaximumAccountContracts: 5, MaximumPlannedLossTWD: 20_000}
	request, err := value.OpenRequest(signal, 45_000, limits)
	if err != nil || request.Opening.Lane != multidaypaper.MultiDayLane || request.Opening.MaximumHoldingDays != 4 || request.Risk.Order.ProtectiveStopTWD != 44_620 || !request.Risk.Order.OvernightPosition || request.Risk.Stress.BufferedWorstLossTWD != 17130 {
		t.Fatalf("request=%+v err=%v", request, err)
	}
	request.Account = multidaypaper.AccountSnapshot{SnapshotID: "verified", CapturedAt: request.Risk.Snapshot.AsOf, VerifiedEquityTWD: 320_000, EquityVerified: true, Reconciled: true, NetByContract: map[string]int{}}
	request.Risk.Snapshot = paperrisk.TMFAccountSnapshot{SourceTool: "broker", Verified: true, AsOf: now.Add(-time.Minute), EquityTWD: 320_000, AccountHighWaterTWD: 320_000, AvailableMarginTWD: 320_000}
	request.Account.CapturedAt = request.Risk.Snapshot.AsOf
	request.Risk.EvaluatedAt, request.Opening.OpenedAt = now, now
	decision, err := paperrisk.EvaluateTMFPortfolio(context.Background(), request)
	if err != nil || !decision.Allowed() {
		t.Fatalf("Risk rejected the frozen E1 entry: %+v %v", decision, err)
	}
}
