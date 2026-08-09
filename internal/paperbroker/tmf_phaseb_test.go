package paperbroker

import (
	"context"
	"errors"
	"testing"
	"time"
)

func TestTMFSubmitRequiresApprovedRiskAuthorization(t *testing.T) {
	_, err := NewLocalLedger().SubmitTMF(context.Background(), TMFSubmitRequest{CommandID: "no-risk", CycleID: "cycle", Session: TMFSessionDay, Side: TMFBuy, Quantity: 1, LimitPrice: 45_000, ProtectiveStopTWD: 44_608, EstimatedMarginTWD: 31_800, At: tmfAt(9, 0)})
	if !errors.Is(err, ErrInvalidLifecycleRequest) {
		t.Fatalf("SubmitTMF() error = %v, want fail closed", err)
	}
}

func TestTMFIncompleteUntouchedQuoteStaysSubmitted(t *testing.T) {
	ledger := NewLocalLedger()
	submitted := submitDayTMF(t, ledger, "realtime")
	receipt, err := ledger.SettleTMF(context.Background(), TMFSettleRequest{OrderID: submitted.OrderID(), RequestedQuantity: 1, Market: tmfMarket("realtime-evidence", TMFSessionDay, tmfAt(10, 0), 45_050, 45_001, 45_100, 45_050, false), At: tmfAt(10, 0)})
	if err != nil {
		t.Fatal(err)
	}
	if receipt.State() != TMFOrderSubmitted || !receipt.Replayed() {
		t.Fatalf("receipt = %+v, want replayed submitted", receipt)
	}
}

func TestTMFSessionMapsNightAfterMidnightAndRejectsDayContext(t *testing.T) {
	tradingDate, err := TMFTradingDate(TMFSessionNight, time.Date(2026, time.July, 28, 2, 0, 0, 0, taipeiLocation))
	if err != nil || tradingDate.Format("2006-01-02") != "2026-07-27" {
		t.Fatalf("night trading date = %v, %v", tradingDate, err)
	}
	if _, err := TMFTradingDate(TMFSessionDay, time.Date(2026, time.July, 28, 2, 0, 0, 0, taipeiLocation)); !errors.Is(err, ErrInvalidLifecycleRequest) {
		t.Fatalf("day 02:00 error = %v, want fail closed", err)
	}
}

func TestValidateTMFAuditChainRejectsBackdatedAndCrossCycleTampering(t *testing.T) {
	ledger := NewLocalLedger()
	submitted := submitDayTMF(t, ledger, "audit-chain")
	fillDayTMF(t, ledger, submitted, 45_000)
	events := ledger.TMFAuditEvents()
	if len(events) != 2 {
		t.Fatalf("events=%d, want 2", len(events))
	}

	backdated := append([]TMFAuditEvent(nil), events...)
	backdated[1].observedAt = backdated[0].eventAt.Add(-time.Minute)
	backdated[1].eventAt = backdated[1].observedAt
	backdated[1].currentSHA256, _ = tmfAuditDigest(backdated[1])
	if err := ValidateTMFAuditChain(backdated); !errors.Is(err, ErrInvalidLifecycleRequest) {
		t.Fatalf("backdated audit chain error=%v, want rejection", err)
	}

	crossCycle := append([]TMFAuditEvent(nil), events...)
	crossCycle[1].cycleID = "other-cycle"
	crossCycle[1].currentSHA256, _ = tmfAuditDigest(crossCycle[1])
	if err := ValidateTMFAuditChain(crossCycle); !errors.Is(err, ErrInvalidLifecycleRequest) {
		t.Fatalf("cross-cycle audit chain error=%v, want rejection", err)
	}
}

func TestTMFSettleUsesObservedAtInsteadOfCommandAt(t *testing.T) {
	ledger := NewLocalLedger()
	submitted := submitDayTMF(t, ledger, "observed-at")
	market := tmfMarket("day-0200-evidence", TMFSessionDay, tmfAt(2, 0), 45_000, 44_900, 45_100, 45_000, true)

	_, err := ledger.SettleTMF(context.Background(), TMFSettleRequest{
		OrderID: submitted.OrderID(), RequestedQuantity: 1, Market: market, At: tmfAt(10, 0),
	})
	if !errors.Is(err, ErrInvalidLifecycleRequest) {
		t.Fatalf("SettleTMF() error = %v, want day 02:00 observation rejected even when command At is in-session", err)
	}

	if got := tmfTradingDateString(TMFSessionNight, tmfAt(2, 0)); got != "2026-08-09" {
		t.Fatalf("night trading date = %q, want prior trading date", got)
	}
}

func TestTMFProtectiveStopUsesConservativeGapAndChargesCloseFee(t *testing.T) {
	ledger := NewLocalLedger()
	submitted := submitDayTMF(t, ledger, "stop-gap")
	fillDayTMF(t, ledger, submitted, 45_000)
	stopMarket := tmfMarket("stop-gap-evidence", TMFSessionDay, tmfAt(13, 0), 44_750, 44_700, 44_900, 44_800, true)
	receipt, err := ledger.MonitorTMFStop(context.Background(), TMFStopRequest{OrderID: submitted.OrderID(), Market: stopMarket, At: tmfAt(13, 0)})
	if err != nil || !receipt.Triggered() || receipt.FillPrice() != 44_750 {
		t.Fatalf("stop = %+v, %v", receipt, err)
	}
	snapshot, err := ledger.SnapshotTMF(context.Background(), TMFSnapshotRequest{CycleID: "cycle-stop-gap", Market: stopMarket, At: tmfAt(13, 1)})
	if err != nil || snapshot.Position() != 0 || snapshot.CumulativeFeesTWD() != 80 || snapshot.EquityTWD() != 197_420 {
		t.Fatalf("snapshot = %+v, %v", snapshot, err)
	}
}

func TestTMFForceFlatRequiresSameEvidenceStopReceiptAndIsIdempotent(t *testing.T) {
	ledger := NewLocalLedger()
	submitted := submitDayTMF(t, ledger, "eod")
	fillDayTMF(t, ledger, submitted, 45_000)
	market := tmfMarket("eod-evidence", TMFSessionDay, tmfAt(13, 45), 45_020, 44_900, 45_100, 45_020, true)
	if _, err := ledger.ForceFlatTMF(context.Background(), TMFForceFlatRequest{CommandID: "eod-close", OrderID: submitted.OrderID(), Market: market, At: tmfAt(13, 45)}); !errors.Is(err, ErrStopMonitorRequired) {
		t.Fatalf("ForceFlatTMF() error = %v, want stop receipt required", err)
	}
	if _, err := ledger.MonitorTMFStop(context.Background(), TMFStopRequest{OrderID: submitted.OrderID(), Market: market, At: tmfAt(13, 45)}); err != nil {
		t.Fatal(err)
	}
	first, err := ledger.ForceFlatTMF(context.Background(), TMFForceFlatRequest{CommandID: "eod-close", OrderID: submitted.OrderID(), Market: market, At: tmfAt(13, 45)})
	if err != nil || !first.Flattened() {
		t.Fatalf("first force = %+v, %v", first, err)
	}
	replay, err := ledger.ForceFlatTMF(context.Background(), TMFForceFlatRequest{CommandID: "eod-close", OrderID: submitted.OrderID(), Market: market, At: tmfAt(13, 45)})
	if err != nil || !replay.Replayed() {
		t.Fatalf("replay force = %+v, %v", replay, err)
	}
	snapshot, err := ledger.SnapshotTMF(context.Background(), TMFSnapshotRequest{CycleID: "cycle-eod", Market: market, At: tmfAt(13, 45)})
	if err != nil || snapshot.Position() != 0 || snapshot.CumulativeFeesTWD() != 80 || snapshot.EquityTWD() != 200_120 {
		t.Fatalf("snapshot = %+v, %v", snapshot, err)
	}
}

func TestTMFNightForceFlatAcceptsFresh0455Quote(t *testing.T) {
	ledger := NewLocalLedger()
	at := time.Date(2026, time.July, 27, 15, 0, 0, 0, taipeiLocation)
	submitted, err := ledger.SubmitTMF(context.Background(), TMFSubmitRequest{CommandID: "night", CycleID: "night-cycle", Session: TMFSessionNight, Side: TMFBuy, Quantity: 1, LimitPrice: 45_000, ProtectiveStopTWD: 44_608, EstimatedMarginTWD: 31_800, RiskAuthorization: tmfAuthorization(t), At: at})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := ledger.SettleTMF(context.Background(), TMFSettleRequest{OrderID: submitted.OrderID(), RequestedQuantity: 1, Market: tmfMarket("night-fill-evidence", TMFSessionNight, at.Add(5*time.Minute), 45_000, 44_900, 45_100, 45_000, true), At: at.Add(5 * time.Minute)}); err != nil {
		t.Fatal(err)
	}
	quoteAt := time.Date(2026, time.July, 28, 4, 55, 0, 0, taipeiLocation)
	quote := tmfMarket("night-0455", TMFSessionNight, quoteAt, 44_990, 44_990, 44_990, 44_990, false)
	if _, err := ledger.MonitorTMFStop(context.Background(), TMFStopRequest{OrderID: submitted.OrderID(), Market: quote, At: quoteAt}); err != nil {
		t.Fatal(err)
	}
	closed, err := ledger.ForceFlatTMF(context.Background(), TMFForceFlatRequest{CommandID: "night-close", OrderID: submitted.OrderID(), Market: quote, At: quoteAt})
	if err != nil || !closed.Flattened() {
		t.Fatalf("night close = %+v, %v", closed, err)
	}
}

func TestAggregateTMFAccountCombinesUniqueDayNightWithoutDoubleInitialCapital(t *testing.T) {
	aggregate, err := AggregateTMFAccount(TMFAggregateRequest{ExpectedTaskIDs: []string{"day", "night"}, Snapshots: []TMFTaskSnapshot{{TaskID: "day", Session: TMFSessionDay, TradingDate: "2026-07-27", Verified: true, Current: true, InitialEquityTWD: 200_000, EquityTWD: 198_000, RealizedPNLTWD: -2_000}, {TaskID: "night", Session: TMFSessionNight, TradingDate: "2026-07-27", Verified: true, Current: true, InitialEquityTWD: 200_000, EquityTWD: 199_000, RealizedPNLTWD: -1_000, UnrealizedPNLTWD: 100, Contracts: 1, ReservedMarginTWD: 31_800, FeesTWD: 40}}})
	if err != nil || aggregate.EquityTWD() != 197_000 || aggregate.RealizedPNLTWD() != -3_000 || aggregate.UnrealizedPNLTWD() != 100 || aggregate.Contracts() != 1 || aggregate.ReservedMarginTWD() != 31_800 || aggregate.FeesTWD() != 40 {
		t.Fatalf("aggregate = %+v, %v", aggregate, err)
	}
	_, err = AggregateTMFAccount(TMFAggregateRequest{ExpectedTaskIDs: []string{"day", "night"}, Snapshots: []TMFTaskSnapshot{{TaskID: "day", Session: TMFSessionDay, TradingDate: "2026-07-27", Verified: true, Current: true, InitialEquityTWD: 200_000, EquityTWD: 200_000, Contracts: 1}, {TaskID: "night", Session: TMFSessionNight, TradingDate: "2026-07-27", Verified: true, Current: true, InitialEquityTWD: 200_000, EquityTWD: 200_000}}})
	if !errors.Is(err, ErrZeroExposureRequired) {
		t.Fatalf("day open aggregate error = %v", err)
	}
}

func submitDayTMF(t *testing.T, ledger *LocalLedger, command string) TMFReceipt {
	t.Helper()
	receipt, err := ledger.SubmitTMF(context.Background(), TMFSubmitRequest{CommandID: command, CycleID: "cycle-" + command, Session: TMFSessionDay, Side: TMFBuy, Quantity: 1, LimitPrice: 45_000, ProtectiveStopTWD: 44_800, EstimatedMarginTWD: 31_800, RiskAuthorization: tmfAuthorization(t), At: tmfAt(9, 0)})
	if err != nil {
		t.Fatal(err)
	}
	return receipt
}
func fillDayTMF(t *testing.T, ledger *LocalLedger, submitted TMFReceipt, close float64) {
	t.Helper()
	_, err := ledger.SettleTMF(context.Background(), TMFSettleRequest{OrderID: submitted.OrderID(), RequestedQuantity: 1, Market: tmfMarket("day-fill-"+submitted.OrderID(), TMFSessionDay, tmfAt(10, 0), close, 44_900, 45_100, close, true), At: tmfAt(10, 0)})
	if err != nil {
		t.Fatal(err)
	}
}
func tmfAt(hour, minute int) time.Time {
	return time.Date(2026, time.August, 10, hour, minute, 0, 0, taipeiLocation)
}
