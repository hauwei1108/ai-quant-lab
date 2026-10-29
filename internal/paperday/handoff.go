package paperday

import (
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"os"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
)

type DecisionReceipt struct {
	TradingDate          string            `json:"trading_date"`
	Phase                agentpaper.Phase  `json:"phase"`
	Action               agentpaper.Action `json:"action"`
	InputSHA256          string            `json:"input_sha256"`
	DecisionSHA256       string            `json:"decision_sha256"`
	OperationalReleaseID string            `json:"operational_release_id"`
	Simulation           bool              `json:"simulation"`
	LiveEffect           string            `json:"live_effect"`
	SignalEvaluation     map[string]any    `json:"signal_evaluation,omitempty"`
}

type Handoff struct {
	plan               Plan
	runtimeContext     agentpaper.ExecutionContext
	contextSHA         string
	repositoryRoot     string
	runningImageDigest string
	now                func() time.Time
}

func NewHandoff(plan Plan, runtimeContext agentpaper.ExecutionContext, contextSHA, repositoryRoot, runningImageDigest string, now func() time.Time) (*Handoff, error) {
	planErr := plan.ValidateForContext(runtimeContext)
	if planErr != nil || runtimeContext.TaskID() == "" || contextSHA == "" || repositoryRoot == "" || runningImageDigest == "" {
		return nil, fmt.Errorf("%w: handoff configuration", ErrPlanInvalid)
	}
	if now == nil {
		now = time.Now
	}
	return &Handoff{plan: plan, runtimeContext: runtimeContext, contextSHA: contextSHA, repositoryRoot: repositoryRoot, runningImageDigest: runningImageDigest, now: now}, nil
}

// Accept is the one fresh-Runtime decision gate. It binds the immutable input,
// exact image, active Context, fixed strategy and current hard limits.
func (h *Handoff) Accept(inputPath, decisionPath, contextPath, premarketPath string) (DecisionReceipt, error) {
	if h == nil || inputPath == "" || decisionPath == "" || contextPath == "" {
		return DecisionReceipt{}, agentpaper.ErrInvalidDecision
	}
	providedContext, providedSHA, contextErr := agentpaper.LoadExecutionContext(contextPath, h.repositoryRoot, h.runningImageDigest, h.now())
	if contextErr != nil || providedSHA != h.contextSHA || providedContext.TaskID() != h.runtimeContext.TaskID() || providedContext.ReleaseID() != h.runtimeContext.ReleaseID() {
		return DecisionReceipt{}, agentpaper.ErrInvalidDecision
	}
	decision, decisionSHA, err := agentpaper.LoadDecisionWithSHA(decisionPath)
	runtimeContext := h.runtimeContext
	if err == nil && runtimeContext.IsDailySelection() && decision.Phase == agentpaper.PhaseIntraday {
		premarket, loadErr := agentpaper.LoadDecision(premarketPath)
		if loadErr != nil || premarket.Phase != agentpaper.PhasePremarket || premarket.TradingDate != decision.TradingDate || runtimeContext.ValidateDecision(h.repositoryRoot, h.contextSHA, premarket, premarket.IssuedAt) != nil {
			return DecisionReceipt{}, agentpaper.ErrInvalidDecision
		}
		runtimeContext, err = runtimeContext.ForDecision(premarket)
	}
	if err != nil || runtimeContext.ValidateDecision(h.repositoryRoot, h.contextSHA, decision, h.now()) != nil {
		return DecisionReceipt{}, agentpaper.ErrInvalidDecision
	}
	snapshot, inputSHA, err := agentpaper.LoadInputSnapshot(inputPath)
	if err != nil || agentpaper.ValidateInputSnapshotForContext(h.repositoryRoot, snapshot, runtimeContext, decision.IssuedAt) != nil || agentpaper.ValidateDecisionInput(snapshot, inputSHA, decision) != nil || agentpaper.ValidateInputRuntime(snapshot, h.runningImageDigest) != nil {
		return DecisionReceipt{}, agentpaper.ErrInvalidDecision
	}
	if decision.Phase == agentpaper.PhaseIntraday && validatePremarketBinding(h.repositoryRoot, premarketPath, snapshot, runtimeContext, h.contextSHA) != nil {
		return DecisionReceipt{}, agentpaper.ErrInvalidDecision
	}
	// A schema 3 Decision carries one leg per strategy and names none on its
	// envelope; ValidateDecision already bound every leg to the Context, and
	// the envelope limit is the unselected Context's.
	expectedLoss := runtimeContext.MaximumPlannedLossTWD()
	if decision.SchemaVersion != 3 {
		selectedContext, err := runtimeContext.ForDecision(decision)
		if err != nil {
			return DecisionReceipt{}, err
		}
		expectedLoss = selectedContext.MaximumPlannedLossTWD()
	}
	if decision.Limits.MaximumContracts != h.plan.Limits.MaximumTotalContracts || decision.Limits.MaximumPlannedLossTWD != expectedLoss {
		return DecisionReceipt{}, fmt.Errorf("%w: decision authority", ErrAuthorityExceeded)
	}
	return DecisionReceipt{TradingDate: decision.TradingDate, Phase: decision.Phase, Action: decision.Action, InputSHA256: inputSHA, DecisionSHA256: decisionSHA, OperationalReleaseID: h.runtimeContext.ReleaseID(), Simulation: true, LiveEffect: "none"}, nil
}

func (h *Handoff) expectedMaximumPlannedLossTWD() float64 {
	if h == nil {
		return 0
	}
	return h.runtimeContext.MaximumPlannedLossTWD()
}

func validatePremarketBinding(repositoryRoot, path string, snapshot agentpaper.InputSnapshot, runtimeContext agentpaper.ExecutionContext, contextSHA string) error {
	if path == "" || snapshot.Phase != agentpaper.PhaseIntraday {
		return agentpaper.ErrInvalidDecision
	}
	premarket, err := agentpaper.LoadDecision(path)
	if err != nil || premarket.Phase != agentpaper.PhasePremarket || premarket.TradingDate != snapshot.TradingDate || runtimeContext.ValidateDecision(repositoryRoot, contextSHA, premarket, premarket.IssuedAt) != nil {
		return agentpaper.ErrInvalidDecision
	}
	digest, err := fileSHA256(path)
	if err != nil || digest != snapshot.PremarketDecisionSHA256 {
		return agentpaper.ErrInvalidDecision
	}
	return nil
}

func fileSHA256(path string) (string, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return "", err
	}
	digest := sha256.Sum256(raw)
	return hex.EncodeToString(digest[:]), nil
}
