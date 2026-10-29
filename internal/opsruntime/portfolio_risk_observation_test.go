package opsruntime

import (
	"bytes"
	"context"
	"encoding/json"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

func dayRiskObservationFixture(t *testing.T) (*Store, PortfolioSessionQuery, PortfolioRiskRejection) {
	t.Helper()
	store, at := dailyStoreFixture(t)
	decision, accepted := dailyAcceptedFixture(t, at)
	decision.Action = agentpaper.ActionEnter
	decision.Legs = []agentpaper.DecisionLeg{{Strategy: agentpaper.StrategyBinding{ID: "day", Version: "1"}, Side: agentpaper.SideBuy}}
	accepted.DecisionBytes, _ = json.Marshal(decision)
	accepted.ProposalBytes = []byte(`{"action":"select","strategy_id":"day","strategy_version":"1"}`)
	if _, err := store.AcceptDailyDecision(context.Background(), "daily-release", decision, accepted, at); err != nil {
		t.Fatal(err)
	}
	at = at.Add(47 * time.Minute)
	initial := multidaypaper.Ledger{}
	if _, err := store.RecordPortfolioLedger(context.Background(), PortfolioLedgerUpdate{ReleaseID: "daily-release", CycleID: decision.CycleID, Reason: "initial_reconciliation", InitialState: &initial, SourceSHA256: testSHA256, At: at}); err != nil {
		t.Fatal(err)
	}
	calendar, err := tradingcalendar.Load("../../rules/calendars/taifex-2026.json")
	if err != nil {
		t.Fatal(err)
	}
	q := PortfolioSessionQuery{TradingDate: decision.TradingDate, Session: "day", Now: at, Calendar: calendar, Binding: PortfolioReviewBinding{ReleaseID: "daily-release", ProgramSHA256: testSHA256, Strategies: map[string]bool{"day@1": true}}}
	v := PortfolioRiskRejection{SchemaVersion: 1, ReleaseID: q.Binding.ReleaseID, CycleID: decision.CycleID, TradingDate: q.TradingDate, Session: q.Session, ProgramSHA256: q.Binding.ProgramSHA256, StrategyID: "day", StrategyVersion: "1", Lane: "day", LedgerRevision: 1, EvidenceSHA256: digestBytes(accepted.DecisionBytes), ReasonCode: "daily_new_risk_blocked", State: "new_risk_blocked", ObservedAt: at}
	return store, q, v
}

func TestPortfolioRiskObservationIsAppendOnlyAndSeparateFromAgentState(t *testing.T) {
	store, q, v := dayRiskObservationFixture(t)
	ctx := context.Background()
	before, _ := store.Recover(ctx)
	if err := store.RecordPortfolioRiskRejection(ctx, v); err != nil {
		t.Fatal(err)
	}
	after, _ := store.Recover(ctx)
	ledger, _, err := store.PortfolioLedger(ctx)
	if err != nil || after.EventCount != before.EventCount+1 || !after.IntegrityVerified || ledger.Revision != 1 || ledger.Pending != nil {
		t.Fatal("Risk observation mutated authority", ledger, err)
	}
	states, err := store.AgentPaperStates(ctx, q.Binding.ReleaseID, q.TradingDate)
	if err != nil || len(states) != 0 {
		t.Fatal("Risk record contaminated generic Agent states", states, err)
	}
	closed := time.Date(2026, 9, 10, 13, 45, 0, 0, q.Now.Location())
	if _, err = store.RecordPortfolioLedger(ctx, PortfolioLedgerUpdate{ReleaseID: v.ReleaseID, CycleID: v.CycleID, ExpectedRevision: ledger.Revision, Reason: "completed_trading_date", SourceSHA256: v.ProgramSHA256, TradingDate: q.TradingDate, SessionClosedAt: closed, At: closed}); err != nil {
		t.Fatal(err)
	}
	q.Now = closed.Add(time.Minute)
	reader, err := OpenReadOnly(ctx, store.path)
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	observed, err := reader.ObservePortfolioSession(ctx, q)
	if err != nil || observed.SelectionAction != "enter" || observed.Risk == nil || observed.Risk.ReasonCode != v.ReasonCode || observed.Risk.Allowed || !observed.SessionClosed || !observed.SessionLaneFlat || observed.EntryFillCount != 0 || len(observed.Unknowns) != 0 {
		t.Fatal(observed, err)
	}
}

func TestPortfolioRiskObservationDoesNotGuessOrExposeForeignEvidence(t *testing.T) {
	for _, scenario := range []string{"missing", "program", "signal", "session", "future", "secret", "state", "revision"} {
		t.Run(scenario, func(t *testing.T) {
			store, q, v := dayRiskObservationFixture(t)
			switch scenario {
			case "program":
				v.ProgramSHA256 = strings.Repeat("b", 64)
			case "signal":
				v.EvidenceSHA256 = strings.Repeat("c", 64)
			case "session":
				v.Session = "night"
			case "future":
				v.ObservedAt = q.Now.Add(time.Minute)
			case "secret":
				v.ReasonCode = "PRIVATE_SECRET_SENTINEL"
			case "state":
				v.State = "PRIVATE_SECRET_SENTINEL"
			case "revision":
				v.LedgerRevision = 99
			}
			if scenario != "missing" {
				err := store.RecordPortfolioRiskRejection(context.Background(), v)
				invalid := scenario == "secret" || scenario == "state" || scenario == "revision"
				if (err != nil) != invalid {
					t.Fatal(scenario, err)
				}
			}
			value, err := store.ObservePortfolioSession(context.Background(), q)
			if err != nil || value.Risk != nil {
				t.Fatal("foreign denial projected", value, err)
			}
			raw, _ := json.Marshal(value)
			if bytes.Contains(raw, []byte("PRIVATE_SECRET_SENTINEL")) {
				t.Fatal("private diagnostic leaked")
			}
		})
	}
}

func TestPortfolioRiskObservationBindsNightAcrossMidnight(t *testing.T) {
	store, q, signal, evidence := portfolioObservationFixture(t)
	raw := bytes.ReplaceAll(evidence.EnvelopeBytes, []byte(`"raw_signal":"flat"`), []byte(`"raw_signal":"long"`))
	raw = bytes.ReplaceAll(raw, []byte(`"reference_warmup_cash"`), []byte(`"negative_shock_intraday_long_next_session"`))
	raw = bytes.ReplaceAll(raw, []byte(`"reference_ready":false`), []byte(`"reference_ready":true`))
	raw = bytes.ReplaceAll(raw, []byte(`"shock_triggered":false`), []byte(`"shock_triggered":true`))
	evidence, err := agentpaper.NewNightSignalEvidence(raw, agentpaper.NightSignalBinding{StrategyID: signal.StrategyID, StrategyVersion: signal.StrategyVersion, SignalDate: signal.SignalDate})
	if err != nil {
		t.Fatal(err)
	}
	signal.RawSignal, signal.SourceSHA256 = "long", evidence.EnvelopeSHA256
	ctx := context.Background()
	if err = store.RecordPortfolioNightSignalEvidence(ctx, signal, evidence); err != nil {
		t.Fatal(err)
	}
	v := PortfolioRiskRejection{SchemaVersion: 1, ReleaseID: q.Binding.ReleaseID, CycleID: "agent-paper-20260911", TradingDate: q.TradingDate, Session: "night", ProgramSHA256: q.Binding.ProgramSHA256, StrategyID: "night", StrategyVersion: "1", Lane: "day", LedgerRevision: 1, EvidenceSHA256: testSHA256, ReasonCode: "margin_exceeded", State: "normal", ObservedAt: q.Now}
	if err = store.RecordPortfolioRiskRejection(ctx, v); err != nil {
		t.Fatal(err)
	}
	for _, now := range []time.Time{q.Now, q.Now.Add(9 * time.Hour).UTC()} {
		q.Now = now
		value, err := store.ObservePortfolioSession(ctx, q)
		if err != nil || value.Risk == nil || value.Risk.ReasonCode != "margin_exceeded" || value.SelectionAction != "enter" {
			t.Fatal(value, err)
		}
	}
}
