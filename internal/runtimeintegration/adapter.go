package runtimeintegration

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/marketdata"
	"github.com/hauwei1108/ai-quant-lab/internal/policylease"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
)

// StrategyConfiguration is the explicit, manifest-friendly mapping from a
// lease identity to its immutable definition and evaluation configuration.
type StrategyConfiguration struct {
	Identity            StrategyIdentity
	ConfigPath          string
	MarketRegimePath    string
	SessionEvidencePath string
}

// Adapter wires only the read-only market and signal seams of Runtime.
type Adapter struct {
	product     marketdata.Product
	data        marketdata.Data
	source      EvaluationSource
	paperSource PaperEvaluationSource
	configs     map[string]StrategyConfiguration
}

var _ runtime.MarketSnapshotPort = (*Adapter)(nil)
var _ runtime.SignalCalculationPort = (*Adapter)(nil)

func NewAdapter(product marketdata.Product, data marketdata.Data, source EvaluationSource, configurations []StrategyConfiguration) (*Adapter, error) {
	if product != marketdata.ProductTX && product != marketdata.ProductTMF {
		return nil, errors.New("runtimeintegration: product 無效")
	}
	if data == nil || source == nil {
		return nil, errors.New("runtimeintegration: data/source 不可為 nil")
	}
	configs := make(map[string]StrategyConfiguration, len(configurations))
	for _, configuration := range configurations {
		if err := validateConfiguration(configuration); err != nil {
			return nil, err
		}
		key := strategyKey(configuration.Identity.ID, configuration.Identity.Version)
		if _, exists := configs[key]; exists {
			return nil, errors.New("runtimeintegration: strategy configuration 重複")
		}
		configs[key] = configuration
	}
	return &Adapter{product: product, data: data, source: source, configs: configs}, nil
}

func NewPaperAdapter(product marketdata.Product, data marketdata.Data, source PaperEvaluationSource, configurations []StrategyConfiguration) (*Adapter, error) {
	if product != marketdata.ProductTX && product != marketdata.ProductTMF {
		return nil, errors.New("runtimeintegration: product 無效")
	}
	if data == nil || source == nil {
		return nil, errors.New("runtimeintegration: data/paper source 不可為 nil")
	}
	configs := make(map[string]StrategyConfiguration, len(configurations))
	for _, configuration := range configurations {
		if err := validateConfiguration(configuration); err != nil {
			return nil, err
		}
		key := strategyKey(configuration.Identity.ID, configuration.Identity.Version)
		if _, exists := configs[key]; exists {
			return nil, errors.New("runtimeintegration: strategy configuration 重複")
		}
		configs[key] = configuration
	}
	return &Adapter{product: product, data: data, paperSource: source, configs: configs}, nil
}

func (a *Adapter) Snapshot(ctx context.Context, lease policylease.Lease) (runtime.MarketFrame, error) {
	if err := ctx.Err(); err != nil {
		return runtime.MarketFrame{}, err
	}
	requested, err := marketSession(lease.Session)
	if err != nil {
		return runtime.MarketFrame{}, err
	}
	summary, err := a.data.Summary(ctx, a.product, requested)
	if err != nil {
		return runtime.MarketFrame{}, fmt.Errorf("market summary: %w", err)
	}
	if summary.Product != a.product || summary.RequestedSession != requested || !summary.SessionComplete || !validDate(summary.Date) {
		return runtime.MarketFrame{}, errors.New("market summary 與 lease/request 不一致")
	}
	evidence, err := convertMarketEvidence(summary.Evidence)
	if err != nil {
		return runtime.MarketFrame{}, err
	}
	frame := runtime.MarketFrame{Product: string(a.product), Session: string(lease.Session), AsOf: summary.Date, Evidence: evidence}
	frame.FrameID = deterministicFrameID(frame)
	return frame, nil
}

func (a *Adapter) Calculate(ctx context.Context, frame runtime.MarketFrame, allocations []policylease.StrategyAllocation) ([]runtime.StrategySignal, error) {
	if err := validateFrame(frame, a.product); err != nil {
		return nil, err
	}
	if len(allocations) == 0 {
		return []runtime.StrategySignal{}, nil
	}
	seen := make(map[string]struct{}, len(allocations))
	result := make([]runtime.StrategySignal, 0, len(allocations))
	for _, allocation := range allocations {
		key := strategyKey(allocation.StrategyID, allocation.StrategyVersion)
		configuration, ok := a.configs[key]
		if !ok {
			return nil, errors.New("strategy configuration 缺漏")
		}
		if _, exists := seen[key]; exists {
			return nil, errors.New("strategy allocation 重複")
		}
		seen[key] = struct{}{}
		if err := ctx.Err(); err != nil {
			return nil, err
		}
		var evaluation EvaluationResult
		var err error
		if a.paperSource != nil {
			if strings.TrimSpace(configuration.MarketRegimePath) == "" {
				return nil, errors.New("strategy Paper Market Regime configuration 缺漏")
			}
			evaluation, err = a.paperSource.EvaluatePaper(ctx, PaperEvaluationRequest{EvaluationRequest: EvaluationRequest{Identity: configuration.Identity, Product: frame.Product, Session: frame.Session, AsOf: frame.AsOf, ConfigPath: configuration.ConfigPath}, MarketRegimePath: configuration.MarketRegimePath, SessionEvidencePath: configuration.SessionEvidencePath})
		} else {
			evaluation, err = a.source.Evaluate(ctx, EvaluationRequest{Identity: configuration.Identity, Product: frame.Product, Session: frame.Session, AsOf: frame.AsOf, ConfigPath: configuration.ConfigPath})
		}
		if err != nil {
			return nil, fmt.Errorf("strategy evaluate: %w", err)
		}
		if err := validateEvaluationForMode(evaluation, configuration.Identity, frame, a.paperSource != nil); err != nil {
			return nil, err
		}
		direction, err := signalDirection(evaluation.Signal.Effective)
		if err != nil {
			return nil, err
		}
		result = append(result, runtime.StrategySignal{StrategyID: allocation.StrategyID, StrategyVersion: allocation.StrategyVersion, Direction: direction, RawSignal: evaluation.Signal.Raw, EffectiveSignal: evaluation.Signal.Effective, OpeningGapGuard: evaluation.Signal.OpeningGapGuard, Evidence: convertEvaluationEvidence(evaluation.Evidence)})
	}
	return result, nil
}

func marketSession(session policylease.Session) (marketdata.Session, error) {
	switch session {
	case policylease.SessionDay:
		return marketdata.SessionDay, nil
	case policylease.SessionNight:
		return marketdata.SessionNight, nil
	case policylease.SessionCrossMidnight:
		return marketdata.SessionAll, nil
	default:
		return "", errors.New("lease session 無效")
	}
}

func validateConfiguration(configuration StrategyConfiguration) error {
	if strings.TrimSpace(configuration.Identity.ID) == "" || strings.TrimSpace(configuration.Identity.Version) == "" || strings.TrimSpace(configuration.Identity.DefinitionPath) == "" || strings.TrimSpace(configuration.ConfigPath) == "" {
		return errors.New("strategy configuration 不完整")
	}
	return nil
}

func validateFrame(frame runtime.MarketFrame, product marketdata.Product) error {
	if strings.TrimSpace(frame.FrameID) == "" || frame.Product != string(product) || strings.TrimSpace(frame.Session) == "" || strings.TrimSpace(frame.AsOf) == "" {
		return errors.New("market frame identity/product/session/as-of 無效")
	}
	if _, err := marketSession(policylease.Session(frame.Session)); err != nil {
		return err
	}
	if _, err := convertRuntimeEvidence(frame.Evidence); err != nil {
		return err
	}
	return nil
}

func validateEvaluation(evaluation EvaluationResult, identity StrategyIdentity, frame runtime.MarketFrame) error {
	return validateEvaluationForMode(evaluation, identity, frame, false)
}

func validateEvaluationForMode(evaluation EvaluationResult, identity StrategyIdentity, frame runtime.MarketFrame, paper bool) error {
	if evaluation.Identity != identity || evaluation.Product != frame.Product || evaluation.Session != frame.Session || evaluation.AsOf != frame.AsOf {
		return errors.New("strategy evaluate identity/product/session/as-of 不一致")
	}
	if strings.TrimSpace(evaluation.Window.ConfigStartDate) == "" || strings.TrimSpace(evaluation.Window.ConfigEndDate) == "" || evaluation.Window.MarketDataCutoff != frame.AsOf || !evaluation.Window.HistoricalConfigUnchanged {
		return errors.New("strategy evaluate window 不一致")
	}
	if paper {
		if evaluation.Authority != PaperReadOnlyAuthority() {
			return errors.New("strategy Paper evaluate authority 不符")
		}
	} else if evaluation.Authority != ResearchDryRunAuthority() {
		return errors.New("strategy evaluate authority 不符")
	}
	if len(evaluation.Evidence) == 0 {
		return errors.New("strategy evaluate evidence 缺漏")
	}
	for _, evidence := range evaluation.Evidence {
		if strings.TrimSpace(evidence.Type) == "" || strings.TrimSpace(evidence.Path) == "" || !validSHA(evidence.SHA256) {
			return errors.New("strategy evaluate evidence 無效")
		}
	}
	return nil
}

func signalDirection(signal string) (int, error) {
	switch signal {
	case "long":
		return 1, nil
	case "short":
		return -1, nil
	case "flat":
		return 0, nil
	default:
		return 0, errors.New("strategy signal 不合法")
	}
}

func convertMarketEvidence(items []marketdata.Evidence) ([]runtime.SourceEvidence, error) {
	if len(items) == 0 {
		return nil, errors.New("market summary evidence 缺漏")
	}
	result := make([]runtime.SourceEvidence, 0, len(items))
	for _, item := range items {
		if strings.TrimSpace(item.Type) == "" || strings.TrimSpace(item.Path) == "" || !validSHA(item.SHA256) {
			return nil, errors.New("market summary evidence 無效")
		}
		result = append(result, runtime.SourceEvidence{Type: item.Type, Path: item.Path, SHA256: item.SHA256})
	}
	return result, nil
}

func convertRuntimeEvidence(items []runtime.SourceEvidence) ([]runtime.SourceEvidence, error) {
	if len(items) == 0 {
		return nil, errors.New("market frame evidence 缺漏")
	}
	for _, item := range items {
		if strings.TrimSpace(item.Type) == "" || strings.TrimSpace(item.Path) == "" || !validSHA(item.SHA256) {
			return nil, errors.New("market frame evidence 無效")
		}
	}
	return items, nil
}

func convertEvaluationEvidence(items []EvidenceReference) []runtime.SourceEvidence {
	result := make([]runtime.SourceEvidence, 0, len(items))
	for _, item := range items {
		result = append(result, runtime.SourceEvidence{Type: item.Type, Path: item.Path, SHA256: item.SHA256})
	}
	return result
}

func deterministicFrameID(frame runtime.MarketFrame) string {
	h := sha256.New()
	fmt.Fprintf(h, "%s\x00%s\x00%s\x00", frame.Product, frame.Session, frame.AsOf)
	for _, evidence := range frame.Evidence {
		fmt.Fprintf(h, "%s\x00%s\x00%s\x00", evidence.Type, evidence.Path, evidence.SHA256)
	}
	return "market-frame-" + hex.EncodeToString(h.Sum(nil))
}

func strategyKey(id, version string) string { return id + "\x00" + version }
func validSHA(value string) bool {
	if len(value) != 64 {
		return false
	}
	for _, char := range value {
		if !(char >= '0' && char <= '9' || char >= 'a' && char <= 'f') {
			return false
		}
	}
	return true
}

func validDate(value string) bool {
	_, err := time.Parse("2006-01-02", value)
	return err == nil
}
