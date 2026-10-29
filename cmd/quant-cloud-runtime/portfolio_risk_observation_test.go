package main

import (
	"bytes"
	"context"
	"database/sql"
	"encoding/json"
	"path/filepath"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/operationlog"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

func riskCLIResult(t *testing.T, f *lifecycleFixture, action string) map[string]any {
	t.Helper()
	raw, err := f.cliCommand(t, action).CombinedOutput()
	if err != nil {
		t.Fatalf("public CLI %s: %v %s", action, err, raw)
	}
	var result map[string]any
	for _, line := range bytes.Split(raw, []byte{'\n'}) {
		if len(line) > 0 && line[0] == '{' {
			if err := json.Unmarshal(line, &result); err != nil {
				t.Fatal(err)
			}
		}
	}
	if result == nil {
		t.Fatal("Runtime result missing")
	}
	return result
}

func TestPortfolioRiskRejectionCLI(t *testing.T) {
	t.Run("accepted_enter_denied", portfolioRiskRejectedEntry)
	t.Run("duplicate_after_fill", portfolioRiskRejectedDuplicate)
	t.Run("evidence_write_failure", portfolioRiskRejectionWriteFailure)
}

func observeRiskCLI(t *testing.T, f *lifecycleFixture) opsruntime.PortfolioSessionEvidence {
	t.Helper()
	program, err := loadActivePortfolioConfig(f.config)
	if err != nil {
		t.Fatal(err)
	}
	calendar, err := tradingcalendar.Load(filepath.Join(f.root, "rules/calendars/taifex-2026.json"))
	if err != nil {
		t.Fatal(err)
	}
	store, err := opsruntime.OpenReadOnly(context.Background(), f.config.DBPath)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	value, err := store.ObservePortfolioSession(context.Background(), opsruntime.PortfolioSessionQuery{TradingDate: f.config.TradingDate, Session: "day", Now: f.at, Calendar: calendar, Binding: opsruntime.PortfolioReviewBinding{ReleaseID: program.OperationalReleaseID, ProgramSHA256: program.SHA256(), Strategies: program.StrategyKeys()}})
	if err != nil {
		t.Fatal(err)
	}
	return value
}

func portfolioRiskRejectedEntry(t *testing.T) {
	f := newLifecycleFixture(t, agentpaperexecution.Buy)
	f.acceptEntry(t, agentpaperexecution.Buy)
	// The SDK reports an actual daily loss; the real existing Risk policy
	// decides whether new exposure is allowed. Risk itself is never stubbed.
	f.update(map[string]any{"realized": -12000})
	result := riskCLIResult(t, f, "open-daily")
	legs, _ := result["legs"].([]any)
	var leg map[string]any
	if len(legs) == 1 {
		leg, _ = legs[0].(map[string]any)
	}
	if result["status"] != "rejected" || leg["state"] != "rejected" || leg["risk_reason_code"] != "daily_new_risk_blocked" || leg["risk_state"] != "new_risk_blocked" || result["broker_order_created"] != false || result["transaction_authority"] != false || result["pending_order"] != false || f.submissions() != 0 {
		t.Fatalf("Risk rejection lost its exact terminal: %+v", result)
	}
	events, err := operationlog.Timeline(context.Background(), filepath.Join(f.root, "operation-log.sqlite3"), "paper", f.config.TradingDate)
	if err != nil {
		t.Fatal(err)
	}
	found := false
	for _, event := range events {
		if event.Stage == "risk.evaluate" && event.Status == "skipped" && event.Details["reason_code"] == "daily_new_risk_blocked" {
			found = true
		}
	}
	if !found {
		t.Fatal("Risk denial absent from actual Operation Log")
	}
	f.finish(t)
	evidence := observeRiskCLI(t, f)
	if evidence.Risk == nil || evidence.Risk.ReasonCode != "daily_new_risk_blocked" || evidence.SelectionAction != "enter" || !evidence.SessionClosed || !evidence.SessionLaneFlat || len(evidence.Unknowns) != 0 || f.submissions() != 0 {
		t.Fatal("EOD lost canonical denial", evidence)
	}
	host := &paperday.PortfolioHostObservation{CapturedAt: f.at, ReleaseID: evidence.ReleaseID, ProgramSHA256: evidence.ProgramSHA256, RequiredTimers: []string{"tick.timer"}, Timers: map[string]bool{"tick.timer": true}, RequiredServices: []string{"tick.service"}, Services: map[string]paperday.PortfolioServiceObservation{"tick.service": {ActiveState: "inactive", Result: "success", InvocationID: "isolated", TradingDate: evidence.TradingDate, Session: "day", ObservedAt: f.at, StartedAt: f.at, FinishedAt: f.at}}, PositionVerified: true, OrdersVerified: true, PositionObservedAt: f.at, LiveStopped: true}
	observed := paperday.ObservePortfolioSession(f.at, evidence, host)
	if observed.Outcome != "safe_risk_rejected" || observed.FullCycleCompleted {
		t.Fatal("denial became a completed trade", observed)
	}
}

func portfolioRiskRejectedDuplicate(t *testing.T) {
	f := newLifecycleFixture(t, agentpaperexecution.Buy)
	f.acceptEntry(t, agentpaperexecution.Buy)
	riskCLIResult(t, f, "open-daily")
	second := riskCLIResult(t, f, "open-daily")
	// The strategy already holds its lot: the repeat reports that lot and
	// never submits a second entry.
	legs, _ := second["legs"].([]any)
	var leg map[string]any
	if len(legs) == 1 {
		leg, _ = legs[0].(map[string]any)
	}
	if second["status"] != "opened" || leg["state"] != "held" || second["broker_order_created"] != false || f.submissions() != 1 {
		t.Fatal("duplicate open bypassed existing Risk", second)
	}
	f.finish(t)
	evidence := observeRiskCLI(t, f)
	if evidence.Risk != nil || !evidence.MatchedRoundTrip || evidence.EntryFillCount != 1 || evidence.ExitFillCount != 1 || f.submissions() != 2 {
		t.Fatal("later denial hid successful entry", evidence)
	}
}

func portfolioRiskRejectionWriteFailure(t *testing.T) {
	f := newLifecycleFixture(t, agentpaperexecution.Buy)
	f.acceptEntry(t, agentpaperexecution.Buy)
	f.update(map[string]any{"realized": -12000})
	// Fail only the new canonical observation append in the private database;
	// account reconciliation and the actual Risk evaluation still run.
	db, err := sql.Open("sqlite", f.config.DBPath)
	if err != nil {
		t.Fatal(err)
	}
	_, err = db.Exec(`CREATE TRIGGER reject_risk_observation BEFORE INSERT ON runtime_events WHEN NEW.event_type='paper.portfolio_risk_rejected' BEGIN SELECT RAISE(ABORT,'isolated_write_failure'); END`)
	_ = db.Close()
	if err != nil {
		t.Fatal(err)
	}
	f.cli(t, "open-daily", 1)
	if f.submissions() != 0 || f.ledger(t).Pending != nil {
		t.Fatal("evidence failure submitted risk")
	}
}
