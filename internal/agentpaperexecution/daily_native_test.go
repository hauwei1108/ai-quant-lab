package agentpaperexecution

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/papercontract"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
	traderuntime "github.com/hauwei1108/ai-quant-lab/internal/runtime"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimeintegration"
	"github.com/hauwei1108/ai-quant-lab/internal/toolclient"
)

type dailySignalFixture struct {
	calls int
	root  string
	fail  string
}

type dailyOwnedSafetyBroker struct {
	*nativeBroker
	owner string
}

func (b *dailyOwnedSafetyBroker) BindExecutionOwner(context.Context) error { return nil }
func (b *dailyOwnedSafetyBroker) ExecutionTaskID() string                  { return b.owner }

func (e *dailySignalFixture) EvaluatePaper(ctx context.Context, request runtimeintegration.PaperEvaluationRequest) (runtimeintegration.EvaluationResult, error) {
	e.calls++
	if e.fail != "" && request.Identity.ID == e.fail {
		return runtimeintegration.EvaluationResult{}, errors.New("strategy evaluate failed")
	}
	// Cross the production caller/Tool seam before providing synthetic prices.
	// The old fixture skipped this and hid invalid absolute-path requests.
	runner, err := toolclient.NewProductionAdapter(e.root)
	if err != nil {
		return runtimeintegration.EvaluationResult{}, err
	}
	if _, err = runner.EvaluatePaper(ctx, toolclient.StrategyPaperEvaluateRequest{StrategyID: request.Identity.ID, StrategyVersion: request.Identity.Version, Product: request.Product, ConfigPath: request.ConfigPath, AsOf: request.AsOf, MarketRegimePath: request.MarketRegimePath}); err != nil {
		return runtimeintegration.EvaluationResult{}, err
	}
	stop, side := 500.0, "long"
	if request.Identity.ID == "daily-b" {
		stop, side = 380, "short"
	}
	return runtimeintegration.EvaluationResult{Identity: request.Identity, Product: "TMF", Session: "day", AsOf: request.AsOf, PortfolioEligible: true, Authority: runtimeintegration.PaperReadOnlyAuthority(), Signal: runtimeintegration.EvaluatedSignal{ID: "sig-daily", ArtifactSHA256: agentTestSHA, Raw: side, Effective: side, ProtectiveStopDistancePoints: stop, OpeningGapGuard: &traderuntime.OpeningGapGuard{ExecutionDate: request.AsOf, Contract: "202609", PriorClose: 45000, MaximumDirectionalGapReturn: 0.1}}}, nil
}

func dailyRuntimeFixture(t *testing.T, candidateOnlyRoots ...string) (string, string, string, []agentpaper.DailyStrategy) {
	t.Helper()
	root := t.TempDir()
	write := func(relative string, raw []byte) agentpaper.EvidenceReference {
		path := filepath.Join(root, filepath.FromSlash(relative))
		if err := os.MkdirAll(filepath.Dir(path), 0o750); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, raw, 0o640); err != nil {
			t.Fatal(err)
		}
		digest := sha256.Sum256(raw)
		return agentpaper.EvidenceReference{Path: relative, SHA256: hex.EncodeToString(digest[:])}
	}
	decision := write("workspace/decisions/2026-09-10-independent-component-releases.md", []byte("isolated daily selection authority"))
	toolProbe := []byte("import json\nprint(json.dumps({'schema_version':'1','tool':'strategy','command':'evaluate','run_id':'isolated-path-probe','timestamp':'2026-09-11T00:20:00Z','status':'ok','data':{},'evidence':[],'warnings':[],'error':None}))\n")
	write("tools/strategy/bin/strategy.py", toolProbe)
	write("tools/market/bin/market.py", toolProbe)
	planRaw, err := os.ReadFile(filepath.Join("..", "..", filepath.FromSlash(paperday.DailyPlanPath)))
	if err != nil {
		t.Fatal(err)
	}
	plan := write(paperday.DailyPlanPath, planRaw)
	roster := agentpaper.DailyRoster{SchemaVersion: 1}
	for index, id := range []string{"daily-a", "daily-b"} {
		stage := "experimental_paper"
		if index == 1 {
			stage = "provisional_paper"
		}
		definition := write("strategies/library/"+id+"/1.0.0.yaml", []byte("strategy_id: "+id+"\nversion: 1.0.0\n"))
		state := write("strategies/state/"+id+"/1.0.0.json", []byte(fmt.Sprintf(`{"strategy_id":%q,"version":"1.0.0","stage":%q}`, id, stage)))
		config := write("workspace/research/cycles/fixture/"+id+".yaml", []byte("protective_stop_points: 380\n"))
		profile := agentpaper.DailyStrategy{Strategy: agentpaper.StrategyBinding{ID: id, Version: "1.0.0", Stage: stage, DefinitionSHA256: definition.SHA256, StateSHA256: state.SHA256}, SignalConfig: config, MarketRoots: []string{agentpaper.ActiveDailyRegimeMarketRoot}, MaximumPlannedLossTWD: 4000 - float64(index)*40, RoundTripCostsTWD: 80 + float64(index)*80, PaperObservation: agentpaper.PaperObservation{ReleaseID: "proof-" + id, CycleID: "agent-paper-20260909", TradingDate: "2026-09-09"}}
		if index == 1 {
			profile.MarketRoots = append(profile.MarketRoots, candidateOnlyRoots...)
		}
		stateValue := map[string]any{"strategy_id": id, "version": "1.0.0", "stage": stage}
		if stage == "provisional_paper" {
			contractRaw, _ := json.Marshal(map[string]any{"paper_signal_contract_schema_version": 1, "strategy_id": id, "version": "1.0.0", "status": "frozen", "product": "TMF", "session": "day", "market_evidence_roots": profile.MarketRoots, "risk": map[string]any{"maximum_contracts": 1, "maximum_planned_loss_twd": 3960, "stress_cost_buffer_twd": 160, "protective_stop_points": 380, "absolute_paper_cap_twd": 4000, "simulation": true, "live_effect": "none"}})
			contractRef := write("workspace/research/cycles/fixture/"+id+"-execution.json", contractRaw)
			admissionRaw, _ := json.Marshal(map[string]any{"provisional_paper_admission_schema_version": 1, "risk_approved": false, "broker_authorized": false, "live_effect": "none", "assessment": map[string]any{"strategy_id": id, "version": "1.0.0", "qualification_decision": "eligible_for_provisional_paper_observation", "qualification_authority": false, "frozen_planned_loss_twd": 3960, "data_contract_reference": contractRef, "paper_signal_config_reference": profile.SignalConfig}})
			stateValue["provisional_paper_admission"] = write("workspace/validation/provisional-paper/"+id+"-1.0.0.json", admissionRaw)
		} else {
			contractRaw, _ := json.Marshal(map[string]any{"paper_execution_contract_schema_version": 1, "strategy_id": id, "version": "1.0.0", "status": "frozen", "product": "TMF", "session": "day", "signal_config_reference": profile.SignalConfig, "market_evidence_roots": profile.MarketRoots, "risk": map[string]any{"maximum_contracts": 1, "maximum_planned_loss_twd": profile.MaximumPlannedLossTWD, "round_trip_costs_twd": profile.RoundTripCostsTWD, "simulation": true, "live_effect": "none"}})
			stateValue["paper_execution_reference"] = write("workspace/research/cycles/fixture/"+id+"-execution.json", contractRaw)
		}
		stateRaw, _ := json.Marshal(stateValue)
		stateRef := write("strategies/state/"+id+"/1.0.0.json", stateRaw)
		profile.Strategy.StateSHA256 = stateRef.SHA256
		roster.Strategies = append(roster.Strategies, profile)

	}
	write(agentpaper.ActiveDailyRegimeMarketRoot+"/fixture.json", []byte("{}\n"))
	raw, _ := json.Marshal(roster)
	rosterRef := write("workspace/automation/runtime-control/rosters/fixture.json", raw)
	image := "sha256:" + agentTestSHA
	value := agentpaper.DailyRuntimeContext{SchemaVersion: 1, ContextID: "paper-daily-selection", TaskID: "daily-selection", Mode: "paper", Status: "active", Product: "TMF", ExecutionSession: "day", MaximumTotalContracts: 1, MaximumPlannedLossTWD: 4000, NotBefore: time.Date(2026, 9, 1, 0, 0, 0, 0, paperday.Taipei()), ExpiresAt: time.Date(2026, 10, 1, 0, 0, 0, 0, paperday.Taipei()), OperationalReleaseID: "one-platform-release", ExactImageDigest: image, DecisionSHA256: decision.SHA256, RosterReference: rosterRef, PlanReference: plan, Simulation: true, LiveEffect: "none"}
	raw, _ = json.Marshal(value)
	contextRef := write("runtime/context.json", raw)
	return root, filepath.Join(root, filepath.FromSlash(contextRef.Path)), image, roster.Strategies
}

func TestDailySelectionRunsACashBThroughOneExecutionPath(t *testing.T) {
	root, path, image, profiles := dailyRuntimeFixture(t)
	before, _ := os.ReadFile(path)
	evaluator := &dailySignalFixture{root: root}
	for index, day := range []string{"2026-09-10", "2026-09-11", "2026-09-14"} {
		date, _ := time.ParseInLocation(time.DateOnly, day, paperday.Taipei())
		clock := &nativeClock{at: date.Add(8*time.Hour + 20*time.Minute)}
		execution, sha, err := agentpaper.LoadExecutionContext(path, root, image, clock.Now())
		if err != nil {
			t.Fatal(err)
		}
		market, err := agentpaper.FingerprintMarketRoot(root, profiles[0].MarketRoots[0])
		if err != nil {
			t.Fatal(err)
		}
		selected := profiles[0]
		if index == 2 {
			selected = profiles[1]
		}
		input := agentpaper.InputSnapshot{SchemaVersion: 3, TradingDate: day, Phase: agentpaper.PhasePremarket, IssuedAt: clock.Now().Add(-time.Minute), ExpiresAt: clock.Now().Add(15 * time.Minute), OperationalReleaseID: execution.ReleaseID(), ExactImageDigest: image, TaskContextSHA256: sha, MarketRoots: []agentpaper.MarketEvidenceRoot{market}, MarketBundleSHA256: agentTestSHA, Position: agentpaper.PaperPosition{Verified: true, AsOf: clock.Now().Add(-time.Minute), IdentifiersRedacted: true}, NewRiskPermitted: true, Simulation: true, LiveEffect: "none", Selection: agentpaper.DailySelectionSource{Mode: "ai"}}
		for _, profile := range profiles {
			input.Candidates = append(input.Candidates, agentpaper.DailyCandidate{DailyStrategy: profile, Eligible: true})
		}
		proposal := agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: day, Phase: agentpaper.PhasePremarket, Action: "select", StrategyID: selected.Strategy.ID, StrategyVersion: selected.Strategy.Version, Rationale: "isolated daily selection", InputSHA256: agentTestSHA, Regime: &papercontract.MarketRegime{SchemaVersion: 1, RegimeID: agentpaper.ActiveDailyRegimeID, AsOf: day, Product: "TMF", Session: "day", Direction: "Sideway", Volatility: "Normal", Confidence: agentpaper.ActiveDailyRegimeConfidence, FinalDecider: "Market Agent", Evidence: []papercontract.Evidence{{Type: "market_root", Path: market.Path, SHA256: market.SHA256}}}}
		if index == 1 {
			input.Selection = agentpaper.DailySelectionSource{Mode: "manual", StrategyID: "cash"}
			input.NewRiskPermitted, input.CashOnlyReason = false, "manual_cash"
			proposal.Action = "cash"
			proposal.StrategyID = ""
			proposal.StrategyVersion = ""
			proposal.Regime = nil
		}
		selector := paperday.DailySelection{Root: root, Evaluate: evaluator, Now: clock.Now}
		decision, err := selector.Build(context.Background(), execution, sha, input, agentTestSHA, proposal)
		if err != nil {
			t.Fatalf("day %s: %v", day, err)
		}
		// The daily Decision names each trading strategy as its own leg; the
		// Owner's cash day carries none.
		wantLegs := 1
		if index == 1 {
			wantLegs = 0
		}
		if decision.SchemaVersion != 3 || len(decision.Legs) != wantLegs || decision.Strategy != (agentpaper.StrategyBinding{}) {
			t.Fatalf("day %s: legs=%d decision %+v", day, len(decision.Legs), decision)
		}
		if wantLegs == 1 && (decision.Legs[0].Strategy != selected.Strategy || decision.Action != agentpaper.ActionEnter) {
			t.Fatalf("day %s: leg %+v", day, decision.Legs[0])
		}
		if index == 2 && decision.Legs[0].Signal.ProtectiveStopDistancePoints != 380 {
			t.Fatal("B lost its frozen stop")
		}
		// The single-strategy session cannot carry a per-strategy Decision; it
		// fails closed rather than trading only one of the legs.
		if _, err = execution.ForDecision(decision); wantLegs == 1 && err == nil {
			t.Fatal("single-strategy execution accepted a per-strategy daily Decision")
		}
	}
	if evaluator.calls != 2 {
		t.Fatalf("cash unexpectedly evaluated a strategy: %d", evaluator.calls)
	}
	after, _ := os.ReadFile(path)
	if string(before) != string(after) {
		t.Fatal("daily choices rewrote the active deployment Context")
	}
}

func TestDailyRuntimeWorkerLetsEveryStrategyJudgeTheDayThroughOneProposal(t *testing.T) {
	root, path, image, profiles := dailyRuntimeFixture(t)
	now := time.Date(2026, 9, 10, 8, 20, 0, 0, paperday.Taipei())
	execution, contextSHA, err := agentpaper.LoadExecutionContext(path, root, image, now)
	if err != nil {
		t.Fatal(err)
	}
	market, err := agentpaper.FingerprintMarketRoot(root, profiles[0].MarketRoots[0])
	if err != nil {
		t.Fatal(err)
	}
	input := agentpaper.InputSnapshot{SchemaVersion: 3, TradingDate: "2026-09-10", Phase: agentpaper.PhasePremarket, IssuedAt: now.Add(-time.Minute), ExpiresAt: now.Add(15 * time.Minute), OperationalReleaseID: execution.ReleaseID(), ExactImageDigest: image, TaskContextSHA256: contextSHA, MarketRoots: []agentpaper.MarketEvidenceRoot{market}, MarketBundleSHA256: agentTestSHA, Position: agentpaper.PaperPosition{Verified: true, AsOf: now.Add(-time.Minute), IdentifiersRedacted: true}, NewRiskPermitted: true, Simulation: true, LiveEffect: "none", Selection: agentpaper.DailySelectionSource{Mode: "ai"}}
	for _, profile := range profiles {
		input.Candidates = append(input.Candidates, agentpaper.DailyCandidate{DailyStrategy: profile, Eligible: true})
	}
	inputPath := filepath.Join(root, "input.json")
	raw, _ := json.Marshal(input)
	_ = os.WriteFile(inputPath, raw, 0o640)
	inputSHA, _ := fileSHA(inputPath)
	regime := paperday.RegimeShadowObservation{SchemaVersion: 1, Status: "observed", TradingDate: input.TradingDate, SourceProduct: "TX", SpecID: agentpaper.ActiveDailyRegimeID, SpecVersion: paperday.RegimeSpecVersion, SpecSHA256: regimeSpecSHA(t), Direction: "Sideway", Volatility: "Normal", EvidenceSHA256: agentTestSHA, SelectorEffect: "none", PaperEffect: "none", LiveEffect: "none"}
	evaluator := &dailySignalFixture{root: root}
	output := filepath.Join(root, "output", "proposal.json")
	worker := paperday.WorkerConfig{RepositoryRoot: root, TaskContextPath: path, RunningImageDigest: image, InputPath: inputPath, OutputPath: output, Phase: input.Phase, Mode: paperday.ProposalModeRuntime, Now: func() time.Time { return now }, Evaluate: evaluator, ObserveRegime: func(context.Context, string, string) paperday.RegimeShadowObservation { return regime }}
	result, err := paperday.RunDecisionWorker(context.Background(), worker)
	if err != nil {
		t.Fatal(err)
	}
	// daily-a is long and daily-b is short: each trades its own lot while the
	// account nets to zero, so both intents carry exposure on the record.
	proposal, _, err := agentpaper.LoadDailyProposal(output)
	if err != nil || proposal.Action != "select" || proposal.StrategyID != "daily-a" || proposal.NetTarget != 0 || len(proposal.Intents) != 2 || proposal.Intents[0].Side != "long" || proposal.Intents[1].Side != "short" || evaluator.calls != 2 || result.IntentCount != 2 {
		t.Fatalf("offsetting intents: %+v err=%v result=%+v", proposal, err, result)
	}
	if _, err = agentpaper.LoadDecision(output); err == nil {
		t.Fatal("Runtime proposal was mistaken for executable trading instructions")
	}
	// A cash day the Owner requested keeps every strategy flat without
	// evaluating any of them.
	input.Selection = agentpaper.DailySelectionSource{Mode: "manual", StrategyID: "cash"}
	input.NewRiskPermitted, input.CashOnlyReason = false, "manual_cash"
	raw, _ = json.Marshal(input)
	_ = os.WriteFile(inputPath, raw, 0o640)
	inputSHA, _ = fileSHA(inputPath)
	evaluator.calls = 0
	if _, err = paperday.RunDecisionWorker(context.Background(), worker); err != nil {
		t.Fatal(err)
	}
	proposal, _, err = agentpaper.LoadDailyProposal(output)
	if err != nil || proposal.Action != "cash" || len(proposal.Intents) != 0 || proposal.Regime != nil || evaluator.calls != 0 {
		t.Fatalf("cash day: %+v err=%v calls=%d", proposal, err, evaluator.calls)
	}
	input.Selection = agentpaper.DailySelectionSource{Mode: "ai"}
	input.NewRiskPermitted, input.CashOnlyReason = true, ""
	raw, _ = json.Marshal(input)
	_ = os.WriteFile(inputPath, raw, 0o640)
	inputSHA, _ = fileSHA(inputPath)
	builder := paperday.DailySelection{Root: root, Evaluate: evaluator, Now: worker.Now}
	// An unobservable regime is explicit cash, never an evaluation.
	evaluator.calls = 0
	worker.ObserveRegime = func(context.Context, string, string) paperday.RegimeShadowObservation {
		return paperday.RegimeShadowObservation{Status: "not_observed", Reason: "shadow_summary_unavailable"}
	}
	if _, err = paperday.RunDecisionWorker(context.Background(), worker); err != nil {
		t.Fatal(err)
	}
	proposal, _, err = agentpaper.LoadDailyProposal(output)
	if err != nil || proposal.Action != "cash" || proposal.FallbackReason != "regime_unavailable" || evaluator.calls != 0 {
		t.Fatalf("regime unavailable: %+v err=%v calls=%d", proposal, err, evaluator.calls)
	}
	// The deterministic fallback shares the exact same input and proposal shape.
	worker.Mode = paperday.ProposalModeFallback
	if _, err = paperday.RunDecisionWorker(context.Background(), worker); err != nil {
		t.Fatal(err)
	}
	proposal, _, err = agentpaper.LoadDailyProposal(output)
	if err != nil || proposal.Action != "cash" || proposal.FallbackReason != "chooser_unavailable" {
		t.Fatal("fallback did not produce bounded cash")
	}
	worker.FallbackReason = "selection_rejected"
	if _, err = paperday.RunDecisionWorker(context.Background(), worker); err != nil {
		t.Fatal(err)
	}
	proposal, _, err = agentpaper.LoadDailyProposal(output)
	if err != nil || proposal.FallbackReason != "selection_rejected" {
		t.Fatal("receiver failure was mislabeled")
	}
	fallbackDecision, err := builder.Build(context.Background(), execution, contextSHA, input, inputSHA, proposal)
	if err != nil || fallbackDecision.Origin != "fallback" {
		t.Fatalf("fallback provenance lost: %v", err)
	}
	worker.FallbackReason = ""
	// One strategy that cannot be evaluated stays flat on its own; the other
	// strategy keeps its own intent and lot.
	worker.Mode = paperday.ProposalModeRuntime
	worker.ObserveRegime = func(context.Context, string, string) paperday.RegimeShadowObservation { return regime }
	input.Selection = agentpaper.DailySelectionSource{Mode: "ai"}
	raw, _ = json.Marshal(input)
	_ = os.WriteFile(inputPath, raw, 0o640)
	evaluator.fail = "daily-b"
	if _, err = paperday.RunDecisionWorker(context.Background(), worker); err != nil {
		t.Fatal(err)
	}
	proposal, _, err = agentpaper.LoadDailyProposal(output)
	if err != nil || proposal.Action != "select" || proposal.StrategyID != "daily-a" || len(proposal.Intents) != 2 || proposal.Intents[1].Side != "flat" || proposal.Intents[1].Reason != "evaluation_unavailable" {
		t.Fatalf("evaluation failure did not stay per strategy: %+v err=%v", proposal, err)
	}
	evaluator.fail = ""
	// Owner cash enters through the persisted source shape: runtime mode must
	// not evaluate anything.
	input.Selection = agentpaper.DailySelectionSource{Mode: "manual", StrategyID: "cash"}
	input.CashOnlyReason, input.NewRiskPermitted = "manual_cash", false
	raw, _ = json.Marshal(input)
	_ = os.WriteFile(inputPath, raw, 0o640)
	worker.Mode = paperday.ProposalModeRuntime
	evaluator.calls = 0
	if _, err = paperday.RunDecisionWorker(context.Background(), worker); err != nil {
		t.Fatalf("manual cash source: %v", err)
	}
	proposal, _, err = agentpaper.LoadDailyProposal(output)
	if err != nil || proposal.Action != "cash" || evaluator.calls != 0 {
		t.Fatal("manual cash failed to use the common proposal")
	}
	// The daily roster has no AI chooser: the retired Codex mode is refused.
	worker.Mode = paperday.ProposalMode("codex")
	if _, err = paperday.RunDecisionWorker(context.Background(), worker); err == nil {
		t.Fatal("Codex mode was accepted for the daily roster")
	}
}

func regimeSpecSHA(t *testing.T) string {
	t.Helper()
	raw, err := os.ReadFile(filepath.Join("..", "..", "rules", "market-regime", "tmf-daily-"+paperday.RegimeSpecVersion+".yaml"))
	if err != nil {
		t.Fatal(err)
	}
	digest := sha256.Sum256(raw)
	return hex.EncodeToString(digest[:])
}

func TestDailySafetyResolvesBrokerOwnerWithoutDecisionOrSQLite(t *testing.T) {
	root, path, image, profiles := dailyRuntimeFixture(t)
	now := time.Date(2026, 9, 14, 13, 44, 0, 0, paperday.Taipei())
	execution, _, err := agentpaper.LoadExecutionContext(path, root, image, now)
	if err != nil {
		t.Fatal(err)
	}
	selected, err := execution.ForDecision(agentpaper.Decision{Action: agentpaper.ActionEnter, Strategy: profiles[1].Strategy})
	if err != nil {
		t.Fatal(err)
	}
	clock := &nativeClock{at: now}
	entryID := "agent-paper-20260914-entry"
	broker := &dailyOwnedSafetyBroker{nativeBroker: &nativeBroker{clock: clock, date: "2026-09-14", position: -1, statuses: map[string]OrderStatus{entryID: verifiedStatus(entryID)}}, owner: selected.TaskID()}
	journal := &nativeJournal{}
	result := AgentEODSafetyResult{TradingDate: "2026-09-14", Simulation: true, LiveEffect: "none"}
	config := AgentSessionConfig{RepositoryRoot: root, WorkspaceRoot: filepath.Join(root, "workspace"), TaskContextPath: path, RunningImageDigest: image, DBPath: filepath.Join(root, "missing", "unavailable.sqlite3"), PremarketDecision: filepath.Join(root, "missing-decision.json"), Now: clock.Now, newSafetyBroker: func(ShioajiBrokerConfig) (agentSafetyBroker, error) { return broker, nil }}
	if err = performBoundAgentEODSafetyActions(context.Background(), config, "agent-paper-20260914", now, &result, journal); err != nil || !result.Flattened || !result.Reconciled || broker.position != 0 {
		t.Fatalf("independent daily safety: %+v %v", result, err)
	}
	if len(broker.orders) != 1 || broker.orders[0].PositionEffect != Close {
		t.Fatal("safety created anything other than one risk-reducing close")
	}
	found := false
	for _, event := range journal.events {
		if event["stage"] == "agent_position_adopted_for_risk_reducing_close" {
			found = event["details"].(map[string]any)["strategy_id"] == "daily-b"
		}
	}
	if !found {
		t.Fatal("safety attributed the position to another strategy")
	}
}
