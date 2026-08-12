package paperselection_test

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/marketdata"
	"github.com/hauwei1108/ai-quant-lab/internal/papercontract"
	"github.com/hauwei1108/ai-quant-lab/internal/paperselection"
	"github.com/hauwei1108/ai-quant-lab/internal/policylease"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimeintegration"
	"github.com/hauwei1108/ai-quant-lab/internal/strategycatalog"
)

func TestSelectorWithNoPaperEligibleStrategiesBuildsCashLocalPaperRequest(t *testing.T) {
	selector, err := paperselection.NewSelector(emptyCatalog{}, rejectingSignals{})
	if err != nil {
		t.Fatal(err)
	}
	assessment, err := selector.Assess(context.Background(), assessmentRequest("daily-empty-20260812", "2026-08-12"))
	if err != nil {
		t.Fatal(err)
	}
	if len(assessment.Candidates) != 0 {
		t.Fatalf("candidates=%#v", assessment.Candidates)
	}

	request, err := selector.BuildLocalPaperRequest(assessment, paperselection.AgentDecision{
		Decision:  paperselection.DecisionCash,
		Rationale: "今日沒有具備 Paper 資格的策略，保持現金並於下一個完整交易日重新評估。",
	})
	if err != nil {
		t.Fatal(err)
	}
	if !request.Lease.NoTrade || request.Lease.RiskBudget.MaxContracts != 0 || len(request.Lease.StrategyAllocations) != 0 {
		t.Fatalf("lease=%#v", request.Lease)
	}
	if request.Decision.Decision != paperselection.DecisionCash || request.Decision.Rationale == "" {
		t.Fatalf("decision=%#v", request.Decision)
	}
	if len(request.LeaseJSON) == 0 {
		t.Fatal("cash request must carry a verifiable lease JSON")
	}
	bound, err := request.BindLocalPaper(paperselection.LocalPaperBindings{Market: emptyMarket{}})
	if err != nil || bound.PortfolioDecision == nil || bound.PortfolioDecision.Decision != paperselection.DecisionCash {
		t.Fatalf("bound=%#v err=%v", bound, err)
	}
}

func TestSelectorEvaluatesEveryEligibleStrategyAndPreservesAgentChoice(t *testing.T) {
	strategies := []strategycatalog.StrategySummary{
		{StrategyID: "alpha", Version: "1.0.0", Stage: "experimental_paper"},
		{StrategyID: "beta", Version: "2.0.0", Stage: "experimental_paper"},
	}
	catalog := newCatalog(strategies, map[string]strategycatalog.StrategyDetails{
		"alpha\x001.0.0": eligibleDetails("alpha", "1.0.0", "experimental_paper"),
		"beta\x002.0.0":  eligibleDetails("beta", "2.0.0", "experimental_paper"),
	})
	signals := newSignals(
		runtime.StrategySignal{StrategyID: "alpha", StrategyVersion: "1.0.0", Direction: 1, Evidence: signalEvidence()},
		runtime.StrategySignal{StrategyID: "beta", StrategyVersion: "2.0.0", Direction: 1, Evidence: signalEvidence()},
	)
	selector, err := paperselection.NewSelector(catalog, signals)
	if err != nil {
		t.Fatal(err)
	}
	assessment, err := selector.Assess(context.Background(), assessmentRequest("same-direction", "2026-08-12"))
	if err != nil {
		t.Fatal(err)
	}
	if len(assessment.Candidates) != 2 || len(signals.calls) != 2 {
		t.Fatalf("candidates=%#v calls=%#v", assessment.Candidates, signals.calls)
	}
	request, err := selector.BuildLocalPaperRequest(assessment, paperselection.AgentDecision{
		Decision:        paperselection.DecisionOrders,
		StrategyID:      "beta",
		StrategyVersion: "2.0.0",
		Rationale:       "兩個策略方向相同，但本日由 Agent 明確選擇 beta。",
	})
	if err != nil {
		t.Fatal(err)
	}
	if request.Lease.StrategyAllocations[0].StrategyID != "beta" || request.Signals[0].StrategyID != "beta" || request.Decision.StrategyID != "beta" {
		t.Fatalf("request identity drift=%#v", request)
	}
}

func TestSelectorLeavesConflictingSignalsToAgentAndAcceptsExplicitWinner(t *testing.T) {
	strategies := []strategycatalog.StrategySummary{
		{StrategyID: "long", Version: "1.0.0", Stage: "paper"},
		{StrategyID: "short", Version: "1.0.0", Stage: "paper"},
	}
	catalog := newCatalog(strategies, map[string]strategycatalog.StrategyDetails{
		"long\x001.0.0":  eligibleDetails("long", "1.0.0", "paper"),
		"short\x001.0.0": eligibleDetails("short", "1.0.0", "paper"),
	})
	signals := newSignals(
		runtime.StrategySignal{StrategyID: "long", StrategyVersion: "1.0.0", Direction: 1, Evidence: signalEvidence()},
		runtime.StrategySignal{StrategyID: "short", StrategyVersion: "1.0.0", Direction: -1, Evidence: signalEvidence()},
	)
	selector, _ := paperselection.NewSelector(catalog, signals)
	assessment, err := selector.Assess(context.Background(), assessmentRequest("conflict", "2026-08-12"))
	if err != nil || len(assessment.Candidates) != 2 {
		t.Fatalf("assessment=%#v err=%v", assessment, err)
	}
	request, err := selector.BuildLocalPaperRequest(assessment, paperselection.AgentDecision{Decision: paperselection.DecisionOrders, StrategyID: "short", StrategyVersion: "1.0.0", Rationale: "多空訊號衝突，由 Agent 明確選擇 short。"})
	if err != nil || request.Decision.StrategyID != "short" {
		t.Fatalf("request=%#v err=%v", request, err)
	}
}

func TestSelectorCarriesForeignOpeningGapGuardIntoLocalPaperRequest(t *testing.T) {
	ref := runtime.ForeignPositioningStrategyID
	catalog := newCatalog([]strategycatalog.StrategySummary{{StrategyID: ref, Version: "0.1.0", Stage: "experimental_paper"}}, map[string]strategycatalog.StrategyDetails{
		ref + "\x000.1.0": eligibleDetails(ref, "0.1.0", "experimental_paper"),
	})
	guard := &runtime.OpeningGapGuard{ExecutionDate: "2026-08-12", Contract: "202609", PriorClose: 45000, MaximumDirectionalGapReturn: 0.01}
	selector, _ := paperselection.NewSelector(catalog, newSignals(runtime.StrategySignal{StrategyID: ref, StrategyVersion: "0.1.0", Direction: 1, OpeningGapGuard: guard, Evidence: signalEvidence()}))
	assessment, err := selector.Assess(context.Background(), assessmentRequest("foreign-guard", "2026-08-12"))
	if err != nil || len(assessment.Candidates) != 1 {
		t.Fatalf("assessment=%#v err=%v", assessment, err)
	}
	request, err := selector.BuildLocalPaperRequest(assessment, paperselection.AgentDecision{Decision: paperselection.DecisionOrders, StrategyID: ref, StrategyVersion: "0.1.0", Rationale: "保留策略原始方向，交由 08:46 開盤檢查決定是否降為空手。"})
	if err != nil || request.Signals[0].OpeningGapGuard == nil || request.Signals[0].OpeningGapGuard.Contract != "202609" {
		t.Fatalf("request=%#v err=%v", request, err)
	}
}

func TestNewRuntimeSelectorComposesExistingReadOnlyEvaluationAdapter(t *testing.T) {
	row := strategycatalog.StrategySummary{StrategyID: "alpha", Version: "1.0.0", Stage: "paper"}
	catalog := newCatalog([]strategycatalog.StrategySummary{row}, map[string]strategycatalog.StrategyDetails{"alpha\x001.0.0": eligibleDetails("alpha", "1.0.0", "paper")})
	selector, err := paperselection.NewRuntimeSelector(
		marketdata.ProductTMF,
		fakeMarketData{},
		catalog,
		fakeEvaluationSource{},
		[]runtimeintegration.StrategyConfiguration{{Identity: runtimeintegration.StrategyIdentity{ID: "alpha", Version: "1.0.0", DefinitionPath: "strategies/library/alpha/1.0.0.yaml"}, ConfigPath: "workspace/configs/alpha.yaml"}},
	)
	if err != nil {
		t.Fatal(err)
	}
	assessment, err := selector.Assess(context.Background(), assessmentRequest("runtime-composition", "2026-08-12"))
	if err != nil || len(assessment.Candidates) != 1 || assessment.Candidates[0].Signal.Direction != 1 {
		t.Fatalf("assessment=%#v err=%v", assessment, err)
	}
}

func TestSelectorRejectsSelectionOutsideCandidateSet(t *testing.T) {
	catalog := newCatalog([]strategycatalog.StrategySummary{{StrategyID: "alpha", Version: "1.0.0", Stage: "paper"}}, map[string]strategycatalog.StrategyDetails{
		"alpha\x001.0.0": eligibleDetails("alpha", "1.0.0", "paper"),
	})
	selector, _ := paperselection.NewSelector(catalog, newSignals(runtime.StrategySignal{StrategyID: "alpha", StrategyVersion: "1.0.0", Direction: 1, Evidence: signalEvidence()}))
	assessment, err := selector.Assess(context.Background(), assessmentRequest("outside", "2026-08-12"))
	if err != nil {
		t.Fatal(err)
	}
	_, err = selector.BuildLocalPaperRequest(assessment, paperselection.AgentDecision{Decision: paperselection.DecisionOrders, StrategyID: "gamma", StrategyVersion: "9.0.0", Rationale: "未列入今日候選，不建立部位。"})
	if !errors.Is(err, paperselection.ErrSelectionNotCandidate) {
		t.Fatalf("err=%v", err)
	}
}

func TestSelectorRejectsForgedAssessmentAndBoundRequest(t *testing.T) {
	selector, err := paperselection.NewSelector(emptyCatalog{}, rejectingSignals{})
	if err != nil {
		t.Fatal(err)
	}
	assessment, err := selector.Assess(context.Background(), assessmentRequest("forgery", "2026-08-12"))
	if err != nil {
		t.Fatal(err)
	}
	forged := assessment
	forged.Context.Status = "retired"
	if _, err := selector.BuildLocalPaperRequest(forged, paperselection.AgentDecision{Decision: paperselection.DecisionCash, Rationale: "Context 被改寫時必須保持空手。"}); !errors.Is(err, paperselection.ErrInvalidRequest) {
		t.Fatalf("forged assessment err=%v", err)
	}
	request, err := selector.BuildLocalPaperRequest(assessment, paperselection.AgentDecision{Decision: paperselection.DecisionCash, Rationale: "今日沒有候選，保持現金。"})
	if err != nil {
		t.Fatal(err)
	}
	request.Decision.Rationale = "caller changed rationale"
	if _, err := request.BindLocalPaper(paperselection.LocalPaperBindings{Market: emptyMarket{}}); !errors.Is(err, paperselection.ErrInvalidRequest) {
		t.Fatalf("forged request err=%v", err)
	}
}

func TestSelectorFailsClosedForDriftIneligibleAndMissingEvidence(t *testing.T) {
	tests := []struct {
		name   string
		row    strategycatalog.StrategySummary
		detail strategycatalog.StrategyDetails
		signal runtime.StrategySignal
		reason string
	}{
		{name: "version drift", row: strategycatalog.StrategySummary{StrategyID: "alpha", Version: "1.0.0", Stage: "paper"}, detail: eligibleDetails("alpha", "2.0.0", "paper"), signal: runtime.StrategySignal{StrategyID: "alpha", StrategyVersion: "1.0.0", Direction: 1, Evidence: signalEvidence()}, reason: "strategy_identity_drift"},
		{name: "not paper eligible", row: strategycatalog.StrategySummary{StrategyID: "backtested", Version: "1.0.0", Stage: "backtested"}, detail: eligibleDetails("backtested", "1.0.0", "backtested"), signal: runtime.StrategySignal{StrategyID: "backtested", StrategyVersion: "1.0.0", Direction: 1, Evidence: signalEvidence()}, reason: "strategy_not_paper_eligible"},
		{name: "strategy evidence missing", row: strategycatalog.StrategySummary{StrategyID: "no-evidence", Version: "1.0.0", Stage: "paper"}, detail: func() strategycatalog.StrategyDetails {
			d := eligibleDetails("no-evidence", "1.0.0", "paper")
			d.EvidenceRefs = nil
			return d
		}(), signal: runtime.StrategySignal{StrategyID: "no-evidence", StrategyVersion: "1.0.0", Direction: 1, Evidence: signalEvidence()}, reason: "strategy_evidence_missing"},
		{name: "signal evidence missing", row: strategycatalog.StrategySummary{StrategyID: "signalless", Version: "1.0.0", Stage: "paper"}, detail: eligibleDetails("signalless", "1.0.0", "paper"), signal: runtime.StrategySignal{StrategyID: "signalless", StrategyVersion: "1.0.0", Direction: 1}, reason: "signal_evidence_missing"},
		{name: "foreign guard missing", row: strategycatalog.StrategySummary{StrategyID: runtime.ForeignPositioningStrategyID, Version: "0.1.0", Stage: "paper"}, detail: eligibleDetails(runtime.ForeignPositioningStrategyID, "0.1.0", "paper"), signal: runtime.StrategySignal{StrategyID: runtime.ForeignPositioningStrategyID, StrategyVersion: "0.1.0", Direction: 1, Evidence: signalEvidence()}, reason: "foreign_opening_gap_guard_missing"},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			catalog := newCatalog([]strategycatalog.StrategySummary{tc.row}, map[string]strategycatalog.StrategyDetails{tc.row.StrategyID + "\x00" + tc.row.Version: tc.detail})
			selector, _ := paperselection.NewSelector(catalog, newSignals(tc.signal))
			assessment, err := selector.Assess(context.Background(), assessmentRequest(tc.name, "2026-08-12"))
			if err != nil || len(assessment.Candidates) != 0 || len(assessment.Rejected) != 1 || assessment.Rejected[0].Reason != tc.reason {
				t.Fatalf("assessment=%#v err=%v", assessment, err)
			}
			if tc.reason == "strategy_evidence_missing" || tc.reason == "signal_evidence_missing" || tc.reason == "foreign_opening_gap_guard_missing" {
				if !assessment.Blocked {
					t.Fatal("eligible candidate data failure must block orders")
				}
				if _, err := selector.BuildLocalPaperRequest(assessment, paperselection.AgentDecision{Decision: paperselection.DecisionOrders, StrategyID: tc.row.StrategyID, StrategyVersion: tc.row.Version, Rationale: "資料不足時不得建立部位。"}); !errors.Is(err, paperselection.ErrInvalidDecision) {
					t.Fatalf("orders err=%v", err)
				}
				if _, err := selector.BuildLocalPaperRequest(assessment, paperselection.AgentDecision{Decision: paperselection.DecisionCash, Rationale: "資料不足，保持現金。"}); err != nil {
					t.Fatalf("cash err=%v", err)
				}
			}
		})
	}
}

const testSHA = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"

type emptyCatalog struct{}

func (emptyCatalog) List(context.Context, strategycatalog.ListQuery) ([]strategycatalog.StrategySummary, error) {
	return []strategycatalog.StrategySummary{}, nil
}

func (emptyCatalog) Get(context.Context, strategycatalog.StrategyRef) (strategycatalog.StrategyDetails, error) {
	return strategycatalog.StrategyDetails{}, nil
}

type rejectingSignals struct{}

func (rejectingSignals) Calculate(context.Context, runtime.MarketFrame, []policylease.StrategyAllocation) ([]runtime.StrategySignal, error) {
	return nil, nil
}

type scriptedCatalog struct {
	rows    []strategycatalog.StrategySummary
	details map[string]strategycatalog.StrategyDetails
}

func newCatalog(rows []strategycatalog.StrategySummary, details map[string]strategycatalog.StrategyDetails) scriptedCatalog {
	return scriptedCatalog{rows: rows, details: details}
}

func (c scriptedCatalog) List(context.Context, strategycatalog.ListQuery) ([]strategycatalog.StrategySummary, error) {
	return append([]strategycatalog.StrategySummary(nil), c.rows...), nil
}

func (c scriptedCatalog) Get(_ context.Context, ref strategycatalog.StrategyRef) (strategycatalog.StrategyDetails, error) {
	detail, ok := c.details[ref.StrategyID+"\x00"+ref.Version]
	if !ok {
		return strategycatalog.StrategyDetails{}, errors.New("missing fixture detail")
	}
	return detail, nil
}

type scriptedSignals struct {
	values []runtime.StrategySignal
	calls  []string
}

func newSignals(values ...runtime.StrategySignal) *scriptedSignals {
	for index := range values {
		if values[index].RawSignal == "" {
			values[index].RawSignal = signalValue(values[index].Direction)
		}
		if values[index].EffectiveSignal == "" {
			values[index].EffectiveSignal = signalValue(values[index].Direction)
		}
	}
	return &scriptedSignals{values: values}
}

func signalValue(direction int) string {
	switch direction {
	case 1:
		return "long"
	case -1:
		return "short"
	default:
		return "flat"
	}
}

func (s *scriptedSignals) Calculate(_ context.Context, _ runtime.MarketFrame, allocations []policylease.StrategyAllocation) ([]runtime.StrategySignal, error) {
	if len(allocations) != 1 {
		return nil, errors.New("fixture expected one allocation")
	}
	s.calls = append(s.calls, allocations[0].StrategyID+"\x00"+allocations[0].StrategyVersion)
	for _, signal := range s.values {
		if signal.StrategyID == allocations[0].StrategyID && signal.StrategyVersion == allocations[0].StrategyVersion {
			return []runtime.StrategySignal{signal}, nil
		}
	}
	return nil, errors.New("fixture signal missing")
}

func eligibleDetails(id, version, stage string) strategycatalog.StrategyDetails {
	return strategycatalog.StrategyDetails{
		Ref:                         strategycatalog.StrategyRef{StrategyID: id, Version: version},
		Lifecycle:                   strategycatalog.Lifecycle{StrategyID: id, Version: version, Stage: stage, PortfolioEvaluationEligible: true, PortfolioEligible: true},
		PortfolioEvaluationEligible: true,
		PortfolioEligible:           true,
		Market:                      strategycatalog.MarketContract{Product: "TMF", Session: "day", Frequency: "daily"},
		EvidenceRefs:                []strategycatalog.EvidenceRef{{Type: "strategy", Path: "memory://strategy", SHA256: testSHA}},
	}
}

func assessmentRequest(cycleID, asOf string) paperselection.AssessmentRequest {
	at, _ := time.Parse("2006-01-02T15:04:05-07:00", asOf+"T08:46:00+08:00")
	return paperselection.AssessmentRequest{CycleID: cycleID, At: at, Market: runtime.MarketFrame{FrameID: "frame-" + cycleID, Product: "TMF", Session: "day", AsOf: asOf, Evidence: []runtime.SourceEvidence{{Type: "market", Path: "memory://market", SHA256: testSHA}}}, Context: papercontract.TaskContext{SchemaVersion: 3, ContextID: "paper-context", Version: "1.0.0", TaskID: "paper-task-" + cycleID, Mode: "paper", Status: "active", Product: "TMF", Products: []string{"TMF"}, AsOf: asOf, ExecutionSession: "day", MaximumTotalContracts: 1}, Regime: papercontract.MarketRegime{SchemaVersion: 1, RegimeID: "regime-" + cycleID, AsOf: asOf, Product: "TMF", Session: "day", Direction: "Sideway", Volatility: "Normal", Confidence: 1, FinalDecider: "Market Agent", Evidence: []papercontract.Evidence{{Type: "market_agent_regime", Path: "memory://regime", SHA256: testSHA}}}, Contract: papercontract.Contract{Product: "TMF", Session: "day", Frequency: "daily"}}
}

func signalEvidence() []runtime.SourceEvidence {
	return []runtime.SourceEvidence{{Type: "signal", Path: "memory://signal", SHA256: testSHA}}
}

type emptyMarket struct{}

func (emptyMarket) Snapshot(context.Context, policylease.Lease) (runtime.MarketFrame, error) {
	return runtime.MarketFrame{FrameID: "bound-market", Product: "TMF", Session: "day", AsOf: "2026-08-12", Evidence: []runtime.SourceEvidence{{Type: "market", Path: "memory://market", SHA256: testSHA}}}, nil
}

type fakeMarketData struct{}

func (fakeMarketData) Status(context.Context, marketdata.Product) (marketdata.Status, error) {
	return marketdata.Status{}, nil
}

func (fakeMarketData) Summary(context.Context, marketdata.Product, marketdata.Session) (marketdata.Summary, error) {
	return marketdata.Summary{}, nil
}

type fakeEvaluationSource struct{}

func (fakeEvaluationSource) Evaluate(_ context.Context, request runtimeintegration.EvaluationRequest) (runtimeintegration.EvaluationResult, error) {
	return runtimeintegration.EvaluationResult{
		Identity: request.Identity, Product: request.Product, Session: request.Session, AsOf: request.AsOf,
		Window: runtimeintegration.EvaluationWindow{ConfigStartDate: "2026-01-01", ConfigEndDate: request.AsOf, MarketDataCutoff: request.AsOf, HistoricalConfigUnchanged: true},
		Signal: runtimeintegration.EvaluatedSignal{Raw: "long", Effective: "long"}, Authority: runtimeintegration.ResearchDryRunAuthority(), Evidence: []runtimeintegration.EvidenceReference{{Type: "evaluate", Path: "memory://evaluate", SHA256: testSHA}},
	}, nil
}
