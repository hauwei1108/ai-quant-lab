package agentpaper

import (
	"encoding/json"
	"os"
	"path/filepath"
	"slices"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/papercontract"
)

func dailyFixture(t *testing.T) (string, string, string, DailyRuntimeContext, []DailyStrategy) {
	t.Helper()
	root := t.TempDir()
	write := func(path string, raw []byte) EvidenceReference {
		target := filepath.Join(root, filepath.FromSlash(path))
		if err := os.MkdirAll(filepath.Dir(target), 0o750); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(target, raw, 0o640); err != nil {
			t.Fatal(err)
		}
		return EvidenceReference{Path: path, SHA256: digest(raw)}
	}
	decisionRef := write("workspace/decisions/2026-09-10-independent-component-releases.md", []byte("approved daily roster fixture"))
	planRef := write("workspace/automation/definitions/paper-day-plan-4.0.0.yaml", []byte("frozen plan fixture"))
	profiles := []DailyStrategy{}
	for index, id := range []string{"strategy-a", "strategy-b"} {
		writeStrategy(t, root, id, "1.0.0", "experimental_paper")
		binding := validStrategyDecision(t, root, taipeiTime(t, "2026-08-14T08:15:00+08:00"), PhasePremarket, ActionEnter, id, "1.0.0").Strategy
		profile := DailyStrategy{Strategy: binding, SignalConfig: write("workspace/research/cycles/fixture/"+id+".yaml", []byte("stop: 100\n")), MarketRoots: []string{"workspace/data/market/finmind/TaiwanFuturesDaily/TMF"}, MaximumPlannedLossTWD: 4000 - float64(index)*40, RoundTripCostsTWD: 80 + float64(index)*80, PaperObservation: PaperObservation{ReleaseID: "observed-" + id, CycleID: "agent-paper-20260813", TradingDate: "2026-08-13"}}
		contractRaw, _ := json.Marshal(map[string]any{"paper_execution_contract_schema_version": 1, "strategy_id": id, "version": "1.0.0", "status": "frozen", "product": "TMF", "session": "day", "signal_config_reference": profile.SignalConfig, "market_evidence_roots": profile.MarketRoots, "risk": map[string]any{"maximum_contracts": 1, "maximum_planned_loss_twd": profile.MaximumPlannedLossTWD, "round_trip_costs_twd": profile.RoundTripCostsTWD, "simulation": true, "live_effect": "none"}})
		contractRef := write("workspace/research/cycles/fixture/"+id+"-execution.json", contractRaw)
		stateRaw, _ := json.Marshal(map[string]any{"strategy_id": id, "version": "1.0.0", "stage": "experimental_paper", "paper_execution_reference": contractRef})
		stateRef := write("strategies/state/"+id+"/1.0.0.json", stateRaw)
		profile.Strategy.StateSHA256 = stateRef.SHA256
		profiles = append(profiles, profile)

	}
	rosterBytes, _ := json.Marshal(DailyRoster{SchemaVersion: 1, Strategies: profiles})
	rosterRef := write("workspace/automation/runtime-control/rosters/fixture.json", rosterBytes)
	now := taipeiTime(t, "2026-08-14T08:15:00+08:00")
	image := "sha256:" + testSHA
	value := DailyRuntimeContext{SchemaVersion: 1, ContextID: "paper-daily-selection", TaskID: "daily-selection", Mode: "paper", Status: "active", Product: "TMF", ExecutionSession: "day", MaximumTotalContracts: 1, MaximumPlannedLossTWD: 4000, NotBefore: now.Add(-time.Hour), ExpiresAt: now.AddDate(0, 1, 0), OperationalReleaseID: "one-platform-release", ExactImageDigest: image, DecisionSHA256: decisionRef.SHA256, RosterReference: rosterRef, PlanReference: planRef, Simulation: true, LiveEffect: "none"}
	raw, _ := json.Marshal(value)
	path := filepath.Join(root, "context.json")
	if err := os.WriteFile(path, raw, 0o640); err != nil {
		t.Fatal(err)
	}
	return root, path, image, value, profiles
}

func TestDailyProposalRequiresActiveV2RegimeBinding(t *testing.T) {
	_, _, _, _, profiles := dailyFixture(t)
	input := InputSnapshot{SchemaVersion: 3, TradingDate: "2026-09-24", Phase: PhasePremarket, NewRiskPermitted: true, Selection: DailySelectionSource{Mode: "ai"}, MarketRoots: []MarketEvidenceRoot{{Path: ActiveDailyRegimeMarketRoot, SHA256: testSHA}}}
	input.Candidates = []DailyCandidate{{DailyStrategy: profiles[0], Eligible: true}}
	proposal := DailyProposal{SchemaVersion: 1, TradingDate: input.TradingDate, Phase: input.Phase, Action: "select", StrategyID: profiles[0].Strategy.ID, StrategyVersion: profiles[0].Strategy.Version, Rationale: "bounded v2 selection", InputSHA256: testSHA, Regime: &papercontract.MarketRegime{SchemaVersion: 1, RegimeID: ActiveDailyRegimeID, AsOf: input.TradingDate, Product: "TMF", Session: "day", Direction: "Bull", Volatility: "Normal", Confidence: ActiveDailyRegimeConfidence, FinalDecider: "Market Agent", Evidence: []papercontract.Evidence{{Type: "market_root", Path: ActiveDailyRegimeMarketRoot, SHA256: testSHA}}}}
	if err := proposal.Validate(input, testSHA); err != nil {
		t.Fatal(err)
	}
	cash := proposal
	cash.Action, cash.StrategyID, cash.StrategyVersion, cash.Regime = "cash", "", "", nil
	if err := cash.Validate(input, testSHA); err != nil {
		t.Fatalf("v2 fail-closed cash was rejected: %v", err)
	}
	// An all-flat day keeps the computed Regime for the Host's own entry
	// rules; it is bound exactly like a selection's.
	cash.Regime = proposal.Regime
	for _, candidate := range input.Candidates {
		cash.Intents = append(cash.Intents, StrategyIntent{Strategy: candidate.Strategy, Side: "flat", Reason: "signal_not_triggered"})
	}
	if err := cash.Validate(input, testSHA); err != nil {
		t.Fatalf("cash with the bound active regime was rejected: %v", err)
	}
	unbound := *proposal.Regime
	unbound.Evidence = []papercontract.Evidence{{Type: "market_root", Path: ActiveDailyRegimeMarketRoot, SHA256: "0000000000000000000000000000000000000000000000000000000000000000"}}
	cash.Regime = &unbound
	if cash.Validate(input, testSHA) == nil {
		t.Fatal("cash with an unbound regime was accepted")
	}
	cash.StrategyID, cash.Regime = proposal.StrategyID, proposal.Regime
	if cash.Validate(input, testSHA) == nil {
		t.Fatal("cash naming a strategy was accepted")
	}
	// Only the runtime's all-flat day carries a Regime: a fallback, an
	// Owner cash day, a no-new-risk day or a cash without one intent per
	// candidate may not, so the Host's entry rules stay out on those days.
	cash.StrategyID, cash.Regime = "", proposal.Regime
	for name, mutate := range map[string]func(*DailyProposal, *InputSnapshot){
		"fallback": func(p *DailyProposal, _ *InputSnapshot) { p.FallbackReason = "regime_unavailable" },
		"owner cash": func(_ *DailyProposal, in *InputSnapshot) {
			in.Selection = DailySelectionSource{Mode: "manual", StrategyID: "cash"}
		},
		"no new risk":      func(_ *DailyProposal, in *InputSnapshot) { in.NewRiskPermitted = false },
		"cash only reason": func(_ *DailyProposal, in *InputSnapshot) { in.CashOnlyReason = "no_proven_strategy" },
		"missing intents":  func(p *DailyProposal, _ *InputSnapshot) { p.Intents = nil },
	} {
		t.Run("cash regime "+name, func(t *testing.T) {
			candidate, snapshot := cash, input
			mutate(&candidate, &snapshot)
			if candidate.Validate(snapshot, testSHA) == nil {
				t.Fatal("cash with a regime outside the runtime all-flat shape was accepted")
			}
			candidate.Regime = nil
			if name != "fallback" && name != "missing intents" {
				if err := candidate.Validate(snapshot, testSHA); err != nil {
					t.Fatalf("the same cash without a regime must stay valid: %v", err)
				}
			}
		})
	}
	for name, mutate := range map[string]func(*DailyProposal){
		"v1 or arbitrary regime": func(value *DailyProposal) { value.Regime.RegimeID = "tmf-daily-two-dimensional" },
		"variable confidence":    func(value *DailyProposal) { value.Regime.Confidence = 0.79 },
		"non TX evidence": func(value *DailyProposal) {
			value.Regime.Evidence[0].Path = "workspace/data/market/finmind/TaiwanFuturesDaily/TMF"
		},
	} {
		t.Run(name, func(t *testing.T) {
			candidate := proposal
			regime := *proposal.Regime
			regime.Evidence = append([]papercontract.Evidence(nil), proposal.Regime.Evidence...)
			candidate.Regime = &regime
			mutate(&candidate)
			if candidate.Validate(input, testSHA) == nil {
				t.Fatal("invalid active v2 binding was accepted")
			}
		})
	}
}

func TestDailyContextAllowsDifferentDaysWithoutChangingReleaseOrContext(t *testing.T) {
	root, path, image, value, profiles := dailyFixture(t)
	original, _ := os.ReadFile(path)
	for index, profile := range profiles {
		now := taipeiTime(t, "2026-08-14T08:15:00+08:00").AddDate(0, 0, index)
		loaded, sha, err := LoadExecutionContext(path, root, image, now)
		if err != nil {
			t.Fatal(err)
		}
		decision := validStrategyDecision(t, root, now, PhasePremarket, ActionEnter, profile.Strategy.ID, profile.Strategy.Version)
		decision.TradingDate, decision.CycleID = now.Format(time.DateOnly), "agent-paper-"+now.Format("20060102")
		decision.Signal.OpeningGapGuard.ExecutionDate = decision.TradingDate
		decision.Binding = InputBinding{OperationalReleaseID: value.OperationalReleaseID, TaskContextSHA256: sha, InputSnapshotSHA256: testSHA}
		leg := DecisionLeg{Strategy: decision.Strategy, Side: decision.Side, Signal: decision.Signal}
		decision.SchemaVersion, decision.Strategy, decision.Side, decision.Signal, decision.Legs = 3, StrategyBinding{}, "", SignalBinding{}, []DecisionLeg{leg}
		if err = loaded.ValidateDecision(root, sha, decision, now); err != nil {
			t.Fatal(err)
		}
		selected, err := loaded.ForLeg(leg)
		if err != nil || selected.RoundTripCostsTWD() != profile.RoundTripCostsTWD || selected.MaximumPlannedLossTWD() != profile.MaximumPlannedLossTWD || loaded.ReleaseID() != value.OperationalReleaseID {
			t.Fatalf("selected profile lost its frozen risk/cost: %v", err)
		}
		decision.Limits.MaximumPlannedLossTWD++
		if loaded.ValidateDecision(root, sha, decision, now) == nil {
			t.Fatal("chooser changed frozen loss")
		}
		decision.Limits.MaximumPlannedLossTWD--
		decision.Legs = append(decision.Legs, leg)
		if loaded.ValidateDecision(root, sha, decision, now) == nil {
			t.Fatal("one strategy traded two lots")
		}
	}
	after, _ := os.ReadFile(path)
	if string(after) != string(original) {
		t.Fatal("daily choice rewrote the deployment Context")
	}
}

// Every roster strategy judges the day on its own rules; the Owner can only
// make a day cash, and a cash day accepts no strategy decision.
func TestDailySelectionSourceIsAllStrategiesOrCash(t *testing.T) {
	_, _, _, _, profiles := dailyFixture(t)
	for _, source := range []DailySelectionSource{{Mode: "ai"}, {Mode: "manual", StrategyID: "cash"}} {
		if source.Validate() != nil {
			t.Fatal("valid selection source rejected", source)
		}
	}
	for _, source := range []DailySelectionSource{{Mode: "manual", StrategyID: profiles[0].Strategy.ID, StrategyVersion: profiles[0].Strategy.Version}, {Mode: "ai", StrategyID: profiles[0].Strategy.ID}, {Mode: "manual", StrategyID: "cash", StrategyVersion: "1.0.0"}, {}} {
		if source.Validate() == nil {
			t.Fatal("retired single-strategy or malformed source accepted", source)
		}
	}
	input := InputSnapshot{SchemaVersion: 3, TradingDate: "2026-08-14", Phase: PhasePremarket, IssuedAt: taipeiTime(t, "2026-08-14T08:15:00+08:00"), ExpiresAt: taipeiTime(t, "2026-08-14T08:35:00+08:00"), OperationalReleaseID: "release", TaskContextSHA256: testSHA, NewRiskPermitted: true, Selection: DailySelectionSource{Mode: "ai"}}
	for _, profile := range profiles {
		input.Candidates = append(input.Candidates, DailyCandidate{DailyStrategy: profile, Eligible: true})
	}
	decision := Decision{TradingDate: input.TradingDate, Phase: PhasePremarket, IssuedAt: input.IssuedAt, Action: ActionEnter, Strategy: profiles[1].Strategy, Binding: InputBinding{OperationalReleaseID: "release", TaskContextSHA256: testSHA, InputSnapshotSHA256: testSHA}}
	if ValidateDecisionInput(input, testSHA, decision) != nil {
		t.Fatal("roster B was rejected")
	}
	input.Selection = DailySelectionSource{Mode: "manual", StrategyID: "cash"}
	if ValidateDecisionInput(input, testSHA, decision) == nil {
		t.Fatal("a strategy decision on a cash day was accepted")
	}
	input.Selection = DailySelectionSource{Mode: "ai"}
	input.Candidates[1].Eligible = false
	if ValidateDecisionInput(input, testSHA, decision) == nil {
		t.Fatal("unproven B was accepted")
	}
}

func TestDailyContextRejectsConfigurationDriftAndUnknownFields(t *testing.T) {
	root, path, image, value, _ := dailyFixture(t)
	now := taipeiTime(t, "2026-08-14T08:15:00+08:00")
	if err := os.WriteFile(filepath.Join(root, filepath.FromSlash(value.RosterReference.Path)), []byte("changed"), 0o640); err != nil {
		t.Fatal(err)
	}
	if _, _, err := LoadExecutionContext(path, root, image, now); err == nil {
		t.Fatal("roster drift was accepted")
	}
	raw, _ := os.ReadFile(path)
	var document map[string]any
	_ = json.Unmarshal(raw, &document)
	document["trial_date"] = "2026-08-14"
	raw, _ = json.Marshal(document)
	_ = os.WriteFile(path, raw, 0o640)
	if _, _, err := LoadExecutionContext(path, root, image, now); err == nil {
		t.Fatal("daily authority mixed with a trial date")
	}
}

func TestDailyRosterCannotRepriceTheFrozenExecutionContract(t *testing.T) {
	root, path, image, value, profiles := dailyFixture(t)
	for _, change := range []func(*DailyStrategy){func(p *DailyStrategy) { p.RoundTripCostsTWD = 80 }, func(p *DailyStrategy) { p.MaximumPlannedLossTWD = 4000 }} {
		candidate := append([]DailyStrategy(nil), profiles...)
		change(&candidate[1])
		raw, _ := json.Marshal(DailyRoster{SchemaVersion: 1, Strategies: candidate})
		_ = os.WriteFile(filepath.Join(root, filepath.FromSlash(value.RosterReference.Path)), raw, 0o640)
		value.RosterReference.SHA256 = digest(raw)
		contextRaw, _ := json.Marshal(value)
		_ = os.WriteFile(path, contextRaw, 0o640)
		if _, _, err := LoadExecutionContext(path, root, image, taipeiTime(t, "2026-08-14T08:20:00+08:00")); err == nil {
			t.Fatal("roster repriced the frozen strategy even after rebinding the roster hash")
		}
	}
}

func TestDailyRosterMultiDayRootsJoinTheDailyInputOnlyFromTheSupportedScope(t *testing.T) {
	root, path, image, value, profiles := dailyFixture(t)
	now := taipeiTime(t, "2026-08-14T08:20:00+08:00")
	bind := func(roots []string) (ExecutionContext, error) {
		t.Helper()
		raw, _ := json.Marshal(DailyRoster{SchemaVersion: 1, Strategies: profiles, MultiDayMarketRoots: roots})
		_ = os.WriteFile(filepath.Join(root, filepath.FromSlash(value.RosterReference.Path)), raw, 0o640)
		value.RosterReference.SHA256 = digest(raw)
		contextRaw, _ := json.Marshal(value)
		_ = os.WriteFile(path, contextRaw, 0o640)
		execution, _, err := LoadExecutionContext(path, root, image, now)
		return execution, err
	}
	basis := []string{"workspace/data/market/finmind/FuturesKbars1mFromTick/TX", "workspace/data/market/finmind/TaiwanStockPrice/TAIEX-PRICE-INDEX"}
	execution, err := bind(basis)
	if err != nil {
		t.Fatal(err)
	}
	want := []string{basis[0], "workspace/data/market/finmind/TaiwanFuturesDaily/TMF", basis[1]}
	if got := execution.MarketEvidenceRoots(); !slices.Equal(got, want) {
		t.Fatalf("daily roots %v want %v", got, want)
	}
	if selected, err := execution.ForDecision(Decision{Action: ActionEnter, Strategy: profiles[0].Strategy}); err != nil || !slices.Equal(selected.MarketEvidenceRoots(), want) {
		t.Fatalf("selected roots %v err=%v", selected.MarketEvidenceRoots(), err)
	}
	for name, roots := range map[string][]string{
		"unsupported": {"workspace/data/market/finmind/TaiwanStockPrice/OTHER"},
		"duplicate":   {basis[0], basis[0]},
	} {
		if _, err := bind(roots); err == nil {
			t.Fatal("roster accepted multi-day roots:", name)
		}
	}
}
