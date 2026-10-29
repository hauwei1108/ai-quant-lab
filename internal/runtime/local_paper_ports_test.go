package runtime

import (
	"context"
	"encoding/json"
	"errors"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
	"github.com/hauwei1108/ai-quant-lab/internal/policylease"
)

func TestLocalPaperPortsAllowOneContractOnlyThroughImmutableRisk(t *testing.T) {
	at := time.Date(2026, 8, 11, 9, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	evidence, err := paperrisk.NewEvidenceIdentity("risk_decision", "memory://controlled-risk", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
	if err != nil {
		t.Fatal(err)
	}
	identity := paperrisk.TMFProposalIdentity{TaskID: "local-paper", Mode: "paper", Product: "TMF", StrategyID: "controlled", StrategyVersion: "1", StrategyStatus: "experimental_paper"}
	risk := paperrisk.TMFPolicy13Request{Context: identity, Proposal: identity, Snapshot: paperrisk.TMFAccountSnapshot{SourceTool: "broker", Verified: true, AsOf: at.Add(-time.Minute), EquityTWD: 320_000, AccountHighWaterTWD: 320_000, AvailableMarginTWD: 320_000}, Order: paperrisk.TMFOrder{Session: paperrisk.TMFTradingSessionDay, Quantity: 1, Side: paperrisk.OrderSideBuy, PositionEffect: paperrisk.PositionEffectOpen, PlannedLossTWD: 4_000, EntryPriceTWD: 45_000, ProtectiveStopTWD: 44_608, PointValueTWD: 10, CostsTWD: 80, EstimatedMarginTWD: 31_800}, EvaluatedAt: at, Evidence: evidence}
	ledger := &localPaperTestLedger{raw: paperbroker.NewLocalLedger()}
	market := paperbroker.TMFMarketSummary{EvidenceID: "controlled-entry", Session: paperbroker.TMFSessionDay, ObservedAt: at, Open: 45_000, Low: 44_900, High: 45_100, Close: 45_000, Completed: true}
	ports, err := NewLocalPaperPorts(LocalPaperPortsRequest{Market: localPaperMarket{}, Signals: localPaperSignals{}, Risk: risk, Ledger: ledger, EntryMarket: market, ProtectiveStopTWD: 44_608, At: at})
	if err != nil {
		t.Fatal(err)
	}
	lease, _ := json.Marshal(map[string]any{"schema_version": 1, "lease_id": "local-paper", "lease_version": "1", "issued_at": "2026-08-11T08:00:00+08:00", "expires_at": "2026-08-11T14:00:00+08:00", "session": "day", "strategy_allocations": []map[string]any{{"strategy_id": "controlled", "strategy_version": "1", "weight_bps": 10000}}, "risk_budget": map[string]any{"max_contracts": 1}, "no_trade": false, "invalidation_conditions": []map[string]any{{"code": "controlled", "description": "test"}}})
	result, err := RunLocalPaper(context.Background(), RunInput{CycleID: "local-paper", At: at, LeaseJSON: lease, EvidencePath: "memory://local-paper", Evidence: NewMemoryEvidencePublisher()}, ports)
	if err != nil {
		t.Fatal(err)
	}
	if result.RuntimeMode != RuntimeModeLocalPaper || result.OperationalEffect != OperationalEffectLocalPaper || !result.NewRisk || !result.RiskAccess || !result.BrokerAccess || result.CanaryEligible || result.Target != 1 || result.Reconciliation == nil || result.Reconciliation.ActualPosition != 1 {
		t.Fatalf("result=%#v", result)
	}
	if calls := ports.Calls(); calls != (LocalPaperPortCalls{Portfolio: 1, Risk: 1, Execution: 1, Reconciliation: 1}) {
		t.Fatalf("calls=%#v", calls)
	}
}

func TestLocalPaperPortsRejectRiskThatIsNotBoundToExecutionFacts(t *testing.T) {
	at := time.Date(2026, 8, 11, 9, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	evidence, err := paperrisk.NewEvidenceIdentity("risk_decision", "memory://controlled-risk", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
	if err != nil {
		t.Fatal(err)
	}
	identity := paperrisk.TMFProposalIdentity{TaskID: "controlled", Mode: "paper", Product: "TMF", StrategyID: "controlled", StrategyVersion: "1", StrategyStatus: "experimental_paper"}
	baseRisk := paperrisk.TMFPolicy13Request{Context: identity, Proposal: identity, Snapshot: paperrisk.TMFAccountSnapshot{SourceTool: "broker", Verified: true, AsOf: at.Add(-time.Minute), EquityTWD: 320_000, AccountHighWaterTWD: 320_000, AvailableMarginTWD: 320_000}, Order: paperrisk.TMFOrder{Session: paperrisk.TMFTradingSessionDay, Quantity: 1, Side: paperrisk.OrderSideBuy, PositionEffect: paperrisk.PositionEffectOpen, PlannedLossTWD: 4_000, EntryPriceTWD: 45_000, ProtectiveStopTWD: 44_608, PointValueTWD: 10, CostsTWD: 80, EstimatedMarginTWD: paperbroker.TMFEstimatedMarginTWD}, EvaluatedAt: at, Evidence: evidence}
	market := paperbroker.TMFMarketSummary{EvidenceID: "controlled-entry", Session: paperbroker.TMFSessionDay, ObservedAt: at, Open: 45_000, Low: 44_900, High: 45_100, Close: 45_000, Completed: true}

	tests := map[string]func(*paperrisk.TMFPolicy13Request){
		"different entry price": func(r *paperrisk.TMFPolicy13Request) { r.Order.EntryPriceTWD++ },
		"different stop":        func(r *paperrisk.TMFPolicy13Request) { r.Order.ProtectiveStopTWD++ },
		"different time":        func(r *paperrisk.TMFPolicy13Request) { r.EvaluatedAt = r.EvaluatedAt.Add(time.Second) },
	}
	for name, mutate := range tests {
		t.Run(name, func(t *testing.T) {
			risk := baseRisk
			mutate(&risk)
			_, err := NewLocalPaperPorts(LocalPaperPortsRequest{Market: localPaperMarket{}, Signals: localPaperSignals{}, Risk: risk, Ledger: &localPaperTestLedger{raw: paperbroker.NewLocalLedger()}, EntryMarket: market, ProtectiveStopTWD: 44_608, At: at})
			if !errors.Is(err, ErrLocalPaperPortsInvalid) {
				t.Fatalf("err=%v", err)
			}
		})
	}
}

func TestLocalPaperRiskRejectsDifferentCycle(t *testing.T) {
	at := time.Date(2026, 8, 11, 9, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	evidence, _ := paperrisk.NewEvidenceIdentity("risk_decision", "memory://controlled-risk", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
	identity := paperrisk.TMFProposalIdentity{TaskID: "controlled", Mode: "paper", Product: "TMF", StrategyID: "controlled", StrategyVersion: "1", StrategyStatus: "experimental_paper"}
	risk := paperrisk.TMFPolicy13Request{Context: identity, Proposal: identity, Snapshot: paperrisk.TMFAccountSnapshot{SourceTool: "broker", Verified: true, AsOf: at.Add(-time.Minute), EquityTWD: 320_000, AccountHighWaterTWD: 320_000, AvailableMarginTWD: 320_000}, Order: paperrisk.TMFOrder{Session: paperrisk.TMFTradingSessionDay, Quantity: 1, Side: paperrisk.OrderSideBuy, PositionEffect: paperrisk.PositionEffectOpen, PlannedLossTWD: 4_000, EntryPriceTWD: 45_000, ProtectiveStopTWD: 44_608, PointValueTWD: 10, CostsTWD: 80, EstimatedMarginTWD: paperbroker.TMFEstimatedMarginTWD}, EvaluatedAt: at, Evidence: evidence}
	market := paperbroker.TMFMarketSummary{EvidenceID: "controlled-entry", Session: paperbroker.TMFSessionDay, ObservedAt: at, Open: 45_000, Low: 44_900, High: 45_100, Close: 45_000, Completed: true}
	ports, err := NewLocalPaperPorts(LocalPaperPortsRequest{Market: localPaperMarket{}, Signals: localPaperSignals{}, Risk: risk, Ledger: &localPaperTestLedger{raw: paperbroker.NewLocalLedger()}, EntryMarket: market, ProtectiveStopTWD: 44_608, At: at})
	if err != nil {
		t.Fatal(err)
	}
	_, err = ports.runtimePorts().Risk.Decide(context.Background(), RiskRequest{CycleID: "other", Target: 1})
	if !errors.Is(err, ErrLocalPaperPortsInvalid) {
		t.Fatalf("err=%v", err)
	}
}

type localPaperTestLedger struct{ raw *paperbroker.LocalLedger }

func (l *localPaperTestLedger) Submit(ctx context.Context, request paperbroker.TMFSubmitRequest) (paperbroker.TMFReceipt, error) {
	return l.raw.SubmitTMF(ctx, request)
}
func (l *localPaperTestLedger) Settle(ctx context.Context, request paperbroker.TMFSettleRequest) (paperbroker.TMFReceipt, error) {
	return l.raw.SettleTMF(ctx, request)
}
func (l *localPaperTestLedger) Snapshot(ctx context.Context, request paperbroker.TMFSnapshotRequest) (paperbroker.TMFAccountSnapshot, error) {
	return l.raw.SnapshotTMF(ctx, request)
}
func (l *localPaperTestLedger) Position() int { return l.raw.TMFPosition() }

type localPaperMarket struct{}

func (localPaperMarket) Snapshot(context.Context, policylease.Lease) (MarketFrame, error) {
	return MarketFrame{FrameID: "controlled-frame", Session: "day"}, nil
}

type localPaperSignals struct{}

func (localPaperSignals) Calculate(context.Context, MarketFrame, []policylease.StrategyAllocation) ([]StrategySignal, error) {
	return []StrategySignal{{StrategyID: "controlled", StrategyVersion: "1", Direction: 1}}, nil
}
