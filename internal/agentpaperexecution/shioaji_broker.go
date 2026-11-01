package agentpaperexecution

import (
	"bytes"
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/hosttool"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
)

type ShioajiBrokerConfig struct {
	RepositoryRoot   string
	WorkspaceRoot    string
	CycleID          string
	TaskID           string
	Now              func() time.Time
	HostTool         HostToolRunner
	RiskReducingOnly bool
	RehearsalOnly    bool
	ReadOnly         bool
}

type ShioajiBroker struct {
	repositoryRoot    string
	workspaceRoot     string
	hostTool          HostToolRunner
	contextPath       string
	marketContextPath string
	cycleID           string
	taskID            string
	now               func() time.Time
	riskReducingOnly  bool
	rehearsalOnly     bool
	readOnly          bool
	observationNonce  string
	observationFiles  []string
}

func NewShioajiBroker(config ShioajiBrokerConfig) (*ShioajiBroker, error) {
	root, err := filepath.Abs(config.RepositoryRoot)
	if err != nil || strings.TrimSpace(config.WorkspaceRoot) == "" || config.CycleID == "" || config.TaskID == "" {
		return nil, ErrInvalidRequest
	}
	workspace, err := filepath.Abs(config.WorkspaceRoot)
	if err != nil {
		return nil, ErrInvalidRequest
	}
	hostTool := config.HostTool
	if hostTool == nil {
		hostTool, err = newHostToolRunner()
		if err != nil {
			return nil, fmt.Errorf("host Broker Tool unavailable: %w", err)
		}
	}
	if config.Now == nil {
		config.Now = time.Now
	}
	adapter := &ShioajiBroker{repositoryRoot: root, workspaceRoot: workspace, hostTool: hostTool, contextPath: filepath.Join(workspace, "automation", "agent-paper-broker-context.json"), marketContextPath: filepath.Join(workspace, "automation", "agent-paper-market-context.json"), cycleID: config.CycleID, taskID: config.TaskID, now: config.Now}
	adapter.riskReducingOnly = config.RiskReducingOnly
	adapter.rehearsalOnly = config.RehearsalOnly
	adapter.readOnly = config.ReadOnly
	if config.RiskReducingOnly && config.RehearsalOnly || config.ReadOnly && (config.RiskReducingOnly || config.RehearsalOnly) {
		return nil, ErrInvalidRequest
	}
	if config.RiskReducingOnly || config.RehearsalOnly || config.ReadOnly {
		var nonce [12]byte
		if _, err := rand.Read(nonce[:]); err != nil {
			return nil, err
		}
		kind := "safety"
		if config.RehearsalOnly {
			kind = "rehearsal"
			adapter.marketContextPath = filepath.Join(workspace, "automation", "agent-paper-rehearsal-market-"+hex.EncodeToString(nonce[:])+".json")
		}
		if config.ReadOnly {
			kind = "observation"
			adapter.observationNonce = hex.EncodeToString(nonce[:])
			adapter.marketContextPath = filepath.Join(workspace, "automation", "agent-paper-observation-market-"+adapter.observationNonce+".json")
		}
		adapter.contextPath = filepath.Join(workspace, "automation", "agent-paper-"+kind+"-"+hex.EncodeToString(nonce[:])+".json")
	}
	if err = adapter.ensureContext(); err != nil {
		return nil, err
	}
	if !config.RiskReducingOnly {
		if err = adapter.ensureMarketContext(); err != nil {
			if config.ReadOnly {
				_ = adapter.Cleanup()
			}
			return nil, err
		}
	}
	return adapter, nil
}

func (b *ShioajiBroker) OpeningObservation(ctx context.Context, contract, tradingDate string) (OpeningObservation, error) {
	if contract != "TMFR1" || tradingDate != b.now().In(agentTaipei()).Format(time.DateOnly) {
		return OpeningObservation{}, ErrInvalidRequest
	}
	output := filepath.Join(b.workspaceRoot, "data", "market", "realtime", b.cycleID+"-opening-observation.json")
	result, err := b.runTool(ctx, "market", "opening-observation", "--product", "TMF", "--contract", contract, "--date", tradingDate, "--context", b.marketContextPath, "--output", output, "--format", "json")
	if err != nil {
		return OpeningObservation{}, err
	}
	readOnly, _ := boolValue(result.Data, "read_only")
	accountQueries, _ := boolValue(result.Data, "account_queries")
	completed, _ := boolValue(result.Data, "completed")
	orderEffect, _ := stringValue(result.Data, "order_effect")
	observedRaw, observedOK := stringValue(result.Data, "observed_at")
	evaluatedRaw, evaluatedOK := stringValue(result.Data, "evaluated_at")
	deliveryMonth, monthOK := stringValue(result.Data, "delivery_month")
	open, openOK := numberValue(result.Data, "open")
	closeValue, closeOK := numberValue(result.Data, "close")
	observedAt, observedErr := time.Parse(time.RFC3339Nano, observedRaw)
	evaluatedAt, evaluatedErr := time.Parse(time.RFC3339Nano, evaluatedRaw)
	if !readOnly || accountQueries || orderEffect != "none" || !completed || !observedOK || !evaluatedOK || !monthOK || len(deliveryMonth) != 6 || !openOK || !closeOK || open <= 0 || closeValue <= 0 || observedErr != nil || evaluatedErr != nil {
		return OpeningObservation{}, ErrBrokerStateUnknown
	}
	return OpeningObservation{Contract: contract, DeliveryMonth: deliveryMonth, ObservedAt: observedAt, EvaluatedAt: evaluatedAt, Open: open, Close: closeValue, Completed: true}, nil
}

func (b *ShioajiBroker) ReferencePrice(ctx context.Context, contract string) (float64, error) {
	if contract != "TMFR1" {
		return 0, ErrInvalidRequest
	}
	result, err := b.run(ctx, "simulation-instrument", "--context", b.contextPath, "--contract", contract, "--format", "json")
	if err != nil {
		return 0, err
	}
	instrument, ok := result.Data["instrument"].(map[string]any)
	if !ok {
		return 0, ErrBrokerStateUnknown
	}
	reference, ok := numberValue(instrument, "reference")
	if !ok || reference <= 0 {
		return 0, ErrBrokerStateUnknown
	}
	return reference, nil
}

func (b *ShioajiBroker) Snapshot(ctx context.Context, cycleID string) (AccountSnapshot, error) {
	return b.snapshot(ctx, cycleID, false)
}

func (b *ShioajiBroker) SnapshotForNewRisk(ctx context.Context, cycleID string) (AccountSnapshot, error) {
	return b.snapshot(ctx, cycleID, true)
}

func (b *ShioajiBroker) snapshot(ctx context.Context, cycleID string, checkOrders bool) (AccountSnapshot, error) {
	if cycleID != b.cycleID {
		return AccountSnapshot{}, ErrInvalidRequest
	}
	output := b.observationOutput("risk/snapshots", "-simulation-"+b.now().Format("20060102T150405.000000000")+".json")
	defer os.Remove(output)
	arguments := []string{"--context", b.contextPath, "--output", output, "--format", "json"}
	if checkOrders {
		arguments = append(arguments, "--check-orders")
	}
	result, err := b.run(ctx, "simulation-snapshot", arguments...)
	if err != nil {
		return AccountSnapshot{}, err
	}
	artifact, ok := stringValue(result.Data, "artifact")
	if !ok || !matchesPaperArtifactPath(artifact, output, b.workspaceRoot) {
		return AccountSnapshot{}, fmt.Errorf("%w: simulation snapshot artifact path mismatch", ErrBrokerStateUnknown)
	}
	raw, err := os.ReadFile(output)
	if err != nil {
		return AccountSnapshot{}, err
	}
	var snapshot simulationSnapshot
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if err = decoder.Decode(&snapshot); err != nil || snapshot.SchemaVersion != 1 || snapshot.SnapshotID == "" || snapshot.SourceTool != "broker" || !snapshot.Verified || snapshot.Environment != "simulation" || !snapshot.Simulation || snapshot.ProductionAccessed || snapshot.TestFixture || !snapshot.IdentifiersRedacted || snapshot.ActiveStopConditions == nil || snapshot.OrderCount < 0 || snapshot.ActiveOrderCount < 0 || snapshot.UnknownOrderCount < 0 || snapshot.ActiveOrderCount > snapshot.OrderCount || snapshot.UnknownOrderCount > snapshot.OrderCount || checkOrders && !snapshot.OrdersVerified {
		return AccountSnapshot{}, fmt.Errorf("%w: simulation snapshot artifact invalid", ErrBrokerStateUnknown)
	}
	asOf, err := time.Parse(time.RFC3339Nano, snapshot.AsOf)
	if err != nil {
		return AccountSnapshot{}, fmt.Errorf("%w: simulation snapshot timestamp invalid", ErrBrokerStateUnknown)
	}
	summary, err := simulationTMFAccount(snapshot.Positions)
	if err != nil {
		return AccountSnapshot{}, fmt.Errorf("%w: simulation snapshot position invalid", ErrBrokerStateUnknown)
	}
	if snapshot.CurrentTotalContracts != summary.TotalContracts {
		return AccountSnapshot{}, fmt.Errorf("%w: simulation snapshot position total mismatch", ErrBrokerStateUnknown)
	}
	brokerEquity, brokerAvailable, marginErr := simulationMarginFacts(snapshot)
	if marginErr != nil {
		return AccountSnapshot{}, fmt.Errorf("%w: simulation snapshot margin invalid", ErrBrokerStateUnknown)
	}
	// Existing day Paper remains bound to its approved TWD 200,000 mandate.
	// The actual simulation account values are separate inputs for the future
	// account-wide portfolio gate; callers cannot silently swap the two bases.
	equity, available, err := simulationPaperAccountFacts(snapshot.DailyRealizedPNL, summary.PNL, summary.TotalContracts)
	if err != nil {
		return AccountSnapshot{}, fmt.Errorf("%w: Paper mandate margin invalid", ErrBrokerStateUnknown)
	}
	return AccountSnapshot{SnapshotID: snapshot.SnapshotID, Verified: true, AsOf: asOf, EquityTWD: equity, AccountHighWaterTWD: math.Max(paperriskCapitalTWD, equity), AvailableMarginTWD: available, BrokerEquityTWD: brokerEquity, BrokerAvailableTWD: brokerAvailable, Position: summary.Position, CurrentTotalContracts: summary.TotalContracts, NetByContract: copyContractNet(summary.NetByContract), MarkByContract: copyContractMarks(summary.MarkByContract), OrdersVerified: snapshot.OrdersVerified, ActiveOrderCount: snapshot.ActiveOrderCount, UnknownOrderCount: snapshot.UnknownOrderCount, DailyRealizedPNLTWD: snapshot.DailyRealizedPNL, DailyUnrealizedPNLTWD: summary.PNL, ActiveStopConditions: append([]string{}, snapshot.ActiveStopConditions...), PositionProduct: summary.Product, PositionContract: summary.Contract, AverageEntryPriceTWD: summary.EntryPrice, MarkPriceTWD: summary.MarkPrice}, nil
}

func simulationPaperAccountFacts(dailyRealizedPNLTWD, unrealizedPNLTWD float64, totalContracts int) (float64, float64, error) {
	if math.IsNaN(dailyRealizedPNLTWD) || math.IsInf(dailyRealizedPNLTWD, 0) || math.IsNaN(unrealizedPNLTWD) || math.IsInf(unrealizedPNLTWD, 0) || totalContracts < 0 || totalContracts > multidaypaper.MaximumObservedContracts {
		return 0, 0, ErrBrokerStateUnknown
	}
	equity := paperriskCapitalTWD + dailyRealizedPNLTWD + unrealizedPNLTWD
	available := equity - float64(totalContracts)*31_800
	if math.IsNaN(equity) || math.IsInf(equity, 0) || math.IsNaN(available) || math.IsInf(available, 0) {
		return 0, 0, ErrBrokerStateUnknown
	}
	if available < 0 {
		available = 0
	}
	return equity, available, nil
}

func simulationMarginFacts(snapshot simulationSnapshot) (float64, float64, error) {
	// Shioaji simulation margin is observation-only. The approved Paper mandate
	// below remains the sole capital authority; malformed negative/non-finite
	// Broker values still fail closed.
	equity, available := snapshot.EquityAmount, snapshot.AvailableMargin
	if math.IsNaN(equity) || math.IsInf(equity, 0) || equity < 0 || math.IsNaN(available) || math.IsInf(available, 0) || available < 0 {
		return 0, 0, ErrBrokerStateUnknown
	}
	return equity, available, nil
}

func (b *ShioajiBroker) IntradayQuote(ctx context.Context) (agentpaper.MarketQuote, error) {
	output := b.observationOutput("data/market/realtime", "-intraday-quote.json")
	result, err := b.runTool(ctx, "market", "quote", "--product", "TMF", "--contract", "TMFR1", "--max-age-seconds", "300", "--context", b.marketContextPath, "--output", output, "--format", "json")
	if err != nil {
		return agentpaper.MarketQuote{}, err
	}
	readOnly, _ := boolValue(result.Data, "read_only")
	accountQueries, _ := boolValue(result.Data, "account_queries")
	orderEffect, _ := stringValue(result.Data, "order_effect")
	artifact, artifactOK := stringValue(result.Data, "artifact")
	if !readOnly || accountQueries || orderEffect != "none" || !artifactOK || !matchesPaperArtifactPath(artifact, output, b.workspaceRoot) {
		return agentpaper.MarketQuote{}, ErrBrokerStateUnknown
	}
	raw, err := os.ReadFile(output)
	if err != nil {
		return agentpaper.MarketQuote{}, err
	}
	defer os.Remove(output)
	var payload brokerEnvelope
	if json.Unmarshal(raw, &payload) != nil || payload.SchemaVersion != "1" || payload.Tool != "market" || payload.Command != "quote" || payload.Status != "ok" {
		return agentpaper.MarketQuote{}, ErrBrokerStateUnknown
	}
	storedObservation, ok := payload.Data["observation"].(map[string]any)
	if !ok {
		return agentpaper.MarketQuote{}, ErrBrokerStateUnknown
	}
	contract, contractOK := stringValue(storedObservation, "contract")
	deliveryMonth, monthOK := stringValue(storedObservation, "delivery_month")
	observedRaw, observedOK := stringValue(storedObservation, "observed_at")
	open, openOK := numberValue(storedObservation, "open")
	high, highOK := numberValue(storedObservation, "high")
	low, lowOK := numberValue(storedObservation, "low")
	last, lastOK := numberValue(storedObservation, "last")
	storedFresh, freshOK := boolValue(storedObservation, "fresh")
	observedAt, parseErr := time.Parse(time.RFC3339Nano, observedRaw)
	if !contractOK || contract != "TMFR1" || !monthOK || len(deliveryMonth) != 6 || !observedOK || parseErr != nil || !openOK || !highOK || !lowOK || !lastOK || !freshOK || !storedFresh {
		return agentpaper.MarketQuote{}, ErrBrokerStateUnknown
	}
	return agentpaper.MarketQuote{Verified: true, Contract: contract, DeliveryMonth: deliveryMonth, ObservedAt: observedAt, Open: open, High: high, Low: low, Last: last}, nil
}

const paperriskCapitalTWD = paperrisk.TMFCapitalTWD

func (b *ShioajiBroker) Submit(ctx context.Context, order AuthorizedOrder) (OrderStatus, error) {
	if b.rehearsalOnly || b.readOnly {
		return OrderStatus{}, ErrInvalidRequest
	}
	prepared, err := b.PrepareOrder(order)
	if err != nil {
		return OrderStatus{}, err
	}
	return b.SubmitPrepared(ctx, prepared)
}

func (b *ShioajiBroker) PrepareOrder(order AuthorizedOrder) (PreparedOrder, error) {
	if err := b.validateOrder(order); err != nil {
		return PreparedOrder{}, err
	}
	authorizationPath := filepath.Join(b.workspaceRoot, "execution", "authorizations", order.ClientOrderID+".json")
	if err := b.ensureAuthorization(authorizationPath, order); err != nil {
		return PreparedOrder{}, err
	}
	raw, err := os.ReadFile(authorizationPath)
	if err != nil {
		return PreparedOrder{}, err
	}
	digest := sha256.Sum256(raw)
	return PreparedOrder{ClientOrderID: order.ClientOrderID, AuthorizationSHA256: hex.EncodeToString(digest[:])}, nil
}

func (b *ShioajiBroker) SubmitPrepared(ctx context.Context, prepared PreparedOrder) (OrderStatus, error) {
	if b.rehearsalOnly || b.readOnly {
		return OrderStatus{}, ErrInvalidRequest
	}
	if !validClientOrderID(prepared.ClientOrderID, b.cycleID) || !sha256Pattern.MatchString(prepared.AuthorizationSHA256) {
		return OrderStatus{}, ErrInvalidRequest
	}
	authorizationPath := filepath.Join(b.workspaceRoot, "execution", "authorizations", prepared.ClientOrderID+".json")
	raw, err := os.ReadFile(authorizationPath)
	if err != nil {
		return OrderStatus{}, err
	}
	digest := sha256.Sum256(raw)
	if hex.EncodeToString(digest[:]) != prepared.AuthorizationSHA256 {
		return OrderStatus{}, ErrBrokerStateUnknown
	}
	result, err := b.run(ctx, "execution-submit", "--context", b.contextPath, "--authorization", authorizationPath, "--client-order-id", prepared.ClientOrderID, "--confirm-simulation", "--format", "json")
	if err != nil {
		return OrderStatus{ClientOrderID: prepared.ClientOrderID}, err
	}
	return orderStatus(result.Data, prepared.ClientOrderID, false)
}

func (b *ShioajiBroker) DiscardPrepared(prepared PreparedOrder) error {
	if b.readOnly {
		return ErrInvalidRequest
	}
	if !validClientOrderID(prepared.ClientOrderID, b.cycleID) || !sha256Pattern.MatchString(prepared.AuthorizationSHA256) || b.KnownOrder(prepared.ClientOrderID) {
		return ErrBrokerStateUnknown
	}
	path := filepath.Join(b.workspaceRoot, "execution", "authorizations", prepared.ClientOrderID+".json")
	raw, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	digest := sha256.Sum256(raw)
	if hex.EncodeToString(digest[:]) != prepared.AuthorizationSHA256 {
		return ErrBrokerStateUnknown
	}
	return os.Remove(path)
}

func (b *ShioajiBroker) Status(ctx context.Context, clientOrderID string) (OrderStatus, error) {
	if !validClientOrderID(clientOrderID, b.cycleID) {
		return OrderStatus{}, ErrInvalidRequest
	}
	result, err := b.run(ctx, "execution-status", "--context", b.contextPath, "--client-order-id", clientOrderID, "--refresh", "--format", "json")
	if err != nil {
		return OrderStatus{ClientOrderID: clientOrderID}, err
	}
	return orderStatus(result.Data, clientOrderID, true)
}

func (b *ShioajiBroker) Reconcile(ctx context.Context, clientOrderID string) (OrderStatus, error) {
	if !validClientOrderID(clientOrderID, b.cycleID) {
		return OrderStatus{}, ErrInvalidRequest
	}
	result, err := b.run(ctx, "execution-reconcile", "--context", b.contextPath, "--client-order-id", clientOrderID, "--refresh", "--format", "json")
	if err != nil {
		return OrderStatus{ClientOrderID: clientOrderID}, err
	}
	matched, _ := boolValue(result.Data, "matched")
	verified, _ := boolValue(result.Data, "external_state_verified")
	status, err := orderStatus(result.Data, clientOrderID, verified && matched)
	if err != nil || !matched {
		return status, ErrBrokerStateUnknown
	}
	return status, nil
}

func (b *ShioajiBroker) Cancel(ctx context.Context, clientOrderID string) (OrderStatus, error) {
	if !validClientOrderID(clientOrderID, b.cycleID) {
		return OrderStatus{}, ErrInvalidRequest
	}
	result, err := b.run(ctx, "execution-cancel", "--context", b.contextPath, "--client-order-id", clientOrderID, "--confirm-simulation", "--format", "json")
	if err != nil {
		return OrderStatus{ClientOrderID: clientOrderID}, err
	}
	return orderStatus(result.Data, clientOrderID, true)
}

func (b *ShioajiBroker) KnownOrder(clientOrderID string) bool {
	return KnownPaperOrder(b.workspaceRoot, b.cycleID, clientOrderID)
}

// KnownPaperOrder reports whether the Broker Tool has a durable request for
// clientOrderID in cycleID: the same evidence KnownOrder reads, for callers
// that only need to know an identity is spent and must not open a Broker.
func KnownPaperOrder(workspaceRoot, cycleID, clientOrderID string) bool {
	if !validClientOrderID(clientOrderID, cycleID) {
		return false
	}
	path := filepath.Join(workspaceRoot, "broker", "executions", clientOrderID, "request.json")
	info, err := os.Stat(path)
	return err == nil && info.Mode().IsRegular()
}

func (b *ShioajiBroker) Cleanup() error {
	if b.readOnly {
		var result error
		for _, path := range append([]string{b.contextPath, b.marketContextPath}, b.observationFiles...) {
			if err := os.Remove(path); err != nil && !errors.Is(err, os.ErrNotExist) {
				result = errors.Join(result, err)
			}
		}
		return result
	}
	if b.rehearsalOnly {
		var result error
		targets := []string{b.contextPath, b.marketContextPath, filepath.Join(b.workspaceRoot, "data", "market", "realtime", b.cycleID+"-opening-observation.json")}
		for _, suffix := range paperExecutionOrderSuffixes {
			clientOrderID := b.cycleID + "-" + suffix
			if b.KnownOrder(clientOrderID) {
				result = errors.Join(result, ErrBrokerStateUnknown)
				continue
			}
			targets = append(targets, filepath.Join(b.workspaceRoot, "execution", "authorizations", clientOrderID+".json"))
		}
		for _, path := range targets {
			if err := os.Remove(path); err != nil && !errors.Is(err, os.ErrNotExist) {
				result = errors.Join(result, err)
			}
		}
		return result
	}
	if b.riskReducingOnly {
		// The independent safety process owns only its context. Removing the
		// session's context or execution files races the primary close/reconcile.
		err := os.Remove(b.contextPath)
		if errors.Is(err, os.ErrNotExist) {
			return nil
		}
		return err
	}
	targets := []string{
		b.contextPath,
		filepath.Join(b.workspaceRoot, "automation", "agent-paper-market-context.json"),
		filepath.Join(b.workspaceRoot, "data", "market", "realtime", b.cycleID+"-opening-observation.json"),
	}
	for _, suffix := range paperExecutionOrderSuffixes {
		targets = append(targets,
			filepath.Join(b.workspaceRoot, "execution", "authorizations", b.cycleID+"-"+suffix+".json"),
			filepath.Join(b.workspaceRoot, "broker", "executions", b.cycleID+"-"+suffix),
		)
	}
	realtimeMatches, err := filepath.Glob(filepath.Join(b.workspaceRoot, "data", "market", "realtime", b.cycleID+"-*"))
	if err != nil {
		return err
	}
	targets = append(targets, realtimeMatches...)
	snapshotMatches, err := filepath.Glob(filepath.Join(b.workspaceRoot, "risk", "snapshots", b.cycleID+"-simulation-*.json"))
	if err != nil {
		return err
	}
	targets = append(targets, snapshotMatches...)
	root := filepath.Clean(b.workspaceRoot) + string(filepath.Separator)
	for _, target := range targets {
		clean := filepath.Clean(target)
		if !strings.HasPrefix(clean, root) {
			return ErrBrokerStateUnknown
		}
		if err = os.RemoveAll(clean); err != nil {
			return err
		}
	}
	return nil
}

func (b *ShioajiBroker) validateOrder(order AuthorizedOrder) error {
	if b.readOnly {
		return ErrInvalidRequest
	}
	if b.riskReducingOnly && order.PositionEffect != Close {
		return ErrInvalidRequest
	}
	validOpen := order.PositionEffect == Open && order.PriceType == "LMT" && order.TimeInForce == "ROD" && order.LimitPrice > 0
	validClose := order.PositionEffect == Close && order.PriceType == "MKT" && order.TimeInForce == "IOC" && order.LimitPrice == 0
	if order.CycleID != b.cycleID || !validClientOrderID(order.ClientOrderID, b.cycleID) || order.Contract != "TMFR1" || (order.Side != Buy && order.Side != Sell) || order.Quantity != 1 || (!validOpen && !validClose) || !order.RiskDecision.Allowed() || !order.RiskDecision.Evidence().Present() {
		return ErrInvalidRequest
	}
	return nil
}

func (b *ShioajiBroker) ensureContext() error {
	payload := map[string]any{"task_id": b.taskID, "mode": "simulation", "status": "active", "test_only": true, "products": []string{"TMF"}, "trading": true, "execution_authorization_ttl_minutes": 15}
	if b.riskReducingOnly {
		payload["risk_reducing_only"] = true
		payload["execution_cycle_id"] = b.cycleID
	}
	if b.rehearsalOnly {
		payload["rehearsal_only"] = true
		payload["trading"] = false
		payload["execution_cycle_id"] = b.cycleID
	}
	if b.readOnly {
		payload["trading"] = false
	}
	return writeImmutableOrEqual(b.contextPath, payload)
}

// Read-only capture owns only nonce-bound transport files, never the session's
// Context, authorizations, requests, or another capture's artifacts.
func (b *ShioajiBroker) observationOutput(directory, suffix string) string {
	prefix := b.cycleID
	if b.readOnly {
		prefix += "-observation-" + b.observationNonce
	}
	path := filepath.Join(b.workspaceRoot, filepath.FromSlash(directory), prefix+suffix)
	if b.readOnly {
		b.observationFiles = append(b.observationFiles, path)
	}
	return path
}

// BindExecutionOwner obtains ownership from the Broker's verified request,
// authorization and event chain. It grants no opening-order capability.
func (b *ShioajiBroker) BindExecutionOwner(ctx context.Context) error {
	if !b.riskReducingOnly {
		return ErrInvalidRequest
	}
	evidence, err := b.executionEvidence(ctx)
	if err != nil {
		return err
	}
	owner, found := stringValue(evidence, "task_id")
	if !found || owner == "" || owner == b.taskID {
		return nil
	}
	replacement, err := NewShioajiBroker(ShioajiBrokerConfig{RepositoryRoot: b.repositoryRoot, WorkspaceRoot: b.workspaceRoot, CycleID: b.cycleID, TaskID: owner, Now: b.now, HostTool: b.hostTool, RiskReducingOnly: true})
	if err != nil {
		return err
	}
	if err = b.Cleanup(); err != nil {
		_ = replacement.Cleanup()
		return err
	}
	*b = *replacement
	return nil
}

func (b *ShioajiBroker) ExecutionTaskID() string { return b.taskID }

// VerifyCancelledClose combines external terminal proof with the existing
// hash-verified request/authorization evidence. Evidence alone is not an
// external status query, and cannot authorize a replacement order.
func (b *ShioajiBroker) VerifyCancelledClose(ctx context.Context, id string, side Side) error {
	if b.readOnly || b.rehearsalOnly || side != Buy && side != Sell || !validClientOrderID(id, b.cycleID) {
		return ErrInvalidRequest
	}
	status, err := b.Status(ctx, id)
	if err != nil || !validOrderIdentity(status, id) || status.State != "cancelled" || status.Filled || status.FilledQuantity != 0 || !status.ExternalVerified {
		return errors.Join(ErrBrokerStateUnknown, err)
	}
	reconciled, err := b.Reconcile(ctx, id)
	if err != nil || !validOrderIdentity(reconciled, id) || reconciled.State != "cancelled" || reconciled.Filled || reconciled.FilledQuantity != 0 || !reconciled.ExternalVerified || reconciled.RequestSHA256 != status.RequestSHA256 {
		return errors.Join(ErrBrokerStateUnknown, err)
	}
	evidence, err := b.executionEvidence(ctx)
	if err != nil || evidence["task_id"] != b.taskID {
		return errors.Join(ErrBrokerStateUnknown, err)
	}
	for _, item := range evidence["records"].([]any) {
		record := item.(map[string]any) // executionEvidence validates every record.
		if record["client_order_id"] != id {
			continue
		}
		order, ok := record["order"].(map[string]any)
		quantity, quantityOK := numberValue(order, "quantity")
		price, priceOK := numberValue(order, "price")
		requestSHA, _ := stringValue(record, "request_sha256")
		authorizationSHA, _ := stringValue(record, "authorization_sha256")
		if !ok || record["task_id"] != b.taskID || !sha256Pattern.MatchString(requestSHA) || requestSHA != status.RequestSHA256 || !sha256Pattern.MatchString(authorizationSHA) ||
			order["product"] != "TMF" || order["contract"] != "TMFR1" || order["action"] != string(side) || order["position_effect"] != "Close" || !quantityOK || quantity != 1 ||
			order["price_type"] != "MKT" || order["time_in_force"] != "IOC" || !priceOK || price != 0 {
			return ErrBrokerStateUnknown
		}
		return nil
	}
	return ErrBrokerStateUnknown
}

func (b *ShioajiBroker) executionEvidence(ctx context.Context) (map[string]any, error) {
	result, err := b.run(ctx, "execution-evidence", "--context", b.contextPath, "--cycle-id", b.cycleID, "--format", "json")
	if err != nil {
		return nil, err
	}
	if result.Data["cycle_id"] != b.cycleID || result.Data["simulation"] != true || result.Data["read_only"] != true {
		return nil, ErrBrokerStateUnknown
	}
	records, ok := result.Data["records"].([]any)
	if !ok || len(records) > len(paperExecutionOrderSuffixes) {
		return nil, ErrBrokerStateUnknown
	}
	owner, _ := stringValue(result.Data, "task_id")
	if len(records) > 0 && owner == "" {
		return nil, ErrBrokerStateUnknown
	}
	seen := map[string]bool{}
	for _, item := range records {
		record, ok := item.(map[string]any)
		if !ok {
			return nil, ErrBrokerStateUnknown
		}
		id, _ := stringValue(record, "client_order_id")
		if !validClientOrderID(id, b.cycleID) || seen[id] || record["task_id"] != owner {
			return nil, ErrBrokerStateUnknown
		}
		seen[id] = true
	}
	return result.Data, nil
}

func (b *ShioajiBroker) ArchiveExecutionEvidence(ctx context.Context, journal Journal) error {
	data, err := b.executionEvidence(ctx)
	if err != nil {
		return err
	}
	return journal.Record(ctx, "agent_execution_evidence_archived", data, b.now())
}

func (b *ShioajiBroker) ensureMarketContext() error {
	payload := map[string]any{"status": "active", "realtime_market_data": map[string]any{"source": "sinopac_shioaji", "environment": "production_market_data", "read_only_login_approved": true, "account_queries": false, "trading": false, "subscribe_trade": false}}
	return writeImmutableOrEqual(b.marketContextPath, payload)
}

func (b *ShioajiBroker) ensureAuthorization(path string, order AuthorizedOrder) error {
	now := b.now().In(time.FixedZone("Asia/Taipei", 8*60*60))
	payload := map[string]any{
		"schema_version": 1, "authorization_id": "go-risk-" + digestText(order.ClientOrderID)[:20], "source_tool": "risk", "authorized": true, "overridable": false,
		"issued_at": brokerAuthorizationTime(now), "expires_at": brokerAuthorizationTime(now.Add(15 * time.Minute)), "task_id": b.taskID, "mode": "simulation",
		"order": map[string]any{"product": "TMF", "contract": order.Contract, "action": string(order.Side), "position_effect": string(order.PositionEffect), "quantity": 1, "price_type": order.PriceType, "price": order.LimitPrice, "time_in_force": order.TimeInForce, "estimated_margin": 31_800},
		"risk":  map[string]any{"reason_code": order.RiskDecision.ReasonCode(), "state": string(order.RiskDecision.RiskState()), "evidence": map[string]any{"kind": order.RiskDecision.Evidence().Kind(), "path": order.RiskDecision.Evidence().Path(), "sha256": order.RiskDecision.Evidence().SHA256()}},
	}
	requestPath := filepath.Join(b.workspaceRoot, "broker", "executions", order.ClientOrderID, "request.json")
	return writeRefreshableAuthorization(path, requestPath, payload, now)
}

func brokerAuthorizationTime(value time.Time) string {
	return value.Truncate(time.Second).Format("2006-01-02T15:04:05Z07:00")
}

type brokerResult struct {
	Data map[string]any
}

func (b *ShioajiBroker) run(ctx context.Context, command string, arguments ...string) (brokerResult, error) {
	allowed := map[string]bool{"simulation-instrument": true, "simulation-snapshot": true, "simulation-profit-loss": true, "execution-submit": true, "execution-status": true, "execution-reconcile": true, "execution-cancel": true, "execution-evidence": true}
	if !allowed[command] {
		return brokerResult{}, ErrInvalidRequest
	}
	return b.runTool(ctx, "broker", command, arguments...)
}

func (b *ShioajiBroker) runTool(ctx context.Context, tool, command string, arguments ...string) (brokerResult, error) {
	if b.readOnly && !(tool == "broker" && command == "simulation-snapshot" || tool == "market" && command == "quote") {
		return brokerResult{}, ErrInvalidRequest
	}
	result, err := b.hostTool.Run(ctx, tool, append([]string{command}, arguments...)...)
	if err != nil {
		return brokerResult{}, fmt.Errorf("host Broker Tool unavailable: %w", err)
	}
	payload := bytes.TrimSpace(result.Stdout)
	if lineBreak := bytes.LastIndexByte(payload, '\n'); lineBreak >= 0 {
		payload = bytes.TrimSpace(payload[lineBreak+1:])
	}
	var envelope brokerEnvelope
	decoder := json.NewDecoder(bytes.NewReader(payload))
	decoder.UseNumber()
	decodeErr := decoder.Decode(&envelope)
	var trailing any
	trailingErr := decoder.Decode(&trailing)
	if decodeErr != nil || !errors.Is(trailingErr, io.EOF) || envelope.SchemaVersion != "1" || envelope.Tool != tool || envelope.Command != command || envelope.Status == "" {
		return brokerResult{}, fmt.Errorf("%s contract invalid", tool)
	}
	if result.ExitCode != 0 || envelope.Status != "ok" {
		code := safeToolErrorCode(envelope.Error.Code)
		if code == "unknown" {
			code = safeToolErrorCode("status_" + envelope.Status)
		}
		failure := &brokerToolFailure{Tool: tool, Command: command, Code: code}
		if tool == "broker" && command == "simulation-snapshot" {
			var details map[string]any
			// Optional diagnostics must not turn a valid failure into a protocol error.
			if json.Unmarshal(envelope.Error.Details, &details) == nil {
				failure.snapshotDetails = safeSnapshotFailureDetails(details)
			}
		}
		return brokerResult{}, failure
	}
	if envelope.Data == nil {
		return brokerResult{}, fmt.Errorf("%s contract invalid", tool)
	}
	if tool == "market" {
		return brokerResult{Data: envelope.Data}, nil
	}
	productionAccessed, exists := boolValue(envelope.Data, "production_accessed")
	if !exists || productionAccessed {
		return brokerResult{}, fmt.Errorf("broker %s did not prove simulation isolation", command)
	}
	if command == "execution-submit" || command == "execution-status" || command == "execution-reconcile" || command == "execution-cancel" {
		if mode, ok := stringValue(envelope.Data, "mode"); !ok || mode != "simulation" {
			return brokerResult{}, fmt.Errorf("broker %s mode mismatch", command)
		}
	}
	return brokerResult{Data: envelope.Data}, nil
}

type brokerEnvelope struct {
	SchemaVersion string         `json:"schema_version"`
	Tool          string         `json:"tool"`
	Command       string         `json:"command"`
	Status        string         `json:"status"`
	Data          map[string]any `json:"data"`
	Error         brokerError    `json:"error"`
}

type brokerError struct {
	Code    string          `json:"code"`
	Details json.RawMessage `json:"details"`
}

// Error envelopes legitimately contain data:null. Preserve their bounded code,
// never provider messages or account/credential content.
type brokerToolFailure struct {
	Tool, Command, Code string
	snapshotDetails     map[string]any
}

func (e *brokerToolFailure) Error() string {
	return fmt.Sprintf("%s %s failed: %s", e.Tool, e.Command, e.Code)
}

// SnapshotFailureDetails returns only fixed diagnostic vocabulary. Neither raw
// provider messages nor arbitrary exception class names may cross this boundary.
// It does not change the error identity, retry classification or fail-closed path.
func SnapshotFailureDetails(err error) map[string]any {
	var failure *brokerToolFailure
	if errors.As(err, &failure) && failure.Tool == "broker" && failure.Command == "simulation-snapshot" {
		return safeSnapshotFailureDetails(failure.snapshotDetails)
	}
	return nil
}

func safeSnapshotFailureDetails(details map[string]any) map[string]any {
	stage, _ := details["failure_stage"].(string)
	exception, _ := details["exception_type"].(string)
	switch stage {
	case "context", "session_login", "account", "orders_refresh", "orders_read", "orders_normalize", "margin", "positions_read", "positions_normalize", "snapshot_build", "artifact_write":
	default:
		return nil
	}
	switch exception {
	case "CliError", "TimeoutError", "ConnectTimeout", "ReadTimeout", "ConnectionError", "PermissionError", "FileNotFoundError", "OSError", "ValueError", "TypeError", "KeyError", "IndexError", "AttributeError", "RuntimeError", "APIError", "OtherError",
		"ShioajiTimeoutError", "AuthError", "TokenError", "CaError", "CaExpiredError", "CaPasswordError", "AccountNotSignError", "AccountNotProvideError", "SystemMaintenance", "ServerError", "ValidationError", "BadRequestError", "ShioajiValueError", "ShioajiTypeError", "ShioajiConnectionError", "ShioajiPermissionError":
	default:
		return nil
	}
	result := map[string]any{"failure_stage": stage, "exception_type": exception}
	if kind, ok := details["failure_kind"].(string); ok {
		switch kind {
		case "timeout", "connection", "authentication", "permission", "maintenance", "provider", "invalid_data", "local_io", "unknown":
			result["failure_kind"] = kind
		}
	}
	if elapsed, ok := numberValue(details, "elapsed_ms"); ok && elapsed >= 0 && elapsed <= 150000 && math.Trunc(elapsed) == elapsed {
		result["elapsed_ms"] = int64(elapsed)
	}
	if code, ok := numberValue(details, "provider_code"); ok {
		switch code {
		case 400, 401, 403, 408, 422, 429, 500, 502, 503, 504:
			result["provider_code"] = int(code)
		}
	}
	return result
}

func safeToolErrorCode(value string) string {
	if len(value) < 1 || len(value) > 64 {
		return "unknown"
	}
	for _, character := range value {
		if (character < 'a' || character > 'z') && (character < '0' || character > '9') && character != '_' {
			return "unknown"
		}
	}
	return value
}

type simulationSnapshot struct {
	SourceTool            string               `json:"source_tool"`
	Verified              bool                 `json:"verified"`
	Simulation            bool                 `json:"simulation"`
	ProductionAccessed    bool                 `json:"production_accessed"`
	TestFixture           bool                 `json:"test_fixture"`
	AsOf                  string               `json:"as_of"`
	CurrentTotalContracts int                  `json:"current_total_contracts"`
	DailyRealizedPNL      float64              `json:"daily_realized_pnl"`
	Positions             []simulationPosition `json:"positions"`
	SchemaVersion         int                  `json:"schema_version"`
	SnapshotID            string               `json:"snapshot_id"`
	Environment           string               `json:"environment"`
	AvailableMargin       float64              `json:"available_margin"`
	Equity                float64              `json:"equity"`
	EquityAmount          float64              `json:"equity_amount"`
	PositionCount         int                  `json:"position_count"`
	DailyUnrealizedPNL    float64              `json:"daily_unrealized_pnl"`
	ActiveStopConditions  []string             `json:"active_stop_conditions"`
	OrdersVerified        bool                 `json:"orders_verified"`
	OrderCount            int                  `json:"order_count"`
	ActiveOrderCount      int                  `json:"active_order_count"`
	UnknownOrderCount     int                  `json:"unknown_order_count"`
	ShioajiVersion        string               `json:"shioaji_version"`
	IdentifiersRedacted   bool                 `json:"identifiers_redacted"`
}

type simulationPosition struct {
	Code      string  `json:"code"`
	Direction string  `json:"direction"`
	Quantity  float64 `json:"quantity"`
	Price     float64 `json:"price"`
	LastPrice float64 `json:"last_price"`
	PNL       float64 `json:"pnl"`
}

type simulationTMFAccountSummary struct {
	Position       int
	TotalContracts int
	NetByContract  map[string]int
	MarkByContract map[string]float64
	PNL            float64
	Product        string
	Contract       string
	EntryPrice     float64
	MarkPrice      float64
}

func simulationTMFAccount(positions []simulationPosition) (simulationTMFAccountSummary, error) {
	result := simulationTMFAccountSummary{NetByContract: map[string]int{}, MarkByContract: map[string]float64{}}
	byContract := map[string]simulationPosition{}
	for _, item := range positions {
		quantity := int(item.Quantity)
		month, monthErr := time.Parse("200601", strings.TrimPrefix(strings.ToUpper(item.Code), "TMF"))
		if !strings.HasPrefix(strings.ToUpper(item.Code), "TMF") || len(item.Code) != 9 || monthErr != nil || month.Format("200601") != item.Code[3:] || item.Quantity != float64(quantity) || quantity < 1 || quantity > multidaypaper.MaximumObservedContracts || (item.Direction != "Buy" && item.Direction != "Sell") || math.IsNaN(item.PNL) || math.IsInf(item.PNL, 0) || item.Price <= 0 || item.LastPrice <= 0 || math.IsNaN(item.Price) || math.IsInf(item.Price, 0) || math.IsNaN(item.LastPrice) || math.IsInf(item.LastPrice, 0) {
			return simulationTMFAccountSummary{}, ErrBrokerStateUnknown
		}
		delta := quantity
		if item.Direction == "Buy" {
			result.Position += quantity
		} else {
			result.Position -= quantity
			delta = -quantity
		}
		result.TotalContracts += quantity
		result.NetByContract[item.Code] += delta
		if previous, exists := result.MarkByContract[item.Code]; exists && previous != item.LastPrice {
			return simulationTMFAccountSummary{}, ErrBrokerStateUnknown
		}
		result.MarkByContract[item.Code] = item.LastPrice
		result.PNL += item.PNL
		byContract[item.Code] = item
	}
	if result.TotalContracts > multidaypaper.MaximumObservedContracts {
		return simulationTMFAccountSummary{}, ErrBrokerStateUnknown
	}
	for contract, count := range result.NetByContract {
		if count == 0 {
			return simulationTMFAccountSummary{}, ErrBrokerStateUnknown
		}
		if len(result.NetByContract) == 1 {
			observed := byContract[contract]
			result.Product, result.Contract = "TMF", contract
			result.EntryPrice, result.MarkPrice = observed.Price, observed.LastPrice
		}
	}
	return result, nil
}

func simulationTMFPosition(positions []simulationPosition) (int, float64, string, string, float64, float64, error) {
	result, err := simulationTMFAccount(positions)
	if err != nil || result.TotalContracts > 1 {
		return 0, 0, "", "", 0, 0, ErrBrokerStateUnknown
	}
	return result.Position, result.PNL, result.Product, result.Contract, result.EntryPrice, result.MarkPrice, nil
}

func matchesPaperArtifactPath(artifact, output, workspaceRoot string) bool {
	cleanOutput := filepath.Clean(output)
	cleanWorkspace := filepath.Clean(workspaceRoot)
	relative, err := filepath.Rel(cleanWorkspace, cleanOutput)
	if err != nil || relative == "." || relative == ".." || strings.HasPrefix(relative, ".."+string(filepath.Separator)) {
		return false
	}
	cleanArtifact := filepath.Clean(artifact)
	for _, hostWorkspace := range []string{
		"/srv/aiql/paper/workspace",
		"/srv/aiql/operational/workspace",
	} {
		if cleanArtifact == filepath.Join(filepath.FromSlash(hostWorkspace), relative) {
			return true
		}
	}
	return false
}

func orderStatus(data map[string]any, id string, verified bool) (OrderStatus, error) {
	clientID, ok := stringValue(data, "client_order_id")
	state, stateOK := stringValue(data, "state")
	if !ok || !stateOK || clientID != id {
		return OrderStatus{}, ErrBrokerStateUnknown
	}
	if explicit, exists := boolValue(data, "external_state_verified"); exists {
		verified = explicit
	}
	requestSHA, _ := stringValue(data, "request_sha256")
	eventSHA, _ := stringValue(data, "last_event_sha256")
	result := OrderStatus{ClientOrderID: id, State: state, Filled: state == "filled", ExternalVerified: verified, RequestSHA256: requestSHA, LastEventSHA256: eventSHA}
	if verified && state == "cancelled" {
		external, present := data["external_status"].(map[string]any)
		ordered, orderOK := numberValue(external, "order_quantity")
		dealt, dealOK := numberValue(external, "deal_quantity")
		cancelled, cancelOK := numberValue(external, "cancel_quantity")
		if !present || !orderOK || !dealOK || !cancelOK || ordered != 1 || dealt != 0 || cancelled != ordered {
			return OrderStatus{}, ErrBrokerStateUnknown
		}
		for _, field := range []string{"filled_quantity", "fill_price"} {
			if _, exists := external[field]; exists {
				value, valid := numberValue(external, field)
				if !valid || value != 0 {
					return OrderStatus{}, ErrBrokerStateUnknown
				}
			}
		}
		if at, exists := external["filled_at"]; exists && at != "" {
			return OrderStatus{}, ErrBrokerStateUnknown
		}
	}
	if external, ok := data["external_status"].(map[string]any); ok && verified && state == "filled" {
		price, priceOK := numberValue(external, "fill_price")
		quantity, quantityOK := numberValue(external, "filled_quantity")
		dealt, dealtOK := numberValue(external, "deal_quantity")
		if priceOK && quantityOK && dealtOK && price > 0 && !math.IsNaN(price) && !math.IsInf(price, 0) && quantity == 1 && dealt == quantity {
			result.FillPriceTWD, result.FilledQuantity = price, 1
		}
		if filledAt, present := stringValue(external, "filled_at"); present {
			result.FilledAt, _ = time.Parse(time.RFC3339Nano, filledAt)
		}
	}
	return result, nil
}

func writeImmutableOrEqual(path string, value any) error {
	raw, err := json.Marshal(value)
	if err != nil {
		return err
	}
	raw = append(raw, '\n')
	if existing, readErr := os.ReadFile(path); readErr == nil {
		if bytes.Equal(existing, raw) {
			return nil
		}
		return ErrBrokerStateUnknown
	} else if !errors.Is(readErr, os.ErrNotExist) {
		return readErr
	}
	if err = os.MkdirAll(filepath.Dir(path), 0o750); err != nil {
		return err
	}
	temporary, err := os.CreateTemp(filepath.Dir(path), ".diagnostic-*.tmp")
	if err != nil {
		return err
	}
	temporaryPath := temporary.Name()
	defer os.Remove(temporaryPath)
	if err = temporary.Chmod(0o640); err == nil {
		_, err = temporary.Write(raw)
	}
	if closeErr := temporary.Close(); err == nil {
		err = closeErr
	}
	if err != nil {
		return err
	}
	return os.Rename(temporaryPath, path)
}

func writeRefreshableAuthorization(path, requestPath string, value any, now time.Time) error {
	raw, err := json.Marshal(value)
	if err != nil {
		return err
	}
	raw = append(raw, '\n')
	existing, readErr := os.ReadFile(path)
	if errors.Is(readErr, os.ErrNotExist) {
		return writeImmutableOrEqual(path, value)
	}
	if readErr != nil {
		return readErr
	}
	if bytes.Equal(existing, raw) {
		return nil
	}
	var existingValue map[string]any
	var newValue map[string]any
	if json.Unmarshal(existing, &existingValue) != nil || json.Unmarshal(raw, &newValue) != nil {
		return ErrBrokerStateUnknown
	}
	expiresAt, ok := stringValue(existingValue, "expires_at")
	expires, parseErr := time.Parse(time.RFC3339Nano, expiresAt)
	if !ok || parseErr != nil || !sameAuthorization(existingValue, newValue) {
		return ErrBrokerStateUnknown
	}
	if expires.After(now.Add(30 * time.Second)) {
		return nil
	}
	if _, statErr := os.Stat(requestPath); statErr == nil || !errors.Is(statErr, os.ErrNotExist) {
		return ErrBrokerStateUnknown
	}
	return replaceFile(path, raw)
}

func sameAuthorization(left, right map[string]any) bool {
	delete(left, "issued_at")
	delete(left, "expires_at")
	delete(right, "issued_at")
	delete(right, "expires_at")
	leftRaw, leftErr := json.Marshal(left)
	rightRaw, rightErr := json.Marshal(right)
	return leftErr == nil && rightErr == nil && bytes.Equal(leftRaw, rightRaw)
}

func replaceFile(path string, raw []byte) error {
	if err := os.MkdirAll(filepath.Dir(path), 0o750); err != nil {
		return err
	}
	temporary, err := os.CreateTemp(filepath.Dir(path), ".diagnostic-*.tmp")
	if err != nil {
		return err
	}
	temporaryPath := temporary.Name()
	defer os.Remove(temporaryPath)
	if err = temporary.Chmod(0o640); err == nil {
		_, err = temporary.Write(raw)
	}
	if closeErr := temporary.Close(); err == nil {
		err = closeErr
	}
	if err != nil {
		return err
	}
	return os.Rename(temporaryPath, path)
}

func stringValue(data map[string]any, key string) (string, bool) {
	value, ok := data[key].(string)
	return value, ok
}
func boolValue(data map[string]any, key string) (bool, bool) {
	value, ok := data[key].(bool)
	return value, ok
}
func numberValue(data map[string]any, key string) (float64, bool) {
	switch value := data[key].(type) {
	case json.Number:
		parsed, err := value.Float64()
		return parsed, err == nil
	case float64:
		return value, true
	default:
		return 0, false
	}
}

// paperExecutionOrderSuffixes are every order identity a cycle may own. Day
// and multi-day lots carry their strategy's program slot, 1 through 9.
var paperExecutionOrderSuffixes = func() []string {
	suffixes := []string{"entry", "exit", "recovery-exit"}
	for slot := 1; slot <= multidaypaper.MaximumProgramStrategies; slot++ {
		suffixes = append(suffixes, fmt.Sprintf("day-entry-%d", slot), fmt.Sprintf("day-exit-%d", slot), fmt.Sprintf("recovery-exit-%d", slot), fmt.Sprintf("multi-day-entry-%d", slot), fmt.Sprintf("multi-day-exit-%d", slot))
	}
	return suffixes
}()

func validClientOrderID(value, cycleID string) bool {
	for _, suffix := range paperExecutionOrderSuffixes {
		if value == cycleID+"-"+suffix {
			return true
		}
	}
	return false
}
func digestText(value string) string {
	sum := sha256.Sum256([]byte(value))
	return hex.EncodeToString(sum[:])
}

var _ HostToolRunner = (*hosttool.Client)(nil)
