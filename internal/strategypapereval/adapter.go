// Package strategypapereval adapts the explicit prospective Strategy
// evaluate --purpose paper contract.  It has read-only Strategy authority and
// cannot create Portfolio, Risk, or Broker decisions.
package strategypapereval

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"regexp"
	"strings"

	"github.com/hauwei1108/ai-quant-lab/internal/contract"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimeintegration"
	"github.com/hauwei1108/ai-quant-lab/internal/toolclient"
)

var (
	ErrInvalidRequest  = errors.New("Paper evaluation request invalid")
	ErrEvaluation      = errors.New("Paper evaluation failed")
	ErrInvalidResponse = errors.New("Paper evaluation response invalid")
)

var sha256Pattern = regexp.MustCompile(`^[0-9a-f]{64}$`)

type Adapter struct {
	runner toolclient.StrategyPaperEvaluateRunner
}

func NewAdapter(runner toolclient.StrategyPaperEvaluateRunner) *Adapter {
	return &Adapter{runner: runner}
}

var _ runtimeintegration.PaperEvaluationSource = (*Adapter)(nil)

type evaluateData struct {
	SignalID                     *string                                    `json:"signal_id"`
	StrategyID                   *string                                    `json:"strategy_id"`
	StrategyVersion              *string                                    `json:"strategy_version"`
	StrategyStage                *string                                    `json:"strategy_stage"`
	Purpose                      *string                                    `json:"purpose"`
	AsOf                         *string                                    `json:"as_of"`
	Product                      *string                                    `json:"data_product"`
	RawSignal                    *string                                    `json:"raw_signal"`
	EffectiveSignal              *string                                    `json:"effective_signal"`
	OpeningGapGuard              *openingGapGuard                           `json:"opening_gap_guard"`
	Execution                    *runtimeintegration.SignalExecutionBinding `json:"execution_binding"`
	SignalRuntimeWindow          *signalWindow                              `json:"signal_runtime_window"`
	PortfolioEligible            *bool                                      `json:"portfolio_eligible"`
	PortfolioDecision            *bool                                      `json:"portfolio_decision"`
	RiskApproved                 *bool                                      `json:"risk_approved"`
	ExecutionAuthorized          *bool                                      `json:"execution_authorized"`
	DryRun                       *bool                                      `json:"dry_run"`
	ProtectiveStopDistancePoints json.RawMessage                            `json:"protective_stop_distance_points"`
	Artifact                     *string                                    `json:"artifact"`
	SHA256                       *string                                    `json:"sha256"`
}

type openingGapGuard struct {
	ExecutionDate               *string  `json:"execution_date"`
	Contract                    *string  `json:"contract"`
	PriorClose                  *float64 `json:"prior_close"`
	MaximumDirectionalGapReturn *float64 `json:"maximum_directional_gap_return"`
}

type signalWindow struct {
	AsOf                           *string `json:"as_of"`
	MarketDataCutoff               *string `json:"market_data_cutoff"`
	HistoricalConfigUnchanged      *bool   `json:"historical_config_unchanged"`
	ProspectiveExtensionRequested  *bool   `json:"prospective_extension_requested"`
	OperationalSessionEvidenceUsed *bool   `json:"operational_session_evidence_used"`
	ProspectiveExtensionUsed       *bool   `json:"prospective_extension_used"`
	ConfigStartDate                *string `json:"config_start_date"`
	ConfigEndDate                  *string `json:"config_end_date"`
}

func (a *Adapter) EvaluatePaper(ctx context.Context, request runtimeintegration.PaperEvaluationRequest) (runtimeintegration.EvaluationResult, error) {
	if a == nil || a.runner == nil || strings.TrimSpace(request.Identity.ID) == "" || strings.TrimSpace(request.Identity.Version) == "" || strings.TrimSpace(request.Identity.DefinitionPath) == "" || request.Product == "" || request.Session != "day" || request.AsOf == "" || strings.TrimSpace(request.ConfigPath) == "" || strings.TrimSpace(request.MarketRegimePath) == "" {
		return runtimeintegration.EvaluationResult{}, ErrInvalidRequest
	}
	result, err := a.runner.EvaluatePaper(ctx, toolclient.StrategyPaperEvaluateRequest{StrategyID: request.Identity.ID, StrategyVersion: request.Identity.Version, Product: request.Product, ConfigPath: request.ConfigPath, AsOf: request.AsOf, MarketRegimePath: request.MarketRegimePath, SessionEvidencePath: request.SessionEvidencePath})
	if err != nil {
		return runtimeintegration.EvaluationResult{}, fmt.Errorf("%w: %v", ErrEvaluation, err)
	}
	if result.ExitCode != 0 || result.Envelope.SchemaVersion != "1" || result.Envelope.Tool != "strategy" || result.Envelope.Command != "evaluate" || result.Envelope.Status != "ok" || result.Envelope.Error != nil {
		return runtimeintegration.EvaluationResult{}, fmt.Errorf("%w: exit/status", ErrEvaluation)
	}
	return decode(request, result.Envelope)
}

func decode(request runtimeintegration.PaperEvaluationRequest, envelope contract.Envelope) (runtimeintegration.EvaluationResult, error) {
	encoded, err := json.Marshal(envelope.Data)
	if err != nil {
		return runtimeintegration.EvaluationResult{}, ErrInvalidResponse
	}
	decoder := json.NewDecoder(bytes.NewReader(encoded))
	decoder.DisallowUnknownFields()
	var data evaluateData
	if err := decoder.Decode(&data); err != nil {
		return runtimeintegration.EvaluationResult{}, fmt.Errorf("%w: %v", ErrInvalidResponse, err)
	}
	var trailing any
	if err := decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return runtimeintegration.EvaluationResult{}, ErrInvalidResponse
	}
	if data.SignalID == nil || data.StrategyID == nil || data.StrategyVersion == nil || data.Purpose == nil || data.AsOf == nil || data.RawSignal == nil || data.EffectiveSignal == nil || data.SignalRuntimeWindow == nil || data.PortfolioDecision == nil || data.RiskApproved == nil || data.ExecutionAuthorized == nil || data.DryRun == nil || data.Artifact == nil || data.SHA256 == nil || *data.Artifact == "" || !sha256Pattern.MatchString(*data.SHA256) {
		return runtimeintegration.EvaluationResult{}, fmt.Errorf("%w: required field missing", ErrInvalidResponse)
	}
	if *data.StrategyID != request.Identity.ID || *data.StrategyVersion != request.Identity.Version || *data.Purpose != "paper" || *data.AsOf != request.AsOf || data.Product != nil && *data.Product != request.Product || *data.DryRun || *data.PortfolioDecision || *data.RiskApproved || *data.ExecutionAuthorized || !validSignal(*data.RawSignal) || !validSignal(*data.EffectiveSignal) {
		return runtimeintegration.EvaluationResult{}, fmt.Errorf("%w: identity, authority, or signal mismatch", ErrInvalidResponse)
	}
	window := data.SignalRuntimeWindow
	if window.AsOf == nil || window.MarketDataCutoff == nil || window.HistoricalConfigUnchanged == nil || window.ProspectiveExtensionRequested == nil || window.OperationalSessionEvidenceUsed == nil || window.ProspectiveExtensionUsed == nil || *window.AsOf != request.AsOf || *window.MarketDataCutoff != request.AsOf || !*window.HistoricalConfigUnchanged || !*window.ProspectiveExtensionRequested || *window.OperationalSessionEvidenceUsed != (strings.TrimSpace(request.SessionEvidencePath) != "") || !*window.ProspectiveExtensionUsed {
		return runtimeintegration.EvaluationResult{}, fmt.Errorf("%w: prospective freshness mismatch", ErrInvalidResponse)
	}
	refs, err := evidence(envelope.Evidence)
	if err != nil {
		return runtimeintegration.EvaluationResult{}, err
	}
	var guard *runtime.OpeningGapGuard
	if data.OpeningGapGuard != nil {
		g := data.OpeningGapGuard
		if g.ExecutionDate == nil || g.Contract == nil || g.PriorClose == nil || g.MaximumDirectionalGapReturn == nil || *g.ExecutionDate != request.AsOf || strings.TrimSpace(*g.Contract) == "" || *g.PriorClose <= 0 || *g.MaximumDirectionalGapReturn < 0 || *g.MaximumDirectionalGapReturn >= 1 {
			return runtimeintegration.EvaluationResult{}, fmt.Errorf("%w: opening guard", ErrInvalidResponse)
		}
		guard = &runtime.OpeningGapGuard{ExecutionDate: *g.ExecutionDate, Contract: *g.Contract, PriorClose: *g.PriorClose, MaximumDirectionalGapReturn: *g.MaximumDirectionalGapReturn}
	}
	var stop float64
	if len(data.ProtectiveStopDistancePoints) > 0 && string(data.ProtectiveStopDistancePoints) != "null" {
		if json.Unmarshal(data.ProtectiveStopDistancePoints, &stop) != nil || math.IsNaN(stop) || math.IsInf(stop, 0) || stop < 0 || *data.EffectiveSignal != "flat" && stop == 0 {
			return runtimeintegration.EvaluationResult{}, ErrInvalidResponse
		}
	}
	if data.Execution != nil && (data.Execution.ExecutionDate != request.AsOf || !regexp.MustCompile(`^[0-9]{6}$`).MatchString(data.Execution.Contract) || guard != nil && (guard.ExecutionDate != data.Execution.ExecutionDate || guard.Contract != data.Execution.Contract)) {
		return runtimeintegration.EvaluationResult{}, ErrInvalidResponse
	}
	return runtimeintegration.EvaluationResult{PortfolioEligible: data.PortfolioEligible != nil && *data.PortfolioEligible, Identity: request.Identity, Product: request.Product, Session: request.Session, AsOf: request.AsOf, Window: runtimeintegration.EvaluationWindow{ConfigStartDate: optional(window.ConfigStartDate), ConfigEndDate: optional(window.ConfigEndDate), MarketDataCutoff: *window.MarketDataCutoff, HistoricalConfigUnchanged: true}, Signal: runtimeintegration.EvaluatedSignal{ID: *data.SignalID, ArtifactPath: *data.Artifact, ArtifactSHA256: *data.SHA256, ProtectiveStopDistancePoints: stop, Raw: *data.RawSignal, Effective: *data.EffectiveSignal, OpeningGapGuard: guard, Execution: data.Execution}, Authority: runtimeintegration.PaperReadOnlyAuthority(), Evidence: refs}, nil
}

func evidence(items []map[string]any) ([]runtimeintegration.EvidenceReference, error) {
	if len(items) == 0 {
		return nil, fmt.Errorf("%w: evidence missing", ErrInvalidResponse)
	}
	out := make([]runtimeintegration.EvidenceReference, 0, len(items))
	for _, item := range items {
		typ, typOK := item["type"].(string)
		path, pathOK := item["path"].(string)
		digest, digestOK := item["sha256"].(string)
		if !typOK || !pathOK || !digestOK || strings.TrimSpace(typ) == "" || strings.TrimSpace(path) == "" || !sha256Pattern.MatchString(digest) {
			return nil, fmt.Errorf("%w: evidence invalid", ErrInvalidResponse)
		}
		out = append(out, runtimeintegration.EvidenceReference{Type: typ, Path: path, SHA256: digest})
	}
	return out, nil
}

func validSignal(value string) bool { return value == "long" || value == "short" || value == "flat" }
func optional(value *string) string {
	if value == nil {
		return ""
	}
	return *value
}
