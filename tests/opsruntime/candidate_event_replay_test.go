package opsruntimetest

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
	"github.com/hauwei1108/ai-quant-lab/internal/paperruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/policylease"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"

	_ "modernc.org/sqlite"
)

func TestCandidateEventAppendIsAtomicIdempotentAndProjectsVerifiedChain(t *testing.T) {
	store, cycle, base := newStoreCycle(t, "candidate-events", "2026-08-10")
	defer store.Close()

	cash := opsruntime.CandidatePortfolioCashInput{Identity: "day-cash", CycleID: cycle.CycleID, Session: opsruntime.CandidateSessionDay, At: base}
	if replayed, err := store.AppendCandidatePortfolioCash(context.Background(), cash); err != nil || replayed {
		t.Fatalf("first cash replayed=%v err=%v", replayed, err)
	}
	if replayed, err := store.AppendCandidatePortfolioCash(context.Background(), cash); err != nil || !replayed {
		t.Fatalf("cash replayed=%v err=%v", replayed, err)
	}
	conflict := cash
	conflict.Session = opsruntime.CandidateSessionNight
	if _, err := store.AppendCandidatePortfolioCash(context.Background(), conflict); !errors.Is(err, opsruntime.ErrConflict) {
		t.Fatalf("same identity different content err=%v", err)
	}
	if _, err := store.AppendCandidateRuntimeTerminal(context.Background(), opsruntime.CandidateRuntimeTerminalInput{Identity: "day-terminal", CycleID: cycle.CycleID, Session: opsruntime.CandidateSessionDay, Outcome: opsruntime.CandidateOutcomeCash, At: base.Add(time.Second)}); err != nil {
		t.Fatal(err)
	}

	projection, err := store.CandidateProjection(context.Background(), opsruntime.CandidateProjectionInput{CycleID: cycle.CycleID, Session: opsruntime.CandidateSessionDay})
	if err != nil {
		t.Fatal(err)
	}
	if projection.Session != opsruntime.CandidateSessionDay || !projection.Terminal || projection.Outcome != opsruntime.CandidateOutcomeCash || projection.BrokerEventCount != 0 || projection.Position != 0 {
		t.Fatalf("projection=%#v", projection)
	}

	// Recovery confirms that every committed event has a pending outbox record; no raw SQL is exposed by production code.
	recovery, err := store.Recover(context.Background())
	if err != nil || !recovery.IntegrityVerified || recovery.EventCount != recovery.PendingArtifacts {
		t.Fatalf("recovery=%#v err=%v", recovery, err)
	}
}

func TestCandidateCallerCashAndRiskRejectedCreateZeroBrokerEventProjections(t *testing.T) {
	store, cycle, base := newStoreCycle(t, "candidate-caller-events", "2026-08-10")
	defer store.Close()

	for _, scenario := range []struct {
		name    string
		session opsruntime.CandidateSession
		cash    bool
	}{
		{name: "day cash", session: opsruntime.CandidateSessionDay, cash: true},
		{name: "night risk rejected", session: opsruntime.CandidateSessionNight},
	} {
		t.Run(scenario.name, func(t *testing.T) {
			result, calls, ledger := runJournaledCandidate(t, store, cycle.CycleID, scenario.session, scenario.cash)
			if calls.Execution != 0 {
				t.Fatalf("execution calls=%#v", calls)
			}
			snapshot, err := ledger.Snapshot(context.Background(), paperbroker.SnapshotRequest{CycleID: cycle.CycleID, At: base})
			if err != nil || snapshot.Position() != 0 {
				t.Fatalf("position snapshot=%#v err=%v", snapshot, err)
			}
			if scenario.cash {
				if result.Outcome != "no_trade" {
					t.Fatalf("cash result=%#v", result)
				}
			} else {
				if result.Outcome != "risk_rejected" || result.Target == 0 {
					t.Fatalf("risk result=%#v", result)
				}
			}
			projection, err := store.CandidateProjection(context.Background(), opsruntime.CandidateProjectionInput{CycleID: cycle.CycleID, Session: scenario.session})
			if err != nil || !projection.Terminal || projection.BrokerEventCount != 0 || projection.Position != 0 {
				t.Fatalf("projection=%#v err=%v", projection, err)
			}
			beforeReplay, err := store.Recover(context.Background())
			if err != nil {
				t.Fatal(err)
			}
			replayedResult, replayedCalls, _ := runJournaledCandidate(t, store, cycle.CycleID, scenario.session, scenario.cash)
			afterReplay, err := store.Recover(context.Background())
			if err != nil {
				t.Fatal(err)
			}
			if replayedResult.Outcome != result.Outcome || replayedCalls.Execution != 0 || afterReplay.EventCount != beforeReplay.EventCount || afterReplay.PendingArtifacts != beforeReplay.PendingArtifacts {
				t.Fatalf("Journaled Caller replay 不具冪等性：before=%#v after=%#v result=%#v calls=%#v", beforeReplay, afterReplay, replayedResult, replayedCalls)
			}
		})
	}
}

func TestCandidateReadinessStaysFalseAfterDayNightCrossMidnightTerminalCoverage(t *testing.T) {
	store, cycle, base := newStoreCycle(t, "candidate-readiness", "2026-08-10")
	defer store.Close()
	// cross_midnight 在本 Batch 只代表 Runtime coverage；Broker Policy 映射保留給 phase_3a2b2。
	for _, session := range []opsruntime.CandidateSession{opsruntime.CandidateSessionDay, opsruntime.CandidateSessionNight, opsruntime.CandidateSessionCrossMidnight} {
		result, calls, ledger := runJournaledCandidate(t, store, cycle.CycleID, session, true)
		if result.Outcome != "no_trade" || calls.Execution != 0 {
			t.Fatalf("%s result=%#v calls=%#v", session, result, calls)
		}
		snapshot, err := ledger.Snapshot(context.Background(), paperbroker.SnapshotRequest{CycleID: cycle.CycleID, At: base})
		if err != nil || snapshot.Position() != 0 {
			t.Fatalf("%s position=%#v err=%v", session, snapshot, err)
		}
	}
	readiness, err := store.CandidateReadiness(context.Background(), opsruntime.CandidateReadinessInput{CycleID: cycle.CycleID})
	if err != nil {
		t.Fatal(err)
	}
	if readiness.Ready || readiness.ReasonCode != "operational_qa_required" || !readiness.AllSessionsTerminal {
		t.Fatalf("readiness=%#v", readiness)
	}
}

func TestJournaledCandidateCallerFailsClosedWhenJournalUnavailable(t *testing.T) {
	store, cycle, _ := newStoreCycle(t, "candidate-journal-failure", "2026-08-10")
	journaled, err := paperruntime.NewJournaledCandidateCaller(store)
	if err != nil {
		t.Fatal(err)
	}
	if err = store.Close(); err != nil {
		t.Fatal(err)
	}
	request, ledger := journaledCandidateRequest(t, cycle.CycleID, opsruntime.CandidateSessionDay, true)
	result, calls, err := journaled.Run(context.Background(), request)
	if err == nil || !result.GovernancePending || calls.Execution != 0 {
		t.Fatalf("result=%#v calls=%#v err=%v", result, calls, err)
	}
	snapshot, snapshotErr := ledger.Snapshot(context.Background(), paperbroker.SnapshotRequest{CycleID: cycle.CycleID, At: request.At})
	if snapshotErr != nil || snapshot.Position() != 0 {
		t.Fatalf("position=%#v err=%v", snapshot, snapshotErr)
	}
}

func TestCandidateTransitionsRejectInvalidOrderWithoutPollutingChain(t *testing.T) {
	store, cycle, base := newStoreCycle(t, "candidate-transitions", "2026-08-10")
	defer store.Close()

	if _, err := store.CandidateProjection(context.Background(), opsruntime.CandidateProjectionInput{CycleID: cycle.CycleID, Session: opsruntime.CandidateSessionDay}); !errors.Is(err, opsruntime.ErrCandidateSessionIncomplete) {
		t.Fatalf("missing terminal error=%v", err)
	}
	readiness, err := store.CandidateReadiness(context.Background(), opsruntime.CandidateReadinessInput{CycleID: cycle.CycleID})
	if err != nil || readiness.Ready || readiness.ReasonCode != "session_coverage_incomplete" {
		t.Fatalf("readiness=%#v err=%v", readiness, err)
	}

	cashAt := base.Add(time.Minute)
	cash := opsruntime.CandidatePortfolioCashInput{Identity: "day-cash", CycleID: cycle.CycleID, Session: opsruntime.CandidateSessionDay, At: cashAt}
	if _, err = store.AppendCandidatePortfolioCash(context.Background(), cash); err != nil {
		t.Fatal(err)
	}
	beforeInvalid, err := store.Recover(context.Background())
	if err != nil || !beforeInvalid.IntegrityVerified {
		t.Fatalf("before invalid=%#v err=%v", beforeInvalid, err)
	}

	invalid := []struct {
		name string
		call func() error
	}{
		{"orphan terminal", func() error {
			_, err := store.AppendCandidateRuntimeTerminal(context.Background(), opsruntime.CandidateRuntimeTerminalInput{Identity: "night-terminal", CycleID: cycle.CycleID, Session: opsruntime.CandidateSessionNight, Outcome: opsruntime.CandidateOutcomeCash, At: cashAt})
			return err
		}},
		{"outcome mismatch", func() error {
			_, err := store.AppendCandidateRuntimeTerminal(context.Background(), opsruntime.CandidateRuntimeTerminalInput{Identity: "day-terminal-mismatch", CycleID: cycle.CycleID, Session: opsruntime.CandidateSessionDay, Outcome: opsruntime.CandidateOutcomeRiskRejected, At: cashAt.Add(time.Second)})
			return err
		}},
		{"backdated terminal", func() error {
			_, err := store.AppendCandidateRuntimeTerminal(context.Background(), opsruntime.CandidateRuntimeTerminalInput{Identity: "day-terminal-backdated", CycleID: cycle.CycleID, Session: opsruntime.CandidateSessionDay, Outcome: opsruntime.CandidateOutcomeCash, At: cashAt.Add(-time.Second)})
			return err
		}},
	}
	for _, scenario := range invalid {
		t.Run(scenario.name, func(t *testing.T) {
			if err := scenario.call(); !errors.Is(err, opsruntime.ErrConflict) {
				t.Fatalf("error=%v", err)
			}
			recovery, recoverErr := store.Recover(context.Background())
			if recoverErr != nil || !recovery.IntegrityVerified || recovery.EventCount != beforeInvalid.EventCount || recovery.PendingArtifacts != beforeInvalid.PendingArtifacts {
				t.Fatalf("recovery=%#v err=%v", recovery, recoverErr)
			}
		})
	}

	terminal := opsruntime.CandidateRuntimeTerminalInput{Identity: "day-terminal", CycleID: cycle.CycleID, Session: opsruntime.CandidateSessionDay, Outcome: opsruntime.CandidateOutcomeCash, At: cashAt.Add(time.Second)}
	if _, err = store.AppendCandidateRuntimeTerminal(context.Background(), terminal); err != nil {
		t.Fatal(err)
	}
	if replayed, err := store.AppendCandidatePortfolioCash(context.Background(), cash); err != nil || !replayed {
		t.Fatalf("exact replay after terminal replayed=%v err=%v", replayed, err)
	}
	if _, err = store.AppendCandidateRiskRejected(context.Background(), opsruntime.CandidateRiskRejectedInput{Identity: "day-risk-after-terminal", CycleID: cycle.CycleID, Session: opsruntime.CandidateSessionDay, At: terminal.At.Add(time.Second)}); !errors.Is(err, opsruntime.ErrConflict) {
		t.Fatalf("event after terminal error=%v", err)
	}
	projection, err := store.CandidateProjection(context.Background(), opsruntime.CandidateProjectionInput{CycleID: cycle.CycleID, Session: opsruntime.CandidateSessionDay})
	if err != nil || !projection.Terminal || projection.Outcome != opsruntime.CandidateOutcomeCash {
		t.Fatalf("projection=%#v err=%v", projection, err)
	}
	final, err := store.Recover(context.Background())
	if err != nil || !final.IntegrityVerified || final.EventCount != beforeInvalid.EventCount+1 || final.PendingArtifacts != beforeInvalid.PendingArtifacts+1 {
		t.Fatalf("final=%#v err=%v", final, err)
	}
}

func TestCandidateOutboxUsesRuntimeEnvelopeAndRejectsTamperedReplay(t *testing.T) {
	dbPath := filepath.Join(t.TempDir(), "candidate-outbox.db")
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	seedEligibleRelease(t, dbPath, "candidate-outbox")
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	timestamp := "2026-08-10T09:00:00+08:00"
	if _, err = db.Exec(`INSERT INTO cycles(cycle_id,release_id,trading_date,state,runtime_mode,required_sessions_json,canary_eligible,created_at,updated_at) VALUES(?,?,?,'running','rehearsal','["day","night","cross_midnight"]',0,?,?)`, "candidate-outbox:2026-08-10", "candidate-outbox", "2026-08-10", timestamp, timestamp); err != nil {
		db.Close()
		t.Fatal(err)
	}
	if err = db.Close(); err != nil {
		t.Fatal(err)
	}
	input := opsruntime.CandidatePortfolioCashInput{Identity: "outbox-cash", CycleID: "candidate-outbox:2026-08-10", Session: opsruntime.CandidateSessionDay, At: at(timestamp)}
	if _, err = store.AppendCandidatePortfolioCash(context.Background(), input); err != nil {
		t.Fatal(err)
	}
	db, err = sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	var eventID, artifactKind, idempotencyKey, status, payloadJSON string
	if err = db.QueryRow(`SELECT event_id,artifact_kind,idempotency_key,status,payload_json FROM artifact_outbox`).Scan(&eventID, &artifactKind, &idempotencyKey, &status, &payloadJSON); err != nil {
		t.Fatal(err)
	}
	var envelope map[string]any
	if err = json.Unmarshal([]byte(payloadJSON), &envelope); err != nil {
		t.Fatal(err)
	}
	if envelope["runtime_event_schema_version"] != float64(1) || envelope["schedule_id"] != nil || envelope["previous_event_hash"] != nil || envelope["event_id"] != eventID || artifactKind != "runtime_event" || status != "pending" || idempotencyKey != "candidate_event:"+eventID {
		t.Fatalf("envelope=%#v artifact=%s status=%s key=%s", envelope, artifactKind, status, idempotencyKey)
	}
	if _, err = db.Exec(`UPDATE artifact_outbox SET status='exported',artifact_path='memory://candidate/outbox',artifact_sha256=? WHERE event_id=?`, strings.Repeat("a", 64), eventID); err != nil {
		t.Fatal(err)
	}
	if replayed, replayErr := store.AppendCandidatePortfolioCash(context.Background(), input); replayErr != nil || !replayed {
		t.Fatalf("exported outbox replayed=%v err=%v", replayed, replayErr)
	}
	if _, err = db.Exec(`UPDATE artifact_outbox SET payload_json='{"tampered":true}' WHERE event_id=?`, eventID); err != nil {
		t.Fatal(err)
	}
	if _, err = store.AppendCandidatePortfolioCash(context.Background(), input); !errors.Is(err, opsruntime.ErrConflict) {
		t.Fatalf("tampered replay error=%v", err)
	}
	recovery, err := store.Recover(context.Background())
	if err != nil || !recovery.IntegrityVerified {
		t.Fatalf("recovery=%#v err=%v", recovery, err)
	}
}

func runJournaledCandidate(t *testing.T, store *opsruntime.Store, cycleID string, session opsruntime.CandidateSession, cash bool) (runtime.RunResult, runtime.CandidatePortCalls, *paperbroker.LocalLedger) {
	t.Helper()
	journaled, err := paperruntime.NewJournaledCandidateCaller(store)
	if err != nil {
		t.Fatal(err)
	}
	request, ledger := journaledCandidateRequest(t, cycleID, session, cash)
	result, calls, err := journaled.Run(context.Background(), request)
	if err != nil {
		t.Fatal(err)
	}
	return result, calls, ledger
}

func journaledCandidateRequest(t *testing.T, cycleID string, session opsruntime.CandidateSession, cash bool) (paperruntime.CandidateRequest, *paperbroker.LocalLedger) {
	t.Helper()
	ledger := paperbroker.NewLocalLedger()
	decisionEvidence, err := paperrisk.NewEvidenceIdentity("risk_decision", "memory://candidate/risk", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
	if err != nil {
		t.Fatal(err)
	}
	decision, err := paperrisk.Evaluate(context.Background(), paperrisk.Request{Context: "context", Policy: "policy", Snapshot: "snapshot", AutomationGate: "gate", SessionEvidence: "session", DecisionEvidence: decisionEvidence, Approved: true, ReasonCode: "approved"})
	if err != nil {
		t.Fatal(err)
	}
	return paperruntime.CandidateRequest{CycleID: cycleID, At: at("2026-08-10T09:00:00+08:00"), LeaseJSON: candidateLease(t, session.String(), cash), EvidencePath: "candidate-" + session.String() + ".json", Market: candidateMarket{session: session.String()}, Signals: candidateSignals{}, Decision: decision, Ledger: ledger, Evidence: runtime.NewMemoryEvidencePublisher()}, ledger
}

type candidateMarket struct{ session string }

func (m candidateMarket) Snapshot(context.Context, policylease.Lease) (runtime.MarketFrame, error) {
	return runtime.MarketFrame{FrameID: "candidate-frame", Session: m.session}, nil
}

type candidateSignals struct{}

func (candidateSignals) Calculate(context.Context, runtime.MarketFrame, []policylease.StrategyAllocation) ([]runtime.StrategySignal, error) {
	return []runtime.StrategySignal{{StrategyID: "candidate", StrategyVersion: "1", Direction: 1}}, nil
}

func candidateLease(t *testing.T, session string, cash bool) []byte {
	t.Helper()
	allocations, maxContracts := []map[string]any{{"strategy_id": "candidate", "strategy_version": "1", "weight_bps": 10000}}, 1
	if cash {
		allocations, maxContracts = []map[string]any{}, 0
	}
	value := map[string]any{"schema_version": 1, "lease_id": "candidate-" + session, "lease_version": "1", "issued_at": "2026-08-10T00:00:00+08:00", "expires_at": "2026-08-11T00:00:00+08:00", "session": session, "strategy_allocations": allocations, "risk_budget": map[string]any{"max_contracts": maxContracts}, "no_trade": cash, "invalidation_conditions": []map[string]any{{"code": "always", "description": "test"}}}
	encoded, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}
	return encoded
}
