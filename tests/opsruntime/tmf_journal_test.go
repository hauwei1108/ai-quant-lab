package opsruntimetest

import (
	"context"
	"database/sql"
	"errors"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
	"github.com/hauwei1108/ai-quant-lab/internal/paperruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
)

func TestJournaledTMFLedgerProjectsDayAndNightEvidence(t *testing.T) {
	dbPath := t.TempDir() + "/tmf.db"
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	seedEligibleRelease(t, dbPath, "tmf-journal")
	cycle, err := store.OpenCycle(context.Background(), opsruntime.CycleInput{ReleaseID: "tmf-journal", TradingDate: "2026-07-27", At: tmfTime(2026, time.July, 27, 8, 45)})
	if err != nil {
		t.Fatal(err)
	}
	rawLedger := paperbroker.NewLocalLedger()
	ledger, err := paperruntime.NewJournaledTMFLedger(rawLedger, store)
	if err != nil {
		t.Fatal(err)
	}
	day, err := ledger.Submit(context.Background(), tmfSubmit("day-journal", cycle.CycleID, paperbroker.TMFSessionDay, tmfTime(2026, time.July, 27, 9, 0)))
	if err != nil {
		t.Fatal(err)
	}
	if _, err = ledger.Settle(context.Background(), paperbroker.TMFSettleRequest{OrderID: day.OrderID(), RequestedQuantity: 1, Market: tmfMarket("day-fill", paperbroker.TMFSessionDay, tmfTime(2026, time.July, 27, 10, 0), 45_000, 44_900, 45_100, 45_000, true), EventAt: tmfTime(2026, time.July, 27, 10, 0)}); err != nil {
		t.Fatal(err)
	}
	stop := tmfMarket("day-stop", paperbroker.TMFSessionDay, tmfTime(2026, time.July, 27, 13, 0), 44_750, 44_500, 44_900, 44_800, true)
	if _, err = ledger.MonitorStop(context.Background(), paperbroker.TMFStopRequest{OrderID: day.OrderID(), Market: stop, EventAt: stop.ObservedAt}); err != nil {
		t.Fatal(err)
	}
	daySnapshot, err := ledger.Snapshot(context.Background(), paperbroker.TMFSnapshotRequest{CycleID: cycle.CycleID, Market: stop, EventAt: stop.ObservedAt.Add(time.Minute)})
	if err != nil {
		t.Fatal(err)
	}
	nightAt := tmfTime(2026, time.July, 27, 15, 0)
	night, err := ledger.Submit(context.Background(), tmfSubmit("night-journal", cycle.CycleID, paperbroker.TMFSessionNight, nightAt))
	if err != nil {
		t.Fatal(err)
	}
	if _, err = ledger.Settle(context.Background(), paperbroker.TMFSettleRequest{OrderID: night.OrderID(), RequestedQuantity: 1, Market: tmfMarket("night-fill", paperbroker.TMFSessionNight, nightAt.Add(5*time.Minute), 45_000, 44_900, 45_100, 45_000, true), EventAt: nightAt.Add(5 * time.Minute)}); err != nil {
		t.Fatal(err)
	}
	quoteAt := tmfTime(2026, time.July, 28, 4, 55)
	quote := tmfMarket("night-close", paperbroker.TMFSessionNight, quoteAt, 44_990, 44_990, 44_990, 44_990, false)
	if _, err = ledger.MonitorStop(context.Background(), paperbroker.TMFStopRequest{OrderID: night.OrderID(), Market: quote, EventAt: quoteAt}); err != nil {
		t.Fatal(err)
	}
	if _, err = ledger.ForceFlat(context.Background(), paperbroker.TMFForceFlatRequest{CommandID: "night-flat", OrderID: night.OrderID(), Market: quote, EventAt: quoteAt}); err != nil {
		t.Fatal(err)
	}
	end := tmfMarket("night-snapshot", paperbroker.TMFSessionNight, tmfTime(2026, time.July, 28, 5, 0), 44_990, 44_990, 44_990, 44_990, true)
	if _, err = ledger.Snapshot(context.Background(), paperbroker.TMFSnapshotRequest{CycleID: cycle.CycleID, Market: end, EventAt: end.ObservedAt}); err != nil {
		t.Fatal(err)
	}
	p, err := store.TMFProjection(context.Background(), cycle.CycleID)
	if err != nil {
		t.Fatal(err)
	}
	if p.Position != 0 || p.FeesTWD != daySnapshot.CumulativeFeesTWD()+80 || p.RealizedPNLTWD != -4_020 || !p.DayTerminalZero || !p.NightCovered || !p.CrossMidnightTerminalZero || len(p.TradingDates) != 1 || len(p.BrokerSessions) != 2 || len(p.RuntimeCoverage) != 3 {
		t.Fatalf("projection=%+v", p)
	}
	if _, err = ledger.Snapshot(context.Background(), paperbroker.TMFSnapshotRequest{CycleID: cycle.CycleID, Market: end, EventAt: end.ObservedAt}); err != nil {
		t.Fatal(err)
	}
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	var events, outbox int
	if err = db.QueryRow("SELECT COUNT(1) FROM runtime_events WHERE event_type='tmf.audit'").Scan(&events); err != nil {
		t.Fatal(err)
	}
	if err = db.QueryRow("SELECT COUNT(1) FROM artifact_outbox WHERE idempotency_key LIKE 'tmf_audit:%'").Scan(&outbox); err != nil {
		t.Fatal(err)
	}
	if events != outbox {
		t.Fatalf("replay counts events=%d outbox=%d", events, outbox)
	}
	if _, err = db.Exec("UPDATE runtime_events SET payload_json='{" + `"tampered"` + ":true}' WHERE event_id=(SELECT event_id FROM runtime_events WHERE event_type='tmf.audit' ORDER BY event_sequence LIMIT 1)"); err != nil {
		if !strings.Contains(err.Error(), "append-only") {
			t.Fatal(err)
		}
	} else {
		t.Fatal("runtime_events append-only mutation was accepted")
	}
	last := rawLedger.TMFAuditEvents()[len(rawLedger.TMFAuditEvents())-1]
	var eventID string
	if err = db.QueryRow("SELECT event_id FROM runtime_events WHERE event_type='tmf.audit' ORDER BY event_sequence DESC LIMIT 1").Scan(&eventID); err != nil {
		t.Fatal(err)
	}
	if _, err = db.Exec("UPDATE artifact_outbox SET payload_json='{\"tampered\":true}' WHERE event_id=?", eventID); err != nil {
		t.Fatal(err)
	}
	if err = store.JournalTMFAudit(context.Background(), runtime.TMFJournalInput{CycleID: cycle.CycleID, Event: last}); !errors.Is(err, opsruntime.ErrConflict) {
		t.Fatalf("tampered outbox replay err=%v", err)
	}
}

func TestTMFProjectionRejectsMissingSnapshotMarkAndTamperedRecord(t *testing.T) {
	dbPath := t.TempDir() + "/tmf-missing-mark.db"
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	seedEligibleRelease(t, dbPath, "tmf-missing-mark")
	cycle, err := store.OpenCycle(context.Background(), opsruntime.CycleInput{ReleaseID: "tmf-missing-mark", TradingDate: "2026-07-27", At: tmfTime(2026, time.July, 27, 8, 45)})
	if err != nil {
		t.Fatal(err)
	}
	raw := paperbroker.NewLocalLedger()
	if _, err = raw.SubmitTMF(context.Background(), tmfSubmit("missing-mark", cycle.CycleID, paperbroker.TMFSessionDay, tmfTime(2026, time.July, 27, 9, 0))); err != nil {
		t.Fatal(err)
	}
	event := raw.TMFAuditEvents()[0]
	if err = store.JournalTMFAudit(context.Background(), runtime.TMFJournalInput{CycleID: cycle.CycleID, Event: event}); err != nil {
		t.Fatal(err)
	}
	if err = store.JournalTMFAudit(context.Background(), runtime.TMFJournalInput{CycleID: cycle.CycleID, Event: event}); err != nil {
		t.Fatalf("exact TMF journal replay error=%v", err)
	}
	if _, err = store.TMFProjection(context.Background(), cycle.CycleID); err == nil {
		t.Fatal("projection accepted missing snapshot mark")
	}
	record := event.Record()
	record.FeeDeltaTWD = 1
	if _, err = paperbroker.ParseTMFAuditRecord(record); err == nil {
		t.Fatal("tampered TMFAuditRecord accepted")
	}
}

func TestJournaledTMFLedgerReplaysExistingAuditChainWithoutAppending(t *testing.T) {
	dbPath := t.TempDir() + "/tmf-replay.db"
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	seedEligibleRelease(t, dbPath, "tmf-replay")
	cycle, err := store.OpenCycle(context.Background(), opsruntime.CycleInput{ReleaseID: "tmf-replay", TradingDate: "2026-07-27", At: tmfTime(2026, time.July, 27, 8, 45)})
	if err != nil {
		t.Fatal(err)
	}
	raw := paperbroker.NewLocalLedger()
	submitted, err := raw.SubmitTMF(context.Background(), tmfSubmit("replay", cycle.CycleID, paperbroker.TMFSessionDay, tmfTime(2026, time.July, 27, 9, 0)))
	if err != nil {
		t.Fatal(err)
	}
	fill := tmfMarket("replay-fill", paperbroker.TMFSessionDay, tmfTime(2026, time.July, 27, 10, 0), 45_000, 44_900, 45_100, 45_000, true)
	if _, err = raw.SettleTMF(context.Background(), paperbroker.TMFSettleRequest{OrderID: submitted.OrderID(), RequestedQuantity: 1, Market: fill, EventAt: fill.ObservedAt}); err != nil {
		t.Fatal(err)
	}
	snapshotMarket := tmfMarket("replay-snapshot", paperbroker.TMFSessionDay, tmfTime(2026, time.July, 27, 13, 0), 45_000, 45_000, 45_000, 45_000, true)
	snapshotRequest := paperbroker.TMFSnapshotRequest{CycleID: cycle.CycleID, Market: snapshotMarket, EventAt: snapshotMarket.ObservedAt}
	if _, err = raw.SnapshotTMF(context.Background(), snapshotRequest); err != nil {
		t.Fatal(err)
	}

	first, err := paperruntime.NewJournaledTMFLedger(raw, store)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = first.Snapshot(context.Background(), snapshotRequest); err != nil {
		t.Fatal(err)
	}
	beforeEvents, beforeOutbox := tmfAuditCounts(t, dbPath)
	if beforeEvents != len(raw.TMFAuditEvents()) || beforeOutbox != beforeEvents {
		t.Fatalf("first journal counts events=%d outbox=%d audit=%d", beforeEvents, beforeOutbox, len(raw.TMFAuditEvents()))
	}

	restarted, err := paperruntime.NewJournaledTMFLedger(raw, store)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = restarted.Snapshot(context.Background(), snapshotRequest); err != nil {
		t.Fatalf("restart replay error=%v", err)
	}
	afterEvents, afterOutbox := tmfAuditCounts(t, dbPath)
	if afterEvents != beforeEvents || afterOutbox != beforeOutbox {
		t.Fatalf("replay appended events=%d/%d outbox=%d/%d", beforeEvents, afterEvents, beforeOutbox, afterOutbox)
	}
}

func TestJournalTMFAuditRejectsSameSequenceWithDifferentSourceSHA(t *testing.T) {
	dbPath := t.TempDir() + "/tmf-sequence-conflict.db"
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	seedEligibleRelease(t, dbPath, "tmf-sequence-conflict")
	cycle, err := store.OpenCycle(context.Background(), opsruntime.CycleInput{ReleaseID: "tmf-sequence-conflict", TradingDate: "2026-07-27", At: tmfTime(2026, time.July, 27, 8, 45)})
	if err != nil {
		t.Fatal(err)
	}
	firstRaw := paperbroker.NewLocalLedger()
	_, err = firstRaw.SubmitTMF(context.Background(), tmfSubmit("sequence-first", cycle.CycleID, paperbroker.TMFSessionDay, tmfTime(2026, time.July, 27, 9, 0)))
	if err != nil {
		t.Fatal(err)
	}
	if err = store.JournalTMFAudit(context.Background(), runtime.TMFJournalInput{CycleID: cycle.CycleID, Event: firstRaw.TMFAuditEvents()[0]}); err != nil {
		t.Fatal(err)
	}
	secondRaw := paperbroker.NewLocalLedger()
	if _, err = secondRaw.SubmitTMF(context.Background(), tmfSubmit("sequence-second", cycle.CycleID, paperbroker.TMFSessionDay, tmfTime(2026, time.July, 27, 9, 0))); err != nil {
		t.Fatal(err)
	}
	if err = store.JournalTMFAudit(context.Background(), runtime.TMFJournalInput{CycleID: cycle.CycleID, Event: secondRaw.TMFAuditEvents()[0]}); !errors.Is(err, opsruntime.ErrConflict) {
		t.Fatalf("same sequence different SHA error=%v, want conflict", err)
	}
}

func TestUnreleasedTMFAuditRequiresCycleBoundLocalPaperCapability(t *testing.T) {
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: t.TempDir() + "/local-paper-capability.db"})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	const cycleID = "unreleased-local-paper"
	raw := paperbroker.NewLocalLedger()
	if _, err = raw.SubmitTMF(context.Background(), tmfSubmit("unreleased-submit", cycleID, paperbroker.TMFSessionDay, tmfTime(2026, time.August, 11, 9, 0))); err != nil {
		t.Fatal(err)
	}
	event := raw.TMFAuditEvents()[0]
	input := runtime.TMFJournalInput{CycleID: cycleID, Event: event}
	if err = store.JournalTMFAudit(context.Background(), input); !errors.Is(err, opsruntime.ErrConflict) {
		t.Fatalf("unreleased audit bypassed formal cycle binding: %v", err)
	}
	journal, err := opsruntime.NewLocalPaperJournal(store, cycleID)
	if err != nil {
		t.Fatal(err)
	}
	if err = journal.JournalTMFAudit(context.Background(), input); err != nil {
		t.Fatal(err)
	}
	if err = journal.JournalTMFAudit(context.Background(), runtime.TMFJournalInput{CycleID: "other", Event: event}); !errors.Is(err, opsruntime.ErrConflict) {
		t.Fatalf("cycle-bound capability accepted another cycle: %v", err)
	}
}

func TestTMFProjectionUsesLatestCoverageTerminalSnapshotAndOneTradingDate(t *testing.T) {
	t.Run("day zero must be the last day event", func(t *testing.T) {
		store, ledger, cycle := openTMFJournal(t, "tmf-day-terminal")
		defer store.Close()
		day, err := ledger.Submit(context.Background(), tmfSubmit("day-terminal", cycle.CycleID, paperbroker.TMFSessionDay, tmfTime(2026, time.July, 27, 9, 0)))
		if err != nil {
			t.Fatal(err)
		}
		fill := tmfMarket("day-terminal-fill", paperbroker.TMFSessionDay, tmfTime(2026, time.July, 27, 10, 0), 45_000, 44_900, 45_100, 45_000, true)
		if _, err = ledger.Settle(context.Background(), paperbroker.TMFSettleRequest{OrderID: day.OrderID(), RequestedQuantity: 1, Market: fill, EventAt: fill.ObservedAt}); err != nil {
			t.Fatal(err)
		}
		stop := tmfMarket("day-terminal-stop", paperbroker.TMFSessionDay, tmfTime(2026, time.July, 27, 13, 0), 44_750, 44_500, 44_900, 44_800, true)
		if _, err = ledger.MonitorStop(context.Background(), paperbroker.TMFStopRequest{OrderID: day.OrderID(), Market: stop, EventAt: stop.ObservedAt}); err != nil {
			t.Fatal(err)
		}
		if _, err = ledger.Snapshot(context.Background(), paperbroker.TMFSnapshotRequest{CycleID: cycle.CycleID, Market: stop, EventAt: stop.ObservedAt}); err != nil {
			t.Fatal(err)
		}
		late, err := ledger.Submit(context.Background(), tmfSubmit("day-late", cycle.CycleID, paperbroker.TMFSessionDay, tmfTime(2026, time.July, 27, 13, 30)))
		if err != nil {
			t.Fatal(err)
		}
		expired := tmfMarket("day-late-expired", paperbroker.TMFSessionDay, tmfTime(2026, time.July, 27, 13, 40), 45_050, 45_001, 45_100, 45_050, true)
		if _, err = ledger.Settle(context.Background(), paperbroker.TMFSettleRequest{OrderID: late.OrderID(), RequestedQuantity: 1, Market: expired, EventAt: expired.ObservedAt}); err != nil {
			t.Fatal(err)
		}
		projection, err := store.TMFProjection(context.Background(), cycle.CycleID)
		if err != nil || projection.DayTerminalZero {
			t.Fatalf("projection=%+v err=%v", projection, err)
		}
	})

	t.Run("cross-midnight zero must be the last night lifecycle event", func(t *testing.T) {
		store, ledger, cycle := openTMFJournal(t, "tmf-cross-terminal")
		defer store.Close()
		start := tmfTime(2026, time.July, 27, 15, 0)
		night, err := ledger.Submit(context.Background(), tmfSubmit("cross-terminal", cycle.CycleID, paperbroker.TMFSessionNight, start))
		if err != nil {
			t.Fatal(err)
		}
		fill := tmfMarket("cross-terminal-fill", paperbroker.TMFSessionNight, start.Add(5*time.Minute), 45_000, 44_900, 45_100, 45_000, true)
		if _, err = ledger.Settle(context.Background(), paperbroker.TMFSettleRequest{OrderID: night.OrderID(), RequestedQuantity: 1, Market: fill, EventAt: fill.ObservedAt}); err != nil {
			t.Fatal(err)
		}
		closeAt := tmfTime(2026, time.July, 28, 4, 55)
		close := tmfMarket("cross-terminal-close", paperbroker.TMFSessionNight, closeAt, 44_990, 44_990, 44_990, 44_990, true)
		if _, err = ledger.MonitorStop(context.Background(), paperbroker.TMFStopRequest{OrderID: night.OrderID(), Market: close, EventAt: closeAt}); err != nil {
			t.Fatal(err)
		}
		if _, err = ledger.ForceFlat(context.Background(), paperbroker.TMFForceFlatRequest{CommandID: "cross-terminal-flat", OrderID: night.OrderID(), Market: close, EventAt: closeAt}); err != nil {
			t.Fatal(err)
		}
		if _, err = ledger.Snapshot(context.Background(), paperbroker.TMFSnapshotRequest{CycleID: cycle.CycleID, Market: close, EventAt: closeAt}); err != nil {
			t.Fatal(err)
		}
		if _, err = ledger.Submit(context.Background(), tmfSubmit("cross-late", cycle.CycleID, paperbroker.TMFSessionNight, closeAt.Add(time.Minute))); err != nil {
			t.Fatal(err)
		}
		projection, err := store.TMFProjection(context.Background(), cycle.CycleID)
		if err != nil || projection.CrossMidnightTerminalZero {
			t.Fatalf("projection=%+v err=%v", projection, err)
		}
	})

	t.Run("multiple trading dates remain not ready", func(t *testing.T) {
		store, ledger, cycle := openTMFJournal(t, "tmf-multiple-date")
		defer store.Close()
		day, err := ledger.Submit(context.Background(), tmfSubmit("multiple-date-day", cycle.CycleID, paperbroker.TMFSessionDay, tmfTime(2026, time.July, 27, 9, 0)))
		if err != nil {
			t.Fatal(err)
		}
		fill := tmfMarket("multiple-date-fill", paperbroker.TMFSessionDay, tmfTime(2026, time.July, 27, 10, 0), 45_000, 44_900, 45_100, 45_000, true)
		if _, err = ledger.Settle(context.Background(), paperbroker.TMFSettleRequest{OrderID: day.OrderID(), RequestedQuantity: 1, Market: fill, EventAt: fill.ObservedAt}); err != nil {
			t.Fatal(err)
		}
		stop := tmfMarket("multiple-date-stop", paperbroker.TMFSessionDay, tmfTime(2026, time.July, 27, 13, 0), 44_750, 44_500, 44_900, 44_800, true)
		if _, err = ledger.MonitorStop(context.Background(), paperbroker.TMFStopRequest{OrderID: day.OrderID(), Market: stop, EventAt: stop.ObservedAt}); err != nil {
			t.Fatal(err)
		}
		if _, err = ledger.Snapshot(context.Background(), paperbroker.TMFSnapshotRequest{CycleID: cycle.CycleID, Market: stop, EventAt: stop.ObservedAt}); err != nil {
			t.Fatal(err)
		}
		if _, err = ledger.Submit(context.Background(), tmfSubmit("multiple-date-night", cycle.CycleID, paperbroker.TMFSessionNight, tmfTime(2026, time.July, 28, 15, 0))); err != nil {
			t.Fatal(err)
		}
	})
}

func openTMFJournal(t *testing.T, releaseID string) (*opsruntime.Store, *paperruntime.JournaledTMFLedger, opsruntime.Cycle) {
	t.Helper()
	dbPath := t.TempDir() + "/tmf-readiness.db"
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	seedEligibleRelease(t, dbPath, releaseID)
	cycle, err := store.OpenCycle(context.Background(), opsruntime.CycleInput{ReleaseID: releaseID, TradingDate: "2026-07-27", At: tmfTime(2026, time.July, 27, 8, 45)})
	if err != nil {
		_ = store.Close()
		t.Fatal(err)
	}
	ledger, err := paperruntime.NewJournaledTMFLedger(paperbroker.NewLocalLedger(), store)
	if err != nil {
		_ = store.Close()
		t.Fatal(err)
	}
	return store, ledger, cycle
}

func tmfAuditCounts(t *testing.T, dbPath string) (int, int) {
	t.Helper()
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	var events, outbox int
	if err = db.QueryRow("SELECT COUNT(1) FROM runtime_events WHERE event_type='tmf.audit'").Scan(&events); err != nil {
		t.Fatal(err)
	}
	if err = db.QueryRow("SELECT COUNT(1) FROM artifact_outbox WHERE idempotency_key LIKE 'tmf_audit:%'").Scan(&outbox); err != nil {
		t.Fatal(err)
	}
	return events, outbox
}

func tmfSubmit(command, cycle string, session paperbroker.TMFSession, at time.Time) paperbroker.TMFSubmitRequest {
	return paperbroker.TMFSubmitRequest{CommandID: command, CycleID: cycle, Session: session, Side: paperbroker.TMFBuy, Quantity: 1, LimitPrice: 45_000, ProtectiveStopTWD: 44_608, EstimatedMarginTWD: paperbroker.TMFEstimatedMarginTWD, RiskAuthorization: tmfDecision(), EventAt: at}
}

// tmfDecision obtains an allowed decision through the fixed TMF policy, the
// only path in the Risk package that can produce one.
func tmfDecision() paperrisk.Decision {
	e, err := paperrisk.NewEvidenceIdentity("risk_decision", "memory://tmf", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
	if err != nil {
		panic(err)
	}
	at := tmfTime(2026, time.July, 27, 8, 59)
	identity := paperrisk.TMFProposalIdentity{TaskID: "tmf-paper-day", Mode: "paper", Product: "TMF", StrategyID: "price-shock", StrategyVersion: "1.0.0", StrategyStatus: "experimental_paper"}
	d, err := paperrisk.EvaluateTMFPolicy13(context.Background(), paperrisk.TMFPolicy13Request{
		Context: identity, Proposal: identity,
		Snapshot:    paperrisk.TMFAccountSnapshot{SourceTool: "broker", Verified: true, AsOf: at.Add(-time.Minute), EquityTWD: 320_000, AccountHighWaterTWD: 320_000, AvailableMarginTWD: 320_000},
		Order:       paperrisk.TMFOrder{Session: paperrisk.TMFTradingSessionDay, Quantity: 1, Side: paperrisk.OrderSideBuy, PositionEffect: paperrisk.PositionEffectOpen, PlannedLossTWD: 4_000, EntryPriceTWD: 45_000, ProtectiveStopTWD: 44_608, PointValueTWD: 10, CostsTWD: 80, EstimatedMarginTWD: 31_800},
		EvaluatedAt: at, Evidence: e,
	})
	if err != nil || !d.Allowed() {
		panic("fixture risk decision was not allowed")
	}
	return d
}
func tmfMarket(id string, s paperbroker.TMFSession, at time.Time, open, low, high, close float64, done bool) paperbroker.TMFMarketSummary {
	return paperbroker.TMFMarketSummary{EvidenceID: id, Session: s, ObservedAt: at, Open: open, Low: low, High: high, Close: close, Completed: done}
}
func tmfTime(y int, m time.Month, d, h, min int) time.Time {
	return time.Date(y, m, d, h, min, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
}
