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
	OperationalReleaseID string            `json:"operational_release_id"`
	Simulation           bool              `json:"simulation"`
	LiveEffect           string            `json:"live_effect"`
}

type Handoff struct {
	plan               Plan
	repositoryRoot     string
	runningImageDigest string
	now                func() time.Time
}

func NewHandoff(plan Plan, repositoryRoot, runningImageDigest string, now func() time.Time) (*Handoff, error) {
	if err := plan.Validate(); err != nil || repositoryRoot == "" || runningImageDigest == "" {
		return nil, fmt.Errorf("%w: handoff configuration", ErrPlanInvalid)
	}
	if now == nil {
		now = time.Now
	}
	return &Handoff{plan: plan, repositoryRoot: repositoryRoot, runningImageDigest: runningImageDigest, now: now}, nil
}

// Accept is the one fresh-Runtime decision gate. It binds the immutable input,
// exact image, active Context, fixed strategy and current hard limits.
func (h *Handoff) Accept(inputPath, decisionPath, contextPath, premarketPath string) (DecisionReceipt, error) {
	if h == nil || inputPath == "" || decisionPath == "" || contextPath == "" {
		return DecisionReceipt{}, agentpaper.ErrInvalidDecision
	}
	decision, err := agentpaper.LoadDecision(decisionPath)
	if err != nil || agentpaper.ValidateDecision(h.repositoryRoot, decision, h.now()) != nil {
		return DecisionReceipt{}, agentpaper.ErrInvalidDecision
	}
	snapshot, inputSHA, err := agentpaper.LoadInputSnapshot(inputPath)
	if err != nil || agentpaper.ValidateInputSnapshot(h.repositoryRoot, snapshot, decision.IssuedAt) != nil || agentpaper.ValidateDecisionInput(snapshot, inputSHA, decision) != nil || agentpaper.ValidateInputRuntime(snapshot, h.runningImageDigest) != nil {
		return DecisionReceipt{}, agentpaper.ErrInvalidDecision
	}
	if decision.Phase == agentpaper.PhaseIntraday && validatePremarketBinding(h.repositoryRoot, premarketPath, snapshot) != nil {
		return DecisionReceipt{}, agentpaper.ErrInvalidDecision
	}
	contextValue, contextSHA, err := agentpaper.LoadRuntimeContext(contextPath, h.repositoryRoot, h.runningImageDigest, h.now())
	if err != nil || agentpaper.ValidateContextDecision(contextValue, contextSHA, decision) != nil {
		return DecisionReceipt{}, agentpaper.ErrInvalidDecision
	}
	if decision.Limits.MaximumContracts != h.plan.Limits.MaximumTotalContracts || decision.Limits.MaximumPlannedLossTWD != h.plan.Limits.MaximumPlannedLossTWD || contextValue.MaximumSwitchesPerDay != h.plan.Limits.MaximumSwitchesPerDay {
		return DecisionReceipt{}, fmt.Errorf("%w: decision authority", ErrAuthorityExceeded)
	}
	return DecisionReceipt{TradingDate: decision.TradingDate, Phase: decision.Phase, Action: decision.Action, InputSHA256: inputSHA, OperationalReleaseID: contextValue.OperationalReleaseID, Simulation: true, LiveEffect: "none"}, nil
}

func validatePremarketBinding(repositoryRoot, path string, snapshot agentpaper.InputSnapshot) error {
	if path == "" || snapshot.Phase != agentpaper.PhaseIntraday {
		return agentpaper.ErrInvalidDecision
	}
	premarket, err := agentpaper.LoadDecision(path)
	if err != nil || premarket.Phase != agentpaper.PhasePremarket || premarket.TradingDate != snapshot.TradingDate || agentpaper.ValidateDecision(repositoryRoot, premarket, premarket.IssuedAt) != nil {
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
