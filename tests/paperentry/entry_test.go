package paperentry_test

import (
	"context"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/papercontract"
	"github.com/hauwei1108/ai-quant-lab/internal/paperentry"
	"github.com/hauwei1108/ai-quant-lab/internal/paperselection"
	"github.com/hauwei1108/ai-quant-lab/internal/policylease"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
	"github.com/hauwei1108/ai-quant-lab/internal/strategycatalog"
)

func TestDailyRunnerCashWritesDecisionReconciliationAndReview(t *testing.T) {
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: t.TempDir() + "/runtime.sqlite3"})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	selector, err := paperselection.NewSelector(emptyCatalog{}, emptySignals{})
	if err != nil {
		t.Fatal(err)
	}
	runner, err := paperentry.NewRunner(paperentry.Dependencies{
		Selector: selector,
		Market:   frameMarket{frame: validFrame("cash")},
		OpenJournal: func(cycleID string) (paperentry.Journal, error) {
			return opsruntime.NewLocalPaperJournal(store, cycleID)
		},
	})
	if err != nil {
		t.Fatal(err)
	}
	input := validInput(t, "daily-cash")
	input.AgentDecision = &runtime.PortfolioDecision{Decision: "cash", Rationale: "沒有當日合格候選，保持現金並於下一個完整交易日重評。"}
	result, err := runner.Run(context.Background(), input)
	if err != nil {
		t.Fatal(err)
	}
	if result.Cycle.Runtime.Outcome != "no_trade" || result.Cycle.Calls.Risk != 0 || result.Cycle.Calls.Execution != 0 || result.Cycle.Calls.Reconciliation != 1 || !result.Cycle.FinalReconciled {
		t.Fatalf("result=%#v", result)
	}
	decision, err := store.AgentDecisionEvidence(context.Background(), input.CycleID)
	if err != nil || decision.Decision.Decision != "cash" || decision.RequestID != result.RequestID {
		t.Fatalf("decision=%#v err=%v", decision, err)
	}
	review, err := store.PaperCycleEvidence(context.Background(), input.CycleID)
	if err != nil || review.Runtime.PortfolioDecision == nil || review.Runtime.PortfolioDecision.Decision != "cash" || review.BrokerEventCount != 0 || !review.FinalReconciled || review.Review.EdgeQualification != runtime.PaperEdgeUnknown {
		t.Fatalf("review=%#v err=%v", review, err)
	}
}

func TestDailyRunnerJournalsAgentDecisionBeforeOrderBindingFails(t *testing.T) {
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: t.TempDir() + "/runtime.sqlite3"})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	catalog := eligibleCatalog{details: strategycatalog.StrategyDetails{Ref: strategycatalog.StrategyRef{StrategyID: "controlled", Version: "1.0.0"}, Lifecycle: strategycatalog.Lifecycle{StrategyID: "controlled", Version: "1.0.0", Stage: "paper", PortfolioEvaluationEligible: true, PortfolioEligible: true}, PortfolioEvaluationEligible: true, PortfolioEligible: true, Market: strategycatalog.MarketContract{Product: "TMF", Session: "day", Frequency: "daily"}, EvidenceRefs: []strategycatalog.EvidenceRef{{Type: "strategy", Path: "memory://strategy", SHA256: testSHA}}}}
	selector, err := paperselection.NewSelector(catalog, selectedSignals{})
	if err != nil {
		t.Fatal(err)
	}
	runner, err := paperentry.NewRunner(paperentry.Dependencies{Selector: selector, Market: frameMarket{frame: validFrame("binding-fails")}, OpenJournal: func(cycleID string) (paperentry.Journal, error) {
		return opsruntime.NewLocalPaperJournal(store, cycleID)
	}})
	if err != nil {
		t.Fatal(err)
	}
	input := validInput(t, "decision-before-binding-fails")
	input.Configurations = []paperentry.Configuration{{StrategyID: "controlled", StrategyVersion: "1.0.0", DefinitionPath: "strategies/library/controlled/1.0.0.yaml", ConfigPath: "workspace/config.yaml", MarketRegimePath: "workspace/regime.json"}}
	input.AgentDecision = &runtime.PortfolioDecision{Decision: "orders", StrategyID: "controlled", StrategyVersion: "1.0.0", Rationale: "Agent decision must be durable before an incomplete execution binding is rejected."}
	if _, err := runner.Run(context.Background(), input); err == nil {
		t.Fatal("missing execution binding accepted")
	}
	decision, err := store.AgentDecisionEvidence(context.Background(), input.CycleID)
	if err != nil || decision.Decision.StrategyID != "controlled" || decision.RequestID == "" {
		t.Fatalf("decision evidence=%#v err=%v", decision, err)
	}
}

func TestDailyRunnerRequiresContextAndFreshSameDayRegime(t *testing.T) {
	selector, err := paperselection.NewSelector(emptyCatalog{}, emptySignals{})
	if err != nil {
		t.Fatal(err)
	}
	runner, err := paperentry.NewRunner(paperentry.Dependencies{Selector: selector, Market: frameMarket{frame: validFrame("invalid")}, OpenJournal: func(string) (paperentry.Journal, error) { return nil, nil }})
	if err != nil {
		t.Fatal(err)
	}
	input := validInput(t, "missing-context")
	input.Context = papercontract.TaskContext{}
	input.ContextSHA256, _ = papercontract.Digest(input.Context)
	input.AgentDecision = &runtime.PortfolioDecision{Decision: "cash", Rationale: "fail closed"}
	if _, err := runner.Run(context.Background(), input); err == nil {
		t.Fatal("missing active context accepted")
	}

	input = validInput(t, "stale-regime")
	input.Regime.AsOf = "2026-08-11"
	input.RegimeSHA256, _ = papercontract.Digest(input.Regime)
	if _, err := runner.Run(context.Background(), input); err == nil {
		t.Fatal("stale regime accepted")
	}

	input = validInput(t, "nil-decision")
	if _, err := runner.Run(context.Background(), input); err == nil {
		t.Fatal("nil Agent decision accepted")
	}
	input = validInput(t, "wrong-regime")
	input.Regime.Direction = "not-a-regime"
	input.RegimeSHA256, _ = papercontract.Digest(input.Regime)
	input.AgentDecision = &runtime.PortfolioDecision{Decision: "cash", Rationale: "invalid regime must stay fail closed"}
	if _, err := runner.Run(context.Background(), input); err == nil {
		t.Fatal("wrong regime accepted")
	}

	input = validInput(t, "stale-market")
	input.AgentDecision = &runtime.PortfolioDecision{Decision: "cash", Rationale: "stale market must stay fail closed"}
	staleMarketRunner, err := paperentry.NewRunner(paperentry.Dependencies{Selector: selector, Market: frameMarket{frame: validFrame("stale")}, OpenJournal: func(string) (paperentry.Journal, error) { return nil, nil }})
	if err != nil {
		t.Fatal(err)
	}
	staleFrame := validFrame("stale")
	staleFrame.AsOf = "2026-08-11"
	staleMarketRunner, _ = paperentry.NewRunner(paperentry.Dependencies{Selector: selector, Market: frameMarket{frame: staleFrame}, OpenJournal: func(string) (paperentry.Journal, error) { return nil, nil }})
	if _, err := staleMarketRunner.Run(context.Background(), input); err == nil {
		t.Fatal("stale market accepted")
	}
}

func TestDailyRunnerBindsOneSelectedIdentityIntoRuntimeAndSQLite(t *testing.T) {
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: t.TempDir() + "/runtime.sqlite3"})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	catalog := eligibleCatalog{details: strategycatalog.StrategyDetails{Ref: strategycatalog.StrategyRef{StrategyID: "controlled", Version: "1.0.0"}, Lifecycle: strategycatalog.Lifecycle{StrategyID: "controlled", Version: "1.0.0", Stage: "paper", PortfolioEvaluationEligible: true, PortfolioEligible: true}, PortfolioEvaluationEligible: true, PortfolioEligible: true, Market: strategycatalog.MarketContract{Product: "TMF", Session: "day", Frequency: "daily"}, EvidenceRefs: []strategycatalog.EvidenceRef{{Type: "strategy", Path: "memory://strategy", SHA256: testSHA}}}}
	selector, err := paperselection.NewSelector(catalog, selectedSignals{})
	if err != nil {
		t.Fatal(err)
	}
	runner, err := paperentry.NewRunner(paperentry.Dependencies{Selector: selector, Market: frameMarket{frame: validFrame("orders")}, OpenJournal: func(cycleID string) (paperentry.Journal, error) {
		return opsruntime.NewLocalPaperJournal(store, cycleID)
	}})
	if err != nil {
		t.Fatal(err)
	}
	input := validInput(t, "daily-orders")
	input.Configurations = []paperentry.Configuration{{StrategyID: "controlled", StrategyVersion: "1.0.0", DefinitionPath: "strategies/library/controlled/1.0.0.yaml", ConfigPath: "workspace/config.yaml", MarketRegimePath: "workspace/regime.json"}}
	input.AgentDecision = &runtime.PortfolioDecision{Decision: "orders", StrategyID: "controlled", StrategyVersion: "1.0.0", Rationale: "Agent 在已評估合格集合中明確選擇 controlled。"}
	input.Execution = &paperentry.ExecutionInput{RiskEvidence: papercontract.Evidence{Type: "risk_decision", Path: "memory://risk", SHA256: testSHA}, ProtectiveStopTWD: 44608, EntryMarket: paperentry.MarketInput{EvidenceID: "entry", Contract: "202609", Session: "day", ObservedAt: input.At, Open: 45000, Low: 44900, High: 45100, Close: 45000, Completed: true}, ExitMarket: paperentry.MarketInput{EvidenceID: "exit", Contract: "202609", Session: "day", ObservedAt: time.Date(2026, 8, 12, 13, 45, 0, 0, input.At.Location()), Open: 45020, Low: 44900, High: 45100, Close: 45020, Completed: true}}
	result, err := runner.Run(context.Background(), input)
	if err != nil {
		t.Fatal(err)
	}
	if result.Cycle.Runtime.Target != 1 || result.Cycle.Runtime.PortfolioDecision == nil || result.Cycle.Runtime.PortfolioDecision.StrategyID != "controlled" || result.Cycle.Calls.Risk != 1 || result.Cycle.Calls.Execution != 1 {
		t.Fatalf("result=%#v", result)
	}
	evidence, err := store.PaperCycleEvidence(context.Background(), input.CycleID)
	if err != nil || evidence.Runtime.PortfolioDecision == nil || evidence.Runtime.PortfolioDecision.StrategyVersion != "1.0.0" || evidence.Runtime.Signals[0].StrategyID != "controlled" {
		t.Fatalf("evidence=%#v err=%v", evidence, err)
	}
	decision, err := store.AgentDecisionEvidence(context.Background(), input.CycleID)
	if err != nil || decision.Decision.StrategyID != "controlled" || decision.Decision.StrategyVersion != "1.0.0" {
		t.Fatalf("decision=%#v err=%v", decision, err)
	}
}

func TestDailyRunnerRequiresForeignOpeningGuardBeforeNonZeroPaper(t *testing.T) {
	catalog := eligibleCatalog{details: strategycatalog.StrategyDetails{
		Ref:                         strategycatalog.StrategyRef{StrategyID: runtime.ForeignPositioningStrategyID, Version: "0.1.0"},
		Lifecycle:                   strategycatalog.Lifecycle{StrategyID: runtime.ForeignPositioningStrategyID, Version: "0.1.0", Stage: "paper", PortfolioEvaluationEligible: true, PortfolioEligible: true},
		PortfolioEvaluationEligible: true, PortfolioEligible: true,
		Market:       strategycatalog.MarketContract{Product: "TMF", Session: "day", Frequency: "daily"},
		EvidenceRefs: []strategycatalog.EvidenceRef{{Type: "strategy", Path: "memory://strategy", SHA256: testSHA}},
	}}
	input := validInput(t, "foreign-guard")
	input.AgentDecision = &runtime.PortfolioDecision{Decision: "orders", StrategyID: runtime.ForeignPositioningStrategyID, StrategyVersion: "0.1.0", Rationale: "Foreign strategy only permits a non-zero decision with its opening guard."}
	selector, err := paperselection.NewSelector(catalog, foreignSignals{})
	if err != nil {
		t.Fatal(err)
	}
	runner, err := paperentry.NewRunner(paperentry.Dependencies{Selector: selector, Market: frameMarket{frame: validFrame("foreign-missing-guard")}, OpenJournal: func(string) (paperentry.Journal, error) { return nil, nil }})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := runner.Run(context.Background(), input); err == nil {
		t.Fatal("foreign non-zero signal without opening guard was accepted")
	}

	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: t.TempDir() + "/runtime.sqlite3"})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	guard := &runtime.OpeningGapGuard{ExecutionDate: "2026-08-12", Contract: "202609", PriorClose: 45000, MaximumDirectionalGapReturn: 0.01}
	selector, err = paperselection.NewSelector(catalog, foreignSignals{guard: guard})
	if err != nil {
		t.Fatal(err)
	}
	runner, err = paperentry.NewRunner(paperentry.Dependencies{Selector: selector, Market: frameMarket{frame: validFrame("foreign-guard")}, OpenJournal: func(cycleID string) (paperentry.Journal, error) {
		return opsruntime.NewLocalPaperJournal(store, cycleID)
	}})
	if err != nil {
		t.Fatal(err)
	}
	input.CycleID = "foreign-guard-allowed"
	input.Context.TaskID = input.CycleID
	input.ContextSHA256, _ = papercontract.Digest(input.Context)
	input.Execution = &paperentry.ExecutionInput{RiskEvidence: papercontract.Evidence{Type: "risk_decision", Path: "memory://risk", SHA256: testSHA}, ProtectiveStopTWD: 44608, EntryMarket: paperentry.MarketInput{EvidenceID: "entry", Contract: "202609", Session: "day", ObservedAt: input.At, Open: 45000, Low: 44900, High: 45100, Close: 45000, Completed: true}, ExitMarket: paperentry.MarketInput{EvidenceID: "exit", Contract: "202609", Session: "day", ObservedAt: input.At.Add(4*time.Hour + 59*time.Minute), Open: 45020, Low: 44900, High: 45100, Close: 45020, Completed: true}}
	result, err := runner.Run(context.Background(), input)
	if err != nil {
		t.Fatal(err)
	}
	if result.Cycle.Runtime.Target != 1 || result.Cycle.Runtime.Signals[0].EntryGuardResult == nil || !result.Cycle.Runtime.Signals[0].EntryGuardResult.Passed {
		t.Fatalf("foreign guard result=%#v", result.Cycle.Runtime.Signals)
	}
}

type emptyCatalog struct{}

func (emptyCatalog) List(context.Context, strategycatalog.ListQuery) ([]strategycatalog.StrategySummary, error) {
	return []strategycatalog.StrategySummary{}, nil
}
func (emptyCatalog) Get(context.Context, strategycatalog.StrategyRef) (strategycatalog.StrategyDetails, error) {
	return strategycatalog.StrategyDetails{}, nil
}

type emptySignals struct{}

func (emptySignals) Calculate(context.Context, runtime.MarketFrame, []policylease.StrategyAllocation) ([]runtime.StrategySignal, error) {
	return nil, nil
}

type eligibleCatalog struct {
	details strategycatalog.StrategyDetails
}

func (c eligibleCatalog) List(context.Context, strategycatalog.ListQuery) ([]strategycatalog.StrategySummary, error) {
	return []strategycatalog.StrategySummary{{StrategyID: c.details.Ref.StrategyID, Version: c.details.Ref.Version, Stage: c.details.Lifecycle.Stage}}, nil
}
func (c eligibleCatalog) Get(context.Context, strategycatalog.StrategyRef) (strategycatalog.StrategyDetails, error) {
	return c.details, nil
}

type selectedSignals struct{}

func (selectedSignals) Calculate(context.Context, runtime.MarketFrame, []policylease.StrategyAllocation) ([]runtime.StrategySignal, error) {
	return []runtime.StrategySignal{{StrategyID: "controlled", StrategyVersion: "1.0.0", Direction: 1, RawSignal: "long", EffectiveSignal: "long", Evidence: []runtime.SourceEvidence{{Type: "signal", Path: "memory://signal", SHA256: testSHA}}}}, nil
}

type foreignSignals struct {
	guard *runtime.OpeningGapGuard
}

func (s foreignSignals) Calculate(context.Context, runtime.MarketFrame, []policylease.StrategyAllocation) ([]runtime.StrategySignal, error) {
	return []runtime.StrategySignal{{StrategyID: runtime.ForeignPositioningStrategyID, StrategyVersion: "0.1.0", Direction: 1, RawSignal: "long", EffectiveSignal: "long", OpeningGapGuard: s.guard, Evidence: []runtime.SourceEvidence{{Type: "signal", Path: "memory://signal", SHA256: testSHA}}}}, nil
}

type frameMarket struct{ frame runtime.MarketFrame }

func (m frameMarket) Snapshot(context.Context, policylease.Lease) (runtime.MarketFrame, error) {
	return m.frame, nil
}

func validInput(t *testing.T, cycleID string) paperentry.DailyInput {
	t.Helper()
	at := time.Date(2026, 8, 12, 8, 46, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	contextValue := papercontract.TaskContext{SchemaVersion: 3, ContextID: "paper-context", Version: "1.0.0", TaskID: cycleID, Mode: "paper", Status: "active", Product: "TMF", Products: []string{"TMF"}, AsOf: "2026-08-12", ExecutionSession: "day", MaximumTotalContracts: 1}
	regime := papercontract.MarketRegime{SchemaVersion: 1, RegimeID: cycleID + "-regime", AsOf: "2026-08-12", Product: "TMF", Session: "day", Direction: "Sideway", Volatility: "Normal", Confidence: 1, FinalDecider: "Market Agent", Evidence: []papercontract.Evidence{{Type: "market_agent_regime", Path: "memory://regime", SHA256: testSHA}}}
	contextDigest, _ := papercontract.Digest(contextValue)
	regimeDigest, _ := papercontract.Digest(regime)
	return paperentry.DailyInput{SchemaVersion: 1, CycleID: cycleID, At: at, Context: contextValue, ContextSHA256: contextDigest, Regime: regime, RegimeSHA256: regimeDigest, Contract: papercontract.Contract{Product: "TMF", Session: "day", Frequency: "daily"}}
}

func validFrame(id string) runtime.MarketFrame {
	return runtime.MarketFrame{FrameID: "frame-" + id, Product: "TMF", Session: "day", AsOf: "2026-08-12", Evidence: []runtime.SourceEvidence{{Type: "market_summary", Path: "memory://market", SHA256: testSHA}}}
}

const testSHA = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
