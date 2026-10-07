package agentpaper

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"regexp"
)

// SignalEvaluationEvidence is observation only. It deliberately lives outside
// Decision.Signal, which grants no-exposure decisions no execution identity.
// The original artifact bytes are retained in the existing append-only journal.
type SignalEvaluationEvidence struct {
	Status         string `json:"status"`
	Reason         string `json:"reason,omitempty"`
	ArtifactBytes  []byte `json:"artifact_bytes,omitempty"`
	ArtifactSHA256 string `json:"artifact_sha256,omitempty"`
}

type SignalArtifactObservation struct {
	SchemaVersion       string         `json:"schema_version"`
	SignalID            string         `json:"signal_id"`
	StrategyID          string         `json:"strategy_id"`
	StrategyVersion     string         `json:"strategy_version"`
	Purpose             string         `json:"purpose"`
	AsOf                string         `json:"as_of"`
	Product             string         `json:"data_product"`
	Raw                 string         `json:"raw_signal"`
	Effective           string         `json:"effective_signal"`
	Detail              map[string]any `json:"signal_detail"`
	RegimeGate          map[string]any `json:"regime_gate"`
	PortfolioEligible   *bool          `json:"portfolio_eligible"`
	PortfolioDecision   *bool          `json:"portfolio_decision"`
	RiskApproved        *bool          `json:"risk_approved"`
	ExecutionAuthorized *bool          `json:"execution_authorized"`
	LifecycleEffect     string         `json:"lifecycle_effect"`
}

func (v SignalEvaluationEvidence) Observation(proposal DailyProposal) (SignalArtifactObservation, error) {
	var a SignalArtifactObservation
	if v.Status != "observed" || len(v.ArtifactBytes) == 0 || len(v.ArtifactBytes) > 256*1024 {
		return a, fmt.Errorf("signal artifact not observed")
	}
	hash := sha256.Sum256(v.ArtifactBytes)
	if v.ArtifactSHA256 != hex.EncodeToString(hash[:]) || json.Unmarshal(v.ArtifactBytes, &a) != nil {
		return a, fmt.Errorf("signal artifact integrity invalid")
	}
	validSignal := func(s string) bool { return s == "flat" || s == "long" || s == "short" }
	if proposal.Action != "select" || proposal.Phase != PhasePremarket || a.SchemaVersion != "1" || !regexp.MustCompile(`^sig-[a-f0-9]{20}$`).MatchString(a.SignalID) || a.StrategyID != proposal.StrategyID || a.StrategyVersion != proposal.StrategyVersion || a.AsOf != proposal.TradingDate || a.Purpose != "paper" || a.Product != "TMF" || !validSignal(a.Raw) || !validSignal(a.Effective) || a.Detail["as_of"] != a.AsOf || a.Detail["raw_signal"] != a.Raw || a.PortfolioEligible == nil || a.PortfolioDecision == nil || *a.PortfolioDecision || a.RiskApproved == nil || *a.RiskApproved || a.ExecutionAuthorized == nil || *a.ExecutionAuthorized || a.LifecycleEffect != "none" {
		return a, fmt.Errorf("signal artifact identity or authority invalid")
	}
	if _, ok := a.RegimeGate["passed"].(bool); !ok {
		return a, fmt.Errorf("signal regime observation missing")
	}
	return a, nil
}

func (v SignalEvaluationEvidence) Validate(proposal DailyProposal) error {
	if v.Status == "not_observed" {
		switch v.Reason {
		case "artifact_unavailable", "artifact_integrity_invalid", "artifact_identity_invalid":
			if len(v.ArtifactBytes) == 0 && v.ArtifactSHA256 == "" {
				return nil
			}
		}
		return fmt.Errorf("invalid missing signal observation")
	}
	_, err := v.Observation(proposal)
	return err
}

func (v SignalEvaluationEvidence) Summary(proposal DailyProposal) map[string]any {
	out := map[string]any{"status": v.Status, "transaction_authority": false, "live_effect": "none"}
	if v.Status != "observed" {
		out["reason"] = v.Reason
		return out
	}
	a, err := v.Observation(proposal)
	if err != nil {
		out["status"] = "not_observed"
		out["reason"] = "artifact_integrity_invalid"
		return out
	}
	out["strategy_id"], out["strategy_version"], out["signal_id"] = a.StrategyID, a.StrategyVersion, a.SignalID
	out["artifact_sha256"], out["raw_signal"], out["effective_signal"] = v.ArtifactSHA256, a.Raw, a.Effective
	out["portfolio_eligible"], out["regime_gate_passed"], out["regime_gate_reason"] = *a.PortfolioEligible, a.RegimeGate["passed"], a.RegimeGate["reason"]
	if reason, ok := a.Detail["decision_reason"].(string); ok && len(reason) <= 256 {
		out["decision_reason"] = reason
	} else {
		out["decision_reason"] = "not_reported_by_engine"
	}
	return out
}
