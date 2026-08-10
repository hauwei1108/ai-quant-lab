package opsruntimetest

import (
	"context"
	"database/sql"
	"encoding/json"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
	"github.com/hauwei1108/ai-quant-lab/internal/paperruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/policylease"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
)

func TestPaperCycleSQLiteIsAppendOnlyReplayableAndComplete(t *testing.T) {
	dbPath := t.TempDir() + "/paper-cycle.sqlite3"
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	journal, err := opsruntime.NewLocalPaperJournal(store, "sqlite-paper-cycle")
	if err != nil {
		t.Fatal(err)
	}
	cycle, err := paperruntime.NewPaperCycle(journal)
	if err != nil {
		t.Fatal(err)
	}
	request := sqlitePaperRequest(t, "sqlite-paper-cycle")
	first, err := cycle.Run(context.Background(), request)
	if err != nil {
		t.Fatal(err)
	}
	second, err := cycle.Run(context.Background(), request)
	if err != nil {
		t.Fatal(err)
	}
	if first.SQLiteEvidence.SHA256 == "" || second.SQLiteEvidence.SHA256 != first.SQLiteEvidence.SHA256 || !second.SQLiteEvidence.Replayed {
		t.Fatalf("first=%#v second=%#v", first.SQLiteEvidence, second.SQLiteEvidence)
	}
	evidence, err := store.PaperCycleEvidence(context.Background(), request.CycleID)
	if err != nil {
		t.Fatal(err)
	}
	if evidence.BrokerEventCount != 6 || evidence.FinalPosition != 0 || !evidence.FinalReconciled || evidence.Runtime.Target != 1 || evidence.Review.ExecutionIntegrity != runtime.PaperReviewPassed || evidence.Review.EdgeQualification != runtime.PaperEdgeUnknown {
		t.Fatalf("evidence=%#v", evidence)
	}
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	if _, err = db.Exec("UPDATE runtime_events SET payload_json='{}' WHERE event_type='paper.cycle'"); err == nil {
		t.Fatal("append-only paper evidence accepted update")
	}
}

type sqlitePaperMarket struct{}

func (sqlitePaperMarket) Snapshot(context.Context, policylease.Lease) (runtime.MarketFrame, error) {
	return runtime.MarketFrame{FrameID: "controlled-day", Session: "day"}, nil
}

type sqlitePaperSignals struct{}

func (sqlitePaperSignals) Calculate(context.Context, runtime.MarketFrame, []policylease.StrategyAllocation) ([]runtime.StrategySignal, error) {
	return []runtime.StrategySignal{{StrategyID: "controlled", StrategyVersion: "1", Direction: 1}}, nil
}

func sqlitePaperRequest(t *testing.T, cycleID string) paperruntime.PaperCycleRequest {
	t.Helper()
	evidence, err := paperrisk.NewEvidenceIdentity("risk_decision", "memory://controlled-risk", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
	if err != nil {
		t.Fatal(err)
	}
	lease, err := json.Marshal(map[string]any{"schema_version": 1, "lease_id": "controlled-lease", "lease_version": "1", "issued_at": "2026-08-11T08:00:00+08:00", "expires_at": "2026-08-11T14:00:00+08:00", "session": "day", "strategy_allocations": []map[string]any{{"strategy_id": "controlled", "strategy_version": "1", "weight_bps": 10000}}, "risk_budget": map[string]any{"max_contracts": 1}, "no_trade": false, "invalidation_conditions": []map[string]any{{"code": "controlled", "description": "test"}}})
	if err != nil {
		t.Fatal(err)
	}
	at := time.Date(2026, 8, 11, 9, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	exitAt := time.Date(2026, 8, 11, 13, 45, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	entry := paperbroker.TMFMarketSummary{EvidenceID: "controlled-entry", Session: paperbroker.TMFSessionDay, ObservedAt: at, Open: 45_000, Low: 44_900, High: 45_100, Close: 45_000, Completed: true}
	exit := paperbroker.TMFMarketSummary{EvidenceID: "controlled-exit", Session: paperbroker.TMFSessionDay, ObservedAt: exitAt, Open: 45_020, Low: 44_900, High: 45_100, Close: 45_020, Completed: true}
	identity := paperrisk.TMFProposalIdentity{TaskID: paperrisk.TMFTaskID(cycleID), Mode: "paper", Product: "TMF", StrategyID: "controlled", StrategyVersion: "1", StrategyStatus: "experimental_paper"}
	risk := paperrisk.TMFPolicy13Request{Context: identity, Proposal: identity, Snapshot: paperrisk.TMFAccountSnapshot{SourceTool: "broker", Verified: true, AsOf: at.Add(-time.Minute), EquityTWD: 200_000, AccountHighWaterTWD: 200_000, AvailableMarginTWD: 200_000}, Order: paperrisk.TMFOrder{Session: paperrisk.TMFTradingSessionDay, Quantity: 1, Side: paperrisk.OrderSideBuy, PositionEffect: paperrisk.PositionEffectOpen, PlannedLossTWD: 4_000, EntryPriceTWD: 45_000, ProtectiveStopTWD: 44_608, PointValueTWD: 10, CostsTWD: 80, EstimatedMarginTWD: 31_800}, EvaluatedAt: at, Evidence: evidence}
	return paperruntime.PaperCycleRequest{CycleID: cycleID, At: at, LeaseJSON: lease, Market: sqlitePaperMarket{}, Signals: sqlitePaperSignals{}, Risk: risk, EntryMarket: entry, ExitMarket: exit, ProtectiveStopTWD: 44_608}
}
