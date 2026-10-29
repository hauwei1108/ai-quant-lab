package agentpaperexecution

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/hosttool"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/papercontract"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

const governmentDataRoot = "workspace/data/market/finmind/TaiwanStockGovernmentBankBuySellSupport/TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT"

type candidateInputTool struct {
	*inputObservationTool
	workspace string
}

func (f *candidateInputTool) Run(ctx context.Context, tool string, args ...string) (hosttool.Result, error) {
	if tool != "market" || len(args) == 0 || args[0] != "quote" {
		return f.inputObservationTool.Run(ctx, tool, args...)
	}
	var output string
	for i, arg := range args {
		if arg == "--output" && i+1 < len(args) {
			output = args[i+1]
		}
	}
	if output == "" {
		f.t.Fatal("quote output missing")
	}
	relative, _ := filepath.Rel(f.workspace, output)
	payload := map[string]any{"schema_version": "1", "tool": "market", "command": "quote", "status": "ok", "data": map[string]any{
		"artifact": filepath.ToSlash(filepath.Join("/srv/aiql/paper/workspace", relative)), "read_only": true, "account_queries": false, "order_effect": "none",
		"observation": map[string]any{"contract": "TMFR1", "delivery_month": "202609", "observed_at": f.now.Format(time.RFC3339), "open": 45000, "high": 45100, "low": 44900, "last": 45010, "fresh": true}}}
	raw, _ := json.Marshal(payload)
	if err := os.MkdirAll(filepath.Dir(output), 0700); err != nil {
		f.t.Fatal(err)
	}
	if err := os.WriteFile(output, raw, 0600); err != nil {
		f.t.Fatal(err)
	}
	return hosttool.Result{Stdout: raw}, nil
}

func candidateCaptureFixture(t *testing.T) (AgentInputConfig, inputSnapshotBrokerFactory, []agentpaper.DailyStrategy, *time.Time) {
	t.Helper()
	root, contextPath, image, profiles := dailyRuntimeFixture(t, governmentDataRoot)
	source, _ := filepath.Abs(filepath.Join("..", ".."))
	copyInputSnapshotFixture(t, source, root, "rules/calendars/taifex-2026.json")
	copyInputSnapshotFixture(t, source, root, paperday.SelectorDefaultPath)
	stale := filepath.Join(root, filepath.FromSlash(governmentDataRoot), "old.json")
	_ = os.MkdirAll(filepath.Dir(stale), 0700)
	_ = os.WriteFile(stale, []byte("{}\n"), 0600)
	now := time.Date(2026, 9, 10, 8, 20, 0, 0, paperday.Taipei())
	dbPath := filepath.Join(root, "runtime.sqlite3")
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	for _, id := range []string{"one-platform-release", "proof-daily-a", "proof-daily-b"} {
		_, err = db.Exec(`INSERT INTO releases(release_id,version,state,manifest_path,manifest_sha256,fingerprint,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)`, id, "1.0.0", "canary", "workspace/releases/fixture.yaml", agentTestSHA, agentTestSHA, now.Format(time.RFC3339Nano), now.Format(time.RFC3339Nano))
		if err != nil {
			t.Fatal(err)
		}
	}
	for _, p := range profiles {
		proof := p.PaperObservation
		for _, state := range []opsruntime.AgentPaperStateInput{
			{ReleaseID: proof.ReleaseID, CycleID: proof.CycleID, State: "premarket_decision_accepted", Details: map[string]any{"action": "enter", "strategy_id": p.Strategy.ID, "strategy_version": p.Strategy.Version}, At: now.AddDate(0, 0, -1)},
			{ReleaseID: proof.ReleaseID, CycleID: proof.CycleID, State: "agent_entry_reconciled", Details: map[string]any{"state": "filled", "external_verified": true}, At: now.AddDate(0, 0, -1)},
			{ReleaseID: proof.ReleaseID, CycleID: proof.CycleID, State: "agent_exit_reconciled", Details: map[string]any{"state": "filled", "external_verified": true}, At: now.AddDate(0, 0, -1)},
		} {
			if err := store.RecordAgentPaperState(context.Background(), state); err != nil {
				t.Fatal(err)
			}
		}
		if err := store.RecordAgentPaperDayResult(context.Background(), opsruntime.AgentPaperDayResultInput{ReleaseID: proof.ReleaseID, CycleID: proof.CycleID, At: now.AddDate(0, 0, -1), Result: agentpaper.DayResult{TradingDate: proof.TradingDate, FillCount: 2, EndOfDayFlat: true, Reconciled: true}}); err != nil {
			t.Fatal(err)
		}
	}
	config := AgentInputConfig{RepositoryRoot: root, WorkspaceRoot: filepath.Join(root, "workspace"), TaskContextPath: contextPath, RunningImageDigest: image, Phase: agentpaper.PhasePremarket, MarketBundleSHA256: agentTestSHA, DBPath: dbPath, Output: filepath.Join(root, "premarket.input.json"), FailedMarketRoots: []string{governmentDataRoot}, Now: func() time.Time { return now }}
	factory := func(c ShioajiBrokerConfig) (*ShioajiBroker, error) {
		c.HostTool = &candidateInputTool{inputObservationTool: &inputObservationTool{t: t, now: c.Now()}, workspace: c.WorkspaceRoot}
		return NewShioajiBroker(c)
	}
	return config, factory, profiles, &now
}

func TestCandidateDataIsolationCaptureReceiverAndIntraday(t *testing.T) {
	config, factory, profiles, clock := candidateCaptureFixture(t)
	ctx := context.Background()
	input, inputSHA, err := captureAgentPaperInput(ctx, config, factory)
	if err != nil {
		t.Fatal(err)
	}
	if !input.NewRiskPermitted || input.CashOnlyReason != "" || !input.Candidates[0].Eligible || input.Candidates[1].Eligible || !slices.Equal(input.FailedMarketRoots, []string{governmentDataRoot}) || len(input.MarketRoots) != 1 {
		t.Fatalf("candidate failure leaked: %+v", input)
	}
	execution, contextSHA, err := agentpaper.LoadExecutionContext(config.TaskContextPath, config.RepositoryRoot, config.RunningImageDigest, *clock)
	if err != nil {
		t.Fatal(err)
	}
	proposal := agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: input.TradingDate, Phase: input.Phase, Action: "select", StrategyID: profiles[0].Strategy.ID, StrategyVersion: profiles[0].Strategy.Version, Rationale: "use the data-complete candidate", InputSHA256: inputSHA,
		Regime: &papercontract.MarketRegime{SchemaVersion: 1, RegimeID: agentpaper.ActiveDailyRegimeID, AsOf: input.TradingDate, Product: "TMF", Session: "day", Direction: "Sideway", Volatility: "Normal", Confidence: agentpaper.ActiveDailyRegimeConfidence, FinalDecider: "Market Agent", Evidence: []papercontract.Evidence{{Type: "market_root", Path: input.MarketRoots[0].Path, SHA256: input.MarketRoots[0].SHA256}}}}
	evaluator := &dailySignalFixture{root: config.RepositoryRoot}
	receiver := paperday.DailySelection{Root: config.RepositoryRoot, Evaluate: evaluator, Now: config.Now}
	decision, err := receiver.Build(ctx, execution, contextSHA, input, inputSHA, proposal, nil)
	if err != nil || decision.Action != agentpaper.ActionEnter || evaluator.calls != 1 {
		t.Fatalf("good candidate rejected: %+v %v", decision, err)
	}
	bad := proposal
	bad.StrategyID, bad.StrategyVersion = profiles[1].Strategy.ID, profiles[1].Strategy.Version
	if _, err = receiver.Build(ctx, execution, contextSHA, input, inputSHA, bad, nil); err == nil || evaluator.calls != 1 {
		t.Fatal("unavailable candidate reached the signal evaluator")
	}
	forged := input
	forged.Candidates = append([]agentpaper.DailyCandidate(nil), input.Candidates...)
	forged.Candidates[1].Eligible, forged.Candidates[1].Reason = true, ""
	if _, err = receiver.Build(ctx, execution, contextSHA, forged, inputSHA, bad, nil); err == nil || evaluator.calls != 1 {
		t.Fatal("forged eligibility bypassed root validation")
	}
	decisionRaw, _ := json.Marshal(decision)
	inputRaw, _ := os.ReadFile(config.Output)
	decisionPath := filepath.Join(config.RepositoryRoot, "premarket.json")
	_ = os.WriteFile(decisionPath, decisionRaw, 0600)
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: config.DBPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	if _, err = store.AcceptDailyDecision(ctx, execution.ReleaseID(), decision, opsruntime.AcceptedDailyDecision{DecisionBytes: decisionRaw, InputBytes: inputRaw}, *clock); err != nil {
		t.Fatal(err)
	}
	*clock = clock.Add(2*time.Hour + 40*time.Minute)
	config.Phase, config.PremarketDecision, config.FailedMarketRoots = agentpaper.PhaseIntraday, decisionPath, nil
	config.Output = filepath.Join(config.RepositoryRoot, "intraday.input.json")
	for _, test := range []struct {
		name, stage, reason string
		mutate              func(*agentpaper.Decision)
	}{
		{"context", "premarket_validate", "daily context binding", func(d *agentpaper.Decision) { d.Binding.TaskContextSHA256 = strings.Repeat("b", 64) }},
		{"release", "premarket_validate", "daily release binding", func(d *agentpaper.Decision) { d.Binding.OperationalReleaseID = "other-release" }},
		{"strategy", "premarket_validate", "daily leg strategy", func(d *agentpaper.Decision) {
			d.Legs = append([]agentpaper.DecisionLeg(nil), d.Legs...)
			d.Legs[0].Strategy.ID = "another-strategy"
		}},
		{"stop", "premarket_validate", "account stop overlay mismatch", func(d *agentpaper.Decision) {
			d.Legs = append([]agentpaper.DecisionLeg(nil), d.Legs...)
			d.Legs[0].Signal.ProtectiveStopDistancePoints++
		}},
		{"load", "premarket_load", "agent Paper decision invalid", nil},
	} {
		t.Run(test.name, func(t *testing.T) {
			invalid := decision
			var raw []byte
			if test.mutate == nil {
				raw = []byte("{")
			} else {
				test.mutate(&invalid)
				raw, _ = json.Marshal(invalid)
			}
			if err := os.WriteFile(decisionPath, raw, 0600); err != nil {
				t.Fatal(err)
			}
			_, _, err := captureAgentPaperInput(ctx, config, func(ShioajiBrokerConfig) (*ShioajiBroker, error) {
				t.Fatal("invalid premarket decision reached Broker construction")
				return nil, ErrInvalidRequest
			})
			if !errors.Is(err, agentpaper.ErrInvalidDecision) || !strings.Contains(err.Error(), "input capture "+test.stage+":") || !strings.Contains(err.Error(), test.reason) {
				t.Fatalf("capture lost its exact rejecting boundary: %v", err)
			}
		})
	}
	if err := os.WriteFile(decisionPath, decisionRaw, 0600); err != nil {
		t.Fatal(err)
	}
	// Even newly appearing data does not reopen a candidate inside this day.
	_ = os.WriteFile(filepath.Join(config.RepositoryRoot, filepath.FromSlash(governmentDataRoot), "new.json"), []byte("{}\n"), 0600)
	intraday, _, err := captureAgentPaperInput(ctx, config, factory)
	if err != nil {
		t.Fatal(err)
	}
	if intraday.NewRiskPermitted || intraday.Candidates[1].Eligible || !slices.Equal(intraday.FailedMarketRoots, input.FailedMarketRoots) {
		t.Fatalf("intraday revived failed data: %+v %v", intraday, err)
	}
}

func TestCandidateDataIsolationDoesNotBypassBrokerSafety(t *testing.T) {
	config, _, _, _ := candidateCaptureFixture(t)
	factory := func(c ShioajiBrokerConfig) (*ShioajiBroker, error) {
		c.HostTool = &inputObservationTool{t: t, now: c.Now(), fail: true}
		return NewShioajiBroker(c)
	}
	if _, _, err := captureAgentPaperInput(context.Background(), config, factory); !errors.Is(err, ErrBrokerStateUnknown) {
		t.Fatalf("Broker failure was downgraded to candidate unavailability: %v", err)
	}
}

func TestAutoSuspendedCandidateStaysOnRosterButIneligible(t *testing.T) {
	config, factory, profiles, clock := candidateCaptureFixture(t)
	ctx := context.Background()
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: config.DBPath})
	if err != nil {
		t.Fatal(err)
	}
	at := clock.AddDate(0, 0, -1)
	day := at.Format(time.DateOnly)
	decision := agentpaper.Decision{SchemaVersion: 2, TradingDate: day, CycleID: "agent-paper-" + at.Format("20060102"), Phase: agentpaper.PhasePremarket, Action: agentpaper.ActionCash, IssuedAt: at, ExpiresAt: at.Add(30 * time.Minute), Simulation: true, LiveEffect: "none", Rationale: "cash", Binding: agentpaper.InputBinding{OperationalReleaseID: "one-platform-release"}}
	decisionRaw, _ := json.Marshal(decision)
	inputRaw, _ := json.Marshal(agentpaper.InputSnapshot{SchemaVersion: 3, TradingDate: day, Phase: agentpaper.PhasePremarket, OperationalReleaseID: "one-platform-release"})
	if _, err = store.AcceptDailyDecision(ctx, "one-platform-release", decision, opsruntime.AcceptedDailyDecision{DecisionBytes: decisionRaw, InputBytes: inputRaw}, at); err != nil {
		t.Fatal(err)
	}
	suspension := opsruntime.StrategySuspension{StrategyID: profiles[0].Strategy.ID, StrategyVersion: profiles[0].Strategy.Version, TradingDate: day, Rule: "losing_streak", Reason: "losing_streak_exceeded", ObservedValue: 5, Threshold: 5, BaselineValue: 2, PolicyPath: "rules/strategy-suspension-tmf-day-1.0.0.yaml", PolicySHA256: agentTestSHA, LedgerSHA256: agentTestSHA, LedgerDays: 5}
	if _, _, err = store.RecordStrategySuspension(ctx, suspension, at); err != nil {
		t.Fatal(err)
	}
	store.Close()
	input, _, err := captureAgentPaperInput(ctx, config, factory)
	if err != nil {
		t.Fatal(err)
	}
	if len(input.Candidates) != 2 || input.Candidates[0].Eligible || input.Candidates[0].Reason != "auto_suspended" || input.Candidates[1].Eligible || input.Candidates[1].Reason != "market_data_unavailable" {
		t.Fatalf("suspended candidate stayed selectable: %+v", input.Candidates)
	}
	if input.NewRiskPermitted || input.CashOnlyReason == "" {
		t.Fatalf("no eligible candidate must leave the day cash: %+v", input)
	}
}
