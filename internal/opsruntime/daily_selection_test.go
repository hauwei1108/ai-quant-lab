package opsruntime

import (
	"bytes"
	"context"
	"encoding/json"
	"path/filepath"
	"sync"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
)

func dailyStoreFixture(t *testing.T) (*Store, time.Time) {
	t.Helper()
	store, err := Open(context.Background(), OpenConfig{Path: filepath.Join(t.TempDir(), "runtime.sqlite3")})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = store.Close() })
	now := time.Date(2026, 9, 10, 8, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	_, err = store.db.Exec(`INSERT INTO releases(release_id,version,state,manifest_path,manifest_sha256,fingerprint,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)`, "daily-release", "1.0.0", "canary", "workspace/releases/daily.yaml", testSHA256, testSHA256, stamp(now), stamp(now))
	if err != nil {
		t.Fatal(err)
	}
	return store, now
}

func dailyAcceptedFixture(t *testing.T, now time.Time) (agentpaper.Decision, AcceptedDailyDecision) {
	t.Helper()
	decision := agentpaper.Decision{SchemaVersion: 2, TradingDate: now.Format(time.DateOnly), CycleID: "agent-paper-" + now.Format("20060102"), Phase: agentpaper.PhasePremarket, Action: agentpaper.ActionCash, IssuedAt: now, ExpiresAt: now.Add(30 * time.Minute), Simulation: true, LiveEffect: "none", Rationale: "isolated cash", Binding: agentpaper.InputBinding{OperationalReleaseID: "daily-release"}}
	input := agentpaper.InputSnapshot{SchemaVersion: 3, TradingDate: decision.TradingDate, Phase: decision.Phase, OperationalReleaseID: "daily-release"}
	decisionRaw, _ := json.MarshalIndent(decision, "", "  ")
	inputRaw, _ := json.Marshal(input)
	return decision, AcceptedDailyDecision{DecisionBytes: append(decisionRaw, '\n'), InputBytes: append(inputRaw, '\n')}
}

func TestDailyDecisionAcceptanceIsOnceAcrossConcurrentRetries(t *testing.T) {
	store, now := dailyStoreFixture(t)
	ctx := context.Background()
	decision, value := dailyAcceptedFixture(t, now)
	value.ReviewPlan = agentpaper.DailyReviewPlan{SchemaVersion: 1, Source: "deterministic_fallback", Checks: []agentpaper.DailyReviewCheck{{Code: "cash_no_fill", Question: "當日是否維持零成交？"}}}
	var group sync.WaitGroup
	for i := 0; i < 8; i++ {
		group.Add(1)
		go func() {
			defer group.Done()
			if _, err := store.AcceptDailyDecision(ctx, "daily-release", decision, value, now); err != nil {
				t.Errorf("retry: %v", err)
			}
		}()
	}
	group.Wait()
	read, found, err := store.AcceptedDailyDecision(ctx, decision.TradingDate, decision.Phase)
	if err != nil || !found || !bytes.Equal(read.DecisionBytes, value.DecisionBytes) || !bytes.Equal(read.InputBytes, value.InputBytes) || read.ReviewPlan.Checks[0].Code != "cash_no_fill" {
		t.Fatalf("exact byte recovery failed: %v", err)
	}
	var count int
	_ = store.db.QueryRow(`SELECT count(*) FROM runtime_events WHERE event_type=?`, dailyDecisionEvent).Scan(&count)
	if count != 1 {
		t.Fatalf("accepted %d times", count)
	}
	decision.Rationale = "different retry"
	value.DecisionBytes, _ = json.Marshal(decision)
	if _, err = store.AcceptDailyDecision(ctx, "daily-release", decision, value, now); err == nil {
		t.Fatal("a different daily decision replaced the accepted one")
	}
}

func TestDailyRegimeShadowBindsAcceptedProposalAndIsIdempotent(t *testing.T) {
	store, now := dailyStoreFixture(t)
	ctx := context.Background()
	decision, accepted := dailyAcceptedFixture(t, now)
	proposal := agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: decision.TradingDate, Phase: agentpaper.PhasePremarket, Action: "cash", Rationale: "safe cash", InputSHA256: testSHA256}
	proposalRaw, _ := json.Marshal(proposal)
	accepted.ProposalBytes = proposalRaw
	if _, err := store.AcceptDailyDecision(ctx, "daily-release", decision, accepted, now); err != nil {
		t.Fatal(err)
	}
	match := true
	observation := DailyRegimeShadowObservation{SchemaVersion: 1, Status: "observed", TradingDate: decision.TradingDate, SourceProduct: "TX", SourceAsOf: "2026-09-09", SpecID: "tmf-daily-tx-source-two-dimensional", SpecVersion: "3.0.0", SpecSHA256: testSHA256, Direction: "Bull", Volatility: "Normal", EvidenceSHA256: testSHA256, ActiveRegimeObserved: true, ActiveDirection: "Bull", ActiveVolatility: "Normal", DirectionMatch: &match, VolatilityMatch: &match, SelectorEffect: "none", PaperEffect: "none", LiveEffect: "none"}
	observationRaw, _ := json.Marshal(observation)
	if replay, err := store.RecordDailyRegimeShadow(ctx, decision.TradingDate, proposalRaw, observationRaw, now); err != nil || replay {
		t.Fatalf("first shadow record: replay=%v err=%v", replay, err)
	}
	if replay, err := store.RecordDailyRegimeShadow(ctx, decision.TradingDate, proposalRaw, observationRaw, now); err != nil || !replay {
		t.Fatalf("shadow retry was not idempotent: replay=%v err=%v", replay, err)
	}
	actual, found, err := store.DailyRegimeShadow(ctx, decision.TradingDate, proposalRaw)
	if err != nil || !found || actual.Direction != "Bull" || actual.SelectorEffect != "none" {
		t.Fatalf("canonical shadow unavailable: %+v found=%v err=%v", actual, found, err)
	}
	proposal.Rationale = "unaccepted replacement"
	wrongProposal, _ := json.Marshal(proposal)
	if _, _, err = store.DailyRegimeShadow(ctx, decision.TradingDate, wrongProposal); err == nil {
		t.Fatal("canonical shadow replay accepted a proposal that differs from its binding")
	}
	if _, err = store.RecordDailyRegimeShadow(ctx, decision.TradingDate, wrongProposal, observationRaw, now); err == nil {
		t.Fatal("shadow accepted a proposal that differs from canonical acceptance")
	}
	var count int
	if err = store.db.QueryRow(`SELECT count(*) FROM runtime_events WHERE event_type=?`, dailyRegimeShadowEvent).Scan(&count); err != nil || count != 1 {
		t.Fatalf("shadow event count=%d err=%v", count, err)
	}
}

func TestDailyRegimeShadowRecordsSpecFailureAsNotObserved(t *testing.T) {
	store, now := dailyStoreFixture(t)
	ctx := context.Background()
	decision, accepted := dailyAcceptedFixture(t, now)
	proposal := agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: decision.TradingDate, Phase: agentpaper.PhasePremarket, Action: "cash", Rationale: "safe cash", InputSHA256: testSHA256}
	proposalRaw, _ := json.Marshal(proposal)
	accepted.ProposalBytes = proposalRaw
	if _, err := store.AcceptDailyDecision(ctx, "daily-release", decision, accepted, now); err != nil {
		t.Fatal(err)
	}
	observation := DailyRegimeShadowObservation{SchemaVersion: 1, Status: "not_observed", Reason: "shadow_spec_unavailable", TradingDate: decision.TradingDate, SourceProduct: "TX", SelectorEffect: "none", PaperEffect: "none", LiveEffect: "none"}
	observationRaw, _ := json.Marshal(observation)
	if replay, err := store.RecordDailyRegimeShadow(ctx, decision.TradingDate, proposalRaw, observationRaw, now); err != nil || replay {
		t.Fatalf("not_observed shadow record: replay=%v err=%v", replay, err)
	}
	actual, found, err := store.DailyRegimeShadow(ctx, decision.TradingDate, proposalRaw)
	if err != nil || !found || actual.Status != "not_observed" || actual.Reason != "shadow_spec_unavailable" {
		t.Fatalf("canonical not_observed shadow unavailable: %+v found=%v err=%v", actual, found, err)
	}
}

func TestDailySelectionSourceDoesNotChangeReleaseAndLocksBeforePremarket(t *testing.T) {
	store, now := dailyStoreFixture(t)
	ctx := context.Background()
	profiles := []agentpaper.DailyStrategy{{Strategy: agentpaper.StrategyBinding{ID: "A", Version: "1.0.0"}}, {Strategy: agentpaper.StrategyBinding{ID: "B", Version: "1.0.0"}}}
	day := now.Format(time.DateOnly)
	manual := agentpaper.DailySelectionSource{Mode: "manual", StrategyID: "B", StrategyVersion: "1.0.0"}
	if _, err := store.RequestDailySelection(ctx, "daily-release", day, manual, profiles, now); err != nil {
		t.Fatal(err)
	}
	actual, err := store.DailySelectionSource(ctx, day)
	if err != nil || actual != manual {
		t.Fatal("manual choice was not persisted")
	}
	if replay, err := store.RequestDailySelection(ctx, "daily-release", day, manual, profiles, now); err != nil || !replay {
		t.Fatal("identical manual retry did not reuse its result")
	}
	if _, err := store.RequestDailySelection(ctx, "daily-release", day, agentpaper.DailySelectionSource{Mode: "ai"}, profiles, now.Add(16*time.Minute)); err == nil {
		t.Fatal("late selector change accepted")
	}
	next, err := store.DailySelectionSource(ctx, now.AddDate(0, 0, 1).Format(time.DateOnly))
	if err != nil || next.Mode != "ai" {
		t.Fatal("today's manual choice leaked into tomorrow")
	}
	cash := agentpaper.DailySelectionSource{Mode: "manual", StrategyID: "cash"}
	if _, err := store.RequestDailySelection(ctx, "daily-release", day, cash, profiles, now); err != nil {
		t.Fatalf("manual cash rejected by the formal source interface: %v", err)
	}
	actual, err = store.DailySelectionSource(ctx, day)
	if err != nil || !actual.IsCash() {
		t.Fatal("manual cash was not persisted")
	}
}

func TestRosterRequiresAttributableFilledEntryExitAndSafeDay(t *testing.T) {
	for _, scenario := range []string{"complete", "cash", "missing_exit", "wrong_strategy"} {
		t.Run(scenario, func(t *testing.T) {
			store, now := dailyStoreFixture(t)
			ctx := context.Background()
			day := now.AddDate(0, 0, -1).Format(time.DateOnly)
			cycle := "agent-paper-20260909"
			profile := agentpaper.DailyStrategy{Strategy: agentpaper.StrategyBinding{ID: "A", Version: "1.0.0"}, PaperObservation: agentpaper.PaperObservation{ReleaseID: "daily-release", CycleID: cycle, TradingDate: day}}
			id := "A"
			if scenario == "wrong_strategy" {
				id = "B"
			}
			states := []AgentPaperStateInput{{ReleaseID: "daily-release", CycleID: cycle, State: "premarket_decision_accepted", Details: map[string]any{"action": "enter", "strategy_id": id, "strategy_version": "1.0.0"}, At: now}}
			if scenario != "cash" {
				states = append(states, AgentPaperStateInput{ReleaseID: "daily-release", CycleID: cycle, State: "agent_entry_reconciled", Details: map[string]any{"state": "filled", "external_verified": true}, At: now})
			}
			if scenario != "missing_exit" && scenario != "cash" {
				states = append(states, AgentPaperStateInput{ReleaseID: "daily-release", CycleID: cycle, State: "agent_exit_reconciled", Details: map[string]any{"state": "filled", "external_verified": true}, At: now})
			}
			for _, state := range states {
				if err := store.RecordAgentPaperState(ctx, state); err != nil {
					t.Fatal(err)
				}
			}
			fills := 2
			if scenario == "cash" {
				fills = 0
			}
			if err := store.RecordAgentPaperDayResult(ctx, AgentPaperDayResultInput{ReleaseID: "daily-release", CycleID: cycle, At: now, Result: agentpaper.DayResult{TradingDate: day, EndOfDayFlat: true, Reconciled: true, FillCount: fills}}); err != nil {
				t.Fatal(err)
			}
			err := store.VerifyDailyStrategyObservation(ctx, profile, now.Format(time.DateOnly))
			if (err == nil) != (scenario == "complete") {
				t.Fatalf("scenario %s: %v", scenario, err)
			}
		})
	}
}

func TestCanonicalObservationReaderCannotWriteOrCreateDatabase(t *testing.T) {
	store, _ := dailyStoreFixture(t)
	reader, err := OpenReadOnly(context.Background(), store.path)
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	if _, err = reader.db.Exec("DELETE FROM releases"); err == nil {
		t.Fatal("canonical observation reader obtained write authority")
	}
	missing := filepath.Join(t.TempDir(), "missing.sqlite3")
	if created, err := OpenReadOnly(context.Background(), missing); err == nil {
		created.Close()
		t.Fatal("read-only opener created a database")
	}
}
