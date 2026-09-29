package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

type commandPortfolioBroker struct {
	now        time.Time
	calls      int
	prepared   agentpaperexecution.PreparedOrder
	cleaned    bool
	cleanupErr error
}

type activeCommandPortfolioBroker struct {
	now           time.Time
	prepared      agentpaperexecution.PreparedOrder
	order         agentpaperexecution.OrderStatus
	submitted     bool
	snapshotCalls int
}

func (b *activeCommandPortfolioBroker) ReferencePrice(context.Context, string) (float64, error) {
	return 45_000, nil
}
func (b *activeCommandPortfolioBroker) OpeningObservation(context.Context, string, string) (agentpaperexecution.OpeningObservation, error) {
	return agentpaperexecution.OpeningObservation{Contract: "TMFR1", DeliveryMonth: "202610", ObservedAt: b.now.Add(-time.Minute), EvaluatedAt: b.now, Open: 44_990, Close: 45_000, Completed: true}, nil
}
func (b *activeCommandPortfolioBroker) Snapshot(context.Context, string) (agentpaperexecution.AccountSnapshot, error) {
	return b.SnapshotForNewRisk(context.Background(), "")
}
func (b *activeCommandPortfolioBroker) SnapshotForNewRisk(context.Context, string) (agentpaperexecution.AccountSnapshot, error) {
	b.snapshotCalls++
	net, marks, total := map[string]int{}, map[string]float64{}, 0
	if b.submitted {
		net["TMF202610"], marks["TMF202610"], total = 1, 45_000, 1
	}
	return agentpaperexecution.AccountSnapshot{SnapshotID: fmt.Sprintf("active-snapshot-%d", b.snapshotCalls), Verified: true, AsOf: b.now, EquityTWD: 200_000, AvailableMarginTWD: 200_000 - float64(total*31_800), BrokerEquityTWD: 200_000, BrokerAvailableTWD: 200_000 - float64(total*31_800), CurrentTotalContracts: total, NetByContract: net, MarkByContract: marks, Position: total, OrdersVerified: true, ActiveStopConditions: []string{}}, nil
}
func (b *activeCommandPortfolioBroker) Submit(context.Context, agentpaperexecution.AuthorizedOrder) (agentpaperexecution.OrderStatus, error) {
	return agentpaperexecution.OrderStatus{}, errors.New("direct submit is not used")
}
func (b *activeCommandPortfolioBroker) Status(context.Context, string) (agentpaperexecution.OrderStatus, error) {
	return b.order, nil
}
func (b *activeCommandPortfolioBroker) Reconcile(context.Context, string) (agentpaperexecution.OrderStatus, error) {
	return b.order, nil
}
func (b *activeCommandPortfolioBroker) Cancel(context.Context, string) (agentpaperexecution.OrderStatus, error) {
	return agentpaperexecution.OrderStatus{}, errors.New("cancel is not used")
}
func (b *activeCommandPortfolioBroker) KnownOrder(string) bool { return b.submitted }
func (b *activeCommandPortfolioBroker) PrepareOrder(order agentpaperexecution.AuthorizedOrder) (agentpaperexecution.PreparedOrder, error) {
	b.prepared = agentpaperexecution.PreparedOrder{ClientOrderID: order.ClientOrderID, AuthorizationSHA256: strings.Repeat("a", 64)}
	return b.prepared, nil
}
func (b *activeCommandPortfolioBroker) SubmitPrepared(_ context.Context, prepared agentpaperexecution.PreparedOrder) (agentpaperexecution.OrderStatus, error) {
	if prepared != b.prepared {
		return agentpaperexecution.OrderStatus{}, errors.New("prepared order differs")
	}
	b.submitted = true
	b.order = agentpaperexecution.OrderStatus{ClientOrderID: prepared.ClientOrderID, State: "filled", Filled: true, ExternalVerified: true, RequestSHA256: strings.Repeat("b", 64), LastEventSHA256: strings.Repeat("c", 64), FillPriceTWD: 45_000, FilledQuantity: 1, FilledAt: b.now}
	return b.order, nil
}
func (b *activeCommandPortfolioBroker) DiscardPrepared(agentpaperexecution.PreparedOrder) error {
	return errors.New("active order cannot be discarded")
}

func (b *commandPortfolioBroker) ReferencePrice(context.Context, string) (float64, error) {
	return 0, errors.New("not used")
}
func (b *commandPortfolioBroker) OpeningObservation(context.Context, string, string) (agentpaperexecution.OpeningObservation, error) {
	return agentpaperexecution.OpeningObservation{Contract: "TMFR1", DeliveryMonth: "202610", ObservedAt: b.now.Add(-time.Minute), EvaluatedAt: b.now, Open: 44_990, Close: 45_000, Completed: true}, nil
}
func (b *commandPortfolioBroker) Snapshot(context.Context, string) (agentpaperexecution.AccountSnapshot, error) {
	return b.SnapshotForNewRisk(context.Background(), "")
}
func (b *commandPortfolioBroker) SnapshotForNewRisk(context.Context, string) (agentpaperexecution.AccountSnapshot, error) {
	b.calls++
	return agentpaperexecution.AccountSnapshot{SnapshotID: "snapshot-" + string(rune('0'+b.calls)), Verified: true, AsOf: b.now, EquityTWD: 200_000, AvailableMarginTWD: 200_000, BrokerEquityTWD: 0, BrokerAvailableTWD: 0, NetByContract: map[string]int{}, OrdersVerified: true, ActiveStopConditions: []string{}}, nil
}
func (b *commandPortfolioBroker) Submit(context.Context, agentpaperexecution.AuthorizedOrder) (agentpaperexecution.OrderStatus, error) {
	return agentpaperexecution.OrderStatus{}, errors.New("rehearsal attempted submit")
}
func (b *commandPortfolioBroker) Status(context.Context, string) (agentpaperexecution.OrderStatus, error) {
	return agentpaperexecution.OrderStatus{}, errors.New("not used")
}
func (b *commandPortfolioBroker) Reconcile(context.Context, string) (agentpaperexecution.OrderStatus, error) {
	return agentpaperexecution.OrderStatus{}, errors.New("not used")
}
func (b *commandPortfolioBroker) Cancel(context.Context, string) (agentpaperexecution.OrderStatus, error) {
	return agentpaperexecution.OrderStatus{}, errors.New("not used")
}
func (b *commandPortfolioBroker) KnownOrder(string) bool { return false }
func (b *commandPortfolioBroker) PrepareOrder(order agentpaperexecution.AuthorizedOrder) (agentpaperexecution.PreparedOrder, error) {
	b.prepared = agentpaperexecution.PreparedOrder{ClientOrderID: order.ClientOrderID, AuthorizationSHA256: hex.EncodeToString(make([]byte, 32))}
	return b.prepared, nil
}
func (b *commandPortfolioBroker) SubmitPrepared(context.Context, agentpaperexecution.PreparedOrder) (agentpaperexecution.OrderStatus, error) {
	return agentpaperexecution.OrderStatus{}, errors.New("rehearsal attempted prepared submit")
}
func (b *commandPortfolioBroker) DiscardPrepared(prepared agentpaperexecution.PreparedOrder) error {
	if prepared != b.prepared {
		return errors.New("prepared identity differs")
	}
	b.prepared = agentpaperexecution.PreparedOrder{}
	return nil
}
func (b *commandPortfolioBroker) Cleanup() error {
	b.cleaned = true
	return b.cleanupErr
}

func TestPortfolioRehearsalCommandUsesVersionedContextWithoutBrokerOrder(t *testing.T) {
	root := t.TempDir()
	now := time.Date(2026, 9, 23, 8, 47, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	copyFile := func(source, target string) {
		raw, err := os.ReadFile(source)
		if err != nil {
			t.Fatal(err)
		}
		if err = os.MkdirAll(filepath.Dir(target), 0o750); err != nil {
			t.Fatal(err)
		}
		if err = os.WriteFile(target, raw, 0o600); err != nil {
			t.Fatal(err)
		}
	}
	sourceRoot, _ := filepath.Abs(filepath.Join("..", ".."))
	copyFile(filepath.Join(sourceRoot, "rules", "calendars", "taifex-2026.json"), filepath.Join(root, "rules", "calendars", "taifex-2026.json"))
	evidence := []byte("status: frozen\n")
	evidencePath := filepath.Join(root, "workspace", "evidence.yaml")
	_ = os.MkdirAll(filepath.Dir(evidencePath), 0o750)
	_ = os.WriteFile(evidencePath, evidence, 0o600)
	evidenceDigest := sha256.Sum256(evidence)
	stateRaw, _ := json.Marshal(map[string]any{"strategy_id": "fixture", "version": "1.0.0", "stage": "experimental_paper"})
	statePath := filepath.Join(root, "strategies", "state", "fixture", "1.0.0.json")
	_ = os.MkdirAll(filepath.Dir(statePath), 0o750)
	_ = os.WriteFile(statePath, stateRaw, 0o600)
	stateDigest := sha256.Sum256(stateRaw)
	contextPath := filepath.Join(root, "workspace", "context", "portfolio-runtime.json")
	_ = os.MkdirAll(filepath.Dir(contextPath), 0o750)
	writeCommandJSON(t, contextPath, agentpaperexecution.PortfolioRuntimeContext{
		SchemaVersion: 1, ContextID: "tmf-portfolio-runtime", Version: "1.0.0", TaskID: "portfolio-rehearsal", Mode: "development", Status: "rehearsal", Product: "TMF",
		StrategyID: "fixture", StrategyVersion: "1.0.0", StrategyStage: "experimental_paper", Lane: multidaypaper.DayLane, ExecutionSession: multidaypaper.DaySession,
		MaximumContracts: 1, PlannedLossTWD: 3960, RoundTripCostsTWD: 160, StopDistancePoints: 380, MaximumHoldingDays: 1,
		RegimePolicy: multidaypaper.IgnoreRegimeAfterEntry, HeldRegimes: []string{"Bull"}, RegimeThreshold: .7,
		OperationalReleaseID: "portfolio-rehearsal-fixture", StrategyStateReference: agentpaperexecution.PortfolioEvidenceRef{Path: "strategies/state/fixture/1.0.0.json", SHA256: hex.EncodeToString(stateDigest[:])}, RepositoryEvidence: []agentpaperexecution.PortfolioEvidenceRef{{Path: "workspace/evidence.yaml", SHA256: hex.EncodeToString(evidenceDigest[:])}},
		Simulation: true, BrokerOrders: false, AutomationInitialState: "PAUSED", LiveEffect: "none",
	})
	signalPath := filepath.Join(root, "signal.json")
	writeCommandJSON(t, signalPath, agentpaperexecution.PortfolioSignal{SchemaVersion: 1, StrategyID: "fixture", StrategyVersion: "1.0.0", TradingDate: "2026-09-23", ContractID: "TMF202610", Side: agentpaperexecution.Buy, ObservedAt: now, Regime: "Bull", RegimeConfidence: .8, Simulation: true, LiveEffect: "none"})
	dbPath := filepath.Join(root, "runtime.sqlite3")
	broker := &commandPortfolioBroker{now: now}
	result, err := rehearsePortfolioOpenWithBroker(context.Background(), portfolioRehearsalConfig{RepositoryRoot: root, DBPath: dbPath, ContextPath: contextPath, SignalPath: signalPath, InitializeIfMissing: true, Now: func() time.Time { return now }}, func(agentpaperexecution.ShioajiBrokerConfig) (agentpaperexecution.Broker, error) { return broker, nil })
	cycle, _ := result["cycle_id"].(string)
	if err != nil || result["status"] != "prepared_no_submit" || result["broker_order_created"] != false || result["transaction_authority"] != false || !strings.HasPrefix(cycle, "agent-paper-replay-20260923-") || broker.calls != 2 || broker.prepared != (agentpaperexecution.PreparedOrder{}) || !broker.cleaned {
		t.Fatalf("result=%+v broker=%+v err=%v", result, broker, err)
	}
	cleanupFailure := errors.New("cleanup failed")
	failingBroker := &commandPortfolioBroker{now: now, cleanupErr: cleanupFailure}
	_, err = rehearsePortfolioOpenWithBroker(context.Background(), portfolioRehearsalConfig{RepositoryRoot: root, DBPath: filepath.Join(root, "runtime-cleanup.sqlite3"), ContextPath: contextPath, SignalPath: signalPath, InitializeIfMissing: true, Now: func() time.Time { return now }}, func(agentpaperexecution.ShioajiBrokerConfig) (agentpaperexecution.Broker, error) {
		return failingBroker, nil
	})
	if !errors.Is(err, cleanupFailure) || !failingBroker.cleaned {
		t.Fatalf("cleanup failure was not propagated: cleaned=%v err=%v", failingBroker.cleaned, err)
	}
}

func TestActivePortfolioOpenRequiresProgramAndRecordsConfirmedFill(t *testing.T) {
	root := t.TempDir()
	now := time.Date(2026, 9, 23, 8, 47, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	copyFile := func(source, target string) {
		raw, err := os.ReadFile(source)
		if err != nil {
			t.Fatal(err)
		}
		if err = os.MkdirAll(filepath.Dir(target), 0o750); err != nil {
			t.Fatal(err)
		}
		if err = os.WriteFile(target, raw, 0o600); err != nil {
			t.Fatal(err)
		}
	}
	sourceRoot, _ := filepath.Abs(filepath.Join("..", ".."))
	copyFile(filepath.Join(sourceRoot, "rules", "calendars", "taifex-2026.json"), filepath.Join(root, "rules", "calendars", "taifex-2026.json"))
	evidence := []byte("status: frozen\n")
	evidencePath := filepath.Join(root, "workspace", "evidence.yaml")
	_ = os.MkdirAll(filepath.Dir(evidencePath), 0o750)
	_ = os.WriteFile(evidencePath, evidence, 0o600)
	evidenceDigest := sha256.Sum256(evidence)
	stateRaw, _ := json.Marshal(map[string]any{"strategy_id": "fixture", "version": "1.0.0", "stage": "experimental_paper"})
	statePath := filepath.Join(root, "strategies", "state", "fixture", "1.0.0.json")
	_ = os.MkdirAll(filepath.Dir(statePath), 0o750)
	_ = os.WriteFile(statePath, stateRaw, 0o600)
	stateDigest := sha256.Sum256(stateRaw)
	strategyPath := filepath.Join(root, "workspace", "automation", "runtime-control", "contexts", "fixture-active.json")
	_ = os.MkdirAll(filepath.Dir(strategyPath), 0o750)
	writeCommandJSON(t, strategyPath, agentpaperexecution.PortfolioRuntimeContext{
		SchemaVersion: 1, ContextID: "tmf-portfolio-runtime", Version: "1.0.0", TaskID: "fixture-paper", Mode: "paper", Status: "active", Product: "TMF",
		StrategyID: "fixture", StrategyVersion: "1.0.0", StrategyStage: "experimental_paper", Lane: multidaypaper.DayLane, ExecutionSession: multidaypaper.DaySession,
		MaximumContracts: 1, PlannedLossTWD: 3960, RoundTripCostsTWD: 160, StopDistancePoints: 380, MaximumHoldingDays: 1,
		RegimePolicy: multidaypaper.IgnoreRegimeAfterEntry, HeldRegimes: []string{"Sideway"}, RegimeThreshold: .7,
		OperationalReleaseID: "portfolio-rehearsal-active-fixture", StrategyStateReference: agentpaperexecution.PortfolioEvidenceRef{Path: "strategies/state/fixture/1.0.0.json", SHA256: hex.EncodeToString(stateDigest[:])}, RepositoryEvidence: []agentpaperexecution.PortfolioEvidenceRef{{Path: "workspace/evidence.yaml", SHA256: hex.EncodeToString(evidenceDigest[:])}},
		Simulation: true, BrokerOrders: true, AutomationInitialState: "ACTIVE", LiveEffect: "none",
	})
	strategyRaw, _ := os.ReadFile(strategyPath)
	strategyDigest := sha256.Sum256(strategyRaw)
	programPath := filepath.Join(root, "workspace", "automation", "runtime-control", "contexts", "portfolio-active.json")
	image := "example.invalid/runtime@sha256:" + strings.Repeat("d", 64)
	writeCommandJSON(t, programPath, agentpaperexecution.PortfolioProgramContext{
		SchemaVersion: 1, ContextID: "tmf-portfolio-program", Version: "1.0.0", TaskID: "portfolio-active", Mode: "paper", Status: "active", Product: "TMF", OperationalReleaseID: "portfolio-rehearsal-active-fixture",
		ExactImageDigest: image, NotBefore: now.Add(-time.Hour), ExpiresAt: now.AddDate(1, 0, 0), StrategyContexts: []agentpaperexecution.PortfolioEvidenceRef{{Path: "workspace/automation/runtime-control/contexts/fixture-active.json", SHA256: hex.EncodeToString(strategyDigest[:])}}, Simulation: true, BrokerOrders: true, AutomationInitialState: "ACTIVE", LiveEffect: "none",
	})
	programRaw, _ := os.ReadFile(programPath)
	dbPath := filepath.Join(root, "runtime.sqlite3")
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	if err = store.InitializePortfolioRehearsalRelease(context.Background(), opsruntime.PortfolioRehearsalReleaseInput{ReleaseID: "portfolio-rehearsal-active-fixture", ContextPath: "workspace/context/portfolio-active.json", ContextSHA256: hex.EncodeToString(sha256Sum(programRaw)), At: now}); err != nil {
		t.Fatal(err)
	}
	_ = store.Close()
	signalPath := filepath.Join(root, "signal.json")
	writeCommandJSON(t, signalPath, agentpaperexecution.PortfolioSignal{SchemaVersion: 1, StrategyID: "fixture", StrategyVersion: "1.0.0", TradingDate: "2026-09-23", ContractID: "TMF202610", Side: agentpaperexecution.Buy, ObservedAt: now.Add(-time.Minute), Regime: "Sideway", RegimeConfidence: .8, Simulation: true, LiveEffect: "none"})
	broker := &activeCommandPortfolioBroker{now: now}
	result, err := openPortfolioWithBroker(context.Background(), portfolioActiveConfig{RepositoryRoot: root, DBPath: dbPath, ProgramContextPath: programPath, SignalPath: signalPath, RunningImageDigest: image, Now: func() time.Time { return now }}, func(agentpaperexecution.ShioajiBrokerConfig) (agentpaperexecution.Broker, error) { return broker, nil })
	if err != nil || result["status"] != "filled" || result["broker_order_created"] != true || result["transaction_authority"] != true || result["day_lane_flat"] != false || !broker.submitted {
		t.Fatalf("result=%+v broker=%+v err=%v", result, broker, err)
	}
	reader, err := opsruntime.OpenReadOnly(context.Background(), dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	ledger, found, err := reader.PortfolioLedger(context.Background())
	if err != nil || !found || ledger.State.Book().Day == nil || ledger.Pending != nil {
		t.Fatalf("ledger=%+v found=%v err=%v", ledger, found, err)
	}
}

func TestPortfolioExchangeDateUsesExchangeCalendarAcrossFridayNight(t *testing.T) {
	root, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	zone := time.FixedZone("Asia/Taipei", 8*60*60)
	for _, at := range []time.Time{
		time.Date(2026, 9, 18, 15, 0, 0, 0, zone),
		time.Date(2026, 9, 19, 4, 55, 0, 0, zone),
	} {
		result, resolveErr := portfolioExchangeDate(root, "night", at)
		if resolveErr != nil || result["trading_date"] != "2026-09-21" {
			t.Fatalf("at=%s result=%+v err=%v", at, result, resolveErr)
		}
	}
}

func TestPortfolioExchangeDateReturnsClosedOutsideLongHolidayNightWindow(t *testing.T) {
	root, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	zone := time.FixedZone("Asia/Taipei", 8*60*60)
	result, resolveErr := portfolioExchangeDate(
		root,
		"night",
		time.Date(2026, 9, 28, 15, 0, 0, 0, zone),
	)
	if resolveErr != nil || result["status"] != "closed_session" || result["session"] != "night" {
		t.Fatalf("result=%+v err=%v", result, resolveErr)
	}
	if _, exists := result["trading_date"]; exists {
		t.Fatalf("closed session exposed a trading date: %+v", result)
	}
}

func sha256Sum(raw []byte) []byte {
	digest := sha256.Sum256(raw)
	return digest[:]
}

func writeCommandJSON(t *testing.T, path string, value any) {
	t.Helper()
	raw, err := json.MarshalIndent(value, "", "  ")
	if err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(path, append(raw, '\n'), 0o600); err != nil {
		t.Fatal(err)
	}
}
