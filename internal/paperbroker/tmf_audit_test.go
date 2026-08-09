package paperbroker

import (
	"context"
	"testing"
	"time"
)

func TestProjectTMFAuditEventsMatchesStopSnapshot(t *testing.T) {
	ledger := NewLocalLedger()
	submitted := submitDayTMF(t, ledger, "audit-stop")
	fillDayTMF(t, ledger, submitted, 45_000)
	market := tmfMarket("audit-stop-market", TMFSessionDay, tmfAt(13, 0), 44_750, 44_700, 44_900, 44_800, true)
	if _, err := ledger.MonitorTMFStop(context.Background(), TMFStopRequest{OrderID: submitted.OrderID(), Market: market, EventAt: tmfAt(13, 0)}); err != nil {
		t.Fatal(err)
	}
	snapshot, err := ledger.SnapshotTMF(context.Background(), TMFSnapshotRequest{CycleID: "audit-stop-snapshot", Market: market, EventAt: tmfAt(13, 1)})
	if err != nil {
		t.Fatal(err)
	}

	events := ledger.TMFAuditEvents()
	if len(events) != 4 {
		t.Fatalf("TMFAuditEvents() count = %d, want submit/fill/stop-fill/snapshot", len(events))
	}
	if events[1].MarketEvidenceID() != "day-fill-tmf-audit-stop" || events[1].RiskEvidenceKind() == "" || events[1].RiskEvidencePath() == "" || events[1].RiskEvidenceSHA256() == "" || events[1].ObservedAt().IsZero() || events[1].CurrentSHA256() == "" {
		t.Fatalf("fill audit evidence = %+v, want immutable market and risk provenance", events[1])
	}
	projected, err := ProjectTMFAuditEvents(events, market.Close, TMFInitialEquityTWD)
	if err != nil {
		t.Fatalf("ProjectTMFAuditEvents() error = %v", err)
	}
	if projected.Position() != snapshot.Position() || projected.CumulativeFeesTWD() != snapshot.CumulativeFeesTWD() || projected.RealizedPNLTWD() != -2_500 || projected.EquityTWD() != snapshot.EquityTWD() || projected.AccountHighWaterTWD() != snapshot.AccountHighWaterTWD() || projected.DrawdownTWD() != snapshot.DrawdownTWD() {
		t.Fatalf("projected = %+v, snapshot = %+v", projected, snapshot)
	}
}

func TestTMFAuditChainPreservesNightTradingDateAndExactReplayDoesNotAppend(t *testing.T) {
	ledger := NewLocalLedger()
	at := tmfAt(15, 0).AddDate(0, 0, -14)
	submitted, err := ledger.SubmitTMF(context.Background(), TMFSubmitRequest{CommandID: "audit-night", CycleID: "audit-night-cycle", Session: TMFSessionNight, Side: TMFBuy, Quantity: 1, LimitPrice: 45_000, ProtectiveStopTWD: 44_608, EstimatedMarginTWD: TMFEstimatedMarginTWD, RiskAuthorization: tmfAuthorization(t), EventAt: at})
	if err != nil {
		t.Fatal(err)
	}
	fill := tmfMarket("audit-night-fill", TMFSessionNight, at.Add(5*time.Minute), 45_000, 44_900, 45_100, 45_000, true)
	if _, err := ledger.SettleTMF(context.Background(), TMFSettleRequest{OrderID: submitted.OrderID(), RequestedQuantity: 1, Market: fill, EventAt: at.Add(5 * time.Minute)}); err != nil {
		t.Fatal(err)
	}
	quoteAt := time.Date(2026, time.July, 28, 2, 0, 0, 0, taipeiLocation)
	quote := tmfMarket("audit-night-0200", TMFSessionNight, quoteAt, 45_000, 44_900, 45_100, 45_000, false)
	first, err := ledger.MonitorTMFStop(context.Background(), TMFStopRequest{OrderID: submitted.OrderID(), Market: quote, EventAt: quoteAt})
	if err != nil || first.Triggered() {
		t.Fatalf("first monitor = %+v, %v", first, err)
	}
	before := ledger.TMFAuditEvents()
	beforeProjection, err := ProjectTMFAuditEvents(before, 45_000, TMFInitialEquityTWD)
	if err != nil {
		t.Fatal(err)
	}
	replay, err := ledger.MonitorTMFStop(context.Background(), TMFStopRequest{OrderID: submitted.OrderID(), Market: quote, EventAt: quoteAt})
	if err != nil || !replay.Replayed() {
		t.Fatalf("replay monitor = %+v, %v", replay, err)
	}
	after := ledger.TMFAuditEvents()
	afterProjection, err := ProjectTMFAuditEvents(after, 45_000, TMFInitialEquityTWD)
	if err != nil {
		t.Fatal(err)
	}
	if len(after) != len(before) || after[len(after)-1].TradingDate() != at.Format("2006-01-02") || after[len(after)-1].FeeDeltaTWD() != 0 || afterProjection.CumulativeFeesTWD() != beforeProjection.CumulativeFeesTWD() {
		t.Fatalf("audit replay/date = %+v", after)
	}
}

func TestTMFAuditIncompleteUntouchedQuoteDoesNotAppend(t *testing.T) {
	ledger := NewLocalLedger()
	submitted := submitDayTMF(t, ledger, "audit-untouched")
	if _, err := ledger.SettleTMF(context.Background(), TMFSettleRequest{OrderID: submitted.OrderID(), RequestedQuantity: 1, Market: tmfMarket("audit-untouched-market", TMFSessionDay, tmfAt(10, 0), 45_050, 45_001, 45_100, 45_050, false), EventAt: tmfAt(10, 0)}); err != nil {
		t.Fatal(err)
	}
	if events := ledger.TMFAuditEvents(); len(events) != 1 || events[0].Kind() != TMFAuditSubmitted {
		t.Fatalf("audit events = %+v, want only submit", events)
	}
}

func TestProjectTMFAuditEventsRejectsTamperAndReordering(t *testing.T) {
	ledger := NewLocalLedger()
	submitted := submitDayTMF(t, ledger, "audit-integrity")
	fillDayTMF(t, ledger, submitted, 45_000)
	events := ledger.TMFAuditEvents()

	tampered := append([]TMFAuditEvent(nil), events...)
	tampered[1].feeDeltaTWD = 0
	if _, err := ProjectTMFAuditEvents(tampered, 45_000, TMFInitialEquityTWD); err == nil {
		t.Fatal("ProjectTMFAuditEvents() accepted tampered event")
	}
	if _, err := ProjectTMFAuditEvents([]TMFAuditEvent{events[1], events[0]}, 45_000, TMFInitialEquityTWD); err == nil {
		t.Fatal("ProjectTMFAuditEvents() accepted reordered events")
	}
	if _, err := ProjectTMFAuditEvents(events[1:], 45_000, TMFInitialEquityTWD); err == nil {
		t.Fatal("ProjectTMFAuditEvents() accepted missing sequence")
	}
	if _, err := ProjectTMFAuditEvents(ledger.TMFAuditEvents(), 45_000, TMFInitialEquityTWD); err != nil {
		t.Fatalf("ledger TMFAuditEvents() changed through defensive copy: %v", err)
	}
}
