package dashboard

import (
	"context"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/operationlog"
)

// TestHistoricalDayListsEveryStrategyJudgment: the day route lists the date's
// paper.strategy_judgment rows in record order with their fixed tokens, and
// only that date's rows; a row of another stage or without a strategy is not a
// judgment. A day without rows carries an empty list, not a missing field.
func TestHistoricalDayListsEveryStrategyJudgment(t *testing.T) {
	runtimeDB := newCanonicalRuntimeDB(t)
	insertRuntimeAuditRecords(t, runtimeDB, validAuditRecords(t))
	operationDB := t.TempDir() + "/operation.sqlite3"
	writeOperationFixture(t, operationDB, "paper")
	premarket, err := operationlog.StrategyJudgment{TradingDate: "2026-08-26", StrategyID: "tmf-sector-relative-strength", StrategyVersion: "1.2.0", Lane: "day", Phase: "premarket", RawSignal: "flat", EffectiveSignal: "flat", Reason: "signal_not_triggered", Source: "runtime_intent"}.Event(time.Date(2026, 8, 26, 8, 15, 20, 0, taipei))
	if err != nil {
		t.Fatal(err)
	}
	fallback, err := operationlog.StrategyJudgment{TradingDate: "2026-08-26", StrategyID: "tmf-night-price-shock", StrategyVersion: "1.0.0", Lane: "day", Phase: "premarket", Reason: "not_evaluated", FallbackReason: "accept_selection_failed", Source: "fallback"}.Event(time.Date(2026, 8, 26, 8, 15, 21, 0, taipei))
	if err != nil {
		t.Fatal(err)
	}
	entry, err := operationlog.StrategyJudgment{TradingDate: "2026-08-26", StrategyID: "tmf-channel-breakout-long", StrategyVersion: "1.1.0", Lane: "multi_day", Phase: "entry", RawSignal: "long", EffectiveSignal: "long", Entered: true, Reason: "entry_filled", Source: "host_work"}.Event(time.Date(2026, 8, 26, 8, 47, 3, 0, taipei))
	if err != nil {
		t.Fatal(err)
	}
	otherDay, err := operationlog.StrategyJudgment{TradingDate: "2026-08-27", StrategyID: "tmf-channel-breakout-long", StrategyVersion: "1.1.0", Lane: "multi_day", Phase: "entry", RawSignal: "flat", EffectiveSignal: "flat", Reason: "signal_not_triggered", Source: "host_work"}.Event(time.Date(2026, 8, 27, 8, 47, 3, 0, taipei))
	if err != nil {
		t.Fatal(err)
	}
	appendOperationEvents(t, operationDB, premarket, fallback, entry, otherDay,
		operationlog.Event{Mode: "paper", TradingDate: "2026-08-26", CycleID: "agent-paper-20260826", Component: "decision", Stage: "agent.decision", Status: "succeeded", OccurredAt: time.Date(2026, 8, 26, 8, 14, 0, 0, taipei), Details: map[string]any{"strategy_id": "price-shock", "strategy_version": "1.0.0"}},
		operationlog.Event{Mode: "paper", TradingDate: "2026-08-26", CycleID: "agent-paper-20260826", Component: "decision", Stage: operationlog.StrategyJudgmentStage, Status: "succeeded", OccurredAt: time.Date(2026, 8, 26, 8, 15, 22, 0, taipei), Details: map[string]any{"lane": "day", "phase": "premarket", "reason": "signal_not_triggered"}},
	)

	reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: runtimeDB, OperationLogDBPath: operationDB, RepositoryRoot: calendarRoot(t), Now: fixedNow})
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()

	day, err := reader.HistoricalDay(context.Background(), "2026-08-26")
	if err != nil {
		t.Fatal(err)
	}
	if len(day.Judgments) != 3 {
		t.Fatalf("judgments=%+v", day.Judgments)
	}
	first, second, third := day.Judgments[0], day.Judgments[1], day.Judgments[2]
	if first.StrategyID != "tmf-sector-relative-strength" || first.StrategyVersion != "1.2.0" || first.Lane != "day" || first.Phase != "premarket" || first.RawSignal != "flat" || first.EffectiveSignal != "flat" || first.Entered || first.Reason != "signal_not_triggered" || first.Source != "runtime_intent" || first.FallbackReason != "" || !first.At.Equal(time.Date(2026, 8, 26, 8, 15, 20, 0, taipei)) {
		t.Fatalf("premarket=%+v", first)
	}
	if second.StrategyID != "tmf-night-price-shock" || second.Reason != "not_evaluated" || second.Source != "fallback" || second.FallbackReason != "accept_selection_failed" || second.RawSignal != "" || second.EffectiveSignal != "" || second.Entered {
		t.Fatalf("fallback=%+v", second)
	}
	if third.StrategyID != "tmf-channel-breakout-long" || third.Lane != "multi_day" || third.Phase != "entry" || !third.Entered || third.Reason != "entry_filled" || third.Source != "host_work" || third.EffectiveSignal != "long" {
		t.Fatalf("entry=%+v", third)
	}

	other, err := reader.HistoricalDay(context.Background(), "2026-08-27")
	if err != nil {
		t.Fatal(err)
	}
	if len(other.Judgments) != 1 || other.Judgments[0].Reason != "signal_not_triggered" || other.Judgments[0].Entered {
		t.Fatalf("other day judgments=%+v", other.Judgments)
	}
	empty, err := reader.HistoricalDay(context.Background(), "2026-08-28")
	if err != nil {
		t.Fatal(err)
	}
	if empty.Judgments == nil || len(empty.Judgments) != 0 {
		t.Fatalf("empty day judgments=%#v", empty.Judgments)
	}
}
