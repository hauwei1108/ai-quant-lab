// Package strategyeval adapts the fixed Strategy evaluate CLI contract to the
// read-only runtime evaluation seam.
package strategyeval

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"regexp"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/contract"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimeintegration"
	"github.com/hauwei1108/ai-quant-lab/internal/toolclient"
)

var (
	ErrInvalidRequest      = errors.New("strategyeval request invalid")
	ErrEvaluationFailed    = errors.New("strategyeval evaluation failed")
	ErrInvalidResponse     = errors.New("strategyeval response invalid")
	ErrIdentityMismatch    = errors.New("strategyeval identity mismatch")
	ErrWindowMismatch      = errors.New("strategyeval signal window mismatch")
	ErrAuthorityEscalation = errors.New("strategyeval authority escalation")
	ErrEvidenceInvalid     = errors.New("strategyeval evidence invalid")
)

var sha256Pattern = regexp.MustCompile(`^[0-9a-f]{64}$`)

// Adapter is the production Strategy evaluate adapter. Its only external
// seam is the injected toolclient.StrategyEvaluateRunner.
type Adapter struct {
	runner toolclient.StrategyEvaluateRunner
}

// NewAdapter constructs a read-only adapter over the fixed evaluate runner.
func NewAdapter(runner toolclient.StrategyEvaluateRunner) *Adapter { return &Adapter{runner: runner} }

var _ runtimeintegration.EvaluationSource = (*Adapter)(nil)

// Evaluate can only issue the runner's fixed research dry-run request and
// returns a result only after validating the complete domain payload.
func (a *Adapter) Evaluate(ctx context.Context, request runtimeintegration.EvaluationRequest) (runtimeintegration.EvaluationResult, error) {
	if err := validateRequest(request); err != nil {
		return runtimeintegration.EvaluationResult{}, err
	}
	if a == nil || a.runner == nil {
		return runtimeintegration.EvaluationResult{}, fmt.Errorf("%w: missing evaluate runner", ErrInvalidRequest)
	}
	result, err := a.runner.Evaluate(ctx, toolclient.StrategyEvaluateRequest{
		StrategyID: request.Identity.ID, StrategyVersion: request.Identity.Version,
		Product: request.Product, ConfigPath: request.ConfigPath, AsOf: request.AsOf,
	})
	if err != nil {
		return runtimeintegration.EvaluationResult{}, fmt.Errorf("%w: %v", ErrEvaluationFailed, err)
	}
	if result.ExitCode != 0 || result.Envelope.SchemaVersion != "1" || result.Envelope.Tool != "strategy" || result.Envelope.Command != "evaluate" || result.Envelope.Status != "ok" || result.Envelope.Error != nil {
		return runtimeintegration.EvaluationResult{}, fmt.Errorf("%w: exit=%d status=%q", ErrEvaluationFailed, result.ExitCode, result.Envelope.Status)
	}
	return decodeResult(request, result.Envelope)
}

type evaluateData struct {
	SignalID            *string          `json:"signal_id"`
	StrategyID          *string          `json:"strategy_id"`
	StrategyVersion     *string          `json:"strategy_version"`
	StrategyStage       *string          `json:"strategy_stage"`
	Purpose             *string          `json:"purpose"`
	AsOf                *string          `json:"as_of"`
	Product             *string          `json:"data_product,omitempty"`
	RawSignal           *string          `json:"raw_signal"`
	EffectiveSignal     *string          `json:"effective_signal"`
	OpeningGapGuard     *openingGapGuard `json:"opening_gap_guard"`
	SignalRuntimeWindow *signalWindow    `json:"signal_runtime_window"`
	PortfolioEligible   *bool            `json:"portfolio_eligible"`
	PortfolioDecision   *bool            `json:"portfolio_decision"`
	RiskApproved        *bool            `json:"risk_approved"`
	ExecutionAuthorized *bool            `json:"execution_authorized"`
	DryRun              *bool            `json:"dry_run"`
	Artifact            json.RawMessage  `json:"artifact"`
	SHA256              json.RawMessage  `json:"sha256"`
}

type openingGapGuard struct {
	ExecutionDate               *string  `json:"execution_date"`
	Contract                    *string  `json:"contract"`
	PriorClose                  *float64 `json:"prior_close"`
	MaximumDirectionalGapReturn *float64 `json:"maximum_directional_gap_return"`
}

type signalWindow struct {
	AsOf                           *string `json:"as_of"`
	ConfigStartDate                *string `json:"config_start_date,omitempty"`
	ConfigEndDate                  *string `json:"config_end_date,omitempty"`
	MarketDataCutoff               *string `json:"market_data_cutoff"`
	HistoricalConfigUnchanged      *bool   `json:"historical_config_unchanged"`
	ProspectiveExtensionRequested  *bool   `json:"prospective_extension_requested"`
	OperationalSessionEvidenceUsed *bool   `json:"operational_session_evidence_used"`
	ProspectiveExtensionUsed       *bool   `json:"prospective_extension_used"`
}

func decodeResult(request runtimeintegration.EvaluationRequest, envelope contract.Envelope) (runtimeintegration.EvaluationResult, error) {
	// Kept as a separate conversion boundary so fake runners cannot bypass the
	// same strict JSON rules enforced by the production toolclient decoder.
	dataValue := envelope.Data
	encoded, err := json.Marshal(dataValue)
	if err != nil {
		return runtimeintegration.EvaluationResult{}, fmt.Errorf("%w: data cannot be encoded", ErrInvalidResponse)
	}
	decoder := json.NewDecoder(bytes.NewReader(encoded))
	decoder.DisallowUnknownFields()
	var data evaluateData
	if err := decoder.Decode(&data); err != nil {
		return runtimeintegration.EvaluationResult{}, fmt.Errorf("%w: strict evaluate data: %v", ErrInvalidResponse, err)
	}
	var trailing any
	if err := decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return runtimeintegration.EvaluationResult{}, fmt.Errorf("%w: trailing evaluate data", ErrInvalidResponse)
	}
	if err := validateData(request, data); err != nil {
		return runtimeintegration.EvaluationResult{}, err
	}
	evidence := envelope.Evidence
	refs, err := decodeEvidence(evidence)
	if err != nil {
		return runtimeintegration.EvaluationResult{}, err
	}
	var openingGapGuard *runtime.OpeningGapGuard
	if data.OpeningGapGuard != nil {
		openingGapGuard = &runtime.OpeningGapGuard{ExecutionDate: *data.OpeningGapGuard.ExecutionDate, Contract: *data.OpeningGapGuard.Contract, PriorClose: *data.OpeningGapGuard.PriorClose, MaximumDirectionalGapReturn: *data.OpeningGapGuard.MaximumDirectionalGapReturn}
	}
	return runtimeintegration.EvaluationResult{
		Identity: request.Identity, Product: request.Product, Session: request.Session, AsOf: request.AsOf,
		Window:    runtimeintegration.EvaluationWindow{ConfigStartDate: optionalString(data.SignalRuntimeWindow.ConfigStartDate), ConfigEndDate: optionalString(data.SignalRuntimeWindow.ConfigEndDate), MarketDataCutoff: *data.SignalRuntimeWindow.MarketDataCutoff, HistoricalConfigUnchanged: true},
		Signal:    runtimeintegration.EvaluatedSignal{Raw: *data.RawSignal, Effective: *data.EffectiveSignal, OpeningGapGuard: openingGapGuard},
		Authority: runtimeintegration.EvaluationAuthority{Purpose: *data.Purpose, DryRun: true}, Evidence: refs,
	}, nil
}

func validateRequest(r runtimeintegration.EvaluationRequest) error {
	if strings.TrimSpace(r.Identity.ID) == "" || strings.TrimSpace(r.Identity.Version) == "" || strings.TrimSpace(r.Identity.DefinitionPath) == "" || strings.TrimSpace(r.ConfigPath) == "" || strings.TrimSpace(r.Session) == "" {
		return fmt.Errorf("%w: missing identity, session, or config", ErrInvalidRequest)
	}
	if r.Product != "TX" && r.Product != "TMF" {
		return fmt.Errorf("%w: unsupported product", ErrInvalidRequest)
	}
	if r.Session != "day" && r.Session != "night" && r.Session != "cross_midnight" {
		return fmt.Errorf("%w: unsupported session", ErrInvalidRequest)
	}
	parsed, err := time.Parse("2006-01-02", r.AsOf)
	if err != nil || parsed.Format("2006-01-02") != r.AsOf {
		return fmt.Errorf("%w: invalid as_of", ErrInvalidRequest)
	}
	return nil
}

func validateData(r runtimeintegration.EvaluationRequest, d evaluateData) error {
	if d.SignalID == nil || d.StrategyID == nil || d.StrategyVersion == nil || d.Purpose == nil || d.AsOf == nil || d.RawSignal == nil || d.EffectiveSignal == nil || d.SignalRuntimeWindow == nil || d.PortfolioDecision == nil || d.RiskApproved == nil || d.ExecutionAuthorized == nil || d.DryRun == nil || len(d.Artifact) == 0 || len(d.SHA256) == 0 {
		return fmt.Errorf("%w: missing required evaluate field", ErrInvalidResponse)
	}
	if *d.StrategyID != r.Identity.ID || *d.StrategyVersion != r.Identity.Version {
		return fmt.Errorf("%w: %w: strategy identity differs from request", ErrInvalidResponse, ErrIdentityMismatch)
	}
	if *d.Purpose != "research" || *d.DryRun != true || *d.AsOf != r.AsOf {
		return fmt.Errorf("%w: %w: purpose, dry-run, or as_of mismatch", ErrInvalidResponse, ErrWindowMismatch)
	}
	if d.Product != nil && *d.Product != r.Product {
		return fmt.Errorf("%w: %w: product differs from request", ErrInvalidResponse, ErrIdentityMismatch)
	}
	if !validSignal(*d.RawSignal) || !validSignal(*d.EffectiveSignal) {
		return fmt.Errorf("%w: signal classification invalid", ErrInvalidResponse)
	}
	if d.OpeningGapGuard != nil {
		guard := d.OpeningGapGuard
		if guard.ExecutionDate == nil || guard.Contract == nil || guard.PriorClose == nil || guard.MaximumDirectionalGapReturn == nil ||
			strings.TrimSpace(*guard.ExecutionDate) == "" || strings.TrimSpace(*guard.Contract) == "" || *guard.ExecutionDate != r.AsOf ||
			*guard.PriorClose <= 0 || *guard.MaximumDirectionalGapReturn < 0 || *guard.MaximumDirectionalGapReturn >= 1 {
			return fmt.Errorf("%w: opening gap guard invalid", ErrInvalidResponse)
		}
	}
	w := d.SignalRuntimeWindow
	if w.AsOf == nil || w.MarketDataCutoff == nil || w.HistoricalConfigUnchanged == nil || w.ProspectiveExtensionRequested == nil || w.OperationalSessionEvidenceUsed == nil || w.ProspectiveExtensionUsed == nil || *w.AsOf != r.AsOf || *w.MarketDataCutoff != r.AsOf || !*w.HistoricalConfigUnchanged || *w.ProspectiveExtensionRequested || *w.OperationalSessionEvidenceUsed || *w.ProspectiveExtensionUsed {
		return fmt.Errorf("%w: %w: signal window differs from research request", ErrInvalidResponse, ErrWindowMismatch)
	}
	if !nullJSON(d.Artifact) || !nullJSON(d.SHA256) {
		return fmt.Errorf("%w: research dry-run must not write an artifact", ErrInvalidResponse)
	}
	if *d.PortfolioDecision || *d.RiskApproved || *d.ExecutionAuthorized {
		return fmt.Errorf("%w: %w: authority was escalated", ErrInvalidResponse, ErrAuthorityEscalation)
	}
	return nil
}

func decodeEvidence(items []map[string]any) ([]runtimeintegration.EvidenceReference, error) {
	if len(items) == 0 {
		return nil, fmt.Errorf("%w: evidence is empty", ErrEvidenceInvalid)
	}
	refs := make([]runtimeintegration.EvidenceReference, 0, len(items))
	for _, item := range items {
		typ, okType := item["type"].(string)
		path, okPath := item["path"].(string)
		digest, okDigest := item["sha256"].(string)
		if !okType || !okPath || !okDigest || strings.TrimSpace(typ) == "" || strings.TrimSpace(path) == "" || strings.ContainsRune(path, '\x00') || !sha256Pattern.MatchString(digest) {
			return nil, fmt.Errorf("%w: %w: evidence field format invalid", ErrInvalidResponse, ErrEvidenceInvalid)
		}
		if manifest, present := item["manifest_sha256"]; present {
			value, ok := manifest.(string)
			if !ok || !sha256Pattern.MatchString(value) {
				return nil, fmt.Errorf("%w: %w: manifest_sha256 format invalid", ErrInvalidResponse, ErrEvidenceInvalid)
			}
		}
		if dataPath, present := item["data_path"]; present {
			value, ok := dataPath.(string)
			if !ok || strings.TrimSpace(value) == "" || strings.ContainsRune(value, '\x00') {
				return nil, fmt.Errorf("%w: %w: data_path format invalid", ErrInvalidResponse, ErrEvidenceInvalid)
			}
		}
		refs = append(refs, runtimeintegration.EvidenceReference{Type: typ, Path: path, SHA256: digest})
	}
	return refs, nil
}

func validSignal(value string) bool       { return value == "long" || value == "short" || value == "flat" }
func nullJSON(value json.RawMessage) bool { return bytes.Equal(bytes.TrimSpace(value), []byte("null")) }
func optionalString(value *string) string {
	if value == nil {
		return ""
	}
	return *value
}
