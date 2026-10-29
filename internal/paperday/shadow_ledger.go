package paperday

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/papercontract"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimeintegration"
	"github.com/hauwei1108/ai-quant-lab/internal/toolclient"
)

// ShadowLedgerInputs is everything the per-strategy ledger needs for one
// finished trading day: the roster the Runtime judged, the accepted proposal
// with every strategy's intent, the accepted decision, the deterministic
// regime and, when the night lane produced it, the day's Session Evidence.  Evaluate and Fill are the two read-only Tool seams;
// neither can place an order, create Risk or change a selection.
type ShadowLedgerInputs struct {
	Root        string
	TradingDate string
	Candidates  []agentpaper.DailyCandidate
	Proposal    agentpaper.DailyProposal
	Decision    agentpaper.Decision
	// ActualByStrategy is each strategy's own realized day-lot result keyed
	// by strategy@version, read from the portfolio ledger.
	ActualByStrategy    map[string]float64
	Regime              opsruntime.DailyRegimeShadowObservation
	RegimeFound         bool
	SessionEvidencePath string
	Evaluate            runtimeintegration.PaperEvaluationSource
	Fill                toolclient.StrategyShadowFillRunner
}

const shadowRegimeDecider = "regime_shadow_fixed_program"

// shadowToolTimeout bounds each read-only Tool call so one slow candidate
// cannot hold the daily review past the host's exec limit; the caller's
// context carries the whole ledger's budget and, once it is spent, the
// remaining candidates are written as not_observed instead of waited for.
const shadowToolTimeout = 25 * time.Second

const shadowBudgetExhausted = "shadow_budget_exhausted"

var errShadowArtifact = errors.New("shadow signal artifact unavailable")

// ComputeStrategyShadows evaluates every day-session roster candidate for the
// finished day with the frozen Paper signal path and the backtest fill
// program.  Each candidate always yields a record; missing inputs are written
// as `not_observed` with the reason, never invented.
func ComputeStrategyShadows(ctx context.Context, in ShadowLedgerInputs) []opsruntime.StrategyShadowRecord {
	records := make([]opsruntime.StrategyShadowRecord, 0, len(in.Candidates))
	regimePath, regime := shadowRegime(in)
	for _, candidate := range in.Candidates {
		record := opsruntime.StrategyShadowRecord{SchemaVersion: 1, TradingDate: in.TradingDate, StrategyID: candidate.Strategy.ID, StrategyVersion: candidate.Strategy.Version, Session: "day", CandidateEligible: candidate.Eligible, CandidateReason: candidate.Reason, Regime: regime, SelectorEffect: "none", PaperEffect: "none", RiskEffect: "none", BrokerEffect: "none", LiveEffect: "none"}
		leg, traded := decisionLeg(in.Decision, candidate.Strategy)
		record.Selected = traded
		for _, intent := range in.Proposal.Intents {
			if intent.Strategy == candidate.Strategy {
				record.Intent = &opsruntime.StrategyShadowIntent{Side: intent.Side, Contracts: intent.Contracts, Reason: intent.Reason}
			}
		}
		if record.Selected {
			record.Actual = shadowActual(in, leg)
		}
		record.Signal, record.Fill = shadowSignalAndFill(ctx, in, candidate, regimePath, regime)
		if record.Selected && record.Actual != nil && record.Actual.RealizedNetPNLTWD != nil && record.Fill.NetPNLTWD != nil {
			difference := *record.Fill.NetPNLTWD - *record.Actual.RealizedNetPNLTWD
			record.Actual.ShadowMinusActualTWD = &difference
		}
		records = append(records, record)
	}
	return records
}

// decisionLeg finds the accepted Decision's own leg for one strategy: each
// strategy that wanted exposure traded its own lot.
func decisionLeg(decision agentpaper.Decision, strategy agentpaper.StrategyBinding) (agentpaper.DecisionLeg, bool) {
	if decision.Action != agentpaper.ActionEnter {
		return agentpaper.DecisionLeg{}, false
	}
	for _, leg := range decision.Legs {
		if leg.Strategy.ID == strategy.ID && leg.Strategy.Version == strategy.Version {
			return leg, true
		}
	}
	return agentpaper.DecisionLeg{}, false
}

// shadowActual is the strategy's own lot: its side and, once closed, its own
// realized result, whether the account filled it or it offset another lot.
func shadowActual(in ShadowLedgerInputs, leg agentpaper.DecisionLeg) *opsruntime.StrategyShadowActual {
	actual := &opsruntime.StrategyShadowActual{Action: "enter", Side: string(leg.Side)}
	if net, ok := in.ActualByStrategy[leg.Strategy.ID+"@"+leg.Strategy.Version]; ok {
		actual.RealizedNetPNLTWD = &net
	}
	return actual
}

// shadowRegime turns the stored fixed-program regime observation into the
// same Market Regime artifact shape the selector hands to `strategy evaluate`.
func shadowRegime(in ShadowLedgerInputs) (string, opsruntime.StrategyShadowRegime) {
	regime := opsruntime.StrategyShadowRegime{Status: "not_observed", Reason: "regime_shadow_not_recorded", Source: "regime_shadow_stored"}
	if !in.RegimeFound {
		return "", regime
	}
	if in.Regime.Status != "observed" {
		regime.Reason = "regime_shadow_" + in.Regime.Reason
		return "", regime
	}
	if in.Regime.SpecSHA256 != regimeShadowSpecSHA256 {
		// A day observed under an earlier specification cannot be labelled as
		// evidence of the current one.
		regime.Reason = "regime_spec_superseded"
		return "", regime
	}
	artifact := papercontract.MarketRegime{SchemaVersion: 1, RegimeID: agentpaper.ActiveDailyRegimeID, AsOf: in.TradingDate, Product: "TMF", Session: "day", Direction: in.Regime.Direction, Volatility: in.Regime.Volatility, Confidence: agentpaper.ActiveDailyRegimeConfidence, FinalDecider: shadowRegimeDecider, Evidence: []papercontract.Evidence{{Type: "regime_shadow_spec", Path: regimeShadowSpecPath, SHA256: in.Regime.SpecSHA256}}}
	raw, err := json.Marshal(artifact)
	if err != nil || in.Root == "" {
		regime.Reason = "regime_artifact_unwritable"
		return "", regime
	}
	directory := filepath.Join(in.Root, "workspace", "automation", "agent-paper-inbox", in.TradingDate, "calculations")
	if err = os.MkdirAll(directory, 0o750); err != nil {
		regime.Reason = "regime_artifact_unwritable"
		return "", regime
	}
	digest := sha256.Sum256(raw)
	path := filepath.Join(directory, "shadow-regime-"+hex.EncodeToString(digest[:])+".json")
	if existing, readErr := os.ReadFile(path); readErr == nil {
		if !bytes.Equal(existing, raw) {
			regime.Reason = "regime_artifact_conflict"
			return "", regime
		}
	} else if !os.IsNotExist(readErr) || os.WriteFile(path, raw, 0o440) != nil {
		regime.Reason = "regime_artifact_unwritable"
		return "", regime
	}
	relative, err := filepath.Rel(in.Root, path)
	if err != nil {
		regime.Reason = "regime_artifact_unwritable"
		return "", regime
	}
	return filepath.ToSlash(relative), opsruntime.StrategyShadowRegime{Status: "observed", Source: "regime_shadow_stored", SpecSHA256: in.Regime.SpecSHA256, Direction: in.Regime.Direction, Volatility: in.Regime.Volatility, EvidenceSHA256: in.Regime.EvidenceSHA256}
}

func shadowSignalAndFill(ctx context.Context, in ShadowLedgerInputs, candidate agentpaper.DailyCandidate, regimePath string, regime opsruntime.StrategyShadowRegime) (opsruntime.StrategyShadowSignal, opsruntime.StrategyShadowFill) {
	signal := opsruntime.StrategyShadowSignal{Status: "not_observed"}
	fill := opsruntime.StrategyShadowFill{Status: "not_observed", Reason: "signal_unavailable"}
	if regime.Status != "observed" {
		signal.Reason = "regime_unavailable"
		return signal, fill
	}
	if ctx.Err() != nil {
		signal.Reason = shadowBudgetExhausted
		return signal, fill
	}
	if in.Evaluate == nil || strings.TrimSpace(candidate.SignalConfig.Path) == "" {
		signal.Reason = "evaluation_unavailable"
		return signal, fill
	}
	identity := runtimeintegration.StrategyIdentity{ID: candidate.Strategy.ID, Version: candidate.Strategy.Version, DefinitionPath: filepath.ToSlash(filepath.Join("strategies", "library", candidate.Strategy.ID, candidate.Strategy.Version+".yaml"))}
	evaluateCtx, cancelEvaluate := context.WithTimeout(ctx, shadowToolTimeout)
	result, err := in.Evaluate.EvaluatePaper(evaluateCtx, runtimeintegration.PaperEvaluationRequest{EvaluationRequest: runtimeintegration.EvaluationRequest{Identity: identity, Product: "TMF", Session: "day", AsOf: in.TradingDate, ConfigPath: candidate.SignalConfig.Path}, MarketRegimePath: regimePath})
	cancelEvaluate()
	if err != nil || result.Authority != runtimeintegration.PaperReadOnlyAuthority() || result.Identity != identity || result.AsOf != in.TradingDate {
		signal.Reason = "evaluation_failed"
		if ctx.Err() != nil {
			signal.Reason = shadowBudgetExhausted
		}
		return signal, fill
	}
	artifactRelative, detail, err := readShadowArtifact(in.Root, in.TradingDate, result)
	if err != nil {
		signal.Reason = "artifact_unavailable"
		return signal, fill
	}
	signal = opsruntime.StrategyShadowSignal{Status: "observed", SignalID: result.Signal.ID, ArtifactPath: artifactRelative, ArtifactSHA256: result.Signal.ArtifactSHA256, Raw: result.Signal.Raw, Effective: result.Signal.Effective, DecisionReason: detail.decisionReason, RegimeGatePassed: detail.gatePassed, RegimeGateReason: detail.gateReason, ProtectiveStopDistancePoints: result.Signal.ProtectiveStopDistancePoints}
	if result.Signal.Execution != nil {
		signal.ExecutionContract = result.Signal.Execution.Contract
	}
	if !result.PortfolioEligible {
		return signal, opsruntime.StrategyShadowFill{Status: "no_entry", Reason: "portfolio_ineligible"}
	}
	if signal.Effective == "flat" {
		reason := signal.DecisionReason
		if signal.Raw != "flat" && detail.gatePassed != nil && !*detail.gatePassed {
			reason = "regime_gate:" + detail.gateReason
		}
		if reason == "" {
			reason = "signal_not_triggered"
		}
		return signal, opsruntime.StrategyShadowFill{Status: "no_entry", Reason: reason}
	}
	if strings.TrimSpace(in.SessionEvidencePath) == "" {
		return signal, opsruntime.StrategyShadowFill{Status: "not_observed", Reason: "session_evidence_unavailable", Direction: signal.Effective}
	}
	if in.Fill == nil {
		return signal, opsruntime.StrategyShadowFill{Status: "not_observed", Reason: "fill_tool_unavailable", Direction: signal.Effective}
	}
	fill = shadowFill(ctx, in, candidate, artifactRelative)
	fill.SessionEvidencePath = in.SessionEvidencePath
	return signal, fill
}

type shadowArtifactDetail struct {
	decisionReason string
	gatePassed     *bool
	gateReason     string
}

// readShadowArtifact reads the just-written Signal Artifact only for the
// decision reason and regime gate; identity and hash were already verified by
// the evaluation adapter.  The artifact must sit under the day's signal root.
func readShadowArtifact(root, day string, result runtimeintegration.EvaluationResult) (string, shadowArtifactDetail, error) {
	var detail shadowArtifactDetail
	if root == "" || result.Signal.ArtifactPath == "" {
		return "", detail, errShadowArtifact
	}
	path := result.Signal.ArtifactPath
	if !filepath.IsAbs(path) {
		path = filepath.Join(root, filepath.FromSlash(path))
	}
	base, err := filepath.Abs(filepath.Join(root, "workspace", "signals", day))
	if err != nil {
		return "", detail, err
	}
	path, err = filepath.EvalSymlinks(path)
	if err != nil {
		return "", detail, err
	}
	relative, err := filepath.Rel(base, path)
	if err != nil || relative == ".." || strings.HasPrefix(relative, ".."+string(filepath.Separator)) || filepath.Dir(relative) != "." || filepath.Base(relative) != result.Signal.ID+".json" {
		return "", detail, errShadowArtifact
	}
	info, err := os.Stat(path)
	if err != nil || !info.Mode().IsRegular() || info.Size() > 256*1024 {
		return "", detail, errShadowArtifact
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		return "", detail, err
	}
	sum := sha256.Sum256(raw)
	if hex.EncodeToString(sum[:]) != result.Signal.ArtifactSHA256 {
		return "", detail, errShadowArtifact
	}
	var artifact struct {
		Detail struct {
			DecisionReason string `json:"decision_reason"`
		} `json:"signal_detail"`
		Gate struct {
			Passed *bool  `json:"passed"`
			Reason string `json:"reason"`
		} `json:"regime_gate"`
	}
	if json.Unmarshal(raw, &artifact) != nil {
		return "", detail, errShadowArtifact
	}
	detail = shadowArtifactDetail{decisionReason: artifact.Detail.DecisionReason, gatePassed: artifact.Gate.Passed, gateReason: artifact.Gate.Reason}
	rootRelative, err := filepath.Rel(root, path)
	if err != nil {
		return "", detail, err
	}
	return filepath.ToSlash(rootRelative), detail, nil
}

func shadowFill(ctx context.Context, in ShadowLedgerInputs, candidate agentpaper.DailyCandidate, artifactRelative string) opsruntime.StrategyShadowFill {
	failed := func(reason string) opsruntime.StrategyShadowFill {
		return opsruntime.StrategyShadowFill{Status: "not_observed", Reason: reason}
	}
	if ctx.Err() != nil {
		return failed(shadowBudgetExhausted)
	}
	fillCtx, cancelFill := context.WithTimeout(ctx, shadowToolTimeout)
	defer cancelFill()
	result, err := in.Fill.ShadowFill(fillCtx, toolclient.StrategyShadowFillRequest{StrategyID: candidate.Strategy.ID, StrategyVersion: candidate.Strategy.Version, SignalArtifactPath: artifactRelative, SessionEvidencePath: in.SessionEvidencePath})
	if err != nil {
		if ctx.Err() != nil {
			return failed(shadowBudgetExhausted)
		}
		return failed("fill_tool_failed")
	}
	if result.ExitCode != 0 || result.Envelope.Status != "ok" || result.Envelope.Tool != "strategy" || result.Envelope.Command != "shadow-fill" {
		reason := "fill_tool_rejected"
		if code, ok := result.Envelope.Error.(map[string]any); ok {
			if value, ok := code["code"].(string); ok && value != "" {
				reason = "fill_tool_" + value
			}
		}
		return failed(reason)
	}
	data, ok := result.Envelope.Data.(map[string]any)
	if !ok || data["strategy_id"] != candidate.Strategy.ID || data["strategy_version"] != candidate.Strategy.Version || data["as_of"] != in.TradingDate || data["portfolio_decision"] != false || data["risk_approved"] != false || data["execution_authorized"] != false {
		return failed("fill_tool_response_invalid")
	}
	rawFill, ok := data["fill"].(map[string]any)
	if !ok {
		return failed("fill_tool_response_invalid")
	}
	for _, key := range []string{"order_effect", "paper_effect", "risk_effect", "broker_effect", "live_effect"} {
		if rawFill[key] != "none" {
			return failed("fill_tool_authority_invalid")
		}
	}
	encoded, err := json.Marshal(rawFill)
	if err != nil {
		return failed("fill_tool_response_invalid")
	}
	var fill opsruntime.StrategyShadowFill
	if json.Unmarshal(encoded, &fill) != nil {
		return failed("fill_tool_response_invalid")
	}
	switch fill.Status {
	case "filled":
		if fill.NetPNLTWD == nil || fill.EntryPrice == nil || fill.ExitPrice == nil {
			return failed("fill_tool_response_invalid")
		}
	case "blocked", "no_entry", "not_observed", "not_supported":
	default:
		return failed("fill_tool_response_invalid")
	}
	return fill
}
