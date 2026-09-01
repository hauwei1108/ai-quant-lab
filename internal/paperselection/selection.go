// Package paperselection owns the daily strategy-selection seam between the
// read-only Strategy/Signal contracts and one bounded local Paper request.
// It validates an Agent decision; it never ranks or chooses a strategy.
package paperselection

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"reflect"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/marketdata"
	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
	"github.com/hauwei1108/ai-quant-lab/internal/papercontract"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
	"github.com/hauwei1108/ai-quant-lab/internal/paperruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/policylease"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimeintegration"
	"github.com/hauwei1108/ai-quant-lab/internal/strategycatalog"
)

const (
	DecisionCash   = papercontract.DecisionCash
	DecisionOrders = papercontract.DecisionOrders
)

var (
	ErrInvalidRequest        = errors.New("paper selection request 無效")
	ErrInvalidDecision       = errors.New("paper selection Agent decision 無效")
	ErrSelectionNotCandidate = errors.New("paper selection 不是已評估的合格候選")
)

// Catalog is the read-only Strategy list/show seam.
type Catalog interface {
	List(context.Context, strategycatalog.ListQuery) ([]strategycatalog.StrategySummary, error)
	Get(context.Context, strategycatalog.StrategyRef) (strategycatalog.StrategyDetails, error)
}

// SignalSource is deliberately the existing Runtime signal seam. A concrete
// adapter may call the frozen Strategy evaluate contract; this module only
// checks the returned identity and evidence.
type SignalSource interface {
	Calculate(context.Context, runtime.MarketFrame, []policylease.StrategyAllocation) ([]runtime.StrategySignal, error)
}

type Selector struct {
	catalog                Catalog
	signals                SignalSource
	requirePaperProvenance bool
}

// AssessmentRequest describes one daily, day-session assessment.
type AssessmentRequest struct {
	CycleID  string
	At       time.Time
	Market   runtime.MarketFrame
	Context  papercontract.TaskContext
	Regime   papercontract.MarketRegime
	Contract papercontract.Contract
}

type CandidateEvaluation struct {
	Ref           strategycatalog.StrategyRef `json:"strategy"`
	Stage         string                      `json:"stage"`
	Signal        runtime.StrategySignal      `json:"signal"`
	AsOf          string                      `json:"as_of"`
	MarketFrameID string                      `json:"market_frame_id"`
	ContextID     string                      `json:"context_id"`
	RegimeID      string                      `json:"regime_id"`
}

type CandidateRejection struct {
	Ref    strategycatalog.StrategyRef `json:"strategy"`
	Reason string                      `json:"reason"`
}

type Assessment struct {
	CycleID          string                     `json:"cycle_id"`
	At               time.Time                  `json:"at"`
	Market           runtime.MarketFrame        `json:"market"`
	Candidates       []CandidateEvaluation      `json:"candidates"`
	Rejected         []CandidateRejection       `json:"rejected"`
	Blocked          bool                       `json:"blocked"`
	Context          papercontract.TaskContext  `json:"task_context"`
	Regime           papercontract.MarketRegime `json:"market_regime"`
	Contract         papercontract.Contract     `json:"contract"`
	assessmentDigest string
}

// AgentDecision is the only selection input accepted from the Agent. The
// module does not infer a winner when multiple candidates have the same or
// opposite directions.
type AgentDecision = runtime.PortfolioDecision

// LocalPaperRequest is the bounded handoff to the Go local Paper runner. The
// lease allocation, decision identity, and signal identity are deliberately
// repeated so the receiving Runtime can cross-check them.
type LocalPaperRequest struct {
	RequestID        string                     `json:"request_id"`
	CycleID          string                     `json:"cycle_id"`
	At               time.Time                  `json:"at"`
	Decision         runtime.PortfolioDecision  `json:"portfolio_decision"`
	Lease            policylease.Lease          `json:"policy_lease"`
	LeaseJSON        []byte                     `json:"lease_json"`
	Candidates       []CandidateEvaluation      `json:"candidates"`
	Signals          []runtime.StrategySignal   `json:"signals"`
	Context          papercontract.TaskContext  `json:"task_context"`
	Regime           papercontract.MarketRegime `json:"market_regime"`
	Contract         papercontract.Contract     `json:"contract"`
	AssessmentDigest string                     `json:"assessment_digest"`
	ContextDigest    string                     `json:"context_digest"`
	requestDigest    string
}

// LocalPaperBindings are already-authorized local adapters and fixture market
// inputs. They do not add formal Broker or Live authority.
type LocalPaperBindings struct {
	Market            runtime.MarketSnapshotPort
	Risk              paperrisk.TMFPolicy13Request
	EntryMarket       paperbroker.TMFMarketSummary
	ExitMarket        paperbroker.TMFMarketSummary
	ProtectiveStopTWD float64
}

// BindLocalPaper turns the verified selection into the existing PaperCycle
// request. Opening-gap enforcement remains in the Runtime signal port.
func (r LocalPaperRequest) BindLocalPaper(bindings LocalPaperBindings) (paperruntime.PaperCycleRequest, error) {
	if strings.TrimSpace(r.RequestID) == "" || strings.TrimSpace(r.CycleID) == "" || r.At.IsZero() || len(r.LeaseJSON) == 0 || bindings.Market == nil {
		return paperruntime.PaperCycleRequest{}, ErrInvalidRequest
	}
	date, err := papercontract.DateAt(r.At)
	if err != nil || papercontract.ValidateTaskContext(r.Context, "TMF", "day", date) != nil || papercontract.ValidateRegime(r.Regime, "TMF", "day", date) != nil || papercontract.ValidateContract(r.Contract, "TMF", "day") != nil || r.AssessmentDigest == "" || r.ContextDigest == "" {
		return paperruntime.PaperCycleRequest{}, ErrInvalidRequest
	}
	if r.requestDigest == "" || r.requestDigest != localPaperDigest(r) || r.RequestID != "local-paper-request-"+r.requestDigest[:32] {
		return paperruntime.PaperCycleRequest{}, fmt.Errorf("%w: request integrity mismatch", ErrInvalidRequest)
	}
	decodedLease, err := policylease.DecodeStrict(r.LeaseJSON)
	if err != nil {
		return paperruntime.PaperCycleRequest{}, fmt.Errorf("%w: lease decode: %v", ErrInvalidRequest, err)
	}
	if !sameLease(decodedLease, r.Lease) {
		return paperruntime.PaperCycleRequest{}, fmt.Errorf("%w: lease identity mismatch", ErrInvalidRequest)
	}
	if err := policylease.Validate(decodedLease, r.At); err != nil {
		return paperruntime.PaperCycleRequest{}, fmt.Errorf("%w: lease validation: %v", ErrInvalidRequest, err)
	}
	if err := validateBoundDecision(r.Decision, decodedLease, r.Signals); err != nil {
		return paperruntime.PaperCycleRequest{}, err
	}
	decision := r.Decision
	return paperruntime.PaperCycleRequest{
		CycleID: r.CycleID, At: r.At, LeaseJSON: append([]byte(nil), r.LeaseJSON...), PortfolioDecision: &decision,
		RequestID: r.RequestID, AssessmentDigest: r.AssessmentDigest, ContextDigest: r.ContextDigest,
		Market: bindings.Market, Signals: boundSignalPort{signals: append([]runtime.StrategySignal(nil), r.Signals...), entry: bindings.EntryMarket, at: r.At},
		Risk: bindings.Risk, EntryMarket: bindings.EntryMarket, ExitMarket: bindings.ExitMarket, ProtectiveStopTWD: bindings.ProtectiveStopTWD,
	}, nil
}

func sameLease(left, right policylease.Lease) bool {
	return left.SchemaVersion == right.SchemaVersion &&
		left.LeaseID == right.LeaseID &&
		left.LeaseVersion == right.LeaseVersion &&
		left.IssuedAt.Equal(right.IssuedAt) &&
		left.ExpiresAt.Equal(right.ExpiresAt) &&
		left.Session == right.Session &&
		reflect.DeepEqual(left.StrategyAllocations, right.StrategyAllocations) &&
		left.RiskBudget == right.RiskBudget &&
		left.NoTrade == right.NoTrade &&
		reflect.DeepEqual(left.InvalidationConditions, right.InvalidationConditions)
}

type boundSignalPort struct {
	signals []runtime.StrategySignal
	entry   paperbroker.TMFMarketSummary
	at      time.Time
}

func (p boundSignalPort) Calculate(context.Context, runtime.MarketFrame, []policylease.StrategyAllocation) ([]runtime.StrategySignal, error) {
	return runtime.ApplyOpeningGapGuards(p.signals, runtime.OpeningObservation{Contract: p.entry.Contract, ObservedAt: p.entry.ObservedAt, Open: p.entry.Open, Completed: p.entry.Completed, EvaluatedAt: p.at}), nil
}

func NewSelector(catalog Catalog, signals SignalSource) (*Selector, error) {
	if catalog == nil || signals == nil {
		return nil, ErrInvalidRequest
	}
	return &Selector{catalog: catalog, signals: signals}, nil
}

// NewRuntimeSelector composes the existing read-only market/evaluation
// integration adapter with the daily selection seam. Configuration is
// explicit per strategy identity; this prevents a version from silently
// inheriting another strategy's evaluation file.
func NewRuntimeSelector(product marketdata.Product, data marketdata.Data, catalog Catalog, source runtimeintegration.EvaluationSource, configurations []runtimeintegration.StrategyConfiguration) (*Selector, error) {
	adapter, err := runtimeintegration.NewAdapter(product, data, source, configurations)
	if err != nil {
		return nil, err
	}
	return NewSelector(catalog, adapter)
}

// NewPaperRuntimeSelector is the explicit prospective Paper counterpart to
// NewRuntimeSelector.  It cannot consume the research dry-run EvaluationSource.
func NewPaperRuntimeSelector(product marketdata.Product, data marketdata.Data, catalog Catalog, source runtimeintegration.PaperEvaluationSource, configurations []runtimeintegration.StrategyConfiguration) (*Selector, error) {
	if catalog == nil {
		return nil, ErrInvalidRequest
	}
	adapter, err := runtimeintegration.NewPaperAdapter(product, data, source, configurations)
	if err != nil {
		return nil, err
	}
	return &Selector{catalog: catalog, signals: adapter, requirePaperProvenance: true}, nil
}

// Assess lists every registered strategy, then evaluates only candidates that
// are independently Paper eligible for this product/session. A bad candidate
// is recorded as rejected and cannot turn into exposure by omission.
func (s *Selector) Assess(ctx context.Context, request AssessmentRequest) (Assessment, error) {
	if ctx == nil || s == nil || s.catalog == nil || s.signals == nil ||
		strings.TrimSpace(request.CycleID) == "" || request.At.IsZero() ||
		request.Market.FrameID == "" || request.Market.Product != "TMF" ||
		request.Market.Session != string(policylease.SessionDay) ||
		!validDate(request.Market.AsOf) {
		return Assessment{}, ErrInvalidRequest
	}
	asOf, err := papercontract.DateAt(request.At)
	if err != nil || request.Market.AsOf != asOf || papercontract.ValidateEvidence(convertEvidence(request.Market.Evidence)) != nil || papercontract.ValidateTaskContext(request.Context, request.Market.Product, request.Market.Session, asOf) != nil || papercontract.ValidateRegime(request.Regime, request.Market.Product, request.Market.Session, asOf) != nil || papercontract.ValidateContract(request.Contract, request.Market.Product, request.Market.Session) != nil {
		return Assessment{}, ErrInvalidRequest
	}
	if err := ctx.Err(); err != nil {
		return Assessment{}, err
	}
	rows, err := s.catalog.List(ctx, strategycatalog.ListQuery{})
	if err != nil {
		return Assessment{}, err
	}
	assessment := Assessment{CycleID: request.CycleID, At: request.At, Market: request.Market, Candidates: []CandidateEvaluation{}, Rejected: []CandidateRejection{}, Context: request.Context, Regime: request.Regime, Contract: request.Contract}
	for _, row := range rows {
		if err := ctx.Err(); err != nil {
			return Assessment{}, err
		}
		ref := strategycatalog.StrategyRef{StrategyID: row.StrategyID, Version: row.Version}
		details, err := s.catalog.Get(ctx, ref)
		if err != nil {
			assessment.Rejected = append(assessment.Rejected, CandidateRejection{Ref: ref, Reason: "strategy_show_unavailable"})
			if paperStage(row.Stage) {
				assessment.Blocked = true
			}
			continue
		}
		if details.Ref != ref {
			assessment.Rejected = append(assessment.Rejected, CandidateRejection{Ref: ref, Reason: "strategy_identity_drift"})
			assessment.Blocked = true
			continue
		}
		if reason := eligibleReason(details, request.Market, request.Contract); reason != "" {
			assessment.Rejected = append(assessment.Rejected, CandidateRejection{Ref: ref, Reason: reason})
			if reason != "strategy_not_paper_eligible" {
				assessment.Blocked = true
			}
			continue
		}
		allocation := []policylease.StrategyAllocation{{StrategyID: ref.StrategyID, StrategyVersion: ref.Version, WeightBPS: 10000}}
		calculated, err := s.signals.Calculate(ctx, request.Market, allocation)
		if err != nil {
			assessment.Rejected = append(assessment.Rejected, CandidateRejection{Ref: ref, Reason: "strategy_signal_unavailable"})
			assessment.Blocked = true
			continue
		}
		if len(calculated) != 1 || calculated[0].StrategyID != ref.StrategyID || calculated[0].StrategyVersion != ref.Version {
			assessment.Rejected = append(assessment.Rejected, CandidateRejection{Ref: ref, Reason: "strategy_signal_identity_mismatch"})
			assessment.Blocked = true
			continue
		}
		if reason := signalReason(calculated[0]); reason != "" {
			assessment.Rejected = append(assessment.Rejected, CandidateRejection{Ref: ref, Reason: reason})
			assessment.Blocked = true
			continue
		}
		if s.requirePaperProvenance && !regimeEvidenceMatches(calculated[0], request.Regime) {
			assessment.Rejected = append(assessment.Rejected, CandidateRejection{Ref: ref, Reason: "market_regime_evidence_mismatch"})
			assessment.Blocked = true
			continue
		}
		assessment.Candidates = append(assessment.Candidates, CandidateEvaluation{Ref: ref, Stage: details.Lifecycle.Stage, Signal: calculated[0], AsOf: asOf, MarketFrameID: request.Market.FrameID, ContextID: request.Context.ContextID, RegimeID: request.Regime.RegimeID})
	}
	assessment.assessmentDigest = assessmentDigest(assessment)
	return assessment, nil
}

// BuildLocalPaperRequest validates the Agent's explicit cash/orders choice and
// constructs a single no-trade or one-contract Policy Lease.
func (s *Selector) BuildLocalPaperRequest(assessment Assessment, decision AgentDecision) (LocalPaperRequest, error) {
	if s == nil || strings.TrimSpace(assessment.CycleID) == "" || assessment.At.IsZero() ||
		assessment.Market.Product != "TMF" || assessment.Market.Session != string(policylease.SessionDay) || assessment.assessmentDigest == "" || assessment.assessmentDigest != assessmentDigest(assessment) {
		return LocalPaperRequest{}, ErrInvalidRequest
	}
	asOf, dateErr := papercontract.DateAt(assessment.At)
	if dateErr != nil || papercontract.ValidateTaskContext(assessment.Context, "TMF", "day", asOf) != nil || papercontract.ValidateRegime(assessment.Regime, "TMF", "day", asOf) != nil || papercontract.ValidateContract(assessment.Contract, "TMF", "day") != nil {
		return LocalPaperRequest{}, ErrInvalidRequest
	}
	if strings.TrimSpace(decision.Rationale) == "" || strings.TrimSpace(decision.Rationale) != decision.Rationale {
		return LocalPaperRequest{}, ErrInvalidDecision
	}
	if decision.Decision != DecisionCash && decision.Decision != DecisionOrders {
		return LocalPaperRequest{}, ErrInvalidDecision
	}
	if decision.Decision == DecisionCash {
		if decision.StrategyID != "" || decision.StrategyVersion != "" {
			return LocalPaperRequest{}, ErrInvalidDecision
		}
		return buildRequest(assessment, decision, nil)
	}
	if assessment.Blocked {
		return LocalPaperRequest{}, ErrInvalidDecision
	}
	if strings.TrimSpace(decision.StrategyID) == "" || strings.TrimSpace(decision.StrategyVersion) == "" {
		return LocalPaperRequest{}, ErrInvalidDecision
	}
	for index := range assessment.Candidates {
		candidate := &assessment.Candidates[index]
		if candidate.Ref.StrategyID == decision.StrategyID && candidate.Ref.Version == decision.StrategyVersion {
			return buildRequest(assessment, decision, candidate)
		}
	}
	return LocalPaperRequest{}, ErrSelectionNotCandidate
}

func buildRequest(assessment Assessment, decision AgentDecision, selected *CandidateEvaluation) (LocalPaperRequest, error) {
	noTrade := decision.Decision == DecisionCash
	lease := policylease.Lease{
		SchemaVersion:          policylease.SchemaVersion,
		LeaseID:                "paper-lease:" + assessment.CycleID,
		LeaseVersion:           "1",
		IssuedAt:               assessment.At.Add(-time.Minute),
		ExpiresAt:              assessment.At.Add(6 * time.Hour),
		Session:                policylease.SessionDay,
		StrategyAllocations:    []policylease.StrategyAllocation{},
		RiskBudget:             policylease.RiskBudget{MaxContracts: 0},
		NoTrade:                noTrade,
		InvalidationConditions: []policylease.InvalidationCondition{{Code: "daily_agent_decision", Description: "每日 Agent 選擇或現金決策失效時保持空手。"}},
	}
	var signals []runtime.StrategySignal
	if selected != nil {
		lease.NoTrade = false
		lease.RiskBudget.MaxContracts = 1
		lease.StrategyAllocations = []policylease.StrategyAllocation{{StrategyID: selected.Ref.StrategyID, StrategyVersion: selected.Ref.Version, WeightBPS: 10000}}
		signals = []runtime.StrategySignal{selected.Signal}
	} else {
		signals = []runtime.StrategySignal{}
	}
	if err := policylease.Validate(lease, assessment.At); err != nil {
		return LocalPaperRequest{}, fmt.Errorf("%w: policy lease: %v", ErrInvalidRequest, err)
	}
	leaseJSON, err := json.Marshal(lease)
	if err != nil {
		return LocalPaperRequest{}, fmt.Errorf("%w: encode policy lease: %v", ErrInvalidRequest, err)
	}
	contextDigest, err := papercontract.Digest(assessment.Context)
	if err != nil {
		return LocalPaperRequest{}, fmt.Errorf("%w: context identity", ErrInvalidRequest)
	}
	request := LocalPaperRequest{
		CycleID:    assessment.CycleID,
		At:         assessment.At,
		Decision:   decision,
		Lease:      lease,
		LeaseJSON:  leaseJSON,
		Candidates: append([]CandidateEvaluation(nil), assessment.Candidates...),
		Signals:    signals,
		Context:    assessment.Context, Regime: assessment.Regime, Contract: assessment.Contract,
		AssessmentDigest: assessment.assessmentDigest, ContextDigest: contextDigest,
	}
	digest := localPaperDigest(request)
	request.RequestID = "local-paper-request-" + digest[:32]
	request.requestDigest = digest
	return request, nil
}

func eligibleReason(details strategycatalog.StrategyDetails, market runtime.MarketFrame, contract papercontract.Contract) string {
	if details.Ref.StrategyID == "" || details.Ref.Version == "" || details.Ref.StrategyID != details.Lifecycle.StrategyID || details.Ref.Version != details.Lifecycle.Version {
		return "strategy_identity_drift"
	}
	if !paperStage(details.Lifecycle.Stage) || !details.PortfolioEvaluationEligible || !details.PortfolioEligible {
		return "strategy_not_paper_eligible"
	}
	if details.Market.Product != market.Product || details.Market.Session != market.Session || details.Market.Product != contract.Product || details.Market.Session != contract.Session || details.Market.Frequency != contract.Frequency {
		return "strategy_market_scope_mismatch"
	}
	if len(details.EvidenceRefs) == 0 {
		return "strategy_evidence_missing"
	}
	for _, evidence := range details.EvidenceRefs {
		if strings.TrimSpace(evidence.Type) == "" || strings.TrimSpace(evidence.Path) == "" || !validSHA(evidence.SHA256) {
			return "strategy_evidence_invalid"
		}
	}
	return ""
}

func signalReason(signal runtime.StrategySignal) string {
	if strings.TrimSpace(signal.StrategyID) == "" || strings.TrimSpace(signal.StrategyVersion) == "" {
		return "strategy_signal_identity_missing"
	}
	if signal.Direction < -1 || signal.Direction > 1 {
		return "strategy_signal_invalid"
	}
	if signal.RawSignal == "" || signal.EffectiveSignal == "" || !validSignalValue(signal.RawSignal) || !validSignalValue(signal.EffectiveSignal) {
		return "strategy_signal_invalid"
	}
	if signal.EffectiveSignal != signalValue(signal.Direction) {
		return "strategy_signal_invalid"
	}
	if len(signal.Evidence) == 0 {
		return "signal_evidence_missing"
	}
	for _, evidence := range signal.Evidence {
		if strings.TrimSpace(evidence.Type) == "" || strings.TrimSpace(evidence.Path) == "" || !validSHA(evidence.SHA256) {
			return "signal_evidence_invalid"
		}
	}
	if signal.StrategyID == runtime.ForeignPositioningStrategyID && signal.Direction != 0 && signal.OpeningGapGuard == nil {
		return "foreign_opening_gap_guard_missing"
	}
	return ""
}

func regimeEvidenceMatches(signal runtime.StrategySignal, regime papercontract.MarketRegime) bool {
	for _, expected := range regime.Evidence {
		for _, actual := range signal.Evidence {
			if actual.Type == expected.Type && actual.Path == expected.Path && actual.SHA256 == expected.SHA256 {
				return true
			}
		}
	}
	return false
}

func validateBoundDecision(decision runtime.PortfolioDecision, lease policylease.Lease, signals []runtime.StrategySignal) error {
	allocations := make([]papercontract.Identity, 0, len(lease.StrategyAllocations))
	weights := make([]int, 0, len(lease.StrategyAllocations))
	for _, allocation := range lease.StrategyAllocations {
		allocations = append(allocations, papercontract.Identity{StrategyID: allocation.StrategyID, StrategyVersion: allocation.StrategyVersion})
		weights = append(weights, allocation.WeightBPS)
	}
	identities := make([]papercontract.Identity, 0, len(signals))
	for _, signal := range signals {
		identities = append(identities, papercontract.Identity{StrategyID: signal.StrategyID, StrategyVersion: signal.StrategyVersion})
	}
	err := papercontract.ValidateDecision(papercontract.Decision{Decision: decision.Decision, StrategyID: decision.StrategyID, StrategyVersion: decision.StrategyVersion, Rationale: decision.Rationale}, papercontract.LeaseState{NoTrade: lease.NoTrade, MaxContracts: lease.RiskBudget.MaxContracts, Allocations: allocations, AllocationWeight: weights}, identities, true)
	if err != nil {
		return ErrInvalidDecision
	}
	return nil
}

func convertEvidence(items []runtime.SourceEvidence) []papercontract.Evidence {
	result := make([]papercontract.Evidence, 0, len(items))
	for _, item := range items {
		result = append(result, papercontract.Evidence{Type: item.Type, Path: item.Path, SHA256: item.SHA256})
	}
	return result
}

func assessmentDigest(value Assessment) string {
	digest, _ := papercontract.Digest(struct {
		CycleID    string
		At         time.Time
		Market     runtime.MarketFrame
		Candidates []CandidateEvaluation
		Rejected   []CandidateRejection
		Blocked    bool
		Context    papercontract.TaskContext
		Regime     papercontract.MarketRegime
		Contract   papercontract.Contract
	}{value.CycleID, value.At, value.Market, value.Candidates, value.Rejected, value.Blocked, value.Context, value.Regime, value.Contract})
	return digest
}

func localPaperDigest(value LocalPaperRequest) string {
	digest, _ := papercontract.Digest(struct {
		CycleID          string
		At               time.Time
		Decision         runtime.PortfolioDecision
		Lease            policylease.Lease
		Candidates       []CandidateEvaluation
		Signals          []runtime.StrategySignal
		Context          papercontract.TaskContext
		Regime           papercontract.MarketRegime
		Contract         papercontract.Contract
		AssessmentDigest string
		ContextDigest    string
	}{value.CycleID, value.At, value.Decision, value.Lease, value.Candidates, value.Signals, value.Context, value.Regime, value.Contract, value.AssessmentDigest, value.ContextDigest})
	return digest
}

func validSignalValue(value string) bool {
	switch value {
	case "long", "short", "flat":
		return true
	default:
		return false
	}
}

func signalValue(direction int) string {
	switch direction {
	case 1:
		return "long"
	case -1:
		return "short"
	default:
		return "flat"
	}
}

func paperStage(stage string) bool {
	switch stage {
	case "provisional_paper", "experimental_paper", "validated_candidate", "paper", "live_eligible", "live":
		return true
	default:
		return false
	}
}

func validDate(value string) bool {
	parsed, err := time.Parse("2006-01-02", value)
	return err == nil && parsed.Format("2006-01-02") == value
}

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
