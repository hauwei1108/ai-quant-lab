package diagnosticpaper

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

const maxBrokerOutput = 1 << 20

type ShioajiBrokerConfig struct {
	RepositoryRoot string
	WorkspaceRoot  string
	CycleID        string
	TaskID         string
	Now            func() time.Time
}

type ShioajiBroker struct {
	repositoryRoot string
	workspaceRoot  string
	python         string
	script         string
	contextPath    string
	cycleID        string
	taskID         string
	now            func() time.Time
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
	python, err := exec.LookPath("python")
	if err != nil {
		return nil, fmt.Errorf("broker python unavailable: %w", err)
	}
	script := filepath.Join(root, "tools", "broker", "bin", "broker.py")
	if info, statErr := os.Stat(script); statErr != nil || !info.Mode().IsRegular() {
		return nil, fmt.Errorf("broker tool unavailable")
	}
	if config.Now == nil {
		config.Now = time.Now
	}
	adapter := &ShioajiBroker{repositoryRoot: root, workspaceRoot: workspace, python: python, script: script, contextPath: filepath.Join(workspace, "automation", "diagnostic-paper-context.json"), cycleID: config.CycleID, taskID: config.TaskID, now: config.Now}
	if err = adapter.ensureContext(); err != nil {
		return nil, err
	}
	return adapter, nil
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
	if cycleID != b.cycleID {
		return AccountSnapshot{}, ErrInvalidRequest
	}
	output := filepath.Join(b.workspaceRoot, "risk", "snapshots", b.cycleID+"-simulation.json")
	result, err := b.run(ctx, "simulation-snapshot", "--context", b.contextPath, "--output", output, "--format", "json")
	if err != nil {
		return AccountSnapshot{}, err
	}
	artifact, ok := stringValue(result.Data, "artifact")
	if !ok || filepath.Clean(artifact) != filepath.Clean(output) {
		return AccountSnapshot{}, ErrBrokerStateUnknown
	}
	raw, err := os.ReadFile(output)
	if err != nil {
		return AccountSnapshot{}, err
	}
	var snapshot simulationSnapshot
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if err = decoder.Decode(&snapshot); err != nil || snapshot.SourceTool != "broker" || !snapshot.Verified || !snapshot.Simulation || snapshot.ProductionAccessed || snapshot.TestFixture {
		return AccountSnapshot{}, ErrBrokerStateUnknown
	}
	asOf, err := time.Parse(time.RFC3339Nano, snapshot.AsOf)
	if err != nil {
		return AccountSnapshot{}, ErrBrokerStateUnknown
	}
	position, pnl, err := simulationTMFPosition(snapshot.Positions)
	if err != nil || snapshot.CurrentTotalContracts != int(math.Abs(float64(position))) {
		return AccountSnapshot{}, ErrBrokerStateUnknown
	}
	equity := paperriskCapitalTWD + snapshot.DailyRealizedPNL + pnl
	available := equity - math.Abs(float64(position))*31_800
	if available < 0 {
		return AccountSnapshot{}, ErrBrokerStateUnknown
	}
	return AccountSnapshot{Verified: true, AsOf: asOf, EquityTWD: equity, AccountHighWaterTWD: math.Max(paperriskCapitalTWD, equity), AvailableMarginTWD: available, Position: position, DailyRealizedPNLTWD: snapshot.DailyRealizedPNL, DailyUnrealizedPNLTWD: pnl}, nil
}

const paperriskCapitalTWD = 200_000.0

func (b *ShioajiBroker) Submit(ctx context.Context, order AuthorizedOrder) (OrderStatus, error) {
	if err := b.validateOrder(order); err != nil {
		return OrderStatus{}, err
	}
	authorizationPath := filepath.Join(b.workspaceRoot, "execution", "authorizations", order.ClientOrderID+".json")
	if err := b.ensureAuthorization(authorizationPath, order); err != nil {
		return OrderStatus{}, err
	}
	result, err := b.run(ctx, "execution-submit", "--context", b.contextPath, "--authorization", authorizationPath, "--client-order-id", order.ClientOrderID, "--confirm-simulation", "--format", "json")
	if err != nil {
		return OrderStatus{ClientOrderID: order.ClientOrderID}, err
	}
	return orderStatus(result.Data, order.ClientOrderID, false)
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

func (b *ShioajiBroker) Cleanup() error {
	targets := []string{
		b.contextPath,
		filepath.Join(b.workspaceRoot, "automation", "diagnostic-market-context.json"),
		filepath.Join(b.workspaceRoot, "risk", "snapshots", b.cycleID+"-simulation.json"),
		filepath.Join(b.workspaceRoot, "execution", "authorizations", b.cycleID+"-entry.json"),
		filepath.Join(b.workspaceRoot, "execution", "authorizations", b.cycleID+"-exit.json"),
		filepath.Join(b.workspaceRoot, "broker", "executions", b.cycleID+"-entry"),
		filepath.Join(b.workspaceRoot, "broker", "executions", b.cycleID+"-exit"),
	}
	realtimeMatches, err := filepath.Glob(filepath.Join(b.workspaceRoot, "data", "market", "realtime", b.cycleID+"-*"))
	if err != nil {
		return err
	}
	targets = append(targets, realtimeMatches...)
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
	if order.CycleID != b.cycleID || !validClientOrderID(order.ClientOrderID, b.cycleID) || order.Contract != "TMFR1" || (order.Side != Buy && order.Side != Sell) || (order.PositionEffect != Open && order.PositionEffect != Close) || order.Quantity != 1 || order.PriceType != "MKT" || order.TimeInForce != "IOC" || !order.RiskDecision.Allowed() || !order.RiskDecision.Evidence().Present() {
		return ErrInvalidRequest
	}
	return nil
}

func (b *ShioajiBroker) ensureContext() error {
	payload := map[string]any{"task_id": b.taskID, "mode": "simulation", "status": "active", "test_only": true, "products": []string{"TMF"}, "trading": true, "execution_authorization_ttl_minutes": 15}
	return writeImmutableOrEqual(b.contextPath, payload)
}

func (b *ShioajiBroker) ensureAuthorization(path string, order AuthorizedOrder) error {
	now := b.now().In(time.FixedZone("Asia/Taipei", 8*60*60))
	payload := map[string]any{
		"schema_version": 1, "authorization_id": "go-risk-" + digestText(order.ClientOrderID)[:20], "source_tool": "risk", "authorized": true, "overridable": false,
		"issued_at": now.Format(time.RFC3339Nano), "expires_at": now.Add(15 * time.Minute).Format(time.RFC3339Nano), "task_id": b.taskID, "mode": "simulation",
		"order": map[string]any{"product": "TMF", "contract": order.Contract, "action": string(order.Side), "position_effect": string(order.PositionEffect), "quantity": 1, "price_type": "MKT", "price": 0, "time_in_force": "IOC", "estimated_margin": 31_800},
		"risk":  map[string]any{"reason_code": order.RiskDecision.ReasonCode(), "state": string(order.RiskDecision.RiskState()), "evidence": map[string]any{"kind": order.RiskDecision.Evidence().Kind(), "path": order.RiskDecision.Evidence().Path(), "sha256": order.RiskDecision.Evidence().SHA256()}},
	}
	requestPath := filepath.Join(b.workspaceRoot, "broker", "executions", order.ClientOrderID, "request.json")
	return writeRefreshableAuthorization(path, requestPath, payload, now)
}

type brokerResult struct {
	Data map[string]any
}

func (b *ShioajiBroker) run(ctx context.Context, command string, arguments ...string) (brokerResult, error) {
	allowed := map[string]bool{"simulation-instrument": true, "simulation-snapshot": true, "execution-submit": true, "execution-status": true, "execution-reconcile": true}
	if !allowed[command] {
		return brokerResult{}, ErrInvalidRequest
	}
	process := exec.CommandContext(ctx, b.python, append([]string{"-B", b.script, command}, arguments...)...)
	process.Dir = b.repositoryRoot
	process.Env = append(os.Environ(), "PYTHONUTF8=1", "PYTHONIOENCODING=utf-8")
	var stdout, stderr bytes.Buffer
	process.Stdout, process.Stderr = &limitedWriter{writer: &stdout, remaining: maxBrokerOutput}, &limitedWriter{writer: &stderr, remaining: 64 << 10}
	err := process.Run()
	if ctx.Err() != nil {
		return brokerResult{}, ctx.Err()
	}
	var envelope brokerEnvelope
	decoder := json.NewDecoder(bytes.NewReader(stdout.Bytes()))
	decoder.UseNumber()
	if decodeErr := decoder.Decode(&envelope); decodeErr != nil || envelope.SchemaVersion != "1" || envelope.Tool != "broker" || envelope.Command != command || envelope.Status == "" || envelope.Data == nil {
		return brokerResult{}, fmt.Errorf("broker contract invalid")
	}
	if err != nil || envelope.Status != "ok" {
		return brokerResult{}, fmt.Errorf("broker %s failed", command)
	}
	productionAccessed, exists := boolValue(envelope.Data, "production_accessed")
	if !exists || productionAccessed {
		return brokerResult{}, fmt.Errorf("broker %s did not prove simulation isolation", command)
	}
	if command == "execution-submit" || command == "execution-status" || command == "execution-reconcile" {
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
	PositionCount         int                  `json:"position_count"`
	DailyUnrealizedPNL    float64              `json:"daily_unrealized_pnl"`
	ActiveStopConditions  []string             `json:"active_stop_conditions"`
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

func simulationTMFPosition(positions []simulationPosition) (int, float64, error) {
	position, pnl := 0, 0.0
	for _, item := range positions {
		if !strings.HasPrefix(strings.ToUpper(item.Code), "TMF") || item.Quantity != 1 || (item.Direction != "Buy" && item.Direction != "Sell") {
			return 0, 0, ErrBrokerStateUnknown
		}
		if item.Direction == "Buy" {
			position++
		} else {
			position--
		}
		pnl += item.PNL
	}
	if position < -1 || position > 1 {
		return 0, 0, ErrBrokerStateUnknown
	}
	return position, pnl, nil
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
	return OrderStatus{ClientOrderID: id, State: state, Filled: state == "filled", ExternalVerified: verified, RequestSHA256: requestSHA, LastEventSHA256: eventSHA}, nil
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
	if err = os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		return err
	}
	temporary, err := os.CreateTemp(filepath.Dir(path), ".diagnostic-*.tmp")
	if err != nil {
		return err
	}
	temporaryPath := temporary.Name()
	defer os.Remove(temporaryPath)
	if err = temporary.Chmod(0o600); err == nil {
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
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		return err
	}
	temporary, err := os.CreateTemp(filepath.Dir(path), ".diagnostic-*.tmp")
	if err != nil {
		return err
	}
	temporaryPath := temporary.Name()
	defer os.Remove(temporaryPath)
	if err = temporary.Chmod(0o600); err == nil {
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
func validClientOrderID(value, cycleID string) bool {
	return value == cycleID+"-entry" || value == cycleID+"-exit"
}
func digestText(value string) string {
	sum := sha256.Sum256([]byte(value))
	return hex.EncodeToString(sum[:])
}

type limitedWriter struct {
	writer    io.Writer
	remaining int
}

func (w *limitedWriter) Write(value []byte) (int, error) {
	if len(value) > w.remaining {
		return 0, fmt.Errorf("output limit exceeded")
	}
	n, err := w.writer.Write(value)
	w.remaining -= n
	return n, err
}
