package paperbroker

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
)

func TestLocalLedgerTMFDayLimitLifecycleAndSnapshot(t *testing.T) {
	ledger := NewLocalLedger()
	at := time.Date(2026, time.August, 10, 9, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	submitted, err := ledger.SubmitTMF(context.Background(), TMFSubmitRequest{
		CommandID: "tmf-day-buy-001", CycleID: "cycle-day-001", Session: TMFSessionDay, Side: TMFBuy, Quantity: 1, LimitPrice: 45_000, ProtectiveStopTWD: 44_608, EstimatedMarginTWD: 31_800, RiskAuthorization: tmfAuthorization(t), EventAt: at,
	})
	if err != nil {
		t.Fatalf("SubmitTMF() error = %v", err)
	}
	settled, err := ledger.SettleTMF(context.Background(), TMFSettleRequest{
		OrderID: submitted.OrderID(), RequestedQuantity: 1, Market: tmfMarket("day-fill-001", TMFSessionDay, at.Add(time.Hour), 45_000, 44_900, 45_100, 45_000, true), EventAt: at.Add(time.Hour),
	})
	if err != nil {
		t.Fatalf("SettleTMF() error = %v", err)
	}
	if settled.State() != TMFOrderFilled || settled.FillPrice() != 45_000 {
		t.Fatalf("settled = state:%q fill:%v, want filled at limit", settled.State(), settled.FillPrice())
	}
	snapshot, err := ledger.SnapshotTMF(context.Background(), TMFSnapshotRequest{CycleID: "cycle-day-001", Market: tmfMarket("day-snapshot-001", TMFSessionDay, at.Add(2*time.Hour), 45_000, 45_000, 45_000, 45_000, true), EventAt: at.Add(2 * time.Hour)})
	if err != nil {
		t.Fatalf("SnapshotTMF() error = %v", err)
	}
	if !snapshot.Verified() || !snapshot.Current() || snapshot.Position() != 1 || snapshot.ReservedMarginTWD() != 31_800 || snapshot.CumulativeFeesTWD() != 40 || snapshot.EquityTWD() != 199_960 || snapshot.AccountHighWaterTWD() != 200_000 || snapshot.DrawdownTWD() != 40 {
		t.Fatalf("snapshot = %+v, want verified TMF account values", snapshot)
	}
	if snapshot.AsOf() != at.Add(2*time.Hour) || snapshot.RiskSnapshot().AsOf != snapshot.AsOf() {
		t.Fatalf("snapshot AsOf=%v risk AsOf=%v", snapshot.AsOf(), snapshot.RiskSnapshot().AsOf)
	}
}

func TestLocalLedgerTMFSnapshotDerivesFreshnessFromObservedTime(t *testing.T) {
	ledger := NewLocalLedger()
	at := time.Date(2026, time.August, 10, 9, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	submitted, err := ledger.SubmitTMF(context.Background(), TMFSubmitRequest{CommandID: "tmf-stale", CycleID: "cycle-stale", Session: TMFSessionDay, Side: TMFBuy, Quantity: 1, LimitPrice: 45_000, ProtectiveStopTWD: 44_608, EstimatedMarginTWD: 31_800, RiskAuthorization: tmfAuthorization(t), EventAt: at})
	if err != nil {
		t.Fatal(err)
	}
	observedAt := at.Add(time.Hour)
	if _, err := ledger.SettleTMF(context.Background(), TMFSettleRequest{OrderID: submitted.OrderID(), RequestedQuantity: 1, Market: tmfMarket("stale-fill", TMFSessionDay, observedAt, 45_000, 44_900, 45_100, 45_000, true), EventAt: observedAt}); err != nil {
		t.Fatal(err)
	}
	snapshot, err := ledger.SnapshotTMF(context.Background(), TMFSnapshotRequest{CycleID: "cycle-stale", Market: tmfMarket("stale-snapshot", TMFSessionDay, observedAt, 45_000, 45_000, 45_000, 45_000, true), EventAt: observedAt.Add(16 * time.Minute)})
	if err != nil {
		t.Fatal(err)
	}
	if snapshot.Current() || snapshot.AsOf() != observedAt {
		t.Fatalf("current=%v AsOf=%v", snapshot.Current(), snapshot.AsOf())
	}
}

func TestLocalLedgerTMFExpiresUntouchedAndRejectsPartialFill(t *testing.T) {
	ledger := NewLocalLedger()
	at := time.Date(2026, time.August, 10, 9, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	submitted, err := ledger.SubmitTMF(context.Background(), TMFSubmitRequest{CommandID: "tmf-day-sell-001", CycleID: "cycle-day-002", Session: TMFSessionDay, Side: TMFSell, Quantity: 1, LimitPrice: 45_000, ProtectiveStopTWD: 45_392, EstimatedMarginTWD: 31_800, RiskAuthorization: tmfAuthorization(t), EventAt: at})
	if err != nil {
		t.Fatalf("SubmitTMF() error = %v", err)
	}
	_, err = ledger.SettleTMF(context.Background(), TMFSettleRequest{OrderID: submitted.OrderID(), RequestedQuantity: 0, Market: tmfMarket("day-partial-001", TMFSessionDay, at.Add(time.Hour), 45_000, 44_000, 46_000, 45_000, true), EventAt: at.Add(time.Hour)})
	if !errors.Is(err, ErrPartialFillUnsupported) {
		t.Fatalf("partial SettleTMF() error = %v, want %v", err, ErrPartialFillUnsupported)
	}
	settled, err := ledger.SettleTMF(context.Background(), TMFSettleRequest{OrderID: submitted.OrderID(), RequestedQuantity: 1, Market: tmfMarket("day-expire-001", TMFSessionDay, at.Add(time.Hour), 45_000, 44_000, 44_999, 45_000, true), EventAt: at.Add(time.Hour)})
	if err != nil {
		t.Fatalf("SettleTMF() error = %v", err)
	}
	if settled.State() != TMFOrderExpired || settled.FillPrice() != 0 {
		t.Fatalf("settled = state:%q fill:%v, want expired without fill", settled.State(), settled.FillPrice())
	}
}

func TestLocalLedgerTMFSellFillsAtLimitWhenSessionHighTouches(t *testing.T) {
	ledger := NewLocalLedger()
	at := time.Date(2026, time.August, 10, 9, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	submitted, err := ledger.SubmitTMF(context.Background(), TMFSubmitRequest{CommandID: "tmf-day-sell-touch-001", CycleID: "cycle-day-003", Session: TMFSessionDay, Side: TMFSell, Quantity: 1, LimitPrice: 45_000, ProtectiveStopTWD: 45_392, EstimatedMarginTWD: 31_800, RiskAuthorization: tmfAuthorization(t), EventAt: at})
	if err != nil {
		t.Fatalf("SubmitTMF() error = %v", err)
	}
	settled, err := ledger.SettleTMF(context.Background(), TMFSettleRequest{OrderID: submitted.OrderID(), RequestedQuantity: 1, Market: tmfMarket("day-sell-fill-001", TMFSessionDay, at.Add(time.Hour), 45_000, 44_800, 45_000, 45_000, true), EventAt: at.Add(time.Hour)})
	if err != nil {
		t.Fatalf("SettleTMF() error = %v", err)
	}
	if settled.State() != TMFOrderFilled || settled.FillPrice() != 45_000 {
		t.Fatalf("settled = state:%q fill:%v, want sell filled at limit", settled.State(), settled.FillPrice())
	}
}

// tmfAuthorization obtains an allowed decision the only way the Risk package
// offers one: through the fixed TMF policy evaluation, never a caller flag.
func tmfAuthorization(t *testing.T) paperrisk.Decision {
	t.Helper()
	evidence, err := paperrisk.NewEvidenceIdentity("risk_decision", "workspace/risk/decision.yaml", "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef")
	if err != nil {
		t.Fatal(err)
	}
	at := time.Date(2026, time.August, 10, 8, 59, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	identity := paperrisk.TMFProposalIdentity{TaskID: "tmf-paper-day", Mode: "paper", Product: "TMF", StrategyID: "price-shock", StrategyVersion: "1.0.0", StrategyStatus: "experimental_paper"}
	decision, err := paperrisk.EvaluateTMFPolicy13(context.Background(), paperrisk.TMFPolicy13Request{
		Context: identity, Proposal: identity,
		Snapshot:    paperrisk.TMFAccountSnapshot{SourceTool: "broker", Verified: true, AsOf: at.Add(-time.Minute), EquityTWD: 200_000, AccountHighWaterTWD: 200_000, AvailableMarginTWD: 200_000},
		Order:       paperrisk.TMFOrder{Session: paperrisk.TMFTradingSessionDay, Quantity: 1, Side: paperrisk.OrderSideBuy, PositionEffect: paperrisk.PositionEffectOpen, PlannedLossTWD: 4_000, EntryPriceTWD: 45_000, ProtectiveStopTWD: 44_608, PointValueTWD: 10, CostsTWD: 80, EstimatedMarginTWD: 31_800},
		EvaluatedAt: at, Evidence: evidence,
	})
	if err != nil || !decision.Allowed() {
		t.Fatalf("risk=%+v err=%v", decision, err)
	}
	return decision
}

func tmfMarket(evidenceID string, session TMFSession, observedAt time.Time, open, low, high, close float64, completed bool) TMFMarketSummary {
	return TMFMarketSummary{EvidenceID: evidenceID, Session: session, ObservedAt: observedAt, Open: open, Low: low, High: high, Close: close, Completed: completed}
}
