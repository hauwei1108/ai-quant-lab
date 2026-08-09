// Package integratedruntime 擁有從整合 Runtime Manifest 到確定性離線 Runtime
// 執行之間的程序內唯讀 Wiring。
package integratedruntime

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/marketdata"
	"github.com/hauwei1108/ai-quant-lab/internal/policylease"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimeintegration"
	"github.com/hauwei1108/ai-quant-lab/internal/strategyengine"
	"github.com/hauwei1108/ai-quant-lab/internal/strategyengineadapter"
	"github.com/hauwei1108/ai-quant-lab/internal/strategyrepository"
	"github.com/hauwei1108/ai-quant-lab/internal/toolclient"
)

var (
	ErrInvalidInput = errors.New("integrated runtime input is invalid")
	ErrOutputPath   = errors.New("integrated runtime evidence path is invalid")
)

type Request struct{ RepositoryRoot, InputPath, EvidencePath string }

type manifest struct {
	CycleID         string
	At              time.Time
	LeaseJSON       []byte
	Product         marketdata.Product
	Configurations  []rawStrategyConfiguration
	PortfolioTarget int
	Risk            runtime.RiskDecision
	Receipt         runtime.ExecutionReceipt
	Reconciliation  runtime.ReconciliationResult
}
type rawManifest struct {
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

// Run 是 CLI 與 Scheduler Adapter 共用的唯一 Caller seam。
func Run(ctx context.Context, request Request) (runtime.RunResult, error) {
	if err := ctx.Err(); err != nil {
		return runtime.RunResult{}, err
	}
	if strings.TrimSpace(request.RepositoryRoot) == "" || strings.TrimSpace(request.InputPath) == "" || strings.TrimSpace(request.EvidencePath) == "" {
		return runtime.RunResult{}, fmt.Errorf("%w: request is incomplete", ErrInvalidInput)
	}
	output, err := runtime.ResolveOfflineEvidencePath(request.EvidencePath)
	if err != nil {
		return runtime.RunResult{}, fmt.Errorf("%w: %v", ErrOutputPath, err)
	}
	content, err := os.ReadFile(request.InputPath)
	if err != nil {
		return runtime.RunResult{}, fmt.Errorf("%w: read manifest: %v", ErrInvalidInput, err)
	}
	decoded, err := decode(content)
	if err != nil {
		return runtime.RunResult{}, fmt.Errorf("%w: manifest: %v", ErrInvalidInput, err)
	}
	configurations, err := validatedConfigurations(request.RepositoryRoot, decoded.Configurations)
	if err != nil {
		return runtime.RunResult{}, fmt.Errorf("%w: strategy configuration: %v", ErrInvalidInput, err)
	}
	tools, err := toolclient.NewProductionAdapter(request.RepositoryRoot)
	if err != nil {
		return runtime.RunResult{}, fmt.Errorf("create read-only tool adapter: %w", err)
	}
	data, err := marketdata.NewProductionAdapter(tools)
	if err != nil {
		return runtime.RunResult{}, fmt.Errorf("create read-only market adapter: %w", err)
	}
	repository, err := strategyrepository.New(request.RepositoryRoot)
	if err != nil {
		return runtime.RunResult{}, fmt.Errorf("create strategy repository: %w", err)
	}
	source, err := strategyengineadapter.New(repository, strategyengine.New())
	if err != nil {
		return runtime.RunResult{}, fmt.Errorf("create strategy evaluation adapter: %w", err)
	}
	readOnly, err := runtimeintegration.NewAdapter(decoded.Product, data, source, configurations)
	if err != nil {
		return runtime.RunResult{}, fmt.Errorf("create runtime integration adapter: %w", err)
	}
	target := decoded.PortfolioTarget
	replay := runtime.NewReplayAdapter(runtime.ReplayConfig{Risk: decoded.Risk, Receipt: decoded.Receipt, Reconciliation: decoded.Reconciliation, TargetOverride: &target})
	ports := replay.Ports()
	ports.Market, ports.Signals = readOnly, readOnly
	return runtime.Run(ctx, runtime.RunInput{CycleID: decoded.CycleID, At: decoded.At, LeaseJSON: decoded.LeaseJSON, EvidencePath: output, Ports: ports, Evidence: runtime.ImmutableEvidencePublisher{}})
}

func decode(content []byte) (manifest, error) {
	var raw rawManifest
	decoder := json.NewDecoder(bytes.NewReader(content))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&raw); err != nil {
		return manifest{}, err
	}
	var trailing any
	if err := decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return manifest{}, errors.New("trailing JSON")
	}
	if raw.CycleID == nil || raw.At == nil || len(raw.PolicyLease) == 0 || raw.Product == nil || raw.StrategyConfigurations == nil || raw.Replay == nil || raw.Replay.PortfolioTarget == nil || raw.Replay.RiskDecision == nil || raw.Replay.SimulatedReceipt == nil || raw.Replay.SimulatedReconciliation == nil {
		return manifest{}, errors.New("missing manifest field")
	}
	if raw.Replay.RiskDecision.Allowed == nil || raw.Replay.RiskDecision.ReasonCode == nil || raw.Replay.SimulatedReceipt.OrderID == nil || raw.Replay.SimulatedReceipt.Target == nil || raw.Replay.SimulatedReceipt.FilledContracts == nil || raw.Replay.SimulatedReceipt.ReasonCode == nil || raw.Replay.SimulatedReconciliation.ActualPosition == nil || raw.Replay.SimulatedReconciliation.Reconciled == nil || raw.Replay.SimulatedReconciliation.ReasonCode == nil {
		return manifest{}, errors.New("missing replay field")
	}
	if !validText(*raw.CycleID, *raw.Replay.RiskDecision.ReasonCode, *raw.Replay.SimulatedReceipt.OrderID, *raw.Replay.SimulatedReceipt.ReasonCode, *raw.Replay.SimulatedReconciliation.ReasonCode) {
		return manifest{}, errors.New("required manifest text is invalid")
	}
	at, err := time.Parse(time.RFC3339, *raw.At)
	if err != nil {
		return manifest{}, err
	}
	product := marketdata.Product(*raw.Product)
	if product != marketdata.ProductTMF {
		return manifest{}, errors.New("product is outside the TMF operating scope")
	}
	lease, err := policylease.DecodeStrict(raw.PolicyLease)
	if err != nil {
		return manifest{}, err
	}
	if err := validateConfigurations(lease, *raw.StrategyConfigurations); err != nil {
		return manifest{}, err
	}
	return manifest{CycleID: *raw.CycleID, At: at, LeaseJSON: append([]byte(nil), raw.PolicyLease...), Product: product, Configurations: append([]rawStrategyConfiguration(nil), (*raw.StrategyConfigurations)...), PortfolioTarget: *raw.Replay.PortfolioTarget, Risk: runtime.RiskDecision{Allowed: *raw.Replay.RiskDecision.Allowed, ReasonCode: *raw.Replay.RiskDecision.ReasonCode}, Receipt: runtime.ExecutionReceipt{OrderID: *raw.Replay.SimulatedReceipt.OrderID, Target: *raw.Replay.SimulatedReceipt.Target, FilledContracts: *raw.Replay.SimulatedReceipt.FilledContracts, ReasonCode: *raw.Replay.SimulatedReceipt.ReasonCode}, Reconciliation: runtime.ReconciliationResult{ActualPosition: *raw.Replay.SimulatedReconciliation.ActualPosition, Reconciled: *raw.Replay.SimulatedReconciliation.Reconciled, ReasonCode: *raw.Replay.SimulatedReconciliation.ReasonCode}}, nil
}
func validText(values ...string) bool {
	for _, value := range values {
		if value == "" || strings.TrimSpace(value) != value || strings.ContainsRune(value, '\x00') {
			return false
		}
	}
	return true
}
func validateConfigurations(lease policylease.Lease, configurations []rawStrategyConfiguration) error {
	if len(configurations) != len(lease.StrategyAllocations) {
		return errors.New("strategy configurations count mismatch")
	}
	allocations, seen := map[string]struct{}{}, map[string]struct{}{}
	for _, allocation := range lease.StrategyAllocations {
		allocations[key(allocation.StrategyID, allocation.StrategyVersion)] = struct{}{}
	}
	for _, configuration := range configurations {
		if configuration.ID == nil || configuration.Version == nil || configuration.DefinitionPath == nil || configuration.ConfigPath == nil || !safeIdentity(*configuration.ID) || !safeIdentity(*configuration.Version) {
			return errors.New("strategy configuration is invalid")
		}
		value := key(*configuration.ID, *configuration.Version)
		if _, ok := allocations[value]; !ok {
			return errors.New("strategy configuration is outside lease")
		}
		if _, duplicate := seen[value]; duplicate {
			return errors.New("strategy configuration is duplicate")
		}
		seen[value] = struct{}{}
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
			return nil, errors.New("strategy definition path does not match identity")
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
		return "", errors.New("path must be repository relative")
	}
	cleaned := filepath.Clean(value)
	if cleaned == "." || cleaned == ".." || strings.HasPrefix(cleaned, ".."+string(filepath.Separator)) || !strings.EqualFold(filepath.Ext(cleaned), ".yaml") {
		return "", errors.New("path is not a repository YAML")
	}
	candidate := filepath.Join(root, cleaned)
	resolved, err := filepath.EvalSymlinks(candidate)
	if err != nil {
		return "", err
	}
	relative, err := filepath.Rel(root, resolved)
	if err != nil || relative == ".." || strings.HasPrefix(relative, ".."+string(filepath.Separator)) || filepath.IsAbs(relative) {
		return "", errors.New("path leaves repository")
	}
	info, err := os.Stat(resolved)
	if err != nil || info.IsDir() || !info.Mode().IsRegular() {
		return "", errors.New("path is not a regular file")
	}
	return filepath.ToSlash(cleaned), nil
}
func safeIdentity(value string) bool {
	return strings.TrimSpace(value) == value && value != "" && value != "." && value != ".." && !strings.ContainsAny(value, `/\\`) && !strings.ContainsRune(value, '\x00')
}
func key(id, version string) string { return id + "\x00" + version }
