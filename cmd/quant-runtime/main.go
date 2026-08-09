// quant-runtime 僅執行離線確定性演練，不提供任何營運、風控或券商能力。
package main

import (
	"bytes"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/cli"
	"github.com/hauwei1108/ai-quant-lab/internal/contract"
	"github.com/hauwei1108/ai-quant-lab/internal/marketdata"
	"github.com/hauwei1108/ai-quant-lab/internal/policylease"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimeintegration"
	"github.com/hauwei1108/ai-quant-lab/internal/strategyengine"
	"github.com/hauwei1108/ai-quant-lab/internal/strategyengineadapter"
	"github.com/hauwei1108/ai-quant-lab/internal/strategyrepository"
	"github.com/hauwei1108/ai-quant-lab/internal/toolclient"
)

const rejectedExitCode = 5
const invalidTimestamp = "1970-01-01T00:00:00Z"
const invalidRunIDFallback = "invalid-4f53cda18c2baa0c0354bb5f"

func main() { os.Exit(run(os.Args[1:], os.Stdout, os.Stderr)) }

func run(arguments []string, stdout, stderr io.Writer) int {
	command, inputPath, outputPath, ok := parseArguments(arguments)
	if !ok {
		return writeEnvelope(stdout, cli.UsageError, command, "", "", "invalid", nil, nil, errorValue("invalid_arguments"))
	}
	if command == "run-integrated" {
		return runIntegrated(inputPath, outputPath, stdout, stderr)
	}
	return runReplay(inputPath, outputPath, stdout, stderr)
}

func runReplay(inputPath, outputPath string, stdout, stderr io.Writer) int {
	resolvedOutput, err := runtime.ResolveOfflineEvidencePath(outputPath)
	if err != nil {
		fmt.Fprintln(stderr, "輸出路徑遭拒絕")
		return writeEnvelope(stdout, cli.UsageError, "run", "", "", "invalid", nil, nil, errorValue("output_path_rejected"))
	}
	content, err := os.ReadFile(inputPath)
	if err != nil {
		fmt.Fprintln(stderr, "無法讀取輸入檔")
		return writeEnvelope(stdout, cli.UsageError, "run", "", "", "invalid", nil, nil, errorValue("invalid_fixture"))
	}
	fixture, err := decodeFixture(content)
	if err != nil {
		fmt.Fprintln(stderr, "輸入檔不是有效的離線 replay fixture")
		return writeEnvelope(stdout, cli.UsageError, "run", "", "", "invalid", nil, nil, errorValue("invalid_fixture"))
	}
	if _, err := policylease.DecodeStrict(fixture.LeaseJSON); err != nil {
		fmt.Fprintln(stderr, "policy lease 不符合嚴格 JSON 契約")
		return writeEnvelope(stdout, cli.UsageError, "run", fixture.CycleID, fixture.Timestamp, "invalid", nil, nil, errorValue("invalid_fixture"))
	}
	replay := runtime.NewReplayAdapter(runtime.ReplayConfig{Market: fixture.Market, Signals: fixture.Signals, Risk: fixture.Risk, Receipt: fixture.Receipt, Reconciliation: fixture.Reconciliation})
	result, err := runtime.Run(contextBackground{}, runtime.RunInput{CycleID: fixture.CycleID, At: fixture.At, LeaseJSON: fixture.LeaseJSON, EvidencePath: resolvedOutput, Ports: replay.Ports(), Evidence: runtime.ImmutableEvidencePublisher{}})
	if err != nil {
		fmt.Fprintln(stderr, "離線 runtime 執行失敗")
		return writeEnvelope(stdout, cli.RuntimeFailure, "run", fixture.CycleID, fixture.Timestamp, "failed", result, nil, errorValue("runtime_failed"))
	}
	if result.Outcome == "risk_rejected" {
		return writeEnvelope(stdout, func(payload any) cli.Result { return cli.Result{Payload: payload, ExitCode: rejectedExitCode} }, "run", fixture.CycleID, fixture.Timestamp, "rejected", result, envelopeEvidence(result), errorValue("risk_rejected"))
	}
	return writeEnvelope(stdout, cli.Success, "run", fixture.CycleID, fixture.Timestamp, "ok", result, envelopeEvidence(result), nil)
}

// contextBackground 是無時鐘、不可取消的 context，避免 CLI 隱含外部時間來源。
type contextBackground struct{}

func (contextBackground) Deadline() (time.Time, bool) { return time.Time{}, false }
func (contextBackground) Done() <-chan struct{}       { return nil }
func (contextBackground) Err() error                  { return nil }
func (contextBackground) Value(any) any               { return nil }

func writeEnvelope(stdout io.Writer, factory func(any) cli.Result, command, runID, timestamp, status string, data any, evidence []map[string]any, failure any) int {
	if runID == "" {
		runID = newInvalidRunID()
	}
	if timestamp == "" {
		timestamp = invalidTimestamp
	}
	if evidence == nil {
		evidence = []map[string]any{}
	}
	envelope := contract.NewEnvelope(contract.EnvelopeInput{Tool: "quant-runtime", Command: command, RunID: runID, Timestamp: timestamp, Status: status, Data: data, Evidence: evidence, Warnings: []any{}, Error: failure})
	if err := cli.WriteJSON(stdout, factory(envelope)); err != nil {
		return cli.RuntimeFailureExitCode
	}
	return factory(envelope).ExitCode
}

func newInvalidRunID() string {
	var value [16]byte
	if _, err := rand.Read(value[:]); err != nil {
		return invalidRunIDFallback
	}
	return "invalid-" + hex.EncodeToString(value[:])
}

func envelopeEvidence(result runtime.RunResult) []map[string]any {
	if result.Evidence.Path == "" || result.Evidence.SHA256 == "" {
		return []map[string]any{}
	}
	return []map[string]any{{"path": result.Evidence.Path, "sha256": result.Evidence.SHA256, "replayed": result.Evidence.Replayed}}
}

func errorValue(code string) map[string]string { return map[string]string{"code": code} }

func parseArguments(arguments []string) (string, string, string, bool) {
	command := "run"
	if len(arguments) > 0 && arguments[0] == "run-integrated" {
		command = "run-integrated"
	}
	if len(arguments) != 5 || (command != "run" && command != "run-integrated") || arguments[0] != command || arguments[1] != "--input" || arguments[3] != "--output" || arguments[2] == "" || arguments[4] == "" {
		return command, "", "", false
	}
	return command, arguments[2], arguments[4], true
}

func runIntegrated(inputPath, outputPath string, stdout, stderr io.Writer) int {
	resolvedOutput, err := runtime.ResolveOfflineEvidencePath(outputPath)
	if err != nil {
		fmt.Fprintln(stderr, "輸出路徑遭拒絕")
		return writeEnvelope(stdout, cli.UsageError, "run-integrated", "", "", "invalid", nil, nil, errorValue("output_path_rejected"))
	}
	content, err := os.ReadFile(inputPath)
	if err != nil {
		fmt.Fprintln(stderr, "無法讀取輸入檔")
		return writeEnvelope(stdout, cli.UsageError, "run-integrated", "", "", "invalid", nil, nil, errorValue("invalid_manifest"))
	}
	manifest, err := decodeIntegratedManifest(content)
	if err != nil {
		fmt.Fprintln(stderr, "輸入檔不是有效的整合離線 manifest")
		return writeEnvelope(stdout, cli.UsageError, "run-integrated", "", "", "invalid", nil, nil, errorValue("invalid_manifest"))
	}
	root, err := os.Getwd()
	if err != nil {
		fmt.Fprintln(stderr, "無法取得 Repository root")
		return writeEnvelope(stdout, cli.RuntimeFailure, "run-integrated", manifest.CycleID, manifest.Timestamp, "failed", nil, nil, errorValue("runtime_failed"))
	}
	configurations, err := validatedConfigurations(root, manifest.Configurations)
	if err != nil {
		fmt.Fprintf(stderr, "strategy configuration 遭拒絕: %v\n", err)
		return writeEnvelope(stdout, cli.UsageError, "run-integrated", manifest.CycleID, manifest.Timestamp, "invalid", nil, nil, errorValue("invalid_manifest"))
	}
	tools, err := toolclient.NewProductionAdapter(root)
	if err != nil {
		fmt.Fprintln(stderr, "唯讀 production adapter 無法建立")
		return writeEnvelope(stdout, cli.RuntimeFailure, "run-integrated", manifest.CycleID, manifest.Timestamp, "failed", nil, nil, errorValue("runtime_failed"))
	}
	data, err := marketdata.NewProductionAdapter(tools)
	if err != nil {
		fmt.Fprintln(stderr, "唯讀 market adapter 無法建立")
		return writeEnvelope(stdout, cli.RuntimeFailure, "run-integrated", manifest.CycleID, manifest.Timestamp, "failed", nil, nil, errorValue("runtime_failed"))
	}
	repository, err := strategyrepository.New(root)
	if err != nil {
		fmt.Fprintln(stderr, "Go strategy repository 無法建立")
		return writeEnvelope(stdout, cli.RuntimeFailure, "run-integrated", manifest.CycleID, manifest.Timestamp, "failed", nil, nil, errorValue("runtime_failed"))
	}
	source, err := strategyengineadapter.New(repository, strategyengine.New())
	if err != nil {
		fmt.Fprintln(stderr, "Go strategy evaluation adapter 無法建立")
		return writeEnvelope(stdout, cli.RuntimeFailure, "run-integrated", manifest.CycleID, manifest.Timestamp, "failed", nil, nil, errorValue("runtime_failed"))
	}
	readOnly, err := runtimeintegration.NewAdapter(manifest.Product, data, source, configurations)
	if err != nil {
		fmt.Fprintln(stderr, "唯讀 runtime integration adapter 無法建立")
		return writeEnvelope(stdout, cli.RuntimeFailure, "run-integrated", manifest.CycleID, manifest.Timestamp, "failed", nil, nil, errorValue("runtime_failed"))
	}
	replay := runtime.NewReplayAdapter(runtime.ReplayConfig{Risk: manifest.Risk, Receipt: manifest.Receipt, Reconciliation: manifest.Reconciliation, TargetOverride: &manifest.PortfolioTarget})
	ports := replay.Ports()
	ports.Market, ports.Signals = readOnly, readOnly
	result, err := runtime.Run(contextBackground{}, runtime.RunInput{CycleID: manifest.CycleID, At: manifest.At, LeaseJSON: manifest.LeaseJSON, EvidencePath: resolvedOutput, Ports: ports, Evidence: runtime.ImmutableEvidencePublisher{}})
	if err != nil {
		fmt.Fprintln(stderr, "整合離線 runtime 執行失敗")
		return writeEnvelope(stdout, cli.RuntimeFailure, "run-integrated", manifest.CycleID, manifest.Timestamp, "failed", result, nil, errorValue("runtime_failed"))
	}
	if result.Outcome == "risk_rejected" {
		return writeEnvelope(stdout, func(payload any) cli.Result { return cli.Result{Payload: payload, ExitCode: rejectedExitCode} }, "run-integrated", manifest.CycleID, manifest.Timestamp, "rejected", result, envelopeEvidence(result), errorValue("risk_rejected"))
	}
	return writeEnvelope(stdout, cli.Success, "run-integrated", manifest.CycleID, manifest.Timestamp, "ok", result, envelopeEvidence(result), nil)
}

type integratedManifest struct {
	CycleID         string
	Timestamp       string
	At              time.Time
	LeaseJSON       []byte
	Product         marketdata.Product
	Configurations  []rawStrategyConfiguration
	PortfolioTarget int
	Risk            runtime.RiskDecision
	Receipt         runtime.ExecutionReceipt
	Reconciliation  runtime.ReconciliationResult
}

type rawIntegratedManifest struct {
	CycleID                *string                     `json:"cycle_id"`
	At                     *string                     `json:"at"`
	PolicyLease            json.RawMessage             `json:"policy_lease"`
	Product                *string                     `json:"product"`
	StrategyConfigurations *[]rawStrategyConfiguration `json:"strategy_configurations"`
	Replay                 *rawReplay                  `json:"replay"`
}

type rawStrategyConfiguration struct {
	ID             *string `json:"id"`
	Version        *string `json:"version"`
	DefinitionPath *string `json:"definition_path"`
	ConfigPath     *string `json:"config_path"`
}

type rawReplay struct {
	PortfolioTarget         *int                        `json:"portfolio_target"`
	RiskDecision            *rawRiskDecision            `json:"risk_decision"`
	SimulatedReceipt        *rawSimulatedReceipt        `json:"simulated_receipt"`
	SimulatedReconciliation *rawSimulatedReconciliation `json:"simulated_reconciliation"`
}

func decodeIntegratedManifest(content []byte) (integratedManifest, error) {
	var raw rawIntegratedManifest
	decoder := json.NewDecoder(bytes.NewReader(content))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&raw); err != nil {
		return integratedManifest{}, err
	}
	var trailing any
	if err := decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return integratedManifest{}, errors.New("trailing JSON")
	}
	if raw.CycleID == nil || raw.At == nil || len(raw.PolicyLease) == 0 || raw.Product == nil || raw.StrategyConfigurations == nil || raw.Replay == nil || raw.Replay.PortfolioTarget == nil || raw.Replay.RiskDecision == nil || raw.Replay.SimulatedReceipt == nil || raw.Replay.SimulatedReconciliation == nil {
		return integratedManifest{}, errors.New("missing manifest field")
	}
	if raw.Replay.RiskDecision.Allowed == nil || raw.Replay.RiskDecision.ReasonCode == nil || raw.Replay.SimulatedReceipt.OrderID == nil || raw.Replay.SimulatedReceipt.Target == nil || raw.Replay.SimulatedReceipt.FilledContracts == nil || raw.Replay.SimulatedReceipt.ReasonCode == nil || raw.Replay.SimulatedReconciliation.ActualPosition == nil || raw.Replay.SimulatedReconciliation.Reconciled == nil || raw.Replay.SimulatedReconciliation.ReasonCode == nil {
		return integratedManifest{}, errors.New("missing replay field")
	}
	if !validRequiredManifestText(*raw.CycleID, *raw.Replay.RiskDecision.ReasonCode, *raw.Replay.SimulatedReceipt.OrderID, *raw.Replay.SimulatedReceipt.ReasonCode, *raw.Replay.SimulatedReconciliation.ReasonCode) {
		return integratedManifest{}, errors.New("required manifest text is invalid")
	}
	at, err := time.Parse(time.RFC3339, *raw.At)
	if err != nil {
		return integratedManifest{}, err
	}
	product := marketdata.Product(*raw.Product)
	if product != marketdata.ProductTMF {
		return integratedManifest{}, errors.New("product is outside the TMF operating scope")
	}
	lease, err := policylease.DecodeStrict(raw.PolicyLease)
	if err != nil {
		return integratedManifest{}, err
	}
	if err := validateIntegratedConfigurations(lease, *raw.StrategyConfigurations); err != nil {
		return integratedManifest{}, err
	}
	return integratedManifest{CycleID: *raw.CycleID, Timestamp: *raw.At, At: at, LeaseJSON: append([]byte(nil), raw.PolicyLease...), Product: product, Configurations: append([]rawStrategyConfiguration(nil), (*raw.StrategyConfigurations)...), PortfolioTarget: *raw.Replay.PortfolioTarget, Risk: runtime.RiskDecision{Allowed: *raw.Replay.RiskDecision.Allowed, ReasonCode: *raw.Replay.RiskDecision.ReasonCode}, Receipt: runtime.ExecutionReceipt{OrderID: *raw.Replay.SimulatedReceipt.OrderID, Target: *raw.Replay.SimulatedReceipt.Target, FilledContracts: *raw.Replay.SimulatedReceipt.FilledContracts, ReasonCode: *raw.Replay.SimulatedReceipt.ReasonCode}, Reconciliation: runtime.ReconciliationResult{ActualPosition: *raw.Replay.SimulatedReconciliation.ActualPosition, Reconciled: *raw.Replay.SimulatedReconciliation.Reconciled, ReasonCode: *raw.Replay.SimulatedReconciliation.ReasonCode}}, nil
}

func validRequiredManifestText(values ...string) bool {
	for _, value := range values {
		if value == "" || strings.TrimSpace(value) != value || strings.ContainsRune(value, '\x00') {
			return false
		}
	}
	return true
}

func validateIntegratedConfigurations(lease policylease.Lease, configurations []rawStrategyConfiguration) error {
	if len(configurations) != len(lease.StrategyAllocations) {
		return errors.New("strategy configurations 數量不符")
	}
	allocations := make(map[string]struct{}, len(lease.StrategyAllocations))
	for _, allocation := range lease.StrategyAllocations {
		allocations[strategyConfigurationKey(allocation.StrategyID, allocation.StrategyVersion)] = struct{}{}
	}
	seen := make(map[string]struct{}, len(configurations))
	for _, configuration := range configurations {
		if configuration.ID == nil || configuration.Version == nil || configuration.DefinitionPath == nil || configuration.ConfigPath == nil || !safeIdentity(*configuration.ID) || !safeIdentity(*configuration.Version) {
			return errors.New("strategy configuration 缺漏或無效")
		}
		key := strategyConfigurationKey(*configuration.ID, *configuration.Version)
		if _, expected := allocations[key]; !expected {
			return errors.New("strategy configuration 不屬於 lease")
		}
		if _, duplicate := seen[key]; duplicate {
			return errors.New("strategy configuration 重複")
		}
		seen[key] = struct{}{}
	}
	return nil
}

func validatedConfigurations(root string, configurations []rawStrategyConfiguration) ([]runtimeintegration.StrategyConfiguration, error) {
	result := make([]runtimeintegration.StrategyConfiguration, 0, len(configurations))
	for _, configuration := range configurations {
		definition, err := repositoryRelativeYAML(root, *configuration.DefinitionPath)
		if err != nil {
			return nil, err
		}
		expected := filepath.ToSlash(filepath.Join("strategies", "library", *configuration.ID, *configuration.Version+".yaml"))
		if definition != expected {
			return nil, errors.New("strategy definition path 不符合 strategy identity")
		}
		config, err := repositoryRelativeYAML(root, *configuration.ConfigPath)
		if err != nil {
			return nil, err
		}
		result = append(result, runtimeintegration.StrategyConfiguration{Identity: runtimeintegration.StrategyIdentity{ID: *configuration.ID, Version: *configuration.Version, DefinitionPath: definition}, ConfigPath: config})
	}
	return result, nil
}

func repositoryRelativeYAML(root, value string) (string, error) {
	if strings.TrimSpace(value) == "" || strings.TrimSpace(value) != value || strings.ContainsRune(value, '\x00') || filepath.IsAbs(value) || filepath.VolumeName(value) != "" {
		return "", errors.New("path 必須是 repository-relative")
	}
	cleaned := filepath.Clean(value)
	if cleaned == "." || cleaned == ".." || strings.HasPrefix(cleaned, ".."+string(filepath.Separator)) || !strings.EqualFold(filepath.Ext(cleaned), ".yaml") {
		return "", errors.New("path 不可離開 Repository 或不是 YAML")
	}
	candidate := filepath.Join(root, cleaned)
	resolved, err := filepath.EvalSymlinks(candidate)
	if err != nil {
		return "", err
	}
	relative, err := filepath.Rel(root, resolved)
	if err != nil || relative == ".." || strings.HasPrefix(relative, ".."+string(filepath.Separator)) || filepath.IsAbs(relative) {
		return "", errors.New("path 離開 Repository")
	}
	info, err := os.Stat(resolved)
	if err != nil || info.IsDir() || !info.Mode().IsRegular() {
		return "", errors.New("path 不可驗證為 regular file")
	}
	return filepath.ToSlash(cleaned), nil
}

func safeIdentity(value string) bool {
	return strings.TrimSpace(value) == value && value != "" && value != "." && value != ".." && !strings.ContainsAny(value, `/\\`) && !strings.ContainsRune(value, '\x00')
}

func strategyConfigurationKey(id, version string) string { return id + "\x00" + version }

type fixture struct {
	CycleID        string
	Timestamp      string
	At             time.Time
	LeaseJSON      []byte
	Market         runtime.MarketFrame
	Signals        []runtime.StrategySignal
	Risk           runtime.RiskDecision
	Receipt        runtime.ExecutionReceipt
	Reconciliation runtime.ReconciliationResult
}

type rawFixture struct {
	CycleID                 *string                     `json:"cycle_id"`
	At                      *string                     `json:"at"`
	PolicyLease             json.RawMessage             `json:"policy_lease"`
	Market                  *rawMarket                  `json:"market"`
	StrategySignals         *[]rawSignal                `json:"strategy_signals"`
	RiskDecision            *rawRiskDecision            `json:"risk_decision"`
	SimulatedReceipt        *rawSimulatedReceipt        `json:"simulated_receipt"`
	SimulatedReconciliation *rawSimulatedReconciliation `json:"simulated_reconciliation"`
}
type rawMarket struct {
	FrameID *string `json:"frame_id"`
	Session *string `json:"session"`
}
type rawSignal struct {
	StrategyID      *string `json:"strategy_id"`
	StrategyVersion *string `json:"strategy_version"`
	Direction       *int    `json:"direction"`
}
type rawRiskDecision struct {
	Allowed    *bool   `json:"allowed"`
	ReasonCode *string `json:"reason_code"`
}
type rawSimulatedReceipt struct {
	OrderID         *string `json:"order_id"`
	Target          *int    `json:"target"`
	FilledContracts *int    `json:"filled_contracts"`
	ReasonCode      *string `json:"reason_code"`
}
type rawSimulatedReconciliation struct {
	ActualPosition *int    `json:"actual_position"`
	Reconciled     *bool   `json:"reconciled"`
	ReasonCode     *string `json:"reason_code"`
}

func decodeFixture(content []byte) (fixture, error) {
	var raw rawFixture
	decoder := json.NewDecoder(bytes.NewReader(content))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&raw); err != nil {
		return fixture{}, err
	}
	var trailing any
	if err := decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return fixture{}, errors.New("trailing JSON")
	}
	if raw.CycleID == nil || raw.At == nil || len(raw.PolicyLease) == 0 || raw.Market == nil || raw.StrategySignals == nil || raw.RiskDecision == nil || raw.SimulatedReceipt == nil || raw.SimulatedReconciliation == nil {
		return fixture{}, errors.New("missing fixture field")
	}
	if raw.Market.FrameID == nil || raw.Market.Session == nil || raw.RiskDecision.Allowed == nil || raw.RiskDecision.ReasonCode == nil || raw.SimulatedReceipt.OrderID == nil || raw.SimulatedReceipt.Target == nil || raw.SimulatedReceipt.FilledContracts == nil || raw.SimulatedReceipt.ReasonCode == nil || raw.SimulatedReconciliation.ActualPosition == nil || raw.SimulatedReconciliation.Reconciled == nil || raw.SimulatedReconciliation.ReasonCode == nil {
		return fixture{}, errors.New("missing nested fixture field")
	}
	at, err := time.Parse(time.RFC3339, *raw.At)
	if err != nil {
		return fixture{}, err
	}
	signals := make([]runtime.StrategySignal, 0, len(*raw.StrategySignals))
	for _, signal := range *raw.StrategySignals {
		if signal.StrategyID == nil || signal.StrategyVersion == nil || signal.Direction == nil {
			return fixture{}, errors.New("missing signal field")
		}
		signals = append(signals, runtime.StrategySignal{StrategyID: *signal.StrategyID, StrategyVersion: *signal.StrategyVersion, Direction: *signal.Direction})
	}
	return fixture{CycleID: *raw.CycleID, Timestamp: *raw.At, At: at, LeaseJSON: append([]byte(nil), raw.PolicyLease...), Market: runtime.MarketFrame{FrameID: *raw.Market.FrameID, Session: *raw.Market.Session}, Signals: signals, Risk: runtime.RiskDecision{Allowed: *raw.RiskDecision.Allowed, ReasonCode: *raw.RiskDecision.ReasonCode}, Receipt: runtime.ExecutionReceipt{OrderID: *raw.SimulatedReceipt.OrderID, Target: *raw.SimulatedReceipt.Target, FilledContracts: *raw.SimulatedReceipt.FilledContracts, ReasonCode: *raw.SimulatedReceipt.ReasonCode}, Reconciliation: runtime.ReconciliationResult{ActualPosition: *raw.SimulatedReconciliation.ActualPosition, Reconciled: *raw.SimulatedReconciliation.Reconciled, ReasonCode: *raw.SimulatedReconciliation.ReasonCode}}, nil
}
