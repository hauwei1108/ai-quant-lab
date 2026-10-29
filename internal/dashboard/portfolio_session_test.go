package dashboard

import (
	"context"
	"encoding/json"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

func TestPortfolioSessionReaderSharesRuntimeResultWithoutChangingState(t *testing.T) {
	ctx := context.Background()
	path := filepath.Join(t.TempDir(), "runtime.sqlite3")
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: path})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	start := time.Date(2026, 10, 13, 8, 20, 0, 0, taipei)
	now := time.Date(2026, 10, 13, 13, 46, 0, 0, taipei)
	release, sha := "portfolio-rehearsal-dashboard", strings.Repeat("a", 64)
	if err = store.InitializePortfolioRehearsalRelease(ctx, opsruntime.PortfolioRehearsalReleaseInput{ReleaseID: release, ContextPath: "workspace/context/test.json", ContextSHA256: sha, At: start}); err != nil {
		t.Fatal(err)
	}
	decision := agentpaper.Decision{SchemaVersion: 3, TradingDate: "2026-10-13", CycleID: "agent-paper-20261013", Phase: agentpaper.PhasePremarket, IssuedAt: start, ExpiresAt: start.Add(20 * time.Minute), Action: agentpaper.ActionCash, Simulation: true, LiveEffect: "none", Binding: agentpaper.InputBinding{OperationalReleaseID: release}}
	input := agentpaper.InputSnapshot{SchemaVersion: 3, TradingDate: decision.TradingDate, Phase: decision.Phase, OperationalReleaseID: release}
	decisionRaw, _ := json.Marshal(decision)
	inputRaw, _ := json.Marshal(input)
	if _, err = store.AcceptDailyDecision(ctx, release, decision, opsruntime.AcceptedDailyDecision{DecisionBytes: decisionRaw, InputBytes: inputRaw, ProposalBytes: []byte(`{"action":"cash","rationale":"PRIVATE_SECRET_SENTINEL"}`)}, start); err != nil {
		t.Fatal(err)
	}
	initial := multidaypaper.Ledger{}
	ledger, err := store.RecordPortfolioLedger(ctx, opsruntime.PortfolioLedgerUpdate{ReleaseID: release, CycleID: decision.CycleID, InitialState: &initial, Reason: "initial_reconciliation", SourceSHA256: sha, At: start})
	if err != nil {
		t.Fatal(err)
	}
	if _, err = store.RecordPortfolioLedger(ctx, opsruntime.PortfolioLedgerUpdate{ReleaseID: release, CycleID: decision.CycleID, ExpectedRevision: ledger.Revision, TradingDate: decision.TradingDate, SessionClosedAt: now.Add(-time.Minute), Reason: "completed_trading_date", SourceSHA256: sha, At: now}); err != nil {
		t.Fatal(err)
	}
	root, err := filepath.Abs("../..")
	if err != nil {
		t.Fatal(err)
	}
	calendar, err := tradingcalendar.Load(filepath.Join(root, "rules/calendars/taifex-2026.json"))
	if err != nil {
		t.Fatal(err)
	}
	query := opsruntime.PortfolioSessionQuery{TradingDate: decision.TradingDate, Session: "day", Now: now, Calendar: calendar, Binding: opsruntime.PortfolioReviewBinding{ReleaseID: release, ProgramSHA256: sha, Strategies: map[string]bool{"fixture@1": true}}}
	evidence, err := store.ObservePortfolioSession(ctx, query)
	if err != nil {
		t.Fatal(err)
	}
	expected := paperday.ObservePortfolioSession(now, evidence, nil)
	before, _ := store.Recover(ctx)
	reader, err := Open(ctx, Config{Mode: ModePaper, RuntimeDBPath: path, RepositoryRoot: root, Now: func() time.Time { return now }})
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	query.Now = now.AddDate(1, 0, 0)
	actual, err := reader.PortfolioSession(ctx, query, nil)
	if err != nil || !reflect.DeepEqual(actual, expected) || actual.Outcome != "unknown" || actual.FullCycleCompleted || actual.Evidence.DecisionReason != "selector_cash" {
		t.Fatalf("projection differs %+v %v", actual, err)
	}
	raw, _ := json.Marshal(actual)
	if strings.Contains(string(raw), "PRIVATE_SECRET_SENTINEL") {
		t.Fatal("private rationale projected")
	}
	after, _ := store.Recover(ctx)
	if after.EventCount != before.EventCount {
		t.Fatal("Dashboard mutated canonical state")
	}
	live, err := Open(ctx, Config{Mode: ModeLive, RuntimeDBPath: path, RepositoryRoot: root, Now: func() time.Time { return now }})
	if err != nil {
		t.Fatal(err)
	}
	defer live.Close()
	if _, err = live.PortfolioSession(ctx, query, nil); err == nil {
		t.Fatal("Paper-only observer accepted Live reader")
	}
}

func TestPortfolioSessionReaderResolvesNightAcrossWeekendMidnight(t *testing.T) {
	ctx := context.Background()
	path := filepath.Join(t.TempDir(), "runtime.sqlite3")
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: path})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	now := time.Date(2026, 10, 17, 0, 10, 0, 0, taipei)
	root, err := filepath.Abs("../..")
	if err != nil {
		t.Fatal(err)
	}
	calendar, err := tradingcalendar.Load(filepath.Join(root, "rules/calendars/taifex-2026.json"))
	if err != nil {
		t.Fatal(err)
	}
	reader, err := Open(ctx, Config{Mode: ModePaper, RuntimeDBPath: path, RepositoryRoot: root, Now: func() time.Time { return now }})
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	value, err := reader.PortfolioSession(ctx, opsruntime.PortfolioSessionQuery{Session: "night", Calendar: calendar, Binding: opsruntime.PortfolioReviewBinding{ReleaseID: "fixture", ProgramSHA256: strings.Repeat("a", 64), Strategies: map[string]bool{"night@1": true}}}, nil)
	if err != nil || value.Evidence.TradingDate != "2026-10-19" || value.Evidence.OpenAt.In(taipei).Format(time.DateOnly) != "2026-10-16" || value.Outcome != "unknown" || value.FullCycleCompleted {
		t.Fatalf("%+v %v", value, err)
	}
}
