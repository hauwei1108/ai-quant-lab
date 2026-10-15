package main

import (
	"bufio"
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/hosttool"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

func activeCashRehearsalFixture(t *testing.T, fallback string, extraRoots ...string) (root, dbPath, contextPath, inputPath, proposalPath string) {
	t.Helper()
	root = t.TempDir()
	day := "2026-09-30"
	replayAt := time.Date(2026, 9, 30, 8, 20, 0, 0, paperday.Taipei())
	image := "example/runtime@sha256:" + strings.Repeat("a", 64)
	t.Setenv("AIQL_DAILY_REHEARSAL_ISOLATED", "1")
	t.Setenv("AIQL_IMAGE_DIGEST", image)
	for _, key := range []string{"OPENAI_API_KEY", "FINMIND_TOKEN", "SHIOAJI_API_KEY", "SHIOAJI_SECRET_KEY", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"} {
		t.Setenv(key, "")
	}
	write := func(relative string, raw []byte) agentpaper.EvidenceReference {
		target := filepath.Join(root, filepath.FromSlash(relative))
		if err := os.MkdirAll(filepath.Dir(target), 0o750); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(target, raw, 0o640); err != nil {
			t.Fatal(err)
		}
		sha := sha256.Sum256(raw)
		return agentpaper.EvidenceReference{Path: relative, SHA256: hex.EncodeToString(sha[:])}
	}
	writeJSON := func(relative string, value any) agentpaper.EvidenceReference {
		raw, err := json.Marshal(value)
		if err != nil {
			t.Fatal(err)
		}
		return write(relative, raw)
	}
	decisionRef := writeJSON("workspace/decisions/2026-09-10-independent-component-releases.md", map[string]any{"approved": true})
	sourceRoot := os.Getenv("AIQL_VALIDATION_REPOSITORY_ROOT")
	if sourceRoot == "" {
		sourceRoot = filepath.Join("..", "..")
	}
	planRaw, err := os.ReadFile(filepath.Join(sourceRoot, filepath.FromSlash(paperday.DailyPlanPath)))
	if err != nil {
		t.Fatal(err)
	}
	planRef := write(paperday.DailyPlanPath, planRaw)
	configRef := writeJSON("workspace/research/cycles/fixture/config.json", map[string]any{"frozen": true})
	marketPaths := append([]string{"workspace/data/market/finmind/TaiwanFuturesDaily/TMF"}, extraRoots...)
	contractRef := writeJSON("workspace/research/cycles/fixture/execution.json", map[string]any{"paper_execution_contract_schema_version": 1, "strategy_id": "A", "version": "1.0.0", "status": "frozen", "product": "TMF", "session": "day", "signal_config_reference": configRef, "market_evidence_roots": marketPaths, "risk": map[string]any{"maximum_contracts": 1, "maximum_planned_loss_twd": 4000, "round_trip_costs_twd": 80, "simulation": true, "live_effect": "none"}})
	definition := writeJSON("strategies/library/A/1.0.0.yaml", map[string]any{"strategy_id": "A", "version": "1.0.0"})
	state := writeJSON("strategies/state/A/1.0.0.json", map[string]any{"strategy_id": "A", "version": "1.0.0", "stage": "experimental_paper", "paper_execution_reference": contractRef})
	strategy := agentpaper.StrategyBinding{ID: "A", Version: "1.0.0", Stage: "experimental_paper", DefinitionSHA256: definition.SHA256, StateSHA256: state.SHA256}
	profile, err := agentpaper.ResolveDailyStrategy(root, strategy, agentpaper.PaperObservation{ReleaseID: "proof", CycleID: "agent-paper-20260929", TradingDate: "2026-09-29"})
	if err != nil {
		t.Fatal(err)
	}
	rosterRef := writeJSON("workspace/automation/runtime-control/rosters/cash-fixture.json", agentpaper.DailyRoster{SchemaVersion: 1, Strategies: []agentpaper.DailyStrategy{profile}})
	contextRef := writeJSON("runtime/context.json", agentpaper.DailyRuntimeContext{SchemaVersion: 1, ContextID: "paper-daily-selection", TaskID: "daily", Mode: "paper", Status: "active", Product: "TMF", ExecutionSession: "day", MaximumTotalContracts: 1, MaximumPlannedLossTWD: 4000, NotBefore: replayAt.Add(-time.Hour), ExpiresAt: replayAt.Add(24 * time.Hour), OperationalReleaseID: "daily-release", ExactImageDigest: image, DecisionSHA256: decisionRef.SHA256, RosterReference: rosterRef, PlanReference: planRef, Simulation: true, LiveEffect: "none"})
	contextPath = filepath.Join(root, filepath.FromSlash(contextRef.Path))
	if _, _, err := agentpaper.LoadExecutionContext(contextPath, root, image, replayAt); err != nil {
		t.Fatalf("fixture daily Context: %v", err)
	}
	var markets []agentpaper.MarketEvidenceRoot
	for _, marketRoot := range marketPaths {
		writeJSON(marketRoot+"/fixture.json", map[string]any{"date": "2026-09-29"})
		market, err := agentpaper.FingerprintMarketRoot(root, marketRoot)
		if err != nil {
			t.Fatal(err)
		}
		markets = append(markets, market)
	}
	input := agentpaper.InputSnapshot{SchemaVersion: 3, TradingDate: day, Phase: agentpaper.PhasePremarket, IssuedAt: replayAt.Add(-time.Minute), ExpiresAt: replayAt.Add(15 * time.Minute), OperationalReleaseID: "daily-release", ExactImageDigest: image, TaskContextSHA256: contextRef.SHA256, Candidates: []agentpaper.DailyCandidate{{DailyStrategy: profile, Eligible: true}}, Selection: agentpaper.DailySelectionSource{Mode: "ai"}, MarketRoots: markets, MarketBundleSHA256: strings.Repeat("b", 64), Position: agentpaper.PaperPosition{Verified: true, IdentifiersRedacted: true, AsOf: replayAt.Add(-time.Minute)}, NewRiskPermitted: true, Simulation: true, LiveEffect: "none"}
	inputRef := writeJSON("fixture/input.json", input)
	inputPath = filepath.Join(root, filepath.FromSlash(inputRef.Path))
	proposal := agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: day, Phase: agentpaper.PhasePremarket, Action: "cash", Rationale: "No eligible strategy; remain cash.", InputSHA256: strings.Repeat("c", 64), FallbackReason: fallback}
	proposalRef := writeJSON("fixture/proposal.json", proposal)
	proposalPath = filepath.Join(root, filepath.FromSlash(proposalRef.Path))
	for _, relative := range []string{"tools/strategy/bin/strategy.py", "tools/market/bin/market.py"} {
		write(relative, []byte("pass\n"))
	}
	dbPath = filepath.Join(root, "runtime.sqlite3")
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	if err := store.Close(); err != nil {
		t.Fatal(err)
	}
	return root, dbPath, contextPath, inputPath, proposalPath
}

func TestActiveReleaseRehearsalCashRunsThroughSelectorAndReceiver(t *testing.T) {
	for _, fallback := range []string{"", "input_unavailable"} {
		t.Run("fallback_"+fallback, func(t *testing.T) {
			root, dbPath, contextPath, inputPath, proposalPath := activeCashRehearsalFixture(t, fallback)
			result, err := rehearseActiveDailySelection(context.Background(), root, dbPath, contextPath, inputPath, proposalPath)
			if err != nil {
				t.Fatal(err)
			}
			if result["status"] != "passed" || result["proposal_action"] != "cash" || result["decision_action"] != agentpaper.ActionCash || result["cash_path_verified"] != true || result["active_regime_verified"] != false || result["strategy_eligibility_verified"] != false || result["orders_submitted"] != 0 || result["broker_access"] != false || result["canonical_decision_changed"] != false {
				t.Fatalf("cash rehearsal claim differs from the actual selector/receiver: %+v", result)
			}
			shadow := paperday.ObserveRegimeShadow(context.Background(), root, "2026-09-30", nil, nil)
			if shadow.Status != "not_observed" || shadow.ActiveRegimeObserved || shadow.SelectorEffect != "none" || shadow.PaperEffect != "none" || shadow.LiveEffect != "none" {
				t.Fatalf("cash shadow invented an active market judgment: %+v", shadow)
			}
		})
	}
}

func TestActiveReleaseRehearsalRejectsCashWithInventedStrategy(t *testing.T) {
	root, dbPath, contextPath, inputPath, proposalPath := activeCashRehearsalFixture(t, "")
	raw, err := os.ReadFile(proposalPath)
	if err != nil {
		t.Fatal(err)
	}
	var proposal agentpaper.DailyProposal
	if err := json.Unmarshal(raw, &proposal); err != nil {
		t.Fatal(err)
	}
	proposal.StrategyID, proposal.StrategyVersion = "A", "1.0.0"
	raw, _ = json.Marshal(proposal)
	if err := os.WriteFile(proposalPath, raw, 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := rehearseActiveDailySelection(context.Background(), root, dbPath, contextPath, inputPath, proposalPath); err == nil {
		t.Fatal("cash with an invented strategy passed the release rehearsal")
	}
}

func TestActiveRehearsalFeedsRealIntradayCaptureAndReceiver(t *testing.T) {
	root, sourceDB, contextPath, inputPath, proposalPath := activeCashRehearsalFixture(t, "")
	var input agentpaper.InputSnapshot
	raw, _ := os.ReadFile(inputPath)
	_ = json.Unmarshal(raw, &input)
	input.Selection = agentpaper.DailySelectionSource{Mode: "manual", StrategyID: "A", StrategyVersion: "1.0.0"}
	writeCommandJSON(t, inputPath, input)
	// Canonical observation and manual source are synthetic fixtures. The
	// export must preserve them without copying release/execution authority.
	db, err := sql.Open("sqlite", sourceDB)
	if err != nil {
		t.Fatal(err)
	}
	for index, payload := range []map[string]any{
		{"state": "premarket_decision_accepted", "details": map[string]any{"action": "enter", "strategy_id": "A", "strategy_version": "1.0.0"}},
		{"state": "agent_entry_reconciled", "details": map[string]any{"state": "filled", "external_verified": true}},
		{"state": "agent_exit_reconciled", "details": map[string]any{"state": "filled", "external_verified": true}},
		{"result": agentpaper.DayResult{TradingDate: "2026-09-29", FillCount: 2, EndOfDayFlat: true, Reconciled: true}},
		{"source": input.Selection},
	} {
		kind, release, cycle, key := "paper.agent_session.state", "proof", "agent-paper-20260929", ""
		if index == 3 {
			kind = "paper.agent_session.day_result"
		}
		if index == 4 {
			kind, release, cycle, key = "paper.daily_selection.requested", "daily-release", "", "paper-decision-2026-09-30-premarket"
		}
		value, _ := json.Marshal(payload)
		_, err = db.Exec("INSERT INTO runtime_events(event_id,event_type,release_id,cycle_id,schedule_id,payload_json,event_hash,created_at) VALUES(?,?,?,?,?,?,?,?)", fmt.Sprint("fixture-", index), kind, release, cycle, key, string(value), strings.Repeat(fmt.Sprint(index+1), 64), "2026-09-29T13:45:00+08:00")
		if err != nil {
			t.Fatal(err)
		}
	}
	_ = db.Close()
	before, _ := os.ReadFile(sourceDB)
	state := filepath.Join(t.TempDir(), "accepted")
	if _, err = rehearseActiveDailySelectionWithState(context.Background(), root, sourceDB, contextPath, inputPath, proposalPath, state, ""); err != nil {
		t.Fatal(err)
	}
	acceptedDB, decisionPath := filepath.Join(state, "runtime.sqlite3"), filepath.Join(state, "premarket.json")
	reader, err := opsruntime.OpenReadOnly(context.Background(), acceptedDB)
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	if err = reader.VerifyDailyStrategyEligibility(context.Background(), root, input.Candidates[0].DailyStrategy, input.TradingDate); err != nil {
		t.Fatalf("observation proof was lost: %v", err)
	}
	choice, err := reader.DailySelectionSource(context.Background(), input.TradingDate)
	if err != nil || choice != input.Selection {
		t.Fatalf("manual source changed: %+v %v", choice, err)
	}
	check, _ := sql.Open("sqlite", acceptedDB)
	var authorities int
	if err = check.QueryRow("SELECT (SELECT count(*) FROM releases)+(SELECT count(*) FROM cycles)+(SELECT count(*) FROM schedule_runs)").Scan(&authorities); err != nil || authorities != 0 {
		t.Fatalf("rehearsal created authority: %d %v", authorities, err)
	}
	_ = check.Close()
	_, contextSHA, _ := agentpaper.LoadExecutionContext(contextPath, root, os.Getenv("AIQL_IMAGE_DIGEST"), input.IssuedAt)
	if _, err = agentpaperexecution.AcceptedPremarketInput(context.Background(), reader, agentpaperexecution.AgentInputConfig{PremarketDecision: proposalPath, RunningImageDigest: os.Getenv("AIQL_IMAGE_DIGEST")}, input.TradingDate, contextSHA); err == nil {
		t.Fatal("proposal accepted in place of Decision")
	}
	if _, err = agentpaperexecution.AcceptedPremarketInput(context.Background(), reader, agentpaperexecution.AgentInputConfig{PremarketDecision: decisionPath, RunningImageDigest: os.Getenv("AIQL_IMAGE_DIGEST")}, input.TradingDate, contextSHA); err != nil {
		t.Fatal(err)
	}

	transport := newLifecycleFixture(t, agentpaperexecution.Buy)
	transport.root, transport.at = root, time.Date(2026, 9, 30, 11, 0, 0, 0, paperday.Taipei())
	var captureTime atomic.Int64
	captureTime.Store(transport.at.UnixNano())
	// A private Unix socket exercises the public capture entry and real Broker
	// CLI. Only the market quote transport is replaced.
	socketRoot, err := os.MkdirTemp("", "iq-")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.RemoveAll(socketRoot) })
	listener, err := net.Listen("unix", filepath.Join(socketRoot, "b.sock"))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = listener.Close() })
	t.Setenv("AIQL_HOST_TOOL_SOCKET", listener.Addr().String())
	go func() {
		for {
			connection, acceptErr := listener.Accept()
			if acceptErr != nil {
				return
			}
			var request hosttool.Request
			decodeErr := json.NewDecoder(bufio.NewReader(connection)).Decode(&request)
			response := hosttool.Response{SchemaVersion: 1, ExitCode: 1}
			if decodeErr == nil && request.Tool == "broker" {
				result, runErr := transport.Run(context.Background(), request.Tool, request.Arguments...)
				if runErr == nil {
					response.ExitCode, response.Stdout = result.ExitCode, string(result.Stdout)
				}
			} else if decodeErr == nil && request.Tool == "market" {
				quoteAt := transport.at.Add(2 * time.Second)
				captureTime.Store(quoteAt.UnixNano())
				var output string
				for index, argument := range request.Arguments {
					if argument == "--output" {
						output = request.Arguments[index+1]
					}
				}
				relative, _ := filepath.Rel(filepath.Join(root, "workspace"), output)
				artifact := filepath.Join(filepath.FromSlash("/srv/aiql/paper/workspace"), relative)
				value := map[string]any{"schema_version": "1", "tool": "market", "command": "quote", "status": "ok", "data": map[string]any{"read_only": true, "account_queries": false, "order_effect": "none", "artifact": artifact, "observation": map[string]any{"contract": "TMFR1", "delivery_month": "202610", "observed_at": quoteAt.Format(time.RFC3339), "open": 45000, "high": 45100, "low": 44900, "last": 45010, "fresh": true}}}
				encoded, _ := json.Marshal(value)
				_ = os.MkdirAll(filepath.Dir(output), 0700)
				_ = os.WriteFile(output, encoded, 0600)
				response.ExitCode, response.Stdout = 0, string(encoded)
			}
			_ = json.NewEncoder(connection).Encode(response)
			_ = connection.Close()
		}
	}()
	calendar, _ := os.ReadFile(filepath.Join(transport.source, "rules/calendars/taifex-2026.json"))
	_ = os.MkdirAll(filepath.Join(root, "rules/calendars"), 0700)
	_ = os.WriteFile(filepath.Join(root, "rules/calendars/taifex-2026.json"), calendar, 0600)
	intradayPath := filepath.Join(state, "intraday.input.json")
	snapshot, snapshotSHA, err := agentpaperexecution.CaptureAgentPaperInput(context.Background(), agentpaperexecution.AgentInputConfig{RepositoryRoot: root, WorkspaceRoot: filepath.Join(root, "workspace"), DBPath: acceptedDB, TaskContextPath: contextPath, RunningImageDigest: os.Getenv("AIQL_IMAGE_DIGEST"), Phase: agentpaper.PhaseIntraday, PremarketDecision: decisionPath, MarketBundleSHA256: strings.Repeat("b", 64), Output: intradayPath, Now: func() time.Time { return time.Unix(0, captureTime.Load()) }})
	if err != nil {
		t.Fatalf("real paired capture failed: %v", err)
	}
	if snapshot.Selection != input.Selection || !snapshot.Candidates[0].Eligible {
		t.Fatalf("capture changed frozen source/proof: %+v", snapshot)
	}
	intradayProposal := agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: input.TradingDate, Phase: agentpaper.PhaseIntraday, Action: "flatten", Rationale: "Isolated receiver rehearsal.", InputSHA256: snapshotSHA}
	intradayProposalPath := filepath.Join(state, "intraday.proposal.json")
	writeCommandJSON(t, intradayProposalPath, intradayProposal)
	result, err := rehearseActiveDailySelectionWithState(context.Background(), root, acceptedDB, contextPath, intradayPath, intradayProposalPath, "", decisionPath)
	if err != nil || result["status"] != "passed" {
		t.Fatalf("paired receiving gate failed: %+v %v", result, err)
	}
	for name, mutate := range map[string]func(*agentpaper.InputSnapshot){
		"quote_after_expiry": func(value *agentpaper.InputSnapshot) {
			value.IntradayQuote.ObservedAt = value.ExpiresAt.Add(time.Second)
		},
		"stale_quote": func(value *agentpaper.InputSnapshot) {
			value.IntradayQuote.ObservedAt = value.IssuedAt.Add(-6 * time.Minute)
		},
		"position_outside_capture_window": func(value *agentpaper.InputSnapshot) { value.Position.AsOf = value.IssuedAt.Add(6 * time.Minute) },
	} {
		t.Run(name, func(t *testing.T) {
			invalidInputPath := filepath.Join(t.TempDir(), "input.json")
			invalidProposalPath := filepath.Join(t.TempDir(), "proposal.json")
			invalid := snapshot
			mutate(&invalid)
			invalidRaw, marshalErr := json.Marshal(invalid)
			if marshalErr != nil {
				t.Fatal(marshalErr)
			}
			if writeErr := os.WriteFile(invalidInputPath, invalidRaw, 0600); writeErr != nil {
				t.Fatal(writeErr)
			}
			invalidSHA := sha256.Sum256(invalidRaw)
			invalidProposal := intradayProposal
			invalidProposal.InputSHA256 = hex.EncodeToString(invalidSHA[:])
			writeCommandJSON(t, invalidProposalPath, invalidProposal)
			if _, invalidErr := rehearseActiveDailySelectionWithState(context.Background(), root, acceptedDB, contextPath, invalidInputPath, invalidProposalPath, "", decisionPath); invalidErr == nil {
				t.Fatal("replay clock accepted an invalid observation window")
			}
		})
	}
	after, _ := os.ReadFile(sourceDB)
	if string(before) != string(after) {
		t.Fatal("canonical SQLite changed")
	}
}

func offsessionCanonicalFixture(t *testing.T, day string, mutate func(*agentpaper.DailyProposal)) (string, []byte) {
	t.Helper()
	path := filepath.Join(t.TempDir(), "runtime.sqlite3")
	db, err := sql.Open("sqlite", path)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = db.Exec("CREATE TABLE runtime_events(event_sequence INTEGER PRIMARY KEY,event_type TEXT,schedule_id TEXT,payload_json TEXT)"); err != nil {
		t.Fatal(err)
	}
	proposal := agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: day, Phase: agentpaper.PhasePremarket, Action: "select", StrategyID: "A", StrategyVersion: "1.0.0", Rationale: "canonical fixture", InputSHA256: strings.Repeat("a", 64)}
	if mutate != nil {
		mutate(&proposal)
	}
	proposalRaw, _ := json.Marshal(proposal)
	acceptedRaw, _ := json.Marshal(opsruntime.AcceptedDailyDecision{InputBytes: []byte("{}"), DecisionBytes: []byte("{}"), ProposalBytes: proposalRaw})
	if _, err = db.Exec("INSERT INTO runtime_events VALUES(1,?,?,?)", "paper.daily_decision.accepted", "paper-decision-"+day+"-premarket", string(acceptedRaw)); err != nil {
		t.Fatal(err)
	}
	if err = db.Close(); err != nil {
		t.Fatal(err)
	}
	before, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	return path, before
}

func TestDailyRehearsalRequiresIsolationBeforeReadingAnyData(t *testing.T) {
	root := t.TempDir()
	dbPath := filepath.Join(root, "missing.sqlite3")
	t.Setenv("AIQL_DAILY_REHEARSAL_ISOLATED", "")
	if _, err := rehearseDailySelection(context.Background(), root, dbPath, "missing", "missing"); err == nil || !strings.Contains(err.Error(), "isolated candidate") {
		t.Fatalf("missing isolation: %v", err)
	}
	t.Setenv("AIQL_DAILY_REHEARSAL_ISOLATED", "1")
	t.Setenv("FINMIND_TOKEN", "non-secret-test-fixture")
	if _, err := rehearseDailySelection(context.Background(), root, dbPath, "missing", "missing"); err == nil || !strings.Contains(err.Error(), "credentials") {
		t.Fatalf("credential boundary: %v", err)
	}
	if _, err := os.Stat(dbPath); !os.IsNotExist(err) {
		t.Fatal("rehearsal created a database before isolation checks")
	}
}

func TestActiveDailyRehearsalRequiresIsolationBeforeReadingAnyData(t *testing.T) {
	root := t.TempDir()
	dbPath := filepath.Join(root, "missing.sqlite3")
	t.Setenv("AIQL_DAILY_REHEARSAL_ISOLATED", "")
	if _, err := rehearseActiveDailySelection(context.Background(), root, dbPath, "missing", "missing", "missing"); err == nil || !strings.Contains(err.Error(), "isolated candidate") {
		t.Fatalf("missing isolation: %v", err)
	}
	t.Setenv("AIQL_DAILY_REHEARSAL_ISOLATED", "1")
	t.Setenv("SHIOAJI_API_KEY", "non-secret-test-fixture")
	if _, err := rehearseActiveDailySelection(context.Background(), root, dbPath, "missing", "missing", "missing"); err == nil || !strings.Contains(err.Error(), "credentials") {
		t.Fatalf("credential boundary: %v", err)
	}
	if _, err := os.Stat(dbPath); !os.IsNotExist(err) {
		t.Fatal("active selector rehearsal created a database before isolation checks")
	}
}

func TestActiveReleaseRehearsalAdmitsOnlyBoundedPremarketChoices(t *testing.T) {
	for _, item := range []struct {
		name, action, fallback string
		phase                  agentpaper.Phase
		allowed                bool
	}{
		{"selected", "select", "", agentpaper.PhasePremarket, true},
		{"selected_fallback", "select", "chooser_unavailable", agentpaper.PhasePremarket, false},
		{"chosen_cash", "cash", "", agentpaper.PhasePremarket, true},
		{"safe_fallback_cash", "cash", "chooser_unavailable", agentpaper.PhasePremarket, true},
		{"unknown_fallback", "cash", "unbounded_reason", agentpaper.PhasePremarket, false},
		{"intraday_cash", "cash", "", agentpaper.PhaseIntraday, false},
		{"hold", "hold", "", agentpaper.PhasePremarket, false},
	} {
		t.Run(item.name, func(t *testing.T) {
			proposal := agentpaper.DailyProposal{Phase: item.phase, Action: item.action, FallbackReason: item.fallback}
			if got := validActiveRehearsalProposal(proposal); got != item.allowed {
				t.Fatalf("proposal allowed=%v want=%v", got, item.allowed)
			}
		})
	}
}

func TestOffsessionDailyRehearsalRequiresIsolationBeforeReadingAnyData(t *testing.T) {
	root := t.TempDir()
	dbPath := filepath.Join(root, "missing.sqlite3")
	t.Setenv("AIQL_DAILY_REHEARSAL_ISOLATED", "")
	if _, err := rehearseOffsessionDailySelection(context.Background(), root, dbPath, "missing", "2026-09-24"); err == nil || !strings.Contains(err.Error(), "isolated candidate") {
		t.Fatalf("missing isolation: %v", err)
	}
	t.Setenv("AIQL_DAILY_REHEARSAL_ISOLATED", "1")
	t.Setenv("SHIOAJI_SECRET_KEY", "non-secret-test-fixture")
	if _, err := rehearseOffsessionDailySelection(context.Background(), root, dbPath, "missing", "2026-09-24"); err == nil || !strings.Contains(err.Error(), "credentials") {
		t.Fatalf("credential boundary: %v", err)
	}
	if _, err := os.Stat(dbPath); !os.IsNotExist(err) {
		t.Fatal("off-session rehearsal created a database before isolation checks")
	}
}

func TestOffsessionCanonicalSelectionIsStrictAndReadOnly(t *testing.T) {
	path, before := offsessionCanonicalFixture(t, "2026-09-23", nil)
	accepted, replayDate, age, compatible, err := loadLatestOffsessionCanonicalSelection(context.Background(), path, "2026-09-24")
	if err != nil || len(accepted.ProposalBytes) == 0 || replayDate != "2026-09-23" || age != 1 || compatible {
		t.Fatalf("canonical replay evidence: accepted=%d date=%s age=%d compatible=%v err=%v", len(accepted.ProposalBytes), replayDate, age, compatible, err)
	}
	after, err := os.ReadFile(path)
	if err != nil || string(before) != string(after) {
		t.Fatalf("read-only canonical database changed: %v", err)
	}
	for name, mutate := range map[string]func(*agentpaper.DailyProposal){
		"direct_cash":   func(proposal *agentpaper.DailyProposal) { proposal.Action = "cash" },
		"fallback":      func(proposal *agentpaper.DailyProposal) { proposal.FallbackReason = "input_unavailable" },
		"date_mismatch": func(proposal *agentpaper.DailyProposal) { proposal.TradingDate = "2026-09-22" },
	} {
		t.Run(name, func(t *testing.T) {
			invalid, original := offsessionCanonicalFixture(t, "2026-09-23", mutate)
			if _, _, _, _, replayErr := loadLatestOffsessionCanonicalSelection(context.Background(), invalid, "2026-09-24"); replayErr == nil {
				t.Fatal("invalid canonical replay evidence was accepted")
			}
			observed, readErr := os.ReadFile(invalid)
			if readErr != nil || string(original) != string(observed) {
				t.Fatalf("rejected replay changed canonical database: %v", readErr)
			}
		})
	}
	empty := filepath.Join(t.TempDir(), "empty.sqlite3")
	db, err := sql.Open("sqlite", empty)
	if err != nil {
		t.Fatal(err)
	}
	_, _ = db.Exec("CREATE TABLE runtime_events(event_sequence INTEGER PRIMARY KEY,event_type TEXT,schedule_id TEXT,payload_json TEXT)")
	_ = db.Close()
	if _, _, _, _, err = loadLatestOffsessionCanonicalSelection(context.Background(), empty, "2026-09-24"); err == nil {
		t.Fatal("missing accepted proposal was allowed")
	}
	stale, staleBefore := offsessionCanonicalFixture(t, "2026-09-15", nil)
	if _, _, _, _, err = loadLatestOffsessionCanonicalSelection(context.Background(), stale, "2026-09-24"); err == nil {
		t.Fatal("proposal older than seven days was allowed")
	}
	staleAfter, readErr := os.ReadFile(stale)
	if readErr != nil || string(staleBefore) != string(staleAfter) {
		t.Fatalf("stale replay changed canonical database: %v", readErr)
	}
	for _, key := range []string{"OPENAI_API_KEY", "FINMIND_TOKEN", "SHIOAJI_API_KEY", "SHIOAJI_SECRET_KEY", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"} {
		t.Setenv(key, "")
	}
	t.Setenv("AIQL_DAILY_REHEARSAL_ISOLATED", "1")
	result, replayErr := rehearseOffsessionDailySelection(context.Background(), t.TempDir(), path, "missing", "2026-09-24")
	if replayErr != nil || result["status"] != "not_observed" || result["reason"] != "historical_control_incompatible" || result["trading_date"] != "2026-09-23" || result["replay_age_days"] != 1 {
		t.Fatalf("incompatible historical control receipt=%+v err=%v", result, replayErr)
	}
}

func TestDailyRehearsalRejectsAnotherInputWithoutChangingCanonicalRows(t *testing.T) {
	t.Setenv("AIQL_DAILY_REHEARSAL_ISOLATED", "1")
	for _, key := range []string{"OPENAI_API_KEY", "FINMIND_TOKEN", "SHIOAJI_API_KEY", "SHIOAJI_SECRET_KEY", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"} {
		t.Setenv(key, "")
	}
	root := t.TempDir()
	dbPath := filepath.Join(root, "source.sqlite3")
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	if _, err = db.Exec("CREATE TABLE runtime_events(event_sequence INTEGER PRIMARY KEY,event_type TEXT,schedule_id TEXT,payload_json TEXT)"); err != nil {
		t.Fatal(err)
	}
	input, _ := json.Marshal(agentpaper.InputSnapshot{SchemaVersion: 3, TradingDate: "2026-09-11", Phase: agentpaper.PhasePremarket, Position: agentpaper.PaperPosition{Verified: true}})
	accepted, _ := json.Marshal(opsruntime.AcceptedDailyDecision{InputBytes: input, DecisionBytes: []byte("{}")})
	if _, err = db.Exec("INSERT INTO runtime_events VALUES(1,?,?,?)", "paper.daily_decision.accepted", "paper-decision-2026-09-11-premarket", string(accepted)); err != nil {
		t.Fatal(err)
	}
	proposal := agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: "2026-09-11", Phase: agentpaper.PhasePremarket, Action: "select", StrategyID: "A", StrategyVersion: "1.0.0", Rationale: "isolated wrong input", InputSHA256: strings.Repeat("a", 64)}
	raw, _ := json.Marshal(proposal)
	proposalPath := filepath.Join(root, "proposal.json")
	if err = os.WriteFile(proposalPath, raw, 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err = rehearseDailySelection(context.Background(), root, dbPath, "missing-context", proposalPath); err == nil || !strings.Contains(err.Error(), "does not match original input") {
		t.Fatalf("input binding: %v", err)
	}
	var count int
	var after string
	if err = db.QueryRow("SELECT count(*),payload_json FROM runtime_events").Scan(&count, &after); err != nil || count != 1 || after != string(accepted) {
		t.Fatalf("canonical input changed: %v", err)
	}
}
