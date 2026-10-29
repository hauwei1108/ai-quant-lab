package paperday

import (
	"context"
	"os"
	"path/filepath"
	"strings"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimeintegration"
)

// capturePaperEvaluation keeps the proposal's representative strategy's
// evaluation; the receiver now evaluates one leg per strategy.
type capturePaperEvaluation struct {
	source   runtimeintegration.PaperEvaluationSource
	identity runtimeintegration.StrategyIdentity
	result   *runtimeintegration.EvaluationResult
}

func (c *capturePaperEvaluation) EvaluatePaper(ctx context.Context, request runtimeintegration.PaperEvaluationRequest) (runtimeintegration.EvaluationResult, error) {
	r, err := c.source.EvaluatePaper(ctx, request)
	if err == nil && request.Identity.ID == c.identity.ID && request.Identity.Version == c.identity.Version {
		c.result = &r
	}
	return r, err
}

// BuildWithEvidence preserves the original Build and all trading gates. Missing
// diagnostic files are reported explicitly and never change the trading action.
func (s *DailySelection) BuildWithEvidence(ctx context.Context, execution agentpaper.ExecutionContext, contextSHA string, snapshot agentpaper.InputSnapshot, inputSHA string, proposal agentpaper.DailyProposal, premarket *agentpaper.Decision) (agentpaper.Decision, *agentpaper.SignalEvaluationEvidence, error) {
	if s == nil {
		return agentpaper.Decision{}, nil, agentpaper.ErrInvalidDecision
	}
	copy := *s
	capture := &capturePaperEvaluation{source: s.Evaluate, identity: runtimeintegration.StrategyIdentity{ID: proposal.StrategyID, Version: proposal.StrategyVersion}}
	if s.Evaluate != nil {
		copy.Evaluate = capture
	}
	decision, err := copy.Build(ctx, execution, contextSHA, snapshot, inputSHA, proposal, premarket)
	if err != nil || capture.result == nil {
		return decision, nil, err
	}
	evidence := readSignalEvaluation(s.Root, *capture.result, proposal)
	return decision, &evidence, nil
}

func readSignalEvaluation(root string, result runtimeintegration.EvaluationResult, proposal agentpaper.DailyProposal) agentpaper.SignalEvaluationEvidence {
	missing := agentpaper.SignalEvaluationEvidence{Status: "not_observed", Reason: "artifact_unavailable"}
	base, err := filepath.Abs(filepath.Join(root, "workspace", "signals", proposal.TradingDate))
	if err != nil || result.Signal.ArtifactPath == "" {
		return missing
	}
	path := result.Signal.ArtifactPath
	if !filepath.IsAbs(path) {
		path = filepath.Join(root, filepath.FromSlash(path))
	}
	path, err = filepath.EvalSymlinks(path)
	if err != nil {
		return missing
	}
	rel, err := filepath.Rel(base, path)
	if err != nil || rel == ".." || strings.HasPrefix(rel, ".."+string(filepath.Separator)) || filepath.Base(rel) != result.Signal.ID+".json" || filepath.Dir(rel) != "." {
		return missing
	}
	info, err := os.Stat(path)
	if err != nil || !info.Mode().IsRegular() || info.Size() > 256*1024 {
		return missing
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		return missing
	}
	v := agentpaper.SignalEvaluationEvidence{Status: "observed", ArtifactBytes: raw, ArtifactSHA256: result.Signal.ArtifactSHA256}
	a, err := v.Observation(proposal)
	if err != nil {
		missing.Reason = "artifact_integrity_invalid"
		return missing
	}
	if a.SignalID != result.Signal.ID || a.Raw != result.Signal.Raw || a.Effective != result.Signal.Effective || *a.PortfolioEligible != result.PortfolioEligible {
		missing.Reason = "artifact_identity_invalid"
		return missing
	}
	return v
}
